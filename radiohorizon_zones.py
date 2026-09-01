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
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

import radiohorizon

ALGORITHM_VERSION = 4
GRID_SPACING_M = 1_000.0
DEFAULT_MIN_DIRECTION_QUALITY_PERCENT = 50.0
DEFAULT_MIN_COVERED_SUPPORT_PERCENT = 10.0
DEFAULT_MAX_OUTSIDE_DISTANCE_KM = 100.0

ProgressCallback = Callable[[str], None]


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


def _path_loss_cache_key(
    repeater_lat: float,
    repeater_lon: float,
    support_lat: float,
    support_lon: float,
    frequency_mhz: float,
    repeater_height_m: float,
    radio_height_m: float,
) -> str:
    payload = {
        "algorithm": ALGORITHM_VERSION,
        "repeater": [round(repeater_lat, 7), round(repeater_lon, 7)],
        "support_point": [round(support_lat, 7), round(support_lon, 7)],
        "frequency_mhz": round(frequency_mhz, 5),
        "repeater_height_m": repeater_height_m,
        "radio_height_m": radio_height_m,
        "sample_spacing_m": 100.0,
        "effective_earth_radius_factor": radiohorizon.EFFECTIVE_EARTH_RADIUS_FACTOR,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_path_loss(path: Path) -> float | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if int(data["algorithm"]) != ALGORITHM_VERSION:
            return None
        return float(data["path_loss_db"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def _save_path_loss(path: Path, path_loss_db: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps({"algorithm": ALGORITHM_VERSION, "path_loss_db": path_loss_db}),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _path_loss_db(
    repeater: object, lat: float, lon: float, repeater_height_m: float,
    radio_height_m: float, elevations: radiohorizon.ElevationSource, cache_dir: Path,
) -> tuple[float, bool]:
    frequency_mhz = float(repeater.rx_frequency)
    digest = _path_loss_cache_key(
        float(repeater.latitude), float(repeater.longitude), lat, lon, frequency_mhz,
        repeater_height_m, radio_height_m,
    )
    path = Path(cache_dir) / "radiohorizon-path-loss" / f"{digest}.json"
    cached = _load_path_loss(path)
    if cached is not None:
        return cached, True
    result = radiohorizon.calculate(
        radiohorizon.GeoPoint(float(repeater.latitude), float(repeater.longitude), repeater_height_m),
        radiohorizon.GeoPoint(lat, lon, radio_height_m),
        radiohorizon.REPEATER_PRESET, radiohorizon.HANDHELD_PRESET,
        frequency_mhz, elevations,
    )
    path_loss_db = result.free_space_loss_db + result.diffraction_loss_db
    _save_path_loss(path, path_loss_db)
    return path_loss_db, False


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


def zone_map_data(
    polygons: Sequence[Sequence[tuple[float, float]]], repeaters: Iterable[object],
    maximum_outside_distance_km: float,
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
    buffered = area.buffer(maximum_outside_distance_km * 1000.0)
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
    maximum_outside_distance_km: float = DEFAULT_MAX_OUTSIDE_DISTANCE_KM,
    progress: ProgressCallback | None = None,
) -> ZoneRepeaterResult:
    """Return geometric members plus sufficiently reachable external repeaters.

    An external repeater is accepted only if both calculated directions reach the configured
    minimum quality at the configured percentage of one-kilometre support points. External
    candidates are evaluated nearest-boundary first up to the configured distance. Only
    terrain-derived path loss per repeater/support-point pair is cached; the membership
    decision is recomputed on every run.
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
    if not 1.0 <= maximum_outside_distance_km <= 1000.0:
        raise ValueError("Maximum candidate distance must be between 1 and 1000 km")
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
            if distance <= maximum_outside_distance_km * 1000.0:
                outside.append((distance, repeater))
    outside.sort(key=lambda item: item[0])
    report(
        f"Zone {zone_name}: {len(inside)} Relais innerhalb; {len(outside)} externe Kandidaten "
        f"bis {maximum_outside_distance_km:g} km werden nach Entfernung geprüft."
    )

    accepted = []
    cached_link_count = 0
    calculated_link_count = 0
    assumed_unreachable_link_count = 0
    required = max(1, math.ceil(len(support_points) * minimum_covered_support_percent / 100.0))
    horizon_rejected_callsigns: list[str] = []
    horizon_assumed_points = 0

    def report_horizon_rejections() -> None:
        nonlocal horizon_assumed_points
        if not horizon_rejected_callsigns:
            return
        report(
            f"Zone {zone_name}: Funkhorizont-Vorfilter sofort abgelehnt: "
            f"{', '.join(horizon_rejected_callsigns)}; für {horizon_assumed_points} weitere "
            "Stützstellen 0 %/200 dB ohne Geländerechnung angenommen."
        )
        horizon_rejected_callsigns.clear()
        horizon_assumed_points = 0

    for candidate_index, (boundary_distance, repeater) in enumerate(outside, start=1):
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
        repeater_ground_elevation_m = elevations.elevation(
            float(repeater.latitude), float(repeater.longitude)
        )
        if repeater_ground_elevation_m is None:
            report(
                f"Zone {zone_name}: {repeater.callsign} übersprungen; keine Geländehöhe "
                "am Relaisstandort verfügbar."
            )
            continue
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
                elevations, cache_dir,
            )
            cached_link_count += int(cache_hit)
            calculated_link_count += int(not cache_hit)
            assumed_unreachable_link_count += len(ordered_points) - 1
            horizon_rejected_callsigns.append(str(repeater.callsign))
            horizon_assumed_points += len(ordered_points) - 1
            continue
        report_horizon_rejections()
        report(
            f"Zone {zone_name}: Kandidat {candidate_index}/{len(outside)} "
            f"{repeater.callsign} ({boundary_distance / 1000.0:.1f} km zur Grenze), "
            f"benötigt {required}/{len(ordered_points)} Stützstellen."
        )
        for point_index, (lat, lon) in enumerate(ordered_points, start=1):
            path_loss_db, cache_hit = _path_loss_db(
                repeater, lat, lon, repeater_height_m, radio_height_m, elevations, cache_dir,
            )
            cached_link_count += int(cache_hit)
            calculated_link_count += int(not cache_hit)
            if (
                _direction_quality_percent(path_loss_db, repeater_station, radio_station)
                >= minimum_quality_percent
                and _direction_quality_percent(path_loss_db, radio_station, repeater_station)
                >= minimum_quality_percent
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
    report_horizon_rejections()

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
        cache_hit=calculated_link_count == 0 and cached_link_count > 0,
        cached_link_count=cached_link_count,
        calculated_link_count=calculated_link_count,
        assumed_unreachable_link_count=assumed_unreachable_link_count,
        inside_repeaters=tuple(inside),
        accepted_outside_repeaters=tuple(accepted),
        rejected_outside_repeaters=tuple(repeater for _distance, repeater in outside if repeater not in accepted),
    )
    report(
        f"Zone {zone_name}: fertig, {len(selected)} Relais ({len(inside)} innerhalb, "
        f"{len(accepted)} durch Funkabdeckung ergänzt); {cached_link_count} Dämpfungen "
        f"aus Cache, {calculated_link_count} neu berechnet, "
        f"{assumed_unreachable_link_count} als 0 %/200 dB übernommen."
    )
    return result
