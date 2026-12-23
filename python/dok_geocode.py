"""Maintenance tool: refines the DOK positions in data/DARC-DOK.yaml from a GeoNames
country dump (https://download.geonames.org/export/dump/DE.zip, CC BY 4.0).

Why: the file's own `locator` is a 6-character square (about 6 x 4.6 km) around the town's
postal-code mean. Two Ortsverbaende in neighbouring towns (A10 Mannheim / K06 Ludwigshafen)
can fall into the same square, get the same position and then share one Voronoi site -
one of them got every channel, the other none (DECISIONS #533). The town's own GeoNames
point separates them.

Only a name match close to the old position is taken (`_MAX_KM`): the old square already
says where the OV is, the match only sharpens it - a same-named village far away can never
move an OV. No match: the entry keeps its square, nothing is guessed. A district OV
("Hamburg-Eilbek", "Köln-Deutz") needs the district itself - see geocode().

Writes `lat`/`lon`/`koordinate_quelle` after each entry's `locator` line, text-level so the
hand-curated rest of the file keeps its formatting; the locator is recomputed from the new
point. Run: python python/dok_geocode.py PATH/TO/DE.txt"""

from __future__ import annotations

import math
import re
import sys
import unicodedata
from pathlib import Path

import ov_frequenzen
from repeaters import _maidenhead

# GeoNames populated places; historical/abandoned/destroyed ones are no meeting place.
_SKIP_CODES = {"PPLH", "PPLQ", "PPLW", "PPLCH"}
# A match must lie near the old point: the square's own half-diagonal is ~3.8 km, and an
# editorially placed OV (Warnemünde at Rostock) or a district of a big city lies further
# from the town's postal-code mean.
_MAX_KM = 15.0
_CITY_POPULATION = 100_000
_CARDINAL = {"nord", "sud", "ost", "west", "land", "stadt", "nordost", "nordwest", "sudost", "sudwest"}


def _norm(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.replace("ß", "ss")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    dlat = math.radians(b[0] - a[0])
    dlon = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 6371.0 * math.hypot(dlat, dlon)


def load_places(path: Path) -> dict[str, list[tuple[float, float, int, str, str]]]:
    """norm name -> [(lat, lon, population, geonameid, name)] of populated places."""
    places: dict[str, list[tuple[float, float, int, str, str]]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 15 or cols[6] != "P" or cols[7] in _SKIP_CODES:
                continue
            entry = (float(cols[4]), float(cols[5]), int(cols[14] or 0), cols[0], cols[1])
            names = {_norm(cols[1]), _norm(cols[2])} | {_norm(alt) for alt in cols[3].split(",") if alt}
            for name in names - {""}:
                places.setdefault(name, []).append(entry)
    return places


def _nearest_match(query: str, old: tuple[float, float], places) -> tuple[float, float, int, str, str] | None:
    near = [place for place in places.get(query, ()) if _km(old, place[:2]) <= _MAX_KM]
    return max(near, key=lambda p: (p[2], -_km(old, p[:2]))) if near else None


def geocode(ortsverband: str, old: tuple[float, float], places) -> tuple[float, float, str, str] | None:
    """The refined point, or None to keep the old square.

    - The full name first ("Sulzbach-Rosenberg", "Bad Segeberg", "Prenzlauer Berg 1").
    - A cardinal suffix ("Bochum-Ost", "Köln-Nord") keeps the old point: it was placed off
      the town centre on purpose (method "richtungssektor"), the town point would put it
      back onto the main OV.
    - "City-District" with a city of 100,000+ inhabitants: the district or nothing - the
      city centre would again coincide with the city's main OV.
    - Twin towns ("Kamen-Unna"): the midpoint of both towns, only if both are found."""
    base = re.sub(r"\s+\d+$", "", ortsverband.split("/")[0]).strip()
    full = _nearest_match(_norm(base), old, places)
    if full:
        return full[0], full[1], full[3], full[4]
    parts = [part for part in re.split(r"[-\s]+", base) if part]
    if len(parts) < 2 or _norm(parts[-1]) in _CARDINAL:
        return None
    first, rest = parts[0], " ".join(parts[1:])
    town = _nearest_match(_norm(first), old, places)
    second = _nearest_match(_norm(rest), old, places)
    if town and town[2] >= _CITY_POPULATION:
        return (second[0], second[1], second[3], second[4]) if second else None
    if town and second:
        return (town[0] + second[0]) / 2, (town[1] + second[1]) / 2, f"{town[3]}+{second[3]}", f"{town[4]} / {second[4]}"
    return None


def main(dump: str, yaml_path: Path = ov_frequenzen.DEFAULT_PATH) -> None:
    places = load_places(Path(dump))
    lines = yaml_path.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    ortsverband = ""
    found = missed = 0
    for line in lines:
        if line.startswith("  lat: ") or line.startswith("  lon: ") or line.startswith("  koordinate_quelle: "):
            continue  # rewritten below, so a rerun replaces instead of duplicating
        if line.startswith("  Ortsverband: "):
            ortsverband = line.split(": ", 1)[1].strip().strip("'\"")
        if line.startswith("  locator: "):
            old = ov_frequenzen.maidenhead_to_latlon(line.split(": ", 1)[1].strip())
            match = geocode(ortsverband, old, places) if old else None
            if match:
                lat, lon, geoname_id, name = match
                out += [
                    f"  locator: {_maidenhead(lat, lon)}", f"  lat: {lat:.5f}", f"  lon: {lon:.5f}",
                    f"  koordinate_quelle: GeoNames {geoname_id} ({name})",
                ]
                found += 1
                continue
            missed += 1
        out.append(line)
    yaml_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Refined {found} DOK positions from GeoNames, {missed} kept their locator square.")


if __name__ == "__main__":
    main(sys.argv[1])
