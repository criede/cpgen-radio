"""Builds an OpenGD77-firmware codeplug (Channels.csv) from a Repeater list, packaged as a ZIP.

The 24-column base layout and each column's valid values are taken from the official
"CSV Export and Import Features" documentation by G4EML
(opengd77.com/downloads/PC_CPS/Latest/OpenGD77_CPS_CSV Features.pdf). Some newer CPS
builds additionally expect three more columns - "APRS", "Latitude", "Longitude" - as
seen in the working community generator umbertoragone/qdmr-yaml-to-opengd77-csv; this
isn't covered by the official PDF, so it's opt-in via OpenGD77Config.include_gps_columns
(see there). Header text for both the base and GPS columns is taken verbatim from that
generator's source, since it's a real, working generator - safer than the PDF's prose,
which appears to have at least one column name mangled in extraction ("TS2_TA+Tx").

Only Channels.csv is built so far. Contacts.csv, TG_Lists.csv, Zones.csv and DTMF.csv
are not yet implemented, so every digital channel references no named Contact/TG List
("None" - "not used", per the docs), same as the reference generator does for the same
reason.
"""

from __future__ import annotations

import csv
import io
import warnings
from dataclasses import dataclass, field

from codeplug import Codeplug
from repeaters import Repeater


class OpenGD77Error(RuntimeError):
    """Raised for invalid OpenGD77 configuration, such as an unknown radio model."""


@dataclass(frozen=True)
class OpenGD77Model:
    """One supported OpenGD77-firmware radio and its channel-list capacity."""

    name: str
    max_channels: int  # OpenGD77 CPS channel numbers run 1-1023 regardless of model


OPENGD77_MODELS = {
    model.name: model
    for model in [
        OpenGD77Model("RT3S", 1023),
        OpenGD77Model("RT3S-GPS", 1023),
        OpenGD77Model("GD77", 1023),
    ]
}

CHANNELS_CSV_HEADER = [
    "Channel Number", "Channel Name", "Channel Type", "Rx Frequency", "Tx Frequency",
    "Bandwidth (kHz)", "Colour Code", "Timeslot", "Contact", "TG List", "DMR ID",
    "TS1_TA_Tx", "TS2_TA_Tx ID", "RX Tone", "TX Tone", "Squelch", "Power", "Rx Only",
    "Zone Skip", "All Skip", "TOT", "VOX", "No Beep", "No Eco",
]
# Only appended when OpenGD77Config.include_gps_columns is set - see the module docstring.
CHANNELS_CSV_GPS_COLUMNS = ["APRS", "Latitude", "Longitude"]


@dataclass
class OpenGD77Config:
    """Configuration for one OpenGD77 codeplug build.

    callsign/device_id identify the codeplug itself - the operator and radio it's
    programmed for - deliberately separate from any callsign used elsewhere in cpgen
    to authenticate against repeaterbook.com/radioid.net/BrandMeister.
    """

    model: str
    callsign: str = ""  # the codeplug's own callsign; NOT the API-auth callsign
    device_id: str = ""  # e.g. "HT1", "Mobile" - distinguishes this codeplug from others of the same callsign
    countries: list[str] = field(default_factory=list)
    # Whether to append the "APRS"/"Latitude"/"Longitude" columns - see the module
    # docstring for why this is opt-in rather than always-on. Worth setting True for
    # GPS-capable models such as RT3S-GPS if your CPS build expects them.
    include_gps_columns: bool = False

    def resolved_model(self) -> OpenGD77Model:
        model = OPENGD77_MODELS.get(self.model)
        if model is None:
            available = ", ".join(sorted(OPENGD77_MODELS))
            raise OpenGD77Error(f"Unknown OpenGD77 model {self.model!r}. Supported models: {available}")
        return model

    def resolved_callsign(self) -> str:
        if not self.callsign:
            raise OpenGD77Error(
                "This codeplug has no 'callsign'. Set one per codeplug entry - it is not inherited from "
                "the top-level API-auth callsign."
            )
        return self.callsign

    def resolved_device_id(self) -> str:
        if not self.device_id:
            raise OpenGD77Error("This codeplug has no 'device_id'. Set one per codeplug entry, e.g. 'HT1'.")
        return self.device_id


def build_channels(repeaters: list[Repeater], config: OpenGD77Config) -> list[dict[str, str]]:
    """Build Channels.csv rows: one per (repeater, mode) pair."""
    channels: list[dict[str, str]] = []
    for repeater in repeaters:
        if "FM" in repeater.modes:
            channels.append(_analog_channel(repeater, config))
        if "DMR" in repeater.modes:
            channels.append(_digital_channel(repeater, config))
    for index, channel in enumerate(channels, start=1):
        channel["Channel Number"] = str(index)
    return channels


class OpenGD77:
    """Fills in a Codeplug for one OpenGD77-firmware radio from a Repeater list, per an OpenGD77Config."""

    def __init__(self, config: OpenGD77Config):
        self.config = config

    def build_codeplug(self, repeaters: list[Repeater], codeplug: Codeplug) -> Codeplug:
        """Populate and return `codeplug` (its callsign/device_id are already set)."""
        model = self.config.resolved_model()
        self.config.resolved_callsign()
        self.config.resolved_device_id()

        channels = build_channels(repeaters, self.config)
        if len(channels) > model.max_channels:
            warnings.warn(
                f"{self.config.model} supports at most {model.max_channels} channels; {len(channels)} were generated."
            )

        codeplug.device_type = model.name
        codeplug.files = {"Channels.csv": _channels_to_csv(channels, self.config).encode("utf-8")}
        return codeplug


def _analog_channel(repeater: Repeater, config: OpenGD77Config) -> dict[str, str]:
    row = {
        "Channel Name": _channel_name(repeater.callsign, "FM"),
        "Channel Type": "Analogue",
        "Rx Frequency": f"{repeater.rx_frequency:.5f}",
        "Tx Frequency": f"{repeater.tx_frequency:.5f}",
        "Bandwidth (kHz)": "12.5",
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
        **_common_fields(),
    }
    if config.include_gps_columns:
        row.update(_gps_fields())
    return row


def _digital_channel(repeater: Repeater, config: OpenGD77Config) -> dict[str, str]:
    row = {
        "Channel Name": _channel_name(repeater.callsign, "DMR"),
        "Channel Type": "Digital",
        "Rx Frequency": f"{repeater.rx_frequency:.5f}",
        "Tx Frequency": f"{repeater.tx_frequency:.5f}",
        "Bandwidth (kHz)": "",
        "Colour Code": str(repeater.color_code) if repeater.color_code is not None else "1",
        "Timeslot": "1",
        "Contact": "None",
        "TG List": "None",
        "DMR ID": "None",
        "TS1_TA_Tx": "Off",
        "TS2_TA_Tx ID": "Off",
        "RX Tone": "",
        "TX Tone": "",
        "Squelch": "",
        **_common_fields(),
    }
    if config.include_gps_columns:
        row.update(_gps_fields())
    return row


def _common_fields() -> dict[str, str]:
    return {
        "Power": "Master",
        "Rx Only": "No",
        "Zone Skip": "No",
        "All Skip": "No",
        "TOT": "0",
        "VOX": "Off",
        "No Beep": "No",
        "No Eco": "No",
    }


def _gps_fields() -> dict[str, str]:
    return {"APRS": "None", "Latitude": "0", "Longitude": "0"}


def _channel_name(callsign: str, suffix: str) -> str:
    base = (callsign or "REPEATER").strip().upper()
    return f"{base}-{suffix}"[:16]


def _tone(value: float | None) -> str:
    return f"{value:.1f}" if value else "None"


def _channels_to_csv(channels: list[dict[str, str]], config: OpenGD77Config) -> str:
    header = CHANNELS_CSV_HEADER + (CHANNELS_CSV_GPS_COLUMNS if config.include_gps_columns else [])
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=header, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(channels)
    return output.getvalue()
