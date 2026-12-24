"""Small cross-process lock used by filesystem caches shared by Python and Rust."""

from __future__ import annotations

import contextlib
import os
import time
from pathlib import Path
from typing import Iterator


@contextlib.contextmanager
def cross_process_file_lock(
    target_path: Path,
    *,
    stale_after_s: float,
    timeout_s: float,
    poll_interval_s: float = 0.05,
) -> Iterator[None]:
    """Lock ``target_path`` via exclusive creation of ``<target_path>.lock``.

    The lock is filesystem-backed because thread locks cannot coordinate separate GUI,
    CLI, and Rust prewarm processes. A stale lock left by a crashed process is removed;
    each caller chooses timeouts appropriate to its operation.
    """
    if stale_after_s <= 0 or timeout_s <= 0 or poll_interval_s <= 0:
        raise ValueError("cache lock intervals must be positive")
    lock_path = Path(f"{target_path}.lock")
    # The lock comes before the cache file, so its directory may not exist yet: a fresh
    # install (MSI, first generation) failed with FileNotFoundError on df6ax.json.lock.
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_s
    fd: int | None = None
    while fd is None:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age_s = time.time() - lock_path.stat().st_mtime
            except OSError:
                continue
            if age_s > stale_after_s:
                lock_path.unlink(missing_ok=True)
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for cross-process cache lock {lock_path}")
            time.sleep(poll_interval_s)
    try:
        os.close(fd)
        yield
    finally:
        lock_path.unlink(missing_ok=True)
