"""Map tile providers, shared by the GUI's Leaflet maps and the codeplug PDF.

One global setting ("map_provider", Allgemein tab) picks the provider for every map, PDF
included (owner: "Kartentyp in den allgemeinen Einstellungen ... auf alle
Kartendarstellungen inkl. PDF anwenden"). OpenStreetMap's own tile server offers only its
standard style; topographic, plain and satellite maps come from other providers.
"""

from __future__ import annotations

from typing import Any

DEFAULT_PROVIDER = "OpenStreetMap"

# key (stored in the config) -> url template ({s} subdomain, {z}/{x}/{y}), attribution, the
# subdomains, a German label (shown through i18n.tr()) and its tile-cache folder. "osm" is the
# folder the PDF used before the setting existed, so its cached tiles stay valid.
TILE_PROVIDERS: dict[str, dict[str, Any]] = {
    "OpenStreetMap": {
        "url": "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
        "attribution": "© OpenStreetMap contributors",
        "subdomains": ["a", "b", "c"],
        "label": "Straßenkarte (OpenStreetMap)",
        "cache": "osm",
    },
    "OpenTopoMap": {
        "url": "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
        "attribution": "© OpenStreetMap contributors, SRTM | © OpenTopoMap (CC-BY-SA)",
        "subdomains": ["a", "b", "c"],
        "label": "Topographisch (OpenTopoMap)",
        "cache": "opentopomap",
    },
    "CartoDB Positron": {
        "url": "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
        "attribution": "© OpenStreetMap contributors © CARTO",
        "subdomains": ["a", "b", "c", "d"],
        "label": "Hell und schlicht (CARTO Positron)",
        "cache": "carto-positron",
    },
    "Esri Satellit": {
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "attribution": "Esri, Maxar, Earthstar Geographics, and the GIS User Community",
        "subdomains": [],
        "label": "Satellit (Esri)",
        "cache": "esri-imagery",
    },
}


def provider(name: str | None) -> dict[str, Any]:
    """The provider for a configured key; an unknown or empty one falls back to OpenStreetMap."""
    return TILE_PROVIDERS.get(name or "", TILE_PROVIDERS[DEFAULT_PROVIDER])


def tile_url(name: str | None, zoom: int, x: int, y: int) -> str:
    """One tile's URL - for the PDF, which fetches tiles itself (Leaflet expands {s})."""
    entry = provider(name)
    subdomains = entry["subdomains"]
    return entry["url"].format(s=subdomains[0] if subdomains else "", z=zoom, x=x, y=y)
