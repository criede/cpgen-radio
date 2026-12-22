"""EchoLink node locations - https://www.echolink.org/location_json?mode=details, keyless.

Worldwide, one file. Each entry: `c` (node callsign, "-R" repeater or "-L" link), `freq`
("145.588" or "145.190 151.4": output frequency in MHz, rounded to 1 kHz, then an optional
CTCSS tone), `lat`/`lon`, `nearby` ("Hofau, Germany"). There is no input frequency, so
EchoLink is an enrich source: it adds the EchoLink network and a missing tone to a channel
another source has. links.jsp is not used (robots.txt). The country comes from the callsign
prefix; `nearby` ends in a US state for US nodes, so it is only a fallback. The list holds
the nodes logged in now, so every entry is online.
"""

from __future__ import annotations

import json
from typing import Any

import repeaters
from source_cache import SourceConfig, SourceFetchError, http_get

URL = "https://www.echolink.org/location_json?mode=details"


def download(config: SourceConfig) -> list[dict[str, Any]]:
    raw = http_get(URL, config.user_agent(), config.request_timeout, "EchoLink")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise SourceFetchError(f"EchoLink: {URL} returns no JSON: {exc}") from exc
    locations = data.get("locations") if isinstance(data, dict) else None
    if not isinstance(locations, list):
        raise SourceFetchError(f"EchoLink: {URL} has no \"locations\" field - format changed?")
    return locations


def node_country(callsign: str, nearby: str = "") -> str:
    """Country of a node: from the callsign prefix, else the last part of `nearby` when it
    is longer than a US state code."""
    country = repeaters.country_from_station_callsign(callsign)
    if country:
        return country
    last = nearby.rsplit(",", 1)[-1].strip()
    return repeaters.normalize_country(last) if len(last) > 2 else ""


def to_repeaters(data: list[dict[str, Any]]) -> list[repeaters.Repeater]:
    result = []
    skip = repeaters.MalformedRecords("echolink")
    for node in data:
        with skip:
            parts = str(node.get("freq") or "").split()
            frequency = repeaters._to_float(parts[0]) if parts else None
            callsign = repeaters._base_callsign(repeaters._clean_callsign(node.get("c")))
            if frequency is None or not callsign:
                continue
            tone = repeaters.parse_ctcss(parts[1]) if len(parts) > 1 else None
            lat, lon = repeaters._plausible_coordinates(
                repeaters._to_float(node.get("lat")), repeaters._to_float(node.get("lon")),
            )
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=frequency,
                tx_frequency=frequency,
                band=repeaters._band_for(frequency),
                networks={"EchoLink"},
                city=str(node.get("loc") or ""),
                country=node_country(callsign, str(node.get("nearby") or "")),
                latitude=lat,
                longitude=lon,
                # Owner decision: a dashboard tone applies to uplink and downlink.
                ctcss_uplink=tone,
                ctcss_downlink=tone,
                sources={"echolink": node.get("c")},
                online=True,
            ))
    skip.report()
    return result
