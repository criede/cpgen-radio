"""Reads ovfrequenzen.yaml (German DARC "Ortsverband" round-table/"Vereinsfrequenz" list)
into one OvChannelSpec per populated band per entry. Pure parsing only - no network access -
so cpgen.py's _load_ov_channels() geocodes each entry's city (via geoapi_world.py) before
handing the result to codeplug._build_ov_channels(), keeping codeplug.py itself free of any
live API dependency, same as every other data source in this project.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from brandmeister import ascii_safe_name

# sys._MEIPASS (set only by a PyInstaller-frozen build - see build_portable.py) is where
# --add-data bundles this file; Path(__file__).parent is the right fallback for a normal
# source checkout, where this file and ovfrequenzen.yaml really do sit side by side.
DEFAULT_PATH = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "ovfrequenzen.yaml"

# (low MHz, high MHz, band label) - matches repeaters.BANDS' own 2m/70cm/23cm labels, so an
# OV frequency's computed band lines up with AnytoneModel.bands/OpenGD77Model.bands
# filtering. Computed from the frequency itself rather than trusted from the YAML file's own
# "70cm_Frequenz" key - the file has at least one clear mislabel (Heidelberg's
# "70cm_Frequenz" is 145.625 MHz, actually 2m), so the key names in ovfrequenzen.yaml are
# only ever used to know which cell to read - never as the band label itself.
_BAND_RANGES = [
    (144.0, 148.0, "2m"),
    (420.0, 450.0, "70cm"),
    (1240.0, 1300.0, "23cm"),
]

# (low MHz, high MHz) FM (/DV on 23cm) repeater input/output segments per the official
# IARU Region 1 / DARC bandplan for Germany - an OV frequency falling in one of these is
# skipped by load(), since it's a repeater channel, not the simplex/calling frequency an OV
# round-table net actually uses (one real example this catches: Konstanz's listed
# "2m_Frequenz" of 145.600 MHz is the very first channel of the 2m repeater-output segment).
# Deliberately excludes the separate "PR Duplex Digipeater" segments on 70cm/23cm - a
# different (packet-radio) service an OV round-table frequency would never actually use.
# Sources: a DARC amateur-radio-course bandplan handout (2m: "FM-Relais Eingabe/Ausgabe"
# 145.000-145.1875/145.600-145.7875 MHz; 70cm: "FM Relais Ein/Aus" 431.050-431.825/
# 438.650-439.425 MHz) and DARC's own 23cm bandplan PDF (23cm: "FM/DV Relaisausgabe(n)/
# -eingaben" 1242.025-1242.700, 1270.025-1270.700 and 1298.025-1298.975 MHz).
_REPEATER_SEGMENTS = [
    (145.000, 145.1875),
    (145.600, 145.7875),
    (431.050, 431.825),
    (438.650, 439.425),
    (1242.025, 1242.700),
    (1270.025, 1270.700),
    (1298.025, 1298.975),
]


def _is_repeater_frequency(frequency_mhz: float) -> bool:
    return any(low <= frequency_mhz <= high for low, high in _REPEATER_SEGMENTS)

# Kfz-Kennzeichen for an Ortsverband's city, used in the channel name in place of the city
# name (see channel_label()) - "wenn existent" (only if one exists): a city listed here has
# its own official district license-plate code; one absent (e.g. Marktredwitz, Vaterstetten,
# Griesheim, Idar-Oberstein, Detmold, Backnang, Schwieberdingen - all part of a larger
# Landkreis with no plate of their own, and not confirmed otherwise) falls back to the
# Ortsverband name itself rather than guessing. Keyed by the base city name after
# _normalize_ov_city() strips a "-Süd"/"-Nord"/"-Ost"/"-West"/"-Land"/trailing-number
# suffix; Berlin's districts and "Saxonia Dresden" (a club nickname, not a suffix) are
# listed by their exact, unnormalized Ortsverband name instead.
KFZ_KENNZEICHEN: dict[str, str] = {
    "Charlottenburg": "B", "Kreuzberg": "B", "Neukölln": "B", "Reinickendorf": "B", "Zehlendorf": "B",
    "Saxonia Dresden": "DD",
    "Konstanz": "KN", "Bruchsal": "BR", "Baden-Baden": "BAD", "Heidelberg": "HD", "Karlsruhe": "KA",
    "Mannheim": "MA", "Pforzheim": "PF", "Fürth": "FÜ", "Ansbach": "AN", "Aschaffenburg": "AB",
    "Bamberg": "BA", "Bayreuth": "BT", "Kulmbach": "KU", "Erlangen": "ER", "Hof": "HO",
    "Schweinfurt": "SW", "Würzburg": "WÜ", "München": "M", "Rosenheim": "RO", "Nürnberg": "N",
    "Hamburg": "HH", "Lübeck": "HL", "Lüneburg": "LG", "Darmstadt": "DA", "Frankfurt": "F",
    "Kassel": "KS", "Aachen": "AC", "Bonn": "BN", "Köln": "K", "Braunschweig": "BS",
    "Hannover": "H", "Wolfsburg": "WOB", "Bremen": "HB", "Oldenburg": "OL", "Mainz": "MZ",
    "Neuwied": "NR", "Trier": "TR", "Duisburg": "DU", "Essen": "E", "Flensburg": "FL",
    "Kiel": "KI", "Bielefeld": "BI", "Münster": "MS", "Dortmund": "DO", "Hamm": "HAM",
    "Esslingen": "ES", "Stuttgart": "S", "Saarbrücken": "SB", "Düsseldorf": "D", "Krefeld": "KR",
    "Dresden": "DD", "Leipzig": "L", "Augsburg": "A", "Regensburg": "R", "Halle": "HAL",
    "Erfurt": "EF", "Potsdam": "P",
}

_CITY_SUFFIX_RE = re.compile(r"[- ](Süd|Nord|Ost|West|Land|\d+)$")
_FREQUENCY_COLUMNS = ["2m_Frequenz", "70cm_Frequenz", "23cm_Frequenz"]

# An Ortsverband name generic suffix-stripping (_normalize_ov_city()) can't reduce to its
# real city on its own - a club-nickname prefix rather than a district suffix.
_CITY_NAME_OVERRIDES = {"Saxonia Dresden": "Dresden"}


def _normalize_ov_city(name: str) -> str:
    return _CITY_SUFFIX_RE.sub("", name).strip()


def resolve_city_name(ortsverband: str) -> str:
    """The real, geocodable place name for an Ortsverband - _CITY_NAME_OVERRIDES first (for
    a club-nickname prefix generic suffix-stripping can't handle, e.g. "Saxonia Dresden" ->
    "Dresden"), else _normalize_ov_city() (strips a "-Süd"/"-Nord"/"-Ost"/"-West"/"-Land"/
    trailing-number district suffix, e.g. "Nürnberg-Süd" -> "Nürnberg", "Erfurt 1" ->
    "Erfurt"), else the name as given - already geocodable as-is for most entries, including
    a Berlin district like "Charlottenburg" (a real, independently-recognized place name).
    Used for geocoding (see cpgen.py's _load_ov_channels()); channel_label()'s own
    KFZ_KENNZEICHEN lookup uses the same resolution, but always falls back to the *original*
    Ortsverband name (not this resolved one) when no plate is found, since the two only need
    to agree on which Kennzeichen to use, not on the displayed label."""
    return _CITY_NAME_OVERRIDES.get(ortsverband) or _normalize_ov_city(ortsverband)


def _band_for(frequency_mhz: float) -> str | None:
    for low, high, label in _BAND_RANGES:
        if low <= frequency_mhz <= high:
            return label
    return None


def channel_label(dok: str, ortsverband: str) -> str:
    """"OV-<DOK> <Kennzeichen>" if the OV's city has its own Kfz-Kennzeichen
    (KFZ_KENNZEICHEN), else "OV-<DOK> <Ortsverband>" - transliterated to ASCII
    (ascii_safe_name()), since German city names routinely carry umlauts
    codeplug.sanitize_channel_name() would otherwise just drop. The "OV-" prefix marks
    these as DARC Ortsverband round-table channels, distinguishing them at a glance from a
    real repeater or the CALL/APRS calling channels. The caller
    (codeplug._build_ov_channels()) sanitizes/truncates this further to fit the device's
    own channel-name limits."""
    kennzeichen = KFZ_KENNZEICHEN.get(ortsverband) or KFZ_KENNZEICHEN.get(resolve_city_name(ortsverband))
    label = kennzeichen or ortsverband
    return f"OV-{dok} {ascii_safe_name(label, label)}"


@dataclass
class OvChannelSpec:
    """One (Ortsverband, band) channel to generate - see load(). `latitude`/`longitude` are
    filled in afterward by cpgen.py's _load_ov_channels(), once the Ortsverband's city has
    been geocoded - None here means "not yet resolved"."""

    dok: str
    ortsverband: str
    band: str
    frequency: float
    latitude: float | None = None
    longitude: float | None = None


def load(path: Path | str = DEFAULT_PATH) -> list[OvChannelSpec]:
    """Parse ovfrequenzen.yaml's "ortsverbaende:" list into one OvChannelSpec per populated
    band per entry - a "<freq1> / <freq2>" cell becomes two specs, sharing the same DOK/
    Ortsverband. A band left empty ("" - see the file's own "hinweise.note": "Leer = nicht
    verfügbar") is skipped, as is a value that isn't parseable as a frequency once a
    trailing "R" (the file's own "R = Relais" marker - not currently used by any entry, but
    handled defensively) is stripped. A frequency landing in a known FM repeater
    input/output segment (_REPEATER_SEGMENTS) is skipped too - an OV entry is meant to be a
    round-table/calling frequency, not a repeater channel."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    specs: list[OvChannelSpec] = []
    for entry in data.get("ortsverbaende") or []:
        dok = str(entry.get("DOK") or "").strip()
        ortsverband = str(entry.get("Ortsverband") or "").strip()
        if not dok or not ortsverband:
            continue
        for column in _FREQUENCY_COLUMNS:
            raw = entry.get(column)
            if not raw:
                continue
            for part in str(raw).split("/"):
                part = part.strip().rstrip("Rr").strip()
                if not part:
                    continue
                try:
                    frequency = float(part)
                except ValueError:
                    continue
                band = _band_for(frequency)
                if band is None:
                    continue
                if _is_repeater_frequency(frequency):
                    continue
                specs.append(OvChannelSpec(dok=dok, ortsverband=ortsverband, band=band, frequency=frequency))
    return specs
