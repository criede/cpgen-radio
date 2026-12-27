"""Country borders from Natural Earth (public domain: "No permission is needed to use
Natural Earth"), downloaded once into the cache and shared by the codeplug PDF (coarse
1:110m outlines) and the source comparison's location check (1:10m, which keeps small
islands such as Helgoland, Rügen and the East Frisian Islands - 1:50m drops some of them,
see germany_border.py).

The comparison flags a source whose coordinates lie well outside the repeater's own
country (owner, on two German repeaters a source placed in the English Channel: "das ist ja
kein Konflikt, der detektiert wird"). Missing data never invents a finding: without a
border file (offline, failed download) the check is skipped."""

from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from source_cache import read_response, write_atomic

_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_{scale}_admin_0_countries.geojson"

# A coordinate this far outside the border is a data error, not imprecision: a 6-character
# locator is ~5 km wide, a border/coastal mountain site sits a few km off a 1:10m outline,
# and a 4-character locator centre (~100 x 50 km) is the coarsest position a source gives.
# Owner's case: two German repeaters near Guernsey, hundreds of km away.
OUTSIDE_COUNTRY_KM = 30.0

_lock = threading.Lock()
_geojson_by_path: dict[Path, dict[str, Any] | None] = {}
_geometry_by_key: dict[tuple[Path, str], Any] = {}


def geojson_path(cache_dir: Path, scale: str) -> Path:
    return cache_dir / "natural-earth" / f"ne_{scale}_admin_0_countries.geojson"


def load_geojson(path: Path, scale: str) -> dict[str, Any] | None:
    """The Natural Earth countries file at `path`, downloaded first if missing. None when it
    can be neither read nor downloaded."""
    with _lock:
        if path in _geojson_by_path:
            return _geojson_by_path[path]
        data: dict[str, Any] | None = None
        if not path.is_file():
            try:
                request = urllib.request.Request(
                    _URL.format(scale=scale), headers={"User-Agent": "cpgen-radio/1.0 (country borders)"},
                )
                with urllib.request.urlopen(request, timeout=60) as response:
                    raw = read_response(response)
                json.loads(raw)
                write_atomic(path, raw)
            except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
                print(f"Natural Earth country borders unavailable: {exc}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = None
        _geojson_by_path[path] = data
        return data


def country_features(geojson: dict[str, Any], countries: set[str]) -> dict[str, dict[str, Any]]:
    """{country key: GeoJSON geometry} - matched by ISO code (repeaters.COUNTRY_INFO);
    ISO_A2_EH first, since plain ISO_A2 is "-99" for France and Norway.

    Several features can share one code: Clipperton Island is "FR" too, and as the later
    feature it replaced France - France came out ~11,000 km from Saarbrücken, the location
    check and the DOK list's country selection lost it. All parts are joined into one
    MultiPolygon."""
    from repeaters import COUNTRY_INFO

    country_by_iso = {iso: name for name, (iso, _prefix) in COUNTRY_INFO.items() if name in countries}
    result: dict[str, dict[str, Any]] = {}
    for feature in geojson.get("features") or []:
        properties = feature.get("properties") or {}
        iso = str(properties.get("ISO_A2_EH") or properties.get("ISO_A2") or "")
        country = country_by_iso.get(iso)
        geometry = feature.get("geometry")
        if country is None or not geometry:
            continue
        if country not in result:
            result[country] = geometry
            continue
        result[country] = {
            "type": "MultiPolygon",
            "coordinates": _polygons(result[country]) + _polygons(geometry),
        }
    return result


def _polygons(geometry: dict[str, Any]) -> list[Any]:
    if geometry.get("type") == "Polygon":
        return [geometry["coordinates"]]
    return list(geometry.get("coordinates") or [])


# Outlines for drawing: about 1 km of tolerance, invisible at the zoom a whole country fits.
_OUTLINE_TOLERANCE_DEG = 0.01
_OUTLINES_FILE = "outlines-10m-v1.json"
_outlines_by_path: dict[Path, dict[str, list[list[list[float]]]]] = {}


def map_outlines(cache_dir: Path) -> dict[str, list[list[list[float]]]]:
    """{country key: outer rings as [[lat, lon], ...]} of every known country, for the map.
    Empty without border data. Kept as an own small file (2 MB): parsing the 13 MB original
    holds the GIL for half a second, which the GUI would feel on every start."""
    from repeaters import COUNTRY_INFO

    path = cache_dir / "natural-earth" / _OUTLINES_FILE
    if path in _outlines_by_path:
        return _outlines_by_path[path]
    try:
        outlines = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        geojson = load_geojson(geojson_path(cache_dir, "10m"), "10m")
        if geojson is None:
            return {}
        from shapely.geometry import shape

        outlines = {}
        for country, geometry in country_features(geojson, set(COUNTRY_INFO)).items():
            simplified = shape(geometry).simplify(_OUTLINE_TOLERANCE_DEG)
            outlines[country] = [
                [[round(lat, 3), round(lon, 3)] for lon, lat, *_ in polygon.exterior.coords]
                for polygon in getattr(simplified, "geoms", [simplified]) if len(polygon.exterior.coords) > 3
            ]
        write_atomic(path, json.dumps(outlines, separators=(",", ":")).encode("utf-8"))
    _outlines_by_path[path] = outlines
    return outlines


def _geometry(country: str, cache_dir: Path) -> Any:
    path = geojson_path(cache_dir, "10m")
    key = (path, country)
    if key in _geometry_by_key:
        return _geometry_by_key[key]
    geojson = load_geojson(path, "10m")
    geometry = None
    if geojson is not None:
        from shapely.geometry import shape
        from shapely.prepared import prep

        found = country_features(geojson, {country}).get(country)
        if found is not None:
            shaped = shape(found)
            geometry = (shaped, prep(shaped))
    with _lock:
        _geometry_by_key[key] = geometry
    return geometry


def border_file_mtime(cache_dir: Path) -> float | None:
    """Part of the comparison cache's fingerprint: a result computed without borders must
    not be reused once they are there."""
    try:
        return geojson_path(cache_dir, "10m").stat().st_mtime
    except OSError:
        return None


def km_outside(country: str, latitude: float, longitude: float, cache_dir: Path) -> float | None:
    """Distance in km from the point to `country`'s territory: 0 inside, None without data
    for that country."""
    geometry = _geometry(country, cache_dir)
    if geometry is None:
        return None
    shaped, prepared = geometry
    from shapely.geometry import Point
    from shapely.ops import nearest_points

    point = Point(longitude, latitude)
    if prepared.contains(point):
        return 0.0
    from codeplug import _haversine_km

    nearest = nearest_points(shaped, point)[0]
    return _haversine_km(latitude, longitude, nearest.y, nearest.x)

