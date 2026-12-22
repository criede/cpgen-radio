"""ÖVSV repeater list (Austria) - https://repeater.oevsv.at, CC BY 4.0.

Two keyless JSON endpoints: `/api/trx` (one row per transceiver) and `/api/site` (the
sites with coordinates), joined on `site_name`. Only `type_of_station == "repeater_voice"`
rows are voice repeaters; the rest are beacons, digipeaters and links.

The fields are from the REPEATER's view: `frequency_tx` is its output (our receive
frequency), `frequency_rx` its input; `ctcss_rx` is the access tone (our uplink tone),
`ctcss_tx` the tone it sends. Verified against OE3XSA (output 145.700, input 145.100).
"""

from __future__ import annotations

from typing import Any

import repeaters
from source_cache import SourceConfig, http_get

TRX_URL = "https://repeater.oevsv.at/api/trx"
SITE_URL = "https://repeater.oevsv.at/api/site"
COUNTRY = "Austria"

# Everything not active or planned (inactive, historic, historisch, obsolete) is QRT.
_STATUS = {"active": "active", "planned": "planned"}
_MODE_FLAGS = {"fm": "FM", "dmr": "DMR", "c4fm": "C4FM", "dstar": "D-Star", "tetra": "TETRA"}


def download(config: SourceConfig) -> dict[str, Any]:
    import json

    def get(url: str) -> Any:
        try:
            return json.loads(http_get(url, config.user_agent(), config.request_timeout, "ÖVSV"))
        except ValueError as exc:
            from source_cache import SourceFetchError

            raise SourceFetchError(f"ÖVSV: {url} returns no JSON: {exc}") from exc

    return {"trx": get(TRX_URL), "site": get(SITE_URL)}


def to_repeaters(data: dict[str, Any]) -> list[repeaters.Repeater]:
    sites = {site.get("site_name"): site for site in data.get("site") or []}
    result = []
    skip = repeaters.MalformedRecords("oevsv")
    for record in data.get("trx") or []:
        with skip:
            if record.get("type_of_station") != "repeater_voice":
                continue
            rx = repeaters._to_float(record.get("frequency_tx"))
            tx = repeaters._to_float(record.get("frequency_rx"))
            callsign = repeaters._clean_callsign(record.get("callsign"))
            if rx is None or tx is None or not callsign:
                continue
            site = sites.get(record.get("site_name")) or {}
            lat, lon = repeaters._plausible_coordinates(
                repeaters._to_float(site.get("latitude")), repeaters._to_float(site.get("longitude")),
            )
            networks = set()
            if record.get("echolink"):
                networks.add("EchoLink")
            if record.get("brandmeister"):
                networks.add("BrandMeister")
            if record.get("ipsc2"):
                networks.add("IPSC2")
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=rx,
                tx_frequency=tx,
                band=repeaters._band_for(rx),
                modes={mode for flag, mode in _MODE_FLAGS.items() if record.get(flag)},
                networks=networks,
                city=site.get("city") or record.get("site_name") or "",
                country=COUNTRY,
                latitude=lat,
                longitude=lon,
                grid_square=repeaters._maidenhead(lat, lon) if lat is not None and lon is not None else "",
                color_code=repeaters._to_int(record.get("cc")),
                ctcss_uplink=repeaters.parse_ctcss(record.get("ctcss_rx")),
                ctcss_downlink=repeaters.parse_ctcss(record.get("ctcss_tx")),
                notes=record.get("comment") or "",
                sources={"oevsv": record.get("uid")},
                status=_STATUS.get(str(record.get("status") or "").lower(), "inactive"),
            ))
    skip.report()
    return result
