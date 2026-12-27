"""Shared cache and HTTP helpers for the repeater data sources (see repeater_sources.py).

The older clients (brandmeister.py, repeaterbook.py, repeatermapde.py) each carried their own
copy of the cache-status computation; it lives here once now. The newer single-file sources
(oevsv.py, uska.py, df6ax.py, echolink.py, fmfunknetz.py) also share the download and the
locked, atomic cache write - they differ only in URL, parsing and conversion.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cache_lock import cross_process_file_lock
from config import DEFAULT_CACHE_DIR, api_request, headers_for_log

# GUI, CLI and the background planner can fetch the same source at once; a download takes
# seconds, so waiting a minute for the other writer is plenty.
_LOCK_TIMEOUT_S = 60.0
_LOCK_STALE_AFTER_S = 300.0


# Every download is read through read_response(): a hostile or broken server must not fill
# memory or disk, nor hold a run forever by sending a byte every few seconds (the socket
# timeout restarts with each byte). The largest real download is a Copernicus DEM tile
# (~40 MB) or the Natural Earth borders (~13 MB); API answers are far smaller.
MAX_RESPONSE_BYTES = 200 * 1024 * 1024
RESPONSE_DEADLINE_S = 600.0
_CHUNK_BYTES = 256 * 1024
# An error page is only read for its message.
MAX_ERROR_BODY_BYTES = 64 * 1024
_MAX_ERROR_TEXT = 1000


def read_response(
    response: Any, max_bytes: int = MAX_RESPONSE_BYTES, deadline_s: float = RESPONSE_DEADLINE_S,
) -> bytes:
    """The body of an open urllib response (or HTTPError), at most `max_bytes`, read
    within `deadline_s` in all - OSError past either, so every caller's existing
    network-error handling applies."""
    length = response.headers.get("Content-Length") if getattr(response, "headers", None) else None
    if length and length.isdigit() and int(length) > max_bytes:
        raise OSError(f"response too large: {length} bytes (limit {max_bytes})")
    deadline = time.monotonic() + deadline_s
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = response.read(_CHUNK_BYTES)
        if not chunk:
            return b"".join(chunks)
        size += len(chunk)
        if size > max_bytes:
            raise OSError(f"response too large: over {max_bytes} bytes")
        if time.monotonic() > deadline:
            raise TimeoutError(f"response not complete after {deadline_s:.0f} s")
        chunks.append(chunk)


def error_text(error: Any) -> str:
    """An HTTP error page's text for a log message: bounded, one line, and without angle
    brackets - the message also reaches GUI tooltips and message boxes, which Qt renders
    as rich text when it looks like HTML (an error page usually is)."""
    try:
        text = read_response(error, MAX_ERROR_BODY_BYTES, 30.0).decode("utf-8", errors="replace")
    except OSError:
        return ""
    text = " ".join(text.split()).replace("<", "\u2039").replace(">", "\u203a")
    return text if len(text) <= _MAX_ERROR_TEXT else text[:_MAX_ERROR_TEXT] + " …"


def write_atomic(path: Path, data: bytes) -> None:
    """Write `data` to `path` via a temporary file and os.replace(): a crash or a full disk
    leaves the old file or the new one, never a truncated cache that a later run reads. The
    temporary name carries the thread too: worker threads of one process write the same
    cache file (a zone's coverage shares).

    On Windows os.replace() fails with PermissionError while another process has the target
    open (Python opens files without FILE_SHARE_DELETE): two GUIs, or the GUI and the CLI,
    reading and writing the same cache. Seen in the screenshot tour, whose two language
    processes share one cache - the map showed "PermissionError: [WinError 5]". The reader
    holds the file for milliseconds, so the replace is tried again for up to
    REPLACE_RETRY_S before the error is raised."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_bytes(data)
        deadline = time.monotonic() + REPLACE_RETRY_S
        delay = 0.01
        while True:
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(delay)
                delay = min(delay * 2, 0.2)
    finally:
        temporary.unlink(missing_ok=True)


REPLACE_RETRY_S = 3.0


class SourceFetchError(RuntimeError):
    """A source could not be downloaded or parsed. build_country_repeaters() warns and goes
    on without that source, like it always did for RepeaterBook/repeatermap.de."""


# Owner request: files downloaded together (every country of one generation run) must not
# all expire on the same day and then have to be fetched again at once - RepeaterBook allows
# only a few regions per day. Each download refreshes up to this much earlier than its
# maximum age; a quarter of the maximum age for short-lived caches.
REFRESH_SPREAD_MAX_DAYS = 7.0


# Owner: a build must not wait minutes for Last Heard and RadioID when the background fetches
# them anyway (window opened in the morning, first build before the background was through).
# A week: heard stations change slowly, and 90 days of snapshots are merged regardless.
BACKGROUND_REFRESH_GRACE_DAYS = 7
_background_refreshes = False


def set_background_refresh(active: bool) -> None:
    """Whether a background planner keeps this process's BrandMeister/radioid.net caches
    current. Set only by radiohorizon_background in the GUI process: the planner's own process,
    the command line and the MCP server keep the default and query what is due themselves."""
    global _background_refreshes
    _background_refreshes = active


def refresh_grace_days() -> int:
    """How many days past its due date Last Heard, static talkgroup and DMR ID data is still
    used instead of queried live."""
    return BACKGROUND_REFRESH_GRACE_DAYS if _background_refreshes else 0


# What builds in this process used although it was due: (kind, value) -> day, in order of use.
_overdue: dict[tuple[str, int], str] = {}
_overdue_lock = threading.Lock()


def note_overdue(kind: str, value: int) -> None:
    """A build used this entry past its due date (refresh_grace_days()). `kind`: "ContextID" or
    "DestinationID" (Last Heard), "static" (a repeater's talkgroups), "user" (a DMR ID)."""
    with _overdue_lock:
        _overdue.setdefault((kind, int(value)), time.strftime("%Y-%m-%d"))


def overdue_today() -> list[tuple[str, int]]:
    """Today's noted entries, for the planner to fetch first. Only today's: a window left open
    for days must not keep asking for repeaters no codeplug uses any more."""
    today = time.strftime("%Y-%m-%d")
    with _overdue_lock:
        for key in [key for key, day in _overdue.items() if day != today]:
            del _overdue[key]
        return list(_overdue)


def refresh_age_days(path: Path, mtime: float, max_age_days: float) -> float:
    """Age at which this download of `path` is refreshed: `max_age_days` minus a random part
    of the spread window. Random per download but derived from the file name and mtime, so
    every check (and every process) agrees until the next download rewrites the file -
    a fresh random draw per check would flip the same file between fresh and stale. Never
    later than `max_age_days`, so a hard retention limit (RepeaterBook) still holds."""
    window = min(REFRESH_SPREAD_MAX_DAYS, max_age_days / 4)
    digest = hashlib.sha256(f"{path.name}|{mtime!r}".encode("utf-8")).digest()
    return max_age_days - window * (int.from_bytes(digest[:8], "big") / 2**64)


def is_cache_fresh(path: Path, max_age_days: float) -> bool:
    """Whether `path` exists and is younger than its spread refresh age (refresh_age_days())."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return False
    return (time.time() - mtime) / 86400 < refresh_age_days(path, mtime, max_age_days)


def cache_file_status(path: Path, max_age_days: float) -> dict[str, Any]:
    """{"exists", "age_days", "max_age_days", "remaining_days", "expired"} for one cache
    file - "age_days"/"remaining_days"/"expired" are None when "exists" is False.
    "remaining_days" counts to this download's spread refresh age (refresh_age_days())."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {"exists": False, "age_days": None, "max_age_days": max_age_days, "remaining_days": None, "expired": None}
    age_days = (time.time() - mtime) / 86400
    remaining_days = refresh_age_days(path, mtime, max_age_days) - age_days
    return {
        "exists": True, "age_days": age_days, "max_age_days": max_age_days,
        "remaining_days": remaining_days, "expired": remaining_days <= 0,
    }


def http_get(
    url: str, user_agent: str, timeout: float, label: str, extra_headers: dict[str, str] | None = None,
) -> bytes:
    """GET `url`; every failure becomes SourceFetchError naming the source and the headers
    sent (credentials masked)."""
    headers = {"User-Agent": user_agent, **(extra_headers or {})}
    request = api_request(url, headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return read_response(response)
    except urllib.error.HTTPError as exc:
        raise SourceFetchError(
            f"{label}: HTTP {exc.code} for {url} (sent headers: {headers_for_log(headers)})"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SourceFetchError(f"{label}: {url} not reachable: {exc}") from exc


@dataclass
class SourceConfig:
    """Settings of one keyless single-file source. `max_cache_age_hours` is per source: the
    national lists change rarely, the "online now" dashboards often."""

    cache_dir: Path = DEFAULT_CACHE_DIR
    max_cache_age_hours: float = 24.0
    request_timeout: float = 30.0
    user_agent_override: str = ""
    # Only for a keyed source (OpenRepeater); RepeaterSource.has_token() reads it.
    api_token: str = ""

    def user_agent(self) -> str:
        if self.user_agent_override:
            return self.user_agent_override
        from config import default_user_agent

        return default_user_agent()


# After a failed download (HTTP 429 from Open Repeater, a site down) the source is not asked
# again for this long: every run retried, was refused again, and each refusal also cost the
# stored merged country list (repeaters.cached_country_repeaters()). DECISIONS #572.
RETRY_AFTER_FAILURE_S = 6 * 3600


class JsonFileCache:
    """One JSON cache file: fresh check, read, locked atomic write, status, invalidate.
    A failed download leaves a "<file>.failed" marker; until RETRY_AFTER_FAILURE_S has passed
    the cache counts as fresh (a stale file is used, a missing one stays missing) and no
    download is tried - unless forced."""

    def __init__(self, path: Path, max_age_hours: float, retry_after_failure_s: float = RETRY_AFTER_FAILURE_S):
        self.path = path
        self.max_age_hours = max_age_hours
        self.retry_after_failure_s = retry_after_failure_s

    def _failure_marker(self) -> Path:
        return self.path.with_name(self.path.name + ".failed")

    def retry_after(self) -> float | None:
        """Time of the next allowed download after a recent failure, else None."""
        try:
            until = self._failure_marker().stat().st_mtime + self.retry_after_failure_s
        except OSError:
            return None
        return until if until > time.time() else None

    def is_fresh(self) -> bool:
        if self.retry_after() is not None and self.path.exists():
            return True
        return is_cache_fresh(self.path, self.max_age_hours / 24)

    def read(self) -> Any:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def write(self, data: Any) -> None:
        with cross_process_file_lock(self.path, stale_after_s=_LOCK_STALE_AFTER_S, timeout_s=_LOCK_TIMEOUT_S):
            write_atomic(self.path, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def mtime(self) -> float | None:
        try:
            return self.path.stat().st_mtime
        except OSError:
            return None

    def status(self) -> dict[str, Any]:
        status = cache_file_status(self.path, self.max_age_hours / 24)
        retry_after = self.retry_after()
        if retry_after is not None:
            status["retry_after"] = retry_after
            status["expired"] = False
        return status

    def invalidate(self) -> bool:
        self._failure_marker().unlink(missing_ok=True)
        if self.path.exists():
            self.path.unlink()
            return True
        return False

    def get(self, download, force_refresh: bool = False) -> Any:
        """The cached data, or `download()` written to the cache when missing, stale or
        forced. A failed download falls back to a stale cache - an outdated list is better
        than none - unless forced (an explicit refresh must report its failure)."""
        if not force_refresh and self.is_fresh():
            return self.read()
        retry_after = None if force_refresh else self.retry_after()
        if retry_after is not None:
            raise SourceFetchError(
                f"{self.path.name}: last download failed; next try after "
                f"{time.strftime('%H:%M', time.localtime(retry_after))}."
            )
        try:
            data = download()
        except SourceFetchError:
            try:
                write_atomic(self._failure_marker(), b"")
            except OSError:
                pass
            if self.path.exists() and not force_refresh:
                return self.read()
            raise
        self.write(data)
        self._failure_marker().unlink(missing_ok=True)
        return data
