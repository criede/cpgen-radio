#!/usr/bin/env python3
"""Precompute cpgen's terrain path-loss cache for a DOK, repeater, or country."""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np

import codeplug
import config
import copernicus_dem
import ov_frequenzen
import radiohorizon
import radiohorizon_zones
import repeaters


@dataclass(frozen=True)
class _Job:
    repeater: Any
    cells: tuple[Any, ...] | None
    cell_count: int
    horizon_radius_m: float | None
    radio_height_m: float
    preset_names: tuple[str, ...]

    @property
    def units(self) -> int:
        return self.cell_count


class _Progress:
    def __init__(self, total: int):
        self.total = total
        self.done = self.hits = self.calculations = self.failed = 0
        self.started = self.last_report = time.monotonic()
        self.last_report_done = 0
        self.lock = threading.Lock()

    def link(self, cache_hit: bool) -> None:
        with self.lock:
            self.done += 1
            self.hits += int(cache_hit)
            self.calculations += int(not cache_hit)
            now = time.monotonic()
            if now - self.last_report >= 1.0:
                self._print(now, final=False)
                self.last_report = now

    def finish(self) -> None:
        with self.lock:
            self._print(time.monotonic(), final=True)

    def skip_failed(self, count: int) -> None:
        with self.lock:
            self.done += count
            self.failed += count

    def _print(self, now: float, final: bool) -> None:
        elapsed = max(0.001, now - self.started)
        if final:
            rate = self.done / elapsed
        else:
            rate = (self.done - self.last_report_done) / max(0.001, now - self.last_report)
            self.last_report_done = self.done
        percent = 100.0 if final else (100.0 * self.done / self.total if self.total else 100.0)
        remaining = max(0, self.total - self.done)
        eta = remaining / rate if rate else math.inf
        eta_text = _duration(eta) if math.isfinite(eta) else "unknown"
        ending = "\n" if final else "\r"
        attempted = self.hits + self.calculations
        print(
            f"{percent:6.2f}%  {self.done}/{self.total} links  {rate:,.1f} links/s  "
            f"ETA {eta_text}  cache hits {self.hits}/{attempted}  failed {self.failed}",
            end=ending, flush=True,
        )


def _duration(seconds: float) -> str:
    seconds = max(0, round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours:d}:{minutes:02d}:{seconds:02d}"


def _worker_count(job_count: int) -> tuple[int, int | None]:
    # radiohorizon_zones._coverage_worker_count()/available_memory_bytes() - shared with
    # select_repeaters_for_zone()'s own interactive per-zone check, one implementation
    # instead of two copies that could drift apart (they did: this one used to additionally
    # cap at a flat 16 regardless of real CPU/memory headroom).
    return (
        radiohorizon_zones._coverage_worker_count(job_count),
        radiohorizon_zones.available_memory_bytes(),
    )


def _height_groups(
    cpgen_config: config.CpgenConfig | None = None,
) -> list[tuple[float, tuple[str, ...]]]:
    grouped: dict[float, list[str]] = {}
    settings = cpgen_config.radiohorizon_settings if cpgen_config is not None else None
    for name, height in radiohorizon.radio_antenna_height_presets(settings).items():
        grouped.setdefault(float(height), []).append(name)
    return [(height, tuple(names)) for height, names in sorted(grouped.items())]


def _configured_countries(cpgen_config: config.CpgenConfig) -> list[str]:
    countries: set[str] = set(cpgen_config.zone_settings.get("countries") or ())
    for definition in cpgen_config.codeplug_definitions:
        countries.update((definition.get("zones") or {}).get("countries") or ())
    countries.update(repeaters.cached_countries(
        cpgen_config.brandmeister_config(), cpgen_config.repeaterbook_config()
    ))
    return sorted(countries)


def _load_country(cpgen_config: config.CpgenConfig, country: str) -> list[Any]:
    country = repeaters.normalize_country(country)
    print(f"Loading repeater data for {country} ...")
    return repeaters.build_country_repeaters(
        country,
        brandmeister_config=cpgen_config.brandmeister_config(),
        repeaterbook_config=cpgen_config.repeaterbook_config(),
        repeatermap_config=cpgen_config.repeatermap_config(),
        manual_channels_config=cpgen_config.manual_channels_config(),
    )


def _usable_repeaters(items: Iterable[Any]) -> list[Any]:
    by_key: dict[str, Any] = {}
    for repeater in items:
        if (
            getattr(repeater, "latitude", None) is not None
            and getattr(repeater, "longitude", None) is not None
            and float(getattr(repeater, "rx_frequency", 0.0)) > 0
        ):
            by_key[radiohorizon_zones._repeater_key(repeater)] = repeater
    return sorted(by_key.values(), key=lambda item: (
        str(item.callsign).casefold(), float(item.rx_frequency)
    ))


def _horizon_cells(repeater: Any, radio_height_m: float, repeater_height_m: float) -> list[Any]:
    radius_m = radiohorizon.geometric_radio_horizon_distance_m(
        repeater_height_m, radio_height_m
    )
    return radiohorizon_zones.h3_cells_within_radius(
        float(repeater.latitude), float(repeater.longitude), radius_m
    )


def _horizon_job(
    repeater: Any, radio_height_m: float, preset_names: tuple[str, ...],
    repeater_height_m: float,
) -> _Job:
    radius_m = radiohorizon.geometric_radio_horizon_distance_m(
        repeater_height_m, radio_height_m
    )
    # Count once while planning so percentage and ETA have an exact denominator, then
    # discard the cells. Country runs can cover thousands of repeaters; retaining every
    # Python cell object until execution would defeat the memory-aware worker limit.
    cell_count = len(_horizon_cells(repeater, radio_height_m, repeater_height_m))
    return _Job(repeater, None, cell_count, radius_m, radio_height_m, preset_names)


def _dok_jobs(cpgen_config: config.CpgenConfig, dok: str) -> list[_Job]:
    sites, _channels = ov_frequenzen.load()
    _groups, cells, names, _districts, _site_locations = codeplug._dok_group_data([], sites, [])
    normalized = dok.strip().upper()
    polygon = cells.get(normalized)
    if not polygon:
        raise ValueError(f"Unknown DOK or DOK without a Voronoi zone: {dok}")
    zone_cells = tuple(radiohorizon_zones.support_cells_for_polygons([polygon]))
    germany = _usable_repeaters(_load_country(cpgen_config, "Germany"))
    _boundary, _search, candidates = radiohorizon_zones.zone_map_data([polygon], germany)
    candidates = _usable_repeaters(candidates)
    maximum_horizon_m = radiohorizon.geometric_radio_horizon_distance_m(
        float(cpgen_config.radiohorizon_settings.get("repeater_antenna_height_m", 20.0)),
        max(radiohorizon.radio_antenna_height_presets(cpgen_config.radiohorizon_settings).values()),
    )
    candidates = [
        repeater for repeater in candidates
        if any(
            radiohorizon.distance_m(
                radiohorizon.GeoPoint(float(repeater.latitude), float(repeater.longitude)),
                radiohorizon.GeoPoint(cell.lat, cell.lon),
            ) <= maximum_horizon_m
            for cell in zone_cells
        )
    ]
    print(
        f"DOK {normalized} {names.get(normalized, '')}: {len(zone_cells)} H3 cells, "
        f"{len(candidates)} repeaters whose maximum preset horizon intersects the zone."
    )
    return [
        _Job(repeater, zone_cells, len(zone_cells), None, height, names_for_height)
        for repeater in candidates for height, names_for_height in _height_groups(cpgen_config)
    ]


def _repeater_jobs(
    cpgen_config: config.CpgenConfig, callsign: str, country: str | None,
    repeater_height_m: float,
) -> list[_Job]:
    countries = [country] if country else _configured_countries(cpgen_config)
    if not countries:
        raise ValueError("No configured or cached countries are available for repeater lookup")
    wanted = callsign.strip().casefold()
    matches = _usable_repeaters(
        repeater for current_country in countries
        for repeater in _load_country(cpgen_config, current_country)
        if str(repeater.callsign).strip().casefold() == wanted
    )
    if not matches:
        raise ValueError(f"Repeater not found: {callsign}")
    jobs = []
    for repeater in matches:
        for height, preset_names in _height_groups(cpgen_config):
            jobs.append(_horizon_job(repeater, height, preset_names, repeater_height_m))
    return jobs


def _country_jobs(
    cpgen_config: config.CpgenConfig, country: str, repeater_height_m: float,
) -> list[_Job]:
    country_repeaters = _usable_repeaters(_load_country(cpgen_config, country))
    print(f"Preparing H3 horizons for {len(country_repeaters)} repeaters ...")
    jobs = []
    for index, repeater in enumerate(country_repeaters, start=1):
        for height, preset_names in _height_groups(cpgen_config):
            jobs.append(_horizon_job(repeater, height, preset_names, repeater_height_m))
        if index % 100 == 0 or index == len(country_repeaters):
            print(f"Prepared {index}/{len(country_repeaters)} repeaters.", end="\r", flush=True)
    print()
    return jobs


def _run_jobs(
    jobs: Sequence[_Job], cpgen_config: config.CpgenConfig,
    repeater_height_m: float, path_loss_cache_dir: Path | None = None,
) -> None:
    if not jobs:
        raise ValueError("Nothing to precompute")
    total = sum(job.units for job in jobs)
    worker_count, memory = _worker_count(len(jobs))
    memory_text = f"{memory / 1024**3:.1f} GiB available" if memory else "memory unknown"
    print(
        f"Precomputing {total:,} links in {len(jobs):,} repeater/height jobs with "
        f"{worker_count} workers ({os.cpu_count() or 1} logical CPUs, {memory_text})."
    )
    print(
        f"Antenna presets: {sum(len(names) for _height, names in _height_groups(cpgen_config))}; "
        f"cache-distinct heights: {len(_height_groups(cpgen_config))}."
    )
    progress = _Progress(total)
    worker_local = threading.local()
    # Deliberately separate from cpgen_config.cache_dir (still used above/below for
    # repeater/DEM caching): scripts/precompute_preload_cache.py needs terrain profiles
    # computed against the user's own already-warm repeater/DEM caches, but the resulting
    # path-loss values written to radiohorizon_preload/, not the user's own cache_dir - see
    # that script's own docstring.
    cache_dir = path_loss_cache_dir if path_loss_cache_dir is not None else cpgen_config.cache_dir

    def run(job: _Job) -> tuple[int, int]:
        elevations = getattr(worker_local, "elevations", None)
        if elevations is None:
            # One mutable decoded-tile LRU per worker permits real parallel DEM/profile
            # work without races; all instances still share the same persistent tile cache.
            elevations = copernicus_dem.CopernicusDem(cpgen_config.copernicus_dem_config())
            worker_local.elevations = elevations
        cells = job.cells
        if cells is None:
            # _Job's own invariant (see _horizon_job()/_dok_jobs()): cells and
            # horizon_radius_m are mutually exclusive - a repeater/country job always sets
            # horizon_radius_m instead of precomputed cells, never neither.
            assert job.horizon_radius_m is not None
            cells = tuple(radiohorizon_zones.h3_cells_within_radius(
                float(job.repeater.latitude), float(job.repeater.longitude),
                job.horizon_radius_m,
            ))
        local_done = 0

        def link_progress(cache_hit: bool) -> None:
            nonlocal local_done
            local_done += 1
            progress.link(cache_hit)

        try:
            return radiohorizon_zones.precompute_repeater_path_losses(
                job.repeater, cells, repeater_height_m, job.radio_height_m,
                elevations, cache_dir, link_progress=link_progress,
            )
        except Exception:
            progress.skip_failed(job.units - local_done)
            raise

    errors = []
    with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="radiohorizon-precompute") as pool:
        future_jobs = {pool.submit(run, job): job for job in jobs}
        for future in as_completed(future_jobs):
            job = future_jobs[future]
            try:
                future.result()
            except Exception as exc:  # continue other independent repeaters after one bad DEM path
                errors.append(
                    f"{job.repeater.callsign} {float(job.repeater.rx_frequency):.5f} MHz "
                    f"at {job.radio_height_m:g} m: {exc}"
                )
    progress.finish()
    if errors:
        print(f"{len(errors)} job(s) failed:", file=sys.stderr)
        for message in errors:
            print(f"  {message}", file=sys.stderr)
        raise RuntimeError("Precomputation completed with errors")


RUST_BINARY_ENV = "CPGEN_RUST_PRECOMPUTE_BIN"


def _default_rust_binary() -> Path:
    root = Path(__file__).resolve().parent.parent
    name = "radiohorizon_precompute.exe" if sys.platform == "win32" else "radiohorizon_precompute"
    # Release build preferred (no debug assertions/overflow checks, real optimizations -
    # meaningfully faster for a large precompute run) when present; falls back to whatever
    # a plain `cargo build` (no --release) produced, e.g. right after cloning/testing.
    release = root / "rust" / "target" / "release" / name
    debug = root / "rust" / "target" / "debug" / name
    return release if release.is_file() else debug


def prewarm_zone_path_loss_cache(
    support_cells: Sequence[Any],
    support_elevation_array: np.ndarray,
    support_areas_m2: np.ndarray,
    candidates: Sequence[Any],
    repeater_height_m: float,
    radio_height_m: float,
    maximum_path_loss_db: float,
    required_area_m2: float,
    elevations: Any,
    cache_dir: Path,
    *,
    progress: Any = None,
) -> bool:
    """Best-effort speed optimization for `radiohorizon_zones.select_repeaters_for_zone()`:
    fills the exact same on-disk radiohorizon-path-loss cache it is about to read from, via
    the Rust `radiohorizon_precompute` binary, for the (support_cells x candidates x this
    one radio_height_m/repeater_height_m) combination it is about to need - one specific
    height, not every configured preset (unlike `_run_jobs`/`_run_jobs_rust`, which precompute
    every preset for a maintainer's bundled radiohorizon_preload/ build).

    `maximum_path_loss_db`/`required_area_m2` must be exactly what the caller itself just
    computed (see select_repeaters_for_zone()'s own call site) - the candidate pre-filter
    below reproduces _evaluate_candidate_inner()'s "possible_area_m2 >= required_area_m2"
    cheap rejection formula verbatim, so this prewarms exactly the candidates that check
    would let through to a real per-cell evaluation, not a looser or tighter set. An
    earlier version used a flat antenna-height-only horizon distance instead - confirmed
    live to both waste time prewarming candidates Python's own cheap filter rejects, AND
    miss candidates that filter (link-budget-based, not just geometric) still accepts.

    Deliberately uses every fine H3 support cell, even ones select_repeaters_for_zone()'s
    own adaptive coarse-to-fine refinement would ultimately skip (see that function's own
    coarse_cells/refine_cells split - which cells actually get queried depends on the
    coarse pass's own result, so it cannot be known ahead of time without replicating that
    decision tree here too). Rust computes an individual link fast enough that some surplus
    cells are cheaper than matching the adaptive subset exactly.

    `progress`, if given, is called with each line the Rust binary itself prints (its own
    throttled link-count/rate/ETA progress, split on both "\\r" and "\\n" the way a
    terminal would render it) - purely for visibility (e.g. forwarding into the same GUI
    log select_repeaters_for_zone()'s own `report()` writes to); the prewarm itself does
    not depend on anything being done with these lines.

    Never required for correctness, or even for select_repeaters_for_zone() to run at all:
    if the Rust binary is missing, `elevations` isn't a real CopernicusDem (no `.config`),
    or anything about the handoff fails, this quietly returns False and the caller proceeds
    exactly as before - a cache miss there just means Python computes it itself, same as
    always. Returns True only if the Rust binary actually ran (regardless of whether it
    found anything new to compute)."""
    if not support_cells or not candidates:
        return False
    dem_config = getattr(elevations, "config", None)
    if dem_config is None:
        return False  # only copernicus_dem.CopernicusDem exposes this
    binary = _default_rust_binary()
    if not binary.is_file():
        return False

    # Reproduces _evaluate_candidate_inner()'s own cheap "conservative upper bound before
    # any terrain profiles" filter verbatim (radiohorizon_zones.py): a cell cannot meet the
    # required quality once its own antenna-height-only horizon is exceeded or once
    # free-space loss alone already exceeds the link budget - diffraction only adds loss,
    # so excluding cells/candidates that already fail this can never change Python's own
    # acceptance decision. Needs one real elevation() lookup per candidate (its own ground
    # height), same as RepeaterPathLossEvaluator.__init__() already does for the real
    # evaluation - this filter cannot be any cheaper than that without also being wrong.
    effective_radius = radiohorizon.EARTH_RADIUS_M * radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR
    cell_absolute_heights_m = support_elevation_array + radio_height_m
    support_lats = np.array([cell.lat for cell in support_cells])
    support_lons = np.array([cell.lon for cell in support_cells])
    filtered_candidates = []
    for repeater in candidates:
        ground_m = elevations.elevation(float(repeater.latitude), float(repeater.longitude))
        if ground_m is None:
            continue
        repeater_absolute_height_m = ground_m + repeater_height_m
        distances_m = radiohorizon.distance_m_batch(
            float(repeater.latitude), float(repeater.longitude), support_lats, support_lons,
        )
        cell_horizons_m = math.sqrt(
            2.0 * effective_radius * max(0.0, repeater_absolute_height_m)
        ) + np.sqrt(2.0 * effective_radius * np.maximum(0.0, cell_absolute_heights_m))
        frequency_mhz = repeaters.propagation_frequency_mhz(float(repeater.rx_frequency))
        safe_distances_km = np.maximum(distances_m / 1000.0, 0.001)
        free_space_losses_db = (
            32.44 + 20.0 * np.log10(safe_distances_km) + 20.0 * math.log10(frequency_mhz)
        )
        potentially_reachable = (
            np.isfinite(cell_absolute_heights_m)
            & (distances_m <= cell_horizons_m)
            & (free_space_losses_db <= maximum_path_loss_db)
        )
        possible_area_m2 = float(support_areas_m2[potentially_reachable].sum())
        if possible_area_m2 >= required_area_m2:
            filtered_candidates.append(repeater)
    candidates = filtered_candidates
    if not candidates:
        return False

    jobs: list[dict[str, Any]] = []
    for repeater in candidates:
        try:
            cell_id, snapped_lat, snapped_lon = radiohorizon_zones._h3_cell_and_center(
                float(repeater.latitude), float(repeater.longitude)
            )
        except (TypeError, ValueError):
            continue
        jobs.append({
            "label": (
                f"{repeater.callsign} {float(repeater.rx_frequency):.5f} MHz "
                f"at {radio_height_m:g} m (prewarm)"
            ),
            "frequency_mhz": repeaters.propagation_frequency_mhz(float(repeater.rx_frequency)),
            "repeater_h3_cell": cell_id,
            "repeater_snapped_lat": snapped_lat,
            "repeater_snapped_lon": snapped_lon,
            "repeater_raw_lat": float(repeater.latitude),
            "repeater_raw_lon": float(repeater.longitude),
            "repeater_height_m": repeater_height_m,
            "radio_height_m": radio_height_m,
        })
    if not jobs:
        return False

    payload: dict[str, Any] = {
        "algorithm_version": radiohorizon_zones.ALGORITHM_VERSION,
        "sample_spacing_m": 100.0,
        "effective_earth_radius_factor": radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR,
        "shared_cells": [
            {"cell_id": cell.cell_id, "lat": cell.lat, "lon": cell.lon} for cell in support_cells
        ],
        "jobs": jobs,
        "cache_dir": str(cache_dir),
        "dem_cache_dir": str(dem_config.cache_dir),
        "user_agent": dem_config.user_agent(),
    }
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8", prefix="cpgen-rust-prewarm-",
    )
    try:
        json.dump(payload, handle)
        handle.close()
        # Best-effort: a non-zero exit (or the binary being killed/broken) just means some
        # links never got prewarmed - select_repeaters_for_zone() computes those itself
        # exactly as if this had never run, so nothing here needs to raise.
        returncode = _run_rust_binary_streaming([str(binary), handle.name], progress)
        if returncode != 0:
            message = f"Rust cache prewarm exited with status {returncode} - continuing without it."
            (progress or print)(message)
    except OSError as exc:
        message = f"Rust cache prewarm failed to start ({exc}) - continuing without it."
        (progress or print)(message)
    finally:
        Path(handle.name).unlink(missing_ok=True)
    return True


def _run_rust_binary_streaming(args: list[str], progress: Any) -> int:
    """Runs `args`, forwarding its stdout+stderr to `progress` (if given) one line at a
    time - split on both "\\r" and "\\n" like a terminal would, since the Rust binary's own
    `Progress` reports throttled status via "\\r" and only its final line via "\\n" (see
    rust/radiohorizon_precompute/src/progress.rs). Without `progress`, stdout/stderr are
    simply inherited (same as a plain `subprocess.run()`), so a CLI caller (e.g.
    `_run_jobs_rust()` below) still sees them live in its own console."""
    if progress is None:
        return subprocess.run(args).returncode
    process = subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    assert process.stdout is not None
    buffer = ""
    while True:
        char = process.stdout.read(1)
        if not char:
            break
        if char in ("\r", "\n"):
            if buffer.strip():
                progress(buffer)
            buffer = ""
        else:
            buffer += char
    if buffer.strip():
        progress(buffer)
    return process.wait()


def _serialize_jobs_for_rust(
    jobs: Sequence[_Job], repeater_height_m: float,
) -> dict[str, Any]:
    """Resolve every job (H3 cells, repeater H3-snapped position, canonical band-center
    frequency - everything this codebase already has correct, tested Python for) into the
    plain-data JSON shape `rust/radiohorizon_precompute` expects. See that crate's own
    `handoff.rs` module docstring for why it needs nothing more than coordinates, H3 index
    strings, and already-canonicalized numbers - no H3/geometry/band-table logic lives in
    Rust, only the CPU-heavy DEM-sampling/terrain-propagation inner loop does."""
    dok_mode = bool(jobs) and jobs[0].cells is not None
    payload: dict[str, Any] = {
        "algorithm_version": radiohorizon_zones.ALGORITHM_VERSION,
        "sample_spacing_m": 100.0,
        "effective_earth_radius_factor": radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR,
        "jobs": [],
    }
    if dok_mode:
        payload["shared_cells"] = [
            {"cell_id": cell.cell_id, "lat": cell.lat, "lon": cell.lon} for cell in jobs[0].cells
        ]
    for job in jobs:
        repeater = job.repeater
        cell_id, snapped_lat, snapped_lon = radiohorizon_zones._h3_cell_and_center(
            float(repeater.latitude), float(repeater.longitude)
        )
        entry: dict[str, Any] = {
            "label": (
                f"{repeater.callsign} {float(repeater.rx_frequency):.5f} MHz "
                f"at {job.radio_height_m:g} m"
            ),
            "frequency_mhz": repeaters.propagation_frequency_mhz(float(repeater.rx_frequency)),
            "repeater_h3_cell": cell_id,
            "repeater_snapped_lat": snapped_lat,
            "repeater_snapped_lon": snapped_lon,
            "repeater_raw_lat": float(repeater.latitude),
            "repeater_raw_lon": float(repeater.longitude),
            "repeater_height_m": repeater_height_m,
            "radio_height_m": job.radio_height_m,
        }
        if not dok_mode:
            cells = job.cells
            if cells is None:
                assert job.horizon_radius_m is not None  # _Job's own invariant, see above
                cells = radiohorizon_zones.h3_cells_within_radius(
                    float(repeater.latitude), float(repeater.longitude), job.horizon_radius_m,
                )
            entry["cells"] = [
                {"cell_id": cell.cell_id, "lat": cell.lat, "lon": cell.lon} for cell in cells
            ]
        payload["jobs"].append(entry)
    return payload


def _run_jobs_rust(
    jobs: Sequence[_Job], cpgen_config: config.CpgenConfig,
    repeater_height_m: float, path_loss_cache_dir: Path | None = None,
    rust_binary: Path | None = None,
) -> None:
    """Same observable contract as `_run_jobs()` (raises on empty `jobs`, raises
    RuntimeError if the run completes with errors) - but delegates the actual per-cell
    DEM-sampling/terrain-propagation inner loop to the Rust `radiohorizon_precompute`
    binary instead of this module's own ThreadPoolExecutor loop. Repeater data, DOK
    zone/H3 geometry, and config are all still resolved right here in Python exactly as
    `_run_jobs()` would; only the CPU-heavy numeric core crosses into Rust, via a JSON
    handoff file on disk (see `_serialize_jobs_for_rust()`)."""
    if not jobs:
        raise ValueError("Nothing to precompute")
    env_binary = os.environ.get(RUST_BINARY_ENV)
    # Path("") is truthy (Path defines no __bool__) - `or Path(env_binary or "")` would
    # therefore never fall through to _default_rust_binary() below, so the empty-env case
    # is handled explicitly here instead of via a plain `or` chain.
    binary = rust_binary or (Path(env_binary) if env_binary else None) or _default_rust_binary()
    if not binary.is_file():
        raise RuntimeError(
            f"Rust precompute binary not found at {binary} - build it first: "
            "cargo build --manifest-path rust/Cargo.toml -p radiohorizon_precompute "
            f"(or point {RUST_BINARY_ENV} at an existing one)."
        )
    cache_dir = path_loss_cache_dir if path_loss_cache_dir is not None else cpgen_config.cache_dir
    payload = _serialize_jobs_for_rust(jobs, repeater_height_m)
    payload["cache_dir"] = str(cache_dir)
    payload["dem_cache_dir"] = str(cpgen_config.copernicus_dem_config().cache_dir)
    payload["user_agent"] = cpgen_config.copernicus_dem_config().user_agent()
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8", prefix="cpgen-rust-precompute-",
    )
    try:
        json.dump(payload, handle)
        handle.close()
        completed = subprocess.run([str(binary), handle.name])
    finally:
        Path(handle.name).unlink(missing_ok=True)
    if completed.returncode != 0:
        raise RuntimeError(f"Rust precompute binary exited with status {completed.returncode}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    targets = parser.add_mutually_exclusive_group(required=True)
    targets.add_argument("--dok", metavar="DOK", help="Precompute a DOK Voronoi zone.")
    targets.add_argument("--repeater", "--Repeater", metavar="CALLSIGN", help="Precompute one repeater.")
    targets.add_argument("--country", metavar="COUNTRY", help="Precompute every repeater in a country.")
    parser.add_argument("--config", type=Path, default=config.USER_CONFIG_PATH, help="cpgen YAML config path.")
    parser.add_argument(
        "--lookup-country", metavar="COUNTRY",
        help="Restrict --repeater lookup to one country; otherwise configured/cached countries are used.",
    )
    parser.add_argument(
        "--rust", action="store_true",
        help="Run the CPU-heavy DEM-sampling/terrain-propagation inner loop via the Rust "
        f"radiohorizon_precompute binary instead of this module's own Python loop (see "
        f"rust/radiohorizon_precompute; needs a build first, or set {RUST_BINARY_ENV}).",
    )
    args = parser.parse_args(argv)
    try:
        cpgen_config = config.CpgenConfig.load(args.config)
        repeater_height_m = float(
            cpgen_config.radiohorizon_settings.get("repeater_antenna_height_m", 20.0)
        )
        if args.dok:
            jobs = _dok_jobs(cpgen_config, args.dok)
        elif args.repeater:
            jobs = _repeater_jobs(
                cpgen_config, args.repeater, args.lookup_country, repeater_height_m
            )
        else:
            jobs = _country_jobs(cpgen_config, args.country, repeater_height_m)
        if args.rust:
            _run_jobs_rust(jobs, cpgen_config, repeater_height_m)
        else:
            _run_jobs(jobs, cpgen_config, repeater_height_m)
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
