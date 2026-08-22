"""Builds an OpenGD77-firmware codeplug (Channels.csv + Zones.csv) from a Repeater list,
packaged as a ZIP.

The 24-column Channels.csv base layout and each column's valid values are taken from the
official "CSV Export and Import Features" documentation by G4EML
(opengd77.com/downloads/PC_CPS/Latest/OpenGD77_CPS_CSV Features.pdf), which also documents
Zones.csv directly: a "Zone Name" column followed by "Channel 1" .. "Channel 80", one
column per member, blank if unused - ZONES_CSV_HEADER below is taken verbatim from that.
Some newer CPS builds additionally expect three more Channels.csv columns - "APRS",
"Latitude", "Longitude" - as seen in the working community generator
umbertoragone/qdmr-yaml-to-opengd77-csv; this isn't covered by the official PDF, so it's
opt-in via OpenGD77Config.include_gps_columns (see there). Header text for both the base
and GPS columns is taken verbatim from that generator's source, since it's a real, working
generator - safer than the PDF's prose, which appears to have at least one column name
mangled in extraction ("TS2_TA+Tx").

Contacts.csv, TG_Lists.csv and DTMF.csv are not yet implemented, so every digital channel
references no named Contact/TG List ("None" - "not used", per the docs), same as the
reference generator does for the same reason.
"""

from __future__ import annotations

import csv
import io
import warnings
from dataclasses import dataclass, field

from codeplug import Codeplug, DEFAULT_NAME_CHARS, GeneratedChannel, GeneratedZone, band_digits, sanitize_channel_name
from repeaters import Repeater


class OpenGD77Error(RuntimeError):
    """Raised for invalid OpenGD77 configuration, such as an unknown radio model."""


@dataclass(frozen=True)
class OpenGD77Model:
    """One supported OpenGD77-firmware radio and its channel/zone-list capacity.

    max_channels_per_zone (80) is directly verified: both the G4EML CSV-format PDF
    ("Zones.csv" has one column per member, "Channel 1 - Channel 80") and the official
    OpenGD77 User Guide ("the OpenGD77 CPS and codeplug format allows up to 80 channels
    per Zone") state it explicitly. max_zones (68) comes from a community forum
    discussion, not a primary doc read directly - treat it as a best-effort figure.
    channel_name_max_length (16) is inferred from the firmware's 16-character display
    width, not an explicitly documented Channels.csv field-length limit.
    modes: the GD-77/RT3S hardware this firmware targets is an analog-FM/DMR radio - no
    C4FM, D-Star, NXDN, P25, M17 or TETRA support, so those modes are never generated.
    bands: the GD-77/RT3S family is a 2m/70cm dual-bander - no 23cm/33cm/6m/4m/1.25m
    hardware, so a repeater on any other band is dropped before it ever becomes a channel
    (see codeplug._build_channels()).
    """

    name: str
    max_channels: int = 1023  # OpenGD77 CPS channel numbers run 1-1023 regardless of model
    max_zones: int = 68
    max_channels_per_zone: int = 80
    channel_name_max_length: int = 16
    channel_name_allowed_chars: str = DEFAULT_NAME_CHARS
    modes: tuple[str, ...] = ("FM", "DMR")
    bands: tuple[str, ...] = ("2m", "70cm")


OPENGD77_MODELS = {
    model.name: model
    for model in [
        OpenGD77Model("RT3S"),
        OpenGD77Model("RT3S-GPS"),
        OpenGD77Model("GD77"),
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

ZONES_CSV_HEADER = ["Zone Name"] + [f"Channel {n}" for n in range(1, 81)]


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


def build_channels(config: OpenGD77Config, codeplug: Codeplug) -> list[dict[str, str]]:
    """Build Channels.csv rows from codeplug.channels (see Codeplug.generate_zones)."""
    channels: list[dict[str, str]] = []
    for generated in codeplug.channels:
        if generated.mode == "FM":
            channels.append(_analog_channel(generated, config))
        elif generated.mode == "DMR":
            channels.append(_digital_channel(generated, config))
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

        codeplug.device_type = model.name
        codeplug.files = {
            "Channels.csv": _channels_to_csv(channels, self.config).encode("utf-8"),
            "Zones.csv": _zones_to_csv(build_zone_rows(codeplug.zones)).encode("utf-8"),
        }
        return codeplug


def _analog_channel(generated: GeneratedChannel, config: OpenGD77Config) -> dict[str, str]:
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
    }
    if config.include_gps_columns:
        row.update(_gps_fields())
    return row


def _digital_channel(generated: GeneratedChannel, config: OpenGD77Config) -> dict[str, str]:
    repeater = generated.repeater
    row = {
        "Channel Name": generated.name,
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
        **_common_fields(generated),
    }
    if config.include_gps_columns:
        row.update(_gps_fields())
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


def _gps_fields() -> dict[str, str]:
    return {"APRS": "None", "Latitude": "0", "Longitude": "0"}


def _tone(value: float | None) -> str:
    return f"{value:.1f}" if value else "None"


def _channels_to_csv(channels: list[dict[str, str]], config: OpenGD77Config) -> str:
    header = CHANNELS_CSV_HEADER + (CHANNELS_CSV_GPS_COLUMNS if config.include_gps_columns else [])
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=header, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(channels)
    return output.getvalue()


def build_zone_rows(zones: list[GeneratedZone]) -> list[dict[str, str]]:
    """Build Zones.csv rows from codeplug.zones (see Codeplug.generate_zones); each zone
    is already sized to at most 80 members by generate_zones(), matching this format's
    "Channel 1".."Channel 80" columns, but sliced defensively just in case."""
    rows = []
    for zone in zones:
        row = {"Zone Name": zone.name}
        for index, channel in enumerate(zone.channels[:80], start=1):
            row[f"Channel {index}"] = channel.name
        rows.append(row)
    return rows


def _zones_to_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=ZONES_CSV_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()
