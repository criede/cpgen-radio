"""Draws the README's "key point" pictures (terrain profile and map view) in English and
German as SVG and renders each to PNG - PNG because the in-app document viewer
(QTextBrowser) shows it without the SVG plugin. Run: python assets/readme/make_images.py"""

from __future__ import annotations

import os
from pathlib import Path

HERE = Path(__file__).resolve().parent

TEXT = {
    "en": {
        "you": "You", "you_where": "where you usually are", "you_point": "= the zone's point", "a": "Repeater A", "a_d": "10 km, behind the ridge", "b": "Repeater B",
        "b_d": "60 km, on a mountain", "ok": "reachable", "no": "blocked by the ridge",
        "ridge": "ridge", "hill": "hill", "zone": "your geo-zone (radius)",
        "in": "inside the zone - always in", "out_ok": "outside, free line to you - added",
        "out_no": "outside, hidden by terrain - stays out",
        "title_p": "Terrain decides, not distance", "title_m": "Zone = what you reach from there",
    },
    "de": {
        "you": "Du", "you_where": "wo du dich aufhältst", "you_point": "= Punkt der Zone", "a": "Relais A", "a_d": "10 km, hinter dem Kamm", "b": "Relais B",
        "b_d": "60 km, auf einem Berg", "ok": "erreichbar", "no": "vom Kamm verdeckt",
        "ridge": "Kamm", "hill": "Hügel", "zone": "deine Geo-Zone (Radius)",
        "in": "in der Zone - immer drin", "out_ok": "außen, freie Sicht zu dir - kommt dazu",
        "out_no": "außen, vom Gelände verdeckt - bleibt draußen",
        "title_p": "Das Gelände entscheidet, nicht die Entfernung", "title_m": "Zone = was du von dort erreichst",
    },
}
FONT = 'font-family="Segoe UI, Helvetica, Arial, sans-serif"'
GREEN, RED, BLUE, INK = "#2e7d32", "#c62828", "#1565c0", "#263238"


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
<text x="{you[0]}" y="{you[1]+24}" text-anchor="middle" {FONT} font-size="16" font-weight="600" fill="{INK}">{t["you"]}</text>
<text x="{you[0]}" y="{you[1]+42}" text-anchor="middle" {FONT} font-size="13" fill="{INK}">{t["you_where"]}</text>
<text x="670" y="150" text-anchor="middle" {FONT} font-size="13" fill="#5d4a2a">{t["ridge"]}</text>
</svg>
'''


def map_view(t: dict[str, str]) -> str:
    """Repeaters inside the zone are always in it; the coverage check decides only about
    those outside: reachable ones are added, hidden ones stay out (owner)."""
    cx, cy, r = 290, 240, 85
    you = (cx, cy + 10)
    inside = [(318, 200), (248, 215), (340, 268)]
    # (repeater, where the path hits the terrain or None when the path is clear)
    outside_ok = [((110, 118), None), ((405, 420), None)]
    outside_no = [((490, 175), (428, 196)), ((505, 300), (433, 286)), ((185, 388), (228, 330))]
    ridge = "M410,110 C440,160 445,220 438,270 C432,310 420,330 400,345"

    def dot(x: float, y: float, color: str) -> str:
        return f'<circle cx="{x}" cy="{y}" r="9" fill="{color}" stroke="white" stroke-width="2"/>'

    def entry(row: int, color: str, text: str) -> str:
        y = 470 + row * 24
        return f'{dot(40, y, color)}<text x="56" y="{y+5}" {FONT} font-size="14" fill="{INK}">{text}</text>'

    paths = ""
    for (x, y), _ in outside_ok:
        paths += f'<line x1="{you[0]}" y1="{you[1]-20}" x2="{x}" y2="{y}" stroke="{GREEN}" stroke-width="2.5"/>'
    for (x, y), (bx, by) in outside_no:
        paths += (f'<line x1="{you[0]}" y1="{you[1]-20}" x2="{bx}" y2="{by}" stroke="{RED}" stroke-width="2.5"/>'
                  f'<line x1="{bx}" y1="{by}" x2="{x}" y2="{y}" stroke="{RED}" stroke-width="1.8" stroke-dasharray="5 4"/>'
                  f'<path d="M{bx-7},{by-7} l14,14 m0,-14 l-14,14" stroke="{RED}" stroke-width="3.5"/>')
    dots = "".join(dot(x, y, BLUE) for x, y in inside)
    dots += "".join(dot(x, y, GREEN) for (x, y), _ in outside_ok) + "".join(dot(x, y, RED) for (x, y), _ in outside_no)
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
{paths}{dots}{person(*you)}
<line x1="210" y1="300" x2="{you[0]-8}" y2="{you[1]-14}" stroke="{INK}" stroke-width="1.2" stroke-dasharray="3 3"/>
<rect x="6" y="278" width="204" height="44" rx="5" fill="white" stroke="{INK}" stroke-width="1"/>
<text x="108" y="296" text-anchor="middle" {FONT} font-size="14" font-weight="600" fill="{INK}">{t["you"]} - {t["you_where"]}</text>
<text x="108" y="314" text-anchor="middle" {FONT} font-size="12" fill="{INK}">{t["you_point"]}</text>
<text x="{cx}" y="{cy-r-10}" text-anchor="middle" {FONT} font-size="13" fill="#1565c0">{t["zone"]}</text>
{legend}
</svg>
'''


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
        for stem, draw in (("radio-horizon-profile", profile), ("radio-horizon-map", map_view)):
            path = HERE / f"{stem}.{lang}.svg"
            path.write_text(draw(t), encoding="utf-8")
            render_png(path)
            print(path.with_suffix(".png"))


if __name__ == "__main__":
    main()
