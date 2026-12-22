"""FM-Funknetz dashboard - https://fmdash.dg7aa.de/create_htmlnc3.php, keyless.

An HTML page; every station is a `<button data-call=... data-txfreq=... data-ctcss=...>`.
`data-txfreq` is the node's RF frequency ("439.400 MHz", "430,025 MHz") or "Netzwerk"
(internet only - skipped); `data-ctcss` is free text ("88.5", "77Hz RX/TX", "keiner",
"DCS023"). There is no input frequency, so FM-Funknetz is an enrich source: it adds the
network, the online state (the dashboard lists connected nodes) and a missing tone. A
button with only `data-call`/`data-tg` is a talkgroup activity entry, not a station.
The country comes from the callsign prefix.
"""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Any

import repeaters
from echolink import node_country
from source_cache import SourceConfig, http_get

URL = "https://fmdash.dg7aa.de/create_htmlnc3.php"
_KEPT = ("data-call", "data-location", "data-mode", "data-txfreq", "data-ctcss", "data-lat", "data-lon")


class _StationButtons(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.stations: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "button":
            return
        values = {name: value or "" for name, value in attrs}
        if values.get("data-call") and "data-txfreq" in values:
            self.stations.append({name: values.get(name, "") for name in _KEPT})


def download(config: SourceConfig) -> list[dict[str, str]]:
    """The station buttons' attributes - cached instead of the 0.7 MB page."""
    raw = http_get(URL, config.user_agent(), config.request_timeout, "FM-Funknetz")
    parser = _StationButtons()
    parser.feed(raw.decode("utf-8", errors="replace"))
    return parser.stations


def to_repeaters(data: list[dict[str, Any]]) -> list[repeaters.Repeater]:
    result = []
    skip = repeaters.MalformedRecords("fmfunknetz")
    for station in data:
        with skip:
            text = str(station.get("data-txfreq") or "").replace(",", ".")
            frequency = repeaters._to_float(text.split()[0]) if text.split() else None
            callsign = repeaters._base_callsign(repeaters._clean_callsign(station.get("data-call")))
            if frequency is None or not callsign:
                continue
            tone = repeaters.parse_ctcss(station.get("data-ctcss"))
            lat, lon = repeaters._plausible_coordinates(
                repeaters._to_float(station.get("data-lat")), repeaters._to_float(station.get("data-lon")),
            )
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=frequency,
                tx_frequency=frequency,
                band=repeaters._band_for(frequency),
                networks={"FM-Funknetz"},
                city=str(station.get("data-location") or ""),
                country=node_country(callsign),
                latitude=lat,
                longitude=lon,
                # Owner decision: a dashboard tone applies to uplink and downlink.
                ctcss_uplink=tone,
                ctcss_downlink=tone,
                sources={"fmfunknetz": station.get("data-call")},
                online=True,
            ))
    skip.report()
    return result
