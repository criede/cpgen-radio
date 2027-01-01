"""Builds an AnyTone codeplug (Channel.CSV + Zone.CSV + ScanList.CSV + RoamingChannel.CSV +
RoamingZone.CSV + RadioIDList.CSV + TalkGroups.CSV + APRS.CSV + ReceiveGroupCallList.CSV +,
when any GPS-roaming-flagged zone exists, GPSRoaming.CSV - the AT-D890UV alone names four of
these with an extra "DMR" prefix, see AnytoneModel.dmr_filename_prefix) from a Repeater list,
packaged as a ZIP with an Import-From-File-List manifest (Anytone.LST) that also always
references every further CPS-recognized slot (AM/NXDN/signaling/hotkey/... - unrelated to
repeaters entirely) a real CPS "Export All" project's own LST does, bundling a real, static
copy of each from anytone_templates/ - see LST_SLOT_INDEX_D890UV/LST_SLOT_INDEX_DEFAULT's own
comments for why: a real "Import from File List" run confirmed live to error out and hang the
whole CPS application when handed a PARTIAL LST (only the slots this module had real
per-codeplug content for), rather than the full, real slot shape it evidently always expects.

Channel.CSV/APRS.CSV column layouts and default values are taken verbatim from a real
AnyTone CPS "Export All" (AT-D890UV) so the output re-imports cleanly via Tools -> Import
-> Import from File List. APRS.CSV's real exported row is 4 columns shorter than its own
header - "APRS TG", "Call Type", "Repeater Activation Delay[ms]" and "APRS TX Tone" never
appear in real data - and drops any "Receive FilterN/Call SignN/SSIDN" triplet beyond the
last one actually populated. Since this generator sets up no DMR ID receive filters, its
own APRS.CSV header is trimmed the same way, down to zero filter blocks, so header and
data columns line up 1:1.

DMRZone.CSV's format isn't from a real captured export - no sample was available - so it's
taken from two independent, actively-used community codeplug generators
(K7ABD/anytone-config-builder, n7ekb/cps-import-builder) that agree on the same columns
and are both built specifically to produce AnyTone-CPS-importable files. Both distinguish
an older AT-D868UV format (5 columns, no per-member frequency lists) from the D878UV/
D578UV/D890UV format (11 columns, with them) - see AnytoneModel.zone_frequency_columns.

ScanList.CSV is only generated for zones actually flagged GeneratedZone.scan_list=True - an
opt-in per-zone selection ("scan_zone_names"/"scan_dok_zones"/"scan_distrikt_zones" - see
codeplug.Codeplug.generate_zones()/build_scan_list_rows()); country/prefix and hotspot zones
can never become one.

RoamingChannel.CSV/RoamingZone.CSV are built from geo_zones marked "roaming_zone" instead -
see build_roaming_channel_rows()/build_roaming_zone_rows() and their own header comments
for what's confirmed vs. inferred.
"""

from __future__ import annotations

import csv
import functools
import io
import math
import re
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

from codeplug import (
    BUSINESS_RADIO_NOT_DECLARED,
    Codeplug,
    DEFAULT_CONTACT_CALL_TYPE,
    channel_contact,
    contact_list,
    country_suffixes,
    DEFAULT_DEVICE_MODES,
    DEFAULT_NAME_CHARS,
    default_channel_name,
    GeneratedChannel,
    GeneratedZone,
    RoamingChannel,
    band_digits,
    build_receive_group_lists,
    receive_group_chooser,
    is_swl_callsign,
    is_synthetic_aprs_channel,
    normalize_device_modes,
    resolve_aprs_via,
    sanitize_zone_name,
)
from repeaters import Repeater, plain_text
from tx_power import PowerLevel, channel_power_level, level_keys



class AnytoneError(RuntimeError):
    """Raised for invalid AnyTone configuration, such as an unknown radio model."""


@dataclass(frozen=True)
class AnytoneModel:
    """One supported AnyTone radio and its channel/zone-list capacity.

    max_zones/max_channels_per_zone (250/250) come from AnyTone's own published spec
    sheet for the D868UV/D878UV/D890UV/D578UV family (all share one CPS/firmware
    platform); a community forum post claims 160 channels/zone instead, but the
    vendor's own figure is used here as the more authoritative source.
    channel_name_max_length (16) matches the truncation this module's own channel-name
    building already assumed; there's no independent vendor confirmation of an exact
    field-length limit, so treat it as a practical convention, not a verified spec.
    max_roaming_channels (250) - the device-wide RoamingChannel.CSV total - see
    build_roaming_channel_rows(). max_roaming_channels_per_zone (64) - the most members a
    single RoamingZone.CSV entry can hold - see build_roaming_zone_rows().
    max_roaming_zones (64) - the device-wide RoamingZone.CSV row total, across the whole
    D868UV/D878UV/D890UV/D578UV family - user-confirmed, not independently verified against
    a published spec sheet.
    modes: this whole family is an analog-FM/DMR radio - it has no C4FM, D-Star, NXDN,
    P25, M17 or TETRA hardware, so those modes are never supported regardless of model.
    bands: this whole family is a 2m/70cm dual-bander - no 23cm/33cm/6m/4m/1.25m hardware,
    so a repeater on any other band is dropped before it ever becomes a channel (see
    codeplug._build_channels()) - a real CPS import rejected a codeplug containing 23cm
    channels outright.
    zone_frequency_columns: False for the older AT-D868UV DMRZone.CSV layout (no per-member
    RX/TX frequency lists); True for the D878UV/D578UV/D890UV layout that has them - see
    the module docstring.
    contact_column_name: Channel.CSV's digital-contact column is named "Contact" on every
    model except the AT-D890UV, which alone calls it "Contact/Talk Group" - same content
    either way, just a different header.
    dmr_filename_prefix: CONFIRMED LIVE from two real, independently captured "Export All"
    projects (one AT-D890UV, one AT-D878UV) that the AT-D890UV ALONE names four otherwise
    identical files with a "DMR" prefix the rest of the family doesn't use at all: DMRZone.CSV
    (vs. plain Zone.CSV), DMRTalkGroups.CSV (vs. TalkGroups.CSV), DMRReceiveGroupCallList.CSV
    (vs. ReceiveGroupCallList.CSV) and DMRDigitalContactList.CSV (vs. DigitalContactList.CSV,
    a static template - see _FAMILY_TEMPLATE_FILENAMES). Content is identical either way (a
    real AT-D878UV export's own Zone.CSV/TalkGroups.CSV/ReceiveGroupCallList.CSV/
    DigitalContactList.CSV match this module's own generated content byte-for-byte apart
    from the filename) - only ever used to compute the right key for build_codeplug()'s own
    `files` dict, via zone_csv_name/talkgroups_csv_name/receive_group_csv_name/
    digital_contact_list_csv_name below. Not yet independently confirmed for the D868UV/
    D578UV specifically (only ever captured from one AT-D890UV project and one AT-D878UV
    project) - applied uniformly to "every model but the D890UV" on the same "one shared
    CPS/firmware platform" assumption every other family-wide constant here already relies
    on; flag for correction if a D868UV/D578UV export ever turns out to differ.
    lst_slot_index: which Anytone.LST slot table (see LST_SLOT_INDEX_D890UV/
    LST_SLOT_INDEX_DEFAULT) this model's own real "Export All" project uses - CONFIRMED LIVE
    the AT-D890UV alone has 38 real slots (13 more CSV types than the rest: AM air-band/AM
    zone, NXDN-family lists, MDC1200 signaling, a separate top-level EncryptionCode.CSV, and
    two Whitelist files - all missing entirely from a real AT-D878UV "Export All", which
    only ever has 25). Same "confirmed for 890 and 878, applied uniformly elsewhere" caveat
    as dmr_filename_prefix above.
    max_scan_list_channels - the most members a single ScanList.CSV entry can hold - CONFIRMED
    LIVE per-model, by deliberately filling a real ScanList.CSV entry in each model's own CPS
    until it refused any more members: 50 for the D878UV/D578UV family (the class default
    below - an EARLIER guess of 105, since discarded, turned out to be wrong; the ORIGINAL
    guess of 50 this project started with was actually right all along), 100 for the
    AT-D890UV specifically (its own CPS/data format genuinely differs elsewhere too - see
    contact_column_name), 32 for the AT-D868UV (its own older, simpler zone_frequency_columns
    =False format) - see build_scan_list_rows().
    max_scan_lists (250) - the device-wide ScanList.CSV row total, across the whole
    D868UV/D878UV/D890UV/D578UV family - user-confirmed, not independently verified against
    a published spec sheet.
    max_contacts (10000) - the CPS's own "Contacts -> Talk Groups" list cap (what
    DMRTalkGroups.CSV holds - codeplug.resolved_talkgroups + codeplug.resolved_contacts
    combined, see build_talkgroup_rows()), per AnyTone's own published spec sheets,
    identical across the whole D868UV/D878UV/D578UV/D890UV family (same shared CPS/firmware
    platform noted above) - not to be confused with the much larger "Digital Contacts"
    radio-ID database figure (150,000-500,000 depending on generation) some spec sheets
    also quote, which is a different list (RadioIDList.CSV) entirely.
    """

    name: str
    category: str  # "handheld" or "mobile"
    max_channels: int
    max_zones: int = 250
    max_channels_per_zone: int = 250
    channel_name_max_length: int = 16
    channel_name_allowed_chars: str = DEFAULT_NAME_CHARS
    modes: frozenset[str] = DEFAULT_DEVICE_MODES
    bands: tuple[str, ...] = ("2m", "70cm")
    zone_frequency_columns: bool = True
    max_roaming_channels: int = 250
    max_roaming_channels_per_zone: int = 64
    max_roaming_zones: int = 64
    # Roaming zones as objects of their own (RoamingZone.CSV), separate from normal zones.
    # AnyTone has them, so BrandMeister-cluster roaming zones are generated.
    separate_roaming_zones: bool = True
    # Channel transmit power levels, lowest first: (Channel.CSV "Transmit Power", watts).
    # Names 10057-10060 of the CPS's language/english.ini (D878UV 3.04, D878UVII 4.00, D890UV
    # 1.05); APRS.CSV takes the same list as numbers 0-3. Watts: the vendor manuals'
    # "Power Output" ("VHF: 7/5/2.5/1W, UHF: 6/5/2.5/1W" - AT-D868UV and AT-D878UV series).
    power_levels: tuple[PowerLevel, ...] = (
        PowerLevel("Low", 1, 1), PowerLevel("Mid", 2.5, 2.5), PowerLevel("High", 5, 5), PowerLevel("Turbo", 7, 6))
    contact_column_name: str = "Contact"
    max_scan_list_channels: int = 50
    max_scan_lists: int = 250
    max_contacts: int = 10000
    # ReceiveGroupCallList.CSV's own device-wide row total and per-list member cap - user-
    # provided, not independently verified against a published spec sheet, same status as
    # max_scan_list_channels/max_scan_lists above. max_contacts_per_tg_list (32) is a
    # uniform limit shared with OpenGD77Model.max_contacts_per_tg_list - see
    # codeplug.MAX_RECEIVE_GROUP_LIST_MEMBERS.
    max_tg_lists: int = 250
    max_contacts_per_tg_list: int = 32
    # "GPS Roaming" table row cap (Optional Settings > GPS Ranging) - a separate,
    # GPS-position-triggered feature, unrelated to max_roaming_channels/max_roaming_zones
    # above (DMR frequency roaming) - user-provided, not independently verified against a
    # published spec sheet, same status as max_scan_list_channels/max_scan_lists.
    max_gps_roaming_zones: int = 32
    # "" for every model but the AT-D890UV, which alone uses "DMR" - see this class's own
    # docstring above for what this actually changes (four filenames, in build_codeplug()'s
    # own `files` dict, via the properties right below).
    dmr_filename_prefix: str = ""
    # False only for the AT-D890UV, TEMPORARILY - see build_scan_list_rows()'s own
    # "model.scan_lists_supported" docstring for the confirmed-live crash this works around.
    scan_lists_supported: bool = True
    # Satellite records (Tool > GPS Satellite Data Update), reverse-engineered, no AnyTone
    # spec: AT-D890UV 25 (codeplug-studio at-d890uv/limits.ts: a fixed table ending at
    # 0x4A831FF; one record per transmitter, so FM and APRS of one satellite take two).
    # D578UV and D868UV none (qdmr *_limits.cc), D878UV none from firmware 4.00 (removed for
    # lack of room; 3.04-3.08N had it, size not confirmed). Owner research, 2026-12-25.
    # Checked 2026-12-25: AT-D168UV has the satellite menu since firmware V1.03 (Bridgecom
    # "Change Log - D168UV FW_CPS.pdf", V1.03-V1.07 satellite fixes; 25 from qdmr
    # d168uv_limits.cc); AT-D890UV tracking with Doppler, not in full duplex (AMSAT-SM,
    # 2026-02-16); D878UV/UVII "Remove the Satellite function" in V4.00 (Bridgecom/Wouxun
    # change logs). AT-D578UV III Pro/Plus: no source found, so 0.
    # cpgen installs none of them yet (TODO.md).
    satellite_capacity: int = 0
    # Whether the radio can send/receive analog (AFSK) APRS at all - gates the synthetic
    # "APRS 2M"/"APRS 70CM" channels and the GUI's analog-APRS SSID/symbol fields.
    analog_aprs: bool = True
    # Whether the radio can send APRS position reports over DMR (to an APRS talkgroup/
    # destination ID) - gates the GUI's per-codeplug "APRS-Talkgroups" section.
    dmr_aprs: bool = True
    # Whether automatic alphabetical country/prefix ("#") zones may be generated at all.
    # The configured "countries:" are still fetched either way - geo/DOK/hotspot zones need
    # that repeater data - only the country zones themselves are suppressed.
    country_zones: bool = True
    # codeplug.business_radio_conformity(): every AnyTone EU manual declares amateur use
    # only (EU TX 144-146/430-440 MHz); the D890UV DoC lists no land-mobile standard at all.
    business_radio_conformity: str = BUSINESS_RADIO_NOT_DECLARED

    def __post_init__(self) -> None:
        normalize_device_modes(self)

    @property
    def aprs_send_via(self) -> bool:
        """The codeplug setting "APRS senden über" (AnytoneConfig.aprs_via) needs both paths."""
        return self.analog_aprs and self.dmr_aprs

    @property
    def zone_csv_name(self) -> str:
        return f"{self.dmr_filename_prefix}Zone.CSV"

    @property
    def talkgroups_csv_name(self) -> str:
        return f"{self.dmr_filename_prefix}TalkGroups.CSV"

    @property
    def receive_group_csv_name(self) -> str:
        return f"{self.dmr_filename_prefix}ReceiveGroupCallList.CSV"

    @property
    def digital_contact_list_csv_name(self) -> str:
        return f"{self.dmr_filename_prefix}DigitalContactList.CSV"

    @property
    def is_d890uv(self) -> bool:
        """Whether this model is the AT-D890UV specifically - the ONE model this whole
        module has ever confirmed a real "Export All" from that differs from the rest of the
        family in more ways than just its own contact_column_name (dmr_filename_prefix,
        lst_slot_index, template_family, and build_aprs_row()'s own extra "default"-family-
        only columns all key off THIS one flag, kept as a single source of truth rather than
        letting each vary independently - no other combination is representable)."""
        return bool(self.dmr_filename_prefix)

    @property
    def lst_slot_index(self) -> dict[str, int]:
        """See this class's own docstring on `lst_slot_index` (the property's own name
        deliberately matches what it would have been as a plain field, were it not derived
        from is_d890uv instead)."""
        return LST_SLOT_INDEX_D890UV if self.is_d890uv else LST_SLOT_INDEX_DEFAULT

    @property
    def template_family(self) -> str:
        """See _static_template_files()'s own `family` parameter / _FAMILY_TEMPLATE_FILENAMES."""
        return "d890uv" if self.is_d890uv else "default"


HANDHELD_MODELS = [
    AnytoneModel("AT-D868UV", "handheld", 4000, zone_frequency_columns=False, max_scan_list_channels=32),
    AnytoneModel("AT-D878UV", "handheld", 4000),
    AnytoneModel("AT-D878UV Plus", "handheld", 4000),
    AnytoneModel("AT-D878UV II", "handheld", 4000),
    # Its leaflet says 0.2 W for Low, the series manual 1 W; ARRL measured the leaflet's figures
    # and more on VHF (QST October 2023: 8.7/6.0/2.6/0.23 W, UHF 6.8/4.9/2.5/0.25 W).
    AnytoneModel("AT-D878UV II Plus", "handheld", 4000, power_levels=(
        PowerLevel("Low", 0.2, 0.2, 0.23, 0.25), PowerLevel("Mid", 2.5, 2.5, 2.6),
        PowerLevel("High", 5, 5, 6), PowerLevel("Turbo", 7, 6, 8.7, 6.8))),
    AnytoneModel(
        "AT-D890UV", "handheld", 4000, contact_column_name="Contact/Talk Group", max_scan_list_channels=100,
        dmr_filename_prefix="DMR", scan_lists_supported=False, satellite_capacity=25,
        # Manual, "Power Output": VHF 7/5/2.5/0.2 W, UHF 6/5/2.5/0.2 W.
        power_levels=(PowerLevel("Low", 0.2, 0.2), PowerLevel("Mid", 2.5, 2.5),
                      PowerLevel("High", 5, 5), PowerLevel("Turbo", 7, 6)),
    ),
    # Owner request (2026-12-25). qdmr d168uv_limits.cc: 4000 channels, 250 zones of 250,
    # 10000 contacts, 250 RX group lists, 64 roaming zones of 64 - the D878UVII's numbers,
    # so the family defaults apply; 25 satellites. Its CPS CSV columns are assumed to be the
    # D878 family's (not checked against a real D168UV CPS export).
    # Power: manual VHF 5/2.5/1/0.2 W, UHF 4.5/2.5/0.5/0.2 W; Miklor's wattmeter read up to
    # three times that below Turbo (VHF 5.1/3.2/2.0/0.7 W, UHF 4.5/3.4/1.4/0.5 W).
    AnytoneModel("AT-D168UV", "handheld", 4000, satellite_capacity=25, power_levels=(
        PowerLevel("Low", 0.2, 0.2, 0.7, 0.5), PowerLevel("Mid", 1, 0.5, 2, 1.4),
        PowerLevel("High", 2.5, 2.5, 3.2, 3.4), PowerLevel("Turbo", 5, 4.5, 5.1))),
]
# AT-D578UV/UVIII manual; ARRL measured 50/21.2/9/1 W and 35/18.8/8.8/0.9 W (QST June 2020).
_D578_POWER_LEVELS = (
    PowerLevel("Low", 1, 1), PowerLevel("Mid", 10, 10), PowerLevel("High", 25, 25), PowerLevel("Turbo", 55, 40))
MOBILE_MODELS = [
    AnytoneModel(name, "mobile", 4000, power_levels=_D578_POWER_LEVELS)
    for name in ("AT-D578UV", "AT-D578UV Plus", "AT-D578UV III", "AT-D578UV III Pro")
]
ANYTONE_MODELS = {model.name: model for model in HANDHELD_MODELS + MOBILE_MODELS}

# DMRReceiveGroupCallList.CSV - CONFIRMED from a real, populated AT-D890UV CPS export
# (unlike this module's first two guesses, this one included an actual DATA row, not just a
# bare header): "No.","Group Name","Contact","Contact TG/DMR ID" - the REAL row shape is one
# row per GROUP (matching this module's very first guess on THAT point), but "Contact"/
# "Contact TG/DMR ID" each hold a PIPE-separated list of every member's own Name/numeric ID,
# in the same "|"-joined-list convention every other multi-value AnyTone column already uses
# here (ScanList.CSV's "Scan Channel Member" etc.) - NOT one column per member up to 32
# (Contact1.."Contact32", this module's actual first guess) and NOT one row per member
# (its second guess, based only on the bare header with no data row to reveal this) - both
# of those are what real CPS was rejecting with "ImportFromFileError". "No." is a single
# index counting every GROUP row (matching every other Anytone CSV's own "No." convention).
# Up to 32 members per list - see AnytoneModel.max_contacts_per_tg_list. The real CPS
# filename itself is "DMRReceiveGroupCallList.CSV", not "ReceiveGroupCallList.CSV" (this
# module's own earlier guess) - see LST_SLOT_INDEX's own comment, confirmed from the same
# real export's own containing project's LST.
RECEIVE_GROUP_CSV_HEADER = ["No.", "Group Name", "Contact", "Contact TG/DMR ID"]

# GPSRoaming.CSV - CONFIRMED from a real user-provided export (unlike this module's own
# first attempt at this header, which guessed at APRS.CSV's own degree/minute-hundredths
# convention; the real file uses degree/minute/SECOND instead - see
# _to_degrees_minutes_seconds()). Real, confirmed details:
# - "Zone" is NOT a name - it is the zero-based position in codeplug.zones
#   (one less than the regular Zone.CSV/DMRZone.CSV "No.") - GPS Roaming's real job is "when GPS enters this circle,
#   switch to zone #N", not carrying its own separate label at all.
# - "North or South"/"East or West" are both "0" for every real (northern/eastern-hemisphere,
#   i.e. real German OV/Distrikt) row in the sample - 0 = North / 0 = East (the opposite of
#   what APRS.CSV's own "East or West Hemisphere" field uses for East, confirmed by this
#   real GPSRoaming.CSV sample specifically - the two files evidently don't share one
#   convention, so this one must NOT reuse APRS.CSV's own hemisphere flag verbatim).
# - The table is a FIXED 32 rows (AnytoneModel.max_gps_roaming_zones) - every unused slot
#   is still a real row, "OnOff"="0" with placeholder zeros (see build_gps_roaming_rows()).
GPS_ROAMING_CSV_HEADER = [
    "OnOff", "Zone", "Latitude Degree", "North or South", "Longtitude Degree", "East or West",
    "Latitude Minute", "Latitude Minute1", "Longtitude Minute", "Longtitude Minute1", "Radius(Meter)",
]

# One real, always-blank GPSRoaming.CSV row - see GPS_ROAMING_CSV_HEADER's own comment on
# why the table is always exactly 32 rows regardless of how many GPS roaming zones this
# codeplug actually has.
_GPS_ROAMING_EMPTY_ROW = {
    "OnOff": "0", "Zone": "0", "Latitude Degree": "0", "North or South": "0",
    "Longtitude Degree": "0", "East or West": "0", "Latitude Minute": "00.00",
    "Latitude Minute1": "00.00", "Longtitude Minute": "00.00", "Longtitude Minute1": "00.00",
    "Radius(Meter)": "0",
}

CHANNEL_CSV_HEADER = [
    "No.", "Channel Name", "Receive Frequency", "Transmit Frequency", "Channel Type", "Transmit Power", "Band Width",
    "CTCSS/DCS Decode", "CTCSS/DCS Encode", "Contact/Talk Group", "Contact/Talk Group Call Type",
    "Contact/Talk Group TG/DMR ID", "Radio ID", "Busy Lock/TX Permit", "Squelch Mode", "Optional Signal",
    "DTMF ID", "2Tone ID", "5Tone ID", "PTT ID", "RX Color Code", "Slot", "Scan List", "Receive Group List",
    "PTT Prohibit", "Reverse", "Digital Duplex", "Slot Suit", "AES Digital Encryption", "Digital Encryption",
    "Call Confirmation", "Talk Around(Simplex)", "Work Alone", "Custom CTCSS", "2TONE Decode", "Ranging",
    "Idle TX", "APRS RX", "Analog APRS PTT Mode", "Digital APRS PTT Mode", "APRS Report Type",
    "Digital APRS Report Channel", "Correct Frequency[Hz]", "SMS Confirmation", "Exclude channel from roaming",
    "DMR MODE", "DataACK Disable", "R5toneBot", "R5ToneEot", "Auto Scan", "Ana APRS Mute",
    "Send Talker Alias DMR/NX", "AnaAprsTxPath", "ARC4", "ex_emg_kind", "Rpga_Mdc", "DisturEn", "DisturFreq",
    "dmr_crc_ignore", "compand", "tx_talkalaes", "dup_call", "tx_int", "BtRxState", "idle_tx", "nxdn_wn",
    "NxdnRpga", "nxdnSqCon", "NxdnTxBusy", "NxDnPttId", "EnRan", "DeRan", "NxdnEncry", "NxdnGroupId",
    "NxdnIdNum", "NxdnStateNum", "txcc",
]

# Boilerplate columns copied verbatim from a real "A-Analog"/"D-Digital" row of an
# exported Channel.CSV; only the fields the caller overrides below actually vary.
_ANALOG_TEMPLATE_VALUES = [
    "1", "A1448-2FM", "144.80000", "144.80000", "A-Analog", "Turbo", "12.5K", "Off", "Off", "XLX", "Group Call",
    "7", "DB9CR", "Off", "Carrier", "Off", "1", "1", "1", "Off", "1", "2", "None", "None", "Off", "Off", "Off",
    "Off", "Normal Encryption", "Off", "Off", "Off", "Off", "251.1", "1", "Off", "Off", "Off", "Off", "Off",
    "Analog", "1", "0", "Off", "0", "1", "0", "255", "255", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0",
    "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "1",
]
_DIGITAL_TEMPLATE_VALUES = [
    "5", "DA1AB-70DMR", "438.97500", "431.37500", "D-Digital", "Turbo", "12.5K", "Off", "Off", "XLX", "Group Call",
    "7", "DB9CR", "Always", "Carrier", "Off", "1", "1", "1", "Off", "1", "2", "None", "None", "Off", "Off", "Off",
    "Off", "Normal Encryption", "Off", "Off", "Off", "Off", "251.1", "1", "Off", "Off", "Off", "Off", "Off",
    "Digital", "1", "0", "Off", "0", "1", "0", "255", "255", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0",
    "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "1",
]
ANALOG_ROW_TEMPLATE = dict(zip(CHANNEL_CSV_HEADER, _ANALOG_TEMPLATE_VALUES))
DIGITAL_ROW_TEMPLATE = dict(zip(CHANNEL_CSV_HEADER, _DIGITAL_TEMPLATE_VALUES))

# ZONE_CSV_HEADER_WITH_FREQ is now confirmed against a real user-provided AnyTone DMRZone.CSV
# export (D878UV/D578UV/D890UV family) - including the trailing space in "Zone Hide ",
# which really is part of the exported column name. ZONE_CSV_HEADER_NO_FREQ (the older
# AT-D868UV layout, without the per-member/A/B frequency columns) is still unverified,
# taken only from two independent community generators - see the module docstring.
ZONE_CSV_HEADER_NO_FREQ = ["No.", "Zone Name", "Zone Channel Member", "A Channel", "B Channel"]
ZONE_CSV_HEADER_WITH_FREQ = [
    "No.", "Zone Name", "Zone Channel Member", "Zone Channel Member RX Frequency",
    "Zone Channel Member TX Frequency", "A Channel", "A Channel RX Frequency", "A Channel TX Frequency",
    "B Channel", "B Channel RX Frequency", "B Channel TX Frequency", "Zone Hide ",
]

# Confirmed from a real user-provided RadioIDList.CSV export: "No.","Radio ID","Name" /
# "1","2621823","DB9CR". Each channel's own "Radio ID" column (see build_channels()) holds
# the "Name" of its entry here (matching the real sample), not the numeric DMR ID or a
# row index - see build_radio_id_rows().
RADIO_ID_CSV_HEADER = ["No.", "Radio ID", "Name"]

# Confirmed from a real user-provided DMRTalkGroups.CSV export - same header n7ekb/
# cps-import-builder's own (independently-verified) anytone_write_talk_groups_export()
# uses. See build_talkgroup_rows() for what fills each row.
TALKGROUPS_CSV_HEADER = ["No.", "Radio ID", "Name", "Call Type", "Call Alert"]

# Confirmed from a real user-provided ScanList.CSV export. See build_scan_list_rows() for
# what fills each row; SCAN_LIST_ROW_DEFAULTS below are the fixed values that same real
# export used for every row's non-member columns.
SCANLIST_CSV_HEADER = [
    "No.", "Scan List Name", "Scan Channel Member", "Scan Channel Member RX Frequency",
    "Scan Channel Member TX Frequency", "Scan Mode", "Priority Channel Select", "Priority Channel 1",
    "Priority Channel 1 RX Frequency", "Priority Channel 1 TX Frequency", "Priority Channel 2",
    "Priority Channel 2 RX Frequency", "Priority Channel 2 TX Frequency", "Revert Channel",
    "Look Back Time A[s]", "Look Back Time B[s]", "Dropout Delay Time[s]", "Dwell Time[s]",
]
SCAN_LIST_ROW_DEFAULTS = {
    "Scan Mode": "Off",
    "Priority Channel Select": "Off",
    "Priority Channel 1": "Off",
    "Priority Channel 1 RX Frequency": "",
    "Priority Channel 1 TX Frequency": "",
    "Priority Channel 2": "Off",
    "Priority Channel 2 RX Frequency": "",
    "Priority Channel 2 TX Frequency": "",
    "Revert Channel": "Selected",
    "Look Back Time A[s]": "2.1",
    "Look Back Time B[s]": "3.0",
    "Dropout Delay Time[s]": "5.0",
    "Dwell Time[s]": "5.0",
}

# Confirmed from a real user-provided RoamingChannel.CSV export. "Receive Frequency"/
# "Transmit Frequency" use the normal decimal point ("439.30000"), same as every other file
# in this module - only the computed "Name" field embeds its numbers with a decimal comma
# ("R439,300-7,6-1"), matched here verbatim. The filename itself is inferred (no independent
# community-tool export support exists to cross-check against, unlike
# DMRZone.CSV/ScanList.CSV) from AnyTone CPS's own "RoamingChannel"/"RoamingZone"
# terminology - flag for correction if wrong. "Slot" was "Slot2" on every row of the real
# sample; kept as a fixed default here, since there's no per-repeater timeslot data to
# compute it from - see build_roaming_channel_rows().
ROAMING_CHANNEL_CSV_HEADER = ["No.", "Receive Frequency", "Transmit Frequency", "Color Code", "Slot", "Name"]
ROAMING_CHANNEL_SLOT_DEFAULT = "Slot2"

# Confirmed from a real user-provided RoamingZone.CSV export. "Roaming Channel Member" is a
# pipe-separated list of RoamingChannel.CSV's own "Name" values (not the originating
# repeaters' Channel.CSV/DMRZone.CSV names) - repeated whenever two of the zone's repeaters
# share a roaming channel, matching the real sample. "Name" here is the same (already-
# deduped) zone name as that zone's own DMRZone.CSV/ScanList.CSV entry, for consistency across
# files, rather than the real sample's own "zRoam-..." naming convention - see
# build_roaming_zone_rows().
ROAMING_ZONE_CSV_HEADER = ["No.", "Name", "Roaming Channel Member"]

APRS_TOCALL = "APAT81"  # AnyTone's registered APRS destination callsign, verified from a real export

# Full 176-column header as literally exported by AnyTone CPS - CONFIRMED against a real,
# POPULATED AT-D890UV row (every column below either gets a real value or is deliberately
# dropped - see _APRS_DEAD_COLUMNS/_build_aprs_header() right below - before this module
# writes it). A real D890UV data row never fills all of it - see the module docstring - so
# APRS_CSV_HEADER below derives the trimmed, self-consistent header this module actually
# writes for that model specifically.
_FULL_APRS_CSV_HEADER = [
    "Manual TX Interval[s]", "APRS Auto TX Interval[s]", "Support For Roaming", "Fixed Location Beacon",
    "LatiDegree", "LatiMinInt", "LatiMinMark", "North or South", "LongtiDegree", "LongtiMinInt", "LongtiMinMark",
    "East or West Hemisphere", "channel1", "slot1", "Aprs Tg1", "Call Type1", "channel2", "slot2", "Aprs Tg2",
    "Call Type2", "channel3", "slot3", "Aprs Tg3", "Call Type3", "channel4", "slot4", "Aprs Tg4", "Call Type4",
    "channel5", "slot5", "Aprs Tg5", "Call Type5", "channel6", "slot6", "Aprs Tg6", "Call Type6", "channel7",
    "slot7", "Aprs Tg7", "Call Type7", "channel8", "slot8", "Aprs Tg8", "Call Type8", "APRS TG", "Call Type",
    "Repeater Activation Delay[ms]", "APRS TX Tone", "TOCALL", "TOCALL SSID", "Your Call Sign", "Your SSID",
    "APRS Symbol Table", "APRS Map Icon", "Digipeater Path", "Enter Your Sending Text",
    "Transmission Frequency [MHz]", "Transmit Delay[ms]", "Send Sub Tone", "CTCSS", "DCS", "Prewave Time[ms]",
    "Transmit Power", "Receive Filter1", "Call Sign1", "SSID1", "Receive Filter2", "Call Sign2", "SSID2",
    "Receive Filter3", "Call Sign3", "SSID3", "Receive Filter4", "Call Sign4", "SSID4", "Receive Filter5",
    "Call Sign5", "SSID5", "Receive Filter6", "Call Sign6", "SSID6", "Receive Filter7", "Call Sign7", "SSID7",
    "Receive Filter8", "Call Sign8", "SSID8", "Receive Filter9", "Call Sign9", "SSID9", "Receive Filter10",
    "Call Sign10", "SSID10", "Receive Filter11", "Call Sign11", "SSID11", "Receive Filter12", "Call Sign12",
    "SSID12", "Receive Filter13", "Call Sign13", "SSID13", "Receive Filter14", "Call Sign14", "SSID14",
    "Receive Filter15", "Call Sign15", "SSID15", "Receive Filter16", "Call Sign16", "SSID16", "Receive Filter17",
    "Call Sign17", "SSID17", "Receive Filter18", "Call Sign18", "SSID18", "Receive Filter19", "Call Sign19",
    "SSID19", "Receive Filter20", "Call Sign20", "SSID20", "Receive Filter21", "Call Sign21", "SSID21",
    "Receive Filter22", "Call Sign22", "SSID22", "Receive Filter23", "Call Sign23", "SSID23", "Receive Filter24",
    "Call Sign24", "SSID24", "Receive Filter25", "Call Sign25", "SSID25", "Receive Filter26", "Call Sign26",
    "SSID26", "Receive Filter27", "Call Sign27", "SSID27", "Receive Filter28", "Call Sign28", "SSID28",
    "Receive Filter29", "Call Sign29", "SSID29", "Receive Filter30", "Call Sign30", "SSID30", "Receive Filter31",
    "Call Sign31", "SSID31", "Receive Filter32", "Call Sign32", "SSID32", "POSITION", "MIC-E", "OBJECT", "ITEM",
    "MESSAGE", "WX REPORT", "NMEA REPORT", "STATUS REPORT", "OTHER", "Transmission Frequency0",
    "Transmission Frequency1", "Transmission Frequency2", "Transmission Frequency3", "Transmission Frequency4",
    "Transmission Frequency5", "Transmission Frequency6", "Transmission Frequency7",
]
_APRS_DEAD_COLUMNS = {"APRS TG", "Call Type", "Repeater Activation Delay[ms]", "APRS TX Tone"}
_APRS_FILTER_BLOCK = re.compile(r"^(Receive Filter|Call Sign|SSID)(\d+)$")


def _build_aprs_header(filter_blocks: int) -> list[str]:
    header = []
    for name in _FULL_APRS_CSV_HEADER:
        if name in _APRS_DEAD_COLUMNS:
            continue
        match = _APRS_FILTER_BLOCK.match(name)
        if match and int(match.group(2)) > filter_blocks:
            continue
        header.append(name)
    return header


APRS_CSV_HEADER = _build_aprs_header(filter_blocks=0)

# CONFIRMED from a real, POPULATED AT-D878UV APRS.CSV row that every model but the AT-D890UV
# writes a WIDER, UNTRIMMED shape instead - none of _APRS_DEAD_COLUMNS are actually dead there
# (a real row had "1"/"0"/"0"/"0" in them, fixed/legacy values unrelated to this module's own
# config, reused verbatim below) and all 32 Receive Filter/Call Sign/SSID blocks are present
# (mostly defaults: "0"/""/"16", regardless of how few this module ever configures - currently
# none), PLUS 56 further columns _FULL_APRS_CSV_HEADER doesn't have at all: an extra "Fixed
# Location Beacon" preset bank, repeated for FOUR MORE saved presets beyond the one this
# module already builds (LatiDegree1.."4", each with its own Lati/LongtiMinInt/Mark/
# hemisphere octet - see _APRS_LOCATION_PRESET_FIELDS), plus three more, oddly numbered
# "_21"/"_22"/"_23" instead of "5"/"6"/"7" (AnyTone's own real field-naming quirk, not a typo
# introduced here) - all all-zero/default in that real row, matching how this module never
# configures more than the ONE preset _FULL_APRS_CSV_HEADER already covers either.
#
# NOTE on the real export's own header text itself: AnyTone CPS's real "Export All" writes a
# genuinely MALFORMED CSV header at the Transmission Frequency7/LatiDegree1 boundary specific-
# ally (a missing comma merges the two field names, and the two real DATA values, into one
# raw CSV cell containing a stray embedded quote) - confirmed directly against the real file's
# own bytes, not a copy/paste artifact. That's CPS's own EXPORT bug to have, not this module's
# to reproduce - _FULL_APRS_CSV_HEADER_DEFAULT_EXTRA below is the clean, well-formed field
# list a normal CSV writer (this module's own _write_csv()) naturally produces instead, which
# CPS's IMPORT side has no reason to be as fragile about as its own export apparently is.
#
# Not yet independently confirmed for the D868UV/D578UV specifically (only ever captured from
# one AT-D878UV project) - applied uniformly to every non-D890UV model on the same "one shared
# CPS/firmware platform" assumption every other family-wide constant in this module already
# relies on.
_APRS_LOCATION_PRESET_FIELDS = (
    "LatiDegree{s}", "LatiMinInt{s}", "LatiMinMark{s}", "North or South{s}",
    "LongtiDegree{s}", "LongtiMinInt{s}", "LongtiMinMark{s}", "East or West Hemisphere{s}",
)
_APRS_LOCATION_PRESET_SUFFIXES = ("1", "2", "3", "4", "_21", "_22", "_23")
_FULL_APRS_CSV_HEADER_DEFAULT_EXTRA = [
    field.format(s=suffix) for suffix in _APRS_LOCATION_PRESET_SUFFIXES for field in _APRS_LOCATION_PRESET_FIELDS
]
APRS_CSV_HEADER_DEFAULT = _FULL_APRS_CSV_HEADER + _FULL_APRS_CSV_HEADER_DEFAULT_EXTRA


@dataclass
class AnytoneConfig:
    """Configuration for one AnyTone codeplug build.

    callsign/device_id identify the codeplug itself (the operator and radio it's
    programmed for) - deliberately separate from any callsign used elsewhere in
    cpgen to authenticate against repeaterbook.com/radioid.net/BrandMeister.
    """

    model: str
    callsign: str = ""  # the codeplug's own callsign; NOT the API-auth callsign
    device_id: str = ""  # e.g. "HT1", "Mobile" - distinguishes this codeplug from others of the same callsign
    aprs_digipeater_path: str = "WIDE1-1WIDE2-1"
    aprs_comment: str = ""  # defaults to "Anytone Codeplug generated by cpgen (<callsign>)"
    latitude: float | None = None
    longitude: float | None = None
    import_optional_settings: bool = False
    # codeplug.APRS_VIAS: which APRS each channel's "APRS Report Type" beacons (owner).
    aprs_via: str = "rf"

    def resolved_model(self) -> AnytoneModel:
        model = ANYTONE_MODELS.get(self.model)
        if model is None:
            available = ", ".join(sorted(ANYTONE_MODELS))
            raise AnytoneError(f"Unknown AnyTone model {self.model!r}. Supported models: {available}")
        return model

    def resolved_callsign(self) -> str:
        # A blank callsign is valid - it's an SWL (Short Wave Listener, no license) profile,
        # same as an explicit "SWL" - see codeplug.is_swl_callsign(). cpgen.py's own main()
        # (and config_gui.py's equivalent resolver) normalizes it to the literal "SWL" right
        # after calling this, so it never actually flows downstream as an empty string.
        return self.callsign

    def resolved_device_id(self) -> str:
        if not self.device_id:
            raise AnytoneError("This codeplug has no 'device_id'. Set one per codeplug entry, e.g. 'HT1'.")
        return self.device_id

    def resolved_aprs_comment(self) -> str:
        return self.aprs_comment or f"Anytone Codeplug generated by cpgen ({self.callsign})"

    def resolved_aprs_via(self) -> str:
        try:
            return resolve_aprs_via(self.aprs_via)
        except ValueError as exc:
            raise AnytoneError(str(exc)) from exc


def resolved_dmr_id(codeplug: Codeplug) -> int:
    """Return the DMR ID every channel's "Radio ID" column should end up referencing (by
    RadioIDList.CSV row name - see build_radio_id_rows()): codeplug.dmr_id if set, else the
    smallest of codeplug.available_dmr_ids (populated by cpgen.py via
    radioid.Radioid.get_dmr_ids()). Raises if neither is available - a real AnyTone
    Channel.CSV always has a Radio ID column populated, even for analog-only channels.
    """
    if codeplug.dmr_id:
        try:
            return int(codeplug.dmr_id)
        except ValueError:
            raise AnytoneError(f"Codeplug {codeplug.name!r} has a non-numeric 'dmr_id' {codeplug.dmr_id!r}.") from None
    if codeplug.available_dmr_ids:
        return min(codeplug.available_dmr_ids)
    raise AnytoneError(
        f"No DMR ID found for callsign {codeplug.callsign!r} via radioid.net, and no 'dmr_id' set on the "
        f"codeplug to use instead. Register one at https://radioid.net/register, or set 'dmr_id' explicitly."
    )


def build_radio_id_rows(codeplug: Codeplug) -> tuple[list[dict[str, str]], str]:
    """Build RadioIDList.CSV rows - one per DMR ID radioid.net has for this codeplug's callsign,
    plus the resolved/preferred one (see resolved_dmr_id()) if it isn't already among them -
    and return them alongside the "Radio ID" name every channel should reference (matches a
    real AnyTone Channel.CSV, whose own "Radio ID" column is a name, not a raw ID or index -
    "DB9CR" in the real sample this project was built from). Each row's "Name" is just the
    callsign when there's only one DMR ID; with more than one, the ID is appended to keep
    every row's name unique ("DB9CR-2621823"), since Channel.CSV references by that name.
    """
    resolved = resolved_dmr_id(codeplug)
    dmr_ids = sorted(set(codeplug.available_dmr_ids) | {resolved})
    multiple = len(dmr_ids) > 1
    rows = []
    resolved_name = codeplug.callsign
    for index, dmr_id in enumerate(dmr_ids, start=1):
        name = f"{codeplug.callsign}-{dmr_id}" if multiple else codeplug.callsign
        rows.append({"No.": str(index), "Radio ID": str(dmr_id), "Name": name})
        if dmr_id == resolved:
            resolved_name = name
    return rows, resolved_name


def build_talkgroup_rows(codeplug: Codeplug) -> list[dict[str, str]]:
    """Build DMRTalkGroups.CSV rows in codeplug.contact_list()'s order: every known talkgroup (codeplug.resolved_talkgroups -
    see cpgen.py's _resolve_talkgroups(), BrandMeister's global registry plus any
    explicitly-named "talkgroups:" config entries, pinned config entries first, then the
    rest, both ascending by ID) as Group Call entries, followed by one Private Call entry
    per codeplug.resolved_contacts, in that list's order (see cpgen.py's _resolve_contacts()).
    """
    rows = [
        {"Radio ID": str(number), "Name": name, "Call Type": "Private Call" if private else "Group Call",
         "Call Alert": "Ring" if private else "None"}
        for number, name, private in contact_list(codeplug)
    ]
    for index, row in enumerate(rows, start=1):
        row["No."] = str(index)
    return rows


def build_receive_group_rows(codeplug: Codeplug) -> list[dict[str, str]]:
    """Build DMRReceiveGroupCallList.CSV rows: one row per codeplug.build_receive_group_lists()
    entry (see its own docstring for what each of the five named lists holds, and
    codeplug.RX_GROUP_PINNED/etc. for why their own names are shorter than the conceptual
    "Brandmeister Pinned" etc. labels the rest of this project's own comments still use for
    readability) - see RECEIVE_GROUP_CSV_HEADER's own comment for why "Contact"/"Contact
    TG/DMR ID" are each a single PIPE-joined list of every member's own Name/ID, not one row
    per member or one column per member. Every digital channel's own "Receive Group List"
    column references RX_GROUP_PINNED specifically (every pinned talkgroup regardless of
    timeslot - explicitly requested over the narrower, TS2-only RX_GROUP_PINNED_TS2 this used
    to default to), if it has any members (see _digital_channel()). Already capped at 32
    members each
    (codeplug.MAX_RECEIVE_GROUP_LIST_MEMBERS, matching AnytoneModel.max_contacts_per_tg_list)
    and well under AnytoneModel.max_tg_lists (250) at only five rows."""
    rows = [
        {
            "Group Name": group.name,
            # "|" separates members here - one inside a talkgroup name would split it.
            "Contact": "|".join(name.replace("|", "/") for _tg_id, name in group.members),
            "Contact TG/DMR ID": "|".join(str(tg_id) for tg_id, _name in group.members),
        }
        for group in build_receive_group_lists(codeplug)
    ]
    for index, row in enumerate(rows, start=1):
        row["No."] = str(index)
    return rows


def build_gps_roaming_rows(codeplug: Codeplug, model: AnytoneModel) -> list[dict[str, str]]:
    """Build GPSRoaming.CSV rows from codeplug.gps_roaming_zones (already sorted ascending
    by radius - see codeplug._build_gps_roaming_zones()'s own docstring on why: explicitly
    requested). A wholly separate feature from RoamingChannel.CSV/RoamingZone.CSV (DMR
    frequency roaming) despite the similar name - see GPS_ROAMING_CSV_HEADER's own header
    comment for everything CONFIRMED from a real export, most importantly: "Zone" is the
    referenced regular zone's zero-based position (resolved here by name against
    codeplug.zones, unlike build_zone_rows()'s one-based "No." - a GPS roaming
    zone with no matching codeplug.zones entry, which shouldn't be possible given how
    codeplug._build_gps_roaming_zones() builds its own name from the SAME already-deduped
    geo-/OV-/Distrikt zone, is skipped defensively rather than emitting a nonsense "Zone" value),
    not a free-text name of its own. Coordinates are degree/minute/second
    (_to_degrees_minutes_seconds() - confirmed; NOT APRS.CSV's own degree/minute/hundredths
    convention). Radius is written in meters, rounded to the nearest whole meter -
    explicitly requested ("Radius in Metern"). Always exactly model.max_gps_roaming_zones
    (32) rows total - confirmed from the real export, which pads every unused slot with a
    real "OnOff"="0" row rather than omitting it; codeplug.gps_roaming_zones is also capped
    at that same count here as a defensive backstop (cpgen._check_device_limits() is the
    real enforcement - see AnytoneModel.max_gps_roaming_zones - so this should never
    actually need to trim anything in practice)."""
    # CPS interprets GPS references as zero-based: exported Zone=13 selected Freenet
    # (Zone.CSV No. 14) instead of Neumarkt (No. 13) in the user's 878 import.
    zone_numbers = {zone.name: index for index, zone in enumerate(codeplug.zones)}
    rows = []
    for zone in codeplug.gps_roaming_zones[: model.max_gps_roaming_zones]:
        zone_number = zone_numbers.get(zone.name)
        if zone_number is None:
            continue
        lat_degree, lat_minute, lat_second, north_south = _to_degrees_minutes_seconds(
            zone.center_lat, positive_hemisphere="0"
        )
        lon_degree, lon_minute, lon_second, east_west = _to_degrees_minutes_seconds(
            zone.center_lon, positive_hemisphere="0"
        )
        rows.append(
            {
                "OnOff": "1",
                "Zone": str(zone_number),
                "Latitude Degree": lat_degree,
                "North or South": north_south,
                "Longtitude Degree": lon_degree,
                "East or West": east_west,
                "Latitude Minute": lat_minute,
                "Latitude Minute1": lat_second,
                "Longtitude Minute": lon_minute,
                "Longtitude Minute1": lon_second,
                "Radius(Meter)": str(round(zone.radius_km * 1000)),
            }
        )
    while len(rows) < model.max_gps_roaming_zones:
        rows.append(dict(_GPS_ROAMING_EMPTY_ROW))
    return rows


def build_scan_list_rows(codeplug: Codeplug, model: AnytoneModel) -> list[dict[str, str]]:
    """Build ScanList.CSV rows: one per zone flagged scan_list=True - opt-in only, via a
    geo-/OV-/Distrikt-zone's own "scan_zone_names"/"scan_dok_zones"/"scan_distrikt_zones"
    selection (see codeplug.GeneratedZone.scan_list/Codeplug.generate_zones()'s own
    docstrings; a license-free band's own "<band>_scan_list" flag is the other, independent
    manual toggle), in codeplug.zones' order, with that zone's channels as the scan list's
    members - same member/frequency lists as its DMRZone.CSV entry before
    _split_scan_list_zone_by_country() below, EXCEPT when the zone's own `scan_channels` is
    already set (an oversized explicit selection, truncated to fit
    model.max_scan_list_channels - see codeplug.GeneratedZone.scan_channels' own docstring) -
    that already-FM-filtered, already-truncated list is used as-is instead of re-deriving it
    from `zone.channels`. License-free lists deliberately use a separate count-suffixed name;
    all other lists keep the zone name. codeplug.extra_scan_lists is appended after
    codeplug.zones - currently just the combined "license_free_scan_list" entry, if enabled
    (see codeplug._build_license_free_zones()), which unlike every other scan list here has
    no zone of its own in codeplug.zones/DMRZone.CSV. A zone with
    channels not allowed in all its countries becomes several rows - see
    _split_scan_list_zone_by_country().
    Scan lists are explicitly allowed to overlap - the same channel can be a genuine member
    of several ScanList.CSV rows at once (a geo-zone and a DOK Voronoi zone both covering the
    same repeater, both individually selected, say); Channel.CSV's own single "Scan List"
    field per channel is instead resolved by duplicating the channel
    (codeplug.duplicate_multi_scan_list_channels(), called from build_codeplug() before this
    function runs) rather than picking one scan list over another - see
    _resolve_channel_scan_lists() for the deterministic fallback that still applies to
    anything duplication didn't already resolve. The remaining columns are fixed defaults
    taken verbatim from a real export - see SCAN_LIST_ROW_DEFAULTS. Only FM channels ever
    become a scan list MEMBER - explicitly requested; a DMR channel a scan-list zone also
    happens to cover (e.g. a DOK Voronoi zone, whose real-repeater membership is never
    mode-filtered - see codeplug._build_dok_voronoi_zones()) is simply left out of that
    zone's own "Scan Channel Member" list. A zone left with no FM members at all this way
    (e.g. a geo-zone or DOK Voronoi zone covering only DMR repeaters) produces no ScanList.CSV
    row for itself either, same as any other zone with zero members (see the "no channels,
    skipping" warning below) - nothing FM to scan there.

    model.scan_lists_supported (currently only ever False for the AT-D890UV): CONFIRMED
    LIVE, the hard way, that importing a real, POPULATED AT-D890UV ScanList.CSV - even one
    already capped at the right max_scan_list_channels (100) - crashes CPS with "Run-time
    error 9: subscript out of range" REGARDLESS of member count, both standalone and via
    Anytone.LST; a header-only (zero data rows) ScanList.CSV imports fine either way. Root
    cause not understood (this module's own column layout is otherwise confirmed correct -
    see SCANLIST_CSV_HEADER's own comment), so rather than keep guessing at a real cause,
    scan list generation is disabled outright for this one model until it's actually
    diagnosed - `codeplug.built_scan_lists` stays empty (no channel ever gets a "Scan List"
    value either) and this function returns no rows, but ScanList.CSV/its own Anytone.LST
    slot are still written/listed (header-only), matching the one shape confirmed to
    actually import - see build_codeplug()'s own warning right where this is called."""
    if not model.scan_lists_supported:
        codeplug.built_scan_lists = []
        return []
    scan_zones = [
        split_zone
        for zone in codeplug.zones + codeplug.extra_scan_lists
        if zone.scan_list
        for split_zone in _split_scan_list_zone_by_country(
            GeneratedZone(
                name=zone.name,
                channels=zone.scan_members(),
                scan_list=True, scan_list_name=zone.scan_list_name,
            ),
            model,
        )
    ]
    # For cpgen.py's own _check_device_limits() to check each one's own member count
    # against model.max_scan_list_channels as a hard error - see this function's own
    # docstring. Set here rather than left for that caller to recompute, since it's this
    # function that already knows the real, final (post-country-split) scan-list shape.
    codeplug.built_scan_lists = scan_zones

    rows = []
    for zone in scan_zones:
        if not zone.channels:
            warnings.warn(f"Scan list {zone.name!r} has no channels, skipping.")
            continue
        row = dict(SCAN_LIST_ROW_DEFAULTS)
        row["Scan List Name"] = zone.scan_list_name or zone.name
        row["Scan Channel Member"] = "|".join(channel.name for channel in zone.channels)
        row["Scan Channel Member RX Frequency"] = "|".join(
            f"{channel.repeater.rx_frequency:.5f}" for channel in zone.channels
        )
        row["Scan Channel Member TX Frequency"] = "|".join(
            f"{channel.repeater.tx_frequency:.5f}" for channel in zone.channels
        )
        rows.append(row)
    for index, row in enumerate(rows, start=1):
        row["No."] = str(index)
    return rows


def _resolve_channel_scan_lists(channels: list[dict[str, str]], built_scan_lists: list[GeneratedZone]) -> None:
    """Fills in each already-built Channel.CSV row's own "Scan List" field in place -
    defaults to its template value, "None" (see CHANNEL_CSV_HEADER's own
    ANALOG_ROW_TEMPLATE/DIGITAL_ROW_TEMPLATE). Scan lists are explicitly allowed to overlap
    (the same channel can be a genuine member of several at once), which Channel.CSV's own
    single-valued "Scan List" field can't represent for more than one of them -
    codeplug.duplicate_multi_scan_list_channels() (called from build_codeplug() before this
    function runs) already resolves the normal case by giving every additional scan list its
    own physical channel copy, so in practice a channel reaching this function belongs to at
    most one of `built_scan_lists` (the FINAL, already country-split shape - see
    build_scan_list_rows(), which sets codeplug.built_scan_lists before this runs). This
    still picks whichever candidate has the FEWEST members overall as a deterministic
    fallback for anything that duplication didn't already resolve (e.g. `built_scan_lists`
    entries that were built without going through duplication at all). Ties (equal member
    count) resolve to whichever scan list comes first in `built_scan_lists`, not randomly. A
    channel not covered by any scan list at all keeps the template default, "None"."""
    channel_rows_by_name = {row["Channel Name"]: row for row in channels}
    best_scan_list_by_channel_name: dict[str, GeneratedZone] = {}
    for scan_list in built_scan_lists:
        for channel in scan_list.channels:
            current_best = best_scan_list_by_channel_name.get(channel.name)
            if current_best is None or len(scan_list.channels) < len(current_best.channels):
                best_scan_list_by_channel_name[channel.name] = scan_list
    for channel_name, scan_list in best_scan_list_by_channel_name.items():
        row = channel_rows_by_name.get(channel_name)
        if row is not None:
            row["Scan List"] = scan_list.scan_list_name or scan_list.name


def _split_scan_list_zone_by_country(zone: GeneratedZone, model: AnytoneModel) -> list[GeneratedZone]:
    """`zone` unchanged as a single-element list, or one synthetic GeneratedZone per group of
    countries where codeplug.country_suffixes() finds a member not allowed in all of them -
    the same rule as for roaming zones. A member with no country of its own (e.g. a CALL/APRS
    calling channel, appended to every geo-zone regardless of geography - see
    codeplug._build_geo_zones()) isn't tied to any particular country and joins every split."""
    tied = [channel for channel in zone.channels if channel.repeater.country]
    borderless = [channel for channel in zone.channels if not channel.repeater.country]
    suffixes = country_suffixes(
        f"Scan list {zone.scan_list_name or zone.name!r}", [channel.repeater for channel in tied],
        model.max_scan_list_channels - len(borderless),
    )
    if not any(suffixes.values()):
        return [zone]
    return [
        GeneratedZone(
            name=sanitize_zone_name(f"{zone.scan_list_name or zone.name} {suffix}", model),
            channels=[channel for channel in tied if suffixes[channel.repeater.country] == suffix] + borderless,
            scan_list=True,
        )
        for suffix in dict.fromkeys(suffixes[channel.repeater.country] for channel in tied)
    ]


_KM_PER_DEGREE_LAT = 111.32  # equirectangular approximation - fine at the regional scale a scan list covers


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dx = (lon2 - lon1) * _KM_PER_DEGREE_LAT * math.cos(math.radians((lat1 + lat2) / 2))
    dy = (lat2 - lat1) * _KM_PER_DEGREE_LAT
    return math.hypot(dx, dy)


def _centroid(channels: list[GeneratedChannel]) -> tuple[float, float] | None:
    """The average latitude/longitude of `channels`' members with known coordinates, or None
    if none have any (e.g. a license-free/CALL-APRS zone, built from fixed frequencies with
    no real location)."""
    known_coordinates = [
        (c.repeater.latitude, c.repeater.longitude)
        for c in channels
        if c.repeater.latitude is not None and c.repeater.longitude is not None
    ]
    if not known_coordinates:
        return None
    return (
        sum(lat for lat, _ in known_coordinates) / len(known_coordinates),
        sum(lon for _, lon in known_coordinates) / len(known_coordinates),
    )


def _distance_from_centroid(channel: GeneratedChannel, center: tuple[float, float]) -> float:
    if channel.repeater.latitude is None or channel.repeater.longitude is None:
        return float("inf")
    return _distance_km(center[0], center[1], channel.repeater.latitude, channel.repeater.longitude)


def _nearest_to_centroid(channels: list[GeneratedChannel]) -> GeneratedChannel:
    """The zone member closest to _centroid() - used as the zone's default A/B VFO channel
    (see build_zone_rows()). Falls back to the first member if none have coordinates (e.g. a
    license-free/CALL-APRS/country zone with no geographic members at all)."""
    center = _centroid(channels)
    if center is None:
        return channels[0]
    return min(channels, key=lambda c: _distance_from_centroid(c, center))


ROAMING_CHANNEL_NAME_MAX_LENGTH = 15  # AnyTone's own RoamingChannel.CSV "Name" field limit


def build_roaming_channel_rows(codeplug: Codeplug) -> list[dict[str, str]]:
    """Build RoamingChannel.CSV rows from codeplug.roaming_channels (see
    Codeplug.generate_zones()/_build_roaming_channels() - one per distinct BrandMeister
    frequency/color-code combination among every geo_zones entry flagged roaming_zone=True).
    "Name" is computed as "R<Receive Frequency, 4 decimals><+ or -><offset magnitude, 1
    decimal>-<Color Code>" (e.g. "R439,0000-7,6-1" for a 70cm repeater with a 431.4/439.0 MHz
    input/output pair, color code 1) - the offset is Transmit Frequency minus Receive
    Frequency (matching the conventional ham-radio repeater-shift direction: positive when
    the input sits above the output), and its sign becomes the separator between the two
    numbers rather than a literal "+"/"-" prefix on the offset itself. Truncated to
    ROAMING_CHANNEL_NAME_MAX_LENGTH if this ever runs long (e.g. a 4-digit-MHz 23cm channel
    with a 2-digit color code - not reachable by any AnyTone model in this codebase today,
    all of which are 2m/70cm-only, but handled defensively all the same). Two distinct
    The leading "R" is dropped when a two-digit color code needs its slot. Distinct
    roaming channels can still round to the same name at this precision, so any repeat gets
    a disambiguating "-2"/"-3"/... suffix, same pattern as codeplug._dedupe_channel_names()
    - see ROAMING_CHANNEL_CSV_HEADER."""
    rows = []
    seen_names: dict[str, int] = {}
    for index, channel in enumerate(codeplug.roaming_channels, start=1):
        offset = channel.tx_frequency - channel.rx_frequency
        sign = "+" if offset >= 0 else "-"
        # Three decimals rounded real 12.5-kHz channels to the wrong frequency in their
        # visible name (439.21250 became 439.212). Four decimals preserves every frequency
        # step supported by these 2m/70cm models. A two-digit CC would make the old readable
        # form one character too long; drop its cosmetic leading R before the hard limit.
        rx = _roaming_frequency(channel.rx_frequency, decimals=4)
        offset_magnitude = _roaming_frequency(abs(offset), decimals=1)
        name = f"R{rx}{sign}{offset_magnitude}-{channel.color_code}"
        if len(name) > ROAMING_CHANNEL_NAME_MAX_LENGTH:
            name = name.removeprefix("R")
        name = name[:ROAMING_CHANNEL_NAME_MAX_LENGTH]

        seen_names[name] = seen_names.get(name, 0) + 1
        occurrence = seen_names[name]
        if occurrence > 1:
            suffix = f"-{occurrence}"
            name = name[: max(0, ROAMING_CHANNEL_NAME_MAX_LENGTH - len(suffix))] + suffix

        rows.append(
            {
                "No.": str(index),
                "Receive Frequency": f"{channel.rx_frequency:.5f}",
                "Transmit Frequency": f"{channel.tx_frequency:.5f}",
                "Color Code": str(channel.color_code),
                "Slot": ROAMING_CHANNEL_SLOT_DEFAULT,
                "Name": name,
            }
        )
    return rows


def _roaming_frequency(frequency: float, decimals: int) -> str:
    return f"{frequency:.{decimals}f}".replace(".", ",")


def build_roaming_zone_rows(codeplug: Codeplug, roaming_channel_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Build RoamingZone.CSV rows from codeplug.roaming_zones (see
    Codeplug.generate_zones()/_build_roaming()): one row per roaming zone, its "Roaming
    Channel Member" a pipe-separated list of `roaming_channel_rows`' own "Name" values (by
    index into codeplug.roaming_channels/roaming_channel_rows, NOT the originating
    repeaters' own channel names) - see ROAMING_ZONE_CSV_HEADER."""
    rows = []
    for index, zone in enumerate(codeplug.roaming_zones, start=1):
        rows.append(
            {
                "No.": str(index),
                "Name": zone.name,
                "Roaming Channel Member": "|".join(
                    roaming_channel_rows[channel_index]["Name"] for channel_index in zone.channel_indexes
                ),
            }
        )
    return rows


def channel_name(repeater: Repeater, mode: str, network: str | None, model: AnytoneModel) -> str:
    """Build a channel name as "<callsign>-<band digits><network-or-mode>", e.g. "DB0ABC-70DMR"
    or (if the repeater is on a network for this mode) "DB0ABC-70BM" (abbreviated, then cut, to
    `model`'s naming limits, same as everything else in the name). Called once per
    (repeater, mode[, network]) by Codeplug.generate_zones() to build codeplug.channels; the
    synthetic APRS/fallback channels added below use their own simpler `_channel_name`.
    """
    return default_channel_name(repeater, mode, network, model)


def build_channels(config: AnytoneConfig, codeplug: Codeplug, radio_id_name: str) -> list[dict[str, str]]:
    """Build Channel.CSV rows from codeplug.channels (see Codeplug.generate_zones), plus one
    APRS channel per network - skipped entirely for an SWL callsign (is_swl_callsign()),
    since those are for TRANSMITTING a position beacon and an SWL operator has no
    transmitter to do that with; the every-channel listen-only flagging alone
    (cpgen._apply_dmr_id_policy()) wouldn't stop these being generated in the first place,
    since they're built here from codeplug.aprs_* config, not from codeplug.channels."""
    # Each digital channel's "Receive Group List": codeplug.receive_group_chooser() (shared
    # with OpenGD77/CPSProgrammer). Disabled or no list leaves "None" - the channel then
    # receives only its own contact, the more common shape of a hand-built codeplug.
    receive_group = receive_group_chooser(codeplug, "None")
    channels: list[dict[str, str]] = []
    via = config.resolved_aprs_via()
    model = config.resolved_model()
    for generated in codeplug.channels:
        if generated.mode == "FM":
            channel = _analog_channel(generated, config, radio_id_name, codeplug, via)
        elif generated.mode == "DMR":
            channel = _digital_channel(generated, codeplug, radio_id_name, receive_group(generated), via)
        else:
            continue
        channel["Transmit Power"] = channel_power_level(codeplug, model, generated)
        channels.append(channel)
    if not is_swl_callsign(codeplug.callsign):
        power = {"Transmit Power": channel_power_level(codeplug, model)}
        channels.extend(channel | power for channel in _aprs_channels(config, codeplug, radio_id_name))
    for index, channel in enumerate(channels, start=1):
        channel["No."] = str(index)
    return channels


class Anytone:
    """Fills in a Codeplug for one AnyTone radio from its already-generated zones/channels, per an AnytoneConfig."""

    def __init__(self, config: AnytoneConfig):
        self.config = config

    def build_codeplug(self, codeplug: Codeplug) -> Codeplug:
        """Populate and return `codeplug` (its channels/zones are already set by generate_zones())."""
        model = self.config.resolved_model()
        self.config.resolved_callsign()
        self.config.resolved_device_id()

        # Must run before build_channels() below - Channel.CSV rows are derived from
        # codeplug.channels at that point, so a copy created any later would never get its
        # own row. Skipped for a model with no real scan lists at all (model.
        # scan_lists_supported False, currently only the AT-D890UV - see
        # build_scan_list_rows()'s own docstring) - duplicating channels for a scan list that
        # will never actually be rendered would only waste model.max_channels headroom for
        # nothing. See Codeplug.duplicate_multi_scan_list_channels()'s own docstring.
        if model.scan_lists_supported:
            codeplug.duplicate_multi_scan_list_channels(model)

        radio_id_rows, radio_id_name = build_radio_id_rows(codeplug)

        channels = build_channels(self.config, codeplug, radio_id_name)
        if len(channels) > model.max_channels:
            warnings.warn(
                f"{self.config.model} supports at most {model.max_channels} channels; {len(channels)} were generated."
            )

        roaming_channel_rows = build_roaming_channel_rows(codeplug)
        if len(roaming_channel_rows) > model.max_roaming_channels:
            warnings.warn(
                f"{self.config.model} supports at most {model.max_roaming_channels} roaming channels; "
                f"{len(roaming_channel_rows)} were generated."
            )
        for zone in codeplug.roaming_zones:
            if len(zone.channel_indexes) > model.max_roaming_channels_per_zone:
                warnings.warn(
                    f"Roaming zone {zone.name!r} has {len(zone.channel_indexes)} members, exceeding "
                    f"{self.config.model}'s limit of {model.max_roaming_channels_per_zone} per roaming zone."
                )
        if len(codeplug.roaming_zones) > model.max_roaming_zones:
            warnings.warn(
                f"{self.config.model} supports at most {model.max_roaming_zones} roaming zones; "
                f"{len(codeplug.roaming_zones)} were generated."
            )
        if len(codeplug.gps_roaming_zones) > model.max_gps_roaming_zones:
            warnings.warn(
                f"{self.config.model} supports at most {model.max_gps_roaming_zones} GPS roaming zones; "
                f"{len(codeplug.gps_roaming_zones)} were generated (one per DOK/Distrikt zone) - select "
                f"fewer 'dok_zones'/'dok_distrikt_zones'."
            )

        if not model.scan_lists_supported:
            warnings.warn(
                f"{self.config.model}: scan list generation is temporarily DISABLED - importing a real, "
                f"populated ScanList.CSV crashes CPS with 'Run-time error 9: subscript out of range' "
                f"(confirmed live, regardless of the member count per list - a file holding only the "
                f"header row imports without errors). No channel gets a 'Scan List' entry; ScanList.CSV "
                f"is still generated (empty) and referenced in Anytone.LST so the rest of the import "
                f"keeps working unchanged."
            )
        scan_list_rows = build_scan_list_rows(codeplug, model)
        for scan_list in codeplug.built_scan_lists:
            if len(scan_list.channels) > model.max_scan_list_channels:
                warnings.warn(
                    f"Scan list {scan_list.name!r} has {len(scan_list.channels)} channels, exceeding "
                    f"{self.config.model}'s limit of {model.max_scan_list_channels} per scan list."
                )
        # Only meaningful once codeplug.built_scan_lists exists (set by build_scan_list_rows()
        # just above) - mutates the already-built `channels` rows in place, so this has to
        # run before they're serialized into Channel.CSV below.
        _resolve_channel_scan_lists(channels, codeplug.built_scan_lists)

        files = {
            "Channel.CSV": _channels_to_csv(channels, model).encode("utf-8"),
            "RadioIDList.CSV": _radio_ids_to_csv(radio_id_rows).encode("utf-8"),
            model.talkgroups_csv_name: _talkgroups_to_csv(build_talkgroup_rows(codeplug)).encode("utf-8"),
            model.zone_csv_name: _zones_to_csv(build_zone_rows(codeplug.zones, model), model).encode("utf-8"),
            "ScanList.CSV": _scanlist_to_csv(scan_list_rows).encode("utf-8"),
            "RoamingChannel.CSV": _roaming_channels_to_csv(roaming_channel_rows).encode("utf-8"),
            "RoamingZone.CSV": _roaming_zones_to_csv(build_roaming_zone_rows(codeplug, roaming_channel_rows)).encode(
                "utf-8"
            ),
            "APRS.CSV": _aprs_to_csv(build_aprs_row(channels, self.config, codeplug, model), model).encode("utf-8"),
            model.receive_group_csv_name: _receive_groups_to_csv(build_receive_group_rows(codeplug)).encode("utf-8"),
        }
        if codeplug.gps_roaming_zones:
            files["GPSRoaming.CSV"] = _gps_roaming_to_csv(build_gps_roaming_rows(codeplug, model)).encode("utf-8")
        # Every other real CPS-recognized slot this module has no per-codeplug content of its
        # own for - bundled as-is (see _static_template_files()'s own comment) so the LST
        # built right below can list the SAME full, real slot shape a genuine CPS "Export All"
        # project's own LST does. A real, working reference project's LST ALWAYS lists every
        # one of its recognized slots, whether or not each file actually holds meaningful
        # data (confirmed live: e.g. a 21-byte, effectively-empty AESEncryptionCode.CSV is
        # still listed there) - CONFIRMED LIVE, the hard way, that this module's own PARTIAL
        # list (only the handful of slots it had real content for) is NOT an accepted
        # alternative shape: it made a real AT-D890UV "Import from File List" run error out
        # and then hang the whole CPS application.
        files.update(_static_template_files(model.template_family, model.name))
        files["OptionalSetting.CSV"] = _optional_settings_for_codeplug(
            files["OptionalSetting.CSV"], codeplug.callsign, codeplug.device_id,
        )
        import_files = [name for name in files if name != "OptionalSetting.CSV" or self.config.import_optional_settings]
        if self.config.import_optional_settings:
            warnings.warn(OPTIONAL_SETTINGS_IMPORT_WARNING)
        files["Anytone.LST"] = _build_lst(import_files, model.lst_slot_index).encode("utf-8")

        codeplug.device_type = model.name
        codeplug.files = files
        return codeplug


# Fixed slot index each AnyTone CPS-recognized filename occupies in Anytone.LST - CONFIRMED
# from two real, independently captured "Export All" projects' own LSTs - the AT-D890UV alone
# has all 38 of these slots; every OTHER model (only independently confirmed for an AT-D878UV
# export, applied to the rest of the family on the same "shared CPS/firmware platform"
# assumption every other family-wide constant here relies on) only has the first 25 - see
# LST_SLOT_INDEX_DEFAULT below, and AnytoneModel.dmr_filename_prefix's own docstring for the
# four filenames that differ between the two (Zone/TalkGroups/ReceiveGroupCallList/
# DigitalContactList, each with a "DMR" prefix on the AT-D890UV only). CPS evidently uses
# this index, not just the filename, to tell which internal data type a line is - this
# module previously just re-numbered its own subset sequentially from 0, silently pointing
# CPS at the wrong data type for every file after RadioIDList.CSV; that's very likely the
# real cause of a persistent cascading import failure across DMRTalkGroups.CSV/DMRZone.CSV/
# ScanList.CSV/RoamingZone.CSV/APRS.CSV that survived both the filename and non-ASCII-name
# fixes, and later, once the LST only ever referenced a handful of real slots, of a real
# "Import from File List" hang/crash on the AT-D890UV specifically the FIRST time this
# module's own LST tried to list only 8 of the real 38 recognized slots at once, rather than
# every one of them the way a real CPS "Export All" project's own LST always does (see
# _SHARED_TEMPLATE_FILENAMES/_FAMILY_TEMPLATE_FILENAMES's own comment - every slot this
# module has no real per-codeplug content for is filled in with a static template file
# instead, specifically so the LST this module writes can always list the SAME full, real
# slot shape a real CPS project's own LST does, rather than an unprecedented partial one).
LST_SLOT_INDEX_D890UV = {
    "Channel.CSV": 0,
    "RadioIDList.CSV": 1,
    "DMRZone.CSV": 2,
    "ScanList.CSV": 3,
    "AnalogAddressBook.CSV": 4,
    "DMRTalkGroups.CSV": 5,
    "PrefabricatedSMS.CSV": 6,
    "FM.CSV": 7,
    "DMRReceiveGroupCallList.CSV": 8,
    "5ToneEncode.CSV": 9,
    "2ToneEncode.CSV": 10,
    "DTMFEncode.CSV": 11,
    "HotKey_QuickCall.CSV": 12,
    "HotKey_State.CSV": 13,
    "HotKey_HotKey.CSV": 14,
    "DMRDigitalContactList.CSV": 15,
    "AutoRepeaterOffsetFrequencys.CSV": 16,
    "RoamingChannel.CSV": 17,
    "RoamingZone.CSV": 18,
    "APRS.CSV": 19,
    "GPSRoaming.CSV": 20,
    "OptionalSetting.CSV": 21,
    "AlertTone.CSV": 22,
    "NXEncryptionCode.CSV": 23,
    "NXStateMSG.CSV": 24,
    "NXReceiveGroupCallList.CSV": 25,
    "NXTalkGroup.CSV": 26,
    "AMAir.CSV": 27,
    "AESEncryptionCode.CSV": 28,
    "ARC4EncryptionCode.CSV": 29,
    "AMZone.CSV": 30,
    "NXDigitalContactList.CSV": 31,
    "TalkGroupWhitelist(Repeater).CSV": 32,
    "DigitalContactWhitelist(Repeater).CSV": 33,
    "NXSetting.CSV": 34,
    "MDC1200AddressBook.CSV": 35,
    "MDC1200Encode.CSV": 36,
    "EncryptionCode.CSV": 37,
}

# CONFIRMED from a real AT-D878UV "Export All" project's own LST - only 25 slots (0-24),
# sharing the SAME slot numbers as LST_SLOT_INDEX_D890UV's own first 25 for every concept both
# families have, but WITHOUT the AT-D890UV's own "DMR" filename prefix on four of them (Zone/
# TalkGroups/ReceiveGroupCallList/DigitalContactList), and with none of the AT-D890UV-only
# slots 25-37 (AM air-band/zone, NXDN-family, MDC1200 signaling, the two Whitelist files, a
# separate top-level EncryptionCode.CSV) at all - see AnytoneModel.dmr_filename_prefix's own
# docstring.
LST_SLOT_INDEX_DEFAULT = {
    "Channel.CSV": 0,
    "RadioIDList.CSV": 1,
    "Zone.CSV": 2,
    "ScanList.CSV": 3,
    "AnalogAddressBook.CSV": 4,
    "TalkGroups.CSV": 5,
    "PrefabricatedSMS.CSV": 6,
    "FM.CSV": 7,
    "ReceiveGroupCallList.CSV": 8,
    "5ToneEncode.CSV": 9,
    "2ToneEncode.CSV": 10,
    "DTMFEncode.CSV": 11,
    "HotKey_QuickCall.CSV": 12,
    "HotKey_State.CSV": 13,
    "HotKey_HotKey.CSV": 14,
    "DigitalContactList.CSV": 15,
    "AutoRepeaterOffsetFrequencys.CSV": 16,
    "RoamingChannel.CSV": 17,
    "RoamingZone.CSV": 18,
    "APRS.CSV": 19,
    "GPSRoaming.CSV": 20,
    "OptionalSetting.CSV": 21,
    "AlertTone.CSV": 22,
    "AESEncryptionCode.CSV": 23,
    "ARC4EncryptionCode.CSV": 24,
}

# Every LST_SLOT_INDEX_D890UV/LST_SLOT_INDEX_DEFAULT filename this module has no real
# per-codeplug content of its own for (unrelated to repeaters/zones/channels entirely - AM
# air-band monitoring presets, 2-Tone/5-Tone/DTMF/MDC1200 signaling tables, encryption code
# slots, hotkey/quick-call button assignments, NXDN-family lists this whole DMR/FM-only
# hardware family never uses, device-wide UI/behavior settings, ...) - bundled byte-for-byte
# from two real, working "Export All" projects instead (anytone_templates/, see
# _static_template_files() below) so this module's own Anytone.LST can always list the SAME
# full slot shape a real CPS project's own LST does (see LST_SLOT_INDEX_D890UV's own comment
# on why a PARTIAL list previously caused a real "Import from File List" hang/crash), rather
# than trying to guess plausible content for each of them individually.
#
# Base templates are split into three groups, matching anytone_templates/'s own subdirectories:
# - "shared" (anytone_templates/shared/): CONFIRMED BYTE-IDENTICAL between the AT-D890UV and
#   AT-D878UV reference exports - used for every model regardless of family.
# - "d890uv"/"default" (anytone_templates/d890uv/, anytone_templates/default/): everything
#   else, including the four (AlertTone/FM/OptionalSetting, plus DigitalContactList - already
#   split out via dmr_filename_prefix, not listed again here) that DIFFER in content between
#   the two families (confirmed by direct comparison - NOT just a naming difference like the
#   DMR-prefixed ones) - OptionalSetting.CSV in particular reflects that one real project's
#   own device-wide preferences (beep/backlight/VOX/squelch/... - not this module's to
#   customize per-operator at all) verbatim, not a small/empty default, for BOTH families -
#   flag for a better reference if a real project with different preferences shows this
#   matters. Neither family-specific set independently confirmed for the D868UV/D578UV
#   specifically (only ever captured from one AT-D890UV project and one AT-D878UV project) -
#   the "default" set is applied to every non-D890UV model uniformly on the same "one shared
#   CPS/firmware platform" assumption every other family-wide constant here already relies on.
_SHARED_TEMPLATE_FILENAMES = (
    "2ToneEncode.CSV", "5ToneEncode.CSV", "AESEncryptionCode.CSV", "AnalogAddressBook.CSV",
    "ARC4EncryptionCode.CSV", "AutoRepeaterOffsetFrequencys.CSV", "DTMFEncode.CSV", "HotKey_HotKey.CSV",
    "HotKey_QuickCall.CSV", "HotKey_State.CSV", "PrefabricatedSMS.CSV",
)
_FAMILY_TEMPLATE_FILENAMES = {
    "d890uv": (
        "AMAir.CSV", "AMZone.CSV", "DMRDigitalContactList.CSV", "DigitalContactWhitelist(Repeater).CSV",
        "EncryptionCode.CSV", "FM.CSV", "MDC1200AddressBook.CSV", "MDC1200Encode.CSV", "NXDigitalContactList.CSV",
        "NXEncryptionCode.CSV", "NXReceiveGroupCallList.CSV", "NXSetting.CSV", "NXStateMSG.CSV", "NXTalkGroup.CSV",
        "OptionalSetting.CSV", "AlertTone.CSV", "TalkGroupWhitelist(Repeater).CSV",
    ),
    "default": ("DigitalContactList.CSV", "FM.CSV", "OptionalSetting.CSV", "AlertTone.CSV"),
}

# --add-data-bundled in a frozen build (see build_portable.py) as "anytone_templates" right
# next to the frozen executable - in a normal (non-frozen) checkout this module lives in
# python/, one level below the repo root where anytone_templates/ actually sits, same
# convention ov_frequenzen.py's own DEFAULT_PATH already uses for DARC-DOK.yaml.
_ANYTONE_TEMPLATES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "anytone_templates"


@functools.lru_cache(maxsize=None)
def _static_template_files(family: str, model_name: str = "") -> dict[str, bytes]:
    """Every static template file for `family` ("d890uv" or "default" - see
    AnytoneModel.template_family), read once per family and cached (they never change at
    runtime). The 878 family overlays its explicitly supplied operator preferences."""
    files = {name: (_ANYTONE_TEMPLATES_DIR / "shared" / name).read_bytes() for name in _SHARED_TEMPLATE_FILENAMES}
    files.update(
        {name: (_ANYTONE_TEMPLATES_DIR / family / name).read_bytes() for name in _FAMILY_TEMPLATE_FILENAMES[family]}
    )
    if model_name.startswith("AT-D878UV"):
        # Operator-supplied 878 preferences have not been verified for other models.
        files["OptionalSetting.CSV"] = (_ANYTONE_TEMPLATES_DIR / "d878uv" / "OptionalSetting.CSV").read_bytes()
    return files


OPTIONAL_SETTINGS_IMPORT_WARNING = (
    "Optional Settings können den Startbanner mit Rufzeichen und Geräte-ID setzen, "
    "setzen beim CPS-Import aber alle Tastenbelegungen auf Off zurück."
)


def _optional_settings_for_codeplug(template: bytes, callsign: str, device_id: str) -> bytes:
    # Preserve the reference header verbatim: CPS exports contain unusual trailing
    # column names. Never mutate the shared cached template between codeplugs.
    header, body = template.split(b"\n", 1)
    fields = next(csv.reader([header.decode("utf-8-sig")]))
    rows = list(csv.reader(io.StringIO(body.decode("utf-8"))))
    for field, value in (("Start_Char", callsign), ("Start_Char2", device_id)):
        index = fields.index(field)
        for row in rows:
            row[index] = _csv_safe_value(value)
    output = io.StringIO()
    csv.writer(output, quoting=csv.QUOTE_ALL, lineterminator="\r\n").writerows(rows)
    return header + b"\n" + output.getvalue().encode("utf-8")


def _build_lst(filenames: list[str], lst_slot_index: dict[str, int]) -> str:
    ordered = sorted(filenames, key=lambda name: lst_slot_index[name])
    lines = [str(len(ordered))]
    lines.extend(f'{lst_slot_index[name]},"{name}"' for name in ordered)
    return "\r\n".join(lines) + "\r\n"


def _dmr_aprs_available(codeplug: Codeplug) -> bool:
    """Whether any network has an APRS talkgroup, i.e. APRS.CSV gets a digital report
    channel (_aprs_channels()) an analog channel's "Digital" report could use."""
    return any(codeplug.aprs_network_talkgroups.values())


def _analog_channel(
    generated: GeneratedChannel, config: AnytoneConfig, radio_id_name: str,
    codeplug: Codeplug, via: str = "rf",
) -> dict[str, str]:
    repeater = generated.repeater
    channel = dict(ANALOG_ROW_TEMPLATE)
    channel.update(_common_fields(generated, radio_id_name))
    # Owner: "DMR: Alle Kanäle FM und DMR senden DMR" - the beacon goes out over digital
    # APRS report channel 1; without any digital APRS channel it stays analog. The band
    # plan's own APRS frequency channels ("APRS 2M") are analog APRS by definition.
    if (via == "dmr" and _dmr_aprs_available(codeplug)
            and not is_synthetic_aprs_channel(generated)):
        channel["APRS Report Type"] = "Digital"
    channel["CTCSS/DCS Decode"] = _ctcss(repeater.ctcss_downlink)
    channel["CTCSS/DCS Encode"] = _ctcss(repeater.ctcss_uplink)
    channel["Squelch Mode"] = "CTCSS/DCS" if repeater.ctcss_uplink or repeater.ctcss_downlink else "Carrier"
    if generated.wide_band:
        channel["Band Width"] = "25K"
    _restrict_channel(channel, generated)
    return channel


def _restrict_channel(channel: dict[str, str], generated: GeneratedChannel) -> None:
    """Outside the amateur service (GeneratedChannel.non_amateur): no APRS, no roaming,
    and no more power than allowed (channel_power_level()). Receive-only: PTT prohibited, no APRS
    beacon; applied last, so it wins over any report type picked before."""
    if generated.non_amateur:
        channel["APRS Report Type"] = "Off"
        channel["Exclude channel from roaming"] = "1"
    if generated.listen_only:
        channel["PTT Prohibit"] = "On"
        channel["APRS Report Type"] = "Off"
        channel["Exclude channel from roaming"] = "1"


def _digital_channel(
    generated: GeneratedChannel,
    codeplug: Codeplug,
    radio_id_name: str,
    receive_group_list_name: str,
    via: str = "both",
) -> dict[str, str]:
    repeater = generated.repeater
    channel = dict(DIGITAL_ROW_TEMPLATE)
    channel.update(_common_fields(generated, radio_id_name))
    channel["Receive Group List"] = receive_group_list_name
    if repeater.color_code is not None:
        channel["RX Color Code"] = str(repeater.color_code)
    # The channel's own contact (business radio) or the codeplug's default talkgroup.
    talkgroup_id, name = channel_contact(generated, codeplug)
    channel["Contact/Talk Group"] = name  # already "<id>/<name>"
    channel["Contact/Talk Group Call Type"] = DEFAULT_CONTACT_CALL_TYPE
    channel["Contact/Talk Group TG/DMR ID"] = str(talkgroup_id)
    if generated.timeslot in (1, 2):
        # The template's real-export value is "2"; a business radio row may ask for 1.
        channel["Slot"] = str(generated.timeslot)
    # DIGITAL_ROW_TEMPLATE's own default ("Digital") assumes the radio can actually report
    # its position over THIS channel's own network - not true without a real APRS talkgroup
    # to report to, whether because the channel has no network at all or because one is
    # configured but nothing resolves for it (_resolve_aprs_talkgroup() - repeater-level
    # override, else the network's own default, either possibly unset) - explicitly
    # requested: "wenn für einen Repeater entweder kein Netz konfiguriert ist oder ein Netz
    # konfiguriert ist, aber für das Netz keine APRS-Talkgroup definiert ist, dann setze den
    # APRS Report Type auf Analog." Falls back to the radio's own analog APRS path instead
    # (same TOCALL/beacon-interval setup build_aprs_row()'s own ANALOG_ROW_TEMPLATE-based
    # fallback channel already relies on) rather than a Digital report with nowhere to go.
    # Owner: "Funk -> Alle Kanäle FM und DMR senden normales APRS" (the default).
    if via == "rf" or _resolve_aprs_talkgroup(codeplug, generated.network or "", repeater.callsign) is None:
        channel["APRS Report Type"] = "Analog"
    _restrict_channel(channel, generated)
    return channel


def _common_fields(generated: GeneratedChannel, radio_id_name: str) -> dict[str, str]:
    return {
        "Channel Name": generated.name,
        "Receive Frequency": f"{generated.repeater.rx_frequency:.5f}",
        "Transmit Frequency": f"{generated.repeater.tx_frequency:.5f}",
        "Radio ID": radio_id_name,
    }


def _resolve_aprs_talkgroup(codeplug: Codeplug, network: str, callsign: str) -> int | None:
    """A repeater-level entry in codeplug.aprs_repeater_talkgroups wins over the network's
    own codeplug.aprs_network_talkgroups default if `callsign` has one at all - including
    an explicit None there ("no digital APRS for this repeater"), which is why this checks
    key presence (via "in") rather than just calling .get(callsign) and treating a falsy
    result as "no override" the same way as "no key" - those two need to stay
    distinguishable. No repeater-level entry at all falls back to the network's own
    setting (itself possibly unset)."""
    if callsign in codeplug.aprs_repeater_talkgroups:
        return codeplug.aprs_repeater_talkgroups[callsign]
    return codeplug.aprs_network_talkgroups.get(network)


def _aprs_2m_mhz(codeplug: Codeplug) -> float:
    """The analog 2m APRS frequency of the codeplug's band plan (bandplan.py) - formatted
    with :g in APRS.CSV, which keeps Region 1's "144.8" exactly as before band plans were
    country-aware while showing e.g. North America's 144.39 in full."""
    try:
        return codeplug.resolved_bandplan.aprs_2m_mhz()
    except ValueError as exc:
        raise AnytoneError(str(exc)) from exc


def _aprs_channels(config: AnytoneConfig, codeplug: Codeplug, radio_id_name: str) -> list[dict[str, str]]:
    digital_channels = [generated for generated in codeplug.channels if generated.mode == "DMR"]
    networks = {generated.network for generated in digital_channels if generated.network}
    channels: list[dict[str, str]] = []
    # No networks at all (e.g. an all-FM codeplug, or DMR channels tied to no particular
    # network) means there's nothing an aprs_talkgroups mapping could ever cover - same
    # "nothing digital available" situation as every present network lacking one, so it
    # starts this out already true rather than requiring the loop below to ever run.
    needs_analog_fallback = not networks
    for network in sorted(networks):
        host = next((g for g in digital_channels if g.network == network), None)
        if host is None:
            continue
        talkgroup = _resolve_aprs_talkgroup(codeplug, network, host.repeater.callsign)
        if not talkgroup:
            # Either nothing configured for this network at all, or this specific host
            # repeater's own entry explicitly disables it (aprs_repeater_talkgroups[call]
            # is None) - either way, this network doesn't get its own digital APRS channel.
            needs_analog_fallback = True
            continue
        channel = dict(DIGITAL_ROW_TEMPLATE)
        channel["Channel Name"] = _channel_name(host.repeater.callsign, "APRS")
        channel["Receive Frequency"] = f"{host.repeater.rx_frequency:.5f}"
        channel["Transmit Frequency"] = f"{host.repeater.tx_frequency:.5f}"
        channel["Radio ID"] = radio_id_name
        if host.repeater.color_code is not None:
            channel["RX Color Code"] = str(host.repeater.color_code)
        channel["Contact/Talk Group"] = f"{network} APRS"
        channel["Contact/Talk Group Call Type"] = "Group Call"
        channel["Contact/Talk Group TG/DMR ID"] = str(talkgroup)
        channels.append(channel)
    if needs_analog_fallback:
        channel = dict(ANALOG_ROW_TEMPLATE)
        channel["Channel Name"] = "APRS-2M"
        aprs_mhz = _aprs_2m_mhz(codeplug)
        channel["Receive Frequency"] = f"{aprs_mhz:.5f}"
        channel["Transmit Frequency"] = f"{aprs_mhz:.5f}"
        channel["Radio ID"] = radio_id_name
        channels.append(channel)
    return channels


def build_aprs_row(
    channels: list[dict[str, str]], config: AnytoneConfig, codeplug: Codeplug, model: AnytoneModel
) -> dict[str, str]:
    """Build the single APRS.CSV row: one of up to 8 digital-APRS destination slots per
    network channel. `model` only matters for whether the extra "default"-family-only
    columns at the bottom get added at all - see APRS_CSV_HEADER_DEFAULT's own comment;
    every value here is otherwise identical across every model."""
    row: dict[str, str] = {
        "Manual TX Interval[s]": "60",
        "APRS Auto TX Interval[s]": "2",
        "Support For Roaming": "0",
        "Fixed Location Beacon": "1" if config.latitude is not None and config.longitude is not None else "0",
        "TOCALL": APRS_TOCALL,
        "TOCALL SSID": "0",
        "Your Call Sign": codeplug.callsign,
        "Your SSID": codeplug.aprs_ssid,
        "APRS Symbol Table": codeplug.aprs_symbol_table,
        "APRS Map Icon": codeplug.aprs_symbol_code,
        "Digipeater Path": config.aprs_digipeater_path,
        "Enter Your Sending Text": config.resolved_aprs_comment(),
        "Transmission Frequency [MHz]": f"{_aprs_2m_mhz(codeplug):g}",
        "Transmit Delay[ms]": "600",
        "Send Sub Tone": "1",
        "CTCSS": "0",
        "DCS": "0",
        "Prewave Time[ms]": "0",
        "Transmit Power": str(level_keys(model).index(channel_power_level(codeplug, model))),
        "POSITION": "1",
        "MIC-E": "1",
        "OBJECT": "1",
        "ITEM": "1",
        "MESSAGE": "1",
        "WX REPORT": "1",
        "NMEA REPORT": "1",
        "STATUS REPORT": "1",
        "OTHER": "1",
    }
    for index in range(8):
        n = index + 1
        row[f"channel{n}"] = "0"
        row[f"slot{n}"] = "0"
        row[f"Aprs Tg{n}"] = "0"
        row[f"Call Type{n}"] = "0"
    for index in range(8):
        row[f"Transmission Frequency{index}"] = f"{_aprs_2m_mhz(codeplug):g}"

    lat_degree, lat_min_int, lat_min_mark, north_south = _to_degrees_minutes(config.latitude, positive_hemisphere="0")
    lon_degree, lon_min_int, lon_min_mark, east_west = _to_degrees_minutes(config.longitude, positive_hemisphere="1")
    row["LatiDegree"] = lat_degree
    row["LatiMinInt"] = lat_min_int
    row["LatiMinMark"] = lat_min_mark
    row["North or South"] = north_south
    row["LongtiDegree"] = lon_degree
    row["LongtiMinInt"] = lon_min_int
    row["LongtiMinMark"] = lon_min_mark
    row["East or West Hemisphere"] = east_west

    aprs_channels = [c for c in channels if c["Contact/Talk Group"].endswith(" APRS")]
    for index, channel in enumerate(aprs_channels[:8]):
        n = index + 1
        row[f"channel{n}"] = channel["No."]
        row[f"slot{n}"] = channel["Slot"]
        row[f"Aprs Tg{n}"] = channel["Contact/Talk Group TG/DMR ID"]
        row[f"Call Type{n}"] = "0"  # Group Call, matching the channel's own Contact/Talk Group Call Type

    if not model.is_d890uv:
        # See APRS_CSV_HEADER_DEFAULT's own comment - fixed/legacy values and all-default
        # filter/location-preset blocks, matching a real AT-D878UV row exactly.
        row["APRS TG"] = "1"
        row["Call Type"] = "0"
        row["Repeater Activation Delay[ms]"] = "0"
        row["APRS TX Tone"] = "0"
        for n in range(1, 33):
            row[f"Receive Filter{n}"] = "0"
            row[f"Call Sign{n}"] = ""
            row[f"SSID{n}"] = "16"
        for suffix in _APRS_LOCATION_PRESET_SUFFIXES:
            for field in _APRS_LOCATION_PRESET_FIELDS:
                row[field.format(s=suffix)] = "0"

    return row


def _to_degrees_minutes(value: float | None, positive_hemisphere: str) -> tuple[str, str, str, str]:
    if value is None:
        return "0", "0", "0", "0"
    hemisphere = positive_hemisphere if value >= 0 else ("1" if positive_hemisphere == "0" else "0")
    magnitude = abs(value)
    degrees = int(magnitude)
    minutes = (magnitude - degrees) * 60
    minutes_int = int(minutes)
    minutes_mark = round((minutes - minutes_int) * 100)
    return str(degrees), str(minutes_int), str(minutes_mark), hemisphere


def _to_degrees_minutes_seconds(value: float | None, positive_hemisphere: str) -> tuple[str, str, str, str]:
    """Degree/minute/SECOND form (not _to_degrees_minutes()' own degree/minute/hundredths-
    of-a-minute) - confirmed as the real format GPSRoaming.CSV needs from a real user-
    provided export: its own "Latitude Minute"/"Latitude Minute1" pair is minutes/seconds
    (0-59 each), not minutes/fractional-minute, unlike APRS.CSV's "LatiMinInt"/"LatiMinMark"
    (see _to_degrees_minutes()). Minutes/seconds are returned pre-formatted as "NN.00"
    (exactly matching the real export's own always-two-decimal-places convention, even
    though the fractional part is always ".00" in practice - this project has no source for
    genuine sub-second precision anywhere) - degrees stay a plain, unpadded string, also
    matching the real export (e.g. "8", not "08"). A rounding carry (59.6" -> 60") rolls
    over into the next minute (and, rarely, the next degree) rather than ever emitting an
    invalid "60" seconds value."""
    if value is None:
        return "0", "00.00", "00.00", "0"
    hemisphere = positive_hemisphere if value >= 0 else ("1" if positive_hemisphere == "0" else "0")
    magnitude = abs(value)
    degrees = int(magnitude)
    minutes_full = (magnitude - degrees) * 60
    minutes = int(minutes_full)
    seconds = round((minutes_full - minutes) * 60)
    if seconds >= 60:
        seconds = 0
        minutes += 1
        if minutes >= 60:
            minutes = 0
            degrees += 1
    return str(degrees), f"{minutes:02d}.00", f"{seconds:02d}.00", hemisphere


# A spreadsheet application (Excel/LibreOffice) treats a CSV cell as a formula whenever its
# text starts with one of these characters, regardless of csv.QUOTE_ALL - CSV has no native
# "this is a string, not a formula" cell type. Every value that ends up in one of these
# generated CSVs is either a fixed literal from this codebase or a repeater-derived string,
# and repeater data (city/callsign/talkgroup names, ...) ultimately comes from third-party
# APIs (BrandMeister's global talkgroup registry most notably - see
# brandmeister.ascii_safe_name()'s own docstring on how little that registry's own naming
# is otherwise constrained) rather than anything this project's own code fully controls, so
# a malicious or just carelessly-named upstream entry could otherwise plant a formula that
# runs when a generated CSV is opened directly in a spreadsheet for a look (a normal,
# expected use of a "CSV" export, not just AnyTone's own CPS import). See _csv_safe_value().
_CSV_FORMULA_TRIGGER_CHARS = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe_value(value: str) -> str:
    """Prefixes `value` with a literal single quote if it starts with a character a
    spreadsheet application would otherwise read as a formula marker - the standard
    (OWASP-documented) CSV-injection mitigation. AnyTone's own CPS import is untouched by
    this (it reads every field as plain text regardless of a leading quote); only a value
    someone opens directly in Excel/LibreOffice is affected, and only one that would
    otherwise have actually been misread as a formula."""
    if value and value[0] in _CSV_FORMULA_TRIGGER_CHARS:
        return f"'{value}"
    return value


def _sanitize_csv_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Also one line per value: a line break from source data (a radioid name, a city)
    inside a quoted field is valid CSV but not something the CPS import is known to
    handle (DECISIONS #518)."""
    return [
        {key: _csv_safe_value(plain_text(value) if isinstance(value, str) else value) for key, value in row.items()}
        for row in rows
    ]


def _write_csv(fieldnames: list[str], rows: list[dict[str, str]]) -> str:
    """Shared serialization for every *_to_csv() function below - the one place
    csv.QUOTE_ALL and _sanitize_csv_rows() (CSV-injection mitigation - see
    _csv_safe_value()) are applied, so every generated CSV gets both without having to
    remember it at each individual call site."""
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(_sanitize_csv_rows(rows))
    return output.getvalue()


def _aprs_to_csv(row: dict[str, str], model: AnytoneModel) -> str:
    header = APRS_CSV_HEADER if model.is_d890uv else APRS_CSV_HEADER_DEFAULT
    return _write_csv(header, [row])


def _gps_roaming_to_csv(rows: list[dict[str, str]]) -> str:
    return _write_csv(GPS_ROAMING_CSV_HEADER, rows)


def _receive_groups_to_csv(rows: list[dict[str, str]]) -> str:
    return _write_csv(RECEIVE_GROUP_CSV_HEADER, rows)


def _channel_name(callsign: str, suffix: str) -> str:
    base = (callsign or "REPEATER").strip().upper()
    name = f"{base}-{suffix}"
    return name[:16]


def _ctcss(tone: float | None) -> str:
    return f"{tone:.1f}" if tone else "Off"


def _channels_to_csv(channels: list[dict[str, str]], model: AnytoneModel) -> str:
    """Write Channel.CSV. Internally every channel dict always uses "Contact/Talk Group" as
    its key (see _common_fields()/_digital_channel()/_aprs_channels()) regardless of model -
    only here, at serialization time, does it become model.contact_column_name, since that's
    the one column AnyTone itself names differently per model (see AnytoneModel's own
    docstring)."""
    header = [model.contact_column_name if name == "Contact/Talk Group" else name for name in CHANNEL_CSV_HEADER]
    rows = [
        {(model.contact_column_name if key == "Contact/Talk Group" else key): value for key, value in channel.items()}
        for channel in channels
    ]
    return _write_csv(header, rows)


def _radio_ids_to_csv(rows: list[dict[str, str]]) -> str:
    return _write_csv(RADIO_ID_CSV_HEADER, rows)


def _talkgroups_to_csv(rows: list[dict[str, str]]) -> str:
    return _write_csv(TALKGROUPS_CSV_HEADER, rows)


def _scanlist_to_csv(rows: list[dict[str, str]]) -> str:
    return _write_csv(SCANLIST_CSV_HEADER, rows)


def _roaming_channels_to_csv(rows: list[dict[str, str]]) -> str:
    return _write_csv(ROAMING_CHANNEL_CSV_HEADER, rows)


def _roaming_zones_to_csv(rows: list[dict[str, str]]) -> str:
    return _write_csv(ROAMING_ZONE_CSV_HEADER, rows)


def build_zone_rows(zones: list[GeneratedZone], model: AnytoneModel) -> list[dict[str, str]]:
    """Build DMRZone.CSV rows from codeplug.zones (see Codeplug.generate_zones); the member
    closest to the zone's own geographic centroid (_nearest_to_centroid()) becomes its
    default "A"/"B" VFO channel - falling back to the first member for a zone with no
    geographic members at all (e.g. license-free/CALL-APRS/country zones)."""
    rows = []
    for index, zone in enumerate(zones, start=1):
        default_channel = _nearest_to_centroid(zone.channels)
        row = {
            "No.": str(index),
            "Zone Name": zone.name,
            "Zone Channel Member": "|".join(channel.name for channel in zone.channels),
            "A Channel": default_channel.name,
            "B Channel": default_channel.name,
        }
        if model.zone_frequency_columns:
            row["Zone Channel Member RX Frequency"] = "|".join(
                f"{channel.repeater.rx_frequency:.5f}" for channel in zone.channels
            )
            row["Zone Channel Member TX Frequency"] = "|".join(
                f"{channel.repeater.tx_frequency:.5f}" for channel in zone.channels
            )
            row["A Channel RX Frequency"] = f"{default_channel.repeater.rx_frequency:.5f}"
            row["A Channel TX Frequency"] = f"{default_channel.repeater.tx_frequency:.5f}"
            row["B Channel RX Frequency"] = f"{default_channel.repeater.rx_frequency:.5f}"
            row["B Channel TX Frequency"] = f"{default_channel.repeater.tx_frequency:.5f}"
            row["Zone Hide "] = "0"
        rows.append(row)
    return rows


def _zones_to_csv(rows: list[dict[str, str]], model: AnytoneModel) -> str:
    header = ZONE_CSV_HEADER_WITH_FREQ if model.zone_frequency_columns else ZONE_CSV_HEADER_NO_FREQ
    return _write_csv(header, rows)
