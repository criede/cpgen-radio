"""Create an offline PDF handbook from a completed codeplug's saved view snapshot."""

from __future__ import annotations

import io
import json
import math
import os
from pathlib import Path
from typing import Any, Callable, Iterable
import urllib.error
import urllib.request

from i18n import tr
import map_tiles
from map_style import contrasting_text_color, mode_network_colors, mode_network_key
from source_cache import read_response, write_atomic


_OSM_TILE_SIZE = 256
_TILE_FORMATS = ("PNG", "JPEG", "WEBP")
# Retina tiles are 512 px; anything larger is not a map tile.
_MAX_TILE_PIXELS = 1024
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
        (f"D{dcs}" if dcs else str(ctcss))
        for ctcss, dcs in ((row.get("ctcss_uplink"), row.get("dcs_uplink")),
                           (row.get("ctcss_downlink"), row.get("dcs_downlink")))
        if (dcs or ctcss) is not None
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
            # A combined row marks Roaming/Scanliste membership if ANY of its constituent
            # channels is a member - see _build_view_snapshot()'s own roaming_lists/scan_lists
            # per-channel fields (by channel identity, not name, since the same-named channel
            # can be duplicated per list). Rendered as compact "R"/"S" markers, not the
            # specific list name(s) - narrow columns, and a zone's own table is virtually
            # always looking at that SAME zone's own derived roaming/scan list anyway.
            "roaming": any(row.get("roaming_lists") for row in group),
            "scan": any(row.get("scan_lists") for row in group),
            "aprs_listen_only": any(row.get("aprs_listen_only") for row in group),
            # Transmitting allowed only if every channel on the pair allows it.
            "transmit": not any(row.get("listen_only") for row in group),
        })
    return combined


def _country_outlines(
    countries: set[str], cache_path: Path,
) -> list[dict[str, Any]]:
    """Load real Natural Earth borders; missing data is safer than invented diagonals."""
    import country_borders

    geojson = country_borders.load_geojson(cache_path, "110m")
    if geojson is None:
        return []
    outlines = []
    for country, geometry in country_borders.country_features(geojson, countries).items():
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
    download_enabled: list[bool], map_provider: str | None = None,
) -> tuple[Any | None, int, float, float]:
    """Compose the raster tiles of the configured map type (map_tiles.py), the same the
    Leaflet UI shows, with a cached fallback."""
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
                    map_tiles.tile_url(map_provider, zoom, wrapped_x, tile_y),
                    headers={"User-Agent": "cpgen-radio/1.0 (codeplug PDF map)"},
                )
                try:
                    with urllib.request.urlopen(request, timeout=12) as response:
                        data = read_response(response)
                    write_atomic(path, data)
                except (OSError, urllib.error.URLError):
                    download_enabled[0] = False
                    complete = False
                    continue
            if not path.is_file():
                complete = False
                continue
            try:
                # A tile server's answer is untrusted: only raster formats, only tile-sized
                # (a decompression bomb is refused before decoding).
                with Image.open(path, formats=_TILE_FORMATS) as tile:
                    if tile.width > _MAX_TILE_PIXELS or tile.height > _MAX_TILE_PIXELS:
                        raise ValueError(f"tile {path} is {tile.width}x{tile.height}")
                    mosaic.paste(tile.convert("RGB"), ((tile_x - first_x) * _OSM_TILE_SIZE, (tile_y - first_y) * _OSM_TILE_SIZE))
            except (OSError, ValueError, Image.DecompressionBombError):
                path.unlink(missing_ok=True)  # fetched again next time, not reused broken
                complete = False
    crop_x = int(round(left - first_x * _OSM_TILE_SIZE))
    crop_y = int(round(top - first_y * _OSM_TILE_SIZE))
    image = mosaic.crop((crop_x, crop_y, crop_x + pixel_width, crop_y + pixel_height))
    return (image if complete or image.getbbox() else None), zoom, left, top


def generate_codeplug_pdf(
    snapshot: dict[str, Any], output_path: Path, logo_path: Path | None = None,
    tile_cache_dir: Path | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    map_provider: str | None = None,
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
        raise RuntimeError("PDF generation needs the Python package 'reportlab'.") from exc

    documentation = snapshot.get("documentation")
    if not isinstance(documentation, dict):
        raise ValueError(tr("Keine PDF-Daten vorhanden. Codeplug bitte neu erzeugen."))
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
    from reportlab.lib.utils import simpleSplit

    attributions = [tr(text) for text, _url in documentation.get("source_attributions") or []]
    source_lines = simpleSplit(
        tr("Relaisdaten: {sources}").format(sources="; ".join(attributions)), "Cpgen", 5.5, width - 64,
    ) if attributions else []
    tile_download_enabled = [True]
    # The document is laid out twice: a first "dry" pass (maps skipped) only records on which page
    # every zone/list starts, so the clickable table of contents on page 1 can show page numbers.
    dry_run = [False]
    start_pages: dict[str, int] = {}

    def mark(key: str) -> None:
        """Named PDF destination at the current page (the TOC links to it) + its page number."""
        start_pages[key] = canvas.getPageNumber()
        if not dry_run[0]:
            canvas.bookmarkPage(key)

    def header(subtitle: str) -> float:
        canvas.setFont("CpgenBold", 16)
        canvas.drawString(32, height - 32, title)
        canvas.setFont("Cpgen", 8)
        identity_right = width - 70 if logo_path is not None and logo_path.is_file() else width - 32
        callsign = str(identity.get("callsign") or identity.get("radio_alias") or "")
        radio_id = str(identity.get("radio_id") or "")
        canvas.drawRightString(
            identity_right, height - 28,
            tr("Rufzeichen: {callsign}  |  DMR-ID: {radio_id}").format(callsign=callsign, radio_id=radio_id),
        )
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
        canvas.drawString(32, 18, tr("R = Mitglied einer Roaming-Liste, S = Mitglied einer Scanliste"))
        canvas.drawRightString(width - 32, 18, tr("Seite {number}").format(number=canvas.getPageNumber()))
        # Every page may be passed around alone, so each names the data sources.
        canvas.setFont("Cpgen", 5.5)
        for index, line in enumerate(source_lines[:2]):
            canvas.drawString(32, 10 - index * 6, line)
        canvas.setFillColor(colors.black)
        canvas.showPage()

    def finish_duplex_blank_page() -> None:
        canvas.setFont("Cpgen", 7)
        canvas.setFillColor(colors.HexColor("#98a2b3"))
        canvas.drawCentredString(width / 2, height / 2, tr("Leerseite für doppelseitigen Druck"))
        finish_page()

    def draw_map(
        rows: list[dict[str, Any]], x: float, y: float, w: float, h: float, labels: bool,
        outlines: list[dict[str, Any]] | None = None, show_outline_labels: bool = True,
        show_legend: bool = True,
    ) -> None:
        if dry_run[0]:
            return  # page counting pass: a map is always exactly one page, nothing to measure
        canvas.setFillColor(colors.HexColor("#f4f7f9"))
        canvas.setStrokeColor(colors.HexColor("#9aa7b2"))
        canvas.rect(x, y, w, h, fill=1, stroke=1)
        located = [r for r in rows if r.get("latitude") is not None and r.get("longitude") is not None]
        outlines = outlines or []
        if not located:
            canvas.setFillColor(colors.HexColor("#667085"))
            canvas.setFont("Cpgen", 9)
            canvas.drawCentredString(x + w / 2, y + h / 2, tr("Keine Geokoordinaten"))
            return
        viewport_rows = list(located)
        for outline in outlines:
            viewport_rows.extend(
                {"latitude": point[0], "longitude": point[1]}
                for polygon in outline.get("polygons") or [] for point in polygon
            )
        pixel_width, pixel_height = max(256, round(w * 2)), max(180, round(h * 2))
        background, zoom, left, top = _osm_background(
            viewport_rows, pixel_width, pixel_height, map_cache, tile_download_enabled, map_provider
        )
        if background is not None:
            canvas.drawImage(ImageReader(background), x, y, w, h, preserveAspectRatio=False)
        canvas.setFont("Cpgen", 5.5)
        canvas.setFillColor(colors.HexColor("#384250"))
        canvas.drawRightString(x + w - 3, y + 3, map_tiles.provider(map_provider)["attribution"])
        entries = [(row.get("name"), row.get("latitude"), row.get("longitude"), row.get("mode"), row.get("network")) for row in located]
        marker_colors = mode_network_colors(entries)
        has_estimated = any(row.get("location_estimated") for row in located)
        legend_height = 15 + 10 * (len(marker_colors) + (1 if has_estimated else 0))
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
            if row.get("location_estimated"):
                # Estimated (geocoded city) location: square instead of circle.
                canvas.rect(sx - 2.2, sy - 2.2, 4.4, 4.4, fill=1, stroke=0)
            else:
                canvas.circle(sx, sy, 2.4, fill=1, stroke=0)
            markers.append((row, sx, sy))
        legend_line_height = 10
        legend_height = 15 + legend_line_height * (len(marker_colors) + (1 if has_estimated else 0))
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
                for distance in range(14, max(28, round(h)), 14):
                    vertical_offsets.extend((-2 + distance, -2 - distance))
                candidates = tuple(
                    candidate
                    for dy in vertical_offsets
                    for candidate in ((7, dy), (-7 - label_width, dy))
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
                canvas.setLineWidth(0.7)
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
            canvas.drawString(legend_x + 5, legend_y + legend_height - 10, tr("Relais"))
            canvas.setFont("Cpgen", 6)
            line_y = legend_y + legend_height - 20
            for key, color in marker_colors.items():
                canvas.setFillColor(colors.HexColor(color))
                canvas.circle(legend_x + 8, line_y + 2, 2.5, fill=1, stroke=0)
                canvas.setFillColor(colors.black)
                canvas.drawString(legend_x + 14, line_y, key)
                line_y -= legend_line_height
            if has_estimated:
                canvas.setFillColor(colors.HexColor("#9aa0a6"))
                canvas.rect(legend_x + 5.7, line_y - 0.3, 4.6, 4.6, fill=1, stroke=0)
                canvas.setFillColor(colors.black)
                canvas.drawString(legend_x + 14, line_y, tr("Geschätzter Standort"))
                line_y -= legend_line_height

    # Fixed-width columns first, "Kanal" takes whatever's left of the full available row
    # width (same width draw_map() already uses, width - 64) - explicitly requested: use the
    # full page width rather than leaving an unused right-hand margin, so the "Kanal" column
    # (by far the most variable-length one - a combined row can join several repeater names,
    # see _combine_frequency_rows()) gets real room instead of needing a tiny font. "R"/"S"
    # mark Roaming-Liste/Scanliste membership (see _combine_frequency_rows()' own "roaming"/
    # "scan" fields) instead of Roaming zones/Scan lists getting their own separate map+table
    # pages any more.
    _FIXED_COLUMNS = [
        ("RX MHz", 46), ("TX MHz", 46), ("CC/CTCSS", 66), (tr("Mode"), 36), (tr("Netz"), 88),
        ("R", 14), ("S", 14),
    ]
    _TABLE_WIDTH = width - 64
    columns = [(tr("Kanal"), _TABLE_WIDTH - sum(w for _, w in _FIXED_COLUMNS))] + _FIXED_COLUMNS
    _KANAL_MAX_LINES = 2
    _LINE_HEIGHT = 7.2

    def wrap_cell(text: str, font_name: str, max_width: float, max_lines: int) -> tuple[list[str], float]:
        """Word-wraps `text` (splitting on plain spaces - _combine_frequency_rows() already
        joins several names with ", ", so a comma-space is always a valid break point) into
        at most `max_lines` lines, at the largest font size (6.5 down to 4.5, same range the
        other columns' shrink-to-fit already used) where every line fits `max_width` and
        every word was placed. Falls back to the smallest size with the last line truncated
        by an ellipsis (including character-by-character, for a single word still too wide
        on its own) if nothing fit even at that point - keeps names readable at a normal
        size in the common case instead of shrinking illegibly small, per-cell."""
        words = text.split(" ")

        def layout(font_size: float) -> tuple[list[str], list[str]]:
            lines: list[str] = []
            remaining = list(words)
            while remaining and len(lines) < max_lines:
                line = remaining.pop(0)
                while remaining and canvas.stringWidth(f"{line} {remaining[0]}", font_name, font_size) <= max_width:
                    line = f"{line} {remaining.pop(0)}"
                lines.append(line)
            return lines, remaining

        for font_size in (6.5, 6.0, 5.5, 5.0, 4.5):
            lines, remaining = layout(font_size)
            if not remaining and all(canvas.stringWidth(line, font_name, font_size) <= max_width for line in lines):
                return lines, font_size
        font_size = 4.5
        lines, remaining = layout(font_size)
        last = lines[-1] if lines else ""
        if remaining or canvas.stringWidth(last, font_name, font_size) > max_width:
            while last and canvas.stringWidth(last + "…", font_name, font_size) > max_width and len(last) > 1:
                last = last[:-1]
            last = (last + "…") if last else "…"
        lines = (lines[:-1] + [last]) if lines else [last]
        return lines, font_size

    def draw_note(text: str, y: float) -> float:
        """A small wrapped note right below a table."""
        lines = simpleSplit(text, "Cpgen", 6.5, sum(c[1] for c in columns) - 4)
        if y - 9 * len(lines) < 32:
            finish_page()
            y = header(tr("Tabellen aller Zonen und Listen"))
        canvas.setFont("Cpgen", 6.5)
        canvas.setFillColor(colors.HexColor("#475467"))
        for line in lines:
            canvas.drawString(34, y - 8, line)
            y -= 9
        canvas.setFillColor(colors.black)
        return y - 2

    def draw_table(title_text: str, rows: Iterable[dict[str, Any]], y: float, mark_key: str | None = None,
                   business: bool = False) -> float:
        """`business`: the business radio section - its "Netz" column says per channel whether
        the radio may transmit, and R/S stay empty (never in a scan list, DECISIONS #617)."""
        table_rows = _combine_frequency_rows(rows)
        index = 0
        while index < len(table_rows) or index == 0:
            if y < 76:
                finish_page()
                y = header(tr("{title} (Fortsetzung)").format(title=title_text))
            if mark_key is not None:
                mark(mark_key)
                mark_key = None
            canvas.setFont("CpgenBold", 9)
            canvas.drawString(32, y, title_text)
            y -= 13
            canvas.setFillColor(colors.HexColor("#e5e9ee"))
            canvas.rect(32, y - 11, sum(c[1] for c in columns), 14, fill=1, stroke=0)
            canvas.setFillColor(colors.black)
            canvas.setFont("CpgenBold", 7)
            cx = 34
            for label, col_width in columns:
                canvas.drawString(cx, y - 7, tr("Senden") if business and label == tr("Netz") else label)
                cx += col_width
            y -= 15
            if not table_rows:
                canvas.setFont("Cpgen", 7)
                canvas.drawString(34, y - 7, tr("Keine"))
                y -= 13
                index = 1
            kanal_width = columns[0][1]
            while index < len(table_rows):
                row = table_rows[index]
                kanal_lines, kanal_font_size = wrap_cell(
                    str(row.get("name", "")), "Cpgen", kanal_width - 5, _KANAL_MAX_LINES
                )
                row_height = 12 + _LINE_HEIGHT * (len(kanal_lines) - 1)
                if y - row_height < 32:
                    break
                canvas.setFont("Cpgen", kanal_font_size)
                for line_index, line in enumerate(kanal_lines):
                    canvas.drawString(34, y - 7 - _LINE_HEIGHT * line_index, line)
                other_values = [
                    f"{row.get('rx_frequency', 0):.4f}", f"{row.get('tx_frequency', 0):.4f}",
                    row.get("access", ""), row.get("mode", ""),
                    (tr("erlaubt") if row.get("transmit") else tr("nur Empfang")) if business
                    else row.get("network") or "-",
                    "R" if row.get("roaming") else "", "S" if row.get("scan") else "",
                ]
                cx = 34 + kanal_width
                for value, (_, col_width) in zip(other_values, _FIXED_COLUMNS):
                    text = str(value)
                    font_size = 6.5
                    while font_size > 4.5 and canvas.stringWidth(text, "Cpgen", font_size) > col_width - 5:
                        font_size -= 0.25
                    while canvas.stringWidth(text, "Cpgen", font_size) > col_width - 5 and len(text) > 2:
                        text = text[:-2] + "…"
                    canvas.setFont("CpgenBold" if text in ("R", "S") else "Cpgen", font_size)
                    canvas.drawString(cx, y - 7, text)
                    cx += col_width
                canvas.setStrokeColor(colors.HexColor("#e5e9ee"))
                canvas.line(32, y - row_height + 2, 32 + sum(c[1] for c in columns), y - row_height + 2)
                y -= row_height
                index += 1
            if index < len(table_rows):
                finish_page()
                y = header(tr("{title} (Fortsetzung)").format(title=title_text))
        if any(row.get("aprs_listen_only") for row in table_rows):
            y = draw_note(tr(
                "Hinweis: Dieses Gerät beherrscht kein analoges APRS. Der APRS-Kanal dient nur "
                "zum Mithören der APRS-Frequenz - das Gerät selbst sendet keine Positionsmeldungen "
                "und wertet empfangene APRS-Meldungen nicht aus."
            ), y)
        # A gap before whatever comes next - without it, a caller chaining several tables
        # onto the same page (see the "Tabellen aller Zonen und Listen" loop below) would
        # draw the next table's own title flush against this one's last row, overlapping it.
        return y - 16

    groups = list(documentation.get("map_groups") or [])
    mapped_group_keys = {
        (str(group.get("kind", "Zone")), str(group.get("name", ""))) for group in groups
    }
    # The handbook follows the codeplug's own zone order (all_groups is codeplug.zones in
    # device order), so a zone sits where the radio shows it; a zone with a map gets its map
    # and table pages in place, a run of zones without one shares chained table pages.
    ordered_groups: list[tuple[dict, bool]] = [
        (group, (str(group.get("kind", "Zone")), str(group.get("name", ""))) in mapped_group_keys)
        for group in documentation.get("all_groups") or groups
    ]
    unmapped_channels = documentation.get("unmapped_channels") or []
    # (destination key, label) in document order - the table of contents on page 1.
    toc_entries: list[tuple[str, str]] = [
        (f"group{i}", f"{group.get('kind', 'Zone')}: {group.get('name', '')}")
        for i, (group, _mapped) in enumerate(ordered_groups)
    ]
    if unmapped_channels:
        toc_entries.append(("unmapped", tr("Kanäle ohne Kartendarstellung")))

    _TOC_LINE = 7.0
    _TOC_FONT = 5.6

    def draw_toc(top: float) -> float:
        """Compact clickable table of contents: as many narrow columns as needed to keep it to
        about a third of the page (each entry a link to its page + its page number). Returns the
        y below it."""
        if not toc_entries:
            return top
        columns_count = 3
        while columns_count < 6 and -(-len(toc_entries) // columns_count) * _TOC_LINE > height * 0.32:
            columns_count += 1
        rows_per_column = -(-len(toc_entries) // columns_count)
        gap = 10
        column_width = (width - 64 - gap * (columns_count - 1)) / columns_count
        canvas.setFont("CpgenBold", 8)
        canvas.setFillColor(colors.black)
        canvas.drawString(32, top, tr("Inhalt"))
        canvas.setFont("Cpgen", 6)
        canvas.setFillColor(colors.HexColor("#667085"))
        canvas.drawRightString(width - 32, top, tr("Einträge sind anklickbar"))
        top -= 8
        for index, (key, label) in enumerate(toc_entries):
            column, row = divmod(index, rows_per_column)
            x = 32 + column * (column_width + gap)
            line_y = top - (row + 1) * _TOC_LINE + 1.5
            page_text = str(start_pages.get(key, ""))
            page_width = canvas.stringWidth(page_text, "Cpgen", _TOC_FONT)
            text = label
            available = column_width - page_width - 4
            while len(text) > 1 and canvas.stringWidth(text, "Cpgen", _TOC_FONT) > available:
                text = text[:-2].rstrip() + "…"
            canvas.setFont("Cpgen", _TOC_FONT)
            canvas.setFillColor(colors.HexColor("#1d4ed8"))
            canvas.drawString(x, line_y, text)
            canvas.drawRightString(x + column_width, line_y, page_text)
            canvas.linkRect(
                "", key, (x, line_y - 1.5, x + column_width, line_y + _TOC_LINE - 1.5), relative=0, thickness=0
            )
            canvas.addOutlineEntry(label, key, level=0)
        canvas.setFillColor(colors.black)
        return top - rows_per_column * _TOC_LINE - 6

    def draw_business_radio_section(group: dict[str, Any], members: list[dict[str, Any]], key: str) -> None:
        """Owner: "Betriebsfunk-Abschnitt im PDF" - its own page: the zone, the legal frame
        (FEATURES.md "Business radio: the legal frame") and per channel receive only or
        transmitting allowed."""
        y = header(tr("Betriebsfunk (kein Amateurfunk)"))
        mark(key)
        notes = [
            tr("Kein Amateurfunk. Senden nur mit einer Frequenzzuteilung der Bundesnetzagentur und einem Gerät, "
               "dessen EU-Konformitätserklärung den nichtöffentlichen mobilen Landfunk abdeckt - ein für "
               "Amateurfunk gebautes oder freigeschaltetes Gerät erfüllt das nicht."),
            tr("Mithören (§ 5 TDDDG): nur Nachrichten, die für einen selbst, für Funkamateure, die Allgemeinheit "
               "oder einen unbestimmten Personenkreis bestimmt sind. Den Inhalt anderer Nachrichten und die "
               "Tatsache ihres Empfangs nie weitergeben."),
            tr("Diese Kanäle sind in keiner Scanliste. „nur Empfang“: das Gerät sendet auf dem Kanal nicht. "
               "„erlaubt“: Senden ist eingestellt - mit der Leistungsstufe, die zur zulässigen Strahlungsleistung "
               "(ERP) passt, sonst mit der kleinsten; die ERP der Zuteilung prüfen."),
            tr("Keine Rechtsberatung; es gelten die aktuellen Texte der Bundesnetzagentur."),
        ]
        canvas.setFillColor(colors.HexColor("#fff4e5"))
        lines = [line for note in notes for line in simpleSplit("• " + note, "Cpgen", 7.5, width - 80) + [""]]
        box_height = 10 * len(lines) + 6
        canvas.rect(32, y - box_height, width - 64, box_height, fill=1, stroke=0)
        canvas.setFillColor(colors.HexColor("#7a4b00"))
        canvas.setFont("Cpgen", 7.5)
        line_y = y - 12
        for line in lines:
            if line:
                canvas.drawString(40, line_y, line)
            line_y -= 10
        canvas.setFillColor(colors.black)
        y = draw_table(f"{group.get('kind', 'Zone')}: {group.get('name', '')}", members, y - box_height - 14,
                       business=True)
        finish_page()

    def render() -> None:
        if not dry_run[0]:
            y = header(tr("Übersicht - alle Relais und Zonen"))
            y = draw_toc(y)
            draw_map(
                channels, 32, 48, width - 64, y - 53, False,
                _overview_outlines(
                    snapshot, documentation, map_cache.parent / "natural-earth-countries-110m.geojson"
                ),
                show_outline_labels=False, show_legend=False,
            )
        finish_page()

        if progress_callback is not None and not dry_run[0]:
            progress_callback(0, len(groups))
        mapped_done = 0
        # y of the open chained-table page, None while no such page is open.
        table_y: float | None = None
        for group_index, (group, mapped) in enumerate(ordered_groups):
            members = list(group.get("channels") or [])
            subtitle = f"{group.get('kind', 'Zone')}: {group.get('name', '')}"
            if group.get("kind") == "Betriebsfunk":
                if table_y is not None:
                    finish_page()
                    table_y = None
                draw_business_radio_section(group, members, f"group{group_index}")
                continue
            if not mapped:
                if table_y is None:
                    table_y = header(tr("Tabellen aller Zonen und Listen"))
                # Each table continues right where the previous one ended - explicitly
                # requested; draw_table() itself opens a "(Fortsetzung)" page when full.
                table_y = draw_table(subtitle, members, table_y, mark_key=f"group{group_index}")
                continue
            if table_y is not None:
                finish_page()
                table_y = None
            if canvas.getPageNumber() % 2 != 0:
                finish_duplex_blank_page()
            y = header(subtitle)
            mark(f"group{group_index}")
            draw_map(members, 32, 48, width - 64, y - 53, True)
            finish_page()
            y = header(subtitle)
            draw_table(tr("Enthaltene Kanäle"), members, y)
            finish_page()
            mapped_done += 1
            if progress_callback is not None and not dry_run[0]:
                progress_callback(mapped_done, len(groups))

        if unmapped_channels:
            if table_y is None:
                table_y = header(tr("Tabellen aller Zonen und Listen"))
            table_y = draw_table(tr("Kanäle ohne Kartendarstellung"), unmapped_channels, table_y, mark_key="unmapped")
        if table_y is not None:
            finish_page()

    # Pass 1 (dry): page numbers only, into a throw-away canvas. Pass 2: the real document.
    real_canvas = canvas
    canvas = Canvas(io.BytesIO(), pagesize=(width, height))
    dry_run[0] = True
    render()
    canvas = real_canvas
    dry_run[0] = False
    render()
    canvas.save()
    return output_path
