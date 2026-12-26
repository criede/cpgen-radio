"""Manually-defined channels ("manual_channels:" in cpgen-config.yaml) - repeaters or
simplex frequencies with no entry in BrandMeister/repeaterbook.com/repeatermap.de at all
(a private link, a club's own simplex frequency, a not-yet-listed new repeater, ...),
added to the same country repeater pool cpgen.py builds codeplugs from. Once turned into a
repeaters.Repeater (see ManualChannelSpec.to_repeater()), a manual channel is
indistinguishable from one fetched live - it goes through the exact same band/mode/network
filtering, country/prefix zone grouping and geo-zone matching as everything else, via
repeaters.build_country_repeaters()'s own manual_channels_config parameter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# The modes a manual channel can have (the GUI's mode choice too).
MANUAL_CHANNEL_MODES = ("FM", "DMR", "C4FM")


class ManualChannelError(RuntimeError):
    """Raised when a "manual_channels:" entry is missing a required field or has an
    invalid value - surfaced as a clear per-entry message rather than an obscure
    downstream TypeError/KeyError once repeaters.py tries to use it."""


@dataclass
class ManualChannelSpec:
    """One manually-defined channel. rx_frequency/tx_frequency are from the operator's own
    radio's perspective (rx = what it receives, i.e. the repeater's output) - same
    convention as repeaters.Repeater itself; a simplex channel simply has the same value
    for both. "mode" is "FM" (analog), "DMR" or "C4FM" (digital; C4FM only gives a channel on a
    radio with C4FM, e.g. RadioFoundry, owner request) - color_code only makes sense for
    the latter, ctcss_uplink/ctcss_downlink only for the former, but neither is enforced
    here (an unused field is just ignored downstream, same tolerance codeplug.py already
    has for a repeater missing an optional attribute)."""

    callsign: str
    country: str
    rx_frequency: float
    tx_frequency: float
    mode: str = "FM"
    network: str = ""
    color_code: int | None = None
    ctcss_uplink: float | None = None
    ctcss_downlink: float | None = None
    # True for a 25kHz-wide analog channel, False (default) for the project's normal
    # 12.5kHz - same meaning as repeaters.Repeater.wide_band/codeplug.GeneratedChannel.wide_band,
    # which this feeds via to_repeater(). Ignored for DMR (not enforced here, same tolerance
    # as color_code/ctcss_uplink/ctcss_downlink above).
    wide_band: bool = False
    city: str = ""
    state: str = ""
    latitude: float | None = None
    longitude: float | None = None
    notes: str = ""
    # Owner: "eine eigenschaft, die aus dem kanal einen call-frequenz macht" - placed like the
    # band plan's calling channels (every geo/DOK/Distrikt zone with calls, the CALL/APRS
    # zone, never cut), not by its location; such a channel is no repeater of the country
    # pool (ManualChannels.get_country() leaves it out) - DECISIONS #643.
    call_frequency: bool = False
    # Zones this channel always belongs to, whatever its location: "geo:<name>",
    # "dok:<DOK>", "distrikt:<name>" (ZONE_REF_KINDS). cpgen.build_codeplug_channels() adds
    # it to their extra members; a zone cut never removes it there.
    zones: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ManualChannelSpec":
        callsign = str(data.get("callsign") or "").strip()
        country = str(data.get("country") or "").strip()
        if not callsign:
            raise ManualChannelError("manual_channels: entry is missing required field 'callsign'.")
        if not country:
            raise ManualChannelError(f"manual_channels: {callsign!r} is missing required field 'country'.")
        try:
            rx_frequency = float(data["rx_frequency"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ManualChannelError(
                f"manual_channels: {callsign!r} needs a numeric 'rx_frequency' (MHz)."
            ) from exc
        tx_frequency = data.get("tx_frequency", rx_frequency)
        try:
            tx_frequency = float(tx_frequency)
        except (TypeError, ValueError) as exc:
            raise ManualChannelError(
                f"manual_channels: {callsign!r} has a non-numeric 'tx_frequency' (MHz)."
            ) from exc
        mode = str(data.get("mode") or "FM").strip().upper()
        if mode not in MANUAL_CHANNEL_MODES:
            raise ManualChannelError(
                f"manual_channels: {callsign!r} has mode {mode!r} - must be one of "
                f"{', '.join(MANUAL_CHANNEL_MODES)}."
            )

        def _optional_float(key: str) -> float | None:
            value = data.get(key)
            return float(value) if value is not None else None

        return cls(
            callsign=callsign,
            country=country,
            rx_frequency=rx_frequency,
            tx_frequency=tx_frequency,
            mode=mode,
            network=str(data.get("network") or "").strip(),
            color_code=int(data["color_code"]) if data.get("color_code") is not None else None,
            ctcss_uplink=_optional_float("ctcss_uplink"),
            ctcss_downlink=_optional_float("ctcss_downlink"),
            wide_band=bool(data.get("wide_band", False)),
            city=str(data.get("city") or ""),
            state=str(data.get("state") or ""),
            latitude=_optional_float("latitude"),
            longitude=_optional_float("longitude"),
            notes=str(data.get("notes") or ""),
            call_frequency=bool(data.get("call_frequency", False)),
            zones=[str(ref).strip() for ref in (data.get("zones") or []) if str(ref).strip()],
        )

    def to_repeater(self):
        import repeaters as repeaters_module

        lat, lon = repeaters_module._plausible_coordinates(self.latitude, self.longitude)
        return repeaters_module.Repeater(
            callsign=repeaters_module._clean_callsign(self.callsign),
            rx_frequency=self.rx_frequency,
            tx_frequency=self.tx_frequency,
            band=repeaters_module._band_for(self.rx_frequency),
            modes={self.mode},
            networks={self.network} if self.network else set(),
            city=self.city,
            state=self.state,
            country=self.country,
            latitude=lat,
            longitude=lon,
            grid_square=repeaters_module._maidenhead(lat, lon) if lat is not None and lon is not None else "",
            color_code=self.color_code,
            ctcss_uplink=self.ctcss_uplink,
            ctcss_downlink=self.ctcss_downlink,
            notes=self.notes,
            sources={"manual": True},
            wide_band=self.wide_band,
        )


@dataclass
class ManualChannelsConfig:
    """Every "manual_channels:" entry, already parsed and validated - see
    ManualChannelSpec.from_dict()/config.CpgenConfig.manual_channels_config()."""

    channels: list[ManualChannelSpec] = field(default_factory=list)

    @classmethod
    def from_list(cls, entries: list[dict[str, Any]]) -> "ManualChannelsConfig":
        return cls(channels=[ManualChannelSpec.from_dict(entry) for entry in entries])


class ManualChannels:
    """Filters ManualChannelsConfig's own channels by country - matches
    brandmeister.Brandmeister/repeaterbook.RepeaterBook/repeatermapde.RepeaterMap's own
    get_country(country) shape, so repeaters.build_country_repeaters() can treat this as
    just another source, even though (unlike those) nothing here is ever fetched live or
    cached - it's already fully available from the config itself."""

    def __init__(self, config: ManualChannelsConfig | None = None):
        self.config = config or ManualChannelsConfig()

    def get_country(self, country: str):
        import repeaters as repeaters_module

        wanted = repeaters_module.normalize_country(country)
        return [
            spec.to_repeater()
            for spec in self.config.channels
            if repeaters_module.normalize_country(spec.country) == wanted and not spec.call_frequency
        ]


# The zone kinds a manual channel can be pinned to (ManualChannelSpec.zones).
ZONE_REF_KINDS = ("geo", "dok", "distrikt")


def zone_ref(kind: str, key: str) -> str:
    return f"{kind}:{key}"


def parse_zone_ref(ref: str) -> tuple[str, str] | None:
    kind, separator, key = str(ref).partition(":")
    if not separator or kind not in ZONE_REF_KINDS or not key.strip():
        return None
    return kind, key.strip()
