#!/usr/bin/env python3
"""Generate every codeplug defined in cpgen-config.yaml.

For each codeplug (named "<callsign>-<device_id>", e.g. "DB9CR-HT1"), its individual
CSV/LST files are written unzipped into a same-named subdirectory of the current working
directory, and also packaged as a same-named ".zip" directly in the current working
directory.

If DARC-DOK.yaml (a DARC "Ortsverband" list) exists next to this file, every codeplug also
gets one channel per Ortsverband/band with a documented round-table frequency, named
"<DOK> <Kfz-Kennzeichen-or-Ortsverband>" - not behind any config flag, see
_load_ov_data()/ov_frequenzen.py. Each one's coordinates come straight from the file's own
Maidenhead locator field (no geocoding involved), so it automatically joins any configured
geo_zones entry its location falls within, same as a real repeater would. Every OTHER
Ortsverband in the file (the large majority, with no documented frequency yet) is still
resolved as an "OvSite" - used only as a Voronoi-tessellation site for a selected per-OV or
per-Distrikt zone (see codeplug._build_dok_voronoi_zones()/_build_dok_distrikt_zones()), never
to generate a channel of its own.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import io
import json
import pickle
import re
import shutil
import sys
import threading
import time
import traceback
import warnings
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from generation_progress import BUILD_PHASE, CONTACTS_PHASE, PDF_PHASE, ProgressSink, ZoneProgress

import anytone
import bandplan
import brandmeister
import cept_frequencies
import codeplug as codeplug_module
import codeplug_analysis
import codeplug_pdf
import config
import cpsprogrammer
import i18n
import qdmr
import geoapi_world
import hytera
import log_levels
import map_tiles
import manual_channels
import memory_store
import opengd77
import radiofoundry
import ov_frequenzen
import radioid
import radiohorizon_zones
import repeaterbook
import repeatermapde
import repeater_sources as repeater_source_registry
import repeaters
import source_cache
import tx_power
import vgc
from repeaters import normalize_country
from brandmeister import ascii_safe_name
from codeplug import (
    enabled_geo_zone_entries,
    is_fixed_station_entry,
    CALL_APRS_ZONE_NAME_MARKER,
    COUNTRY_ZONE_NAME_MARKER,
    LICENSE_FREE_ZONE_NAME_MARKER,
    BUSINESS_RADIO_ZONE_NAME_MARKER,
    SCAN_LIST_NAME_MARKER,
    GEO_ZONE_NAME_MARKER,
    HOTSPOT_ZONE_NAME_MARKER,
    OV_ZONE_NAME_MARKER,
    ROAMING_CLUSTER_ZONE_NAME_MARKER,
    Codeplug,
    CodeplugError,
    GeoZoneCapacityError,
    GeneratedChannel,
    GeneratedZone,
    is_roaming_channel,
    is_synthetic_aprs_channel,
    is_swl_callsign,
    model_has_dmr,
    sanitize_zone_name,
    _channel_name_builder,
    _filter_repeaters,
    dok_zone_cell_parts,
    dok_neighbor_degree,
    dok_zone_members,
    _dok_group_data,
    _dok_voronoi_zones_to_map_payload,
    _gps_roaming_zones_to_map_payload,
    _scan_lists_to_map_payload,
    _parse_geo_zone,
    repeater_supported_by_model,
    _repeaters_in_geo_zone,
)

# Maps Codeplug.manufacturer to the builder class that generates it.
BUILDERS = {
    "Anytone": anytone.Anytone, "OpenGD77": opengd77.OpenGD77, "Hytera": hytera.Hytera, "VGC": vgc.Vgc,
    "RadioFoundry": radiofoundry.RadioFoundry,
}

# Manufacturers whose ONLY output is cpsprogrammer.py's CSV set, rendered unprefixed by their own
# build_codeplug(): no bonus "cpsprogrammer/" copy, and no truncation safety net for an
# oversized zone (so _check_device_limits() checks each zone for them, like AnyTone).
CPSPROGRAMMER_ONLY_MANUFACTURERS = frozenset({"Hytera", "VGC"})

# Manufacturers that get no bonus "cpsprogrammer/" copy: the CPSProgrammer-only ones, and
# RadioFoundry, whose Codeplug Editor opens only its own qdmr YAML (see radiofoundry.py).
NO_CPSPROGRAMMER_COPY_MANUFACTURERS = CPSPROGRAMMER_ONLY_MANUFACTURERS | {"RadioFoundry"}

# Errors any builder can raise while resolving its config (unknown model/callsign/device_id).
BUILDER_ERRORS = (
    anytone.AnytoneError, opengd77.OpenGD77Error, hytera.HyteraError, vgc.VgcError,
    radiofoundry.RadioFoundryError,
)


class CodeplugLimitError(RuntimeError):
    """Raised by _check_device_limits() when a fully-built Codeplug genuinely exceeds one or
    more of its target device's hard capacity limits - refused deliberately (see main()'s own
    handling, which also reduces any stale previously-generated output for this codeplug down
    to just its generate.log - see _write_failure_log()) rather than silently writing a
    codeplug the target CPS software might reject outright, or - worse - import with channels
    silently missing or wrong. Carries every violation found at once (`violations`), not just
    the first, so one fix-and-retry cycle can address them all instead of discovering them one
    at a time."""

    def __init__(self, violations: list[str], usages: "list[codeplug_analysis.LimitUsage] | None" = None):
        self.violations = violations
        # The structured measurements behind the messages (codeplug_analysis.limit_usages()).
        self.usages = list(usages or [])
        super().__init__("\n".join(violations))


def _oversized_zone_advice(zone_name: str) -> str:
    """A fix suggestion for one oversized zone, tailored to its own kind - identified by its
    name's own marker prefix (see codeplug.py's *_ZONE_NAME_MARKER constants). A geo-zone or
    hotspot-zone can genuinely end up oversized in practice (neither is ever auto-split);
    an auto-generated country/prefix zone or the combined OV zone can only still be oversized
    in the one genuinely-unsplittable edge case each already warns about itself via
    codeplug._pack_channels_into_chunks() - a single repeater/DOK alone carries more channels
    (e.g. several modes/networks) than fit in one zone, which splitting by prefix can't help."""
    if zone_name.startswith(GEO_ZONE_NAME_MARKER):
        return (
            "shrink this geo-zone geographically (a smaller 'radius_km' or fewer 'points'), "
            "or split it into several smaller geo_zones entries."
        )
    if zone_name.startswith(HOTSPOT_ZONE_NAME_MARKER):
        return "list fewer callsigns in this hotspot_zones entry, or split it across several hotspot zones."
    if zone_name.startswith(LICENSE_FREE_ZONE_NAME_MARKER):
        return (
            "this license-free channel plan has more channels than one zone of this device holds "
            "(e.g. LPD433's 69) - switch that band off for this codeplug."
        )
    if zone_name.startswith(BUSINESS_RADIO_ZONE_NAME_MARKER):
        return "activate fewer business radio rows for this codeplug."
    if zone_name.startswith(COUNTRY_ZONE_NAME_MARKER):
        return (
            "a single repeater alone produces more channels here (e.g. several modes/networks) than fit "
            "in one zone - restrict this codeplug's modes/networks, or pick a device with a higher "
            "max_channels_per_zone."
        )
    if zone_name.startswith(OV_ZONE_NAME_MARKER):
        return (
            "a single Ortsverband entry alone produces more channels here (several bands) than fit in "
            "one zone - pick a device with a higher max_channels_per_zone."
        )
    return "reduce this zone's own channel count, or pick a device with a higher max_channels_per_zone."


def _zone_overview(codeplug) -> str:
    """Owner: a limit message names where it is too much - every zone with its channel
    count, in codeplug order."""
    zones = ", ".join(f"{zone.name!r} ({len(zone.channels)})" for zone in codeplug.zones)
    return f"    Zones (channels): {zones}"


def _channel_overview(codeplug) -> str:
    """Where the channels come from: per zone the channels first used by it (a channel in
    several zones counts once, for its first zone), plus channels in no zone at all."""
    counted: set[int] = set()
    parts = []
    for zone in codeplug.zones:
        new = {id(channel) for channel in zone.channels} - counted
        counted |= new
        if new:
            parts.append(f"{zone.name!r} +{len(new)}")
    unzoned = sum(1 for channel in codeplug.channels if id(channel) not in counted)
    if unzoned:
        parts.append(f"in no zone +{unzoned}")
    return f"    New channels per zone: {', '.join(parts)}"


def _check_device_limits(codeplug, model, label: str) -> None:
    """Raises CodeplugLimitError, with one specific, scenario-tailored message per violation
    found, if `codeplug` (fully built - channels/zones/roaming_channels/roaming_zones/
    resolved_talkgroups/resolved_contacts all populated, codeplug.files written by the
    manufacturer builder's own build_codeplug()) genuinely exceeds `model`'s own real hard
    capacity anywhere. Deliberately narrower than every warnings.warn() elsewhere in
    codeplug.py/anytone.py/opengd77.py - several of those cover an already-recovered/cosmetic
    situation that still produces a fully working codeplug (e.g.
    codeplug._pack_channels_into_chunks()'s own cap-escalation, still within
    model.max_channels_per_zone by construction) - that does not belong here. No builder
    cuts an oversized zone any more (OpenGD77 did, at CSV-write time, DECISIONS #641), so the
    per-zone check below applies to every manufacturer. What IS checked here is every situation where the device would end up holding more than
    it actually can, unrecovered:

    - total channels > model.max_channels (build_codeplug_channels() already cuts
      countries to fix this; this only still triggers if even zero countries doesn't fit, e.g. hotspot/geo_zones/OV channels alone already
      exceed the device).
    - total zones > model.max_zones.
    - any single zone's own channel count > model.max_channels_per_zone
      (geo-zones/hotspot zones are never auto-split, unlike country/prefix zones and an OV/
      Distrikt zone - see codeplug._pack_channels_into_chunks()/_zones_from_groups() - so
      this is where an oversized geo-zone/hotspot-zone actually surfaces; see
      _oversized_zone_advice()).
    - total resolved contacts+talkgroups (what DMRTalkGroups.CSV/Contacts.csv actually holds)
      > model.max_contacts (_resolve_talkgroups()'s own max_total already tries to avoid
      this first, by dropping BrandMeister's own global catalog fill-in down to just the
      pinned entries - this only still triggers if even those alone don't fit).
    - (AnyTone only, via getattr - OpenGD77/Hytera have no roaming-channel-dedup support)
      total roaming channels > model.max_roaming_channels, total roaming zones >
      model.max_roaming_zones, or any one roaming zone's own member count >
      model.max_roaming_channels_per_zone.
    - (Hytera only, via getattr) any one roaming-flagged zone's own BrandMeister DMR channel
      count > model.max_channels_per_roaming_zone - Hytera uses those normal member channels
      directly rather than AnyTone's deduplicated RoamingChannel mechanism.
    - (Hytera only, via getattr) len(codeplug.name) ("<callsign>-<device_id>") >
      model.radio_alias_max_length - CPS's own "Common > Setting > Radio Alias" field caps at
      16 characters same as Channel/Contact Alias (see HyteraModel.radio_alias_max_length's
      own docstring); a long enough device_id can push this past that unnoticed until a live
      CPS sync run.
    - (AnyTone/Hytera only, via getattr - OpenGD77 has no scan-list concept at all) any one
      scan list's own member count > model.max_scan_list_channels, or the total number of
      scan lists > model.max_scan_lists (both read from codeplug.built_scan_lists, set by
      anytone.build_scan_list_rows() for AnyTone or directly by hytera.Hytera.build_codeplug()
      for Hytera, which has no manufacturer-specific scan-list builder of its own - the real,
      final shape either way; empty and so a no-op here before that's run, e.g. for a
      still-generic Codeplug the GUI's own live preview never takes this far).
    """
    usages = codeplug_analysis.limit_usages(codeplug, model)
    violations = [
        _limit_violation_message(row, codeplug, model) for row in codeplug_analysis.violations(usages)
    ]

    if violations:
        raise CodeplugLimitError(violations, usages)


def _limit_violation_message(row: "codeplug_analysis.LimitUsage", codeplug, model) -> str:
    """The refusal text for one exceeded limit (codeplug_analysis.limit_usages() measures,
    this explains - the same wording as before the numbers became structured data)."""
    name, used, maximum, scope = model.name, row.used, row.maximum, row.scope
    if row.key == "channels":
        return (
            f"{name} supports at most {maximum} channels, but {used} "
            f"were generated. Affects: the whole codeplug. Fix: configure fewer 'countries:', filter "
            f"bands/modes/networks more tightly, or pick a device with a higher channel limit."
            f"\n{_channel_overview(codeplug)}"
        )
    if row.key == "zones":
        return (
            f"{name} supports at most {maximum} zones, but {used} were "
            f"generated. Affects: the whole codeplug. Fix: configure fewer geo_zones/hotspot_zones, or "
            f"raise 'max_channels_per_zone' (fewer, larger zones)."
            f"\n{_zone_overview(codeplug)}"
        )
    if row.key == "channels_per_zone":
        return (
            f"{name} allows at most {maximum} channels per zone, but zone "
            f"{scope!r} has {used}. Affects: zone {scope!r}. "
            f"Fix: {_oversized_zone_advice(scope)}"
        )
    if row.key == "contacts":
        return (
            f"{name} supports at most {maximum} contacts/talkgroups, but {used} were "
            f"generated (pinned 'talkgroups:' + 'contacts:' + BrandMeister's own global list + any "
            f"zone repeaters' static talkgroups read live). Affects: the whole codeplug. Fix: shrink 'talkgroups:'/"
            f"'contacts:', or disable 'read_static_talkgroups' on the geo_zones entries that set it / "
            f"'dok_read_static_talkgroups' for the DOK and Distrikt zones."
        )
    if row.key == "radio_alias":
        return (
            f"{name} supports at most {maximum} characters for the radio's own "
            f"Alias, but {scope!r} has {used}. Affects: the whole codeplug. "
            f"Fix: shorten 'device_id' (the radio Alias is '<callsign>-<device_id>')."
        )
    if row.key == "roaming_channels":
        return (
            f"{name} supports at most {maximum} roaming channels, but "
            f"{used} were generated. Affects: the whole codeplug. Fix: "
            f"configure fewer geo_zones with 'roaming_zone: true'/fewer 'roaming_clusters', or "
            f"shrink a geo-zone's own geographic size."
        )
    if row.key == "roaming_channels_per_zone":
        return (
            f"{name} allows at most {maximum} members per roaming "
            f"zone, but roaming zone {scope!r} has {used}. "
            f"Affects: roaming zone {scope!r}. Fix: shrink the underlying geo-zone "
            f"geographically (or split it into several smaller geo_zones, each with its own "
            f"'roaming_zone: true'), or - if this is a BrandMeister-cluster-sourced roaming "
            f"zone (name starts with '~') - deselect it, it currently has too many live members."
        )
    if row.key == "roaming_zones":
        return (
            f"{name} supports at most {maximum} roaming zones, but "
            f"{used} were generated. Affects: the whole codeplug. Fix: "
            f"configure fewer geo_zones with 'roaming_zone: true' and/or fewer 'roaming_clusters'."
        )
    if row.key == "gps_roaming_zones":
        # GPS Roaming (Optional Settings > GPS Ranging) - a separate, GPS-position-triggered
        # feature, unrelated to DMR frequency roaming - see codeplug._build_gps_roaming_zones().
        return (
            f"{name} supports at most {maximum} GPS roaming zones, but "
            f"{used} were generated (one per zone selected as a "
            f"GPS roaming zone). Affects: the whole codeplug. Fix: select fewer "
            f"'gps_roaming_zone_names'/'gps_roaming_dok_zones'/'gps_roaming_distrikt_zones'."
        )
    if row.key == "channels_per_roaming_zone":
        # Hytera roams over a roaming-flagged zone's own BrandMeister DMR member channels
        # (codeplug_analysis.hytera_roaming_members()), not AnyTone's deduplicated table.
        return (
            f"{name} allows at most {maximum} channels per roaming "
            f"zone, but zone {scope!r} has {used} BrandMeister DMR members. "
            f"Affects: zone {scope!r}. "
            f"Fix: {_oversized_zone_advice(scope)}"
        )
    if row.key == "scan_list_channels":
        return (
            f"{name} allows at most {maximum} channels per scan list, but "
            f"scan list {scope!r} has {used}. Affects: scan list "
            f"{scope!r}. Fix: this shouldn't normally happen for a "
            f"'scan_zone_names'/'scan_dok_zones'/'scan_distrikt_zones' selection (an oversized one "
            f"is truncated automatically, not rejected here) - shrink the underlying geo-zone "
            f"geographically instead, or check codeplug.GeneratedZone.scan_channels for why the "
            f"truncation didn't apply."
        )
    if row.key == "scan_lists":
        return (
            f"{name} supports at most {maximum} scan lists, but "
            f"{used} were generated. Affects: the whole codeplug. Fix: "
            f"select fewer zones in 'scan_zone_names'/'scan_dok_zones'/'scan_distrikt_zones' "
            f"('Scanlist aktivieren' in config_gui.py)."
        )
    return f"{name}: limit {row.key} exceeded ({used} > {maximum}) for {scope or 'the whole codeplug'}."


# Written next to a codeplug's own CSV/LST files (and included in its zip) on every run,
# holding everything printed/warned while generating that one codeplug - see main()'s own
# per-codeplug capture and config_gui.py's CodeplugViewerDialog, which shows it as that
# codeplug's own first file tab (and, on a failed run, the ONLY file in a red tab - see
# _write_failure_log() below).
LOG_FILENAME = "generate.log"
# Prepended (by _write_failure_log() below) to the one line/block that actually made a
# codeplug fail to generate, appended at the very end of its own generate.log - a fixed,
# code-controlled sentinel (never produced by any print()/warnings.warn() call, so it can
# never collide with real log content) that config_gui.py's own _load_log_into_view() looks
# for verbatim to know exactly what to color red, instead of trying to guess "which line is
# the fatal one" from the free-text log alone (confirmed live: guessing either colored
# harmless routine progress lines red, or missed the real error entirely).
FATAL_ERROR_MARKER = "=== ERROR (prevents codeplug generation) ==="
# The German marker logs written before the logs became English (DECISIONS #484) carry.
LEGACY_FATAL_ERROR_MARKERS = ("=== FEHLER (verhindert Codeplug-Erzeugung) ===",)
# Stored with the generated CSV/LST files and their zip so the viewer can show capacity
# figures from this exact completed run, without a second live repeater/talkgroup fetch.
VIEW_SNAPSHOT_FILENAME = "view-snapshot.json"
# What changed since the previous generation of the same codeplug (channels, zones) - T2 of
# the assistant plan, so a changed live source never goes unnoticed. Written only when a
# previous snapshot existed.
GENERATION_DIFF_FILENAME = "generation-diff.json"

# sys._MEIPASS (set only by a PyInstaller-frozen build) is where --add-data bundles
# assets/icon.png at the bundle root; in a normal source checkout this module lives in
# python/, so the fallback goes up to the repo root - same pattern config_gui.py's own
# APP_ICON_PATH already uses, duplicated here (rather than imported from config_gui) so a
# plain CLI run never has to import PySide6 just to find the app icon.
_APP_ICON_PATH = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent) / "assets" / "icon.png"


def pdf_documentation_filename(name: str) -> str:
    """The PDF documentation's own filename for a codeplug named `name` (e.g.
    "DB9CR-HT1-Dokumentation.pdf") - shared by main() (which now always generates it) and
    config_gui.py (whose Actions-tab/viewer button just displays that same already-generated
    file), so the two can never disagree on where to look for it."""
    return f"{codeplug_module.output_folder_name(name)}-Dokumentation.pdf"


def config_file_sha256(path: Path) -> str:
    """Identify the exact saved configuration used by a generation run."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def channel_repeater_ref(channel) -> list[Any] | None:
    """[callsign, RX MHz, country] of the repeater behind `channel` - what the GUI needs to
    find that repeater in the source comparison (map click, channel-table context menu:
    "Alle Quellen / Daten korrigieren"). None for a channel without a callsign."""
    repeater = channel.repeater
    if not repeater.callsign:
        return None
    return [repeater.callsign, round(repeater.rx_frequency, 6), repeater.country or ""]


def map_channel_markers(codeplug) -> list[list[Any]]:
    """The map's marker entries for every located channel - shared by the snapshot below
    and the GUI's live preview (CodeplugChannelsWorker), so both draw and link the same
    data: [name, lat, lon, mode, network, callsign, frequency text, location estimated,
    channel_repeater_ref()]."""
    return [
        [
            channel.name, channel.repeater.latitude, channel.repeater.longitude,
            channel.mode, channel.network, channel.repeater.callsign,
            f"{channel.repeater.rx_frequency:.5f} / {channel.repeater.tx_frequency:.5f} MHz",
            channel.repeater.location_estimated,
            channel_repeater_ref(channel),
        ]
        for channel in codeplug.channels
        if channel.repeater.latitude is not None and channel.repeater.longitude is not None
    ]


def map_zone_details(codeplug) -> dict[str, Any]:
    """Per-zone channel lists and their sources for the map panel, shared by the live preview
    (config_gui.CodeplugChannelsWorker) and the saved view snapshot.

    "zone_channels": every generated zone, in codeplug order, as {"name", "channels"}; a
    channel row is [name, "RX / TX MHz", mode, callsign, has position]. An alphabetical
    country zone also names its "country" (one zone never mixes countries).
    "missing_geo_by_zone": {zone name: [channel names]} of repeater channels with no position
    (data gaps). Simplex channels never have one: license-free ("_") and calling/CALL-APRS
    (".") zones are skipped, and so is any simplex channel (rx == tx) in other zones."""
    zone_channels = []
    missing_geo_by_zone: dict[str, list[str]] = {}
    for zone in codeplug.zones:
        rows = [
            [
                channel.name,
                f"{channel.repeater.rx_frequency:.5f} / {channel.repeater.tx_frequency:.5f} MHz",
                channel.mode, channel.repeater.callsign or "",
                channel.repeater.latitude is not None and channel.repeater.longitude is not None,
            ]
            for channel in zone.channels
        ]
        entry: dict[str, Any] = {"name": zone.name, "channels": rows}
        if zone.name.startswith(COUNTRY_ZONE_NAME_MARKER) and zone.channels:
            entry["country"] = normalize_country(zone.channels[0].repeater.country or "")
        if zone.dropped_channels:
            entry["dropped"] = list(zone.dropped_channels)
        if zone.scan_dropped_channels:
            entry["scan_dropped"] = list(zone.scan_dropped_channels)
        if zone.roaming_dropped_channels:
            entry["roaming_dropped"] = list(zone.roaming_dropped_channels)
        note = (getattr(codeplug, "coverage_notes", None) or {}).get(zone.content_key or "")
        if note and not getattr(zone, "calls_part", False):
            entry["coverage_note"] = note
        zone_channels.append(entry)
        if zone.name.lstrip(SCAN_LIST_NAME_MARKER).startswith(
            (LICENSE_FREE_ZONE_NAME_MARKER, CALL_APRS_ZONE_NAME_MARKER)
        ):
            continue
        # A simplex channel (calling/OV round-table frequency, rx == tx) has no location by
        # nature either - only a repeater without coordinates is a gap.
        missing = sorted(
            channel.name for channel, row in zip(zone.channels, rows)
            if not row[4] and channel.repeater.rx_frequency != channel.repeater.tx_frequency
        )
        if missing:
            missing_geo_by_zone[zone.name] = missing
    return {
        "zone_channels": zone_channels, "missing_geo_by_zone": missing_geo_by_zone,
        # Sources behind these channels - named under the map (repeater_sources.used_attributions()).
        "source_keys": sorted(repeater_source_registry.used_source_keys(codeplug.channels)),
    }


def _build_view_snapshot(codeplug, model, source_config_sha256: str | None = None) -> dict:
    """Return the completed-run capacity and map data the GUI can display without rebuilding.

    This deliberately runs only after the manufacturer builder: `built_scan_lists` has the
    real post-country-split shape there, whereas the editor preview can only estimate it.
    Keeping the snapshot beside the generated files also makes the viewer describe the
    output on disk, even if caches or the saved config have changed since generation.
    """
    zone_sizes = [len(zone.channels) for zone in codeplug.zones]
    largest_zone = max(codeplug.zones, key=lambda zone: len(zone.channels), default=None)
    # Hytera has no AnyTone-style deduplicated RoamingChannel/RoamingZone.CSV table at all
    # (see hytera.py's own module docstring - codeplug.roaming_zones/its own channel_indexes
    # are populated by the shared, manufacturer-agnostic generate_zones() core regardless,
    # but Hytera's REAL RoamList.csv output never reads them), so codeplug.roaming_zones'
    # own channel_indexes count would silently show AnyTone's deduplicated-by-frequency
    # count here, not Hytera's real per-Roam-List member count - counted directly from
    # codeplug.zones instead, same rule cpsprogrammer.build_roam_rows_from_zones()'s own
    # fallback branch and cpgen._check_device_limits()'s own Hytera-only per-zone check use.
    if codeplug.manufacturer == "Hytera":
        hytera_roaming_zones = [zone for zone in codeplug.zones if zone.roaming_zone]

        def _hytera_roaming_member_count(zone) -> int:
            source = zone.roaming_channels if zone.roaming_channels is not None else [
                c for c in zone.channels if is_roaming_channel(c)
            ]
            return len(source)

        largest_roaming_zone = max(hytera_roaming_zones, key=_hytera_roaming_member_count, default=None)
        roaming_zones_count = len(hytera_roaming_zones)
        roaming_zone_channel_max = (
            _hytera_roaming_member_count(largest_roaming_zone) if largest_roaming_zone is not None else 0
        )
        roaming_zone_list = codeplug_analysis.named_sizes(hytera_roaming_zones, _hytera_roaming_member_count)
    else:
        largest_roaming_zone = max(
            codeplug.roaming_zones, key=lambda zone: len(zone.channel_indexes), default=None
        )
        roaming_zones_count = len(codeplug.roaming_zones)
        roaming_zone_channel_max = len(largest_roaming_zone.channel_indexes) if largest_roaming_zone else 0
        roaming_zone_list = codeplug_analysis.named_sizes(
            codeplug.roaming_zones, lambda zone: len(zone.channel_indexes))
    scan_list_sizes = [len(scan_list.channels) for scan_list in codeplug.built_scan_lists]
    adjustments_by_name = {adjustment.name: adjustment for adjustment in codeplug.geo_zone_adjustments}
    map_zones = []
    for entry in enabled_geo_zone_entries(codeplug.zone_filters):
        name = str(entry.get("name", ""))
        adjustment = adjustments_by_name.get(name)
        if adjustment is not None and adjustment.sub_zones:
            map_zones.extend({
                "name": spec.name,
                "mode": spec.mode,
                "radius_km": float(spec.radius_km or 0),
                "points": list(spec.points),
                "color_key": spec.name,
                "note": adjustment.message,
                "is_scan_list": codeplug.geo_zone_scan_lists.get(spec.name, False),
            } for spec in adjustment.sub_zones)
            continue
        map_zones.append({
            "name": name,
            "mode": str(entry.get("mode", "area")),
            "radius_km": float(entry.get("radius_km", 0) or 0),
            "points": list(entry.get("points") or []),
            "color_key": name,
            "is_scan_list": codeplug.geo_zone_scan_lists.get(name, False),
        })
    for name, points in codeplug.roaming_zone_points.items():
        map_zones.append({
            "name": name, "mode": "area", "radius_km": 5.0, "points": list(points),
            "color_key": name, "is_roaming": True,
        })
    # OV-Voronoi/Distrikt zones were missing from every saved snapshot entirely until now -
    # config_gui.py's own live "🛰️ Kanäle berechnen" map preview (CodeplugChannelsWorker)
    # always included them, but the "Codeplugs anzeigen" viewer's own "Karte" tab reads only
    # this snapshot (see its own docstring - never a second live rebuild), so it silently
    # never drew an OV/Distrikt zone shape at all. Same payload shape/semantics as
    # CodeplugChannelsWorker.run()'s own two calls - _dok_voronoi_zones_to_map_payload() lives
    # in codeplug.py specifically so this module can reuse it too, see its own docstring.
    map_zones.extend(_dok_voronoi_zones_to_map_payload(
        codeplug.dok_voronoi_zone_points, codeplug.dok_voronoi_zone_cells,
        codeplug.dok_voronoi_zone_label_points,
    ))
    map_zones.extend(_dok_voronoi_zones_to_map_payload(
        codeplug.dok_distrikt_zone_points, codeplug.dok_distrikt_zone_cells,
        codeplug.dok_distrikt_zone_label_points,
        flag="is_dok_distrikt", color_prefix="dok_distrikt", note="Distrikt-Voronoi-Zone",
    ))
    # GPS-Roaming zones (AnyTone's own "GPS Ranging" feature) - same reasoning as the
    # OV/Distrikt zones just above: missing from every saved snapshot until now, only ever
    # drawn by config_gui.py's own live "🛰️ Kanäle berechnen" map preview.
    map_zones.extend(_gps_roaming_zones_to_map_payload(codeplug.gps_roaming_zones))
    map_zones.extend(_scan_lists_to_map_payload(codeplug.zones))
    # Roaming zones/lists and scan lists no longer get their own dedicated PDF map+table
    # pages (see codeplug_pdf.py) - instead, each one's member channels are marked, by name,
    # right in whichever regular zone table they already appear in. Built here, by channel
    # IDENTITY (not name - a channel can be duplicated per scan list/roaming list, see
    # Codeplug.duplicate_multi_scan_list_channels()/duplicate_multi_roaming_zone_channels(),
    # so only the exact object actually IN that list/zone should be marked, never every
    # same-named channel elsewhere), so channel_row() below can look up and attach the
    # membership names of whichever exact channel object it's rendering.
    scan_list_names_by_channel_id: dict[int, list[str]] = {}
    for scan in codeplug.built_scan_lists:
        label = scan.scan_list_name or scan.name
        for channel in scan.channels:
            scan_list_names_by_channel_id.setdefault(id(channel), []).append(label)

    roaming_list_names_by_channel_id: dict[int, list[str]] = {}
    if codeplug.manufacturer == "Hytera":
        for zone in codeplug.zones:
            if not zone.roaming_zone:
                continue
            members = zone.roaming_channels if zone.roaming_channels is not None else [
                channel for channel in zone.channels if is_roaming_channel(channel)
            ]
            label = zone.roaming_list_name or zone.name
            for channel in members:
                roaming_list_names_by_channel_id.setdefault(id(channel), []).append(label)
    else:
        def roaming_member_channels(roaming) -> list:
            members = []
            for index in roaming.channel_indexes:
                source = codeplug.roaming_channels[index]
                match = next((
                    channel for channel in codeplug.channels
                    if channel.mode == "DMR"
                    and channel.repeater.rx_frequency == source.rx_frequency
                    and channel.repeater.tx_frequency == source.tx_frequency
                    and channel.repeater.color_code == source.color_code
                ), None)
                if match is not None:
                    members.append(match)
            return members

        for roaming in codeplug.roaming_zones:
            for channel in roaming_member_channels(roaming):
                roaming_list_names_by_channel_id.setdefault(id(channel), []).append(roaming.name)

    def channel_row(channel) -> dict:
        repeater = channel.repeater
        return {
            "name": channel.name,
            "callsign": repeater.callsign,
            "rx_frequency": repeater.rx_frequency,
            "tx_frequency": repeater.tx_frequency,
            "color_code": repeater.color_code,
            "ctcss_uplink": repeater.ctcss_uplink,
            "ctcss_downlink": repeater.ctcss_downlink,
            "mode": channel.mode,
            "network": channel.network,
            "country": repeater.country,
            "latitude": repeater.latitude,
            "longitude": repeater.longitude,
            "location_estimated": repeater.location_estimated,
            "roaming_lists": roaming_list_names_by_channel_id.get(id(channel), []),
            "scan_lists": scan_list_names_by_channel_id.get(id(channel), []),
            # A band-plan APRS channel on a radio without FM APRS: the PDF notes it is only
            # for listening (DECISIONS #601).
            "aprs_listen_only": not getattr(model, "analog_aprs", True) and is_synthetic_aprs_channel(channel),
            "dcs_uplink": repeater.dcs_uplink,
            "dcs_downlink": repeater.dcs_downlink,
            # The PDF's business radio section: receive only, or transmitting allowed.
            "business_radio": channel.business_radio,
            "listen_only": channel.listen_only,
        }

    def group_row(name: str, kind: str, channels) -> dict:
        return {"name": name, "kind": kind, "channels": [channel_row(channel) for channel in channels]}

    zone_groups = []
    map_groups = []
    for zone in codeplug.zones:
        kind = "Zone"
        if zone.name in codeplug.dok_voronoi_zone_points:
            kind = "DOK-Zone"
        elif zone.name in codeplug.dok_distrikt_zone_points:
            kind = "Distrikt-Zone"
        elif GEO_ZONE_NAME_MARKER in zone.name:
            kind = "Geo-Zone"
        elif zone.channels and all(channel.business_radio for channel in zone.channels):
            kind = "Betriebsfunk"
        group = group_row(zone.name, kind, zone.channels)
        zone_groups.append(group)
        if kind not in ("Zone", "Betriebsfunk"):  # business radio: a page of its own, no map
            map_groups.append(group)
    all_channel_rows = [channel_row(channel) for channel in codeplug.channels]
    return {
        "schema_version": 6,
        "source_config_sha256": source_config_sha256,
        "identity": {
            "radio_id": str(codeplug.dmr_id),
            "radio_alias": codeplug.name,
            "callsign": codeplug.callsign,
        },
        "stats": {
            "channels": len(codeplug.channels),
            "max_channels": model.max_channels,
            "zones": len(codeplug.zones),
            "max_zones": model.max_zones,
            "zone_channel_min": min(zone_sizes) if zone_sizes else 0,
            "zone_channel_max": max(zone_sizes) if zone_sizes else 0,
            "zone_channel_max_name": largest_zone.name if largest_zone is not None else "",
            "zone_channel_avg": (sum(zone_sizes) / len(zone_sizes)) if zone_sizes else 0.0,
            "max_channels_per_zone": model.max_channels_per_zone,
            "contacts": len(codeplug.resolved_talkgroups) + len(codeplug.resolved_contacts),
            "max_contacts": getattr(model, "max_contacts", None),
            "roaming_channels": len(codeplug.roaming_channels),
            "max_roaming_channels": getattr(model, "max_roaming_channels", None),
            "roaming_zones": roaming_zones_count,
            "max_roaming_zones": getattr(model, "max_roaming_zones", None),
            "roaming_zone_channel_max": roaming_zone_channel_max,
            "roaming_zone_channel_max_name": largest_roaming_zone.name if largest_roaming_zone else "",
            # Hytera's own real per-Roam-List member cap is named max_channels_per_roaming_zone
            # (word order swapped from AnyTone's max_roaming_channels_per_zone - a real
            # attribute-name mismatch, confirmed live: this column silently showed "-" for
            # every Hytera codeplug, looking up a name that only ever exists on AnyToneModel)
            # - checked second, same fallback order _build_geo_zones()'s own
            # max_roaming_per_zone lookup already uses.
            "max_roaming_channels_per_zone": (
                getattr(model, "max_roaming_channels_per_zone", None)
                or getattr(model, "max_channels_per_roaming_zone", None)
            ),
            "scan_lists": len(scan_list_sizes),
            "max_scan_lists": getattr(model, "max_scan_lists", None),
            "scan_list_channel_max": max(scan_list_sizes) if scan_list_sizes else 0,
            "max_scan_list_channels": getattr(model, "max_scan_list_channels", None),
            "zone_list": codeplug_analysis.named_sizes(codeplug.zones, lambda zone: len(zone.channels)),
            **codeplug_analysis.capacity_country_stats(codeplug),
            "roaming_zone_list": roaming_zone_list,
            "scan_list_list": codeplug_analysis.named_sizes(
                codeplug.built_scan_lists, lambda zone: len(zone.channels)),
        },
        # Every repeater behind a channel (callsign, RX MHz, country) - the viewer's
        # Actions-tab conflict list restricts the source comparison to exactly these.
        "repeaters": sorted({
            (channel.repeater.callsign, round(channel.repeater.rx_frequency, 6), channel.repeater.country or "")
            for channel in codeplug.channels if channel.repeater.callsign
        }),
        "zone_repeaters": codeplug_analysis.zone_repeater_counts(codeplug, model),
        # {channel name: [[source label, url], ...]} - the CSV tabs' "Quellen" column.
        "channel_sources": {
            channel.name: [list(link) for link in links]
            for channel in codeplug.channels
            if (links := repeater_source_registry.record_links(channel.repeater))
        },
        # {channel name: channel_repeater_ref()} - the CSV tabs' "Alle Quellen" context menu.
        "channel_repeaters": {
            channel.name: ref for channel in codeplug.channels if (ref := channel_repeater_ref(channel))
        },
        "map": {
            "channels": map_channel_markers(codeplug),
            **map_zone_details(codeplug),
            "geo_zone_channel_names": [
                channel.name for zone in codeplug.zones
                if GEO_ZONE_NAME_MARKER in zone.name for channel in zone.channels
            ],
            "zones": map_zones,
            "alphabetical_zone_names": sorted(
                zone.name for zone in codeplug.zones if zone.name.startswith(COUNTRY_ZONE_NAME_MARKER)
            ),
            "geo_zone_channel_map": codeplug.geo_zone_channels,
        },
        "documentation": {
            "channels": all_channel_rows,
            # (attribution, url) of every source behind these channels - printed in the PDF.
            "source_attributions": repeater_source_registry.used_attributions(
                repeater_source_registry.used_source_keys(codeplug.channels)
            ),
            "map_groups": map_groups,
            "all_groups": zone_groups,
            "unmapped_channels": [
                row for row in all_channel_rows
                if row["latitude"] is None or row["longitude"] is None
            ],
        },
    }


class _TeeStream:
    """A minimal write()-only file-like object that forwards every write() to `original`
    (so a CLI run still shows output live, exactly as before) while also collecting it in
    `buffer` - used to capture just one codeplug's own share of main()'s output into its own
    generate.log, without changing how stdout/stderr behave for anyone watching the process
    directly (unlike config_gui.py's _StreamEmitter, which fully replaces sys.stdout/stderr
    with a Qt signal instead of also writing through)."""

    def __init__(self, original, buffer: io.StringIO) -> None:
        self.original = original
        self.buffer = buffer

    def write(self, text: str) -> None:
        self.original.write(text)
        self.buffer.write(text)

    def flush(self) -> None:
        self.original.flush()


# \w is Unicode: umlauts and other letters are allowed (owner: "db9cr-Funkgerät-2" was
# refused); path separators, drive colons and the like still are not.
_SAFE_OUTPUT_NAME = re.compile(r"[\w+\-][\w .+\-]*")


def is_safe_output_name(name: str) -> bool:
    """`name` (callsign-device_id) as a plain child folder/zip name of output_dir: no path
    separator, drive, ".." or leading dot - it comes from a config file someone may have
    shared (DECISIONS #518)."""
    return bool(_SAFE_OUTPUT_NAME.fullmatch(name)) and ".." not in name and not name.endswith((" ", "."))


def _read_previous_snapshot(files_dir: Path) -> dict[str, Any] | None:
    """The view snapshot an earlier run left in files_dir (successful or refused), for the
    generation diff; None when absent or unreadable - a diff is a convenience, never fatal."""
    try:
        data = json.loads((files_dir / VIEW_SNAPSHOT_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_failure_log(
    base_dir: Path, name: str, log_text: str, snapshot: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> None:
    """This codeplug failed to generate this run - keep its files directory (never
    rmtree() the whole thing) but reduce it to just generate.log (plus, if available,
    view-snapshot.json - see below), deleting any stale CSV/LST/etc. files an earlier
    successful run left behind there so nothing outdated looks like a valid result. Also
    (re)writes this codeplug's own zip to match, so config_gui.py's CodeplugViewerDialog
    always has a consistent zip/directory pair to point at, whether this run succeeded or
    not - and can tell the two cases apart (a files_dir with no CSVs means this run failed,
    shown as a red tab there).

    `snapshot` (default None): main()'s own already-built `_build_view_snapshot(codeplug,
    model)`, when the failure happened AFTER build_codeplug() had already populated
    codeplug.zones/.channels/.device_type (currently only true for a CodeplugLimitError -
    device limits exceeded) - written alongside generate.log as view-snapshot.json so
    config_gui.py's CodeplugStatusBar can still show real statistics for this codeplug
    despite the run being refused, explicitly requested rather than leaving every failed
    codeplug with no statistics at all regardless of how much of it was actually built. None
    (the case for a failure earlier than that, e.g. generate_zones() itself raising
    CodeplugError - there is no populated codeplug to compute statistics from at all yet)
    leaves any STALE view-snapshot.json from an earlier successful run for this same
    codeplug name deleted too, same as every other non-log file here - a stale snapshot from
    a completely different past run would otherwise look like today's result.

    `error_message` (default None): the exact text of whichever print() actually made this
    codeplug fail (every caller of this function passes its own - see main()'s own call
    sites) - appended to `log_text` after FATAL_ERROR_MARKER so config_gui.py's own
    _load_log_into_view() can find and highlight exactly that, instead of guessing which
    part of the free-text log is the real failure. None only for a caller that genuinely has
    no single message to point to (there is currently none - every real failure path has one)."""
    name = codeplug_module.output_folder_name(name)
    files_dir = base_dir / name
    if not is_safe_output_name(name) or files_dir.resolve().parent != base_dir.resolve():
        raise ValueError(f"refusing to clean {files_dir}: not a direct child of {base_dir}")
    files_dir.mkdir(parents=True, exist_ok=True)
    for existing in files_dir.iterdir():
        if existing.name == LOG_FILENAME:
            continue
        if existing.is_dir():
            # e.g. the "cpsprogrammer/" subdirectory (see cpsprogrammer.build_files()) - an
            # earlier successful run's own files, wholesale-removed same as any stale
            # top-level file, since nothing in there is ever hand-edited by a user.
            shutil.rmtree(existing)
        else:
            existing.unlink()
    if error_message:
        separator = "" if log_text.endswith("\n") or not log_text else "\n"
        log_text = f"{log_text}{separator}{FATAL_ERROR_MARKER}\n{error_message}\n"
    (files_dir / LOG_FILENAME).write_text(log_text, encoding="utf-8")
    snapshot_text = json.dumps(snapshot, ensure_ascii=False, indent=2) if snapshot is not None else None
    if snapshot_text is not None:
        (files_dir / VIEW_SNAPSHOT_FILENAME).write_text(snapshot_text, encoding="utf-8")
    zip_path = base_dir / f"{name}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zip_file:
        zip_file.writestr(LOG_FILENAME, log_text)
        if snapshot_text is not None:
            zip_file.writestr(VIEW_SNAPSHOT_FILENAME, snapshot_text)


def _resolve_contacts(entries, radioid_client: "radioid.Radioid", label: str) -> list[tuple[str, int]]:
    """Resolve raw "contacts:" entries (plain callsign strings, or {"dmr_id"/"callsign",
    "name"} dicts) into (name, dmr_id) pairs, in order. An entry that can't be resolved
    (unknown callsign, missing required key) is skipped with a warning, not fatal.

    A callsign-based entry (no explicit "dmr_id") expands to one pair per DMR ID
    radioid.net has registered for it - a callsign can have more than one. With more
    than one ID, each pair's name gets that ID appended for disambiguation (e.g.
    "DB9CR-2621823"), same as RadioIDList.CSV's own multi-ID naming in anytone.py; with
    exactly one ID the plain name is kept as-is."""
    resolved = []
    for entry in entries:
        if isinstance(entry, str):
            callsign, explicit_name, explicit_id = entry, None, None
        elif isinstance(entry, dict):
            callsign = entry.get("callsign")
            explicit_name = entry.get("name")
            explicit_id = entry.get("dmr_id")
        else:
            print(f"[{label}] invalid contacts entry {entry!r}, skipping.", file=sys.stderr)
            continue

        if explicit_id is not None:
            if not explicit_name:
                print(f"[{label}] contacts entry {entry!r} has 'dmr_id' but no 'name', skipping.", file=sys.stderr)
                continue
            resolved.append((ascii_safe_name(str(explicit_name), str(explicit_id)), int(explicit_id)))
            continue

        if not callsign:
            print(f"[{label}] invalid contacts entry {entry!r}, skipping.", file=sys.stderr)
            continue
        ids = radioid_client.get_dmr_ids(callsign)
        if not ids:
            print(f"[{label}] no DMR ID found for contact callsign {callsign!r}, skipping.", file=sys.stderr)
            continue
        callsign_upper = callsign.strip().upper()
        base_name = ascii_safe_name(explicit_name, callsign_upper) if explicit_name else callsign_upper
        multiple = len(ids) > 1
        resolved.extend((f"{base_name}-{dmr_id}" if multiple else base_name, dmr_id) for dmr_id in ids)
    return resolved


def _add_service_contacts(codeplug, model) -> None:
    """BrandMeister's service IDs (brandmeister.SERVICE_CONTACTS) as contacts - not for an FM
    device or an SWL profile, which cannot transmit DMR; an ID already configured keeps its
    configured name."""
    if not model_has_dmr(model) or is_swl_callsign(codeplug.callsign):
        return
    existing = {dmr_id for _name, dmr_id in codeplug.resolved_contacts}
    codeplug.resolved_contacts[:0] = [
        (name, dmr_id) for name, dmr_id in brandmeister.SERVICE_CONTACTS if dmr_id not in existing
    ]


def _resolve_own_dmr_ids(radioid_client: "radioid.Radioid", callsign: str) -> list[int]:
    """The operator's own registered DMR IDs from radioid.net - skipped entirely (no
    network call at all) for an SWL/blank callsign (codeplug.is_swl_callsign()), since
    that's never a real, registered callsign to begin with; querying radioid.net for it
    would just waste a request on a guaranteed-empty result."""
    if is_swl_callsign(callsign):
        return []
    return radioid_client.get_dmr_ids(callsign)


def _resolve_own_nxdn_ids(radioid_client: "radioid.Radioid", callsign: str) -> list[int]:
    """Every NXDN ID radioid.net has for `callsign`, ascending; none for an SWL profile."""
    if is_swl_callsign(callsign):
        return []
    return radioid_client.get_nxdn_ids(callsign)


def default_brandmeister_aprs_talkgroup(callsign: str, repeaters) -> int | None:
    """BrandMeister's APRS gateway of the callsign's country: the private call MCC + "999"
    (262999 Germany, 234999 UK - <https://wiki.brandmeister.network/index.php/APRS>). The
    MCC comes from country_mccs(), not from the operator's id: German personal ids start 262,
    263 or 264, only 262 is the MCC. None when the country is unknown or no repeater of it is
    in the codeplug."""
    import bandplan

    mcc = country_mccs(repeaters).get(bandplan.country_for_callsign(callsign) or "")
    return None if mcc is None else int(mcc) * 1000 + 999


def country_mccs(repeaters) -> dict[str, str]:
    """Country -> MCC ("262"), the country with the most repeaters first, read from the
    repeaters' own 6-digit DMR ids (MCC + 3, brandmeister.is_repeater_device_id())."""
    from collections import Counter

    prefixes: dict[str, Counter[str]] = {}
    for repeater in repeaters:
        for key in ("brandmeister", "radioid"):
            device_id = str(repeater.sources.get(key) or "")
            if repeater.country and device_id.isdigit() and len(device_id) == 6:
                prefixes.setdefault(repeater.country, Counter())[device_id[:3]] += 1
                break
    ordered = sorted(prefixes.items(), key=lambda item: (-item[1].total(), item[0]))
    return {country: counts.most_common(1)[0][0] for country, counts in ordered}


def talkgroup_mccs(codeplug) -> list[str]:
    """MCCs whose talkgroups matter most to this codeplug: the callsign's country, then the
    countries of its repeaters by their number - for _resolve_talkgroups(catalog_mccs=...)."""
    import bandplan

    mccs = country_mccs({id(c.repeater): c.repeater for c in codeplug.channels}.values())
    home = mccs.get(bandplan.country_for_callsign(codeplug.callsign or "") or "")
    return list(dict.fromkeys(([home] if home else []) + list(mccs.values())))


def _apply_default_aprs_talkgroup(codeplug, label: str) -> None:
    """Owner: "Die APRS-Talkgroup möglichst automatisch bestimmen anhand des Landes des
    Callsigns" - without a configured BrandMeister APRS talkgroup the radio kept its
    firmware default (RadioFoundry 310999, USA) or got no DMR APRS at all. A configured one
    always wins."""
    if "BrandMeister" in codeplug.aprs_network_talkgroups or is_swl_callsign(codeplug.callsign):
        return
    talkgroup = default_brandmeister_aprs_talkgroup(
        codeplug.callsign, {id(c.repeater): c.repeater for c in codeplug.channels}.values()
    )
    if talkgroup is None:
        return
    codeplug.aprs_network_talkgroups = {**codeplug.aprs_network_talkgroups, "BrandMeister": talkgroup}
    print(f"[{label}] BrandMeister APRS talkgroup {talkgroup} (from the callsign's country).")


def _apply_dmr_id_policy(codeplug, label: str) -> None:
    """Resolve the operator's own DMR-ID situation into codeplug.dmr_id, and, for the two
    special cases below, mark some or all of codeplug.channels listen-only in place (safe
    to do here because every zone/roaming-channel/scan-list built from `codeplug.channels`
    references the same GeneratedChannel objects, not copies - see codeplug.py's own
    generate_zones()).

    - callsign is "SWL" (case-insensitive) or blank (codeplug.is_swl_callsign()): not a
      real, licensed callsign - radioid.net was never even queried for it (see
      _resolve_own_dmr_ids(), called before this). dmr_id is forced to "0" and EVERY
      channel becomes listen-only (AnyTone "PTT Prohibit"/OpenGD77 "Rx Only") - an SWL
      operator has no transmitter at all. Silent: this is the whole point of an SWL
      profile, not a problem to report. codeplug.roaming_channels/roaming_zones (device-wide
      RoamingChannel.CSV/RoamingZone.CSV, built by _build_roaming() from each roaming-flagged
      geo-zone's own member repeaters, not from codeplug.channels - marking channels
      listen-only above doesn't touch them) are also force-cleared to empty here, since
      roaming is a transmit feature an SWL operator could never use either.
    - a real callsign with no DMR ID registered at radioid.net AND no 'dmr_id:' override
      configured (codeplug.available_dmr_ids empty, codeplug.dmr_id unset): dmr_id is set
      to "0" too, but only DMR-mode channels become listen-only - analog/FM channels are
      unaffected, since a missing DMR ID doesn't stop analog transmission. A message is
      printed (not raised - recoverable, and expected for someone who hasn't registered
      yet, not a device-capacity problem) so the operator notices before assuming their
      DMR channels would actually transmit.

    Must run after codeplug.available_dmr_ids is resolved AND codeplug.channels already
    exists - called from both main() and config_gui.py's CodeplugChannelsWorker at the
    point where both are true for each (the two resolve available_dmr_ids at different
    points in their own pipelines relative to channel generation - see DECISIONS.md)."""
    if is_swl_callsign(codeplug.callsign):
        codeplug.dmr_id = "0"
        for channel in codeplug.channels:
            channel.listen_only = True
        codeplug.roaming_channels = []
        codeplug.roaming_zones = []
        codeplug.roaming_zone_points = {}
        return
    if not codeplug.dmr_id and codeplug.available_dmr_ids:
        codeplug.dmr_id = str(min(codeplug.available_dmr_ids))
        return
    if not codeplug.available_dmr_ids and not codeplug.dmr_id:
        print(
            f"[{label}] No DMR ID found at radioid.net for callsign {codeplug.callsign!r} - "
            f"DMR ID set to 0, DMR channels become listen-only (PTT Prohibit/Rx Only). Register "
            f"at https://radioid.net/register, or set 'dmr_id' in the configuration manually.",
            file=sys.stderr,
        )
        codeplug.dmr_id = "0"
        for channel in codeplug.channels:
            if channel.mode == "DMR":
                channel.listen_only = True


def _talkgroup_names(
    pinned: list,
    catalog: dict[int, str],
    label: str,
    *,
    numeric_fallback_sources: dict[int, set[str]] | None = None,
    fallback_names: dict[int, str] | None = None,
    warn: bool = True,
) -> dict[int, str]:
    """Resolve raw "talkgroups:" pin entries into id -> name overrides on top of `catalog`
    (every talkgroup ID -> name BrandMeister's live global registry has - see
    brandmeister.Brandmeister.get_talkgroups()).

    Each pinned entry is either a plain talkgroup ID (its name looked up in `catalog`,
    skipped with a warning if not found there) or a {"id": ..., "name": ...} dict for an
    explicit name - needed for an ID `catalog` doesn't have, e.g. 7 for the XLX-reflector
    local module, which isn't a BrandMeister-network talkgroup at all. IDs present in
    `numeric_fallback_sources` came from BrandMeister's separate per-device static-TG API;
    those remain valid with their number as the name and the affected repeaters reported."""
    names: dict[int, str] = {}
    numeric_fallback_sources = numeric_fallback_sources or {}
    fallback_names = fallback_names or {}
    for entry in pinned:
        if isinstance(entry, dict):
            raw_id, name = entry.get("id"), entry.get("name")
            if raw_id is None or not name:
                print(f"[{label}] invalid talkgroups entry {entry!r}, skipping.", file=sys.stderr)
                continue
        else:
            raw_id, name = entry, None
        try:
            talkgroup_id = int(raw_id)
        except (TypeError, ValueError):
            print(f"[{label}] invalid talkgroups entry {entry!r}, skipping.", file=sys.stderr)
            continue
        if name is None:
            name = catalog.get(talkgroup_id)
            if name is None:
                if talkgroup_id in fallback_names:
                    name = fallback_names[talkgroup_id]
                elif talkgroup_id in numeric_fallback_sources:
                    name = str(talkgroup_id)
                    if warn:
                        repeaters = ", ".join(sorted(numeric_fallback_sources[talkgroup_id]))
                        print(
                            f"[{label}] static BrandMeister talkgroup ID {talkgroup_id} has no name in "
                            f"the global catalog (repeaters: {repeaters}); using its numeric ID as the name.",
                            file=sys.stderr,
                        )
                else:
                    if warn:
                        print(
                            f"[{label}] unknown talkgroup ID {talkgroup_id} in 'talkgroups', skipping.",
                            file=sys.stderr,
                        )
                    continue
            names[talkgroup_id] = str(name)
        else:
            names[talkgroup_id] = ascii_safe_name(str(name), str(talkgroup_id))
    return names


def _resolve_talkgroups(
    pinned: list,
    catalog: dict[int, str],
    label: str,
    max_total: int | None = None,
    *,
    catalog_mccs: Sequence[str] = (),
    resolved_names: dict[int, str] | None = None,
    numeric_fallback_sources: dict[int, set[str]] | None = None,
    fallback_names: dict[int, str] | None = None,
) -> list[tuple[int, str]]:
    """Resolve raw "talkgroups:" config entries into (talkgroup_id, "<id>/<name>") pairs: the
    pinned entries first (ascending by ID, duplicates collapsed - see _talkgroup_names()),
    then every remaining `catalog` entry (also ascending) - unless that combined list would
    exceed `max_total` (the device's own remaining contact/talkgroup budget for this
    codeplug - model.max_contacts minus its own resolved "contacts:" count; None means no
    limit to check against), in which case the catalog is taken in whole groups, each only if
    it fits completely: IDs up to 99 (worldwide, continents), then the talkgroups of each
    country in `catalog_mccs` (talkgroup_mccs()), then the other 3-digit national ones. Whole
    groups because an arbitrary cut by ID order would change as BrandMeister's list grows.
    A print()'d note either way this happens; if even the pinned entries alone still exceed `max_total`, they're kept anyway
    (nothing left to drop automatically here) - cpgen.py's own _check_device_limits() then
    refuses generation over that."""
    names = resolved_names if resolved_names is not None else _talkgroup_names(
        pinned,
        catalog,
        label,
        numeric_fallback_sources=numeric_fallback_sources,
        fallback_names=fallback_names,
    )
    remaining_ids = sorted(set(catalog) - set(names))
    pinned_ordered = [(talkgroup_id, names[talkgroup_id]) for talkgroup_id in sorted(names)]
    if max_total is not None and len(pinned_ordered) + len(remaining_ids) > max_total:
        fitting: list[int] = []
        if len(pinned_ordered) > max_total:
            print(
                f"[{label}] even the {len(pinned_ordered)} pinned talkgroups alone exceed the device's "
                f"own {max_total}-talkgroup budget; keeping all of them anyway.",
                file=sys.stderr,
            )
        else:
            groups = [("up to 99", [tid for tid in remaining_ids if tid <= 99])]
            groups += [
                (mcc, [tid for tid in remaining_ids if tid > 99 and str(tid).startswith(mcc)])
                for mcc in catalog_mccs
            ]
            groups.append(("national", [tid for tid in remaining_ids if 99 < tid <= 999]))
            chosen: dict[int, None] = {}
            taken: list[str] = []
            for group_name, members in groups:
                new = [tid for tid in members if tid not in chosen]
                if new and len(pinned_ordered) + len(chosen) + len(new) <= max_total:
                    chosen.update(dict.fromkeys(new))
                    taken.append(group_name)
            print(
                f"[{label}] BrandMeister's full talkgroup list ({len(pinned_ordered) + len(remaining_ids)}) "
                f"exceeds the device's own {max_total}-talkgroup budget; keeping the "
                f"{len(pinned_ordered)} pinned talkgroups and {len(chosen)} from the list "
                f"(groups: {', '.join(taken) or 'none'}).",
                file=sys.stderr,
            )
            fitting = list(chosen)
        ordered = pinned_ordered + [(talkgroup_id, catalog[talkgroup_id]) for talkgroup_id in fitting]
    else:
        ordered = pinned_ordered + [(talkgroup_id, catalog[talkgroup_id]) for talkgroup_id in remaining_ids]
    return [(talkgroup_id, f"{talkgroup_id}/{name}") for talkgroup_id, name in ordered]


def _resolve_default_talkgroup(
    value: object,
    pinned: list,
    catalog: dict[int, str],
    label: str,
    *,
    resolved_names: dict[int, str] | None = None,
) -> tuple[int, str] | None:
    """Resolve a raw "default_talkgroup" config value into a (talkgroup_id, "<id>/<name>")
    pair - every digital channel's Channel.CSV "Contact/Talk Group"/"Contact/Talk Group
    TG/DMR ID" then uses that pair instead of the shared hardcoded fallback every builder
    otherwise falls back to (see codeplug.DEFAULT_CONTACT_TALKGROUP_ID). None (unset, or a
    value that can't be resolved) leaves that hardcoded fallback in place. The "<id>/<name>"
    format matches DMRTalkGroups.CSV's own Name column exactly (see _resolve_talkgroups()),
    since Channel.CSV's "Contact/Talk Group" must reference that same name.

    `value` is either a talkgroup ID (numeric) or its name (a string, matched case-
    insensitively) - resolved against the same names this codeplug's own "talkgroups:" pin
    entries give _resolve_talkgroups() (see _talkgroup_names()) plus `catalog` itself, so
    e.g. "XLX" resolves correctly whenever 7 is pinned with that name, same as it would
    appear in DMRTalkGroups.CSV."""
    if value is None or value == "":
        return None
    names = resolved_names if resolved_names is not None else _talkgroup_names(pinned, catalog, label)
    try:
        if not isinstance(value, (int, float, str)):
            raise TypeError(f"Unsupported default_talkgroup value type: {type(value)!r}")
        talkgroup_id = int(value)
    except (TypeError, ValueError):
        wanted = str(value).strip().lower()
        for candidate_id in sorted(set(names) | set(catalog)):
            name = names.get(candidate_id, catalog.get(candidate_id))
            if name and name.lower() == wanted:
                return candidate_id, f"{candidate_id}/{name}"
        print(f"[{label}] no talkgroup named {value!r} found for 'default_talkgroup', ignoring.", file=sys.stderr)
        return None
    name = names.get(talkgroup_id, catalog.get(talkgroup_id))
    if name is None:
        print(f"[{label}] unknown talkgroup ID {talkgroup_id} for 'default_talkgroup', ignoring.", file=sys.stderr)
        return None
    return talkgroup_id, f"{talkgroup_id}/{name}"


# Pause between radioid.net lookups that miss the cache, in background use (foreground: none).
RADIOID_BACKGROUND_MIN_INTERVAL_S = 1.0
# Wall-clock cadence of the "still working" progress lines for cheap (cached) steps.
LAST_HEARD_PROGRESS_INTERVAL_S = 5.0


class _LivePacer:
    """Pause between live BrandMeister requests for the background caller: `wait()` before a
    request that really goes out (returns False if `cancel_event` was set meanwhile), `done()`
    after it - the pause counts from the END of the previous live request. Without a
    `min_interval_s` (foreground use) it never waits."""

    def __init__(self, cancel_event: "threading.Event | None", min_interval_s: float):
        self._cancel = cancel_event
        self._interval = min_interval_s
        self._last_end = 0.0

    def cancelled(self) -> bool:
        return self._cancel is not None and self._cancel.is_set()

    def wait(self) -> bool:
        if self.cancelled():
            return False
        if self._interval > 0:
            remaining = self._last_end + self._interval - time.monotonic()
            if remaining > 0:
                if self._cancel is not None:
                    return not self._cancel.wait(remaining)
                time.sleep(remaining)
        return True

    def done(self) -> None:
        self._last_end = time.monotonic()


# Owner's strategy for a full contact memory: frequency and recency together. After this many
# days a transmission counts half, so somebody heard yesterday beats six calls 80 days ago.
HEARD_HALF_LIFE_DAYS = 14


def _heard_weight(started: float, now: float) -> float:
    """What one Last Heard record counts in the ranking of stations and talkgroups."""
    return 0.5 ** (max(0.0, now - started) / 86400 / HEARD_HALF_LIFE_DAYS)


def zone_brandmeister_devices(zones: list, option: str) -> dict[int, set[str]]:
    """BrandMeister device ID -> callsigns of the repeaters in the zones with `option` on
    ("read_static_talkgroups" or "collect_heard_contacts"; geo-, DOK and Distrikt zones)."""
    devices: dict[int, set[str]] = {}
    for zone in zones:
        if not getattr(zone, option):
            continue
        for channel in zone.channels:
            device_id = channel.repeater.sources.get("brandmeister")
            if device_id is not None:
                devices.setdefault(int(device_id), set()).add(channel.repeater.callsign)
    return devices


def _collect_geo_zone_static_talkgroups(
    zones: list,
    brandmeister_client: "brandmeister.Brandmeister",
    label: str,
    *,
    now: float | None = None,
    cancel_event: "threading.Event | None" = None,
    min_live_interval_s: float = 0.0,
) -> tuple[dict[int, set[str]], dict[int, str], dict[int, float]]:
    """Every selected geo-zone repeater's static and recently-active talkgroups, the repeater
    names by device ID, and the usage (_heard_weight() sum) of the talkgroups that are static on
    none of them - what drop_rare_talkgroups() may leave out.

    `cancel_event` / `min_live_interval_s` are for the background caller: the loop stops as soon
    as the event is set (returning what it has so far), and at least `min_live_interval_s`
    seconds pass between two repeaters that need a live BrandMeister request. A repeater whose
    static TGs are cached and whose Last Heard snapshot for today exists needs none, so it is
    never delayed. The existing limits (one live Last Heard search per repeater and day, the
    static-TG cache lifetime) apply either way - they live in brandmeister.py.

    Static assignments come from Brandmeister.get_static_talkgroups(); DestinationIDs heard
    directly through that repeater during the available Last Heard window are added when
    their Start timestamp is no older than 90 days and they are talkgroups
    (brandmeister.HeardTalkgroups). Only zones flagged
    ``read_static_talkgroups`` participate (geo-, DOK and Distrikt zones). Auto-generated country/prefix zones do not.
    A repeater with no live BrandMeister device (Repeater.sources["brandmeister"] is None -
    not every repeater in a geo-zone is BrandMeister-networked) is silently skipped; a
    device the API lookup fails for is skipped with a warning, not fatal - one broken
    lookup shouldn't drop every other geo-zone's talkgroups. The returned mapping retains
    every supplying repeater callsign so a missing global-catalog name is actionable.

    Also returns a second {BrandMeister device/ContextID -> callsign} mapping for every
    repeater seen while collecting the above - a static "talkgroup" ID can itself turn out
    to just be another known repeater's own device ID (a cross-link/patch reference, or a
    data artifact - either way not a real talkgroup), in which case that repeater's own
    callsign is a far more useful catalog-less name than a bare number. See its use in
    main()'s own per-codeplug loop, alongside _radioid_talkgroup_names()'s equivalent
    registered-user-ID heuristic."""
    device_repeaters = zone_brandmeister_devices(zones, "read_static_talkgroups")

    talkgroup_sources: dict[int, set[str]] = {}
    heard_sources: dict[int, set[str]] = {}
    heard = brandmeister.HeardTalkgroups()
    all_static_ids: set[int] = set()
    usage: dict[int, float] = {}
    current_time = time.time() if now is None else now
    cutoff = current_time - 90 * 86400
    if device_repeaters:
        print(
            f"[{label}] Last Heard TG lookup starting for {len(device_repeaters)} repeaters; "
            f"the first run can take several minutes."
        )
    pacer = _LivePacer(cancel_event, min_live_interval_s)
    progress_due = radiohorizon_zones._time_gated(LAST_HEARD_PROGRESS_INTERVAL_S)
    for device_index, device_id in enumerate(sorted(device_repeaters), start=1):
        if pacer.cancelled():
            break
        needs_live = (
            brandmeister_client.static_talkgroups_need_live_query(device_id)
            or brandmeister_client.last_heard_needs_live_query("ContextID", device_id)
        )
        if needs_live:
            if not pacer.wait():
                break
            # A live request can take a while (first run: minutes for many repeaters) - say
            # which one is being asked before waiting for it.
            print(
                f"[{label}] Last Heard TGs {device_index}/{len(device_repeaters)}: "
                f"live query {', '.join(sorted(device_repeaters[device_id]))} ({device_id}) …"
            )
        static_ids: set[int] = set()
        try:
            static_ids = brandmeister.static_talkgroup_ids(brandmeister_client.get_static_talkgroups(device_id))
            for talkgroup_id in static_ids:
                all_static_ids.add(talkgroup_id)
                talkgroup_sources.setdefault(talkgroup_id, set()).update(device_repeaters[device_id])
        except brandmeister.BrandmeisterError as exc:
            print(
                f"[{label}] could not read static talkgroups for BrandMeister device {device_id}: {exc}",
                file=sys.stderr,
            )
        recent_ids: set[int] = set()
        history_count = 0
        try:
            rows = brandmeister_client.get_last_heard("ContextID", device_id)
            history_count = len(rows)
            for row in rows:
                try:
                    started = float(row.get("Start") or 0)
                    talkgroup_id = int(row.get("DestinationID") or 0)
                except (TypeError, ValueError):
                    continue
                if started >= cutoff and heard.add(row, talkgroup_id):
                    recent_ids.add(talkgroup_id)
                    usage[talkgroup_id] = usage.get(talkgroup_id, 0.0) + _heard_weight(started, current_time)
                    heard_sources.setdefault(talkgroup_id, set()).update(device_repeaters[device_id])
        except brandmeister.BrandmeisterError as exc:
            print(
                f"[{label}] could not read recently active talkgroups for BrandMeister device "
                f"{device_id}: {exc}",
                file=sys.stderr,
            )
        if needs_live:
            pacer.done()
        # Result line for every live request; cached ones only on the wall-clock cadence (and
        # the last one), instead of one line per repeater for dozens of instant cache hits.
        if needs_live or progress_due() or device_index == len(device_repeaters):
            callsigns = ", ".join(sorted(device_repeaters[device_id]))
            source = "" if needs_live else " (Cache)"
            print(
                f"[{label}] Last Heard TGs {device_index}/{len(device_repeaters)}: {callsigns} "
                f"({device_id}){source} - {history_count} history entries, {len(static_ids)} static, "
                f"{len(recent_ids)} TGs active within 90 days."
            )
    repeater_names_by_device_id = {
        device_id: sorted(callsigns)[0] for device_id, callsigns in device_repeaters.items()
    }
    # Only now, over all repeaters: which heard destinations are talkgroups at all.
    for talkgroup_id in heard.ids() | all_static_ids:
        if talkgroup_id in heard_sources:
            talkgroup_sources.setdefault(talkgroup_id, set()).update(heard_sources[talkgroup_id])
    active_usage = {
        number: value for number, value in usage.items()
        if number in talkgroup_sources and number not in all_static_ids
    }
    return talkgroup_sources, repeater_names_by_device_id, active_usage


def _radioid_talkgroup_names(
    talkgroup_ids: set[int], catalog: dict[int, str], radioid_client: "radioid.Radioid",
    cancel_event: "threading.Event | None" = None,
) -> dict[int, str]:
    """Resolve catalog-less BrandMeister TG numbers that are registered DMR user IDs; stops
    when `cancel_event` is set."""
    names: dict[int, str] = {}
    for talkgroup_id in sorted(talkgroup_ids - set(catalog)):
        if cancel_event is not None and cancel_event.is_set():
            break
        try:
            record = radioid_client.get_user_by_id(talkgroup_id)
        except radioid.RadioidError:
            continue
        callsign = str((record or {}).get("callsign") or "").strip().upper()
        if callsign:
            names[talkgroup_id] = callsign
    return names


def _collect_geo_zone_heard_contacts(
    zones: list,
    brandmeister_client: "brandmeister.Brandmeister",
    radioid_client: "radioid.Radioid",
    label: str,
    *,
    now: float | None = None,
    cancel_event: "threading.Event | None" = None,
    min_live_interval_s: float = 0.0,
    max_contacts: int | None = None,
) -> list[tuple[str, int]]:
    """Collect known operators heard via selected geo-zones or TGs active there.

    `max_contacts` (see heard_contact_budget()): the most contacts to return. IDs are ranked -
    heard through the zones' own repeaters first, then by how often and how recently they were
    heard (_heard_weight()) - and
    resolved through radioid.net in that order only until the budget is filled, so a wide
    TG's thousands of distant users neither cost a lookup each nor make the whole list get
    dropped for not fitting the device (owner: "C bauen" - trim to the budget, don't discard).

    `cancel_event` / `min_live_interval_s`: background use, see _LivePacer and
    _collect_geo_zone_static_talkgroups() - stops early when the event is set (returning []
    - a partial contact list would be misleading; the per-day Last Heard snapshots and the
    radioid.net cache already written stay) and paces live BrandMeister/radioid.net requests.
    The daily Last Heard limit and the radioid.net rate-limit cooldown apply either way.

    Each distinct repeater, static TG, and dynamically active TG gets its own query. This
    matters for busy wide-area TGs: the repeater query discovers which dynamic TGs were
    used locally, while each TG query also finds its users heard through other repeaters.
    The union is capped to the last 90 days and then resolved through radioid.net;
    unregistered SourceIDs are deliberately omitted.
    """
    device_callsigns = zone_brandmeister_devices(zones, "collect_heard_contacts")
    if not device_callsigns:
        return []

    # A source checkout can be started without reinstalling requirements after this
    # optional feature was added. Detect that once before fan-out, otherwise every
    # repeater and static TG would repeat the same unactionable ImportError warning.
    try:
        import socketio  # noqa: F401 - availability probe; Brandmeister imports it lazily
    except ImportError:
        print(
            f"[{label}] Last Heard contact collection skipped: install "
            f"'python-socketio[client]' (or reinstall the dependencies: uv sync).",
            file=sys.stderr,
        )
        return []

    static_talkgroups: set[int] = set()
    heard = brandmeister.HeardTalkgroups()
    source_ids: set[int] = set()
    # How often and how recently each SourceID was heard (rows within 90 days), and which were
    # heard through the zones' own repeaters - the ranking for max_contacts.
    heard_scores: dict[int, float] = {}
    local_ids: set[int] = set()
    current_time = time.time() if now is None else now
    cutoff = current_time - 90 * 86400

    pacer = _LivePacer(cancel_event, min_live_interval_s)
    progress_due = radiohorizon_zones._time_gated(LAST_HEARD_PROGRESS_INTERVAL_S)

    def collect(field: str, value: int, description: str) -> tuple[int, int, bool]:
        """(rows, users, was_live) for one Last Heard query."""
        needs_live = brandmeister_client.last_heard_needs_live_query(field, value)
        if pacer.cancelled() or (needs_live and not pacer.wait()):
            return 0, 0, False
        if needs_live:
            print(f"[{label}] Last Heard: live query {description} …")
        try:
            rows = brandmeister_client.get_last_heard(field, value)
        except brandmeister.BrandmeisterError as exc:
            print(f"[{label}] could not read Last Heard for {description}: {exc}", file=sys.stderr)
            if needs_live:
                pacer.done()
            return 0, 0, needs_live
        if needs_live:
            pacer.done()
        query_source_ids: set[int] = set()
        for row in rows:
            try:
                started = float(row.get("Start") or 0)
                source_id = int(row.get("SourceID") or 0)
                destination_id = int(row.get("DestinationID") or 0)
            except (TypeError, ValueError):
                continue
            if started >= cutoff:
                if source_id > 0:
                    query_source_ids.add(source_id)
                    heard_scores[source_id] = (
                        heard_scores.get(source_id, 0.0) + _heard_weight(started, current_time)
                    )
                if field == "ContextID":
                    heard.add(row, destination_id)
        source_ids.update(query_source_ids)
        return len(rows), len(query_source_ids), needs_live

    print(
        f"[{label}] Last Heard contact collection starting for {len(device_callsigns)} repeaters; "
        f"history and RadioID resolution can take several minutes on the first run."
    )
    if source_cache.refresh_grace_days():
        print(
            f"[{label}] Last Heard and RadioID data up to {source_cache.refresh_grace_days()} days "
            f"overdue is used as it is; the background computation fetches the current one."
        )
    for device_index, device_id in enumerate(sorted(device_callsigns), start=1):
        row_count, user_count, was_live = collect(
            "ContextID", device_id, f"repeater {device_id}"
        )
        if pacer.cancelled():
            return []
        if was_live or progress_due() or device_index == len(device_callsigns):
            print(
                f"[{label}] Last Heard repeater {device_index}/{len(device_callsigns)}: {device_id} - "
                f"{row_count} entries, {user_count} users within 90 days."
            )
        static_live = brandmeister_client.static_talkgroups_need_live_query(device_id)
        if static_live and not pacer.wait():
            return []
        try:
            static_talkgroups.update(
                brandmeister.static_talkgroup_ids(brandmeister_client.get_static_talkgroups(device_id))
            )
            if static_live:
                pacer.done()
        except brandmeister.BrandmeisterError as exc:
            callsigns = ", ".join(sorted(device_callsigns[device_id]))
            print(
                f"[{label}] could not read static talkgroups for {callsigns} ({device_id}): {exc}",
                file=sys.stderr,
            )
    # Everything collected so far came from the repeater queries: heard locally.
    local_ids.update(source_ids)
    active_talkgroups = heard.ids()
    queried_talkgroups = static_talkgroups | active_talkgroups
    dynamic_talkgroups = active_talkgroups - static_talkgroups
    if queried_talkgroups:
        print(
            f"[{label}] Last Heard: starting {len(queried_talkgroups)} TG queries "
            f"({len(static_talkgroups)} static, {len(dynamic_talkgroups)} additionally "
            f"dynamically active)."
        )
    for tg_index, talkgroup_id in enumerate(sorted(queried_talkgroups), start=1):
        source_kind = "dynamic TG" if talkgroup_id in dynamic_talkgroups else "static TG"
        row_count, user_count, was_live = collect(
            "DestinationID", talkgroup_id, f"{source_kind} {talkgroup_id}"
        )
        if pacer.cancelled():
            return []
        if was_live or progress_due() or tg_index == len(queried_talkgroups):
            print(
                f"[{label}] Last Heard TG {tg_index}/{len(queried_talkgroups)}: {talkgroup_id} "
                f"({source_kind}) - "
                f"{row_count} entries, {user_count} users within 90 days."
            )

    def contact_from_record(source_id: int, record: dict | None) -> tuple[str, int] | None:
        callsign = str((record or {}).get("callsign") or "").strip().upper()
        first_name = str(
            (record or {}).get("fname") or (record or {}).get("first_name") or ""
        ).strip()
        return (f"{callsign} {first_name}".strip(), source_id) if callsign else None

    def on_resolve_error(source_id: int, exc: radioid.RadioidError) -> None:
        print(f"[{label}] could not resolve heard DMR ID {source_id}: {exc}", file=sys.stderr)

    # A genuine cache MISS is still resolved one at a time, never a parallel pool - a real
    # live run once tripped radioid.net's own request-rate limit when up to 8 lookups went
    # out at once. get_users_by_ids() itself determines the whole batch's cache freshness
    # from a single directory scan up front instead of a stat() call pair per ID (see its own
    # docstring) - explicitly requested after a real ~2500-ID sweep still felt slow even
    # though nearly all of them were already same-day cache hits.
    contacts: list[tuple[str, int]] = []
    if source_ids:
        # Ranking for the budget: heard through the zones' own repeaters first, then most
        # often and most recently heard; ID last for a stable order.
        ranked_ids = sorted(
            source_ids, key=lambda sid: (sid not in local_ids, -heard_scores.get(sid, 0.0), sid)
        )
        budget_text = "No limit" if max_contacts is None else f"Budget {max_contacts} contacts"
        print(
            f"[{label}] Heard contacts: {len(source_ids)} DMR IDs ({len(local_ids)} heard via the "
            f"{len(device_callsigns)} own repeaters, the rest via TG-wide queries of the "
            f"{len(queried_talkgroups)} TGs active there - hence so many, mostly far away). "
            f"{budget_text}: those heard via own repeaters are resolved first, then the "
            f"most often and most recently heard, until the budget is full."
        )
        if max_contacts is not None and max_contacts <= 0:
            print(f"[{label}] No room for heard contacts in the device's contact memory.")
            return []
        total_sources = len(ranked_ids)
        # Wall-clock cadence, not a fixed step count - see radiohorizon_zones._time_gated()'s
        # own docstring/AGENTS.md's "Hard rules": a genuine cache-miss run can take long enough
        # on a slow/rate-limited connection that a step-count-based cadence would go silent for
        # minutes at a time.
        report_due = radiohorizon_zones._time_gated()
        print(f"[{label}] RadioID resolution starting: up to {total_sources} DMR IDs, sequentially.")
        checked_before = 0

        def report(completed_count: int, _total: int, _known_count: int) -> None:
            if report_due():
                print(
                    f"[{label}] RadioID resolution: {checked_before + completed_count}/{total_sources} "
                    f"checked, {len(contacts)} known contacts."
                )

        # In chunks, in rank order, until the budget is filled - the rest is never looked up.
        chunk_size = 200
        for start in range(0, total_sources, chunk_size):
            chunk = ranked_ids[start:start + chunk_size]
            records = radioid_client.get_users_by_ids(
                chunk, progress=report, on_error=on_resolve_error, cancel_event=cancel_event,
                min_miss_interval_s=RADIOID_BACKGROUND_MIN_INTERVAL_S if min_live_interval_s > 0 else 0.0,
            )
            if pacer.cancelled():
                return []
            for source_id in chunk:
                contact = contact_from_record(source_id, records.get(source_id))
                if contact is not None and (max_contacts is None or len(contacts) < max_contacts):
                    contacts.append(contact)
            checked_before += len(chunk)
            if max_contacts is not None and len(contacts) >= max_contacts:
                print(
                    f"[{label}] Contact budget full ({max_contacts}) after {checked_before}/"
                    f"{total_sources} checked IDs; the rest are not resolved."
                )
                break
    contacts.sort(key=lambda contact: (contact[0].casefold(), contact[1]))
    print(
        f"[{label}] Last Heard contacts: {len(contacts)} radioid.net users from "
        f"{len(device_callsigns)} repeaters and {len(queried_talkgroups)} TGs "
        f"({len(dynamic_talkgroups)} dynamically active)."
    )
    return contacts


def _fixed_contact_count(codeplug, talkgroup_sources) -> int:
    """Contact memory taken before any heard contact: the manual contacts and the talkgroups
    that are always written (_always_pinned_talkgroups() and `talkgroup_sources`)."""
    manual = max(len(codeplug.resolved_contacts), len(codeplug.contacts or []))
    pinned = _always_pinned_talkgroups(codeplug) | {str(number) for number in talkgroup_sources}
    return manual + len(pinned)


def _always_pinned_talkgroups(codeplug) -> set[str]:
    """Manual talkgroups, 8/9 and the contacts channels bring themselves (DMR calling's 99,
    business radio; left out once, a GD-88 was refused with 1025 of 1024)."""
    pinned = {str(entry.get("id") if isinstance(entry, dict) else entry) for entry in codeplug.talkgroups}
    return pinned | {str(number) for number in (8, 9, *codeplug_module.channel_contact_ids(codeplug.zones))}


def drop_rare_talkgroups(
    codeplug, model, talkgroup_sources: dict[int, set[str]], active_usage: dict[int, float], label: str,
) -> dict[int, set[str]]:
    """`talkgroup_sources` without the least used talkgroups when the talkgroups alone would not
    fit the device's contact memory (owner). Only ones that are static on no repeater
    (`active_usage`) go; if the static ones do not fit either, _check_device_limits() refuses."""
    device_max = getattr(model, "max_contacts", None)
    excess = 0 if device_max is None else _fixed_contact_count(codeplug, talkgroup_sources) - device_max
    if excess <= 0:
        return talkgroup_sources
    always = _always_pinned_talkgroups(codeplug)
    candidates = sorted(
        (number for number in active_usage if str(number) not in always),
        key=lambda number: (active_usage[number], number),
    )
    dropped = set(candidates[:excess])
    print(
        f"[{label}] The talkgroups alone exceed the device's {device_max} contacts by {excess}: left out the "
        f"{len(dropped)} least used ones that are static on no repeater: "
        f"{', '.join(str(number) for number in sorted(dropped)) or 'none available'}.",
        file=sys.stderr,
    )
    return {number: sources for number, sources in talkgroup_sources.items() if number not in dropped}


def heard_contact_budget(codeplug, model, static_talkgroup_sources) -> int | None:
    """How many heard contacts fit: the device's contact memory (model.max_contacts, shared
    by contacts and talkgroups) minus _fixed_contact_count(). Owner's shrink order: heard
    contacts give way first, then rare talkgroups (drop_rare_talkgroups()). None: no device
    limit."""
    device_max = getattr(model, "max_contacts", None)
    if device_max is None:
        return None
    return max(0, device_max - _fixed_contact_count(codeplug, static_talkgroup_sources))


def talkgroup_budget(codeplug, model, pinned_names: dict[int, str]) -> int | None:
    """How many talkgroups fit beside the resolved contacts, with room kept for the contacts
    channels bring themselves (attach_channel_contacts()) unless they are pinned anyway."""
    device_max = getattr(model, "max_contacts", None)
    if device_max is None:
        return None
    own = set(codeplug_module.channel_contact_ids(codeplug.zones)) - set(pinned_names)
    return max(0, device_max - len(codeplug.resolved_contacts) - len(own))


def add_heard_contacts(
    codeplug, model, static_talkgroup_sources, brandmeister_client, radioid_client, label: str,
    **pacing: Any,
) -> None:
    """Collects the geo-zones' heard contacts within heard_contact_budget() and adds them to
    codeplug.resolved_contacts - the one path for generation, the live preview and the
    background warm-up (`pacing`: cancel_event/min_live_interval_s, see
    _collect_geo_zone_heard_contacts())."""
    heard = _collect_geo_zone_heard_contacts(
        codeplug.zones, brandmeister_client, radioid_client, label,
        max_contacts=heard_contact_budget(codeplug, model, static_talkgroup_sources), **pacing,
    )
    existing = {dmr_id for _name, dmr_id in codeplug.resolved_contacts}
    codeplug.resolved_contacts.extend(contact for contact in heard if contact[1] not in existing)
    codeplug.resolved_contacts.sort(key=brandmeister.contact_sort_key)


def _build_cluster_roaming_zones(
    codeplug: Codeplug, model, brandmeister_client: "brandmeister.Brandmeister", label: str
) -> list:
    """Builds one GeneratedZone (roaming_zone=True, real DMR channels) per selected
    BrandMeister roaming cluster - codeplug.zone_filters["roaming_clusters"], a list of
    cluster IDs from config_gui.py's own RoamingZonesEditor - from that cluster's own live
    member list (Brandmeister.get_cluster_members(), ONE call per cluster). Must run AFTER
    generate_zones() (needs `model` for channel naming/sanitizing) and its result passed to
    Codeplug.add_cluster_roaming_zones() BEFORE the manufacturer-specific build_codeplug()
    step that actually renders output files - see that method's own docstring for what
    happens to the result.

    A selected cluster ID that's no longer in the live catalog, whose own members can't be
    fetched, or that currently has no members at all, is skipped with a warning rather than
    failing the whole run - same "one broken lookup shouldn't take down everything else"
    policy as _collect_geo_zone_static_talkgroups(). A repeater device with no usable
    frequency (repeaters._from_cluster_member_device() returns None) is silently dropped
    from its own cluster's membership the same way _from_hotspot_device() already does."""
    cluster_ids = codeplug.zone_filters.get("roaming_clusters") or []
    # Only a device with separate roaming zones (model.separate_roaming_zones) can hold a
    # cluster's roaming zone; Hytera ties roaming to a normal zone, OpenGD77/VGC have none.
    if cluster_ids and not getattr(model, "separate_roaming_zones", False):
        print(
            f"[{label}] BrandMeister cluster roaming zones skipped: "
            f"{getattr(model, 'name', 'the device')} has no separate roaming zones.",
            file=sys.stderr,
        )
        return []
    if not cluster_ids:
        return []
    name_builder = _channel_name_builder(codeplug.manufacturer)
    if name_builder is None:
        return []
    clusters_by_id = {cluster.id: cluster for cluster in brandmeister_client.get_roaming_clusters()}
    zones = []
    for cluster_id in cluster_ids:
        cluster = clusters_by_id.get(int(cluster_id))
        if cluster is None:
            print(f"[{label}] BrandMeister cluster {cluster_id} no longer found in the catalog, skipped.", file=sys.stderr)
            continue
        try:
            members = brandmeister_client.get_cluster_members(cluster.id)
        except brandmeister.BrandmeisterError as exc:
            print(
                f"[{label}] Members of BrandMeister cluster {cluster.name!r} could not be loaded: "
                f"{exc}",
                file=sys.stderr,
            )
            continue
        member_repeaters = [
            repeater for repeater in (
                repeaters._from_cluster_member_device(member.get("device") or {}, cluster.country)
                for member in members
            )
            if repeater is not None
        ]
        if not member_repeaters:
            print(f"[{label}] BrandMeister cluster {cluster.name!r} currently has no members, skipped.", file=sys.stderr)
            continue
        channels = [
            GeneratedChannel(
                name=name_builder(repeater, "DMR", "BrandMeister", model),
                repeater=repeater, mode="DMR", network="BrandMeister",
            )
            for repeater in member_repeaters
        ]
        zone_name = _cluster_roaming_zone_name(cluster.name, model)
        zones.append(GeneratedZone(name=zone_name, channels=channels, roaming_zone=True))
    return zones


def _cluster_roaming_zone_name(cluster_name: str, model) -> str:
    """Keep the normal zone and derived roaming group on one Alias source so their names
    cannot diverge; BrandMeister's catalog word "Region" carries no identifying information."""
    name_without_region = " ".join(
        part for part in cluster_name.split() if part.casefold() != "region"
    )
    return sanitize_zone_name(f"{ROAMING_CLUSTER_ZONE_NAME_MARKER}BMCL {name_without_region}", model)


def _locate_fixed_stations(geo_zones: list[dict], countries: list[str], cache_dir: Path) -> None:
    """Sets each resolved fixed-station entry's "station_country" (the configured country whose
    borders it lies in), by whose frequency rules its zone is checked. Judged by the repeaters
    around it instead, a station in Flensburg lost the German 70 cm repeaters, whose inputs
    Denmark does not allow (DECISIONS #717)."""
    import country_borders

    for entry in geo_zones:
        if is_fixed_station_entry(entry):
            latitude, longitude = (float(value) for value in entry["points"][0])
            entry["station_country"] = next(
                (country for country in countries
                 if country_borders.km_outside(country, latitude, longitude, cache_dir) == 0), None)


def _resolve_geo_zones(geo_zones: list, geoapi_world_client: "geoapi_world.GeoApiWorld", label: str) -> list:
    """Resolve any plain place-name string in a "geo_zones" entry's "points" list into a
    [latitude, longitude] pair via geoapi.world's place-search API (cached - see
    geoapi_world.GeoApiWorld.geocode()); a point already given as a [lat, lon] pair is left
    as-is. A name geoapi.world has no match for is dropped with a warning, not fatal - the
    resulting entry might then have too few points for its own "mode" ("waypoints" needs
    >= 2), which Codeplug.generate_zones() itself already validates.

    Returns a new list (entries and their "points" are copied, not mutated in place), so the
    same raw config entries can be resolved again for another codeplug without carrying over
    a previous resolution."""
    resolved = []
    for entry in geo_zones:
        entry = dict(entry)
        resolved_points = []
        for point in entry.get("points") or []:
            if isinstance(point, str):
                coordinates = geoapi_world_client.geocode(point)
                if coordinates is None:
                    print(
                        f"[{label}] could not geocode {point!r} for geo_zones entry "
                        f"{entry.get('name')!r}, skipping that point.",
                        file=sys.stderr,
                    )
                    continue
                resolved_points.append(list(coordinates))
            else:
                resolved_points.append(point)
        entry["points"] = resolved_points
        resolved.append(entry)
    return resolved


def _write_back_geo_zone_radius(cpgen_config: "config.CpgenConfig", codeplug, label: str, config_path: Path) -> None:
    """For every codeplug.geo_zone_adjustments entry with a real new_radius_km (a radius
    shrink - see codeplug.GeoZoneAdjustment; a "waypoints" split has none, nothing scalar
    to persist) whose geo-zone came from THIS codeplug's own local "zones: geo_zones:"
    override - not the global one, see config.CpgenConfig.codeplugs()'s own "geo_zones is
    a list, so a codeplug's own list entirely replaces the global one" semantics, meaning
    "local" is all-or-nothing per codeplug, never per-entry - rewrites cpgen-config.yaml
    with that geo-zone's own "radius_km" set to the new, already-known-to-fit value, so the
    next run starts from it directly instead of re-discovering (and re-printing the same
    message about) it every single time. Never touches a geo-zone that came from the
    GLOBAL "zones: geo_zones:" block instead - a radius that happens to fit THIS
    codeplug's own device could be wrong for another codeplug's own, possibly larger-
    capacity device sharing the same global entry - only the console message above is
    printed for those. Re-reads `config_path` fresh (rather than reusing whatever
    `cpgen_config` was loaded from at the start of this run - the same file, passed
    through from main()'s own `config_path`/`resolved_config_path`, so this always writes
    back into the file generation actually read from, not always USER_CONFIG_PATH) and
    matches this codeplug by its own callsign/device_id, in case anything else changed the
    file in the meantime; backs up the previous content first (see config.save_raw_config())
    - the same non-destructive-round-trip safety net config_gui.py's own saves already use."""
    to_write_back = {
        adjustment.name: adjustment.new_radius_km
        for adjustment in codeplug.geo_zone_adjustments
        if adjustment.new_radius_km is not None
    }
    if not to_write_back:
        return

    data = config.load_raw_config(config_path)
    for entry in data.get("codeplugs") or []:
        if entry.get("callsign") != codeplug.callsign or entry.get("device_id") != codeplug.device_id:
            continue
        geo_zones = (entry.get("zones") or {}).get("geo_zones")
        if not geo_zones:
            return  # no (longer a) local override to write back into
        changed = []
        for zone_entry in geo_zones:
            new_radius = to_write_back.get(zone_entry.get("name"))
            if new_radius is not None:
                zone_entry["radius_km"] = new_radius
                changed.append(f"{zone_entry['name']!r} -> {new_radius:g}km")
        if changed:
            config.save_raw_config(data, config_path)
            print(f"[{label}] {config_path} updated: {', '.join(changed)}")
        return


def _load_ov_data() -> tuple[list[ov_frequenzen.OvSite], list[ov_frequenzen.OvChannelSpec]]:
    """Load DARC-DOK.yaml (see ov_frequenzen.load()) - present, i.e. not behind any config
    flag - whenever ov_frequenzen.DEFAULT_PATH exists next to cpgen.py. No geocoding
    involved any more: each entry's own "locator" field (a Maidenhead grid locator) is
    converted straight to latitude/longitude by ov_frequenzen.load() itself
    (maidenhead_to_latlon()), so this is a pure, local, no-network file read - unlike
    earlier revisions of this file, which had no coordinates of their own and needed each
    Ortsverband's city geocoded live via geoapi.world. An entry with no locator, or an
    unparseable one, simply comes back with `latitude`/`longitude` left at None (see
    ov_frequenzen.OvSite's own docstring) rather than being dropped outright."""
    if not ov_frequenzen.DEFAULT_PATH.exists():
        return [], []
    return ov_frequenzen.load()


def _load_cept_frequencies() -> cept_frequencies.CeptFrequencyData:
    """Load cept-frequencies.yaml (see cept_frequencies.load()) - present, i.e. not behind
    any config flag, whenever cept_frequencies.DEFAULT_PATH exists next to cpgen.py, same
    "quietly does nothing without its data file" pattern as _load_ov_data() above."""
    return cept_frequencies.default_data()


# Set by country_repeater_memo(): (country, sources) -> merged source repeaters.
_COUNTRY_REPEATER_MEMO: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "cpgen_country_repeater_memo", default=None
)


@contextlib.contextmanager
def country_repeater_memo(memo: dict):
    """Reuses each country's merged repeater list across builds inside this block - for the
    recommendations, which assemble the same config dozens of times with small changes.
    Merging 11 countries' sources took about 60 s per simulated variant (PD755 profile).
    Only for a session over one unchanged set of cache files: the memo never looks at file
    times, so a long-lived caller must start a new dict after a refresh."""
    token = _COUNTRY_REPEATER_MEMO.set(memo)
    try:
        yield
    finally:
        _COUNTRY_REPEATER_MEMO.reset(token)


def _country_repeaters(country: str, repeater_sources: list, manual_channels_config: Any) -> list:
    memo = _COUNTRY_REPEATER_MEMO.get()
    if memo is None:
        return repeaters.cached_country_repeaters(country, repeater_sources, manual_channels_config)
    # Sources only: every codeplug shares them; its manual channels go on top (#579).
    key = (
        country,
        tuple((type(source).__name__, repr(getattr(source, "config", None))) for source in repeater_sources),
    )
    if key not in memo:
        memo[key] = pickle.dumps(
            repeaters.cached_country_sources(country, repeater_sources), protocol=pickle.HIGHEST_PROTOCOL)
    # Its own repeaters each time: estimate_missing_locations(), the zone build and the manual
    # channels change them. Pickled, because loading is several times faster than
    # copy.deepcopy() and the bytes take a fraction of the objects' memory.
    return repeaters.add_manual_channels(pickle.loads(memo[key]), country, manual_channels_config)


def build_codeplug_channels(
    codeplug,
    model,
    repeater_sources: list,
    brandmeister_config: "brandmeister.BrandmeisterConfig",
    geoapi_world_client: geoapi_world.GeoApiWorld,
    ov_channels: list[ov_frequenzen.OvChannelSpec],
    ov_sites: list[ov_frequenzen.OvSite],
    cept_frequencies_data: cept_frequencies.CeptFrequencyData,
    label: str,
    collect_all_repeaters: list | None = None,
    coverage_cpgen_config: "config.CpgenConfig | None" = None,
    cancel_event: threading.Event | None = None,
    zone_progress: ProgressSink | None = None,
    failure_messages: list[str] | None = None,
) -> int | None:
    """Fetch this codeplug's own configured countries'/hotspot repeaters, resolve any
    geo_zones place-name points, and call codeplug.generate_zones() - once more with
    fewer whole countries if the device's channel or zone limit is exceeded (down to zero
    countries, _countries_that_fit()) - populating codeplug.channels/.zones/.roaming_channels/.roaming_zones. A dropped
    country's own repeaters that match one of this codeplug's own geo_zones are kept
    anyway (see the per-piece geo_zone_specs/_repeaters_in_geo_zone() loop below) - only its
    remaining, geo-zone-unrelated repeaters are actually removed - so a geo-zone explicitly
    configured around a place never silently loses members just because that place happens
    to sit in a country that had to be dropped for capacity reasons elsewhere. Extracted
    from main()'s own per-codeplug loop so config_gui.py's live channel-map previews (the
    codeplug editor's own "Karte" section and the generated-codeplug viewer's "Karte" tab)
    can compute exactly the same channel set main() would actually generate, without
    reimplementing the country selection or the geo_zones/hotspot resolution a
    second time. Stops short of talkgroups/contacts resolution and file writing, which only
    main() itself still does. Returns the total number of repeaters (across whichever
    countries ended up kept or geo-zone-reduced after the capacity-based drop) that were fed
    into generate_zones() on success, or None (only prints to stderr, never raises) if
    there's nothing configured to generate from, or generate_zones() itself fails - the
    caller decides what that means for its own exit code / UI state.

    `collect_all_repeaters` (default None): if given a list, every repeater actually fetched
    for this codeplug's configured countries/hotspots - the full original candidate set,
    before either the countries:/bands:/modes:/networks: filters or the capacity-based
    country selection remove anything - is appended to it. Only config_gui.py's
    own CodeplugChannelsMapPanel passes this (to draw the repeaters that DIDN'T end up in
    the codeplug as gray, unlabeled dots for context - see its own docstring); main() never
    does, so this is a no-op there.

    `coverage_cpgen_config` enables the shared Radio Horizon expansion for every configured
    GEO and per-OV zone before generation: geometric members remain unchanged, while
    external repeaters accepted by radiohorizon_zones.py are passed as explicit additional
    members. Both real generation and the GUI preview provide this config, so they share
    progress output and the same persistent result cache.

    `cancel_event` (optional): forwarded into every coverage zone's own
    `select_repeaters_for_zone()` call - config_gui.py's CodeplugChannelsWorker passes its
    own so a superseded build's zone-by-zone loop below stops between (and within) zones
    instead of continuing to touch cache files a newer build also writes to (see
    radiohorizon_zones.ZoneCheckCancelled's own docstring). main()'s CLI path never passes
    one, since nothing there ever supersedes a running build.

    `codeplug.manual_channels` (this codeplug's own resolved override, or the global
    "manual_channels:" list if it has none - see config.CpgenConfig.codeplugs()) is turned
    into a ManualChannelsConfig here, per codeplug, rather than being passed in from the
    caller - each codeplug can now have its own manual channels, not just one config-wide
    list shared by all of them."""
    if coverage_cpgen_config is not None:
        memory_store.STORE.configure(coverage_cpgen_config.memory_cache)
    manual_channels_config = manual_channels.ManualChannelsConfig.from_list(codeplug.manual_channels)
    countries = codeplug.zone_filters.get("countries") or []
    if not countries:
        print(f"[{label}] no countries configured, skipping.", file=sys.stderr)
        return None
    print(f"[{label}] Band plan: {codeplug.resolved_bandplan.description}")
    if codeplug.resolved_bandplan.country is None:
        warnings.warn(
            f"[{label}] Country not determinable from callsign {codeplug.callsign!r} - "
            "using the ITU Region 1 band plan."
        )

    # A model with country_zones=False (Hytera, VGC VR-N76) never gets the automatic
    # alphabetical country/prefix ("#") zones, regardless of what "generate_country_zones"
    # says in the config file or the GUI's own local zones override (config_gui.py's
    # ZonesEditor.set_country_zones_supported() hides and force-unchecks that same checkbox,
    # but this is the one place that actually matters - it applies uniformly to the CLI, a
    # hand-edited config, AND the GUI's own live preview, all of which reach generate_zones()
    # through here). The countries below are still fetched: other zone types need them.
    if not getattr(model, "country_zones", True):
        codeplug.zone_filters["generate_country_zones"] = False
    # Hotspots are DMR-only (BrandMeister), so a model without DMR in its modes (VGC VR-N76)
    # gets no hotspot zones - including config.py's automatic "My Hotspots" default - and no
    # hotspot lookup is even sent below. Same single enforcement point as country_zones above.
    if "DMR" not in model.modes:
        codeplug.zone_filters["hotspot_zones"] = []

    # (country, repeaters) pairs, in the configured "countries:" order - kept separate
    # rather than one flat list so a whole country can be dropped by name below if the
    # device's channel limit is exceeded.
    country_repeaters = [
        (country, _country_repeaters(country, repeater_sources, manual_channels_config))
        for country in countries
    ]

    hotspot_callsigns = {
        callsign
        for entry in (codeplug.zone_filters.get("hotspot_zones") or [])
        for callsign in entry.get("callsigns") or []
    }
    hotspot_repeaters = (
        repeaters.hotspot_repeaters(sorted(hotspot_callsigns), brandmeister_config=brandmeister_config)
        if hotspot_callsigns
        else []
    )

    # No source reported coordinates for many repeaters (radioid.net only has a city name):
    # estimate them from the geocoded city, restricted to the callsign prefix's country.
    # The estimate feeds the Radio Horizon calculation like a real position and is drawn as
    # a square on the maps (Repeater.location_estimated).
    estimated_count = 0
    for _country, country_reps in country_repeaters:
        estimated_count += repeaters.estimate_missing_locations(country_reps, geoapi_world_client)
    estimated_count += repeaters.estimate_missing_locations(hotspot_repeaters, geoapi_world_client)
    if estimated_count:
        log_levels.log(
            f"[{label}] {estimated_count} repeaters without coordinates: location estimated from "
            "the place name (in the country given by the callsign prefix).",
            level="INFO",
        )

    if collect_all_repeaters is not None:
        collect_all_repeaters.extend(repeater for _, country_reps in country_repeaters for repeater in country_reps)
        collect_all_repeaters.extend(hotspot_repeaters)

    # Pin "never include" (zone_filters "exclude_repeaters", callsigns): dropped here, after
    # collect_all_repeaters, so the preview map and codeplug_analysis.explain_repeater() still
    # see the repeater and can say why it is missing. Stays in zone_filters for that reason
    # and is stripped from generate_zones()'s keyword arguments below.
    excluded_callsigns = {
        str(value).strip().upper() for value in (codeplug.zone_filters.get("exclude_repeaters") or [])
        if str(value).strip()
    }
    if excluded_callsigns:
        country_repeaters = [
            (country, [r for r in reps if str(r.callsign or "").upper() not in excluded_callsigns])
            for country, reps in country_repeaters
        ]
        hotspot_repeaters = [
            r for r in hotspot_repeaters if str(r.callsign or "").upper() not in excluded_callsigns
        ]

    if codeplug.zone_filters.get("geo_zones"):
        codeplug.zone_filters["geo_zones"] = _resolve_geo_zones(
            codeplug.zone_filters["geo_zones"], geoapi_world_client, label
        )
        if coverage_cpgen_config is not None:
            _locate_fixed_stations(
                codeplug.zone_filters["geo_zones"], countries, coverage_cpgen_config.cache_dir)
    _roaming_zone_names = frozenset(codeplug.zone_filters.get("roaming_zone_names") or ())
    geo_zone_specs = [
        _parse_geo_zone(entry, _roaming_zone_names) for entry in (codeplug.zone_filters.get("geo_zones") or [])
    ]

    geo_zone_extra_repeaters: dict[str, list] = {}
    dok_zone_extra_repeaters: dict[str, list] = {}
    dok_distrikt_zone_extra_repeaters: dict[str, list] = {}
    # Ranks a full zone's repeaters by coverage share (codeplug.ZoneRanking, DECISIONS #596);
    # None without Radio Horizon: generate_zones() then cuts by distance.
    zone_ranking = None
    if coverage_cpgen_config is not None and (
        geo_zone_specs or codeplug.zone_filters.get("dok_zones")
        or codeplug.zone_filters.get("dok_distrikt_zones")
    ):
        import copernicus_dem

        assumptions = radiohorizon_zones.coverage_assumptions(coverage_cpgen_config, codeplug)
        elevations = copernicus_dem.CopernicusDem(coverage_cpgen_config.copernicus_dem_config())
        all_country_repeaters = [
            repeater for _country, country_reps in country_repeaters for repeater in country_reps
        ]
        supported_country_repeaters = [
            repeater
            for repeater in all_country_repeaters
            if repeater_supported_by_model(model, repeater)
        ]
        unsupported_count = len(all_country_repeaters) - len(supported_country_repeaters)
        if unsupported_count:
            log_levels.log(
                f"[{label}] Radio Horizon: {unsupported_count} repeaters outside the device's "
                "supported bands/frequency ranges are not computed.",
                level="DEBUG",
            )
        globally_scoped = _filter_repeaters(
            supported_country_repeaters,
            codeplug.zone_filters.get("countries"), codeplug.zone_filters.get("bands"),
            codeplug.zone_filters.get("modes"), codeplug.zone_filters.get("networks"),
        )

        reachability_cache_hits = 0
        reachability_cache_misses = 0
        attenuation_cache_hits = 0
        attenuation_cache_misses = 0

        coverage_jobs: list[tuple[dict, str, str, Any, list, float, Any]] = []
        completed_zones = 0
        calculated_zones = 0
        calculation_seconds = 0.0

        def publish(event: ZoneProgress) -> None:
            if zone_progress is not None:
                zone_progress(replace(event, codeplug=label, zones_done=completed_zones,
                                      zones_total=len(coverage_jobs), zones_calculated=calculated_zones,
                                      zone_calculation_seconds=calculation_seconds))

        def coverage_for(name: str, parts, candidates: list, quality: float,
                         contained_parts=()) -> radiohorizon_zones.ZoneRepeaterResult:
            """`parts`: the zone's polygon lists - one for a geo zone, one per OV cell for
            an OV/Distrikt zone (select_repeaters_for_zone_parts(), DECISIONS #560)."""
            nonlocal reachability_cache_hits, reachability_cache_misses
            nonlocal attenuation_cache_hits, attenuation_cache_misses
            result = radiohorizon_zones.select_repeaters_for_zone_parts(
                name, parts, candidates,
                assumptions.repeater_station, assumptions.radio_station,
                assumptions.repeater_height_m, assumptions.radio_height_m,
                elevations, coverage_cpgen_config.cache_dir,
                minimum_quality_percent=quality,
                # select_repeaters_for_zone() already classifies/gates its own progress
                # messages (DEBUG/WARNING) against the process-wide log level - this just
                # relays whatever it decided to send, unconditionally.
                progress=lambda message: print(f"[{label}] {message}"),
                phase_progress=lambda event: publish(replace(event, zone=name)),
                cancel_event=cancel_event, contained_parts=contained_parts,
                radio_powers_w=assumptions.radio_powers_w,
            )
            reachability_cache_hits += int(result.cache_hit)
            reachability_cache_misses += int(not result.cache_hit)
            attenuation_cache_hits += result.cached_link_count
            attenuation_cache_misses += result.calculated_link_count
            log_levels.log(
                f"[{label}] Cache hit rate after zone {name}: repeater reachability "
                f"{radiohorizon_zones.cache_hit_summary(reachability_cache_hits, reachability_cache_misses)}; "
                f"path loss values "
                f"{radiohorizon_zones.cache_hit_summary(attenuation_cache_hits, attenuation_cache_misses)}.",
                level="DEBUG",
            )
            return result

        filters = codeplug.zone_filters

        def rank_zone(request) -> dict[int, tuple[float, float]] | None:
            parts = ([radiohorizon_zones.geo_zone_polygons(request.spec)] if request.spec is not None
                     else [list(part) for part in request.parts if part])
            try:
                shares = radiohorizon_zones.coverage_shares(
                    parts, request.repeaters, assumptions.repeater_station, assumptions.radio_station,
                    assumptions.repeater_height_m, assumptions.radio_height_m, elevations,
                    coverage_cpgen_config.cache_dir,
                    minimum_quality_percent=float(filters.get("coverage_min_quality_percent", 50.0)),
                    progress=lambda message: print(f"[{label}] Zone {request.name}: {message}"),
                    cancel_event=cancel_event, radio_powers_w=assumptions.radio_powers_w,
                )
            except radiohorizon_zones.ZoneCheckCancelled:
                raise
            except Exception as exc:  # ranking is best effort: the cut falls back to distance
                print(f"[{label}] Zone {request.name}: coverage share not computed ({exc}); cut by distance.")
                return None
            if shares is None:
                return None
            return {id(repeater): shares[key] for repeater in request.repeaters
                    if (key := radiohorizon_zones.coverage_share_key(repeater)) in shares}

        # A second build (countries cut) asks for the same zones and repeaters again.
        ranked: dict[tuple, dict[int, tuple[float, float]] | None] = {}

        def rank_zone_once(request) -> dict[int, tuple[float, float]] | None:
            key = (request.name, frozenset(id(repeater) for repeater in request.repeaters))
            if key not in ranked:
                ranked[key] = rank_zone(request)
            return ranked[key]

        zone_ranking = rank_zone_once
        # Owner: a geo zone reuses the OV cells lying inside it (their own and the shipped
        # verdicts) - radiohorizon_zones.select_repeaters_for_zone(), DECISIONS #576.
        ov_cell_parts: list = []
        if ov_sites and any(spec.enabled for spec in geo_zone_specs):
            _groups, all_cells, _names, _distrikte, _sites = _dok_group_data([], ov_sites, [])
            ov_cell_parts = dok_zone_cell_parts(sorted(all_cells), all_cells)
        for spec in geo_zone_specs:
            quality = config.zone_coverage_quality(filters, "geo", spec.name)
            if not spec.enabled or quality is None:
                continue
            scoped = _filter_repeaters(
                globally_scoped, None, spec.bands, spec.modes, spec.networks
            )
            coverage_jobs.append((geo_zone_extra_repeaters, spec.name,
                f"GEO: {spec.name}", [radiohorizon_zones.geo_zone_polygons(spec)], scoped, quality,
                ov_cell_parts))

        selected_ov_doks = set(codeplug.zone_filters.get("dok_zones") or ())
        selected_distrikte = set(codeplug.zone_filters.get("dok_distrikt_zones") or ())
        if selected_ov_doks or selected_distrikte:
            _groups, cells, names, distrikte, _sites = _dok_group_data([], ov_sites, [])
            # A DOK zone with neighbours covers their merged area (codeplug.dok_zone_members()).
            members = dok_zone_members(
                {str(dok) for dok in selected_ov_doks}, dok_neighbor_degree(filters), ov_sites, cells,
            )
            for dok in sorted(selected_ov_doks):
                # One part per OV cell, not the merged outline: each cell's result is shared
                # by every neighbour degree, neighbouring OV zone and Distrikt (#560).
                parts = dok_zone_cell_parts(members[dok], cells)
                quality = config.zone_coverage_quality(filters, "dok", dok)
                if parts and quality is not None:
                    coverage_jobs.append((dok_zone_extra_repeaters, dok,
                        f"DOK: {dok} {names.get(dok, '')}".strip(), parts, globally_scoped, quality, ()))
            for distrikt in sorted(selected_distrikte):
                quality = config.zone_coverage_quality(filters, "distrikt", distrikt)
                if quality is None:
                    continue
                parts = dok_zone_cell_parts(
                    [dok for dok in cells if distrikte.get(dok) == distrikt], cells,
                )
                if parts:
                    coverage_jobs.append((dok_distrikt_zone_extra_repeaters, distrikt,
                        f"Distrikt: {distrikt}", parts, globally_scoped, quality, ()))

        publish(ZoneProgress("zones", status="waiting"))
        codeplug.coverage_notes = {}
        # Owner: how many candidates the shipped DOK list does not cover, per zone and for
        # the codeplug (radiohorizon_zones.unshipped_summary(), DECISIONS #580).
        unshipped_all: list = []
        for target, key, name, parts, candidates, quality, contained in coverage_jobs:
            publish(ZoneProgress("zone", zone=name))
            if coverage_cpgen_config.log_level == "DEBUG":
                print(f"[{label}] Zone {completed_zones + 1}/{len(coverage_jobs)}: {name}")
            zone_started = time.monotonic()
            try:
                result = coverage_for(name, parts, candidates, quality, contained)
                target[key] = list(result.repeaters)
            except Exception:
                publish(ZoneProgress("zone", zone=name, status="error"))
                raise
            if result.shipped_verdict_count:
                # Owner: where the result comes from is shown in the log and the zone's
                # tooltip only (DECISIONS #561).
                log_levels.log(
                    f"[{label}] Zone {name}: {result.shipped_verdict_count} repeater verdicts "
                    f"from the shipped DOK list (as of {result.shipped_as_of}).",
                    level="INFO",
                )
                codeplug.coverage_notes[key] = i18n.message(
                    "Erreichbarkeit von {count} Relais aus der mitgelieferten DOK-Liste "
                    "(Stand {date}).",
                    count=result.shipped_verdict_count, date=result.shipped_as_of,
                )
            unshipped_text = radiohorizon_zones.unshipped_summary(result.unshipped_repeaters)
            if unshipped_text is not None:
                unshipped_all.extend(result.unshipped_repeaters)
                log_levels.log(f"[{label}] Zone {name}: {i18n.render(unshipped_text, translate=i18n.english)}",
                               level="INFO")
            if (not result.cache_hit and result.support_point_count > 0
                    and result.outside_candidate_count > 0):
                calculated_zones += 1
                calculation_seconds += time.monotonic() - zone_started
            completed_zones += 1
            publish(ZoneProgress("zone", zone=name, status="done"))
        unshipped_text = radiohorizon_zones.unshipped_summary(unshipped_all)
        if unshipped_text is not None:
            log_levels.log(f"[{label}] All zones: {i18n.render(unshipped_text, translate=i18n.english)}",
                           level="INFO")
    elif zone_progress is not None:
        zone_progress(ZoneProgress("zones", codeplug=label, status="done"))

    pinned_repeaters = _pin_manual_channels(
        manual_channels_config,
        [repeater for _country, country_reps in country_repeaters for repeater in country_reps],
        {"geo": geo_zone_extra_repeaters, "dok": dok_zone_extra_repeaters,
         "distrikt": dok_distrikt_zone_extra_repeaters},
        label,
    )

    # A country dropped for capacity (see below) whose own geo-zone-matched
    # repeaters are kept anyway.
    geo_only_repeaters: list[tuple[str, list]] = []
    known_repeaters = [repeater for _, reps in country_repeaters for repeater in reps]

    def _try_generate() -> bool:
        combined = (
            [repeater for _, country_reps in country_repeaters for repeater in country_reps]
            + [repeater for _, geo_reps in geo_only_repeaters for repeater in geo_reps]
        )
        try:
            codeplug.generate_zones(
                model, combined + hotspot_repeaters, ov_channels=ov_channels, ov_sites=ov_sites,
                cept_frequencies_data=cept_frequencies_data,
                geo_zone_extra_repeaters=geo_zone_extra_repeaters,
                dok_zone_extra_repeaters=dok_zone_extra_repeaters,
                dok_distrikt_zone_extra_repeaters=dok_distrikt_zone_extra_repeaters,
                zone_ranking=zone_ranking, pinned_repeaters=pinned_repeaters,
                known_repeaters=known_repeaters,
                no_country_zone_countries=[country for country, _ in geo_only_repeaters],
                cancel_check=lambda: _raise_if_cancelled(cancel_event),
                **{key: value for key, value in codeplug.zone_filters.items() if key != "exclude_repeaters"}
            )
            return True
        except (CodeplugError, GeoZoneCapacityError, TypeError) as exc:
            message = f"[{label}] zone generation failed: {exc}"
            print(message, file=sys.stderr)
            # Only the LAST attempt's own message matters to a caller - the capacity step below
            # can call this again with fewer countries, and an
            # earlier attempt's own failure is moot the moment a later one succeeds (or, if
            # every attempt failed, only the final one - with the least generous country
            # selection - is what actually made this codeplug fail overall).
            if failure_messages is not None:
                failure_messages.append(message)
            return False

    if zone_progress is not None:
        zone_progress(ZoneProgress(BUILD_PHASE, codeplug=label))
    generation_ok = _try_generate()
    configured_countries = list(country_repeaters)
    dropped_countries: list[str] = []
    reduced_countries: list[str] = []

    def _over() -> bool:
        return len(codeplug.channels) > model.max_channels or len(codeplug.zones) > model.max_zones

    # Over the radio's channel or zone limit: countries are cut to the repeaters their
    # geo/DOK/Distrikt/hotspot zones hold. Cutting a country frees exactly the channels only
    # its country zones hold and those zones (Codeplug.country_zone_usage); every other zone
    # stays as it is. So one build tells what every selection of countries needs, and the
    # codeplug is built once more with the selection that fits - not once per country cut and
    # once per country taken back, which took over 20 builds of minutes each (DECISIONS #686).
    # Selection: whole countries in the order of the configured list, each one that still
    # fits (what cutting from the end and trying each again came to, #590).
    if generation_ok and _over():
        usage = dict(codeplug.country_zone_usage)
        base_channels = len(codeplug.channels) - sum(channels for channels, _zones in usage.values())
        base_zones = len(codeplug.zones) - sum(zones for _channels, zones in usage.values())
        # Who is in a zone other than a country zone stays, whatever put it there - with the
        # coverage check off, a DOK zone's own members are in no extra list.
        kept_ids = {
            id(repeater) for extras in (geo_zone_extra_repeaters, dok_zone_extra_repeaters,
                                        dok_distrikt_zone_extra_repeaters)
            for members in extras.values() for repeater in members
        } | {
            id(repeater) for spec in geo_zone_specs
            for repeater in _repeaters_in_geo_zone(known_repeaters, spec)
        } | {
            id(channel.repeater) for zone in codeplug.zones
            if not zone.name.startswith(COUNTRY_ZONE_NAME_MARKER) for channel in zone.channels
        }
        if not usage:
            print(f"[{label}] over the radio limits without any country zone: cutting countries "
                  "cannot help, not tried.")
        tried = [[country for country, _ in configured_countries]]
        while usage and generation_ok and _over():
            whole = _countries_that_fit(
                [country for country, _ in configured_countries], usage,
                model.max_channels - base_channels, model.max_zones - base_zones,
            )
            # A selection built before did not fit, so its count was off by something
            # unforeseen: give up its last country with zones instead of standing still.
            while whole in tried and (paying := [c for c in whole if normalize_country(c) in usage]):
                whole.remove(paying[-1])
            if whole in tried:
                break  # the other zones alone are too much: _check_device_limits() refuses
            tried.append(whole)
            country_repeaters[:] = [entry for entry in configured_countries if entry[0] in whole]
            geo_only_repeaters.clear()
            dropped_countries, reduced_countries = [], []
            for country, reps in configured_countries:
                if country in whole:
                    continue
                kept_reps = [repeater for repeater in reps if id(repeater) in kept_ids]
                if kept_reps:
                    geo_only_repeaters.append((country, kept_reps))
                (reduced_countries if kept_reps else dropped_countries).append(country)
            _raise_if_cancelled(cancel_event)
            print(f"[{label}] over the radio limits ({len(codeplug.channels)}/{model.max_channels} channels, "
                  f"{len(codeplug.zones)}/{model.max_zones} zones): keeping {', '.join(whole) or 'no country'} "
                  "whole, building once more …")
            generation_ok = _try_generate()
            # What the build really needed, should it differ from the count.
            real = codeplug.country_zone_usage
            base_channels = max(base_channels, len(codeplug.channels) - sum(c for c, _z in real.values()))
            base_zones = max(base_zones, len(codeplug.zones) - sum(z for _c, z in real.values()))
            usage.update(real)
    if zone_progress is not None:
        zone_progress(ZoneProgress(BUILD_PHASE, codeplug=label, status="done"))

    if not generation_ok:
        return None

    codeplug.capacity_reduced_countries = list(reduced_countries)
    codeplug.capacity_dropped_countries = list(dropped_countries)
    if dropped_countries or reduced_countries:
        kept = ", ".join(country for country, _ in country_repeaters) or "(none)"
        print(f"[{label}] countries in: {kept}")
        if dropped_countries:
            print(
                f"[{label}] countries out (didn't fit {model.name}'s {model.max_channels}-channel / "
                f"{model.max_zones}-zone limit): {', '.join(dropped_countries)}"
            )
        if reduced_countries:
            print(
                f"[{label}] countries reduced to the repeaters of their geo/DOK/Distrikt zones (didn't fit {model.name}'s "
                f"{model.max_channels}-channel / {model.max_zones}-zone limit otherwise): {', '.join(reduced_countries)}"
            )
    return sum(len(country_reps) for _, country_reps in country_repeaters) + sum(
        len(geo_reps) for _, geo_reps in geo_only_repeaters
    )


def _countries_that_fit(countries: list[str], usage: dict[str, tuple[int, int]],
                        free_channels: int, free_zones: int) -> list[str]:
    """The countries to keep whole: in list order, each one whose own country zones
    (`usage`: Codeplug.country_zone_usage) still fit into the free channels and zones. A
    country without country zones costs nothing and stays."""
    kept = []
    for country in countries:
        channels, zones = usage.get(normalize_country(country), (0, 0))
        if (channels, zones) == (0, 0) or (channels <= free_channels and zones <= free_zones):
            kept.append(country)
            free_channels -= channels
            free_zones -= zones
    return kept


def _pin_manual_channels(
    config: manual_channels.ManualChannelsConfig, pool: list, targets: dict[str, dict[str, list]], label: str,
) -> list:
    """Adds each manual channel pinned to zones (ManualChannelSpec.zones) to those zones'
    extra members and returns the pinned repeaters (generate_zones() never cuts them,
    DECISIONS #643). Uses the pool's own object - the extra members must be in the
    repeaters passed to generate_zones(); a channel outside the codeplug's countries (or
    excluded) has none and is reported instead."""
    pinned: list = []
    for spec in config.channels:
        refs = [ref for ref in map(manual_channels.parse_zone_ref, spec.zones) if ref is not None]
        if spec.call_frequency or not refs:
            continue
        match = repeaters._find_match(pool, spec.to_repeater())
        if match is None:
            print(f"[{label}] manual channel {spec.callsign!r}: not among the codeplug's repeaters "
                  f"(country {spec.country!r} not configured, or excluded) - not pinned to its zones.")
            continue
        for kind, key in refs:
            bucket = targets[kind].setdefault(key, [])
            if all(member is not match for member in bucket):
                bucket.append(match)
        pinned.append(match)
    return pinned


class AssemblyFailed(RuntimeError):
    """A codeplug could not be assembled for a handled reason (unknown manufacturer/model,
    zone generation failed) - `message` is the exact line main() marks as the failure
    (None: nothing specific), `printed` whether it already reached the log."""

    def __init__(self, message: str | None, printed: bool = False):
        self.message = message
        self.printed = printed
        super().__init__(message or "codeplug assembly failed")


@dataclass
class GenerationContext:
    """Everything shared by every codeplug of one run (sources, catalogs, static data) -
    loaded once by generation_context(), used by main() and by codeplug_advisor.py's
    simulations, so a simulation builds exactly what a real run would."""

    cpgen_config: "config.CpgenConfig"
    repeater_sources: list
    brandmeister_config: Any
    brandmeister_client: Any
    radioid_config: Any
    talkgroup_catalog: Any
    geoapi_world_client: Any
    ov_sites: list
    ov_channels: list
    cept_frequencies_data: Any


def generation_context(cpgen_config: "config.CpgenConfig") -> GenerationContext:
    repeater_sources = cpgen_config.repeater_sources()
    brandmeister_config = cpgen_config.brandmeister_config()
    brandmeister_client = brandmeister.Brandmeister(brandmeister_config)
    print("[FOREGROUND | GENERAL] Loading BrandMeister talkgroup catalog …")
    talkgroup_catalog = brandmeister_client.get_talkgroups()
    ov_sites, ov_channels = _load_ov_data()
    return GenerationContext(
        cpgen_config=cpgen_config,
        repeater_sources=repeater_sources,
        brandmeister_config=brandmeister_config,
        brandmeister_client=brandmeister_client,
        radioid_config=cpgen_config.radioid_config(),
        talkgroup_catalog=talkgroup_catalog,
        geoapi_world_client=geoapi_world.GeoApiWorld(cpgen_config.geoapi_world_config()),
        ov_sites=ov_sites,
        ov_channels=ov_channels,
        cept_frequencies_data=_load_cept_frequencies(),
    )


# Next to the PDF, never in the zip: what the PDF was rendered from (_pdf_fingerprint()).
PDF_FINGERPRINT_FILENAME = ".pdf-source.sha256"


class _PdfKept(Exception):
    """The existing PDF still matches (_pdf_unchanged()) - skips the rendering block."""


def _pdf_fingerprint(snapshot: dict[str, Any], map_provider: str) -> str:
    """Everything the PDF shows: the view snapshot (without the hash of the whole config
    file, which changes with any other codeplug's edit), the map type, and the renderer
    (its source where readable, else the app version) so an update re-renders it."""
    stable = {key: value for key, value in snapshot.items() if key != "source_config_sha256"}
    digest = hashlib.sha256()
    digest.update(json.dumps(stable, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8"))
    digest.update(f"\n{map_provider}\n{config.APP_VERSION}\n".encode("utf-8"))
    try:
        digest.update(Path(codeplug_pdf.__file__).read_bytes())
    except (OSError, TypeError):
        pass
    return digest.hexdigest()


def _pdf_unchanged(files_dir: Path, pdf_filename: str, fingerprint: str) -> bool:
    try:
        recorded = (files_dir / PDF_FINGERPRINT_FILENAME).read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return recorded == fingerprint and (files_dir / pdf_filename).is_file()


def _write_pdf_fingerprint(files_dir: Path, fingerprint: str) -> None:
    try:
        (files_dir / PDF_FINGERPRINT_FILENAME).write_text(fingerprint + "\n", encoding="utf-8")
    except OSError:
        pass  # only costs a re-render next time


def _raise_if_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise radiohorizon_zones.ZoneCheckCancelled("generation cancelled")


def _assign_automatic_power(ctx: GenerationContext, codeplug, model, label: str,
                            cancel_event: threading.Event | None) -> None:
    import copernicus_dem

    def check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise radiohorizon_zones.ZoneCheckCancelled()

    tx_power.assign_automatic_levels(
        codeplug, model, radiohorizon_zones.coverage_assumptions(ctx.cpgen_config, codeplug),
        copernicus_dem.CopernicusDem(ctx.cpgen_config.copernicus_dem_config()),
        lambda message: print(f"[{label}] {message}"), check_cancel)


def assemble_codeplug(
    ctx: GenerationContext, backend_config, codeplug, label: str, *,
    live_extras: bool = True,
    with_coverage: bool = True,
    collect_all_repeaters: list | None = None,
    cancel_event: threading.Event | None = None,
    zone_progress: ProgressSink | None = None,
):
    """Build one codeplug up to (not including) the device-limit check and file writing:
    channels, zones, roaming, contacts/talkgroups, the manufacturer's own files. Returns
    (codeplug, model, total_repeaters); raises AssemblyFailed for a handled failure.

    Shared by main() and codeplug_advisor.simulate() - one assembly path, so a simulated
    proposal shows the numbers a real run would produce. `live_extras=False` (simulation)
    skips the per-repeater live BrandMeister lookups (cluster roaming zones, static
    talkgroups, heard contacts), which can take minutes and are not what a proposal changes;
    their counts are then missing from the result. `with_coverage=False` skips the Radio
    Horizon expansion (geometric zone members only)."""
    builder_cls = BUILDERS.get(codeplug.manufacturer)
    if builder_cls is None:
        raise AssemblyFailed(
            f"[{label}] unknown manufacturer {codeplug.manufacturer!r}; "
            f"supported: {', '.join(sorted(BUILDERS))}"
        )
    try:
        model = backend_config.resolved_model()
        backend_config.resolved_callsign()
        backend_config.resolved_device_id()
    except BUILDER_ERRORS as exc:
        raise AssemblyFailed(f"[{label}] {exc}") from exc
    # A blank callsign is a valid SWL (Short Wave Listener, no license) profile,
    # same as an explicit "SWL" - normalized here so it never flows downstream as an
    # empty string (output filenames, RadioIDList.CSV's own "Name" column, ...).
    if not codeplug.callsign.strip():
        codeplug.callsign = "SWL"

    print(f"[{label}] Resolving DMR IDs and manual contacts …")
    radioid_client = radioid.Radioid(ctx.radioid_config)
    codeplug.available_dmr_ids = _resolve_own_dmr_ids(radioid_client, codeplug.callsign)
    if "NXDN" in getattr(model, "modes", ()):
        codeplug.available_nxdn_ids = _resolve_own_nxdn_ids(radioid_client, codeplug.callsign)
        if codeplug.nxdn_id is None and codeplug.available_nxdn_ids:
            codeplug.nxdn_id = codeplug.available_nxdn_ids[0]
    codeplug.resolved_contacts = _resolve_contacts(codeplug.contacts, radioid_client, label)
    _add_service_contacts(codeplug, model)

    print(f"[{label}] Generating channels and zones …")
    zone_failure_messages: list[str] = []
    total_repeaters = build_codeplug_channels(
        codeplug, model, ctx.repeater_sources, ctx.brandmeister_config,
        ctx.geoapi_world_client, ctx.ov_channels, ctx.ov_sites, ctx.cept_frequencies_data, label,
        collect_all_repeaters=collect_all_repeaters,
        coverage_cpgen_config=ctx.cpgen_config if with_coverage else None,
        cancel_event=cancel_event,
        zone_progress=zone_progress,
        failure_messages=zone_failure_messages,
    )
    if total_repeaters is None:
        # The LAST entry is the one that actually made this codeplug fail overall -
        # see build_codeplug_channels()'s own _try_generate()/retry-loop docstring on
        # why an earlier attempt's own failure doesn't count once a later one runs.
        raise AssemblyFailed(zone_failure_messages[-1] if zone_failure_messages else None, printed=True)
    _apply_dmr_id_policy(codeplug, label)
    _apply_default_aprs_talkgroup(codeplug, label)
    if with_coverage and codeplug.tx_power == tx_power.AUTOMATIC:
        _assign_automatic_power(ctx, codeplug, model, label, cancel_event)
    print(f"[{label}] Zones done; building contacts and talkgroups …")

    for adjustment in codeplug.geo_zone_adjustments:
        print(f"[{label}] {adjustment.text}")

    # Explicitly requested: GPSRoaming.CSV's own radius values are meaningless
    # unless the radio's own "Optional Settings > GPS Ranging > Distance Unit" is
    # set to metric - CPS/the radio would otherwise interpret the SAME number as
    # e.g. feet/miles instead. Only relevant for AnyTone (getattr - GPS Roaming is
    # AnyTone-only, see codeplug._build_gps_roaming_zones()'s own docstring), and
    # only when any GPS roaming zone was actually generated.
    if codeplug.manufacturer == "Anytone" and codeplug.gps_roaming_zones:
        print(
            f"[{label}] {len(codeplug.gps_roaming_zones)} GPS roaming zones (GPSRoaming.CSV) generated - "
            f"in CPS, 'Optional Settings > GPS Ranging' must have 'Distance Unit' set to 'metric', "
            f"otherwise the radius is misinterpreted."
        )

    brandmeister_client = ctx.brandmeister_client
    talkgroup_catalog = ctx.talkgroup_catalog
    # 8 ("Regional"/Cluster) and 9 ("Local") are DMR-MARC/BrandMeister-wide standard
    # talkgroups nearly every repeater carries statically - always pinned, on top of
    # whatever "talkgroups:" itself configures, plus every geo-zone repeater's own
    # actual static talkgroups (read live from BrandMeister - see
    # _collect_geo_zone_static_talkgroups()). Only possible now, after generate_zones()
    # has populated codeplug.zones with the final geo-zone membership.
    if live_extras and zone_progress is not None:
        zone_progress(ZoneProgress(CONTACTS_PHASE, codeplug=label))
    if live_extras:
        # Owner: a manual generation hung on "Warte, bis die Hintergrund-Generierung ...
        # angehalten hat" with the background job at "Zone 57/57" - these per-repeater live
        # BrandMeister/radioid.net lookups ran without the cancel event, so an interrupted
        # background run finished them all first. Both loops stop on the event; the run
        # then ends here instead of writing a codeplug with half the contacts.
        cluster_roaming_zones = _build_cluster_roaming_zones(codeplug, model, brandmeister_client, label)
        codeplug.add_cluster_roaming_zones(cluster_roaming_zones, model)
        _raise_if_cancelled(cancel_event)
        static_talkgroup_sources, repeater_device_names, active_usage = _collect_geo_zone_static_talkgroups(
            codeplug.zones, brandmeister_client, label, cancel_event=cancel_event
        )
        _raise_if_cancelled(cancel_event)
        static_talkgroup_sources = drop_rare_talkgroups(
            codeplug, model, static_talkgroup_sources, active_usage, label
        )
        add_heard_contacts(
            codeplug, model, static_talkgroup_sources, brandmeister_client, radioid_client, label,
            cancel_event=cancel_event,
        )
        _raise_if_cancelled(cancel_event)
    else:
        static_talkgroup_sources, repeater_device_names = {}, {}
    # A catalog-less static TG that's actually a known repeater's own device ID
    # (repeater_device_names) skips the radioid.net user-ID lookup entirely - both
    # a wasted network call and a worse name than the repeater's own real callsign.
    radioid_talkgroup_names = _radioid_talkgroup_names(
        set(static_talkgroup_sources) - set(repeater_device_names), talkgroup_catalog, radioid_client,
        cancel_event,
    ) if live_extras else {}
    _raise_if_cancelled(cancel_event)
    if live_extras and zone_progress is not None:
        zone_progress(ZoneProgress(CONTACTS_PHASE, codeplug=label, status="done"))
    pinned_talkgroups = list(codeplug.talkgroups) + [8, 9] + sorted(static_talkgroup_sources)
    pinned_talkgroup_names = _talkgroup_names(
        pinned_talkgroups,
        talkgroup_catalog,
        label,
        numeric_fallback_sources=static_talkgroup_sources,
        fallback_names={**radioid_talkgroup_names, **repeater_device_names},
    )
    codeplug.resolved_talkgroups = _resolve_talkgroups(
        pinned_talkgroups,
        talkgroup_catalog,
        label,
        talkgroup_budget(codeplug, model, pinned_talkgroup_names),
        catalog_mccs=talkgroup_mccs(codeplug),
        resolved_names=pinned_talkgroup_names,
    )
    codeplug_module.attach_channel_contacts(codeplug)
    # See Codeplug.pinned_talkgroup_ids/manual_talkgroup_ids' own docstrings - used by
    # codeplug.build_receive_group_lists() (the "Brandmeister Pinned"/"Brandmeister
    # Pinned TS2"/"Brandmeister manual" receive-group lists). Reuse the already-
    # resolved pinned map so missing-name warnings cannot repeat; the manual subset
    # is classified silently because its diagnostics were already emitted above.
    codeplug.pinned_talkgroup_ids = set(pinned_talkgroup_names)
    codeplug.manual_talkgroup_ids = set(
        _talkgroup_names(codeplug.talkgroups, talkgroup_catalog, label, warn=False)
    )
    codeplug.resolved_default_talkgroup = _resolve_default_talkgroup(
        codeplug.default_talkgroup,
        pinned_talkgroups,
        talkgroup_catalog,
        label,
        resolved_names=pinned_talkgroup_names,
    )

    print(f"[{label}] Generating device files …")
    codeplug = builder_cls(backend_config).build_codeplug(codeplug)
    return codeplug, model, total_repeaters


def main(
    output_dir: Path | None = None, ignore_codeplug_overrides: bool | None = None,
    config_path: Path | None = None, only: str | None = None,
    zone_progress: ProgressSink | None = None,
    cancel_event: threading.Event | None = None,
) -> int:
    """_generate_all() with one merged repeater list per country for the whole run: several
    codeplugs over the same countries merged each country again (DECISIONS #570)."""
    if _COUNTRY_REPEATER_MEMO.get() is not None:
        return _generate_all(output_dir, ignore_codeplug_overrides, config_path, only, zone_progress, cancel_event)
    with country_repeater_memo({}):
        return _generate_all(output_dir, ignore_codeplug_overrides, config_path, only, zone_progress, cancel_event)


def _generate_all(
    output_dir: Path | None = None, ignore_codeplug_overrides: bool | None = None,
    config_path: Path | None = None, only: str | None = None,
    zone_progress: ProgressSink | None = None,
    cancel_event: threading.Event | None = None,
) -> int:
    """Build every configured codeplug. `output_dir` defaults to the configured
    `output_dir:` (or `~/Documents/cpgen-Radio` when absent) and is the base for each
    "<name>.zip" and "<name>/" files directory. Passing a custom `output_dir` is how a
    caller other than this module's own default (e.g. config_gui.py's "generate" button)
    places the generated files somewhere other than the configured directory.
    `ignore_codeplug_overrides` (default None): passed straight through to
    config.CpgenConfig.codeplugs(); None (the plain CLI's own default) instead derives it
    from the loaded config's own "expert_mode" field (config_gui.py's "Expert-Modus"
    checkbox - not True/False here means "on"/"off" wasn't given explicitly by a caller),
    so a plain `python cpgen.py` run honors the same setting the GUI would have saved.
    config_gui.py's own GenerationWorker still passes it explicitly (the live, possibly
    not-yet-saved checkbox state at the moment "Generieren" was clicked). `config_path`
    (default None, meaning config.USER_CONFIG_PATH - the plain CLI's own behavior)
    generates from a DIFFERENT config file - config_gui.py's own GenerationWorker passes
    whichever file is actually open in the editor, so "Codeplugs generieren" always builds
    from what's on screen, not silently from USER_CONFIG_PATH regardless. Also the file
    _write_back_geo_zone_radius() below writes any auto-shrunk geo-zone radius back into,
    so a write-back always lands in the same file generation itself just read.

    `only` (default None, meaning every configured codeplug): restricts this run to just the
    one codeplug whose own "<callsign>-<device_id>" name (same format as each codeplug's own
    label below, and config_gui.py's own CodeplugsEditor._tab_title()/current_names()) equals
    this - config_gui.py's own tab context menu passes it ("Nur diesen Codeplug erzeugen").
    Every other configured codeplug is skipped outright: not fetched, not built, its own
    files_dir/zip on disk untouched either way. If nothing matches, prints a message and
    returns 1, the same "nothing to do" outcome as an empty "codeplugs:" list."""
    resolved_config_path = config_path or config.USER_CONFIG_PATH
    cpgen_config = config.CpgenConfig.load(resolved_config_path)
    # Governs every log_levels.log()/warnings.warn() call for the rest of this run (a
    # process-wide setting - see log_levels.py's own docstring) - set once here, right after
    # loading the config this run actually uses, so it's in effect before any of
    # build_codeplug_channels()'s own generation work below starts logging anything.
    log_levels.set_log_level(cpgen_config.log_level)
    for line in (i18n.render(m, i18n.english) for m in bandplan.config_overrides(cpgen_config.bandplan_settings)):
        warnings.warn(f"Band plan changed/extended in the configuration: {line}")
    base_dir = output_dir or cpgen_config.output_dir
    if ignore_codeplug_overrides is None:
        ignore_codeplug_overrides = not cpgen_config.expert_mode
    codeplugs = cpgen_config.codeplugs(ignore_overrides=ignore_codeplug_overrides)
    if not codeplugs:
        print(
            "No codeplugs configured. Add an 'anytone:' or 'codeplugs:' section to cpgen-config.yaml.",
            file=sys.stderr,
        )
        return 1
    if only is not None:
        codeplugs = [
            (backend_config, codeplug) for backend_config, codeplug in codeplugs
            if f"{codeplug.callsign or '?'}-{codeplug.device_id or '?'}" == only
        ]
        if not codeplugs:
            print(f"No codeplug named {only!r} found in {resolved_config_path}.", file=sys.stderr)
            return 1

    # Same for every codeplug (not derived from any codeplug's own config), so loaded once
    # here rather than inside the per-codeplug loop below.
    ctx = generation_context(cpgen_config)

    exit_code = 0
    written_folders: dict[str, str] = {}
    for backend_config, codeplug in codeplugs:
        # `cancel_event`: the GUI's generation window was closed. Stop before the next
        # codeplug; build_codeplug_channels() itself raises ZoneCheckCancelled mid-codeplug.
        if cancel_event is not None and cancel_event.is_set():
            return 1
        codeplug_label = f"{codeplug.callsign or '?'}-{codeplug.device_id or '?'}"
        label = f"FOREGROUND | {codeplug_label}"
        if not is_safe_output_name(codeplug.folder_name):
            # Checked before anything is written or deleted: a shared config with a callsign
            # like "x" and device ID "/../.." would otherwise empty a folder outside output_dir.
            print(
                f"[{label}] callsign/device ID {codeplug.name!r} cannot be a folder name "
                f"(no '..', not only dots or spaces); codeplug skipped.",
                file=sys.stderr,
            )
            exit_code = 1
            continue
        if codeplug.folder_name in written_folders:
            # "A/B" and "A-B" share one folder (output_folder_name()): the later one would
            # silently overwrite the first one's files.
            print(
                f"[{label}] callsign/device ID {codeplug.name!r} gives the same folder name "
                f"{codeplug.folder_name!r} as {written_folders[codeplug.folder_name]!r}; codeplug skipped.",
                file=sys.stderr,
            )
            exit_code = 1
            continue
        written_folders[codeplug.folder_name] = codeplug.name

        # Captures everything printed/warned while generating THIS codeplug (via _TeeStream,
        # which also still forwards to the real stdout/stderr - a CLI run keeps seeing output
        # live, exactly as before) into its own generate.log, written out below either next
        # to its CSVs (success) or as the sole survivor in its files_dir (failure) - see
        # `success`'s use in the finally block.
        log_buffer = io.StringIO()
        original_stdout, original_stderr = sys.stdout, sys.stderr
        sys.stdout = _TeeStream(original_stdout, log_buffer)
        sys.stderr = _TeeStream(original_stderr, log_buffer)
        files_dir = base_dir / codeplug.folder_name
        output_path = base_dir / f"{codeplug.folder_name}.zip"
        success = False
        # Set only when a failure happens AFTER build_codeplug() has already populated
        # codeplug.zones/.channels/.device_type (currently just the CodeplugLimitError
        # branch below) - _build_view_snapshot() needs all three, so an earlier failure
        # (e.g. generate_zones() itself raising CodeplugError, before any of that exists)
        # simply has nothing to compute statistics from and leaves this None. See
        # _write_failure_log()'s own docstring for what happens with either value.
        failure_snapshot: dict[str, Any] | None = None
        # The exact text of whichever print() below actually aborts this codeplug - passed to
        # _write_failure_log() so it can mark exactly that (see FATAL_ERROR_MARKER/that
        # function's own docstring) instead of leaving config_gui.py to guess which part of
        # the free-text log is the real failure.
        failure_message: str | None = None
        cancelled = False
        try:
            print(f"[{label}] Generation started.")
            try:
                codeplug, model, total_repeaters = assemble_codeplug(
                    ctx, backend_config, codeplug, label,
                    cancel_event=cancel_event, zone_progress=zone_progress,
                )
            except AssemblyFailed as exc:
                failure_message = exc.message
                if failure_message and not exc.printed:
                    print(failure_message, file=sys.stderr)
                exit_code = 1
                continue
            if codeplug.geo_zone_adjustments:
                _write_back_geo_zone_radius(cpgen_config, codeplug, label, resolved_config_path)
            # Not a manufacturer of its own - an alternate rendering of this SAME already-
            # built codeplug (same channels/zones/contacts/roaming, already sized for `model`
            # by build_codeplug() above) into CPSProgrammer's own generic CSV format, written
            # into a "cpsprogrammer/" subdirectory alongside the native files - see
            # cpsprogrammer.py's own module docstring. Runs before _check_device_limits()
            # below on purpose - that check only ever refuses/discards an already-built
            # codeplug, never mutates it, so it doesn't matter which order these two run in.
            # Skipped for Hytera/VGC - their own build_codeplug() already did this itself,
            # unprefixed, as its own PRIMARY (only) output; running it again here would just
            # duplicate the same files a second time under a redundant "cpsprogrammer/" prefix.
            if codeplug.manufacturer not in NO_CPSPROGRAMMER_COPY_MANUFACTURERS:
                # OpenGD77 has no native scan-list/roaming concept, so model.max_scan_list_
                # channels/max_roaming_channels_per_zone don't exist on OpenGD77Model at all -
                # falls back to AnyTone's own real numbers in that case (see
                # cpsprogrammer.build_files()'s own docstring on why that's a reasonable
                # stand-in: CPSProgrammer's own supported targets aren't tied to cpgen's
                # "manufacturer" concept to begin with).
                codeplug.files.update(
                    cpsprogrammer.build_files(
                        codeplug,
                        model,
                        max_zone_channels=model.max_channels_per_zone,
                        max_scan_list_channels=getattr(model, "max_scan_list_channels", 105),
                        max_roaming_zone_channels=getattr(model, "max_roaming_channels_per_zone", 64),
                    )
                )

            codeplug.files.update(qdmr.build_files(codeplug))
            try:
                _check_device_limits(codeplug, model, label)
            except CodeplugLimitError as exc:
                print(f"[{label}] refusing to generate - device limits exceeded:", file=sys.stderr)
                for violation in exc.violations:
                    print(f"  - {violation}", file=sys.stderr)
                failure_message = (
                    f"[{label}] refusing to generate - device limits exceeded:\n"
                    + "\n".join(f"  - {violation}" for violation in exc.violations)
                )
                # codeplug.zones/.channels are already fully populated at this point (the
                # capacity check itself needs them) - unlike an earlier failure (e.g.
                # generate_zones() itself raising CodeplugError), there's real data to show
                # statistics from, so it's worth capturing even though the actual CSV/zip
                # output is refused. Explicitly requested: a failed generation should still
                # show whatever statistics are available, not just the log.
                try:
                    failure_snapshot = _build_view_snapshot(
                        codeplug, model, config_file_sha256(resolved_config_path)
                    )
                except Exception:  # noqa: BLE001 - best-effort only, never masks the real failure
                    failure_snapshot = None
                exit_code = 1
                continue

            files_dir.mkdir(parents=True, exist_ok=True)
            # The viewer reads this instead of rebuilding merely to populate its capacity
            # table. Add it before both write paths so directory and zip stay equivalent.
            snapshot = _build_view_snapshot(codeplug, model, config_file_sha256(resolved_config_path))
            generation_diff = codeplug_analysis.generation_diff(
                _read_previous_snapshot(files_dir), snapshot
            )
            print(f"[{label}] {codeplug_analysis.generation_diff_summary(generation_diff)}")
            if generation_diff is not None:
                codeplug.files[GENERATION_DIFF_FILENAME] = json.dumps(
                    generation_diff, ensure_ascii=False, indent=2
                ).encode("utf-8")
            codeplug.files[VIEW_SNAPSHOT_FILENAME] = json.dumps(
                snapshot, ensure_ascii=False, indent=2
            ).encode("utf-8")
            sources_text = repeater_source_registry.sources_text(codeplug.channels)
            if sources_text:
                codeplug.files[repeater_source_registry.SOURCES_FILENAME] = sources_text.encode("utf-8")
            # PDF documentation is now always generated alongside the CSV/LST output and
            # included in the zip - explicitly requested, replacing the old on-demand-only
            # GUI action (config_gui.py's own Actions-tab/viewer button now just opens this
            # already-generated file - see pdf_documentation_filename()). Best-effort: a
            # failure here (e.g. no network for a first-time OSM tile/country-border fetch,
            # gracefully degrading to a plainer map rather than raising - see
            # codeplug_pdf.py's own docstring) is logged, never turns a successful CSV/zip
            # generation into a failed one. reportlab writes a PDF straight to a real path
            # (no in-memory bytes API), so it's rendered directly into files_dir and its
            # bytes then folded into codeplug.files like every other output, keeping the
            # "files_dir and zip stay equivalent" invariant the surrounding code already
            # relies on rather than special-casing the zip.
            pdf_filename = pdf_documentation_filename(codeplug.name)
            pdf_fingerprint = _pdf_fingerprint(snapshot, cpgen_config.map_provider)
            try:
                if _pdf_unchanged(files_dir, pdf_filename, pdf_fingerprint):
                    # Owner: regenerate the PDF only when what it shows changed - it is the
                    # slowest step of an unchanged run (one map page per zone).
                    print(f"[{label}] PDF documentation unchanged - kept.")
                    codeplug.files[pdf_filename] = (files_dir / pdf_filename).read_bytes()
                    raise _PdfKept
                print(f"[{label}] Generating PDF documentation …")
                pdf_progress_due = radiohorizon_zones._time_gated(LAST_HEARD_PROGRESS_INTERVAL_S)

                def pdf_progress(done: int, total: int) -> None:
                    # One map page per zone, map tiles possibly downloaded - minutes for a
                    # large codeplug, so the GUI bar and the log both show where it is.
                    if zone_progress is not None:
                        zone_progress(ZoneProgress(
                            PDF_PHASE, done=done, total=total, codeplug=label,
                            status="done" if total and done >= total else "running",
                        ))
                    if done and done < total and pdf_progress_due():
                        print(f"[{label}] PDF documentation: zone {done} of {total} …")
                    # Owner: a manual generation waited for minutes on "Warte, bis die
                    # Hintergrund-Generierung angehalten hat" while the background job drew
                    # its PDF (one map page per zone) - the cancel was checked only between
                    # zones and codeplugs.
                    if cancel_event is not None and cancel_event.is_set():
                        raise radiohorizon_zones.ZoneCheckCancelled("PDF documentation cancelled")

                if zone_progress is not None:
                    zone_progress(ZoneProgress(PDF_PHASE, codeplug=label))
                codeplug_pdf.generate_codeplug_pdf(
                    snapshot, files_dir / pdf_filename, _APP_ICON_PATH,
                    cpgen_config.cache_dir / "map_tiles" / map_tiles.provider(cpgen_config.map_provider)["cache"],
                    progress_callback=pdf_progress, map_provider=cpgen_config.map_provider,
                )
                if zone_progress is not None:
                    zone_progress(ZoneProgress(PDF_PHASE, codeplug=label, status="done"))
                codeplug.files[pdf_filename] = (files_dir / pdf_filename).read_bytes()
                _write_pdf_fingerprint(files_dir, pdf_fingerprint)
            except _PdfKept:
                pass
            except radiohorizon_zones.ZoneCheckCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - documentation is best-effort, never fatal
                print(f"[{label}] PDF documentation could not be generated: {exc}", file=sys.stderr)
            print(f"[{label}] Writing files and ZIP …")
            for filename, content in codeplug.files.items():
                path = files_dir / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)

            zip_bytes = codeplug.to_zip_bytes()
            output_path.write_bytes(zip_bytes)
            print(
                f"[{label}] {total_repeaters} repeaters -> {files_dir}/ "
                f"({len(codeplug.files)} files), {output_path} ({len(zip_bytes)} bytes)"
            )
            success = True
        except radiohorizon_zones.ZoneCheckCancelled:
            cancelled = True
            raise
        except Exception as exc:  # noqa: BLE001 - one broken codeplug must not stop the others
            # Without this, one codeplug's unexpected error (e.g. a source rejecting its API
            # token) ended the whole run: every codeplug after it was never built and its
            # folder kept an older run's output - which the viewer then showed as if it were
            # this run's failure (owner report, DECISIONS #541).
            failure_message = f"[{label}] Unexpected error:\n" + traceback.format_exc().rstrip()
            # One line live; the full traceback goes into generate.log's error block.
            print(f"[{label}] Unexpected error: {exc}", file=sys.stderr)
            exit_code = 1
        finally:
            sys.stdout, sys.stderr = original_stdout, original_stderr
            log_text = log_buffer.getvalue()
            if success:
                # Appended after the fact (rather than folded into codeplug.files up front)
                # so the log also captures that final "N repeaters -> ..." summary line -
                # the only print() in this whole iteration that happens after files_dir/the
                # zip are already written.
                (files_dir / LOG_FILENAME).write_text(log_text, encoding="utf-8")
                with zipfile.ZipFile(output_path, "a", zipfile.ZIP_DEFLATED) as zip_file:
                    zip_file.writestr(LOG_FILENAME, log_text)
            elif cancelled:
                # The generation window was closed: a stop, not a failure. The previous run's
                # files stay as they were - a failure log would replace them with an
                # "Unexpected error" traceback (owner report, DECISIONS #540).
                print(f"[{label}] Generation cancelled; previous output kept.", file=original_stderr)
            else:
                if failure_message is None and sys.exc_info()[0] is not None:
                    # An unexpected exception (a bug, not a handled CodeplugError): without this
                    # the log just stopped mid-run with nothing marking why - the traceback only
                    # went to the console, which a GUI user never sees.
                    failure_message = (
                        f"[{label}] Unexpected error:\n" + traceback.format_exc().rstrip()
                    )
                _write_failure_log(
                    base_dir, codeplug.name, log_text, snapshot=failure_snapshot,
                    error_message=failure_message,
                )

    return exit_code


def cli(argv: list[str] | None = None) -> int:
    """Command line of `python cpgen.py` and the packaged `cpgen-cli` (build_portable.py);
    without arguments the same run as always (configured codeplugs, configured config file
    and output directory)."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="cpgen-cli",
        description="Builds every codeplug configured in cpgen-config.yaml (the file the GUI edits).",
    )
    parser.add_argument("--config", type=Path, help=f"configuration file (default: {config.USER_CONFIG_PATH})")
    parser.add_argument("--output-dir", type=Path, help="output directory (default: output_dir from the configuration)")
    parser.add_argument("--only", metavar="CALLSIGN-DEVICE", help="build only this codeplug, e.g. N0CALL-GD77")
    args = parser.parse_args(argv)
    # Generated zone names (e.g. a split Distrikt's compass letters) follow the language
    # set in the GUI.
    i18n.load_language_preference()
    return main(output_dir=args.output_dir, config_path=args.config, only=args.only)


if __name__ == "__main__":
    raise SystemExit(cli())
