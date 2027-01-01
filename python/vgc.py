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
max_channels is derived (6 x 31), not a separate figure. channel_name_max_length (10) and
the 10-character zone names are the radio's own record fields (verified over Bluetooth, see
benshi_protocol.py).

Besides the CSV set, every build also writes RADIO_IMAGE_FILENAME: the complete radio
memory as vgc_bluetooth.py writes it over Bluetooth - the CSVs lack the channel bandwidth and
the receive tone, so they cannot be the transfer source. The image always has all 6 zones x
32 slots, fixed by the owner: slots 1-31 hold the zone's channels and unused slots are
cleared; slot 32 of EVERY zone, also of an otherwise unused trailing zone, is actively
written as the APRS channel (the band plan's 2m APRS frequency, FM narrow, muted) so the radio's APRS
function always finds it.
"""

from __future__ import annotations

import copy
import json
import re
import warnings
from dataclasses import asdict, dataclass, replace

import benshi_protocol
import cpsprogrammer
from codeplug import (
    aprs_path_hops,
    is_swl_callsign,
    DEFAULT_NAME_CHARS,
    Codeplug,
    GeneratedChannel,
    compact_zones,
    default_channel_name,
    is_synthetic_aprs_channel,
    normalize_device_modes,
    sanitize_channel_name,
)
from repeaters import Repeater, plain_text
from tx_power import PowerLevel, channel_power_level

RADIO_IMAGE_FILENAME = "vgc-radio-image.json"
RADIO_IMAGE_FORMAT = "cpgen-benshi-radio-image"
RADIO_IMAGE_VERSION = 3  # 2 added the "aprs" block, 3 "keys"; older ones are still read (no change there)


class VgcError(RuntimeError):
    """Raised for invalid VGC configuration, such as an unknown radio model."""


@dataclass(frozen=True)
class VgcModel:
    """One supported VGC radio and its capacity - see the module docstring for sources."""

    name: str
    max_zones: int = 6
    max_channels_per_zone: int = 31
    # Roaming zones as objects of their own (RoamingZone.CSV), separate from normal zones.
    # VGC (FM-only): no roaming at all.
    separate_roaming_zones: bool = False
    channel_name_max_length: int = benshi_protocol.NAME_BYTES
    zone_name_max_length: int = benshi_protocol.REGION_NAME_BYTES
    # Slots per zone in the radio itself; the last one is the fixed APRS slot.
    slots_per_zone: int = 32
    channel_name_allowed_chars: str = DEFAULT_NAME_CHARS
    modes: frozenset[str] = frozenset({"FM"})
    # Channel transmit power levels, lowest first. The manual gives 5 W for the transmitter,
    # dealers 7 W; for the lower levels no source was found.
    power_levels: tuple[PowerLevel, ...] = (PowerLevel("Low"), PowerLevel("Medium"), PowerLevel("High", 5, 5, 7, 7))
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
    # Owner: no own CALL/APRS zone while geo/DOK/Distrikt zones exist - those already hold
    # the calling channels, APRS is slot 32 of every zone; saves one of only 6 zones.
    call_aprs_zone: bool = False
    # Owner: small zones - repeaters and calling/OV channels of a geo/OV/Distrikt zone go to
    # two separate zones by default (codeplug.resolve_zone_content()).
    zone_content_default: str = "separate"
    # Owner: names without the type marker in front, OV/calling channels on 2m ending in
    # the frequency's last three digits, split zones ending in R/S (codeplug.compact_zones(),
    # codeplug._simplex_channel_name()).
    compact_names: bool = True
    # Whether cpgen can write the codeplug straight to the radio over Bluetooth (see
    # vgc_bluetooth.py) - gates the GUI's transfer block in the codeplug view.
    bluetooth_programming: bool = True

    # The standard key assignment (RadioFoundryModel.default_keys, DECISIONS #712): (name, short
    # press, long press) per button in the radio's own order, benshi_protocol.KEY_EFFECTS.
    default_keys: tuple[tuple[str, str, str], ...] = (("P1", "ab", "dual_watch"), ("P2", "vfo", "t_call"))

    def __post_init__(self) -> None:
        normalize_device_modes(self)

    @property
    def max_channels(self) -> int:
        return self.max_zones * self.max_channels_per_zone


VGC_MODELS = {model.name: model for model in [VgcModel("VR-N76")]}


@dataclass
class VgcConfig:
    """Configuration for one VGC codeplug build. aprs_digipeater_path/aprs_comment come from
    the shared "generic:" block every backend config receives; only the Bluetooth transfer
    uses them (radio_aprs()) - the CPSProgrammer CSVs have no APRS fields."""

    model: str
    callsign: str = ""
    device_id: str = ""
    aprs_digipeater_path: str = "WIDE1-1WIDE2-1"
    aprs_comment: str = ""
    # False: the transfer leaves the radio's key assignment alone.
    default_keys: bool = True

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


def _flags_template(level: str) -> benshi_protocol.BenshiChannel:
    """Flags every cpgen-written channel shares: the power `level` (VgcModel.power_levels) and the `sign` bit the radio
    itself sets on every channel it stores (seen on all real channels read back)."""
    # Neither power flag set is low power (HTCommander's docs/blogs/channel-share-string.md).
    return replace(benshi_protocol.empty_channel(0), tx_at_max_power=level == "High",
                   tx_at_med_power=level == "Medium", sign=True)


def _sub_audio(tone: float | None, channel_name: str) -> int:
    try:
        return benshi_protocol.ctcss_raw(tone)
    except ValueError:
        warnings.warn(f"{channel_name}: CTCSS {tone} Hz is not a valid tone - channel written without tone")
        return 0


def radio_channel(generated: GeneratedChannel, slot: int, level: str) -> benshi_protocol.BenshiChannel:
    """One generated channel as a radio record. Repeater.ctcss_uplink is the tone the radio
    sends, ctcss_downlink the one it listens for."""
    repeater = generated.repeater
    return replace(
        _flags_template(level),
        channel_id=slot,
        rx_freq_hz=round(repeater.rx_frequency * 1_000_000),
        tx_freq_hz=round(repeater.tx_frequency * 1_000_000),
        tx_sub_audio=_sub_audio(repeater.ctcss_uplink, generated.name),
        rx_sub_audio=_sub_audio(repeater.ctcss_downlink, generated.name),
        bandwidth_wide=generated.wide_band,
        tx_disable=generated.listen_only,
        name=generated.name,
    )


def aprs_channel(slot: int, frequency_mhz: float, level: str) -> benshi_protocol.BenshiChannel:
    """The fixed slot-32 APRS channel at the band plan's 2m APRS frequency, FM narrow - same
    flags as the radio's own factory APRS slot (emphasis bypass for AFSK, `sign`),
    plus `mute` (owner): the speaker stays silent instead of playing the data bursts."""
    hz = round(frequency_mhz * 1_000_000)
    return replace(
        _flags_template(level), channel_id=slot, rx_freq_hz=hz, tx_freq_hz=hz,
        bandwidth_wide=False, pre_de_emph_bypass=True, mute=True, name="APRS",
    )


def radio_aprs(codeplug: Codeplug, config: VgcConfig, model: VgcModel) -> benshi_protocol.AprsSettings | None:
    """The APRS settings the transfer writes, or None for an SWL profile (no transmitter:
    the radio's APRS settings stay). A value the radio cannot take is left out (None = keep
    the radio's own) with a warning, never sent mangled. An empty comment keeps the radio's."""
    if is_swl_callsign(codeplug.callsign):
        return None
    callsign: str | None = codeplug.callsign.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{1,%d}" % benshi_protocol.APRS_CALLSIGN_MAX, callsign or ""):
        warnings.warn(f"APRS callsign {codeplug.callsign!r} not sent to the radio: 1-6 letters/digits only")
        callsign = None
    ssid_text = str(codeplug.aprs_ssid).strip()
    ssid = int(ssid_text) if ssid_text.isdigit() and int(ssid_text) <= 15 else None
    if ssid is None:
        warnings.warn(f"APRS SSID {codeplug.aprs_ssid!r} not sent to the radio: 0-15 only")
        ssid = None
    symbol: str | None = f"{codeplug.aprs_symbol_table}{codeplug.aprs_symbol_code}"
    if not re.fullmatch(r"[!-~]{2}", symbol or ""):
        warnings.warn(f"APRS symbol {symbol!r} not sent to the radio: table and code, one character each")
        symbol = None
    comment = plain_text(config.aprs_comment).strip()
    if len(comment.encode("ascii", "replace")) > benshi_protocol.APRS_COMMENT_MAX:
        warnings.warn(f"APRS comment cut to the radio's {benshi_protocol.APRS_COMMENT_MAX} characters: {comment!r}")
        comment = comment[: benshi_protocol.APRS_COMMENT_MAX].rstrip()
    try:
        path: str | None = ",".join(aprs_path_hops(config.aprs_digipeater_path))
    except ValueError as exc:
        warnings.warn(f"APRS path not sent to the radio: {exc}")
        path = None
    return benshi_protocol.AprsSettings(
        callsign=callsign, ssid=ssid, symbol=symbol, comment=comment or None, path=path,
        channel_slot=model.slots_per_zone - 1, packet_format_aprs=True,
    )


def radio_keys(model: VgcModel) -> list[tuple[int, int, int]]:
    """model.default_keys as benshi_protocol.apply_keys() takes them."""
    return [
        (button, press, benshi_protocol.KEY_EFFECTS[function])
        for button, (_, short, long) in enumerate(model.default_keys)
        for press, function in ((benshi_protocol.KEY_SHORT, short), (benshi_protocol.KEY_LONG, long))
    ]


def build_radio_image(
    codeplug: Codeplug, model: VgcModel, aprs: benshi_protocol.AprsSettings | None = None,
    default_keys: bool = False,
) -> dict:
    """The full radio memory (see the module docstring). Zone/channel limits are enforced
    by cpgen._check_device_limits() before this runs; the checks here only guard the image
    itself, so a limit bug can never shift a channel into the APRS slot."""
    aprs_slot = model.slots_per_zone - 1
    try:
        aprs_mhz = codeplug.resolved_bandplan.aprs_2m_mhz()
    except ValueError as exc:
        raise VgcError(str(exc)) from exc
    zones = []
    for index in range(model.max_zones):
        zone = codeplug.zones[index] if index < len(codeplug.zones) else None
        channels = [] if zone is None else [c for c in zone.channels if not is_synthetic_aprs_channel(c)]
        if len(channels) > aprs_slot:
            raise VgcError(f"Zone {zone.name if zone else index}: {len(channels)} channels, the radio has {aprs_slot}")
        records = [radio_channel(c, slot, channel_power_level(codeplug, model, c)) for slot, c in enumerate(channels)]
        records += [benshi_protocol.empty_channel(slot) for slot in range(len(records), aprs_slot)]
        records.append(aprs_channel(aprs_slot, aprs_mhz, channel_power_level(codeplug, model)))
        zones.append({
            "name": sanitize_channel_name(
                zone.name if zone else "", model.channel_name_allowed_chars, model.zone_name_max_length, keep_ends=True
            ).rstrip(),
            "channels": [asdict(record) for record in records],
        })
    return {
        "format": RADIO_IMAGE_FORMAT, "version": RADIO_IMAGE_VERSION, "model": model.name, "zones": zones,
        "aprs": None if aprs is None else asdict(aprs),
        "keys": radio_keys(model) if default_keys else [],
    }


@dataclass(frozen=True)
class RadioImage:
    model: str
    zones: list[tuple[str, list[benshi_protocol.BenshiChannel]]]
    aprs: benshi_protocol.AprsSettings | None  # None: leave the radio's APRS settings
    keys: list[tuple[int, int, int]]  # benshi_protocol.apply_keys(); empty: leave the radio's


def load_radio_image(data: bytes) -> RadioImage:
    """RADIO_IMAGE_FILENAME's bytes; a version-1 image (before APRS) changes no APRS setting."""
    image = json.loads(data)
    if image.get("format") != RADIO_IMAGE_FORMAT or image.get("version") not in (1, 2, RADIO_IMAGE_VERSION):
        raise VgcError("Not a cpgen radio image of a supported version - generate the codeplug again")
    aprs = image.get("aprs")
    return RadioImage(
        image["model"],
        [
            (zone["name"], [benshi_protocol.BenshiChannel(**record) for record in zone["channels"]])
            for zone in image["zones"]
        ],
        None if aprs is None else benshi_protocol.AprsSettings(**aprs),
        [(int(button), int(press), int(effect)) for button, press, effect in image.get("keys") or []],
    )


class Vgc:
    """Fills in a Codeplug for one VGC radio via cpsprogrammer.py's generic renderer."""

    def __init__(self, config: VgcConfig):
        self.config = config

    def build_codeplug(self, codeplug: Codeplug) -> Codeplug:
        model = self.config.resolved_model()
        self.config.resolved_device_id()
        # The radio's files get the compact zone names; codeplug.zones keeps its markers.
        device_view = copy.copy(codeplug)
        if model.compact_names:
            device_view.zones = compact_zones(codeplug.zones, model)
        codeplug.files = cpsprogrammer.build_files(
            device_view,
            model,
            max_zone_channels=model.max_channels_per_zone,
            # No scan lists/roaming on this radio: zones never carry scan_list/roaming flags
            # for VGC, so these only size the (empty) list files' fixed column count.
            max_scan_list_channels=model.max_channels_per_zone,
            max_roaming_zone_channels=model.max_channels_per_zone,
            prefix="",
            exclude_aprs_channels=True,
        )
        if model.bluetooth_programming:
            codeplug.files[RADIO_IMAGE_FILENAME] = json.dumps(
                build_radio_image(device_view, model, radio_aprs(codeplug, self.config, model),
                                  self.config.default_keys),
                indent=1, ensure_ascii=False,
            ).encode("utf-8")
        codeplug.device_type = model.name
        return codeplug
