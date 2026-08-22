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

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

SEARCH_API_URL = "https://geoapi.world/api/search.php"


class GeoApiWorldError(RuntimeError):
    """Raised when a place name can't be resolved due to a request/API-level error (network
    failure, invalid JSON, ...) - not simply "no match found", which GeoApiWorld.geocode()
    reports by returning None instead."""


@dataclass
class GeoApiWorldConfig:
    """Access data and cache settings for geoapi.world's place-search API."""

    api_key: str = ""  # optional - see the module docstring
    cache_dir: Path = Path.home() / ".cache" / "cpgen" / "geoapiworld"
    max_cache_age_days: int = 90
    request_timeout: float = 30.0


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

    def _download(self, place_name: str) -> tuple[float, float] | None:
        params = {"q": place_name, "limit": 1}
        if self.config.api_key:
            params["key"] = self.config.api_key
        url = f"{SEARCH_API_URL}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(url)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise GeoApiWorldError(f"Failed to geocode {place_name!r}: HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise GeoApiWorldError(f"Failed to geocode {place_name!r}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise GeoApiWorldError(f"Invalid JSON from geoapi.world for {place_name!r}: {exc}") from exc

        results = payload.get("results") or []
        if not results:
            return None
        first = results[0]
        return float(first["lat"]), float(first["lon"])

    def _cache_path(self, place_name: str) -> Path:
        return self.config.cache_dir / f"{_slugify(place_name)}.json"

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        age_seconds = time.time() - path.stat().st_mtime
        return age_seconds < self.config.max_cache_age_days * 86400

    def _read_cache(self, path: Path) -> list[float] | None:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_cache(self, path: Path, data: list[float] | None) -> None:
        path.write_text(json.dumps(data), encoding="utf-8")


def _default_config() -> GeoApiWorldConfig:
    from config import CpgenConfig

    return CpgenConfig.load().geoapi_world_config()


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())
