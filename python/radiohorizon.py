"""Terrain-aware point-to-point amateur-radio reachability estimates.

The model intentionally returns an engineering estimate, not a coverage guarantee:
Copernicus DEM describes bare-earth terrain, not buildings, vegetation, local electrical
noise, feedline faults, antenna patterns, polarization mismatch, or weather - and, just as
importantly, no atmospheric ducting/temperature-inversion enhancement either, which is
itself a real, weather-dependent reason a marginal path can work sometimes but not always. It
combines free-space path loss, effective-Earth curvature (4/3 Earth radius), first-Fresnel-
zone clearance, and the ITU-R P.526 multiple-edge (Deygout) diffraction method - capped at
three edges with its own empirical correction, not an unbounded recursive knife-edge sum (see
_deygout_diffraction_loss_db()'s own docstring for why that distinction matters on a
many-ridge path). Both directions are evaluated because transmitter powers may differ.
"""

from __future__ import annotations

import math
import sys
import time
from dataclasses import dataclass
from typing import Protocol

import numpy as np

try:
    import numba as _numba
except ImportError:  # Source checkouts may run before requirements are installed.
    _numba = None


def _nogil_jit(function):
    if _numba is None:
        return function
    return _numba.njit(cache=not bool(getattr(sys, "frozen", False)), nogil=True)(function)

EARTH_RADIUS_M = 6_371_000.0
EFFECTIVE_EARTH_RADIUS_FACTOR = 4.0 / 3.0
LIGHT_SPEED_M_S = 299_792_458.0
ERP_TO_EIRP_DB = 2.15

# Named for TerrainProfileWidget's own legend (config_gui.py) - the diffraction method this
# module actually applies (see _deygout_diffraction_loss_db()'s own docstring): ITU-R P.526
# §4.5's own three-edge Deygout construction with its empirical multi-edge correction
# (L = J(vp) + T*[J(vt) + J(vr) + C]), not an unbounded recursive knife-edge sum.
DIFFRACTION_METHOD_LABEL = "ITU-R P.526 Mehrfachhindernis-Beugung (Deygout-Verfahren, 3 Kanten)"


class ElevationSource(Protocol):
    def elevation(self, lat: float, lon: float, force_refresh: bool = False) -> float | None: ...


@dataclass
class RadioHorizonTimings:
    """Optional low-overhead phase counters for bulk propagation profiling."""

    setup_ns: int = 0
    terrain_ns: int = 0
    geometry_ns: int = 0
    diffraction_ns: int = 0
    link_budget_ns: int = 0

    @property
    def total_ns(self) -> int:
        return (
            self.setup_ns + self.terrain_ns + self.geometry_ns
            + self.diffraction_ns + self.link_budget_ns
        )

    def add(self, other: "RadioHorizonTimings") -> None:
        self.setup_ns += other.setup_ns
        self.terrain_ns += other.terrain_ns
        self.geometry_ns += other.geometry_ns
        self.diffraction_ns += other.diffraction_ns
        self.link_budget_ns += other.link_budget_ns


def meters_to_mm(value_m: float) -> int:
    """Canonical millimetres for persisted/keyed heights; avoids float cache identities."""
    return int(round(float(value_m) * 1000.0))


def mm_to_meters(value_mm: int) -> float:
    return int(value_mm) / 1000.0


@dataclass(frozen=True, init=False)
class GeoPoint:
    lat: float
    lon: float
    antenna_height_mm: int

    def __init__(self, lat: float, lon: float, antenna_height_m: float = 1.5):
        object.__setattr__(self, "lat", float(lat))
        object.__setattr__(self, "lon", float(lon))
        object.__setattr__(self, "antenna_height_mm", meters_to_mm(antenna_height_m))

    @property
    def antenna_height_m(self) -> float:
        """Metre view for calculations and presentation; storage remains integer mm."""
        return mm_to_meters(self.antenna_height_mm)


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
DEFAULT_RADIO_ANTENNA_HEIGHT_PRESETS_M = {
    "handheld": 1.5,
    "mobile": 2.0,
    "balcony": 4.0,
    "roof": 8.0,
    "mast_10": 10.0,
    "mast_15": 15.0,
    "mast_20": 20.0,
    "mast_30": 30.0,
    "mast_40": 40.0,
}
# Backward-compatible module constant for callers that do not have a CpgenConfig. New
# configuration-aware code should call radio_antenna_height_presets().
RADIO_ANTENNA_HEIGHT_PRESETS_M = DEFAULT_RADIO_ANTENNA_HEIGHT_PRESETS_M


def radio_antenna_height_presets(settings: dict | None = None) -> dict[str, float]:
    """Return validated radio antenna-height presets from the global horizon settings."""
    raw = (settings or {}).get("radio_antenna_height_presets_m")
    if raw is None:
        return dict(DEFAULT_RADIO_ANTENNA_HEIGHT_PRESETS_M)
    if not isinstance(raw, dict) or not raw:
        raise ValueError("radio_antenna_height_presets_m must be a non-empty mapping")
    result = {}
    for raw_name, raw_height in raw.items():
        name = str(raw_name).strip()
        try:
            height = float(raw_height)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid antenna height for preset {name or raw_name!r}") from exc
        if not name or not math.isfinite(height) or not 0.1 <= height <= 500.0:
            raise ValueError(f"Invalid radio antenna-height preset {raw_name!r}: {raw_height!r}")
        result[name] = height
    return result


def resolve_radio_antenna_height(
    settings: dict | None, device_settings: dict | None,
) -> tuple[str, float]:
    """Resolve a saved preset key to one configured height, including legacy fallback."""
    presets = radio_antenna_height_presets(settings)
    device = device_settings or {}
    name = str(device.get("antenna_height_preset") or "handheld")
    if name == "fixed" and "roof" in presets:
        name = "roof"
    if name in presets:
        return name, presets[name]
    saved_height = float(device.get("antenna_height_m", 2.0))
    name = min(presets, key=lambda key: abs(presets[key] - saved_height))
    return name, presets[name]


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
    # True for a sample _deygout_diffraction_loss_db() actually used as a knife edge (its
    # own excess height contributed real diffraction loss, v > -0.78) - see
    # DIFFRACTION_METHOD_LABEL for the method name/reference this applies.
    diffraction_obstruction: bool = False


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
    beyond_geometric_horizon: bool = False
    geometric_horizon_km: float | None = None


def distance_m(a: GeoPoint, b: GeoPoint) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat = lat2 - lat1
    dlon = math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def distance_m_batch(
    lat: float, lon: float, other_lats: np.ndarray, other_lons: np.ndarray,
) -> np.ndarray:
    """Vectorized distance_m() from one fixed point to many - same haversine formula, just
    evaluated over numpy arrays instead of a Python-level loop/comparison-key calling
    distance_m() once per point. Exists because select_repeaters_for_zone() sorts a zone's
    entire support-cell set (can be well over a thousand cells) by distance to the
    candidate repeater for EVERY candidate it evaluates - confirmed live: with several
    hundred candidates, that is a genuinely large number of pure-Python trig calls, all
    GIL-bound (unlike this function's own array math, which numpy runs with the GIL
    released), so running many of select_repeaters_for_zone()'s own worker threads at once
    barely sped that part up at all - they were really just taking turns for the GIL rather
    than running concurrently."""
    lat1 = math.radians(lat)
    lats2 = np.radians(other_lats)
    dlat = lats2 - lat1
    dlon = np.radians(other_lons - lon)
    h = np.sin(dlat / 2) ** 2 + math.cos(lat1) * np.cos(lats2) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * np.arcsin(np.minimum(1.0, np.sqrt(h)))


def geometric_radio_horizon_distance_m(height_a_m: float, height_b_m: float) -> float:
    """Maximum unobstructed path from antenna heights over 4/3-effective Earth.

    Callers pass absolute heights (ground + antenna, above sea level), which are negative
    below sea level - confirmed live: open-pit mines around Leipzig made a zone's lowest
    support cell negative, and every candidate of that zone failed to plan ("Antenna
    heights must not be negative"). The reference sphere is then lowered to the lower
    endpoint: both heights grow, the horizon gets longer, so callers that reject beyond it
    stay conservative. No change while both heights are >= 0. Same in Rust
    (radiohorizon.rs)."""
    reference_m = min(0.0, height_a_m, height_b_m)
    height_a_m -= reference_m
    height_b_m -= reference_m
    effective_radius = EARTH_RADIUS_M * EFFECTIVE_EARTH_RADIUS_FACTOR
    return math.sqrt(2.0 * effective_radius * height_a_m) + math.sqrt(
        2.0 * effective_radius * height_b_m
    )


@_nogil_jit
def _knife_edge_loss_db(v: float) -> float:
    if v <= -0.78:
        return 0.0
    return 6.9 + 20.0 * math.log10(math.sqrt((v - 0.1) ** 2 + 1.0) + v - 0.1)


@_nogil_jit
def _best_diffraction_edge(
    crest_indices: np.ndarray, start_pos: int, end_pos: int,
    distances_m: np.ndarray, effective_heights_m: np.ndarray, wavelength_m: float,
) -> tuple[float, int]:
    """Finds the profile point (among crest_indices strictly between positions start_pos
    and end_pos) with the highest ITU-R P.526 diffraction parameter v against the DIRECT
    line between crest_indices[start_pos] and crest_indices[end_pos] - the same "best
    single edge for this sub-path" search _deygout_diffraction_loss_db() needs three times
    (once for the whole path's own principal edge, once each for the transmitter-/receiver-
    side secondary edge - see its own docstring). Returns (-inf, -1) if end_pos - start_pos
    < 2 (no point lies strictly between them, i.e. no edge on this sub-path at all)."""
    source_start = crest_indices[start_pos]
    source_end = crest_indices[end_pos]
    path_length = distances_m[source_end] - distances_m[source_start]
    best_v = -math.inf
    best_pos = -1
    for pos in range(start_pos + 1, end_pos):
        source_index = crest_indices[pos]
        d1 = distances_m[source_index] - distances_m[source_start]
        d2 = distances_m[source_end] - distances_m[source_index]
        line_height = effective_heights_m[source_start] + (
            effective_heights_m[source_end] - effective_heights_m[source_start]
        ) * d1 / path_length
        height = effective_heights_m[source_index] - line_height
        v = height * math.sqrt(2.0 * path_length / (wavelength_m * d1 * d2))
        if v > best_v:
            best_v = v
            best_pos = pos
    return float(best_v), best_pos


@_nogil_jit
def _deygout_diffraction_loss_db(
    distances_m: np.ndarray, effective_heights_m: np.ndarray, wavelength_m: float
) -> tuple[float, np.ndarray]:
    """ITU-R P.526 §4.5 "diffraction over multiple obstacles" - the official Deygout
    construction, capped at exactly three edges, with its own empirical correction for
    additional terrain roughness beyond those three:

        L = J(vp) + T * [J(vt) + J(vr) + C]   for vp > -0.78, else L = 0

    vp is the "principal edge" - the single profile point with the highest diffraction
    parameter v against the DIRECT line from the transmitter to the receiver (found via
    _best_diffraction_edge() over the whole path). vt/vr are the best secondary edges found
    the SAME way, but only within the transmitter-to-principal-edge and principal-edge-to-
    receiver sub-paths respectively (a "no edge on this side" sub-path, e.g. the principal
    edge sits right next to an endpoint, simply contributes J=0 there, not skipped). C = 10.0
    + 0.04*D (D = total path length in km) and T = 1.0 - exp(-J(vp)/6.0) - both from the
    Recommendation directly, confirmed against the actual ITU-R P.526-6 text (cross-checked
    web search + document fetch, since a subtly wrong coefficient here would be worse than no
    correction at all).

    An EARLIER version of this function instead recursively bisected into as many edges as
    there were terrain crests, summing each one's own full knife-edge loss - a legitimate,
    commonly cited variant of "the Deygout method", but NOT what ITU-R P.526 itself
    recommends, and known to overestimate loss once a path has 3 or more significant edges
    (exactly the "this real link works sometimes, but the calculator says 0%" case reported
    live over a ~57 km path with roughly ten separate ridges). The three-edge cap plus T/C
    correction is the Recommendation's own answer to that overestimation, not an ad-hoc
    loosening of the model.

    Only local terrain crests (crest_indices) are ever candidates for any of the three edges
    - treating every sample of the smooth effective-Earth bulge as a separate edge would
    manufacture loss from DEM sampling density alone.

    Also returns a same-length bool array, True at every index (into `distances_m`/
    `effective_heights_m`, i.e. the same indexing the caller's own terrain profile samples
    use) among the up-to-three edges that actually contributed real loss (v > -0.78) - see
    TerrainSample.diffraction_obstruction/DIFFRACTION_METHOD_LABEL, explicitly requested so
    TerrainProfileWidget's own chart can mark exactly which points diffraction was really
    computed at, not just which candidates were considered.
    """
    if len(distances_m) != len(effective_heights_m) or len(distances_m) < 2:
        raise ValueError("Diffraction profile needs matching distance and height samples")
    if wavelength_m <= 0:
        raise ValueError("Diffraction wavelength and sample spacing must be positive")
    for index in range(1, len(distances_m)):
        if distances_m[index] <= distances_m[index - 1]:
            raise ValueError("Diffraction wavelength and sample spacing must be positive")
    full_path_length = distances_m[-1] - distances_m[0]
    excess_heights = np.empty(len(distances_m), dtype=np.float64)
    for index in range(len(distances_m)):
        excess_heights[index] = (
            effective_heights_m[index] - effective_heights_m[0]
            - (effective_heights_m[-1] - effective_heights_m[0])
            * (distances_m[index] - distances_m[0]) / full_path_length
        )
    crest_index_list = [0]
    for index in range(1, len(effective_heights_m) - 1):
        if (
            excess_heights[index] > excess_heights[index - 1]
            and excess_heights[index] >= excess_heights[index + 1]
        ):
            crest_index_list.append(index)
    crest_index_list.append(len(effective_heights_m) - 1)
    crest_indices = np.empty(len(crest_index_list), dtype=np.int64)
    for i in range(len(crest_index_list)):
        crest_indices[i] = crest_index_list[i]

    obstruction_mask = np.zeros(len(distances_m), dtype=np.bool_)
    principal_v, principal_pos = _best_diffraction_edge(
        crest_indices, 0, len(crest_indices) - 1, distances_m, effective_heights_m, wavelength_m
    )
    if principal_pos == -1 or principal_v <= -0.78:
        return 0.0, obstruction_mask

    t_v, t_pos = _best_diffraction_edge(
        crest_indices, 0, principal_pos, distances_m, effective_heights_m, wavelength_m
    )
    r_v, r_pos = _best_diffraction_edge(
        crest_indices, principal_pos, len(crest_indices) - 1, distances_m, effective_heights_m, wavelength_m
    )
    j_p = _knife_edge_loss_db(principal_v)
    j_t = _knife_edge_loss_db(t_v) if t_pos != -1 else 0.0
    j_r = _knife_edge_loss_db(r_v) if r_pos != -1 else 0.0
    total_distance_km = (distances_m[-1] - distances_m[0]) / 1000.0
    correction_db = 10.0 + 0.04 * total_distance_km
    weight = 1.0 - math.exp(-j_p / 6.0)
    total_loss_db = j_p + weight * (j_t + j_r + correction_db)

    obstruction_mask[crest_indices[principal_pos]] = True
    if t_pos != -1 and j_t > 0.0:
        obstruction_mask[crest_indices[t_pos]] = True
    if r_pos != -1 and j_r > 0.0:
        obstruction_mask[crest_indices[r_pos]] = True
    return total_loss_db, obstruction_mask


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


def free_space_loss_db(distance_km: float, frequency_mhz: float) -> float:
    return 32.44 + 20.0 * math.log10(distance_km) + 20.0 * math.log10(frequency_mhz)


def calculate(
    point_a: GeoPoint,
    point_b: GeoPoint,
    station_a: RadioStation,
    station_b: RadioStation,
    frequency_mhz: float,
    elevations: ElevationSource,
    *,
    sample_spacing_m: float = 100.0,
    ground_a_m: float | None = None,
    ground_b_m: float | None = None,
    include_profile: bool = True,
    timings: RadioHorizonTimings | None = None,
) -> RadioHorizonResult:
    """Calculate reciprocal reachability and a terrain profile for two map points."""
    phase_started_ns = time.perf_counter_ns()
    if frequency_mhz <= 0:
        raise ValueError("Frequency must be greater than zero")
    if sample_spacing_m <= 0:
        raise ValueError("Sample spacing must be greater than zero")
    total_distance = distance_m(point_a, point_b)
    if total_distance < 1.0:
        raise ValueError("The two points must be at least one meter apart")
    distance_km = total_distance / 1000.0
    free_space_loss = free_space_loss_db(distance_km, frequency_mhz)
    ground_a = ground_a_m if ground_a_m is not None else elevations.elevation(point_a.lat, point_a.lon)
    ground_b = ground_b_m if ground_b_m is not None else elevations.elevation(point_b.lat, point_b.lon)
    if ground_a is None or ground_b is None:
        raise ValueError("No terrain elevation is available for one or both endpoints")
    # Endpoint heights share the cache's integer-millimetre identity. Interior DEM
    # samples are not cache keys and retain their source precision.
    ground_a = mm_to_meters(meters_to_mm(ground_a))
    ground_b = mm_to_meters(meters_to_mm(ground_b))
    geometric_horizon_m = geometric_radio_horizon_distance_m(
        ground_a + point_a.antenna_height_m, ground_b + point_b.antenna_height_m
    )
    if timings is not None:
        timings.setup_ns += time.perf_counter_ns() - phase_started_ns
    if total_distance > geometric_horizon_m:
        total_path_loss = 200.0

        def unreachable_direction(tx: RadioStation, rx: RadioStation) -> DirectionResult:
            received = tx.eirp_dbm() - total_path_loss + rx.receive_system_gain_db()
            return DirectionResult(received, received - rx.receiver_sensitivity_dbm, 0.0)

        return RadioHorizonResult(
            distance_km=distance_km,
            line_of_sight=False,
            minimum_clearance_m=-math.inf,
            minimum_fresnel_clearance_percent=-math.inf,
            diffraction_loss_db=total_path_loss - free_space_loss,
            free_space_loss_db=free_space_loss,
            endpoint_a_to_b=unreachable_direction(station_a, station_b),
            endpoint_b_to_a=unreachable_direction(station_b, station_a),
            quality_percent=0.0,
            profile=(),
            beyond_geometric_horizon=True,
            geometric_horizon_km=geometric_horizon_m / 1000.0,
        )
    sample_count = min(2001, max(3, math.ceil(total_distance / sample_spacing_m) + 1))
    antenna_a = ground_a + point_a.antenna_height_m
    antenna_b = ground_b + point_b.antenna_height_m
    wavelength = LIGHT_SPEED_M_S / (frequency_mhz * 1_000_000.0)
    effective_radius = EARTH_RADIUS_M * EFFECTIVE_EARTH_RADIUS_FACTOR

    # Vectorized: a profile can have up to 2001 samples, and radiohorizon_zones.py's bulk
    # zone-repeater selection calls this once per (repeater, support-point) pair - up to
    # hundreds of thousands of times for one zone. A plain per-sample Python loop, and
    # especially a separate elevation() call per sample (each with its own filesystem
    # ".missing"-marker stat and LRU-cache bookkeeping - see CopernicusDem.elevation()),
    # made that measurably slow. Same formulas as the original scalar loop, just evaluated
    # over numpy arrays and one batched elevation_profile() call instead of one per sample.
    # Linear lat/lon interpolation - relevant terrestrial paths are short enough that this
    # stays well below the DEM's own approximately 30 m horizontal resolution.
    fractions = np.linspace(0.0, 1.0, sample_count)
    lats = point_a.lat + (point_b.lat - point_a.lat) * fractions
    lons = point_a.lon + (point_b.lon - point_a.lon) * fractions
    batch_elevation = getattr(elevations, "elevation_profile", None)
    phase_started_ns = time.perf_counter_ns()
    if batch_elevation is not None:
        grounds = list(batch_elevation(list(zip(lats.tolist(), lons.tolist()))))
    else:
        grounds = [elevations.elevation(lat, lon) for lat, lon in zip(lats.tolist(), lons.tolist())]
    if timings is not None:
        timings.terrain_ns += time.perf_counter_ns() - phase_started_ns
    # A canonicalized H3 endpoint may deliberately use ground sampled at an exact external
    # location (the real repeater coordinates). Keep that exact endpoint height in both the
    # link geometry and the displayed profile.
    grounds[0] = ground_a
    grounds[-1] = ground_b
    for index, ground in enumerate(grounds):
        if ground is None:
            raise ValueError(f"No terrain elevation is available near {lats[index]:.5f}, {lons[index]:.5f}")
    phase_started_ns = time.perf_counter_ns()
    ground_array = np.asarray(grounds, dtype=float)
    invalid_heights = ~np.isfinite(ground_array)
    if invalid_heights.any():
        # Preserve the scalar conversion's rejection of NaN and infinity.
        meters_to_mm(float(ground_array[np.flatnonzero(invalid_heights)[0]]))

    d1 = total_distance * fractions
    d2 = total_distance - d1
    earth_bulge = d1 * d2 / (2.0 * effective_radius)
    los_height = antenna_a + (antenna_b - antenna_a) * fractions
    obstruction_height = ground_array + earth_bulge
    clearance = los_height - obstruction_height
    with np.errstate(invalid="ignore", divide="ignore"):
        fresnel = np.where((d1 > 0) & (d2 > 0), np.sqrt(wavelength * d1 * d2 / total_distance), 0.0)

    interior_clearance = clearance[1:-1]
    minimum_clearance = float(interior_clearance.min()) if interior_clearance.size else math.inf
    interior_fresnel = fresnel[1:-1]
    fresnel_mask = interior_fresnel > 0
    minimum_fresnel_ratio = (
        float((interior_clearance[fresnel_mask] / interior_fresnel[fresnel_mask]).min())
        if fresnel_mask.any() else math.inf
    )

    if timings is not None:
        timings.geometry_ns += time.perf_counter_ns() - phase_started_ns

    phase_started_ns = time.perf_counter_ns()
    diffraction_loss, diffraction_obstruction_mask = _deygout_diffraction_loss_db(
        d1,
        np.concatenate(([antenna_a], obstruction_height[1:-1], [antenna_b])),
        wavelength,
    )
    if timings is not None:
        timings.diffraction_ns += time.perf_counter_ns() - phase_started_ns

    profile = tuple(
        TerrainSample(
            float(d1[index]), float(lats[index]), float(lons[index]), float(ground_array[index]),
            float(obstruction_height[index]), float(los_height[index]), float(fresnel[index]),
            float(clearance[index]), bool(diffraction_obstruction_mask[index]),
        )
        for index in range(sample_count)
    ) if include_profile else ()
    phase_started_ns = time.perf_counter_ns()
    def direction(tx: RadioStation, rx: RadioStation) -> DirectionResult:
        received = (
            tx.eirp_dbm() - free_space_loss - diffraction_loss + rx.receive_system_gain_db()
        )
        margin = received - rx.receiver_sensitivity_dbm
        return DirectionResult(received, margin, _quality(margin))

    a_to_b = direction(station_a, station_b)
    b_to_a = direction(station_b, station_a)
    result = RadioHorizonResult(
        distance_km=distance_km,
        line_of_sight=minimum_clearance >= 0,
        minimum_clearance_m=minimum_clearance,
        minimum_fresnel_clearance_percent=minimum_fresnel_ratio * 100.0,
        diffraction_loss_db=diffraction_loss,
        free_space_loss_db=free_space_loss,
        endpoint_a_to_b=a_to_b,
        endpoint_b_to_a=b_to_a,
        quality_percent=min(a_to_b.quality_percent, b_to_a.quality_percent),
        profile=profile,
        geometric_horizon_km=geometric_horizon_m / 1000.0,
    )
    if timings is not None:
        timings.link_budget_ns += time.perf_counter_ns() - phase_started_ns
    return result
