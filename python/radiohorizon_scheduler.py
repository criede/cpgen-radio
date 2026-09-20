"""Priority, deduplication, and backpressure for Radio Horizon worker requests."""

from __future__ import annotations

import hashlib
import heapq
import json
import atexit
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from radiohorizon_worker import RadioHorizonWorkerManager


_MAX_QUEUED_JOBS = 4096
_PRIORITIES = {"foreground": 0, "background": 1}


@dataclass
class _Subscriber:
    event: Callable[[dict[str, Any]], None] | None
    diagnostic: Callable[[str], None] | None
    cancel_event: threading.Event | None
    finished: threading.Event = field(default_factory=threading.Event)
    result: bool = False


@dataclass
class _Work:
    signature: str
    payload: dict[str, Any]
    priority: int
    sequence: int
    fallback: Callable[[], bool] | None
    subscribers: list[_Subscriber]
    next_job: int = 0
    successful: bool = True
    forced_cancel: threading.Event = field(default_factory=threading.Event)


class _AllSubscribersCancelled:
    def __init__(self, work: _Work) -> None:
        self._work = work

    def is_set(self) -> bool:
        return self._work.forced_cancel.is_set() or all(
            subscriber.cancel_event is not None and subscriber.cancel_event.is_set()
            for subscriber in self._work.subscribers
        )


class RadioHorizonScheduler:
    """Feed one manager from a bounded, foreground-first request queue."""

    def __init__(
        self, manager: RadioHorizonWorkerManager, *, max_queued_jobs: int = _MAX_QUEUED_JOBS,
    ) -> None:
        self._manager = manager
        self._max_queued_jobs = max_queued_jobs
        self._condition = threading.Condition()
        self._queue: list[tuple[int, int, _Work]] = []
        self._by_signature: dict[str, _Work] = {}
        self._queued_jobs = 0
        self._sequence = 0
        self._closing = False
        self._waiting_foreground = 0
        self._thread = threading.Thread(
            target=self._run, name="radiohorizon-scheduler", daemon=True,
        )
        self._thread.start()

    def run_request(
        self,
        payload: dict[str, Any],
        *,
        priority: str = "foreground",
        event: Callable[[dict[str, Any]], None] | None = None,
        diagnostic: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
        fallback: Callable[[], bool] | None = None,
    ) -> bool:
        priority_value = _PRIORITIES.get(priority)
        if priority_value is None:
            raise ValueError(f"unknown Radio Horizon priority: {priority}")
        subscriber = _Subscriber(event, diagnostic, cancel_event)
        signature = self._signature(payload)
        job_count = len(payload.get("jobs", ()))
        if priority_value == _PRIORITIES["foreground"]:
            self._waiting_foreground += 1
        try:
            with self._condition:
                existing = self._by_signature.get(signature)
                if existing is not None:
                    existing.subscribers.append(subscriber)
                    if priority_value < existing.priority and existing.next_job == 0:
                        existing.priority = priority_value
                        self._queue = [
                            (priority_value if queued is existing else queued_priority, sequence, queued)
                            for queued_priority, sequence, queued in self._queue
                        ]
                        heapq.heapify(self._queue)
                    self._condition.notify_all()
                else:
                    while (
                        not self._closing
                        and self._queued_jobs > 0
                        and self._queued_jobs + job_count > self._max_queued_jobs
                    ):
                        if cancel_event is not None and cancel_event.is_set():
                            return False
                        self._condition.wait(0.1)
                    if self._closing:
                        return False
                    self._sequence += 1
                    work = _Work(
                        signature, payload, priority_value, self._sequence, fallback, [subscriber],
                    )
                    self._by_signature[signature] = work
                    self._queued_jobs += job_count
                    heapq.heappush(self._queue, (priority_value, work.sequence, work))
                    self._condition.notify_all()
        finally:
            if priority_value == _PRIORITIES["foreground"]:
                self._waiting_foreground -= 1
        while not subscriber.finished.wait(0.1):
            if cancel_event is not None and cancel_event.is_set():
                # The scheduler stops the actual Rust request once every deduplicated
                # subscriber has cancelled; one cancelled follower cannot kill useful work.
                return False
        return subscriber.result and not (
            cancel_event is not None and cancel_event.is_set()
        )

    def shutdown(self) -> None:
        with self._condition:
            self._closing = True
            for work in self._by_signature.values():
                work.forced_cancel.set()
            self._condition.notify_all()
        self._thread.join(timeout=5.0)

    def _run(self) -> None:
        while True:
            with self._condition:
                while not self._queue and not self._closing:
                    self._condition.wait()
                if self._closing:
                    for work in self._by_signature.values():
                        self._finish(work, False)
                    return
                _priority, _sequence, work = heapq.heappop(self._queue)
            jobs = list(work.payload.get("jobs", ()))
            if work.priority == _PRIORITIES["background"]:
                chunk_jobs = jobs[work.next_job:work.next_job + 1]
            else:
                chunk_jobs = jobs[work.next_job:]
            chunk_payload = dict(work.payload)
            chunk_payload["jobs"] = chunk_jobs
            callbacks = list(work.subscribers)

            def emit(value: dict[str, Any]) -> None:
                for subscriber in callbacks:
                    if subscriber.cancel_event is None or not subscriber.cancel_event.is_set():
                        if subscriber.event is not None:
                            subscriber.event(value)

            def report(message: str) -> None:
                for subscriber in callbacks:
                    if subscriber.cancel_event is None or not subscriber.cancel_event.is_set():
                        if subscriber.diagnostic is not None:
                            subscriber.diagnostic(message)

            try:
                ok = self._manager.run_request(
                    chunk_payload,
                    event=emit,
                    diagnostic=report,
                    cancel_event=_AllSubscribersCancelled(work),  # type: ignore[arg-type]
                    # A foreground fallback owns the whole original request. Background
                    # work is chunked for preemption, so replaying its whole-request
                    # fallback for every chunk would duplicate work; it fails and can be
                    # replanned by the phase-5 planner instead.
                    fallback=(
                        work.fallback
                        if work.priority == _PRIORITIES["foreground"] else None
                    ),
                )
            except Exception as exc:  # noqa: BLE001 - one bad request must not kill scheduler
                report(f"Radio-Horizon-Scheduler fehlgeschlagen: {exc}")
                ok = False
            work.successful = work.successful and ok
            work.next_job += len(chunk_jobs)
            with self._condition:
                self._queued_jobs -= len(chunk_jobs)
                if ok and work.next_job < len(jobs) and not self._closing:
                    heapq.heappush(self._queue, (work.priority, work.sequence, work))
                    if (
                        work.priority == _PRIORITIES["background"]
                        and self._waiting_foreground
                    ):
                        self._condition.notify_all()
                        self._condition.wait(0.05)
                else:
                    self._by_signature.pop(work.signature, None)
                    self._finish(work, work.successful)
                self._condition.notify_all()

    @staticmethod
    def _finish(work: _Work, result: bool) -> None:
        for subscriber in work.subscribers:
            subscriber.result = result
            subscriber.finished.set()

    @staticmethod
    def _signature(payload: dict[str, Any]) -> str:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


_default_scheduler: RadioHorizonScheduler | None = None
_default_scheduler_lock = threading.Lock()


def default_scheduler(manager: RadioHorizonWorkerManager) -> RadioHorizonScheduler:
    global _default_scheduler
    with _default_scheduler_lock:
        if _default_scheduler is None or _default_scheduler._manager is not manager:
            if _default_scheduler is not None:
                _default_scheduler.shutdown()
            _default_scheduler = RadioHorizonScheduler(manager)
        return _default_scheduler


def shutdown_default_scheduler() -> None:
    global _default_scheduler
    with _default_scheduler_lock:
        scheduler = _default_scheduler
        _default_scheduler = None
    if scheduler is not None:
        scheduler.shutdown()


atexit.register(shutdown_default_scheduler)
