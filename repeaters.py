"""Source-agnostic Repeater model built by merging BrandMeister/radioid.net and RepeaterBook data, with zone-grouping helpers for codeplug generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from brandmeister import Brandmeister, BrandmeisterConfig
from repeaterbook import RepeaterBook, RepeaterBookConfig

# (low MHz, high MHz, band label), ordered low to high.
BANDS = [
    (1.8, 2.0, "160m"),
    (3.5, 4.0, "80m"),
    (7.0, 7.3, "40m"),
    (10.1, 10.15, "30m"),
    (14.0, 14.35, "20m"),
    (18.068, 18.168, "17m"),
    (21.0, 21.45, "15m"),
    (24.89, 24.99, "12m"),
    (28.0, 29.7, "10m"),
    (50.0, 54.0, "6m"),
    (70.0, 70.5, "4m"),
    (144.0, 148.0, "2m"),
    (219.0, 225.0, "1.25m"),
    (420.0, 450.0, "70cm"),
    (902.0, 928.0, "33cm"),
    (1240.0, 1300.0, "23cm"),
]

# Case-insensitive substrings that identify a network in radioid.net's
# free-text "ipsc_network" field or a RepeaterBook link-node column.
NETWORK_KEYWORDS = {
    "brandmeister": "BrandMeister",
    "dmr+": "DMR+",
    "dmrplus": "DMR+",
    "freedmr": "freeDMR",
    "ipsc2": "IPSC2",
    "ipsc": "IPSC",
    "xlx": "XLX",
    "funknetz": "FM-Funknetz",
    "tgif": "TGIF",
}

# Which mode each network tag belongs to, used by codeplug.py to label a channel by its
# network instead of its mode when the repeater is part of one. Keys detected via
# NETWORK_KEYWORDS/BrandMeister-device-presence above come from radioid.net's DMR-only
# "ipsc_network" field, hence "DMR" - including "FM-Funknetz" despite its name, since it's
# matched from that same DMR-specific field, not from an actual FM link system. EchoLink/
# IRLP/AllStar/WIRES-X come from RepeaterBook's analog link-node columns, hence "FM".
NETWORK_MODES = {
    "BrandMeister": "DMR",
    "DMR+": "DMR",
    "freeDMR": "DMR",
    "IPSC": "DMR",
    "IPSC2": "DMR",
    "XLX": "DMR",
    "TGIF": "DMR",
    "FM-Funknetz": "DMR",
    "EchoLink": "FM",
    "IRLP": "FM",
    "AllStar": "FM",
    "WIRES-X": "FM",
}

# Each country's conventional/primary IARU amateur-radio callsign prefix, used to label
# zones more compactly than the full country name (e.g. "DL" instead of "GERMANY" - matches
# how a real AnyTone Zone.CSV export named its own country zones, e.g. "DL-DB0A"). Many
# countries are allocated a whole block of prefixes (Germany: DA-DR) with individual
# stations spread across it, not just the one letter here - this is the single
# commonly-recognized "representative" prefix used to refer to the country's hams
# collectively, a best-effort reference table, not exhaustive. country_prefix() falls back
# to the full country name for anything not listed, so an unmapped country keeps working.
COUNTRY_PREFIXES = {
    "Germany": "DL",
    "Austria": "OE",
    "Switzerland": "HB9",
    "Liechtenstein": "HB0",
    "France": "F",
    "Italy": "I",
    "Spain": "EA",
    "Portugal": "CT",
    "Netherlands": "PA",
    "Belgium": "ON",
    "Luxembourg": "LX",
    "United Kingdom": "G",
    "Ireland": "EI",
    "Denmark": "OZ",
    "Norway": "LA",
    "Sweden": "SM",
    "Finland": "OH",
    "Iceland": "TF",
    "Poland": "SP",
    "Czech Republic": "OK",
    "Slovakia": "OM",
    "Hungary": "HA",
    "Slovenia": "S5",
    "Croatia": "9A",
    "Serbia": "YU",
    "Bosnia and Herzegovina": "E7",
    "Montenegro": "4O",
    "North Macedonia": "Z3",
    "Albania": "ZA",
    "Greece": "SV",
    "Bulgaria": "LZ",
    "Romania": "YO",
    "Moldova": "ER",
    "Ukraine": "UR",
    "Belarus": "EU",
    "Russia": "UA",
    "Estonia": "ES",
    "Latvia": "YL",
    "Lithuania": "LY",
    "Turkey": "TA",
    "Cyprus": "5B",
    "Malta": "9H",
    "Andorra": "C3",
    "Monaco": "3A",
    "San Marino": "T7",
    "Vatican": "HV",
    "United States": "K",
    "Canada": "VE",
    "Mexico": "XE",
    "Australia": "VK",
    "New Zealand": "ZL",
    "Japan": "JA",
    "South Korea": "HL",
    "China": "BY",
    "India": "VU",
    "Brazil": "PY",
    "Argentina": "LU",
    "South Africa": "ZS",
}


def country_prefix(country: str) -> str:
    """Return `country`'s conventional amateur-radio prefix (e.g. "DL" for "Germany"), or
    `country` itself if it isn't in COUNTRY_PREFIXES."""
    return COUNTRY_PREFIXES.get(country, country)

# RepeaterBook JSON field names, verified against a live authorized response.
RB_FREQUENCY = "Frequency"
RB_INPUT_FREQUENCY = "Input Freq"
RB_CALLSIGN = "Callsign"
RB_CITY = "Nearest City"
RB_STATE = "State"
RB_COUNTRY = "Country"
RB_LAT = "Lat"
RB_LON = "Long"
RB_PL_UPLINK = "PL"
RB_PL_DOWNLINK = "TSQ"
RB_FM_ANALOG = "FM Analog"
RB_DMR = "DMR"
RB_DMR_COLOR_CODE = "DMR Color Code"
RB_DSTAR = "D-Star"
RB_NXDN = "NXDN"
RB_P25 = "APCO P-25"
RB_YSF = "System Fusion"
RB_M17 = "M17"
RB_TETRA = "Tetra"
RB_ECHOLINK = "EchoLink Node"
RB_IRLP = "IRLP Node"
RB_ALLSTAR = "AllStar Node"
RB_WIRES = "Wires Node"
RB_NOTES = "Notes"
RB_ID = "Rptr ID"

FREQUENCY_MATCH_TOLERANCE_MHZ = 0.01


@dataclass
class Repeater:
    """All data needed to place one repeater into a codeplug."""

    callsign: str
    rx_frequency: float  # MHz, what the radio receives (repeater output)
    tx_frequency: float  # MHz, what the radio transmits (repeater input)
    band: str
    modes: set[str] = field(default_factory=set)  # e.g. {"FM", "DMR", "C4FM", "D-Star", "NXDN", "P25", "M17", "TETRA"}
    networks: set[str] = field(default_factory=set)  # e.g. {"BrandMeister", "DMR+", "EchoLink", "FM-Funknetz"}
    city: str = ""
    state: str = ""
    country: str = ""
    latitude: float | None = None
    longitude: float | None = None
    grid_square: str = ""
    color_code: int | None = None
    ctcss_uplink: float | None = None
    ctcss_downlink: float | None = None
    talkgroups: list[dict[str, Any]] = field(default_factory=list)
    notes: str = ""
    sources: dict[str, Any] = field(default_factory=dict)  # provenance, e.g. {"radioid": ..., "repeaterbook": ...}


@dataclass
class Zone:
    """A named group of repeaters for one page/zone in a codeplug."""

    name: str
    repeaters: list[Repeater]


def build_country_repeaters(
    country: str,
    brandmeister_config: BrandmeisterConfig | None = None,
    repeaterbook_config: RepeaterBookConfig | None = None,
    force_refresh: bool = False,
) -> list[Repeater]:
    """Return the unified repeater list for `country`, merging BrandMeister/radioid.net and RepeaterBook data.

    Every returned Repeater's `.country` is forced to `country` as passed in here, rather than
    trusting either source's own raw field: radioid.net's is a full name ("Germany") while
    RepeaterBook's is an ISO 3166-1 alpha-2 code ("DE"), so leaving them as-is would silently
    split one country's repeaters across two differently-spelled `.country` values.
    """
    digital_records = Brandmeister(brandmeister_config).get_country(country, force_refresh=force_refresh)
    analog_records = RepeaterBook(repeaterbook_config).get_country(country, force_refresh=force_refresh)

    repeaters = [r for r in (_from_radioid(record) for record in digital_records) if r]
    for record in analog_records:
        candidate = _from_repeaterbook(record)
        if candidate is None:
            continue
        existing = _find_match(repeaters, candidate)
        if existing is not None:
            _merge_into(existing, candidate)
        else:
            repeaters.append(candidate)
    for repeater in repeaters:
        repeater.country = country
    return repeaters


def zones_by_alphabet(repeaters: list[Repeater]) -> list[Zone]:
    """Group repeaters by the first letter of their callsign."""
    buckets: dict[str, list[Repeater]] = {}
    for repeater in repeaters:
        letter = repeater.callsign[:1].upper() if repeater.callsign else ""
        if not letter.isalpha():
            letter = "#"
        buckets.setdefault(letter, []).append(repeater)
    return [Zone(name, sorted(members, key=lambda r: r.callsign)) for name, members in sorted(buckets.items())]


def zones_by_region(repeaters: list[Repeater], precision: int = 4) -> list[Zone]:
    """Group repeaters by Maidenhead grid square prefix, as a proxy for geographic proximity."""
    buckets: dict[str, list[Repeater]] = {}
    for repeater in repeaters:
        key = repeater.grid_square[:precision] if repeater.grid_square else "unknown"
        buckets.setdefault(key, []).append(repeater)
    return [Zone(name, members) for name, members in sorted(buckets.items())]


def zones_by_mode(repeaters: list[Repeater]) -> list[Zone]:
    """Group repeaters by modulation; a multi-mode repeater appears in every matching zone."""
    buckets: dict[str, list[Repeater]] = {}
    for repeater in repeaters:
        for mode in repeater.modes or {"unknown"}:
            buckets.setdefault(mode, []).append(repeater)
    return [Zone(name, members) for name, members in sorted(buckets.items())]


def zones_by_band(repeaters: list[Repeater]) -> list[Zone]:
    """Group repeaters by band, ordered from lowest to highest frequency."""
    order = [label for _, _, label in BANDS] + ["unknown"]
    buckets: dict[str, list[Repeater]] = {}
    for repeater in repeaters:
        buckets.setdefault(repeater.band, []).append(repeater)
    return [Zone(name, buckets[name]) for name in order if name in buckets]


def zones_by_network(repeaters: list[Repeater]) -> list[Zone]:
    """Group repeaters by network; a repeater linked to multiple networks appears in every matching zone."""
    buckets: dict[str, list[Repeater]] = {}
    for repeater in repeaters:
        for network in repeater.networks or {"unknown"}:
            buckets.setdefault(network, []).append(repeater)
    return [Zone(name, members) for name, members in sorted(buckets.items())]


def _from_radioid(record: dict[str, Any]) -> Repeater | None:
    rx = _to_float(record.get("frequency"))
    if rx is None:
        return None
    offset = _to_float(record.get("offset"))
    tx = rx + offset if offset is not None else rx

    device = record.get("brandmeister") or {}
    networks = _networks_from_text(record.get("ipsc_network") or "")
    if device:
        networks.add("BrandMeister")

    lat, lon = _plausible_coordinates(_to_float(device.get("lat")), _to_float(device.get("lng")))

    return Repeater(
        callsign=_clean_callsign(record.get("callsign")),
        rx_frequency=rx,
        tx_frequency=tx,
        band=_band_for(rx),
        modes={"DMR"},
        networks=networks,
        city=record.get("city") or "",
        state=record.get("state") or "",
        country=record.get("country") or "",
        latitude=lat,
        longitude=lon,
        grid_square=_maidenhead(lat, lon) if lat is not None and lon is not None else "",
        color_code=_to_int(record.get("color_code")),
        talkgroups=record.get("talkgroups") or [],
        sources={"radioid": record.get("locator"), "brandmeister": device.get("id")},
    )


def _from_repeaterbook(record: dict[str, Any]) -> Repeater | None:
    rx = _to_float(record.get(RB_FREQUENCY))
    if rx is None:
        return None
    tx = _to_float(record.get(RB_INPUT_FREQUENCY))
    if tx is None:
        tx = rx

    lat, lon = _plausible_coordinates(_to_float(record.get(RB_LAT)), _to_float(record.get(RB_LON)))

    return Repeater(
        callsign=_clean_callsign(record.get(RB_CALLSIGN)),
        rx_frequency=rx,
        tx_frequency=tx,
        band=_band_for(rx),
        modes=_modes_from_repeaterbook(record),
        networks=_networks_from_repeaterbook(record),
        city=record.get(RB_CITY) or "",
        state=record.get(RB_STATE) or "",
        country=record.get(RB_COUNTRY) or "",
        latitude=lat,
        longitude=lon,
        grid_square=_maidenhead(lat, lon) if lat is not None and lon is not None else "",
        color_code=_to_int(record.get(RB_DMR_COLOR_CODE)),
        ctcss_uplink=_to_float(record.get(RB_PL_UPLINK)),
        ctcss_downlink=_to_float(record.get(RB_PL_DOWNLINK)),
        notes=record.get(RB_NOTES) or "",
        sources={"repeaterbook": record.get(RB_ID)},
    )


def _modes_from_repeaterbook(record: dict[str, Any]) -> set[str]:
    modes = set()
    if _truthy(record.get(RB_FM_ANALOG)):
        modes.add("FM")
    if _truthy(record.get(RB_DMR)):
        modes.add("DMR")
    if _truthy(record.get(RB_DSTAR)):
        modes.add("D-Star")
    if _truthy(record.get(RB_NXDN)):
        modes.add("NXDN")
    if _truthy(record.get(RB_P25)):
        modes.add("P25")
    if _truthy(record.get(RB_YSF)):
        modes.add("C4FM")
    if _truthy(record.get(RB_M17)):
        modes.add("M17")
    if _truthy(record.get(RB_TETRA)):
        modes.add("TETRA")
    return modes or {"FM"}


def _networks_from_repeaterbook(record: dict[str, Any]) -> set[str]:
    networks = set()
    if _has_node(record.get(RB_ECHOLINK)):
        networks.add("EchoLink")
    if _has_node(record.get(RB_IRLP)):
        networks.add("IRLP")
    if _has_node(record.get(RB_ALLSTAR)):
        networks.add("AllStar")
    if _has_node(record.get(RB_WIRES)):
        networks.add("WIRES-X")
    return networks


def _has_node(value: Any) -> bool:
    """RepeaterBook uses "0" (a truthy string) to mean "no node configured"."""
    return str(value).strip() not in ("", "0")


def _networks_from_text(text: str) -> set[str]:
    lowered = text.lower()
    return {tag for keyword, tag in NETWORK_KEYWORDS.items() if keyword in lowered}


def _find_match(repeaters: list[Repeater], candidate: Repeater) -> Repeater | None:
    if not candidate.callsign:
        return None
    for repeater in repeaters:
        if repeater.callsign != candidate.callsign:
            continue
        if abs(repeater.rx_frequency - candidate.rx_frequency) <= FREQUENCY_MATCH_TOLERANCE_MHZ:
            return repeater
    return None


def _merge_into(target: Repeater, extra: Repeater) -> None:
    target.modes |= extra.modes
    target.networks |= extra.networks
    target.city = target.city or extra.city
    target.state = target.state or extra.state
    target.country = target.country or extra.country
    if target.latitude is None:
        target.latitude = extra.latitude
        target.longitude = extra.longitude
        target.grid_square = extra.grid_square
    if target.color_code is None:
        target.color_code = extra.color_code
    if target.ctcss_uplink is None:
        target.ctcss_uplink = extra.ctcss_uplink
    if target.ctcss_downlink is None:
        target.ctcss_downlink = extra.ctcss_downlink
    target.notes = target.notes or extra.notes
    target.sources.update(extra.sources)


def _band_for(frequency_mhz: float) -> str:
    for low, high, label in BANDS:
        if low <= frequency_mhz <= high:
            return label
    return "unknown"


def _maidenhead(lat: float, lon: float, precision: int = 6) -> str:
    lon += 180
    lat += 90

    field_lon, lon = divmod(lon, 20)
    field_lat, lat = divmod(lat, 10)
    grid = chr(ord("A") + int(field_lon)) + chr(ord("A") + int(field_lat))

    square_lon, lon = divmod(lon, 2)
    square_lat, lat = divmod(lat, 1)
    grid += str(int(square_lon)) + str(int(square_lat))

    if precision <= 4:
        return grid

    subsquare_lon = int(lon * 12)
    subsquare_lat = int(lat * 24)
    grid += chr(ord("a") + subsquare_lon) + chr(ord("a") + subsquare_lat)
    return grid


def _plausible_coordinates(lat: float | None, lon: float | None) -> tuple[float | None, float | None]:
    """Treat the common (0, 0) "no location set" sentinel as missing data."""
    if lat == 0 and lon == 0:
        return None, None
    return lat, lon


def _clean_callsign(value: Any) -> str:
    return (value or "").strip().upper()


def _truthy(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("", "0", "no", "false", "n")


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
