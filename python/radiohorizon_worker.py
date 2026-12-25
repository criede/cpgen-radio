"""Long-lived JSONL process manager for the Rust Radio Horizon worker."""

from __future__ import annotations

import atexit
import json
import queue
import subprocess
import threading
import time
import uuid
from collections import deque
from pathlib import Path

# Windows CreateProcess flags (winbase.h).
_CREATE_NO_WINDOW = 0x08000000
_BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


def child_process_flags(background: bool = False) -> int:
    """creationflags for a native worker process. CREATE_NO_WINDOW: a GUI without a console
    of its own (the packaged --windowed app, a debug run in VS Code's internal console)
    otherwise gets a black console window per worker start - owner saw one on every
    "Konfiguration neu laden". Background work also runs below normal priority."""
    import sys

    if sys.platform != "win32":
        return 0
    return _CREATE_NO_WINDOW | (_BELOW_NORMAL_PRIORITY_CLASS if background else 0)
from typing import Any, Callable


PROTOCOL_VERSION = 1
_HANDSHAKE_TIMEOUT_S = 10.0
_STOP_TIMEOUT_S = 3.0
_JOB_BLOCK_SIZE = 64

EventCallback = Callable[[dict[str, Any]], None]
DiagnosticCallback = Callable[[str], None]


class WorkerProtocolError(RuntimeError):
    """The worker died, timed out, or violated its versioned protocol."""


class RadioHorizonWorkerManager:
    """Own one worker and serialize requests until scheduling arrives in phase 4.

    Rust phase 1 executes an `end_request` synchronously, so parallel Python writers would
    only make request ownership harder without increasing throughput. One operation lock
    also makes restart atomic from a caller's point of view.
    """

    def __init__(
        self,
        binary: Path,
        *,
        process_started: Callable[[int], None] | None = None,
    ) -> None:
        self._binary = binary
        self._process_started = process_started
        self._operation_lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._stdout_events: queue.Queue[str | None] | None = None
        self._stderr_lines: queue.Queue[str] | None = None
        self._configuration: tuple[Any, ...] | None = None
        self._recent_stderr: deque[str] = deque(maxlen=20)
        self._request_thread_ident: int | None = None

    @property
    def pid(self) -> int | None:
        process = self._process
        return process.pid if process is not None and process.poll() is None else None

    @property
    def binary(self) -> Path:
        return self._binary

    def run_request(
        self,
        payload: dict[str, Any],
        *,
        event: EventCallback | None = None,
        diagnostic: DiagnosticCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> bool:
        """Run one request and restart/retry once after worker failure.

        Retrying is safe because Rust publishes calculated events only after its atomic
        cache merge. A repeated job therefore becomes a cache hit for already-finished
        cells instead of corrupting or duplicating persisted state.
        """
        with self._operation_lock:
            self._request_thread_ident = threading.get_ident()
            try:
                if cancel_event is not None and cancel_event.is_set():
                    return False
                for attempt in range(2):
                    try:
                        return self._run_request_once(payload, event, diagnostic, cancel_event)
                    except (OSError, WorkerProtocolError) as exc:
                        self._report(
                            diagnostic,
                            f"Radio Horizon worker failed"
                            f" ({attempt + 1}/2): {exc}",
                        )
                        self._stop_locked(graceful=False)
                        if cancel_event is not None and cancel_event.is_set():
                            return False
                return False
            finally:
                self._request_thread_ident = None

    def terminate_request_for_thread(self, thread_ident: int) -> bool:
        """Terminate the worker only if it currently serves this Python thread."""
        process = self._process
        if self._request_thread_ident != thread_ident or process is None:
            return False
        if process.poll() is not None:
            return False
        try:
            process.terminate()
            return True
        except OSError:
            return False

    def shutdown(self) -> None:
        with self._operation_lock:
            self._stop_locked(graceful=True)

    def _run_request_once(
        self,
        payload: dict[str, Any],
        event_callback: EventCallback | None,
        diagnostic: DiagnosticCallback | None,
        cancel_event: threading.Event | None,
    ) -> bool:
        self._ensure_started(payload, diagnostic)
        request_id = uuid.uuid4().hex
        jobs = list(payload["jobs"])
        total_links = sum(
            len(job.get("cells", payload.get("shared_cells", ()))) for job in jobs
        )
        begin: dict[str, Any] = {
            "command": "begin_request",
            "request_id": request_id,
            "priority": "foreground",
            "total_jobs": len(jobs),
            "total_links": total_links,
        }
        if "shared_cells" in payload:
            begin["shared_cells"] = payload["shared_cells"]
        if payload.get("threads"):
            begin["threads"] = int(payload["threads"])
        if payload.get("stream_results") is False:
            begin["stream_results"] = False
        self._send(begin)
        for offset in range(0, len(jobs), _JOB_BLOCK_SIZE):
            self._send({
                "command": "jobs",
                "request_id": request_id,
                "jobs": jobs[offset:offset + _JOB_BLOCK_SIZE],
            })
        self._send({"command": "end_request", "request_id": request_id})

        while True:
            if cancel_event is not None and cancel_event.is_set():
                self._stop_locked(graceful=False)
                return False
            protocol_event = self._read_event(None, diagnostic, cancel_event)
            event_request_id = protocol_event.get("request_id")
            if event_request_id not in (None, request_id):
                raise WorkerProtocolError(
                    f"event for unexpected request {event_request_id!r}"
                )
            if event_callback is not None:
                event_callback(protocol_event)
            kind = protocol_event.get("event")
            if kind == "request_error":
                raise WorkerProtocolError(str(protocol_event.get("error", "request failed")))
            if kind == "request_finished":
                return not bool(protocol_event.get("job_errors"))

    def _ensure_started(
        self, payload: dict[str, Any], diagnostic: DiagnosticCallback | None,
    ) -> None:
        configuration = self._configuration_tuple(payload)
        process = self._process
        if process is None or process.poll() is not None:
            self._start(diagnostic)
        if self._configuration == configuration:
            return
        self._send({
            "command": "configure",
            "protocol_version": PROTOCOL_VERSION,
            "algorithm_version": payload["algorithm_version"],
            "sample_spacing_m": payload["sample_spacing_m"],
            "effective_earth_radius_factor": payload["effective_earth_radius_factor"],
            "failed_link_retry_after_s": payload["failed_link_retry_after_s"],
            "cache_dir": payload["cache_dir"],
            "dem_cache_dir": payload["dem_cache_dir"],
            "user_agent": payload["user_agent"],
        })
        response = self._read_event(_HANDSHAKE_TIMEOUT_S, diagnostic, None)
        if response.get("event") != "configured" or response.get("protocol_version") != 1:
            raise WorkerProtocolError(f"configuration rejected: {response!r}")
        self._configuration = configuration

    def _start(self, diagnostic: DiagnosticCallback | None) -> None:
        if not self._binary.is_file():
            raise WorkerProtocolError(f"binary not found: {self._binary}")
        process = subprocess.Popen(
            [str(self._binary), "--protocol", "jsonl"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=child_process_flags(),
        )
        assert process.stdout is not None
        assert process.stderr is not None
        stdout_events: queue.Queue[str | None] = queue.Queue()
        stderr_lines: queue.Queue[str] = queue.Queue()
        threading.Thread(
            target=self._read_stdout,
            args=(process.stdout, stdout_events),
            name="radiohorizon-worker-stdout",
            daemon=True,
        ).start()
        threading.Thread(
            target=self._read_stderr,
            args=(process.stderr, stderr_lines),
            name="radiohorizon-worker-stderr",
            daemon=True,
        ).start()
        self._process = process
        self._stdout_events = stdout_events
        self._stderr_lines = stderr_lines
        self._configuration = None
        if self._process_started is not None:
            self._process_started(process.pid)
        hello = self._read_event(_HANDSHAKE_TIMEOUT_S, diagnostic, None)
        capabilities = hello.get("capabilities", ())
        required = {"requests", "chunked_jobs", "streamed_results", "durable_cache"}
        if (
            hello.get("event") != "hello"
            or hello.get("protocol_version") != PROTOCOL_VERSION
            or not required.issubset(capabilities)
        ):
            raise WorkerProtocolError(f"incompatible hello: {hello!r}")

    def _send(self, command: dict[str, Any]) -> None:
        process = self._process
        if process is None or process.poll() is not None or process.stdin is None:
            raise WorkerProtocolError("worker is not running")
        try:
            process.stdin.write(json.dumps(command, separators=(",", ":")) + "\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise WorkerProtocolError(f"cannot write command: {exc}") from exc

    def _read_event(
        self,
        timeout_s: float | None,
        diagnostic: DiagnosticCallback | None,
        cancel_event: threading.Event | None,
    ) -> dict[str, Any]:
        events = self._stdout_events
        if events is None:
            raise WorkerProtocolError("worker output is unavailable")
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        while True:
            self._drain_stderr(diagnostic)
            if cancel_event is not None and cancel_event.is_set():
                raise WorkerProtocolError("request cancelled")
            process = self._process
            if process is None:
                raise WorkerProtocolError("worker disappeared")
            wait = 0.1
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise WorkerProtocolError("worker response timed out")
                wait = min(wait, remaining)
            try:
                line = events.get(timeout=wait)
            except queue.Empty:
                if process.poll() is not None:
                    self._drain_stderr(diagnostic)
                    details = "; ".join(self._recent_stderr)
                    raise WorkerProtocolError(
                        f"worker exited with status {process.returncode}"
                        + (f": {details}" if details else "")
                    )
                continue
            if line is None:
                self._drain_stderr(diagnostic)
                raise WorkerProtocolError("worker closed stdout")
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise WorkerProtocolError(f"invalid JSON event: {line!r}") from exc
            if not isinstance(value, dict) or not isinstance(value.get("event"), str):
                raise WorkerProtocolError(f"invalid protocol event: {value!r}")
            return value

    def _drain_stderr(self, diagnostic: DiagnosticCallback | None) -> None:
        lines = self._stderr_lines
        if lines is None:
            return
        while True:
            try:
                line = lines.get_nowait()
            except queue.Empty:
                return
            self._recent_stderr.append(line)
            self._report(diagnostic, line)

    def _stop_locked(self, *, graceful: bool) -> None:
        process = self._process
        if process is None:
            return
        if process.poll() is None and graceful:
            try:
                self._send({"command": "shutdown"})
                process.wait(timeout=_STOP_TIMEOUT_S)
            except (OSError, subprocess.TimeoutExpired, WorkerProtocolError):
                pass
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=_STOP_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()
        self._process = None
        self._stdout_events = None
        self._stderr_lines = None
        self._configuration = None

    @staticmethod
    def _read_stdout(stream: Any, events: queue.Queue[str | None]) -> None:
        try:
            for line in stream:
                stripped = line.strip()
                if stripped:
                    events.put(stripped)
        finally:
            events.put(None)

    @staticmethod
    def _read_stderr(stream: Any, lines: queue.Queue[str]) -> None:
        for line in stream:
            stripped = line.strip()
            if stripped:
                lines.put(stripped)

    @staticmethod
    def _configuration_tuple(payload: dict[str, Any]) -> tuple[Any, ...]:
        return (
            payload["algorithm_version"], payload["sample_spacing_m"],
            payload["effective_earth_radius_factor"],
            payload["failed_link_retry_after_s"], payload["cache_dir"],
            payload["dem_cache_dir"], payload["user_agent"],
        )

    @staticmethod
    def _report(callback: DiagnosticCallback | None, message: str) -> None:
        (callback or print)(message)


_default_manager: RadioHorizonWorkerManager | None = None
_default_manager_lock = threading.Lock()


def default_manager(
    binary: Path, *, process_started: Callable[[int], None] | None = None,
) -> RadioHorizonWorkerManager:
    global _default_manager
    with _default_manager_lock:
        if _default_manager is None or _default_manager.binary != binary:
            if _default_manager is not None:
                _default_manager.shutdown()
            _default_manager = RadioHorizonWorkerManager(
                binary, process_started=process_started,
            )
        return _default_manager


def shutdown_default_manager() -> None:
    global _default_manager
    with _default_manager_lock:
        manager = _default_manager
        _default_manager = None
    if manager is not None:
        manager.shutdown()


def terminate_default_request_for_thread(thread_ident: int) -> bool:
    with _default_manager_lock:
        manager = _default_manager
    return manager is not None and manager.terminate_request_for_thread(thread_ident)


atexit.register(shutdown_default_manager)
