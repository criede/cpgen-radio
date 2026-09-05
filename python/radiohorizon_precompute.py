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
from typing import Any, Callable, Iterable, Sequence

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

    # Rate is always the cumulative average since self.started, never a short-window/EMA
    # rate - confirmed live: even a smoothed (EMA) last-second-ish rate still visibly
    # swung several-fold under real parallel load (worker scheduling jitter, a burst of
    # cheap cache hits vs. a burst of full DEM/diffraction work), especially right after
    # startup where the first interval's own noise dominates. A cumulative average can
    # only ever move smoothly toward the true rate as more links complete (its divisor -
    # total elapsed time - only grows), so it never swings back and forth the way a
    # windowed estimate can; it reacts slower to a genuine sustained rate change (e.g. DEM
    # tiles warming up), an acceptable trade for a readable ETA. Mirrored in
    # rust/radiohorizon_precompute/src/progress.rs's own Progress::link().
    def _print(self, now: float, final: bool) -> None:
        elapsed = max(0.001, now - self.started)
        rate = self.done / elapsed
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


def rust_binary_available() -> bool:
    """Whether a Rust radiohorizon_precompute binary is available at all - callers that
    want to build a job list only when it's actually worth the trouble (e.g.
    radiohorizon_zones._prewarm_via_rust()) can check this first."""
    return _default_rust_binary().is_file()


def run_rust_jobs(
    jobs: Sequence[dict[str, Any]],
    shared_cells: Sequence[dict[str, Any]] | None,
    cache_dir: Path,
    dem_cache_dir: Path,
    user_agent: str,
    *,
    progress: Any = None,
    cancel_event: threading.Event | None = None,
    phase_progress: Callable[[int, int, str], None] | None = None,
) -> bool:
    """Low-level: invokes the Rust `radiohorizon_precompute` binary on an already-decided
    job list - each entry either carries its own `"cells"` or relies on `shared_cells` (see
    `handoff.rs`'s own docstring for that schema). No candidate/cell-selection logic of its
    own; that lives in whichever caller decided what needs prewarming (see
    `radiohorizon_zones._prewarm_via_rust()`, which mirrors `_evaluate_candidate_inner()`'s
    own two-gate-plus-adaptive-coarse/fine decision via `_plan_candidate_cells()` - the
    single source of truth both share, precisely so this function never needs to know
    anything about that decision itself).

    `progress`, if given, is called with each line the Rust binary itself prints (its own
    throttled link-count/rate/ETA progress, split on both "\\r" and "\\n" the way a
    terminal would render it); without it, stdout/stderr are simply inherited (a CLI caller
    still sees them live in its own console).

    Never required for correctness: if the Rust binary is missing, or anything about the
    handoff fails, this quietly returns False and the caller proceeds exactly as before - a
    cache miss downstream just means Python computes it itself, same as always. Returns
    True only if the Rust binary completed successfully (including all-cache-hit runs).

    `cancel_event` (optional): checked before starting the subprocess at all, and again
    while streaming its output - see _run_rust_binary_streaming()'s own docstring on why a
    superseded build's own still-running Rust subprocess needs to be killed promptly rather
    than left to finish its whole job list."""
    if not jobs:
        return False
    if cancel_event is not None and cancel_event.is_set():
        return False
    binary = _default_rust_binary()
    if not binary.is_file():
        return False
    payload: dict[str, Any] = {
        "algorithm_version": radiohorizon_zones.ALGORITHM_VERSION,
        "sample_spacing_m": 100.0,
        "effective_earth_radius_factor": radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR,
        "jobs": list(jobs),
        "structured_progress": phase_progress is not None,
        "cache_dir": str(cache_dir),
        "dem_cache_dir": str(dem_cache_dir),
        "user_agent": user_agent,
    }
    if shared_cells is not None:
        payload["shared_cells"] = list(shared_cells)
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8", prefix="cpgen-rust-prewarm-",
    )
    def receive(line: str) -> None:
        if phase_progress is not None and line.startswith("{"):
            try:
                event = json.loads(line)
                if event.get("event") == "zone_progress":
                    phase_progress(int(event["done"]), int(event["total"]), str(event["status"]))
                    return
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        (progress or print)(line)

    succeeded = False
    try:
        json.dump(payload, handle)
        handle.close()
        # Best-effort: a non-zero exit (or the binary being killed/broken) just means some
        # links never got prewarmed - the real evaluation computes those itself exactly as
        # if this had never run, so nothing here needs to raise.
        returncode = _run_rust_binary_streaming([str(binary), handle.name], receive, cancel_event)
        succeeded = returncode == 0
        if returncode != 0:
            message = f"Rust cache prewarm exited with status {returncode} - continuing without it."
            (progress or print)(message)
    except OSError as exc:
        message = f"Rust cache prewarm failed to start ({exc}) - continuing without it."
        (progress or print)(message)
    finally:
        Path(handle.name).unlink(missing_ok=True)
        # Also import partial writes after cancellation/failure. Existing evaluators
        # retain their cache object, so clearing the registry would leave them stale.
        radiohorizon_zones.refresh_shared_repeater_caches(cache_dir, progress or print)
    return succeeded


# Which Rust subprocesses are currently running, keyed by the Python thread (identified by
# threading.get_ident()) that started them - lets an unrelated thread (typically the Qt
# main thread, reacting to the user closing a codeplug-generation window, or a new build
# superseding an older still-running one - see config_gui.py's own
# kill_rust_processes_for_thread() call sites) terminate a specific build's own subprocess
# without touching any other build's. A build can invoke run_rust_jobs() more than once
# (stage 1, then stage 2) sequentially on the same thread, so this maps to a SET of
# processes, not just the latest one - though in practice at most one is ever running per
# thread at a time (this module never starts a second one before the first returns).
_active_processes_lock = threading.Lock()
_active_processes_by_thread: dict[int, set["subprocess.Popen[str]"]] = {}


def kill_rust_processes_for_thread(thread_ident: int) -> int:
    """Terminates every currently-running Rust radiohorizon_precompute subprocess that was
    started (via run_rust_jobs()) by the Python thread identified by `thread_ident` (i.e.
    `threading.get_ident()`, NOT a Qt-level thread handle). Safe to call from any thread,
    including while no such process is running (returns 0) or after one already exited on
    its own between lookup and terminate() (that race is just ignored, not an error) - see
    config_gui.py's own docstring on why a superseded/closed build's subprocess must be
    killed rather than left running: two Rust processes concurrently read-merge-writing the
    same cache file (one from a superseded build nobody is waiting on anymore, one from
    its replacement) can lose the later write's own values. Returns how many processes were
    signaled."""
    with _active_processes_lock:
        processes = list(_active_processes_by_thread.get(thread_ident, ()))
    killed = 0
    for process in processes:
        try:
            process.terminate()
            killed += 1
        except OSError:
            pass
    return killed


_windows_job_object_lock = threading.Lock()
_windows_job_object_handle: Any = None


def _assign_to_windows_job_object(pid: int) -> None:
    """Best-effort (Windows only): assigns the process identified by `pid` to one shared
    Win32 Job Object (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, created lazily on first use) -
    makes Windows itself kill every process ever assigned to it the moment this process's
    own last handle to the job closes, which happens automatically on ANY exit of this
    process, including a hard Task Manager "End Task" (TerminateProcess). Confirmed live to
    matter: `subprocess.Popen` alone does NOT link a child's lifetime to its parent's on
    Windows at all - ending the GUI process via Task Manager while a build's own Rust
    prewarm was still running left it orphaned, still writing to the same on-disk cache
    files a later, unrelated run then also wrote to concurrently, losing some of either
    run's own values (no cross-process lock guards read-merge-write across two independent
    processes, only within one - see cache.rs's own CACHE_WRITE_LOCK). A no-op (silently)
    if this isn't Windows, pywin32 isn't installed, or anything about the Win32 calls
    themselves fails - the orphan risk this closes off is Windows-specific, and
    kill_rust_processes_for_thread()'s own Popen.terminate() already covers the graceful-
    close/superseded-build case on every platform regardless."""
    if sys.platform != "win32":
        return
    global _windows_job_object_handle
    try:
        import win32api
        import win32con
        import win32job
    except ImportError:
        return
    try:
        with _windows_job_object_lock:
            job = _windows_job_object_handle
            if job is None:
                job = win32job.CreateJobObject(None, "")
                assert job is not None
                info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
                info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
                _windows_job_object_handle = job
        assert job is not None
        handle = win32api.OpenProcess(win32con.PROCESS_ALL_ACCESS, False, pid)
        win32job.AssignProcessToJobObject(job, handle)
    except Exception:  # noqa: BLE001 - best-effort safety net, never fatal to the run itself
        pass


def _run_rust_binary_streaming(
    args: list[str], progress: Any, cancel_event: threading.Event | None = None,
) -> int:
    """Runs `args`, forwarding its stdout+stderr to `progress` (if given) one line at a
    time - split on both "\\r" and "\\n" like a terminal would, since the Rust binary's own
    `Progress` reports throttled status via "\\r" and only its final line via "\\n" (see
    rust/radiohorizon_precompute/src/progress.rs). Without `progress`, stdout/stderr are
    simply inherited (same as a plain `subprocess.run()`), so a CLI caller (e.g.
    `_run_jobs_rust()` below) still sees them live in its own console.

    Registers the spawned process (keyed by the calling thread's own threading.get_ident())
    so kill_rust_processes_for_thread() can terminate it externally, and (Windows only)
    assigns it to a job object that kills it automatically if this whole process ever dies
    - see kill_rust_processes_for_thread()'s and _assign_to_windows_job_object()'s own
    docstrings.

    `cancel_event` (optional, only meaningful together with `progress` - the CLI's plain
    `subprocess.run()` path below has no output loop to check it in, and a maintainer-only
    CLI run has nothing superseding it anyway): polled once per character read from the
    child's output. The Rust binary's own progress reports at least once a second (see
    progress.rs), so this notices a cancellation within about that long even while the
    child is otherwise silent, and terminates it right away instead of waiting for its
    whole job list to finish - the same subprocess kill_rust_processes_for_thread() does
    for a supersede noticed from OUTSIDE this call; this is the same kill noticed from
    INSIDE it, for a build cancelled while this specific call is still running."""
    if progress is None:
        return subprocess.run(args).returncode
    process = subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    _assign_to_windows_job_object(process.pid)
    thread_ident = threading.get_ident()
    with _active_processes_lock:
        _active_processes_by_thread.setdefault(thread_ident, set()).add(process)
    try:
        assert process.stdout is not None
        buffer = ""
        while True:
            if cancel_event is not None and cancel_event.is_set():
                process.terminate()
                break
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
    finally:
        with _active_processes_lock:
            processes = _active_processes_by_thread.get(thread_ident)
            if processes is not None:
                processes.discard(process)
                if not processes:
                    del _active_processes_by_thread[thread_ident]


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
        shared_cells = jobs[0].cells
        assert shared_cells is not None  # dok_mode already confirmed this above
        payload["shared_cells"] = [
            {"cell_id": cell.cell_id, "lat": cell.lat, "lon": cell.lon} for cell in shared_cells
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
