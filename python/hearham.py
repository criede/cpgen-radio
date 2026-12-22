"""HearHam repeater list - https://hearham.com/api/repeaters/v1, keyless, worldwide.

One JSON array (about 25,000 entries, 10 MB). HearHam states the JSON is free to use in
other applications. Per entry: `frequency` (repeater output, Hz), `offset` (Hz, input =
output + offset), `encode` (tone the user sends - our uplink - or "CC1" for a DMR color
code), `decode` (tone the repeater sends), `mode` ("FM", "DMR", "YSF/FM", "D-star ",
"P25/FM", ...), `operational` (1/0), `group` (network, e.g. "IRLP"). Verified against
VE7RHS (145.270, -600 kHz, 100.0 Hz). No country field: the country comes from the
callsign prefix.
"""

from __future__ import annotations

import json
import re
from typing import Any

import repeaters
from source_cache import SourceConfig, SourceFetchError, http_get

URL = "https://hearham.com/api/repeaters/v1"

MODE_NAMES = {
    "FM": "FM", "NFM": "FM", "DMR": "DMR", "D-STAR": "D-Star", "DSTAR": "D-Star", "YSF": "C4FM",
    "C4FM": "C4FM", "FUSION": "C4FM", "P25": "P25", "NXDN": "NXDN", "M17": "M17", "TETRA": "TETRA",
}
_COLOR_CODE = re.compile(r"^\s*CC\s*(\d{1,2})\s*$", re.IGNORECASE)


def modes_from_text(text: str) -> set[str]:
    """"YSF/FM" -> {"C4FM", "FM"} - shared by the sources with a free-text mode field."""
    return {MODE_NAMES[part] for part in re.split(r"[/,+ ]+", text.upper()) if part in MODE_NAMES}


def download(config: SourceConfig) -> list[dict[str, Any]]:
    raw = http_get(URL, config.user_agent(), config.request_timeout, "HearHam")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SourceFetchError(f"HearHam: {URL} returns no JSON: {exc}") from exc
    if not isinstance(data, list):
        raise SourceFetchError(f"HearHam: {URL} returns no list - format changed?")
    return data


def to_repeaters(data: list[dict[str, Any]]) -> list[repeaters.Repeater]:
    result = []
    skip = repeaters.MalformedRecords("hearham")
    for record in data:
        with skip:
            frequency = repeaters._to_float(record.get("frequency"))
            offset = repeaters._to_float(record.get("offset")) or 0.0
            callsign = repeaters._clean_callsign(record.get("callsign"))
            if not frequency or not callsign:
                continue
            rx = round(frequency / 1e6, 6)
            tx = round((frequency + offset) / 1e6, 6)
            encode = str(record.get("encode") or "")
            color_match = _COLOR_CODE.match(encode)
            lat, lon = repeaters._plausible_coordinates(
                repeaters._to_float(record.get("latitude")), repeaters._to_float(record.get("longitude")),
            )
            operational = record.get("operational")
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=rx,
                tx_frequency=tx,
                band=repeaters._band_for(rx),
                modes=modes_from_text(str(record.get("mode") or "")),
                networks=repeaters._networks_from_text(str(record.get("group") or "")),
                city=str(record.get("city") or ""),
                country=repeaters.country_from_station_callsign(callsign) or "",
                latitude=lat,
                longitude=lon,
                grid_square=repeaters._maidenhead(lat, lon) if lat is not None and lon is not None else "",
                color_code=int(color_match.group(1)) if color_match else None,
                ctcss_uplink=None if color_match else repeaters.parse_ctcss(encode),
                ctcss_downlink=repeaters.parse_ctcss(record.get("decode")),
                sources={"hearham": record.get("id")},
                status=None if operational is None else ("active" if str(operational) == "1" else "inactive"),
            ))
    skip.report()
    return result
