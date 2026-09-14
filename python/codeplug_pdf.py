"""Create an offline PDF handbook from a completed codeplug's saved view snapshot."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Callable, Iterable
import urllib.error
import urllib.request

from map_style import contrasting_text_color, mode_network_colors, mode_network_key


_OSM_TILE_SIZE = 256
_OSM_ATTRIBUTION = "© OpenStreetMap contributors"
_NATURAL_EARTH_COUNTRIES_URL = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
    "ne_110m_admin_0_countries.geojson"
)
_OVERVIEW_ZONE_COLORS = (
    "#c62828", "#1565c0", "#2e7d32", "#ef6c00", "#6a1b9a", "#00838f",
    "#ad1457", "#558b2f", "#4527a0", "#0277bd", "#9e6d00", "#37474f",
)


def _channel_access_tone(row: dict[str, Any]) -> str:
    """Keep DMR color codes and analog CTCSS values in their own radio modes."""
    if str(row.get("mode", "")).upper() == "DMR":
        color_code = row.get("color_code")
        return f"CC {color_code}" if color_code is not None else ""
    return "/".join(
        str(value)
        for value in (row.get("ctcss_uplink"), row.get("ctcss_downlink"))
        if value is not None
    )


def _combine_frequency_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse channels sharing one RX/TX pair while retaining every distinct property."""
    grouped: dict[tuple[float, float], list[dict[str, Any]]] = {}
    for row in rows:
        key = (
            round(float(row.get("rx_frequency") or 0), 5),
            round(float(row.get("tx_frequency") or 0), 5),
        )
        grouped.setdefault(key, []).append(row)

    def joined(group: list[dict[str, Any]], value) -> str:
        result = []
        for row in group:
            text = str(value(row) or "").strip()
            if text and text not in result:
                result.append(text)
        return ", ".join(result)

    combined = []
    for (rx_frequency, tx_frequency), group in grouped.items():
        combined.append({
            "name": joined(group, lambda row: row.get("name")),
            "rx_frequency": rx_frequency,
            "tx_frequency": tx_frequency,
            "access": joined(group, _channel_access_tone),
            "mode": joined(group, lambda row: row.get("mode")),
            "network": joined(group, lambda row: row.get("network")) or "-",
        })
    return combined


def _country_outlines(
    countries: set[str], cache_path: Path,
) -> list[dict[str, Any]]:
    """Load real Natural Earth borders; missing data is safer than invented diagonals."""
    from repeaters import COUNTRY_INFO

    if not cache_path.is_file():
        try:
            request = urllib.request.Request(
                _NATURAL_EARTH_COUNTRIES_URL,
                headers={"User-Agent": "cpgen-radio/1.0 (codeplug PDF country borders)"},
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                data = response.read()
            json.loads(data)
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = cache_path.with_suffix(f".{os.getpid()}.part")
            temporary.write_bytes(data)
            os.replace(temporary, cache_path)
        except (OSError, urllib.error.URLError, json.JSONDecodeError):
            return []
    try:
        geojson = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    country_by_iso = {iso: name for name, (iso, _prefix) in COUNTRY_INFO.items() if name in countries}
    outlines = []
    for feature in geojson.get("features") or []:
        properties = feature.get("properties") or {}
        iso = str(properties.get("ISO_A2_EH") or properties.get("ISO_A2") or "")
        country = country_by_iso.get(iso)
        if country is None:
            continue
        geometry = feature.get("geometry") or {}
        coordinates = geometry.get("coordinates") or []
        if geometry.get("type") == "Polygon":
            exterior_rings = [coordinates[0]] if coordinates else []
        elif geometry.get("type") == "MultiPolygon":
            exterior_rings = [polygon[0] for polygon in coordinates if polygon]
        else:
            exterior_rings = []
        polygons = [
            [(float(latitude), float(longitude)) for longitude, latitude in ring]
            for ring in exterior_rings if len(ring) >= 3
        ]
        if polygons:
            outlines.append({"name": country, "polygons": polygons})
    return outlines


def _overview_outlines(
    snapshot: dict[str, Any], documentation: dict[str, Any], country_cache_path: Path,
) -> list[dict[str, Any]]:
    """Build country and configured-zone outlines from this completed run's snapshot."""
    from codeplug import GeoZoneSpec, _geo_zone_hulls, _xy_to_latlon

    from repeaters import COUNTRY_INFO

    countries = {
        str(row.get("country")) for row in documentation.get("channels") or [] if row.get("country")
    }
    for group in documentation.get("all_groups") or []:
        zone_name = str(group.get("name", ""))
        if str(group.get("kind", "Zone")) != "Zone" or not zone_name.startswith("#"):
            continue
        countries.update(
            country for country, (_iso, prefix) in COUNTRY_INFO.items()
            if zone_name[1:].startswith(prefix + " ") or zone_name[1:] == prefix
        )
    outlines = _country_outlines(countries, country_cache_path)

    for zone in (snapshot.get("map") or {}).get("zones") or []:
        if zone.get("is_roaming") or zone.get("is_gps_roaming"):
            continue
        polygons = zone.get("cell_polygon") or []
        points = [tuple(point) for point in zone.get("points") or []]
        radius_km = float(zone.get("radius_km") or 0)
        if not polygons and points and radius_km > 0:
            spec = GeoZoneSpec(
                name=str(zone.get("name", "")), mode=str(zone.get("mode", "area")),
                radius_km=radius_km, points=points,
            )
            hulls_xy, origin_lat, origin_lon = _geo_zone_hulls(spec)
            polygons = [
                [_xy_to_latlon(x, y, origin_lat, origin_lon) for x, y in hull]
                for hull in hulls_xy
            ]
        if polygons:
            outlines.append({
                "name": str(zone.get("name", "")), "polygons": polygons,
                "label_anchor": zone.get("label_anchor"),
            })
    for index, outline in enumerate(outlines):
        outline["color"] = _OVERVIEW_ZONE_COLORS[index % len(_OVERVIEW_ZONE_COLORS)]
    return outlines


def _mercator_pixel(latitude: float, longitude: float, zoom: int) -> tuple[float, float]:
    latitude = max(-85.05112878, min(85.05112878, latitude))
    scale = _OSM_TILE_SIZE * (2 ** zoom)
    x = (longitude + 180.0) / 360.0 * scale
    sin_lat = math.sin(math.radians(latitude))
    y = (0.5 - math.log((1 + sin_lat) / (1 - sin_lat)) / (4 * math.pi)) * scale
    return x, y


def _map_view(rows: list[dict[str, Any]], pixel_width: int, pixel_height: int) -> tuple[int, float, float]:
    lats = [float(row["latitude"]) for row in rows]
    lons = [float(row["longitude"]) for row in rows]
    if len(rows) == 1:
        return 12, *_mercator_pixel(lats[0], lons[0], 12)
    for zoom in range(16, 2, -1):
        points = [_mercator_pixel(lat, lon, zoom) for lat, lon in zip(lats, lons)]
        xs, ys = [point[0] for point in points], [point[1] for point in points]
        if max(xs) - min(xs) <= pixel_width - 48 and max(ys) - min(ys) <= pixel_height - 48:
            return zoom, (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return 3, *_mercator_pixel(sum(lats) / len(lats), sum(lons) / len(lons), 3)


def _osm_background(
    rows: list[dict[str, Any]], pixel_width: int, pixel_height: int, cache_dir: Path,
    download_enabled: list[bool],
) -> tuple[Any | None, int, float, float]:
    """Compose the same OpenStreetMap raster tiles the Leaflet UI uses, with a cached fallback."""
    from PIL import Image

    zoom, center_x, center_y = _map_view(rows, pixel_width, pixel_height)
    left, top = center_x - pixel_width / 2, center_y - pixel_height / 2
    first_x, last_x = math.floor(left / _OSM_TILE_SIZE), math.floor((left + pixel_width - 1) / _OSM_TILE_SIZE)
    first_y, last_y = math.floor(top / _OSM_TILE_SIZE), math.floor((top + pixel_height - 1) / _OSM_TILE_SIZE)
    cache_dir.mkdir(parents=True, exist_ok=True)
    mosaic = Image.new("RGB", ((last_x - first_x + 1) * _OSM_TILE_SIZE, (last_y - first_y + 1) * _OSM_TILE_SIZE), "#f4f7f9")
    complete = True
    tile_count = 2 ** zoom
    for tile_y in range(first_y, last_y + 1):
        for tile_x in range(first_x, last_x + 1):
            wrapped_x = tile_x % tile_count
            if not 0 <= tile_y < tile_count:
                complete = False
                continue
            path = cache_dir / str(zoom) / str(wrapped_x) / f"{tile_y}.png"
            if not path.is_file() and download_enabled[0]:
                path.parent.mkdir(parents=True, exist_ok=True)
                request = urllib.request.Request(
                    f"https://tile.openstreetmap.org/{zoom}/{wrapped_x}/{tile_y}.png",
                    headers={"User-Agent": "cpgen-radio/1.0 (codeplug PDF map)"},
                )
                try:
                    with urllib.request.urlopen(request, timeout=12) as response:
                        data = response.read()
                    temporary = path.with_suffix(f".{os.getpid()}.part")
                    temporary.write_bytes(data)
                    os.replace(temporary, path)
                except (OSError, urllib.error.URLError):
                    download_enabled[0] = False
                    complete = False
                    continue
            if not path.is_file():
                complete = False
                continue
            try:
                with Image.open(path) as tile:
                    mosaic.paste(tile.convert("RGB"), ((tile_x - first_x) * _OSM_TILE_SIZE, (tile_y - first_y) * _OSM_TILE_SIZE))
            except OSError:
                complete = False
    crop_x = int(round(left - first_x * _OSM_TILE_SIZE))
    crop_y = int(round(top - first_y * _OSM_TILE_SIZE))
    image = mosaic.crop((crop_x, crop_y, crop_x + pixel_width, crop_y + pixel_height))
    return (image if complete or image.getbbox() else None), zoom, left, top


def generate_codeplug_pdf(
    snapshot: dict[str, Any], output_path: Path, logo_path: Path | None = None,
    tile_cache_dir: Path | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> Path:
    """Render the exact completed-run data, so later cache/config changes cannot alter the handbook."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.utils import ImageReader
        import reportlab
    except ImportError as exc:
        raise RuntimeError("PDF-Erzeugung braucht das Python-Paket 'reportlab'.") from exc

    documentation = snapshot.get("documentation")
    if not isinstance(documentation, dict):
        raise ValueError("Keine PDF-Daten vorhanden. Codeplug bitte neu erzeugen.")
    font_path = Path(reportlab.__file__).resolve().parent / "fonts" / "Vera.ttf"
    font_bold_path = Path(reportlab.__file__).resolve().parent / "fonts" / "VeraBd.ttf"
    pdfmetrics.registerFont(TTFont("Cpgen", str(font_path)))
    pdfmetrics.registerFont(TTFont("CpgenBold", str(font_bold_path)))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    width, height = A4
    canvas = Canvas(str(output_path), pagesize=(width, height), pageCompression=1)
    identity = snapshot.get("identity") or {}
    title = f"Codeplug {identity.get('radio_alias') or output_path.parent.name}"
    channels = list(documentation.get("channels") or [])
    map_cache = tile_cache_dir or output_path.parent / ".map-tile-cache"
    tile_download_enabled = [True]

    def header(subtitle: str) -> float:
        canvas.setFont("CpgenBold", 16)
        canvas.drawString(32, height - 32, title)
        canvas.setFont("Cpgen", 8)
        identity_right = width - 70 if logo_path is not None and logo_path.is_file() else width - 32
        callsign = str(identity.get("callsign") or identity.get("radio_alias") or "")
        radio_id = str(identity.get("radio_id") or "")
        canvas.drawRightString(identity_right, height - 28, f"Rufzeichen: {callsign}  |  DMR-ID: {radio_id}")
        if logo_path is not None and logo_path.is_file():
            # Portrait pages are narrower, but the header rule remains at height - 57.
            # Keep the logo wholly above it instead of letting its lower edge cover the
            # rule and visually collide with the identity line.
            canvas.drawImage(str(logo_path), width - 62, height - 48, 26, 26, preserveAspectRatio=True, mask="auto")
        canvas.setFont("CpgenBold", 12)
        canvas.drawString(32, height - 51, subtitle)
        canvas.setStrokeColor(colors.HexColor("#b8c2cc"))
        canvas.line(32, height - 57, width - 32, height - 57)
        return height - 70

    def finish_page() -> None:
        canvas.setFont("Cpgen", 7)
        canvas.setFillColor(colors.HexColor("#667085"))
        canvas.drawRightString(width - 32, 18, f"Seite {canvas.getPageNumber()}")
        canvas.setFillColor(colors.black)
        canvas.showPage()

    def finish_duplex_blank_page() -> None:
        canvas.setFont("Cpgen", 7)
        canvas.setFillColor(colors.HexColor("#98a2b3"))
        canvas.drawCentredString(width / 2, height / 2, "Leerseite für doppelseitigen Druck")
        finish_page()

    def draw_map(
        rows: list[dict[str, Any]], x: float, y: float, w: float, h: float, labels: bool,
        outlines: list[dict[str, Any]] | None = None, show_outline_labels: bool = True,
        show_legend: bool = True,
    ) -> None:
        canvas.setFillColor(colors.HexColor("#f4f7f9"))
        canvas.setStrokeColor(colors.HexColor("#9aa7b2"))
        canvas.rect(x, y, w, h, fill=1, stroke=1)
        located = [r for r in rows if r.get("latitude") is not None and r.get("longitude") is not None]
        outlines = outlines or []
        if not located:
            canvas.setFillColor(colors.HexColor("#667085"))
            canvas.setFont("Cpgen", 9)
            canvas.drawCentredString(x + w / 2, y + h / 2, "Keine Geokoordinaten")
            return
        viewport_rows = list(located)
        for outline in outlines:
            viewport_rows.extend(
                {"latitude": point[0], "longitude": point[1]}
                for polygon in outline.get("polygons") or [] for point in polygon
            )
        pixel_width, pixel_height = max(256, round(w * 2)), max(180, round(h * 2))
        background, zoom, left, top = _osm_background(
            viewport_rows, pixel_width, pixel_height, map_cache, tile_download_enabled
        )
        if background is not None:
            canvas.drawImage(ImageReader(background), x, y, w, h, preserveAspectRatio=False)
        canvas.setFont("Cpgen", 5.5)
        canvas.setFillColor(colors.HexColor("#384250"))
        canvas.drawRightString(x + w - 3, y + 3, _OSM_ATTRIBUTION)
        entries = [(row.get("name"), row.get("latitude"), row.get("longitude"), row.get("mode"), row.get("network")) for row in located]
        marker_colors = mode_network_colors(entries)
        legend_height = 15 + 10 * len(marker_colors)
        legend_width = min(w * 0.48, 132)
        legend_x, legend_y = x + 5, y + h - legend_height - 5
        outline_labels = []
        for outline in outlines:
            color = colors.HexColor(str(outline["color"]))
            canvas.setStrokeColor(color)
            canvas.setLineWidth(1.15)
            all_points = []
            for polygon in outline.get("polygons") or []:
                projected = []
                for latitude, longitude in polygon:
                    px, py = _mercator_pixel(float(latitude), float(longitude), zoom)
                    projected.append((
                        x + (px - left) / pixel_width * w,
                        y + h - (py - top) / pixel_height * h,
                    ))
                if len(projected) < 2:
                    continue
                path = canvas.beginPath()
                path.moveTo(*projected[0])
                for point in projected[1:]:
                    path.lineTo(*point)
                path.close()
                canvas.drawPath(path, fill=0, stroke=1)
                all_points.extend(projected)
            anchor = outline.get("label_anchor")
            if anchor:
                px, py = _mercator_pixel(float(anchor[0]), float(anchor[1]), zoom)
                label_x = x + (px - left) / pixel_width * w
                label_y = y + h - (py - top) / pixel_height * h
            elif all_points:
                label_x = sum(point[0] for point in all_points) / len(all_points)
                label_y = sum(point[1] for point in all_points) / len(all_points)
            else:
                continue
            outline_labels.append((str(outline.get("name", "")), label_x, label_y, color))
        canvas.setFont("CpgenBold", 6.5)
        occupied_outline_labels = (
            [(legend_x - 2, legend_y - 2, legend_x + legend_width + 2, y + h)]
            if show_legend else []
        )
        for label, label_x, label_y, color in (outline_labels if show_outline_labels else []):
            label_width = canvas.stringWidth(label, "CpgenBold", 6.5) + 6
            candidates = [(0, 0)] + [
                candidate for distance in range(10, max(20, round(h)), 10)
                for candidate in ((0, distance), (0, -distance), (label_width / 2 + 5, distance),
                                  (-label_width / 2 - 5, -distance))
            ]
            choices = []
            for dx, dy in candidates:
                lx = min(max(label_x - label_width / 2 + dx, x + 2), x + w - label_width - 2)
                ly = min(max(label_y - 4 + dy, y + 8), y + h - 12)
                rect = (lx, ly, lx + label_width, ly + 10)
                overlap = sum(
                    max(0.0, min(rect[2], other[2]) - max(rect[0], other[0]))
                    * max(0.0, min(rect[3], other[3]) - max(rect[1], other[1]))
                    for other in occupied_outline_labels
                )
                choices.append((overlap, lx, ly, rect))
                if overlap == 0:
                    break
            _overlap, label_x, label_y, label_rect = min(choices, key=lambda choice: choice[0])
            occupied_outline_labels.append(label_rect)
            canvas.setFillColor(colors.Color(1, 1, 1, alpha=0.82))
            canvas.roundRect(label_x, label_y, label_width, 10, 2, fill=1, stroke=0)
            canvas.setFillColor(color)
            canvas.drawCentredString(label_x + label_width / 2, label_y + 3, label)
        markers: list[tuple[dict[str, Any], float, float]] = []
        for row in located:
            px, py = _mercator_pixel(float(row["latitude"]), float(row["longitude"]), zoom)
            sx = x + (px - left) / pixel_width * w
            sy = y + h - (py - top) / pixel_height * h
            marker_color = marker_colors[mode_network_key(row.get("mode"), row.get("network"))]
            canvas.setFillColor(colors.HexColor(marker_color))
            canvas.circle(sx, sy, 2.4, fill=1, stroke=0)
            markers.append((row, sx, sy))
        legend_line_height = 10
        legend_height = 15 + legend_line_height * len(marker_colors)
        if labels:
            # Place the longer labels first. Each one tries positions around its marker and
            # takes the first free rectangle; dense maps fall back to the position with the
            # smallest overlap. Drawing labels after every point also keeps their gray boxes
            # from hiding markers that happen to be rendered later.
            occupied = [(legend_x - 2, legend_y - 2, legend_x + legend_width + 2, y + h)]
            label_rows = []
            for row, sx, sy in sorted(
                markers,
                key=lambda item: len(str(item[0].get("name") or "")),
                reverse=True,
            ):
                label = str(row.get("name") or "")
                label_color = marker_colors[mode_network_key(row.get("mode"), row.get("network"))]
                label_width = canvas.stringWidth(label, "Cpgen", 5.5) + 4
                label_height = 9
                vertical_offsets = [-2]
                for distance in range(10, max(20, round(h)), 10):
                    vertical_offsets.extend((-2 + distance, -2 - distance))
                candidates = tuple(
                    candidate
                    for dy in vertical_offsets
                    for candidate in ((4, dy), (-4 - label_width, dy))
                )
                choices = []
                for dx, dy in candidates:
                    lx = min(max(sx + dx, x + 1), x + w - label_width - 1)
                    ly = min(max(sy + dy, y + 7), y + h - label_height - 1)
                    rect = (lx, ly, lx + label_width, ly + label_height)
                    overlap = sum(
                        max(0.0, min(rect[2], other[2]) - max(rect[0], other[0]))
                        * max(0.0, min(rect[3], other[3]) - max(rect[1], other[1]))
                        for other in occupied
                    )
                    choices.append((overlap, lx, ly, rect))
                    if overlap == 0:
                        break
                _overlap, label_x, label_y, label_rect = min(choices, key=lambda choice: choice[0])
                occupied.append(label_rect)
                label_rows.append(
                    (label, sx, sy, label_x, label_y, label_width, label_height, label_color)
                )
            canvas.setFont("Cpgen", 5.5)
            for label, sx, sy, label_x, label_y, label_width, label_height, label_color in label_rows:
                canvas.setStrokeColor(colors.HexColor("#9aa0a6"))
                canvas.setLineWidth(0.35)
                canvas.line(sx, sy, min(max(sx, label_x), label_x + label_width), label_y + label_height / 2)
                canvas.setFillColor(colors.HexColor(label_color))
                canvas.roundRect(label_x, label_y, label_width, label_height, 1.5, fill=1, stroke=0)
                canvas.setFillColor(colors.HexColor(contrasting_text_color(label_color)))
                canvas.drawString(label_x + 2, label_y + 2.2, label)
        if show_legend:
            canvas.setFillColor(colors.Color(1, 1, 1, alpha=0.88))
            canvas.setStrokeColor(colors.HexColor("#7b8794"))
            canvas.rect(legend_x, legend_y, legend_width, legend_height, fill=1, stroke=1)
            canvas.setFillColor(colors.black)
            canvas.setFont("CpgenBold", 6.5)
            canvas.drawString(legend_x + 5, legend_y + legend_height - 10, "Relais")
            canvas.setFont("Cpgen", 6)
            line_y = legend_y + legend_height - 20
            for key, color in marker_colors.items():
                canvas.setFillColor(colors.HexColor(color))
                canvas.circle(legend_x + 8, line_y + 2, 2.5, fill=1, stroke=0)
                canvas.setFillColor(colors.black)
                canvas.drawString(legend_x + 14, line_y, key)
                line_y -= legend_line_height

    columns = [("Kanal", 134), ("RX MHz", 54), ("TX MHz", 54), ("CC/CTCSS", 72), ("Mode", 42), ("Netz", 98)]
    def draw_table(title_text: str, rows: Iterable[dict[str, Any]], y: float) -> None:
        table_rows = _combine_frequency_rows(rows)
        index = 0
        while index < len(table_rows) or index == 0:
            if y < 76:
                finish_page()
                y = header(f"{title_text} (Fortsetzung)")
            canvas.setFont("CpgenBold", 9)
            canvas.drawString(32, y, title_text)
            y -= 13
            canvas.setFillColor(colors.HexColor("#e5e9ee"))
            canvas.rect(32, y - 11, sum(c[1] for c in columns), 14, fill=1, stroke=0)
            canvas.setFillColor(colors.black)
            canvas.setFont("CpgenBold", 7)
            cx = 34
            for label, col_width in columns:
                canvas.drawString(cx, y - 7, label)
                cx += col_width
            y -= 15
            if not table_rows:
                canvas.setFont("Cpgen", 7)
                canvas.drawString(34, y - 7, "Keine")
                y -= 13
                index = 1
            while index < len(table_rows) and y >= 44:
                row = table_rows[index]
                values = [row.get("name", ""), f"{row.get('rx_frequency', 0):.4f}", f"{row.get('tx_frequency', 0):.4f}", row.get("access", ""), row.get("mode", ""), row.get("network") or "-"]
                cx = 34
                for value, (_, col_width) in zip(values, columns):
                    text = str(value)
                    font_size = 6.5
                    while font_size > 4.5 and canvas.stringWidth(text, "Cpgen", font_size) > col_width - 5:
                        font_size -= 0.25
                    while canvas.stringWidth(text, "Cpgen", font_size) > col_width - 5 and len(text) > 2:
                        text = text[:-2] + "…"
                    canvas.setFont("Cpgen", font_size)
                    canvas.drawString(cx, y - 7, text)
                    cx += col_width
                canvas.setStrokeColor(colors.HexColor("#e5e9ee"))
                canvas.line(32, y - 10, 32 + sum(c[1] for c in columns), y - 10)
                y -= 12
                index += 1
            if index < len(table_rows):
                finish_page()
                y = header(f"{title_text} (Fortsetzung)")

    y = header("Übersicht - alle Relais und Zonen")
    draw_map(
        channels, 32, 48, width - 64, y - 53, False,
        _overview_outlines(
            snapshot, documentation, map_cache.parent / "natural-earth-countries-110m.geojson"
        ),
        show_outline_labels=False, show_legend=False,
    )
    finish_page()

    groups = list(documentation.get("map_groups") or [])
    if progress_callback is not None:
        progress_callback(0, len(groups))
    for group_index, group in enumerate(groups, start=1):
        members = list(group.get("channels") or [])
        if canvas.getPageNumber() % 2 != 0:
            finish_duplex_blank_page()
        subtitle = f"{group.get('kind', 'Zone')}: {group.get('name', '')}"
        y = header(subtitle)
        draw_map(members, 32, 48, width - 64, y - 53, True)
        finish_page()
        y = header(subtitle)
        draw_table("Enthaltene Kanäle", members, y)
        finish_page()
        if progress_callback is not None:
            progress_callback(group_index, len(groups))

    mapped_group_keys = {
        (str(group.get("kind", "Zone")), str(group.get("name", ""))) for group in groups
    }
    remaining_groups = [
        group for group in documentation.get("all_groups") or []
        if (str(group.get("kind", "Zone")), str(group.get("name", ""))) not in mapped_group_keys
    ]
    y = header("Tabellen aller Zonen und Listen")
    for group in remaining_groups:
        draw_table(f"{group.get('kind', 'Zone')}: {group.get('name', '')}", group.get("channels") or [], y)
        finish_page()
        y = header("Tabellen aller Zonen und Listen (Fortsetzung)")
    draw_table("Kanäle ohne Kartendarstellung", documentation.get("unmapped_channels") or [], y)
    finish_page()
    canvas.save()
    return output_path
