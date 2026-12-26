"""Rust subprocess bridge for normal zone-generation cache prewarming."""

from __future__ import annotations

import json
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Sequence

import radiohorizon
import radiohorizon_zones

_worker_context = threading.local()


@contextmanager
def worker_priority(priority: str):
    previous = getattr(_worker_context, "priority", "foreground")
    _worker_context.priority = priority
    try:
        yield
    finally:
        _worker_context.priority = previous


def _job_payload(
    jobs: Sequence[dict[str, Any]],
    shared_cells: Sequence[dict[str, Any]] | None,
    cache_dir: Path,
    dem_cache_dir: Path,
    user_agent: str,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "algorithm_version": radiohorizon_zones.ALGORITHM_VERSION,
        "sample_spacing_m": 100.0,
        "effective_earth_radius_factor": radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR,
        "failed_link_retry_after_s": radiohorizon_zones.FAILED_LINK_RETRY_AFTER_S,
        "jobs": list(jobs),
        "cache_dir": str(cache_dir),
        "dem_cache_dir": str(dem_cache_dir),
        "user_agent": user_agent,
    }
    if shared_cells is not None:
        payload["shared_cells"] = list(shared_cells)
    return payload


def _default_rust_binary() -> Path:
    name = "radiohorizon_precompute.exe" if sys.platform == "win32" else "radiohorizon_precompute"
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / name
    root = Path(__file__).resolve().parent.parent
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


def run_rust_jobs_managed(
    jobs: Sequence[dict[str, Any]],
    shared_cells: Sequence[dict[str, Any]] | None,
    cache_dir: Path,
    dem_cache_dir: Path,
    user_agent: str,
    *,
    progress: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    phase_progress: Callable[[int, int, str], None] | None = None,
    event_callback: Callable[[dict[str, Any]], None] | None = None,
    priority: str | None = None,
    link_stats: Callable[[int, int], None] | None = None,
) -> bool:
    """Submit through the persistent manager and import durable events into live caches."""
    if not jobs or (cancel_event is not None and cancel_event.is_set()):
        return False
    binary = _default_rust_binary()
    if not binary.is_file():
        return False
    payload = _job_payload(jobs, shared_cells, cache_dir, dem_cache_dir, user_agent)
    # Background work honors the user's background-worker setting (the calling thread's
    # radiohorizon_zones.worker_limit(), set by the background planner); a changed setting
    # restarts planning, so the next request carries the new value. Foreground = all cores.
    effective_priority = priority or getattr(_worker_context, "priority", "foreground")
    thread_limit = getattr(radiohorizon_zones._worker_limit_context, "limit", None)
    if effective_priority == "background" and thread_limit:
        payload["threads"] = int(thread_limit)
    # Nobody consumes the per-link result events unless an event_callback was passed - without
    # one the durable cache files are read afterwards (refresh below), which is far cheaper
    # than Python parsing an event per link.
    if event_callback is None:
        payload["stream_results"] = False
    jobs_by_id: dict[str, dict[str, Any]] = {}
    protocol_jobs = []
    can_import_every_result = True
    for index, original_job in enumerate(payload["jobs"]):
        job = dict(original_job)
        job_id = f"cpgen-{index}"
        job["job_id"] = job_id
        jobs_by_id[job_id] = job
        protocol_jobs.append(job)
        if job.get("repeater_ground_height_mm") is None:
            can_import_every_result = False
    if event_callback is None:
        can_import_every_result = False  # no per-link events: re-read the cache files instead
    payload["jobs"] = protocol_jobs
    # Background requests are fed to the worker one job at a time (see the scheduler), and
    # every such request reports progress for ITSELF only (its own cell count, ending in a
    # final "N/N") - forwarding those numbers unchanged made the progress log/bar jump
    # around and repeat "1194/1194" for every job. Accumulate across requests instead.
    stage_total_links = sum(
        len(job.get("cells") or payload.get("shared_cells") or ()) for job in protocol_jobs
    )
    finished_links = [0]
    finished_hits = [0]
    finished_calculated = [0]

    def receive(event: dict[str, Any]) -> None:
        if event.get("event") in {"result", "failed_cell"}:
            job = jobs_by_id.get(str(event.get("job_id", "")))
            if job is not None:
                radiohorizon_zones.import_streamed_path_loss_event(cache_dir, job, event)
        if event_callback is not None:
            event_callback(event)
        if event.get("event") == "request_finished":
            finished_links[0] += int(event.get("done", 0))
            finished_hits[0] += int(event.get("cache_hits", 0))
            finished_calculated[0] += int(event.get("calculated", 0))
        if event.get("event") in {"progress", "request_finished"} and link_stats is not None:
            # Rust counts how many links were already cached vs calculated itself - no need
            # for Python to pre-read every repeater's cache file to know.
            current = event if event.get("event") == "progress" else {}
            link_stats(
                finished_hits[0] + int(current.get("cache_hits", 0)),
                finished_calculated[0] + int(current.get("calculated", 0)),
            )
        if event.get("event") == "progress" and phase_progress is not None:
            phase_progress(
                min(finished_links[0] + int(event["done"]), stage_total_links),
                stage_total_links, str(event["status"]),
            )
        elif event.get("event") in {"job_error", "request_error"}:
            (progress or print)(str(event.get("error", event)))

    from radiohorizon_scheduler import default_scheduler
    from radiohorizon_worker import default_manager

    manager = default_manager(binary, process_started=_assign_to_windows_job_object)
    scheduler = default_scheduler(manager)

    succeeded = scheduler.run_request(
        payload,
        priority=priority or getattr(_worker_context, "priority", "foreground"),
        event=receive,
        diagnostic=progress,
        cancel_event=cancel_event,
    )
    if not can_import_every_result:
        paths = {radiohorizon_zones.job_cache_path(cache_dir, job) for job in protocol_jobs}
        radiohorizon_zones.refresh_shared_repeater_caches(
            cache_dir, progress or print, None if None in paths else {p for p in paths if p is not None})
    return succeeded


def run_rust_plan(
    request: dict[str, Any],
    *,
    progress: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    priority: str | None = None,
) -> dict[int, dict[str, Any]] | None:
    """Candidate planning in Rust (`radiohorizon_precompute --plan`, see rust/.../plan.rs).
    Returns {candidate id: plan event}, or None if the binary is missing/failed/cancelled
    before finishing (the caller then plans in Python)."""
    return _run_rust_oneshot("--plan", "plan", request, progress, cancel_event, priority)


def run_rust_evaluate(
    request: dict[str, Any],
    *,
    progress: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    priority: str | None = None,
) -> dict[int, dict[str, Any]] | None:
    """Reachability decisions in Rust (`radiohorizon_precompute --evaluate`, see
    rust/.../evaluate.rs). Returns {candidate id: eval event}, or None if the binary is
    missing/failed/cancelled before finishing (the caller then evaluates in Python)."""
    return _run_rust_oneshot("--evaluate", "eval", request, progress, cancel_event, priority)


def _run_rust_oneshot(
    mode_argument: str,
    result_event: str,
    request: dict[str, Any],
    progress: Callable[[int, int], None] | None,
    cancel_event: threading.Event | None,
    priority: str | None,
) -> dict[int, dict[str, Any]] | None:
    """One JSON request on stdin to `radiohorizon_precompute <mode_argument>`, JSONL events
    out (`result_event` per candidate, `progress`, `finished`), computed in parallel by rayon.
    Returns {candidate id: event} for every candidate answered, or None if the binary is
    missing, fails or is cancelled before `finished`. `priority` "background" starts the
    process below normal priority."""
    binary = _default_rust_binary()
    if not binary.is_file():
        return None
    import queue
    import subprocess

    effective_priority = priority or getattr(_worker_context, "priority", "foreground")
    from radiohorizon_worker import child_process_flags

    creationflags = child_process_flags(background=effective_priority == "background")
    try:
        process = subprocess.Popen(
            [str(binary), mode_argument], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            creationflags=creationflags,
        )
    except OSError:
        return None
    _assign_to_windows_job_object(process.pid)
    assert process.stdin is not None and process.stdout is not None and process.stderr is not None
    lines: "queue.Queue[str | None]" = queue.Queue()

    def read_stdout() -> None:
        try:
            for line in process.stdout:  # type: ignore[union-attr]
                lines.put(line)
        finally:
            lines.put(None)

    def write_stdin() -> None:
        try:
            process.stdin.write(json.dumps(request, separators=(",", ":")))  # type: ignore[union-attr]
            process.stdin.close()  # type: ignore[union-attr]
        except (OSError, ValueError):
            pass

    stderr_lines: list[str] = []
    threading.Thread(target=read_stdout, daemon=True, name="rust-plan-stdout").start()
    threading.Thread(target=write_stdin, daemon=True, name="rust-plan-stdin").start()
    threading.Thread(
        target=lambda: stderr_lines.extend(process.stderr),  # type: ignore[arg-type]
        daemon=True, name="rust-plan-stderr",
    ).start()
    results: dict[int, dict[str, Any]] = {}
    finished = False
    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return None
            try:
                line = lines.get(timeout=0.1)
            except queue.Empty:
                continue
            if line is None:
                break
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("event")
            if kind == result_event:
                results[int(event["id"])] = event
            elif kind == "progress" and progress is not None:
                progress(int(event["done"]), int(event["total"]))
            elif kind == "finished":
                finished = True
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
    return results if finished and process.returncode == 0 else None


def shutdown_rust_worker() -> None:
    """Stop the persistent scheduler and worker, if they have been started."""
    from radiohorizon_scheduler import shutdown_default_scheduler
    from radiohorizon_worker import shutdown_default_manager

    shutdown_default_scheduler()
    shutdown_default_manager()


def kill_rust_processes_for_thread(thread_ident: int) -> int:
    """Terminate the persistent worker only when it serves this Python thread."""
    from radiohorizon_worker import terminate_default_request_for_thread

    return int(terminate_default_request_for_thread(thread_ident))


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
    manager's cooperative termination already covers graceful close and superseded builds
    on every platform."""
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
