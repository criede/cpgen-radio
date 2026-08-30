"""Reads DARC-DOK.yaml (a DARC "Ortsverband" list: DOK, name, district, a Maidenhead
locator, and - for the minority with one documented - a round-table/"Trefffrequenz") into
an OvSite per Ortsverband and an OvChannelSpec per real round-table frequency. Pure parsing
only - no network access at all: each entry's own "locator" field (a 4- or 6-character
Maidenhead grid locator, e.g. "JN47oq") is converted straight to latitude/longitude by
maidenhead_to_latlon() below, so - unlike the file's earlier revisions - nothing here ever
needs geocoding an Ortsverband's city through a live API. codeplug.py stays free of any live
API dependency for OV data this way, same as every other data source in this project. An
entry with no "locator" at all, or one that doesn't parse, simply gets `latitude`/
`longitude` left at None - see OvSite's own docstring for what that means downstream.

Unlike the older, smaller ovfrequenzen.yaml this file replaces (a flat "<band>_Frequenz"
column per entry, ~70 entries, band inferred from the frequency's own value since the
column name itself was occasionally wrong), DARC-DOK.yaml is both far larger (982
Ortsverbände) and self-describing: each entry already carries its own real "Distrikt",
"status", a "locator", and a "frequenzen:" list where each real frequency states its own
"band" and "typ" ("trefffrequenz" for an OV's own round-table/calling frequency, "relais"/
"simplex" for other kinds this file also tracks but which are not that) directly - no need
to infer either from the frequency value any more.

Every Ortsverband becomes an OvSite regardless of whether it has a documented frequency at
all (most don't yet - see the file's own "meta: qualitaet" note) - a Voronoi-zone
tessellation needs every real Ortsverband's own location as a site, not just the minority
with a documented Trefffrequenz (see codeplug._build_ov_voronoi_zones()). Only a
"trefffrequenz"-typed entry becomes an OvChannelSpec, i.e. an actual channel to generate.
Each OvSite also carries its own "Distrikt" (one of the 24 DARC Distrikte, e.g. "Baden") -
used for a second, coarser Voronoi tessellation over Distrikt centroids (see
codeplug._build_ov_distrikt_zones()) and to group config_gui.py's per-OV zone checkboxes.
"""

from __future__ import annotations

import sys
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from brandmeister import ascii_safe_name

# sys._MEIPASS (set only by a PyInstaller-frozen build - see build_portable.py) is where
# --add-data bundles this file; Path(__file__).parent is the right fallback for a normal
# source checkout, where this file and DARC-DOK.yaml really do sit side by side.
DEFAULT_PATH = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "DARC-DOK.yaml"

# The only bands repeaters.BANDS/AnytoneModel.bands/OpenGD77Model.bands actually recognize -
# an entry naming any other band string (shouldn't happen, but the file is hand-curated) is
# simply skipped, same "can't place it, don't guess" reasoning used elsewhere.
_KNOWN_BANDS = {"2m", "70cm", "23cm"}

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

# An Ortsverband name generic suffix-stripping (_normalize_ov_city()) can't reduce to its
# real city on its own - a club-nickname prefix rather than a district suffix.
_CITY_NAME_OVERRIDES = {"Saxonia Dresden": "Dresden"}


def _normalize_ov_city(name: str) -> str:
    return _CITY_SUFFIX_RE.sub("", name).strip()


def resolve_city_name(ortsverband: str) -> str:
    """The real place name for an Ortsverband - _CITY_NAME_OVERRIDES first (for a
    club-nickname prefix generic suffix-stripping can't handle, e.g. "Saxonia Dresden" ->
    "Dresden"), else _normalize_ov_city() (strips a "-Süd"/"-Nord"/"-Ost"/"-West"/"-Land"/
    trailing-number district suffix, e.g. "Nürnberg-Süd" -> "Nürnberg", "Erfurt 1" ->
    "Erfurt"), else the name as given. Used only by channel_label()'s own KFZ_KENNZEICHEN
    lookup below (coordinates come from each entry's own "locator" field - see load()/
    maidenhead_to_latlon() - not from this name at all) - falls back to the *original*
    Ortsverband name (not this resolved one) when no plate is found, since the two only need
    to agree on which Kennzeichen to use, not on the displayed label."""
    return _CITY_NAME_OVERRIDES.get(ortsverband) or _normalize_ov_city(ortsverband)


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


def zone_label(dok: str, ortsverband: str) -> str:
    """An OV zone's full source name, leaving device-specific truncation to its caller.

    Unlike the compact round-table channel label above, a zone name should remain human-
    readable and must therefore not replace its Ortsverband with a Kfz abbreviation.
    """
    return f"OV-{dok} {ascii_safe_name(ortsverband, ortsverband)}"


@dataclass
class OvSite:
    """One DARC Ortsverband's own identity/location - every active entry in DARC-DOK.yaml
    becomes one of these, regardless of whether it has any documented round-table
    frequency (see OvChannelSpec for that). `latitude`/`longitude` are set directly by
    load() below, from the entry's own "locator" field (maidenhead_to_latlon()) - None here
    means the entry had no locator at all, or an unparseable one, so this site simply takes
    no part in any Voronoi tessellation ("wenn keine Koordinaten in der Datei sind, dann
    lässt man die Zone weg", explicitly requested - see codeplug._build_ov_voronoi_zones()'s
    own `sites` dict, built only from entries with a resolved coordinate). `distrikt` (the
    file's own "Distrikt" field, e.g. "Baden") groups sites for
    codeplug._build_ov_distrikt_zones()'s own, coarser Distrikt-level tessellation."""

    dok: str
    ortsverband: str
    distrikt: str = ""
    latitude: float | None = None
    longitude: float | None = None


@dataclass
class OvChannelSpec:
    """One (Ortsverband, band) round-table channel to generate - see load(). `latitude`/
    `longitude` are set directly by load() below, from the same "locator" field its own
    OvSite uses (maidenhead_to_latlon()) - None here means no channel-worthy coordinate
    could be resolved, same reasoning as OvSite's own docstring."""

    dok: str
    ortsverband: str
    band: str
    frequency: float
    latitude: float | None = None
    longitude: float | None = None


def maidenhead_to_latlon(locator: str) -> tuple[float, float] | None:
    """Converts a Maidenhead grid locator (e.g. "JN47oq", 6 characters - a 4-character one
    like "JN47" also works, just coarser) to (latitude, longitude) - the center of the cell
    the locator identifies, since a locator names an area, not a point. Field (first 2
    letters, A-R, case-insensitive) is 20°lon x 10°lat; square (next 2 digits, 0-9) divides
    a field into 2°lon x 1°lat cells; subsquare (last 2 letters, A-X, case-insensitive, only
    for a 6-character locator) further divides a square into 24x24 cells of 5'lon x 2.5'lat
    each. Returns None for anything that isn't a well-formed 4- or 6-character locator
    (wrong length, a field/subsquare letter out of range, a square character that isn't a
    digit) - "can't place it, don't guess" beats trusting a malformed value blindly; a
    caller (load() below) leaves the matching OvSite/OvChannelSpec's own latitude/longitude
    at None in that case, which every downstream Voronoi/geo computation already treats as
    "no site here" (see e.g. codeplug._build_ov_voronoi_zones()'s own `sites` dict, built
    only from entries with a resolved coordinate)."""
    if len(locator) not in (4, 6):
        return None
    locator = locator.upper()
    try:
        field_lon = ord(locator[0]) - ord("A")
        field_lat = ord(locator[1]) - ord("A")
        square_lon = int(locator[2])
        square_lat = int(locator[3])
    except (ValueError, IndexError):
        return None
    if not (0 <= field_lon < 18 and 0 <= field_lat < 18):
        return None
    lon = -180.0 + field_lon * 20 + square_lon * 2
    lat = -90.0 + field_lat * 10 + square_lat * 1
    if len(locator) == 6:
        try:
            subsquare_lon = ord(locator[4]) - ord("A")
            subsquare_lat = ord(locator[5]) - ord("A")
        except IndexError:
            return None
        if not (0 <= subsquare_lon < 24 and 0 <= subsquare_lat < 24):
            return None
        # Center of the 5'lon x 2.5'lat subsquare cell (a square's own 2°lon x 1°lat span
        # divided into 24 parts each way): the subsquare's own lower-left corner plus half
        # a subsquare cell's width/height.
        lon += subsquare_lon * (2 / 24) + (1 / 24)
        lat += subsquare_lat * (1 / 24) + (1 / 48)
    else:
        # No subsquare at all - center of the whole 2°lon x 1°lat square instead.
        lon += 1.0
        lat += 0.5
    return lat, lon


def load(path: Path | str = DEFAULT_PATH) -> tuple[list[OvSite], list[OvChannelSpec]]:
    """Parse DARC-DOK.yaml's "ortsverbaende:" list into (one OvSite per active Ortsverband,
    one OvChannelSpec per "trefffrequenz"-typed frequency entry among them - a "relais"/
    "simplex"-typed one, also tracked in this file but not an OV's own round-table/calling
    frequency, is skipped). An Ortsverband with `status` other than "aktiv" is skipped
    entirely, from both lists (none exist in the file as of this writing, but the field is
    real and handled defensively); one with no "frequenzen:" at all, or none of them
    "trefffrequenz"-typed, still becomes an OvSite (a real, existing Ortsverband - see
    OvSite's own docstring for why a site doesn't need a channel to be one) just with no
    matching OvChannelSpec. A "band" this codebase doesn't recognize (repeaters.BANDS'
    2m/70cm/23cm) is skipped defensively - shouldn't happen in a hand-curated file, but
    "can't place it, don't guess" beats trusting an unrecognized value blindly.

    Each entry's own "locator" field is converted to (latitude, longitude) once
    (maidenhead_to_latlon()) and applied to both its OvSite and every OvChannelSpec built
    from it - no separate geocoding step, unlike this file's earlier revisions. An entry
    with no "locator" at all, or one maidenhead_to_latlon() can't parse, still produces an
    OvSite/OvChannelSpec (same "still a real, existing Ortsverband" reasoning as the
    frequenzen case above) - just with `latitude`/`longitude` left at None, which every
    downstream Voronoi/geo computation already treats as "no site here"."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    sites: list[OvSite] = []
    specs: list[OvChannelSpec] = []
    for entry in data.get("ortsverbaende") or []:
        dok = str(entry.get("DOK") or "").strip()
        ortsverband = str(entry.get("Ortsverband") or "").strip()
        if not dok or not ortsverband:
            continue
        if str(entry.get("status") or "").strip().lower() != "aktiv":
            continue
        distrikt = str(entry.get("Distrikt") or "").strip()
        coordinates = maidenhead_to_latlon(str(entry.get("locator") or "").strip())
        latitude, longitude = coordinates if coordinates else (None, None)
        sites.append(OvSite(dok=dok, ortsverband=ortsverband, distrikt=distrikt, latitude=latitude, longitude=longitude))
        for freq_entry in entry.get("frequenzen") or []:
            if str(freq_entry.get("typ") or "").strip().lower() != "trefffrequenz":
                continue
            band = str(freq_entry.get("band") or "").strip()
            if band not in _KNOWN_BANDS:
                continue
            frequency = freq_entry.get("frequenz_mhz")
            if not isinstance(frequency, (int, float)):
                continue
            specs.append(OvChannelSpec(
                dok=dok, ortsverband=ortsverband, band=band, frequency=float(frequency),
                latitude=latitude, longitude=longitude,
            ))
    return sites, specs


def all_distrikte(sites: list[OvSite]) -> list[str]:
    """Every distinct, non-empty `OvSite.distrikt` among `sites`, sorted - the 24 DARC
    Distrikte (e.g. "Baden", "Berlin", ...), used only by config_gui.py to populate its
    per-Distrikt bulk-toggle picker; codeplug._build_ov_distrikt_zones() derives the same
    grouping itself directly from `sites` rather than calling this."""
    return sorted({site.distrikt for site in sites if site.distrikt})
