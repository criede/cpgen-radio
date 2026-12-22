"""Client for geoapi.world's place-search endpoint: resolves a place name into (latitude,
longitude), cached locally. Lets a geo_zones "points" entry (see codeplug.py's own
GeoZoneSpec/module docstring) be given as a plain place-name string instead of a literal
[latitude, longitude] pair - see cpgen.py's _resolve_geo_zones(), which does that
resolution before Codeplug.generate_zones() ever runs, so codeplug.py itself never depends
on this (or any other) live API client.

geoapi.world (https://geoapi.world) is a free, GeoNames-based place-search API - no API key
required for normal use, though an optional one is supported (for higher rate limits).
Verified live: GET https://geoapi.world/api/search.php?q=Bayreuth&limit=1 returns
{"results": [{"lat": 49.94782, "lon": 11.57893, ...}]}; a query with no match returns
{"results": []} - both handled below.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config import DEFAULT_CACHE_DIR, headers_for_log
import i18n
from source_cache import read_response, error_text, write_atomic

SEARCH_API_URL = "https://geoapi.world/api/search.php"


class GeoApiWorldError(RuntimeError):
    """Raised when a place name can't be resolved due to a request/API-level error (network
    failure, invalid JSON, ...) - not simply "no match found", which GeoApiWorld.geocode()
    reports by returning None instead."""


@dataclass
class GeoApiWorldConfig:
    """Access data and cache settings for geoapi.world's place-search API."""

    api_key: str = ""  # optional - see the module docstring
    callsign: str = ""
    user_agent_override: str = ""
    cache_dir: Path = DEFAULT_CACHE_DIR / "geoapiworld"
    max_cache_age_days: int = 90
    request_timeout: float = 30.0

    def user_agent(self) -> str:
        if self.user_agent_override:
            return self.user_agent_override
        from config import default_user_agent

        return default_user_agent()


class GeoApiWorld:
    """Resolves a place name to (latitude, longitude) via geoapi.world's place-search API
    (the single most-populous match, per that API's own "sorted by population" ordering),
    with a local cache per queried name - including a "not found" result, so an
    unresolvable name isn't re-queried on every run."""

    def __init__(self, config: GeoApiWorldConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)

    def geocode(self, place_name: str, force_refresh: bool = False) -> tuple[float, float] | None:
        """Return (latitude, longitude) for `place_name`, or None if geoapi.world has no
        match for it."""
        cache_path = self._cache_path(place_name)
        if not force_refresh and self._is_cache_fresh(cache_path):
            cached = self._read_cache(cache_path)
            return (cached[0], cached[1]) if cached is not None else None

        coordinates = self._download(place_name)
        self._write_cache(cache_path, list(coordinates) if coordinates is not None else None)
        return coordinates

    def geocode_in_country(
        self, place_name: str, country_code: str, force_refresh: bool = False,
    ) -> tuple[float, float] | None:
        """Like geocode(), but only accepts a match inside `country_code` (ISO 3166-1
        alpha-2) - the API ignores a country in the query text and returns the most populous
        match worldwide ("Springfield" -> USA), so several candidates are requested and the
        first one in that country wins. Cached separately per (place, country)."""
        code = country_code.strip().upper()
        cache_path = self._cache_path(f"{place_name}__{code}")
        if not force_refresh and self._is_cache_fresh(cache_path):
            cached = self._read_cache(cache_path)
            return (cached[0], cached[1]) if cached is not None else None
        coordinates = self._download(place_name, limit=50, country_code=code)
        self._write_cache(cache_path, list(coordinates) if coordinates is not None else None)
        return coordinates

    def _download(
        self, place_name: str, limit: int = 1, country_code: str | None = None,
    ) -> tuple[float, float] | None:
        params = {"q": place_name, "limit": limit}
        if self.config.api_key:
            params["key"] = self.config.api_key
        url = f"{SEARCH_API_URL}?{urllib.parse.urlencode(params)}"
        headers = {"User-Agent": self.config.user_agent()}
        # geoapi.world takes its (optional) api_key as a "key" query parameter, not a
        # header - included here too so an error message shows everything that identified
        # this request, not just the headers.
        sent = {**headers, "query_params": headers_for_log(params)}  # masks "key"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                payload = json.loads(read_response(response).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = error_text(exc)
            raise GeoApiWorldError(
                f"Failed to geocode {place_name!r}: HTTP {exc.code}: {body} (gesendet: {sent})"
            ) from exc
        except urllib.error.URLError as exc:
            raise GeoApiWorldError(f"Failed to geocode {place_name!r}: {exc} (gesendet: {sent})") from exc
        except json.JSONDecodeError as exc:
            raise GeoApiWorldError(
                f"Invalid JSON from geoapi.world for {place_name!r}: {exc} (gesendet: {sent})"
            ) from exc

        results = payload.get("results") if isinstance(payload, dict) else None
        results = [r for r in results if isinstance(r, dict)] if isinstance(results, list) else []
        if country_code is not None:
            results = [r for r in results if str(r.get("country_code", "")).upper() == country_code]
        for result in results:
            coordinates = _coordinates(result.get("lat"), result.get("lon"))
            if coordinates is not None:
                return coordinates
        return None

    def _cache_path(self, place_name: str) -> Path:
        return self.config.cache_dir / f"{_slugify(place_name)}.json"

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        age_seconds = time.time() - path.stat().st_mtime
        return age_seconds < self.config.max_cache_age_days * 86400

    def _read_cache(self, path: Path) -> list[float] | None:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(cached, list) and len(cached) == 2:
            coordinates = _coordinates(cached[0], cached[1])
            return list(coordinates) if coordinates is not None else None
        return None

    def _write_cache(self, path: Path, data: list[float] | None) -> None:
        write_atomic(path, json.dumps(data).encode("utf-8"))


# A well-known, verified-live place name (see the module docstring's own example query) -
# used only by check_connectivity() (config_gui.py's "Allgemein" tab), never real generation.
CONNECTIVITY_CHECK_PLACE = "Bayreuth"


def check_connectivity(config: GeoApiWorldConfig | None = None) -> tuple[str, Any]:
    """Live reachability probe for geoapi.world - geocodes CONNECTIVITY_CHECK_PLACE (a
    single, already-lightweight query - see geocode()) rather than a whole country's worth
    of data. No api_key is required for normal use (see the module docstring), so this
    never returns "skipped" - only ("ok" | "error", message)."""
    client = GeoApiWorld(config)
    try:
        coordinates = client.geocode(CONNECTIVITY_CHECK_PLACE, force_refresh=True)
    except GeoApiWorldError as exc:
        return "error", str(exc)
    if coordinates is None:
        return "error", i18n.message(
            "kein Treffer für {place!r} - unerwartet für einen bekannten Ort", place=CONNECTIVITY_CHECK_PLACE,
        )
    return "ok", f"{CONNECTIVITY_CHECK_PLACE}: {coordinates[0]:.4f}, {coordinates[1]:.4f}"


def _default_config() -> GeoApiWorldConfig:
    from config import CpgenConfig

    return CpgenConfig.load().geoapi_world_config()


def _coordinates(lat: Any, lon: Any) -> tuple[float, float] | None:
    """A result's position, None unless both are finite numbers on the globe - the answer
    is untrusted (DECISIONS #518)."""
    try:
        latitude, longitude = float(lat), float(lon)
    except (TypeError, ValueError, OverflowError):
        return None
    if not (math.isfinite(latitude) and math.isfinite(longitude)
            and -90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return latitude, longitude


# A place name comes from source data; a long one must not become an overlong file name.
_MAX_SLUG_LENGTH = 80


def _slugify(value: str) -> str:
    slug = "".join(c if c.isalnum() else "_" for c in value.strip().lower())
    if len(slug) <= _MAX_SLUG_LENGTH:
        return slug
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"{slug[:_MAX_SLUG_LENGTH - 17]}_{digest}"
