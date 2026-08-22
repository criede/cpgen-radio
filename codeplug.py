"""Generic Codeplug: one operator's programmed radio, with the zone/channel generation
shared by every device-specific builder (e.g. anytone.Anytone, opengd77.OpenGD77).

Codeplug.generate_zones() turns a Repeater list into codeplug.channels/codeplug.zones:
one channel per (repeater, mode) pair, or one per (repeater, mode, network) if the
repeater belongs to one or more networks for that mode (see repeaters.NETWORK_MODES).
Each channel is named via the manufacturer module's own `channel_name()` function (see
anytone.py/opengd77.py) so names respect that device's character set and length limit.
Zones default to one group per country, split further
within a country into same/similar-callsign-prefix chunks sized to the device's
max_channels_per_zone; "split_zones_by" optionally splits each country further by mode or
network before that chunking. A device-specific builder then reads codeplug.channels/
codeplug.zones instead of the raw Repeater list to produce its own output files.
"""

from __future__ import annotations

import io
import re
import warnings
import zipfile
from dataclasses import dataclass, field
from typing import Any

from repeaters import NETWORK_MODES, Repeater

# A conservative default character set for channel/zone names on these 16-character-LCD
# DMR handhelds. Neither AnyTone's nor OpenGD77's docs specify their firmware's exact
# character set, so this sticks to what's safe to display and round-trip through a CSV
# import on either radio family, rather than claiming a verified vendor-specific set.
DEFAULT_NAME_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -/_."

_CALLSIGN_PREFIX_RE = re.compile(r"^[A-Z]+[0-9]?")
_BAND_UNIT_RE = re.compile(r"(cm|m)$")


class CodeplugError(RuntimeError):
    """Raised for invalid zone-generation input, such as an unsupported manufacturer."""


def sanitize_channel_name(name: str, allowed_chars: str, max_length: int) -> str:
    """Uppercase `name`, drop any character not in `allowed_chars`, and truncate to `max_length`."""
    cleaned = "".join(char for char in name.upper() if char in allowed_chars)
    return cleaned[:max_length]


def band_digits(band: str) -> str:
    """Strip the trailing unit from a repeaters.BANDS label, e.g. "70cm" -> "70", "2m" -> "2"."""
    return _BAND_UNIT_RE.sub("", band)


@dataclass
class GeneratedChannel:
    """One generated channel: a repeater/mode pair (and, if the repeater belongs to a
    network for that mode, the specific network) with its manufacturer-specific name."""

    name: str
    repeater: Repeater
    mode: str
    network: str | None = None


@dataclass
class GeneratedZone:
    """A named group of channels, sized to fit within one device zone."""

    name: str
    channels: list[GeneratedChannel]


@dataclass
class Codeplug:
    """Named output files for one callsign/device combination, ready to zip and hand to the radio's CPS."""

    callsign: str  # the operator using this radio - not necessarily cpgen's own API-auth callsign
    device_id: str  # distinguishes this codeplug from others the same callsign owns, e.g. "HT1", "Mobile"
    manufacturer: str = "Anytone"  # selects which builder class (e.g. anytone.Anytone) generates this codeplug
    device_type: str = ""  # concrete model, e.g. "AT-D890UV"; filled in once the device-specific builder runs
    aprs_ssid: str = "0"
    aprs_symbol_table: str = "/"
    aprs_symbol_code: str = "["
    aprs_talkgroups: dict[str, int] = field(default_factory=dict)  # network name -> DMR APRS/GPS talkgroup id
    # Zone-generation filter/grouping options (countries/bands/modes/networks/split_zones_by -
    # see generate_zones()), resolved from the global "zones:" config block merged with this
    # codeplug's own "zones:" override.
    zone_filters: dict[str, Any] = field(default_factory=dict)
    channels: list[GeneratedChannel] = field(default_factory=list)  # populated by generate_zones()
    zones: list[GeneratedZone] = field(default_factory=list)  # populated by generate_zones()
    files: dict[str, bytes] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.callsign}-{self.device_id}"

    def generate_zones(
        self,
        model,
        repeaters: list[Repeater],
        countries: list[str] | None = None,
        bands: list[str] | None = None,
        modes: list[str] | None = None,
        networks: list[str] | None = None,
        split_zones_by: str | None = None,  # None, "mode" or "network"
    ) -> "Codeplug":
        """Filter `repeaters`, build one channel per (repeater, mode) pair named per this
        codeplug's manufacturer, group them into zones, and store the result on
        self.channels/self.zones. `model` is the manufacturer's resolved model object (e.g.
        from AnytoneConfig.resolved_model()/OpenGD77Config.resolved_model()), which carries
        the capacity limits (max_channels, max_zones, max_channels_per_zone), naming limits
        (channel_name_max_length, channel_name_allowed_chars) and supported modes (model.modes)
        enforced here - a mode the device doesn't support is never generated, regardless of
        the `modes` filter below. Warns (does not raise) if the capacity limits end up exceeded.
        """
        name_builder = _channel_name_builder(self.manufacturer)
        if name_builder is None:
            raise CodeplugError(
                f"No channel-naming support for manufacturer {self.manufacturer!r}. "
                f"Supported: {', '.join(sorted(_MANUFACTURER_MODULES))}"
            )

        filtered = _filter_repeaters(repeaters, countries, bands, modes, networks)
        channels = _build_channels(filtered, modes, name_builder, model)
        zones = _build_zones(channels, split_zones_by, model)
        _check_limits(model, channels, zones)

        self.channels = channels
        self.zones = zones
        return self

    def to_zip_bytes(self) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for filename, content in self.files.items():
                zip_file.writestr(filename, content)
        return buffer.getvalue()


# Maps Codeplug.manufacturer to the module providing its channel_name(repeater, mode, model)
# function. Imported lazily (inside _channel_name_builder) since anytone.py/opengd77.py both
# import from this module - importing them here at module load time would be circular.
_MANUFACTURER_MODULES = {"Anytone": "anytone", "OpenGD77": "opengd77"}


def _channel_name_builder(manufacturer: str):
    module_name = _MANUFACTURER_MODULES.get(manufacturer)
    if module_name is None:
        return None
    import importlib

    return importlib.import_module(module_name).channel_name


def _filter_repeaters(
    repeaters: list[Repeater],
    countries: list[str] | None,
    bands: list[str] | None,
    modes: list[str] | None,
    networks: list[str] | None,
) -> list[Repeater]:
    result = []
    for repeater in repeaters:
        if countries and repeater.country not in countries:
            continue
        if bands and repeater.band not in bands:
            continue
        if modes and not (repeater.modes & set(modes)):
            continue
        if networks and not (repeater.networks & set(networks)):
            continue
        result.append(repeater)
    return result


def _build_channels(
    repeaters: list[Repeater], modes_filter: list[str] | None, name_builder, model
) -> list[GeneratedChannel]:
    """One channel per (repeater, mode); if the repeater is part of one or more networks
    for that mode (per repeaters.NETWORK_MODES), one channel per such network instead of
    a single mode-only channel - so a repeater on several networks gets several channels.
    A mode is only used if both the caller's own filter (if any) and the device itself
    (model.modes) support it - the device is a hard limit even with no filter configured,
    since generating e.g. a C4FM channel for an FM/DMR-only radio is never useful."""
    device_modes = set(model.modes)
    allowed_modes = (set(modes_filter) & device_modes) if modes_filter else device_modes
    channels = []
    for repeater in repeaters:
        for mode in sorted(repeater.modes):
            if mode not in allowed_modes:
                continue
            mode_networks = sorted(n for n in repeater.networks if NETWORK_MODES.get(n) == mode)
            if mode_networks:
                for network in mode_networks:
                    name = name_builder(repeater, mode, network, model)
                    channels.append(GeneratedChannel(name=name, repeater=repeater, mode=mode, network=network))
            else:
                name = name_builder(repeater, mode, None, model)
                channels.append(GeneratedChannel(name=name, repeater=repeater, mode=mode))
    return channels


def _build_zones(channels: list[GeneratedChannel], split_zones_by: str | None, model) -> list[GeneratedZone]:
    zones: list[GeneratedZone] = []
    for country, country_channels in _group_by_country(channels).items():
        for group_key, group_channels in _group_for_split(country_channels, split_zones_by).items():
            zones.extend(_pack_zone_group(country, group_key, group_channels, model))
    _dedupe_zone_names(zones, model)
    return zones


def _check_limits(model, channels: list[GeneratedChannel], zones: list[GeneratedZone]) -> None:
    if len(channels) > model.max_channels:
        warnings.warn(f"{model.name} supports at most {model.max_channels} channels; {len(channels)} were generated.")
    if len(zones) > model.max_zones:
        warnings.warn(f"{model.name} supports at most {model.max_zones} zones; {len(zones)} were generated.")
    for zone in zones:
        if len(zone.channels) > model.max_channels_per_zone:
            warnings.warn(
                f"Zone {zone.name!r} has {len(zone.channels)} channels, exceeding {model.name}'s "
                f"limit of {model.max_channels_per_zone} per zone."
            )


def _group_by_country(channels: list[GeneratedChannel]) -> dict[str, list[GeneratedChannel]]:
    buckets: dict[str, list[GeneratedChannel]] = {}
    for channel in channels:
        buckets.setdefault(channel.repeater.country or "Unknown", []).append(channel)
    return dict(sorted(buckets.items()))


def _group_for_split(
    channels: list[GeneratedChannel], split_zones_by: str | None
) -> dict[str, list[GeneratedChannel]]:
    if split_zones_by is None:
        return {"": channels}
    if split_zones_by == "mode":
        buckets: dict[str, list[GeneratedChannel]] = {}
        for channel in channels:
            buckets.setdefault(channel.mode, []).append(channel)
        return dict(sorted(buckets.items()))
    if split_zones_by == "network":
        buckets = {}
        for channel in channels:
            buckets.setdefault(channel.network or "Unknown", []).append(channel)
        return dict(sorted(buckets.items()))
    raise CodeplugError(f"Unknown split_zones_by {split_zones_by!r}. Use None, 'mode' or 'network'.")


def _callsign_prefix(callsign: str) -> str:
    match = _CALLSIGN_PREFIX_RE.match(callsign or "")
    return match.group(0) if match else ""


def _pack_zone_group(country: str, group_key: str, channels: list[GeneratedChannel], model) -> list[GeneratedZone]:
    """Sort by callsign prefix so each fixed-size chunk ends up with common/similar prefixes."""
    ordered = sorted(channels, key=lambda c: (_callsign_prefix(c.repeater.callsign), c.repeater.callsign))
    chunk_size = max(1, model.max_channels_per_zone)
    zones = []
    for start in range(0, len(ordered), chunk_size):
        chunk = ordered[start : start + chunk_size]
        zones.append(GeneratedZone(name=_zone_name(country, group_key, chunk, model), channels=chunk))
    return zones


def _dedupe_zone_names(zones: list[GeneratedZone], model) -> None:
    """Truncation to the device's name length can make distinct zones collide - append a
    disambiguating suffix ("-2", "-3", ...) to every repeat of a name after the first."""
    seen: dict[str, int] = {}
    for zone in zones:
        seen[zone.name] = seen.get(zone.name, 0) + 1
        occurrence = seen[zone.name]
        if occurrence > 1:
            suffix = f"-{occurrence}"
            zone.name = zone.name[: max(0, model.channel_name_max_length - len(suffix))] + suffix


def _zone_name(country: str, group_key: str, chunk: list[GeneratedChannel], model) -> str:
    first_prefix = _callsign_prefix(chunk[0].repeater.callsign)
    last_prefix = _callsign_prefix(chunk[-1].repeater.callsign)
    prefix_range = first_prefix if first_prefix == last_prefix else f"{first_prefix}-{last_prefix}"
    name = " ".join(part for part in (country, group_key, prefix_range) if part)
    # Zone names share the channel-name length/character limits - the docs give no separate figure.
    return sanitize_channel_name(name, model.channel_name_allowed_chars, model.channel_name_max_length)
