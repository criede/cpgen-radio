"""One memory budget for everything this process keeps in RAM only to be faster.

Two pools: "results" (finished zone-part results, coverage shares, merged repeater lists -
small, reused by neighbouring zones and by every codeplug) and "path_loss" (loaded path-loss
files of single repeaters - large, needed again only when something is really computed).
Least recently used first out, per pool. Losing an entry costs time, never a result: every
value here can be read or computed again (DECISIONS #691).

Owner: use the RAM, but do not waste it, and stay usable on a small computer. So the budget
depends on the installed memory (_TIERS) AND on what is free right now: never more than a
quarter of it, nothing at all while less than _reserve_bytes() is free. Checked on put() and,
because the GUI and the MCP server stay open for days, by a small thread that also empties
the store when nobody has used it for _IDLE_CLEAR_S.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Hashable

MIB = 1024**2
GIB = 1024**3

RESULTS: str = "results"
PATH_LOSS: str = "path_loss"
POOLS: tuple[str, ...] = (RESULTS, PATH_LOSS)

MODE_AUTO = "auto"
MODE_OFF = "off"
MODES = (MODE_AUTO, MODE_OFF)

# (installed memory up to, results, path losses). A "16 GB" machine reports a little less
# than 16 GiB, one with memory reserved for graphics much less, so the bounds lie between
# the usual sizes. Owner's choice: 8 GB in all on a 32 GB machine.
_TIERS: tuple[tuple[float, int, int], ...] = (
    (12 * GIB, 256 * MIB, 512 * MIB),
    (24 * GIB, 1 * GIB, 2 * GIB),
    (48 * GIB, 2 * GIB, 6 * GIB),
    (float("inf"), 4 * GIB, 16 * GIB),
)
# How long one look at the free memory is good for: put() is called thousands of times a zone.
_MEMORY_CHECK_INTERVAL_S = 1.0
# How often the thread looks at a store in use by nobody right now.
_WATCH_INTERVAL_S = 20.0
_IDLE_CLEAR_S = 15 * 60.0


def _physical_memory() -> tuple[int, int] | None:
    """(installed, available) bytes, without a psutil dependency; None when unknown."""
    if sys.platform == "win32":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong), ("memory_load", ctypes.c_ulong),
                ("total_phys", ctypes.c_ulonglong), ("avail_phys", ctypes.c_ulonglong),
                ("total_page", ctypes.c_ulonglong), ("avail_page", ctypes.c_ulonglong),
                ("total_virtual", ctypes.c_ulonglong), ("avail_virtual", ctypes.c_ulonglong),
                ("avail_extended_virtual", ctypes.c_ulonglong),
            ]
        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.total_phys), int(status.avail_phys)
        return None
    if sys.platform.startswith("linux"):
        # MemAvailable counts the file cache the kernel would give back; the free pages
        # sysconf() reports do not, and look like a full machine after any large file copy.
        try:
            with open("/proc/meminfo", encoding="ascii") as handle:
                fields = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in handle if ":" in line}
            return fields["MemTotal"], fields["MemAvailable"]
        except (OSError, KeyError, ValueError, IndexError):
            pass
    try:
        page = int(os.sysconf("SC_PAGE_SIZE"))
        installed = int(os.sysconf("SC_PHYS_PAGES")) * page
    except (AttributeError, OSError, ValueError):
        return None
    try:
        return installed, int(os.sysconf("SC_AVPHYS_PAGES")) * page
    except (AttributeError, OSError, ValueError):
        # macOS has no count of available pages in sysconf().
        return installed, installed // 4


def available_memory_bytes() -> int | None:
    memory = _physical_memory()
    return None if memory is None else memory[1]


def _reserve_bytes(installed: int) -> int:
    """Free memory this store never competes for: 2 GB, on a small computer an eighth of
    what it has - 8 GB machines run with less than 2 GB free all day, and would never get to
    keep anything."""
    return min(2 * GIB, installed // 8)


def pool_limits(installed: int, available: int, used: dict[str, int]) -> dict[str, int]:
    """Bytes each pool may hold. `used` (what the pools hold now) counts as free: it is this
    store's own to give back, and leaving it out would shrink the budget by filling it. When
    memory is short, the results come first: a few MB of them save more time than the path
    losses, which get what is left of the quarter."""
    if available < _reserve_bytes(installed):
        return dict.fromkeys(POOLS, 0)
    _bound, results, path_loss = next(tier for tier in _TIERS if installed <= tier[0])
    quarter = (available + sum(used.values())) // 4
    return {
        RESULTS: min(results, quarter),
        PATH_LOSS: max(0, min(path_loss, quarter - used.get(RESULTS, 0))),
    }


class MemoryStore:
    """Thread-safe. `evictable` (put()) keeps an entry that still has unsaved work: it is
    passed over until it says yes."""

    def __init__(self, memory: Callable[[], tuple[int, int] | None] = _physical_memory):
        self._memory = memory
        self._lock = threading.RLock()
        # pool -> key -> (value, bytes, evictable)
        self._entries: dict[str, OrderedDict[Hashable, tuple[Any, int, Callable[[Any], bool] | None]]] = {
            pool: OrderedDict() for pool in POOLS
        }
        self._used: dict[str, int] = dict.fromkeys(POOLS, 0)
        self._limits: dict[str, int] = dict.fromkeys(POOLS, 0)
        self._checked_at: float | None = None
        self._mode = MODE_AUTO
        self._used_at = 0.0
        self._watching = False

    def configure(self, mode: str) -> None:
        """MODE_OFF keeps nothing; anything unknown means MODE_AUTO."""
        with self._lock:
            mode = mode if mode in MODES else MODE_AUTO
            if mode != self._mode:
                self._mode = mode
                self.trim()

    @property
    def mode(self) -> str:
        return self._mode

    def get(self, pool: str, key: Hashable) -> Any:
        """The value, or None."""
        with self._lock:
            entry = self._entries[pool].get(key)
            if entry is None:
                return None
            self._entries[pool].move_to_end(key)
            self._used_at = time.monotonic()
            return entry[0]

    def put(
        self, pool: str, key: Hashable, value: Any, size: int,
        evictable: Callable[[Any], bool] | None = None,
    ) -> None:
        """Adds or replaces an entry of about `size` bytes. An entry larger than the pool is
        not kept."""
        with self._lock:
            self._discard(pool, key)
            now = time.monotonic()
            if self._checked_at is None or now - self._checked_at >= _MEMORY_CHECK_INTERVAL_S:
                self._update_limits(now)
            if size > self._limits[pool] and (evictable is None or evictable(value)):
                self._evict(pool)  # the limit may just have dropped
                return
            self._entries[pool][key] = (value, int(size), evictable)
            self._used[pool] += int(size)
            self._used_at = now
            self._evict(pool)
            if not self._watching:
                self._watching = True
                threading.Thread(target=self._watch, name="memory-store", daemon=True).start()

    def discard(self, pool: str, key: Hashable) -> None:
        with self._lock:
            self._discard(pool, key)

    def clear(self) -> None:
        """Forgets everything that has no unsaved work - after the user cleared a cache."""
        with self._lock:
            for pool in POOLS:
                self._evict(pool, limit=0)

    def trim(self) -> None:
        """Looks at the free memory now and gives back what is over the budget."""
        with self._lock:
            self._update_limits(time.monotonic())
            for pool in POOLS:
                self._evict(pool)

    def _watch(self) -> None:
        """Until the store is empty; the next put() starts a new thread."""
        while True:
            time.sleep(_WATCH_INTERVAL_S)
            with self._lock:
                if time.monotonic() - self._used_at >= _IDLE_CLEAR_S:
                    self.clear()
                else:
                    self.trim()
                if not any(self._entries.values()):
                    self._watching = False
                    return

    def usage(self) -> dict[str, tuple[int, int, int]]:
        """pool -> (entries, bytes held, bytes allowed)."""
        with self._lock:
            return {pool: (len(self._entries[pool]), self._used[pool], self._limits[pool]) for pool in POOLS}

    def _update_limits(self, now: float) -> None:
        self._checked_at = now
        memory = self._memory() if self._mode != MODE_OFF else None
        if memory is None:
            # Unknown memory: the smallest tier. Off: nothing.
            _bound, results, path_loss = _TIERS[0]
            off = self._mode == MODE_OFF
            self._limits = {RESULTS: 0 if off else results, PATH_LOSS: 0 if off else path_loss}
            return
        self._limits = pool_limits(*memory, self._used)

    def _discard(self, pool: str, key: Hashable) -> None:
        entry = self._entries[pool].pop(key, None)
        if entry is not None:
            self._used[pool] -= entry[1]

    def _evict(self, pool: str, limit: int | None = None) -> None:
        limit = self._limits[pool] if limit is None else limit
        if self._used[pool] <= limit:
            return
        for key in list(self._entries[pool]):
            value, _size, evictable = self._entries[pool][key]
            if evictable is None or evictable(value):
                self._discard(pool, key)
                if self._used[pool] <= limit:
                    return


STORE = MemoryStore()
