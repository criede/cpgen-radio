"""Builds a RadioFoundry codeplug: one qdmr YAML file for the RadioFoundry Codeplug Editor.

RadioFoundry (<https://radiofoundry.org>, MIT, github.com/radiofoundry/radiofoundry) is an
open multi-mode firmware for several DMR radios. Its browser Codeplug Editor opens a qdmr
0.15 YAML file directly (docs/spec/qdmr-yaml.html) - the one documented import format that
carries DMR data. Its own CSV tables exist, but their column names are not documented
("Save a table first to see the columns"), and "Records missing from the file are removed"
on import, so cpgen does not guess them. OpenGD77 CSV is not documented as an import at all.

So this backend builds the same tables as opengd77.py (same firmware-wide limits, the same
channel/zone/contact/RX-group shape) and renders them with qdmr.build_document() - no
second zone build, no second YAML writer. The OpenGD77 CSVs themselves are not written:
RadioFoundry cannot import them, and they would only invite a wrong import.

Limits are RadioFoundry's own constants, the same for every radio, from
core/codeplug/codeplug.h (main, read 2026-12-25): CODEPLUG_CHANNELS_MAX 1024,
CODEPLUG_ZONES_MAX 68, CODEPLUG_ZONE_MAX 80 (channels per zone), CODEPLUG_CONTACTS_MAX 1024,
CODEPLUG_LISTS_MAX 76 (RX group lists), CODEPLUG_LIST_LEN 32 (contacts per list),
CODEPLUG_NAME_LEN 16 (channel, contact, zone and list names). The docs repeat 1024 channels,
1024 contacts, zone 0..67, RX group list 1..76 and 16-character names, and the qdmr import
keeps "the first 80 channels" of a zone and "the first 32 contacts" of a list. The APRS
configuration name holds 8 and its comment 23 characters (qdmr-yaml.html 3.6) - cut here,
since the editor would cut them anyway.

What the YAML import drops (qdmr-yaml.html): scanLists, roaming, commercial, sms. Scanning
is per zone on the radio (no scan-list object), so cpgen offers no scan lists. Roaming is a
per-zone flag in the radio's settings, not in the codeplug (docs/spec/dmr-roaming.md 5.1:
roam_zones, one bit per zone index): TRANSFER_FILENAME lists each zone with its cpgen roaming
flag, and cpgen's own transfer (radiofoundry_cps.py) sets the flags over the debug link
after writing. The editor import can't. Sites: the firmware takes every DMR repeater channel
of the zone with the same talk target, unless a channel of the zone has the open-firmware
Roaming flag (channel record 0x26 bit 0, 5.2) - then only those. cpgen flags exactly the
is_roaming_channel() ones (BrandMeister), the rule every renderer follows; a roaming zone
without one is no roaming zone here, since the firmware would roam over DMR+ channels then.

C4FM (YSF): the open-firmware channel record knows FM and DMR only. RadioFoundry stores a
YSF channel as that record in its safe stand-in shape (receive-only DMR) plus a channel tag
of kind 103 in the codeplug settings area (channel-modes.md 2, ysf-codeplug.md), and the YSF
callsign in kind 103's radio-wide record. The YAML carries the stand-in (the editor and any
other tool see a receive-only DMR channel, as the firmware intends); TRANSFER_FILENAME names
the C4FM channels, and cpgen's transfer writes the tags (radiofoundry_image.encode()). DG-ID
0 both ways (send 00, hear all): no source gives a repeater's DG-ID. A board whose air
interface can't run YSF parks such a channel (channel-modes.md 6).
P25 and NXDN conventional (kinds 2 and 4, p25-codeplug.md 2, nxdn-codeplug.md 2) go the
same way, for every repeater a source lists with the mode. No source gives a NAC, RAN or
NXDN rate, so both take what the Codeplug Editor gives a new channel of the kind (mode_p25.js
/ mode_nxdn.js newParams): P25 NAC 293 both ways, normal squelch; NXDN every RAN received,
RAN 1 sent, RAN squelch - but 4800 bit/s, not the editor's 9600: MMDVM, the ham hotspots and
the NXDN reflector network, runs NXDN at 4800 only (DECISIONS #676). The YAML names only the
rate (a missing key is the new channel's default, qdmr-yaml.md 3.7); the tag's parameter
block is zeroed but for the rate bit. Talk target: the stand-in's contact is none, so talk
group 1.
APRS over DMR exists, but send-via and destination are radio settings, not in the codeplug -
so dmr_aprs stays False (no APRS-via-talkgroup channels); cpgen's transfer sets both
(aprs_via, the BrandMeister APRS talkgroup) over the debug link. FM APRS is in the codeplug (positioning).

Radios: every radio RadioFoundry's README and docs/spec/radios.md list, finished or not -
owner: "nimm alle geräte auf, auch die unfertigen". RadioFoundryModel.status says how far
each port is (from that README, 2026-12-25); generation warns for an unfinished one. Bands
come from each radio's page in docs/user/23-radios or docs/spec/radios.md (every listed
radio is a 2 m / 70 cm one except the MD-380 images and the RT10); supports_gps is True only
where those pages name GPS (informational, gates nothing).

Programming (radiofoundry_cps.py) needs the board's flash offset (cps_offset): the shim
takes physical addresses, the image sits at the board's openfw_eeprom
(boards/<board>/flash_*.c). A radio with no board in the RadioFoundry source yet has None -
no firmware exists to talk to.
"""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass

import codeplug as codeplug_module
import opengd77
import qdmr
from codeplug import Codeplug, is_roaming_channel, is_swl_callsign
from tx_power import PowerLevel, same_watts

# The qdmr YAML file the Codeplug Editor opens ("Open File"), and the import notes next to it.
CODEPLUG_FILENAME = "radiofoundry-codeplug.yaml"
README_FILENAME = "README.md"
# What only cpgen's own transfer writes (module docstring): the zones' roaming flags, the
# roaming sites, the channels of a kind (C4FM, P25, NXDN) and the YSF callsign.
TRANSFER_FILENAME = "radiofoundry-transfer.json"
# ysf-codeplug.md 1: the YSF callsign, 10 characters of 0-9, A-Z, "-" and "/".
YSF_CALLSIGN_LENGTH = 10
# cpgen's mode -> the kind's short name (channel-modes.md 4), for the YAML and the transfer.
KIND_NAMES = {"C4FM": "YSF", "P25": "P25", "NXDN": "NXDN"}
# The kind's parameter block in the YAML where cpgen differs from a new channel's defaults
# (radiofoundry_image.KIND_TAGS writes the same into the tag).
KIND_SETTINGS = {"NXDN": {"rate9600": False}}
# NXDN unit IDs are 1-65519 (nxdn-codeplug.md 1); 1 when the operator has none.
NXDN_UNIT_ID_MAX = 65519
NXDN_UNIT_ID_FALLBACK = 1
NXDN_ID_MISSING = (
    "No NXDN ID is registered for {callsign} at radioid.net, so the NXDN channels send unit "
    "ID 1. Without an NXDN ID of your own, hotspots, repeaters and the NXDN reflector network "
    "show no callsign for you, and one that admits only registered or its own IDs ignores you. "
    "The NXDN ID is separate from the DMR ID (4 to 5 digits): request one in your account at "
    "https://radioid.net, then generate the codeplug again."
)

# qdmr-yaml.html 3.6: APRS configuration name and comment lengths.
APRS_NAME_MAX_LENGTH = 8
APRS_COMMENT_MAX_LENGTH = 23
# aprs.md 4 "Send via": FM (AFSK on the APRS frequency), DMR (position to the BrandMeister
# APRS gateway through the current DMR channel) or both. A radio setting, not in the codeplug.
APRS_VIAS = codeplug_module.APRS_VIAS
# The network whose APRS talkgroup is the DMR destination (aprs.md 570: BrandMeister).
APRS_DMR_NETWORK = "BrandMeister"


class RadioFoundryError(opengd77.OpenGD77Error):
    """Raised for invalid RadioFoundry configuration, such as an unknown radio model."""


# The modes a firmware may be built without (config/features.mk: CONFIG_DMR, CONFIG_YSF,
# CONFIG_P25, CONFIG_NXDN; the last three stop the build without DMR), each with its
# RadioFoundryConfig field. Defaults: owner, DECISIONS #714 and #715.
OPTIONAL_MODES = (
    codeplug_module.OptionalMode("DMR", "dmr_channels", True),
    codeplug_module.OptionalMode("C4FM", "c4fm_channels", True, needs="DMR"),
    codeplug_module.OptionalMode("P25", "p25_channels", False, needs="DMR"),
    codeplug_module.OptionalMode("NXDN", "nxdn_channels", False, needs="DMR"),
)


@dataclass(frozen=True)
class RadioFoundryModel(opengd77.OpenGD77Model):
    """One RadioFoundry radio. Every capacity field keeps OpenGD77Model's default, which is
    exactly RadioFoundry's codeplug.h set (see the module docstring); only bands, GPS, APRS,
    the port status and the CPS offset differ per radio. country_zones stays True: the 68
    zones are a firmware constant."""

    # How far RadioFoundry's port is: STATUS_SUPPORTED or one of the other STATUS_* texts.
    status: str = "supported"
    # The board's openfw_eeprom (physical flash address of the codeplug image), None = no
    # board in the RadioFoundry source yet, so nothing to program over the cable.
    cps_offset: int | None = 0
    # C4FM (YSF), P25 and NXDN on top of OpenGD77's FM/DMR (module docstring); C4FM by
    # default since full DOK zones are cut instead of refused (DECISIONS #603).
    modes: frozenset[str] = frozenset({"FM", "DMR", "C4FM", "P25", "NXDN"})
    optional_modes: tuple[codeplug_module.OptionalMode, ...] = OPTIONAL_MODES
    # The radio's APRS send-via setting (RadioFoundryConfig.aprs_via), set by cpgen's transfer.
    aprs_send_via: bool = True
    # TLE records the radio's satellite store holds (docs/spec/satellite.md 6: capacity 10),
    # where the board builds CONFIG_SATELLITE_TLE by default: it needs a display and a
    # satellite flash area (boards/*/flash_*.c satellite_addr). Off: AT-D578UV (RAM,
    # boards/d578uv/config.mk), RT10 (no display); 0 too for a radio with no board yet.
    satellite_capacity: int = 10
    # MHz ranges the board transmits in: the `band_t` rows with tx=true in RadioFoundry's
    # boards/<board>/board.c or bands.h (read at commit 1ba084bd, 2026-12-25). The core
    # refuses TX outside them, so cpgen makes such a channel RX only instead of a channel
    # that silently cannot send. Empty: no board in the source yet, nothing checked.
    tx_ranges_mhz: tuple[tuple[float, float], ...] = ()
    # What the radio reports as `board.name` (debug link view 28, debuglink.md): the
    # `board_t .name` of boards/<board>/board.c, BOARD_T_NAME in board.mk for the AT-D578UV
    # and its Artery build boards/d578uva (read 2026-12-26). The cable jobs refuse any other
    # board (radiofoundry_cps.check_board()): the radio type the CPS reports is 6 for every
    # HR_C7000 board and the MD-UV380 alike, so it can't tell a GD-88 from an RT3S. The
    # GD-88's "GD-88 B" is its second SoC, never on the USB port. Empty: no board yet.
    board_names: tuple[str, ...] = ()
    # OpenGD77Model.power_levels with the board's own watts (`power_names` in
    # boards/<board>/board.c; which level a step gives:
    # codeplug.c power_from_byte(), two steps that give the same level count once). None: the
    # board names its levels without watts, or there is no board yet.
    power_levels: tuple[PowerLevel, ...] = (PowerLevel("P1"), PowerLevel("P3"), PowerLevel("P6"), PowerLevel("P9"))
    # The standard key assignment (owner, DECISIONS #706) of the board's first side_keys, in
    # their order: (name on the radio, press, long press), radiofoundry_image.KEY_FUNCTIONS.
    # Empty: a mobile (its PTT is on the microphone), no dual watch (RT10) or no board yet.
    default_keys: tuple[tuple[str, str, str], ...] = ()

    @property
    def firmware_update(self) -> str:
        """The web flasher's Update (firmware_update.py) for a radio RadioFoundry runs on:
        it reports its build over the CPS port. A port in progress or planned has no build."""
        if self.cps_offset is None or self.status in (STATUS_IN_PROGRESS, STATUS_PLANNED):
            return ""
        return "radiofoundry"


STATUS_SUPPORTED = "supported"
STATUS_PARTLY = "partly tested on the radio"
STATUS_DEVELOPMENT = "in development, no release yet"
STATUS_BRINGUP = "in bring-up"
STATUS_IN_PROGRESS = "port in progress, not released"
STATUS_PLANNED = "planned, no firmware yet"

# Single band per firmware image (MD-380: "UHF 400-480 or VHF 136-174") - one model each,
# so a codeplug never holds channels the flashed image cannot tune. A GD-77S, like OpenGD77's,
# reaches only 16 channels of a zone with its 16-position knob, as does the display-less RT10.
# TX ranges of the boards (RadioFoundryModel.tx_ranges_mhz): VHF 136-174 and UHF 400-480 on
# most, 400-470 on the DM-1801 Pro (boards/dm1801pro/bands.h), one band per MD-380 image.
# Standard keys (RadioFoundryModel.default_keys). The key below PTT: A/B, long dual watch. The
# firmware has no function for "PTT plus key", so the other side key is the 1750 Hz burst
# (held or tapped, it keys the transmitter by itself). The top key: monitor on/off, long scan.
# Key positions: docs/user/23-radios.md, boards/dm32/board_keys.h, hardware-mduv380.md 5.
_KEY_AB = ("ab", "dual_watch")
_KEY_BURST = ("tone_burst", "none")
_KEY_MONITOR = ("monitor_toggle", "scan")
_KEYS_SK1_BELOW_PTT = (("SK1", *_KEY_AB), ("SK2", *_KEY_BURST))  # DM-32UV, DM-36
_KEYS_SK2_BELOW_PTT = (("SK1", *_KEY_BURST), ("SK2", *_KEY_AB))
# The MD-380's transmit tone path isn't written (boards/md380/config.mk): no burst there.
_KEYS_MD380 = (("SK1", *_KEY_MONITOR), ("SK2", *_KEY_AB))
_POWER_250_500 = same_watts(P1=0.25, P3=0.5, P6=1, P9=5)
_POWER_100_500 = same_watts(P1=0.1, P3=0.5, P6=1, P9=5)
_TX_VU = ((136.0, 174.0), (400.0, 480.0))
RADIOFOUNDRY_MODELS = {
    model.name: model
    for model in [
        # Its "500mW" level reads 0.6-0.75 W (docs/user/23-radios.md).
        RadioFoundryModel("DM-32UV", power_levels=(PowerLevel("P1", 0.5, 0.5, 0.75, 0.75), *same_watts(P3=1, P6=2.5), PowerLevel("P9", 9, 8)),
                          supports_gps=True, cps_offset=0x700000, tx_ranges_mhz=_TX_VU,
                          board_names=("DM-32UV",), default_keys=_KEYS_SK1_BELOW_PTT),
        # No top key: the lowest side key takes its functions.
        RadioFoundryModel("DM-1701/RT84", power_levels=_POWER_250_500,
                          tx_ranges_mhz=_TX_VU, board_names=("DM-1701",),
                          default_keys=(*_KEYS_SK2_BELOW_PTT, ("SK3", *_KEY_MONITOR))),
        RadioFoundryModel("DM-1801 Pro", power_levels=same_watts(P1=0.25, P3=1, P6=2.5, P9=7),
                          cps_offset=0x700000, tx_ranges_mhz=((136.0, 174.0), (400.0, 470.0)),
                          board_names=("DM-1801 Pro",),
                          default_keys=(*_KEYS_SK2_BELOW_PTT, ("SOS", *_KEY_MONITOR))),
        # Only the top level has a figure, 20 W nominal (docs/user/23-radios.md).
        RadioFoundryModel("DB25-D PRO/CDR-300UV", power_levels=(
            PowerLevel("P1"), PowerLevel("P3"), PowerLevel("P6"), PowerLevel("P9", 20, 20)), supports_gps=True, tx_ranges_mhz=_TX_VU, board_names=("DB25-D",)),
        # "No APRS RX" on this radio, and APRS sending is not confirmed either.
        RadioFoundryModel("MD-380 UHF/MD-390/RT3", power_levels=_POWER_100_500,
                          bands=("70cm",), analog_aprs=False,
                          tx_ranges_mhz=((400.0, 480.0),), board_names=("MD-380",), default_keys=_KEYS_MD380),
        RadioFoundryModel("MD-380 VHF/MD-390/RT3", power_levels=_POWER_100_500,
                          bands=("2m",), analog_aprs=False,
                          tx_ranges_mhz=((136.0, 174.0),), board_names=("MD-380 VHF",), default_keys=_KEYS_MD380),
        # P9: 5 W or, with the 10 W image, 10 W.
        RadioFoundryModel("MD-UV380/MD-UV390/RT3S", power_levels=(
            *same_watts(P1=0.25, P3=0.5, P6=2), PowerLevel("P9", 5, 5, 10, 10)),
                          tx_ranges_mhz=_TX_VU, board_names=("MD-UV380", "MD-UV380 10W"),
                          default_keys=_KEYS_SK2_BELOW_PTT),
        RadioFoundryModel("MD-9600/RT90", power_levels=(*same_watts(P1=1, P6=10), PowerLevel("P9", 40, 35)),
                          tx_ranges_mhz=_TX_VU, board_names=("MD-9600",)),
        # README: on the radio only in part (hotspot, SFR, zone sharing still missing).
        # 220-225 MHz is receive only on this board (boards/d578uv/board.c).
        # No default_keys: the owner wants this radio's own key assignment left alone.
        RadioFoundryModel("AT-D578UV", power_levels=(*same_watts(P1=1, P3=10, P6=25), PowerLevel("P9", 50, 45)),
                          supports_gps=True, status=STATUS_PARTLY, satellite_capacity=0,
                          tx_ranges_mhz=_TX_VU, board_names=("AT-D578UV", "AT-D578UV-AT32")),
        RadioFoundryModel("RT10", power_levels=(PowerLevel("P1"), PowerLevel("P9")), bands=("33cm",), max_channels_per_zone=16, cps_offset=0x110000,
                          satellite_capacity=0, tx_ranges_mhz=((902.0, 928.0),), board_names=("RT10",)),
        # GD88_TX=1 in boards/gd88/config.mk (a GD88_TX=0 build is receive only).
        RadioFoundryModel("GD-88/DR-880UV", power_levels=_POWER_100_500,
                          supports_gps=True, status=STATUS_DEVELOPMENT, tx_ranges_mhz=_TX_VU,
                          board_names=("GD-88",),
                          default_keys=(*_KEYS_SK2_BELOW_PTT, ("SOS", *_KEY_MONITOR))),
        RadioFoundryModel("DM-36", status=STATUS_BRINGUP, cps_offset=0x700000, tx_ranges_mhz=_TX_VU,
                          board_names=("Baofeng DM-36",), default_keys=_KEYS_SK1_BELOW_PTT),
        RadioFoundryModel("AT-D878UV/878UV Plus/878UVII Plus", supports_gps=True, status=STATUS_IN_PROGRESS,
                          cps_offset=None, satellite_capacity=0),
        RadioFoundryModel("GD-77/MD-760/DM-1801/RD-5R", status=STATUS_IN_PROGRESS,
                          cps_offset=None, satellite_capacity=0),
        RadioFoundryModel("GD-77S", max_channels_per_zone=16, status=STATUS_IN_PROGRESS,
                          cps_offset=None, satellite_capacity=0),
        RadioFoundryModel("AT-D890UV/DA-7X2/Maverick", supports_gps=True, status=STATUS_IN_PROGRESS,
                          cps_offset=None, satellite_capacity=0),
        RadioFoundryModel("AT-D168UV/GD-168", status=STATUS_IN_PROGRESS, cps_offset=None, satellite_capacity=0),
        RadioFoundryModel("MD-2017/RT82", status=STATUS_IN_PROGRESS, cps_offset=None, satellite_capacity=0),
        RadioFoundryModel("DB40-D/CDR-700UV", supports_gps=True, status=STATUS_PLANNED,
                          cps_offset=None, satellite_capacity=0),
        RadioFoundryModel("AT-D868UV", status=STATUS_PLANNED, cps_offset=None, satellite_capacity=0),
        RadioFoundryModel("DMR-6X2/DJ-MD5/GD-AT10G", supports_gps=True, status=STATUS_PLANNED,
                          cps_offset=None, satellite_capacity=0),
    ]
}


@dataclass
class RadioFoundryConfig(opengd77.OpenGD77Config):
    """OpenGD77Config's fields ("radiofoundry:" block, "generic:" layered first) plus the
    APRS send-via (APRS_VIAS) and the standard key assignment (RadioFoundryModel.default_keys),
    which only cpgen's transfer sets (TRANSFER_FILENAME), and the switches of OPTIONAL_MODES."""

    aprs_via: str = "rf"
    default_keys: bool = True
    dmr_channels: bool = True
    c4fm_channels: bool = True
    p25_channels: bool = False
    nxdn_channels: bool = False

    def resolved_model(self) -> RadioFoundryModel:
        """The model with only the modes this codeplug uses (codeplug.with_enabled_modes())."""
        model = RADIOFOUNDRY_MODELS.get(self.model)
        if model is None:
            available = ", ".join(sorted(RADIOFOUNDRY_MODELS))
            raise RadioFoundryError(f"Unknown RadioFoundry model {self.model!r}. Supported models: {available}")
        return codeplug_module.with_enabled_modes(
            model, {optional.key: getattr(self, optional.key) for optional in model.optional_modes})

    def resolved_aprs_comment(self) -> str:
        return (self.aprs_comment or "cpgen " + self.callsign)[:APRS_COMMENT_MAX_LENGTH]

    def resolved_aprs_via(self) -> str:
        try:
            return codeplug_module.resolve_aprs_via(self.aprs_via)
        except ValueError as exc:
            raise RadioFoundryError(str(exc)) from exc


channel_name = opengd77.channel_name


def _cut_aprs_texts(document: dict) -> None:
    for system in document.get("positioning", []):
        aprs = system.get("aprs")
        if aprs:
            aprs["name"] = str(aprs.get("name", ""))[:APRS_NAME_MAX_LENGTH].rstrip()
            aprs["message"] = str(aprs.get("message", ""))[:APRS_COMMENT_MAX_LENGTH]


def _notes(codeplug: Codeplug) -> str:
    return (
        f"# RadioFoundry codeplug: {codeplug.device_type}\n\n"
        "For radios running the RadioFoundry firmware, not the original vendor firmware.\n\n"
        "1. Open the Codeplug Editor at <https://radiofoundry.org> in Chrome or Edge.\n"
        "2. Read the codeplug from the radio first and save it as a backup.\n"
        f"3. Open File: `{CODEPLUG_FILENAME}` (qdmr YAML).\n"
        "4. Check channels and zones in the editor, then write the codeplug to the radio.\n\n"
        "Included: FM/DMR channels, tones, RX-only flags, contacts, radio IDs, RX group lists, "
        "zones and the FM APRS configuration. Not included: scan lists - RadioFoundry scans a "
        "zone itself. Only cpgen's own transfer (Actions tab) writes, from "
        f"`{TRANSFER_FILENAME}`: the standard key assignment, the roaming zones and the APRS send-via "
        "(the radio keeps these two in its settings). The C4FM, P25 and NXDN channels come with the editor's own block, so the "
        "editor imports them with their mode. After an editor import, switch roaming on per zone "
        "on the radio (Tools > Roaming) and set APRS Send via there (Tools > APRS).\n"
    )


def ysf_callsign(callsign: str) -> str:
    """The YSF callsign record's text; empty (YSF receives only) for an SWL profile."""
    if is_swl_callsign(callsign):
        return ""
    text = "".join(c for c in callsign.upper() if c.isascii() and (c.isalnum() or c in "-/"))
    return text[:YSF_CALLSIGN_LENGTH]


def transfer_plan(codeplug: Codeplug, max_channels_per_zone: int, callsign: str, aprs_via: str = "rf",
                  keys: tuple[tuple[str, str, str], ...] = ()) -> dict:
    """TRANSFER_FILENAME's content: every zone in image order (the flags follow the zone
    index) with its roaming flag; the channel names that get the Roaming flag (a zone is a
    roaming zone only with a roaming channel among the members the radio keeps); the
    channels of a kind (C4FM, P25, NXDN) with the kind and whether they may transmit; the YSF
    callsign; the APRS send-via with the
    BrandMeister APRS talkgroup as DMR destination (None: the radio keeps its own); the
    standard keys' (press, long press), empty: the radio keeps its own."""
    zones, sites = [], []
    for zone in codeplug.zones:
        members = [channel for channel in zone.channels[:max_channels_per_zone] if is_roaming_channel(channel)]
        roaming = zone.roaming_zone and bool(members)
        zones.append({"name": zone.name, "roaming": roaming})
        if roaming:
            sites.extend(channel.name for channel in members if channel.name not in sites)
    kinds = [{"name": channel.name, "mode": KIND_NAMES[channel.mode], "tx": not channel.listen_only}
             for channel in codeplug.channels if channel.mode in KIND_NAMES]
    aprs = {"via": aprs_via, "dmr_destination": codeplug.aprs_network_talkgroups.get(APRS_DMR_NETWORK)}
    return {"zones": zones, "sites": sites, "kinds": kinds, "ysf_callsign": ysf_callsign(callsign),
            "nxdn_unit_id": nxdn_unit_id(codeplug, kinds, callsign), "aprs": aprs,
            "keys": [[press, hold] for _name, press, hold in keys]}


def nxdn_unit_id(codeplug: Codeplug, kinds: list[dict], callsign: str) -> int | None:
    """The NXDN radio-wide unit ID to write: the operator's NXDN ID, or 1 with a warning when
    radioid.net has none. None (the radio keeps its own) without NXDN channels or for an SWL
    profile, which never transmits. The DMR ID is no fallback: a 7-digit one doesn't fit the
    16-bit NXDN unit ID, and the radio would send 1 anyway (nxdn-codeplug.md 1)."""
    if is_swl_callsign(callsign) or not any(entry["mode"] == "NXDN" for entry in kinds):
        return None
    nxdn_id = getattr(codeplug, "nxdn_id", None)
    if nxdn_id is not None and 1 <= nxdn_id <= NXDN_UNIT_ID_MAX:
        return nxdn_id
    warnings.warn(NXDN_ID_MISSING.format(callsign=callsign))
    return NXDN_UNIT_ID_FALLBACK


def plan_kinds(plan: dict | None) -> dict[str, tuple[str, bool]] | None:
    """Channel name -> (kind short name, may transmit) from a transfer plan; a plan written
    before P25/NXDN lists its C4FM channels under "ysf", each a YSF channel."""
    if not plan:
        return None
    entries = plan.get("kinds")
    if entries is None:
        entries = [{**entry, "mode": "YSF"} for entry in plan.get("ysf") or []]
    return {str(entry["name"]): (str(entry["mode"]), bool(entry.get("tx"))) for entry in entries}


def _add_mode_blocks(document: dict, plan: dict) -> None:
    """The RadioFoundry editor's own YAML block (qdmr-yaml.md 3.7): a C4FM, P25 or NXDN
    channel's kind and whether it may transmit, and the YSF callsign. Without it the editor imported a C4FM
    channel as what qdmr sees, the receive-only DMR stand-in (owner: "rxonly ist quatsch, ich
    will senden"); the cable transfer sets the same through the channel tags. DG-IDs and
    DN/VW, NACs and RANs are left out: the kind's defaults for a new channel, as the tags
    carry them; KIND_SETTINGS adds the NXDN rate."""
    kinds = plan_kinds(plan) or {}
    for entry in document.get("channels", []):
        for channel in entry.values():
            if channel.get("name") in kinds:
                mode, transmit = kinds[channel["name"]]
                channel["radioFoundry"] = {"mode": mode, "transmit": transmit}
                if mode in KIND_SETTINGS:
                    channel["radioFoundry"]["settings"] = dict(KIND_SETTINGS[mode])
    settings = {}
    if plan["ysf_callsign"]:
        settings["YSF"] = {"callsign": plan["ysf_callsign"]}
    if plan.get("nxdn_unit_id"):
        settings["NXDN"] = {"unitId": plan["nxdn_unit_id"]}
    if settings:
        document["radioFoundry"] = {"modeSettings": settings}


def _drop_aprs_configuration(document: dict) -> None:
    document.pop("positioning", None)
    for entry in document.get("channels", []):
        for channel in entry.values():
            channel.pop("aprs", None)


class RadioFoundry:
    """Fills in a Codeplug for one RadioFoundry radio, per a RadioFoundryConfig."""

    def __init__(self, config: RadioFoundryConfig):
        self.config = config

    def build_codeplug(self, codeplug: Codeplug) -> Codeplug:
        """Build the OpenGD77-shaped tables, render them as qdmr YAML, keep only the YAML."""
        model = self.config.resolved_model()
        if model.status != STATUS_SUPPORTED:
            warnings.warn(f"RadioFoundry lists the {model.name} as {model.status}: check the codeplug on the radio.")
        # Without FM APRS the "APRS 2M"/"APRS 70CM" channels stay as listening channels
        # (owner, DECISIONS #601); only the APRS configuration goes.
        analog_aprs = model.analog_aprs
        aprs_via = self.config.resolved_aprs_via()
        if not codeplug_module.model_has_dmr(model):
            # An FM-only firmware: no contacts, no position over DMR.
            codeplug.resolved_talkgroups, codeplug.resolved_contacts = [], []
            aprs_via = "rf"
        opengd77.OpenGD77(self.config).build_codeplug(codeplug)
        document = qdmr.build_document(codeplug)
        if not analog_aprs:
            _drop_aprs_configuration(document)
        _cut_aprs_texts(document)
        plan = transfer_plan(codeplug, model.max_channels_per_zone, self.config.resolved_callsign(),
                             aprs_via, model.default_keys if self.config.default_keys else ())
        _add_mode_blocks(document, plan)
        codeplug.files = {
            CODEPLUG_FILENAME: qdmr.dump_yaml(document),
            README_FILENAME: _notes(codeplug).encode("utf-8"),
            TRANSFER_FILENAME: json.dumps(plan, ensure_ascii=False, indent=1).encode("utf-8"),
        }
        return codeplug
