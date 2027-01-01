"""Builds an OpenGD77-firmware codeplug (Channels.csv + Zones.csv + Contacts.csv +
TG_Lists.csv + DTMF.csv + APRS.csv) from a Repeater list, packaged as a ZIP.

The 24-column Channels.csv base layout and each column's valid values are taken from the
official "CSV Export and Import Features" documentation by G4EML
(opengd77.com/downloads/PC_CPS/Latest/OpenGD77_CPS_CSV Features.pdf), which also documents
Zones.csv directly: a "Zone Name" column followed by "Channel 1" .. "Channel 80", one
column per member, blank if unused - ZONES_CSV_HEADER below is taken verbatim from that.
Some newer CPS builds additionally expect four more Channels.csv columns - "APRS",
"Latitude", "Longitude" and "Use Location" (the CPS of 2025-03-23 writes and reads them in this
order: OpenGD77CPS.exe, SaveChannelsCSV/OpenChannelsCSV) - the first three as seen in the working community generator
umbertoragone/qdmr-yaml-to-opengd77-csv; this isn't covered by the official PDF, so it's not
in the base CHANNELS_CSV_HEADER, but always appended anyway (CHANNELS_CSV_GPS_COLUMNS -
explicitly requested, "nimm die lat/lng Informationen immer im OpenGD77 Codeplug auf" - no
config option controls this any more). Header text for both the base and GPS columns is
taken verbatim from that generator's source, since it's a real, working generator - safer
than the PDF's prose, which appears to have at least one column name mangled in extraction
("TS2_TA+Tx"). A repeater channel carries the repeater's position (channel_position(), owner),
which the radio uses for distance, bearing and sorting by distance (uiChannelMode.c), never
for its own APRS beacon; every other channel stays "0"/"No"; "APRS" defaults every channel to the codeplug's own "APRS 2M" channel (see
_default_aprs_channel_name()) - explicitly requested, "setze jeden Channel per default auf
APRS im ersten Kanal, den wir in der APRS-Tabelle auf 144.800 konfiguriert haben" - rather
than the community generator's own "None" default, so a fresh cpgen-generated codeplug
already beacons APRS on 2m without any further manual CPS editing.

Contacts.csv/TG_Lists.csv/DTMF.csv column layouts are taken from a real CPS-exported sample
(not the PDF, which doesn't cover these three). Contacts.csv's "TS Override" column is
filled per codeplug._assign_timeslot() - see its own docstring for the exact rule and why
it's a documented convention rather than an official BrandMeister recommendation (there
isn't one - timeslot is a per-repeater setting, not a network-wide talkgroup property).
TG_Lists.csv gets one row per codeplug.build_receive_group_lists() entry (five fixed named
lists - see that function's own docstring), each capped at 32 members
(codeplug.MAX_RECEIVE_GROUP_LIST_MEMBERS); every digital channel's own "TG List" column
references "Brandmeister Pinned" (every pinned talkgroup regardless of timeslot - explicitly
requested over the narrower, TS2-only "Brandmeister Pinned TS2" this used to default to)
specifically, if it has any members. DTMF.csv has no corresponding cpgen config concept at
all, so it's always header-only.

Device capacity limits (OPENGD77_MODELS below) are firmware-wide constants shared by every
supported radio - confirmed against the firmware's own codeplug.h
(CODEPLUG_CHANNELS_MAX/CODEPLUG_CONTACTS_MAX/CODEPLUG_RX_GROUPLIST_MAX/
CODEPLUG_DTMF_CONTACTS_MAX) and cross-checked against a developer's own forum post
(opengd77.com, "what are the maximums?", t=4348) - flash/RAM size does not vary them
across models. The one genuine per-model exception is GD-77S: its single 16-position
rotary switch "can only access the first 16 channels in each Zone" (official User Guide),
so every other channel in an oversized zone would simply be unreachable on that specific
radio. An oversized zone refuses generation (cpgen._check_device_limits()), the same for
every manufacturer - it used to be cut at CSV-write time here with only a log warning,
which dropped channels silently (owner, DECISIONS #641).
"""

from __future__ import annotations

import csv
import io
import re
import warnings
from dataclasses import dataclass

import bandplan
from codeplug import (
    BUSINESS_RADIO_NOT_DECLARED,
    aprs_path_hops,
    Codeplug,
    channel_contact,
    channel_contact_ids,
    contact_list,
    channel_timeslot,
    receive_group_chooser,
    DEFAULT_DEVICE_MODES,
    DEFAULT_NAME_CHARS,
    default_channel_name,
    GeneratedChannel,
    GeneratedZone,
    _assign_timeslot,
    band_digits,
    build_receive_group_lists,
    is_swl_callsign,
    normalize_device_modes,
    sanitize_channel_name,
)
from repeaters import Repeater, plain_text
from tx_power import PowerLevel, channel_power_level, same_watts


class OpenGD77Error(RuntimeError):
    """Raised for invalid OpenGD77 configuration, such as an unknown radio model."""


@dataclass(frozen=True)
class OpenGD77Model:
    """One supported OpenGD77-firmware radio and its channel/zone/contact-list capacity.

    max_channels/max_zones/max_contacts/max_tg_lists/max_contacts_per_tg_list/
    max_dtmf_contacts (1024/68/1024/76/32/32) are firmware-wide constants - see the module
    docstring for the two independent sources confirming they're the same across every
    model. max_channels_per_zone defaults to 80 (the CSV format's own "Channel 1".."Channel
    80" columns, also confirmed firmware-wide) except GD-77S, which overrides it to 16 - its
    one real per-model deviation (see the module docstring). channel_name_max_length (16)
    matches the firmware's char name[16] codeplug struct field.
    modes: every OpenGD77-firmware radio is an analog-FM/DMR radio - no C4FM, D-Star, NXDN,
    P25, M17 or TETRA support, so those modes are never generated.
    bands: the whole GD-77/RT3S/MD-9600 family is 2m/70cm-only - no 23cm/33cm/6m/4m/1.25m
    hardware, so a repeater on any other band is dropped before it ever becomes a channel
    (see codeplug._build_channels()).
    supports_gps: whether this specific model has a GPS receiver at all (confirmed for
    MD-UV380 GPS/RT3S GPS only; the MD-9600/RT90 and DM-1701/RT-84 forum threads mention an
    optional/modified GPS module, not a guaranteed one, so those stay False here) - purely
    informational, doesn't gate anything: Channels.csv's own "APRS"/"Latitude"/"Longitude"
    columns are always written regardless of model (see CHANNELS_CSV_GPS_COLUMNS).
    """

    name: str
    max_channels: int = 1024
    max_zones: int = 68
    max_channels_per_zone: int = 80
    # Roaming zones as objects of their own (RoamingZone.CSV), separate from normal zones.
    # OpenGD77: no roaming at all.
    separate_roaming_zones: bool = False
    max_contacts: int = 1024
    max_tg_lists: int = 76
    max_contacts_per_tg_list: int = 32
    max_dtmf_contacts: int = 32
    channel_name_max_length: int = 16
    channel_name_allowed_chars: str = DEFAULT_NAME_CHARS
    modes: frozenset[str] = DEFAULT_DEVICE_MODES
    bands: tuple[str, ...] = ("2m", "70cm")
    supports_gps: bool = False
    # Whether the radio can send/receive analog (AFSK) APRS at all - gates the synthetic
    # "APRS 2M"/"APRS 70CM" channels and the GUI's analog-APRS SSID/symbol fields.
    analog_aprs: bool = True
    # Whether the radio can send APRS position reports over DMR (to an APRS talkgroup/
    # destination ID) - gates the GUI's per-codeplug "APRS-Talkgroups" section.
    dmr_aprs: bool = False
    # Whether automatic alphabetical country/prefix ("#") zones may be generated at all.
    # The configured "countries:" are still fetched either way - geo/DOK/hotspot zones need
    # that repeater data - only the country zones themselves are suppressed.
    country_zones: bool = True
    # Where the open-firmware codeplug image sits in the radio's flash, for the cable/USB
    # transfer (radiofoundry_cps); None: no transfer. STM32 radios (open-firmware-cps.md 7.1):
    # EEPROM image at flash 0, flash image at +0x20000, what radiofoundry_image writes.
    cps_offset: int | None = None
    # The MK22 radios (GD-77, DM-1801, RD-5R): the same image over another mapping - a real
    # EEPROM and the flash image without the 128 KB offset (radiofoundry_cps.CpsLink).
    # Owner: "hier fehlt jetzt der knopf zum direkt installieren" (GD-77).
    cps_mk22: bool = False
    # The radio types (CPS radio info, open-firmware-cps.md 4) this model reports; a transfer
    # to another one is refused (owner: "vor dem installieren des codeplugs prüfen, ob der
    # richtige gerätetyp per USB verbunden ist"). The spec names 3 (RD-5R), 5 (MD-9600),
    # 6 (UV380 family), 8 and 10 (the BGR / RGB panel DM-1701), 9 (MD-2017); 0-2 and 4 are
    # "MK22" types it does not name, so the GD-77 / DM-1801 models accept them all - the
    # family check (cps_mk22) still holds. Empty: no type check.
    cps_radio_types: tuple[int, ...] = ()
    # Satellites the radio's satellite screen holds (qdmr OpenGD77BaseCodeplug::
    # SatelliteBankElement: 25), 0 without the screen (GD-77S: no display). Installed only
    # where cps_offset allows a transfer (radiofoundry_cps.install_opengd77_satellites()).
    satellite_capacity: int = 25
    # Channel transmit power levels, lowest first (Channels.csv "Power"). Only those the YAML
    # can name too (qdmr.POWER_NAMES), so both files say the same. P9 is the highest; "+W-"
    # above it is the operator's own calibration. Watts: POWER_LEVELS in OpenGD77's
    # uiGlobals.c (20260131).
    power_levels: tuple[PowerLevel, ...] = same_watts(P1=0.05, P3=0.5, P6=2, P9=5)
    # codeplug.business_radio_conformity(): open firmware - the manufacturer's DoC covers the
    # radio only with its own firmware (RadioFoundryModel inherits this).
    business_radio_conformity: str = BUSINESS_RADIO_NOT_DECLARED
    # The CSV and qdmr notations for DCS are known (_tone(), qdmr._tone()).
    dcs_tones: bool = True
    # Where opengd77.com publishes this radio's firmware (downloads/releases/<family>/R<date>/
    # firmware/) and the zip base names it may take (firmware_update.py); "" - no update check.
    firmware_family: str = ""
    firmware_files: tuple[str, ...] = ()

    @property
    def firmware_update(self) -> str:
        """Which update route firmware_update.py offers: "opengd77", "radiofoundry" or ""."""
        return "opengd77" if self.firmware_family else ""

    def __post_init__(self) -> None:
        normalize_device_modes(self)


# open-firmware-cps.md 4: the MK22 radio types other than the RD-5R's 3, which it doesn't name.
_MK22_UNNAMED = (0, 1, 2, 4)

# P9 is 10 W on the radio's 10 W version, which the firmware tells apart itself.
_UV380_POWER_LEVELS = (*same_watts(P1=0.05, P3=0.5, P6=2), PowerLevel("P9", 5, 5, 10, 10))
OPENGD77_MODELS = {
    model.name: model
    for model in [
        OpenGD77Model("GD77", country_zones=False, cps_offset=0, cps_mk22=True, cps_radio_types=_MK22_UNNAMED,
                      firmware_family="MK22", firmware_files=("OpenGD77",)),
        # GD-77S: single 16-position rotary channel selector - only the first 16 channels of
        # any zone are reachable on the radio itself (see the module docstring).
        OpenGD77Model("GD77s", max_channels_per_zone=16, satellite_capacity=0, cps_offset=0, cps_mk22=True,
                      cps_radio_types=_MK22_UNNAMED, firmware_family="MK22", firmware_files=("OpenGD77S",)),
        OpenGD77Model("DM1801", cps_offset=0, cps_mk22=True, cps_radio_types=_MK22_UNNAMED, firmware_family="MK22",
                      firmware_files=("OpenDM1801", "OpenDM1801A")),
        OpenGD77Model("RD5R", cps_offset=0, cps_mk22=True, cps_radio_types=(3,), firmware_family="MK22",
                      firmware_files=("OpenRD5R",)),
        OpenGD77Model("MD9600/RT90", power_levels=same_watts(P1=0.1, P3=0.5, P6=5, P9=40), cps_offset=0,
                      cps_radio_types=(5,), firmware_family="MD9600",
                      firmware_files=("MD9600_firmware",)),
        OpenGD77Model("MD-UV380RT/RT3S", power_levels=_UV380_POWER_LEVELS, cps_offset=0, cps_radio_types=(6,), firmware_family="MDUV380_DM1701",
                      firmware_files=("OpenMDUV380",)),
        OpenGD77Model("MD-UV380RT GPS/RT3S GPS", power_levels=_UV380_POWER_LEVELS, supports_gps=True, cps_offset=0, cps_radio_types=(6,),
                      firmware_family="MDUV380_DM1701", firmware_files=("OpenMDUV380",)),
        OpenGD77Model("DM-1701/RT-84", cps_offset=0, cps_radio_types=(8, 10), firmware_family="MDUV380_DM1701",
                      firmware_files=("OpenDM1701", "OpenRT84")),
        OpenGD77Model("MD-2017/RT-82", cps_offset=0, cps_radio_types=(9,), firmware_family="MD2017",
                      firmware_files=("OpenMD2017",)),
    ]
}

CHANNELS_CSV_HEADER = [
    "Channel Number", "Channel Name", "Channel Type", "Rx Frequency", "Tx Frequency",
    "Bandwidth (kHz)", "Colour Code", "Timeslot", "Contact", "TG List", "DMR ID",
    "TS1_TA_Tx", "TS2_TA_Tx ID", "RX Tone", "TX Tone", "Squelch", "Power", "Rx Only",
    "Zone Skip", "All Skip", "TOT", "VOX", "No Beep", "No Eco",
]
# Always appended to CHANNELS_CSV_HEADER - see the module docstring.
CHANNELS_CSV_GPS_COLUMNS = ["APRS", "Latitude", "Longitude", "Use Location"]

ZONES_CSV_HEADER = ["Zone Name"] + [f"Channel {n}" for n in range(1, 81)]

# Confirmed from a real CPS-exported Contacts.csv sample - "ID Type" is "Group" or
# "Private", "TS Override" is "1"/"2" (or blank - see _assign_timeslot()'s own docstring for
# what an empty value would mean, though this generator always fills it in).
CONTACTS_CSV_HEADER = ["Contact Name", "ID", "ID Type", "TS Override"]

# Confirmed from a real CPS-exported TG_Lists.csv sample - one row per RX group list, up to
# 32 member contacts (OpenGD77Model.max_contacts_per_tg_list), referenced by name from a
# digital channel's own "TG List" column. Rows come from codeplug.build_receive_group_lists()
# (see build_tg_list_rows() below) - RX_GROUP_PINNED is the one every digital channel's own
# "TG List" column actually references.
TG_LIST_CSV_HEADER = ["TG List Name"] + [f"Contact{n}" for n in range(1, 33)]

# Confirmed from a real CPS-exported DTMF.csv sample - always header-only here (see the
# module docstring: no cpgen config concept maps to a DTMF contact list at all).
DTMF_CSV_HEADER = ["Contact Name", "Code"]

# Confirmed from a real CPS-exported APRS.csv sample (header only - no cpgen output existed
# for this file before, so there was no real data row to confirm column *values* against,
# only column *names*; the values below are this generator's own best-effort interpretation
# of each column's evident purpose, same as anytone.py's own APRS.CSV row, and worth
# double-checking against a real CPS import).
APRS_CSV_HEADER = [
    "APRS config Name", "SSID", "Via1", "Via1 SSID", "Via2", "Via2 SSID", "Icon table",
    "Icon", "Comment text", "Ambiguity", "Use position", "Latitude", "Longitude",
    "Baud rate setting",
]

@dataclass
class OpenGD77Config:
    """Configuration for one OpenGD77 codeplug build.

    callsign/device_id identify the codeplug itself - the operator and radio it's
    programmed for - deliberately separate from any callsign used elsewhere in cpgen
    to authenticate against repeaterbook.com/radioid.net/BrandMeister.

    aprs_digipeater_path/aprs_comment are manufacturer-independent fields
    (config.CpgenConfig.generic_settings/codeplugs()'s own "generic:" handling layers them
    in before this dataclass is constructed) - AnytoneConfig declares the same field names
    for the same reason. A digital channel with no "default_talkgroup:" configured falls
    back to the shared codeplug.DEFAULT_CONTACT_TALKGROUP_ID/_NAME constant instead of a
    manufacturer-specific field here (see _digital_channel()).
    """

    model: str
    callsign: str = ""  # the codeplug's own callsign; NOT the API-auth callsign
    device_id: str = ""  # e.g. "HT1", "Mobile" - distinguishes this codeplug from others of the same callsign
    aprs_digipeater_path: str = "WIDE1-1WIDE2-1"
    aprs_comment: str = ""  # defaults to "OpenGD77 Codeplug generated by cpgen (<callsign>)"

    def resolved_model(self) -> OpenGD77Model:
        model = OPENGD77_MODELS.get(self.model)
        if model is None:
            available = ", ".join(sorted(OPENGD77_MODELS))
            raise OpenGD77Error(f"Unknown OpenGD77 model {self.model!r}. Supported models: {available}")
        return model

    def resolved_callsign(self) -> str:
        # A blank callsign is valid - it's an SWL (Short Wave Listener, no license) profile,
        # same as an explicit "SWL" - see codeplug.is_swl_callsign(). cpgen.py's own main()
        # (and config_gui.py's equivalent resolver) normalizes it to the literal "SWL" right
        # after calling this, so it never actually flows downstream as an empty string.
        return self.callsign

    def resolved_device_id(self) -> str:
        if not self.device_id:
            raise OpenGD77Error("This codeplug has no 'device_id'. Set one per codeplug entry, e.g. 'HT1'.")
        return self.device_id

    def resolved_aprs_comment(self) -> str:
        return self.aprs_comment or f"OpenGD77 Codeplug generated by cpgen ({self.callsign})"


def channel_name(repeater: Repeater, mode: str, network: str | None, model: OpenGD77Model) -> str:
    """Build a channel name as "<callsign>-<band digits><network-or-mode>", e.g. "DB0ABC-70DMR"
    or (if the repeater is on a network for this mode) "DB0ABC-70BM" (abbreviated when too long), sanitized and
    truncated to `model`'s naming limits. Called once per (repeater, mode[, network]) by
    Codeplug.generate_zones() to build codeplug.channels, which this module's own
    build_channels() then reads.
    """
    return default_channel_name(repeater, mode, network, model)


def build_contact_rows(codeplug: Codeplug) -> list[dict[str, str]]:
    """Build Contacts.csv rows in codeplug.contact_list()'s order: every talkgroup in codeplug.resolved_talkgroups (see
    cpgen.py's _resolve_talkgroups() - BrandMeister's global registry plus any explicitly-
    named "talkgroups:" config entries, pinned config entries first) as a "Group" contact,
    then every codeplug.resolved_contacts entry (cpgen.py's _resolve_contacts(), from
    "contacts:") as a "Private" contact - same two-part structure as
    anytone.build_talkgroup_rows()'s own DMRTalkGroups.CSV, just with an added TS Override
    column (see _assign_timeslot())."""
    # A contact a channel brings itself (business radio) gets no TS Override: the channel's
    # own timeslot counts (channel_timeslot()).
    own = set(channel_contact_ids(codeplug.zones))
    return [
        {"Contact Name": name, "ID": str(number), "ID Type": "Private" if private else "Group",
         "TS Override": "" if number in own and not private else _assign_timeslot(number)}
        for number, name, private in contact_list(codeplug)
    ]


def build_tg_list_rows(codeplug: Codeplug) -> list[dict[str, str]]:
    """Build TG_Lists.csv rows: one per codeplug.build_receive_group_lists() entry (see its
    own docstring for what each of the five named lists holds) - the direct successor to
    this module's former single "Angepinnt" list, replaced outright rather than kept
    alongside these. Already capped at 32 members each
    (codeplug.MAX_RECEIVE_GROUP_LIST_MEMBERS, matching OpenGD77Model.max_contacts_per_tg_list)
    and well under OpenGD77Model.max_tg_lists (76) at only five rows. Empty (no rows at all)
    if there are no talkgroups to begin with."""
    return [
        {"TG List Name": group.name} | {f"Contact{index}": name for index, (_tg_id, name) in enumerate(group.members, start=1)}
        for group in build_receive_group_lists(codeplug)
    ]


def build_dtmf_rows() -> list[dict[str, str]]:
    """DTMF.csv has no corresponding cpgen config concept - always header-only (see the
    module docstring)."""
    return []


def _parse_digipeater_hops(path: str) -> tuple[str, str, str, str]:
    """Splits a "WIDE1-1WIDE2-1"-style digipeater path (OpenGD77Config.aprs_digipeater_path -
    the same free-form string AnyTone's own "Digipeater Path" column takes literally) into
    (Via1, Via1 SSID, Via2, Via2 SSID) - up to the first two hops; a shorter path (e.g.
    "WIDE1-1" alone) leaves the second pair empty."""
    hops = [tuple((hop + "-").split("-")[:2]) for hop in aprs_path_hops(path, strict=False)]
    via1 = hops[0] if len(hops) >= 1 else ("", "")
    via2 = hops[1] if len(hops) >= 2 else ("", "")
    return via1[0], via1[1], via2[0], via2[1]


def build_aprs_rows(config: OpenGD77Config, codeplug: Codeplug) -> list[dict[str, str]]:
    """Build the single APRS.csv row - see the module docstring/APRS_CSV_HEADER for why its
    exact column *values* (as opposed to names) are this generator's own best-effort
    interpretation rather than a confirmed-against-a-real-export mapping. "Use position" is
    "Yes" (beacon the radio's live GPS position on a GPS-equipped model, or its configured
    fixed Latitude/Longitude otherwise) with Latitude/Longitude left at "0" (GPS-tracked, not
    a fixed-position beacon) - matching AnyTone's own APRS.CSV, which has no separate
    fixed-position lat/lon fields configured through cpgen either. Empty for an SWL
    callsign (is_swl_callsign()) - no transmitter to beacon a position from."""
    if is_swl_callsign(codeplug.callsign):
        return []
    via1, via1_ssid, via2, via2_ssid = _parse_digipeater_hops(config.aprs_digipeater_path)
    return [{
        "APRS config Name": f"{codeplug.callsign or 'APRS'} APRS",
        "SSID": codeplug.aprs_ssid,
        "Via1": via1,
        "Via1 SSID": via1_ssid,
        "Via2": via2,
        "Via2 SSID": via2_ssid,
        "Icon table": codeplug.aprs_symbol_table,
        "Icon": codeplug.aprs_symbol_code,
        "Comment text": config.resolved_aprs_comment(),
        "Ambiguity": "0",
        "Use position": "Yes",
        "Latitude": "0",
        "Longitude": "0",
        "Baud rate setting": "1200",
    }]


def _default_aprs_channel_name(codeplug: Codeplug) -> str:
    """The final (post-sanitize/dedup) Channels.csv name of the "APRS 2M" channel
    (bandplan.APRS_LABELS["2m"], codeplug.py's own CALL/APRS zone, e.g. 144.800 MHz in Region 1) - explicitly
    requested as every OTHER channel's own default "APRS" column value: "setze jeden
    Channel per default auf APRS im ersten Kanal, den wir in der APRS-Tabelle auf 144.800
    konfiguriert haben." Matched by `repeater.callsign` (set to the plan's own label,
    "APRS 2M", by codeplug._build_call_aprs_channels()) rather than by name, since a
    channel's own final `.name` can differ after truncation/dedup - the callsign never
    changes. "None" (OpenGD77's own "no APRS" sentinel) if no such channel exists at all -
    2m ruled out by model.bands (see _build_call_aprs_channels()'s own device_bands
    filter)."""
    return next(
        (channel.name for channel in codeplug.channels if channel.repeater.callsign == bandplan.APRS_LABELS["2m"]),
        "None",
    )


def build_channels(config: OpenGD77Config, codeplug: Codeplug) -> list[dict[str, str]]:
    """Build Channels.csv rows from codeplug.channels (see Codeplug.generate_zones)."""
    model = config.resolved_model()
    default_aprs_name = _default_aprs_channel_name(codeplug)
    # Each digital channel's "TG List": codeplug.receive_group_chooser() (shared with
    # AnyTone/CPSProgrammer); "None" leaves the channel receiving only its own contact.
    tg_list = receive_group_chooser(codeplug, "None")
    channels: list[dict[str, str]] = []
    for generated in codeplug.channels:
        # Never an APRS beacon outside the amateur service (GeneratedChannel.non_amateur).
        aprs_channel_name = "None" if generated.non_amateur else default_aprs_name
        if generated.mode == "FM":
            channels.append(_analog_channel(generated, codeplug, model, aprs_channel_name))
        elif generated.mode == "DMR":
            channels.append(_digital_channel(generated, codeplug, model, aprs_channel_name, tg_list(generated)))
        elif generated.mode in STAND_IN_MODES:
            # Only a model with the mode in `modes` generates one (RadioFoundry): the
            # open-firmware record knows FM and DMR only, so the row is the firmware's own safe
            # stand-in (receive-only DMR, RadioFoundry channel-modes.md 2.3); radiofoundry.py
            # adds the channel tag that gives it its mode.
            channels.append(_mode_stand_in(generated, codeplug, model))
    for index, channel in enumerate(channels, start=1):
        channel["Channel Number"] = str(index)
    return channels


class OpenGD77:
    """Fills in a Codeplug for one OpenGD77-firmware radio from its already-generated zones/channels, per an OpenGD77Config."""

    def __init__(self, config: OpenGD77Config):
        self.config = config

    def build_codeplug(self, codeplug: Codeplug) -> Codeplug:
        """Populate and return `codeplug` (its channels/zones are already set by generate_zones())."""
        model = self.config.resolved_model()
        self.config.resolved_callsign()
        self.config.resolved_device_id()

        channels = build_channels(self.config, codeplug)
        if len(channels) > model.max_channels:
            warnings.warn(
                f"{self.config.model} supports at most {model.max_channels} channels; {len(channels)} were generated."
            )

        contact_rows = build_contact_rows(codeplug)
        if len(contact_rows) > model.max_contacts:
            warnings.warn(
                f"{self.config.model} supports at most {model.max_contacts} contacts; "
                f"{len(contact_rows)} were generated."
            )

        codeplug.device_type = model.name
        codeplug.files = {
            "Channels.csv": _channels_to_csv(channels).encode("utf-8"),
            "Zones.csv": _zones_to_csv(build_zone_rows(codeplug.zones)).encode("utf-8"),
            "Contacts.csv": _contacts_to_csv(contact_rows).encode("utf-8"),
            "TG_Lists.csv": _tg_lists_to_csv(build_tg_list_rows(codeplug)).encode("utf-8"),
            "DTMF.csv": _dtmf_to_csv(build_dtmf_rows()).encode("utf-8"),
            "APRS.csv": _aprs_to_csv(build_aprs_rows(self.config, codeplug)).encode("utf-8"),
        }
        return codeplug


def _analog_channel(
    generated: GeneratedChannel, codeplug: Codeplug, model: OpenGD77Model, aprs_channel_name: str
) -> dict[str, str]:
    repeater = generated.repeater
    row = {
        "Channel Name": generated.name,
        "Channel Type": "Analogue",
        "Rx Frequency": f"{repeater.rx_frequency:.5f}",
        "Tx Frequency": f"{repeater.tx_frequency:.5f}",
        "Bandwidth (kHz)": "25" if generated.wide_band else "12.5",
        "Colour Code": "",
        "Timeslot": "",
        "Contact": "",
        "TG List": "",
        "DMR ID": "",
        "TS1_TA_Tx": "",
        "TS2_TA_Tx ID": "",
        "RX Tone": _tone(repeater.ctcss_downlink, repeater.dcs_downlink),
        "TX Tone": _tone(repeater.ctcss_uplink, repeater.dcs_uplink),
        "Squelch": "Disabled",
        **_common_fields(generated, codeplug, model),
        **_gps_fields(aprs_channel_name, repeater),
    }
    return row


def _digital_channel(
    generated: GeneratedChannel,
    codeplug: Codeplug,
    model: OpenGD77Model,
    aprs_channel_name: str,
    tg_list_name: str,
) -> dict[str, str]:
    repeater = generated.repeater
    # The channel's own contact (business radio) or the codeplug's default talkgroup.
    talkgroup_id, contact_name = channel_contact(generated, codeplug)
    row = {
        "Channel Name": generated.name,
        "Channel Type": "Digital",
        "Rx Frequency": f"{repeater.rx_frequency:.5f}",
        "Tx Frequency": f"{repeater.tx_frequency:.5f}",
        "Bandwidth (kHz)": "",
        "Colour Code": str(repeater.color_code) if repeater.color_code is not None else "1",
        "Timeslot": channel_timeslot(generated, int(talkgroup_id)),
        "Contact": contact_name,
        "TG List": tg_list_name,
        "DMR ID": "None",
        "TS1_TA_Tx": "Off",
        "TS2_TA_Tx ID": "Off",
        "RX Tone": "",
        "TX Tone": "",
        "Squelch": "",
        **_common_fields(generated, codeplug, model),
        **_gps_fields(aprs_channel_name, repeater),
    }
    return row


# Modes stored as the open-firmware record's safe stand-in plus a channel tag (RadioFoundry).
STAND_IN_MODES = frozenset({"C4FM", "P25", "NXDN"})


def _mode_stand_in(generated: GeneratedChannel, codeplug: Codeplug, model: OpenGD77Model) -> dict[str, str]:
    repeater = generated.repeater
    return {
        "Channel Name": generated.name,
        "Channel Type": "Digital",
        "Rx Frequency": f"{repeater.rx_frequency:.5f}",
        "Tx Frequency": f"{repeater.tx_frequency:.5f}",
        "Bandwidth (kHz)": "",
        "Colour Code": "1",
        "Timeslot": "1",
        "Contact": "None",
        "TG List": "None",
        "DMR ID": "None",
        "TS1_TA_Tx": "Off",
        "TS2_TA_Tx ID": "Off",
        "RX Tone": "",
        "TX Tone": "",
        "Squelch": "",
        **_common_fields(generated, codeplug, model),
        "Rx Only": "Yes",
        **_gps_fields("None", repeater),  # no FM APRS beacon from a digital channel
    }


def _common_fields(generated: GeneratedChannel, codeplug: Codeplug, model: OpenGD77Model) -> dict[str, str]:
    return {
        # Never "Master": that is whatever level the radio's menu has (DECISIONS #719).
        "Power": channel_power_level(codeplug, model, generated),
        "Rx Only": "Yes" if generated.listen_only else "No",
        # The radio scans a zone: a business radio channel is skipped (DECISIONS #617).
        "Zone Skip": "Yes" if generated.business_radio else "No",
        "All Skip": "Yes" if generated.business_radio else "No",
        "TOT": "0",
        "VOX": "Off",
        "No Beep": "No",
        "No Eco": "No",
    }


def channel_position(repeater: Repeater) -> tuple[float, float] | None:
    """The repeater's position for its channel, or None: simplex (nobody's position), a
    personal hotspot (its owner's home) and a position cpgen only estimated from the town."""
    if (repeater.latitude is None or repeater.longitude is None or repeater.is_hotspot
            or repeater.location_estimated or repeater.rx_frequency == repeater.tx_frequency):
        return None
    return repeater.latitude, repeater.longitude


def _gps_fields(aprs_channel_name: str, repeater: Repeater) -> dict[str, str]:
    # The CPS swaps the dot for the system's decimal separator itself (LatLonStringToBin24)
    # and stores 1/10000 degree.
    position = channel_position(repeater)
    latitude, longitude = (f"{value:.4f}" for value in position) if position else ("0", "0")
    return {"APRS": aprs_channel_name, "Latitude": latitude, "Longitude": longitude,
            "Use Location": "Yes" if position else "No"}


def _tone(value: float | None, dcs: str | None = None) -> str:
    """CTCSS "nnn.n", DCS "DnnnN"/"DnnnI" (OpenGD77 CPS CSV guide), else "None"."""
    if dcs:
        return f"D{dcs}"
    return f"{value:.1f}" if value else "None"


def _plain_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Every text value on one line - see anytone._sanitize_csv_rows() (DECISIONS #518)."""
    return [{key: plain_text(value) if isinstance(value, str) else value for key, value in row.items()} for row in rows]


def _channels_to_csv(channels: list[dict[str, str]]) -> str:
    header = CHANNELS_CSV_HEADER + CHANNELS_CSV_GPS_COLUMNS
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=header, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(_plain_rows(channels))
    return output.getvalue()


def build_zone_rows(zones: list[GeneratedZone]) -> list[dict[str, str]]:
    """Build Zones.csv rows from codeplug.zones (see Codeplug.generate_zones). Never cuts a
    zone: one over model.max_channels_per_zone is refused before anything is written
    (cpgen._check_device_limits(), DECISIONS #641)."""
    rows = []
    for zone in zones:
        row = {"Zone Name": zone.name}
        for index, channel in enumerate(zone.channels, start=1):
            row[f"Channel {index}"] = channel.name
        rows.append(row)
    return rows


def _zones_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=ZONES_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(_plain_rows(rows))
    return output.getvalue()


def _contacts_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=CONTACTS_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(_plain_rows(rows))
    return output.getvalue()


def _tg_lists_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=TG_LIST_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(_plain_rows(rows))
    return output.getvalue()


def _dtmf_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=DTMF_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(_plain_rows(rows))
    return output.getvalue()


def _aprs_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=APRS_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(_plain_rows(rows))
    return output.getvalue()
