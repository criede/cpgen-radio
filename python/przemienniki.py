"""przemienniki.net repeater list - https://przemienniki.net/export/rxf.xml, keyless.

RXF XML, about 2,600 repeaters. Poland, Germany, Belarus and Latvia are kept by the site
itself, other countries come from partner lists (the UK, Sweden and Finland largely repeat
ukrepeater.net and SRAL). Per repeater: `qrg type="tx"` is the repeater's output (our
receive frequency), `qrg type="rx"` its input; `ctcss type="rx"` is the tone the repeater
listens for (our uplink), `type="tx"` the one it sends. Verified against DB0AF (output
145.6125, input 145.0125, 123.0 Hz). `country` is an ISO code ("uk" for the UK).
Coordinates 0/0 mean none - then the locator is used. Status: WORKING/TESTING = active,
PLANNED/BUILDING = planned, DISABLED = inactive, UNKNOWN = none.
The site's robots.txt allows this use (content signal "use=reference", no AI training).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlparse

import repeaters
from ov_frequenzen import maidenhead_to_latlon

# The export's <link> is opened by "Daten korrigieren" and fetched for the change form:
# only an https page on przemienniki.net's own sites may come from it (DECISIONS #518).
TRUSTED_HOSTS = frozenset({"przemienniki.net", "www.przemienniki.net", "przemienniki.eu", "www.przemienniki.eu",
                           "repeate.rs", "www.repeate.rs"})


def is_trusted_url(url: Any) -> bool:
    parsed = urlparse(str(url or ""))
    return parsed.scheme == "https" and (parsed.hostname or "") in TRUSTED_HOSTS


def _trusted_link(value: Any) -> str:
    return str(value) if is_trusted_url(value) else ""
from source_cache import SourceConfig, SourceFetchError, http_get

URL = "https://przemienniki.net/export/rxf.xml"

_MODES = {
    "FM": "FM", "MOTOTRBO": "DMR", "DSTAR": "D-Star", "C4FM": "C4FM", "TETRA": "TETRA",
    "APCO25": "P25", "M17": "M17",
}
_STATUS = {"WORKING": "active", "TESTING": "active", "PLANNED": "planned", "BUILDING": "planned",
           "DISABLED": "inactive", "UNKNOWN": None}
_COUNTRY_CODE_FIXES = {"uk": "gb"}


def _typed(node: ET.Element, tag: str, kind: str) -> str | None:
    return next((child.text for child in node.findall(tag) if child.get("type") == kind), None)


def download(config: SourceConfig) -> list[dict[str, Any]]:
    """The repeaters as plain dicts - cached as JSON instead of the XML."""
    raw = http_get(URL, config.user_agent(), config.request_timeout, "przemienniki.net")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SourceFetchError(f"przemienniki.net: {URL} is not valid XML: {exc}") from exc
    container = root.find("repeaters")
    if container is None:
        raise SourceFetchError(f"przemienniki.net: {URL} has no <repeaters> - format changed?")
    result = []
    for node in container.findall("repeater"):
        location = node.find("location")
        result.append({
            "qra": node.findtext("qra") or "",
            "id": node.findtext("id") or "",
            "link": node.findtext("link") or "",
            "status": node.findtext("status") or "",
            "modes": [mode.text or "" for mode in node.findall("mode")],
            # The first rx/tx pair; a few entries list a second pair for another channel.
            "output": _typed(node, "qrg", "tx"),
            "input": _typed(node, "qrg", "rx"),
            "ctcss_rx": _typed(node, "ctcss", "rx"),
            "ctcss_tx": _typed(node, "ctcss", "tx"),
            "echolink": node.findtext("echolink") or "",
            "country": node.findtext("country") or "",
            "qth": node.findtext("qth") or "",
            "locator": location.findtext("locator") if location is not None else "",
            "latitude": location.findtext("latitude") if location is not None else None,
            "longitude": location.findtext("longitude") if location is not None else None,
        })
    return result


def to_repeaters(data: list[dict[str, Any]]) -> list[repeaters.Repeater]:
    result = []
    skip = repeaters.MalformedRecords("przemienniki")
    for record in data:
        with skip:
            rx = repeaters._to_float(record.get("output"))
            tx = repeaters._to_float(record.get("input"))
            callsign = repeaters._clean_callsign(record.get("qra"))
            if rx is None or tx is None or not callsign:
                continue
            lat, lon = repeaters._to_float(record.get("latitude")), repeaters._to_float(record.get("longitude"))
            if not lat and not lon:
                position = maidenhead_to_latlon(str(record.get("locator") or ""))
                lat, lon = position if position is not None else (None, None)
            lat, lon = repeaters._plausible_coordinates(lat, lon)
            code = str(record.get("country") or "").lower()
            country = repeaters.normalize_country(_COUNTRY_CODE_FIXES.get(code, code)) if code else ""
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=rx,
                tx_frequency=tx,
                band=repeaters._band_for(rx),
                modes={_MODES[mode] for mode in record.get("modes") or [] if mode in _MODES},
                networks={"EchoLink"} if record.get("echolink") else set(),
                city=str(record.get("qth") or ""),
                country=country or repeaters.country_from_station_callsign(callsign) or "",
                latitude=lat,
                longitude=lon,
                grid_square=repeaters.normalize_locator(record.get("locator")),
                ctcss_uplink=repeaters.parse_ctcss(record.get("ctcss_rx")),
                ctcss_downlink=repeaters.parse_ctcss(record.get("ctcss_tx")),
                sources={"przemienniki": record.get("id")},
                entry_url=_trusted_link(record.get("link")),
                status=_STATUS.get(str(record.get("status") or "").upper()),
            ))
    skip.report()
    return result
