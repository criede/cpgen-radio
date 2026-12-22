"""USKA repeater list (Switzerland) - https://uska.ch, keyless WordPress JSON endpoint.

`tx`/`rx` are from the REPEATER's view: `tx` is its output (our receive frequency), `rx`
its input; `rx_tone` is the access tone (our uplink). Verified against HB9HD (29.650
output, 29.550 input). Coordinates come only as a Maidenhead locator (cell center).
Status: qrv = active, planned = planned, qrt and qrx (off for now) = inactive.
"""

from __future__ import annotations

import json
from typing import Any

import repeaters
from ov_frequenzen import maidenhead_to_latlon
from source_cache import SourceConfig, SourceFetchError, http_get

URL = "https://uska.ch/wp-json/uska/v1/repeaters"
COUNTRY = "Switzerland"

_STATUS = {"qrv": "active", "planned": "planned"}
_MODE_FLAGS = {"dmr": "DMR", "dstar": "D-Star", "c4fm": "C4FM"}


def download(config: SourceConfig) -> dict[str, Any]:
    raw = http_get(URL, config.user_agent(), config.request_timeout, "USKA")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SourceFetchError(f"USKA: {URL} returns no JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise SourceFetchError(f"USKA: {URL} has no \"rows\" field - format changed?")
    return data


def to_repeaters(data: dict[str, Any]) -> list[repeaters.Repeater]:
    result = []
    skip = repeaters.MalformedRecords("uska")
    for record in data.get("rows") or []:
        with skip:
            rx = repeaters._to_float(record.get("tx"))
            tx = repeaters._to_float(record.get("rx"))
            callsign = repeaters._clean_callsign(record.get("call"))
            if rx is None or tx is None or not callsign:
                continue
            modes = {mode for flag, mode in _MODE_FLAGS.items() if record.get(flag)}
            if record.get("type") in ("Analog", "Mixed"):
                modes.add("FM")
            position = maidenhead_to_latlon(str(record.get("locator") or ""))
            lat, lon = position if position is not None else (None, None)
            remarks = str(record.get("remarks") or "")
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=rx,
                tx_frequency=tx,
                band=repeaters._band_for(rx),
                modes=modes,
                networks=repeaters._networks_from_text(remarks),
                city=record.get("qth") or "",
                state=record.get("kanton") or "",
                country=COUNTRY,
                latitude=lat,
                longitude=lon,
                grid_square=repeaters.normalize_locator(record.get("locator")),
                color_code=repeaters._to_int(record.get("dmr_cc")),
                ctcss_uplink=repeaters.parse_ctcss(record.get("rx_tone")),
                ctcss_downlink=repeaters.parse_ctcss(record.get("tx_tone")),
                notes=remarks,
                sources={"uska": callsign},
                status=_STATUS.get(str(record.get("status") or "").lower(), "inactive"),
            ))
    skip.report()
    return result
