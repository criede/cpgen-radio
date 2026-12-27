"""Cached client for radioid.net's DMR repeater and user-ID databases.

An HTTP 429 opens one process-wide, two-hour circuit breaker. Positive cache records remain
readable, while uncached IDs temporarily resolve to no record without being negatively
cached; the first lookup after expiry therefore contacts the service again.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config import DEFAULT_CACHE_DIR, DEFAULT_MAX_CACHE_AGE_DAYS, api_request, headers_for_log
import i18n
from source_cache import is_cache_fresh, note_overdue, read_response, refresh_grace_days, write_atomic

REPEATER_API_URL = "https://radioid.net/api/dmr/repeater/"
USER_API_URL = "https://radioid.net/api/dmr/user/"  # radioid.net's per-operator DMR ID database
# The NXDN ID database: its own numbers (16 bits, MMDVMHost NXDNControl.cpp `unsigned short
# srcId`), not the DMR ID; same query and record shape, the ID in "radio_id".
NXDN_USER_API_URL = "https://radioid.net/api/nxdn/user/"
RATE_LIMIT_COOLDOWN_SECONDS = 2 * 60 * 60

# Explains what an HTTP 429 actually MEANS, not just that one happened - explicitly
# requested: "die http 429 sperre in den fehlermeldungen inhaltlich erläutern" - see
# repeaterbook._RATE_LIMIT_EXPLANATION's own docstring for the same reasoning (both this
# message and config_gui.py's "Zugänge prüfen" connectivity check ultimately just display
# str(exception)/this same text verbatim).
_RATE_LIMIT_EXPLANATION = (
    "radioid.net blockiert Anfragen vorübergehend (HTTP 429 \"Too Many Requests\" - zu "
    "viele Anfragen in kurzer Zeit von diesem Netzwerk/Konto). Das ist keine Störung von "
    "cpgen selbst - nach Ablauf der Sperre funktionieren Anfragen wieder normal."
)

_rate_limit_lock = threading.Lock()
_rate_limited_until_monotonic = 0.0


class RadioidError(RuntimeError):
    """Raised when repeater data cannot be fetched from or parsed from radioid.net."""


class RadioidRateLimited(RadioidError):
    """Internal signal that a 429 started the shared two-hour request cooldown."""


def _rate_limit_remaining_seconds() -> float:
    with _rate_limit_lock:
        return max(0.0, _rate_limited_until_monotonic - time.monotonic())


def rate_limit_remaining_seconds() -> float:
    """Seconds until new requests are allowed, or zero when the circuit is closed."""
    return _rate_limit_remaining_seconds()


def _start_rate_limit_cooldown() -> bool:
    global _rate_limited_until_monotonic
    with _rate_limit_lock:
        newly_limited = _rate_limited_until_monotonic <= time.monotonic()
        _rate_limited_until_monotonic = max(
            _rate_limited_until_monotonic,
            time.monotonic() + RATE_LIMIT_COOLDOWN_SECONDS,
        )
        return newly_limited


@dataclass
class RadioidConfig:
    """Access data and cache settings for the radioid.net DMR repeater API."""

    callsign: str = ""
    api_token: str = ""
    user_agent_override: str = ""
    cache_dir: Path = DEFAULT_CACHE_DIR / "radioid"
    max_cache_age_days: int = DEFAULT_MAX_CACHE_AGE_DAYS
    request_timeout: float = 30.0

    @classmethod
    def from_file(cls, path: str | Path) -> "RadioidConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if "cache_dir" in data:
            data["cache_dir"] = Path(data["cache_dir"])
        return cls(**data)

    def user_agent(self) -> str:
        if self.user_agent_override:
            return self.user_agent_override
        from config import default_user_agent

        return default_user_agent()


class Radioid:
    """Downloads DMR repeater lists from radioid.net with a local JSON cache."""

    def __init__(self, config: RadioidConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)

    def get_country(self, country: str, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Return all DMR repeaters for `country` as a list of dicts, refreshing the cache if stale."""
        return self._get(self._cache_path(country), {"country": country}, force_refresh)

    def get_all(self, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Return the complete, unfiltered global DMR repeater list as a list of dicts."""
        return self._get(self._cache_path("_all"), {}, force_refresh)

    def get_dmr_ids(self, callsign: str, force_refresh: bool = False) -> list[int]:
        """Return every DMR ID radioid.net's user database (not the repeater one) has
        registered to `callsign` - an operator can have more than one - sorted ascending.
        Empty list if the callsign has none registered.
        """
        records = self._get(
            self._cache_path(f"user_{callsign}"), {"callsign": callsign}, force_refresh, USER_API_URL
        )
        return sorted({int(record["id"]) for record in records if record.get("id") is not None})

    def get_nxdn_ids(self, callsign: str, force_refresh: bool = False) -> list[int]:
        """Every NXDN ID radioid.net has registered to `callsign`, sorted ascending; empty if
        none."""
        records = self._get(
            self._cache_path(f"nxdn_user_{callsign}"), {"callsign": callsign}, force_refresh, NXDN_USER_API_URL
        )
        return sorted({int(record.get("radio_id") or record["id"]) for record in records
                       if record.get("radio_id") is not None or record.get("id") is not None})

    def get_user_by_id(self, dmr_id: int, force_refresh: bool = False) -> dict[str, Any] | None:
        """Return the exact radioid.net user record for one DMR ID, if registered."""
        records = self._get(
            self._cache_path(f"user_id_{dmr_id}"), {"id": str(dmr_id)}, force_refresh, USER_API_URL
        )
        return next((record for record in records if int(record.get("id", -1)) == int(dmr_id)), None)

    def get_users_by_ids(
        self,
        dmr_ids: Sequence[int],
        progress: Callable[[int, int, int], None] | None = None,
        on_error: Callable[[int, "RadioidError"], None] | None = None,
        cancel_event: "threading.Event | None" = None,
        min_miss_interval_s: float = 0.0,
    ) -> dict[int, dict[str, Any] | None]:
        """Batch counterpart to get_user_by_id() for resolving many DMR IDs at once (cpgen.py's
        own Last Heard contact resolution can pass several thousand) - identical per-ID result,
        but determines the WHOLE batch's cache freshness from one os.scandir() of cache_dir up
        front instead of get_user_by_id()'s own path.exists()+path.stat() pair issued once per
        ID. os.scandir()'s own DirEntry.stat() is served from the directory-listing data the
        scan itself already fetched (no extra per-file stat syscall on Windows, and cached on
        POSIX too), so this turns thousands of individual filesystem round-trips - worse yet
        under Windows' real-time AV scanning of each individual file access - into one bulk
        directory read. Explicitly requested after a real ~2500-ID Last Heard sweep still felt
        slow even though nearly all of them were already same-day cache hits.

        Still resolves exactly like repeated get_user_by_id() calls otherwise: a cache hit reads
        that ID's own JSON file exactly once (unavoidable - the actual record still has to come
        from somewhere), a genuine miss falls through to get_user_by_id() itself for the real
        network fetch, keeping that call's own sequential, one-at-a-time, rate-limit-safe
        behavior (see this module's own history - up to 8 concurrent requests once tripped a
        real radioid.net 429) untouched. A miss that raises RadioidError is reported to
        `on_error(dmr_id, exc)` if given and resolves to None, matching a caller's own previous
        per-ID try/except instead of aborting the whole batch. Background use: `cancel_event`
        stops the batch as soon as it is set, `min_miss_interval_s` spaces the real network
        lookups, and an active radioid.net rate-limit cooldown ends the batch early (IDs left
        over are simply looked up by a later run; they are then missing from the result). `progress`, if given, is called
        with (completed, total, known_so_far) after every ID."""
        due = time.time() - self.config.max_cache_age_days * 86400
        cutoff = due - refresh_grace_days() * 86400
        try:
            with os.scandir(self.config.cache_dir) as entries:
                mtimes = {entry.name: entry.stat().st_mtime for entry in entries if entry.is_file()}
        except FileNotFoundError:
            mtimes = {}
        results: dict[int, dict[str, Any] | None] = {}
        total = len(dmr_ids)
        known_count = 0
        last_miss_end = 0.0
        for completed, dmr_id in enumerate(dmr_ids, start=1):
            cache_path = self._cache_path(f"user_id_{dmr_id}")
            mtime = mtimes.get(cache_path.name)
            if mtime is not None and mtime > cutoff:
                if mtime <= due:
                    note_overdue("user", dmr_id)
                record = next(
                    (r for r in self._read_cache(cache_path) if int(r.get("id", -1)) == int(dmr_id)), None
                )
            else:
                if cancel_event is not None:
                    if cancel_event.is_set() or _rate_limit_remaining_seconds() > 0:
                        break
                    if min_miss_interval_s > 0 and cancel_event.wait(
                        max(0.0, last_miss_end + min_miss_interval_s - time.monotonic())
                    ):
                        break
                try:
                    record = self.get_user_by_id(dmr_id)
                    last_miss_end = time.monotonic()
                except RadioidError as exc:
                    record = None
                    if on_error:
                        on_error(dmr_id, exc)
            results[dmr_id] = record
            if record:
                known_count += 1
            if progress:
                progress(completed, total, known_count)
        return results

    def invalidate_country(self, country: str) -> bool:
        """Deletes this country's own cache file, if any - used by
        Brandmeister.invalidate_country() to make sure both cache layers (the outer
        BrandMeister-enriched one and this inner raw radioid.net one) go stale together,
        not just the outer one. Returns whether a file actually existed to delete."""
        path = self._cache_path(country)
        if path.exists():
            path.unlink()
            return True
        return False

    def invalidate_all(self) -> int:
        """Deletes every cache file this client has ever written - per-country repeater
        lists, get_all()'s own "_all" cache, and every get_dmr_ids() per-callsign cache.
        Returns how many files were deleted."""
        count = 0
        for path in self.config.cache_dir.glob("*.json"):
            path.unlink()
            count += 1
        return count

    def _get(
        self, cache_path: Path, params: dict[str, str], force_refresh: bool, base_url: str = REPEATER_API_URL
    ) -> list[dict[str, Any]]:
        if not force_refresh and self._is_cache_fresh(cache_path):
            return self._read_cache(cache_path)
        if _rate_limit_remaining_seconds() > 0:
            return self._read_cache(cache_path) if cache_path.exists() else []
        try:
            data = self._download(params, base_url)
        except RadioidRateLimited:
            # A stale positive cache is still better than pretending a previously known ID
            # vanished. With no cache, [] makes callsign/ID resolution temporarily
            # unresolvable. Crucially, that empty fallback is never written, so the first
            # lookup after the cooldown asks radioid.net again automatically.
            return self._read_cache(cache_path) if cache_path.exists() else []
        self._write_cache(cache_path, data)
        return data

    def _cache_path(self, key: str) -> Path:
        return self.config.cache_dir / f"{_slugify(key)}.json"

    def _is_cache_fresh(self, path: Path) -> bool:
        return is_cache_fresh(path, self.config.max_cache_age_days)

    def _read_cache(self, path: Path) -> list[dict[str, Any]]:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_cache(self, path: Path, data: list[dict[str, Any]]) -> None:
        write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))

    def _download(self, params: dict[str, str], base_url: str = REPEATER_API_URL) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page = 1
        while True:
            url = f"{base_url}?{urllib.parse.urlencode({**params, 'page': page})}"
            headers = {"User-Agent": self.config.user_agent()}
            if self.config.api_token:
                headers["X-API-Token"] = self.config.api_token
            request = api_request(url, headers)
            try:
                with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                    payload = json.loads(read_response(response).decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    if _start_rate_limit_cooldown():
                        warnings.warn(
                            f"{i18n.english(_RATE_LIMIT_EXPLANATION)} No new RadioID requests "
                            "will be made for the next two hours; DMR IDs not cached yet stay "
                            "temporarily unresolvable until then."
                        )
                    raise RadioidRateLimited(
                        f"{i18n.english(_RATE_LIMIT_EXPLANATION)} No further requests will be "
                        "made to radioid.net for the next two hours."
                    ) from exc
                raise RadioidError(
                    f"Failed to fetch radioid.net data (page {page}): {exc} (sent headers: {headers_for_log(headers)})"
                ) from exc
            except urllib.error.URLError as exc:
                raise RadioidError(
                    f"Failed to fetch radioid.net data (page {page}): {exc} (sent headers: {headers_for_log(headers)})"
                ) from exc
            except json.JSONDecodeError as exc:
                raise RadioidError(
                    f"Invalid JSON from radioid.net (page {page}): {exc} (sent headers: {headers_for_log(headers)})"
                ) from exc

            page_results = payload.get("results")
            if page_results is None:
                raise RadioidError(f"Unexpected radioid.net response: {payload}")
            results.extend(page_results)

            # The page count comes from the server: a non-number or an absurd value must not
            # loop forever (DECISIONS #518).
            pages = payload.get("pages", page)
            if not isinstance(pages, int) or page >= min(pages, _MAX_PAGES):
                break
            page += 1
        return results


_MAX_PAGES = 1000


def check_connectivity(config: RadioidConfig | None = None) -> tuple[str, Any]:
    """Live reachability probe for radioid.net - used by config_gui.py's "Allgemein" tab.
    Looks up config.callsign's own registered DMR ID(s) (get_dmr_ids(), the lightest real
    query this module has - a single small user-database lookup, not a whole country's
    repeater list) rather than a made-up probe callsign, so the same request also confirms
    the configured callsign actually has something registered. Returns
    ("skipped", ...) - not an error - if no callsign is configured at all, since there's
    nothing meaningful to look up; radioid.net's own api_token is optional (works
    anonymously) so an empty token alone never causes "skipped" here."""
    resolved_config = config or _default_config()
    if not resolved_config.callsign:
        return "skipped", i18n.message("kein Rufzeichen konfiguriert")
    remaining = rate_limit_remaining_seconds()
    if remaining > 0:
        return "skipped", i18n.message(
            "{explanation} Noch {minutes} Minuten aktiv.",
            explanation=i18n.message(_RATE_LIMIT_EXPLANATION), minutes=math.ceil(remaining / 60),
        )
    client = Radioid(resolved_config)
    try:
        dmr_ids = client.get_dmr_ids(resolved_config.callsign, force_refresh=True)
    except RadioidError as exc:
        return "error", str(exc)
    if dmr_ids:
        return "ok", i18n.message(
            "DMR-ID(s) für {callsign}: {ids}", callsign=resolved_config.callsign,
            ids=", ".join(str(i) for i in dmr_ids),
        )
    return "ok", i18n.message(
        "erreichbar, aber keine DMR-ID für {callsign} registriert", callsign=resolved_config.callsign,
    )


def _default_config() -> RadioidConfig:
    from config import CpgenConfig

    return CpgenConfig.load().radioid_config()


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())
