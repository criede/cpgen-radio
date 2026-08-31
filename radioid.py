"""Client for radioid.net's DMR repeater database: fetches and caches repeater lists."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config import DEFAULT_CACHE_DIR

REPEATER_API_URL = "https://radioid.net/api/dmr/repeater/"
USER_API_URL = "https://radioid.net/api/dmr/user/"  # radioid.net's per-operator DMR ID database


class RadioidError(RuntimeError):
    """Raised when repeater data cannot be fetched from or parsed from radioid.net."""


@dataclass
class RadioidConfig:
    """Access data and cache settings for the radioid.net DMR repeater API."""

    callsign: str = ""
    api_token: str = ""
    user_agent_override: str = ""
    cache_dir: Path = DEFAULT_CACHE_DIR / "radioid"
    max_cache_age_days: int = 90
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

    def get_user_by_id(self, dmr_id: int, force_refresh: bool = False) -> dict[str, Any] | None:
        """Return the exact radioid.net user record for one DMR ID, if registered."""
        records = self._get(
            self._cache_path(f"user_id_{dmr_id}"), {"id": str(dmr_id)}, force_refresh, USER_API_URL
        )
        return next((record for record in records if int(record.get("id", -1)) == int(dmr_id)), None)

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
        data = self._download(params, base_url)
        self._write_cache(cache_path, data)
        return data

    def _cache_path(self, key: str) -> Path:
        return self.config.cache_dir / f"{_slugify(key)}.json"

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        age_seconds = time.time() - path.stat().st_mtime
        return age_seconds < self.config.max_cache_age_days * 86400

    def _read_cache(self, path: Path) -> list[dict[str, Any]]:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_cache(self, path: Path, data: list[dict[str, Any]]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _download(self, params: dict[str, str], base_url: str = REPEATER_API_URL) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page = 1
        while True:
            url = f"{base_url}?{urllib.parse.urlencode({**params, 'page': page})}"
            headers = {"User-Agent": self.config.user_agent()}
            if self.config.api_token:
                headers["X-API-Token"] = self.config.api_token
            request = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
            except (urllib.error.URLError, urllib.error.HTTPError) as exc:
                raise RadioidError(
                    f"Failed to fetch radioid.net data (page {page}): {exc} (gesendete Header: {headers})"
                ) from exc
            except json.JSONDecodeError as exc:
                raise RadioidError(
                    f"Invalid JSON from radioid.net (page {page}): {exc} (gesendete Header: {headers})"
                ) from exc

            page_results = payload.get("results")
            if page_results is None:
                raise RadioidError(f"Unexpected radioid.net response: {payload}")
            results.extend(page_results)

            if page >= payload.get("pages", page):
                break
            page += 1
        return results


def check_connectivity(config: RadioidConfig | None = None) -> tuple[str, str]:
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
        return "skipped", "kein Rufzeichen konfiguriert"
    client = Radioid(resolved_config)
    try:
        dmr_ids = client.get_dmr_ids(resolved_config.callsign, force_refresh=True)
    except RadioidError as exc:
        return "error", str(exc)
    if dmr_ids:
        return "ok", f"DMR-ID(s) für {resolved_config.callsign}: {', '.join(str(i) for i in dmr_ids)}"
    return "ok", f"erreichbar, aber keine DMR-ID für {resolved_config.callsign} registriert"


def _default_config() -> RadioidConfig:
    from config import CpgenConfig

    return CpgenConfig.load().radioid_config()


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())
