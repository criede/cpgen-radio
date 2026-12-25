"""Amateur satellites for a radio's satellite screen: orbital elements and FM frequencies.

Two keyless sources, each cached under cache_dir/satellites:

- Orbital elements (TLE): AMSAT's daily list of amateur satellites
  (<https://www.amsat.org/tle/dailytle.txt>, the bulletin without its text; the same list
  RadioFoundry's tools/satellite_tle.py and its site offer). Refreshed after 12 hours: a TLE
  ages by the day, and both radios refuse or flag old ones (RadioFoundry warns at 14 days).
- FM frequencies: the SatNOGS DB (<https://db.satnogs.org>, data CC BY-SA 4.0 - the GUI
  credits it), its satellites and transmitters. A TLE carries no frequency, and neither radio
  infers one (RadioFoundry docs/spec/satellite.md 6-7). Refreshed weekly.

Only FM voice satellites are offered: FM is the one satellite mode an FM/DMR handheld can work.
A SatNOGS transmitter counts when it is alive and active, FM, has an uplink and a downlink,
is not a crew-contact channel (ISS crew voice is no repeater), and its satellite has an AMSAT
TLE. A satellite can have several FM pairs (the ISS); for_bands() picks the one a radio's
bands cover, a repeater/transponder first.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import source_cache

AMSAT_TLE_URL = "https://www.amsat.org/tle/dailytle.txt"
SATNOGS_SATELLITES_URL = "https://db.satnogs.org/api/satellites/?format=json"
SATNOGS_TRANSMITTERS_URL = "https://db.satnogs.org/api/transmitters/?format=json"
SATNOGS_CREDIT = "SatNOGS DB (db.satnogs.org), CC BY-SA 4.0"
TLE_MAX_CACHE_HOURS = 12.0
CATALOG_MAX_CACHE_DAYS = 7.0
# RadioFoundry warns at 14 days (satellite.md 5), its PC tool refuses past 30 (6).
TLE_STALE_DAYS = 14.0
TLE_UNUSABLE_DAYS = 30.0
# Owner: "Upload der Satelliten auf das Funkgerät immer mit aktuellen Daten, Download max
# 10 min alt" - an install downloads unless the cache is younger, and never falls back.
INSTALL_TLE_MAX_AGE_HOURS = 10 / 60
TLE_FILENAME = "amsat-dailytle.txt"
CATALOG_FILENAME = "satnogs-fm.json"
CATALOG_VERSION = 2  # 2: APRS only with a known path (APRS_PATHS)
FM_MODES = frozenset({"FM", "FMN"})
APRS_MODES = frozenset({"AFSK"})
UTC = dt.timezone.utc

# The digipeater path per satellite (research 2026-12-25): one hop, the satellite's alias or
# call, never WIDE ("WIDE does not work", the IO-86 operator; aprs.fi: plain ARISS). ISS: AMSAT
# Live Digipeater Satellites, ARISS; IO-86: ARISS works like YB0X (operator, 2026-03-27);
# NO-44: W3ADO-1 (it ignores ARISS in safe mode); SONATE-2: DP0SNX (Uni Würzburg);
# LilacSat-2: BJ1SI-1 (AMSAT-BB 2016, APRS perhaps off again). A digipeater without a known
# path (CSS Tianhe) gets none: a guessed path would only load the channel. PO-101's
# digipeater was never switched on (PhilSA).
APRS_PATHS: dict[int, tuple[str, ...]] = {
    25544: ("ARISS",), 40931: ("ARISS",), 26931: ("W3ADO-1",), 59112: ("DP0SNX",), 40908: ("BJ1SI-1",),
}


class SatelliteError(RuntimeError):
    """A satellite source could not be read, or a TLE is invalid."""


@dataclass(frozen=True)
class Tle:
    catalog_id: int
    name: str
    line1: str
    line2: str

    @property
    def epoch(self) -> dt.datetime:
        return tle_epoch(self.line1)

    def age_days(self, now: dt.datetime | None = None) -> float:
        now = now or dt.datetime.now(UTC)
        return (now - self.epoch).total_seconds() / 86400.0


@dataclass(frozen=True)
class FmPair:
    uplink_hz: int
    downlink_hz: int
    # CTCSS on the uplink in 0.1 Hz (670 = 67.0 Hz), 0 = none; from the transmitter's
    # description, the only place SatNOGS keeps it.
    tone_tenths: int = 0
    description: str = ""


@dataclass(frozen=True)
class Satellite:
    catalog_id: int
    name: str
    pairs: tuple[FmPair, ...]
    # An APRS digipeater (AFSK 1200, uplink = downlink), 0 = none; OpenGD77 has fields for it.
    aprs_hz: int = 0


@dataclass(frozen=True)
class Choice:
    """One satellite as a radio uses it: its FM pair inside the radio's bands."""

    catalog_id: int
    name: str
    pair: FmPair
    aprs_hz: int = 0


@dataclass
class Catalog:
    satellites: list[Satellite] = field(default_factory=list)
    tles: dict[int, Tle] = field(default_factory=dict)

    def tle(self, catalog_id: int) -> Tle | None:
        return self.tles.get(catalog_id)


def _checksum_ok(line: str) -> bool:
    if len(line) != 69 or not line[68].isdigit():
        return False
    total = sum(int(ch) for ch in line[:68] if ch.isdigit()) + line[:68].count("-")
    return total % 10 == int(line[68])


def tle_epoch(line1: str) -> dt.datetime:
    text = line1[18:32]
    if not re.fullmatch(r"\d{5}\.\d{8}", text):
        raise SatelliteError(f"invalid TLE epoch {text!r}")
    short = int(text[:2])
    year = 1900 + short if short >= 57 else 2000 + short
    return dt.datetime(year, 1, 1, tzinfo=UTC) + dt.timedelta(days=float(text[2:]) - 1)


def valid_tle(line1: str, line2: str) -> bool:
    """Both lines 69 characters, numbered, with good checksums and one catalog number."""
    try:
        line1.encode("ascii")
        line2.encode("ascii")
        tle_epoch(line1)
    except (UnicodeEncodeError, SatelliteError):
        return False
    return (line1[:2] == "1 " and line2[:2] == "2 " and _checksum_ok(line1) and _checksum_ok(line2)
            and line1[2:7].strip().isdigit() and line1[2:7] == line2[2:7])


def parse_tles(text: str) -> dict[int, Tle]:
    """Three-line sets (name, line 1, line 2); an invalid set is skipped."""
    lines = [line.rstrip() for line in text.splitlines()]
    tles: dict[int, Tle] = {}
    for index in range(len(lines) - 2):
        name, line1, line2 = lines[index], lines[index + 1], lines[index + 2]
        if line1.startswith("1 ") and line2.startswith("2 ") and not name.startswith(("1 ", "2 ")) \
                and valid_tle(line1, line2):
            catalog_id = int(line1[2:7])
            tles.setdefault(catalog_id, Tle(catalog_id, name.strip()[:48] or str(catalog_id), line1, line2))
    return tles


_TONE = re.compile(r"(?:CTCSS|PL)\s*(\d{2,3}\.\d)|(\d{2,3}\.\d)\s*(?:Hz|PL)", re.IGNORECASE)


def _tone_tenths(description: str) -> int:
    if re.search(r"no\s+ctcss", description, re.IGNORECASE):
        return 0
    match = _TONE.search(description)
    if not match:
        return 0
    tenths = round(float(match.group(1) or match.group(2)) * 10)
    return tenths if 600 <= tenths <= 2600 else 0


def _pair_rank(pair: FmPair) -> int:
    text = pair.description.lower()
    return 0 if any(word in text for word in ("repeater", "transponder", "voice")) else 1


def build_satellites(satellites: list[dict[str, Any]], transmitters: list[dict[str, Any]],
                     tles: dict[int, Tle]) -> list[Satellite]:
    """The FM satellites of SatNOGS' lists that have an AMSAT TLE (module docstring)."""
    names = {row.get("norad_cat_id"): str(row.get("name") or "") for row in satellites if isinstance(row, dict)}
    pairs: dict[int, list[FmPair]] = {}
    aprs: dict[int, int] = {}
    for row in transmitters:
        if not isinstance(row, dict) or not row.get("alive") or row.get("status") != "active":
            continue
        catalog_id = row.get("norad_cat_id")
        uplink, downlink = row.get("uplink_low"), row.get("downlink_low")
        if not isinstance(catalog_id, int) or catalog_id not in tles \
                or not isinstance(uplink, int) or not isinstance(downlink, int):
            continue
        description = str(row.get("description") or "")
        if row.get("mode") in APRS_MODES and uplink == downlink and row.get("baud") in (1200, 1200.0) \
                and catalog_id in APRS_PATHS:
            aprs.setdefault(catalog_id, uplink)
        elif row.get("mode") in FM_MODES and "crew" not in description.lower():
            pairs.setdefault(catalog_id, []).append(FmPair(uplink, downlink, _tone_tenths(description),
                                                           description[:80]))
    result = []
    for catalog_id, found in pairs.items():
        name = tles[catalog_id].name or names.get(catalog_id) or str(catalog_id)
        result.append(Satellite(catalog_id, name, tuple(sorted(found, key=_pair_rank)), aprs.get(catalog_id, 0)))
    return sorted(result, key=lambda satellite: satellite.name.lower())


def _frequency_band(frequency_hz: int) -> str:
    from repeaters import _band_for

    return _band_for(frequency_hz / 1e6)


def for_model(catalog: Catalog, model: Any) -> list[Choice]:
    """Every catalog satellite the radio can work (owner: "nur unterstützte Modulationen des
    Geräts anbieten"): FM voice needs FM among the model's modes, the APRS digipeater also
    analog APRS (analog_aprs); the pair inside the model's bands."""
    if "FM" not in set(getattr(model, "modes", ()) or ()):
        return []
    return for_bands(catalog, tuple(getattr(model, "bands", ()) or ()), bool(getattr(model, "analog_aprs", True)))


def for_bands(catalog: Catalog, bands: tuple[str, ...] | list[str], aprs: bool = True) -> list[Choice]:
    """Every catalog satellite with an FM pair the radio's `bands` cover, with that pair;
    its APRS digipeater only with `aprs`."""
    wanted = set(bands)
    choices = []
    for satellite in catalog.satellites:
        pair = next((pair for pair in satellite.pairs if _frequency_band(pair.uplink_hz) in wanted
                     and _frequency_band(pair.downlink_hz) in wanted), None)
        if pair is not None:
            aprs_hz = satellite.aprs_hz if aprs and _frequency_band(satellite.aprs_hz) in wanted else 0
            choices.append(Choice(satellite.catalog_id, satellite.name, pair, aprs_hz))
    return choices


def _download(url: str, user_agent: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return source_cache.read_response(response, 64 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        raise SatelliteError(f"{url}: HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SatelliteError(f"{url} not reachable: {exc}") from exc


def _user_agent() -> str:
    from config import default_user_agent

    return default_user_agent()


def cache_directory(cache_dir: Path) -> Path:
    return Path(cache_dir) / "satellites"


def load_tles(cache_dir: Path, refresh: bool = False, timeout: float = 30.0, offline: bool = False,
              for_install: bool = False) -> dict[int, Tle]:
    """AMSAT's TLEs, from the cache while younger than TLE_MAX_CACHE_HOURS; `refresh` downloads
    anyway, `offline` never (the GUI's list on opening a codeplug). A failed download falls
    back to an older cache - except `for_install` (writing them into a radio): then the cache
    counts only while younger than INSTALL_TLE_MAX_AGE_HOURS, and a failed download fails."""
    path = cache_directory(cache_dir) / TLE_FILENAME
    if offline and not path.is_file():
        raise SatelliteError("no satellite list downloaded yet")
    max_age_hours = INSTALL_TLE_MAX_AGE_HOURS if for_install else TLE_MAX_CACHE_HOURS
    if not offline and (refresh or not source_cache.is_cache_fresh(path, max_age_hours / 24)):
        try:
            data = _download(AMSAT_TLE_URL, _user_agent(), timeout)
            tles = parse_tles(data.decode("ascii", errors="replace"))
            if not tles:
                raise SatelliteError(f"{AMSAT_TLE_URL}: no valid TLE in the answer")
            source_cache.write_atomic(path, data)
            return tles
        except SatelliteError:
            if for_install or not path.is_file():
                raise
    return parse_tles(path.read_text(encoding="ascii", errors="replace"))


def tle_cache_age_hours(cache_dir: Path) -> float | None:
    status = source_cache.cache_file_status(cache_directory(cache_dir) / TLE_FILENAME, TLE_MAX_CACHE_HOURS / 24)
    return None if not status["exists"] else status["age_days"] * 24


def _catalog_to_json(satellites: list[Satellite]) -> bytes:
    rows = [{"catalog_id": s.catalog_id, "name": s.name, "aprs_hz": s.aprs_hz,
             "pairs": [[p.uplink_hz, p.downlink_hz, p.tone_tenths, p.description] for p in s.pairs]}
            for s in satellites]
    return json.dumps({"version": CATALOG_VERSION, "credit": SATNOGS_CREDIT, "satellites": rows},
                      ensure_ascii=False).encode("utf-8")


def _catalog_from_json(data: bytes) -> list[Satellite] | None:
    try:
        document = json.loads(data.decode("utf-8"))
        if document.get("version") != CATALOG_VERSION:
            return None
        return [Satellite(int(row["catalog_id"]), str(row["name"]),
                          tuple(FmPair(int(p[0]), int(p[1]), int(p[2]), str(p[3])) for p in row["pairs"]),
                          int(row.get("aprs_hz") or 0))
                for row in document["satellites"]]
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None


def load_catalog(cache_dir: Path, refresh: bool = False, timeout: float = 60.0, offline: bool = False,
                 for_install: bool = False) -> Catalog:
    """TLEs and the FM satellites among them. The SatNOGS part is cached already reduced to
    those (CATALOG_FILENAME); it is rebuilt weekly, or with `refresh`; `offline`: cache only;
    `for_install`: TLEs at most INSTALL_TLE_MAX_AGE_HOURS old (load_tles())."""
    tles = load_tles(cache_dir, refresh, timeout, offline, for_install)
    path = cache_directory(cache_dir) / CATALOG_FILENAME
    cached = _catalog_from_json(path.read_bytes()) if path.is_file() else None
    if offline:
        if cached is None:
            raise SatelliteError("no satellite list downloaded yet")
    elif refresh or cached is None or not source_cache.is_cache_fresh(path, CATALOG_MAX_CACHE_DAYS):
        try:
            agent = _user_agent()
            satellites = json.loads(_download(SATNOGS_SATELLITES_URL, agent, timeout))
            transmitters = json.loads(_download(SATNOGS_TRANSMITTERS_URL, agent, timeout))
            if not isinstance(satellites, list) or not isinstance(transmitters, list):
                raise SatelliteError("SatNOGS DB: unexpected answer")
            cached = build_satellites(satellites, transmitters, tles)
            source_cache.write_atomic(path, _catalog_to_json(cached))
        except (SatelliteError, ValueError) as exc:
            if cached is None:
                raise SatelliteError(str(exc)) from exc
    # A satellite whose TLE AMSAT dropped since the catalog was built is left out.
    return Catalog([s for s in cached if s.catalog_id in tles], tles)


def selected(catalog: Catalog, model: Any, catalog_ids: list[int]) -> list[Choice]:
    """The configured satellites (`catalog_ids`, in their order) the radio can use
    (for_model()), at most its capacity(); an ID no longer in the catalog is skipped."""
    by_id = {choice.catalog_id: choice for choice in for_model(catalog, model)}
    return [by_id[catalog_id] for catalog_id in dict.fromkeys(catalog_ids) if catalog_id in by_id][:capacity(model)]


def capacity(model: Any) -> int:
    """How many satellites the radio holds (its satellite_capacity), 0 without the feature."""
    return int(getattr(model, "satellite_capacity", 0) or 0)


def configured_ids(entry: dict[str, Any]) -> list[int]:
    """The codeplug entry's "satellites:" (catalog numbers), clean."""
    raw = entry.get("satellites") or []
    if not isinstance(raw, list):
        return []
    ids = []
    for value in raw:
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if 1 <= number <= 99999 and number not in ids:
            ids.append(number)
    return ids


# The radio's own position for its passes, for a radio without GPS (owner: "Optional,
# insbesondere für Geräte ohne GPS verpflichtend, feste Position im Satelliten-Tab").
# Config key "satellite_position:" of a codeplug: latitude, longitude and altitude. RadioFoundry
# gets latitude/longitude with the satellite install (radiofoundry_cps.set_radiofoundry_position());
# its passes also need the altitude (core/satellite/service.c: no altitude, no scan), which the
# debug link cannot set, so the GUI says to enter it once on the radio. The GUI fills it from the
# Copernicus DEM when a point is picked on the map. OpenGD77 has no command for its Radio info >
# Location (only raw writes into its version-dependent settings block): entered by hand.
POSITION_KEY = "satellite_position"
ALTITUDE_RANGE_M = (-500, 9999)  # RadioFoundry's fixed position (position.md 5)


@dataclass(frozen=True)
class ObserverPosition:
    latitude: float
    longitude: float
    altitude_m: int = 0

    def to_config(self) -> dict[str, Any]:
        return {"latitude": round(self.latitude, 5), "longitude": round(self.longitude, 5),
                "altitude_m": int(self.altitude_m)}


def configured_position(entry: dict[str, Any]) -> ObserverPosition | None:
    """The codeplug entry's "satellite_position:", None when unset or out of range. 0/0 is
    unset, as on RadioFoundry (position.md 6)."""
    raw = entry.get(POSITION_KEY)
    if not isinstance(raw, dict):
        return None
    try:
        latitude, longitude = float(raw["latitude"]), float(raw["longitude"])
        altitude = int(raw.get("altitude_m") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180) or (latitude == 0 and longitude == 0):
        return None
    low, high = ALTITUDE_RANGE_M
    return ObserverPosition(latitude, longitude, min(max(altitude, low), high))


def position_required(model: Any) -> bool:
    """A radio without GPS knows its position only from the user: its passes need one."""
    return not getattr(model, "supports_gps", False)


def installable(model: Any) -> bool:
    """Whether cpgen can install satellites on this radio: it holds some (capacity()) and
    takes a cable/USB transfer (cps_offset: the open-firmware radios, radiofoundry_cps)."""
    return capacity(model) > 0 and getattr(model, "cps_offset", None) is not None


# Operating status: AMSAT's satellite status reports (<https://status.amsat.org>, API 1.5,
# report data CC BY 4.0). Owner: "Pro Tag Anzahl Meldungen active/beacon/not heard". The API's
# terms: a descriptive User-Agent, no polling more often than every 5 minutes - cached an hour.
# Only the counts are kept, never a reporter's callsign or locator.
AMSAT_STATUS_URL = "https://status.amsat.org/api/v1/reports.php?hours={hours}&limit=500"
AMSAT_STATUS_CREDIT = "AMSAT Satellite Status (status.amsat.org), CC BY 4.0"
STATUS_DAYS = 7
STATUS_MAX_CACHE_HOURS = 1.0
STATUS_FILENAME = "amsat-status.json"
STATUS_MAX_PAGES = 40
# The API's report values (statuses.php): active, telemetry/beacon only, no signal, ISS crew.
STATUS_VALUES = ("Heard", "Telemetry Only", "Not Heard", "Crew Active")


def summarize_status(reports: list[dict[str, Any]]) -> dict[int, dict[str, dict[str, int]]]:
    """{catalog ID: {UTC date "YYYY-MM-DD": {report value: count}}}. A satellite listed under
    several modes (AO-123 [FM] and [SSDV]) counts its FM entries only, where it has any."""
    counts: dict[tuple[int, bool], dict[str, dict[str, int]]] = {}
    for row in reports:
        if not isinstance(row, dict) or row.get("report") not in STATUS_VALUES:
            continue
        catalog_id, observed = row.get("norad_cat_id"), str(row.get("observation_time") or "")
        if not isinstance(catalog_id, int) or not re.match(r"\d{4}-\d{2}-\d{2}", observed):
            continue
        fm = "FM" in str(row.get("name") or "").upper()
        day = counts.setdefault((catalog_id, fm), {}).setdefault(observed[:10], {})
        day[row["report"]] = day.get(row["report"], 0) + 1
    result: dict[int, dict[str, dict[str, int]]] = {}
    for (catalog_id, fm), days in counts.items():
        if fm or (catalog_id, True) not in counts:
            result[catalog_id] = days
    return result


def load_status(cache_dir: Path, refresh: bool = False, timeout: float = 30.0,
                offline: bool = False) -> dict[int, dict[str, dict[str, int]]]:
    """summarize_status() of the last STATUS_DAYS days, cached STATUS_MAX_CACHE_HOURS."""
    path = cache_directory(cache_dir) / STATUS_FILENAME
    if offline or (not refresh and source_cache.is_cache_fresh(path, STATUS_MAX_CACHE_HOURS / 24)):
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return {int(key): value for key, value in raw.items()}
        except (OSError, ValueError, AttributeError):
            return {}
    agent = _user_agent() + " (cpgen satellite status)"
    url: str | None = AMSAT_STATUS_URL.format(hours=STATUS_DAYS * 24)
    reports: list[dict[str, Any]] = []
    for _page in range(STATUS_MAX_PAGES):
        if not url or not url.startswith("https://status.amsat.org/"):
            break
        try:
            document = json.loads(_download(url, agent, timeout))
        except (SatelliteError, ValueError):
            if path.is_file():
                return load_status(cache_dir, offline=True)
            raise
        reports.extend(row for row in document.get("data") or [] if isinstance(row, dict))
        url = (document.get("links") or {}).get("next")
    status = summarize_status(reports)
    source_cache.write_atomic(path, json.dumps({str(k): v for k, v in status.items()}).encode("utf-8"))
    return status
