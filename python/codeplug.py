"""Generic Codeplug: one operator's programmed radio, with the zone/channel generation
shared by every device-specific builder (e.g. anytone.Anytone, opengd77.OpenGD77).

Codeplug.generate_zones() turns a Repeater list into codeplug.channels/codeplug.zones:
one channel per (repeater, mode) pair, or one per (repeater, mode, network) if the
repeater belongs to one or more networks for that mode (see repeaters.NETWORK_MODES).
Each channel is named via the manufacturer module's own `channel_name()` function (see
anytone.py/opengd77.py) so names respect that device's character set and length limit.
Zones default to one group per country, split further
within a country into same/similar-callsign-prefix chunks sized to the device's
max_channels_per_zone; "split_zones_by" optionally splits each country further by mode or
network before that chunking. A device-specific builder then reads codeplug.channels/
codeplug.zones instead of the raw Repeater list to produce its own output files.

"geo_zones" additionally defines explicit, named zones by geography rather than by
country/prefix: each entry is a GeoZoneSpec (name, mode, radius_km, points). A repeater is
included if it falls within the convex hull of the radius_km circle(s) around the given
points - "area" mode takes one hull over all points' circles at once (one region covering
the whole point set); "waypoints" mode takes a separate hull per consecutive pair of
points (a "capsule" along each leg of a route) and includes a repeater matched by any leg.
These geo-zones are added alongside the country/prefix zones, not instead of them, so a
repeater's channel can end up listed in more than one zone - which is normal for a real
codeplug (the channel itself is still only generated once). A geo-zone entry whose matched
repeaters span more than one country is itself split into one zone per country instead of
a single mixed one (name suffixed with that country's amateur-radio prefix, e.g. "+ALPINE
DL"/"+ALPINE OE") - different countries permit different frequency ranges on the same band
(70cm notably differs between e.g. Sweden and Germany), so a single zone listing a repeater
from each could offer a channel that isn't actually licensed for use in every country it
covers - see _build_geo_zones(). A geo-zone can also become a device scan list (e.g.
AnyTone's ScanList.CSV - see anytone.build_scan_list_rows() - or, for Hytera, CPSProgrammer's
own ScanList.csv via cpsprogrammer.scan_zones()), for Hytera and AnyTone only (the two
manufacturers with a scan-list concept), individually opt-in per zone via "scan_zone_names"
(see Codeplug.generate_zones()' own docstring) - never automatic. A selection oversized past
the device's own max_scan_list_channels is cut to fit (analog/FM channels only, by the
same coverage-share-then-distance rule as a full zone - _cut_member_list()), never simply
skipped; country/prefix and hotspot zones can never become scan
lists at all. Scan lists can freely overlap (a channel can be a member of more than one) -
AnyTone's Channel.CSV still needs exactly one "Scan List" value per channel row though, so
Codeplug.duplicate_multi_scan_list_channels() gives an extra physical channel to every scan
list beyond a channel's first (CPSProgrammer's own ScanList.csv lists members by name per
row instead, so Hytera has no such per-channel constraint to begin with). A geo-zone entry's
optional "roaming_zone" flag (default false)
additionally adds a codeplug.roaming_zones entry referencing a codeplug.roaming_channels
entry for each distinct frequency/color-code combination among its BrandMeister repeaters
(regular or hotspot) - see _build_roaming(). Since the geo-zone itself is already split by
country by the time either of these runs, its derived scan list/roaming zone naturally
comes out single-country too; anytone._split_scan_list_zone_by_country()/_build_roaming()
split the lists themselves only where country_suffixes() finds an input that is not allowed
in every country. A geo-zone entry's
optional "read_static_talkgroups" flag (default false) additionally pins every one of its
BrandMeister repeaters' own statically-subscribed talkgroups (read live from BrandMeister)
into DMRTalkGroups.CSV - see cpgen.py's _collect_geo_zone_static_talkgroups(); opt-in
since it costs one live API call per BrandMeister repeater the zone matches.

"hotspot_zones" defines explicit zones by callsign rather than geography or country: each
entry is a HotspotZoneSpec (name, callsigns) matching Repeaters flagged is_hotspot=True -
personal BrandMeister hotspots (see repeaters.hotspot_repeaters()), never a shared
community repeater. Hotspot repeaters bypass the countries/bands/modes/networks filters
above entirely (they're selected purely by callsign) and are excluded from the automatic
country/prefix zones - a hotspot only ever appears in its own hotspot_zones entry.

"marine"/"pmr"/"freenet"/"lpd" each add one more zone, from a fixed, non-amateur channel
plan (Marine VHF/PMR446/Freenet/LPD433 - see license_free.py) rather than from `repeaters`
at all - see _build_license_free_zones(). Every channel in these zones is
transmit-prohibited in the generated CSV. Marine VHF is kept conceptually separate from the
other three in config/GUI terms (its own "Marine (VHF)" section) since it isn't actually
license-free in most jurisdictions (it needs a marine-radio operator's certificate), unlike
PMR446/Freenet/LPD433 - but all four still share this same zone-building code and
"listen-only" treatment. Each of the four has its own "<band>_scan_list" flag
(marine_scan_list/pmr_scan_list/freenet_scan_list/lpd_scan_list) additionally marking its
own zone for a device scan list - a manual option here, unlike a geo-zone's own scan-list
status (see above).
"license_free_scan_list" additionally combines the channels from the selected PMR446,
Freenet and LPD433 *individual scan lists* (deliberately excluding Marine, for the same
not-actually-license-free reason). Unlike every other scan list in this codebase, it has no
zone of its own in codeplug.zones/DMRZone.CSV, existing only as a self.extra_scan_lists entry
for anytone.build_scan_list_rows() to pick up - see _build_license_free_zones().

One more fixed zone (marker ".") always holds the 2m/70cm FM calling frequencies
(25kHz-wide) and the 2m/70cm APRS frequencies (12.5kHz) of the codeplug's band plan - the
operator's country/ITU region, see bandplan.py and _build_call_aprs_zone(); a frequency the
band plan doesn't know is left out with a warning. Unlike
marine/pmr/freenet/lpd, these are genuine amateur-radio frequencies (not
transmit-prohibited) and are subject to the normal model.bands filter. The two calling
channels (not the APRS ones) are also added to every geo_zones entry, regardless of
whether any repeater actually matched it geographically - see _build_geo_zones().

An opt-in zone (marker "!", off by default - see generate_zones()'s own
`manual_channels_zone` flag) holds every channel sourced from this codeplug's own
"manual_channels:" config entries (repeaters.py's own manual-repeater support, see
manual_channels.py) - see _build_manual_channels_zone(). Like the zones above, its own
channels are pulled out of whatever country/prefix zone they would otherwise have ended
up in.

codeplug.channels is sorted alphabetically by name, and so is each zone's own channels
list - except that within a geo-zone, any OV channel (see ov_channels below) and the two
calling-frequency channels are moved to the end of that zone's list instead of being
sorted in among the rest, so they consistently appear after a geo-zone's "real" repeater
channels (see generate_zones()'s own tail_channel_ids handling).
codeplug.zones lists every geo-zone (name prefixed "+"), then every hotspot zone (name
prefixed "*"), then every license-free listen zone (name prefixed "_"), then the
CALL/APRS zone (name prefixed "."), then the manual-channels zone (name prefixed "!", if
enabled), then every country/prefix zone (name prefixed "#") - each group alphabetical
among itself - see GEO_ZONE_NAME_MARKER/HOTSPOT_ZONE_NAME_MARKER/
LICENSE_FREE_ZONE_NAME_MARKER/CALL_APRS_ZONE_NAME_MARKER/MANUAL_CHANNELS_ZONE_NAME_MARKER/
COUNTRY_ZONE_NAME_MARKER.
"""

from __future__ import annotations

import functools
import io
import math
import re
import warnings
import zipfile
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import germany_border
import i18n
import license_free
from business_radio import max_tx_power_w
import manual_channels as manual_channels_module

# Imported for its own module-level side effect (installing the shared warnings.warn()
# formatting/level-filtering overrides - see its own docstring), not for any name used here -
# codeplug.py is always imported early, both by cpgen.py's CLI path and config_gui.py's own
# GUI workers, same reasoning this project already relied on before log_levels.py existed.
import log_levels
import cept_frequencies
import ov_frequenzen
from repeaters import (
    ALWAYS_SHORT_CHANNEL_LABELS,
    CHANNEL_LABEL_ABBREVIATIONS,
    FM_NETWORK_ABBREVIATIONS,
    NETWORK_MODES,
    Repeater,
    _fm_network_sort_key,
    channel_bandwidth_khz,
    country_prefix,
    normalize_country,
)
import bandplan as bandplan_module
from brandmeister import ascii_safe_name, is_service_contact



# A conservative default character set for channel/zone names on these 16-character-LCD
# DMR handhelds. Neither AnyTone's nor OpenGD77's docs specify their firmware's exact
# character set, so this sticks to what's safe to display and round-trip through a CSV
# import on either radio family, rather than claiming a verified vendor-specific set.
# "+" and "*" are confirmed exceptions - a real AnyTone DMRZone.CSV export used both as
# marker prefixes on special zone names (e.g. "+APRS", "*DL-Bad Bergzabe"); "#" has no
# such confirmation but is included on the same basis to mark auto-generated country
# zones (see _zone_name).
DEFAULT_NAME_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -/_.+#*$~!"

# Every modulation a device model can declare in its own `modes` set. Spelled exactly like
# repeaters.Repeater.modes ("D-Star", not "DSTAR") because _build_channels() intersects the
# two directly - a differently spelled name would silently never match any repeater.
DEVICE_MODULATIONS = frozenset({"FM", "DMR", "C4FM", "D-Star", "P25", "NXDN"})
# Every model shipped so far (AnyTone, OpenGD77, Hytera) is an analog-FM/DMR radio.
DEFAULT_DEVICE_MODES = frozenset({"FM", "DMR"})


def default_channel_name(repeater: Repeater, mode: str, network: str | None, model) -> str:
    """"<callsign>-<band digits><network-or-mode>", e.g. "DB0ABC-70DMR", sanitized to
    `model`'s naming limits. The one naming convention every manufacturer module's own
    channel_name() hook (see _channel_name_builder()) delegates to."""
    label = network or mode
    if label in ALWAYS_SHORT_CHANNEL_LABELS:
        label = CHANNEL_LABEL_ABBREVIATIONS[label]
    callsign = (repeater.callsign or "").replace(MANUAL_CHANNEL_NAME_MARKER, "") or "REPEATER"
    band = band_digits(repeater.band)
    short_label = CHANNEL_LABEL_ABBREVIATIONS.get(label, label)
    # Longest readable form that fits, before cutting: on a 10-character VR-N76 the full
    # "DB0BT-2ECHOLINK" was cut to "DB0BT-2EC" (owner); now "DB0BT-2EL", and a longer
    # callsign drops the hyphen ("DB0ABC70EL") before anything is cut off.
    candidates = (f"{callsign}-{band}{label}", f"{callsign}-{band}{short_label}", f"{callsign}{band}{short_label}")
    for name in candidates:
        cleaned = sanitize_channel_name(name, model.channel_name_allowed_chars, 10_000)
        if len(cleaned) <= model.channel_name_max_length:
            return cleaned
    # Still too long: cut the hyphen-less form, which keeps the label's first letters.
    return sanitize_channel_name(candidates[2], model.channel_name_allowed_chars, model.channel_name_max_length)


@dataclass(frozen=True)
class OptionalMode:
    """A mode a codeplug switches on or off, because the radio's firmware may be built without
    it: the config key, its default, and the mode it needs (listed before it)."""

    mode: str
    key: str
    default: bool
    needs: str = ""


def with_enabled_modes(model: Any, switches: Mapping[str, bool]) -> Any:
    """`model` without those of its `optional_modes` (OptionalMode) that `switches` (config key
    -> on, a missing one: the default) turns off or whose needed mode is off; unchanged for a
    model without optional modes."""
    off: set[str] = set()
    for optional in getattr(model, "optional_modes", ()):
        if not switches.get(optional.key, optional.default) or optional.needs in off:
            off.add(optional.mode)
    return replace(model, modes=frozenset(model.modes) - off) if off else model


def normalize_device_modes(model) -> None:
    """Validate a frozen device-model dataclass's `modes` and store it as a frozenset.

    Shared by every manufacturer's model __post_init__ so a typo ("DSTAR", "YSF") fails at
    import time instead of quietly dropping all channels of that mode during generation."""
    modes = frozenset(model.modes)
    unknown = modes - DEVICE_MODULATIONS
    if unknown or not modes:
        raise ValueError(
            f"{model.name}: invalid modes {sorted(unknown) or '(empty)'}; "
            f"allowed: {sorted(DEVICE_MODULATIONS)}"
        )
    object.__setattr__(model, "modes", modes)

# Owner: "Defaultwert: direkte Nachbarn Grad 1 einschließen" - a DOK zone takes in its
# neighbours unless the config says otherwise (0 = the DOK alone, saved explicitly).
DEFAULT_DOK_NEIGHBOR_DEGREE = 1


def dok_neighbor_degree(zone_filters) -> int:
    """The configured "dok_neighbor_degree", DEFAULT_DOK_NEIGHBOR_DEGREE when not set - an
    explicit 0 stays 0."""
    value = (zone_filters or {}).get("dok_neighbor_degree")
    return DEFAULT_DOK_NEIGHBOR_DEGREE if value is None else int(value)


GEO_ZONE_NAME_MARKER = "+"  # prefix marking a geo-zone (see _build_geo_zones)
HOTSPOT_ZONE_NAME_MARKER = "*"  # prefix marking a hotspot zone (see _build_hotspot_zones)
COUNTRY_ZONE_NAME_MARKER = "#"  # prefix marking an auto-generated country/prefix zone (see _zone_name)
# Prefix marking a license-free listen zone (see _build_license_free_zones) - "_" rather
# than a new character, since only "+"/"*" are confirmed from a real export and "#" is this
# project's own unverified-but-consistent addition; "_" is already in DEFAULT_NAME_CHARS.
LICENSE_FREE_ZONE_NAME_MARKER = "_"
# Prefix marking the fixed CALL/APRS zone (see _build_call_aprs_zone) - "." for the same
# reason "_" was chosen for LICENSE_FREE_ZONE_NAME_MARKER: unconfirmed against a real
# export, but already in DEFAULT_NAME_CHARS and not yet used as a marker.
CALL_APRS_ZONE_NAME_MARKER = "."

# Zone content (owner): what a geo/OV(DOK)/Distrikt zone holds - its repeaters and its
# calling/OV round-table channels together, in two separate zones, or only one of them. A
# property of each zone, set per zone (config "geo_zone_contents"/"dok_zone_contents"/
# "dok_distrikt_zone_contents", zone name/DOK/Distrikt -> value). The second zone of
# "separate" holds the calling/OV channels; its name gets CALL_APRS_ZONE_NAME_MARKER in
# front (e.g. ".+Bayreuth"), so it stays distinct after truncation to short device names.
ZONE_CONTENT_COMBINED = "combined"
ZONE_CONTENT_SEPARATE = "separate"
ZONE_CONTENT_REPEATERS = "repeaters"
ZONE_CONTENT_CALLS = "calls"
ZONE_CONTENTS = (ZONE_CONTENT_COMBINED, ZONE_CONTENT_SEPARATE, ZONE_CONTENT_REPEATERS, ZONE_CONTENT_CALLS)
# Owner: "combined" is the default for global zones and for devices with large zones; a
# model with small zones declares its own (VgcModel.zone_content_default = "separate").
DEFAULT_ZONE_CONTENT = ZONE_CONTENT_COMBINED
# Prepended (before GEO_ZONE_NAME_MARKER/OV_ZONE_NAME_MARKER - see below) to a zone's own
# name whenever it was individually selected via "scan_zone_names"/"scan_dok_zones"/
# "scan_distrikt_zones" (Hytera/AnyTone opt-in "Scanlist aktivieren" - see
# GeneratedZone.scan_list's own docstring). Not itself a full zone-type marker like the
# others above (it never appears without another marker right after it), just a visible
# "this one is a scan list" flag in the zone name itself.
SCAN_LIST_NAME_MARKER = "$"
# Used INSTEAD OF SCAN_LIST_NAME_MARKER (not alongside it - see GeneratedZone.roaming_list_name's
# own docstring) as a zone's own separate RoamList.csv/RoamingZone.CSV name whenever it's
# roaming_zone=True. Explicitly requested after a live run showed a zone flagged BOTH
# roaming_zone AND scan_list produced the IDENTICAL name in RoamList.csv and ScanList.csv (both
# fell back to the same zone.name, which only ever gained SCAN_LIST_NAME_MARKER) - "der Plan
# war dass die unterschiedliche Prefixe bekommen, damit man sie unterscheiden kann" - CPS's own
# combined Scan List/Roam List picker (see hytera_automation.py's own module docstring) needs
# the two to read as visibly different entries even for the same underlying zone. "~" for the
# same unconfirmed-but-consistent, already-in-DEFAULT_NAME_CHARS reasoning as
# LICENSE_FREE_ZONE_NAME_MARKER/CALL_APRS_ZONE_NAME_MARKER.
ROAMING_LIST_NAME_MARKER = "~"
# Prefix marking a per-Ortsverband or per-Distrikt Voronoi zone (see
# _build_dok_voronoi_zones()/_build_dok_distrikt_zones()) - "-" for the same
# unconfirmed-but-consistent reason as LICENSE_FREE_ZONE_NAME_MARKER/
# CALL_APRS_ZONE_NAME_MARKER. Distinct from LICENSE_FREE_ZONE_NAME_MARKER on purpose: an OV
# channel is a genuine amateur-radio frequency (like CALL/APRS), not a transmit-prohibited
# non-amateur one, so it doesn't belong under the same marker as marine/pmr/freenet/lpd.
OV_ZONE_NAME_MARKER = ov_frequenzen.OV_NAME_MARKER
# Prefix marking a BrandMeister-cluster-sourced roaming zone (see
# Codeplug.add_cluster_roaming_zones()) - "~", same unconfirmed-but-consistent reasoning as
# every marker below GEO_ZONE_NAME_MARKER/HOTSPOT_ZONE_NAME_MARKER; added to
# DEFAULT_NAME_CHARS above since it wasn't already there.
ROAMING_CLUSTER_ZONE_NAME_MARKER = "~"
# Prefix marking the opt-in "all manual channels" zone (see _build_manual_channels_zone) -
# "!", same unconfirmed-but-consistent reasoning as every marker below GEO_ZONE_NAME_MARKER/
# HOTSPOT_ZONE_NAME_MARKER; added to DEFAULT_NAME_CHARS above since it wasn't already there.
MANUAL_CHANNELS_ZONE_NAME_MARKER = "!"
# Owner: a manual channel named like a channel from the sources is renamed with a prefix no
# source channel ever has - default_channel_name() drops this character from every callsign,
# so only _rename_manual_name_conflicts() puts it into a channel name (DECISIONS #644).
MANUAL_CHANNEL_NAME_MARKER = MANUAL_CHANNELS_ZONE_NAME_MARKER

# Prefix marking the business radio zone (owner decision 2026-12-25: "/" - the one
# DEFAULT_NAME_CHARS character still unused). Its channels never go into any scan list
# (DECISIONS #617) - see _build_business_radio_zone().
BUSINESS_RADIO_ZONE_NAME_MARKER = "/"
BUSINESS_RADIO_ZONE_LABEL = "BETRIEBSFUNK"

# The one hardcoded fallback contact/talkgroup every digital channel builder uses through
# default_contact() (AnyTone, OpenGD77, CPSProgrammer for
# Hytera) when Codeplug.resolved_default_talkgroup is None (no "default_talkgroup:"
# configured, globally or for this codeplug - see that field's own docstring) - BrandMeister's
# own talkgroup 8 ("Regional"), explicitly requested. Previously each manufacturer's own
# config class (AnytoneConfig/HyteraConfig/OpenGD77Config) declared its own independent
# default_contact_id/-name/-call_type fields for this (AnyTone's own GUI-editable "Default-
# DMR-Kontakt-ID" in Geräte-Standardwerte duplicated "default_talkgroup" itself, explicitly
# reported) - removed in favor of this single shared constant, so every builder agrees on
# exactly one fallback instead of three independently configurable (and driftable) ones.
DEFAULT_CONTACT_TALKGROUP_ID = 8
DEFAULT_CONTACT_TALKGROUP_NAME = "Regional"
DEFAULT_CONTACT_CALL_TYPE = "Group Call"

_CALLSIGN_PREFIX_RE = re.compile(r"^[A-Z]+[0-9]+[A-Z]?")
_BAND_UNIT_RE = re.compile(r"(cm|m)$")


class CodeplugError(RuntimeError):
    """Raised for invalid zone-generation input, such as an unsupported manufacturer."""


ELIDED_NAME_MARKER = "~"


def sanitize_channel_name(name: str, allowed_chars: str, max_length: int, keep_ends: bool = False) -> str:
    """Uppercase `name`, drop any character not in `allowed_chars`, and shorten to
    `max_length`. Accented letters are first reduced to plain ASCII (brandmeister.
    ascii_safe_name, as for OV labels) - dropping them outright made "+NÜRNBERG" "+NRNBERG".

    `keep_ends` (zone names, owner): cut the middle, not the end, and mark the gap with
    ELIDED_NAME_MARKER - on a VR-N76 (10 characters) "+BAYREUTH-200" and its calling/OV
    zone ".+BAYREUTH-200" both came out as "+BAYREUTH-"/".+BAYREUTH", the distinguishing
    end lost; now "+BAYR~-200"/".+BAY~-200"."""
    cleaned = "".join(char for char in ascii_safe_name(name, "").upper() if char in allowed_chars)
    if len(cleaned) <= max_length:
        return cleaned
    if not keep_ends:
        return cleaned[:max_length]
    marker = ELIDED_NAME_MARKER if ELIDED_NAME_MARKER in allowed_chars and max_length >= 3 else ""
    keep = max_length - len(marker)
    head_length = (keep + 1) // 2
    tail_length = keep - head_length
    # Strip at the gap: a re-shortened name (a marker prepended to an already shortened
    # one) must not get a second marker next to its first.
    head = cleaned[:head_length].rstrip(" " + marker)
    tail = cleaned[len(cleaned) - tail_length:].lstrip(" " + marker) if tail_length else ""
    return head + marker + tail


# Every leading type marker of a zone or channel name (see the *_NAME_MARKER constants).
_TYPE_MARKER_CHARS = "".join(sorted({
    GEO_ZONE_NAME_MARKER, HOTSPOT_ZONE_NAME_MARKER, COUNTRY_ZONE_NAME_MARKER, LICENSE_FREE_ZONE_NAME_MARKER,
    CALL_APRS_ZONE_NAME_MARKER, SCAN_LIST_NAME_MARKER, ROAMING_LIST_NAME_MARKER, OV_ZONE_NAME_MARKER,
    ROAMING_CLUSTER_ZONE_NAME_MARKER, MANUAL_CHANNELS_ZONE_NAME_MARKER,
}))
# Owner, VR-N76: the halves of a "separate" zone end in R (repeaters) / S (simplex: calling
# and OV channels) instead of the "." marker in front.
SPLIT_REPEATERS_ZONE_SUFFIX = "R"
SPLIT_SIMPLEX_ZONE_SUFFIX = "S"


def compact_zones(zones: "list[GeneratedZone]", model) -> "list[GeneratedZone]":
    """Copies of `zones` with compact names for a model with `compact_names` (owner,
    VR-N76): no type marker in front, R/S at the end of a split zone's halves, shortened in
    the middle from the full name (GeneratedZone.full_name), duplicates numbered. For the
    device output only - the generated zones keep their markers, which statistics, map and
    limit messages read."""
    result = []
    for zone in zones:
        source = (zone.full_name or zone.name).lstrip(_TYPE_MARKER_CHARS).strip()
        suffix = (
            SPLIT_SIMPLEX_ZONE_SUFFIX if zone.calls_part
            else SPLIT_REPEATERS_ZONE_SUFFIX if zone.repeaters_part else ""
        )
        name = sanitize_channel_name(
            source, model.channel_name_allowed_chars, model.channel_name_max_length - len(suffix), keep_ends=True,
        ).rstrip() + suffix
        result.append(replace(zone, name=name))
    _dedupe_zone_names(result, model)
    return result


def _simplex_channel_name(label: str, band: str, frequency: float, model, frequency_suffix: bool = True) -> str:
    """An OV/calling channel's name. With `compact_names` (owner, VR-N76): no type marker in
    front, and on 2m the last characters replaced by the last three digits of the
    frequency (145.500 -> "...500") - several of them share the 10 characters otherwise."""
    allowed, max_length = model.channel_name_allowed_chars, model.channel_name_max_length
    if not getattr(model, "compact_names", False):
        return sanitize_channel_name(label, allowed, max_length)
    label = label.lstrip(_TYPE_MARKER_CHARS).strip()
    if not frequency_suffix or band != "2m":
        return sanitize_channel_name(label, allowed, max_length)
    digits = f"{frequency:.3f}"[-3:]
    return sanitize_channel_name(label, allowed, max_length - len(digits)).rstrip() + digits


_OUTPUT_FOLDER_UNSAFE = re.compile(r"[^\w .+\-]+")


def output_folder_name(name: str) -> str:
    """A codeplug name ("<callsign>-<device_id>") as its folder, zip and PDF name under
    output_dir. Owner: a slash in the device name is allowed ("GD77/RT3S"); it and every other
    character a folder name may not hold become "-" (DB9CR-GD77-RT3S) - before, such a
    codeplug was skipped and its old files stayed on screen as if generated. cpgen's
    is_safe_output_name() still guards the result (no "..", DECISIONS #518)."""
    return _OUTPUT_FOLDER_UNSAFE.sub("-", name).strip(" .")


def same_codeplug_name(a: str, b: str) -> bool:
    """`a` and `b` name the same codeplug - one may be a folder name (output_folder_name()),
    as the codeplug viewer and recommendations pass it."""
    return a == b or output_folder_name(a) == output_folder_name(b)


def sanitize_zone_name(name: str, model) -> str:
    """A zone/zone-list name for `model`: zone names share the channel-name character and
    length limits (the device docs give no separate figure), but keep both ends."""
    return sanitize_channel_name(name, model.channel_name_allowed_chars, model.channel_name_max_length, keep_ends=True)


def band_digits(band: str) -> str:
    """Strip the trailing unit from a repeaters.BANDS label, e.g. "70cm" -> "70", "2m" -> "2"."""
    return _BAND_UNIT_RE.sub("", band)


# APRS "send via" (owner, 2026-12-25), the same three choices on every radio that has it:
# "rf" every channel beacons analog APRS (AFSK on the APRS frequency) - the default; "dmr"
# every channel beacons to the DMR APRS gateway; "both" FM channels analog, DMR channels DMR.
APRS_VIAS = ("rf", "dmr", "both")


def resolve_aprs_via(value: Any) -> str:
    """`value` (a config's aprs_via) checked against APRS_VIAS; unset means "rf"."""
    via = str(value or "rf").lower()
    if via not in APRS_VIAS:
        raise ValueError(f"aprs_via {value!r} is none of {', '.join(APRS_VIAS)}")
    return via


def is_swl_callsign(callsign: str) -> bool:
    """True for a blank/whitespace-only callsign or the literal "SWL" (case-insensitive) -
    a Short Wave Listener profile, not a real licensed callsign radioid.net could ever have
    an entry for. Used by cpgen.py (skip the radioid.net lookup entirely, force dmr_id to
    "0", mark every channel listen-only, clear roaming_channels/roaming_zones, and skip
    AnyTone's own APRS channels - an SWL operator has no transmitter at all) and anytone.py
    (same APRS-channel skip)."""
    return (callsign or "").strip().upper() in ("", "SWL")


APRS_PATH_MAX_HOPS = 8  # AX.25 carries at most 8 digipeater addresses


def aprs_path_hops(text: str, *, strict: bool = True) -> list[str]:
    """The hops of a digipeater path, upper case: separated by commas or spaces
    ("WIDE1-1,WIDE2-1"), or written together as AnyTone's "Digipeater Path" takes it
    ("WIDE1-1WIDE2-1", the config's form). Every hop must be an AX.25 address (1-6
    letters/digits, SSID 0-15), at most APRS_PATH_MAX_HOPS of them - the VR-N76 stores any
    text it is sent, so this is the only check. strict=False warns and returns [] instead of
    raising ValueError (CSV backends, where a bad path must not stop a generation)."""
    compact = text.strip().upper()
    if not compact:
        return []
    if re.search(r"[,\s]", compact):
        parts = [part for part in re.split(r"[,\s]+", compact) if part]
    else:
        parts = re.findall(r"[A-Z0-9]{1,6}(?:-\d{1,2})?", compact)
    try:
        if "".join(parts) != re.sub(r"[,\s]+", "", compact):
            raise ValueError(f"not a digipeater path: {text!r}")
        for hop in parts:
            match = re.fullmatch(r"([A-Z0-9]{1,6})(?:-(\d{1,2}))?", hop)
            if match is None or (match.group(2) is not None and int(match.group(2)) > 15):
                raise ValueError(f"not a digipeater hop: {hop!r} in {text!r}")
        if len(parts) > APRS_PATH_MAX_HOPS:
            raise ValueError(f"{len(parts)} hops in {text!r}, at most {APRS_PATH_MAX_HOPS}")
    except ValueError as exc:
        if strict:
            raise
        warnings.warn(f"APRS digipeater path ignored: {exc}", stacklevel=2)
        return []
    return parts


@dataclass
class GeneratedChannel:
    """One generated channel: a repeater/mode pair (and, if the repeater belongs to a
    network for that mode, the specific network) with its manufacturer-specific name."""

    name: str
    repeater: Repeater
    mode: str
    network: str | None = None
    # True for a static license-free listen channel (see _build_license_free_zones()) -
    # transmit-prohibited in the generated CSV (AnyTone's "PTT Prohibit"/OpenGD77's
    # "Rx Only"), since these aren't amateur-radio allocations.
    listen_only: bool = False
    # True for a channel outside the amateur service (license-free PMR446/Freenet/LPD433,
    # Marine). Every backend then sends no APRS from it, keeps it out of roaming and, where
    # the user allowed transmitting (`<band>_tx`, owner: "Senden erlauben (in DL verboten)"),
    # uses the level low_power_step() picks: by max_power_w, else the radio's lowest.
    non_amateur: bool = False
    # The power (W) allowed at the radio's antenna socket on this channel, for
    # low_power_step(); None: no limit known, the radio's lowest level.
    max_power_w: float | None = None
    # True for a business radio channel (_build_business_radio_zone()): never in a scan list
    # (DECISIONS #617); a zone-scan radio skips it where its format can (OpenGD77 "Zone
    # Skip"/"All Skip").
    business_radio: bool = False
    # A DMR channel's own contact and timeslot instead of the codeplug's default talkgroup
    # (business radio rows, owner). `contact` is (id, "<id>/<name>") once
    # attach_channel_contacts() resolved it against the contact list; `timeslot` 1 or 2.
    contact: tuple[int, str] | None = None
    timeslot: int | None = None
    # True for a 25kHz-wide analog channel (see _build_ov_channels() - German OV round-table
    # frequencies are conventionally run wide, unlike the 12.5kHz default used everywhere
    # else); the manufacturer module turns that into AnyTone's "Band Width"/OpenGD77's
    # "Bandwidth (kHz)" being set to 25 instead of the narrow default. Ignored for digital
    # channels, which don't have a Band Width column to begin with.
    wide_band: bool = False


ROAMING_NETWORK = "BrandMeister"


def is_roaming_channel(channel: GeneratedChannel) -> bool:
    """The device-independent eligibility rule for DMR frequency roaming.

    Roaming is deliberately limited to the concrete BrandMeister DMR channel, not merely
    to a repeater whose merged metadata mentions BrandMeister somewhere. A physical relay
    may expose both BrandMeister and DMR+ channels; only its BrandMeister representation
    authorizes that relay for roaming. Every manufacturer renderer must use this predicate.
    Owner, unchangeable like the scan-list rule (#617): a business radio channel never goes
    into a roaming list, whatever its network says (DECISIONS #641).
    """
    return channel.mode == "DMR" and channel.network == ROAMING_NETWORK and not channel.business_radio


def _channel_supports_frequency_roaming(channel: GeneratedChannel, model) -> bool:
    """is_roaming_channel() plus one additional, Hytera-only hardware/CPS constraint,
    confirmed live by the project owner: a simplex repeater (rx_frequency == tx_frequency -
    a real, if unusual, BrandMeister configuration) can never actually take part in Hytera's
    own DMR roaming, because Hytera CPS's "IP Multi-site Connect" checkbox - the mechanism
    its roaming depends on entirely, see hytera.py's own module docstring - cannot be enabled
    at all on such a channel. Left in RoamList.csv anyway, it doesn't merely sit unused: CPS's
    own live Roam List editor refuses to even show it in its own "Available" pool, which
    breaks hytera_automation.py's membership sync outright ("Kanal ... ist weder in CPS
    Available noch bereits in Members vorhanden"). Explicitly requested: "Bei simplex-Kanälen
    (TX=RX) kann die Funktion IP Multisite connect nicht aktiviert werden. Solche Kanäle
    bekommen dann Scan-list/Roam-List none... Stattdessen könenn ggf weiter entfernte Relais
    in die Roaminglist aufgenommen werden" - excluding such a channel from roaming eligibility
    here (before any distance-based top-N truncation runs - see _build_geo_zones()) lets a
    farther-but-usable repeater take the roaming slot it would otherwise occupy uselessly; the
    excluded channel itself stays a completely normal, non-roaming zone member, same as any
    other channel a roaming-capacity truncation excludes (see GeneratedZone.roaming_channels'
    own docstring).

    Gated on `max_channels_per_roaming_zone` - the attribute name unique to HyteraModel
    (AnyTone's own equivalent cap is named `max_roaming_channels_per_zone` instead, and has no
    such simplex restriction reported) - via getattr, the same manufacturer-branching-without-
    importing-hytera.py pattern this module already uses throughout (e.g. _build_geo_zones()'s
    own `max_roaming_per_zone` lookup) - so AnyTone's own roaming stays entirely unaffected."""
    if not is_roaming_channel(channel):
        return False
    if getattr(model, "max_channels_per_roaming_zone", None) is None:
        return True
    return channel.repeater.rx_frequency != channel.repeater.tx_frequency


@dataclass
class GeneratedZone:
    """A named group of channels, sized to fit within one device zone."""

    name: str
    channels: list[GeneratedChannel]
    # True if this zone should also become a device scan list (e.g. AnyTone's ScanList.CSV -
    # see anytone.build_scan_list_rows() - or Hytera's own CPSProgrammer-format ScanList.csv -
    # see cpsprogrammer.scan_zones()) alongside its normal zone entry. Opt-in only, for Hytera
    # and AnyTone (the only two manufacturers with a scan-list concept - OpenGD77 has none):
    # a geo-zone via "scan_zone_names", an OV/Distrikt zone via "scan_dok_zones"/
    # "scan_distrikt_zones" (see Codeplug.generate_zones()'s own docstring on all three) - no
    # automatic, fit-based determination exists any more (both manufacturers used to have
    # their own version of that; removed once this opt-in mechanism replaced both). Scan
    # lists are allowed to overlap - see anytone._resolve_channel_scan_lists()/
    # Codeplug.duplicate_multi_scan_list_channels() for how AnyTone's own single-valued
    # Channel.CSV "Scan List" field handles a channel that ended up in several (Hytera's own
    # ScanList.csv lists members by name per scan-list row instead, so has no equivalent
    # per-channel constraint to resolve). Also set for the license-free bands' own manual
    # scan-list toggles (marine_scan_list/pmr_scan_list/freenet_scan_list/lpd_scan_list - see
    # Codeplug.generate_zones()); never for a country/prefix or hotspot zone.
    scan_list: bool = False
    # License-free zones retain their concise DMRZone.CSV name while ScanList.CSV appends
    # the fixed channel count. None means both outputs use `name`.
    scan_list_name: str | None = None
    # True if this zone should also become a DMR (frequency-)roaming zone (e.g. AnyTone's
    # RoamingZone.CSV - see _build_roaming()) alongside its normal zone entry - a group of
    # DMR repeaters the device auto-switches between purely by signal strength, no GPS
    # involved at all. Set for a geo-zone individually selected via "roaming_zone_names"
    # (GeoZoneSpec.roaming_zone below) and for an OV/Distrikt zone individually selected via
    # "roaming_dok_zones"/"roaming_distrikt_zones" (see _build_dok_voronoi_zones()/
    # _build_dok_distrikt_zones()'s own "roaming_keys") - country/prefix and hotspot zones
    # never are. Deliberately a DIFFERENT, independent flag from gps_roaming_zone below -
    # explicitly corrected after an earlier version conflated the two into one shared flag:
    # "dagehts um DMR roamingzonen, nicht um GPS-Roaming."
    roaming_zone: bool = False
    # The name a roaming-zone rendering (AnyTone's RoamingZone.CSV via _build_roaming(), or
    # Hytera's own RoamList.csv via cpsprogrammer.build_roam_rows_from_zones()) uses INSTEAD OF
    # `name` when set - same "override, falls back to `name` when None" shape as
    # scan_list_name above, and set the same way: whenever `roaming_zone` above is True (see
    # _build_geo_zones()/_zones_from_groups()), prefixed with ROAMING_LIST_NAME_MARKER ("~")
    # instead of SCAN_LIST_NAME_MARKER ("$"). Explicitly requested after a live run showed a
    # zone flagged BOTH roaming_zone AND scan_list rendering the IDENTICAL name in both
    # RoamList.csv and ScanList.csv (both fell back to the same `name`, which only ever gained
    # the scan marker) - see ROAMING_LIST_NAME_MARKER's own docstring. Unlike scan_list_name,
    # this is set unconditionally whenever roaming_zone is True (not just for one zone
    # category) - `name` itself keeps whatever SCAN_LIST_NAME_MARKER it already has, this is a
    # genuinely separate rendering, never mixed with it.
    roaming_list_name: str | None = None
    # True if this zone should also become an entry in AnyTone's separate "GPS Ranging" /
    # GPS Roaming table (see _build_gps_roaming_zones()) - the device watches its own GPS
    # position and auto-ACTIVATES this zone once it enters `gps_roaming_circle`'s own geo-
    # fence, unrelated to which repeater within the zone it then talks to (that part is
    # `roaming_zone` above, if also set - the two are independent and either, both, or
    # neither can apply to the same zone). Set for a geo-zone individually selected via
    # "gps_roaming_zone_names" and for an OV/Distrikt zone individually selected via
    # "gps_roaming_dok_zones"/"gps_roaming_distrikt_zones" - same selection mechanism as
    # `roaming_zone`, just a separate, independent config list. Explicitly requested,
    # replacing an earlier design that built one GPS Roaming entry per DMR-roaming-flagged
    # OV/Distrikt zone instead of its own independent selection.
    gps_roaming_zone: bool = False
    # (center_lat, center_lon, radius_km) of the real geo-fence circle _build_gps_roaming_zones()
    # turns into a GPSRoamingZone whenever `gps_roaming_zone` above is set - None if this
    # zone's own kind has no such circle at all (country/prefix, hotspot, license-free,
    # CALL-APRS, manual-channels zones: gps_roaming_zone is always False for these, so this
    # is always None for them too) or (an OV/Distrikt zone only) if a real Voronoi cell
    # genuinely couldn't be computed for it. For a geo-zone, this is the exact circle used to
    # MATCH repeaters into it in the first place (a single point + its own radius_km for
    # "area"/single-point "waypoints" mode; the minimal circle enclosing every "waypoints"
    # route point, expanded by radius_km, for a real >= 2-point route) - see _build_geo_zones().
    # For an OV/Distrikt zone, this is the minimal circle enclosing that key's own real
    # Voronoi cell polygon(s) - see _zones_from_groups(). Deliberately the SAME object
    # (shared by reference, not merely equal by value) across every GeneratedZone chunk one
    # oversized key/spec was split into for device capacity or by-country reasons -
    # _build_gps_roaming_zones() relies on that shared identity to detect such a split and
    # emit only ONE GPS Roaming entry for it (or, for an OV split by channel-capacity into
    # several alphabetical zones sharing one physical area, explicitly NONE at all - "keine
    # gps roaming zones anlegen" - rather than one duplicate per chunk).
    gps_roaming_circle: tuple[float, float, float] | None = None
    # True if cpgen.py should read this zone's own BrandMeister repeaters' statically-
    # subscribed talkgroups live (Brandmeister.get_static_talkgroups()) and pin them in
    # DMRTalkGroups.CSV - see cpgen.py's _collect_geo_zone_static_talkgroups(). Set for
    # geo-zones (GeoZoneSpec.read_static_talkgroups below) and DOK/Distrikt zones
    # (generate_zones(dok_read_static_talkgroups=...)); costs one live API call per
    # BrandMeister repeater in the zone.
    read_static_talkgroups: bool = False
    collect_heard_contacts: bool = False
    # The originating geo-zone's own "waypoints" route points (GeoZoneSpec.points), ONLY
    # set when that spec was mode="waypoints" with >= 2 points - None for every other zone
    # kind (country/prefix, hotspot, OV/Distrikt DOK Voronoi zone, "area"/single-point
    # geo-zone). Lets _build_roaming() further split an oversized roaming zone along the
    # same route it was matched against, without needing to look the originating GeoZoneSpec
    # back up by name. A zone with no route of its own still gets split if oversized -
    # _build_roaming() falls back to a synthetic geographic axis instead
    # (_project_distance_along_spread_axis()) - this field only decides WHICH ordering that
    # split uses, not whether one happens at all.
    route_points: list[tuple[float, float]] | None = None
    # Explicit override for which of this zone's own `channels` actually count as DMR-roaming
    # members - None (the default, every non-geo-zone kind, and every geo-zone that never hit
    # this) means "derive it the old way instead": filter `channels` by is_roaming_channel()
    # at roaming-build time (anytone._build_roaming()/cpsprogrammer.build_roam_rows_from_zones()).
    # Set (never None, though it CAN be an empty list) only for a single-point ("area", or a
    # 1-point "waypoints") roaming_zone=True geo-zone whose own roaming-eligible repeater count
    # exceeded the device's max_roaming_channels_per_zone/max_channels_per_roaming_zone AND
    # GeoZoneSpec.sort_by_distance was on - see _build_geo_zones()' own roaming-truncation
    # comment. The channels this excludes stay completely normal members of `channels` above
    # (still transmittable, still zone-scannable) - only their ROAMING eligibility is revoked,
    # never their zone membership; that's the whole point of this being a separate field
    # instead of just removing them from `channels` outright the way a zone-capacity overflow
    # does. A real >=2-point "waypoints" roaming route never sets this - _build_roaming()'s own
    # existing chunk-splitting already handles that oversized case differently (splitting the
    # WHOLE zone into several, not just narrowing which channels within one zone roam).
    roaming_channels: list[GeneratedChannel] | None = None
    # Explicit override for this zone's own Hytera scan-list membership - None (the default,
    # every non-Hytera-selected zone) means "derive it the old way instead":
    # cpsprogrammer.scan_zones()'s own fallback filters `channels` to FM/analog, non-
    # listen-only members at scan-list-build time, same as it always has. Set (never None,
    # though it CAN be an empty list) only for a zone individually selected via
    # "scan_zone_names"/"scan_dok_zones"/"scan_distrikt_zones" (config_gui.py's own
    # RoamingZonesEditor "... Scanlist aktivieren" checklists, Hytera-only) whose own FM
    # member count exceeded model.max_scan_list_channels - truncated the same "wie bei
    # DMR-Roamingzonen" way roaming_channels above is, explicitly requested: "Im Hytera-CPS
    # die Scanlisten behandeln wir wie Roam-Lists". Already FM-filtered/truncated when set;
    # the excluded channels stay completely normal members of `channels` above, same
    # "revoke only this one eligibility, never zone membership" principle as
    # roaming_channels. Unrelated to `scan_list` above, which only says WHETHER this zone
    # becomes a scan list at all - this says WHICH of its channels populate it once it does.
    scan_channels: list[GeneratedChannel] | None = None
    # Zone content (see ZONE_CONTENTS): the configured zone (geo name / DOK / Distrikt) this
    # zone was built from, and whether it is the calling/OV half of a "separate" one - so
    # _place_calls_zones() can put that half right after its repeater zone(s).
    content_key: str | None = None
    calls_part: bool = False
    # The repeater half of a "separate" zone (the other half has calls_part).
    repeaters_part: bool = False
    # The name before shortening to the device length, markers included ("" = `name`) -
    # compact_zones() shortens a compact name from it rather than from the already
    # shortened `name`, which would waste characters.
    full_name: str = ""
    # True for a single-point geo zone with sort_by_distance: its channels are already in
    # distance order (_zone_channel_sort_key()), which generate_zones()' final per-zone
    # name sort must keep - it overrode it before.
    keep_channel_order: bool = False
    # Channel names a cut to the device limit took out of this zone / out of its scan or
    # roaming list (they stay in the zone) - shown on mouse-over (owner: "Transparent machen, welche
    # Kanäle weggefallen sind, z.B. bei Mouse-Over").
    dropped_channels: list[str] = field(default_factory=list)
    scan_dropped_channels: list[str] = field(default_factory=list)
    roaming_dropped_channels: list[str] = field(default_factory=list)

    def scan_members(self) -> list[GeneratedChannel]:
        """The channels this zone's scan list holds: `scan_channels` once set, else its FM
        channels a radio can transmit on - the one rule every scan-list writer and the live
        status bar count by (the status bar counted all zone channels and showed a 136-member
        scan list against a 31 limit). A business radio channel is never a member, whatever
        selected it (DECISIONS #617: owner, unchangeable)."""
        if self.scan_channels is not None:
            return [c for c in self.scan_channels if not c.business_radio]
        return [c for c in self.channels if c.mode == "FM" and not c.listen_only and not c.business_radio]


@dataclass
class GeoZoneSpec:
    """One explicitly-named geographic zone definition - see the module docstring."""

    name: str
    mode: str  # "waypoints" or "area"
    radius_km: float
    points: list[tuple[float, float]]  # (latitude, longitude), WGS84 degrees
    roaming_zone: bool = False  # also generate DMR roaming channels for this zone's BrandMeister repeaters
    # Opt-in scan-list selection, for Hytera and AnyTone (the only two manufacturers with a
    # scan-list concept) - "scan_zone_names" in config_gui.py's own RoamingZonesEditor
    # ("Scanlist aktivieren"), same per-zone-kind selection mechanism as roaming_zone above.
    # Set (via _parse_geo_zone()) whenever this zone's own name appears in generate_zones()'s
    # "scan_zone_names" parameter - the only way a geo-zone ever becomes a scan list; there is
    # no automatic, fit-based fallback. See GeneratedZone.scan_channels' own docstring for how
    # an oversized selection gets truncated instead of dropped.
    scan_zone: bool = False
    # Also become an AnyTone GPS Roaming entry - independent of roaming_zone above, see
    # GeneratedZone.gps_roaming_zone's own docstring on the DMR-roaming/GPS-roaming
    # distinction.
    gps_roaming_zone: bool = False
    # Also read this zone's own BrandMeister repeaters' statically-subscribed talkgroups
    # live via the BrandMeister API and pin them in DMRTalkGroups.CSV - see cpgen.py's
    # _collect_geo_zone_static_talkgroups(). Opt-in (default false): costs one live API
    # call per BrandMeister repeater the zone actually matches.
    read_static_talkgroups: bool = False
    collect_heard_contacts: bool = False
    # Order this zone's own channels by distance to its own single point (nearest first)
    # instead of the usual callsign/mode/network sort - see _build_geo_zones(). Only
    # meaningful (and only ever offered in config_gui.py's GeoZoneDialog) for a zone with
    # exactly one point; ignored for "waypoints"/multi-point zones, where "distance to
    # which point" wouldn't have one obvious answer.
    sort_by_distance: bool = False
    # The zone of a radio that stays at its single point (wizard: "Feststation"): the nearest
    # repeaters until the device's zone is full, radius_km only the outer limit. Implies
    # sort_by_distance, always cuts by distance, has no Radio Horizon additions
    # (config.zone_coverage_quality()) and is checked against the rules of the country the
    # point lies in only, not of all its area - see _fixed_station_countries().
    fixed_station: bool = False
    # That country, if known: cpgen._locate_fixed_stations(), never in the config file.
    station_country: str | None = None
    # Split by country FIRST, before any size-based splitting - see
    # _resolve_geo_zone_by_country(). Only meaningful for mode="waypoints" (ignored for
    # "area": a blob region has no route to split a country's own repeaters along, unlike a
    # multi-point route), and ignored for a zone with just one point. Default false: the normal
    # size-before-country order (_resolve_oversized_geo_zone()) is unaffected.
    split_by_country: bool = False
    # Whether a piece covering more than one country (by its matched repeaters' own
    # Repeater.country - see _build_geo_zones()'s Phase 2) gets split into one GeneratedZone
    # per country at all - unlike split_by_country above (which only reorders WHEN a
    # waypoints route's country split happens relative to its size split), this controls
    # whether the split happens in the first place, for every mode (area/single-point/
    # waypoints alike). Default False: a multi-country piece's legality-filtered channels
    # (see cept_frequencies.frequency_allowed()'s use just above this split in
    # _build_geo_zones(), which already drops anything actually illegal somewhere the piece
    # covers) stay in one combined zone with no country-prefix name suffix - that CEPT
    # legality filter, not physical country separation, is what keeps the merged zone's own
    # relay selection usable everywhere it's offered. True restores the historical, always-on
    # per-country split (e.g. "+ALPINE DL"/"+ALPINE OE") for a user who wants that shape
    # explicitly; each country's zone is then checked against that country's rules only
    # (DECISIONS #474). Never affects _build_roaming()'s or
    # anytone._split_scan_list_zone_by_country()'s own, separate country_suffixes()
    # split of a zone's derived RoamingZone.CSV/ScanList.CSV entries (DECISIONS #713).
    final_country_split: bool = False
    # This zone's own band/mode/network filter, applied on top of (never instead of) the
    # codeplug-wide zones:bands/modes/networks filter (see generate_zones()) - a repeater
    # already dropped by the global filter can never reappear in one geo-zone just because
    # this list doesn't happen to exclude it too. Empty (default): no extra restriction,
    # this zone gets everything the global filter already let through. Applied in
    # _repeaters_in_geo_zone() via the same _filter_repeaters() the global filter uses, so
    # every consumer that matches repeaters against a GeoZoneSpec (capacity checks, size
    # splits, country splits) automatically respects it without its own separate check.
    bands: list[str] = field(default_factory=list)
    modes: list[str] = field(default_factory=list)
    networks: list[str] = field(default_factory=list)
    # When false, this zone is skipped entirely by _build_geo_zones() - lets a zone be
    # temporarily excluded from generation without deleting its (possibly hand-tuned) config.
    enabled: bool = True


@dataclass
class GeoZoneAdjustment:
    """One geo_zones entry _build_geo_zones() had to automatically shrink to fit the target
    device's own max_channels_per_zone - see _resolve_oversized_geo_zone(). cpgen.py's own
    main() prints `message` and, for a codeplug-local zones override, writes `new_radius_km`
    back into the saved config (see cpgen._write_back_geo_zone_radius()) so the next run
    starts from a value already known to fit instead of re-discovering (and re-printing) it
    every single time. `new_radius_km` is None when the fix was a "waypoints" split instead
    (nothing scalar to write back for that) or when nothing actually helped.

    `sub_zones` is whatever _resolve_oversized_geo_zone() actually decided to build this
    entry as - one GeoZoneSpec (unchanged, or shrunk) or several (a waypoints split) - set by
    _build_geo_zones() itself right after that call, since it's the one already holding the
    result. Consumers that don't care what actually got built (cpgen.py's own message
    printing/write-back) can ignore it; config_gui.py's CodeplugChannelsWorker uses it to
    draw the real, adjusted shape(s) on the map instead of the original, now-inaccurate
    entry - see its own docstring."""

    name: str
    new_radius_km: float | None
    # One i18n.message() or a list of them: the map's hover note shows it in the GUI
    # language (also from a saved snapshot), the generation log in English (`text`).
    message: Any
    sub_zones: list[GeoZoneSpec] = field(default_factory=list)

    @property
    def text(self) -> str:
        return i18n.render(self.message, i18n.english, separator=" ")


# generate_zones()' cut_full_zones_by: which repeaters a full zone loses (DECISIONS #596).
CUT_BY_COVERAGE = "coverage"
CUT_BY_DISTANCE = "distance"
CUT_FULL_ZONES_BY_OPTIONS = (CUT_BY_COVERAGE, CUT_BY_DISTANCE)


@dataclass(frozen=True)
class ZoneCutRequest:
    """A full zone a ZoneRanking ranks: its area as polygon lists (`parts`, a DOK/Distrikt
    zone's cells) or its geo-zone `spec`, and the repeaters to rank."""

    kind: str  # "geo", "dok" or "distrikt"
    name: str
    repeaters: tuple[Repeater, ...]
    parts: tuple = ()
    spec: GeoZoneSpec | None = None


# Ranks a full zone's repeaters: {id(repeater): (coverage share 0-1, mean quality %)}, None
# when nothing can be computed (the cut falls back to distance). cpgen passes one built on
# radiohorizon_zones.coverage_shares(); generate_zones() calls it only for a zone that is full.
ZoneRanking = Callable[[ZoneCutRequest], "dict[int, tuple[float, float]] | None"]


def _cut_to_fit(
    channels: list[GeneratedChannel], room: int, protected_ids: Collection[int],
    request: Callable[[tuple[Repeater, ...]], ZoneCutRequest], cut_by: str, ranking: ZoneRanking | None,
    anchors: Sequence[tuple[float, float]],
) -> tuple[list[GeneratedChannel], set[int], str]:
    """Keeps the best repeaters' channels within `room` channels; `protected_ids` (calling and
    OV round-table channels) and channels without a position always stay and count. Returns
    (kept channels in their order, dropped repeater ids, the method used). Best: the highest
    coverage share, then mean quality, then nearest an anchor (an unranked repeater comes
    after every ranked one) - or, by distance or without a ranking, simply the nearest. A
    repeater's channels (FM and DMR of one site) stay or go together; a repeater that does
    not fit any more is skipped and a smaller one after it may still fit."""
    cuttable = [
        channel for channel in channels
        if id(channel) not in protected_ids and channel.repeater.latitude is not None
        and channel.repeater.longitude is not None
    ]
    cuttable_ids = {id(channel) for channel in cuttable}
    room -= len(channels) - len(cuttable)
    by_repeater: dict[int, list[GeneratedChannel]] = {}
    repeaters: dict[int, Repeater] = {}
    for channel in cuttable:
        by_repeater.setdefault(id(channel.repeater), []).append(channel)
        repeaters[id(channel.repeater)] = channel.repeater

    def distance(repeater_id: int) -> float:
        repeater = repeaters[repeater_id]
        assert repeater.latitude is not None and repeater.longitude is not None
        return min(
            (math.hypot(*_local_xy(repeater.latitude, repeater.longitude, lat, lon)) for lat, lon in anchors),
            default=0.0,
        )

    scores = (ranking(request(tuple(repeaters.values())))
              if cut_by == CUT_BY_COVERAGE and ranking is not None else None)
    method = CUT_BY_COVERAGE if scores is not None else CUT_BY_DISTANCE

    def rank(repeater_id: int) -> tuple[float, ...]:
        if scores is None:
            return (distance(repeater_id),)
        share, mean = scores.get(repeater_id, (-1.0, 0.0))
        return (-share, -mean, distance(repeater_id))

    kept_repeaters: set[int] = set()
    used = 0
    for repeater_id in sorted(by_repeater, key=rank):
        count = len(by_repeater[repeater_id])
        if used + count <= room:
            kept_repeaters.add(repeater_id)
            used += count
    kept = [c for c in channels if id(c) not in cuttable_ids or id(c.repeater) in kept_repeaters]
    return kept, set(by_repeater) - kept_repeaters, method


def _cut_message(name: str, total: int, limit: int, dropped: int, now: int, method: str) -> Any:
    if method == CUT_BY_COVERAGE:
        return i18n.message(
            "Zone '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - {count} Relais mit dem "
            "geringsten Flächenanteil gestrichen (jetzt {now} Kanäle).",
            name=name, total=total, limit=limit, count=dropped, now=now,
        )
    return i18n.message(
        "Zone '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - {count} am weitesten "
        "entfernte Relais gestrichen (jetzt {now} Kanäle).",
        name=name, total=total, limit=limit, count=dropped, now=now,
    )


def _dropped_names(before: Sequence[GeneratedChannel], after: Sequence[GeneratedChannel]) -> list[str]:
    kept = {id(channel) for channel in after}
    return [channel.name for channel in before if id(channel) not in kept]


# (by coverage share, by distance) of _cut_member_list().
_SCAN_CUT_TEXTS = (
    "Scanliste '{name}' hatte {total} Kanäle (Limit {limit}) - {count} Kanäle mit dem "
    "geringsten Flächenanteil herausgenommen; sie bleiben in der Zone.",
    "Scanliste '{name}' hatte {total} Kanäle (Limit {limit}) - {count} am weitesten "
    "entfernte Kanäle herausgenommen; sie bleiben in der Zone.",
)
_ROAMING_CUT_TEXTS = (
    "Roamingliste '{name}' hatte {total} Kanäle (Limit {limit}) - {count} Kanäle mit dem "
    "geringsten Flächenanteil herausgenommen; sie bleiben in der Zone.",
    "Roamingliste '{name}' hatte {total} Kanäle (Limit {limit}) - {count} am weitesten "
    "entfernte Kanäle herausgenommen; sie bleiben in der Zone.",
)


def _cut_member_list(
    name: str, members: list[GeneratedChannel], limit: int | None,
    request: Callable[[tuple[Repeater, ...]], ZoneCutRequest], cut_by: str, ranking: ZoneRanking | None,
    anchors: Sequence[tuple[float, float]], texts: tuple[str, str],
) -> tuple[list[GeneratedChannel], GeoZoneAdjustment | None]:
    """Cuts a scan or roaming list over the device's member limit by the same rule as a full
    zone (owner: "Scanlisten, wenn zu gross, nach gleichen kriterien wie Kanäle in einer Zone
    kürzen", then "Roaming auf dieselbe Regel umstellen"): coverage share, then distance. The
    channels stay in the zone itself."""
    if not limit or len(members) <= limit:
        return members, None
    kept, dropped, method = _cut_to_fit(members, limit, (), request, cut_by, ranking, anchors)
    if len(kept) > limit:
        kept = kept[:limit]  # position-less members alone exceed it
    return kept, GeoZoneAdjustment(
        name=name, new_radius_km=None,
        message=i18n.message(texts[0] if method == CUT_BY_COVERAGE else texts[1], name=name,
                             total=len(members), limit=limit, count=len(members) - len(kept)),
    )


def _roaming_candidates(channels: Sequence[GeneratedChannel], model) -> list[GeneratedChannel]:
    return [c for c in channels if _channel_supports_frequency_roaming(c, model)]


def _roaming_list_limit(model) -> int | None:
    """Members per roaming list: AnyTone's attribute name first, else Hytera's."""
    return (getattr(model, "max_roaming_channels_per_zone", None)
            or getattr(model, "max_channels_per_roaming_zone", None))


def _cut_full_area_zones(
    zones: list[GeneratedZone], cells_by_id: dict[int, Any], anchors_by_id: dict[int, tuple[float, float]],
    kind: str, model, protected_ids: Collection[int], cut_by: str, ranking: ZoneRanking | None,
    dropped_repeater_ids: set[int],
) -> list[GeoZoneAdjustment]:
    """Cuts every full DOK/Distrikt zone to the device's per-zone limit (owner: "OV-/
    Distrikt-Zonen kürzen statt abbrechen"), by coverage share over the zone's cells or by
    distance from its Ortsverband site; adds the dropped repeaters to `dropped_repeater_ids`
    (they lose their channel only if no other zone keeps it). The scan subset
    keeps only what stayed; the roaming members are chosen from what stayed (before, the zone
    cut left gaps in them, DECISIONS #689). A scan or roaming list over the device's member
    limit is then cut by the same rule (_cut_member_list()) - always, unlike a geo zone's
    (GeoZoneCapacityError): selecting the OV/Distrikt for roaming is the opt-in."""
    adjustments: list[GeoZoneAdjustment] = []
    for zone in zones:
        cells = cells_by_id.get(id(zone)) or []
        anchor = anchors_by_id.get(id(zone))

        def request(repeaters, zone=zone, cells=cells):
            return ZoneCutRequest(kind, zone.name, repeaters, parts=(cells,))

        adjustments.extend(_cut_full_area_zone(
            zone, model.max_channels_per_zone, protected_ids, request, cut_by, ranking,
            [anchor] if anchor else [], dropped_repeater_ids,
        ))
        if zone.roaming_zone:
            members = _roaming_candidates(zone.channels, model)
            kept, roaming_adjustment = _cut_member_list(
                zone.name, members, _roaming_list_limit(model), request, cut_by, ranking,
                [anchor] if anchor else [], _ROAMING_CUT_TEXTS,
            )
            if roaming_adjustment is not None:  # else membership follows from zone.channels
                zone.roaming_channels = kept
                zone.roaming_dropped_channels = _dropped_names(members, kept)
                adjustments.append(roaming_adjustment)
        if zone.scan_list:
            members = zone.scan_members()
            zone.scan_channels, scan_adjustment = _cut_member_list(
                zone.name, members, getattr(model, "max_scan_list_channels", None),
                request, cut_by, ranking, [anchor] if anchor else [], _SCAN_CUT_TEXTS,
            )
            zone.scan_dropped_channels = _dropped_names(members, zone.scan_channels)
            if scan_adjustment is not None:
                adjustments.append(scan_adjustment)
    return adjustments


def _cut_full_area_zone(
    zone: GeneratedZone, limit: int | None, protected_ids: Collection[int],
    request: Callable[[tuple[Repeater, ...]], ZoneCutRequest], cut_by: str, ranking: ZoneRanking | None,
    anchors: Sequence[tuple[float, float]], dropped_repeater_ids: set[int],
) -> list[GeoZoneAdjustment]:
    total = len(zone.channels)
    if not limit or total <= limit:
        return []
    kept, dropped, method = _cut_to_fit(zone.channels, limit, protected_ids, request, cut_by, ranking, anchors)
    if not dropped:
        return []
    kept_ids = {id(channel) for channel in kept}
    zone.dropped_channels = [channel.name for channel in zone.channels if id(channel) not in kept_ids]
    zone.channels = kept
    if zone.scan_channels is not None:
        zone.scan_channels = [c for c in zone.scan_channels if id(c) in kept_ids]
    dropped_repeater_ids.update(dropped)
    return [GeoZoneAdjustment(
        name=zone.name, new_radius_km=None,
        message=_cut_message(zone.name, total, limit, len(dropped), len(kept), method),
    )]


class GeoZoneCapacityError(RuntimeError):
    """Raised by _build_geo_zones() when a single-point ("area", or a 1-point "waypoints")
    geo-zone - or its own roaming-eligible subset, if roaming_zone=True - has more channels
    than the target device allows per zone/per roaming zone, and GeoZoneSpec.sort_by_distance
    is OFF. Explicitly requested: replaces the earlier "shrink the radius automatically until
    it fits" behavior a single-point zone/roaming-subset used to get (still used, unchanged,
    for a real >=2-point "waypoints" route via _resolve_oversized_geo_zone()/_build_roaming()'s
    own chunk-splitting - this exception is never raised for a route) -
    a center-point zone is meant to cover a specific real place; silently shrinking it to fit
    can quietly drop the exact repeater the zone was built around in the first place, which a
    route split (spreading itself along already-configured waypoints, never removing one) does
    not risk the same way. Turning sort_by_distance on for that zone changes the outcome from
    this hard error to an automatic distance-based truncation instead (see
    _build_geo_zones()' own comment) - this exception's own message says so directly, so the
    fix is always one config change away, not a dead end. Caught by cpgen.py's own
    build_codeplug_channels()/_try_generate() right alongside CodeplugError (this is
    deliberately NOT a CodeplugError subclass itself - that base class' own docstring is
    "invalid zone-generation input", which this isn't; a valid config can still legitimately
    hit this at generation time depending on the live repeater data actually matched) -
    prints the message, then main() sees build_codeplug_channels() return None and skips this
    model with exit code 1, the exact same outward behavior as CodeplugLimitError's own
    handling, just via a different, more specific catch site (this fires DURING
    generate_zones() itself, long before a codeplug exists for CodeplugLimitError's own later,
    whole-codeplug capacity sweep to even run against)."""


@dataclass
class RoamingChannel:
    """One DMR roaming channel (e.g. AnyTone's RoamingChannel.CSV): the frequency/color-code
    combination shared by one or more BrandMeister repeaters in a roaming_zone - see
    _build_roaming()."""

    rx_frequency: float
    tx_frequency: float
    color_code: int


@dataclass
class GeneratedRoamingZone:
    """One roaming zone (e.g. AnyTone's RoamingZone.CSV): the same name as its originating
    GeneratedZone (see GeneratedZone.roaming_zone), and the Codeplug.roaming_channels indexes
    its member repeaters map to, in that zone's own repeater order - see _build_roaming()."""

    name: str
    channel_indexes: list[int]


@dataclass
class GPSRoamingZone:
    """One AnyTone "GPS Roaming" entry - a GPS-position-triggered zone, unrelated to
    RoamingChannel.CSV/RoamingZone.CSV (DMR frequency roaming - see RoamingChannel/
    GeneratedRoamingZone above) - see _build_gps_roaming_zones()."""

    name: str
    center_lat: float
    center_lon: float
    radius_km: float


@dataclass
class HotspotZoneSpec:
    """One explicitly-named hotspot zone definition - see the module docstring."""

    name: str
    callsigns: list[str]


@dataclass
class Codeplug:
    """Named output files for one callsign/device combination, ready to zip and hand to the radio's CPS."""

    callsign: str  # the operator using this radio - not necessarily cpgen's own API-auth callsign
    device_id: str  # distinguishes this codeplug from others the same callsign owns, e.g. "HT1", "Mobile"
    manufacturer: str = "Anytone"  # selects which builder class (e.g. anytone.Anytone) generates this codeplug
    device_type: str = ""  # concrete model, e.g. "AT-D890UV"; filled in once the device-specific builder runs
    aprs_ssid: str = "0"
    aprs_symbol_table: str = "/"
    aprs_symbol_code: str = "["
    # network name -> DMR APRS/GPS talkgroup id, resolved from the global "aprs_talkgroups:
    # networks:" block deep-merged with this codeplug's own override (see
    # config.CpgenConfig.codeplugs()) - the default every repeater on that network uses for
    # its network-wide synthetic APRS-via-DMR channel (see anytone._aprs_channels()).
    aprs_network_talkgroups: dict[str, int] = field(default_factory=dict)
    # repeater callsign -> DMR APRS/GPS talkgroup id, same merge lifecycle as
    # aprs_network_talkgroups (from "aprs_talkgroups: repeaters:"). Overrides the network
    # default for specifically that repeater, if it's the one anytone.py picks to host a
    # given network's APRS channel - an explicit None means "no digital APRS for this
    # repeater", distinct from the callsign simply not being a key here at all (which
    # means "no override, inherit the network's own setting").
    aprs_repeater_talkgroups: dict[str, int | None] = field(default_factory=dict)
    # Preferred DMR ID (as a string) for the device's own DMR-ID/Radio-ID list (e.g.
    # AnyTone's RadioIDList.CSV); empty = use the smallest of available_dmr_ids. Must be one of
    # available_dmr_ids or a manually-registered one not in radioid.net's ham database.
    dmr_id: str = ""
    # Every DMR ID radioid.net's user database has for `callsign` - populated by cpgen.py
    # via radioid.Radioid.get_dmr_ids(), same lifecycle as channels/zones below.
    available_dmr_ids: list[int] = field(default_factory=list)
    # The operator's NXDN ID: the configured "nxdn_id" (chosen in the GUI like the DMR ID,
    # owner: several NXDN IDs are handled like DMR), else the smallest of available_nxdn_ids;
    # None if neither - resolved by cpgen.py only for a radio with NXDN.
    nxdn_id: int | None = None
    # Every NXDN ID radioid.net's NXDN database has for `callsign` (cpgen.py).
    available_nxdn_ids: list[int] = field(default_factory=list)
    # Raw "contacts:" config entries to add as Private Call contacts (e.g. AnyTone's
    # DMRTalkGroups.CSV): each is either a plain callsign string (resolved against
    # radioid.net) or a {"dmr_id": ..., "name": ...} / {"callsign": ..., "name": ...} dict
    # for an explicit ID or a custom display name. Resolved from the global "contacts:"
    # config list, or this codeplug's own "contacts:" override if it has one.
    contacts: list[Any] = field(default_factory=list)
    # (name, dmr_id) pairs resolved from `contacts` - populated by cpgen.py, same lifecycle
    # as available_dmr_ids above.
    resolved_contacts: list[tuple[str, int]] = field(default_factory=list)
    # Raw "talkgroups:" config entries (e.g. AnyTone's DMRTalkGroups.CSV) to pin at the very
    # start of the talkgroup list, ahead of the rest of the catalog: each is either a plain
    # talkgroup ID (resolved against BrandMeister's live registry) or a {"id": ..., "name":
    # ...} dict for an explicit name. Resolved from the global "talkgroups:" config list,
    # or this codeplug's own "talkgroups:" override if it has one - same replace-not-merge
    # lifecycle as `contacts`.
    talkgroups: list[Any] = field(default_factory=list)
    # (talkgroup_id, "<id>/<name>") pairs for every known talkgroup (BrandMeister's live
    # global registry, plus any explicitly-named `talkgroups` entries it doesn't have),
    # `talkgroups` first (ascending), then the remaining catalog (ascending) - populated by
    # cpgen.py, same lifecycle as resolved_contacts above.
    resolved_talkgroups: list[tuple[int, str]] = field(default_factory=list)
    # The talkgroup IDs actually pinned for this codeplug - `talkgroups` (resolved) + the
    # always-pinned 8/Regional and 9/Local + every geo-zone's own live static-talkgroup reads
    # (cpgen.py's _collect_geo_zone_static_talkgroups()) - i.e. exactly the IDs that make up
    # resolved_talkgroups' own pinned-first prefix, without the BrandMeister-catalog auto-fill
    # tail mixed in. Populated by cpgen.py, same lifecycle as resolved_talkgroups above. Used
    # by build_receive_group_lists() below for the "BM Pinned"/"BM Pinned TS2" receive-group
    # lists.
    pinned_talkgroup_ids: set[int] = field(default_factory=set)
    # The subset of pinned_talkgroup_ids that came from this codeplug's own "talkgroups:"
    # config entries specifically - excludes the always-pinned 8/9 and any geo-zone static
    # read. Populated by cpgen.py, same lifecycle as pinned_talkgroup_ids above. Used by
    # build_receive_group_lists() below for the "BM manual" receive-group list.
    manual_talkgroup_ids: set[int] = field(default_factory=set)
    # Raw "default_talkgroup" config value - the talkgroup (by ID or by name) every digital
    # channel's Channel.CSV "Contact/Talk Group" ends up set to, in place of the shared
    # hardcoded fallback (DEFAULT_CONTACT_TALKGROUP_ID/_NAME above) every builder otherwise
    # uses. None (the default) leaves that fallback in place. Resolved from the global
    # "default_talkgroup" config value, or this codeplug's own "default_talkgroup" override
    # if it has one - same replace-not-merge lifecycle as `contacts`/`talkgroups`.
    default_talkgroup: Any = None
    # (talkgroup_id, "<id>/<name>") pair resolved from `default_talkgroup`, matching
    # DMRTalkGroups.CSV's own Name column format - populated by cpgen.py, same lifecycle as
    # resolved_contacts above. None if `default_talkgroup` was unset or couldn't be resolved.
    resolved_default_talkgroup: tuple[int, str] | None = None
    # Whether every digital channel's own "Receive Group List" (anytone.py)/"TG List"
    # (opengd77.py)/"rxgroup2" (cpsprogrammer.py, Hytera's only output format) gets set to
    # the "Brandmeister Pinned" receive-group list build_receive_group_lists() below builds
    # (RX_GROUP_PINNED, if it has any members - explicitly requested over the narrower,
    # TS2-only RX_GROUP_PINNED_TS2 this used to default to) - True (default, today's own
    # previously-unconditional behavior, kept as the default on request) - or left empty/
    # "None" so the radio only ever receives that channel's own configured contact, the more
    # common shape of a hand-built codeplug. Resolved from the global
    # "receive_group_list_enabled" config value, or this codeplug's own
    # "receive_group_list_enabled" override if it has one - see config.py's
    # CpgenConfig.codeplugs() docstring.
    receive_group_list_enabled: bool = True
    # The transmit power level of every channel, a key of the model's `power_levels`; empty or
    # unknown to the model: its highest (owner). Read it through channel_power_level() only:
    # non_amateur channels keep their legal limit.
    tx_power: str = ""
    # Raw "manual_channels:" config entries (manual_channels.ManualChannelSpec.from_dict()) -
    # repeaters/simplex frequencies with no entry in any live source, added to this
    # codeplug's own country repeater pool (see manual_channels.py's own module docstring).
    # Resolved from the global "manual_channels:" list, or this codeplug's own
    # "manual_channels:" override if it has one - same replace-not-merge lifecycle as
    # `contacts`/`talkgroups`. Turned into a manual_channels.ManualChannelsConfig by
    # cpgen.build_codeplug_channels(), not here - this dataclass only ever holds the raw
    # config shape, same as `contacts`/`talkgroups` above.
    manual_channels: list[Any] = field(default_factory=list)
    # Zone-generation filter/grouping options (countries/bands/modes/networks/split_zones_by -
    # see generate_zones()), resolved from the global "zones:" config block merged with this
    # codeplug's own "zones:" override.
    zone_filters: dict[str, Any] = field(default_factory=dict)
    channels: list[GeneratedChannel] = field(default_factory=list)  # populated by generate_zones()
    zones: list[GeneratedZone] = field(default_factory=list)  # populated by generate_zones()
    # {OV/Distrikt zone key (GeneratedZone.content_key) -> i18n.message()}: where that zone's
    # coverage came from when the shipped DOK list decided part of it (cpgen, DECISIONS #561).
    # Owner: shown only in the log and the zone's tooltip.
    coverage_notes: dict[str, Any] = field(default_factory=dict)
    # Scan-list-only entries with no zone of their own in `zones`/DMRZone.CSV - currently
    # just a summary of the selected PMR446/Freenet/LPD433 individual scan lists, if enabled
    # (see _build_license_free_zones()). anytone.build_scan_list_rows() reads channels +
    # zones + extra_scan_lists together; nothing else does.
    extra_scan_lists: list[GeneratedZone] = field(default_factory=list)  # populated by generate_zones()
    # The real, final AnyTone ScanList.CSV shape (post country-split, one GeneratedZone per
    # row) - only ever set by anytone.build_scan_list_rows(), right before it turns this
    # same list into CSV rows; empty for OpenGD77 (no scan-list concept at all) and empty
    # here too until that builder has actually run. cpgen.py's own _check_device_limits()
    # reads it to check each one's member count against AnytoneModel.max_scan_list_channels
    # as a hard error - see that builder's own docstring for why there's no silent trim.
    built_scan_lists: list[GeneratedZone] = field(default_factory=list)
    # Deduplicated (rx_frequency, tx_frequency, color_code) roaming channels from every
    # geo_zones entry flagged roaming_zone=True, and one GeneratedRoamingZone per such zone
    # referencing them by index - see _build_roaming(). Populated by generate_zones(), same
    # lifecycle as channels/zones above.
    roaming_channels: list[RoamingChannel] = field(default_factory=list)
    roaming_zones: list[GeneratedRoamingZone] = field(default_factory=list)
    # Final GeneratedRoamingZone.name -> its own member repeaters' (latitude, longitude) -
    # a roaming zone has no configured shape of its own (unlike a geo-zone's points/radius)
    # to draw on the map, so config_gui.py's own roaming-zone map preview
    # (_roaming_zones_to_map_payload()) builds a hull directly around these instead.
    # Populated by _build_roaming(), same lifecycle as roaming_channels/roaming_zones above.
    roaming_zone_points: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    # Final OV-Voronoi GeneratedZone.name -> its own member repeaters' (latitude,
    # longitude) - same role roaming_zone_points plays above, used by config_gui.py's own
    # _ov_voronoi_zone_coords() to match a channel against a selected OV Voronoi zone by
    # coordinate for the map's "DOK" channel-filter tier. NOT used for that zone's own
    # visual shape any more - see dok_voronoi_zone_cells below for that.
    dok_voronoi_zone_points: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    # Final OV-Voronoi GeneratedZone.name -> [that Ortsverband's own REAL Voronoi cell
    # polygon] (a single-entry list - see dok_distrikt_zone_cells below for why this is
    # always a list of polygons, not a bare polygon; _bounded_voronoi_cells(), computed by
    # _dok_group_data() over every known Ortsverband, not just this one's own member
    # repeaters) - genuine tessellation geometry, not a hull around wherever a zone's own
    # members happen to sit; config_gui.py's own _dok_voronoi_zones_to_map_payload() draws it
    # directly, no hull computation of its own. A DOK whose own cell couldn't be computed
    # (scipy/numpy not installed, or too few geocoded Ortsverbände overall) is simply absent
    # here. Populated by generate_zones(), same lifecycle as channels/zones above.
    dok_voronoi_zone_cells: dict[str, list[list[tuple[float, float]]]] = field(default_factory=dict)
    # Final Distrikt-zone GeneratedZone.name -> its own member repeaters' (latitude,
    # longitude) - same role dok_voronoi_zone_points plays for per-OV zones, one level up.
    # Populated by generate_zones(), same lifecycle as channels/zones above.
    dok_distrikt_zone_points: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    # Final Distrikt-zone GeneratedZone.name -> a single, real, unified outline merging
    # every one of that Distrikt's own contributing Ortsverbände's own Voronoi cells
    # (_build_dok_distrikt_zones()/_merge_distrikt_cells(), via shapely's own unary_union() -
    # a Distrikt zone is the UNION of its member OVs' own per-OV cells, not a separate,
    # coarser Distrikt-level tessellation of its own, explicitly requested) - a list of
    # polygons for shape reasons (a genuinely disconnected Distrikt could merge into more
    # than one piece), same shape dok_voronoi_zone_cells' own single-entry list follows, but
    # normally just one real, merged outline rather than many small unmerged facets.
    # Populated by generate_zones(), same lifecycle as channels/zones above.
    dok_distrikt_zone_cells: dict[str, list[list[tuple[float, float]]]] = field(default_factory=dict)
    # Final OV-Voronoi/Distrikt-zone GeneratedZone.name -> a fixed, always-within-Germany
    # (latitude, longitude) - that Ortsverband's own geocoded site for a per-OV zone, or the
    # mean of a Distrikt's own member Ortsverbände's sites for a Distrikt zone - see
    # _zones_from_groups()'s own "label_anchors" docstring for why config_gui.py's map
    # preview must use THIS for a zone's own label position, never an average of its real
    # member repeaters: a repeater is assigned to its nearest Ortsverband/Distrikt with no
    # distance cutoff at all, so one from a wholly different, far-away country configured
    # alongside Germany can genuinely end up a "member" here if nothing closer exists to
    # claim it - averaging real member points for the label could then put it anywhere on
    # the continent that repeater happens to be, not just somewhere unhelpful but genuinely
    # wrong. Populated by generate_zones(), same lifecycle as channels/zones above.
    dok_voronoi_zone_label_points: dict[str, tuple[float, float]] = field(default_factory=dict)
    dok_distrikt_zone_label_points: dict[str, tuple[float, float]] = field(default_factory=dict)
    # A geo_zones entry generate_zones() had to automatically shrink (split into waypoints
    # pieces, or shrink radius_km) to fit model.max_channels_per_zone - see
    # GeoZoneAdjustment/_resolve_oversized_geo_zone(). Populated by generate_zones(), same
    # lifecycle as channels/zones above; empty whenever every geo-zone already fit as
    # configured.
    geo_zone_adjustments: list[GeoZoneAdjustment] = field(default_factory=list)
    # Countries cpgen.build_codeplug_channels() cut for the device's channel memory: reduced
    # to their geo/DOK/Distrikt zone repeaters, or dropped. Owner: the "Länderzonen auf
    # Kanäle beschränken" box then shows greyed, with the reason (the stats carry it).
    capacity_reduced_countries: list[str] = field(default_factory=list)
    capacity_dropped_countries: list[str] = field(default_factory=list)
    # {country -> (channels only its country zones hold, number of its country zones)}: what
    # cutting that country frees. All other zones keep their members when it is cut, so
    # cpgen picks the countries that fit from this instead of building once per country
    # (DECISIONS #686). Populated by generate_zones().
    country_zone_usage: dict[str, tuple[int, int]] = field(default_factory=dict)
    # {(kind "geo"/"dok"/"distrikt", configured zone name) -> its channels before any split,
    # radius shrink, cut to the zone size or legality filter}: the "before" of
    # codeplug_analysis.zone_repeater_counts(). Populated by generate_zones().
    zone_candidates: dict[tuple[str, str], list[GeneratedChannel]] = field(default_factory=dict)
    # {geo-zone piece name -> whether its own "scan_zone" selection made it a scan list} -
    # keyed by each piece's own pre-sanitization name (a plain geo_zones
    # entry's own "name", or, for a split piece, its own "<name> <N>" - see
    # _build_geo_zones()'s own docstring), not the final GeneratedZone.name (already
    # sanitized/marker-prefixed/country-suffixed by the time it's built) - lets a consumer
    # that only knows a piece by its original name (config_gui.py's own map preview) look
    # this up directly instead of reverse-parsing the final zone name string. Populated by
    # generate_zones(), same lifecycle as channels/zones above.
    geo_zone_scan_lists: dict[str, bool] = field(default_factory=dict)
    # {geo-zone piece name -> its own channel names, including the two always-added calling
    # channels} - same keying as geo_zone_scan_lists above, and populated alongside it.
    # config_gui.py's own map preview uses this to know exactly which channels belong to
    # which selectable zone (its own per-zone multi-select), without reverse-parsing the
    # final GeneratedZone.name/.channels (which can be split across several zones, one per
    # country, unlike this - always one entry per original piece).
    geo_zone_channels: dict[str, list[str]] = field(default_factory=dict)
    # One GPSRoamingZone per generated OV-Voronoi/Distrikt zone ALSO flagged
    # roaming_zone=True (i.e. also selected in "roaming_dok_zones"/"roaming_distrikt_zones",
    # same selection DMR roaming already uses - not every generated OV/Distrikt zone
    # unconditionally, which real hardware's own 32-zone GPS Roaming cap can't survive for
    # anything but a small selection - see _build_gps_roaming_zones()'s own docstring for
    # why this changed) - AnyTone-only ("GPS Roaming" - unrelated to roaming_channels/
    # roaming_zones above, which are DMR frequency-roaming; GPS Roaming is a separate,
    # GPS-position-triggered feature - see _build_gps_roaming_zones()/anytone.
    # build_gps_roaming_rows()), the smallest circle enclosing that zone's own real Voronoi
    # cell (not just its member repeaters - see _build_gps_roaming_zones()'s own
    # docstring). Computed generically here (every
    # manufacturer builds the same OV/Distrikt cells already) even though only AnyTone
    # currently reads it, same "compute once, manufacturer decides whether to use it"
    # pattern as roaming_channels/roaming_zones. Already sorted ascending by radius_km -
    # explicitly requested ("sortiere die GPS-Roamingzonen... nach radius aufsteigend").
    # Populated by generate_zones(), same lifecycle as channels/zones above.
    gps_roaming_zones: list["GPSRoamingZone"] = field(default_factory=list)
    files: dict[str, bytes] = field(default_factory=dict)
    # Band plan from `callsign` (bandplan.py: country -> ITU region, config overrides
    # included), set by config.CpgenConfig.codeplugs(). None (a Codeplug built directly, e.g.
    # in a test) means bandplan.default(), ITU Region 1.
    bandplan: "bandplan_module.Bandplan | None" = None

    @property
    def name(self) -> str:
        return f"{self.callsign}-{self.device_id}"

    @property
    def folder_name(self) -> str:
        return output_folder_name(self.name)

    @property
    def resolved_bandplan(self) -> "bandplan_module.Bandplan":
        return self.bandplan or bandplan_module.default()

    def generate_zones(
        self,
        model,
        repeaters: list[Repeater],
        countries: list[str] | None = None,
        bands: list[str] | None = None,
        modes: list[str] | None = None,
        networks: list[str] | None = None,
        split_zones_by: str | None = None,  # None, "mode" or "network"
        geo_zones: list[dict[str, Any]] | None = None,
        max_channels_per_zone: int | None = None,
        min_channels_to_split: int | None = None,
        hotspot_zones: list[dict[str, Any]] | None = None,
        marine: bool = False,
        pmr: bool = False,
        freenet: bool = False,
        lpd: bool = False,
        marine_scan_list: bool = False,
        pmr_scan_list: bool = False,
        freenet_scan_list: bool = False,
        lpd_scan_list: bool = False,
        license_free_scan_list: bool = False,
        pmr_tx: bool = False,
        freenet_tx: bool = False,
        lpd_tx: bool = False,
        business_radio: list[dict[str, Any]] | None = None,
        business_radio_antenna_gain_dbi: float = 0.0,
        business_radio_cable_loss_db: float = 0.0,
        ov_channels: list[ov_frequenzen.OvChannelSpec] | None = None,
        ov_sites: list[ov_frequenzen.OvSite] | None = None,
        cept_frequencies_data: cept_frequencies.CeptFrequencyData | None = None,
        dok_zones: list[str] | None = None,
        dok_distrikt_zones: list[str] | None = None,
        dok_neighbor_degree: int = DEFAULT_DOK_NEIGHBOR_DEGREE,
        # The geo-zones' read_static_talkgroups/collect_heard_contacts for every DOK and
        # Distrikt zone of the codeplug.
        dok_read_static_talkgroups: bool = True,
        dok_collect_heard_contacts: bool = True,
        geo_zone_extra_repeaters: dict[str, list[Repeater]] | None = None,
        dok_zone_extra_repeaters: dict[str, list[Repeater]] | None = None,
        dok_distrikt_zone_extra_repeaters: dict[str, list[Repeater]] | None = None,
        coverage_min_quality_percent: float = 50.0,
        # Removed entirely (not just defaulted away): reachability no longer needs a minimum
        # covered-area/-percentage threshold at all - one H3 cell reaching the configured
        # quality is now enough (see radiohorizon_zones.py's own module docstring). Kept
        # here, accepted but never read, purely so generate_zones(**codeplug.zone_filters)
        # doesn't raise a TypeError for an older saved config whose zone_filters still has
        # this key on disk - cpgen.build_codeplug_channels() itself no longer reads it either.
        coverage_min_area_percent: float = 10.0,
        # Accepted (not used inside this method) purely so generate_zones(**codeplug.
        # zone_filters) doesn't raise a TypeError for one of these three - same reasoning as
        # roaming_clusters below (see its own docstring paragraph). The actual gating
        # happens earlier, in cpgen.build_codeplug_channels(), before geo_zone_extra_
        # repeaters/dok_zone_extra_repeaters/dok_distrikt_zone_extra_repeaters below are even
        # computed - by the time generate_zones() runs, "coverage off" already just means an
        # empty extra-repeaters dict for that zone type, nothing left for it to do here.
        coverage_for_geo_zones: bool = True,
        coverage_for_dok_zones: bool = True,
        coverage_for_dok_distrikt_zones: bool = True,
        # Same: per-zone coverage of imported global zones (config.zone_coverage_quality()).
        included_global_coverage: dict[str, dict[str, float | None]] | None = None,
        generate_country_zones: bool = True,
        restrict_country_zones_to_other_zones: bool = False,
        no_country_zone_countries: Collection[str] = (),
        # Raises to stop the build (cpgen: on the run's cancel event). A build with many
        # countries takes minutes.
        cancel_check: Callable[[], None] | None = None,
        roaming_zone_names: list[str] | None = None,
        roaming_clusters: list[Any] | None = None,
        roaming_dok_zones: list[str] | None = None,
        roaming_distrikt_zones: list[str] | None = None,
        gps_roaming_zone_names: list[str] | None = None,
        gps_roaming_dok_zones: list[str] | None = None,
        gps_roaming_distrikt_zones: list[str] | None = None,
        scan_zone_names: list[str] | None = None,
        scan_dok_zones: list[str] | None = None,
        scan_distrikt_zones: list[str] | None = None,
        manual_channels_zone: bool = False,
        geo_zone_contents: dict[str, str] | None = None,
        dok_zone_contents: dict[str, str] | None = None,
        dok_distrikt_zone_contents: dict[str, str] | None = None,
        global_geo_zone_contents: dict[str, str] | None = None,
        global_dok_zone_contents: dict[str, str] | None = None,
        global_dok_distrikt_zone_contents: dict[str, str] | None = None,
        cut_full_zones_by: str = CUT_BY_COVERAGE,
        zone_ranking: ZoneRanking | None = None,
        pinned_repeaters: Sequence[Repeater] = (),
        # Every repeater the codeplug had before a country was cut for capacity: an OV
        # frequency that is one of theirs is no simplex channel, in the codeplug or not.
        known_repeaters: Sequence[Repeater] = (),
    ) -> "Codeplug":
        """Filter `repeaters`, build one channel per (repeater, mode) pair named per this
        codeplug's manufacturer, group them into zones, and store the result on
        self.channels/self.zones. `model` is the manufacturer's resolved model object (e.g.
        from AnytoneConfig.resolved_model()/OpenGD77Config.resolved_model()), which carries
        the capacity limits (max_channels, max_zones, max_channels_per_zone), naming limits
        (channel_name_max_length, channel_name_allowed_chars) and supported modes (model.modes)
        enforced here - a mode the device doesn't support is never generated, regardless of
        the `modes` filter below. Warns (does not raise) if the capacity limits end up exceeded.

        `geo_zones` is a list of {"name", "mode", "radius_km", "points", "roaming_zone"}
        dicts (see GeoZoneSpec and the module docstring) building additional geography-based
        zones alongside the country/prefix ones, from the same filtered repeater set. An
        entry flagged "roaming_zone" (its own inline key, kept only for backward compatibility
        with an already-saved config - config_gui.py's own editor no longer writes it, see
        `roaming_zone_names` below) also populates self.roaming_channels/self.roaming_zones.
        An entry may also carry its own "bands"/"modes"/"networks" lists (same meaning as
        the `bands`/`modes`/`networks` parameters above, just scoped to this one zone) - see
        GeoZoneSpec's own docstring on those fields. These narrow the zone further; they can
        never re-include a repeater the codeplug-wide filter above already excluded.
        Whether a geo-zone becomes a device scan list is not an inline entry field - see
        `scan_zone_names` below.

        `roaming_zone_names` (default None/none): geo_zones entries whose own "name" appears
        here ALSO become a DMR (frequency-)roaming zone, in addition to (not instead of) any
        entry with its own inline "roaming_zone": true - see _parse_geo_zone(). Lets a
        per-codeplug "zones:" override activate roaming for a GLOBALLY-defined geo-zone
        without needing to fork the whole geo_zones list locally just for that one flag -
        explicitly requested: geo_zones can live at the global config level while which of
        them roam stays a per-codeplug choice (config_gui.py's own RoamingZonesEditor is the
        only place this gets set from). See GeneratedZone.roaming_zone's own docstring on
        the DMR-roaming/GPS-roaming distinction - this is DMR roaming specifically.

        `roaming_clusters` (default None/none): BrandMeister cluster IDs (brandmeister.py's
        own get_clusters()) selected in config_gui.py's own RoamingZonesEditor - accepted
        here (so a "zones:" mapping containing it doesn't raise a TypeError from
        generate_zones(**codeplug.zone_filters)'s own **kwargs unpacking - see config.py's
        own zone_filters docstring) but NOT YET translated into an actual roaming zone by
        anything in this module - deliberately out of scope for now (explicitly agreed:
        "nur den Cluster-Katalog anzeigen, Zuordnung später" - resolving which repeaters
        belong to a cluster needs a live per-repeater BrandMeister API call each, a separate,
        not-yet-designed piece of work). The selection is still captured/persisted so it's
        ready whenever that follow-up lands.

        `roaming_dok_zones`/`roaming_distrikt_zones` (default None/none): same "activate DMR
        roaming individually, on top of an otherwise-independent selection" mechanism as
        `roaming_zone_names`, for OV-Voronoi/Distrikt zones instead of geo-zones - see
        _build_dok_voronoi_zones()/_build_dok_distrikt_zones()'s own "roaming_doks"/
        "roaming_distrikte" docstrings. Explicitly requested: previously every selected
        Distrikt became a roaming zone unconditionally and no OV ever could - now both are
        individually, per-zone choosable, same as a geo-zone already was. Only an
        OV/Distrikt that's ALSO in `dok_zones`/`dok_distrikt_zones` (its own regular
        selection) can actually end up a roaming zone - this can't activate roaming for one
        that isn't otherwise being generated at all.

        `gps_roaming_zone_names`/`gps_roaming_dok_zones`/`gps_roaming_distrikt_zones`
        (default None/none): the entirely INDEPENDENT GPS-Roaming counterpart to the three
        DMR-roaming parameters above - same per-zone-kind selection mechanism (geo-zone name
        / raw DOK code / raw Distrikt name), same "only a zone ALSO otherwise being
        generated can be selected here" rule, but driving AnyTone's separate "GPS Ranging"
        table (_build_gps_roaming_zones()) instead of RoamingChannel.CSV/RoamingZone.CSV.
        Explicitly requested, correcting an earlier design that built one GPS Roaming entry
        per DMR-roaming-flagged zone instead of its own selection: "dagehts um DMR
        roamingzonen, nicht um GPS-Roaming... Kennzeiche die aktuellen Roaminzonen als
        DMR-Roaminzonen. Wir brauchen dann noch ein widget, das analog zu geo-zonen als
        roaming-zone (dann DMR-Roamingzone) aktivieren eine geo-zone als GPS-Roamingzone
        aktivierbar mancht. Dito mit DOK-Zonen ... und auch für distrikt-zonen." A zone
        can be flagged for DMR roaming, GPS roaming, both, or neither, independently of each
        other - see GeneratedZone.roaming_zone/gps_roaming_zone's own docstrings.

        `scan_zone_names`/`scan_dok_zones`/`scan_distrikt_zones` (default None/none): the
        opt-in scan-list selection for Hytera AND AnyTone (the only two manufacturers with a
        scan-list concept at all - OpenGD77 has none) - same per-zone-kind selection
        mechanism as the DMR-roaming trio above (geo-zone name / raw DOK code / raw Distrikt
        name), same "only a zone ALSO otherwise being generated can be selected here" rule -
        see GeoZoneSpec.scan_zone/GeneratedZone.scan_channels' own docstrings. Originally
        built Hytera-only ("Im Hytera-CPS die Scanlisten behandeln wir wie Roam-Lists"), then
        generalized to AnyTone the same way ("anytone-scanlists analog zum hytera bauen") -
        config_gui.py's own RoamingZonesEditor offers these three lists for both
        manufacturers (see its own set_manual_scan_zones_supported()). This is now the ONLY
        way a geo-/OV-/Distrikt-zone becomes a scan list for either manufacturer - the
        earlier automatic, fit-based determination (`_fits_scan_list()`/
        `_determine_geo_zone_scan_lists()`, "every zone that happens to fit
        model.max_scan_list_channels becomes an automatic scan list") is gone entirely, since
        it became unreachable for every real manufacturer once AnyTone adopted this same
        opt-in mechanism. A zone becomes a scan list if and only if it's selected here, with
        its own analog membership truncated (never dropped) to fit capacity instead of the
        whole zone being silently skipped for not fitting - "In die Scanlisten kommen nur
        analoge Kanäle", "wie bei DMR-Roamingzonen" truncation. For AnyTone specifically,
        Channel.CSV's single "Scan List" field per channel means a channel selected into more
        than one scan list needs its own copy per extra list -
        Codeplug.duplicate_multi_scan_list_channels() (called from anytone.py, analogous to
        duplicate_multi_roaming_zone_channels() for Hytera's own RoamList.csv) - since
        CPSProgrammer's own ScanList.csv (Hytera's real output) lists members by name per
        scan-list row instead and has no such per-channel constraint, duplication is
        AnyTone-only. OpenGD77 ignores these three parameters entirely - it has no
        max_scan_list_channels/scan-list concept for GeoZoneSpec.scan_zone to mean anything
        against.

        `max_channels_per_zone` caps how large an auto-generated country/prefix zone is
        allowed to get - it can only make that cap smaller than model.max_channels_per_zone,
        never larger (the device's own limit always wins). Within that cap, each country's
        zone count and typical zone size are balanced to end up close to each other (aiming
        for num_zones ~= sqrt(channel_count)) rather than always filling every zone to the
        cap and leaving a small remainder in one last zone - see _pack_zone_group().
        `min_channels_to_split` (default None, i.e. 0 - no floor) skips that balancing for a
        country/split-group with at most that many channels, keeping it a single zone
        instead - useful for a country with only a handful of repeaters (e.g. Iceland's "TF"
        prefix), which the balancing formula would otherwise still split into several small
        zones (num_zones ~= sqrt(total) doesn't shrink to 1 until total is very small).

        `hotspot_zones` is a list of {"name", "callsigns"} dicts (see HotspotZoneSpec and
        the module docstring). Repeaters in `repeaters` with is_hotspot=True (see
        repeaters.hotspot_repeaters()) skip the countries/bands/modes/networks filters
        above and the automatic country/prefix zones entirely - they're only ever matched
        into a zone here, by callsign.

        `marine`/`pmr`/`freenet`/`lpd` each add a fixed "listen-only" zone from a static,
        non-amateur channel plan (Marine VHF/PMR446/Freenet/LPD433 - see license_free.py and
        _build_license_free_zones()) - not sourced from `repeaters` at all, and never part of
        any country/prefix zone. Every channel in these zones is transmit-prohibited in the
        generated CSV, since none of these are amateur-radio allocations.

        `marine_scan_list`/`pmr_scan_list`/`freenet_scan_list`/`lpd_scan_list` each mark that
        band's own zone (if enabled above) for a device scan list too, same as a geo_zones
        entry's "scan_list" flag - a no-op if the matching band itself is off.
        `license_free_scan_list` additionally combines the PMR446/Freenet/LPD433 bands whose
        individual scan-list flags are on. It is a no-op unless at least two individual scan
        lists are selected; Marine is deliberately never part of it, since it isn't actually
        license-free in most jurisdictions (see the module docstring). Unlike every other
        scan list here, this combined one has no zone of its own in self.zones/DMRZone.CSV -
        it only ever shows up via self.extra_scan_lists.

        `ov_channels` is a list of already-geocoded ov_frequenzen.OvChannelSpec (see
        cpgen.py's _load_ov_data(), which reads DARC-DOK.yaml - present whenever that file
        exists, not behind any config flag) - one German DARC "Ortsverband" round-table
        channel per entry, named "-<DOK><Ortsverband>" and never part of
        any country/prefix zone, same as marine/pmr/freenet/lpd above. Unlike those, each
        one has a real latitude/longitude (its Ortsverband's geocoded city), so it
        automatically joins any geo_zones entry its city falls within, exactly like a normal
        repeater would - see _build_ov_channels().
        `ov_sites` is a list of every OTHER geocoded ov_frequenzen.OvSite from the same file
        (every active Ortsverband, whether or not it has a documented round-table frequency -
        the large majority don't, and each one also carries its own "Distrikt") - used only
        by `dok_zones`/`dok_distrikt_zones` below, never to generate a channel of its own.

        `dok_zones` (a list of DOK codes, default none) picks which Ortsverbände get their
        own zone - see _dok_group_data()/_build_dok_voronoi_zones() (marker "-", same as the
        old combined OV zone this replaces). The underlying grouping never depends on this
        list: EVERY real repeater channel (from `country_channels` below) is always
        assigned to its geographically nearest Ortsverband (great-circle distance, among ALL
        of `ov_sites`) - the standard nearest-site definition of a Voronoi cell, computed
        once over every known Ortsverband regardless of selection, so checking/unchecking
        one box never shifts a neighbor's own territory.

        `cept_frequencies_data` (default None/empty - see cpgen.py's `_load_cept_frequencies()`,
        which reads cept-frequencies.yaml the same "present whenever the file exists" way
        `_load_ov_data()` reads DARC-DOK.yaml) is `cept_frequencies.load()`'s own return
        value: per-country amateur-radio frequency ranges permitted for at least one CEPT
        licence class. `_build_geo_zones()` uses it to drop a candidate relay from a geo-
        zone's own selection when its RX/input frequency isn't licensed for use in one of
        the countries that zone's matched repeaters span - see that function's own Phase 2
        and GeoZoneSpec.final_country_split's own docstring for the SEPARATE, opt-in "one
        GeneratedZone per represented country" split this same data also feeds into.
        None/empty: no filtering happens at all (same as any other missing data file in this
        project).

        `dok_zones` only decides which of
        those already-computed groups is actually emitted as a real zone - an unselected
        Ortsverband's own real repeaters simply appear in no per-OV zone at all (still
        reachable via their normal country/prefix zone or a geo_zones entry, same as any
        other repeater). A selected Ortsverband's own round-table channel (from
        `ov_channels` above, if it has one) becomes a member of its own per-OV zone.

        `dok_distrikt_zones` (a list of Distrikt names, default none) picks which DARC-
        Distrikte get their own zone - see _build_dok_distrikt_zones(). Unlike `dok_zones`
        above, a Distrikt zone is NOT a separate, coarser Voronoi tessellation of its own -
        it is the UNION of every one of that Distrikt's own Ortsverbände's already-computed
        groups (the same per-OV nearest-neighbor assignment `dok_zones` draws from), covering
        every Ortsverband administratively in the Distrikt regardless of whether that
        Ortsverband's own per-OV zone is itself selected. Both kinds are independent of each
        other and of geo_zones/country-prefix-zone membership - a repeater can belong to its
        country/prefix zone, a geo-zone, its nearest Ortsverband's own zone, AND its
        Distrikt's own zone all at once, same multi-zone-membership pattern used throughout.
        Always (not behind any flag): an OV channel ending up in zero zones - no geo_zones
        entry its city falls within, its own Ortsverband not in `dok_zones`, and its own
        Distrikt not in `dok_distrikt_zones` - is dropped from self.channels entirely, same
        "nothing on the radio could ever reach it" reasoning as generate_country_zones=False's
        own orphan-channel drop below.

        Always (not behind any flag): a fixed CALL/APRS zone holding the band plan's 2m/70cm
        FM calling and APRS frequencies (self.resolved_bandplan, see bandplan.py and
        _build_call_aprs_zone()) - real
        amateur-radio frequencies, so subject to model.bands like ov_channels, and never
        part of any country/prefix zone. The two calling channels are additionally added to
        every geo_zones entry, regardless of what matched geographically.

        `manual_channels_zone` (default False): opt-in "!Manuelle Kanäle" zone holding every
        channel sourced from this codeplug's own "manual_channels:" entries (see
        manual_channels.py's own module docstring and _build_manual_channels_zone()), pulled
        out of whatever country/prefix zone it would otherwise have ended up in - same
        exclusive-membership treatment as hotspot/license-free/OV/CALL-APRS channels above.
        While off (the default), a manual channel stays exactly where it always was: mixed
        into its own country's normal repeater pool, with no zone of its own. No zone is
        built at all if there are no manual channels, regardless of this flag.

        `generate_country_zones` (default True): False skips the automatic country/prefix
        zones entirely - only geo_zones/hotspot_zones/license-free/CALL-APRS zones are still
        built. A repeater channel that would only ever have ended up in a country/prefix
        zone (i.e. it isn't ALSO covered by a geo_zones entry - the one case where a channel
        can belong to both a geo-zone and a country zone at once) is then dropped from the
        codeplug entirely instead of being generated as a channel no zone references at all -
        see the "generate_country_zones" branch below, right after geo_zone_list is built.

        `restrict_country_zones_to_other_zones` (default False, ignored if
        `generate_country_zones` is False - there'd be no country zones left to restrict):
        limits every country/prefix zone's own membership to just the channels ALSO covered
        by one of the other zone types (geo_zones in practice - hotspot/license-free/OV/
        CALL-APRS channels are already excluded from country zones entirely, regardless of
        this flag, so there's nothing of theirs left to intersect with). A country_channels
        entry excluded this way and not covered by any other zone either is dropped from the
        codeplug entirely, same "nothing on the radio could ever reach it" reasoning as
        `generate_country_zones=False` above - the two share one unified orphan-check
        (`orphaned_ids` below) rather than each having their own.

        `geo_zone_extra_repeaters`/`dok_zone_extra_repeaters` are explicit, already-modeled
        coverage additions from radiohorizon_zones.py, keyed by raw GEO name or OV DOK.
        They add zone membership without changing either polygon. Every object must also
        occur in `repeaters`; this method never creates an out-of-scope device channel.

        `cut_full_zones_by` (a zone setting): which repeaters a geo, DOK or Distrikt zone over
        the device's per-zone limit loses - "coverage" (default) the ones the fewest of the
        zone's hexagons reach, ranked by `zone_ranking` (cpgen computes it, Radio Horizon;
        without one, by distance), "distance" the farthest, as before (a single-point geo zone
        then still refuses without sort_by_distance, a DOK/Distrikt zone is cut from its OV
        site). Every cut is reported as a GeoZoneAdjustment (DECISIONS #596).

        `pinned_repeaters`: manual channels pinned to zones (ManualChannelSpec.zones, already
        in the extra members above) - no zone cut ever drops them (DECISIONS #643).
        """
        if cut_full_zones_by not in CUT_FULL_ZONES_BY_OPTIONS:
            raise CodeplugError(
                f"Unknown cut_full_zones_by {cut_full_zones_by!r}. Use {' or '.join(CUT_FULL_ZONES_BY_OPTIONS)}."
            )
        if not hasattr(model, "max_gps_roaming_zones"):
            # Owner: "Hytera kann kein GPS-Roaming" - a stale selection from another device
            # must not flag zones (map group, geofence circle) on a model without the table.
            gps_roaming_zone_names = gps_roaming_dok_zones = gps_roaming_distrikt_zones = None
        name_builder = _channel_name_builder(self.manufacturer)
        if name_builder is None:
            raise CodeplugError(
                f"No channel-naming support for manufacturer {self.manufacturer!r}. "
                f"Supported: {', '.join(sorted(_MANUFACTURER_MODULES))}"
            )

        hotspot_pool = [repeater for repeater in repeaters if repeater.is_hotspot]
        filtered = _filter_repeaters(
            [repeater for repeater in repeaters if not repeater.is_hotspot], countries, bands, modes, networks
        )
        plan = self.resolved_bandplan
        channels = _build_channels(filtered, modes, name_builder, model, plan)
        channels.extend(_build_channels(hotspot_pool, None, name_builder, model, plan))
        check_cancel = cancel_check or (lambda: None)
        check_cancel()

        license_free_zone_list, combined_license_free_scan_zones = _build_license_free_zones(
            {
                "marine": marine, "pmr": pmr, "freenet": freenet, "lpd": lpd,
                "marine_scan_list": marine_scan_list, "pmr_scan_list": pmr_scan_list,
                "freenet_scan_list": freenet_scan_list, "lpd_scan_list": lpd_scan_list,
                "pmr_tx": pmr_tx, "freenet_tx": freenet_tx, "lpd_tx": lpd_tx,
            },
            model,
            self.tx_power,
        )
        business_radio_zone = _build_business_radio_zone(
            business_radio or [], model, business_radio_antenna_gain_dbi, business_radio_cable_loss_db,
            self.tx_power,
        )
        if business_radio_zone is not None:
            license_free_zone_list.append(business_radio_zone)
        license_free_channel_ids = {
            id(channel) for zone in license_free_zone_list for channel in zone.channels
        }
        for zone in license_free_zone_list:
            channels.extend(zone.channels)

        ov_channel_list = _build_ov_channels(ov_channels or [], model, known_repeaters or repeaters)
        ov_channel_ids = {id(channel) for channel in ov_channel_list}
        channels.extend(ov_channel_list)

        call_channels = _build_call_aprs_channels(plan.call_plan(), model, frequency_suffix=True)
        call_channels.extend(_build_call_aprs_channels(plan.dv_call_plan(), model, modes=modes))
        call_channels.extend(_build_manual_call_channels(self.manual_channels, bands, modes, name_builder, model, plan))
        aprs_channels = _build_call_aprs_channels(plan.aprs_plan(), model)
        if plan.missing():
            warnings.warn(
                f"Band plan {plan.description}: no frequency known for "
                f"{', '.join(plan.missing())} - channel omitted; add it in cpgen-config.yaml under "
                "\"bandplans:\"."
            )
        call_aprs_zone = _build_call_aprs_zone(call_channels, aprs_channels, model)
        call_aprs_channel_ids = {id(channel) for channel in call_channels + aprs_channels}
        channels.extend(call_channels)
        channels.extend(aprs_channels)

        _rename_manual_name_conflicts(channels, model)
        channels.sort(key=lambda c: c.name)
        _dedupe_channel_names(channels, model)
        pinned_ids = {id(repeater) for repeater in pinned_repeaters}
        pinned_channel_ids = frozenset(id(channel) for channel in channels if id(channel.repeater) in pinned_ids)

        # See generate_zones()'s own "scan_zone_names" docstring: Hytera and AnyTone both
        # use this opt-in, per-zone scan-list selection (their only mechanism now - see
        # GeneratedZone.scan_list's own docstring on the now-removed automatic
        # determination). The three scan_zone_names/scan_dok_zones/scan_distrikt_zones
        # selections themselves are ignored outright for any other manufacturer (OpenGD77,
        # which has no scan-list concept at all) - not silently harmless-by-construction, so
        # a codeplug's own saved selection surviving a manufacturer switch to OpenGD77
        # (config_gui.py never clears it, same "zones:" data just stops being editable) can
        # never mark an OpenGD77 zone's name with SCAN_LIST_NAME_MARKER for a feature that
        # doesn't apply to it.
        manual_scan_zones = self.manufacturer in ("Hytera", "Anytone")
        effective_scan_zone_names = scan_zone_names if manual_scan_zones else None
        effective_scan_dok_zones = scan_dok_zones if manual_scan_zones else None
        effective_scan_distrikt_zones = scan_distrikt_zones if manual_scan_zones else None

        zone_candidates: dict[tuple[str, str], list[GeneratedChannel]] = {
            **{("dok", dok): [] for dok in dok_zones or []},
            **{("distrikt", distrikt): [] for distrikt in dok_distrikt_zones or []},
        }
        geo_zone_list, geo_zone_adjustments, geo_zone_scan_lists, geo_zone_channels, geo_zone_dropped_repeater_ids = (
            _build_geo_zones_by_content(
                channels, geo_zones or [], model, call_channels, ov_channel_ids,
                lambda name: resolve_zone_content(
                    model, (geo_zone_contents or {}).get(name), (global_geo_zone_contents or {}).get(name)
                ),
                roaming_zone_names=roaming_zone_names,
                gps_roaming_zone_names=gps_roaming_zone_names, extra_repeaters=geo_zone_extra_repeaters,
                scan_zone_names=effective_scan_zone_names, cept_frequencies_data=cept_frequencies_data,
                cut_full_zones_by=cut_full_zones_by, zone_ranking=zone_ranking,
                protected_channel_ids=pinned_channel_ids, candidates=zone_candidates,
            )
        )
        geo_zone_list.sort(key=lambda z: z.name)
        geo_zone_list = _place_calls_zones(geo_zone_list)
        check_cancel()
        hotspot_zone_list = _build_hotspot_zones(channels, hotspot_zones or [], model)
        hotspot_zone_list.sort(key=lambda z: z.name)
        license_free_zone_list.sort(key=lambda z: z.name)
        call_aprs_zone_list = [call_aprs_zone] if call_aprs_zone else []
        manual_zone = _build_manual_channels_zone(channels, model) if manual_channels_zone else None
        manual_channels_zone_list = [manual_zone] if manual_zone else []
        manual_channels_zone_ids = {id(channel) for channel in manual_zone.channels} if manual_zone else set()
        excluded_from_country_zones = (
            license_free_channel_ids | ov_channel_ids | call_aprs_channel_ids | manual_channels_zone_ids
        )
        country_channels = [
            channel
            for channel in channels
            if not channel.repeater.is_hotspot and id(channel) not in excluded_from_country_zones
        ]
        # DARC Ortsverbände/Distrikte are a Germany-only administrative concept - a repeater
        # in Italy or Luxembourg has no real German Ortsverband responsible for it, no matter
        # how geographically close. _assign_nearest_site() itself has no distance cutoff at
        # all (see its own docstring), so restricting the CANDIDATE POOL to Germany here,
        # before that nearest-neighbor assignment ever runs, is what keeps a foreign repeater
        # from a country configured alongside Germany from ever being claimed by a German
        # Ortsverband/Distrikt's own zone - explicitly reported: Italian repeaters showing up
        # under "Baden", Luxembourg ones under "Rheinland-Pfalz". `repeater.country ==
        # "Germany"` alone isn't enough: build_country_repeaters() FORCES every repeater it
        # returns to the queried country regardless of the source's own location data, so a
        # border-region repeater a source misattributes to "Germany" (a real, observed case -
        # Austrian OE7-prefix repeaters coming back as part of Germany's own repeater list)
        # would still pass that check - _repeater_in_germany() additionally requires the
        # repeater's own coordinate to genuinely fall within Germany's real border.
        german_channels = [
            channel for channel in country_channels
            if channel.repeater.country == "Germany"
            and _repeater_in_germany(channel.repeater.latitude, channel.repeater.longitude)
        ]
        dok_groups, cell_by_dok, ortsverband_by_dok, dok_to_distrikt, site_by_dok = _dok_group_data(
            german_channels, ov_sites or [], ov_channel_list
        )
        # DOK/Distrikt zones lie in Germany, so that is where you stand: an outside repeater
        # the coverage check adds must have an input legal in Germany (DECISIONS #478).
        dok_zone_extra_repeaters = _legal_extras(dok_zone_extra_repeaters, "Germany", cept_frequencies_data, "DOK")
        dok_distrikt_zone_extra_repeaters = _legal_extras(
            dok_distrikt_zone_extra_repeaters, "Germany", cept_frequencies_data, "Distrikt",
        )
        for dok, repeaters_to_add in (dok_zone_extra_repeaters or {}).items():
            if dok not in dok_groups:
                continue
            wanted = {id(repeater) for repeater in repeaters_to_add}
            existing = {id(channel) for channel in dok_groups[dok]}
            for channel in country_channels:
                if id(channel.repeater) in wanted and id(channel) not in existing:
                    dok_groups[dok].append(channel)
                    existing.add(id(channel))
        # Owner: a DOK zone may include its neighbour DOKs up to degree n (dok_neighbors.py).
        dok_members = dok_zone_members(set(dok_zones or []), dok_neighbor_degree, ov_sites or [], cell_by_dok)
        dok_voronoi_zone_list, dok_voronoi_zone_cells_by_id, dok_voronoi_zone_label_anchors_by_id = _build_dok_voronoi_zones(
            dok_groups, cell_by_dok, ortsverband_by_dok, site_by_dok, set(dok_zones or []), model,
            members=dok_members,
            call_channels=call_channels,
            content_for_key=lambda dok: resolve_zone_content(
                model, (dok_zone_contents or {}).get(dok), (global_dok_zone_contents or {}).get(dok)
            ),
            ov_channel_ids=frozenset(ov_channel_ids),
            roaming_doks=frozenset(roaming_dok_zones or ()),
            gps_roaming_doks=frozenset(gps_roaming_dok_zones or ()),
            scan_doks=frozenset(effective_scan_dok_zones or ()),
        )
        dok_voronoi_zone_list.sort(key=lambda z: z.name)
        dok_voronoi_zone_list = _place_calls_zones(dok_voronoi_zone_list)
        check_cancel()
        dok_distrikt_zone_list, dok_distrikt_zone_cells_by_id, dok_distrikt_zone_label_anchors_by_id = _build_dok_distrikt_zones(
            dok_groups, cell_by_dok, dok_to_distrikt, site_by_dok,
            set(dok_distrikt_zones or []), model,
            call_channels=call_channels,
            content_for_key=lambda distrikt: resolve_zone_content(
                model, (dok_distrikt_zone_contents or {}).get(distrikt),
                (global_dok_distrikt_zone_contents or {}).get(distrikt),
            ),
            ov_channel_ids=frozenset(ov_channel_ids),
            extra_repeaters=dok_distrikt_zone_extra_repeaters,
            candidate_channels=country_channels,
            roaming_distrikte=frozenset(roaming_distrikt_zones or ()),
            gps_roaming_distrikte=frozenset(gps_roaming_distrikt_zones or ()),
            scan_distrikte=frozenset(effective_scan_distrikt_zones or ()),
        )
        if model_has_dmr(model):
            for zone in dok_voronoi_zone_list + dok_distrikt_zone_list:
                if not zone.calls_part:
                    zone.read_static_talkgroups = dok_read_static_talkgroups
                    zone.collect_heard_contacts = dok_collect_heard_contacts
        protected_ids = (frozenset(ov_channel_ids) | {id(channel) for channel in call_channels}
                         | pinned_channel_ids)
        for area_zones, cells_by_id, anchors_by_id, kind in (
            (dok_voronoi_zone_list, dok_voronoi_zone_cells_by_id, dok_voronoi_zone_label_anchors_by_id, "dok"),
            (dok_distrikt_zone_list, dok_distrikt_zone_cells_by_id, dok_distrikt_zone_label_anchors_by_id,
             "distrikt"),
        ):
            for zone in area_zones:
                if zone.content_key and not zone.calls_part:
                    zone_candidates.setdefault((kind, zone.content_key), []).extend(zone.channels)
            geo_zone_adjustments.extend(_cut_full_area_zones(
                area_zones, cells_by_id, anchors_by_id, kind, model, protected_ids, cut_full_zones_by,
                zone_ranking, geo_zone_dropped_repeater_ids,
            ))
        dok_distrikt_zone_list.sort(key=lambda z: z.name)
        dok_distrikt_zone_list = _place_calls_zones(dok_distrikt_zone_list)
        if not getattr(model, "call_aprs_zone", True) and (
            geo_zone_list or dok_voronoi_zone_list or dok_distrikt_zone_list
        ):
            # Owner: a model without zones to spare (VR-N76: 6) drops the CALL/APRS zone
            # while geo/DOK/Distrikt zones exist - they already carry the calling channels,
            # and APRS has its own fixed slot in every zone there.
            call_aprs_zone_list = []
        other_zone_list = (
            geo_zone_list + dok_voronoi_zone_list + dok_distrikt_zone_list
            + hotspot_zone_list + license_free_zone_list + call_aprs_zone_list
            + manual_channels_zone_list
        )
        if generate_country_zones:
            zone_source_channels = country_channels
            if restrict_country_zones_to_other_zones:
                # Only a country_channels entry ALSO covered by one of the other zone types
                # (in practice, only a geo-zone can actually overlap here - hotspot/license-
                # free/OV/CALL-APRS channels are already excluded from country_channels
                # above) becomes part of a country/prefix zone at all - the rest are dropped
                # below, in the same unified orphan-check every other exclusion already
                # shares (see zoned_channel_ids).
                other_zone_channel_ids = {id(channel) for zone in other_zone_list for channel in zone.channels}
                zone_source_channels = [
                    channel for channel in country_channels if id(channel) in other_zone_channel_ids
                ]
            if no_country_zone_countries:
                # Owner ("sind länderzonen beim rt3s sinnvoll?"): a country cut to its
                # geo/DOK/Distrikt zone repeaters for the device's capacity (cpgen's country
                # loop) got country zones of exactly those repeaters again - 25 of the
                # RT3S's 68 zones without one channel more. Its channels stay in the zones
                # that brought them; a country that fits whole keeps its country zones.
                skip = {normalize_country(country) for country in no_country_zone_countries}
                zone_source_channels = [
                    channel for channel in zone_source_channels
                    if normalize_country(channel.repeater.country or "") not in skip
                ]
            country_zone_list = _build_zones(
                zone_source_channels, split_zones_by, model, max_channels_per_zone, min_channels_to_split or 0
            )
            country_zone_list.sort(key=lambda z: z.name)
        else:
            country_zone_list = []
        # Geo-zones, then the selected per-OV and per-Distrikt Voronoi zones (if any), then
        # hotspot zones, then license-free listen zones (marine/PMR446/Freenet/LPD433), then
        # the CALL/APRS zone, then the auto-generated country/prefix zones - each group
        # alphabetical within itself. DOK zones explicitly moved right under geo-zones,
        # ahead of hotspot/license-free zones - explicitly requested: "im codeplug die dok
        # zonen ganz oben direkt unter den geo-zonen einsortieren, vor den marine zonen",
        # confirmed to apply the same way to every license-free zone, not just marine:
        # "und für freenet/pmr/..".
        zones = other_zone_list + country_zone_list
        elsewhere_ids = {id(channel) for zone in other_zone_list for channel in zone.channels}
        country_usage: dict[str, tuple[int, int]] = {}
        for zone in country_zone_list:  # one zone never mixes countries (_build_zones())
            country = normalize_country(zone.channels[0].repeater.country or "")
            own_channels, own_zones = country_usage.get(country, (0, 0))
            country_usage[country] = (
                own_channels + sum(1 for channel in zone.channels if id(channel) not in elsewhere_ids),
                own_zones + 1,
            )
        # A country_channels entry not covered by any zone that actually made it into
        # `zones` - either because generate_country_zones is off, or because
        # restrict_country_zones_to_other_zones excluded it and nothing else covers it
        # either - would otherwise end up in self.channels (counted against
        # model.max_channels) while appearing in zero zones; same for an OV channel not
        # picked up by any geo_zones entry it geographically falls within, and whose own
        # Ortsverband isn't in `dok_zones` and whose own Distrikt isn't in
        # `dok_distrikt_zones` either (so it ended up in neither generated zone's own channel
        # list). Both are dropped here in one unified pass - "nothing on the radio could
        # ever reach it" either way. Always applied for OV; restrict_country_zones_to_other_zones
        # is the only way the country_channels side of this ever triggers, since an
        # unrestricted country zone always covers every one of its own source channels by
        # construction.
        zoned_channel_ids = {id(channel) for zone in zones for channel in zone.channels}
        orphaned_ids = (ov_channel_ids | {id(channel) for channel in country_channels}) - zoned_channel_ids
        if orphaned_ids:
            channels = [channel for channel in channels if id(channel) not in orphaned_ids]
        # Within each zone, sort alphabetically as usual, except that an OV channel or
        # calling-frequency channel (only ever present in a geo-zone - see
        # _build_geo_zones()) is moved to the end instead, so a geo-zone's "real" repeater
        # channels always come first.
        tail_channel_ids = ov_channel_ids | {id(channel) for channel in call_channels}
        call_channel_ids = {id(channel) for channel in call_channels}
        for zone in zones:
            if zone.keep_channel_order:
                # Distance order kept (see GeneratedZone.keep_channel_order): repeaters, then
                # OV channels, both nearest first, then the calling channels.
                zone.channels = (
                    [c for c in zone.channels if id(c) not in tail_channel_ids]
                    + [c for c in zone.channels if id(c) in ov_channel_ids]
                    + [c for c in zone.channels if id(c) in call_channel_ids and id(c) not in ov_channel_ids]
                )
                continue
            head = sorted((c for c in zone.channels if id(c) not in tail_channel_ids), key=lambda c: c.name)
            tail = sorted((c for c in zone.channels if id(c) in tail_channel_ids), key=lambda c: c.name)
            zone.channels = head + tail
        _dedupe_zone_names(zones, model)
        _check_limits(model, channels, zones)

        # Only NOW, after _dedupe_zone_names() has assigned every zone its final, unique
        # name, translate _build_dok_voronoi_zones()/_build_dok_distrikt_zones()'s own
        # id(zone)-keyed cells/label_anchors into the name-keyed dicts config_gui.py/cpgen.py
        # actually consume (Codeplug.dok_voronoi_zone_cells/_label_points etc., via
        # _dok_voronoi_zones_to_map_payload()) - building these from zone.name any EARLIER
        # would silently lose one side of any truncation collision the moment two different
        # Ortsverbände/Distrikte (e.g. "Sachsen"/"Sachsen-Anhalt", both truncating to
        # "-DISTRIKT-SACHSE" on AnyTone's 16-character limit) produced the same PRE-dedup
        # name: a `{zone.name: ...}` dict comprehension only ever keeps the last zone sharing
        # a key, and _dedupe_zone_names() only renames the SECOND one afterwards - it never
        # gets a chance to un-collide a dict that already collapsed two entries into one, so
        # the second Distrikt's own outline/label (or, depending on iteration order, the
        # first's) would simply vanish from the map while still existing correctly in
        # self.zones. Explicitly reported: "eine Distrikt-Zone sollte alle Kanäle innerhalb
        # des Distrikts beinhalten. Aktuell beinhalten sie manchmal gar keine Channels."
        dok_voronoi_zone_points = {
            zone.name: [
                (c.repeater.latitude, c.repeater.longitude) for c in zone.channels
                if c.repeater.latitude is not None and c.repeater.longitude is not None
            ]
            for zone in dok_voronoi_zone_list
        }
        dok_voronoi_zone_cells = {
            zone.name: dok_voronoi_zone_cells_by_id[id(zone)]
            for zone in dok_voronoi_zone_list if id(zone) in dok_voronoi_zone_cells_by_id
        }
        dok_voronoi_zone_label_points = {
            zone.name: dok_voronoi_zone_label_anchors_by_id[id(zone)]
            for zone in dok_voronoi_zone_list if id(zone) in dok_voronoi_zone_label_anchors_by_id
        }
        _add_empty_dok_zone_map_entries(
            dok_voronoi_zone_points, dok_voronoi_zone_cells, dok_voronoi_zone_label_points,
            ortsverband_by_dok, cell_by_dok, site_by_dok, set(dok_zones or []), model, dok_members,
        )
        dok_distrikt_zone_points = {
            zone.name: [
                (c.repeater.latitude, c.repeater.longitude) for c in zone.channels
                if c.repeater.latitude is not None and c.repeater.longitude is not None
            ]
            for zone in dok_distrikt_zone_list
        }
        dok_distrikt_zone_cells = {
            zone.name: dok_distrikt_zone_cells_by_id[id(zone)]
            for zone in dok_distrikt_zone_list if id(zone) in dok_distrikt_zone_cells_by_id
        }
        dok_distrikt_zone_label_points = {
            zone.name: dok_distrikt_zone_label_anchors_by_id[id(zone)]
            for zone in dok_distrikt_zone_list if id(zone) in dok_distrikt_zone_label_anchors_by_id
        }

        check_cancel()
        roaming_channels, roaming_zones, roaming_zone_points = _build_roaming(zones, model)
        gps_roaming_zones = _build_gps_roaming_zones(zones)

        extra_scan_lists = []
        if license_free_scan_list and len(combined_license_free_scan_zones) >= 2:
            combined_name = _combined_license_free_scan_list_name(combined_license_free_scan_zones, model)
            extra_scan_lists.append(
                GeneratedZone(
                    name=combined_name,
                    channels=[channel for zone in combined_license_free_scan_zones for channel in zone.channels],
                    scan_list=True,
                )
            )

        # A repeater a single-point geo-zone's own distance-based capacity truncation
        # dropped (see _build_geo_zones()' own geo_zone_dropped_repeater_ids) only actually
        # loses its channel(s) here, at the very end, once every zone kind (geo, country,
        # hotspot, license-free, OV/Distrikt, ...) has already been built into `zones` -
        # explicitly requested: "nur Kanäle anlegen, die entweder in der Zone oder in der
        # Roamingzone gelandet sind" - but ONLY if that repeater ended up in NO zone
        # anywhere in the whole codeplug (checked globally, not just against the one
        # geo-zone that dropped it), since some other, independent zone (e.g. a country
        # zone covering the same area) may still legitimately want a channel for it.
        if geo_zone_dropped_repeater_ids:
            kept_repeater_ids = {id(c.repeater) for zone in zones for c in zone.channels}
            channels = [
                c for c in channels
                if id(c.repeater) not in geo_zone_dropped_repeater_ids or id(c.repeater) in kept_repeater_ids
            ]

        # DECISIONS #617 (owner, unchangeable): no scan list holds a business radio channel -
        # a zone or extra list made only of them is no scan list at all.
        for scan_zone in [*zones, *extra_scan_lists]:
            if scan_zone.scan_list and scan_zone.channels and all(c.business_radio for c in scan_zone.channels):
                scan_zone.scan_list = False
        extra_scan_lists = [z for z in extra_scan_lists if not any(c.business_radio for c in z.channels)]
        self.channels = channels
        self.zones = zones
        self.extra_scan_lists = extra_scan_lists
        self.country_zone_usage = country_usage
        self.zone_candidates = zone_candidates
        self.roaming_channels = roaming_channels
        self.roaming_zones = roaming_zones
        self.roaming_zone_points = roaming_zone_points
        self.gps_roaming_zones = gps_roaming_zones
        self.dok_voronoi_zone_points = dok_voronoi_zone_points
        self.dok_voronoi_zone_cells = dok_voronoi_zone_cells
        self.dok_voronoi_zone_label_points = dok_voronoi_zone_label_points
        self.dok_distrikt_zone_points = dok_distrikt_zone_points
        self.dok_distrikt_zone_cells = dok_distrikt_zone_cells
        self.dok_distrikt_zone_label_points = dok_distrikt_zone_label_points
        self.geo_zone_adjustments = geo_zone_adjustments
        self.geo_zone_scan_lists = geo_zone_scan_lists
        self.geo_zone_channels = geo_zone_channels
        return self

    def add_cluster_roaming_zones(self, cluster_zones: list[GeneratedZone], model) -> None:
        """Merges `cluster_zones` (one GeneratedZone per selected BrandMeister roaming
        cluster, each already built with roaming_zone=True and real DMR channels from that
        cluster's own live member list - see cpgen.py's own _build_cluster_roaming_zones())
        into this ALREADY-built codeplug (generate_zones() must have already run) as if
        they'd been present from the start. Needs live BrandMeister access (one call per
        cluster to resolve members), which generate_zones() itself deliberately never does -
        every other live-network step (geo-zone read_static_talkgroups, contact/talkgroup
        resolution, ...) also runs in cpgen.py after generate_zones() returns, for the same
        reason - so this is a separate call, not part of generate_zones() itself.

        A cluster's own repeaters become real, regular channels/zones here (added to
        self.channels/self.zones), exactly like a geo-zone - not just deduped-by-frequency
        roaming_channels entries. This is REQUIRED for Hytera's own roaming convention (see
        hytera.py's own module docstring: RoamList.csv references a real zone's own regular
        member channels directly - there's no separate roaming-channel concept there the
        way AnyTone's RoamingChannel.CSV has); for AnyTone it's a legitimate side benefit
        (the cluster's own zone is also a real, selectable DMRZone.CSV entry, not just a
        background auto-roam source), and is deliberately kept the same for every
        manufacturer rather than special-casing this one way for one and another way for
        another.

        Name collisions with anything ALREADY in self.channels/self.zones get a
        disambiguating suffix (_dedupe_channel_names()/_dedupe_zone_names(), same as every
        other zone-building path already uses) - self.channels/self.zones come FIRST in
        each combined list passed to them, so an existing entry's own name is never itself
        renamed by this, only a colliding new cluster one is.

        self.roaming_channels/self.roaming_zones/self.roaming_zone_points are recomputed
        from scratch (_build_roaming() over the now-larger self.zones) rather than merged
        incrementally - simpler than re-deriving _build_roaming()'s own dedup-by-
        (frequency, frequency, color code) key logic a second time here, and cheap regardless
        (this only ever runs once per real generation)."""
        if not cluster_zones:
            return
        _dedupe_zone_names(self.zones + cluster_zones, model)
        for zone in cluster_zones:
            _dedupe_channel_names(self.channels + zone.channels, model)
            self.channels.extend(zone.channels)
        self.zones.extend(cluster_zones)
        self.roaming_channels, self.roaming_zones, self.roaming_zone_points = _build_roaming(self.zones, model)

    def _duplicate_shared_zone_channels(self, candidate_zones, get_members, get_override) -> list[GeneratedChannel]:
        """Shared algorithm behind duplicate_multi_roaming_zone_channels()/
        duplicate_multi_scan_list_channels() - both manufacturer-specific fixups hit the
        exact same underlying problem: a device CSV format that references a flagged zone's
        own member channels directly (Hytera's RoamList.csv - one channel object, one "Roam
        List" value; AnyTone's Channel.CSV "Scan List" field - one channel row, one value)
        can't represent a single physical channel belonging to more than one such list at
        once, even though generate_zones()'s own multi-zone-membership pattern lets a channel
        legitimately end up a member of several `roaming_zone=True`/`scan_list=True` zones
        simultaneously (two overlapping geo-zones both flagged, or a geo-zone and an
        OV/Distrikt zone covering the same repeater, both flagged).

        `candidate_zones` is the caller's own already-flagged zone list (>= 2 zones needed
        for anything to ever collide - checked by the caller, not here). `get_members(zone)`
        returns that zone's own current "counts as a member here" channel list (an override
        list like roaming_channels/scan_channels when set, else a filtered `zone.channels`).
        `get_override(zone)` returns the zone's own override list object itself (not a copy)
        if it has one, else None - mutated in place alongside `zone.channels` so a duplicate
        replaces the original in both places at once.

        For each channel that turns out to be a member of >= 2 candidate zones, the FIRST
        zone it belongs to (stable - `candidate_zones`' own order) keeps the original
        GeneratedChannel object untouched, so any OTHER zone that also happens to reference it
        (e.g. a non-flagged country zone - the same multi-zone-membership pattern) is
        completely unaffected. Every ADDITIONAL flagged zone gets its own fresh copy
        (dataclasses.replace()), swapped into just that zone's own `channels` (and its own
        override list, if any) in place of the shared original - never touching any other
        zone's membership. Every copy starts out sharing the original's exact name; the
        caller runs _dedupe_channel_names() once, over the combined list, to assign each one
        its own disambiguating "-2"/"-3"/... suffix, the same mechanism every other
        channel-name collision in this codebase already goes through.

        Returns the list of newly-created copies (empty if nothing collided) - the caller
        decides what to do with them (dedupe + append to self.channels). Deliberately raises
        nothing itself if the extra copies push this codeplug over model.max_channels -
        cpgen._check_device_limits()'s own existing "total channels > model.max_channels"
        check, which already runs right after the manufacturer builder returns, catches that
        for free."""
        membership: dict[int, list[GeneratedZone]] = {}
        channel_by_id: dict[int, GeneratedChannel] = {}
        for zone in candidate_zones:
            for channel in get_members(zone):
                channel_by_id[id(channel)] = channel
                membership.setdefault(id(channel), []).append(zone)

        extra_channels: list[GeneratedChannel] = []
        for channel_id, zones in membership.items():
            if len(zones) < 2:
                continue
            original = channel_by_id[channel_id]
            for zone in zones[1:]:
                copy = replace(original)
                for index, existing in enumerate(zone.channels):
                    if existing is original:
                        zone.channels[index] = copy
                        break
                override = get_override(zone)
                if override is not None:
                    for index, existing in enumerate(override):
                        if existing is original:
                            override[index] = copy
                            break
                extra_channels.append(copy)
        return extra_channels

    def duplicate_multi_roaming_zone_channels(self, model) -> None:
        """Hytera-only fixup, called by hytera.Hytera.build_codeplug() right before it renders
        RoamList.csv: unlike AnyTone's own deduplicated-by-frequency RoamingChannel table,
        Hytera's RoamList.csv references a roaming-flagged zone's own regular member channels
        directly (see hytera.py's own module docstring and
        cpsprogrammer.build_roam_rows_from_zones()) - one Channels.csv row/one physical device
        channel can only ever carry a single "Roam List" value. Explicitly requested: "wenn
        bei hytera ein kanal in mehreren zonen mitglied ist, für die eine Roamingzone gebaut
        werden soll, dann leg für den Kanal Kopien an und füge Kopien des Kanals in die
        Roaminglists und die Zone ein, damit ein Kanal eindeutig einer Roamingzone zugeordnet
        werden kann." See _duplicate_shared_zone_channels() for the shared algorithm this and
        duplicate_multi_scan_list_channels() (AnyTone's own analogous "Scan List"-field fixup)
        both run."""
        roaming_zones = [zone for zone in self.zones if zone.roaming_zone]
        if len(roaming_zones) < 2:
            return  # a channel needs at least two roaming zones to ever collide
        extra_channels = self._duplicate_shared_zone_channels(
            roaming_zones,
            lambda zone: (
                zone.roaming_channels if zone.roaming_channels is not None
                else [c for c in zone.channels if is_roaming_channel(c)]
            ),
            lambda zone: zone.roaming_channels,
        )
        if not extra_channels:
            return
        _dedupe_channel_names(self.channels + extra_channels, model)
        self.channels.extend(extra_channels)

    def duplicate_multi_scan_list_channels(self, model) -> None:
        """AnyTone-only fixup, called by anytone.Anytone.build_codeplug() before
        build_channels() renders Channel.CSV: unlike Hytera's own CPSProgrammer-format
        ScanList.csv (which lists a scan list's members by name per row - see
        cpsprogrammer.scan_zones()), AnyTone's Channel.CSV has a single "Scan List" field per
        channel row (see anytone.build_scan_list_rows()/_resolve_channel_scan_lists()) - one
        physical channel can only ever carry one such value. Explicitly requested
        ("anytone-scanlists analog zum hytera bauen... kanäle duplizieren bei überlappung"),
        the same fix already shipped for Hytera's own RoamList.csv - see
        _duplicate_shared_zone_channels() for the shared algorithm and
        duplicate_multi_roaming_zone_channels() for that other case.

        Covers `self.zones` AND `self.extra_scan_lists` (the combined "license_free_scan_list"
        entry, which has no zone of its own in `self.zones` - see GeneratedZone.scan_list's
        own docstring) - the same zone universe anytone.build_scan_list_rows()/
        cpsprogrammer.scan_zones() both iterate, so nothing scan-list-eligible is missed."""
        scan_zones = [zone for zone in self.zones + self.extra_scan_lists if zone.scan_list]
        if len(scan_zones) < 2:
            return  # a channel needs at least two scan lists to ever collide
        extra_channels = self._duplicate_shared_zone_channels(
            scan_zones,
            lambda zone: zone.scan_members(),
            lambda zone: zone.scan_channels,
        )
        if not extra_channels:
            return
        _dedupe_channel_names(self.channels + extra_channels, model)
        self.channels.extend(extra_channels)

    def to_zip_bytes(self) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for filename, content in self.files.items():
                zip_file.writestr(filename, content)
        return buffer.getvalue()


BUSINESS_RADIO_CONTACT_NAME = "Betriebsfunk"


def default_contact(codeplug) -> tuple[int, str]:
    """The talkgroup every DMR channel without its own contact uses: the resolved
    `default_talkgroup`, else the shared fallback (DEFAULT_CONTACT_TALKGROUP_ID/_NAME)."""
    if codeplug.resolved_default_talkgroup is not None:
        return codeplug.resolved_default_talkgroup
    return DEFAULT_CONTACT_TALKGROUP_ID, f"{DEFAULT_CONTACT_TALKGROUP_ID}/{DEFAULT_CONTACT_TALKGROUP_NAME}"


def channel_contact(channel: GeneratedChannel, codeplug) -> tuple[int, str]:
    """The (id, "<id>/<name>") contact one DMR channel transmits to - its own, else the
    codeplug's default (every writer uses this)."""
    return channel.contact if channel.contact is not None else default_contact(codeplug)


def channel_timeslot(channel: GeneratedChannel, talkgroup_id: int) -> str:
    """"1"/"2": the channel's own timeslot, else _assign_timeslot()'s convention."""
    return str(channel.timeslot) if channel.timeslot in (1, 2) else _assign_timeslot(talkgroup_id)


def channel_contact_ids(zones: list[GeneratedZone]) -> list[int]:
    """Contact IDs that channels bring themselves (business radio, DMR calling), sorted - cpgen keeps room
    for them in the device's contact list before filling it with catalog talkgroups."""
    return sorted({c.contact[0] for zone in zones for c in zone.channels if c.contact is not None})


def attach_channel_contacts(codeplug) -> None:
    """Give every channel with its own contact ID the contact list's entry for that ID,
    adding one where the list has none - named as the channel names it (the DMR calling
    channel's "99/Simplex"), else BUSINESS_RADIO_CONTACT_NAME - so the channel's contact
    always exists in DMRTalkGroups.CSV/Contacts.csv."""
    by_id = {talkgroup_id: name for talkgroup_id, name in codeplug.resolved_talkgroups}
    own_names = {
        c.contact[0]: c.contact[1] for zone in codeplug.zones for c in zone.channels if c.contact and c.contact[1]
    }
    for contact_id in channel_contact_ids(codeplug.zones):
        if contact_id not in by_id:
            by_id[contact_id] = own_names.get(contact_id) or f"{contact_id}/{BUSINESS_RADIO_CONTACT_NAME}"
            codeplug.resolved_talkgroups.append((contact_id, by_id[contact_id]))
    for zone in codeplug.zones:
        for channel in zone.channels:
            if channel.contact is not None:
                channel.contact = (channel.contact[0], by_id[channel.contact[0]])


def _assign_timeslot(talkgroup_id: int) -> str:
    """"TS Override" for one talkgroup - "1" for a wide-reaching ID (worldwide/continental/
    national - BrandMeister's own DMR-ID numbering puts these at 1-3 digits: single-digit
    technical IDs like 8/Regional or 9/Local, 2-digit specials like 91/World or 92/Europe,
    3-digit MCC-based national codes like 262/Germany), "2" for anything narrower (4+ digit
    regional/state subdivisions, 5-digit TAC channels, 6-digit repeater-own IDs used as
    local TGs, and 7-digit private-call DMR IDs, which naturally fall under the same
    threshold).

    This is a documented convention, not an official BrandMeister rule - there isn't one.
    BrandMeister's own position is that timeslot is a per-repeater setting each sysop
    configures individually (published live via BrandMeister's own API as static
    per-repeater talkgroup/slot assignments), not a network-wide talkgroup property; several
    community sources even describe the opposite convention for some regions. This
    particular ≤3-digits-vs-4+-digits split was verified against a real, working codeplug's
    own Contacts.csv export (every single entry, both talkgroups and private calls, matched
    it with zero exceptions) rather than invented from the digit-count description alone.
    Freely overridable afterward in the CPS - this is only ever a starting point.

    Shared between opengd77.py's own Contacts.csv "TS Override" column and
    build_receive_group_lists() below (the "Brandmeister Pinned TS2" list)."""
    return "1" if len(str(talkgroup_id)) <= 3 else "2"


# Every receive-group/TG-list NAME (as opposed to MAX_RECEIVE_GROUP_LIST_MEMBERS below, which
# limits its own membership) is capped at 16 characters on-device, uniform across every
# manufacturer this project supports (explicitly requested) - same length as
# channel_name_max_length happens to be everywhere too, though tracked as its own constant
# since the two are conceptually unrelated fields.
MAX_RECEIVE_GROUP_LIST_NAME_LENGTH = 16


def _truncate_unique(names: list[str], max_length: int) -> list[str]:
    """Truncates each of `names` to `max_length` characters, appending a numeric
    disambiguating suffix ("2", "3", ...) to any that would otherwise collide with an
    earlier one in the list once truncated - same disambiguating-suffix idiom as
    _dedupe_channel_names()/anytone.build_roaming_channel_rows() elsewhere in this codebase,
    applied to a short, fixed list of names instead of mutating GeneratedChannel objects in
    place. Order-dependent: a later name that collides gets the suffix, never an earlier one
    already assigned its own plain truncation."""
    seen: dict[str, int] = {}
    result = []
    for name in names:
        truncated = name[:max_length]
        seen[truncated] = seen.get(truncated, 0) + 1
        occurrence = seen[truncated]
        if occurrence > 1:
            suffix = str(occurrence)
            truncated = truncated[: max(0, max_length - len(suffix))] + suffix
        result.append(truncated)
    return result


# Receive-group-list names build_receive_group_lists() below can produce - shared across
# every manufacturer module (anytone.py's ReceiveGroupCallList.CSV, opengd77.py's
# TG_Lists.csv) so a channel referencing one of these by name means the same thing
# everywhere. Order matches the fixed, non-config-dependent priority a radio operator would
# actually want them listed in - narrowest/most-specific reflex groups first, broadest last.
# "BrandMeister" abbreviated to "BM" (explicitly requested) - also has the side effect of
# making every one of these fit MAX_RECEIVE_GROUP_LIST_NAME_LENGTH (16) without truncation at
# all now ("BM Pinned TS2" is 13 chars), so the "Brandmeister Pinned"/"Brandmeister Pinned
# TS2" collision _truncate_unique() used to have to disambiguate with a "2" suffix
# ("Brandmeister Pi2") can no longer happen - _truncate_unique() is still run over these
# regardless, defensively, in case MAX_RECEIVE_GROUP_LIST_NAME_LENGTH ever shrinks again.
(
    RX_GROUP_REGIONAL, RX_GROUP_DMRPLUS, RX_GROUP_PINNED, RX_GROUP_PINNED_TS1, RX_GROUP_PINNED_TS2,
    RX_GROUP_MANUAL,
) = _truncate_unique(
    ["BM Regional", "DMR+", "BM Pinned", "BM Pinned TS1", "BM Pinned TS2", "BM manual"],
    MAX_RECEIVE_GROUP_LIST_NAME_LENGTH,
)
# The receive group of the DMR simplex channels: talkgroup 99 alone (owner: "Brauchen wir eine
# eigene empfangsgruppe für die simplex-verbindungen?" - "ja"). "BM Pinned" lacks 99, so a
# radio filtering by its receive group dropped every simplex call, and would only add network
# talkgroups nobody uses on a simplex frequency.
RX_GROUP_SIMPLEX = "Simplex"

# Every manufacturer this project supports caps a single receive-group/TG-list entry at 32
# members (AnyTone's own ReceiveGroupCallList.CSV, OpenGD77's TG_Lists.csv - see
# OpenGD77Model.max_contacts_per_tg_list) - explicitly requested as a uniform limit rather
# than tracked per-model, since every model this project has ever supported already agrees
# on it.
MAX_RECEIVE_GROUP_LIST_MEMBERS = 32


@dataclass(frozen=True)
class ReceiveGroupList:
    """One named receive-group/TG list - see build_receive_group_lists() below.

    members: (talkgroup_id, "<id>/<name>") pairs, same shape and same names as
    Codeplug.resolved_talkgroups, ascending by ID, capped at
    MAX_RECEIVE_GROUP_LIST_MEMBERS."""

    name: str
    members: list[tuple[int, str]]


def build_receive_group_lists(
    codeplug: Codeplug, max_members: int = MAX_RECEIVE_GROUP_LIST_MEMBERS
) -> list[ReceiveGroupList]:
    """Builds the fixed set of receive-group/TG lists every manufacturer module renders into
    its own CSV shape (anytone.build_receive_group_rows(), opengd77.build_tg_list_rows(),
    cpsprogrammer.build_rx_group_rows()) - explicitly requested rather than the single,
    network-agnostic "every pinned talkgroup" list this project used to build (OpenGD77's own
    former "Angepinnt" TG_Lists.csv entry). `max_members` defaults to
    MAX_RECEIVE_GROUP_LIST_MEMBERS (32, AnyTone/OpenGD77's own uniform real limit) - a caller
    with a different real per-list capacity (Hytera's own 64, via cpsprogrammer.py) passes its
    own value instead:

    - "BM Regional": just talkgroup 8 (BrandMeister's own Regional/Cluster TG).
    - "DMR+": talkgroups 8 and 9 - a fixed pair, not derived from this codeplug's own
      "talkgroups:" config at all, since DMR+ reflectors conventionally use both regardless
      of what a BrandMeister-oriented config happens to pin.
    - "BM Pinned": every one of Codeplug.pinned_talkgroup_ids (this codeplug's own
      "talkgroups:" config entries + the always-pinned 8/9 + every geo-zone's own live
      static-talkgroup reads) - the direct successor to the old "Angepinnt" list, but now
      exact (pinned_talkgroup_ids has no BrandMeister-catalog auto-fill tail mixed in the way
      slicing resolved_talkgroups[:32] used to risk when there were fewer than 32 pins).
    - "BM Pinned TS2": pinned_talkgroup_ids narrowed to whichever normally run on
      TS2 (_assign_timeslot() == "2" - 4+ digit regional/local/repeater-own IDs), unioned
      with EVERY manual_talkgroup_ids entry regardless of its own TS convention - a talkgroup
      the operator explicitly pinned by hand is assumed to want it reachable on TS2 (this
      codeplug's own channels' working slot - see anytone._digital_channel()/
      opengd77._digital_channel(), both always TS2) even if it would normally read as TS1.
      This is the list every digital channel's own receive-group reference actually points
      at (anytone.py's "Receive Group List"/opengd77.py's "TG List" columns).
    - "BM Pinned TS1": the exact structural mirror of "BM Pinned TS2" above, for TS1 -
      pinned_talkgroup_ids narrowed to _assign_timeslot() == "1" (<=3 digit worldwide/
      continental/national IDs), unioned with EVERY manual_talkgroup_ids entry the same
      unconditional way - explicitly requested as a like-for-like counterpart rather than a
      narrower "natural TS1 only" list, even though (unlike "BM Pinned TS2") no channel this
      project generates ever references it automatically - every digital channel's own
      receive-group column always points at "BM Pinned TS2" (both DMR channels this project
      builds run on TS2). This is purely an additional, manually selectable list, the same
      role "BM Regional"/"DMR+"/"BM manual" already have.
    - "BM manual": exactly Codeplug.manual_talkgroup_ids - this codeplug's own
      "talkgroups:" config entries alone, excluding the always-pinned 8/9 and any geo-zone
      static read.

    A list with no members at all is omitted entirely (e.g. "BM manual" for a
    codeplug with no "talkgroups:" config of its own) rather than emitted empty."""
    by_id = dict(codeplug.resolved_talkgroups)

    def resolve(ids: set[int] | list[int]) -> list[tuple[int, str]]:
        return [(tid, by_id[tid]) for tid in sorted(set(ids)) if tid in by_id][:max_members]

    ts1_pinned = {tid for tid in codeplug.pinned_talkgroup_ids if _assign_timeslot(tid) == "1"}
    ts2_pinned = {tid for tid in codeplug.pinned_talkgroup_ids if _assign_timeslot(tid) == "2"}
    candidates = [
        ReceiveGroupList(RX_GROUP_REGIONAL, resolve({8})),
        ReceiveGroupList(RX_GROUP_DMRPLUS, resolve({8, 9})),
        ReceiveGroupList(RX_GROUP_PINNED, resolve(codeplug.pinned_talkgroup_ids)),
        ReceiveGroupList(RX_GROUP_PINNED_TS1, resolve(ts1_pinned | codeplug.manual_talkgroup_ids)),
        ReceiveGroupList(RX_GROUP_PINNED_TS2, resolve(ts2_pinned | codeplug.manual_talkgroup_ids)),
        ReceiveGroupList(RX_GROUP_MANUAL, resolve(codeplug.manual_talkgroup_ids)),
    ]
    if any(is_simplex_talkgroup_channel(channel, codeplug) for channel in codeplug.channels):
        candidates.append(ReceiveGroupList(RX_GROUP_SIMPLEX, resolve({SIMPLEX_TALKGROUP_ID})))
    return [group for group in candidates if group.members]


def is_simplex_talkgroup_channel(channel: GeneratedChannel, codeplug) -> bool:
    """A DMR simplex channel on talkgroup 99: the DMR calling channel, and a manual DMR
    channel without a network whose contact is 99 (`default_talkgroup: 99`). Business radio
    has its own contacts and is never one."""
    repeater = channel.repeater
    return (
        channel.mode == "DMR" and not channel.business_radio and not channel.network
        and repeater.rx_frequency == repeater.tx_frequency
        and channel_contact(channel, codeplug)[0] == SIMPLEX_TALKGROUP_ID
    )


def receive_group_chooser(
    codeplug, none_name: str, max_members: int = MAX_RECEIVE_GROUP_LIST_MEMBERS,
) -> Callable[[GeneratedChannel], str]:
    """The receive group each digital channel references (AnyTone "Receive Group List",
    OpenGD77 "TG List", CPSProgrammer "rxgroup2"): RX_GROUP_SIMPLEX for a simplex channel on
    talkgroup 99, else RX_GROUP_PINNED (every pinned talkgroup, regardless of timeslot). Only a
    list build_receive_group_lists() really built is named, never a missing row;
    `receive_group_list_enabled` off, or no such list, gives `none_name` (the format's "no
    list"), so the channel receives only its own contact."""
    names = {group.name for group in build_receive_group_lists(codeplug, max_members)}
    enabled = codeplug.receive_group_list_enabled
    default = RX_GROUP_PINNED if enabled and RX_GROUP_PINNED in names else none_name
    simplex = RX_GROUP_SIMPLEX if enabled and RX_GROUP_SIMPLEX in names else default

    def choose(channel: GeneratedChannel) -> str:
        return simplex if is_simplex_talkgroup_channel(channel, codeplug) else default

    return choose


# Maps Codeplug.manufacturer to the module providing its channel_name(repeater, mode, model)
# function. Imported lazily (inside _channel_name_builder) since anytone.py/opengd77.py both
# import from this module - importing them here at module load time would be circular.
_MANUFACTURER_MODULES = {"Anytone": "anytone", "OpenGD77": "opengd77", "Hytera": "hytera", "VGC": "vgc",
                         "RadioFoundry": "radiofoundry"}


def _channel_name_builder(manufacturer: str):
    module_name = _MANUFACTURER_MODULES.get(manufacturer)
    if module_name is None:
        return None
    import importlib

    return importlib.import_module(module_name).channel_name


def _filter_repeaters(
    repeaters: list[Repeater],
    countries: list[str] | None,
    bands: list[str] | None,
    modes: list[str] | None,
    networks: list[str] | None,
) -> list[Repeater]:
    # Accept each country either as its full name, ISO 3166-1 alpha-2 code, or
    # amateur-radio prefix - see repeaters.normalize_country().
    normalized_countries = {normalize_country(country) for country in countries} if countries else None
    result = []
    for repeater in repeaters:
        if normalized_countries and repeater.country not in normalized_countries:
            continue
        if bands and repeater.band not in bands:
            continue
        if modes and not (repeater.modes & set(modes)):
            continue
        if networks and not (repeater.networks & set(networks)):
            continue
        result.append(repeater)
    return result


def _build_channels(
    repeaters: list[Repeater], modes_filter: list[str] | None, name_builder, model,
    plan: "bandplan_module.Bandplan | None" = None,
) -> list[GeneratedChannel]:
    """One channel per (repeater, mode); if the repeater is part of one or more networks
    for that mode (per repeaters.NETWORK_MODES), one channel per such network instead of
    a single mode-only channel - so a repeater on several networks gets several channels.
    The one exception: an FM repeater (same frequency) on SEVERAL of its own link-node
    networks (EchoLink/IRLP/AllStar) gets a single combined channel instead - unlike
    DMR's own networks (BrandMeister/DMR+/...), which normally differ in color code/talkgroup
    structure and so still need their own channel each, FM's link-node networks are all the
    same plain analog channel underneath, just bridged to a different backend - explicitly
    requested: "wenn ein FM relais in mehreren Netzen mitglied ist, dann nur einen Kanal
    erzeugen und die Netze abkürzen und ohne trennzeichen verketten, so dass sie in den
    Kanalnamen passen" (see FM_NETWORK_ABBREVIATIONS/_combined_fm_network_label() below) -
    concatenated in a fixed order (EchoLink, AllStar, IRLP), not alphabetically - see
    repeaters._fm_network_sort_key().
    A mode is only used if both the caller's own filter (if any) and the device itself
    (model.modes) support it - the device is a hard limit even with no filter configured,
    since generating e.g. a C4FM channel for an FM/DMR-only radio is never useful - so a
    WIRES-X repeater (a C4FM network, DECISIONS #620) gets no channel on such a radio
    unless it has FM too, and that FM channel carries no WIRES-X label. A repeater whose
    band the device's own RF hardware doesn't cover at all (model.bands, e.g. a 2m/70cm-only
    handheld and a 23cm repeater) is skipped entirely, regardless of any mode/network filter
    - a frequency outside the device's actual RF range isn't just unhelpful like an
    unsupported mode, it can make a real CPS reject the whole import."""
    device_modes = set(model.modes)
    # No opt-in modes any more (DECISIONS #603): RadioFoundry's C4FM once had to be named in
    # the filter because it pushed full DOK zones into a refusal; those are cut now.
    allowed_modes = (set(modes_filter) & device_modes) if modes_filter else device_modes
    channels = []
    for repeater in repeaters:
        if not repeater_supported_by_model(model, repeater):
            continue
        # Safety net: a transmit-capable channel must never keep a TX frequency outside the
        # real amateur band of the codeplug's own band plan (`plan`, see bandplan.py - the
        # operator's country, not repeaters.BANDS' own broad labeling range). This should already be
        # unreachable in practice (repeaters.fix_offset_sign() corrects the one known cause,
        # a reversed offset sign) - a bug that gets a repeater here anyway is an internal data
        # error, not something to hard-refuse generation over, so it's fixed forward instead:
        # warn visibly and force the channel to RX-only (GeneratedChannel.listen_only, the
        # same flag every manufacturer module already renders as "PTT Prohibit"/"Rx Only"/
        # Channels_ListenOnly.csv). Checked once per repeater, not per mode/network below, so
        # a multi-network repeater doesn't warn several times for the same frequency.
        # Deliberately NOT band=repeater.band here - repeater.band is derived from the RX
        # frequency (repeaters._band_for()), and a genuine cross-band repeater (RX on one
        # amateur band, TX on another - confirmed live: several real French repeaters do
        # this) has a legitimate TX frequency that simply isn't in the SAME band as RX. Let
        # in_amateur_band() auto-detect the TX frequency's own band instead, so
        # only a TX frequency outside EVERY known amateur band actually flags.
        plan = plan or bandplan_module.default()
        out_of_band = not plan.in_amateur_band(
            repeater.tx_frequency, bandwidth_khz=channel_bandwidth_khz(repeater),
        )
        if not out_of_band and not transmit_supported_by_model(model, repeater.tx_frequency):
            # Owner: band limits on the radio - the radio refuses TX outside its board's
            # ranges anyway; an RX-only channel says so instead of failing at the PTT.
            warnings.warn(
                f"{repeater.callsign!r}: TX frequency {repeater.tx_frequency:.4f} MHz is "
                f"outside the transmit ranges of {getattr(model, 'name', 'the radio')}; "
                f"setting this channel to RX-only."
            )
            out_of_band = True
        elif out_of_band:
            warnings.warn(
                f"{repeater.callsign!r}: TX frequency {repeater.tx_frequency:.4f} MHz is "
                f"outside every amateur band of the band plan ({plan.description}); "
                f"setting this channel to RX-only."
            )
        for mode in sorted(repeater.modes):
            if mode not in allowed_modes:
                continue
            mode_networks = sorted(
                n
                for n in repeater.networks
                if NETWORK_MODES.get(n) == mode
            )
            if mode == "FM" and len(mode_networks) > 1:
                # Fixed order, not alphabetical - explicitly requested: "wenn FM netzwerk im
                # kanalbnamen zusammengefasst werden, dann sortierung immer echolink,
                # allstar, irlp". Applied to the "+"-joined GeneratedChannel.network below
                # too, not just the label itself - the same readability reasoning applies to
                # both, and the request didn't call for two different orderings.
                mode_networks = sorted(mode_networks, key=_fm_network_sort_key)
                label = _combined_fm_network_label(mode_networks)
                name = name_builder(repeater, mode, label, model)
                channels.append(GeneratedChannel(
                    name=name, repeater=repeater, mode=mode, network="+".join(mode_networks),
                    wide_band=repeater.wide_band, listen_only=out_of_band,
                ))
            elif mode_networks:
                for network in mode_networks:
                    name = name_builder(repeater, mode, network, model)
                    channels.append(GeneratedChannel(
                        name=name, repeater=repeater, mode=mode, network=network,
                        wide_band=repeater.wide_band, listen_only=out_of_band,
                    ))
            else:
                name = name_builder(repeater, mode, None, model)
                channels.append(GeneratedChannel(
                    name=name, repeater=repeater, mode=mode, wide_band=repeater.wide_band,
                    listen_only=out_of_band,
                ))
    return _merge_identical_dmr_networks(_prefer_networked_dmr_channels(channels), name_builder, model)


def _merge_identical_dmr_networks(channels: list[GeneratedChannel], name_builder, model) -> list[GeneratedChannel]:
    """One channel for a DMR repeater (same callsign, RX/TX and color code) listed on
    several networks - owner: "Mehrere Kanäle für gleiches Relais, aber unterschiedliches
    Netz bei gleicher Modulation" (DB0FHC-70BM and DB0FHC-70DMR+ were the same channel on the
    radio: no backend picks contact, timeslot or talkgroup list by network). The name lists
    every network ("DB0FHC-70BMDMR+"); `network` stays the first (BrandMeister first), so
    roaming and AnyTone's digital APRS keep working. A different color code means a really
    different channel and is kept."""
    groups: dict[tuple, list[GeneratedChannel]] = {}
    for channel in channels:
        if channel.mode == "DMR" and channel.network:
            repeater = channel.repeater
            key = (repeater.callsign, repeater.rx_frequency, repeater.tx_frequency, repeater.color_code)
            groups.setdefault(key, []).append(channel)
    replaced: dict[int, GeneratedChannel | None] = {}
    for group in groups.values():
        networks = sorted({c.network for c in group if c.network}, key=lambda n: (n != ROAMING_NETWORK, n))
        if len(networks) < 2:
            continue
        keep = next(c for c in group if c.network == networks[0])
        label = "".join(CHANNEL_LABEL_ABBREVIATIONS.get(n, n) for n in networks)
        keep.name = name_builder(keep.repeater, keep.mode, label, model)
        for channel in group:
            replaced[id(channel)] = keep if channel is keep else None
    if not replaced:
        return channels
    return [c for c in channels if replaced.get(id(c), c) is not None]


def _prefer_networked_dmr_channels(channels: list[GeneratedChannel]) -> list[GeneratedChannel]:
    """Drops a plain, network-less "DMR" channel for a repeater that ALSO produced a real
    networked one (BrandMeister, DMR+, ...) at the exact same site - explicitly requested:
    "DMR und Brandmeister -> Brandmeister, DMR und DMR+ -> DMR+, etc." Per repeater/mode,
    _build_channels() itself only ever produces EITHER networked channels (>=1, one per
    network) OR a single network-less one, never both (see its own docstring) - so this
    situation can only arise from two DIFFERENT Repeater objects (same site: same callsign
    and rx/tx frequency pair) that a merge across data sources (RepeaterBook/radioid.net/
    BrandMeister/RepeaterMap.de) left un-unified - one source knows this repeater's network
    membership, another doesn't, and both survived as separate objects. Two channels on
    genuinely DIFFERENT real networks (e.g. BrandMeister and DMR+ both matched) are both
    kept regardless of this function - it only ever removes the network-LESS one, never
    picks between two real, different networks."""
    by_site: dict[tuple[str, float, float], list[GeneratedChannel]] = {}
    for channel in channels:
        if channel.mode != "DMR":
            continue
        key = (channel.repeater.callsign, channel.repeater.rx_frequency, channel.repeater.tx_frequency)
        by_site.setdefault(key, []).append(channel)
    drop_ids = {
        id(channel)
        for group in by_site.values()
        if len(group) > 1 and any(c.network for c in group)
        for channel in group
        if not channel.network
    }
    if not drop_ids:
        return channels
    return [c for c in channels if id(c) not in drop_ids]


def _combined_fm_network_label(networks: list[str]) -> str:
    """Abbreviate and concatenate (no separator) more than one FM link-node network onto a
    single channel - see _build_channels()' own docstring. `networks` is already ordered
    (by repeaters._fm_network_sort_key(), a fixed EchoLink/AllStar/IRLP order, not
    alphabetically - explicitly requested), so the result is both stable regardless of
    Repeater.networks' own (unordered) set iteration AND consistent across every repeater
    with the same network combination."""
    return "".join(FM_NETWORK_ABBREVIATIONS.get(network, network) for network in networks)


# Whether the radio's EU declaration of conformity covers business radio (Betriebsfunk,
# German nömL): the land-mobile standards VVnömL 1.1.9 assumes (ETSI EN 300 113/-086/-219/
# -296/-341/-390/-471, EN 301 166) for the radio as sold, with its own firmware.
BUSINESS_RADIO_DECLARED = "declared"
BUSINESS_RADIO_NOT_DECLARED = "not_declared"
BUSINESS_RADIO_UNKNOWN = "unknown"


def business_radio_conformity(model) -> str:
    """BUSINESS_RADIO_* for the radio; UNKNOWN when the model declares nothing.

    Research of 2026-12-25 (DECISIONS #618): every AnyTone EU manual restricts TX to
    licensed amateurs (EU TX 144-146/430-440 MHz), even where its DoC lists EN 300 113;
    no DoC covers third-party firmware (OpenGD77, RadioFoundry; Commission RED guide 2026,
    1.5 and 2.1). No model-specific DoC was found for the VR-N76 - it stays UNKNOWN until
    one is. The Hytera PD series is DECLARED by owner decision (DECISIONS #619), the only
    radio marked so without its own DoC."""
    return getattr(model, "business_radio_conformity", BUSINESS_RADIO_UNKNOWN)


def transmit_supported_by_model(model, tx_frequency: float) -> bool:
    """Whether the radio transmits on `tx_frequency`: inside one of its declared
    `tx_ranges_mhz` (a capability only RadioFoundry boards declare so far), True when
    none are declared."""
    ranges = getattr(model, "tx_ranges_mhz", ())
    return not ranges or any(low <= tx_frequency <= high for low, high in ranges)


def repeater_supported_by_model(model, repeater: Repeater) -> bool:
    """Whether a repeater is inside the target radio's declared RF capabilities."""
    device_bands = set(getattr(model, "bands", ())) or None
    return (
        (not device_bands or repeater.band in device_bands)
        and _frequencies_supported(model, repeater.rx_frequency, repeater.tx_frequency)
    )


def _frequencies_supported(model, rx_frequency: float, tx_frequency: float) -> bool:
    """Whether both frequencies fit an explicitly known hardware receive/transmit range.

    Most models do not declare one, so their established band-only behavior is unchanged.
    Hytera UHF models do because a real CPS export provides the exact 400--470 MHz range;
    checking the numbers as well as a source's band label prevents one bad/mislabeled row
    from making Hytera CPS reject the entire native channel import.
    """
    ranges = getattr(model, "frequency_ranges_mhz", ())
    if not ranges:
        return True
    return all(any(low <= frequency <= high for low, high in ranges) for frequency in (rx_frequency, tx_frequency))


def _build_zones(
    channels: list[GeneratedChannel],
    split_zones_by: str | None,
    model,
    max_channels_per_zone: int | None = None,
    min_channels_to_split: int = 0,
) -> list[GeneratedZone]:
    zones: list[GeneratedZone] = []
    for country, country_channels in _group_by_country(channels).items():
        for group_key, group_channels in _group_for_split(country_channels, split_zones_by).items():
            zones.extend(
                _pack_zone_group(country, group_key, group_channels, model, max_channels_per_zone, min_channels_to_split)
            )
    return zones


def _check_limits(model, channels: list[GeneratedChannel], zones: list[GeneratedZone]) -> None:
    # No max_channels warning here - cpgen.py's own country-dropping retry loop expects to
    # go over the limit on every intermediate attempt but the last, and already reports the
    # final "countries in/out" outcome itself; a warning on every one of those attempts was
    # just noise. anytone.py's/opengd77.py's own build_codeplug() still warns once, after
    # that loop has settled, if the device is genuinely too small even with zero countries.
    # Same for the zone count: the loop drops countries for it too, and
    # cpgen._check_device_limits() refuses a final count still over the limit.
    for zone in zones:
        if len(zone.channels) > model.max_channels_per_zone:
            warnings.warn(
                f"Zone {zone.name!r} has {len(zone.channels)} channels, exceeding {model.name}'s "
                f"limit of {model.max_channels_per_zone} per zone."
            )


def _group_by_country(channels: list[GeneratedChannel]) -> dict[str, list[GeneratedChannel]]:
    buckets: dict[str, list[GeneratedChannel]] = {}
    for channel in channels:
        buckets.setdefault(channel.repeater.country or "Unknown", []).append(channel)
    return dict(sorted(buckets.items()))


def _group_for_split(
    channels: list[GeneratedChannel], split_zones_by: str | None
) -> dict[str, list[GeneratedChannel]]:
    if split_zones_by is None:
        return {"": channels}
    if split_zones_by == "mode":
        buckets: dict[str, list[GeneratedChannel]] = {}
        for channel in channels:
            buckets.setdefault(channel.mode, []).append(channel)
        return dict(sorted(buckets.items()))
    if split_zones_by == "network":
        buckets = {}
        for channel in channels:
            buckets.setdefault(channel.network or "Unknown", []).append(channel)
        return dict(sorted(buckets.items()))
    raise CodeplugError(f"Unknown split_zones_by {split_zones_by!r}. Use None, 'mode' or 'network'.")


def _callsign_prefix(callsign: str, extra: int = 0) -> str:
    """The callsign's grouping prefix - normally _CALLSIGN_PREFIX_RE's own match (e.g. "F1Z"
    for a 1-letter national prefix like France's "F", "DB0A" for a 2-letter one like
    Germany's "DB"). `extra` > 0 takes that many further characters, for _prefix_runs()' own
    use when a same-prefix run at the default depth is too big to ever fit in one zone."""
    callsign = callsign or ""
    match = _CALLSIGN_PREFIX_RE.match(callsign)
    base = match.group(0) if match else ""
    return callsign[: len(base) + extra] if extra > 0 else base


def _pack_channels_into_chunks(
    channels: list[GeneratedChannel],
    model,
    label: str,
    max_channels_per_zone: int | None = None,
    min_channels_to_split: int = 0,
) -> list[list[GeneratedChannel]]:
    """Sort by callsign prefix and group into same-prefix runs, then pack whole runs into
    chunks (one future zone each) - a prefix never ends up split across two zones, so the
    prefix ranges shown in adjacent zone names never overlap. A run bigger than the
    device's own max_channels_per_zone is regrouped one callsign character deeper (see
    _prefix_runs()) - e.g. France's dense "F1Z" range splits into "F1ZA"/"F1ZB"/... - so an
    oversized chunk only happens when even that finest-possible grouping can't shrink it any
    further. The per-zone cap starts at whatever size balances the zone count against the
    resulting zone size (num_zones ~= sqrt(channel_count), capped by
    model.max_channels_per_zone/`max_channels_per_zone`) - packing at that cap can still
    need more zones than that ideal count, since a same-prefix run can't be split to hit it
    exactly. A group with at most `min_channels_to_split` channels skips that balancing and
    always stays a single chunk instead (still subject to the device's own cap, same as any
    other chunk). If balancing pushes the zone count past the device's max_zones while zones
    still have headroom below the cap, the cap is raised (with a warning) until it fits or
    the device's own max_channels_per_zone is reached.

    Shared by _pack_zone_group() (country/prefix zones) and _zones_from_groups() (a per-OV
    or per-Distrikt Voronoi zone, once it's too big for a single zone) so both get this
    exact same behavior from one place - `label` only names the group in the warnings' own
    text, callers build their own zone names (_zone_name() for a country/prefix zone, a
    DOK-/Distrikt-range name for an OV/Distrikt zone) separately from the returned chunks."""
    ordered = sorted(channels, key=lambda c: (_callsign_prefix(c.repeater.callsign), c.repeater.callsign))
    device_cap = max(1, model.max_channels_per_zone)
    cap = device_cap if max_channels_per_zone is None else max(1, min(device_cap, max_channels_per_zone))

    runs = _prefix_runs(ordered, device_cap)
    target_zones = _balanced_zone_count(len(ordered), cap, min_channels_to_split)
    effective_cap = min(cap, max(1, math.ceil(len(ordered) / target_zones))) if ordered else cap
    chunks = _pack_runs(runs, effective_cap)

    if len(chunks) > model.max_zones and effective_cap < device_cap:
        original_cap = effective_cap
        while len(chunks) > model.max_zones and effective_cap < device_cap:
            effective_cap += 1
            chunks = _pack_runs(runs, effective_cap)
        warnings.warn(
            f"{label!r} needed more than {model.max_zones} zones at {original_cap} channels/zone; "
            f"raised the per-zone cap to {effective_cap} to fit, without splitting any callsign prefix."
        )

    oversized = [chunk for chunk in chunks if len(chunk) > effective_cap]
    if oversized:
        details = ", ".join(f"{_callsign_prefix(chunk[0].repeater.callsign)!r} ({len(chunk)})" for chunk in oversized)
        warnings.warn(
            f"{label!r}: kept whole rather than split across zones, these callsign prefixes alone "
            f"exceed the {effective_cap}-channel zone cap: {details}."
        )

    return chunks


def _pack_zone_group(
    country: str,
    group_key: str,
    channels: list[GeneratedChannel],
    model,
    max_channels_per_zone: int | None = None,
    min_channels_to_split: int = 0,
) -> list[GeneratedZone]:
    """One GeneratedZone per chunk from _pack_channels_into_chunks() - see its own
    docstring for the actual packing behavior."""
    label = " ".join(part for part in (country, group_key) if part)
    chunks = _pack_channels_into_chunks(channels, model, label, max_channels_per_zone, min_channels_to_split)
    zones = []
    for chunk in chunks:
        zones.append(GeneratedZone(name=_zone_name(country, group_key, chunk, model), channels=chunk))
    return zones


def _balanced_zone_count(total: int, cap: int, min_channels_to_split: int = 0) -> int:
    if total <= 0:
        return 1
    if total <= min_channels_to_split:
        # Below the configured floor, always stay a single zone rather than balancing zone
        # count against size - _pack_zone_group()'s own cap-escalation logic still splits
        # it anyway if that single zone would exceed the device's own max_channels_per_zone.
        return 1
    num_zones = max(1, math.ceil(math.sqrt(total)))
    if math.ceil(total / num_zones) > cap:
        num_zones = math.ceil(total / cap)
    return num_zones


def _prefix_runs(ordered: list[GeneratedChannel], cap: int) -> list[list[GeneratedChannel]]:
    """Split a callsign-prefix-sorted channel list into consecutive same-prefix runs, each
    treated as an unsplittable unit by _pack_runs(). A run bigger than `cap` at the default
    prefix depth (e.g. France's dense "F1Z" range, one letter shorter than a typical German
    prefix and so covering far more repeaters) is retried one callsign character deeper,
    recursively - "F1Z" becomes "F1ZA"/"F1ZB"/... - as long as that still splits it further.
    A run that can't be split any further (every member already shares its full callsign)
    is kept as one oversized run regardless of `cap` - _pack_zone_group() warns about those.
    `cap` should be the device's own max_channels_per_zone, not a smaller balanced/effective
    cap - a run merely bigger than the latter is fine, the normal packing/escalation in
    _pack_zone_group() already handles it without needing a deeper prefix."""
    return _prefix_runs_at_depth(ordered, cap, extra=0)


def _prefix_runs_at_depth(ordered: list[GeneratedChannel], cap: int, extra: int) -> list[list[GeneratedChannel]]:
    runs: list[list[GeneratedChannel]] = []
    current_prefix = None
    for channel in ordered:
        prefix = _callsign_prefix(channel.repeater.callsign, extra=extra)
        if runs and prefix == current_prefix:
            runs[-1].append(channel)
        else:
            runs.append([channel])
        current_prefix = prefix

    result: list[list[GeneratedChannel]] = []
    for run in runs:
        if len(run) <= cap:
            result.append(run)
            continue
        can_go_deeper = any(
            len(_callsign_prefix(channel.repeater.callsign, extra=extra)) < len(channel.repeater.callsign or "")
            for channel in run
        )
        if not can_go_deeper:
            result.append(run)
            continue
        result.extend(_prefix_runs_at_depth(run, cap, extra + 1))
    return result


def _pack_runs(runs: list[list[GeneratedChannel]], cap: int) -> list[list[GeneratedChannel]]:
    """Greedily pack whole prefix-runs into zones of at most `cap` channels each - a run is
    never split, so a lone run bigger than `cap` becomes its own oversized zone."""
    chunks: list[list[GeneratedChannel]] = []
    current: list[GeneratedChannel] = []
    for run in runs:
        if current and len(current) + len(run) > cap:
            chunks.append(current)
            current = []
        current.extend(run)
    if current:
        chunks.append(current)
    return chunks


def _dedupe_zone_names(zones: list[GeneratedZone], model) -> None:
    """Truncation to the device's name length can make distinct zones collide - append a
    disambiguating suffix ("-2", "-3", ...) to every repeat of a name after the first."""
    _dedupe_names(zones, model)


def _dedupe_names(items: list, model) -> None:
    """Shared by _dedupe_zone_names()/_dedupe_channel_names(): every repeat of a name (after
    the first) gets the smallest "-N" suffix (N >= 2) that collides with NO name in the list.
    Checking against all names matters: a repeat may be a second dedupe pass over a list that
    already holds an earlier "X-2" (a plain per-name occurrence counter then produced a second
    "X-2", i.e. duplicates again)."""
    used = {item.name for item in items}
    seen: set[str] = set()
    for item in items:
        if item.name not in seen:
            seen.add(item.name)
            continue
        base = item.name
        number = 2
        while True:
            suffix = f"-{number}"
            candidate = base[: max(0, model.channel_name_max_length - len(suffix))] + suffix
            if candidate not in used:
                break
            number += 1
        item.name = candidate
        used.add(candidate)
        seen.add(candidate)


def _rename_manual_name_conflicts(channels: list[GeneratedChannel], model) -> None:
    """A channel only from "manual_channels:" whose name a channel from the sources already
    has gets MANUAL_CHANNEL_NAME_MARKER in front (cut to the device's length), and the
    conflict is logged - the plain disambiguating suffix of _dedupe_channel_names() would not
    show which of the two is the user's own."""
    def manual_only(channel: GeneratedChannel) -> bool:
        return set(channel.repeater.sources) == {"manual"}

    taken = {channel.name for channel in channels if not manual_only(channel)}
    for channel in channels:
        if not manual_only(channel) or channel.name not in taken:
            continue
        renamed = sanitize_channel_name(
            MANUAL_CHANNEL_NAME_MARKER + channel.name, model.channel_name_allowed_chars,
            model.channel_name_max_length,
        )
        log_levels.log(
            f"Manual channel {channel.name!r} has the name of a channel from the repeater "
            f"sources - renamed to {renamed!r}.",
            level="WARNING",
        )
        channel.name = renamed


def _dedupe_channel_names(channels: list[GeneratedChannel], model) -> None:
    """Two different repeaters can end up with the exact same channel_name() - not just from
    truncation, but from genuinely sharing callsign+band+mode(+network) in the source data
    (e.g. two distinct physical repeaters registered under one callsign). Since DMRZone.CSV/
    ScanList.CSV/RoamingChannel.CSV all reference channels purely by name, an unresolved
    duplicate leaves that reference ambiguous - observed as AnyTone CPS's own "subscript out
    of range" runtime error when importing DMRZone.CSV. Same disambiguating-suffix fix as
    _dedupe_zone_names(), applied to channels instead."""
    _dedupe_names(channels, model)


def _zone_name(country: str, group_key: str, chunk: list[GeneratedChannel], model) -> str:
    first_prefix = _callsign_prefix(chunk[0].repeater.callsign)
    last_prefix = _callsign_prefix(chunk[-1].repeater.callsign)
    prefix_range = first_prefix if first_prefix == last_prefix else f"{first_prefix}-{last_prefix}"
    label = country_prefix(country)
    name = COUNTRY_ZONE_NAME_MARKER + " ".join(part for part in (label, group_key, prefix_range) if part)
    # Zone names share the channel-name length/character limits - the docs give no separate figure.
    return sanitize_zone_name(name, model)


# --- Geo-zones: convex hull of circle(s) around given points, see GeoZoneSpec/module docstring ---

_KM_PER_DEGREE_LAT = 111.32  # equirectangular approximation - fine at the regional scale geo-zones target
_CIRCLE_SAMPLES = 24  # boundary points approximating each circle, for the convex-hull computation


def contact_list(codeplug: "Codeplug") -> list[tuple[int, str, bool]]:
    """(ID, name, private call) of every entry of a radio's one contact list, in its order: the
    service contacts (echo test 9990), the talkgroups, the other private contacts. Behind the
    talkgroups the owner no longer found 9990: entry 961 of 10000 on the AT-D890UV."""
    private = [(dmr_id, name, True) for name, dmr_id in codeplug.resolved_contacts]
    return [
        *(entry for entry in private if is_service_contact(entry[0])),
        *((talkgroup_id, name, False) for talkgroup_id, name in codeplug.resolved_talkgroups),
        *(entry for entry in private if not is_service_contact(entry[0])),
    ]


def model_has_dmr(model) -> bool:
    """Whether the device does DMR - a model without a `modes` attribute is treated as DMR
    (every DMR family predates the attribute; FM-only models such as the VR-N76 declare it)."""
    return "DMR" in getattr(model, "modes", {"DMR"})


# radius_km of a fixed station's zone: far beyond what a VHF/UHF station normally reaches, so
# that the device's channels per zone end the zone and not the radius, even where repeaters
# are sparse.
FIXED_STATION_RADIUS_KM = 300.0
# Without country borders: a foreign repeater this close means the station may stand in either
# country.
FIXED_STATION_BORDER_KM = 30.0


def is_fixed_station_entry(entry: dict[str, Any]) -> bool:
    """GeoZoneSpec.fixed_station of a raw entry: only a single point is one place."""
    return bool(entry.get("fixed_station", False)) and len(entry.get("points") or []) == 1


def enabled_geo_zone_entries(zone_filters: dict[str, Any]) -> list[dict[str, Any]]:
    """The geo-zone entries that are switched on. Owner: a GD-88 with every geo-zone off still
    showed them all in the map and the zone list - the map payload read every entry while
    the build skipped the disabled ones. Every consumer outside the editor goes through here."""
    return [entry for entry in zone_filters.get("geo_zones") or [] if entry.get("enabled", True)]


def _parse_geo_zone(
    entry: dict[str, Any],
    roaming_zone_names: frozenset[str] = frozenset(),
    gps_roaming_zone_names: frozenset[str] = frozenset(),
    scan_zone_names: frozenset[str] = frozenset(),
) -> GeoZoneSpec:
    """`roaming_zone_names` (default empty - every existing caller before this parameter
    existed effectively passed this) is the resolved, deep-merged "zones: roaming_zone_names"
    list (see Codeplug.generate_zones()'s own docstring) - a zone becomes roaming_zone=True
    (DMR roaming) either because ITS OWN name is in there, OR because its raw entry still
    carries the older inline "roaming_zone": true (kept for backward compatibility with an
    already-saved config; config_gui.py's own editor no longer writes it - see
    RoamingZonesEditor). `gps_roaming_zone_names` is the same idea for the entirely separate
    "zones: gps_roaming_zone_names" list (GPS Roaming - see GeneratedZone.gps_roaming_zone's
    own docstring on the distinction) - no legacy inline flag exists for this one, since GPS
    Roaming for geo-zones didn't exist before this second list was introduced. `scan_zone_names`
    is the same idea again for "zones: scan_zone_names" (Hytera-only "Scanlist aktivieren" -
    see GeoZoneSpec.scan_zone's own docstring) - also no legacy inline flag."""
    try:
        name = str(entry["name"])
        mode = str(entry["mode"])
        radius_km = float(entry["radius_km"])
        points = [(float(point[0]), float(point[1])) for point in entry["points"]]
        roaming_zone = bool(entry.get("roaming_zone", False)) or name in roaming_zone_names
        gps_roaming_zone = name in gps_roaming_zone_names
        scan_zone = name in scan_zone_names
        read_static_talkgroups = bool(entry.get("read_static_talkgroups", False))
        collect_heard_contacts = bool(entry.get("collect_heard_contacts", False))
        fixed_station = is_fixed_station_entry(entry)
        sort_by_distance = bool(entry.get("sort_by_distance", False)) or fixed_station
        split_by_country = bool(entry.get("split_by_country", False))
        # One place lies in one country.
        final_country_split = bool(entry.get("final_country_split", False)) and not fixed_station
        bands = [str(band) for band in entry.get("bands") or []]
        modes_filter = [str(mode_name) for mode_name in entry.get("modes") or []]
        networks = [str(network) for network in entry.get("networks") or []]
        enabled = bool(entry.get("enabled", True))
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise CodeplugError(f"Invalid geo_zones entry {entry!r}: {exc}") from exc
    if mode not in ("waypoints", "area"):
        raise CodeplugError(f"geo_zones entry {name!r} has mode {mode!r}; use 'waypoints' or 'area'.")
    if not points:
        raise CodeplugError(f"geo_zones entry {name!r} needs at least one point.")
    # A single point is always just its own circle, regardless of mode - see
    # _repeaters_in_geo_zone() - so "waypoints" only actually needs >= 2 points once
    # there's more than one to draw a leg between.
    return GeoZoneSpec(
        name=name,
        mode=mode,
        radius_km=radius_km,
        points=points,
        roaming_zone=roaming_zone,
        gps_roaming_zone=gps_roaming_zone,
        scan_zone=scan_zone,
        read_static_talkgroups=read_static_talkgroups,
        collect_heard_contacts=collect_heard_contacts,
        sort_by_distance=sort_by_distance,
        fixed_station=fixed_station,
        station_country=entry.get("station_country") if fixed_station else None,
        split_by_country=split_by_country,
        final_country_split=final_country_split,
        bands=bands,
        modes=modes_filter,
        networks=networks,
        enabled=enabled,
    )


_EARTH_RADIUS_KM = 6371.0088


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points, for _build_dok_voronoi_zones()'s own
    nearest-Ortsverband comparison - unlike _local_xy() below (a flat approximation around
    one fixed origin, good enough for constructing a single zone's own hull/circle
    geometry), a nearest-neighbor decision compares distances from many different points at
    once, so there is no one shared origin a flat projection could stay accurate around."""
    lat1_r, lon1_r, lat2_r, lon2_r = math.radians(lat1), math.radians(lon1), math.radians(lat2), math.radians(lon2)
    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2) ** 2
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def _local_xy(lat: float, lon: float, origin_lat: float, origin_lon: float) -> tuple[float, float]:
    """Equirectangular-projected (x, y) km-offset of (lat, lon) from `origin`."""
    x = (lon - origin_lon) * _KM_PER_DEGREE_LAT * math.cos(math.radians(origin_lat))
    y = (lat - origin_lat) * _KM_PER_DEGREE_LAT
    return x, y


def _xy_to_latlon(x: float, y: float, origin_lat: float, origin_lon: float) -> tuple[float, float]:
    """Inverse of _local_xy() - turns a local-xy km-offset from `origin` back into
    (latitude, longitude). Not used by matching itself (that stays in local-xy throughout),
    only by config_gui.py's geo-zone map preview, to render _geo_zone_hulls()' own
    local-xy polygons on a real map."""
    lat = origin_lat + y / _KM_PER_DEGREE_LAT
    lon = origin_lon + x / (_KM_PER_DEGREE_LAT * math.cos(math.radians(origin_lat)))
    return lat, lon


def _circle_from_two(p1: tuple[float, float], p2: tuple[float, float]) -> tuple[tuple[float, float], float]:
    center = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
    radius = math.hypot(p1[0] - center[0], p1[1] - center[1])
    return center, radius


def _circle_from_three(
    p1: tuple[float, float], p2: tuple[float, float], p3: tuple[float, float]
) -> tuple[tuple[float, float], float]:
    """The unique circle through all three points - falls back to the pair with the
    largest distance apart (_circle_from_two()) if they're (near-)collinear, same as any
    standard circumcircle construction has to."""
    ax, ay = p1
    bx, by = p2
    cx, cy = p3
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        pairs = [(p1, p2), (p1, p3), (p2, p3)]
        farthest = max(pairs, key=lambda pq: math.hypot(pq[0][0] - pq[1][0], pq[0][1] - pq[1][1]))
        return _circle_from_two(*farthest)
    ux = (
        (ax**2 + ay**2) * (by - cy) + (bx**2 + by**2) * (cy - ay) + (cx**2 + cy**2) * (ay - by)
    ) / d
    uy = (
        (ax**2 + ay**2) * (cx - bx) + (bx**2 + by**2) * (ax - cx) + (cx**2 + cy**2) * (bx - ax)
    ) / d
    center = (ux, uy)
    radius = math.hypot(ax - ux, ay - uy)
    return center, radius


def _point_in_circle(center: tuple[float, float], radius: float, point: tuple[float, float]) -> bool:
    return math.hypot(point[0] - center[0], point[1] - center[1]) <= radius + 1e-7


def _min_enclosing_circle(points: list[tuple[float, float]]) -> tuple[tuple[float, float], float]:
    """The smallest circle (center, radius) containing every one of `points` (plain (x, y),
    any consistent unit - callers here always pass local-xy km offsets from _local_xy()) -
    Welzl's incremental algorithm (the standard, textbook-correct approach for this exact
    problem - not a hand-rolled approximation): repeatedly extends the circle whenever the
    next point falls outside it, recomputing from the boundary points seen so far
    (_circle_from_two()/_circle_from_three()). Runs in expected O(n) time for a RANDOMLY
    ordered input (worst-case O(n) here regardless, since it's never shuffled - this
    project's own callers only ever pass a few dozen points at most, a Voronoi cell's own
    vertex count, so the difference is immaterial) - correctness (the true minimal
    enclosing circle, not merely "a" enclosing one) holds regardless of input order either
    way, only the running time varies with it.

    `points` must be non-empty. A single point returns (that point, 0.0)."""
    center, radius = points[0], 0.0
    for i in range(1, len(points)):
        if _point_in_circle(center, radius, points[i]):
            continue
        center, radius = points[i], 0.0
        for j in range(i):
            if _point_in_circle(center, radius, points[j]):
                continue
            center, radius = _circle_from_two(points[i], points[j])
            for k in range(j):
                if _point_in_circle(center, radius, points[k]):
                    continue
                center, radius = _circle_from_three(points[i], points[j], points[k])
    return center, radius


def _build_gps_roaming_zones(zones: list[GeneratedZone]) -> list[GPSRoamingZone]:
    """One GPSRoamingZone per zone (of ANY kind - geo-zone, OV-Voronoi, or Distrikt; never
    country/prefix, hotspot, license-free, CALL-APRS, or manual-channels, which never set
    gps_roaming_zone at all) flagged gps_roaming_zone=True (i.e. individually selected in
    "gps_roaming_zone_names"/"gps_roaming_dok_zones"/"gps_roaming_distrikt_zones") - AnyTone's
    own "GPS Roaming" feature, a separate, GPS-position-triggered table wholly unrelated to
    DMR (frequency-)roaming (RoamingChannel.CSV/RoamingZone.CSV, _build_roaming(), gated on
    the entirely independent `roaming_zone` flag instead) despite the similar name - see
    GeneratedZone.gps_roaming_zone's own docstring on that distinction. Explicitly corrected
    from an earlier design that reused the DMR-roaming selection for this too: "dagehts um
    DMR roamingzonen, nicht um GPS-Roaming."

    Each flagged zone's own `gps_roaming_circle` (center_lat, center_lon, radius_km) -
    already computed once, by whichever builder created the zone (_build_geo_zones()/
    _zones_from_groups()) - becomes that zone's GPSRoamingZone directly; a flagged zone with
    no circle at all (an OV/Distrikt zone whose own Voronoi cell genuinely couldn't be
    computed) is skipped, not zero-radius-defaulted.

    CONFIRMED LIVE, the hard way, why this only ever covers a narrow, individually-selected
    SUBSET rather than every generated OV/Distrikt zone unconditionally (this function's own
    first version, before the individual-selection mechanism existed at all): AnyTone's own
    real GPS Roaming table caps out at AnytoneModel.max_gps_roaming_zones (32) - a real
    config with 173 selected OV/Distrikt zones generated exactly 173 GPS roaming zones and
    refused to generate outright.

    Returns every zone sorted ascending by radius_km - explicitly requested ("sortiere die
    GPS-Roamingzonen... nach radius aufsteigend").

    An oversized, GPS-roaming-flagged OV zone that _zones_from_groups() had to split by
    device channel capacity into several alphabetical "<base> <first>-<last>" prefix-range
    chunks (a Distrikt zone never does - it raises instead, see
    _build_dok_distrikt_zones()'s own allow_split=False) gets NO GPS Roaming zone at all,
    for any of its chunks - explicitly requested: "alphabetische zonen nicht fürs
    GPS-Roaming verwenden. keine gps roaming zones anlegen". Every such chunk still shares
    that key's exact same `gps_roaming_circle` object (see _zones_from_groups()'s own
    docstring), so this is detected purely by identity - no separate "was this split" flag
    needed - by first counting how many flagged zones resolve to each distinct circle
    object; a count above 1 means a split key, and every chunk sharing it is skipped. A
    geo-zone split by country or by route never has this problem in the first place - each
    resulting piece computes its OWN circle from its own (different) matched
    points/repeaters, see _build_geo_zones() - EXCEPT a single "area"/single-point geo-zone
    that happens to match repeaters in more than one country, which still shares one
    circle object across its own by-country split pieces (see _build_geo_zones()' own
    comment on why), and is skipped here the same way for the same reason."""
    flagged = [zone for zone in zones if zone.gps_roaming_zone and zone.gps_roaming_circle is not None]
    circle_use_counts: dict[int, int] = {}
    for zone in flagged:
        circle_use_counts[id(zone.gps_roaming_circle)] = circle_use_counts.get(id(zone.gps_roaming_circle), 0) + 1
    result = []
    for zone in flagged:
        if circle_use_counts[id(zone.gps_roaming_circle)] > 1:
            continue
        assert zone.gps_roaming_circle is not None  # narrowed by the `flagged` filter above
        center_lat, center_lon, radius_km = zone.gps_roaming_circle
        result.append(GPSRoamingZone(name=zone.name, center_lat=center_lat, center_lon=center_lon, radius_km=radius_km))
    result.sort(key=lambda zone: zone.radius_km)
    return result


def _clip_polygon(
    subject: list[tuple[float, float]], clip: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    """Sutherland-Hodgman polygon clipping - `subject` clipped to the convex `clip`
    polygon (a plain axis-aligned rectangle in every caller here, but this works for any
    convex clip shape, wound consistently). Standard, well-known algorithm - no
    third-party dependency needed for it specifically, unlike _bounded_voronoi_cells()'s
    own use of scipy for the diagram itself."""
    def is_inside(p, a, b):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= 0

    def intersection(p1, p2, a, b):
        x1, y1 = p1
        x2, y2 = p2
        x3, y3 = a
        x4, y4 = b
        denominator = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if denominator == 0:
            return p2
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denominator
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))

    output = subject
    edge_start = clip[-1]
    for edge_end in clip:
        input_list = output
        output = []
        if not input_list:
            break
        s = input_list[-1]
        for e in input_list:
            if is_inside(e, edge_start, edge_end):
                if not is_inside(s, edge_start, edge_end):
                    output.append(intersection(s, e, edge_start, edge_end))
                output.append(e)
            elif is_inside(s, edge_start, edge_end):
                output.append(intersection(s, e, edge_start, edge_end))
            s = e
        edge_start = edge_end
    return output


@functools.lru_cache(maxsize=1)
def _germany_multipolygon():
    """germany_border.POLYGONS (mainland + islands, each a plain (lat, lon) tuple ring) as
    one shapely MultiPolygon, built once and cached - used only by _clip_to_germany() below.
    Local import (like scipy/numpy elsewhere in this module) so a checkout without shapely
    installed can still import codeplug.py fine; only actually calling this fails."""
    from shapely.geometry import MultiPolygon, Polygon

    return MultiPolygon([Polygon(ring) for ring in germany_border.POLYGONS])


def _clip_to_germany(polygon: list[tuple[float, float]]) -> list[tuple[float, float]] | None:
    """Clips `polygon` (lat, lon vertices) down to actual German national territory
    (_germany_multipolygon()) via shapely - a real, non-convex country outline (bays,
    islands, a jagged inland border) that this module's own hand-rolled Sutherland-Hodgman
    _clip_polygon() can't correctly handle (that algorithm assumes a CONVEX clip shape).
    Explicitly requested: "die Ausdehnung der OVs und Distrikte auf deutsches Staatsgebiet
    beschränken" - without this, a border-region Ortsverband's own cell (already clipped to
    a padded rectangular BOUNDING BOX around every site, see _bounded_voronoi_cells() above)
    can still visibly extend into a neighboring country or out to sea, since a bounding box
    has no relationship to the real, irregular national outline.

    Returns None - the caller then falls back to its own already-computed, less precise
    bounding-box-clipped shape, same "optional enhancement degrades gracefully" pattern as
    scipy/numpy above - if shapely isn't installed, or if the intersection comes out empty
    or degenerate (shouldn't happen for a real German Ortsverband's own cell, since a
    Voronoi cell always contains its own generating site, which is itself somewhere in
    Germany - checked defensively anyway). A MultiPolygon result (the candidate polygon
    reaching across a strait to a nearby island, say) keeps only its largest piece by area -
    a rare, purely cosmetic edge case not worth a genuine multi-polygon zone shape over."""
    try:
        from shapely.geometry import MultiPolygon, Polygon
    except ImportError:
        return None
    clipped = Polygon(polygon).intersection(_germany_multipolygon())
    if clipped.is_empty:
        return None
    if isinstance(clipped, MultiPolygon):
        clipped = max(clipped.geoms, key=lambda geom: geom.area)
    if not isinstance(clipped, Polygon) or not clipped.exterior.coords:
        return None
    return [(float(x), float(y)) for x, y in list(clipped.exterior.coords)[:-1]]


def _repeater_in_germany(lat: float | None, lon: float | None) -> bool:
    """True if (lat, lon) falls within Germany's real national border
    (_germany_multipolygon(), the same Natural Earth data _clip_to_germany() clips every
    Ortsverband's own Voronoi cell to) - used by generate_zones() to filter the OV/Distrikt
    Voronoi assignment's own candidate pool down to genuinely German repeaters.

    A plain `repeater.country == "Germany"` check is not enough on its own:
    repeaters.build_country_repeaters()'s own docstring says every Repeater it returns has
    its `.country` FORCED to the queried country, "rather than trusting either source's own
    raw field" - so a border-region repeater a data source itself misattributes to the wrong
    country still passes that check. Observed directly with real data: Austrian OE7-prefix
    repeaters (e.g. near Kufstein/Tyrol) came back as part of Germany's own repeater list and
    were then assigned, via _assign_nearest_site()'s own no-cutoff nearest-neighbor rule, to
    a real German Ortsverband near the border (Oberbayern) - visibly outside that
    Ortsverband's own drawn Voronoi cell (already clipped to Germany's real border), since
    the repeater's own true location never was in Germany. This geographic check catches
    that regardless of what `.country` says, and is otherwise consistent BY CONSTRUCTION
    with each cell's own shape, since both are clipped against this exact same border
    polygon - a channel considered "in Germany" for membership can't end up geographically
    outside its own zone's drawn territory.

    Fails open (returns True) if lat/lon is unknown or shapely isn't installed - the caller
    already has the cheaper `repeater.country` check as a first pass in that case, and this
    function only ever narrows that further, never widens it."""
    if lat is None or lon is None:
        return True
    try:
        from shapely.geometry import Point
    except ImportError:
        return True
    try:
        return bool(_germany_multipolygon().intersects(Point(lat, lon)))
    except Exception:
        return True


def _bounded_voronoi_cells(sites: list[tuple[float, float]]) -> list[list[tuple[float, float]] | None]:
    """_compute_voronoi_cells(), remembered: every build of every codeplug asks for the same
    Ortsverband sites two or three times, about a second each (DECISIONS #691). Fresh lists
    each call, so a caller may change them."""
    return [None if cell is None else list(cell) for cell in _compute_voronoi_cells(tuple(sites))]


@functools.lru_cache(maxsize=2)
def _compute_voronoi_cells(sites: tuple[tuple[float, float], ...]) -> list[list[tuple[float, float]] | None]:
    """The real Voronoi cell polygon for each of `sites` (lat, lon pairs) - a genuine
    geometric tessellation (every point on the map belongs to whichever site is nearest),
    not a hull approximated around wherever that site's own repeaters happen to be. Used by
    _dok_group_data() so config_gui.py's map preview can draw an Ortsverband's actual Voronoi
    territory instead of an outline around its member channels - a Distrikt zone's own map
    shape (_build_dok_distrikt_zones()) is a union of these same per-OV polygons, not a
    separate call to this function. Each cell is additionally clipped to actual German
    territory (_clip_to_germany()) - see that function's own docstring.

    Projected into one shared local-xy plane (_local_xy(), origin at the sites' own
    centroid) before computing the diagram - the same flat-equirectangular simplification
    _geo_zone_hulls() already makes for other geometry here, chosen specifically so this
    cell boundary stays consistent with _haversine_km()-based nearest-site assignment
    elsewhere in this function (a raw lon/lat Euclidean diagram would visibly distort at
    Germany's latitude, where one degree of longitude is a good deal shorter than one of
    latitude) - converted back to lat/lon (_xy_to_latlon()) only for the final returned
    polygons.

    Standard "bounded Voronoi diagram" technique: scipy.spatial.Voronoi returns an
    unbounded, infinite-vertex region (marked -1) for any site on the outer hull of its own
    input, which cannot be turned into a closed polygon at all - so four points, placed far
    outside every real site's own bounding box, are added before computing the diagram.
    This pushes every REAL site's own region to come out properly bounded (the far points'
    own regions absorb all the "infinite" space instead, and are simply never returned).
    Each bounded region is then clipped to a padded box around the real sites via
    _clip_polygon(), since a far-point-bounded region can still extend well beyond where
    this diagram should actually be drawn.

    Returns one entry per input site, same order, each either its own cell (a list of
    (lat, lon) vertices, clipped to Germany's own real border when shapely is installed and
    the intersection isn't empty/degenerate - see _clip_to_germany() - otherwise just the
    bounding-box-clipped shape) or None - scipy/numpy not installed, fewer than 2 real sites
    (a Voronoi diagram needs at least that many), or - shouldn't happen given the far-point
    padding, checked defensively anyway - that site's own region still came out unbounded."""
    if len(sites) < 2:
        return [None] * len(sites)
    try:
        import numpy as np
        from scipy.spatial import Voronoi
    except ImportError:
        return [None] * len(sites)

    origin_lat = sum(lat for lat, _lon in sites) / len(sites)
    origin_lon = sum(lon for _lat, lon in sites) / len(sites)
    xy_points = [_local_xy(lat, lon, origin_lat, origin_lon) for lat, lon in sites]

    xs = [p[0] for p in xy_points]
    ys = [p[1] for p in xy_points]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 1.0)
    pad = span * 0.1
    min_x, max_x = min(xs) - pad, max(xs) + pad
    min_y, max_y = min(ys) - pad, max(ys) + pad

    far = 10 * max(max_x - min_x, max_y - min_y)
    center_x, center_y = (min_x + max_x) / 2, (min_y + max_y) / 2
    far_points = [
        (center_x - far, center_y - far), (center_x + far, center_y - far),
        (center_x - far, center_y + far), (center_x + far, center_y + far),
    ]
    diagram = Voronoi(np.array(xy_points + far_points))
    clip_box = [(min_x, min_y), (max_x, min_y), (max_x, max_y), (min_x, max_y)]

    cells: list[list[tuple[float, float]] | None] = []
    for i in range(len(sites)):
        region = diagram.regions[diagram.point_region[i]]
        if not region or -1 in region:
            cells.append(None)
            continue
        polygon_xy = [tuple(diagram.vertices[v]) for v in region]
        clipped_xy = _clip_polygon(polygon_xy, clip_box)
        if not clipped_xy:
            cells.append(None)
            continue
        latlon_polygon = [_xy_to_latlon(x, y, origin_lat, origin_lon) for x, y in clipped_xy]
        cells.append(_clip_to_germany(latlon_polygon) or latlon_polygon)
    return cells


def _circle_xy(lat: float, lon: float, radius_km: float, origin_lat: float, origin_lon: float) -> list[tuple[float, float]]:
    """Local-xy boundary points approximating the circle of `radius_km` around (lat, lon)."""
    cx, cy = _local_xy(lat, lon, origin_lat, origin_lon)
    return [
        (cx + radius_km * math.cos(2 * math.pi * i / _CIRCLE_SAMPLES), cy + radius_km * math.sin(2 * math.pi * i / _CIRCLE_SAMPLES))
        for i in range(_CIRCLE_SAMPLES)
    ]


def _convex_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Andrew's monotone chain algorithm."""
    ordered = sorted(set(points))
    if len(ordered) <= 2:
        return ordered

    def cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for point in ordered:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper: list[tuple[float, float]] = []
    for point in reversed(ordered):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


def _point_in_polygon(point: tuple[float, float], polygon: list[tuple[float, float]]) -> bool:
    """Ray-casting point-in-polygon test."""
    if len(polygon) < 3:
        return False
    x, y = point
    inside = False
    for i in range(len(polygon)):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % len(polygon)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _geo_zone_hulls(spec: GeoZoneSpec) -> tuple[list[list[tuple[float, float]]], float, float]:
    """The local-xy convex hull(s) a geo-zone matches repeaters against, plus the (origin_lat,
    origin_lon) they're offset from - factored out of _repeaters_in_geo_zone() so
    config_gui.py's geo-zone map preview can render the exact same coverage area the
    generator itself uses (via _xy_to_latlon()), rather than reimplementing the "area" vs
    "waypoints" hull logic a second time and risking it drifting out of sync."""
    origin_lat = sum(lat for lat, _ in spec.points) / len(spec.points)
    origin_lon = sum(lon for _, lon in spec.points) / len(spec.points)

    # A single point is just its own circle regardless of mode - "waypoints" needs a pair
    # of points to draw a leg between, which doesn't apply with only one.
    if spec.mode == "area" or len(spec.points) == 1:
        boundary = [
            xy for lat, lon in spec.points for xy in _circle_xy(lat, lon, spec.radius_km, origin_lat, origin_lon)
        ]
        hulls = [_convex_hull(boundary)]
    else:
        hulls = []
        for (lat1, lon1), (lat2, lon2) in zip(spec.points, spec.points[1:]):
            boundary = _circle_xy(lat1, lon1, spec.radius_km, origin_lat, origin_lon)
            boundary += _circle_xy(lat2, lon2, spec.radius_km, origin_lat, origin_lon)
            hulls.append(_convex_hull(boundary))
    return hulls, origin_lat, origin_lon


def _repeaters_in_geo_zone(repeaters: list[Repeater], spec: GeoZoneSpec) -> list[Repeater]:
    hulls, origin_lat, origin_lon = _geo_zone_hulls(spec)
    matched = []
    for repeater in repeaters:
        if repeater.latitude is None or repeater.longitude is None:
            continue
        xy = _local_xy(repeater.latitude, repeater.longitude, origin_lat, origin_lon)
        if any(_point_in_polygon(xy, hull) for hull in hulls):
            matched.append(repeater)
    # spec.bands/modes/networks (default empty = no extra restriction) narrow this zone's
    # own membership on top of whatever the codeplug-wide filter already passed `repeaters`
    # through with - same _filter_repeaters() the global filter itself uses, so a zone-local
    # filter behaves identically to the global one, just scoped to this one zone.
    if spec.bands or spec.modes or spec.networks:
        matched = _filter_repeaters(matched, None, spec.bands or None, spec.modes or None, spec.networks or None)
    return matched


def _path_length_km(points: list[tuple[float, float]]) -> float:
    """Total length of the route through `points`, in the same equirectangular-projected
    local-xy approximation _geo_zone_hulls() itself already uses for matching (consistent
    with it, not necessarily geodesically exact - fine at the regional scale geo-zones
    target, same reasoning as everywhere else in this module). 0.0 for fewer than 2
    points."""
    if len(points) < 2:
        return 0.0
    origin_lat = sum(lat for lat, _ in points) / len(points)
    origin_lon = sum(lon for _, lon in points) / len(points)
    xy = [_local_xy(lat, lon, origin_lat, origin_lon) for lat, lon in points]
    return sum(math.dist(xy[i], xy[i + 1]) for i in range(len(xy) - 1))


def _split_waypoints_into(spec: GeoZoneSpec, pieces: int) -> list[GeoZoneSpec]:
    """Splits spec's own "waypoints" route into `pieces` contiguous sub-routes of equal
    path length (see _path_length_km()), inserting an interpolated point wherever a cut
    falls in the middle of an existing leg rather than landing exactly on one of spec's own
    points. Each sub-route keeps spec's own radius_km/scan_list/roaming_zone/
    read_static_talkgroups, numbered "<name> 1", "<name> 2", .... Returns `[spec]`
    unchanged if there's nothing to split (fewer than 2 points, or every point coincides -
    zero path length). Used by _resolve_oversized_geo_zone() - see its own docstring for
    the full escalation this is one step of."""
    points = spec.points
    total = _path_length_km(points)
    if total <= 0:
        return [spec]
    origin_lat = sum(lat for lat, _ in points) / len(points)
    origin_lon = sum(lon for _, lon in points) / len(points)
    xy = [_local_xy(lat, lon, origin_lat, origin_lon) for lat, lon in points]
    leg_lengths = [math.dist(xy[i], xy[i + 1]) for i in range(len(xy) - 1)]
    cumulative = [0.0]
    for length in leg_lengths:
        cumulative.append(cumulative[-1] + length)

    def point_at(distance: float) -> tuple[float, float]:
        distance = max(0.0, min(total, distance))
        for i, leg_length in enumerate(leg_lengths):
            if cumulative[i] <= distance <= cumulative[i + 1]:
                if leg_length <= 0:
                    return points[i]
                t = (distance - cumulative[i]) / leg_length
                lat = points[i][0] + t * (points[i + 1][0] - points[i][0])
                lon = points[i][1] + t * (points[i + 1][1] - points[i][1])
                return (lat, lon)
        return points[-1]

    cut_distances = [total * i / pieces for i in range(pieces + 1)]
    sub_specs = []
    for i in range(pieces):
        start_dist, end_dist = cut_distances[i], cut_distances[i + 1]
        segment_points = [point_at(start_dist)]
        for j, point in enumerate(points):
            if start_dist < cumulative[j] < end_dist:
                segment_points.append(point)
        segment_points.append(point_at(end_dist))
        sub_specs.append(
            GeoZoneSpec(
                name=f"{spec.name} {i + 1}", mode=spec.mode, radius_km=spec.radius_km, points=segment_points,
                roaming_zone=spec.roaming_zone, gps_roaming_zone=spec.gps_roaming_zone,
                read_static_talkgroups=spec.read_static_talkgroups,
                collect_heard_contacts=spec.collect_heard_contacts, sort_by_distance=spec.sort_by_distance,
                bands=spec.bands, modes=spec.modes, networks=spec.networks,
            )
        )
    return sub_specs


def _project_distance_along_route(lat: float, lon: float, points: list[tuple[float, float]]) -> float:
    """Nearest-point projection of (lat, lon) onto the polyline through `points` (same
    equirectangular local-xy approximation as _path_length_km()/_split_waypoints_into()),
    returning the cumulative distance along the route (km) at that projection. Lets a
    SUBSET of a route's own repeaters (e.g. one country's worth, once already filtered out
    of a multi-country route) be ordered along their originating route for a further,
    geography-respecting contiguous split, without needing to re-derive new route geometry
    for just that subset - see _resolve_geo_zone_by_country() and _build_roaming()'s own
    oversized-roaming-zone split. 0.0 if `points` has fewer than 2 points (nothing to
    project onto)."""
    return _route_projection(lat, lon, points)[1]


def _route_projection(lat: float, lon: float, points: list[tuple[float, float]]) -> tuple[float, float]:
    """(distance from the route in km, cumulative km along it) of (lat, lon)'s nearest point
    on the polyline through `points` - see _project_distance_along_route(). (0.0, 0.0) for
    fewer than 2 points."""
    if len(points) < 2:
        return 0.0, 0.0
    origin_lat = sum(p[0] for p in points) / len(points)
    origin_lon = sum(p[1] for p in points) / len(points)
    xy = [_local_xy(plat, plon, origin_lat, origin_lon) for plat, plon in points]
    target = _local_xy(lat, lon, origin_lat, origin_lon)
    leg_lengths = [math.dist(xy[i], xy[i + 1]) for i in range(len(xy) - 1)]
    cumulative = [0.0]
    for length in leg_lengths:
        cumulative.append(cumulative[-1] + length)
    best_dist: float | None = None
    best_cum = 0.0
    for i, leg_length in enumerate(leg_lengths):
        ax, ay = xy[i]
        bx, by = xy[i + 1]
        dx, dy = bx - ax, by - ay
        seg_len2 = dx * dx + dy * dy
        t = 0.0 if seg_len2 <= 0 else max(0.0, min(1.0, ((target[0] - ax) * dx + (target[1] - ay) * dy) / seg_len2))
        proj = (ax + t * dx, ay + t * dy)
        dist_to_seg = math.dist(target, proj)
        if best_dist is None or dist_to_seg < best_dist:
            best_dist = dist_to_seg
            best_cum = cumulative[i] + t * leg_length
    return best_dist or 0.0, best_cum


def _legal_extras(
    extras: dict[str, list[Repeater]] | None, country: str,
    cept_data: "cept_frequencies.CeptFrequencyData | None", kind: str,
) -> dict[str, list[Repeater]] | None:
    """Coverage extras of zones whose area lies in `country`, without those whose input
    (repeater.tx_frequency - what the radio transmits on) is not CEPT-licensed there."""
    if not extras or not cept_data:
        return extras
    result: dict[str, list[Repeater]] = {}
    for zone, repeaters in extras.items():
        kept = []
        for repeater in repeaters:
            if cept_frequencies.frequency_allowed(country, repeater.tx_frequency, cept_data):
                kept.append(repeater)
            else:
                warnings.warn(
                    f"{kind} zone {zone!r} is in {country}, where {repeater.callsign!r}'s "
                    f"{repeater.tx_frequency:.4f} MHz is not CEPT-approved; not included."
                )
        result[zone] = kept
    return result


def _extras_by_piece(extras: Sequence[Repeater], pieces: list[GeoZoneSpec]) -> dict[str, list[Repeater]]:
    """The coverage check's outside repeaters of one geo-zone (cpgen: extra_repeaters, keyed by
    the configured zone) handed to the pieces it was split into - each to the piece whose route
    passes nearest. Every piece used to get all of them, so a long route's piece 1 also held
    the repeaters reaching only its far end and overflowed the device's zone (owner)."""
    if len(pieces) <= 1:
        return {piece.name: list(extras) for piece in pieces}
    result: dict[str, list[Repeater]] = {piece.name: [] for piece in pieces}
    for repeater in extras:
        if repeater.latitude is None or repeater.longitude is None:
            continue
        lat, lon = repeater.latitude, repeater.longitude
        nearest = min(pieces, key=lambda piece: _route_projection(lat, lon, piece.points)[0]
                      if len(piece.points) >= 2 else math.hypot(*_local_xy(lat, lon, *piece.points[0])))
        result[nearest.name].append(repeater)
    return result


def _project_distance_along_spread_axis(repeaters: list[Repeater]) -> dict[int, float]:
    """`_project_distance_along_route()`'s counterpart for a roaming zone with no route of
    its own to project onto - an "area"/single-point geo-zone, or (the common case in
    practice) an OV/Distrikt DOK Voronoi-cell zone, neither of which carries a polyline
    (`GeneratedZone.route_points` is only ever set for a real, >=2-point "waypoints" geo-zone
    - see _build_geo_zones()'s own Phase 2). Without this, `_build_roaming()` had no way to
    split such a zone at all once oversized: it always left it as one single, still-oversized
    GeneratedRoamingZone, silently failing to honor model.max_roaming_channels_per_zone for
    exactly the zone shapes DOK/Distrikt roaming almost always uses.

    Approximates the group's own geographic "diameter" (the two repeaters farthest apart) as
    a synthetic axis, then projects every repeater's local-xy position onto it - the same
    projection math _project_distance_along_route() uses for an actual route, just with the
    route reduced to those two endpoints. A true diameter is O(n^2) (or the more involved
    rotating-calipers algorithm); the farthest-from-centroid-then-farthest-from-that
    two-step is a cheap O(n) approximation, good enough to pick a reasonable, geography-
    respecting split axis rather than an exact one. Keyed by id(repeater) (like
    _build_geo_zones()'s own unique_repeaters) since Repeater isn't hashable/orderable on its
    own. Coordinates default to 0.0 when missing, same tolerance the route-based caller
    already applies via `r.latitude or 0.0`."""
    origin_lat = sum(repeater.latitude or 0.0 for repeater in repeaters) / len(repeaters)
    origin_lon = sum(repeater.longitude or 0.0 for repeater in repeaters) / len(repeaters)
    xy = {
        id(repeater): _local_xy(repeater.latitude or 0.0, repeater.longitude or 0.0, origin_lat, origin_lon)
        for repeater in repeaters
    }
    first = max(repeaters, key=lambda repeater: math.dist(xy[id(repeater)], (0.0, 0.0)))
    second = max(repeaters, key=lambda repeater: math.dist(xy[id(repeater)], xy[id(first)]))
    ax, ay = xy[id(first)]
    bx, by = xy[id(second)]
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 <= 0:
        return {id(repeater): 0.0 for repeater in repeaters}
    projections = {}
    for repeater in repeaters:
        x, y = xy[id(repeater)]
        projections[id(repeater)] = ((x - ax) * dx + (y - ay) * dy) / length2
    return projections


def _split_sorted_into_chunks(items: list[Any], max_count: int, max_pieces: int | None = None) -> list[list[Any]] | None:
    """`items`, already sorted along whatever route position matters (see
    _project_distance_along_route()), split into the fewest number of contiguous chunks (2,
    3, ... up to max_pieces, default _GEO_ZONE_SPLIT_MAX_PIECES - resolved lazily since that
    constant is defined further down in this module) such that every chunk has at most
    `max_count` items - same escalation/give-up heuristic _resolve_oversized_geo_zone() uses
    for its own "waypoints" route split: stop as soon as every chunk fits, give up (return
    None) if one more piece stops shrinking the worst (largest) chunk any further. Returns
    `[items]` unchanged (still one chunk) if it already fits."""
    if max_pieces is None:
        max_pieces = _GEO_ZONE_SPLIT_MAX_PIECES
    if len(items) <= max_count:
        return [items]
    best_worst = len(items)
    for pieces in range(2, max_pieces + 1):
        chunk_size = math.ceil(len(items) / pieces)
        chunks = [items[i : i + chunk_size] for i in range(0, len(items), chunk_size)]
        worst = max(len(chunk) for chunk in chunks)
        if worst <= max_count:
            return chunks
        if worst >= best_worst:
            return None
        best_worst = worst
    return None


def _letter_suffix(index: int) -> str:
    """0->'a', 1->'b', ..., 25->'z', 26->'aa', ... (base-26, spreadsheet-column style).
    Used to number a roaming zone's own size-split pieces (_build_roaming()) - deliberately
    NOT the same "1"/"2"/... scheme a geo-zone's own size split uses (_split_waypoints_into()/
    _resolve_geo_zone_by_country()), since the two splits aren't congruent: a roaming zone's
    pieces are cut by member-repeater count against max_roaming_channels_per_zone, a
    geo-zone's by channel count against max_channels_per_zone - piece boundaries generally
    fall in different places even along the same underlying route, so sharing one numbering
    scheme would wrongly suggest "roaming piece 2" lines up with "geo-zone piece 2"."""
    index += 1
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("a") + remainder) + letters
    return letters


def _count_matched_channels(
    spec: GeoZoneSpec, repeaters: list[Repeater], channels: list[GeneratedChannel], call_channel_count: int = 0,
    extras: Sequence[Repeater] = (),
) -> tuple[int, int]:
    """(geographic_count, total_count) - geographic_count is how many channels actually
    matched `spec` geographically (repeater-derived only); total_count additionally
    includes `call_channel_count` (default 0, should be len(call_channels) - the two FM
    calling channels _build_geo_zones() always adds to every geo-zone regardless of what
    matched geographically, see its own docstring). Callers use geographic_count to check
    "did this even match any real repeater at all" (a geo-zone with zero geographic matches
    is dropped entirely by _build_geo_zones() regardless of call_channel_count - the two
    calling channels alone never justify keeping an otherwise-empty zone) and total_count
    for "does this fit the device's own per-zone limit"/reporting, so every size check/
    message here exactly matches the real, final zone size instead of undercounting it by
    however many calling channels the device supports (0-2) - which could otherwise both
    hide a genuinely-oversized zone that "looks like it fits" by a couple of channels and
    report a slightly wrong count in GeoZoneAdjustment.message. `extras`: the coverage check's
    outside repeaters for this piece - they land in the zone too, so they count."""
    matched_ids = {id(repeater) for repeater in _repeaters_in_geo_zone(repeaters, spec)}
    matched_ids.update(id(repeater) for repeater in extras)
    geographic_count = sum(1 for channel in channels if id(channel.repeater) in matched_ids)
    return geographic_count, geographic_count + call_channel_count


# A generous cap on how many "waypoints" pieces _resolve_oversized_geo_zone() tries before
# giving up on splitting - in practice the "splitting stopped helping" check below almost
# always stops it well before this, since a genuinely dense/clustered route (the one case
# more pieces can't fix) stops shrinking the worst piece's own count within the first few
# tries.
_GEO_ZONE_SPLIT_MAX_PIECES = 12
_GEO_ZONE_RADIUS_STEP_KM = 5.0


def _resolve_oversized_geo_zone(
    spec: GeoZoneSpec, repeaters: list[Repeater], channels: list[GeneratedChannel], model, call_channel_count: int = 0,
    extras: Sequence[Repeater] = (),
) -> tuple[list[GeoZoneSpec], GeoZoneAdjustment | None]:
    """`spec`'s own single-zone channel count (see _count_matched_channels()'s own
    total_count, which already exceeds model.max_channels_per_zone by the time this is
    called) - fix it, preferring a geographic split for a real multi-point "waypoints"
    route (start with 2 pieces, then 3, ... up to _GEO_ZONE_SPLIT_MAX_PIECES, stopping as
    soon as every piece fits) before falling back to shrinking radius_km in
    _GEO_ZONE_RADIUS_STEP_KM-sized steps - for a single-point zone, an "area" zone, or a
    "waypoints" route where splitting stopped helping (the worst piece's own count no
    longer shrinking as more pieces are tried, e.g. because every point is geographically
    clustered together anyway, so more/smaller-by-length pieces still cover the same
    repeaters). Returns the replacement spec(s) to actually build zones from (unchanged -
    just `[spec]` - if nothing helped) and, if anything changed, a single GeoZoneAdjustment
    summarizing it for the caller to report/persist - never more than one even when several
    pieces came out of a split, since they all still trace back to editing this one
    original geo_zones entry. `extras` (the coverage check's outside repeaters) count too,
    each piece with its share (_extras_by_piece())."""
    _, original_total = _count_matched_channels(spec, repeaters, channels, call_channel_count, extras)

    if spec.mode == "waypoints" and len(spec.points) >= 2 and _path_length_km(spec.points) > 0:
        best_worst_total = original_total
        for pieces in range(2, _GEO_ZONE_SPLIT_MAX_PIECES + 1):
            sub_specs = _split_waypoints_into(spec, pieces)
            extras_for = _extras_by_piece(extras, sub_specs)
            totals = [
                _count_matched_channels(sub, repeaters, channels, call_channel_count, extras_for[sub.name])[1]
                for sub in sub_specs
            ]
            worst = max(totals) if totals else 0
            if worst <= model.max_channels_per_zone:
                message = i18n.message(
                    "Geo-Zone '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - in {pieces} "
                    "Teilstücke entlang der Route zerlegt (größtes Teilstück jetzt {worst} Kanäle).",
                    name=spec.name, total=original_total, limit=model.max_channels_per_zone,
                    pieces=pieces, worst=worst,
                )
                return sub_specs, GeoZoneAdjustment(name=spec.name, new_radius_km=None, message=message)
            if worst >= best_worst_total:
                break  # one more piece didn't shrink the worst one any further - give up on splitting
            best_worst_total = worst

    radius = spec.radius_km
    while radius > 0:
        radius = max(0.0, radius - _GEO_ZONE_RADIUS_STEP_KM)
        shrunk = GeoZoneSpec(
            name=spec.name, mode=spec.mode, radius_km=radius, points=spec.points,
            roaming_zone=spec.roaming_zone, gps_roaming_zone=spec.gps_roaming_zone,
            read_static_talkgroups=spec.read_static_talkgroups,
            collect_heard_contacts=spec.collect_heard_contacts, sort_by_distance=spec.sort_by_distance,
            bands=spec.bands, modes=spec.modes, networks=spec.networks,
        )
        geographic_count, total = _count_matched_channels(shrunk, repeaters, channels, call_channel_count, extras)
        # geographic_count > 0 is deliberate, not just total <= the limit: a radius shrunk
        # all the way down to matching no REAL repeater "fits" in the trivial sense (the
        # two calling channels alone are already <= any positive limit), but that's not a
        # real fix - _build_geo_zones() drops a geo-zone with zero geographic matches
        # regardless of call_channel_count, so it'd just quietly disappear rather than
        # genuinely resolve the oversized-zone problem. Falling through to the "nothing
        # helped" message below instead is more honest about what actually happened.
        if geographic_count > 0 and total <= model.max_channels_per_zone:
            message = i18n.message(
                "Geo-Zone '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - Radius von "
                "{old_radius:g} km auf {radius:g} km verkleinert (jetzt {now} Kanäle).",
                name=spec.name, total=original_total, limit=model.max_channels_per_zone,
                old_radius=spec.radius_km, radius=radius, now=total,
            )
            return [shrunk], GeoZoneAdjustment(name=spec.name, new_radius_km=radius, message=message)
        if radius <= 0:
            break

    message = i18n.message(
        "Geo-Zone '{name}' hat {total} Kanäle (Limit {limit} pro Zone) und konnte weder durch "
        "Zerlegen noch durch Verkleinern des Radius klein genug gemacht werden - wird trotzdem so "
        "erzeugt; bitte die Konfiguration prüfen.",
        name=spec.name, total=original_total, limit=model.max_channels_per_zone,
    )
    return [spec], GeoZoneAdjustment(name=spec.name, new_radius_km=None, message=message)


def _resolve_geo_zone_by_country(
    spec: GeoZoneSpec, repeaters: list[Repeater], channels: list[GeneratedChannel], model,
    call_channels: list[GeneratedChannel], extras: Sequence[Repeater] = (),
) -> tuple[list[tuple[GeoZoneSpec, list[GeneratedChannel]]], GeoZoneAdjustment | None]:
    """The GeoZoneSpec.split_by_country=True counterpart to _resolve_oversized_geo_zone():
    split `spec` by country FIRST, size permitting only afterward - "wie bei Roamingzonen",
    which already split by country before anything else (see _build_roaming()). Only called
    for mode="waypoints" (see _build_geo_zones()'s own Phase 1) - "area" has no route to
    order a country's own repeaters along if a country group turns out still oversized.

    Unlike _resolve_oversized_geo_zone(), this returns already-matched (spec, channels)
    pairs directly, not bare specs for the caller to re-match geographically - a country
    can't be expressed as geometry (points/radius/mode), so re-matching a per-country piece
    the normal way would just reproduce the original, still-multi-country result.

    - A single-point zone can't sensibly become several country-specific zones (there's
      only one circle) - instead, only the (majority, by matched-repeater count) country's
      own channels are kept at all; every other country's repeaters are dropped entirely,
      then the kept channels are radius-shrunk like the normal escalation if still
      oversized on their own.
    - A multi-point route is split into one piece per country its matched repeaters belong
      to (country-suffixed name, like Phase 2's own by-country split - see
      _build_geo_zones()'s docstring there); a country whose own piece is still oversized is
      further split into contiguous route segments via _project_distance_along_route() +
      _split_sorted_into_chunks(), instead of _split_waypoints_into() (which splits the
      whole, still-multi-country route, not one country's own subset of it).

    `extras` (the coverage check's outside repeaters) join before the country split - they
    used to be left out on this path entirely.
    """
    matched_ids = {id(repeater) for repeater in _repeaters_in_geo_zone(repeaters, spec)}
    matched_ids.update(id(repeater) for repeater in extras)
    zone_channels = sorted(
        (channel for channel in channels if id(channel.repeater) in matched_ids),
        key=_zone_channel_sort_key(spec),
    )
    if not zone_channels:
        warnings.warn(f"Geo-zone {spec.name!r} matched no repeaters.")
        return [], None

    by_country: dict[str, list[GeneratedChannel]] = {}
    for channel in zone_channels:
        by_country.setdefault(channel.repeater.country or "Unknown", []).append(channel)

    def _spec_like(name: str, points: list[tuple[float, float]] | None = None) -> GeoZoneSpec:
        return GeoZoneSpec(
            name=name, mode=spec.mode, radius_km=spec.radius_km,
            points=spec.points if points is None else points,
            roaming_zone=spec.roaming_zone, gps_roaming_zone=spec.gps_roaming_zone,
            read_static_talkgroups=spec.read_static_talkgroups,
            collect_heard_contacts=spec.collect_heard_contacts,
            sort_by_distance=spec.sort_by_distance,
            bands=spec.bands, modes=spec.modes, networks=spec.networks,
        )

    def _points_for(chans: list[GeneratedChannel]) -> list[tuple[float, float]]:
        # Draw each split-off piece along its OWN matched repeaters, ordered along the
        # original route's own direction - not the original, whole-route `spec.points` every
        # piece used to inherit unchanged, which made every country's (and every route-
        # segment chunk's) map outline identical to the unsplit route regardless of which
        # piece was actually selected (channel membership was already correctly per-piece;
        # only the drawn geometry wasn't).
        ordered_chans = sorted(
            chans,
            key=lambda c: _project_distance_along_route(c.repeater.latitude or 0.0, c.repeater.longitude or 0.0, spec.points),
        )
        return [(c.repeater.latitude or 0.0, c.repeater.longitude or 0.0) for c in ordered_chans]

    max_count = model.max_channels_per_zone - len(call_channels) if model.max_channels_per_zone else None

    if len(spec.points) == 1:
        target_country, kept = max(by_country.items(), key=lambda kv: len(kv[1]))
        dropped = {country: chans for country, chans in by_country.items() if country != target_country}
        messages = []
        if dropped:
            dropped_summary = ", ".join(f"{country} {len(chans)}" for country, chans in dropped.items())
            messages.append(i18n.message(
                "Geo-Zone '{name}' (ein Punkt, 'split_by_country') behält nur {country} "
                "({count} Kanäle) - andere Länder verworfen: {dropped}.",
                name=spec.name, country=target_country, count=len(kept), dropped=dropped_summary,
            ))
        if max_count is not None and len(kept) > max_count:
            radius = spec.radius_km
            while radius > 0:
                radius = max(0.0, radius - _GEO_ZONE_RADIUS_STEP_KM)
                shrunk = GeoZoneSpec(
                    name=spec.name, mode=spec.mode, radius_km=radius, points=spec.points,
                    roaming_zone=spec.roaming_zone, gps_roaming_zone=spec.gps_roaming_zone,
                    read_static_talkgroups=spec.read_static_talkgroups,
                    collect_heard_contacts=spec.collect_heard_contacts,
                    sort_by_distance=spec.sort_by_distance,
                    bands=spec.bands, modes=spec.modes, networks=spec.networks,
                )
                shrunk_matched = {id(r) for r in _repeaters_in_geo_zone(repeaters, shrunk)}
                shrunk_matched.update(id(r) for r in extras)
                shrunk_kept = [c for c in kept if id(c.repeater) in shrunk_matched]
                if shrunk_kept and len(shrunk_kept) <= max_count:
                    messages.append(i18n.message(
                        "Geo-Zone '{name}' hatte danach noch {total} Kanäle (Limit {limit} pro Zone) - "
                        "Radius von {old_radius:g} km auf {radius:g} km verkleinert (jetzt {now} Kanäle).",
                        name=spec.name, total=len(kept), limit=model.max_channels_per_zone,
                        old_radius=spec.radius_km, radius=radius, now=len(shrunk_kept),
                    ))
                    return [(_spec_like(spec.name), shrunk_kept)], GeoZoneAdjustment(
                        name=spec.name, new_radius_km=radius, message=messages, sub_zones=[shrunk]
                    )
                if radius <= 0:
                    break
            messages.append(i18n.message(
                "Geo-Zone '{name}' hat danach immer noch {total} Kanäle (Limit {limit} pro Zone) und "
                "konnte auch durch Verkleinern des Radius nicht klein genug gemacht werden - wird "
                "trotzdem so erzeugt; bitte die Konfiguration prüfen.",
                name=spec.name, total=len(kept), limit=model.max_channels_per_zone,
            ))
        piece_spec = _spec_like(spec.name)
        adjustment = GeoZoneAdjustment(name=spec.name, new_radius_km=None, message=messages, sub_zones=[piece_spec]) if messages else None
        return [(piece_spec, kept)], adjustment

    multi_country = len(by_country) > 1
    pieces: list[tuple[GeoZoneSpec, list[GeneratedChannel]]] = []
    messages = []
    if multi_country:
        summary = ", ".join(f"{country} {len(chans)}" for country, chans in by_country.items())
        messages.append(i18n.message(
            "Geo-Zone '{name}' zuerst nach Land aufgeteilt: {summary}.", name=spec.name, summary=summary,
        ))
    passes = _country_passes(spec, by_country)
    pass_counts = Counter(country for country, _ in passes)
    pass_numbers: Counter[str] = Counter()
    for country, country_channels in passes:
        name = spec.name
        if multi_country:
            # Unsanitized, like every other piece name: Phase 2 recovers the " DL" suffix by
            # exact prefix match on spec.name and sanitizes the final name itself. Sanitizing
            # here uppercased "Copenhagen DL", the prefix no longer matched, and both
            # countries' zones came out as "+COPENHAGEN".
            name = f"{spec.name} {country_prefix(country)}"
            if pass_counts[country] > 1:
                pass_numbers[country] += 1
                name = f"{name}-{pass_numbers[country]}"
        if max_count is None or len(country_channels) <= max_count:
            pieces.append((_spec_like(name, _points_for(country_channels)), country_channels))
            continue
        ordered = sorted(
            country_channels,
            key=lambda c: _project_distance_along_route(c.repeater.latitude or 0.0, c.repeater.longitude or 0.0, spec.points),
        )
        chunks = _split_sorted_into_chunks(ordered, max_count)
        if chunks is None:
            messages.append(i18n.message(
                "{country}-Teil von '{name}' hat {total} Kanäle (Limit {limit} pro Zone) und konnte "
                "auch entlang der Route nicht klein genug zerlegt werden - wird trotzdem so erzeugt; "
                "bitte die Konfiguration prüfen.",
                country=country, name=spec.name, total=len(country_channels), limit=model.max_channels_per_zone,
            ))
            pieces.append((_spec_like(name, _points_for(country_channels)), country_channels))
            continue
        if len(chunks) > 1:
            messages.append(i18n.message(
                "{country}-Teil von '{name}' hatte {total} Kanäle (Limit {limit} pro Zone) - zusätzlich "
                "in {pieces} Teilstücke entlang der Route zerlegt (größtes Teilstück jetzt {worst} Kanäle).",
                country=country, name=spec.name, total=len(country_channels),
                limit=model.max_channels_per_zone, pieces=len(chunks), worst=max(len(c) for c in chunks),
            ))
            for i, chunk in enumerate(chunks):
                pieces.append((_spec_like(f"{name} {i + 1}", _points_for(chunk)), chunk))
        else:
            pieces.append((_spec_like(name, _points_for(chunks[0])), chunks[0]))

    adjustment = None
    if messages:
        adjustment = GeoZoneAdjustment(
            name=spec.name, new_radius_km=None, message=messages, sub_zones=[p for p, _ in pieces]
        )
    return pieces, adjustment


def _country_passes(
    spec: GeoZoneSpec, by_country: dict[str, list[GeneratedChannel]],
) -> list[tuple[str, list[GeneratedChannel]]]:
    """(country, channels) per pass of the route through a country, in route order - owner
    (2026-12-25): a route DE -> AT -> DE becomes DE-1, AT, DE-2, not one DE zone with both
    ends. Two of a country's channels, next to each other along the route, belong to
    different passes only where another country's channel lies between them and they are
    farther apart than the zone's diameter: sparse repeaters inside one country, and both
    countries' repeaters interleaving within one circle width at a border, stay one pass."""
    def position(channel: GeneratedChannel) -> float:
        return _project_distance_along_route(
            channel.repeater.latitude or 0.0, channel.repeater.longitude or 0.0, spec.points
        )

    gap_km = max(2.0 * spec.radius_km, 1.0)
    everything = sorted(
        ((position(c), country, c) for country, chans in by_country.items() for c in chans),
        key=lambda item: item[0],
    )
    passes: list[tuple[float, str, list[GeneratedChannel]]] = []
    open_pass: dict[str, tuple[float, list[GeneratedChannel]]] = {}  # country -> (last at, channels)
    foreign_since: dict[str, bool] = {}
    for at, country, channel in everything:
        for other in foreign_since:
            if other != country:
                foreign_since[other] = True
        if country in open_pass:
            last, current = open_pass[country]
            if foreign_since.get(country) and at - last > gap_km:
                passes.append((position(current[0]), country, current))
                current = []
            current.append(channel)
            open_pass[country] = (at, current)
        else:
            open_pass[country] = (at, [channel])
        foreign_since[country] = False
    passes.extend((position(chans[0]), country, chans) for country, (_, chans) in open_pass.items())
    passes.sort(key=lambda item: item[0])
    # Each pass keeps the zone's own channel order (distance or route sorting).
    order = {id(c): i for i, c in enumerate(c for chans in by_country.values() for c in chans)}
    return [(country, sorted(chans, key=lambda c: order[id(c)])) for _, country, chans in passes]


def _zone_channel_sort_key(spec: GeoZoneSpec):
    """The sort key for one geo-zone's own matched channels: by distance to the zone's
    single point (nearest first), if spec.sort_by_distance is set AND it genuinely has only
    one point (see GeoZoneSpec.sort_by_distance's own docstring - "distance to which point"
    has no one obvious answer for a multi-point "waypoints" route, so that combination is
    silently ignored rather than picking an arbitrary point to measure from); otherwise the
    usual callsign/mode/network order every other zone type already uses."""
    if spec.sort_by_distance and len(spec.points) == 1:
        origin_lat, origin_lon = spec.points[0]

        def distance_key(channel: GeneratedChannel) -> float:
            # Already matched into this geo-zone, which requires a resolved coordinate.
            assert channel.repeater.latitude is not None and channel.repeater.longitude is not None
            x, y = _local_xy(channel.repeater.latitude, channel.repeater.longitude, origin_lat, origin_lon)
            return math.hypot(x, y)

        return distance_key
    return lambda channel: (channel.repeater.callsign, channel.mode, channel.network or "")


def _km_from_zone_point(channel: GeneratedChannel, spec: GeoZoneSpec) -> float:
    """Distance of a matched channel (so with a coordinate) to the zone's first point."""
    assert channel.repeater.latitude is not None and channel.repeater.longitude is not None
    return _haversine_km(channel.repeater.latitude, channel.repeater.longitude, *spec.points[0])


def _fixed_station_countries(zone_channels: list[GeneratedChannel], spec: GeoZoneSpec) -> list[str]:
    """Where a fixed station stands: its known country, else told by the repeaters around it
    (`zone_channels`, nearest first). Every country of its 300 km would cost it each channel
    not allowed in one of them."""
    if spec.station_country:
        return [spec.station_country]
    near = [c for c in zone_channels if _km_from_zone_point(c, spec) <= FIXED_STATION_BORDER_KM]
    return sorted({c.repeater.country or "Unknown" for c in near or zone_channels[:1]})


def _legal_geo_zone_channels(
    zone_name: str, zone_channels: list[GeneratedChannel], covered_countries: list[str] | None,
    cept_frequencies_data: cept_frequencies.CeptFrequencyData,
) -> list[GeneratedChannel]:
    """`zone_channels` without those whose input frequency is not allowed in every one of
    `covered_countries` (None: in the repeater's own country), each with a warning."""
    legal_channels = []
    for channel in zone_channels:
        checked_in = [channel.repeater.country or "Unknown"] if covered_countries is None else covered_countries
        illegal_in = next(
            (
                country for country in checked_in
                if not cept_frequencies.frequency_allowed(
                    country, channel.repeater.tx_frequency, cept_frequencies_data
                )
            ),
            None,
        )
        if illegal_in is None:
            legal_channels.append(channel)
        else:
            warnings.warn(
                f"Geo-zone {zone_name!r} is used in {illegal_in}, where "
                f"{channel.repeater.callsign!r}'s {channel.repeater.tx_frequency:.4f} MHz "
                "is not CEPT-licensed for use in at least one licence class; excluded "
                "from the zone's relay selection."
            )
    return legal_channels


def _geo_zone_circle(spec: GeoZoneSpec) -> tuple[float, float, float]:
    """The real geo-fence circle (center_lat, center_lon, radius_km) a GPS-Roaming-flagged
    geo-zone's own GPSRoamingZone entry should use - see GeneratedZone.gps_roaming_circle's
    own docstring. For "area" mode or a single-point "waypoints" zone (both are already just
    one point + radius_km - see _repeaters_in_geo_zone()), that point/radius IS the circle,
    directly. For a real, >= 2-point "waypoints" route, there's no single point to use - this
    takes the minimal circle enclosing every route point (_min_enclosing_circle(), same
    Welzl's-algorithm helper _build_gps_roaming_zones() uses for a DOK/Distrikt zone's own
    Voronoi cell vertices) and expands it by `radius_km`, since the real corridor an
    operator drew extends that far beyond each point, not just to the points themselves."""
    if spec.mode == "waypoints" and len(spec.points) >= 2:
        origin_lat = sum(lat for lat, _lon in spec.points) / len(spec.points)
        origin_lon = sum(lon for _lat, lon in spec.points) / len(spec.points)
        xy_points = [_local_xy(lat, lon, origin_lat, origin_lon) for lat, lon in spec.points]
        center_xy, enclosing_radius_km = _min_enclosing_circle(xy_points)
        center_lat, center_lon = _xy_to_latlon(center_xy[0], center_xy[1], origin_lat, origin_lon)
        return (center_lat, center_lon, enclosing_radius_km + spec.radius_km)
    lat, lon = spec.points[0]
    return (lat, lon, spec.radius_km)


def _build_geo_zones(
    channels: list[GeneratedChannel],
    geo_zone_entries: list[dict[str, Any]],
    model,
    call_channels: list[GeneratedChannel],
    roaming_zone_names: list[str] | None = None,
    gps_roaming_zone_names: list[str] | None = None,
    extra_repeaters: dict[str, list[Repeater]] | None = None,
    scan_zone_names: list[str] | None = None,
    cept_frequencies_data: cept_frequencies.CeptFrequencyData | None = None,
    cut_full_zones_by: str = CUT_BY_DISTANCE,
    zone_ranking: ZoneRanking | None = None,
    protected_channel_ids: Collection[int] = (),
    candidates: dict[tuple[str, str], list[GeneratedChannel]] | None = None,
) -> tuple[list[GeneratedZone], list[GeoZoneAdjustment], dict[str, bool], dict[str, list[str]], set[int]]:
    """`protected_channel_ids`: channels of pinned manual channels (generate_zones()), never cut.
    `candidates` is filled with each entry's channels as matched (Codeplug.zone_candidates)."""
    if not geo_zone_entries:
        return [], [], {}, {}, set()
    roaming_zone_name_set = frozenset(roaming_zone_names or ())
    gps_roaming_zone_name_set = frozenset(gps_roaming_zone_names or ())
    scan_zone_name_set = frozenset(scan_zone_names or ())

    unique_repeaters = list({id(channel.repeater): channel.repeater for channel in channels}.values())
    adjustments: list[GeoZoneAdjustment] = []
    # Repeater ids a single-point geo-zone's own distance-based truncation (see the
    # GeoZoneCapacityError-adjacent block below) dropped from ITS OWN zone entirely - not
    # necessarily dropped from the codeplug as a whole, since some other, independent zone
    # (country/hotspot/another geo-zone/...) might still legitimately want a channel for the
    # same repeater. generate_zones() does that final, whole-codeplug cross-check itself once
    # every zone kind (not just geo-zones) has been built - see its own docstring on why this
    # can't be resolved here, before that.
    geo_zone_dropped_repeater_ids: set[int] = set()

    # Phase 1: resolve every geo_zones entry (including any capacity-driven split/shrink)
    # down to its own list of (sub_spec, geographically-matched channels) pieces, without
    # building any GeneratedZone yet. Each piece also carries the ORIGINAL, un-split
    # geo_zones entry's own name (`original_name`, identical for every piece of one entry) -
    # Phase 2 needs it separately from sub_spec.name (which, for a size-split piece, already
    # has its own " 1"/" 2"/... suffix baked in by
    # _split_waypoints_into()/_resolve_oversized_geo_zone()) to build the final name with the
    # country prefix ALWAYS right after the base name, before any size-split suffix - see
    # Phase 2's own comment on this.
    pieces: list[
        tuple[
            GeoZoneSpec, list[GeneratedChannel], str, list[GeneratedChannel] | None,
            list[GeneratedChannel] | None, list[str],
        ]
    ] = []
    # Per piece (sub_spec.name): channels a cut took out of the zone / its scan list.
    dropped_by_piece: dict[str, list[str]] = {}
    scan_dropped_by_piece: dict[str, list[str]] = {}
    roaming_dropped_by_piece: dict[str, list[str]] = {}
    for entry in geo_zone_entries:
        spec = _parse_geo_zone(entry, roaming_zone_name_set, gps_roaming_zone_name_set, scan_zone_name_set)
        if not spec.enabled:
            continue
        if not model_has_dmr(model):
            # Static TGs and heard contacts are DMR-only, but the entry keeps the options for a
            # switch back to a DMR device (the GUI only hides them). Without this, an FM-only
            # codeplug (VR-N76) still ran every Last Heard query and thousands of radioid.net
            # lookups whose results it can never use.
            spec = replace(spec, read_static_talkgroups=False, collect_heard_contacts=False)

        # split_by_country reorders things entirely (country first, size-based splitting
        # only within a country afterward, if still needed) - handled by its own function,
        # which returns already-matched (spec, channels) pieces directly rather than bare
        # specs for the loop below to re-match geometrically (a country isn't expressible
        # as geometry - see _resolve_geo_zone_by_country()'s own docstring).
        zone_extras = (extra_repeaters or {}).get(spec.name, [])
        if candidates is not None:
            matched = {id(repeater) for repeater in [*_repeaters_in_geo_zone(unique_repeaters, spec), *zone_extras]}
            candidates.setdefault(("geo", spec.name), []).extend(
                channel for channel in channels if id(channel.repeater) in matched
            )
        if spec.split_by_country and spec.mode == "waypoints":
            country_pieces, adjustment = _resolve_geo_zone_by_country(
                spec, unique_repeaters, channels, model, call_channels, zone_extras
            )
            extra_ids = {id(repeater) for repeater in zone_extras}
            pieces.extend(
                (
                    sub_spec, zone_channels, spec.name, None, None,
                    sorted({
                        c.repeater.country or "Unknown" for c in zone_channels if id(c.repeater) not in extra_ids
                    }),
                )
                for sub_spec, zone_channels in country_pieces
            )
            if adjustment is not None:
                adjustments.append(adjustment)
            continue

        # A real, >=2-point "waypoints" route keeps the ORIGINAL auto-fix behavior
        # unchanged (country/size split along the route, radius-shrink only as ITS OWN
        # last resort) - only a single-point zone ("area", or "waypoints" with just one
        # point - a genuine center point, never a route) gets the NEW truncate-or-abort
        # treatment below instead of ever being resolved here. See GeoZoneCapacityError's
        # own docstring for why the two cases are treated differently.
        is_route_spec = spec.mode == "waypoints" and len(spec.points) >= 2
        specs_to_build = [spec]
        if is_route_spec:
            _, spec_total = _count_matched_channels(
                spec, unique_repeaters, channels, len(call_channels), zone_extras
            )
            if model.max_channels_per_zone and spec_total > model.max_channels_per_zone:
                specs_to_build, adjustment = _resolve_oversized_geo_zone(
                    spec, unique_repeaters, channels, model, call_channel_count=len(call_channels),
                    extras=zone_extras,
                )
                if adjustment is not None:
                    adjustment.sub_zones = list(specs_to_build)
                    adjustments.append(adjustment)
            # Deliberately no separate roaming-capacity radius-shrink here anymore: a piece
            # that's STILL a real >=2-point route after the split above gets fixed by
            # _build_roaming()'s own route-based chunking instead (re-shrinking its radius
            # here first would only hand that later split a smaller, differently-shaped zone
            # to work from, not a better one); a piece the split above reduced to a single
            # point falls through to the new center-point
            # handling in the loop below, same as any other center-point zone.

        extras_for_piece = _extras_by_piece(zone_extras, specs_to_build)
        for sub_spec in specs_to_build:
            inside = _repeaters_in_geo_zone(unique_repeaters, sub_spec)
            # The countries the zone's own area lies in - where you can stand when you use it
            # (owner: "man sagt cpgen, wo man ist"), told by the repeaters inside the area.
            # Coverage extras sit outside the area, so their countries do not count.
            area_countries = sorted({repeater.country or "Unknown" for repeater in inside})
            matched_ids = {id(repeater) for repeater in inside}
            matched_ids.update(id(repeater) for repeater in extras_for_piece.get(sub_spec.name, ()))
            zone_channels = sorted(
                (channel for channel in channels if id(channel.repeater) in matched_ids),
                key=_zone_channel_sort_key(sub_spec),
            )
            if not zone_channels:
                warnings.warn(f"Geo-zone {sub_spec.name!r} matched no repeaters.")
                continue
            zone_cut_by = cut_full_zones_by
            if sub_spec.fixed_station:
                zone_cut_by = CUT_BY_DISTANCE
                area_countries = _fixed_station_countries(zone_channels, sub_spec)
                if cept_frequencies_data:
                    # Before the cut, so that the next legal repeaters fill the zone.
                    zone_channels = _legal_geo_zone_channels(
                        spec.name, zone_channels, area_countries, cept_frequencies_data)

            # Center-point capacity handling - explicitly requested, replacing the old
            # automatic radius-shrink for exactly this case (a real >=2-point route piece
            # never reaches here with points still >= 2, see is_route_spec above). Zone-level
            # first (which repeaters get a channel here at all), roaming-level second
            # (which of THOSE also count as roaming members) - see GeneratedZone.
            # roaming_channels' own docstring on why the roaming cut never removes a channel
            # from the zone itself, only from its own roaming eligibility.
            roaming_channels_override: list[GeneratedChannel] | None = None
            # Same idea as roaming_channels_override above, for Hytera's own "Scanlist
            # aktivieren" selection instead of DMR roaming - see GeneratedZone.scan_channels'
            # own docstring. Unlike the roaming case, an oversized selection here is always
            # truncated (never raises GeoZoneCapacityError) - "wie bei DMR-Roamingzonen"
            # truncation was explicitly requested as the whole point of this opt-in
            # mechanism, not an error path. Only computed for a single-point zone, same scope
            # roaming_channels_override already has - a real >=2-point route has no
            # analogous rescue for an oversized scan selection (no scan-list equivalent of
            # _build_roaming()'s own route-based chunking exists), so it's simply left
            # oversized and later caught by cpgen._check_device_limits().
            scan_channels_override: list[GeneratedChannel] | None = None
            # Owner: a full zone loses the repeaters the fewest of its hexagons reach
            # (cut_full_zones_by "coverage", DECISIONS #596) - a single-point zone instead of
            # the farthest/refusal below, a route piece the split left full instead of the
            # refusal in cpgen._check_device_limits(). Without a ranking: the farthest.
            limit = model.max_channels_per_zone
            total = len(zone_channels) + len(call_channels)
            if zone_cut_by == CUT_BY_COVERAGE and limit and total > limit:
                before = zone_channels
                zone_channels, dropped, method = _cut_to_fit(
                    zone_channels, max(0, limit - len(call_channels)), protected_channel_ids,
                    lambda repeaters, piece=sub_spec: ZoneCutRequest("geo", piece.name, repeaters, spec=piece),
                    zone_cut_by, zone_ranking, sub_spec.points,
                )
                dropped_by_piece.setdefault(sub_spec.name, []).extend(_dropped_names(before, zone_channels))
                geo_zone_dropped_repeater_ids.update(dropped)
                adjustments.append(GeoZoneAdjustment(
                    name=sub_spec.name, new_radius_km=None,
                    message=_cut_message(sub_spec.name, total, limit, len(dropped),
                                         len(zone_channels) + len(call_channels), method),
                ))
            if len(sub_spec.points) == 1:
                if model.max_channels_per_zone:
                    total = len(zone_channels) + len(call_channels)
                    if total > model.max_channels_per_zone:
                        if sub_spec.sort_by_distance:
                            keep = max(0, model.max_channels_per_zone - len(call_channels))
                            # Pinned channels stay; the farthest of the others go.
                            pinned_count = sum(id(c) in protected_channel_ids for c in zone_channels)
                            others = [c for c in zone_channels if id(c) not in protected_channel_ids]
                            cut = others[max(0, keep - pinned_count):]
                            cut_ids = {id(c) for c in cut}
                            geo_zone_dropped_repeater_ids.update(id(c.repeater) for c in cut)
                            zone_channels = [c for c in zone_channels if id(c) not in cut_ids]
                            if sub_spec.fixed_station and zone_channels:
                                # Filling up to here is what was asked for, so nothing counts
                                # as dropped; the map shows the circle really covered.
                                reach = max(_km_from_zone_point(c, sub_spec) for c in zone_channels)
                                adjustments.append(GeoZoneAdjustment(
                                    name=sub_spec.name, new_radius_km=None,
                                    message=i18n.message(
                                        "Feststation '{name}': Zone voll mit den nächsten {count} Kanälen, "
                                        "bis {km} km Entfernung.",
                                        name=sub_spec.name, count=len(zone_channels), km=math.ceil(reach)),
                                    sub_zones=[replace(sub_spec, radius_km=float(max(1, math.ceil(reach))))],
                                ))
                            else:
                                dropped_by_piece.setdefault(sub_spec.name, []).extend(c.name for c in cut)
                        else:
                            raise GeoZoneCapacityError(
                                f"Geo-zone {sub_spec.name!r} has {total} channels, the device allows "
                                f"at most {model.max_channels_per_zone} per zone. Enable \"sort channels "
                                "by distance to this point\" (then the farthest channels are cut "
                                "automatically) or reduce the radius/selection manually."
                            )
                if not zone_channels:
                    warnings.warn(f"Geo-zone {sub_spec.name!r} matched no repeaters.")
                    continue

                if sub_spec.roaming_zone:
                    max_roaming_per_zone = _roaming_list_limit(model)
                    if max_roaming_per_zone is not None:
                        roaming_eligible = _roaming_candidates(zone_channels, model)
                        if len(roaming_eligible) > max_roaming_per_zone:
                            if zone_cut_by == CUT_BY_COVERAGE:
                                roaming_channels_override, roaming_adjustment = _cut_member_list(
                                    sub_spec.name, roaming_eligible, max_roaming_per_zone,
                                    lambda repeaters, piece=sub_spec: ZoneCutRequest(
                                        "geo", piece.name, repeaters, spec=piece),
                                    zone_cut_by, zone_ranking, sub_spec.points, _ROAMING_CUT_TEXTS,
                                )
                                if roaming_adjustment is not None:
                                    adjustments.append(roaming_adjustment)
                            elif sub_spec.sort_by_distance:
                                # zone_channels is already distance-sorted (sort_by_distance
                                # applies to the WHOLE zone via _zone_channel_sort_key - see
                                # its own docstring), so filtering preserves that order.
                                roaming_channels_override = roaming_eligible[:max_roaming_per_zone]
                            else:
                                raise GeoZoneCapacityError(
                                    f"Roaming zone {sub_spec.name!r} has {len(roaming_eligible)} "
                                    f"roaming channels, the device allows at most "
                                    f"{max_roaming_per_zone} per roaming zone. Enable \"sort channels "
                                    "by distance to this point\" (then the farthest roaming channels "
                                    "are cut automatically) or reduce the radius/selection manually."
                                )
                            roaming_dropped_by_piece[sub_spec.name] = _dropped_names(
                                roaming_eligible, roaming_channels_override)

                if sub_spec.scan_zone:
                    max_scan_list_channels = getattr(model, "max_scan_list_channels", None)
                    # Includes call_channels (appended last, same order the final
                    # GeneratedZone.channels below uses: "country_channels + call_channels")
                    # so the two FM calling channels - always members of every geo-zone
                    # regardless of geography, see this module's own docstring - are also
                    # candidates for this zone's own scan list, same as the old automatic
                    # FM-filter-over-zone.channels path (which included them unconditionally)
                    # did; only dropped here if the truncation below genuinely has no room
                    # left for them.
                    scan_channels_override = [
                        c for c in zone_channels + call_channels if c.mode == "FM" and not c.listen_only
                    ]
                    scan_candidates = scan_channels_override
                    scan_channels_override, scan_adjustment = _cut_member_list(
                        sub_spec.name, scan_channels_override, max_scan_list_channels,
                        lambda repeaters, piece=sub_spec: ZoneCutRequest("geo", piece.name, repeaters, spec=piece),
                        zone_cut_by, zone_ranking, sub_spec.points, _SCAN_CUT_TEXTS,
                    )
                    scan_dropped_by_piece[sub_spec.name] = _dropped_names(scan_candidates, scan_channels_override)
                    if scan_adjustment is not None:
                        adjustments.append(scan_adjustment)

            pieces.append(
                (sub_spec, zone_channels, spec.name, roaming_channels_override, scan_channels_override,
                 area_countries)
            )

    # Phase 2: build the actual GeneratedZone(s) for each piece, same per-country split as
    # before, now also prefixing SCAN_LIST_NAME_MARKER onto a scan-list piece's own name -
    # is_scan_list comes exclusively from sub_spec.scan_zone (the "scan_zone_names" opt-in
    # selection - see Codeplug.generate_zones()'s own docstring) - there is no more automatic,
    # fit-based determination (removed: _determine_geo_zone_scan_lists() decided this instead,
    # for every model with a max_scan_list_channels at all, until AnyTone adopted this same
    # opt-in mechanism made that path unreachable for every real manufacturer).
    # scan_list_by_piece/channels_by_piece (both keyed by sub_spec.name - the ORIGINAL
    # entry's own name, or, for a split piece, GeoZoneAdjustment.sub_zones' own naming,
    # e.g. "ROUTE 1") let a consumer that only has each piece's own pre-sanitization name
    # (config_gui.py's own map preview, matching this same key via
    # _geo_zones_to_map_payload()/_apply_geo_zone_adjustments_to_payload()) look up whether
    # it became a scan list, and which channels it actually holds (including the two
    # always-added calling channels, same as GeneratedZone.channels itself would), without
    # having to reverse-parse the final, sanitized/marker-prefixed/country-suffixed
    # GeneratedZone.name string (which can also be split across SEVERAL GeneratedZone
    # entries, one per country - this stays one entry per ORIGINAL piece regardless).
    scan_list_by_piece: dict[str, bool] = {}
    channels_by_piece: dict[str, list[str]] = {}
    zones = []
    for (
        sub_spec, zone_channels, original_name, roaming_channels_override, scan_channels_override, area_countries,
    ) in pieces:
        # CEPT frequency-legality filter: a candidate channel is kept in this piece's own
        # relay selection only if its repeater.tx_frequency (what the RADIO transmits on -
        # the repeater's own RX/input, the frequency that actually matters for where the
        # OPERATOR is standing, not the repeater's transmitter) is permitted, under at
        # least one CEPT licence class, in EVERY country this piece's AREA lies in (the
        # countries of the repeaters inside it; coverage extras from outside the area do not
        # count - DECISIONS #478) - not just the channel's own repeater.country. A geo-zone can
        # legitimately be used by an operator physically located anywhere within it, so a
        # relay whose input frequency isn't legal in some OTHER country the same zone also
        # covers must be excluded from the zone's own selection there too, even though the
        # relay itself sits in, and is perfectly legal for, its own home country. Computed
        # from the RAW (pre-filter) covered-country set, not recomputed after dropping
        # channels - a country whose only candidate gets excluded here must still count as
        # "covered" while evaluating every other channel, since the zone still
        # geographically overlaps it regardless of whether anything legal remains there.
        # With final_country_split the piece becomes one zone per country below, each used
        # only in its own country - so a channel is checked against its own country alone
        # (owner, DECISIONS #474); checking it against every covered country used to strip
        # e.g. "+ALPEN DL" of channels legal in Germany but not in Austria.
        if cept_frequencies_data:
            # Only extras matched (no repeater inside the area): the area's country is
            # unknown, so every country involved counts - the safe side.
            covered_countries = area_countries or sorted(
                {channel.repeater.country or "Unknown" for channel in zone_channels}
            )
            zone_channels = _legal_geo_zone_channels(
                original_name, zone_channels, None if sub_spec.final_country_split else covered_countries,
                cept_frequencies_data,
            )

        is_scan_list = sub_spec.scan_zone
        scan_list_by_piece[sub_spec.name] = is_scan_list
        channels_by_piece[sub_spec.name] = [c.name for c in zone_channels] + [c.name for c in call_channels]
        marker = (SCAN_LIST_NAME_MARKER if is_scan_list else "") + GEO_ZONE_NAME_MARKER
        # Separate marker for GeneratedZone.roaming_list_name - see its own docstring on why a
        # piece flagged BOTH roaming_zone and scan_zone needs a genuinely different name for
        # each rendering rather than both falling back to the same `name`/`marker` above.
        roaming_marker = ROAMING_LIST_NAME_MARKER + GEO_ZONE_NAME_MARKER

        # Computed once per PIECE (not per country below) and shared by reference across
        # every country-split GeneratedZone this one piece produces - _build_gps_roaming_zones()
        # relies on that shared identity to emit only ONE GPS Roaming entry for a piece that's
        # split across countries, not one duplicate per country (same "keine gps roaming
        # zones anlegen" reasoning as the analogous OV channel-capacity split - see
        # GeneratedZone.gps_roaming_circle's own docstring). None whenever this piece isn't
        # GPS-roaming-flagged at all, so a real circle is never computed for nothing.
        gps_roaming_circle = _geo_zone_circle(sub_spec) if sub_spec.gps_roaming_zone else None

        # A size-split piece's own sub_spec.name already has its own " 1"/" 2"/... suffix
        # baked in (by _split_waypoints_into()/_resolve_oversized_geo_zone(), or already
        # " DL 1"-shaped for a split_by_country piece - see _resolve_geo_zone_by_country()).
        # Stripping the known, un-sanitized `original_name` prefix back off recovers just
        # that suffix, so the final name below can always put the (possibly still-to-be-
        # added) country prefix right after the base name and before it - "+ROUTE DL 1",
        # never "+ROUTE 1 DL" - regardless of whether size-splitting happened before or
        # after country-splitting for this particular piece. This is exact prefix removal
        # on the un-sanitized name (not a reverse-parse of the lossy sanitized one - see
        # DECISIONS.md #18 for why that distinction matters).
        split_suffix = ""
        if sub_spec.name != original_name and sub_spec.name.startswith(original_name):
            split_suffix = sub_spec.name[len(original_name):].strip()

        # A geo-zone whose matched repeaters span more than one country stays ONE combined
        # zone by default (sub_spec.final_country_split=False) - different countries permit
        # different frequency ranges on the same band (70cm notably differs between e.g.
        # Sweden and Germany), but the CEPT legality filter just above already removes any
        # channel that's actually illegal somewhere this piece covers, so the merged zone's
        # own remaining selection is already safe everywhere it's offered. Setting
        # final_country_split=True per zone opts back into the historical behavior instead -
        # split into one zone per country (e.g. "+ALPINE DL"/"+ALPINE OE") - see
        # GeoZoneSpec.final_country_split's own docstring. This also naturally keeps a
        # scan-list/roaming_zone flagged entry's derived ScanList.CSV/RoamingZone.CSV
        # single-country too when the split IS active; anytone._split_scan_list_zone_by_country()/
        # _build_roaming() split on their own where needed (country_suffixes()) regardless of this
        # option - see DECISIONS.md. An unset country (e.g. missing source data) falls back
        # to "Unknown", same as _group_by_country() uses for the auto-generated
        # country/prefix zones.
        if sub_spec.final_country_split:
            by_country: dict[str, list[GeneratedChannel]] = {}
            for channel in zone_channels:
                by_country.setdefault(channel.repeater.country or "Unknown", []).append(channel)
        else:
            by_country = {"": zone_channels}
        multi_country = len(by_country) > 1

        for country, country_channels in by_country.items():
            name_parts = [original_name]
            if multi_country:
                name_parts.append(country_prefix(country))
            if split_suffix:
                name_parts.append(split_suffix)
            name = sanitize_zone_name(marker + " ".join(name_parts), model)
            roaming_list_name = (
                sanitize_zone_name(roaming_marker + " ".join(name_parts), model)
                if sub_spec.roaming_zone else None
            )
            # A single-point zone's own roaming_channels_override (see its own computation
            # above) is relative to the WHOLE piece's zone_channels, computed before this
            # per-country split - intersect it down to just this one country's own channels.
            # In practice a single-point zone almost never spans more than one country, but
            # this keeps the (rare) cross-border case correct rather than leaking another
            # country's own roaming channels into this one's GeneratedZone.
            zone_roaming_channels = (
                None if roaming_channels_override is None
                else [c for c in roaming_channels_override if id(c) in {id(cc) for cc in country_channels}]
            )
            # Same country-intersection as zone_roaming_channels above, for
            # scan_channels_override - see GeneratedZone.scan_channels' own docstring. Also
            # keeps any surviving call_channels member regardless of country (they're never
            # in `country_channels`, which only ever holds real geographically-matched
            # repeater channels) - same "always added regardless of geography" treatment
            # `channels=country_channels + call_channels` below gives them unconditionally.
            call_channel_ids = {id(c) for c in call_channels}
            zone_scan_channels = (
                None if scan_channels_override is None
                else [
                    c for c in scan_channels_override
                    if id(c) in call_channel_ids or id(c) in {id(cc) for cc in country_channels}
                ]
            )
            # Every geo-zone also gets the two FM calling channels (not the APRS ones),
            # regardless of what actually matched geographically - see the module docstring.
            zones.append(
                GeneratedZone(
                    name=name,
                    full_name=marker + " ".join(name_parts),
                    channels=country_channels + call_channels,
                    scan_list=is_scan_list,
                    roaming_zone=sub_spec.roaming_zone,
                    gps_roaming_zone=sub_spec.gps_roaming_zone,
                    gps_roaming_circle=gps_roaming_circle,
                    read_static_talkgroups=sub_spec.read_static_talkgroups,
                    collect_heard_contacts=sub_spec.collect_heard_contacts,
                    # Only a real, >= 2-point "waypoints" route can be further split along
                    # itself later - see GeneratedZone.route_points and _build_roaming()'s
                    # own oversized-roaming-zone split.
                    route_points=sub_spec.points if sub_spec.mode == "waypoints" and len(sub_spec.points) >= 2 else None,
                    roaming_channels=zone_roaming_channels,
                    scan_channels=zone_scan_channels,
                    dropped_channels=list(dropped_by_piece.get(sub_spec.name, [])),
                    scan_dropped_channels=list(scan_dropped_by_piece.get(sub_spec.name, [])),
                    roaming_dropped_channels=list(roaming_dropped_by_piece.get(sub_spec.name, [])),
                    roaming_list_name=roaming_list_name,
                    keep_channel_order=sub_spec.sort_by_distance and len(sub_spec.points) == 1,
                )
            )
    return zones, adjustments, scan_list_by_piece, channels_by_piece, geo_zone_dropped_repeater_ids


def _country_merge_obstacle(
    group: dict[str, list[Repeater]], country: str, repeaters: list[Repeater], max_size: int | None,
) -> str | None:
    """Why `country`'s repeaters cannot share one list with `group`'s, None if they can: every
    input (tx_frequency - what the radio transmits on) must be CEPT-allowed in every country."""
    data = cept_frequencies.default_data()
    for name in (country, *group):
        if not name or not cept_frequencies.has_data(name, data):
            return f"no CEPT frequency data for {name or 'an unknown country'}"
    for other, members in group.items():
        for target, candidates in ((other, repeaters), (country, members)):
            for repeater in candidates:
                if not cept_frequencies.frequency_allowed(target, repeater.tx_frequency, data):
                    return f"{repeater.callsign}'s input {repeater.tx_frequency:.4f} MHz is not allowed in {target}"
    if max_size is not None and len(repeaters) + sum(map(len, group.values())) > max_size:
        return f"together more than {max_size} channels"
    return None


def country_suffixes(
    label: str, repeaters: Sequence[Repeater], max_size: int | None = None,
) -> dict[str, str]:
    """country -> name suffix of the roaming zone or scan list its repeaters go into, "" for
    all of them when one list is enough (DECISIONS #713). The radio picks the channel by
    itself there, so a list holds several countries only where every member may be used in
    each of them. Shared by _build_roaming() and anytone's scan lists. `repeaters`: one entry
    per member, as counted against `max_size`; `label` names the list in the log."""
    by_country: dict[str, list[Repeater]] = {}
    for repeater in repeaters:
        by_country.setdefault(repeater.country, []).append(repeater)
    groups: list[dict[str, list[Repeater]]] = []
    reasons: list[str] = []
    # The largest country first: a small one with other rules is the one that stays apart.
    for country, members in sorted(by_country.items(), key=lambda item: -len(item[1])):
        obstacle = None
        for group in groups:
            reason = _country_merge_obstacle(group, country, members, max_size)
            if reason is None:
                group[country] = members
                break
            obstacle = obstacle or reason
        else:
            groups.append({country: members})
            if obstacle:
                reasons.append(f"{country or 'unknown country'}: {obstacle}")
    if len(groups) <= 1:
        return dict.fromkeys(by_country, "")
    warnings.warn(f"{label} split by country - {'; '.join(reasons)}.")
    suffixes: dict[str, str] = {}
    for group in groups:
        prefixes = [country_prefix(country) for country in group]
        # Names are short: three countries and more are "DL+".
        suffix = "+".join(prefixes) if len(prefixes) <= 2 else f"{prefixes[0]}+"
        suffixes.update(dict.fromkeys(group, suffix))
    return suffixes


def _build_roaming(
    zones: list[GeneratedZone], model
) -> tuple[list[RoamingChannel], list[GeneratedRoamingZone], dict[str, list[tuple[float, float]]]]:
    """From every zone flagged roaming_zone=True (see GeneratedZone.roaming_zone -
    GeneratedZone.name is already final/deduped by the time this runs, so it matches that
    zone's DMRZone.CSV/ScanList.CSV entry exactly), build:

    - the codeplug-wide, deduplicated list of RoamingChannel per distinct (rx_frequency,
      tx_frequency, color_code) combination among every BrandMeister repeater (regular or
      hotspot - hotspots always carry networks={"BrandMeister"}, see
      repeaters._from_hotspot_device()) behind any roaming zone's channels. Two repeaters
      that agree on all three values collapse into the same RoamingChannel, wherever they
      appear - order follows first appearance, zones considered in `zones`' own order.
    - one GeneratedRoamingZone per roaming zone (one entry per distinct repeater, in the
      zone's own channel order - a repeater with e.g. both FM and DMR channels in the zone
      still only contributes once), referencing the RoamingChannel list above by index -
      hence a zone can reference the same index more than once, whenever two of its repeaters
      share a roaming channel. Repeaters of several countries stay together only where every
      input is allowed in all of them, else country_suffixes() splits them (e.g. "+ALPINE
      DL"/"+ALPINE OZ"): AnyTone could auto-select a repeater whose frequency isn't licensed
      in the country the radio is currently in (70cm: Germany 430-440, Denmark 432-438 MHz).
    - if such a group is still over model.max_roaming_channels_per_zone, it's
      further split into contiguous segments (_split_sorted_into_chunks()), each its own
      GeneratedRoamingZone (name suffixed " a", " b", ... via _letter_suffix() - deliberately
      NOT the geo-zone-level split's "1"/"2"/... scheme, since the two splits cut at
      different boundaries and aren't piece-for-piece congruent, even along the same
      underlying route; the country split has always run before). The members are ordered along
      whichever geographic axis is available first: the originating zone's own route
      (GeneratedZone.route_points, for a real >=2-point "waypoints" geo-zone - see
      _build_geo_zones()'s Phase 2) via _project_distance_along_route(), or - the common
      case for OV/Distrikt DOK Voronoi zones and "area"/single-point geo-zones, neither of
      which has a route - a synthetic diameter axis via
      _project_distance_along_spread_axis(). A group that still doesn't fit even after
      _split_sorted_into_chunks() gives up (too many pieces needed) is left as one single,
      still-oversized GeneratedRoamingZone - cpgen.py's own _check_device_limits() still
      hard-refuses to generate rather than silently ship it.

    A repeater with no color code can't produce a roaming channel and is skipped with a
    warning before any size check (so the check only ever counts repeaters that will
    actually end up as members); a zone left with no members that way is dropped, also with
    a warning.
    """
    key_to_index: dict[tuple[float, float, int], int] = {}
    roaming_channels: list[RoamingChannel] = []
    roaming_zones: list[GeneratedRoamingZone] = []
    roaming_zone_points: dict[str, list[tuple[float, float]]] = {}
    max_per_zone = getattr(model, "max_roaming_channels_per_zone", None)

    def _emit(name: str, repeaters: list[Repeater]) -> None:
        member_indexes: list[int] = []
        for repeater in repeaters:
            # Callers only ever pass with_color_code (already filtered, warning and
            # skipping any repeater.color_code is None - see this function's own
            # docstring), so the coordinate/color-code fields used below are resolved.
            assert repeater.color_code is not None
            key = (repeater.rx_frequency, repeater.tx_frequency, repeater.color_code)
            if key not in key_to_index:
                key_to_index[key] = len(roaming_channels)
                roaming_channels.append(RoamingChannel(rx_frequency=key[0], tx_frequency=key[1], color_code=key[2]))
            member_indexes.append(key_to_index[key])
        roaming_zones.append(GeneratedRoamingZone(name=name, channel_indexes=member_indexes))
        roaming_zone_points[name] = [
            (r.latitude, r.longitude) for r in repeaters if r.latitude is not None and r.longitude is not None
        ]

    for zone in zones:
        if not zone.roaming_zone:
            continue
        # zone.roaming_channels, when set, is already the final, capacity-truncated roaming
        # member list a single-point geo-zone's own distance-based truncation computed (see
        # GeneratedZone.roaming_channels' own docstring) - used directly instead of
        # re-deriving is_roaming_channel() over the whole zone, so the size-check/split logic
        # below finds nothing left to do for it (it was already brought under max_per_zone).
        roaming_source = zone.roaming_channels if zone.roaming_channels is not None else [
            c for c in zone.channels if is_roaming_channel(c)
        ]
        seen_repeaters: dict[int, Repeater] = {}
        for channel in roaming_source:
            seen_repeaters.setdefault(id(channel.repeater), channel.repeater)

        # Filtered through the concrete generated channel above before grouping by country,
        # so neither DMR+ nor a non-DMR channel can qualify merely because merged repeater
        # metadata also contains BrandMeister. This is the same central predicate Hytera's
        # regular-channel RoamList renderer uses.
        brandmeister_repeaters = list(seen_repeaters.values())
        if not brandmeister_repeaters:
            warnings.warn(f"Roaming zone {zone.name!r} matched no BrandMeister repeaters.")
            continue

        colored_repeaters = []
        for repeater in brandmeister_repeaters:
            if repeater.color_code is None:
                warnings.warn(f"Roaming zone {zone.name!r}: repeater {repeater.callsign!r} has no color code, skipping.")
                continue
            colored_repeaters.append(repeater)
        if not colored_repeaters:
            warnings.warn(f"Roaming zone {zone.name!r} matched no repeaters with a color code.")
            continue

        # Prefer roaming_list_name over `name` - see its own docstring on why a zone
        # flagged both roaming_zone and scan_list needs a genuinely different rendered
        # name here than its ScanList.CSV entry gets, instead of both falling back to
        # the same zone.name.
        base_name = zone.roaming_list_name or zone.name
        suffixes = country_suffixes(f"Roaming zone {zone.name!r}", colored_repeaters, max_per_zone)
        for suffix in dict.fromkeys(suffixes[repeater.country] for repeater in colored_repeaters):
            with_color_code = [r for r in colored_repeaters if suffixes[r.country] == suffix]
            name = sanitize_zone_name(f"{base_name} {suffix}", model) if suffix else base_name

            chunks = None
            route_points = zone.route_points
            if max_per_zone is not None and len(with_color_code) > max_per_zone:
                if route_points is not None:
                    ordered = sorted(
                        with_color_code,
                        key=lambda r, route_points=route_points: _project_distance_along_route(
                            r.latitude or 0.0, r.longitude or 0.0, route_points
                        ),
                    )
                else:
                    # No route to project onto (an "area"/single-point geo-zone, or - the
                    # common case - an OV/Distrikt DOK Voronoi zone) - fall back to a
                    # synthetic geographic axis instead of leaving the zone unsplit and
                    # silently over model.max_roaming_channels_per_zone (see
                    # _project_distance_along_spread_axis()'s own docstring).
                    axis_projection = _project_distance_along_spread_axis(with_color_code)
                    ordered = sorted(with_color_code, key=lambda r: axis_projection[id(r)])
                chunks = _split_sorted_into_chunks(ordered, max_per_zone)

            if chunks is not None and len(chunks) > 1:
                for i, chunk in enumerate(chunks):
                    _emit(f"{name} {_letter_suffix(i)}", chunk)
            else:
                _emit(name, with_color_code)

    return roaming_channels, roaming_zones, roaming_zone_points


def _parse_hotspot_zone(entry: dict[str, Any]) -> HotspotZoneSpec:
    try:
        name = str(entry["name"])
        callsigns = [str(callsign).strip().upper() for callsign in entry["callsigns"]]
    except (KeyError, TypeError) as exc:
        raise CodeplugError(f"Invalid hotspot_zones entry {entry!r}: {exc}") from exc
    if not callsigns:
        raise CodeplugError(f"hotspot_zones entry {name!r} needs at least one callsign.")
    return HotspotZoneSpec(name=name, callsigns=callsigns)


def _build_hotspot_zones(
    channels: list[GeneratedChannel], hotspot_zone_entries: list[dict[str, Any]], model
) -> list[GeneratedZone]:
    if not hotspot_zone_entries:
        return []

    hotspot_channels = [channel for channel in channels if channel.repeater.is_hotspot]
    zones = []
    for entry in hotspot_zone_entries:
        spec = _parse_hotspot_zone(entry)
        wanted = set(spec.callsigns)
        zone_channels = sorted(
            (channel for channel in hotspot_channels if channel.repeater.callsign in wanted),
            key=lambda c: (c.repeater.callsign, c.mode, c.network or ""),
        )
        if not zone_channels:
            warnings.warn(f"Hotspot zone {spec.name!r} matched no hotspots.")
            continue
        name = sanitize_zone_name(HOTSPOT_ZONE_NAME_MARKER + spec.name, model)
        zones.append(GeneratedZone(name=name, channels=zone_channels))
    return zones


# (config flag, zone label, channel-name prefix, channel plan) - see license_free.py.
_LICENSE_FREE_BANDS = [
    ("marine", "MARINE", "MARINE", license_free.MARINE_CHANNELS),
    ("pmr", "PMR446", "PMR", license_free.PMR446_CHANNELS),
    ("freenet", "FREENET", "FREENET", license_free.FREENET_CHANNELS),
    ("lpd", "LPD433", "LPD", license_free.LPD433_CHANNELS),
]

# Bands eligible for the combined "license_free_scan_list" - every _LICENSE_FREE_BANDS entry
# except Marine VHF, which (unlike PMR446/Freenet/LPD433) needs a real marine-radio operator's
# certificate in most jurisdictions and so isn't actually license-free.
_COMBINED_LICENSE_FREE_SCAN_LIST_BANDS = frozenset({"pmr", "freenet", "lpd"})

# Bands whose channels may transmit when the user ticks "<band>_tx" (owner). Marine never:
# it needs a ship station licence and an operator certificate, not just an approved radio.
LICENSE_FREE_TX_BANDS = frozenset({"pmr", "freenet", "lpd"})


def _combined_license_free_scan_list_name(zones: list[GeneratedZone], model) -> str:
    """Name a summary after its source zones without letting AnyTone's short name field
    silently omit the final source or total member count. PMR/FRE/LPD is the unambiguous
    compact form when all three full zone labels plus the count do not fit."""
    labels = [zone.name.removeprefix(LICENSE_FREE_ZONE_NAME_MARKER) for zone in zones]
    suffix = f" {sum(len(zone.channels) for zone in zones)}"
    abbreviations = {"PMR446": "PMR", "FREENET": "FREENET", "LPD433": "LPD"}
    compact_abbreviations = {"PMR446": "PMR", "FREENET": "FRE", "LPD433": "LPD"}
    names = [
        "+".join(labels) + suffix,
        "+".join(abbreviations.get(label, label) for label in labels) + suffix,
        "+".join(compact_abbreviations.get(label, label) for label in labels) + suffix,
    ]
    name = next((candidate for candidate in names if len(candidate) <= model.channel_name_max_length), names[-1])
    return sanitize_zone_name(name, model)


def chosen_power_level(model, tx_power: str) -> str:
    """Codeplug.tx_power if the model has that level, else its highest one (the default; also
    after a change to a radio with other levels)."""
    levels = [key for key, _watts in model.power_levels]
    return tx_power if tx_power in levels else levels[-1]


def channel_power_level(codeplug: Codeplug, model, generated: GeneratedChannel | None = None) -> str:
    """The transmit power level a channel gets: the codeplug's own, a non_amateur channel the
    legal one below it. Without `generated`: a channel the backend itself adds (APRS)."""
    if generated is not None and generated.non_amateur:
        return low_power_step(model, generated.max_power_w, codeplug.tx_power)[0]
    return chosen_power_level(model, codeplug.tx_power)


def low_power_step(model, max_power_w: float | None, tx_power: str = "") -> tuple[str, float | None]:
    """(level, its watts) for a non_amateur channel: the highest of the model's `power_levels`
    within `max_power_w`, else the lowest; never above the level chosen for the codeplug
    (`tx_power`)."""
    levels = [key for key, _watts in model.power_levels]
    steps = model.power_levels[:levels.index(chosen_power_level(model, tx_power)) + 1]
    if max_power_w is not None:
        fitting = [step for step in steps if step[1] is not None and step[1] <= max_power_w + 1e-9]
        if fitting:
            return max(fitting, key=lambda step: step[1])
    return steps[0]


def _transmit_power_text(model, allowed_w: float, antenna: str, tx_power: str) -> tuple[bool, str]:
    """(limit known to be kept, log sentence) for the level low_power_step() picks."""
    watts = low_power_step(model, allowed_w, tx_power)[1]
    name = getattr(model, "name", "the radio")
    text = f"transmits: at most {allowed_w:.2g} W allowed at the radio with {antenna}"
    if watts is None:
        return False, f"{text}, but {name} gets its lowest level, whose watts cpgen does not know. The limit is not verified."
    if watts > allowed_w + 1e-9:
        return False, f"{text}, but {name} gets its lowest level, {watts:g} W. The limit is exceeded."
    return True, f"{text}; {name} set to {watts:g} W."


def _build_license_free_zones(
    flags: dict[str, bool], model, tx_power: str = ""
) -> tuple[list[GeneratedZone], list[GeneratedZone]]:
    """Build one "listen-only" zone per enabled band flag (marine/pmr/freenet/lpd in
    `flags`), from the fixed channel plans in license_free.py - static, non-amateur simplex
    frequencies, not sourced from any repeater API or grouped by country. Deliberately
    bypasses model.bands (a device's receive coverage is normally far wider than its
    transmit allocation, which is what model.bands represents - see _build_channels()), but
    honors an explicit model.frequency_ranges_mhz hardware range when one is known. Every
    surviving channel here is marked non_amateur, and listen_only=True unless its band is in
    LICENSE_FREE_TX_BANDS and "<band>_tx" is set; the manufacturer module turns listen_only
    into a transmit-prohibited channel (AnyTone's "PTT Prohibit"/OpenGD77's "Rx Only").

    Each band's own zone is additionally marked scan_list=True when `flags` has that band's
    own "<band>_scan_list" set (e.g. "pmr_scan_list") - a no-op if the band itself is off,
    since then no zone for it exists to mark.

    Returns (zones, combined_scan_zones). `combined_scan_zones` holds only the eligible
    PMR446/Freenet/LPD433 zones whose own scan-list flag is selected, for generate_zones()
    to combine when `license_free_scan_list` is set. It reuses the exact same
    GeneratedChannel objects as the individual lists rather than copies."""
    zones = []
    combined_scan_zones = []
    for flag_name, zone_label, channel_prefix, plan in _LICENSE_FREE_BANDS:
        if not flags.get(flag_name):
            continue
        channels = []
        max_erp_w = license_free.MAX_ERP_W.get(flag_name)
        max_power_w = None if max_erp_w is None else max_tx_power_w(max_erp_w, license_free.WHIP_GAIN_DBI)
        transmit = flag_name in LICENSE_FREE_TX_BANDS and bool(flags.get(f"{flag_name}_tx"))
        for label, frequency in plan:
            if not _frequencies_supported(model, frequency, frequency):
                continue
            repeater = Repeater(
                callsign=f"{channel_prefix}{label}", rx_frequency=frequency, tx_frequency=frequency,
                band="", modes={"FM"},
            )
            name = sanitize_channel_name(
                repeater.callsign, model.channel_name_allowed_chars, model.channel_name_max_length
            )
            channels.append(GeneratedChannel(
                name=name, repeater=repeater, mode="FM", non_amateur=True,
                max_power_w=max_power_w,
                listen_only=not (transmit and transmit_supported_by_model(model, frequency)),
            ))
        if not channels:
            continue
        if max_power_w is not None and any(not channel.listen_only for channel in channels):
            kept, text = _transmit_power_text(model, max_power_w, "a 40 cm whip antenna", tx_power)
            if not kept:
                warnings.warn(f"{zone_label} {text}")
        zone_name = sanitize_zone_name(LICENSE_FREE_ZONE_NAME_MARKER + zone_label, model)
        zone = GeneratedZone(
            name=zone_name,
            channels=channels,
            scan_list=bool(flags.get(f"{flag_name}_scan_list")),
            scan_list_name=sanitize_zone_name(f"{zone_name} {len(channels)}", model),
        )
        zones.append(zone)
        if flag_name in _COMBINED_LICENSE_FREE_SCAN_LIST_BANDS and zone.scan_list:
            combined_scan_zones.append(zone)
    return zones, combined_scan_zones


# Receive coverage assumed for a radio's bands when the model declares no
# frequency_ranges_mhz: the usual 136-174 / 400-480 MHz of 2 m / 70 cm radios, 66-88 MHz for
# 4 m. Business radio lies outside the amateur bands, so model.bands alone says nothing.
_BUSINESS_RADIO_BAND_COVERAGE = {"2m": (136.0, 174.0), "70cm": (400.0, 480.0), "4m": (66.0, 88.0)}


def _business_radio_received(model, frequency: float) -> bool:
    if not _frequencies_supported(model, frequency, frequency):
        return False
    bands = set(getattr(model, "bands", ()) or ("2m", "70cm"))
    return any(
        low <= frequency <= high
        for band, (low, high) in _BUSINESS_RADIO_BAND_COVERAGE.items() if band in bands
    )


def _build_business_radio_zone(
    rows: list[dict[str, Any]], model, antenna_gain_dbi: float = 0.0, cable_loss_db: float = 0.0,
    tx_power: str = "",
) -> GeneratedZone | None:
    """One zone "/BETRIEBSFUNK" from the active business radio rows (business_radio.py,
    DECISIONS #624). Every channel is non_amateur (no APRS, no roaming) and receive-only
    unless its row allows transmitting and the radio transmits there; its power follows the
    row's ERP limit (low_power_step()). The antenna counts at least as the license-free whip:
    0 dBi is also the station's untouched default, and it would allow 1.64 times the ERP. A
    frequency the radio cannot receive is dropped with a warning. Never a scan list
    (DECISIONS #617: owner, unchangeable) - scan_list stays False and the channels carry
    business_radio=True, which every scan-list path refuses."""
    import business_radio as business_radio_module

    specs = business_radio_module.resolve_rows(rows)
    if not specs:
        return None
    antenna_gain_dbi = max(antenna_gain_dbi, license_free.WHIP_GAIN_DBI)
    antenna = f"{antenna_gain_dbi:g} dBi antenna gain and {cable_loss_db:g} dB cable loss"
    channels: list[GeneratedChannel] = []
    dropped: list[str] = []
    dcs_dropped: list[str] = []
    for spec in specs:
        if not (spec.mode in set(model.modes) and _business_radio_received(model, spec.rx)):
            dropped.append(f"{spec.name} {spec.rx:.5f} MHz {spec.mode}")
            continue
        dcs_rx, dcs_tx = (spec.dcs_rx, spec.dcs_tx) if spec.mode == "FM" else (None, None)
        if (dcs_rx or dcs_tx) and not getattr(model, "dcs_tones", False):
            # Only formats with a verified DCS notation write it (OpenGD77 CSV, qdmr/RadioFoundry).
            dcs_dropped.append(spec.name)
            dcs_rx = dcs_tx = None
        transmit = spec.transmit and transmit_supported_by_model(model, spec.tx) and _business_radio_received(model, spec.tx)
        repeater = Repeater(
            callsign=spec.name, rx_frequency=spec.rx, tx_frequency=spec.tx, band="",
            modes={spec.mode}, color_code=spec.color_code,
            ctcss_uplink=None if dcs_tx else spec.ctcss_tx, ctcss_downlink=None if dcs_rx else spec.ctcss_rx,
            dcs_uplink=dcs_tx, dcs_downlink=dcs_rx,
        )
        name = sanitize_channel_name(spec.name, model.channel_name_allowed_chars, model.channel_name_max_length)
        max_power_w = None if spec.max_erp_w is None else business_radio_module.max_tx_power_w(
            spec.max_erp_w, antenna_gain_dbi, cable_loss_db)
        # Owner: "wenn ein Gerät keine 20 kHz kann beim Betriebsfunk, dann 25-kHz-Kanäle
        # programmieren". No supported radio has a 20 kHz setting (every backend writes 12.5
        # or 25 kHz only), so a 20 kHz assignment becomes a 25 kHz (wide) channel.
        channels.append(GeneratedChannel(
            name=name, repeater=repeater, mode=spec.mode, non_amateur=True, business_radio=True,
            max_power_w=max_power_w, listen_only=not transmit, wide_band=spec.bandwidth_khz > 12.5,
            contact=(spec.contact, "") if spec.mode == "DMR" and spec.contact else None,
            timeslot=spec.slot if spec.mode == "DMR" else None,
        ))
        if transmit:
            text = "transmits without a known power limit; set to the radio's lowest level." if max_power_w is None \
                else f"(ERP {spec.max_erp_w:g} W) {_transmit_power_text(model, max_power_w, antenna, tx_power)[1]}"
            warnings.warn(f"Business radio {name!r} {text}")
    conformity = business_radio_conformity(model)
    if conformity != BUSINESS_RADIO_DECLARED and any(not c.listen_only for c in channels):
        # The GUI warns when "Senden erlauben" is ticked; this is the same check again at
        # generation (owner), for a config written elsewhere (CLI, MCP, by hand).
        warnings.warn(
            f"Business radio: transmitting enabled on {getattr(model, 'name', 'a radio')}, whose "
            f"conformity for business radio is {conformity} - transmitting needs a frequency "
            "assignment and a radio declared for that use. Not legal advice."
        )
    if dcs_dropped:
        warnings.warn(
            f"Business radio: DCS not written for {getattr(model, 'name', 'this radio')} (no verified "
            f"DCS format for its files yet), channel(s) without a tone: {', '.join(dcs_dropped)}"
        )
    if dropped:
        warnings.warn(
            f"Business radio: {len(dropped)} channel(s) dropped - mode or frequency not supported by "
            f"{getattr(model, 'name', 'the radio')}: {', '.join(dropped)}"
        )
    if not channels:
        return None
    return GeneratedZone(
        name=sanitize_zone_name(BUSINESS_RADIO_ZONE_NAME_MARKER + BUSINESS_RADIO_ZONE_LABEL, model),
        channels=channels, scan_list=False,
    )


def device_zone_content_default(model) -> str:
    return getattr(model, "zone_content_default", DEFAULT_ZONE_CONTENT)


def resolve_zone_content(model, own: str | None = None, global_value: str | None = None) -> str:
    """The content of one zone. Owner: a codeplug's own setting wins; otherwise the global
    zone's - unless the device has another default than global zones have, then the
    device's default counts (VR-N76: its small zones are split by default even when the
    global zone says "combined")."""
    for value in (own, global_value):
        if value is not None and value not in ZONE_CONTENTS:
            raise CodeplugError(f"Unknown zone content {value!r}, allowed: {', '.join(ZONE_CONTENTS)}")
    device_default = device_zone_content_default(model)
    if own:
        return own
    if global_value and device_default == DEFAULT_ZONE_CONTENT:
        return global_value
    return device_default


def _zone_content_parts(content: str) -> list[tuple[bool, bool, bool]]:
    """(with_repeaters, with_calls, calls_zone_marker) per device zone one configured zone
    becomes - the one place geo zones and OV/Distrikt zones read `content` from."""
    return {
        ZONE_CONTENT_COMBINED: [(True, True, False)],
        ZONE_CONTENT_REPEATERS: [(True, False, False)],
        ZONE_CONTENT_CALLS: [(False, True, False)],
        ZONE_CONTENT_SEPARATE: [(True, False, False), (False, True, True)],
    }[content]


def _mark_calls_zone(zone: GeneratedZone, model) -> None:
    """The calling/OV half of a "separate" zone: marked name, and no roaming/talkgroup
    features - those only concern the repeaters, which live in the other half."""
    zone.full_name = CALL_APRS_ZONE_NAME_MARKER + (zone.full_name or zone.name)
    zone.name = sanitize_zone_name(CALL_APRS_ZONE_NAME_MARKER + zone.name, model)
    zone.roaming_zone = False
    zone.gps_roaming_zone = False
    zone.gps_roaming_circle = None
    zone.roaming_channels = None
    zone.roaming_list_name = None
    zone.read_static_talkgroups = False
    zone.collect_heard_contacts = False
    zone.calls_part = True


def _place_calls_zones(zones: list[GeneratedZone]) -> list[GeneratedZone]:
    """Owner: the calling/OV half of a split zone directly after its repeater zone (after
    the last piece, if that one was split for size), not among the other "." names."""
    calls_by_key: dict[str | None, list[GeneratedZone]] = {}
    for zone in zones:
        if zone.calls_part:
            calls_by_key.setdefault(zone.content_key, []).append(zone)
    regular = [zone for zone in zones if not zone.calls_part]
    last_index = {zone.content_key: index for index, zone in enumerate(regular)}
    result: list[GeneratedZone] = []
    for index, zone in enumerate(regular):
        result.append(zone)
        if last_index.get(zone.content_key) == index:
            result.extend(calls_by_key.pop(zone.content_key, []))
    for leftover in calls_by_key.values():  # repeater half came out empty
        result.extend(leftover)
    return result


# Group-key suffix of the calling/OV half of a "separate" OV/Distrikt zone.
_CALLS_KEY_SUFFIX = "\x01calls"


@dataclass
class _ContentGroups:
    """OV/Distrikt groups after applying each key's zone content (_split_groups_by_content())."""

    groups: dict[str, list[GeneratedChannel]]
    # part key -> its configured key (DOK/Distrikt)
    origin: dict[str, str]
    # part keys that get the calling channels appended
    call_keys: set[str]
    # part keys without repeaters: no roaming, kept even with no OV channel of their own
    calls_only_keys: set[str]
    # part keys that are the second ("separate") zone
    calls_zone_keys: set[str]
    # part keys that are the first (repeater) zone of a "separate" one
    split_repeater_keys: set[str]


def _split_groups_by_content(
    groups: dict[str, list[GeneratedChannel]], keys, content_for_key, ov_channel_ids: frozenset[int],
) -> _ContentGroups:
    result = _ContentGroups({}, {}, set(), set(), set(), set())
    for key in keys:
        members = groups.get(key, [])
        content = content_for_key(key) if content_for_key else ZONE_CONTENT_COMBINED
        for with_repeaters, with_calls, calls_zone in _zone_content_parts(content):
            part_key = key + _CALLS_KEY_SUFFIX if calls_zone else key
            result.groups[part_key] = [
                c for c in members if (with_calls if id(c) in ov_channel_ids else with_repeaters)
            ]
            result.origin[part_key] = key
            if with_calls:
                result.call_keys.add(part_key)
            if not with_repeaters:
                result.calls_only_keys.add(part_key)
            if calls_zone:
                result.calls_zone_keys.add(part_key)
            elif content == ZONE_CONTENT_SEPARATE:
                result.split_repeater_keys.add(part_key)
    return result


def _build_geo_zones_by_content(
    channels: list[GeneratedChannel], geo_zone_entries: list[dict[str, Any]], model,
    call_channels: list[GeneratedChannel], ov_channel_ids: set[int], content_for_name, *,
    extra_repeaters: dict[str, list[Repeater]] | None = None, **kwargs,
) -> tuple[list[GeneratedZone], list[GeoZoneAdjustment], dict[str, bool], dict[str, list[str]], set[int]]:
    """_build_geo_zones() once per kind of zone part (see _zone_content_parts()): the
    repeater part matches only repeaters (OV channels left out) and gets no calling
    channels - so it keeps the zone's full capacity -, the calling part matches only OV
    channels and gets the calling channels. Splitting and capacity handling stay those of
    _build_geo_zones()."""
    repeater_pool = [c for c in channels if id(c) not in ov_channel_ids]
    ov_pool = [c for c in channels if id(c) in ov_channel_ids]
    # One _build_geo_zones() call per (entry, part), so every zone knows its configured zone
    # (GeneratedZone.content_key) - see _place_calls_zones().
    runs: list[tuple[str, tuple[bool, bool, bool], dict[str, Any], bool]] = []
    for entry in geo_zone_entries:
        name = str(entry.get("name", "")) if isinstance(entry, dict) else ""
        content = content_for_name(name)
        for part in _zone_content_parts(content):
            runs.append((name, part, entry, content == ZONE_CONTENT_SEPARATE))
    zones: list[GeneratedZone] = []
    adjustments: list[GeoZoneAdjustment] = []
    scan_lists: dict[str, bool] = {}
    channels_by_piece: dict[str, list[str]] = {}
    dropped: set[int] = set()
    for name, (with_repeaters, with_calls, calls_zone), entry, separate in runs:
        pool = channels if with_repeaters and with_calls else repeater_pool if with_repeaters else ov_pool
        run_zones, run_adjustments, run_scans, run_channels, run_dropped = _build_geo_zones(
            pool, [entry], model, call_channels if with_calls else [],
            extra_repeaters=extra_repeaters if with_repeaters else None, **kwargs,
        )
        if not with_repeaters:
            for zone in run_zones:
                if calls_zone:
                    _mark_calls_zone(zone, model)
                else:
                    zone.roaming_zone = zone.gps_roaming_zone = False
                    zone.roaming_channels = None
            if calls_zone:
                prefix = CALL_APRS_ZONE_NAME_MARKER
                run_scans = {prefix + name: value for name, value in run_scans.items()}
                run_channels = {prefix + name: value for name, value in run_channels.items()}
                run_adjustments = []  # the repeater part already reports this zone's adjustments
        for zone in run_zones:
            zone.content_key = name
            zone.repeaters_part = separate and not calls_zone
        zones.extend(zone for zone in run_zones if zone.channels)
        adjustments.extend(run_adjustments)
        scan_lists.update(run_scans)
        channels_by_piece.update(run_channels)
        dropped |= run_dropped
    return zones, adjustments, scan_lists, channels_by_piece, dropped


def is_synthetic_aprs_channel(channel: GeneratedChannel) -> bool:
    """Whether `channel` is one of the always-generated APRS channels of the band plan
    (bandplan.APRS_LABELS) - the one test cpsprogrammer.py (Hytera/VGC exclusion) and vgc.py
    (the VR-N76's fixed APRS slot replaces them) share."""
    return channel.repeater.callsign in bandplan_module.APRS_LABELS.values()


# DMR simplex convention for the digital-voice calling channel: color code 1, timeslot 1,
# talkgroup 99 ("Create a Digital channel with Tx/Rx frequencies the same, CC 1, TS 1 and
# Talk Group 99", <https://www.qsl.net/mark/W9MBD%20DMR%20Repeater.pdf>; the DMR-MARC
# guideline "simplex is TS1 and CC1"). Radios only hear each other with all three equal.
DV_CALL_DMR_COLOR_CODE = 1
DV_CALL_DMR_TIMESLOT = 1
SIMPLEX_TALKGROUP_ID = 99
DV_CALL_DMR_CONTACT = (SIMPLEX_TALKGROUP_ID, "99/Simplex")


def _build_call_aprs_channels(
    plan: list[tuple[str, str, float, bool, str]], model, frequency_suffix: bool = False,
    modes: list[str] | None = None,
) -> list[GeneratedChannel]:
    """One simplex GeneratedChannel per (label, band, frequency, wide_band, mode) entry in
    `plan` (the band plan's call_plan()/dv_call_plan()/aprs_plan()) - like
    _build_ov_channels(), subject to the normal model.bands filter (these are genuine
    amateur-radio frequencies, unlike the license-free plans, which deliberately bypass it).
    A mode the radio can't do is left out; `modes` (the codeplug's mode filter) is given only
    for the digital calling channels - the FM ones were always in every codeplug."""
    device_bands = set(getattr(model, "bands", ())) or None
    channels = []
    compact = getattr(model, "compact_names", False)
    for label, band, frequency, wide_band, mode in plan:
        suffix = frequency_suffix
        if compact and label == bandplan_module.CALL_LABELS.get(band):
            # VR-N76: 10 characters - "FMW CALL 2M" with its frequency digits was cut to
            # "FMW CAL500" (bandplan.COMPACT_CALL_LABELS).
            label, suffix = bandplan_module.COMPACT_CALL_LABELS[band], False
        if device_bands and band not in device_bands:
            continue
        if mode not in model.modes or (modes and mode not in modes):
            continue
        if not _frequencies_supported(model, frequency, frequency):
            continue
        dmr = mode == "DMR"
        repeater = Repeater(
            callsign=label, rx_frequency=frequency, tx_frequency=frequency, band=band, modes={mode},
            color_code=DV_CALL_DMR_COLOR_CODE if dmr else None,
        )
        name = _simplex_channel_name(label, band, frequency, model, suffix)
        channels.append(GeneratedChannel(
            name=name, repeater=repeater, mode=mode, wide_band=wide_band,
            contact=DV_CALL_DMR_CONTACT if dmr else None, timeslot=DV_CALL_DMR_TIMESLOT if dmr else None,
        ))
    return channels


def _build_manual_call_channels(
    entries: Sequence[Any], bands: list[str] | None, modes: list[str] | None, name_builder, model,
    plan: "bandplan_module.Bandplan",
) -> list[GeneratedChannel]:
    """The manual channels marked call_frequency (ManualChannelSpec, DECISIONS #643) - added
    to the band plan's calling channels, so every zone that gets calling channels gets them
    too, independent of their location. The codeplug's band and mode filter applies, its
    network and country filter does not (a calling frequency belongs to no network)."""
    specs = manual_channels_module.ManualChannelsConfig.from_list(list(entries or [])).channels
    candidates = [spec.to_repeater() for spec in specs if spec.call_frequency]
    if not candidates:
        return []
    return _build_channels(_filter_repeaters(candidates, None, bands, modes, None), modes, name_builder, model, plan)


def _build_call_aprs_zone(
    call_channels: list[GeneratedChannel], aprs_channels: list[GeneratedChannel], model
) -> GeneratedZone | None:
    """The fixed CALL/APRS zone - both calling channels plus both APRS channels (whichever
    of the four survived model.bands filtering in _build_call_aprs_channels()), or None if
    the device's bands ruled out every one of them."""
    zone_channels = call_channels + aprs_channels
    if not zone_channels:
        return None
    name = sanitize_zone_name(CALL_APRS_ZONE_NAME_MARKER + "CALL APRS", model)
    return GeneratedZone(name=name, channels=zone_channels)


def _build_manual_channels_zone(channels: list[GeneratedChannel], model) -> GeneratedZone | None:
    """The opt-in "all manual channels" zone (see generate_zones()'s own
    `manual_channels_zone` flag) - every channel whose repeater came from a
    "manual_channels:" config entry (manual_channels.ManualChannelSpec.to_repeater()'s own
    `sources={"manual": True}` marker), regardless of which country/prefix zone it would
    otherwise have ended up in. None if there are no manual channels at all - nothing to
    build a zone from, same "no channels survived, no zone" convention as
    _build_call_aprs_zone() above."""
    zone_channels = [channel for channel in channels if channel.repeater.sources.get("manual")]
    if not zone_channels:
        return None
    name = sanitize_zone_name(MANUAL_CHANNELS_ZONE_NAME_MARKER + "Manuelle Kanäle", model)
    return GeneratedZone(name=name, channels=zone_channels)


def _build_ov_channels(
    ov_channels: list[ov_frequenzen.OvChannelSpec], model, repeaters: Sequence[Repeater] = (),
) -> list[GeneratedChannel]:
    """Build one GeneratedChannel per already-resolved OV entry (see cpgen.py's
    _load_ov_data(), which reads DARC-DOK.yaml and converts each entry's own Maidenhead
    locator to a latitude/longitude - no geocoding involved - before this ever runs) - an
    FM simplex channel named "-<DOK><Ortsverband>" (see
    ov_frequenzen.channel_label()). Subject to the same model.bands hard filter a real
    repeater gets (unlike license-free channels, these are genuine amateur-radio
    frequencies, so a device with no 23cm hardware correctly never gets a 23cm OV channel) -
    but, like license-free channels, never grouped into an automatic country/prefix zone
    (see generate_zones()'s own exclusion of these from country_channels). Simply being
    added to the same `channels` list generate_zones() passes to _build_geo_zones() is what
    makes an OV channel automatically join any geo_zone its own coordinates fall within - no
    separate logic needed for that part.

    An OV entry whose own frequency matches a REAL repeater's own RX frequency somewhere in
    Germany (`repeaters` - generate_zones()'s own raw, unfiltered parameter, so this still
    catches a match even for a codeplug whose own "countries:" config excludes Germany, since
    every OV entry is German data regardless of that filter) is skipped entirely instead of
    generated as a redundant simplex channel - explicitly requested: such an entry isn't
    really a standalone simplex/round-table frequency, it's the OV's own way of saying "meet
    on repeater X's frequency" (e.g. DOK B06's own listed 438.800 MHz is DB0ZB's real RX
    frequency, not a genuine simplex channel). Deliberately no geographic proximity check
    (explicitly requested, despite 70cm/2m channels being reused nationwide under normal
    frequency planning) - any same-country repeater on that exact frequency is enough."""
    device_bands = set(getattr(model, "bands", ())) or None
    german_repeater_frequencies = {
        round(repeater.rx_frequency, 4) for repeater in repeaters if repeater.country == "Germany"
    }
    channels = []
    for entry in ov_channels:
        if entry.latitude is None or entry.longitude is None:
            continue
        if device_bands and entry.band not in device_bands:
            continue
        if not _frequencies_supported(model, entry.frequency, entry.frequency):
            continue
        if round(entry.frequency, 4) in german_repeater_frequencies:
            continue
        repeater = Repeater(
            callsign=entry.dok, rx_frequency=entry.frequency, tx_frequency=entry.frequency,
            band=entry.band, modes={"FM"}, city=entry.ortsverband, country="Germany",
            latitude=entry.latitude, longitude=entry.longitude,
        )
        label = ov_frequenzen.channel_label(entry.dok, entry.ortsverband)
        name = _simplex_channel_name(label, entry.band, entry.frequency, model)
        channels.append(GeneratedChannel(name=name, repeater=repeater, mode="FM", wide_band=True))
    return channels


def _assign_nearest_site(
    channels: list[GeneratedChannel], sites: dict[str, tuple[float, float]]
) -> dict[str, list[GeneratedChannel]]:
    """Groups `channels` by whichever `sites` entry (key -> (lat, lon)) is nearest, by
    great-circle distance (_haversine_km()) - the standard nearest-site definition of a
    Voronoi cell, with no "too far away" cutoff (matching a real Voronoi diagram's own
    unbounded cells), so a channel in a region with sparse site coverage can still end up
    assigned to a fairly distant one. Used by _dok_group_data() (sites = every geocoded
    Ortsverband) - a Distrikt zone no longer runs its own nearest-site assignment at all,
    see _build_dok_distrikt_zones()'s own docstring for why. A channel with no known
    coordinates is left unassigned. Returns one (possibly empty) list per site key, same
    keys as `sites`."""
    groups: dict[str, list[GeneratedChannel]] = {key: [] for key in sites}
    if not sites:
        return groups
    # Vectorized over the sites (numpy): the per-pair Python loop was 16.8 million
    # _haversine_km() calls, about 67 s, in one PD755 build with 57 OVs. Same formula, and
    # argmin keeps min()'s first-key tie-break in the sites' own order.
    import numpy as np

    keys = list(sites)
    site_lat = np.radians(np.array([sites[key][0] for key in keys], dtype=float))
    site_lon = np.radians(np.array([sites[key][1] for key in keys], dtype=float))
    cos_site_lat = np.cos(site_lat)
    for channel in channels:
        lat, lon = channel.repeater.latitude, channel.repeater.longitude
        if lat is None or lon is None:
            continue
        lat_r, lon_r = math.radians(lat), math.radians(lon)
        a = np.sin((site_lat - lat_r) / 2) ** 2 + math.cos(lat_r) * cos_site_lat * np.sin((site_lon - lon_r) / 2) ** 2
        groups[keys[int(np.argmin(a))]].append(channel)
    return groups


def _cell_circle(cell: list[list[tuple[float, float]]]) -> tuple[float, float, float] | None:
    """The minimal circle (center_lat, center_lon, radius_km) enclosing every vertex across
    every polygon in `cell` (a Voronoi cell - a single-entry list for a per-OV zone, one
    polygon per member Ortsverband for a Distrikt zone's own union, see
    _build_dok_voronoi_zones()/_build_dok_distrikt_zones()) - the real geo-fence circle a
    GPS-Roaming-flagged OV/Distrikt zone's own GPSRoamingZone entry should use (see
    GeneratedZone.gps_roaming_circle's own docstring). Around the AREA, not a sparser point
    set that could leave part of the zone's own territory outside the circle - explicitly
    requested for this exact computation before it moved here from
    _build_gps_roaming_zones(): "den minimalen geographischen Umkreis um den Distrikt oder
    OV". None if `cell` has no vertices at all (shouldn't happen for a non-empty `cell`, but
    matches _build_gps_roaming_zones()'s own prior defensive skip)."""
    vertices = [point for polygon in cell for point in polygon]
    if not vertices:
        return None
    origin_lat = sum(lat for lat, _lon in vertices) / len(vertices)
    origin_lon = sum(lon for _lat, lon in vertices) / len(vertices)
    xy_points = [_local_xy(lat, lon, origin_lat, origin_lon) for lat, lon in vertices]
    center_xy, radius_km = _min_enclosing_circle(xy_points)
    center_lat, center_lon = _xy_to_latlon(center_xy[0], center_xy[1], origin_lat, origin_lon)
    return (center_lat, center_lon, radius_km)


def _zones_from_groups(
    groups: dict[str, list[GeneratedChannel]],
    cell_by_key: dict[str, list[list[tuple[float, float]]]],
    label_anchor_by_key: dict[str, tuple[float, float]],
    selected_keys: set[str],
    name_for_key,
    model,
    *,
    call_channels: list[GeneratedChannel] | None = None,
    roaming_keys: frozenset[str] = frozenset(),
    gps_roaming_keys: frozenset[str] = frozenset(),
    scan_keys: frozenset[str] = frozenset(),
    allow_split: bool = True,
    content: _ContentGroups | None = None,
) -> tuple[list[GeneratedZone], dict[int, list[list[tuple[float, float]]]], dict[int, tuple[float, float]]]:
    """Turns `groups` (site key -> member channels, from _assign_nearest_site(), already
    widened with each key's own OV round-table channel(s) by the caller) into one
    GeneratedZone per SELECTED key with at least one member - chunking it (same
    _pack_channels_into_chunks() machinery a country's own auto-zones use, so no single
    entry - DOK or Distrikt - ever ends up split across two zones on its own) whenever it
    exceeds model.max_channels_per_zone. A key not in `selected_keys` is skipped entirely,
    same as one with no members - this is what makes a checkbox's own state matter: the
    grouping itself (who's nearest whom) never depends on selection, only which group
    actually becomes a real zone does. `name_for_key(key)` builds each zone's own base name
    (marker + label); a chunked key's own zones get a "<base> <first>-<last>" DOK/prefix
    range suffix, same convention as a country/prefix zone's own callsign-prefix range.
    `roaming_keys` (default empty): a zone built from `key` gets roaming_zone=True (DMR
    roaming - see GeneratedZone.roaming_zone) whenever `key in roaming_keys` - explicitly
    requested, individually per OV/Distrikt ("mach ... auch die OV- und Distrikt Zonen als
    Roamingzonen einzeln aktivierbar"), replacing an earlier, coarser design where every
    selected Distrikt became a roaming zone unconditionally and no OV ever could. Both
    callers pass whichever of their own selected_keys should ALSO roam - see
    _build_dok_voronoi_zones()/_build_dok_distrikt_zones() for how each resolves its own
    config-level selection (roaming_dok_zones/roaming_distrikt_zones) into this same `key`
    space (a Distrikt's own synthetic oversized-split sub-keys included, so splitting a
    roaming Distrikt for capacity never silently drops the flag from some of its pieces). Its
    own BrandMeister DMR membership is truncated to `max_roaming_channels_per_zone`/
    `max_channels_per_roaming_zone` when oversized (`GeneratedZone.roaming_channels` -
    `_cut_full_area_zones()`), unconditionally (no `sort_by_distance`-style opt-in
    flag exists for a DOK/Distrikt zone - the roaming selection itself is already one) unlike
    `_build_geo_zones()`'s own single-point case, which still hard-refuses via
    GeoZoneCapacityError when that flag is off - explicitly requested after a live run
    hard-refused a 32-member Distrikt roaming zone instead of truncating it the way an
    oversized scan-list selection already does.

    `gps_roaming_keys` (default empty): the entirely independent GPS-Roaming counterpart
    (see GeneratedZone.gps_roaming_zone's own docstring on the DMR-roaming/GPS-roaming
    distinction) - a zone built from `key` gets gps_roaming_zone=True whenever `key in
    gps_roaming_keys`, and (if `cell` resolves to a real circle - see _cell_circle())
    gps_roaming_circle set to that circle, computed ONCE per key and shared by reference
    across every chunk an oversized key's own zone gets split into - _build_gps_roaming_zones()
    relies on that shared identity to emit only ONE GPS Roaming entry per key regardless of
    how many chunks it became (or, for a channel-capacity split, explicitly NONE at all,
    since every chunk would otherwise duplicate the exact same physical area - "keine gps
    roaming zones anlegen").

    Returns (zones, cells, label_anchors):
    - `cells` is {id(zone) -> cell_by_key[key]} (a LIST of polygons - a single-entry list
      for a per-OV zone, one polygon per member Ortsverband for a Distrikt zone's own union -
      see _build_dok_voronoi_zones()/_build_dok_distrikt_zones()), skipping a key with an
      empty/falsy cell list.
    - `label_anchors` is {id(zone) -> label_anchor_by_key[key]} - a fixed, always-within-
      Germany point (that Ortsverband's own geocoded site, or a Distrikt's own mean of its
      member Ortsverbände's sites - see the two builders below) config_gui.py uses as this
      zone's own map label position INSTEAD OF averaging its real member repeaters'
      coordinates. Deliberately not derived from `cell`/member channels - a defensive choice
      kept even though the caller now restricts `_assign_nearest_site()`'s own candidate pool
      to Germany-only channels (see _dok_group_data()): averaging real member points for a
      zone's own label would still be one bad repeater coordinate away from landing the label
      somewhere wrong. Both dicts are skipped for a key with an empty/falsy value, same as
      `cells`.

    Deliberately keyed by `id(zone)`, NOT `zone.name`: several different keys (DOKs or
    Distrikte) can truncate to the exact same device-length name (e.g. "Sachsen" and
    "Sachsen-Anhalt" both truncate to "-DISTRIKT-SACHSE" on AnyTone's 16-character limit) -
    generate_zones()'s own _dedupe_zone_names() resolves that collision later by renaming
    every zone after the first, but a dict keyed by the PRE-dedup name would already have
    silently lost every zone but the last one sharing that name by the time dedup even runs
    (a plain `{zone.name: ...}` comprehension has nowhere to keep two different values under
    one colliding key). Keying by identity instead defers the name lookup until the caller
    has each zone's own final, already-deduped `.name` in hand.

    Every chunk of one oversized key's zone still shares that exact same key's own
    polygon(s)/anchor, since splitting is only ever about device channel capacity, not
    geography.

    `scan_keys` (default empty): the "Scanlist aktivieren" opt-in counterpart to
    `roaming_keys`, shared by Hytera and AnyTone (the only two manufacturers with a scan-list
    concept - see Codeplug.generate_zones()'s own docstring on "scan_dok_zones"/
    "scan_distrikt_zones") - a zone built from `key` gets scan_list=True whenever `key in
    scan_keys`, and its own scan-list membership set to `scan_channels` (FM/analog-only,
    cut to model.max_scan_list_channels afterwards by _cut_full_area_zones() with the
    zone-cut rule) instead of derived later the
    usual way - see GeneratedZone.scan_channels' own docstring. Applied per already-
    `max_channels_per_zone`-chunked GeneratedZone below (a key chunked for capacity gets one
    independent scan-list truncation per chunk, not one shared across all of them), since
    nothing downstream re-splits a scan list the way _build_roaming() re-splits an oversized
    roaming zone. A key NOT in `scan_keys` never becomes a scan list - there is no automatic,
    fit-based fallback any more (removed once AnyTone adopted this same opt-in mechanism made
    the old `_fits_scan_list()`-based determination unreachable for every real manufacturer).

    `allow_split` (default True) - when False, an oversized key's own group is never chunked
    at all: kept as ONE oversized zone with a warning (no hard failure - the GUI's live
    calculation must still finish; cpgen._check_device_limits() refuses an oversized AnyTone/
    Hytera zone when really generating) rather than silently splitting one Distrikt's own
    zone into several. `_build_dok_distrikt_zones()`
    passes False - explicitly requested: "distrikt-zonen nie in unterzonen aufteilen.
    Fehlermeldung, wenn die Anzahl Kanäle in einer Zone die Kapazität des spezifischen
    Geräts überschreitet und Codeplug nicht generieren" - a Distrikt is a real administrative
    region a user expects to see as ONE zone on the radio, never silently fragmented into
    "-DISTRIKT-BADEN A-C"/"-DISTRIKT-BADEN D-F" the way an oversized callsign-prefix group
    already tolerates. `_build_dok_voronoi_zones()` passes False as well since DECISIONS #555
    (owner: one zone with the core OV and all neighbours up to the configured degree).

    `call_channels` (default None/empty): the same band-plan FM calling channels
    `_build_geo_zones()` already appends to every geo-zone regardless of what matched
    geographically (see the module docstring) - appended here to every OV/Distrikt zone's
    own `channels` too, explicitly requested ("die allgemeinen Anruffrequenzen wie bei
    Geo-Zonen auch DOK- und Distrikt-Zonen hinzufügen"), so an OV/Distrikt zone offers the
    same always-available calling channels a geo-zone already does. Reserved for in the
    packing/single-zone capacity math below (effectively `model.max_channels_per_zone -
    len(call_channels)`), so appending them afterward never pushes a zone over the device's
    real limit - `cpgen._check_device_limits()` still hard-refuses generation rather than
    silently shipping an oversized zone if some other path (e.g.
    `_split_oversized_distrikt_group()`'s own internal per-mode/network thresholds, not
    adjusted for this) ever left less headroom than expected."""
    all_call_channels = call_channels or []
    def _scan_channels_for(chunk_channels: list[GeneratedChannel]) -> list[GeneratedChannel]:
        """FM/analog-only; _cut_full_area_zones() cuts it to `max_scan_list_channels` by the
        zone-cut rule. Only ever called for a key_scans=True chunk."""
        return [c for c in chunk_channels if c.mode == "FM" and not c.listen_only]

    zones: list[GeneratedZone] = []
    zone_keys: list[str] = []
    cells: dict[int, list[list[tuple[float, float]]]] = {}
    label_anchors: dict[int, tuple[float, float]] = {}
    for key, member_channels in groups.items():
        # `content` (see _split_groups_by_content()): which keys get the calling channels,
        # and which are a calling/OV-only part.
        calls_only = content is not None and key in content.calls_only_keys
        call_channels = all_call_channels if content is None or key in content.call_keys else []
        if key not in selected_keys or not (member_channels or (calls_only and call_channels)):
            continue
        key_roams = key in roaming_keys and not calls_only
        key_gps_roams = key in gps_roaming_keys and not calls_only
        key_scans = key in scan_keys
        plain_base_name = name_for_key(key)
        # Same SCAN_LIST_NAME_MARKER ("$") prefix _build_geo_zones() already applies to a
        # scan-flagged geo-zone's own name - explicitly requested for OV/Distrikt zones too.
        base_name = (SCAN_LIST_NAME_MARKER if key_scans else "") + plain_base_name
        # A separate, ROAMING_LIST_NAME_MARKER ("~") - prefixed base for
        # GeneratedZone.roaming_list_name, computed from `plain_base_name` (never `base_name`,
        # which may already carry "$") so a zone flagged BOTH roaming_zone and scan_list gets
        # two genuinely different names instead of both falling back to the same one - see
        # ROAMING_LIST_NAME_MARKER's own docstring.
        roaming_base_name = ROAMING_LIST_NAME_MARKER + plain_base_name
        cell = cell_by_key.get(key)
        anchor = label_anchor_by_key.get(key)
        # Computed once per key, shared by reference across every chunk this key's own zone
        # gets split into below - see this function's own "gps_roaming_keys" docstring.
        gps_roaming_circle = _cell_circle(cell) if key_gps_roams and cell else None
        oversized = len(member_channels) + len(call_channels) > model.max_channels_per_zone
        # An oversized zone with allow_split False (OV/Distrikt) stays one zone here, without a
        # warning: generate_zones() cuts it next (_cut_full_area_zones(), DECISIONS #596) and
        # reports that; what is still over the limit then is refused by
        # cpgen._check_device_limits().
        if not oversized or not allow_split:
            name = sanitize_zone_name(base_name, model)
            roaming_list_name = (
                sanitize_zone_name(roaming_base_name, model)
                if key_roams else None
            )
            zone = GeneratedZone(
                name=name, full_name=base_name, channels=list(member_channels) + call_channels,
                scan_list=key_scans,
                roaming_zone=key_roams, gps_roaming_zone=key_gps_roams, gps_roaming_circle=gps_roaming_circle,
                scan_channels=_scan_channels_for(member_channels + call_channels) if key_scans else None,
                roaming_list_name=roaming_list_name,
            )
            zones.append(zone)
            zone_keys.append(key)
            if cell:
                cells[id(zone)] = cell
            if anchor:
                label_anchors[id(zone)] = anchor
            continue
        chunks = _pack_channels_into_chunks(
            member_channels, model, base_name,
            max_channels_per_zone=max(1, model.max_channels_per_zone - len(call_channels)),
        )
        for chunk in chunks:
            first_prefix = _callsign_prefix(chunk[0].repeater.callsign)
            last_prefix = _callsign_prefix(chunk[-1].repeater.callsign)
            prefix_range = first_prefix if first_prefix == last_prefix else f"{first_prefix}-{last_prefix}"
            name = sanitize_zone_name(f"{base_name} {prefix_range}", model)
            roaming_list_name = (
                sanitize_zone_name(f"{roaming_base_name} {prefix_range}", model)
                if key_roams else None
            )
            zone = GeneratedZone(
                name=name, full_name=f"{base_name} {prefix_range}", channels=chunk + call_channels,
                scan_list=key_scans,
                roaming_zone=key_roams,
                gps_roaming_zone=key_gps_roams, gps_roaming_circle=gps_roaming_circle,
                scan_channels=_scan_channels_for(chunk + call_channels) if key_scans else None,
                roaming_list_name=roaming_list_name,
            )
            zones.append(zone)
            zone_keys.append(key)
            if cell:
                cells[id(zone)] = cell
            if anchor:
                label_anchors[id(zone)] = anchor
    if content is not None:
        for zone, key in zip(zones, zone_keys):
            zone.content_key = content.origin.get(key)
            if key in content.calls_zone_keys:
                _mark_calls_zone(zone, model)
            elif key in content.split_repeater_keys:
                zone.repeaters_part = True
    return zones, cells, label_anchors


def _dok_group_data(
    country_channels: list[GeneratedChannel], ov_sites: list[ov_frequenzen.OvSite],
    ov_channel_list: list[GeneratedChannel],
) -> tuple[
    dict[str, list[GeneratedChannel]], dict[str, list[tuple[float, float]] | None],
    dict[str, str], dict[str, str], dict[str, tuple[float, float]],
]:
    """Computes the per-Ortsverband nearest-neighbor Voronoi grouping/cell polygons ONCE,
    shared by _build_dok_voronoi_zones() (per-OV zones) AND _build_dok_distrikt_zones()
    (whose own Distrikt zone is now literally the union of its member OVs' own groups/cells
    from here, not a separate, coarser Distrikt-level tessellation - "nimm als Distrikt-Zone
    nicht die Voronoi-Zone auf Distrikt-Ebene, sondern die Vereinigungsmenge aller OV-Zonen",
    explicitly requested).

    Returns (groups, cell_by_dok, ortsverband_by_dok, dok_to_distrikt, site_by_dok):
    - `groups`: {DOK -> every real repeater channel from `country_channels` whose own
      nearest Ortsverband (_assign_nearest_site(), among ALL geocoded `ov_sites`, not just
      selected ones - a Voronoi tessellation is only as accurate as its own site list) is
      this one, PLUS this Ortsverband's own round-table channel from `ov_channel_list`
      (`_build_ov_channels()` sets `repeater.callsign` to the entry's own DOK), if it has
      one}. `country_channels` (never `channels` as a whole) is deliberately the same
      real-repeater pool country/prefix zones themselves draw from - hotspot/license-free/
      OV-frequency/CALL-APRS channels are already excluded from it - narrowed further by the
      caller (generate_zones()) to Germany-only before it ever reaches here: DARC
      Ortsverbände/Distrikte are a Germany-only administrative concept, so a repeater from
      any OTHER configured country must never be a candidate for "nearest Ortsverband" at
      all, no matter how close - `_assign_nearest_site()` itself still has no distance cutoff
      among the (Germany-only) candidates it's actually given.
    - `cell_by_dok`: {DOK -> that Ortsverband's own real Voronoi cell polygon
      (_bounded_voronoi_cells(), computed once over EVERY resolved `ov_sites` entry so
      every cell's own boundary is correct relative to its real neighbors, even unselected
      ones) or None if it couldn't be computed (scipy/numpy not installed, or fewer than 2
      geocoded sites in total)}.
    - `ortsverband_by_dok`/`dok_to_distrikt`: plain name/Distrikt lookups from `ov_sites`,
      for zone naming and Distrikt-membership grouping respectively (every known DOK, not
      just geocoded ones - a caller only ever looks up a DOK it already found in `groups`/
      `cell_by_dok`, both of which are already coordinate-filtered).
    - `site_by_dok`: {DOK -> that Ortsverband's own geocoded (latitude, longitude), i.e. the
      exact same site `_assign_nearest_site()` used for the tessellation itself} - always
      genuinely within Germany (see ov_frequenzen.maidenhead_to_latlon()), unlike a member
      channel's own coordinates above. Used only as a safe map-label anchor (see
      _zones_from_groups()'s own `label_anchors`), never for zone membership/shape.

    Empty ({}, {}, ..., ..., {}) if no `ov_sites` entry has a resolved coordinate at all.

    Shared cells (DECISIONS #533): OVs at the same point (two OVs of one town) and OVs
    without an area of their own (`OvSite.territorial` False) are no Voronoi site of their
    own. Each shares the cell and channels of its host - the first territorial OV at the
    same point, else the nearest territorial OV (dok_cell_hosts()). Before, two OVs at one
    point both were sites; the nearest-site tie gave one of them every channel and the
    other none."""
    ortsverband_by_dok = {site.dok: site.ortsverband for site in ov_sites}
    dok_to_distrikt = {site.dok: site.distrikt for site in ov_sites if site.distrikt}
    sites: dict[str, tuple[float, float]] = {
        site.dok: (site.latitude, site.longitude)
        for site in ov_sites
        if site.latitude is not None and site.longitude is not None
    }
    if not sites:
        return {}, {}, ortsverband_by_dok, dok_to_distrikt, {}

    host_of = dok_cell_hosts(ov_sites)
    host_sites = {dok: sites[dok] for dok in sites if host_of[dok] == dok}
    host_groups = _assign_nearest_site(country_channels, host_sites)
    groups = {dok: list(host_groups[host_of[dok]]) for dok in sites}
    for channel in ov_channel_list:
        dok = channel.repeater.callsign
        if dok in groups:
            groups[dok].append(channel)

    # Computed once, over every known site regardless of selection - a real Voronoi
    # diagram's own cell boundaries depend on ALL the sites around them, so computing this
    # only for the (much smaller) selected subset would give every one of them a wrong,
    # inflated territory.
    hosts_in_order = list(host_sites)
    host_cells = dict(zip(hosts_in_order, _bounded_voronoi_cells([host_sites[dok] for dok in hosts_in_order])))
    cell_by_dok = {dok: host_cells.get(host_of[dok]) for dok in sites}
    return groups, cell_by_dok, ortsverband_by_dok, dok_to_distrikt, sites


def dok_cell_hosts(ov_sites: list[ov_frequenzen.OvSite]) -> dict[str, str]:
    """DOK -> the DOK whose Voronoi cell it uses (itself for a cell of its own), for every
    OV with a position - see _dok_group_data(). A non-territorial OV goes to the nearest
    territorial one; with no territorial OV at all, every OV keeps its own cell."""
    positioned = [
        (site, (round(site.latitude, 6), round(site.longitude, 6)))
        for site in ov_sites if site.latitude is not None and site.longitude is not None
    ]
    territorial = [entry for entry in positioned if entry[0].territorial] or positioned
    first_at: dict[tuple[float, float], str] = {}
    for site, point in territorial:
        first_at.setdefault(point, site.dok)
    hosts: dict[str, str] = {}
    for site, point in positioned:
        host = first_at.get(point)
        if host is None:
            host = min(first_at.items(), key=lambda item: _haversine_km(point[0], point[1], item[0][0], item[0][1]))[1]
        hosts[site.dok] = host
    return hosts


def _build_dok_voronoi_zones(
    groups: dict[str, list[GeneratedChannel]], cell_by_dok: dict[str, list[tuple[float, float]] | None],
    ortsverband_by_dok: dict[str, str], site_by_dok: dict[str, tuple[float, float]], selected_doks: set[str], model,
    *, members: dict[str, list[str]] | None = None,
    call_channels: list[GeneratedChannel] | None = None,
    roaming_doks: frozenset[str] = frozenset(), gps_roaming_doks: frozenset[str] = frozenset(),
    scan_doks: frozenset[str] = frozenset(),
    content_for_key=None, ov_channel_ids: frozenset[int] = frozenset(),
) -> tuple[list[GeneratedZone], dict[int, list[list[tuple[float, float]]]], dict[int, tuple[float, float]]]:
    """One zone per Ortsverband in `selected_doks`, from the shared `groups`/`cell_by_dok`
    (see _dok_group_data()) - this is what makes a selected OV's own round-table channel
    reachable even with no matching geo_zones entry, replacing what the old combined
    "-OV-FREQUENZEN" zone used to guarantee for every OV channel unconditionally. Membership
    is independent of - and can freely overlap with - country/prefix zones, geo_zones, and
    Distrikt zones, same multi-zone-membership pattern already used throughout this module.
    Becomes a Hytera/AnyTone scan list only if individually selected via `scan_doks` below -
    see `_zones_from_groups()`'s own "scan_keys" docstring. `roaming_doks` (default empty -
    see _zones_from_groups()'s own "roaming_keys" docstring): any OV in here ALSO becomes a
    DMR roaming zone (config's own "roaming_dok_zones") - same "can only activate roaming for
    a zone that's already otherwise being generated" rule geo_zones' own roaming_zone_names
    already follows: an OV not also in `selected_doks` never gets a zone here at all
    (regular or roaming), same "key not in selected_keys" skip _zones_from_groups() already
    applies before it ever looks at roaming_keys. `gps_roaming_doks` (default empty - see
    _zones_from_groups()'s own "gps_roaming_keys" docstring) is the entirely independent GPS-
    Roaming counterpart (config's own "gps_roaming_dok_zones"). `scan_doks` (default empty -
    see _zones_from_groups()'s own "scan_keys" docstring) is the Hytera/AnyTone "Scanlist
    aktivieren" counterpart (config's own "scan_dok_zones").

    Returns (zones, cells, label_anchors):
    - `cells` is {id(zone) -> [that Ortsverband's own real Voronoi cell polygon]} (a
      single-polygon list - see _build_dok_distrikt_zones()'s own multi-polygon union for why
      this is always a list of polygons, not a bare polygon, for both) - see
      _zones_from_groups()'s own docstring for why id(zone), not zone.name.
    - `label_anchors` is {id(zone) -> that Ortsverband's own `site_by_dok` coordinate} -
      see _zones_from_groups()'s own docstring for why this, not an average of member
      channels, is what config_gui.py should use for this zone's own map label.
    `call_channels` (default None/empty) - see _zones_from_groups()'s own docstring: the
    same always-added band-plan FM calling channels a geo-zone already gets.
    `members` (dok_zone_members(), default each DOK alone): the DOKs one selected DOK's zone
    is made of - itself plus its neighbours up to the configured degree. The zone holds all
    their channels (each once) and their merged cells; it keeps the selected DOK's name and
    label anchor.
    No-op (returns ([], {}, {})) if `selected_doks` is empty."""
    if not selected_doks:
        return [], {}, {}
    members = members or {}
    zone_groups: dict[str, list[GeneratedChannel]] = {}
    for dok in selected_doks:
        seen: set[int] = set()
        zone_groups[dok] = []
        for member in members.get(dok, [dok]):
            for channel in groups.get(member, []):
                if id(channel) not in seen:
                    seen.add(id(channel))
                    zone_groups[dok].append(channel)
    content = _split_groups_by_content(zone_groups, sorted(selected_doks), content_for_key, ov_channel_ids)
    cells_wrapped = {
        part: cells for part, dok in content.origin.items()
        if (cells := dok_zone_cells(members.get(dok, [dok]), cell_by_dok))
    }
    anchors = {part: site_by_dok[dok] for part, dok in content.origin.items() if dok in site_by_dok}
    return _zones_from_groups(
        content.groups, cells_wrapped, anchors, set(content.groups),
        lambda part: OV_ZONE_NAME_MARKER + ov_frequenzen.zone_label(
            content.origin[part], ortsverband_by_dok[content.origin[part]]
        ),
        model,
        call_channels=call_channels,
        roaming_keys=roaming_doks, gps_roaming_keys=gps_roaming_doks,
        scan_keys=scan_doks,
        content=content,
        # Owner: "eine Zone mit dem Kern-OV und allen Nachbarn n-ten Grades" - never chunked
        # (DECISIONS #555, like Distrikt zones); an oversized one is refused by
        # cpgen._check_device_limits() and the recommendations offer a smaller degree.
        allow_split=False,
    )


def _add_empty_dok_zone_map_entries(
    zone_points: dict[str, list[tuple[float, float]]],
    zone_cells: dict[str, list[list[tuple[float, float]]]],
    zone_label_points: dict[str, tuple[float, float]],
    ortsverband_by_dok: dict[str, str],
    cell_by_dok: dict[str, list[tuple[float, float]] | None],
    site_by_dok: dict[str, tuple[float, float]],
    selected_doks: set[str],
    model,
    members: dict[str, list[str]] | None = None,
) -> None:
    """Mutates `zone_points`/`zone_cells`/`zone_label_points` (Codeplug.
    dok_voronoi_zone_points/_cells/_label_points) in place, adding a map-only entry - empty
    "points", since there is no real GeneratedZone/Channel.CSV row behind it at all, unlike
    every other entry already in these three dicts - for every Ortsverband in `selected_doks`
    that _build_dok_voronoi_zones() didn't already give a real zone (no real repeater ended up
    nearest it, and it has no round-table channel of its own). Explicitly requested: "im
    Falle von OVs die Zone auf der Karte zeigen, auch wenn sie keine Kanäle beinhaltet" - an
    OV like K38 (Schifferstadt), which has neither, was previously invisible everywhere (no
    GeneratedZone at all, so absent even from config_gui.py's own "DOK-Zonen" selection list),
    even though a user had deliberately selected it and its own territory/label are both
    perfectly well-defined.

    Only affects the map preview - config_gui.py's zone-selection list/rendering and
    cpgen.py's saved view-snapshot both read these three Codeplug fields back, via
    _dok_voronoi_zones_to_map_payload() (which iterates `zone_points`, so an empty-but-present
    entry here is exactly what makes it appear there too). self.zones/DMRZone.CSV/Channel.CSV
    are untouched - a zone with zero channels has nothing for a real device to show, so there
    is no reason to write one there."""
    for dok, ortsverband in ortsverband_by_dok.items():
        if dok not in selected_doks:
            continue
        base_name = OV_ZONE_NAME_MARKER + ov_frequenzen.zone_label(dok, ortsverband)
        name = dok_zone_name(dok, ortsverband, model)
        # A real zone may carry the scan-list "$" (scan_dok_zones); without this check the OV
        # was listed twice, "$-B06BAYREUTH" and an empty "-B06BAYREUTH" (owner report).
        if name in zone_points or sanitize_zone_name(SCAN_LIST_NAME_MARKER + base_name, model) in zone_points:
            continue  # _build_dok_voronoi_zones() already gave it a real zone above
        zone_points[name] = []
        cells = dok_zone_cells((members or {}).get(dok, [dok]), cell_by_dok)
        if cells:
            zone_cells[name] = cells
        anchor = site_by_dok.get(dok)
        if anchor:
            zone_label_points[name] = anchor


def dok_zone_name(dok: str, ortsverband: str, model) -> str:
    """The device zone name of one DOK zone (without a scan-list "$")."""
    return sanitize_zone_name(OV_ZONE_NAME_MARKER + ov_frequenzen.zone_label(dok, ortsverband), model)


def dok_zone_members(
    selected_doks: set[str], degree: int, ov_sites: list[ov_frequenzen.OvSite],
    cell_by_dok: dict[str, list[tuple[float, float]] | None] | None = None,
) -> dict[str, list[str]]:
    """Selected DOK -> the DOKs its zone is made of: itself and every DOK at most `degree`
    neighbourhood steps away (dok_neighbors.graph(), precomputed). Shared by the zone build,
    the Radio Horizon coverage polygons (cpgen) and the background plan units."""
    degree = max(0, int(degree or 0))
    if degree == 0 or not selected_doks:
        return {dok: [dok] for dok in selected_doks}
    import dok_neighbors

    graph = dok_neighbors.graph(ov_sites, cell_by_dok)
    return {dok: sorted(dok_neighbors.neighbourhood(graph, dok, degree)) for dok in selected_doks}


def dok_zone_cells(
    members: list[str], cell_by_dok: dict[str, list[tuple[float, float]] | None],
) -> list[list[tuple[float, float]]]:
    """The outline of a DOK zone made of `members` (dok_zone_members()): one cell, or the
    merged cells of a DOK with its neighbours."""
    cells = [cell for member in members if (cell := cell_by_dok.get(member))]
    return cells if len(cells) <= 1 else _merge_distrikt_cells(cells)


def dok_zone_cell_parts(
    members: list[str], cell_by_dok: dict[str, list[tuple[float, float]] | None],
) -> list[list[list[tuple[float, float]]]]:
    """The OV cells of a DOK/Distrikt zone as separate parts for the coverage check
    (radiohorizon_zones.select_repeaters_for_zone_parts()) - one polygon list per cell, each
    cell once (OVs sharing a host cell, DECISIONS #533, share one part)."""
    parts: list[list[list[tuple[float, float]]]] = []
    seen: set[tuple[tuple[float, float], ...]] = set()
    for member in members:
        cell = cell_by_dok.get(member)
        if not cell:
            continue
        identity = tuple(cell)
        if identity in seen:
            continue
        seen.add(identity)
        parts.append([cell])
    return parts


def _merge_distrikt_cells(cells: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Merges a Distrikt's own list of individual member-OV Voronoi cell polygons (lat/lon
    vertices) into a single, real, unified outline via shapely's `unary_union()` -
    explicitly requested: "nur die Distrikt-Umrisse zeichnen, nicht die OVs innerhalb des
    Distrikts" - a Distrikt's own map shape should read as one territory, not a mosaic of
    many small, individually-outlined facets. Superseded by shapely being an established
    dependency already (see _clip_to_germany()) the reasoning that originally avoided a real
    polygon-union algorithm here (#84) no longer applies.

    Falls back to returning `cells` completely unmerged (the old, pre-merge look) if shapely
    isn't installed - same "optional enhancement degrades gracefully" pattern as
    _clip_to_germany() above. A merge that comes back as a MultiPolygon (a genuinely
    disconnected Distrikt - e.g. one member Ortsverband on an island with no adjacent
    neighbor) returns every one of its own pieces, not just the largest - unlike
    _clip_to_germany()'s own "largest piece only" rule, a real gap in a Distrikt's own
    territory is exactly that, not a clipping artifact to discard."""
    if not cells:
        return []
    try:
        from shapely.geometry import MultiPolygon
        from shapely.geometry import Polygon as ShapelyPolygon
        from shapely.ops import unary_union
    except ImportError:
        return cells
    merged = unary_union([ShapelyPolygon(cell) for cell in cells])
    if merged.is_empty:
        return cells
    parts = merged.geoms if isinstance(merged, MultiPolygon) else [merged]
    result = [
        [(float(x), float(y)) for x, y in list(part.exterior.coords)[:-1]]
        for part in parts if isinstance(part, ShapelyPolygon) and part.exterior.coords
    ]
    return result or cells


# Compass keys of a geographically split Distrikt zone; the zone name shows them in the
# program's language (i18n.compass_letters()).
_DISTRIKT_HALF_SUFFIXES = {"y": ("S", "N"), "x": ("W", "E")}
_DISTRIKT_QUARTER_SUFFIXES = ("N", "E", "S", "W")


@dataclass
class _DistriktPiece:
    """One geographic piece of an oversized Distrikt (_split_distrikt_geographically()):
    `region` is the piece's half-plane/quadrant as a lat/lon polygon, used to clip the
    Distrikt's outline so each piece draws (and GPS-roams) its own area."""
    suffix: str
    channels: list[GeneratedChannel]
    region: list[tuple[float, float]]


def _split_distrikt_geographically(
    distrikt: str, member_channels: list[GeneratedChannel], cell: list[list[tuple[float, float]]],
    cap: int,
) -> list[_DistriktPiece] | None:
    """Owner: an oversized Distrikt zone is first halved along its main extent - north/south
    when it is taller than wide (Baden, Hessen), west/east otherwise (Sachsen,
    Mecklenburg-Vorpommern) - and, if a half is still too big, quartered by the two
    diagonals into north/east/south/west. Extent from the Distrikt's outline (`cell`), else
    its channels. The cut lies at the channels' median, not the area's middle: equal halves
    of the channels are what fits the device. None when neither fits (or nothing to cut) -
    the caller then tries the mode/network split. A channel without coordinates joins the
    smallest piece; an empty quarter is dropped."""
    located = [c for c in member_channels if c.repeater.latitude is not None and c.repeater.longitude is not None]
    if len(located) < 2:
        return None
    origin_lat = sum(c.repeater.latitude or 0.0 for c in located) / len(located)
    origin_lon = sum(c.repeater.longitude or 0.0 for c in located) / len(located)
    xy = {id(c): _local_xy(c.repeater.latitude or 0.0, c.repeater.longitude or 0.0, origin_lat, origin_lon) for c in located}
    outline = [_local_xy(lat, lon, origin_lat, origin_lon) for polygon in cell for lat, lon in polygon] or list(xy.values())
    xs = [x for x, _y in outline] + [x for x, _y in xy.values()]
    ys = [y for _x, y in outline] + [y for _x, y in xy.values()]
    # Big enough to cover everything: the clip regions are cut from this box.
    reach = 2.0 * max(max(xs) - min(xs), max(ys) - min(ys), 1.0) + max(map(abs, xs + ys))
    unlocated = [c for c in member_channels if id(c) not in xy]

    def finish(parts: list[tuple[str, list[GeneratedChannel], list[tuple[float, float]]]]) -> list[_DistriktPiece] | None:
        parts = [part for part in parts if part[1]]
        if len(parts) < 2:
            return None
        letters = i18n.compass_letters()
        pieces = [_DistriktPiece(letters[suffix], list(chans), [_xy_to_latlon(x, y, origin_lat, origin_lon) for x, y in region])
                  for suffix, chans, region in parts]
        for channel in unlocated:
            min(pieces, key=lambda piece: len(piece.channels)).channels.append(channel)
        return pieces if all(len(piece.channels) <= cap for piece in pieces) else None

    width, height = max(xs) - min(xs), max(ys) - min(ys)
    axis = 1 if height >= width else 0
    ordered = sorted(located, key=lambda c: xy[id(c)][axis])
    middle = len(ordered) // 2
    cut = (xy[id(ordered[middle - 1])][axis] + xy[id(ordered[middle])][axis]) / 2
    low_name, high_name = _DISTRIKT_HALF_SUFFIXES["y" if axis else "x"]
    if axis:
        low_region = [(-reach, -reach), (reach, -reach), (reach, cut), (-reach, cut)]
        high_region = [(-reach, cut), (reach, cut), (reach, reach), (-reach, reach)]
    else:
        low_region = [(-reach, -reach), (cut, -reach), (cut, reach), (-reach, reach)]
        high_region = [(cut, -reach), (reach, -reach), (reach, reach), (cut, reach)]
    halves = finish([(low_name, ordered[:middle], low_region), (high_name, ordered[middle:], high_region)])
    if halves is not None:
        warnings.warn(
            f"Distrikt zone {distrikt!r} has {len(member_channels)} channels, more than fit one "
            f"zone ({cap}) - split into {'north/south' if axis else 'west/east'} halves."
        )
        return halves

    center_x = sorted(x for x, _y in xy.values())[len(xy) // 2]
    center_y = sorted(y for _x, y in xy.values())[len(xy) // 2]
    quarters: dict[str, list[GeneratedChannel]] = {name: [] for name in _DISTRIKT_QUARTER_SUFFIXES}
    for channel in located:
        dx, dy = xy[id(channel)][0] - center_x, xy[id(channel)][1] - center_y
        if abs(dy) >= abs(dx):
            quarters["N" if dy >= 0 else "S"].append(channel)
        else:
            quarters["E" if dx > 0 else "W"].append(channel)
    corners = {
        "NE": (center_x + reach, center_y + reach), "SE": (center_x + reach, center_y - reach),
        "SW": (center_x - reach, center_y - reach), "NW": (center_x - reach, center_y + reach),
    }
    center = (center_x, center_y)
    regions = {
        "N": [center, corners["NE"], corners["NW"]], "E": [center, corners["SE"], corners["NE"]],
        "S": [center, corners["SW"], corners["SE"]], "W": [center, corners["NW"], corners["SW"]],
    }
    result = finish([(name, quarters[name], regions[name]) for name in _DISTRIKT_QUARTER_SUFFIXES])
    if result is not None:
        warnings.warn(
            f"Distrikt zone {distrikt!r} has {len(member_channels)} channels, more than fit one "
            f"zone ({cap}) even halved - split into quarters ({', '.join(p.suffix for p in result)})."
        )
    return result


def _clip_cells(cells: list[list[tuple[float, float]]], region: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """`cells` (lat/lon polygons) cut to `region`; unchanged without shapely, like
    _merge_distrikt_cells()."""
    if not cells:
        return []
    try:
        from shapely.geometry import MultiPolygon
        from shapely.geometry import Polygon as ShapelyPolygon
    except ImportError:
        return cells
    area = ShapelyPolygon(region)
    result: list[list[tuple[float, float]]] = []
    for cell in cells:
        clipped = ShapelyPolygon(cell).buffer(0).intersection(area)
        parts = clipped.geoms if isinstance(clipped, MultiPolygon) else [clipped]
        result.extend(
            [(float(x), float(y)) for x, y in list(part.exterior.coords)[:-1]]
            for part in parts if isinstance(part, ShapelyPolygon) and not part.is_empty
        )
    return result


def _split_oversized_distrikt_group(
    distrikt: str, member_channels: list[GeneratedChannel], model
) -> list[tuple[str, list[GeneratedChannel]]]:
    """`member_channels` already exceeds `model.max_channels_per_zone`. Tries, in order: (1)
    split by `mode` alone (FM/DMR/C4FM/...) - if every resulting per-mode group then fits,
    use that; (2) otherwise further split by (mode, network) instead - if every resulting
    group fits THAT way, use that. Explicitly requested: "wenn die Distrikt-Zone zu gross
    wird für ein Gerät, dann zuerst versuchen, nach Mode... aufzuteilen. Wenn das noch nicht
    hilft, nach paar Mode/Network aufzuteilen. Meldung im Log in dem Fall" - reported after a
    real OpenGD77/RT3S generation failed outright (max_channels_per_zone=80, much smaller
    than AnyTone's 250) the moment any Distrikt (routinely 100+ real members - see #98's own
    real-data numbers) was selected, since #101's own "never split, just error" was too
    blunt for a device this small.

    Returns [(suffix, sub_channels), ...] - `suffix` is "FM"/"DMR"/... for a mode-only
    split, or "DMR BRANDMEISTER"/... for a mode+network split, appended to this Distrikt's
    own zone name (see _build_dok_distrikt_zones()). A single, unchanged
    `[("", member_channels)]` means EITHER split still left at least one oversized group -
    the caller then leaves this Distrikt's one single, still-oversized group for
    _zones_from_groups()'s own `allow_split=False` gate to raise CodeplugError over, exactly
    as it always has. A channel with no network is grouped under "Unknown" for step (2),
    same convention _group_by_country()/_group_for_split() already use elsewhere."""
    by_mode: dict[str, list[GeneratedChannel]] = {}
    for channel in member_channels:
        by_mode.setdefault(channel.mode, []).append(channel)
    if len(by_mode) > 1 and all(len(chans) <= model.max_channels_per_zone for chans in by_mode.values()):
        warnings.warn(
            f"Distrikt zone {distrikt!r} has {len(member_channels)} channels, exceeding "
            f"{model.name}'s limit of {model.max_channels_per_zone} per zone - split by mode "
            f"({', '.join(sorted(by_mode))}) instead of one combined zone."
        )
        return [(mode, chans) for mode, chans in sorted(by_mode.items())]

    by_mode_network: dict[tuple[str, str], list[GeneratedChannel]] = {}
    for channel in member_channels:
        by_mode_network.setdefault((channel.mode, channel.network or "Unknown"), []).append(channel)
    if len(by_mode_network) > 1 and all(
        len(chans) <= model.max_channels_per_zone for chans in by_mode_network.values()
    ):
        warnings.warn(
            f"Distrikt zone {distrikt!r} has {len(member_channels)} channels, exceeding "
            f"{model.name}'s limit of {model.max_channels_per_zone} per zone, even split by "
            f"mode alone - further split by mode and network "
            f"({', '.join(f'{mode}/{network}' for mode, network in sorted(by_mode_network))}) "
            f"instead."
        )
        return [(f"{mode} {network}", chans) for (mode, network), chans in sorted(by_mode_network.items())]

    return [("", member_channels)]


def _build_dok_distrikt_zones(
    groups: dict[str, list[GeneratedChannel]], cell_by_dok: dict[str, list[tuple[float, float]] | None],
    dok_to_distrikt: dict[str, str], site_by_dok: dict[str, tuple[float, float]],
    selected_distrikte: set[str], model,
    *, extra_repeaters: dict[str, list[Repeater]] | None = None,
    candidate_channels: list[GeneratedChannel] | None = None,
    call_channels: list[GeneratedChannel] | None = None,
    roaming_distrikte: frozenset[str] = frozenset(),
    gps_roaming_distrikte: frozenset[str] = frozenset(),
    scan_distrikte: frozenset[str] = frozenset(),
    content_for_key=None, ov_channel_ids: frozenset[int] = frozenset(),
) -> tuple[list[GeneratedZone], dict[int, list[list[tuple[float, float]]]], dict[int, tuple[float, float]]]:
    """One zone per DARC-Distrikt in `selected_distrikte` (e.g. "Baden") - the UNION of
    every one of that Distrikt's own Ortsverbände's `groups`/`cell_by_dok` entries (see
    _dok_group_data()), NOT a separate, coarser Distrikt-level Voronoi tessellation of its
    own - explicitly requested: "nimm als Distrikt-Zone nicht die Voronoi-Zone auf
    Distrikt-Ebene, sondern die Vereinigungsmenge aller OV-Zonen". Every Ortsverband
    administratively in the Distrikt (`dok_to_distrikt`) contributes its own real repeaters
    AND its own round-table channel (both already folded into `groups[dok]` by
    _dok_group_data()) regardless of whether that Ortsverband's own per-OV zone is itself
    selected - the Distrikt zone always covers its FULL membership, not just the OVs
    individually chosen for their own zone. Since each real channel is assigned to exactly
    one nearest Ortsverband, and no Ortsverband belongs to two Distrikte, this union has no
    duplicates by construction.

    Returns (zones, cells, label_anchors):
    - `cells` is {id(zone) -> _merge_distrikt_cells()'s own single, real, unified outline
      of every contributing Ortsverband's own cell polygon} (see _zones_from_groups()'s own
      docstring for why id(zone), not zone.name) - ALWAYS computed for a selected
      Distrikt, regardless of which of its own OVs (if any) also have their own separately
      selected zone (a prior revision gated this on "+ auch alle DOKs im Distrikt" being
      checked for that Distrikt - explicitly superseded: a Distrikt's own outline should
      always be available once the Distrikt itself is selected). Avoiding the double-drawn
      look this could create together with those same OVs' own individually-drawn cells is
      instead handled entirely by config_gui.py's own map defaults - see
      `_refresh_zone_select_list()`'s per-heading default-checked state - not by suppressing
      either shape here; both are perfectly fine to show together once a user deliberately
      selects both.
    - `label_anchors` is {id(zone) -> the mean of every one of the Distrikt's own
      Ortsverbände's `site_by_dok` coordinates}, from every administratively-member
      Ortsverband (`distrikt_doks`, not just ones with their own selected zone - same "full
      membership" reasoning as `distrikt_groups` above), so a Distrikt zone's own map label
      lands somewhere sensible inside Germany regardless of member repeaters. See
      _zones_from_groups()'s own docstring for why this, not an average of member channels,
      is used at all.

    A Distrikt in `roaming_distrikte` (default empty - config's own "roaming_distrikt_zones")
    ALSO gets every one of its own emitted zones flagged `roaming_zone=True` (DMR roaming -
    see GeneratedZone.roaming_zone) - individually, per Distrikt (superseding an earlier
    design where every selected Distrikt roamed unconditionally; now, like a geo-zone or OV,
    a Distrikt can only roam if it's ALSO selected here, but selection alone no longer
    implies it). `_build_roaming()` already handles any roaming_zone-flagged GeneratedZone
    generically regardless of its origin, filtering down to that zone's own
    BrandMeister-networked member repeaters (a Distrikt zone's own folded-in OV round-table
    channels aren't BrandMeister repeaters, so they're silently excluded from the derived
    roaming zone, same as e.g. a CALL/APRS channel would be in a geo-zone) and splitting by
    country if needed. Resolved from the RAW Distrikt name, not per expanded_keys sub-key
    below - see the expansion loop's own comment on why an oversized Distrikt's own split
    pieces all inherit the same roaming flag together, never just some of them.
    `gps_roaming_distrikte` (default empty - config's own "gps_roaming_distrikt_zones") is
    the entirely independent GPS-Roaming counterpart, resolved the exact same way.
    `scan_distrikte` (default empty - see _zones_from_groups()'s own "scan_keys" docstring)
    is the Hytera/AnyTone "Scanlist aktivieren" counterpart (config's own
    "scan_distrikt_zones"), also resolved against the RAW Distrikt name and expanded the
    same way below, so a split Distrikt's every own piece gets its own independent scan-list
    truncation rather than the flag silently dropping from some of them.

    An oversized Distrikt (more real member channels than `model.max_channels_per_zone`
    allows) is first split geographically (`_split_distrikt_geographically()`: halves along
    its main extent, then quarters by the diagonals - each piece gets its own clipped
    outline and label anchor; DECISIONS #527), and only if that is not enough offered to
    `_split_oversized_distrikt_group()` - split by mode, or by
    mode+network if mode alone isn't enough - rather than going straight to
    `_zones_from_groups()`'s own `allow_split=False` gate (still passed here, and still what
    actually raises CodeplugError if EVEN a mode+network split leaves a group too big). Every
    piece of a mode/network split still shares that Distrikt's own single merged cell/label
    anchor (see below).

    `call_channels` (default None/empty) - see _zones_from_groups()'s own docstring: the
    same always-added band-plan FM calling channels a geo-zone already gets. Reserved
    for in the "is this Distrikt oversized" check above (so a Distrikt right at the device's
    own limit still gets pre-split rather than only caught later by
    `cpgen._check_device_limits()`'s hard refusal) - NOT reserved for inside
    `_split_oversized_distrikt_group()`'s own internal per-mode/per-network thresholds,
    which still use the device's real limit unadjusted; a Distrikt piece that split exactly
    to that real limit could in principle still end up 1-2 channels over after
    `call_channels` is appended, caught safely (never silently shipped) by that same hard
    refusal instead.
    No-op (returns ([], {}, {})) if `selected_distrikte` is empty."""
    if not selected_distrikte:
        return [], {}, {}
    call_channels = call_channels or []
    distrikt_doks: dict[str, list[str]] = {}
    for dok, distrikt in dok_to_distrikt.items():
        distrikt_doks.setdefault(distrikt, []).append(dok)
    distrikt_groups: dict[str, list[GeneratedChannel]] = {distrikt: [] for distrikt in selected_distrikte}
    distrikt_cells: dict[str, list[list[tuple[float, float]]]] = {distrikt: [] for distrikt in selected_distrikte}
    distrikt_label_anchors: dict[str, tuple[float, float]] = {}
    for dok, distrikt in dok_to_distrikt.items():
        if distrikt not in distrikt_groups:
            continue
        # OVs sharing one cell (dok_cell_hosts()) share their channels too - once each.
        known = {id(channel) for channel in distrikt_groups[distrikt]}
        distrikt_groups[distrikt].extend(channel for channel in groups.get(dok, []) if id(channel) not in known)
    for distrikt, repeaters_to_add in (extra_repeaters or {}).items():
        if distrikt not in distrikt_groups:
            continue
        wanted = {id(repeater) for repeater in repeaters_to_add}
        existing = {id(channel) for channel in distrikt_groups[distrikt]}
        for channel in candidate_channels or []:
            if id(channel.repeater) in wanted and id(channel) not in existing:
                distrikt_groups[distrikt].append(channel)
                existing.add(id(channel))
    for distrikt in selected_distrikte:
        doks_here = distrikt_doks.get(distrikt, [])
        sites_here = [site_by_dok[dok] for dok in doks_here if dok in site_by_dok]
        if sites_here:
            distrikt_label_anchors[distrikt] = (
                sum(lat for lat, _lon in sites_here) / len(sites_here),
                sum(lon for _lat, lon in sites_here) / len(sites_here),
            )
        if not doks_here:
            continue
        for dok in doks_here:
            cell = cell_by_dok.get(dok)
            if cell:
                distrikt_cells[distrikt].append(cell)
        distrikt_cells[distrikt] = _merge_distrikt_cells(distrikt_cells[distrikt])

    # Expand any oversized Distrikt into synthetic "<distrikt>\x00<suffix>" sub-keys BEFORE
    # _zones_from_groups() ever sees it, one per _split_oversized_distrikt_group() piece -
    # each sub-key shares its own Distrikt's already-computed cell/label anchor, and gets
    # its own name via key_to_name below. A Distrikt with no oversized problem at all gets
    # exactly one, unsuffixed sub-key ("" suffix), i.e. behaves exactly as before this split
    # logic existed. The synthetic key is never seen outside this function.
    expanded_groups: dict[str, list[GeneratedChannel]] = {}
    expanded_cells: dict[str, list[list[tuple[float, float]]]] = {}
    expanded_label_anchors: dict[str, tuple[float, float]] = {}
    expanded_keys: set[str] = set()
    key_to_name: dict[str, str] = {}
    # Zone content first (see _split_groups_by_content()), so only the part that really
    # holds repeaters is ever split by mode/network; the expanded keys below inherit their
    # part's content flags.
    content = _split_groups_by_content(distrikt_groups, sorted(selected_distrikte), content_for_key, ov_channel_ids)
    expanded_content = _ContentGroups({}, {}, set(), set(), set(), set())
    for part_key, member_channels in content.groups.items():
        distrikt = content.origin[part_key]
        part_calls = call_channels if part_key in content.call_keys else []
        pieces = [("", member_channels)]
        regions: dict[str, list[tuple[float, float]]] = {}
        if len(member_channels) + len(part_calls) > model.max_channels_per_zone:
            # Geography first (owner), the mode/network split only when quarters are not enough.
            geographic = _split_distrikt_geographically(
                distrikt, member_channels, distrikt_cells.get(distrikt, []),
                max(1, model.max_channels_per_zone - len(part_calls)),
            )
            if geographic is not None:
                pieces = [(piece.suffix, piece.channels) for piece in geographic]
                regions = {piece.suffix: piece.region for piece in geographic}
            else:
                pieces = _split_oversized_distrikt_group(distrikt, member_channels, model)
        for suffix, chans in pieces:
            key = f"{part_key}\x00{suffix}" if suffix else part_key
            expanded_content.origin[key] = distrikt
            for flags, expanded in (
                (content.call_keys, expanded_content.call_keys),
                (content.calls_only_keys, expanded_content.calls_only_keys),
                (content.calls_zone_keys, expanded_content.calls_zone_keys),
                (content.split_repeater_keys, expanded_content.split_repeater_keys),
            ):
                if part_key in flags:
                    expanded.add(key)
            expanded_groups[key] = chans
            expanded_cells[key] = distrikt_cells.get(distrikt, [])
            anchor = distrikt_label_anchors.get(distrikt)
            if suffix in regions:
                # A geographic piece draws, labels and GPS-roams only its own part.
                expanded_cells[key] = _clip_cells(expanded_cells[key], regions[suffix])
                located = [c.repeater for c in chans if c.repeater.latitude is not None and c.repeater.longitude is not None]
                if located:
                    anchor = (
                        sum(r.latitude or 0.0 for r in located) / len(located),
                        sum(r.longitude or 0.0 for r in located) / len(located),
                    )
            if anchor:
                expanded_label_anchors[key] = anchor
            expanded_keys.add(key)
            key_to_name[key] = OV_ZONE_NAME_MARKER + f"DISTRIKT-{distrikt}" + (f" {suffix}" if suffix else "")

    # Resolve roaming_distrikte (raw Distrikt names) against expanded_keys' own synthetic
    # "<distrikt>\x00<suffix>" sub-key space - a roaming Distrikt's every own split piece
    # inherits the flag together (the user selected the whole Distrikt), never just the
    # unsuffixed one.
    expanded_roaming_keys = {key for key in expanded_keys if key.split("\x00", 1)[0] in roaming_distrikte}
    expanded_gps_roaming_keys = {
        key for key in expanded_keys if key.split("\x00", 1)[0] in gps_roaming_distrikte
    }
    expanded_scan_keys = {key for key in expanded_keys if key.split("\x00", 1)[0] in scan_distrikte}

    return _zones_from_groups(
        expanded_groups, expanded_cells, expanded_label_anchors, expanded_keys,
        lambda key: key_to_name[key],
        model,
        call_channels=call_channels,
        roaming_keys=frozenset(expanded_roaming_keys),
        gps_roaming_keys=frozenset(expanded_gps_roaming_keys),
        scan_keys=frozenset(expanded_scan_keys),
        allow_split=False,
        content=expanded_content,
    )


def _dok_voronoi_zones_to_map_payload(
    zone_points: dict[str, list[tuple[float, float]]],
    zone_cells: dict[str, list[list[tuple[float, float]]]],
    zone_label_points: dict[str, tuple[float, float]],
    *,
    flag: str = "is_dok_voronoi",
    color_prefix: str = "dok_voronoi",
    note: str = "DOK-Voronoi-Zone",
) -> list[dict[str, Any]]:
    """Builds config_gui._build_map_html()-shaped payloads for a real Voronoi-tessellation
    zone kind - per-OV (Codeplug.dok_voronoi_zone_points/_cells, the default - one polygon
    per zone) or, via `flag`/`color_prefix`/`note`, per-Distrikt (Codeplug.
    dok_distrikt_zone_points/_cells - one polygon per CONTRIBUTING Ortsverband, since a
    Distrikt zone is the union of its member OVs' own cells, not a separate tessellation of
    its own - see _build_dok_distrikt_zones()) - both built the same way by this module's own
    _zones_from_groups(), which is why `zone_cells`' own values are always a LIST of
    polygons even for the single-polygon per-OV case. Lives here, not in config_gui.py, even
    though it's the map-preview GUI's own payload shape - it's pure dict-shaping with no Qt
    dependency at all, and cpgen.py's own _build_view_snapshot() needs the exact same
    transform for a generated codeplug's saved map snapshot (config_gui.py's "Codeplugs
    anzeigen" viewer reads that back later, never recomputing live) - cpgen.py can import a
    plain codeplug.py helper but never config_gui.py itself (the GUI module imports FROM
    cpgen.py/codeplug.py, not the other way around).

    "points" (that zone's own member repeaters' coordinates) is kept ONLY for
    config_gui._zone_coords_for() to match a channel against a selected zone by coordinate
    (the map's own "DOK" channel-filter tier - see CodeplugChannelsMapPanel); it's never
    drawn as a marker or fed into a hull computation, since "cell_polygon" already IS this
    zone's own real Voronoi cell polygon(s), computed over every known site (Ortsverband, or
    every Ortsverband in a Distrikt), not just this one's own member repeaters. Tells
    _build_map_html()'s own zone-drawing loop to use that list of polygons directly as the
    zone's "hulls" entry instead of computing one itself from "points"/"radius_km" (left at
    0 here - there's no separate point/circle geometry to draw for this zone kind, only the
    cell outline(s); `radius_km == 0` alone already keeps _build_map_html()'s own
    circle-hull computation from ever running on "points", so keeping real coordinates there
    doesn't risk it being drawn some other way). Tagged `flag` (not "is_roaming"): still
    skips the per-point markers a real geo-zone would draw (nothing configured to mark - the
    underlying repeaters already get their own markers drawn separately), but keeps each one
    in its own distinct color from the normal per-zone palette rather than roaming's single
    fixed color - there can be dozens of these at once, tessellating the whole map, and they
    read far better distinguishable from each other than all sharing one color would.

    Iterates `zone_points` (every generated zone of this kind), not `zone_cells` - every
    selected OV/Distrikt zone gets its own payload entry this way even in the defensive edge
    case its own cell couldn't be computed at all (scipy/numpy/shapely missing, or too few
    sites overall): it still appears as a normal, selectable zone in config_gui.py's own
    per-zone list, and its member points still need to be available for the map's "DOK"
    channel-filter tier - it just draws no shape at all in that case (`"cell_polygon": []` is
    falsy, so _build_map_html() skips both the hull AND, since `flag` still marks it
    hull-only, the per-point markers/circles a real geo-zone would otherwise get - its member
    channels already have their own markers drawn separately regardless).

    `zone_label_points` (Codeplug.dok_voronoi_zone_label_points/dok_distrikt_zone_label_points)
    becomes each payload's own `"label_anchor"`, a fixed point _build_map_html() uses
    directly as this zone's own map label position INSTEAD OF averaging its real member
    repeaters' coordinates (that average is what every other zone kind still uses) -
    `zone_label_points` is always anchored to a real Ortsverband's own geocoded site (or a
    Distrikt's own mean of its member Ortsverbände's sites), which is always genuinely
    within Germany regardless of what ends up a member, a defensively simpler guarantee than
    "assume every member repeater is close enough for its average to look right" would be."""
    payloads = []
    for name, points in zone_points.items():
        payloads.append({
            "name": name,
            "mode": "area",
            "radius_km": 0,
            "points": points,
            "cell_polygon": zone_cells.get(name) or [],
            "label_anchor": zone_label_points.get(name),
            "color_key": f"{color_prefix}:{name}",
            "note": note,
            flag: True,
        })
    return payloads


def _gps_roaming_zones_to_map_payload(gps_roaming_zones: list["GPSRoamingZone"]) -> list[dict[str, Any]]:
    """Builds config_gui._build_map_html()-shaped payloads for Codeplug.gps_roaming_zones -
    one real geographic circle per entry, drawn exactly as configured (`points`: a single
    (center_lat, center_lon); `radius_km`: its own real radius) rather than approximated from
    member repeaters the way a DMR roaming zone's own payload has to be (see
    _roaming_zones_to_map_payload()) - a GPSRoamingZone already IS an exact circle, computed
    once by whichever builder created its originating zone (_geo_zone_circle()/_cell_circle()),
    regardless of whether that zone was a geo-zone, an OV-Voronoi zone, or a Distrikt zone.
    Explicitly requested: "weiterhin anbieten, auch die durch die geo-zonen definierten
    Kreise zu visualisieren durch auswahl wie eine geo oder roamingzone links in der liste" -
    confirmed in scope for every GPS-Roaming-flagged zone kind, not just geo-zones.

    Tagged "is_gps_roaming" (own dedicated flag, never "is_roaming" - a GPSRoamingZone is a
    DIFFERENT AnyTone feature from DMR roaming, see GeneratedZone.gps_roaming_zone's own
    docstring on the distinction) so _build_map_html() can give it its own distinct fixed
    color/legend entry, config_gui._zone_kind() its own selectable kind ("gpsroaming"), and
    CodeplugChannelsMapPanel._refresh_zone_select_list() its own heading - deliberately NOT
    fed into config_gui._zone_coords_for()'s own channel-filter-tier matching (unlike a real
    DOK/Distrikt/DMR-roaming zone): this circle's own "points" is a synthetic center, not a
    real member repeater's coordinate, so there is no sensible "which channels does this
    cover" question to answer for it - it's a pure visual overlay of the geofence itself.
    Lives here, not in config_gui.py, same reasoning _dok_voronoi_zones_to_map_payload()'s
    own docstring already gives: cpgen.py's own _build_view_snapshot() needs this exact same
    transform for a generated codeplug's saved map snapshot too."""
    return [
        {
            "name": zone.name,
            "mode": "area",
            "radius_km": zone.radius_km,
            "points": [(zone.center_lat, zone.center_lon)],
            "color_key": f"gps_roaming:{zone.name}",
            "note": "GPS-Roaming-Zone",
            "is_gps_roaming": True,
        }
        for zone in gps_roaming_zones
    ]


def _scan_lists_to_map_payload(zones: list["GeneratedZone"]) -> list[dict[str, Any]]:
    """One map payload per zone with a scan list: a hull around the repeaters its scan list
    actually holds (GeneratedZone.scan_members(), so a list cut to the device limit shows
    its real members). Owner: the DK0BT-Shack Hytera has a scan list, but the map list had
    no entry for it - the "$" in the zone name was the only trace. Hull-only like a roaming
    zone, tagged "is_scan_list_group" (and "is_scan_list" for the thicker outline). Lives
    here for the same reason as _gps_roaming_zones_to_map_payload(): the live preview and
    cpgen._build_view_snapshot() both need it."""
    payloads: list[dict[str, Any]] = []
    for zone in zones:
        if not zone.scan_list:
            continue
        name = zone.scan_list_name or zone.name
        points = list(dict.fromkeys(
            (channel.repeater.latitude, channel.repeater.longitude)
            for channel in zone.scan_members()
            if channel.repeater.latitude is not None and channel.repeater.longitude is not None
        ))
        if not points:
            continue
        payloads.append({
            "name": name,
            "mode": "area",
            "radius_km": 5.0,
            "points": points,
            "color_key": f"scan:{name}",
            "note": "Scanliste",
            "is_scan_list": True,
            "is_scan_list_group": True,
        })
    return payloads
