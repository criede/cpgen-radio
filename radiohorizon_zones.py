"""Terrain-aware repeater selection for geographic and OV Voronoi zones.

Zone membership itself remains geometric. Repeaters outside that geometry are optional
radio-coverage additions evaluated against a deterministic one-kilometre support grid.
The calculation is deliberately separate from the GUI so codeplug previews and other
callers can use exactly the same cache and acceptance rule.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

import radiohorizon

ALGORITHM_VERSION = 4
GRID_SPACING_M = 1_000.0
DEFAULT_MIN_DIRECTION_QUALITY_PERCENT = 50.0
DEFAULT_MIN_COVERED_SUPPORT_PERCENT = 10.0
MAX_CANDIDATE_DISTANCE_KM = 350.0
# Bumped when the SELECTION logic itself changes (horizon prefilter, break conditions, the
# cache's own stored shape, ...) in a way that could change which repeaters end up
# accepted/rejected without necessarily changing ALGORITHM_VERSION's terrain/path-loss
# model - kept separate so such a change doesn't also needlessly discard the far more
# expensive per-repeater terrain cache.
ZONE_RESULT_CACHE_VERSION = 1
# Long-running loops report progress on a wall-clock cadence, not a fixed step count - a
# step count silently drifts back into a multi-minute silent stretch the moment a workload
# is bigger or slower than whoever picked that number expected (this is exactly how the
# legacy path-loss cache cleanup went unnoticed for 222,590 files - see PROGRESS_REPORT_INTERVAL_S
# call sites below and AGENTS.md's own "Hard rules" on this).
PROGRESS_REPORT_INTERVAL_S = 7.0

ProgressCallback = Callable[[str], None]


def _coverage_worker_count(candidate_count: int) -> int:
    """Leave one logical CPU free and cap concurrent DEM profiles to bounded memory use."""
    cpu_count = os.cpu_count() or 1
    return min(candidate_count, 8, max(1, cpu_count - 1))


class _SynchronizedElevationSource:
    """Serialize access to an elevation source whose decoded-tile LRU is mutable."""

    def __init__(self, source: radiohorizon.ElevationSource):
        self._source = source
        self._lock = threading.RLock()

    def elevation(self, lat: float, lon: float, force_refresh: bool = False) -> float | None:
        with self._lock:
            return self._source.elevation(lat, lon, force_refresh=force_refresh)

    def elevation_profile(self, points: Sequence[tuple[float, float]]) -> list[float | None]:
        batch = getattr(self._source, "elevation_profile", None)
        with self._lock:
            if batch is not None:
                return batch(points)
            return [self._source.elevation(lat, lon) for lat, lon in points]


def _time_gated(interval_s: float = PROGRESS_REPORT_INTERVAL_S) -> Callable[[], bool]:
    """Returns a `due() -> bool` closure: True at most once per `interval_s` wall-clock
    seconds, starting the clock from when THIS is called (so the first "due" doesn't fire
    immediately at loop iteration 1). Use to throttle a report() call inside a loop by
    elapsed time instead of a fixed step count - see AGENTS.md's "Hard rules" on why a step
    count alone isn't enough."""
    last = [time.monotonic()]

    def due() -> bool:
        now = time.monotonic()
        if now - last[0] < interval_s:
            return False
        last[0] = now
        return True

    return due


@dataclass(frozen=True)
class ZoneRepeaterResult:
    repeaters: tuple[object, ...]
    inside_count: int
    outside_candidate_count: int
    accepted_outside_count: int
    support_point_count: int
    cache_hit: bool
    cached_link_count: int = 0
    calculated_link_count: int = 0
    assumed_unreachable_link_count: int = 0
    inside_repeaters: tuple[object, ...] = ()
    accepted_outside_repeaters: tuple[object, ...] = ()
    rejected_outside_repeaters: tuple[object, ...] = ()


@dataclass(frozen=True)
class ZoneCoverageAssumptions:
    repeater_station: radiohorizon.RadioStation
    radio_station: radiohorizon.RadioStation
    repeater_height_m: float
    radio_height_m: float


def _station_from_config(data: dict, default: radiohorizon.RadioStation) -> radiohorizon.RadioStation:
    return radiohorizon.RadioStation(
        power_mode=data.get("power_mode", default.power_mode),
        power_w=float(data.get("power_w", default.power_w)),
        cable_loss_db=float(data.get("cable_loss_db", default.cable_loss_db)),
        antenna_gain_dbi=float(data.get("antenna_gain_dbi", default.antenna_gain_dbi)),
        receiver_sensitivity_dbm=float(
            data.get("receiver_sensitivity_dbm", default.receiver_sensitivity_dbm)
        ),
    )


def coverage_assumptions(cpgen_config: object, codeplug: object) -> ZoneCoverageAssumptions:
    """Resolve the same global/per-codeplug Radio Horizon assumptions as the GUI dialog."""
    general = dict(getattr(cpgen_config, "radiohorizon_settings", {}) or {})
    repeater = {
        "antenna_height_m": general.get("repeater_antenna_height_m", 20.0),
        "station": dict(general.get("repeater") or {}),
    }
    device = dict(getattr(cpgen_config, "radiohorizon_device_settings", {}) or {})
    if not device:
        device = {
            "antenna_height_m": general.get("radio_antenna_height_m", 2.0),
            "station": dict(general.get("radio") or {}),
        }
    if getattr(cpgen_config, "expert_mode", True):
        for definition in getattr(cpgen_config, "codeplug_definitions", ()):
            if (
                str(definition.get("callsign") or "").strip().casefold()
                == str(getattr(codeplug, "callsign", "")).strip().casefold()
                and str(definition.get("device_id") or "") == str(getattr(codeplug, "device_id", ""))
            ):
                override = dict(definition.get("radiohorizon_device") or {})
                repeater_override = dict(definition.get("radiohorizon_repeater") or {})
                device = {**device, **override}
                device["station"] = {
                    **dict((getattr(cpgen_config, "radiohorizon_device_settings", {}) or {}).get("station") or general.get("radio") or {}),
                    **dict(override.get("station") or {}),
                }
                repeater = {**repeater, **repeater_override}
                repeater["station"] = {
                    **dict(general.get("repeater") or {}),
                    **dict(repeater_override.get("station") or {}),
                }
                break
    return ZoneCoverageAssumptions(
        repeater_station=_station_from_config(repeater.get("station") or {}, radiohorizon.REPEATER_PRESET),
        radio_station=_station_from_config(device.get("station") or {}, radiohorizon.HANDHELD_PRESET),
        repeater_height_m=float(repeater.get("antenna_height_m", 20.0)),
        radio_height_m=float(device.get("antenna_height_m", 2.0)),
    )


def _project(lat: float, lon: float, origin_lat: float, origin_lon: float) -> tuple[float, float]:
    radius = radiohorizon.EARTH_RADIUS_M
    return (
        math.radians(lon - origin_lon) * radius * math.cos(math.radians(origin_lat)),
        math.radians(lat - origin_lat) * radius,
    )


def _unproject(x: float, y: float, origin_lat: float, origin_lon: float) -> tuple[float, float]:
    radius = radiohorizon.EARTH_RADIUS_M
    return (
        origin_lat + math.degrees(y / radius),
        origin_lon + math.degrees(x / (radius * math.cos(math.radians(origin_lat)))),
    )


def _repeater_key(repeater: object) -> str:
    return "|".join(
        (
            str(getattr(repeater, "callsign", "")).casefold(),
            f"{float(getattr(repeater, 'rx_frequency', 0.0)):.5f}",
            f"{float(getattr(repeater, 'latitude')):.6f}",
            f"{float(getattr(repeater, 'longitude')):.6f}",
        )
    )


def _normalized_polygons(
    polygons: Sequence[Sequence[tuple[float, float]]],
) -> list[list[tuple[float, float]]]:
    normalized = []
    for polygon in polygons:
        points = [(round(float(lat), 7), round(float(lon), 7)) for lat, lon in polygon]
        if len(points) >= 3:
            normalized.append(points)
    if not normalized:
        raise ValueError("A zone needs at least one polygon with three points")
    return normalized


def _repeater_cache_key(
    repeater_lat: float, repeater_lon: float, frequency_mhz: float,
    repeater_height_m: float, radio_height_m: float,
) -> str:
    payload = {
        "algorithm": ALGORITHM_VERSION,
        "repeater": [round(repeater_lat, 7), round(repeater_lon, 7)],
        "frequency_mhz": round(frequency_mhz, 5),
        "repeater_height_m": repeater_height_m,
        "radio_height_m": radio_height_m,
        "sample_spacing_m": 100.0,
        "effective_earth_radius_factor": radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _point_cache_key(lat: float, lon: float) -> str:
    return f"{round(lat, 7)},{round(lon, 7)}"


class _RepeaterPathLossCache:
    """Every support-point path loss computed against ONE repeater (for one antenna-height/
    algorithm combination), backed by a single on-disk JSON file instead of one file per
    (repeater, support-point) pair. A repeater needing its full support-point set evaluated
    could previously cost hundreds of individual open+write+atomic-rename cycles (plus a
    redundant `mkdir` check on every one of them); this loads once per repeater (or costs
    one failed open the first time it's ever seen) and flush() is called periodically by the
    caller instead of after every single new value - see select_repeaters_for_zone()'s own
    flush cadence. Keyed by repeater+heights+algorithm only (not by zone), so the file is
    reused by every zone that ever considers this repeater as an external candidate, not
    just the one that happened to compute it first."""

    def __init__(self, path: Path):
        self._path = path
        self._values: dict[str, float] = {}
        self._dirty = False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if int(data["algorithm"]) == ALGORITHM_VERSION:
                self._values = {str(key): float(value) for key, value in data["values"].items()}
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            pass

    def get(self, lat: float, lon: float) -> float | None:
        return self._values.get(_point_cache_key(lat, lon))

    def put(self, lat: float, lon: float, path_loss_db: float) -> None:
        self._values[_point_cache_key(lat, lon)] = path_loss_db
        self._dirty = True

    def flush(self) -> None:
        if not self._dirty:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"algorithm": ALGORITHM_VERSION, "values": self._values}), encoding="utf-8",
        )
        os.replace(temporary, self._path)
        self._dirty = False


def _repeater_path_loss_cache(
    repeater: object, repeater_height_m: float, radio_height_m: float, cache_dir: Path,
) -> _RepeaterPathLossCache:
    digest = _repeater_cache_key(
        float(repeater.latitude), float(repeater.longitude), float(repeater.rx_frequency),
        repeater_height_m, radio_height_m,
    )
    return _RepeaterPathLossCache(Path(cache_dir) / "radiohorizon-path-loss" / f"{digest}.json")


_legacy_cache_cleanup_done: set[Path] = set()


def _cleanup_legacy_path_loss_cache(cache_dir: Path, report: ProgressCallback) -> int:
    """One-time removal of pre-per-repeater path-loss cache files: one file per (repeater,
    support-point) pair storing only {"algorithm", "path_loss_db"} - no repeater/point
    identity, since only the (irreversible) filename hash ever encoded that. There is no way
    to migrate these into the new per-repeater format (_RepeaterPathLossCache); they are pure
    dead weight once superseded, so this reclaims the disk space instead of leaving them
    forever. Checks for the NEW format's own "values" key FIRST; a file is only ever removed
    when that key is absent AND the old "path_loss_db" key is present - anything corrupted or
    otherwise unrecognized is left untouched. Runs at most once per (cache_dir, process), via
    the module-level guard above, so a multi-zone codeplug generation run scans the directory
    once, not once per zone.

    A years-old per-point cache can easily hold hundreds of thousands of files - opening and
    parsing every one of them takes real, multi-minute wall-clock time with nothing else
    happening in between. Report progress periodically instead of only a final count, so this
    doesn't look like a hang."""
    directory = Path(cache_dir) / "radiohorizon-path-loss"
    if directory in _legacy_cache_cleanup_done or not directory.is_dir():
        return 0
    _legacy_cache_cleanup_done.add(directory)
    paths = list(directory.glob("*.json"))
    if not paths:
        return 0
    report(
        f"Prüfe {len(paths)} Cache-Dateien auf veraltetes Pro-Stützstelle-Format "
        "(einmaliger Vorgang; kann bei sehr vielen Dateien mehrere Minuten dauern) …"
    )
    removed = 0
    progress_due = _time_gated()
    for index, path in enumerate(paths, start=1):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or "values" in data:
            continue
        if "path_loss_db" in data:
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        if progress_due():
            report(f"Cache-Bereinigung: {index}/{len(paths)} geprüft, {removed} entfernt.")
    return removed


def _path_loss_db(
    repeater: object, lat: float, lon: float, repeater_height_m: float,
    radio_height_m: float, elevations: radiohorizon.ElevationSource, cache: _RepeaterPathLossCache,
) -> tuple[float, bool]:
    cached = cache.get(lat, lon)
    if cached is not None:
        return cached, True
    result = radiohorizon.calculate(
        radiohorizon.GeoPoint(float(repeater.latitude), float(repeater.longitude), repeater_height_m),
        radiohorizon.GeoPoint(lat, lon, radio_height_m),
        radiohorizon.REPEATER_PRESET, radiohorizon.HANDHELD_PRESET,
        float(repeater.rx_frequency), elevations,
    )
    path_loss_db = result.free_space_loss_db + result.diffraction_loss_db
    cache.put(lat, lon, path_loss_db)
    return path_loss_db, False


def _cache_hit_percent(cached_link_count: int, calculated_link_count: int) -> str:
    """Share of path-loss lookups so far that came from the per-repeater cache instead of a
    fresh terrain calculation, as a log-friendly string - "n/a" before any lookup has
    happened yet (0/0), never a division by zero."""
    total = cached_link_count + calculated_link_count
    if total == 0:
        return "n/a"
    return f"{100.0 * cached_link_count / total:.0f}%"


def cache_hit_summary(hits: int, misses: int) -> str:
    """Log-ready cache hit ratio including counts, with a defined zero-request state."""
    total = hits + misses
    return "n/a (0/0)" if total == 0 else f"{100.0 * hits / total:.0f}% ({hits}/{total})"


def _direction_quality_percent(
    path_loss_db: float, transmitter: radiohorizon.RadioStation,
    receiver: radiohorizon.RadioStation,
) -> float:
    if path_loss_db >= 200.0:
        return 0.0
    received = transmitter.eirp_dbm() - path_loss_db + receiver.receive_system_gain_db()
    margin = received - receiver.receiver_sensitivity_dbm
    return max(0.0, min(100.0, margin * 5.0))


def _support_points(area, origin_lat: float, origin_lon: float) -> list[tuple[float, float]]:
    from shapely.geometry import Point

    min_x, min_y, max_x, max_y = area.bounds
    first_x = math.floor(min_x / GRID_SPACING_M) * GRID_SPACING_M + GRID_SPACING_M / 2.0
    first_y = math.floor(min_y / GRID_SPACING_M) * GRID_SPACING_M + GRID_SPACING_M / 2.0
    points = []
    x = first_x
    while x <= max_x:
        y = first_y
        while y <= max_y:
            if area.covers(Point(x, y)):
                points.append(_unproject(x, y, origin_lat, origin_lon))
            y += GRID_SPACING_M
        x += GRID_SPACING_M
    if not points:
        representative = area.representative_point()
        points.append(_unproject(representative.x, representative.y, origin_lat, origin_lon))
    return points


def geo_zone_polygons(spec: object) -> list[list[tuple[float, float]]]:
    """Return the exact lat/lon polygons used by codeplug geo-zone membership."""
    from codeplug import _geo_zone_hulls, _xy_to_latlon

    hulls, origin_lat, origin_lon = _geo_zone_hulls(spec)
    return [
        [_xy_to_latlon(x, y, origin_lat, origin_lon) for x, y in hull]
        for hull in hulls
        if len(hull) >= 3
    ]


def geo_zone_circle(spec: object) -> tuple[float, float, float] | None:
    """(lat, lon, radius_km) if `spec`'s matched area is exactly one circle - the case
    _geo_zone_hulls() itself calls out as "a single point is just its own circle
    regardless of mode". config_gui's Radio Horizon zone map uses this to draw a true
    L.circle instead of the 24-vertex polygon approximation _geo_zone_hulls() needs for
    hull-based repeater matching (that constant stays as-is; smoothness there doesn't
    matter for matching, and it's shared with real geo-zone membership elsewhere).
    None for any zone whose matched area is a hull of more than one circle."""
    points = getattr(spec, "points", None) or []
    radius_km = getattr(spec, "radius_km", 0) or 0
    if len(points) == 1 and radius_km > 0:
        lat, lon = points[0]
        return float(lat), float(lon), float(radius_km)
    return None


def zone_map_data(
    polygons: Sequence[Sequence[tuple[float, float]]], repeaters: Iterable[object],
) -> tuple[list[list[tuple[float, float]]], list[list[tuple[float, float]]], list[object]]:
    """Return exact boundary, buffered search boundary, and displayed candidate repeaters."""
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union

    polygons = _normalized_polygons(polygons)
    coordinates = [point for polygon in polygons for point in polygon]
    origin_lat = sum(lat for lat, _lon in coordinates) / len(coordinates)
    origin_lon = sum(lon for _lat, lon in coordinates) / len(coordinates)
    area = unary_union([
        Polygon([_project(lat, lon, origin_lat, origin_lon) for lat, lon in polygon])
        for polygon in polygons
    ])
    buffered = area.buffer(MAX_CANDIDATE_DISTANCE_KM * 1000.0)
    geometries = list(buffered.geoms) if hasattr(buffered, "geoms") else [buffered]
    buffer_polygons = [
        [_unproject(x, y, origin_lat, origin_lon) for x, y in geometry.exterior.coords]
        for geometry in geometries if not geometry.is_empty
    ]
    displayed_by_key = {}
    for repeater in repeaters:
        if getattr(repeater, "latitude", None) is None or getattr(repeater, "longitude", None) is None:
            continue
        point = Point(_project(float(repeater.latitude), float(repeater.longitude), origin_lat, origin_lon))
        if buffered.covers(point):
            displayed_by_key[_repeater_key(repeater)] = repeater
    return polygons, buffer_polygons, list(displayed_by_key.values())


def _station_cache_payload(station: radiohorizon.RadioStation) -> dict:
    return {
        "power_mode": station.power_mode,
        "power_w": station.power_w,
        "cable_loss_db": station.cable_loss_db,
        "antenna_gain_dbi": station.antenna_gain_dbi,
        "receiver_sensitivity_dbm": station.receiver_sensitivity_dbm,
    }


def _zone_result_cache_key(
    polygons: list[list[tuple[float, float]]],
    repeaters: list[object],
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
    minimum_quality_percent: float,
    minimum_covered_support_percent: float,
) -> str:
    """Identifies a zone by its actual geometry and evaluation parameters, deliberately
    NOT by `zone_name` - a rename must still hit this cache, and two differently-configured
    zones that happen to share a name must not collide. `repeaters` is the full deduplicated
    candidate universe handed to select_repeaters_for_zone(), keyed the same way as the
    per-repeater path-loss cache (callsign/frequency/position) and sorted so candidate order
    doesn't affect the digest - if the underlying repeater data changes at all (a new
    repeater in range, a moved or retuned one), the key changes and this cache misses."""
    payload = {
        "cache_version": ZONE_RESULT_CACHE_VERSION,
        "algorithm_version": ALGORITHM_VERSION,
        "max_candidate_distance_km": MAX_CANDIDATE_DISTANCE_KM,
        "grid_spacing_m": GRID_SPACING_M,
        "polygons": polygons,
        "repeater_keys": sorted(_repeater_key(repeater) for repeater in repeaters),
        "repeater_station": _station_cache_payload(repeater_station),
        "radio_station": _station_cache_payload(radio_station),
        "repeater_height_m": repeater_height_m,
        "radio_height_m": radio_height_m,
        "minimum_quality_percent": minimum_quality_percent,
        "minimum_covered_support_percent": minimum_covered_support_percent,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_zone_result(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if int(data["cache_version"]) != ZONE_RESULT_CACHE_VERSION:
            return None
        return data
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def _save_zone_result(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    os.replace(temporary, path)


def select_repeaters_for_zone(
    zone_name: str,
    polygons: Sequence[Sequence[tuple[float, float]]],
    repeaters: Iterable[object],
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
    elevations: radiohorizon.ElevationSource,
    cache_dir: Path,
    *,
    minimum_quality_percent: float = DEFAULT_MIN_DIRECTION_QUALITY_PERCENT,
    minimum_covered_support_percent: float = DEFAULT_MIN_COVERED_SUPPORT_PERCENT,
    progress: ProgressCallback | None = None,
) -> ZoneRepeaterResult:
    """Return geometric members plus sufficiently reachable external repeaters.

    An external repeater is accepted only if both calculated directions reach the configured
    minimum quality at the configured percentage of one-kilometre support points. External
    candidates are evaluated nearest-boundary first up to the configured distance.
    Terrain-derived path loss per repeater/support-point pair is cached (see
    _RepeaterPathLossCache), and so is the overall membership decision for a given
    combination of zone geometry, candidate repeater set, and evaluation parameters (see
    _zone_result_cache_key() - identified by those, deliberately not by `zone_name`, so a
    rename still hits the cache and a same-named but differently-configured zone never
    collides with it). Either cache is skipped the moment anything relevant actually
    changes - callers never need to invalidate anything themselves.
    """
    try:
        from shapely.geometry import Point, Polygon
        from shapely.ops import unary_union
    except ImportError as exc:
        raise RuntimeError("Zone coverage selection needs the 'shapely' dependency") from exc

    if not 1.0 <= minimum_quality_percent <= 100.0:
        raise ValueError("Minimum quality must be between 1 and 100 percent")
    if not 1.0 <= minimum_covered_support_percent <= 100.0:
        raise ValueError("Minimum covered area must be between 1 and 100 percent")
    progress_callback = progress or (lambda _message: None)
    progress_lock = threading.RLock()

    def report(message: str) -> None:
        with progress_lock:
            progress_callback(message)
    legacy_removed = _cleanup_legacy_path_loss_cache(cache_dir, report)
    if legacy_removed:
        report(
            f"{legacy_removed} veraltete Cache-Dateien im alten Pro-Stützstelle-Format "
            "entfernt (durch das neue Pro-Relais-Format ersetzt)."
        )
    polygons = _normalized_polygons(polygons)
    repeaters = [
        repeater
        for repeater in repeaters
        if getattr(repeater, "latitude", None) is not None
        and getattr(repeater, "longitude", None) is not None
        and float(getattr(repeater, "rx_frequency", 0.0)) > 0
    ]
    deduplicated = {_repeater_key(repeater): repeater for repeater in repeaters}
    repeaters = list(deduplicated.values())

    zone_result_digest = _zone_result_cache_key(
        polygons, repeaters, repeater_station, radio_station, repeater_height_m, radio_height_m,
        minimum_quality_percent, minimum_covered_support_percent,
    )
    zone_result_cache_path = Path(cache_dir) / "radiohorizon-zone-result" / f"{zone_result_digest}.json"
    cached_zone_result = _load_zone_result(zone_result_cache_path)
    if cached_zone_result is not None:
        repeater_by_key = {_repeater_key(repeater): repeater for repeater in repeaters}
        inside = [repeater_by_key[key] for key in cached_zone_result["inside_keys"]]
        accepted = [repeater_by_key[key] for key in cached_zone_result["accepted_outside_keys"]]
        rejected_outside = [repeater_by_key[key] for key in cached_zone_result["rejected_outside_keys"]]
        selected = sorted(
            inside + accepted,
            key=lambda repeater: (str(repeater.callsign).casefold(), float(repeater.rx_frequency)),
        )
        report(
            f"Zone {zone_name}: komplettes Ergebnis aus Cache übernommen - {len(selected)} Relais "
            f"({len(inside)} innerhalb, {len(accepted)} durch Funkabdeckung ergänzt); ursprünglich "
            f"{cached_zone_result['cached_link_count']} Dämpfungen aus Cache, "
            f"{cached_zone_result['calculated_link_count']} neu berechnet "
            f"({_cache_hit_percent(cached_zone_result['cached_link_count'], cached_zone_result['calculated_link_count'])} "
            f"Cache-Trefferquote), {cached_zone_result['assumed_unreachable_link_count']} als 0 %/200 dB übernommen."
        )
        return ZoneRepeaterResult(
            repeaters=tuple(selected),
            inside_count=len(inside),
            outside_candidate_count=len(accepted) + len(rejected_outside),
            accepted_outside_count=len(accepted),
            support_point_count=int(cached_zone_result["support_point_count"]),
            cache_hit=True,
            inside_repeaters=tuple(inside),
            accepted_outside_repeaters=tuple(accepted),
            rejected_outside_repeaters=tuple(rejected_outside),
        )

    report(
        f"Zone {zone_name}: Erreichbarkeits-Cache verfehlt "
        f"(Hitrate {cache_hit_summary(0, 1)}); Relais werden geprüft."
    )

    all_coordinates = [point for polygon in polygons for point in polygon]
    origin_lat = sum(lat for lat, _lon in all_coordinates) / len(all_coordinates)
    origin_lon = sum(lon for _lat, lon in all_coordinates) / len(all_coordinates)
    area = unary_union(
        [Polygon([_project(lat, lon, origin_lat, origin_lon) for lat, lon in polygon]) for polygon in polygons]
    )
    if area.is_empty or not area.is_valid:
        raise ValueError("The zone polygons do not form a valid geographic area")

    report(f"Zone {zone_name}: erzeuge 1-km-Raster. Diese Berechnung kann lange dauern …")
    support_points = _support_points(area, origin_lat, origin_lon)
    support_elevations = [elevations.elevation(lat, lon) for lat, lon in support_points]
    available_support_elevations = [value for value in support_elevations if value is not None]
    if not available_support_elevations:
        raise ValueError("No terrain elevation is available for any zone support point")
    lowest_support_elevation_m = min(available_support_elevations)
    highest_support_elevation_m = max(available_support_elevations)
    report(
        f"Zone {zone_name}: {len(support_points)} Stützstellen innerhalb der Grenzen; "
        f"Geländehöhen {lowest_support_elevation_m:.0f}–{highest_support_elevation_m:.0f} m."
    )

    inside = []
    outside = []
    for repeater in repeaters:
        point = Point(
            _project(float(repeater.latitude), float(repeater.longitude), origin_lat, origin_lon)
        )
        if area.covers(point):
            inside.append(repeater)
        else:
            distance = area.distance(point)
            if distance <= MAX_CANDIDATE_DISTANCE_KM * 1000.0:
                outside.append((distance, repeater))
    outside.sort(key=lambda item: item[0])
    report(
        f"Zone {zone_name}: {len(inside)} Relais innerhalb; {len(outside)} externe Kandidaten "
        f"bis {MAX_CANDIDATE_DISTANCE_KM:g} km werden nach Entfernung geprüft."
    )

    accepted = []
    cached_link_count = 0
    calculated_link_count = 0
    assumed_unreachable_link_count = 0
    required = max(1, math.ceil(len(support_points) * minimum_covered_support_percent / 100.0))
    synchronized_elevations = _SynchronizedElevationSource(elevations)

    def evaluate_candidate(candidate):
        candidate_index, boundary_distance, repeater = candidate
        path_loss_cache = _repeater_path_loss_cache(repeater, repeater_height_m, radio_height_m, cache_dir)
        ordered_points = sorted(
            support_points,
            key=lambda point: radiohorizon.distance_m(
                radiohorizon.GeoPoint(float(repeater.latitude), float(repeater.longitude)),
                radiohorizon.GeoPoint(point[0], point[1]),
            ),
        )
        successes = 0
        nearest_lat, nearest_lon = ordered_points[0]
        nearest_distance_m = radiohorizon.distance_m(
            radiohorizon.GeoPoint(float(repeater.latitude), float(repeater.longitude)),
            radiohorizon.GeoPoint(nearest_lat, nearest_lon),
        )
        repeater_ground_elevation_m = synchronized_elevations.elevation(
            float(repeater.latitude), float(repeater.longitude)
        )
        if repeater_ground_elevation_m is None:
            return repeater, False, 0, 0, 0, (
                f"Zone {zone_name}: {repeater.callsign} übersprungen; keine Geländehöhe "
                "am Relaisstandort verfügbar.",
            )
        support_reference_elevation_m = (
            highest_support_elevation_m
            if repeater_ground_elevation_m < lowest_support_elevation_m
            else lowest_support_elevation_m
        )
        geometric_horizon_m = radiohorizon.geometric_radio_horizon_distance_m(
            repeater_ground_elevation_m + repeater_height_m,
            support_reference_elevation_m + radio_height_m,
        )
        if nearest_distance_m > geometric_horizon_m:
            # Persist the nearest pair's 200 dB result through the normal path cache. Every
            # other support point is farther away and therefore necessarily beyond the same
            # height-only horizon; no DEM lookup or per-point cache file is useful for them.
            _path_loss, cache_hit = _path_loss_db(
                repeater, nearest_lat, nearest_lon, repeater_height_m, radio_height_m,
                synchronized_elevations, path_loss_cache,
            )
            path_loss_cache.flush()
            return (
                repeater, False, int(cache_hit), int(not cache_hit), len(ordered_points) - 1,
                (),
            )
        messages = [
            f"Zone {zone_name}: Kandidat {candidate_index}/{len(outside)} "
            f"{repeater.callsign} {float(repeater.rx_frequency):.5f} MHz "
            f"({boundary_distance / 1000.0:.1f} km zur Grenze), "
            f"benötigt {required}/{len(ordered_points)} Stützstellen."
        ]
        local_cached = 0
        local_calculated = 0
        progress_due = _time_gated()
        for point_index, (lat, lon) in enumerate(ordered_points, start=1):
            path_loss_db, cache_hit = _path_loss_db(
                repeater, lat, lon, repeater_height_m, radio_height_m,
                synchronized_elevations, path_loss_cache,
            )
            local_cached += int(cache_hit)
            local_calculated += int(not cache_hit)
            if (
                _direction_quality_percent(path_loss_db, repeater_station, radio_station)
                >= minimum_quality_percent
                and _direction_quality_percent(path_loss_db, radio_station, repeater_station)
                >= minimum_quality_percent
            ):
                successes += 1
                if successes >= required:
                    messages.append(
                        f"Zone {zone_name}: {repeater.callsign} "
                        f"{float(repeater.rx_frequency):.5f} MHz aufgenommen "
                        f"({successes} erfolgreiche Stützstellen)."
                    )
                    break
            remaining = len(ordered_points) - point_index
            if successes + remaining < required:
                messages.append(
                    f"Zone {zone_name}: {repeater.callsign} "
                    f"{float(repeater.rx_frequency):.5f} MHz abgelehnt; "
                    f"{successes}/{required} Stützstellen erreichbar."
                )
                break
            if progress_due():
                report(
                    f"Zone {zone_name}: {repeater.callsign} "
                    f"{float(repeater.rx_frequency):.5f} MHz, Stützstelle "
                    f"{point_index}/{len(ordered_points)}, Treffer {successes}/{required}; "
                    "lokale Dämpfungswerte-Cache-Hitrate "
                    f"{cache_hit_summary(local_cached, local_calculated)}."
                )
        path_loss_cache.flush()
        return repeater, successes >= required, local_cached, local_calculated, 0, tuple(messages)

    worker_count = _coverage_worker_count(len(outside)) if outside else 0
    if worker_count:
        report(
            f"Zone {zone_name}: Relaiserreichbarkeit wird parallel mit {worker_count} "
            f"Worker{'n' if worker_count != 1 else ''} auf "
            f"{os.cpu_count() or 1} logischen CPU-Kernen geprüft."
        )
    horizon_rejected: list[str] = []
    horizon_assumed_points = 0

    def flush_horizon_rejections() -> None:
        nonlocal horizon_assumed_points
        if not horizon_rejected:
            return
        report(
            f"Zone {zone_name}: Funkhorizont-Vorfilter sofort abgelehnt: "
            f"{', '.join(horizon_rejected)}; für {horizon_assumed_points} weitere "
            "Stützstellen 0 %/200 dB ohne Geländerechnung angenommen; Dämpfungswerte-"
            f"Cache-Hitrate bisher {cache_hit_summary(cached_link_count, calculated_link_count)}."
        )
        horizon_rejected.clear()
        horizon_assumed_points = 0

    candidates = [
        (candidate_index, boundary_distance, repeater)
        for candidate_index, (boundary_distance, repeater) in enumerate(outside, start=1)
    ]
    if candidates:
        executor = ThreadPoolExecutor(
            max_workers=worker_count, thread_name_prefix="radiohorizon-zone"
        )
        results = executor.map(evaluate_candidate, candidates)
    else:
        executor = None
        results = ()
    try:
        for repeater, is_accepted, cache_hits, calculations, assumed, messages in results:
            cached_link_count += cache_hits
            calculated_link_count += calculations
            assumed_unreachable_link_count += assumed
            if assumed:
                horizon_rejected.append(
                    f"{repeater.callsign} {float(repeater.rx_frequency):.5f} MHz"
                )
                horizon_assumed_points += assumed
            else:
                flush_horizon_rejections()
                for message in messages:
                    report(message)
                report(
                    f"Zone {zone_name}: Dämpfungswerte-Cache-Hitrate bisher "
                    f"{cache_hit_summary(cached_link_count, calculated_link_count)}."
                )
            if is_accepted:
                accepted.append(repeater)
    finally:
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=True)
    flush_horizon_rejections()

    rejected_outside = [repeater for _distance, repeater in outside if repeater not in accepted]
    selected = sorted(
        inside + accepted,
        key=lambda repeater: (str(repeater.callsign).casefold(), float(repeater.rx_frequency)),
    )
    result = ZoneRepeaterResult(
        repeaters=tuple(selected),
        inside_count=len(inside),
        outside_candidate_count=len(outside),
        accepted_outside_count=len(accepted),
        support_point_count=len(support_points),
        # This flag is exclusively the whole-zone reachability-result cache. Path-loss
        # cache hits have their own counters below and must not masquerade as a result hit.
        cache_hit=False,
        cached_link_count=cached_link_count,
        calculated_link_count=calculated_link_count,
        assumed_unreachable_link_count=assumed_unreachable_link_count,
        inside_repeaters=tuple(inside),
        accepted_outside_repeaters=tuple(accepted),
        rejected_outside_repeaters=tuple(rejected_outside),
    )
    _save_zone_result(zone_result_cache_path, {
        "cache_version": ZONE_RESULT_CACHE_VERSION,
        "inside_keys": [_repeater_key(repeater) for repeater in inside],
        "accepted_outside_keys": [_repeater_key(repeater) for repeater in accepted],
        "rejected_outside_keys": [_repeater_key(repeater) for repeater in rejected_outside],
        "support_point_count": len(support_points),
        "cached_link_count": cached_link_count,
        "calculated_link_count": calculated_link_count,
        "assumed_unreachable_link_count": assumed_unreachable_link_count,
    })
    report(
        f"Zone {zone_name}: fertig, {len(selected)} Relais ({len(inside)} innerhalb, "
        f"{len(accepted)} durch Funkabdeckung ergänzt); {cached_link_count} Dämpfungen "
        f"aus Cache, {calculated_link_count} neu berechnet "
        f"({_cache_hit_percent(cached_link_count, calculated_link_count)} Cache-Trefferquote), "
        f"{assumed_unreachable_link_count} als 0 %/200 dB übernommen."
    )
    return result
