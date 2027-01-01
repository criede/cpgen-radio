"""Transmit power: each radio's levels in watts, the level a channel gets, and the level a
fixed station needs to reach a repeater.

`power_levels` on every radio model lists its PowerLevels, lowest first. Every writer asks
channel_power_level(); nothing else decides a channel's power (DECISIONS #719, #720)."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import log_levels
import radiohorizon

if TYPE_CHECKING:
    from codeplug import Codeplug, GeneratedChannel

# Codeplug.tx_power: each repeater of a fixed station's zone gets the lowest level that
# reaches it as well as the highest does (assign_automatic_levels()).
AUTOMATIC = "auto"
# Uplink margin over the repeater's receiver sensitivity a lower level must keep: 20 dB is
# Radio Horizon's 100 % quality (radiohorizon._quality()), plus 10 dB reserve for what the
# terrain model does not know (buildings, trees, a repeater less sensitive than assumed).
AUTOMATIC_MARGIN_DB = 30.0
# A geo zone of one point up to this radius is one place too, fixed station or not (owner: a
# 1 km zone around home kept 50 W to a repeater in sight). Beyond it the terrain at the
# sampled points says too little about the rest of the circle.
PLACE_RADIUS_KM = 2.0


@dataclass(frozen=True)
class PowerLevel:
    """One level as the radio names it, with its watts on VHF and UHF; None: not known.
    `vhf_max`/`uhf_max`: the highest watts a source gives where sources disagree (data sheet
    against a measurement, hardware variants of one model). A legal limit is checked against
    that, a link is calculated with the lower figure - each on its safe side."""

    key: str
    vhf: float | None = None
    uhf: float | None = None
    vhf_max: float | None = None
    uhf_max: float | None = None

    def watts(self, frequency_mhz: float) -> float | None:
        return self.vhf if frequency_mhz < 300 else self.uhf

    def highest_watts(self, frequency_mhz: float) -> float | None:
        highest = self.vhf_max if frequency_mhz < 300 else self.uhf_max
        return highest if highest is not None else self.watts(frequency_mhz)

    def text(self, bands: tuple[str, ...]) -> str:
        """The watts on the bands of a radio ("VHF 7 W, UHF 6 W"), one figure where both agree, empty
        without known watts."""
        shown = {}
        if "2m" in bands:
            shown["VHF"] = _range_text(self.vhf, self.vhf_max)
        if "70cm" in bands:
            shown["UHF"] = _range_text(self.uhf, self.uhf_max)
        shown = {band: text for band, text in shown.items() if text}
        if len(shown) == 2 and shown["VHF"] == shown["UHF"]:
            return shown["VHF"]
        return ", ".join(f"{band} {text}" for band, text in shown.items()) if len(bands) > 1 \
            else "".join(shown.values())


def _range_text(low: float | None, high: float | None) -> str:
    def one(watts: float) -> str:
        return f"{watts * 1000:g} mW" if watts < 1 else f"{watts:g} W"

    if low is None:
        return ""
    return one(low) if high is None or high <= low else f"{one(low)}–{one(high)}"


def same_watts(**levels: float | None) -> tuple[PowerLevel, ...]:
    """Levels with the same watts on both bands: same_watts(P1=0.05, P3=0.5)."""
    return tuple(PowerLevel(key, watts, watts) for key, watts in levels.items())


def level_keys(model: Any) -> list[str]:
    return [level.key for level in getattr(model, "power_levels", ())]


def supports_automatic(model: Any) -> bool:
    """AUTOMATIC needs the watts of every level on the radio's bands."""
    levels = getattr(model, "power_levels", ())
    frequencies = [mhz for band, mhz in (("2m", 145.0), ("70cm", 435.0)) if band in getattr(model, "bands", ())]
    return bool(levels and frequencies) and all(
        level.watts(mhz) is not None for level in levels for mhz in frequencies)


def chosen_power_level(model: Any, tx_power: str) -> str:
    """Codeplug.tx_power if the model has that level, else its highest one (the default; also
    after a change to a radio with other levels, and the upper bound with AUTOMATIC)."""
    levels = level_keys(model)
    return tx_power if tx_power in levels else levels[-1]


def channel_power_level(codeplug: Codeplug, model: Any, generated: GeneratedChannel | None = None) -> str:
    """The transmit power level a channel gets: the codeplug's own (with AUTOMATIC the one
    calculated for the channel), a non_amateur channel the legal one below it. Without
    `generated`: a channel the backend itself adds (APRS)."""
    if generated is not None:
        if generated.non_amateur:
            return low_power_step(
                model, generated.max_power_w, generated.repeater.tx_frequency, codeplug.tx_power).key
        if codeplug.tx_power == AUTOMATIC and generated.automatic_power_level:
            return chosen_power_level(model, generated.automatic_power_level)
    return chosen_power_level(model, codeplug.tx_power)


def low_power_step(model: Any, max_power_w: float | None, frequency_mhz: float, tx_power: str = "") -> PowerLevel:
    """The level of a non_amateur channel: the model's highest within `max_power_w`, else its
    lowest; never above the level chosen for the codeplug (`tx_power`)."""
    highest = level_keys(model).index(chosen_power_level(model, tx_power))
    steps = model.power_levels[:highest + 1]
    if max_power_w is not None:
        fitting = [step for step in steps
                   if (watts := step.highest_watts(frequency_mhz)) is not None and watts <= max_power_w + 1e-9]
        if fitting:
            return fitting[-1]
    return steps[0]


def _places(codeplug: Codeplug) -> dict[str, tuple[tuple[float, float], ...]]:
    """{geo zone name: points to calculate from} of the zones that are one place: a fixed
    station's own point; centre and rim of a circle up to PLACE_RADIUS_KM, where the level
    must do from the worst of them."""
    from codeplug import _KM_PER_DEGREE_LAT, enabled_geo_zone_entries, is_fixed_station_entry

    result = {}
    for entry in enabled_geo_zone_entries(codeplug.zone_filters):
        points = entry.get("points") or []
        if len(points) != 1:
            continue
        latitude, longitude = float(points[0][0]), float(points[0][1])
        places = [(latitude, longitude)]
        if not is_fixed_station_entry(entry):
            radius_km = float(entry.get("radius_km") or 0)
            if not 0 < radius_km <= PLACE_RADIUS_KM:
                continue
            north = radius_km / _KM_PER_DEGREE_LAT
            east = north / max(0.01, math.cos(math.radians(latitude)))
            places += [(latitude + north * math.cos(angle), longitude + east * math.sin(angle))
                       for angle in (math.radians(step * 45) for step in range(8))]
        result[str(entry.get("name"))] = tuple(places)
    return result


def _station_channels(
    codeplug: Codeplug,
) -> tuple[dict[int, tuple[GeneratedChannel, set[tuple[float, float]]]], int]:
    """({id(channel): (channel, station points)}, left out) of the channels used from single
    places (_places()) only. A channel also in a zone of another place (route, area, OV, Distrikt) is
    left out: it is used from there too. Country zones name no place and do not count."""
    from codeplug_analysis import zone_kind

    stations = _places(codeplug)
    result: dict[int, tuple[GeneratedChannel, set[tuple[float, float]]]] = {}
    elsewhere: set[int] = set()
    for zone in codeplug.zones if stations else ():
        kind = zone_kind(codeplug, zone.name)
        if kind not in ("geo", "dok", "distrikt"):
            continue
        points = stations.get(zone.content_key or "") if kind == "geo" else None
        for channel in zone.channels:
            if points is None:
                elsewhere.add(id(channel))
            else:
                result.setdefault(id(channel), (channel, set()))[1].update(points)
    return {key: value for key, value in result.items() if key not in elsewhere}, len(result.keys() & elsewhere)


def _needed_level(model: Any, repeater: Any, assumptions: Any, path_loss_db: float) -> str | None:
    """The lowest level whose uplink keeps AUTOMATIC_MARGIN_DB, None: none below the highest."""
    station = assumptions.radio_station
    if station.power_mode != "components":  # an ERP/EIRP figure says nothing about the antenna
        station = radiohorizon.RadioStation(power_mode="components")
    for level in model.power_levels[:-1]:
        watts = level.watts(repeater.tx_frequency)
        if not watts:
            continue
        received = (replace(station, power_w=watts).eirp_dbm() - path_loss_db
                    + assumptions.repeater_station.receive_system_gain_db())
        if received - assumptions.repeater_station.receiver_sensitivity_dbm >= AUTOMATIC_MARGIN_DB:
            return level.key
    return None


def assign_automatic_levels(
    codeplug: Codeplug, model: Any, assumptions: Any, elevations: Any,
    report: Callable[[str], None], check_cancel: Callable[[], None] = lambda: None,
) -> None:
    """Sets GeneratedChannel.automatic_power_level for a codeplug with tx_power AUTOMATIC. A
    channel keeps the highest level where nothing can be calculated: no single place, simplex,
    a repeater without a position of its own (none, or only estimated from its town)."""
    from radiohorizon_zones import _time_gated

    if codeplug.tx_power != AUTOMATIC:
        return
    if not supports_automatic(model):
        report(f"Automatic transmit power: the watts of {model.name}'s levels are not known; highest level everywhere.")
        return
    channels, shared = _station_channels(codeplug)
    if not channels and not shared:
        report("Automatic transmit power: no geo zone for one place (fixed station, or one point with a radius up to "
               f"{PLACE_RADIUS_KM:g} km); highest level everywhere.")
        return
    order = level_keys(model)
    failed = 0
    losses: dict[tuple, float | None] = {}
    due = _time_gated()

    def loss(point: tuple[float, float], repeater: Any) -> float | None:
        nonlocal failed
        key = (point, repeater.latitude, repeater.longitude, repeater.tx_frequency)
        if key not in losses:
            a = radiohorizon.GeoPoint(*point, assumptions.radio_height_m)
            b = radiohorizon.GeoPoint(repeater.latitude, repeater.longitude, assumptions.repeater_height_m)
            distance_km = max(0.001, radiohorizon.distance_m(a, b) / 1000)
            free_space = radiohorizon.free_space_loss_db(distance_km, repeater.tx_frequency)
            losses[key] = free_space
            # Terrain only adds loss: no profile for a repeater free space already rules out.
            if distance_km > 0.01 and _needed_level(model, repeater, assumptions, free_space) is not None:
                try:
                    result = radiohorizon.calculate(
                        a, b, assumptions.radio_station, assumptions.repeater_station,
                        repeater.tx_frequency, elevations, include_profile=False)
                    losses[key] = result.free_space_loss_db + result.diffraction_loss_db
                except Exception as exc:  # no elevation data: the highest level is always right
                    log_levels.log(f"Path to {repeater.callsign} not calculated: {exc}", level="DEBUG")
                    losses[key] = None
                    failed += 1
        return losses[key]

    def bearing(item: tuple[GeneratedChannel, set]) -> float:
        # Neighbouring paths share their elevation tiles; only a few are kept decoded.
        repeater, point = item[0].repeater, min(item[1])
        return math.atan2((repeater.latitude or 0) - point[0], (repeater.longitude or 0) - point[1])

    counts: Counter[str] = Counter()
    for done, (channel, points) in enumerate(sorted(channels.values(), key=bearing)):
        check_cancel()
        if due():
            report(f"Automatic transmit power: {done} of {len(channels)} channels …")
        repeater = channel.repeater
        level = order[-1]
        if (repeater.latitude is not None and repeater.longitude is not None and not repeater.location_estimated
                and repeater.tx_frequency != repeater.rx_frequency and not channel.non_amateur):
            needed = []
            for point in points:
                path_loss = loss(point, repeater)
                found = None if path_loss is None else _needed_level(model, repeater, assumptions, path_loss)
                needed.append(order.index(found) if found is not None else len(order) - 1)
            level = order[max(needed)]
        channel.automatic_power_level = level
        counts[level] += 1
    report("Automatic transmit power: "
           + ", ".join(f"{counts[key]} channels {key}" for key in order if counts[key])
           + (f"; {shared} channels also in zones of other places stay {order[-1]}" if shared else "")
           + (f"; {failed} paths without elevation data stay {order[-1]}" if failed else "") + ".")
