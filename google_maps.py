"""Client for the Google Maps Geocoding API: resolves a place name into (latitude,
longitude), cached locally. Lets a geo_zones "points" entry (see codeplug.py's own
GeoZoneSpec/module docstring) be given as a plain place-name string instead of a literal
[latitude, longitude] pair - see cpgen.py's _resolve_geo_zones(), which does that
resolution before Codeplug.generate_zones() ever runs, so codeplug.py itself never depends
on this (or any other) live API client.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

GEOCODE_API_URL = "https://maps.googleapis.com/maps/api/geocode/json"


class GoogleMapsError(RuntimeError):
    """Raised when a place name can't be resolved due to a request/API-level error (missing
    API key, network failure, a quota/permission rejection, ...) - not simply "no match
    found", which GoogleMaps.geocode() reports by returning None instead."""


@dataclass
class GoogleMapsConfig:
    """Access data and cache settings for the Google Maps Geocoding API."""

    api_key: str = ""
    cache_dir: Path = Path.home() / ".cache" / "cpgen" / "googlemaps"
    max_cache_age_days: int = 90
    request_timeout: float = 30.0


class GoogleMaps:
    """Resolves a place name to (latitude, longitude) via the Google Maps Geocoding API,
    with a local cache per queried name - including a "not found" result, so an
    unresolvable name isn't re-queried (and re-billed) on every run."""

    def __init__(self, config: GoogleMapsConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)

    def geocode(self, place_name: str, force_refresh: bool = False) -> tuple[float, float] | None:
        """Return (latitude, longitude) for `place_name`, or None if Google Maps has no
        match for it. Raises GoogleMapsError for a request/API-level failure - including a
        missing API key, checked only here (on a cache miss), so geocode() is free to call
        when every point in a codeplug's geo_zones is already a coordinate pair."""
        cache_path = self._cache_path(place_name)
        if not force_refresh and self._is_cache_fresh(cache_path):
            cached = self._read_cache(cache_path)
            return (cached[0], cached[1]) if cached is not None else None

        coordinates = self._download(place_name)
        self._write_cache(cache_path, list(coordinates) if coordinates is not None else None)
        return coordinates

    def _download(self, place_name: str) -> tuple[float, float] | None:
        if not self.config.api_key:
            raise GoogleMapsError(
                "No Google Maps API key configured - set 'google_maps: {api_key: ...}' in "
                "cpgen-config.yaml. Get one at https://console.cloud.google.com/google/maps-apis/credentials "
                "(the Geocoding API must be enabled for the project)."
            )
        url = f"{GEOCODE_API_URL}?{urllib.parse.urlencode({'address': place_name, 'key': self.config.api_key})}"
        request = urllib.request.Request(url)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise GoogleMapsError(f"Failed to geocode {place_name!r}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise GoogleMapsError(f"Invalid JSON from Google Maps geocoding {place_name!r}: {exc}") from exc

        status = payload.get("status")
        if status == "ZERO_RESULTS":
            return None
        if status != "OK":
            raise GoogleMapsError(
                f"Google Maps geocoding rejected {place_name!r}: {status} - {payload.get('error_message', '')}"
            )
        location = payload["results"][0]["geometry"]["location"]
        return float(location["lat"]), float(location["lng"])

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


def _default_config() -> GoogleMapsConfig:
    from config import CpgenConfig

    return CpgenConfig.load().google_maps_config()


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())
