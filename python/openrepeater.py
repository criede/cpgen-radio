"""Open Repeater directory - https://www.openrepeater.org/api/v1, needs a free API key
(register on the site; header `X-API-Key`), 30 requests per key and day.

Fetched per country (`/country/{ISO code}`) and cached per country for the general cache
age, so the daily limit stays out of reach. Open Repeater's own data is CC0; partner data
(e.g. IRTS) is not in the API. Record fields as documented - not yet verified against a
live response (no key was available while writing this): `callsign`, `frequency` (MHz,
taken as the repeater's output like in every other directory), `offset` (MHz), `ctcss`
(taken as the access tone, our uplink), `mode`, `status` (active/inactive), `lat`, `lng`,
`city`. The response may be a bare list or wrapped in {"data"|"repeaters"|"results": [...]}.
"""

from __future__ import annotations

import json
import urllib.parse
from typing import Any

import repeaters
from hearham import modes_from_text
from source_cache import SourceConfig, SourceFetchError, http_get

BASE_URL = "https://www.openrepeater.org/api/v1"


def country_code(country: str) -> str:
    info = repeaters.COUNTRY_INFO.get(repeaters.normalize_country(country))
    if info is None:
        raise SourceFetchError(f"Open Repeater: no ISO code known for {country!r}.")
    return info[0].upper()


def download(config: SourceConfig, country: str) -> list[dict[str, Any]]:
    url = f"{BASE_URL}/country/{urllib.parse.quote(country_code(country))}"
    raw = http_get(url, config.user_agent(), config.request_timeout, "Open Repeater",
                   extra_headers={"X-API-Key": config.api_token})
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SourceFetchError(f"Open Repeater: {url} returns no JSON: {exc}") from exc
    if isinstance(data, dict):
        data = next((data[key] for key in ("data", "repeaters", "results") if isinstance(data.get(key), list)), None)
    if not isinstance(data, list):
        raise SourceFetchError(f"Open Repeater: {url} returns no repeater list - format changed?")
    return data


def to_repeaters(data: list[dict[str, Any]], country: str) -> list[repeaters.Repeater]:
    result = []
    skip = repeaters.MalformedRecords("openrepeater")
    for record in data:
        with skip:
            rx = repeaters._to_float(record.get("frequency"))
            callsign = repeaters._clean_callsign(record.get("callsign"))
            if rx is None or not callsign:
                continue
            tx = round(rx + (repeaters._to_float(record.get("offset")) or 0.0), 6)
            lat, lon = repeaters._plausible_coordinates(
                repeaters._to_float(record.get("lat")), repeaters._to_float(record.get("lng")),
            )
            status = str(record.get("status") or "").lower()
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=rx,
                tx_frequency=tx,
                band=repeaters._band_for(rx),
                modes=modes_from_text(str(record.get("mode") or "")),
                city=str(record.get("city") or ""),
                country=country,
                latitude=lat,
                longitude=lon,
                grid_square=repeaters._maidenhead(lat, lon) if lat is not None and lon is not None else "",
                ctcss_uplink=repeaters.parse_ctcss(record.get("ctcss")),
                sources={"openrepeater": record.get("id")},
                status={"active": "active", "inactive": "inactive"}.get(status),
            ))
    skip.report()
    return result
