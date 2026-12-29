"""Source-agnostic Repeater model built by merging BrandMeister/radioid.net and RepeaterBook data, with zone-grouping helpers for codeplug generation."""

from __future__ import annotations

import dataclasses
import functools
import math
import re
import warnings
from dataclasses import dataclass, field
from dataclasses import field as _dataclass_field  # ChannelConflict has a member named "field"
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import i18n
import memory_store

from brandmeister import Brandmeister, BrandmeisterConfig
from manual_channels import ManualChannels, ManualChannelsConfig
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

def channel_bandwidth_khz(repeater: Any) -> float:
    """Occupied bandwidth of a repeater's channel for the band-edge check: 25 kHz for a
    wide analog channel, else 12.5 kHz (narrow FM, DMR, C4FM; the narrower digital modes
    fit inside it)."""
    return 25.0 if getattr(repeater, "wide_band", False) else 12.5


def frequency_in_amateur_band(
    frequency_mhz: float, band: str | None = None, country: str | None = None, bandwidth_khz: float = 12.5,
) -> bool:
    """Whether `frequency_mhz` lies inside its own (or `band`'s) amateur allocation in
    `country`'s band plan (bandplan.py, shipped data; unknown country -> ITU Region 1) - not
    BANDS' broad labeling range. Only for catching a TX frequency outside the legal
    allocation (bad offset sign, bad source data), never for picking a band label. A band
    without known edges never flags."""
    import bandplan  # deferred: bandplan.py builds on this module

    return bandplan.shipped_for_country(normalize_country(country) if country else None).in_amateur_band(
        frequency_mhz, band, bandwidth_khz
    )


# Case-insensitive substrings that identify a network in radioid.net's
# free-text "ipsc_network" field or a RepeaterBook link-node column.
FM_FUNKNETZ_DMR = "FM-Funknetz (DMR)"

NETWORK_KEYWORDS = {
    "brandmeister": "BrandMeister",
    # radioid.net's own "ipsc_network" field is free text, not a fixed enum - "BM" (its own
    # abbreviation for BrandMeister) is in fact the single most common value seen in real
    # data, far outnumbering the spelled-out "Brandmeister"/"BrandMeister" - without this,
    # the large majority of genuinely BrandMeister-networked repeaters silently got an empty
    # `networks` set instead, excluding them from roaming zones/static-talkgroup reading/
    # anything else keyed on "BrandMeister" being present.
    "bm": "BrandMeister",
    "ircddb": "ircDDB",
    "dmr+": "DMR+",
    "dmrplus": "DMR+",
    "dmr-plus": "DMR+",  # same real-world frequency as "dmrplus" above - hyphenated, common too
    "freedmr": "freeDMR",
    "ipsc2": "IPSC2",
    "ipsc": "IPSC",
    "xlx": "XLX",
    # radioid.net's DMR network field: a DMR repeater linked to the FM-Funknetz. The FM
    # network itself (dashboard, DF6AX FM part) is the plain "FM-Funknetz" tag (DECISIONS #505).
    "funknetz": FM_FUNKNETZ_DMR,
    "tgif": "TGIF",
}

# Which mode each network tag belongs to, used by codeplug.py to label a channel by its
# network instead of its mode when the repeater is part of one. Keys detected via
# NETWORK_KEYWORDS/BrandMeister-device-presence above come from radioid.net's DMR-only
# "ipsc_network" field, hence "DMR" - including FM_FUNKNETZ_DMR, matched from that same
# DMR-specific field. EchoLink/IRLP/AllStar come from RepeaterBook's analog link-node
# columns, hence "FM"; "FM-Funknetz" from its own dashboard is an FM network (owner:
# "FM-Funknetz ist kein DMR-Netz") and goes onto the FM channel. WIRES-X is C4FM, never FM
# (owner: "wires-x ist immer c4fm, kein fm", DECISIONS #620): a repeater with a Wires node
# gets the C4FM mode too (_modes_from_repeaterbook()), and the network sits on that channel.
NETWORK_MODES = {
    "BrandMeister": "DMR",
    "DMR+": "DMR",
    "freeDMR": "DMR",
    "IPSC": "DMR",
    "IPSC2": "DMR",
    "XLX": "DMR",
    "TGIF": "DMR",
    FM_FUNKNETZ_DMR: "DMR",
    "FM-Funknetz": "FM",
    "EchoLink": "FM",
    "IRLP": "FM",
    "AllStar": "FM",
    "WIRES-X": "C4FM",
    # D-Star's callsign-routing network - what EchoLink is for FM (DECISIONS #452).
    "ircDDB": "D-Star",
}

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
    "FM-Funknetz": "FN",
}

# Short channel-name labels for a single network or mode, used only when the full
# "<callsign>-<band><label>" does not fit the radio (codeplug.default_channel_name()) - owner:
# on a VR-N76 (10 characters) "DB0BT-2ECHOLINK" was cut to "DB0BT-2EC". Includes the FM
# link-node abbreviations above, so one network is spelled the same alone and combined.
CHANNEL_LABEL_ABBREVIATIONS = {
    **FM_NETWORK_ABBREVIATIONS,
    "BrandMeister": "BM",
    "WIRES-X": "WX",
    FM_FUNKNETZ_DMR: "FN",
    "freeDMR": "FDMR",
    "ircDDB": "IRC",
    "D-Star": "DS",
    "C4FM": "C4",
    "NXDN": "NX",
}

# Labels written short in every channel name, not only when the full one does not fit -
# owner: "nimm als Abkürzung nicht c4fm, sondern c4" ("DB0BT-70C4").
ALWAYS_SHORT_CHANNEL_LABELS = frozenset({"C4FM"})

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
    # DCS instead of CTCSS, as business_radio.dcs_code() ("023N"/"023I"). Only business radio
    # channels set it; a writer without a verified DCS format never sees one (the zone builder
    # drops it with a warning, see codeplug._build_business_radio_zone()).
    dcs_uplink: str | None = None
    dcs_downlink: str | None = None
    talkgroups: list[dict[str, Any]] = field(default_factory=list)
    notes: str = ""
    sources: dict[str, Any] = field(default_factory=dict)  # provenance, e.g. {"radioid": ..., "repeaterbook": ...}
    # The source's own page for this record when its export names one (przemienniki.net's
    # <link>) - the comparison's "Daten korrigieren" target; "" otherwise.
    entry_url: str = ""
    # {"rx_frequency"/"tx_frequency"/"callsign": value} the source itself listed where the importer had
    # to correct it (radioid's out-of-band offset, rx_tx_fixing_offset_sign()). Only the comparison's
    # detail window and correction report read it - the merge uses the corrected values, but
    # the user must still see (and report) what the source really says.
    listed: dict[str, float | str] = field(default_factory=dict)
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
    # Operating status a source states explicitly: "active", "inactive" (QRT, also
    # temporarily) or "planned"; None = no source says. Owner: a repeater any source lists as
    # inactive or planned gets no channel (build_country_repeaters()).
    status: str | None = None
    # Whether a dashboard source (EchoLink, FM-Funknetz, DF6AX) saw it connected at its last
    # fetch; None = no such source knows it.
    online: bool | None = None
    # Accepts a 1750 Hz tone burst (Tonruf) to open: True when a source says so, None when
    # unknown. A source writing 1750 into its CTCSS field lands here (split_tone_burst()).
    tone_burst: bool | None = None
    # True when the source gave no input (tx == rx) and tx_frequency was filled from the
    # band plan's repeater ranges (complete_missing_inputs()).
    tx_from_bandplan: bool = False

    def __post_init__(self) -> None:
        """Every source builds its records through here, so this is the one gate for
        hostile source data (DECISIONS #518): markup/CSV/shell characters leave the callsign,
        control characters (line breaks inject rows into CSV exports) leave every text, and
        a frequency or coordinate that is not a finite, plausible number never gets in.
        Escaping for HTML and CSV still happens at each output - this only removes what
        no real record contains."""
        self.callsign = _CALLSIGN_FORBIDDEN.sub("", plain_text(self.callsign))
        self.city, self.state, self.country = _record_text(self.city), _record_text(self.state), plain_text(self.country)
        self.notes, self.grid_square = _record_text(self.notes), plain_text(self.grid_square)
        self.modes = {_record_text(mode) for mode in self.modes if plain_text(mode)}
        self.networks = {_record_text(network) for network in self.networks if plain_text(network)}
        if not self.entry_url.startswith("https://"):
            self.entry_url = ""
        for name in ("rx_frequency", "tx_frequency"):
            value = float(getattr(self, name))
            if not math.isfinite(value) or not 0 <= value < 1e6:
                raise ValueError(f"implausible {name} {getattr(self, name)!r} for {self.callsign!r}")
            setattr(self, name, value)
        if self.latitude is not None or self.longitude is not None:
            if _valid_coordinates(self.latitude, self.longitude) is None:
                self.latitude = self.longitude = None


# Characters no callsign contains but HTML, JS, CSV and shells give meaning to.
_CALLSIGN_FORBIDDEN = re.compile(r"[<>&\"'`;|\\=]")
# C0/C1 control characters, line and paragraph separators: a line break in a city name
# would start a new row in a semicolon CSV (cpsprogrammer.py).
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def plain_text(value: Any) -> str:
    """`value` as one line of text: control characters become a space, the rest is
    trimmed; a non-string (a source sending a number) is converted, None is ""."""
    if value is None:
        return ""
    return _CONTROL_CHARS.sub(" ", str(value)).strip()


def _record_text(value: Any) -> str:
    """plain_text() with angle brackets as look-alikes: Qt shows a tooltip, label or
    message box as rich text as soon as it starts with something tag-like, so a "<a
    href=...>" in a city name would render there; no real place name contains one."""
    return plain_text(value).replace("<", "\u2039").replace(">", "\u203a")


def _valid_coordinates(lat: Any, lon: Any) -> tuple[float, float] | None:
    """(lat, lon) when both are finite numbers on the globe, else None."""
    try:
        lat_value, lon_value = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat_value) and math.isfinite(lon_value)):
        return None
    if not (-90 <= lat_value <= 90 and -180 <= lon_value <= 180):
        return None
    return lat_value, lon_value


@dataclass
class Zone:
    """A named group of repeaters for one page/zone in a codeplug."""

    name: str
    repeaters: list[Repeater]


def build_country_repeaters(
    country: str,
    sources: Sequence[Any],
    manual_channels_config: ManualChannelsConfig | None = None,
    force_refresh: bool = False,
) -> list[Repeater]:
    """Return the unified repeater list for `country`, merging every source in `sources`
    (repeater_sources.RepeaterSource, see CpgenConfig.repeater_sources()) that covers it,
    plus manual_channels.py data.

    Every returned Repeater's `.country` is forced to `country` as passed in here, rather than
    trusting either source's own raw field: radioid.net's is a full name ("Germany") while
    RepeaterBook's is an ISO 3166-1 alpha-2 code ("DE"), so leaving them as-is would silently
    split one country's repeaters across two differently-spelled `.country` values.

    A source that cannot be fetched (source_cache.SourceFetchError - e.g. RepeaterBook
    blocked with no cache at all) is warned about and left out, see _fetch_sources().
    manual_channels.py's own entries never fail this way - they're already fully specified
    in the config itself, nothing to fetch or fail.

    Cross-source merging uses the
    same _cluster_by_source() grouping compare_country_channels() reports on, then collapses
    each group into one Repeater via _resolve_group(): if a single source lists the same
    callsign at several genuinely different frequencies (e.g. a 2m and a 70cm repeater
    sharing one callsign), each becomes its own channel - _cluster_by_source() never puts
    two of one source's own entries in the same group; if multiple sources disagree about
    the same real channel's rx_frequency/tx_frequency/color_code, exactly one channel is
    still produced. Normally, a disputed value comes from the highest-priority source
    (per field group, see repeater_sources.RepeaterSource.priority).
    For an exact RX/TX reversal, a source majority chooses the orientation; a tie chooses the
    higher receiver/output frequency. manual_channels.py entries are still merged afterward
    via the older, tighter _find_match()/_merge_into() (exact callsign + near-exact
    frequency) - a manual entry is meant to enrich/correct one already-known channel or add
    a genuinely new one, not to participate in the wider cross-source disagreement
    resolution above.
    """
    return add_manual_channels(
        merge_country_sources(country, sources, force_refresh), country, manual_channels_config,
    )


def merge_country_sources(country: str, sources: Sequence[Any], force_refresh: bool = False) -> list[Repeater]:
    """build_country_repeaters() without the manual channels: the same for every codeplug,
    so it is stored once per country (cached_country_repeaters())."""
    country = normalize_country(country)
    per_source, _source_conflicts = _fetch_sources(country, sources, force_refresh)
    _drop_positions_outside_country(country, per_source, _sources_cache_root(sources))
    priorities = _source_priorities(sources)
    resolved = [
        _resolve_group(group, priorities)
        for group in _cluster_by_source(per_source, _enrich_sources(priorities))
    ]
    repeaters = [repeater for repeater in resolved if repeater is not None and repeater.status in (None, "active")]
    dropped = [
        f"{repeater.callsign} {repeater.rx_frequency:.4f}"
        for repeater in resolved if repeater is not None and repeater.status not in (None, "active")
    ]
    if dropped:
        warnings.warn(
            f"{country}: {len(dropped)} repeater channels reported as QRT or planned, no channel: "
            + ", ".join(sorted(set(dropped)))
        )
    for repeater in repeaters:
        repeater.country = country
    return drop_implausible_entries(country, repeaters)


def _sources_cache_root(sources: Sequence[Any]) -> Path | None:
    """The configured cache_dir: the common root of the sources' cache folders."""
    merged = _merged_cache_dir(sources)
    return merged.parent if merged is not None else None


def _drop_positions_outside_country(
    country: str, per_source: dict[str, list[Repeater]], borders_dir: Path | None,
) -> None:
    """Forgets a source's coordinates that lie far outside the repeater's own country
    (country_borders.OUTSIDE_COUNTRY_KM). Owner: DOK zone -A07KARLSRUHE listed Italy -
    HearHam placed IR0EO (Arbus, Sardinia) at 49.52 N 8.54 E near Mannheim, so a coverage
    check pulled a Sardinian repeater into a Karlsruhe zone. The comparison only reported
    such a position (_location_conflicts()); a geo/DOK zone must not use it. Per source,
    before merging, so another source's good position still wins; without one the
    repeater stays in its country zone, just in no area zone. A position cpgen estimated
    itself is not checked (same rule as _location_conflicts())."""
    if borders_dir is None:
        return
    import country_borders

    dropped = []
    for source_name, source_repeaters in per_source.items():
        for repeater in source_repeaters:
            if repeater.latitude is None or repeater.longitude is None or repeater.location_estimated:
                continue
            distance = country_borders.km_outside(country, repeater.latitude, repeater.longitude, borders_dir)
            if distance is None or distance <= country_borders.OUTSIDE_COUNTRY_KM:
                continue
            dropped.append(
                f"{repeater.callsign} ({source_name} {repeater.latitude:.4f}, {repeater.longitude:.4f}, "
                f"{distance:.0f} km outside)"
            )
            repeater.latitude = None
            repeater.longitude = None
    if dropped:
        warnings.warn(
            f"{country}: {len(dropped)} source positions far outside the country ignored: "
            + ", ".join(sorted(dropped))
        )


# Same frequency within this, in MHz: the sources round to 100 Hz at worst.
_SAME_MHZ = 0.0005


def drop_implausible_entries(country: str, repeaters: list[Repeater]) -> list[Repeater]:
    """Owner ("sinnlose" channels in a geo-zone): drops two kinds of source entry no radio
    can use. An analog entry on the country's 2 m APRS frequency is a digipeater (DB0AJD,
    DB0SLF at 144.800), not a voice repeater - a channel there would only put speech on the
    APRS channel. An entry whose input does not match the band plan's shift is dropped when the
    same callsign also has a matching entry sharing its output or input: DB0PEG at
    439.9375/431.3375 beside 438.9375/431.3375 is a typo of the second one. Only within one
    band, and only against a twin with a real band-plan shift: a cross-band repeater beside a
    simplex entry (OE5XBR 438.35/144.85 and 144.85) is real. An implausible entry without
    such a twin stays (a real odd-split repeater exists)."""
    import bandplan  # deferred: bandplan.py builds on this module

    plan = bandplan.shipped_for_country(country)
    aprs_2m = plan.aprs.get("2m")

    def same(a: float, b: float) -> bool:
        return abs(a - b) < _SAME_MHZ

    def simplex(repeater: Repeater) -> bool:
        return same(repeater.rx_frequency, repeater.tx_frequency)

    def band_plan_shift(repeater: Repeater) -> bool:
        expected = plan.repeater_input(repeater.rx_frequency)
        return expected is not None and same(expected, repeater.tx_frequency)

    def single_band(repeater: Repeater) -> bool:
        return _band_for(repeater.rx_frequency) == _band_for(repeater.tx_frequency)

    by_callsign: dict[str, list[Repeater]] = {}
    for repeater in repeaters:
        by_callsign.setdefault(repeater.callsign, []).append(repeater)
    dropped: dict[int, str] = {}
    for repeater in repeaters:
        if aprs_2m is not None and "FM" in repeater.modes and (
            same(repeater.rx_frequency, aprs_2m) or same(repeater.tx_frequency, aprs_2m)
        ):
            dropped[id(repeater)] = f"{repeater.callsign} {repeater.rx_frequency:.4f} (APRS frequency)"
            continue
        if simplex(repeater) or band_plan_shift(repeater) or not single_band(repeater):
            continue
        twin = next((
            other for other in by_callsign[repeater.callsign]
            if other is not repeater and other.modes & repeater.modes and band_plan_shift(other)
            and _band_for(other.rx_frequency) == _band_for(repeater.rx_frequency)
            and (same(other.rx_frequency, repeater.rx_frequency) or same(other.tx_frequency, repeater.tx_frequency))
        ), None)
        if twin is not None:
            dropped[id(repeater)] = (
                f"{repeater.callsign} {repeater.rx_frequency:.4f}/{repeater.tx_frequency:.4f} "
                f"(shift typo of {twin.rx_frequency:.4f}/{twin.tx_frequency:.4f})"
            )
    if not dropped:
        return repeaters
    warnings.warn(
        f"{country}: {len(dropped)} source entries no radio can use, no channel: "
        + ", ".join(sorted(dropped.values()))
    )
    return [repeater for repeater in repeaters if id(repeater) not in dropped]


def add_manual_channels(
    repeaters: list[Repeater], country: str, manual_channels_config: ManualChannelsConfig | None,
) -> list[Repeater]:
    """A codeplug's own manual channels on top of merge_country_sources()' list (changed in
    place and returned)."""
    country = normalize_country(country)
    for candidate in ManualChannels(manual_channels_config).get_country(country):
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


MERGED_CACHE_DIRNAME = "merged_repeaters"
# A stored merged list no codeplug has used for this long is deleted, and a country keeps at
# most _MERGED_CACHE_KEEP_PER_COUNTRY lists (a codeplug with other source settings has its
# own key). Owner, 2026-12-25: 608 files, 87 MB - every code change while developing made a
# new key per country, and 14 days kept them all (DECISIONS #621). A reused list is touched,
# so "used" means read, not written.
_MERGED_CACHE_KEEP_S = 2 * 86400
_MERGED_CACHE_KEEP_PER_COUNTRY = 4


def cached_country_repeaters(
    country: str,
    sources: Sequence[Any],
    manual_channels_config: ManualChannelsConfig | None = None,
) -> list[Repeater]:
    """build_country_repeaters(), its source part stored on disk once per country and reused
    while nothing it reads changed; the codeplug's manual channels go on top afterwards.
    Owner: "global pro Land cachen" - the manual channels were part of the key, so codeplugs
    with different own channels merged every country again (DECISIONS #579).
    Owner: every run merged every country again from the source caches (about 60 s for 11
    countries) and repeated all its warnings, although the result was the same. Reused only
    while every covering source answers from its cache without a download
    (RepeaterSource.cache_fresh()), so an expired source is still refreshed on schedule. The
    key holds the source caches' mtimes, the source settings and the program code - a changed merge rule must never reuse an old list (DECISIONS #570).
    Pickle: the file is this program's own output in the user's cache folder; a file that
    does not load is simply built again."""
    return add_manual_channels(cached_country_sources(country, sources), country, manual_channels_config)


def cached_country_sources(country: str, sources: Sequence[Any]) -> list[Repeater]:
    """merge_country_sources(), from disk when stored (cached_country_repeaters()). A fresh
    list each call - the caller may change it."""
    import pickle

    country = normalize_country(country)
    cache_dir = _merged_cache_dir(sources)
    if cache_dir is None or not all(source.cache_fresh(country) for source in sources if source.covers(country)):
        return merge_country_sources(country, sources)
    path = cache_dir / f"{re.sub(r'[^A-Za-z0-9]+', '_', country)}-{_merged_cache_key(country, sources)[:20]}.pickle"
    # The file's bytes, kept in RAM over runs: its name holds everything the list depends on,
    # and loading them gives each caller its own repeaters, faster than a copy would.
    data = memory_store.STORE.get(memory_store.RESULTS, ("merged", str(path)))
    try:
        if data is None:
            data = path.read_bytes()
            memory_store.STORE.put(memory_store.RESULTS, ("merged", str(path)), data, len(data))
        stored = pickle.loads(data)
        if isinstance(stored, list):
            print(f"{country}: repeater sources unchanged - merged list reused.")
            try:
                path.touch()
            except OSError:
                pass
            return stored
    except FileNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001 - any unreadable file is just rebuilt
        print(f"{country}: stored merged list unreadable ({type(exc).__name__}) - merging again.")
    merged = merge_country_sources(country, sources)
    _store_merged(path, merged)
    return merged


def _merged_cache_dir(sources: Sequence[Any]) -> Path | None:
    """Below the common root of the sources' cache folders (the configured cache_dir)."""
    import os

    folders = [str(folder) for folder in (getattr(getattr(source, "config", None), "cache_dir", None) for source in sources) if folder]
    if not folders:
        return None
    try:
        return Path(os.path.commonpath(folders)) / MERGED_CACHE_DIRNAME
    except ValueError:  # different drives
        return None


def _merged_cache_key(country: str, sources: Sequence[Any]) -> str:
    import hashlib
    import json

    from repeater_sources import cache_fingerprint

    key = {
        "country": country,
        "sources": [(type(source).__name__, repr(getattr(source, "config", None))) for source in sources],
        "caches": cache_fingerprint(list(sources), country),
        "code": _code_stamp(),
        # _drop_positions_outside_country() needs the border file: a list merged before it
        # was downloaded must not be reused after.
        "borders": _borders_mtime(sources),
    }
    return hashlib.sha256(json.dumps(key, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _borders_mtime(sources: Sequence[Any]) -> float | None:
    import country_borders

    root = _sources_cache_root(sources)
    return country_borders.border_file_mtime(root) if root is not None else None


@functools.lru_cache(maxsize=1)
def _code_stamp() -> str:
    """The program's own code and shipped data (band plans): source parsers, merge rules
    and band plan checks all shape the merged list. A packaged build uses its version."""
    import hashlib
    import sys

    if getattr(sys, "frozen", False):
        import config

        return config.APP_VERSION
    digest = hashlib.sha256()
    here = Path(__file__).resolve().parent
    modules = [here / f"{name}.py" for name in sorted(_merge_module_closure(here))]
    for path in [*modules, *sorted((here.parent / "data").glob("*.yaml"))]:
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


_IMPORT_LINE = re.compile(r"^[ \t]*(?:from[ \t]+(\w+)[ \t]+import\b|import[ \t]+([\w, \t]+))", re.MULTILINE)
# Display texts, and the RAM budget: no change there changes a merged list, so none may merge
# every country again.
_CODE_STAMP_IGNORED = frozenset({"i18n", "country_names", "memory_store"})


def _merge_module_closure(here: Path) -> set[str]:
    """This module, the source registry and every local module they import (also inside
    functions), transitively. Owner: after a restart every country was merged again
    because any edited file - the GUI, the Radio Horizon code - changed the stamp; only code
    the merge can run should (DECISIONS #578)."""
    local = {path.stem for path in here.glob("*.py")}
    seen: set[str] = set()
    todo = ["repeaters", "repeater_sources"]
    while todo:
        name = todo.pop()
        if name in seen or name in _CODE_STAMP_IGNORED:
            continue
        seen.add(name)
        try:
            text = (here / f"{name}.py").read_text(encoding="utf-8-sig")
        except OSError:
            continue
        # Import lines only, not a full parse (ast over codeplug.py/config.py took ~0.8 s);
        # a stray match only adds a file to the stamp, never drops one.
        for match in _IMPORT_LINE.finditer(text):
            todo += [module for module in re.split(r"[\s,]+", match.group(1) or match.group(2)) if module in local]
    return seen


def _store_merged(path: Path, merged: list[Repeater]) -> None:
    import pickle
    import time

    from source_cache import write_atomic

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, pickle.dumps(merged, protocol=pickle.HIGHEST_PROTOCOL))
    except OSError as exc:
        print(f"Could not store the merged repeater list {path.name}: {exc}")
        return
    _prune_merged(path, time.time())


def _prune_merged(kept: Path, now: float) -> None:
    """Every country's stale lists (not used for _MERGED_CACHE_KEEP_S), and this country's
    beyond the newest _MERGED_CACHE_KEEP_PER_COUNTRY; `kept` itself always stays."""
    by_country: dict[str, list[tuple[float, Path]]] = {}
    try:
        for file in kept.parent.glob("*.pickle"):
            try:
                mtime = file.stat().st_mtime
            except OSError:
                continue
            by_country.setdefault(file.name.rsplit("-", 1)[0], []).append((mtime, file))
        own = kept.name.rsplit("-", 1)[0]
        for country, files in by_country.items():
            files.sort(reverse=True)
            for rank, (mtime, file) in enumerate(files):
                if file == kept:
                    continue
                if now - mtime > _MERGED_CACHE_KEEP_S or (country == own and rank >= _MERGED_CACHE_KEEP_PER_COUNTRY):
                    try:
                        file.unlink(missing_ok=True)
                    except OSError:  # open in another process (Windows): next time
                        pass
    except OSError as exc:
        print(f"Could not prune the merged repeater lists: {exc}")


# Grouping tolerance for compare_country_channels() only - deliberately much wider than
# FREQUENCY_MATCH_TOLERANCE_MHZ's own 0.01: the whole point of the comparison view is
# catching "same real repeater, one source has a wrong/rounded/stale frequency", which
# build_country_repeaters()'s own tight tolerance would instead treat as two unrelated
# repeaters and silently list twice, never surfacing the disagreement at all.
CHANNEL_COMPARISON_FREQUENCY_TOLERANCE_MHZ = 0.5


@functools.lru_cache(maxsize=4)
def _source_key_pattern(keys: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(r"\b(" + "|".join(sorted(map(re.escape, keys), key=len, reverse=True)) + r")\b")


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
    # German template (the i18n catalog key) - with `params` an i18n.message(): the
    # comparison is cached and its text also goes into correction mails in the source's
    # language, so it is rendered (`text`, i18n.render()) only when shown.
    description: str
    # The source(s) at fault where the rule itself knows it (missing listing, out-of-band
    # TX); otherwise source_corrections.conflict_fault_sources() derives it.
    sources: tuple[str, ...] = ()
    params: dict[str, Any] = _dataclass_field(default_factory=dict)

    @property
    def message(self) -> dict[str, Any]:
        """Source keys in the params ("repeaterbook", also inside a "detail" list) are shown as
        the sources' names, and a "country" in the reader's language - at render time, so
        cached comparisons need no recompute. `conflict.sources` keeps the keys."""
        import repeater_sources

        labels = repeater_sources.source_labels()
        pattern = _source_key_pattern(tuple(labels))
        params: dict[str, Any] = {
            key: pattern.sub(lambda match: labels[match.group(0)], value) if isinstance(value, str) else value
            for key, value in self.params.items()
        }
        if isinstance(params.get("country"), str):
            params["country"] = i18n.country_message(params["country"])
        return i18n.message(self.description, **params)

    @property
    def text(self) -> str:
        return i18n.render(self.message)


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
    warnings: list[Any] = field(default_factory=list)  # i18n.message() dicts
    # {source: Repeater attributes it fills for at least one repeater of this country}
    # (provided_fields()) - the detail window tells "missing here" from "never delivered".
    provided: dict[str, frozenset[str]] = field(default_factory=dict)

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
    real second channel at that site doesn't get silently merged away.

    Status within ONE source: an old "historic" row next to an active one at the same
    frequency (ÖVSV keeps both) means the channel lives on - the most active status wins
    here, unlike across sources (_resolve_group())."""
    deduped: list[Repeater] = []
    for repeater in source_repeaters:
        existing = _find_match(deduped, repeater)
        if existing is not None:
            _merge_into(existing, repeater)
            statuses = {existing.status, repeater.status}
            existing.status = next((s for s in (None, "active", "planned", "inactive") if s in statuses), None)
        else:
            deduped.append(repeater)
    return deduped


def _cluster_by_source(
    per_source: dict[str, list[Repeater]], enrich_sources: frozenset[str] = frozenset(),
) -> list[dict[str, Repeater]]:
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
    # enrich_sources (repeater_sources.ROLE_ENRICH) only know an output frequency, often a
    # whole repeater site's other channel 0.2 MHz away - they join a cluster only at the
    # tight FREQUENCY_MATCH_TOLERANCE_MHZ, never at the comparison's wide tolerance, so
    # EchoLink's FM tone can't land on the site's DMR channel.
    for source_name, source_repeaters in per_source.items():
        for repeater in source_repeaters:
            if not repeater.callsign:
                continue
            by_base.setdefault(_base_callsign(repeater.callsign), []).append((source_name, repeater))

    groups: list[dict[str, Repeater]] = []
    for entries in by_base.values():
        groups.extend(_cluster_bucket(entries, enrich_sources))
    return groups


def _cluster_bucket(
    entries: list[tuple[str, Repeater]], enrich_sources: frozenset[str] = frozenset(),
) -> list[dict[str, Repeater]]:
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
                pairs = [(source_a, a, source_b, b)
                         for source_a, a in clusters[i].items() for source_b, b in clusters[j].items()]
                if any(_distinct_channels(a, b) for _sa, a, _sb, b in pairs):
                    continue  # one pair is provably two different repeaters at the site
                matches = [
                    _cluster_pair_score(a, b, tight=source_a in enrich_sources or source_b in enrich_sources)
                    for source_a, a, source_b, b in pairs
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


def _distinct_channels(first: Repeater, second: Repeater) -> bool:
    """Two same-callsign records with disjoint modes at clearly different frequencies are
    two real repeaters at one site (DM0AX: DMR 438.225 at radioid, FM 438.300 at
    RepeaterBook), not one channel with conflicting data - so they never share a cluster,
    even through a third record that would bridge them. At the same frequency (within
    FREQUENCY_MATCH_TOLERANCE_MHZ) or as a swapped pair they stay one channel: there a
    missing mode is a data gap the mode-conflict rules report."""
    if not first.modes or not second.modes or first.modes & second.modes:
        return False
    if abs(first.rx_frequency - second.rx_frequency) <= FREQUENCY_MATCH_TOLERANCE_MHZ:
        return False
    return not _frequencies_are_swapped(first, second)


def _cluster_pair_score(first: Repeater, second: Repeater, tight: bool = False) -> tuple[int, float] | None:
    """Sort key for one cross-source clustering candidate. Ordinary RX matches win over
    reversed-pair matches when both would be possible for a callsign with multiple sites.
    `tight`: an enrich-only source is involved - exact output frequency only, no reversal."""
    rx_distance = abs(first.rx_frequency - second.rx_frequency)
    if tight:
        return (0, rx_distance) if rx_distance <= FREQUENCY_MATCH_TOLERANCE_MHZ else None
    if rx_distance <= CHANNEL_COMPARISON_FREQUENCY_TOLERANCE_MHZ:
        return (0, rx_distance)
    if _frequencies_are_swapped(first, second):
        return (1, max(
            abs(first.rx_frequency - second.tx_frequency),
            abs(first.tx_frequency - second.rx_frequency),
        ))
    return None


def _source_priorities(sources: Sequence[Any]) -> dict[str, Any]:
    """{source key -> its repeater_sources.RepeaterSource} - what _resolve_group() and the
    comparison read each source's per-field rank from."""
    return {source.key: source for source in sources}


def _enrich_sources(priorities: dict[str, Any]) -> frozenset[str]:
    """Keys of the sources that only enrich (repeater_sources.ROLE_ENRICH)."""
    return frozenset(key for key, source in priorities.items() if getattr(source, "role", "") == "enrich")


def _voting(group: dict[str, Repeater], priorities: dict[str, Any]) -> dict[str, Repeater]:
    """The group without its enrich-only sources - the ones that vote on frequencies and
    color code (an enrich source has no input frequency at all) - and without a partner copy
    whose original is in the group (RepeaterSource.copies, DECISIONS #623)."""
    enrich = _enrich_sources(priorities)
    voting = {source: repeater for source, repeater in group.items() if source not in enrich}
    return {
        source: repeater for source, repeater in voting.items()
        if not _copied_original_in(source, repeater, voting, priorities)
    }


def _copied_original_in(source: str, repeater: Repeater, voting: dict[str, Repeater], priorities: dict[str, Any]) -> bool:
    copies = getattr(priorities.get(source), "copies", {}) or {}
    originals = copies.get(normalize_country(repeater.country or ""), frozenset())
    return any(original in voting for original in originals)


def _fm_network_seen(group: dict[str, Repeater], priorities: dict[str, Any]) -> list[str]:
    """Enrich sources that saw an FM link network (EchoLink, FM-Funknetz) online on this
    exact output frequency - they join a group only there (DECISIONS #412), so this is a
    vote for FM on this channel (owner, DB0BLG: "FM-Funknetz + EchoLink spricht klar für FM")."""
    enrich = _enrich_sources(priorities)
    return sorted(
        source for source, repeater in group.items()
        if source in enrich and repeater.online and repeater.networks
        # Only FM networks: DF6AX's record joins a callsign's DMR and FM networks at one
        # frequency (DB0BLG 439.8875: BrandMeister + EchoLink + FM-Funknetz) - no FM evidence.
        and all(NETWORK_MODES.get(network) == "FM" for network in repeater.networks)
    )


def _unconfirmed_brandmeister_dmr(group: dict[str, Repeater], priorities: dict[str, Any]) -> list[str]:
    """Voting sources claiming DMR on BrandMeister here although BrandMeister itself (active,
    lists every repeater seen in 30 days) does not see the repeater on this frequency, while
    an FM network sees it online - then the DMR entry is taken as stale (DB0BLG: radioid.net
    439.0375 DMR, its BrandMeister device last reported 439.8875 months ago). Empty = DMR stays."""
    if "brandmeister" not in priorities or "brandmeister" in group or not _fm_network_seen(group, priorities):
        return []
    voting = _voting(group, priorities)
    if not any("DMR" in repeater.modes and "BrandMeister" in repeater.networks for repeater in voting.values()):
        return []
    return sorted(source for source, repeater in voting.items() if "DMR" in repeater.modes)


def _ordered_sources(group: dict[str, Any], priorities: dict[str, Any], field_group: str) -> list[str]:
    """The group's source keys, best rank for `field_group` first (see
    repeater_sources.RepeaterSource.priority); an unknown key ranks last, ties by name."""
    def rank(source: str) -> tuple[int, str]:
        entry = priorities.get(source)
        return (entry.rank(field_group) if entry is not None else 1_000, source)

    return sorted(group, key=rank)


def complete_missing_inputs(repeaters: list[Repeater], country: str) -> int:
    """Fill in the input of every repeater a source lists without one (tx == rx: dashboards
    know only the output, some lists leave the input blank) from `country`'s band plan, where
    the output lies in exactly one repeater range (bandplan.Bandplan.repeater_input()).
    Owner: if it is not unambiguous, leave it empty - no guessing; a country missing from the
    band plan data gets nothing (no ITU-region fallback for an unknown country). Returns how
    many were filled."""
    import bandplan  # deferred: bandplan.py builds on this module

    plan = bandplan.shipped_for_country(normalize_country(country) if country else None)
    if plan.country is None:
        return 0
    filled = 0
    for repeater in repeaters:
        if abs(repeater.tx_frequency - repeater.rx_frequency) > 1e-6:
            continue
        computed = plan.repeater_input(repeater.rx_frequency)
        if computed is not None:
            repeater.tx_frequency = computed
            repeater.tx_from_bandplan = True
            filled += 1
    return filled


# What parsing hostile or broken source data raises - never a network or program state error.
_MALFORMED_DATA_ERRORS = (TypeError, ValueError, AttributeError, KeyError, IndexError, OverflowError)


class MalformedRecords:
    """Per-record guard of a source parser: `with guard:` around one record's conversion
    skips that record when it is malformed, instead of losing the whole source to one bad
    entry; report() warns once with the count. Shared by every single-file parser."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.skipped = 0

    def __enter__(self) -> "MalformedRecords":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        if exc_type is not None and issubclass(exc_type, _MALFORMED_DATA_ERRORS):
            self.skipped += 1
            return True
        return False

    def report(self) -> None:
        if self.skipped:
            warnings.warn(f"{self.label}: {self.skipped} malformed record(s) skipped.")


def _fetch_sources(
    country: str, sources: Sequence[Any], force_refresh: bool,
) -> tuple[dict[str, list[Repeater]], dict[str, dict[str, list[ChannelConflict]]]]:
    """Every source covering `country`, fetched and deduplicated per source - shared by
    build_country_repeaters() and compare_country_channels(). A source failing with
    source_cache.SourceFetchError is warned about and left out, never fatal: one
    unreachable list must not cost the whole country (the same tolerance RepeaterBook and
    repeatermap.de always had)."""
    from source_cache import SourceFetchError

    per_source: dict[str, list[Repeater]] = {}
    source_conflicts: dict[str, dict[str, list[ChannelConflict]]] = {}
    for source in sources:
        if not source.covers(country):
            continue
        try:
            fetched = source.fetch(country, force_refresh=force_refresh)
        except SourceFetchError as exc:
            warnings.warn(str(exc))
            continue
        except _MALFORMED_DATA_ERRORS as exc:
            # A source answering with malformed data (wrong JSON types, broken encoding)
            # costs only that source, like an unreachable one (DECISIONS #518).
            warnings.warn(f"{source.label}: malformed data for {country!r} ({type(exc).__name__}: {exc}); source skipped.")
            continue
        complete_missing_inputs(fetched.repeaters, country)
        conflicts = {callsign: list(found) for callsign, found in (fetched.conflicts or {}).items()}
        for repeater in fetched.repeaters:
            import_conflicts = (
                trim_callsign_text(repeater, source.key),  # first: the others key by callsign
                fix_offset_sign(repeater, source.key),
                split_tone_burst(repeater, source.key),
            )
            for import_conflict in import_conflicts:
                if import_conflict is not None:
                    conflicts.setdefault(repeater.callsign, []).append(import_conflict)
            complete_whole_tones(repeater)
        per_source[source.key] = _dedupe_source_repeaters(fetched.repeaters)
        if conflicts:
            source_conflicts[source.key] = conflicts
    return per_source, source_conflicts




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


def _swapped_frequency_orientations(
    group: dict[str, Repeater], priorities: dict[str, Any],
) -> tuple[list[str], list[str]] | None:
    """Split a group into its two exact RX/TX orientations, or return None unless every
    source reports the same unordered pair and at least one source reverses it."""
    ordered_sources = _ordered_sources(group, priorities, "frequency")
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


def _resolved_frequency_primary(group: dict[str, Repeater], priorities: dict[str, Any]) -> Repeater:
    """Select frequency orientation by a proven reversal majority, falling back to the
    higher RX/output frequency only for an exact tie; unrelated disagreements retain source
    priority through `ordered`."""
    ordered = _ordered_sources(group, priorities, "frequency")
    orientations = _swapped_frequency_orientations(group, priorities)
    if orientations is None:
        return group[ordered[0]]
    same, reversed_sources = orientations
    if len(same) != len(reversed_sources):
        winning_sources = set(same if len(same) > len(reversed_sources) else reversed_sources)
        return next(group[source] for source in ordered if source in winning_sources)
    return max(group.values(), key=lambda repeater: repeater.rx_frequency)


def _has_listed_input(repeater: Repeater) -> bool:
    """Whether the source itself lists an input (TX) different from the output - not left
    empty (TX == RX) and not filled from the band plan (complete_missing_inputs())."""
    return abs(repeater.tx_frequency - repeater.rx_frequency) > 1e-6 and not repeater.tx_from_bandplan


def _resolved_input(primary: Repeater, voting: dict[str, Repeater], priorities: dict[str, Any]) -> tuple[float, bool]:
    """(tx_frequency, tx_from_bandplan) for the merged channel. Owner: only sources with a
    real input decide the input - a higher-ranked source without one (TX == RX) used to
    win over a lower-ranked source that lists it, which made a duplex repeater a simplex
    channel. A listed input beats a band-plan-filled one, which beats none; among equals
    the frequency ranking decides. Records with another output (a reversed pair) are
    skipped, so the orientation _resolved_frequency_primary() chose stays."""
    if _has_listed_input(primary):
        return primary.tx_frequency, False
    same_output = [
        voting[source] for source in _ordered_sources(voting, priorities, "frequency")
        if abs(voting[source].rx_frequency - primary.rx_frequency) <= FREQUENCY_MATCH_TOLERANCE_MHZ
    ]
    listed = next((record for record in same_output if _has_listed_input(record)), None)
    if listed is not None:
        return listed.tx_frequency, False
    if not primary.tx_from_bandplan:
        filled = next((record for record in same_output if record.tx_from_bandplan), None)
        if filled is not None:
            return filled.tx_frequency, True
    return primary.tx_frequency, primary.tx_from_bandplan


def _resolve_group(group: dict[str, Repeater], priorities: dict[str, Any]) -> Repeater | None:
    """Collapse one _cluster_by_source() group (one or more sources' own record of the same
    real channel) into a single Repeater for build_country_repeaters(). Each disputed field
    (rx_frequency, tx_frequency, color_code, ctcss_uplink, ctcss_downlink, latitude/
    longitude) takes the value from the best-ranked source for that field that has one at
    all - covering both "sources disagree" (the higher-priority source's own value wins,
    the lower-priority one is discarded) and "the highest-priority source doesn't have this
    repeater/field at all" (falls through to the next one) with the same single rule. An
    exact RX/TX reversal is the deliberate exception: source majority selects its orientation,
    while a tie selects the higher RX/output frequency. Fields where "disputed" isn't really
    meaningful (modes, networks, city, state, notes, sources) still union/gap-fill across
    every contributing source regardless of priority, same as the older _merge_into() already
    did."""
    voting = _voting(group, priorities)
    if not voting:
        return None  # only enrich sources know it (a hotspot, a link) - never a channel

    def ordered(field_group: str) -> list[Repeater]:
        return [group[source] for source in _ordered_sources(group, priorities, field_group)]

    primary = voting[_ordered_sources(voting, priorities, "frequency")[0]]
    frequency_primary = _resolved_frequency_primary(voting, priorities)
    tones = _tone_decision(group, priorities)
    located = next((r for r in ordered("location") if r.latitude is not None and r.longitude is not None), None)
    latitude = located.latitude if located is not None else None
    longitude = located.longitude if located is not None else None
    tx_frequency, tx_from_bandplan = _resolved_input(frequency_primary, voting, priorities)
    result = Repeater(
        callsign=primary.callsign,
        rx_frequency=frequency_primary.rx_frequency,
        tx_frequency=tx_frequency,
        band=_band_for(frequency_primary.rx_frequency),
        color_code=next((r.color_code for r in ordered("color_code") if r.color_code is not None), None),
        ctcss_uplink=tones.uplink,
        ctcss_downlink=tones.downlink,
        latitude=latitude,
        longitude=longitude,
        grid_square=_maidenhead(latitude, longitude) if latitude is not None and longitude is not None else "",
    )
    result.tx_from_bandplan = tx_from_bandplan
    result.status = _status_decision(group, priorities)[0]
    onlines = [repeater.online for repeater in group.values() if repeater.online is not None]
    result.online = any(onlines) if onlines else None
    bursts = [repeater.tone_burst for repeater in group.values() if repeater.tone_burst is not None]
    result.tone_burst = any(bursts) if bursts else None
    for source, repeater in group.items():
        if source in voting:
            # An enrich source's FM-only view of the site must not add modes to its channel.
            result.modes |= repeater.modes
        result.networks |= repeater.networks
        result.city = result.city or repeater.city
        result.state = result.state or repeater.state
        result.notes = result.notes or repeater.notes
        result.sources.update(repeater.sources)
    if _fm_network_seen(group, priorities):
        result.modes.add("FM")
    if _unconfirmed_brandmeister_dmr(group, priorities):
        result.modes.discard("DMR")
        result.networks = {network for network in result.networks if NETWORK_MODES.get(network) != "DMR"}
    return result


def resolve_comparison(comparison: "ChannelComparison", sources: Sequence[Any]) -> tuple[Repeater | None, str]:
    """What build_country_repeaters() makes of one comparison group: (merged Repeater or
    None, verdict) with verdict "channel", "dropped" (status inactive/planned) or
    "enrich_only". Comparison and merge share _cluster_by_source(), so this is the real
    merge of exactly this group - manual channels and the radio's band/mode limits apply
    later and are not part of it."""
    merged = _resolve_group(dict(comparison.per_source), _source_priorities(sources))
    if merged is None:
        return None, "enrich_only"
    merged.country = comparison.country
    return merged, ("channel" if merged.status in (None, "active") else "dropped")


def comparison_without(comparison: "ChannelComparison", sources: Sequence[Any], excluded: str) -> "ChannelComparison":
    """`comparison` as if source `excluded` had never reported it: its record gone and the
    cross-source conflicts computed again. Dropping only the conflicts that name it is not
    enough - a conflict among the others can still carry its value (a tone "taken from
    another source"). Conflicts not reproducible from the records (a source's own, a border
    check) are kept unless they name `excluded`."""
    if excluded not in comparison.per_source:
        return comparison
    priorities = _source_priorities(sources)
    provided = {key: value for key, value in (comparison.provided or {}).items() if key != excluded}
    group = {key: value for key, value in comparison.per_source.items() if key != excluded}

    def identity(conflict: ChannelConflict) -> tuple:
        return conflict.field, conflict.description, tuple(conflict.sources), repr(conflict.params)

    reproducible = {identity(c) for c in _compare_group(dict(comparison.per_source), priorities, None, comparison.provided)}
    conflicts = _compare_group(group, priorities, None, provided) if _voting(group, priorities) else []
    conflicts += [
        conflict for conflict in comparison.conflicts
        if identity(conflict) not in reproducible and excluded not in conflict.sources
        and not any(excluded in str(value) for value in conflict.params.values())
    ]
    return dataclasses.replace(comparison, per_source=group, conflicts=conflicts, provided=provided)


def cached_countries(sources: Sequence[Any]) -> list[str]:
    """Every country some per-country source (repeater_sources.RepeaterSource with
    per_country_cache) already has a cache file for - lets a caller offer "every country
    already fetched at least once" without the user having to pick countries by hand.
    Doesn't fetch anything itself."""
    found: set[str] = set()
    for source in sources:
        if source.per_country_cache:
            found.update(source.cached_countries())
    return sorted(found)


def compare_country_channels(
    country: str,
    sources: Sequence[Any],
    force_refresh: bool = False,
    borders_dir: Path | None = None,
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
    per_source, source_conflicts = _fetch_sources(country, sources, force_refresh)
    priorities = _source_priorities(sources)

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

    groups = _cluster_by_source(per_source, _enrich_sources(priorities))
    provided = {source: provided_fields(records) for source, records in per_source.items()}

    comparisons = []
    for group in groups:
        if not _voting(group, priorities):
            continue  # only enrich sources: hotspots/links, nothing a codeplug would hold
        conflicts = _compare_group(group, priorities, source_conflicts, provided)
        if borders_dir is not None:
            conflicts += _location_conflicts(group, country, borders_dir)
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
                group_warnings.append(i18n.message(
                    "{source} listet {callsign} auch bei {frequencies} - vermutlich ein "
                    "eigenständiger weiterer Kanal, kein Widerspruch.",
                    source=source_name, callsign=repeater.callsign, frequencies=freq_list,
                ))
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
                else ChannelConflict(conflict.field, "low", conflict.description, conflict.sources, conflict.params)
                for conflict in conflicts
            ]
        representative = next(iter(group.values())).callsign
        comparisons.append(ChannelComparison(
            callsign=representative, country=country, per_source=dict(group), conflicts=conflicts,
            warnings=group_warnings, provided={source: provided[source] for source in group if source in provided},
        ))
    return comparisons


def _location_conflicts(group: dict[str, Repeater], country: str, borders_dir: Path) -> list[ChannelConflict]:
    """Per source: coordinates far outside the repeater's own country (country_borders.
    OUTSIDE_COUNTRY_KM) - a wrong location no other source has to disagree with. Owner:
    two German repeaters a source placed in the English Channel. A position cpgen
    estimated itself (geocoded city, location_estimated) is not the source's claim."""
    import country_borders

    conflicts = []
    for source_name, repeater in sorted(group.items()):
        if repeater.latitude is None or repeater.longitude is None or repeater.location_estimated:
            continue
        distance = country_borders.km_outside(country, repeater.latitude, repeater.longitude, borders_dir)
        if distance is None or distance <= country_borders.OUTSIDE_COUNTRY_KM:
            continue
        conflicts.append(ChannelConflict(
            "location_outside", "medium",
            "{source}: Standort {lat}, {lon} liegt {km} km außerhalb von {country} - "
            "vermutlich falsche Koordinaten.",
            (source_name,),
            {"source": source_name, "lat": f"{repeater.latitude:.4f}", "lon": f"{repeater.longitude:.4f}",
             "km": f"{distance:.0f}", "country": country},
        ))
    return conflicts


def _compare_group(
    group: dict[str, Repeater], priorities: "dict[str, Any]",
    source_conflicts: dict[str, dict[str, list[ChannelConflict]]] | None = None,
    provided: dict[str, frozenset[str]] | None = None,
) -> list[ChannelConflict]:
    conflicts: list[ChannelConflict] = []
    full_group = group
    # Frequencies, color code and callsign spelling are compared among voting sources only -
    # an enrich source has no input frequency to compare (see _voting()).
    group = _voting(full_group, priorities)

    # Per-source, not cross-source like every check below: each source's own TX frequency is
    # checked against the amateur bands on its own merits, regardless of what any other source
    # says about this same channel. Not passing `band=` - see codeplug._build_channels()'s own
    # identical fix (auto-detects TX's own band instead of forcing it to match RX's band label),
    # needed for the same reason: a legitimate cross-band repeater (RX/TX on different bands)
    # must not be flagged just because TX isn't in RX's own band. A TX that a reversed
    # offset sign fixes was already fixed in _fetch_sources() (fix_offset_sign(), its own
    # "medium" conflict), so this only fires for one out of band either way.
    for source_name, repeater in sorted(group.items()):
        if frequency_in_amateur_band(repeater.tx_frequency, country=repeater.country,
                                     bandwidth_khz=channel_bandwidth_khz(repeater)):
            continue
        conflicts.append(ChannelConflict(
            "tx_out_of_band", "critical",
            "{source}: TX {tx} MHz liegt außerhalb jedes bekannten "
            "Amateurfunkbands (auch mit umgekehrtem Offset-Vorzeichen nicht behebbar).",
            (source_name,), {"source": source_name, "tx": f"{repeater.tx_frequency:.4f}"},
        ))
    # A source whose records must all be registered elsewhere too (expected_in): a group
    # without that source means one of the two lists is wrong (BrandMeister vs radioid.net).
    for source_name in sorted(full_group):
        expected = getattr(priorities.get(source_name), "expected_in", None)
        if expected and expected in priorities and expected not in full_group:
            conflicts.append(ChannelConflict(
                "missing_listing", "critical",
                "{source} kennt das Relais, {expected} nicht - jedes Relais bei {source} "
                "sollte bei {expected} registriert sein (falsches Rufzeichen, falsche Frequenz oder "
                "fehlende Registrierung).",
                (expected,), {"source": source_name, "expected": expected},
            ))
    # A mode some sources list that a confirming source (confirms_mode: ircDDB for D-Star)
    # has not seen for long - a hint only, the mode stays (DECISIONS #451).
    for checker_key, checker in priorities.items():
        mode = getattr(checker, "confirms_mode", None)
        listing = sorted(source for source, repeater in group.items() if mode and mode in repeater.modes)
        if not mode or not listing or checker_key in full_group:
            continue
        representative = full_group[listing[0]]
        note = checker.unconfirmed_mode(representative.callsign, representative.country)
        if note:
            conflicts.append(ChannelConflict(
                "modes", "low", "{note} - {sources}", tuple(listing), {"note": note, "sources": ", ".join(listing)},
            ))
    # No source gives an input and the band plan could not fill it: the channel becomes
    # simplex (TX = RX). Right for a real simplex repeater, unusable for a duplex one - so
    # shown, "low" because it may well be correct (owner). Hotspots are simplex by nature.
    if group and not any(abs(r.tx_frequency - r.rx_frequency) > 1e-6 for r in group.values()):
        missing = sorted(source for source, repeater in group.items() if not repeater.is_hotspot)
        if missing:
            conflicts.append(ChannelConflict(
                "tx_frequency", "low",
                "Keine Eingabefrequenz gelistet ({sources}), der Bandplan ergibt keine "
                "eindeutige - Kanal wird simplex (TX = RX) erzeugt. Ist es kein Simplex-Relais, der "
                "Quelle die Eingabe melden.",
                tuple(missing), {"sources": ", ".join(missing)},
            ))
    callsigns = {source: repeater.callsign for source, repeater in group.items()}
    normalized_callsigns = {source: _strip_harmless_callsign_suffix(value) for source, value in callsigns.items()}
    if len(set(normalized_callsigns.values())) > 1:
        detail = ", ".join(f"{source}: {value}" for source, value in sorted(callsigns.items()))
        conflicts.append(ChannelConflict(
            "callsign", "low", "Rufzeichen-Schreibweise weicht ab - {detail}", params={"detail": detail},
        ))

    swapped_orientations = _swapped_frequency_orientations(group, priorities)
    if swapped_orientations is not None:
        same, reversed_sources = swapped_orientations
        severity = "medium" if len(same) != len(reversed_sources) else "critical"
        majority = i18n.message("Mehrheit" if severity == "medium" else "keine Mehrheit")
        detail = ", ".join(
            f"{source}: RX {repeater.rx_frequency:.4f} / TX {repeater.tx_frequency:.4f} MHz"
            for source, repeater in sorted(group.items())
        )
        conflicts.append(ChannelConflict(
            "frequency_direction", severity,
            "RX/TX-Frequenzen vertauscht ({majority}) - {detail}", params={"majority": majority, "detail": detail},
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
                    "Unterschiedliche RX-Frequenz (Mehrheit {value} MHz: {sources}) - {detail}",
                    params={"value": f"{value:.4f}", "sources": ", ".join(sorted(sources)), "detail": detail},
                ))
            else:
                conflicts.append(ChannelConflict(
                    "rx_frequency", "critical", "Unterschiedliche RX-Frequenz (keine Mehrheit) - {detail}",
                    params={"detail": detail},
                ))

        # A source without an input (TX == RX) does not disagree about it - it lacks it, and
        # _resolved_input() takes it from the others; reported as "low", not as a TX conflict.
        with_input = {source: repeater for source, repeater in group.items()
                      if abs(repeater.tx_frequency - repeater.rx_frequency) > 1e-6}
        without_input = sorted(source for source in group if source not in with_input)
        if with_input and without_input:
            conflicts.append(ChannelConflict(
                "tx_frequency", "low",
                "Keine Eingabefrequenz gelistet ({missing}) - von {sources} übernommen.",
                tuple(without_input), {"missing": ", ".join(without_input), "sources": ", ".join(sorted(with_input))},
            ))
        tx_values = {source: repeater.tx_frequency for source, repeater in (with_input or group).items()}
        if max(tx_values.values()) - min(tx_values.values()) > FREQUENCY_MATCH_TOLERANCE_MHZ:
            detail = ", ".join(f"{source}: {value:.4f} MHz" for source, value in sorted(tx_values.items()))
            majority = _majority_value(tx_values, FREQUENCY_MATCH_TOLERANCE_MHZ)
            if majority is not None:
                value, sources = majority
                conflicts.append(ChannelConflict(
                    "tx_frequency", "medium",
                    "Unterschiedliche TX-Frequenz (Mehrheit {value} MHz: {sources}) - {detail}",
                    params={"value": f"{value:.4f}", "sources": ", ".join(sorted(sources)), "detail": detail},
                ))
            else:
                conflicts.append(ChannelConflict(
                    "tx_frequency", "critical", "Unterschiedliche TX-Frequenz (keine Mehrheit) - {detail}",
                    params={"detail": detail},
                ))

    color_codes = {source: repeater.color_code for source, repeater in group.items() if repeater.color_code is not None}
    if len(set(color_codes.values())) > 1:
        detail = ", ".join(f"{source}: {value}" for source, value in sorted(color_codes.items()))
        majority = _majority_value(color_codes)
        if majority is not None:
            value, sources = majority
            conflicts.append(ChannelConflict(
                "color_code", "medium",
                "Unterschiedlicher Farbcode (Mehrheit {value}: {sources}) - {detail}",
                params={"value": value, "sources": ", ".join(sorted(sources)), "detail": detail},
            ))
        else:
            conflicts.append(ChannelConflict(
                "color_code", "critical", "Unterschiedlicher Farbcode (keine Mehrheit) - {detail}",
                params={"detail": detail},
            ))

    conflicts.extend(_mode_conflicts(group, priorities))
    stale_dmr = _unconfirmed_brandmeister_dmr(full_group, priorities)
    if stale_dmr:
        conflicts.append(ChannelConflict(
            "modes", "medium",
            "DMR nur laut {dmr}; BrandMeister sieht das Relais auf dieser Frequenz nicht, {fm} "
            "sehen es online mit FM - als FM-Kanal übernommen, DMR weggelassen.",
            sources=tuple(stale_dmr),
            params={"dmr": ", ".join(stale_dmr), "fm": ", ".join(_fm_network_seen(full_group, priorities))},
        ))
    conflicts.extend(_locator_conflicts(full_group, priorities))
    conflicts.extend(_ctcss_conflicts(full_group, priorities))
    conflicts.extend(_fm_tone_conflicts(full_group, priorities, provided))
    conflicts.extend(_status_conflicts(full_group, priorities))

    # Conflicts a source reports itself for its own record (see repeater_sources.SourceFetch).
    for source_name, repeater in full_group.items():
        conflicts.extend((source_conflicts or {}).get(source_name, {}).get(repeater.callsign, []))

    return conflicts


def _mode_conflicts(group: dict[str, Repeater], priorities: dict[str, Any]) -> list[ChannelConflict]:
    """Voting sources missing a mode another source reports - but only a mode they could
    list at all (RepeaterSource.listed_modes: radioid.net/BrandMeister DMR, ircDDB D-Star,
    the DL3EL list FM). radioid "DMR" for a DMR+FM repeater is complete; HearHam "DMR" for
    it lacks FM (owner, DB0WMB). A source with no modes is incomplete, not wrong. "low":
    the merge unions all modes (_resolve_group()), so the channel is right either way."""
    modes = {source: set(repeater.modes) for source, repeater in group.items() if repeater.modes}
    all_modes = set().union(*modes.values()) if modes else set()
    missing = {}
    for source, listed in sorted(modes.items()):
        limit = getattr(priorities.get(source), "listed_modes", None)
        lacking = (all_modes if limit is None else all_modes & set(limit)) - listed
        if lacking:
            missing[source] = lacking
    if not missing:
        return []
    detail = [
        i18n.message("{source}: fehlt {modes}", source=source, modes="/".join(sorted(lacking)))
        for source, lacking in missing.items()
    ]
    listed_detail = ", ".join(f"{source}: {'/'.join(sorted(modes[source]))}" for source in sorted(modes))
    return [ChannelConflict(
        "modes", "low", "Modi unvollständig (alle werden übernommen) - {detail} ({listed})",
        params={"detail": detail, "listed": listed_detail},
    )]


# Repeater attributes a source may or may not deliver at all (provided_fields()).
PROVIDABLE_FIELDS = (
    "callsign", "rx_frequency", "tx_frequency", "modes", "networks", "color_code", "ctcss_uplink",
    "ctcss_downlink", "tone_burst", "status", "online", "city", "latitude", "grid_square", "notes",
)


def provided_fields(records: Sequence[Repeater]) -> frozenset[str]:
    """The PROVIDABLE_FIELDS a source fills for at least one of `records` (one country) -
    taken from the data rather than a hand-kept list per source, so it can never drift from
    what a parser really reads. A field no record has is one the source cannot deliver
    (repeatermap.de: no CTCSS tones, radioid.net: no coordinates) - its gap is no error."""
    found = set()
    for name in PROVIDABLE_FIELDS:
        for record in records:
            value = getattr(record, name, None)
            if value is not None and value != "" and value != set() and value != []:
                found.add(name)
                break
    if any(record.tx_from_bandplan for record in records) and all(record.tx_from_bandplan for record in records):
        found.discard("tx_frequency")  # only outputs, inputs all filled from the band plan
    return frozenset(found)


def fm_tone_gaps(
    group: dict[str, Repeater], priorities: dict[str, Any], provided: dict[str, frozenset[str]] | None = None,
) -> list[str]:
    """Sources listing FM without an access tone for a repeater that does FM and DMR - there
    FM only makes sense with CTCSS (owner): without it every DMR burst would open the FM
    side. A source that cannot list FM (RepeaterSource.listed_modes) or delivers no tones at
    all (`provided`, provided_fields(): repeatermap.de) is never asked for one. Shared by
    the conflict below and the detail window / correction reports."""
    all_modes = set().union(*(repeater.modes for repeater in group.values())) if group else set()
    if not {"FM", "DMR"} <= all_modes:
        return []
    gaps = []
    for source, repeater in sorted(group.items()):
        limit = getattr(priorities.get(source), "listed_modes", None)
        if provided and source in provided and "ctcss_uplink" not in provided[source]:
            continue
        if "FM" in repeater.modes and repeater.ctcss_uplink is None and (limit is None or "FM" in limit):
            gaps.append(source)
    return gaps


def _fm_tone_conflicts(
    group: dict[str, Repeater], priorities: dict[str, Any], provided: dict[str, frozenset[str]] | None = None,
) -> list[ChannelConflict]:
    """FM+DMR repeater with sources lacking the FM tone: "low" when another source has one
    (the merge fills it in), "medium" when no source does - the generated FM channel then
    has no tone and very likely cannot open the repeater."""
    gaps = fm_tone_gaps(group, priorities, provided)
    if not gaps:
        return []
    tones = sorted({round(repeater.ctcss_uplink, 1) for repeater in group.values() if repeater.ctcss_uplink is not None})
    if tones:
        known = "/".join(f"{tone:.1f}" for tone in tones)
        return [ChannelConflict(
            "ctcss", "low",
            "FM ohne CTCSS-Subton an einem FM/DMR-Relais (Subton {tone} Hz von anderer Quelle übernommen) - {sources}",
            params={"tone": known, "sources": ", ".join(gaps)},
        )]
    return [ChannelConflict(
        "ctcss", "medium",
        "FM/DMR-Relais ohne bekannten CTCSS-Subton - FM ist dort nur mit CTCSS-Subton sinnvoll - {sources}",
        params={"sources": ", ".join(gaps)},
    )]


_TONE_TOLERANCE_HZ = 0.05


@dataclass
class ToneDecision:
    """The merged channel's access tones and how the uplink was chosen: "single" (one
    value among the voting sources), "majority", "confirmed" (tie broken by enrich sources),
    "rank" (tie, best tone rank), "enrich" (only enrich sources state one), "" (none)."""

    uplink: float | None
    downlink: float | None
    how: str
    tied: list[float] = field(default_factory=list)
    confirming: list[str] = field(default_factory=list)


def _tone_decision(group: dict[str, Repeater], priorities: dict[str, Any]) -> ToneDecision:
    """Owner (DB0ET: DL3EL 88.5 against RepeaterBook and EchoLink 67.0, and RX 67.0 from
    EchoLink next to TX 88.5 from DL3EL): the uplink tone by majority of the voting sources;
    a tie goes to the value an enrich source (EchoLink, FM-Funknetz, DF6AX - the sysop's own
    node settings or a live dashboard) confirms, only then to the best tone rank. The
    downlink tone is taken only from a source whose uplink is the chosen one, so a channel
    never mixes the tones of two different sources (DECISIONS #450)."""
    voting = _voting(group, priorities)
    voting_tones = {source: r.ctcss_uplink for source, r in voting.items() if r.ctcss_uplink is not None}
    buckets: list[tuple[float, list[str]]] = []
    for source in _ordered_sources(voting_tones, priorities, "ctcss"):
        tone = voting_tones[source]
        for value, members in buckets:
            if abs(value - tone) <= _TONE_TOLERANCE_HZ:
                members.append(source)
                break
        else:
            buckets.append((tone, [source]))
    tied: list[float] = []
    confirming: list[str] = []
    if not buckets:
        enrich = [group[source] for source in _ordered_sources(group, priorities, "ctcss")
                  if source not in voting and group[source].ctcss_uplink is not None]
        uplink, how = (enrich[0].ctcss_uplink, "enrich") if enrich else (None, "")
    else:
        top = max(len(members) for _value, members in buckets)
        leaders = [(value, members) for value, members in buckets if len(members) == top]
        if len(buckets) == 1:
            uplink, how = leaders[0][0], "single"
        elif len(leaders) == 1:
            uplink, how = leaders[0][0], "majority"
        else:
            tied = [value for value, _members in leaders]
            support = {
                value: [source for source, r in group.items() if source not in voting
                        and r.ctcss_uplink is not None and abs(r.ctcss_uplink - value) <= _TONE_TOLERANCE_HZ]
                for value in tied
            }
            most = max(len(names) for names in support.values())
            confirmed = [value for value in tied if most and len(support[value]) == most]
            if len(confirmed) == 1:
                uplink, how, confirming = confirmed[0], "confirmed", sorted(support[confirmed[0]])
            else:
                # Buckets are built in tone-rank order, so the first leader holds the best rank.
                uplink, how = leaders[0][0], "rank"
    downlink = None
    for source in _ordered_sources(group, priorities, "ctcss"):
        record = group[source]
        same_uplink = (record.ctcss_uplink is None if uplink is None
                       else record.ctcss_uplink is not None and abs(record.ctcss_uplink - uplink) <= _TONE_TOLERANCE_HZ)
        if same_uplink and record.ctcss_downlink is not None:
            downlink = record.ctcss_downlink
            break
    return ToneDecision(uplink, downlink, how, tied, confirming)


def _ctcss_conflicts(group: dict[str, Repeater], priorities: dict[str, Any]) -> list[ChannelConflict]:
    """Different access (uplink) tones, described by the same decision the merge takes
    (_tone_decision()): "medium" when a majority or an enrich source's confirmation settles
    it, "critical" when only the rank does. Only an enrich source deviating (its tone is
    used only when no voting source has one): "medium"."""
    tones = {source: repeater.ctcss_uplink for source, repeater in group.items() if repeater.ctcss_uplink is not None}
    if len({round(tone, 1) for tone in tones.values()}) < 2:
        return []
    detail = ", ".join(f"{source}: {tone:.1f} Hz" for source, tone in sorted(tones.items()))
    decision = _tone_decision(group, priorities)
    chosen = f"{decision.uplink:.1f} Hz" if decision.uplink is not None else "-"
    if decision.how in ("single", "enrich", ""):
        return [ChannelConflict(
            "ctcss", "medium", "Unterschiedlicher CTCSS-Ton (Anreicher-Quelle weicht ab) - {detail}",
            params={"detail": detail},
        )]
    if decision.how == "majority":
        return [ChannelConflict(
            "ctcss", "medium", "Unterschiedlicher CTCSS-Ton (Mehrheit {chosen}) - {detail}",
            params={"chosen": chosen, "detail": detail},
        )]
    if decision.how == "confirmed":
        return [ChannelConflict(
            "ctcss", "medium",
            "Unterschiedlicher CTCSS-Ton (Gleichstand, {sources} bestätigt {chosen}) - {detail}",
            params={"sources": ", ".join(decision.confirming), "chosen": chosen, "detail": detail},
        )]
    return [ChannelConflict(
        "ctcss", "critical", "Unterschiedlicher CTCSS-Ton (keine Mehrheit, Rang entscheidet: {chosen}) - {detail}",
        params={"chosen": chosen, "detail": detail},
    )]


def _status_votes(group: dict[str, Repeater]) -> dict[str, str]:
    """{source: "active"/"inactive"/"planned"} of every source that states a status. A
    dashboard seeing the node online (`online` True) counts as an "active" vote; a source
    that merely lists the repeater states nothing (radioid.net keeps dead repeaters too)."""
    votes = {}
    for source, repeater in group.items():
        if repeater.status:
            votes[source] = repeater.status
        elif repeater.online:
            votes[source] = "active"
    return votes


def _status_decision(group: dict[str, Repeater], priorities: dict[str, Any]) -> tuple[str | None, bool]:
    """(status, by_majority). Owner: QRT by majority - "off" (inactive or planned) wins only
    with more votes than "active", and vice versa. A tie goes to "active" if a dashboard saw
    the repeater online at its last fetch (hours old at most - a list's QRT entry can be
    years stale, e.g. HearHam "inactive" against FM-Funknetz online for DM0BT); otherwise to
    the best status-ranked source that voted (a national list before a dashboard). Off-votes
    split between inactive and planned resolve the same way among themselves."""
    votes = _status_votes(group)
    if not votes:
        return None, False
    off = {source: status for source, status in votes.items() if status != "active"}
    on_count = len(votes) - len(off)
    if len(off) != on_count:
        winner_off = len(off) > on_count
        by_majority = True
    elif any(group[source].online for source, status in votes.items() if status == "active"):
        winner_off = False
        by_majority = False
    else:
        best = _ordered_sources(votes, priorities, "status")[0]
        winner_off = votes[best] != "active"
        by_majority = False
    if not winner_off:
        return "active", by_majority
    inactive = sum(1 for status in off.values() if status == "inactive")
    planned = len(off) - inactive
    if inactive != planned:
        return ("inactive" if inactive > planned else "planned"), by_majority
    return off[_ordered_sources(off, priorities, "status")[0]], by_majority


def _status_conflicts(group: dict[str, Repeater], priorities: dict[str, Any]) -> list[ChannelConflict]:
    """Sources disagree whether the repeater is on air. "medium" when a majority decided,
    "critical" on a tie (decided by source rank)."""
    votes = _status_votes(group)
    if len({status for status in votes.values()}) < 2:
        return []
    labels = {"inactive": "QRT", "planned": "geplant", "active": "aktiv"}
    decision, by_majority = _status_decision(group, priorities)
    detail = [
        i18n.message("{source}: {status}", source=source,
                     status=i18n.message(labels.get(votes.get(source) or "", "gelistet")))
        for source in sorted(group)
    ]
    outcome = "Kanal bleibt" if decision == "active" else "Kanal entfällt"
    if by_majority:
        how = "Mehrheit"
    elif decision == "active" and any(repeater.online for repeater in group.values()):
        how = "Gleichstand, online gesehen entscheidet"
    else:
        how = "Gleichstand, beste Quelle entscheidet"
    return [ChannelConflict(
        "status", "medium" if by_majority else "critical",
        "Betriebsstatus weicht ab ({how}: {decision}, {outcome}) - {detail}",
        params={"how": i18n.message(how), "decision": i18n.message(labels.get(decision or "", "?")),
                "outcome": i18n.message(outcome), "detail": detail},
    )]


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


def rx_tx_fixing_offset_sign(
    rx: float, offset: float | None, country: str | None = None, bandwidth_khz: float = 12.5,
) -> tuple[float, float, float | None]:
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
    if frequency_in_amateur_band(tx, band=band, country=country, bandwidth_khz=bandwidth_khz):
        return rx, tx, None
    reversed_tx = rx - offset
    if frequency_in_amateur_band(reversed_tx, band=band, country=country, bandwidth_khz=bandwidth_khz):
        return round(max(rx, reversed_tx), 6), round(min(rx, reversed_tx), 6), tx
    return rx, tx, None


def trim_callsign_text(repeater: Repeater, source_name: str) -> ChannelConflict | None:
    """Keeps only the text before the first space of a callsign field - owner: "das
    rufzeichen ist quatsch ... nach dem ersten leerzeichen abschneiden". BrandMeister's
    device callsign is free text the sysop types: 363 of 2,955 repeater records (live,
    2026-12-22) add a place or label ("DB0AFZ DARC HQ", "IR0EF Perugia"), which then
    matched no other source and showed as "BrandMeister kennt das Relais, radioid nicht".
    Runs for every source in _fetch_sources(); the listed text stays in Repeater.listed."""
    parts = repeater.callsign.split()
    if len(parts) < 2:
        return None
    repeater.listed["callsign"] = repeater.callsign
    repeater.callsign = parts[0]
    return ChannelConflict(
        "callsign", "low",
        "{source}: Rufzeichenfeld enthält Zusatztext ({listed}) - nur {kept} übernommen.",
        (source_name,), {"source": source_name, "listed": repr(repeater.listed["callsign"]), "kept": repr(parts[0])},
    )


def split_tone_burst(repeater: Repeater, source_name: str) -> ChannelConflict | None:
    """Moves a 1750 Hz burst a source wrote into a CTCSS field (parse_ctcss() ->
    TONE_BURST_HZ) to Repeater.tone_burst and empties the tone - owner: "1750 ist kein
    sinnvoller ctcss. das ist tbst ... dann unter tbst speichern und den ctcss leer lassen.
    das ist ein konflikt" (DECISIONS #453). Runs for every source in _fetch_sources(); the
    listed value stays in Repeater.listed for the comparison."""
    fields = [name for name in ("ctcss_uplink", "ctcss_downlink")
              if getattr(repeater, name) is not None and abs(getattr(repeater, name) - TONE_BURST_HZ) < 1.0]
    if not fields:
        return None
    for name in fields:
        repeater.listed[name] = TONE_BURST_HZ
        setattr(repeater, name, None)
    repeater.tone_burst = True
    return ChannelConflict(
        "tone_burst", "low",
        "{source}: 1750 Hz im CTCSS-Feld - das ist ein Tonruf (1750 Hz), kein CTCSS-Ton; "
        "als Tonruf übernommen, CTCSS bleibt leer.",
        (source_name,), {"source": source_name},
    )


def complete_whole_tones(repeater: Repeater) -> None:
    """A tone written without its decimal ("118", "118.0") becomes the standard tone it can
    only mean (118.8), before any source votes: DF6AX lists a third of its tones like that,
    and each one counted as a different tone and could end up in a channel, where it opens
    no repeater. No conflict - the source is imprecise, not wrong; its own value stays in
    Repeater.listed for the comparison (DECISIONS #705)."""
    for name in ("ctcss_uplink", "ctcss_downlink"):
        value = getattr(repeater, name)
        completed = complete_ctcss(value)
        if completed != value:
            repeater.listed[name] = value
            setattr(repeater, name, completed)


def fix_offset_sign(repeater: Repeater, source_name: str) -> ChannelConflict | None:
    """Fixes a reversed offset sign in place - TX out of every band, but inside it with the
    offset reversed (rx_tx_fixing_offset_sign()) - for every source alike (_fetch_sources());
    it used to be radioid-only, so HearHam's DB0AWI (TX 446.0 at RX 438.4) reached the merge
    unfixed (DECISIONS #446). The source's own values stay in Repeater.listed for the
    comparison; the returned "medium" conflict reports it."""
    bandwidth = channel_bandwidth_khz(repeater)
    if frequency_in_amateur_band(repeater.tx_frequency, country=repeater.country or None, bandwidth_khz=bandwidth):
        return None
    listed_rx, listed_tx = repeater.rx_frequency, repeater.tx_frequency
    rx, tx, raw_tx = rx_tx_fixing_offset_sign(listed_rx, listed_tx - listed_rx, repeater.country or None, bandwidth)
    if raw_tx is None:
        return None
    repeater.listed["tx_frequency"] = listed_tx
    if abs(rx - listed_rx) > 1e-6:
        repeater.listed["rx_frequency"] = listed_rx
    repeater.rx_frequency, repeater.tx_frequency, repeater.band = rx, tx, _band_for(rx)
    warnings.warn(
        f"{source_name}: {repeater.callsign!r}: TX {listed_tx:.4f} MHz is outside the amateur band; "
        f"reversing the offset puts both inside it - using RX {rx:.4f} / TX {tx:.4f} MHz."
    )
    return ChannelConflict(
        "tx_offset_sign", "medium",
        "{source}: TX {listed_tx} MHz liegt außerhalb des Amateurfunkbands - mit "
        "umgekehrtem Offset liegen beide Frequenzen im Band; die höhere ({rx} MHz) wird "
        "als Relais-Ausgabe (RX), die niedrigere ({tx} MHz) als TX verwendet.",
        (source_name,), {"source": source_name, "listed_tx": f"{listed_tx:.4f}", "rx": f"{rx:.4f}", "tx": f"{tx:.4f}"},
    )


def _from_radioid(record: dict[str, Any]) -> Repeater | None:
    rx = _to_float(record.get("frequency"))
    if rx is None:
        return None
    offset = _to_float(record.get("offset"))
    tx = rx if offset is None else rx + offset  # a reversed sign is fixed in fix_offset_sign()

    # radioid.net's own data only - BrandMeister's device registry is a source of its own
    # now (repeater_sources.BrandmeisterSource, DECISIONS #444); the merge joins the two.
    # radioid.net has no coordinates; a repeater only it knows gets them from the city.
    networks = _networks_from_text(record.get("ipsc_network") or "")
    lat = lon = None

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
        sources={"radioid": record.get("locator")},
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


def from_brandmeister_repeater(device: dict[str, Any], country: str, as_of: Any) -> Repeater | None:
    """A BrandMeister registry repeater (Brandmeister.repeater_devices()) as its own
    source's record: the network tag and "online" only for a device connected at the
    registry's fetch time, like the radioid.net enrichment did before the split."""
    import brandmeister

    repeater = _from_cluster_member_device(device, country)
    if repeater is None:
        return None
    if brandmeister.device_actively_connected(device, as_of):
        repeater.online = True
    else:
        repeater.networks = set()
    return repeater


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
        ctcss_uplink=parse_ctcss(record.get(RB_PL_UPLINK)),
        ctcss_downlink=parse_ctcss(record.get(RB_PL_DOWNLINK)),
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
    if _truthy(record.get(RB_YSF)) or _has_node(record.get(RB_WIRES)):
        modes.add("C4FM")  # a Wires node is C4FM even without the YSF flag (DECISIONS #620)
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


_LOCATOR_PATTERN = re.compile(r"[A-R]{2}[0-9]{2}(?:[A-X]{2})?", re.IGNORECASE)


def normalize_locator(value: Any) -> str:
    """A source's Maidenhead locator in the usual spelling (field upper, subsquare lower:
    "JO50nw", same as _maidenhead()); "" if it is not a 4- or 6-character locator. Sources
    write it all upper case ("JO50NW"), which compared unequal to computed ones."""
    text = str(value or "").strip()
    if not _LOCATOR_PATTERN.fullmatch(text):
        return ""
    return text[:4].upper() + text[4:6].lower()


def _locator_mismatch(locator: str, latitude: float | None, longitude: float | None) -> str | None:
    """The locator `latitude`/`longitude` give, at `locator`'s own precision, if it differs
    from `locator` (case-insensitive); None if they agree or either side is missing."""
    locator = normalize_locator(locator)
    if not locator or latitude is None or longitude is None:
        return None
    computed = _maidenhead(latitude, longitude, len(locator))[: len(locator)]
    return None if computed.casefold() == locator.casefold() else computed


def _locator_conflicts(group: dict[str, Repeater], priorities: dict[str, Any]) -> list[ChannelConflict]:
    """Locators that do not fit coordinates: a source's locator against its own coordinates,
    or - for a source with a locator but no coordinates - against the coordinates the merge
    keeps (best "location"-ranked source with any). A source WITH coordinates is not checked
    against another source's: a few hundred metres between two sources' positions often
    cross a subsquare border, which is a coordinate difference, not a locator conflict.
    Most sources compute the locator from their coordinates; the ones that report their own
    (USKA, SRAL, ukrepeater.net, przemienniki.net, DF6AX) can disagree. "low": channels
    use the coordinates, the locator is informational."""
    located = next(
        (source for source in _ordered_sources(group, priorities, "location")
         if group[source].latitude is not None and group[source].longitude is not None),
        None,
    )
    problems = []
    for source, repeater in sorted(group.items()):
        own = _locator_mismatch(repeater.grid_square, repeater.latitude, repeater.longitude)
        if own is not None:
            problems.append(i18n.message(
                "{source}: Locator {locator}, eigene Koordinaten ergeben {computed}",
                source=source, locator=repeater.grid_square, computed=own,
            ))
            continue
        if located is not None and (repeater.latitude is None or repeater.longitude is None):
            kept = group[located]
            other = _locator_mismatch(repeater.grid_square, kept.latitude, kept.longitude)
            if other is not None:
                problems.append(i18n.message(
                    "{source}: Locator {locator}, übernommene Koordinaten ({located}) ergeben {computed}",
                    source=source, locator=repeater.grid_square, located=located, computed=other,
                ))
    if not problems:
        return []
    return [ChannelConflict(
        "locator", "low", "Locator passt nicht zu den Koordinaten - {problems}", params={"problems": problems},
    )]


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
                warnings.warn(f"Location estimate from place name aborted: {exc}")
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
    """Treat the common (0, 0) "no location set" sentinel, NaN/inf and anything off the
    globe as missing data."""
    coordinates = _valid_coordinates(lat, lon)
    if coordinates is None or coordinates == (0.0, 0.0):
        return None, None
    return coordinates


def _clean_callsign(value: Any) -> str:
    return plain_text(value).upper()


def _truthy(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("", "0", "no", "false", "n")


def _to_float(value: Any) -> float | None:
    """None for anything that is not a finite number ("nan", "inf", 1e999 from a source)."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


# Standard CTCSS range (EIA tone set, 67.0-254.1 Hz). A placeholder like "000.0" is no
# CTCSS tone; a 1750 Hz tone burst is returned as TONE_BURST_HZ so split_tone_burst() can
# move it to Repeater.tone_burst.
CTCSS_MIN_HZ = 67.0
CTCSS_MAX_HZ = 254.1
TONE_BURST_HZ = 1750.0
# The 50 standard CTCSS tones, as in OpenGD77's firmware (functions/trx.c, TRX_CTCSSTones).
CTCSS_TONES_HZ = (
    67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2, 110.9, 114.8,
    118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2, 165.5, 167.9, 171.3, 173.8,
    177.3, 179.9, 183.5, 186.2, 189.9, 192.8, 196.6, 199.5, 203.5, 206.5, 210.7, 218.1, 225.7, 229.1, 233.6, 241.8,
    250.3, 254.1,
)
# Whole number -> the one standard tone it is cut off or rounded from (no two tones share one).
_WHOLE_CTCSS = {
    whole: tone for tone in CTCSS_TONES_HZ for whole in (int(tone), int(tone + 0.5))
}
_CTCSS_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_DCS_CODE = re.compile(r"\s*D(?:CS)?\s*\d", re.IGNORECASE)


def complete_ctcss(tone: float | None) -> float | None:
    """The standard tone a whole number stands for (118 or 119 -> 118.8). Anything else is
    returned unchanged: a value with a decimal (103.8) or a whole number next to no tone
    (130) is a mistake whose intended tone cannot be known."""
    if tone is None or tone != int(tone):
        return tone
    return _WHOLE_CTCSS.get(int(tone), tone)


def parse_ctcss(value: Any) -> float | None:
    """A CTCSS tone from a number or free text ("88.5", "74,4Hz", "TX Tone 67Hz") - None for
    "keiner" or anything outside the CTCSS range; TONE_BURST_HZ for a 1750 Hz burst written
    into a tone field ("1750", "1750.0"), which _fetch_sources() then splits off. Shared by
    every source."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        tone = float(value)
    else:
        if _DCS_CODE.match(str(value)):
            return None  # "D114/141,3", "DCS023": a DCS code, never read its digits as a tone
        match = _CTCSS_NUMBER.search(str(value))
        if match is None:
            return None
        tone = float(match.group().replace(",", "."))
    if abs(tone - TONE_BURST_HZ) < 1.0:
        return TONE_BURST_HZ
    return round(tone, 1) if CTCSS_MIN_HZ <= tone <= CTCSS_MAX_HZ else None


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None
