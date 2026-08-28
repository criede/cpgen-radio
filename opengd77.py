"""Builds an OpenGD77-firmware codeplug (Channels.csv + Zones.csv + Contacts.csv +
TG_Lists.csv + DTMF.csv + APRS.csv) from a Repeater list, packaged as a ZIP.

The 24-column Channels.csv base layout and each column's valid values are taken from the
official "CSV Export and Import Features" documentation by G4EML
(opengd77.com/downloads/PC_CPS/Latest/OpenGD77_CPS_CSV Features.pdf), which also documents
Zones.csv directly: a "Zone Name" column followed by "Channel 1" .. "Channel 80", one
column per member, blank if unused - ZONES_CSV_HEADER below is taken verbatim from that.
Some newer CPS builds additionally expect three more Channels.csv columns - "APRS",
"Latitude", "Longitude" - as seen in the working community generator
umbertoragone/qdmr-yaml-to-opengd77-csv; this isn't covered by the official PDF, so it's not
in the base CHANNELS_CSV_HEADER, but always appended anyway (CHANNELS_CSV_GPS_COLUMNS -
explicitly requested, "nimm die lat/lng Informationen immer im OpenGD77 Codeplug auf" - no
config option controls this any more). Header text for both the base and GPS columns is
taken verbatim from that generator's source, since it's a real, working generator - safer
than the PDF's prose, which appears to have at least one column name mangled in extraction
("TS2_TA+Tx"). Every channel's own "Latitude"/"Longitude" stay "0" (GPS-tracked, not a
fixed position - see build_aprs_rows() for the same convention on APRS.csv's own single
config row); "APRS" defaults every channel to the codeplug's own "APRS 2M" channel (see
_default_aprs_channel_name()) - explicitly requested, "setze jeden Channel per default auf
APRS im ersten Kanal, den wir in der APRS-Tabelle auf 144.800 konfiguriert haben" - rather
than the community generator's own "None" default, so a fresh cpgen-generated codeplug
already beacons APRS on 2m without any further manual CPS editing.

Contacts.csv/TG_Lists.csv/DTMF.csv column layouts are taken from a real CPS-exported sample
(not the PDF, which doesn't cover these three). Contacts.csv's "TS Override" column is
filled per _assign_timeslot() - see its own docstring for the exact rule and why it's a
documented convention rather than an official BrandMeister recommendation (there isn't
one - timeslot is a per-repeater setting, not a network-wide talkgroup property). TG_Lists.csv
gets one list ("Angepinnt") built from codeplug.resolved_talkgroups' own pinned-first order
(config "talkgroups:" pins + the always-pinned 8/Regional and 9/Local + any geo-zone static
reads - see cpgen.py's _resolve_talkgroups()), capped at 32 members (OPENGD77_MAX_CONTACTS_PER_TG_LIST).
DTMF.csv has no corresponding cpgen config concept at all, so it's always header-only.

Device capacity limits (OPENGD77_MODELS below) are firmware-wide constants shared by every
supported radio - confirmed against the firmware's own codeplug.h
(CODEPLUG_CHANNELS_MAX/CODEPLUG_CONTACTS_MAX/CODEPLUG_RX_GROUPLIST_MAX/
CODEPLUG_DTMF_CONTACTS_MAX) and cross-checked against a developer's own forum post
(opengd77.com, "what are the maximums?", t=4348) - flash/RAM size does not vary them
across models. The one genuine per-model exception is GD-77S: its single 16-position
rotary switch "can only access the first 16 channels in each Zone" (official User Guide),
so every other channel in an oversized zone would simply be unreachable on that specific
radio - enforced here as a hard per-zone truncation at CSV-write time (see build_zone_rows()),
not just a warning like every other model's own max_channels_per_zone check
(codeplug._check_limits()).
"""

from __future__ import annotations

import csv
import io
import re
import warnings
from dataclasses import dataclass

from codeplug import (
    APRS_FREQUENCIES,
    Codeplug,
    DEFAULT_NAME_CHARS,
    GeneratedChannel,
    GeneratedZone,
    band_digits,
    is_swl_callsign,
    sanitize_channel_name,
)
from repeaters import Repeater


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
    max_contacts: int = 1024
    max_tg_lists: int = 76
    max_contacts_per_tg_list: int = 32
    max_dtmf_contacts: int = 32
    channel_name_max_length: int = 16
    channel_name_allowed_chars: str = DEFAULT_NAME_CHARS
    modes: tuple[str, ...] = ("FM", "DMR")
    bands: tuple[str, ...] = ("2m", "70cm")
    supports_gps: bool = False


OPENGD77_MODELS = {
    model.name: model
    for model in [
        OpenGD77Model("GD77"),
        # GD-77S: single 16-position rotary channel selector - only the first 16 channels of
        # any zone are reachable on the radio itself (see the module docstring/build_zone_rows()).
        OpenGD77Model("GD77s", max_channels_per_zone=16),
        OpenGD77Model("DM1801"),
        OpenGD77Model("RD5R"),
        OpenGD77Model("MD9600/RT90"),
        OpenGD77Model("MD-UV380RT/RT3S"),
        OpenGD77Model("MD-UV380RT GPS/RT3S GPS", supports_gps=True),
        OpenGD77Model("DM-1701/RT-84"),
        OpenGD77Model("MD-2017/RT-82"),
    ]
}

CHANNELS_CSV_HEADER = [
    "Channel Number", "Channel Name", "Channel Type", "Rx Frequency", "Tx Frequency",
    "Bandwidth (kHz)", "Colour Code", "Timeslot", "Contact", "TG List", "DMR ID",
    "TS1_TA_Tx", "TS2_TA_Tx ID", "RX Tone", "TX Tone", "Squelch", "Power", "Rx Only",
    "Zone Skip", "All Skip", "TOT", "VOX", "No Beep", "No Eco",
]
# Always appended to CHANNELS_CSV_HEADER - see the module docstring.
CHANNELS_CSV_GPS_COLUMNS = ["APRS", "Latitude", "Longitude"]

ZONES_CSV_HEADER = ["Zone Name"] + [f"Channel {n}" for n in range(1, 81)]

# Confirmed from a real CPS-exported Contacts.csv sample - "ID Type" is "Group" or
# "Private", "TS Override" is "1"/"2" (or blank - see _assign_timeslot()'s own docstring for
# what an empty value would mean, though this generator always fills it in).
CONTACTS_CSV_HEADER = ["Contact Name", "ID", "ID Type", "TS Override"]

# Confirmed from a real CPS-exported TG_Lists.csv sample - one row per RX group list, up to
# 32 member contacts (OpenGD77Model.max_contacts_per_tg_list), referenced by name from a
# digital channel's own "TG List" column.
TG_LIST_CSV_HEADER = ["TG List Name"] + [f"Contact{n}" for n in range(1, 33)]
TG_LIST_NAME = "Angepinnt"  # holds codeplug.resolved_talkgroups' own pinned-first entries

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

# Matches one "CALLSIGN-SSID" digipeater hop, e.g. "WIDE1" + "1" out of "WIDE1-1" - used to
# split OpenGD77Config.aprs_digipeater_path (the same free-form "WIDE1-1WIDE2-1"-style
# string AnyTone's own Digipeater Path column takes literally) into this format's separate
# Via1/Via1 SSID/Via2/Via2 SSID columns, since OpenGD77's CSV format has no single
# path-string column of its own.
_DIGIPEATER_HOP_RE = re.compile(r"([A-Z0-9]+)-(\d+)")

APRS_FALLBACK_FREQUENCY_MHZ = 144.8  # analog 2m APRS calling frequency, same convention as anytone.py


@dataclass
class OpenGD77Config:
    """Configuration for one OpenGD77 codeplug build.

    callsign/device_id identify the codeplug itself - the operator and radio it's
    programmed for - deliberately separate from any callsign used elsewhere in cpgen
    to authenticate against repeaterbook.com/radioid.net/BrandMeister.

    default_contact_id/aprs_digipeater_path/aprs_comment are manufacturer-independent
    fields (config.CpgenConfig.generic_settings/codeplugs()'s own "generic:" handling
    layers them in before this dataclass is constructed) - AnytoneConfig declares the same
    three field names for the same reason. default_contact_id is the DMR contact/TG a
    digital channel falls back to when codeplug.resolved_default_talkgroup is unset (see
    _digital_channel()) - unlike AnyTone, there's no separate default_contact_name/
    default_contact_call_type here, since Contacts.csv always has a real name for any ID
    that's actually pinned (see build_contact_rows()); an ID with no pinned name falls back
    to the bare ID string as its own display name.
    """

    model: str
    callsign: str = ""  # the codeplug's own callsign; NOT the API-auth callsign
    device_id: str = ""  # e.g. "HT1", "Mobile" - distinguishes this codeplug from others of the same callsign
    default_contact_id: str = "7"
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
    or (if the repeater is on a network for this mode) "DB0ABC-70BRANDMEISTER", sanitized and
    truncated to `model`'s naming limits. Called once per (repeater, mode[, network]) by
    Codeplug.generate_zones() to build codeplug.channels, which this module's own
    build_channels() then reads.
    """
    label = network or mode
    name = f"{repeater.callsign or 'REPEATER'}-{band_digits(repeater.band)}{label}"
    return sanitize_channel_name(name, model.channel_name_allowed_chars, model.channel_name_max_length)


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
    Freely overridable afterward in the CPS - this is only ever a starting point."""
    return "1" if len(str(talkgroup_id)) <= 3 else "2"


def build_contact_rows(codeplug: Codeplug) -> list[dict[str, str]]:
    """Build Contacts.csv rows: every talkgroup in codeplug.resolved_talkgroups (see
    cpgen.py's _resolve_talkgroups() - BrandMeister's global registry plus any explicitly-
    named "talkgroups:" config entries, pinned config entries first) as a "Group" contact,
    then every codeplug.resolved_contacts entry (cpgen.py's _resolve_contacts(), from
    "contacts:") as a "Private" contact - same two-part structure as
    anytone.build_talkgroup_rows()'s own DMRTalkGroups.CSV, just with an added TS Override
    column (see _assign_timeslot())."""
    rows = [
        {"Contact Name": name, "ID": str(talkgroup_id), "ID Type": "Group", "TS Override": _assign_timeslot(talkgroup_id)}
        for talkgroup_id, name in codeplug.resolved_talkgroups
    ]
    rows.extend(
        {"Contact Name": name, "ID": str(dmr_id), "ID Type": "Private", "TS Override": _assign_timeslot(dmr_id)}
        for name, dmr_id in codeplug.resolved_contacts
    )
    return rows


def build_tg_list_rows(codeplug: Codeplug) -> list[dict[str, str]]:
    """Build TG_Lists.csv rows - a single TG_LIST_NAME list holding the first
    max_contacts_per_tg_list (32) entries of codeplug.resolved_talkgroups, which are already
    pinned-first ordered (see build_contact_rows()'s own docstring) - so this ends up being
    exactly the pinned "talkgroups:" config entries plus the always-pinned 8/Regional and
    9/Local, in priority order, truncated at 32 if there happen to be more pins than that.
    Empty (no rows at all) if there are no talkgroups to begin with."""
    if not codeplug.resolved_talkgroups:
        return []
    row: dict[str, str] = {"TG List Name": TG_LIST_NAME}
    for index, (_talkgroup_id, name) in enumerate(codeplug.resolved_talkgroups[:32], start=1):
        row[f"Contact{index}"] = name
    return [row]


def build_dtmf_rows() -> list[dict[str, str]]:
    """DTMF.csv has no corresponding cpgen config concept - always header-only (see the
    module docstring)."""
    return []


def _parse_digipeater_hops(path: str) -> tuple[str, str, str, str]:
    """Splits a "WIDE1-1WIDE2-1"-style digipeater path (OpenGD77Config.aprs_digipeater_path -
    the same free-form string AnyTone's own "Digipeater Path" column takes literally) into
    (Via1, Via1 SSID, Via2, Via2 SSID) - up to the first two hops found; a shorter path (e.g.
    "WIDE1-1" alone) leaves the second pair empty."""
    hops = _DIGIPEATER_HOP_RE.findall(path.upper())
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
    (APRS_FREQUENCIES[0], codeplug.py's own CALL/APRS zone at 144.800 MHz) - explicitly
    requested as every OTHER channel's own default "APRS" column value: "setze jeden
    Channel per default auf APRS im ersten Kanal, den wir in der APRS-Tabelle auf 144.800
    konfiguriert haben." Matched by `repeater.callsign` (set to the plan's own label,
    "APRS 2M", by codeplug._build_call_aprs_channels()) rather than by name, since a
    channel's own final `.name` can differ after truncation/dedup - the callsign never
    changes. "None" (OpenGD77's own "no APRS" sentinel) if no such channel exists at all -
    2m ruled out by model.bands (see _build_call_aprs_channels()'s own device_bands
    filter)."""
    return next(
        (channel.name for channel in codeplug.channels if channel.repeater.callsign == APRS_FREQUENCIES[0][0]),
        "None",
    )


def build_channels(config: OpenGD77Config, codeplug: Codeplug) -> list[dict[str, str]]:
    """Build Channels.csv rows from codeplug.channels (see Codeplug.generate_zones)."""
    aprs_channel_name = _default_aprs_channel_name(codeplug)
    channels: list[dict[str, str]] = []
    for generated in codeplug.channels:
        if generated.mode == "FM":
            channels.append(_analog_channel(generated, config, aprs_channel_name))
        elif generated.mode == "DMR":
            channels.append(_digital_channel(generated, config, codeplug, aprs_channel_name))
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
            "Zones.csv": _zones_to_csv(build_zone_rows(codeplug.zones, model)).encode("utf-8"),
            "Contacts.csv": _contacts_to_csv(contact_rows).encode("utf-8"),
            "TG_Lists.csv": _tg_lists_to_csv(build_tg_list_rows(codeplug)).encode("utf-8"),
            "DTMF.csv": _dtmf_to_csv(build_dtmf_rows()).encode("utf-8"),
            "APRS.csv": _aprs_to_csv(build_aprs_rows(self.config, codeplug)).encode("utf-8"),
        }
        return codeplug


def _analog_channel(generated: GeneratedChannel, config: OpenGD77Config, aprs_channel_name: str) -> dict[str, str]:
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
        "RX Tone": _tone(repeater.ctcss_downlink),
        "TX Tone": _tone(repeater.ctcss_uplink),
        "Squelch": "Disabled",
        **_common_fields(generated),
        **_gps_fields(aprs_channel_name),
    }
    return row


def _resolve_default_contact(config: OpenGD77Config, codeplug: Codeplug) -> tuple[int, str]:
    """(talkgroup_id, contact_name) for a digital channel with no explicit
    codeplug.resolved_default_talkgroup - config.default_contact_id, with its display name
    looked up from codeplug.resolved_talkgroups if that ID happens to be pinned there too
    (e.g. the common case of pinning 7/XLX both as the device default and as an explicit
    "talkgroups:" entry), falling back to the bare ID as its own name otherwise - there's no
    separate default_contact_name field here the way AnytoneConfig has one, since a pinned
    Contacts.csv entry already supplies a real name whenever one exists."""
    try:
        talkgroup_id = int(config.default_contact_id)
    except (TypeError, ValueError):
        return 0, config.default_contact_id
    name = next((name for tg_id, name in codeplug.resolved_talkgroups if tg_id == talkgroup_id), None)
    return talkgroup_id, name or f"{talkgroup_id}/{talkgroup_id}"


def _digital_channel(
    generated: GeneratedChannel, config: OpenGD77Config, codeplug: Codeplug, aprs_channel_name: str
) -> dict[str, str]:
    repeater = generated.repeater
    if codeplug.resolved_default_talkgroup is not None:
        talkgroup_id, contact_name = codeplug.resolved_default_talkgroup
        # already "<id>/<name>" - see cpgen.py's _resolve_default_talkgroup()
    else:
        talkgroup_id, contact_name = _resolve_default_contact(config, codeplug)
    row = {
        "Channel Name": generated.name,
        "Channel Type": "Digital",
        "Rx Frequency": f"{repeater.rx_frequency:.5f}",
        "Tx Frequency": f"{repeater.tx_frequency:.5f}",
        "Bandwidth (kHz)": "",
        "Colour Code": str(repeater.color_code) if repeater.color_code is not None else "1",
        "Timeslot": _assign_timeslot(int(talkgroup_id)),
        "Contact": contact_name,
        "TG List": TG_LIST_NAME if codeplug.resolved_talkgroups else "None",
        "DMR ID": "None",
        "TS1_TA_Tx": "Off",
        "TS2_TA_Tx ID": "Off",
        "RX Tone": "",
        "TX Tone": "",
        "Squelch": "",
        **_common_fields(generated),
        **_gps_fields(aprs_channel_name),
    }
    return row


def _common_fields(generated: GeneratedChannel) -> dict[str, str]:
    return {
        "Power": "Master",
        "Rx Only": "Yes" if generated.listen_only else "No",
        "Zone Skip": "No",
        "All Skip": "No",
        "TOT": "0",
        "VOX": "Off",
        "No Beep": "No",
        "No Eco": "No",
    }


def _gps_fields(aprs_channel_name: str) -> dict[str, str]:
    return {"APRS": aprs_channel_name, "Latitude": "0", "Longitude": "0"}


def _tone(value: float | None) -> str:
    return f"{value:.1f}" if value else "None"


def _channels_to_csv(channels: list[dict[str, str]]) -> str:
    header = CHANNELS_CSV_HEADER + CHANNELS_CSV_GPS_COLUMNS
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=header, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(channels)
    return output.getvalue()


def build_zone_rows(zones: list[GeneratedZone], model: OpenGD77Model) -> list[dict[str, str]]:
    """Build Zones.csv rows from codeplug.zones (see Codeplug.generate_zones). Each zone is
    truncated to model.max_channels_per_zone (80 for every model except GD-77S, which is
    hard-limited to 16 - see the module docstring/OPENGD77_MODELS) - a real restriction, not
    just a warning, since anything past that position in a zone is physically unreachable on
    that specific radio regardless of what the CSV itself could otherwise hold."""
    rows = []
    for zone in zones:
        members = zone.channels[: model.max_channels_per_zone]
        if len(members) < len(zone.channels):
            warnings.warn(
                f"Zone {zone.name!r} has {len(zone.channels)} channels, truncated to "
                f"{model.name}'s {model.max_channels_per_zone}-channel-per-zone limit - "
                f"{len(zone.channels) - len(members)} channel(s) dropped from this zone."
            )
        row = {"Zone Name": zone.name}
        for index, channel in enumerate(members, start=1):
            row[f"Channel {index}"] = channel.name
        rows.append(row)
    return rows


def _zones_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=ZONES_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def _contacts_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=CONTACTS_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def _tg_lists_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=TG_LIST_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def _dtmf_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=DTMF_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def _aprs_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=APRS_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()
