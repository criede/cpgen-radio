"""DF6AX relay map (Germany) - https://www.df6ax.de/data/relais.json, keyless.

One file, two registry sources (repeater_sources.Dl3elSource / Df6axSource):
- `s.afm.ch`: the DL3EL list (the DARC relay list) - real FM channels with output, input
  and tone. Primary data (to_repeaters()).
- `s.bm`/`dmrplus`/`dmr`/`fm`/`el`/`ds`: what DF6AX collects from the network dashboards
  (BrandMeister, DMR+, FM-Funknetz, EchoLink, D-Star). Enrich only
  (to_enrich_repeaters()): networks, online state and the FM-Funknetz tone. Not `el`:
  DF6AX pairs an EchoLink node with a relay by callsign alone, without its frequency, so
  the node of a site's 2 m repeater landed on its 70 cm one (owner, DB0BT 439.900: "macht
  kein EchoLink"; node DB0BT-R). EchoLink comes from echolink.py, which has the node's
  frequency, and from RepeaterBook.

Frequencies are from the REPEATER's view: `tx` is its output (our receive frequency), `rx`
its input. Verified against DB0AA (output 439.200, input 431.600). Tones come as
"74,4Hz".
"""

from __future__ import annotations

import json
from typing import Any

import repeaters
from source_cache import SourceConfig, SourceFetchError, http_get

URL = "https://www.df6ax.de/data/relais.json"
COUNTRY = "Germany"


def download(config: SourceConfig) -> dict[str, Any]:
    raw = http_get(URL, config.user_agent(), config.request_timeout, "DF6AX")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SourceFetchError(f"DF6AX: {URL} returns no JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("relais"), list):
        raise SourceFetchError(f"DF6AX: {URL} has no \"relais\" field - format changed?")
    return data


def _repeater(relay: dict[str, Any], rx: float, tx: float, source_key: str) -> repeaters.Repeater:
    lat, lon = repeaters._plausible_coordinates(
        repeaters._to_float(relay.get("lat")), repeaters._to_float(relay.get("lon")),
    )
    return repeaters.Repeater(
        callsign=repeaters._clean_callsign(relay.get("call")),
        rx_frequency=rx,
        tx_frequency=tx,
        band=repeaters._band_for(rx),
        city=str(relay.get("qth") or "").title(),
        country=COUNTRY,
        latitude=lat,
        longitude=lon,
        grid_square=repeaters.normalize_locator(relay.get("loc")),
        sources={source_key: relay.get("call")},
    )


def to_repeaters(data: dict[str, Any]) -> list[repeaters.Repeater]:
    """The DL3EL channels (`s.afm.ch`), one Repeater per channel."""
    result = []
    skip = repeaters.MalformedRecords("df6ax")
    for relay in data.get("relais") or []:
        with skip:
            if not relay.get("call"):
                continue
            for channel in ((relay.get("s") or {}).get("afm") or {}).get("ch") or []:
                rx = repeaters._to_float(channel.get("tx"))
                tx = repeaters._to_float(channel.get("rx"))
                if rx is None or tx is None:
                    continue
                repeater = _repeater(relay, rx, tx, "dl3el")
                repeater.modes = {"FM"}
                repeater.ctcss_uplink = repeaters.parse_ctcss(channel.get("ctcss"))
                result.append(repeater)
    skip.report()
    return result


def to_enrich_repeaters(data: dict[str, Any]) -> list[repeaters.Repeater]:
    """One enrich record per relay and frequency: DMR networks at the relay's own output
    frequency; FM-Funknetz at its FM channel when DL3EL lists exactly one,
    otherwise at the relay's output frequency too (an FM link can't be pinned to one of
    several FM channels)."""
    result = []
    skip = repeaters.MalformedRecords("df6ax")
    for relay in data.get("relais") or []:
        with skip:
            parts = relay.get("s") or {}
            top_rx = repeaters._to_float(relay.get("tx"))
            top_tx = repeaters._to_float(relay.get("rx"))
            fm_channels = ((parts.get("afm") or {}).get("ch")) or []
            fm_rx, fm_tx = top_rx, top_tx
            if len(fm_channels) == 1:
                fm_rx = repeaters._to_float(fm_channels[0].get("tx"))
                fm_tx = repeaters._to_float(fm_channels[0].get("rx"))

            dmr_networks: set[str] = set()
            if parts.get("bm"):
                dmr_networks.add("BrandMeister")
            if parts.get("dmrplus"):
                dmr_networks.add("DMR+")
            if parts.get("dmr"):
                dmr_networks |= repeaters._networks_from_text(str(parts["dmr"].get("net") or ""))
            fm_networks: set[str] = set()
            if parts.get("fm"):
                fm_networks.add("FM-Funknetz")

            # `el` neither as network nor as online state (module docstring).
            online_flags = [part.get("on") for key, part in parts.items()
                            if key != "el" and isinstance(part, dict) and "on" in part]
            online = any(bool(flag) for flag in online_flags) if online_flags else None
            fm_tone = repeaters.parse_ctcss((parts.get("fm") or {}).get("ctcss"))
            color_code = next(
                (repeaters._to_int(parts[key].get("cc")) for key in ("bm", "dmrplus", "dmr") if parts.get(key)), None,
            )

            entries: dict[tuple[float, float], repeaters.Repeater] = {}
            for rx, tx, networks in ((top_rx, top_tx, dmr_networks), (fm_rx, fm_tx, fm_networks)):
                if rx is None or tx is None or not networks or not relay.get("call"):
                    continue
                entry = entries.get((rx, tx))
                if entry is None:
                    entry = entries[(rx, tx)] = _repeater(relay, rx, tx, "df6ax")
                    entry.online = online
                entry.networks |= networks
                if networks is dmr_networks:
                    entry.color_code = color_code
                else:
                    # FM-Funknetz's dashboard tone: owner decision, used for uplink and downlink.
                    entry.ctcss_uplink = entry.ctcss_downlink = fm_tone
            result.extend(entries.values())
    skip.report()
    return result
