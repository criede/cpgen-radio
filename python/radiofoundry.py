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
is per zone on the radio (no scan-list object), roaming is switched on per zone on the radio
(Tools > Roaming) - so cpgen offers neither scan lists nor roaming zones for RadioFoundry.
APRS over DMR exists, but its destination is set with RadioFoundry's own debug tool, not in
the codeplug - so dmr_aprs stays False. FM APRS is in the codeplug (positioning).

Radios: the ones RadioFoundry's README marks as building, host-tested and run on the radio
(DM-32UV, DM-1701/RT84, DM-1801 Pro, DB25-D PRO, MD-380, MD-UV380, MD-9600, RT10) plus
AT-D578UV (run on the radio only in part). Left out: GD-88 ("there is no release for this
radio yet") and the DM-36 family ("in bring-up", no FM/DMR voice check yet), and every
radio still listed as planned. Bands come from each radio's page in docs/user/23-radios;
supports_gps is True only where that page names GPS (informational, gates nothing).
"""

from __future__ import annotations

from dataclasses import dataclass

import opengd77
import qdmr
from codeplug import Codeplug, is_synthetic_aprs_channel

# The qdmr YAML file the Codeplug Editor opens ("Open File"), and the import notes next to it.
CODEPLUG_FILENAME = "radiofoundry-codeplug.yaml"
README_FILENAME = "README.md"

# qdmr-yaml.html 3.6: APRS configuration name and comment lengths.
APRS_NAME_MAX_LENGTH = 8
APRS_COMMENT_MAX_LENGTH = 23


class RadioFoundryError(opengd77.OpenGD77Error):
    """Raised for invalid RadioFoundry configuration, such as an unknown radio model."""


@dataclass(frozen=True)
class RadioFoundryModel(opengd77.OpenGD77Model):
    """One RadioFoundry radio. Every capacity field keeps OpenGD77Model's default, which is
    exactly RadioFoundry's codeplug.h set (see the module docstring); only bands, GPS and
    APRS differ per radio. country_zones stays True: the 68 zones are a firmware constant."""


# Single band per firmware image (MD-380: "UHF 400-480 or VHF 136-174") - one model each,
# so a codeplug never holds channels the flashed image cannot tune.
RADIOFOUNDRY_MODELS = {
    model.name: model
    for model in [
        RadioFoundryModel("DM-32UV", supports_gps=True),
        RadioFoundryModel("DM-1701/RT84"),
        RadioFoundryModel("DM-1801 Pro"),
        RadioFoundryModel("DB25-D PRO/CDR-300UV", supports_gps=True),
        # "No APRS RX" on this radio, and APRS sending is not confirmed either.
        RadioFoundryModel("MD-380 UHF/MD-390/RT3", bands=("70cm",), analog_aprs=False),
        RadioFoundryModel("MD-380 VHF/MD-390/RT3", bands=("2m",), analog_aprs=False),
        RadioFoundryModel("MD-UV380/MD-UV390/RT3S"),
        RadioFoundryModel("MD-9600/RT90"),
        # README: on the radio only in part (hotspot, SFR, zone sharing still missing).
        RadioFoundryModel("AT-D578UV", supports_gps=True),
        # 902-928 MHz only; no display, the channel is picked with a 16-position knob, so
        # only the first 16 channels of a zone can be reached (same rule as OpenGD77's GD-77S).
        RadioFoundryModel("RT10", bands=("33cm",), max_channels_per_zone=16),
    ]
}


@dataclass
class RadioFoundryConfig(opengd77.OpenGD77Config):
    """Same fields as OpenGD77Config ("radiofoundry:" block, "generic:" layered first)."""

    def resolved_model(self) -> RadioFoundryModel:
        model = RADIOFOUNDRY_MODELS.get(self.model)
        if model is None:
            available = ", ".join(sorted(RADIOFOUNDRY_MODELS))
            raise RadioFoundryError(f"Unknown RadioFoundry model {self.model!r}. Supported models: {available}")
        return model

    def resolved_aprs_comment(self) -> str:
        return (self.aprs_comment or "cpgen " + self.callsign)[:APRS_COMMENT_MAX_LENGTH]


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
        "zones and the FM APRS configuration. Not included: scan lists and roaming - "
        "RadioFoundry scans a zone and switches roaming on per zone on the radio itself.\n"
    )


def _drop_aprs_channels(codeplug: Codeplug) -> None:
    """For a radio without FM APRS (model.analog_aprs False): no "APRS 2M"/"APRS 70CM"
    channels. Done on the codeplug itself, before the tables, the limit check and the PDF,
    so all of them count what the file really holds."""
    codeplug.channels = [channel for channel in codeplug.channels if not is_synthetic_aprs_channel(channel)]
    for zone in codeplug.zones:
        zone.channels = [channel for channel in zone.channels if not is_synthetic_aprs_channel(channel)]
    codeplug.zones = [zone for zone in codeplug.zones if zone.channels]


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
        analog_aprs = self.config.resolved_model().analog_aprs
        if not analog_aprs:
            _drop_aprs_channels(codeplug)
        opengd77.OpenGD77(self.config).build_codeplug(codeplug)
        document = qdmr.build_document(codeplug)
        if not analog_aprs:
            _drop_aprs_configuration(document)
        _cut_aprs_texts(document)
        codeplug.files = {
            CODEPLUG_FILENAME: qdmr.dump_yaml(document),
            README_FILENAME: _notes(codeplug).encode("utf-8"),
        }
        return codeplug
