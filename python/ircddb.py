"""ircDDB D-Star repeater list - https://status.ircddb.net/rptr-xml.php, keyless, worldwide.

One XML file (about 600 repeaters, 220 KB) of the repeater modules registered with the
ircDDB network: `<country code="DEU">` (ISO alpha-3, sometimes blank) holding
`<repeater call="DB0BS  C " active="yes">` with `qrg` (repeater output, MHz), `shift` (MHz,
input = output + shift), `latitude`/`longitude`, `qth1`/`qth2` (free text, sometimes a
locator) and `lastact` (last D-Star traffic). Verified: DB0AFZ B 439.475 / -7.6 -> input
431.875, GB3BZ B 430.850 / +7.6 -> input 438.450 (UK reverse 70 cm pair).

The call's last character is the D-Star module (usually A 23 cm, B 70 cm, C 2 m - not
always: DB0BA A is on 70 cm). The other lists write the callsign without it, so it is
dropped there and kept in the provenance id; modules differ in frequency anyway.

The list only holds active="yes" entries, and `lastact` is traffic, not reachability: a
quiet repeater can be up for weeks. So the list casts no status vote; only traffic within
ONLINE_WINDOW of the download counts as "online".
"""

from __future__ import annotations

import datetime
import xml.etree.ElementTree as ET
from typing import Any

import repeaters
from source_cache import SourceConfig, SourceFetchError, http_get

URL = "https://status.ircddb.net/rptr-xml.php"
ONLINE_WINDOW = datetime.timedelta(hours=24)
_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def download(config: SourceConfig) -> dict[str, Any]:
    raw = http_get(URL, config.user_agent(), config.request_timeout, "ircDDB")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SourceFetchError(f"ircDDB: {URL} returns no XML: {exc}") from exc
    if root.tag != "DSTAR-Repeater":
        raise SourceFetchError(f"ircDDB: {URL} returns no <DSTAR-Repeater> - format changed?")
    records = []
    for country in root.findall("country"):
        for repeater in country.findall("repeater"):
            record = {child.tag: (child.text or "").strip() for child in repeater}
            record["call"] = repeater.get("call") or ""
            record["active"] = repeater.get("active") or ""
            record["country_code"] = (country.get("code") or "").strip()
            records.append(record)
    fetched = datetime.datetime.now(datetime.timezone.utc).strftime(_TIME_FORMAT)
    return {"fetched": fetched, "repeaters": records}


def _parse_time(text: Any) -> datetime.datetime | None:
    try:
        return datetime.datetime.strptime(str(text or ""), _TIME_FORMAT)
    except ValueError:
        return None


def to_repeaters(data: dict[str, Any]) -> list[repeaters.Repeater]:
    fetched = _parse_time(data.get("fetched"))
    result = []
    skip = repeaters.MalformedRecords("ircddb")
    for record in data.get("repeaters") or []:
        with skip:
            call = str(record.get("call") or "").rstrip()
            callsign = repeaters._clean_callsign(call[:-1] if len(call) > 1 else call)
            output = repeaters._to_float(record.get("qrg"))
            if not output or not callsign or record.get("active") != "yes":
                continue
            shift = repeaters._to_float(record.get("shift")) or 0.0
            rx = round(output, 6)
            lat, lon = repeaters._plausible_coordinates(
                repeaters._to_float(record.get("latitude")), repeaters._to_float(record.get("longitude")),
            )
            qth = [part.strip() for part in str(record.get("qth1") or "").split(",")]
            locator = next((value for value in map(repeaters.normalize_locator, qth) if value), "")
            city = ", ".join(part for part in qth if part and not repeaters.normalize_locator(part))
            last_traffic = _parse_time(record.get("lastact"))
            recent = fetched is not None and last_traffic is not None and fetched - last_traffic <= ONLINE_WINDOW
            result.append(repeaters.Repeater(
                callsign=callsign,
                rx_frequency=rx,
                tx_frequency=round(output + shift, 6),
                band=repeaters._band_for(rx),
                modes={"D-Star"},
                # Every module in this list is registered with ircDDB, i.e. on that network.
                networks={"ircDDB"},
                city=city,
                country=repeaters.country_from_station_callsign(callsign) or "",
                latitude=lat,
                longitude=lon,
                grid_square=locator or (repeaters._maidenhead(lat, lon) if lat is not None and lon is not None else ""),
                sources={"ircddb": call.strip()},
                online=True if recent else None,
            ))
    skip.report()
    return result


# How long a repeater may be missing from the list before a source's "D-Star" counts as
# unconfirmed (owner: briefly offline repeaters must not be flagged); also the history
# cpgen needs before it flags anything at all.
STALE_AFTER = datetime.timedelta(days=30)


def update_seen(history: dict[str, Any] | None, data: dict[str, Any]) -> dict[str, Any]:
    """Merges one download into the "last seen in the list" history
    {"since": first download, "seen": {BASE CALLSIGN: time}, "countries": [...]} - the list
    itself only holds currently active modules, so a repeater briefly off would otherwise
    look as if it never had D-Star. Idempotent for the same download."""
    history = dict(history or {})
    fetched = str(data.get("fetched") or "")
    seen = dict(history.get("seen") or {})
    countries = set(history.get("countries") or [])
    for repeater in to_repeaters(data):
        key = repeaters._base_callsign(repeater.callsign)
        if fetched > seen.get(key, ""):
            seen[key] = fetched
        if repeater.country:
            countries.add(repeaters.normalize_country(repeater.country))
    since = str(history.get("since") or "")
    return {"since": min(since, fetched) if since and fetched else since or fetched,
            "seen": seen, "countries": sorted(countries)}


def unconfirmed_since(history: dict[str, Any], callsign: str, country: str, now: datetime.datetime) -> str | None:
    """None when ircDDB confirms D-Star for `callsign` closely enough - seen within
    STALE_AFTER, or the history is younger than that, or the country has no ircDDB
    repeater at all (Japan's D-Star runs outside it); else the last time seen ("" never)."""
    since = _parse_time(history.get("since"))
    if since is None or now - since < STALE_AFTER:
        return None
    if repeaters.normalize_country(country) not in set(history.get("countries") or []):
        return None
    last = str((history.get("seen") or {}).get(repeaters._base_callsign(callsign), ""))
    last_time = _parse_time(last)
    if last_time is not None and now - last_time < STALE_AFTER:
        return None
    return last

