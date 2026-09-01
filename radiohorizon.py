"""Terrain-aware point-to-point amateur-radio reachability estimates.

The model intentionally returns an engineering estimate, not a coverage guarantee:
Copernicus DEM describes bare-earth terrain, not buildings, vegetation, local electrical
noise, feedline faults, antenna patterns, polarization mismatch, or weather. It combines
free-space path loss, effective-Earth curvature (4/3 Earth radius), first-Fresnel-zone
clearance, and the ITU-R P.526 single knife-edge approximation for the dominant terrain
obstruction. Both directions are evaluated because transmitter powers may differ.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

EARTH_RADIUS_M = 6_371_000.0
EFFECTIVE_EARTH_RADIUS_FACTOR = 4.0 / 3.0
LIGHT_SPEED_M_S = 299_792_458.0
ERP_TO_EIRP_DB = 2.15


class ElevationSource(Protocol):
    def elevation(self, lat: float, lon: float, force_refresh: bool = False) -> float | None: ...


@dataclass(frozen=True)
class GeoPoint:
    lat: float
    lon: float
    antenna_height_m: float = 1.5


@dataclass(frozen=True)
class RadioStation:
    """One link endpoint. power_mode is eirp, erp, or components."""

    power_mode: str = "eirp"
    power_w: float = 15.0
    cable_loss_db: float = 0.0
    antenna_gain_dbi: float = 0.0
    receiver_sensitivity_dbm: float = -120.0

    def eirp_dbm(self) -> float:
        if self.power_w <= 0:
            raise ValueError("Transmit power must be greater than zero")
        power_dbm = 10.0 * math.log10(self.power_w * 1000.0)
        if self.power_mode == "eirp":
            return power_dbm
        if self.power_mode == "erp":
            return power_dbm + ERP_TO_EIRP_DB
        if self.power_mode == "components":
            return power_dbm - self.cable_loss_db + self.antenna_gain_dbi
        raise ValueError(f"Unsupported power mode: {self.power_mode!r}")

    def receive_system_gain_db(self) -> float:
        """Reciprocal antenna gain minus feedline loss when components are known."""
        return self.antenna_gain_dbi - self.cable_loss_db if self.power_mode == "components" else 0.0

    def eirp_w(self) -> float:
        return 10 ** ((self.eirp_dbm() - 30.0) / 10.0)

    def erp_w(self) -> float:
        return self.eirp_w() / (10 ** (ERP_TO_EIRP_DB / 10.0))


REPEATER_PRESET = RadioStation(power_mode="erp", power_w=15.0)
HANDHELD_PRESET = RadioStation(
    power_mode="components", power_w=5.0, cable_loss_db=0.0, antenna_gain_dbi=0.0
)
MOBILE_PRESET = RadioStation(
    power_mode="components", power_w=20.0, cable_loss_db=1.9, antenna_gain_dbi=2.15
)
FIXED_PRESET = RadioStation(
    power_mode="components", power_w=50.0, cable_loss_db=1.0, antenna_gain_dbi=6.0
)

RADIO_ANTENNA_HEIGHT_PRESETS_M = {
    "handheld": 2.0,
    "mobile": 2.0,
    "fixed": 8.0,
}


@dataclass(frozen=True)
class TerrainSample:
    distance_m: float
    lat: float
    lon: float
    elevation_m: float
    effective_terrain_m: float
    line_of_sight_m: float
    fresnel_radius_m: float
    clearance_m: float


@dataclass(frozen=True)
class DirectionResult:
    received_power_dbm: float
    link_margin_db: float
    quality_percent: float


@dataclass(frozen=True)
class RadioHorizonResult:
    distance_km: float
    line_of_sight: bool
    minimum_clearance_m: float
    minimum_fresnel_clearance_percent: float
    diffraction_loss_db: float
    free_space_loss_db: float
    endpoint_a_to_b: DirectionResult
    endpoint_b_to_a: DirectionResult
    quality_percent: float
    profile: tuple[TerrainSample, ...]


def distance_m(a: GeoPoint, b: GeoPoint) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat = lat2 - lat1
    dlon = math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def _interpolate(a: GeoPoint, b: GeoPoint, fraction: float) -> tuple[float, float]:
    # Relevant terrestrial paths are short enough that linear lat/lon interpolation is
    # well below the DEM's own approximately 30 m horizontal resolution.
    return a.lat + (b.lat - a.lat) * fraction, a.lon + (b.lon - a.lon) * fraction


def _knife_edge_loss_db(v: float) -> float:
    if v <= -0.78:
        return 0.0
    return 6.9 + 20.0 * math.log10(math.sqrt((v - 0.1) ** 2 + 1.0) + v - 0.1)


def _quality(margin_db: float) -> float:
    return max(0.0, min(100.0, margin_db * 5.0))


def fm_quality_label(quality_percent: float) -> str:
    """Human-readable FM voice-quality band for the link-margin percentage."""
    quality = max(0.0, min(100.0, quality_percent))
    if quality <= 0:
        return "keine Verbindung"
    if quality < 25:
        return "sehr unsicher, kaum verständlich"
    if quality < 50:
        return "schwach, stark verrauscht"
    if quality < 75:
        return "brauchbar, deutliches Rauschen"
    if quality < 100:
        return "gut, wenig Rauschen"
    return "sehr gut, modelliert rauschfrei"


def digital_quality_label(link_margin_db: float) -> str:
    """Digital voice cliff relative to the configured receiver sensitivity."""
    return "rechnerisch nutzbar" if link_margin_db >= 0 else "nicht nutzbar"


def calculate(
    point_a: GeoPoint,
    point_b: GeoPoint,
    station_a: RadioStation,
    station_b: RadioStation,
    frequency_mhz: float,
    elevations: ElevationSource,
    *,
    sample_spacing_m: float = 100.0,
) -> RadioHorizonResult:
    """Calculate reciprocal reachability and a terrain profile for two map points."""
    if frequency_mhz <= 0:
        raise ValueError("Frequency must be greater than zero")
    if sample_spacing_m <= 0:
        raise ValueError("Sample spacing must be greater than zero")
    total_distance = distance_m(point_a, point_b)
    if total_distance < 1.0:
        raise ValueError("The two points must be at least one meter apart")
    sample_count = min(2001, max(3, math.ceil(total_distance / sample_spacing_m) + 1))
    ground_a = elevations.elevation(point_a.lat, point_a.lon)
    ground_b = elevations.elevation(point_b.lat, point_b.lon)
    if ground_a is None or ground_b is None:
        raise ValueError("No terrain elevation is available for one or both endpoints")
    antenna_a = ground_a + point_a.antenna_height_m
    antenna_b = ground_b + point_b.antenna_height_m
    wavelength = LIGHT_SPEED_M_S / (frequency_mhz * 1_000_000.0)
    effective_radius = EARTH_RADIUS_M * EFFECTIVE_EARTH_RADIUS_FACTOR
    profile: list[TerrainSample] = []
    dominant_v = -math.inf
    minimum_clearance = math.inf
    minimum_fresnel_ratio = math.inf

    for index in range(sample_count):
        fraction = index / (sample_count - 1)
        lat, lon = _interpolate(point_a, point_b, fraction)
        ground = elevations.elevation(lat, lon)
        if ground is None:
            raise ValueError(f"No terrain elevation is available near {lat:.5f}, {lon:.5f}")
        d1 = total_distance * fraction
        d2 = total_distance - d1
        earth_bulge = d1 * d2 / (2.0 * effective_radius)
        los_height = antenna_a + (antenna_b - antenna_a) * fraction
        obstruction_height = ground + earth_bulge
        clearance = los_height - obstruction_height
        fresnel = math.sqrt(wavelength * d1 * d2 / total_distance) if d1 > 0 and d2 > 0 else 0.0
        if 0 < index < sample_count - 1:
            minimum_clearance = min(minimum_clearance, clearance)
            if fresnel > 0:
                minimum_fresnel_ratio = min(minimum_fresnel_ratio, clearance / fresnel)
                dominant_v = max(dominant_v, -math.sqrt(2.0) * clearance / fresnel)
        profile.append(
            TerrainSample(
                d1, lat, lon, ground, obstruction_height, los_height, fresnel, clearance
            )
        )

    diffraction_loss = _knife_edge_loss_db(dominant_v)
    distance_km = total_distance / 1000.0
    free_space_loss = 32.44 + 20.0 * math.log10(distance_km) + 20.0 * math.log10(frequency_mhz)

    def direction(tx: RadioStation, rx: RadioStation) -> DirectionResult:
        received = (
            tx.eirp_dbm() - free_space_loss - diffraction_loss + rx.receive_system_gain_db()
        )
        margin = received - rx.receiver_sensitivity_dbm
        return DirectionResult(received, margin, _quality(margin))

    a_to_b = direction(station_a, station_b)
    b_to_a = direction(station_b, station_a)
    return RadioHorizonResult(
        distance_km=distance_km,
        line_of_sight=minimum_clearance >= 0,
        minimum_clearance_m=minimum_clearance,
        minimum_fresnel_clearance_percent=minimum_fresnel_ratio * 100.0,
        diffraction_loss_db=diffraction_loss,
        free_space_loss_db=free_space_loss,
        endpoint_a_to_b=a_to_b,
        endpoint_b_to_a=b_to_a,
        quality_percent=min(a_to_b.quality_percent, b_to_a.quality_percent),
        profile=tuple(profile),
    )
