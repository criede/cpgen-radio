"""SRAL station list (Finland) - https://automatic.sral.fi, keyless JSON API.

`/api/stations` holds every station (repeaters, beacons, digipeaters); `/api/radiomodes`
and `/api/networks` resolve the numeric mode and network ids. SRAL's terms limit use to
non-commercial amateur radio applications. A repeater has a `rep_shift` (MHz, input =
`tx_freq` + shift) or `station_type` 1; `tx_freq` is the repeater's output (our receive
frequency). Verified against OH1RHU (29.680, -0.1). `repeater_access` lists what opens the
repeater: CTCSS (our uplink tone), DMR_CC (color code), 1750 Hz burst (ignored).
Status: QRV = active, QRT/DELETED/HIDDEN = inactive, UNKNOWN = none.
"""

from __future__ import annotations

import json
from typing import Any

import repeaters
from source_cache import SourceConfig, SourceFetchError, http_get

BASE_URL = "https://automatic.sral.fi/api/"
COUNTRY = "Finland"
REPEATER_STATION_TYPE = 1

_MODE_CODES = {"FM": "FM", "DMR": "DMR", "DSTAR": "D-Star", "C4FM": "C4FM", "TETRA": "TETRA", "P25": "P25"}
_STATUS = {"QRV": "active", "UNKNOWN": None}


def download(config: SourceConfig) -> dict[str, Any]:
    def get(endpoint: str) -> Any:
        url = BASE_URL + endpoint
        try:
            data = json.loads(http_get(url, config.user_agent(), config.request_timeout, "SRAL"))
        except ValueError as exc:
            raise SourceFetchError(f"SRAL: {url} returns no JSON: {exc}") from exc
        if not isinstance(data, list):
            raise SourceFetchError(f"SRAL: {url} returns no list - format changed?")
        return data

    return {"stations": get("stations"), "radiomodes": get("radiomodes"), "networks": get("networks")}


def to_repeaters(data: dict[str, Any]) -> list[repeaters.Repeater]:
    modes_by_id = {mode.get("mode_id"): str(mode.get("mode_code") or "") for mode in data.get("radiomodes") or []}
    networks_by_id = {network.get("id"): str(network.get("network_name") or "") for network in data.get("networks") or []}
    result = []
    skip = repeaters.MalformedRecords("sral")
    for station in data.get("stations") or []:
        with skip:
            shift = repeaters._to_float(station.get("rep_shift"))
            if shift is None and station.get("station_type") != REPEATER_STATION_TYPE:
                continue
            rx = repeaters._to_float(station.get("tx_freq"))
            callsign = repeaters._clean_callsign(station.get("callsign"))
            if rx is None or not callsign:
                continue
            tx = round(rx + (shift or 0.0), 6)
            uplink = color_code = None
            for access in station.get("repeater_access") or []:
                if access.get("type_code") == "CTCSS":
                    uplink = repeaters.parse_ctcss(access.get("code_value"))
                elif access.get("type_code") == "DMR_CC":
                    color_code = repeaters._to_int(access.get("code_value"))
            lat, lon = repeaters._plausible_coordinates(
                repeaters._to_float(station.get("wgs84_lat")), repeaters._to_float(station.get("wgs84_lon")),
            )
            status_code = str(station.get("status") or "UNKNOWN").upper()
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=rx,
                tx_frequency=tx,
                band=repeaters._band_for(rx),
                modes={_MODE_CODES[modes_by_id[m]] for m in station.get("radio_modes") or []
                       if modes_by_id.get(m) in _MODE_CODES},
                networks={networks_by_id[n] for n in station.get("network_memberships") or [] if networks_by_id.get(n)},
                city=str(station.get("qth_city") or station.get("station_name") or ""),
                country=COUNTRY,
                latitude=lat,
                longitude=lon,
                grid_square=repeaters.normalize_locator(station.get("mh_locator")),
                color_code=color_code,
                ctcss_uplink=uplink,
                notes=str(station.get("remarks") or ""),
                sources={"sral": station.get("station_id")},
                status=_STATUS.get(status_code, "inactive"),
            ))
    skip.report()
    return result
