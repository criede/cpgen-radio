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
with a documented Trefffrequenz (see codeplug._build_dok_voronoi_zones()). Only a
"trefffrequenz"-typed entry becomes an OvChannelSpec, i.e. an actual channel to generate.
Each OvSite also carries its own "Distrikt" (one of the 24 DARC Distrikte, e.g. "Baden") -
used for a second, coarser Voronoi tessellation over Distrikt centroids (see
codeplug._build_dok_distrikt_zones()) and to group config_gui.py's per-OV zone checkboxes.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from brandmeister import ascii_safe_name

# sys._MEIPASS (set only by a PyInstaller-frozen build - see build_portable.py) is where
# --add-data bundles this file at the bundle root; in a normal source checkout this module
# lives in python/, so the fallback goes up to the repo root and into data/, where
# DARC-DOK.yaml actually sits.
DEFAULT_PATH = Path(getattr(sys, "_MEIPASS", None) or (Path(__file__).resolve().parent.parent / "data")) / "DARC-DOK.yaml"

# The only bands repeaters.BANDS/AnytoneModel.bands/OpenGD77Model.bands actually recognize -
# an entry naming any other band string (shouldn't happen, but the file is hand-curated) is
# simply skipped, same "can't place it, don't guess" reasoning used elsewhere.
_KNOWN_BANDS = {"2m", "70cm", "23cm"}

OV_NAME_MARKER = "-"


def channel_label(dok: str, ortsverband: str) -> str:
    """An OV channel's compactly marked source name, leaving truncation to its caller."""
    return OV_NAME_MARKER + zone_label(dok, ortsverband)


def zone_label(dok: str, ortsverband: str) -> str:
    """An OV zone's full source name, leaving device-specific truncation to its caller.

    The OV marker is added by the caller so zone and channel paths can each add it exactly
    once. DOK and source name deliberately have no separating space to preserve characters.
    """
    return f"{dok}{ascii_safe_name(ortsverband, ortsverband)}"


@dataclass
class OvSite:
    """One DARC Ortsverband's own identity/location - every active entry in DARC-DOK.yaml
    becomes one of these, regardless of whether it has any documented round-table
    frequency (see OvChannelSpec for that). `latitude`/`longitude` are set directly by
    load() below, from the entry's own "locator" field (maidenhead_to_latlon()) - None here
    means the entry had no locator at all, or an unparseable one, so this site simply takes
    no part in any Voronoi tessellation ("wenn keine Koordinaten in der Datei sind, dann
    lässt man die Zone weg", explicitly requested - see codeplug._build_dok_voronoi_zones()'s
    own `sites` dict, built only from entries with a resolved coordinate). `distrikt` (the
    file's own "Distrikt" field, e.g. "Baden") groups sites for
    codeplug._build_dok_distrikt_zones()'s own, coarser Distrikt-level tessellation.

    `territorial` is False for an OV without an area of its own ("ueberoertlich: true" in
    the file - online, school/university and interest-group OVs, DECISIONS #533): it takes
    no part in the Voronoi tessellation, so it takes no area from the local OVs, and shares
    the cell of the nearest territorial OV instead (codeplug._dok_group_data())."""

    dok: str
    ortsverband: str
    distrikt: str = ""
    latitude: float | None = None
    longitude: float | None = None
    territorial: bool = True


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
    each, and an 8-character locator's last 2 digits (qdmr's channel location) divide that into
    10x10. Returns None for anything that isn't a well-formed 4-, 6- or 8-character locator
    (wrong length, a field/subsquare letter out of range, a square character that isn't a
    digit) - "can't place it, don't guess" beats trusting a malformed value blindly; a
    caller (load() below) leaves the matching OvSite/OvChannelSpec's own latitude/longitude
    at None in that case, which every downstream Voronoi/geo computation already treats as
    "no site here" (see e.g. codeplug._build_dok_voronoi_zones()'s own `sites` dict, built
    only from entries with a resolved coordinate)."""
    if len(locator) not in (4, 6, 8):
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
    if len(locator) >= 6:
        try:
            subsquare_lon = ord(locator[4]) - ord("A")
            subsquare_lat = ord(locator[5]) - ord("A")
        except IndexError:
            return None
        if not (0 <= subsquare_lon < 24 and 0 <= subsquare_lat < 24):
            return None
        # Center of the 5'lon x 2.5'lat subsquare cell (a square's own 2°lon x 1°lat span
        # divided into 24 parts each way), or of its 1/10 x 1/10 cell with 8 characters: the
        # lower-left corner plus half the cell's width/height.
        lon += subsquare_lon * (2 / 24)
        lat += subsquare_lat * (1 / 24)
        if len(locator) == 8:
            if not (locator[6:].isascii() and locator[6:].isdigit()):
                return None
            lon += int(locator[6]) * (2 / 240) + (1 / 240)
            lat += int(locator[7]) * (1 / 240) + (1 / 480)
        else:
            lon += 1 / 24
            lat += 1 / 48
    else:
        # No subsquare at all - center of the whole 2°lon x 1°lat square instead.
        lon += 1.0
        lat += 0.5
    return lat, lon


def latlon_to_maidenhead(latitude: float, longitude: float) -> str:
    """The 8-character locator of a position (qdmr's deg2loc(), opengd77_extension.cc)."""
    # In 1/240 degree of latitude and 1/120 of longitude: the 8-character cell. The epsilon
    # keeps a value on a cell's edge from falling into the cell before it.
    x = min(max(int((longitude + 180) * 120 + 1e-6), 0), 360 * 120 - 1)
    y = min(max(int((latitude + 90) * 240 + 1e-6), 0), 180 * 240 - 1)
    letter = "ABCDEFGHIJKLMNOPQRSTUVWX".__getitem__
    return (
        letter(x // 2400) + letter(y // 2400) + str(x // 240 % 10) + str(y // 240 % 10)
        + letter(x // 10 % 24).lower() + letter(y // 10 % 24).lower() + str(x % 10) + str(y % 10)
    )


def _entry_position(entry: dict) -> tuple[float, float] | None:
    """The entry's town point ("lat"/"lon", from GeoNames via dok_geocode.py) if it has one,
    else the centre of its locator square. The square alone put neighbouring towns such as
    Mannheim and Ludwigshafen onto the same point (DECISIONS #533)."""
    lat, lon = entry.get("lat"), entry.get("lon")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and 47.0 <= lat <= 55.5 and 5.5 <= lon <= 15.5:
        return float(lat), float(lon)
    return maidenhead_to_latlon(str(entry.get("locator") or "").strip())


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
    data = yaml.load(Path(path).read_text(encoding="utf-8"), Loader=yaml.CSafeLoader if hasattr(yaml, "CSafeLoader") else yaml.SafeLoader) or {}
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
        coordinates = _entry_position(entry)
        latitude, longitude = coordinates if coordinates else (None, None)
        sites.append(OvSite(
            dok=dok, ortsverband=ortsverband, distrikt=distrikt, latitude=latitude, longitude=longitude,
            territorial=entry.get("ueberoertlich") is not True,
        ))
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
    per-Distrikt bulk-toggle picker; codeplug._build_dok_distrikt_zones() derives the same
    grouping itself directly from `sites` rather than calling this."""
    return sorted({site.distrikt for site in sites if site.distrikt})
