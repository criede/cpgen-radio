"""Builds a VGC codeplug (VR-N76). Like hytera.py, this manufacturer has no native cpgen
format of its own: its only output is CPSProgrammer's generic CSV set (see cpsprogrammer.py),
written unprefixed at the top level of the codeplug's output directory.

The VR-N76 is an analog-FM-only radio (modes={"FM"}), so every DMR/C4FM/D-Star repeater is
dropped by codeplug._build_channels() before it becomes a channel; contacts, RX groups and
roaming stay empty, and there is no scan-list concept (no max_scan_list_channels, so
cpgen._check_device_limits()'s getattr-gated scan-list checks no-op).

Capacity, given by the project owner, not independently verified against a spec sheet:
6 zones with 31 usable channels each. The radio has 32 slots per zone, but slot 32 is always
the radio's own fixed APRS channel and cannot be used - hence 31, and hence the synthetic
"APRS 2M"/"APRS 70CM" channels are excluded too (exclude_aprs_channels=True): the radio
already has its APRS channel, a generated copy would only waste one of 31 slots.
max_channels is derived (6 x 31), not a separate figure. channel_name_max_length (16) is the
shared default, NOT verified for this radio - flag for correction if the real field is shorter.
"""

from __future__ import annotations

from dataclasses import dataclass

import cpsprogrammer
from codeplug import (
    DEFAULT_NAME_CHARS,
    Codeplug,
    default_channel_name,
    normalize_device_modes,
)
from repeaters import Repeater


class VgcError(RuntimeError):
    """Raised for invalid VGC configuration, such as an unknown radio model."""


@dataclass(frozen=True)
class VgcModel:
    """One supported VGC radio and its capacity - see the module docstring for sources."""

    name: str
    max_zones: int = 6
    max_channels_per_zone: int = 31
    channel_name_max_length: int = 16
    channel_name_allowed_chars: str = DEFAULT_NAME_CHARS
    modes: frozenset[str] = frozenset({"FM"})
    bands: tuple[str, ...] = ("2m", "70cm")
    # Whether the radio can send/receive analog (AFSK) APRS at all - gates the synthetic
    # "APRS 2M"/"APRS 70CM" channels and the GUI's analog-APRS SSID/symbol fields.
    analog_aprs: bool = True
    # Whether the radio can send APRS position reports over DMR (to an APRS talkgroup/
    # destination ID) - gates the GUI's per-codeplug "APRS-Talkgroups" section.
    dmr_aprs: bool = False
    # VR-N76: only 6 x 31 channels - country zones alone would fill the radio (owner).
    # Whether automatic alphabetical country/prefix ("#") zones may be generated at all.
    # The configured "countries:" are still fetched either way - geo/DOK/hotspot zones need
    # that repeater data - only the country zones themselves are suppressed.
    country_zones: bool = False

    def __post_init__(self) -> None:
        normalize_device_modes(self)

    @property
    def max_channels(self) -> int:
        return self.max_zones * self.max_channels_per_zone


VGC_MODELS = {model.name: model for model in [VgcModel("VR-N76")]}


@dataclass
class VgcConfig:
    """Configuration for one VGC codeplug build. aprs_digipeater_path/aprs_comment only let
    this accept the shared "generic:" block every backend config receives (see HyteraConfig's
    own docstring) - unused here."""

    model: str
    callsign: str = ""
    device_id: str = ""
    aprs_digipeater_path: str = "WIDE1-1WIDE2-1"
    aprs_comment: str = ""

    def resolved_model(self) -> VgcModel:
        model = VGC_MODELS.get(self.model)
        if model is None:
            available = ", ".join(sorted(VGC_MODELS))
            raise VgcError(f"Unknown VGC model {self.model!r}. Supported models: {available}")
        return model

    def resolved_callsign(self) -> str:
        return self.callsign

    def resolved_device_id(self) -> str:
        if not self.device_id:
            raise VgcError("This codeplug has no 'device_id'. Set one per codeplug entry, e.g. 'HT1'.")
        return self.device_id


def channel_name(repeater: Repeater, mode: str, network: str | None, model: VgcModel) -> str:
    return default_channel_name(repeater, mode, network, model)


class Vgc:
    """Fills in a Codeplug for one VGC radio via cpsprogrammer.py's generic renderer."""

    def __init__(self, config: VgcConfig):
        self.config = config

    def build_codeplug(self, codeplug: Codeplug) -> Codeplug:
        model = self.config.resolved_model()
        self.config.resolved_device_id()
        codeplug.files = cpsprogrammer.build_files(
            codeplug,
            max_zone_channels=model.max_channels_per_zone,
            # No scan lists/roaming on this radio: zones never carry scan_list/roaming flags
            # for VGC, so these only size the (empty) list files' fixed column count.
            max_scan_list_channels=model.max_channels_per_zone,
            max_roaming_zone_channels=model.max_channels_per_zone,
            prefix="",
            exclude_aprs_channels=True,
        )
        codeplug.device_type = model.name
        return codeplug
