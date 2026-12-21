"""Source-agnostic Repeater model built by merging BrandMeister/radioid.net and RepeaterBook data, with zone-grouping helpers for codeplug generation."""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field
from typing import Any

from brandmeister import COMPARABLE_FIELD_SEVERITY, Brandmeister, BrandmeisterConfig
from manual_channels import ManualChannels, ManualChannelsConfig
from repeaterbook import RepeaterBook, RepeaterBookBlockedError, RepeaterBookConfig
from repeatermapde import RepeaterMap, RepeaterMapConfig, RepeaterMapError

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

# Precise IARU Region 1 allocation per BANDS label above (not BANDS' own broad, multi-country
# range) - only for catching a TX frequency that has drifted outside the legal amateur
# allocation entirely (bad offset sign, bad source data, ...), never for picking a channel's
# nominal band label. See frequency_in_amateur_band().
_IARU_R1_BAND_EDGES_MHZ = {
    "160m": (1.810, 2.000), "80m": (3.500, 3.800), "40m": (7.000, 7.200),
    "30m": (10.100, 10.150), "20m": (14.000, 14.350), "17m": (18.068, 18.168),
    "15m": (21.000, 21.450), "12m": (24.890, 24.990), "10m": (28.000, 29.700),
    "6m": (50.000, 52.000), "4m": (70.000, 70.500), "2m": (144.000, 146.000),
    "70cm": (430.000, 440.000), "23cm": (1240.000, 1300.000),
}


def frequency_in_amateur_band(frequency_mhz: float, band: str | None = None) -> bool:
    """Whether `frequency_mhz` falls inside its own (or `band`'s, if given) precise IARU
    Region 1 allocation. `band` defaults to _band_for(frequency_mhz). A band with no known
    precise edge (not in _IARU_R1_BAND_EDGES_MHZ) never flags - only bands this table actually
    covers can fail, so an unrecognized/future band label is never a false positive."""
    edges = _IARU_R1_BAND_EDGES_MHZ.get(band if band is not None else _band_for(frequency_mhz))
    return edges is None or edges[0] <= frequency_mhz <= edges[1]


# Case-insensitive substrings that identify a network in radioid.net's
# free-text "ipsc_network" field or a RepeaterBook link-node column.
NETWORK_KEYWORDS = {
    "brandmeister": "BrandMeister",
    # radioid.net's own "ipsc_network" field is free text, not a fixed enum - "BM" (its own
    # abbreviation for BrandMeister) is in fact the single most common value seen in real
    # data, far outnumbering the spelled-out "Brandmeister"/"BrandMeister" - without this,
    # the large majority of genuinely BrandMeister-networked repeaters silently got an empty
    # `networks` set instead, excluding them from roaming zones/static-talkgroup reading/
    # anything else keyed on "BrandMeister" being present.
    "bm": "BrandMeister",
    "dmr+": "DMR+",
    "dmrplus": "DMR+",
    "dmr-plus": "DMR+",  # same real-world frequency as "dmrplus" above - hyphenated, common too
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

# A network tagged onto a NETWORK_MODES mode it doesn't actually require real hardware
# support for - only WIRES-X: it's a Yaesu System Fusion (C4FM) feature, but RepeaterBook's
# "Wires Node" link-node column (see _networks_from_repeaterbook()) is independent of the
# repeater's own YSF/C4FM mode flag, so NETWORK_MODES still attaches it to the plain "FM"
# channel. A device with no C4FM hardware at all can't meaningfully participate in WIRES-X
# regardless of that "FM" tagging - see codeplug._build_channels(), which excludes it there
# rather than mislabeling an ordinary FM channel as WIRES-X-specific.
NETWORK_REQUIRES_MODE = {"WIRES-X": "C4FM"}

# Short forms for an FM repeater's own link-node networks, used only when a single physical
# FM repeater is a member of MORE than one of them at once - codeplug._build_channels() then
# builds one combined channel instead of one per network (explicitly requested: "wenn ein FM
# relais in mehreren Netzen mitglied ist, dann nur einen Kanal erzeugen und die Netze
# abkürzen und ohne trennzeichen verketten, so dass sie in den Kanalnamen passen"), and
# concatenates these abbreviations with no separator to leave more of the channel name's
# limited length (16 chars on every current model) for the callsign/band prefix in front of
# it. A repeater on only one such network still gets its full, unabbreviated name (e.g.
# "DB0ABC-70ECHOLINK"), unaffected by this - see channel_name() in anytone.py/opengd77.py/
# hytera.py, all three sharing this same shape.
FM_NETWORK_ABBREVIATIONS = {
    "EchoLink": "EL",
    "IRLP": "IRLP",
    "AllStar": "AS",
    "WIRES-X": "WX",
}

# Fixed concatenation order for a combined FM channel's own multiple networks - explicitly
# requested: "wenn FM netzwerk im kanalbnamen zusammengefasst werden, dann sortierung immer
# echolink, allstar, irlp" - NOT alphabetical (which would put AllStar before EchoLink).
# WIRES-X isn't mentioned, so it - or any future FM network never added here - just sorts
# after these three, alphabetically among itself and any other stragglers.
_FM_NETWORK_ORDER = ("EchoLink", "AllStar", "IRLP")


def _fm_network_sort_key(network: str) -> tuple[int, str]:
    """Sort key implementing FM_NETWORK_ABBREVIATIONS' own fixed concatenation order (see
    _FM_NETWORK_ORDER) - a network in that list sorts by its own position there; anything
    else sorts after all of them, alphabetically among itself."""
    try:
        return (_FM_NETWORK_ORDER.index(network), "")
    except ValueError:
        return (len(_FM_NETWORK_ORDER), network)

# Each country's ISO 3166-1 alpha-2 code and conventional/primary IARU amateur-radio
# callsign prefix - (iso_code, ham_prefix). The prefix is used to label zones more
# compactly than the full country name (e.g. "DL" instead of "GERMANY" - matches how a
# real AnyTone Zone.CSV export named its own country zones, e.g. "DL-DB0A"); both let a
# "countries:" zone filter (see codeplug.py) be written as the full name, the ISO code, or
# the prefix. Many countries are allocated a whole block of ham prefixes (Germany: DA-DR)
# with individual stations spread across it, not just the one letter here - this is the
# single commonly-recognized "representative" prefix used to refer to the country's hams
# collectively. Best-effort reference table, not exhaustive - country_prefix()/
# normalize_country() fall back to the country name itself for anything not listed here,
# so an unmapped country keeps working, just without the shorthand forms.
COUNTRY_INFO = {
    "Germany": ("DE", "DL"),
    "Austria": ("AT", "OE"),
    "Switzerland": ("CH", "HB9"),
    "Liechtenstein": ("LI", "HB0"),
    "France": ("FR", "F"),
    "Italy": ("IT", "I"),
    "Spain": ("ES", "EA"),
    "Portugal": ("PT", "CT"),
    "Netherlands": ("NL", "PA"),
    "Belgium": ("BE", "ON"),
    "Luxembourg": ("LU", "LX"),
    "United Kingdom": ("GB", "G"),
    "Ireland": ("IE", "EI"),
    "Denmark": ("DK", "OZ"),
    "Norway": ("NO", "LA"),
    "Sweden": ("SE", "SM"),
    "Finland": ("FI", "OH"),
    "Iceland": ("IS", "TF"),
    "Poland": ("PL", "SP"),
    "Czech Republic": ("CZ", "OK"),
    "Slovakia": ("SK", "OM"),
    "Hungary": ("HU", "HA"),
    "Slovenia": ("SI", "S5"),
    "Croatia": ("HR", "9A"),
    "Serbia": ("RS", "YU"),
    "Bosnia and Herzegovina": ("BA", "E7"),
    "Montenegro": ("ME", "4O"),
    "North Macedonia": ("MK", "Z3"),
    "Albania": ("AL", "ZA"),
    "Greece": ("GR", "SV"),
    "Bulgaria": ("BG", "LZ"),
    "Romania": ("RO", "YO"),
    "Moldova": ("MD", "ER"),
    "Ukraine": ("UA", "UR"),
    "Belarus": ("BY", "EU"),
    "Russia": ("RU", "R"),
    "Estonia": ("EE", "ES"),
    "Latvia": ("LV", "YL"),
    "Lithuania": ("LT", "LY"),
    "Turkey": ("TR", "TA"),
    "Cyprus": ("CY", "5B"),
    "Malta": ("MT", "9H"),
    "Andorra": ("AD", "C3"),
    "Monaco": ("MC", "3A"),
    "San Marino": ("SM", "T7"),
    "Vatican": ("VA", "HV"),
    "United States": ("US", "K"),
    "Canada": ("CA", "VE"),
    "Mexico": ("MX", "XE"),
    "Australia": ("AU", "VK"),
    "New Zealand": ("NZ", "ZL"),
    "Japan": ("JP", "JA"),
    "South Korea": ("KR", "HL"),
    "China": ("CN", "BY"),
    "India": ("IN", "VU"),
    "Brazil": ("BR", "PY"),
    "Argentina": ("AR", "LU"),
    "South Africa": ("ZA", "ZS"),
}


def country_prefix(country: str) -> str:
    """Return `country`'s conventional amateur-radio prefix (e.g. "DL" for "Germany"), or
    `country` itself if it isn't in COUNTRY_INFO."""
    info = COUNTRY_INFO.get(country)
    return info[1] if info else country


def normalize_country(value: str) -> str:
    """Return the canonical country name for `value`, which may already be the full name,
    the country's amateur-radio prefix, or an ISO 3166-1 alpha-2 code - so a "countries:"
    zone filter (see codeplug.py) can be written in any of those forms. Checked in that
    order (full name, then ham prefix, then ISO code) since a handful of ISO codes and ham
    prefixes collide across different countries (e.g. "SM" is San Marino's ISO code and
    Sweden's ham prefix - resolved here as Sweden). Returns `value` unchanged if none of
    the three match any country in COUNTRY_INFO.
    """
    folded = value.strip().casefold()
    for name in COUNTRY_INFO:
        if name.casefold() == folded:
            return name
    for name, (_iso_code, prefix) in COUNTRY_INFO.items():
        if prefix.casefold() == folded:
            return name
    for name, (iso_code, _prefix) in COUNTRY_INFO.items():
        if iso_code.casefold() == folded:
            return name
    return value


# Station allocations, not COUNTRY_INFO's representative zone labels: PI belongs
# to the Netherlands, SR to Poland, and DA through DR to Germany. Source:
# https://www.itu.int/gladapp/Allocation/CallSigns (Appendix 42, checked 2026-09-06).
# HB0 is Liechtenstein's amateur allocation within the shared HB series.
# Deliberately limited to identifiable fixed-station prefixes; unknown/portable
# calls must not silently acquire the country of the current download request.
_STATION_COUNTRIES = tuple((re.compile(r"^(?:" + pattern + r")\d"), country) for country, pattern in {
    "Germany": "D[A-R]", "Austria": "OE", "Switzerland": "HB|HE",
    "France": "F[A-Z]?|H[W-Y]|T[HKMOPQVWX]",
    "Italy": "I[A-Z]?", "Spain": "E[A-H]|A[M-O]", "Portugal": "C[Q-U]",
    "Netherlands": "P[A-I]", "Belgium": "O[N-T]", "Luxembourg": "LX",
    "United Kingdom": "[GM][A-Z]?|2[A-Z]", "Ireland": "E[IJ]",
    "Denmark": "O[U-Z]|5[PQ]|XP", "Norway": "L[A-N]|J[WX]|3Y",
    "Sweden": "S[A-M]|[78]S", "Finland": "O[F-J]", "Iceland": "TF",
    "Poland": "S[N-R]|HF|3Z", "Czech Republic": "O[KL]", "Slovakia": "OM",
    "Hungary": "H[AG]", "Slovenia": "S5", "Croatia": "9A",
    "Serbia": "Y[TU]", "Bosnia and Herzegovina": "E7", "Montenegro": "4O",
    "North Macedonia": "Z3", "Albania": "ZA", "Greece": "S[V-Z]|J4",
    "Bulgaria": "LZ", "Romania": "Y[O-R]", "Moldova": "ER",
    "Ukraine": "E[M-O]|U[R-Z]", "Belarus": "E[U-W]", "Russia": "R[A-Z]?|U[A-I]",
    "Estonia": "ES", "Latvia": "YL", "Lithuania": "LY", "Turkey": "T[A-C]",
    "Cyprus": "5B|C4|H2|P3", "Malta": "9H", "Andorra": "C3",
    "Monaco": "3A", "San Marino": "T7", "Vatican": "HV",
    "United States": "[KNW][A-Z]?|A[A-L]", "Canada": "C[F-KYZ]|V[A-GOXY]|X[J-O]",
    "Mexico": "X[A-I]|4[A-C]|6[D-J]", "Australia": "V[H-NZ]|AX",
    "New Zealand": "Z[K-M]", "Japan": "J[A-S]|[78][J-N]", "South Korea": "HL|D[ST7-9]|6[K-N]",
    "China": "B[A-Z]?|3[H-U]|XS", "India": "V[T-W]|A[T-W]|8[T-Y]",
    "Brazil": "P[P-Y]|Z[V-Z]", "Argentina": "L[O-W2-9]|A[YZ]", "South Africa": "Z[R-U]|S8",
}.items())


def country_from_station_callsign(callsign: str) -> str | None:
    """Country of a fixed repeater lacking source country metadata; never guess DL."""
    call = callsign.strip().upper()
    if "/" in call:
        return None
    # HB0 is a distinct amateur allocation within the shared HB series.
    if re.match(r"HB0[A-Z]", call):
        return "Liechtenstein"
    return next((country for pattern, country in _STATION_COUNTRIES if pattern.match(call)), None)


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
    # A personal BrandMeister hotspot (see hotspot_repeaters()), not a shared community
    # repeater - excluded from the automatic country/prefix zones (see codeplug.py), only
    # ever included via an explicit "hotspot_zones:" callsign list.
    is_hotspot: bool = False
    # True for a 25kHz-wide analog channel, same meaning and same project-wide 12.5kHz
    # default as codeplug.GeneratedChannel.wide_band (which this feeds - see
    # codeplug._build_channels()); ignored for digital channels. None of the live sources
    # (BrandMeister/radioid.net, RepeaterBook, repeatermap.de) report real channel spacing,
    # so this is only ever set by manual_channels.py (ManualChannelSpec.wide_band).
    wide_band: bool = False
    # True when latitude/longitude were NOT reported by any source but estimated by
    # geocoding `city` inside the country implied by the callsign prefix (see
    # estimate_missing_locations()) - city-level accuracy only; maps draw such a repeater as
    # a square instead of a circle.
    location_estimated: bool = False


@dataclass
class Zone:
    """A named group of repeaters for one page/zone in a codeplug."""

    name: str
    repeaters: list[Repeater]


def build_country_repeaters(
    country: str,
    brandmeister_config: BrandmeisterConfig | None = None,
    repeaterbook_config: RepeaterBookConfig | None = None,
    repeatermap_config: RepeaterMapConfig | None = None,
    manual_channels_config: ManualChannelsConfig | None = None,
    force_refresh: bool = False,
) -> list[Repeater]:
    """Return the unified repeater list for `country`, merging BrandMeister/radioid.net,
    RepeaterBook, repeatermap.de and manual_channels.py data.

    Every returned Repeater's `.country` is forced to `country` as passed in here, rather than
    trusting either source's own raw field: radioid.net's is a full name ("Germany") while
    RepeaterBook's is an ISO 3166-1 alpha-2 code ("DE"), so leaving them as-is would silently
    split one country's repeaters across two differently-spelled `.country` values.

    If RepeaterBook is blocked (RepeaterBookBlockedError: rate limit or rejected token/User-Agent - it already falls back
    to stale cache first, so this only triggers when there's no cache at all for `country`),
    continues without it rather than losing every other source too - a warning is issued, not
    an exception, so a whole multi-country run doesn't abort over one source. repeatermap.de
    (see repeatermapde.RepeaterMap.get_country() - filters its shared response by station
    country before merging; empty without a configured api_token) is merged the same tolerant way: a
    genuine fetch failure (RepeaterMapError) is warned about, not fatal. manual_channels.py's
    own entries (see ManualChannels.get_country()) never fail this way - they're already
    fully specified in the config itself, nothing to fetch or fail.

    Cross-source merging (BrandMeister/radioid.net, RepeaterBook, repeatermap.de) uses the
    same _cluster_by_source() grouping compare_country_channels() reports on, then collapses
    each group into one Repeater via _resolve_group(): if a single source lists the same
    callsign at several genuinely different frequencies (e.g. a 2m and a 70cm repeater
    sharing one callsign), each becomes its own channel - _cluster_by_source() never puts
    two of one source's own entries in the same group; if multiple sources disagree about
    the same real channel's rx_frequency/tx_frequency/color_code, exactly one channel is
    still produced. Normally, a disputed value comes from the highest-priority source
    (_SOURCE_PRIORITY: radioid.net/BrandMeister, then repeatermap.de, then RepeaterBook).
    For an exact RX/TX reversal, a source majority chooses the orientation; a tie chooses the
    higher receiver/output frequency. manual_channels.py entries are still merged afterward
    via the older, tighter _find_match()/_merge_into() (exact callsign + near-exact
    frequency) - a manual entry is meant to enrich/correct one already-known channel or add
    a genuinely new one, not to participate in the wider cross-source disagreement
    resolution above.
    """
    country = normalize_country(country)
    digital_records = Brandmeister(brandmeister_config).get_country(country, force_refresh=force_refresh)
    try:
        analog_records = RepeaterBook(repeaterbook_config).get_country(country, force_refresh=force_refresh)
    except RepeaterBookBlockedError as exc:
        warnings.warn(f"{exc} Continuing without repeaterbook.com data for {country!r}.")
        analog_records = []
    try:
        map_records = RepeaterMap(repeatermap_config).get_country(country, force_refresh=force_refresh)
    except RepeaterMapError as exc:
        warnings.warn(f"{exc} Continuing without repeatermap.de data for {country!r}.")
        map_records = []
    manual_repeaters = ManualChannels(manual_channels_config).get_country(country)

    per_source: dict[str, list[Repeater]] = {"radioid": [], "repeaterbook": [], "repeatermap": []}
    for record in digital_records:
        repeater = _from_radioid(record)
        if repeater is not None:
            per_source["radioid"].append(repeater)
    for record in analog_records:
        repeater = _from_repeaterbook(record)
        if repeater is not None:
            per_source["repeaterbook"].append(repeater)
    for record in map_records:
        repeater = _from_repeatermap(record)
        if repeater is not None:
            per_source["repeatermap"].append(repeater)
    per_source = {source: _dedupe_source_repeaters(repeaters) for source, repeaters in per_source.items()}

    repeaters = [_resolve_group(group) for group in _cluster_by_source(per_source)]

    for candidate in manual_repeaters:
        # Already a full Repeater (ManualChannelSpec.to_repeater()), not a raw record
        # needing a _from_X() conversion first - but still worth matching against what's
        # already here, in case a manual entry is meant to enrich/correct a repeater the
        # live sources already found (same callsign+frequency) rather than add a new one.
        existing = _find_match(repeaters, candidate)
        if existing is not None:
            _merge_into(existing, candidate)
        else:
            repeaters.append(candidate)
    for repeater in repeaters:
        repeater.country = country
    return repeaters


# Grouping tolerance for compare_country_channels() only - deliberately much wider than
# FREQUENCY_MATCH_TOLERANCE_MHZ's own 0.01: the whole point of the comparison view is
# catching "same real repeater, one source has a wrong/rounded/stale frequency", which
# build_country_repeaters()'s own tight tolerance would instead treat as two unrelated
# repeaters and silently list twice, never surfacing the disagreement at all.
CHANNEL_COMPARISON_FREQUENCY_TOLERANCE_MHZ = 0.5


@dataclass
class ChannelConflict:
    """One specific disagreement within a ChannelComparison group. `severity`: "critical"
    (RX/TX frequency, an RX/TX reversal, or color code with NO source majority - nothing
    tips the scale toward any one value, would put a real channel on the wrong dial
    position or DMR color code, "sehr schlecht"), "medium" (the same three, but a strict
    source majority exists - see _majority_value()/_swapped_frequency_orientations() - a
    resolvable disagreement, still worth a human's attention but less alarming than an
    unresolvable one), or "low" (a harmless, easily-corrected quirk - callsign spelling/
    suffix, city name). This severity is purely for ChannelComparison's own review display -
    build_country_repeaters()'s real merge (_resolve_group()) is unaffected by any of this
    except the RX/TX-reversal case, which already had its own majority-based resolution
    before this field existed."""

    field: str
    severity: str
    description: str


@dataclass
class ChannelComparison:
    """One real-world channel as reported by one or more sources (radioid.net/BrandMeister,
    RepeaterBook, repeatermap.de), grouped by compare_country_channels(). `per_source` has
    one entry per source that reported this channel at all - a channel only one source
    knows about has exactly one entry and, structurally, can never have a conflict (nothing
    to disagree with). `warnings` are informational notes that deliberately do NOT count as
    conflicts and don't affect `severity` - e.g. the same source listing this callsign again
    at a different frequency (two genuinely different channels sharing one callsign, not a
    disagreement about either one)."""

    callsign: str
    country: str
    per_source: dict[str, Repeater]
    conflicts: list[ChannelConflict]
    warnings: list[str] = field(default_factory=list)

    _SEVERITY_ORDER = {"critical": 3, "medium": 2, "low": 1}

    @property
    def severity(self) -> str:
        if not self.conflicts:
            return "none"
        return max(self.conflicts, key=lambda c: self._SEVERITY_ORDER[c.severity]).severity


def _base_callsign(callsign: str) -> str:
    """Strips a trailing "-something" suffix (module/site marker, e.g. "DB0XX-1" ->
    "DB0XX") - used only to still group two sources' records together for comparison even
    when they disagree on the exact suffix (itself then surfaced as a "low" conflict), not
    to change any Repeater's own stored callsign."""
    return callsign.split("-", 1)[0].strip().upper()


def _strip_harmless_callsign_suffix(callsign: str) -> str:
    """Strips a trailing "-L"/"-R" suffix (case-insensitive) - a routine cross-band-link
    marker (the linked/repeated side of a cross-band repeater), not a real disagreement
    about which repeater this is - see _compare_group()'s own callsign comparison, the only
    caller. Never changes any Repeater's own stored callsign."""
    if callsign[-2:].upper() in ("-L", "-R"):
        return callsign[:-2]
    return callsign


def _dedupe_source_repeaters(source_repeaters: list[Repeater]) -> list[Repeater]:
    """Collapses one source's own raw records that describe the same real channel (same
    callsign, rx_frequency within FREQUENCY_MATCH_TOLERANCE_MHZ) into one, via the same
    _find_match()/_merge_into() this module always used for cross-source merging - some
    sources have their own internal data-quality quirk of listing one physical repeater's
    different digital modes as separate rows at the identical frequency (observed in
    RepeaterBook), rather than one row with several mode flags set. Deliberately much
    tighter than CHANNEL_COMPARISON_FREQUENCY_TOLERANCE_MHZ (the cross-source clustering
    tolerance _cluster_by_source() itself uses) - two of one source's own records at
    genuinely different frequencies are always kept apart; _cluster_by_source()'s own "at
    most one entry per source per cluster" rule relies on this having already run, so a
    real second channel at that site doesn't get silently merged away."""
    deduped: list[Repeater] = []
    for repeater in source_repeaters:
        existing = _find_match(deduped, repeater)
        if existing is not None:
            _merge_into(existing, repeater)
        else:
            deduped.append(repeater)
    return deduped


def _cluster_by_source(per_source: dict[str, list[Repeater]]) -> list[dict[str, Repeater]]:
    """Groups each source's own repeaters into "same real channel" clusters - by base
    callsign (_base_callsign() - tolerates a differing/missing "-suffix" across sources)
    plus rx_frequency proximity (CHANNEL_COMPARISON_FREQUENCY_TOLERANCE_MHZ). A cluster
    holds at most one entry per source: if a source's own list has the same callsign again
    at a genuinely different frequency (a real second channel at that site, not just
    imprecise data), it becomes its own separate cluster instead of colliding with the
    first - so a source that itself lists several real channels under one callsign never
    loses any of them here, regardless of what build_country_repeaters()/
    compare_country_channels() do with the result afterward. Shared by both: the merge
    build_country_repeaters() performs on top and the (read-only) comparison
    compare_country_channels() reports are two different uses of the exact same grouping."""
    by_base: dict[str, list[tuple[str, Repeater]]] = {}
    for source_name, source_repeaters in per_source.items():
        for repeater in source_repeaters:
            if not repeater.callsign:
                continue
            by_base.setdefault(_base_callsign(repeater.callsign), []).append((source_name, repeater))

    groups: list[dict[str, Repeater]] = []
    for entries in by_base.values():
        groups.extend(_cluster_bucket(entries))
    return groups


def _cluster_bucket(entries: list[tuple[str, Repeater]]) -> list[dict[str, Repeater]]:
    """Clusters one base-callsign bucket's (source, repeater) entries by repeatedly merging
    whichever still-unmerged pair is CLOSEST in rx_frequency first (single-linkage
    agglomerative, distance-capped at CHANNEL_COMPARISON_FREQUENCY_TOLERANCE_MHZ, refusing
    to merge two clusters that would end up with two entries from the same source) - not
    simple left-to-right processing order, which can misassign a source's entry to the
    WRONG one of another source's several same-base-callsign entries just because it
    happened to be considered first. E.g. radioid.net reporting DB0BRO at both 439.1375 and
    439.4375 (two real DMR repeaters at one site) alongside RepeaterBook's own three nearby
    entries (439.0375 FM-only, 439.1375 FM+DMR, 439.4375 D-Star+P25) - naive left-to-right
    matching can pair radioid's 439.1375 with RepeaterBook's 439.0375 (0.1 MHz away) purely
    because it was checked first, even though RepeaterBook's own 439.1375 (0.0 MHz away, an
    exact match) is sitting right there; nearest-first always finds that exact pair before
    ever considering the merely-close one."""
    clusters: list[dict[str, Repeater]] = [{source: repeater} for source, repeater in entries]
    while True:
        best_pair = None  # (match_kind, distance, i, j)
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if set(clusters[i]) & set(clusters[j]):
                    continue  # would give the merged cluster two entries from one source
                matches = [
                    _cluster_pair_score(a, b)
                    for a in clusters[i].values() for b in clusters[j].values()
                ]
                matches = [match for match in matches if match is not None]
                if matches:
                    match_kind, distance = min(matches)
                    candidate = (match_kind, distance, i, j)
                    if best_pair is None or candidate < best_pair:
                        best_pair = candidate
        if best_pair is None:
            break
        _match_kind, _distance, i, j = best_pair
        clusters[i].update(clusters[j])
        del clusters[j]
    return clusters


def _frequencies_are_swapped(first: Repeater, second: Repeater) -> bool:
    """True only for the same unordered pair written in opposite RX/TX directions.
    This is deliberately much stricter than normal comparison clustering, so genuinely
    different same-callsign channels cannot be mistaken for a source-direction typo."""
    return (
        abs(first.rx_frequency - second.tx_frequency) <= FREQUENCY_MATCH_TOLERANCE_MHZ
        and abs(first.tx_frequency - second.rx_frequency) <= FREQUENCY_MATCH_TOLERANCE_MHZ
    )


def _cluster_pair_score(first: Repeater, second: Repeater) -> tuple[int, float] | None:
    """Sort key for one cross-source clustering candidate. Ordinary RX matches win over
    reversed-pair matches when both would be possible for a callsign with multiple sites."""
    rx_distance = abs(first.rx_frequency - second.rx_frequency)
    if rx_distance <= CHANNEL_COMPARISON_FREQUENCY_TOLERANCE_MHZ:
        return (0, rx_distance)
    if _frequencies_are_swapped(first, second):
        return (1, max(
            abs(first.rx_frequency - second.tx_frequency),
            abs(first.tx_frequency - second.rx_frequency),
        ))
    return None


# Priority order for resolving a disputed field (rx_frequency, tx_frequency, color_code)
# when multiple sources contribute to the same _cluster_by_source() group and disagree -
# see _resolve_group(). "radioid" already includes BrandMeister's own device-registry
# enrichment (_from_radioid()'s own `device` argument), so a separate "brandmeister" tier
# isn't meaningful here - there's no field this module ever prefers BrandMeister's own raw
# value for over radioid.net's (see brandmeister.Brandmeister._build(), which only lets
# BrandMeister contribute lat/lon/network membership, never frequency/color_code).
_SOURCE_PRIORITY = ["radioid", "repeatermap", "repeaterbook"]


def _majority_value(values: dict[str, Any], tolerance: float = 0.0) -> tuple[Any, list[str]] | None:
    """Buckets `values` (source -> a disputed field's own value, e.g. rx_frequency or
    color_code) into groups of mutually-agreeing sources (within `tolerance` for a numeric
    field, exact equality for one like color_code where 0 is passed) - the same "does this
    source agree with that one" test _swapped_frequency_orientations() already uses via
    FREQUENCY_MATCH_TOLERANCE_MHZ. Returns (majority_value, agreeing_sources) only if the
    largest bucket is STRICTLY bigger than every other one - a real majority, not a
    plurality tied with another bucket - or None otherwise (only one source contributed at
    all, or every bucket ties, e.g. 2 sources disagreeing 1-1, or 3 sources each reporting a
    different value 1-1-1). Mirrors _resolved_frequency_primary()'s own same/reversed
    majority check, generalized to more than two buckets and to non-frequency fields."""
    buckets: list[tuple[Any, list[str]]] = []
    for source, value in values.items():
        for bucket_value, sources in buckets:
            agrees = abs(bucket_value - value) <= tolerance if tolerance else bucket_value == value
            if agrees:
                sources.append(source)
                break
        else:
            buckets.append((value, [source]))
    if len(buckets) < 2:
        return None
    buckets.sort(key=lambda bucket: len(bucket[1]), reverse=True)
    if len(buckets[0][1]) > len(buckets[1][1]):
        return buckets[0]
    return None


def _swapped_frequency_orientations(group: dict[str, Repeater]) -> tuple[list[str], list[str]] | None:
    """Split a group into its two exact RX/TX orientations, or return None unless every
    source reports the same unordered pair and at least one source reverses it."""
    ordered_sources = [source for source in _SOURCE_PRIORITY if source in group]
    ordered_sources.extend(sorted(set(group) - set(ordered_sources)))
    baseline = group[ordered_sources[0]]
    same, reversed_sources = [], []
    for source in ordered_sources:
        repeater = group[source]
        if (
            abs(repeater.rx_frequency - baseline.rx_frequency) <= FREQUENCY_MATCH_TOLERANCE_MHZ
            and abs(repeater.tx_frequency - baseline.tx_frequency) <= FREQUENCY_MATCH_TOLERANCE_MHZ
        ):
            same.append(source)
        elif _frequencies_are_swapped(baseline, repeater):
            reversed_sources.append(source)
        else:
            return None
    return (same, reversed_sources) if same and reversed_sources else None


def _resolved_frequency_primary(group: dict[str, Repeater], ordered: list[Repeater]) -> Repeater:
    """Select frequency orientation by a proven reversal majority, falling back to the
    higher RX/output frequency only for an exact tie; unrelated disagreements retain source
    priority through `ordered`."""
    orientations = _swapped_frequency_orientations(group)
    if orientations is None:
        return ordered[0]
    same, reversed_sources = orientations
    if len(same) != len(reversed_sources):
        winning_sources = set(same if len(same) > len(reversed_sources) else reversed_sources)
        return next(group[source] for source in _SOURCE_PRIORITY if source in winning_sources)
    return max(group.values(), key=lambda repeater: repeater.rx_frequency)


def _resolve_group(group: dict[str, Repeater]) -> Repeater:
    """Collapse one _cluster_by_source() group (one or more sources' own record of the same
    real channel) into a single Repeater for build_country_repeaters(). Each disputed field
    (rx_frequency, tx_frequency, color_code, ctcss_uplink, ctcss_downlink, latitude/
    longitude) takes the value from the highest-_SOURCE_PRIORITY source that has one at
    all - covering both "sources disagree" (the higher-priority source's own value wins,
    the lower-priority one is discarded) and "the highest-priority source doesn't have this
    repeater/field at all" (falls through to the next one) with the same single rule. An
    exact RX/TX reversal is the deliberate exception: source majority selects its orientation,
    while a tie selects the higher RX/output frequency. Fields where "disputed" isn't really
    meaningful (modes, networks, city, state, notes, sources) still union/gap-fill across
    every contributing source regardless of priority, same as the older _merge_into() already
    did."""
    ordered = [group[source] for source in _SOURCE_PRIORITY if source in group]
    primary = ordered[0]
    frequency_primary = _resolved_frequency_primary(group, ordered)
    latitude = next((r.latitude for r in ordered if r.latitude is not None), None)
    longitude = next((r.longitude for r in ordered if r.longitude is not None), None)
    result = Repeater(
        callsign=primary.callsign,
        rx_frequency=frequency_primary.rx_frequency,
        tx_frequency=frequency_primary.tx_frequency,
        band=_band_for(frequency_primary.rx_frequency),
        color_code=next((r.color_code for r in ordered if r.color_code is not None), None),
        ctcss_uplink=next((r.ctcss_uplink for r in ordered if r.ctcss_uplink is not None), None),
        ctcss_downlink=next((r.ctcss_downlink for r in ordered if r.ctcss_downlink is not None), None),
        latitude=latitude,
        longitude=longitude,
        grid_square=_maidenhead(latitude, longitude) if latitude is not None and longitude is not None else "",
    )
    for repeater in group.values():
        result.modes |= repeater.modes
        result.networks |= repeater.networks
        result.city = result.city or repeater.city
        result.state = result.state or repeater.state
        result.notes = result.notes or repeater.notes
        result.sources.update(repeater.sources)
    return result


def cached_countries(
    brandmeister_config: BrandmeisterConfig | None = None,
    repeaterbook_config: RepeaterBookConfig | None = None,
) -> list[str]:
    """Every repeaters.COUNTRY_INFO country with an on-disk cache file for either
    BrandMeister/radioid.net or RepeaterBook (each caches one JSON file per country -
    repeatermap.de caches a single shared file instead, not per country, and only ever has
    data for Germany anyway - see repeatermapde.py) - lets a caller (the "Kanäle
    (Quellenvergleich)" tab) offer "every country already fetched at least once" without the
    user having to pick countries by hand. Doesn't fetch anything itself, just looks at
    what's already there; a country never fetched (e.g. via generating a codeplug) simply
    isn't included."""
    brandmeister_cache_dir = Brandmeister(brandmeister_config).config.cache_dir
    repeaterbook_cache_dir = RepeaterBook(repeaterbook_config).config.cache_dir
    found = [
        country
        for country in COUNTRY_INFO
        if (brandmeister_cache_dir / f"{_country_cache_slug(country)}.json").exists()
        or (repeaterbook_cache_dir / f"{_country_cache_slug(country)}.json").exists()
    ]
    return sorted(found)


def _country_cache_slug(country: str) -> str:
    """Matches brandmeister._slugify()/repeaterbook._slugify() exactly (both identical) -
    duplicated here rather than imported, since it's a one-line transform and importing
    either module's own private helper for it isn't worth the coupling."""
    return "".join(c if c.isalnum() else "_" for c in country.strip().lower())


def compare_country_channels(
    country: str,
    brandmeister_config: BrandmeisterConfig | None = None,
    repeaterbook_config: RepeaterBookConfig | None = None,
    repeatermap_config: RepeaterMapConfig | None = None,
    force_refresh: bool = False,
) -> list[ChannelComparison]:
    """Compare the same country's data across radioid.net/BrandMeister, RepeaterBook and
    repeatermap.de WITHOUT merging them into one Repeater per channel first (unlike
    build_country_repeaters(), which silently keeps only the first source's own frequency
    and discards the rest once a match is found) - for surfacing exactly where sources
    disagree, e.g. in a GUI review tab, not for building a codeplug.

    Grouping: every source's own records are bucketed by "base" callsign (_base_callsign() -
    tolerates a differing/missing "-suffix" across sources), then within each bucket,
    clustered by rx_frequency proximity (CHANNEL_COMPARISON_FREQUENCY_TOLERANCE_MHZ), plus
    exact reversed RX/TX pairs, so two genuinely different repeaters sharing a base callsign
    (e.g. distinct "-1"/"-2" modules) still end up as separate groups rather than one
    conflict-laden mess. A group with only one source contributing has nothing to compare and
    so trivially has zero conflicts.

    manual_channels.py entries are deliberately excluded - comparing a manually-entered
    channel against itself is meaningless (there's only ever one "source" for it, the user's
    own config), and it was never fetched from anywhere to disagree with.

    Same tolerant fetch-failure handling as build_country_repeaters(): a rate-limited
    RepeaterBook or failed repeatermap.de fetch is warned about and treated as an empty list
    for that source, not fatal to the whole comparison.
    """
    country = normalize_country(country)
    digital_records = Brandmeister(brandmeister_config).get_country(country, force_refresh=force_refresh)
    try:
        analog_records = RepeaterBook(repeaterbook_config).get_country(country, force_refresh=force_refresh)
    except RepeaterBookBlockedError as exc:
        warnings.warn(f"{exc} Continuing without repeaterbook.com data for {country!r}.")
        analog_records = []
    try:
        map_records = RepeaterMap(repeatermap_config).get_country(country, force_refresh=force_refresh)
    except RepeaterMapError as exc:
        warnings.warn(f"{exc} Continuing without repeatermap.de data for {country!r}.")
        map_records = []

    per_source: dict[str, list[Repeater]] = {"radioid": [], "repeaterbook": [], "repeatermap": []}
    brandmeister_diffs: dict[str, dict[str, dict[str, Any]]] = {}
    # _from_radioid() already silently applies this same fix (rx/offset are only available
    # here, from the raw record, not from the Repeater it returns - by the time compare_group()
    # sees a "radioid" Repeater, tx_frequency is already the corrected, in-band value, so this
    # would otherwise never be visible in the comparison view at all) - recomputed here from the
    # same raw fields so it can still be surfaced as its own "medium" conflict (see
    # _compare_group()'s own radioid_offset_fixes parameter) instead of just a warnings.warn().
    radioid_offset_fixes: dict[str, ChannelConflict] = {}
    for record in digital_records:
        repeater = _from_radioid(record)
        if repeater is None:
            continue
        repeater.country = country
        per_source["radioid"].append(repeater)
        diffs = record.get("brandmeister_differences")
        if diffs:
            brandmeister_diffs[repeater.callsign] = diffs
        listed_rx = _to_float(record.get("frequency"))
        if listed_rx is not None and _to_float(record.get("offset")) is not None:
            fixed_rx, fixed_tx, raw_tx = _radioid_rx_tx(listed_rx, _to_float(record.get("offset")))
            if raw_tx is not None:
                radioid_offset_fixes[repeater.callsign] = ChannelConflict(
                    "tx_offset_sign", "medium",
                    f"radioid: TX {raw_tx:.4f} MHz liegt außerhalb des Amateurfunkbands - mit "
                    f"umgekehrtem Offset liegen beide Frequenzen im Band; die höhere "
                    f"({fixed_rx:.4f} MHz) wird als Relais-Ausgabe (RX), die niedrigere "
                    f"({fixed_tx:.4f} MHz) als TX verwendet.",
                )
    for record in analog_records:
        repeater = _from_repeaterbook(record)
        if repeater is None:
            continue
        repeater.country = country
        per_source["repeaterbook"].append(repeater)
    for record in map_records:
        repeater = _from_repeatermap(record)
        if repeater is None:
            continue
        repeater.country = country
        per_source["repeatermap"].append(repeater)
    per_source = {source: _dedupe_source_repeaters(repeaters) for source, repeaters in per_source.items()}

    # Same source, same exact callsign, genuinely different frequencies (e.g. one callsign
    # covering a 2m AND a 70cm repeater at one site) - not a conflict (nothing to compare
    # against another source, and a source disagreeing with itself makes no sense), but
    # worth a warning: see the "warnings" loop below, after `groups` is built. Computed
    # after _dedupe_source_repeaters() above, so a source's own same-frequency duplicate
    # rows (a data-quality quirk, not a real second channel) were already collapsed and
    # don't get counted as if they were one.
    duplicate_frequencies: dict[tuple[str, str], list[float]] = {}
    for source_name, source_repeaters in per_source.items():
        by_callsign: dict[str, list[Repeater]] = {}
        for repeater in source_repeaters:
            if repeater.callsign:
                by_callsign.setdefault(repeater.callsign, []).append(repeater)
        for callsign, entries in by_callsign.items():
            frequencies = sorted({round(entry.rx_frequency, 4) for entry in entries})
            if len(frequencies) > 1:
                duplicate_frequencies[(source_name, callsign)] = frequencies

    groups = _cluster_by_source(per_source)

    comparisons = []
    for group in groups:
        conflicts = _compare_group(group, brandmeister_diffs, radioid_offset_fixes)
        group_warnings = []
        for source_name, repeater in group.items():
            other_frequencies = duplicate_frequencies.get((source_name, repeater.callsign))
            if not other_frequencies:
                continue
            others = [
                freq for freq in other_frequencies
                if abs(freq - repeater.rx_frequency) > FREQUENCY_MATCH_TOLERANCE_MHZ
            ]
            if others:
                freq_list = ", ".join(f"{freq:.4f} MHz" for freq in others)
                group_warnings.append(
                    f"{source_name} listet {repeater.callsign} auch bei {freq_list} - vermutlich ein "
                    "eigenständiger weiterer Kanal, kein Widerspruch."
                )
        if group_warnings:
            # A same-source callsign covering multiple real channels (the warning above)
            # means the base-callsign+frequency clustering that built this group can
            # occasionally pair the wrong two entries across sources (e.g. RepeaterBook's
            # 70cm channel against radioid's 2m one, rather than each against its own real
            # match) - any conflict here is then more likely that kind of clustering
            # artifact than a genuine single-channel data disagreement, so it's downgraded
            # to "low" rather than possibly alarming as "critical" over an ambiguous match.
            conflicts = [
                conflict if conflict.field == "frequency_direction"
                else ChannelConflict(conflict.field, "low", conflict.description)
                for conflict in conflicts
            ]
        representative = next(iter(group.values())).callsign
        comparisons.append(ChannelComparison(
            callsign=representative, country=country, per_source=dict(group), conflicts=conflicts,
            warnings=group_warnings,
        ))
    return comparisons


def _compare_group(
    group: dict[str, Repeater], brandmeister_diffs: dict[str, dict[str, dict[str, Any]]],
    radioid_offset_fixes: dict[str, ChannelConflict] | None = None,
) -> list[ChannelConflict]:
    conflicts: list[ChannelConflict] = []

    # Per-source, not cross-source like every check below: each source's own TX frequency is
    # checked against the amateur bands on its own merits, regardless of what any other source
    # says about this same channel. Not passing `band=` - see codeplug._build_channels()'s own
    # identical fix (auto-detects TX's own band instead of forcing it to match RX's band label),
    # needed for the same reason: a legitimate cross-band repeater (RX/TX on different bands)
    # must not be flagged just because TX isn't in RX's own band. radioid's own tx_frequency
    # here is already whatever _from_radioid() ended up using (silently reversed already, if
    # that fixed it - see radioid_offset_fixes below for surfacing that) - so this only fires
    # for a TX that's STILL out of band even after any such automatic fix, i.e. genuinely
    # unfixable by a sign flip alone.
    for source_name, repeater in sorted(group.items()):
        if frequency_in_amateur_band(repeater.tx_frequency):
            continue
        conflicts.append(ChannelConflict(
            "tx_out_of_band", "critical",
            f"{source_name}: TX {repeater.tx_frequency:.4f} MHz liegt außerhalb jedes bekannten "
            "Amateurfunkbands (auch mit umgekehrtem Offset-Vorzeichen nicht behebbar).",
        ))
    callsigns = {source: repeater.callsign for source, repeater in group.items()}
    normalized_callsigns = {source: _strip_harmless_callsign_suffix(value) for source, value in callsigns.items()}
    if len(set(normalized_callsigns.values())) > 1:
        detail = ", ".join(f"{source}: {value}" for source, value in sorted(callsigns.items()))
        conflicts.append(ChannelConflict("callsign", "low", f"Rufzeichen-Schreibweise weicht ab - {detail}"))

    swapped_orientations = _swapped_frequency_orientations(group)
    if swapped_orientations is not None:
        same, reversed_sources = swapped_orientations
        severity = "medium" if len(same) != len(reversed_sources) else "critical"
        majority = "Mehrheit" if severity == "medium" else "keine Mehrheit"
        detail = ", ".join(
            f"{source}: RX {repeater.rx_frequency:.4f} / TX {repeater.tx_frequency:.4f} MHz"
            for source, repeater in sorted(group.items())
        )
        conflicts.append(ChannelConflict(
            "frequency_direction", severity,
            f"RX/TX-Frequenzen vertauscht ({majority}) - {detail}",
        ))
    else:
        rx_values = {source: repeater.rx_frequency for source, repeater in group.items()}
        if max(rx_values.values()) - min(rx_values.values()) > FREQUENCY_MATCH_TOLERANCE_MHZ:
            detail = ", ".join(f"{source}: {value:.4f} MHz" for source, value in sorted(rx_values.items()))
            majority = _majority_value(rx_values, FREQUENCY_MATCH_TOLERANCE_MHZ)
            if majority is not None:
                value, sources = majority
                conflicts.append(ChannelConflict(
                    "rx_frequency", "medium",
                    f"Unterschiedliche RX-Frequenz (Mehrheit {value:.4f} MHz: {', '.join(sorted(sources))}) - {detail}",
                ))
            else:
                conflicts.append(ChannelConflict(
                    "rx_frequency", "critical", f"Unterschiedliche RX-Frequenz (keine Mehrheit) - {detail}"
                ))

        tx_values = {source: repeater.tx_frequency for source, repeater in group.items()}
        if max(tx_values.values()) - min(tx_values.values()) > FREQUENCY_MATCH_TOLERANCE_MHZ:
            detail = ", ".join(f"{source}: {value:.4f} MHz" for source, value in sorted(tx_values.items()))
            majority = _majority_value(tx_values, FREQUENCY_MATCH_TOLERANCE_MHZ)
            if majority is not None:
                value, sources = majority
                conflicts.append(ChannelConflict(
                    "tx_frequency", "medium",
                    f"Unterschiedliche TX-Frequenz (Mehrheit {value:.4f} MHz: {', '.join(sorted(sources))}) - {detail}",
                ))
            else:
                conflicts.append(ChannelConflict(
                    "tx_frequency", "critical", f"Unterschiedliche TX-Frequenz (keine Mehrheit) - {detail}"
                ))

    color_codes = {source: repeater.color_code for source, repeater in group.items() if repeater.color_code is not None}
    if len(set(color_codes.values())) > 1:
        detail = ", ".join(f"{source}: {value}" for source, value in sorted(color_codes.items()))
        majority = _majority_value(color_codes)
        if majority is not None:
            value, sources = majority
            conflicts.append(ChannelConflict(
                "color_code", "medium",
                f"Unterschiedlicher Farbcode (Mehrheit {value}: {', '.join(sorted(sources))}) - {detail}",
            ))
        else:
            conflicts.append(ChannelConflict(
                "color_code", "critical", f"Unterschiedlicher Farbcode (keine Mehrheit) - {detail}"
            ))

    radioid_repeater = group.get("radioid")
    if radioid_repeater is not None and radioid_offset_fixes:
        fix = radioid_offset_fixes.get(radioid_repeater.callsign)
        if fix is not None:
            conflicts.append(fix)
    if radioid_repeater is not None:
        for field_name, values in brandmeister_diffs.get(radioid_repeater.callsign, {}).items():
            severity = COMPARABLE_FIELD_SEVERITY.get(field_name, "medium")
            conflicts.append(ChannelConflict(
                f"brandmeister_{field_name}",
                severity,
                f"radioid.net vs. BrandMeister unterschiedlich bei {field_name}: "
                f"{values.get('radioid')!r} vs. {values.get('brandmeister')!r}",
            ))

    return conflicts


def hotspot_repeaters(callsigns: list[str], brandmeister_config: BrandmeisterConfig | None = None) -> list[Repeater]:
    """Return a Repeater (is_hotspot=True) for each of `callsigns` that currently has a
    live BrandMeister hotspot device online - see Brandmeister.get_hotspots(). A callsign
    with none online right now is silently skipped, same as Brandmeister.get_hotspots()."""
    devices = Brandmeister(brandmeister_config).get_hotspots(callsigns)
    return [r for r in (_from_hotspot_device(device) for device in devices) if r]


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


def _radioid_rx_tx(rx: float, offset: float | None) -> tuple[float, float, float | None]:
    """The radio-side (rx, tx) frequencies of a radioid.net repeater record from its listed
    frequency and offset, plus the raw out-of-band tx if a correction was applied (else None).

    radioid's offset is sometimes wrong: either its sign points the wrong way, or rx and tx
    were swapped when it was computed. Both mistakes show up the same way - rx + offset lies
    outside the band - and reversing the offset puts both frequencies into the band. Then the
    higher of the two is taken as the repeater's output (= the radio's rx), the lower one as
    its input (= the radio's tx), which resolves both cases at once."""
    if offset is None:
        return rx, rx, None
    band = _band_for(rx)
    tx = rx + offset
    if frequency_in_amateur_band(tx, band=band):
        return rx, tx, None
    reversed_tx = rx - offset
    if frequency_in_amateur_band(reversed_tx, band=band):
        return round(max(rx, reversed_tx), 6), round(min(rx, reversed_tx), 6), tx
    return rx, tx, None


def _from_radioid(record: dict[str, Any]) -> Repeater | None:
    rx = _to_float(record.get("frequency"))
    if rx is None:
        return None
    listed_rx = rx
    rx, tx, raw_tx = _radioid_rx_tx(rx, _to_float(record.get("offset")))
    if raw_tx is not None:
        warnings.warn(
            f"{record.get('callsign')!r}: TX {raw_tx:.4f} MHz is outside the amateur band; "
            f"reversing the offset puts both frequencies inside it - using the higher one "
            f"({rx:.4f} MHz) as the repeater output (RX) and the lower ({tx:.4f} MHz) as TX "
            f"(listed frequency {listed_rx:.4f} MHz)."
        )

    device = record.get("brandmeister") or {}
    networks = _networks_from_text(record.get("ipsc_network") or "")
    # "brandmeister_active" is Brandmeister._build()'s own precomputed
    # device_actively_connected() result (see its own docstring on why this can't just be
    # recomputed here against wall-clock "now" instead: get_country()'s own per-country cache
    # holding this very record can be read back up to max_cache_age_days after _build()
    # actually ran, long after the devices.json snapshot it was computed against was "now").
    # Only an actively connected device gets to add the "BrandMeister" network tag, which in
    # turn (see _build_channels()) is what decides whether this repeater gets a real
    # BrandMeister-labeled DMR channel instead of falling back to a plain, network-less one.
    # .get(..., bool(device)) falls back to plain presence for a record built before this
    # field existed (an already-cached country file from an older cpgen version).
    if record.get("brandmeister_active", bool(device)):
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


def _from_hotspot_device(device: dict[str, Any]) -> Repeater | None:
    """Build a Repeater from a raw BrandMeister hotspot device (see Brandmeister.get_hotspots()).

    Field names are from the device's own perspective, same convention as radioid.net's
    "frequency"/BrandMeister's "tx" (verified equivalent via COMPARABLE_FIELDS in
    brandmeister.py): "tx" is what the hotspot transmits, i.e. what the radio receives.
    """
    rx = _to_float(device.get("tx"))
    if rx is None:
        return None
    tx = _to_float(device.get("rx"))
    if tx is None:
        tx = rx

    lat, lon = _plausible_coordinates(_to_float(device.get("lat")), _to_float(device.get("lng")))

    return Repeater(
        callsign=_clean_callsign(device.get("callsign")),
        rx_frequency=rx,
        tx_frequency=tx,
        band=_band_for(rx),
        modes={"DMR"},
        networks={"BrandMeister"},
        city=device.get("city") or "",
        latitude=lat,
        longitude=lon,
        grid_square=_maidenhead(lat, lon) if lat is not None and lon is not None else "",
        color_code=_to_int(device.get("colorcode")),
        sources={"brandmeister": device.get("id")},
        is_hotspot=True,
    )


def _from_cluster_member_device(device: dict[str, Any], country: str) -> Repeater | None:
    """Build a Repeater from one raw BrandMeister cluster-member device (see
    Brandmeister.get_cluster_members() - {"repeaterid", "slot", "device": {...}}, this takes
    just the inner "device" dict). Same "tx"/"rx" field convention as _from_hotspot_device()
    (see its own docstring/COMPARABLE_FIELDS) - this is a regular repeater, not a personal
    hotspot, so is_hotspot stays False (the default) and, unlike _from_hotspot_device(),
    `country` is set: the BrandMeister device record itself carries no country field at
    all, so cpgen.py's own caller passes the cluster's own country (via its master - see
    RoamingCluster) instead. A cluster spanning more than one country (rare, but possible)
    would mislabel a member repeater actually in a different country this way - accepted,
    since there's no live per-coordinate country lookup available cheaply here and a
    BrandMeister cluster is a regional grouping by convention anyway."""
    rx = _to_float(device.get("tx"))
    if rx is None:
        return None
    tx = _to_float(device.get("rx"))
    if tx is None:
        tx = rx

    lat, lon = _plausible_coordinates(_to_float(device.get("lat")), _to_float(device.get("lng")))

    return Repeater(
        callsign=_clean_callsign(device.get("callsign")),
        rx_frequency=rx,
        tx_frequency=tx,
        band=_band_for(rx),
        modes={"DMR"},
        networks={"BrandMeister"},
        city=device.get("city") or "",
        country=country,
        latitude=lat,
        longitude=lon,
        grid_square=_maidenhead(lat, lon) if lat is not None and lon is not None else "",
        color_code=_to_int(device.get("colorcode")),
        sources={"brandmeister": device.get("id")},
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


def _from_repeatermap(record: dict[str, Any]) -> Repeater | None:
    """"rx"/"tx" are from the REPEATER's own perspective (its own receive/transmit), the
    opposite of Repeater.rx_frequency/tx_frequency's own convention (the operator's radio's
    perspective) - swapped here, same reasoning as _from_hotspot_device()'s own BrandMeister
    "tx"/"rx" swap. See repeatermapde.py's own module docstring for how this was corrected."""
    rx = _to_float(record.get("tx"))
    tx = _to_float(record.get("rx"))
    if rx is None or tx is None:
        return None

    mode = str(record.get("mode") or "").strip().upper()
    lat, lon = _plausible_coordinates(_to_float(record.get("lat")), _to_float(record.get("lon")))

    return Repeater(
        callsign=_clean_callsign(record.get("call")),
        rx_frequency=rx,
        tx_frequency=tx,
        band=_band_for(rx),
        modes={mode} if mode in ("FM", "DMR") else set(),
        city=record.get("qth") or "",
        latitude=lat,
        longitude=lon,
        grid_square=_maidenhead(lat, lon) if lat is not None and lon is not None else "",
        sources={"repeatermap": record.get("call")},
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
    """Deliberately does not infer "BrandMeister" from RB_DMR/"DMR ID" - see _merge_into()."""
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
    """Merge a RepeaterBook- or repeatermap.de-derived `extra` into an already-existing
    `target` found via _find_match() - build_country_repeaters() calls this once per
    RepeaterBook record and once per repeatermap.de record, each against whatever's already
    in the growing `repeaters` list at that point (radioid.net/BrandMeister-derived first,
    then possibly a RepeaterBook-derived entry a repeatermap.de record then matches too).

    Deliberately does NOT touch target.rx_frequency/tx_frequency - whichever source got
    there first (radioid.net, if it has this repeater at all) stays authoritative for
    frequency; a later match's own frequency is discarded once a match is found.

    Deliberately does NOT let RepeaterBook contribute a "BrandMeister" network tag -
    _networks_from_repeaterbook() only ever produces EchoLink/IRLP/AllStar/WIRES-X, so the
    union below can't introduce one. The BrandMeister API (via _from_radioid()'s `device`
    field, populated by Brandmeister.get_country()) is the only authority for BrandMeister
    membership. This was checked deliberately: RepeaterBook's own "DMR ID" field looks like
    it should be the same value as radioid.net's BrandMeister-validated "locator" (both use
    the same 26xxxx-style numbering) and agreed for 427 of 437 German repeaters present in
    both sources - but not all 437, so treating RepeaterBook's DMR ID as a BrandMeister
    membership signal would occasionally be wrong.
    """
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


def propagation_frequency_mhz(frequency_mhz: float) -> float:
    """Canonical band centre used by terrain propagation and its cache.

    Terrain-selection precision does not benefit from channel-level frequency differences,
    while a stable band frequency lets colocated channels share expensive path results.
    Unknown/out-of-band frequencies retain their exact rounded value.
    """
    for low, high, _label in BANDS:
        if low <= frequency_mhz <= high:
            return (low + high) / 2.0
    return round(float(frequency_mhz), 5)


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


def estimate_missing_locations(repeaters: list[Repeater], geoapi_world_client: Any) -> int:
    """For every repeater no source gave coordinates for, geocode its city (radioid.net etc.
    provide city names, not coordinates) via geoapi.world, restricted to the country the
    callsign prefix belongs to (country_from_station_callsign()) so ambiguous place names
    can't resolve abroad. A repeater whose prefix identifies no country, or without a city,
    is left unlocated rather than guessed. Marks the result location_estimated. Returns the
    number of repeaters located this way. A geoapi.world request failure stops further
    attempts (with a warning) instead of retrying for every remaining city."""
    from geoapi_world import GeoApiWorldError

    resolved: dict[tuple[str, str], tuple[float, float] | None] = {}
    located = 0
    for repeater in repeaters:
        if repeater.latitude is not None and repeater.longitude is not None:
            continue
        city = (repeater.city or "").strip()
        country = country_from_station_callsign(_base_callsign(repeater.callsign))
        info = COUNTRY_INFO.get(country) if country else None
        if not city or info is None:
            continue
        key = (city.casefold(), info[0])
        if key not in resolved:
            try:
                resolved[key] = geoapi_world_client.geocode_in_country(city, info[0])
            except GeoApiWorldError as exc:
                warnings.warn(f"Standortschätzung per Ortsname abgebrochen: {exc}")
                return located
        coordinates = resolved[key]
        if coordinates is None:
            continue
        repeater.latitude, repeater.longitude = coordinates
        repeater.grid_square = _maidenhead(*coordinates)
        repeater.location_estimated = True
        located += 1
    return located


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
