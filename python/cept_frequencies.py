"""Reads cept-frequencies.yaml - per-country amateur-radio frequency ranges permitted for
at least one CEPT licence class (Full/Novice/Entry, whichever a country actually offers),
extracted from DARC's own compiled "Countries with CEPT Licence" list
(https://www.darc.de/der-club/referate/ausland/funken-im-ausland/cept-laenderliste/,
"current as of" the file's own `current_as_of` key). Used by codeplug._build_geo_zones() to
exclude a candidate relay from a geo-zone's own selection when its RX/input frequency (what
the radio would transmit on) isn't licensed for use in one of the countries the zone covers -
see that function's own docstring.

Extraction (one-off, offline - see the harness scratch script used to produce the checked-in
file, not part of this repo) took each country's own "Operating privileges" table and kept a
band row's frequency range whenever ANY licence-class column after it carried real
power/mode text - "not blank" was used as "permitted under at least one licence class"
rather than trying to attribute each number to a specific column, since column counts and
layouts vary per country (2 or 3 licence classes) - this can't tell an entry-class-only
privilege apart from a HAREC one, which the source document itself doesn't uniformly
guarantee is CEPT-recognized either (see its own "General information" section on Entry
Class licences). This is DARC's own compiled reference, not independently verified here
against each country's primary legislation - same "best-effort, not independently verified"
honesty this project already applies to device capacity numbers (see AGENTS.md).

A country entirely absent from the data (never listed in the source document at all, or one
of the handful of COUNTRY_INFO countries the document simply doesn't cover, e.g. Mexico)
means "no data" - frequency_allowed() then returns True rather than blocking, to avoid a
false positive from a country cpgen just doesn't have real information about. A country
present but with an explicitly EMPTY range list (San Marino, Vatican City - both grant zero
CEPT reciprocal privileges to any licence class at all, confirmed from their own "Short-
term"/"Long-term: No/No/No" rows) instead means "definitely nothing is allowed there" -
frequency_allowed() returns False for every frequency in that case, not "no data"."""

from __future__ import annotations

import functools
import sys
from pathlib import Path

import yaml

from repeaters import FREQUENCY_MATCH_TOLERANCE_MHZ, normalize_country

# See ov_frequenzen.DEFAULT_PATH's own comment: sys._MEIPASS is where a PyInstaller-frozen
# build's --add-data bundles this file; a normal source checkout has it under data/.
DEFAULT_PATH = (
    Path(getattr(sys, "_MEIPASS", None) or (Path(__file__).resolve().parent.parent / "data"))
    / "cept-frequencies.yaml"
)

CeptFrequencyData = dict[str, list[tuple[float, float]]]


def load(path: Path = DEFAULT_PATH) -> CeptFrequencyData:
    """country name (a repeaters.COUNTRY_INFO key) -> list of (start_mhz, end_mhz) ranges
    permitted for at least one CEPT licence class - see the module docstring. Returns {} if
    `path` doesn't exist, same "feature quietly does nothing without its data file" pattern
    ov_frequenzen.DEFAULT_PATH.exists() checks use at their own call sites."""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        raw = yaml.load(f, Loader=yaml.CSafeLoader if hasattr(yaml, "CSafeLoader") else yaml.SafeLoader) or {}
    return {
        country: [(float(lo), float(hi)) for lo, hi in ranges]
        for country, ranges in (raw.get("countries") or {}).items()
    }


@functools.lru_cache(maxsize=1)
def default_data() -> CeptFrequencyData:
    """load() of the bundled file, read once per process; callers must not change it."""
    return load()


def has_data(country: str, data: CeptFrequencyData) -> bool:
    """False where frequency_allowed() answers True only for want of information."""
    return normalize_country(country) in data


def frequency_allowed(country: str, frequency_mhz: float, data: CeptFrequencyData) -> bool:
    """True if `country` (any of the full-name/prefix/ISO-code forms normalize_country()
    accepts) isn't in `data` at all - no information, don't block a candidate relay over it -
    or `frequency_mhz` falls within (± FREQUENCY_MATCH_TOLERANCE_MHZ, the same edge
    tolerance repeaters.py's own RX/TX matching already uses) one of its listed ranges.
    False only when `country` IS in `data` and the frequency matches none of its ranges -
    including a country with an explicitly empty range list (see the module docstring)."""
    ranges = data.get(normalize_country(country))
    if ranges is None:
        return True
    return any(
        lo - FREQUENCY_MATCH_TOLERANCE_MHZ <= frequency_mhz <= hi + FREQUENCY_MATCH_TOLERANCE_MHZ
        for lo, hi in ranges
    )
