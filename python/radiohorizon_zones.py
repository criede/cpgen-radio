"""Terrain-aware repeater selection for geographic and DOK Voronoi zones.

Zone membership itself remains geometric. Repeaters outside that geometry are optional
radio-coverage additions evaluated against a deterministic global H3 support grid.
The calculation is deliberately separate from the GUI so codeplug previews and other
callers can use exactly the same cache and acceptance rule.

Acceptance rule: an external repeater is reachable if AT LEAST ONE H3 support cell in the
zone reaches the configured minimum quality in both directions - no minimum-area/-percentage
threshold ("Ein Relais ist erreichbar, wenn es mindestens ein sechseck in der zone gibt, aus
dem es mit der konfigurierten Mindestqualität erreichbar ist."). The cells are checked at
H3_RESOLUTION, nearest first, stopping at the first success. A former coarse pass (H3-7
cells first, refined only on failure) is gone: the coverage share needs every fine cell's
path loss anyway (DECISIONS #602). This replaces a former configurable minimum covered-area
percentage (removed entirely, not just defaulted away - see DECISIONS.md).
"""

from __future__ import annotations

import functools
import hashlib
import json
import math
import os
import sys
import struct
import threading
import time
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

import numpy as np

from cache_lock import cross_process_file_lock

import i18n
import log_levels
import memory_store
import source_cache
from generation_progress import PHASE_LABELS, ProgressSink, ZoneProgress

import radiohorizon
import repeaters as repeaters_module

# Bumped whenever the terrain/path-loss physics itself changes (free-space loss, Fresnel
# clearance, diffraction, ...) in radiohorizon.py or its 1:1 Rust port
# (rust/radiohorizon_precompute/src/radiohorizon.rs) - baked into every cached path-loss
# value's own key (_repeater_cache_key()) and checked on every read (_read_cache_body()), so
# a value computed under an older algorithm is never silently reused as if still valid; it's
# simply treated as a cache miss and recomputed instead. Bumped to 8 when
# _deygout_diffraction_loss_db() changed from an unbounded recursive knife-edge sum to the
# official ITU-R P.526 three-edge Deygout method with its own empirical correction (see that
# function's own docstring) - a change that alters the actual numeric result, not just its
# internal implementation, so every previously cached value is now stale by definition.
ALGORITHM_VERSION = 8
# Read-only, bundled path-loss cache shipped with the application itself (see
# build_portable.py, which bundles it the same way it already bundles DARC-DOK.yaml/
# anytone_templates/) - checked first, underneath the user's own writable cache_dir, so a
# fresh install already has a few DOK zones' worth of terrain calculations done instead of
# recomputing them on the user's own machine. sys._MEIPASS is set only inside a
# PyInstaller-frozen build (see ov_frequenzen.DEFAULT_PATH/config_gui._MEIPASS_OR_HERE for
# the same pattern); a plain dev checkout falls back to the repo root (this module lives in
# python/), where an optional locally supplied radiohorizon_preload/ directory lives.
PRELOAD_CACHE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "radiohorizon_preload"
# H3's published resolution table gives resolution 8 an average 737,327.598 m² cell area,
# the closest standard global level to the former 1 km² target without becoming five times
# coarser (resolution 7): https://h3geo.org/docs/core-library/restable/
H3_RESOLUTION = 8
# Reference area for "one typical DOK zone" - Germany's ~357,000 km² divided by DARC's own
# roughly 300 Ortsverbände nationally, i.e. an approximate ~1000 km² per OV on average (real
# per-OV Voronoi cells vary a lot by population density - this is a heuristic, not derived
# from actual OV site data). Used only by support_cells_for_polygons()'s own adaptive
# resolution picker below, for the Radio Horizon hex-grid DISPLAY - never affects
# select_repeaters_for_zone()'s own reachability grid, which always uses the fixed
# H3_RESOLUTION regardless of zone size.
_REFERENCE_DOK_ZONE_AREA_KM2 = 1000.0
# Never go coarser than this even for a huge zone - resolution 4 already averages ~1770 km²
# per cell (roughly a small country), coarse enough that going further stops meaningfully
# changing the picture while risking a near-empty/uselessly blocky grid.
MIN_HEX_GRID_RESOLUTION = 4
# The finest resolution the hex-grid DISPLAY's own manual override combo offers (see
# config_gui.py's _update_hex_resolution_combo()) - explicitly requested, one step finer than
# H3_RESOLUTION itself. Display-only: select_repeaters_for_zone()'s own reachability grid
# always stays at the fixed H3_RESOLUTION regardless of this, same as MIN_HEX_GRID_RESOLUTION
# above never coarsens it either.
MAX_HEX_GRID_OVERRIDE_RESOLUTION = 9
DEFAULT_MIN_DIRECTION_QUALITY_PERCENT = 50.0


def adaptive_hex_grid_resolution(area_km2: float) -> int:
    """Picks an H3 resolution for support_cells_for_polygons()'s own hex grid so a zone's
    total cell count stays roughly similar to what H3_RESOLUTION alone would produce for one
    typical DOK zone (_REFERENCE_DOK_ZONE_AREA_KM2) - explicitly requested: a large GEO or
    Distrikt zone should get bigger hexagons, not proportionally more of the same size ones.
    Each H3 resolution step down multiplies average cell area by ~7 (every cell has ~7
    children one resolution finer), so stepping down by round(log_7(area_ratio)) keeps the
    average cell count roughly constant regardless of the zone's own real size. A zone no
    bigger than the reference area keeps the normal H3_RESOLUTION unchanged."""
    if area_km2 <= _REFERENCE_DOK_ZONE_AREA_KM2:
        return H3_RESOLUTION
    steps_coarser = round(math.log(area_km2 / _REFERENCE_DOK_ZONE_AREA_KM2, 7))
    return max(MIN_HEX_GRID_RESOLUTION, H3_RESOLUTION - steps_coarser)


MAX_CANDIDATE_DISTANCE_KM = 350.0
# A correctly working Rust prewarm (_prewarm_via_rust()) should leave essentially zero
# cache misses for select_repeaters_for_zone()'s own real evaluation below - it plans
# exactly the same cells via the same shared _plan_candidate_cells() decision. Every miss
# is already immediately visible on its own (see MissingPathLossCacheError's own
# docstring: Python no longer computes a link itself, so a miss always skips - and reports
# - the one affected repeater, right then). A few scattered misses/skips can still
# legitimately happen (a link Rust's job list genuinely never covered, e.g. the prewarm
# binary was simply unavailable, or a job failed) and are not worth aborting a whole zone
# check over - but a LOT of them means the prewarm and the real evaluation have silently
# drifted apart again (or the whole prewarm failed outright), which is worth stopping and
# surfacing loudly rather than quietly returning a zone with far fewer accepted repeaters
# than it should have (see DECISIONS.md #212/#215's own history of exactly this kind of
# drift). See record_cache_miss().
MAX_UNEXPECTED_CACHE_MISSES = 20
# A link Rust could not compute at all (main.rs's own per-cell error handling - typically
# "No terrain elevation is available near ..." for a point genuinely outside DEM coverage,
# e.g. far offshore) is recorded in the cache file itself (a "failed" map alongside
# "values", cell_id -> unix timestamp) instead of being silently dropped - see
# _RepeaterPathLossCache.failed_at()/put_failed()/clear_failed() and cached_path_loss_db().
# A record younger than this is treated as an already-settled non-miss (see
# MAX_UNEXPECTED_CACHE_MISSES above - this must NOT count toward that threshold, since a
# terrain-coverage gap is not a prewarm/live-eval sync bug); once older, it's dropped so the
# next Rust prewarm run retries it - the original failure might have been transient (a DEM
# tile fetch that failed over a flaky connection), not a permanent terrain-coverage gap.
# Python itself never retries a dropped record - see MissingPathLossCacheError's own
# docstring on why Python no longer computes path loss live at all. Sent through the
# worker configuration (`failed_link_retry_after_s`) so this one value is the single source of
# truth for both languages' identical skip-if-recently-failed check (main.rs's own
# process_job()).
FAILED_LINK_RETRY_AFTER_S = 24.0 * 3600.0
# Same "assumed unreachable" sentinel already used for a gate-1 horizon rejection and a
# beyond-geometric-horizon result (see _direction_quality_percent_batch()'s own 200.0
# cutoff) - a recorded failure means the link's quality can't be determined at all, and
# "certainly no usable signal" is a safer assumption than silently treating it as reachable.
FAILED_LINK_PATH_LOSS_DB = 200.0


class ZoneCheckCancelled(Exception):
    """Raised by select_repeaters_for_zone() when the caller's own `cancel_event` fires.

    config_gui.py's `_start_worker()` deliberately leaves a superseded codeplug build's
    worker THREAD running in the background instead of hard-killing it (a
    `QThread.terminate()` reproduced a real segfault - see that function's own docstring),
    but that thread cooperatively stops as soon as it notices `cancel_event` is set,
    instead of continuing to read-merge-write the same on-disk cache files a newer build
    also writes to (see _cross_process_file_lock()'s own docstring on why that overlap is
    dangerous even now that it's lock-protected - stopping it is still strictly better than
    relying on the lock alone). Caught by CodeplugChannelsWorker.run() to exit quietly,
    with no `failed` signal - this is an intentional stop, not an error. Also raised when
    the GUI's generation window is closed mid-run (GenerationWorker.cancel()); cpgen.main()
    then keeps the codeplug's previous output instead of writing a failure log (DECISIONS
    #540) - the message therefore says only "cancelled", not why."""


class ZoneNotCached(ZoneCheckCancelled):
    """Raised instead of computing an uncached zone while cached_only() is active - the
    background planner's quick first pass, which only wants codeplugs whose coverage is
    already cached (to prepare Last Heard/RadioID early). A ZoneCheckCancelled subclass so
    every caller already stops the build the same quiet way."""


class MissingPathLossCacheError(Exception):
    """Raised by cached_path_loss_db() for a link with neither a cached value nor a fresh
    recorded failure (see FAILED_LINK_RETRY_AFTER_S's own docstring).

    Python does not compute path loss itself here - that used to duplicate
    `rust/radiohorizon_precompute/src/radiohorizon.rs`'s own physics port, a second,
    independently-maintained implementation of the exact same model that was only ever
    correct by construction (see git history - it drifted more than once). Only the Rust
    `radiohorizon_precompute` binary computes a link now; `_prewarm_via_rust()` fills this
    cache before `select_repeaters_for_zone()`'s own per-candidate loop below ever reads
    it. A cell reaching this point means that prewarm never covered it (missing binary,
    a failed/cancelled Rust run, or a genuine desync - see MAX_UNEXPECTED_CACHE_MISSES'
    own docstring). Caught by that per-candidate loop, which reports it and skips just this
    one repeater - not the whole zone, and never a crash."""

    def __init__(self, repeater: Any, cell_id: str, digest: str):
        self.repeater = repeater
        self.cell_id = cell_id
        self.digest = digest
        super().__init__(
            f"{repeater.callsign} {float(repeater.rx_frequency):.5f} MHz: cell {cell_id} "
            f"missing from the path loss cache ({digest}.json) - Rust has not computed this link "
            "yet."
        )


# Bumped when the SELECTION logic itself changes (horizon prefilter, break conditions, the
# cache's own stored shape, ...) in a way that could change which repeaters end up
# accepted/rejected without necessarily changing ALGORITHM_VERSION's terrain/path-loss
# model - kept separate so such a change doesn't also needlessly discard the far more
# expensive per-repeater terrain cache.
ZONE_RESULT_CACHE_VERSION = 4
# Long-running loops report progress on a wall-clock cadence, not a fixed step count - a
# step count silently drifts back into a multi-minute silent stretch the moment a workload
# is bigger or slower than whoever picked that number expected (this is exactly how the
# long terrain calculation can otherwise look stalled - see PROGRESS_REPORT_INTERVAL_S call
# sites below and AGENTS.md's own "Hard rules" on this).
PROGRESS_REPORT_INTERVAL_S = 7.0
# select_repeaters_for_zone()'s own per-candidate cell loop processes this many H3 support
# cells at a time before vectorizing their quality-percent/area bookkeeping (see
# _direction_quality_percent_batch()) - small enough that an early-exit decision (enough
# area covered, or no longer possible) still lands within a few dozen cells of where an
# unchunked, one-at-a-time scan would have stopped, large enough to meaningfully amortize
# the per-chunk numpy call overhead across many cells instead of paying it per cell.
_CANDIDATE_CELL_BATCH_SIZE = 64

ProgressCallback = Callable[[str], None]
LinkProgressCallback = Callable[[bool], None]
_PATH_CACHE_LOCKS: dict[Path, threading.Lock] = {}
_PATH_CACHE_LOCKS_GUARD = threading.Lock()
# How often flush() actually writes a given repeater's cache file, at most, while a caller
# keeps calling it (e.g. once per candidate) - see _RepeaterPathLossCache.flush()'s own
# docstring. select_repeaters_for_zone() still force-flushes everything once at the end of
# its own run, so nothing computed is ever actually lost, just written less often while
# still running.
MIN_CACHE_FLUSH_INTERVAL_S = 5.0
# Every path-loss cache object in use or kept, one per file: whoever asks for a file gets the
# same object while anyone holds it, so a Rust result imported into it reaches them all. Kept
# beyond that only by memory_store's "path_loss" pool. They used to stay until the process
# ended, which was written for a short command line run - the GUI stays open for days and
# collected gigabytes (DECISIONS #691).
_shared_repeater_caches: "weakref.WeakValueDictionary[Path, _RepeaterPathLossCache]" = weakref.WeakValueDictionary()
_shared_repeater_caches_lock = threading.Lock()
# _cross_process_file_lock()'s own tuning - see its docstring for why a SECOND, file-based
# lock exists at all on top of _PATH_CACHE_LOCKS above.
_CROSS_PROCESS_LOCK_STALE_AFTER_S = 60.0
_CROSS_PROCESS_LOCK_POLL_INTERVAL_S = 0.05
_CROSS_PROCESS_LOCK_TIMEOUT_S = 30.0


@dataclass
class _ZonePerformanceTimings:
    """Summed worker CPU/wait phases; emitted to locate the next real bottleneck. No
    propagation-math breakdown anymore - Python no longer computes path loss itself (see
    MissingPathLossCacheError's own docstring), so that phase is now always zero."""

    candidate_ns: int = 0
    cache_lookup_ns: int = 0

    def add(self, other: "_ZonePerformanceTimings") -> None:
        self.candidate_ns += other.candidate_ns
        self.cache_lookup_ns += other.cache_lookup_ns


def _performance_summary(
    timings: _ZonePerformanceTimings, wall_ns: int, worker_count: int,
) -> str:
    worker_ns = max(1, timings.candidate_ns)
    other_ns = max(0, timings.candidate_ns - timings.cache_lookup_ns)

    def phase(name: str, duration_ns: int) -> str:
        return f"{name} {duration_ns / 1e9:.1f}s/{100.0 * duration_ns / worker_ns:.0f}%"

    effective_parallelism = timings.candidate_ns / max(1, wall_ns)
    utilization = 100.0 * effective_parallelism / max(1, worker_count)
    return ", ".join((
        phase("Cache-Lookup", timings.cache_lookup_ns),
        phase("sort/prefilter/overhead", other_ns),
        f"parallelism {effective_parallelism:.1f}x/{worker_count} workers ({utilization:.0f}%)",
    ))


_worker_limit_context = threading.local()
_cached_only_context = threading.local()


@contextmanager
def cached_only():
    """Within this block (calling thread), select_repeaters_for_zone() returns cached zone
    results only and raises ZoneNotCached for anything it would have to compute."""
    previous = getattr(_cached_only_context, "active", False)
    _cached_only_context.active = True
    try:
        yield
    finally:
        _cached_only_context.active = previous


@contextmanager
def worker_limit(limit: int | None):
    """Caps _coverage_worker_count() for the calling thread (the background planner's
    user-configured worker count); None removes the cap."""
    previous = getattr(_worker_limit_context, "limit", None)
    _worker_limit_context.limit = limit
    try:
        yield
    finally:
        _worker_limit_context.limit = previous


def _coverage_worker_count(candidate_count: int, *, bytes_per_worker: int = 768 * 1024**2) -> int:
    """Leaves one logical CPU free and caps concurrent workers to a memory-safe count
    instead of an arbitrary fixed number (an earlier version capped at a flat 8 regardless
    of real CPU/memory headroom - confirmed live: visibly idle cores on a 16-core machine).
    The conservative default reserves memory for independent DEM tile caches.
    select_repeaters_for_zone() passes a smaller override instead: its own
    worker threads share ONE CopernicusDem instance (see that function's own docstring on
    why that's safe to do concurrently), so a worker only transiently needs a small
    2001-sample numpy profile buffer, not another tile cache's worth of memory. Reserving
    `bytes_per_worker` per worker leaves half the currently available RAM untouched for the
    OS, filesystem cache, and GUI either way. Falls back to `os.cpu_count()` itself (no
    memory-based reduction) if available memory can't be determined at all."""
    cpu_count = os.cpu_count() or 1
    memory = memory_store.available_memory_bytes()
    memory_workers = max(1, int((memory * 0.5) // bytes_per_worker)) if memory else cpu_count
    limit = getattr(_worker_limit_context, "limit", None)
    cap = max(1, cpu_count - 1) if limit is None else max(1, limit)
    return max(1, min(candidate_count, cap, memory_workers))


def _time_gated(interval_s: float = PROGRESS_REPORT_INTERVAL_S) -> Callable[[], bool]:
    """Returns a `due() -> bool` closure: True at most once per `interval_s` wall-clock
    seconds, starting the clock from when THIS is called (so the first "due" doesn't fire
    immediately at loop iteration 1). Use to throttle a report() call inside a loop by
    elapsed time instead of a fixed step count - see AGENTS.md's "Hard rules" on why a step
    count alone isn't enough."""
    last = [time.monotonic()]

    def due() -> bool:
        now = time.monotonic()
        if now - last[0] < interval_s:
            return False
        last[0] = now
        return True

    return due


@dataclass(frozen=True)
class ZoneRepeaterResult:
    repeaters: tuple[Any, ...]
    inside_count: int
    outside_candidate_count: int
    accepted_outside_count: int
    support_point_count: int
    cache_hit: bool
    cached_link_count: int = 0
    calculated_link_count: int = 0
    assumed_unreachable_link_count: int = 0
    inside_repeaters: tuple[Any, ...] = ()
    accepted_outside_repeaters: tuple[Any, ...] = ()
    rejected_outside_repeaters: tuple[Any, ...] = ()
    # Outside candidates decided by the shipped DOK list (dok_reachability.py), not computed
    # here, and that list's build date - shown in the log and the zone's tooltip (owner).
    shipped_verdict_count: int = 0
    shipped_as_of: str = ""
    # Outside candidates the shipped list (for this zone's cells) does not know - computed
    # here once, then cached (unshipped_summary()).
    unshipped_repeaters: tuple[Any, ...] = ()
    # Outside candidates whose reachability this call computed (not cached, not shipped) -
    # owner: the All-DOK log names per OV zone how many were computed anew.
    computed_count: int = 0


def _not_in_shipped_list(
    candidates: _CandidateSet, positions: Iterable[int], polygons: Sequence[Sequence[tuple[float, float]]],
    repeater_height_m: float, radio_height_m: float, use_shipped: bool,
) -> list[int]:
    """Those of `positions` the shipped list has no verdict for, when it has this cell at all."""
    if not use_shipped:
        return []
    import dok_reachability

    shipped = dok_reachability.shipped_cell(zone_loss_digest(polygons, repeater_height_m, radio_height_m))
    if shipped is None:
        return []
    return [position for position in positions if candidates.band_keys[position] not in shipped.known]


def unshipped_summary(repeaters: Iterable[Any]) -> dict[str, Any] | None:
    """i18n.message: how many repeaters the shipped DOK list does not cover, and why - only in
    sources its keyless build does not read (counted per source), or listed under another
    callsign/band. Owner: shown in the calculation and generation windows (DECISIONS #580).
    None when there are none."""
    import dok_reachability
    import i18n
    import repeater_sources

    unique = {_repeater_key(repeater): repeater for repeater in repeaters}
    if not unique:
        return None
    shipped_sources = dok_reachability.shipped_sources()
    labels = {
        str(source_class.key): str(source_class.label) for source_class, _method in repeater_sources.SOURCE_CLASSES
    }
    by_source: dict[str, int] = {}
    other = 0
    for repeater in unique.values():
        keys = set(getattr(repeater, "sources", None) or {}) - {"manual"}
        if keys and not keys & shipped_sources:
            for key in keys:
                name = labels.get(str(key), str(key))
                by_source[name] = by_source.get(name, 0) + 1
        else:
            other += 1
    return i18n.message(
        "{count} Relais nicht in der mitgelieferten DOK-Liste, werden selbst gerechnet: {missing} "
        "nur in nicht enthaltenen Datenquellen ({sources}), {other} mit anderem Rufzeichen/Band "
        "oder neu.",
        count=len(unique), missing=len(unique) - other, other=other,
        sources=", ".join(f"{name} {count}" for name, count in sorted(by_source.items())) or "-",
    )


# Watts on 2 m and 70 cm, None where not known.
RadioPowers = tuple[float | None, float | None]


def station_at(
    radio_station: radiohorizon.RadioStation, radio_powers_w: RadioPowers, frequency_mhz: float,
) -> radiohorizon.RadioStation:
    """`radio_station` with the radio's own watts on the band of `frequency_mhz`."""
    watts = (radio_powers_w[0] if 136.0 <= frequency_mhz <= 174.0
             else radio_powers_w[1] if 400.0 <= frequency_mhz <= 520.0 else None)
    return radio_station if watts is None else replace(radio_station, power_w=watts)


def _by_radio_station(
    repeaters: Iterable[Any], radio_station: radiohorizon.RadioStation, radio_powers_w: RadioPowers,
) -> dict[radiohorizon.RadioStation, list[Any]]:
    """The repeaters per station the radio is on their band: each link depends on its own two
    ends only, so a zone with different power per band is the union of its bands."""
    groups: dict[radiohorizon.RadioStation, list[Any]] = {}
    for repeater in repeaters:
        station = station_at(radio_station, radio_powers_w, float(getattr(repeater, "rx_frequency", 0.0) or 0.0))
        groups.setdefault(station, []).append(repeater)
    return groups


@dataclass(frozen=True, init=False)
class ZoneCoverageAssumptions:
    repeater_station: radiohorizon.RadioStation
    radio_station: radiohorizon.RadioStation
    repeater_height_mm: int
    radio_height_mm: int
    # The radio's own watts on 2 m and 70 cm; None: radio_station.power_w counts there.
    radio_powers_w: RadioPowers

    def __init__(
        self, repeater_station: radiohorizon.RadioStation,
        radio_station: radiohorizon.RadioStation,
        repeater_height_m: float, radio_height_m: float, radio_powers_w: RadioPowers = (None, None),
    ):
        object.__setattr__(self, "repeater_station", repeater_station)
        object.__setattr__(self, "radio_station", radio_station)
        object.__setattr__(self, "repeater_height_mm", radiohorizon.meters_to_mm(repeater_height_m))
        object.__setattr__(self, "radio_height_mm", radiohorizon.meters_to_mm(radio_height_m))
        object.__setattr__(self, "radio_powers_w", radio_powers_w)

    @property
    def repeater_height_m(self) -> float:
        return radiohorizon.mm_to_meters(self.repeater_height_mm)

    @property
    def radio_height_m(self) -> float:
        return radiohorizon.mm_to_meters(self.radio_height_mm)


@dataclass(frozen=True)
class _SupportCell:
    cell_id: str
    lat: float
    lon: float


@dataclass(frozen=True)
class _CandidatePlan:
    """Which support cells _evaluate_candidate_inner() would ever touch for one candidate -
    "nearest" (only `nearest_cell`, gate 1 rejected it), "none" (nothing at all, gate 2
    rejected it - a pure analytic rejection with zero DEM/cache lookups: not even a single
    cell could possibly reach the configured minimum quality, so no real reachable hexagon
    can exist), or "full" (every support cell gate 2's own cheap filter left as potentially
    reachable, nearest first - the per-candidate loop stops at the first one that reaches
    the configured quality; the coverage share counts all of them)."""

    kind: str  # "nearest", "none", or "full"
    nearest_cell: _SupportCell | None = None
    fine_cells: tuple[_SupportCell, ...] = ()


def _plan_candidate_cells(
    repeater_lat: float, repeater_lon: float, repeater_ground_elevation_m: float,
    repeater_height_mm: int, radio_height_mm: int,
    support_cells: Sequence[_SupportCell], support_lats: np.ndarray, support_lons: np.ndarray,
    support_elevation_array: np.ndarray,
    lowest_support_elevation_m: float, highest_support_elevation_m: float,
    frequency_mhz: float, maximum_path_loss_db: float,
) -> _CandidatePlan:
    """Computes purely from geometry/link-budget thresholds - NEVER an actual path-loss
    calculation - exactly which support cells a candidate at (repeater_lat, repeater_lon)
    (its own H3-snapped position, i.e. `RepeaterPathLossEvaluator.repeater_lat/.repeater_lon`,
    not its raw database lat/lon) would need evaluated. This is the single source of truth
    both `_evaluate_candidate_inner()` below (the real per-candidate loop) and
    `radiohorizon_precompute.run_rust_jobs_managed()` (the Rust cache-prewarm bridge)
    call - previously the latter carried its own hand-maintained reimplementation of this
    same logic, which repeatedly drifted out of sync (missed gate 1 entirely, then missed
    a third cache-relevant step, the since removed coarse H3-7 pass) - see git
    history. Callers must pass every other argument exactly as `select_repeaters_for_zone()`
    itself computes it (support_lats/support_lons/support_elevation_array parallel-indexed
    to `support_cells`, `maximum_path_loss_db` from the same
    repeater_station/radio_station/minimum_quality_percent, ...) - this function does not
    recompute any of those itself, only the per-candidate decision on top of them."""
    distances_m = radiohorizon.distance_m_batch(
        repeater_lat, repeater_lon, support_lats, support_lons,
    )
    order = np.argsort(distances_m)
    nearest_cell = support_cells[int(order[0])]
    nearest_distance_m = float(distances_m[order[0]])

    # Gate 1: single conservative worst-case elevation reference (not per-cell) - cheaper
    # and cruder than gate 2 below, so checked first; rejecting here means only
    # nearest_cell's own path loss is ever looked up for this candidate, nothing else.
    support_reference_elevation_m = (
        highest_support_elevation_m if repeater_ground_elevation_m < lowest_support_elevation_m
        else lowest_support_elevation_m
    )
    geometric_horizon_m = radiohorizon.geometric_radio_horizon_distance_m(
        repeater_ground_elevation_m + radiohorizon.mm_to_meters(repeater_height_mm),
        radiohorizon.mm_to_meters(radiohorizon.meters_to_mm(support_reference_elevation_m))
        + radiohorizon.mm_to_meters(radio_height_mm),
    )
    if nearest_distance_m > geometric_horizon_m:
        return _CandidatePlan("nearest", nearest_cell=nearest_cell)

    # Gate 2: per-cell free-space-loss-vs-link-budget conservative upper bound. Rejecting
    # here needs NO cache entry at all - a pure analytic rejection, Python touches zero
    # cells (diffraction only adds loss, so a cell failing this can never actually reach the
    # configured minimum quality either - excluding it can never flip the real decision). If
    # NOT EVEN ONE cell could possibly reach it under this generous best-case assumption,
    # no real (finer, more pessimistic) evaluation could ever find a reachable hexagon
    # either - the whole candidate is rejected outright.
    effective_radius = radiohorizon.EARTH_RADIUS_M * radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR
    repeater_absolute_height_m = (
        repeater_ground_elevation_m + radiohorizon.mm_to_meters(repeater_height_mm)
    )
    cell_absolute_heights_m = support_elevation_array + radiohorizon.mm_to_meters(radio_height_mm)
    cell_horizons_m = math.sqrt(
        2.0 * effective_radius * max(0.0, repeater_absolute_height_m)
    ) + np.sqrt(2.0 * effective_radius * np.maximum(0.0, cell_absolute_heights_m))
    safe_distances_km = np.maximum(distances_m / 1000.0, 0.001)
    free_space_losses_db = (
        32.44 + 20.0 * np.log10(safe_distances_km) + 20.0 * math.log10(frequency_mhz)
    )
    potentially_reachable = (
        np.isfinite(cell_absolute_heights_m)
        & (distances_m <= cell_horizons_m)
        & (free_space_losses_db <= maximum_path_loss_db)
    )
    if not bool(np.any(potentially_reachable)):
        return _CandidatePlan("none")

    # Both gates passed: every cell gate 2 left, nearest first (DECISIONS #602: no coarse
    # H3-7 pass any more - the coverage share needs the fine cells anyway).
    possible_indices = np.flatnonzero(potentially_reachable)
    possible_order = possible_indices[np.argsort(distances_m[possible_indices])]
    return _CandidatePlan("full", fine_cells=tuple(support_cells[int(i)] for i in possible_order))


CANDIDATE_PLAN_CACHE_NAME = "radiohorizon-candidate-plan"
CANDIDATE_PLAN_CACHE_VERSION = 1


class _CandidatePlanCache:
    """Persistent per-zone cache of every candidate's planning result ("Relais im Umkreis
    bestimmen": DEM ground height, H3 snap and _plan_candidate_cells()), the slowest step
    left once the path losses themselves are cached - about a second per candidate.

    One JSON file per zone identity: the digest covers everything the plan depends on
    besides the repeater itself (zone support cells, their terrain heights, both antenna
    heights, the maximum path loss, algorithm/cache versions), so changing any of those just
    selects a different file. Inside, entries are keyed by _repeater_key() (callsign,
    frequency, position): a repeater whose data changed in a source update simply misses,
    an unchanged one keeps hitting. Only entries used (read or written) during a run are
    written back, so repeaters that vanished from the sources drop out on their own -
    the "invalidation" on a source-cache update. Cells are stored as indices into
    `support_cells` (the digest pins their order), not as ids, to keep the file small.
    Selection, map previews and the PDF all go through select_repeaters_for_zone(), so
    they share this cache."""

    def __init__(
        self, cache_dir: Path, support_cells: Sequence[_SupportCell],
        support_elevation_array: np.ndarray, repeater_height_mm: int, radio_height_mm: int,
        maximum_path_loss_db: float, keep_unused: bool = False,
    ):
        # coverage_shares() touches a different repeater set than the selection of the same
        # zone (same file): it must not drop the selection's entries on flush.
        self._keep_unused = keep_unused
        payload = {
            "cache_version": CANDIDATE_PLAN_CACHE_VERSION,
            "algorithm_version": ALGORITHM_VERSION,
            "h3_resolution": H3_RESOLUTION,
            # Kept at the removed coarse step's value: the stored plans (fine cells only)
            # are unchanged, and replanning costs about a second per candidate.
            "coarse_h3_resolution": 7,
            "cells": hashlib.sha256(
                ",".join(cell.cell_id for cell in support_cells).encode("utf-8")
            ).hexdigest(),
            "elevations": hashlib.sha256(
                np.ascontiguousarray(support_elevation_array, dtype=np.float64).tobytes()
            ).hexdigest(),
            "repeater_height_mm": repeater_height_mm,
            "radio_height_mm": radio_height_mm,
            "maximum_path_loss_db": round(float(maximum_path_loss_db), 6),
        }
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        self._path = Path(cache_dir) / CANDIDATE_PLAN_CACHE_NAME / f"{digest}.json"
        self._support_cells = support_cells
        self._index_by_id = {cell.cell_id: i for i, cell in enumerate(support_cells)}
        self._lock = threading.Lock()
        self._loaded: dict[str, dict] = {}
        self._used: dict[str, dict] = {}
        self._dirty = False
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if int(data["cache_version"]) == CANDIDATE_PLAN_CACHE_VERSION:
                self._loaded = dict(data["entries"])
        except (OSError, ValueError, KeyError, TypeError):
            self._loaded = {}

    def get(self, repeater: Any) -> "tuple[str, float, float, float, _CandidatePlan] | None":
        key = _repeater_key(repeater)
        with self._lock:
            entry = self._used.get(key) or self._loaded.get(key)
            if entry is None:
                return None
            self._used[key] = entry
        try:
            return (
                str(entry["h3"]), float(entry["slat"]), float(entry["slon"]), float(entry["ground"]),
                self._decode_plan(entry),
            )
        except (KeyError, TypeError, ValueError, IndexError):
            return None

    def put(
        self, repeater: Any, h3_cell_id: str, snapped_lat: float, snapped_lon: float,
        ground_m: float, plan: _CandidatePlan,
    ) -> None:
        entry: dict[str, Any] = {
            "h3": h3_cell_id, "slat": snapped_lat, "slon": snapped_lon, "ground": ground_m,
            "kind": plan.kind,
        }
        if plan.kind == "nearest":
            assert plan.nearest_cell is not None  # guaranteed by kind == "nearest"
            entry["nearest"] = self._index_by_id[plan.nearest_cell.cell_id]
        elif plan.kind == "full":
            entry["fine"] = [self._index_by_id[cell.cell_id] for cell in plan.fine_cells]
        with self._lock:
            self._used[_repeater_key(repeater)] = entry
            self._dirty = True

    def put_raw(
        self, repeater: Any, h3_cell_id: str, snapped_lat: float, snapped_lon: float,
        ground_m: float, kind: str, nearest: int | None, fine: Sequence[int],
    ) -> None:
        """Stores a plan exactly as Rust returned it (indices into the support cells)."""
        entry: dict[str, Any] = {
            "h3": h3_cell_id, "slat": snapped_lat, "slon": snapped_lon, "ground": ground_m,
            "kind": kind,
        }
        if kind == "nearest":
            entry["nearest"] = int(nearest)  # type: ignore[arg-type]
        elif kind == "full":
            entry["fine"] = [int(i) for i in fine]
        with self._lock:
            self._used[_repeater_key(repeater)] = entry
            self._dirty = True

    def raw_entry(self, repeater: Any) -> dict | None:
        """The stored plan entry as is (indices, no decoding) - what the Rust reachability
        run needs; None if this repeater has no cached plan."""
        key = _repeater_key(repeater)
        with self._lock:
            entry = self._used.get(key) or self._loaded.get(key)
            if entry is not None:
                self._used[key] = entry
            return entry

    def has(self, repeater: Any) -> bool:
        key = _repeater_key(repeater)
        with self._lock:
            return key in self._used or key in self._loaded

    def _decode_plan(self, entry: dict) -> _CandidatePlan:
        kind = entry["kind"]
        if kind == "none":
            return _CandidatePlan("none")
        if kind == "nearest":
            return _CandidatePlan("nearest", nearest_cell=self._support_cells[int(entry["nearest"])])
        return _CandidatePlan("full", fine_cells=tuple(self._support_cells[int(i)] for i in entry["fine"]))

    def flush(self) -> None:
        """Writes the entries used/created this run (dropping the rest); a no-op when
        nothing new was computed and nothing dropped out."""
        with self._lock:
            if not self._dirty and set(self._used) == set(self._loaded):
                return
            entries = {**self._loaded, **self._used} if self._keep_unused else dict(self._used)
            data = {"cache_version": CANDIDATE_PLAN_CACHE_VERSION, "entries": entries}
            self._loaded = dict(entries)
            self._dirty = False
        try:
            source_cache.write_atomic(self._path, json.dumps(data, separators=(",", ":")).encode("utf-8"))
        except OSError:
            pass  # purely an optimization


def _rust_prewarm_job(
    repeater: Any, h3_cell_id: str, snapped_lat: float, snapped_lon: float,
    repeater_height_m: float, radio_height_m: float, cells: Sequence[_SupportCell],
    ground_m: float,
) -> dict[str, Any]:
    return {
        "label": (
            f"{repeater.callsign} {float(repeater.rx_frequency):.5f} MHz "
            f"at {radio_height_m:g} m (prewarm)"
        ),
        "frequency_mhz": repeaters_module.propagation_frequency_mhz(float(repeater.rx_frequency)),
        "repeater_h3_cell": h3_cell_id,
        "repeater_snapped_lat": snapped_lat,
        "repeater_snapped_lon": snapped_lon,
        "repeater_raw_lat": float(repeater.latitude),
        "repeater_raw_lon": float(repeater.longitude),
        "repeater_ground_height_mm": radiohorizon.meters_to_mm(ground_m),
        "repeater_height_m": repeater_height_m,
        "radio_height_m": radio_height_m,
        "cells": [{"cell_id": cell.cell_id, "lat": cell.lat, "lon": cell.lon} for cell in cells],
    }


def _plan_missing_candidates_in_rust(
    zone_name: str,
    outside_repeaters: Sequence[Any],
    plan_cache: "_CandidatePlanCache",
    support_cells: Sequence[_SupportCell],
    support_lats: np.ndarray, support_lons: np.ndarray, support_elevation_array: np.ndarray,
    lowest_support_elevation_m: float, highest_support_elevation_m: float,
    repeater_height_mm: int, radio_height_mm: int, maximum_path_loss_db: float,
    dem_cache_dir: Path, user_agent: str, worker_count: int,
    report: Callable[[str], None], warn: Callable[[str], None],
    emit: Callable[..., None], cancel_event: threading.Event | None,
) -> None:
    """Plans every candidate that is not in the plan cache yet in ONE parallel Rust run
    (`radiohorizon_precompute --plan`) and stores the results in `plan_cache`. Best-effort:
    whatever Rust does not deliver (binary missing, failure, a candidate without terrain
    data) is planned by the Python code that follows, exactly as before. Python only does
    the cheap H3 snap per candidate; ground height and the gate/cell selection run in Rust."""
    missing = [r for r in outside_repeaters if not plan_cache.has(r)]
    if not missing:
        return
    try:
        import radiohorizon_precompute

        if not radiohorizon_precompute.rust_binary_available():
            return
        snapped: dict[int, tuple[str, float, float]] = {}
        candidates = []
        for index, repeater in enumerate(missing):
            h3_cell_id, snapped_lat, snapped_lon = _h3_cell_and_center(
                float(repeater.latitude), float(repeater.longitude)
            )
            snapped[index] = (h3_cell_id, snapped_lat, snapped_lon)
            candidates.append({
                "id": index,
                "raw_lat": float(repeater.latitude), "raw_lon": float(repeater.longitude),
                "snapped_lat": snapped_lat, "snapped_lon": snapped_lon,
                "frequency_mhz": repeaters_module.propagation_frequency_mhz(
                    float(repeater.rx_frequency)
                ),
            })
        request = {
            "dem_cache_dir": str(dem_cache_dir), "user_agent": user_agent,
            "threads": worker_count,
            "repeater_height_mm": repeater_height_mm, "radio_height_mm": radio_height_mm,
            "maximum_path_loss_db": float(maximum_path_loss_db),
            "lowest_support_elevation_m": float(lowest_support_elevation_m),
            "highest_support_elevation_m": float(highest_support_elevation_m),
            "support_lats": support_lats.tolist(), "support_lons": support_lons.tolist(),
            "support_elevations": [
                None if not np.isfinite(value) else float(value) for value in support_elevation_array
            ],
            "candidates": candidates,
        }
        already_planned = len(outside_repeaters) - len(missing)
        total = len(outside_repeaters)
        report(
            f"Zone {zone_name}: {len(missing)} of {total} candidates are planned in parallel in Rust "
            f"({already_planned} from the planning cache)."
        )
        results = radiohorizon_precompute.run_rust_plan(
            request,
            progress=lambda done, _count: emit("preparation", already_planned + done, total),
            cancel_event=cancel_event,
        )
        if results is None:
            if not (cancel_event is not None and cancel_event.is_set()):
                warn(f"Zone {zone_name}: Rust planning not available; Python plans the candidates.")
            return
        for index, repeater in enumerate(missing):
            event = results.get(index)
            if event is None or event.get("status") != "ok":
                continue  # no terrain data / error: the Python path decides (and reports)
            h3_cell_id, snapped_lat, snapped_lon = snapped[index]
            plan_cache.put_raw(
                repeater, h3_cell_id, snapped_lat, snapped_lon, float(event["ground_m"]),
                str(event["kind"]), event.get("nearest"), event.get("fine") or (),
            )
    except Exception as exc:  # noqa: BLE001 - best-effort speed-up, Python planning follows
        warn(f"Zone {zone_name}: Rust planning skipped ({exc}).")


def _evaluate_candidates_in_rust(
    candidates: Sequence[tuple[int, float, Any]],
    plan_cache: "_CandidatePlanCache",
    support_cells: Sequence[_SupportCell],
    repeater_height_mm: int, radio_height_mm: int, minimum_quality_percent: float,
    repeater_tx_eirp_dbm: float, radio_rx_gain_db: float, radio_rx_sensitivity_dbm: float,
    radio_tx_eirp_dbm: float, repeater_rx_gain_db: float, repeater_rx_sensitivity_dbm: float,
    cache_dir: Path, worker_count: int, phase_progress: ProgressSink | None,
    cancel_event: threading.Event | None, warn: Callable[[str], None],
    zone_name: str,
) -> dict[int, tuple[str, dict[str, Any]]]:
    """Decides reachability for every candidate that has a cached plan in ONE parallel Rust run
    (`radiohorizon_precompute --evaluate`): it reads the path losses the prewarm just wrote and
    applies the same quality rule as `_evaluate_candidate_inner()`. Returns
    {candidate_index: (plan kind, Rust verdict)}; candidates missing from it (no plan, Rust
    unavailable or failed) are evaluated by the Python code exactly as before."""
    try:
        import radiohorizon_precompute

        if not radiohorizon_precompute.rust_binary_available():
            return {}
        request_candidates = []
        kinds: dict[int, str] = {}
        for candidate_index, _boundary_distance, repeater in candidates:
            stored = plan_cache.raw_entry(repeater)
            if stored is None:
                continue
            kind = str(stored["kind"])
            entry: dict[str, Any] = {
                "id": candidate_index, "h3_cell": stored["h3"],
                "ground_mm": radiohorizon.meters_to_mm(float(stored["ground"])),
                "frequency_mhz": repeaters_module.propagation_frequency_mhz(
                    float(repeater.rx_frequency)
                ),
                "kind": kind,
            }
            if kind == "nearest":
                entry["nearest"] = int(stored["nearest"])
            elif kind == "full":
                entry["fine"] = stored["fine"]
            request_candidates.append(entry)
            kinds[candidate_index] = kind
        if not request_candidates:
            return {}
        request = {
            "cache_dir": str(cache_dir),
            "preload_dir": str(PRELOAD_CACHE_DIR) if PRELOAD_CACHE_DIR.is_dir() else None,
            "threads": worker_count,
            "algorithm_version": ALGORITHM_VERSION, "sample_spacing_m": 100.0,
            "effective_earth_radius_factor": radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR,
            "failed_link_retry_after_s": FAILED_LINK_RETRY_AFTER_S,
            "failed_link_path_loss_db": FAILED_LINK_PATH_LOSS_DB,
            "repeater_height_mm": repeater_height_mm, "radio_height_mm": radio_height_mm,
            "minimum_quality_percent": float(minimum_quality_percent),
            "batch_size": _CANDIDATE_CELL_BATCH_SIZE,
            "repeater_tx_eirp_dbm": repeater_tx_eirp_dbm, "radio_rx_gain_db": radio_rx_gain_db,
            "radio_rx_sensitivity_dbm": radio_rx_sensitivity_dbm,
            "radio_tx_eirp_dbm": radio_tx_eirp_dbm, "repeater_rx_gain_db": repeater_rx_gain_db,
            "repeater_rx_sensitivity_dbm": repeater_rx_sensitivity_dbm,
            "support_cell_ids": [cell.cell_id for cell in support_cells],
            "candidates": request_candidates,
        }
        total = len(candidates)
        results = radiohorizon_precompute.run_rust_evaluate(
            request,
            progress=lambda done, _count: (
                phase_progress(ZoneProgress("reachability", done, total))
                if phase_progress is not None else None
            ),
            cancel_event=cancel_event,
        )
        if results is None:
            if not (cancel_event is not None and cancel_event.is_set()):
                warn(f"Zone {zone_name}: Rust reachability check not available; Python checks.")
            return {}
        return {index: (kinds[index], event) for index, event in results.items() if index in kinds}
    except Exception as exc:  # noqa: BLE001 - best-effort speed-up, Python evaluation follows
        warn(f"Zone {zone_name}: Rust reachability check skipped ({exc}).")
        return {}


def _prewarm_via_rust(
    zone_name: str,
    outside_repeaters: Sequence[Any],
    support_cells: Sequence[_SupportCell],
    support_lats: np.ndarray, support_lons: np.ndarray,
    support_elevation_array: np.ndarray,
    lowest_support_elevation_m: float, highest_support_elevation_m: float,
    repeater_height_m: float, radio_height_m: float,
    repeater_height_mm: int, radio_height_mm: int,
    maximum_path_loss_db: float,
    elevations: Any, cache_dir: Path, report: Callable[[str], None],
    cancel_event: threading.Event | None = None,
    phase_progress: ProgressSink | None = None,
    warning: Callable[[str], None] | None = None,
    plan_cache: "_CandidatePlanCache | None" = None,
) -> None:
    """Best-effort: fills radiohorizon-path-loss with every link the real per-candidate
    loop below (`_evaluate_candidate_inner()`) is about to need, via the Rust
    `radiohorizon_precompute` binary if one happens to be built, in one Rust run: the
    nearest cell of a gate-1 candidate and every uncached cell of a "full" plan - from
    `_plan_candidate_cells()`, the single function both this and that loop call, so the two
    can never silently disagree about what a candidate needs. All plan cells, not just until
    the first reaching one: the coverage share counts every one of them (DECISIONS #602).

    Any failure anywhere in here is caught and reported via `report()`, never raised - this
    function itself never fails the zone check. It is, however, the ONLY thing that can
    ever fill radiohorizon-path-loss now (Python no longer computes a link itself - see
    MissingPathLossCacheError's own docstring): a link this best-effort pass never covers
    (missing binary, a failed/cancelled Rust run, a genuine desync) surfaces downstream as
    that exception, skipping the affected repeater rather than being computed live.
    `cancel_event` (optional, see select_repeaters_for_zone()'s own
    docstring) stops the planning loop early and is forwarded into every
    `run_rust_jobs_managed()` call so a long-running Rust subprocess gets killed promptly instead of
    finishing its whole job list first - the actual ZoneCheckCancelled is raised by the
    caller after this returns, never here (this function itself never raises)."""
    warn = warning or report
    stages: set[str] = set()
    preparation_finished = False
    preparation_failed = False
    planned_count = 0

    def emit(
        stage: str, done: int = 0, total: int = 0, status: str = "running",
        cached_link_count: int = 0, calculated_link_count: int = 0,
    ) -> None:
        if phase_progress is not None:
            phase_progress(ZoneProgress(
                stage, done, total, status,
                cached_link_count=cached_link_count, calculated_link_count=calculated_link_count,
            ))

    try:
        import radiohorizon_precompute
    except Exception as exc:  # noqa: BLE001 - best-effort prewarm, never fatal
        preparation_failed = True
        warn(f"Zone {zone_name}: Rust cache prewarm skipped ({exc}).")
        emit("preparation", status="done")
        emit("jobs", status="skipped")
        emit("prewarm", status="skipped")
        return
    try:
        if not outside_repeaters or not radiohorizon_precompute.rust_binary_available():
            return
        dem_config = getattr(elevations, "config", None)
        if dem_config is None:
            return  # only copernicus_dem.CopernicusDem exposes this
        dem_cache_dir = dem_config.cache_dir
        user_agent = dem_config.user_agent()

        def run_stage(stage: str, jobs: list[dict[str, Any]]) -> bool:
            stages.add(stage)
            total = sum(len(job["cells"]) for job in jobs)
            # (already cached, newly calculated) links as counted by Rust while it works.
            counts = [0, 0]
            emit(stage, total=total, status="running" if jobs else "skipped")
            if not jobs:
                return True
            stage_label = i18n.english(PHASE_LABELS.get(stage, stage))
            success = radiohorizon_precompute.run_rust_jobs_managed(
                jobs, None, cache_dir, dem_cache_dir, user_agent,
                progress=lambda line: report(f"Zone {zone_name}: {stage_label}: {line}"),
                cancel_event=cancel_event,
                link_stats=lambda hits, calculated: counts.__setitem__(slice(0, 2), [hits, calculated]),
                phase_progress=lambda done, count, status: emit(
                    stage, done, count, status,
                    cached_link_count=counts[0], calculated_link_count=counts[1],
                ),
            )
            if success:
                emit(
                    stage, total, total, "done",
                    cached_link_count=counts[0], calculated_link_count=counts[1],
                )
            else:
                warn(f"Zone {zone_name}: {stage_label} incomplete; Python fills in the missing values.")
                emit(
                    stage, total=total, status="partial",
                    cached_link_count=counts[0], calculated_link_count=counts[1],
                )
            return success

        emit("preparation", total=len(outside_repeaters))

        # This planning loop itself needs one real elevation() lookup per candidate (see
        # _plan_candidate_cells()'s own docstring) - for a large GEO zone's candidate list
        # (can be well over a thousand, unlike a DOK zone's tighter own candidate filter)
        # this alone can take a real while, especially the first time it touches DEM tiles
        # for territory nothing has downloaded yet. That cost is network-bound (fetching
        # not-yet-cached DEM tiles), not CPU-bound, and different candidates typically need
        # different, independent tiles - confirmed live: a sequential version of this loop
        # measurably bottlenecked on exactly that, one tile fetch at a time, despite
        # `elevations` (copernicus_dem.CopernicusDem) being explicitly designed to let many
        # threads download/decode different tiles concurrently (see its own docstring and
        # _evaluate_candidate_inner()'s identical reasoning for the real per-candidate
        # loop below). A thread pool here - not Rust - is the right fix: Rust would decode
        # a tile faster once downloaded, but cannot make a slow network fetch itself any
        # faster, and moving this planning step's geometry/H3 logic to Rust would drag H3
        # into it too (this codebase deliberately keeps that out of Rust, see
        # rust/radiohorizon_precompute's own protocol.rs docstring).
        report(
            f"Zone {zone_name}: preparing Rust prewarm for {len(outside_repeaters)} candidates "
            "(querying terrain heights) …"
        )

        def plan_one(repeater: Any) -> tuple[Any, str, float, float, float, _CandidatePlan] | None:
            # One candidate's own elevation()/plan failure (network hiccup fetching a new
            # DEM tile, a genuinely bad coordinate, ...) must not abort prewarming every
            # OTHER candidate - confirmed live: a wide, multi-country GEO zone candidate
            # list is exactly where this fires.
            try:
                cached_plan = plan_cache.get(repeater) if plan_cache is not None else None
                if cached_plan is not None:
                    h3_cell_id, snapped_lat, snapped_lon, ground_m, plan = cached_plan
                    return repeater, h3_cell_id, snapped_lat, snapped_lon, ground_m, plan
                ground_m = elevations.elevation(float(repeater.latitude), float(repeater.longitude))
                if ground_m is None:
                    return None
                h3_cell_id, snapped_lat, snapped_lon = _h3_cell_and_center(
                    float(repeater.latitude), float(repeater.longitude)
                )
                frequency_mhz = repeaters_module.propagation_frequency_mhz(float(repeater.rx_frequency))
                plan = _plan_candidate_cells(
                    snapped_lat, snapped_lon, ground_m, repeater_height_mm, radio_height_mm,
                    support_cells, support_lats, support_lons,
                    support_elevation_array,
                    lowest_support_elevation_m, highest_support_elevation_m,
                    frequency_mhz, maximum_path_loss_db,
                )
                if plan_cache is not None:
                    plan_cache.put(repeater, h3_cell_id, snapped_lat, snapped_lon, ground_m, plan)
            except Exception as exc:  # noqa: BLE001 - one bad candidate must not sink the rest
                warn(
                    f"Zone {zone_name}: Rust prewarm preparation: {repeater.callsign} "
                    f"skipped ({exc})."
                )
                return None
            return repeater, h3_cell_id, snapped_lat, snapped_lon, ground_m, plan

        planning_progress_due = _time_gated(interval_s=1.0)
        planning_log_due = _time_gated()
        prewarm_jobs: list[dict[str, Any]] = []
        # (repeater, h3_cell_id, snapped_lat, snapped_lon, ground_m, plan) for every
        # candidate with a "full" plan.
        full_plans: list[tuple[Any, str, float, float, float, _CandidatePlan]] = []
        # Same 64 MiB/worker override _evaluate_candidate_inner()'s own pool uses (see
        # _coverage_worker_count()'s own docstring) - these threads likewise share one
        # CopernicusDem instance rather than each holding a full separate tile cache.
        worker_count = _coverage_worker_count(len(outside_repeaters), bytes_per_worker=64 * 1024**2)
        if plan_cache is not None:
            _plan_missing_candidates_in_rust(
                zone_name, outside_repeaters, plan_cache, support_cells, support_lats, support_lons,
                support_elevation_array, lowest_support_elevation_m, highest_support_elevation_m,
                repeater_height_mm, radio_height_mm, maximum_path_loss_db, dem_cache_dir,
                user_agent, worker_count, report, warn, emit, cancel_event,
            )
        planned_count = 0
        # When every plan is already there (Rust just planned them, or an earlier run cached
        # them) the loop below no longer plans anything: it only decodes the plans and builds
        # the Rust jobs from them - its own phase "jobs", not a second "preparation".
        plans_ready = plan_cache is not None and all(plan_cache.has(r) for r in outside_repeaters)
        loop_phase = "jobs" if plans_ready else "preparation"
        if plans_ready:
            stages.add("jobs")
            emit("preparation", len(outside_repeaters), len(outside_repeaters), "done")
            emit("jobs", total=len(outside_repeaters))
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="rust-prewarm-plan") as executor:
            futures = [executor.submit(plan_one, repeater) for repeater in outside_repeaters]
            for future in as_completed(futures):
                if cancel_event is not None and cancel_event.is_set():
                    break  # caller raises ZoneCheckCancelled once this function returns
                planned_count += 1
                if planning_progress_due() or planned_count == len(outside_repeaters):
                    emit(loop_phase, planned_count, len(outside_repeaters))
                if planning_log_due() or planned_count == len(outside_repeaters):
                    report(
                        f"Zone {zone_name}: Rust prewarm preparation: "
                        f"{planned_count}/{len(outside_repeaters)} candidates checked."
                    )
                result = future.result()
                if result is None:
                    continue
                repeater, h3_cell_id, snapped_lat, snapped_lon, ground_m, plan = result
                if plan.kind == "nearest":
                    assert plan.nearest_cell is not None  # guaranteed by kind == "nearest"
                    prewarm_jobs.append(_rust_prewarm_job(
                        repeater, h3_cell_id, snapped_lat, snapped_lon,
                        repeater_height_m, radio_height_m, [plan.nearest_cell], ground_m,
                    ))
                elif plan.kind == "full":
                    full_plans.append((repeater, h3_cell_id, snapped_lat, snapped_lon, ground_m, plan))
                # plan.kind == "none" -> Python itself touches no cache entry either, nothing to do.

        if plan_cache is not None and not (cancel_event is not None and cancel_event.is_set()):
            plan_cache.flush()
        preparation_finished = True
        emit(loop_phase, planned_count, len(outside_repeaters),
             "done" if planned_count == len(outside_repeaters) else "partial")

        # Only cells Rust would actually have to compute go into a job: a cell that is
        # already cached (or has a fresh recorded failure) would just be skipped over by
        # Rust anyway, but building, hashing and sending hundreds of thousands of such
        # cells made a fully cached re-run take many seconds for nothing. Read straight from
        # disk, bypassing _repeater_path_loss_cache()'s in-memory copy, which may predate
        # another process's writes.
        uncached_progress_due = _time_gated()
        now = time.time()
        for index, (repeater, h3_cell_id, snapped_lat, snapped_lon, ground_m, plan) in enumerate(full_plans):
            if cancel_event is not None and cancel_event.is_set():
                return
            digest = _repeater_cache_key(
                h3_cell_id, radiohorizon.meters_to_mm(ground_m), float(repeater.rx_frequency),
                repeater_height_mm, radio_height_mm,
            )
            missing_cells = _uncached_cells(Path(cache_dir), digest, plan.fine_cells, now)
            if missing_cells:
                prewarm_jobs.append(_rust_prewarm_job(
                    repeater, h3_cell_id, snapped_lat, snapped_lon,
                    repeater_height_m, radio_height_m, missing_cells, ground_m,
                ))
            if uncached_progress_due():
                report(
                    f"Zone {zone_name}: uncached links determined: "
                    f"{index + 1}/{len(full_plans)} candidates checked."
                )
        run_stage("prewarm", prewarm_jobs)
    except Exception as exc:  # noqa: BLE001 - best-effort prewarm, never fatal
        preparation_failed = True
        warn(f"Zone {zone_name}: Rust cache prewarm skipped ({exc}).")

    finally:
        if not preparation_finished:
            emit("preparation", planned_count, len(outside_repeaters) if planned_count else 0,
                 "partial" if planned_count or preparation_failed or (
                     cancel_event is not None and cancel_event.is_set()
                 ) else "done")
        for stage in ("jobs", "prewarm"):
            if stage not in stages:
                emit(stage, status="skipped")


def _station_from_config(data: dict, default: radiohorizon.RadioStation) -> radiohorizon.RadioStation:
    return radiohorizon.RadioStation(
        power_mode=data.get("power_mode", default.power_mode),
        power_w=float(data.get("power_w", default.power_w)),
        cable_loss_db=float(data.get("cable_loss_db", default.cable_loss_db)),
        antenna_gain_dbi=float(data.get("antenna_gain_dbi", default.antenna_gain_dbi)),
        receiver_sensitivity_dbm=float(
            data.get("receiver_sensitivity_dbm", default.receiver_sensitivity_dbm)
        ),
    )


def uses_radio_power(device: dict[str, Any]) -> bool:
    """Whether a "radiohorizon_device" block takes the radio's own highest power: what its
    "radio_power" says, without it only as long as "power_w" is the untouched 5 W (owner: a
    power the user entered counts). Only where antenna and cable are given; ERP or EIRP
    already is the radiated power."""
    station = _station_from_config(device.get("station") or {}, radiohorizon.HANDHELD_PRESET)
    if station.power_mode != "components":
        return False
    chosen = device.get("radio_power")
    return bool(chosen) if chosen is not None else station.power_w == radiohorizon.HANDHELD_PRESET.power_w


def merged_radio_device(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """A codeplug's own "radiohorizon_device" block over the global one."""
    merged = {**base, **override}
    if "radio_power" not in override and "power_w" in (override.get("station") or {}):
        merged.pop("radio_power", None)  # the codeplug's own watts, not the global switch
    merged["station"] = {**dict(base.get("station") or {}), **dict(override.get("station") or {})}
    return merged


def radio_powers(definition: dict[str, Any] | None) -> RadioPowers:
    """The highest level of the codeplug entry's radio in watts on 2 m and 70 cm."""
    import device_models

    model = device_models.device_model(
        str((definition or {}).get("manufacturer") or ""), str((definition or {}).get("model") or ""))
    levels = getattr(model, "power_levels", ())
    return (levels[-1].vhf, levels[-1].uhf) if levels else (None, None)


def _codeplug_definition(cpgen_config: Any, codeplug: Any) -> dict[str, Any] | None:
    """The codeplug's own raw entry when its own settings count (expert mode), else None."""
    return _codeplug_entry(cpgen_config, codeplug) if getattr(cpgen_config, "expert_mode", True) else None


def _codeplug_entry(cpgen_config: Any, codeplug: Any) -> dict[str, Any] | None:
    for definition in getattr(cpgen_config, "codeplug_definitions", ()):
        if (
            str(definition.get("callsign") or "").strip().casefold()
            == str(getattr(codeplug, "callsign", "")).strip().casefold()
            and str(definition.get("device_id") or "") == str(getattr(codeplug, "device_id", ""))
        ):
            return definition
    return None


def coverage_assumptions(cpgen_config: Any, codeplug: Any) -> ZoneCoverageAssumptions:
    """Resolve the same global/per-codeplug Radio Horizon assumptions as the GUI dialog."""
    general = dict(getattr(cpgen_config, "radiohorizon_settings", {}) or {})
    repeater = {
        "antenna_height_m": general.get("repeater_antenna_height_m", 20.0),
        "station": dict(general.get("repeater") or {}),
    }
    device = dict(getattr(cpgen_config, "radiohorizon_device_settings", {}) or {})
    if not device:
        device = {
            "antenna_height_m": general.get("radio_antenna_height_m", 2.0),
            "station": dict(general.get("radio") or {}),
        }
    definition = _codeplug_definition(cpgen_config, codeplug)
    if definition is not None:
        override = dict(definition.get("radiohorizon_device") or {})
        repeater_override = dict(definition.get("radiohorizon_repeater") or {})
        device = merged_radio_device(device, override)
        repeater = {**repeater, **repeater_override}
        repeater["station"] = {
            **dict(general.get("repeater") or {}),
            **dict(repeater_override.get("station") or {}),
        }
    _height_preset, radio_height_m = radiohorizon.resolve_radio_antenna_height(
        general, device
    )
    return ZoneCoverageAssumptions(
        repeater_station=_station_from_config(repeater.get("station") or {}, radiohorizon.REPEATER_PRESET),
        radio_station=_station_from_config(device.get("station") or {}, radiohorizon.HANDHELD_PRESET),
        repeater_height_m=float(repeater.get("antenna_height_m", 20.0)),
        radio_height_m=radio_height_m,
        radio_powers_w=(radio_powers(_codeplug_entry(cpgen_config, codeplug)) if uses_radio_power(device)
                        else (None, None)),
    )


@functools.lru_cache(maxsize=1)
def shipped_list_assumptions() -> ZoneCoverageAssumptions:
    """A new user's Radio Horizon values, whose antenna heights the shipped DOK list
    (dok_reachability.py) is built with."""
    import config

    return coverage_assumptions(config.CpgenConfig.from_dict({}), None)


def shipped_list_reaches(
    repeater_station: radiohorizon.RadioStation, radio_station: radiohorizon.RadioStation,
    minimum_quality_percent: float = DEFAULT_MIN_DIRECTION_QUALITY_PERCENT,
) -> bool:
    """Whether the shipped DOK list knows every link these stations can use. It serves any power,
    antenna and quality, only not a better link than the one it was built up to."""
    import dok_reachability

    limit_db = dok_reachability.shipped_limit_db()
    return limit_db is not None and maximum_link_loss_db(
        repeater_station, radio_station, minimum_quality_percent) <= limit_db + LINK_LOSS_TOLERANCE_DB


def shipped_list_serves(assumptions: ZoneCoverageAssumptions) -> bool:
    """Whether the shipped DOK list decides everything it knows for these values."""
    default = shipped_list_assumptions()
    return (
        (assumptions.repeater_height_mm, assumptions.radio_height_mm)
        == (default.repeater_height_mm, default.radio_height_mm)
        and all(shipped_list_reaches(
            assumptions.repeater_station, station_at(assumptions.radio_station, assumptions.radio_powers_w, mhz),
        ) for mhz in (145.0, 435.0))
    )


def shipped_list_mismatches(cpgen_config: Any, codeplug: Any) -> list[dict[str, Any]]:
    """i18n.messages naming each Radio Horizon parameter of `codeplug` that keeps the shipped
    DOK list (dok_reachability.py) from serving its DOK/Distrikt zones - the list holds only
    a new user's defaults, any other value means computing every cell. Empty when nothing
    differs or the codeplug has no DOK/Distrikt zone with coverage. Owner: shown in the
    calculation and generation windows, with a button to reset (DECISIONS #571)."""
    import config
    import i18n

    filters = dict(getattr(codeplug, "zone_filters", None) or {})
    zones = [("dok", str(name)) for name in filters.get("dok_zones") or []]
    zones += [("distrikt", str(name)) for name in filters.get("dok_distrikt_zones") or []]
    for kind, names in (filters.get("included_global_coverage") or {}).items():
        if kind in ("dok", "distrikt"):
            zones += [(kind, str(name)) for name in names]
    qualities = {
        quality for quality in (config.zone_coverage_quality(filters, kind, name) for kind, name in zones)
        if quality is not None
    }
    if not qualities:
        return []
    default = shipped_list_assumptions()
    own = coverage_assumptions(cpgen_config, codeplug)
    # Owner: name for each value whether the codeplug's own setting or the global one is
    # meant - the same rule config_tools.reset_radio_parameters() writes by (DECISIONS #574).
    definition = _codeplug_definition(cpgen_config, codeplug) or {}
    own_zones = definition.get("zones")
    if not isinstance(own_zones, dict):
        own_zones = {}

    def scoped(text: dict[str, Any], local: bool) -> dict[str, Any]:
        return i18n.message("{text} ({scope})", text=text, scope=i18n.message("lokal" if local else "global"))

    device_local = bool(definition.get("radiohorizon_device"))
    repeater_local = bool(definition.get("radiohorizon_repeater"))
    found: list[dict[str, Any]] = []
    for attribute, template, local in (
        ("repeater_height_mm", "Antennenhöhe Relais {value} m statt {default} m", repeater_local),
        ("radio_height_mm", "Antennenhöhe Funkgerät {value} m statt {default} m", device_local),
    ):
        if getattr(own, attribute) != getattr(default, attribute):
            found.append(scoped(i18n.message(
                template, value=f"{getattr(own, attribute) / 1000:g}", default=f"{getattr(default, attribute) / 1000:g}",
            ), local))
    # Power, antennas and quality matter only where they make a better link than the list knows.
    stations = [station_at(own.radio_station, own.radio_powers_w, mhz) for mhz in (145.0, 435.0)]
    if not all(shipped_list_reaches(own.repeater_station, station, quality)
               for station in stations for quality in qualities):
        if own.repeater_station != default.repeater_station:
            found.append(scoped(i18n.message("Sendeleistung/Antenne der Relais weichen vom Standard ab"), repeater_local))
        if own.radio_station != default.radio_station:
            found.append(scoped(i18n.message("Sendeleistung/Antenne des Funkgeräts weichen vom Standard ab"), device_local))
        other = sorted(quality for quality in qualities if quality < DEFAULT_MIN_DIRECTION_QUALITY_PERCENT)
        if other:
            found.append(scoped(i18n.message(
                "Mindestqualität {value} % statt {default} %",
                value=", ".join(f"{quality:g}" for quality in other),
                default=f"{DEFAULT_MIN_DIRECTION_QUALITY_PERCENT:g}",
            ), "coverage_min_quality_percent" in own_zones))
    return found


# Rough box around Germany, for expensive_zone_hints() only - a hint, not a border test.
_GERMANY_BOX = (47.2, 55.1, 5.8, 15.1)


def _point_in_germany(point: Any) -> bool | None:
    """True/False for a geo-zone point ((lat, lon), "lat, lon" or "Place, Country"); None
    when the text names no country."""
    if isinstance(point, (list, tuple)) and len(point) == 2:
        lat, lon = point
    else:
        text = str(point)
        try:
            lat, lon = (float(value) for value in text.split(","))
        except ValueError:
            if "," not in text:
                return None
            return text.rsplit(",", 1)[1].strip().casefold() in ("germany", "deutschland")
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    south, north, west, east = _GERMANY_BOX
    return south <= lat <= north and west <= lon <= east


def expensive_zone_hints(codeplug: Any) -> list[dict[str, Any]]:
    """i18n.messages for each geo zone of `codeplug` whose radio coverage is computed here
    rather than taken from the shipped DOK list, with what to do instead. Owner: warn in the
    calculation and generation windows about computing-intensive zones, Germany (precomputed
    OV cells) apart from abroad, and suggest an OV zone with neighbours instead of a geo zone.
    OV/Distrikt zones off the shipped list are shipped_list_mismatches()' business."""
    import config
    import i18n

    filters = dict(getattr(codeplug, "zone_filters", None) or {})
    hints: list[dict[str, Any]] = []
    for entry in filters.get("geo_zones") or []:
        if not isinstance(entry, dict) or not entry.get("enabled", True):
            continue
        name = str(entry.get("name") or "?")
        if config.zone_coverage_quality(filters, "geo", name) is None:
            continue
        located = {_point_in_germany(point) for point in entry.get("points") or []}
        if located == {True}:
            hints.append(i18n.message(
                "Geo-Zone „{zone}“: cpgen muss erst ausrechnen, welche Relais in diesem Gebiet "
                "erreichbar sind. Das kann beim ersten Mal lange dauern, danach ist das "
                "Ergebnis gespeichert. Schneller geht es mit einer Zone für einen Ortsverband "
                "(DOK) und seine Nachbarn, Tab „DOK-Zonen (Voronoi)“: Dafür bringt cpgen meist "
                "schon fertige Ergebnisse mit.",
                zone=name,
            ))
        elif True in located:
            hints.append(i18n.message(
                "Geo-Zone „{zone}“ (Deutschland und Ausland): cpgen muss erst ausrechnen, "
                "welche Relais in diesem Gebiet erreichbar sind. Das kann beim ersten Mal lange "
                "dauern, danach ist das Ergebnis gespeichert. Schneller geht es so: für den "
                "deutschen Teil eine Zone für einen Ortsverband (DOK) und seine Nachbarn "
                "nehmen, für das Ausland eine kleinere Geo-Zone.",
                zone=name,
            ))
        else:
            hints.append(i18n.message(
                "Geo-Zone „{zone}“ (Ausland): cpgen muss erst ausrechnen, welche Relais in "
                "diesem Gebiet erreichbar sind. Das kann beim ersten Mal lange dauern, danach "
                "ist das Ergebnis gespeichert. Schneller geht es mit einer kleineren Zone oder "
                "ohne Funkabdeckung für diese Zone.",
                zone=name,
            ))
    return hints


def _project(lat: float, lon: float, origin_lat: float, origin_lon: float) -> tuple[float, float]:
    radius = radiohorizon.EARTH_RADIUS_M
    longitude_delta = (lon - origin_lon + 180.0) % 360.0 - 180.0
    return (
        math.radians(longitude_delta) * radius * math.cos(math.radians(origin_lat)),
        math.radians(lat - origin_lat) * radius,
    )


def _project_points(
    lats: np.ndarray, lons: np.ndarray, origin_lat: float, origin_lon: float,
) -> np.ndarray:
    """_project() for many points at once, one x/y row each - the same arithmetic, so the
    same doubles."""
    radius = radiohorizon.EARTH_RADIUS_M
    longitude_delta = (lons - origin_lon + 180.0) % 360.0 - 180.0
    return np.column_stack((
        np.radians(longitude_delta) * radius * math.cos(math.radians(origin_lat)),
        np.radians(lats - origin_lat) * radius,
    ))


def _unproject(x: float, y: float, origin_lat: float, origin_lon: float) -> tuple[float, float]:
    radius = radiohorizon.EARTH_RADIUS_M
    longitude = origin_lon + math.degrees(x / (radius * math.cos(math.radians(origin_lat))))
    return (
        origin_lat + math.degrees(y / radius),
        (longitude + 180.0) % 360.0 - 180.0,
    )


def _mean_longitude(longitudes: Iterable[float]) -> float:
    """Circular mean keeps a zone crossing ±180° local instead of spanning the world."""
    radians = [math.radians(float(longitude)) for longitude in longitudes]
    return math.degrees(math.atan2(
        sum(math.sin(value) for value in radians),
        sum(math.cos(value) for value in radians),
    ))


def _repeater_key(repeater: Any) -> str:
    return "|".join(
        (
            str(getattr(repeater, "callsign", "")).casefold(),
            f"{float(getattr(repeater, 'rx_frequency', 0.0)):.5f}",
            f"{float(getattr(repeater, 'latitude')):.6f}",
            f"{float(getattr(repeater, 'longitude')):.6f}",
        )
    )


class _CandidateSet:
    """The repeaters a zone is checked against, deduplicated, with what every part of the
    zone asks about each of them: built once per zone instead of once per part (up to 40
    parts, thousands of repeaters; DECISIONS #691). Positions into `repeaters` stand for
    the repeaters everywhere below."""

    def __init__(self, repeaters: Iterable[Any]):
        by_key = {
            _repeater_key(repeater): repeater for repeater in repeaters
            if getattr(repeater, "latitude", None) is not None
            and getattr(repeater, "longitude", None) is not None
            and float(getattr(repeater, "rx_frequency", 0.0)) > 0
        }
        self.keys: list[str] = list(by_key)
        self.repeaters: list[Any] = list(by_key.values())
        self.lats = np.array([float(repeater.latitude) for repeater in self.repeaters], dtype=np.float64)
        self.lons = np.array([float(repeater.longitude) for repeater in self.repeaters], dtype=np.float64)
        # Positions in key order and back: a result kept in RAM is written down in key order,
        # because another codeplug holds the same repeaters in another order.
        self.by_key_order = np.array(sorted(range(len(self.keys)), key=self.keys.__getitem__), dtype=np.int32)
        self.key_rank = np.empty(len(self.keys), dtype=np.int32)
        self.key_rank[self.by_key_order] = np.arange(len(self.keys), dtype=np.int32)

    @functools.cached_property
    def sorted_keys_json(self) -> str:
        """The keys' part of _zone_result_cache_key()'s payload."""
        return json.dumps([self.keys[i] for i in self.by_key_order.tolist()], separators=(",", ":"))

    @functools.cached_property
    def band_keys(self) -> list[str]:
        """dok_reachability.repeater_band_key() per repeater."""
        import dok_reachability

        return [dok_reachability.repeater_band_key(repeater) for repeater in self.repeaters]

    @functools.cached_property
    def position_of_key(self) -> dict[str, int]:
        return {key: position for position, key in enumerate(self.keys)}

    @functools.cached_property
    def key_of_id(self) -> dict[int, str]:
        """id(repeater) -> _repeater_key(), for repeaters taken from `repeaters`."""
        return {id(repeater): key for repeater, key in zip(self.repeaters, self.keys)}

    def pick(self, positions: Iterable[int]) -> tuple[Any, ...]:
        return tuple(self.repeaters[position] for position in positions)


def _normalized_polygons(
    polygons: Sequence[Sequence[tuple[float, float]]],
) -> list[list[tuple[float, float]]]:
    normalized = []
    for polygon in polygons:
        points = [(round(float(lat), 7), round(float(lon), 7)) for lat, lon in polygon]
        if len(points) >= 3:
            normalized.append(points)
    if not normalized:
        raise ValueError("A zone needs at least one polygon with three points")
    return normalized


def _repeater_cache_key(
    repeater_cell_id: str, repeater_ground_height_mm: int, frequency_mhz: float,
    repeater_height_mm: int, radio_height_mm: int,
) -> str:
    payload = {
        "algorithm": ALGORITHM_VERSION,
        "repeater_h3_cell": repeater_cell_id,
        "repeater_ground_height_mm": int(repeater_ground_height_mm),
        "frequency_mhz": repeaters_module.propagation_frequency_mhz(frequency_mhz),
        "repeater_height_mm": int(repeater_height_mm),
        "radio_height_mm": int(radio_height_mm),
        "sample_spacing_m": 100.0,
        "effective_earth_radius_factor": radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _read_cache_body(path: Path) -> tuple[dict[str, float], dict[str, float]]:
    """One repeater path-loss cache file's own `values` and `failed` maps, or ({}, {}) for
    anything that isn't a valid, current-algorithm cache file (missing, corrupt, or from an
    older ALGORITHM_VERSION) - shared by _RepeaterPathLossCache's own initial load,
    flush()'s concurrent-write re-read, and refresh(). `failed` maps a cell_id to the unix
    timestamp Rust (or a previous call here) last recorded being unable to compute that
    link (see FAILED_LINK_RETRY_AFTER_S's own docstring) - absent entirely in a cache file
    written before this existed, which reads fine as {} via the `.get()` below."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if int(data["algorithm"]) == ALGORITHM_VERSION:
            values = {str(key): float(value) for key, value in data["values"].items()}
            failed = {str(key): float(value) for key, value in (data.get("failed") or {}).items()}
            return values, failed
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        pass
    return {}, {}


# Beside radiohorizon-path-loss: per repeater cache file, just the cell ids it holds and its
# failed links, stamped with that file's size and mtime. Owner: the "uncached links" check
# before every zone's prewarm read each candidate's whole file (1-7 MB of JSON, ~0.1 s
# each) only to learn which cells exist - 30 s for a fully cached zone of 260 candidates.
# Binary since: the JSON index itself grew to 2.1 GB in 1651 files of up to 3.8 MB, and the
# check still took 10-20 s a zone pass (owner's background log). Now the cell ids are int64
# (an H3 index is a 64-bit number), read with numpy and compared in one np.isin().
PATH_LOSS_INDEX_DIR = "radiohorizon-path-loss-index2"
# The JSON index before, removed by remove_legacy_path_loss_index().
LEGACY_PATH_LOSS_INDEX_DIR = "radiohorizon-path-loss-index"
_INDEX_MAGIC = b"PLI2"
# magic, algorithm, cache file size, cache file mtime_ns, cell count, failed count.
_INDEX_HEADER = struct.Struct("<4sIQqII")


def _cell_numbers(cell_ids: Iterable[str]) -> np.ndarray:
    """H3 cell ids (hex) as int64, in order: one bytes.fromhex() for all of them."""
    hexes = "".join(cell_id.zfill(16) for cell_id in cell_ids)
    return np.frombuffer(bytes.fromhex(hexes), dtype=">u8").astype(np.int64)


def _uncached_cells(cache_dir: Path, digest: str, cells: Sequence[Any], now: float) -> list[Any]:
    """The `cells` one repeater path-loss cache file has no value for, leaving out those with
    a failure younger than FAILED_LINK_RETRY_AFTER_S (Rust skips them as well)."""
    known, failed_ids, failed_at = _cached_cell_ids(cache_dir, digest)
    if not cells:
        return []
    numbers = _cell_numbers(cell.cell_id for cell in cells)
    missing = ~np.isin(numbers, known, assume_unique=True)
    recent = failed_ids[now - failed_at < FAILED_LINK_RETRY_AFTER_S]
    if len(recent):
        missing &= ~np.isin(numbers, recent)
    return [cells[int(i)] for i in np.flatnonzero(missing)]


def _cached_cell_ids(cache_dir: Path, digest: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(cell ids, failed cell ids, their failure times) of one repeater path-loss cache file,
    from its index when the index still matches the file (same size and mtime), else read
    from the file and the index rewritten. The file is stat'ed before it is read, so an index
    can only ever hold more cells than its stamp promises, never fewer: a later write by Rust
    changes the stamp and the next call reads the file again."""
    empty = np.zeros(0, dtype=np.int64)
    path = Path(cache_dir) / "radiohorizon-path-loss" / f"{digest}.json"
    try:
        stat = path.stat()
    except OSError:
        return empty, empty, np.zeros(0)
    index_path = Path(cache_dir) / PATH_LOSS_INDEX_DIR / f"{digest}.bin"
    try:
        data = index_path.read_bytes()
        magic, algorithm, size, mtime_ns, cell_count, failed_count = _INDEX_HEADER.unpack_from(data)
        offset = _INDEX_HEADER.size
        if (magic == _INDEX_MAGIC and algorithm == ALGORITHM_VERSION and size == stat.st_size
                and mtime_ns == stat.st_mtime_ns
                and len(data) == offset + 8 * cell_count + 16 * failed_count):
            cells = np.frombuffer(data, dtype="<i8", count=cell_count, offset=offset)
            offset += 8 * cell_count
            failed_ids = np.frombuffer(data, dtype="<i8", count=failed_count, offset=offset)
            failed_at = np.frombuffer(data, dtype="<f8", count=failed_count, offset=offset + 8 * failed_count)
            return cells, failed_ids, failed_at
    except (OSError, struct.error, ValueError):
        pass
    values, failed = _read_cache_body(path)
    cells = np.unique(_cell_numbers(values))
    failed_ids = _cell_numbers(failed)
    failed_at = np.array(list(failed.values()), dtype=np.float64)
    try:
        source_cache.write_atomic(index_path, _INDEX_HEADER.pack(
            _INDEX_MAGIC, ALGORITHM_VERSION, stat.st_size, stat.st_mtime_ns, len(cells), len(failed_ids),
        ) + cells.astype("<i8").tobytes() + failed_ids.astype("<i8").tobytes() + failed_at.astype("<f8").tobytes())
    except OSError:
        pass  # only a speed-up - the next check reads the file again
    return cells, failed_ids, failed_at


def remove_legacy_path_loss_index(cache_dir: Path, report: Callable[[str], None]) -> None:
    """Deletes the JSON index directory LEGACY_PATH_LOSS_INDEX_DIR (2.1 GB on the owner's
    machine), reporting on a wall-clock cadence; nothing reads it any more."""
    directory = Path(cache_dir) / LEGACY_PATH_LOSS_INDEX_DIR
    if not directory.is_dir():
        return
    files = list(directory.iterdir())
    due = _time_gated()
    for index, file in enumerate(files, 1):
        try:
            file.unlink()
        except OSError:
            pass
        if due():
            report(f"Removing the old path loss index: {index}/{len(files)} files.")
    try:
        directory.rmdir()
    except OSError:
        pass


class _LossTable:
    """Path losses of one repeater as two arrays sorted by cell number: 16 bytes a cell. A
    dict of cell id texts and float objects took about ten times that, which is what made
    the kept caches fill the memory. Immutable."""

    __slots__ = ("cells", "losses")

    def __init__(self, values: dict[str, float]):
        cells = _cell_numbers(values)
        order = np.argsort(cells)
        self.cells = cells[order]
        self.losses = np.fromiter(values.values(), dtype=np.float64, count=len(values))[order]

    def __len__(self) -> int:
        return len(self.cells)

    def lookup(self, numbers: np.ndarray) -> np.ndarray:
        """The path loss per cell number, NaN where the table has none."""
        if not len(self.cells):
            return np.full(len(numbers), np.nan)
        positions = np.minimum(np.searchsorted(self.cells, numbers), len(self.cells) - 1)
        return np.where(self.cells[positions] == numbers, self.losses[positions], np.nan)

    def as_dict(self) -> dict[str, float]:
        return {format(number, "x"): loss for number, loss in zip(self.cells.tolist(), self.losses.tolist())}

    @property
    def memory_bytes(self) -> int:
        return int(self.cells.nbytes + self.losses.nbytes)


# Imported results kept beside the table until there are this many; then they join it.
_MAX_LOOSE_PATH_LOSSES = 4096


class _RepeaterPathLossCache:
    """Every H3-cell-center path loss computed against ONE repeater (for one antenna-height/
    algorithm combination), backed by a single on-disk JSON file instead of one file per
    (repeater, H3 cell) pair. A repeater needing its full support-cell set evaluated
    could previously cost hundreds of individual open+write+atomic-rename cycles (plus a
    redundant `mkdir` check on every one of them); this loads once per repeater (or costs
    one failed open the first time it's ever seen) and flush() is called periodically by the
    caller instead of after every single new value - see select_repeaters_for_zone()'s own
    flush cadence. Keyed by repeater+heights+algorithm only (not by zone), so the file is
    reused by every zone that ever considers this repeater as an external candidate, not
    just the one that happened to compute it first."""

    def __init__(self, path: Path, preload_path: Path | None = None):
        self._path = path
        values, self._failed = _read_cache_body(path)
        self._table = _LossTable(values)
        # What arrived since the table was built: put() (still to be saved) and Rust results
        # (already saved). Wins over the table.
        self._loose: dict[str, float] = {}
        # Cell ids clear_failed() has decided are stale - see its own docstring on why
        # flush()/refresh() must apply these explicitly instead of relying on a plain dict
        # merge (which can only ADD/overwrite keys, never remove one still present on disk).
        self._failed_removed: set[str] = set()
        self._dirty = False
        self._last_flush_attempt = 0.0
        # Read-only baseline from the bundled preload cache (see PRELOAD_CACHE_DIR),
        # deliberately kept OUT of the table so flush() can never persist a preload
        # value into the user's own writable file - a value the preload data covers should
        # keep coming from there even if that file is later regenerated with a correction,
        # not get frozen into the user's own cache the first time it's looked up.
        self._preload = _LossTable(_read_cache_body(preload_path)[0] if preload_path is not None else {})

    @property
    def dirty(self) -> bool:
        return self._dirty

    @property
    def memory_bytes(self) -> int:
        """Rough: the arrays, and about 150 bytes per dict entry (key text, float, slot)."""
        return (self._table.memory_bytes + self._preload.memory_bytes
                + 150 * (len(self._loose) + len(self._failed) + len(self._failed_removed)) + 1000)

    def get(self, cell_id: str) -> float | None:
        value = self._loose.get(cell_id)
        if value is not None:
            return value
        number = np.array([int(cell_id, 16)], dtype=np.int64)
        for table in (self._table, self._preload):
            if len(table):
                found = float(table.lookup(number)[0])
                if found == found:  # not NaN
                    return found
        return None

    def get_many(self, cells: Sequence["_SupportCell"]) -> np.ndarray:
        """get() for all of `cells` at once, NaN where there is no value."""
        numbers = _cell_numbers(cell.cell_id for cell in cells)
        losses = self._table.lookup(numbers)
        if len(self._preload):
            losses = np.where(np.isnan(losses), self._preload.lookup(numbers), losses)
        if self._loose:
            for index, cell in enumerate(cells):
                value = self._loose.get(cell.cell_id)
                if value is not None:
                    losses[index] = value
        return losses

    def put(self, cell_id: str, path_loss_db: float) -> None:
        self._loose[cell_id] = path_loss_db
        self._dirty = True

    def import_persisted_value(self, cell_id: str, path_loss_db: float) -> None:
        """Import a Rust event whose matching disk merge already succeeded."""
        self._loose[cell_id] = path_loss_db
        self._failed.pop(cell_id, None)
        self._failed_removed.discard(cell_id)
        if len(self._loose) >= _MAX_LOOSE_PATH_LOSSES and not self._dirty:
            self._table = _LossTable(self._table.as_dict() | self._loose)
            self._loose = {}

    def failed_at(self, cell_id: str) -> float | None:
        """Unix timestamp Rust (or a previous call to cached_path_loss_db()) last recorded
        being unable to compute this cell's link, or None if it has no such record - see
        FAILED_LINK_RETRY_AFTER_S's own module-level docstring."""
        return self._failed.get(cell_id)

    def put_failed(self, cell_id: str, timestamp: float) -> None:
        self._failed[cell_id] = timestamp
        self._failed_removed.discard(cell_id)
        self._dirty = True

    def import_persisted_failure(self, cell_id: str, timestamp: float) -> None:
        """Import a durable Rust failure without making Python rewrite the same file."""
        if self.get(cell_id) is None:
            self._failed[cell_id] = timestamp
            self._failed_removed.discard(cell_id)

    def clear_failed(self, cell_id: str) -> None:
        """The recorded failure above is older than FAILED_LINK_RETRY_AFTER_S - drop it so
        the next Rust prewarm run (main.rs's own identical recent-failure skip) treats this
        cell as never-attempted and tries it again, instead of skipping it forever."""
        if self._failed.pop(cell_id, None) is not None:
            self._failed_removed.add(cell_id)
            self._dirty = True

    def refresh(self) -> None:
        """Import external additions without losing unflushed Python results or references."""
        with _PATH_CACHE_LOCKS_GUARD:
            path_lock = _PATH_CACHE_LOCKS.setdefault(self._path, threading.Lock())
        with path_lock:
            values, failed = _read_cache_body(self._path)
            # What is in memory wins; an unreadable file (another process replacing it)
            # must not empty the table.
            self._table = _LossTable(values | self._table.as_dict() if len(self._table) > len(values) else values)
            if not self._dirty:
                self._loose = {cell: loss for cell, loss in self._loose.items() if cell not in values}
            for cell_id, timestamp in failed.items():
                # Don't resurrect a failure this same cache object already decided is
                # stale and is waiting to purge on its own next flush() - see that
                # method's own tombstone handling.
                if cell_id not in self._failed_removed:
                    self._failed.setdefault(cell_id, timestamp)

    def flush(self, *, force: bool = False) -> None:
        """Writes the new values and self._failed to disk if dirty - unless a caller keeps
        calling this often (e.g. once per candidate evaluated against this same repeater)
        and it's been under MIN_CACHE_FLUSH_INTERVAL_S since the last actual write, in
        which case this is a no-op (still dirty, so a later call - or `force=True`, which
        select_repeaters_for_zone() uses once at the end of its own run - still persists
        it). Explicitly requested: writing after every single candidate was needless disk
        I/O once _shared_repeater_caches started reusing one cache object across many
        candidates/zones instead of a fresh one per candidate."""
        if not self._dirty:
            return
        now = time.monotonic()
        if not force and (now - self._last_flush_attempt) < MIN_CACHE_FLUSH_INTERVAL_S:
            return
        self._last_flush_attempt = now
        with _PATH_CACHE_LOCKS_GUARD:
            path_lock = _PATH_CACHE_LOCKS.setdefault(self._path, threading.Lock())
        with path_lock, cross_process_file_lock(
            self._path,
            stale_after_s=_CROSS_PROCESS_LOCK_STALE_AFTER_S,
            timeout_s=_CROSS_PROCESS_LOCK_TIMEOUT_S,
            poll_interval_s=_CROSS_PROCESS_LOCK_POLL_INTERVAL_S,
        ):
            # Colocated repeaters on the same frequency legitimately share a cache key and
            # can be precomputed concurrently. Preserve cells written by the other worker
            # (in this process, via path_lock above, or in another one entirely, via
            # _cross_process_file_lock() - see its own docstring).
            latest_values, latest_failed = _read_cache_body(self._path)
            if len(latest_values) < len(self._table):
                # The file vanished or could not be read: write what is known, not a stub.
                latest_values = self._table.as_dict() | latest_values
            latest_values.update(self._loose)
            latest_failed.update(self._failed)
            # A plain dict.update() above can only add/overwrite keys, never remove one a
            # concurrent writer's own disk copy still has - apply our own removal
            # decisions explicitly, after the merge, so a stale failure record actually
            # disappears instead of being silently reimported from disk (see
            # clear_failed()'s own docstring; this can in principle also drop a genuinely
            # fresh re-failure another writer recorded in the same narrow window, an
            # accepted, rare race given how far apart FAILED_LINK_RETRY_AFTER_S makes two
            # such writes).
            for cell_id in self._failed_removed:
                latest_failed.pop(cell_id, None)
            self._table = _LossTable(latest_values)
            self._loose = {}
            self._failed = latest_failed
            source_cache.write_atomic(self._path, json.dumps({
                "algorithm": ALGORITHM_VERSION, "values": latest_values, "failed": self._failed,
            }).encode("utf-8"))
            self._dirty = False


def _repeater_path_loss_cache(
    repeater: Any, repeater_cell_id: str, repeater_ground_height_mm: int,
    repeater_height_mm: int, radio_height_mm: int, cache_dir: Path,
) -> _RepeaterPathLossCache:
    digest = _repeater_cache_key(
        repeater_cell_id, repeater_ground_height_mm, float(repeater.rx_frequency),
        repeater_height_mm, radio_height_mm,
    )
    filename = f"{digest}.json"
    cache_dir = Path(cache_dir)
    preload_path = PRELOAD_CACHE_DIR / "radiohorizon-path-loss" / filename
    # Skip the preload lookup when cache_dir already IS the preload directory - that's
    # a caller writing preload data, and merging a file with itself would be redundant.
    if cache_dir.resolve() == PRELOAD_CACHE_DIR.resolve():
        preload_path = None
    path = cache_dir / "radiohorizon-path-loss" / filename
    # Shared across every caller in this process that ever touches this exact repeater/
    # height/algorithm combination - see _shared_repeater_caches' own module-level comment.
    with _shared_repeater_caches_lock:
        cache = _shared_repeater_caches.get(path)
        if cache is None:
            cache = _RepeaterPathLossCache(path, preload_path)
            _shared_repeater_caches[path] = cache
    # Put again on every use: its size changes, and unsaved results keep it from being
    # dropped (evictable), so nothing computed is lost with it.
    memory_store.STORE.put(
        memory_store.PATH_LOSS, path, cache, cache.memory_bytes, evictable=lambda kept: not kept.dirty,
    )
    return cache



def refresh_shared_repeater_caches(
    cache_dir: Path, report: Callable[[str], None] = print,
    paths: set[Path] | None = None,
) -> None:
    """Rust writes bypass Python objects; refresh those already loaded in this cache root -
    only `paths` (job_cache_path() of the jobs Rust just ran) when given. Refreshing every
    loaded cache after each zone's run re-read all of them (659 files, 45 s per zone in the
    owner's background run) although Rust had touched only that zone's candidates."""
    directory = (Path(cache_dir) / "radiohorizon-path-loss").resolve()
    with _shared_repeater_caches_lock:
        caches = [
            cache for path, cache in list(_shared_repeater_caches.items())
            if (path in paths if paths is not None else path.parent.resolve() == directory)
        ]
    progress_due = _time_gated()
    for index, cache in enumerate(caches):
        cache.refresh()
        if progress_due():
            report(f"Refreshing path loss memory cache: {index + 1}/{len(caches)}.")


def import_streamed_path_loss_event(
    cache_dir: Path, job: dict[str, Any], event: dict[str, Any],
) -> bool:
    """Apply one durable worker result to an already-retained cache without disk I/O.

    Rust emits `result`/`failed_cell` only after its cache merge succeeds. Importing that
    acknowledgement must therefore leave the Python cache clean; marking it dirty would
    rewrite the same data and partly defeat the persistent protocol.
    """
    kind = event.get("event")
    if kind not in {"result", "failed_cell"}:
        return False
    path = job_cache_path(cache_dir, job)
    if path is None:
        return False
    with _shared_repeater_caches_lock:
        cache = _shared_repeater_caches.get(path)
    if cache is None:
        return True  # Durable on disk; no retained object needs updating.
    cell_id = str(event["cell_id"])
    if kind == "result":
        cache.import_persisted_value(cell_id, float(event["path_loss_db"]))
    else:
        cache.import_persisted_failure(cell_id, float(event["failed_at"]))
    return True


def job_cache_path(cache_dir: Path, job: dict[str, Any]) -> Path | None:
    """The cache file a Rust prewarm job writes (the key _repeater_path_loss_cache() uses);
    None for a job without the repeater's ground height, whose key Rust works out itself."""
    ground_height_mm = job.get("repeater_ground_height_mm")
    if ground_height_mm is None:
        return None
    digest = _repeater_cache_key(
        str(job["repeater_h3_cell"]), int(ground_height_mm),
        float(job["frequency_mhz"]),
        radiohorizon.meters_to_mm(float(job["repeater_height_m"])),
        radiohorizon.meters_to_mm(float(job["radio_height_m"])),
    )
    return Path(cache_dir) / "radiohorizon-path-loss" / f"{digest}.json"


def flush_shared_repeater_caches() -> None:
    """Force-flushes every _RepeaterPathLossCache this process has loaded so far - see
    _shared_repeater_caches' own module-level comment. select_repeaters_for_zone() calls
    this once at the end of its own run so nothing computed during it is ever actually lost
    to MIN_CACHE_FLUSH_INTERVAL_S's own throttling, even though individual candidates'
    own flush() calls during the run mostly no-op under that throttle."""
    with _shared_repeater_caches_lock:
        caches = list(_shared_repeater_caches.values())
    for cache in caches:
        cache.flush(force=True)


def _is_cell_path_loss_cached(cache: _RepeaterPathLossCache, cell_id: str) -> bool:
    """Whether `cell_id` already has a settled result in `cache` - the same "hit" criterion
    cached_path_loss_db() itself uses (a real value, or a still-fresh failure record), just
    without raising for a genuine miss. Used by _prewarm_via_rust() to report how many of
    the cells it's about to hand to Rust were already cached beforehand vs. actually need
    computing - a pre-check purely for progress reporting, never changes what gets
    submitted to Rust."""
    if cache.get(cell_id) is not None:
        return True
    failed_at = cache.failed_at(cell_id)
    return failed_at is not None and time.time() - failed_at < FAILED_LINK_RETRY_AFTER_S


def cached_path_loss_db(
    repeater: Any, repeater_lat: float, repeater_lon: float,
    repeater_ground_height_mm: int, cell: _SupportCell, repeater_height_mm: int,
    radio_height_mm: int, cache: _RepeaterPathLossCache,
    timings: _ZonePerformanceTimings | None = None,
) -> tuple[float, bool]:
    """Load one canonical repeater/H3-cell attenuation value from the persistent cache -
    never computes one itself (see MissingPathLossCacheError's own docstring for why).

    A cell with a recorded failure (Rust's own per-cell error handling - see
    FAILED_LINK_RETRY_AFTER_S's own module docstring) is treated as a settled, non-miss
    result (`cache_hit=True`) while the record is still fresh. Once stale, the record is
    dropped so a future Rust prewarm run retries it, and this call raises
    MissingPathLossCacheError exactly as if there had never been any record at all - the
    caller's job, not this function's, to decide what "no cache entry" means for its own
    candidate.
    """
    lookup_started_ns = time.perf_counter_ns()
    cached = cache.get(cell.cell_id)
    if timings is not None:
        timings.cache_lookup_ns += time.perf_counter_ns() - lookup_started_ns
    if cached is not None:
        return cached, True
    failed_at = cache.failed_at(cell.cell_id)
    if failed_at is not None:
        if time.time() - failed_at < FAILED_LINK_RETRY_AFTER_S:
            return FAILED_LINK_PATH_LOSS_DB, True
        cache.clear_failed(cell.cell_id)
    repeater_cell_id = _h3_cell_and_center(repeater_lat, repeater_lon)[0]
    digest = _repeater_cache_key(
        repeater_cell_id, repeater_ground_height_mm, float(repeater.rx_frequency),
        repeater_height_mm, radio_height_mm,
    )
    raise MissingPathLossCacheError(repeater, cell.cell_id, digest)


class RepeaterPathLossEvaluator:
    """Reusable canonical repeater endpoint plus its persistent attenuation cache."""

    def __init__(
        self, repeater: Any, repeater_height_m: float, radio_height_m: float,
        elevations: radiohorizon.ElevationSource, cache_dir: Path,
        timings: _ZonePerformanceTimings | None = None,
    ):
        if getattr(repeater, "latitude", None) is None or getattr(repeater, "longitude", None) is None:
            raise ValueError("Repeater has no coordinates")
        if float(getattr(repeater, "rx_frequency", 0.0)) <= 0:
            raise ValueError("Repeater has no usable output frequency")
        self.repeater = repeater
        self.repeater_cell_id, self.repeater_lat, self.repeater_lon = _h3_cell_and_center(
            float(repeater.latitude), float(repeater.longitude)
        )
        ground_m = elevations.elevation(float(repeater.latitude), float(repeater.longitude))
        if ground_m is None:
            raise ValueError("No terrain elevation is available at the repeater")
        self.repeater_ground_height_mm = radiohorizon.meters_to_mm(ground_m)
        self.repeater_height_mm = radiohorizon.meters_to_mm(repeater_height_m)
        self.radio_height_mm = radiohorizon.meters_to_mm(radio_height_m)
        self.timings = timings
        self.cache = _repeater_path_loss_cache(
            repeater, self.repeater_cell_id, self.repeater_ground_height_mm,
            self.repeater_height_mm, self.radio_height_mm, cache_dir,
        )

    @property
    def repeater_ground_elevation_m(self) -> float:
        return radiohorizon.mm_to_meters(self.repeater_ground_height_mm)

    def path_loss_db(self, cell: _SupportCell) -> tuple[float, bool]:
        return cached_path_loss_db(
            self.repeater, self.repeater_lat, self.repeater_lon,
            self.repeater_ground_height_mm, cell, self.repeater_height_mm,
            self.radio_height_mm, self.cache, self.timings,
        )

    def path_losses_db(self, cells: Sequence[_SupportCell]) -> np.ndarray:
        """path_loss_db() for all of `cells` at once: NaN where that raises
        MissingPathLossCacheError."""
        started_ns = time.perf_counter_ns()
        losses = self.cache.get_many(cells)
        if self.timings is not None:
            self.timings.cache_lookup_ns += time.perf_counter_ns() - started_ns
        for index in np.flatnonzero(np.isnan(losses)).tolist():
            try:
                losses[index] = self.path_loss_db(cells[index])[0]
            except MissingPathLossCacheError:
                pass
        return losses

    def flush(self) -> None:
        self.cache.flush()


def _cache_hit_percent(cached_link_count: int, calculated_link_count: int) -> str:
    """Share of path-loss lookups so far that came from the per-repeater cache instead of a
    fresh terrain calculation, as a log-friendly string - "n/a" before any lookup has
    happened yet (0/0), never a division by zero."""
    total = cached_link_count + calculated_link_count
    if total == 0:
        return "n/a"
    return f"{100.0 * cached_link_count / total:.0f}%"


def cache_hit_summary(hits: int, misses: int) -> str:
    """Log-ready cache hit ratio including counts, with a defined zero-request state."""
    total = hits + misses
    return "n/a (0/0)" if total == 0 else f"{100.0 * hits / total:.0f}% ({hits}/{total})"


def _direction_quality_percent_batch(
    path_loss_db: np.ndarray, tx_eirp_dbm: float, rx_gain_db: float, rx_sensitivity_dbm: float,
) -> np.ndarray:
    """One direction's reciprocal-link quality percent (0-200 dB path loss -> 0-100%,
    linear at 5%/dB of link margin above the receiver's own sensitivity) for a whole numpy
    array of path-loss values at once, instead of a Python-level call per cell.
    `tx_eirp_dbm`/`rx_gain_db`/`rx_sensitivity_dbm` are the same for every cell in one
    direction (fixed by the zone's own repeater_station/radio_station, never the cell), so
    a caller evaluating many cells computes them once instead of recomputing
    transmitter.eirp_dbm()/receiver.receive_system_gain_db() redundantly per cell.
    Vectorized because, with several hundred candidates each checking up to a zone's
    ENTIRE support-cell set (over a thousand cells here), a per-cell scalar-Python version
    of this calculation (called twice per cell, once per direction) was a meaningful share
    of the whole function's own GIL-bound cost - confirmed live - on top of the per-
    candidate sort distance_m_batch() already addressed."""
    received = tx_eirp_dbm - path_loss_db + rx_gain_db
    margin = received - rx_sensitivity_dbm
    quality = np.clip(margin * 5.0, 0.0, 100.0)
    return np.where(path_loss_db >= 200.0, 0.0, quality)


def _support_cells(
    area, polygons: Sequence[Sequence[tuple[float, float]]],
    origin_lat: float, origin_lon: float, *, resolution: int = H3_RESOLUTION,
) -> list[_SupportCell]:
    """Cover a zone with stable global H3 cells, keeping only cells that actually overlap
    the zone polygon (a clipped boundary cell whose sliver of overlap still has positive
    area is kept as a full support cell like any other - reachability only ever asks
    whether a cell reaches the configured quality, never how much of the zone area it
    covers, so no per-cell overlap weight is needed here, only the inclusion filter).

    `resolution` defaults to the fixed H3_RESOLUTION every caller except
    support_cells_for_polygons() relies on (select_repeaters_for_zone()'s own reachability
    grid must stay exactly that regardless of zone size) - only support_cells_for_polygons()
    itself ever passes a coarser one in, for its own hex-grid display."""
    try:
        import h3
        import shapely
    except ImportError as exc:
        raise RuntimeError("Zone coverage needs the 'h3' dependency") from exc

    cell_ids: set[str] = set()
    for polygon in polygons:
        shape = h3.LatLngPoly([(float(lat), float(lon)) for lat, lon in polygon])
        cell_ids.update(
            h3.h3shape_to_cells_experimental(shape, resolution, contain="overlap")
        )
    cells = []
    ordered = sorted(cell_ids)
    if ordered:
        # All hexagons in one go: one shapely Polygon each made this the longest part of a
        # codeplug's build (DECISIONS #691). A pentagon or an icosahedron edge has another
        # number of corners, so the rings go by index.
        boundaries = [h3.cell_to_boundary(cell_id) for cell_id in ordered]
        corners = np.array([corner for boundary in boundaries for corner in boundary], dtype=np.float64)
        hexagons = np.asarray(shapely.polygons(shapely.linearrings(
            _project_points(corners[:, 0], corners[:, 1], origin_lat, origin_lon),
            indices=np.repeat(np.arange(len(ordered)), [len(boundary) for boundary in boundaries]),
        )), dtype=object)
        shapely.prepare(area)
        # A hexagon wholly inside overlaps with all of its area; only the others are cut.
        overlaps = shapely.area(hexagons)
        partly = (overlaps > 0.0) & ~shapely.contains_properly(area, hexagons)
        overlaps[partly] = shapely.area(shapely.intersection(area, hexagons[partly]))
        for cell_id, overlap in zip(ordered, overlaps.tolist()):
            if overlap > 0.0:
                lat, lon = h3.cell_to_latlng(cell_id)
                cells.append(_SupportCell(str(cell_id), float(lat), float(lon)))
    if not cells:
        representative = area.representative_point()
        lat, lon = _unproject(representative.x, representative.y, origin_lat, origin_lon)
        cell_id = str(h3.latlng_to_cell(lat, lon, resolution))
        center_lat, center_lon = h3.cell_to_latlng(cell_id)
        cells.append(_SupportCell(cell_id, float(center_lat), float(center_lon)))
    return cells


def _h3_cell_and_center(lat: float, lon: float) -> tuple[str, float, float]:
    try:
        import h3
    except ImportError as exc:
        raise RuntimeError("Zone coverage needs the 'h3' dependency") from exc
    cell_id = str(h3.latlng_to_cell(float(lat), float(lon), H3_RESOLUTION))
    center_lat, center_lon = h3.cell_to_latlng(cell_id)
    return cell_id, float(center_lat), float(center_lon)


def h3_cells_within_radius(
    lat: float, lon: float, radius_m: float, *, resolution: int | None = None,
) -> list[_SupportCell]:
    """Return H3 cell centers within a geodesic radius - resolution 8 by default, or an
    adaptive coarser one (see adaptive_hex_grid_resolution()) automatically picked from the
    circle's own area when `resolution` is left as None, or an explicit override otherwise -
    same three-way default/adaptive/override contract support_cells_for_polygons() has, for
    config_gui's own "whole repeater range" hex-grid scope (a circle instead of a zone
    polygon).

    The integer H3 IDs are the same stable identities used by the normal zone coverage
    cache. The grid-disk is deliberately overestimated and then distance-filtered, so a
    hexagon-ring approximation cannot omit a center close to the requested circle edge.
    """
    if radius_m < 0:
        raise ValueError("Radius must not be negative")
    try:
        import h3
    except ImportError as exc:
        raise RuntimeError("Radio Horizon precomputation needs the 'h3' dependency") from exc
    if resolution is None:
        area_km2 = math.pi * (radius_m / 1000.0) ** 2
        resolution = adaptive_hex_grid_resolution(area_km2)
    origin = str(h3.latlng_to_cell(float(lat), float(lon), resolution))
    edge_m = float(h3.average_hexagon_edge_length(resolution, unit="m"))
    ring_count = max(1, math.ceil(radius_m / (1.5 * edge_m)) + 2)
    origin_point = radiohorizon.GeoPoint(float(lat), float(lon))
    cells = []
    for cell_id in h3.grid_disk(origin, ring_count):
        center_lat, center_lon = h3.cell_to_latlng(cell_id)
        if radiohorizon.distance_m(
            origin_point, radiohorizon.GeoPoint(float(center_lat), float(center_lon))
        ) <= radius_m:
            cells.append(_SupportCell(str(cell_id), float(center_lat), float(center_lon)))
    return sorted(cells, key=lambda cell: cell.cell_id)


def _polygon_area_km2(polygons: Sequence[Sequence[tuple[float, float]]]):
    """The zone's own projected union area in km² - the same local-planar projection/
    unary_union every other zone-area computation here already uses. Returns (area_km2,
    projected_area, normalized_polygons, origin_lat, origin_lon) - the last four are exactly
    what support_cells_for_polygons() itself needs afterward, so it doesn't have to redo this
    projection a second time just to get the plain area number estimated_cell_count() needs."""
    try:
        from shapely.geometry import Polygon
        from shapely.ops import unary_union
    except ImportError as exc:
        raise RuntimeError("Zone cache precomputation needs the 'shapely' dependency") from exc
    normalized = _normalized_polygons(polygons)
    coordinates = [point for polygon in normalized for point in polygon]
    origin_lat = sum(lat for lat, _lon in coordinates) / len(coordinates)
    origin_lon = _mean_longitude(lon for _lat, lon in coordinates)
    area = unary_union([
        Polygon([_project(lat, lon, origin_lat, origin_lon) for lat, lon in polygon])
        for polygon in normalized
    ])
    if area.is_empty or not area.is_valid:
        raise ValueError("The zone polygons do not form a valid geographic area")
    return area.area / 1_000_000.0, area, normalized, origin_lat, origin_lon


def zone_area_km2(polygons: Sequence[Sequence[tuple[float, float]]]) -> float:
    """Public one-value wrapper around _polygon_area_km2() - for a caller (config_gui's own
    hex-grid resolution-override picker) that just wants the plain area number, not the
    projected geometry _polygon_area_km2() also hands back for support_cells_for_polygons()'s
    own internal reuse."""
    return _polygon_area_km2(polygons)[0]


def estimated_cell_count(area_km2: float, resolution: int) -> int:
    """Closed-form estimate of how many resolution-`resolution` H3 cells cover `area_km2` -
    deliberately NOT real tiling (no shapely/H3 grid_disk work), so a caller previewing every
    candidate resolution (config_gui's own hex-grid resolution-override picker) gets an
    answer instantly even for a huge area at a fine resolution - exactly the case real tiling
    would be slow for, which is the whole reason to estimate here instead."""
    import h3
    return max(1, round(area_km2 / h3.average_hexagon_area(resolution, unit="km^2")))


def support_cells_for_polygons(
    polygons: Sequence[Sequence[tuple[float, float]]], *, resolution: int | None = None,
) -> list[_SupportCell]:
    """Expose the normal zone support-cell grid for cache-precomputation callers (Radio
    Horizon's own hex-grid display, config_gui.RadioHorizonHexGridWorker) - the only caller,
    so this is also the only place adaptive_hex_grid_resolution() applies by default: a large
    GEO or Distrikt zone gets coarser (bigger) hexagons here, explicitly so its own cell count
    stays in the same ballpark as one typical DOK zone's, instead of growing without bound -
    see that function's own docstring. `resolution` (default None) picks that adaptive
    resolution automatically from the zone's own area; an explicit value instead overrides it
    (the hex-grid resolution-override picker's own "Neu berechnen" path).
    select_repeaters_for_zone()'s own internal support-cell grid (its own reachability
    evaluation) is entirely separate and always stays at the fixed H3_RESOLUTION regardless of
    zone size or this parameter."""
    area_km2, area, normalized, origin_lat, origin_lon = _polygon_area_km2(polygons)
    if resolution is None:
        resolution = adaptive_hex_grid_resolution(area_km2)
    return _support_cells(area, normalized, origin_lat, origin_lon, resolution=resolution)


def precompute_repeater_path_losses(
    repeater: Any,
    cells: Sequence[_SupportCell],
    repeater_height_m: float,
    radio_height_m: float,
    elevations: radiohorizon.ElevationSource,
    cache_dir: Path,
    *,
    link_progress: LinkProgressCallback | None = None,
) -> tuple[int, int]:
    """Fill the production path-loss cache for every supplied H3 cell.

    Returns ``(cache_hits, calculations)``. It intentionally delegates each link to the
    same public primitive used by zone generation, preventing the standalone precomputer
    from developing a subtly incompatible cache key or propagation model.
    """
    evaluator = RepeaterPathLossEvaluator(
        repeater, repeater_height_m, radio_height_m, elevations, cache_dir,
    )
    hits = calculations = 0
    try:
        for cell in cells:
            _loss, hit = evaluator.path_loss_db(cell)
            hits += int(hit)
            calculations += int(not hit)
            if link_progress is not None:
                link_progress(hit)
    finally:
        evaluator.flush()
    return hits, calculations


def reciprocal_quality_percent(
    path_loss_db: float,
    repeater_tx_eirp_dbm: float, radio_rx_gain_db: float, radio_rx_sensitivity_dbm: float,
    radio_tx_eirp_dbm: float, repeater_rx_gain_db: float, repeater_rx_sensitivity_dbm: float,
) -> float:
    """The worse-of-both-directions link quality percent for one path-loss value - the exact
    same "min(quality_ab, quality_ba)" rule select_repeaters_for_zone()'s own
    _evaluate_candidate_inner() uses to decide whether one H3 cell reaches the zone's
    configured minimum quality, exposed as a public per-cell scalar for a caller (e.g.
    config_gui.RadioHorizonHexGridWorker) that wants the full per-cell picture for one
    repeater instead of only "does at least one cell reach the threshold" (which is all
    select_repeaters_for_zone() itself ever computes, stopping at the first reachable cell -
    see its own docstring)."""
    batch = np.array([path_loss_db])
    quality_ab = _direction_quality_percent_batch(
        batch, repeater_tx_eirp_dbm, radio_rx_gain_db, radio_rx_sensitivity_dbm
    )[0]
    quality_ba = _direction_quality_percent_batch(
        batch, radio_tx_eirp_dbm, repeater_rx_gain_db, repeater_rx_sensitivity_dbm
    )[0]
    return float(min(quality_ab, quality_ba))


def prewarm_repeater_cells_via_rust(
    repeater: Any,
    repeater_height_m: float,
    radio_height_m: float,
    cells: Sequence[_SupportCell],
    elevations: radiohorizon.ElevationSource,
    cache_dir: Path,
    *,
    progress: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    phase_progress: Callable[[int, int, str], None] | None = None,
) -> bool:
    """Fills radiohorizon-path-loss for `cells` against ONE specific `repeater`, via the Rust
    `radiohorizon_precompute` binary - for a caller that wants a full per-cell picture for a
    repeater beyond what normal zone evaluation ever computes (e.g. config_gui's own Radio
    Horizon hex-grid display: `select_repeaters_for_zone()` stops the moment one cell already
    reaches the configured quality, so most cells of an accepted candidate are never
    evaluated at all - see that function's own docstring).

    Unlike `_prewarm_via_rust()` (the zone-evaluation prewarm, which mirrors
    `_evaluate_candidate_inner()`'s own two-gate, coarse-then-fine `_plan_candidate_cells()`
    decision), `cells` here is already the exact, final list to fill - typically
    `support_cells_for_polygons()`'s own full zone grid - so this is a single, direct Rust
    job with no candidate-planning logic of its own.

    Returns False (doing nothing) if no Rust binary is built (`radiohorizon_precompute.
    rust_binary_available()`) or `elevations` has no `.config` attribute (only
    `copernicus_dem.CopernicusDem` exposes one) - same as any other best-effort prewarm
    elsewhere in this module, a caller's own subsequent cache reads simply surface
    `MissingPathLossCacheError` for anything still missing afterward, same as any other
    prewarm miss."""
    import radiohorizon_precompute
    if not cells or not radiohorizon_precompute.rust_binary_available():
        return False
    dem_config = getattr(elevations, "config", None)
    if dem_config is None:
        return False
    repeater_cell_id, repeater_lat, repeater_lon = _h3_cell_and_center(
        float(repeater.latitude), float(repeater.longitude)
    )
    ground_m = elevations.elevation(float(repeater.latitude), float(repeater.longitude))
    if ground_m is None:
        return False
    job = _rust_prewarm_job(
        repeater, repeater_cell_id, repeater_lat, repeater_lon,
        repeater_height_m, radio_height_m, cells, ground_m,
    )
    return radiohorizon_precompute.run_rust_jobs_managed(
        [job], None, cache_dir, dem_config.cache_dir, dem_config.user_agent(),
        progress=progress, cancel_event=cancel_event, phase_progress=phase_progress,
    )


def link_budget_db(repeater_station: radiohorizon.RadioStation, radio_station: radiohorizon.RadioStation) -> float:
    """The path loss at which the weaker direction is down to receiver sensitivity (0 % quality)."""
    return min(
        repeater_station.eirp_dbm() + radio_station.receive_system_gain_db() - radio_station.receiver_sensitivity_dbm,
        radio_station.eirp_dbm() + repeater_station.receive_system_gain_db() - repeater_station.receiver_sensitivity_dbm,
    )


# Two ways to the same link budget (25 W against the repeater's limit) differ by rounding only.
LINK_LOSS_TOLERANCE_DB = 1e-3


def maximum_link_loss_db(
    repeater_station: radiohorizon.RadioStation, radio_station: radiohorizon.RadioStation,
    minimum_quality_percent: float,
) -> float:
    """The highest path loss that still gives the quality both ways. The stations decide a
    verdict through this one number only, so "reached" holds for every higher value too and
    "not reached" for every lower one (DECISIONS #723)."""
    return link_budget_db(repeater_station, radio_station) - minimum_quality_percent / 5.0


@dataclass
class _ZoneLinkGrid:
    """A zone's fixed H3 support cells with their terrain heights, the link budget and the
    plan cache - the one setup select_repeaters_for_zone() and coverage_shares() share, so
    the coverage share reuses the selection's plans and path losses (same cells, same plan
    cache digest, DECISIONS #604)."""

    cells: list[_SupportCell]
    lats: np.ndarray
    lons: np.ndarray
    elevations: np.ndarray
    lowest_elevation_m: float
    highest_elevation_m: float
    repeater_height_mm: int
    radio_height_mm: int
    repeater_tx_eirp_dbm: float
    radio_rx_gain_db: float
    radio_rx_sensitivity_dbm: float
    radio_tx_eirp_dbm: float
    repeater_rx_gain_db: float
    repeater_rx_sensitivity_dbm: float
    maximum_path_loss_db: float
    plan_cache: "_CandidatePlanCache"

    @classmethod
    def build(
        cls, support_cells: list[_SupportCell], elevations: Any,
        repeater_station: radiohorizon.RadioStation, radio_station: radiohorizon.RadioStation,
        repeater_height_m: float, radio_height_m: float, minimum_quality_percent: float,
        cache_dir: Path, keep_unused_plans: bool = False,
    ) -> "_ZoneLinkGrid":
        lats = np.array([cell.lat for cell in support_cells])
        lons = np.array([cell.lon for cell in support_cells])
        points = list(zip(lats.tolist(), lons.tolist()))
        batch_elevation = getattr(elevations, "elevation_profile", None)
        heights = (
            list(batch_elevation(points)) if batch_elevation is not None
            else [elevations.elevation(lat, lon) for lat, lon in points]
        )
        available = [value for value in heights if value is not None]
        if not available:
            raise ValueError("No terrain elevation is available for any zone support point")
        elevation_array = np.array([float(value) if value is not None else np.nan for value in heights])
        repeater_height_mm = radiohorizon.meters_to_mm(repeater_height_m)
        radio_height_mm = radiohorizon.meters_to_mm(radio_height_m)
        # Fixed for the whole zone (stations never vary per cell or candidate) - computed
        # once instead of for every one of possibly millions of quality cells.
        repeater_tx_eirp_dbm = repeater_station.eirp_dbm()
        radio_rx_gain_db = radio_station.receive_system_gain_db()
        radio_rx_sensitivity_dbm = radio_station.receiver_sensitivity_dbm
        radio_tx_eirp_dbm = radio_station.eirp_dbm()
        repeater_rx_gain_db = repeater_station.receive_system_gain_db()
        repeater_rx_sensitivity_dbm = repeater_station.receiver_sensitivity_dbm
        # The link-budget-vs-free-space-loss "conservative upper bound" of gate 2
        # (_plan_candidate_cells()).
        maximum_path_loss_db = maximum_link_loss_db(repeater_station, radio_station, minimum_quality_percent)
        return cls(
            support_cells, lats, lons, elevation_array, min(available), max(available),
            repeater_height_mm, radio_height_mm, repeater_tx_eirp_dbm, radio_rx_gain_db,
            radio_rx_sensitivity_dbm, radio_tx_eirp_dbm, repeater_rx_gain_db,
            repeater_rx_sensitivity_dbm, maximum_path_loss_db,
            _CandidatePlanCache(cache_dir, support_cells, elevation_array, repeater_height_mm,
                                radio_height_mm, maximum_path_loss_db, keep_unused_plans),
        )

    def quality(self, path_losses: np.ndarray) -> np.ndarray:
        """Worse of both directions' quality (%) per path loss."""
        return np.minimum(
            _direction_quality_percent_batch(path_losses, self.repeater_tx_eirp_dbm, self.radio_rx_gain_db,
                                             self.radio_rx_sensitivity_dbm),
            _direction_quality_percent_batch(path_losses, self.radio_tx_eirp_dbm, self.repeater_rx_gain_db,
                                             self.repeater_rx_sensitivity_dbm),
        )


# Percent of a zone's cells a LossProfile holds the loss of, closer together at the low end: a
# full zone is cut by its least covering repeaters.
_PROFILE_PERCENTS = (2, 5, 10, 15, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100)


@dataclass(frozen=True)
class LossProfile:
    """How the path losses from one repeater spread over a zone's cells, up to a limit: enough to
    tell for any transmit power, antenna or quality whether the zone is reached, and how much
    of it (the shipped DOK list, DECISIONS #723)."""

    # Share of all the zone's cells within the limit.
    share: float
    # The lowest loss, then the loss that _PROFILE_PERCENTS of all cells stay within, as far as the
    # limit; 0.1 dB, far finer than the model. Empty: no cell within the limit.
    losses_db: tuple[float, ...]
    limit_db: float

    @classmethod
    def of(cls, losses: np.ndarray, cell_count: int, limit_db: float) -> LossProfile:
        within = np.sort(losses[losses <= limit_db + 1e-9])
        ranks = [0, *(math.ceil(cell_count * percent / 100) - 1 for percent in _PROFILE_PERCENTS)]
        return cls(len(within) / cell_count,
                   tuple(round(float(within[rank]), 1) for rank in ranks if rank < len(within)), limit_db)

    def coverage(self, maximum_loss_db: float, budget_db: float) -> tuple[float, float]:
        """coverage_shares()' (share of cells within `maximum_loss_db`, their mean quality %),
        between the stored shares by interpolation - it only ranks repeaters against each other."""
        if not self.losses_db or self.losses_db[0] > maximum_loss_db:
            return 0.0, 0.0
        shares = [0.0, *(percent / 100 for percent in _PROFILE_PERCENTS[:len(self.losses_db) - 1])]
        losses = list(self.losses_db)
        if self.share > shares[-1]:
            shares.append(self.share)
            losses.append(max(self.limit_db, losses[-1]))
        reached = float(np.interp(maximum_loss_db, losses, shares))
        sample = np.interp(np.linspace(0.0, reached, 41), shares, losses)
        return reached, float(np.clip(5.0 * (budget_db - sample), 0.0, 100.0).mean())


# Bump when coverage_shares()' result changes meaning for the same inputs. 3: one file per zone
# and stations, a share per repeater (was: per repeater set).
COVERAGE_SHARE_CACHE_VERSION = 3


def coverage_shares(
    parts: Sequence[Sequence[Sequence[tuple[float, float]]]],
    repeaters: Sequence[Any],
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
    elevations: radiohorizon.ElevationSource,
    cache_dir: Path,
    *,
    minimum_quality_percent: float = DEFAULT_MIN_DIRECTION_QUALITY_PERCENT,
    progress: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    use_shipped: bool = True,
    radio_powers_w: RadioPowers = (None, None),
) -> dict[str, tuple[float, float]] | None:
    """Per repeater (_repeater_key()): (coverage share, mean quality) over the zone - the
    share of the zone's hexagons that reach it at `minimum_quality_percent` both ways, and
    the mean quality over those that do. For cutting a full zone (codeplug's
    cut_full_zones_by "coverage", DECISIONS #596): owner, "Die, die von am wenigsten
    Sechsecken erreicht werden in der zone?".

    The same fixed H3_RESOLUTION cells, plans and path-loss cache as
    select_repeaters_for_zone() (_ZoneLinkGrid, DECISIONS #604): an outside repeater's
    links are mostly there already; inside repeaters, which the selection never evaluates,
    get theirs in the same Rust run. Cells gate 2 excludes count as not reached. Cached per
    zone (geometry, stations, heights, quality) and repeater: a repeater's share does not
    depend on the others, and a full zone's cut asks again with fewer repeaters each pass
    (owner's log: 236, then 160 repeaters, all computed again, since the cache was keyed
    by the whole set). A repeater whose links stay missing (no Rust binary, no elevation)
    has no entry. None: nothing to rank by (cached_only() and no cached result,
    or no cell at all) - the caller falls back to distance. `radio_powers_w`: as in
    select_repeaters_for_zone_parts()."""
    groups = _by_radio_station(repeaters, radio_station, radio_powers_w)
    if len(groups) > 1:
        merged_shares: dict[str, tuple[float, float]] = {}
        for station, members in groups.items():
            group_shares = coverage_shares(
                parts, members, repeater_station, station, repeater_height_m, radio_height_m, elevations,
                cache_dir, minimum_quality_percent=minimum_quality_percent, progress=progress,
                cancel_event=cancel_event, use_shipped=use_shipped,
            )
            if group_shares is None:
                return None
            merged_shares |= group_shares
        return merged_shares
    radio_station = next(iter(groups), radio_station)
    polygons = _normalized_polygons([list(polygon) for part in parts for polygon in part])
    usable = [
        repeater for repeater in repeaters
        if getattr(repeater, "latitude", None) is not None and getattr(repeater, "longitude", None) is not None
        and float(getattr(repeater, "rx_frequency", 0.0) or 0.0) > 0
    ]
    if not polygons or not usable:
        return None
    # Covering a zone with cells takes longer than reading its shares, and only their digest is
    # needed to find them: kept, so the cells themselves are built only to compute.
    support_cells: list[_SupportCell] | None = None
    cells_key = ("support cells", hashlib.sha256(json.dumps(polygons).encode("utf-8")).digest())
    cells_digest = memory_store.STORE.get(memory_store.RESULTS, cells_key)
    if cells_digest is None:
        support_cells = _support_cells_of(polygons)
        cells_digest = "" if not support_cells else hashlib.sha256(
            ",".join(cell.cell_id for cell in support_cells).encode("utf-8")).hexdigest()
        memory_store.STORE.put(memory_store.RESULTS, cells_key, cells_digest, 500)
    if not cells_digest:
        return None
    payload = {
        "cache_version": COVERAGE_SHARE_CACHE_VERSION, "algorithm_version": ALGORITHM_VERSION,
        "h3_resolution": H3_RESOLUTION,
        "cells": cells_digest,
        "repeater_station": _station_cache_payload(repeater_station),
        "radio_station": _station_cache_payload(radio_station),
        "repeater_height_mm": radiohorizon.meters_to_mm(repeater_height_m),
        "radio_height_mm": radiohorizon.meters_to_mm(radio_height_m),
        "minimum_quality_percent": minimum_quality_percent,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    path = Path(cache_dir) / "radiohorizon-zone-shares" / f"{digest}.json"
    stored_shares = _kept_zone_shares(path)
    wanted = {_repeater_key(repeater) for repeater in usable}
    if wanted <= stored_shares.keys():
        return {key: stored_shares[key] for key in wanted}
    if use_shipped:
        shipped = _shipped_coverage_shares(
            polygons, usable, repeater_station, radio_station, repeater_height_m, radio_height_m,
            minimum_quality_percent,
        )
        if shipped is not None:
            return shipped
    if getattr(_cached_only_context, "active", False):
        return None
    report = progress or (lambda _message: None)
    if support_cells is None:
        support_cells = _support_cells_of(polygons)
    known_shares = {key: stored_shares[key] for key in wanted if key in stored_shares}
    usable = [repeater for repeater in usable if _repeater_key(repeater) not in known_shares]
    report(f"Coverage share: {len(usable)} repeaters over {len(support_cells)} cells.")
    shares: dict[str, tuple[float, float]] = {}
    # Only a share from every link of the plan (or none needed) is stored.
    complete_keys: set[str] = set()
    for key, losses, complete, grid in _all_zone_losses(
        support_cells, usable, repeater_station, radio_station, repeater_height_m, radio_height_m,
        elevations, cache_dir, minimum_quality_percent, report, cancel_event,
    ):
        quality = grid.quality(losses)
        reaching = quality[quality >= minimum_quality_percent]
        # Cells outside the plan (gate 2) cannot reach the quality: they count as not reached.
        shares[key] = (
            float(len(reaching)) / len(support_cells), float(reaching.mean()) if len(reaching) else 0.0)
        if complete:
            complete_keys.add(key)
    if complete_keys:
        # Read again before the write: another worker may have added its repeaters meanwhile.
        merged = _read_zone_shares(path) | {key: shares[key] for key in complete_keys}
        source_cache.write_atomic(path, json.dumps({
            "cache_version": COVERAGE_SHARE_CACHE_VERSION, "shares": {k: list(v) for k, v in merged.items()},
        }).encode("utf-8"))
    return known_shares | shares


def _all_zone_losses(
    support_cells: list[_SupportCell], repeaters: Sequence[Any],
    repeater_station: radiohorizon.RadioStation, radio_station: radiohorizon.RadioStation,
    repeater_height_m: float, radio_height_m: float, elevations: radiohorizon.ElevationSource,
    cache_dir: Path, minimum_quality_percent: float, report: Callable[[str], None],
    cancel_event: threading.Event | None,
) -> Iterator[tuple[str, np.ndarray, bool, _ZoneLinkGrid]]:
    """(_repeater_key(), known path losses, all of the plan known, grid) per repeater over every
    cell of the zone its plan holds; no losses where gate 1 or 2 proved that no cell can reach
    the quality. Nothing for a repeater without terrain or with most links unknown."""
    grid = _ZoneLinkGrid.build(
        support_cells, elevations, repeater_station, radio_station, repeater_height_m,
        radio_height_m, minimum_quality_percent, cache_dir, keep_unused_plans=True,
    )
    # Plans and missing links in one Rust run, exactly as the selection does it - for the
    # zone's repeaters outside, these are the selection's own plans and path losses.
    _prewarm_via_rust(
        "coverage share", repeaters, grid.cells, grid.lats, grid.lons, grid.elevations,
        grid.lowest_elevation_m, grid.highest_elevation_m, repeater_height_m, radio_height_m,
        grid.repeater_height_mm, grid.radio_height_mm, grid.maximum_path_loss_db,
        elevations, Path(cache_dir), report, cancel_event, None, None, grid.plan_cache,
    )
    if cancel_event is not None and cancel_event.is_set():
        raise ZoneCheckCancelled("cancelled")
    for repeater in repeaters:
        key = _repeater_key(repeater)
        stored = grid.plan_cache.get(repeater)
        if stored is None:
            continue  # no terrain at the repeater or a failed plan: unranked
        plan = stored[4]
        if plan.kind != "full":
            yield key, np.array([]), True, grid
            continue
        try:
            evaluator = RepeaterPathLossEvaluator(
                repeater, repeater_height_m, radio_height_m, elevations, Path(cache_dir))
        except ValueError:
            continue
        losses = evaluator.path_losses_db(plan.fine_cells)
        known = losses[~np.isnan(losses)]
        if len(known) * 2 < len(plan.fine_cells):
            continue  # most links unknown: unranked rather than ranked on a corner
        yield key, known, len(known) == len(plan.fine_cells), grid
    grid.plan_cache.flush()


def zone_loss_profiles(
    polygons: Sequence[Sequence[tuple[float, float]]], repeaters: Sequence[Any],
    repeater_station: radiohorizon.RadioStation, radio_station: radiohorizon.RadioStation,
    repeater_height_m: float, radio_height_m: float, elevations: radiohorizon.ElevationSource,
    cache_dir: Path, minimum_quality_percent: float,
) -> tuple[int, dict[str, LossProfile]]:
    """(support cell count, {_repeater_key(): profile}) of a zone, for the shipped DOK list. A
    repeater some of whose links stay missing has no entry."""
    support_cells = _support_cells_of(_normalized_polygons([list(polygon) for polygon in polygons]))
    limit_db = maximum_link_loss_db(repeater_station, radio_station, minimum_quality_percent)
    if not repeaters:
        return len(support_cells), {}
    return len(support_cells), {
        key: LossProfile.of(losses, len(support_cells), limit_db)
        for key, losses, complete, _grid in _all_zone_losses(
            support_cells, repeaters, repeater_station, radio_station, repeater_height_m, radio_height_m,
            elevations, cache_dir, minimum_quality_percent, lambda _message: None, None)
        if complete
    }


def _support_cells_of(polygons: Sequence[Sequence[tuple[float, float]]]) -> list[_SupportCell]:
    _area_km2, area, normalized, origin_lat, origin_lon = _polygon_area_km2(polygons)
    return _support_cells(area, normalized, origin_lat, origin_lon)


def _kept_zone_shares(path: Path) -> dict[str, tuple[float, float]]:
    """_read_zone_shares(), from RAM while the file is unchanged. Not to be modified."""
    stamp = _file_stamp(path)
    if stamp is None:
        return {}
    key = ("shares", str(path), stamp)
    shares = memory_store.STORE.get(memory_store.RESULTS, key)
    if shares is None:
        shares = _read_zone_shares(path)
        # About 300 bytes an entry: key text, two floats, tuple and dict slot.
        memory_store.STORE.put(memory_store.RESULTS, key, shares, 1000 + 300 * len(shares))
    return shares


def _read_zone_shares(path: Path) -> dict[str, tuple[float, float]]:
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if int(cached["cache_version"]) == COVERAGE_SHARE_CACHE_VERSION:
            return {key: (float(value[0]), float(value[1])) for key, value in cached["shares"].items()}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def _shipped_coverage_shares(
    polygons: Sequence[Sequence[tuple[float, float]]], repeaters: Sequence[Any],
    repeater_station: radiohorizon.RadioStation, radio_station: radiohorizon.RadioStation,
    repeater_height_m: float, radio_height_m: float, minimum_quality_percent: float,
) -> dict[str, tuple[float, float]] | None:
    """Coverage shares summed from the shipped DOK list's loss profiles when every polygon
    is an OV cell in it and every repeater is decided there - a DOK or Distrikt
    zone is a union of those cells (DECISIONS #605). An H3 cell on a border between two OV
    cells counts in both: close enough for ranking a cut. None: compute instead."""
    import dok_reachability

    cells = []
    for polygon in polygons:
        cell = dok_reachability.shipped_cell(zone_loss_digest([polygon], repeater_height_m, radio_height_m))
        if cell is None or not cell.cell_count:
            return None
        cells.append(cell)
    budget_db = link_budget_db(repeater_station, radio_station)
    maximum_loss_db = maximum_link_loss_db(repeater_station, radio_station, minimum_quality_percent)
    total_cells = sum(cell.cell_count for cell in cells)
    shares: dict[str, tuple[float, float]] = {}
    for repeater in repeaters:
        key = dok_reachability.repeater_band_key(repeater)
        reached = 0.0
        quality_sum = 0.0
        for cell in cells:
            reachable = cell.reachable(key, maximum_loss_db)
            if reachable is None:
                return None
            if reachable:
                share, mean = cell.profiles[key].coverage(maximum_loss_db, budget_db)
                reached += share * cell.cell_count
                quality_sum += share * cell.cell_count * mean
        shares[_repeater_key(repeater)] = (reached / total_cells, quality_sum / reached if reached else 0.0)
    return shares


def zone_support_cell_count(polygons: Sequence[Sequence[tuple[float, float]]]) -> int:
    """How many fixed-resolution H3 support cells cover `polygons` - the denominator of
    coverage_shares()."""
    return len(_support_cells_of(polygons))


def coverage_share_key(repeater: Any) -> str:
    """coverage_shares()' key of `repeater`."""
    return _repeater_key(repeater)


def geo_zone_polygons(spec: Any) -> list[list[tuple[float, float]]]:
    """Return the exact lat/lon polygons used by codeplug geo-zone membership."""
    from codeplug import _geo_zone_hulls, _xy_to_latlon

    hulls, origin_lat, origin_lon = _geo_zone_hulls(spec)
    return [
        [_xy_to_latlon(x, y, origin_lat, origin_lon) for x, y in hull]
        for hull in hulls
        if len(hull) >= 3
    ]


def geo_zone_circle(spec: Any) -> tuple[float, float, float] | None:
    """(lat, lon, radius_km) if `spec`'s matched area is exactly one circle - the case
    _geo_zone_hulls() itself calls out as "a single point is just its own circle
    regardless of mode". config_gui's Radio Horizon zone map uses this to draw a true
    L.circle instead of the 24-vertex polygon approximation _geo_zone_hulls() needs for
    hull-based repeater matching (that constant stays as-is; smoothness there doesn't
    matter for matching, and it's shared with real geo-zone membership elsewhere).
    None for any zone whose matched area is a hull of more than one circle."""
    points = getattr(spec, "points", None) or []
    radius_km = getattr(spec, "radius_km", 0) or 0
    if len(points) == 1 and radius_km > 0:
        lat, lon = points[0]
        return float(lat), float(lon), float(radius_km)
    return None


def zone_map_data(
    polygons: Sequence[Sequence[tuple[float, float]]], repeaters: Iterable[Any],
) -> tuple[list[list[tuple[float, float]]], list[list[tuple[float, float]]], list[Any]]:
    """Return exact boundary, buffered search boundary, and displayed candidate repeaters."""
    import shapely
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    polygons = _normalized_polygons(polygons)
    coordinates = [point for polygon in polygons for point in polygon]
    origin_lat = sum(lat for lat, _lon in coordinates) / len(coordinates)
    origin_lon = _mean_longitude(lon for _lat, lon in coordinates)
    area = unary_union([
        Polygon([_project(lat, lon, origin_lat, origin_lon) for lat, lon in polygon])
        for polygon in polygons
    ])
    buffered = area.buffer(MAX_CANDIDATE_DISTANCE_KM * 1000.0)
    buffered_geoms = getattr(buffered, "geoms", None)
    geometries = list(buffered_geoms) if buffered_geoms is not None else [buffered]
    buffer_polygons = [
        [_unproject(x, y, origin_lat, origin_lon) for x, y in geometry.exterior.coords]
        for geometry in geometries if not geometry.is_empty
    ]
    located = [
        repeater for repeater in repeaters
        if getattr(repeater, "latitude", None) is not None and getattr(repeater, "longitude", None) is not None
    ]
    points = shapely.points(_project_points(
        np.array([float(repeater.latitude) for repeater in located], dtype=np.float64),
        np.array([float(repeater.longitude) for repeater in located], dtype=np.float64),
        origin_lat, origin_lon,
    ))
    shapely.prepare(buffered)
    displayed_by_key = {
        _repeater_key(located[position]): located[position]
        for position in np.flatnonzero(shapely.covers(buffered, points)).tolist()
    }
    return polygons, buffer_polygons, list(displayed_by_key.values())


def zone_centroid(
    polygons: Sequence[Sequence[tuple[float, float]]], circle: tuple[float, float] | None = None,
) -> tuple[float, float]:
    """The zone's own geometric center - explicitly requested, to place the radio there when
    a new zone is selected (config_gui.RadioHorizonDialog._zone_selected()). A circle-based
    zone (a single-point GEO zone with just a center+radius) already has an exact center,
    passed in directly; a polygon-based zone (DOK Voronoi cell(s), a Distrikt union, or a
    shaped GEO zone) gets it from its own projected-area centroid - the same local-planar
    projection every other area computation here already uses (_project()/_unproject()), not
    a naive unweighted mean of boundary points, which would place the point wrong for the
    same non-convex/multi-part shapes unary_union() already exists elsewhere to handle
    correctly."""
    if circle is not None:
        return float(circle[0]), float(circle[1])
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    normalized = _normalized_polygons(polygons)
    coordinates = [point for polygon in normalized for point in polygon]
    origin_lat = sum(lat for lat, _lon in coordinates) / len(coordinates)
    origin_lon = _mean_longitude(lon for _lat, lon in coordinates)
    area = unary_union([
        Polygon([_project(lat, lon, origin_lat, origin_lon) for lat, lon in polygon])
        for polygon in normalized
    ])
    centroid = area.centroid
    return _unproject(centroid.x, centroid.y, origin_lat, origin_lon)


def _station_cache_payload(station: radiohorizon.RadioStation) -> dict:
    return {
        "power_mode": station.power_mode,
        "power_w": station.power_w,
        "cable_loss_db": station.cable_loss_db,
        "antenna_gain_dbi": station.antenna_gain_dbi,
        "receiver_sensitivity_dbm": station.receiver_sensitivity_dbm,
    }


_KEYS_PLACEHOLDER = "<repeater keys>"


def _zone_result_cache_key(
    polygons: list[list[tuple[float, float]]],
    candidates: _CandidateSet,
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
    minimum_quality_percent: float,
) -> str:
    """Identifies a zone by its actual geometry and evaluation parameters, deliberately
    NOT by `zone_name` - a rename must still hit this cache, and two differently-configured
    zones that happen to share a name must not collide. `candidates` is the full deduplicated
    candidate universe handed to select_repeaters_for_zone(), keyed the same way as the
    per-repeater path-loss cache (callsign/frequency/position) and sorted so candidate order
    doesn't affect the digest - if the underlying repeater data changes at all (a new
    repeater in range, a moved or retuned one), the key changes and this cache misses."""
    payload = _zone_parameter_payload(
        polygons, repeater_station, radio_station, repeater_height_m, radio_height_m,
        minimum_quality_percent,
    )
    # The keys are the same for every part of a zone, so their JSON text is made once and put
    # in here: the same digest as serializing all of it, which existing cache files need.
    payload["repeater_keys"] = _KEYS_PLACEHOLDER
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).replace(
        json.dumps(_KEYS_PLACEHOLDER), candidates.sorted_keys_json, 1)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _zone_parameter_payload(
    polygons: list[list[tuple[float, float]]],
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
    minimum_quality_percent: float,
) -> dict[str, Any]:
    return {
        "cache_version": ZONE_RESULT_CACHE_VERSION,
        "algorithm_version": ALGORITHM_VERSION,
        "max_candidate_distance_km": MAX_CANDIDATE_DISTANCE_KM,
        "h3_resolution": H3_RESOLUTION,
        "polygons": polygons,
        "repeater_station": _station_cache_payload(repeater_station),
        "radio_station": _station_cache_payload(radio_station),
        "repeater_height_mm": radiohorizon.meters_to_mm(repeater_height_m),
        "radio_height_mm": radiohorizon.meters_to_mm(radio_height_m),
        "minimum_quality_percent": minimum_quality_percent,
    }


def _zone_verdict_cache_path(
    cache_dir: Path,
    polygons: list[list[tuple[float, float]]],
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
    minimum_quality_percent: float,
) -> Path:
    """Per-candidate verdicts of one zone geometry + evaluation parameters, WITHOUT the
    candidate set in the key (unlike _zone_result_cache_key()). Owner: a refreshed
    repeater list that moved two repeaters by a few metres re-checked five whole zones
    (minutes) although the path losses were all cached and four of five results came out
    identical. A candidate's verdict depends only on its own key (callsign/frequency/
    position) and these parameters, never on the other candidates - so only new or changed
    repeaters need checking. Same directory as the zone results, so the cache dialog's
    "Radio Horizon membership" entry counts and clears both.

    Read only since the limits file (_zone_limits_cache_path(), DECISIONS #723) took over:
    what older versions computed stays usable."""
    digest = zone_verdict_digest(
        polygons, repeater_station, radio_station, repeater_height_m, radio_height_m,
        minimum_quality_percent,
    )
    return Path(cache_dir) / "radiohorizon-zone-result" / f"verdicts-{digest}.json"


def zone_loss_digest(
    polygons: Sequence[Sequence[tuple[float, float]]], repeater_height_m: float, radio_height_m: float,
) -> str:
    """Identity of everything the path losses into a zone depend on: outline, antenna heights,
    algorithm. Stations and quality are not in it (maximum_link_loss_db())."""
    payload = {
        "algorithm_version": ALGORITHM_VERSION, "max_candidate_distance_km": MAX_CANDIDATE_DISTANCE_KM,
        "h3_resolution": H3_RESOLUTION, "polygons": _normalized_polygons([list(polygon) for polygon in polygons]),
        "repeater_height_mm": radiohorizon.meters_to_mm(repeater_height_m),
        "radio_height_mm": radiohorizon.meters_to_mm(radio_height_m),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def zone_verdict_digest(
    polygons: list[list[tuple[float, float]]],
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
    minimum_quality_percent: float,
) -> str:
    """Identity of one zone geometry + every evaluation parameter."""
    payload = _zone_parameter_payload(
        _normalized_polygons(polygons), repeater_station, radio_station, repeater_height_m,
        radio_height_m, minimum_quality_percent,
    )
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_zone_verdicts(path: Path) -> tuple[dict[str, bool], int]:
    """(repeater key -> accepted, support cell count); empty on any read problem."""
    data = _load_zone_result(path)
    if data is None:
        return {}, 0
    try:
        verdicts = {str(key): bool(value) for key, value in dict(data["verdicts"]).items()}
        return verdicts, int(data.get("support_point_count", 0))
    except (KeyError, TypeError, ValueError):
        return {}, 0


# Repeater key -> (lowest loss limit known to reach the zone, highest known not to).
_LossLimits = dict[str, tuple[float | None, float | None]]


def _zone_limits_cache_path(
    cache_dir: Path, polygons: Sequence[Sequence[tuple[float, float]]], repeater_height_m: float,
    radio_height_m: float,
) -> Path:
    """Own verdicts of one zone geometry for every station at once: a repeater reached at one
    loss limit is reached at any higher one, one not reached at no lower one. So codeplugs that
    differ in power, antenna or quality share what the others computed (DECISIONS #723)."""
    digest = zone_loss_digest(polygons, repeater_height_m, radio_height_m)
    return Path(cache_dir) / "radiohorizon-zone-result" / f"limits-{digest}.json"


def _load_zone_limits(path: Path) -> tuple[_LossLimits, int]:
    data = _load_zone_result(path)
    if data is None:
        return {}, 0
    try:
        return (
            {str(key): (reached, missed) for key, (reached, missed) in dict(data["limits"]).items()},
            int(data.get("support_point_count", 0)),
        )
    except (KeyError, TypeError, ValueError):
        return {}, 0


def _own_zone_verdicts(
    cache_dir: Path, polygons: list[list[tuple[float, float]]],
    repeater_station: radiohorizon.RadioStation, radio_station: radiohorizon.RadioStation,
    repeater_height_m: float, radio_height_m: float, minimum_quality_percent: float,
) -> tuple[dict[str, bool], int]:
    """(repeater key -> accepted, support cell count) from both verdict files."""
    verdicts, count = _load_zone_verdicts(_zone_verdict_cache_path(
        cache_dir, polygons, repeater_station, radio_station, repeater_height_m, radio_height_m,
        minimum_quality_percent,
    ))
    limits, limits_count = _load_zone_limits(
        _zone_limits_cache_path(cache_dir, polygons, repeater_height_m, radio_height_m))
    maximum_loss_db = maximum_link_loss_db(repeater_station, radio_station, minimum_quality_percent)
    for key, (reached, missed) in limits.items():
        if reached is not None and maximum_loss_db >= reached - LINK_LOSS_TOLERANCE_DB:
            verdicts[key] = True
        elif missed is not None and maximum_loss_db <= missed + LINK_LOSS_TOLERANCE_DB:
            verdicts[key] = False
    return verdicts, limits_count or count


def _save_zone_limits(
    path: Path, verdicts: dict[str, bool], maximum_loss_db: float, support_point_count: int,
) -> None:
    """Merges with what is on disk (another process may have added verdicts meanwhile); a
    lost race only costs a recheck, never a wrong verdict - each entry is self-contained."""
    limits, _count = _load_zone_limits(path)
    limit_db = round(maximum_loss_db, 4)
    for key, accepted in verdicts.items():
        reached, missed = limits.get(key, (None, None))
        if accepted:
            reached = limit_db if reached is None else min(reached, limit_db)
            missed = missed if missed is not None and missed < reached else None
        else:
            missed = limit_db if missed is None else max(missed, limit_db)
            reached = reached if reached is not None and reached > missed else None
        limits[key] = (reached, missed)
    _save_zone_result(path, {
        "cache_version": ZONE_RESULT_CACHE_VERSION,
        "limits": limits,
        "support_point_count": support_point_count,
    })


def _load_zone_result(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if int(data["cache_version"]) != ZONE_RESULT_CACHE_VERSION:
            return None
        return data
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def _file_stamp(path: Path) -> tuple[int, int] | None:
    """(mtime, size), None without the file: what a copy of its content in RAM is good for."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


@dataclass(frozen=True)
class _KeptZoneResult:
    """A cached zone part's result as kept in RAM: ranks in the candidate keys' sorted order
    (_CandidateSet.key_rank), a few KB. Never the repeater objects - every build has its own
    and changes them."""

    inside: np.ndarray
    accepted: np.ndarray
    rejected: np.ndarray
    unshipped: np.ndarray
    support_point_count: int
    shipped_count: int
    shipped_as_of: str

    def result(self, candidates: _CandidateSet) -> ZoneRepeaterResult:
        inside, accepted, rejected, unshipped = (
            candidates.pick(candidates.by_key_order[ranks].tolist())
            for ranks in (self.inside, self.accepted, self.rejected, self.unshipped)
        )
        return ZoneRepeaterResult(
            repeaters=tuple(sorted(
                [*inside, *accepted],
                key=lambda repeater: (str(repeater.callsign).casefold(), float(repeater.rx_frequency)),
            )),
            inside_count=len(inside),
            outside_candidate_count=len(accepted) + len(rejected),
            accepted_outside_count=len(accepted),
            support_point_count=self.support_point_count,
            cache_hit=True,
            inside_repeaters=inside,
            accepted_outside_repeaters=accepted,
            rejected_outside_repeaters=rejected,
            shipped_verdict_count=self.shipped_count,
            shipped_as_of=self.shipped_as_of,
            unshipped_repeaters=unshipped,
        )


def _keep_zone_result(
    key: Any, candidates: _CandidateSet, inside: list[int], accepted: list[int], rejected: list[int],
    unshipped: list[int], *, support_point_count: int, shipped_count: int = 0, shipped_as_of: str = "",
) -> _KeptZoneResult:
    """The result in its RAM form, kept under `key` unless that is None."""
    ranks = [
        candidates.key_rank[np.array(positions, dtype=np.int32)]
        for positions in (inside, accepted, rejected, unshipped)
    ]
    kept = _KeptZoneResult(ranks[0], ranks[1], ranks[2], ranks[3], support_point_count, shipped_count, shipped_as_of)
    if key is not None:
        # 1000 bytes: the key's text, four array objects and the store's own entry.
        memory_store.STORE.put(memory_store.RESULTS, key, kept, 1000 + sum(rank.nbytes for rank in ranks))
    return kept


def _save_zone_result(path: Path, data: dict) -> None:
    # Several threads, and a CLI beside the GUI, save the same file (the key leaves the zone's
    # name out): write_atomic() has a name per writer and waits for a reader. Without that wait
    # a generation ended with "[WinError 5] Access is denied" on a verdict file. A file still
    # held after it costs only a later recomputation, never the run.
    try:
        source_cache.write_atomic(path, json.dumps(data).encode("utf-8"))
    except PermissionError as exc:
        print(f"Radio Horizon: result not cached, file in use: {exc}")


def _accepted_by_contained_parts(
    area: Any, origin_lat: float, origin_lon: float,
    parts: Sequence[Sequence[Sequence[tuple[float, float]]]],
    candidates: _CandidateSet, positions: Iterable[int], cache_dir: Path,
    repeater_station: radiohorizon.RadioStation, radio_station: radiohorizon.RadioStation,
    repeater_height_m: float, radio_height_m: float, minimum_quality_percent: float,
    use_shipped: bool,
) -> tuple[list[int], int, str]:
    """Those of `positions` a part wholly inside `area` already reaches (select_repeaters_for_zone()'s
    `contained_parts`): (accepted, how many of them only the shipped list knew, its date)."""
    from shapely.geometry import Polygon

    import dok_reachability

    # A metre of slack: a cell sharing the zone's edge must not fail on rounding.
    zone = area.buffer(1.0)
    min_x, min_y, max_x, max_y = zone.bounds
    maximum_loss_db = maximum_link_loss_db(repeater_station, radio_station, minimum_quality_percent)
    reachable_own: set[str] = set()
    reachable_shipped: set[str] = set()
    as_of = ""
    for part in parts:
        normalized = _normalized_polygons(part)
        projected = [
            [_project(lat, lon, origin_lat, origin_lon) for lat, lon in polygon] for polygon in normalized
        ]
        xs = [x for polygon in projected for x, _y in polygon]
        ys = [y for polygon in projected for _x, y in polygon]
        if not xs or min(xs) < min_x or max(xs) > max_x or min(ys) < min_y or max(ys) > max_y:
            continue
        if not all(zone.contains(Polygon(polygon)) for polygon in projected):
            continue
        verdicts, _count = _own_zone_verdicts(
            cache_dir, normalized, repeater_station, radio_station, repeater_height_m,
            radio_height_m, minimum_quality_percent,
        )
        reachable_own.update(key for key, reachable in verdicts.items() if reachable)
        if use_shipped:
            shipped = dok_reachability.shipped_cell(zone_loss_digest(normalized, repeater_height_m, radio_height_m))
            if shipped is not None and shipped.profiles:
                reachable_shipped.update(key for key in shipped.profiles if shipped.reachable(key, maximum_loss_db))
                as_of = max(as_of, shipped.as_of)
    accepted: list[int] = []
    shipped_only = 0
    for position in positions:
        if candidates.keys[position] in reachable_own:
            accepted.append(position)
        elif candidates.band_keys[position] in reachable_shipped:
            accepted.append(position)
            shipped_only += 1
    return accepted, shipped_only, as_of if shipped_only else ""


def select_repeaters_for_zone(
    zone_name: str,
    polygons: Sequence[Sequence[tuple[float, float]]],
    repeaters: Iterable[Any],
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
    elevations: radiohorizon.ElevationSource,
    cache_dir: Path,
    *,
    minimum_quality_percent: float = DEFAULT_MIN_DIRECTION_QUALITY_PERCENT,
    progress: ProgressCallback | None = None,
    phase_progress: ProgressSink | None = None,
    cancel_event: threading.Event | None = None,
    use_shipped: bool = True,
    contained_parts: Sequence[Sequence[Sequence[tuple[float, float]]]] = (),
    prepared: _CandidateSet | None = None,
) -> ZoneRepeaterResult:
    """Return geometric members plus sufficiently reachable external repeaters.

    An external repeater is accepted the moment AT LEAST ONE H3 support cell covering the
    zone reaches the configured minimum quality in both calculated directions - no
    minimum-area/-percentage threshold (removed entirely; see DECISIONS.md). A candidate's
    cells are checked nearest first, stopping at the first hit. External candidates are evaluated nearest-boundary first up to the
    configured distance. Terrain-derived path loss per repeater/H3-cell-center pair is
    cached (see _RepeaterPathLossCache), and so is the overall membership decision for a
    given combination of zone geometry, candidate repeater set, and evaluation parameters
    (see _zone_result_cache_key() - identified by those, deliberately not by `zone_name`, so
    a rename still hits the cache and a same-named but differently-configured zone never
    collides with it). Either cache is skipped the moment anything relevant actually
    changes - callers never need to invalidate anything themselves.

    Shipped DOK list (dok_reachability.py, DECISIONS #561, #723): for an OV cell with the
    same antenna heights, an outside candidate without an own verdict takes the shipped one by
    callsign and band; only a callsign/band the list does not know is computed here. Own
    verdicts always win. A result using shipped verdicts is not saved as a whole-zone
    result, so a later list or an own computation is never hidden behind it. `use_shipped`
    False (the list's own build) ignores the list.

    `contained_parts` (a geo zone: the OV cells): owner, "die Geo-Zonen sollten die
    beinhalteten DOK-Zonen nutzen". A part lying wholly inside the zone has only support
    cells the zone has too, so a repeater reaching it (own cached verdict or the shipped
    list, same parameters) reaches the zone - accepted without computing. Only "reachable"
    carries over; the zone has more cells, so "unreachable" is still checked here
    (DECISIONS #576).

    `prepared` (select_repeaters_for_zone_parts()): the candidate set of `repeaters`, so a
    zone's parts do not each prepare it again.

    `elevations` is shared, unwrapped, across every worker thread evaluating a candidate
    repeater in parallel below (see _coverage_worker_count()) - it must be safe to call
    concurrently from multiple threads. copernicus_dem.CopernicusDem (the only real
    implementation) is: its own decoded-tile cache is guarded by a lock held only around
    the cache's own bookkeeping, never across a tile download/decode, so several threads
    needing different tiles can actually decode them in parallel instead of queuing behind
    one global lock the way an earlier version of this function forced (confirmed live:
    visibly idle CPU cores on a 16-core machine despite several worker threads).

    Before evaluating external candidates, this also pre-warms the same
    radiohorizon-path-loss cache via the Rust `radiohorizon_precompute` binary (see
    `radiohorizon_precompute.run_rust_jobs_managed()`) if one happens to be built. Not merely a
    speed optimization: Python itself never computes a link's path loss (see
    MissingPathLossCacheError's own docstring) - a candidate whose links this prewarm pass
    doesn't end up covering (missing binary, a failed/cancelled Rust run, a genuine desync)
    is skipped rather than accepted/rejected on an actually-evaluated basis, so this DOES
    affect the result whenever it doesn't fully succeed.

    `cancel_event` (optional): checked before starting real work and periodically while it
    runs; raises ZoneCheckCancelled (see its own docstring) the moment it's set, instead of
    continuing a now-superseded build. A full cache hit above is always returned regardless
    - it does no new cache writes, so there is nothing for cancellation to protect against.

    Progress messages sent to `progress` are classified DEBUG/INFO/WARNING (see this
    function's own report() closure) and filtered against the process-wide minimum set via
    log_levels.set_log_level() - no `verbose_log` parameter here any more (replaced by that
    shared setting, itself driven by config.CpgenConfig.log_level / the "Allgemein" tab's own
    Log-Level combo): DEBUG shows every one of these (the old verbose_log=True behavior),
    INFO/WARNING/ERROR show progressively fewer (the old verbose_log=False default showed
    only what's now level="WARNING").
    """
    try:
        import h3
        import shapely
        from shapely.geometry import Polygon
        from shapely.ops import unary_union
    except ImportError as exc:
        raise RuntimeError("Zone coverage selection needs the 'shapely' dependency") from exc

    if not 1.0 <= minimum_quality_percent <= 100.0:
        raise ValueError("Minimum quality must be between 1 and 100 percent")
    progress_callback = progress or (lambda _message: None)
    progress_lock = threading.RLock()

    def report(message: str, *, level: str = "DEBUG") -> None:
        """DEBUG by default (the old verbose_log=True-only messages); pass level="WARNING"
        for something that should show through even at the default "INFO" configured level
        (the old important=True) - see log_levels.enabled()."""
        if not log_levels.enabled(level):
            return
        with progress_lock:
            progress_callback(message)

    def _check_cancelled() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise ZoneCheckCancelled(
                f"Zone {zone_name}: build cancelled."
            )

    cache_miss_lock = threading.Lock()
    cache_miss_details: list[str] = []

    def record_cache_miss(detail: str) -> None:
        """Called by _evaluate_candidate_inner() below (once per skipped candidate, from
        its own MissingPathLossCacheError catch - see that exception's own docstring for
        why the candidate is skipped instead of Python computing the link itself). See
        MAX_UNEXPECTED_CACHE_MISSES' own module-level docstring for why exceeding it raises
        instead of just logging."""
        with cache_miss_lock:
            cache_miss_details.append(detail)
            report(f"Zone {zone_name}: unexpected cache miss: {detail}.", level="WARNING")
            if len(cache_miss_details) > MAX_UNEXPECTED_CACHE_MISSES:
                raise RuntimeError(
                    f"Zone {zone_name}: more than {MAX_UNEXPECTED_CACHE_MISSES} unexpected "
                    "cache misses - Rust prewarm and the real evaluation are out of "
                    "sync. Details:\n" + "\n".join(cache_miss_details)
                )
    polygons = _normalized_polygons(polygons)
    candidate_set = prepared if prepared is not None else _CandidateSet(repeaters)

    zone_result_digest = _zone_result_cache_key(
        polygons, candidate_set, repeater_station, radio_station, repeater_height_m, radio_height_m,
        minimum_quality_percent,
    )
    zone_result_cache_path = Path(cache_dir) / "radiohorizon-zone-result" / f"{zone_result_digest}.json"
    verdict_path = _zone_verdict_cache_path(
        Path(cache_dir), polygons, repeater_station, radio_station, repeater_height_m,
        radio_height_m, minimum_quality_percent,
    )
    limits_path = _zone_limits_cache_path(Path(cache_dir), polygons, repeater_height_m, radio_height_m)
    # The verdict files' stamps: new own verdicts replace shipped ones, a cleared cache ends it.
    kept_key = (str(zone_result_cache_path), use_shipped, _file_stamp(verdict_path), _file_stamp(limits_path))

    def cached_result(kept: _KeptZoneResult) -> ZoneRepeaterResult:
        """The result object for this call's own repeater objects, and the "cached" phases."""
        if phase_progress is not None:
            for stage in PHASE_LABELS:
                phase_progress(ZoneProgress(stage, status="cached"))
        return kept.result(candidate_set)

    kept_result = memory_store.STORE.get(memory_store.RESULTS, kept_key)
    if kept_result is not None:
        report(f"Zone {zone_name}: result still in memory.")
        return cached_result(kept_result)
    cached_zone_result = _load_zone_result(zone_result_cache_path)
    if cached_zone_result is not None:
        position_of = candidate_set.position_of_key
        inside = [position_of[key] for key in cached_zone_result["inside_keys"]]
        accepted = [position_of[key] for key in cached_zone_result["accepted_outside_keys"]]
        rejected_outside = [position_of[key] for key in cached_zone_result["rejected_outside_keys"]]
        report(
            f"Zone {zone_name}: complete result taken from cache - {len(inside) + len(accepted)} repeaters "
            f"({len(inside)} inside, {len(accepted)} added by radio coverage); originally "
            f"{cached_zone_result['cached_link_count']} path losses from cache, "
            f"{cached_zone_result['calculated_link_count']} newly computed "
            f"({_cache_hit_percent(cached_zone_result['cached_link_count'], cached_zone_result['calculated_link_count'])} "
            f"cache hit rate), {cached_zone_result['assumed_unreachable_link_count']} assumed as 0 %/200 dB."
        )
        return cached_result(_keep_zone_result(
            kept_key, candidate_set, inside, accepted, rejected_outside,
            _not_in_shipped_list(
                candidate_set, [*accepted, *rejected_outside], polygons, repeater_height_m, radio_height_m,
                use_shipped,
            ),
            support_point_count=int(cached_zone_result["support_point_count"]),
        ))

    _check_cancelled()
    uncached_started_ns = time.perf_counter_ns()

    all_coordinates = [point for polygon in polygons for point in polygon]
    origin_lat = sum(lat for lat, _lon in all_coordinates) / len(all_coordinates)
    origin_lon = _mean_longitude(lon for _lat, lon in all_coordinates)
    area = unary_union(
        [Polygon([_project(lat, lon, origin_lat, origin_lon) for lat, lon in polygon]) for polygon in polygons]
    )
    if area.is_empty or not area.is_valid:
        raise ValueError("The zone polygons do not form a valid geographic area")

    candidate_catalog_started_ns = time.perf_counter_ns()
    # Positions into candidate_set.repeaters, from here to the evaluation.
    points = _project_points(candidate_set.lats, candidate_set.lons, origin_lat, origin_lon)
    maximum_distance_m = MAX_CANDIDATE_DISTANCE_KM * 1000.0
    min_x, min_y, max_x, max_y = area.bounds
    # Farther from the zone's bounding box than that is farther from the zone as well.
    near = np.flatnonzero(
        (points[:, 0] >= min_x - maximum_distance_m) & (points[:, 0] <= max_x + maximum_distance_m)
        & (points[:, 1] >= min_y - maximum_distance_m) & (points[:, 1] <= max_y + maximum_distance_m)
    )
    near_points = np.asarray(shapely.points(points[near]), dtype=object)
    shapely.prepare(area)
    is_inside = shapely.covers(area, near_points)
    inside = near[is_inside].tolist()
    beyond = near[~is_inside]
    distances = shapely.distance(area, near_points[~is_inside])
    in_reach = distances <= maximum_distance_m
    beyond, distances = beyond[in_reach], distances[in_reach]
    nearest_first = np.argsort(distances, kind="stable")
    outside = beyond[nearest_first].tolist()
    distance_of = dict(zip(outside, distances[nearest_first].tolist()))
    candidate_catalog_ns = time.perf_counter_ns() - candidate_catalog_started_ns
    report(
        f"Zone {zone_name}: {len(inside)} repeaters inside; {len(outside)} outside candidates "
        f"up to {MAX_CANDIDATE_DISTANCE_KM:g} km are checked by distance."
    )

    unshipped_positions = _not_in_shipped_list(
        candidate_set, outside, polygons, repeater_height_m, radio_height_m, use_shipped,
    )
    unshipped = candidate_set.pick(unshipped_positions)
    unshipped_text = unshipped_summary(unshipped)
    if unshipped_text is not None:
        import i18n

        report(f"Zone {zone_name}: {i18n.render(unshipped_text, translate=i18n.english)}", level="DEBUG")

    # Per-candidate verdicts (see _zone_limits_cache_path()): only candidates without one
    # are evaluated below. With every verdict known, the H3 grid and DEM are skipped too.
    maximum_loss_db = maximum_link_loss_db(repeater_station, radio_station, minimum_quality_percent)
    known_verdicts, known_support_point_count = _own_zone_verdicts(
        Path(cache_dir), polygons, repeater_station, radio_station, repeater_height_m, radio_height_m,
        minimum_quality_percent,
    )
    keys = candidate_set.keys
    known_accepted = [position for position in outside if known_verdicts.get(keys[position]) is True]
    unknown_outside = [position for position in outside if keys[position] not in known_verdicts]
    shipped_count = 0
    shipped_as_of = ""
    if unknown_outside and use_shipped:
        import dok_reachability

        shipped = dok_reachability.shipped_cell(zone_loss_digest(polygons, repeater_height_m, radio_height_m))
        if shipped is not None:
            still_unknown = []
            for position in unknown_outside:
                reachable = shipped.reachable(candidate_set.band_keys[position], maximum_loss_db)
                if reachable is None:
                    still_unknown.append(position)
                    continue
                shipped_count += 1
                if reachable:
                    known_accepted.append(position)
            unknown_outside = still_unknown
            shipped_as_of = shipped.as_of if shipped_count else ""
            if shipped_count:
                report(
                    f"Zone {zone_name}: {shipped_count} repeater verdicts from the shipped "
                    f"DOK list (as of {shipped.as_of}); {len(unknown_outside)} left to compute.",
                    level="DEBUG",
                )
    # What other zones' cells say is not in kept_key, so such a result is not kept in RAM.
    independent = not (unknown_outside and contained_parts)
    if unknown_outside and contained_parts:
        from_parts, from_parts_shipped, parts_as_of = _accepted_by_contained_parts(
            area, origin_lat, origin_lon, contained_parts, candidate_set, unknown_outside, Path(cache_dir),
            repeater_station, radio_station, repeater_height_m, radio_height_m,
            minimum_quality_percent, use_shipped,
        )
        if from_parts:
            known_accepted.extend(from_parts)
            reached = set(from_parts)
            unknown_outside = [position for position in unknown_outside if position not in reached]
            # A shipped verdict keeps the whole result from being stored, as above.
            shipped_count += from_parts_shipped
            shipped_as_of = max(shipped_as_of, parts_as_of)
            report(
                f"Zone {zone_name}: {len(from_parts)} repeaters reachable from OV cells inside "
                f"the zone ({from_parts_shipped} from the shipped DOK list); "
                f"{len(unknown_outside)} left to compute.",
            )
    if not unknown_outside:
        accepted_positions = set(known_accepted)
        rejected_outside = [position for position in outside if position not in accepted_positions]
        report(
            f"Zone {zone_name}: result rebuilt from {len(outside)} cached repeater verdicts "
            f"- {len(inside) + len(known_accepted)} repeaters ({len(inside)} inside, {len(known_accepted)} added "
            "by radio coverage); the candidate set changed, no verdict did."
        )
        if not shipped_count:
            _save_zone_result(zone_result_cache_path, {
                "cache_version": ZONE_RESULT_CACHE_VERSION,
                "inside_keys": [keys[position] for position in inside],
                "accepted_outside_keys": [keys[position] for position in known_accepted],
                "rejected_outside_keys": [keys[position] for position in rejected_outside],
                "support_point_count": known_support_point_count,
                "cached_link_count": 0,
                "calculated_link_count": 0,
                "assumed_unreachable_link_count": 0,
            })
        return cached_result(_keep_zone_result(
            kept_key if independent else None, candidate_set, inside, known_accepted, rejected_outside,
            unshipped_positions, support_point_count=known_support_point_count,
            shipped_count=shipped_count, shipped_as_of=shipped_as_of,
        ))
    if getattr(_cached_only_context, "active", False):
        raise ZoneNotCached(f"Zone {zone_name}: Radio Horizon not cached yet.")
    # The evaluation below works on the repeater objects themselves.
    unknown_candidates = [(distance_of[position], candidate_set.repeaters[position]) for position in unknown_outside]
    report(
        f"Zone {zone_name}: reachability cache missed "
        f"(hit rate {cache_hit_summary(0, 1)}); checking {len(unknown_outside)} of "
        f"{len(outside)} repeaters ({len(outside) - len(unknown_outside)} verdicts cached)."
    )
    if phase_progress is not None:
        phase_progress(ZoneProgress("preparation"))

    report(
        f"Zone {zone_name}: building global H3 grid (resolution {H3_RESOLUTION}). "
        "This computation can take a long time …"
    )
    h3_started_ns = time.perf_counter_ns()
    support_cells = _support_cells(area, polygons, origin_lat, origin_lon)
    h3_ns = time.perf_counter_ns() - h3_started_ns
    # Pre-extracted once (not per-candidate) so every candidate's own "sort by distance to
    # repeater" below can hand numpy the coordinates directly instead of rebuilding them -
    # see radiohorizon.distance_m_batch()'s own docstring for why that sort mattered enough
    # to vectorize at all.
    support_dem_started_ns = time.perf_counter_ns()
    grid = _ZoneLinkGrid.build(
        support_cells, elevations, repeater_station, radio_station, repeater_height_m,
        radio_height_m, minimum_quality_percent, cache_dir,
    )
    support_dem_ns = time.perf_counter_ns() - support_dem_started_ns
    support_lats, support_lons = grid.lats, grid.lons
    support_elevation_array = grid.elevations
    lowest_support_elevation_m = grid.lowest_elevation_m
    highest_support_elevation_m = grid.highest_elevation_m
    report(
        f"Zone {zone_name}: {len(support_cells)} H3 support cells cover the borders; "
        f"terrain heights {lowest_support_elevation_m:.0f}–{highest_support_elevation_m:.0f} m."
    )


    accepted = []
    cached_link_count = 0
    calculated_link_count = 0
    assumed_unreachable_link_count = 0
    repeater_height_mm, radio_height_mm = grid.repeater_height_mm, grid.radio_height_mm
    repeater_tx_eirp_dbm = grid.repeater_tx_eirp_dbm
    radio_rx_gain_db = grid.radio_rx_gain_db
    radio_rx_sensitivity_dbm = grid.radio_rx_sensitivity_dbm
    radio_tx_eirp_dbm = grid.radio_tx_eirp_dbm
    repeater_rx_gain_db = grid.repeater_rx_gain_db
    repeater_rx_sensitivity_dbm = grid.repeater_rx_sensitivity_dbm
    maximum_path_loss_db = grid.maximum_path_loss_db
    plan_cache = grid.plan_cache
    # Best-effort: fills radiohorizon-path-loss with every link the evaluation loop below
    # is about to need, via the (much faster) Rust radiohorizon_precompute binary if one
    # happens to be built - see _prewarm_via_rust()'s own docstring for why this is always
    # safe to skip and never changes the result, only how much of it is already cached once
    # the real per-candidate loop below starts.
    def prewarm(prewarm_repeaters: list[Any]) -> None:
        _prewarm_via_rust(
            zone_name, prewarm_repeaters,
            support_cells, support_lats, support_lons, support_elevation_array,
            lowest_support_elevation_m, highest_support_elevation_m,
            repeater_height_m, radio_height_m, repeater_height_mm, radio_height_mm,
            maximum_path_loss_db,
            elevations, cache_dir, report, cancel_event, phase_progress,
            lambda message: report(message, level="WARNING"),
            plan_cache,
        )
        _check_cancelled()

    prewarm([repeater for _distance, repeater in unknown_candidates])

    active_worker_count = 0
    active_worker_lock = threading.Lock()
    # candidate_index -> (plan kind, Rust verdict), filled by _evaluate_candidates_in_rust()
    # below; a candidate found here is not evaluated again in Python.
    rust_evaluations: dict[int, tuple[str, dict[str, Any]]] = {}

    def _result_from_rust_verdict(candidate, kind: str, verdict: dict[str, Any]):
        """The tuple `_evaluate_candidate_inner()` would return for this candidate."""
        candidate_index, boundary_distance, repeater = candidate
        timings = _ZonePerformanceTimings()
        if verdict.get("status") == "missing":
            exc = MissingPathLossCacheError(
                repeater, str(verdict.get("missing_cell")), str(verdict.get("digest"))
            )
            record_cache_miss(str(exc))
            return repeater, False, 0, 0, 0, (
                f"Zone {zone_name}: {repeater.callsign} skipped ({exc})",
            ), timings
        if kind == "none":
            return repeater, False, 0, 0, len(support_cells), (), timings
        if kind == "nearest":
            return repeater, False, int(verdict["cached"]), 0, len(support_cells) - 1, (), timings
        reachable = bool(verdict["reachable"])
        messages = [
            f"Zone {zone_name}: candidate {candidate_index}/{len(unknown_outside)} "
            f"{repeater.callsign} {float(repeater.rx_frequency):.5f} MHz "
            f"({boundary_distance / 1000.0:.1f} km to the border), needs at least "
            f"one H3 cell with {minimum_quality_percent:.0f} % quality in both "
            "directions.",
            f"Zone {zone_name}: {repeater.callsign} checked: "
            f"{verdict['evaluated']}/{verdict['total']} H3-{H3_RESOLUTION} cells.",
        ]
        if reachable:
            messages.append(
                f"Zone {zone_name}: {repeater.callsign} "
                f"{float(repeater.rx_frequency):.5f} MHz accepted (at least one "
                f"H3 cell reaches {minimum_quality_percent:.0f} % quality)."
            )
        else:
            messages.append(
                f"Zone {zone_name}: {repeater.callsign} "
                f"{float(repeater.rx_frequency):.5f} MHz rejected; no H3 cell "
                f"reaches {minimum_quality_percent:.0f} % quality."
            )
        return repeater, reachable, int(verdict["cached"]), 0, 0, tuple(messages), timings

    def evaluate_candidate(candidate):
        nonlocal active_worker_count
        prepared = rust_evaluations.get(candidate[0])
        if prepared is not None:
            return _result_from_rust_verdict(candidate, *prepared)
        with active_worker_lock:
            active_worker_count += 1
        try:
            return _evaluate_candidate_inner(candidate)
        finally:
            with active_worker_lock:
                active_worker_count -= 1

    def _evaluate_candidate_inner(candidate):
        candidate_started_ns = time.perf_counter_ns()
        candidate_timings = _ZonePerformanceTimings()
        candidate_index, boundary_distance, repeater = candidate
        try:
            evaluator = RepeaterPathLossEvaluator(
                repeater, repeater_height_m, radio_height_m,
                elevations, cache_dir, candidate_timings,
            )
        except ValueError:
            candidate_timings.candidate_ns = time.perf_counter_ns() - candidate_started_ns
            return repeater, False, 0, 0, 0, (
                f"Zone {zone_name}: {repeater.callsign} skipped; no terrain height "
                "available at the repeater site.",
            ), candidate_timings
        try:
            # _plan_candidate_cells() is the single source of truth for the gate 1/gate 2
            # decisions and the cell list - also called by _prewarm_via_rust() above, so the two
            # can never silently disagree about what a candidate needs (see that
            # function's own docstring). Vectorized internally (see
            # radiohorizon.distance_m_batch()'s own docstring): sorting every candidate's
            # own full support-cell set (can be well over a thousand cells) by a per-cell
            # Python-level haversine call was, with several hundred candidates, the
            # dominant GIL-bound cost of this whole function - confirmed live, several
            # worker threads all "active" but barely faster in aggregate than one, since
            # they were really just taking turns for the GIL rather than running
            # concurrently.
            frequency_mhz = repeaters_module.propagation_frequency_mhz(float(repeater.rx_frequency))
            cached_plan = plan_cache.get(repeater)
            if cached_plan is not None:
                plan = cached_plan[4]
            else:
                plan = _plan_candidate_cells(
                    evaluator.repeater_lat, evaluator.repeater_lon, evaluator.repeater_ground_elevation_m,
                    repeater_height_mm, radio_height_mm,
                    support_cells, support_lats, support_lons, support_elevation_array,
                    lowest_support_elevation_m, highest_support_elevation_m,
                    frequency_mhz, maximum_path_loss_db,
                )
                plan_cache.put(
                    repeater, evaluator.repeater_cell_id, evaluator.repeater_lat,
                    evaluator.repeater_lon, evaluator.repeater_ground_elevation_m, plan,
                )
            if plan.kind == "nearest":
                # Persist the nearest pair's 200 dB result through the normal path cache.
                # Every other support point is farther away and therefore necessarily
                # beyond the same height-only horizon; no DEM lookup or per-point cache
                # file is useful for them.
                assert plan.nearest_cell is not None  # guaranteed by kind == "nearest"
                _path_loss, cache_hit = evaluator.path_loss_db(plan.nearest_cell)
                evaluator.flush()
                candidate_timings.candidate_ns = time.perf_counter_ns() - candidate_started_ns
                return (
                    repeater, False, int(cache_hit), int(not cache_hit), len(support_cells) - 1,
                    (), candidate_timings,
                )
            if plan.kind == "none":
                evaluator.flush()
                candidate_timings.candidate_ns = time.perf_counter_ns() - candidate_started_ns
                return (
                    repeater, False, 0, 0, len(support_cells),
                    (), candidate_timings,
                )
            plan_cells = list(plan.fine_cells)
            messages = [
                f"Zone {zone_name}: candidate {candidate_index}/{len(unknown_outside)} "
                f"{repeater.callsign} {float(repeater.rx_frequency):.5f} MHz "
                f"({boundary_distance / 1000.0:.1f} km to the border), needs at least "
                f"one H3 cell with {minimum_quality_percent:.0f} % quality in both "
                "directions."
            ]
            local_cached = 0
            local_calculated = 0
            progress_due = _time_gated()

            def evaluate_cells(cells: list[_SupportCell], phase_name: str) -> tuple[int, bool]:
                """Evaluates `cells` batch by batch, stopping the moment any batch contains a
                cell already reaching minimum_quality_percent - one reachable cell is enough
                (see this function's own caller), so nothing after it needs computing at all.
                Returns (how many cells were actually evaluated - a PREFIX of `cells`, not
                necessarily all of them, whenever the second element is True, is reachable)."""
                nonlocal local_cached, local_calculated
                evaluated = 0
                for chunk_start in range(0, len(cells), _CANDIDATE_CELL_BATCH_SIZE):
                    chunk = cells[chunk_start:chunk_start + _CANDIDATE_CELL_BATCH_SIZE]
                    chunk_path_loss = evaluator.path_losses_db(chunk)
                    missing = np.flatnonzero(np.isnan(chunk_path_loss))
                    if len(missing):
                        evaluator.path_loss_db(chunk[int(missing[0])])  # raises, naming the cell
                    local_cached += len(chunk)
                    quality_ab = _direction_quality_percent_batch(
                        chunk_path_loss, repeater_tx_eirp_dbm, radio_rx_gain_db,
                        radio_rx_sensitivity_dbm,
                    )
                    quality_ba = _direction_quality_percent_batch(
                        chunk_path_loss, radio_tx_eirp_dbm, repeater_rx_gain_db,
                        repeater_rx_sensitivity_dbm,
                    )
                    chunk_quality = np.minimum(quality_ab, quality_ba)
                    evaluated += len(chunk)
                    if progress_due():
                        report(
                            f"Zone {zone_name}: {repeater.callsign} "
                            f"{float(repeater.rx_frequency):.5f} MHz, adaptive {phase_name} "
                            f"{min(chunk_start + len(chunk), len(cells))}/{len(cells)}; local "
                            "path loss cache hit rate "
                            f"{cache_hit_summary(local_cached, local_calculated)}."
                        )
                    if bool(np.any(chunk_quality >= minimum_quality_percent)):
                        return evaluated, True
                return evaluated, False

            # One reachable H3 cell suffices - no minimum-area/-percentage threshold (see
            # this module's own docstring); nearest cells first, stop at the first hit.
            evaluated, reachable = evaluate_cells(plan_cells, f"H3-{H3_RESOLUTION}")
            messages.append(
                f"Zone {zone_name}: {repeater.callsign} checked: "
                f"{evaluated}/{len(plan_cells)} H3-{H3_RESOLUTION} cells."
            )
            if reachable:
                messages.append(
                    f"Zone {zone_name}: {repeater.callsign} "
                    f"{float(repeater.rx_frequency):.5f} MHz accepted (at least one "
                    f"H3 cell reaches {minimum_quality_percent:.0f} % quality)."
                )
            else:
                messages.append(
                    f"Zone {zone_name}: {repeater.callsign} "
                    f"{float(repeater.rx_frequency):.5f} MHz rejected; no H3 cell "
                    f"reaches {minimum_quality_percent:.0f} % quality."
                )
        except MissingPathLossCacheError as exc:
            # Python never computes a link itself (see that exception's own docstring) -
            # a candidate reaching this point is skipped outright, not partially scored,
            # since an incomplete cell set can't honestly answer "is this repeater
            # reachable enough". record_cache_miss() itself may raise (past
            # MAX_UNEXPECTED_CACHE_MISSES), which is meant to propagate past this except.
            record_cache_miss(str(exc))
            evaluator.flush()
            candidate_timings.candidate_ns = time.perf_counter_ns() - candidate_started_ns
            return repeater, False, 0, 0, 0, (
                f"Zone {zone_name}: {repeater.callsign} skipped ({exc})",
            ), candidate_timings
        evaluator.flush()
        candidate_timings.candidate_ns = time.perf_counter_ns() - candidate_started_ns
        return (
            repeater, reachable,
            local_cached, local_calculated, 0, tuple(messages), candidate_timings,
        )

    # 64 MiB/worker, not the 768 MiB default - see _coverage_worker_count()'s own
    # docstring: these workers share one CopernicusDem instance instead of each holding
    # their own separate decoded-tile cache, so a worker only really needs a small
    # 2001-sample numpy profile buffer's worth of headroom.
    worker_count = _coverage_worker_count(len(outside), bytes_per_worker=64 * 1024**2) if outside else 0
    if worker_count:
        report(
            f"Zone {zone_name}: repeater reachability is checked in parallel with {worker_count} "
            f"worker{'s' if worker_count != 1 else ''} on "
            f"{os.cpu_count() or 1} logical CPU cores."
        )
    horizon_rejected: list[str] = []
    horizon_assumed_points = 0

    def flush_horizon_rejections() -> None:
        nonlocal horizon_assumed_points
        if not horizon_rejected:
            return
        report(
            f"Zone {zone_name}: rejected right away by the radio horizon prefilter: "
            f"{', '.join(horizon_rejected)}; 0 %/200 dB assumed for {horizon_assumed_points} more "
            "H3 support cells without terrain computation; path loss "
            f"cache hit rate so far {cache_hit_summary(cached_link_count, calculated_link_count)}."
        )
        horizon_rejected.clear()
        horizon_assumed_points = 0

    candidates = [
        (candidate_index, boundary_distance, repeater)
        for candidate_index, (boundary_distance, repeater) in enumerate(unknown_candidates, start=1)
    ]
    # Only real verdicts are stored for reuse - a skipped candidate (no terrain at the
    # site, a path-loss cache miss) counts as rejected in THIS result but is checked again.
    new_verdicts: dict[str, bool] = {}
    if phase_progress is not None:
        phase_progress(ZoneProgress("reachability", total=len(candidates)))
    candidate_phase_started = time.monotonic()
    performance_timings = _ZonePerformanceTimings()
    if candidates:
        # The parallel Rust run decides (nearly) every candidate at once; the pool below then
        # only replays those verdicts and evaluates any leftover candidate in Python.
        def evaluate_in_rust(subset: list[tuple[int, float, Any]]) -> None:
            rust_evaluations.update(_evaluate_candidates_in_rust(
                subset, plan_cache, support_cells, repeater_height_mm, radio_height_mm,
                minimum_quality_percent, repeater_tx_eirp_dbm, radio_rx_gain_db,
                radio_rx_sensitivity_dbm, radio_tx_eirp_dbm, repeater_rx_gain_db,
                repeater_rx_sensitivity_dbm, cache_dir, worker_count, phase_progress, cancel_event,
                lambda message: report(message, level="WARNING"), zone_name,
            ))
            _check_cancelled()

        evaluate_in_rust(candidates)
        # Self-heal before giving up (owner: "Können wir eleganter mit dieser Situation
        # umgehen?" - a first codeplug in a new config aborted with "more than 20 unexpected
        # cache misses"): links the prewarm left out (a failed or interrupted Rust job, a
        # cache file another process was writing) are prewarmed once more for exactly the
        # affected candidates and evaluated again. Only what is still missing after that
        # counts toward MAX_UNEXPECTED_CACHE_MISSES - then it really is a desync.
        missing = [
            candidate for candidate in candidates
            if rust_evaluations.get(candidate[0], ("", {}))[1].get("status") == "missing"
        ]
        if missing:
            report(
                f"Zone {zone_name}: {len(missing)} candidate(s) not fully in the path loss "
                "cache after the prewarm - computing the missing links once more.",
                level="WARNING",
            )
            prewarm([repeater for _index, _distance, repeater in missing])
            evaluate_in_rust(missing)
        executor = ThreadPoolExecutor(
            max_workers=worker_count, thread_name_prefix="radiohorizon-zone"
        )
        # as_completed(), not executor.map(): map() yields in SUBMISSION order, so one slow
        # straggler blocks every already-finished result behind it from being processed/
        # reported at all - misleading for diagnosing a concurrency problem (a burst of
        # fast candidates completing behind one slow one would look like nothing is
        # happening). Every candidate is still submitted eagerly regardless of which
        # function is used - this only changes the order results are consumed in, not how
        # many run concurrently.
        futures = [executor.submit(evaluate_candidate, candidate) for candidate in candidates]
        results = (future.result() for future in as_completed(futures))
    else:
        executor = None
        results = ()
    # Shorter than PROGRESS_REPORT_INTERVAL_S's own default 7s - this line is the one
    # concrete signal of whether workers are actually making progress, and with
    # per-candidate time in the tens of seconds on a slow run, a 7s gate could go a long
    # while between updates. 2s is still cheap: this report() call is far rarer than the
    # per-support-point one inside _evaluate_candidate_inner, which keeps its own 7s gate.
    candidate_progress_due = _time_gated(interval_s=1.0)
    completed_candidate_count = 0
    try:
        for repeater, is_accepted, cache_hits, calculations, assumed, messages, timings in results:
            _check_cancelled()
            performance_timings.add(timings)
            cached_link_count += cache_hits
            calculated_link_count += calculations
            assumed_unreachable_link_count += assumed
            if assumed:
                horizon_rejected.append(
                    f"{repeater.callsign} {float(repeater.rx_frequency):.5f} MHz"
                )
                horizon_assumed_points += assumed
            else:
                flush_horizon_rejections()
                for message in messages:
                    report(message)
            if is_accepted:
                accepted.append(repeater)
            if not any(message.startswith(f"Zone {zone_name}: {repeater.callsign} skipped")
                       for message in messages):
                new_verdicts[_repeater_key(repeater)] = bool(is_accepted)
            completed_candidate_count += 1
            remaining_candidate_count = len(candidates) - completed_candidate_count
            # Combines what used to be two separately-timed messages (an unconditional
            # per-candidate cache-hit-rate line, and this progress/worker-count summary on
            # its own 2s gate) into one, on this gate - explicitly requested after the
            # separate cache-hit-rate line's own unconditional-per-candidate frequency
            # became the dominant, noisiest line in the log once many candidates started
            # completing quickly.
            if candidate_progress_due() or remaining_candidate_count == 0:
                if phase_progress is not None:
                    phase_progress(ZoneProgress(
                        "reachability", completed_candidate_count, len(candidates),
                        cached_link_count=cached_link_count,
                        calculated_link_count=calculated_link_count,
                    ))
                with active_worker_lock:
                    currently_active = active_worker_count
                elapsed_s = max(0.001, time.monotonic() - candidate_phase_started)
                report(
                    f"Zone {zone_name}: {completed_candidate_count}/{len(candidates)} repeaters "
                    f"checked ({remaining_candidate_count} remaining, "
                    f"{100.0 * completed_candidate_count / len(candidates):.0f} %); "
                    f"{currently_active}/{worker_count} workers currently active; "
                    f"{completed_candidate_count / elapsed_s:.2f} repeaters/s; "
                    f"path loss cache hit rate so far "
                    f"{cache_hit_summary(cached_link_count, calculated_link_count)}; profile: "
                    f"{_performance_summary(performance_timings, int(elapsed_s * 1e9), worker_count)}."
                )
    finally:
        if executor is not None:
            # A cancelled run must not block here on whatever candidate(s) are still
            # in-flight - their own inner per-support-cell loop (_evaluate_candidate_inner())
            # never checks cancel_event itself, so wait=True would make this function (and
            # therefore the QThread wrapping it, and therefore the "Abbrechen" button) sit
            # for however much longer the slowest in-flight candidate still takes - confirmed
            # live: the busy popup's own "Abgebrochen" message showed immediately, but the
            # dialog then stayed genuinely busy for much longer while shutdown(wait=True)
            # blocked right here, reading as "cancel doesn't actually do anything". Never
            # hard-kills anything either way (DECISIONS.md #1) - an in-flight candidate still
            # runs to its own natural completion regardless of `wait`, just not blocking this
            # caller from returning once cancelled.
            was_cancelled = cancel_event is not None and cancel_event.is_set()
            executor.shutdown(wait=not was_cancelled, cancel_futures=True)
        flush_shared_repeater_caches()
    flush_horizon_rejections()

    if phase_progress is not None:
        phase_progress(ZoneProgress(
            "reachability", len(candidates), len(candidates), "done",
            cached_link_count=cached_link_count,
            calculated_link_count=calculated_link_count,
        ))
    inside_repeaters = candidate_set.pick(inside)
    accepted = [*candidate_set.pick(known_accepted), *accepted]
    accepted_ids = {id(repeater) for repeater in accepted}
    rejected_outside = [
        repeater for repeater in candidate_set.pick(outside) if id(repeater) not in accepted_ids
    ]
    selected = sorted(
        [*inside_repeaters, *accepted],
        key=lambda repeater: (str(repeater.callsign).casefold(), float(repeater.rx_frequency)),
    )
    result = ZoneRepeaterResult(
        repeaters=tuple(selected),
        inside_count=len(inside),
        outside_candidate_count=len(outside),
        accepted_outside_count=len(accepted),
        support_point_count=len(support_cells),
        # This flag is exclusively the whole-zone reachability-result cache. Path-loss
        # cache hits have their own counters below and must not masquerade as a result hit.
        cache_hit=False,
        cached_link_count=cached_link_count,
        calculated_link_count=calculated_link_count,
        assumed_unreachable_link_count=assumed_unreachable_link_count,
        inside_repeaters=inside_repeaters,
        accepted_outside_repeaters=tuple(accepted),
        rejected_outside_repeaters=tuple(rejected_outside),
        shipped_verdict_count=shipped_count,
        shipped_as_of=shipped_as_of,
        unshipped_repeaters=unshipped,
        computed_count=len(unknown_outside),
    )
    plan_cache.flush()  # also covers runs without the Rust prewarm (which flushes earlier)
    if not shipped_count:
        _save_zone_result(zone_result_cache_path, {
            "cache_version": ZONE_RESULT_CACHE_VERSION,
            "inside_keys": [_repeater_key(repeater) for repeater in inside_repeaters],
            "accepted_outside_keys": [_repeater_key(repeater) for repeater in accepted],
            "rejected_outside_keys": [_repeater_key(repeater) for repeater in rejected_outside],
            "support_point_count": len(support_cells),
            "cached_link_count": cached_link_count,
            "calculated_link_count": calculated_link_count,
            "assumed_unreachable_link_count": assumed_unreachable_link_count,
        })
    _save_zone_limits(limits_path, new_verdicts, maximum_loss_db, len(support_cells))
    report(
        f"Zone {zone_name}: done, {len(selected)} repeaters ({len(inside)} inside, "
        f"{len(accepted)} added by radio coverage); {cached_link_count} path losses "
        f"from cache, {calculated_link_count} newly computed "
        f"({_cache_hit_percent(cached_link_count, calculated_link_count)} cache hit rate), "
        f"{assumed_unreachable_link_count} assumed as 0 %/200 dB; overall profile: "
        f"{_performance_summary(performance_timings, max(1, int((time.monotonic() - candidate_phase_started) * 1e9)), worker_count)}."
    )
    uncached_ns = time.perf_counter_ns() - uncached_started_ns
    report(
        f"Zone {zone_name}: preparation profile: H3 grid {h3_ns / 1e9:.2f}s, "
        f"zone heights {support_dem_ns / 1e9:.2f}s, candidate search "
        f"{candidate_catalog_ns / 1e9:.2f}s; total uncached zone computation "
        f"{uncached_ns / 1e9:.1f}s for {len(support_cells)} H3 cells (resolution "
        f"{H3_RESOLUTION})."
    )
    return result


def select_repeaters_for_zone_parts(
    zone_name: str,
    parts: Sequence[Sequence[Sequence[tuple[float, float]]]],
    repeaters: Iterable[Any],
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
    elevations: radiohorizon.ElevationSource,
    cache_dir: Path,
    *,
    minimum_quality_percent: float = DEFAULT_MIN_DIRECTION_QUALITY_PERCENT,
    progress: ProgressCallback | None = None,
    phase_progress: ProgressSink | None = None,
    cancel_event: threading.Event | None = None,
    use_shipped: bool = True,
    contained_parts: Sequence[Sequence[Sequence[tuple[float, float]]]] = (),
    radio_powers_w: RadioPowers = (None, None),
) -> ZoneRepeaterResult:
    """A zone made of several parts (an OV with its neighbours, a Distrikt: OV cells), each
    computed - and cached - on its own, the result their union (DECISIONS #560).

    Exact, not an approximation: a repeater is accepted when AT LEAST ONE support cell of
    the zone reaches the quality (select_repeaters_for_zone()), the support cells of a union
    are the cells of its parts, and a repeater inside any part is inside the union. Owner:
    OV cells are quasi-static, a zone growing by its neighbours must reuse their known
    repeaters instead of computing the larger area again. Keyed by the merged outline, every
    neighbour degree and every Distrikt was a separate cache entry for the same cells.

    `radio_powers_w`: the radio's own watts per band (ZoneCoverageAssumptions). Bands with
    different power are computed separately and united, exact for the same reason."""
    parts = [part for part in parts if part]
    repeaters = list(repeaters)
    groups = [
        (station, _CandidateSet(members))
        for station, members in _by_radio_station(repeaters, radio_station, radio_powers_w).items()
    ] or [(radio_station, _CandidateSet([]))]

    def one(name: str, polygons: Sequence[Sequence[tuple[float, float]]], station: radiohorizon.RadioStation,
            candidates: _CandidateSet) -> ZoneRepeaterResult:
        return select_repeaters_for_zone(
            name, polygons, candidates.repeaters, repeater_station, station, repeater_height_m,
            radio_height_m, elevations, cache_dir, minimum_quality_percent=minimum_quality_percent,
            progress=progress, phase_progress=phase_progress, cancel_event=cancel_event,
            use_shipped=use_shipped, contained_parts=contained_parts, prepared=candidates,
        )

    if len(parts) <= 1 and len(groups) == 1:
        return one(zone_name, parts[0] if parts else [], *groups[0])
    results = [
        one(f"{zone_name} [{index}/{len(parts)}]" if len(parts) > 1 else zone_name, part, station, candidates)
        for index, part in enumerate(parts or [[]], start=1)
        for station, candidates in groups
    ]
    key_of = {key: value for _station, candidates in groups for key, value in candidates.key_of_id.items()}
    inside = {key_of[id(r)]: r for result in results for r in result.inside_repeaters}
    accepted = {
        key: r for result in results for r in result.accepted_outside_repeaters
        if (key := key_of[id(r)]) not in inside
    }
    rejected = {
        key: r for result in results for r in result.rejected_outside_repeaters
        if (key := key_of[id(r)]) not in inside and key not in accepted
    }
    selected = sorted(
        [*inside.values(), *accepted.values()],
        key=lambda repeater: (str(repeater.callsign).casefold(), float(repeater.rx_frequency)),
    )
    return ZoneRepeaterResult(
        repeaters=tuple(selected),
        inside_count=len(inside),
        outside_candidate_count=len(accepted) + len(rejected),
        accepted_outside_count=len(accepted),
        support_point_count=sum(result.support_point_count for result in results) // len(groups),
        cache_hit=all(result.cache_hit for result in results),
        cached_link_count=sum(result.cached_link_count for result in results),
        calculated_link_count=sum(result.calculated_link_count for result in results),
        assumed_unreachable_link_count=sum(result.assumed_unreachable_link_count for result in results),
        inside_repeaters=tuple(inside.values()),
        accepted_outside_repeaters=tuple(accepted.values()),
        rejected_outside_repeaters=tuple(rejected.values()),
        shipped_verdict_count=sum(result.shipped_verdict_count for result in results),
        shipped_as_of=max((result.shipped_as_of for result in results), default=""),
        unshipped_repeaters=tuple({
            key_of[id(r)]: r for result in results for r in result.unshipped_repeaters
        }.values()),
        computed_count=sum(result.computed_count for result in results),
    )
