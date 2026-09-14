"""Create an offline PDF handbook from a completed codeplug's saved view snapshot."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable


def generate_codeplug_pdf(snapshot: dict[str, Any], output_path: Path, logo_path: Path | None = None) -> Path:
    """Render the exact completed-run data, so later cache/config changes cannot alter the handbook."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen.canvas import Canvas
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
    width, height = landscape(A4)
    canvas = Canvas(str(output_path), pagesize=(width, height), pageCompression=1)
    identity = snapshot.get("identity") or {}
    title = f"Codeplug {identity.get('radio_alias') or output_path.parent.name}"
    channels = list(documentation.get("channels") or [])

    def header(subtitle: str) -> float:
        canvas.setFont("CpgenBold", 16)
        canvas.drawString(32, height - 32, title)
        canvas.setFont("Cpgen", 8)
        canvas.drawRightString(width - 32, height - 28, str(identity.get("radio_id") or ""))
        if logo_path is not None and logo_path.is_file():
            canvas.drawImage(str(logo_path), width - 62, height - 62, 26, 26, preserveAspectRatio=True, mask="auto")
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

    def draw_map(rows: list[dict[str, Any]], x: float, y: float, w: float, h: float, labels: bool) -> None:
        canvas.setFillColor(colors.HexColor("#f4f7f9"))
        canvas.setStrokeColor(colors.HexColor("#9aa7b2"))
        canvas.rect(x, y, w, h, fill=1, stroke=1)
        located = [r for r in rows if r.get("latitude") is not None and r.get("longitude") is not None]
        if not located:
            canvas.setFillColor(colors.HexColor("#667085"))
            canvas.setFont("Cpgen", 9)
            canvas.drawCentredString(x + w / 2, y + h / 2, "Keine Geokoordinaten")
            return
        lats = [float(r["latitude"]) for r in located]
        lons = [float(r["longitude"]) for r in located]
        lat_mid = sum(lats) / len(lats)
        projected = [(float(r["longitude"]) * math.cos(math.radians(lat_mid)), float(r["latitude"]), r) for r in located]
        xs, ys = [p[0] for p in projected], [p[1] for p in projected]
        min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
        span_x, span_y = max(max_x - min_x, 0.02), max(max_y - min_y, 0.02)
        pad = 14
        canvas.setStrokeColor(colors.HexColor("#d8dee5"))
        for step in range(1, 4):
            canvas.line(x + w * step / 4, y, x + w * step / 4, y + h)
            canvas.line(x, y + h * step / 4, x + w, y + h * step / 4)
        for px, py, row in projected:
            sx = x + pad + (px - min_x) / span_x * (w - 2 * pad)
            sy = y + pad + (py - min_y) / span_y * (h - 2 * pad)
            canvas.setFillColor(colors.HexColor("#1769aa") if row.get("mode") == "DMR" else colors.HexColor("#d97706"))
            canvas.circle(sx, sy, 2.4, fill=1, stroke=0)
            if labels:
                canvas.setFont("Cpgen", 5.5)
                canvas.setFillColor(colors.black)
                label = str(row.get("callsign") or row.get("name") or "")
                label_width = canvas.stringWidth(label, "Cpgen", 5.5)
                label_x = sx + 3 if sx + 3 + label_width < x + w - 2 else sx - 3 - label_width
                canvas.drawString(label_x, sy + 2, label)

    columns = [("Kanal", 134), ("RX MHz", 54), ("TX MHz", 54), ("CC/CTCSS", 72), ("Mode", 42), ("Netz", 98)]
    def draw_table(title_text: str, rows: Iterable[dict[str, Any]], y: float) -> None:
        table_rows = list(rows)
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
                tone = f"CC {row['color_code']}" if row.get("color_code") is not None else "/".join(
                    str(v) for v in (row.get("ctcss_uplink"), row.get("ctcss_downlink")) if v is not None
                )
                values = [row.get("name", ""), f"{row.get('rx_frequency', 0):.4f}", f"{row.get('tx_frequency', 0):.4f}", tone, row.get("mode", ""), row.get("network") or "-"]
                canvas.setFont("Cpgen", 6.5)
                cx = 34
                for value, (_, col_width) in zip(values, columns):
                    text = str(value)
                    while canvas.stringWidth(text, "Cpgen", 6.5) > col_width - 5 and len(text) > 2:
                        text = text[:-2] + "…"
                    canvas.drawString(cx, y - 7, text)
                    cx += col_width
                canvas.setStrokeColor(colors.HexColor("#e5e9ee"))
                canvas.line(32, y - 10, 32 + sum(c[1] for c in columns), y - 10)
                y -= 12
                index += 1
            if index < len(table_rows):
                finish_page()
                y = header(f"{title_text} (Fortsetzung)")

    y = header("Übersicht - alle Kanäle")
    draw_map(channels, 32, 62, width - 64, y - 67, False)
    finish_page()

    groups = list(documentation.get("map_groups") or [])
    for group in groups:
        members = list(group.get("channels") or [])
        y = header(f"{group.get('kind', 'Zone')}: {group.get('name', '')}")
        gap = 12
        map_width = (width - 64 - gap) / 2
        map_height = 210
        draw_map(members, 32, y - map_height, map_width, map_height, False)
        draw_map(members, 32 + map_width + gap, y - map_height, map_width, map_height, True)
        canvas.setFont("Cpgen", 7)
        canvas.drawString(32, y - map_height - 11, "Ohne Rufzeichen")
        canvas.drawString(32 + map_width + gap, y - map_height - 11, "Mit Rufzeichen")
        draw_table("Enthaltene Kanäle", members, y - map_height - 27)
        finish_page()

    y = header("Tabellen aller Zonen und Listen")
    for group in documentation.get("all_groups") or []:
        draw_table(f"{group.get('kind', 'Zone')}: {group.get('name', '')}", group.get("channels") or [], y)
        finish_page()
        y = header("Tabellen aller Zonen und Listen (Fortsetzung)")
    draw_table("Kanäle ohne Kartendarstellung", documentation.get("unmapped_channels") or [], y)
    finish_page()
    canvas.save()
    return output_path
