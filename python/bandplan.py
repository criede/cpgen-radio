"""Band plan of a codeplug, chosen from its callsign: callsign -> country
(repeaters.country_from_station_callsign()) -> ITU region, with the country's own values over
the region's (data/bandplans.yaml). Decides the amateur band edges (out-of-band safety
check), the FM and digital-voice calling channels and the analog APRS frequencies a codeplug
gets.

Why the ITU region and not the ITU zone: band plans are set per ITU/IARU region (1 Europe/
Africa/Middle East/Russia, 2 Americas, 3 Asia-Pacific) and nationally; the 90 ITU zones are
a contest/award grid with no band-plan meaning.

Band edges per country (owner: "Bandgrenzen pro Land auch berücksichtigen", e.g. 70 cm is
432-438 MHz in Denmark, 430-440 MHz in Germany): taken from data/cept-frequencies.yaml
(DARC's CEPT country list, see cept_frequencies.py) where the country is listed there, as
a list of ranges per band so gaps survive (Italy 70 cm: 430-434 and 435-438 MHz). Priority,
later wins: region -> CEPT country ranges -> data/bandplans.yaml country entry -> config.
A country with an empty CEPT list (San Marino, Vatican: no privileges for VISITORS) is not
read as "no band at all" for its own operators - the region applies.

Data rules (see the data file's header): only sourced values are shipped; a country inherits
every value it doesn't list from its region (owner: "wenn für ein Land nichts bekannt ist,
dann nimm die Werte von der Region"); a value unknown in both stays unknown - the caller
leaves that channel out and warns, nothing is guessed. The user can add/override values in
cpgen-config.yaml under "bandplans:" (same shape); every such entry is reported by
config_overrides() so the GUI and the generation log can warn about it. A callsign whose
country cannot be determined falls back to Region 1 - cpgen's behaviour before band plans
were country-aware - with a warning.
"""

from __future__ import annotations

import copy
import functools
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

import cept_frequencies
import i18n
from repeaters import _band_for, country_from_station_callsign

DEFAULT_PATH = (
    Path(getattr(sys, "_MEIPASS", None) or (Path(__file__).resolve().parent.parent / "data"))
    / "bandplans.yaml"
)
DEFAULT_REGION = 1
_FIELDS = ("band_edges", "call", "dv_call", "aprs", "repeater_shifts")

# Fixed channel labels (the generated simplex "repeater" callsign) - stable across band
# plans, so codeplug.is_synthetic_aprs_channel() and opengd77.py can recognize them.
# The FM calling channels run 25 kHz wide (call_plan()); owner: named after their mode like
# the digital ones, with W(ide)/N(arrow) after "FM" - "FMW CALL 2M".
CALL_WIDE_BAND = True
CALL_MODE_PREFIX = f"FM{'W' if CALL_WIDE_BAND else 'N'} "
CALL_LABELS = {band: f"{CALL_MODE_PREFIX}CALL {band.upper()}" for band in ("2m", "70cm")}
# Radios with compact_names (VR-N76: FM only, 10 characters): no blanks, 70 cm as "70"
# (owner: "FMWCALL70 ist am besten"), no frequency digits.
COMPACT_CALL_LABELS = {"2m": f"{CALL_MODE_PREFIX.strip()}CALL2M", "70cm": f"{CALL_MODE_PREFIX.strip()}CALL70"}
APRS_LABELS = {"2m": "APRS 2M", "70cm": "APRS 70CM"}
# The IARU Region 1 digital-voice calling frequency is one channel for every digital mode
# (owner: "gibt es eine simplex c4fm anruffrequenz? ... dito Dmr?"): one channel per mode
# cpgen writes as a channel, each named after its mode. P25 and NXDN (owner: "p25 und nxdn
# anrufkanäle auch generieren") use the same IARU "Digital Voice calling" frequency - the band
# plan names no separate one for them - with their default parameters (NAC 0x293, RAN 1).
DV_CALL_MODES = ("DMR", "C4FM", "P25", "NXDN")
DV_CALL_LABELS = {(mode, band): f"{mode} CALL {band.upper()}" for mode in DV_CALL_MODES for band in ("2m", "70cm")}


class BandplanError(ValueError):
    """A value a device setting needs is unknown in the codeplug's band plan."""


@dataclass(frozen=True)
class Bandplan:
    region: int
    country: str | None  # None: not determinable from the callsign (Region 1 fallback)
    # band label -> allowed ranges (several when the allocation has gaps)
    band_edges: dict[str, tuple[tuple[float, float], ...]] = field(default_factory=dict)
    call: dict[str, float] = field(default_factory=dict)
    dv_call: dict[str, float] = field(default_factory=dict)
    aprs: dict[str, float] = field(default_factory=dict)
    # band label -> ((output low, output high, input shift MHz), ...)
    repeater_shifts: dict[str, tuple[tuple[float, float, float], ...]] = field(default_factory=dict)

    @property
    def description(self) -> str:
        where = self.country or "country unknown"
        return f"{where}, ITU Region {self.region}"

    def in_amateur_band(self, frequency_mhz: float, band: str | None = None, bandwidth_khz: float = 0.0) -> bool:
        """Whether the whole channel - `frequency_mhz` as its center plus/minus half of
        `bandwidth_khz` - lies inside its band's (or `band`'s) allocation: an FM channel
        centered on a band edge is half outside it (DECISIONS #447). A band without known
        edges never flags - no false positive for missing data."""
        ranges = self.band_edges.get(band if band is not None else _band_for(frequency_mhz))
        half = bandwidth_khz / 2000.0
        return ranges is None or any(
            lo - 1e-9 <= frequency_mhz - half and frequency_mhz + half <= hi + 1e-9 for lo, hi in ranges
        )

    def repeater_input(self, output_mhz: float) -> float | None:
        """The input of a repeater sending on `output_mhz`, from the plan's repeater ranges -
        None unless exactly one shift applies (outside every range, or ranges with different
        shifts overlapping): a missing input is left empty, never guessed."""
        shifts = {
            round(shift, 6) for lo, hi, shift in self.repeater_shifts.get(_band_for(output_mhz), ())
            if lo - 1e-6 <= output_mhz <= hi + 1e-6
        }
        return round(output_mhz + shifts.pop(), 6) if len(shifts) == 1 else None

    def call_plan(self) -> list[tuple[str, str, float, bool, str]]:
        """(label, band, MHz, wide_band, mode) per known FM calling frequency - run 25 kHz wide."""
        return [(CALL_LABELS[band], band, mhz, CALL_WIDE_BAND, "FM") for band, mhz in self.call.items() if band in CALL_LABELS]

    def dv_call_plan(self) -> list[tuple[str, str, float, bool, str]]:
        """(label, band, MHz, wide_band, mode) per digital-voice calling frequency and mode."""
        return [
            (DV_CALL_LABELS[(mode, band)], band, mhz, False, mode)
            for band, mhz in self.dv_call.items() for mode in DV_CALL_MODES if (mode, band) in DV_CALL_LABELS
        ]

    def aprs_plan(self) -> list[tuple[str, str, float, bool, str]]:
        """(label, band, MHz, wide_band, mode) per known APRS frequency - 12.5 kHz narrow."""
        return [(APRS_LABELS[band], band, mhz, False, "FM") for band, mhz in self.aprs.items() if band in APRS_LABELS]

    def aprs_2m_mhz(self) -> float:
        """The 2m APRS frequency a device needs for its own analog APRS setting (AnyTone
        APRS.CSV, VR-N76 slot 32). Unknown -> BandplanError: a guessed APRS frequency would
        transmit position packets where nobody listens, or illegally."""
        if "2m" not in self.aprs:
            raise BandplanError(
                f"Band plan {self.description}: no 2 m APRS frequency known. Add it in cpgen-config.yaml, "
                f"e.g. bandplans: countries: {self.country or 'Country'}: aprs: 2m: <MHz>"
            )
        return self.aprs["2m"]

    def missing(self) -> list[str]:
        """Which of the standard calling/APRS frequencies this plan doesn't know. The
        digital-voice calling frequency is not one of them: only Region 1 names one, a
        warning in every other region would never go away."""
        return [CALL_LABELS[b] for b in CALL_LABELS if b not in self.call] + [
            APRS_LABELS[b] for b in APRS_LABELS if b not in self.aprs
        ]


@functools.lru_cache(maxsize=4)
def _read(path: Path) -> dict[str, Any]:
    """Cached - the GUI's collect() runs on every edit. Callers never mutate the result
    (_merge() and config_defaults() deep-copy)."""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for section in ("regions", "countries"):
        for key, entry in ((override or {}).get(section) or {}).items():
            target = merged.setdefault(section, {}).setdefault(key, {})
            for name, value in (entry or {}).items():
                if name in _FIELDS and isinstance(value, dict):
                    target.setdefault(name, {}).update(value)
                else:
                    target[name] = value
    return merged


def load(overrides: dict[str, Any] | None = None, path: Path = DEFAULT_PATH) -> dict[str, Any]:
    """Shipped data with the config's "bandplans:" section merged over it per value, plus
    the CEPT country ranges under "cept"."""
    data = _merge(_read(path), overrides or {})
    data["cept"] = cept_frequencies.load()
    return data


def _ranges(value: Any) -> tuple[tuple[float, float], ...]:
    """[lo, hi] or [[lo, hi], ...] (the config may use either) as sorted ranges."""
    items = value if value and isinstance(value[0], (list, tuple)) else [value]
    return tuple(sorted((float(lo), float(hi)) for lo, hi in items))


def _cept_band_edges(country: str | None, data: dict[str, Any]) -> dict[str, tuple[tuple[float, float], ...]]:
    """CEPT ranges of `country` grouped by band, touching ranges joined (the source splits
    e.g. UK 70 cm into 430-432 and 432-440 by licence class)."""
    by_band: dict[str, list[tuple[float, float]]] = {}
    for lo, hi in sorted((data.get("cept") or {}).get(country or "", [])):
        band = _band_for((lo + hi) / 2)
        if band == "unknown":
            continue
        ranges = by_band.setdefault(band, [])
        if ranges and lo <= ranges[-1][1]:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], hi))
        else:
            ranges.append((lo, hi))
    return {band: tuple(ranges) for band, ranges in by_band.items()}


def _section(data: dict[str, Any], section: str, key: Any) -> dict[str, Any]:
    entries = data.get(section) or {}
    # YAML gives region keys as int; a hand-written config may quote them.
    return entries.get(key) or entries.get(str(key)) or {}


def for_country(country: str | None, data: dict[str, Any]) -> Bandplan:
    country_entry = _section(data, "countries", country) if country else {}
    region = int(country_entry.get("region") or DEFAULT_REGION)
    region_entry = _section(data, "regions", region)
    values: dict[str, dict] = {}
    for name in _FIELDS:
        values[name] = {**(region_entry.get(name) or {}), **(country_entry.get(name) or {})}
    band_edges = {band: _ranges(value) for band, value in (region_entry.get("band_edges") or {}).items()}
    band_edges.update(_cept_band_edges(country, data) if country_entry else {})
    band_edges.update({band: _ranges(value) for band, value in (country_entry.get("band_edges") or {}).items()})
    return Bandplan(
        region=region,
        country=country if country_entry else None,
        band_edges=band_edges,
        call={band: float(mhz) for band, mhz in values["call"].items()},
        dv_call={band: float(mhz) for band, mhz in values["dv_call"].items()},
        aprs={band: float(mhz) for band, mhz in values["aprs"].items()},
        repeater_shifts={
            band: tuple((float(lo), float(hi), float(shift)) for lo, hi, shift in ranges)
            for band, ranges in values["repeater_shifts"].items()
        },
    )


def country_for_callsign(callsign: str) -> str | None:
    """Country of an operator callsign, portable forms included: "OE/DB9CR" operates in
    Austria (the shorter part before the slash is the prefix), "DB9CR/P" in Germany."""
    parts = [part for part in callsign.strip().upper().split("/") if part]
    if not parts:
        return None
    if len(parts) > 1 and len(parts[0]) < len(parts[1]):
        home = parts[0] + "1A" if parts[0][-1:].isalpha() else parts[0] + "A"
        return country_from_station_callsign(home)
    return country_from_station_callsign(parts[0])


def for_callsign(callsign: str, data: dict[str, Any]) -> Bandplan:
    return for_country(country_for_callsign(callsign), data)


@functools.lru_cache(maxsize=1)
def _shipped() -> dict[str, Any]:
    return load()


@functools.lru_cache(maxsize=None)
def shipped_for_country(country: str | None) -> Bandplan:
    """`country`'s plan from the shipped data only - for cleaning repeater source data,
    which runs before (and independent of) any codeplug's config."""
    return for_country(country, _shipped())


def default() -> Bandplan:
    """Region 1 from the shipped data - for code paths without a configured codeplug."""
    return shipped_for_country(None)


def config_defaults(
    overrides: dict[str, Any] | None, callsigns: list[str], path: Path = DEFAULT_PATH
) -> dict[str, Any]:
    """Owner: the band plans in use belong in the config file, added where missing, so they
    can be seen and edited there. Returns `overrides` with the shipped entry of every
    callsign's country and of its region filled in value by value - a value already in the
    config is never touched. Only the data file's own values: CEPT-derived band edges stay
    out, otherwise config_overrides() would report them as user edits."""
    shipped = _read(path)
    result = copy.deepcopy(overrides or {})
    for country in dict.fromkeys(filter(None, map(country_for_callsign, callsigns))):
        entry = _section(shipped, "countries", country)
        if not entry:
            continue
        region = int(entry.get("region") or DEFAULT_REGION)
        for section, key, source in (
            ("countries", country, entry),
            ("regions", region, _section(shipped, "regions", region)),
        ):
            entries = result.setdefault(section, {})
            target = entries.get(key) if key in entries else entries.get(str(key))
            if target is None:
                entries[key] = target = {}
            for name, value in source.items():
                if name == "repeater_shifts":
                    # Only cleans repeater source data, which always uses the shipped plan
                    # (shipped_for_country()) - a copy in the config would have no effect.
                    continue
                if isinstance(value, dict):
                    existing = target.get(name)
                    if existing is None:
                        existing = target[name] = {}
                    if not isinstance(existing, dict):
                        continue  # hand-written odd shape: leave it to the user
                    for band, item in value.items():
                        existing.setdefault(band, copy.deepcopy(item))
                else:
                    target.setdefault(name, copy.deepcopy(value))
    return result


def config_overrides(overrides: dict[str, Any] | None, path: Path = DEFAULT_PATH) -> list[dict[str, Any]]:
    """One i18n.message() per value the config's "bandplans:" section adds or changes
    against the shipped data, e.g. "countries/Mexico/aprs/2m: 144.390 (new)" - rendered in
    English for the generation log, in the GUI language for the GUI's warning."""
    shipped = _read(path)
    lines = []
    for section in ("regions", "countries"):
        for key, entry in ((overrides or {}).get(section) or {}).items():
            base = _section(shipped, section, key)
            for name, value in (entry or {}).items():
                items = value.items() if isinstance(value, dict) else [(None, value)]
                for band, item in items:
                    old = (base.get(name) or {}).get(band) if band is not None else base.get(name)
                    if old == item or (isinstance(old, list) and list(old) == list(item or [])):
                        continue
                    where = "/".join(str(p) for p in (section, key, name, band) if p is not None)
                    if old is None:
                        lines.append(i18n.message("{where}: {value} (neu)", where=where, value=item))
                    else:
                        lines.append(i18n.message("{where}: {value} (statt {old})", where=where, value=item, old=old))
    return lines
