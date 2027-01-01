"""Builds a Hytera codeplug (PD755/PD785/PD985, each as a separate VHF or UHF hardware
variant - see HYTERA_MODELS). Unlike anytone.py/opengd77.py, this manufacturer has no native
cpgen-built CSV format of its own at all - cpgen-generated Hytera output is EXCLUSIVELY
CPSProgrammer's (DL5MCC, https://dl5mcc.de/cpsprogrammer) own generic
Channels/ZoneList/ScanList/RXGroups/RoamList.csv format (see cpsprogrammer.py), written at
the TOP LEVEL of this codeplug's own output directory/zip - not nested under a
"cpsprogrammer/" prefix the way AnyTone/OpenGD77 get it as a BONUS alongside their own real
native files, since for Hytera these files ARE the only/real output.

Why no native Hytera format: an earlier attempt to build one directly from real Hytera CPS
exports (Conventional Channel.xls/Conventional Contact.xls, PD755) hit a hard wall - no
Zone/RadioID/ScanList export existed at all, and even the Digital Channel sheet had no
contact/timeslot column, with no verified public spec to fall back on either. CPSProgrammer
sidesteps all of that: it's a generic, already-verified-from-real-samples format that drives
Hytera's own CPS via GUI automation instead of a direct file import, so it never needed a
Hytera-specific CSV spec to begin with.

Every capacity number on HyteraModel below was given directly by the project owner, not
independently verified against a published spec sheet - flag for correction if wrong.
channel_name_max_length/channel_name_allowed_chars and channel_name()'s own naming
convention ("<callsign>-<band digits><network-or-mode>") are copied verbatim from AnyTone's
own (see anytone.channel_name()) as a reasonable default, not sourced from anything
PD755-specific - this project has no verified evidence pointing to a different Hytera naming
convention.

Explicitly requested: "den Gerätetyp PD785 unterteilen in eine VHF und eine UHF Variante,
diese Eigenschaft beim Gerätetyp speichern. Beim Generieren des Codeplugs dann nur Kanäle für
die unterstützten Bänder generieren" - extended to all three model lines (PD755/PD785/PD985)
per the same request's own follow-up ("generate both in vhf anf uhf variants, also create a
985 in both variants"), since a real PD-series portable is genuinely single-band hardware -
there's no combined VHF+UHF SKU to model as one entry. "This property" is just HyteraModel's
own pre-existing `bands` field (already how AnyTone/OpenGD77 declare their own supported
bands) - a `bands=("2m",)` VHF variant and a `bands=("70cm",)` UHF variant per model line,
nothing new needed structurally. "Only generate channels for the supported bands" was already
true generically (codeplug._filter_repeaters()/_build_channels() drop any repeater whose band
isn't in `model.bands` for every manufacturer, not something specific to add here) - this
just makes sure each variant's own `bands` tuple is actually a single real band, not both.
`bands=("70cm",)` for the UHF variants specifically IS sourced, from that same abandoned
Conventional Channel.xls attempt's own "Basic Information" sheet ("Frequency Range [MHz]:
400-470") for a real PD755 unit; VHF's `bands=("2m",)` and every number for PD785/PD985 (both
variants) are NOT independently sourced at all - reusing PD755's own already-given capacity
numbers verbatim, since no PD785/PD985-specific ones were provided and CPSProgrammer's own
support table (see cpsprogrammer.py's module docstring) already treats "PD785x (AR685x)" as
one combined entry rather than several distinct capacity profiles, making a shared profile
across all three model lines a reasonable stand-in - flag for correction if wrong.

Roaming works differently here than AnyTone's own RoamingChannel.CSV/RoamingZone.CSV -
explicitly requested: "zum Roaming werden die normalen Channels verwendet, keine speziellen
Roamingchannels." A roaming-flagged zone's own RoamList.csv row references that SAME zone's
own regular BrandMeister DMR member channels directly
(cpsprogrammer.build_roam_rows_from_zones()), not
AnyTone's own deduplicated-by-frequency RoamingChannel mechanism - see build_codeplug()'s own
comment on why codeplug.roaming_channels/roaming_zones (still populated by the
manufacturer-agnostic Codeplug.generate_zones() core, since that runs before any manufacturer
is even known) are simply never read here. DMR+, other network channels, and FM members stay
in the normal zone but are excluded from roaming; max_channels_per_roaming_zone is checked
against that filtered subset in cpgen._check_device_limits() (via getattr(), the same
mechanism AnyTone's own max_roaming_channels_per_zone uses - see that function's own
docstring) rather than against roaming_zone.channel_indexes.

A generated.listen_only channel (SWL/no-DMR-ID/license-free/marine) is dropped entirely from
the main Channels.csv (and so from every Zone/ScanList/RoamList.csv reference too) - see
cpsprogrammer.build_channel_rows()'s own docstring for why: CPSProgrammer's own real,
external Channels.csv format has no TX-inhibit column at all, unlike AnyTone's explicit "PTT
Prohibit"/OpenGD77's "Rx Only", so omission is the only way THAT file can guarantee such a
channel stays non-transmitting once real CPSProgrammer.exe drives it into the CPS. It's NOT
dropped from the codeplug's output entirely, though: build_files() also writes a separate,
cpgen-only Channels_ListenOnly.csv bonus file (same schema) listing exactly these channels,
which hytera_automation.py's own load_channels_from_csv() reads to re-enable them through
Hytera CPS's own native Import Conventional Channel XLS mechanism instead, which DOES have a
real "Rx Only" column.
"""

from __future__ import annotations

from dataclasses import dataclass

import cpsprogrammer
from codeplug import (
    BUSINESS_RADIO_DECLARED,
    DEFAULT_DEVICE_MODES,
    DEFAULT_NAME_CHARS,
    Codeplug,
    band_digits,
    default_channel_name,
    normalize_device_modes,
    sanitize_channel_name,
)
from repeaters import Repeater
from tx_power import PowerLevel


class HyteraError(RuntimeError):
    """Raised for invalid Hytera configuration, such as an unknown radio model."""


@dataclass(frozen=True)
class HyteraModel:
    """One supported Hytera radio and its channel/zone/roaming/RX-group/scan-list capacity -
    every number here is user-provided, not independently verified (see the module
    docstring).

    max_channels_per_roaming_zone (31): the most member channels a single RoamList.csv entry
    can hold - see the module docstring on how this is checked (zone.channels directly, not
    AnyTone's own roaming_zone.channel_indexes). CONFIRMED LIVE (the hard way): a real Roam
    List's own "Members" ListView always carries CPS's own permanent "Selected" sentinel row
    as its first entry (see hytera_automation.py's own _canonical_roam_member_name() - a real
    channel is never removable from position 1, that row is CPS-owned) - a generated RoamList
    with 32 real members left no room for it, and hytera_automation.set_roam_list_fields()'s
    own live Add loop failed outright on the last one ("Kanal ... konnte der Roam-Liste ...
    nicht hinzugefügt werden"). The device's own real per-list capacity is still 32 rows total,
    just one of them permanently spoken for.
    max_tg_lists/max_contacts_per_tg_list (32/64): passed to
    codeplug.build_receive_group_lists() via cpsprogrammer.build_files() - this radio's own
    real receive-group-list capacity is double AnyTone/OpenGD77's own uniform 32-member limit,
    though still only five lists are ever built regardless (see that function's own
    docstring), well under either number.
    max_scan_lists/max_scan_list_channels (32/31): checked via cpgen._check_device_limits()'s
    existing, manufacturer-generic max_scan_lists/max_scan_list_channels logic against
    codeplug.built_scan_lists - build_codeplug() below populates that itself
    (cpsprogrammer.scan_zones()), since Hytera has no manufacturer-specific scan-list builder
    of its own the way AnyTone's build_scan_list_rows() is. max_scan_list_channels lowered
    from 32 to 31 the same way max_channels_per_roaming_zone was (see its own docstring for
    the confirmed-live "Selected" sentinel reasoning) - a live Scan List record's own
    "Members" list was directly observed carrying that same permanent "Selected" row as its
    first entry (same 2-SysListView32 Available/Members form as Roam List - see
    hytera_automation.py's own "Roam List / Scan List alias automation" section header), so
    the same off-by-one applies; not yet independently confirmed by an actual "list full"
    failure for Scan List the way max_channels_per_roaming_zone was - flag for correction if
    31 turns out wrong.

    max_contacts (1024) - UNLIKE every other number here, this one IS confirmed live, the
    hard way: hytera_automation.import_contact_list() had no way to know about it at all
    (this field simply didn't exist before), so cpgen._check_device_limits()'s own generic
    max_contacts check (already shared with AnyTone/OpenGD77 - see its own docstring) never
    caught an oversized Hytera codeplug either, leaving CPS itself to reject the WHOLE
    Contact import outright deep inside a live sync run ("The number of excel items of
    sheet: DMR Services_Contact is more than 1024, please try to import after delete!") -
    the worst possible place to first discover this, long after generation already
    "succeeded". Also now flows into _resolve_talkgroups()'s own capacity-aware talkgroup
    pinning (previously unbounded for Hytera specifically, same getattr(model,
    "max_contacts", None) gate every other manufacturer already respects) and
    CodeplugStatusBar's "Kontakte/TGs" column (previously a bare count for Hytera, with no
    used/max bar - see that column's own docstring)."""

    name: str
    max_channels: int = 1024
    max_zones: int = 64
    max_channels_per_zone: int = 256
    max_channels_per_roaming_zone: int = 31
    # Roaming zones as objects of their own (RoamingZone.CSV), separate from normal zones.
    # Hytera: no - roaming always hangs on a normal zone (RoamList.csv).
    separate_roaming_zones: bool = False
    max_tg_lists: int = 32
    max_contacts_per_tg_list: int = 64
    max_scan_lists: int = 32
    max_scan_list_channels: int = 31
    max_contacts: int = 1024
    # CONFIRMED LIVE: CPS's "Common > Setting > Radio Alias" field (hytera_automation.
    # set_radio_identity()'s own second half) also caps at 16 characters, same as Channel
    # Alias/Contact Alias - hit live after renaming a device_id long enough that codeplug.
    # Codeplug.name (f"{callsign}-{device_id}") passed 16 characters. Checked generically by
    # cpgen._check_device_limits() the same way max_contacts is (getattr-gated, so this only
    # ever applies to Hytera), catching it as an early, clear pre-generation error instead of
    # a live automation failure deep inside set_radio_identity().
    radio_alias_max_length: int = 16
    channel_name_max_length: int = 16
    channel_name_allowed_chars: str = DEFAULT_NAME_CHARS
    modes: frozenset[str] = DEFAULT_DEVICE_MODES
    bands: tuple[str, ...] = ("70cm",)
    # The real PD755 UHF export identifies its hardware range as 400--470 MHz. This is
    # stricter than ``bands`` on purpose: source records can carry a wrong band label, and
    # listen-only Marine/Freenet plans deliberately have no amateur band label at all.
    frequency_ranges_mhz: tuple[tuple[float, float], ...] = ((400.0, 470.0),)
    # "Hytera kann kein analoges APRS" - explicitly stated by the project owner.
    analog_aprs: bool = False
    # Whether the radio can send APRS position reports over DMR (to an APRS talkgroup/
    # destination ID) - gates the GUI's per-codeplug "APRS-Talkgroups" section.
    dmr_aprs: bool = True
    # Explicitly requested for Hytera, no reason given.
    # Whether automatic alphabetical country/prefix ("#") zones may be generated at all.
    # The configured "countries:" are still fetched either way - geo/DOK/hotspot zones need
    # that repeater data - only the country zones themselves are suppressed.
    country_zones: bool = False
    # Channel transmit power levels, lowest first: the CPS channel form's "Power Level"
    # (hytera_automation.py); the CSV says L or H. Watts: Hytera's product pages and PD7 data
    # sheet (VHF 1/5 W, UHF 1/4 W, the same on PD755, PD785 and PD985).
    power_levels: tuple[PowerLevel, ...] = (PowerLevel("Low", 1, 1), PowerLevel("High", 5, 4))
    # codeplug.business_radio_conformity(): owner decision (2026-12-25, DECISIONS #619) - the
    # PD series is professional land-mobile equipment, so it is taken as declared without a
    # model-specific DoC in hand (Hytera's HP78x successor DoC lists EN 300 113/086).
    business_radio_conformity: str = BUSINESS_RADIO_DECLARED

    def __post_init__(self) -> None:
        normalize_device_modes(self)


# One VHF (2m, bands=("2m",)) and one UHF (70cm, bands=("70cm",) - the default) variant per
# real PD-series model line - see the module docstring on why these are separate entries
# rather than one dual-band model.
HYTERA_MODELS = {
    model.name: model
    for line in ("PD755", "PD785", "PD985")
    for model in [
        # No VHF range is asserted here: unlike the UHF value above, this project has no
        # verified CPS export/specification from which to source one.
        HyteraModel(f"{line} VHF", bands=("2m",), frequency_ranges_mhz=()),
        HyteraModel(f"{line} UHF"),
    ]
}

# The bare "PD755" name this project's very first Hytera model briefly shipped as, before the
# VHF/UHF split (see the module docstring) - a config saved back then, or by anyone who typed
# the old name from before this change, would otherwise fail outright with "Unknown Hytera
# model" instead of resolving to what "PD755" always actually meant in practice (UHF-only -
# the sole variant that existed at the time). resolved_model() below resolves through this
# first; nothing else in HYTERA_MODELS/config_gui.py needs to know about it.
_LEGACY_MODEL_ALIASES = {"PD755": "PD755 UHF"}


def resolve_model_name(name: str) -> str:
    """Resolves `name` through _LEGACY_MODEL_ALIASES if it's a known legacy alias, else
    returns it unchanged. Used by resolved_model() below, and by config_gui.py's own
    CodeplugWidget.set_values() so a Hytera codeplug tab's own model combo selects the
    CURRENT valid name for an old saved "PD755" config, instead of setCurrentText() silently
    failing to match anything and leaving the combo showing whatever its own first item
    happens to be (misleadingly looking selected, when the underlying value on disk is still
    the stale, now-invalid one)."""
    return _LEGACY_MODEL_ALIASES.get(name, name)


@dataclass
class HyteraConfig:
    """Configuration for one Hytera codeplug build.

    aprs_digipeater_path/aprs_comment exist only so this dataclass accepts the same
    "generic:" config block AnytoneConfig/OpenGD77Config both do (see config.py's own
    CpgenConfig.codeplugs(), which merges "generic:" into every manufacturer's own backend
    config unconditionally - without these fields, a config with a global "generic:" block
    set would raise a TypeError building a Hytera entry) - neither is actually read
    anywhere in this module. cpsprogrammer.py's own channel/contact rendering has no
    manufacturer config object to consult at all (see its _default_contact()'s own
    docstring, which uses the same shared codeplug.DEFAULT_CONTACT_TALKGROUP_ID/_NAME
    fallback every other builder does), and this format has no APRS.csv equivalent."""

    model: str
    callsign: str = ""
    device_id: str = ""
    aprs_digipeater_path: str = "WIDE1-1WIDE2-1"
    aprs_comment: str = ""

    def resolved_model(self) -> HyteraModel:
        model = HYTERA_MODELS.get(resolve_model_name(self.model))
        if model is None:
            available = ", ".join(sorted(HYTERA_MODELS))
            raise HyteraError(f"Unknown Hytera model {self.model!r}. Supported models: {available}")
        return model

    def resolved_callsign(self) -> str:
        # A blank callsign is valid - it's an SWL (Short Wave Listener, no license) profile,
        # same as an explicit "SWL" - see codeplug.is_swl_callsign().
        return self.callsign

    def resolved_device_id(self) -> str:
        if not self.device_id:
            raise HyteraError("This codeplug has no 'device_id'. Set one per codeplug entry, e.g. 'HT1'.")
        return self.device_id


def channel_name(repeater: Repeater, mode: str, network: str | None, model: HyteraModel) -> str:
    """Build a channel name as "<callsign>-<band digits><network-or-mode>", e.g. "DB0ABC-70DMR"
    - identical convention to anytone.channel_name() (see the module docstring on why: a
    reasonable default, not sourced from anything PD755-specific). Called once per
    (repeater, mode[, network]) by Codeplug.generate_zones() to build codeplug.channels."""
    return default_channel_name(repeater, mode, network, model)


class Hytera:
    """Fills in a Codeplug for one Hytera radio from its already-generated zones/channels -
    exclusively via cpsprogrammer.py's own generic renderer (see the module docstring)."""

    def __init__(self, config: HyteraConfig):
        self.config = config

    def build_codeplug(self, codeplug: Codeplug) -> Codeplug:
        """Populate and return `codeplug` (its channels/zones are already set by
        generate_zones())."""
        model = self.config.resolved_model()
        self.config.resolved_callsign()
        self.config.resolved_device_id()

        # Populated here (not by a Hytera-specific scan-list builder, since there isn't
        # one) so cpgen._check_device_limits()'s existing, manufacturer-generic
        # max_scan_lists/max_scan_list_channels logic - built for AnyTone, but written
        # against codeplug.built_scan_lists/getattr(model, ...) with no manufacturer gate at
        # all - applies to Hytera too, for free. See cpsprogrammer.scan_zones()'s own
        # docstring.
        codeplug.built_scan_lists = cpsprogrammer.scan_zones(codeplug)

        # Must run before build_files() renders RoamList.csv below - see its own docstring on
        # why a channel shared (by reference) across two or more roaming_zone=True zones is
        # ambiguous for Hytera specifically, unlike AnyTone's own deduplicated RoamingChannel
        # table. Explicitly requested: "wenn bei hytera ein kanal in mehreren zonen mitglied
        # ist, für die eine Roamingzone gebaut werden soll, dann leg für den Kanal Kopien an".
        codeplug.duplicate_multi_roaming_zone_channels(model)

        codeplug.files = cpsprogrammer.build_files(
            codeplug,
            model,
            max_zone_channels=model.max_channels_per_zone,
            max_scan_list_channels=model.max_scan_list_channels,
            max_roaming_zone_channels=model.max_channels_per_roaming_zone,
            prefix="",
            max_receive_group_members=model.max_contacts_per_tg_list,
            roaming_from_zones=True,
            # The "APRS 2M"/"APRS 70CM" channels stay as listening channels (owner, overturning
            # the earlier "auf Hytera keine APRS-Frequenzen als Kanal anlegen"); the PDF says
            # the radio itself sends and decodes no APRS (DECISIONS #601).
        )
        control_center_id = aprs_control_center_id(codeplug)
        if control_center_id is not None:
            codeplug.files[APRS_SETTINGS_FILE] = (
                f"control_center_id\r\n{control_center_id}\r\n".encode("utf-8")
            )
        codeplug.device_type = model.name
        return codeplug


#: cpgen-only bonus file (like Contacts.csv): the radio-wide GPS/RRS report target read by
#: hytera_automation.set_general_network_settings(). Absent: no APRS talkgroup configured.
APRS_SETTINGS_FILE = "APRS.csv"


def aprs_control_center_id(codeplug: Codeplug) -> int | None:
    """The "APRS-Talkgroups" setting as the Hytera "Control Center ID" (owner: use the
    section the GUI already shows for Hytera). A Hytera has one report target for the whole
    radio, unlike AnyTone's per-network digital APRS channels, so this picks the network
    with the most DMR channels that has a talkgroup; a repeater-level entry
    (aprs_repeater_talkgroups) counts for its own channels."""
    from anytone import _resolve_aprs_talkgroup

    votes: dict[int, int] = {}
    for channel in codeplug.channels:
        if channel.mode != "DMR" or channel.listen_only:
            continue
        talkgroup = _resolve_aprs_talkgroup(codeplug, channel.network or "", channel.repeater.callsign)
        if talkgroup:
            votes[int(talkgroup)] = votes.get(int(talkgroup), 0) + 1
    if not votes:
        return None
    return max(sorted(votes), key=lambda talkgroup: votes[talkgroup])
