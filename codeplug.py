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
covers - see _build_geo_zones(). Whether a geo-zone becomes a device scan list (e.g.
AnyTone's ScanList.CSV - see anytone.build_scan_list_rows()) is decided automatically from
its own channel membership relative to every other geo-zone, not a manual per-entry option
- see _determine_geo_zone_scan_lists(); country/prefix and hotspot zones never get one
either way. A geo-zone entry's optional "roaming_zone" flag (default false)
additionally adds a codeplug.roaming_zones entry referencing a codeplug.roaming_channels
entry for each distinct frequency/color-code combination among its BrandMeister repeaters
(regular or hotspot) - see _build_roaming(). Since the geo-zone itself is already split by
country by the time either of these runs, its derived scan list/roaming zone naturally
comes out single-country too; anytone._split_scan_list_zone_by_country()/_build_roaming()
still carry their own equivalent split logic, as a no-op safety net. A geo-zone entry's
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
"license_free_scan_list" additionally builds one more scan list combining every enabled
PMR446/Freenet/LPD433 zone's channels (deliberately excluding Marine, for the same
not-actually-license-free reason) - unlike every other scan list in this codebase, it has
no zone of its own in codeplug.zones/DMRZone.CSV, existing only as a self.extra_scan_lists
entry for anytone.build_scan_list_rows() to pick up - see _build_license_free_zones().

One more fixed zone (marker ".") always holds the IARU Region 1 2m/70cm FM calling
frequencies (25kHz-wide) and the established German 2m/70cm APRS gateway frequencies
(12.5kHz) - see _CALL_FREQUENCIES/_APRS_FREQUENCIES/_build_call_aprs_zone(). Unlike
marine/pmr/freenet/lpd, these are genuine amateur-radio frequencies (not
transmit-prohibited) and are subject to the normal model.bands filter. The two calling
channels (not the APRS ones) are also added to every geo_zones entry, regardless of
whether any repeater actually matched it geographically - see _build_geo_zones().

codeplug.channels is sorted alphabetically by name, and so is each zone's own channels
list - except that within a geo-zone, any OV channel (see ov_channels below) and the two
calling-frequency channels are moved to the end of that zone's list instead of being
sorted in among the rest, so they consistently appear after a geo-zone's "real" repeater
channels (see generate_zones()'s own tail_channel_ids handling).
codeplug.zones lists every geo-zone (name prefixed "+"), then every hotspot zone (name
prefixed "*"), then every license-free listen zone (name prefixed "_"), then the
CALL/APRS zone (name prefixed "."), then every country/prefix zone (name prefixed "#") -
each group alphabetical among itself - see GEO_ZONE_NAME_MARKER/HOTSPOT_ZONE_NAME_MARKER/
LICENSE_FREE_ZONE_NAME_MARKER/CALL_APRS_ZONE_NAME_MARKER/COUNTRY_ZONE_NAME_MARKER.
"""

from __future__ import annotations

import io
import math
import random
import re
import warnings
import zipfile
from dataclasses import dataclass, field
from typing import Any

import license_free
import ov_frequenzen
from repeaters import NETWORK_MODES, NETWORK_REQUIRES_MODE, Repeater, country_prefix, normalize_country

# A conservative default character set for channel/zone names on these 16-character-LCD
# DMR handhelds. Neither AnyTone's nor OpenGD77's docs specify their firmware's exact
# character set, so this sticks to what's safe to display and round-trip through a CSV
# import on either radio family, rather than claiming a verified vendor-specific set.
# "+" and "*" are confirmed exceptions - a real AnyTone DMRZone.CSV export used both as
# marker prefixes on special zone names (e.g. "+APRS", "*DL-Bad Bergzabe"); "#" has no
# such confirmation but is included on the same basis to mark auto-generated country
# zones (see _zone_name).
DEFAULT_NAME_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -/_.+#*$"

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
# Prepended (before GEO_ZONE_NAME_MARKER) to a geo-zone's own name when
# _determine_geo_zone_scan_lists() decided it should be an AnyTone scan list - see its own
# docstring. Not itself a full zone-type marker like the others above (it never appears
# without GEO_ZONE_NAME_MARKER right after it - only geo-zones are ever auto-decided this
# way), just a visible "this one is a scan list" flag in the zone name itself.
SCAN_LIST_NAME_MARKER = "$"
# Prefix marking the combined "all OV frequencies" zone (see _build_ov_zone) - "-" for the
# same unconfirmed-but-consistent reason as LICENSE_FREE_ZONE_NAME_MARKER/
# CALL_APRS_ZONE_NAME_MARKER. Distinct from LICENSE_FREE_ZONE_NAME_MARKER on purpose: an OV
# channel is a genuine amateur-radio frequency (like CALL/APRS), not a transmit-prohibited
# non-amateur one, so it doesn't belong under the same marker as marine/pmr/freenet/lpd.
OV_ZONE_NAME_MARKER = "-"

_CALLSIGN_PREFIX_RE = re.compile(r"^[A-Z]+[0-9]+[A-Z]?")
_BAND_UNIT_RE = re.compile(r"(cm|m)$")


class CodeplugError(RuntimeError):
    """Raised for invalid zone-generation input, such as an unsupported manufacturer."""


def sanitize_channel_name(name: str, allowed_chars: str, max_length: int) -> str:
    """Uppercase `name`, drop any character not in `allowed_chars`, and truncate to `max_length`."""
    cleaned = "".join(char for char in name.upper() if char in allowed_chars)
    return cleaned[:max_length]


def band_digits(band: str) -> str:
    """Strip the trailing unit from a repeaters.BANDS label, e.g. "70cm" -> "70", "2m" -> "2"."""
    return _BAND_UNIT_RE.sub("", band)


def is_swl_callsign(callsign: str) -> bool:
    """True for a blank/whitespace-only callsign or the literal "SWL" (case-insensitive) -
    a Short Wave Listener profile, not a real licensed callsign radioid.net could ever have
    an entry for. Used by cpgen.py (skip the radioid.net lookup entirely, force dmr_id to
    "0", mark every channel listen-only, and skip AnyTone's own APRS channels - an SWL
    operator has no transmitter at all) and anytone.py (same APRS-channel skip)."""
    return (callsign or "").strip().upper() in ("", "SWL")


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
    # True for a 25kHz-wide analog channel (see _build_ov_channels() - German OV round-table
    # frequencies are conventionally run wide, unlike the 12.5kHz default used everywhere
    # else); the manufacturer module turns that into AnyTone's "Band Width"/OpenGD77's
    # "Bandwidth (kHz)" being set to 25 instead of the narrow default. Ignored for digital
    # channels, which don't have a Band Width column to begin with.
    wide_band: bool = False


@dataclass
class GeneratedZone:
    """A named group of channels, sized to fit within one device zone."""

    name: str
    channels: list[GeneratedChannel]
    # True if this zone should also become a device scan list (e.g. AnyTone's ScanList.CSV -
    # see anytone.build_scan_list_rows()) alongside its normal zone entry. For a geo-zone,
    # decided automatically by _determine_geo_zone_scan_lists() (see _build_geo_zones()) -
    # there is no manual per-geo-zone option for this any more. Also set for the license-free
    # bands/OV zone's own scan-list toggles (marine_scan_list/pmr_scan_list/.../ov_scan_list
    # - see Codeplug.generate_zones()); never for a country/prefix or hotspot zone.
    scan_list: bool = False
    # True if this zone should also become a roaming zone (e.g. AnyTone's RoamingZone.CSV -
    # see _build_roaming()) alongside its normal zone entry. Only ever set for geo-zones (via
    # GeoZoneSpec.roaming_zone below) - country/prefix and hotspot zones never are.
    roaming_zone: bool = False
    # True if cpgen.py should read this zone's own BrandMeister repeaters' statically-
    # subscribed talkgroups live (Brandmeister.get_static_talkgroups()) and pin them in
    # DMRTalkGroups.CSV - see cpgen.py's _collect_geo_zone_static_talkgroups(). Only ever
    # set for geo-zones (via GeoZoneSpec.read_static_talkgroups below); opt-in, since it
    # costs one live API call per BrandMeister repeater in the zone.
    read_static_talkgroups: bool = False
    # The originating geo-zone's own "waypoints" route points (GeoZoneSpec.points), ONLY
    # set when that spec was mode="waypoints" with >= 2 points - None for every other zone
    # kind (country/prefix, hotspot, "area" geo-zone, single-point geo-zone). Lets
    # _build_roaming() further split an oversized roaming zone along the same route it was
    # matched against (see TODO.md's roaming-zone-size-split item) without needing to look
    # the originating GeoZoneSpec back up by name - a zone with no route of its own simply
    # can't be split that way, same as a size-oversized "area"/single-point geo-zone can
    # only ever be radius-shrunk, never route-split (see _resolve_oversized_geo_zone()).
    route_points: list[tuple[float, float]] | None = None


@dataclass
class GeoZoneSpec:
    """One explicitly-named geographic zone definition - see the module docstring."""

    name: str
    mode: str  # "waypoints" or "area"
    radius_km: float
    points: list[tuple[float, float]]  # (latitude, longitude), WGS84 degrees
    # Whether this zone becomes an AnyTone scan list is decided automatically, per geo-zone,
    # by _determine_geo_zone_scan_lists() - there used to be a manual "scan_list" option
    # here; removed in favor of that automatic decision, so GeoZoneSpec no longer carries an
    # opinion of its own about it.
    roaming_zone: bool = False  # also generate roaming channels for this zone's BrandMeister repeaters
    # Also read this zone's own BrandMeister repeaters' statically-subscribed talkgroups
    # live via the BrandMeister API and pin them in DMRTalkGroups.CSV - see cpgen.py's
    # _collect_geo_zone_static_talkgroups(). Opt-in (default false): costs one live API
    # call per BrandMeister repeater the zone actually matches.
    read_static_talkgroups: bool = False
    # Order this zone's own channels by distance to its own single point (nearest first)
    # instead of the usual callsign/mode/network sort - see _build_geo_zones(). Only
    # meaningful (and only ever offered in config_gui.py's GeoZoneDialog) for a zone with
    # exactly one point; ignored for "waypoints"/multi-point zones, where "distance to
    # which point" wouldn't have one obvious answer.
    sort_by_distance: bool = False
    # Split by country FIRST, before any size-based splitting - see
    # _resolve_geo_zone_by_country(). Only meaningful for mode="waypoints" (ignored for
    # "area": a blob region has no route to split a country's own repeaters along, unlike a
    # multi-point route); ignored for a zone with just one point too, EXCEPT for one thing:
    # a single-point zone's own repeaters still get filtered down to just the (majority)
    # country the point itself is in, dropping any other country's repeaters entirely -
    # there's no sensible way to turn one circle into several country-specific zones, but
    # dropping cross-border spillover is still meaningful. Default false: the normal
    # size-before-country order (_resolve_oversized_geo_zone()) is unaffected.
    split_by_country: bool = False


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
    message: str
    sub_zones: list[GeoZoneSpec] = field(default_factory=list)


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
    # Raw "default_talkgroup" config value - the talkgroup (by ID or by name) every digital
    # channel's Channel.CSV "Contact/Talk Group" ends up set to, in place of the
    # manufacturer's own built-in default (e.g. AnyTone's "XLX"/7 - see
    # AnytoneConfig.default_contact_name/_id). None (the default) leaves that manufacturer
    # default in place. Resolved from the global "default_talkgroup" config value, or this
    # codeplug's own "default_talkgroup" override if it has one - same replace-not-merge
    # lifecycle as `contacts`/`talkgroups`.
    default_talkgroup: Any = None
    # (talkgroup_id, "<id>/<name>") pair resolved from `default_talkgroup`, matching
    # DMRTalkGroups.CSV's own Name column format - populated by cpgen.py, same lifecycle as
    # resolved_contacts above. None if `default_talkgroup` was unset or couldn't be resolved.
    resolved_default_talkgroup: tuple[int, str] | None = None
    # Zone-generation filter/grouping options (countries/bands/modes/networks/split_zones_by -
    # see generate_zones()), resolved from the global "zones:" config block merged with this
    # codeplug's own "zones:" override.
    zone_filters: dict[str, Any] = field(default_factory=dict)
    channels: list[GeneratedChannel] = field(default_factory=list)  # populated by generate_zones()
    zones: list[GeneratedZone] = field(default_factory=list)  # populated by generate_zones()
    # Scan-list-only entries with no zone of their own in `zones`/DMRZone.CSV - currently
    # just the combined "license_free_scan_list" PMR446+Freenet+LPD433 list, if enabled (see
    # _build_license_free_zones()). anytone.build_scan_list_rows() reads channels + zones +
    # extra_scan_lists together; nothing else does.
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
    # A geo_zones entry generate_zones() had to automatically shrink (split into waypoints
    # pieces, or shrink radius_km) to fit model.max_channels_per_zone - see
    # GeoZoneAdjustment/_resolve_oversized_geo_zone(). Populated by generate_zones(), same
    # lifecycle as channels/zones above; empty whenever every geo-zone already fit as
    # configured.
    geo_zone_adjustments: list[GeoZoneAdjustment] = field(default_factory=list)
    # {geo-zone piece name -> whether _determine_geo_zone_scan_lists() made it an AnyTone
    # scan list} - keyed by each piece's own pre-sanitization name (a plain geo_zones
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
    files: dict[str, bytes] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.callsign}-{self.device_id}"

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
        ov_channels: list[ov_frequenzen.OvChannelSpec] | None = None,
        ov_zone: bool = False,
        generate_country_zones: bool = True,
        restrict_country_zones_to_other_zones: bool = False,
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
        entry flagged "roaming_zone" also populates self.roaming_channels/self.roaming_zones.
        Whether a geo-zone becomes a device scan list is never configured directly - see
        _determine_geo_zone_scan_lists()/_build_geo_zones() for how it's decided
        automatically instead.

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
        `license_free_scan_list` additionally builds one more scan list combining every
        enabled PMR446/Freenet/LPD433 zone's channels - Marine is deliberately never part of
        it, since it isn't actually license-free in most jurisdictions (see the module
        docstring). Unlike every other scan list here, this combined one has no zone of its
        own in self.zones/DMRZone.CSV - it only ever shows up via self.extra_scan_lists.

        `ov_channels` is a list of already-geocoded ov_frequenzen.OvChannelSpec (see
        cpgen.py's _load_ov_channels(), which reads ovfrequenzen.yaml - present whenever
        that file exists, not behind any config flag) - one German DARC "Ortsverband" round-
        table channel per entry, named "<DOK> <Kfz-Kennzeichen-or-Ortsverband>" and never
        part of any country/prefix zone, same as marine/pmr/freenet/lpd above. Unlike those,
        each one has a real latitude/longitude (its Ortsverband's geocoded city), so it
        automatically joins any geo_zones entry its city falls within, exactly like a normal
        repeater would - see _build_ov_channels(). `ov_zone` (default False) additionally
        builds one more zone holding every OV channel (marker "-", see _build_ov_zone()) -
        regardless of geo_zones membership, so every OV channel is reachable somewhere even
        with no geo_zones configured at all; a no-op if `ov_channels` resolves to nothing
        real (e.g. every entry's geocoding failed, or model.bands excludes them all). This
        zone is never itself a scan list (that option was removed) - an OV channel can still
        end up in a scan list only indirectly, via a geo_zones entry its city falls within.
        Always (not behind any flag): an OV channel ending up in zero zones - no geo_zones
        entry its city falls within, and ov_zone off (or, in principle, just not covering it -
        it always covers every OV channel when on, so this only actually happens with ov_zone
        off) - is dropped from self.channels entirely, same "nothing on the radio could ever
        reach it" reasoning as generate_country_zones=False's own orphan-channel drop below.

        Always (not behind any flag): a fixed CALL/APRS zone holding the IARU Region 1
        2m/70cm FM calling frequencies and the established German 2m/70cm APRS gateway
        frequencies (see _CALL_FREQUENCIES/_APRS_FREQUENCIES/_build_call_aprs_zone()) - real
        amateur-radio frequencies, so subject to model.bands like ov_channels, and never
        part of any country/prefix zone. The two calling channels are additionally added to
        every geo_zones entry, regardless of what matched geographically.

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
        """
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
        channels = _build_channels(filtered, modes, name_builder, model)
        channels.extend(_build_channels(hotspot_pool, None, name_builder, model))

        license_free_zone_list, license_free_combined_channels = _build_license_free_zones(
            {
                "marine": marine, "pmr": pmr, "freenet": freenet, "lpd": lpd,
                "marine_scan_list": marine_scan_list, "pmr_scan_list": pmr_scan_list,
                "freenet_scan_list": freenet_scan_list, "lpd_scan_list": lpd_scan_list,
            },
            model,
        )
        license_free_channel_ids = {
            id(channel) for zone in license_free_zone_list for channel in zone.channels
        }
        for zone in license_free_zone_list:
            channels.extend(zone.channels)

        ov_channel_list = _build_ov_channels(ov_channels or [], model)
        ov_channel_ids = {id(channel) for channel in ov_channel_list}
        channels.extend(ov_channel_list)

        ov_zone_list = _build_ov_zone(ov_channel_list, ov_zone, model)

        call_channels = _build_call_aprs_channels(_CALL_FREQUENCIES, model)
        aprs_channels = _build_call_aprs_channels(_APRS_FREQUENCIES, model)
        call_aprs_zone = _build_call_aprs_zone(call_channels, aprs_channels, model)
        call_aprs_channel_ids = {id(channel) for channel in call_channels + aprs_channels}
        channels.extend(call_channels)
        channels.extend(aprs_channels)

        channels.sort(key=lambda c: c.name)
        _dedupe_channel_names(channels, model)

        geo_zone_list, geo_zone_adjustments, geo_zone_scan_lists, geo_zone_channels = _build_geo_zones(
            channels, geo_zones or [], model, call_channels
        )
        geo_zone_list.sort(key=lambda z: z.name)
        hotspot_zone_list = _build_hotspot_zones(channels, hotspot_zones or [], model)
        hotspot_zone_list.sort(key=lambda z: z.name)
        license_free_zone_list.sort(key=lambda z: z.name)
        call_aprs_zone_list = [call_aprs_zone] if call_aprs_zone else []
        excluded_from_country_zones = license_free_channel_ids | ov_channel_ids | call_aprs_channel_ids
        country_channels = [
            channel
            for channel in channels
            if not channel.repeater.is_hotspot and id(channel) not in excluded_from_country_zones
        ]
        other_zone_list = geo_zone_list + hotspot_zone_list + license_free_zone_list + ov_zone_list + call_aprs_zone_list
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
            country_zone_list = _build_zones(
                zone_source_channels, split_zones_by, model, max_channels_per_zone, min_channels_to_split or 0
            )
            country_zone_list.sort(key=lambda z: z.name)
        else:
            country_zone_list = []
        # Geo-zones, then hotspot zones, then license-free listen zones, then the combined OV
        # zone (if any), then the CALL/APRS zone, then the auto-generated country/prefix
        # zones - each group alphabetical within itself.
        zones = other_zone_list + country_zone_list
        # A country_channels entry not covered by any zone that actually made it into
        # `zones` - either because generate_country_zones is off, or because
        # restrict_country_zones_to_other_zones excluded it and nothing else covers it
        # either - would otherwise end up in self.channels (counted against
        # model.max_channels) while appearing in zero zones; same for an OV channel not
        # picked up by any geo_zones entry it geographically falls within and not covered by
        # the combined ov_zone either (off, or this one just isn't in it - not reachable
        # currently, ov_zone always includes every OV channel when on). Both are dropped
        # here in one unified pass - "nothing on the radio could ever reach it" either way.
        # Always applied for OV; restrict_country_zones_to_other_zones is the only way the
        # country_channels side of this ever triggers, since an unrestricted country zone
        # always covers every one of its own source channels by construction.
        zoned_channel_ids = {id(channel) for zone in zones for channel in zone.channels}
        orphaned_ids = (ov_channel_ids | {id(channel) for channel in country_channels}) - zoned_channel_ids
        if orphaned_ids:
            channels = [channel for channel in channels if id(channel) not in orphaned_ids]
        # Within each zone, sort alphabetically as usual, except that an OV channel or
        # calling-frequency channel (only ever present in a geo-zone - see
        # _build_geo_zones()) is moved to the end instead, so a geo-zone's "real" repeater
        # channels always come first.
        tail_channel_ids = ov_channel_ids | {id(channel) for channel in call_channels}
        for zone in zones:
            head = sorted((c for c in zone.channels if id(c) not in tail_channel_ids), key=lambda c: c.name)
            tail = sorted((c for c in zone.channels if id(c) in tail_channel_ids), key=lambda c: c.name)
            zone.channels = head + tail
        _dedupe_zone_names(zones, model)
        _check_limits(model, channels, zones)

        roaming_channels, roaming_zones, roaming_zone_points = _build_roaming(zones, model)

        extra_scan_lists = []
        if license_free_scan_list and license_free_combined_channels:
            combined_name = sanitize_channel_name(
                LICENSE_FREE_ZONE_NAME_MARKER + "LIZENZFREI",
                model.channel_name_allowed_chars, model.channel_name_max_length,
            )
            extra_scan_lists.append(
                GeneratedZone(name=combined_name, channels=license_free_combined_channels, scan_list=True)
            )

        self.channels = channels
        self.zones = zones
        self.extra_scan_lists = extra_scan_lists
        self.roaming_channels = roaming_channels
        self.roaming_zones = roaming_zones
        self.roaming_zone_points = roaming_zone_points
        self.geo_zone_adjustments = geo_zone_adjustments
        self.geo_zone_scan_lists = geo_zone_scan_lists
        self.geo_zone_channels = geo_zone_channels
        return self

    def to_zip_bytes(self) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for filename, content in self.files.items():
                zip_file.writestr(filename, content)
        return buffer.getvalue()


# Maps Codeplug.manufacturer to the module providing its channel_name(repeater, mode, model)
# function. Imported lazily (inside _channel_name_builder) since anytone.py/opengd77.py both
# import from this module - importing them here at module load time would be circular.
_MANUFACTURER_MODULES = {"Anytone": "anytone", "OpenGD77": "opengd77"}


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
    repeaters: list[Repeater], modes_filter: list[str] | None, name_builder, model
) -> list[GeneratedChannel]:
    """One channel per (repeater, mode); if the repeater is part of one or more networks
    for that mode (per repeaters.NETWORK_MODES), one channel per such network instead of
    a single mode-only channel - so a repeater on several networks gets several channels.
    A mode is only used if both the caller's own filter (if any) and the device itself
    (model.modes) support it - the device is a hard limit even with no filter configured,
    since generating e.g. a C4FM channel for an FM/DMR-only radio is never useful. A network
    whose real hardware requirement the device lacks (repeaters.NETWORK_REQUIRES_MODE - e.g.
    WIRES-X needs C4FM even though it's tagged onto the "FM" channel) is excluded the same
    way, falling back to a plain, unlabeled channel for that mode instead. A repeater whose
    band the device's own RF hardware doesn't cover at all (model.bands, e.g. a 2m/70cm-only
    handheld and a 23cm repeater) is skipped entirely, regardless of any mode/network filter
    - a frequency outside the device's actual RF range isn't just unhelpful like an
    unsupported mode, it can make a real CPS reject the whole import."""
    device_modes = set(model.modes)
    allowed_modes = (set(modes_filter) & device_modes) if modes_filter else device_modes
    device_bands = set(getattr(model, "bands", ())) or None
    channels = []
    for repeater in repeaters:
        if device_bands and repeater.band not in device_bands:
            continue
        for mode in sorted(repeater.modes):
            if mode not in allowed_modes:
                continue
            mode_networks = sorted(
                n
                for n in repeater.networks
                if NETWORK_MODES.get(n) == mode and NETWORK_REQUIRES_MODE.get(n, mode) in device_modes
            )
            if mode_networks:
                for network in mode_networks:
                    name = name_builder(repeater, mode, network, model)
                    channels.append(GeneratedChannel(
                        name=name, repeater=repeater, mode=mode, network=network, wide_band=repeater.wide_band
                    ))
            else:
                name = name_builder(repeater, mode, None, model)
                channels.append(GeneratedChannel(name=name, repeater=repeater, mode=mode, wide_band=repeater.wide_band))
    return channels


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
    if len(zones) > model.max_zones:
        warnings.warn(f"{model.name} supports at most {model.max_zones} zones; {len(zones)} were generated.")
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

    Shared by _pack_zone_group() (country/prefix zones) and _build_ov_zone() (the combined
    OV zone, once it's too big for a single zone) so both get this exact same behavior from
    one place - `label` only names the group in the warnings' own text, callers build their
    own zone names (_zone_name() for a country/prefix zone, a DOK-range name for the OV
    zone) separately from the returned chunks."""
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
    seen: dict[str, int] = {}
    for zone in zones:
        seen[zone.name] = seen.get(zone.name, 0) + 1
        occurrence = seen[zone.name]
        if occurrence > 1:
            suffix = f"-{occurrence}"
            zone.name = zone.name[: max(0, model.channel_name_max_length - len(suffix))] + suffix


def _dedupe_channel_names(channels: list[GeneratedChannel], model) -> None:
    """Two different repeaters can end up with the exact same channel_name() - not just from
    truncation, but from genuinely sharing callsign+band+mode(+network) in the source data
    (e.g. two distinct physical repeaters registered under one callsign). Since DMRZone.CSV/
    ScanList.CSV/RoamingChannel.CSV all reference channels purely by name, an unresolved
    duplicate leaves that reference ambiguous - observed as AnyTone CPS's own "subscript out
    of range" runtime error when importing DMRZone.CSV. Same disambiguating-suffix fix as
    _dedupe_zone_names(), applied to channels instead."""
    seen: dict[str, int] = {}
    for channel in channels:
        seen[channel.name] = seen.get(channel.name, 0) + 1
        occurrence = seen[channel.name]
        if occurrence > 1:
            suffix = f"-{occurrence}"
            channel.name = channel.name[: max(0, model.channel_name_max_length - len(suffix))] + suffix


def _zone_name(country: str, group_key: str, chunk: list[GeneratedChannel], model) -> str:
    first_prefix = _callsign_prefix(chunk[0].repeater.callsign)
    last_prefix = _callsign_prefix(chunk[-1].repeater.callsign)
    prefix_range = first_prefix if first_prefix == last_prefix else f"{first_prefix}-{last_prefix}"
    label = country_prefix(country)
    name = COUNTRY_ZONE_NAME_MARKER + " ".join(part for part in (label, group_key, prefix_range) if part)
    # Zone names share the channel-name length/character limits - the docs give no separate figure.
    return sanitize_channel_name(name, model.channel_name_allowed_chars, model.channel_name_max_length)


# --- Geo-zones: convex hull of circle(s) around given points, see GeoZoneSpec/module docstring ---

_KM_PER_DEGREE_LAT = 111.32  # equirectangular approximation - fine at the regional scale geo-zones target
_CIRCLE_SAMPLES = 24  # boundary points approximating each circle, for the convex-hull computation


def _parse_geo_zone(entry: dict[str, Any]) -> GeoZoneSpec:
    try:
        name = str(entry["name"])
        mode = str(entry["mode"])
        radius_km = float(entry["radius_km"])
        points = [(float(point[0]), float(point[1])) for point in entry["points"]]
        roaming_zone = bool(entry.get("roaming_zone", False))
        read_static_talkgroups = bool(entry.get("read_static_talkgroups", False))
        sort_by_distance = bool(entry.get("sort_by_distance", False))
        split_by_country = bool(entry.get("split_by_country", False))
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
        read_static_talkgroups=read_static_talkgroups,
        sort_by_distance=sort_by_distance,
        split_by_country=split_by_country,
    )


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
                roaming_zone=spec.roaming_zone,
                read_static_talkgroups=spec.read_static_talkgroups, sort_by_distance=spec.sort_by_distance,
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
    if len(points) < 2:
        return 0.0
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
    return best_cum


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
    spec: GeoZoneSpec, repeaters: list[Repeater], channels: list[GeneratedChannel], call_channel_count: int = 0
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
    report a slightly wrong count in GeoZoneAdjustment.message."""
    matched_ids = {id(repeater) for repeater in _repeaters_in_geo_zone(repeaters, spec)}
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
    spec: GeoZoneSpec, repeaters: list[Repeater], channels: list[GeneratedChannel], model, call_channel_count: int = 0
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
    original geo_zones entry."""
    _, original_total = _count_matched_channels(spec, repeaters, channels, call_channel_count)

    if spec.mode == "waypoints" and len(spec.points) >= 2 and _path_length_km(spec.points) > 0:
        best_worst_total = original_total
        for pieces in range(2, _GEO_ZONE_SPLIT_MAX_PIECES + 1):
            sub_specs = _split_waypoints_into(spec, pieces)
            totals = [_count_matched_channels(sub, repeaters, channels, call_channel_count)[1] for sub in sub_specs]
            worst = max(totals) if totals else 0
            if worst <= model.max_channels_per_zone:
                message = (
                    f"Geo-Zone {spec.name!r} hatte {original_total} Kanäle (Limit "
                    f"{model.max_channels_per_zone} pro Zone) - in {pieces} Teilstücke entlang der "
                    f"Route zerlegt (größtes Teilstück jetzt {worst} Kanäle)."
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
            roaming_zone=spec.roaming_zone,
            read_static_talkgroups=spec.read_static_talkgroups, sort_by_distance=spec.sort_by_distance,
        )
        geographic_count, total = _count_matched_channels(shrunk, repeaters, channels, call_channel_count)
        # geographic_count > 0 is deliberate, not just total <= the limit: a radius shrunk
        # all the way down to matching no REAL repeater "fits" in the trivial sense (the
        # two calling channels alone are already <= any positive limit), but that's not a
        # real fix - _build_geo_zones() drops a geo-zone with zero geographic matches
        # regardless of call_channel_count, so it'd just quietly disappear rather than
        # genuinely resolve the oversized-zone problem. Falling through to the "nothing
        # helped" message below instead is more honest about what actually happened.
        if geographic_count > 0 and total <= model.max_channels_per_zone:
            message = (
                f"Geo-Zone {spec.name!r} hatte {original_total} Kanäle (Limit "
                f"{model.max_channels_per_zone} pro Zone) - Radius von {spec.radius_km:g}km auf "
                f"{radius:g}km verkleinert (jetzt {total} Kanäle)."
            )
            return [shrunk], GeoZoneAdjustment(name=spec.name, new_radius_km=radius, message=message)
        if radius <= 0:
            break

    message = (
        f"Geo-Zone {spec.name!r} hat {original_total} Kanäle (Limit {model.max_channels_per_zone} pro "
        f"Zone) und konnte weder durch Zerlegen noch durch Verkleinern des Radius klein genug gemacht "
        f"werden - wird trotzdem so erzeugt; bitte die Konfiguration prüfen."
    )
    return [spec], GeoZoneAdjustment(name=spec.name, new_radius_km=None, message=message)


def _resolve_geo_zone_by_country(
    spec: GeoZoneSpec, repeaters: list[Repeater], channels: list[GeneratedChannel], model, call_channels: list[GeneratedChannel]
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
      to (country-suffixed name, like Phase 3's own by-country split - see
      _build_geo_zones()'s docstring there); a country whose own piece is still oversized is
      further split into contiguous route segments via _project_distance_along_route() +
      _split_sorted_into_chunks(), instead of _split_waypoints_into() (which splits the
      whole, still-multi-country route, not one country's own subset of it).
    """
    matched_ids = {id(repeater) for repeater in _repeaters_in_geo_zone(repeaters, spec)}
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

    def _spec_like(name: str) -> GeoZoneSpec:
        return GeoZoneSpec(
            name=name, mode=spec.mode, radius_km=spec.radius_km, points=spec.points,
            roaming_zone=spec.roaming_zone, read_static_talkgroups=spec.read_static_talkgroups,
            sort_by_distance=spec.sort_by_distance,
        )

    max_count = model.max_channels_per_zone - len(call_channels) if model.max_channels_per_zone else None

    if len(spec.points) == 1:
        target_country, kept = max(by_country.items(), key=lambda kv: len(kv[1]))
        dropped = {country: chans for country, chans in by_country.items() if country != target_country}
        messages = []
        if dropped:
            dropped_summary = ", ".join(f"{country} {len(chans)}" for country, chans in dropped.items())
            messages.append(
                f"Geo-Zone {spec.name!r} (ein Punkt, 'split_by_country') behält nur {target_country} "
                f"({len(kept)} Kanäle) - andere Länder verworfen: {dropped_summary}."
            )
        if max_count is not None and len(kept) > max_count:
            radius = spec.radius_km
            while radius > 0:
                radius = max(0.0, radius - _GEO_ZONE_RADIUS_STEP_KM)
                shrunk = GeoZoneSpec(
                    name=spec.name, mode=spec.mode, radius_km=radius, points=spec.points,
                    roaming_zone=spec.roaming_zone, read_static_talkgroups=spec.read_static_talkgroups,
                    sort_by_distance=spec.sort_by_distance,
                )
                shrunk_matched = {id(r) for r in _repeaters_in_geo_zone(repeaters, shrunk)}
                shrunk_kept = [c for c in kept if id(c.repeater) in shrunk_matched]
                if shrunk_kept and len(shrunk_kept) <= max_count:
                    messages.append(
                        f"Geo-Zone {spec.name!r} hatte danach noch {len(kept)} Kanäle (Limit "
                        f"{model.max_channels_per_zone} pro Zone) - Radius von {spec.radius_km:g}km auf "
                        f"{radius:g}km verkleinert (jetzt {len(shrunk_kept)} Kanäle)."
                    )
                    return [(_spec_like(spec.name), shrunk_kept)], GeoZoneAdjustment(
                        name=spec.name, new_radius_km=radius, message=" ".join(messages), sub_zones=[shrunk]
                    )
                if radius <= 0:
                    break
            messages.append(
                f"Geo-Zone {spec.name!r} hat danach immer noch {len(kept)} Kanäle (Limit "
                f"{model.max_channels_per_zone} pro Zone) und konnte auch durch Verkleinern des Radius nicht "
                f"klein genug gemacht werden - wird trotzdem so erzeugt; bitte die Konfiguration prüfen."
            )
        piece_spec = _spec_like(spec.name)
        adjustment = GeoZoneAdjustment(name=spec.name, new_radius_km=None, message=" ".join(messages), sub_zones=[piece_spec]) if messages else None
        return [(piece_spec, kept)], adjustment

    multi_country = len(by_country) > 1
    pieces: list[tuple[GeoZoneSpec, list[GeneratedChannel]]] = []
    messages = []
    if multi_country:
        summary = ", ".join(f"{country} {len(chans)}" for country, chans in by_country.items())
        messages.append(f"Geo-Zone {spec.name!r} zuerst nach Land aufgeteilt: {summary}.")
    for country, country_channels in by_country.items():
        name = spec.name
        if multi_country:
            name = sanitize_channel_name(
                f"{spec.name} {country_prefix(country)}", model.channel_name_allowed_chars, model.channel_name_max_length
            )
        if max_count is None or len(country_channels) <= max_count:
            pieces.append((_spec_like(name), country_channels))
            continue
        ordered = sorted(
            country_channels,
            key=lambda c: _project_distance_along_route(c.repeater.latitude or 0.0, c.repeater.longitude or 0.0, spec.points),
        )
        chunks = _split_sorted_into_chunks(ordered, max_count)
        if chunks is None:
            messages.append(
                f"{country}-Teil von {spec.name!r} hat {len(country_channels)} Kanäle (Limit "
                f"{model.max_channels_per_zone} pro Zone) und konnte auch entlang der Route nicht klein "
                f"genug zerlegt werden - wird trotzdem so erzeugt; bitte die Konfiguration prüfen."
            )
            pieces.append((_spec_like(name), country_channels))
            continue
        if len(chunks) > 1:
            messages.append(
                f"{country}-Teil von {spec.name!r} hatte {len(country_channels)} Kanäle (Limit "
                f"{model.max_channels_per_zone} pro Zone) - zusätzlich in {len(chunks)} Teilstücke entlang "
                f"der Route zerlegt (größtes Teilstück jetzt {max(len(c) for c in chunks)} Kanäle)."
            )
            for i, chunk in enumerate(chunks):
                pieces.append((_spec_like(f"{name} {i + 1}"), chunk))
        else:
            pieces.append((_spec_like(name), chunks[0]))

    adjustment = None
    if messages:
        adjustment = GeoZoneAdjustment(
            name=spec.name, new_radius_km=None, message=" ".join(messages), sub_zones=[p for p, _ in pieces]
        )
    return pieces, adjustment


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
            x, y = _local_xy(channel.repeater.latitude, channel.repeater.longitude, origin_lat, origin_lon)
            return math.hypot(x, y)

        return distance_key
    return lambda channel: (channel.repeater.callsign, channel.mode, channel.network or "")


def _determine_geo_zone_scan_lists(
    channel_sets: list[frozenset[int]], size_ok: list[bool] | None = None
) -> list[bool]:
    """Decide, for each of `channel_sets` (one geographically-matched channel-id set per
    geo-zone piece - never including the always-added calling channels, see
    _build_geo_zones() - in the same order they'll be built), whether that piece should
    automatically become an AnyTone scan list. Replaces the old manual per-geo-zone
    "scan_list" config option entirely, via three rules unified into one set-containment
    computation:

    - A piece whose set doesn't overlap ANY other piece's set at all becomes its own scan
      list - there's nothing for it to conflict with.
    - A piece that properly contains one or more other pieces' sets, and isn't itself a
      proper subset of any other piece, becomes the scan list for that whole nested group -
      the smaller, contained pieces do not also get one of their own.
    - Several pieces with the EXACT SAME set (and none a proper subset of anything larger)
      are a tie - since AnyTone's own scan lists must not overlap, one of them is picked at
      random rather than making all of them scan lists.

    A piece with any OTHER kind of overlap - genuinely partial, neither side a subset of
    the other - qualifies for none of the above and simply never becomes a scan list; the
    old cross-zone overlap-dedup logic this replaces (anytone.py's own
    _deduplicate_scan_list_overlaps(), now removed) is gone along with it, so there is
    deliberately no attempt to partially reconcile a messy overlap here.

    `size_ok` (default: every piece eligible) marks a piece already too big for the
    device's own max_scan_list_channels on its own (see _build_geo_zones()'s own call) -
    such a piece is removed from the candidate pool ENTIRELY before any of the three rules
    above run, not merely vetoed afterward: it never becomes a scan list itself, and (since
    it's gone from the pool, not just disqualified) it also never blocks a smaller piece it
    happens to properly contain from becoming eligible in its place - e.g. if the oversized
    outer zone of a nested pair is excluded this way, the smaller inner one can still become
    the scan list if it's undersized and otherwise eligible once the outer one is out of
    the picture."""
    count = len(channel_sets)
    if size_ok is None:
        size_ok = [True] * count
    bad_overlap = [False] * count
    properly_contained = [False] * count
    for i in range(count):
        if not size_ok[i]:
            continue
        for j in range(count):
            if i == j or not size_ok[j]:
                continue
            a, b = channel_sets[i], channel_sets[j]
            if not (a & b) or a == b:
                continue  # disjoint or equal - no exclusion from either of those alone
            if a < b:
                properly_contained[i] = True
            elif not (a > b):
                bad_overlap[i] = True

    eligible = [i for i in range(count) if size_ok[i] and not bad_overlap[i] and not properly_contained[i]]
    result = [False] * count
    assigned: set[int] = set()
    for i in eligible:
        if i in assigned:
            continue
        tied = [j for j in eligible if j not in assigned and channel_sets[j] == channel_sets[i]]
        assigned.update(tied)
        winner = tied[0] if len(tied) == 1 else random.choice(tied)
        result[winner] = True
    return result


def _build_geo_zones(
    channels: list[GeneratedChannel],
    geo_zone_entries: list[dict[str, Any]],
    model,
    call_channels: list[GeneratedChannel],
) -> tuple[list[GeneratedZone], list[GeoZoneAdjustment], dict[str, bool], dict[str, list[str]]]:
    if not geo_zone_entries:
        return [], [], {}, {}

    unique_repeaters = list({id(channel.repeater): channel.repeater for channel in channels}.values())
    adjustments: list[GeoZoneAdjustment] = []

    # Phase 1: resolve every geo_zones entry (including any capacity-driven split/shrink)
    # down to its own list of (sub_spec, geographically-matched channels) pieces, without
    # building any GeneratedZone yet - _determine_geo_zone_scan_lists() (phase 2, right
    # after) needs every piece's own channel set available at once to compare them against
    # each other, which isn't possible while still building zones one entry at a time.
    # Each piece also carries the ORIGINAL, un-split geo_zones entry's own name
    # (`original_name`, identical for every piece of one entry) - Phase 3 needs it
    # separately from sub_spec.name (which, for a size-split piece, already has its own
    # " 1"/" 2"/... suffix baked in by _split_waypoints_into()/_resolve_oversized_geo_zone())
    # to build the final name with the country prefix ALWAYS right after the base name,
    # before any size-split suffix - see Phase 3's own comment on this.
    pieces: list[tuple[GeoZoneSpec, list[GeneratedChannel], str]] = []
    for entry in geo_zone_entries:
        spec = _parse_geo_zone(entry)

        # split_by_country reorders things entirely (country first, size-based splitting
        # only within a country afterward, if still needed) - handled by its own function,
        # which returns already-matched (spec, channels) pieces directly rather than bare
        # specs for the loop below to re-match geometrically (a country isn't expressible
        # as geometry - see _resolve_geo_zone_by_country()'s own docstring).
        if spec.split_by_country and spec.mode == "waypoints":
            country_pieces, adjustment = _resolve_geo_zone_by_country(
                spec, unique_repeaters, channels, model, call_channels
            )
            pieces.extend((sub_spec, zone_channels, spec.name) for sub_spec, zone_channels in country_pieces)
            if adjustment is not None:
                adjustments.append(adjustment)
            continue

        specs_to_build = [spec]
        _, spec_total = _count_matched_channels(spec, unique_repeaters, channels, len(call_channels))
        if model.max_channels_per_zone and spec_total > model.max_channels_per_zone:
            specs_to_build, adjustment = _resolve_oversized_geo_zone(
                spec, unique_repeaters, channels, model, call_channel_count=len(call_channels)
            )
            if adjustment is not None:
                adjustment.sub_zones = list(specs_to_build)
                adjustments.append(adjustment)

        for sub_spec in specs_to_build:
            matched_ids = {id(repeater) for repeater in _repeaters_in_geo_zone(unique_repeaters, sub_spec)}
            zone_channels = sorted(
                (channel for channel in channels if id(channel.repeater) in matched_ids),
                key=_zone_channel_sort_key(sub_spec),
            )
            if not zone_channels:
                warnings.warn(f"Geo-zone {sub_spec.name!r} matched no repeaters.")
                continue
            pieces.append((sub_spec, zone_channels, spec.name))

    # Phase 2: decide which pieces become scan lists, all at once - see the function's own
    # docstring for the three rules this implements. Only for a model that actually has scan
    # lists at all (AnyTone - see AnytoneModel.max_scan_list_channels; OpenGD77 has no such
    # attribute at all, since its own firmware has no scan-list concept, scanning zone-wise
    # instead) - marking an OpenGD77 zone's name with SCAN_LIST_NAME_MARKER for a feature
    # that doesn't apply to it at all would just be confusing, not merely unused. A piece
    # already too big for the device's own max_scan_list_channels on its own (total size,
    # including the two always-added calling channels - the same count _check_device_
    # limits() would reject on) is excluded from candidacy entirely (size_ok=False) before
    # the three rules even run - see _determine_geo_zone_scan_lists()'s own docstring for
    # why that's not the same as just vetoing it afterward.
    if hasattr(model, "max_scan_list_channels"):
        size_ok = [
            len(zone_channels) + len(call_channels) <= model.max_scan_list_channels
            for _, zone_channels, _ in pieces
        ]
        scan_list_flags = _determine_geo_zone_scan_lists(
            [frozenset(id(channel) for channel in zone_channels) for _, zone_channels, _ in pieces], size_ok=size_ok
        )
    else:
        scan_list_flags = [False] * len(pieces)

    # Phase 3: build the actual GeneratedZone(s) for each piece, same per-country split as
    # before, now also prefixing SCAN_LIST_NAME_MARKER onto a scan-list piece's own name.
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
    for (sub_spec, zone_channels, original_name), is_scan_list in zip(pieces, scan_list_flags):
        scan_list_by_piece[sub_spec.name] = is_scan_list
        channels_by_piece[sub_spec.name] = [c.name for c in zone_channels] + [c.name for c in call_channels]
        marker = (SCAN_LIST_NAME_MARKER if is_scan_list else "") + GEO_ZONE_NAME_MARKER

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

        # A geo-zone whose matched repeaters span more than one country is split into one
        # zone per country instead of a single mixed one - different countries permit
        # different frequency ranges on the same band (70cm notably differs between e.g.
        # Sweden and Germany), so a single zone listing a repeater from each could offer a
        # channel that isn't actually licensed for use in every country it covers. This also
        # naturally keeps a scan-list/roaming_zone flagged entry's derived ScanList.CSV/
        # RoamingZone.CSV single-country too; anytone._split_scan_list_zone_by_country()/
        # _build_roaming() keep their own equivalent split as a no-op safety net, in case a
        # future zone source ever produces a multi-country zone some other way. An unset
        # country (e.g. missing source data) falls back to "Unknown", same as
        # _group_by_country() uses for the auto-generated country/prefix zones.
        by_country: dict[str, list[GeneratedChannel]] = {}
        for channel in zone_channels:
            by_country.setdefault(channel.repeater.country or "Unknown", []).append(channel)
        multi_country = len(by_country) > 1

        for country, country_channels in by_country.items():
            name_parts = [original_name]
            if multi_country:
                name_parts.append(country_prefix(country))
            if split_suffix:
                name_parts.append(split_suffix)
            name = sanitize_channel_name(
                marker + " ".join(name_parts), model.channel_name_allowed_chars, model.channel_name_max_length
            )
            # Every geo-zone also gets the two FM calling channels (not the APRS ones),
            # regardless of what actually matched geographically - see the module docstring.
            zones.append(
                GeneratedZone(
                    name=name,
                    channels=country_channels + call_channels,
                    scan_list=is_scan_list,
                    roaming_zone=sub_spec.roaming_zone,
                    read_static_talkgroups=sub_spec.read_static_talkgroups,
                    # Only a real, >= 2-point "waypoints" route can be further split along
                    # itself later - see GeneratedZone.route_points and _build_roaming()'s
                    # own oversized-roaming-zone split.
                    route_points=sub_spec.points if sub_spec.mode == "waypoints" and len(sub_spec.points) >= 2 else None,
                )
            )
    return zones, adjustments, scan_list_by_piece, channels_by_piece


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
    - one GeneratedRoamingZone per (roaming zone, country) combination among its own
      repeaters (one entry per distinct repeater, in the zone's own channel order - a
      repeater with e.g. both FM and DMR channels in the zone still only contributes once),
      referencing the RoamingChannel list above by index - hence a zone can reference the
      same index more than once, whenever two of its repeaters share a roaming channel. A
      zone whose repeaters span more than one country is split into one GeneratedRoamingZone
      per country instead of one mixed zone, name suffixed with that country's
      amateur-radio prefix (e.g. "+ALPINE DL"/"+ALPINE OE") - different countries permit
      different frequency ranges on the same band (70cm notably differs between e.g. Sweden
      and Germany), so a single roaming zone spanning several could have AnyTone
      auto-select a repeater whose frequency isn't actually licensed for use in the country
      the radio is currently in. A zone with at most one country among its repeaters keeps
      its plain, unsuffixed name.
    - if a (zone, country) group is still over model.max_roaming_channels_per_zone AND the
      originating zone came from a "waypoints" route (GeneratedZone.route_points is not
      None - see _build_geo_zones()' Phase 3), it's further split into contiguous segments
      along that same route (_project_distance_along_route() + _split_sorted_into_chunks()),
      each its own GeneratedRoamingZone (name suffixed " a", " b", ... via _letter_suffix() -
      deliberately NOT the geo-zone-level split's "1"/"2"/... scheme, since the two splits
      cut at different boundaries and aren't piece-for-piece congruent, even along the same
      underlying route - a roaming zone is always already single-country by the time size
      matters here, this split only ever runs after that). A
      group with no route of its own (an "area"/single-point geo-zone, or a route-split
      piece that stopped helping) that's still oversized is left as one single (possibly
      still oversized) GeneratedRoamingZone, same as before this - cpgen.py's own
      _check_device_limits() still hard-refuses to generate rather than silently ship it.

    A repeater with no color code can't produce a roaming channel and is skipped with a
    warning before any size check (so the check only ever counts repeaters that will
    actually end up as members); a (zone, country) combination left with no members that
    way is dropped, also with a warning.
    """
    key_to_index: dict[tuple[float, float, int], int] = {}
    roaming_channels: list[RoamingChannel] = []
    roaming_zones: list[GeneratedRoamingZone] = []
    roaming_zone_points: dict[str, list[tuple[float, float]]] = {}
    max_per_zone = getattr(model, "max_roaming_channels_per_zone", None)

    def _emit(name: str, repeaters: list[Repeater]) -> None:
        member_indexes: list[int] = []
        for repeater in repeaters:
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
        seen_repeaters: dict[int, Repeater] = {}
        for channel in zone.channels:
            seen_repeaters.setdefault(id(channel.repeater), channel.repeater)

        # Filtered to BrandMeister-networked repeaters before grouping by country, so a
        # geo-zone's non-BrandMeister members (e.g. an FM-only CALL/APRS calling channel,
        # appended to every geo-zone regardless of geography and carrying no country of its
        # own - see _build_geo_zones()) never manufacture a bogus, always-empty country
        # group of their own.
        brandmeister_repeaters = [r for r in seen_repeaters.values() if "BrandMeister" in r.networks]
        if not brandmeister_repeaters:
            warnings.warn(f"Roaming zone {zone.name!r} matched no BrandMeister repeaters.")
            continue

        by_country: dict[str, list[Repeater]] = {}
        for repeater in brandmeister_repeaters:
            by_country.setdefault(repeater.country, []).append(repeater)
        multi_country = len(by_country) > 1

        for country, country_repeaters in by_country.items():
            zone_label = f"{zone.name!r} in {country!r}" if multi_country else repr(zone.name)
            with_color_code = []
            for repeater in country_repeaters:
                if repeater.color_code is None:
                    warnings.warn(f"Roaming zone {zone_label}: repeater {repeater.callsign!r} has no color code, skipping.")
                    continue
                with_color_code.append(repeater)

            if not with_color_code:
                warnings.warn(f"Roaming zone {zone_label} matched no repeaters with a color code.")
                continue

            name = zone.name
            if multi_country:
                name = sanitize_channel_name(
                    f"{zone.name} {country_prefix(country)}",
                    model.channel_name_allowed_chars,
                    model.channel_name_max_length,
                )

            chunks = None
            if max_per_zone is not None and len(with_color_code) > max_per_zone and zone.route_points is not None:
                ordered = sorted(
                    with_color_code,
                    key=lambda r: _project_distance_along_route(r.latitude or 0.0, r.longitude or 0.0, zone.route_points),
                )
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
        name = sanitize_channel_name(
            HOTSPOT_ZONE_NAME_MARKER + spec.name, model.channel_name_allowed_chars, model.channel_name_max_length
        )
        zones.append(GeneratedZone(name=name, channels=zone_channels))
    return zones


# (config flag, zone label, channel-name prefix, channel plan) - see license_free.py.
_LICENSE_FREE_BANDS = [
    ("marine", "MARINE", "MARINE", license_free.MARINE_CHANNELS),
    ("pmr", "PMR446", "PMR", license_free.PMR446_CHANNELS),
    ("freenet", "FREENET", "FREENET", license_free.FREENET_CHANNELS),
    ("lpd", "LPD433", "LPD", license_free.LPD433_CHANNELS),
]

# Bands eligible for the combined "license_free_scan_list" - every _LICENSE_FREE_BANDS
# entry except Marine VHF, which (unlike PMR446/Freenet/LPD433) needs a real marine-radio
# operator's certificate in most jurisdictions and so isn't actually license-free.
_COMBINED_LICENSE_FREE_SCAN_LIST_BANDS = frozenset({"pmr", "freenet", "lpd"})


def _build_license_free_zones(
    flags: dict[str, bool], model
) -> tuple[list[GeneratedZone], list[GeneratedChannel]]:
    """Build one "listen-only" zone per enabled band flag (marine/pmr/freenet/lpd in
    `flags`), from the fixed channel plans in license_free.py - static, non-amateur simplex
    frequencies, not sourced from any repeater API or grouped by country. Deliberately
    bypasses model.bands (a device's receive coverage is normally far wider than its
    transmit allocation, which is what model.bands represents - see _build_channels())
    since every channel here is marked listen_only=True; the manufacturer module turns that
    into a transmit-prohibited channel (AnyTone's "PTT Prohibit"/OpenGD77's "Rx Only").

    Each band's own zone is additionally marked scan_list=True when `flags` has that band's
    own "<band>_scan_list" set (e.g. "pmr_scan_list") - a no-op if the band itself is off,
    since then no zone for it exists to mark.

    Returns (zones, combined_channels) - `combined_channels` is every channel from an
    enabled _COMBINED_LICENSE_FREE_SCAN_LIST_BANDS zone (PMR446/Freenet/LPD433, never
    Marine), for generate_zones() to turn into the "license_free_scan_list" combined scan
    list if that flag is set. Reuses the exact same GeneratedChannel objects as the
    per-band zones above (not copies) - a channel whose own band scan list is also enabled
    then legitimately appears in both that list and this combined one; there is no
    cross-scan-list overlap handling here any more (see anytone.build_scan_list_rows()'s
    own docstring)."""
    zones = []
    combined_channels = []
    for flag_name, zone_label, channel_prefix, plan in _LICENSE_FREE_BANDS:
        if not flags.get(flag_name):
            continue
        channels = []
        for label, frequency in plan:
            repeater = Repeater(
                callsign=f"{channel_prefix}{label}", rx_frequency=frequency, tx_frequency=frequency,
                band="", modes={"FM"},
            )
            name = sanitize_channel_name(
                repeater.callsign, model.channel_name_allowed_chars, model.channel_name_max_length
            )
            channels.append(GeneratedChannel(name=name, repeater=repeater, mode="FM", listen_only=True))
        zone_name = sanitize_channel_name(
            LICENSE_FREE_ZONE_NAME_MARKER + zone_label, model.channel_name_allowed_chars, model.channel_name_max_length
        )
        zones.append(GeneratedZone(name=zone_name, channels=channels, scan_list=bool(flags.get(f"{flag_name}_scan_list"))))
        if flag_name in _COMBINED_LICENSE_FREE_SCAN_LIST_BANDS:
            combined_channels.extend(channels)
    return zones, combined_channels


# (label, band, frequency MHz, wide_band) - the IARU Region 1 VHF/UHF band plan's FM calling
# frequencies (145.500 MHz on 2m, 433.500 MHz on 70cm - see
# https://www.iaru-r1.org/wp-content/uploads/2021/03/UHF-Bandplan.pdf and its VHF
# counterpart), conventionally run 25kHz-wide like the OV channels above (wide_band=True).
_CALL_FREQUENCIES = [
    ("CALL 2M", "2m", 145.500, True),
    ("CALL 70CM", "70cm", 433.500, True),
]
# (label, band, frequency MHz, wide_band) - established APRS gateway/digipeater
# frequencies: 144.800 MHz on 2m (this project's own existing
# anytone.APRS_FALLBACK_FREQUENCY_MHZ, not imported here to avoid a circular import - just
# duplicated as a literal); 432.500 MHz on 70cm is the frequency German 70cm APRS
# digipeaters/gateways (DB0INS, DB0ASE, DB0SBN, DM0HRO, DL4ALI) actually use. Both stay at
# the project's normal 12.5kHz default (wide_band=False), unlike the calling channels above.
_APRS_FREQUENCIES = [
    ("APRS 2M", "2m", 144.800, False),
    ("APRS 70CM", "70cm", 432.500, False),
]


def _build_call_aprs_channels(plan: list[tuple[str, str, float, bool]], model) -> list[GeneratedChannel]:
    """One simplex GeneratedChannel per (label, band, frequency, wide_band) entry in `plan`
    (_CALL_FREQUENCIES or _APRS_FREQUENCIES) - like _build_ov_channels(), subject to the
    normal model.bands filter (these are genuine amateur-radio frequencies, unlike the
    license-free plans, which deliberately bypass it)."""
    device_bands = set(getattr(model, "bands", ())) or None
    channels = []
    for label, band, frequency, wide_band in plan:
        if device_bands and band not in device_bands:
            continue
        repeater = Repeater(
            callsign=label, rx_frequency=frequency, tx_frequency=frequency, band=band, modes={"FM"}
        )
        name = sanitize_channel_name(label, model.channel_name_allowed_chars, model.channel_name_max_length)
        channels.append(GeneratedChannel(name=name, repeater=repeater, mode="FM", wide_band=wide_band))
    return channels


def _build_call_aprs_zone(
    call_channels: list[GeneratedChannel], aprs_channels: list[GeneratedChannel], model
) -> GeneratedZone | None:
    """The fixed CALL/APRS zone - both calling channels plus both APRS channels (whichever
    of the four survived model.bands filtering in _build_call_aprs_channels()), or None if
    the device's bands ruled out every one of them."""
    zone_channels = call_channels + aprs_channels
    if not zone_channels:
        return None
    name = sanitize_channel_name(
        CALL_APRS_ZONE_NAME_MARKER + "CALL APRS", model.channel_name_allowed_chars, model.channel_name_max_length
    )
    return GeneratedZone(name=name, channels=zone_channels)


def _build_ov_channels(ov_channels: list[ov_frequenzen.OvChannelSpec], model) -> list[GeneratedChannel]:
    """Build one GeneratedChannel per already-geocoded OV entry (see cpgen.py's
    _load_ov_channels(), which reads ovfrequenzen.yaml and resolves each Ortsverband's city
    to a latitude/longitude before this ever runs) - an FM simplex channel named "<DOK>
    <Kennzeichen-or-Ortsverband>" (see ov_frequenzen.channel_label()). Subject to the same
    model.bands hard filter a real repeater gets (unlike license-free channels, these are
    genuine amateur-radio frequencies, so a device with no 23cm hardware correctly never
    gets a 23cm OV channel) - but, like license-free channels, never grouped into an
    automatic country/prefix zone (see generate_zones()'s own exclusion of these from
    country_channels). Simply being added to the same `channels` list generate_zones()
    passes to _build_geo_zones() is what makes an OV channel automatically join any geo_zone
    its city's coordinates fall within - no separate logic needed for that part."""
    device_bands = set(getattr(model, "bands", ())) or None
    channels = []
    for entry in ov_channels:
        if entry.latitude is None or entry.longitude is None:
            continue
        if device_bands and entry.band not in device_bands:
            continue
        repeater = Repeater(
            callsign=entry.dok, rx_frequency=entry.frequency, tx_frequency=entry.frequency,
            band=entry.band, modes={"FM"}, city=entry.ortsverband, country="Germany",
            latitude=entry.latitude, longitude=entry.longitude,
        )
        label = ov_frequenzen.channel_label(entry.dok, entry.ortsverband)
        name = sanitize_channel_name(label, model.channel_name_allowed_chars, model.channel_name_max_length)
        channels.append(GeneratedChannel(name=name, repeater=repeater, mode="FM", wide_band=True))
    return channels


def _build_ov_zone(
    ov_channel_list: list[GeneratedChannel], ov_zone: bool, model
) -> list[GeneratedZone]:
    """Build a single zone (marker "-") holding every already-built OV channel in
    `ov_channel_list` (see _build_ov_channels()), if `ov_zone` is set - reuses those exact
    GeneratedChannel objects (not copies), same as every other zone-builder here, so this
    doesn't add anything new to self.channels: an OV channel is always generated regardless
    of this flag (see generate_zones()), this only additionally makes every one of them
    reachable in one place even for an OV channel whose city falls within no geo_zones entry
    at all - without this, such a channel would exist in self.channels/DMRZone.CSV's row
    count but appear in zero zones, unreachable in practice. Never itself a scan list - the
    OV zone's own scan-list option was removed; an OV channel can still end up in a scan
    list only indirectly, via a geo_zones entry its city geographically falls within.
    Returns an empty list (not a bare None) both when `ov_zone` is off and when it's on but
    there are simply no OV channels to put in it - a zone-list-shaped result either way, for
    generate_zones() to splice into its own `zones = ... + ov_zone_list + ...` unconditionally.

    Split into several zones - by DOK (each entry's own `repeater.callsign`, e.g. "B01"),
    using the exact same run-packing machinery a country's own auto-zones use
    (_pack_channels_into_chunks()), so a DOK never ends up split across two zones - whenever
    the combined OV channel count exceeds the device's own max_channels_per_zone; a config
    with enough ovfrequenzen.yaml entries, or a small-zone device (e.g. OpenGD77's GD-77S at
    16 channels/zone), can easily exceed it with just one ovfrequenzen.yaml. Numbered zone
    names then show each zone's own DOK range (e.g. "-OV-FREQUENZEN B01-D05"), same
    convention as a country/prefix zone's own callsign-prefix range - stays the plain,
    unsuffixed "-OV-FREQUENZEN" (unchanged from before) whenever everything already fits in
    a single zone."""
    if not ov_zone or not ov_channel_list:
        return []
    base_name = OV_ZONE_NAME_MARKER + "OV-FREQUENZEN"
    if len(ov_channel_list) <= model.max_channels_per_zone:
        name = sanitize_channel_name(base_name, model.channel_name_allowed_chars, model.channel_name_max_length)
        return [GeneratedZone(name=name, channels=list(ov_channel_list))]
    chunks = _pack_channels_into_chunks(ov_channel_list, model, base_name)
    zones = []
    for chunk in chunks:
        first_prefix = _callsign_prefix(chunk[0].repeater.callsign)
        last_prefix = _callsign_prefix(chunk[-1].repeater.callsign)
        prefix_range = first_prefix if first_prefix == last_prefix else f"{first_prefix}-{last_prefix}"
        name = sanitize_channel_name(
            f"{base_name} {prefix_range}", model.channel_name_allowed_chars, model.channel_name_max_length
        )
        zones.append(GeneratedZone(name=name, channels=chunk))
    return zones
