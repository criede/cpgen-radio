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
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

import radiohorizon

ALGORITHM_VERSION = 1
GRID_SPACING_M = 1_000.0
MAX_OUTSIDE_DISTANCE_M = 100_000.0
MIN_DIRECTION_QUALITY_PERCENT = 50.0
MIN_COVERED_SUPPORT_FRACTION = 0.10

ProgressCallback = Callable[[str], None]


@dataclass(frozen=True)
class ZoneRepeaterResult:
    repeaters: tuple[object, ...]
    inside_count: int
    outside_candidate_count: int
    accepted_outside_count: int
    support_point_count: int
    cache_hit: bool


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
                device = {**device, **override}
                device["station"] = {
                    **dict((getattr(cpgen_config, "radiohorizon_device_settings", {}) or {}).get("station") or general.get("radio") or {}),
                    **dict(override.get("station") or {}),
                }
                break
    return ZoneCoverageAssumptions(
        repeater_station=_station_from_config(general.get("repeater") or {}, radiohorizon.REPEATER_PRESET),
        radio_station=_station_from_config(device.get("station") or {}, radiohorizon.HANDHELD_PRESET),
        repeater_height_m=float(general.get("repeater_antenna_height_m", 20.0)),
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


def _station_payload(station: radiohorizon.RadioStation) -> dict[str, float | str]:
    return asdict(station)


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


def _cache_key(
    zone_name: str,
    polygons: Sequence[Sequence[tuple[float, float]]],
    repeaters: Sequence[object],
    repeater_station: radiohorizon.RadioStation,
    radio_station: radiohorizon.RadioStation,
    repeater_height_m: float,
    radio_height_m: float,
) -> str:
    payload = {
        "algorithm": ALGORITHM_VERSION,
        "zone": zone_name,
        "polygons": polygons,
        "repeaters": sorted(_repeater_key(repeater) for repeater in repeaters),
        "repeater_station": _station_payload(repeater_station),
        "radio_station": _station_payload(radio_station),
        "repeater_height_m": repeater_height_m,
        "radio_height_m": radio_height_m,
        "grid_spacing_m": GRID_SPACING_M,
        "max_outside_distance_m": MAX_OUTSIDE_DISTANCE_M,
        "minimum_direction_quality_percent": MIN_DIRECTION_QUALITY_PERCENT,
        "minimum_covered_support_fraction": MIN_COVERED_SUPPORT_FRACTION,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_cache(path: Path, repeaters_by_key: dict[str, object]) -> ZoneRepeaterResult | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        selected = tuple(repeaters_by_key[key] for key in data["repeater_keys"])
        return ZoneRepeaterResult(
            repeaters=selected,
            inside_count=int(data["inside_count"]),
            outside_candidate_count=int(data["outside_candidate_count"]),
            accepted_outside_count=int(data["accepted_outside_count"]),
            support_point_count=int(data["support_point_count"]),
            cache_hit=True,
        )
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def _save_cache(path: Path, result: ZoneRepeaterResult) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(
            {
                "algorithm": ALGORITHM_VERSION,
                "repeater_keys": [_repeater_key(repeater) for repeater in result.repeaters],
                "inside_count": result.inside_count,
                "outside_candidate_count": result.outside_candidate_count,
                "accepted_outside_count": result.accepted_outside_count,
                "support_point_count": result.support_point_count,
            },
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    os.replace(temporary, path)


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
    progress: ProgressCallback | None = None,
) -> ZoneRepeaterResult:
    """Return geometric members plus sufficiently reachable external repeaters.

    An external repeater is accepted only if both calculated directions reach at least
    50 percent at ten percent of the one-kilometre support points inside the zone. External
    candidates are evaluated nearest-boundary first and stop at 100 km. Completed results
    are cached against geometry, repeater inventory, station assumptions, and algorithm
    constants; a changed input can therefore never reuse an incompatible result.
    """
    try:
        from shapely.geometry import Point, Polygon
        from shapely.ops import unary_union
    except ImportError as exc:
        raise RuntimeError("Zone coverage selection needs the 'shapely' dependency") from exc

    report = progress or (lambda _message: None)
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
    all_coordinates = [point for polygon in polygons for point in polygon]
    origin_lat = sum(lat for lat, _lon in all_coordinates) / len(all_coordinates)
    origin_lon = sum(lon for _lat, lon in all_coordinates) / len(all_coordinates)
    area = unary_union(
        [Polygon([_project(lat, lon, origin_lat, origin_lon) for lat, lon in polygon]) for polygon in polygons]
    )
    if area.is_empty or not area.is_valid:
        raise ValueError("The zone polygons do not form a valid geographic area")

    digest = _cache_key(
        zone_name, polygons, repeaters, repeater_station, radio_station,
        repeater_height_m, radio_height_m,
    )
    cache_path = Path(cache_dir) / "radiohorizon-zones" / f"{digest}.json"
    cached = _load_cache(cache_path, deduplicated)
    if cached is not None:
        report(
            f"Zone {zone_name}: Cache verwendet ({len(cached.repeaters)} Relais, "
            f"{cached.support_point_count} Stützstellen)."
        )
        return cached

    report(f"Zone {zone_name}: erzeuge 1-km-Raster. Diese Berechnung kann lange dauern …")
    support_points = _support_points(area, origin_lat, origin_lon)
    report(f"Zone {zone_name}: {len(support_points)} Stützstellen innerhalb der Grenzen.")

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
            if distance <= MAX_OUTSIDE_DISTANCE_M:
                outside.append((distance, repeater))
    outside.sort(key=lambda item: item[0])
    report(
        f"Zone {zone_name}: {len(inside)} Relais innerhalb; {len(outside)} externe Kandidaten "
        "bis 100 km werden nach Entfernung geprüft."
    )

    accepted = []
    required = max(1, math.ceil(len(support_points) * MIN_COVERED_SUPPORT_FRACTION))
    for candidate_index, (boundary_distance, repeater) in enumerate(outside, start=1):
        ordered_points = sorted(
            support_points,
            key=lambda point: radiohorizon.distance_m(
                radiohorizon.GeoPoint(float(repeater.latitude), float(repeater.longitude)),
                radiohorizon.GeoPoint(point[0], point[1]),
            ),
        )
        successes = 0
        report(
            f"Zone {zone_name}: Kandidat {candidate_index}/{len(outside)} "
            f"{repeater.callsign} ({boundary_distance / 1000.0:.1f} km zur Grenze), "
            f"benötigt {required}/{len(ordered_points)} Stüzstellen."
        )
        for point_index, (lat, lon) in enumerate(ordered_points, start=1):
            result = radiohorizon.calculate(
                radiohorizon.GeoPoint(
                    float(repeater.latitude), float(repeater.longitude), repeater_height_m
                ),
                radiohorizon.GeoPoint(lat, lon, radio_height_m),
                repeater_station,
                radio_station,
                float(repeater.rx_frequency),
                elevations,
            )
            if (
                result.endpoint_a_to_b.quality_percent >= MIN_DIRECTION_QUALITY_PERCENT
                and result.endpoint_b_to_a.quality_percent >= MIN_DIRECTION_QUALITY_PERCENT
            ):
                successes += 1
                if successes >= required:
                    accepted.append(repeater)
                    report(
                        f"Zone {zone_name}: {repeater.callsign} aufgenommen "
                        f"({successes} erfolgreiche Stützstellen)."
                    )
                    break
            remaining = len(ordered_points) - point_index
            if successes + remaining < required:
                report(
                    f"Zone {zone_name}: {repeater.callsign} abgelehnt; "
                    f"{successes}/{required} Stützstellen erreichbar."
                )
                break
            if point_index % 25 == 0:
                report(
                    f"Zone {zone_name}: {repeater.callsign}, Stützstelle "
                    f"{point_index}/{len(ordered_points)}, Treffer {successes}/{required}."
                )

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
        cache_hit=False,
    )
    _save_cache(cache_path, result)
    report(
        f"Zone {zone_name}: fertig, {len(selected)} Relais ({len(inside)} innerhalb, "
        f"{len(accepted)} durch Funkabdeckung ergänzt); Ergebnis gecacht."
    )
    return result
