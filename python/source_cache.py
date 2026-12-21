"""Shared cache and HTTP helpers for the repeater data sources (see repeater_sources.py).

The older clients (brandmeister.py, repeaterbook.py, repeatermapde.py) each carried their own
copy of the cache-status computation; it lives here once now. The newer single-file sources
(oevsv.py, uska.py, df6ax.py, echolink.py, fmfunknetz.py) also share the download and the
locked, atomic cache write - they differ only in URL, parsing and conversion.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cache_lock import cross_process_file_lock
from config import DEFAULT_CACHE_DIR, headers_for_log

# GUI, CLI and the background planner can fetch the same source at once; a download takes
# seconds, so waiting a minute for the other writer is plenty.
_LOCK_TIMEOUT_S = 60.0
_LOCK_STALE_AFTER_S = 300.0


class SourceFetchError(RuntimeError):
    """A source could not be downloaded or parsed. build_country_repeaters() warns and goes
    on without that source, like it always did for RepeaterBook/repeatermap.de."""


def cache_file_status(path: Path, max_age_days: float) -> dict[str, Any]:
    """{"exists", "age_days", "max_age_days", "remaining_days", "expired"} for one cache
    file - "age_days"/"remaining_days"/"expired" are None when "exists" is False."""
    if not path.exists():
        return {"exists": False, "age_days": None, "max_age_days": max_age_days, "remaining_days": None, "expired": None}
    age_days = (time.time() - path.stat().st_mtime) / 86400
    remaining_days = max_age_days - age_days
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
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise SourceFetchError(
            f"{label}: HTTP {exc.code} für {url} (gesendete Header: {headers_for_log(headers)})"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SourceFetchError(f"{label}: {url} nicht erreichbar: {exc}") from exc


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


class JsonFileCache:
    """One JSON cache file: fresh check, read, locked atomic write, status, invalidate."""

    def __init__(self, path: Path, max_age_hours: float):
        self.path = path
        self.max_age_hours = max_age_hours

    def is_fresh(self) -> bool:
        try:
            age_s = time.time() - self.path.stat().st_mtime
        except OSError:
            return False
        return age_s < self.max_age_hours * 3600

    def read(self) -> Any:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def write(self, data: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        with cross_process_file_lock(self.path, stale_after_s=_LOCK_STALE_AFTER_S, timeout_s=_LOCK_TIMEOUT_S):
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, self.path)

    def mtime(self) -> float | None:
        try:
            return self.path.stat().st_mtime
        except OSError:
            return None

    def status(self) -> dict[str, Any]:
        return cache_file_status(self.path, self.max_age_hours / 24)

    def invalidate(self) -> bool:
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
        try:
            data = download()
        except SourceFetchError:
            if self.path.exists() and not force_refresh:
                return self.read()
            raise
        self.write(data)
        return data
