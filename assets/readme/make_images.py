"""Draws the README's pictures (terrain, coverage map, zone shapes, route split, DOK cells, data
flow, cross-border route, DOK neighbour zones) in English and
German as SVG and renders each to PNG - PNG because the in-app document viewer
(QTextBrowser) shows it without the SVG plugin. Run: python assets/readme/make_images.py"""

from __future__ import annotations

import math
import os
import importlib.util
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent

TEXT = {
    "en": {
        "you": "You", "you_room": "You - anywhere in your area (geo-zone)", "center": "centre", "radius": "radius", "a": "Repeater A", "a_d": "10 km, behind the ridge", "b": "Repeater B",
        "b_d": "60 km, on a mountain", "ok": "reachable", "no": "blocked by the ridge",
        "ridge": "ridge", "hill": "hill", "zone": "your area = geo-zone", "zone2": "(centre + radius)",
        "in": "inside the zone - always in", "out_ok": "outside, reachable from somewhere in the zone - added",
        "out_no": "outside, hidden from everywhere in the zone - stays out",
        "title_p": "Terrain decides, not distance", "title_m": "Zone = what you reach from there",
        "title_r": "Route Hamburg → Flensburg → Copenhagen, zone name “Copenhagen”", "zname": "COPENHAGEN",
        "hh": "Hamburg", "fl": "Flensburg", "cph": "Copenhagen", "de": "Germany", "dk": "Denmark",
        "p_std": "Default (too big: 3 pieces)", "p_split": "Split by country",
        "p_split2": "(either of the two country options)",
        "l_de": "German 70 cm repeater, input frequency 431.0-431.8 MHz - not allowed in Denmark",
        "l_dk": "Danish repeater, input frequency 432-438 MHz - allowed in both countries",
        "l_out": "left out: this piece is also used in Denmark",
    },
    "de": {
        "you": "Du", "you_room": "Du - irgendwo in deinem Aufenthaltsraum (Geo-Zone)", "center": "Mittelpunkt", "radius": "Radius", "a": "Relais A", "a_d": "10 km, hinter dem Kamm", "b": "Relais B",
        "b_d": "60 km, auf einem Berg", "ok": "erreichbar", "no": "vom Kamm verdeckt",
        "ridge": "Kamm", "hill": "Hügel", "zone": "dein Aufenthaltsraum = Geo-Zone", "zone2": "(Mittelpunkt + Radius)",
        "in": "in der Zone - immer drin", "out_ok": "außen, von irgendwo in der Zone erreichbar - kommt dazu",
        "out_no": "außen, von überall in der Zone verdeckt - bleibt draußen",
        "title_p": "Das Gelände entscheidet, nicht die Entfernung", "title_m": "Zone = was du von dort erreichst",
        "title_r": "Route Hamburg → Flensburg → Kopenhagen, Zonenname „Kopenhagen“", "zname": "KOPENHAGEN",
        "hh": "Hamburg", "fl": "Flensburg", "cph": "Kopenhagen", "de": "Deutschland", "dk": "Dänemark",
        "p_std": "Standard (zu groß: 3 Stücke)", "p_split": "Nach Ländern aufteilen",
        "p_split2": "(eine der beiden Länder-Optionen)",
        "l_de": "Deutsches 70-cm-Relais, Eingabefrequenz 431,0-431,8 MHz - in Dänemark verboten",
        "l_dk": "Dänisches Relais, Eingabefrequenz 432-438 MHz - in beiden Ländern erlaubt",
        "l_out": "weggelassen: dieses Stück wird auch in Dänemark benutzt",
    },
}
FONT = 'font-family="Segoe UI, Helvetica, Arial, sans-serif"'
GREEN, RED, BLUE, INK, ORANGE = "#2e7d32", "#c62828", "#1565c0", "#263238", "#ef6c00"


TEXT["en"].update({
    "gs_title": "Three shapes from the same three points",
    "gs_1": "one point", "gs_1s": "area or waypoints: a circle",
    "gs_2": "area, several points", "gs_2s": "one outline around all points",
    "gs_3": "waypoints", "gs_3s": "a corridor along the legs",
    "in_zone": "in the zone", "not_zone": "not in the zone", "pt": "point",
    "bk_title": "Route Bayreuth → Karlsruhe, radius 25 km",
    "bk_without": "Without a point at Walldorf: the last leg cuts across country",
    "bk_with": "With the point at Walldorf (49.30, 8.66): the corridor follows the road",
    "road": "motorway A9 / A6 / A5", "near_out": "next to the road, but outside the corridor",
    "far": "away from the road",
    "cs_title": "Circle 200 km, “Sort channels by distance to this point”",
    "cs_dense": "Dense region", "cs_sparse": "Sparse region",
    "cs_full": "zone full at {km} km", "cs_kept": "nearest 31 - in the zone (e.g. VR-N76)",
    "cs_drop": "farther - left out",
    "df_title": "From your situation to the codeplug",
    "df_you": "Your configuration", "df_you2": "callsign, radios, where you are,|Ortsverband, trips",
    "df_data": "Public data", "df_data2": "repeater lists, BrandMeister, band plans,|DOK list, terrain",
    "df_1": "Check and merge", "df_1s": "clean records,|sources vote",
    "df_2": "Build zones", "df_2s": "geo, DOK, country, …|+ coverage check",
    "df_3": "Device limits", "df_3s": "too big → refuse,|never cut silently",
    "df_4": "Files per radio", "df_4s": "AnyTone, OpenGD77,|Hytera, VR-N76, qdmr",
    "rs_title": "Route 800 km, 600 channels, on an AnyTone (250 per zone)",
    "rs_piece": "{n} piece", "rs_pieces": "{n} pieces", "rs_km": "of {km} km",
    "rs_fits": "fits", "rs_toobig": "too big", "rs_any": "Hytera (256 per zone): the same - 262 is too many there as well, 4 pieces fit",
    "rs_ch": "channels per 10 km",
    "dv_title": "The area of an Ortsverband: every place belongs to the nearest OV centre",
    "dv_ov": "OV zone: area of one Ortsverband", "dv_dist": "Distrikt zone: areas of its Ortsverbände",
    "dv_site": "OV centre (locator from the DOK list)", "dv_member": "inside the area - always in the zone",
    "dv_added": "outside, reachable from somewhere in the area - added",
    "dv_other": "outside, not reachable - stays out", "dv_foreign": "abroad - outside every area",
    "dv_de": "Germany", "dv_abroad": "abroad",
})
TEXT["de"].update({
    "gs_title": "Drei Formen aus denselben drei Punkten",
    "gs_1": "ein Punkt", "gs_1s": "area oder waypoints: ein Kreis",
    "gs_2": "area, mehrere Punkte", "gs_2s": "ein Umriss um alle Punkte",
    "gs_3": "waypoints", "gs_3s": "ein Schlauch entlang der Teilstücke",
    "in_zone": "in der Zone", "not_zone": "nicht in der Zone", "pt": "Punkt",
    "bk_title": "Route Bayreuth → Karlsruhe, Radius 25 km",
    "bk_without": "Ohne Punkt bei Walldorf: Das letzte Stück läuft querfeldein",
    "bk_with": "Mit Punkt bei Walldorf (49.30, 8.66): Der Schlauch folgt der Straße",
    "road": "Autobahn A9 / A6 / A5", "near_out": "an der Straße, aber außerhalb des Schlauchs",
    "far": "abseits der Straße",
    "cs_title": "Kreis 200 km, „Kanäle nach Abstand zu diesem Punkt sortieren“",
    "cs_dense": "Dichte Gegend", "cs_sparse": "Dünne Gegend",
    "cs_full": "Zone voll bei {km} km", "cs_kept": "die nächsten 31 - in der Zone (z. B. VR-N76)",
    "cs_drop": "weiter weg - weggelassen",
    "df_title": "Von deiner Situation zum Codeplug",
    "df_you": "Deine Konfiguration", "df_you2": "Rufzeichen, Geräte, wo du bist,|Ortsverband, Reisen",
    "df_data": "Öffentliche Daten", "df_data2": "Relaislisten, BrandMeister, Bandpläne,|DOK-Liste, Gelände",
    "df_1": "Prüfen und zusammenführen", "df_1s": "Datensätze bereinigen,|Quellen stimmen ab",
    "df_2": "Zonen bauen", "df_2s": "Geo, DOK, Land, …|+ Abdeckungsprüfung",
    "df_3": "Gerätegrenzen", "df_3s": "zu groß → verweigern,|nie still abschneiden",
    "df_4": "Dateien je Gerät", "df_4s": "AnyTone, OpenGD77,|Hytera, VR-N76, qdmr",
    "rs_title": "Route 800 km, 600 Kanäle, auf einem AnyTone (250 je Zone)",
    "rs_piece": "{n} Stück", "rs_pieces": "{n} Stücke", "rs_km": "zu {km} km",
    "rs_fits": "passt", "rs_toobig": "zu groß", "rs_any": "Hytera (256 je Zone): genauso - 262 sind auch dort zu viel, 4 Stücke passen",
    "rs_ch": "Kanäle je 10 km",
    "dv_title": "Das Gebiet eines Ortsverbands: Jeder Ort gehört zum nächsten OV-Mittelpunkt",
    "dv_ov": "OV-Zone: Gebiet eines Ortsverbands", "dv_dist": "Distrikt-Zone: Gebiete ihrer Ortsverbände",
    "dv_site": "OV-Mittelpunkt (Locator aus der DOK-Liste)", "dv_member": "im Gebiet - immer in der Zone",
    "dv_added": "außen, von irgendwo im Gebiet erreichbar - kommt dazu",
    "dv_other": "außen, nicht erreichbar - bleibt draußen", "dv_foreign": "Ausland - außerhalb jedes Gebiets",
    "dv_de": "Deutschland", "dv_abroad": "Ausland",
})
GREY = "#9e9e9e"
Point = tuple[float, float]


def dot(x: float, y: float, color: str, r: float = 7) -> str:
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{color}" stroke="white" stroke-width="2"/>'


def text(x: float, y: float, s: str, size: int = 13, bold: bool = False, anchor: str = "start",
         color: str = INK) -> str:
    weight = ' font-weight="600"' if bold else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" {FONT} font-size="{size}"{weight} '
            f'fill="{color}">{s}</text>')


def lines(x: float, y: float, s: str, size: int = 12, anchor: str = "middle") -> str:
    """Several lines, split at "|"."""
    return "".join(text(x, y + i * (size + 3), part, size, anchor=anchor) for i, part in enumerate(s.split("|")))


def legend_row(y: float, mark: str, label: str) -> str:
    return mark + text(58, y + 5, label, 14)


def path_d(points: list[Point]) -> str:
    return " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(points))


def seg_dist(p: Point, a: Point, b: Point) -> float:
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    s = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return ((px - ax - s * dx) ** 2 + (py - ay - s * dy) ** 2) ** 0.5


def route_dist(p: Point, route: list[Point]) -> float:
    return min(seg_dist(p, a, b) for a, b in zip(route, route[1:]))


def convex_hull(points: list[Point]) -> list[Point]:
    pts = sorted(set(points))

    def cross(o: Point, a: Point, b: Point) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[Point] = []
    upper: list[Point] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def clip_half_plane(poly: list[Point], keep) -> list[Point]:
    """Sutherland-Hodgman against one half-plane; keep(p) is a linear function, >= 0 inside."""
    out: list[Point] = []
    for i, cur in enumerate(poly):
        prev = poly[i - 1]
        fc, fp = keep(cur), keep(prev)
        if (fc >= 0) != (fp >= 0):
            s = fp / (fp - fc)
            out.append((prev[0] + (cur[0] - prev[0]) * s, prev[1] + (cur[1] - prev[1]) * s))
        if fc >= 0:
            out.append(cur)
    return out


def voronoi_cell(site: Point, sites: list[Point], box: list[Point]) -> list[Point]:
    cell = box
    for other in sites:
        if other == site:
            continue
        mx, my = (site[0] + other[0]) / 2, (site[1] + other[1]) / 2
        nx, ny = site[0] - other[0], site[1] - other[1]
        cell = clip_half_plane(cell, lambda p, mx=mx, my=my, nx=nx, ny=ny: (p[0] - mx) * nx + (p[1] - my) * ny)
    return cell


def geo_shapes(t: dict[str, str]) -> str:
    """The three geo-zone shapes from the same points, membership computed, not drawn by hand."""
    pts: list[Point] = [(55, 205), (110, 95), (185, 170)]
    r = 34
    reps: list[Point] = [(40, 150), (85, 160), (150, 120), (135, 200), (80, 245), (200, 115),
                         (175, 235), (60, 70), (215, 205), (120, 140), (30, 225), (155, 60)]
    hull = convex_hull([(x + r * math.cos(a / 18 * math.pi), y + r * math.sin(a / 18 * math.pi))
                        for x, y in pts for a in range(36)])

    def inside_hull(p: Point) -> bool:
        return all((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= 0
                   for a, b in zip(hull, hull[1:] + hull[:1]))

    shapes = [
        (f'<circle cx="{pts[0][0]}" cy="{pts[0][1]}" r="{r}" fill="#dcebf7" stroke="{BLUE}" stroke-width="2"/>',
         lambda p: math.dist(p, pts[0]) <= r, pts[:1]),
        (f'<path d="{path_d(hull)} Z" fill="#dcebf7" stroke="{BLUE}" stroke-width="2"/>', inside_hull, pts),
        (f'<path d="{path_d(pts)}" fill="none" stroke="#dcebf7" stroke-width="{2 * r}" stroke-linecap="round" '
         f'stroke-linejoin="round"/>', lambda p: route_dist(p, pts) <= r, pts),
    ]
    body = ""
    for i, (shape, inside, used) in enumerate(shapes):
        ox = 15 + i * 240
        title, sub = t[f"gs_{i + 1}"], t[f"gs_{i + 1}s"]
        marks = "".join(dot(x, y, BLUE if inside((x, y)) else GREY, 6) for x, y in reps)
        points = "".join(f'<rect x="{x - 5}" y="{y - 5}" width="10" height="10" fill="{INK}"/>' for x, y in used)
        unused = "".join(f'<rect x="{x - 5}" y="{y - 5}" width="10" height="10" fill="none" stroke="{GREY}" '
                         f'stroke-width="1.5"/>' for x, y in pts if (x, y) not in used)
        route = (f'<path d="{path_d(pts)}" fill="none" stroke="{INK}" stroke-width="1.5" stroke-dasharray="5 4"/>'
                 if i == 2 else "")
        body += (f'<g transform="translate({ox},70)">{text(115, -12, title, 15, True, "middle")}'
                 f'{text(115, 6, sub, 12, anchor="middle")}<g transform="translate(0,-15)">'
                 f'{shape}{route}{marks}{unused}{points}</g></g>')
    legend = (legend_row(340, dot(40, 340, BLUE), t["in_zone"]) + legend_row(364, dot(40, 364, GREY), t["not_zone"])
              + f'<rect x="35" y="383" width="10" height="10" fill="{INK}"/>' + text(58, 393, t["pt"], 14))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="740" height="410" viewBox="0 0 740 410">
<rect width="740" height="410" fill="#f4f8ef"/>
{text(370, 30, t["gs_title"], 19, True, "middle")}
<line x1="250" y1="50" x2="250" y2="320" stroke="#b0bec5"/><line x1="490" y1="50" x2="490" y2="320" stroke="#b0bec5"/>
{body}{legend}
</svg>
'''


def waypoints_bk(t: dict[str, str]) -> str:
    """Bayreuth-Karlsruhe with and without the Walldorf point; distances in km, computed."""
    lat0, lon0, scale = 50.05, 7.95, 2.0  # px per km

    def xy(lat: float, lon: float) -> Point:
        return ((lon - lon0) * 111.32 * math.cos(math.radians(49.4)) * scale, (lat0 - lat) * 110.57 * scale)

    road = [xy(*p) for p in ((49.946, 11.578), (49.76, 11.55), (49.52, 11.30), (49.40, 11.18), (49.30, 10.60),
                              (49.16, 10.10), (49.15, 9.30), (49.25, 8.88), (49.30, 8.66), (49.01, 8.40))]
    places = {"Bayreuth": (49.946, 11.578), "Nürnberg": (49.45, 11.08), "Heilbronn": (49.14, 9.22),
              "Walldorf": (49.30, 8.66), "Karlsruhe": (49.01, 8.40)}
    repeaters = [xy(*p) for p in (
        (49.95, 11.60), (49.76, 11.54), (49.51, 11.28), (49.45, 11.08), (49.33, 11.02), (49.30, 10.57),
        (49.14, 10.07), (49.11, 9.74), (49.20, 9.50), (49.14, 9.22), (49.25, 8.88), (49.29, 8.70),
        (49.41, 8.69), (49.32, 8.55), (49.12, 8.60), (49.01, 8.40), (49.04, 8.71), (49.48, 8.47),
        (49.60, 10.20), (48.90, 9.60))]
    radius = 25 * scale
    variants = [(t["bk_without"], ["Bayreuth", "Nürnberg", "Heilbronn", "Karlsruhe"]),
                (t["bk_with"], ["Bayreuth", "Nürnberg", "Heilbronn", "Walldorf", "Karlsruhe"])]
    body = ""
    for row, (title, stops) in enumerate(variants):
        oy = 62 + row * 335
        route = [xy(*places[s]) for s in stops]
        marks = ""
        for p in repeaters:
            if route_dist(p, route) <= radius:
                color = BLUE
            elif route_dist(p, road) <= radius:
                color = RED
            else:
                color = GREY
            marks += dot(*p, color, 6)
        labels = "".join(
            f'<rect x="{x - 5:.1f}" y="{y - 5:.1f}" width="10" height="10" fill="{INK}"/>'
            + text(x + (8 if name != "Karlsruhe" else -8), y + (-10 if name != "Karlsruhe" else 20), name, 12, True,
                   "start" if name != "Karlsruhe" else "end")
            for name in stops for x, y in [xy(*places[name])])
        body += (f'{text(20, oy, title, 15, True)}<g transform="translate(20,{oy + 55})">'
                 f'<path d="{path_d(route)}" fill="none" stroke="#dcebf7" stroke-width="{2 * radius:.1f}" '
                 f'stroke-linecap="round" stroke-linejoin="round"/>'
                 f'<path d="{path_d(road)}" fill="none" stroke="#757575" stroke-width="4"/>'
                 f'<path d="{path_d(route)}" fill="none" stroke="{INK}" stroke-width="1.5" stroke-dasharray="5 4"/>'
                 f'{marks}{labels}</g>')
    legend = (f'<line x1="30" y1="737" x2="50" y2="737" stroke="#757575" stroke-width="4"/>' + text(58, 742, t["road"], 14)
              + legend_row(765, dot(40, 765, BLUE), t["in_zone"])
              + legend_row(789, dot(40, 789, RED), t["near_out"]) + legend_row(813, dot(40, 813, GREY), t["far"]))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="660" height="835" viewBox="0 0 660 835">
<rect width="660" height="835" fill="#f4f8ef"/>
{text(330, 30, t["bk_title"], 19, True, "middle")}
{body}{legend}
</svg>
'''


def circle_sort(t: dict[str, str]) -> str:
    """Nearest 31 kept in a dense and in a sparse region; the fill radius is computed."""
    r_px, km = 135, 200

    def scatter(seed: int, n: int, spread: float) -> list[Point]:
        rng = random.Random(seed)
        out: list[Point] = []
        while len(out) < n:
            d = abs(rng.gauss(0, spread)) if spread else rng.uniform(0, 1) ** 0.5 * r_px
            a = rng.uniform(0, 2 * math.pi)
            if d <= r_px:
                out.append((d * math.cos(a), d * math.sin(a)))
        return out

    body = ""
    for i, (title, pts) in enumerate(((t["cs_dense"], scatter(3, 110, 80)), (t["cs_sparse"], scatter(5, 45, 0)))):
        cx, cy = 190 + i * 360, 225
        ranked = sorted(pts, key=lambda p: math.hypot(*p))
        full = math.hypot(*ranked[30])
        marks = "".join(dot(cx + x, cy + y, BLUE if k < 31 else GREY, 5) for k, (x, y) in enumerate(ranked))
        body += (text(cx, 70, title, 15, True, "middle")
                 + f'<circle cx="{cx}" cy="{cy}" r="{r_px}" fill="#eef5fb" stroke="{BLUE}" stroke-width="2"/>'
                 + f'<circle cx="{cx}" cy="{cy}" r="{full:.1f}" fill="#dcebf7" stroke="{BLUE}" stroke-width="2" '
                   f'stroke-dasharray="6 4"/>' + marks
                 + f'<path d="M{cx - 6},{cy} l12,0 M{cx},{cy - 6} l0,12" stroke="{INK}" stroke-width="2.5"/>'
                 + text(cx, cy + r_px + 22, "200 km", 12, anchor="middle")
                 + text(cx, cy + r_px + 40, t["cs_full"].format(km=round(full / r_px * km / 5) * 5), 13, True,
                        "middle", BLUE))
    legend = legend_row(440, dot(40, 440, BLUE), t["cs_kept"]) + legend_row(464, dot(40, 464, GREY), t["cs_drop"])
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="740" height="485" viewBox="0 0 740 485">
<rect width="740" height="485" fill="#f4f8ef"/>
{text(370, 30, t["cs_title"], 19, True, "middle")}
{body}{legend}
</svg>
'''


def data_flow(t: dict[str, str]) -> str:
    def box(x: float, y: float, w: float, h: float, title: str, sub: str, fill: str) -> str:
        return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{INK}" stroke-width="1.5"/>'
                + text(x + w / 2, y + 22, title, 13, True, "middle") + lines(x + w / 2, y + 42, sub))

    def arrow(x1: float, y1: float, x2: float, y2: float) -> str:
        a = math.atan2(y2 - y1, x2 - x1)
        hx = [x2 - 10 * math.cos(a - s) for s in (0.4, -0.4)]
        hy = [y2 - 10 * math.sin(a - s) for s in (0.4, -0.4)]
        return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{INK}" stroke-width="2"/>'
                f'<path d="M{x2},{y2} L{hx[0]:.1f},{hy[0]:.1f} L{hx[1]:.1f},{hy[1]:.1f} Z" fill="{INK}"/>')

    top = box(100, 55, 300, 80, t["df_you"], t["df_you2"], "#fff3e0") + box(510, 55, 300, 80, t["df_data"],
                                                                            t["df_data2"], "#e3f2fd")
    steps = [(t["df_1"], t["df_1s"]), (t["df_2"], t["df_2s"]), (t["df_3"], t["df_3s"]), (t["df_4"], t["df_4s"])]
    chain = "".join(box(20 + i * 220, 195, 200, 80, a, b, "#e8f5e9" if i < 3 else "#f3e5f5")
                    for i, (a, b) in enumerate(steps))
    arrows = arrow(250, 135, 112, 193) + arrow(660, 135, 128, 193)
    arrows += "".join(arrow(220 + i * 220, 235, 238 + i * 220, 235) for i in range(3))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="295" viewBox="0 0 900 295">
<rect width="900" height="295" fill="#f4f8ef"/>
{text(450, 30, t["df_title"], 19, True, "middle")}
{top}{chain}{arrows}
</svg>
'''


# Channels per 10 km along an 800 km route (600 in all), counted at each bin's centre. The
# largest piece for 2, 3, 4 equal pieces is 340, 262, 205 - exactly the README's example.
ROUTE_BINS = [5, 8, 2, 5, 5, 3, 5, 3, 8, 14, 5, 7, 7, 9, 14, 5, 7, 8, 6, 9, 11, 11, 4, 12, 11, 8, 12, 8, 11, 17,
              9, 3, 11, 7, 9, 14, 14, 12, 11, 10, 9, 17, 7, 12, 19, 12, 10, 9, 6, 8, 2, 10, 5, 6, 8, 5, 10, 6, 11,
              3, 11, 2, 5, 4, 3, 5, 5, 3, 4, 1, 1, 4, 3, 4, 6, 5, 5, 1, 6, 7]
ROUTE_KM = 800


def route_split(t: dict[str, str]) -> str:
    x0, limit, scale = 175, 250, 600 / ROUTE_KM
    bars = "".join(f'<rect x="{x0 + i * 10 * scale:.1f}" y="{84 - c * 1.6:.1f}" width="{10 * scale - 1:.1f}" '
                   f'height="{c * 1.6:.1f}" fill="#78909c"/>' for i, c in enumerate(ROUTE_BINS))
    rows = ""
    for n in range(1, 5):
        y = 105 + (n - 1) * 52
        length = ROUTE_KM / n
        counts = [0] * n
        for i, c in enumerate(ROUTE_BINS):
            counts[min(int((i * 10 + 5) // length), n - 1)] += c
        label = (t["rs_piece"] if n == 1 else t["rs_pieces"]).format(n=n)
        rows += text(x0 - 12, y + 18, label, 13, True, "end") + text(x0 - 12, y + 33, t["rs_km"].format(km=round(length)),
                                                                     11, anchor="end")
        width = length * scale
        for k, c in enumerate(counts):
            fits = c <= limit
            rows += (f'<rect x="{x0 + k * width + 2:.1f}" y="{y}" width="{width - 4:.1f}" height="38" rx="5" '
                     f'fill="{"#c8e6c9" if fits else "#ffcdd2"}" stroke="{GREEN if fits else RED}" stroke-width="1.5"/>'
                     + text(x0 + (k + 0.5) * width, y + 24, str(c), 14, True, "middle", GREEN if fits else RED))
        verdict = t["rs_fits"] if max(counts) <= limit else t["rs_toobig"]
        rows += text(x0 + 612, y + 24, verdict, 13, True, color=GREEN if max(counts) <= limit else RED)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="880" height="345" viewBox="0 0 880 345">
<rect width="880" height="345" fill="#f4f8ef"/>
{text(440, 30, t["rs_title"], 18, True, "middle")}
{text(x0 - 12, 81, t["rs_ch"], 11, anchor="end")}
{bars}<line x1="{x0}" y1="85" x2="{x0 + 600}" y2="85" stroke="{INK}" stroke-width="2"/>
{rows}
{text(x0, 333, t["rs_any"], 13, color=INK)}
</svg>
'''


def dok_voronoi(t: dict[str, str]) -> str:
    """Schematic Voronoi cells, clipped at a (straight) border. The cell is the area where the
    radio is (owner): repeaters inside are in the zone, outside ones only when reachable - the
    "reachable" picks here are illustrative, the real ones come from the coverage check."""
    border = 290.0
    box: list[Point] = [(0, 0), (border, 0), (border, 330), (0, 330)]
    sites: list[Point] = [(45, 60), (140, 40), (235, 75), (70, 165), (165, 150), (255, 200), (40, 280), (130, 260),
                          (215, 295)]
    ov, district = 4, {3, 4, 6, 7}
    rng = random.Random(11)
    repeaters = [(rng.uniform(8, border - 8), rng.uniform(8, 322)) for _ in range(34)]
    foreign = [(318.0, 120.0), (330.0, 250.0)]
    cells = [voronoi_cell(s, sites, box) for s in sites]

    def nearest(p: Point) -> int:
        return min(range(len(sites)), key=lambda k: math.dist(p, sites[k]))

    def panel(chosen: set[int], title: str) -> str:
        fill = "".join(f'<path d="{path_d(cells[k])} Z" fill="#dcebf7"/>' for k in chosen)
        edges = "".join(f'<path d="{path_d(c)} Z" fill="none" stroke="#90a4ae" stroke-width="1.2"/>' for c in cells)
        outline = ""
        if len(chosen) > 1:
            outline = "".join(f'<path d="{path_d(cells[k])} Z" fill="none" stroke="{BLUE}" stroke-width="5"/>'
                              for k in chosen)
            outline += "".join(f'<path d="{path_d(cells[k])} Z" fill="#dcebf7" stroke="none"/>' for k in chosen)
            outline += "".join(f'<path d="{path_d(cells[k])} Z" fill="none" stroke="#90a4ae" stroke-width="1.2"/>'
                               for k in chosen)
        else:
            outline = "".join(f'<path d="{path_d(cells[k])} Z" fill="none" stroke="{BLUE}" stroke-width="3"/>'
                              for k in chosen)
        # The two outside repeaters nearest the area stand for "reachable from somewhere in it".
        def gap(p: Point) -> float:
            return min(route_dist(p, cells[k] + cells[k][:1]) for k in chosen)

        outside = sorted((p for p in repeaters if nearest(p) not in chosen and gap(p) > 15), key=gap)
        added = set(outside[:2])
        links = ""
        marks = "".join(dot(x, y, BLUE if nearest((x, y)) in chosen else GREEN if (x, y) in added else GREY, 5)
                        for x, y in repeaters)
        marks += "".join(f'<circle cx="{x}" cy="{y}" r="5" fill="white" stroke="{GREY}" stroke-width="2"/>'
                         for x, y in foreign)
        centres = "".join(f'<rect x="{x - 5}" y="{y - 5}" width="10" height="10" fill="{INK}"/>' for x, y in sites)
        return (text(170, -14, title, 15, True, "middle") + fill + edges + outline + links + marks + centres
                + f'<line x1="{border}" y1="-4" x2="{border}" y2="334" stroke="#6d4c41" stroke-width="2.5" '
                  f'stroke-dasharray="10 5"/>' + text(border - 6, 346, t["dv_de"], 11, anchor="end", color="#6d4c41")
                + text(border + 6, 346, t["dv_abroad"], 11, color="#6d4c41"))

    legend = (f'<rect x="35" y="467" width="10" height="10" fill="{INK}"/>' + text(58, 477, t["dv_site"], 14)
              + legend_row(496, dot(40, 496, BLUE), t["dv_member"]) + legend_row(520, dot(40, 520, GREEN), t["dv_added"])
              + legend_row(544, dot(40, 544, GREY), t["dv_other"])
              + f'<circle cx="40" cy="568" r="5" fill="white" stroke="{GREY}" stroke-width="2"/>'
              + text(58, 573, t["dv_foreign"], 14))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="760" height="590" viewBox="0 0 760 590">
<rect width="760" height="590" fill="#f4f8ef"/>
{text(380, 30, t["dv_title"], 17, True, "middle")}
<g transform="translate(25,85)">{panel({ov}, t["dv_ov"])}</g>
<g transform="translate(400,85)">{panel(district, t["dv_dist"])}</g>
{legend}
</svg>
'''


TEXT["en"].update({
    "rm_title": "Ten repeaters, one roaming channel: R439,9500-9,4-1",
    "rm_sub": "BrandMeister repeaters in Germany with output 439.9500 MHz, input 9.4 MHz below, color code 1",
    "rm_zoom": "Moselle: two of them 14 km apart",
    "rm_disp": "after roaming the display shows", "rm_which": "DO0NMD or DO0PD?",
    "rm_src": "Data: BrandMeister device list, 22 Dec 2026",
})
TEXT["de"].update({
    "rm_title": "Zehn Relais, ein Roamingkanal: R439,9500-9,4-1",
    "rm_sub": "BrandMeister-Relais in Deutschland mit Ausgabe 439,9500 MHz, Eingabe 9,4 MHz darunter, Color Code 1",
    "rm_zoom": "Mosel: zwei davon 14 km auseinander",
    "rm_disp": "nach dem Roamen zeigt das Display", "rm_which": "DO0NMD oder DO0PD?",
    "rm_src": "Daten: BrandMeister-Geräteliste, 22.12.2026",
})

# Real BrandMeister repeaters (6-digit 262xxx IDs, status connected) sharing one frequency/
# offset/color code - snapshot of the public device list, 22 Dec 2026 (owner-requested
# example from real data). Place names cleaned from the list's "city" field.
SHARED_ROAMING_REPEATERS = [
    ("DO0NMD", "Neumagen-Dhron", 49.8567, 6.9073), ("DO0PD", "Wittlich", 49.9849, 6.8889),
    ("DB0DWL", "Lübeck", 53.8568, 10.6698), ("DM0DOS", "Osnabrück", 52.1773, 8.0448),
    ("DB0ANT", "Wolfenbüttel", 52.1776, 10.5641), ("DB0WE", "Essen", 51.4093, 6.9899),
    ("DB0KH", "Knüll", 50.9125, 9.4179), ("DB0HM", "Pforzheim", 48.8785, 8.7183),
    ("DB0PUC", "Puchheim", 48.1692, 11.3517), ("DM0ESS", "Sonthofen", 47.5121, 10.2803),
]


def roaming_shared(t: dict[str, str]) -> str:
    # The repo's own Natural Earth outline; loaded by path, the script is not run from python/.
    spec = importlib.util.spec_from_file_location("germany_border", HERE.parents[1] / "python" / "germany_border.py")
    assert spec is not None and spec.loader is not None
    germany_border = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(germany_border)

    lon0, lat0, sx, sy = 5.8, 55.1, 62 * math.cos(math.radians(51)), 62.0

    def xy(lat: float, lon: float) -> Point:
        return (30 + (lon - lon0) * sx, 75 + (lat0 - lat) * sy)

    outline = "".join(f'<path d="{path_d([xy(la, lo) for la, lo in ring])} Z" fill="#eef2e6" stroke="#90a4ae" '
                      f'stroke-width="1"/>' for ring in germany_border.POLYGONS)
    marks = ""
    for call, place, lat, lon in SHARED_ROAMING_REPEATERS:
        x, y = xy(lat, lon)
        left = call in ("DO0NMD", "DB0WE", "DM0DOS")
        marks += dot(x, y, BLUE, 5) + text(x + (-8 if left else 8), y + 4, call, 11, True, "end" if left else "start")
    # zoom box around the Moselle pair
    (x1, y1), (x2, y2) = xy(50.06, 6.78), xy(49.79, 7.02)
    zoom_frame = (f'<rect x="{x1:.1f}" y="{y1:.1f}" width="{x2 - x1:.1f}" height="{y2 - y1:.1f}" fill="none" '
                  f'stroke="{RED}" stroke-width="1.5"/>')

    zx, zy, zs = 470, 120, 9.0  # px per km in the zoom
    pair = SHARED_ROAMING_REPEATERS[:2]
    clat, clon = 49.921, 6.898

    def zxy(lat: float, lon: float) -> Point:
        return (zx + 120 + (lon - clon) * 71.7 * zs, zy + 120 - (lat - clat) * 111.2 * zs)

    zoom = (f'<rect x="{zx}" y="{zy}" width="240" height="240" fill="#eef2e6" stroke="{RED}" stroke-width="1.5"/>'
            + f'<line x1="{x2:.1f}" y1="{y1:.1f}" x2="{zx}" y2="{zy}" stroke="{RED}" stroke-width="1" stroke-dasharray="4 3"/>'
            + f'<line x1="{x2:.1f}" y1="{y2:.1f}" x2="{zx}" y2="{zy + 240}" stroke="{RED}" stroke-width="1" stroke-dasharray="4 3"/>'
            + text(zx + 120, zy - 10, t["rm_zoom"], 13, True, "middle"))
    for call, place, lat, lon in pair:
        x, y = zxy(lat, lon)
        zoom += dot(x, y, BLUE, 8) + text(x + 12, y + 4, call, 13, True) + text(x + 12, y + 19, place, 11)
    (ax, ay), (bx, by) = (zxy(*pair[0][2:])), (zxy(*pair[1][2:]))
    zoom += (f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}" stroke="{INK}" stroke-width="1.2" '
             f'stroke-dasharray="4 3"/>' + text((ax + bx) / 2 - 8, (ay + by) / 2, "14 km", 12, anchor="end"))
    display = (text(zx + 120, zy + 278, t["rm_disp"], 13, anchor="middle")
               + f'<rect x="{zx + 20}" y="{zy + 290}" width="200" height="46" rx="6" fill="#263238"/>'
               + f'<text x="{zx + 120}" y="{zy + 320}" text-anchor="middle" font-family="Consolas, monospace" '
                 f'font-size="17" fill="#b9f6ca">R439,9500-9,4-1</text>'
               + text(zx + 120, zy + 362, t["rm_which"], 15, True, "middle", RED))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="760" height="600" viewBox="0 0 760 600">
<rect width="760" height="600" fill="#f4f8ef"/>
{text(380, 30, t["rm_title"], 19, True, "middle")}
{text(380, 52, t["rm_sub"], 12, anchor="middle")}
{outline}{zoom_frame}{marks}{zoom}{display}
{text(750, 588, t["rm_src"], 11, anchor="end", color="#607d8b")}
</svg>
'''


def tower(x: float, y: float, color: str) -> str:
    return (f'<path d="M{x-7},{y} L{x},{y-26} L{x+7},{y} Z" fill="none" stroke="{color}" stroke-width="2.5"/>'
            f'<circle cx="{x}" cy="{y-29}" r="4" fill="{color}"/>')


def person(x: float, y: float) -> str:
    return (f'<circle cx="{x}" cy="{y-24}" r="5" fill="{INK}"/>'
            f'<path d="M{x},{y-19} L{x},{y-7} M{x-6},{y-15} L{x+6},{y-15} M{x},{y-7} L{x-5},{y} M{x},{y-7} L{x+5},{y}" '
            f'stroke="{INK}" stroke-width="2.2" fill="none"/>')


def profile(t: dict[str, str]) -> str:
    ground = "M0,330 L0,250 L60,140 L110,95 L160,150 L260,230 L420,270 L540,285 L600,280 L650,170 L690,165 L730,250 L800,265 L800,330 Z"
    you, b, a = (560, 283), (110, 95), (770, 259)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="800" height="360" viewBox="0 0 800 360">
<rect width="800" height="360" fill="#eef5fb"/>
<text x="400" y="30" text-anchor="middle" {FONT} font-size="20" font-weight="600" fill="{INK}">{t["title_p"]}</text>
<path d="{ground}" fill="#c8b48a" stroke="#8d7a55" stroke-width="2"/>
<line x1="{you[0]}" y1="{you[1]-26}" x2="{b[0]}" y2="{b[1]-29}" stroke="{GREEN}" stroke-width="3"/>
<line x1="{you[0]}" y1="{you[1]-26}" x2="668" y2="{170}" stroke="{RED}" stroke-width="3"/>
<line x1="668" y1="170" x2="{a[0]}" y2="{a[1]-29}" stroke="{RED}" stroke-width="2" stroke-dasharray="6 5"/>
<path d="M656,158 l20,20 m0,-20 l-20,20" stroke="{RED}" stroke-width="4"/>
{tower(*b, GREEN)}{tower(*a, RED)}{person(*you)}
<text x="{b[0]+40}" y="{b[1]-40}" {FONT} font-size="16" font-weight="600" fill="{GREEN}">{t["b"]}: {t["ok"]}</text>
<text x="{b[0]+40}" y="{b[1]-20}" {FONT} font-size="14" fill="{INK}">{t["b_d"]}</text>
<text x="790" y="80" text-anchor="end" {FONT} font-size="16" font-weight="600" fill="{RED}">{t["a"]}: {t["no"]}</text>
<text x="790" y="100" text-anchor="end" {FONT} font-size="14" fill="{INK}">{t["a_d"]}</text>
<path d="M440,300 l0,8 l170,0 l0,-8" fill="none" stroke="{INK}" stroke-width="2"/>
<text x="525" y="326" text-anchor="middle" {FONT} font-size="14" font-weight="600" fill="{INK}">{t["you_room"]}</text>
<text x="670" y="150" text-anchor="middle" {FONT} font-size="13" fill="#5d4a2a">{t["ridge"]}</text>
</svg>
'''


def map_view(t: dict[str, str]) -> str:
    """Repeaters inside the zone are always in it; the coverage check decides only about
    those outside: reachable ones are added, hidden ones stay out (owner)."""
    cx, cy, r = 290, 240, 85
    inside = [(318, 200), (248, 215), (340, 268)]
    # (repeater, where the path hits the terrain or None when the path is clear)
    outside_ok = [((110, 118), None), ((405, 420), None)]
    outside_no = [((490, 175), (428, 196)), ((505, 300), (433, 286)), ((185, 388), (228, 330))]
    ridge = "M410,110 C440,160 445,220 438,270 C432,310 420,330 400,345"

    def entry(row: int, color: str, text: str) -> str:
        y = 470 + row * 24
        return f'{dot(40, y, color, 9)}<text x="56" y="{y+5}" {FONT} font-size="14" fill="{INK}">{text}</text>'

    def edge(x: float, y: float) -> tuple[float, float]:
        """Where the line toward (x, y) leaves the zone - stands for "somewhere in the zone"."""
        dx, dy = x - cx, y - cy
        length = (dx * dx + dy * dy) ** 0.5
        return cx + dx / length * r, cy + dy / length * r

    paths = ""
    for (x, y), _ in outside_ok:
        ex, ey = edge(x, y)
        paths += f'<line x1="{ex:.0f}" y1="{ey:.0f}" x2="{x}" y2="{y}" stroke="{GREEN}" stroke-width="2.5"/>'
    for (x, y), (bx, by) in outside_no:
        ex, ey = edge(bx, by)
        paths += (f'<line x1="{ex:.0f}" y1="{ey:.0f}" x2="{bx}" y2="{by}" stroke="{RED}" stroke-width="2.5"/>'
                  f'<line x1="{bx}" y1="{by}" x2="{x}" y2="{y}" stroke="{RED}" stroke-width="1.8" stroke-dasharray="5 4"/>'
                  f'<path d="M{bx-7},{by-7} l14,14 m0,-14 l-14,14" stroke="{RED}" stroke-width="3.5"/>')
    dots = "".join(dot(x, y, BLUE, 9) for x, y in inside)
    dots += "".join(dot(x, y, GREEN, 9) for (x, y), _ in outside_ok) + "".join(dot(x, y, RED, 9) for (x, y), _ in outside_no)
    legend = entry(0, BLUE, t["in"]) + entry(1, GREEN, t["out_ok"]) + entry(2, RED, t["out_no"])
    mountains = "M80,140 l30,-46 l30,46 Z M375,445 l30,-46 l30,46 Z"
    hill = "M210,340 l18,-26 l18,26 Z"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="600" height="540" viewBox="0 0 600 540">
<rect width="600" height="540" fill="#f4f8ef"/>
<text x="300" y="30" text-anchor="middle" {FONT} font-size="20" font-weight="600" fill="{INK}">{t["title_m"]}</text>
<path d="{mountains}" fill="#c8b48a" stroke="#8d7a55" stroke-width="1.5"/>
<path d="{hill}" fill="#c8b48a" stroke="#8d7a55" stroke-width="1.5"/>
<path d="{ridge}" fill="none" stroke="#8d7a55" stroke-width="8" stroke-linecap="round"/>
<text x="452" y="250" {FONT} font-size="13" fill="#5d4a2a">{t["ridge"]}</text>
<text x="200" y="358" text-anchor="end" {FONT} font-size="13" fill="#5d4a2a">{t["hill"]}</text>
<circle cx="{cx}" cy="{cy}" r="{r}" fill="#dcebf7" fill-opacity="0.6" stroke="#1565c0" stroke-width="2.5" stroke-dasharray="9 6"/>
{paths}{dots}
<path d="M{cx-6},{cy} l12,0 M{cx},{cy-6} l0,12" stroke="{INK}" stroke-width="2.5"/>
<text x="{cx+8}" y="{cy-6}" {FONT} font-size="12" fill="{INK}">{t["center"]}</text>
<line x1="{cx}" y1="{cy}" x2="{cx}" y2="{cy+r}" stroke="{INK}" stroke-width="1.5" stroke-dasharray="4 3"/>
<text x="{cx+6}" y="{cy+r-22}" {FONT} font-size="12" fill="{INK}">{t["radius"]}</text>
<text x="{cx}" y="72" text-anchor="middle" {FONT} font-size="15" font-weight="600" fill="#1565c0">{t["zone"]}</text>
<text x="{cx}" y="90" text-anchor="middle" {FONT} font-size="13" fill="#1565c0">{t["zone2"]}</text>
<line x1="{cx}" y1="97" x2="{cx}" y2="{cy-r-3}" stroke="#1565c0" stroke-width="1.5" stroke-dasharray="3 3"/>
{legend}
</svg>
'''


def border_route(t: dict[str, str]) -> str:
    """Two schematic maps of the same route: the default size split (a piece that crosses the
    border is checked against both countries and loses the German 431 MHz inputs) and the
    per-country split (each zone checked against its own country only)."""
    hh, fl, cph = (90.0, 330.0), (60.0, 190.0), (210.0, 60.0)
    border_y = 178.0
    route = [hh, fl, cph]

    def point_at(dist: float) -> tuple[float, float]:
        for (x1, y1), (x2, y2) in zip(route, route[1:]):
            leg = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
            if dist <= leg:
                return x1 + (x2 - x1) * dist / leg, y1 + (y2 - y1) * dist / leg
            dist -= leg
        return route[-1]

    legs = [((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5 for (x1, y1), (x2, y2) in zip(route, route[1:])]
    total = sum(legs)

    def polyline(a: float, b: float) -> list[tuple[float, float]]:
        """Route between distances a and b (with the corner at Flensburg when it lies between)."""
        pts = [point_at(a)]
        if a < legs[0] < b:
            pts.append(fl)
        return pts + [point_at(b)]

    def corridor(pts: list[tuple[float, float]], color: str) -> str:
        d = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(pts))
        return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="40" stroke-linecap="round" stroke-linejoin="round"/>'

    de_rep = [(104, 300), (72, 258), (46, 207), (84, 200)]
    dk_rep = [(98, 158), (150, 112), (196, 80)]
    crossing = fl[0] + (cph[0] - fl[0]) * (fl[1] - border_y) / (fl[1] - cph[1])
    cross_dist = legs[0] + ((crossing - fl[0]) ** 2 + (fl[1] - border_y) ** 2) ** 0.5

    def dropped(x: float, y: float) -> str:
        return (f'<circle cx="{x}" cy="{y}" r="7" fill="white" stroke="#9e9e9e" stroke-width="2"/>'
                f'<path d="M{x-6},{y-6} l12,12 m0,-12 l-12,12" stroke="{RED}" stroke-width="2.5"/>')

    def base(pieces: str, labels: str, de_dots: str) -> str:
        cities = "".join(
            f'<rect x="{x-4}" y="{y-4}" width="8" height="8" fill="{INK}"/>'
            f'<text x="{x+lx}" y="{y+ly}" text-anchor="{anchor}" {FONT} font-size="13" font-weight="600" fill="{INK}">{name}</text>'
            for (x, y), name, lx, ly, anchor in ((hh, t["hh"], 10, 18, "start"), (fl, t["fl"], -12, 5, "end"),
                                                 (cph, t["cph"], 0, -14, "middle")))
        line = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(route))
        return (f'{pieces}<path d="{line}" fill="none" stroke="{INK}" stroke-width="2" stroke-dasharray="6 4"/>'
                f'<line x1="-10" y1="{border_y}" x2="290" y2="{border_y}" stroke="#6d4c41" stroke-width="2.5" stroke-dasharray="10 5"/>'
                f'<text x="290" y="{border_y-8}" text-anchor="end" {FONT} font-size="12" fill="#6d4c41">{t["dk"]} ▲</text>'
                f'<text x="290" y="{border_y+18}" text-anchor="end" {FONT} font-size="12" fill="#6d4c41">{t["de"]} ▼</text>'
                f'{cities}{labels}{de_dots}' + "".join(dot(x, y, BLUE) for x, y in dk_rep))

    zone = t["zname"]
    colors = ("#ffe0b2", "#e1bee7", "#bbdefb")
    third = total / 3
    std_pieces = "".join(corridor(polyline(i * third, (i + 1) * third), colors[i]) for i in range(3))
    # Piece 2's own middle sits on the border line, so its label goes below it.
    label_at = [point_at(0.5 * third), (82.0, 228.0), point_at(2.5 * third)]
    std_labels = "".join(
        f'<text x="{x+26}" y="{y+4}" {FONT} font-size="13" font-weight="600" fill="{INK}">+{zone} {i+1}</text>'
        for i, (x, y) in enumerate(label_at))
    std_de = "".join(dot(x, y, ORANGE) if y > 230 else dropped(x, y) for x, y in de_rep)
    split_pieces = corridor(polyline(0, cross_dist), colors[0]) + corridor(polyline(cross_dist, total), colors[2])
    split_labels = (f'<text x="120" y="275" {FONT} font-size="13" font-weight="600" fill="{INK}">+{zone} DL</text>'
                    f'<text x="140" y="145" {FONT} font-size="13" font-weight="600" fill="{INK}">+{zone} OZ</text>')
    split_de = "".join(dot(x, y, ORANGE) for x, y in de_rep)

    def legend(row: int, mark: str, text: str) -> str:
        y = 470 + row * 24
        return f'{mark}<text x="58" y="{y+5}" {FONT} font-size="14" fill="{INK}">{text}</text>'

    legends = (legend(0, dot(40, 470, ORANGE), t["l_de"]) + legend(1, dot(40, 494, BLUE), t["l_dk"])
               + legend(2, dropped(40, 518), t["l_out"]))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="700" height="545" viewBox="0 0 700 545">
<rect width="700" height="545" fill="#f4f8ef"/>
<text x="350" y="30" text-anchor="middle" {FONT} font-size="19" font-weight="600" fill="{INK}">{t["title_r"]}</text>
<text x="175" y="62" text-anchor="middle" {FONT} font-size="15" font-weight="600" fill="{INK}">{t["p_std"]}</text>
<text x="525" y="62" text-anchor="middle" {FONT} font-size="15" font-weight="600" fill="{INK}">{t["p_split"]}</text>
<text x="525" y="80" text-anchor="middle" {FONT} font-size="12" fill="{INK}">{t["p_split2"]}</text>
<line x1="350" y1="50" x2="350" y2="440" stroke="#b0bec5" stroke-width="1.5"/>
<g transform="translate(35,75)">{base(std_pieces, std_labels, std_de)}</g>
<g transform="translate(385,75)">{base(split_pieces, split_labels, split_de)}</g>
{legends}
</svg>
'''


TEXT["en"].update({
    "dn_title": "Neighbouring DOKs: separate zones or one neighbourhood zone?",
    "dn_sep": "Each neighbour its own zone", "dn_one": "One zone, neighbours degree 1",
    "dn_radio": "Zone list in the radio", "dn_zone": "zone", "dn_ch": "{n} channels",
    "dn_core": "OV {k}", "dn_union": "OV E + neighbours",
    "dn_sep_sum": "{z} zone slots, {c} channel entries", "dn_one_sum": "1 zone slot, {c} channel entries",
    "dn_sep_why": "border repeaters appear in several zones",
    "dn_one_why": "every repeater once - capped at channels per zone",
    "dn_sel": "selected OV", "dn_nb": "neighbour taken in (degree 1)",
    "dn_rep": "repeater",
})
TEXT["de"].update({
    "dn_title": "Nachbar-DOKs: einzelne Zonen oder eine Nachbarschaftszone?",
    "dn_sep": "Jeder Nachbar eine eigene Zone", "dn_one": "Eine Zone, Nachbarn Grad 1",
    "dn_radio": "Zonenliste im Funkgerät", "dn_zone": "Zone", "dn_ch": "{n} Kanäle",
    "dn_core": "OV {k}", "dn_union": "OV E + Nachbarn",
    "dn_sep_sum": "{z} Zonenplätze, {c} Kanaleinträge", "dn_one_sum": "1 Zonenplatz, {c} Kanaleinträge",
    "dn_sep_why": "Relais an den Grenzen stehen in mehreren Zonen",
    "dn_one_why": "jedes Relais einmal - begrenzt auf Kanäle je Zone",
    "dn_sel": "ausgewähltes OV", "dn_nb": "über Nachbarschaft dazu (Grad 1)",
    "dn_rep": "Relais",
})


def dok_neighbours(t: dict[str, str]) -> str:
    """Owner: a picture of "neighbours as separate zones" vs "one neighbourhood zone" - what
    each puts into the radio. Same schematic cells as dok_voronoi(); the counts are those of
    the drawn repeaters, each zone also taking the repeaters within 25 px of its area (standing
    for "reachable from somewhere in it", as in dok_voronoi())."""
    box: list[Point] = [(0, 0), (330, 0), (330, 330), (0, 330)]
    sites: list[Point] = [(45, 60), (150, 35), (270, 70), (60, 175), (170, 160), (285, 200), (45, 290),
                          (150, 280), (265, 300)]
    core = 4
    cells = [voronoi_cell(s, sites, box) for s in sites]
    key = lambda p: (round(p[0], 3), round(p[1], 3))  # noqa: E731
    core_vertices = {key(p) for p in cells[core]}
    neighbours = [k for k in range(len(sites)) if k != core and len(core_vertices & {key(p) for p in cells[k]}) >= 2]
    members = [core] + neighbours
    rng = random.Random(5)
    repeaters = [(rng.uniform(8, 322), rng.uniform(8, 322)) for _ in range(46)]

    def nearest(p: Point) -> int:
        return min(range(len(sites)), key=lambda k: math.dist(p, sites[k]))

    def zone_of(chosen: set[int]) -> set[int]:
        def gap(p: Point) -> float:
            return min(route_dist(p, cells[k] + cells[k][:1]) for k in chosen)
        return {i for i, p in enumerate(repeaters) if nearest(p) in chosen or gap(p) <= 25}

    letters = "ABCDEFGHI"
    colours = ["#1565c0", "#6a1b9a", "#00838f", "#ef6c00", "#2e7d32", "#ad1457", "#5d4037", "#283593", "#827717"]

    def base(fills: str, outlines: str, title: str) -> str:
        edges = "".join(f'<path d="{path_d(c)} Z" fill="none" stroke="#b0bec5" stroke-width="1"/>' for c in cells)
        marks = "".join(dot(x, y, GREY, 4) for x, y in repeaters)
        centres = "".join(f'<rect x="{x - 5}" y="{y - 5}" width="10" height="10" fill="{INK}"/>'
                          + text(x + 8, y - 6, letters[k], 12, True) for k, (x, y) in enumerate(sites))
        return text(165, -14, title, 15, True, "middle") + fills + edges + outlines + marks + centres

    sep_fill = "".join(f'<path d="{path_d(cells[k])} Z" fill="{colours[k]}" fill-opacity="0.18"/>' for k in members)
    sep_out = "".join(f'<path d="{path_d(cells[k])} Z" fill="none" stroke="{colours[k]}" stroke-width="3" '
                      f'stroke-linejoin="round"/>' for k in members + [core])
    # Opaque fills drawn over a thick outline of every member cell: the inner halves of the
    # strokes are covered, only the outline of the whole zone stays (as in dok_voronoi()).
    sel_colour, nb_colour = "#4f9a52", "#b8d9b4"
    one_fill = ""
    one_out = "".join(f'<path d="{path_d(cells[k])} Z" fill="none" stroke="{INK}" stroke-width="6"/>' for k in members)
    one_out += (f'<path d="{path_d(cells[core])} Z" fill="{sel_colour}"/>'
                + "".join(f'<path d="{path_d(cells[k])} Z" fill="{nb_colour}"/>' for k in neighbours))
    one_out += "".join(f'<path d="{path_d(cells[k])} Z" fill="none" stroke="#78909c" stroke-width="1"/>' for k in members)

    sep_zones = [(letters[k], len(zone_of({k})), colours[k]) for k in members]
    union = zone_of(set(members))
    sep_total = sum(n for _l, n, _c in sep_zones)

    def display(x: float, rows: list[tuple[str, str, str]], summary: str, why: str) -> str:
        height = 34 + 19 * len(rows)
        out = (f'<rect x="{x}" y="440" width="330" height="{height}" rx="8" fill="#263238"/>'
               + text(x + 12, 460, t["dn_radio"], 12, True, color="#b2dfdb"))
        for i, (name, count, colour) in enumerate(rows):
            y = 482 + 19 * i
            out += (f'<rect x="{x + 12}" y="{y - 10}" width="10" height="10" fill="{colour}"/>'
                    + text(x + 30, y, f'{i + 1}  {name}', 13, color="#e0f2f1")
                    + text(x + 318, y, count, 13, anchor="end", color="#80cbc4"))
        out += text(x, 440 + height + 22, summary, 14, True) + text(x, 440 + height + 41, why, 13)
        return out

    left = display(25, [(t["dn_core"].format(k=letters[k]), t["dn_ch"].format(n=n), c) for (_l, n, c), k
                        in zip(sep_zones, members)],
                   t["dn_sep_sum"].format(z=len(members), c=sep_total), t["dn_sep_why"])
    right = display(405, [(t["dn_union"], t["dn_ch"].format(n=len(union)), sel_colour)],
                    t["dn_one_sum"].format(c=len(union)), t["dn_one_why"])
    y = 440 + 34 + 19 + 75
    legend = (f'<rect x="405" y="{y}" width="14" height="14" fill="{sel_colour}"/>' + text(427, y + 12, t["dn_sel"], 13)
              + f'<rect x="405" y="{y + 24}" width="14" height="14" fill="{nb_colour}"/>'
              + text(427, y + 36, t["dn_nb"], 13)
              + dot(412, y + 55, GREY, 4) + text(427, y + 60, t["dn_rep"], 13))
    height = 440 + 34 + 19 * len(members) + 60
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{height}" viewBox="0 0 760 {height}">
<rect width="760" height="{height}" fill="#f4f8ef"/>
{text(380, 30, t["dn_title"], 17, True, "middle")}
<g transform="translate(25,85)">{base(sep_fill, sep_out, t["dn_sep"])}</g>
<g transform="translate(405,85)">{base(one_fill, one_out, t["dn_one"])}</g>
{left}{right}{legend}
</svg>
"""


def render_png(svg_path: Path) -> None:
    # Not "offscreen": that platform has no fonts, every letter became a box.
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    _app = QGuiApplication.instance() or QGuiApplication([])
    renderer = QSvgRenderer(str(svg_path))
    size = renderer.defaultSize()
    image = QImage(size.width() * 2, size.height() * 2, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, image.width(), image.height()))
    painter.end()
    image.save(str(svg_path.with_suffix(".png")))


def main() -> None:
    for lang, t in TEXT.items():
        for stem, draw in (("radio-horizon-profile", profile), ("radio-horizon-map", map_view),
                            ("border-route", border_route),
                            ("geo-shapes", geo_shapes), ("waypoints-placement", waypoints_bk),
                            ("circle-distance-sort", circle_sort), ("data-flow", data_flow),
                            ("route-split", route_split), ("dok-voronoi", dok_voronoi), ("dok-neighbours", dok_neighbours),
                            ("roaming-shared-channel", roaming_shared)):
            path = HERE / f"{stem}.{lang}.svg"
            path.write_text(draw(t), encoding="utf-8")
            render_png(path)
            print(path.with_suffix(".png"))


if __name__ == "__main__":
    main()
