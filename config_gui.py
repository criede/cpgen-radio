"""Graphical editor for cpgen-config.yaml (PySide6).

Edits the raw YAML tree directly (a plain nested dict, loaded with yaml.safe_load) rather
than going through config.CpgenConfig, since that class's from_dict() only ever builds a
resolved runtime view (Path objects, deep-merged zone overrides, ...) - lossy for editing.
Normally opens/saves USER_CONFIG_PATH; if that file doesn't exist yet, the form is
pre-filled from cpgen-config.yaml.example instead (see MainWindow.__init__) so a first run
has something other than a blank form to start from - saving still writes to
USER_CONFIG_PATH, never to the example file itself.

PyYAML (this project's only existing YAML dependency) doesn't preserve comments or
formatting on a load/dump round-trip, so saving from this editor rewrites the target file
without the documentation comments cpgen-config.yaml.example ships with. To make that
non-destructive, save_yaml() always copies the previous file content to a sibling
"<name>.bak" first - see save_yaml()'s own docstring. The GUI's own field labels/tooltips
carry the same explanations the stripped comments would have had, mirrored from
cpgen-config.yaml.example and config.py/cpgen.py's own docstrings.

Run directly: `python config_gui.py`.
"""

from __future__ import annotations

import csv
import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml
from PySide6.QtCore import QEvent, QEventLoop, QObject, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProxyStyle,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

try:
    from PySide6.QtWebEngineWidgets import QWebEngineView
except ImportError:  # pragma: no cover - PySide6-Addons not installed
    QWebEngineView = None

import repeaters
from codeplug import GeoZoneSpec, _geo_zone_hulls, _xy_to_latlon
from config import CONFIG_FILENAME, USER_CONFIG_PATH, _normalize_aprs_talkgroups

# sys._MEIPASS (set only by a PyInstaller-frozen build - see build_portable.py) is where
# --add-data bundles this file; Path(__file__).parent is the right fallback for a normal
# source checkout, where this file and cpgen-config.yaml.example really do sit side by side.
EXAMPLE_CONFIG_PATH = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "cpgen-config.yaml.example"

# 16x6 grid sprite sheets (each cell 64x64px, 96 cells - 94 used, the two trailing cells of
# the last row unused) for the primary ("/") and alternate ("\") APRS symbol tables -
# github.com/OK-DMR/aprs-symbols (itself built from github.com/hessu/aprs-symbols, aprs.fi's
# own maintainer's symbol set - both request attribution, given here). Grid layout verified
# two ways before trusting it: aprs-symbols.css's own "aprs-address-{row}-{col}" background-
# position rules (col*cellsize, row*cellsize) AND the actual downloaded PNGs' pixel
# dimensions (1024x384 = 16x64 by 6x64) both agree with the character order forced by
# aprs-symbols.js's own getAPRSSymbolAddress() (the 94 printable ASCII characters from "!"
# to "~", in order, wrapped 16 per row) - not a layout guessed or reverse-engineered here.
_MEIPASS_OR_HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
APRS_SPRITE_PATHS = {
    "/": _MEIPASS_OR_HERE / "aprs-symbols-primary.png",
    "\\": _MEIPASS_OR_HERE / "aprs-symbols-alternate.png",
}
APRS_SPRITE_CELL_SIZE = 64
APRS_SPRITE_COLUMNS = 16
_aprs_sprite_pixmaps: dict[str, QPixmap] = {}


def _aprs_sprite_pixmap(table: str) -> QPixmap | None:
    if table not in _aprs_sprite_pixmaps:
        path = APRS_SPRITE_PATHS.get(table)
        pixmap = QPixmap(str(path)) if path and path.exists() else QPixmap()
        _aprs_sprite_pixmaps[table] = pixmap
    pixmap = _aprs_sprite_pixmaps[table]
    return pixmap if not pixmap.isNull() else None


def aprs_symbol_pixmap(table: str, code: str, size: int | None = None) -> QPixmap | None:
    """Crop the single `size`x`size` (default APRS_SPRITE_CELL_SIZE, i.e. no scaling) icon
    for one APRS symbol (`table` "/" or "\\", `code` one printable ASCII character
    "!".."~") out of its sprite sheet - None if the sprite is missing (e.g. not bundled in
    a minimal build) or `code` is outside the printable range the sheet covers."""
    sheet = _aprs_sprite_pixmap(table)
    if sheet is None:
        return None
    index = ord(code) - ord("!")
    if not (0 <= index < 94):
        return None
    row, col = divmod(index, APRS_SPRITE_COLUMNS)
    cropped = sheet.copy(
        col * APRS_SPRITE_CELL_SIZE, row * APRS_SPRITE_CELL_SIZE, APRS_SPRITE_CELL_SIZE, APRS_SPRITE_CELL_SIZE
    )
    if size and size != APRS_SPRITE_CELL_SIZE:
        cropped = cropped.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return cropped

# Free XYZ tile providers needing no API key/token - all verified reachable directly.
# (name -> (URL template, attribution text, subdomain letters for "{s}" - empty if the
# provider doesn't use one)).
TILE_PROVIDERS: dict[str, dict[str, Any]] = {
    "OpenStreetMap": {
        "url": "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
        "attribution": "© OpenStreetMap contributors",
        "subdomains": ["a", "b", "c"],
    },
    "OpenTopoMap": {
        "url": "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
        "attribution": "© OpenStreetMap contributors, SRTM | © OpenTopoMap (CC-BY-SA)",
        "subdomains": ["a", "b", "c"],
    },
    "CartoDB Positron": {
        "url": "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
        "attribution": "© OpenStreetMap contributors © CARTO",
        "subdomains": ["a", "b", "c", "d"],
    },
    "Esri Satellit": {
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "attribution": "Esri, Maxar, Earthstar Geographics, and the GIS User Community",
        "subdomains": [],
    },
}

_geoapi_world_client_instance = None


def _geoapi_world_client():
    """Lazy, process-wide GeoApiWorld client (same config/cache as cpgen.py's own geocoding)
    - built once on first use rather than per-dialog, since geoapi_world.GeoApiWorld already
    caches results to disk itself."""
    global _geoapi_world_client_instance
    if _geoapi_world_client_instance is None:
        import config as config_module
        import geoapi_world

        _geoapi_world_client_instance = geoapi_world.GeoApiWorld(config_module.CpgenConfig.load().geoapi_world_config())
    return _geoapi_world_client_instance


def _resolve_dialog_points(raw_points: list[str]) -> list[tuple[float, float]]:
    """Parse GeoZoneDialog's own points_editor values (each either "lat, lon" or a place
    name) into real (lat, lon) pairs for the map preview, geocoding place names via
    geoapi.world - same client/cache _geoapi_world_client() and cpgen.py's own
    _resolve_geo_zones() use. A name that fails to geocode is silently skipped (the map
    just won't show that point, rather than blocking the preview over one bad entry)."""
    resolved = []
    for raw in raw_points:
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) == 2:
            try:
                resolved.append((float(parts[0]), float(parts[1])))
                continue
            except ValueError:
                pass
        coordinates = _geoapi_world_client().geocode(raw)
        if coordinates:
            resolved.append(coordinates)
    return resolved


# Cycled through for each zone when _build_map_html() renders more than one at once (the
# main-window "all geo-zones" map) so overlapping zones stay visually distinguishable;
# irrelevant (always index 0, the same blue as before) for the single-zone case.
ZONE_COLORS = ["#1e6fff", "#e3342f", "#38a169", "#d69e2e", "#805ad5", "#dd6b20", "#319795", "#d53f8c"]


def _repeater_channel_label(repeater: Any) -> str:
    """A representative channel-name-style label for `repeater` on the map, e.g.
    "DB0BT-70DMR" or "DB0BT-70BRANDMEI" - the same "<callsign>-<band digits><network-or-
    mode>" format anytone.channel_name() builds, but without a specific device model's own
    character-set/length truncation, since the map has no model context here and this is
    only ever a visual label, not a real Channel.CSV row. A repeater can produce several
    real channels (one per mode/network); this picks the first (sorted) mode - the same
    one codeplug._build_channels() would generate first - and, if the repeater belongs to
    a network for that mode, that network's name instead of the bare mode, matching real
    channel naming's own priority, so one label per repeater rather than one per channel."""
    import codeplug as codeplug_module
    import repeaters as repeaters_module

    modes = sorted(repeater.modes)
    if not modes:
        return repeater.callsign or "?"
    mode = modes[0]
    network = next((n for n in sorted(repeater.networks) if repeaters_module.NETWORK_MODES.get(n) == mode), None)
    label = network if network else mode
    return f"{repeater.callsign or 'REPEATER'}-{codeplug_module.band_digits(repeater.band)}{label}"


def _render_zone_points_as_strings(raw_points: list[Any]) -> list[str]:
    """Normalize one geo_zones entry's own "points" list (as GeoZonesEditor.values()/
    GeoZoneDialog.to_dict() store it - each entry already a [lat, lon] pair or a
    place-name string) into the flat "lat, lon" / place-name string form
    _resolve_dialog_points() expects, so both can share one geocoding path instead of a
    second near-duplicate resolver."""
    rendered = []
    for point in raw_points:
        if isinstance(point, (list, tuple)) and len(point) == 2:
            rendered.append(f"{point[0]}, {point[1]}")
        else:
            rendered.append(str(point))
    return rendered


def _build_map_html(
    zones: list[dict[str, Any]],
    provider_name: str,
    repeater_markers: list[tuple[str, float, float]] | None = None,
    show_repeater_labels: bool = True,
    fit_to_zones_only: bool = False,
) -> str:
    """A self-contained Leaflet.js HTML page showing each of `zones` (dicts with "points"
    [(lat, lon), ...], "mode" and "radius_km") as filled circle markers, a real geographic
    circle of its radius_km around each point, and the exact coverage area
    codeplug._repeaters_in_geo_zone() would match against (via codeplug._geo_zone_hulls()/
    _xy_to_latlon() - the same hull computation, not a reimplementation) as a dashed
    outline - each zone in its own color (ZONE_COLORS, cycled) so overlapping zones stay
    distinguishable when several are shown at once. `repeater_markers`
    ([(label, lat, lon), ...] - label is a channel-name-style string, see
    _repeater_channel_label(), not the bare callsign; already filtered to whichever zones
    the caller cares about - this function does no zone matching itself) are drawn as
    small dots with a permanent label; labels use a greedy candidate-offset placement (tried in JS,
    once Leaflet has real pixel positions to check against) that picks the first of a few
    preset offsets whose estimated bounding box doesn't overlap an already-placed label,
    connecting a thin leader line back to the marker whenever the label had to be moved
    off its default position - real repeater density can pack markers close enough that
    labels would otherwise overlap into an unreadable smear. Points use L.circleMarker()
    (a plain vector shape Leaflet draws itself) instead of L.marker()'s default pin icon -
    that icon is a separate PNG Leaflet tries to locate next to its own CSS file, which
    doesn't reliably resolve inside a QWebEngineView (no marker ever appeared as a result,
    even though the underlying image URLs are fine on their own); circleMarker has no such
    external-image dependency and its size is a plain pixel radius, easy to make
    prominent. Leaflet itself and the map tiles are loaded live from public CDNs/tile
    servers - fine for a desktop app with normal internet access. `fit_to_zones_only`
    excludes `repeater_markers` from the initial zoom/pan fit (they're still drawn) -
    for a caller whose markers can span a much wider area than its zones (e.g.
    CodeplugChannelsMapPanel's "alle Kanäle" selection, potentially every channel across
    several countries), where fitting to everything would zoom out past the point the
    zones themselves are recognizable."""
    provider = TILE_PROVIDERS.get(provider_name, TILE_PROVIDERS["OpenStreetMap"])
    repeater_markers = repeater_markers or []

    zone_payloads = []
    bounds_points: list[tuple[float, float]] = []
    for index, zone in enumerate(zones):
        points = zone["points"]
        radius_km = zone.get("radius_km") or 0
        hulls_latlon: list[list[tuple[float, float]]] = []
        if len(points) >= 1 and radius_km > 0:
            spec = GeoZoneSpec(name="", mode=zone.get("mode", "area"), radius_km=radius_km, points=points)
            hulls_xy, origin_lat, origin_lon = _geo_zone_hulls(spec)
            hulls_latlon = [[_xy_to_latlon(x, y, origin_lat, origin_lon) for x, y in hull] for hull in hulls_xy]
        zone_payloads.append({
            "name": zone.get("name", ""),
            "points": [[lat, lon] for lat, lon in points],
            "radiusMeters": radius_km * 1000,
            "hulls": [[[lat, lon] for lat, lon in hull] for hull in hulls_latlon],
            "color": ZONE_COLORS[index % len(ZONE_COLORS)],
        })
        bounds_points.extend(points)

    center = bounds_points[0] if bounds_points else (51.1657, 10.4515)  # fallback: roughly the center of Germany
    zoom = 6 if bounds_points else 5

    return f"""<!DOCTYPE html>
<html><head>
<meta charset="utf-8">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  html, body, #map {{ height: 100%; margin: 0; }}
  .cpgen-repeater-label {{
    background: rgba(255, 255, 255, 0.85); border: 1px solid #888; border-radius: 3px;
    padding: 1px 4px; font-size: 11px; font-weight: 600; color: #222;
  }}
</style>
</head><body>
<div id="map"></div>
<script>
  var map = L.map('map').setView({json.dumps(list(center))}, {zoom});
  L.tileLayer({json.dumps(provider["url"])}, {{
    attribution: {json.dumps(provider["attribution"])},
    subdomains: {json.dumps(provider["subdomains"])},
    maxZoom: 19
  }}).addTo(map);
  var bounds = [];

  var zones = {json.dumps(zone_payloads)};
  zones.forEach(function(zone) {{
    zone.points.forEach(function(p, i) {{
      L.circleMarker(p, {{
        radius: 10, color: '#ffffff', weight: 2, fillColor: zone.color, fillOpacity: 1
      }}).addTo(map).bindTooltip((zone.name || 'Punkt') + ' ' + (i + 1));
      if (zone.radiusMeters > 0) {{
        L.circle(p, {{
          radius: zone.radiusMeters, color: zone.color, weight: 2, fillColor: zone.color, fillOpacity: 0.12
        }}).addTo(map);
      }}
      bounds.push(p);
    }});
    if (zone.points.length >= 2) {{
      L.polyline(zone.points, {{color: zone.color, weight: 3, dashArray: '4 6'}}).addTo(map);
    }}
    zone.hulls.forEach(function(h) {{
      L.polygon(h, {{color: zone.color, weight: 3, dashArray: '8 5', fillColor: zone.color, fillOpacity: 0.1}}).addTo(map);
      h.forEach(function(p) {{ bounds.push(p); }});
    }});
  }});

  var repeaters = {json.dumps([[callsign, lat, lon] for callsign, lat, lon in repeater_markers])};
  var repeaterEntries = [];
  var fitToZonesOnly = {json.dumps(fit_to_zones_only)};
  repeaters.forEach(function(r) {{
    var marker = L.circleMarker([r[1], r[2]], {{
      radius: 5, color: '#222222', weight: 1, fillColor: '#ffb400', fillOpacity: 1
    }}).addTo(map);
    repeaterEntries.push({{marker: marker, text: r[0]}});
    if (!fitToZonesOnly) {{ bounds.push([r[1], r[2]]); }}
  }});

  // Greedy label placement: for each repeater marker, try a handful of preset offsets (in
  // screen pixels, so this has to run after Leaflet actually knows where things are on
  // screen - see the whenReady()/fitBounds() ordering below) until one's estimated
  // bounding box doesn't overlap an already-placed label; if none of them are free, just
  // use the last candidate and accept the overlap rather than looping forever. A leader
  // line is only drawn when the chosen offset moved the label meaningfully off the
  // marker's default spot.
  function placeRepeaterLabels(entries) {{
    var placedRects = [];
    var candidateOffsets = [
      [12, 0], [12, -14], [12, 14], [-12, -14], [-12, 14], [-12, 0],
      [12, -28], [12, 28], [-12, -28], [-12, 28]
    ];
    entries.forEach(function(entry) {{
      var base = map.latLngToLayerPoint(entry.marker.getLatLng());
      var textWidth = Math.max(28, entry.text.length * 6.5);
      var textHeight = 16;
      var chosen = candidateOffsets[0];
      for (var i = 0; i < candidateOffsets.length; i++) {{
        var offset = candidateOffsets[i];
        var left = base.x + offset[0];
        var top = base.y + offset[1] - textHeight / 2;
        var rect = {{left: left, top: top, right: left + textWidth, bottom: top + textHeight}};
        var overlaps = placedRects.some(function(placed) {{
          return !(rect.right < placed.left || rect.left > placed.right ||
                    rect.bottom < placed.top || rect.top > placed.bottom);
        }});
        chosen = offset;
        if (!overlaps) {{ placedRects.push(rect); break; }}
        if (i === candidateOffsets.length - 1) {{ placedRects.push(rect); }}
      }}
      entry.marker.bindTooltip(entry.text, {{
        permanent: true, direction: (chosen[0] >= 0 ? 'right' : 'left'),
        offset: L.point(chosen[0], chosen[1]), className: 'cpgen-repeater-label'
      }});
      if (Math.abs(chosen[1]) > 1 || Math.abs(chosen[0]) > 14) {{
        var labelPoint = L.point(base.x + chosen[0] + (chosen[0] >= 0 ? 2 : -2), base.y + chosen[1]);
        var labelLatLng = map.layerPointToLatLng(labelPoint);
        L.polyline([entry.marker.getLatLng(), labelLatLng], {{
          color: '#888888', weight: 1, dashArray: '2 3'
        }}).addTo(map);
      }}
    }});
  }}

  // A freshly-created QWebEngineView can still report a 0x0 (or otherwise not-yet-final)
  // container size at the moment this page first paints, which throws off fitBounds()'s
  // own zoom/center math - fit once right away for a reasonable first paint, then once
  // more after a tick (once the view has definitely settled into its real Qt layout size,
  // invalidateSize() forcing Leaflet to re-read it) so "all zones visible by default"
  // holds even when that race happens, not just after some later manual refresh.
  function fitAllBounds() {{
    if (bounds.length > 0) {{
      map.invalidateSize();
      map.fitBounds(bounds, {{padding: [30, 30]}});
    }}
  }}
  fitAllBounds();
  map.whenReady(function() {{
    setTimeout(fitAllBounds, 0);
    setTimeout(fitAllBounds, 200);
  }});
  // Leaflet 1.8+ watches its container with a ResizeObserver and calls invalidateSize()
  // (which fires this "resize" event) whenever the container's actual pixel size changes -
  // this is what actually catches the case none of the fixed-delay retries above can: a
  // QWebEngineView that renders this page before its host window/tab is ever shown (e.g.
  // this preview's very first HTML load happens during startup, well before
  // MainWindow.show()), so the container stays some placeholder size for an unpredictable
  // stretch of real time, not just a couple of JS ticks. Refitting on every future resize
  // this way needs no guess about how long that stretch will be.
  map.on('resize', fitAllBounds);
  if (repeaterEntries.length > 0 && {json.dumps(show_repeater_labels)}) {{
    map.whenReady(function() {{ setTimeout(function() {{ placeRepeaterLabels(repeaterEntries); }}, 0); }});
  }}
</script>
</body></html>"""

COUNTRY_SUGGESTIONS = sorted(repeaters.COUNTRY_INFO)
BAND_SUGGESTIONS = [label for _low, _high, label in repeaters.BANDS]
MODE_SUGGESTIONS = ["FM", "DMR", "C4FM", "D-Star", "NXDN", "P25", "M17", "TETRA"]
NETWORK_SUGGESTIONS = sorted(repeaters.NETWORK_MODES)
# Only the DMR-mode networks (repeaters.NETWORK_MODES), not FM-mode link systems like
# EchoLink/IRLP/AllStar/WIRES-X - a DMR APRS talkgroup (see AprsTalkgroupsEditor) is
# meaningless for those, since they carry no DMR traffic at all to beacon over.
DMR_NETWORK_SUGGESTIONS = sorted(name for name, mode in repeaters.NETWORK_MODES.items() if mode == "DMR")
MANUFACTURERS = ["Anytone", "OpenGD77"]
MANUAL_CHANNEL_MODES = ["FM", "DMR"]

# Conventional APRS SSID meanings (0-15) - shown as an editable combo box's suggestions
# for aprs_ssid, not a closed set: the field stores just the leading digits (parsed back
# out of whichever of these labels was picked, or typed freely) since that's the plain
# numeric string AnytoneConfig/the "aprs_ssid" YAML field itself expects.
APRS_SSID_OPTIONS = [
    ("0", "0 – Primärstation / Hauptgerät"),
    ("1", "1 – alternative Station / oft zweites Gerät"),
    ("2", "2 – alternative Station / experimentell"),
    ("3", "3 – alternative Station"),
    ("4", "4 – alternative Station"),
    ("5", "5 – sonstige/mobile spezielle Nutzung"),
    ("6", "6 – Satelliten-/Sonderanwendung, teils experimentell"),
    ("7", "7 – Handfunkgerät / HT"),
    ("8", "8 – Boot / maritime mobile Station"),
    ("9", "9 – Mobilstation / Fahrzeug"),
    ("10", "10 – Internet-/Gateway-Anwendung, teils experimentell"),
    ("11", "11 – Ballon / Flugobjekt"),
    ("12", "12 – APRStt / DTMF-Anwendung"),
    ("13", "13 – Wetterstation"),
    ("14", "14 – Truck / großes Fahrzeug"),
    ("15", "15 – weitere alternative Station"),
]

# Every APRS symbol table/code character pair and its description, both tables (primary
# "/" - mostly stations - and alternate "\" - mostly objects), 94 entries each - the full
# set defined by the APRS protocol spec. Transcribed from the authoritative source, Bob
# Bruninga WB4APR's own https://www.aprs.org/symbols/symbolsX.txt (25 Nov 2015 revision -
# "THE master list for APRS" per that document's own header), not guessed: fetched and
# parsed programmatically against its actual "/$ XYZ ... \$ XYZ ..." table layout, not
# retyped by hand. A description of "TBD"/"AVAIL"/"(nicht belegt)" means the spec itself
# leaves that slot unassigned or reserved for a future/overlay use - shown as-is (including
# a few unclosed-parenthesis typos already present in the source document) rather than
# cleaned up, since second-guessing the source risks introducing a new error instead of
# fixing one. See AprsSymbolPickerDialog, which lets a user pick by description instead of
# having to already know these two-character codes by heart.
APRS_PRIMARY_SYMBOLS: dict[str, str] = {
    '!': 'Police, Sheriff',
    '"': 'reserved (was rain)',
    '#': 'DIGI (white center)',
    '$': 'PHONE',
    '%': 'DX CLUSTER',
    '&': 'HF GATEway',
    "'": 'Small AIRCRAFT (SSID-11)',
    '(': 'Mobile Satellite Station',
    ')': 'Wheelchair (handicapped)',
    '*': 'SnowMobile',
    '+': 'Red Cross',
    ',': 'Boy Scouts',
    '-': 'House QTH (VHF)',
    '.': 'X',
    '/': 'Red Dot',
    '0': '# circle (obsolete)',
    '1': 'TBD (these were numbered)',
    '2': 'TBD (circles like pool)',
    '3': 'TBD (balls. But with)',
    '4': 'TBD (overlays, we can)',
    '5': "TBD (put all #'s on one)",
    '6': 'TBD (So 1-9 are available)',
    '7': 'TBD (for new uses?)',
    '8': 'TBD (They are often used)',
    '9': 'TBD (as mobiles at events)',
    ':': 'FIRE',
    ';': 'Campground (Portable ops)',
    '<': 'Motorcycle (SSID-10)',
    '=': 'RAILROAD ENGINE',
    '>': 'CAR (SSID-9)',
    '?': 'SERVER for Files',
    '@': 'HC FUTURE predict (dot)',
    'A': 'Aid Station',
    'B': 'BBS or PBBS',
    'C': 'Canoe',
    'D': '(nicht belegt)',
    'E': 'EYEBALL (Events, etc!)',
    'F': 'Farm Vehicle (tractor)',
    'G': 'Grid Square (6 digit)',
    'H': 'HOTEL (blue bed symbol)',
    'I': 'TcpIp on air network stn',
    'J': '(nicht belegt)',
    'K': 'School',
    'L': 'PC user (Jan 03)',
    'M': 'MacAPRS',
    'N': 'NTS Station',
    'O': 'BALLOON (SSID-11)',
    'P': 'Police',
    'Q': 'TBD',
    'R': 'REC. VEHICLE (SSID-13)',
    'S': 'SHUTTLE',
    'T': 'SSTV',
    'U': 'BUS (SSID-2)',
    'V': 'ATV',
    'W': 'National WX Service Site',
    'X': 'HELO (SSID-6)',
    'Y': 'YACHT (sail) (SSID-5)',
    'Z': 'WinAPRS',
    '[': 'Human/Person (SSID-7)',
    '\\': 'TRIANGLE(DF station)',
    ']': 'MAIL/PostOffice(was PBBS)',
    '^': 'LARGE AIRCRAFT',
    '_': 'WEATHER Station (blue)',
    '`': 'Dish Antenna',
    'a': 'AMBULANCE (SSID-1)',
    'b': 'BIKE (SSID-4)',
    'c': 'Incident Command Post',
    'd': 'Fire dept',
    'e': 'HORSE (equestrian)',
    'f': 'FIRE TRUCK (SSID-3)',
    'g': 'Glider',
    'h': 'HOSPITAL',
    'i': 'IOTA (islands on the air)',
    'j': 'JEEP (SSID-12)',
    'k': 'TRUCK (SSID-14)',
    'l': 'Laptop (Jan 03) (Feb 07)',
    'm': 'Mic-E Repeater',
    'n': 'Node (black bulls-eye)',
    'o': 'EOC',
    'p': 'ROVER (puppy, or dog)',
    'q': 'GRID SQ shown above 128 m',
    'r': 'Repeater (Feb 07)',
    's': 'SHIP (pwr boat) (SSID-8)',
    't': 'TRUCK STOP',
    'u': 'TRUCK (18 wheeler)',
    'v': 'VAN (SSID-15)',
    'w': 'WATER station',
    'x': 'xAPRS (Unix)',
    'y': 'YAGI @ QTH',
    'z': 'TBD',
    '{': '(nicht belegt)',
    '|': 'TNC Stream Switch',
    '}': '(nicht belegt)',
    '~': 'TNC Stream Switch',
}

APRS_ALTERNATE_SYMBOLS: dict[str, str] = {
    '!': 'EMERGENCY (and overlays)',
    '"': 'reserved',
    '#': 'OVERLAY DIGI (green star)',
    '$': 'Bank or ATM (green box)',
    '%': 'Power Plant with overlay',
    '&': 'I=Igte R=RX T=1hopTX 2=2hopTX',
    "'": 'Crash (& now Incident sites)',
    '(': 'CLOUDY (other clouds w ovrly)',
    ')': 'Firenet MEO, MODIS Earth Obs.',
    '*': 'AVAIL (SNOW moved to ` ovly S)',
    '+': 'Church',
    ',': 'Girl Scouts',
    '-': 'House (H=HF) (O = Op Present)',
    '.': 'Ambiguous (Big Question mark)',
    '/': 'Waypoint Destination',
    '0': 'CIRCLE (IRLP/Echolink/WIRES)',
    '1': 'AVAIL',
    '2': 'AVAIL',
    '3': 'AVAIL',
    '4': 'AVAIL',
    '5': 'AVAIL',
    '6': 'AVAIL',
    '7': 'AVAIL',
    '8': '802.11 or other network node',
    '9': 'Gas Station (blue pump)',
    ':': 'AVAIL (Hail ==> ` ovly H)',
    ';': 'Park/Picnic + overlay events',
    '<': 'ADVISORY (one WX flag)',
    '=': 'avail. symbol overlay group',
    '>': 'OVERLAYED CARs & Vehicles',
    '?': 'INFO Kiosk (Blue box with ?)',
    '@': 'HURICANE/Trop-Storm',
    'A': 'overlayBOX DTMF & RFID & XO',
    'B': 'AVAIL (BlwngSnow ==> E ovly B',
    'C': 'Coast Guard',
    'D': "DEPOTS (Drizzle ==> ' ovly D)",
    'E': 'Smoke (& other vis codes)',
    'F': 'AVAIL (FrzngRain ==> `F)',
    'G': 'AVAIL (Snow Shwr ==> I ovly S)',
    'H': 'Haze (& Overlay Hazards)',
    'I': 'Rain Shower',
    'J': 'AVAIL (Lightening ==> I ovly L)',
    'K': 'Kenwood HT (W)',
    'L': 'Lighthouse',
    'M': 'MARS (A=Army,N=Navy,F=AF)',
    'N': 'Navigation Buoy',
    'O': 'Overlay Balloon (Rocket = \\O)',
    'P': 'Parking',
    'Q': 'QUAKE',
    'R': 'Restaurant',
    'S': 'Satellite/Pacsat',
    'T': 'Thunderstorm',
    'U': 'SUNNY',
    'V': 'VORTAC Nav Aid',
    'W': '# NWS site (NWS options)',
    'X': 'Pharmacy Rx (Apothicary)',
    'Y': 'Radios and devices',
    'Z': 'AVAIL',
    '[': 'W.Cloud (& humans w Ovrly)',
    '\\': 'New overlayable GPS symbol',
    ']': 'AVAIL',
    '^': 'other Aircraft ovrlys (2014)',
    '_': '# WX site (green digi)',
    '`': 'Rain (all types w ovrly)',
    'a': 'ARRL,ARES,WinLINK,Dstar, etc',
    'b': 'AVAIL(Blwng Dst/Snd => E ovly)',
    'c': 'CD triangle RACES/SATERN/etc',
    'd': 'DX spot by callsign',
    'e': 'Sleet (& future ovrly codes)',
    'f': 'Funnel Cloud',
    'g': 'Gale Flags',
    'h': 'Store. or HAMFST Hh=HAM store',
    'i': 'BOX or points of Interest',
    'j': 'WorkZone (Steam Shovel)',
    'k': 'Special Vehicle SUV,ATV,4x4',
    'l': 'Areas (box,circles,etc)',
    'm': 'Value Sign (3 digit display)',
    'n': 'OVERLAY TRIANGLE',
    'o': 'small circle',
    'p': 'AVAIL (PrtlyCldy => ( ovly P',
    'q': 'AVAIL',
    'r': 'Restrooms',
    's': 'OVERLAY SHIP/boats',
    't': 'Tornado',
    'u': 'OVERLAYED TRUCK',
    'v': 'OVERLAYED Van',
    'w': 'Flooding (Avalanches/Slides)',
    'x': 'Wreck or Obstruction ->X<-',
    'y': 'Skywarn',
    'z': 'OVERLAYED Shelter',
    '{': 'AVAIL? (Fog ==> E ovly F)',
    '|': 'TNC Stream Switch',
    '}': 'AVAIL? (maybe)',
    '~': 'TNC Stream Switch',
}


def _anytone_models() -> list[str]:
    import anytone

    return sorted(anytone.ANYTONE_MODELS)


def _opengd77_models() -> list[str]:
    import opengd77

    return sorted(opengd77.OPENGD77_MODELS)


# --------------------------------------------------------------------------------------
# YAML load/save
# --------------------------------------------------------------------------------------


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    return data if isinstance(data, dict) else {}


def backup_path_for(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def backup_existing(path: Path) -> Path | None:
    """Copy `path` to backup_path_for(path) (overwriting a previous backup - only the most
    recent pre-change version is kept), if `path` actually exists. Returns the backup path,
    or None if there was nothing to back up."""
    if not path.exists():
        return None
    backup_path = backup_path_for(path)
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, backup_path)
    return backup_path


def save_yaml(path: Path, data: dict[str, Any]) -> None:
    """Write `data` to `path` as YAML, first backing up any existing content (see
    backup_existing()) - the only safety net against PyYAML's lossy round-trip (see the
    module docstring), not a full undo history."""
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_existing(path)
    with path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(data, handle, allow_unicode=True, sort_keys=False)


# Every top-level key this editor understands - see MainWindow._check_structure(), which
# offers to strip anything else out of a loaded file rather than silently dropping it the
# first time the file gets saved back out (collect() only ever reconstructs these keys).
KNOWN_TOP_LEVEL_KEYS = {
    "callsign", "contact_email", "cache_dir", "max_cache_age_days", "request_timeout",
    "repeaterbook", "repeatermap", "radioid", "geoapi_world", "anytone", "opengd77", "zones",
    "contacts", "talkgroups", "aprs_talkgroups", "default_talkgroup", "manual_channels", "codeplugs",
    "expert_mode",
}


# --------------------------------------------------------------------------------------
# Small reusable helpers
# --------------------------------------------------------------------------------------


def _wrapped_label(text: str, parent: QWidget | None = None) -> QLabel:
    """A QLabel with word-wrap on - plain QLabel(long_text) reports its own minimumSizeHint
    as wide as the longest unbroken line of `text`, which for a multi-sentence description
    (several hundred characters, no explicit "\\n") can run into the thousands of pixels;
    with no QLabel in this file ever opting into word-wrap, that minimum propagated all the
    way up to MainWindow's own minimum window size - observed as wider than a real screen
    even unmaximized. Word-wrap lets the label (and everything containing it) shrink freely
    instead, letting the text reflow to whatever width is actually available."""
    label = QLabel(text, parent)
    label.setWordWrap(True)
    return label


def _leading_digits(text: str) -> str:
    """Extracts just the leading digits of `text`, e.g. "7 – Handfunkgerät / HT" -> "7" -
    used to turn an APRS_SSID_OPTIONS combo box selection (or a freely-typed number, for
    which this is a no-op) back into the plain numeric string aprs_ssid itself stores."""
    digits = ""
    for char in text.strip():
        if char.isdigit():
            digits += char
        else:
            break
    return digits


def _prompt_value(parent: QWidget, title: str, label: str, suggestions: list[str], current: str = "") -> str | None:
    if suggestions:
        text, ok = QInputDialog.getItem(parent, title, label, suggestions, 0, editable=True)
    else:
        text, ok = QInputDialog.getText(parent, title, label, text=current)
    if not ok or not text.strip():
        return None
    return text.strip()


class NoWheelComboBox(QComboBox):
    """A QComboBox that ignores mouse-wheel events while its own popup is closed, so
    scrolling past one while scrolling a long tab/scroll area (combo boxes are scattered
    throughout this app's forms) doesn't silently change its selection - a well-known Qt
    combo-box annoyance. An ignored wheel event bubbles up to the parent widget (e.g. a
    QScrollArea), so the scroll happens there instead, same as scrolling over a QLabel
    would. Once the popup itself is open, wheel events pass through normally - scrolling
    the open dropdown list is exactly what a user expects then."""

    def wheelEvent(self, event) -> None:
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


class StringListEditor(QWidget):
    """A QListWidget-like editor for a flat list[str] (countries, bands, modes, networks,
    callsigns, ...), with Add/Edit/Remove/Up/Down buttons. `suggestions` (if given)
    populates an editable combo box when adding/editing, instead of a plain text prompt.
    Emits `changed` after add/edit/remove/reorder, for a caller that needs to react live
    (e.g. GeoZoneDialog's map preview) rather than only reading values() on demand."""

    changed = Signal()

    def __init__(self, suggestions: list[str] | None = None, add_label: str = "Wert", parent=None):
        super().__init__(parent)
        self._suggestions = suggestions or []
        self._add_label = add_label

        self.table = QTableWidget(0, 1, self)
        self.table.horizontalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)

        add_btn = QPushButton("+ Hinzufügen")
        edit_btn = QPushButton("Bearbeiten")
        remove_btn = QPushButton("Entfernen")
        up_btn = QPushButton("↑")
        down_btn = QPushButton("↓")
        add_btn.clicked.connect(self._add)
        edit_btn.clicked.connect(self._edit)
        remove_btn.clicked.connect(self._remove)
        up_btn.clicked.connect(lambda: self._move(-1))
        down_btn.clicked.connect(lambda: self._move(1))

        buttons = QHBoxLayout()
        for b in (add_btn, edit_btn, remove_btn, up_btn, down_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def values(self) -> list[str]:
        return [self.table.item(row, 0).text() for row in range(self.table.rowCount())]

    def set_values(self, values: list[str]) -> None:
        self.table.setRowCount(0)
        for value in values:
            self._append_row(str(value))

    def _append_row(self, value: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(value))

    def _add(self) -> None:
        value = _prompt_value(self, "Hinzufügen", self._add_label, self._suggestions)
        if value:
            self._append_row(value)
            self.changed.emit()

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        current = self.table.item(row, 0).text()
        value = _prompt_value(self, "Bearbeiten", self._add_label, self._suggestions, current)
        if value:
            self.table.item(row, 0).setText(value)
            self.changed.emit()

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self.changed.emit()

    def _move(self, delta: int) -> None:
        row = self.table.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < self.table.rowCount()):
            return
        a, b = self.table.item(row, 0).text(), self.table.item(target, 0).text()
        self.table.item(row, 0).setText(b)
        self.table.item(target, 0).setText(a)
        self.table.setCurrentCell(target, 0)
        self.changed.emit()


class MultiColumnStringListEditor(QWidget):
    """Like StringListEditor, but flows its items into as many columns as the widget's
    current width allows (QListWidget's own wrapping flow, reflowing live on resize)
    instead of a single narrow column - suited to a long, order-independent flat list of
    short strings (e.g. countries) where StringListEditor's one-row-per-entry layout would
    otherwise force a lot of scrolling. No up/down reordering, unlike StringListEditor -
    there's nothing here for an order to mean."""

    def __init__(self, suggestions: list[str] | None = None, add_label: str = "Wert", parent=None):
        super().__init__(parent)
        self._suggestions = suggestions or []
        self._add_label = add_label

        self.list_widget = QListWidget(self)
        self.list_widget.setFlow(QListView.TopToBottom)
        self.list_widget.setWrapping(True)
        self.list_widget.setResizeMode(QListView.Adjust)
        self.list_widget.setUniformItemSizes(True)
        self.list_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list_widget.setMinimumHeight(160)
        self.list_widget.itemDoubleClicked.connect(lambda _item: self._edit())
        self._update_grid_size()

        add_btn = QPushButton("+ Hinzufügen")
        edit_btn = QPushButton("Bearbeiten")
        remove_btn = QPushButton("Entfernen")
        add_btn.clicked.connect(self._add)
        edit_btn.clicked.connect(self._edit)
        remove_btn.clicked.connect(self._remove)

        buttons = QHBoxLayout()
        for b in (add_btn, edit_btn, remove_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.list_widget)
        layout.addLayout(buttons)

    def values(self) -> list[str]:
        return [self.list_widget.item(i).text() for i in range(self.list_widget.count())]

    def set_values(self, values: list[str]) -> None:
        self.list_widget.clear()
        for value in values:
            self.list_widget.addItem(str(value))
        self._update_grid_size()

    def _update_grid_size(self) -> None:
        """Size each cell to fit its widest text in full (suggestions and current values
        both, so the width doesn't jump around as entries are added/removed) rather than
        Qt's own default grid, which can be too narrow and clip long entries (e.g. "Bosnia
        and Herzegovina") - fewer, wider columns fit as a result, which is the point."""
        metrics = QFontMetrics(self.list_widget.font())
        texts = self._suggestions + self.values()
        widest = max((metrics.horizontalAdvance(text) for text in texts), default=80)
        self.list_widget.setGridSize(QSize(widest + 32, metrics.height() + 10))

    def _add(self) -> None:
        value = _prompt_value(self, "Hinzufügen", self._add_label, self._suggestions)
        if value:
            self.list_widget.addItem(value)
            self._update_grid_size()

    def _edit(self) -> None:
        item = self.list_widget.currentItem()
        if item is None:
            return
        value = _prompt_value(self, "Bearbeiten", self._add_label, self._suggestions, item.text())
        if value:
            item.setText(value)
            self._update_grid_size()

    def _remove(self) -> None:
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)


class OptionalInt(QWidget):
    """A checkbox + spin box pair for an optional integer field (e.g.
    max_channels_per_zone/min_channels_to_split) - unchecked means "unset", which omits the
    key entirely from the saved YAML rather than writing a 0 or null."""

    def __init__(self, minimum: int = 0, maximum: int = 100000, parent=None):
        super().__init__(parent)
        self.checkbox = QCheckBox("gesetzt")
        self.spin = QSpinBox()
        self.spin.setRange(minimum, maximum)
        self.spin.setEnabled(False)
        self.checkbox.toggled.connect(self.spin.setEnabled)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.checkbox)
        layout.addWidget(self.spin)
        layout.addStretch(1)

    def value(self) -> int | None:
        return self.spin.value() if self.checkbox.isChecked() else None

    def set_value(self, value: int | None) -> None:
        self.checkbox.setChecked(value is not None)
        self.spin.setEnabled(value is not None)
        if value is not None:
            self.spin.setValue(int(value))


class KeyValueEditor(QWidget):
    """A two-column QTableWidget editor for a dict[str, int] (aprs_talkgroups: network name
    -> talkgroup ID), or - with allow_none=True - dict[str, int | None] (aprs_talkgroups:
    repeaters: callsign -> talkgroup ID or explicit "none"/disabled, see
    AprsTalkgroupsEditor). The value column then also accepts NONE_VALUE_TEXT (case-
    insensitive), stored as a real Python None rather than being indistinguishable from
    "no entry at all" - an explicit None and a missing key mean different things to
    anytone._resolve_aprs_talkgroup().

    `key_choices_provider` (a callable, evaluated fresh on every "+ Hinzufügen" click -
    not a fixed list, since e.g. a codeplug's own known repeaters can change as its
    channels get recomputed) restricts the key column to a strict pick-one-from-a-list
    selection instead of the usual free-text-with-suggestions prompt, and the key column
    is no longer directly editable in the table either - both needed together, since
    QTableWidget's own in-place cell editing would otherwise still let free text back in
    through the side door."""

    NONE_VALUE_TEXT = "Aus (kein APRS)"

    def __init__(
        self,
        key_suggestions: list[str] | None = None,
        key_label: str = "Netzwerk",
        allow_none: bool = False,
        key_choices_provider=None,
        parent=None,
    ):
        super().__init__(parent)
        self._key_suggestions = key_suggestions or []
        self._key_label = key_label
        self._allow_none = allow_none
        self._key_choices_provider = key_choices_provider

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(
            [key_label, f"Talkgroup-ID{' (oder \"' + self.NONE_VALUE_TEXT + '\")' if allow_none else ''}"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.AllEditTriggers)

        add_btn = QPushButton("+ Hinzufügen")
        remove_btn = QPushButton("Entfernen")
        add_btn.clicked.connect(self._add)
        remove_btn.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        buttons.addWidget(add_btn)
        buttons.addWidget(remove_btn)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def values(self) -> dict[str, int | None]:
        result: dict[str, int | None] = {}
        for row in range(self.table.rowCount()):
            key_item = self.table.item(row, 0)
            value_item = self.table.item(row, 1)
            if not key_item or not key_item.text().strip():
                continue
            key = key_item.text().strip()
            text = value_item.text().strip() if value_item else ""
            if self._allow_none and text.lower() == self.NONE_VALUE_TEXT.lower():
                result[key] = None
                continue
            try:
                result[key] = int(text) if text else 0
            except ValueError:
                continue
        return result

    def set_values(self, values: dict[str, Any]) -> None:
        self.table.setRowCount(0)
        for key, value in values.items():
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._set_key_item(row, str(key))
            display = self.NONE_VALUE_TEXT if (self._allow_none and value is None) else str(value)
            self.table.setItem(row, 1, QTableWidgetItem(display))

    def configure(self, key_choices_provider) -> None:
        """Set/replace key_choices_provider after construction - needed wherever the
        provider itself depends on something not built yet at __init__ time (e.g.
        CodeplugWidget's own channels_map_panel, or MainWindow's whole codeplugs_tab for
        the global "Talkgroups (global)" tab's own editor)."""
        self._key_choices_provider = key_choices_provider

    def _set_key_item(self, row: int, key: str) -> None:
        item = QTableWidgetItem(key)
        if self._key_choices_provider is not None:
            # Selected from a closed list, not typed - editing the cell directly would be
            # a free-text side door around that, so it's locked read-only; removing and
            # re-adding the row is still how to change it.
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        self.table.setItem(row, 0, item)

    def _add(self) -> None:
        if self._key_choices_provider is not None:
            choices = [c for c in self._key_choices_provider() if c not in self.values()]
            if not choices:
                QMessageBox.information(
                    self, "Keine Auswahl verfügbar",
                    f"Keine (weiteren) {self._key_label} verfügbar - die tatsächlichen Kanäle "
                    "wurden gerade automatisch berechnet, aber keiner passt (z.B. weil noch "
                    "keine Länder konfiguriert sind, oder schon jedes gefundene Rufzeichen "
                    "hier eingetragen ist).",
                )
                return
            key, ok = QInputDialog.getItem(self, "Hinzufügen", self._key_label, choices, 0, editable=False)
            if not ok or not key:
                return
        else:
            key = _prompt_value(self, "Hinzufügen", self._key_label, self._key_suggestions)
            if not key:
                return
        row = self.table.rowCount()
        self.table.insertRow(row)
        self._set_key_item(row, key)
        self.table.setItem(row, 1, QTableWidgetItem("0"))

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)


class AprsTalkgroupsEditor(QWidget):
    """Which DMR talkgroup each network's synthetic APRS-via-DMR channel uses (see
    anytone._aprs_channels()), plus an optional per-repeater override: if the repeater
    anytone.py ends up using as a given network's APRS channel host has its own entry
    here, it wins over that network's own setting - including an explicit "Aus" entry
    (KeyValueEditor.NONE_VALUE_TEXT), which disables digital APRS for that network
    entirely (falls back to analog APRS) for that specific repeater, even though the
    network itself has a talkgroup configured - see anytone._resolve_aprs_talkgroup().
    Used both as the shared "Talkgroups (global)" default and, wrapped in an
    OverridableSection, as a codeplug's own override of it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.networks_editor = KeyValueEditor(DMR_NETWORK_SUGGESTIONS, "Netzwerk")
        self.repeaters_editor = KeyValueEditor(key_label="Rufzeichen", allow_none=True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(_wrapped_label(
            "Talkgroup je Netzwerk - der Standard, den jedes Relais dieses Netzwerks für "
            "sein digitales APRS verwendet. Nur DMR-Netzwerke (z.B. BrandMeister, DMR+) "
            "stehen zur Auswahl - FM-Netze wie EchoLink/AllStar/IRLP kennen kein "
            "digitales APRS. Gesetzt: Kanäle dieses Netzwerks senden APRS digital über "
            "die angegebene Talkgroup-ID. Nicht gesetzt: alle Kanäle dieses Netzwerks "
            "bekommen stattdessen analoges APRS (2m, 144.800 MHz)."
        ))
        layout.addWidget(self.networks_editor)
        layout.addWidget(_wrapped_label(
            "Talkgroup je Relais - überschreibt die Netzwerk-Einstellung, wenn genau "
            "dieses Relais als APRS-Kanal für sein Netzwerk verwendet wird. Auswahl nur "
            "aus den tatsächlich generierten Kanälen (werden beim Hinzufügen bei Bedarf "
            "automatisch berechnet - kann je nach Cache einen Moment dauern), keine "
            "Freitexteingabe. "
            f'"{KeyValueEditor.NONE_VALUE_TEXT}" deaktiviert digitales APRS für dieses '
            "Relais, auch wenn das Netzwerk selbst eine Talkgroup konfiguriert hat."
        ))
        layout.addWidget(self.repeaters_editor)

    def configure(self, repeater_choices_provider) -> None:
        """Set/replace what "+ Hinzufügen" offers for the repeaters editor's callsign
        column - see KeyValueEditor.configure()."""
        self.repeaters_editor.configure(repeater_choices_provider)

    def values(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if self.networks_editor.values():
            result["networks"] = self.networks_editor.values()
        if self.repeaters_editor.values():
            result["repeaters"] = self.repeaters_editor.values()
        return result

    def set_values(self, data: dict[str, Any]) -> None:
        self.networks_editor.set_values(data.get("networks") or {})
        self.repeaters_editor.set_values(data.get("repeaters") or {})


# --------------------------------------------------------------------------------------
# Contacts / Talkgroups editors
# --------------------------------------------------------------------------------------


class ContactsEditor(QWidget):
    """Editor for a "contacts:" list - each row is either a plain callsign (looked up live
    against radioid.net when the codeplug is built) or an explicit {dmr_id, name} pair (used
    as-is, no lookup - e.g. for a commercial ID or reflector module)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["Typ", "Rufzeichen / DMR-ID", "Name (nur bei DMR-ID nötig)"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)

        add_btn = QPushButton("+ Hinzufügen")
        remove_btn = QPushButton("Entfernen")
        add_btn.clicked.connect(self._add)
        remove_btn.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        buttons.addWidget(add_btn)
        buttons.addWidget(remove_btn)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        contacts_hint = QLabel(
            "Rufzeichen: DMR-ID wird beim Erzeugen live bei radioid.net nachgeschlagen.\n"
            "DMR-ID: fester Eintrag ohne Nachschlagen, z.B. für ein Reflektor-Modul."
        )
        contacts_hint.setWordWrap(True)
        layout.addWidget(contacts_hint)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _add_row(self, kind: str, value: str, name: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        combo = NoWheelComboBox()
        combo.addItems(["Rufzeichen", "DMR-ID"])
        combo.setCurrentText("DMR-ID" if kind == "dmr_id" else "Rufzeichen")
        self.table.setCellWidget(row, 0, combo)
        self.table.setItem(row, 1, QTableWidgetItem(value))
        self.table.setItem(row, 2, QTableWidgetItem(name))

    def _add(self) -> None:
        self._add_row("callsign", "", "")

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)

    def values(self) -> list[Any]:
        result: list[Any] = []
        for row in range(self.table.rowCount()):
            combo: QComboBox = self.table.cellWidget(row, 0)
            value_item = self.table.item(row, 1)
            name_item = self.table.item(row, 2)
            value = value_item.text().strip() if value_item else ""
            name = name_item.text().strip() if name_item else ""
            if not value:
                continue
            if combo.currentText() == "DMR-ID":
                try:
                    result.append({"dmr_id": int(value), "name": name})
                except ValueError:
                    continue
            else:
                result.append({"callsign": value, "name": name} if name else value)
        return result

    def set_values(self, entries: list[Any]) -> None:
        self.table.setRowCount(0)
        for entry in entries:
            if isinstance(entry, str):
                self._add_row("callsign", entry, "")
            elif isinstance(entry, dict):
                if "dmr_id" in entry:
                    self._add_row("dmr_id", str(entry.get("dmr_id", "")), str(entry.get("name", "")))
                else:
                    self._add_row("callsign", str(entry.get("callsign", "")), str(entry.get("name", "")))


class TalkgroupsEditor(QWidget):
    """Editor for a "talkgroups:" pin list - each row is a talkgroup ID, with an optional
    explicit name override (needed for an ID BrandMeister's own registry doesn't have,
    e.g. 7 for the local XLX-reflector module)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["Talkgroup-ID", "Name (optional, überschreibt BrandMeister)"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)

        add_btn = QPushButton("+ Hinzufügen")
        remove_btn = QPushButton("Entfernen")
        add_btn.clicked.connect(self._add)
        remove_btn.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        buttons.addWidget(add_btn)
        buttons.addWidget(remove_btn)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _add(self) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem("0"))
        self.table.setItem(row, 1, QTableWidgetItem(""))

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)

    def values(self) -> list[Any]:
        result: list[Any] = []
        for row in range(self.table.rowCount()):
            id_item = self.table.item(row, 0)
            name_item = self.table.item(row, 1)
            if not id_item or not id_item.text().strip():
                continue
            try:
                talkgroup_id = int(id_item.text())
            except ValueError:
                continue
            name = name_item.text().strip() if name_item else ""
            result.append({"id": talkgroup_id, "name": name} if name else talkgroup_id)
        return result

    def set_values(self, entries: list[Any]) -> None:
        self.table.setRowCount(0)
        for entry in entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            if isinstance(entry, dict):
                self.table.setItem(row, 0, QTableWidgetItem(str(entry.get("id", ""))))
                self.table.setItem(row, 1, QTableWidgetItem(str(entry.get("name", ""))))
            else:
                self.table.setItem(row, 0, QTableWidgetItem(str(entry)))
                self.table.setItem(row, 1, QTableWidgetItem(""))


# --------------------------------------------------------------------------------------
# geo_zones / hotspot_zones editors
# --------------------------------------------------------------------------------------


class RepeaterFetchWorker(QThread):
    """Fetches every repeater for `countries` (repeaters.build_country_repeaters() - the
    exact same source cpgen.py's own generator reads) on a background thread, since a cold
    cache means several live BrandMeister/RepeaterBook/repeatermap.de lookups that would otherwise freeze
    the GUI. Shared by GeoZoneDialog (a single zone's own map) and GeoZonesMapWindow (every
    configured geo-zone at once) - both only need the raw repeater list, then do their own
    (fast, local) codeplug._repeaters_in_geo_zone() filtering once this returns."""

    fetched = Signal(list)
    failed = Signal(str)

    def __init__(self, countries: list[str], parent=None):
        super().__init__(parent)
        self.countries = countries

    def run(self) -> None:
        try:
            import config as config_module
            import repeaters as repeaters_module

            cpgen_config = config_module.CpgenConfig.load()
            brandmeister_config = cpgen_config.brandmeister_config()
            repeaterbook_config = cpgen_config.repeaterbook_config()
            repeatermap_config = cpgen_config.repeatermap_config()
            manual_channels_config = cpgen_config.manual_channels_config()
            all_repeaters = []
            for country in self.countries:
                all_repeaters.extend(
                    repeaters_module.build_country_repeaters(
                        country, brandmeister_config, repeaterbook_config, repeatermap_config,
                        manual_channels_config,
                    )
                )
            self.fetched.emit(all_repeaters)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self.failed.emit(str(exc))


class ChannelComparisonWorker(QThread):
    """Cross-compares every country the current Zonen-/Codeplug-config actually references
    (the global "Zonen (global)" countries and every codeplug's own zones-override
    countries) - deliberately NOT "whatever happens to already be in the cache"
    (repeaters.cached_countries()), since a country nobody's config wants anymore is just
    noise here. A referenced country whose cache is missing or was invalidated gets fetched
    fresh right here (compare_country_channels()'s own get_country() calls fetch on a cache
    miss exactly like any other cold-cache fetch, no extra force_refresh needed) rather than
    silently being left out. Uses repeaters.compare_country_channels() - deliberately NOT
    build_country_repeaters(), which would silently merge sources together and discard
    exactly the disagreements this is meant to surface - on a background thread, for the
    "Kanäle (Quellenvergleich)" tab."""

    finished_compare = Signal(list)  # list[repeaters.ChannelComparison]
    failed = Signal(str)

    def run(self) -> None:
        try:
            import config as config_module
            import repeaters as repeaters_module

            cpgen_config = config_module.CpgenConfig.load()
            brandmeister_config = cpgen_config.brandmeister_config()
            repeaterbook_config = cpgen_config.repeaterbook_config()
            repeatermap_config = cpgen_config.repeatermap_config()
            countries = set(cpgen_config.zone_settings.get("countries") or [])
            for _output, _backend_config, codeplug in cpgen_config.codeplugs():
                countries.update(codeplug.zone_filters.get("countries") or [])
            countries = sorted(countries)
            if not countries:
                raise RuntimeError(
                    "Keine Länder in \"Zonen (global)\" oder den Codeplugs konfiguriert - "
                    "es gibt nichts zum Vergleichen."
                )
            comparisons = []
            for country in countries:
                comparisons.extend(
                    repeaters_module.compare_country_channels(
                        country, brandmeister_config, repeaterbook_config, repeatermap_config,
                    )
                )
            self.finished_compare.emit(comparisons)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self.failed.emit(str(exc))


class CacheRefreshWorker(QThread):
    """Runs cache_admin.refresh() on a background thread - a live re-fetch (potentially of
    every currently-cached country in sequence, for "Alle aktualisieren") that would
    otherwise freeze the GUI, same reasoning as every other live-fetch worker in this file.
    Used by CacheManagerDialog; invalidate() itself (plain file deletion, no network
    involved) runs directly on the GUI thread instead, since it's fast enough not to need
    one."""

    finished_refresh = Signal(list)  # countries (or repeatermap.de's own stand-in) actually refreshed
    failed = Signal(str)

    def __init__(self, source: str, countries: list[str] | None, parent=None):
        super().__init__(parent)
        self.source = source
        self.countries = countries

    def run(self) -> None:
        try:
            import cache_admin
            import config as config_module

            cpgen_config = config_module.CpgenConfig.load()
            result = cache_admin.refresh(
                self.source, self.countries,
                cpgen_config.brandmeister_config(), cpgen_config.repeaterbook_config(),
                cpgen_config.repeatermap_config(),
            )
            self.finished_refresh.emit(result)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self.failed.emit(str(exc))


class GeoZoneDialog(QDialog):
    """One geo_zones entry: name, mode (area/waypoints), radius_km, points (place-name
    strings or "lat, lon" pairs - order matters for "waypoints" mode, since each
    consecutive pair of points becomes one leg of the route), scan_list, roaming_zone,
    read_static_talkgroups. `countries_provider` (from the parent ZonesEditor's own
    "Länder"-Positivliste - this dialog has no country list of its own) enables the "Relais
    laden und anzeigen" button on the map panel; without one, that button is hidden."""

    def __init__(self, countries_provider=None, parent=None):
        super().__init__(parent)
        self._countries_provider = countries_provider
        self._matched_repeaters: list[tuple[str, float, float]] = []
        self._fetch_worker: RepeaterFetchWorker | None = None
        self.setWindowTitle("Geo-Zone")
        self.name_edit = QLineEdit()
        self.mode_combo = NoWheelComboBox()
        self.mode_combo.addItems(["area", "waypoints"])
        self.radius_spin = QDoubleSpinBox()
        self.radius_spin.setRange(0, 10000)
        self.radius_spin.setValue(50)
        self.radius_spin.setSuffix(" km")
        self.points_editor = StringListEditor(add_label='Ort ("Stadt, Land") oder "lat, lon"')
        self.scan_list_check = QCheckBox("Scanliste erzeugen (AnyTone ScanList.CSV)")
        self.scan_list_check.setToolTip(
            "Scanlisten dürfen sich nicht überlappen: landet ein Relais in zwei "
            "scanlisten-aktivierten Zonen, wird es aus der größeren der beiden entfernt "
            "(nur aus der Scanliste - die Zonenmitgliedschaft selbst bleibt unverändert)."
        )
        self.roaming_zone_check = QCheckBox("Roaming-Zone erzeugen (AnyTone RoamingZone.CSV)")
        self.read_static_talkgroups_check = QCheckBox(
            "TGs aus den BrandMeister-Repeatern in der Zone auslesen und als angepinnte TGs hinzufügen"
        )
        self.read_static_talkgroups_check.setToolTip(
            "Liest live von BrandMeister die statisch geschalteten Talkgroups jedes "
            "BrandMeister-Relais dieser Zone aus und pinnt sie zusätzlich in "
            "DMRTalkGroups.CSV. Kostet einen API-Aufruf pro BrandMeister-Relais der Zone."
        )

        form = QFormLayout()
        form.addRow("Name:", self.name_edit)
        form.addRow("Modus:", self.mode_combo)
        form.addRow("Radius:", self.radius_spin)
        form.addRow(self.scan_list_check)
        form.addRow(self.roaming_zone_check)
        form.addRow(self.read_static_talkgroups_check)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addLayout(form)
        left_layout.addWidget(QLabel("Punkte (Reihenfolge zählt bei \"waypoints\"):"))
        left_layout.addWidget(self.points_editor)
        left_layout.addWidget(buttons)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(self._build_map_panel())
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        layout = QVBoxLayout(self)
        layout.addWidget(splitter)
        self.resize(1400, 800)
        self._refresh_map()
        self._maybe_load_repeaters()

    def _build_map_panel(self) -> QWidget:
        """The right-hand side of the dialog: a tile-provider picker, a manual refresh
        button (adding/editing/removing/reordering a point, or changing mode/radius/tile
        provider, already refreshes the map on its own via points_editor's own "changed"
        signal plus the other widgets' native ones - this button is a fallback for
        anything that doesn't, e.g. a stale geocoding result once geoapi.world's cache
        picks up a better match), and the map itself (or, if PySide6's WebEngine addon
        isn't installed, an explanatory label instead of crashing the whole editor over one
        missing optional piece)."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)

        top = QHBoxLayout()
        top.addWidget(QLabel("Karte:"))
        self.map_provider_combo = NoWheelComboBox()
        self.map_provider_combo.addItems(list(TILE_PROVIDERS))
        self.map_provider_combo.currentTextChanged.connect(self._refresh_map)
        top.addWidget(self.map_provider_combo)
        refresh_btn = QPushButton("🔄 Karte aktualisieren")
        refresh_btn.setToolTip(
            "Die Karte aktualisiert sich bei Punkte-/Modus-/Radius-Änderungen bereits von "
            "selbst - dieser Knopf lädt sie nur zur Sicherheit erneut."
        )
        refresh_btn.clicked.connect(self._refresh_map)
        top.addWidget(refresh_btn)
        if self._countries_provider is not None:
            self.load_repeaters_btn = QPushButton("🛰️ Relais laden und anzeigen")
            self.load_repeaters_btn.setToolTip(
                "Lädt live alle Relais der konfigurierten Länder (kann - je nach Cache - "
                "einige Sekunden dauern) und zeigt die, die innerhalb dieser Zone liegen, "
                "mit Kanalnamen an."
            )
            self.load_repeaters_btn.clicked.connect(self._load_repeaters)
            top.addWidget(self.load_repeaters_btn)
            self.show_repeaters_check = QCheckBox("Relais anzeigen")
            self.show_repeaters_check.setChecked(True)
            self.show_repeaters_check.setToolTip(
                "Blendet bereits geladene Relais auf der Karte aus/ein, ohne sie erneut zu laden."
            )
            self.show_repeaters_check.toggled.connect(self._refresh_map)
            top.addWidget(self.show_repeaters_check)
            self.show_repeater_labels_check = QCheckBox("Kanalnamen anzeigen")
            self.show_repeater_labels_check.setChecked(True)
            self.show_repeater_labels_check.setToolTip(
                "Blendet nur die Kanalnamen-Beschriftung der Relais-Punkte aus/ein - die "
                "Punkte selbst bleiben sichtbar, praktisch bei sehr vielen Relais."
            )
            self.show_repeater_labels_check.toggled.connect(self._refresh_map)
            top.addWidget(self.show_repeater_labels_check)
        else:
            self.show_repeaters_check = None
            self.show_repeater_labels_check = None
        top.addStretch(1)
        layout.addLayout(top)

        if QWebEngineView is not None:
            self.map_view = QWebEngineView()
            layout.addWidget(self.map_view)
        else:
            self.map_view = None
            layout.addWidget(_wrapped_label(
                "Kartenvorschau nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            ))

        self.mode_combo.currentTextChanged.connect(self._refresh_map)
        self.radius_spin.valueChanged.connect(self._refresh_map)
        self.points_editor.changed.connect(self._refresh_map)
        return panel

    def _current_zone_payload(self) -> dict[str, Any]:
        return {
            "name": self.name_edit.text().strip() or "Zone",
            "mode": self.mode_combo.currentText(),
            "radius_km": self.radius_spin.value(),
            "points": _resolve_dialog_points(self.points_editor.values()),
        }

    def _refresh_map(self) -> None:
        if self.map_view is None:
            return
        show_repeaters = self.show_repeaters_check is None or self.show_repeaters_check.isChecked()
        show_labels = self.show_repeater_labels_check is None or self.show_repeater_labels_check.isChecked()
        repeaters = self._matched_repeaters if show_repeaters else []
        html = _build_map_html(
            [self._current_zone_payload()], self.map_provider_combo.currentText(), repeaters, show_labels
        )
        self.map_view.setHtml(html, baseUrl=QUrl("https://cpgen.local/"))

    def _maybe_load_repeaters(self) -> None:
        """Auto-triggers the repeater lookup as soon as this dialog opens (add or edit),
        rather than making the user click "Relais laden und anzeigen" first. Silent no-op
        if there's no countries_provider (button doesn't exist then either) or no
        countries configured yet - the "please pick a country first" notice only makes
        sense as a response to an explicit click, not as a popup greeting an empty dialog."""
        if self._countries_provider is not None and self._countries_provider():
            self._load_repeaters()

    def _load_repeaters(self) -> None:
        countries = self._countries_provider() if self._countries_provider else []
        if not countries:
            QMessageBox.information(
                self, "Keine Länder",
                "Für die Relais-Suche werden Länder benötigt - bitte zuerst in der "
                "Länder-Positivliste mindestens ein Land aktivieren.",
            )
            return
        self.load_repeaters_btn.setEnabled(False)
        self.load_repeaters_btn.setText("Lade Relais…")
        self._fetch_worker = RepeaterFetchWorker(countries, self)
        self._fetch_worker.fetched.connect(self._on_repeaters_fetched)
        self._fetch_worker.failed.connect(self._on_repeaters_failed)
        self._fetch_worker.start()

    def _on_repeaters_fetched(self, all_repeaters: list) -> None:
        import codeplug as codeplug_module

        zone = self._current_zone_payload()
        matched: list[tuple[str, float, float]] = []
        if zone["points"] and zone["radius_km"]:
            spec = GeoZoneSpec(name="", mode=zone["mode"], radius_km=zone["radius_km"], points=zone["points"])
            for repeater in codeplug_module._repeaters_in_geo_zone(all_repeaters, spec):
                if repeater.latitude is not None and repeater.longitude is not None:
                    matched.append((_repeater_channel_label(repeater), repeater.latitude, repeater.longitude))
        self._matched_repeaters = matched
        self.load_repeaters_btn.setEnabled(True)
        self.load_repeaters_btn.setText(f"🛰️ Relais laden und anzeigen ({len(matched)} gefunden)")
        self._refresh_map()

    def _on_repeaters_failed(self, message: str) -> None:
        self.load_repeaters_btn.setEnabled(True)
        self.load_repeaters_btn.setText("🛰️ Relais laden und anzeigen")
        QMessageBox.warning(self, "Fehler beim Laden der Relais", message)

    def _on_accept(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "Fehlt", "Bitte einen Namen angeben.")
            return
        if not self.points_editor.values():
            QMessageBox.warning(self, "Fehlt", "Bitte mindestens einen Punkt angeben.")
            return
        self.accept()

    def to_dict(self) -> dict[str, Any]:
        points: list[Any] = []
        for raw in self.points_editor.values():
            parts = [p.strip() for p in raw.split(",")]
            if len(parts) == 2:
                try:
                    points.append([float(parts[0]), float(parts[1])])
                    continue
                except ValueError:
                    pass
            points.append(raw)
        return {
            "name": self.name_edit.text().strip(),
            "mode": self.mode_combo.currentText(),
            "radius_km": self.radius_spin.value(),
            "points": points,
            "scan_list": self.scan_list_check.isChecked(),
            "roaming_zone": self.roaming_zone_check.isChecked(),
            "read_static_talkgroups": self.read_static_talkgroups_check.isChecked(),
        }

    def load(self, entry: dict[str, Any]) -> None:
        self.name_edit.setText(str(entry.get("name", "")))
        mode = str(entry.get("mode", "area"))
        if mode in ("area", "waypoints"):
            self.mode_combo.setCurrentText(mode)
        self.radius_spin.setValue(float(entry.get("radius_km", 50) or 0))
        self.scan_list_check.setChecked(bool(entry.get("scan_list", False)))
        self.roaming_zone_check.setChecked(bool(entry.get("roaming_zone", False)))
        self.read_static_talkgroups_check.setChecked(bool(entry.get("read_static_talkgroups", False)))
        rendered = []
        for point in entry.get("points") or []:
            if isinstance(point, (list, tuple)) and len(point) == 2:
                rendered.append(f"{point[0]}, {point[1]}")
            else:
                rendered.append(str(point))
        self.points_editor.set_values(rendered)
        self._refresh_map()


class GeoZonesEditor(QWidget):
    """List of geo_zones entries, each edited via GeoZoneDialog. `countries_provider` (from
    the parent ZonesEditor's own "Länder"-Positivliste) is threaded through to every
    GeoZoneDialog this opens, and powers the "Karte aller Geo-Zonen" overview window's own
    live repeater lookup. `show_map` (default True) can suppress this editor's own inline
    preview map/"in separatem Fenster öffnen" button entirely - used for the per-codeplug
    zones override's inner editor (see CodeplugWidget), whose own map would sit inside
    OverridableSection's disabled subtree (and so go dark/unclickable, showing only this
    override's own - often empty - entries) whenever the override itself isn't enabled;
    CodeplugChannelsMapPanel already covers that need better there (always clickable, and
    showing the actually-effective - global-or-override - geo-zones with only the channels
    that actually end up in that codeplug, not a raw unfiltered repeater match), so a
    second, sometimes-broken map button in the same tab would only confuse which one to
    use. The global "Zonen (global)" tab has no such override ambiguity and keeps its map."""

    def __init__(self, countries_provider=None, show_map: bool = True, parent=None):
        super().__init__(parent)
        self._countries_provider = countries_provider
        self._entries: list[dict[str, Any]] = []
        self._map_window: "GeoZonesMapWindow | None" = None
        self._show_map = show_map

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["Name", "Modus", "Radius (km)", "Punkte"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.doubleClicked.connect(self._edit)
        # Taller than QTableWidget's own default, and free to grow further - geo_zones
        # lists routinely run to a dozen or more entries (e.g. a real config's own 15), so
        # the default height left most of them scrolled out of view.
        self.table.setMinimumHeight(320)
        self.table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        add_btn = QPushButton("+ Neue Zone")
        edit_btn = QPushButton("Bearbeiten")
        remove_btn = QPushButton("Entfernen")
        add_btn.clicked.connect(self._add)
        edit_btn.clicked.connect(self._edit)
        remove_btn.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        for b in (add_btn, edit_btn, remove_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self.table)
        left_layout.addLayout(buttons)

        if not self._show_map:
            self.inline_map_view = None
            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(left)
            return

        # Right: a small always-visible preview of every zone in this block (zones only,
        # no repeaters/labels - kept light since it redraws on every add/edit/remove), with
        # a button above it to open the same zones in the full GeoZonesMapWindow (bigger,
        # with tile-provider choice and optional live repeater lookup).
        map_open_btn = QPushButton("🗺️ In separatem Fenster öffnen")
        map_open_btn.setToolTip(
            "Öffnet alle Geo-Zonen dieses Blocks in einem eigenen, größeren Fenster - dort "
            "auch mit Kartenanbieter-Auswahl und optional live geladenen Relais."
        )
        map_open_btn.clicked.connect(self.show_map_window)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(map_open_btn)
        if QWebEngineView is not None:
            self.inline_map_view = QWebEngineView()
            self.inline_map_view.setMinimumWidth(200)
            right_layout.addWidget(self.inline_map_view)
        else:
            self.inline_map_view = None
            right_layout.addWidget(_wrapped_label(
                "Kartenvorschau nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            ))

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)

        self._refresh_inline_map()

    def _refresh_inline_map(self) -> None:
        if not self._show_map or self.inline_map_view is None:
            return
        resolved_zones = []
        for entry in self._entries:
            points = _resolve_dialog_points(_render_zone_points_as_strings(entry.get("points") or []))
            resolved_zones.append({
                "name": str(entry.get("name", "")),
                "mode": str(entry.get("mode", "area")),
                "radius_km": float(entry.get("radius_km", 0) or 0),
                "points": points,
            })
        html = _build_map_html(resolved_zones, "OpenStreetMap", None, False)
        self.inline_map_view.setHtml(html, baseUrl=QUrl("https://cpgen.local/"))

    def _refresh_row(self, row: int) -> None:
        entry = self._entries[row]
        self.table.setItem(row, 0, QTableWidgetItem(str(entry.get("name", ""))))
        self.table.setItem(row, 1, QTableWidgetItem(str(entry.get("mode", ""))))
        self.table.setItem(row, 2, QTableWidgetItem(str(entry.get("radius_km", ""))))
        self.table.setItem(row, 3, QTableWidgetItem(str(len(entry.get("points") or []))))

    def _add(self) -> None:
        dialog = GeoZoneDialog(countries_provider=self._countries_provider, parent=self)
        if dialog.exec() == QDialog.Accepted:
            self._entries.append(dialog.to_dict())
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._refresh_row(row)
            self._refresh_inline_map()

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        dialog = GeoZoneDialog(countries_provider=self._countries_provider, parent=self)
        dialog.load(self._entries[row])
        if dialog.exec() == QDialog.Accepted:
            self._entries[row] = dialog.to_dict()
            self._refresh_row(row)
            self._refresh_inline_map()

    def show_map_window(self) -> None:
        if self._map_window is None:
            self._map_window = GeoZonesMapWindow(
                zones_provider=self.values, countries_provider=self._countries_provider, parent=self
            )
        self._map_window.refresh_from_source()
        self._map_window.show()
        self._map_window.raise_()
        self._map_window.activateWindow()

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            del self._entries[row]
            self._refresh_inline_map()

    def values(self) -> list[dict[str, Any]]:
        return list(self._entries)

    def set_values(self, entries: list[dict[str, Any]]) -> None:
        self._entries = [dict(e) for e in entries]
        self.table.setRowCount(0)
        for row in range(len(self._entries)):
            self.table.insertRow(row)
            self._refresh_row(row)
        self._refresh_inline_map()


class GeoZonesMapWindow(QDialog):
    """A separate, non-modal, resizable window showing every geo-zone `zones_provider()`
    currently returns at once on one map (points, per-point radius circles, coverage hull,
    each zone in its own color) plus, once "Relais laden und anzeigen" is clicked, every
    matching repeater with a decluttered channel-name label. Opened from the "Karte aller
    Geo-Zonen" button at the top of GeoZonesEditor and from the main window's Tools menu -
    a separate window rather than embedding it inline, so it can stay open (and be resized
    or maximized independently) while the zones list underneath keeps being edited."""

    def __init__(self, zones_provider, countries_provider=None, parent=None):
        super().__init__(parent)
        self._zones_provider = zones_provider
        self._countries_provider = countries_provider
        self._current_zones: list[dict[str, Any]] = []
        self._matched_repeaters: list[tuple[str, float, float]] = []
        self._fetch_worker: RepeaterFetchWorker | None = None

        self.setWindowTitle("Geo-Zonen - Kartenübersicht")
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint)
        self.resize(1200, 850)

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Karte:"))
        self.provider_combo = NoWheelComboBox()
        self.provider_combo.addItems(list(TILE_PROVIDERS))
        self.provider_combo.currentTextChanged.connect(self._render_map)
        top.addWidget(self.provider_combo)
        refresh_btn = QPushButton("🔄 Zonen + Karte aktualisieren")
        refresh_btn.setToolTip("Liest die Geo-Zonen-Liste erneut ein (z.B. nach dem Bearbeiten einer Zone) und zeichnet die Karte neu.")
        refresh_btn.clicked.connect(self.refresh_from_source)
        top.addWidget(refresh_btn)
        if self._countries_provider is not None:
            self.load_repeaters_btn = QPushButton("🛰️ Relais laden und anzeigen")
            self.load_repeaters_btn.setToolTip(
                "Lädt live alle Relais der konfigurierten Länder (kann - je nach Cache - "
                "einige Sekunden dauern) und zeigt die, die innerhalb irgendeiner der "
                "Zonen liegen, mit Kanalnamen an."
            )
            self.load_repeaters_btn.clicked.connect(self._load_repeaters)
            top.addWidget(self.load_repeaters_btn)
            self.show_repeaters_check = QCheckBox("Relais anzeigen")
            self.show_repeaters_check.setChecked(True)
            self.show_repeaters_check.setToolTip(
                "Blendet bereits geladene Relais auf der Karte aus/ein, ohne sie erneut zu laden."
            )
            self.show_repeaters_check.toggled.connect(self._render_map)
            top.addWidget(self.show_repeaters_check)
            self.show_repeater_labels_check = QCheckBox("Kanalnamen anzeigen")
            self.show_repeater_labels_check.setChecked(True)
            self.show_repeater_labels_check.setToolTip(
                "Blendet nur die Kanalnamen-Beschriftung der Relais-Punkte aus/ein - die "
                "Punkte selbst bleiben sichtbar, praktisch bei sehr vielen Relais."
            )
            self.show_repeater_labels_check.toggled.connect(self._render_map)
            top.addWidget(self.show_repeater_labels_check)
        else:
            self.show_repeaters_check = None
            self.show_repeater_labels_check = None
        top.addStretch(1)
        layout.addLayout(top)

        if QWebEngineView is not None:
            self.map_view = QWebEngineView()
            layout.addWidget(self.map_view)
        else:
            self.map_view = None
            layout.addWidget(_wrapped_label(
                "Kartenvorschau nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            ))

        close_btn = QPushButton("Schließen")
        close_btn.clicked.connect(self.close)
        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

    def refresh_from_source(self) -> None:
        """Re-reads zones_provider() (geocoding any place-name points - cached, so only
        genuinely new points cost a live lookup) and redraws. Called on open and by the
        refresh button; deliberately does NOT re-run the repeater match automatically -
        that's a live API round-trip per country, only worth paying again on request."""
        resolved_zones = []
        for entry in self._zones_provider():
            points = _resolve_dialog_points(_render_zone_points_as_strings(entry.get("points") or []))
            resolved_zones.append({
                "name": str(entry.get("name", "")),
                "mode": str(entry.get("mode", "area")),
                "radius_km": float(entry.get("radius_km", 0) or 0),
                "points": points,
            })
        self._current_zones = resolved_zones
        self._render_map()

    def _render_map(self) -> None:
        if self.map_view is None:
            return
        show_repeaters = self.show_repeaters_check is None or self.show_repeaters_check.isChecked()
        show_labels = self.show_repeater_labels_check is None or self.show_repeater_labels_check.isChecked()
        repeaters = self._matched_repeaters if show_repeaters else []
        html = _build_map_html(self._current_zones, self.provider_combo.currentText(), repeaters, show_labels)
        self.map_view.setHtml(html, baseUrl=QUrl("https://cpgen.local/"))

    def _load_repeaters(self) -> None:
        countries = self._countries_provider() if self._countries_provider else []
        if not countries:
            QMessageBox.information(
                self, "Keine Länder",
                "Für die Relais-Suche werden Länder benötigt - bitte zuerst in der "
                "Länder-Positivliste mindestens ein Land aktivieren.",
            )
            return
        self.load_repeaters_btn.setEnabled(False)
        self.load_repeaters_btn.setText("Lade Relais…")
        self._fetch_worker = RepeaterFetchWorker(countries, self)
        self._fetch_worker.fetched.connect(self._on_repeaters_fetched)
        self._fetch_worker.failed.connect(self._on_repeaters_failed)
        self._fetch_worker.start()

    def _on_repeaters_fetched(self, all_repeaters: list) -> None:
        import codeplug as codeplug_module

        seen: set[tuple[str, float, float]] = set()
        matched: list[tuple[str, float, float]] = []
        for zone in self._current_zones:
            if not zone["points"] or not zone["radius_km"]:
                continue
            spec = GeoZoneSpec(name="", mode=zone["mode"], radius_km=zone["radius_km"], points=zone["points"])
            for repeater in codeplug_module._repeaters_in_geo_zone(all_repeaters, spec):
                if repeater.latitude is None or repeater.longitude is None:
                    continue
                key = (repeater.callsign, repeater.latitude, repeater.longitude)
                if key in seen:
                    continue
                seen.add(key)
                matched.append((_repeater_channel_label(repeater), repeater.latitude, repeater.longitude))
        self._matched_repeaters = matched
        self.load_repeaters_btn.setEnabled(True)
        self.load_repeaters_btn.setText(f"🛰️ Relais laden und anzeigen ({len(matched)} gefunden)")
        self._render_map()

    def _on_repeaters_failed(self, message: str) -> None:
        self.load_repeaters_btn.setEnabled(True)
        self.load_repeaters_btn.setText("🛰️ Relais laden und anzeigen")
        QMessageBox.warning(self, "Fehler beim Laden der Relais", message)


class HotspotZoneDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hotspot-Zone")
        self.name_edit = QLineEdit()
        self.callsigns_editor = StringListEditor(add_label="Rufzeichen")

        form = QFormLayout()
        form.addRow("Name:", self.name_edit)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("Rufzeichen (jeweils aktuelle BrandMeister-Hotspots):"))
        layout.addWidget(self.callsigns_editor)
        layout.addWidget(buttons)
        self.resize(400, 400)

    def _on_accept(self) -> None:
        if not self.name_edit.text().strip() or not self.callsigns_editor.values():
            QMessageBox.warning(self, "Fehlt", "Bitte Name und mindestens ein Rufzeichen angeben.")
            return
        self.accept()

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name_edit.text().strip(), "callsigns": self.callsigns_editor.values()}

    def load(self, entry: dict[str, Any]) -> None:
        self.name_edit.setText(str(entry.get("name", "")))
        self.callsigns_editor.set_values([str(c) for c in entry.get("callsigns") or []])


class HotspotZonesEditor(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: list[dict[str, Any]] = []

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["Name", "Rufzeichen"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.doubleClicked.connect(self._edit)

        add_btn = QPushButton("+ Neue Hotspot-Zone")
        edit_btn = QPushButton("Bearbeiten")
        remove_btn = QPushButton("Entfernen")
        add_btn.clicked.connect(self._add)
        edit_btn.clicked.connect(self._edit)
        remove_btn.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        for b in (add_btn, edit_btn, remove_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(_wrapped_label(
            "Ohne Eintrag: automatisch eine \"My Hotspots\"-Zone für das jeweilige Codeplug-Rufzeichen."
        ))
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _refresh_row(self, row: int) -> None:
        entry = self._entries[row]
        self.table.setItem(row, 0, QTableWidgetItem(str(entry.get("name", ""))))
        self.table.setItem(row, 1, QTableWidgetItem(", ".join(entry.get("callsigns") or [])))

    def _add(self) -> None:
        dialog = HotspotZoneDialog(self)
        if dialog.exec() == QDialog.Accepted:
            self._entries.append(dialog.to_dict())
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._refresh_row(row)

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        dialog = HotspotZoneDialog(self)
        dialog.load(self._entries[row])
        if dialog.exec() == QDialog.Accepted:
            self._entries[row] = dialog.to_dict()
            self._refresh_row(row)

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            del self._entries[row]

    def values(self) -> list[dict[str, Any]]:
        return list(self._entries)

    def set_values(self, entries: list[dict[str, Any]]) -> None:
        self._entries = [dict(e) for e in entries]
        self.table.setRowCount(0)
        for row in range(len(self._entries)):
            self.table.insertRow(row)
            self._refresh_row(row)


# --------------------------------------------------------------------------------------
# Manual channels ("manual_channels:" - see manual_channels.py) - a flat global list, no
# per-codeplug override tier (unlike zones/contacts/talkgroups): a manually-defined
# repeater or simplex frequency joins the same country repeater pool every codeplug draws
# from, exactly like one fetched live from BrandMeister/RepeaterBook/repeatermap.de.
# --------------------------------------------------------------------------------------


class ManualChannelDialog(QDialog):
    """One "manual_channels:" entry - every field manual_channels.ManualChannelSpec
    understands. "Simplex" just keeps tx_frequency mirrored to rx_frequency as the latter
    changes (both are still plain independent fields once unchecked) - manual_channels.py
    itself has no separate simplex flag, tx==rx is all "simplex" ever means to it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Manueller Kanal")

        self.callsign_edit = QLineEdit()
        self.callsign_edit.setPlaceholderText("z.B. DB0XX oder DB0XX-S")
        self.country_combo = NoWheelComboBox()
        self.country_combo.setEditable(True)
        self.country_combo.addItems(COUNTRY_SUGGESTIONS)
        self.country_combo.setCurrentText("")

        self.rx_spin = QDoubleSpinBox()
        self.rx_spin.setRange(0, 10000)
        self.rx_spin.setDecimals(4)
        self.rx_spin.setSuffix(" MHz")
        self.tx_spin = QDoubleSpinBox()
        self.tx_spin.setRange(0, 10000)
        self.tx_spin.setDecimals(4)
        self.tx_spin.setSuffix(" MHz")
        self.simplex_check = QCheckBox("Simplex (TX = RX)")
        self.simplex_check.toggled.connect(self._on_simplex_toggled)
        self.rx_spin.valueChanged.connect(self._sync_simplex_tx)

        self.mode_combo = NoWheelComboBox()
        self.mode_combo.addItems(MANUAL_CHANNEL_MODES)
        self.mode_combo.currentTextChanged.connect(self._on_mode_changed)
        self.network_combo = NoWheelComboBox()
        self.network_combo.setEditable(True)
        self.network_combo.addItems(NETWORK_SUGGESTIONS)
        self.network_combo.setCurrentText("")

        self.color_code_spin = QSpinBox()
        self.color_code_spin.setRange(0, 15)
        self.color_code_spin.setSpecialValueText("(keine)")

        self.ctcss_uplink_edit = QLineEdit()
        self.ctcss_uplink_edit.setPlaceholderText("optional, Hz, z.B. 88.5 - leer = kein CTCSS")
        self.ctcss_downlink_edit = QLineEdit()
        self.ctcss_downlink_edit.setPlaceholderText("optional, Hz, z.B. 88.5 - leer = kein CTCSS")

        self.wide_band_combo = NoWheelComboBox()
        self.wide_band_combo.addItems(["12,5 kHz (Standard)", "25 kHz"])

        self.city_edit = QLineEdit()
        self.city_edit.setPlaceholderText("optional")
        self.state_edit = QLineEdit()
        self.state_edit.setPlaceholderText("optional")
        self.latitude_edit = QLineEdit()
        self.latitude_edit.setPlaceholderText("optional, z.B. 49.9500")
        self.longitude_edit = QLineEdit()
        self.longitude_edit.setPlaceholderText("optional, z.B. 11.5750")
        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("optional")

        form = QFormLayout()
        form.addRow("Rufzeichen/Kurzbezeichnung:", self.callsign_edit)
        form.addRow("Land:", self.country_combo)
        form.addRow("RX-Frequenz (Radio empfängt):", self.rx_spin)
        form.addRow(self.simplex_check)
        form.addRow("TX-Frequenz (Radio sendet):", self.tx_spin)
        form.addRow("Modus:", self.mode_combo)
        form.addRow("Netzwerk:", self.network_combo)
        form.addRow("Kanalabstand (nur FM):", self.wide_band_combo)
        form.addRow("Farbcode (nur DMR):", self.color_code_spin)
        form.addRow("CTCSS Uplink (nur FM):", self.ctcss_uplink_edit)
        form.addRow("CTCSS Downlink (nur FM):", self.ctcss_downlink_edit)
        form.addRow("Ort:", self.city_edit)
        form.addRow("Bundesland/Kanton:", self.state_edit)
        form.addRow("Breitengrad:", self.latitude_edit)
        form.addRow("Längengrad:", self.longitude_edit)
        form.addRow("Notizen:", self.notes_edit)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.resize(420, 600)

        self._on_mode_changed(self.mode_combo.currentText())

    def _on_simplex_toggled(self, checked: bool) -> None:
        self.tx_spin.setEnabled(not checked)
        if checked:
            self._sync_simplex_tx()

    def _sync_simplex_tx(self) -> None:
        if self.simplex_check.isChecked():
            self.tx_spin.setValue(self.rx_spin.value())

    def _on_mode_changed(self, mode: str) -> None:
        is_dmr = mode == "DMR"
        self.color_code_spin.setEnabled(is_dmr)
        self.ctcss_uplink_edit.setEnabled(not is_dmr)
        self.ctcss_downlink_edit.setEnabled(not is_dmr)
        self.wide_band_combo.setEnabled(not is_dmr)

    def _on_accept(self) -> None:
        if not self.callsign_edit.text().strip():
            QMessageBox.warning(self, "Fehlt", "Bitte ein Rufzeichen angeben.")
            return
        if not self.country_combo.currentText().strip():
            QMessageBox.warning(self, "Fehlt", "Bitte ein Land angeben.")
            return
        for edit, label in (
            (self.ctcss_uplink_edit, "CTCSS Uplink"),
            (self.ctcss_downlink_edit, "CTCSS Downlink"),
            (self.latitude_edit, "Breitengrad"),
            (self.longitude_edit, "Längengrad"),
        ):
            text = edit.text().strip()
            if text:
                try:
                    float(text)
                except ValueError:
                    QMessageBox.warning(self, "Ungültiger Wert", f"{label}: {text!r} ist keine Zahl.")
                    return
        self.accept()

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "callsign": self.callsign_edit.text().strip(),
            "country": self.country_combo.currentText().strip(),
            "rx_frequency": self.rx_spin.value(),
            "tx_frequency": self.tx_spin.value(),
            "mode": self.mode_combo.currentText(),
        }
        network = self.network_combo.currentText().strip()
        if network:
            data["network"] = network
        if self.mode_combo.currentText() == "DMR" and self.color_code_spin.value() > 0:
            data["color_code"] = self.color_code_spin.value()
        if self.mode_combo.currentText() == "FM":
            uplink = self.ctcss_uplink_edit.text().strip()
            if uplink:
                data["ctcss_uplink"] = float(uplink)
            downlink = self.ctcss_downlink_edit.text().strip()
            if downlink:
                data["ctcss_downlink"] = float(downlink)
            if self.wide_band_combo.currentIndex() == 1:
                data["wide_band"] = True
        city = self.city_edit.text().strip()
        if city:
            data["city"] = city
        state = self.state_edit.text().strip()
        if state:
            data["state"] = state
        latitude = self.latitude_edit.text().strip()
        if latitude:
            data["latitude"] = float(latitude)
        longitude = self.longitude_edit.text().strip()
        if longitude:
            data["longitude"] = float(longitude)
        notes = self.notes_edit.text().strip()
        if notes:
            data["notes"] = notes
        return data

    def load(self, entry: dict[str, Any]) -> None:
        self.callsign_edit.setText(str(entry.get("callsign", "")))
        self.country_combo.setCurrentText(str(entry.get("country", "")))
        rx = entry.get("rx_frequency")
        self.rx_spin.setValue(float(rx) if rx is not None else 0.0)
        tx = entry.get("tx_frequency")
        tx_value = float(tx) if tx is not None else self.rx_spin.value()
        self.simplex_check.setChecked(tx_value == self.rx_spin.value())
        self.tx_spin.setValue(tx_value)
        mode = str(entry.get("mode") or "FM").upper()
        if mode in MANUAL_CHANNEL_MODES:
            self.mode_combo.setCurrentText(mode)
        self.network_combo.setCurrentText(str(entry.get("network", "")))
        color_code = entry.get("color_code")
        self.color_code_spin.setValue(int(color_code) if color_code is not None else 0)
        ctcss_uplink = entry.get("ctcss_uplink")
        self.ctcss_uplink_edit.setText("" if ctcss_uplink is None else str(ctcss_uplink))
        ctcss_downlink = entry.get("ctcss_downlink")
        self.ctcss_downlink_edit.setText("" if ctcss_downlink is None else str(ctcss_downlink))
        self.wide_band_combo.setCurrentIndex(1 if entry.get("wide_band") else 0)
        self.city_edit.setText(str(entry.get("city", "")))
        self.state_edit.setText(str(entry.get("state", "")))
        latitude = entry.get("latitude")
        self.latitude_edit.setText("" if latitude is None else str(latitude))
        longitude = entry.get("longitude")
        self.longitude_edit.setText("" if longitude is None else str(longitude))
        self.notes_edit.setText(str(entry.get("notes", "")))


class ManualChannelsEditor(QWidget):
    """Global "manual_channels:" list - manually-defined repeaters/simplex frequencies with
    no entry in any live source at all, merged into the same country repeater pool every
    codeplug draws from (see manual_channels.py, repeaters.build_country_repeaters())."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: list[dict[str, Any]] = []

        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(["Rufzeichen", "Land", "RX (MHz)", "TX (MHz)", "Modus", "Netzwerk"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.doubleClicked.connect(self._edit)

        add_btn = QPushButton("+ Neuer Kanal")
        edit_btn = QPushButton("Bearbeiten")
        remove_btn = QPushButton("Entfernen")
        add_btn.clicked.connect(self._add)
        edit_btn.clicked.connect(self._edit)
        remove_btn.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        for b in (add_btn, edit_btn, remove_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(_wrapped_label(
            "Kanäle ohne Eintrag bei BrandMeister/repeaterbook.com/repeatermap.de (privates "
            "Relais, Vereins-Simplexfrequenz, noch nicht gelistetes neues Relais, ...) - "
            "werden der globalen Kanalliste jedes Codeplugs hinzugefügt, wie ein live "
            "gefundenes Relais."
        ))
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _refresh_row(self, row: int) -> None:
        entry = self._entries[row]
        self.table.setItem(row, 0, QTableWidgetItem(str(entry.get("callsign", ""))))
        self.table.setItem(row, 1, QTableWidgetItem(str(entry.get("country", ""))))
        self.table.setItem(row, 2, QTableWidgetItem(str(entry.get("rx_frequency", ""))))
        self.table.setItem(row, 3, QTableWidgetItem(str(entry.get("tx_frequency", ""))))
        self.table.setItem(row, 4, QTableWidgetItem(str(entry.get("mode", ""))))
        self.table.setItem(row, 5, QTableWidgetItem(str(entry.get("network", ""))))

    def _add(self) -> None:
        dialog = ManualChannelDialog(self)
        if dialog.exec() == QDialog.Accepted:
            self._entries.append(dialog.to_dict())
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._refresh_row(row)

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        dialog = ManualChannelDialog(self)
        dialog.load(self._entries[row])
        if dialog.exec() == QDialog.Accepted:
            self._entries[row] = dialog.to_dict()
            self._refresh_row(row)

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            del self._entries[row]

    def values(self) -> list[dict[str, Any]]:
        return list(self._entries)

    def set_values(self, entries: list[dict[str, Any]]) -> None:
        self._entries = [dict(e) for e in entries]
        self.table.setRowCount(0)
        for row in range(len(self._entries)):
            self.table.insertRow(row)
            self._refresh_row(row)


# --------------------------------------------------------------------------------------
# Zones block (used both for the global "zones:" and each codeplug's own override)
# --------------------------------------------------------------------------------------


class ZonesEditor(QWidget):
    """One "zones:" block - see Codeplug.generate_zones()/the module docstring in
    codeplug.py for what each field does. `show_geo_zones_map` (default True) is passed
    through to GeoZonesEditor - see its own docstring for why the per-codeplug zones
    override sets this False."""

    def __init__(self, show_geo_zones_map: bool = True, parent=None):
        super().__init__(parent)
        self.countries_editor = MultiColumnStringListEditor(COUNTRY_SUGGESTIONS, "Land")
        self.bands_editor = StringListEditor(BAND_SUGGESTIONS, "Band")
        self.modes_editor = StringListEditor(MODE_SUGGESTIONS, "Modus")
        self.networks_editor = StringListEditor(NETWORK_SUGGESTIONS, "Netzwerk")

        self.split_zones_by_combo = NoWheelComboBox()
        self.split_zones_by_combo.addItems(["(keine)", "mode", "network"])

        self.max_channels_per_zone = OptionalInt(1, 100000)
        self.min_channels_to_split = OptionalInt(0, 100000)

        self.generate_country_zones_check = QCheckBox("Alphabetische Länder-/Präfix-Zonen generieren")
        self.generate_country_zones_check.setChecked(True)
        self.generate_country_zones_check.setToolTip(
            "Aus: die automatischen Länder-/Rufzeichenpräfix-Zonen (\"#\"-Zonen) werden "
            "nicht erzeugt - nur die anderen Zonen (Geo-Zonen, Hotspot-Zonen, lizenzfreie "
            "Zonen, ...) bleiben bestehen. Ein Relais, das dabei in keiner anderen Zone "
            "landet, wird dann gar nicht erst als Kanal erzeugt - kein verschwendeter "
            "Kanalspeicher für nirgends sichtbare Kanäle."
        )

        self.marine_check = QCheckBox("Marine (VHF)")
        self.pmr_check = QCheckBox("PMR446")
        self.freenet_check = QCheckBox("Freenet")
        self.lpd_check = QCheckBox("LPD433")

        self.geo_zones_editor = GeoZonesEditor(
            countries_provider=lambda: self.countries_editor.values(), show_map=show_geo_zones_map
        )
        self.hotspot_zones_editor = HotspotZonesEditor()

        countries_box = QGroupBox(
            "Länder (Positivliste - nur diese werden überhaupt berücksichtigt; darf nicht leer sein, "
            "mindestens ein Land muss aktiv sein)"
        )
        countries_layout = QVBoxLayout(countries_box)
        countries_layout.addWidget(self.countries_editor)

        filter_box = QGroupBox("Filter - nur Relais einschließen, die hierauf passen (leer = alle)")
        filter_form = QFormLayout(filter_box)
        filter_form.addRow("Bänder:", self.bands_editor)
        filter_form.addRow("Modi:", self.modes_editor)
        filter_form.addRow("Netzwerke:", self.networks_editor)

        split_box = QGroupBox("Aufteilung der Zonen")
        split_form = QFormLayout(split_box)
        split_form.addRow(self.generate_country_zones_check)
        split_form.addRow("Zonen zusätzlich aufteilen nach:", self.split_zones_by_combo)
        split_form.addRow("Max. Kanäle je Zone:", self.max_channels_per_zone)
        split_form.addRow("Min. Kanäle, ab denen aufgeteilt wird:", self.min_channels_to_split)

        license_free_box = QGroupBox("Lizenzfreie Zonen (Listen-only)")
        license_free_layout = QHBoxLayout(license_free_box)
        for cb in (self.marine_check, self.pmr_check, self.freenet_check, self.lpd_check):
            license_free_layout.addWidget(cb)
        license_free_layout.addStretch(1)

        geo_zones_box = QGroupBox("Geo-Zonen")
        geo_zones_layout = QVBoxLayout(geo_zones_box)
        geo_zones_layout.addWidget(self.geo_zones_editor)

        hotspot_zones_box = QGroupBox("Hotspot-Zonen")
        hotspot_zones_layout = QVBoxLayout(hotspot_zones_box)
        hotspot_zones_layout.addWidget(self.hotspot_zones_editor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(countries_box)
        layout.addWidget(filter_box)
        layout.addWidget(split_box)
        layout.addWidget(license_free_box)
        layout.addWidget(geo_zones_box)
        layout.addWidget(hotspot_zones_box)

    def values(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if self.countries_editor.values():
            result["countries"] = self.countries_editor.values()
        if self.bands_editor.values():
            result["bands"] = self.bands_editor.values()
        if self.modes_editor.values():
            result["modes"] = self.modes_editor.values()
        if self.networks_editor.values():
            result["networks"] = self.networks_editor.values()
        if self.split_zones_by_combo.currentText() != "(keine)":
            result["split_zones_by"] = self.split_zones_by_combo.currentText()
        if not self.generate_country_zones_check.isChecked():
            result["generate_country_zones"] = False
        if self.max_channels_per_zone.value() is not None:
            result["max_channels_per_zone"] = self.max_channels_per_zone.value()
        if self.min_channels_to_split.value() is not None:
            result["min_channels_to_split"] = self.min_channels_to_split.value()
        if self.marine_check.isChecked():
            result["marine"] = True
        if self.pmr_check.isChecked():
            result["pmr"] = True
        if self.freenet_check.isChecked():
            result["freenet"] = True
        if self.lpd_check.isChecked():
            result["lpd"] = True
        if self.geo_zones_editor.values():
            result["geo_zones"] = self.geo_zones_editor.values()
        if self.hotspot_zones_editor.values():
            result["hotspot_zones"] = self.hotspot_zones_editor.values()
        return result

    def set_values(self, data: dict[str, Any]) -> None:
        self.countries_editor.set_values(data.get("countries") or [])
        self.bands_editor.set_values(data.get("bands") or [])
        self.modes_editor.set_values(data.get("modes") or [])
        self.networks_editor.set_values(data.get("networks") or [])
        split_by = data.get("split_zones_by")
        self.split_zones_by_combo.setCurrentText(split_by if split_by in ("mode", "network") else "(keine)")
        self.generate_country_zones_check.setChecked(bool(data.get("generate_country_zones", True)))
        self.max_channels_per_zone.set_value(data.get("max_channels_per_zone"))
        self.min_channels_to_split.set_value(data.get("min_channels_to_split"))
        self.marine_check.setChecked(bool(data.get("marine", False)))
        self.pmr_check.setChecked(bool(data.get("pmr", False)))
        self.freenet_check.setChecked(bool(data.get("freenet", False)))
        self.lpd_check.setChecked(bool(data.get("lpd", False)))
        self.geo_zones_editor.set_values(data.get("geo_zones") or [])
        self.hotspot_zones_editor.set_values(data.get("hotspot_zones") or [])


class OverridableSection(QWidget):
    """Wraps a widget (ZonesEditor/ContactsEditor/TalkgroupsEditor) behind a checkbox: only
    included in the saved codeplug entry (as an override of the matching global block) when
    checked - matching config.py's own "present -> replaces/deep-merges onto the global
    default, absent -> inherits it" behavior for a codeplug's own "zones:"/"contacts:"/
    "talkgroups:". The inner widget also collapses (hidden, not just disabled) while
    unchecked, so a codeplug tab with several unused overrides doesn't carry their full
    expanded height for nothing - it only takes real space once actually turned on."""

    def __init__(self, label: str, inner: QWidget, parent=None):
        super().__init__(parent)
        self.inner = inner
        self.checkbox = QCheckBox(label)
        self.checkbox.toggled.connect(self._on_toggled)
        inner.setEnabled(False)
        inner.setVisible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.checkbox)
        layout.addWidget(inner)

    def _on_toggled(self, checked: bool) -> None:
        self.inner.setEnabled(checked)
        self.inner.setVisible(checked)

    def enabled(self) -> bool:
        return self.checkbox.isChecked()

    def set_enabled(self, value: bool) -> None:
        self.checkbox.setChecked(value)
        self.inner.setEnabled(value)
        self.inner.setVisible(value)


class AnytoneBackendSettingsEditor(QWidget):
    """The AnyTone-specific backend fields (AnytoneConfig, minus model/callsign/device_id,
    which are handled elsewhere) - used both as the shared "Geraete-Standardwerte" defaults
    and, wrapped in an OverridableSection, as a codeplug's own override of them."""

    # AnyTone's own "Digipeater Path" CSV field takes this literally, with no separator
    # between hops (verified against anytone.py's build_channels(), which writes
    # config.aprs_digipeater_path straight into that column). Three conventional values:
    # "WIDE1-1WIDE2-1" (two-stage digipeating: local fill-in digi first, then regional),
    # "WIDE1-1" (local fill-in digi only), "WIDE2-1" (regional digi directly, skipping the
    # local hop) - AnytoneConfig's own default is the first.
    DIGIPEATER_PATH_OPTIONS = ["WIDE1-1WIDE2-1", "WIDE1-1", "WIDE2-1"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.default_contact_id_edit = QLineEdit()
        self.aprs_digipeater_path_combo = NoWheelComboBox()
        self.aprs_digipeater_path_combo.addItems(self.DIGIPEATER_PATH_OPTIONS)
        self.aprs_digipeater_path_combo.setToolTip(
            "WIDE1-1WIDE2-1: zweistufiges Digipeating vom lokalen zum regionalen Digipeater.\n"
            "WIDE1-1: nutzt nur den lokalen Fill-In-Digipeater.\n"
            "WIDE2-1: nutzt direkt den regionalen Digipeater, überspringt den lokalen."
        )
        self.aprs_comment_edit = QLineEdit()

        form = QFormLayout(self)
        form.addRow("Default-DMR-Kontakt-ID:", self.default_contact_id_edit)
        form.addRow("APRS-Digipeater-Pfad:", self.aprs_digipeater_path_combo)
        form.addRow("APRS-Kommentar:", self.aprs_comment_edit)

    def values(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if self.default_contact_id_edit.text().strip():
            result["default_contact_id"] = self.default_contact_id_edit.text().strip()
        if self.aprs_digipeater_path_combo.currentText().strip():
            result["aprs_digipeater_path"] = self.aprs_digipeater_path_combo.currentText().strip()
        if self.aprs_comment_edit.text().strip():
            result["aprs_comment"] = self.aprs_comment_edit.text().strip()
        return result

    def set_values(self, data: dict[str, Any]) -> None:
        self.default_contact_id_edit.setText(str(data.get("default_contact_id", "")))
        path = str(data.get("aprs_digipeater_path", "") or "")
        if path and self.aprs_digipeater_path_combo.findText(path) < 0:
            # An older/custom value not among the two conventional options - keep it
            # selectable rather than silently replacing it with one of the presets.
            self.aprs_digipeater_path_combo.addItem(path)
        if path:
            self.aprs_digipeater_path_combo.setCurrentText(path)
        else:
            self.aprs_digipeater_path_combo.setCurrentIndex(0)
        self.aprs_comment_edit.setText(str(data.get("aprs_comment", "")))


class OpenGD77BackendSettingsEditor(QWidget):
    """The OpenGD77-specific backend field (OpenGD77Config.include_gps_columns) - used both
    as the shared "Geraete-Standardwerte" default and, wrapped in an OverridableSection, as
    a codeplug's own override of it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.include_gps_columns_check = QCheckBox("APRS/Latitude/Longitude-Spalten in Channels.csv aufnehmen")
        layout = QVBoxLayout(self)
        layout.addWidget(self.include_gps_columns_check)

    def values(self) -> dict[str, Any]:
        return {"include_gps_columns": True} if self.include_gps_columns_check.isChecked() else {}

    def set_values(self, data: dict[str, Any]) -> None:
        self.include_gps_columns_check.setChecked(bool(data.get("include_gps_columns", False)))


# --------------------------------------------------------------------------------------
# One codeplug entry
# --------------------------------------------------------------------------------------


def _resolve_codeplug_for_map(full_config: dict[str, Any], match: int | str):
    """Resolve one "codeplugs:" entry from `full_config` (a whole collect()'d/loaded
    config dict) into (cpgen_config, model, codeplug, label), ready for
    CodeplugChannelsWorker - reusing config.CpgenConfig.codeplugs()'s own global/override
    merge (zones, manufacturer settings, ...) rather than redoing it here. `match` is
    either an int index into that list (the live codeplug editor's own preview, which
    always matches by this tab's own position) or a "<callsign>-<device_id>" name string
    (the generated-codeplug viewer, matching by name since generation could have
    reordered/added/removed entries between when a codeplug was generated and when its
    viewer tab is opened). Raises ValueError with a user-facing German message on
    anything that stops model/codeplug resolution (unknown manufacturer, unresolvable
    model/callsign/device_id) - the caller shows it directly, not a traceback."""
    import config as config_module
    import cpgen as cpgen_module

    cpgen_config = config_module.CpgenConfig.from_dict(full_config)
    entries = cpgen_config.codeplugs()
    if isinstance(match, int):
        if not (0 <= match < len(entries)):
            raise ValueError("Dieses Codeplug wurde nicht gefunden (Liste hat sich evtl. geändert).")
        _output, backend_config, codeplug = entries[match]
    else:
        found = next((entry for entry in entries if entry[2].name == match), None)
        if found is None:
            raise ValueError(f"Codeplug {match!r} in der aktuellen Konfiguration nicht gefunden.")
        _output, backend_config, codeplug = found
    label = f"{codeplug.callsign or '?'}-{codeplug.device_id or '?'}"
    if backend_config is None:
        raise ValueError(f"[{label}] unbekannter Hersteller {codeplug.manufacturer!r}.")
    try:
        model = backend_config.resolved_model()
        backend_config.resolved_callsign()
        backend_config.resolved_device_id()
    except cpgen_module.BUILDER_ERRORS as exc:
        raise ValueError(f"[{label}] {exc}") from exc
    return cpgen_config, model, codeplug, label


def _geo_zones_to_map_payload(geo_zones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert an already-resolved "geo_zones" list (place names turned into [lat, lon]
    pairs, e.g. by cpgen._resolve_geo_zones()) into the zone-payload shape _build_map_html()
    expects - shared by CodeplugChannelsWorker (which gets its geo_zones resolved as a side
    effect of the full channel build) and GeoZoneShapesWorker (which resolves only this,
    nothing else, for a fast just-the-outline preview)."""
    return [
        {
            "name": str(entry.get("name", "")),
            "mode": str(entry.get("mode", "area")),
            "radius_km": float(entry.get("radius_km", 0) or 0),
            "points": [tuple(point) for point in (entry.get("points") or [])],
        }
        for entry in geo_zones
    ]


class GeoZoneShapesWorker(QThread):
    """Resolves just a codeplug's own effective geo-zones' place-name points to real
    coordinates (cpgen._resolve_geo_zones() - cached geocoding, same client/cache as
    everywhere else in this file) on a background thread, without fetching any country's
    repeaters or calling generate_zones() (see CodeplugChannelsWorker for that - much
    slower, and only ever started on explicit request). Lets CodeplugChannelsMapPanel zoom
    to the geo-zones' own outline as soon as it's shown, before any channel has been
    computed - a geocode lookup is only a live HTTP call the first time a given place name
    is seen, but even a cache hit is still worth keeping off the GUI thread here."""

    finished_build = Signal(list)  # geo-zone shapes, see _geo_zones_to_map_payload()
    failed = Signal(str)

    def __init__(self, cpgen_config, codeplug, label: str, parent=None):
        super().__init__(parent)
        self.cpgen_config = cpgen_config
        self.codeplug = codeplug
        self.label = label

    def run(self) -> None:
        try:
            import cpgen as cpgen_module
            import geoapi_world

            geoapi_world_client = geoapi_world.GeoApiWorld(self.cpgen_config.geoapi_world_config())
            resolved = cpgen_module._resolve_geo_zones(
                self.codeplug.zone_filters.get("geo_zones") or [], geoapi_world_client, self.label
            )
            self.finished_build.emit(_geo_zones_to_map_payload(resolved))
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self.failed.emit(str(exc))


class CodeplugChannelsWorker(QThread):
    """Runs cpgen.build_codeplug_channels() on a background thread for one already-resolved
    (cpgen_config, model, codeplug) triple (live BrandMeister/RepeaterBook/repeatermap.de/geocoding calls,
    same as a real generation run), then emits the resulting channels as (channel name,
    lat, lon) tuples - shared by the codeplug editor's own live "what would actually
    generate" preview and the generated-codeplug viewer's map tab, so both agree exactly
    with what cpgen.main() itself would produce rather than a second, possibly-diverging
    implementation."""

    # (all channels [(name, lat, lon)], geo-zone shapes, names of channels that belong to
    # a geo-zone specifically - see codeplug.GEO_ZONE_NAME_MARKER - as opposed to a
    # country/prefix or hotspot zone; powers the "Nur in Geo-Zonen" channel filter)
    finished_build = Signal(list, list, list)
    failed = Signal(str)

    def __init__(self, cpgen_config, model, codeplug, label: str, parent=None):
        super().__init__(parent)
        self.cpgen_config = cpgen_config
        self.model = model
        self.codeplug = codeplug
        self.label = label

    def run(self) -> None:
        try:
            import codeplug as codeplug_module
            import cpgen as cpgen_module
            import geoapi_world

            geoapi_world_client = geoapi_world.GeoApiWorld(self.cpgen_config.geoapi_world_config())
            ov_channels = cpgen_module._load_ov_channels(geoapi_world_client, "ovfrequenzen")
            total_repeaters = cpgen_module.build_codeplug_channels(
                self.codeplug, self.model, self.cpgen_config.repeaterbook_config(),
                self.cpgen_config.brandmeister_config(), self.cpgen_config.repeatermap_config(),
                self.cpgen_config.manual_channels_config(),
                geoapi_world_client, ov_channels, self.label,
            )
            if total_repeaters is None:
                self.failed.emit(f"[{self.label}] Kanal-Generierung fehlgeschlagen (siehe Konsole/Terminal-Log).")
                return
            result = [
                (channel.name, channel.repeater.latitude, channel.repeater.longitude)
                for channel in self.codeplug.channels
                if channel.repeater.latitude is not None and channel.repeater.longitude is not None
            ]
            geo_zone_channel_names = [
                channel.name
                for zone in self.codeplug.zones
                if zone.name.startswith(codeplug_module.GEO_ZONE_NAME_MARKER)
                for channel in zone.channels
            ]
            # codeplug.zone_filters["geo_zones"] was resolved in place by
            # build_codeplug_channels() (place names -> [lat, lon] pairs, see cpgen.py's
            # _resolve_geo_zones()) - the effective geo-zones for THIS codeplug specifically
            # (its own override if it has one, otherwise the global ones, already merged by
            # config.CpgenConfig.codeplugs() before this worker ever ran), ready to draw
            # straight onto the map without geocoding a second time.
            zones = _geo_zones_to_map_payload(self.codeplug.zone_filters.get("geo_zones") or [])
            self.finished_build.emit(result, zones, geo_zone_channel_names)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self.failed.emit(str(exc))


class CodeplugChannelsMapPanel(QWidget):
    """Map of exactly which channels one "codeplugs:" entry would actually generate, plus
    its effective geo-zones' shapes - reuses cpgen.build_codeplug_channels() (the same
    repeater fetch + codeplug.generate_zones() call cpgen.main() itself makes) via
    CodeplugChannelsWorker on a background thread, so it never reimplements the
    country-dropping/filter/device-capacity logic and always agrees with what the real
    generator would produce. "Effective" here means config.CpgenConfig.codeplugs()'s own
    already-merged zone_filters - this codeplug's own zones override if it has one enabled,
    the global "Zonen (global)" tab's otherwise - so this panel (and its "in separatem
    Fenster öffnen" button) stays fully usable and shows the right content regardless of
    whether a zones override is active, unlike GeoZonesEditor's own map button (which lives
    inside the override's OverridableSection and is disabled along with the rest of it when
    the override is off). Configured after construction (via configure()) rather than in
    __init__, since the codeplug editor's own instance needs its own tab index - not known
    until CodeplugsEditor actually adds the tab. As soon as this panel is actually shown
    (showEvent(), not merely constructed - most codeplug tabs are never the active one),
    it resolves just the geo-zones' own shapes (GeoZoneShapesWorker - fast, no repeater
    fetch) and zooms to them, before any channel has been computed; the channel filter
    combo starts on "Keine" until the (slower, explicit) "Kanäle berechnen" build runs."""

    CHANNEL_FILTER_NONE = "Keine"
    CHANNEL_FILTER_GEO_ZONES = "Nur in Geo-Zonen"
    CHANNEL_FILTER_ALL = "Alle"

    def __init__(self, show_open_window_button: bool = True, parent=None):
        super().__init__(parent)
        self._config_provider = None
        self._match_provider = None
        self._channels: list[tuple[str, float, float]] = []
        self._geo_zone_channel_names: set[str] = set()
        self._zones: list[dict[str, Any]] = []
        self._worker: CodeplugChannelsWorker | None = None
        self._shapes_worker: GeoZoneShapesWorker | None = None
        self._window: QDialog | None = None
        self._shapes_resolved_once = False

        top = QHBoxLayout()
        top.addWidget(QLabel("Karte:"))
        self.provider_combo = NoWheelComboBox()
        self.provider_combo.addItems(list(TILE_PROVIDERS))
        self.provider_combo.currentTextChanged.connect(self._render_map)
        top.addWidget(self.provider_combo)
        self.build_btn = QPushButton("🛰️ Kanäle berechnen")
        self.build_btn.setToolTip(
            "Berechnet live, welche Kanäle mit den aktuellen Filtern (Länder/Bänder/Modi/"
            "Netzwerke, Geräte-Kapazitätsgrenzen, wirksame Geo-Zonen) tatsächlich generiert "
            "würden - danach über die Auswahl rechts daneben anzeigbar."
        )
        self.build_btn.clicked.connect(self._build)
        top.addWidget(self.build_btn)
        top.addWidget(QLabel("Kanäle anzeigen:"))
        self.channel_filter_combo = NoWheelComboBox()
        self.channel_filter_combo.addItems(
            [self.CHANNEL_FILTER_NONE, self.CHANNEL_FILTER_GEO_ZONES, self.CHANNEL_FILTER_ALL]
        )
        self.channel_filter_combo.setToolTip(
            "\"Keine\": nur die Geo-Zonen-Umrisse. \"Nur in Geo-Zonen\": zusätzlich die "
            "Kanäle, deren Relais tatsächlich in einer Geo-Zone landen. \"Alle\": jeder "
            "generierte Kanal, auch weit außerhalb jeder Geo-Zone (z.B. andere Länder) - "
            "verändert nur die Anzeige, kein erneutes Berechnen nötig."
        )
        self.channel_filter_combo.currentTextChanged.connect(self._render_map)
        top.addWidget(self.channel_filter_combo)
        self.show_labels_check = QCheckBox("Kanalnamen anzeigen")
        self.show_labels_check.setChecked(True)
        self.show_labels_check.toggled.connect(self._render_map)
        top.addWidget(self.show_labels_check)
        if show_open_window_button:
            open_window_btn = QPushButton("🗺️ In separatem Fenster öffnen")
            open_window_btn.setToolTip(
                "Öffnet dieselbe Karte größer in einem eigenen Fenster - unabhängig davon, "
                "ob eine eigene Zonen-Überschreibung für dieses Codeplug aktiv ist."
            )
            open_window_btn.clicked.connect(self._open_in_window)
            top.addWidget(open_window_btn)
        top.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        if QWebEngineView is not None:
            self.map_view = QWebEngineView()
            self.map_view.setMinimumHeight(350)
            layout.addWidget(self.map_view)
        else:
            self.map_view = None
            layout.addWidget(_wrapped_label(
                "Kartenvorschau nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            ))

    def configure(self, config_provider, match_provider) -> None:
        """`config_provider` returns the full config dict to resolve against; `match_provider`
        returns the int index or "<callsign>-<device_id>" name to look up within it (see
        _resolve_codeplug_for_map()) - both callables rather than fixed values, since a tab's
        own index can shift as codeplugs are added/removed and must be re-read on every click."""
        self._config_provider = config_provider
        self._match_provider = match_provider

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._shapes_resolved_once:
            self._shapes_resolved_once = True
            self._resolve_shapes_only()

    def _resolve_shapes_only(self) -> None:
        if self.map_view is None or self._config_provider is None or self._match_provider is None:
            return
        try:
            cpgen_config, _model, codeplug, _label = _resolve_codeplug_for_map(
                self._config_provider(), self._match_provider()
            )
        except ValueError:
            return  # not resolvable yet (e.g. a brand-new, still-empty codeplug tab) - fine, stay on the fallback view
        label = f"{codeplug.callsign or '?'}-{codeplug.device_id or '?'}"
        self._shapes_worker = GeoZoneShapesWorker(cpgen_config, codeplug, label, self)
        self._shapes_worker.finished_build.connect(self._on_shapes_built)
        self._shapes_worker.start()

    def _on_shapes_built(self, zones: list) -> None:
        if not self._zones:  # a full _build() may already have produced richer data by now - don't clobber it
            self._zones = zones
            self._render_map()

    def _build(self) -> None:
        if self._config_provider is None or self._match_provider is None:
            return
        try:
            cpgen_config, model, codeplug, label = _resolve_codeplug_for_map(
                self._config_provider(), self._match_provider()
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Kanäle können nicht berechnet werden", str(exc))
            return
        self.build_btn.setEnabled(False)
        self.build_btn.setText("Berechne…")
        self._worker = CodeplugChannelsWorker(cpgen_config, model, codeplug, label, self)
        self._worker.finished_build.connect(self._on_built)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_built(self, channels: list, zones: list, geo_zone_channel_names: list) -> None:
        self._channels = channels
        self._geo_zone_channel_names = set(geo_zone_channel_names)
        self._zones = zones
        self.build_btn.setEnabled(True)
        self.build_btn.setText(f"🛰️ Kanäle berechnen ({len(channels)} gefunden)")
        if self.channel_filter_combo.currentText() == self.CHANNEL_FILTER_NONE:
            self.channel_filter_combo.setCurrentText(self.CHANNEL_FILTER_GEO_ZONES)
        else:
            self._render_map()

    def _on_failed(self, message: str) -> None:
        self.build_btn.setEnabled(True)
        self.build_btn.setText("🛰️ Kanäle berechnen")
        QMessageBox.warning(self, "Fehler bei der Kanal-Berechnung", message)

    def _visible_channels(self) -> list[tuple[str, float, float]]:
        selection = self.channel_filter_combo.currentText()
        if selection == self.CHANNEL_FILTER_ALL:
            return self._channels
        if selection == self.CHANNEL_FILTER_GEO_ZONES:
            return [channel for channel in self._channels if channel[0] in self._geo_zone_channel_names]
        return []

    def known_callsigns(self) -> list[str]:
        """Every repeater callsign among the last-computed full channel list (the callsign
        prefix of a channel name, e.g. "DB0BT" from "DB0BT-70DMR" - see
        anytone.channel_name()'s own naming scheme), regardless of the current "Kanäle
        anzeigen" filter selection. Empty until "🛰️ Kanäle berechnen" has actually run
        once - used by AprsTalkgroupsEditor's own repeater picker to offer only real,
        currently-relevant callsigns instead of free text."""
        return sorted({name.split("-", 1)[0] for name, _lat, _lon in self._channels if name})

    def ensure_built(self) -> list[str]:
        """known_callsigns(), running "🛰️ Kanäle berechnen" first (blocking - via a nested
        QEventLoop, so the UI stays responsive/repainting - not a plain function call, since
        the actual computation runs on CodeplugChannelsWorker's own background thread) if it
        hasn't been run yet. Used by AprsTalkgroupsEditor's own repeater picker so the user
        is never told to go click a button elsewhere first - it's simply computed on demand,
        right when a choice list needs it. A no-op (besides the immediate return) once
        _channels is already populated, so re-opening the picker doesn't re-fetch every time."""
        if self._channels:
            return self.known_callsigns()
        if self._config_provider is None or self._match_provider is None:
            return []
        try:
            cpgen_config, model, codeplug, label = _resolve_codeplug_for_map(
                self._config_provider(), self._match_provider()
            )
        except ValueError:
            return []
        self.build_btn.setEnabled(False)
        self.build_btn.setText("Berechne…")
        worker = CodeplugChannelsWorker(cpgen_config, model, codeplug, label, self)
        self._worker = worker
        loop = QEventLoop()
        worker.finished_build.connect(self._on_built)
        worker.failed.connect(self._on_failed)
        worker.finished_build.connect(lambda *_args: loop.quit())
        worker.failed.connect(lambda *_args: loop.quit())
        worker.start()
        loop.exec()
        return self.known_callsigns()

    def _render_map(self) -> None:
        if self.map_view is None:
            return
        html = _build_map_html(
            self._zones, self.provider_combo.currentText(), self._visible_channels(),
            self.show_labels_check.isChecked(), fit_to_zones_only=True,
        )
        self.map_view.setHtml(html, baseUrl=QUrl("https://cpgen.local/"))

    def seed(self, channels: list[tuple[str, float, float]], geo_zone_channel_names: set[str], zones: list[dict[str, Any]], channel_filter: str) -> None:
        """Pre-fill already-computed data (from another panel's own last successful build)
        and draw it immediately, without a redundant live re-fetch - used when opening the
        "in separatem Fenster" popup right after this panel already has fresh results."""
        self._channels = channels
        self._geo_zone_channel_names = geo_zone_channel_names
        self._zones = zones
        self._shapes_resolved_once = True  # seeded already - showEvent()'s own fetch would be redundant
        self.channel_filter_combo.setCurrentText(channel_filter)
        self.build_btn.setText(f"🛰️ Kanäle berechnen ({len(channels)} gefunden)")
        self._render_map()

    def _open_in_window(self) -> None:
        if self._window is None:
            self._window = QDialog(self)
            self._window.setWindowTitle("Codeplug-Kanäle - Kartenübersicht")
            self._window.setWindowFlags(
                self._window.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint
            )
            self._window.resize(1200, 850)
            panel = CodeplugChannelsMapPanel(show_open_window_button=False)
            panel.configure(self._config_provider, self._match_provider)
            if self._channels or self._zones:
                panel.seed(self._channels, self._geo_zone_channel_names, self._zones, self.channel_filter_combo.currentText())
            layout = QVBoxLayout(self._window)
            layout.addWidget(panel)
        self._window.show()
        self._window.raise_()
        self._window.activateWindow()


class AprsSymbolPickerDialog(QDialog):
    """Lets the user pick an APRS symbol visually instead of needing to already know its
    two-character table+code by heart - a searchable icon grid of all 188 entries (94
    primary "/" + 94 alternate "\\", see APRS_PRIMARY_SYMBOLS/APRS_ALTERNATE_SYMBOLS).
    Only the icon is shown (QListView.IconMode, no item text) - each entry's description
    (searched against even though not displayed) is a tooltip instead, so the grid stays
    dense rather than turning into a single narrow text column. Flow/wrap/Adjust reflows
    the grid live as the dialog is resized, fitting as many columns as the current width
    allows, the same pattern MultiColumnStringListEditor already uses for the (text-only)
    countries list. Construct with the currently configured table/code to pre-select it;
    after exec() == Accepted, selected_table_and_code() returns (table_char, code_char)."""

    def __init__(self, current_table: str = "", current_code: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("APRS-Symbol auswählen")
        self.resize(640, 640)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint)

        self._entries: list[tuple[str, str, str]] = (
            [("/", code, desc) for code, desc in APRS_PRIMARY_SYMBOLS.items()]
            + [("\\", code, desc) for code, desc in APRS_ALTERNATE_SYMBOLS.items()]
        )

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Suchen (z.B. \"Repeater\", \"Auto\", \"/>\")…")
        self.search_edit.textChanged.connect(self._refresh_list)

        self.list_widget = QListWidget()
        self.list_widget.setViewMode(QListView.IconMode)
        self.list_widget.setFlow(QListView.LeftToRight)
        self.list_widget.setWrapping(True)
        self.list_widget.setResizeMode(QListView.Adjust)
        self.list_widget.setMovement(QListView.Static)
        self.list_widget.setUniformItemSizes(True)
        self.list_widget.setIconSize(QSize(40, 40))
        self.list_widget.setGridSize(QSize(56, 56))
        self.list_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list_widget.itemDoubleClicked.connect(self._accept_if_valid)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept_if_valid)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.search_edit)
        layout.addWidget(self.list_widget)
        layout.addWidget(buttons)

        self._refresh_list()
        self._select(current_table, current_code)
        self.search_edit.setFocus()

    def _search_key_for(self, table: str, code: str, description: str) -> str:
        return f"{table}{code}   {description}".lower()

    def _refresh_list(self) -> None:
        previously_selected = self._selected_entry()
        query = self.search_edit.text().strip().lower()
        self.list_widget.clear()
        for table, code, description in self._entries:
            if query and query not in self._search_key_for(table, code, description):
                continue
            item = QListWidgetItem()
            item.setToolTip(f"{table}{code}  —  {description}")
            item.setData(Qt.UserRole, (table, code))
            pixmap = aprs_symbol_pixmap(table, code, size=40)
            if pixmap is not None:
                item.setIcon(QIcon(pixmap))
            self.list_widget.addItem(item)
        if previously_selected:
            self._select(*previously_selected)

    def _select(self, table: str, code: str) -> None:
        if not table or not code:
            return
        for row in range(self.list_widget.count()):
            item = self.list_widget.item(row)
            if item.data(Qt.UserRole) == (table, code):
                self.list_widget.setCurrentItem(item)
                self.list_widget.scrollToItem(item)
                return

    def _selected_entry(self) -> tuple[str, str] | None:
        item = self.list_widget.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _accept_if_valid(self) -> None:
        if self._selected_entry() is not None:
            self.accept()

    def selected_table_and_code(self) -> tuple[str, str] | None:
        return self._selected_entry()


class CodeplugWidget(QScrollArea):
    """Full form for one "codeplugs:" list entry."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        body = QWidget()
        self.setWidget(body)

        # Read by _refresh_models() (also called from set_expert_mode() itself) - must
        # exist before _refresh_models() first runs at the end of __init__.
        self._expert_mode = True

        self.callsign_edit = QLineEdit()
        self.device_id_edit = QLineEdit()
        self.output_edit = QLineEdit()
        self.manufacturer_combo = NoWheelComboBox()
        self.manufacturer_combo.addItems(MANUFACTURERS)
        self.model_combo = NoWheelComboBox()
        self.manufacturer_combo.currentTextChanged.connect(self._refresh_models)

        self.aprs_ssid_edit = NoWheelComboBox()
        self.aprs_ssid_edit.setEditable(True)
        for value, label in APRS_SSID_OPTIONS:
            self.aprs_ssid_edit.addItem(label, value)
        self.aprs_ssid_edit.setCurrentText("")
        self.aprs_symbol_table_edit = QLineEdit()
        self.aprs_symbol_table_edit.setReadOnly(True)
        self.aprs_symbol_code_edit = QLineEdit()
        self.aprs_symbol_code_edit.setReadOnly(True)
        # Combines what used to be a separate "pick" button and preview icon into one -
        # the button's own icon IS the live preview (updated in
        # _update_aprs_symbol_preview()), so there's exactly one thing to click and one
        # thing to look at instead of two.
        self.aprs_symbol_pick_btn = QPushButton("APRS\nSymbol\nauswählen")
        self.aprs_symbol_pick_btn.setIconSize(QSize(32, 32))
        self.aprs_symbol_pick_btn.setToolTip(
            "Öffnet eine durchsuchbare Liste aller 188 APRS-Symbole (94 in der Standard- "
            "und 94 in der Alternativ-Tabelle) und übernimmt Tabelle und Code der Auswahl."
        )
        self.aprs_symbol_pick_btn.clicked.connect(self._pick_aprs_symbol)
        self.aprs_talkgroups_override = OverridableSection(
            "Eigene APRS-Talkgroups (statt der globalen)", AprsTalkgroupsEditor()
        )
        # self.channels_map_panel doesn't exist yet at this point in __init__ - fine, the
        # lambda only actually looks it up once "+ Hinzufügen" is clicked, by which time
        # __init__ has long since finished.
        self.aprs_talkgroups_override.inner.configure(lambda: self.channels_map_panel.ensure_built())
        self.dmr_id_edit = QLineEdit()
        self.dmr_id_edit.setPlaceholderText("leer = bei RadioID registrierte ID des Rufzeichens automatisch abfragen")

        # Anytone-/OpenGD77-specific backend settings - each behind its own checkbox, same
        # "unchecked -> inherit the shared default" pattern as zones_override/
        # contacts_override/talkgroups_override below, instead of the old per-field "blank
        # text means inherit" convention (which couldn't tell "inherit" apart from "override
        # to an explicit empty string", and wasn't obviously an override at a glance).
        self.anytone_override = OverridableSection(
            "Eigene AnyTone-Einstellungen (statt der globalen)", AnytoneBackendSettingsEditor()
        )
        self.opengd77_override = OverridableSection(
            "Eigene OpenGD77-Einstellungen (statt der globalen)", OpenGD77BackendSettingsEditor()
        )

        identity_form = QFormLayout()
        identity_form.addRow("Rufzeichen:", self.callsign_edit)
        identity_form.addRow("Geräte-ID:", self.device_id_edit)
        identity_form.addRow("Hersteller:", self.manufacturer_combo)
        identity_form.addRow("Modell:", self.model_combo)
        identity_form.addRow("Ausgabedatei (optional):", self.output_edit)
        identity_form.addRow("DMR-ID (optional):", self.dmr_id_edit)
        self.aprs_ssid_edit.setToolTip(
            "Gilt nur für analoges APRS (2m, 144.800 MHz). Die SSID für digitales APRS "
            "über DMR/BrandMeister kommt nicht von hier, sondern aus der DMR-ID selbst."
        )
        identity_form.addRow("Analog-APRS-SSID:", self.aprs_ssid_edit)

        # Symboltabelle/-code fields on the left, the pick button (icon = live preview) on
        # the right, spanning both fields' combined height - inserted as one full-width
        # QFormLayout row (addRow(QLayout) - no separate row label of its own) rather than
        # two ordinary label/field rows, since QFormLayout has no native way to make a
        # widget span more than one of its own rows.
        symbol_fields = QFormLayout()
        symbol_fields.addRow("APRS-Symboltabelle:", self.aprs_symbol_table_edit)
        symbol_fields.addRow("APRS-Symbolcode:", self.aprs_symbol_code_edit)
        symbol_row = QHBoxLayout()
        symbol_row.addLayout(symbol_fields)
        self.aprs_symbol_pick_btn.setMinimumHeight(48)
        symbol_row.addWidget(self.aprs_symbol_pick_btn)
        symbol_row.addStretch(1)
        identity_form.addRow(symbol_row)

        self.zones_override = OverridableSection(
            "Eigene Zonen-Einstellung (statt der globalen)", ZonesEditor(show_geo_zones_map=False)
        )
        self.contacts_override = OverridableSection("Eigene Kontaktliste (statt der globalen)", ContactsEditor())
        self.talkgroups_override = OverridableSection(
            "Eigene Talkgroup-Liste (statt der globalen)", TalkgroupsEditor()
        )
        self.default_talkgroup_edit = QLineEdit()
        self.default_talkgroup_edit.setPlaceholderText("leer = globaler Wert / Hersteller-Default")

        layout = QVBoxLayout(body)
        layout.addLayout(identity_form)
        layout.addWidget(self.aprs_talkgroups_override)
        layout.addWidget(self.anytone_override)
        layout.addWidget(self.opengd77_override)
        layout.addWidget(QLabel("Default-Talkgroup (ID oder Name, überschreibt global):"))
        layout.addWidget(self.default_talkgroup_edit)
        layout.addWidget(self.zones_override)
        layout.addWidget(self.contacts_override)
        layout.addWidget(self.talkgroups_override)

        # Configured after this widget is actually added to CodeplugsEditor's tabs (see
        # CodeplugsEditor._add_tab()) - only then is this codeplug's own tab index (needed
        # to find its resolved zone_filters/manufacturer settings among every other
        # codeplug's) known.
        self.channels_map_panel = CodeplugChannelsMapPanel()
        channels_map_box = QGroupBox("Karte: tatsächlich generierte Kanäle (mit aktuellen, ggf. ungespeicherten Filtern)")
        channels_map_layout = QVBoxLayout(channels_map_box)
        channels_map_layout.addWidget(self.channels_map_panel)
        layout.addWidget(channels_map_box)

        self._refresh_models(self.manufacturer_combo.currentText())

    def _refresh_models(self, manufacturer: str) -> None:
        current = self.model_combo.currentText()
        self.model_combo.clear()
        models = _anytone_models() if manufacturer == "Anytone" else _opengd77_models()
        self.model_combo.addItems(models)
        if current in models:
            self.model_combo.setCurrentText(current)
        self.anytone_override.setVisible(self._expert_mode and manufacturer == "Anytone")
        self.opengd77_override.setVisible(self._expert_mode and manufacturer == "OpenGD77")

    def set_expert_mode(self, enabled: bool) -> None:
        """Off: hides every "Eigene ... (statt der globalen)" OverridableSection entirely -
        checkbox included, not just its inner content - for a simpler view when none of
        this codeplug's own overrides are actually used. Doesn't touch what's actually
        configured underneath (values()/is_dirty() are unaffected either way) - a
        previously-enabled override stays enabled in the saved config, it's just not shown
        while expert mode is off."""
        self._expert_mode = enabled
        for section in (
            self.aprs_talkgroups_override, self.zones_override,
            self.contacts_override, self.talkgroups_override,
        ):
            section.setVisible(enabled)
        self._refresh_models(self.manufacturer_combo.currentText())

    def _pick_aprs_symbol(self) -> None:
        dialog = AprsSymbolPickerDialog(
            self.aprs_symbol_table_edit.text(), self.aprs_symbol_code_edit.text(), self
        )
        if dialog.exec() == QDialog.Accepted:
            selected = dialog.selected_table_and_code()
            if selected:
                table, code = selected
                self.aprs_symbol_table_edit.setText(table)
                self.aprs_symbol_code_edit.setText(code)
                self._update_aprs_symbol_preview()

    def _update_aprs_symbol_preview(self) -> None:
        table = self.aprs_symbol_table_edit.text()
        code = self.aprs_symbol_code_edit.text()
        pixmap = aprs_symbol_pixmap(table, code, size=32) if table and code else None
        self.aprs_symbol_pick_btn.setIcon(QIcon(pixmap) if pixmap is not None else QIcon())

    def values(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "callsign": self.callsign_edit.text().strip(),
            "device_id": self.device_id_edit.text().strip(),
            "manufacturer": self.manufacturer_combo.currentText(),
            "model": self.model_combo.currentText(),
        }
        if self.output_edit.text().strip():
            result["output"] = self.output_edit.text().strip()
        if self.dmr_id_edit.text().strip():
            try:
                result["dmr_id"] = int(self.dmr_id_edit.text().strip())
            except ValueError:
                pass
        ssid = _leading_digits(self.aprs_ssid_edit.currentText())
        if ssid:
            result["aprs_ssid"] = ssid
        if self.aprs_symbol_table_edit.text().strip():
            result["aprs_symbol_table"] = self.aprs_symbol_table_edit.text().strip()
        if self.aprs_symbol_code_edit.text().strip():
            result["aprs_symbol_code"] = self.aprs_symbol_code_edit.text().strip()
        if self.aprs_talkgroups_override.enabled():
            result["aprs_talkgroups"] = self.aprs_talkgroups_override.inner.values()
        # No "countries" key here at all - it lives entirely under "zones:" now (this
        # widget's own zones override, or the global Zonen tab if that's not set), edited in
        # ZonesEditor's "Laender (Positivliste)" section - see cpgen.py's own main().

        if self.manufacturer_combo.currentText() == "Anytone":
            if self.anytone_override.enabled():
                result.update(self.anytone_override.inner.values())
        else:
            if self.opengd77_override.enabled():
                result.update(self.opengd77_override.inner.values())

        if self.default_talkgroup_edit.text().strip():
            text = self.default_talkgroup_edit.text().strip()
            try:
                result["default_talkgroup"] = int(text)
            except ValueError:
                result["default_talkgroup"] = text

        if self.zones_override.enabled():
            result["zones"] = self.zones_override.inner.values()
        if self.contacts_override.enabled():
            result["contacts"] = self.contacts_override.inner.values()
        if self.talkgroups_override.enabled():
            result["talkgroups"] = self.talkgroups_override.inner.values()
        return result

    def set_values(self, entry: dict[str, Any]) -> None:
        self.callsign_edit.setText(str(entry.get("callsign", "")))
        self.device_id_edit.setText(str(entry.get("device_id", "")))
        manufacturer = entry.get("manufacturer", "Anytone")
        if manufacturer in MANUFACTURERS:
            self.manufacturer_combo.setCurrentText(manufacturer)
        self._refresh_models(self.manufacturer_combo.currentText())
        model = str(entry.get("model", ""))
        if model:
            self.model_combo.setCurrentText(model)
        self.output_edit.setText(str(entry.get("output", "")))
        self.dmr_id_edit.setText(str(entry.get("dmr_id", "")) if entry.get("dmr_id") is not None else "")
        ssid = str(entry.get("aprs_ssid", ""))
        ssid_index = self.aprs_ssid_edit.findData(ssid)
        if ssid_index >= 0:
            self.aprs_ssid_edit.setCurrentIndex(ssid_index)
        else:
            self.aprs_ssid_edit.setCurrentText(ssid)
        self.aprs_symbol_table_edit.setText(str(entry.get("aprs_symbol_table", "")))
        self.aprs_symbol_code_edit.setText(str(entry.get("aprs_symbol_code", "")))
        self._update_aprs_symbol_preview()
        if entry.get("aprs_talkgroups"):
            self.aprs_talkgroups_override.set_enabled(True)
            self.aprs_talkgroups_override.inner.set_values(_normalize_aprs_talkgroups(entry.get("aprs_talkgroups")))

        anytone_keys = (
            "default_contact_name", "default_contact_call_type", "default_contact_id",
            "aprs_digipeater_path", "aprs_comment", "latitude", "longitude",
        )
        if any(key in entry for key in anytone_keys):
            self.anytone_override.set_enabled(True)
            self.anytone_override.inner.set_values(entry)
        if "include_gps_columns" in entry:
            self.opengd77_override.set_enabled(True)
            self.opengd77_override.inner.set_values(entry)

        default_talkgroup = entry.get("default_talkgroup")
        self.default_talkgroup_edit.setText(str(default_talkgroup) if default_talkgroup is not None else "")

        if "zones" in entry:
            self.zones_override.set_enabled(True)
            self.zones_override.inner.set_values(entry.get("zones") or {})
        top_level_countries = entry.get("countries") or []
        if top_level_countries and not self.zones_override.inner.countries_editor.values():
            # Older-format entry: "countries" used to live directly on the codeplug, now
            # folded into the zones override's own "Laender (Positivliste)" section instead
            # - migrate it there (enabling the override if it wasn't already) rather than
            # losing it silently, since values() no longer reads this field at all.
            self.zones_override.set_enabled(True)
            self.zones_override.inner.countries_editor.set_values(top_level_countries)
        if "contacts" in entry:
            self.contacts_override.set_enabled(True)
            self.contacts_override.inner.set_values(entry.get("contacts") or [])
        if "talkgroups" in entry:
            self.talkgroups_override.set_enabled(True)
            self.talkgroups_override.inner.set_values(entry.get("talkgroups") or [])


class CodeplugsEditor(QWidget):
    """QTabWidget of CodeplugWidget instances, one per "codeplugs:" entry, with Add/Remove.
    `full_config_provider` (set by MainWindow after construction, since it needs
    self.collect - not available yet at CodeplugsEditor's own __init__ time) is threaded
    into every tab's own channels_map_panel, so each can resolve its own zone_filters/
    manufacturer settings against the live, whole (possibly still-unsaved) config."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.full_config_provider = None
        self._expert_mode = True
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self._on_tab_close_requested)

        add_btn = QPushButton("+ Neuer Codeplug")
        add_btn.clicked.connect(lambda: self._add_tab({}))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(add_btn)
        layout.addWidget(self.tabs)

    def _tab_title(self, entry: dict[str, Any]) -> str:
        callsign = entry.get("callsign") or "?"
        device_id = entry.get("device_id") or "?"
        return f"{callsign}-{device_id}"

    def _add_tab(self, entry: dict[str, Any]) -> CodeplugWidget:
        widget = CodeplugWidget()
        widget.set_expert_mode(self._expert_mode)
        widget.channels_map_panel.configure(
            config_provider=lambda: (self.full_config_provider() if self.full_config_provider else {}),
            match_provider=lambda w=widget: self.tabs.indexOf(w),
        )
        if entry:
            widget.set_values(entry)
        self.tabs.addTab(widget, self._tab_title(entry))
        self.tabs.setCurrentWidget(widget)
        for edit in (widget.callsign_edit, widget.device_id_edit):
            edit.textChanged.connect(lambda _=None, w=widget: self._retitle(w))
        return widget

    def _retitle(self, widget: CodeplugWidget) -> None:
        index = self.tabs.indexOf(widget)
        if index >= 0:
            self.tabs.setTabText(index, self._tab_title(widget.values()))

    def _on_tab_close_requested(self, index: int) -> None:
        """The "x" on a codeplug tab, clicked by the user - unlike set_values()'s own
        _remove_tab() calls (clearing every tab to repopulate from a freshly loaded
        config, never something to confirm), this discards a real, possibly-unsaved
        codeplug entry, so it asks first. Defaults to "Behalten" (Keep) - Enter/Escape/
        closing the message box all resolve to that, not to deleting anything."""
        widget = self.tabs.widget(index)
        name = self._tab_title(widget.values()) if widget else "dieses Codeplug"
        box = QMessageBox(self)
        box.setWindowTitle("Codeplug entfernen")
        box.setText(f'Wirklich löschen? "{name}" wird aus der Konfiguration entfernt.')
        delete_btn = box.addButton("Löschen", QMessageBox.DestructiveRole)
        keep_btn = box.addButton("Behalten", QMessageBox.RejectRole)
        box.setDefaultButton(keep_btn)
        box.exec()
        if box.clickedButton() is delete_btn:
            self._remove_tab(index)

    def _remove_tab(self, index: int) -> None:
        widget = self.tabs.widget(index)
        self.tabs.removeTab(index)
        if widget:
            widget.deleteLater()

    def values(self) -> list[dict[str, Any]]:
        return [self.tabs.widget(i).values() for i in range(self.tabs.count())]

    def set_values(self, entries: list[dict[str, Any]]) -> None:
        while self.tabs.count():
            self._remove_tab(0)
        for entry in entries:
            self._add_tab(entry)

    def set_expert_mode(self, enabled: bool) -> None:
        self._expert_mode = enabled
        for i in range(self.tabs.count()):
            self.tabs.widget(i).set_expert_mode(enabled)


# --------------------------------------------------------------------------------------
# General settings tab
# --------------------------------------------------------------------------------------


class GeneralTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        # Saved as "expert_mode:" (config.CpgenConfig.expert_mode) - defaults True (see
        # set_values() below) so an existing config saved before this field existed keeps
        # behaving exactly as before. Affects two things: the GUI's own per-codeplug
        # override sections (hidden entirely while off - see
        # CodeplugsEditor/CodeplugWidget.set_expert_mode()) and codeplug generation itself
        # (config.CpgenConfig.codeplugs(ignore_overrides=True) while off - see
        # MainWindow._generate_codeplugs()/cpgen.main()'s own "expert_mode"-derived default
        # for a plain CLI run of the same file).
        self.expert_mode_check = QCheckBox(
            "Expert-Modus (zeigt Codeplug-eigene Überschreibungen der globalen Einstellungen "
            "und macht sie bei der Codeplug-Generierung nutzbar)"
        )
        self.expert_mode_check.setChecked(True)
        self.expert_mode_check.setToolTip(
            "Aus: blendet auf Codeplug-Ebene alle Bereiche aus, in denen globale "
            "Einstellungen überschrieben werden können (inkl. deren Aktivieren-Checkbox), "
            "und die eigentliche Codeplug-Generierung baut jedes Codeplug so, als gäbe es "
            "diese Überschreibungen gar nicht - nur die globalen Einstellungen zählen dann. "
            "Bereits konfigurierte Überschreibungen bleiben dabei unverändert in der "
            "gespeicherten Konfiguration erhalten, sie werden nur nicht angezeigt und nicht "
            "verwendet, solange der Expert-Modus aus ist."
        )
        self.callsign_edit = QLineEdit()
        self.contact_email_edit = QLineEdit()
        self.cache_dir_edit = QLineEdit()
        browse_btn = QPushButton("Durchsuchen…")
        browse_btn.clicked.connect(self._browse_cache_dir)
        cache_dir_row = QHBoxLayout()
        cache_dir_row.addWidget(self.cache_dir_edit)
        cache_dir_row.addWidget(browse_btn)

        self.max_cache_age_spin = QSpinBox()
        self.max_cache_age_spin.setRange(0, 3650)
        self.max_cache_age_spin.setSuffix(" Tage")

        self.request_timeout_spin = QDoubleSpinBox()
        self.request_timeout_spin.setRange(1, 600)
        self.request_timeout_spin.setSuffix(" s")

        self.repeaterbook_token_edit = QLineEdit()
        self.repeaterbook_user_agent_edit = QLineEdit()
        self.repeatermap_token_edit = QLineEdit()
        self.radioid_token_edit = QLineEdit()
        self.geoapi_world_key_edit = QLineEdit()

        self._form = QFormLayout(self)
        self._cache_dir_row = cache_dir_row
        self._radioid_header = QLabel("<b>radioid.net</b>")
        self._geoapi_header = QLabel("<b>geoapi.world</b> (Ortsnamen in geo_zones/OV-Frequenzen)")

        self._form.addRow(self.expert_mode_check)
        self._form.addRow("Rufzeichen (für API-Zugriffe):", self.callsign_edit)
        self._form.addRow("Kontakt-E-Mail (Fallback für User-Agent):", self.contact_email_edit)
        self._form.addRow("Cache-Verzeichnis:", cache_dir_row)
        self._form.addRow("Max. Cache-Alter:", self.max_cache_age_spin)
        self._form.addRow("HTTP-Timeout:", self.request_timeout_spin)
        self._form.addRow(QLabel("<b>repeaterbook.com</b>"))
        self._form.addRow("App-Token:", self.repeaterbook_token_edit)
        self._form.addRow("User-Agent (optional):", self.repeaterbook_user_agent_edit)
        self._form.addRow(QLabel("<b>repeatermap.de</b> (parallel zu repeaterbook.com, nur Deutschland)"))
        self.repeatermap_token_edit.setToolTip(
            "Token auf Anfrage über das Kontaktformular auf repeatermap.de - keine "
            "Selbstregistrierung. Ohne Token wird diese Quelle einfach übersprungen."
        )
        self._form.addRow("API-Token (optional):", self.repeatermap_token_edit)
        self._form.addRow(self._radioid_header)
        self._form.addRow("API-Token (optional):", self.radioid_token_edit)
        self._form.addRow(self._geoapi_header)
        self._form.addRow("API-Key (optional):", self.geoapi_world_key_edit)

        # Purely visual - the underlying values are still read/written/used normally either
        # way (values()/set_values() never look at expert_mode_check), only whether these
        # advanced/rarely-touched fields are actually shown changes. repeaterbook.com/
        # repeatermap.de (the two default/primary data sources) stay visible regardless.
        self.expert_mode_check.toggled.connect(self.set_expert_mode)
        self.set_expert_mode(self.expert_mode_check.isChecked())

    def set_expert_mode(self, enabled: bool) -> None:
        for field in (
            self.contact_email_edit, self._cache_dir_row, self.max_cache_age_spin,
            self.request_timeout_spin, self.radioid_token_edit, self.geoapi_world_key_edit,
        ):
            label = self._form.labelForField(field)
            if label is not None:
                label.setVisible(enabled)
            if isinstance(field, QHBoxLayout):
                for i in range(field.count()):
                    item_widget = field.itemAt(i).widget()
                    if item_widget is not None:
                        item_widget.setVisible(enabled)
            else:
                field.setVisible(enabled)
        self._radioid_header.setVisible(enabled)
        self._geoapi_header.setVisible(enabled)

    def _browse_cache_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Cache-Verzeichnis wählen", self.cache_dir_edit.text())
        if directory:
            self.cache_dir_edit.setText(directory)

    def values(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "callsign": self.callsign_edit.text().strip(),
            "contact_email": self.contact_email_edit.text().strip(),
            "cache_dir": self.cache_dir_edit.text().strip() or "~/.cache/cpgen",
            "max_cache_age_days": self.max_cache_age_spin.value(),
            "request_timeout": self.request_timeout_spin.value(),
            "expert_mode": self.expert_mode_check.isChecked(),
        }
        repeaterbook = {}
        if self.repeaterbook_token_edit.text().strip():
            repeaterbook["api_token"] = self.repeaterbook_token_edit.text().strip()
        if self.repeaterbook_user_agent_edit.text().strip():
            repeaterbook["user_agent"] = self.repeaterbook_user_agent_edit.text().strip()
        if repeaterbook:
            result["repeaterbook"] = repeaterbook
        if self.repeatermap_token_edit.text().strip():
            result["repeatermap"] = {"api_token": self.repeatermap_token_edit.text().strip()}
        if self.radioid_token_edit.text().strip():
            result["radioid"] = {"api_token": self.radioid_token_edit.text().strip()}
        if self.geoapi_world_key_edit.text().strip():
            result["geoapi_world"] = {"api_key": self.geoapi_world_key_edit.text().strip()}
        return result

    def set_values(self, data: dict[str, Any]) -> None:
        self.callsign_edit.setText(str(data.get("callsign", "")))
        self.contact_email_edit.setText(str(data.get("contact_email", "")))
        self.cache_dir_edit.setText(str(data.get("cache_dir", "~/.cache/cpgen")))
        self.max_cache_age_spin.setValue(int(data.get("max_cache_age_days", 90) or 0))
        self.request_timeout_spin.setValue(float(data.get("request_timeout", 30) or 0))
        # Missing key (a config saved before this field existed) defaults to True, same as
        # config.CpgenConfig.expert_mode's own default - keeps every existing config's
        # generation behavior exactly as it was before this field existed.
        self.expert_mode_check.setChecked(bool(data.get("expert_mode", True)))
        repeaterbook = data.get("repeaterbook") or {}
        self.repeaterbook_token_edit.setText(str(repeaterbook.get("api_token", "")))
        self.repeaterbook_user_agent_edit.setText(str(repeaterbook.get("user_agent", "")))
        repeatermap = data.get("repeatermap") or {}
        self.repeatermap_token_edit.setText(str(repeatermap.get("api_token", "")))
        radioid = data.get("radioid") or {}
        self.radioid_token_edit.setText(str(radioid.get("api_token", "")))
        geoapi_world = data.get("geoapi_world") or {}
        self.geoapi_world_key_edit.setText(str(geoapi_world.get("api_key", "")))


class DeviceDefaultsTab(QWidget):
    """Shared "anytone:"/"opengd77:" settings blocks - every "codeplugs:" entry of that
    manufacturer layers its own overrides onto these."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.anytone_editor = AnytoneBackendSettingsEditor()
        anytone_box = QGroupBox("AnyTone (gemeinsame Standardwerte)")
        QVBoxLayout(anytone_box).addWidget(self.anytone_editor)

        self.opengd77_editor = OpenGD77BackendSettingsEditor()
        opengd77_box = QGroupBox("OpenGD77 (gemeinsame Standardwerte)")
        QVBoxLayout(opengd77_box).addWidget(self.opengd77_editor)

        layout = QVBoxLayout(self)
        layout.addWidget(anytone_box)
        layout.addWidget(opengd77_box)
        layout.addStretch(1)

    def anytone_values(self) -> dict[str, Any]:
        return self.anytone_editor.values()

    def opengd77_values(self) -> dict[str, Any]:
        return self.opengd77_editor.values()

    def set_values(self, anytone: dict[str, Any], opengd77: dict[str, Any]) -> None:
        self.anytone_editor.set_values(anytone)
        self.opengd77_editor.set_values(opengd77)


class TalkgroupsTab(QWidget):
    """Global "talkgroups:" pin list plus "default_talkgroup", plus the global
    "aprs_talkgroups:" default (network- and repeater-level DMR APRS talkgroups)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.talkgroups_editor = TalkgroupsEditor()
        self.default_talkgroup_edit = QLineEdit()
        self.default_talkgroup_edit.setPlaceholderText("leer = Hersteller-Default (z.B. AnyTones XLX/7)")
        self.aprs_talkgroups_editor = AprsTalkgroupsEditor()

        layout = QVBoxLayout(self)
        layout.addWidget(_wrapped_label(
            "Angepinnte Talkgroups (an den Anfang jeder DMRTalkGroups.CSV). Zusätzlich immer "
            "angepinnt: 8 (Regional) und 9 (Local), sowie - wenn in einer Geo-Zone \"TGs aus "
            "den BrandMeister-Repeatern in der Zone auslesen und als angepinnte TGs "
            "hinzufügen\" gesetzt ist - deren BrandMeister-Relais eigene, live ausgelesene "
            "statische Talkgroups. Der Rest von BrandMeisters globaler Talkgroup-Liste folgt "
            "weiter unten in der Liste:"
        ))
        layout.addWidget(self.talkgroups_editor)
        layout.addWidget(QLabel("Default-Talkgroup (ID oder Name) für jeden digitalen Kanal:"))
        layout.addWidget(self.default_talkgroup_edit)

        aprs_talkgroups_box = QGroupBox("APRS-Talkgroups (global)")
        aprs_talkgroups_layout = QVBoxLayout(aprs_talkgroups_box)
        aprs_talkgroups_layout.addWidget(self.aprs_talkgroups_editor)
        layout.addWidget(aprs_talkgroups_box)

    def default_talkgroup_value(self) -> Any:
        text = self.default_talkgroup_edit.text().strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return text

    def set_default_talkgroup(self, value: Any) -> None:
        self.default_talkgroup_edit.setText(str(value) if value is not None else "")


# --------------------------------------------------------------------------------------
# Cross-source channel comparison ("Kanäle (Quellenvergleich)") - a pure review tool, not
# part of the saved config at all (no values()/set_values(), never wired into
# KNOWN_TOP_LEVEL_KEYS/_populate()/collect()): every run is a fresh live comparison,
# nothing here is ever written back to cpgen-config.yaml.
# --------------------------------------------------------------------------------------


class ChannelComparisonTab(QWidget):
    """Lists every channel radioid.net/BrandMeister, RepeaterBook and repeatermap.de report
    for every country the current Zonen-/Codeplug-config actually references (no country
    picker here - see ChannelComparisonWorker), cross-compared
    (repeaters.compare_country_channels()) rather than merged - so disagreements between
    sources (wrong frequency, a callsign spelling quirk, ...) are visible instead of one
    source silently winning. The "Anzeige" filter narrows to one severity tier, every
    conflict regardless of tier, or the full comparison including channels with no conflict
    at all."""

    # (key, base label) - FILTER_OPTIONS' order is also the combo's display order.
    FILTER_OPTIONS = [
        ("critical", "Konflikte kritisch"),
        ("medium", "Konflikte mittel"),
        ("low", "Konflikte harmlos"),
        ("conflicts", "Alle Konflikte"),
        ("all", "Alle Kanäle"),
    ]

    # repeaters.ChannelComparison.per_source's own keys (matching build_country_repeaters()'
    # internal source names) aren't meant to be user-facing - "radioid" in particular
    # already includes BrandMeister's own device-registry enrichment (see
    # brandmeister.Brandmeister/repeaters._from_radioid()), so the plain key alone reads as
    # "BrandMeister isn't included" even though it is.
    SOURCE_DISPLAY_NAMES = {
        "radioid": "radioid.net/BrandMeister",
        "repeaterbook": "RepeaterBook",
        "repeatermap": "repeatermap.de",
    }

    # (key, label) - the "Konflikttyp" checkbox row. Groups repeaters.ChannelConflict.field
    # values into 4 buckets: radioid.net's own "frequency" is what becomes
    # Repeater.rx_frequency (see repeaters._from_radioid()), so its own diff against
    # BrandMeister's "tx" field (brandmeister.COMPARABLE_FIELDS) - surfaced as
    # "brandmeister_frequency" - is an RX-frequency-type disagreement, not TX, despite the
    # field names on either side of that particular comparison.
    CONFLICT_TYPE_OPTIONS = [
        ("rx_frequency", "RX-Frequenz"),
        ("tx_frequency", "TX-Frequenz"),
        ("color_code", "Color Code"),
        ("other", "Sonstige"),
    ]
    CONFLICT_TYPE_FIELDS = {
        "rx_frequency": {"rx_frequency", "brandmeister_frequency"},
        "tx_frequency": {"tx_frequency"},
        "color_code": {"color_code", "brandmeister_color_code"},
        "other": {"callsign", "brandmeister_callsign", "brandmeister_city"},
    }

    SEVERITY_LABELS = {
        "critical": "Kritisch",
        "medium": "Mittel",
        "low": "Harmlos",
        "none": "Kein Konflikt",
    }
    SEVERITY_COLORS = {
        "critical": QColor(248, 205, 205),
        "medium": QColor(251, 232, 176),
        "low": QColor(216, 240, 208),
        "none": None,
    }
    SEVERITY_ORDER = {"critical": 0, "medium": 1, "low": 2, "none": 3}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._comparisons: list = []
        self._worker: ChannelComparisonWorker | None = None

        # No manual "Vergleich berechnen" button - see showEvent() (recomputes every time
        # this tab is actually entered) and _on_cache_management() (recomputes right after
        # the Cache-Management dialog closes, since that's the one place cache state can
        # change while this tab is open).
        cache_management_btn = QPushButton("🗄️ Cache-Management")
        cache_management_btn.clicked.connect(self._on_cache_management)
        top_buttons = QHBoxLayout()
        top_buttons.addWidget(cache_management_btn)
        top_buttons.addStretch(1)

        # One checkbox per repeaters.ChannelComparison.per_source key - all checked by
        # default (no filtering, same as none checked at all: see
        # _source_filtered_comparisons()). Unchecking a source hides every channel that
        # source doesn't itself list, regardless of what any other (still-checked) source
        # says about it.
        self.source_checkboxes: dict[str, QCheckBox] = {}
        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("Quellen:"))
        for key in ("radioid", "repeaterbook", "repeatermap"):
            checkbox = QCheckBox(self.SOURCE_DISPLAY_NAMES[key])
            checkbox.setChecked(True)
            checkbox.toggled.connect(self._on_source_filter_changed)
            self.source_checkboxes[key] = checkbox
            source_row.addWidget(checkbox)
        source_row.addStretch(1)

        # Like source_checkboxes: all checked (or all unchecked) means no filtering; a
        # channel is kept if it has the selected conflict type at least once, regardless of
        # what other conflicts it may also have - see _type_filtered_comparisons().
        self.type_checkboxes: dict[str, QCheckBox] = {}
        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Konflikttyp:"))
        for key, label in self.CONFLICT_TYPE_OPTIONS:
            checkbox = QCheckBox(label)
            checkbox.setChecked(True)
            checkbox.toggled.connect(self._on_source_filter_changed)
            self.type_checkboxes[key] = checkbox
            type_row.addWidget(checkbox)
        type_row.addStretch(1)

        self.filter_combo = NoWheelComboBox()
        self.filter_combo.currentIndexChanged.connect(self._refresh_table)
        self.status_label = QLabel("Noch nicht berechnet.")

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Anzeige:"))
        filter_row.addWidget(self.filter_combo)
        filter_row.addWidget(self.status_label)
        filter_row.addStretch(1)

        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(["Schweregrad", "Rufzeichen", "Land", "Quellen", "Details", "Warnungen"])
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        # "Schweregrad"/"Rufzeichen"/"Land"/"Quellen" (columns 0-3) always fit their own
        # content in full (ResizeToContents recalculates as rows change, e.g. after every
        # _refresh_table()) - "Details"/"Warnungen" (the free-text ones) share whatever
        # width is left over between them (Stretch, equal by default with no stretch
        # factor set).
        for col in range(4):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        for col in range(4, 6):
            header.setSectionResizeMode(col, QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        # "Details"/"Warnungen" (columns 4-5) can hold several conflict/warning descriptions
        # at once - wrapped across multiple lines (word wrap + a per-row height that grows
        # to fit, both applied in _refresh_table()) rather than one long single-line cell.
        self.table.setWordWrap(True)
        # Qt gives a QTableWidget no built-in Ctrl+C - this catches it at the table's own
        # key-press level (see eventFilter()) so the whole conflict list can be pasted into
        # a spreadsheet/text editor for further triage without retyping anything by hand.
        self.table.installEventFilter(self)

        layout = QVBoxLayout(self)
        layout.addWidget(_wrapped_label(
            "Vergleicht dieselben Länder über radioid.net/BrandMeister, RepeaterBook und "
            "repeatermap.de hinweg, ohne sie zu einem einzigen Kanal zusammenzuführen wie "
            "es die eigentliche Codeplug-Generierung tut - Widersprüche zwischen den "
            "Quellen bleiben so sichtbar. \"Kritisch\" (rot) = unterschiedliche RX-Frequenz, "
            "TX-Frequenz oder Farbcode zwischen den Quellen - würde den Kanal auf die "
            "falsche Frequenz bzw. den falschen Farbcode legen. \"Harmlos\" (grün) = z.B. "
            "nur die Rufzeichen-Schreibweise oder der Ortsname "
            "weicht ab. \"Warnungen\" sind kein Konflikt (z.B. dieselbe Quelle listet dasselbe "
            "Rufzeichen nochmal bei einer anderen Frequenz - vermutlich ein eigenständiger "
            "weiterer Kanal). Manuelle Kanäle sind hier nicht enthalten - es gibt nichts, "
            "womit sie im Widerspruch stehen könnten. Verglichen werden die Länder aus "
            "\"Zonen (global)\" und den Codeplugs - fehlt oder ist der Cache für eines davon "
            "veraltet, wird er dabei automatisch aktualisiert. Über \"🗄️ Cache-Management\" "
            "lässt sich der Cache auch unabhängig davon verwalten. Der Vergleich wird "
            "automatisch neu berechnet, sobald dieser Reiter betreten wird oder das "
            "Cache-Management-Fenster geschlossen wird."
        ))
        layout.addLayout(top_buttons)
        layout.addLayout(source_row)
        layout.addLayout(type_row)
        layout.addLayout(filter_row)
        layout.addWidget(self.table)
        self._refresh_filter_labels()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.table and event.type() == QEvent.KeyPress and event.matches(QKeySequence.Copy):
            self._copy_selection()
            return True
        return super().eventFilter(obj, event)

    def _copy_selection(self) -> None:
        ranges = self.table.selectedRanges()
        if not ranges:
            return
        rows = sorted({r for rng in ranges for r in range(rng.topRow(), rng.bottomRow() + 1)})
        cols = sorted({c for rng in ranges for c in range(rng.leftColumn(), rng.rightColumn() + 1)})
        lines = []
        for row in rows:
            item_texts = [self.table.item(row, col).text() if self.table.item(row, col) else "" for col in cols]
            lines.append("\t".join(item_texts))
        QApplication.clipboard().setText("\n".join(lines))

    def showEvent(self, event) -> None:
        """Recomputes every time this tab is actually shown (switched to, or the window
        itself becoming visible while this happens to be the active tab) - not just once
        when it was empty, since the underlying cache (which countries are fetched, how
        fresh they are) can easily have changed via Cache-Management or a codeplug
        generation since the last time this tab was open. Cheap when nothing's actually
        changed - the underlying get_country() calls hit the local cache, not a live
        fetch, unless something really was invalidated."""
        super().showEvent(event)
        self._build()

    def _on_cache_management(self) -> None:
        CacheManagerDialog(self).exec()
        self._build()

    def _build(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return  # already computing (e.g. a rapid tab-switch back and forth) - let it finish
        self.status_label.setText("Berechne (kann je nach Cache einige Sekunden dauern)…")
        self._worker = ChannelComparisonWorker(self)
        self._worker.finished_compare.connect(self._on_built)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_built(self, comparisons: list) -> None:
        self._comparisons = comparisons
        self._refresh_filter_labels()
        self._refresh_table()

    def _on_failed(self, message: str) -> None:
        self.status_label.setText("Fehler bei der Berechnung.")
        QMessageBox.warning(self, "Fehler beim Kanalvergleich", message)

    def _source_filtered_comparisons(self) -> list:
        """self._comparisons restricted to the checked source_checkboxes - a channel is
        kept if it's listed by at least one checked source, regardless of what any
        unchecked source also says about it. All checked (the default) and none checked
        are equivalent - both mean "no source filter" - so unchecking every box doesn't
        leave the table looking mysteriously empty."""
        checked = {key for key, checkbox in self.source_checkboxes.items() if checkbox.isChecked()}
        if not checked or checked == set(self.source_checkboxes):
            return list(self._comparisons)
        return [c for c in self._comparisons if set(c.per_source) & checked]

    def _type_filtered_comparisons(self, comparisons: list) -> list:
        """`comparisons` restricted to the checked type_checkboxes (see
        CONFLICT_TYPE_FIELDS) - a channel is kept if it has the selected conflict type at
        least once, regardless of what other conflicts (of an unchecked type) it may also
        have. All checked (the default) and none checked are equivalent - both mean "no
        type filter"."""
        checked = {key for key, checkbox in self.type_checkboxes.items() if checkbox.isChecked()}
        if not checked or checked == set(self.type_checkboxes):
            return comparisons
        wanted_fields = {field for key in checked for field in self.CONFLICT_TYPE_FIELDS[key]}
        return [c for c in comparisons if any(conflict.field in wanted_fields for conflict in c.conflicts)]

    def _filtered_comparisons(self) -> list:
        return self._type_filtered_comparisons(self._source_filtered_comparisons())

    def _on_source_filter_changed(self) -> None:
        self._refresh_filter_labels()
        self._refresh_table()

    def _refresh_filter_labels(self) -> None:
        """Each combo entry's own label carries live counts (see FILTER_OPTIONS): its own
        count reflects both the source and conflict-type checkboxes (the same
        _filtered_comparisons() _refresh_table() itself uses, so the number shown here
        always matches how many rows picking that entry actually produces) - but the two
        percentages' own denominators ("total"/"conflict_total") deliberately do NOT follow
        the conflict-type filter, only the source one: narrowing to e.g. just "Color Code"
        conflicts shouldn't make it look like there are fewer channels or fewer conflicts
        overall, just that fewer of them are being shown right now. Recomputed after every
        build()/source- or type-checkbox toggle as well as once at __init__ (with every
        count at 0, since there's nothing to compare yet)."""
        source_filtered = self._source_filtered_comparisons()
        fully_filtered = self._type_filtered_comparisons(source_filtered)

        total = len(source_filtered)
        conflict_total = sum(1 for c in source_filtered if c.severity != "none")

        counts = {"critical": 0, "medium": 0, "low": 0}
        for comparison in fully_filtered:
            if comparison.severity in counts:
                counts[comparison.severity] += 1
        counts["conflicts"] = sum(1 for c in fully_filtered if c.severity != "none")
        counts["all"] = len(fully_filtered)

        current_key = self.filter_combo.currentData()
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        texts = []
        for key, label in self.FILTER_OPTIONS:
            count = counts[key]
            if total:
                pct_total = count / total * 100
                pct_conflicts = (count / conflict_total * 100) if conflict_total else 0.0
                text = (
                    f"{label} ({count} von {total} · {pct_total:.1f}% aller Kanäle · "
                    f"{pct_conflicts:.1f}% aller Konflikte)"
                )
            else:
                text = f"{label} (0 von 0)"
            texts.append(text)
            self.filter_combo.addItem(text, key)
        # Preserve the current selection across a rebuild; the very first call (nothing
        # selected yet, __init__) defaults to "conflicts" - every conflict at once, the
        # most useful starting view - rather than the narrowest "critical" tier.
        index = self.filter_combo.findData(current_key or "conflicts")
        self.filter_combo.setCurrentIndex(index if index >= 0 else 0)
        self.filter_combo.blockSignals(False)
        # Wide enough that the longest entry's own text never gets elided, whichever one
        # ends up selected - QComboBox otherwise sizes itself to fit only the current item.
        widest = max(QFontMetrics(self.filter_combo.font()).horizontalAdvance(text) for text in texts)
        self.filter_combo.view().setMinimumWidth(widest + 40)
        self.filter_combo.setMinimumWidth(widest + 40)

    def _refresh_table(self) -> None:
        comparisons = self._filtered_comparisons()
        filter_key = self.filter_combo.currentData() or "conflicts"
        if filter_key == "all":
            rows = list(comparisons)
        elif filter_key == "conflicts":
            rows = [c for c in comparisons if c.severity != "none"]
        else:
            rows = [c for c in comparisons if c.severity == filter_key]
        rows.sort(key=lambda c: (self.SEVERITY_ORDER[c.severity], c.callsign))

        self.table.setRowCount(len(rows))
        for row, comparison in enumerate(rows):
            severity = comparison.severity
            color = self.SEVERITY_COLORS.get(severity)
            details = "\n".join(conflict.description for conflict in comparison.conflicts)
            values = [
                self.SEVERITY_LABELS.get(severity, severity),
                comparison.callsign,
                comparison.country,
                ", ".join(self.SOURCE_DISPLAY_NAMES.get(s, s) for s in sorted(comparison.per_source)),
                details,
                "\n".join(comparison.warnings),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if color is not None:
                    item.setBackground(color)
                self.table.setItem(row, col, item)
        # QHeaderView's own ResizeToContents (columns 0-3, see __init__) only actually
        # measures the first resizeContentsPrecision() rows (default 1000) for performance -
        # with several thousand rows here, a wide value further down (e.g. "Bosnia and
        # Herzegovina") would otherwise get silently truncated. Raising it to the real row
        # count (not some large fixed constant, so a small filtered view stays cheap) before
        # resizing makes every row actually count.
        self.table.horizontalHeader().setResizeContentsPrecision(max(len(rows), 1))
        self.table.resizeColumnsToContents()
        # Row heights follow the now-final column widths (columns 4/5's own Stretch width
        # decides how many lines a multi-line "Details"/"Warnungen" cell wraps to) - must
        # run after resizeColumnsToContents(), not before.
        self.table.resizeRowsToContents()

        # No separate "N von M Kanälen angezeigt" text here - the filter combo's own
        # per-entry counts (see _refresh_filter_labels()) already say that, and duplicating
        # it in status_label would just be the same number twice. status_label itself is
        # still used for the "Noch nicht berechnet."/"Berechne…"/error states.
        if self._comparisons:
            self.status_label.setText("")


# --------------------------------------------------------------------------------------
# Codeplug generation
# --------------------------------------------------------------------------------------


def default_output_dir() -> Path:
    """Windows: a dedicated folder under %LOCALAPPDATA% (falling back to
    ~/AppData/Local if that variable is somehow unset) - keeps generated codeplugs out of
    wherever this GUI happens to have been launched from. Everywhere else (Linux, ...): the
    current directory, matching cpgen.py's own long-standing CLI default (relative
    "output:"/the default "<name>.zip"/"<name>/" are resolved against the process's own
    working directory there)."""
    if platform.system() == "Windows":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "cpgen" / "codeplugs"
    return Path.cwd()


class _StreamEmitter(QObject):
    """A minimal, write()-only file-like object that re-emits everything written to it as a
    Qt signal - used to redirect sys.stdout/sys.stderr into GenerationDialog's text view
    while cpgen.main() runs on a background thread (see GenerationWorker)."""

    text_written = Signal(str)

    def write(self, text: str) -> None:
        if text:
            self.text_written.emit(text)

    def flush(self) -> None:
        pass


class GenerationWorker(QThread):
    """Runs cpgen.main(output_dir=...) on a background thread, so the GUI stays responsive
    during what can be a slow, network-bound operation - and redirects sys.stdout/sys.stderr
    (process-global, not thread-local, for the duration of run()) into output_written so
    every print()/warnings.warn() call anywhere in the generation chain (cpgen.py,
    codeplug.py, anytone.py, repeaterbook.py, ...) shows up in GenerationDialog's text view
    instead of wherever this GUI's own stdout/stderr happen to go."""

    output_written = Signal(str)
    finished_generation = Signal(int)  # cpgen.main()'s own exit code

    def __init__(self, output_dir: Path, ignore_codeplug_overrides: bool = False, parent=None):
        super().__init__(parent)
        self.output_dir = output_dir
        self.ignore_codeplug_overrides = ignore_codeplug_overrides

    def run(self) -> None:
        import cpgen

        stream = _StreamEmitter()
        stream.text_written.connect(self.output_written)
        original_stdout, original_stderr = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = stream, stream
        try:
            exit_code = cpgen.main(
                output_dir=self.output_dir, ignore_codeplug_overrides=self.ignore_codeplug_overrides
            )
        except Exception as exc:  # noqa: BLE001 - reported in the dialog, not a crash
            stream.write(f"\nFehler: {exc}\n")
            exit_code = 1
        finally:
            sys.stdout, sys.stderr = original_stdout, original_stderr
        self.finished_generation.emit(exit_code)


def _load_csv_into_table(path: Path) -> QTableWidget:
    """Parse `path` (one of the generator's own CSV outputs) into a read-only QTableWidget -
    exactly the header/rows actually written to disk, nothing added or filtered."""
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    table = QTableWidget()
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    if not rows:
        return table
    header, *data_rows = rows
    table.setColumnCount(len(header))
    table.setHorizontalHeaderLabels(header)
    table.setRowCount(len(data_rows))
    for row_index, row in enumerate(data_rows):
        for col_index, value in enumerate(row):
            table.setItem(row_index, col_index, QTableWidgetItem(value))
    table.resizeColumnsToContents()
    return table


def _sorted_csv_files(codeplug_dir: Path) -> list[Path]:
    """CSV files directly in `codeplug_dir`, ordered to match Anytone.LST (see
    anytone._build_lst()) when that file is present - the order AnyTone's own CPS "Import
    from File List" actually reads them in - rather than plain alphabetical. Falls back to
    alphabetical entirely (e.g. an OpenGD77 codeplug, which never has an LST file) or for
    any CSV present but not listed in the LST (shouldn't normally happen), appended after
    the LST-ordered ones."""
    by_name = {p.name: p for p in codeplug_dir.iterdir() if p.is_file() and p.suffix.lower() == ".csv"}
    lst_path = codeplug_dir / "Anytone.LST"
    ordered_names: list[str] = []
    if lst_path.exists():
        lines = lst_path.read_text(encoding="utf-8").splitlines()[1:]  # first line is just the count
        for line in lines:
            _, _, rest = line.partition(",")
            name = rest.strip().strip('"')
            if name in by_name:
                ordered_names.append(name)
    remaining = sorted(name for name in by_name if name not in ordered_names)
    return [by_name[name] for name in ordered_names] + [by_name[name] for name in remaining]


class CodeplugViewerDialog(QDialog):
    """Shows every generated codeplug's CSV files - one tab per codeplug along the top
    (QTabWidget's default position), each containing a further tab per CSV file on the left
    edge (QTabWidget.West, ordered per _sorted_csv_files()), each a read-only table of that
    file's actual header/rows, plus one additional "Karte" tab computing (live, via
    CodeplugChannelsMapPanel/cpgen.build_codeplug_channels()) and showing exactly the
    channels that codeplug's own configuration would generate. That config is read fresh
    from disk (USER_CONFIG_PATH) rather than any in-memory GUI state, matching by this
    codeplug's own "<callsign>-<device_id>" name - generation always requires saving first
    (see MainWindow._generate_codeplugs()), so the on-disk file is exactly what was used to
    produce the CSVs these other tabs already show. Maximize is enabled, since a wide CSV
    like Channel.CSV benefits from all the screen space a viewer can get."""

    def __init__(self, codeplug_dirs: list[Path], parent=None):
        super().__init__(parent)
        self.setWindowTitle(
            f"Codeplug: {codeplug_dirs[0].name}" if len(codeplug_dirs) == 1 else "Codeplug-Ansicht"
        )
        self.resize(1100, 700)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint)

        codeplug_tabs = QTabWidget()
        for codeplug_dir in codeplug_dirs:
            file_tabs = QTabWidget()
            file_tabs.setTabPosition(QTabWidget.West)
            for csv_path in _sorted_csv_files(codeplug_dir):
                file_tabs.addTab(_load_csv_into_table(csv_path), csv_path.name)
            map_panel = CodeplugChannelsMapPanel(show_open_window_button=False)
            map_panel.configure(
                config_provider=lambda: load_yaml(USER_CONFIG_PATH),
                match_provider=lambda name=codeplug_dir.name: name,
            )
            file_tabs.addTab(map_panel, "Karte")
            codeplug_tabs.addTab(file_tabs, codeplug_dir.name)

        layout = QVBoxLayout(self)
        layout.addWidget(codeplug_tabs)


class GenerationDialog(QDialog):
    """Live stdout/stderr view for one GenerationWorker run. An "Abbrechen" button (visible
    only while the worker is running) hard-terminates it - cpgen.main() is a fully
    synchronous call chain with no cooperative cancellation points, so there's no clean way
    to stop it mid-flight; whatever network call was in progress is simply abandoned, not
    unwound. The window's own close button/Escape do the same (see reject()), rather than
    being blocked while running as before. Once finished, shows a "Codeplug anzeigen"
    button (opens CodeplugViewerDialog for the generated output, without closing this
    dialog) alongside either a Windows "📂 Codeplug-Ordner öffnen" button (opens `output_dir` in
    Explorer, without closing this dialog either) plus a plain "Schließen" button next to
    it, or, everywhere else, the output path as text next to an OK button."""

    def __init__(self, output_dir: Path, ignore_codeplug_overrides: bool = False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Codeplugs werden erzeugt…")
        self.resize(1200, 700)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint)
        self.output_dir = output_dir

        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setLineWrapMode(QPlainTextEdit.NoWrap)

        self.cancel_btn = QPushButton("Abbrechen")
        self.cancel_btn.clicked.connect(self.reject)

        self.path_label = QLabel()
        self.path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.path_label.setVisible(False)

        self.view_btn = QPushButton("📄 Codeplug anzeigen")
        self.view_btn.setVisible(False)
        self.view_btn.clicked.connect(self._view_codeplug)

        self.open_folder_btn = QPushButton("📂 Codeplug-Ordner öffnen")
        self.open_folder_btn.setVisible(False)
        self.open_folder_btn.clicked.connect(self._open_folder)

        # Windows-only, next to open_folder_btn - closes without opening Explorer, for
        # anyone who doesn't want a new window popping up just to dismiss this dialog.
        self.close_btn = QPushButton("Schließen")
        self.close_btn.setVisible(False)
        self.close_btn.clicked.connect(self.accept)

        self.ok_btn = QPushButton("OK")
        self.ok_btn.setVisible(False)
        self.ok_btn.clicked.connect(self.accept)

        bottom = QHBoxLayout()
        bottom.addWidget(self.cancel_btn)
        bottom.addWidget(self.path_label)
        bottom.addWidget(self.view_btn)
        bottom.addStretch(1)
        bottom.addWidget(self.open_folder_btn)
        bottom.addWidget(self.close_btn)
        bottom.addWidget(self.ok_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(self.text_edit)
        layout.addLayout(bottom)

        self.worker = GenerationWorker(output_dir, ignore_codeplug_overrides, self)
        self.worker.output_written.connect(self._append_text)
        self.worker.finished_generation.connect(self._on_finished)
        self.worker.start()

    def _append_text(self, text: str) -> None:
        cursor = self.text_edit.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)
        self.text_edit.setTextCursor(cursor)
        self.text_edit.ensureCursorVisible()

    def _on_finished(self, exit_code: int) -> None:
        self._append_text(f"\n--- Fertig (Exit-Code {exit_code}) ---\n")
        self.cancel_btn.setVisible(False)
        self.view_btn.setVisible(exit_code == 0)
        if platform.system() == "Windows":
            self.open_folder_btn.setVisible(True)
            self.close_btn.setVisible(True)
        else:
            self.path_label.setText(str(self.output_dir))
            self.path_label.setVisible(True)
            self.ok_btn.setVisible(True)

    def _view_codeplug(self) -> None:
        codeplug_dirs = sorted(
            (
                p
                for p in self.output_dir.iterdir()
                if p.is_dir() and any(f.suffix.lower() == ".csv" for f in p.iterdir() if f.is_file())
            ),
            key=lambda p: p.name.lower(),
        ) if self.output_dir.exists() else []
        if not codeplug_dirs:
            QMessageBox.information(
                self, "Kein Codeplug gefunden", f"Keine generierten CSV-Dateien unter {self.output_dir} gefunden."
            )
            return
        CodeplugViewerDialog(codeplug_dirs, self).exec()

    def _open_folder(self) -> None:
        try:
            os.startfile(str(self.output_dir))  # noqa: S606 - Windows-only, guarded above
        except OSError as exc:
            QMessageBox.warning(self, "Ordner öffnen fehlgeschlagen", str(exc))

    def reject(self) -> None:
        """Escape, the window's own close button (QDialog's default closeEvent() itself
        calls reject()), and the "Abbrechen" button here all funnel through this - if the
        worker is still running, hard-terminate it first rather than blocking the close."""
        if self.worker.isRunning():
            self.worker.terminate()
            self.worker.wait()
            self._append_text("\n--- Abgebrochen ---\n")
        super().reject()


def _format_duration(days: float) -> str:
    """days -> "X Tag(e), Y Stunde(n), Z Minute(n)" (correct German singular/plural, zero
    components omitted except minutes when everything else is also zero)."""
    total_minutes = round(days * 24 * 60)
    day_count, remainder_minutes = divmod(total_minutes, 24 * 60)
    hour_count, minute_count = divmod(remainder_minutes, 60)
    parts = []
    if day_count:
        parts.append(f"{day_count} Tag{'e' if day_count != 1 else ''}")
    if hour_count:
        parts.append(f"{hour_count} Stunde{'n' if hour_count != 1 else ''}")
    if minute_count or not parts:
        parts.append(f"{minute_count} Minute{'n' if minute_count != 1 else ''}")
    return ", ".join(parts)


def _format_cache_status(status: dict) -> str:
    if not status["exists"]:
        return "kein Cache"
    remaining = status["remaining_days"]
    if remaining <= 0:
        return f"abgelaufen (vor {_format_duration(abs(remaining))})"
    return f"noch {_format_duration(remaining)} gültig"


class CacheManagerDialog(QDialog):
    """"Cache-Management" (Tools menu, and its own button in the "Kanäle
    (Quellenvergleich)" tab, which recomputes automatically once this dialog closes) - per
    source (radioid.net/BrandMeister, RepeaterBook,
    repeatermap.de), either "Invalidieren" (deletes the on-disk cache file(s) only - that
    country/source is refetched lazily the next time it's actually used, e.g. by generating
    a codeplug or the channel comparison tab) or "Aktualisieren" (refetches live right now),
    for one or several selected countries at once (multi-selection list) or the whole source.
    Each country's own list entry shows whether it's cached at all and, if so, its remaining
    cache lifetime. Invalidating a country with no cache is refused outright (nothing to
    invalidate); refreshing a country the current Zonen-/Codeplug-config doesn't actually
    reference asks for confirmation first (not wrong to do, just probably not intended).
    Never touches manual_channels.py (nothing to cache - it's already fully in the config)
    or RepeaterBook's own rate-limit marker file (see cache_admin.invalidate())."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cache-Management")
        self._worker: CacheRefreshWorker | None = None
        self._rows: dict[str, dict[str, Any]] = {}

        layout = QVBoxLayout(self)
        layout.addWidget(_wrapped_label(
            "\"Invalidieren\" löscht nur die Cache-Datei(en) - die jeweilige Quelle wird "
            "erst bei der nächsten tatsächlichen Nutzung (Codeplug generieren, \"Kanäle "
            "berechnen\", Kanäle-Quellenvergleich, ...) neu abgerufen. \"Aktualisieren\" "
            "ruft die Daten sofort live neu ab. Der Rate-Limit-Schutz von RepeaterBook "
            "bleibt in beiden Fällen unberührt. Mehrfachauswahl in den Länderlisten über "
            "Strg/Umschalt-Klick. Schriftschnitt in den Länderlisten: <b>fett</b> = wird "
            "aktuell in \"Zonen (global)\" oder einem Codeplug verwendet, <i>kursiv</i> = "
            "hat einen Cache, wird aber aktuell nirgends verwendet, normal = weder "
            "verwendet noch gecacht. repeatermap.de hat keine Länderliste (nur die eine "
            "gemeinsame Datei) und wird deshalb immer fett angezeigt."
        ))

        import cache_admin

        for source in cache_admin.SOURCES:
            layout.addWidget(self._build_source_box(source))

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Close).clicked.connect(self.accept)
        layout.addWidget(buttons)
        self.resize(640, 640)
        self._refresh_status()

    def _build_source_box(self, source: str) -> QGroupBox:
        import cache_admin

        box = QGroupBox(cache_admin.SOURCE_LABELS[source])
        box_layout = QVBoxLayout(box)

        country_list = None
        status_label = None
        if cache_admin.SOURCE_HAS_PER_COUNTRY_CACHE[source]:
            country_list = QListWidget()
            country_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
            country_list.setMinimumHeight(140)
            box_layout.addWidget(country_list)

            selection_row = QHBoxLayout()
            invalidate_sel_btn = QPushButton("Invalidieren (Auswahl)")
            invalidate_sel_btn.clicked.connect(lambda _checked=False, s=source: self._invalidate(s, selection_only=True))
            refresh_sel_btn = QPushButton("Aktualisieren (Auswahl)")
            refresh_sel_btn.clicked.connect(lambda _checked=False, s=source: self._refresh(s, selection_only=True))
            selection_row.addWidget(invalidate_sel_btn)
            selection_row.addWidget(refresh_sel_btn)
            selection_row.addStretch(1)
            box_layout.addLayout(selection_row)
        else:
            status_label = _wrapped_label("…")
            # No per-country list to distinguish "used"/"unused" for (repeatermap.de has
            # the one shared file, not one per country) - always bold, same visual meaning
            # as a "used" country elsewhere in this dialog.
            font = status_label.font()
            font.setBold(True)
            status_label.setFont(font)
            box_layout.addWidget(status_label)

        all_row = QHBoxLayout()
        invalidate_all_btn = QPushButton("Alle invalidieren" if country_list is not None else "Invalidieren")
        invalidate_all_btn.clicked.connect(lambda _checked=False, s=source: self._invalidate(s, selection_only=False))
        refresh_all_btn = QPushButton("Alle aktualisieren" if country_list is not None else "Aktualisieren")
        refresh_all_btn.clicked.connect(lambda _checked=False, s=source: self._refresh(s, selection_only=False))
        all_row.addWidget(invalidate_all_btn)
        all_row.addWidget(refresh_all_btn)
        all_row.addStretch(1)
        box_layout.addLayout(all_row)

        self._rows[source] = {"status_label": status_label, "country_list": country_list}
        return box

    def _refresh_status(self) -> None:
        import cache_admin
        import config as config_module
        import repeatermapde

        cpgen_config = config_module.CpgenConfig.load()
        brandmeister_config = cpgen_config.brandmeister_config()
        repeaterbook_config = cpgen_config.repeaterbook_config()
        repeatermap_config = cpgen_config.repeatermap_config()
        expected = cache_admin.expected_countries(cpgen_config)
        for source, widgets in self._rows.items():
            country_list = widgets["country_list"]
            if country_list is not None:
                previously_selected = {item.data(Qt.UserRole) for item in country_list.selectedItems()}
                country_list.clear()
                # Group 0 (bold): used by the current Zonen-/Codeplug-config, regardless of
                # cache state. Group 1 (italic): has a cache but nothing currently uses it -
                # likely leftover from an earlier config. Group 2 (plain): neither - never
                # fetched, not currently wanted. Alphabetical within each group.
                rows = []
                for country in COUNTRY_SUGGESTIONS:
                    status = cache_admin.cache_status(source, country, brandmeister_config, repeaterbook_config)
                    if country in expected:
                        group = 0
                    elif status["exists"]:
                        group = 1
                    else:
                        group = 2
                    rows.append((group, country, status))
                rows.sort(key=lambda row: (row[0], row[1]))
                for group, country, status in rows:
                    list_item = QListWidgetItem(f"{country} — {_format_cache_status(status)}")
                    list_item.setData(Qt.UserRole, country)
                    if group == 0:
                        font = list_item.font()
                        font.setBold(True)
                        list_item.setFont(font)
                    elif group == 1:
                        font = list_item.font()
                        font.setItalic(True)
                        list_item.setFont(font)
                    country_list.addItem(list_item)
                    if country in previously_selected:
                        list_item.setSelected(True)
            else:
                status = cache_admin.cache_status(source, repeatermap_config=repeatermap_config)
                widgets["status_label"].setText(f"repeatermap.de: {_format_cache_status(status)}")

    def _selected_countries(self, source: str, selection_only: bool) -> list[str] | None:
        """None means "the whole source" (cache_admin.py's own convention) - only reachable
        for selection_only=False, since the "Alle ..." buttons operate that way."""
        if not selection_only:
            return None
        country_list = self._rows[source]["country_list"]
        return [item.data(Qt.UserRole) for item in country_list.selectedItems()]

    def _invalidate(self, source: str, selection_only: bool) -> None:
        import cache_admin
        import config as config_module

        countries = self._selected_countries(source, selection_only)
        if selection_only and not countries:
            QMessageBox.information(self, "Keine Auswahl", "Bitte zuerst mindestens ein Land in der Liste auswählen.")
            return
        cpgen_config = config_module.CpgenConfig.load()
        try:
            deleted = cache_admin.invalidate(
                source, countries,
                cpgen_config.brandmeister_config(), cpgen_config.repeaterbook_config(),
                cpgen_config.repeatermap_config(),
            )
        except cache_admin.CacheAdminError as exc:
            QMessageBox.warning(self, "Invalidieren nicht möglich", str(exc))
            return
        self._refresh_status()
        QMessageBox.information(self, "Invalidiert", f"{deleted} Cache-Datei(en) gelöscht.")

    def _refresh(self, source: str, selection_only: bool) -> None:
        import cache_admin
        import config as config_module

        countries = self._selected_countries(source, selection_only)
        if selection_only and not countries:
            QMessageBox.information(self, "Keine Auswahl", "Bitte zuerst mindestens ein Land in der Liste auswählen.")
            return
        if countries:
            cpgen_config = config_module.CpgenConfig.load()
            unused = sorted(set(countries) - cache_admin.expected_countries(cpgen_config))
            if unused:
                answer = QMessageBox.question(
                    self, "Nicht in der Konfiguration verwendet",
                    "Folgende(s) Land/Länder wird/werden aktuell in keiner Zonen-/"
                    f"Codeplug-Konfiguration referenziert: {', '.join(unused)}.\n\n"
                    "Trotzdem aktualisieren?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                )
                if answer != QMessageBox.Yes:
                    return
        self.setEnabled(False)
        self.setWindowTitle("Cache-Management - aktualisiere…")
        self._worker = CacheRefreshWorker(source, countries, self)
        self._worker.finished_refresh.connect(self._on_refreshed)
        self._worker.failed.connect(self._on_refresh_failed)
        self._worker.start()

    def _on_refreshed(self, countries: list) -> None:
        self.setEnabled(True)
        self.setWindowTitle("Cache-Management")
        self._refresh_status()
        QMessageBox.information(
            self, "Aktualisiert",
            f"Aktualisiert: {', '.join(countries)}" if countries else "Nichts zu aktualisieren."
        )

    def _on_refresh_failed(self, message: str) -> None:
        self.setEnabled(True)
        self.setWindowTitle("Cache-Management")
        QMessageBox.warning(self, "Fehler beim Aktualisieren", message)


class _TabLabelStyle(QProxyStyle):
    """Renders specific QTabBar tab labels bold/italic by exact text match - plain
    QTabBar/QTabWidget has no per-tab font API at all (QSS only reaches :first/:last by
    position, not an arbitrary tab), so this overrides CE_TabBarTabLabel's own paint step
    instead: the base style already draws the label using whatever font is set on the
    painter at that point, so temporarily swapping it in only for a matching tab's own draw
    call is enough - no need to reimplement the drawing itself. Used for MainWindow's own
    top-level tab bar (see __init__): "Codeplugs" bold, "Kanäle (Quellenvergleich)"
    italic."""

    def __init__(self, bold_labels: set[str] = frozenset(), italic_labels: set[str] = frozenset(), *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bold_labels = bold_labels
        self._italic_labels = italic_labels

    def _styled_font(self, base_font: QFont, text: str) -> QFont:
        font = QFont(base_font)
        font.setBold(text in self._bold_labels)
        font.setItalic(text in self._italic_labels)
        return font

    def drawControl(self, element, option, painter, widget=None) -> None:
        text = getattr(option, "text", "")
        if element == QStyle.CE_TabBarTabLabel and (text in self._bold_labels or text in self._italic_labels):
            painter.save()
            painter.setFont(self._styled_font(painter.font(), text))
            super().drawControl(element, option, painter, widget)
            painter.restore()
            return
        super().drawControl(element, option, painter, widget)

    def sizeFromContents(self, contents_type, option, size, widget=None):
        result = super().sizeFromContents(contents_type, option, size, widget)
        text = getattr(option, "text", "")
        if contents_type == QStyle.CT_TabBarTab and (text in self._bold_labels or text in self._italic_labels):
            # sizeFromContents() itself is never told about drawControl()'s own font
            # override above, so the tab bar reserves only the plain-font width for this
            # tab's label - bold/italic text is wider than that, and would otherwise get
            # clipped at both ends since it no longer fits the space actually allocated to
            # it. Widen by exactly the difference the styled font needs over the plain one.
            # (QFontMetrics has no way back to its own QFont in PySide6 - use the tab bar
            # widget's own current font as the "plain" reference instead.)
            base_font = widget.font() if widget is not None else QFont()
            base_width = QFontMetrics(base_font).horizontalAdvance(text)
            styled_width = QFontMetrics(self._styled_font(base_font, text)).horizontalAdvance(text)
            extra = styled_width - base_width
            if extra > 0:
                result.setWidth(result.width() + extra)
        return result


# --------------------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------------------


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("cpgen-config.yaml Editor")
        self.resize(1000, 800)
        self.current_path: Path | None = None
        # The dict collect() produced right after the last successful load or save - used by
        # is_dirty() to detect unsaved changes (closeEvent()/_generate_codeplugs() both warn
        # on those) rather than trying to wire a "changed" signal through every one of this
        # form's many nested widgets. None (its initial value, and the state whenever the
        # form was pre-filled from EXAMPLE_CONFIG_PATH rather than an actual load/save of
        # USER_CONFIG_PATH) always counts as dirty, since nothing has been saved yet.
        self._saved_snapshot: dict[str, Any] | None = None

        self.general_tab = GeneralTab()
        self.device_defaults_tab = DeviceDefaultsTab()
        self.zones_tab = ZonesEditor()
        self.contacts_tab = ContactsEditor()
        self.talkgroups_tab = TalkgroupsTab()
        self.manual_channels_tab = ManualChannelsEditor()
        self.channel_comparison_tab = ChannelComparisonTab()
        self.codeplugs_tab = CodeplugsEditor()
        self.codeplugs_tab.full_config_provider = self.collect
        self.codeplugs_tab.set_expert_mode(self.general_tab.expert_mode_check.isChecked())
        self.general_tab.expert_mode_check.toggled.connect(self.codeplugs_tab.set_expert_mode)
        self.talkgroups_tab.aprs_talkgroups_editor.configure(self._all_known_callsigns)

        tabs = QTabWidget()
        tabs.addTab(self.general_tab, "Allgemein")
        tabs.addTab(self.device_defaults_tab, "Geräte-Standardwerte")
        # ZonesEditor is a plain QWidget stacking several group boxes (Länder, Filter,
        # Aufteilung, Lizenzfreie Zonen, Geo-Zonen mit einer mindestens 320px hohen
        # Tabelle, Hotspot-Zonen) - their combined preferred height regularly exceeds the
        # window, and with no scroll wrapper here the tab simply clipped everything below
        # that point with no way to reach it. The per-codeplug zones override doesn't need
        # this fix - it already scrolls, since CodeplugWidget itself is a QScrollArea.
        zones_scroll = QScrollArea()
        zones_scroll.setWidgetResizable(True)
        zones_scroll.setWidget(self.zones_tab)
        tabs.addTab(zones_scroll, "Zonen (global)")
        tabs.addTab(self.contacts_tab, "Kontakte (global)")
        tabs.addTab(self.talkgroups_tab, "Talkgroups (global)")
        tabs.addTab(self.manual_channels_tab, "Manuelle Kanäle")
        tabs.addTab(self.codeplugs_tab, "Codeplugs")
        tabs.addTab(self.channel_comparison_tab, "Kanäle (Quellenvergleich)")
        # setStyle() doesn't take Qt-level ownership of the style object, so a plain local
        # variable here would get garbage-collected by Python once __init__ returns (with
        # every tab label silently reverting to the default style) - keeping it on self
        # instead ties its lifetime to MainWindow's own.
        self._tab_bar_style = _TabLabelStyle(
            bold_labels={"Codeplugs"}, italic_labels={"Kanäle (Quellenvergleich)"}
        )
        tabs.tabBar().setStyle(self._tab_bar_style)
        self.setCentralWidget(tabs)

        self._build_menu()
        self._build_toolbar()
        self.statusBar().showMessage("Keine Datei geladen.")

        if USER_CONFIG_PATH.exists():
            self.load_file(USER_CONFIG_PATH)
        else:
            self.current_path = USER_CONFIG_PATH
            if EXAMPLE_CONFIG_PATH.exists():
                self._populate(load_yaml(EXAMPLE_CONFIG_PATH))
                self.statusBar().showMessage(
                    f"Keine Konfiguration unter {USER_CONFIG_PATH} gefunden - Formular mit der "
                    f"Beispielkonfiguration vorbelegt. Speichern legt die Datei dort neu an."
                )

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu("&Datei")

        open_user = menu.addAction(f"&Konfiguration öffnen ({USER_CONFIG_PATH})")
        open_user.triggered.connect(lambda: self.load_file(USER_CONFIG_PATH))

        open_other = menu.addAction("&Andere Datei öffnen…")
        open_other.triggered.connect(self._open_other)

        menu.addSeparator()
        save_action = menu.addAction("&Speichern")
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self.save_file)

        save_as_action = menu.addAction("Speichern &unter…")
        save_as_action.triggered.connect(self._save_as)

        menu.addSeparator()
        quit_action = menu.addAction("&Beenden")
        quit_action.triggered.connect(self.close)

        tools_menu = self.menuBar().addMenu("&Tools")
        generate_menu_action = tools_menu.addAction("▶ &Codeplugs generieren")
        generate_menu_action.triggered.connect(self._generate_codeplugs)

        open_folder_action = tools_menu.addAction("📂 Codeplug-Ordner öffnen")
        open_folder_action.triggered.connect(self._open_codeplug_folder)

        geo_zones_map_action = tools_menu.addAction("🗺️ Alle Geo-Zonen (global) auf Karte anzeigen")
        geo_zones_map_action.triggered.connect(self.zones_tab.geo_zones_editor.show_map_window)

        cache_action = tools_menu.addAction("🗄️ Cache-Management")
        cache_action.triggered.connect(lambda: CacheManagerDialog(self).exec())

    def _open_codeplug_folder(self) -> None:
        """Same folder GenerationDialog's own "📂 Codeplug-Ordner öffnen" button opens after
        a run - available here too so it doesn't require generating again just to get back
        to already-generated files."""
        output_dir = default_output_dir()
        if platform.system() != "Windows":
            QMessageBox.information(
                self, "Nicht verfügbar",
                f"Automatisches Öffnen wird nur unter Windows unterstützt. Codeplug-Ordner: {output_dir}",
            )
            return
        output_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(output_dir))  # noqa: S606 - Windows-only, guarded above
        except OSError as exc:
            QMessageBox.warning(self, "Ordner öffnen fehlgeschlagen", str(exc))

    def _all_known_callsigns(self) -> list[str]:
        """Union of every codeplug tab's own channel list (see
        CodeplugChannelsMapPanel.ensure_built()) - the global "Talkgroups (global)" tab's
        own AprsTalkgroupsEditor has no single codeplug to draw from, so it offers whatever's
        known across all of them instead. Computes on demand (blocking, one codeplug tab at
        a time) for any tab that hasn't had "🛰️ Kanäle berechnen" run yet, rather than just
        returning whatever's already there - so this is never empty just because nobody
        happened to visit a codeplug tab and click that button first."""
        callsigns: set[str] = set()
        for index in range(self.codeplugs_tab.tabs.count()):
            widget = self.codeplugs_tab.tabs.widget(index)
            callsigns.update(widget.channels_map_panel.ensure_built())
        return sorted(callsigns)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Aktionen", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        save_action = toolbar.addAction("💾 Speichern")
        save_action.triggered.connect(self.save_file)
        generate_action = toolbar.addAction("▶ Codeplugs generieren")
        generate_action.triggered.connect(self._generate_codeplugs)

    def is_dirty(self) -> bool:
        return self.collect() != self._saved_snapshot

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if not self.is_dirty():
            event.accept()
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Ungespeicherte Änderungen")
        box.setText("Es gibt ungespeicherte Änderungen. Vor dem Beenden speichern?")
        save_btn = box.addButton("Speichern", QMessageBox.AcceptRole)
        discard_btn = box.addButton("Verwerfen", QMessageBox.DestructiveRole)
        box.addButton("Abbrechen", QMessageBox.RejectRole)
        box.setDefaultButton(save_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_btn:
            event.accept() if self.save_file() else event.ignore()
        elif clicked is discard_btn:
            event.accept()
        else:
            event.ignore()

    def _generate_codeplugs(self) -> None:
        """If there are unsaved changes, ask whether to save them or cancel (rather than
        silently saving - a person who typo'd the "generate" trigger should get a chance to
        back out, not have their half-finished edit persisted for them); confirmed or
        already clean, runs cpgen.main() on a background thread (GenerationWorker/
        GenerationDialog) with its output directed to default_output_dir(). cpgen.main()
        itself only ever reads USER_CONFIG_PATH (see config.CpgenConfig.load()), so this
        only actually takes effect when self.current_path is that file - saving still
        happens either way, just with a warning that generation won't see it.

        Passes ignore_codeplug_overrides=True when "Expert-Modus" is off: the saved file on
        disk keeps every per-codeplug override exactly as configured (Expert-Modus never
        touches what gets written), but this generation run itself builds every codeplug as
        if only the global defaults existed - "act as if the overrides don't even exist",
        not "silently delete them"."""
        if self.is_dirty():
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("Ungespeicherte Änderungen")
            box.setText("Es gibt ungespeicherte Änderungen. Vor dem Generieren speichern?")
            save_btn = box.addButton("Speichern", QMessageBox.AcceptRole)
            box.addButton("Abbrechen", QMessageBox.RejectRole)
            box.setDefaultButton(save_btn)
            box.exec()
            if box.clickedButton() is not save_btn or not self.save_file():
                return

        if self.current_path != USER_CONFIG_PATH:
            QMessageBox.information(
                self,
                "Hinweis",
                f"Die Codeplug-Generierung liest immer aus:\n{USER_CONFIG_PATH}\n\n"
                f"Nicht aus der gerade geöffneten/gespeicherten Datei:\n{self.current_path}\n\n"
                "Die eben gespeicherten Änderungen wirken sich also erst aus, wenn diese "
                "Datei dorthin kopiert oder unter diesem Pfad gespeichert wird.",
            )

        output_dir = default_output_dir()
        ignore_overrides = not self.general_tab.expert_mode_check.isChecked()
        dialog = GenerationDialog(output_dir, ignore_overrides, self)
        dialog.exec()

    def _open_other(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Konfigurationsdatei öffnen", str(Path.home()), "YAML (*.yaml *.yml)"
        )
        if path_str:
            self.load_file(Path(path_str))

    def _save_as(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, "Konfigurationsdatei speichern unter", str(self.current_path or Path.home() / CONFIG_FILENAME),
            "YAML (*.yaml *.yml)",
        )
        if path_str:
            self.current_path = Path(path_str)
            self.save_file()

    def load_file(self, path: Path) -> None:
        try:
            data = load_yaml(path)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not a crash
            QMessageBox.critical(self, "Fehler beim Laden", f"{path}:\n{exc}")
            return
        data = self._check_structure(path, data)
        self.current_path = path
        self._populate(data)
        self._saved_snapshot = self.collect()
        self.statusBar().showMessage(f"Geladen: {path}" if path.exists() else f"Neu (Datei existiert noch nicht): {path}")

    def _check_structure(self, path: Path, data: dict[str, Any]) -> dict[str, Any]:
        """If `data` has a top-level key this editor doesn't understand (KNOWN_TOP_LEVEL_KEYS)
        - e.g. left over from an older config format - offer to strip it out, backing up the
        original file first and telling the user exactly where that backup lands, since
        collect() would otherwise silently drop that section the first time this file gets
        saved back out. Declining ends the program without changing anything (`path` itself
        is untouched either way - only a later Save would ever rewrite it)."""
        unknown = sorted(set(data) - KNOWN_TOP_LEVEL_KEYS)
        if not unknown:
            return data

        backup_path = backup_path_for(path)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Unbekannte Konfigurationsbereiche")
        box.setText(
            f"{path} enthält Bereiche, die dieser Editor nicht kennt:\n\n  "
            + "\n  ".join(unknown)
            + "\n\nBeim Speichern würden sie sonst stillschweigend verloren gehen. Vor dem "
            f"Entfernen wird die Originaldatei gesichert unter:\n\n  {backup_path}"
        )
        remove_btn = box.addButton("Entfernen und fortfahren", QMessageBox.AcceptRole)
        box.addButton("Abbrechen (Programm beenden)", QMessageBox.RejectRole)
        box.setDefaultButton(remove_btn)
        box.exec()

        if box.clickedButton() is not remove_btn:
            sys.exit(1)

        backup_existing(path)
        return {key: value for key, value in data.items() if key in KNOWN_TOP_LEVEL_KEYS}

    def _populate(self, data: dict[str, Any]) -> None:
        self.general_tab.set_values(data)
        self.device_defaults_tab.set_values(data.get("anytone") or {}, data.get("opengd77") or {})
        self.zones_tab.set_values(data.get("zones") or {})
        self.contacts_tab.set_values(data.get("contacts") or [])
        self.talkgroups_tab.talkgroups_editor.set_values(data.get("talkgroups") or [])
        self.talkgroups_tab.set_default_talkgroup(data.get("default_talkgroup"))
        self.talkgroups_tab.aprs_talkgroups_editor.set_values(_normalize_aprs_talkgroups(data.get("aprs_talkgroups")))
        self.manual_channels_tab.set_values(data.get("manual_channels") or [])
        self.codeplugs_tab.set_values(data.get("codeplugs") or [])

    def collect(self) -> dict[str, Any]:
        """Assemble the full config dict from every tab. "countries" lives entirely under
        "zones:" (global, or a codeplug's own override) - see cpgen.py's own main(), which
        reads codeplug.zone_filters["countries"] directly rather than a manufacturer-backend
        field, so nothing needs mirroring it anywhere else here."""
        data = dict(self.general_tab.values())
        anytone = self.device_defaults_tab.anytone_values()
        opengd77 = self.device_defaults_tab.opengd77_values()
        data["anytone"] = anytone
        data["opengd77"] = opengd77
        zones = self.zones_tab.values()
        if zones:
            data["zones"] = zones
        contacts = self.contacts_tab.values()
        if contacts:
            data["contacts"] = contacts
        talkgroups = self.talkgroups_tab.talkgroups_editor.values()
        if talkgroups:
            data["talkgroups"] = talkgroups
        default_talkgroup = self.talkgroups_tab.default_talkgroup_value()
        if default_talkgroup is not None:
            data["default_talkgroup"] = default_talkgroup
        aprs_talkgroups = self.talkgroups_tab.aprs_talkgroups_editor.values()
        if aprs_talkgroups:
            data["aprs_talkgroups"] = aprs_talkgroups
        manual_channels = self.manual_channels_tab.values()
        if manual_channels:
            data["manual_channels"] = manual_channels
        codeplugs = self.codeplugs_tab.values()
        if codeplugs:
            data["codeplugs"] = codeplugs
        return data

    def _countries_validation_errors(self) -> list[str]:
        """One message per codeplug whose effective countries list (its own zones
        override's Positivliste, falling back to the global Zonen tab's one, same
        precedence config.CpgenConfig.codeplugs() uses for the deep-merge) ends up empty -
        cpgen.py's own main() skips such a codeplug entirely with a "no countries
        configured" warning, so catching it here gives a much clearer signal before that
        point, right when it's saved."""
        global_countries = self.zones_tab.countries_editor.values()
        errors = []
        for index in range(self.codeplugs_tab.tabs.count()):
            widget = self.codeplugs_tab.tabs.widget(index)
            own_countries = (
                widget.zones_override.inner.countries_editor.values() if widget.zones_override.enabled() else []
            )
            if not (own_countries or global_countries):
                label = f"{widget.callsign_edit.text().strip() or '?'}-{widget.device_id_edit.text().strip() or '?'}"
                errors.append(
                    f"Codeplug {label!r} hat keine Länder - weder in seiner eigenen "
                    f"Zonen-Überschreibung noch global."
                )
        return errors

    def save_file(self) -> bool:
        errors = self._countries_validation_errors()
        if errors:
            QMessageBox.warning(
                self,
                "Keine Länder konfiguriert",
                "Jede Zonen-Definition (global oder je Codeplug) braucht mindestens ein Land "
                "- ohne das wird beim Erzeugen gar nichts generiert:\n\n" + "\n".join(errors),
            )
            return False
        if self.current_path is None:
            self._save_as()
            return not self.is_dirty()
        data = self.collect()
        try:
            save_yaml(self.current_path, data)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not a crash
            QMessageBox.critical(self, "Fehler beim Speichern", f"{self.current_path}:\n{exc}")
            return False
        self._saved_snapshot = data
        self.statusBar().showMessage(f"Gespeichert: {self.current_path} (vorherige Version als .bak gesichert)")
        return True


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
