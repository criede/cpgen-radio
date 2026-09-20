"""Rust subprocess bridge for normal zone-generation cache prewarming."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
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
    *,
    structured_progress: bool,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "algorithm_version": radiohorizon_zones.ALGORITHM_VERSION,
        "sample_spacing_m": 100.0,
        "effective_earth_radius_factor": radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR,
        "failed_link_retry_after_s": radiohorizon_zones.FAILED_LINK_RETRY_AFTER_S,
        "jobs": list(jobs),
        "structured_progress": structured_progress,
        "cache_dir": str(cache_dir),
        "dem_cache_dir": str(dem_cache_dir),
        "user_agent": user_agent,
    }
    if shared_cells is not None:
        payload["shared_cells"] = list(shared_cells)
    return payload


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

    If the Rust binary is missing, or anything about the handoff fails, this quietly
    returns False - the caller (`radiohorizon_zones._prewarm_via_rust()`) treats that the
    same as any other best-effort failure, never raising itself. Python no longer computes
    a link's path loss on its own, though (see `radiohorizon_zones.
    MissingPathLossCacheError`'s own docstring): a link this call never ends up covering
    surfaces downstream as that exception instead, skipping the affected repeater. Returns
    True only if the Rust binary completed successfully (including all-cache-hit runs).

    `failed_link_retry_after_s` in the payload is `radiohorizon_zones.FAILED_LINK_RETRY_AFTER_S`
    - the single source of truth for how long Rust skips a cell it already recorded being
    unable to compute (see that constant's own docstring and main.rs's identical check).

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
    payload = _job_payload(
        jobs, shared_cells, cache_dir, dem_cache_dir, user_agent,
        structured_progress=phase_progress is not None,
    )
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
) -> bool:
    """Submit through the persistent manager and import durable events into live caches."""
    if not jobs or (cancel_event is not None and cancel_event.is_set()):
        return False
    binary = _default_rust_binary()
    if not binary.is_file():
        return False
    payload = _job_payload(
        jobs, shared_cells, cache_dir, dem_cache_dir, user_agent,
        structured_progress=True,
    )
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
    payload["jobs"] = protocol_jobs

    def receive(event: dict[str, Any]) -> None:
        if event.get("event") in {"result", "failed_cell"}:
            job = jobs_by_id.get(str(event.get("job_id", "")))
            if job is not None:
                radiohorizon_zones.import_streamed_path_loss_event(cache_dir, job, event)
        if event_callback is not None:
            event_callback(event)
        if event.get("event") == "progress" and phase_progress is not None:
            phase_progress(
                int(event["done"]), int(event["total"]), str(event["status"]),
            )
        elif event.get("event") in {"job_error", "request_error"}:
            (progress or print)(str(event.get("error", event)))

    from radiohorizon_scheduler import default_scheduler
    from radiohorizon_worker import default_manager

    manager = default_manager(binary, process_started=_assign_to_windows_job_object)
    scheduler = default_scheduler(manager)
    used_fallback = False

    def fallback() -> bool:
        nonlocal used_fallback
        used_fallback = True
        return run_rust_jobs(
            jobs, shared_cells, cache_dir, dem_cache_dir, user_agent,
            progress=progress,
            cancel_event=cancel_event,
            phase_progress=phase_progress,
        )

    succeeded = scheduler.run_request(
        payload,
        priority=priority or getattr(_worker_context, "priority", "foreground"),
        event=receive,
        diagnostic=progress,
        cancel_event=cancel_event,
        fallback=fallback,
    )
    if not used_fallback and not can_import_every_result:
        radiohorizon_zones.refresh_shared_repeater_caches(cache_dir, progress or print)
    return succeeded


def shutdown_rust_worker() -> None:
    """Stop the persistent scheduler and worker, if they have been started."""
    from radiohorizon_scheduler import shutdown_default_scheduler
    from radiohorizon_worker import shutdown_default_manager

    shutdown_default_scheduler()
    shutdown_default_manager()


# Which Rust subprocesses are currently running, keyed by the Python thread (identified by
# threading.get_ident()) that started them - lets an unrelated thread (typically the Qt
# main thread, reacting to the user closing a codeplug-generation window, or a new build
# superseding an older still-running one - see config_gui.py's own
# kill_rust_processes_for_thread() call sites) terminate a specific build's own one-shot
# fallback subprocess without touching another build's. The persistent manager separately
# records its active request owner. A build can invoke the fallback more than once (stage 1,
# then stage 2) sequentially on the same thread, so this maps to a SET of processes, not just
# the latest one - though in practice at most one is ever running per thread at a time.
_active_processes_lock = threading.Lock()
_active_processes_by_thread: dict[int, set["subprocess.Popen[str]"]] = {}


def kill_rust_processes_for_thread(thread_ident: int) -> int:
    """Terminates every currently-running Rust radiohorizon_precompute subprocess that was
    serving (via either bridge) the Python thread identified by `thread_ident` (i.e.
    `threading.get_ident()`, NOT a Qt-level thread handle). Safe to call from any thread,
    including while no such process is running (returns 0) or after one already exited on
    its own between lookup and terminate() (that race is just ignored, not an error) - see
    config_gui.py's own docstring on why a superseded/closed build's subprocess must be
    killed rather than left running: two Rust processes concurrently read-merge-writing the
    same cache file (one from a superseded build nobody is waiting on anymore, one from
    its replacement) can lose the later write's own values. Returns how many processes were
    signaled. The persistent singleton records its current request owner, so this never
    terminates it for a different queued caller."""
    from radiohorizon_worker import terminate_default_request_for_thread

    killed = int(terminate_default_request_for_thread(thread_ident))
    with _active_processes_lock:
        processes = list(_active_processes_by_thread.get(thread_ident, ()))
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
    simply inherited (same as a plain `subprocess.run()`), so a caller still sees them live in its own console.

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
