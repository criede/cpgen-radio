"""Draws the README's "key point" pictures (terrain profile and map view) in English and
German as SVG and renders each to PNG - PNG because the in-app document viewer
(QTextBrowser) shows it without the SVG plugin. Run: python assets/readme/make_images.py"""

from __future__ import annotations

import os
from pathlib import Path

HERE = Path(__file__).resolve().parent

TEXT = {
    "en": {
        "you": "You", "a": "Repeater A", "a_d": "10 km, behind the ridge", "b": "Repeater B",
        "b_d": "60 km, on a mountain", "ok": "reachable", "no": "blocked by the ridge",
        "ridge": "ridge", "zone": "your geo-zone (radius)", "in_no": "inside, not reachable - left out",
        "out_ok": "outside, reachable - taken in", "in_ok": "inside, reachable - taken in",
        "out_no": "outside, not reachable - left out",
        "title_p": "Terrain decides, not distance", "title_m": "Zone = what you reach from there",
    },
    "de": {
        "you": "Du", "a": "Relais A", "a_d": "10 km, hinter dem Kamm", "b": "Relais B",
        "b_d": "60 km, auf einem Berg", "ok": "erreichbar", "no": "vom Kamm verdeckt",
        "ridge": "Kamm", "zone": "deine Geo-Zone (Radius)", "in_no": "innen, nicht erreichbar - fehlt",
        "out_ok": "außen, erreichbar - kommt dazu", "in_ok": "innen, erreichbar - ist drin",
        "out_no": "außen, nicht erreichbar - fehlt",
        "title_p": "Das Gelände entscheidet, nicht die Entfernung", "title_m": "Zone = was du von dort erreichst",
    },
}
FONT = 'font-family="Segoe UI, Helvetica, Arial, sans-serif"'
GREEN, RED, GREY, INK = "#2e7d32", "#c62828", "#9e9e9e", "#263238"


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
<text x="670" y="150" text-anchor="middle" {FONT} font-size="13" fill="#5d4a2a">{t["ridge"]}</text>
</svg>
'''


def map_view(t: dict[str, str]) -> str:
    cx, cy, r = 300, 230, 110
    inside_no = [(366, 186), (262, 322)]
    inside_ok = [(250, 200)]
    outside_ok = [(120, 120), (470, 330)]
    outside_no = [(520, 110)]
    ridge = "M310,140 C340,170 360,200 380,260 C395,300 330,320 300,330"

    def dot(x: float, y: float, color: str) -> str:
        return f'<circle cx="{x}" cy="{y}" r="9" fill="{color}" stroke="white" stroke-width="2"/>'

    def entry(row: int, color: str, text: str) -> str:
        y = 400 + row * 24
        return f'{dot(40, y, color)}<text x="56" y="{y+5}" {FONT} font-size="14" fill="{INK}">{text}</text>'

    dots = "".join(dot(x, y, RED) for x, y in inside_no) + "".join(dot(x, y, GREEN) for x, y in inside_ok + outside_ok)
    dots += "".join(dot(x, y, GREY) for x, y in outside_no)
    legend = (
        entry(0, GREEN, t["in_ok"]) + entry(1, GREEN, t["out_ok"])
        + entry(2, RED, t["in_no"]) + entry(3, GREY, t["out_no"])
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="600" height="490" viewBox="0 0 600 490">
<rect width="600" height="490" fill="#f4f8ef"/>
<text x="300" y="30" text-anchor="middle" {FONT} font-size="20" font-weight="600" fill="{INK}">{t["title_m"]}</text>
<circle cx="{cx}" cy="{cy}" r="{r}" fill="#dcebf7" fill-opacity="0.6" stroke="#1565c0" stroke-width="2.5" stroke-dasharray="9 6"/>
<path d="{ridge}" fill="none" stroke="#8d7a55" stroke-width="7" stroke-linecap="round"/>
<text x="304" y="160" text-anchor="end" {FONT} font-size="13" fill="#5d4a2a">{t["ridge"]}</text>
<path d="M245,300 l18,-26 l18,26 Z M90,150 l30,-46 l30,46 Z M440,360 l30,-46 l30,46 Z" fill="#c8b48a" stroke="#8d7a55" stroke-width="1.5"/>
{dots}{person(cx - 40, cy + 12)}
<text x="{cx-40}" y="{cy+32}" text-anchor="middle" {FONT} font-size="14" font-weight="600" fill="{INK}">{t["you"]}</text>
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
