"""Builds a device-appropriate zone/channel layout for one Codeplug from a Repeater list.

Channels are generated one per (repeater, mode) pair, named via the manufacturer module's
own `channel_name()` function (see anytone.py/opengd77.py) so names respect that device's
character set and length limit. Zones default to one group per country, split further
within a country into same/similar-callsign-prefix chunks sized to the device's
max_channels_per_zone; "split_zones_by" optionally splits each country further by mode or
network before that chunking.

This module only computes the (channels, zones) layout - it does not itself write any
codeplug file, and isn't yet wired into cpgen.py's build_codeplug flow.
"""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass

import anytone
import opengd77
from codeplug import Codeplug, sanitize_channel_name
from repeaters import Repeater

# Maps Codeplug.manufacturer to the module-level function that builds one channel's name
# for a (repeater, mode) pair, respecting that manufacturer's naming convention and the
# resolved model's length/character limits.
CHANNEL_NAME_BUILDERS = {
    "Anytone": anytone.channel_name,
    "OpenGD77": opengd77.channel_name,
}

_CALLSIGN_PREFIX_RE = re.compile(r"^[A-Z]+[0-9]?")


class ZoneGeneratorError(RuntimeError):
    """Raised for invalid ZoneGenerator input, such as an unsupported manufacturer."""


@dataclass
class GeneratedChannel:
    """One generated channel: a repeater/mode pair with its manufacturer-specific name."""

    name: str
    repeater: Repeater
    mode: str


@dataclass
class GeneratedZone:
    """A named group of channels, sized to fit within one device zone."""

    name: str
    channels: list[GeneratedChannel]


@dataclass
class ZoneGenerationResult:
    """Output of ZoneGenerator.generate(): every channel used by any zone, plus the zones."""

    channels: list[GeneratedChannel]
    zones: list[GeneratedZone]


class ZoneGenerator:
    """Builds zones and their channels for one Codeplug/device model from a Repeater list."""

    def __init__(self, codeplug: Codeplug, model, repeaters: list[Repeater]):
        """`model` is the manufacturer's resolved model object (e.g. from
        AnytoneConfig.resolved_model()/OpenGD77Config.resolved_model()), which carries the
        capacity limits (max_channels, max_zones, max_channels_per_zone) and naming limits
        (channel_name_max_length, channel_name_allowed_chars) this generator enforces.
        """
        name_builder = CHANNEL_NAME_BUILDERS.get(codeplug.manufacturer)
        if name_builder is None:
            raise ZoneGeneratorError(
                f"No channel-naming support for manufacturer {codeplug.manufacturer!r}. "
                f"Supported: {', '.join(sorted(CHANNEL_NAME_BUILDERS))}"
            )
        self.codeplug = codeplug
        self.model = model
        self.repeaters = repeaters
        self._name_builder = name_builder

    def generate(
        self,
        countries: list[str] | None = None,
        bands: list[str] | None = None,
        modes: list[str] | None = None,
        networks: list[str] | None = None,
        split_zones_by: str | None = None,  # None, "mode" or "network"
    ) -> ZoneGenerationResult:
        """Filter `self.repeaters`, then build one channel per (repeater, mode) pair and
        group them into zones. Warns (does not raise) if the device's max_channels,
        max_zones or max_channels_per_zone limits end up exceeded.
        """
        filtered = _filter_repeaters(self.repeaters, countries, bands, modes, networks)
        channels = self._build_channels(filtered, modes)
        zones = self._build_zones(channels, split_zones_by)
        self._check_limits(channels, zones)
        return ZoneGenerationResult(channels=channels, zones=zones)

    def _build_channels(self, repeaters: list[Repeater], modes_filter: list[str] | None) -> list[GeneratedChannel]:
        allowed_modes = set(modes_filter) if modes_filter else None
        channels = []
        for repeater in repeaters:
            for mode in sorted(repeater.modes):
                if allowed_modes is not None and mode not in allowed_modes:
                    continue
                name = self._name_builder(repeater, mode, self.model)
                channels.append(GeneratedChannel(name=name, repeater=repeater, mode=mode))
        return channels

    def _build_zones(self, channels: list[GeneratedChannel], split_zones_by: str | None) -> list[GeneratedZone]:
        zones: list[GeneratedZone] = []
        for country, country_channels in _group_by_country(channels).items():
            for group_key, group_channels in _group_for_split(country_channels, split_zones_by).items():
                zones.extend(_pack_zone_group(country, group_key, group_channels, self.model))
        _dedupe_zone_names(zones, self.model)
        return zones

    def _check_limits(self, channels: list[GeneratedChannel], zones: list[GeneratedZone]) -> None:
        if len(channels) > self.model.max_channels:
            warnings.warn(
                f"{self.model.name} supports at most {self.model.max_channels} channels; "
                f"{len(channels)} were generated."
            )
        if len(zones) > self.model.max_zones:
            warnings.warn(
                f"{self.model.name} supports at most {self.model.max_zones} zones; {len(zones)} were generated."
            )
        for zone in zones:
            if len(zone.channels) > self.model.max_channels_per_zone:
                warnings.warn(
                    f"Zone {zone.name!r} has {len(zone.channels)} channels, exceeding {self.model.name}'s "
                    f"limit of {self.model.max_channels_per_zone} per zone."
                )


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
            for network in sorted(channel.repeater.networks) or ["Unknown"]:
                buckets.setdefault(network, []).append(channel)
        return dict(sorted(buckets.items()))
    raise ZoneGeneratorError(f"Unknown split_zones_by {split_zones_by!r}. Use None, 'mode' or 'network'.")


def _callsign_prefix(callsign: str) -> str:
    match = _CALLSIGN_PREFIX_RE.match(callsign or "")
    return match.group(0) if match else ""


def _pack_zone_group(
    country: str, group_key: str, channels: list[GeneratedChannel], model
) -> list[GeneratedZone]:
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
