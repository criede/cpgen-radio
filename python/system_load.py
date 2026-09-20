"""Total system CPU load in percent, without a psutil dependency."""

from __future__ import annotations

import sys
import threading
import time

_lock = threading.Lock()
_previous: tuple[int, int] | None = None  # (busy ticks, total ticks)
_last_value: float | None = None
_last_time = 0.0
_MIN_INTERVAL_S = 0.4  # several widgets may ask; sampling much faster than this only adds noise


def _read_ticks() -> tuple[int, int] | None:
    """(busy, total) cumulative CPU time over all logical CPUs, or None if unavailable."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return None

        def value(ft: "wintypes.FILETIME") -> int:
            return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

        total = value(kernel) + value(user)  # kernel time already includes idle time
        return total - value(idle), total
    try:
        with open("/proc/stat", encoding="ascii") as handle:
            fields = [int(part) for part in handle.readline().split()[1:]]
    except (OSError, ValueError):
        return None
    idle = fields[3] + (fields[4] if len(fields) > 4 else 0)
    total = sum(fields[:8])
    return total - idle, total


def cpu_load_percent() -> float | None:
    """Load since the previous call (the first call has no baseline and returns None)."""
    global _previous, _last_value, _last_time
    now = time.monotonic()
    with _lock:
        if _last_value is not None and now - _last_time < _MIN_INTERVAL_S:
            return _last_value
    ticks = _read_ticks()
    if ticks is None:
        return None
    with _lock:
        previous, _previous = _previous, ticks
        if previous is None or ticks[1] <= previous[1]:
            return _last_value
        _last_value = max(0.0, min(100.0, 100.0 * (ticks[0] - previous[0]) / (ticks[1] - previous[1])))
        _last_time = now
        return _last_value
