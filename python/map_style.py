"""Shared channel-map colors used by the interactive UI and generated PDF maps."""

from __future__ import annotations

import colorsys
from typing import Sequence


REPEATER_MODE_COLORS = {
    "FM": "#ffb400", "DMR": "#1e6fff", "C4FM": "#805ad5", "D-Star": "#38a169",
    "NXDN": "#dd6b20", "P25": "#d53f8c", "M17": "#319795", "TETRA": "#8b4513",
}
REPEATER_MODE_FALLBACK_COLOR = "#666666"
REPEATER_NETWORK_COLORS = (
    "#0072b2", "#d55e00", "#009e73", "#cc79a7", "#56b4e9", "#e69f00", "#6a3d9a",
    "#a6761d", "#1b9e77", "#e7298a", "#66a61e", "#7570b3",
)
ROAMING_MEMBER_OUTLINE_COLOR = "#e3342f"


def mode_network_key(mode: str | None, network: str | None) -> str:
    mode_label = mode or "Unbekannter Modus"
    return f"{mode_label} / {network}" if network else mode_label


def mode_network_colors(entries: Sequence[tuple]) -> dict[str, str]:
    keys = sorted({mode_network_key(entry[3], entry[4]) for entry in entries if len(entry) > 3})
    colors: dict[str, str] = {}
    network_keys = []
    for key in keys:
        mode, separator, _network = key.partition(" / ")
        if not separator:
            colors[key] = REPEATER_MODE_COLORS.get(mode, REPEATER_MODE_FALLBACK_COLOR)
        else:
            network_keys.append(key)
    for index, key in enumerate(network_keys):
        if index < len(REPEATER_NETWORK_COLORS):
            colors[key] = REPEATER_NETWORK_COLORS[index]
        else:
            # Leaflet accepts CSS hsl(...), but the same shared palette is also consumed by
            # ReportLab's HexColor in codeplug_pdf.py. Resolve the fallback once to a real
            # hex color so every renderer gets the identical, directly usable value.
            hue = (index * 137.508) % 360 / 360
            red, green, blue = colorsys.hls_to_rgb(hue, 0.45, 0.65)
            colors[key] = f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}"
    return colors


def contrasting_text_color(background: str) -> str:
    """Choose readable black or white text for a hexadecimal marker color."""
    value = background.lstrip("#")
    red, green, blue = (int(value[index:index + 2], 16) for index in (0, 2, 4))
    luminance = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255
    return "#000000" if luminance >= 0.55 else "#ffffff"
