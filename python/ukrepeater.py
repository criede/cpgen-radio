"""ukrepeater.net repeater list (United Kingdom) - https://ukrepeater.net/csvcreate1.php,
keyless CSV of the ETCC-licensed repeaters.

Columns: `repeater`, `band`, `channel`, `TX` (the repeater's output, our receive
frequency), `RX` (its input), `Modes` (letters: A analog FM, M DMR, D D-Star, F Fusion,
N NXDN, P P25), `QTHR` (locator), `where`, `region`, `ctcss/cc` (a CTCSS tone, or a DMR
color code when a whole number up to 15), `lat`/`lon`. Verified against 2E0PEU (output
145.575, input 144.975, 103.5 Hz). Only licensed repeaters are listed and there is no
status column, so every row counts as an "active" vote in the QRT majority
(repeaters._status_decision()) - otherwise one stale HearHam "not operational" would
drop a licensed UK repeater. The site's robots.txt allows this use (content signal "use=reference").
"""

from __future__ import annotations

import csv
import io
from typing import Any

import repeaters
from ov_frequenzen import maidenhead_to_latlon
from source_cache import SourceConfig, SourceFetchError, http_get

URL = "https://ukrepeater.net/csvcreate1.php"
COUNTRY = "United Kingdom"

_MODE_LETTERS = {"A": "FM", "M": "DMR", "D": "D-Star", "F": "C4FM", "N": "NXDN", "P": "P25"}
_MAX_COLOR_CODE = 15


def download(config: SourceConfig) -> list[dict[str, str]]:
    raw = http_get(URL, config.user_agent(), config.request_timeout, "ukrepeater.net")
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8", errors="replace"))))
    if rows and "repeater" not in rows[0]:
        raise SourceFetchError(f"ukrepeater.net: {URL} has no \"repeater\" column - format changed?")
    return [{key: value for key, value in row.items() if key} for row in rows]


def to_repeaters(data: list[dict[str, Any]]) -> list[repeaters.Repeater]:
    result = []
    skip = repeaters.MalformedRecords("ukrepeater")
    for row in data:
        with skip:
            rx = repeaters._to_float(row.get("TX"))
            tx = repeaters._to_float(row.get("RX"))
            callsign = repeaters._clean_callsign(row.get("repeater"))
            if rx is None or tx is None or not callsign:
                continue
            modes = {_MODE_LETTERS[letter] for letter in str(row.get("Modes") or "") if letter in _MODE_LETTERS}
            access = str(row.get("ctcss/cc") or "").strip()
            access_value = repeaters._to_float(access)
            color_code = uplink = None
            if access_value is not None and access_value <= _MAX_COLOR_CODE and "." not in access:
                color_code = int(access_value)
            else:
                uplink = repeaters.parse_ctcss(access)
            lat, lon = repeaters._to_float(row.get("lat")), repeaters._to_float(row.get("lon"))
            if lat is None or lon is None:
                position = maidenhead_to_latlon(str(row.get("QTHR") or ""))
                lat, lon = position if position is not None else (None, None)
            lat, lon = repeaters._plausible_coordinates(lat, lon)
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=rx,
                tx_frequency=tx,
                band=repeaters._band_for(rx),
                modes=modes,
                city=str(row.get("where") or "").title(),
                state=str(row.get("region") or ""),
                country=COUNTRY,
                latitude=lat,
                longitude=lon,
                grid_square=repeaters.normalize_locator(row.get("QTHR")),
                color_code=color_code,
                ctcss_uplink=uplink,
                sources={"ukrepeater": callsign},
                status="active",
            ))
    skip.report()
    return result
