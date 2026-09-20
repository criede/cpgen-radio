"""Graphical editor for cpgen-config.yaml (PySide6).

Edits the raw YAML tree directly (a plain nested dict, loaded with yaml.safe_load) rather
than going through config.CpgenConfig, since that class's from_dict() only ever builds a
resolved runtime view (Path objects, deep-merged zone overrides, ...) - lossy for editing.
Normally opens/saves USER_CONFIG_PATH; if that file doesn't exist yet, the form is
pre-filled with cpgen's own opinionated default configuration instead (prompts for a
callsign first - see build_default_cpgen_config()/MainWindow._create_default_config()) so a
first run has a small working setup to start from rather than a blank form - saving still
writes to USER_CONFIG_PATH. The same default config is also available mid-session via the
"Datei" menu's "Neue Konfiguration…" action. cpgen-config.yaml.example remains as
hand-editing reference documentation (see AGENTS.md/README.md) - it's just no longer
auto-loaded into the GUI.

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
# PySide6's generated stubs omit supported compatibility aliases and cannot describe the
# deliberately heterogeneous widgets returned by Qt containers; runtime types are guarded
# at construction boundaries in this module.
# pyright: reportAttributeAccessIssue=false, reportOptionalMemberAccess=false

import copy
import csv
import difflib
import functools
import html
import io
import json
import os
import platform
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, AbstractSet, Any, Callable, Sequence, cast

from generation_progress_widget import ZoneProgressWidget

import yaml
from PySide6.QtCore import QEvent, QEventLoop, QObject, QPoint, QPointF, QRect, QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QActionGroup, QBrush, QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon,
    QKeySequence, QPainter, QPalette, QPen, QPixmap, QPolygonF, QTextCharFormat, QTextCursor,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLayout,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QProxyStyle,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
    QWizard,
    QWizardPage,
)

if TYPE_CHECKING:
    # Gives type checkers the real class unconditionally for annotations like
    # _read_map_view()'s own `map_view: QWebEngineView` - the runtime try/except below
    # (which can legitimately bind QWebEngineView to None when PySide6-Addons isn't
    # installed) stays exactly as before for every actual `is not None` runtime check.
    from PySide6.QtWebEngineWidgets import QWebEngineView
else:
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView
    except ImportError:  # pragma: no cover - PySide6-Addons not installed
        QWebEngineView = None

import repeaters
import license_free
import ov_frequenzen
from codeplug import (
    GEO_ZONE_NAME_MARKER,
    SCAN_LIST_NAME_MARKER,
    GeoZoneSpec,
    _build_channels,
    _geo_zone_hulls,
    _dok_voronoi_zones_to_map_payload,
    _gps_roaming_zones_to_map_payload,
    _repeaters_in_geo_zone,
    _xy_to_latlon,
    sanitize_channel_name,
)
from config import (
    DEFAULT_CACHE_DIR,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_USER_AGENT,
    USER_CONFIG_PATH,
    USER_SETTINGS_PATH,
    _migrate_dok_zone_keys,
    _normalize_aprs_talkgroups,
    decrypt_secret_fields,
    encrypt_secret_fields,
)
# DE/EN localization (see i18n.py's own docstring) - "tr" is the conventional short name
# for a translation lookup (matches Qt's own QObject.tr(), even though this is a separate,
# plain-dict mechanism, not Qt's Linguist .ts/.qm system). The module itself is also
# imported (not just tr) for MainWindow's own "Sprache" menu and main()'s own startup call.
import i18n
from i18n import tr
from map_style import (
    REPEATER_MODE_COLORS, REPEATER_MODE_FALLBACK_COLOR, REPEATER_NETWORK_COLORS,
    ROAMING_MEMBER_OUTLINE_COLOR, contrasting_text_color as _contrasting_text_color,
    mode_network_colors as _mode_network_colors,
    mode_network_key as _mode_network_key,
)

# Plain INI file next to USER_CONFIG_PATH (not the Windows registry, QSettings' own default
# backend without an explicit format/path - a portable/zip install shouldn't silently write
# there) - holds local GUI state such as MainWindow geometry and the last Radio Horizon
# endpoint, restored on the next launch. Deliberately separate
# from cpgen-config.yaml itself: this is local-machine UI state, not something that belongs
# in a config file meant to be portable/shareable between machines.
WINDOW_STATE_PATH = USER_CONFIG_PATH.parent / "window-state.ini"
RADIOHORIZON_BACKGROUND_ENABLED_KEY = "radiohorizon_background/enabled"
RADIOHORIZON_BACKGROUND_PAUSED_KEY = "radiohorizon_background/paused"
RADIOHORIZON_PAUSE_EXPLANATION = (
    "Pausieren ist unproblematisch: Fehlende Radiohorizont-Daten werden beim Erzeugen "
    "eines Codeplugs live berechnet. Ohne abgeschlossene Vorberechnung kann die Erzeugung "
    "dadurch länger dauern."
)


def _bool_setting(settings: QSettings, key: str, default: bool) -> bool:
    value = settings.value(key, default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _restore_radiohorizon_background_settings() -> None:
    import radiohorizon_background

    # "enabled" and the worker count live in the config file ("Allgemein"), applied by
    # MainWindow._populate() once a file is loaded - only the pause state is local UI state.
    settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
    paused = _bool_setting(settings, RADIOHORIZON_BACKGROUND_PAUSED_KEY, False)
    radiohorizon_background.set_paused(paused)


def _set_radiohorizon_background_running(
    running: bool, config_path: "Path | dict[str, Any] | None",
) -> None:
    """Keeps every GUI control on the same persisted start/pause operation."""
    import radiohorizon_background

    settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
    if running:
        settings.setValue(RADIOHORIZON_BACKGROUND_ENABLED_KEY, True)
        settings.setValue(RADIOHORIZON_BACKGROUND_PAUSED_KEY, False)
        radiohorizon_background.set_enabled(True)
        radiohorizon_background.set_paused(False)
        if config_path is not None:
            radiohorizon_background.request_replan(config_path)
    else:
        settings.setValue(RADIOHORIZON_BACKGROUND_PAUSED_KEY, True)
        radiohorizon_background.set_paused(True)


def _radiohorizon_background_state_label(state: object) -> str:
    return {
        "disabled": tr("ausgeschaltet"), "idle": tr("bereit"),
        "running": tr("läuft"), "paused": tr("pausiert"),
        "foreground": tr("wartet auf Vordergrundarbeit"),
        "done": tr("fertig"), "error": tr("Fehler"),
    }.get(str(state), str(state))


class _BackgroundStatusBar(QStackedWidget):
    """Progress display of the Radio Horizon background job, shared by the main toolbar and
    the Allgemein tab: a percentage bar while there is work (green while the job runs, gray
    while paused, red after an error), otherwise a plain "Background idle" text - each with a
    tooltip explaining what it means."""

    RUNNING_COLOR = "#2e9e4f"
    PAUSED_COLOR = "#9e9e9e"
    ERROR_COLOR = "#c0392b"

    def __init__(
        self, parent: QWidget | None = None, *, mode: str = "units", bar_format: str = "%p%",
        limit_width: bool = True,
    ):
        """`mode` "units": progress over unique (zone, device parameters) units; "codeplugs":
        progress over the codeplugs of the plan."""
        super().__init__(parent)
        self._mode = mode
        self.bar = QProgressBar()
        self.bar.setTextVisible(True)
        self.bar.setFormat(bar_format)
        self.idle_label = QLabel()
        self.idle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.addWidget(self.bar)
        self.addWidget(self.idle_label)
        if limit_width:
            self.setMinimumWidth(210)
            self.setMaximumWidth(280)
        # Exactly as tall as a push button, so it lines up with the Start/Pause and Log
        # buttons beside it instead of stretching to whatever row height the parent gives it.
        self.setFixedHeight(QPushButton("M").sizeHint().height())
        self._bar_color: str | None = "unset"

    def _set_bar_color(self, color: str | None) -> None:
        if color == self._bar_color:
            return
        self._bar_color = color
        self.bar.setStyleSheet(
            "" if color is None else
            "QProgressBar { border: 1px solid #b0b0b0; border-radius: 3px; text-align: center; }"
            f"QProgressBar::chunk {{ background-color: {color}; border-radius: 2px; }}"
        )

    def update_from_status(self, background: dict[str, Any]) -> None:
        state = str(background["state"])
        current = str(background["zone"] or background["message"] or "")
        error = str(background["error"] or "")
        if not background["enabled"]:
            self.idle_label.setText(tr("Background aus"))
            self.idle_label.setToolTip(tr(
                "Die Hintergrundberechnung ist ausgeschaltet. Fehlende Radiohorizont-Ergebnisse "
                "werden erst beim Erzeugen eines Codeplugs oder Öffnen einer Karte berechnet. "
                "Mit „Start“ oder der Checkbox „Hintergrundberechnung aktiv“ wieder einschalten."
            ))
            self.setCurrentWidget(self.idle_label)
            return
        if state == "foreground":
            self.idle_label.setText(tr("Background wartet"))
            self.idle_label.setToolTip(tr(
                "Vordergrundarbeit (Codeplug-Erzeugung, Kartenberechnung, Radiohorizont-Werkzeug) "
                "läuft: Die Hintergrundberechnung ist so lange komplett angehalten, damit die "
                "Vordergrundarbeit den ganzen Rechner bekommt. Sie startet danach von selbst "
                "wieder."
            ))
            self.setCurrentWidget(self.idle_label)
            return
        if state in ("idle", "done"):
            self.idle_label.setText(tr("Background idle"))
            self.idle_label.setToolTip(tr(
                "Background idle: Es steht keine Berechnung an - alle Zonen der geladenen "
                "Konfiguration sind im Cache, oder es wurde noch nichts angestoßen. Die "
                "Hintergrundberechnung startet von selbst wieder, sobald die Konfiguration "
                "geladen oder gespeichert wird und Ergebnisse fehlen. Solange sie läuft, "
                "erscheint hier ein grüner Fortschrittsbalken."
            ))
            self.setCurrentWidget(self.idle_label)
            return
        if self._mode == "codeplugs":
            total, done = int(background["total"]), int(background["done"])
        else:
            total, done = int(background["units_total"]), int(background["units_done"])
        if not total:
            total, done = 1, 0
        self.bar.setRange(0, total)
        self.bar.setValue(min(done, total))
        if state == "running":
            self._set_bar_color(self.RUNNING_COLOR)
            explanation = tr(
                "Grün: Die Hintergrundberechnung läuft gerade. Der Balken zeigt den Anteil der "
                "fertig berechneten Kombinationen aus Zone und Geräteparametern über alle "
                "Codeplugs."
            )
        elif state == "paused":
            self._set_bar_color(self.PAUSED_COLOR)
            explanation = tr(
                "Grau: Die Hintergrundberechnung ist pausiert. Der Balken zeigt den bisherigen "
                "Stand; mit „Start“ geht es weiter."
            )
        else:
            self._set_bar_color(self.ERROR_COLOR)
            explanation = tr(
                "Rot: Die Hintergrundberechnung wurde wegen eines Fehlers angehalten. Nach "
                "Behebung der Ursache mit „Start“ neu planen."
            )
        tooltip = explanation
        if current:
            tooltip += f"\n{current}"
        if error:
            tooltip += f"\n{error}"
        self.bar.setToolTip(tooltip)
        self.setCurrentWidget(self.bar)


def _style_background_toggle(button: QPushButton, background: dict[str, Any]) -> None:
    """Start/Pause button state shared by the main toolbar and the Allgemein tab."""
    if _radiohorizon_background_is_active(background):
        button.setText(tr("⏸ Pause"))
        button.setToolTip(
            tr("Hintergrundberechnung pausieren") + "\n\n" + tr(RADIOHORIZON_PAUSE_EXPLANATION)
        )
    else:
        button.setText(tr("▶ Start"))
        button.setToolTip(tr("Hintergrundberechnung starten"))


class _BackgroundControlsWidget(QWidget):
    """The Radio Horizon background job's control strip: total CPU load, worker count,
    progress display (colored bar / "Background idle") and the Start/Pause toggle - shared by
    the main toolbar (top right, with a Log button) and the background log window. It
    refreshes itself once a second while visible; user actions go through `main_window`
    (set_background_workers()/_toggle_radiohorizon_background_from_toolbar()), which keeps the
    config, the Allgemein tab and the Rust worker in step."""

    def __init__(
        self, main_window: "MainWindow", *, show_log_button: bool, parent: QWidget | None = None,
    ):
        super().__init__(parent)
        import radiohorizon_background

        self._main_window = main_window
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.cpu_label = QLabel("CPU …")
        self.cpu_label.setToolTip(tr("Gesamt-Systemlast (CPU)"))
        self.cpu_label.setMinimumWidth(64)
        layout.addWidget(self.cpu_label)
        layout.addWidget(QLabel(tr("Worker:")))
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, radiohorizon_background.max_workers())
        self.workers_spin.setValue(radiohorizon_background.workers())
        self.workers_spin.setToolTip(tr(
            "Anzahl paralleler Worker der Hintergrundberechnung (1 bis Anzahl logischer "
            "Kerne inkl. Hyperthreading; Standard: die Hälfte)."
        ))
        self.workers_spin.valueChanged.connect(main_window.set_background_workers)
        layout.addWidget(self.workers_spin)
        self.status = _BackgroundStatusBar()
        layout.addWidget(self.status)
        self.toggle_button = QPushButton()
        self.toggle_button.clicked.connect(self._toggle)
        layout.addWidget(self.toggle_button)
        self.log_button: QPushButton | None = None
        if show_log_button:
            self.log_button = QPushButton(tr("📋 Log"))
            self.log_button.setToolTip(tr("Hintergrund-Log anzeigen"))
            self.log_button.clicked.connect(main_window._show_radiohorizon_background_log)
            layout.addWidget(self.log_button)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()
        self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _toggle(self) -> None:
        self._main_window._toggle_radiohorizon_background_from_toolbar()
        self.refresh()

    def refresh(self) -> None:
        import radiohorizon_background
        import system_load

        load = system_load.cpu_load_percent()
        if load is not None:
            self.cpu_label.setText(f"CPU {load:.0f} %")
        pending = self._main_window.pending_background_workers()
        workers = pending if pending is not None else radiohorizon_background.workers()
        if self.workers_spin.value() != workers and not self.workers_spin.hasFocus():
            self.workers_spin.blockSignals(True)
            self.workers_spin.setValue(workers)
            self.workers_spin.blockSignals(False)
        background = radiohorizon_background.status()
        self.status.update_from_status(background)
        _style_background_toggle(self.toggle_button, background)


def _radiohorizon_background_is_active(background: dict[str, Any]) -> bool:
    return (
        bool(background.get("enabled"))
        and not bool(background.get("paused"))
        and background.get("state") == "running"
    )

# 16x6 grid sprite sheets (each cell 64x64px, 96 cells - 94 used, the two trailing cells of
# the last row unused) for the primary ("/") and alternate ("\") APRS symbol tables -
# github.com/OK-DMR/aprs-symbols (itself built from github.com/hessu/aprs-symbols, aprs.fi's
# own maintainer's symbol set - both request attribution, given here). Grid layout verified
# two ways before trusting it: aprs-symbols.css's own "aprs-address-{row}-{col}" background-
# position rules (col*cellsize, row*cellsize) AND the actual downloaded PNGs' pixel
# dimensions (1024x384 = 16x64 by 6x64) both agree with the character order forced by
# aprs-symbols.js's own getAPRSSymbolAddress() (the 94 printable ASCII characters from "!"
# to "~", in order, wrapped 16 per row) - not a layout guessed or reverse-engineered here.
_MEIPASS_OR_HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
APRS_SPRITE_PATHS = {
    "/": _MEIPASS_OR_HERE / "aprs-symbols-primary.png",
    "\\": _MEIPASS_OR_HERE / "aprs-symbols-alternate.png",
}
APRS_SPRITE_CELL_SIZE = 64
APRS_SPRITE_COLUMNS = 16
_aprs_sprite_pixmaps: dict[str, QPixmap] = {}
APP_ICON_PATH = _MEIPASS_OR_HERE / "assets" / "icon.png"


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
        cropped = cropped.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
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
    caches results to disk itself. See _reset_geoapi_world_client() for why this needs
    invalidating after a save, not just built once for the whole process lifetime."""
    global _geoapi_world_client_instance
    if _geoapi_world_client_instance is None:
        import config as config_module
        import geoapi_world

        _geoapi_world_client_instance = geoapi_world.GeoApiWorld(config_module.CpgenConfig.load().geoapi_world_config())
    return _geoapi_world_client_instance


def _reset_geoapi_world_client() -> None:
    """Invalidates the cached _geoapi_world_client() singleton so the NEXT call rebuilds it
    from the CURRENT on-disk config - called right after a successful save (MainWindow.
    save_file()) and whenever a different config file is loaded (MainWindow._populate()).
    Without this, a freshly saved "geoapi_world: api_key:" (or any other field
    CpgenConfig.geoapi_world_config() reads) would keep using whatever was cached from the
    FIRST geocoding call this whole process ever made - however long ago, and regardless of
    how many saves happened since - even though the file on disk already has the new value.
    Explicitly requested (the report that surfaced this): "Die neuen Token werden nicht
    übernommen"."""
    global _geoapi_world_client_instance
    _geoapi_world_client_instance = None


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

# Fixed per-mode base color, retained for channels with no associated network. A channel
# with a network gets a distinct, deterministic mode/network color below instead.
# The color/style a repeater marker's own OUTLINE switches to when it's a member of a
# currently-shown roaming zone - deliberately independent of the fill color above (which
# stays mode/network-based), so both pieces of information stay visible on the same marker at once.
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


# A permissive stand-in for a real AnytoneModel/OpenGD77Model, used only to count how many
# channels a repeater set would generate with NO device-specific filtering at all (every
# mode allowed, every band allowed) - see _count_generic_channels(), used by the global
# "Zonen (global)" tab's own GeoZonesEditor "Kanäle" column, where there's no specific
# device to filter against yet (unlike the per-codeplug zones override's own column, which
# uses the codeplug's real, resolved device model instead - see
# CodeplugChannelsMapPanel.geo_zone_counts()). The mode list matches codeplug.py's own
# module docstring ("e.g. {'FM', 'DMR', 'C4FM', 'D-Star', 'NXDN', 'P25', 'M17', 'TETRA'}").
class _GenericChannelModel:
    modes = ("FM", "DMR", "C4FM", "D-Star", "NXDN", "P25", "M17", "TETRA")
    bands = ()


def _count_generic_channels(repeaters: list) -> int:
    """How many channels `repeaters` would generate with no device-specific mode/band
    filtering at all - see _GenericChannelModel."""
    return len(_build_channels(repeaters, None, lambda *_args: "", _GenericChannelModel()))


def _oversized_device_models(repeaters: list) -> list[str]:
    """Every known Anytone/OpenGD77/Hytera device model name whose own max_channels_per_zone
    this repeater set's own channel count - using THAT model's own real mode/band filtering,
    the same rule codeplug._build_channels() itself applies during a real generation run, not
    the unfiltered _count_generic_channels() figure - would already exceed on its own (i.e.
    before counting anything else that might also land in the same zone). Used by the
    global "Zonen (global)" tab's own geo-zones table to warn, per zone, which device types
    it's already too large for - see GeoZonesEditor's own "Warnung" column."""
    import anytone
    import hytera
    import opengd77

    affected = []
    models = list(anytone.ANYTONE_MODELS.values()) + list(opengd77.OPENGD77_MODELS.values())
    models += list(hytera.HYTERA_MODELS.values())
    for model in models:
        count = len(_build_channels(repeaters, None, lambda *_args: "", model))
        if count > model.max_channels_per_zone:
            affected.append(model.name)
    return affected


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


def _read_map_view(map_view: "QWebEngineView", callback) -> None:
    """Reads the current Leaflet view (center/zoom) from an already-loaded _build_map_html()
    page, for a caller about to re-render that SAME map in a way that shouldn't move the
    view - see _build_map_html()'s own `initial_view` docstring. The read is inherently
    async (QWebEngineView.page().runJavaScript()'s own nature, not a blocking call), so
    `callback` is invoked with either a (lat, lon, zoom) tuple or None (the page has no
    `map` yet - its very first render, or something went wrong reading it) rather than this
    function returning a value directly."""
    def _on_result(result: object) -> None:
        if isinstance(result, list) and len(result) == 3:
            try:
                callback((float(result[0]), float(result[1]), int(result[2])))
                return
            except (TypeError, ValueError):
                pass
        callback(None)

    map_view.page().runJavaScript(
        "(typeof map !== 'undefined') ? [map.getCenter().lat, map.getCenter().lng, map.getZoom()] : null;",
        _on_result,
    )


# _build_map_html()'s own `repeater_markers` shape - see that function's own docstring on
# why a marker entry is one of exactly these three arities depending on caller.
_RepeaterMarker = (
    tuple[str, float, float]
    | tuple[str, float, float, str, str]
    | tuple[str, float, float, str, str | None, str, str]
)


def _dispatch_zone_edit(title: str, edit: Callable[[str], None]) -> None:
    prefix = "cpgen-edit-zone:"
    if not title.startswith(prefix):
        return
    try:
        payload = json.loads(title[len(prefix):])
    except (ValueError, TypeError):
        return
    if isinstance(payload, list) and len(payload) == 2 and isinstance(payload[0], str):
        edit(payload[0])


def _build_map_html(
    zones: list[dict[str, Any]],
    provider_name: str,
    repeater_markers: Sequence[_RepeaterMarker] | None = None,
    show_repeater_labels: bool = True,
    fit_to_zones_only: bool = False,
    missing_geo_names: list[str] | None = None,
    alphabetical_zone_names: list[str] | None = None,
    labeled_repeater_names: set[str] | None = None,
    background_repeaters: list[tuple[str, float, float]] | None = None,
    initial_view: tuple[float, float, int] | None = None,
    editable_zones: bool = False,
) -> str:
    """A self-contained Leaflet.js HTML page showing each of `zones` (dicts with "points"
    [(lat, lon), ...], "mode", "radius_km", and optionally "color_key" - zones sharing one
    color_key are drawn in the same color, letting several pieces of one auto-split
    geo-zone still read as one thing, see CodeplugChannelsWorker - and "note", shown in a
    tooltip alongside the zone's own name wherever one's bound) as filled circle markers, a
    real geographic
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
    zones themselves are recognizable. `missing_geo_names` (channel names, e.g. from
    CodeplugChannelsWorker's own channels-with-no-known-coordinates list) are listed in a
    small fixed corner box instead - not tied to any real position, so there's nothing to
    plot for them on the map itself; omitted entirely (no empty box) when there are none.
    `alphabetical_zone_names` are the final generated country/prefix (`#`) zones and are
    likewise shown in a corner box only after a codeplug build has produced them.

    `labeled_repeater_names` (default None, meaning "follow `show_repeater_labels` for all
    of them" - every other caller's own simple all-or-nothing behavior, unchanged) restricts
    labeling to just the `repeater_markers` whose own name is in this set when given -
    CodeplugChannelsMapPanel's own independent "Kanalnamen anzeigen" filter can this way
    label a stricter subset than "Kanäle anzeigen" is currently showing (e.g. show every
    codeplug channel but only label the geo-zone ones, decluttering without hiding anything).
    `background_repeaters` ([(callsign, lat, lon), ...], default None) are drawn as small
    gray dots, always unlabeled and never counted toward the initial zoom/pan fit (context
    only - a distant one showing up here shouldn't zoom the map out past the point the
    actually-relevant zones/channels are recognizable) - CodeplugChannelsMapPanel's own
    "Alle" channel filter uses this for repeaters that exist but didn't end up in the
    codeplug at all.

    `repeater_markers` entries may be a plain (label, lat, lon) 3-tuple (every caller besides
    CodeplugChannelsMapPanel), a (label, lat, lon, mode, network) 5-tuple, or (only
    CodeplugChannelsMapPanel, via CodeplugChannelsWorker.run()'s own `result`) a
    (label, lat, lon, mode, network, callsign, freq_display) 7-tuple. The mode/network form
    colors its FILL by the exact mode/network combination; a marker whose own (lat, lon) is
    one of `zones`' own roaming-zone member coordinates (an "is_roaming" entry's "points" -
    see config_gui._roaming_zones_to_map_payload()) gets a bold ROAMING_MEMBER_OUTLINE_COLOR
    ring regardless of mode, so both pieces of information stay visible on the same marker
    at once. A small fixed-position legend (mode/network colors actually present among
    `repeater_markers`, plus the roaming-outline swatch if any zone is roaming) is drawn
    automatically whenever there's anything to explain - omitted (like the missing-geo box)
    when there isn't. Every marker also gets a hover tooltip (Leaflet bindTooltip(), shown on
    mouseover) with whatever of callsign/freq_display/mode/network it actually has -
    explicitly requested: "bei mouseover ein Relay in der Karte Rufzeichen, Frequenz, Mode
    und Netzwerk anzeigen in einem Popup" - falling back to the bare label (`entry[0]`) when
    no callsign was given, so even a plain 3-tuple caller still gets a minimal tooltip.

    `initial_view` ((lat, lon, zoom), default None) makes the page open at that exact view
    instead of auto-fitting to `bounds` - explicitly for a caller re-rendering this same map
    after a change that shouldn't move the view at all (e.g. toggling labels on/off), by
    reading the previous page's own `map.getCenter()`/`map.getZoom()` first and passing them
    back in here. Every other caller (a genuinely new zone/channel selection, where fitting
    to the new content is exactly the point) leaves this at None."""
    provider = TILE_PROVIDERS.get(provider_name, TILE_PROVIDERS["OpenStreetMap"])
    repeater_markers = repeater_markers or []
    missing_geo_names = missing_geo_names or []
    alphabetical_zone_names = alphabetical_zone_names or []
    if missing_geo_names:
        items_html = "".join(f"<li>{html.escape(name)}</li>" for name in missing_geo_names)
        missing_geo_box_html = (
            f'<div id="cpgen-missing-geo"><strong>Ohne Geoposition ({len(missing_geo_names)})</strong>'
            f"<ul>{items_html}</ul></div>"
        )
    else:
        missing_geo_box_html = ""
    if alphabetical_zone_names:
        items_html = "".join(f"<li>{html.escape(name)}</li>" for name in alphabetical_zone_names)
        alphabetical_zones_box_html = (
            f'<div id="cpgen-alphabetical-zones"><strong>Alphabetische Zonen '
            f'({len(alphabetical_zone_names)})</strong><ul>{items_html}</ul></div>'
        )
    else:
        alphabetical_zones_box_html = ""

    roaming_coords = {
        tuple(point) for zone in zones if zone.get("is_roaming") for point in zone.get("points") or []
    }
    marker_colors = _mode_network_colors(repeater_markers)
    marker_text_colors = {key: _contrasting_text_color(color) for key, color in marker_colors.items()}
    legend_rows = "".join(
        f'<li><span class="cpgen-legend-swatch" style="background:'
        f'{html.escape(color)}"></span>{html.escape(key)}</li>'
        for key, color in marker_colors.items()
    )
    if roaming_coords:
        legend_rows += (
            f'<li><span class="cpgen-legend-swatch" style="background:#ffffff;border-color:'
            f'{ROAMING_MEMBER_OUTLINE_COLOR};border-width:3px"></span>In Roaming-Zone</li>'
        )
    if any(len(entry) > 7 and entry[7] for entry in repeater_markers):
        legend_rows += (
            '<li><span class="cpgen-legend-swatch" style="background:#bbbbbb;border-radius:0">'
            '</span>Geschätzter Standort (Ort geokodiert)</li>'
        )

    # A second legend section explaining every distinct zone OUTLINE style the JS below
    # (the zones.forEach() block) can actually draw - only ever previously explained by the
    # marker legend above, which says nothing about zone lines at all. Each entry is a
    # rough CSS approximation of that same JS block's own weight/dashArray/color choice (a
    # <span> border can't reproduce an exact Leaflet dashArray rhythm, only convey "thin
    # dashed" vs "thick dashed" vs "orange dotted"); the real map itself still draws the
    # precise version. Only ever shown for a kind actually present among `zones` - same
    # "omit what doesn't apply" reasoning as every other box on this map.
    has_scan_list_zone = any(zone.get("is_scan_list") for zone in zones)
    has_roaming_zone = any(zone.get("is_roaming") for zone in zones)
    has_gps_roaming_zone = any(zone.get("is_gps_roaming") for zone in zones)
    has_dok_voronoi_zone = any(zone.get("is_dok_voronoi") for zone in zones)
    has_dok_distrikt_zone = any(zone.get("is_dok_distrikt") for zone in zones)
    has_normal_zone = any(
        not (
            zone.get("is_scan_list") or zone.get("is_roaming") or zone.get("is_gps_roaming")
            or zone.get("is_dok_voronoi") or zone.get("is_dok_distrikt")
        )
        for zone in zones
    )
    zone_line_rows = ""
    if has_normal_zone:
        zone_line_rows += '<li><span class="cpgen-legend-line" style="border-top-style:dashed"></span>Zone</li>'
    if has_scan_list_zone:
        zone_line_rows += (
            '<li><span class="cpgen-legend-line" style="border-top-style:dashed;'
            'border-top-width:4px"></span>Scan-Liste (dickerer Umriss)</li>'
        )
    if has_roaming_zone:
        zone_line_rows += (
            '<li><span class="cpgen-legend-line" style="border-top-color:#ff6600;'
            'border-top-style:dotted"></span>Roaming-Zone</li>'
        )
    if has_gps_roaming_zone:
        zone_line_rows += (
            f'<li><span class="cpgen-legend-line" style="border-top-color:{_DOK_ZONE_GPS_ROAMING_COLOR};'
            'border-top-style:solid"></span>GPS-Roaming-Zone (echter Geofence-Kreis)</li>'
        )
    if has_dok_voronoi_zone or has_dok_distrikt_zone:
        dok_label = (
            "DOK-/Distrikt-Voronoi-Zone" if has_dok_voronoi_zone and has_dok_distrikt_zone
            else "DOK-Voronoi-Zone" if has_dok_voronoi_zone else "Distrikt-Voronoi-Zone"
        )
        zone_line_rows += (
            f'<li><span class="cpgen-legend-line" style="border-top-style:dashed"></span>{dok_label}</li>'
        )

    legend_sections = []
    if legend_rows:
        legend_sections.append(f"<strong>Relais</strong><ul>{legend_rows}</ul>")
    if zone_line_rows:
        legend_sections.append(f"<strong>Zonen</strong><ul>{zone_line_rows}</ul>")
    legend_box_html = f'<div id="cpgen-legend">{"".join(legend_sections)}</div>' if legend_sections else ""

    zone_payloads = []
    bounds_points: list[tuple[float, float]] = []
    # Colors are assigned per "color_key" (defaults to the zone's own name - see
    # _geo_zones_to_map_payload()), in first-seen order, not per zone index - a caller can
    # still make several `zones` entries share one color via a shared color_key, but nothing
    # currently does; each piece of an auto-split geo-zone gets its own distinct color (see
    # config_gui.py's own _apply_geo_zone_adjustments_to_payload()) so the pieces read as
    # separate, distinguishable shapes rather than blurring into one same-colored blob.
    color_by_key: dict[str, str] = {}
    for zone in zones:
        points = zone["points"]
        radius_km = zone.get("radius_km") or 0
        hulls_latlon: list[list[tuple[float, float]]] = []
        if zone.get("cell_polygon"):
            # A real, already-computed geometric shape (an OV Voronoi zone's own
            # tessellation cell, or a Distrikt zone's own UNION of its member OVs' cells -
            # see codeplug._dok_voronoi_zones_to_map_payload()) - already a list of one or
            # more polygons, used directly as this zone's own "hulls" rather than computed
            # from points/radius_km below, since there's nothing to compute here: this
            # already IS the zone's real outline(s), not an approximation of one.
            hulls_latlon = zone["cell_polygon"]
        elif len(points) >= 1 and radius_km > 0:
            spec = GeoZoneSpec(name="", mode=zone.get("mode", "area"), radius_km=radius_km, points=points)
            hulls_xy, origin_lat, origin_lon = _geo_zone_hulls(spec)
            hulls_latlon = [[_xy_to_latlon(x, y, origin_lat, origin_lon) for x, y in hull] for hull in hulls_xy]
        color_key = zone.get("color_key") or zone.get("name", "")
        if color_key not in color_by_key:
            color_by_key[color_key] = ZONE_COLORS[len(color_by_key) % len(ZONE_COLORS)]
        # Where this zone's own permanent name label sits. An OV/Distrikt Voronoi zone
        # carries its own fixed "label_anchor" (codeplug._dok_voronoi_zones_to_map_payload(),
        # codeplug.Codeplug.dok_voronoi_zone_label_points/dok_distrikt_zone_label_points) -
        # always genuinely within Germany, since it's anchored to a real Ortsverband's own
        # geocoded site rather than its member repeaters - and that always wins when
        # present, even over a real hull average: a repeater's own nearest-Ortsverband/
        # Distrikt assignment has no distance cutoff at all, so if a member repeater is
        # itself from a wholly different, far-away country configured alongside Germany, an
        # hull built from real member points could include - and be skewed toward - that
        # foreign coordinate too (see codeplug._assign_nearest_site()'s own docstring).
        # Every other zone kind (geo-zones, roaming zones) still uses the average of its own
        # hull outline (the actual coverage area, so the label lands somewhere visibly
        # inside it even for an oddly-shaped multi-point "waypoints" capsule), or, with no
        # hull at all, the average of its own points.
        if zone.get("label_anchor"):
            label_point = list(zone["label_anchor"])
        else:
            label_source = [p for hull in hulls_latlon for p in hull] or points
            label_point = [
                sum(p[0] for p in label_source) / len(label_source), sum(p[1] for p in label_source) / len(label_source),
            ] if label_source else None
        zone_payloads.append({
            "name": zone.get("name", ""),
            "points": [[lat, lon] for lat, lon in points],
            "radiusMeters": radius_km * 1000,
            "hulls": [[[lat, lon] for lat, lon in hull] for hull in hulls_latlon],
            "color": color_by_key[color_key],
            "isScanList": bool(zone.get("is_scan_list", False)),
            "isRoaming": bool(zone.get("is_roaming", False)),
            "isGpsRoaming": bool(zone.get("is_gps_roaming", False)),
            "isDokVoronoi": bool(zone.get("is_dok_voronoi", False)),
            "isDokDistrikt": bool(zone.get("is_dok_distrikt", False)),
            "editName": zone.get("source_geo_zone", zone["name"] if not any(
                zone.get(flag) for flag in
                ("is_roaming", "is_gps_roaming", "is_dok_voronoi", "is_dok_distrikt")
            ) else None),
            "labelPoint": label_point,
            "note": zone.get("note", ""),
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
    border: 1px solid #888; border-radius: 3px;
    padding: 1px 4px; font-size: 11px; font-weight: 600; color: #222;
  }}
  .cpgen-zone-label {{
    background: rgba(255, 255, 255, 0.8); border-radius: 3px; padding: 1px 5px;
    font-size: 12px; font-weight: 700; color: #222; white-space: nowrap;
    text-shadow: 0 0 3px #fff, 0 0 3px #fff;
  }}
  #cpgen-missing-geo {{
    position: fixed; right: 8px; bottom: 8px; z-index: 1000; max-width: 240px;
    max-height: 40%; overflow-y: auto; background: rgba(255, 255, 255, 0.92);
    border: 1px solid #888; border-radius: 4px; padding: 6px 8px; font-size: 11px;
    color: #222; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.3);
  }}
  #cpgen-missing-geo strong {{ display: block; margin-bottom: 4px; }}
  #cpgen-missing-geo ul {{ margin: 0; padding-left: 16px; }}
  #cpgen-alphabetical-zones {{
    position: fixed; right: 8px; top: 8px; z-index: 1000; max-width: 260px;
    max-height: 40%; overflow-y: auto; background: rgba(255, 255, 255, 0.92);
    border: 1px solid #888; border-radius: 4px; padding: 6px 8px; font-size: 11px;
    color: #222; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.3);
  }}
  #cpgen-alphabetical-zones strong {{ display: block; margin-bottom: 4px; }}
  #cpgen-alphabetical-zones ul {{ margin: 0; padding-left: 16px; }}
  #cpgen-legend {{
    position: fixed; left: 8px; bottom: 8px; z-index: 1000; max-width: 220px;
    background: rgba(255, 255, 255, 0.92); border: 1px solid #888; border-radius: 4px;
    padding: 6px 8px; font-size: 11px; color: #222; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.3);
  }}
  #cpgen-legend strong {{ display: block; margin-bottom: 4px; }}
  #cpgen-legend strong:not(:first-child) {{ margin-top: 6px; }}
  #cpgen-legend ul {{ margin: 0; padding-left: 0; list-style: none; }}
  #cpgen-legend li {{ display: flex; align-items: center; gap: 6px; padding: 1px 0; }}
  .cpgen-legend-swatch {{
    display: inline-block; width: 11px; height: 11px; border-radius: 50%;
    border: 1px solid #222; flex-shrink: 0;
  }}
  .cpgen-legend-line {{
    display: inline-block; width: 20px; height: 0; border-top: 2px solid #888;
    flex-shrink: 0;
  }}
</style>
</head><body>
<div id="map"></div>
{missing_geo_box_html}
{alphabetical_zones_box_html}
{legend_box_html}
<script>
  // Declared up here (not just where fitAllBounds() itself uses it below) so the
  // scrollWheelZoom setup right after can also see it - see initial_view's own docstring:
  // its presence means this is a same-session re-render (e.g. a labels toggle), not a
  // fresh first look, so scroll-to-zoom skips the click-to-enable step too, not just the
  // view itself - a caller preserving state across setHtml()'s own full page reload this
  // way means the user was already actively using this map, not passively scrolling past it.
  var initialView = {json.dumps(list(initial_view) if initial_view else None)};
  var map = L.map('map', {{scrollWheelZoom: !!initialView}}).setView({json.dumps(list(center))}, {zoom});
  L.tileLayer({json.dumps(provider["url"])}, {{
    attribution: {json.dumps(provider["attribution"])},
    subdomains: {json.dumps(provider["subdomains"])},
    maxZoom: 19
  }}).addTo(map);
  // Mouse-wheel zoom is off until the map is clicked, so scrolling the surrounding window
  // doesn't accidentally zoom the map when the cursor happens to pass over it - unless
  // initialView already turned it on above (see that declaration's own comment).
  map.on('click', function() {{ map.scrollWheelZoom.enable(); }});
  map.getContainer().addEventListener('mouseleave', function() {{ map.scrollWheelZoom.disable(); }});
  var bounds = [];
  // Points/hulls belonging to a zone's own SOURCE shape only (excludes isRoaming/
  // isGpsRoaming, whose own "points"/hulls are the coverage-area outline derived from
  // member repeaters or a configured geofence, not that zone's own geographic extent - see
  // this function's own docstring) - fitSourceZones() below, CodeplugChannelsMapPanel's own
  // "Geografische Ausdehnung der Ausgangszone" button.
  var sourceZoneBounds = [];
  // Every repeater marker actually drawn on the map right now (both real codeplug/zone
  // channels and, when shown, the gray "not in codeplug" background ones) - fitAllRepeaters()
  // below, CodeplugChannelsMapPanel's own "Alle Relais auf der Karte" button.
  var zoneLabelPoints = [];
  var allRepeaterLayers = [];
  // Only the real codeplug-channel markers (never the gray "not in codeplug" background
  // ones, regardless of whether "Kanäle anzeigen" currently shows them at all) -
  // fitChannelRepeaters() below, CodeplugChannelsMapPanel's own "Kanäle im Codeplug" button.
  var channelRepeaterLayers = [];

  function bindZoneEdit(layer, zone) {{
    if ({json.dumps(editable_zones)} && zone.editName !== null) {{
      layer.on('contextmenu', function(e) {{
        L.DomEvent.stop(e.originalEvent);
        document.title = 'cpgen-edit-zone:' + JSON.stringify([zone.editName, Date.now()]);
      }});
    }}
    return layer;
  }}
  var zones = {json.dumps(zone_payloads)};
  zones.forEach(function(zone) {{
    var pointTooltipSuffix = zone.note ? ('<br>' + zone.note) : '';
    // A scan-list zone (see codeplug.SCAN_LIST_NAME_MARKER/GeneratedZone.scan_list)
    // gets a noticeably thicker outline than a normal zone's, everywhere that zone draws a
    // line - the point circle, its own radius circle, the route polyline and the hull. A
    // roaming zone (config_gui._roaming_zones_to_map_payload()) has no shape of its own at
    // all - its "points" are just its member repeaters' own coordinates, fed through the
    // same circle+hull renderer purely to get a coverage-area outline. An OV Voronoi or
    // Distrikt zone (codeplug._dok_voronoi_zones_to_map_payload(), called once per kind)
    // DOES have a real shape - its own Voronoi cell polygon (or, for a Distrikt zone, the
    // union of its member OVs' own cells - several polygons under one "cell_polygon" list),
    // already computed in Python and passed through as "cell_polygon" (Python side, above)
    // rather than derived here - "points" for one of these is simply empty, nothing to draw
    // a marker/circle for either way. All three kinds skip the per-point marker/radius-circle
    // entirely either way,
    // drawing only the hull outline. Only a roaming zone additionally forces a fixed,
    // visually distinct color (not the normal per-zone palette) - an OV/Distrikt Voronoi
    // zone keeps its own palette color, since (unlike the handful of roaming zones a
    // codeplug typically has) there can be dozens of these at once, tessellating the whole
    // map, and they read far better genuinely distinguishable from each other than all
    // sharing one color would.
    // A GPS-Roaming zone (config_gui._gps_roaming_zones_to_map_payload()) is deliberately
    // NOT hull-only, unlike roaming/OV/Distrikt above - it has exactly one real point (its
    // own circle's center) and a real radiusMeters already set, so the plain marker+circle
    // path right below already draws exactly its real geofence circle, with no separate
    // hull/polyline logic needed at all.
    var isHullOnly = zone.isRoaming || zone.isDokVoronoi || zone.isDokDistrikt;
    var circleWeight = zone.isScanList ? 5 : 2;
    var lineWeight = zone.isScanList ? 6 : 3;
    var color = zone.isRoaming ? '#ff6600' : (zone.isGpsRoaming ? '{_DOK_ZONE_GPS_ROAMING_COLOR}' : zone.color);
    // A roaming or GPS-roaming zone's own "points"/hulls are a coverage-area outline (member
    // repeaters' own coordinates, or a configured geofence circle) - not that zone's real
    // geographic extent - so neither counts toward sourceZoneBounds (see its own comment
    // above/fitSourceZones() below).
    var isSourceZone = !zone.isRoaming && !zone.isGpsRoaming;
    if (!isHullOnly) {{
      zone.points.forEach(function(p, i) {{
        bindZoneEdit(L.circleMarker(p, {{
          radius: 10, color: '#ffffff', weight: 2, fillColor: color, fillOpacity: 1
        }}).addTo(map), zone).bindTooltip((zone.name || 'Punkt') + ' ' + (i + 1) + pointTooltipSuffix);
        if (zone.radiusMeters > 0) {{
          var circle = L.circle(p, {{
            radius: zone.radiusMeters, color: color, weight: circleWeight, fillColor: color, fillOpacity: 0.12
          }}).addTo(map);
          bindZoneEdit(circle, zone);
          if (zone.note) {{ circle.bindTooltip(zone.name + '<br>' + zone.note); }}
        }}
        bounds.push(p);
        if (isSourceZone) {{ sourceZoneBounds.push(p); }}
      }});
      if (zone.points.length >= 2) {{
        var polyline = L.polyline(zone.points, {{color: color, weight: lineWeight, dashArray: '4 6'}}).addTo(map);
        bindZoneEdit(polyline, zone);
        if (zone.note) {{ polyline.bindTooltip(zone.name + '<br>' + zone.note); }}
      }}
    }} else {{
      zone.points.forEach(function(p) {{ bounds.push(p); if (isSourceZone) {{ sourceZoneBounds.push(p); }} }});
    }}
    zone.hulls.forEach(function(h) {{
      var isDokOrDistrikt = zone.isDokVoronoi || zone.isDokDistrikt;
      var hullWeight = zone.isRoaming ? 4 : (isDokOrDistrikt ? 3 : lineWeight);
      var hullDash = zone.isRoaming ? '2 8' : (isDokOrDistrikt ? '6 4' : '8 5');
      var hullOpacity = zone.isRoaming ? 0.05 : (isDokOrDistrikt ? 0.06 : 0.1);
      var hull = L.polygon(h, {{color: color, weight: hullWeight, dashArray: hullDash, fillColor: color, fillOpacity: hullOpacity}}).addTo(map);
      bindZoneEdit(hull, zone);
      if (zone.note) {{ hull.bindTooltip(zone.name + '<br>' + zone.note); }}
      h.forEach(function(p) {{ bounds.push(p); if (isSourceZone) {{ sourceZoneBounds.push(p); }} }});
    }});
    // A permanent, always-visible zone-name label (not just a hover tooltip) - every zone
    // gets one, not just scan-list ones, so the map reads clearly even with several zones
    // shown at once. An invisible (radius 0, opacity 0) circleMarker as the tooltip's own
    // anchor, same as every other point marker in this function - not L.marker's own
    // default icon, which needs an external image QWebEngineView doesn't reliably resolve
    // (see this function's own docstring).
    if (zone.labelPoint && zone.name) {{
      zoneLabelPoints.push({{point: zone.labelPoint, name: zone.name}});
      L.circleMarker(zone.labelPoint, {{radius: 0, opacity: 0, fillOpacity: 0, interactive: false}})
        .addTo(map)
        .bindTooltip(zone.name, {{permanent: true, direction: 'center', className: 'cpgen-zone-label', opacity: 1}});
    }}
  }});

  var repeaters = {json.dumps([
      [
        entry[0], entry[1], entry[2], entry[3] if len(entry) > 3 else None,
        entry[4] if len(entry) > 4 else None, tuple(entry[1:3]) in roaming_coords,
        entry[5] if len(entry) > 5 else None, entry[6] if len(entry) > 6 else None,
        bool(entry[7]) if len(entry) > 7 else False,
      ]
      for entry in repeater_markers
  ])};
  var modeNetworkColors = {json.dumps(marker_colors)};
  var modeNetworkTextColors = {json.dumps(marker_text_colors)};
  var modeFallbackColor = {json.dumps(REPEATER_MODE_FALLBACK_COLOR)};
  var roamingOutlineColor = {json.dumps(ROAMING_MEMBER_OUTLINE_COLOR)};
  var labeledNames = {json.dumps(sorted(labeled_repeater_names)) if labeled_repeater_names is not None else "null"};
  var repeaterEntries = [];
  var allMarkerEntries = [];
  var fitToZonesOnly = {json.dumps(fit_to_zones_only)};
  repeaters.forEach(function(r) {{
    var mode = r[3], network = r[4], isRoamingMember = r[5];
    var colorKey = network ? (mode + ' / ' + network) : mode;
    var fillColor = colorKey ? (modeNetworkColors[colorKey] || modeFallbackColor) : '#ffb400';
    var textColor = colorKey ? (modeNetworkTextColors[colorKey] || '#ffffff') : '#000000';
    // A roaming-zone member gets a bold, distinct outline instead of the usual thin dark
    // one - fill color stays mode/network-based, so both facts stay visible on the same marker.
    var marker;
    if (r[8]) {{
      // Estimated location (geocoded city, no source gave coordinates): a square instead of
      // a circle. A divIcon (plain CSS box, no image file) keeps the L.marker API
      // (getLatLng/setLatLng/bindTooltip) the rest of this page relies on.
      var border = isRoamingMember ? ('3px solid ' + roamingOutlineColor) : '1px solid #222222';
      marker = L.marker([r[1], r[2]], {{
        icon: L.divIcon({{
          className: '', iconSize: [11, 11], iconAnchor: [5.5, 5.5],
          html: '<div style="width:11px;height:11px;box-sizing:border-box;background:' +
                fillColor + ';border:' + border + '"></div>'
        }}),
        keyboard: false
      }}).addTo(map);
    }} else {{
      marker = L.circleMarker([r[1], r[2]], {{
        radius: 5,
        color: isRoamingMember ? roamingOutlineColor : '#222222',
        weight: isRoamingMember ? 3 : 1,
        fillColor: fillColor, fillOpacity: 1
      }}).addTo(map);
    }}
    // Mouseover info popup (Rufzeichen/Frequenz/Mode/Netzwerk) - explicitly requested.
    // r[6]/r[7] (callsign/frequency display) are only present for CodeplugChannelsMapPanel's
    // own 7-element marker tuples (see CodeplugChannelsWorker.run()'s own `result` list) -
    // every other caller's plain 3-tuple still gets a tooltip here, just a shorter one with
    // only whatever it actually has (mode/network, or nothing beyond the bare name).
    var callsign = r[6], freqDisplay = r[7];
    var tooltipLines = [];
    if (callsign) {{ tooltipLines.push('<b>' + callsign + '</b>'); }}
    else {{ tooltipLines.push('<b>' + r[0] + '</b>'); }}
    if (freqDisplay) {{ tooltipLines.push(freqDisplay); }}
    if (mode) {{ tooltipLines.push(network ? (mode + ' / ' + network) : mode); }}
    marker.bindTooltip(tooltipLines.join('<br>'));
    allMarkerEntries.push({{marker: marker}});
    allRepeaterLayers.push(marker);
    channelRepeaterLayers.push(marker);
    // labeledNames === null means "no per-marker restriction, follow show_repeater_labels
    // for everyone" (every caller besides CodeplugChannelsMapPanel) - otherwise only a
    // marker whose own name is in that set is offered up for labeling at all.
    if (labeledNames === null || labeledNames.indexOf(r[0]) !== -1) {{
      repeaterEntries.push({{marker: marker, text: r[0], color: fillColor, textColor: textColor}});
    }}
    if (!fitToZonesOnly) {{ bounds.push([r[1], r[2]]); }}
  }});

  // Repeaters that exist but didn't end up in the codeplug at all - small, gray, always
  // unlabeled, never part of the initial zoom/pan fit (see this function's own docstring).
  var backgroundRepeaters = {json.dumps(
      [[callsign, lat, lon] for callsign, lat, lon in (background_repeaters or [])]
  )};
  backgroundRepeaters.forEach(function(r) {{
    var bgMarker = L.circleMarker([r[1], r[2]], {{
      radius: 4, color: '#888888', weight: 1, fillColor: '#bbbbbb', fillOpacity: 0.8
    }}).addTo(map).bindTooltip(r[0]);
    allRepeaterLayers.push(bgMarker);
  }});

  // Repeaters genuinely co-located (e.g. DMR+FM on the same mast, or a rx/tx-swapped pair
  // sharing one real site) draw as perfectly stacked circleMarkers with no way to tell
  // there's more than one - spread each such group into a small ring in screen-pixel space
  // (so the separation looks the same at every zoom level) before labels get placed, so a
  // label anchors to its own marker's final, separated position rather than the original
  // shared spot. Grouped by rounded lat/lon (~1m precision) rather than exact equality -
  // still tight enough to never merge two genuinely distinct nearby repeaters.
  function declutterCoincidentMarkers(entries) {{
    var groups = {{}};
    entries.forEach(function(entry) {{
      var latlng = entry.marker.getLatLng();
      var key = latlng.lat.toFixed(5) + ',' + latlng.lng.toFixed(5);
      (groups[key] = groups[key] || []).push(entry);
    }});
    Object.keys(groups).forEach(function(key) {{
      var group = groups[key];
      if (group.length < 2) {{ return; }}
      var center = map.latLngToLayerPoint(group[0].marker.getLatLng());
      var spreadRadius = 4 + 2 * group.length;
      group.forEach(function(entry, i) {{
        var angle = (2 * Math.PI * i) / group.length - Math.PI / 2;
        var point = L.point(
          center.x + spreadRadius * Math.cos(angle), center.y + spreadRadius * Math.sin(angle)
        );
        entry.marker.setLatLng(map.layerPointToLatLng(point));
      }});
    }});
  }}

  // Greedy label placement, same idea as the PDF map (codeplug_pdf.py): longest labels go
  // first, each tries positions on both sides of its marker at growing vertical distances
  // and takes the first rectangle that overlaps nothing (other labels, ALL marker dots, zone
  // name labels - each padded so there's breathing room); when nothing is free, the
  // candidate with the smallest overlap area wins. Runs in screen pixels, so it has to run
  // after Leaflet knows the real projection (see the whenReady()/fitBounds() ordering
  // below). A leader line is drawn whenever the label moved off its default spot.
  function placeRepeaterLabels(entries) {{
    var pad = 3;
    var obstacles = [];
    allMarkerEntries.forEach(function(e) {{
      var p = map.latLngToLayerPoint(e.marker.getLatLng());
      obstacles.push({{left: p.x - 7, top: p.y - 7, right: p.x + 7, bottom: p.y + 7}});
    }});
    zoneLabelPoints.forEach(function(z) {{
      var p = map.latLngToLayerPoint(z.point);
      var w = z.name.length * 6.5 + 14;
      obstacles.push({{left: p.x - w / 2, top: p.y - 11, right: p.x + w / 2, bottom: p.y + 11}});
    }});
    var placedRects = [];
    function overlapArea(r, o) {{
      var w = Math.min(r.right, o.right) - Math.max(r.left, o.left);
      var h = Math.min(r.bottom, o.bottom) - Math.max(r.top, o.top);
      return (w > 0 && h > 0) ? w * h : 0;
    }}
    var order = entries.slice().sort(function(a, b) {{ return b.text.length - a.text.length; }});
    order.forEach(function(entry) {{
      var base = map.latLngToLayerPoint(entry.marker.getLatLng());
      var textWidth = Math.max(28, entry.text.length * 6.5 + 8);
      var textHeight = 18;
      var candidates = [];
      var steps = [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6];
      steps.forEach(function(k) {{
        candidates.push([12, k * 20]);
        candidates.push([-12, k * 20]);
      }});
      var best = null;
      for (var i = 0; i < candidates.length; i++) {{
        var offset = candidates[i];
        var left = offset[0] >= 0 ? base.x + offset[0] : base.x + offset[0] - textWidth;
        var top = base.y + offset[1] - textHeight / 2;
        var rect = {{left: left - pad, top: top - pad, right: left + textWidth + pad, bottom: top + textHeight + pad}};
        var overlap = 0;
        placedRects.forEach(function(o) {{ overlap += overlapArea(rect, o); }});
        obstacles.forEach(function(o) {{ overlap += overlapArea(rect, o); }});
        if (best === null || overlap < best.overlap) {{
          best = {{overlap: overlap, offset: offset, rect: rect}};
        }}
        if (overlap === 0) {{ break; }}
      }}
      var chosen = best.offset;
      placedRects.push(best.rect);
      // The point color fills the label too; black/white text is precomputed in Python from
      // that exact shared palette color, so Leaflet and the PDF use the same contrast rule.
      entry.marker.bindTooltip('<span style="color:' + entry.textColor + '">' + entry.text + '</span>', {{
        permanent: true, direction: (chosen[0] >= 0 ? 'right' : 'left'),
        offset: L.point(chosen[0], chosen[1]), className: 'cpgen-repeater-label'
      }});
      var tooltipElement = entry.marker.getTooltip() ? entry.marker.getTooltip().getElement() : null;
      if (tooltipElement) {{
        tooltipElement.style.borderColor = entry.color;
        tooltipElement.style.borderWidth = '2px';
        tooltipElement.style.backgroundColor = entry.color;
      }}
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
  // (initialView itself is declared up near the map's own construction - see there.)
  function fitAllBounds() {{
    // A caller re-rendering after a change that shouldn't move the view (see this
    // function's own docstring on initial_view) sets the exact previous center/zoom
    // instead of re-fitting to content - still needs invalidateSize() first for the same
    // not-yet-final-container-size reason as the bounds-fitting path below.
    if (initialView) {{
      map.invalidateSize();
      map.setView([initialView[0], initialView[1]], initialView[2]);
    }} else if (bounds.length > 0) {{
      map.invalidateSize();
      map.fitBounds(bounds, {{padding: [30, 30]}});
    }}
  }}
  fitAllBounds();
  // CodeplugChannelsMapPanel's own explicit zoom buttons - "Geografische Ausdehnung der
  // Ausgangszone" / "Alle Relais auf der Karte", called via runJavaScript() from Python.
  // Harmless no-ops (nothing to fit) for every other caller of this same map template.
  function fitSourceZones() {{
    if (sourceZoneBounds.length > 0) {{ map.fitBounds(sourceZoneBounds, {{padding: [30, 30]}}); }}
  }}
  function fitAllRepeaters() {{
    if (allRepeaterLayers.length > 0) {{
      map.fitBounds(allRepeaterLayers.map(function(m) {{ return m.getLatLng(); }}), {{padding: [30, 30]}});
    }}
  }}
  function fitChannelRepeaters() {{
    if (channelRepeaterLayers.length > 0) {{
      map.fitBounds(channelRepeaterLayers.map(function(m) {{ return m.getLatLng(); }}), {{padding: [30, 30]}});
    }}
  }}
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
  // When labeledNames restricts labeling per-marker, that already fully decides who gets
  // one - show_repeater_labels only still gates the all-or-nothing case every other caller
  // uses (labeledNames === null).
  var shouldPlaceLabels = labeledNames !== null || {json.dumps(show_repeater_labels)};
  // Decluttering needs the map's real projection (map.latLngToLayerPoint()), same reason
  // placeRepeaterLabels() itself has to wait for whenReady()/a tick - and must run BEFORE
  // it, in the same callback, so a label anchors to its own marker's final, separated
  // position instead of the original (possibly stacked) one. Runs regardless of
  // shouldPlaceLabels - overlapping points are a problem even with labels off.
  map.whenReady(function() {{
    setTimeout(function() {{
      declutterCoincidentMarkers(allMarkerEntries);
      if (repeaterEntries.length > 0 && shouldPlaceLabels) {{ placeRepeaterLabels(repeaterEntries); }}
    }}, 0);
  }});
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
MANUFACTURERS = ["Anytone", "OpenGD77", "Hytera"]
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


def _hytera_models() -> list[str]:
    import hytera

    return sorted(hytera.HYTERA_MODELS)


def _models_for_manufacturer(manufacturer: str) -> list[str]:
    """Shared by CodeplugWidget._refresh_models() and NewCodeplugWizard's own identity
    page, so the two never drift apart on which model list a manufacturer maps to."""
    if manufacturer == "Anytone":
        return _anytone_models()
    if manufacturer == "Hytera":
        return _hytera_models()
    return _opengd77_models()


# --------------------------------------------------------------------------------------
# YAML load/save
# --------------------------------------------------------------------------------------


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.load(handle, Loader=yaml.CSafeLoader if hasattr(yaml, "CSafeLoader") else yaml.SafeLoader)
    return decrypt_secret_fields(data) if isinstance(data, dict) else {}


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
        yaml.safe_dump(encrypt_secret_fields(data), handle, allow_unicode=True, sort_keys=False)


def config_snapshot_diff(saved: dict[str, Any] | None, current: dict[str, Any]) -> str:
    """Render the same snapshots used by dirty tracking without exposing API credentials."""
    def display_copy(data: dict[str, Any] | None) -> dict[str, Any]:
        result = copy.deepcopy(data or {})
        for section in ("repeaterbook", "repeatermap", "radioid", "geoapi_world"):
            values = result.get(section)
            if not isinstance(values, dict):
                continue
            for key in ("api_token", "api_key"):
                if key in values:
                    values[key] = "<hidden>"
        return result

    def yaml_lines(data: dict[str, Any] | None) -> list[str]:
        return yaml.safe_dump(
            display_copy(data), allow_unicode=True, sort_keys=False
        ).splitlines(keepends=True)

    return "".join(
        difflib.unified_diff(
            yaml_lines(saved),
            yaml_lines(current),
            fromfile="gespeichert",
            tofile="aktuell",
        )
    )


# Every top-level key this editor understands - see MainWindow._check_structure(), which
# offers to strip anything else out of a loaded file rather than silently dropping it the
# first time the file gets saved back out (collect() only ever reconstructs these keys).
KNOWN_TOP_LEVEL_KEYS = {
    "callsign", "cache_dir", "output_dir", "max_cache_age_days", "request_timeout",
    "user_agent_override",
    "repeaterbook", "repeatermap", "radioid", "geoapi_world", "anytone", "opengd77", "generic", "zones",
    "contacts", "talkgroups", "aprs_talkgroups", "default_talkgroup", "receive_group_list_enabled",
    "manual_channels", "codeplugs", "log_level",
    # verbose_generation_log: kept recognized (not just migrated away) so an old config file
    # that still has it doesn't trigger _check_structure()'s own "unbekannte
    # Konfigurationsbereiche" prompt - _populate()/set_values() already migrate it into
    # log_level_combo the moment the file loads, and the next Save writes only "log_level:".
    "verbose_generation_log", "expert_mode", "radiohorizon", "radiohorizon_device",
    "radiohorizon_background_enabled", "radiohorizon_background_workers",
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


class _LazyWebEngineHost(QWidget):
    """Creates an embedded browser only after its containing tab becomes visible.

    Constructing every hidden map during MainWindow.__init__ starts one Chromium renderer
    per page before the main window can paint. Besides delaying startup, packaged Windows
    builds can briefly flash those helper-process windows. One host owns the shared lazy
    lifecycle so each map user cannot drift into a different startup workaround.
    """

    def __init__(self, create_view: Callable[[], QWidget], parent=None):
        super().__init__(parent)
        self._create_view = create_view
        self._created = False
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)

    def ensure_created(self) -> None:
        if self._created:
            return
        self._created = True
        self._layout.addWidget(self._create_view())

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        # Let the containing main window paint first. Chromium startup then cannot hold the
        # whole application invisible even for the map that is selected at launch.
        QTimer.singleShot(0, self.ensure_created)


def _split_main_and_parenthetical(label: str) -> tuple[str, str]:
    """Splits e.g. "Eigene Zonen-Einstellung (statt der globalen)" into
    ("Eigene Zonen-Einstellung", "(statt der globalen)") - see OverridableSection, whose
    checkbox shows only the first part (bold), with the second in a separate, normal-weight
    QLabel right after it. `label` with no " (...)" suffix at all returns it unchanged as
    the main part, with an empty parenthetical."""
    if label.endswith(")") and " (" in label:
        idx = label.index(" (")
        return label[:idx], label[idx + 1 :]
    return label, ""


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

    def fit_to_contents(self) -> None:
        """Reserve enough horizontal space for the longest offered choice, not merely the
        currently selected one. This is done when the widget becomes visible, after callers
        have populated dynamically-filled lists such as models and map filters."""
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        # Do not let form layouts stretch each selector to the whole window width.
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setMinimumWidth(self.sizeHint().width())

    def showEvent(self, event) -> None:
        self.fit_to_contents()
        super().showEvent(event)


class MultiSelectFilterButton(QToolButton):
    """A small popup-button standing in for a "multiselect combo box" - Qt has no built-in
    one, so this uses the standard trick: a QMenu whose one "item" is a QWidgetAction
    wrapping a checkable QListWidget, rather than individual QAction entries (which would
    close the menu on every single click, exactly the opposite of what a multiselect needs).
    The button's own text summarizes the current selection - every checked option's own
    label joined by ", ", or "(keine)" if none are checked - used by
    CodeplugChannelsMapPanel for its "Kanäle anzeigen"/"Kanalnamen anzeigen" filters (see
    FILTER_GEO_ZONE etc.).

    `options` is a list of (key, label) pairs - `key` is the STABLE identity every
    selected()/set_selected()/set_option_enabled() call actually works with (and what
    CodeplugChannelsMapPanel's own `self.FILTER_GEO_ZONE in tiers`-style checks compare
    against), `label` is only ever what's shown on screen. Kept separate specifically so
    `label` can be a `tr()`-translated string without ever touching the stable key every
    caller's own comparison logic already depends on - same "translate the label, never
    the value it's keyed by" rule as every stored config value/combo elsewhere in this
    project's i18n migration (see DECISIONS.md)."""

    changed = Signal()

    def __init__(self, options: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self._options = [key for key, _label in options]
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._list = QListWidget()
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._items: dict[str, QListWidgetItem] = {}
        self._labels: dict[str, str] = {}
        for key, label in options:
            item = QListWidgetItem(label)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self._list.addItem(item)
            self._items[key] = item
            self._labels[key] = label
        self._list.itemChanged.connect(self._on_item_changed)
        menu = QMenu(self)
        action = QWidgetAction(menu)
        action.setDefaultWidget(self._list)
        menu.addAction(action)
        self.setMenu(menu)
        self._update_text()

    def _item(self, option: str) -> QListWidgetItem:
        return self._items[option]

    def _on_item_changed(self, _item: QListWidgetItem) -> None:
        self._update_text()
        self.changed.emit()

    def _update_text(self) -> None:
        selected = self.selected()
        if not selected:
            self.setText(tr("(keine)"))
        else:
            self.setText(", ".join(self._labels[option] for option in self._options if option in selected))

    def selected(self) -> set[str]:
        return {
            option for option in self._options
            if self._item(option).checkState() == Qt.CheckState.Checked
        }

    def set_selected(self, options: set[str]) -> None:
        self._list.blockSignals(True)
        for option in self._options:
            self._item(option).setCheckState(Qt.CheckState.Checked if option in options else Qt.CheckState.Unchecked)
        self._list.blockSignals(False)
        self._update_text()

    def set_option_enabled(self, option: str, enabled: bool) -> None:
        """Greys out (and, if it was checked, unchecks) `option` when its own category isn't
        available at all right now (e.g. "Roaming-Zone" with no roaming zone in the current
        build) - kept in the list rather than removed, unlike the old plain-combo-box
        behavior, so the multiselect's own shape never changes, only which options are
        currently meaningful."""
        item = self._item(option)
        if enabled:
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEnabled)
        else:
            if item.checkState() == Qt.CheckState.Checked:
                item.setCheckState(Qt.CheckState.Unchecked)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
        self._update_text()


class StringListEditor(QWidget):
    """A QListWidget-like editor for a flat list[str] (countries, bands, modes, networks,
    callsigns, ...), with Add/Edit/Remove buttons, plus Up/Down for manual reordering unless
    `sort_alphabetically` is on. `suggestions` (if given) populates an editable combo box
    when adding/editing, instead of a plain text prompt. Emits `changed` after add/edit/
    remove/reorder, for a caller that needs to react live (e.g. GeoZoneDialog's map preview)
    rather than only reading values() on demand.

    `sort_alphabetically` (default False) drops the Up/Down buttons entirely and keeps the
    list sorted after every add/edit/load instead - for a list like a Bands/Modes/Networks
    filter, where entries are a fixed, order-independent set (matching is set-membership,
    not sequence - see codeplug._filter_repeaters()) and manual reordering only adds a
    pointless extra step ("where do the new/edited value go?") with no effect on behavior.
    Order still matters (and Up/Down stays) for e.g. GeoZoneDialog's own points_editor
    (each consecutive pair becomes one route leg) or a hotspot zone's callsign list.

    Sized to fit its own current rows exactly (see _update_table_height()) rather than
    QTableWidget's own default sizeHint - a field with two or three selected bands
    shouldn't reserve the same vertical space as one with a dozen. No cap/own scrollbar
    here: every place this is used already sits inside an outer QScrollArea (ZonesEditor's
    own "Zonen (global)" tab, or CodeplugWidget itself), which takes over once the whole
    form doesn't fit."""

    changed = Signal()

    def __init__(
        self, suggestions: list[str] | None = None, add_label: str | None = None, parent=None,
        *, sort_alphabetically: bool = False,
    ):
        super().__init__(parent)
        self._suggestions = suggestions or []
        # Resolved here, not as the parameter's own default value - a default argument is
        # evaluated once, at class-definition time (config_gui.py's own import), long before
        # i18n.load_language_preference() ever runs, so tr("Wert") could never actually
        # depend on the active language if it were the literal default instead (see
        # DECISIONS.md's own entry on the identical _DOK_ROAMING_LEGEND_HTML bug).
        self._add_label = add_label if add_label is not None else tr("Wert")
        self._sort_alphabetically = sort_alphabetically

        self.table = QTableWidget(0, 1, self)
        self.table.horizontalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._update_table_height()

        add_btn = QPushButton(tr("+ Hinzufügen"))
        edit_btn = QPushButton(tr("Bearbeiten"))
        remove_btn = QPushButton(tr("Entfernen"))
        add_btn.clicked.connect(self._add)
        edit_btn.clicked.connect(self._edit)
        remove_btn.clicked.connect(self._remove)

        buttons = QHBoxLayout()
        for b in (add_btn, edit_btn, remove_btn):
            buttons.addWidget(b)
        if not self._sort_alphabetically:
            up_btn = QPushButton("↑")
            down_btn = QPushButton("↓")
            up_btn.clicked.connect(lambda: self._move(-1))
            down_btn.clicked.connect(lambda: self._move(1))
            buttons.addWidget(up_btn)
            buttons.addWidget(down_btn)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def values(self) -> list[str]:
        return [self.table.item(row, 0).text() for row in range(self.table.rowCount())]

    def set_values(self, values: list[str]) -> None:
        ordered = sorted((str(v) for v in values), key=str.casefold) if self._sort_alphabetically else values
        self.table.setRowCount(0)
        for value in ordered:
            self._append_row(str(value))

    def _append_row(self, value: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(value))
        self._update_table_height()

    def _update_table_height(self) -> None:
        """Fits self.table's own height to its current row count exactly - always at least
        one row tall, even empty, so "+ Hinzufügen" isn't floating above a literally-
        invisible table."""
        self.table.resizeRowsToContents()
        row_height = self.table.verticalHeader().defaultSectionSize()
        content_height = max(self.table.verticalHeader().length(), row_height)
        height = content_height + 2 * self.table.frameWidth()
        if self.table.height() != height:
            self.table.setFixedHeight(height)

    def _add(self) -> None:
        value = _prompt_value(self, tr("Hinzufügen"), self._add_label, self._suggestions)
        if value:
            if self._sort_alphabetically:
                self.set_values(self.values() + [value])
            else:
                self._append_row(value)
            self.changed.emit()

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        current = self.table.item(row, 0).text()
        value = _prompt_value(self, tr("Bearbeiten"), self._add_label, self._suggestions, current)
        if value:
            if self._sort_alphabetically:
                values = self.values()
                values[row] = value
                self.set_values(values)
            else:
                self.table.item(row, 0).setText(value)
            self.changed.emit()

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self._update_table_height()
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
    instead of a single narrow column - suited to a long flat list of short strings (e.g.
    countries) where StringListEditor's one-row-per-entry layout would otherwise force a
    lot of scrolling.

    Up/Down reorders the selected item within the underlying list's own index order (same
    swap-and-reselect technique as StringListEditor._move()) - the flowing grid still shows
    items in that same order (row-major across columns), so moving "up" visibly moves an
    item earlier in reading order even though it isn't a single visual column. This matters
    for "countries:" specifically: cpgen.build_codeplug_channels()'s own capacity-based
    country-dropping retry loop drops from the END of this list first, so the order here
    now directly controls which countries survive first when a codeplug is too big for its
    device.

    Sized to fit its own current content exactly (see _update_list_height()) rather than a
    fixed block - a field with only a handful of selected countries shouldn't reserve the
    same space as one with fifty. There's no cap/own scrollbar here: every place this is
    used already sits inside an outer QScrollArea (ZonesEditor's own "Zonen (global)" tab,
    or CodeplugWidget itself), which takes over once the whole form doesn't fit."""

    def __init__(self, suggestions: list[str] | None = None, add_label: str | None = None, parent=None):
        super().__init__(parent)
        self._suggestions = suggestions or []
        # See StringListEditor.__init__'s identical comment on why this is resolved here,
        # not as the parameter's own default value.
        self._add_label = add_label if add_label is not None else tr("Wert")

        self.list_widget = QListWidget(self)
        self.list_widget.setFlow(QListView.Flow.TopToBottom)
        self.list_widget.setWrapping(True)
        self.list_widget.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_widget.setUniformItemSizes(True)
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_widget.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.itemDoubleClicked.connect(lambda _item: self._edit())
        self._update_grid_size()
        self._update_list_height()

        add_btn = QPushButton(tr("+ Hinzufügen"))
        edit_btn = QPushButton(tr("Bearbeiten"))
        remove_btn = QPushButton(tr("Entfernen"))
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
        layout.addWidget(self.list_widget)
        layout.addLayout(buttons)

    def values(self) -> list[str]:
        return [self.list_widget.item(i).text() for i in range(self.list_widget.count())]

    def set_values(self, values: list[str]) -> None:
        self.list_widget.clear()
        for value in values:
            self.list_widget.addItem(str(value))
        self._update_grid_size()
        self._update_list_height()

    def _update_grid_size(self) -> None:
        """Size each cell to fit its widest text in full (suggestions and current values
        both, so the width doesn't jump around as entries are added/removed) rather than
        Qt's own default grid, which can be too narrow and clip long entries (e.g. "Bosnia
        and Herzegovina") - fewer, wider columns fit as a result, which is the point."""
        metrics = QFontMetrics(self.list_widget.font())
        texts = self._suggestions + self.values()
        widest = max((metrics.horizontalAdvance(text) for text in texts), default=80)
        self.list_widget.setGridSize(QSize(widest + 32, metrics.height() + 10))

    def _update_list_height(self) -> None:
        """Fits self.list_widget's own height to however many wrapped rows its current
        items actually flow into at the widget's own current width (see the class
        docstring/resizeEvent()/showEvent() - a wider widget fits more items per row and
        needs fewer rows, and vice versa). Computed directly from gridSize()/viewport
        width rather than via contentsSize()/doItemsLayout() (QListView only actually
        commits a relayout - and so only updates contentsSize() - during a real paint
        cycle, which hasn't necessarily happened yet right after set_values()/_add()/an
        in-code resize()), so this is accurate immediately rather than one event-loop
        iteration late. Always at least one row tall, even empty, so "+ Hinzufügen" isn't
        floating above a literally-invisible list. The equality check avoids a resize ->
        relayout -> resize feedback loop: this calculation only depends on width, which
        setFixedHeight() itself never changes, so a second call here always converges to
        the same number immediately."""
        grid = self.list_widget.gridSize()
        row_height = grid.height() or (self.list_widget.fontMetrics().height() + 10)
        column_width = grid.width() or 80
        viewport_width = max(self.list_widget.viewport().width(), column_width)
        columns = max(1, viewport_width // column_width)
        item_count = self.list_widget.count()
        rows = max(1, -(-item_count // columns))  # ceil division, at least 1 row even when empty
        height = rows * row_height + 2 * self.list_widget.frameWidth()
        if self.list_widget.height() != height:
            self.list_widget.setFixedHeight(height)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._update_list_height()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._update_list_height()

    def _add(self) -> None:
        value = _prompt_value(self, tr("Hinzufügen"), self._add_label, self._suggestions)
        if value:
            self.list_widget.addItem(value)
            self._update_grid_size()
            self._update_list_height()

    def _edit(self) -> None:
        item = self.list_widget.currentItem()
        if item is None:
            return
        value = _prompt_value(self, tr("Bearbeiten"), self._add_label, self._suggestions, item.text())
        if value:
            item.setText(value)
            self._update_grid_size()
            self._update_list_height()

    def _remove(self) -> None:
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)
            self._update_grid_size()
            self._update_list_height()

    def _move(self, delta: int) -> None:
        row = self.list_widget.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < self.list_widget.count()):
            return
        item_a, item_b = self.list_widget.item(row), self.list_widget.item(target)
        text_a, text_b = item_a.text(), item_b.text()
        item_a.setText(text_b)
        item_b.setText(text_a)
        self.list_widget.setCurrentRow(target)


class OptionalInt(QWidget):
    """A checkbox + spin box pair for an optional integer field (e.g.
    max_channels_per_zone/min_channels_to_split) - unchecked means "unset", which omits the
    key entirely from the saved YAML rather than writing a 0 or null."""

    def __init__(self, minimum: int = 0, maximum: int = 100000, parent=None):
        super().__init__(parent)
        self.checkbox = QCheckBox(tr("gesetzt"))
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
    through the side door.

    Sized to fit its own current row count exactly (see _update_table_height()), same "no
    fixed/expanding block, no own scrollbar - the outer QScrollArea every place this is used
    already sits in takes over instead" reasoning as StringListEditor - the APRS-talkgroup
    lists this powers can otherwise be as short as zero or one row, which doesn't need
    anywhere near a default-sized table's worth of space."""

    @staticmethod
    def none_value_text() -> str:
        """A function/staticmethod, not a plain class attribute - a class-body attribute is
        evaluated once at class-definition time (config_gui.py's own import), long before
        i18n.load_language_preference() ever runs, so tr() inside it could never actually
        depend on the active language (see DECISIONS.md's own entry on the identical
        _DOK_ROAMING_LEGEND_HTML/StringListEditor add_label bugs). Called both from inside
        this class and externally as KeyValueEditor.none_value_text() (see
        AprsTalkgroupsEditor's own tooltip)."""
        return tr("Aus (kein APRS)")

    def __init__(
        self,
        key_suggestions: list[str] | None = None,
        key_label: str | None = None,
        allow_none: bool = False,
        key_choices_provider=None,
        parent=None,
    ):
        super().__init__(parent)
        self._key_suggestions = key_suggestions or []
        # See StringListEditor.__init__'s identical comment on why this is resolved here,
        # not as the parameter's own default value.
        self._key_label = key_label if key_label is not None else tr("Netzwerk")
        self._allow_none = allow_none
        self._key_choices_provider = key_choices_provider

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(
            [self._key_label,
             tr("Talkgroup-ID") + (f' (oder "{self.none_value_text()}")' if allow_none else "")]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._update_table_height()

        self._add_btn = QPushButton(tr("+ Hinzufügen"))
        remove_btn = QPushButton(tr("Entfernen"))
        self._add_btn.clicked.connect(self._add)
        remove_btn.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        buttons.addWidget(self._add_btn)
        buttons.addWidget(remove_btn)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _update_table_height(self) -> None:
        """Fits self.table's own height to its current row count exactly - always at least
        one row tall, even empty, so "+ Hinzufügen" isn't floating above a literally-
        invisible table. Same technique as StringListEditor's own version."""
        self.table.resizeRowsToContents()
        row_height = self.table.verticalHeader().defaultSectionSize()
        content_height = max(self.table.verticalHeader().length(), row_height)
        height = content_height + 2 * self.table.frameWidth()
        if self.table.height() != height:
            self.table.setFixedHeight(height)

    def values(self) -> dict[str, int | None]:
        result: dict[str, int | None] = {}
        for row in range(self.table.rowCount()):
            key_item = self.table.item(row, 0)
            value_item = self.table.item(row, 1)
            if not key_item or not key_item.text().strip():
                continue
            key = key_item.text().strip()
            text = value_item.text().strip() if value_item else ""
            if self._allow_none and text.lower() == self.none_value_text().lower():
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
            display = self.none_value_text() if (self._allow_none and value is None) else str(value)
            self.table.setItem(row, 1, QTableWidgetItem(display))
        self._update_table_height()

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
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row, 0, item)

    def _add(self) -> None:
        if self._key_choices_provider is not None:
            # key_choices_provider() (e.g. MainWindow._all_known_callsigns(), or a
            # CodeplugWidget's own channels_map_panel.ensure_built()) can legitimately take
            # minutes - it runs a full, uncached Radiohorizont/terrain computation for every
            # codeplug tab whose channels haven't been computed yet. With no feedback at all
            # (the button looked identical the whole time, no busy cursor, nothing) this read
            # as "the button doesn't do anything" - confirmed live: a single such call, for a
            # Radiohorizont-heavy config, was still running many minutes later. The button
            # itself is also disabled for the duration so a second click can't start an
            # overlapping computation.
            self._add_btn.setEnabled(False)
            self._add_btn.setText(tr("Berechne…"))
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                choices = [c for c in self._key_choices_provider() if c not in self.values()]
            finally:
                QApplication.restoreOverrideCursor()
                self._add_btn.setEnabled(True)
                self._add_btn.setText(tr("+ Hinzufügen"))
            if not choices:
                QMessageBox.information(
                    self, tr("Keine Auswahl verfügbar"),
                    tr(
                        "Keine (weiteren) {key_label} verfügbar - die tatsächlichen Kanäle "
                        "wurden gerade automatisch berechnet, aber keiner passt (z.B. weil noch "
                        "keine Länder konfiguriert sind, oder schon jedes gefundene Rufzeichen "
                        "hier eingetragen ist)."
                    ).format(key_label=self._key_label),
                )
                return
            key, ok = QInputDialog.getItem(self, tr("Hinzufügen"), self._key_label, choices, 0, editable=False)
            if not ok or not key:
                return
        else:
            key = _prompt_value(self, tr("Hinzufügen"), self._key_label, self._key_suggestions)
            if not key:
                return
        row = self.table.rowCount()
        self.table.insertRow(row)
        self._set_key_item(row, key)
        self.table.setItem(row, 1, QTableWidgetItem("0"))
        self._update_table_height()

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self._update_table_height()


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

    # The two explanatory paragraphs a "+ Hinzufügen" click's own consequences aren't
    # obvious from the column headers alone - kept as staticmethods (not plain class-level
    # string constants - see KeyValueEditor.none_value_text()'s own comment on why: a
    # class-body attribute is evaluated once at config_gui.py's own import time, before
    # tr() could ever depend on the active language) so AprsTalkgroupsTab (the GLOBAL-only
    # wrapper, which has a whole dedicated main-window tab's worth of vertical room to
    # spend on them) can show them as full text, while this shared editor itself (also
    # used per-codeplug, nested inside CodeplugWidget's already-crowded section_tabs
    # alongside Zonen/Kontakte/Talkgroups) only shows a short label and keeps the full
    # explanation as a tooltip instead - same "reusable editor stays lean, only the
    # global-only wrapper adds prose" pattern TalkgroupsEditor/TalkgroupsTab already use.
    @staticmethod
    def networks_help() -> str:
        return tr(
            "Talkgroup je Netzwerk - der Standard, den jedes Relais dieses Netzwerks für "
            "sein digitales APRS verwendet. Nur DMR-Netzwerke (z.B. BrandMeister, DMR+) "
            "stehen zur Auswahl - FM-Netze wie EchoLink/AllStar/IRLP kennen kein "
            "digitales APRS. Gesetzt: Kanäle dieses Netzwerks senden APRS digital über "
            "die angegebene Talkgroup-ID. Nicht gesetzt: alle Kanäle dieses Netzwerks "
            "bekommen stattdessen analoges APRS (2m, 144.800 MHz)."
        )

    @staticmethod
    def repeaters_help() -> str:
        return tr(
            "Talkgroup je Relais - überschreibt die Netzwerk-Einstellung, wenn genau "
            "dieses Relais als APRS-Kanal für sein Netzwerk verwendet wird. Auswahl nur "
            "aus den tatsächlich generierten Kanälen (werden beim Hinzufügen bei Bedarf "
            "automatisch berechnet - kann je nach Cache einen Moment dauern), keine "
            "Freitexteingabe. \"{none_value}\" deaktiviert digitales APRS für dieses "
            "Relais, auch wenn das Netzwerk selbst eine Talkgroup konfiguriert hat."
        ).format(none_value=KeyValueEditor.none_value_text())

    def __init__(self, parent=None):
        super().__init__(parent)
        self.networks_editor = KeyValueEditor(DMR_NETWORK_SUGGESTIONS, tr("Netzwerk"))
        self.repeaters_editor = KeyValueEditor(key_label=tr("Rufzeichen"), allow_none=True)
        self.networks_editor.setToolTip(self.networks_help())
        self.repeaters_editor.setToolTip(self.repeaters_help())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(f"<b>{tr('Talkgroup je Netzwerk')}</b>"))
        layout.addWidget(self.networks_editor)
        layout.addWidget(QLabel(f"<b>{tr('Talkgroup je Relais')}</b>"))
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
        self.table.setHorizontalHeaderLabels(
            [tr("Typ"), tr("Rufzeichen / DMR-ID"), tr("Name (nur bei DMR-ID nötig)")]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)

        add_btn = QPushButton(tr("+ Hinzufügen"))
        remove_btn = QPushButton(tr("Entfernen"))
        add_btn.clicked.connect(self._add)
        remove_btn.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        buttons.addWidget(add_btn)
        buttons.addWidget(remove_btn)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        contacts_hint = QLabel(tr(
            "Rufzeichen: DMR-ID wird beim Erzeugen live bei radioid.net nachgeschlagen.\n"
            "DMR-ID: fester Eintrag ohne Nachschlagen, z.B. für ein Reflektor-Modul."
        ))
        contacts_hint.setWordWrap(True)
        layout.addWidget(contacts_hint)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _add_row(self, kind: str, value: str, name: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        combo = NoWheelComboBox()
        # userData carries the stable, untranslated identity ("callsign"/"dmr_id") that
        # values()/this method's own `kind` compare against - only the DISPLAYED text goes
        # through tr(), so switching language can never break that comparison (same
        # "translate the label, never the value it's keyed by" rule as every stored config
        # value/combo elsewhere in this migration).
        combo.addItem(tr("Rufzeichen"), "callsign")
        combo.addItem(tr("DMR-ID"), "dmr_id")
        combo.setCurrentIndex(1 if kind == "dmr_id" else 0)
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
            combo = self.table.cellWidget(row, 0)
            # Always a NoWheelComboBox - this table's own _add_row() is the only thing
            # that ever populates column 0.
            assert isinstance(combo, QComboBox)
            value_item = self.table.item(row, 1)
            name_item = self.table.item(row, 2)
            value = value_item.text().strip() if value_item else ""
            name = name_item.text().strip() if name_item else ""
            if not value:
                continue
            if combo.currentData() == "dmr_id":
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


class ContactsTab(QWidget):
    """Global "contacts:" list plus "receive_group_list_enabled" - same "editor plus one
    extra global setting" shape as TalkgroupsTab below (talkgroups_editor +
    default_talkgroup_edit), just for the contacts side.

    receive_group_list_enabled controls whether every digital channel's own "Receive Group
    List" (anytone.py)/"TG List" (opengd77.py)/"rxgroup2" (cpsprogrammer.py, Hytera) gets set
    to the "Brandmeister Pinned" receive-group list, or left empty so the radio only
    receives that channel's own configured contact - see codeplug.py's own
    Codeplug.receive_group_list_enabled docstring. Defaults checked (True), matching the
    previously-unconditional behavior - explicitly kept as the default, this is an opt-out,
    not an opt-in."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.contacts_editor = ContactsEditor()
        self.receive_group_list_check = QCheckBox(tr(
            "Gepinnte Talkgroups (\"Brandmeister Pinned\") als Receive Group List/"
            "TG List auf jedem digitalen Kanal setzen"
        ))
        self.receive_group_list_check.setChecked(True)
        self.receive_group_list_check.setToolTip(tr(
            "Aus: jeder digitale Kanal empfängt nur seinen eigenen Kontakt (kein \"Receive "
            "Group List\"/\"TG List\"-Feld gesetzt) - der Normalfall in einem von Hand "
            "gebauten Codeplug. An (Standard): jeder Kanal empfängt zusätzlich alle "
            "angepinnten Talkgroups, unabhängig vom Zeitschlitz."
        ))
        layout = QVBoxLayout(self)
        layout.addWidget(self.contacts_editor)
        layout.addWidget(self.receive_group_list_check)
        layout.addStretch(1)

    def receive_group_list_enabled(self) -> bool:
        return self.receive_group_list_check.isChecked()

    def set_receive_group_list_enabled(self, value: bool) -> None:
        self.receive_group_list_check.setChecked(bool(value))


class TalkgroupsEditor(QWidget):
    """Editor for a "talkgroups:" pin list - each row is a talkgroup ID, with an optional
    explicit name override (needed for an ID BrandMeister's own registry doesn't have,
    e.g. 7 for the local XLX-reflector module)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(
            [tr("Talkgroup-ID"), tr("Name (optional, überschreibt BrandMeister)")]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)

        add_btn = QPushButton(tr("+ Hinzufügen"))
        remove_btn = QPushButton(tr("Entfernen"))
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


class _LowPriorityThread(QThread):
    """A QThread that defaults to QThread.Priority.LowPriority rather than Qt's own
    QThread.InheritPriority - every background worker in this file that does real CPU-bound
    work (parsing/sorting/merging thousands of repeaters, zone-packing, channel comparison,
    ...) inherits from this instead of QThread directly, so the OS scheduler favors the
    main/GUI thread when both are runnable at once. This doesn't eliminate Python's own GIL
    contention (that's process-wide, not something OS thread priority controls) - two of
    these still slow each other and the GUI down when they genuinely overlap - but it
    measurably reduces how starved the main thread feels meanwhile. Confirmed directly:
    switching between the "Codeplugs" and "Kanäle (Quellenvergleich)" tabs while a
    codeplug's own live-preview build and a channel-comparison run happened to overlap took
    over 4 seconds and made Windows show its own "not responding" busy cursor for the
    duration, before this.

    A subclass with `HALTS_BACKGROUND = True` is foreground work in the Radio Horizon sense
    (generation, map/zone builds, the Radio Horizon tools): while it runs the background
    planner is stopped completely (radiohorizon_background.foreground_started()) and resumes
    afterwards, so the foreground job gets the whole machine."""

    HALTS_BACKGROUND = False

    def start(self, priority=QThread.Priority.LowPriority) -> None:  # noqa: N802 - Qt override
        if self.HALTS_BACKGROUND:
            import radiohorizon_background

            radiohorizon_background.foreground_started()
            self.finished.connect(self._background_may_resume, Qt.ConnectionType.SingleShotConnection)
        super().start(priority)

    def _background_may_resume(self) -> None:
        import radiohorizon_background

        radiohorizon_background.foreground_finished()


class RepeaterFetchWorker(_LowPriorityThread):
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


class BrandmeisterClusterFetchWorker(_LowPriorityThread):
    """Fetches every BrandMeister roaming cluster (brandmeister.Brandmeister.
    get_roaming_clusters() - already joined against the master list for country) on a
    background thread, since it's a live HTTP call (cached locally afterward, like every
    other brandmeister.py fetch) that would otherwise freeze the GUI on first use - shared
    by every RoamingZonesEditor instance (see its own docstring), each of which fetches
    independently but hits the SAME on-disk cache after the first one populates it."""

    fetched = Signal(list)  # list[brandmeister.RoamingCluster]
    failed = Signal(str)

    def run(self) -> None:
        try:
            import brandmeister
            import config as config_module

            cpgen_config = config_module.CpgenConfig.load()
            client = brandmeister.Brandmeister(cpgen_config.brandmeister_config())
            self.fetched.emit(client.get_roaming_clusters())
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self.failed.emit(str(exc))


class DmrIdLookupWorker(_LowPriorityThread):
    """Looks up every DMR ID radioid.net's user database has registered to `callsign`
    (radioid.Radioid.get_dmr_ids() - already sorted ascending, empty if none registered) on a
    background thread, since it's a live HTTP call that would otherwise freeze the GUI - used
    by CodeplugWidget's own DMR-ID dropdown (see its own _refresh_dmr_id_options()) instead of
    the free-text field this replaced, so an operator no longer has to know or type their own
    ID by hand."""

    fetched = Signal(str, list)
    failed = Signal(str, str)

    def __init__(self, callsign: str, parent=None):
        super().__init__(parent)
        self.callsign = callsign

    def run(self) -> None:
        try:
            import config as config_module
            import radioid as radioid_module

            cpgen_config = config_module.CpgenConfig.load()
            client = radioid_module.Radioid(cpgen_config.radioid_config())
            ids = client.get_dmr_ids(self.callsign)
            self.fetched.emit(self.callsign, ids)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self.failed.emit(self.callsign, str(exc))


# Every live data source GeneralTab's own "Zugänge prüfen" feature checks, in display
# order - keys match ConnectivityCheckWorker.run()'s own results dict, values are
# (module name, CpgenConfig builder method name) for that source's check_connectivity().
CONNECTIVITY_SOURCES = {
    "repeaterbook.com": ("repeaterbook", "repeaterbook_config"),
    "repeatermap.de": ("repeatermapde", "repeatermap_config"),
    "radioid.net": ("radioid", "radioid_config"),
    "geoapi.world": ("geoapi_world", "geoapi_world_config"),
    "BrandMeister": ("brandmeister", "brandmeister_config"),
}

# The same 5 sources' own main project domain (not their API endpoint) - "Über" menu's
# "Datenquellen" attribution entries (see MainWindow._build_menu()).
DATA_SOURCE_URLS = {
    "repeaterbook.com": "repeaterbook.com",
    "repeatermap.de": "repeatermap.de",
    "radioid.net": "radioid.net",
    "geoapi.world": "geoapi.world",
    "BrandMeister": "brandmeister.network",
}

# cpgen Radio's own GitHub repository - "Über" menu's "Über cpgen Radio" popup (see
# MainWindow._show_about_dialog()).
REPOSITORY_URL = "github.com/criede/cpgen-radio"


class ConnectivityCheckWorker(_LowPriorityThread):
    """Runs check_connectivity() for every CONNECTIVITY_SOURCES entry (see
    repeaterbook.py/repeatermapde.py/radioid.py/geoapi_world.py/brandmeister.py's own
    check_connectivity() - each a single, deliberately small real request, never a full
    country/global fetch) on a background thread - GeneralTab's own "Zugänge prüfen"
    feature. Emits one dict {source_name: (status, message)} rather than one signal per
    source, so the GUI only ever paints a fully-consistent snapshot, never a half-updated
    one while some sources are still in flight."""

    finished_check = Signal(dict)

    def __init__(self, cpgen_config, parent=None):
        super().__init__(parent)
        self._cpgen_config = cpgen_config

    def run(self) -> None:
        import importlib

        results: dict[str, tuple[str, str]] = {}
        for source_name, (module_name, config_builder_name) in CONNECTIVITY_SOURCES.items():
            try:
                module = importlib.import_module(module_name)
                source_config = getattr(self._cpgen_config, config_builder_name)()
                results[source_name] = module.check_connectivity(source_config)
            except Exception as exc:  # noqa: BLE001 - one source's own bug must never sink the rest
                results[source_name] = ("error", str(exc))
        self.finished_check.emit(results)


# --------------------------------------------------------------------------------------
# Persistent channel-comparison result cache (see ChannelComparisonWorker) - one JSON file
# per country under <cache_dir>/comparison/, each holding both the comparison result itself
# and a "fingerprint" of the exact source-cache-file state it was computed from, so a
# result only needs recomputing when that source data has actually changed since - not on
# every single time the "Kanäle (Quellenvergleich)" tab happens to be opened. Deliberately
# separate from repeaters.py (a pure, cache-agnostic data layer) - this whole thing is
# GUI-specific presentation-layer caching, the same reasoning WINDOW_STATE_PATH already
# follows for window geometry.
# --------------------------------------------------------------------------------------


def _comparison_cache_slug(country: str) -> str:
    """Matches brandmeister._slugify()/repeaterbook._slugify()/repeaters._country_cache_slug()
    exactly (all identical) - duplicated here rather than imported, same one-line-transform-
    isn't-worth-the-coupling reasoning repeaters._country_cache_slug()'s own docstring
    already gives for its own copy."""
    return "".join(c if c.isalnum() else "_" for c in country.strip().lower())


def _comparison_cache_dir(cpgen_config) -> Path:
    return cpgen_config.cache_dir / "comparison"


def _country_source_fingerprint(
    country: str, brandmeister_config, repeaterbook_config, repeatermap_config
) -> dict[str, float | None]:
    """mtime (epoch seconds) of each source's own on-disk cache file for `country`, or None
    if that source has no cache file for it yet - the exact signature
    repeaters.compare_country_channels()'s own result for this country depends on. Two
    comparison runs against source files with the same fingerprint are guaranteed to
    produce the same result, so a persisted comparison can be reused instead of
    recomputed whenever this still matches what it was last computed against."""
    slug = _comparison_cache_slug(country)

    def mtime(path: Path) -> float | None:
        try:
            return path.stat().st_mtime
        except OSError:
            return None

    return {
        "brandmeister": mtime(brandmeister_config.cache_dir / f"{slug}.json"),
        "repeaterbook": mtime(repeaterbook_config.cache_dir / f"{slug}.json"),
        # Invalidate comparisons made before the multinational source was partitioned.
        "country_assignment_version": 1,
        # One shared multinational source file contributes to every country's result.
        "repeatermap": mtime(repeatermap_config.cache_dir / "repeaters.json"),
    }


def _serialize_repeater(repeater) -> dict[str, Any]:
    from dataclasses import asdict

    data = asdict(repeater)
    data["modes"] = sorted(data["modes"])
    data["networks"] = sorted(data["networks"])
    return data


def _deserialize_repeater(repeaters_module, data: dict[str, Any]):
    data = dict(data)
    data["modes"] = set(data.get("modes") or [])
    data["networks"] = set(data.get("networks") or [])
    return repeaters_module.Repeater(**data)


def _serialize_comparisons(comparisons: list) -> list[dict[str, Any]]:
    return [
        {
            "callsign": comparison.callsign,
            "country": comparison.country,
            "per_source": {key: _serialize_repeater(repeater) for key, repeater in comparison.per_source.items()},
            "conflicts": [
                {"field": conflict.field, "severity": conflict.severity, "description": conflict.description}
                for conflict in comparison.conflicts
            ],
            "warnings": list(comparison.warnings),
        }
        for comparison in comparisons
    ]


def _deserialize_comparisons(raw: list[dict[str, Any]]) -> list:
    import repeaters as repeaters_module

    result = []
    for entry in raw:
        per_source = {
            key: _deserialize_repeater(repeaters_module, value) for key, value in entry["per_source"].items()
        }
        conflicts = [
            repeaters_module.ChannelConflict(
                field=conflict["field"], severity=conflict["severity"], description=conflict["description"]
            )
            for conflict in entry["conflicts"]
        ]
        result.append(repeaters_module.ChannelComparison(
            callsign=entry["callsign"], country=entry["country"], per_source=per_source,
            conflicts=conflicts, warnings=list(entry.get("warnings", [])),
        ))
    return result


def _load_cached_comparison(cache_dir: Path, country: str, fingerprint: dict) -> list | None:
    """The persisted comparison for `country`, if its own stored fingerprint still exactly
    matches `fingerprint` - None if there's nothing cached yet, the cache is unreadable, or
    (most commonly) the source data has changed since it was computed."""
    path = cache_dir / f"{_comparison_cache_slug(country)}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if raw.get("fingerprint") != fingerprint:
        return None
    try:
        return _deserialize_comparisons(raw["comparisons"])
    except (KeyError, TypeError, ValueError):
        return None


def _save_cached_comparison(cache_dir: Path, country: str, fingerprint: dict, comparisons: list) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{_comparison_cache_slug(country)}.json"
    payload = {"fingerprint": fingerprint, "comparisons": _serialize_comparisons(comparisons)}
    path.write_text(json.dumps(payload), encoding="utf-8")


_COMPARISON_STATS_FILENAME = "_stats.json"
_COMPARISON_STATS_MAX_SAMPLES = 50  # a bounded rolling window - old samples age out


def _load_comparison_stats(cache_dir: Path) -> list[float]:
    path = cache_dir / _COMPARISON_STATS_FILENAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [float(value) for value in data.get("per_country_seconds", [])]
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return []


def _save_comparison_stats(cache_dir: Path, samples: list[float]) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / _COMPARISON_STATS_FILENAME
    trimmed = samples[-_COMPARISON_STATS_MAX_SAMPLES:]
    path.write_text(json.dumps({"per_country_seconds": trimmed}), encoding="utf-8")


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    count = len(ordered)
    middle = count // 2
    return ordered[middle] if count % 2 else (ordered[middle - 1] + ordered[middle]) / 2


class ChannelComparisonWorker(_LowPriorityThread):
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
    "Kanäle (Quellenvergleich)" tab.

    Each country's own result is checked against the persisted comparison cache
    (_load_cached_comparison()) before actually recomputing it - so opening this tab (or the
    Cache-Management dialog closing) only ever *recomputes* a country whose underlying
    source data has actually changed since the last time, even though this worker itself
    still runs (cheaply - just fingerprint checks/JSON reads for anything unchanged) every
    time. Results stream out per-country via country_ready as they become available (cache
    hit or freshly computed alike) rather than batched at the very end, so
    ChannelComparisonTab can update incrementally and this doesn't need to hold the whole
    result set in memory here. progress reports a live ETA for whatever's still pending,
    refined from actual per-country durations observed so far in this same run once there
    are any, falling back to the persisted historical median (_load_comparison_stats()) as a
    first estimate before that."""

    started = Signal(list)  # the full country list this run is about to process, in order
    country_ready = Signal(str, list, bool)  # country, list[repeaters.ChannelComparison], was_cache_hit
    progress = Signal(int, int, object)  # done_count, total_count, estimated_remaining_seconds (float or None)
    finished_compare = Signal()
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
            for _backend_config, codeplug in cpgen_config.codeplugs():
                countries.update(codeplug.zone_filters.get("countries") or [])
            countries = sorted(countries)
            if not countries:
                raise RuntimeError(
                    "Keine Länder in \"Zonen (global)\" oder den Codeplugs konfiguriert - "
                    "es gibt nichts zum Vergleichen."
                )
            self.started.emit(countries)

            cache_dir = _comparison_cache_dir(cpgen_config)
            historical_samples = _load_comparison_stats(cache_dir)
            fresh_durations: list[float] = []
            total = len(countries)
            for done, country in enumerate(countries, start=1):
                fingerprint_before = _country_source_fingerprint(
                    country, brandmeister_config, repeaterbook_config, repeatermap_config
                )
                cached = _load_cached_comparison(cache_dir, country, fingerprint_before)
                if cached is not None:
                    self.country_ready.emit(country, cached, True)
                else:
                    start_time = time.monotonic()
                    result = repeaters_module.compare_country_channels(
                        country, brandmeister_config, repeaterbook_config, repeatermap_config,
                    )
                    elapsed = time.monotonic() - start_time
                    fresh_durations.append(elapsed)
                    # Recomputed AFTER compare_country_channels() returns, not reused from
                    # fingerprint_before above - a cache miss here often means
                    # compare_country_channels()'s own get_country() calls just fetched one
                    # or more sources live and rewrote their cache file(s) with a new mtime.
                    # Persisting the pre-fetch fingerprint would store a signature that can
                    # never match again on a later run (the file that was missing/stale then
                    # now exists/is fresh), forcing an unnecessary recompute every single
                    # time - defeating the whole point of this cache.
                    fingerprint_after = _country_source_fingerprint(
                        country, brandmeister_config, repeaterbook_config, repeatermap_config
                    )
                    _save_cached_comparison(cache_dir, country, fingerprint_after, result)
                    self.country_ready.emit(country, result, False)

                remaining = total - done
                if remaining > 0:
                    # This run's own observed durations are a better predictor of what's
                    # left (same cache-warmth situation right now) than old history once
                    # there are any - history only carries the very first estimate, before
                    # anything in this run has actually been timed yet.
                    per_country_estimate = _median(fresh_durations) or _median(historical_samples)
                    eta = per_country_estimate * remaining if per_country_estimate is not None else None
                else:
                    eta = None
                self.progress.emit(done, total, eta)

            if fresh_durations:
                _save_comparison_stats(cache_dir, historical_samples + fresh_durations)
            self.finished_compare.emit()
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self.failed.emit(str(exc))


class CacheRefreshWorker(_LowPriorityThread):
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
    consecutive pair of points becomes one leg of the route), roaming_zone,
    read_static_talkgroups, and its own bands/modes/networks filter (same three
    StringListEditors as the global/Codeplug "Zonen"-Filter, ZonesEditor - see
    codeplug.GeoZoneSpec's own docstring on those fields: this narrows what the global
    filter already let through, it can never widen it). `countries_provider` (from the
    parent ZonesEditor's own "Länder"-Positivliste - this dialog has no country list of its
    own) enables the "Relais laden und anzeigen" button on the map panel; without one, that
    button is hidden.

    Whether this zone becomes a scan list (Hytera/AnyTone) is never set on this dialog - it's
    the RoamingZonesEditor's own opt-in "Geo-Zonen: Scanlist aktivieren" checklist
    ("scan_zone_names" - see codeplug.GeneratedZone.scan_list/Codeplug.generate_zones()'s
    own docstrings). A resulting scan-list zone shows up in the generated codeplug with a "$"
    prefix (codeplug.SCAN_LIST_NAME_MARKER) and, on this dialog's own map preview and every
    other geo-zone map in this project, with a noticeably thicker outline (see
    _build_map_html())."""

    def __init__(self, countries_provider=None, parent=None):
        super().__init__(parent)
        self._countries_provider = countries_provider
        self._matched_repeaters: list[tuple[str, float, float]] = []
        self._fetch_worker: RepeaterFetchWorker | None = None
        self.setWindowTitle(tr("Geo-Zone"))
        self.name_edit = QLineEdit()
        self.mode_combo = NoWheelComboBox()
        self.mode_combo.addItems(["area", "waypoints"])
        self.radius_spin = QDoubleSpinBox()
        self.radius_spin.setRange(0, 10000)
        self.radius_spin.setValue(50)
        self.radius_spin.setSuffix(" km")
        self.enabled_check = QCheckBox(tr("Aktiv (wird generiert)"))
        self.enabled_check.setChecked(True)
        self.enabled_check.setToolTip(tr(
            "Bei Deaktivierung wird diese Zone bei der Generierung übersprungen, ohne ihre "
            "Konfiguration hier zu löschen."
        ))
        self.points_editor = StringListEditor(add_label=tr('Ort ("Stadt, Land") oder "lat, lon"'))
        # Whether this zone becomes a roaming zone is no longer set here - moved to the
        # "Roamingzonen" section at the bottom of the enclosing ZonesEditor (explicitly
        # requested: "die Konfigurationseigenschaft einer GEO-Zone, eine Roamingzone zu
        # erstellen, hierher verlagern") - see RoamingZonesEditor's own docstring.
        self.read_static_talkgroups_check = QCheckBox(
            tr("Statische und kürzlich aktive TGs der BrandMeister-Relais anpinnen")
        )
        self.read_static_talkgroups_check.setToolTip(tr(
            "Liest live von BrandMeister die statisch geschalteten Talkgroups jedes "
            "BrandMeister-Relais dieser Zone aus und ergänzt alle DestinationIDs, die dort "
            "innerhalb der letzten 90 Tage in der verfügbaren Last-Heard-Historie aktiv "
            "waren. Alle werden zusätzlich in DMRTalkGroups.CSV angepinnt."
        ))
        self.collect_heard_contacts_check = QCheckBox(
            tr("Kontakte aus den letzten 90 Tagen der Relais und ihrer statischen TGs sammeln")
        )
        self.collect_heard_contacts_check.setToolTip(tr(
            "Lädt je BrandMeister-Relais und je dort statisch geschalteter Talkgroup die "
            "letzten 200 verfügbaren Durchgänge. Nur bei radioid.net bekannte Nutzer "
            "werden als 'RUFZEICHEN Vorname' in den Codeplug aufgenommen."
        ))
        # Only meaningful (and only ever enabled) for a zone with exactly one point - see
        # _update_sort_by_distance_availability(), wired to points_editor.changed below -
        # "distance to which point" has no one obvious answer for a multi-point route.
        self.sort_by_distance_check = QCheckBox(tr("Kanäle nach Abstand zu diesem Punkt sortieren"))
        self.sort_by_distance_check.setToolTip(tr(
            "Ordnet die Kanäle dieser Zone nach Entfernung zu ihrem (einzigen) Punkt, "
            "nächstgelegenes zuerst, statt nach Rufzeichen/Modus/Netzwerk - nur verfügbar, "
            "solange die Zone genau einen Punkt hat."
        ))
        # Only meaningful for mode="waypoints" (a route) - see
        # _update_split_by_country_availability(), wired to mode_combo below. Reorders
        # _build_geo_zones()' own size-vs-country split: normally a too-large zone is split
        # by size FIRST (route pieces or shrunk radius), and only then by country; this
        # flips that, splitting by country first and only shrinking/splitting further
        # within a country afterward if that country's own share is still too big.
        self.split_by_country_check = QCheckBox(tr("Bei Routen zuerst nach Ländern aufteilen"))
        self.split_by_country_check.setToolTip(tr(
            "Teilt diese Route zuerst nach Ländern auf, bevor - falls ein Land-Anteil "
            "immer noch zu groß ist - weiter zerlegt wird (statt wie sonst erst nach "
            "Größe zu splitten und danach nach Land). Nur bei Modus \"waypoints\". "
            "Die abschließende Ländertrennung aller Geo-Zonen (siehe unten) wird dadurch "
            "nicht ein- oder ausgeschaltet."
        ))
        self.split_by_country_explanation = _wrapped_label("")
        self.split_by_country_explanation.setStyleSheet("color: #666666;")

        # Independent of split_by_country_check above (which only reorders WHEN a route's
        # own country split happens, relative to its size split) - this controls whether
        # _build_geo_zones()'s own always-on "one Zone je abgedecktem Land" split happens at
        # all, for every mode (area/Punkt/waypoints alike). Always enabled, unlike
        # split_by_country_check (no mode-dependent availability gating needed - see
        # codeplug.GeoZoneSpec.final_country_split's own docstring).
        self.final_country_split_check = QCheckBox(tr(
            "Zone bei mehreren abgedeckten Ländern in je eine Zone pro Land aufteilen"
        ))
        self.final_country_split_check.setChecked(False)
        self.final_country_split_check.setToolTip(tr(
            "Standardmäßig aus: Eine Zone, deren Relais mehrere Länder abdecken, bleibt eine "
            "einzige, gemeinsame Zone über alle abgedeckten Länder hinweg - einzelne Relais, "
            "deren Sendefrequenz (Empfangsfrequenz des Relais) nicht in jedem abgedeckten "
            "Land erlaubt ist, werden stattdessen anhand der CEPT-Frequenzliste aus der "
            "Zonen-Auswahl entfernt (mit Warnung im Generierungs-Log). Aktiviert: Die Zone "
            "wird stattdessen in je eine Zone pro Land aufgeteilt (z. B. \"+ALPEN DL\"/"
            "\"+ALPEN OE\"), wie früher immer. Betrifft nur diese Zone selbst - abgeleitete "
            "Roaming- und Scanlisten werden weiterhin immer pro Land getrennt."
        ))

        # Same three filter editors as the global/Codeplug "Zonen"-Filter (ZonesEditor) -
        # applied ON TOP of that filter, never instead of it (see codeplug.GeoZoneSpec's own
        # bands/modes/networks docstring): a repeater already excluded there can never
        # reappear here just because this zone's own list doesn't happen to exclude it too.
        self.bands_editor = StringListEditor(BAND_SUGGESTIONS, tr("Band"), sort_alphabetically=True)
        self.modes_editor = StringListEditor(MODE_SUGGESTIONS, tr("Modus"), sort_alphabetically=True)
        self.networks_editor = StringListEditor(NETWORK_SUGGESTIONS, tr("Netzwerk"), sort_alphabetically=True)
        filter_box = QGroupBox(tr(
            "Zusätzlicher Filter nur für diese Zone (leer = keine weitere Einschränkung)"
        ))
        filter_box.setToolTip(tr(
            "Schränkt zusätzlich zum globalen/Codeplug-Filter ein, welche Relais in dieser "
            "einen Geo-Zone landen - kann ihn weiter einschränken, aber nie aufweiten: ein "
            "Relais, das der globale Filter schon ausschließt, bleibt auch hier ausgeschlossen."
        ))
        filter_form = QFormLayout(filter_box)
        filter_form.addRow(tr("Bänder:"), self.bands_editor)
        filter_form.addRow(tr("Modi:"), self.modes_editor)
        filter_form.addRow(tr("Netzwerke:"), self.networks_editor)

        form = QFormLayout()
        form.addRow(tr("Name:"), self.name_edit)
        form.addRow(tr("Modus:"), self.mode_combo)
        form.addRow(tr("Radius:"), self.radius_spin)
        form.addRow(self.enabled_check)
        form.addRow(self.read_static_talkgroups_check)
        form.addRow(self.collect_heard_contacts_check)
        form.addRow(self.sort_by_distance_check)
        form.addRow(self.split_by_country_check)
        form.addRow(self.split_by_country_explanation)
        form.addRow(self.final_country_split_check)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addLayout(form)
        left_layout.addWidget(filter_box)
        left_layout.addWidget(QLabel(tr("Punkte (Reihenfolge zählt bei \"waypoints\"):")))
        left_layout.addWidget(self.points_editor)
        left_layout.addWidget(buttons)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(self._build_map_panel())
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        layout = QVBoxLayout(self)
        layout.addWidget(splitter)
        self.resize(1400, 800)
        self._update_sort_by_distance_availability()
        self._update_split_by_country_availability()
        self.mode_combo.currentTextChanged.connect(self._update_split_by_country_availability)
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
        top.addWidget(QLabel(tr("Karte:")))
        self.map_provider_combo = NoWheelComboBox()
        self.map_provider_combo.addItems(list(TILE_PROVIDERS))
        self.map_provider_combo.currentTextChanged.connect(self._refresh_map)
        top.addWidget(self.map_provider_combo)
        refresh_btn = QPushButton(tr("🔄 Karte aktualisieren"))
        refresh_btn.setToolTip(tr(
            "Die Karte aktualisiert sich bei Punkte-/Modus-/Radius-Änderungen bereits von "
            "selbst - dieser Knopf lädt sie nur zur Sicherheit erneut."
        ))
        refresh_btn.clicked.connect(self._refresh_map)
        top.addWidget(refresh_btn)
        if self._countries_provider is not None:
            self.load_repeaters_btn = QPushButton(tr("🛰️ Relais laden und anzeigen"))
            self.load_repeaters_btn.setToolTip(tr(
                "Lädt live alle Relais der konfigurierten Länder (kann - je nach Cache - "
                "einige Sekunden dauern) und zeigt die, die innerhalb dieser Zone liegen, "
                "mit Kanalnamen an."
            ))
            self.load_repeaters_btn.clicked.connect(self._load_repeaters)
            top.addWidget(self.load_repeaters_btn)
            self.show_repeaters_check = QCheckBox(tr("Relais anzeigen"))
            self.show_repeaters_check.setChecked(True)
            self.show_repeaters_check.setToolTip(tr(
                "Blendet bereits geladene Relais auf der Karte aus/ein, ohne sie erneut zu laden."
            ))
            self.show_repeaters_check.toggled.connect(self._refresh_map)
            top.addWidget(self.show_repeaters_check)
            self.show_repeater_labels_check = QCheckBox(tr("Kanalnamen anzeigen"))
            self.show_repeater_labels_check.setChecked(True)
            self.show_repeater_labels_check.setToolTip(tr(
                "Blendet nur die Kanalnamen-Beschriftung der Relais-Punkte aus/ein - die "
                "Punkte selbst bleiben sichtbar, praktisch bei sehr vielen Relais."
            ))
            self.show_repeater_labels_check.toggled.connect(self._refresh_map_preserving_view)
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
            layout.addWidget(_wrapped_label(tr(
                "Kartenvorschau nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            )))

        self.mode_combo.currentTextChanged.connect(self._refresh_map)
        self.radius_spin.valueChanged.connect(self._refresh_map)
        self.points_editor.changed.connect(self._refresh_map)
        self.points_editor.changed.connect(self._update_sort_by_distance_availability)
        return panel

    def _update_sort_by_distance_availability(self) -> None:
        """Keeps sort_by_distance_check enabled only while this zone has exactly one point
        (see its own tooltip) - called on every points_editor change (add/edit/remove/
        reorder), plus once from __init__/load() so it starts correct for a freshly-opened
        dialog too. Unchecking rather than merely disabling when it no longer applies (a
        second point just got added) avoids silently keeping a now-meaningless setting
        checked-but-greyed-out, where saving would still write sort_by_distance: true for a
        zone that can no longer honor it."""
        single_point = len(self.points_editor.values()) == 1
        self.sort_by_distance_check.setEnabled(single_point)
        if not single_point:
            self.sort_by_distance_check.setChecked(False)

    def _update_split_by_country_availability(self) -> None:
        """split_by_country_check only makes sense for mode="waypoints" - "area" has no
        route to split a country's own repeaters along if that country's share is still
        too big on its own. Same unchecking-not-just-disabling reasoning as
        _update_sort_by_distance_availability()."""
        is_waypoints = self.mode_combo.currentText() == "waypoints"
        self.split_by_country_check.setEnabled(is_waypoints)
        if not is_waypoints:
            self.split_by_country_check.setChecked(False)
            self.split_by_country_explanation.setText(tr(
                "Grau, weil diese Option nur die Reihenfolge bei Wegpunkt-Routen steuert. "
                "Ob eine Zone mit Relais aus mehreren Ländern abschließend pro Land getrennt "
                "wird, steuert stattdessen die Option \"Automatisch nach Ländern aufteilen\" "
                "unten."
            ))
        else:
            self.split_by_country_explanation.setText(tr(
                "Ob Geo-Zonen mit Relais aus mehreren Ländern abschließend pro Land getrennt "
                "werden, steuert die Option \"Automatisch nach Ländern aufteilen\" unten. "
                "Diese Option verschiebt bei Routen nur die Reihenfolge dieser Trennung vor "
                "den Größen-Split."
            ))

    def _current_zone_payload(self) -> dict[str, Any]:
        return {
            "name": self.name_edit.text().strip() or "Zone",
            "mode": self.mode_combo.currentText(),
            "radius_km": self.radius_spin.value(),
            "points": _resolve_dialog_points(self.points_editor.values()),
            "bands": self.bands_editor.values(),
            "modes": self.modes_editor.values(),
            "networks": self.networks_editor.values(),
        }

    def _refresh_map(self, *, initial_view: tuple[float, float, int] | None = None) -> None:
        if self.map_view is None:
            return
        show_repeaters = self.show_repeaters_check is None or self.show_repeaters_check.isChecked()
        show_labels = self.show_repeater_labels_check is None or self.show_repeater_labels_check.isChecked()
        repeaters = self._matched_repeaters if show_repeaters else []
        html = _build_map_html(
            [self._current_zone_payload()], self.map_provider_combo.currentText(), repeaters, show_labels,
            initial_view=initial_view,
        )
        self.map_view.setHtml(html, baseUrl=QUrl("https://cpgen.local/"))

    def _refresh_map_preserving_view(self) -> None:
        """Same as _refresh_map(), but keeps the user's current pan/zoom instead of
        re-fitting to content - wired to the labels checkbox specifically (see
        _build_map_html()'s own `initial_view` docstring): toggling a display option
        shouldn't reset where the user was just looking, unlike a genuinely new zone/
        repeater selection, which should still fit to its own new content as before."""
        if self.map_view is None:
            self._refresh_map()
            return
        # A lambda, not the bound method directly - initial_view is keyword-only precisely
        # so a Qt signal connected straight to _refresh_map elsewhere never fills it by
        # accident (see _refresh_map()'s own signature comment) - this callback needs to
        # set it deliberately instead, which a keyword-only parameter can't receive from a
        # plain positional call like _read_map_view()'s own callback(view).
        _read_map_view(self.map_view, lambda view: self._refresh_map(initial_view=view))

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
                self, tr("Keine Länder"),
                tr(
                    "Für die Relais-Suche werden Länder benötigt - bitte zuerst in der "
                    "Länder-Positivliste mindestens ein Land aktivieren."
                ),
            )
            return
        self.load_repeaters_btn.setEnabled(False)
        self.load_repeaters_btn.setText(tr("Lade Relais…"))
        self._fetch_worker = RepeaterFetchWorker(countries, self)
        self._fetch_worker.fetched.connect(self._on_repeaters_fetched)
        self._fetch_worker.failed.connect(self._on_repeaters_failed)
        self._fetch_worker.start()

    def _on_repeaters_fetched(self, all_repeaters: list) -> None:
        import codeplug as codeplug_module

        zone = self._current_zone_payload()
        matched: list[tuple[str, float, float]] = []
        if zone["points"] and zone["radius_km"]:
            spec = GeoZoneSpec(
                name="", mode=zone["mode"], radius_km=zone["radius_km"], points=zone["points"],
                bands=zone["bands"], modes=zone["modes"], networks=zone["networks"],
            )
            for repeater in codeplug_module._repeaters_in_geo_zone(all_repeaters, spec):
                if repeater.latitude is not None and repeater.longitude is not None:
                    matched.append((_repeater_channel_label(repeater), repeater.latitude, repeater.longitude))
        self._matched_repeaters = matched
        self.load_repeaters_btn.setEnabled(True)
        self.load_repeaters_btn.setText(
            tr("🛰️ Relais laden und anzeigen ({count} gefunden)").format(count=len(matched))
        )
        self._refresh_map()

    def _on_repeaters_failed(self, message: str) -> None:
        self.load_repeaters_btn.setEnabled(True)
        self.load_repeaters_btn.setText(tr("🛰️ Relais laden und anzeigen"))
        QMessageBox.warning(self, tr("Fehler beim Laden der Relais"), message)

    def _on_accept(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, tr("Fehlt"), tr("Bitte einen Namen angeben."))
            return
        if not self.points_editor.values():
            QMessageBox.warning(self, tr("Fehlt"), tr("Bitte mindestens einen Punkt angeben."))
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
            "enabled": self.enabled_check.isChecked(),
            "read_static_talkgroups": self.read_static_talkgroups_check.isChecked(),
            "collect_heard_contacts": self.collect_heard_contacts_check.isChecked(),
            "sort_by_distance": self.sort_by_distance_check.isChecked(),
            "split_by_country": self.split_by_country_check.isChecked(),
            "final_country_split": self.final_country_split_check.isChecked(),
            "bands": self.bands_editor.values(),
            "modes": self.modes_editor.values(),
            "networks": self.networks_editor.values(),
        }

    def load(self, entry: dict[str, Any]) -> None:
        self.name_edit.setText(str(entry.get("name", "")))
        mode = str(entry.get("mode", "area"))
        if mode in ("area", "waypoints"):
            self.mode_combo.setCurrentText(mode)
        self.radius_spin.setValue(float(entry.get("radius_km", 50) or 0))
        self.enabled_check.setChecked(bool(entry.get("enabled", True)))
        self.read_static_talkgroups_check.setChecked(bool(entry.get("read_static_talkgroups", False)))
        self.collect_heard_contacts_check.setChecked(bool(entry.get("collect_heard_contacts", False)))
        self.final_country_split_check.setChecked(bool(entry.get("final_country_split", False)))
        self.bands_editor.set_values(list(entry.get("bands") or []))
        self.modes_editor.set_values(list(entry.get("modes") or []))
        self.networks_editor.set_values(list(entry.get("networks") or []))
        rendered = []
        for point in entry.get("points") or []:
            if isinstance(point, (list, tuple)) and len(point) == 2:
                rendered.append(f"{point[0]}, {point[1]}")
            else:
                rendered.append(str(point))
        self.points_editor.set_values(rendered)
        self._update_sort_by_distance_availability()
        self.sort_by_distance_check.setChecked(bool(entry.get("sort_by_distance", False)) and len(rendered) == 1)
        self._update_split_by_country_availability()
        self.split_by_country_check.setChecked(bool(entry.get("split_by_country", False)) and mode == "waypoints")
        self._refresh_map()


class GeoZonesEditor(QWidget):
    """List of geo_zones entries, each edited via GeoZoneDialog. `countries_provider` (from
    the parent ZonesEditor's own "Länder"-Positivliste) is threaded through to every
    GeoZoneDialog this opens, and powers the "Karte aller Geo-Zonen" overview window's own
    live repeater lookup. `show_map` (default True) can suppress this editor's own inline
    preview map/"in separatem Fenster öffnen" button entirely - used for the per-codeplug
    zones override's inner editor (see CodeplugWidget), which is hidden with its whole
    OverridableSection whenever that override is not enabled;
    CodeplugChannelsMapPanel already covers that need better there (always clickable, and
    showing the actually-effective - global-or-override - geo-zones with only the channels
    that actually end up in that codeplug, not a raw unfiltered repeater match), so a
    second, sometimes-broken map button in the same tab would only confuse which one to
    use. The global "Zonen (global)" tab has no such override ambiguity and keeps its map.

    Every table always has a "Kanäle" column, but its data source differs by context: the
    global "Zonen (global)" tab (show_map=True) computes it itself, live, via its own
    "🛰️ Kanäle berechnen" button (_compute_channel_info() - a generic, device-independent
    count, see _count_generic_channels(), since there's no specific device to filter
    against here) and additionally shows a "Warnung" column listing which known Anytone/
    OpenGD77 device types the zone is already too large for (_oversized_device_models()).
    The per-codeplug zones override (show_map=False) has neither its own button nor that
    column - CodeplugWidget wires its "Kanäle" column instead to the SAME live computation
    already powering that tab's own map/stats (CodeplugChannelsMapPanel.geo_zone_counts()),
    which is real, device-filtered ("nur die für das Gerät selektierten") - see
    configure_channel_counts()/refresh_channel_counts().

    Emits `changed` (its own zone-name LIST changed - add/clone/remove/edit-a-rename/reorder,
    or a fresh set_values()) so RoamingZonesEditor's own "Geo-Zonen als Roamingzone
    aktivieren" checklist (see ZonesEditor, which wires this) can stay in sync without
    polling."""

    changed = Signal()

    def __init__(self, countries_provider=None, show_map: bool = True, parent=None):
        super().__init__(parent)
        self._countries_provider = countries_provider
        self._entries: list[dict[str, Any]] = []
        self._map_window: "GeoZonesMapWindow | None" = None
        self._show_map = show_map
        # {zone name -> channel count}, see the class docstring - populated either by
        # _on_channel_info_fetched() (global, live/generic) or refresh_channel_counts()
        # (per-codeplug, from the externally-configured provider).
        self._channel_counts: dict[str, int] = {}
        # {zone name -> device model names it's already too large for} - global only.
        self._warnings: dict[str, list[str]] = {}
        self._channel_counts_provider = None
        self._channel_info_worker: "RepeaterFetchWorker | None" = None

        self._columns = [
            tr("Name"), tr("Aktiv"), tr("Modus"), tr("Radius (km)"), tr("Punkte"), tr("Kanäle"),
        ]
        if self._show_map:
            self._columns.append(tr("Warnung"))
        self.table = QTableWidget(0, len(self._columns), self)
        self.table.setHorizontalHeaderLabels(self._columns)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.doubleClicked.connect(self._edit)
        # Taller than QTableWidget's own default, and free to grow further - geo_zones
        # lists routinely run to a dozen or more entries (e.g. a real config's own 15), so
        # the default height left most of them scrolled out of view.
        self.table.setMinimumHeight(320)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        add_btn = QPushButton(tr("+ Neue Zone"))
        clone_btn = QPushButton(tr("⧉ Duplizieren"))
        clone_btn.setToolTip(tr(
            "Legt eine Kopie der ausgewählten Geo-Zone mit allen ihren Einstellungen an "
            "(neuer, eindeutiger Name) - praktisch als Ausgangspunkt für eine ähnliche Zone."
        ))
        edit_btn = QPushButton(tr("Bearbeiten"))
        remove_btn = QPushButton(tr("Entfernen"))
        up_btn = QPushButton("↑")
        down_btn = QPushButton("↓")
        add_btn.clicked.connect(self._add)
        clone_btn.clicked.connect(self._clone)
        edit_btn.clicked.connect(self._edit)
        remove_btn.clicked.connect(self._remove)
        up_btn.clicked.connect(lambda: self._move(-1))
        down_btn.clicked.connect(lambda: self._move(1))
        buttons = QHBoxLayout()
        for b in (add_btn, clone_btn, edit_btn, remove_btn, up_btn, down_btn):
            buttons.addWidget(b)
        if self._show_map:
            self.compute_channels_btn = QPushButton(tr("🛰️ Kanäle berechnen"))
            self.compute_channels_btn.setToolTip(tr(
                "Lädt live alle Relais der konfigurierten Länder und berechnet für jede "
                "Zone eine geräteunabhängige Kanalzahl sowie, ob sie damit schon für "
                "einzelne Anytone-/OpenGD77-Gerätetypen zu groß ist (\"Warnung\"-Spalte)."
            ))
            self.compute_channels_btn.clicked.connect(self._compute_channel_info)
            buttons.addWidget(self.compute_channels_btn)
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
        map_open_btn = QPushButton(tr("🗺️ In separatem Fenster öffnen"))
        map_open_btn.setToolTip(tr(
            "Öffnet alle Geo-Zonen dieses Blocks in einem eigenen, größeren Fenster - dort "
            "auch mit Kartenanbieter-Auswahl und optional live geladenen Relais."
        ))
        map_open_btn.clicked.connect(self.show_map_window)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(map_open_btn)
        if QWebEngineView is not None:
            self.inline_map_view = None
            self._inline_map_host = _LazyWebEngineHost(self._create_inline_map_view)
            self._inline_map_host.setMinimumWidth(200)
            right_layout.addWidget(self._inline_map_host)
        else:
            self.inline_map_view = None
            right_layout.addWidget(_wrapped_label(tr(
                "Kartenvorschau nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            )))

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)

        self._refresh_inline_map()

    def _create_inline_map_view(self) -> QWidget:
        assert QWebEngineView is not None
        view = QWebEngineView()
        view.titleChanged.connect(lambda title: _dispatch_zone_edit(title, self.edit_named_zone))
        self.inline_map_view = view
        self._refresh_inline_map()
        return view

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
        html = _build_map_html(resolved_zones, "OpenStreetMap", None, False, editable_zones=True)
        self.inline_map_view.setHtml(html, baseUrl=QUrl("https://cpgen.local/"))

    def _refresh_row(self, row: int) -> None:
        entry = self._entries[row]
        name = str(entry.get("name", ""))
        self.table.setItem(row, 0, QTableWidgetItem(name))
        enabled = bool(entry.get("enabled", True))
        enabled_item = QTableWidgetItem(tr("Ja") if enabled else tr("Nein"))
        if not enabled:
            enabled_item.setForeground(QColor("#c0392b"))
        self.table.setItem(row, 1, enabled_item)
        self.table.setItem(row, 2, QTableWidgetItem(str(entry.get("mode", ""))))
        self.table.setItem(row, 3, QTableWidgetItem(str(entry.get("radius_km", ""))))
        self.table.setItem(row, 4, QTableWidgetItem(str(len(entry.get("points") or []))))
        count = self._channel_counts.get(name)
        self.table.setItem(row, 5, QTableWidgetItem("-" if count is None else str(count)))
        if self._show_map:
            affected = self._warnings.get(name) or []
            item = QTableWidgetItem(", ".join(affected))
            if affected:
                item.setForeground(QColor("#c0392b"))
            self.table.setItem(row, 6, item)

    def configure_channel_counts(self, provider) -> None:
        """External data source for the "Kanäle" column - used only by the per-codeplug
        zones override (show_map=False); see CodeplugWidget.__init__, which wires this to
        CodeplugChannelsMapPanel.geo_zone_counts() and connects refresh_channel_counts() to
        that same panel's own `built` signal. The global "Zonen (global)" tab never calls
        this - it computes its own generic counts/device warnings live instead, via its own
        "🛰️ Kanäle berechnen" button (_compute_channel_info())."""
        self._channel_counts_provider = provider
        self.refresh_channel_counts()

    def refresh_channel_counts(self) -> None:
        """Re-reads self._channel_counts_provider() (see configure_channel_counts()) and
        redraws every row's own "Kanäle" cell - a no-op if configure_channel_counts() was
        never called (the global tab's own table, which fills this column a different way)."""
        if self._channel_counts_provider is None:
            return
        self._channel_counts = self._channel_counts_provider()
        for row in range(len(self._entries)):
            self._refresh_row(row)

    def _compute_channel_info(self) -> None:
        countries = self._countries_provider() if self._countries_provider else []
        if not countries:
            QMessageBox.information(
                self, tr("Keine Länder"),
                tr(
                    "Für die Kanal-Berechnung werden Länder benötigt - bitte zuerst in der "
                    "Länder-Positivliste mindestens ein Land aktivieren."
                ),
            )
            return
        self.compute_channels_btn.setEnabled(False)
        self.compute_channels_btn.setText(tr("Berechne…"))
        self._channel_info_worker = RepeaterFetchWorker(countries, self)
        self._channel_info_worker.fetched.connect(self._on_channel_info_fetched)
        self._channel_info_worker.failed.connect(self._on_channel_info_failed)
        self._channel_info_worker.start()

    def _on_channel_info_fetched(self, all_repeaters: list) -> None:
        counts: dict[str, int] = {}
        warnings_map: dict[str, list[str]] = {}
        for entry in self._entries:
            name = str(entry.get("name", ""))
            points = _resolve_dialog_points(_render_zone_points_as_strings(entry.get("points") or []))
            radius_km = float(entry.get("radius_km", 0) or 0)
            if not points or not radius_km:
                counts[name] = 0
                warnings_map[name] = []
                continue
            spec = GeoZoneSpec(
                name=name, mode=str(entry.get("mode", "area")), radius_km=radius_km, points=points,
                bands=list(entry.get("bands") or []), modes=list(entry.get("modes") or []),
                networks=list(entry.get("networks") or []),
            )
            matched = _repeaters_in_geo_zone(all_repeaters, spec)
            counts[name] = _count_generic_channels(matched)
            warnings_map[name] = _oversized_device_models(matched)
        self._channel_counts = counts
        self._warnings = warnings_map
        self.compute_channels_btn.setEnabled(True)
        self.compute_channels_btn.setText(tr("🛰️ Kanäle berechnen"))
        for row in range(len(self._entries)):
            self._refresh_row(row)

    def _on_channel_info_failed(self, message: str) -> None:
        self.compute_channels_btn.setEnabled(True)
        self.compute_channels_btn.setText(tr("🛰️ Kanäle berechnen"))
        QMessageBox.warning(self, tr("Fehler bei der Kanal-Berechnung"), message)

    def _add(self) -> None:
        dialog = GeoZoneDialog(countries_provider=self._countries_provider, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._entries.append(dialog.to_dict())
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._refresh_row(row)
            self._refresh_inline_map()
            self.changed.emit()

    def _clone(self) -> None:
        """Duplicates the selected geo-zone (deep copy - "points" is itself a list, and a
        later edit to the clone's own points must never mutate the original's) right below
        it, under a new name unique among this editor's own current entries (see
        _unique_clone_name()) - a quick starting point for "another zone almost like this
        one", without re-entering every point/radius/roaming_zone setting by hand. Selects
        the new row so it's immediately obvious which one is the clone."""
        row = self.table.currentRow()
        if row < 0:
            return
        cloned = copy.deepcopy(self._entries[row])
        cloned["name"] = self._unique_clone_name(str(cloned.get("name", "")))
        insert_at = row + 1
        self._entries.insert(insert_at, cloned)
        self.table.insertRow(insert_at)
        self._refresh_row(insert_at)
        self.table.setCurrentCell(insert_at, 0)
        self._refresh_inline_map()
        self.changed.emit()

    def _unique_clone_name(self, base_name: str) -> str:
        existing = {str(entry.get("name", "")) for entry in self._entries}
        candidate = f"{base_name} (Kopie)"
        suffix = 2
        while candidate in existing:
            candidate = f"{base_name} (Kopie {suffix})"
            suffix += 1
        return candidate

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        dialog = GeoZoneDialog(countries_provider=self._countries_provider, parent=self)
        dialog.load(self._entries[row])
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._entries[row] = dialog.to_dict()
            self._refresh_row(row)
            self._refresh_inline_map()
            self.changed.emit()

    def edit_named_zone(self, name: str) -> None:
        rows = [i for i, entry in enumerate(self._entries) if str(entry.get("name", "")) == name]
        if len(rows) != 1:
            return
        self.table.setCurrentCell(rows[0], 0)
        self._edit()
        if self._map_window is not None:
            self._map_window.refresh_from_source()

    def show_map_window(self) -> None:
        if self._map_window is None:
            self._map_window = GeoZonesMapWindow(
                zones_provider=self.values, countries_provider=self._countries_provider, parent=self,
                edit_zone=self.edit_named_zone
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
            self.changed.emit()

    def _move(self, delta: int) -> None:
        """Swaps the selected geo-zone with its neighbor - same up/down reordering as the
        waypoints list inside GeoZoneDialog's own points_editor (a plain StringListEditor).
        The generated codeplug's own DMRZone.CSV always lists geo-zones alphabetically
        regardless of this list's order (see codeplug.generate_zones()'s own
        geo_zone_list.sort()), so this is purely for this list's own editing convenience -
        the same up/down control every other ordered list in this file already gets, rather
        than this one being the sole exception. self._channel_counts/_warnings need no
        adjustment - keyed by name, not position, _refresh_row() already looks them up by
        each entry's own name after the swap."""
        row = self.table.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < len(self._entries)):
            return
        self._entries[row], self._entries[target] = self._entries[target], self._entries[row]
        self._refresh_row(row)
        self._refresh_row(target)
        self.table.setCurrentCell(target, 0)
        self._refresh_inline_map()

    def values(self) -> list[dict[str, Any]]:
        return list(self._entries)

    def set_values(self, entries: list[dict[str, Any]]) -> None:
        # A fresh load (a different codeplug tab, a reloaded config, ...) - any previously
        # computed "Kanäle"/"Warnung" data was for the OLD entries and would otherwise only
        # coincidentally still match by name; refresh_channel_counts() (per-codeplug) or a
        # fresh "🛰️ Kanäle berechnen" click (global) repopulates it for the new ones.
        self._channel_counts = {}
        self._warnings = {}
        self._entries = [dict(e) for e in entries]
        self.table.setRowCount(0)
        for row in range(len(self._entries)):
            self.table.insertRow(row)
            self._refresh_row(row)
        self._refresh_inline_map()
        self.refresh_channel_counts()
        self.changed.emit()


class GeoZonesMapWindow(QDialog):
    """A separate, non-modal, resizable window showing every geo-zone `zones_provider()`
    currently returns at once on one map (points, per-point radius circles, coverage hull,
    each zone in its own color) plus, once "Relais laden und anzeigen" is clicked, every
    matching repeater with a decluttered channel-name label. Opened from the "Karte aller
    Geo-Zonen" button at the top of GeoZonesEditor and from the main window's Tools menu -
    a separate window rather than embedding it inline, so it can stay open (and be resized
    or maximized independently) while the zones list underneath keeps being edited."""

    def __init__(self, zones_provider, countries_provider=None, parent=None, edit_zone=None):
        super().__init__(parent)
        self._edit_zone = edit_zone
        self._zones_provider = zones_provider
        self._countries_provider = countries_provider
        self._current_zones: list[dict[str, Any]] = []
        self._matched_repeaters: list[tuple[str, float, float]] = []
        self._fetch_worker: RepeaterFetchWorker | None = None

        self.setWindowTitle(tr("Geo-Zonen - Kartenübersicht"))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowMinimizeButtonHint)
        self.resize(1200, 850)

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Karte:")))
        self.provider_combo = NoWheelComboBox()
        self.provider_combo.addItems(list(TILE_PROVIDERS))
        self.provider_combo.currentTextChanged.connect(self._render_map)
        top.addWidget(self.provider_combo)
        refresh_btn = QPushButton(tr("🔄 Zonen + Karte aktualisieren"))
        refresh_btn.setToolTip(tr(
            "Liest die Geo-Zonen-Liste erneut ein (z.B. nach dem Bearbeiten einer Zone) und zeichnet die Karte neu."
        ))
        refresh_btn.clicked.connect(self.refresh_from_source)
        top.addWidget(refresh_btn)
        if self._countries_provider is not None:
            self.load_repeaters_btn = QPushButton(tr("🛰️ Relais laden und anzeigen"))
            self.load_repeaters_btn.setToolTip(tr(
                "Lädt live alle Relais der konfigurierten Länder (kann - je nach Cache - "
                "einige Sekunden dauern) und zeigt die, die innerhalb irgendeiner der "
                "Zonen liegen, mit Kanalnamen an."
            ))
            self.load_repeaters_btn.clicked.connect(self._load_repeaters)
            top.addWidget(self.load_repeaters_btn)
            self.show_repeaters_check = QCheckBox(tr("Relais anzeigen"))
            self.show_repeaters_check.setChecked(True)
            self.show_repeaters_check.setToolTip(tr(
                "Blendet bereits geladene Relais auf der Karte aus/ein, ohne sie erneut zu laden."
            ))
            self.show_repeaters_check.toggled.connect(self._render_map)
            top.addWidget(self.show_repeaters_check)
            self.show_repeater_labels_check = QCheckBox(tr("Kanalnamen anzeigen"))
            self.show_repeater_labels_check.setChecked(True)
            self.show_repeater_labels_check.setToolTip(tr(
                "Blendet nur die Kanalnamen-Beschriftung der Relais-Punkte aus/ein - die "
                "Punkte selbst bleiben sichtbar, praktisch bei sehr vielen Relais."
            ))
            self.show_repeater_labels_check.toggled.connect(self._render_map_preserving_view)
            top.addWidget(self.show_repeater_labels_check)
        else:
            self.show_repeaters_check = None
            self.show_repeater_labels_check = None
        top.addStretch(1)
        layout.addLayout(top)

        if QWebEngineView is not None:
            self.map_view = QWebEngineView()
            if self._edit_zone is not None:
                self.map_view.titleChanged.connect(functools.partial(_dispatch_zone_edit, edit=self._edit_zone))
            layout.addWidget(self.map_view)
        else:
            self.map_view = None
            layout.addWidget(_wrapped_label(tr(
                "Kartenvorschau nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            )))

        close_btn = QPushButton(tr("Schließen"))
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
                "bands": list(entry.get("bands") or []),
                "modes": list(entry.get("modes") or []),
                "networks": list(entry.get("networks") or []),
            })
        self._current_zones = resolved_zones
        self._render_map()

    def _render_map(self, *, initial_view: tuple[float, float, int] | None = None) -> None:
        if self.map_view is None:
            return
        show_repeaters = self.show_repeaters_check is None or self.show_repeaters_check.isChecked()
        show_labels = self.show_repeater_labels_check is None or self.show_repeater_labels_check.isChecked()
        repeaters = self._matched_repeaters if show_repeaters else []
        html = _build_map_html(
            self._current_zones, self.provider_combo.currentText(), repeaters, show_labels,
            initial_view=initial_view, editable_zones=self._edit_zone is not None,
        )
        self.map_view.setHtml(html, baseUrl=QUrl("https://cpgen.local/"))

    def _render_map_preserving_view(self) -> None:
        """Same as _render_map(), but keeps the user's current pan/zoom - see
        GeoZoneDialog._refresh_map_preserving_view()'s own docstring for the reasoning,
        identical here."""
        if self.map_view is None:
            self._render_map()
            return
        _read_map_view(self.map_view, lambda view: self._render_map(initial_view=view))

    def _load_repeaters(self) -> None:
        countries = self._countries_provider() if self._countries_provider else []
        if not countries:
            QMessageBox.information(
                self, tr("Keine Länder"),
                tr(
                    "Für die Relais-Suche werden Länder benötigt - bitte zuerst in der "
                    "Länder-Positivliste mindestens ein Land aktivieren."
                ),
            )
            return
        self.load_repeaters_btn.setEnabled(False)
        self.load_repeaters_btn.setText(tr("Lade Relais…"))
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
            spec = GeoZoneSpec(
                name="", mode=zone["mode"], radius_km=zone["radius_km"], points=zone["points"],
                bands=zone["bands"], modes=zone["modes"], networks=zone["networks"],
            )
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
        self.load_repeaters_btn.setText(
            tr("🛰️ Relais laden und anzeigen ({count} gefunden)").format(count=len(matched))
        )
        self._render_map()

    def _on_repeaters_failed(self, message: str) -> None:
        self.load_repeaters_btn.setEnabled(True)
        self.load_repeaters_btn.setText(tr("🛰️ Relais laden und anzeigen"))
        QMessageBox.warning(self, tr("Fehler beim Laden der Relais"), message)


class HotspotZoneDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Hotspot-Zone"))
        self.name_edit = QLineEdit()
        self.callsigns_editor = StringListEditor(add_label=tr("Rufzeichen"))

        form = QFormLayout()
        form.addRow(tr("Name:"), self.name_edit)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel(tr("Rufzeichen (jeweils aktuelle BrandMeister-Hotspots):")))
        layout.addWidget(self.callsigns_editor)
        layout.addWidget(buttons)
        self.resize(400, 400)

    def _on_accept(self) -> None:
        if not self.name_edit.text().strip() or not self.callsigns_editor.values():
            QMessageBox.warning(self, tr("Fehlt"), tr("Bitte Name und mindestens ein Rufzeichen angeben."))
            return
        self.accept()

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name_edit.text().strip(), "callsigns": self.callsigns_editor.values()}

    def load(self, entry: dict[str, Any]) -> None:
        self.name_edit.setText(str(entry.get("name", "")))
        self.callsigns_editor.set_values([str(c) for c in entry.get("callsigns") or []])


class HotspotZonesEditor(QWidget):
    """Sized to fit its own current rows exactly (see _update_table_height()), same "no
    fixed/expanding block, no own scrollbar - the outer QScrollArea every place this is
    used already sits in takes over instead" reasoning as StringListEditor."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: list[dict[str, Any]] = []

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels([tr("Name"), tr("Rufzeichen")])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.doubleClicked.connect(self._edit)
        self._update_table_height()

        add_btn = QPushButton(tr("+ Neue Hotspot-Zone"))
        edit_btn = QPushButton(tr("Bearbeiten"))
        remove_btn = QPushButton(tr("Entfernen"))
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
            tr("Ohne Eintrag: automatisch eine \"My Hotspots\"-Zone für das jeweilige Codeplug-Rufzeichen.")
        ))
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _refresh_row(self, row: int) -> None:
        entry = self._entries[row]
        self.table.setItem(row, 0, QTableWidgetItem(str(entry.get("name", ""))))
        self.table.setItem(row, 1, QTableWidgetItem(", ".join(entry.get("callsigns") or [])))

    def _update_table_height(self) -> None:
        """Fits self.table's own height to its current row count exactly - always at least
        one row tall, even empty, so "+ Neue Hotspot-Zone" isn't floating above a
        literally-invisible table."""
        self.table.resizeRowsToContents()
        row_height = self.table.verticalHeader().defaultSectionSize()
        content_height = max(self.table.verticalHeader().length(), row_height)
        height = content_height + 2 * self.table.frameWidth()
        if self.table.height() != height:
            self.table.setFixedHeight(height)

    def _add(self) -> None:
        dialog = HotspotZoneDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._entries.append(dialog.to_dict())
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._refresh_row(row)
            self._update_table_height()

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        dialog = HotspotZoneDialog(self)
        dialog.load(self._entries[row])
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._entries[row] = dialog.to_dict()
            self._refresh_row(row)

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            del self._entries[row]
            self._update_table_height()

    def values(self) -> list[dict[str, Any]]:
        return list(self._entries)

    def set_values(self, entries: list[dict[str, Any]]) -> None:
        self._entries = [dict(e) for e in entries]
        self.table.setRowCount(0)
        for row in range(len(self._entries)):
            self.table.insertRow(row)
            self._refresh_row(row)
        self._update_table_height()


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
        self.setWindowTitle(tr("Manueller Kanal"))

        self.callsign_edit = QLineEdit()
        self.callsign_edit.setPlaceholderText(tr("z.B. DB0XX oder DB0XX-S"))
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
        self.simplex_check = QCheckBox(tr("Simplex (TX = RX)"))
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
        self.color_code_spin.setSpecialValueText(tr("(keine)"))
        # Default for a BRAND NEW manual channel only - load() below always overwrites this
        # with whatever an existing entry actually has (including "(keine)"/0, if that's
        # genuinely what was saved) when editing one, so this never touches already-saved
        # data. Explicitly requested: "bei manuellen dmr kanälen den color code per default
        # auf 1 setzen" - 1 is the conventional default DMR color code most repeaters use.
        self.color_code_spin.setValue(1)

        self.ctcss_uplink_edit = QLineEdit()
        self.ctcss_uplink_edit.setPlaceholderText(tr("optional, Hz, z.B. 88.5 - leer = kein CTCSS"))
        self.ctcss_downlink_edit = QLineEdit()
        self.ctcss_downlink_edit.setPlaceholderText(tr("optional, Hz, z.B. 88.5 - leer = kein CTCSS"))

        self.wide_band_combo = NoWheelComboBox()
        self.wide_band_combo.addItems([tr("12,5 kHz (Standard)"), tr("25 kHz")])

        self.city_edit = QLineEdit()
        self.city_edit.setPlaceholderText(tr("optional"))
        self.state_edit = QLineEdit()
        self.state_edit.setPlaceholderText(tr("optional"))
        self.latitude_edit = QLineEdit()
        self.latitude_edit.setPlaceholderText(tr("optional, z.B. 49.9500"))
        self.longitude_edit = QLineEdit()
        self.longitude_edit.setPlaceholderText(tr("optional, z.B. 11.5750"))
        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText(tr("optional"))

        form = QFormLayout()
        form.addRow(tr("Rufzeichen/Kurzbezeichnung:"), self.callsign_edit)
        form.addRow(tr("Land:"), self.country_combo)
        form.addRow(tr("RX-Frequenz (Radio empfängt):"), self.rx_spin)
        form.addRow(self.simplex_check)
        form.addRow(tr("TX-Frequenz (Radio sendet):"), self.tx_spin)
        form.addRow(tr("Modus:"), self.mode_combo)
        form.addRow(tr("Netzwerk:"), self.network_combo)
        form.addRow(tr("Bandbreite (nur FM):"), self.wide_band_combo)
        form.addRow(tr("Farbcode (nur DMR):"), self.color_code_spin)
        form.addRow(tr("CTCSS Uplink (nur FM):"), self.ctcss_uplink_edit)
        form.addRow(tr("CTCSS Downlink (nur FM):"), self.ctcss_downlink_edit)
        form.addRow(tr("Ort:"), self.city_edit)
        form.addRow(tr("Bundesland/Kanton:"), self.state_edit)
        form.addRow(tr("Breitengrad:"), self.latitude_edit)
        form.addRow(tr("Längengrad:"), self.longitude_edit)
        form.addRow(tr("Notizen:"), self.notes_edit)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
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
            QMessageBox.warning(self, tr("Fehlt"), tr("Bitte ein Rufzeichen angeben."))
            return
        if not self.country_combo.currentText().strip():
            QMessageBox.warning(self, tr("Fehlt"), tr("Bitte ein Land angeben."))
            return
        for edit, label in (
            (self.ctcss_uplink_edit, tr("CTCSS Uplink")),
            (self.ctcss_downlink_edit, tr("CTCSS Downlink")),
            (self.latitude_edit, tr("Breitengrad")),
            (self.longitude_edit, tr("Längengrad")),
        ):
            text = edit.text().strip()
            if text:
                try:
                    float(text)
                except ValueError:
                    QMessageBox.warning(
                        self, tr("Ungültiger Wert"),
                        tr("{label}: {text!r} ist keine Zahl.").format(label=label, text=text),
                    )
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
    """"manual_channels:" list - manually-defined repeaters/simplex frequencies with no
    entry in any live source at all, merged into the same country repeater pool every
    codeplug draws from (see manual_channels.py, repeaters.build_country_repeaters()).
    Global (MainWindow's own "Manuelle Kanäle" tab) or per-codeplug (CodeplugWidget's own
    manual_channels_override, replace-not-merge onto the global list - see config.py's
    own CpgenConfig.codeplugs() docstring)."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: list[dict[str, Any]] = []

        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(
            [tr("Rufzeichen"), tr("Land"), tr("RX (MHz)"), tr("TX (MHz)"), tr("Modus"), tr("Netzwerk")]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.doubleClicked.connect(self._edit)

        add_btn = QPushButton(tr("+ Neuer Kanal"))
        edit_btn = QPushButton(tr("Bearbeiten"))
        remove_btn = QPushButton(tr("Entfernen"))
        add_btn.clicked.connect(self._add)
        edit_btn.clicked.connect(self._edit)
        remove_btn.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        for b in (add_btn, edit_btn, remove_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(_wrapped_label(tr(
            "Kanäle ohne Eintrag bei BrandMeister/repeaterbook.com/repeatermap.de (privates "
            "Relais, Vereins-Simplexfrequenz, noch nicht gelistetes neues Relais, ...) - "
            "werden der globalen Kanalliste jedes Codeplugs hinzugefügt, wie ein live "
            "gefundenes Relais."
        )))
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
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._entries.append(dialog.to_dict())
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._refresh_row(row)
            self.changed.emit()

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        dialog = ManualChannelDialog(self)
        dialog.load(self._entries[row])
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._entries[row] = dialog.to_dict()
            self._refresh_row(row)
            self.changed.emit()

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            del self._entries[row]
            self.changed.emit()

    def values(self) -> list[dict[str, Any]]:
        return list(self._entries)

    def set_values(self, entries: list[dict[str, Any]]) -> None:
        self._entries = [dict(e) for e in entries]
        self.table.setRowCount(0)
        for row in range(len(self._entries)):
            self.table.insertRow(row)
            self._refresh_row(row)
        # Unconditional, not just relying on _add()/_edit()/_remove()'s own emit calls - a
        # fresh load (or OverridableSection's own _show_global_values()/_on_toggled()
        # switching what this editor currently displays) sets every row without going
        # through those, but ZonesEditor's own manual_channels_zone_check still needs to
        # know this editor's newly-effective values changed (see
        # ZonesEditor.set_manual_channels_available()'s own docstring on why it listens to
        # this signal instead of tracking OverridableSection's local/inherited state itself).
        self.changed.emit()


@functools.lru_cache(maxsize=1)
def _cached_ov_sites() -> tuple[ov_frequenzen.OvSite, ...]:
    """DARC-DOK.yaml's own OvSite list (DOK/Ortsverband/Distrikt names only - no geocoding,
    a pure local-file parse), cached process-wide since every ZonesEditor instance (the
    global tab plus one per per-codeplug override - see OverridableSection) would otherwise
    re-parse the same ~7500-line file just to populate its own DokZonesEditor's checkboxes.
    A tuple (not a list) so the lru_cache result stays properly immutable/shareable. Empty
    if the file doesn't exist at all - DokZonesEditor shows an empty, harmless list rather
    than raising."""
    if not ov_frequenzen.DEFAULT_PATH.exists():
        return ()
    sites, _specs = ov_frequenzen.load()
    return tuple(sites)


@functools.lru_cache(maxsize=1)
def _cached_ortsverband_by_dok() -> dict[str, str]:
    """dok -> ortsverband name over _cached_ov_sites(), built once (it is looked up for every
    editor refresh while loading a config)."""
    return {site.dok: site.ortsverband for site in _cached_ov_sites()}


class _FlowLayout(QLayout):
    """Left-to-right, top-to-bottom wrapping layout: fills each line with as many child
    widgets as fit the CURRENT available width, wrapping to a new line instead of a fixed
    column count - so e.g. DokZonesEditor's per-Distrikt individual-OV checkboxes rearrange
    themselves on a window resize instead of using a column count picked once and never
    revisited. Qt has no built-in equivalent; this is the standard Qt FlowLayout example
    (C++ docs: doc.qt.io/qt-6/qtwidgets-layouts-flowlayout-example.html), ported here."""

    def __init__(self, parent=None, margin: int = 0, h_spacing: int = -1, v_spacing: int = -1):
        # Set before super().__init__(): Qt calls the invalidate() override during it.
        self._items: list = []
        # width -> wrapped height; Qt asks heightForWidth() thousands of times while a large
        # form is built. Cleared whenever items change or Qt invalidates the layout.
        self._height_cache: dict[int, int] = {}
        super().__init__(parent)
        if parent is not None:
            self.setContentsMargins(margin, margin, margin, margin)
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing

    def __del__(self):
        while self.count():
            self.takeAt(0)

    def addItem(self, item) -> None:
        self._items.append(item)
        self._height_cache.clear()

    def invalidate(self) -> None:
        self._height_cache.clear()
        super().invalidate()

    def horizontalSpacing(self) -> int:
        if self._h_spacing >= 0:
            return self._h_spacing
        return self._smart_spacing(QStyle.PixelMetric.PM_LayoutHorizontalSpacing)

    def verticalSpacing(self) -> int:
        if self._v_spacing >= 0:
            return self._v_spacing
        return self._smart_spacing(QStyle.PixelMetric.PM_LayoutVerticalSpacing)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        self._height_cache.clear()
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        height = self._height_cache.get(width)
        if height is None:
            height = self._do_layout(QRect(0, 0, width, 0), test_only=True)
            self._height_cache[width] = height
        return height

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _smart_spacing(self, pixel_metric) -> int:
        parent = self.parent()
        if parent is None:
            return -1
        if parent.isWidgetType():
            return parent.style().pixelMetric(pixel_metric, None, parent)
        return parent.spacing()

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        # PySide6's stub types getContentsMargins() as returning a bare, non-iterable
        # object - a known shiboken stub-generation gap for this C++ out-parameter method;
        # the real PySide6 binding returns the documented (left, top, right, bottom) tuple.
        left, top, right, bottom = self.getContentsMargins()  # pyright: ignore[reportGeneralTypeIssues]
        effective = rect.adjusted(left, top, -right, -bottom)
        x, y = effective.x(), effective.y()
        line_height = 0
        for item in self._items:
            widget = item.widget()
            h_space = self.horizontalSpacing()
            if h_space == -1:
                h_space = widget.style().layoutSpacing(
                    QSizePolicy.ControlType.CheckBox, QSizePolicy.ControlType.CheckBox, Qt.Orientation.Horizontal
                )
            v_space = self.verticalSpacing()
            if v_space == -1:
                v_space = widget.style().layoutSpacing(
                    QSizePolicy.ControlType.CheckBox, QSizePolicy.ControlType.CheckBox, Qt.Orientation.Vertical
                )
            next_x = x + item.sizeHint().width() + h_space
            if next_x - h_space > effective.right() and line_height > 0:
                x = effective.x()
                y = y + line_height + v_space
                next_x = x + item.sizeHint().width() + h_space
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))
            x = next_x
            line_height = max(line_height, item.sizeHint().height())
        return y + line_height - rect.y() + bottom


class _FlowContainer(QWidget):
    """A QWidget hosting a _FlowLayout whose own minimum height tracks that layout's real
    wrapped height for the CURRENT width. Confirmed empirically (not just from Qt docs) that
    QVBoxLayout does NOT reliably use a height-for-width child's own heightForWidth() when
    distributing vertical space, even with every sizePolicy().setHeightForWidth(True) the
    docs call for set correctly at every level of the widget chain - the item's own
    hasHeightForWidth() correctly comes back True and heightForWidth() returns the right
    number, but the actual geometry QVBoxLayout hands out stays a small, wrong default,
    silently hiding wrapped rows under whatever gets stacked below (this is exactly how
    DokZonesEditor's individual-OV checkboxes went "missing" - present in the layout, just
    rendered underneath several subsequent Distrikt rows). Recomputing and pinning the
    container's OWN minimum height on every resize sidesteps that negotiation entirely -
    once minimumHeight() is set, the parent layout treats this like any normal fixed-content
    widget, no height-for-width negotiation needed at all."""

    def hasHeightForWidth(self) -> bool:
        # The height is pinned via minimumHeight() (see resizeEvent()); advertising
        # height-for-width to parent layouts made them size to the narrowest-width wrapping.
        return False

    def sizeHint(self) -> QSize:
        """The default hint asks the layout's heightForWidth() at the hint's own (narrow)
        width - many wrapped rows, e.g. a huge empty band under the main toolbar that never
        shrank again. The height the container really needs at its CURRENT width is what
        resizeEvent() pins as minimumHeight(), so use that."""
        hint = super().sizeHint()
        flow_layout = self.layout()
        single_row = flow_layout.minimumSize().height() if isinstance(flow_layout, _FlowLayout) else 0
        return QSize(hint.width(), max(self.minimumHeight(), single_row))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        flow_layout = self.layout()
        if isinstance(flow_layout, _FlowLayout):
            needed_height = flow_layout.heightForWidth(event.size().width())
            if needed_height != self.minimumHeight():
                self.setMinimumHeight(needed_height)


# DOK-/Distrikt-picker map polygon fill colors, one per roaming-status combination -
# explicitly requested: "in der kartenauswahl für distrikt und dok die zonen färben:
# Normal, DMR-Roaming, GPS-Roaming. Wenn DMR- und GPS-Roaming, zweifarbig in farbe von
# DMR-Roaming und GPS-Roaming schraffieren." DMR-Roaming reuses ROAMING_MEMBER_OUTLINE_COLOR's
# own red, keeping "red = DMR roaming" consistent with the main channel map's own roaming-
# member outline; GPS-Roaming gets its own, otherwise-unused blue. Both together render as a
# diagonal two-color hatch (an SVG <pattern>, injected once per map - see
# _dok_roaming_hatch_defs_js() - since Leaflet itself has no pattern-fill support and no
# such plugin is loaded here) instead of either flat color alone.
_DOK_ZONE_UNSELECTED_COLOR = "#9e9e9e"
_DOK_ZONE_NORMAL_COLOR = "#2e7d32"
_DOK_ZONE_DMR_ROAMING_COLOR = ROAMING_MEMBER_OUTLINE_COLOR
_DOK_ZONE_GPS_ROAMING_COLOR = "#1e6fff"
_DOK_ZONE_SCAN_COLOR = "#8e44ad"
#: Prefix of the SVG hatch patterns the map JS generates for cells with two or three of the
#: DMR-roaming / GPS-roaming / scan-list flags set (one pattern per combination, see
#: ensureHatchPatterns() in _dok_roaming_map_script()).
_DOK_ZONE_HATCH_PATTERN_PREFIX = "cpgen-dok-hatch"


def _dok_roaming_map_script(
    message_prefix: str, gps_roaming_supported: bool = True, scan_supported: bool = True,
) -> str:
    """Shared JS for both DokMapPickerDialog's and DistriktMapPickerDialog's own map: the
    fill (unselected/normal/DMR-roaming/GPS-roaming/scan list - one solid colour each; two or
    three of the flags at once are hatched in the colours of those flags), the one-time hatch
    <pattern> definitions for the mixed cases, and the right-click context menu toggling a
    cell's own DMR-/GPS-roaming and scan-list flags - explicitly requested: "per rechtsklick auf dok oder
    distrik zone in der karte DMR- und GPS-Roaming per Kontextmenü ein- und ausschalten per
    checkbox". `message_prefix` ("cpgen-dok-roaming" or "cpgen-distrikt-roaming") keeps the
    two pickers' own document.title messages from ever being confused for one another, same
    reasoning as their existing "cpgen-dok-picker:"/"cpgen-distrikt-picker:" selection
    messages. Assumes the embedding page already defines `map`, `selectedKeys` (a JS `Set`),
    `dmrRoaming`/`gpsRoaming`/`scanRoaming` (JS `Set`s), and `cellLayers` (key -> a single layer OR an
    array of layers, both handled - see `asLayerArray()` below) before this script runs.

    `gps_roaming_supported` (default True) greys out the GPS-Roaming checkbox in the
    right-click popup - matches RoamingZonesEditor.set_gps_roaming_supported()'s own "grey
    out, don't hide" choice for Hytera (no GPS-Roaming concept at all): the checkbox stays
    visible (still shows a previously-set flag, consistent with the checklists' own
    unchanged-but-disabled state) but gets a real `disabled` attribute, so it can't be
    (re-)toggled while a manufacturer with no use for it is selected. `scan_supported` does
    the same for the scan-list checkbox (OpenGD77 has no scan-list concept)."""
    return f"""
  // Forces Leaflet to create its SVG renderer/root <svg> immediately, before any polygon
  // is added - needed so the hatch <pattern> def below always has a real <svg> to attach
  // to, even for the very first cell that might already need it (a lazily-created renderer,
  // Leaflet's own default, would only exist AFTER the first polygon's own addTo(map) call).
  var svgRenderer = L.svg().addTo(map);

  var FLAG_COLORS = {{dmr: '{_DOK_ZONE_DMR_ROAMING_COLOR}', gps: '{_DOK_ZONE_GPS_ROAMING_COLOR}', scan: '{_DOK_ZONE_SCAN_COLOR}'}};

  function hatchId(dmr, gps, scan) {{
    return '{_DOK_ZONE_HATCH_PATTERN_PREFIX}-' + (dmr ? 'd' : '') + (gps ? 'g' : '') + (scan ? 's' : '');
  }}

  // One diagonal-stripe pattern per mixed combination (DMR+GPS, DMR+scan, GPS+scan, all three),
  // stripes in the colours of the flags that are set.
  function ensureHatchPatterns() {{
    var svg = map.getPanes().overlayPane.querySelector('svg');
    if (!svg || svg.querySelector('#' + hatchId(true, true, false))) {{ return; }}
    var defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
    var html = '';
    [[true, true, false], [true, false, true], [false, true, true], [true, true, true]].forEach(function(c) {{
      var colors = [];
      if (c[0]) {{ colors.push(FLAG_COLORS.dmr); }}
      if (c[1]) {{ colors.push(FLAG_COLORS.gps); }}
      if (c[2]) {{ colors.push(FLAG_COLORS.scan); }}
      var stripe = 5, width = stripe * colors.length;
      html += '<pattern id="' + hatchId(c[0], c[1], c[2]) + '" patternUnits="userSpaceOnUse" width="' + width +
        '" height="10" patternTransform="rotate(45)">';
      colors.forEach(function(color, i) {{
        html += '<rect x="' + (i * stripe) + '" width="' + stripe + '" height="10" fill="' + color + '"></rect>';
      }});
      html += '</pattern>';
    }});
    defs.innerHTML = html;
    svg.appendChild(defs);
  }}
  ensureHatchPatterns();

  function asLayerArray(layerOrLayers) {{
    return Array.isArray(layerOrLayers) ? layerOrLayers : [layerOrLayers];
  }}

  function cellStyle(selected, dmr, gps, scan) {{
    var fillColor = '{_DOK_ZONE_UNSELECTED_COLOR}';
    var fillOpacity = 0.15;
    if (selected) {{
      fillOpacity = 0.6;
      var count = (dmr ? 1 : 0) + (gps ? 1 : 0) + (scan ? 1 : 0);
      if (count >= 2) {{ fillColor = 'url(#' + hatchId(dmr, gps, scan) + ')'; }}
      else if (dmr) {{ fillColor = FLAG_COLORS.dmr; }}
      else if (gps) {{ fillColor = FLAG_COLORS.gps; }}
      else if (scan) {{ fillColor = FLAG_COLORS.scan; }}
      else {{ fillColor = '{_DOK_ZONE_NORMAL_COLOR}'; }}
    }}
    return {{color: '#333333', weight: 1, fillColor: fillColor, fillOpacity: fillOpacity}};
  }}

  function refreshCellStyle(key) {{
    var layers = cellLayers[key];
    if (!layers) {{ return; }}
    var style = cellStyle(selectedKeys.has(key), dmrRoaming.has(key), gpsRoaming.has(key), scanRoaming.has(key));
    asLayerArray(layers).forEach(function(layer) {{ layer.setStyle(style); }});
  }}

  function setCellSelected(key, selected) {{
    if (selected) {{ selectedKeys.add(key); }} else {{ selectedKeys.delete(key); }}
    refreshCellStyle(key);
  }}

  function setCellRoaming(key, kind, value) {{
    var set = kind === 'dmr' ? dmrRoaming : (kind === 'gps' ? gpsRoaming : scanRoaming);
    if (value) {{ set.add(key); }} else {{ set.delete(key); }}
    refreshCellStyle(key);
  }}

  function toggleRoaming(key, kind, checked) {{
    setCellRoaming(key, kind, checked);
    document.title = '{message_prefix}:' + kind + ':' + key + ':' + (checked ? '1' : '0') + ':' + Date.now();
  }}

  function attrKey(key) {{
    // JSON.stringify() always double-quotes its output - embedding that raw inside an
    // onchange="..." attribute (itself double-quote-delimited) let the browser's own HTML
    // parser treat the FIRST embedded quote as the attribute's own closing quote, silently
    // truncating onchange down to just "toggleRoaming(" and dumping the rest of the intended
    // handler text as bogus extra attributes on the <input> instead - confirmed live (real
    // DevTools inspection of the parsed DOM) as the reason a right-click popup's DMR-/GPS-
    // Roaming checkbox had NO effect at all, however it was clicked: "hat der Haken überhaupt
    // eine Wirkung?" HTML-entity-escaping the embedded quotes here (decoded back to real `"`
    // by the browser before the attribute text is ever parsed as JS) fixes it without
    // changing the attribute's own delimiter or quoting convention anywhere else.
    return JSON.stringify(key).replace(/"/g, '&quot;');
  }}

  function openRoamingContextMenu(key, label, latlng) {{
    if (!selectedKeys.has(key)) {{
      L.popup().setLatLng(latlng).setContent(
        '<i>{tr("Erst per Klick als Zone auswählen, bevor DMR-/GPS-Roaming und Scanliste aktivierbar sind.")}</i>'
      ).openOn(map);
      return;
    }}
    var dmrChecked = dmrRoaming.has(key) ? 'checked' : '';
    var gpsChecked = gpsRoaming.has(key) ? 'checked' : '';
    var scanChecked = scanRoaming.has(key) ? 'checked' : '';
    var html = '<div style="font-size:13px;min-width:170px">' +
      '<div style="font-weight:bold;margin-bottom:6px">' + label + '</div>' +
      '<label style="display:block;margin-bottom:4px">' +
      '<input type="checkbox" ' + dmrChecked + ' onchange="toggleRoaming(' +
      attrKey(key) + ', \\'dmr\\', this.checked)"> DMR-Roaming</label>' +
      '<label style="display:block;margin-bottom:4px{"" if gps_roaming_supported else ";color:#999"}">' +
      '<input type="checkbox" ' + gpsChecked + ' {"" if gps_roaming_supported else "disabled "}onchange="toggleRoaming(' +
      attrKey(key) + ', \\'gps\\', this.checked)"> GPS-Roaming</label>' +
      '<label style="display:block{"" if scan_supported else ";color:#999"}">' +
      '<input type="checkbox" ' + scanChecked + ' {"" if scan_supported else "disabled "}onchange="toggleRoaming(' +
      attrKey(key) + ', \\'scan\\', this.checked)"> {tr("Scanliste")}</label>' +
      '</div>';
    L.popup({{closeButton: true}}).setLatLng(latlng).setContent(html).openOn(map);
  }}
"""


def _dok_roaming_legend_html() -> str:
    """A function, not a module-level constant: its text goes through tr(), which must be
    resolved when a picker dialog actually opens (after i18n.load_language_preference() has
    run in main()) - not once, frozen, at config_gui.py's own import time."""

    def stripes(*colors: str) -> str:
        parts = []
        for index, color in enumerate(colors):
            parts.append(f"{color} {index * 4}px, {color} {(index + 1) * 4}px")
        return "repeating-linear-gradient(45deg, " + ", ".join(parts) + ")"

    dmr, gps, scan = _DOK_ZONE_DMR_ROAMING_COLOR, _DOK_ZONE_GPS_ROAMING_COLOR, _DOK_ZONE_SCAN_COLOR
    rows = [
        (_DOK_ZONE_NORMAL_COLOR, tr("Normal")),
        (dmr, "DMR-Roaming"),
        (gps, "GPS-Roaming"),
        (scan, tr("Scanliste")),
        (stripes(dmr, gps), tr("DMR- + GPS-Roaming")),
        (stripes(dmr, scan), tr("DMR-Roaming + Scanliste")),
        (stripes(gps, scan), tr("GPS-Roaming + Scanliste")),
        (stripes(dmr, gps, scan), tr("DMR- + GPS-Roaming + Scanliste")),
    ]
    body = "\n  ".join(
        f'<div><span class="cpgen-swatch" style="background:{background}"></span>{label}</div>'
        for background, label in rows
    )
    return f"""<div class="cpgen-roaming-legend">
  {body}
</div>"""

_DOK_ROAMING_LEGEND_CSS = """
  .cpgen-roaming-legend {
    position: fixed; right: 8px; top: 8px; z-index: 1000; background: rgba(255, 255, 255, 0.92);
    border: 1px solid #888; border-radius: 4px; padding: 6px 8px; font-size: 12px; color: #222;
  }
  .cpgen-roaming-legend div { white-space: nowrap; margin: 2px 0; }
  .cpgen-swatch {
    display: inline-block; width: 14px; height: 14px; margin-right: 6px; vertical-align: middle;
    border: 1px solid #333;
  }
"""


def _build_dok_picker_map_html(
    cells: list[tuple[str, str, list[tuple[float, float]]]], selected_doks: set[str],
    dmr_roaming: set[str], gps_roaming: set[str], gps_roaming_supported: bool = True,
    scan_roaming: set[str] | None = None, scan_supported: bool = True,
) -> str:
    """A dedicated Leaflet map for DokMapPickerDialog - one clickable polygon per known
    Ortsverband's own real Voronoi cell (`cells`: (dok, label, polygon) triples, from
    codeplug._dok_group_data()'s own cell_by_dok - computed once over EVERY known site
    regardless of selection, see that function's own docstring), colored by whether it's
    currently individually selected, and (if selected) by its own DMR-/GPS-roaming status
    (`dmr_roaming`/`gps_roaming` - see _dok_roaming_map_script()'s own docstring) - a legend
    for all four fill states sits in the map's own top-right corner
    (_DOK_ROAMING_LEGEND_HTML). Left-clicking a cell toggles its SELECTION, reported back to
    Python via the same document.title trick RadioHorizonDialog's own map already uses (a
    QWebEngineView has no other JS->Python call channel): encodes
    "cpgen-dok-picker:<dok>:<timestamp>" so even a second click on the SAME cell (nothing
    else changing the title in between) still fires its own titleChanged. Right-clicking an
    already-selected cell opens a small popup with two checkboxes toggling that cell's own
    DMR-/GPS-roaming flags instead (see _dok_roaming_map_script()'s own
    openRoamingContextMenu()/toggleRoaming()), reported back via a
    "cpgen-dok-roaming:<kind>:<dok>:<0-or-1>:<timestamp>" message on the SAME channel. The
    Python side then calls setCellSelected()/setCellRoaming() back in to update just that
    one cell's fill, rather than reloading this whole page for every click - no scroll/zoom/
    click-to-enable state lost that way, unlike a full re-render would cause."""
    payload = [
        {"dok": dok, "label": label, "points": [[lat, lon] for lat, lon in polygon]}
        for dok, label, polygon in cells
        if len(polygon) >= 3
    ]
    all_points = [point for entry in payload for point in entry["points"]]
    center = all_points[0] if all_points else [51.1657, 10.4515]
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  html, body, #map {{ height: 100%; margin: 0; }}
  .cpgen-dok-hint {{
    position: fixed; left: 8px; bottom: 8px; z-index: 1000; background: rgba(255, 255, 255, 0.92);
    border: 1px solid #888; border-radius: 4px; padding: 6px 8px; font-size: 12px; color: #222;
  }}
{_DOK_ROAMING_LEGEND_CSS}
</style>
</head><body>
<div id="map"></div>
<div class="cpgen-dok-hint">{tr("Klick auf eine Zelle wählt das zugehörige DOK aus oder ab. Rechtsklick auf eine ausgewählte Zelle schaltet DMR-/GPS-Roaming und Scanliste um.")}</div>
{_dok_roaming_legend_html()}
<script>
  // Always on, unlike the click-to-enable dance the main channel map uses (see its own
  // comment) - that pattern exists so scrolling PAST an embedded map in a bigger scrollable
  // page doesn't accidentally zoom it; this dialog's only content IS the map (plus a Close
  // button), so there is nothing else a wheel-over-the-map could be trying to scroll -
  // confirmed live: with scrollWheelZoom off here, the wheel event fell through to
  // whatever was behind this dialog instead of zooming, which is never what's wanted.
  var map = L.map('map', {{scrollWheelZoom: true}}).setView({json.dumps(center)}, 7);
  L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
    maxZoom: 19, attribution: '© OpenStreetMap contributors'
  }}).addTo(map);

  var selectedKeys = new Set({json.dumps(sorted(selected_doks))});
  var dmrRoaming = new Set({json.dumps(sorted(dmr_roaming))});
  var gpsRoaming = new Set({json.dumps(sorted(gps_roaming))});
  var scanRoaming = new Set({json.dumps(sorted(scan_roaming or set()))});
  var cellLayers = {{}};
  var bounds = [];
{_dok_roaming_map_script("cpgen-dok-roaming", gps_roaming_supported, scan_supported)}
  var cells = {json.dumps(payload)};
  cells.forEach(function(c) {{
    var selected = selectedKeys.has(c.dok);
    var layer = L.polygon(c.points, cellStyle(selected, dmrRoaming.has(c.dok), gpsRoaming.has(c.dok), scanRoaming.has(c.dok))).addTo(map);
    layer.bindTooltip(c.label);
    layer.on('click', function() {{
      document.title = 'cpgen-dok-picker:' + c.dok + ':' + Date.now();
    }});
    layer.on('contextmenu', function(e) {{
      L.DomEvent.preventDefault(e);
      openRoamingContextMenu(c.dok, c.label, e.latlng);
    }});
    cellLayers[c.dok] = layer;
    c.points.forEach(function(p) {{ bounds.push(p); }});
  }});

  function fitAllBounds() {{
    if (bounds.length > 0) {{
      map.invalidateSize();
      map.fitBounds(bounds, {{padding: [20, 20]}});
    }}
  }}
  fitAllBounds();
  map.whenReady(function() {{
    setTimeout(fitAllBounds, 0);
    setTimeout(fitAllBounds, 200);
  }});
  map.on('resize', fitAllBounds);
</script>
</body></html>"""


class DokMapPickerDialog(QDialog):
    """Map-based alternative to DokZonesEditor's own individual-OV checkboxes, explicitly
    requested: every known Ortsverband's real Voronoi cell (codeplug._dok_group_data(),
    computed once over ALL sites, not just selected ones) drawn as a clickable polygon,
    colored by whether it's currently individually selected, and (if selected) by its own
    DMR-/GPS-roaming status. Left-clicking toggles ONLY that one OV's own individual
    checkbox (via `check_by_dok`, the owning DokZonesEditor's own self._check_by_dok) -
    deliberately not "+ auch alle DOKs im Distrikt" or the Distrikt zone itself, matching
    the same "three independent, additive mechanisms" model DokZonesEditor's own docstring
    already describes; this is just another way to operate the third one. Not a separate
    data model of its own - toggling here immediately flips the real checkbox, so
    DokZonesEditor's own changed signal, selected_doks(), etc. all stay authoritative and in
    sync without this dialog needing to duplicate any of it.

    Right-clicking an already-selected cell's own DMR-/GPS-roaming checkboxes (see
    _dok_roaming_map_script()) calls `on_roaming_toggle(dok, "dmr"-or-"gps", checked)` -
    same "immediately flips the real, live RoamingZonesEditor checklist, never a separate
    copy" design as the selection checkboxes above, just one level removed (DokZonesEditor
    owns the callback, since it's the one holding the RoamingZonesEditor reference - see its
    own set_roaming_zones_editor())."""

    def __init__(
        self, cells: list[tuple[str, str, list[tuple[float, float]]]],
        check_by_dok: dict[str, "_DokItemCheck"], dmr_roaming: set[str], gps_roaming: set[str],
        on_roaming_toggle: Callable[[str, str, bool], None], parent=None, gps_roaming_supported: bool = True,
        scan_roaming: set[str] | None = None, scan_supported: bool = True,
    ):
        super().__init__(parent)
        self.setWindowTitle(tr("DOK-Auswahl auf der Karte"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(1000, 750)
        self._check_by_dok = check_by_dok
        self._on_roaming_toggle = on_roaming_toggle
        self._gps_roaming_supported = gps_roaming_supported
        self._scan_supported = scan_supported
        layout = QVBoxLayout(self)
        if QWebEngineView is not None:
            self.map_view = QWebEngineView()
            self.map_view.titleChanged.connect(self._on_title_changed)
            selected = {dok for dok, check in check_by_dok.items() if check.isChecked()}
            self.map_view.setHtml(
                _build_dok_picker_map_html(
                    cells, selected, dmr_roaming, gps_roaming, gps_roaming_supported,
                    scan_roaming, scan_supported,
                ),
                baseUrl=QUrl("https://cpgen.local/"),
            )
            layout.addWidget(self.map_view)
        else:
            self.map_view = None
            layout.addWidget(_wrapped_label(tr(
                "Kartenauswahl nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            )))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

    def _on_title_changed(self, title: str) -> None:
        if title.startswith("cpgen-dok-picker:"):
            _prefix, dok, _timestamp = title.split(":", 2)
            check = self._check_by_dok.get(dok)
            if check is None:
                return
            check.setChecked(not check.isChecked())
            if self.map_view is not None:
                selected_js = "true" if check.isChecked() else "false"
                self.map_view.page().runJavaScript(f"setCellSelected({json.dumps(dok)}, {selected_js});")
        elif title.startswith("cpgen-dok-roaming:"):
            _prefix, kind, dok, flag, _timestamp = title.split(":", 4)
            if (kind == "gps" and not self._gps_roaming_supported) or (kind == "scan" and not self._scan_supported):
                return  # defense in depth - the checkbox is already `disabled` in the JS itself
            self._on_roaming_toggle(dok, kind, flag == "1")


def _build_distrikt_picker_map_html(
    cells: list[tuple[str, str, list[list[tuple[float, float]]]]], selected_distrikte: set[str],
    dmr_roaming: set[str], gps_roaming: set[str], gps_roaming_supported: bool = True,
    scan_roaming: set[str] | None = None, scan_supported: bool = True,
) -> str:
    """A dedicated Leaflet map for DistriktMapPickerDialog - one clickable territory per
    DARC-Distrikt (`cells`: (distrikt, label, polygons) triples, `polygons` a LIST since
    codeplug._merge_distrikt_cells() can return more than one piece for a genuinely
    disconnected Distrikt - see its own docstring), colored by whether its own "Zone
    erzeugen" checkbox is currently checked, and (if checked) by its own DMR-/GPS-roaming
    status (`dmr_roaming`/`gps_roaming` - see _dok_roaming_map_script()'s own docstring,
    shared with _build_dok_picker_map_html()) - same legend, top-right corner
    (_DOK_ROAMING_LEGEND_HTML). Left-clicking any one of a Distrikt's own polygons toggles
    that Distrikt's own SELECTION, reported back to Python via the same document.title trick
    _build_dok_picker_map_html() already uses (a QWebEngineView has no other JS->Python call
    channel), just with its own "cpgen-distrikt-picker:"/"cpgen-distrikt-roaming:" prefixes
    so the two pickers, if ever open at once, can never be confused for one another.
    Right-clicking an already-selected Distrikt's polygon opens the same DMR-/GPS-roaming
    popup the DOK picker offers, toggling that Distrikt's own flags instead of one OV's. The
    Python side then calls setCellSelected()/setCellRoaming() back in to update every one of
    that Distrikt's own polygons' fill, rather than reloading this whole page for every
    click - no scroll/zoom/click-to-enable state lost that way, unlike a full re-render
    would cause."""
    payload = [
        {
            "distrikt": distrikt, "label": label,
            "polygons": [[[lat, lon] for lat, lon in polygon] for polygon in polygons if len(polygon) >= 3],
        }
        for distrikt, label, polygons in cells
        if any(len(polygon) >= 3 for polygon in polygons)
    ]
    all_points = [point for entry in payload for polygon in entry["polygons"] for point in polygon]
    center = all_points[0] if all_points else [51.1657, 10.4515]
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  html, body, #map {{ height: 100%; margin: 0; }}
  .cpgen-dok-hint {{
    position: fixed; left: 8px; bottom: 8px; z-index: 1000; background: rgba(255, 255, 255, 0.92);
    border: 1px solid #888; border-radius: 4px; padding: 6px 8px; font-size: 12px; color: #222;
  }}
{_DOK_ROAMING_LEGEND_CSS}
</style>
</head><body>
<div id="map"></div>
<div class="cpgen-dok-hint">{tr("Klick auf ein Gebiet wählt das zugehörige Distrikt aus oder ab. Rechtsklick auf ein ausgewähltes Gebiet schaltet DMR-/GPS-Roaming und Scanliste um.")}</div>
{_dok_roaming_legend_html()}
<script>
  // Always on - see _build_dok_picker_map_html()'s identical comment on why the
  // click-to-enable dance the main channel map uses doesn't apply to a dialog whose only
  // content IS the map.
  var map = L.map('map', {{scrollWheelZoom: true}}).setView({json.dumps(center)}, 6);
  L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
    maxZoom: 19, attribution: '© OpenStreetMap contributors'
  }}).addTo(map);

  var selectedKeys = new Set({json.dumps(sorted(selected_distrikte))});
  var dmrRoaming = new Set({json.dumps(sorted(dmr_roaming))});
  var gpsRoaming = new Set({json.dumps(sorted(gps_roaming))});
  var scanRoaming = new Set({json.dumps(sorted(scan_roaming or set()))});
  var cellLayers = {{}};
  var bounds = [];
{_dok_roaming_map_script("cpgen-distrikt-roaming", gps_roaming_supported, scan_supported)}
  var cells = {json.dumps(payload)};
  cells.forEach(function(c) {{
    var selected = selectedKeys.has(c.distrikt);
    var style = cellStyle(selected, dmrRoaming.has(c.distrikt), gpsRoaming.has(c.distrikt), scanRoaming.has(c.distrikt));
    var layers = c.polygons.map(function(points) {{
      var layer = L.polygon(points, style).addTo(map);
      layer.bindTooltip(c.label);
      layer.on('click', function() {{
        document.title = 'cpgen-distrikt-picker:' + c.distrikt + ':' + Date.now();
      }});
      layer.on('contextmenu', function(e) {{
        L.DomEvent.preventDefault(e);
        openRoamingContextMenu(c.distrikt, c.label, e.latlng);
      }});
      points.forEach(function(p) {{ bounds.push(p); }});
      return layer;
    }});
    cellLayers[c.distrikt] = layers;
  }});

  function fitAllBounds() {{
    if (bounds.length > 0) {{
      map.invalidateSize();
      map.fitBounds(bounds, {{padding: [20, 20]}});
    }}
  }}
  fitAllBounds();
  map.whenReady(function() {{
    setTimeout(fitAllBounds, 0);
    setTimeout(fitAllBounds, 200);
  }});
  map.on('resize', fitAllBounds);
</script>
</body></html>"""


class DistriktMapPickerDialog(QDialog):
    """Map-based alternative to DokZonesEditor's own "Zone erzeugen" checkboxes, explicitly
    requested ("wie den DOK Karteneditor auch einen Editor für Distrikte"): every DARC-
    Distrikt's own real territory (the union of its member OVs' Voronoi cells -
    codeplug._merge_distrikt_cells(), the same shape its own zone ends up with, computed
    once over ALL Distrikte regardless of selection) drawn as one or more clickable
    polygons, colored by whether that Distrikt is currently selected, and (if selected) by
    its own DMR-/GPS-roaming status. Left-clicking any one of a Distrikt's own polygons
    toggles ONLY that Distrikt's own `zone_check` (via `check_by_distrikt`, the owning
    DokZonesEditor's own self._zone_checks) - never any individual OV checkbox, matching
    DokMapPickerDialog's own "not a separate data model of its own" design: toggling here
    immediately flips the real checkbox, so DokZonesEditor's own changed signal,
    selected_distrikte(), etc. all stay authoritative and in sync without this dialog
    needing to duplicate any of it.

    Right-clicking an already-selected Distrikt's own DMR-/GPS-roaming checkboxes calls
    `on_roaming_toggle(distrikt, "dmr"-or-"gps", checked)` - same design as
    DokMapPickerDialog's own identical callback, just for Distrikt names instead of DOK
    codes (see its own docstring)."""

    def __init__(
        self, cells: list[tuple[str, str, list[list[tuple[float, float]]]]],
        check_by_distrikt: dict[str, QCheckBox], dmr_roaming: set[str], gps_roaming: set[str],
        on_roaming_toggle: Callable[[str, str, bool], None], parent=None, gps_roaming_supported: bool = True,
        scan_roaming: set[str] | None = None, scan_supported: bool = True,
    ):
        super().__init__(parent)
        self.setWindowTitle(tr("Distrikt-Auswahl auf der Karte"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(1000, 750)
        self._check_by_distrikt = check_by_distrikt
        self._on_roaming_toggle = on_roaming_toggle
        self._gps_roaming_supported = gps_roaming_supported
        self._scan_supported = scan_supported
        layout = QVBoxLayout(self)
        if QWebEngineView is not None:
            self.map_view = QWebEngineView()
            self.map_view.titleChanged.connect(self._on_title_changed)
            selected = {distrikt for distrikt, check in check_by_distrikt.items() if check.isChecked()}
            self.map_view.setHtml(
                _build_distrikt_picker_map_html(
                    cells, selected, dmr_roaming, gps_roaming, gps_roaming_supported,
                    scan_roaming, scan_supported,
                ),
                baseUrl=QUrl("https://cpgen.local/"),
            )
            layout.addWidget(self.map_view)
        else:
            self.map_view = None
            layout.addWidget(_wrapped_label(tr(
                "Kartenauswahl nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            )))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

    def _on_title_changed(self, title: str) -> None:
        if title.startswith("cpgen-distrikt-picker:"):
            _prefix, distrikt, _timestamp = title.split(":", 2)
            check = self._check_by_distrikt.get(distrikt)
            if check is None:
                return
            check.setChecked(not check.isChecked())
            if self.map_view is not None:
                selected_js = "true" if check.isChecked() else "false"
                self.map_view.page().runJavaScript(f"setCellSelected({json.dumps(distrikt)}, {selected_js});")
        elif title.startswith("cpgen-distrikt-roaming:"):
            _prefix, kind, distrikt, flag, _timestamp = title.split(":", 4)
            if (kind == "gps" and not self._gps_roaming_supported) or (kind == "scan" and not self._scan_supported):
                return  # defense in depth - the checkbox is already `disabled` in the JS itself
            self._on_roaming_toggle(distrikt, kind, flag == "1")


#: Item data role holding "is this DOK selected" (a bool). Deliberately NOT Qt's check state:
#: a selected entry is shown by a blue highlight and bold text only, without any check box.
_DOK_SELECTED_ROLE = Qt.ItemDataRole.UserRole + 1


def _dok_item_selected(item: "QListWidgetItem") -> bool:
    return bool(item.data(_DOK_SELECTED_ROLE))


def _style_dok_item(item: "QListWidgetItem") -> None:
    """Selected entries are marked blue (system highlight colour) with bold text - no check box."""
    selected = _dok_item_selected(item)
    font = item.font()
    font.setBold(selected)
    item.setFont(font)
    if selected:
        tint = QGuiApplication.palette().color(QPalette.ColorRole.Highlight)
        tint.setAlpha(95)
        item.setBackground(QBrush(tint))
    else:
        item.setBackground(QBrush())


@functools.lru_cache(maxsize=1)
def _dok_catalog() -> "tuple[tuple[str, ...], dict[str, list[tuple[str, str]]], dict[str, str]]":
    """The Ortsverband catalog every DokZonesEditor needs - Distrikte, per Distrikt the sorted
    (dok, label) entries, dok -> Ortsverband name - computed ONCE per process from the DARC
    file instead of again for every editor (every codeplug tab has one)."""
    sites = list(_cached_ov_sites())
    ortsverband_by_dok = {site.dok: site.ortsverband for site in sites}
    doks_by_distrikt: dict[str, list[str]] = {}
    for site in sites:
        if site.distrikt:
            doks_by_distrikt.setdefault(site.distrikt, []).append(site.dok)
    entries_by_distrikt = {
        distrikt: [
            (dok, f"{dok} {ortsverband_by_dok.get(dok, '')}".strip())
            for dok in sorted(doks)  # plain string sort by DOK code, not by Ortsverband name
        ]
        for distrikt, doks in doks_by_distrikt.items()
    }
    return tuple(ov_frequenzen.all_distrikte(sites)), entries_by_distrikt, ortsverband_by_dok


class _DokItemCheck:
    """Checkbox-like handle (isChecked()/setChecked()) for one item of a _DokCheckList - what
    DokZonesEditor's callers (map pickers, selected_doks(), the bulk buttons) always used on
    the former per-Ortsverband QCheckBox widgets, so none of them needed to change."""

    __slots__ = ("_item",)

    def __init__(self, item: "QListWidgetItem"):
        self._item = item

    def isChecked(self) -> bool:
        return _dok_item_selected(self._item)

    def setChecked(self, checked: bool) -> None:
        self._item.setData(_DOK_SELECTED_ROLE, bool(checked))
        _style_dok_item(self._item)  # also while the list's signals are blocked


class _ToggleList(QListWidget):
    """Wrapping list of entries that toggle on a click: a selected entry is marked blue and bold,
    there is no check box (see _style_dok_item()). Shared by the DOK zone selection
    (_DokCheckList) and the roaming/scan-list selections (_RoamingNameChecklist) so they look
    and behave the same. The selection lives in the _DOK_SELECTED_ROLE item data; changing it
    raises itemChanged. The list is always exactly as tall as its rows need: no scroll bars,
    nothing hidden - the surrounding page scrolls instead."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(2)
        # Transparent background via the palette, NOT a style sheet: a style sheet on an item
        # view switches it to QStyleSheetStyle and changes how its items are drawn.
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Base, Qt.GlobalColor.transparent)
        self.setPalette(palette)
        self.viewport().setAutoFillBackground(False)
        self.itemClicked.connect(self._toggle_item)
        self.itemChanged.connect(self._style_changed_item)

    def _style_changed_item(self, item: "QListWidgetItem") -> None:
        # Styling the item (font/background) itself raises itemChanged again - keep that quiet.
        was_blocked = self.blockSignals(True)
        try:
            _style_dok_item(item)
        finally:
            self.blockSignals(was_blocked)

    def _toggle_item(self, item: "QListWidgetItem") -> None:
        item.setData(_DOK_SELECTED_ROLE, not _dok_item_selected(item))

    def _fit_height(self) -> None:
        self.doItemsLayout()
        height = (self.contentsSize().height() if self.count() else 24) + 2 * self.frameWidth() + 4
        if height != self.height():
            self.setFixedHeight(height)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_height()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._fit_height()

    def sizeHint(self) -> QSize:
        return QSize(200, max(24, self.height()))


class _CollapsibleGroupBox(QGroupBox):
    """A QGroupBox whose contents fold away: click the title (▾ open / ▸ closed) or use
    set_collapsed(). Drop-in for QGroupBox - build it and its layout the usual way; the layout
    is moved into a content widget the first time the box is collapsed. A box that is disabled
    (e.g. inside an inherited-values view) does not receive title clicks - use the
    "Alle auf-/zuklappen" buttons there (_set_all_sections_collapsed())."""

    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self._base_title = title
        self._collapsed = False
        self._content: QWidget | None = None
        self._refresh_title()

    def setTitle(self, title: str) -> None:  # noqa: N802 - Qt override
        self._base_title = title
        self._refresh_title()

    def title(self) -> str:
        return self._base_title

    def _refresh_title(self) -> None:
        super().setTitle(("▸ " if self._collapsed else "▾ ") + self._base_title)

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        if collapsed == self._collapsed:
            return
        if self._content is None:
            layout = self.layout()
            if layout is None:
                return
            content = QWidget(self)
            content.setLayout(layout)  # takes the layout over from this box
            outer = QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.addWidget(content)
            self._content = content
        self._collapsed = collapsed
        self._content.setVisible(not collapsed)
        self._refresh_title()
        self.updateGeometry()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        title_height = self.fontMetrics().height() + 10
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= title_height:
            self.set_collapsed(not self._collapsed)
            event.accept()
            return
        super().mousePressEvent(event)


def _set_all_sections_collapsed(root: QWidget, collapsed: bool) -> None:
    """Folds/unfolds every _CollapsibleGroupBox below `root`."""
    for box in root.findChildren(_CollapsibleGroupBox):
        box.set_collapsed(collapsed)


def _section_buttons_row(root: QWidget) -> QHBoxLayout:
    """The "Alle aufklappen"/"Alle zuklappen" button row acting on every collapsible box below
    `root` (looked up when clicked, so sections added later are covered too)."""
    expand = QPushButton(tr("Alle aufklappen"))
    collapse = QPushButton(tr("Alle zuklappen"))
    expand.clicked.connect(lambda: _set_all_sections_collapsed(root, False))
    collapse.clicked.connect(lambda: _set_all_sections_collapsed(root, True))
    row = QHBoxLayout()
    row.addWidget(expand)
    row.addWidget(collapse)
    row.addStretch(1)
    return row


class _DokCheckList(_ToggleList):
    """One selectable, wrapping list per Distrikt instead of one QCheckBox widget per
    Ortsverband (~1000 widgets per codeplug tab, the main cost of building a tab): items are
    plain model rows, not widgets. It grows to show all its rows (no inner scroll bar).
    `changed` fires for every user or programmatic change unless signals are blocked
    (set_all_checked()/set_checked_keys() block them and leave the single notification to the
    caller)."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setUniformItemSizes(True)
        self.itemChanged.connect(lambda _item: self.changed.emit())
        self.checks: dict[str, _DokItemCheck] = {}

    def add_entry(self, key: str, label: str) -> _DokItemCheck:
        item = QListWidgetItem(label)
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setData(_DOK_SELECTED_ROLE, False)
        self.addItem(item)
        check = _DokItemCheck(item)
        self.checks[key] = check
        return check

    def set_all_checked(self, checked: bool) -> bool:
        """Sets every entry; True if anything changed. No per-item notifications - the caller
        emits one change for the whole action."""
        return self.set_checked_keys(set(self.checks) if checked else set())

    def set_checked_keys(self, keys: set[str]) -> bool:
        changed = False
        was_blocked = self.blockSignals(True)
        try:
            for key, check in self.checks.items():
                wanted = key in keys
                if check.isChecked() != wanted:
                    check.setChecked(wanted)
                    changed = True
        finally:
            self.blockSignals(was_blocked)
        return changed

class DokZonesEditor(QWidget):
    """Replaces every earlier OV-zone selection UI (the original blanket "ov_zone"/
    "ov_voronoi_zones" booleans, then a since-removed ~980-checkbox per-Ortsverband picker
    with its own filter box/bulk buttons) with exactly one checkbox per DARC-Distrikt (24 of
    them) plus one small checkbox per individual Ortsverband - explicitly requested,
    replacing the fine-grained per-OV picker entirely:

    - "Zone erzeugen": whether this Distrikt's own zone (the UNION of its member
      Ortsverbände's own Voronoi territories - see codeplug._build_dok_distrikt_zones()) is
      generated at all.
    - One small checkbox per individual Ortsverband of this Distrikt, wrapped into its own
      compact grid right under the Distrikt's own row (inline, not a separate popup,
      explicitly requested). Always enabled regardless of "Zone erzeugen"'s own state -
      explicitly requested: an individual OV zone must be buildable without also building
      the whole Distrikt zone. Both mechanisms are additive (see selected_doks()'s own
      union), not exclusive.

    (An earlier "+ auch alle DOKs im Distrikt" checkbox - a persistent per-Distrikt "all
    OVs" flag, additive with the individual checkboxes above - was removed, explicitly
    requested: its own effect (every one of a Distrikt's OVs individually selected) is now a
    one-shot action via the per-row "DOKs an" button below instead of a separate, always-
    present flag.)

    Two bulk-toggle rows sit above the grid: "Alle Distrikte an/aus" (all 24 "Zone
    erzeugen" boxes at once) and "Alle DOKs aus" only - deliberately no matching global "an"
    button, since turning on every Ortsverband of every Distrikt at once would always
    generate far too many zones (all 982 of them) to ever be a sensible bulk action,
    explicitly requested. Each Distrikt's own row additionally has its own "DOKs an"/"DOKs
    aus" button pair (explicitly requested) - "DOKs an" checks every one of that Distrikt's
    own individual OV checkboxes at once (replacing what the removed "+ auch alle DOKs im
    Distrikt" checkbox used to do, as a one-shot action instead of a persistent flag); "DOKs
    aus" unchecks them all again. Both are scoped to just that one Distrikt, leaving its own
    "Zone erzeugen" and every other Distrikt untouched.

    A "🗺️ Distrikte auf der Karte auswählen" button (next to the existing per-OV map
    picker, same QWebEngineView-based approach - see DistriktMapPickerDialog) shows every
    Distrikt's own merged territory (codeplug._merge_distrikt_cells(), the same union used
    for its real zone shape) as clickable polygons, toggling that Distrikt's own "Zone
    erzeugen" checkbox.

    The per-Ortsverband Voronoi tessellation is always computed in full regardless of
    selection - checking a box only decides whether that Distrikt's own zone (and/or its
    OVs' own zones) is actually generated, never which real repeaters are geographically
    nearest it (see codeplug.py's own module docstring). Populated from _cached_ov_sites() -
    no geocoding/network access needed just to list names - and simply shows a placeholder
    if DARC-DOK.yaml isn't present at all (no Distrikt to show a checkbox for)."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        distrikte, self._dok_entries_by_distrikt, self._ortsverband_by_dok = _dok_catalog()

        self._zone_checks: dict[str, QCheckBox] = {}
        self._individual_dok_checks: dict[str, dict[str, _DokItemCheck]] = {}
        self._dok_lists: dict[str, _DokCheckList] = {}
        # Flat DOK -> checkbox, same checkboxes as self._individual_dok_checks (nested by
        # Distrikt there) - a map-based picker's own click callback only ever has a bare
        # DOK to work with, no reason to make it look up which Distrikt that DOK belongs to
        # first just to reach the same checkbox.
        self._check_by_dok: dict[str, _DokItemCheck] = {}
        # Lazily computed/cached by _open_dok_map_picker() - None until the picker button is
        # actually clicked once, since building the full Voronoi tessellation for every
        # known site isn't needed at all for anyone who never opens that dialog.
        self._dok_picker_cells: list[tuple[str, str, list[tuple[float, float]]]] | None = None
        # Lazily computed/cached by _open_distrikt_map_picker() - same reasoning as
        # _dok_picker_cells above. One entry per Distrikt: (distrikt, label, polygons) -
        # `polygons` is a LIST since codeplug._merge_distrikt_cells() can return more than
        # one piece for a genuinely disconnected Distrikt (see its own docstring).
        self._distrikt_picker_cells: list[tuple[str, str, list[list[tuple[float, float]]]]] | None = None
        # Set by set_roaming_zones_editor() (called by ZonesEditor/CodeplugWidget right next
        # to their own _refresh_roaming_dok_distrikt_names() wiring) - lets the map pickers
        # below color by, and toggle, DMR-/GPS-roaming selection. None (the default, e.g. a
        # standalone DokZonesEditor never wired up) just means the map pickers show every
        # zone as un-roaming-flagged and their context menu can't actually change anything.
        self._roaming_zones_editor: "RoamingZonesEditor | None" = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        if not distrikte:
            placeholder = QLabel(tr(
                "Keine DARC-DOK.yaml gefunden - DOK-/Distrikt-Zonen können nicht ausgewählt werden."
            ))
            placeholder.setWordWrap(True)
            layout.addWidget(placeholder)
            return

        self.all_distrikte_on_btn = QPushButton(tr("Alle Distrikte an"))
        self.all_distrikte_off_btn = QPushButton(tr("Alle Distrikte aus"))
        self.all_dok_off_btn = QPushButton(tr("Alle DOKs aus"))
        self.all_dok_off_btn.setToolTip(tr(
            "Kein \"an\"-Knopf dazu: alle DOKs aller Distrikte gleichzeitig anzuschalten "
            "würde immer zu viele Zonen (alle 982 Ortsverbände) erzeugen."
        ))
        self.all_distrikte_on_btn.clicked.connect(lambda: self._set_all_zone_checked(True))
        self.all_distrikte_off_btn.clicked.connect(lambda: self._set_all_zone_checked(False))
        self.all_dok_off_btn.clicked.connect(self._turn_off_all_dok_zones)

        self.dok_map_picker_btn = QPushButton(tr("🗺️ Einzelne DOKs auf der Karte auswählen"))
        self.dok_map_picker_btn.setToolTip(tr(
            "Zeigt jedes bekannte OV als eigene, anklickbare Voronoi-Zelle - Klick wählt "
            "genau dieses DOK einzeln aus oder ab (dieselbe additive Auswahl wie die "
            "Einzel-Checkboxen oben, nicht die Distrikt-Zone selbst)."
        ))
        self.dok_map_picker_btn.setEnabled(QWebEngineView is not None)
        if QWebEngineView is None:
            self.dok_map_picker_btn.setToolTip(tr(
                "Kartenauswahl nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            ))
        self.dok_map_picker_btn.clicked.connect(self._open_dok_map_picker)

        self.distrikt_map_picker_btn = QPushButton(tr("🗺️ Distrikte auf der Karte auswählen"))
        self.distrikt_map_picker_btn.setToolTip(tr(
            "Zeigt jedes Distrikt als sein eigenes, anklickbares Gebiet (Vereinigung seiner "
            "OV-Zellen, dieselbe Form wie seine echte Zone) - Klick schaltet dessen \"Zone "
            "erzeugen\" an oder aus."
        ))
        self.distrikt_map_picker_btn.setEnabled(QWebEngineView is not None)
        if QWebEngineView is None:
            self.distrikt_map_picker_btn.setToolTip(tr(
                "Kartenauswahl nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            ))
        self.distrikt_map_picker_btn.clicked.connect(self._open_distrikt_map_picker)

        bulk_row = QHBoxLayout()
        bulk_row.addWidget(self.all_distrikte_on_btn)
        bulk_row.addWidget(self.all_distrikte_off_btn)
        bulk_row.addSpacing(16)
        bulk_row.addWidget(self.all_dok_off_btn)
        # Stretch BEFORE the two map-picker buttons (not after, unlike the bulk toggles
        # above) - explicitly requested: "einzelne DOKs auf der Karte auswählen" flush at
        # the row's far right, "Distrikte auf der Karte auswählen" immediately to its left.
        bulk_row.addStretch(1)
        bulk_row.addWidget(self.distrikt_map_picker_btn)
        bulk_row.addWidget(self.dok_map_picker_btn)
        layout.addLayout(bulk_row)

        # One QWidget per Distrikt row (QHBoxLayout inside, stacked in this outer
        # QVBoxLayout) rather than a single QGridLayout across all 24 Distrikte - a
        # QGridLayout row's height does not reliably reserve space for a height-for-width
        # child at all (the per-Distrikt individual-OV panel below, which can need many
        # wrapped lines). See _FlowContainer's own docstring for why even THIS structure
        # still needed an explicit workaround, confirmed live: a Distrikt with many OVs
        # (e.g. Hessen, 70) had its own wrapped checkboxes overlapped and hidden by several
        # SUBSEQUENT Distrikt rows rendered on top of them, making real, present checkboxes
        # look "missing" even though they were never actually removed from the layout.
        _DISTRIKT_LABEL_WIDTH = 170
        _ZONE_CHECK_WIDTH = 110
        _DOK_BULK_BTN_WIDTH = 90

        header_row = QHBoxLayout()
        header_distrikt = QLabel(tr("Distrikt"))
        header_zone = QLabel(tr("Zone erzeugen"))
        header_dok_on = QLabel("")
        header_dok_off = QLabel("")
        header_individual_dok = QLabel(tr("Einzelne DOKs"))
        for header in (header_distrikt, header_zone, header_individual_dok):
            header_font = header.font()
            header_font.setBold(True)
            header.setFont(header_font)
        header_distrikt.setFixedWidth(_DISTRIKT_LABEL_WIDTH)
        header_zone.setFixedWidth(_ZONE_CHECK_WIDTH)
        header_dok_on.setFixedWidth(_DOK_BULK_BTN_WIDTH)
        header_dok_off.setFixedWidth(_DOK_BULK_BTN_WIDTH)
        header_row.addWidget(header_distrikt)
        header_row.addWidget(header_zone)
        header_row.addWidget(header_dok_on)
        header_row.addWidget(header_dok_off)
        header_row.addWidget(header_individual_dok, 1)
        layout.addLayout(header_row)

        for distrikt in distrikte:
            row_widget = QWidget()
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 4, 0, 4)

            distrikt_label = QLabel(distrikt)
            distrikt_label.setFixedWidth(_DISTRIKT_LABEL_WIDTH)
            row_layout.addWidget(distrikt_label)

            zone_check = QCheckBox()
            zone_check.setFixedWidth(_ZONE_CHECK_WIDTH)
            row_layout.addWidget(zone_check)

            # Per-Distrikt bulk actions on its own individual OV checkboxes below -
            # explicitly requested, replacing the removed "+ auch alle DOKs im Distrikt"
            # checkbox's own effect with a one-shot action instead of a persistent flag.
            # Scoped to just this one row; leave zone_check (the Distrikt zone itself) and
            # every other Distrikt untouched.
            dok_on_btn = QPushButton(tr("DOKs an"))
            dok_on_btn.setFixedWidth(_DOK_BULK_BTN_WIDTH)
            dok_on_btn.setToolTip(
                tr("Wählt alle einzelnen DOKs von {distrikt} aus - die Distrikt-Zone selbst "
                   "und andere Distrikte bleiben unverändert.").format(distrikt=distrikt)
            )
            row_layout.addWidget(dok_on_btn)

            dok_off_btn = QPushButton(tr("DOKs aus"))
            dok_off_btn.setFixedWidth(_DOK_BULK_BTN_WIDTH)
            dok_off_btn.setToolTip(
                tr("Schaltet alle einzeln ausgewählten DOKs von {distrikt} aus - die "
                   "Distrikt-Zone selbst und andere Distrikte bleiben unverändert.").format(distrikt=distrikt)
            )
            row_layout.addWidget(dok_off_btn)

            # To the right of the two buttons above, in the SAME row - not a separate
            # popup, not a row of its own below - explicitly requested. _FlowLayout wraps
            # to as many lines as this column's own available width needs, adapting to a
            # window resize instead of a column count picked once (e.g. Hessen's 70 OVs
            # need several lines at a typical window width; a wider window fits more per
            # line automatically). Always enabled, regardless of zone_check's own state -
            # explicitly requested: an individual OV zone must be selectable without also
            # building the Distrikt zone itself.
            dok_list = _DokCheckList()
            dok_list.changed.connect(self.changed.emit)
            for dok, label in self._dok_entries_by_distrikt.get(distrikt, ()):
                dok_list.add_entry(dok, label)
            dok_checks = dok_list.checks
            row_layout.addWidget(dok_list, 1)

            def _on_dok_on_clicked(_checked: bool = False, dok_list: _DokCheckList = dok_list) -> None:
                if dok_list.set_all_checked(True):
                    self.changed.emit()

            def _on_dok_off_clicked(_checked: bool = False, dok_list: _DokCheckList = dok_list) -> None:
                if dok_list.set_all_checked(False):
                    self.changed.emit()

            dok_on_btn.clicked.connect(_on_dok_on_clicked)
            dok_off_btn.clicked.connect(_on_dok_off_clicked)
            zone_check.toggled.connect(lambda _checked: self.changed.emit())
            self._zone_checks[distrikt] = zone_check
            self._individual_dok_checks[distrikt] = dok_checks
            self._dok_lists[distrikt] = dok_list
            self._check_by_dok.update(dok_checks)

            layout.addWidget(row_widget)

    def _set_all_zone_checked(self, checked: bool) -> None:
        for check in self._zone_checks.values():
            check.setChecked(checked)

    def _turn_off_all_dok_zones(self) -> None:
        changed = False
        for dok_list in self._dok_lists.values():
            changed = dok_list.set_all_checked(False) or changed
        if changed:
            self.changed.emit()

    def set_roaming_zones_editor(self, roaming_zones_editor: "RoamingZonesEditor | None") -> None:
        """Lets the map pickers below read the CURRENT DMR-/GPS-roaming selection (to color
        their polygons) and write a context-menu toggle straight back into this SAME live
        `roaming_zones_editor` instance (to actually change it) - explicitly requested: "per
        rechtsklick auf dok oder distrik zone in der karte DMR- und GPS-Roaming per
        Kontextmenü ein- und ausschalten per checkbox". Called by ZonesEditor/CodeplugWidget
        right next to their own _refresh_roaming_dok_distrikt_names() wiring (same "which
        RoamingZonesEditor instance goes with this DokZonesEditor instance" bridge, just for
        writing instead of only reading the name catalog). `None` (never wired, e.g. a
        standalone DokZonesEditor with no roaming concept at all) leaves the map pickers
        showing every zone as un-roaming-flagged, with a context menu that can't change
        anything - see DokMapPickerDialog/DistriktMapPickerDialog's own docstrings."""
        self._roaming_zones_editor = roaming_zones_editor

    def _open_dok_map_picker(self) -> None:
        if self._dok_picker_cells is None:
            # Computed once, cached for the rest of this editor's own lifetime - a fresh
            # Voronoi tessellation of ~982 sites isn't free, and it never changes (same
            # DARC-DOK.yaml, same coordinates) across repeated openings.
            import codeplug as codeplug_module

            _groups, cell_by_dok, ortsverband_by_dok, _dok_to_distrikt, _site_by_dok = (
                codeplug_module._dok_group_data([], list(_cached_ov_sites()), [])
            )
            self._dok_picker_cells = [
                (dok, f"{dok} {ortsverband_by_dok.get(dok, '')}".strip(), cell)
                for dok, cell in cell_by_dok.items()
                if cell
            ]
        roaming_editor = self._roaming_zones_editor
        dmr_roaming = set(roaming_editor.roaming_dok_zones()) if roaming_editor else set()
        gps_roaming = set(roaming_editor.gps_roaming_dok_zones()) if roaming_editor else set()
        scan_roaming = set(roaming_editor.scan_dok_zones()) if roaming_editor else set()
        gps_roaming_supported = roaming_editor.gps_roaming_supported() if roaming_editor else True
        scan_supported = roaming_editor.manual_scan_zones_supported() if roaming_editor else True

        def _on_roaming_toggle(dok: str, kind: str, value: bool) -> None:
            if roaming_editor is None:
                return
            if kind == "dmr":
                _toggle_roaming_selection(roaming_editor.roaming_dok_zones, roaming_editor.set_roaming_dok_zones, dok, value)
            elif kind == "scan":
                _toggle_roaming_selection(roaming_editor.scan_dok_zones, roaming_editor.set_scan_dok_zones, dok, value)
            else:
                _toggle_roaming_selection(
                    roaming_editor.gps_roaming_dok_zones, roaming_editor.set_gps_roaming_dok_zones, dok, value
                )

        dialog = DokMapPickerDialog(
            self._dok_picker_cells, self._check_by_dok, dmr_roaming, gps_roaming, _on_roaming_toggle, self,
            gps_roaming_supported, scan_roaming, scan_supported,
        )
        dialog.exec()

    def _open_distrikt_map_picker(self) -> None:
        if self._distrikt_picker_cells is None:
            # Computed once, cached for the rest of this editor's own lifetime - same
            # reasoning as _dok_picker_cells above, plus the per-Distrikt union merge
            # (codeplug._merge_distrikt_cells()) on top, the same real shape a Distrikt's
            # own zone ends up with (see codeplug._build_dok_distrikt_zones()).
            import codeplug as codeplug_module

            _groups, cell_by_dok, _ortsverband_by_dok, dok_to_distrikt, _site_by_dok = (
                codeplug_module._dok_group_data([], list(_cached_ov_sites()), [])
            )
            cells_by_distrikt: dict[str, list[list[tuple[float, float]]]] = {}
            for dok, cell in cell_by_dok.items():
                distrikt = dok_to_distrikt.get(dok)
                if distrikt and cell:
                    cells_by_distrikt.setdefault(distrikt, []).append(cell)
            self._distrikt_picker_cells = [
                (distrikt, distrikt, codeplug_module._merge_distrikt_cells(cells))
                for distrikt, cells in cells_by_distrikt.items()
                if cells
            ]
        roaming_editor = self._roaming_zones_editor
        dmr_roaming = set(roaming_editor.roaming_distrikt_zones()) if roaming_editor else set()
        gps_roaming = set(roaming_editor.gps_roaming_distrikt_zones()) if roaming_editor else set()
        scan_roaming = set(roaming_editor.scan_distrikt_zones()) if roaming_editor else set()
        gps_roaming_supported = roaming_editor.gps_roaming_supported() if roaming_editor else True
        scan_supported = roaming_editor.manual_scan_zones_supported() if roaming_editor else True

        def _on_roaming_toggle(distrikt: str, kind: str, value: bool) -> None:
            if roaming_editor is None:
                return
            if kind == "dmr":
                _toggle_roaming_selection(
                    roaming_editor.roaming_distrikt_zones, roaming_editor.set_roaming_distrikt_zones, distrikt, value
                )
            elif kind == "scan":
                _toggle_roaming_selection(
                    roaming_editor.scan_distrikt_zones, roaming_editor.set_scan_distrikt_zones, distrikt, value
                )
            else:
                _toggle_roaming_selection(
                    roaming_editor.gps_roaming_distrikt_zones, roaming_editor.set_gps_roaming_distrikt_zones,
                    distrikt, value,
                )

        dialog = DistriktMapPickerDialog(
            self._distrikt_picker_cells, self._zone_checks, dmr_roaming, gps_roaming, _on_roaming_toggle, self,
            gps_roaming_supported, scan_roaming, scan_supported,
        )
        dialog.exec()

    def selected_distrikte(self) -> list[str]:
        return [distrikt for distrikt, check in self._zone_checks.items() if check.isChecked()]

    def selected_doks(self) -> list[str]:
        doks: set[str] = set()
        for dok_checks in self._individual_dok_checks.values():
            doks.update(dok for dok, check in dok_checks.items() if check.isChecked())
        return sorted(doks)

    def set_selected(self, doks: list[str], distrikte: list[str]) -> None:
        doks_set = set(doks)
        distrikte_set = set(distrikte)
        for distrikt, check in self._zone_checks.items():
            check.setChecked(distrikt in distrikte_set)
        for dok_list in self._dok_lists.values():
            dok_list.set_checked_keys(doks_set)
        # Unconditional, not just relying on the individual setChecked() calls above's own
        # toggled signal - a fresh load setting every checkbox to a state it already had
        # (e.g. reloading the same config) fires no toggled signal at all, but
        # RoamingZonesEditor's own DOK-/Distrikt-Zonen checklists still need refreshing from
        # this NEW selected_doks()/selected_distrikte() (same reasoning as
        # GeoZonesEditor.set_values()'s own unconditional emit).
        self.changed.emit()

_COUNTRY_NAME_BY_ISO = {iso: name for name, (iso, _prefix) in repeaters.COUNTRY_INFO.items()}


def _refresh_roaming_dok_distrikt_names(dok_zones_editor: "DokZonesEditor", roaming_zones_editor: "RoamingZonesEditor") -> None:
    """Feeds `roaming_zones_editor`'s own DOK-/Distrikt-Zonen checklists from
    `dok_zones_editor`'s CURRENT selection (selected_doks()/selected_distrikte(), raw DOK
    codes/Distrikt names - see RoamingZonesEditor.set_dok_zone_names()'s own docstring on why
    no sanitized-name prediction is needed here) - shared by ZonesEditor's own wiring (the
    global "Zonen (global)" tab, where both editors are ITS OWN) and CodeplugWidget's own
    (a per-operator codeplug's separate, always-enabled RoamingZonesEditor tracking
    whichever DokZonesEditor - inherited-global or locally-overridden - is CURRENTLY
    effective; see CodeplugWidget's own wiring comment for why that one isn't nested inside
    zones_override at all)."""
    ortsverband_by_dok = _cached_ortsverband_by_dok()
    selected_doks = dok_zones_editor.selected_doks()
    roaming_zones_editor.set_dok_zone_names(
        [(dok, f"{dok} {ortsverband_by_dok.get(dok, '')}".strip()) for dok in selected_doks]
    )
    roaming_zones_editor.set_distrikt_zone_names(dok_zones_editor.selected_distrikte())


def _toggle_roaming_selection(
    get_current: Callable[[], list[str]], set_current: Callable[[list[str]], None], key: str, value: bool,
) -> None:
    """Flips `key`'s own membership in a RoamingZonesEditor checklist (DMR or GPS, DOK or
    Distrikt - `get_current`/`set_current` are whichever pair of its accessor methods
    applies) to `value`, preserving every other already-selected key - used by
    DokMapPickerDialog/DistriktMapPickerDialog's own context-menu checkboxes (see
    DokZonesEditor.set_roaming_zones_editor()) to toggle ONE key without clobbering the
    rest, since `set_current()` (backed by _RoamingNameChecklist.set_selected_keys())
    replaces the WHOLE selection with exactly what it's given, not just one key."""
    current = set(get_current())
    if value:
        current.add(key)
    else:
        current.discard(key)
    set_current(sorted(current))


class _RoamingNameChecklist(_ToggleList):
    """One selectable list of (key, label) pairs (blue = selected, see _ToggleList), keyed separately from its own displayed
    text - shared by every checklist inside RoamingZonesEditor (Geo-/DOK-/Distrikt-Zonen),
    since all three need the exact same "replace the catalog, but keep whatever was already
    checked (by key, not by list position) - and remember a selection that arrived before a
    matching item even existed yet" behavior. `key` is whatever value the corresponding
    codeplug.generate_zones() roaming parameter actually compares against (a geo-zone's own
    raw config name, or an OV's raw DOK code / a Distrikt's raw name - see
    RoamingZonesEditor's own docstring on why none of these need to predict a final,
    sanitized zone name at all); `label` is only ever what's shown on screen."""

    def __init__(self, parent=None):
        super().__init__(parent)
        # Space-saving multi-column layout via native Qt list-flow wrapping - column count
        # follows the widget's own width automatically (Adjust), no resize handling needed,
        # unlike RoamingZonesEditor's own BrandMeister-cluster columns (a hand-rolled
        # multi-QTreeWidget split, needed there only because each country keeps its own
        # native collapse/expand - these items are flat, nothing to preserve per-item that a
        # plain wrapping QListWidget can't already do on its own). Explicitly requested: "die
        # geo-zonen, dok-zonen und distrik-zonen bei DMR-Roaming und GPS-Roaming platzsparend
        # mehrspaltig".
        # (flow, wrapping and resize mode come from _ToggleList)
        self._pending_selection: set[str] = set()

    def set_items(self, items: list[tuple[str, str]]) -> None:
        # Unchanged catalog (the common case: many editors re-announce the same selection
        # while a config loads) - nothing to rebuild; every key already has an item, so no
        # pending selection could be resolved by a rebuild either.
        if self.count() == len(items) and all(
            self.item(i).data(Qt.ItemDataRole.UserRole) == key and self.item(i).text() == label
            for i, (key, label) in enumerate(items)
        ):
            return
        previously_checked = {
            self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count())
            if _dok_item_selected(self.item(i))
        }
        wanted = previously_checked | self._pending_selection
        self.clear()
        for key, label in items:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setData(_DOK_SELECTED_ROLE, key in wanted)
            _style_dok_item(item)
            self.addItem(item)
        self._pending_selection -= {key for key, _label in items}
        self._fit_height()

    def selected_keys(self) -> list[str]:
        # Includes a still-pending selection - set_items() may not have been called yet
        # with a matching key at the moment this is read (e.g. right after set_selected_keys()
        # during a fast save/reload cycle) - without this, a real saved choice would
        # silently look like "nothing selected" just because its own catalog wasn't ready.
        checked = [
            self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count())
            if _dok_item_selected(self.item(i))
        ]
        return checked + list(self._pending_selection)

    def set_selected_keys(self, keys: list[str]) -> None:
        wanted = set(keys)
        known = set()
        for i in range(self.count()):
            item = self.item(i)
            key = item.data(Qt.ItemDataRole.UserRole)
            known.add(key)
            item.setData(_DOK_SELECTED_ROLE, key in wanted)
        # Not yet an item at all - keep it pending instead of silently dropping it; also
        # drop any stale pending key set_items() already resolved (or that's no longer
        # wanted) so a later set_items() call doesn't spuriously re-check something this
        # call meant to uncheck.
        self._pending_selection = wanted - known

    def select_all(self) -> None:
        """"Alle aktivieren" button - explicitly requested alongside the multi-column
        layout above, once these lists could hold enough entries (many OVs/Distrikte) that
        checking each individually became tedious."""
        for i in range(self.count()):
            self.item(i).setData(_DOK_SELECTED_ROLE, True)

    def deselect_all(self) -> None:
        """"Alle deaktivieren" button - counterpart to select_all() above."""
        for i in range(self.count()):
            self.item(i).setData(_DOK_SELECTED_ROLE, False)
        self._pending_selection.clear()


def _build_roaming_checklist_box(title: str, checklist: _RoamingNameChecklist) -> QGroupBox:
    """One RoamingZonesEditor checklist's own group box: title, "Alle aktivieren"/"Alle
    deaktivieren" buttons, then the (already multi-column, see _RoamingNameChecklist's own
    __init__) checklist itself - shared by all six DMR-/GPS-Roamingzone checklists
    (Geo-/DOK-/Distrikt-Zonen x DMR/GPS) so the button wiring isn't repeated six times."""
    box = _CollapsibleGroupBox(title)
    layout = QVBoxLayout(box)
    buttons_row = QHBoxLayout()
    select_all_btn = QPushButton(tr("Alle aktivieren"))
    select_all_btn.clicked.connect(checklist.select_all)
    deselect_all_btn = QPushButton(tr("Alle deaktivieren"))
    deselect_all_btn.clicked.connect(checklist.deselect_all)
    buttons_row.addWidget(select_all_btn)
    buttons_row.addWidget(deselect_all_btn)
    buttons_row.addStretch(1)
    layout.addLayout(buttons_row)
    layout.addWidget(checklist)
    return box


class RoamingZonesEditor(QWidget):
    """The "Roamingzonen" section at the very bottom of every "Zonen" block (the global
    "Zonen (global)" tab AND each codeplug's own per-operator zones override - see
    ZonesEditor, which owns one of these) - seven independent pickers, three zone kinds
    (Geo-/DOK-/Distrikt-Zonen) each with its own TWO independent checklists (DMR-Roaming and
    GPS-Roaming, side by side - see _build_roaming_checklist_box()), plus the BrandMeister
    cluster catalog.

    DMR-Roaming ("... als DMR-Roamingzone aktivieren") vs. GPS-Roaming ("... als GPS-
    Roamingzone aktivieren") are two ENTIRELY DIFFERENT AnyTone features that both happen to
    be named "roaming" and both reuse the very same zone-selection UI pattern here -
    explicitly corrected, since an earlier version conflated them (one shared "roaming_zone"
    flag drove both at once): "dagehts um DMR roamingzonen, nicht um GPS-Roaming. Eine DMR-
    Roamingzone ist eine gruppe von DMR-Relais, zwischen denen unabhängig von GPS gerroamt
    wird, wenn das aktive relais nicht miehr erreichbar ist. GPS-Roaming bedeutet, dass per
    GPS-Position eine normale ZONE automatisch aktiviert wird, wenn das Gerät in den geo-
    fence der zone kommt." DMR-Roaming is RoamingChannel.CSV/RoamingZone.CSV
    (codeplug._build_roaming()) - a device auto-switches BETWEEN a roaming zone's own member
    repeaters purely by signal strength, no GPS involved at all. GPS-Roaming is AnyTone's
    separate "GPS Ranging" table (codeplug._build_gps_roaming_zones()) - the device watches
    its own GPS position and auto-ACTIVATES a specific zone once it enters that zone's own
    geo-fence circle; unrelated to which repeater within that zone it then talks to.

    - "DOK-Zonen als DMR-/GPS-Roamingzone aktivieren"/"Distrikt-Zonen als DMR-/GPS-
      Roamingzone aktivieren": same idea as the Geo-Zonen checklists right below, for
      OV-Voronoi/Distrikt zones instead (codeplug._build_dok_voronoi_zones()/
      _build_dok_distrikt_zones()'s own "roaming_doks"/"gps_roaming_doks" and
      "roaming_distrikte"/"gps_roaming_distrikte" - explicitly requested, superseding an
      earlier design where every selected Distrikt roamed unconditionally and no OV ever
      could). Fed by _refresh_roaming_dok_distrikt_names() (see its own docstring) whenever
      the relevant DokZonesEditor's own selection changes - keyed by RAW DOK code/Distrikt
      name (DokZonesEditor.selected_doks()/selected_distrikte()' own values), NOT a
      predicted final sanitized zone name - codeplug.py's own roaming_doks/roaming_distrikte
      (and their gps_ counterparts) checks compare against that exact same raw key space, so
      no name-prediction is needed here at all, unlike a naive port of the Geo-Zonen
      mechanism below would have required. Only an OV/Distrikt that's ALSO selected as a
      regular zone can be checked here at all - see set_dok_zone_names()/
      set_distrikt_zone_names(), which populate BOTH the DMR and GPS checklist from the same
      one catalog (an independent selection each, not a shared one).

    - "Geo-Zonen als DMR-/GPS-Roamingzone aktivieren": one checkbox per CURRENTLY CONFIGURED
      geo-zone name (see set_geo_zone_names(), called by ZonesEditor whenever its own
      geo_zones_editor changes, populating both checklists at once). Checking the DMR one is
      exactly the "roaming_zone: true" flag a geo-zone used to carry inline, edited from its
      own GeoZoneDialog popup - explicitly requested to consolidate that here instead
      ("hierher verlagern"), so every zone's own roaming status is visible/editable at a
      glance in one place instead of needing to open each zone's own dialog separately
      (codeplug._parse_geo_zone() still also honors the old inline flag, for an already-
      saved config - see its own docstring). The GPS one has no such inline-flag legacy
      (GPS-Roaming for geo-zones didn't exist before this split at all) - it's purely a
      config-level "gps_roaming_zone_names" list.

      CRITICAL, explicitly requested distinction from the plain "does this whole widget's
      values() get written at all" question every other OverridableSection-wrapped section
      already answers uniformly: a per-codeplug zones override can leave geo_zones itself
      fully INHERITED from the global config while STILL locally choosing which of those
      globally-defined zones this one operator wants to roam - "wenn die geozonen im
      codeplug global und die roamingzonen lokal sind, dann kommt die liste der
      roamingzonen von global und die aktivierung als Roamingzone ist lokal". This widget
      itself has no opinion on global vs. local at all - it just always shows/edits whatever
      geo-zone name list it was last given via set_geo_zone_names() (which ZonesEditor keeps
      current regardless of whether ITS OWN geo_zones_editor is showing local or
      global-inherited data) and reports back which of those are checked, independently for
      the DMR and GPS checklist. CodeplugWidget.values()/set_values() is what actually
      implements the global/local split, by writing/reading "zones: roaming_zone_names"/
      "zones: gps_roaming_zone_names" independently of whether the rest of "zones:" is
      locally overridden.

    - "BrandMeister-Cluster nach Land": every BrandMeister regional cluster
      (brandmeister.py's own get_roaming_clusters(), fetched live once per widget instance
      via BrandmeisterClusterFetchWorker and cached on disk afterward - every OTHER
      RoamingZonesEditor instance open at the same time, e.g. one per codeplug tab, fetches
      independently but hits that same fresh cache after the first one populates it),
      grouped by country, checkable. Persisted (see values()/set_values()) but NOT YET
      translated into an actual generated roaming zone by anything in codeplug.py -
      explicitly agreed ("nur den Cluster-Katalog anzeigen, Zuordnung später"), since
      resolving which repeaters actually belong to a given cluster has no cheap,
      always-correct answer from BrandMeister's public API (see brandmeister.RoamingCluster's
      own docstring) and needs its own, separate design pass."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pending_cluster_selection: list[int] | None = None
        self._fetch_worker: BrandmeisterClusterFetchWorker | None = None
        # Cached by set_device_limits() (called once, whenever the resolved device model
        # changes) and re-read every time _refresh_device_limits_label() recomputes the
        # label from scratch (whenever any checklist's checked state changes) - see that
        # method's own docstring.
        self._device_model_name = ""
        self._max_roaming_channels: int | None = None
        self._max_roaming_channels_per_zone: int | None = None
        self._max_roaming_zones: int | None = None
        self._max_gps_roaming_zones: int | None = None
        # Cached by set_gps_roaming_supported() - see its own docstring/gps_roaming_supported().
        self._gps_roaming_supported = True
        # Cached by set_manual_scan_zones_supported() - see its own docstring/
        # manual_scan_zones_supported(). Named distinctly from ZonesEditor's own, unrelated
        # set_scan_lists_supported() (the marine/pmr/freenet/lpd license-free scan checkboxes,
        # hidden only for OpenGD77) - this is an entirely different mechanism, shared by
        # Hytera and AnyTone (the only two manufacturers with a scan-list concept at all).
        # Opposite default sense from GPS-Roaming above: False until a Hytera/AnyTone
        # codeplug explicitly enables it - OpenGD77 has no use for this opt-in mechanism at
        # all (no scan-list concept whatsoever).
        self._manual_scan_zones_supported = False

        # Two INDEPENDENT selections per zone kind - explicitly requested, correcting an
        # earlier design that reused one shared "roaming_zone" flag for both: "dagehts um DMR
        # roamingzonen, nicht um GPS-Roaming. Eine DMR-Roamingzone ist eine gruppe von DMR-
        # Relais, zwischen denen unabhängig von GPS gerroamt wird, wenn das aktive relais
        # nicht miehr erreichbar ist. GPS-Roaming bedeutet, dass per GPS-Position eine normale
        # ZONE automatisch aktiviert wird, wenn das Gerät in den geo-fence der zone kommt."
        # DMR-Roaming (codeplug._build_roaming(), RoamingChannel.CSV/RoamingZone.CSV) keeps
        # the original "roaming_zone"/roaming_dok_zones/roaming_distrikt_zones config keys;
        # GPS-Roaming (AnyTone's own "GPS Ranging" feature, codeplug._build_gps_roaming_zones())
        # gets all-new gps_roaming_zone_names/gps_roaming_dok_zones/gps_roaming_distrikt_zones
        # keys and its own checklists below, fed the exact same name catalog as their DMR
        # counterpart (see set_geo_zone_names()/set_dok_zone_names()/set_distrikt_zone_names())
        # but an entirely independent selection.
        #
        # Keyed by raw DOK code / raw Distrikt name (DokZonesEditor.selected_doks()/
        # selected_distrikte()'s own values), NOT the final sanitized zone name codeplug.py
        # itself ends up using - codeplug._build_dok_voronoi_zones()/_build_dok_distrikt_zones()
        # compare roaming_doks/roaming_distrikte (or gps_roaming_doks/gps_roaming_distrikte)
        # against that SAME raw key space (see their own "roaming_keys" docstring on
        # _zones_from_groups()), so these widgets never need to predict/replicate any
        # sanitization logic at all, unlike a naive port of the geo-zone checklist's own
        # "final name" approach would have needed.
        self.geo_zones_list = _RoamingNameChecklist()
        self.geo_zones_list.setMinimumHeight(100)
        self.gps_geo_zones_list = _RoamingNameChecklist()
        self.gps_geo_zones_list.setMinimumHeight(100)
        self._gps_geo_zones_box = _build_roaming_checklist_box(tr("Geo-Zonen: GPS-Roamingzone aktivieren"), self.gps_geo_zones_list)
        # Hytera-only "Scanlist aktivieren" third column - explicitly requested, same
        # opt-in-checklist-plus-truncation-instead-of-silent-skip shape as DMR-Roaming, not
        # AnyTone's own automatic "every zone that fits becomes a scan list" mechanism (which
        # this column deliberately does NOT apply to - see set_scan_lists_supported()'s own
        # docstring). "In die Scanlisten kommen nur analoge Kanäle" (Hytera-specific) and "wie
        # bei DMR-Roamingzonen" truncation are both codeplug.py/hytera.py concerns, not this
        # widget's.
        self.scan_geo_zones_list = _RoamingNameChecklist()
        self.scan_geo_zones_list.setMinimumHeight(100)
        self._scan_geo_zones_box = _build_roaming_checklist_box(tr("Geo-Zonen: Scanlist aktivieren"), self.scan_geo_zones_list)
        geo_zones_row = QHBoxLayout()
        geo_zones_row.addWidget(_build_roaming_checklist_box(tr("Geo-Zonen: DMR-Roamingzone aktivieren"), self.geo_zones_list))
        geo_zones_row.addWidget(self._gps_geo_zones_box)
        geo_zones_row.addWidget(self._scan_geo_zones_box)

        self.dok_zones_list = _RoamingNameChecklist()
        self.dok_zones_list.setMinimumHeight(100)
        self.gps_dok_zones_list = _RoamingNameChecklist()
        self.gps_dok_zones_list.setMinimumHeight(100)
        self._gps_dok_zones_box = _build_roaming_checklist_box(tr("DOK-Zonen: GPS-Roamingzone aktivieren"), self.gps_dok_zones_list)
        self.scan_dok_zones_list = _RoamingNameChecklist()
        self.scan_dok_zones_list.setMinimumHeight(100)
        self._scan_dok_zones_box = _build_roaming_checklist_box(tr("DOK-Zonen: Scanlist aktivieren"), self.scan_dok_zones_list)
        dok_zones_row = QHBoxLayout()
        dok_zones_row.addWidget(_build_roaming_checklist_box(tr("DOK-Zonen: DMR-Roamingzone aktivieren"), self.dok_zones_list))
        dok_zones_row.addWidget(self._gps_dok_zones_box)
        dok_zones_row.addWidget(self._scan_dok_zones_box)

        self.distrikt_zones_list = _RoamingNameChecklist()
        self.distrikt_zones_list.setMinimumHeight(100)
        self.gps_distrikt_zones_list = _RoamingNameChecklist()
        self.gps_distrikt_zones_list.setMinimumHeight(100)
        self._gps_distrikt_zones_box = _build_roaming_checklist_box(
            tr("Distrikt-Zonen: GPS-Roamingzone aktivieren"), self.gps_distrikt_zones_list
        )
        self.scan_distrikt_zones_list = _RoamingNameChecklist()
        self.scan_distrikt_zones_list.setMinimumHeight(100)
        self._scan_distrikt_zones_box = _build_roaming_checklist_box(
            tr("Distrikt-Zonen: Scanlist aktivieren"), self.scan_distrikt_zones_list
        )
        distrikt_zones_row = QHBoxLayout()
        distrikt_zones_row.addWidget(
            _build_roaming_checklist_box(tr("Distrikt-Zonen: DMR-Roamingzone aktivieren"), self.distrikt_zones_list)
        )
        distrikt_zones_row.addWidget(self._gps_distrikt_zones_box)
        distrikt_zones_row.addWidget(self._scan_distrikt_zones_box)
        # Disabled by default (opposite sense from the GPS-Roaming boxes, which default
        # enabled) - see _scan_lists_supported's own docstring above.
        self._scan_geo_zones_box.setEnabled(False)
        self._scan_dok_zones_box.setEnabled(False)
        self._scan_distrikt_zones_box.setEnabled(False)

        self.device_limits_label = QLabel()
        self.device_limits_label.setStyleSheet("color: gray;")
        self.device_limits_label.setWordWrap(True)
        self.device_limits_label.setVisible(False)
        # Recompute the "X von max. Y ausgewählt" counts live whenever any of the six
        # checklists' own checked state changes - explicitly requested: "Bei beiden limits
        # den aktuellen stand aufgrund der weiter unten gesetzten Haken darstellen".
        for checklist in (
            self.geo_zones_list, self.gps_geo_zones_list,
            self.dok_zones_list, self.gps_dok_zones_list,
            self.distrikt_zones_list, self.gps_distrikt_zones_list,
        ):
            checklist.itemChanged.connect(lambda _item: self._refresh_device_limits_label())

        self.cluster_status_label = QLabel(tr("Lade BrandMeister-Cluster ..."))
        self.cluster_status_label.setStyleSheet("color: gray;")
        cluster_reload_btn = QPushButton(tr("↻ Neu laden"))
        cluster_reload_btn.setToolTip(tr(
            "Lädt die Cluster-Liste erneut live von BrandMeister (umgeht den lokalen Cache)."
        ))
        cluster_reload_btn.clicked.connect(lambda: self._fetch_clusters(force_refresh=True))
        cluster_header = QHBoxLayout()
        cluster_header.addWidget(self.cluster_status_label)
        cluster_header.addStretch(1)
        cluster_header.addWidget(cluster_reload_btn)

        # Several QTreeWidgets side by side (not one - explicitly requested: "mehrspaltig,
        # um den Platz besser auszunutzen. Anzahl Spalten dynamisch nach Fenstergröße"),
        # column count recomputed on resize (see resizeEvent()) - each still a genuine
        # QTreeWidget of its own, so every country keeps its own native collapse/expand
        # (explicitly requested last time: "die Länder einzeln aufklappbar machen, default
        # geschlossen") without needing a hand-rolled flow layout/collapsible-widget-per-
        # country to get both requirements at once - just more, narrower trees instead of
        # one wide one, each holding its own subset of countries.
        self._clusters: list = []  # last fetch's own result - kept so a column-count change (resize) can redistribute it without a fresh network round-trip
        self._cluster_trees: list[QTreeWidget] = []
        self.cluster_columns_container = QWidget()
        self.cluster_columns_layout = QHBoxLayout(self.cluster_columns_container)
        self.cluster_columns_layout.setContentsMargins(0, 0, 0, 0)
        self.cluster_columns_container.setMinimumHeight(260)

        cluster_box = QGroupBox(tr(
            "BrandMeister-Cluster nach Land (DMR-Roaming - Katalog, Zuordnung zu konkreten "
            "Relais folgt als separater Schritt)"
        ))
        cluster_layout = QVBoxLayout(cluster_box)
        cluster_layout.addLayout(cluster_header)
        cluster_layout.addWidget(self.cluster_columns_container)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.device_limits_label)
        # BrandMeister-Cluster first - explicitly requested ordering ("als erstes im Block
        # für Roamingzonen"); everything else (Geo-/DOK-/Distrikt-Zonen) unaffected by this,
        # just pushed below it.
        layout.addWidget(cluster_box)
        layout.addLayout(geo_zones_row)
        layout.addLayout(dok_zones_row)
        layout.addLayout(distrikt_zones_row)

        self._set_cluster_column_count(1)
        self._fetch_clusters(force_refresh=False)

    # Below this width, a column has no realistic room left for a country name plus a
    # checkbox and an indented cluster name under it - purely a practical guess (this
    # feature has no "real export" to confirm a number against, unlike this module's own
    # CSV-format constants elsewhere), not measured against real font metrics.
    _CLUSTER_COLUMN_MIN_WIDTH = 220

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        desired = max(1, self.width() // self._CLUSTER_COLUMN_MIN_WIDTH)
        if desired != len(self._cluster_trees):
            self._set_cluster_column_count(desired)

    def _set_cluster_column_count(self, column_count: int) -> None:
        """(Re)builds self._cluster_trees to exactly `column_count` side-by-side
        QTreeWidgets and redistributes self._clusters (the last live fetch) across them,
        preserving whatever's currently checked - called from resizeEvent() whenever the
        available width crosses a column-count boundary, and once from __init__ (before the
        first real fetch even lands, so there's always at least one empty tree in place)."""
        previously_checked = {item.data(0, Qt.ItemDataRole.UserRole) for item in self._cluster_items() if item.checkState(0) == Qt.CheckState.Checked}
        while self.cluster_columns_layout.count():
            taken = self.cluster_columns_layout.takeAt(0)
            if taken.widget():
                taken.widget().deleteLater()
        self._cluster_trees = []
        for _ in range(column_count):
            tree = QTreeWidget()
            tree.setHeaderHidden(True)
            tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
            self.cluster_columns_layout.addWidget(tree)
            self._cluster_trees.append(tree)
        wanted = previously_checked | set(self._pending_cluster_selection or ())
        self._populate_cluster_trees(wanted)

    def set_device_limits(
        self, model_name: str, max_roaming_channels: int | None, max_roaming_channels_per_zone: int | None,
        max_roaming_zones: int | None, max_gps_roaming_zones: int | None = None,
    ) -> None:
        """Caches the CURRENTLY SELECTED device's own real DMR-roaming/GPS-Roaming capacity
        and (re)draws the informational label above the checklists from it - explicitly
        requested: state the limits at CONFIGURATION time (here), not just warn about them
        after a full generation run (cpgen._check_device_limits() already does that,
        unaffected by this - this is purely an additional, earlier heads-up). Called from
        CodeplugWidget only (the global "Zonen (global)" tab has no single device to show
        limits for - see ZonesEditor's own include_roaming_zones_editor docstring on why
        that instance never gets this call at all, staying hidden). Every argument None
        (e.g. a manufacturer the resolved model has none of these fields for at all) hides
        the label outright rather than showing an empty "(...): " line.

        `max_roaming_channels` (AnyTone only - the device-wide RoamingChannel.CSV total,
        after deduplication by frequency+color code) is the one true "hard ceiling" of the
        DMR-roaming trio that a caller can't reason about from THIS section alone (it
        depends on every selected geo-zone AND cluster's own combined, deduplicated
        repeater count - not computable live here without a full generation pass), so it's
        stated but not counted against; `max_roaming_channels_per_zone`/`max_roaming_zones`
        are shown for the same "know the ceiling upfront" reason. `max_gps_roaming_zones`
        (AnyTone only - AnytoneModel.max_gps_roaming_zones, the hard cap
        codeplug._build_gps_roaming_zones()'s own results get checked against, see
        cpgen._check_device_limits()) is the entirely independent GPS-Roaming counterpart -
        explicitly requested, correcting an earlier version of this label that only ever
        described DMR-roaming limits even after DMR-roaming/GPS-Roaming became independent
        selections (see RoamingZonesEditor's own docstring): "Der Text bezieht sich auf
        DMR-Roamingzonen. Information für GPS-Roamingzonen ergänzen."

        Actually drawing the label is `_refresh_device_limits_label()`'s own job - this
        method only caches these five arguments (`_device_model_name`/`_max_roaming_*`/
        `_max_gps_roaming_zones`) and calls it once; every checklist's own `itemChanged`
        (see __init__) calls it again on every checkbox toggle, re-reading these SAME cached
        values against the checklists' own CURRENT selection - explicitly requested: "Bei
        beiden limits den aktuellen stand aufgrund der weiter unten gesetzten Haken
        darstellen"."""
        self._device_model_name = model_name
        self._max_roaming_channels = max_roaming_channels
        self._max_roaming_channels_per_zone = max_roaming_channels_per_zone
        self._max_roaming_zones = max_roaming_zones
        self._max_gps_roaming_zones = max_gps_roaming_zones
        self._refresh_device_limits_label()

    def set_gps_roaming_supported(self, supported: bool) -> None:
        """Greys out (never hides - DMR-Roaming stays fully usable, only GPS-Roaming is
        manufacturer-specific) the three "... GPS-Roamingzone aktivieren" boxes when
        `supported` is False - explicitly requested: "Hytera kennt kein GPS Roaming. Die
        entsprechenden Bereiche im Hytera Codeplug grau machen." Confirmed by this project's
        own generation pipeline, not just the request itself: hytera.py has zero references
        to "gps_roaming" anywhere (grep-confirmed) - codeplug._build_gps_roaming_zones() is
        AnyTone's own "GPS Ranging" feature exclusively (see GeneratedZone.gps_roaming_zone's
        own docstring), so a Hytera codeplug's own gps_roaming_zone_names/gps_roaming_dok_zones/
        gps_roaming_distrikt_zones config would always be silently read and then never acted
        on by anything downstream.

        Disables the whole QGroupBox (title included, via Qt's own automatic disabled-widget
        greying), not just the inner checklist - a gray title reads as "this whole box is
        inactive" more clearly than an active-looking title over greyed-out checkboxes.
        Also cached (gps_roaming_supported()) so the DOK/Distrikt map pickers' own right-click
        GPS-Roaming toggle can grey itself out to match - see _open_dok_map_picker()/
        _open_distrikt_map_picker()."""
        self._gps_geo_zones_box.setEnabled(supported)
        self._gps_dok_zones_box.setEnabled(supported)
        self._gps_distrikt_zones_box.setEnabled(supported)
        self._gps_roaming_supported = supported

    def gps_roaming_supported(self) -> bool:
        """The value set_gps_roaming_supported() last cached (True until ever called - GPS-
        Roaming is supported by default, e.g. AnyTone, or before any manufacturer is known
        yet)."""
        return self._gps_roaming_supported

    def _refresh_device_limits_label(self) -> None:
        """(Re)draws device_limits_label from the model limits set_device_limits() last
        cached, plus a live count of how many zones are CURRENTLY checked across all three
        checklists of the matching kind (Geo-/DOK-/Distrikt-Zonen) - see set_device_limits()'s
        own docstring on why both live here together. This live count is a plain sum of
        checked checklist ITEMS, not the true post-generation RoamingZone.CSV/GPSRoaming.CSV
        entry count (a single checked geo-zone can still expand into several real entries
        after a country/capacity split, e.g.) - same "state it at configuration time, not
        after a full generation run" approximation set_device_limits() already documents for
        max_roaming_channels."""
        dmr_count = len(self.roaming_zone_names()) + len(self.roaming_dok_zones()) + len(self.roaming_distrikt_zones())
        gps_count = (
            len(self.gps_roaming_zone_names()) + len(self.gps_roaming_dok_zones())
            + len(self.gps_roaming_distrikt_zones())
        )
        lines = []
        dmr_parts = []
        if self._max_roaming_zones is not None:
            dmr_parts.append(
                tr("{count} von max. {max} Roamingzonen ausgewählt").format(
                    count=dmr_count, max=self._max_roaming_zones
                )
            )
        if self._max_roaming_channels_per_zone is not None:
            dmr_parts.append(
                tr("max. {max} Relais je Roamingzone").format(max=self._max_roaming_channels_per_zone)
            )
        if self._max_roaming_channels is not None:
            dmr_parts.append(
                tr("max. {max} Roamingkanäle insgesamt (nach Dedup)").format(max=self._max_roaming_channels)
            )
        if dmr_parts:
            lines.append(
                tr("DMR-Roamingzonen ({model}): ").format(model=self._device_model_name)
                + ", ".join(dmr_parts) + "."
            )
        if self._max_gps_roaming_zones is not None:
            lines.append(
                tr("GPS-Roamingzonen ({model}): {count} von max. {max} ausgewählt.").format(
                    model=self._device_model_name, count=gps_count, max=self._max_gps_roaming_zones,
                )
            )
        self.device_limits_label.setText("\n".join(lines))
        self.device_limits_label.setVisible(bool(lines))

    def set_geo_zone_names(self, names: list[str]) -> None:
        items = [(name, name) for name in names]
        self.geo_zones_list.set_items(items)
        self.gps_geo_zones_list.set_items(items)
        self.scan_geo_zones_list.set_items(items)

    def roaming_zone_names(self) -> list[str]:
        return self.geo_zones_list.selected_keys()

    def set_roaming_zone_names(self, names: list[str]) -> None:
        self.geo_zones_list.set_selected_keys(names)

    def gps_roaming_zone_names(self) -> list[str]:
        return self.gps_geo_zones_list.selected_keys()

    def set_gps_roaming_zone_names(self, names: list[str]) -> None:
        self.gps_geo_zones_list.set_selected_keys(names)

    def scan_zone_names(self) -> list[str]:
        return self.scan_geo_zones_list.selected_keys()

    def set_scan_zone_names(self, names: list[str]) -> None:
        self.scan_geo_zones_list.set_selected_keys(names)

    def set_dok_zone_names(self, doks: list[tuple[str, str]]) -> None:
        """`doks`: (dok_code, display_label) pairs - see ZonesEditor's own wiring for where
        the label comes from (OvSite.ortsverband, not codeplug._build_ov_channels()' own
        Kfz-Kennzeichen-aware channel_label() - this is just a human-readable list entry,
        it never has to match any real generated name)."""
        self.dok_zones_list.set_items(doks)
        self.gps_dok_zones_list.set_items(doks)
        self.scan_dok_zones_list.set_items(doks)

    def roaming_dok_zones(self) -> list[str]:
        return self.dok_zones_list.selected_keys()

    def set_roaming_dok_zones(self, doks: list[str]) -> None:
        self.dok_zones_list.set_selected_keys(doks)

    def gps_roaming_dok_zones(self) -> list[str]:
        return self.gps_dok_zones_list.selected_keys()

    def set_gps_roaming_dok_zones(self, doks: list[str]) -> None:
        self.gps_dok_zones_list.set_selected_keys(doks)

    def scan_dok_zones(self) -> list[str]:
        return self.scan_dok_zones_list.selected_keys()

    def set_scan_dok_zones(self, doks: list[str]) -> None:
        self.scan_dok_zones_list.set_selected_keys(doks)

    def set_distrikt_zone_names(self, distrikte: list[str]) -> None:
        items = [(name, name) for name in distrikte]
        self.distrikt_zones_list.set_items(items)
        self.gps_distrikt_zones_list.set_items(items)
        self.scan_distrikt_zones_list.set_items(items)

    def roaming_distrikt_zones(self) -> list[str]:
        return self.distrikt_zones_list.selected_keys()

    def set_roaming_distrikt_zones(self, distrikte: list[str]) -> None:
        self.distrikt_zones_list.set_selected_keys(distrikte)

    def gps_roaming_distrikt_zones(self) -> list[str]:
        return self.gps_distrikt_zones_list.selected_keys()

    def set_gps_roaming_distrikt_zones(self, distrikte: list[str]) -> None:
        self.gps_distrikt_zones_list.set_selected_keys(distrikte)

    def scan_distrikt_zones(self) -> list[str]:
        return self.scan_distrikt_zones_list.selected_keys()

    def set_scan_distrikt_zones(self, distrikte: list[str]) -> None:
        self.scan_distrikt_zones_list.set_selected_keys(distrikte)

    def set_manual_scan_zones_supported(self, supported: bool) -> None:
        """Greys out (never hides) the three "... Scanlist aktivieren" boxes when `supported`
        is False - the opposite default/sense from set_gps_roaming_supported(): this opt-in
        mechanism is shared by Hytera and AnyTone, the only two manufacturers with a
        scan-list concept at all (originally Hytera-only - "Im Hytera-CPS die Scanlisten
        behandeln wir wie Roam-Lists" - then generalized to AnyTone the same way,
        "anytone-scanlists analog zum hytera bauen", which retired AnyTone's own earlier
        automatic/fit-based scan-list determination entirely - see codeplug.py's own
        scan_zone_names/scan_dok_zones/scan_distrikt_zones handling), so it starts disabled
        and is only enabled for a Hytera or AnyTone codeplug - OpenGD77 has no scan-list
        concept whatsoever and has no use for this checklist. Named distinctly from
        ZonesEditor's own, unrelated set_scan_lists_supported() (the license-free
        marine/pmr/freenet/lpd scan checkboxes, hidden only for OpenGD77)."""
        self._scan_geo_zones_box.setEnabled(supported)
        self._scan_dok_zones_box.setEnabled(supported)
        self._scan_distrikt_zones_box.setEnabled(supported)
        self._manual_scan_zones_supported = supported

    def manual_scan_zones_supported(self) -> bool:
        return self._manual_scan_zones_supported

    def _fetch_clusters(self, force_refresh: bool) -> None:
        self.cluster_status_label.setText(
            tr("Lade BrandMeister-Cluster erneut (live) ...") if force_refresh
            else tr("Lade BrandMeister-Cluster ...")
        )
        worker = BrandmeisterClusterFetchWorker(self)
        worker.fetched.connect(self._on_clusters_fetched)
        worker.failed.connect(self._on_clusters_failed)
        self._fetch_worker = worker
        worker.start()

    def _cluster_items(self):
        """Every checkable cluster QTreeWidgetItem (column 0), across every country's own
        top-level item, across every column's own tree - three nested loops now (one more
        than the original single-tree version), since countries are split across
        self._cluster_trees (see _set_cluster_column_count())."""
        for tree in self._cluster_trees:
            for i in range(tree.topLevelItemCount()):
                country_item = tree.topLevelItem(i)
                for j in range(country_item.childCount()):
                    yield country_item.child(j)

    def _on_clusters_fetched(self, clusters: list) -> None:
        self.cluster_status_label.setText(
            tr("{count} BrandMeister-Cluster geladen.").format(count=len(clusters))
        )
        self._clusters = clusters
        wanted = (
            set(self._pending_cluster_selection) if self._pending_cluster_selection is not None
            else {item.data(0, Qt.ItemDataRole.UserRole) for item in self._cluster_items() if item.checkState(0) == Qt.CheckState.Checked}
        )
        self._populate_cluster_trees(wanted)
        self._pending_cluster_selection = None

    def _populate_cluster_trees(self, wanted: set[int]) -> None:
        """(Re)fills self._cluster_trees (already built to the CURRENT column count - see
        _set_cluster_column_count()) from self._clusters, checking whichever cluster IDs
        are in `wanted`. Countries are distributed round-robin across the trees in
        alphabetical order (country i goes to tree i % column_count) - keeps each column's
        own contents in roughly the same alphabetical neighborhood while still balancing
        country COUNT (not cluster count, which can vary more per country) reasonably
        evenly across columns without needing real column-height measurement."""
        for tree in self._cluster_trees:
            tree.clear()
        if not self._cluster_trees:
            return
        by_country: dict[str, list] = {}
        for cluster in self._clusters:
            by_country.setdefault(cluster.country, []).append(cluster)
        sorted_countries = sorted(by_country, key=lambda c: _COUNTRY_NAME_BY_ISO.get(c, c or "￿"))
        for index, country in enumerate(sorted_countries):
            tree = self._cluster_trees[index % len(self._cluster_trees)]
            country_name = _COUNTRY_NAME_BY_ISO.get(country, country or tr("(unbekannt)"))
            country_clusters = by_country[country]
            country_item = QTreeWidgetItem([f"{country_name} ({len(country_clusters)})"])
            tree.addTopLevelItem(country_item)
            for cluster in sorted(country_clusters, key=lambda c: c.name.lower()):
                item = QTreeWidgetItem([cluster.name])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setData(0, Qt.ItemDataRole.UserRole, cluster.id)
                item.setCheckState(0, Qt.CheckState.Checked if cluster.id in wanted else Qt.CheckState.Unchecked)
                country_item.addChild(item)
            # Collapsed by default - explicitly requested ("default geschlossen"); never
            # auto-expanded even when this country has a checked selection, so opening this
            # tab doesn't dump every country open at once.
            country_item.setExpanded(False)

    def _on_clusters_failed(self, message: str) -> None:
        self.cluster_status_label.setText(
            tr("BrandMeister-Cluster konnten nicht geladen werden: {message}").format(message=message)
        )

    def roaming_clusters(self) -> list[int]:
        # Includes a still-pending selection (see set_roaming_clusters()) - the fetch may not
        # have landed yet (or may have failed) at the moment this is called, e.g. right after
        # set_values() during a fast save/reload cycle; without this, values() would silently
        # report "nothing selected" even though the operator's own saved choice is still very
        # much intact, just not visually realized as checkboxes yet.
        checked = [item.data(0, Qt.ItemDataRole.UserRole) for item in self._cluster_items() if item.checkState(0) == Qt.CheckState.Checked]
        return checked + list(self._pending_cluster_selection or ())

    def set_roaming_clusters(self, cluster_ids: list[int]) -> None:
        items = list(self._cluster_items())
        if not items:
            # Fetch hasn't landed yet (or failed) - remember the selection to apply once
            # _on_clusters_fetched() actually builds the tree, rather than losing it.
            self._pending_cluster_selection = list(cluster_ids)
            return
        wanted = set(cluster_ids)
        known = set()
        for item in items:
            cluster_id = item.data(0, Qt.ItemDataRole.UserRole)
            known.add(cluster_id)
            item.setCheckState(0, Qt.CheckState.Checked if cluster_id in wanted else Qt.CheckState.Unchecked)
        # None (not []) when nothing is left unresolved - see roaming_clusters()' own use and
        # _on_clusters_fetched()'s "is not None" check: a later re-fetch (e.g. "↻ Neu laden")
        # must fall back to re-reading the checkboxes' own current state at that point, not
        # be forced to an empty selection just because THIS call had nothing pending.
        still_pending = wanted - known
        self._pending_cluster_selection = list(still_pending) if still_pending else None

    def values(self) -> dict[str, Any]:
        return {
            "roaming_zone_names": self.roaming_zone_names(),
            "roaming_dok_zones": self.roaming_dok_zones(),
            "roaming_distrikt_zones": self.roaming_distrikt_zones(),
            "gps_roaming_zone_names": self.gps_roaming_zone_names(),
            "gps_roaming_dok_zones": self.gps_roaming_dok_zones(),
            "gps_roaming_distrikt_zones": self.gps_roaming_distrikt_zones(),
            "scan_zone_names": self.scan_zone_names(),
            "scan_dok_zones": self.scan_dok_zones(),
            "scan_distrikt_zones": self.scan_distrikt_zones(),
            "roaming_clusters": self.roaming_clusters(),
        }

    def set_values(self, data: dict[str, Any]) -> None:
        self.set_roaming_zone_names(list(data.get("roaming_zone_names") or []))
        self.set_roaming_dok_zones(list(data.get("roaming_dok_zones") or []))
        self.set_roaming_distrikt_zones(list(data.get("roaming_distrikt_zones") or []))
        self.set_gps_roaming_zone_names(list(data.get("gps_roaming_zone_names") or []))
        self.set_gps_roaming_dok_zones(list(data.get("gps_roaming_dok_zones") or []))
        self.set_gps_roaming_distrikt_zones(list(data.get("gps_roaming_distrikt_zones") or []))
        self.set_scan_zone_names(list(data.get("scan_zone_names") or []))
        self.set_scan_dok_zones(list(data.get("scan_dok_zones") or []))
        self.set_scan_distrikt_zones(list(data.get("scan_distrikt_zones") or []))
        self.set_roaming_clusters(list(data.get("roaming_clusters") or []))


# --------------------------------------------------------------------------------------
# Zones block (used both for the global "zones:" and each codeplug's own override)
# --------------------------------------------------------------------------------------


class ZonesEditor(QWidget):
    """One "zones:" block - see Codeplug.generate_zones()/the module docstring in
    codeplug.py for what each field does. `show_geo_zones_map` (default True) is passed
    through to GeoZonesEditor - see its own docstring for why the per-codeplug zones
    override sets this False.

    `include_roaming_zones_editor` (default True): whether THIS instance owns its own
    "Roamingzonen" section (see RoamingZonesEditor) at all. The global "Zonen (global)" tab
    keeps it (True, the default) - there's no override complexity there, everything really
    is "local" to that one instance. CodeplugWidget's own per-codeplug zones override passes
    False instead: that inner ZonesEditor gets fully disabled (QWidget.setEnabled(False),
    cascading to every child) whenever the override checkbox is unchecked - which would make
    a nested RoamingZonesEditor's own checkboxes uninteractive right when they're needed most
    (roaming stays independently locally choosable even while geo_zones itself is inherited -
    see RoamingZonesEditor's own docstring). CodeplugWidget instead owns a separate,
    always-enabled RoamingZonesEditor of its own, placed right after the whole zones-override
    section rather than nested inside it - see its own __init__ for the wiring."""

    def __init__(
        self, show_geo_zones_map: bool = True, include_roaming_zones_editor: bool = True, parent=None,
        *, collapse_buttons: bool = True,
    ):
        super().__init__(parent)
        self._include_roaming_zones_editor = include_roaming_zones_editor
        # See set_expert_mode()/values() - True (the default) keeps every field below at full
        # effect until MainWindow explicitly wires this to GeneralTab.expert_mode_check.
        self._expert_mode = True
        self.countries_editor = MultiColumnStringListEditor(COUNTRY_SUGGESTIONS, tr("Land"))
        self.bands_editor = StringListEditor(BAND_SUGGESTIONS, tr("Band"), sort_alphabetically=True)
        self.modes_editor = StringListEditor(MODE_SUGGESTIONS, tr("Modus"), sort_alphabetically=True)
        self.networks_editor = StringListEditor(NETWORK_SUGGESTIONS, tr("Netzwerk"), sort_alphabetically=True)

        self.split_zones_by_combo = NoWheelComboBox()
        self.split_zones_by_combo.addItems(["(keine)", "mode", "network"])

        self.max_channels_per_zone = OptionalInt(1, 100000)
        self.min_channels_to_split = OptionalInt(0, 100000)

        self.coverage_for_geo_zones_check = QCheckBox(tr("Für Geo-Zonen anwenden"))
        self.coverage_for_geo_zones_check.setChecked(True)
        self.coverage_for_geo_zones_check.setToolTip(tr(
            "Aus: Geo-Zonen erhalten keine per Funkhorizont ermittelten externen Relais "
            "außerhalb ihrer eigenen Grenze - unabhängig von den Schwellwerten unten."
        ))
        self.coverage_for_dok_zones_check = QCheckBox(tr("Für DOK-Zonen anwenden"))
        self.coverage_for_dok_zones_check.setChecked(True)
        self.coverage_for_dok_zones_check.setToolTip(tr(
            "Aus: Ortsverband-Zonen erhalten keine per Funkhorizont ermittelten externen "
            "Relais außerhalb ihrer eigenen Grenze - unabhängig von den Schwellwerten unten."
        ))
        self.coverage_for_dok_distrikt_zones_check = QCheckBox(tr("Für Distrikt-Zonen anwenden"))
        self.coverage_for_dok_distrikt_zones_check.setChecked(True)
        self.coverage_for_dok_distrikt_zones_check.setToolTip(tr(
            "Aus: Distrikt-Zonen erhalten keine per Funkhorizont ermittelten externen "
            "Relais außerhalb ihrer eigenen Grenze - unabhängig von den Schwellwerten unten."
        ))
        self.coverage_min_quality_percent = QSpinBox()
        self.coverage_min_quality_percent.setRange(1, 100)
        self.coverage_min_quality_percent.setValue(50)
        self.coverage_min_quality_percent.setSuffix(" %")
        self.coverage_min_quality_percent.setToolTip(tr(
            "Mindestqualität, die ein externes Relais im Up- und Downlink erreichen muss.\n\n"
            "Ein Relais gilt als erreichbar, sobald mindestens eine H3-Zelle der Zone diese "
            "Qualität in beiden Richtungen erreicht - es gibt keine Mindestfläche mehr. Zuerst "
            "wird pro Relais grob geprüft (große H3-Zellen); reicht keine davon aus, werden "
            "deren kleinere Teilzellen einzeln nachgeprüft, bis eine reicht oder alle "
            "geprüft wurden."
        ))
        coverage_box = _CollapsibleGroupBox(tr("Funkabdeckung außerhalb der Zonengrenzen"))
        coverage_layout = QFormLayout(coverage_box)
        coverage_layout.addRow(self.coverage_for_geo_zones_check)
        coverage_layout.addRow(self.coverage_for_dok_zones_check)
        coverage_layout.addRow(self.coverage_for_dok_distrikt_zones_check)
        coverage_layout.addRow(tr("Mindestqualität Up-/Downlink:"), self.coverage_min_quality_percent)

        self.generate_country_zones_check = QCheckBox(tr("Alphabetische Länder-/Präfix-Zonen generieren"))
        self.generate_country_zones_check.setChecked(True)
        self.generate_country_zones_check.setToolTip(tr(
            "Aus: die automatischen Länder-/Rufzeichenpräfix-Zonen (\"#\"-Zonen) werden "
            "nicht erzeugt - nur die anderen Zonen (Geo-Zonen, Hotspot-Zonen, lizenzfreie "
            "Zonen, ...) bleiben bestehen. Ein Relais, das dabei in keiner anderen Zone "
            "landet, wird dann gar nicht erst als Kanal erzeugt - kein verschwendeter "
            "Kanalspeicher für nirgends sichtbare Kanäle."
        ))

        self.restrict_country_zones_check = QCheckBox(
            tr("Länderzonen auf Kanäle beschränken, die auch in einer anderen Zone sind")
        )
        self.restrict_country_zones_check.setToolTip(tr(
            "Nur wählbar, wenn alphabetische Länder-/Präfix-Zonen oben aktiviert sind. Ein "
            "Relais landet dann nur noch in seiner Länderzone, wenn es zusätzlich auch in "
            "einer anderen Zone liegt (in der Praxis: einer Geo-Zone - Hotspot-/lizenzfreie/"
            "OV-/CALL-APRS-Kanäle sind ohnehin nie Teil von Länderzonen). Ein dadurch "
            "ausgeschlossenes Relais, das auch sonst in keiner Zone landet, wird gar nicht "
            "erst als Kanal erzeugt - kein verschwendeter Kanalspeicher für nirgends "
            "sichtbare Kanäle."
        ))
        self.generate_country_zones_check.toggled.connect(self.restrict_country_zones_check.setEnabled)
        self.restrict_country_zones_check.setEnabled(self.generate_country_zones_check.isChecked())

        # Disabled/force-unchecked whenever there are no manual channels to put in it (see
        # set_manual_channels_available(), called from outside this class - this editor has
        # no manual-channels list of its own to check against, global or per-codeplug).
        self.manual_channels_zone_check = QCheckBox(tr("Zone für alle manuellen Kanäle generieren"))
        self.manual_channels_zone_check.setEnabled(False)
        self.manual_channels_zone_check.setToolTip(tr(
            "Sammelt alle Kanäle aus \"Manuelle Kanäle\" in einer eigenen Zone, statt sie "
            "nur in ihrer normalen Länder-/Präfix-Zone erscheinen zu lassen. Nur wählbar, "
            "wenn es (global bzw. für dieses Codeplug) tatsächlich manuelle Kanäle gibt."
        ))

        self.marine_check = QCheckBox(tr("Marine (VHF) Zone generieren"))
        self.marine_scan_list_check = QCheckBox(tr("Scanlist Marine (VHF)"))
        self.marine_scan_list_check.setToolTip(tr(
            "Nur wählbar, wenn die Marine-Zone oben aktiviert ist. Erzeugt eine eigene "
            "ScanList.CSV-Scanliste mit den Marine-Kanälen."
        ))
        self.marine_check.toggled.connect(self.marine_scan_list_check.setEnabled)
        self.marine_scan_list_check.setEnabled(self.marine_check.isChecked())

        self._license_free_scan_list_counts = {
            "pmr": len(license_free.PMR446_CHANNELS),
            "freenet": len(license_free.FREENET_CHANNELS),
            "lpd": len(license_free.LPD433_CHANNELS),
        }
        self._scan_list_max_channels: int | None = None
        self._scan_list_model_name = ""
        self._scan_lists_supported = True

        self.pmr_check = QCheckBox("PMR446")
        self.pmr_scan_list_check = QCheckBox()
        self.pmr_scan_list_check.setToolTip(tr(
            "Nur wählbar, wenn die PMR446-Zone aktiviert ist. Erzeugt eine eigene "
            "ScanList.CSV-Scanliste mit den PMR446-Kanälen."
        ))

        self.freenet_check = QCheckBox(tr("Freenet"))
        self.freenet_scan_list_check = QCheckBox()
        self.freenet_scan_list_check.setToolTip(tr(
            "Nur wählbar, wenn die Freenet-Zone aktiviert ist. Erzeugt eine eigene "
            "ScanList.CSV-Scanliste mit den Freenet-Kanälen."
        ))

        self.lpd_check = QCheckBox("LPD433")
        self.lpd_scan_list_check = QCheckBox()
        self.lpd_scan_list_check.setToolTip(tr(
            "Nur wählbar, wenn die LPD433-Zone aktiviert ist. Erzeugt eine eigene "
            "ScanList.CSV-Scanliste mit den LPD433-Kanälen."
        ))

        self.license_free_scan_list_check = QCheckBox()
        self.license_free_scan_list_check.setToolTip(tr(
            "Fasst die mindestens zwei ausgewählten Einzel-Scanlisten für PMR446, Freenet "
            "und/oder LPD433 zusätzlich in einer ScanList.CSV-Scanliste zusammen. Der Name "
            "der Liste wird aus den Namen der ausgewählten Zonen gebildet. Marine (VHF) ist "
            "nie enthalten, da es - anders als PMR446/Freenet/LPD433 - in den meisten "
            "Ländern nicht wirklich lizenzfrei ist."
        ))
        self._license_free_scan_warning = QLabel()
        self._license_free_scan_warning.setWordWrap(True)
        self._license_free_scan_warning.setStyleSheet("color: #a00000;")

        # The summary needs at least two selected source scan lists. It deliberately leaves
        # the individual lists active: the summary is an additional convenience list, not a
        # competing alternative.
        def _refresh_license_free_scan_list_enabled() -> None:
            self.pmr_scan_list_check.setEnabled(self.pmr_check.isChecked())
            self.freenet_scan_list_check.setEnabled(self.freenet_check.isChecked())
            self.lpd_scan_list_check.setEnabled(self.lpd_check.isChecked())
            selected_scan_lists = sum((
                self.pmr_check.isChecked() and self.pmr_scan_list_check.isChecked(),
                self.freenet_check.isChecked() and self.freenet_scan_list_check.isChecked(),
                self.lpd_check.isChecked() and self.lpd_scan_list_check.isChecked(),
            ))
            self.license_free_scan_list_check.setEnabled(selected_scan_lists >= 2)
            selected_channels = sum((
                count for key, count in self._license_free_scan_list_counts.items()
                if getattr(self, f"{key}_check").isChecked()
                and getattr(self, f"{key}_scan_list_check").isChecked()
            ))
            self.pmr_scan_list_check.setText(
                tr("Scanlist PMR446 ({count})").format(count=self._license_free_scan_list_counts['pmr'])
            )
            self.freenet_scan_list_check.setText(
                tr("Scanlist Freenet ({count})").format(count=self._license_free_scan_list_counts['freenet'])
            )
            self.lpd_scan_list_check.setText(
                tr("Scanlist LPD433 ({count})").format(count=self._license_free_scan_list_counts['lpd'])
            )
            self.license_free_scan_list_check.setText(
                tr("Scanlisten zusammenfassen ({count})").format(count=selected_channels)
            )
            over_limit = (
                self._scan_lists_supported
                and self.license_free_scan_list_check.isChecked()
                and self._scan_list_max_channels is not None
                and selected_channels > self._scan_list_max_channels
            )
            self._license_free_scan_warning.setVisible(over_limit)
            if over_limit:
                self._license_free_scan_warning.setText(
                    tr("⚠ {model}: {count} Kanäle in der zusammengefassten Scanliste, maximal {limit}.").format(
                        model=self._scan_list_model_name, count=selected_channels,
                        limit=self._scan_list_max_channels,
                    )
                )

        self._refresh_license_free_scan_list_enabled = _refresh_license_free_scan_list_enabled
        self.pmr_check.toggled.connect(_refresh_license_free_scan_list_enabled)
        self.freenet_check.toggled.connect(_refresh_license_free_scan_list_enabled)
        self.lpd_check.toggled.connect(_refresh_license_free_scan_list_enabled)
        self.pmr_scan_list_check.toggled.connect(_refresh_license_free_scan_list_enabled)
        self.freenet_scan_list_check.toggled.connect(_refresh_license_free_scan_list_enabled)
        self.lpd_scan_list_check.toggled.connect(_refresh_license_free_scan_list_enabled)
        _refresh_license_free_scan_list_enabled()

        self.dok_zones_editor = DokZonesEditor()
        self.dok_zones_editor.setToolTip(tr(
            "Jede Ortsverband- und Distrikt-Zone basiert auf einer echten Voronoi-Zerlegung "
            "(Relais gehören zum geographisch nächsten OV bzw. Distrikt, ohne Entfernungs-"
            "grenze) - unabhängig von der Auswahl hier, die nur entscheidet, ob für diesen "
            "OV/Distrikt tatsächlich eine eigene Zone erzeugt wird. Eine OV-Rundenfrequenz "
            "(aus DARC-DOK.yaml, falls vorhanden) landet automatisch in der Zone ihres "
            "eigenen OVs bzw. Distrikts, sofern diese ausgewählt ist - sonst nur, wenn sie "
            "zusätzlich in einer Geo-Zone liegt."
        ))

        self.geo_zones_editor = GeoZonesEditor(
            countries_provider=lambda: self.countries_editor.values(), show_map=show_geo_zones_map
        )
        self.hotspot_zones_editor = HotspotZonesEditor()
        self.roaming_zones_editor = RoamingZonesEditor() if include_roaming_zones_editor else None
        roaming_zones_editor = self.roaming_zones_editor
        if roaming_zones_editor is not None:
            # Narrowed local, not self.roaming_zones_editor directly: narrowing an
            # attribute access doesn't survive into a lambda's own later-evaluated body
            # (pyright can't prove the attribute stays unchanged in between), but a plain
            # local variable's narrowing does.
            self.geo_zones_editor.changed.connect(
                lambda: roaming_zones_editor.set_geo_zone_names(
                    [str(entry.get("name", "")) for entry in self.geo_zones_editor.values()]
                )
            )
            self.dok_zones_editor.changed.connect(
                lambda: _refresh_roaming_dok_distrikt_names(self.dok_zones_editor, roaming_zones_editor)
            )
            # Lets DokZonesEditor's own map pickers (DokMapPickerDialog/DistriktMapPickerDialog)
            # read the CURRENT DMR-/GPS-roaming selection to color their polygons, and write
            # a context-menu toggle straight back into this same live RoamingZonesEditor
            # instance - see DokZonesEditor.set_roaming_zones_editor()'s own docstring.
            self.dok_zones_editor.set_roaming_zones_editor(roaming_zones_editor)

        countries_box = _CollapsibleGroupBox(tr(
            "Länder (Positivliste - nur diese werden überhaupt berücksichtigt; darf nicht leer sein, "
            "mindestens ein Land muss aktiv sein)"
        ))
        countries_layout = QVBoxLayout(countries_box)
        countries_layout.addWidget(self.countries_editor)

        filter_box = _CollapsibleGroupBox(tr(
            "Filter - nur Relais einschließen, die hierauf passen (leer = alle) - gilt "
            "pauschal für ALLE gebildeten Zonen (alphabetische Länder-/Präfix-Zonen UND Geo-Zonen)"
        ))
        filter_box.setToolTip(tr(
            "Wirkt VOR jeder Zonenbildung, direkt auf den Relais-Pool: ein Relais, das hier "
            "nicht durchkommt, taucht in keiner Zone auf - weder in einer alphabetischen "
            "Länder-/Präfix-Zone noch in einer Geo-Zone. Für einen zusätzlichen Filter nur "
            "innerhalb einer einzelnen Geo-Zone (kann diesen globalen Filter weiter "
            "einschränken, aber nie aufweiten) siehe deren eigenes Filter-Feld."
        ))
        filter_form = QFormLayout(filter_box)
        filter_form.addRow(tr("Bänder:"), self.bands_editor)
        filter_form.addRow(tr("Modi:"), self.modes_editor)
        filter_form.addRow(tr("Netzwerke:"), self.networks_editor)
        self._filter_box = filter_box

        split_box = _CollapsibleGroupBox(tr("Aufteilung der Zonen"))
        split_form = QFormLayout(split_box)
        split_form.addRow(self.generate_country_zones_check)
        split_form.addRow(self.restrict_country_zones_check)
        split_form.addRow(self.manual_channels_zone_check)
        split_form.addRow(tr("Zonen zusätzlich aufteilen nach:"), self.split_zones_by_combo)
        split_form.addRow(tr("Max. Kanäle je Zone:"), self.max_channels_per_zone)
        split_form.addRow(tr("Min. Kanäle, ab denen aufgeteilt wird:"), self.min_channels_to_split)
        self._split_box = split_box

        # Shown instead of (never alongside) the matching *_scan_list_check whenever
        # set_scan_lists_supported(False) is in effect - see that method's own docstring.
        # Kept short/inline (not _wrapped_label()) since each sits in a QHBoxLayout meant
        # for compact same-row controls, not a multi-line paragraph.
        _SCAN_LIST_NOTE_TEXT = tr("OpenGD77 scannt immer zonenweise (keine scanlisten notwendig)")
        self._marine_scan_list_note = QLabel(_SCAN_LIST_NOTE_TEXT)
        self._marine_scan_list_note.setVisible(False)

        marine_box = _CollapsibleGroupBox(tr("Marine (VHF) (Listen-Only)"))
        marine_layout = QHBoxLayout(marine_box)
        marine_layout.addWidget(self.marine_check)
        marine_layout.addWidget(self.marine_scan_list_check)
        marine_layout.addWidget(self._marine_scan_list_note)
        marine_layout.addStretch(1)

        license_free_box = _CollapsibleGroupBox(tr("Lizenzfreie Zonen (Listen-only)"))
        license_free_layout = QGridLayout(license_free_box)
        zones_header = QLabel(tr("Zonen erzeugen"))
        zones_header.setStyleSheet("font-weight: bold;")
        scan_lists_header = QLabel(tr("Scanlists erzeugen"))
        scan_lists_header.setStyleSheet("font-weight: bold;")
        self._scan_lists_header = scan_lists_header
        license_free_layout.addWidget(zones_header, 0, 0)
        license_free_layout.addWidget(scan_lists_header, 0, 1)
        license_free_layout.addWidget(self.pmr_check, 1, 0)
        license_free_layout.addWidget(self.pmr_scan_list_check, 1, 1)
        license_free_layout.addWidget(self.freenet_check, 2, 0)
        license_free_layout.addWidget(self.freenet_scan_list_check, 2, 1)
        license_free_layout.addWidget(self.lpd_check, 3, 0)
        license_free_layout.addWidget(self.lpd_scan_list_check, 3, 1)
        license_free_layout.addWidget(self.license_free_scan_list_check, 4, 1)
        license_free_layout.addWidget(self._license_free_scan_warning, 5, 0, 1, 2)
        license_free_layout.setColumnStretch(2, 1)
        self._license_free_box = license_free_box

        dok_box = _CollapsibleGroupBox(tr("DOK-Zonen (Voronoi)"))
        dok_layout = QVBoxLayout(dok_box)
        dok_layout.addWidget(self.dok_zones_editor)

        geo_zones_box = _CollapsibleGroupBox(tr("Geo-Zonen"))
        geo_zones_layout = QVBoxLayout(geo_zones_box)
        geo_zones_layout.addWidget(self.geo_zones_editor)

        hotspot_zones_box = _CollapsibleGroupBox(tr("Hotspot-Zonen"))
        hotspot_zones_layout = QVBoxLayout(hotspot_zones_box)
        hotspot_zones_layout.addWidget(self.hotspot_zones_editor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if collapse_buttons:
            # `collapse_buttons=False`: the owner puts its own row above (CodeplugWidget, whose
            # row must stay clickable while this editor is disabled/inherited).
            layout.addLayout(_section_buttons_row(self))
        layout.addWidget(coverage_box)
        layout.addWidget(countries_box)
        layout.addWidget(filter_box)
        layout.addWidget(split_box)
        layout.addWidget(marine_box)
        layout.addWidget(license_free_box)
        layout.addWidget(dok_box)
        layout.addWidget(geo_zones_box)
        layout.addWidget(hotspot_zones_box)
        if self.roaming_zones_editor is not None:
            roaming_zones_box = _CollapsibleGroupBox(tr("DMR- und GPS-Roamingzonen"))
            roaming_zones_layout = QVBoxLayout(roaming_zones_box)
            roaming_zones_layout.addWidget(self.roaming_zones_editor)
            layout.addWidget(roaming_zones_box)

    def set_scan_lists_supported(self, supported: bool) -> None:
        """Every scan-list checkbox in this block - marine/pmr/freenet/lpd/license-free -
        is hidden (or, for the standalone marine checkbox, replaced by an explanatory note)
        when `supported` is False, since OpenGD77 has no scan-list concept at all: its own
        firmware deliberately omits it in favor of zone-based scanning instead (scanning
        the current zone's own channels - confirmed via the OpenGD77 forums, "Scan list,
        sorting channels, zones", t=3311), and this project's own opengd77.py accordingly
        never writes a ScanList.csv or reads any "*_scan_list" config key - there's nothing
        for these controls to do for an OpenGD77 codeplug. The four grid checkboxes under
        "Lizenzfreie Zonen" share one heading already, so that heading's own text becomes
        the note instead of repeating it four times.

        Called from CodeplugWidget._refresh_models() with that codeplug's own manufacturer;
        the global "Zonen (global)" tab never calls this (stays always-supported -
        manufacturer-agnostic, since an AnyTone codeplug could still be inheriting it even
        if others in the same config are OpenGD77)."""
        self._scan_lists_supported = supported
        self.marine_scan_list_check.setVisible(supported)
        self._marine_scan_list_note.setVisible(not supported)
        for widget in (
            self.pmr_scan_list_check, self.freenet_scan_list_check,
            self.lpd_scan_list_check, self.license_free_scan_list_check,
        ):
            widget.setVisible(supported)
        self._scan_lists_header.setText(
            tr("Scanlists erzeugen") if supported
            else tr("OpenGD77 scannt immer zonenweise (keine scanlisten notwendig)")
        )
        self._refresh_license_free_scan_list_enabled()

    def set_country_zones_supported(self, supported: bool) -> None:
        """Hides generate_country_zones_check/restrict_country_zones_check (and, when
        disabling, force-unchecks the first one) when `supported` is False - Hytera never
        gets the automatic alphabetical country/prefix zones (explicitly requested).
        Authoritatively enforced in cpgen.build_codeplug_channels() regardless of this
        widget's own state (see its own comment) - this only keeps the local zones-override
        editor from showing an option that's always overridden to False anyway.

        Called from CodeplugWidget._refresh_models() with that codeplug's own manufacturer;
        the global "Zonen (global)" tab never calls this (stays always-supported -
        manufacturer-agnostic, same reasoning as set_scan_lists_supported())."""
        if not supported:
            self.generate_country_zones_check.setChecked(False)
        self.generate_country_zones_check.setVisible(supported)
        self.restrict_country_zones_check.setVisible(supported)

    def set_manual_channels_available(self, available: bool) -> None:
        """Enables manual_channels_zone_check (disabled by default - see __init__) once
        there are manual channels to actually put in it; force-unchecks it again the
        moment that stops being true, same enable-cascade pattern as
        generate_country_zones_check/restrict_country_zones_check above.

        Called from outside this class, since a ZonesEditor has no manual-channels list of
        its own: MainWindow wires the global "Zonen (global)" tab to `manual_channels_tab`'s
        own `changed` signal; CodeplugWidget wires its per-codeplug zones override to
        `manual_channels_override.inner`'s own `changed` signal, which already reflects
        whichever of the local override or the inherited global list that section is
        CURRENTLY showing (see OverridableSection's own docstring)."""
        self.manual_channels_zone_check.setEnabled(available)
        if not available:
            self.manual_channels_zone_check.setChecked(False)

    def set_scan_list_capacity(self, max_channels: int | None, model_name: str = "") -> None:
        """Show a device-specific warning for an oversized selected license-free summary.
        The generator still performs the authoritative post-build hard-limit check."""
        self._scan_list_max_channels = max_channels
        self._scan_list_model_name = model_name
        self._refresh_license_free_scan_list_enabled()

    # Boolean zones fields that only take effect in expert mode - see set_expert_mode()/
    # values(). restrict_country_zones_to_other_zones/manual_channels_zone belong to the
    # "Aufteilung der Zonen" box; the rest belong to "Lizenzfreie Zonen" (marine/
    # marine_scan_list are a separate box, NOT gated here - only license-free zones were
    # requested to fall back to "none generated" while expert mode is off).
    _EXPERT_ONLY_BOOL_KEYS = frozenset({
        "restrict_country_zones_to_other_zones", "manual_channels_zone",
        "pmr", "pmr_scan_list", "freenet", "freenet_scan_list",
        "lpd", "lpd_scan_list", "license_free_scan_list",
    })

    def set_expert_mode(self, enabled: bool) -> None:
        """Hides the global filter ("Bänder/Modi/Netzwerke"), "Aufteilung der Zonen" and
        "Lizenzfreie Zonen" boxes while expert mode is off, and makes values() fall back to
        their own "nothing configured" defaults (no filter, no zone splitting, no license-free
        zones/scanlists) for as long as it stays off - see values() itself. Explicitly
        requested, so a non-expert setup never has any of these silently in effect just
        because they were configured once while expert mode was on. The widgets themselves
        are left untouched (not cleared), so turning expert mode back on shows exactly what
        was configured before."""
        self._expert_mode = enabled
        self._filter_box.setVisible(enabled)
        self._split_box.setVisible(enabled)
        self._license_free_box.setVisible(enabled)

    def values(self, *, include_false_booleans: bool = False, include_empty_lists: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {
            "coverage_min_quality_percent": self.coverage_min_quality_percent.value(),
        }
        if self.countries_editor.values():
            result["countries"] = self.countries_editor.values()
        if self._expert_mode:
            if self.bands_editor.values():
                result["bands"] = self.bands_editor.values()
            if self.modes_editor.values():
                result["modes"] = self.modes_editor.values()
            if self.networks_editor.values():
                result["networks"] = self.networks_editor.values()
            if self.split_zones_by_combo.currentText() != "(keine)":
                result["split_zones_by"] = self.split_zones_by_combo.currentText()
        # generate_country_zones (unlike every other zones boolean here) defaults to True
        # when absent from a "zones:" mapping - see set_values() below and
        # codeplug.generate_zones()'s own signature - so it must be written explicitly
        # whenever it's UNCHECKED, not just when include_false_booleans is on: the compact,
        # default-omitting global form below assumes an omitted key already matches its own
        # "unset" default, which is only true for every OTHER boolean here (all default to
        # False when absent). Omitting an unchecked generate_country_zones would silently
        # flip it back to True the next time this config is loaded. While expert mode is off,
        # "Aufteilung der Zonen" is hidden, so this always reads as its own true default (True)
        # regardless of what's checked underneath.
        generate_country_zones = (
            self.generate_country_zones_check.isChecked() if self._expert_mode else True
        )
        if not generate_country_zones or include_false_booleans:
            result["generate_country_zones"] = generate_country_zones
        # Same default-True special case as generate_country_zones above (see its own
        # comment) - all three coverage toggles default to True (preserves the previously
        # unconditional behavior for a config saved before these existed), so an unchecked
        # box must be written explicitly too, not just an unchecked-by-default one.
        if not self.coverage_for_geo_zones_check.isChecked() or include_false_booleans:
            result["coverage_for_geo_zones"] = self.coverage_for_geo_zones_check.isChecked()
        if not self.coverage_for_dok_zones_check.isChecked() or include_false_booleans:
            result["coverage_for_dok_zones"] = self.coverage_for_dok_zones_check.isChecked()
        if not self.coverage_for_dok_distrikt_zones_check.isChecked() or include_false_booleans:
            result["coverage_for_dok_distrikt_zones"] = self.coverage_for_dok_distrikt_zones_check.isChecked()
        boolean_controls = {
            "restrict_country_zones_to_other_zones": self.restrict_country_zones_check,
            "manual_channels_zone": self.manual_channels_zone_check,
            "marine": self.marine_check,
            "marine_scan_list": self.marine_scan_list_check,
            "pmr": self.pmr_check,
            "pmr_scan_list": self.pmr_scan_list_check,
            "freenet": self.freenet_check,
            "freenet_scan_list": self.freenet_scan_list_check,
            "lpd": self.lpd_check,
            "lpd_scan_list": self.lpd_scan_list_check,
            "license_free_scan_list": self.license_free_scan_list_check,
        }
        for key, control in boolean_controls.items():
            checked = control.isChecked()
            if not self._expert_mode and key in self._EXPERT_ONLY_BOOL_KEYS:
                checked = False
            # A codeplug-local zones mapping deep-merges with the global mapping.  It must
            # therefore contain both True and False values; omission means inheritance.
            # Global values retain their compact, default-omitting representation.
            if checked or include_false_booleans:
                result[key] = checked
        if self._expert_mode and self.max_channels_per_zone.value() is not None:
            result["max_channels_per_zone"] = self.max_channels_per_zone.value()
        if self._expert_mode and self.min_channels_to_split.value() is not None:
            result["min_channels_to_split"] = self.min_channels_to_split.value()
        # A codeplug-local zones mapping REPLACES (not merges) each of these four lists on
        # the global mapping - config._deep_merge() only overwrites a key the override dict
        # actually contains, so omitting one here because it happens to be empty would mean
        # "inherit the global list" instead of the local override's own, deliberately empty,
        # "no zones of this kind at all" - same "omission means inheritance" problem
        # include_false_booleans already solves for the booleans above, and the same fix:
        # the global tab's own call keeps the compact, omit-if-empty form; a local override
        # (see AnytoneWidget.values() below) passes include_empty_lists=True instead.
        if self.dok_zones_editor.selected_doks() or include_empty_lists:
            result["dok_zones"] = self.dok_zones_editor.selected_doks()
        if self.dok_zones_editor.selected_distrikte() or include_empty_lists:
            result["dok_distrikt_zones"] = self.dok_zones_editor.selected_distrikte()
        if self.geo_zones_editor.values() or include_empty_lists:
            result["geo_zones"] = self.geo_zones_editor.values()
        if self.hotspot_zones_editor.values() or include_empty_lists:
            result["hotspot_zones"] = self.hotspot_zones_editor.values()
        # Only present when this instance actually owns a RoamingZonesEditor (see
        # include_roaming_zones_editor's own docstring) - CodeplugWidget's own per-codeplug
        # zones override passes False and merges ITS OWN separate, always-enabled
        # RoamingZonesEditor's values in independently instead (see its own __init__/
        # values()/set_values() for why: roaming stays locally choosable even while this
        # whole inner widget is disabled/inherited-from-global).
        if self.roaming_zones_editor is not None:
            roaming_zone_names = self.roaming_zones_editor.roaming_zone_names()
            if roaming_zone_names or include_empty_lists:
                result["roaming_zone_names"] = roaming_zone_names
            roaming_dok_zones = self.roaming_zones_editor.roaming_dok_zones()
            if roaming_dok_zones or include_empty_lists:
                result["roaming_dok_zones"] = roaming_dok_zones
            roaming_distrikt_zones = self.roaming_zones_editor.roaming_distrikt_zones()
            if roaming_distrikt_zones or include_empty_lists:
                result["roaming_distrikt_zones"] = roaming_distrikt_zones
            gps_roaming_zone_names = self.roaming_zones_editor.gps_roaming_zone_names()
            if gps_roaming_zone_names or include_empty_lists:
                result["gps_roaming_zone_names"] = gps_roaming_zone_names
            gps_roaming_dok_zones = self.roaming_zones_editor.gps_roaming_dok_zones()
            if gps_roaming_dok_zones or include_empty_lists:
                result["gps_roaming_dok_zones"] = gps_roaming_dok_zones
            gps_roaming_distrikt_zones = self.roaming_zones_editor.gps_roaming_distrikt_zones()
            if gps_roaming_distrikt_zones or include_empty_lists:
                result["gps_roaming_distrikt_zones"] = gps_roaming_distrikt_zones
            scan_zone_names = self.roaming_zones_editor.scan_zone_names()
            if scan_zone_names or include_empty_lists:
                result["scan_zone_names"] = scan_zone_names
            scan_dok_zones = self.roaming_zones_editor.scan_dok_zones()
            if scan_dok_zones or include_empty_lists:
                result["scan_dok_zones"] = scan_dok_zones
            scan_distrikt_zones = self.roaming_zones_editor.scan_distrikt_zones()
            if scan_distrikt_zones or include_empty_lists:
                result["scan_distrikt_zones"] = scan_distrikt_zones
            roaming_clusters = self.roaming_zones_editor.roaming_clusters()
            if roaming_clusters or include_empty_lists:
                result["roaming_clusters"] = roaming_clusters
        return result

    def set_values(self, data: dict[str, Any]) -> None:
        self.coverage_min_quality_percent.setValue(int(data.get("coverage_min_quality_percent", 50)))
        self.countries_editor.set_values(data.get("countries") or [])
        self.bands_editor.set_values(data.get("bands") or [])
        self.modes_editor.set_values(data.get("modes") or [])
        self.networks_editor.set_values(data.get("networks") or [])
        split_by = data.get("split_zones_by")
        self.split_zones_by_combo.setCurrentText(split_by if split_by in ("mode", "network") else "(keine)")
        self.generate_country_zones_check.setChecked(bool(data.get("generate_country_zones", True)))
        self.coverage_for_geo_zones_check.setChecked(bool(data.get("coverage_for_geo_zones", True)))
        self.coverage_for_dok_zones_check.setChecked(bool(data.get("coverage_for_dok_zones", True)))
        self.coverage_for_dok_distrikt_zones_check.setChecked(
            bool(data.get("coverage_for_dok_distrikt_zones", True))
        )
        self.restrict_country_zones_check.setChecked(bool(data.get("restrict_country_zones_to_other_zones", False)))
        self.manual_channels_zone_check.setChecked(bool(data.get("manual_channels_zone", False)))
        self.max_channels_per_zone.set_value(data.get("max_channels_per_zone"))
        self.min_channels_to_split.set_value(data.get("min_channels_to_split"))
        self.marine_check.setChecked(bool(data.get("marine", False)))
        self.marine_scan_list_check.setChecked(bool(data.get("marine_scan_list", False)))
        self.pmr_check.setChecked(bool(data.get("pmr", False)))
        self.pmr_scan_list_check.setChecked(bool(data.get("pmr_scan_list", False)))
        self.freenet_check.setChecked(bool(data.get("freenet", False)))
        self.freenet_scan_list_check.setChecked(bool(data.get("freenet_scan_list", False)))
        self.lpd_check.setChecked(bool(data.get("lpd", False)))
        self.lpd_scan_list_check.setChecked(bool(data.get("lpd_scan_list", False)))
        self.license_free_scan_list_check.setChecked(bool(data.get("license_free_scan_list", False)))
        self.dok_zones_editor.set_selected(data.get("dok_zones") or [], data.get("dok_distrikt_zones") or [])
        self.geo_zones_editor.set_values(data.get("geo_zones") or [])
        self.hotspot_zones_editor.set_values(data.get("hotspot_zones") or [])
        if self.roaming_zones_editor is not None:
            # geo_zones_editor.changed (emitted by its own set_values() above) already
            # refreshed roaming_zones_editor's own geo-zone name checklist - now apply this
            # "zones:" mapping's own saved roaming selection on top, unioned with any zone
            # that still carries the OLDER inline "roaming_zone": true (auto-migrated into
            # the new mechanism the moment an old config is loaded here - see
            # GeoZoneDialog's own docstring on why it no longer writes that field itself
            # going forward).
            legacy_inline_roaming = [
                str(entry.get("name", "")) for entry in (data.get("geo_zones") or []) if entry.get("roaming_zone")
            ]
            self.roaming_zones_editor.set_values(
                {
                    "roaming_zone_names": list(
                        set(data.get("roaming_zone_names") or []) | set(legacy_inline_roaming)
                    ),
                    "roaming_dok_zones": data.get("roaming_dok_zones") or [],
                    "roaming_distrikt_zones": data.get("roaming_distrikt_zones") or [],
                    "gps_roaming_zone_names": data.get("gps_roaming_zone_names") or [],
                    "gps_roaming_dok_zones": data.get("gps_roaming_dok_zones") or [],
                    "gps_roaming_distrikt_zones": data.get("gps_roaming_distrikt_zones") or [],
                    "scan_zone_names": data.get("scan_zone_names") or [],
                    "scan_dok_zones": data.get("scan_dok_zones") or [],
                    "scan_distrikt_zones": data.get("scan_distrikt_zones") or [],
                    "roaming_clusters": data.get("roaming_clusters") or [],
                }
            )


class OverridableSection(QWidget):
    """Wraps a widget (ZonesEditor/ContactsEditor/TalkgroupsEditor) behind a checkbox: only
    included in the saved codeplug entry (as an override of the matching global block) when
    checked - matching config.py's own "present -> replaces/deep-merges onto the global
    default, absent -> inherits it" behavior for a codeplug's own "zones:"/"contacts:"/
    "talkgroups:". `show_inherited_values` keeps the inner widget visible but disabled while
    unchecked, so a per-codeplug tab can show the effective global values in gray. Checking
    the box reveals an editable local override, initialized from the current global values the
    first time; _local_values remembers later local edits across an uncheck/recheck round-trip.

    Once checked (and configure() was given a provider - see CodeplugsEditor._add_tab()'s
    own global_section_widgets wiring), also shows a "Globale Einstellungen in diesen codeplug kopieren (überschreibt im Codeplug vorhandene Einstellungen)"
    button next to the checkbox: overwrites the inner widget's own (local) values with
    whatever the matching global section currently holds live (not necessarily saved yet),
    for replacing a local override with the current global values. The button only ever
    shows while checked. Confirms first (Kopieren/Abbrechen, default
    Abbrechen) since it discards whatever's already in the inner widget - same "ask before
    overwriting/discarding" pattern as everywhere else in this file that can lose already-
    entered data."""

    #: Emitted once, when a lazily built inner editor has just been created.
    built = Signal()

    def __init__(self, label: str, inner: Any, parent=None, *, show_inherited_values: bool = False):
        """`inner` is the editor widget - or a zero-argument factory for it: the editor is then
        built only when the section is first shown or something needs it (`.inner`), which keeps
        rarely opened, heavy sections (the per-codeplug zones editor, ~450 widgets) from being
        built for every codeplug tab at load time. Until then, changes that would touch the
        editor are queued (defer()) and replayed in order right after it is built."""
        super().__init__(parent)
        self._factory = None
        self._inner: Any = None
        self._placeholder: QWidget | None = None
        self._pending_ops: list[Callable[[Any], None]] = []
        self._inner_enabled = False
        self._inner_visible = False
        if isinstance(inner, QWidget):
            self._inner = inner
        else:
            self._factory = inner
            self._placeholder = QWidget()
        self._show_inherited_values = show_inherited_values
        self._global_values_provider = None
        # The last local override values seen when the section was hidden - restored on the
        # next re-check so toggling does not discard an in-progress local edit. None until
        # the first disable ever happens for this section.
        self._local_values: Any = None
        # `label` is always "<main text> (<parenthetical>)" - the checkbox itself only ever
        # shows the main text, in bold (the "Haupttext" every one of these override sections
        # opens with), with the "(...)" part split off into its own, normal-weight QLabel
        # right after it - QCheckBox has no rich-text support, so bolding only PART of its
        # own text isn't possible with one widget.
        main_text, paren_text = _split_main_and_parenthetical(label)
        self.checkbox = QCheckBox(main_text)
        bold_font = self.checkbox.font()
        bold_font.setBold(True)
        self.checkbox.setFont(bold_font)
        self.checkbox.toggled.connect(self._on_toggled)
        self.copy_btn = QPushButton(tr(
            "📋 Globale Einstellungen in diesen codeplug kopieren (überschreibt im Codeplug vorhandene Einstellungen)"
        ))
        self.copy_btn.setToolTip(tr(
            "Ersetzt die lokalen Einstellungen dieser Sektion durch die aktuellen "
            "globalen Einstellungen (fragt vorher nach)."
        ))
        self.copy_btn.clicked.connect(self._copy_from_global)
        self.copy_btn.setVisible(False)
        if self._inner is not None:
            self._inner.setEnabled(False)
            self._inner.setVisible(False)
        header = QHBoxLayout()
        header.addWidget(self.checkbox)
        if paren_text:
            header.addWidget(QLabel(paren_text))
        header.addWidget(self.copy_btn)
        header.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addWidget(self._inner if self._inner is not None else self._placeholder)

    @property
    def inner(self) -> Any:
        """The inner editor - built now if it is still a lazy placeholder."""
        if self._inner is None:
            self._build_inner()
        return self._inner

    def is_built(self) -> bool:
        return self._inner is not None

    def defer(self, operation: Callable[[Any], None]) -> None:
        """Run `operation(inner)` now if the inner editor exists, else right after it is built
        (in the order the operations were deferred) - for wiring and state that must not force
        the build."""
        if self._inner is not None:
            operation(self._inner)
        else:
            self._pending_ops.append(operation)

    def _build_inner(self) -> None:
        factory, self._factory = self._factory, None
        assert factory is not None
        widget = factory()
        widget.setEnabled(self._inner_enabled)
        widget.setVisible(self._inner_visible)
        self._inner = widget
        placeholder, self._placeholder = self._placeholder, None
        if placeholder is not None:
            self.layout().replaceWidget(placeholder, widget)
            placeholder.deleteLater()
        operations, self._pending_ops = self._pending_ops, []
        for operation in operations:
            operation(widget)
        self.built.emit()

    def _set_inner_state(self, *, enabled: bool | None = None, visible: bool | None = None) -> None:
        """setEnabled()/setVisible() on the inner editor without forcing it to be built: the
        state is remembered and applied when it is."""
        if enabled is not None:
            self._inner_enabled = enabled
        if visible is not None:
            self._inner_visible = visible
        if self._inner is not None:
            if enabled is not None:
                self._inner.setEnabled(enabled)
            if visible is not None:
                self._inner.setVisible(visible)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._inner is None:
            self._build_inner()  # first time the section is actually on screen

    def configure(self, global_values_provider) -> None:
        """`global_values_provider` is a zero-arg callable returning the matching global
        section's own current values() (e.g. lambda: main_window.zones_tab.values()) - both
        powers the "Globale Einstellungen in diesen codeplug kopieren (überschreibt im Codeplug vorhandene Einstellungen)" button (stays hidden until this has
        actually been called) and supplies the starting values when a local override is
        enabled for the first time."""
        self._global_values_provider = global_values_provider
        self.copy_btn.setVisible(self.checkbox.isChecked() and global_values_provider is not None)
        if not self.checkbox.isChecked() and self._show_inherited_values:
            self.defer(lambda _inner: self._show_global_values())
            self._set_inner_state(visible=True)

    def _show_global_values(self) -> None:
        if self._global_values_provider is not None:
            self.inner.set_values(self._global_values_provider())

    def _on_toggled(self, checked: bool) -> None:
        if checked:
            # Restore a previously hidden local override; otherwise begin from the live
            # global values so enabling a local section is never an empty form surprise.
            if self._local_values is not None:
                self.inner.set_values(self._local_values)
            else:
                self._show_global_values()
        else:
            self._local_values = self.inner.values()
            if self._show_inherited_values:
                self._show_global_values()
        self._set_inner_state(enabled=checked, visible=checked or self._show_inherited_values)
        self.copy_btn.setVisible(checked and self._global_values_provider is not None)

    def _copy_from_global(self) -> None:
        if self._global_values_provider is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle(tr(
            "Globale Einstellungen in diesen codeplug kopieren (überschreibt im Codeplug vorhandene Einstellungen)"
        ))
        box.setText(tr(
            "Die lokalen Einstellungen dieser Sektion werden durch die aktuellen globalen "
            "Einstellungen ersetzt. Fortfahren?"
        ))
        copy_btn = box.addButton(tr("Kopieren"), QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn = box.addButton(tr("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec()
        if box.clickedButton() is not copy_btn:
            return
        self.inner.set_values(self._global_values_provider())

    def enabled(self) -> bool:
        return self.checkbox.isChecked()

    def set_enabled(self, value: bool) -> None:
        self.checkbox.setChecked(value)
        self._set_inner_state(enabled=value, visible=value or self._show_inherited_values)
        self.copy_btn.setVisible(value and self._global_values_provider is not None)


class GenericSettingsEditor(QWidget):
    """The manufacturer-independent backend fields (aprs_digipeater_path/aprs_comment -
    both AnytoneConfig and OpenGD77Config declare these same field names, see
    config.CpgenConfig.generic_settings/codeplugs()'s own "generic:" handling) - used both
    as the shared "Geraete-Standardwerte" defaults and, wrapped in an OverridableSection, as
    a codeplug's own override of them, regardless of that codeplug's manufacturer.

    Used to also have a "Default-DMR-Kontakt-ID" field (default_contact_id) here -
    removed, explicitly requested: it duplicated the "Talkgroups" tab's own
    "default_talkgroup" (both effectively set "the default contact/talkgroup a digital
    channel falls back to"). Every builder now uses one shared hardcoded fallback
    (codeplug.DEFAULT_CONTACT_TALKGROUP_ID/_NAME) instead when "default_talkgroup" itself
    is unset - see that constant's own docstring."""

    # AnyTone's own "Digipeater Path" CSV field takes this literally, with no separator
    # between hops (verified against anytone.py's build_channels(), which writes
    # config.aprs_digipeater_path straight into that column) - OpenGD77's own APRS.csv
    # splits the same string into separate Via1/Via2 columns instead (see opengd77.py's
    # _parse_digipeater_hops()), but takes the same free-form value here. Three conventional values:
    # "WIDE1-1WIDE2-1" (two-stage digipeating: local fill-in digi first, then regional),
    # "WIDE1-1" (local fill-in digi only), "WIDE2-1" (regional digi directly, skipping the
    # local hop) - AnytoneConfig's own default is the first.
    DIGIPEATER_PATH_OPTIONS = ["WIDE1-1WIDE2-1", "WIDE1-1", "WIDE2-1"]

    def __init__(self, parent=None):
        super().__init__(parent)
        # Empty fields normally mean "use the backend default".  Remember a deliberate
        # clear separately so a local generic override can instead replace an inherited
        # non-empty value with an explicit empty string.
        self._explicitly_cleared: set[str] = set()
        self.aprs_digipeater_path_combo = NoWheelComboBox()
        self.aprs_digipeater_path_combo.addItems(self.DIGIPEATER_PATH_OPTIONS)
        self.aprs_digipeater_path_combo.setToolTip(tr(
            "WIDE1-1WIDE2-1: zweistufiges Digipeating vom lokalen zum regionalen Digipeater.\n"
            "WIDE1-1: nutzt nur den lokalen Fill-In-Digipeater.\n"
            "WIDE2-1: nutzt direkt den regionalen Digipeater, überspringt den lokalen."
        ))
        self.aprs_comment_edit = QLineEdit()

        self.aprs_digipeater_path_combo.currentTextChanged.connect(
            lambda value: self._track_explicit_clear("aprs_digipeater_path", value)
        )
        self.aprs_comment_edit.textChanged.connect(
            lambda value: self._track_explicit_clear("aprs_comment", value)
        )

        form = QFormLayout(self)
        form.addRow(tr("APRS-Digipeater-Pfad:"), self.aprs_digipeater_path_combo)
        form.addRow(tr("APRS-Kommentar:"), self.aprs_comment_edit)

    def _track_explicit_clear(self, key: str, value: str) -> None:
        if value.strip():
            self._explicitly_cleared.discard(key)
        else:
            self._explicitly_cleared.add(key)

    def values(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        fields = {
            "aprs_digipeater_path": self.aprs_digipeater_path_combo.currentText().strip(),
            "aprs_comment": self.aprs_comment_edit.text().strip(),
        }
        for key, value in fields.items():
            if value or key in self._explicitly_cleared:
                result[key] = value
        return result

    def set_values(self, data: dict[str, Any]) -> None:
        controls = (self.aprs_digipeater_path_combo, self.aprs_comment_edit)
        for control in controls:
            control.blockSignals(True)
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
        for control in controls:
            control.blockSignals(False)
        self._explicitly_cleared = {key for key in (
            "aprs_digipeater_path", "aprs_comment"
        ) if key in data and not str(data[key] or "").strip()}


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
        backend_config, codeplug = entries[match]
    else:
        found = next((entry for entry in entries if entry[1].name == match), None)
        if found is None:
            raise ValueError(f"Codeplug {match!r} in der aktuellen Konfiguration nicht gefunden.")
        backend_config, codeplug = found
    label = f"{codeplug.callsign or '?'}-{codeplug.device_id or '?'}"
    if backend_config is None:
        raise ValueError(f"[{label}] unbekannter Hersteller {codeplug.manufacturer!r}.")
    try:
        model = backend_config.resolved_model()
        backend_config.resolved_callsign()
        backend_config.resolved_device_id()
    except cpgen_module.BUILDER_ERRORS as exc:
        raise ValueError(f"[{label}] {exc}") from exc
    # A blank callsign is a valid SWL (Short Wave Listener, no license) profile, same as an
    # explicit "SWL" - see cpgen.main()'s own equivalent normalization.
    if not codeplug.callsign.strip():
        codeplug.callsign = "SWL"
    return cpgen_config, model, codeplug, label


def _geo_zones_to_map_payload(geo_zones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert an already-resolved "geo_zones" list (place names turned into [lat, lon]
    pairs, e.g. by cpgen._resolve_geo_zones()) into the zone-payload shape _build_map_html()
    expects - CodeplugChannelsWorker gets its geo_zones resolved as a side effect of the
    full channel build. "color_key" defaults to this entry's
    own name - CodeplugChannelsWorker's own _apply_geo_zone_adjustments_to_payload() gives
    each piece of an auto-split geo-zone its own distinct one instead (see
    codeplug.GeoZoneAdjustment.sub_zones), so a split zone's pieces stay visually
    distinguishable from each other rather than blurring into one same-colored blob."""
    return [
        {
            "name": str(entry.get("name", "")),
            "mode": str(entry.get("mode", "area")),
            "radius_km": float(entry.get("radius_km", 0) or 0),
            "points": [tuple(point) for point in (entry.get("points") or [])],
            "color_key": str(entry.get("name", "")),
        }
        for entry in geo_zones
    ]


def _apply_geo_zone_adjustments_to_payload(
    zone_payloads: list[dict[str, Any]], adjustments: list
) -> list[dict[str, Any]]:
    """Replaces any zone in `zone_payloads` that codeplug._build_geo_zones() had to
    automatically shrink or split (`adjustments`, see codeplug.GeoZoneAdjustment - only ever
    non-empty after a full CodeplugChannelsWorker build, which is the only path that runs
    generate_zones() and so actually discovers whether a zone was oversized) with its real,
    adjusted shape(s) - one entry per codeplug.GeoZoneAdjustment.sub_zones piece, each
    carrying that piece's own (possibly interpolated) points/radius_km, its OWN name (e.g.
    "ROUTE 1"/"ROUTE 2") as "color_key" (see _build_map_html()) so a split zone's pieces are
    visually distinguishable from each other rather than blurring together into one
    same-colored blob, and carrying the adjustment's own message as "note" for a hover
    tooltip explaining what changed and why. A zone with no matching adjustment passes
    through unchanged."""
    adjustments_by_name = {adjustment.name: adjustment for adjustment in adjustments}
    result = []
    for zone in zone_payloads:
        adjustment = adjustments_by_name.get(zone["name"])
        if adjustment is None or not adjustment.sub_zones:
            result.append(zone)
            continue
        for sub_spec in adjustment.sub_zones:
            result.append({
                "source_geo_zone": zone.get("source_geo_zone", zone["name"]),
                "name": sub_spec.name,
                "mode": sub_spec.mode,
                "radius_km": float(sub_spec.radius_km or 0),
                "points": [tuple(point) for point in sub_spec.points],
                "color_key": sub_spec.name,
                "note": adjustment.message,
            })
    return result


# Small buffer radius around a roaming zone's own member-repeater points, so
# _geo_zone_hulls() still produces a visible area even for a zone with just 1-2 members
# (a hull needs >= 3 distinct points to be a real polygon) - a roaming zone has no
# configured radius of its own, unlike a geo-zone.
_ROAMING_ZONE_MAP_BUFFER_KM = 5.0


def _roaming_zones_to_map_payload(roaming_zone_points: dict[str, list[tuple[float, float]]]) -> list[dict[str, Any]]:
    """Builds _build_map_html()-shaped payloads for roaming zones (codeplug.roaming_zone_points,
    populated by codeplug._build_roaming()) - reuses the same "circle-around-each-point,
    convex hull over all of them" rendering _build_map_html() already does for a geo-zone
    ("mode": "area"), just fed a roaming zone's own member repeaters as "points" instead of
    a configured geo_zones entry's own points, since a roaming zone has no shape of its own
    to draw otherwise. "is_roaming": True lets _build_map_html()'s own JS give these a
    visually distinct style from a regular geo-zone (see its zone-drawing section)."""
    payloads = []
    for name, points in roaming_zone_points.items():
        if not points:
            continue
        payloads.append({
            "name": name,
            "mode": "area",
            "radius_km": _ROAMING_ZONE_MAP_BUFFER_KM,
            "points": points,
            "color_key": f"roaming:{name}",
            "note": "Roaming-Zone",
            "is_roaming": True,
        })
    return payloads


def _codeplug_stats(codeplug, model) -> dict[str, Any]:
    """Summary capacity numbers for one already-fully-built Codeplug (channels/zones/
    resolved_talkgroups/resolved_contacts all populated) against `model`'s own limits -
    powers MainWindow's top status bar (see CodeplugStatusBar). "contacts" combines
    resolved_talkgroups + resolved_contacts, matching how both anytone.py's
    DMRTalkGroups.CSV and opengd77.py's Contacts.csv actually store them together in one
    list - model.max_contacts is declared on both AnytoneModel and OpenGD77Model for
    exactly this reason. zone_channel_min/max/avg are 0 whenever there are no zones at all,
    rather than raising on an empty min()/max(); zone_channel_max_name is "" the same way
    (see CodeplugStatusBar's own "Kanäle je Zone" column, which names the actual zone this
    number came from rather than just showing a bare count).

    roaming_channels/roaming_zones/roaming_zone_channel_max and their max_roaming_* limits
    are all None/0 for a manufacturer with no roaming support (OpenGD77 - the getattr()
    defaults) - CodeplugStatusBar shows nothing for those, same as it already does for
    max_contacts. scan_lists/scan_list_channel_max (how many scan-list-flagged zones there
    are, and the largest one's own channel count) are similarly PRE-country-split (see
    codeplug._build_geo_zones()/anytone._split_scan_list_zone_by_country()) - this live
    preview never runs the manufacturer-specific builder that does that split (see
    CodeplugChannelsWorker's own docstring), so scan_list_channel_max is an upper bound and
    scan_lists a lower bound on the exact final ScanList.CSV row count/sizes: a piece
    already fitting here is guaranteed to still fit after splitting too, but a value shown
    as "too big" (or a count shown as "too few") here might still turn out differently once
    actually generated - the real, authoritative check is cpgen.py's own
    _check_device_limits(), reading codeplug.built_scan_lists after a real generation
    run."""
    zone_sizes = [len(zone.channels) for zone in codeplug.zones]
    largest_zone = max(codeplug.zones, key=lambda zone: len(zone.channels), default=None)
    scan_list_sizes = [
        len(zone.channels) for zone in codeplug.zones + codeplug.extra_scan_lists if zone.scan_list
    ]
    largest_roaming_zone = max(codeplug.roaming_zones, key=lambda rz: len(rz.channel_indexes), default=None)
    return {
        "channels": len(codeplug.channels),
        "max_channels": model.max_channels,
        "zones": len(codeplug.zones),
        "max_zones": model.max_zones,
        "zone_channel_min": min(zone_sizes) if zone_sizes else 0,
        "zone_channel_max": max(zone_sizes) if zone_sizes else 0,
        "zone_channel_max_name": largest_zone.name if largest_zone is not None else "",
        "zone_channel_avg": (sum(zone_sizes) / len(zone_sizes)) if zone_sizes else 0.0,
        "max_channels_per_zone": model.max_channels_per_zone,
        "contacts": len(codeplug.resolved_talkgroups) + len(codeplug.resolved_contacts),
        "max_contacts": getattr(model, "max_contacts", None),
        "roaming_channels": len(codeplug.roaming_channels),
        "max_roaming_channels": getattr(model, "max_roaming_channels", None),
        "roaming_zones": len(codeplug.roaming_zones),
        "max_roaming_zones": getattr(model, "max_roaming_zones", None),
        "roaming_zone_channel_max": len(largest_roaming_zone.channel_indexes) if largest_roaming_zone else 0,
        "roaming_zone_channel_max_name": largest_roaming_zone.name if largest_roaming_zone else "",
        "max_roaming_channels_per_zone": getattr(model, "max_roaming_channels_per_zone", None),
        "scan_lists": len(scan_list_sizes),
        "max_scan_lists": getattr(model, "max_scan_lists", None),
        "scan_list_channel_max": max(scan_list_sizes) if scan_list_sizes else 0,
        "max_scan_list_channels": getattr(model, "max_scan_list_channels", None),
    }


class _TeeStreamEmitter(QObject):
    """Like cpgen._TeeStream (forwards every write() to `original` while also collecting it
    in `buffer`), but ALSO re-emits each write() as a Qt signal - lets
    CodeplugChannelsWorker stream its progress live into a log view (see
    _ChannelCalculationLogDialog) while keeping the existing forward-to-console/buffer-for-
    failure behavior _TeeStream itself already provided. Not simply _StreamEmitter (used by
    GenerationWorker) - that one fully REPLACES stdout/stderr with the signal alone, with no
    pass-through or buffering, which would drop both a CLI-launched GUI's console output and
    the failure-case log this worker's own _ErrorLogDialog depends on."""

    text_written = Signal(str)

    def __init__(self, original, buffer: "io.StringIO"):
        super().__init__()
        self._original = original
        self._buffer = buffer

    def write(self, text: str) -> None:
        self._original.write(text)
        self._buffer.write(text)
        if text:
            self.text_written.emit(text)

    def flush(self) -> None:
        self._original.flush()


class CodeplugChannelsWorker(_LowPriorityThread):
    """Runs cpgen.build_codeplug_channels() on a background thread for one already-resolved
    (cpgen_config, model, codeplug) triple (live BrandMeister/RepeaterBook/repeatermap.de/geocoding calls,
    same as a real generation run), then emits the resulting channels as (channel name,
    lat, lon) tuples - shared by the codeplug editor's own live "what would actually
    generate" preview and the generated-codeplug viewer's map tab, so both agree exactly
    with what cpgen.main() itself would produce rather than a second, possibly-diverging
    implementation. Also resolves contacts/talkgroups (cpgen.py's own
    _resolve_contacts()/_resolve_talkgroups()/_collect_geo_zone_static_talkgroups() -
    otherwise only done by cpgen.main() itself, never by build_codeplug_channels() alone)
    and emits a stats summary (_codeplug_stats()) for MainWindow's top status bar - the same
    single live computation run powers the map, the channel filter and the status bar at
    once, rather than three separate (and separately expensive) live fetches."""

            # (all channels [(name, lat, lon, mode, network)], geo-zone shapes, names of channels that belong to
    # a geo-zone specifically - see codeplug.GEO_ZONE_NAME_MARKER - as opposed to a
    # country/prefix or hotspot zone; powers the "Geo-Zone" channel filter tier, names of
    # channels with no known coordinates at all - never plottable, shown instead in the
    # map's own "Ohne Geoposition" corner box regardless of the channel filter, a
    # _codeplug_stats() dict for the top status bar, a {raw geo_zones entry name ->
    # channel count} dict for this specific codeplug's own device - powers the per-codeplug
    # zones override's own "Kanäle" column, see GeoZonesEditor.configure_channel_counts() -
    # and every fetched repeater [(callsign, lat, lon)] that did NOT end up as a channel in
    # this codeplug at all (wrong band/mode/network, or dropped for device capacity) - drawn
    # as unlabeled gray dots for context, see _build_map_html()'s own background_repeaters -
    # the final alphabetic country/prefix zone names (for the map's own corner box), and
    # finally codeplug.geo_zone_channels itself ({geo-zone piece name -> its own channel
    # names}), powering CodeplugChannelsMapPanel's own per-zone multi-select: which channels
    # count as "in geo-zones" depends on which zones are actually selected there)
    finished_build = Signal(list, list, list, list, dict, dict, list, list, dict)
    failed = Signal(str)
    zone_progress = Signal(str)
    progress = Signal(str)

    def __init__(self, cpgen_config, model, codeplug, label: str, parent=None):
        super().__init__(parent)
        self.cpgen_config = cpgen_config
        self.model = model
        self.codeplug = codeplug
        self.label = label
        # Set at the very start of run() (on this worker's own thread) to
        # threading.get_ident() - NOT a Qt-level thread handle, which is a different value
        # radiohorizon_precompute.kill_rust_processes_for_thread() couldn't use. None until
        # then (a build superseded/window closed before run() even started this early has
        # no Rust subprocess to kill yet either way) - see _start_worker()'s and
        # _ChannelCalculationLogDialog's own docstrings on why a still-running build's Rust
        # subprocess must be killable from the Qt main thread.
        self.thread_ident: int | None = None
        # Set by cancel() (see its own docstring) - checked cooperatively, deep inside
        # radiohorizon_zones.select_repeaters_for_zone(), between (and within) zones. This
        # thread itself is never hard-killed (see _start_worker()'s own docstring on the
        # segfault that reproduced), so this is the only way a superseded build actually
        # stops instead of continuing to run in the background.
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Cooperative cancellation for a build superseded by a newer one (see
        _start_worker()). This worker's own thread is deliberately never hard-killed, so it
        keeps running until it next checks this flag - inside
        radiohorizon_zones.select_repeaters_for_zone(), which raises ZoneCheckCancelled the
        moment it notices, stopping this build promptly instead of it continuing to
        read-merge-write shared cache files a newer build also touches."""
        self._cancel_event.set()

    def run(self) -> None:
        self.thread_ident = threading.get_ident()
        import cpgen as cpgen_module
        # Imported here, before the try below, not inside it: the except clause there
        # references radiohorizon_zones.ZoneCheckCancelled, which must be resolvable even
        # if something inside the try itself blows up before reaching its own imports.
        import radiohorizon_zones
        import log_levels

        # Same process-wide setting cpgen.main() sets once at the start of a real generation
        # run (see its own docstring) - this live preview is the OTHER path that reaches
        # build_codeplug_channels(), so it needs to set it too, not inherit whatever a
        # previous real generation (or another codeplug's own preview) last left it at.
        log_levels.set_log_level(self.cpgen_config.log_level)

        # Captures every print()/warnings.warn() during this run (e.g. codeplug.py's own
        # "[label] zone generation failed: ..." from a raised CodeplugError, previously only
        # ever reaching whatever terminal happened to be running this GUI, invisible in a
        # packaged build with no console at all) into log_buffer, still also forwarding to
        # the real stdout/stderr for a CLI-launched GUI AND streaming it live via the
        # `progress` signal (see _TeeStreamEmitter, and _ChannelCalculationLogDialog on the
        # receiving end - explicitly requested in place of a bare indeterminate progress
        # spinner, same reasoning GenerationDialog already applies to a full generation run:
        # a potentially slow, terrain-modeling-heavy computation should show what it's
        # actually doing). Wraps the WHOLE method (not just build_codeplug_channels()) so a
        # later, unrelated failure - the bare `except Exception` below - has this same
        # context available too. Explicitly requested: show the actual log, scrollable and
        # copyable, instead of a bare message pointing at a console the user may not even
        # have (see _on_failed()).
        log_buffer = io.StringIO()
        original_stdout, original_stderr = sys.stdout, sys.stderr
        stdout_stream = _TeeStreamEmitter(original_stdout, log_buffer)
        stderr_stream = _TeeStreamEmitter(original_stderr, log_buffer)
        stdout_stream.text_written.connect(self.progress)
        stderr_stream.text_written.connect(self.progress)
        sys.stdout = stdout_stream
        sys.stderr = stderr_stream
        try:
            import brandmeister
            import codeplug as codeplug_module
            import geoapi_world
            import radioid

            geoapi_world_client = geoapi_world.GeoApiWorld(self.cpgen_config.geoapi_world_config())
            ov_sites, ov_channels = cpgen_module._load_ov_data()
            cept_frequencies_data = cpgen_module._load_cept_frequencies()
            all_repeaters: list = []
            total_repeaters = cpgen_module.build_codeplug_channels(
                self.codeplug, self.model, self.cpgen_config.repeaterbook_config(),
                self.cpgen_config.brandmeister_config(), self.cpgen_config.repeatermap_config(),
                geoapi_world_client, ov_channels, ov_sites, cept_frequencies_data, self.label,
                collect_all_repeaters=all_repeaters,
                coverage_cpgen_config=self.cpgen_config,
                cancel_event=self._cancel_event,
                zone_progress=lambda event: self.zone_progress.emit(event.to_json()),
            )
            if total_repeaters is None:
                log_text = log_buffer.getvalue().strip()
                self.failed.emit(log_text or f"[{self.label}] Kanal-Generierung fehlgeschlagen.")
                return
            result = [
                (
                    channel.name, channel.repeater.latitude, channel.repeater.longitude,
                    channel.mode, channel.network, channel.repeater.callsign,
                    f"{channel.repeater.rx_frequency:.5f} / {channel.repeater.tx_frequency:.5f} MHz",
                    channel.repeater.location_estimated,
                )
                for channel in self.codeplug.channels
                if channel.repeater.latitude is not None and channel.repeater.longitude is not None
            ]
            used_repeater_ids = {id(channel.repeater) for channel in self.codeplug.channels}
            seen_unused_ids: set[int] = set()
            unused_repeaters = []
            for repeater in all_repeaters:
                if (
                    id(repeater) in used_repeater_ids
                    or id(repeater) in seen_unused_ids
                    or repeater.latitude is None
                    or repeater.longitude is None
                ):
                    continue
                seen_unused_ids.add(id(repeater))
                unused_repeaters.append((repeater.callsign, repeater.latitude, repeater.longitude))
            missing_geo_names = sorted(
                channel.name
                for channel in self.codeplug.channels
                if channel.repeater.latitude is None or channel.repeater.longitude is None
            )
            geo_zone_channel_names = [
                channel.name
                for zone in self.codeplug.zones
                if zone.name.startswith(codeplug_module.GEO_ZONE_NAME_MARKER)
                for channel in zone.channels
            ]
            alphabetical_zone_names = sorted(
                zone.name
                for zone in self.codeplug.zones
                if zone.name.startswith(codeplug_module.COUNTRY_ZONE_NAME_MARKER)
            )
            # codeplug.zone_filters["geo_zones"] was resolved in place by
            # build_codeplug_channels() (place names -> [lat, lon] pairs, see cpgen.py's
            # _resolve_geo_zones()) - the effective geo-zones for THIS codeplug specifically
            # (its own override if it has one, otherwise the global ones, already merged by
            # config.CpgenConfig.codeplugs() before this worker ever ran), ready to draw
            # straight onto the map without geocoding a second time.
            zones = _geo_zones_to_map_payload(self.codeplug.zone_filters.get("geo_zones") or [])
            zones = _apply_geo_zone_adjustments_to_payload(zones, self.codeplug.geo_zone_adjustments)
            for zone in zones:
                zone["is_scan_list"] = self.codeplug.geo_zone_scan_lists.get(zone["name"], False)
            # Roaming zones have no configured shape of their own (unlike a geo-zone) to
            # draw - _roaming_zones_to_map_payload() builds one from each zone's own member
            # repeaters instead (see codeplug.Codeplug.roaming_zone_points). Appended to the
            # same flat `zones` list _build_map_html() already consumes, so the existing
            # per-zone multi-select list (zone_select_list) picks them up automatically too,
            # with no new signal/UI plumbing needed.
            zones += _roaming_zones_to_map_payload(self.codeplug.roaming_zone_points)
            # Unlike roaming zones just above, an OV/Distrikt Voronoi zone DOES have a real
            # shape of its own - its own Voronoi cell polygon (codeplug.dok_voronoi_zone_cells/
            # dok_distrikt_zone_cells) - so _dok_voronoi_zones_to_map_payload() passes that
            # through directly rather than computing a hull from member points. Appended to
            # the same flat `zones` list for the same reason as roaming zones: the existing
            # per-zone multi-select (zone_select_list) and channel-filter machinery pick
            # these up automatically.
            zones += _dok_voronoi_zones_to_map_payload(
                self.codeplug.dok_voronoi_zone_points, self.codeplug.dok_voronoi_zone_cells,
                self.codeplug.dok_voronoi_zone_label_points,
            )
            zones += _dok_voronoi_zones_to_map_payload(
                self.codeplug.dok_distrikt_zone_points, self.codeplug.dok_distrikt_zone_cells,
                self.codeplug.dok_distrikt_zone_label_points,
                flag="is_dok_distrikt", color_prefix="dok_distrikt", note="Distrikt-Voronoi-Zone",
            )
            # GPS-Roaming zones (AnyTone's own "GPS Ranging" feature) drawn as their own
            # exact geofence circle, regardless of whether the originating zone was a
            # geo-zone, an OV-Voronoi zone, or a Distrikt zone - see
            # codeplug._gps_roaming_zones_to_map_payload()'s own docstring.
            zones += _gps_roaming_zones_to_map_payload(self.codeplug.gps_roaming_zones)

            # Same resolution sequence cpgen.main()'s own per-codeplug loop runs, just for
            # this one codeplug and without writing any files - needed for _codeplug_stats()'s
            # own contact/talkgroup count, which build_codeplug_channels() alone never
            # populates (see its own docstring).
            radioid_client = radioid.Radioid(self.cpgen_config.radioid_config())
            self.codeplug.available_dmr_ids = cpgen_module._resolve_own_dmr_ids(radioid_client, self.codeplug.callsign)
            self.codeplug.resolved_contacts = cpgen_module._resolve_contacts(
                self.codeplug.contacts, radioid_client, self.label
            )
            # SWL/no-DMR-ID handling (see cpgen._apply_dmr_id_policy()'s own docstring) -
            # mutates self.codeplug.channels' own listen_only flags in place, same as
            # cpgen.main() does, so the live preview (map, status bar) reflects it too.
            cpgen_module._apply_dmr_id_policy(self.codeplug, self.label)
            brandmeister_client = brandmeister.Brandmeister(self.cpgen_config.brandmeister_config())
            talkgroup_catalog = brandmeister_client.get_talkgroups()
            # Same call cpgen.main()'s own per-codeplug loop makes (see
            # cpgen._build_cluster_roaming_zones()'s own docstring) - needed here too so the
            # live preview (map, status bar, device-limit warnings) already reflects any
            # selected BrandMeister roaming cluster, not just what a real file-writing run
            # would add.
            cluster_roaming_zones = cpgen_module._build_cluster_roaming_zones(
                self.codeplug, self.model, brandmeister_client, self.label
            )
            self.codeplug.add_cluster_roaming_zones(cluster_roaming_zones, self.model)
            static_talkgroup_sources, repeater_device_names = cpgen_module._collect_geo_zone_static_talkgroups(
                self.codeplug.zones, brandmeister_client, self.label
            )
            heard_contacts = cpgen_module._collect_geo_zone_heard_contacts(
                self.codeplug.zones, brandmeister_client, radioid_client, self.label
            )
            existing_contact_ids = {dmr_id for _name, dmr_id in self.codeplug.resolved_contacts}
            self.codeplug.resolved_contacts.extend(
                contact for contact in heard_contacts if contact[1] not in existing_contact_ids
            )
            self.codeplug.resolved_contacts.sort(key=lambda contact: (contact[0].casefold(), contact[1]))
            # A catalog-less static TG that's actually a known repeater's own device ID
            # (repeater_device_names) skips the radioid.net user-ID lookup entirely - both
            # a wasted network call and a worse name than the repeater's own real callsign.
            radioid_talkgroup_names = cpgen_module._radioid_talkgroup_names(
                set(static_talkgroup_sources) - set(repeater_device_names), talkgroup_catalog, radioid_client
            )
            pinned_talkgroups = list(self.codeplug.talkgroups) + [8, 9] + sorted(static_talkgroup_sources)
            max_contacts = getattr(self.model, "max_contacts", None)
            max_talkgroups = (
                None if max_contacts is None else max(0, max_contacts - len(self.codeplug.resolved_contacts))
            )
            self.codeplug.resolved_talkgroups = cpgen_module._resolve_talkgroups(
                pinned_talkgroups,
                talkgroup_catalog,
                self.label,
                max_talkgroups,
                numeric_fallback_sources=static_talkgroup_sources,
                fallback_names={**radioid_talkgroup_names, **repeater_device_names},
            )
            stats = _codeplug_stats(self.codeplug, self.model)

            # {raw geo_zones entry name -> channel count actually generated for it, for
            # THIS codeplug's own device} - matched by re-deriving the exact sanitized zone
            # name generate_zones() itself would have built for that entry (see
            # codeplug._build_geo_zones()) rather than string-prefix-stripping
            # codeplug.zones' own names back, which sanitize_channel_name()'s own character-
            # filtering/length-truncation could make lossy. Includes SCAN_LIST_NAME_MARKER
            # when self.codeplug.geo_zone_scan_lists says this entry became a scan list -
            # otherwise the lookup would silently miss it (its real zone.name starts with
            # "$+", not just "+") and report 0 channels for an entry that's actually there.
            geo_zone_counts: dict[str, int] = {}
            zones_by_name = {zone.name: zone for zone in self.codeplug.zones}
            for raw_entry in self.codeplug.zone_filters.get("geo_zones") or []:
                raw_name = str(raw_entry.get("name", ""))
                marker = (
                    SCAN_LIST_NAME_MARKER if self.codeplug.geo_zone_scan_lists.get(raw_name) else ""
                ) + GEO_ZONE_NAME_MARKER
                expected_name = sanitize_channel_name(
                    marker + raw_name, self.model.channel_name_allowed_chars, self.model.channel_name_max_length,
                )
                matched_zone = zones_by_name.get(expected_name)
                geo_zone_counts[raw_name] = len(matched_zone.channels) if matched_zone is not None else 0

            self.finished_build.emit(
                result, zones, geo_zone_channel_names, missing_geo_names, stats, geo_zone_counts, unused_repeaters,
                alphabetical_zone_names, self.codeplug.geo_zone_channels,
            )
        except radiohorizon_zones.ZoneCheckCancelled:
            # An intentional stop (see cancel()'s own docstring), not a failure - no
            # finished_build/failed signal at all, exactly as if this worker had simply
            # never been started; _start_worker() already discards a superseded worker's
            # own result regardless, this just stops the wasted work sooner.
            pass
        except Exception:  # noqa: BLE001 - surfaced to the user, not swallowed
            # Full traceback, not just str(exc) - an unexpected exception here (as opposed
            # to the "expected", already-logged CodeplugError case above) usually needs the
            # traceback to actually diagnose, and log_buffer may not have anything useful in
            # it at all if the failure happened before any print()/warn() call.
            self.failed.emit(f"{log_buffer.getvalue()}\n{traceback.format_exc()}".strip())
        finally:
            sys.stdout, sys.stderr = original_stdout, original_stderr


class _ChannelCalculationLogDialog(QDialog):
    """Live scrollable/copyable log view for one CodeplugChannelsWorker run, replacing a
    bare indeterminate QProgressDialog spinner - explicitly requested, same reasoning as
    GenerationDialog's own text view: a network-bound, potentially slow (terrain modeling
    for GEO/OV/Distrikt zone external-coverage repeaters) background computation should show
    what it's actually doing, not just "please wait".

    Shown non-modally via show() (Qt.WindowModality.WindowModal, not exec()) - unlike GenerationDialog,
    CodeplugChannelsMapPanel._start_worker() must keep running while this is up, since it
    may need to close THIS dialog itself if a newer build supersedes the one it belongs to
    (see that method's own docstring on "an outdated/superseded worker's own dialog still
    needs to disappear") - an exec()'d modal dialog would block that caller entirely."""

    def __init__(self, title: str, worker: "CodeplugChannelsWorker", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(760, 480)
        self._worker = worker
        self._finished = False
        layout = QVBoxLayout(self)
        self.zone_bars = ZoneProgressWidget()
        layout.addWidget(self.zone_bars)
        worker.zone_progress.connect(self.zone_bars.on_event)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.text_edit)
        self.close_btn = QPushButton(tr("Schließen"))
        self.close_btn.setEnabled(False)
        self.close_btn.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(self.close_btn)
        layout.addLayout(bottom)

    def append_text(self, text: str) -> None:
        # Same detached-cursor pattern as GenerationDialog._append_text() - preserves an
        # active text selection instead of collapsing it on every incoming chunk.
        insert_cursor = QTextCursor(self.text_edit.document())
        insert_cursor.movePosition(QTextCursor.MoveOperation.End)
        insert_cursor.insertText(text)
        if not self.text_edit.textCursor().hasSelection():
            self.text_edit.setTextCursor(insert_cursor)
            self.text_edit.ensureCursorVisible()

    def mark_finished(self, message: str) -> None:
        self._finished = True
        self.zone_bars.finish(message)
        self.append_text(f"\n--- {message} ---\n")
        self.close_btn.setEnabled(True)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        # The window's own close button/Escape/Alt+F4 all funnel through this too (QDialog's
        # default closeEvent() calls reject()) - not just the disabled-until-finished
        # "Schließen" button above. Closing while the build is still running must both
        # cancel() the worker (see its own docstring - stops it between/within zones instead
        # of letting it run to completion in the background for nothing) and kill any Rust
        # prewarm subprocess it started right now (see kill_rust_processes_for_thread()'s
        # own docstring on why an orphaned one left running even briefly is worth killing
        # explicitly rather than just waiting for cancel() to be noticed) - the underlying
        # CodeplugChannelsWorker Python thread itself is still never hard-killed (see
        # _start_worker()'s own docstring on the segfault that caused).
        if not self._finished:
            self._worker.cancel()
            if self._worker.thread_ident is not None:
                import radiohorizon_precompute
                radiohorizon_precompute.kill_rust_processes_for_thread(self._worker.thread_ident)
        super().closeEvent(event)


def _zone_kind(zone: dict[str, Any]) -> str:
    """Which of CodeplugChannelsMapPanel._refresh_zone_select_list()'s own five headings
    `zone` belongs to ("roaming"/"gpsroaming"/"ov"/"distrikt"/"geo") - used, together with a
    zone's own "name", as the STABLE IDENTITY of one zone_select_list row (see that method
    and _selected_zone_keys()). Name alone is not enough: a Distrikt zone and the roaming
    zone _build_roaming() derives from it (see codeplug._build_dok_distrikt_zones()'s own
    roaming_zone=True) share the EXACT SAME name whenever no country-split happened, which
    is the normal case for a domestic German Distrikt - matching by name alone would then
    make checking/unchecking either one's own row also affect the other, since both are
    just "this name is selected" as far as a plain name-keyed set can tell. Checked in this
    order since "is_roaming"/"is_gps_roaming"/"is_dok_voronoi"/"is_dok_distrikt" are mutually
    exclusive flags on the payload shapes this file builds - see
    _roaming_zones_to_map_payload()/codeplug._gps_roaming_zones_to_map_payload()/
    _dok_voronoi_zones_to_map_payload()."""
    if zone.get("is_roaming"):
        return "roaming"
    if zone.get("is_gps_roaming"):
        return "gpsroaming"
    if zone.get("is_dok_voronoi"):
        return "ov"
    if zone.get("is_dok_distrikt"):
        return "distrikt"
    return "geo"


class _ErrorLogDialog(QDialog):
    """Scrollable, copyable plain-text view of a failure's own captured log/traceback -
    explicitly requested instead of a plain QMessageBox, whose text field is far harder to
    select/scroll in full for anything longer than a couple of lines (e.g. a full
    traceback, or several warnings.warn() lines preceding the actual error) - see
    CodeplugChannelsMapPanel._on_failed()."""

    def __init__(self, title: str, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(700, 450)
        text_edit = QPlainTextEdit()
        text_edit.setReadOnly(True)
        text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        text_edit.setPlainText(text)
        text_edit.setFont(QFont("Consolas", text_edit.font().pointSize()))
        close_btn = QPushButton(tr("Schließen"))
        close_btn.clicked.connect(self.accept)
        close_btn.setDefault(True)
        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(close_btn)
        layout = QVBoxLayout(self)
        layout.addWidget(text_edit)
        layout.addLayout(button_row)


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
    until CodeplugsEditor actually adds the tab. Starts genuinely empty - no zone list
    entries, no shapes drawn, both channel-filter tiers unchecked - until "Kanäle berechnen"
    has actually run at least once for this codeplug (see _channels_ever_built); its own
    button is bold until then, explicitly requested so a never-computed map doesn't look
    like a complete (if empty) result, and to draw the eye to the one action needed."""

    # Shared vocabulary for both "Kanäle anzeigen" (which markers are drawn at all) and
    # "Kanalnamen anzeigen" (which of the drawn ones also get a text label) -
    # MultiSelectFilterButton checkboxes, not a single-choice dropdown, so any combination
    # can be shown/labeled at once (e.g. Geo-Zone + OV channels, without Roaming-Zone or
    # the rest of the codeplug). FILTER_ALL additionally draws every found repeater that did
    # NOT end up in the codeplug at all (gray dots, see _render_map()'s own
    # background_repeaters) - a plain union of the other four tiers could never produce that
    # on its own, since none of them ever include a non-codeplug repeater.
    FILTER_GEO_ZONE = "Geo-Zone"
    FILTER_ROAMING_ZONE = "Roaming-Zone"
    FILTER_OV = "DOK"
    FILTER_CODEPLUG = "Codeplug"
    FILTER_ALL = "Alle"
    FILTER_OPTIONS = [FILTER_GEO_ZONE, FILTER_ROAMING_ZONE, FILTER_OV, FILTER_CODEPLUG, FILTER_ALL]

    # Emitted at the end of every successful build (own button or "in separatem Fenster"
    # popup) - lets an external listener (CodeplugViewerDialog's own "Kanäle" tab) know
    # full_channels() has fresh data, without needing its own duplicate live computation.
    built = Signal()
    # Emitted at the end of _on_failed() - lets CodeplugsEditor's own initial-build queue
    # (see its own docstring) know this codeplug's turn is over (successfully or not) and
    # move on to the next queued one, the same way `built` already does for a success.
    failed = Signal(str)

    def __init__(self, show_open_window_button: bool = True, show_build_button: bool = True, parent=None):
        super().__init__(parent)
        self.edit_zone: Callable[[str], None] | None = None
        self._config_provider = None
        self._match_provider = None
        self._stats_callback = None
        self._channels: list[tuple[str, float, float, str, str | None, str, str]] = []
        self._geo_zone_channel_names: set[str] = set()
        self._missing_geo_names: list[str] = []
        self._zones: list[dict[str, Any]] = []
        # True once a real "Kanäle berechnen" build has actually completed for this
        # codeplug at least once (_on_built()/seed() set it) - explicitly requested: a map
        # that has never computed real channels starts with a visibly empty zone list and a
        # bold "Kanäle berechnen" button (see build_btn below) instead of any pre-populated
        # preview that could look like a complete result. An earlier revision auto-populated
        # the zone list from a fast, geo-zone-only-shapes preview as soon as this panel was
        # first shown (GeoZoneShapesWorker, since removed) - superseded by this explicit
        # request for a genuinely blank first-time state.
        self._channels_ever_built = False
        # The exact GeneratedChannel objects (full Repeater detail - frequency, city,
        # country, color code, coordinates, ...) from the codeplug the most recent build
        # actually produced - see full_channels()/built. Unlike self._channels (already
        # reduced to map-marker tuples), this keeps everything, for
        # CodeplugViewerDialog's own "Kanäle" tab.
        self._full_channels: list = []
        # {raw geo_zones entry name -> channel count} for this codeplug's own device - see
        # geo_zone_counts()/_on_built()'s own docstring.
        self._geo_zone_counts: dict[str, int] = {}
        self._alphabetical_zone_names: list[str] = []
        # [(callsign, lat, lon), ...] fetched repeaters that did NOT end up as a channel in
        # this codeplug - only drawn (as gray dots) when "Kanäle anzeigen" has FILTER_ALL
        # checked - see _on_built()/_visible_channels()/_render_map().
        self._unused_repeaters: list[tuple[str, float, float]] = []
        # {geo-zone piece name -> its own channel names} (codeplug.geo_zone_channels, see
        # its own docstring) - which channels count as "in geo-zones" for FILTER_GEO_ZONE
        # depends on which zones are actually selected in self.zone_select_list, not just
        # "any geo-zone at all" - see _channels_for_tiers().
        self._geo_zone_channel_map: dict[str, list[str]] = {}
        self._worker: CodeplugChannelsWorker | None = None
        self._window: QDialog | None = None
        # The live log dialog for whichever CodeplugChannelsWorker is currently running -
        # see _start_worker()'s own docstring. None whenever no build is in flight, or once
        # a finished one has been handed off to the user to close themselves.
        self._progress_dialog: "_ChannelCalculationLogDialog | None" = None
        # Bumped by every _start_worker() call - a finished/failed worker's own result is
        # only applied if it's still tagged with the CURRENT generation by the time it
        # reports back (see _on_built_if_current()/_on_failed_if_current()); an older,
        # superseded one is simply left running and its eventual result discarded.
        self._generation = 0
        # See showEvent()'s own docstring - re-armed (set False) at the top of every
        # _render_map() so a setHtml() that happened while this panel was hidden always gets
        # one corrective repaint the next time it's actually shown, regardless of which
        # caller (seed(), a live build, provider_combo's own tile-provider switch, ...)
        # triggered that render.
        self._shown_since_last_render = False

        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Karte:")))
        self.provider_combo = NoWheelComboBox()
        self.provider_combo.addItems(list(TILE_PROVIDERS))
        self.provider_combo.currentTextChanged.connect(self._render_map)
        top.addWidget(self.provider_combo)
        self.build_btn = QPushButton(tr("🛰️ Kanäle berechnen"))
        self.build_btn.setToolTip(tr(
            "Berechnet live, welche Kanäle mit den aktuellen Filtern (Länder/Bänder/Modi/"
            "Netzwerke, Geräte-Kapazitätsgrenzen, wirksame Geo-Zonen) tatsächlich generiert "
            "würden - danach über die Auswahl rechts daneben anzeigbar."
        ))
        # Bold until the first successful build (_on_built()/seed() revert it) - draws the
        # eye to the one action needed on a map that has never actually computed anything
        # yet, explicitly requested alongside starting with a genuinely empty zone list (see
        # _channels_ever_built).
        self._set_build_btn_bold(True)
        self.build_btn.clicked.connect(self._build)
        # Hidden for CodeplugViewerDialog's own "Karte" tab (show_build_button=False,
        # see its own construction site) - a live recompute makes no sense there: the
        # codeplug being viewed is already a finished, on-disk artifact (seeded straight
        # from cpgen.py's own view-snapshot.json - see seed()), and a live rebuild could
        # even disagree with it if the global config changed since that run. Still
        # constructed either way (not conditionally skipped) so every other reference to
        # self.build_btn elsewhere in this class keeps working unchanged.
        self.build_btn.setVisible(show_build_button)
        top.addWidget(self.build_btn)
        top.addWidget(QLabel(tr("Kanäle anzeigen:")))
        self.channel_filter_button = MultiSelectFilterButton(
            [(key, tr(key)) for key in self.FILTER_OPTIONS]
        )
        self.channel_filter_button.setToolTip(tr(
            "Mehrfachauswahl. \"Geo-Zone\": Kanäle, deren Relais in einer ausgewählten "
            "Geo-Zone landen. \"Roaming-Zone\"/\"DOK\" (nur verfügbar, wenn diese Karte "
            "mindestens eine solche Zone zeigt): dasselbe für eine ausgewählte Roaming-Zone "
            "bzw. die Voronoi-Zone eines Ortsverbands. \"Codeplug\": jeder generierte Kanal, "
            "auch weit außerhalb jeder Zone (z.B. andere Länder). \"Alle\": zusätzlich jedes "
            "gefundene Relais, das NICHT im Codeplug gelandet ist (falscher Modus/Band/"
            "Netzwerk, oder wegen Geräte-Kapazität verworfen), als graue Punkte zur "
            "Orientierung. Nichts ausgewählt: nur die Zonen-Umrisse, keine Kanäle. "
            "Verändert nur die Anzeige, kein erneutes Berechnen nötig."
        ))
        self.channel_filter_button.changed.connect(self._render_map)
        top.addWidget(self.channel_filter_button)
        top.addWidget(QLabel(tr("Kanalnamen anzeigen:")))
        self.show_labels_button = MultiSelectFilterButton(
            [(key, tr(key)) for key in self.FILTER_OPTIONS]
        )
        self.show_labels_button.setToolTip(tr(
            "Mehrfachauswahl, unabhängig von \"Kanäle anzeigen\" links daneben - z.B. um bei "
            "\"Alle\" angezeigten Kanälen nur die in Geo-Zonen auch zu beschriften. Graue "
            "(nicht-Codeplug-)Relais werden nie beschriftet, unabhängig von dieser Auswahl."
        ))
        self.show_labels_button.changed.connect(self._render_map_preserving_view)
        top.addWidget(self.show_labels_button)
        if show_open_window_button:
            open_window_btn = QPushButton(tr("🗺️ In separatem Fenster öffnen"))
            open_window_btn.setToolTip(tr(
                "Öffnet dieselbe Karte größer in einem eigenen Fenster - unabhängig davon, "
                "ob eine eigene Zonen-Überschreibung für dieses Codeplug aktiv ist."
            ))
            open_window_btn.clicked.connect(self._open_in_window)
            top.addWidget(open_window_btn)
        # Explicit zoom buttons - explicitly requested, for both this panel's own embedded
        # use (the codeplug editor's own zone map) and the "in separatem Fenster" popup /
        # CodeplugViewerDialog's "Karte" tab, all the same CodeplugChannelsMapPanel instance
        # under the hood, so adding these here once covers every place this map shows up.
        zoom_source_zone_btn = QPushButton(tr("🔍 Ausgangszone"))
        zoom_source_zone_btn.setToolTip(tr(
            "Zoomt auf die geografische Ausdehnung der Ausgangszone(n) (Geo-/OV-/Distrikt-"
            "Zone) - ohne eine daraus abgeleitete Roaming-/GPS-Roaming-Zone, deren eigener "
            "Umriss nicht die Zone selbst, sondern die Abdeckung ihrer Mitglieds-Relais zeigt."
        ))
        zoom_source_zone_btn.clicked.connect(lambda: self._zoom_map("fitSourceZones();"))
        top.addWidget(zoom_source_zone_btn)
        zoom_all_repeaters_btn = QPushButton(tr("🔍 Alle Relais"))
        zoom_all_repeaters_btn.setToolTip(tr("Zoomt auf alle aktuell auf der Karte gezeigten Relais."))
        zoom_all_repeaters_btn.clicked.connect(lambda: self._zoom_map("fitAllRepeaters();"))
        top.addWidget(zoom_all_repeaters_btn)
        zoom_channel_repeaters_btn = QPushButton(tr("🔍 Kanäle im Codeplug"))
        zoom_channel_repeaters_btn.setToolTip(tr(
            "Zoomt nur auf die Relais, die tatsächlich als Kanal im Codeplug gelandet sind - "
            "anders als \"Alle Relais\" nie auf die grau gezeigten, nicht übernommenen Relais."
        ))
        zoom_channel_repeaters_btn.clicked.connect(lambda: self._zoom_map("fitChannelRepeaters();"))
        top.addWidget(zoom_channel_repeaters_btn)
        top.addStretch(1)

        # Left of the map: one checkable entry per drawn zone, grouped by GEO-/Roaming-/
        # OV-Zonen (see _refresh_zone_select_list(), populated from self._zones - so this
        # also lists a split zone's own individual pieces, e.g. "ROUTE 1"/"ROUTE 2", not
        # just the original entry) - unchecking one hides its shape on the map and (when
        # "Kanäle anzeigen" has the matching tier checked) its own channels too, see
        # _render_map()/_channels_for_tiers(). Starts empty; only ever populated once a
        # build/shapes fetch has actually produced some zones.
        zone_select_box = QWidget()
        zone_select_layout = QVBoxLayout(zone_select_box)
        zone_select_layout.setContentsMargins(0, 0, 0, 0)
        zone_select_layout.addWidget(QLabel(tr("Zonen:")))
        self.zone_select_list = QListWidget()
        self.zone_select_list.itemChanged.connect(self._render_map)
        zone_select_layout.addWidget(self.zone_select_list)
        zone_select_buttons = QHBoxLayout()
        zone_select_all_btn = QPushButton(tr("Alle an"))
        zone_select_all_btn.clicked.connect(lambda: self._set_all_zones_selected(True))
        zone_select_none_btn = QPushButton(tr("Alle aus"))
        zone_select_none_btn.clicked.connect(lambda: self._set_all_zones_selected(False))
        zone_select_buttons.addWidget(zone_select_all_btn)
        zone_select_buttons.addWidget(zone_select_none_btn)
        zone_select_layout.addLayout(zone_select_buttons)
        zone_select_box.setMaximumWidth(220)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(zone_select_box)
        if QWebEngineView is not None:
            self.map_view = None
            self._map_host = _LazyWebEngineHost(self._create_map_view)
            self._map_host.setMinimumHeight(350)
            splitter.addWidget(self._map_host)
        else:
            self.map_view = None
            splitter.addWidget(_wrapped_label(tr(
                "Kartenvorschau nicht verfügbar - PySide6-Addons (QtWebEngineWidgets) ist "
                "nicht installiert."
            )))
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter)

    def _create_map_view(self) -> QWidget:
        assert QWebEngineView is not None
        view = QWebEngineView()
        view.titleChanged.connect(self._edit_zone_from_map)
        self.map_view = view
        self._render_map()
        return view

    def _edit_zone_from_map(self, title: str) -> None:
        if self.edit_zone is not None:
            _dispatch_zone_edit(title, self.edit_zone)

    def configure(self, config_provider, match_provider, stats_callback=None) -> None:
        """`config_provider` returns the full config dict to resolve against; `match_provider`
        returns the int index or "<callsign>-<device_id>" name to look up within it (see
        _resolve_codeplug_for_map()) - both callables rather than fixed values, since a tab's
        own index can shift as codeplugs are added/removed and must be re-read on every click.
        `stats_callback` (optional), if given, is called with the _codeplug_stats() dict every
        time a build actually completes - lets a build here (whether from this panel's own
        "Kanäle berechnen" button or the "in separatem Fenster" popup's) also feed
        MainWindow's own top status bar, without this panel needing to know that bar exists."""
        self._config_provider = config_provider
        self._match_provider = match_provider
        self._stats_callback = stats_callback

    def _set_build_btn_bold(self, bold: bool) -> None:
        font = self.build_btn.font()
        font.setBold(bold)
        self.build_btn.setFont(font)

    def _build(self) -> None:
        if self._config_provider is None or self._match_provider is None:
            return
        try:
            cpgen_config, model, codeplug, label = _resolve_codeplug_for_map(
                self._config_provider(), self._match_provider()
            )
        except ValueError as exc:
            QMessageBox.warning(self, tr("Kanäle können nicht berechnet werden"), str(exc))
            return
        self._start_worker(cpgen_config, model, codeplug, label)

    def _start_worker(self, cpgen_config, model, codeplug, label: str) -> None:
        """Starts a fresh CodeplugChannelsWorker, tagged with the generation it belongs to
        (see the class docstring's own note on _generation/_on_built_if_current() - NOT a
        QThread.terminate() of whatever was already running: killing a thread genuinely
        mid-network-I/O turned out to corrupt process-wide state shared with completely
        unrelated background threads, reproduced as a real, hard-to-diagnose segfault while
        testing this exact "cancel and restart" behavior. Instead, an older, now-superseded
        worker is told to cancel() itself (see that method's own docstring) - it keeps
        running until it next checks that flag, deep inside
        radiohorizon_zones.select_repeaters_for_zone(), rather than being stopped
        instantly, but it DOES stop there rather than continuing through its own remaining
        zones. Its eventual (now-cancelled) result is silently discarded regardless.

        Also shows a live log view (_ChannelCalculationLogDialog, explicitly requested in
        place of a bare indeterminate "please wait" spinner - same reasoning as
        GenerationDialog's own text view) for the duration of THIS worker specifically. On
        success it stays open (marked "Fertig", closed manually - the whole point of a log
        is letting the user actually read it) and is untracked from self._progress_dialog
        right away; on failure it's closed immediately since _on_failed() already pops up
        _ErrorLogDialog with the full text. Any still-open dialog from an EARLIER, now-
        superseded worker is closed immediately here instead, rather than stacking a second
        one on top of it.

        A superseded worker's own Rust prewarm subprocess (if one happened to be running
        right now) is explicitly killed here too, via kill_rust_processes_for_thread() -
        cancel() alone would only stop it the next time it polls its own cancel_event (see
        _run_rust_binary_streaming()'s own docstring on that cadence), and a lingering Rust
        subprocess left running even briefly isn't just wasted work: it can still be
        mid-write to the very same on-disk path-loss cache files THIS new worker's own
        prewarm is about to write to. Both writers now take a cross-process lock around
        that (see _cross_process_file_lock()'s own docstring), so an overlap like that no
        longer loses data either way - killing it here is belt-and-suspenders on top of
        that, not the only thing preventing corruption anymore."""
        if self._progress_dialog is not None:
            self._progress_dialog.close()
        if self._worker is not None:
            self._worker.cancel()
            if self._worker.thread_ident is not None:
                import radiohorizon_precompute
                radiohorizon_precompute.kill_rust_processes_for_thread(self._worker.thread_ident)
        self._generation += 1
        generation = self._generation
        self.build_btn.setEnabled(False)
        self.build_btn.setText(tr("Berechne…"))
        self._worker = CodeplugChannelsWorker(cpgen_config, model, codeplug, label, self)
        self._worker.finished_build.connect(
            lambda *args, gen=generation: self._on_built_if_current(gen, *args)
        )
        self._worker.failed.connect(lambda message, gen=generation: self._on_failed_if_current(gen, message))
        log_dialog = _ChannelCalculationLogDialog(
            tr("Kanäle berechnen - {label}").format(label=label), self._worker, self
        )
        log_dialog.show()
        self._progress_dialog = log_dialog
        self._worker.progress.connect(log_dialog.append_text)
        self._worker.finished_build.connect(lambda *_args, dlg=log_dialog: self._finish_log_dialog(dlg))
        self._worker.failed.connect(lambda _message, dlg=log_dialog: self._close_progress_dialog(dlg))
        self._worker.start()

    def _finish_log_dialog(self, dialog: "_ChannelCalculationLogDialog") -> None:
        dialog.mark_finished(tr("Fertig"))
        # Untracked (not closed) - a finished log stays open for the user to actually read,
        # unlike the old spinner's auto-close; a LATER build's own _start_worker() must not
        # try to re-close this one just because it's still sitting open and unread.
        if self._progress_dialog is dialog:
            self._progress_dialog = None

    def _close_progress_dialog(self, dialog: QDialog) -> None:
        dialog.close()
        if self._progress_dialog is dialog:
            self._progress_dialog = None

    def _on_built_if_current(self, generation: int, *args) -> None:
        """Applies a finished build's own result only if `generation` is still the current
        one - i.e. no newer change superseded it while it was running (see
        _start_worker()'s own docstring) - otherwise silently discards it; an outdated
        result overwriting a newer one moments after it was itself already shown would be
        strictly worse than just staying stale a little longer until the CURRENT build
        finishes."""
        if generation == self._generation:
            self._on_built(*args)

    def _on_failed_if_current(self, generation: int, message: str) -> None:
        if generation == self._generation:
            self._on_failed(message)

    def _on_built(
        self, channels: list, zones: list, geo_zone_channel_names: list, missing_geo_names: list, stats: dict,
        geo_zone_counts: dict, unused_repeaters: list, alphabetical_zone_names: list, geo_zone_channel_map: dict,
    ) -> None:
        self._channels = channels
        self._geo_zone_channel_names = set(geo_zone_channel_names)
        self._missing_geo_names = missing_geo_names
        self._zones = zones
        self._geo_zone_counts = geo_zone_counts
        self._unused_repeaters = unused_repeaters
        self._alphabetical_zone_names = alphabetical_zone_names
        self._geo_zone_channel_map = geo_zone_channel_map
        self._channels_ever_built = True
        self._refresh_zone_select_list()
        self._update_filter_availability()
        self.build_btn.setEnabled(True)
        self.build_btn.setText(tr("🛰️ Kanäle berechnen ({count} gefunden)").format(count=len(channels)))
        self._set_build_btn_bold(False)
        if not self.channel_filter_button.selected():
            # set_selected() is silent (no `changed` signal) by design - seeding a selection
            # programmatically should never look like a user's own click - so this render
            # has to be triggered explicitly here instead of relying on that signal.
            # FILTER_OV only added when genuinely available (same "has_dok" check
            # _update_filter_availability() itself uses, called just above) - set_selected()
            # doesn't consult the enabled/disabled state at all, so blindly including it
            # regardless would leave it checked while also greyed out.
            default_selection = {self.FILTER_GEO_ZONE}
            if any(zone.get("is_dok_voronoi") or zone.get("is_dok_distrikt") for zone in self._zones):
                default_selection.add(self.FILTER_OV)
            self.channel_filter_button.set_selected(default_selection)
        self._render_map()
        self._full_channels = list(self._worker.codeplug.channels) if self._worker is not None else []
        if self._stats_callback is not None:
            self._stats_callback(stats)
        self.built.emit()

    def full_channels(self) -> list:
        """The exact GeneratedChannel objects from the most recent successful build - see
        the class docstring/self._full_channels. Empty until "🛰️ Kanäle berechnen" has
        actually run at least once."""
        return self._full_channels

    def geo_zone_counts(self) -> dict[str, int]:
        """{raw geo_zones entry name -> channel count} for this codeplug's own device, from
        the most recent successful build - see CodeplugChannelsWorker.run()'s own docstring.
        Empty until "🛰️ Kanäle berechnen" has actually run at least once. Powers the per-
        codeplug zones override's own GeoZonesEditor "Kanäle" column (wired in
        CodeplugWidget.__init__ via configure_channel_counts()/the `built` signal)."""
        return self._geo_zone_counts

    def _on_failed(self, message: str) -> None:
        self.build_btn.setEnabled(True)
        self.build_btn.setText(tr("🛰️ Kanäle berechnen"))
        _ErrorLogDialog(tr("Fehler bei der Kanal-Berechnung"), message, self).exec()
        self.failed.emit(message)

    def _zone_coords_for(self, flag: str) -> set[tuple[float, float]]:
        """(lat, lon) of every repeater behind any currently-selected shape in self._zones
        carrying `flag` (e.g. "is_roaming"/"is_dok_voronoi" - see
        config_gui._roaming_zones_to_map_payload()/_dok_voronoi_zones_to_map_payload(), whose
        own "points" ARE their member repeaters' coordinates, not configured geo-zone
        points). Used both by _channels_for_tiers() (matching a channel by its repeater's
        own coordinates - there's no name-based geo_zone_channel_map equivalent for either
        of these, see DECISIONS.md) and by _render_map()'s own per-repeater roaming
        highlight. Follows the per-zone multi-select same as a geo-zone would - unchecking
        one of these zones' own shape also excludes its repeaters here. Matches by
        `(name, _zone_kind(zone))`, not name alone, since a Distrikt zone and its own
        derived roaming zone can share one name (see _refresh_zone_select_list()) -
        `zone.get(flag)` alone already narrows to one kind, but the row lookup itself must
        still use the same composite key _selected_zone_keys() actually stores."""
        selected_keys = self._selected_zone_keys()
        return {
            tuple(point)
            for zone in self._zones
            if zone.get(flag) and (str(zone.get("name", "")), _zone_kind(zone)) in selected_keys
            for point in zone.get("points") or []
        }

    def _roaming_zone_coords(self) -> set[tuple[float, float]]:
        return self._zone_coords_for("is_roaming")

    def _ov_voronoi_zone_coords(self) -> set[tuple[float, float]]:
        """Coordinates behind a selected per-OV OR per-Distrikt Voronoi zone shape - both
        fold into the same FILTER_OV channel-filter tier (see _channels_for_tiers()) rather
        than getting a separate tier of their own, keeping the map's channel-filter UI
        unchanged while still making Distrikt-zone channels visible/filterable."""
        return self._zone_coords_for("is_dok_voronoi") | self._zone_coords_for("is_dok_distrikt")

    def _channels_for_tiers(self, tiers: set[str]) -> list[tuple[str, float, float, str, str | None, str, str]]:
        """Every codeplug channel belonging to ANY of `tiers` (see the FILTER_* class
        docstring) - a plain union, since these are independent checkboxes, not a single
        choice - shared by _visible_channels() (channel_filter_button) and _render_map()
        (show_labels_button, to compute which of the visible channels also get labeled).
        FILTER_ALL and FILTER_CODEPLUG resolve to the same set here (every codeplug
        channel) - FILTER_ALL's own extra, non-codeplug repeaters are drawn separately, as
        gray dots, only by _render_map() itself; this method only ever returns real
        codeplug channels. FILTER_GEO_ZONE follows the per-zone multi-select
        (self.zone_select_list/_selected_zone_keys()) - a channel only counts as "in
        geo-zones" here if it belongs to one of the currently-SELECTED zones, not just any
        geo-zone at all. FILTER_ROAMING_ZONE/FILTER_OV match by the channel's own repeater
        coordinates against _roaming_zone_coords()/_ov_voronoi_zone_coords() instead - only
        ever meaningful while a roaming/OV/Distrikt-Voronoi zone shape is actually present,
        see _update_filter_availability()."""
        if not tiers:
            return []
        if self.FILTER_ALL in tiers or self.FILTER_CODEPLUG in tiers:
            return self._channels
        allowed_names: set[str] = set()
        allowed_coords: set[tuple[float, float]] = set()
        if self.FILTER_GEO_ZONE in tiers:
            selected_keys = self._selected_zone_keys()
            allowed_names = {
                channel_name
                for zone_name, kind in selected_keys
                if kind == "geo"
                for channel_name in self._geo_zone_channel_map.get(zone_name, [])
            }
        if self.FILTER_ROAMING_ZONE in tiers:
            allowed_coords |= self._roaming_zone_coords()
        if self.FILTER_OV in tiers:
            allowed_coords |= self._ov_voronoi_zone_coords()
        return [
            channel for channel in self._channels
            if channel[0] in allowed_names or (channel[1], channel[2]) in allowed_coords
        ]

    def _visible_channels(self) -> list[tuple[str, float, float, str, str | None, str, str]]:
        return self._channels_for_tiers(self.channel_filter_button.selected())

    def _selected_zone_keys(self) -> set[tuple[str, str]]:
        """{(name, _zone_kind(zone)), ...} for every currently-checked zone_select_list row -
        see _refresh_zone_select_list()'s own docstring for why a bare name alone (this
        method's name before this) isn't a safe identity: a Distrikt zone and its own
        derived roaming zone can share one name, and checking/unchecking one must not also
        affect the other."""
        return {
            self.zone_select_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.zone_select_list.count())
            if self.zone_select_list.item(i).data(Qt.ItemDataRole.UserRole)
            and self.zone_select_list.item(i).checkState() == Qt.CheckState.Checked
        }

    def _set_all_zones_selected(self, selected: bool) -> None:
        self.zone_select_list.blockSignals(True)
        for i in range(self.zone_select_list.count()):
            item = self.zone_select_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole):
                item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        self.zone_select_list.blockSignals(False)
        self._render_map()

    def _refresh_zone_select_list(self) -> None:
        """Repopulates self.zone_select_list from self._zones' own names - called whenever
        the zone SET itself might have changed (a fresh build, see _on_built()/seed()).
        Preserves each still-present zone's own checked
        state rather than resetting the user's selection on every rebuild - including the
        frequent background ones a 2s staleness poll can trigger with nothing the user
        actually cares about having changed.

        Default-checked state per group - explicitly requested: "In der karte zum coplug
        per default nur die dok zonen aktivieren. die roamingzonen nicht", superseding an
        earlier default (DOK-Zonen off, Roaming-Zonen on) chosen for a different reason (see
        below) - now that DOK-/Distrikt-Zonen can each be individually DMR-roaming-flagged
        (see RoamingZonesEditor), the same physical zone routinely appears under BOTH its own
        heading AND "Roaming-Zonen" at once; defaulting Roaming-Zonen off avoids that
        duplicate-looking display by default. "GEO-Zonen"/"Distrikt-Zonen" stay on by
        default (a Distrikt's own real, merged outline - _build_dok_distrikt_zones()/
        _merge_distrikt_cells() - showing by default while its individual member OV cells
        stay opt-in remains explicitly requested: "wenn in der karte ein distrikt aktiviert
        wird, dann nur die distrikt-umrisse zeichnen, nicht die ovs innerhalb des
        distrikts"). The new "GPS-Roaming-Zonen" group (see below) defaults off, same
        "opt-in overlay" reasoning as Roaming-Zonen now has.

        "GPS-Roaming-Zonen" - explicitly requested: "weiterhin anbieten, auch die durch die
        geo-zonen definierten Kreise zu visualisieren durch auswahl wie eine geo oder
        roamingzone links in der liste" (confirmed in scope for every GPS-Roaming-flagged
        zone kind - geo-/OV-/Distrikt-zones alike, not just geo-zones - see
        codeplug._gps_roaming_zones_to_map_payload()'s own docstring) - each entry draws its
        own real geofence circle (exact center + radius, no approximation), distinct from
        whatever "real" shape its originating zone already has of its own.

        Each row's `Qt.ItemDataRole.UserRole` data is a `(name, _zone_kind(zone))` tuple, not a bare
        `True`/name string - a Distrikt zone and the roaming zone _build_roaming() derives
        from it share the exact same name whenever no country-split happened (the normal
        case for a domestic Distrikt), so name alone can't tell those two rows apart; see
        _zone_kind()'s own docstring and _selected_zone_keys(). The tuple's own truthiness
        still doubles as "this is a real, selectable row, not a header" the same way the old
        bare `True` did - a header row never gets `Qt.ItemDataRole.UserRole` set at all.

        Every heading also gets its own "an"/"aus" button pair (embedded via
        `setItemWidget()`, since a header row is otherwise plain, non-interactive text) -
        explicitly requested: "Köpfe um alle zonen eines typs gesammelt an und auszuschalten.
        aktuell nur alle an/alle aus" - alongside (not instead of) the existing global "Alle
        an"/"Alle aus" pair below the whole list."""
        previously_checked = {
            self.zone_select_list.item(i).data(Qt.ItemDataRole.UserRole): self.zone_select_list.item(i).checkState() == Qt.CheckState.Checked
            for i in range(self.zone_select_list.count())
            if self.zone_select_list.item(i).data(Qt.ItemDataRole.UserRole)
        }
        self.zone_select_list.blockSignals(True)
        self.zone_select_list.clear()
        zone_groups = (
            (
                "GEO-Zonen",
                [
                    zone for zone in self._zones
                    if not zone.get("is_roaming") and not zone.get("is_gps_roaming")
                    and not zone.get("is_dok_voronoi") and not zone.get("is_dok_distrikt")
                ],
                True,
            ),
            ("Roaming-Zonen", [zone for zone in self._zones if zone.get("is_roaming")], False),
            ("GPS-Roaming-Zonen", [zone for zone in self._zones if zone.get("is_gps_roaming")], False),
            ("DOK-Zonen", [zone for zone in self._zones if zone.get("is_dok_voronoi")], True),
            ("Distrikt-Zonen", [zone for zone in self._zones if zone.get("is_dok_distrikt")], True),
        )
        for heading, zones, default_checked in zone_groups:
            if not zones:
                continue
            header_item = QListWidgetItem()
            header_item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.zone_select_list.addItem(header_item)
            header_row = QWidget()
            header_row_layout = QHBoxLayout(header_row)
            header_row_layout.setContentsMargins(2, 0, 2, 0)
            header_label = QLabel(tr(heading))
            header_font = header_label.font()
            header_font.setBold(True)
            header_label.setFont(header_font)
            header_row_layout.addWidget(header_label)
            header_row_layout.addStretch(1)
            group_on_btn = QPushButton(tr("an"))
            group_off_btn = QPushButton(tr("aus"))
            group_on_btn.setFixedWidth(36)
            group_off_btn.setFixedWidth(36)
            header_row_layout.addWidget(group_on_btn)
            header_row_layout.addWidget(group_off_btn)
            self.zone_select_list.setItemWidget(header_item, header_row)
            header_item.setSizeHint(header_row.sizeHint())
            group_keys = {(str(zone.get("name", "")), _zone_kind(zone)) for zone in zones}
            group_on_btn.clicked.connect(lambda _checked=False, keys=group_keys: self._set_zones_selected(keys, True))
            group_off_btn.clicked.connect(lambda _checked=False, keys=group_keys: self._set_zones_selected(keys, False))
            for zone in zones:
                name = str(zone.get("name", ""))
                key = (name, _zone_kind(zone))
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Checked if previously_checked.get(key, default_checked) else Qt.CheckState.Unchecked
                )
                self.zone_select_list.addItem(item)
        self.zone_select_list.blockSignals(False)

    def _set_zones_selected(self, keys: set[tuple[str, str]], selected: bool) -> None:
        """Checks/unchecks every zone_select_list row whose own `(name, _zone_kind(zone))`
        key is in `keys` - the per-heading "an"/"aus" buttons' own shared handler (see
        _refresh_zone_select_list()), each bound to just its own heading's row keys via a
        default-argument closure."""
        self.zone_select_list.blockSignals(True)
        for i in range(self.zone_select_list.count()):
            item = self.zone_select_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) in keys:
                item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        self.zone_select_list.blockSignals(False)
        self._render_map()

    def _update_filter_availability(self) -> None:
        """Enables/disables the FILTER_ROAMING_ZONE/FILTER_OV checkboxes on both
        channel_filter_button and show_labels_button, depending on whether the current
        self._zones actually has a shape of that kind at all (an "is_roaming"/
        "is_dok_voronoi" entry) - called from _on_built()/seed() whenever
        the zone set might have changed. Greyed out (via MultiSelectFilterButton.
        set_option_enabled(), which also force-unchecks it) rather than removed from the
        list entirely - unlike the old plain-combo-box behavior, this keeps the
        multiselect's own shape stable, and a force-uncheck can never leave a stale,
        no-longer-meaningful selection silently still in effect the way a removed combo
        item's own text could."""
        has_roaming = any(zone.get("is_roaming") for zone in self._zones)
        has_dok = any(zone.get("is_dok_voronoi") or zone.get("is_dok_distrikt") for zone in self._zones)
        for button in (self.channel_filter_button, self.show_labels_button):
            button.set_option_enabled(self.FILTER_ROAMING_ZONE, has_roaming)
            button.set_option_enabled(self.FILTER_OV, has_dok)

    def known_callsigns(self) -> list[str]:
        """Every repeater callsign among the last-computed full channel list (the callsign
        prefix of a channel name, e.g. "DB0BT" from "DB0BT-70DMR" - see
        anytone.channel_name()'s own naming scheme), regardless of the current "Kanäle
        anzeigen" filter selection. Empty until "🛰️ Kanäle berechnen" has actually run
        once - used by AprsTalkgroupsEditor's own repeater picker to offer only real,
        currently-relevant callsigns instead of free text."""
        return sorted({channel[0].split("-", 1)[0] for channel in self._channels if channel[0]})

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
        self._generation += 1
        generation = self._generation
        self.build_btn.setEnabled(False)
        self.build_btn.setText(tr("Berechne…"))
        worker = CodeplugChannelsWorker(cpgen_config, model, codeplug, label, self)
        self._worker = worker
        loop = QEventLoop()
        worker.finished_build.connect(lambda *args, gen=generation: self._on_built_if_current(gen, *args))
        worker.failed.connect(lambda message, gen=generation: self._on_failed_if_current(gen, message))
        worker.finished_build.connect(lambda *_args: loop.quit())
        worker.failed.connect(lambda *_args: loop.quit())
        worker.start()
        loop.exec()
        return self.known_callsigns()

    def _render_map(self, *, initial_view: tuple[float, float, int] | None = None) -> None:
        if self.map_view is None:
            return
        self._shown_since_last_render = False
        selected_zone_keys = self._selected_zone_keys()
        visible_zones = [
            zone for zone in self._zones if (str(zone.get("name", "")), _zone_kind(zone)) in selected_zone_keys
        ]
        selected_tiers = self.channel_filter_button.selected()
        labeled_names = {
            name
            for name, *_marker_data in self._channels_for_tiers(self.show_labels_button.selected())
        }
        background_repeaters = self._unused_repeaters if self.FILTER_ALL in selected_tiers else []
        page_html = _build_map_html(
            visible_zones, self.provider_combo.currentText(), self._visible_channels(),
            fit_to_zones_only=True, missing_geo_names=self._missing_geo_names,
            alphabetical_zone_names=self._alphabetical_zone_names,
            labeled_repeater_names=labeled_names, background_repeaters=background_repeaters,
            initial_view=initial_view, editable_zones=self.edit_zone is not None,
        )
        self.map_view.setHtml(page_html, baseUrl=QUrl("https://cpgen.local/"))

    def _render_map_preserving_view(self) -> None:
        """Same as _render_map(), but keeps the user's current pan/zoom - wired to
        show_labels_button specifically (see GeoZoneDialog._refresh_map_preserving_view()'s
        own docstring for the reasoning): changing which channels are LABELED shouldn't
        move the view, unlike channel_filter_button (which changes which channels are shown
        at all, and should keep re-fitting to that new content as before)."""
        if self.map_view is None:
            self._render_map()
            return
        _read_map_view(self.map_view, lambda view: self._render_map(initial_view=view))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        """A QWebEngineView that had setHtml() called while its tab wasn't the visible one
        yet (e.g. seed() populating CodeplugViewerDialog's own "Karte" tab right at
        construction time, well before the user ever switches to it) can end up not
        actually painting that content once shown - confirmed to read exactly like "no
        repeaters until Kanäle berechnen is clicked" even though the data was there all
        along (seed()'s own _channels was already populated). Re-rendering once, the first
        time this panel is actually shown after being seeded/built, forces a real repaint
        without discarding the user's since-changed filter selections (uses
        _render_map_preserving_view(), not a full _render_map())."""
        super().showEvent(event)
        if self._channels_ever_built and not self._shown_since_last_render:
            self._shown_since_last_render = True
            self._render_map_preserving_view()

    def seed(
        self, channels: Sequence[_RepeaterMarker], geo_zone_channel_names: set[str],
        zones: list[dict[str, Any]], channel_filter: set[str], missing_geo_names: list[str] | None = None,
        unused_repeaters: list[tuple[str, float, float]] | None = None, label_filter: set[str] | None = None,
        alphabetical_zone_names: list[str] | None = None, geo_zone_channel_map: dict[str, list[str]] | None = None,
    ) -> None:
        """Pre-fill already-computed data (from another panel's own last successful build)
        and draw it immediately, without a redundant live re-fetch - used when opening the
        "in separatem Fenster" popup right after this panel already has fresh results.
        `channel_filter`/`label_filter` are sets of FILTER_* tier names (MultiSelectFilterButton.
        selected()'s own shape), not single strings."""
        self._channels = channels
        self._geo_zone_channel_names = geo_zone_channel_names
        self._missing_geo_names = missing_geo_names or []
        self._zones = zones
        self._unused_repeaters = unused_repeaters or []
        self._alphabetical_zone_names = alphabetical_zone_names or []
        self._geo_zone_channel_map = geo_zone_channel_map or {}
        # Real, already-computed data - not the "never built" empty-zone-list state
        # __init__ leaves this panel in until "Kanäle berechnen" actually runs once.
        self._channels_ever_built = True
        self._refresh_zone_select_list()
        self._update_filter_availability()
        self.channel_filter_button.set_selected(channel_filter)
        if label_filter is not None:
            self.show_labels_button.set_selected(label_filter)
        self.build_btn.setText(tr("🛰️ Kanäle berechnen ({count} gefunden)").format(count=len(channels)))
        self._set_build_btn_bold(False)
        self._render_map()

    def _open_in_window(self) -> None:
        if self._window is None:
            self._window = QDialog(self)
            self._window.setWindowTitle(tr("Codeplug-Kanäle - Kartenübersicht"))
            self._window.setWindowFlags(
                self._window.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowMinimizeButtonHint
            )
            self._window.resize(1200, 850)
            panel = CodeplugChannelsMapPanel(show_open_window_button=False)
            panel.configure(self._config_provider, self._match_provider)
            if self._channels or self._zones:
                panel.seed(
                    self._channels, self._geo_zone_channel_names, self._zones,
                    self.channel_filter_button.selected(), self._missing_geo_names,
                    self._unused_repeaters, self.show_labels_button.selected(),
                    self._alphabetical_zone_names, self._geo_zone_channel_map,
                )
            layout = QVBoxLayout(self._window)
            layout.addWidget(panel)
        self._window.show()
        self._window.raise_()
        self._window.activateWindow()

    def _zoom_map(self, js_call: str) -> None:
        """Runs one of _build_map_html()'s own fitSourceZones()/fitAllRepeaters() calls -
        both no-ops (nothing to fit) before the map has ever been rendered at all."""
        if self.map_view is not None:
            self.map_view.page().runJavaScript(js_call)


class AprsSymbolPickerDialog(QDialog):
    """Lets the user pick an APRS symbol visually instead of needing to already know its
    two-character table+code by heart - a searchable icon grid of all 188 entries (94
    primary "/" + 94 alternate "\\", see APRS_PRIMARY_SYMBOLS/APRS_ALTERNATE_SYMBOLS).
    Only the icon is shown (QListView.ViewMode.IconMode, no item text) - each entry's description
    (searched against even though not displayed) is a tooltip instead, so the grid stays
    dense rather than turning into a single narrow text column. Flow/wrap/Adjust reflows
    the grid live as the dialog is resized, fitting as many columns as the current width
    allows, the same pattern MultiColumnStringListEditor already uses for the (text-only)
    countries list. Construct with the currently configured table/code to pre-select it;
    after exec() == Accepted, selected_table_and_code() returns (table_char, code_char)."""

    def __init__(self, current_table: str = "", current_code: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("APRS-Symbol auswählen"))
        self.resize(640, 640)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowMinimizeButtonHint)

        self._entries: list[tuple[str, str, str]] = (
            [("/", code, desc) for code, desc in APRS_PRIMARY_SYMBOLS.items()]
            + [("\\", code, desc) for code, desc in APRS_ALTERNATE_SYMBOLS.items()]
        )

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("Suchen (z.B. \"Repeater\", \"Auto\", \"/>\")…"))
        self.search_edit.textChanged.connect(self._refresh_list)

        self.list_widget = QListWidget()
        self.list_widget.setViewMode(QListView.ViewMode.IconMode)
        self.list_widget.setFlow(QListView.Flow.LeftToRight)
        self.list_widget.setWrapping(True)
        self.list_widget.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_widget.setMovement(QListView.Movement.Static)
        self.list_widget.setUniformItemSizes(True)
        self.list_widget.setIconSize(QSize(40, 40))
        self.list_widget.setGridSize(QSize(56, 56))
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_widget.itemDoubleClicked.connect(self._accept_if_valid)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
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
            item.setData(Qt.ItemDataRole.UserRole, (table, code))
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
            if item.data(Qt.ItemDataRole.UserRole) == (table, code):
                self.list_widget.setCurrentItem(item)
                self.list_widget.scrollToItem(item)
                return

    def _selected_entry(self) -> tuple[str, str] | None:
        item = self.list_widget.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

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
        # The map is the codeplug-specific overview, so keep it before the long form rather
        # than making users scroll past every configuration override to reach it. Fixed
        # height so it doesn't visibly grow/shrink as self.section_tabs below it changes
        # size when switching sub-tabs - without this, the map (an Expanding-policy
        # QWebEngineView) soaked up whatever leftover vertical space this QScrollArea's
        # resizable body had, which varied with each sub-tab's own content height.
        self.channels_map_panel = CodeplugChannelsMapPanel()
        channels_map_box = QGroupBox(tr("Karte: tatsächlich generierte Kanäle"))
        channels_map_box.setFixedHeight(450)
        channels_map_layout = QVBoxLayout(channels_map_box)
        channels_map_layout.addWidget(self.channels_map_panel)

        # latitude/longitude (AnyTone-only, YAML-only - no GUI field for either, used for
        # its "Fixed Location Beacon") preserved verbatim by set_values() and re-included by
        # values(), so a save never silently drops one already set on this entry - see
        # set_values()'s own migration comment.
        self._orphaned_anytone_fields: dict[str, Any] = {}

        # Read by _refresh_models() (also called from set_expert_mode() itself) - must
        # exist before _refresh_models() first runs at the end of __init__.
        self._expert_mode = True

        self.callsign_edit = QLineEdit()
        self.device_id_edit = QLineEdit()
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
        self.aprs_symbol_pick_btn = QPushButton(tr("APRS\nSymbol\nauswählen"))
        self.aprs_symbol_pick_btn.setIconSize(QSize(32, 32))
        self.aprs_symbol_pick_btn.setToolTip(
            tr(
                "Öffnet eine durchsuchbare Liste aller 188 APRS-Symbole (94 in der Standard- "
                "und 94 in der Alternativ-Tabelle) und übernimmt Tabelle und Code der Auswahl."
            )
        )
        self.aprs_symbol_pick_btn.clicked.connect(self._pick_aprs_symbol)
        self.aprs_talkgroups_override = OverridableSection(
            tr("Eigene APRS-Talkgroups (statt der globalen)"), AprsTalkgroupsEditor(),
            show_inherited_values=True,
        )
        # self.channels_map_panel doesn't exist yet at this point in __init__ - fine, the
        # lambda only actually looks it up once "+ Hinzufügen" is clicked, by which time
        # __init__ has long since finished.
        self.aprs_talkgroups_override.inner.configure(lambda: self.channels_map_panel.ensure_built())
        # Dropdown, not a free-text field: an operator's own DMR-ID is registered at
        # radioid.net, not invented - typing it by hand invites transposition typos with no
        # way to catch them. Populated live by _refresh_dmr_id_options() (radioid.net's user
        # database can register more than one ID per callsign) whenever callsign_edit changes
        # or an existing config entry is loaded - see that method's own docstring. Defaults to
        # the numerically smallest registered ID; shows a single "not found" placeholder
        # (internally ID 0 - values() then omits the "dmr_id" override entirely, letting
        # cpgen._apply_dmr_id_policy()'s own existing "no DMR-ID" fallback handle it exactly
        # as it already does for a bare, un-overridden callsign) with a tooltip on how to
        # register if radioid.net has nothing for this callsign at all.
        self.dmr_id_combo = NoWheelComboBox()
        # The combo always shows a useful default after its asynchronous lookup, but that
        # display choice is not necessarily an explicit per-codeplug override. Keeping the
        # two states separate prevents a lookup that finishes after load_file() captured its
        # clean snapshot from making an untouched configuration look modified.
        self._explicit_dmr_id: int | None = None
        self._dmr_id_callsign = ""
        self.dmr_id_combo.activated.connect(self._dmr_id_activated)
        self._dmr_id_worker: DmrIdLookupWorker | None = None

        # Generic (manufacturer-independent, always shown) backend settings, behind its own
        # checkbox, same "unchecked -> inherit the shared default" pattern as
        # zones_override/contacts_override/talkgroups_override below, instead of the old
        # per-field "blank text means inherit" convention (which couldn't tell "inherit"
        # apart from "override to an explicit empty string", and wasn't obviously an
        # override at a glance). OpenGD77 has no manufacturer-specific backend settings of
        # its own any more (its one field, include_gps_columns, was removed - the GPS
        # columns/APRS default it used to gate are always on now), so there is no
        # OpenGD77-specific counterpart here any more.
        self.generic_override = OverridableSection(
            tr("Eigene generische Geräte-Standardwerte (statt der globalen)"), GenericSettingsEditor(),
            show_inherited_values=True,
        )
        self.radiohorizon_device_override = OverridableSection(
            tr("Eigene Radiohorizont-Funkgerätwerte (statt der globalen)"),
            RadioHorizonDeviceSettingsEditor(), show_inherited_values=True,
        )
        self.radiohorizon_repeater_override = OverridableSection(
            tr("Eigene Radiohorizont-Relaiswerte (statt der globalen)"),
            RadioHorizonRepeaterSettingsEditor(), show_inherited_values=True,
        )
        # Stacked into one "Geräte-Standardwerte" tab (see below) rather than getting its
        # own section_tabs page, mirroring the global DeviceDefaultsTab's own layout.
        self.device_defaults_page = QWidget()
        device_defaults_layout = QVBoxLayout(self.device_defaults_page)
        device_defaults_layout.setContentsMargins(0, 0, 0, 0)
        device_defaults_layout.addWidget(self.generic_override)
        device_defaults_layout.addWidget(self.radiohorizon_device_override)
        device_defaults_layout.addWidget(self.radiohorizon_repeater_override)
        device_defaults_layout.addStretch(1)

        identity_form = QFormLayout()
        identity_form.addRow(tr("Rufzeichen:"), self.callsign_edit)
        identity_form.addRow(tr("Gerätename:"), self.device_id_edit)
        identity_form.addRow(tr("Hersteller:"), self.manufacturer_combo)
        identity_form.addRow(tr("Modell:"), self.model_combo)
        identity_form.addRow(tr("DMR-ID:"), self.dmr_id_combo)
        self.callsign_edit.editingFinished.connect(self._refresh_dmr_id_for_edited_callsign)
        self.aprs_ssid_edit.setToolTip(
            tr(
                "Gilt nur für analoges APRS (2m, 144.800 MHz). Die SSID für digitales APRS "
                "über DMR/BrandMeister kommt nicht von hier, sondern aus der DMR-ID selbst."
            )
        )
        identity_form.addRow(tr("Analog-APRS-SSID:"), self.aprs_ssid_edit)
        self._aprs_ssid_label = identity_form.labelForField(self.aprs_ssid_edit)

        # Symboltabelle/-code fields on the left, the pick button (icon = live preview) on
        # the right, spanning both fields' combined height - inserted as one full-width
        # QFormLayout row (addRow(QLayout) - no separate row label of its own) rather than
        # two ordinary label/field rows, since QFormLayout has no native way to make a
        # widget span more than one of its own rows. Wrapped in its own QWidget container
        # (not added as a bare QLayout) purely so set_analog_aprs_supported() can hide the
        # whole row as one unit for Hytera (no analog APRS output at all - see that
        # method's own docstring) - a bare QHBoxLayout has no single setVisible() of its own.
        symbol_fields = QFormLayout()
        symbol_fields.addRow(tr("APRS-Symboltabelle:"), self.aprs_symbol_table_edit)
        symbol_fields.addRow(tr("APRS-Symbolcode:"), self.aprs_symbol_code_edit)
        symbol_row = QHBoxLayout()
        symbol_row.addLayout(symbol_fields)
        self.aprs_symbol_pick_btn.setMinimumHeight(48)
        symbol_row.addWidget(self.aprs_symbol_pick_btn)
        symbol_row.addStretch(1)
        self._aprs_symbol_row_widget = QWidget()
        self._aprs_symbol_row_widget.setLayout(symbol_row)
        identity_form.addRow(self._aprs_symbol_row_widget)

        self.zones_override = OverridableSection(
            tr("Eigene Zonen-Einstellung (statt der globalen)"),
            lambda: ZonesEditor(
                show_geo_zones_map=False, include_roaming_zones_editor=False, collapse_buttons=False
            ),
            show_inherited_values=True,
        )
        # A separate, always-enabled RoamingZonesEditor of its own - NOT nested inside
        # zones_override (see ZonesEditor's own include_roaming_zones_editor docstring for
        # why: roaming stays independently, locally choosable even while geo_zones itself is
        # inherited from global, which would be impossible if it lived inside a widget
        # QWidget.setEnabled(False) can disable wholesale). Kept in sync with whichever
        # geo-zone name list zones_override's own inner editor is CURRENTLY showing
        # (inherited-global or locally-overridden, whichever applies) via its `changed`
        # signal - same wiring ZonesEditor itself uses for its own nested instance.
        self.roaming_zones_editor = RoamingZonesEditor()
        def _wire_zones_editor(zones_editor: "ZonesEditor") -> None:
            zones_editor.geo_zones_editor.changed.connect(
                lambda: self.roaming_zones_editor.set_geo_zone_names(
                    [str(entry.get("name", "")) for entry in zones_editor.geo_zones_editor.values()]
                )
            )
            zones_editor.dok_zones_editor.changed.connect(
                lambda: _refresh_roaming_dok_distrikt_names(
                    zones_editor.dok_zones_editor, self.roaming_zones_editor
                )
            )
            # Same reasoning as ZonesEditor's own identical wiring - lets this codeplug's own
            # DOK-/Distrikt-Zonen map pickers color by, and toggle, this codeplug's own
            # RoamingZonesEditor instance (never the global one, since this is CodeplugWidget's
            # own always-enabled instance, not nested inside zones_override - see its own
            # construction comment).
            zones_editor.dok_zones_editor.set_roaming_zones_editor(self.roaming_zones_editor)

        # The zones editor is built lazily (see OverridableSection), so its wiring is deferred
        # until it exists.
        self.zones_override.defer(_wire_zones_editor)
        self.manual_channels_override = OverridableSection(
            tr("Eigene manuelle Kanäle (statt der globalen)"), ManualChannelsEditor(), show_inherited_values=True,
        )
        # Greys/enables zones_override's own "Zone für alle manuellen Kanäle generieren"
        # checkbox as this section's CURRENTLY-effective values change (local override or
        # inherited global, whichever manual_channels_override.inner is showing right now -
        # see OverridableSection's own docstring and ZonesEditor.
        # set_manual_channels_available()'s own docstring on why this listens to `inner`'s
        # own `changed` rather than tracking the override's checkbox state itself).
        self.manual_channels_override.inner.changed.connect(
            lambda: self.zones_override.defer(
                lambda zones_editor: zones_editor.set_manual_channels_available(
                    bool(self.manual_channels_override.inner.values())
                )
            )
        )
        self.zones_container = QWidget()
        zones_container_layout = QVBoxLayout(self.zones_container)
        zones_container_layout.setContentsMargins(0, 0, 0, 0)
        zones_container_layout.addLayout(_section_buttons_row(self.zones_container))
        zones_container_layout.addWidget(self.zones_override)
        self.roaming_zones_box = _CollapsibleGroupBox(tr("DMR- und GPS-Roamingzonen"))
        roaming_zones_box_layout = QVBoxLayout(self.roaming_zones_box)
        roaming_zones_box_layout.addWidget(self.roaming_zones_editor)
        zones_container_layout.addWidget(self.roaming_zones_box)
        self.contacts_override = OverridableSection(
            tr("Eigene Kontaktliste (statt der globalen)"), ContactsEditor(), show_inherited_values=True,
        )
        # A per-codeplug receive_group_list_enabled override (see config.py's
        # CpgenConfig.codeplugs() docstring) is independent of contacts_override's own
        # contact-LIST override above (config.py merges the two separately - one is a
        # replace-not-merge list, the other a tri-state bool with its own None-means-inherit
        # default) - not itself wrapped in an OverridableSection (that widget's own "copy from
        # global"/inherited-values machinery is built for a whole list/dict editor, not one
        # setting), just a plain 3-item combo placed above contacts_override in the same tab.
        self.receive_group_list_combo = QComboBox()
        self.receive_group_list_combo.addItem(tr("(globale Einstellung übernehmen)"), None)
        self.receive_group_list_combo.addItem(tr("An"), True)
        self.receive_group_list_combo.addItem(tr("Aus"), False)
        self.receive_group_list_combo.setToolTip(
            tr(
                "Ob jeder digitale Kanal seine \"Receive Group List\"/\"TG List\" auf die "
                "gepinnten Talkgroups setzt (globaler Schalter im \"Kontakte "
                "(global)\"-Tab) oder leer lässt (nur der Kanal-Kontakt selbst wird empfangen)."
            )
        )
        receive_group_row = QHBoxLayout()
        receive_group_row.addWidget(QLabel(tr("Gepinnte Talkgroups als Receive Group List/TG List:")))
        receive_group_row.addWidget(self.receive_group_list_combo)
        receive_group_row.addStretch(1)
        self.contacts_container = QWidget()
        contacts_container_layout = QVBoxLayout(self.contacts_container)
        contacts_container_layout.setContentsMargins(0, 0, 0, 0)
        contacts_container_layout.addLayout(receive_group_row)
        contacts_container_layout.addWidget(self.contacts_override)
        self.talkgroups_override = OverridableSection(
            tr("Eigene Talkgroup-Liste (statt der globalen)"), TalkgroupsEditor(), show_inherited_values=True,
        )
        self.section_tabs = QTabWidget()
        _disable_tab_wheel_scroll(self.section_tabs)
        self.section_tabs.addTab(self.device_defaults_page, tr("Geräte-Standardwerte"))
        self.section_tabs.addTab(self.zones_container, tr("Zonen"))
        self.section_tabs.addTab(self.contacts_container, tr("Kontakte"))
        self.section_tabs.addTab(self.talkgroups_override, tr("Talkgroups"))
        self.section_tabs.addTab(self.aprs_talkgroups_override, tr("APRS-Talkgroups"))
        self.section_tabs.addTab(self.manual_channels_override, tr("Manuelle Kanäle"))
        # "Zonen" as the default shown sub-tab (not index 0's "Geräte-Standardwerte") -
        # explicitly requested: opening/creating a codeplug's own editing tab is most often
        # to look at or change its zones, not its device-defaults overrides.
        self.section_tabs.setCurrentWidget(self.zones_container)
        # Suffix each section tab's own label with "(globale Einstellungen übernommen)"
        # while its OverridableSection is unchecked, so it's visible at the tab bar itself -
        # without opening a tab - whether it's using the global default or a local override.
        self._section_tab_base_labels: dict[QWidget, str] = {
            self.zones_override: tr("Zonen"),
            self.contacts_override: tr("Kontakte"),
            self.talkgroups_override: tr("Talkgroups"),
            self.aprs_talkgroups_override: tr("APRS-Talkgroups"),
            self.manual_channels_override: tr("Manuelle Kanäle"),
        }
        # _update_section_tab_label() needs the TAB WIDGET itself (section_tabs.indexOf) -
        # every section here IS its own tab widget, except contacts_override, which is
        # wrapped inside contacts_container (see above) alongside receive_group_list_combo;
        # this maps the exception, defaulting (via .get(section, section)) to the section
        # itself for every other, unwrapped one.
        self._section_tab_widgets: dict[QWidget, QWidget] = {
            self.contacts_override: self.contacts_container,
            self.zones_override: self.zones_container,
        }
        for section, base_label in self._section_tab_base_labels.items():
            section.checkbox.toggled.connect(
                lambda _checked, s=section, b=base_label: self._update_section_tab_label(s, b)
            )
            self._update_section_tab_label(section, base_label)
        self.generic_override.checkbox.toggled.connect(self._update_device_defaults_tab_label)
        self.radiohorizon_device_override.checkbox.toggled.connect(self._update_device_defaults_tab_label)
        self.radiohorizon_repeater_override.checkbox.toggled.connect(self._update_device_defaults_tab_label)
        self._update_device_defaults_tab_label()
        # QTabWidget initially lays out only its first page. The three inherited editors
        # receive their real (and potentially much larger) global data a little later while
        # their pages are hidden, so force a deferred layout pass both initially and after a
        # tab change. Without it, Qt can paint stale page geometry until each tab was visited.
        self.section_tabs.currentChanged.connect(self._refresh_section_tabs_layout)
        self.default_talkgroup_edit = QLineEdit()
        self.default_talkgroup_edit.setPlaceholderText(tr("leer = globaler Wert / Hersteller-Default"))

        # Its own "Codeplug-Einstellungen" tab (explicitly requested) rather than sitting
        # directly above section_tabs where every other sub-tab needed scrolling past it
        # first - identity_form (Rufzeichen/Geräte-ID/Hersteller/Modell/DMR-ID/APRS) plus
        # default_talkgroup_edit, nothing else.
        self.identity_page = QWidget()
        identity_page_layout = QVBoxLayout(self.identity_page)
        identity_page_layout.setContentsMargins(0, 0, 0, 0)
        identity_page_layout.addLayout(identity_form)
        identity_page_layout.addWidget(QLabel(tr("Default-Talkgroup (ID oder Name, überschreibt global):")))
        identity_page_layout.addWidget(self.default_talkgroup_edit)
        identity_page_layout.addStretch(1)
        # First tab, added here (not alongside the other addTab() calls above, which run
        # before identity_page exists yet) via insertTab() rather than reordering this
        # constructor just to construct it earlier.
        self.section_tabs.insertTab(0, self.identity_page, tr("Codeplug-Einstellungen"))

        layout = QVBoxLayout(body)
        layout.addWidget(channels_map_box)
        layout.addWidget(self.section_tabs)

        # Configured after this widget is actually added to CodeplugsEditor's tabs (see
        # CodeplugsEditor._add_tab()) - only then is this codeplug's own tab index (needed
        # to find its resolved zone_filters/manufacturer settings among every other
        # codeplug's) known.

        # The per-codeplug zones override's own geo-zones table shows "Kanäle" counts too
        # (see GeoZonesEditor's own docstring) - real, device-filtered ones, reusing this
        # same live computation rather than a second, generic (device-unaware) one like the
        # global "Zonen (global)" tab's own live-fetch button computes.
        def _connect_channel_counts(zones_editor: "ZonesEditor") -> None:
            geo_zones_editor = zones_editor.geo_zones_editor
            geo_zones_editor.configure_channel_counts(self.channels_map_panel.geo_zone_counts)
            self.channels_map_panel.built.connect(geo_zones_editor.refresh_channel_counts)

        self.zones_override.defer(_connect_channel_counts)
        # The zones editor appearing (built on first show) changes this tab's height.
        self.zones_override.built.connect(self._refresh_section_tabs_layout)

        self.model_combo.currentTextChanged.connect(self._refresh_scan_list_capacity)
        self._refresh_models(self.manufacturer_combo.currentText())

    def _update_section_tab_label(self, section: QWidget, base_label: str) -> None:
        tab_widget = self._section_tab_widgets.get(section, section)
        index = self.section_tabs.indexOf(tab_widget)
        if index < 0:
            return
        suffix = "" if section.enabled() else tr(" (globale Einstellungen übernommen)")
        self.section_tabs.setTabText(index, base_label + suffix)

    def _update_device_defaults_tab_label(self) -> None:
        """Same idea as _update_section_tab_label(), for the "Geräte-Standardwerte" tab -
        the suffix appears while both contained sections inherit their global defaults."""
        index = self.section_tabs.indexOf(self.device_defaults_page)
        if index < 0:
            return
        inherited = (
            not self.generic_override.enabled()
            and not self.radiohorizon_device_override.enabled()
            and not self.radiohorizon_repeater_override.enabled()
        )
        suffix = tr(" (globale Einstellungen übernommen)") if inherited else ""
        self.section_tabs.setTabText(index, tr("Geräte-Standardwerte") + suffix)

    def _refresh_section_tabs_layout(self, _index: int | None = None) -> None:
        """Recalculate the nested tab's page height after deferred editor population."""
        QTimer.singleShot(0, self._apply_section_tabs_layout)

    def _apply_section_tabs_layout(self) -> None:
        current_page = self.section_tabs.currentWidget()
        if current_page is not None and current_page.layout() is not None:
            current_page.layout().activate()
            current_page.updateGeometry()
        self.section_tabs.updateGeometry()
        body = self.widget()
        if body is not None and body.layout() is not None:
            body.layout().activate()
            body.updateGeometry()
        self.updateGeometry()

    def _set_section_tab_visible(self, section: QWidget, visible: bool) -> None:
        index = self.section_tabs.indexOf(section)
        if index >= 0:
            self.section_tabs.setTabVisible(index, visible)
            if not visible and self.section_tabs.currentIndex() == index:
                for candidate in range(self.section_tabs.count()):
                    if self.section_tabs.isTabVisible(candidate):
                        self.section_tabs.setCurrentIndex(candidate)
                        break

    def _refresh_models(self, manufacturer: str) -> None:
        current = self.model_combo.currentText()
        self.model_combo.clear()
        models = _models_for_manufacturer(manufacturer)
        self.model_combo.addItems(models)
        if current in models:
            self.model_combo.setCurrentText(current)
        # OpenGD77's own APRS is FM-only (AFSK on a plain analog TX frequency, configured via
        # APRS.csv) - there's no "digital APRS via a DMR destination talkgroup" concept at all,
        # unlike AnyTone's per-network "Digital APRS" channel (see anytone._aprs_channels()).
        # Hytera has no APRS output at all (see hytera.py's own module docstring - this
        # format has no APRS.csv equivalent either). Hidden rather than cleared: switching
        # back to Anytone brings a previously-entered override straight back.
        self._set_section_tab_visible(
            self.aprs_talkgroups_override, self._expert_mode and manufacturer not in ("OpenGD77", "Hytera")
        )
        # OpenGD77 has no scan-list concept at all - see ZonesEditor.set_scan_lists_supported().
        # Hytera does (cpsprogrammer.py's own ScanList.csv, from the same zone.scan_list flags
        # AnyTone uses), so it stays supported here.
        self.zones_override.defer(
            lambda zones_editor, supported=manufacturer != "OpenGD77":
            zones_editor.set_scan_lists_supported(supported)
        )
        # Hytera never gets alphabetical country/prefix zones - see
        # ZonesEditor.set_country_zones_supported()'s own docstring.
        self.zones_override.defer(
            lambda zones_editor, supported=manufacturer != "Hytera":
            zones_editor.set_country_zones_supported(supported)
        )
        self.set_analog_aprs_supported(manufacturer != "Hytera")
        # OpenGD77 has no roaming concept at all, native or via cpsprogrammer.py's bonus
        # export (grep confirms zero "roaming" mentions anywhere in opengd77.py) - explicitly
        # requested: hide the whole "DMR- und GPS-Roamingzonen" section rather than show a
        # picker that would silently do nothing for this manufacturer.
        self.roaming_zones_box.setVisible(manufacturer != "OpenGD77")
        # Hytera has DMR-Roaming (RoamList.csv) but no GPS-Roaming concept at all (AnyTone's
        # own "GPS Ranging" feature) - see RoamingZonesEditor.set_gps_roaming_supported()'s
        # own docstring.
        self.roaming_zones_editor.set_gps_roaming_supported(manufacturer != "Hytera")
        # "Scanlist aktivieren" (Geo-/DOK-/Distrikt-Zonen) is its own opt-in mechanism, shared
        # by Hytera and AnyTone (the only two manufacturers with a scan-list concept) - see
        # RoamingZonesEditor.set_manual_scan_zones_supported()'s own docstring for why this is
        # distinct from ZonesEditor's own set_scan_lists_supported() (the marine/pmr/freenet/
        # lpd license-free checkboxes) called just above.
        self.roaming_zones_editor.set_manual_scan_zones_supported(manufacturer in ("Hytera", "Anytone"))
        self._refresh_scan_list_capacity(self.model_combo.currentText())
        self._update_device_defaults_tab_label()

    def set_analog_aprs_supported(self, supported: bool) -> None:
        """Hides the analog-APRS identity_form rows (SSID + symbol table/code/picker)
        entirely for Hytera - explicitly requested: "Hytera kann kein analoges APRS".
        Confirmed by this project's own generation pipeline, not just the request itself:
        hytera.py passes exclude_aprs_channels=True to cpsprogrammer.build_channel_rows(),
        deliberately dropping the "APRS 2M"/"APRS 70CM" calling channels every other
        manufacturer's own codeplug keeps (see hytera.py's own module docstring) - these
        fields configure exactly those channels' own SSID/symbol and would silently do
        nothing on a Hytera codeplug. Hidden rather than cleared, same reasoning as
        aprs_talkgroups_override right above: switching back to AnyTone/OpenGD77 brings a
        previously-entered value straight back instead of losing it."""
        if self._aprs_ssid_label is not None:
            self._aprs_ssid_label.setVisible(supported)
        self.aprs_ssid_edit.setVisible(supported)
        self._aprs_symbol_row_widget.setVisible(supported)

    def _refresh_scan_list_capacity(self, model_name: str) -> None:
        manufacturer = self.manufacturer_combo.currentText()
        if manufacturer == "Anytone":
            import anytone

            model = anytone.ANYTONE_MODELS.get(model_name)
        elif manufacturer == "Hytera":
            import hytera

            model = hytera.HYTERA_MODELS.get(model_name)
        else:
            model = None
        self.zones_override.defer(
            lambda zones_editor,
            capacity=model.max_scan_list_channels if model is not None else None,
            model_label=model.name if model is not None else "":
            zones_editor.set_scan_list_capacity(capacity, model_label)
        )
        # Explicitly requested: state the device's own real roaming capacity at
        # configuration time, not just warn about it after a full generation run (which
        # cpgen._check_device_limits() already does, unaffected by this - see
        # RoamingZonesEditor.set_device_limits()'s own docstring). getattr() everywhere
        # since Hytera only ever has max_roaming_channels_per_zone (via
        # max_channels_per_roaming_zone) of the DMR-roaming trio - no separate roaming-
        # channel-dedup or roaming-zone-count concept the way AnyTone's own RoamingChannel.CSV/
        # RoamingZone.CSV have (see hytera.py's own module docstring), and no GPS Roaming
        # concept at all (max_gps_roaming_zones is AnyTone-only, same getattr() fallback).
        self.roaming_zones_editor.set_device_limits(
            model.name if model is not None else "",
            getattr(model, "max_roaming_channels", None),
            getattr(model, "max_roaming_channels_per_zone", None) or getattr(model, "max_channels_per_roaming_zone", None),
            getattr(model, "max_roaming_zones", None),
            getattr(model, "max_gps_roaming_zones", None),
        )

    def set_expert_mode(self, enabled: bool) -> None:
        """Off: hides every "Eigene ... (statt der globalen)" OverridableSection entirely -
        checkbox included, not just its inner content - for a simpler view when none of
        this codeplug's own overrides are actually used. Doesn't touch what's actually
        configured underneath (values()/is_dirty() are unaffected either way) - a
        previously-enabled override stays enabled in the saved config, it's just not shown
        while expert mode is off."""
        self._expert_mode = enabled
        for section in (self.device_defaults_page, self.zones_override, self.contacts_override, self.talkgroups_override):
            self._set_section_tab_visible(section, enabled)
        self.section_tabs.setVisible(enabled)
        self._refresh_models(self.manufacturer_combo.currentText())

    def _pick_aprs_symbol(self) -> None:
        dialog = AprsSymbolPickerDialog(
            self.aprs_symbol_table_edit.text(), self.aprs_symbol_code_edit.text(), self
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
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

    def _refresh_dmr_id_options(self, preferred: int | None = None) -> None:
        """(Re-)populates self.dmr_id_combo for the current callsign_edit text - called on
        every "callsign editing finished" event (fresh lookup, `preferred=None` - a changed
        callsign makes whatever was selected for the OLD one irrelevant) and once from
        set_values() when a saved config entry loads (`preferred=`its own stored "dmr_id",
        so a value the operator explicitly chose before stays selected across a reload rather
        than silently reverting to "smallest ID" every time).

        A blank callsign leaves the combo empty outright - nothing to look up yet, and
        radioid.net's own API would just 400 on it. Otherwise shows a single disabled "wird
        bei radioid.net nachgeschlagen ..." placeholder immediately (so the UI never looks
        idle/broken during the live HTTP round-trip) and starts a DmrIdLookupWorker; any
        previous still-running worker for this same widget is left to finish and discarded
        (its own signals are only connected once, per-instance, from here, so a stale
        response just repopulates the combo again with the newest data - harmless, and
        simpler than cancelling an in-flight QThread)."""
        callsign = self.callsign_edit.text().strip()
        self.dmr_id_combo.clear()
        self.dmr_id_combo.setToolTip("")
        if not callsign:
            self.dmr_id_combo.setEnabled(False)
            return
        self.dmr_id_combo.setEnabled(False)
        self.dmr_id_combo.addItem(tr("wird bei radioid.net nachgeschlagen ..."), None)
        worker = DmrIdLookupWorker(callsign, self)
        worker.fetched.connect(lambda cs, ids: self._apply_dmr_id_options(cs, ids, preferred))
        worker.failed.connect(self._dmr_id_lookup_failed)
        self._dmr_id_worker = worker
        worker.start()

    def _refresh_dmr_id_for_edited_callsign(self) -> None:
        callsign = self.callsign_edit.text().strip()
        if callsign != self._dmr_id_callsign:
            self._explicit_dmr_id = None
            self._dmr_id_callsign = callsign
        self._refresh_dmr_id_options()

    def _dmr_id_activated(self, _index: int) -> None:
        selected = self.dmr_id_combo.currentData()
        self._explicit_dmr_id = int(selected) if selected else None

    def _apply_dmr_id_options(self, callsign: str, ids: list[int], preferred: int | None) -> None:
        # The operator may have kept typing after the lookup that's arriving now was started -
        # a response for a callsign that's no longer current would silently show the wrong
        # person's own DMR-ID options, so it's simply discarded.
        if callsign != self.callsign_edit.text().strip():
            return
        self.dmr_id_combo.clear()
        self.dmr_id_combo.setToolTip("")
        self.dmr_id_combo.setEnabled(True)
        if preferred and preferred not in ids:
            # A previously-saved explicit choice radioid.net doesn't (or no longer) confirm -
            # e.g. a stale local lookup, or a private/unlisted ID - kept selectable rather
            # than silently dropped, merged into the same ascending order as the confirmed
            # IDs so "smallest first" still holds for the combo as a whole.
            ids = sorted(set(ids) | {preferred})
        if not ids:
            self.dmr_id_combo.addItem(
                tr("keine DMR-ID zum callsign {callsign} bei radioid gefunden").format(callsign=callsign), 0
            )
            self.dmr_id_combo.setToolTip(
                tr(
                    "radioid.net hat für dieses Rufzeichen keine DMR-ID registriert. Eine eigene "
                    "DMR-ID kann kostenlos unter https://radioid.net/register beantragt werden "
                    "(Registrierung, danach i.d.R. innerhalb weniger Tage freigeschaltet)."
                )
            )
            return
        for dmr_id in ids:
            self.dmr_id_combo.addItem(str(dmr_id), dmr_id)
        select = preferred if preferred in ids else ids[0]
        self.dmr_id_combo.setCurrentIndex(ids.index(select))

    def _dmr_id_lookup_failed(self, callsign: str, message: str) -> None:
        if callsign != self.callsign_edit.text().strip():
            return
        self.dmr_id_combo.clear()
        self.dmr_id_combo.addItem(tr("DMR-ID-Abfrage bei radioid.net fehlgeschlagen"), 0)
        self.dmr_id_combo.setToolTip(message)
        self.dmr_id_combo.setEnabled(True)

    def values(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "callsign": self.callsign_edit.text().strip(),
            "device_id": self.device_id_edit.text().strip(),
            "manufacturer": self.manufacturer_combo.currentText(),
            "model": self.model_combo.currentText(),
        }
        if self._explicit_dmr_id is not None:
            # During the asynchronous lookup currentData() is the placeholder None. Retain
            # a loaded explicit value in that interval so the saved snapshot is stable.
            selected = self.dmr_id_combo.currentData()
            result["dmr_id"] = int(selected) if selected else self._explicit_dmr_id
        ssid = _leading_digits(self.aprs_ssid_edit.currentText())
        if ssid:
            result["aprs_ssid"] = ssid
        if self.aprs_symbol_table_edit.text().strip():
            result["aprs_symbol_table"] = self.aprs_symbol_table_edit.text().strip()
        if self.aprs_symbol_code_edit.text().strip():
            result["aprs_symbol_code"] = self.aprs_symbol_code_edit.text().strip()
        # OpenGD77/Hytera have no digital-APRS-via-talkgroup concept at all (see
        # _refresh_models()) - never written for one, even if a stray override was set before
        # switching manufacturer.
        if self.manufacturer_combo.currentText() not in ("OpenGD77", "Hytera") and self.aprs_talkgroups_override.enabled():
            result["aprs_talkgroups"] = self.aprs_talkgroups_override.inner.values()
        # No "countries" key here at all - it lives entirely under "zones:" now (this
        # widget's own zones override, or the global Zonen tab if that's not set), edited in
        # ZonesEditor's "Laender (Positivliste)" section - see cpgen.py's own main().

        if self.generic_override.enabled():
            result["generic"] = self.generic_override.inner.values()
        if self.radiohorizon_device_override.enabled():
            result["radiohorizon_device"] = self.radiohorizon_device_override.inner.values()
        if self.radiohorizon_repeater_override.enabled():
            result["radiohorizon_repeater"] = self.radiohorizon_repeater_override.inner.values()
        result.update(self._orphaned_anytone_fields)

        if self.default_talkgroup_edit.text().strip():
            text = self.default_talkgroup_edit.text().strip()
            try:
                result["default_talkgroup"] = int(text)
            except ValueError:
                result["default_talkgroup"] = text

        zones_result: dict[str, Any] = {}
        if self.zones_override.enabled():
            # ``zones:`` deep-merges with global zones, so every local checkbox/list must
            # serialize its state rather than inheriting an omitted global value - including
            # an intentionally emptied local geo_zones/hotspot_zones/dok_zones/
            # dok_distrikt_zones list, which must override the global list to nothing rather
            # than silently falling back to it (config._deep_merge() only replaces a key the
            # override dict actually contains).
            zones_result.update(
                self.zones_override.inner.values(include_false_booleans=True, include_empty_lists=True)
            )
        # roaming_zone_names/roaming_clusters (self.roaming_zones_editor, NOT nested inside
        # zones_override - see its own __init__ comment) are independently overridable per
        # codeplug EVEN WHILE geo_zones itself stays fully inherited from global - explicitly
        # requested (see RoamingZonesEditor's own docstring): "wenn die geozonen im codeplug
        # global und die roamingzonen lokal sind, dann kommt die liste der roamingzonen von
        # global und die aktivierung als Roamingzone ist lokal". Merged in unconditionally
        # (whether or not zones_override itself is enabled) so a "zones:" mapping containing
        # ONLY these two keys still deep-merges cleanly onto the global one when the rest of
        # zones_override is off, replacing just the roaming selection and leaving geo_zones
        # (and everything else) to keep coming from global. Only actually written into
        # `result` at all if the operator made a real roaming selection - otherwise an
        # untouched codeplug keeps inheriting the global default (usually none) instead of
        # silently locking in "no roaming zones at all" forever.
        roaming_values = self.roaming_zones_editor.values()
        if any(roaming_values.values()):
            zones_result.update(roaming_values)
        if zones_result:
            result["zones"] = zones_result
        if self.contacts_override.enabled():
            result["contacts"] = self.contacts_override.inner.values()
        receive_group_list_override = self.receive_group_list_combo.currentData()
        if receive_group_list_override is not None:
            result["receive_group_list_enabled"] = receive_group_list_override
        if self.talkgroups_override.enabled():
            result["talkgroups"] = self.talkgroups_override.inner.values()
        if self.manual_channels_override.enabled():
            result["manual_channels"] = self.manual_channels_override.inner.values()
        return result

    def set_values(self, entry: dict[str, Any]) -> None:
        self.callsign_edit.setText(str(entry.get("callsign", "")))
        self.device_id_edit.setText(str(entry.get("device_id", "")))
        manufacturer = entry.get("manufacturer", "Anytone")
        if manufacturer in MANUFACTURERS:
            self.manufacturer_combo.setCurrentText(manufacturer)
        self._refresh_models(self.manufacturer_combo.currentText())
        model = str(entry.get("model", ""))
        if model and manufacturer == "Hytera":
            # An old saved "PD755" (from before the VHF/UHF split - see hytera.py's own
            # module docstring) would otherwise leave the combo silently showing whichever
            # item happens to be first, looking selected while the real stored value stays
            # invalid - see hytera.resolve_model_name()'s own docstring.
            import hytera

            model = hytera.resolve_model_name(model)
        if model:
            self.model_combo.setCurrentText(model)
        stored_dmr_id = entry.get("dmr_id")
        self._explicit_dmr_id = int(stored_dmr_id) if stored_dmr_id else None
        self._dmr_id_callsign = self.callsign_edit.text().strip()
        self._refresh_dmr_id_options(preferred=self._explicit_dmr_id)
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

        # Migration: an old per-codeplug override had these 3 fields flat on the entry
        # itself (bucketed by config.py's own codeplugs() into backend_overrides regardless -
        # AnytoneConfig/OpenGD77Config still both declare the same field names, so this
        # would even still work without migrating, just invisibly to the GUI). A new-style
        # nested "generic:" sub-key (if present) always wins over any leftover flat ones.
        generic_entry = entry.get("generic")
        if generic_entry is None and any(key in entry for key in _GENERIC_FIELD_NAMES):
            generic_entry = {key: entry[key] for key in _GENERIC_FIELD_NAMES if key in entry}
        if generic_entry:
            self.generic_override.set_enabled(True)
            self.generic_override.inner.set_values(generic_entry)
        radiohorizon_device_entry = entry.get("radiohorizon_device")
        if radiohorizon_device_entry:
            self.radiohorizon_device_override.set_enabled(True)
            self.radiohorizon_device_override.inner.set_values(radiohorizon_device_entry)
        radiohorizon_repeater_entry = entry.get("radiohorizon_repeater")
        if radiohorizon_repeater_entry:
            self.radiohorizon_repeater_override.set_enabled(True)
            self.radiohorizon_repeater_override.inner.set_values(radiohorizon_repeater_entry)
        # latitude/longitude have no GUI field at all (AnyTone-only, YAML-only) - preserved
        # as-is so a save doesn't silently drop them if this specific codeplug entry
        # happens to still set one.
        self._orphaned_anytone_fields = {
            key: entry[key]
            for key in ("latitude", "longitude")
            if key in entry
        }

        default_talkgroup = entry.get("default_talkgroup")
        self.default_talkgroup_edit.setText(str(default_talkgroup) if default_talkgroup is not None else "")

        # Applied BEFORE zones_override below, not after (unlike contacts/talkgroups) -
        # (re-)enabling manual_channels_override here can itself trigger
        # zones_override.inner.set_manual_channels_available() (via manual_channels_
        # override.inner's own `changed` signal - see CodeplugWidget's own __init__ wiring),
        # which force-unchecks manual_channels_zone_check while manual channels are
        # momentarily unavailable (e.g. between set_enabled(True)'s own
        # _show_global_values() call and this line actually setting the real saved list).
        # Settling that BEFORE zones_override.inner.set_values() applies zones_entry's own
        # saved "manual_channels_zone" state means that later call is never clobbered by an
        # intermediate, momentarily-wrong availability update - confirmed live: the reverse
        # order silently reverted a saved "manual_channels_zone: true" back to unchecked on
        # every reload.
        if "manual_channels" in entry:
            self.manual_channels_override.set_enabled(True)
            self.manual_channels_override.inner.set_values(entry.get("manual_channels") or [])

        # "zones:" may contain a real override (geo_zones/countries/... - re-check the
        # override box) and/or just a local roaming-only selection on top of an otherwise
        # still-inherited geo_zones/dok_zones/dok_distrikt_zones list (see RoamingZonesEditor's
        # own docstring) - only the former should visibly re-check "Eigene Zonen-Einstellung".
        zones_entry = _migrate_dok_zone_keys(entry.get("zones") or {})
        _roaming_only_zone_keys = {
            "roaming_zone_names", "roaming_dok_zones", "roaming_distrikt_zones",
            "gps_roaming_zone_names", "gps_roaming_dok_zones", "gps_roaming_distrikt_zones",
            "scan_zone_names", "scan_dok_zones", "scan_distrikt_zones",
            "roaming_clusters",
        }
        has_real_zones_override = bool(set(zones_entry) - _roaming_only_zone_keys)
        if has_real_zones_override:
            self.zones_override.set_enabled(True)
            self.zones_override.inner.set_values(zones_entry)
        else:
            self.zones_override.set_enabled(False)
        # self.roaming_zones_editor is CodeplugWidget's own separate instance (not the inner
        # ZonesEditor's, which has none - see zones_override's own construction comment), so
        # its own roaming selection is always applied here regardless of which branch above
        # ran - by this point self.zones_override.inner.geo_zones_editor's own `changed`
        # signal has already refreshed its geo-zone name checklist to match (real local list,
        # or inherited-global, whichever applies now). Legacy inline "roaming_zone": true
        # entries (only possible in the real-override branch, since only a genuinely local
        # geo_zones list can carry them) are folded in the same way ZonesEditor.set_values()
        # does for the global tab - see its own comment.
        legacy_inline_roaming = [
            str(z.get("name", "")) for z in (zones_entry.get("geo_zones") or []) if z.get("roaming_zone")
        ]
        self.roaming_zones_editor.set_values(
            {
                "roaming_zone_names": list(
                    set(zones_entry.get("roaming_zone_names") or []) | set(legacy_inline_roaming)
                ),
                "roaming_dok_zones": zones_entry.get("roaming_dok_zones") or [],
                "roaming_distrikt_zones": zones_entry.get("roaming_distrikt_zones") or [],
                "gps_roaming_zone_names": zones_entry.get("gps_roaming_zone_names") or [],
                "gps_roaming_dok_zones": zones_entry.get("gps_roaming_dok_zones") or [],
                "gps_roaming_distrikt_zones": zones_entry.get("gps_roaming_distrikt_zones") or [],
                "scan_zone_names": zones_entry.get("scan_zone_names") or [],
                "scan_dok_zones": zones_entry.get("scan_dok_zones") or [],
                "scan_distrikt_zones": zones_entry.get("scan_distrikt_zones") or [],
                "roaming_clusters": zones_entry.get("roaming_clusters") or [],
            }
        )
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
        receive_group_list_index = self.receive_group_list_combo.findData(entry.get("receive_group_list_enabled"))
        self.receive_group_list_combo.setCurrentIndex(max(0, receive_group_list_index))
        if "talkgroups" in entry:
            self.talkgroups_override.set_enabled(True)
            self.talkgroups_override.inner.set_values(entry.get("talkgroups") or [])


class _PrebuildProgressDialog(QDialog):
    """Small modal window, centered over the main window, shown while the codeplug tabs are
    being built one after the other (see CodeplugsEditor._prebuild_all())."""

    def __init__(self, parent: QWidget | None, total: int):
        super().__init__(parent)
        self.setWindowTitle(tr("Codeplugs werden vorbereitet"))
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        # No close button: the wait is short and must not be interrupted half-way.
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.CustomizeWindowHint | Qt.WindowType.WindowTitleHint
        )
        layout = QVBoxLayout(self)
        self._label = QLabel(tr("Codeplug-Tabs werden vorbereitet …"))
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._label)
        self._bar = QProgressBar()
        self._bar.setRange(0, max(total, 1))
        self._bar.setMinimumWidth(420)
        self._bar.setMinimumHeight(24)
        self._bar.setFormat("%v / %m")
        layout.addWidget(self._bar)
        self._detail = QLabel("")
        self._detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._detail.setStyleSheet("color: #666666;")
        layout.addWidget(self._detail)
        hint = QLabel(tr("Danach lässt sich zwischen den Codeplugs ohne Wartezeit umschalten."))
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: #666666;")
        layout.addWidget(hint)
        self.adjustSize()
        if parent is not None:
            center = parent.geometry().center()
            self.move(center.x() - self.width() // 2, center.y() - self.height() // 2)

    def set_progress(self, done: int, total: int, current_title: str) -> None:
        self._bar.setRange(0, max(total, 1))
        self._bar.setValue(done)
        self._detail.setText(current_title)


class _LazyCodeplugPage(QWidget):
    """Placeholder page of one codeplug tab: holds the raw config entry and builds the real
    (expensive) CodeplugWidget only when the page is first shown - see CodeplugsEditor."""

    def __init__(self, editor: "CodeplugsEditor", entry: dict[str, Any]):
        super().__init__()
        self.editor = editor
        self.entry: dict[str, Any] | None = entry
        self.widget: "CodeplugWidget | None" = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.editor._build_page(self)


class CodeplugsEditor(QWidget):
    """QTabWidget of CodeplugWidget instances, one per "codeplugs:" entry, with Add/Remove.
    `full_config_provider` (set by MainWindow after construction, since it needs
    self.collect - not available yet at CodeplugsEditor's own __init__ time) is threaded
    into every tab's own channels_map_panel, so each can resolve its own zone_filters/
    manufacturer settings against the live, whole (possibly still-unsaved) config.

    `global_section_widgets` (also set by MainWindow after construction, same reason) maps
    each per-codeplug OverridableSection's own key ("zones"/"contacts"/"talkgroups"/
    "aprs_talkgroups"/"generic"/"radiohorizon_device"/"radiohorizon_repeater") to the
    matching global tab widget instance
    (e.g. MainWindow.zones_tab) - threaded into every tab's own override sections so their
    "Globale Einstellungen in diesen codeplug kopieren (überschreibt im Codeplug vorhandene Einstellungen)" button (see OverridableSection.configure()) has
    something to copy from."""

    # Emitted whenever one tab's own channels_map_panel finishes a build (see
    # CodeplugChannelsMapPanel.configure()'s stats_callback) - (codeplug name, stats dict,
    # see _codeplug_stats()) rather than a tab index, since an index can shift under a
    # background computation still in flight (a tab added/removed/reordered meanwhile) -
    # MainWindow's own status bar matches back onto whichever codeplug currently has that
    # name, if any. current_names() is the companion query for "which names exist right now".
    stats_updated = Signal(str, dict)
    # Emitted whenever the tab list's own set of names could have changed (
    # added, removed,
    # or renamed via callsign_edit/device_id_edit) - MainWindow's status bar uses this to
    # keep its own placeholder list in sync, dropping a since-removed codeplug's entry and
    # picking up a new one immediately, without waiting for that codeplug's own first build.
    names_changed = Signal(list)
    # Emitted by a codeplug tab's own context menu ("Nur diesen Codeplug erzeugen") with
    # that codeplug's own "<callsign>-<device_id>" name - MainWindow connects this straight
    # to _generate_codeplugs(only=...), same save-prompt/GenerationDialog flow as the
    # "Codeplugs generieren" menu/toolbar action, just scoped to one codeplug.
    generate_requested = Signal(str)
    # Asks MainWindow to validate the saved/generated state before using the same PDF
    # worker as the generated-codeplug viewer's Actions tab.
    pdf_requested = Signal(str)
    # Emitted by the same context menu's "Diesen Codeplug anschauen" - MainWindow connects
    # this to _view_one_codeplug(), which opens a CodeplugViewerDialog scoped to just this
    # one codeplug's own already-generated output directory (default_output_dir()/name), or
    # tells the operator it hasn't been generated yet. Purely a read of whatever's already on
    # disk - unlike generate_requested, never touches self.current_path/is_dirty() at all.
    view_requested = Signal(str)
    # (raw config entry, values() of the freshly built widget) when building a tab lazily
    # normalized the entry (defaults filled in, ...) - MainWindow patches its dirty-tracking
    # snapshot with it so merely opening a tab never makes the form look modified.
    entry_normalized = Signal(dict, dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        import radiohorizon

        self._loading = False
        self.full_config_provider: Callable[[], dict[str, Any]] | None = None
        self.global_section_widgets: dict[str, Any] = {}
        self._radio_height_presets = dict(
            radiohorizon.DEFAULT_RADIO_ANTENNA_HEIGHT_PRESETS_M
        )
        self._expert_mode = True
        self.tabs = QTabWidget()
        _disable_tab_wheel_scroll(self.tabs)
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self._on_tab_close_requested)
        self.tabs.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(self._show_tab_context_menu)
        # The currently selected codeplug's own tab label in bold - plain QSS rather than a
        # currentChanged handler toggling fonts by hand, since QTabBar::tab:selected already
        # tracks the actual selection on its own (tab add/remove/reorder, keyboard
        # navigation, ...) with no separate state to keep in sync.
        self.tabs.setStyleSheet("QTabBar::tab:selected { font-weight: bold; }")

        add_btn = QPushButton(tr("+ Neuer Codeplug"))
        add_btn.clicked.connect(lambda: self._add_tab({}))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(add_btn)
        layout.addWidget(self.tabs)

    def _widget(self, index: int) -> CodeplugWidget:
        """The real CodeplugWidget of tab `index`, building it first if it is still a lazy
        placeholder (costs a moment - prefer _values_at() when only data is needed)."""
        page = cast(_LazyCodeplugPage, self.tabs.widget(index))
        self._build_page(page)
        return cast(CodeplugWidget, page.widget)

    def _values_at(self, index: int) -> dict[str, Any]:
        """values() of tab `index` without forcing it to be built: the raw entry while it
        is still a placeholder."""
        page = cast(_LazyCodeplugPage, self.tabs.widget(index))
        if page.widget is not None:
            return page.widget.values()
        return copy.deepcopy(page.entry or {})

    def device_ids(self) -> set[str]:
        return {str(self._values_at(i).get("device_id") or "").strip() for i in range(self.tabs.count())}

    def _tab_title(self, entry: dict[str, Any]) -> str:
        callsign = entry.get("callsign") or "?"
        device_id = entry.get("device_id") or "?"
        return f"{callsign}-{device_id}"

    def _edit_map_zone(self, widget: CodeplugWidget, name: str) -> None:
        zones = widget.zones_override.inner if widget.zones_override.enabled() else self.global_section_widgets.get("zones")
        if isinstance(zones, ZonesEditor):
            zones.geo_zones_editor.edit_named_zone(name)

    def _global_section_values(self, key: str) -> dict[str, Any]:
        widget = self.global_section_widgets.get(key)
        return widget.values() if widget is not None else {}

    def _add_tab(self, entry: dict[str, Any], insert_at: int | None = None) -> _LazyCodeplugPage:
        page = _LazyCodeplugPage(self, copy.deepcopy(entry))
        if insert_at is None:
            self.tabs.addTab(page, self._tab_title(entry))
        else:
            self.tabs.insertTab(insert_at, page, self._tab_title(entry))
        if not self._loading:
            self.tabs.setCurrentWidget(page)
        if not entry:
            self._build_page(page)  # brand-new codeplug: shown right away, build now
        self.names_changed.emit(self.current_names())
        return page

    def _build_page(self, page: _LazyCodeplugPage) -> None:
        if page.widget is not None:
            return
        entry = page.entry or {}
        widget = CodeplugWidget()
        widget.radiohorizon_device_override.inner.set_height_presets(
            self._radio_height_presets
        )
        widget.set_expert_mode(self._expert_mode)
        widget.channels_map_panel.configure(
            config_provider=lambda: (self.full_config_provider() if self.full_config_provider else {}),
            match_provider=lambda p=page: self.tabs.indexOf(p),
            stats_callback=lambda stats, w=widget: self.stats_updated.emit(self._tab_title(w.values()), stats),
        )
        widget.aprs_talkgroups_override.configure(lambda: self._global_section_values("aprs_talkgroups"))
        widget.generic_override.configure(lambda: self._global_section_values("generic"))
        widget.radiohorizon_device_override.configure(
            lambda: self._global_section_values("radiohorizon_device")
        )
        widget.radiohorizon_repeater_override.configure(
            lambda: self._global_section_values("radiohorizon_repeater")
        )
        widget.zones_override.configure(lambda: self._global_section_values("zones"))
        widget.channels_map_panel.edit_zone = lambda name: self._edit_map_zone(widget, name)
        widget.contacts_override.configure(lambda: self._global_section_values("contacts"))
        widget.talkgroups_override.configure(lambda: self._global_section_values("talkgroups"))
        widget.manual_channels_override.configure(lambda: self._global_section_values("manual_channels"))
        if entry:
            widget.set_values(entry)
        else:
            # A brand-new codeplug ("+ Neuer Codeplug", not a config load or _clone_tab()'s
            # own already-configured copy - both pass a non-empty entry) has nothing set
            # yet - explicitly requested to jump straight to "Codeplug-Einstellungen"
            # instead of CodeplugWidget's own "Zonen" default, which assumes there's
            # already something to look at there.
            widget.section_tabs.setCurrentWidget(widget.identity_page)
        page.layout().addWidget(widget)
        page.widget = widget
        widget._refresh_section_tabs_layout()
        for edit in (widget.callsign_edit, widget.device_id_edit):
            edit.textChanged.connect(lambda _=None, p=page: self._retitle(p))
        if entry:
            built = widget.values()
            if built != entry:
                self.entry_normalized.emit(entry, built)
        page.entry = None

    def set_radio_height_presets(self, presets: dict[str, float]) -> None:
        self._radio_height_presets = dict(presets)
        for index in range(self.tabs.count()):
            page = cast(_LazyCodeplugPage, self.tabs.widget(index))
            if page.widget is not None:  # unbuilt pages pick the presets up when built
                page.widget.radiohorizon_device_override.inner.set_height_presets(
                    self._radio_height_presets
                )

    def _next_clone_device_id(self, source_id: str) -> str:
        """Return a display-safe device ID distinct from every current tab.

        The callsign remains deliberately unchanged when cloning: the new device ID is the
        identity difference needed by config/codeplug output paths, and ``-2``/``-3`` is
        easy to recognize and edit before saving.
        """
        base = source_id.strip() or "Kopie"
        existing = self.device_ids()
        suffix = 2
        while f"{base}-{suffix}" in existing:
            suffix += 1
        return f"{base}-{suffix}"

    def _clone_tab(self, index: int) -> None:
        clone = self._values_at(index)
        clone["device_id"] = self._next_clone_device_id(str(clone.get("device_id", "")))
        self._add_tab(clone, insert_at=index + 1)

    def _show_tab_context_menu(self, position) -> None:
        index = self.tabs.tabBar().tabAt(position)
        if index < 0:
            return
        menu = QMenu(self)
        generate_action = menu.addAction(tr("Nur diesen Codeplug erzeugen"))
        pdf_action = menu.addAction(tr("PDF-Dokumentation anzeigen"))
        view_action = menu.addAction(tr("Diesen Codeplug anschauen"))
        clone_action = menu.addAction(tr("Codeplug klonen"))
        delete_action = menu.addAction(tr("Codeplug löschen"))
        action = menu.exec(self.tabs.tabBar().mapToGlobal(position))
        if action is generate_action:
            self.generate_requested.emit(self._tab_title(self._values_at(index)))
        elif action is pdf_action:
            self.pdf_requested.emit(self._tab_title(self._values_at(index)))
        elif action is view_action:
            self.view_requested.emit(self._tab_title(self._values_at(index)))
        elif action is clone_action:
            self._clone_tab(index)
        elif action is delete_action:
            self._on_tab_close_requested(index)

    def _retitle(self, page: _LazyCodeplugPage) -> None:
        index = self.tabs.indexOf(page)
        if index >= 0:
            self.tabs.setTabText(index, self._tab_title(self._values_at(index)))
        self.names_changed.emit(self.current_names())

    def current_names(self) -> list[str]:
        """Every current tab's own "<callsign>-<device_id>" name, in display order - see
        stats_updated's own docstring for why names, not indexes, identify a codeplug here."""
        return [self._tab_title(self._values_at(i)) for i in range(self.tabs.count())]

    def show_codeplug(self, name: str) -> bool:
        """Switches to the tab whose current name matches `name` - used by MainWindow's
        status bar to jump to a codeplug's own settings when its status entry is clicked.
        Returns whether a match was actually found (a stale/renamed name from before a
        config reload wouldn't be, harmlessly - the caller just has nothing to switch to)."""
        for index in range(self.tabs.count()):
            if self._tab_title(self._values_at(index)) == name:
                self.tabs.setCurrentIndex(index)
                return True
        return False

    def _on_tab_close_requested(self, index: int) -> None:
        """The "x" on a codeplug tab, clicked by the user - unlike set_values()'s own
        _remove_tab() calls (clearing every tab to repopulate from a freshly loaded
        config, never something to confirm), this discards a real, possibly-unsaved
        codeplug entry, so it asks first. Defaults to "Behalten" (Keep) - Enter/Escape/
        closing the message box all resolve to that, not to deleting anything.

        If this codeplug was already generated (see default_output_dir()), its own output
        files directory and zip are also offered for deletion - listed explicitly in the
        confirmation text before anything happens, same "show what will be destroyed, then
        ask" pattern as everywhere else destructive. `files_dir`/`zip_path` are computed
        with the exact same convention cpgen.py's own main() uses: base_dir / codeplug.name
        for the files directory, base_dir / "<name>.zip" for the zip."""
        values = self._values_at(index)
        name = self._tab_title(values)
        output_dir = default_output_dir()
        files_dir = output_dir / name
        zip_path = output_dir / f"{name}.zip"
        existing_paths = [path for path in (files_dir, zip_path) if path.exists()]

        box = QMessageBox(self)
        box.setWindowTitle(tr("Codeplug entfernen"))
        text = tr('Wirklich löschen? "{name}" wird aus der Konfiguration entfernt.').format(name=name)
        if existing_paths:
            listing = "\n".join(f"  - {path}" for path in existing_paths)
            text += "\n\n" + tr(
                "Diese bereits erzeugten Dateien werden dabei ebenfalls gelöscht:\n{listing}"
            ).format(listing=listing)
        box.setText(text)
        delete_btn = box.addButton(tr("Löschen"), QMessageBox.ButtonRole.DestructiveRole)
        keep_btn = box.addButton(tr("Behalten"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep_btn)
        box.exec()
        if box.clickedButton() is not delete_btn:
            return
        self._remove_tab(index)
        for path in existing_paths:
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            except OSError as exc:
                QMessageBox.warning(self, tr("Löschen fehlgeschlagen"), f"{path}:\n{exc}")

    def _remove_tab(self, index: int) -> None:
        widget = self.tabs.widget(index)
        self.tabs.removeTab(index)
        if widget:
            widget.deleteLater()
        self.names_changed.emit(self.current_names())

    def values(self) -> list[dict[str, Any]]:
        return [self._values_at(i) for i in range(self.tabs.count())]

    def set_values(self, entries: list[dict[str, Any]]) -> None:
        while self.tabs.count():
            self._remove_tab(0)
        # Tabs are only placeholders until first shown (see _LazyCodeplugPage), so loading a
        # config with many codeplugs stays fast; the last tab ends up current as before.
        self._loading = True
        try:
            for entry in entries:
                self._add_tab(entry)
        finally:
            self._loading = False
        if self.tabs.count():
            self.tabs.setCurrentIndex(self.tabs.count() - 1)
        self._prebuild_generation = getattr(self, "_prebuild_generation", 0) + 1
        generation = self._prebuild_generation
        # Runs once the event loop is going (i.e. after the main window is shown).
        QTimer.singleShot(0, lambda: self._prebuild_all(generation))

    def _prebuild_all(self, generation: int) -> None:
        """After loading a config: the visible tab is built first (so it appears at once), then
        every other tab is built back to back while a modal progress window blocks the
        interface - one short, clearly visible wait instead of a stutter per tab switch."""
        if generation != getattr(self, "_prebuild_generation", 0):
            return  # a newer load superseded this one
        total = self.tabs.count()
        if not total:
            return
        current = self.tabs.currentIndex()
        if current >= 0:
            self._build_page(cast(_LazyCodeplugPage, self.tabs.widget(current)))
        pending = [
            index for index in range(total)
            if cast(_LazyCodeplugPage, self.tabs.widget(index)).widget is None
        ]
        if not pending:
            return
        pending.sort(key=lambda i: (abs(i - current), i))  # nearest to the current tab first
        dialog = _PrebuildProgressDialog(self.window(), total)
        dialog.show()
        try:
            for done, index in enumerate(pending, start=total - len(pending)):
                if generation != getattr(self, "_prebuild_generation", 0):
                    break
                page = cast(_LazyCodeplugPage, self.tabs.widget(index))
                dialog.set_progress(done, total, self._tab_title(page.entry or {}))
                QApplication.processEvents()  # repaint the window BEFORE the blocking build
                self._build_page(page)
            dialog.set_progress(total, total, "")
        finally:
            dialog.close()
            dialog.deleteLater()

    def set_expert_mode(self, enabled: bool) -> None:
        self._expert_mode = enabled
        for i in range(self.tabs.count()):
            page = cast(_LazyCodeplugPage, self.tabs.widget(i))
            if page.widget is not None:  # unbuilt pages apply it when built
                page.widget.set_expert_mode(enabled)


# --------------------------------------------------------------------------------------
# General settings tab
# --------------------------------------------------------------------------------------


class RadioStationSettingsWidget(QWidget):
    """Editable transmitter/link-budget endpoint used by GeneralTab and Radio Horizon."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.box = QGroupBox(title)
        self.power_mode = QComboBox()
        self.power_mode.addItem("EIRP", "eirp")
        self.power_mode.addItem("ERP", "erp")
        self.power_mode.addItem(tr("Sender + Kabel + Antenne"), "components")
        self.power_w = QDoubleSpinBox()
        self.power_w.setRange(0.01, 10_000.0)
        self.power_w.setDecimals(2)
        self.power_w.setSuffix(" W")
        self.cable_loss_db = QDoubleSpinBox()
        self.cable_loss_db.setRange(0.0, 100.0)
        self.cable_loss_db.setDecimals(2)
        self.cable_loss_db.setSuffix(" dB")
        self.antenna_gain_dbi = QDoubleSpinBox()
        self.antenna_gain_dbi.setRange(-30.0, 50.0)
        self.antenna_gain_dbi.setDecimals(2)
        self.antenna_gain_dbi.setSuffix(" dBi")
        self.receiver_sensitivity_dbm = QDoubleSpinBox()
        self.receiver_sensitivity_dbm.setRange(-160.0, -40.0)
        self.receiver_sensitivity_dbm.setDecimals(1)
        self.receiver_sensitivity_dbm.setSuffix(" dBm")
        self.effective_power_label = QLabel()
        form = QFormLayout(self.box)
        form.addRow(tr("Leistungsangabe:"), self.power_mode)
        form.addRow(tr("Leistung:"), self.power_w)
        form.addRow(tr("Kabelverlust:"), self.cable_loss_db)
        form.addRow(tr("Antennengewinn:"), self.antenna_gain_dbi)
        form.addRow(tr("Abgeleitete Leistung:"), self.effective_power_label)
        form.addRow(tr("Empfängerempfindlichkeit:"), self.receiver_sensitivity_dbm)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.box)
        self.power_mode.currentIndexChanged.connect(self._update_mode)
        self.power_w.valueChanged.connect(self._update_effective_power)
        self.cable_loss_db.valueChanged.connect(self._update_effective_power)
        self.antenna_gain_dbi.valueChanged.connect(self._update_effective_power)

    def _update_mode(self) -> None:
        components = self.power_mode.currentData() == "components"
        self.cable_loss_db.setEnabled(components)
        self.antenna_gain_dbi.setEnabled(components)
        self.effective_power_label.setVisible(components)
        label = self.box.layout().labelForField(self.effective_power_label)
        if label is not None:
            label.setVisible(components)
        self._update_effective_power()

    def _update_effective_power(self) -> None:
        if self.power_mode.currentData() != "components":
            return
        station = self.station()
        self.effective_power_label.setText(
            f"ERP: {station.erp_w():.2f} W · EIRP: {station.eirp_w():.2f} W"
        )

    def set_station(self, station) -> None:
        index = self.power_mode.findData(station.power_mode)
        self.power_mode.setCurrentIndex(max(0, index))
        self.power_w.setValue(station.power_w)
        self.cable_loss_db.setValue(station.cable_loss_db)
        self.antenna_gain_dbi.setValue(station.antenna_gain_dbi)
        self.receiver_sensitivity_dbm.setValue(station.receiver_sensitivity_dbm)
        self._update_mode()

    def values(self) -> dict[str, Any]:
        return {
            "power_mode": self.power_mode.currentData(),
            "power_w": self.power_w.value(),
            "cable_loss_db": self.cable_loss_db.value(),
            "antenna_gain_dbi": self.antenna_gain_dbi.value(),
            "receiver_sensitivity_dbm": self.receiver_sensitivity_dbm.value(),
        }

    def station(self):
        import radiohorizon
        return radiohorizon.RadioStation(**self.values())


def _radio_station_from_config(data: dict[str, Any], default):
    import radiohorizon
    return radiohorizon.RadioStation(
        power_mode=data.get("power_mode", default.power_mode),
        power_w=float(data.get("power_w", default.power_w)),
        cable_loss_db=float(data.get("cable_loss_db", default.cable_loss_db)),
        antenna_gain_dbi=float(data.get("antenna_gain_dbi", default.antenna_gain_dbi)),
        receiver_sensitivity_dbm=float(
            data.get("receiver_sensitivity_dbm", default.receiver_sensitivity_dbm)
        ),
    )


def _radiohorizon_device_defaults(config_values: dict[str, Any]) -> dict[str, Any]:
    configured = config_values.get("radiohorizon_device")
    if configured is not None:
        return dict(configured or {})
    legacy = config_values.get("radiohorizon") or {}
    return {
        "antenna_height_preset": legacy.get("radio_antenna_height_preset", "handheld"),
        "antenna_height_m": legacy.get("radio_antenna_height_m", 2.0),
        "station": dict(legacy.get("radio") or {}),
    }


class RadioHorizonDeviceSettingsEditor(QWidget):
    """Radio-side link-budget assumptions shared globally or overridden per codeplug."""

    def __init__(self, parent=None, height_presets: dict[str, float] | None = None):
        super().__init__(parent)
        import radiohorizon

        self.height_preset = QComboBox()
        self._height_presets: dict[str, float] = {}
        self.set_height_presets(
            height_presets or radiohorizon.DEFAULT_RADIO_ANTENNA_HEIGHT_PRESETS_M
        )
        self.station_widget = RadioStationSettingsWidget(tr("Funkgerät"))
        self.station_widget.set_station(radiohorizon.HANDHELD_PRESET)

        preset_row = QHBoxLayout()
        for label, preset, height_type in (
            ("Hand 5 W / 0 dB / 40 cm", radiohorizon.HANDHELD_PRESET, "handheld"),
            ("Auto 20 W / 3 m RG58 / 1 m", radiohorizon.MOBILE_PRESET, "mobile"),
            ("Fest 50 W / 10 m Low Loss / 6 dBi", radiohorizon.FIXED_PRESET, "roof"),
        ):
            button = QPushButton(tr(label))
            button.clicked.connect(
                lambda _checked=False, p=preset, h=height_type: self._apply_preset(p, h)
            )
            preset_row.addWidget(button)

        form = QFormLayout()
        form.addRow(tr("Antennenhöhe über Grund:"), self.height_preset)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(form)
        layout.addWidget(self.station_widget)
        layout.addLayout(preset_row)

    def _apply_preset(self, station, height_type: str) -> None:
        self.station_widget.set_station(station)
        index = self.height_preset.findData(height_type)
        if index >= 0:
            self.height_preset.setCurrentIndex(index)

    def set_height_presets(self, presets: dict[str, float]) -> None:
        labels = {
            "handheld": tr("Handfunkgerät"), "mobile": tr("Autofunkgerät"),
            "balcony": tr("Balkon"), "roof": tr("Dach"),
        }
        current = self.height_preset.currentData()
        self._height_presets = {str(key): float(value) for key, value in presets.items()}
        self.height_preset.clear()
        for key, height in self._height_presets.items():
            base = labels.get(key)
            if base is None and key.startswith("mast_"):
                base = tr("Mast")
            if base is None:
                base = key.replace("_", " ")
            self.height_preset.addItem(f"{base} ({height:g} m)", key)
        index = self.height_preset.findData(current)
        self.height_preset.setCurrentIndex(index if index >= 0 else 0)

    def values(self) -> dict[str, Any]:
        height_type = self.height_preset.currentData()
        return {
            "antenna_height_preset": height_type,
            "antenna_height_m": self._height_presets[height_type],
            "station": self.station_widget.values(),
        }

    def set_values(self, data: dict[str, Any]) -> None:
        import radiohorizon
        height = float(data.get("antenna_height_m", 2.0))
        height_type = str(data.get("antenna_height_preset") or "handheld")
        if height_type == "fixed":
            height_type = "roof"
        expected = self._height_presets.get(height_type)
        if expected is None:
            height_type = min(
                self._height_presets,
                key=lambda key: abs(self._height_presets[key] - height),
            )
        self.height_preset.setCurrentIndex(self.height_preset.findData(height_type))
        self.station_widget.set_station(
            _radio_station_from_config(data.get("station") or {}, radiohorizon.HANDHELD_PRESET)
        )


class RadioHorizonRepeaterSettingsEditor(QWidget):
    """Repeater-side height and link budget, reusable globally, per codeplug, and in-tool."""

    def __init__(self, parent=None):
        super().__init__(parent)
        import radiohorizon

        self.height_spin = QDoubleSpinBox()
        self.height_spin.setRange(0.1, 500.0)
        self.height_spin.setDecimals(1)
        self.height_spin.setSuffix(" m")
        self.station_widget = RadioStationSettingsWidget(tr("Relais"))
        self.station_widget.set_station(radiohorizon.REPEATER_PRESET)
        self.height_spin.setValue(20.0)
        preset_button = QPushButton(tr("Zurücksetzen auf Relais 15W ERP"))
        preset_button.clicked.connect(
            lambda: self.station_widget.set_station(radiohorizon.REPEATER_PRESET)
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        form.addRow(tr("Antennenhöhe über Grund:"), self.height_spin)
        layout.addLayout(form)
        layout.addWidget(self.station_widget)
        layout.addWidget(preset_button)

    def values(self) -> dict[str, Any]:
        return {"antenna_height_m": self.height_spin.value(), "station": self.station_widget.values()}

    def set_values(self, data: dict[str, Any]) -> None:
        import radiohorizon
        self.height_spin.setValue(float(data.get("antenna_height_m", 20.0)))
        self.station_widget.set_station(
            _radio_station_from_config(data.get("station") or {}, radiohorizon.REPEATER_PRESET)
        )


class RadioHorizonRepeaterWorker(_LowPriorityThread):
    fetched = Signal(list)
    failed = Signal(str)

    def __init__(self, cpgen_config, countries: list[str], parent=None):
        super().__init__(parent)
        self.cpgen_config = cpgen_config
        self.countries = countries
        # Checked between countries below - repeaters.build_country_repeaters() itself has
        # no cancel_event of its own (unlike radiohorizon_zones.select_repeaters_for_zone()),
        # so a country already in flight always finishes; only starting the NEXT one is
        # actually skipped. This thread itself is never hard-killed (DECISIONS.md #1).
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            all_repeaters = []
            for country in self.countries:
                if self._cancel_event.is_set():
                    return
                all_repeaters.extend(
                    repeaters.build_country_repeaters(
                        country,
                        self.cpgen_config.brandmeister_config(),
                        self.cpgen_config.repeaterbook_config(),
                        self.cpgen_config.repeatermap_config(),
                        self.cpgen_config.manual_channels_config(),
                    )
                )
            if self._cancel_event.is_set():
                return
            self.fetched.emit(all_repeaters)
        except Exception as exc:  # noqa: BLE001 - worker boundary
            self.failed.emit(str(exc))


class RadioHorizonWorker(_LowPriorityThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(
        self, point_a, point_b, station_a, station_b, frequency_mhz, dem_config,
        point_a_ground_location=None, parent=None,
    ):
        super().__init__(parent)
        self.args = (
            point_a, point_b, station_a, station_b, frequency_mhz, dem_config,
            point_a_ground_location,
        )

    def run(self) -> None:
        try:
            import copernicus_dem
            import radiohorizon
            (
                point_a, point_b, station_a, station_b, frequency_mhz, dem_config,
                point_a_ground_location,
            ) = self.args
            elevations = copernicus_dem.CopernicusDem(dem_config)
            ground_a_m = (
                elevations.elevation(*point_a_ground_location)
                if point_a_ground_location is not None else None
            )
            result = radiohorizon.calculate(
                point_a, point_b, station_a, station_b, frequency_mhz,
                elevations, ground_a_m=ground_a_m,
            )
            self.completed.emit(result)
        except Exception as exc:  # noqa: BLE001 - worker boundary reports the actionable error
            self.failed.emit(str(exc))


class RadioHorizonZoneWorker(_LowPriorityThread):
    progress = Signal(str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(
        self, zone_name, polygons, repeaters_in_scope, station_a, station_b,
        repeater_height_m, radio_height_m, dem_config, cache_dir,
        minimum_quality_percent, parent=None,
    ):
        super().__init__(parent)
        self.args = (
            zone_name, polygons, repeaters_in_scope, station_a, station_b,
            repeater_height_m, radio_height_m, dem_config, cache_dir,
            minimum_quality_percent,
        )
        # Same cooperative-cancellation mechanism CodeplugChannelsWorker already uses for
        # this exact function (see its own docstring) - this thread is never hard-killed
        # (DECISIONS.md #1); cancel() just makes select_repeaters_for_zone() itself notice
        # and raise ZoneCheckCancelled the next time it polls, caught below.
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        import radiohorizon_zones
        try:
            import copernicus_dem
            (
                zone_name, polygons, repeaters_in_scope, station_a, station_b,
                repeater_height_m, radio_height_m, dem_config, cache_dir,
                minimum_quality_percent,
            ) = self.args
            result = radiohorizon_zones.select_repeaters_for_zone(
                zone_name, polygons, repeaters_in_scope, station_a, station_b,
                repeater_height_m, radio_height_m, copernicus_dem.CopernicusDem(dem_config),
                cache_dir, minimum_quality_percent=minimum_quality_percent,
                progress=self.progress.emit, cancel_event=self._cancel_event,
            )
            self.completed.emit(result)
        except radiohorizon_zones.ZoneCheckCancelled:
            pass
        except Exception as exc:  # noqa: BLE001 - worker boundary
            self.failed.emit(str(exc))


class RadioHorizonHexGridWorker(_LowPriorityThread):
    """Computes the full per-cell coverage picture for ONE specific repeater against the
    currently selected zone's own complete H3 hex grid - explicitly requested, once a zone's
    repeaters have already been calculated and a repeater is then clicked: "anzeige aller
    kleinen sechsecke, nicht nur die, die tatsächlich berechnet wurden... es müssen ggf. mehr
    als für die Codeplugerzeugung berechnet werden" (select_repeaters_for_zone() itself stops
    evaluating a candidate's own cells the moment ONE reaches the configured quality, so the
    full picture for any one repeater has never been computed anywhere, cached or not - see
    its own docstring).

    Takes an already-resolved `cells` list (radiohorizon_zones.support_cells_for_polygons()
    for a zone scope, or .h3_cells_within_radius() for a whole-repeater-range scope - see
    RadioHorizonDialog._run_hex_grid_worker(), the single place either gets resolved, with
    whatever resolution - adaptive or manually overridden - currently applies) rather than a
    zone's own polygons directly, so this worker itself stays scope-agnostic; `scope_key` is
    an opaque identity string the caller compares its own current scope against once this
    reports back (zone name, or a repeater-range identity - see _hex_grid_completed()), reads
    already-cached path loss per cell via RepeaterPathLossEvaluator, and - for whatever's
    still missing - runs a single Rust prewarm job scoped to just this repeater and those
    missing cells (radiohorizon_zones.prewarm_repeater_cells_via_rust()) rather than
    computing anything live in Python (DECISIONS.md #230: only the Rust radiohorizon_precompute
    binary computes a link now). A cell still missing afterward (no Rust binary built, or a
    failed/cancelled run) is simply omitted from the result - the map then just doesn't draw
    a hexagon for it, same "best-effort, never fatal" treatment every other prewarm miss gets
    elsewhere in this module."""

    progress = Signal(str)
    completed = Signal(str, list)
    failed = Signal(str)

    def __init__(
        self, scope_key, cells, repeater, station_a, station_b,
        repeater_height_m, radio_height_m, dem_config, cache_dir,
        minimum_quality_percent, parent=None,
    ):
        super().__init__(parent)
        self.args = (
            scope_key, cells, repeater, station_a, station_b,
            repeater_height_m, radio_height_m, dem_config, cache_dir,
            minimum_quality_percent,
        )
        # Passed into prewarm_repeater_cells_via_rust() below, which threads it down into
        # radiohorizon_precompute.run_rust_jobs_managed() - checked while the Rust worker
        # runs, unlike select_repeaters_for_zone()'s own cancel_event this doesn't raise, it
        # just stops early and returns, so run() below explicitly checks it afterward instead
        # of relying on an exception. This thread is never hard-killed (DECISIONS.md #1).
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            import h3
            import copernicus_dem
            import radiohorizon_zones
            (
                scope_key, cells, repeater, station_a, station_b,
                repeater_height_m, radio_height_m, dem_config, cache_dir,
                minimum_quality_percent,
            ) = self.args
            if self._cancel_event.is_set():
                return
            elevations = copernicus_dem.CopernicusDem(dem_config)
            evaluator = radiohorizon_zones.RepeaterPathLossEvaluator(
                repeater, repeater_height_m, radio_height_m, elevations, cache_dir,
            )

            def read_cells(cells_to_read):
                found = {}
                still_missing = []
                for cell in cells_to_read:
                    try:
                        path_loss_db, _cache_hit = evaluator.path_loss_db(cell)
                        found[cell.cell_id] = path_loss_db
                    except radiohorizon_zones.MissingPathLossCacheError:
                        still_missing.append(cell)
                return found, still_missing

            path_loss_by_cell, missing = read_cells(cells)
            if missing:
                self.progress.emit(
                    f"{repeater.callsign}: {len(missing)} von {len(cells)} Sechsecken noch "
                    "nicht berechnet - starte Rust-Prewarm ..."
                )
                radiohorizon_zones.prewarm_repeater_cells_via_rust(
                    repeater, repeater_height_m, radio_height_m, missing, elevations, cache_dir,
                    progress=self.progress.emit, cancel_event=self._cancel_event,
                    phase_progress=lambda done, total, status: self.progress.emit(
                        f"{repeater.callsign}: {status} {done}/{total}"
                    ),
                )
                newly_found, missing = read_cells(missing)
                path_loss_by_cell.update(newly_found)
            evaluator.flush()
            if self._cancel_event.is_set():
                return

            repeater_tx_eirp_dbm = station_a.eirp_dbm()
            radio_rx_gain_db = station_b.receive_system_gain_db()
            radio_rx_sensitivity_dbm = station_b.receiver_sensitivity_dbm
            radio_tx_eirp_dbm = station_b.eirp_dbm()
            repeater_rx_gain_db = station_a.receive_system_gain_db()
            repeater_rx_sensitivity_dbm = station_a.receiver_sensitivity_dbm

            results = []
            for cell in cells:
                path_loss_db = path_loss_by_cell.get(cell.cell_id)
                if path_loss_db is None:
                    continue
                quality = radiohorizon_zones.reciprocal_quality_percent(
                    path_loss_db, repeater_tx_eirp_dbm, radio_rx_gain_db, radio_rx_sensitivity_dbm,
                    radio_tx_eirp_dbm, repeater_rx_gain_db, repeater_rx_sensitivity_dbm,
                )
                results.append({
                    "boundary": [[lat, lon] for lat, lon in h3.cell_to_boundary(cell.cell_id)],
                    "color": TerrainProfileWidget._quality_color(quality).name(),
                    "reachable": quality >= minimum_quality_percent,
                })
            if missing and self.progress:
                self.progress.emit(
                    f"{repeater.callsign}: {len(missing)} Sechsecke bleiben ohne Ergebnis "
                    "(kein Rust-Prewarm verfügbar oder Berechnung fehlgeschlagen)."
                )
            self.completed.emit(scope_key, results)
        except Exception as exc:  # noqa: BLE001 - worker boundary
            self.failed.emit(str(exc))


def _radiohorizon_zone_catalog(cpgen_config, definition_index: int, known_repeaters: list) -> list:
    import codeplug as codeplug_module
    import cpgen as cpgen_module
    import geoapi_world
    import radiohorizon_zones

    definitions = cpgen_config.codeplugs()
    if not (0 <= definition_index < len(definitions)):
        return []
    _backend, configured_codeplug = definitions[definition_index]
    filters = configured_codeplug.zone_filters
    candidates = codeplug_module._filter_repeaters(
        known_repeaters,
        filters.get("countries"), filters.get("bands"), filters.get("modes"), filters.get("networks"),
    )
    catalog = []
    resolved_geo = cpgen_module._resolve_geo_zones(
        filters.get("geo_zones") or [],
        geoapi_world.GeoApiWorld(cpgen_config.geoapi_world_config()),
        configured_codeplug.name,
    )
    for entry in resolved_geo:
        spec = codeplug_module._parse_geo_zone(entry)
        if not spec.enabled:
            continue
        scoped = codeplug_module._filter_repeaters(
            candidates, None, spec.bands, spec.modes, spec.networks
        )
        catalog.append((
            f"GEO: {spec.name}", radiohorizon_zones.geo_zone_polygons(spec), scoped,
            radiohorizon_zones.geo_zone_circle(spec),
        ))

    sites = list(_cached_ov_sites())
    _groups, cells, names, distrikte, _site_points = codeplug_module._dok_group_data([], sites, [])
    for dok in filters.get("dok_zones") or []:
        cell = cells.get(dok)
        if cell:
            catalog.append((f"DOK: {dok} {names.get(dok, '')}".strip(), [cell], candidates, None))
    for distrikt in filters.get("dok_distrikt_zones") or []:
        polygons = codeplug_module._merge_distrikt_cells([
            cell for dok, cell in cells.items() if cell and distrikte.get(dok) == distrikt
        ])
        if polygons:
            catalog.append((f"Distrikt: {distrikt}", polygons, candidates, None))
    return catalog


class RadioHorizonZoneCatalogWorker(_LowPriorityThread):
    completed = Signal(int, list)
    failed = Signal(int, str)

    def __init__(self, generation: int, cpgen_config, definition_index: int, known_repeaters: list, parent=None):
        super().__init__(parent)
        self.generation = generation
        self.args = (cpgen_config, definition_index, known_repeaters)

    def run(self) -> None:
        try:
            self.completed.emit(self.generation, _radiohorizon_zone_catalog(*self.args))
        except Exception as exc:  # noqa: BLE001 - worker boundary
            self.failed.emit(self.generation, str(exc))


# The nth Fresnel-zone radius is sqrt(n) times the 1st zone's own radius (the only one
# radiohorizon.TerrainSample.fresnel_radius_m actually stores) - a fixed geometric constant,
# not something requiring its own field/computation in radiohorizon.py.
SECOND_FRESNEL_RADIUS_FACTOR = 2 ** 0.5


class TerrainProfileWidget(QWidget):
    """Compact terrain/line-of-sight/first-Fresnel profile rendered without extra deps.
    The calculation's numeric results are worked directly into the chart as compact
    symbol-based annotations (a colored quality badge, ✓/✗ checkmarks, a clearance arrow
    drawn at the tightest point of the actual profile, per-endpoint dBm badges) instead
    of a separate results text panel - explicitly requested in place of that panel. Progress/
    status messages (repeater fetch, zone-scan streaming) used to go to RadioHorizonDialog's
    own result_text log below this widget - since removed (a busy popup replaced it, see
    RadioHorizonDialog._set_busy()); a genuine failure surfaces via QMessageBox instead.

    Point A (the repeater) is profile[0]/distance 0; point B (the radio) is
    profile[-1]/max distance - see RadioHorizonDialog._calculate(). The chart shows
    Funkgerät on the left and Relais on the right, so the x mapping in point() runs
    backwards against sample.distance_m to match; every drawing call below goes through
    that one point() function, so the flip only needs to happen in one place."""

    # Emitted with the fraction (0 at the repeater, 1 at the radio) along the path of the
    # profile sample nearest a click - see mousePressEvent(). RadioHorizonDialog connects this
    # to marking/zooming the map.
    point_clicked = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._result = None
        self._station_a = None
        self._station_b = None
        self._link_legend = QLabel(self)
        self._link_legend.setWordWrap(True)
        self._link_legend.setTextFormat(Qt.TextFormat.RichText)
        self._link_legend.setStyleSheet(
            "QLabel { background: rgba(255, 255, 255, 220); border: 1px solid #bdbdbd; "
            "padding: 3px; color: #222222; }"
        )
        self.setMinimumHeight(300)
        import radiohorizon
        self.setToolTip(
            tr("Beugung: {method}").format(method=radiohorizon.DIFFRACTION_METHOD_LABEL)
        )

    def set_result(self, result, station_a=None, station_b=None) -> None:
        self._result = result
        if station_a is not None:
            self._station_a = station_a
        if station_b is not None:
            self._station_b = station_b
        self._update_link_legend()
        self.update()

    def set_endpoint_parameters(self, station_a, station_b) -> None:
        self._station_a = station_a
        self._station_b = station_b
        self._update_link_legend()

    def _update_link_legend(self) -> None:
        radio_sensitivity = (
            f"{self._station_b.receiver_sensitivity_dbm:g} dBm" if self._station_b else "–"
        )
        repeater_sensitivity = (
            f"{self._station_a.receiver_sensitivity_dbm:g} dBm" if self._station_a else "–"
        )
        self._link_legend.setText(
            tr(
                "<b>FM-Skala (Linkreserve → Qualität):</b> ≤ 0 dB = 0 % keine Verbindung · "
                "&gt;0–&lt;5 dB = 1–24 % sehr unsicher/kaum verständlich · "
                "5–&lt;10 dB = 25–49 % schwach/stark verrauscht · "
                "10–&lt;15 dB = 50–74 % brauchbar/deutliches Rauschen · "
                "15–&lt;20 dB = 75–99 % gut/wenig Rauschen · "
                "≥ 20 dB = 100 % modelliert rauschfrei (5 Prozentpunkte je dB)<br>"
                "<b>Digitaler Grenzwert (DMR/C4FM/D-Star):</b> unter der jeweils konfigurierten "
                "Empfängerempfindlichkeit nicht nutzbar; hier Funkgerät {radio} und "
                "Relais {repeater}. Direkt am Grenzwert können Fading und Störungen "
                "trotz rechnerisch ausreichendem Pegel zu Aussetzern führen."
            ).format(radio=radio_sensitivity, repeater=repeater_sensitivity)
        )
        self._layout_link_legend()

    def _layout_link_legend(self) -> None:
        width = max(100, self.width() - 10)
        self._link_legend.setGeometry(5, 23, width, max(54, self._link_legend.heightForWidth(width)))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_link_legend()

    def mousePressEvent(self, event) -> None:
        """Emits point_clicked with the profile sample nearest the click - inverts the same
        x-mapping paintEvent()'s own point() uses (see this class's own docstring: distance 0/
        profile[0] - the repeater - sits at the right, max distance/profile[-1] - the radio -
        at the left), so a click anywhere on the chart resolves to whichever real, DEM-sampled
        profile point is nearest along that axis. Emits that sample's own fraction along the
        path (0 at the repeater, 1 at the radio) rather than its lat/lon directly - the map
        side (markProfilePoint()) interpolates between repeaterPoint/radioPoint using that
        same fraction, so the marker lands exactly on the drawn line by construction instead
        of at this sample's own independently-computed (linear-lat/lon-interpolated)
        coordinate, which can visibly miss the map's own straight line between the two
        Mercator-projected endpoints - confirmed live."""
        super().mousePressEvent(event)
        result = self._result
        if result is None or not result.profile:
            return
        left, right = 55.0, 15.0
        width = max(1.0, self.width() - left - right)
        max_distance = result.profile[-1].distance_m
        if max_distance <= 0:
            return
        click_x = event.position().x()
        fraction = 1.0 - (click_x - left) / width
        target_distance = max(0.0, min(max_distance, fraction * max_distance))
        nearest = min(result.profile, key=lambda sample: abs(sample.distance_m - target_distance))
        self.point_clicked.emit(nearest.distance_m / max_distance)

    @staticmethod
    def _quality_color(quality_percent: float) -> QColor:
        if quality_percent < 25:
            return QColor("#c62828")
        if quality_percent < 50:
            return QColor("#ef6c00")
        if quality_percent < 75:
            return QColor("#f9a825")
        return QColor("#2e7d32")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#ffffff"))
        result = self._result
        if result is not None and result.beyond_geometric_horizon:
            horizon_km = result.geometric_horizon_km or 0.0
            painter.setPen(QColor("#a00000"))
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter,
                tr(
                    "✗ Außerhalb des geometrischen Funkhorizonts ({horizon_km:.1f} km) – "
                    "Entfernung {distance_km:.1f} km, keine Geländeberechnung."
                ).format(horizon_km=horizon_km, distance_km=result.distance_km),
            )
            return
        if result is None or not result.profile:
            painter.setPen(QColor("#666666"))
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, tr("Geländeprofil erscheint nach der Berechnung.")
            )
            return
        import radiohorizon

        profile = result.profile
        # right (unlike the original 15.0) leaves enough room for draw_endpoint()'s own
        # "Relais +NN m" label to sit entirely outside the plotted chart, in its own margin -
        # explicitly requested (it used to overlap the terrain/diffraction markers right at
        # the profile's own right edge), matching "Funkgerät"'s own label already having the
        # left margin (left=55.0) to sit in.
        left, top, right, bottom = 55.0, float(self._link_legend.geometry().bottom() + 12), 85.0, 50.0
        width = max(1.0, self.width() - left - right)
        height = max(1.0, self.height() - top - bottom)
        all_heights = [
            value
            for sample in profile
            for value in (
                sample.effective_terrain_m,
                sample.line_of_sight_m - sample.fresnel_radius_m * SECOND_FRESNEL_RADIUS_FACTOR,
                sample.line_of_sight_m + sample.fresnel_radius_m * SECOND_FRESNEL_RADIUS_FACTOR,
            )
        ]
        data_low, data_high = min(all_heights), max(all_heights)
        padding = max(10.0, (data_high - data_low) * 0.08)
        high = data_high + padding
        # The ground fill's bottom edge is the chart's zero line, so it has to be real
        # elevation 0 (N.N.) rather than a data-relative low-water mark - otherwise the
        # "ground" appears to float at whatever height the current profile happens to
        # start at. Still extends further down for the rare below-sea-level profile.
        low = min(0.0, data_low - padding)
        max_distance = profile[-1].distance_m

        def point(distance: float, elevation: float) -> QPointF:
            x = left + (max_distance - distance) / max_distance * width
            y = top + (high - elevation) / (high - low) * height
            return QPointF(x, y)

        terrain = QPolygonF([point(sample.distance_m, sample.effective_terrain_m) for sample in profile])
        terrain_fill = QPolygonF(terrain)
        terrain_fill.append(QPointF(left, top + height))
        terrain_fill.append(QPointF(left + width, top + height))
        painter.setPen(QPen(QColor("#4e342e"), 2))
        painter.setBrush(QColor("#8d6e63"))
        painter.drawPolygon(terrain_fill)

        # 2nd Fresnel zone first (wider, lighter), so the 1st zone's own fill/outline below
        # draws on top of it rather than being obscured - r_n = sqrt(n) * r_1, so radius_2 =
        # SECOND_FRESNEL_RADIUS_FACTOR * fresnel_radius_m (the sample's own, already-computed
        # 1st-zone radius) needs no new physics, just this one multiplication at draw time.
        upper2 = QPolygonF([
            point(sample.distance_m, sample.line_of_sight_m + sample.fresnel_radius_m * SECOND_FRESNEL_RADIUS_FACTOR)
            for sample in profile
        ])
        lower2 = QPolygonF([
            point(sample.distance_m, sample.line_of_sight_m - sample.fresnel_radius_m * SECOND_FRESNEL_RADIUS_FACTOR)
            for sample in profile
        ])
        fresnel2_fill = QPolygonF(upper2)
        for point_index in range(lower2.size() - 1, -1, -1):
            fresnel2_fill.append(lower2.at(point_index))
        fresnel2_color = QColor("#90caf9")
        fresnel2_color.setAlpha(90)
        painter.setBrush(fresnel2_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(fresnel2_fill)
        painter.setPen(QPen(QColor("#90caf9"), 1.0, Qt.PenStyle.DotLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(upper2)
        painter.drawPolyline(lower2)

        upper = QPolygonF([
            point(sample.distance_m, sample.line_of_sight_m + sample.fresnel_radius_m)
            for sample in profile
        ])
        lower = QPolygonF([
            point(sample.distance_m, sample.line_of_sight_m - sample.fresnel_radius_m)
            for sample in profile
        ])
        fresnel_fill = QPolygonF(upper)
        for point_index in range(lower.size() - 1, -1, -1):
            fresnel_fill.append(lower.at(point_index))
        fresnel_color = QColor("#1976d2")
        fresnel_color.setAlpha(128)
        fresnel_pen = QPen(QColor("#1976d2"), 1.5, Qt.PenStyle.DashLine)
        painter.setBrush(fresnel_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(fresnel_fill)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(fresnel_pen)
        painter.drawPolyline(upper)
        painter.drawPolyline(lower)
        painter.setPen(QPen(QColor("#d32f2f"), 2))
        painter.drawLine(
            point(profile[0].distance_m, profile[0].line_of_sight_m),
            point(profile[-1].distance_m, profile[-1].line_of_sight_m),
        )

        # Marks every point radiohorizon._deygout_diffraction_loss_db() actually accepted as
        # a knife edge (diffraction_obstruction, see TerrainSample) - explicitly requested,
        # so it's visible exactly WHERE diffraction was applied, not just that some overall
        # loss figure was added to the link budget. Drawn on the terrain itself (not the
        # sightline), same visual language as draw_endpoint()'s own antenna dots below.
        diffraction_marker_color = QColor("#ef6c00")
        painter.setBrush(diffraction_marker_color)
        painter.setPen(QPen(QColor("#ffffff"), 1))
        for sample in profile:
            if sample.diffraction_obstruction:
                painter.drawEllipse(point(sample.distance_m, sample.effective_terrain_m), 5, 5)

        # Make the two configured antenna heights literal in the profile: terrain is the
        # brown body below, the vertical mast starts at the local ground, and the red
        # sightline meets its antenna tip. The profile samples run repeater -> radio,
        # whereas the requested chart orientation is radio (left) -> repeater (right).
        right_edge_x = left + width

        def draw_endpoint(sample, color: QColor, label: str, align_right: bool) -> None:
            ground = point(sample.distance_m, sample.effective_terrain_m)
            antenna = point(sample.distance_m, sample.line_of_sight_m)
            painter.setPen(QPen(color, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(ground, antenna)
            painter.setBrush(color)
            painter.setPen(QPen(QColor("#ffffff"), 1))
            painter.drawEllipse(antenna, 4, 4)
            antenna_height = max(0.0, sample.line_of_sight_m - sample.effective_terrain_m)
            text = f"{label} +{antenna_height:g} m"
            # Anchored entirely OUTSIDE the plotted chart (this widget's own left/right
            # margin - see `left`/`right` above), not next to the antenna marker itself -
            # explicitly requested, since the antenna sits right at the profile's own edge
            # and the label used to overlap the terrain/diffraction markers there.
            text_x = right_edge_x + 7 if align_right else 4.0
            text_y = max(top + 28, antenna.y() - 5)
            painter.setPen(color)
            painter.drawText(int(text_x), int(text_y), text)

        draw_endpoint(profile[-1], QColor("#1565c0"), tr("Funkgerät"), False)
        draw_endpoint(profile[0], QColor("#c62828"), tr("Relais"), True)

        painter.setPen(QColor("#333333"))
        painter.drawText(4, int(top + 10), f"{high:.0f} m")
        baseline_label = (
            tr("0 m N.N.") if low == 0.0 else tr("{low:.0f} m N.N.").format(low=low)
        )
        painter.drawText(4, int(top + height), baseline_label)
        painter.setPen(QColor("#888888"))
        hint_text = tr("Klicken, um Punkt in der Karte zu zeigen")
        hint_width = painter.fontMetrics().horizontalAdvance(hint_text)
        painter.drawText(int(left + (width - hint_width) / 2), self.height() - 22, hint_text)
        painter.setPen(QColor("#333333"))
        painter.drawText(int(left), self.height() - 8, tr("Funkgerät"))
        painter.drawText(
            int(left + width - 65), self.height() - 8,
            tr("{distance:.1f} km · Relais").format(distance=max_distance / 1000),
        )

        los_ok = result.line_of_sight
        # Laid out dynamically (each label's own actual rendered width, not a fixed pixel
        # offset guess) - a hardcoded offset for "2. Fresnelzone" here once overlapped
        # "Gelände inkl. Erdkrümmung" whenever that ran wider than expected (confirmed live).
        legend_x = left + 8
        legend_gap = 14.0

        def draw_legend_label(color: QColor, text: str) -> None:
            nonlocal legend_x
            painter.setPen(color)
            painter.drawText(int(legend_x), int(top + 15), text)
            legend_x += painter.fontMetrics().horizontalAdvance(text) + legend_gap

        draw_legend_label(
            QColor("#2e7d32") if los_ok else QColor("#c62828"),
            tr("Sichtlinie {mark}").format(mark="✓" if los_ok else "✗"),
        )
        draw_legend_label(
            QColor("#1976d2"),
            tr("1. Fresnelzone ({percent:.0f} %)").format(percent=result.minimum_fresnel_clearance_percent),
        )
        # The 2nd Fresnel zone (radius = 1st zone's own radius * sqrt(2), see
        # SECOND_FRESNEL_RADIUS_FACTOR) was already being drawn (fresnel2_fill above) but had
        # no legend entry of its own, unlike every other shape on this chart - explicitly
        # requested. No percentage figure here (unlike "1. Fresnelzone" above) - only the 1st
        # zone's own clearance ratio is actually computed (result.minimum_fresnel_clearance_percent).
        draw_legend_label(QColor("#90caf9"), tr("2. Fresnelzone"))
        draw_legend_label(QColor("#4e342e"), tr("Gelände inkl. Erdkrümmung"))
        # Full method name (radiohorizon.DIFFRACTION_METHOD_LABEL) is this widget's own
        # tooltip (see __init__) rather than spelled out here too - it's long enough to
        # crowd this already-full legend row on a narrow window.
        draw_legend_label(diffraction_marker_color, tr("Beugungspunkt"))

        # Tightest clearance point of the actual profile, marked in place with a small
        # double-headed arrow instead of a separate "minimum clearance" text figure.
        tightest = min(profile, key=lambda sample: sample.clearance_m)
        clearance_x = point(tightest.distance_m, tightest.line_of_sight_m).x()
        terrain_y = point(tightest.distance_m, tightest.effective_terrain_m).y()
        los_y = point(tightest.distance_m, tightest.line_of_sight_m).y()
        arrow_top, arrow_bottom = min(terrain_y, los_y), max(terrain_y, los_y)
        if arrow_bottom - arrow_top < 3:
            arrow_bottom = arrow_top + 3
        clearance_color = QColor("#2e7d32") if tightest.clearance_m >= 0 else QColor("#c62828")
        painter.setPen(QPen(clearance_color, 1.5))
        painter.drawLine(QPointF(clearance_x, arrow_top), QPointF(clearance_x, arrow_bottom))
        for y in (arrow_top, arrow_bottom):
            painter.drawLine(QPointF(clearance_x - 3, y), QPointF(clearance_x + 3, y))
        painter.drawText(
            int(clearance_x + 5), int((arrow_top + arrow_bottom) / 2) + 4,
            f"↕ {tightest.clearance_m:.1f} m",
        )

        # Overall quality badge, centered above the chart, in place of the former
        # "Gegenseitige Erreichbarkeit: … %" text line.
        metrics = painter.fontMetrics()
        badge = (
            f"● {result.quality_percent:.0f} % – {radiohorizon.fm_quality_label(result.quality_percent)} · "
            f"{result.distance_km:.2f} km"
        )
        painter.setPen(self._quality_color(result.quality_percent))
        painter.drawText(int(left + (width - metrics.horizontalAdvance(badge)) / 2), 14, badge)

        # Per-endpoint TX/RX badges, one line each so the two stay clearly separate:
        # TX is this endpoint's own transmit parameters, RX is what it receives from
        # the other end. Point B (radio, left) receives the a→b direction
        # (Relais→Funkgerät) and transmits with its own station; point A (repeater,
        # right) receives b→a and transmits with its own station.
        def endpoint_badge(x: float, align_right: bool, station, direction) -> None:
            lines = []
            if station is not None:
                lines.append(("#333333", f"TX {station.power_w:g} W · EIRP {station.eirp_dbm():.1f} dBm"))
            usable = None
            if self._station_a is not None and self._station_b is not None:
                usable = radiohorizon.digital_quality_label(direction.link_margin_db) == "rechnerisch nutzbar"
            rx_line = (
                tr("RX {power:.1f} dBm · {quality:.0f} % · {margin:.1f} dB Reserve").format(
                    power=direction.received_power_dbm, quality=direction.quality_percent,
                    margin=direction.link_margin_db,
                )
                + (f" · {'✓' if usable else '✗'} digital" if usable is not None else "")
            )
            lines.append((self._quality_color(direction.quality_percent).name(), rx_line))
            for index, (color, line) in enumerate(lines):
                painter.setPen(QColor(color))
                text_width = metrics.horizontalAdvance(line)
                text_x = x - text_width if align_right else x
                painter.drawText(int(text_x), int(self.height() - 34 + index * 12), line)

        endpoint_badge(left, False, self._station_b, result.endpoint_a_to_b)
        endpoint_badge(left + width, True, self._station_a, result.endpoint_b_to_a)


def _radiohorizon_map_html() -> str:
    # A plain (non-f) string, deliberately - the embedded JS below is full of single
    # `{`/`}` braces (object literals, function bodies) that an f-string (or .format())
    # would try to parse as its own format fields, unlike the small, brace-free .replace()
    # substitutions below - each targets a full, uniquely-shaped substring (JS string
    # literal quotes included where relevant), not a bare word, so translating one piece
    # can never accidentally clobber an unrelated occurrence elsewhere in this page.
    html = """<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#map{height:100%;margin:0}.hint,.legend{position:fixed;z-index:1000;
background:#ffffffe8;padding:6px;border:1px solid #777;border-radius:4px}.hint{left:8px;bottom:8px}
.legend{right:8px;bottom:24px;line-height:19px;font-size:13px;transform:none}.dot{display:inline-block;
width:11px;height:11px;min-width:11px;min-height:11px;border-radius:50%;margin-right:5px;
border:1px solid #333;vertical-align:-1px}.legend-line{display:inline-block;width:22px;height:0;
margin-right:5px;border-top-width:2px;border-top-style:solid;vertical-align:4px}</style></head>
<body><div id="map"></div><div class="hint">Klick: Position des Funkgeräts</div>
<div class="legend"><b>Zonenrelais</b><br><span class="dot" style="background:#9e9e9e"></span>unbearbeitet<br>
<span class="dot" style="background:#1565c0"></span>innerhalb der Zone<br>
<span class="dot" style="background:#2e7d32"></span>außerhalb, erreichbar<br>
<span class="dot" style="background:#c62828"></span>außerhalb, nicht erreichbar<br>
<span class="legend-line" style="border-color:#7b1fa2"></span>Zonengrenze &nbsp;
<span class="legend-line" style="border-color:#ef6c00;border-top-style:dashed"></span>Maximalabstand<br>
<span style="color:#888888;font-size:11px">(folgen der echten Zonenform, kein Kreis - außer bei einer reinen Kreis-Geo-Zone)</span>
<div id="hexLegend"></div>
<div id="horizonLegend"></div></div>
<script>
var map=L.map('map',{scrollWheelZoom:false,zoomAnimation:false,fadeAnimation:false,
 markerZoomAnimation:false}).setView([51.1657,10.4515],6);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
 {maxZoom:19,attribution:'© OpenStreetMap contributors'}).addTo(map);
map.on('click',function(){map.scrollWheelZoom.enable()});
map.getContainer().addEventListener('mouseleave',function(){map.scrollWheelZoom.disable()});
var repeaterPoint=null, radioPoint=null, markers=[], line=null, profileMarker=null;
var zoneBoundary=null, zoneSearchBoundary=null, zoneMarkers={},horizonRings=[];
function draw(){
 markers.forEach(function(m){map.removeLayer(m)}); markers=[];
 if(line){map.removeLayer(line);line=null}
 // A highlighted terrain-profile point (markProfilePoint()) only stays meaningful for the
 // exact repeater/radio pair it was clicked against - draw() already runs on every change
 // to either endpoint (setRepeater()/setRadio()/the map click handler below), so clearing it
 // here rather than in each of those individually can't miss a case.
 if(profileMarker){map.removeLayer(profileMarker);profileMarker=null}
 if(repeaterPoint){markers.push(L.circleMarker(repeaterPoint,{radius:9,color:'#c62828',
 weight:2,
 fillOpacity:1}).addTo(map).bindTooltip('Relais',{permanent:true}))}
 if(radioPoint){markers.push(L.circleMarker(radioPoint,{radius:9,color:'#1565c0',
 fillOpacity:1}).addTo(map).bindTooltip('Funkgerät',{permanent:true}))}
 if(repeaterPoint&&radioPoint){line=L.polyline([repeaterPoint,radioPoint],
 {color:'#7b1fa2',weight:4}).addTo(map)}
}
function setRepeater(lat,lon){repeaterPoint=[lat,lon];draw();
 if(radioPoint){map.fitBounds([repeaterPoint,radioPoint],{padding:[30,30]})}else{map.setView(repeaterPoint,10)}}
function setRadio(lat,lon){radioPoint=[lat,lon];draw();
 if(repeaterPoint){map.fitBounds([repeaterPoint,radioPoint],{padding:[30,30]})}else{map.setView(radioPoint,10)}}
function markProfilePoint(fraction){if(profileMarker){map.removeLayer(profileMarker);profileMarker=null}
 if(!repeaterPoint||!radioPoint){return}
 // Interpolated between repeaterPoint/radioPoint themselves (not this sample's own
 // independently-computed lat/lon) so the marker always lands exactly on the polyline drawn
 // between those same two points, regardless of any Mercator-projection subtlety - confirmed
 // live that a separately-computed coordinate can visibly miss the drawn line.
 var lat=repeaterPoint[0]+(radioPoint[0]-repeaterPoint[0])*fraction;
 var lon=repeaterPoint[1]+(radioPoint[1]-repeaterPoint[1])*fraction;
 profileMarker=L.circleMarker([lat,lon],{radius:7,color:'#f9a825',weight:2,fillColor:'#f9a825',
  fillOpacity:1}).addTo(map);
 map.fitBounds([repeaterPoint,radioPoint],{padding:[30,30]})}
function zoneColor(status){return {unprocessed:'#9e9e9e',inside:'#1565c0',reachable:'#2e7d32',
 unreachable:'#c62828'}[status]||'#9e9e9e'}
var zoneMarkerStatus={};
function clearZone(){if(zoneBoundary){map.removeLayer(zoneBoundary)}if(zoneSearchBoundary){map.removeLayer(zoneSearchBoundary)}
 Object.keys(zoneMarkers).forEach(function(k){map.removeLayer(zoneMarkers[k])});zoneMarkers={};zoneMarkerStatus={};clearHexGrid()}
function setZone(boundary,searchBoundary,repeaters,circle){clearZone();
 zoneSearchBoundary=L.polygon(searchBoundary,{color:'#ef6c00',weight:2,dashArray:'7 6',fillOpacity:0.03}).addTo(map);
 zoneBoundary=circle?L.circle([circle.lat,circle.lon],{radius:circle.radius_km*1000,color:'#7b1fa2',
  weight:3,fillColor:'#7b1fa2',fillOpacity:0.08}).addTo(map):
 L.polygon(boundary,{color:'#7b1fa2',weight:3,fillColor:'#7b1fa2',fillOpacity:0.08}).addTo(map);
 repeaters.forEach(function(r){var marker=L.circleMarker([r.lat,r.lon],{radius:6,color:'#333',weight:1,
  fillColor:zoneColor('unprocessed'),fillOpacity:1}).addTo(map).bindTooltip(r.label);
  // Clicking a zone repeater marker selects it the same way picking it from the dropdown
  // does (RadioHorizonDialog._map_title_changed()'s own "cpgen-radiohorizon-repeater:" branch)
  // - stopPropagation so this click doesn't ALSO fall through to the map's own 'click'
  // handler below and set the radio position at the marker's own spot.
  marker.on('click',function(e){L.DomEvent.stopPropagation(e);
   document.title='cpgen-radiohorizon-repeater:'+r.key+','+Date.now()});
  zoneMarkers[r.key]=marker});
 var bounds=zoneSearchBoundary.getBounds();if(bounds.isValid()){map.fitBounds(bounds,{padding:[20,20]})}}
function setZoneStatuses(statuses){Object.keys(statuses).forEach(function(k){if(zoneMarkers[k]){
 zoneMarkers[k].setStyle({fillColor:zoneColor(statuses[k])});zoneMarkerStatus[k]=statuses[k]}})}
function resetZoneMarkerStatuses(){Object.keys(zoneMarkers).forEach(function(k){
 zoneMarkers[k].setStyle({fillColor:zoneColor('unprocessed')});zoneMarkerStatus[k]='unprocessed'})}
function _boundsOfPoints(points){var b=null;points.forEach(function(p){if(!b){b=L.latLngBounds(p,p)}else{b.extend(p)}});return b}
function fitZone(){if(zoneBoundary){var b=zoneBoundary.getBounds();if(b.isValid()){map.fitBounds(b,{padding:[20,20]})}}}
function fitAllZoneRepeaters(){var b=_boundsOfPoints(Object.values(zoneMarkers).map(function(m){return m.getLatLng()}));
 if(b&&b.isValid()){map.fitBounds(b,{padding:[30,30]})}}
function fitReachableZoneRepeaters(){var points=Object.keys(zoneMarkers).filter(function(k){
 return zoneMarkerStatus[k]==='reachable'}).map(function(k){return zoneMarkers[k].getLatLng()});
 var b=_boundsOfPoints(points);if(b&&b.isValid()){map.fitBounds(b,{padding:[30,30]})}}
function fitRepeaterAndRadio(){if(repeaterPoint&&radioPoint){map.fitBounds([repeaterPoint,radioPoint],{padding:[30,30]})}
 else if(repeaterPoint){map.setView(repeaterPoint,10)}else if(radioPoint){map.setView(radioPoint,10)}}
function fitRange(lat,lon,radius_m){var b=L.circle([lat,lon],{radius:radius_m}).getBounds();
 if(b.isValid()){map.fitBounds(b,{padding:[20,20]})}}
var hexLayers=[];
function clearHexGrid(){hexLayers.forEach(function(l){map.removeLayer(l)});hexLayers=[];
 document.getElementById('hexLegend').innerHTML=''}
function setHexGrid(cells){clearHexGrid();
 cells.forEach(function(c){hexLayers.push(L.polygon(c.boundary,{color:'#333',
  weight:c.reachable?4:1,fillColor:c.color,fillOpacity:0.35,interactive:false}).addTo(map))});
 if(cells.length>0){document.getElementById('hexLegend').innerHTML=
  '<br><b>Sechsecke (FM-Qualität)</b><br>'+
  '<span class="dot" style="background:#c62828"></span>&lt; 25 %<br>'+
  '<span class="dot" style="background:#ef6c00"></span>25–49 %<br>'+
  '<span class="dot" style="background:#f9a825"></span>50–74 %<br>'+
  '<span class="dot" style="background:#2e7d32"></span>&ge; 75 %<br>'+
  '<span class="legend-line" style="border-top-width:4px"></span>erreichbar'}}
function fitRepeaterAndZone(lat,lon,zoneBoundary){var b=L.polygon(zoneBoundary).getBounds();
 b.extend([lat,lon]);if(b.isValid()){map.fitBounds(b,{padding:[20,20]})}}
function setHorizonRings(lat,lon,rings){horizonRings.forEach(function(r){map.removeLayer(r)});horizonRings=[];
 var legend=document.getElementById('horizonLegend');legend.innerHTML='';if(lat===null||lon===null){return}
 legend.innerHTML='<br><b>Funkhorizont ohne Hindernisse</b><br>';
 rings.forEach(function(r){horizonRings.push(L.circle([lat,lon],{radius:r.radius_m,color:r.color,
  weight:2,opacity:0.9,fill:false,dashArray:'4 5',interactive:false}).addTo(map));
  legend.innerHTML+='<span class="legend-line" style="border-color:'+r.color+
   ';border-top-style:dashed"></span>Δh '+r.height_m+' m · '+r.radius_km.toFixed(1)+' km<br>'});
 // Default zoom is the largest (2000 m) ring, not the whole 350 km candidate search area -
 // explicitly requested. rings arrives ordered 0/500/1000/1500/2000, so the last drawn
 // circle is always that one; runs after setRepeater()'s own fit (called first, in Python)
 // so this ends up the effective view.
 if(horizonRings.length>0){map.fitBounds(horizonRings[horizonRings.length-1].getBounds(),{padding:[20,20]})}}
map.on('click',function(e){
 radioPoint=[e.latlng.lat,e.latlng.lng]; draw();
 // Setting the radio position while a zone is active zooms to the WHOLE zone (its own
 // max-distance search boundary, not just the tight repeater/radio pair below) plus the
 // repeater - explicitly requested, so placing a point anywhere in a large zone never
 // zooms in so far the zone itself scrolls out of view.
 if(zoneSearchBoundary){
  var b=zoneSearchBoundary.getBounds(); b.extend(radioPoint); if(repeaterPoint){b.extend(repeaterPoint)}
  if(b.isValid()){map.fitBounds(b,{padding:[20,20]})}
 }else if(repeaterPoint){map.fitBounds([repeaterPoint,radioPoint],{padding:[30,30]})}
 document.title='cpgen-radiohorizon:'+e.latlng.lat+','+e.latlng.lng+','+Date.now();
});
</script></body></html>"""
    for original, translated in (
        ("Klick: Position des Funkgeräts", tr("Klick: Position des Funkgeräts")),
        ("<b>Zonenrelais</b>", f"<b>{tr('Zonenrelais')}</b>"),
        ("</span>unbearbeitet<br>", f"</span>{tr('unbearbeitet')}<br>"),
        ("</span>innerhalb der Zone<br>", f"</span>{tr('innerhalb der Zone')}<br>"),
        ("</span>außerhalb, erreichbar<br>", f"</span>{tr('außerhalb, erreichbar')}<br>"),
        ("</span>außerhalb, nicht erreichbar<br>", f"</span>{tr('außerhalb, nicht erreichbar')}<br>"),
        ("</span>Zonengrenze &nbsp;", f"</span>{tr('Zonengrenze')} &nbsp;"),
        ("</span>Maximalabstand<br>\n", f"</span>{tr('Maximalabstand')}<br>\n"),
        (
            "(folgen der echten Zonenform, kein Kreis - außer bei einer reinen Kreis-Geo-Zone)",
            tr("(folgen der echten Zonenform, kein Kreis - außer bei einer reinen Kreis-Geo-Zone)"),
        ),
        ("bindTooltip('Relais',", f"bindTooltip('{tr('Relais')}',"),
        ("bindTooltip('Funkgerät',", f"bindTooltip('{tr('Funkgerät')}',"),
        (
            "legend.innerHTML='<br><b>Funkhorizont ohne Hindernisse</b><br>';",
            f"legend.innerHTML='<br><b>{tr('Funkhorizont ohne Hindernisse')}</b><br>';",
        ),
        (
            "'<br><b>Sechsecke (FM-Qualität)</b><br>'+",
            f"'<br><b>{tr('Sechsecke (FM-Qualität)')}</b><br>'+",
        ),
        ("</span>erreichbar'}}", f"</span>{tr('erreichbar')}'}}}}"),
    ):
        if translated != original:
            html = html.replace(original, translated)
    return html


class RadioHorizonDialog(QDialog):
    """Known-repeater to map-point terrain-aware reciprocal radio-link estimator."""

    def __init__(self, config_values: dict[str, Any], parent=None, *, known_repeaters=None):
        super().__init__(parent)
        import config as config_module
        import radiohorizon

        self.setWindowTitle(tr("Radiohorizont"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(1100, 960)  # restored (un-maximize) size - explicitly requested to start maximized
        self.setWindowState(Qt.WindowState.WindowMaximized)
        self._worker: RadioHorizonWorker | None = None
        self._zone_worker: RadioHorizonZoneWorker | None = None
        self._zone_catalog_worker: RadioHorizonZoneCatalogWorker | None = None
        self._zone_catalog_workers: list[RadioHorizonZoneCatalogWorker] = []
        self._zone_catalog_generation = 0
        self._repeater_worker: RadioHorizonRepeaterWorker | None = None
        self._hex_grid_worker: RadioHorizonHexGridWorker | None = None
        # Reference count of currently-running background workers of any kind here - see
        # _set_busy()/_start_worker(). More than one can genuinely overlap (e.g. several
        # RadioHorizonZoneCatalogWorker instances across quick zone-combo changes - see
        # _zone_catalog_workers), so a plain boolean would drop back to "not busy" the moment
        # any ONE of them finishes while others are still running.
        self._busy_count = 0
        self._busy_overlay = QWidget(self)
        self._busy_overlay.setStyleSheet("background-color: rgba(120, 120, 120, 110);")
        self._busy_overlay.hide()
        # "Bitte warten" popup shown centered over the overlay above while busy - the same
        # indeterminate QProgressBar spinner style the codeplug calculator itself used before
        # ZoneProgressWidget replaced it there (see _ChannelCalculationLogDialog's own
        # docstring) - that richer per-zone widget needs real ZoneProgress-shaped JSON events,
        # which none of this dialog's own workers emit (they only ever send a plain progress
        # string, or nothing at all), so it doesn't apply here.
        self._busy_popup = QFrame(self)
        self._busy_popup.setFrameShape(QFrame.Shape.StyledPanel)
        self._busy_popup.setStyleSheet(
            "QFrame { background: #fafafa; border: 1px solid #777; border-radius: 6px; }"
        )
        busy_popup_layout = QVBoxLayout(self._busy_popup)
        busy_popup_layout.setContentsMargins(28, 22, 28, 22)
        busy_popup_layout.setSpacing(10)
        busy_label = QLabel(tr("Bitte warten, Berechnung läuft …"))
        busy_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        busy_bar = QProgressBar()
        busy_bar.setRange(0, 0)
        busy_bar.setTextVisible(False)
        busy_bar.setFixedWidth(240)
        busy_popup_layout.addWidget(busy_label)
        busy_popup_layout.addWidget(busy_bar)
        self._busy_cancel_btn = QPushButton(tr("Abbrechen"))
        self._busy_cancel_btn.clicked.connect(self._cancel_busy_operation)
        busy_popup_layout.addWidget(self._busy_cancel_btn)
        self._busy_popup.hide()
        # Set by _zone_repeaters_completed() to the zone name its own repeaters were just
        # calculated for ("Relais der Zone ermitteln") - _repeater_selected()'s own trigger
        # condition for drawing the full hex grid ("wenn eine Zone ausgewählt ist und die
        # Relais der Zone berechnet wurden"). Cleared whenever the zone selection itself
        # changes (_zone_selected()), so switching zones without recalculating never shows a
        # stale hex grid for the wrong zone. `_zone_boundary_for_fit` is that same zone's own
        # boundary points (already computed by _zone_selected() via
        # radiohorizon_zones.zone_map_data()), reused for fitRepeaterAndZone() instead of
        # recomputing it.
        self._zone_repeaters_calculated_for: str | None = None
        self._zone_being_calculated: str | None = None
        self._zone_boundary_for_fit: list | None = None
        # What the hex grid currently shows (or is about to) - written by BOTH trigger paths
        # (the automatic zone-scoped one in _start_hex_grid_for_repeater(), and the manual
        # "whole repeater range" button), so the resolution-override combo
        # (_run_hex_grid_worker()) works uniformly regardless of which one produced the
        # current grid. {"kind": "zone", "polygons": ..., "key": zone_name} or
        # {"kind": "range", "lat":, "lon":, "radius_m":, "key": ...}; None while no hex grid is
        # showing. _hex_grid_resolution is None for "use this scope's own adaptive pick" or an
        # explicit int for a manual override - reset to None whenever the scope itself changes.
        self._hex_grid_scope: dict | None = None
        self._hex_grid_resolution: int | None = None
        # False until the very first zone/repeater selection has shown SOME meaningful view
        # (that one still auto-zooms/fits normally, same as always - there's nothing yet to
        # preserve) - every one after that instead keeps whatever pan/zoom the map currently
        # has, via _run_js_preserving_view(), rather than auto-zooming again - explicitly
        # requested ("nach Berechnung im Radiohorizont den zuletzt gewählten Zoom-Zustand
        # herstellen mit den neuen Daten"), including for a new zone/repeater pick, not just a
        # hex-grid resolution change (which never auto-zoomed at all). The explicit "🔍 ..."
        # zoom buttons are NOT affected - those call the same underlying fitZone()/etc. JS
        # directly, without going through _run_js_preserving_view(), since a dedicated zoom
        # button is itself the "I want to zoom now" action.
        self._map_view_established = False
        self._selected_repeater = None
        self._known_repeaters = []
        # The current zone's own unreachable (red) candidates - excluded from repeater_combo
        # itself (only reachable/inside repeaters populate it, see
        # _show_repeaters_in_selector()), but still needed so clicking one of these markers
        # on the map (_select_repeater_by_key()) can look it up and add it to the dropdown on
        # demand instead of silently doing nothing - explicitly requested: "wenn ich auf ein
        # rotes relais klicke, dann möchte ich auch den radiohorizont sehen können".
        self._zone_rejected_repeaters: list = []
        self._zone_catalog = []
        self._config_values = config_values
        self._cpgen_config = config_module.CpgenConfig.from_dict(config_values)
        self._radio_height_presets = radiohorizon.radio_antenna_height_presets(
            self._cpgen_config.radiohorizon_settings
        )
        self._frequency = 0.0
        device_horizon = self._resolved_device_horizon(0)
        repeater_horizon = self._resolved_repeater_horizon(0)
        self._radio_height = float(device_horizon.get("antenna_height_m", 2.0))
        self._repeater_height = float(repeater_horizon.get("antenna_height_m", 20.0))
        self._station_a = _radio_station_from_config(
            repeater_horizon.get("station") or {}, radiohorizon.REPEATER_PRESET
        )
        self._station_b = _radio_station_from_config(
            device_horizon.get("station") or {}, radiohorizon.HANDHELD_PRESET
        )

        self.device_combo = QComboBox()
        definitions = list(config_values.get("codeplugs") or [])
        saved_device_label = self._saved_device_label()
        # Not applied yet (self._device_selected() reads self.profile_widget/repeater_combo,
        # neither constructed yet) - see the end of __init__ for the actual restore trigger.
        restored_device_index = -1
        if definitions:
            for index, entry in enumerate(definitions):
                label = f"{entry.get('callsign') or '?'}-{entry.get('device_id') or '?'}"
                self.device_combo.addItem(label, index)
                if label == saved_device_label:
                    restored_device_index = self.device_combo.count() - 1
        else:
            self.device_combo.addItem(tr("Globale Geräte-Standardwerte"), 0)
        self.device_combo.currentIndexChanged.connect(self._device_selected)

        self.repeater_combo = QComboBox()
        self.repeater_combo.setEditable(True)
        self.repeater_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.repeater_combo.setMinimumWidth(500)
        self.repeater_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.repeater_combo.addItem(tr("Relaislisten werden geladen …"), None)
        self.repeater_combo.setEnabled(False)
        self.repeater_combo.currentIndexChanged.connect(self._repeater_selected)
        self.zone_combo = QComboBox()
        self.zone_combo.setMinimumWidth(350)
        self.zone_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.zone_combo.addItem(tr("Zonen werden nach dem Laden der Relais ermittelt …"), None)
        self.zone_combo.setEnabled(False)
        self.zone_combo.currentIndexChanged.connect(self._zone_selected)
        self.radio_coordinates = []
        coordinates_form = QFormLayout()
        for label, minimum, maximum in (
            (tr("Funkgerät Breitengrad:"), -90.0, 90.0),
            (tr("Funkgerät Längengrad:"), -180.0, 180.0),
        ):
            spin = QDoubleSpinBox()
            spin.setRange(minimum, maximum)
            spin.setDecimals(6)
            spin.setFixedWidth(max(spin.sizeHint().width(), spin.fontMetrics().horizontalAdvance("-180.000000") + 36))
            coordinates_form.addRow(label, spin)
            self.radio_coordinates.append(spin)
        self._has_saved_radio_position = self._restore_radio_position()
        for spin in self.radio_coordinates:
            spin.editingFinished.connect(self._radio_coordinates_edited)
        self.profile_widget = TerrainProfileWidget()
        self.profile_widget.set_endpoint_parameters(self._station_a, self._station_b)
        self.profile_widget.point_clicked.connect(self._profile_point_clicked)
        self.radio_parameters_btn = QPushButton()
        self.radio_parameters_btn.clicked.connect(lambda: self._edit_endpoint_parameters("radio"))
        self.repeater_parameters_btn = QPushButton()
        self.repeater_parameters_btn.clicked.connect(lambda: self._edit_endpoint_parameters("repeater"))
        for button in (self.radio_parameters_btn, self.repeater_parameters_btn):
            button.setMinimumWidth(125)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self._update_parameter_buttons()

        layout = QVBoxLayout(self)
        controls_widget = QWidget()
        controls_layout = QVBoxLayout(controls_widget)
        controls_layout.setContentsMargins(4, 4, 4, 4)
        bottom = QHBoxLayout()
        repeater_form = QFormLayout()
        repeater_form.addRow(tr("Funkgerät/Codeplug:"), self.device_combo)
        repeater_form.addRow(tr("Erreichbare Relais:"), self.repeater_combo)
        repeater_form.addRow(tr("GEO-/DOK-/Distriktzone:"), self.zone_combo)
        bottom.addLayout(repeater_form, 1)
        bottom.addLayout(coordinates_form)
        controls_layout.addLayout(bottom)
        self._controls_scroll = QScrollArea()
        self._controls_scroll.setWidgetResizable(True)
        self._controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._controls_scroll.setWidget(controls_widget)
        self._controls_scroll.setMinimumHeight(75)
        self._controls_scroll.setMaximumHeight(110)
        layout.addWidget(self._controls_scroll, 0)

        self._content_splitter = QSplitter(Qt.Orientation.Vertical)
        self._content_splitter.setChildrenCollapsible(False)
        if QWebEngineView is not None:
            self.map_view = QWebEngineView()
            self.map_view.setMinimumHeight(120)
            self.map_view.titleChanged.connect(self._map_title_changed)
            self.map_view.loadFinished.connect(self._map_loaded)
            self.map_view.setHtml(_radiohorizon_map_html(), baseUrl=QUrl("https://cpgen.local/"))
            self._content_splitter.addWidget(self.map_view)
        else:
            self.map_view = None
            map_unavailable = _wrapped_label(
                tr("Qt WebEngine ist nicht installiert; Koordinaten können manuell eingegeben werden.")
            )
            map_unavailable.setMinimumHeight(120)
            self._content_splitter.addWidget(map_unavailable)
        if self.map_view is not None:
            zoom_row = QHBoxLayout()
            for label, handler in (
                (tr("🔍 Zone"), self._zoom_to_zone),
                (tr("🔍 Relais + Zone"), self._zoom_to_repeater_and_zone),
                (tr("🔍 Erreichbare Relais"), self._zoom_to_reachable_repeaters),
                (tr("🔍 Alle Relais"), self._zoom_to_all_repeaters),
                (tr("🔍 Funkgerät + Relais"), self._zoom_to_radio_and_repeater),
            ):
                button = QPushButton(label)
                button.clicked.connect(handler)
                zoom_row.addWidget(button)
            layout.addLayout(zoom_row)
            hex_row = QHBoxLayout()
            hex_row.addWidget(QLabel(tr("Abdeckung:")))
            # Switches which scope the hex grid (and the resolution-override combo below)
            # covers - "Zone" is the same automatic, zone-scoped grid that already appears on
            # every repeater/zone selection; "Relais-Bereich" is the repeater's own whole
            # geometric range instead. A dropdown, not a separate "compute whole range" button
            # - explicitly requested ("umschalter sechsecke in der zone. dropdown statt
            # knopf"), so switching back to the zone-scoped grid doesn't need a fresh
            # repeater/zone pick just to get back to it.
            self._hex_scope_combo = QComboBox()
            self._hex_scope_combo.addItem(tr("Zone"), "zone")
            self._hex_scope_combo.addItem(tr("Relais-Bereich"), "range")
            self._hex_scope_combo.setEnabled(False)
            self._hex_scope_combo.activated.connect(self._hex_scope_combo_changed)
            hex_row.addWidget(self._hex_scope_combo)
            # The area the combo's own cell-count estimates below are actually counted over -
            # explicitly requested, since "ca. 551 Sechsecke" alone doesn't say over what
            # extent (a zone's own polygon area, or a repeater's whole geometric range circle
            # - see _update_hex_resolution_combo()'s own two area_km2 branches).
            self._hex_area_label = QLabel()
            hex_row.addWidget(self._hex_area_label)
            self._hex_resolution_combo = QComboBox()
            self._hex_resolution_combo.setEnabled(False)
            self._hex_resolution_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            # Picking a different resolution recomputes/redraws immediately - explicitly
            # requested ("beim Umschalten der Sechseck-Auflösung die Erreichbarkeit neu
            # rechnen und die Sechsecke neu in der Karte zeichnen") - there used to also be a
            # separate "Neu berechnen" button for this, removed once selection alone did the
            # same thing (explicitly requested: "der Knopf neu berechnen kann weg"). activated
            # (not currentIndexChanged) only fires for an actual user pick, never the
            # programmatic setCurrentIndex() _update_hex_resolution_combo() itself does on
            # every rebuild.
            self._hex_resolution_combo.activated.connect(
                lambda _index: self._recompute_hex_grid_at_selected_resolution()
            )
            hex_row.addWidget(self._hex_resolution_combo, 1)
            layout.addLayout(hex_row)
        profile_row = QWidget()
        profile_layout = QHBoxLayout(profile_row)
        profile_layout.setContentsMargins(0, 0, 0, 0)
        profile_layout.addWidget(self.radio_parameters_btn)
        profile_layout.addWidget(self.profile_widget, 1)
        profile_layout.addWidget(self.repeater_parameters_btn)
        self._content_splitter.addWidget(profile_row)
        self._content_splitter.setStretchFactor(0, 2)
        self._content_splitter.setStretchFactor(1, 1)
        self._content_splitter.setSizes([460, 230])
        layout.addWidget(self._content_splitter, 1)

        self._close_button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self._close_button_box.rejected.connect(self.reject)
        layout.addWidget(self._close_button_box)

        # Deferred from device_combo's own construction above (see its comment there) - every
        # widget _device_selected() itself touches now exists, so triggering it here is safe.
        if restored_device_index > 0:
            self.device_combo.setCurrentIndex(restored_device_index)

        countries = set(self._cpgen_config.zone_settings.get("countries") or [])
        for definition in self._cpgen_config.codeplug_definitions:
            countries.update((definition.get("zones") or {}).get("countries") or [])
        if not countries:
            countries.update(
                repeaters.cached_countries(
                    self._cpgen_config.brandmeister_config(),
                    self._cpgen_config.repeaterbook_config(),
                )
            )
        if known_repeaters is not None:
            self._repeaters_fetched(known_repeaters)
        elif not countries:
            QMessageBox.warning(
                self, tr("Radiohorizont"),
                tr("Keine Länder konfiguriert und keine bekannten Ländercaches vorhanden.")
            )
        else:
            self._repeater_worker = RadioHorizonRepeaterWorker(
                self._cpgen_config, sorted(countries), self
            )
            self._repeater_worker.fetched.connect(self._repeaters_fetched)
            self._repeater_worker.failed.connect(self._repeaters_failed)
            self._start_worker(self._repeater_worker)

    def _resolved_device_horizon(self, index: int) -> dict[str, Any]:
        import radiohorizon

        base = _radiohorizon_device_defaults(self._config_values)
        definitions = list(self._config_values.get("codeplugs") or [])
        override = {}
        if self._cpgen_config.expert_mode and 0 <= index < len(definitions):
            override = dict(definitions[index].get("radiohorizon_device") or {})
        merged = {**base, **override}
        merged["station"] = {**dict(base.get("station") or {}), **dict(override.get("station") or {})}
        preset, height = radiohorizon.resolve_radio_antenna_height(
            self._cpgen_config.radiohorizon_settings, merged
        )
        merged["antenna_height_preset"] = preset
        merged["antenna_height_m"] = height
        return merged

    def _resolved_repeater_horizon(self, index: int) -> dict[str, Any]:
        horizon = self._config_values.get("radiohorizon") or {}
        base = {
            "antenna_height_m": float(horizon.get("repeater_antenna_height_m", 20.0)),
            "station": dict(horizon.get("repeater") or {}),
        }
        definitions = list(self._config_values.get("codeplugs") or [])
        override = {}
        if self._cpgen_config.expert_mode and 0 <= index < len(definitions):
            override = dict(definitions[index].get("radiohorizon_repeater") or {})
        merged = {**base, **override}
        merged["station"] = {**dict(base.get("station") or {}), **dict(override.get("station") or {})}
        return merged

    def _saved_device_label(self) -> str:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        return str(settings.value("radiohorizon/last_device", ""))

    def _save_device_selection(self) -> None:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        settings.setValue("radiohorizon/last_device", self.device_combo.currentText())
        settings.sync()

    def _device_selected(self, _combo_index: int) -> None:
        import radiohorizon
        self._save_device_selection()
        definition_index = int(self.device_combo.currentData() or 0)
        settings = self._resolved_device_horizon(definition_index)
        repeater_settings = self._resolved_repeater_horizon(definition_index)
        self._radio_height = float(settings.get("antenna_height_m", 2.0))
        self._repeater_height = float(repeater_settings.get("antenna_height_m", 20.0))
        self._station_b = _radio_station_from_config(
            settings.get("station") or {}, radiohorizon.HANDHELD_PRESET
        )
        self._station_a = _radio_station_from_config(
            repeater_settings.get("station") or {}, radiohorizon.REPEATER_PRESET
        )
        self._update_parameter_buttons()
        self.profile_widget.set_endpoint_parameters(self._station_a, self._station_b)
        if self._selected_repeater is not None:
            self._repeater_selected(self.repeater_combo.currentIndex())
        if self._known_repeaters:
            self._build_zone_catalog()

    def _update_parameter_buttons(self) -> None:
        if not hasattr(self, "radio_parameters_btn"):
            return
        self.radio_parameters_btn.setText(
            tr("Funkgerät-\nparameter …\n{power:g} W · {height:g} m").format(
                power=self._station_b.power_w, height=self._radio_height
            )
        )
        self.repeater_parameters_btn.setText(
            tr("Relais-\nparameter …\n{power:g} W · {height:g} m").format(
                power=self._station_a.power_w, height=self._repeater_height
            )
        )

    def _edit_endpoint_parameters(self, endpoint: str) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(
            tr("Funkgerät-Parameter") if endpoint == "radio" else tr("Relais-Parameter")
        )
        if endpoint == "radio":
            editor = RadioHorizonDeviceSettingsEditor(
                height_presets=self._radio_height_presets
            )
            editor.set_values({
                "antenna_height_m": self._radio_height,
                "station": self._station_b.__dict__,
            })
        else:
            editor = RadioHorizonRepeaterSettingsEditor()
            editor.set_values({
                "antenna_height_m": self._repeater_height,
                "station": self._station_a.__dict__,
            })
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(editor)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = editor.values()
        if endpoint == "radio":
            self._radio_height = float(values["antenna_height_m"])
            self._station_b = _radio_station_from_config(values["station"], self._station_b)
        else:
            self._repeater_height = float(values["antenna_height_m"])
            self._station_a = _radio_station_from_config(values["station"], self._station_a)
        self._update_parameter_buttons()
        self.profile_widget.set_endpoint_parameters(self._station_a, self._station_b)
        self._update_horizon_rings()
        if self._selected_repeater is not None and self._has_saved_radio_position:
            self._calculate()

    def _run_js_preserving_view(self, js_call: str) -> None:
        """Runs `js_call` (e.g. setZone()/setRepeater()/fitRepeaterAndZone() - each of which
        has its own internal fitBounds()/setView() call) but keeps the map's own current pan/
        zoom exactly as it already was instead of letting that internal call move it - see
        self._map_view_established's own docstring for why the very first call is exempt.
        Captures/restores the view entirely within one synchronous JS execution (a JS-local
        var, not a Python-side round trip through _read_map_view()) - `js_call` runs, in
        between, exactly as it would standalone, so whatever it draws (new zone shapes,
        marker positions, hex grid, ...) still updates correctly; only the resulting
        auto-fit/setView is what gets overridden, immediately, with no visible flicker."""
        if self.map_view is None:
            return
        if not self._map_view_established:
            self._map_view_established = True
            self.map_view.page().runJavaScript(js_call)
            return
        self.map_view.page().runJavaScript(
            "(function(){"
            "var __cpgenSavedCenter=map.getCenter(),__cpgenSavedZoom=map.getZoom();"
            f"{js_call}"
            "map.setView(__cpgenSavedCenter,__cpgenSavedZoom);"
            "})();"
        )

    def _map_title_changed(self, title: str) -> None:
        repeater_prefix = "cpgen-radiohorizon-repeater:"
        if title.startswith(repeater_prefix):
            # A zone repeater marker was clicked directly on the map - select it the same
            # way the dropdown would (see setZone()'s own marker.on('click', ...) in
            # _radiohorizon_map_html()), which in turn re-runs the same zoom/hex-grid
            # pipeline _repeater_selected() already triggers for a dropdown pick.
            key, _, _nonce = title[len(repeater_prefix):].rpartition(",")
            self._select_repeater_by_key(key)
            return
        prefix = "cpgen-radiohorizon:"
        if not title.startswith(prefix):
            return
        try:
            lat_text, lon_text, _nonce = title[len(prefix):].split(",", 2)
            lat, lon = float(lat_text), float(lon_text)
        except ValueError:
            return
        self.radio_coordinates[0].setValue(lat)
        self.radio_coordinates[1].setValue(lon)
        self._has_saved_radio_position = True
        self._save_radio_position()
        if self._selected_repeater is not None:
            self._calculate()

    def _profile_point_clicked(self, fraction: float) -> None:
        """TerrainProfileWidget.point_clicked - marks the clicked terrain-profile sample on
        the map and zooms to the repeater/radio pair it belongs to (see markProfilePoint() in
        _radiohorizon_map_html()). `fraction` (0 at the repeater, 1 at the radio) is
        interpolated between repeaterPoint/radioPoint on the JS side rather than this sample's
        own independently-computed lat/lon, so the marker always lands exactly on the drawn
        line - see mousePressEvent()'s own docstring."""
        if self.map_view is not None:
            self.map_view.page().runJavaScript(f"markProfilePoint({fraction});")

    def _restore_radio_position(self) -> bool:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        latitude = settings.value("radiohorizon/last_radio_latitude")
        longitude = settings.value("radiohorizon/last_radio_longitude")
        try:
            latitude = float(latitude)
            longitude = float(longitude)
        except (TypeError, ValueError):
            return False
        if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
            return False
        self.radio_coordinates[0].setValue(latitude)
        self.radio_coordinates[1].setValue(longitude)
        return True

    def _save_radio_position(self) -> None:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        settings.setValue("radiohorizon/last_radio_latitude", self.radio_coordinates[0].value())
        settings.setValue("radiohorizon/last_radio_longitude", self.radio_coordinates[1].value())
        settings.sync()

    def _radio_coordinates_edited(self) -> None:
        self._has_saved_radio_position = True
        self._save_radio_position()
        if self.map_view is not None:
            self.map_view.page().runJavaScript(
                f"setRadio({self.radio_coordinates[0].value()}, {self.radio_coordinates[1].value()});"
            )
        if self._selected_repeater is not None:
            self._calculate()

    def _map_loaded(self, succeeded: bool) -> None:
        if succeeded and self._has_saved_radio_position and self.map_view is not None:
            self.map_view.page().runJavaScript(
                f"setRadio({self.radio_coordinates[0].value()}, {self.radio_coordinates[1].value()});"
            )
        if succeeded:
            # Only replay _zone_selected() here if the currently selected zone's own repeaters
            # haven't already been calculated - this page-load signal can fire at any point
            # relative to the repeater-fetch/zone-catalog/zone-repeaters startup chain
            # (QWebEngineView's own load time vs. that chain's network/DEM-bound timing isn't
            # ordered), and _zone_selected() always redraws via setZone(), which clears the
            # hex grid and every marker's own status back to "unprocessed" (see clearZone()).
            # Confirmed live: when this fired AFTER the zone's own repeaters (and hex grid)
            # had already finished calculating, it silently wiped that fresh result right back
            # out again - the map ended up looking as if nothing had ever been computed, with
            # no further recalculation triggered since _zone_selected()'s own auto-calculate
            # guard saw this exact zone name as "already calculated" and skipped it.
            payload = self.zone_combo.currentData()
            zone_name = payload[0] if payload else None
            if zone_name != self._zone_repeaters_calculated_for:
                # center_radio=False - this is a startup/replay catch-up, not a genuine
                # interactive zone pick, so it must never override a radio position already
                # restored from a previous session (see _zone_selected()'s own parameter).
                self._zone_selected(self.zone_combo.currentIndex(), center_radio=False)
            self._update_horizon_rings()

    @staticmethod
    def _repeater_state_key(repeater) -> str:
        return "|".join((
            repeater.callsign.casefold(),
            f"{repeater.rx_frequency:.5f}",
            f"{float(repeater.latitude):.5f}",
            f"{float(repeater.longitude):.5f}",
        ))

    def _select_repeater_by_key(self, key: str) -> None:
        """Selects whichever repeater_combo entry has this _repeater_state_key() - see
        _map_title_changed()'s own "cpgen-radiohorizon-repeater:" branch. setCurrentIndex()
        triggers _repeater_selected() through the combo's own currentIndexChanged signal, so
        this alone is enough to reproduce the dropdown's full selection behavior (zoom, hex
        grid, terrain profile) for a map-clicked repeater too.

        repeater_combo itself only ever holds this zone's INSIDE/reachable repeaters (see
        _show_repeaters_in_selector()) - a red (unreachable) marker's own key is never in
        there, so clicking one used to silently do nothing at all. Falls back to
        self._zone_rejected_repeaters (this zone's own rejected_outside_repeaters, stashed by
        _zone_repeaters_completed()) and adds a new, clearly labeled "(unerreichbar)" entry
        for it on demand - explicitly requested: "wenn ich auf ein rotes relais klicke, dann
        möchte ich auch den radiohorizont sehen können" - so its own link/terrain profile
        becomes viewable the same way any other selection's is, without permanently cluttering
        the dropdown with every rejected candidate up front."""
        for index in range(self.repeater_combo.count()):
            repeater = self.repeater_combo.itemData(index)
            if repeater is not None and self._repeater_state_key(repeater) == key:
                self.repeater_combo.setCurrentIndex(index)
                return
        for repeater in self._zone_rejected_repeaters:
            if self._repeater_state_key(repeater) != key:
                continue
            modes = "/".join(sorted(repeater.modes)) or "?"
            location = f" · {repeater.city}" if repeater.city else ""
            self.repeater_combo.addItem(
                f"{repeater.callsign}{location} · {repeater.rx_frequency:.5f} MHz "
                f"({repeater.band}, {modes}) - {tr('unerreichbar')}",
                repeater,
            )
            self.repeater_combo.setEnabled(True)
            self.repeater_combo.setCurrentIndex(self.repeater_combo.count() - 1)
            return

    def _saved_repeater_state_key(self) -> str:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        return str(settings.value("radiohorizon/last_repeater", ""))

    def _save_selected_repeater(self, repeater) -> None:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        settings.setValue("radiohorizon/last_repeater", self._repeater_state_key(repeater))
        settings.sync()

    def _repeaters_fetched(self, known_repeaters: list) -> None:
        self._known_repeaters = list(known_repeaters)
        selectable = [
            repeater for repeater in known_repeaters
            if repeater.latitude is not None and repeater.longitude is not None
            and repeater.rx_frequency > 0
        ]
        selectable.sort(
            key=lambda repeater: (
                repeater.callsign.casefold(), repeater.rx_frequency, repeater.city.casefold()
            )
        )
        saved_key = self._saved_repeater_state_key()
        restored_index = -1
        self.repeater_combo.blockSignals(True)
        self.repeater_combo.clear()
        seen = set()
        for repeater in selectable:
            key = (
                repeater.callsign.casefold(), round(repeater.rx_frequency, 5),
                round(repeater.latitude, 5), round(repeater.longitude, 5),
            )
            if key in seen:
                continue
            seen.add(key)
            modes = "/".join(sorted(repeater.modes)) or "?"
            location = f" · {repeater.city}" if repeater.city else ""
            self.repeater_combo.addItem(
                f"{repeater.callsign}{location} · {repeater.rx_frequency:.5f} MHz "
                f"({repeater.band}, {modes})",
                repeater,
            )
            if self._repeater_state_key(repeater) == saved_key:
                restored_index = self.repeater_combo.count() - 1
        self.repeater_combo.setEnabled(bool(seen))
        if seen:
            selected_index = restored_index if restored_index >= 0 else 0
            self.repeater_combo.setCurrentIndex(selected_index)
            self.repeater_combo.blockSignals(False)
            self._repeater_selected(selected_index)
            self._build_zone_catalog()
        else:
            self.repeater_combo.blockSignals(False)
            QMessageBox.warning(
                self, tr("Radiohorizont"),
                tr("Keine bekannten Relais mit Frequenz und Koordinaten gefunden.")
            )

    def _repeaters_failed(self, message: str) -> None:
        self.repeater_combo.clear()
        self.repeater_combo.addItem(tr("Relaislisten konnten nicht geladen werden"), None)
        QMessageBox.warning(
            self, tr("Radiohorizont"),
            tr("Relaislisten konnten nicht geladen werden: {message}").format(message=message)
        )

    def _show_repeaters_in_selector(self, repeaters_to_show: list) -> None:
        """Replace the visible selector without changing the full zone-candidate inventory."""
        selected_key = (
            self._repeater_state_key(self._selected_repeater)
            if self._selected_repeater is not None else ""
        )
        unique = {}
        for repeater in repeaters_to_show:
            unique[self._repeater_state_key(repeater)] = repeater
        ordered = sorted(
            unique.values(),
            key=lambda repeater: (
                repeater.callsign.casefold(), repeater.rx_frequency,
                (repeater.city or "").casefold(),
            ),
        )
        self.repeater_combo.blockSignals(True)
        self.repeater_combo.clear()
        selected_index = -1
        for repeater in ordered:
            modes = "/".join(sorted(repeater.modes)) or "?"
            location = f" · {repeater.city}" if repeater.city else ""
            self.repeater_combo.addItem(
                f"{repeater.callsign}{location} · {repeater.rx_frequency:.5f} MHz "
                f"({repeater.band}, {modes})",
                repeater,
            )
            if self._repeater_state_key(repeater) == selected_key:
                selected_index = self.repeater_combo.count() - 1
        if ordered:
            selected_index = selected_index if selected_index >= 0 else 0
            self.repeater_combo.setCurrentIndex(selected_index)
            self.repeater_combo.setEnabled(True)
        else:
            self.repeater_combo.addItem(tr("Keine Relais für diese Zone ermittelt"), None)
            self.repeater_combo.setEnabled(False)
        self.repeater_combo.blockSignals(False)
        self._repeater_selected(selected_index if ordered else -1)

    def _repeater_selected(self, _index: int) -> None:
        repeater = self.repeater_combo.currentData()
        self._selected_repeater = repeater
        if repeater is None:
            self._hex_grid_scope = None
            if self.map_view is not None:
                self.map_view.page().runJavaScript("clearHexGrid();")
            self._hex_scope_combo.setEnabled(False)
            self._update_hex_resolution_combo()
            self._update_horizon_rings()
            return
        self._save_selected_repeater(repeater)
        self._frequency = repeater.rx_frequency
        if self.map_view is not None:
            self._run_js_preserving_view(
                f"setRepeater({float(repeater.latitude)}, {float(repeater.longitude)});"
            )
        self._update_horizon_rings()
        # Immediate calculation on selection, no manual "Erreichbarkeit berechnen" button
        # anymore - explicitly requested - but only once a real radio position actually
        # exists (never against the meaningless default 0,0 the spinboxes start at before
        # any map click/manual entry/restored session position).
        if self._has_saved_radio_position:
            self._calculate()
        self._hex_scope_combo.setEnabled(True)
        # A fresh repeater/zone pick always starts back at the automatic, zone-scoped grid -
        # same "Zone" default the combo itself starts on - even if "Relais-Bereich" was
        # picked for a PREVIOUS repeater; blockSignals since setting this programmatically
        # must not itself re-trigger _hex_scope_combo_changed().
        self._hex_scope_combo.blockSignals(True)
        self._hex_scope_combo.setCurrentIndex(0)
        self._hex_scope_combo.blockSignals(False)
        self._start_hex_grid_for_repeater(repeater)

    def _hex_scope_combo_changed(self, _index: int) -> None:
        """"Abdeckung:" dropdown - switches the hex grid (and the resolution-override combo)
        between the automatic, zone-scoped grid and the repeater's own whole geometric range,
        without needing a fresh repeater/zone pick to get back to either one - explicitly
        requested ("umschalter sechsecke in der zone. dropdown statt knopf"), replacing the
        former one-way "🔷 Sechsecke im Relais-Bereich" button."""
        if self._hex_scope_combo.currentData() == "zone":
            if self._selected_repeater is not None:
                self._start_hex_grid_for_repeater(self._selected_repeater)
        else:
            self._show_hex_grid_for_repeater_range()

    def _start_hex_grid_for_repeater(self, repeater) -> None:
        """Draws the full H3 hex-grid coverage for `repeater` against the currently selected
        zone - only once that same zone's own repeaters have already been calculated (see
        _zone_repeaters_calculated_for's own docstring) - explicitly requested: "wenn eine
        Zone ausgewählt ist und die Relais der Zone berechnet wurden": zoom to the minimal
        extent containing the repeater and the zone, draw every H3 cell (not just already-
        computed ones), colored by the same FM quality scale as the terrain profile, with a
        thick outline on a reachable cell. Sets self._hex_grid_scope to this zone/repeater
        pairing and resets self._hex_grid_resolution back to that scope's own adaptive default
        - a fresh automatic trigger always starts over at the default, same as switching zones
        already did before the manual override existed. Runs off-thread
        (_run_hex_grid_worker()/RadioHorizonHexGridWorker) since it may need a fresh Rust
        prewarm for cells no earlier run ever touched."""
        if self.map_view is None:
            return
        payload = self.zone_combo.currentData()
        if not payload or payload[0] != self._zone_repeaters_calculated_for or self._zone_boundary_for_fit is None:
            self._hex_grid_scope = None
            self.map_view.page().runJavaScript("clearHexGrid();")
            self._update_hex_resolution_combo()
            return
        zone_name, polygons, _candidates, _circle = payload
        self._run_js_preserving_view(
            f"fitRepeaterAndZone({float(repeater.latitude)}, {float(repeater.longitude)}, "
            f"{json.dumps(self._zone_boundary_for_fit)});"
        )
        self._hex_grid_scope = {"kind": "zone", "polygons": polygons, "key": zone_name}
        self._hex_grid_resolution = None
        self._run_hex_grid_worker()

    # How far beyond the radio's own currently configured height the whole-repeater-range hex
    # grid reaches - the largest of _update_horizon_rings()'s own 5 Δh rings (0/500/1000/1500/
    # 2000 m), not the height_difference_m=0 base ring - explicitly requested ("relaisbereich
    # bis funkhorizont 2000m rechnen"), so this scope covers the full plausible range a radio
    # with a notably taller antenna could still reach, not just the current configuration's own.
    _WHOLE_RANGE_HEIGHT_MARGIN_M = 2000.0

    def _show_hex_grid_for_repeater_range(self) -> None:
        """"Abdeckung:" dropdown's "Relais-Bereich" entry (see _hex_scope_combo_changed()) -
        compute/show the hex grid across the selected repeater's own ENTIRE range (its
        geometric radio horizon circle out to _WHOLE_RANGE_HEIGHT_MARGIN_M above the radio's
        own configured height) instead of being limited to the current zone's shape.
        Independent of any zone selection - overwrites whichever hex grid (zone- or
        range-scoped) is currently shown, same "latest action wins" behavior the rest of this
        dialog already has, and resets self._hex_grid_resolution back to this new scope's own
        adaptive default."""
        if self.map_view is None or self._selected_repeater is None:
            return
        import radiohorizon
        radius_m = radiohorizon.geometric_radio_horizon_distance_m(
            self._repeater_height, self._radio_height + self._WHOLE_RANGE_HEIGHT_MARGIN_M
        )
        lat = float(self._selected_repeater.latitude)
        lon = float(self._selected_repeater.longitude)
        self._hex_grid_scope = {
            "kind": "range", "lat": lat, "lon": lon, "radius_m": radius_m,
            "key": f"range:{self._repeater_state_key(self._selected_repeater)}",
        }
        self._hex_grid_resolution = None
        self._run_js_preserving_view(f"fitRange({lat}, {lon}, {radius_m});")
        self._run_hex_grid_worker()

    def _run_hex_grid_worker(self) -> None:
        """Resolves self._hex_grid_scope into a concrete cell list (at
        self._hex_grid_resolution, or that scope's own adaptive default while still None) and
        starts RadioHorizonHexGridWorker against it - the single place either trigger path
        (the "Abdeckung:" dropdown's own zone/range switch, see _hex_scope_combo_changed()) or
        picking a different resolution-override combo entry resolves cells, so the latter can
        just call this again
        with self._hex_grid_resolution already updated to re-run the SAME scope at a different
        resolution. A still-running previous hex-grid worker (an earlier repeater
        click, zone switch, or override) is left to finish on its own - never hard-killed (see
        DECISIONS.md #1) - and its result discarded if stale by _hex_grid_completed()'s own
        check."""
        if self.map_view is None or self._hex_grid_scope is None or self._selected_repeater is None:
            return
        import radiohorizon_zones
        scope = self._hex_grid_scope
        if scope["kind"] == "zone":
            cells = radiohorizon_zones.support_cells_for_polygons(
                scope["polygons"], resolution=self._hex_grid_resolution
            )
        else:
            cells = radiohorizon_zones.h3_cells_within_radius(
                scope["lat"], scope["lon"], scope["radius_m"], resolution=self._hex_grid_resolution
            )
        self._update_hex_resolution_combo()
        filters = self._zone_filters()
        self._hex_grid_worker = RadioHorizonHexGridWorker(
            scope["key"], cells, self._selected_repeater, self._station_a, self._station_b,
            self._repeater_height, self._radio_height,
            self._cpgen_config.copernicus_dem_config(), self._cpgen_config.cache_dir,
            float(filters.get("coverage_min_quality_percent", 50.0)), self,
        )
        self._hex_grid_worker.completed.connect(self._hex_grid_completed)
        self._hex_grid_worker.failed.connect(self._hex_grid_failed)
        self._start_worker(self._hex_grid_worker)

    def _hex_grid_completed(self, scope_key: str, cells: list) -> None:
        # A superseded run (scope changed again while this one was still computing) - discard
        # its result rather than draw a now-stale grid over whatever the user is looking at
        # instead, same "let it finish, discard if stale" pattern this file's own background
        # workers already follow elsewhere.
        if (
            self.map_view is None or self._hex_grid_scope is None
            or scope_key != self._hex_grid_scope["key"]
        ):
            return
        self.map_view.page().runJavaScript(f"setHexGrid({json.dumps(cells)});")

    def _hex_grid_failed(self, message: str) -> None:
        QMessageBox.warning(
            self, tr("Radiohorizont"),
            tr("Sechseck-Raster fehlgeschlagen: {message}").format(message=message)
        )

    def _update_hex_resolution_combo(self) -> None:
        """Repopulates the resolution-override combo for self._hex_grid_scope's own current
        area - one item per candidate resolution (radiohorizon_zones.MIN_HEX_GRID_RESOLUTION..
        H3_RESOLUTION), each labeled with radiohorizon_zones.estimated_cell_count()'s own
        cheap estimate and, for anything other than the default (adaptive) resolution, how
        many more cells that is than the default's own count - explicitly requested, so the
        user can see the cost of an override before committing to a real (potentially much
        more expensive) recompute. Disabled entirely while no hex grid scope is active."""
        import math
        import radiohorizon_zones
        self._hex_resolution_combo.blockSignals(True)
        self._hex_resolution_combo.clear()
        scope = self._hex_grid_scope
        if scope is None:
            self._hex_area_label.clear()
            self._hex_resolution_combo.setEnabled(False)
            self._hex_resolution_combo.blockSignals(False)
            return
        if scope["kind"] == "zone":
            area_km2 = radiohorizon_zones.zone_area_km2(scope["polygons"])
        else:
            area_km2 = math.pi * (scope["radius_m"] / 1000.0) ** 2

        # The currently selected zone's OWN area - independent of scope["kind"]: a "range"
        # scope (whole repeater range circle) is usually much bigger than the zone itself, so
        # showing what the SAME resolution would cost over just the zone gives a concrete
        # sense of scale - explicitly requested. None when there's no current zone selection,
        # or the zone's own area already IS the scope area (scope["kind"] == "zone"), which
        # would just repeat the same number for every row.
        zone_area_km2 = None
        zone_name = ""
        zone_payload = self.zone_combo.currentData()
        if zone_payload and scope["kind"] != "zone":
            zone_name, zone_polygons, _candidates, zone_circle = zone_payload
            if zone_polygons:
                zone_area_km2 = radiohorizon_zones.zone_area_km2(zone_polygons)
            elif zone_circle:
                zone_area_km2 = math.pi * zone_circle[2] ** 2

        area_text = tr("Fläche: {area:.0f} km²").format(area=area_km2)
        if zone_area_km2 is not None:
            area_text += tr(" · Zone {name!r}: {area:.0f} km²").format(name=zone_name, area=zone_area_km2)
        self._hex_area_label.setText(area_text)

        default_resolution = radiohorizon_zones.adaptive_hex_grid_resolution(area_km2)
        default_count = radiohorizon_zones.estimated_cell_count(area_km2, default_resolution)
        selected_resolution = (
            self._hex_grid_resolution if self._hex_grid_resolution is not None else default_resolution
        )
        selected_index = 0
        for resolution in range(
            radiohorizon_zones.MIN_HEX_GRID_RESOLUTION, radiohorizon_zones.MAX_HEX_GRID_OVERRIDE_RESOLUTION + 1
        ):
            count = radiohorizon_zones.estimated_cell_count(area_km2, resolution)
            if resolution == default_resolution:
                label = tr("Auflösung {r} (Standard) - ca. {count} Sechsecke").format(r=resolution, count=count)
            else:
                percent_more = round((count / default_count - 1.0) * 100.0)
                label = tr("Auflösung {r} - ca. {count} Sechsecke ({percent:+d} % ggü. Standard)").format(
                    r=resolution, count=count, percent=percent_more,
                )
            if zone_area_km2 is not None:
                zone_count = radiohorizon_zones.estimated_cell_count(zone_area_km2, resolution)
                label += tr(" · bezogen auf Zonenfläche: ca. {count} Sechsecke").format(count=zone_count)
            self._hex_resolution_combo.addItem(label, resolution)
            if resolution == selected_resolution:
                selected_index = self._hex_resolution_combo.count() - 1
        self._hex_resolution_combo.setCurrentIndex(selected_index)
        self._hex_resolution_combo.setEnabled(True)
        self._hex_resolution_combo.blockSignals(False)

    def _recompute_hex_grid_at_selected_resolution(self) -> None:
        """Picking a different entry in the resolution combo (see its own `activated`
        connection above) calls this. A separate "Neu berechnen" button used to be the only
        trigger (so arrow-keying through options couldn't accidentally kick off an expensive
        recompute) - removed once selection alone did the exact same thing, making it
        redundant (explicitly requested both changes)."""
        if self._hex_grid_scope is None:
            return
        self._hex_grid_resolution = self._hex_resolution_combo.currentData()
        self._run_hex_grid_worker()

    # --- Explicit zoom buttons (zoom_row in __init__) - all just runJavaScript() calls onto
    # state the map itself already tracks (zoneSearchBoundary/zoneMarkers/zoneMarkerStatus/
    # repeaterPoint/radioPoint - see _radiohorizon_map_html()), so none of these need their
    # own Python-side bookkeeping beyond what _zone_selected()/_repeater_selected() already
    # maintain (self._zone_boundary_for_fit, self._selected_repeater).

    def _zoom_to_zone(self) -> None:
        if self.map_view is not None:
            self.map_view.page().runJavaScript("fitZone();")

    def _zoom_to_repeater_and_zone(self) -> None:
        if self.map_view is None or self._selected_repeater is None or self._zone_boundary_for_fit is None:
            return
        self.map_view.page().runJavaScript(
            f"fitRepeaterAndZone({float(self._selected_repeater.latitude)}, "
            f"{float(self._selected_repeater.longitude)}, {json.dumps(self._zone_boundary_for_fit)});"
        )

    def _zoom_to_reachable_repeaters(self) -> None:
        if self.map_view is not None:
            self.map_view.page().runJavaScript("fitReachableZoneRepeaters();")

    def _zoom_to_all_repeaters(self) -> None:
        if self.map_view is not None:
            self.map_view.page().runJavaScript("fitAllZoneRepeaters();")

    def _zoom_to_radio_and_repeater(self) -> None:
        if self.map_view is not None:
            self.map_view.page().runJavaScript("fitRepeaterAndRadio();")

    def _update_horizon_rings(self) -> None:
        if self.map_view is None:
            return
        if self._selected_repeater is None:
            self.map_view.page().runJavaScript("setHorizonRings(null, null, []);")
            return
        import radiohorizon
        colors = ("#6a1b9a", "#00838f", "#558b2f", "#f9a825", "#ad1457")
        rings = []
        # The height delta applies to the RADIO's own height, not the repeater's -
        # explicitly requested: this repeater's own real, fixed height is already known,
        # so the useful "what if" question is "how much higher would I (with my radio)
        # need to get for this specific repeater to still be reachable", not "what if this
        # repeater itself were on a taller mast" (a hypothetical about a DIFFERENT
        # repeater, not the one actually selected).
        for height_difference_m, color in zip((0, 500, 1000, 1500, 2000), colors):
            radius_m = radiohorizon.geometric_radio_horizon_distance_m(
                self._repeater_height, self._radio_height + height_difference_m
            )
            rings.append({
                "height_m": height_difference_m,
                "radius_m": radius_m,
                "radius_km": radius_m / 1000.0,
                "color": color,
            })
        self.map_view.page().runJavaScript(
            f"setHorizonRings({float(self._selected_repeater.latitude)}, "
            f"{float(self._selected_repeater.longitude)}, {json.dumps(rings)});"
        )

    def _build_zone_catalog(self) -> None:
        """Resolve configured GEO polygons and selected OV Voronoi cells off-thread."""
        definition_index = int(self.device_combo.currentData() or 0)
        self._zone_catalog_generation += 1
        generation = self._zone_catalog_generation
        self.zone_combo.clear()
        self.zone_combo.addItem(tr("Zonen werden ermittelt …"), None)
        self.zone_combo.setEnabled(False)
        self._zone_catalog_worker = RadioHorizonZoneCatalogWorker(
            generation, self._cpgen_config, definition_index, self._known_repeaters, self
        )
        self._zone_catalog_workers.append(self._zone_catalog_worker)
        self._zone_catalog_worker.completed.connect(self._zone_catalog_ready)
        self._zone_catalog_worker.failed.connect(self._zone_catalog_failed)
        self._zone_catalog_worker.finished.connect(
            lambda worker=self._zone_catalog_worker: self._zone_catalog_workers.remove(worker)
            if worker in self._zone_catalog_workers else None
        )
        self._start_worker(self._zone_catalog_worker)

    def _saved_zone_name(self) -> str:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        return str(settings.value("radiohorizon/last_zone", ""))

    def _save_zone_selection(self, zone_name: str) -> None:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        settings.setValue("radiohorizon/last_zone", zone_name)
        settings.sync()

    def _zone_catalog_ready(self, generation: int, catalog: list) -> None:
        if generation != self._zone_catalog_generation:
            return
        self._zone_catalog = catalog
        saved_zone_name = self._saved_zone_name()
        self.zone_combo.blockSignals(True)
        self.zone_combo.clear()
        restored_index = -1
        for name, polygons, scoped, circle in catalog:
            self.zone_combo.addItem(name, (name, polygons, scoped, circle))
            if name == saved_zone_name:
                restored_index = self.zone_combo.count() - 1
        self.zone_combo.setEnabled(bool(catalog))
        if not catalog:
            self.zone_combo.addItem(tr("Keine aktivierte GEO-, DOK- oder Distriktzone vorhanden"), None)
        elif restored_index >= 0:
            self.zone_combo.setCurrentIndex(restored_index)
        self.zone_combo.blockSignals(False)
        # A fresh catalog (initial load, or a device change that can change both the
        # candidate scoping AND the antenna/station parameters any previous calculation used)
        # means even a same-named zone's own already-calculated result no longer counts as
        # current - _zone_selected()'s own guard only skips recalculating a zone name it
        # already has a result for, so clearing this here is what makes the newly (re)selected
        # zone actually recalculate instead of trusting a now-possibly-stale one.
        self._zone_repeaters_calculated_for = None
        # center_radio=False - a catalog rebuild (startup or a device change) re-selecting
        # the same zone name isn't a genuine interactive pick either; see _zone_selected()'s
        # own parameter.
        self._zone_selected(self.zone_combo.currentIndex(), center_radio=False)

    def _zone_catalog_failed(self, generation: int, message: str) -> None:
        if generation != self._zone_catalog_generation:
            return
        self.zone_combo.clear()
        self.zone_combo.addItem(tr("Zonen konnten nicht ermittelt werden"), None)
        QMessageBox.warning(
            self, tr("Radiohorizont"),
            tr("Zonenkatalog fehlgeschlagen: {message}").format(message=message)
        )

    def _zone_filters(self) -> dict[str, Any]:
        definitions = self._cpgen_config.codeplugs()
        definition_index = self.device_combo.currentData()
        if isinstance(definition_index, int) and 0 <= definition_index < len(definitions):
            return definitions[definition_index][1].zone_filters
        return {}

    def _zone_selected(self, _index: int, *, center_radio: bool = True) -> None:
        payload = self.zone_combo.currentData()
        zone_name = payload[0] if payload else None
        if zone_name is not None:
            self._save_zone_selection(zone_name)
        if self.map_view is not None:
            if not payload:
                self._zone_boundary_for_fit = None
                # clearZone()'s own JS always wipes the hex grid too (it calls
                # clearHexGrid() unconditionally) - keep this side's own tracking consistent
                # with that, regardless of which kind of scope was showing.
                if self._hex_grid_scope is not None:
                    self._hex_grid_scope = None
                    self._update_hex_resolution_combo()
                self.map_view.page().runJavaScript("clearZone();")
            else:
                import radiohorizon_zones
                _zone_name, polygons, candidates, circle = payload
                boundary, search_boundary, displayed = radiohorizon_zones.zone_map_data(
                    polygons, candidates
                )
                self._zone_boundary_for_fit = boundary
                marker_data = [
                    {
                        "key": self._repeater_state_key(repeater),
                        "lat": float(repeater.latitude),
                        "lon": float(repeater.longitude),
                        "label": f"{repeater.callsign} · {repeater.rx_frequency:.5f} MHz",
                    }
                    for repeater in displayed
                ]
                circle_data = (
                    {"lat": circle[0], "lon": circle[1], "radius_km": circle[2]} if circle else None
                )
                self._run_js_preserving_view(
                    f"setZone({json.dumps(boundary)}, {json.dumps(search_boundary)}, "
                    f"{json.dumps(marker_data)}, {json.dumps(circle_data)});"
                )
        # Automatically calculates the newly current zone's own repeaters - explicitly
        # requested to replace the former manual "Relais der Zone ermitteln" button entirely -
        # unless it's the very one already calculated or currently being calculated (skips a
        # redundant recompute e.g. when _zone_catalog_ready() restores the same zone that was
        # already current, or when _zone_repeaters_completed() calls back into this method for
        # the SAME zone it just finished - see its own docstring on why that call has to happen
        # at all). Independent of the map_view branch above - a missing QWebEngineView
        # shouldn't also disable the actual calculation.
        if payload and zone_name not in (self._zone_being_calculated, self._zone_repeaters_calculated_for):
            if center_radio:
                self._center_radio_on_zone(payload)
            self._calculate_zone_repeaters()

    def _center_radio_on_zone(self, payload) -> None:
        """Moves the radio position to the zone's own geometric center - explicitly requested,
        for a genuinely new interactive zone pick only (see _zone_selected()'s own
        `center_radio` parameter - its two startup/replay call sites pass center_radio=False
        so this never overwrites a radio position already restored from a previous session)."""
        import radiohorizon_zones
        _zone_name, polygons, _candidates, circle = payload
        circle_center = (circle[0], circle[1]) if circle else None
        lat, lon = radiohorizon_zones.zone_centroid(polygons, circle_center)
        self.radio_coordinates[0].setValue(lat)
        self.radio_coordinates[1].setValue(lon)
        self._has_saved_radio_position = True
        self._save_radio_position()
        if self.map_view is not None:
            self._run_js_preserving_view(f"setRadio({lat}, {lon});")
        if self._selected_repeater is not None:
            self._calculate()

    def _calculate_zone_repeaters(self) -> None:
        """Only ever called from _zone_selected() above now - its own guard there is what
        decides WHEN this runs, both at dialog start (_zone_catalog_ready()'s restore) and on
        every later zone change, so this itself no longer needs its own "already drawn" call
        into _zone_selected() first (the caller just did that immediately before)."""
        payload = self.zone_combo.currentData()
        if not payload:
            return
        zone_name, polygons, candidates, _circle = payload
        filters = self._zone_filters()
        self._zone_being_calculated = zone_name
        self._zone_repeaters_calculated_for = None
        self._zone_worker = RadioHorizonZoneWorker(
            zone_name, polygons, candidates, self._station_a, self._station_b,
            self._repeater_height, self._radio_height,
            self._cpgen_config.copernicus_dem_config(), self._cpgen_config.cache_dir,
            float(filters.get("coverage_min_quality_percent", 50.0)), self,
        )
        self._zone_worker.completed.connect(self._zone_repeaters_completed)
        self._zone_worker.failed.connect(self._zone_repeaters_failed)
        self._start_worker(self._zone_worker)

    def _zone_repeaters_completed(self, result) -> None:
        self._zone_repeaters_calculated_for = self._zone_being_calculated
        # _zone_selected() (rebuilds zoneMarkers fresh via setZone() - needed before
        # setZoneStatuses() below can paint them) MUST run BEFORE _show_repeaters_in_selector()
        # here, not after - setZone()'s own JS zooms to the plain zone extent at its own end,
        # which would otherwise overwrite (last call wins) the zone+repeater zoom
        # _show_repeaters_in_selector() -> _repeater_selected() -> _start_hex_grid_for_repeater()
        # performs via fitRepeaterAndZone() - explicitly requested: after startup's data
        # restore and this very calculation finish, the map must end up zoomed exactly as if
        # the configured repeater had just been freshly selected, not zoomed to the bare zone.
        self._zone_selected(self.zone_combo.currentIndex())
        self._show_repeaters_in_selector(list(result.repeaters))
        self._zone_rejected_repeaters = list(result.rejected_outside_repeaters)
        if self.map_view is not None:
            statuses = {}
            for repeater in result.inside_repeaters:
                statuses[self._repeater_state_key(repeater)] = "inside"
            for repeater in result.accepted_outside_repeaters:
                statuses[self._repeater_state_key(repeater)] = "reachable"
            for repeater in result.rejected_outside_repeaters:
                statuses[self._repeater_state_key(repeater)] = "unreachable"
            self.map_view.page().runJavaScript(f"setZoneStatuses({json.dumps(statuses)});")

    def _zone_repeaters_failed(self, message: str) -> None:
        QMessageBox.warning(
            self, tr("Radiohorizont"),
            tr("Zonenberechnung fehlgeschlagen: {message}").format(message=message)
        )

    def _calculate(self) -> None:
        import h3
        import radiohorizon
        import radiohorizon_zones
        if self._selected_repeater is None:
            return
        self._has_saved_radio_position = True
        self._save_radio_position()
        repeater_location = (
            float(self._selected_repeater.latitude), float(self._selected_repeater.longitude)
        )
        repeater_cell = h3.latlng_to_cell(*repeater_location, radiohorizon_zones.H3_RESOLUTION)
        repeater_lat, repeater_lon = h3.cell_to_latlng(repeater_cell)
        a = radiohorizon.GeoPoint(repeater_lat, repeater_lon, self._repeater_height)
        b = radiohorizon.GeoPoint(
            self.radio_coordinates[0].value(), self.radio_coordinates[1].value(),
            self._radio_height,
        )
        self._worker = RadioHorizonWorker(
            a, b, self._station_a, self._station_b, self._frequency,
            self._cpgen_config.copernicus_dem_config(), repeater_location, self,
        )
        self._worker.completed.connect(self._completed)
        self._worker.failed.connect(self._failed)
        self._start_worker(self._worker)

    def _completed(self, result) -> None:
        # The numeric breakdown (quality/distance/clearance/dB figures) is drawn directly
        # onto profile_widget as an annotation band instead of written here as text -
        # explicitly requested.
        self.profile_widget.set_result(result, self._station_a, self._station_b)

    def _failed(self, message: str) -> None:
        QMessageBox.warning(
            self, tr("Radiohorizont"), tr("Berechnung fehlgeschlagen: {message}").format(message=message)
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._busy_overlay.isVisible():
            self._busy_overlay.setGeometry(self.rect())
            self._center_busy_popup()

    def _center_busy_popup(self) -> None:
        self._busy_popup.adjustSize()
        size = self._busy_popup.sizeHint()
        self._busy_popup.setGeometry(
            (self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
            size.width(), size.height(),
        )

    def _set_busy(self, busy: bool) -> None:
        """Grays out and disables every interactive area (controls, map/profile, the Close
        button) and shows a "Bitte warten" popup while at least one background worker of any
        kind is running here - explicitly requested. Reference-counted (_busy_count), not a
        plain boolean, since more than one worker can genuinely overlap (see _busy_count's own
        docstring). A disabled ancestor here doesn't lose any child widget's own finer-grained
        enabled state (e.g. repeater_combo/zone_combo's own conditional setEnabled() calls
        elsewhere): Qt only ever touches a widget's OWN enabled flag via its own setEnabled()
        call - an ancestor being disabled just makes isEnabled() report False on top of that
        without changing it - so re-enabling the ancestor here restores exactly whatever each
        child's own state already was, not necessarily "enabled".
        The overlay covers the whole dialog for the "grau machen" half of the request - the
        map (a QWebEngineView, rendering independently of Qt's own disabled-widget palette)
        would otherwise stay full-color even while genuinely disabled underneath it."""
        self._busy_count = max(0, self._busy_count + (1 if busy else -1))
        is_busy = self._busy_count > 0
        for widget in (self._controls_scroll, self._content_splitter, self._close_button_box):
            widget.setEnabled(not is_busy)
        if is_busy:
            self._busy_overlay.setGeometry(self.rect())
            self._busy_overlay.raise_()
            self._busy_overlay.show()
            self._center_busy_popup()
            self._busy_popup.raise_()
            self._busy_popup.show()
            self._busy_cancel_btn.setEnabled(True)
        else:
            self._busy_overlay.hide()
            self._busy_popup.hide()

    def _cancel_running_workers(self) -> None:
        """Cooperative cancel() on every one of this dialog's own workers that supports it -
        RadioHorizonZoneWorker/RadioHorizonHexGridWorker/RadioHorizonRepeaterWorker, see each
        of their own docstrings. RadioHorizonWorker (the single-link calculation) and
        RadioHorizonZoneCatalogWorker are left to just run to completion - both are normally
        quick, and this dialog already discards a superseded/stale result from either safely
        (DECISIONS.md #1 - no worker here is ever hard-killed)."""
        for worker in (self._repeater_worker, self._zone_worker, self._hex_grid_worker):
            if worker is not None and worker.isRunning():
                worker.cancel()

    def _cancel_busy_operation(self) -> None:
        """"Abbrechen" in the busy popup - explicitly requested: cancel whatever's running,
        wipe every already-computed piece of map information (a partial/stale result finishing
        moments later, from a worker that hadn't yet reached its own next cancel_event check,
        would otherwise look like this button did nothing), and tell the user a fresh selection
        will recompute. The busy popup itself stays up until the cancelled worker(s) actually
        stop and their own `finished` signal clears it (see _start_worker()) - cooperative
        cancellation only takes effect the next time each one polls its own cancel_event."""
        self._busy_cancel_btn.setEnabled(False)
        self._cancel_running_workers()
        self._zone_being_calculated = None
        self._zone_repeaters_calculated_for = None
        if self.map_view is not None:
            self.map_view.page().runJavaScript("clearHexGrid(); resetZoneMarkerStatuses();")
        # "Angefordert", not "abgebrochen" - cancellation is cooperative (cancel_event is
        # only polled between candidates/zones, see radiohorizon_zones.py's own
        # _check_cancelled()), so whatever candidate a worker thread is already mid-way
        # through when this fires still runs to its own natural completion first (confirmed
        # live: claiming it was already done here, while the busy popup then stayed up for
        # much longer, read as "Abbrechen doesn't actually do anything"). The busy popup
        # itself is the honest "still working" indicator - it alone clears once every
        # cancelled worker's own `finished` signal actually fires (see _start_worker()).
        QMessageBox.information(
            self, tr("Radiohorizont"),
            tr(
                "Abbruch angefordert - der aktuell laufende Kandidat wird noch zu Ende "
                "berechnet. Bei erneuter Auswahl wird neu berechnet."
            )
        )

    def _start_worker(self, worker: _LowPriorityThread) -> None:
        """Starts any of this dialog's own background workers with _set_busy() bracketing
        already wired up - QThread's own `finished` signal (unlike each worker's own
        completed/failed signals) fires exactly once no matter how run() ends, so this alone
        keeps _busy_count correctly paired with every worker this dialog ever starts,
        without touching each worker's own completion handler."""
        self._set_busy(True)
        worker.finished.connect(lambda: self._set_busy(False))
        worker.start()

    def closeEvent(self, event) -> None:
        running = (
            (self._worker is not None and self._worker.isRunning())
            or (self._zone_worker is not None and self._zone_worker.isRunning())
            or any(worker.isRunning() for worker in self._zone_catalog_workers)
            or (self._repeater_worker is not None and self._repeater_worker.isRunning())
            or (self._hex_grid_worker is not None and self._hex_grid_worker.isRunning())
        )
        if running:
            QMessageBox.information(
                self, tr("Hintergrundarbeit läuft"),
                tr("Bitte warten, bis Relaislisten beziehungsweise Geländeprofil geladen sind.")
            )
            event.ignore()
            return
        super().closeEvent(event)


class GeneralTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        import radiohorizon

        self._radio_height_presets = dict(
            radiohorizon.DEFAULT_RADIO_ANTENNA_HEIGHT_PRESETS_M
        )
        # Saved as "expert_mode:" (config.CpgenConfig.expert_mode) - defaults True (see
        # set_values() below) so an existing config saved before this field existed keeps
        # behaving exactly as before. Affects two things: the GUI's own per-codeplug
        # override sections (hidden entirely while off - see
        # CodeplugsEditor/CodeplugWidget.set_expert_mode()) and codeplug generation itself
        # (config.CpgenConfig.codeplugs(ignore_overrides=True) while off - see
        # MainWindow._generate_codeplugs()/cpgen.main()'s own "expert_mode"-derived default
        # for a plain CLI run of the same file).
        self.expert_mode_check = QCheckBox(
            tr(
                "Expert-Modus (zeigt Codeplug-eigene Überschreibungen der globalen Einstellungen "
                "und macht sie bei der Codeplug-Generierung nutzbar)"
            )
        )
        # Explicitly requested: "logmeldungen klar klassifizieren nach debug info warning
        # error und im expert mode im allgemein-tab den loglevel einstellbar machen" -
        # replaces the old plain "Ausführliches Generierungsprotokoll" boolean (DEBUG here is
        # that exact same verbosity - detailed zone/Rust messages - now one tier among four
        # instead of a single on/off switch). See log_levels.py for the actual classification/
        # filtering this drives.
        import log_levels
        self.log_level_combo = QComboBox()
        self.log_level_combo.addItems(log_levels.LOG_LEVELS)
        self.log_level_combo.setCurrentText(log_levels.DEFAULT_LOG_LEVEL)
        self.log_level_combo.setToolTip(
            tr(
                "DEBUG: detaillierte Zonen-/Rust-Meldungen (frühere \"Ausführliches "
                "Generierungsprotokoll\"-Option). INFO: normale Fortschrittsmeldungen. "
                "WARNING: nur Probleme, die die Generierung nicht verhindern. ERROR: nur "
                "Meldungen, die die Codeplug-Erzeugung tatsächlich verhindern. "
                "Fortschrittsbalken bleiben in jeder Stufe aktiv."
            )
        )
        self._log_level_label = QLabel(tr("Log-Level:"))
        log_level_row = QHBoxLayout()
        log_level_row.addWidget(self._log_level_label)
        log_level_row.addWidget(self.log_level_combo)
        log_level_row.addStretch(1)
        self.expert_mode_check.setChecked(True)
        self.expert_mode_check.setToolTip(
            tr(
                "Aus: blendet auf Codeplug-Ebene alle Bereiche aus, in denen globale "
                "Einstellungen überschrieben werden können (inkl. deren Aktivieren-Checkbox), "
                "und die eigentliche Codeplug-Generierung baut jedes Codeplug so, als gäbe es "
                "diese Überschreibungen gar nicht - nur die globalen Einstellungen zählen dann. "
                "Bereits konfigurierte Überschreibungen bleiben dabei unverändert in der "
                "gespeicherten Konfiguration erhalten, sie werden nur nicht angezeigt und nicht "
                "verwendet, solange der Expert-Modus aus ist."
            )
        )
        self.callsign_edit = QLineEdit()
        self.output_dir_edit = QLineEdit()
        output_browse_btn = QPushButton(tr("Durchsuchen…"))
        output_browse_btn.clicked.connect(self._browse_output_dir)
        output_reset_btn = QPushButton(tr("Reset auf Standard"))
        output_reset_btn.setToolTip(
            tr("Setzt zurück auf {default} - denselben Wert, den eine neu angelegte Konfiguration verwendet.")
            .format(default=DEFAULT_OUTPUT_DIR)
        )
        output_reset_btn.clicked.connect(lambda: self.output_dir_edit.setText(str(DEFAULT_OUTPUT_DIR)))
        output_dir_row = QHBoxLayout()
        output_dir_row.addWidget(self.output_dir_edit)
        output_dir_row.addWidget(output_browse_btn)
        output_dir_row.addWidget(output_reset_btn)
        self.cache_dir_edit = QLineEdit()
        browse_btn = QPushButton(tr("Durchsuchen…"))
        browse_btn.clicked.connect(self._browse_cache_dir)
        cache_reset_btn = QPushButton(tr("Reset auf Standard"))
        cache_reset_btn.setToolTip(
            tr("Setzt zurück auf {default} - denselben Wert, den eine neu angelegte Konfiguration verwendet.")
            .format(default=DEFAULT_CACHE_DIR)
        )
        cache_reset_btn.clicked.connect(lambda: self.cache_dir_edit.setText(str(DEFAULT_CACHE_DIR)))
        cache_dir_row = QHBoxLayout()
        cache_dir_row.addWidget(self.cache_dir_edit)
        cache_dir_row.addWidget(browse_btn)
        cache_dir_row.addWidget(cache_reset_btn)

        self.max_cache_age_spin = QSpinBox()
        self.max_cache_age_spin.setRange(0, 3650)
        self.max_cache_age_spin.setSuffix(tr(" Tage"))

        self.request_timeout_spin = QDoubleSpinBox()
        self.request_timeout_spin.setRange(1, 600)
        self.request_timeout_spin.setSuffix(" s")

        # Overrides the default "cpgen-radio/<version> (<github-url>; <contact>)" User-
        # Agent for EVERY live data source below (repeaterbook.com/repeatermap.de/
        # radioid.net/geoapi.world/BrandMeister) - not a per-source setting, see
        # config.CpgenConfig.user_agent_override's own docstring. Expert-Modus only (see
        # set_expert_mode()) - the identifying string an API sees isn't something a normal
        # setup ever needs to touch.
        self.user_agent_override_edit = QLineEdit()

        # A configured token/key is never written back into its own edit field (see
        # set_values()) - only a hint label says one is stored, so it can't be read off the
        # screen (a shoulder-surf, a screen-share, a screenshot) the way a filled-in field
        # would. self._stored_secrets holds the actual value each field started with, so
        # values() can tell "left empty, keep what's on disk" apart from "explicitly typed
        # something new, overwrite it" - an empty field alone would otherwise be ambiguous
        # between those two (see values()'s own docstring... see _resolve_secret()).
        self._stored_secrets: dict[str, str] = {}
        # Each hint also gets its own "🗑 Löschen" button (visible only alongside the hint
        # itself - nothing meaningful to delete otherwise) - explicitly requested: "jeweils
        # ein knopf zum löschen der gespeicherten API-Keys einbauen". Clicking it clears
        # _stored_secrets[storage_key] (not just the - already empty - edit field), so
        # _resolve_secret()'s own "empty field means keep what's stored" fallback has
        # nothing left to fall back to and values() genuinely omits this token/key on the
        # next save, rather than silently keeping the old one - see _delete_stored_secret().
        self.repeaterbook_token_edit = QLineEdit()
        self.repeaterbook_token_hint = QLabel(tr("🔒 Token hinterlegt (zum Ändern neues eingeben)"))
        self.repeaterbook_token_hint.setVisible(False)
        self.repeaterbook_token_delete_btn = QPushButton(tr("🗑 Löschen"))
        self.repeaterbook_token_delete_btn.setVisible(False)
        self.repeatermap_token_edit = QLineEdit()
        self.repeatermap_token_hint = QLabel(tr("🔒 Token hinterlegt (zum Ändern neues eingeben)"))
        self.repeatermap_token_hint.setVisible(False)
        self.repeatermap_token_delete_btn = QPushButton(tr("🗑 Löschen"))
        self.repeatermap_token_delete_btn.setVisible(False)
        self.radioid_token_edit = QLineEdit()
        self.radioid_token_hint = QLabel(tr("🔒 Token hinterlegt (zum Ändern neues eingeben)"))
        self.radioid_token_hint.setVisible(False)
        self.radioid_token_delete_btn = QPushButton(tr("🗑 Löschen"))
        self.radioid_token_delete_btn.setVisible(False)
        self.geoapi_world_key_edit = QLineEdit()
        self.geoapi_world_key_hint = QLabel(tr("🔒 Key hinterlegt (zum Ändern neuen eingeben)"))
        self.geoapi_world_key_hint.setVisible(False)
        self.geoapi_world_key_delete_btn = QPushButton(tr("🗑 Löschen"))
        self.geoapi_world_key_delete_btn.setVisible(False)
        for storage_key, edit, hint, delete_btn in (
            ("repeaterbook", self.repeaterbook_token_edit, self.repeaterbook_token_hint, self.repeaterbook_token_delete_btn),
            ("repeatermap", self.repeatermap_token_edit, self.repeatermap_token_hint, self.repeatermap_token_delete_btn),
            ("radioid", self.radioid_token_edit, self.radioid_token_hint, self.radioid_token_delete_btn),
            ("geoapi_world", self.geoapi_world_key_edit, self.geoapi_world_key_hint, self.geoapi_world_key_delete_btn),
        ):
            delete_btn.clicked.connect(
                lambda _checked=False, k=storage_key, e=edit, h=hint, b=delete_btn: self._delete_stored_secret(k, e, h, b)
            )

        self.radiohorizon_repeater_editor = RadioHorizonRepeaterSettingsEditor()
        radiohorizon_box = QGroupBox(tr("Radiohorizont"))
        radiohorizon_layout = QVBoxLayout(radiohorizon_box)
        radiohorizon_layout.addWidget(_wrapped_label(tr(
            "Relaisseitige Standardannahmen für die Reichweitenberechnung. Die Werte des "
            "Funkgeräts stehen unter Geräte-Standardwerte und sind pro Codeplug überschreibbar. "
            "ERP/EIRP können "
            "direkt angegeben werden; bei Komponenten gilt Sendeleistung minus Kabelverlust "
            "plus Antennengewinn. Die Preset-Kabelverluste sind Näherungen für 430 MHz."
        )))
        radiohorizon_layout.addWidget(self.radiohorizon_repeater_editor)
        self._radiohorizon_box = radiohorizon_box

        # "Zugänge prüfen" - a live reachability check for every CONNECTIVITY_SOURCES entry
        # (see ConnectivityCheckWorker's own docstring), run ONLY on an explicit click of
        # connectivity_check_btn - never automatically (not on tab-show/startup, not on
        # editing a token/User-Agent field) so cpgen never makes a live request - and
        # possibly trips repeaterbook.com's own rate-limit cooldown - without the user
        # deliberately asking for one.
        self._connectivity_worker: "ConnectivityCheckWorker | None" = None
        self.connectivity_table = QTableWidget(len(CONNECTIVITY_SOURCES), 2)
        self.connectivity_table.setHorizontalHeaderLabels([tr("Quelle"), tr("Status")])
        self.connectivity_table.verticalHeader().setVisible(False)
        self.connectivity_table.horizontalHeader().setStretchLastSection(True)
        self.connectivity_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.connectivity_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        for row, source_name in enumerate(CONNECTIVITY_SOURCES):
            self.connectivity_table.setItem(row, 0, QTableWidgetItem(source_name))
            self.connectivity_table.setItem(row, 1, QTableWidgetItem(tr("noch nicht geprüft")))
        self.connectivity_table.resizeRowsToContents()
        self.connectivity_check_btn = QPushButton(tr("🔌 Zugänge prüfen"))
        self.connectivity_check_btn.setToolTip(
            tr(
                "Prüft live, ob jede Datenquelle mit den aktuellen Zugangsdaten erreichbar ist - "
                "eine kleine, gezielte Anfrage je Quelle, kein voller Datenabruf. Läuft nur auf "
                "Knopfdruck, nie automatisch."
            )
        )
        self.connectivity_check_btn.clicked.connect(self._check_connectivity)

        self._form = QFormLayout(self)
        self._cache_dir_row = cache_dir_row
        self._radioid_header = QLabel("<b>radioid.net</b>")
        self._geoapi_header = QLabel(
            f"<b>geoapi.world</b> ({tr('Ortsnamen in geo_zones/OV-Frequenzen')})"
        )

        self._form.addRow(tr("Rufzeichen (für API-Zugriffe):"), self.callsign_edit)
        self._form.addRow(tr("Codeplug-Ausgabeverzeichnis:"), output_dir_row)
        self._form.addRow(tr("Cache-Verzeichnis:"), cache_dir_row)
        self._form.addRow(tr("Max. Cache-Alter:"), self.max_cache_age_spin)
        self._form.addRow(tr("HTTP-Timeout:"), self.request_timeout_spin)
        self.user_agent_override_edit.setToolTip(
            tr(
                "Überschreibt den Standard-User-Agent (\"{default}\") bei JEDER "
                "Anfrage an repeaterbook.com, repeatermap.de, radioid.net, geoapi.world und "
                "BrandMeister - nicht nur eine einzelne Quelle."
            ).format(default=DEFAULT_USER_AGENT)
        )
        self._form.addRow(tr("User-Agent-Override (optional, für alle Quellen):"), self.user_agent_override_edit)
        # Explicitly requested: "hinweis, dass man speichern muss, um die neuen tokens zu
        # setzen" - a newly typed token/key only becomes the ACTUAL stored value once this
        # config is saved (see save_file(), which calls collect() - capturing whatever's
        # currently typed here - BEFORE writing to disk) - until then, the "🔒 ... hinterlegt"
        # hint below still describes whatever was last saved, not what's currently typed,
        # which could otherwise read as "my new token wasn't accepted".
        self._form.addRow(_wrapped_label(tr(
            "Ein neu eingegebener Token/Key wird erst beim nächsten Speichern der Konfiguration "
            "übernommen - bis dahin zeigt \"🔒 ... hinterlegt\" weiterhin den zuletzt gespeicherten "
            "Stand."
        )))
        self._form.addRow(QLabel("<b>repeaterbook.com</b>"))
        self.repeaterbook_token_edit.setToolTip(
            tr(
                "Ohne Token wird repeaterbook.com als Quelle übersprungen (keine Anfrage, kein "
                "Cache) - die anderen Quellen (BrandMeister, radioid.net, repeatermap.de) "
                "liefern weiterhin Daten."
            )
        )
        repeaterbook_api_link = QLabel(f'<a href="https://www.repeaterbook.com/user/api_apps.php">{tr("Token anfordern")}</a>')
        repeaterbook_api_link.setOpenExternalLinks(True)
        repeaterbook_api_link.setToolTip("https://www.repeaterbook.com/user/api_apps.php")
        repeaterbook_token_row = QHBoxLayout()
        repeaterbook_token_row.addWidget(self.repeaterbook_token_hint)
        repeaterbook_token_row.addWidget(self.repeaterbook_token_delete_btn)
        repeaterbook_token_row.addWidget(repeaterbook_api_link)
        repeaterbook_token_row.addWidget(self.repeaterbook_token_edit)
        self._form.addRow(tr("App-Token (optional):"), repeaterbook_token_row)
        self._form.addRow(QLabel(
            f"<b>repeatermap.de</b> ({tr('parallel zu repeaterbook.com, nur Deutschland')})"
        ))
        self.repeatermap_token_edit.setToolTip(
            tr(
                "Token auf Anfrage über das Kontaktformular auf repeatermap.de - keine "
                "Selbstregistrierung. Ohne Token wird diese Quelle einfach übersprungen."
            )
        )
        repeatermap_api_link = QLabel(f'<a href="https://repeatermap.de/Imprint.php">{tr("Token anfordern")}</a>')
        repeatermap_api_link.setOpenExternalLinks(True)
        repeatermap_api_link.setToolTip("https://repeatermap.de/Imprint.php")
        repeatermap_token_row = QHBoxLayout()
        repeatermap_token_row.addWidget(self.repeatermap_token_hint)
        repeatermap_token_row.addWidget(self.repeatermap_token_delete_btn)
        repeatermap_token_row.addWidget(repeatermap_api_link)
        repeatermap_token_row.addWidget(self.repeatermap_token_edit)
        self._form.addRow(tr("API-Token (optional):"), repeatermap_token_row)
        self._form.addRow(self._radioid_header)
        # Unlike repeaterbook.com/repeatermap.de above, a missing token here is NOT treated
        # as "skip this source" anywhere (radioid.check_connectivity()/radioid.Radioid's own
        # requests both work anonymously) - explicitly requested: "bei radioid ist kein
        # token hinterlegt. bei geoapi auch nicht. ... ist bei denen beiden auch nicht
        # notwendig. sie können auch so abgefragt werden."
        self.radioid_token_edit.setToolTip(
            tr(
                "Optional - radioid.net liefert auch ohne Token Ergebnisse (anonyme Anfrage). "
                "Ein Token erhöht nur das Anfragelimit."
            )
        )
        self._radioid_token_row = QHBoxLayout()
        self._radioid_token_row.addWidget(self.radioid_token_hint)
        self._radioid_token_row.addWidget(self.radioid_token_delete_btn)
        self._radioid_token_row.addWidget(self.radioid_token_edit)
        self._form.addRow(tr("API-Token (optional):"), self._radioid_token_row)
        self._form.addRow(self._geoapi_header)
        self.geoapi_world_key_edit.setToolTip(
            tr(
                "Optional - geoapi.world liefert auch ohne Key Ergebnisse (anonyme Anfrage). "
                "Ein Key erhöht nur das Anfragelimit."
            )
        )
        self._geoapi_key_row = QHBoxLayout()
        self._geoapi_key_row.addWidget(self.geoapi_world_key_hint)
        self._geoapi_key_row.addWidget(self.geoapi_world_key_delete_btn)
        self._geoapi_key_row.addWidget(self.geoapi_world_key_edit)
        self._form.addRow(tr("API-Key (optional):"), self._geoapi_key_row)
        self._form.addRow(self._radiohorizon_box)

        # Radio Horizon background planner: on/off + worker count. Both are saved in the
        # config file; MainWindow wires them to radiohorizon_background (see
        # MainWindow._on_background_enabled_clicked()/_on_background_workers_changed()).
        import radiohorizon_background
        self.background_enabled_check = QCheckBox(tr("Hintergrundberechnung aktiv"))
        self.background_enabled_check.setChecked(True)
        self.background_workers_spin = QSpinBox()
        self.background_workers_spin.setRange(1, radiohorizon_background.max_workers())
        self.background_workers_spin.setValue(radiohorizon_background.default_workers())
        self.background_workers_spin.setToolTip(tr(
            "Anzahl paralleler Worker der Hintergrundberechnung (1 bis Anzahl logischer "
            "Kerne inkl. Hyperthreading; Standard: die Hälfte)."
        ))
        background_box = QGroupBox(tr("Radiohorizont-Hintergrundberechnung"))
        background_outer = QVBoxLayout(background_box)
        background_layout = QHBoxLayout()
        background_layout.addWidget(self.background_enabled_check)
        background_layout.addStretch(1)
        background_layout.addWidget(QLabel(tr("Worker:")))
        background_layout.addWidget(self.background_workers_spin)
        background_outer.addLayout(background_layout)
        self._system_load_label = QLabel()
        background_outer.addWidget(self._system_load_label)
        # Same start/pause toggle and progress display as the main toolbar (top right).
        self.background_toggle_button = QPushButton()
        self.background_status = _BackgroundStatusBar()
        status_row = QHBoxLayout()
        status_row.addWidget(self.background_status)
        status_row.addWidget(self.background_toggle_button)
        status_row.addStretch(1)
        background_outer.addLayout(status_row)
        # Sampled only while this tab is visible (see showEvent()/hideEvent()).
        self._system_load_timer = QTimer(self)
        self._system_load_timer.setInterval(1000)
        self._system_load_timer.timeout.connect(self._update_system_load)
        background_outer.addWidget(_wrapped_label(tr(
            "<b>Wozu?</b> Für jede Zone (Geo-, DOK-, Distrikt-Zonen) wird berechnet, welche "
            "Relais außerhalb der Zone per Funkabdeckung erreichbar sind. Das ist die "
            "aufwendigste Rechnung in cpgen. Im Hintergrund wird sie für alle Codeplugs der "
            "geladenen Konfiguration vorab erledigt und zwischengespeichert - die Codeplug-"
            "Erzeugung, die Vorschau-Karten und die PDF-Dokumentation finden ihre Ergebnisse "
            "dann fertig im Cache, statt sie erst zu berechnen.<br>"
            "<b>Wenn ausgeschaltet:</b> Nichts geht verloren und nichts wird falsch. Fehlende "
            "Ergebnisse werden beim Erzeugen eines Codeplugs oder Öffnen einer Karte live "
            "berechnet; das dauert dann beim ersten Mal entsprechend länger (bei großen Zonen "
            "Minuten). Bereits berechnete Ergebnisse bleiben erhalten. Die Berechnung startet "
            "nach dem Laden oder Speichern der Konfiguration neu.<br>"
            "<b>Systemlast:</b> Rechenlast (bis zu so viele Prozessorkerne wie eingestellte "
            "Worker, mit niedriger Priorität; Vordergrundarbeit hat Vorrang), etwas Arbeits"
            "speicher, Schreibzugriffe auf das Cache-Verzeichnis und - beim ersten Mal - "
            "Netzwerkverkehr für Geländedaten (Copernicus DEM) sowie Relaisdaten.<br>"
            "<b>Beeinflussen:</b> Weniger Worker (Feld oben; Standard: die Hälfte der "
            "logischen Kerne), vorübergehend pausieren (Pause-Knopf in der Werkzeugleiste) "
            "oder ganz abschalten. Der Fortschritt steht als Balken in der Werkzeugleiste, "
            "Details im Cache-Management."
        )))
        self._form.addRow(background_box)

        connectivity_box = QGroupBox(tr("Zugänge zu den Datenquellen"))
        connectivity_layout = QVBoxLayout(connectivity_box)
        connectivity_layout.addWidget(self.connectivity_check_btn)
        connectivity_layout.addWidget(self.connectivity_table)
        self._form.addRow(connectivity_box)

        # Both at the very end of the tab - explicitly requested ("diese beiden buttons ganz
        # nach unten, ans untere Ende des Allgemein-Tabs").
        self._form.addRow(self.expert_mode_check)
        self._form.addRow(log_level_row)

        # cache_dir_row/max_cache_age_spin/request_timeout_spin/user_agent_override_edit/
        # _radioid_token_row/_geoapi_key_row/_radiohorizon_header/_geoapi_header hiding is
        # purely visual - their underlying values are still read/written/used normally either
        # way (values()/set_values() never look at expert_mode_check), only whether these
        # advanced/rarely-touched fields are actually shown changes. repeaterbook.com/
        # repeatermap.de (the two default/primary data sources) stay visible regardless.
        # log_level_combo and _radiohorizon_box are different: turning expert mode off also
        # resets them to their own default in values() (see set_expert_mode()/values() below) -
        # explicitly requested, so a normal (non-expert) setup never has a hidden, non-default
        # value silently in effect.
        self.expert_mode_check.toggled.connect(self.set_expert_mode)
        self.set_expert_mode(self.expert_mode_check.isChecked())

    def update_background_status(self, background: dict[str, Any]) -> None:
        self.background_status.update_from_status(background)
        _style_background_toggle(self.background_toggle_button, background)

    def _update_system_load(self) -> None:
        import system_load

        load = system_load.cpu_load_percent()
        self._system_load_label.setText(
            tr("Gesamt-Systemlast (CPU): {load:.0f} %").format(load=load) if load is not None
            else tr("Gesamt-Systemlast (CPU): …")
        )

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._update_system_load()  # first sample only sets the baseline
        self._system_load_timer.start()

    def hideEvent(self, event) -> None:
        self._system_load_timer.stop()
        super().hideEvent(event)

    def set_expert_mode(self, enabled: bool) -> None:
        import log_levels
        for field in (
            self._cache_dir_row, self.max_cache_age_spin,
            self.request_timeout_spin, self.user_agent_override_edit,
            self._radioid_token_row, self._geoapi_key_row,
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
        self._radiohorizon_box.setVisible(enabled)
        # Explicitly requested: turning expert mode off also resets this back to its own
        # default (not just hides it) - see values()'s own fallback whenever expert mode is
        # off, which this keeps in sync with what's actually shown.
        self._log_level_label.setVisible(enabled)
        self.log_level_combo.setVisible(enabled)
        if not enabled:
            self.log_level_combo.setCurrentText(log_levels.DEFAULT_LOG_LEVEL)

    _CONNECTIVITY_STATUS_LABELS = {"ok": "✓ erreichbar", "skipped": "○ übersprungen", "error": "✗ nicht erreichbar"}
    _CONNECTIVITY_STATUS_COLORS = {"ok": "#1a7f37", "skipped": "#888888", "error": "#c0392b"}

    def _check_connectivity(self) -> None:
        """Starts a background ConnectivityCheckWorker reflecting the CURRENTLY entered
        (not necessarily saved) field values - see values() below. Only ever called from an
        explicit click of connectivity_check_btn - never automatically - so cpgen never
        makes a live request (and possibly trips repeaterbook.com's own rate-limit cooldown)
        without being asked to. A no-op while a check is already running (guards against a
        rapid double-click starting two overlapping checks)."""
        if self._connectivity_worker is not None and self._connectivity_worker.isRunning():
            return
        import config as config_module

        cpgen_config = config_module.CpgenConfig.from_dict(self.values())
        self.connectivity_check_btn.setEnabled(False)
        for row in range(self.connectivity_table.rowCount()):
            self.connectivity_table.setItem(row, 1, QTableWidgetItem(tr("prüfe…")))
        self._connectivity_worker = ConnectivityCheckWorker(cpgen_config, self)
        self._connectivity_worker.finished_check.connect(self._on_connectivity_checked)
        self._connectivity_worker.start()

    def _on_connectivity_checked(self, results: dict[str, tuple[str, str]]) -> None:
        self.connectivity_check_btn.setEnabled(True)
        for row, source_name in enumerate(CONNECTIVITY_SOURCES):
            status, message = results.get(source_name, ("error", "?"))
            label = tr(self._CONNECTIVITY_STATUS_LABELS.get(status, status))
            item = QTableWidgetItem(f"{label} - {message}")
            item.setForeground(QColor(self._CONNECTIVITY_STATUS_COLORS.get(status, "#000000")))
            # An "error" message now includes the actual request headers (see each data-
            # source module's own _download(), which appends "(gesendete Header: {...})" to
            # every raised exception) - a tooltip makes that fully readable even though the
            # "Status" column itself is usually too narrow to show it all at once.
            item.setToolTip(message)
            self.connectivity_table.setItem(row, 1, item)
        self.connectivity_table.resizeRowsToContents()

    def _browse_cache_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, tr("Cache-Verzeichnis wählen"), self.cache_dir_edit.text())
        if directory:
            self.cache_dir_edit.setText(directory)

    def _browse_output_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, tr("Codeplug-Ausgabeverzeichnis wählen"), self.output_dir_edit.text()
        )
        if directory:
            self.output_dir_edit.setText(directory)

    def output_dir(self) -> Path:
        return Path(self.output_dir_edit.text().strip() or DEFAULT_OUTPUT_DIR).expanduser()

    def _resolve_secret(self, edit: QLineEdit, storage_key: str) -> str:
        """A token/key field left empty means "keep whatever's already stored" (the stored
        value itself, from _stored_secrets, is never written back into the field - see
        set_values()), not "clear it" - only actually typing something new overwrites it.
        Without this, an empty field would be ambiguous between those two very different
        intents."""
        typed = edit.text().strip()
        return typed if typed else self._stored_secrets.get(storage_key, "")

    def _radiohorizon_values(self) -> dict[str, Any]:
        """The "Radiohorizont" box's own values while expert mode is on; its documented
        defaults (radiohorizon.REPEATER_PRESET/DEFAULT_RADIO_ANTENNA_HEIGHT_PRESETS_M) while
        it's off - explicitly requested ("nur im Expert-Modus anzeigen und sonst von
        Standardwerten ausgehen"), so a hidden, previously-configured override can never take
        silent effect in a non-expert setup."""
        if self.expert_mode_check.isChecked():
            return {
                "repeater_antenna_height_m": self.radiohorizon_repeater_editor.height_spin.value(),
                "repeater": self.radiohorizon_repeater_editor.station_widget.values(),
                "radio_antenna_height_presets_m": dict(self._radio_height_presets),
            }
        import dataclasses

        import radiohorizon
        return {
            "repeater_antenna_height_m": 20.0,
            "repeater": dataclasses.asdict(radiohorizon.REPEATER_PRESET),
            "radio_antenna_height_presets_m": dict(radiohorizon.DEFAULT_RADIO_ANTENNA_HEIGHT_PRESETS_M),
        }

    def values(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "callsign": self.callsign_edit.text().strip(),
            "output_dir": self.output_dir_edit.text().strip() or str(DEFAULT_OUTPUT_DIR),
            "cache_dir": self.cache_dir_edit.text().strip() or str(DEFAULT_CACHE_DIR),
            "max_cache_age_days": self.max_cache_age_spin.value(),
            "request_timeout": self.request_timeout_spin.value(),
            "expert_mode": self.expert_mode_check.isChecked(),
            "radiohorizon_background_enabled": self.background_enabled_check.isChecked(),
            "radiohorizon_background_workers": self.background_workers_spin.value(),
            "log_level": self.log_level_combo.currentText(),
            "radiohorizon": self._radiohorizon_values(),
        }
        if self.user_agent_override_edit.text().strip():
            result["user_agent_override"] = self.user_agent_override_edit.text().strip()
        repeaterbook_token = self._resolve_secret(self.repeaterbook_token_edit, "repeaterbook")
        if repeaterbook_token:
            result["repeaterbook"] = {"api_token": repeaterbook_token}
        repeatermap_token = self._resolve_secret(self.repeatermap_token_edit, "repeatermap")
        if repeatermap_token:
            result["repeatermap"] = {"api_token": repeatermap_token}
        radioid_token = self._resolve_secret(self.radioid_token_edit, "radioid")
        if radioid_token:
            result["radioid"] = {"api_token": radioid_token}
        geoapi_world_key = self._resolve_secret(self.geoapi_world_key_edit, "geoapi_world")
        if geoapi_world_key:
            result["geoapi_world"] = {"api_key": geoapi_world_key}
        return result

    def set_values(self, data: dict[str, Any]) -> None:
        self.callsign_edit.setText(str(data.get("callsign", "")))
        self.output_dir_edit.setText(str(data.get("output_dir", DEFAULT_OUTPUT_DIR)))
        self.cache_dir_edit.setText(str(data.get("cache_dir", DEFAULT_CACHE_DIR)))
        self.max_cache_age_spin.setValue(int(data.get("max_cache_age_days", 90) or 0))
        self.request_timeout_spin.setValue(float(data.get("request_timeout", 30) or 0))
        # Missing key (a config saved before this field existed) defaults to True, same as
        # config.CpgenConfig.expert_mode's own default - keeps every existing config's
        # generation behavior exactly as it was before this field existed.
        self.expert_mode_check.setChecked(bool(data.get("expert_mode", True)))
        import radiohorizon_background
        # Signals blocked: loading a file must not itself count as a user toggle (MainWindow
        # applies the loaded values to the planner explicitly, see _populate()).
        for widget, value in (
            (self.background_enabled_check, bool(data.get("radiohorizon_background_enabled", True))),
            (self.background_workers_spin,
             int(data.get("radiohorizon_background_workers") or radiohorizon_background.default_workers())),
        ):
            widget.blockSignals(True)
            (widget.setChecked if widget is self.background_enabled_check else widget.setValue)(value)
            widget.blockSignals(False)
        import log_levels
        # "verbose_generation_log: true" was this field's own old, boolean-only shape -
        # honored as a fallback only for a config saved before "log_level" existed at all,
        # same migration config.CpgenConfig.from_dict() already does for a plain CLI run.
        log_level = data.get("log_level") or ("DEBUG" if data.get("verbose_generation_log") else None)
        self.log_level_combo.setCurrentText(
            log_level if log_level in log_levels.LOG_LEVELS else log_levels.DEFAULT_LOG_LEVEL
        )
        horizon = data.get("radiohorizon") or {}
        import radiohorizon
        self._radio_height_presets = radiohorizon.radio_antenna_height_presets(horizon)
        self.radiohorizon_repeater_editor.set_values({
            "antenna_height_m": float(horizon.get("repeater_antenna_height_m", 20.0)),
            "station": horizon.get("repeater") or {},
        })
        repeaterbook = data.get("repeaterbook") or {}
        # "repeaterbook: user_agent:" was this field's own old, repeaterbook-only location
        # (see config.CpgenConfig.from_dict()'s own migration comment) - honored here too,
        # as a fallback only, so an old config still shows its previously-set override.
        self.user_agent_override_edit.setText(
            str(data.get("user_agent_override") or repeaterbook.get("user_agent", ""))
        )
        self.refresh_secret_fields(data)

    def refresh_secret_fields(self, data: dict[str, Any]) -> None:
        """Re-syncs _stored_secrets/the hint labels/the (cleared) edit fields against
        `data` - called from set_values() when loading a file, and again by
        MainWindow.save_file() right after a successful save (with the just-saved
        `collect()` result) so a freshly typed token doesn't linger visible in its own
        field afterward: it clears, and the hint label takes over, exactly as if that same
        value had just been loaded from disk - which, now, it effectively has been."""
        for storage_key, section_key, field_name, edit, hint, delete_btn in (
            (
                "repeaterbook", "repeaterbook", "api_token",
                self.repeaterbook_token_edit, self.repeaterbook_token_hint, self.repeaterbook_token_delete_btn,
            ),
            (
                "repeatermap", "repeatermap", "api_token",
                self.repeatermap_token_edit, self.repeatermap_token_hint, self.repeatermap_token_delete_btn,
            ),
            (
                "radioid", "radioid", "api_token",
                self.radioid_token_edit, self.radioid_token_hint, self.radioid_token_delete_btn,
            ),
            (
                "geoapi_world", "geoapi_world", "api_key",
                self.geoapi_world_key_edit, self.geoapi_world_key_hint, self.geoapi_world_key_delete_btn,
            ),
        ):
            stored = str((data.get(section_key) or {}).get(field_name, ""))
            self._stored_secrets[storage_key] = stored
            edit.clear()
            hint.setVisible(bool(stored))
            delete_btn.setVisible(bool(stored))

    def _delete_stored_secret(self, storage_key: str, edit: QLineEdit, hint: QLabel, delete_btn: QPushButton) -> None:
        """"🗑 Löschen" button handler - explicitly requested: "jeweils ein knopf zum
        löschen der gespeicherten API-Keys einbauen". Clears `_stored_secrets[storage_key]`
        itself, not just the (already empty, since the button only ever shows while the
        field is) edit field - `_resolve_secret()`'s own "empty field means keep what's
        stored" fallback would otherwise silently keep the old value on the next save, same
        as leaving the field untouched always has. Takes effect immediately in memory; like
        every other field here, it's only actually written to disk on the next real save.

        Asks for confirmation first (explicitly requested, for all four tokens/keys on this
        tab) - unlike every other field here, this one has no undo once the config is saved
        again: the field itself is never re-populated with the stored value (see this
        docstring's own opening line), so an accidental click is otherwise unrecoverable
        without still having the token from wherever it was originally issued."""
        answer = QMessageBox.question(
            self, tr("Token löschen"),
            tr("Gespeicherten Token/Key wirklich löschen?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._stored_secrets[storage_key] = ""
        edit.clear()
        hint.setVisible(False)
        delete_btn.setVisible(False)


# The 3 manufacturer-independent field names GenericSettingsEditor edits - used by
# DeviceDefaultsTab/CodeplugWidget to migrate an old config's "anytone:"-embedded values
# (or a per-codeplug entry's own flat override of them, from before "generic:"/
# GenericSettingsEditor existed) into the new shared block the first time such a config is
# loaded, rather than leaving them stuck under "anytone:" where AnytoneConfig would still
# happen to accept them (see config.py's own AnytoneConfig/OpenGD77Config field lists) but
# GenericSettingsEditor's own OverridableSection would never show them as set.
_GENERIC_FIELD_NAMES = ("aprs_digipeater_path", "aprs_comment")


class DeviceDefaultsTab(QWidget):
    """Shared device defaults: generic backend fields plus Radio Horizon radio assumptions.

    Every "codeplugs:" entry layers its
    own "generic:" override onto the first regardless of manufacturer, and its own
    "anytone:" override onto the second for an AnyTone codeplug. OpenGD77 has no
    manufacturer-specific backend settings of its own any more (its one field,
    include_gps_columns, was removed - the GPS columns/APRS default it used to gate are
    always on now), so there's no "opengd77:" editor here - CpgenConfig.codeplugs() still
    always merges an "opengd77:" block for an OpenGD77 codeplug, it's just always empty from
    this GUI's own perspective now."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._anytone_passthrough: dict[str, Any] = {}

        from anytone import OPTIONAL_SETTINGS_IMPORT_WARNING
        self.import_optional_settings_check = QCheckBox(tr("Optional Settings mit importieren"))
        self.import_optional_settings_check.setToolTip(OPTIONAL_SETTINGS_IMPORT_WARNING)
        anytone_box = QGroupBox("AnyTone")
        anytone_layout = QVBoxLayout(anytone_box)
        anytone_layout.addWidget(self.import_optional_settings_check)
        anytone_layout.addWidget(_wrapped_label(tr("Warnung: ") + OPTIONAL_SETTINGS_IMPORT_WARNING))
        self._anytone_box = anytone_box

        self.generic_editor = GenericSettingsEditor()
        generic_box = QGroupBox(tr("Generisch (gemeinsame Standardwerte, herstellerübergreifend)"))
        QVBoxLayout(generic_box).addWidget(self.generic_editor)
        self.radiohorizon_device_editor = RadioHorizonDeviceSettingsEditor()
        radiohorizon_box = QGroupBox(tr("Radiohorizont – Funkgerät"))
        QVBoxLayout(radiohorizon_box).addWidget(self.radiohorizon_device_editor)

        layout = QVBoxLayout(self)
        layout.addWidget(generic_box)
        layout.addWidget(anytone_box)
        layout.addWidget(radiohorizon_box)
        layout.addStretch(1)

    def set_expert_mode(self, enabled: bool) -> None:
        """Hides the "AnyTone" box (its "Optional Settings mit importieren" checkbox can
        overwrite the radio's own startup banner/callsign/device ID and resets all key
        assignments on import - see OPTIONAL_SETTINGS_IMPORT_WARNING) while expert mode is
        off, and unchecks it too - explicitly requested, so a non-expert setup never has this
        left silently enabled just because it was turned on once while expert mode was on."""
        self._anytone_box.setVisible(enabled)
        if not enabled:
            self.import_optional_settings_check.setChecked(False)

    def generic_values(self) -> dict[str, Any]:
        return self.generic_editor.values()

    def radiohorizon_device_values(self) -> dict[str, Any]:
        return self.radiohorizon_device_editor.values()

    def anytone_values(self) -> dict[str, Any]:
        # Preserve unedited backend settings while updating the explicit import choice.
        return {
            **self._anytone_passthrough,
            "import_optional_settings": self.import_optional_settings_check.isChecked(),
        }

    def opengd77_values(self) -> dict[str, Any]:
        return {}

    def set_values(
        self, anytone: dict[str, Any], generic: dict[str, Any],
        radiohorizon_device: dict[str, Any] | None = None,
        radio_height_presets: dict[str, float] | None = None,
    ) -> None:
        # Migrate: an old config with no "generic:" block yet, but one of the 3 field names
        # still sitting under "anytone:" (where GenericSettingsEditor existed before this
        # split), seeds the new editor from there instead of leaving it looking unset.
        if not generic and any(key in anytone for key in _GENERIC_FIELD_NAMES):
            generic = {key: anytone[key] for key in _GENERIC_FIELD_NAMES if key in anytone}
        self.generic_editor.set_values(generic)
        if radio_height_presets is not None:
            self.radiohorizon_device_editor.set_height_presets(radio_height_presets)
        self.radiohorizon_device_editor.set_values(radiohorizon_device or {})
        self._anytone_passthrough = {key: value for key, value in anytone.items() if key not in _GENERIC_FIELD_NAMES}
        self.import_optional_settings_check.setChecked(bool(anytone.get("import_optional_settings", False)))


class TalkgroupsTab(QWidget):
    """Global "talkgroups:" pin list plus "default_talkgroup"."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.talkgroups_editor = TalkgroupsEditor()
        self.default_talkgroup_edit = QLineEdit()
        self.default_talkgroup_edit.setPlaceholderText(tr("leer = Hersteller-Default (z.B. AnyTones XLX/7)"))
        layout = QVBoxLayout(self)
        layout.addWidget(_wrapped_label(tr(
            "Angepinnte Talkgroups (an den Anfang jeder DMRTalkGroups.CSV). Zusätzlich immer "
            "angepinnt: 8 (Regional) und 9 (Local), sowie - wenn in einer Geo-Zone \"TGs aus "
            "den BrandMeister-Repeatern in der Zone auslesen und als angepinnte TGs "
            "hinzufügen\" gesetzt ist - deren BrandMeister-Relais eigene, live ausgelesene "
            "statische Talkgroups. Der Rest von BrandMeisters globaler Talkgroup-Liste folgt "
            "weiter unten in der Liste:"
        )))
        layout.addWidget(self.talkgroups_editor)
        layout.addWidget(QLabel(tr("Default-Talkgroup (ID oder Name) für jeden digitalen Kanal:")))
        layout.addWidget(self.default_talkgroup_edit)
        layout.addStretch(1)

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


class AprsTalkgroupsTab(QWidget):
    """Global "aprs_talkgroups:" defaults, kept as its own main-editor tab - unlike the
    per-codeplug override (bare AprsTalkgroupsEditor(), see its own docstring), this has a
    whole dedicated tab's worth of room, so it shows AprsTalkgroupsEditor's own
    NETWORKS_HELP/REPEATERS_HELP as full paragraphs instead of just a tooltip."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.aprs_talkgroups_editor = AprsTalkgroupsEditor()
        layout = QVBoxLayout(self)
        layout.addWidget(_wrapped_label(AprsTalkgroupsEditor.networks_help()))
        layout.addWidget(_wrapped_label(AprsTalkgroupsEditor.repeaters_help()))
        layout.addWidget(self.aprs_talkgroups_editor)
        layout.addStretch(1)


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
        ("frequency_direction", "RX/TX vertauscht"),
        ("color_code", "Color Code"),
        ("other", "Sonstige"),
    ]
    CONFLICT_TYPE_FIELDS = {
        "rx_frequency": {"rx_frequency", "brandmeister_frequency"},
        "tx_frequency": {"tx_frequency", "tx_out_of_band", "tx_offset_sign"},
        "frequency_direction": {"frequency_direction"},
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
        # Accumulated per-country, not just one flat list, so a still-running background
        # worker's incremental country_ready results can update just that one country's own
        # rows without touching (or blanking) every other country's already-shown data -
        # see _on_country_ready(). Persists across separate _build() runs (unlike
        # ChannelComparisonWorker's own per-run state) so switching to this tab always shows
        # whatever was already known immediately, even before a background recheck (if one
        # turns out to be needed at all - see the persistent comparison cache) finishes.
        self._comparisons_by_country: dict[str, list[repeaters.ChannelComparison]] = {}
        self._comparisons: list[repeaters.ChannelComparison] = []
        self._worker: ChannelComparisonWorker | None = None

        # No manual "Vergleich berechnen" button - see showEvent() (re-checks every time
        # this tab is actually entered - cheap even when nothing changed, see
        # ChannelComparisonWorker's own persistent per-country result cache) and
        # _on_cache_management() (re-checks right after the Cache-Management dialog closes,
        # since that's the one place cache state can change while this tab is open).
        cache_management_btn = QPushButton(tr("🗄️ Cache-Management"))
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
        source_row.addWidget(QLabel(tr("Quellen:")))
        for key in ("radioid", "repeaterbook", "repeatermap"):
            checkbox = QCheckBox(tr(self.SOURCE_DISPLAY_NAMES[key]))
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
        type_row.addWidget(QLabel(tr("Konflikttyp:")))
        for key, label in self.CONFLICT_TYPE_OPTIONS:
            checkbox = QCheckBox(tr(label))
            checkbox.setChecked(True)
            checkbox.toggled.connect(self._on_source_filter_changed)
            self.type_checkboxes[key] = checkbox
            type_row.addWidget(checkbox)
        type_row.addStretch(1)

        self.filter_combo = NoWheelComboBox()
        self.filter_combo.currentIndexChanged.connect(self._refresh_table)
        self.status_label = QLabel(tr("Noch nicht berechnet."))

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel(tr("Anzeige:")))
        filter_row.addWidget(self.filter_combo)
        filter_row.addWidget(self.status_label)
        filter_row.addStretch(1)

        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(
            [tr("Schweregrad"), tr("Rufzeichen"), tr("Land"), tr("Quellen"), tr("Details"), tr("Warnungen")]
        )
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        # "Schweregrad"/"Rufzeichen"/"Land"/"Quellen" (columns 0-3) always fit their own
        # content in full (ResizeToContents recalculates as rows change, e.g. after every
        # _refresh_table()) - "Details"/"Warnungen" (the free-text ones) share whatever
        # width is left over between them (Stretch, equal by default with no stretch
        # factor set).
        for col in range(4):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        for col in range(4, 6):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        # "Details"/"Warnungen" (columns 4-5) can hold several conflict/warning descriptions
        # at once - wrapped across multiple lines (word wrap + a per-row height that grows
        # to fit, both applied in _refresh_table()) rather than one long single-line cell.
        self.table.setWordWrap(True)
        # Qt gives a QTableWidget no built-in Ctrl+C - this catches it at the table's own
        # key-press level (see eventFilter()) so the whole conflict list can be pasted into
        # a spreadsheet/text editor for further triage without retyping anything by hand.
        self.table.installEventFilter(self)

        layout = QVBoxLayout(self)
        layout.addWidget(_wrapped_label(tr(
            "Vergleicht dieselben Länder über radioid.net/BrandMeister, RepeaterBook und "
            "repeatermap.de hinweg, ohne sie zu einem einzigen Kanal zusammenzuführen wie "
            "es die eigentliche Codeplug-Generierung tut - Widersprüche zwischen den "
            "Quellen bleiben so sichtbar. \"Kritisch\" (rot) = unterschiedliche RX-Frequenz, "
            "TX-Frequenz oder Farbcode zwischen den Quellen - würde den Kanal auf die "
            "falsche Frequenz bzw. den falschen Farbcode legen. \"Mittel\" (gelb) = "
            "RX/TX sind zwischen Quellen vertauscht, aber eine Mehrheit bestimmt die Richtung. "
            "\"Harmlos\" (grün) = z.B. nur die Rufzeichen-Schreibweise oder der Ortsname "
            "weicht ab. \"Warnungen\" sind kein Konflikt (z.B. dieselbe Quelle listet dasselbe "
            "Rufzeichen nochmal bei einer anderen Frequenz - vermutlich ein eigenständiger "
            "weiterer Kanal). Manuelle Kanäle sind hier nicht enthalten - es gibt nichts, "
            "womit sie im Widerspruch stehen könnten. Verglichen werden die Länder aus "
            "\"Zonen (global)\" und den Codeplugs - fehlt oder ist der Cache für eines davon "
            "veraltet, wird er dabei automatisch aktualisiert. Über \"🗄️ Cache-Management\" "
            "lässt sich der Cache auch unabhängig davon verwalten. Das Ergebnis wird pro "
            "Land dauerhaft zwischengespeichert - beim Betreten dieses Reiters oder "
            "Schließen des Cache-Management-Fensters wird nur für Länder neu gerechnet, "
            "deren Quelldaten sich seitdem tatsächlich geändert haben; alles andere "
            "erscheint sofort aus dem Zwischenspeicher. Läuft eine Neuberechnung, geschieht "
            "das im Hintergrund - andere Reiter bleiben währenddessen normal nutzbar, mit "
            "einer laufend aktualisierten Fortschritts- und Restzeitschätzung oben."
        )))
        layout.addLayout(top_buttons)
        layout.addLayout(source_row)
        layout.addLayout(type_row)
        layout.addLayout(filter_row)
        layout.addWidget(self.table)
        self._refresh_filter_labels()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.table and event.type() == QEvent.Type.KeyPress and event.matches(QKeySequence.StandardKey.Copy):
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
        """Re-checks every time this tab is actually shown (switched to, or the window
        itself becoming visible while this happens to be the active tab) - not just once
        when it was empty, since which countries are relevant, and their own cache state,
        can easily have changed via Cache-Management or a codeplug generation since the last
        time this tab was open. Cheap even then: ChannelComparisonWorker's own persistent
        per-country result cache means only a country whose source data actually changed
        gets recomputed - everything else is a near-instant fingerprint check against
        already-in-memory data (self._comparisons_by_country, kept from the previous run,
        immediately visible without waiting for this re-check at all)."""
        super().showEvent(event)
        self._build()

    def _on_cache_management(self) -> None:
        CacheManagerDialog(self).exec()
        self._build()

    def _build(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return  # already computing (e.g. a rapid tab-switch back and forth) - let it finish
        self._worker = ChannelComparisonWorker(self)
        self._worker.started.connect(self._on_started)
        self._worker.country_ready.connect(self._on_country_ready)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_compare.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_started(self, countries: list) -> None:
        # Drop any previously-shown country no longer relevant (e.g. removed from "Zonen
        # (global)"/a codeplug since the last run) right away, rather than leaving its old
        # rows lingering until its own (never-coming) country_ready would have replaced
        # them - table/filter-label refresh included, so this take effect immediately.
        self._comparisons_by_country = {
            country: comparisons
            for country, comparisons in self._comparisons_by_country.items()
            if country in countries
        }
        self._rebuild_comparisons()
        self.status_label.setText(tr("Prüfe {count} Land/Länder…").format(count=len(countries)))

    def _on_country_ready(self, country: str, comparisons: list, was_cache_hit: bool) -> None:
        self._comparisons_by_country[country] = comparisons
        self._rebuild_comparisons()

    def _on_progress(self, done: int, total: int, eta_seconds: float | None) -> None:
        if done >= total:
            return  # _on_finished() sets the final status text instead
        if eta_seconds is not None:
            self.status_label.setText(
                tr("Aktualisiere {done} von {total} Ländern… (noch ca. {eta})").format(
                    done=done, total=total, eta=_format_eta(eta_seconds)
                )
            )
        else:
            self.status_label.setText(tr("Aktualisiere {done} von {total} Ländern…").format(done=done, total=total))

    def _on_finished(self) -> None:
        self.status_label.setText("")

    def _on_failed(self, message: str) -> None:
        self.status_label.setText(tr("Fehler bei der Berechnung."))
        QMessageBox.warning(self, tr("Fehler beim Kanalvergleich"), message)

    def _rebuild_comparisons(self) -> None:
        self._comparisons = [
            comparison
            for country in sorted(self._comparisons_by_country)
            for comparison in self._comparisons_by_country[country]
        ]
        self._refresh_filter_labels()
        self._refresh_table()

    def _source_filtered_comparisons(self) -> list[repeaters.ChannelComparison]:
        """self._comparisons restricted to the checked source_checkboxes - a channel is
        kept if it's listed by at least one checked source, regardless of what any
        unchecked source also says about it. All checked (the default) and none checked
        are equivalent - both mean "no source filter" - so unchecking every box doesn't
        leave the table looking mysteriously empty."""
        checked = {key for key, checkbox in self.source_checkboxes.items() if checkbox.isChecked()}
        if not checked or checked == set(self.source_checkboxes):
            return list(self._comparisons)
        return [c for c in self._comparisons if set(c.per_source) & checked]

    def _type_filtered_comparisons(
        self, comparisons: list[repeaters.ChannelComparison],
    ) -> list[repeaters.ChannelComparison]:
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

    def _filtered_comparisons(self) -> list[repeaters.ChannelComparison]:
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
                text = tr("{label} ({count} von {total} · {pct_total:.1f}% aller Kanäle · "
                          "{pct_conflicts:.1f}% aller Konflikte)").format(
                    label=tr(label), count=count, total=total, pct_total=pct_total, pct_conflicts=pct_conflicts,
                )
            else:
                text = tr("{label} (0 von 0)").format(label=tr(label))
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
                tr(self.SEVERITY_LABELS.get(severity, severity)),
                comparison.callsign,
                comparison.country,
                ", ".join(tr(self.SOURCE_DISPLAY_NAMES.get(s, s)) for s in sorted(comparison.per_source)),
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
        # managed entirely by _on_started()/_on_progress()/_on_finished()/_on_failed() -
        # not touched here, so a live progress/ETA text isn't clobbered by a table refresh
        # that happens to run while a background recheck is still in flight.


# --------------------------------------------------------------------------------------
# Codeplug generation
# --------------------------------------------------------------------------------------


def _codeplug_generation_failed(codeplug_dir: Path) -> bool:
    """True if `codeplug_dir` is cpgen.py main()'s own "this run failed" shape (see
    _write_failure_log()): its own generate.log, and no CSVs left standing next to it -
    the log-only case main() deliberately leaves behind instead of the CSVs/zip a
    successful run would produce. Used by CodeplugViewerDialog to show that codeplug as a
    red, log-only tab instead of the normal per-file tab set."""
    import cpgen as cpgen_module

    return (codeplug_dir / cpgen_module.LOG_FILENAME).exists() and not any(
        f.suffix.lower() == ".csv" for f in codeplug_dir.iterdir() if f.is_file()
    )


def _load_view_snapshot(codeplug_dir: Path) -> dict[str, Any] | None:
    """Read data captured by the successful run that wrote this directory.

    Older output has no snapshot and must stay viewable; returning None leaves its status
    row explicitly unavailable rather than silently recreating a possibly different
    codeplug from today's configuration or live data.
    """
    import cpgen as cpgen_module

    snapshot_path = codeplug_dir / cpgen_module.VIEW_SNAPSHOT_FILENAME
    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if snapshot.get("schema_version") not in (1, 2, 3, 4, 5, 6):
        return None
    return snapshot


def _load_view_snapshot_stats(codeplug_dir: Path) -> dict[str, Any] | None:
    snapshot = _load_view_snapshot(codeplug_dir)
    if snapshot is None:
        return None
    stats = snapshot.get("stats")
    return stats if isinstance(stats, dict) else None


def _find_codeplug_dirs(output_dir: Path) -> list[Path]:
    """Every already-generated codeplug's own files directory directly under `output_dir`
    (see cpgen.py's main(): base_dir / codeplug.name) - a directory counts as one if it
    contains at least one .csv file (a successful run) or cpgen.py's own generate.log (a
    failed run, see _codeplug_generation_failed()), so a stray empty/non-codeplug folder
    someone else put there isn't picked up. Used by both GenerationDialog._view_codeplug()
    (just finished a run) and MainWindow._view_codeplugs() (Tools menu/toolbar, any time)."""
    import cpgen as cpgen_module

    if not output_dir.exists():
        return []
    return sorted(
        (
            path
            for path in output_dir.iterdir()
            if path.is_dir()
            and any(
                f.suffix.lower() == ".csv" or f.name == cpgen_module.LOG_FILENAME
                for f in path.iterdir()
                if f.is_file()
            )
        ),
        key=lambda path: path.name.lower(),
    )


def _known_codeplug_names(config_path: Path | None = None) -> set[str]:
    """Every "<callsign>-<device_id>" name the config at `config_path` (default None ->
    USER_CONFIG_PATH, same default CpgenConfig.load() itself uses) actually defines right
    now (Codeplug.name, via CpgenConfig.codeplugs()) - the authoritative source for "does
    this already-generated output directory still belong to a real codeplug", since
    cpgen.main() (and so every already-generated output directory) is always built from
    that same saved file, never from any in-progress unsaved GUI edit - matching against
    the live GUI state instead could flag a directory as orphaned just because of an
    unsaved rename. Callers MUST pass whichever file generation actually read from
    (MainWindow.current_path / GenerationDialog.config_path) rather than relying on the
    USER_CONFIG_PATH default - a config saved anywhere else (any file that isn't the very
    first one ever created, see MainWindow._save_as()'s own suggested filename) would
    otherwise never match, and every just-generated codeplug would look orphaned. Empty
    (not raising) if the file doesn't exist or fails to parse - an orphan-check that can't
    determine anything shouldn't crash the viewer over it, just skip flagging anything as
    orphaned."""
    import config as config_module

    try:
        cpgen_config = config_module.CpgenConfig.load(config_path or config_module.USER_CONFIG_PATH)
        return {codeplug.name for _backend_config, codeplug in cpgen_config.codeplugs()}
    except Exception:  # noqa: BLE001 - a broken/missing config just means "can't tell", not a crash
        return set()


def _prune_orphaned_codeplug_dirs(
    parent, output_dir: Path, codeplug_dirs: list[Path], known_names: set[str]
) -> list[Path]:
    """Filters `codeplug_dirs` down to the ones still referenced by `known_names` (see
    _known_codeplug_names()) - anything else is an orphan: a codeplug renamed or removed
    from the config after it was generated (e.g. before this project started
    cascade-deleting a codeplug's own output when its entry is removed - see
    CodeplugsEditor._on_tab_close_requested()), or output copied here by hand. If any
    orphans are found, asks ONCE (listing all of them) whether to delete them - their files
    directory always, plus a same-named ".zip" in `output_dir` if one exists (an orphan's
    own custom "output:" path, if it had one, can no longer be known - its config entry is
    gone, so only the fixed default-name zip can still be found this way). Defaults to
    "Behalten" (Keep); returns `codeplug_dirs` with only the actually-deleted orphans
    removed - a kept orphan is still shown in the viewer, same as before this check
    existed."""
    orphans = [path for path in codeplug_dirs if path.name not in known_names]
    if not orphans:
        return codeplug_dirs
    box = QMessageBox(parent)
    box.setWindowTitle(tr("Verwaiste Codeplug-Ordner gefunden"))
    listing = "\n".join(f"  - {path}" for path in orphans)
    box.setText(
        tr(
            "Diese bereits erzeugten Codeplug-Ordner gehören zu keinem Codeplug mehr in der "
            "aktuellen Konfiguration:\n\n{listing}\n\nLöschen?"
        ).format(listing=listing)
    )
    delete_btn = box.addButton(tr("Löschen"), QMessageBox.ButtonRole.DestructiveRole)
    keep_btn = box.addButton(tr("Behalten"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(keep_btn)
    box.exec()
    if box.clickedButton() is not delete_btn:
        return codeplug_dirs
    deleted = set()
    for path in orphans:
        zip_path = output_dir / f"{path.name}.zip"
        try:
            shutil.rmtree(path)
            if zip_path.exists():
                zip_path.unlink()
            deleted.add(path)
        except OSError as exc:
            QMessageBox.warning(parent, tr("Löschen fehlgeschlagen"), f"{path}:\n{exc}")
    return [path for path in codeplug_dirs if path not in deleted]


def default_output_dir() -> Path:
    """The saved global output_dir, falling back to ~/Documents/cpgen-Radio.

    Used by viewer/folder/delete actions that run outside MainWindow's immediate form state;
    the generation action itself reads GeneralTab.output_dir() so an acknowledged unsaved
    edit still controls that run.
    """
    import config as config_module

    try:
        return config_module.CpgenConfig.load().output_dir
    except Exception:  # noqa: BLE001 - viewer/folder actions still need a safe default for a broken config
        return DEFAULT_OUTPUT_DIR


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


class GenerationWorker(_LowPriorityThread):
    """Runs cpgen.main(output_dir=..., config_path=...) on a background thread, so the GUI
    stays responsive during what can be a slow, network-bound operation - and redirects
    sys.stdout/sys.stderr (process-global, not thread-local, for the duration of run())
    into output_written so every print()/warnings.warn() call anywhere in the generation
    chain (cpgen.py, codeplug.py, anytone.py, repeaterbook.py, ...) shows up in
    GenerationDialog's text view instead of wherever this GUI's own stdout/stderr happen to
    go. `config_path` (default None, meaning cpgen.main()'s own USER_CONFIG_PATH default) is
    MainWindow._generate_codeplugs()'s own self.current_path - generation reads whichever
    file is actually open in the editor, not always USER_CONFIG_PATH regardless. `only`
    (default None, meaning every configured codeplug) is passed straight through to
    cpgen.main()'s own `only` parameter - see its docstring."""

    output_written = Signal(str)
    zone_progress = Signal(str)
    finished_generation = Signal(int)  # cpgen.main()'s own exit code

    def __init__(
        self, output_dir: Path, ignore_codeplug_overrides: bool = False, config_path: Path | None = None,
        parent=None, only: str | None = None,
    ):
        super().__init__(parent)
        self.output_dir = output_dir
        self.ignore_codeplug_overrides = ignore_codeplug_overrides
        self.config_path = config_path
        self.only = only

    def run(self) -> None:
        import cpgen

        stream = _StreamEmitter()
        stream.text_written.connect(self.output_written)
        original_stdout, original_stderr = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = stream, stream
        try:
            exit_code = cpgen.main(
                output_dir=self.output_dir, ignore_codeplug_overrides=self.ignore_codeplug_overrides,
                config_path=self.config_path, only=self.only,
                zone_progress=lambda event: self.zone_progress.emit(event.to_json()),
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
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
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


def _highlight_fatal_log_lines(text_edit: QPlainTextEdit, log_text: str) -> None:
    """Colors only the block after cpgen.FATAL_ERROR_MARKER red - the exact message that
    actually made this codeplug fail (see cpgen._write_failure_log()'s own docstring on
    error_message), not a guess based on line format. An earlier version tried to guess
    instead (color the whole log red, then "everything except a warnings.warn()-shaped line")
    - both were proven wrong live: the first buried the real error among ordinary warnings,
    the second still colored routine print() progress lines (e.g. "Zone 1/81: DOK: ...") red
    while leaving the actual blocking error uncolored, since plenty of non-fatal lines in this
    codebase are neither warnings nor fatal. Colors nothing at all if the marker isn't present
    (e.g. a log written by an older cpgen.py version, or a genuinely unhandled exception this
    project's own failure paths don't tag yet) - leaving the whole log in its normal color is
    safer than another wrong guess."""
    import cpgen

    marker_index = log_text.rfind(cpgen.FATAL_ERROR_MARKER)
    if marker_index < 0:
        return
    marker_line = log_text.count("\n", 0, marker_index)
    fatal_color = QColor("#c0392b")
    document = text_edit.document()
    block = document.findBlockByNumber(marker_line)
    while block.isValid():
        block_cursor = QTextCursor(block)
        block_cursor.select(QTextCursor.SelectionType.LineUnderCursor)
        char_format = QTextCharFormat()
        char_format.setForeground(fatal_color)
        block_cursor.mergeCharFormat(char_format)
        block = block.next()


def _load_log_into_view(path: Path, *, failed: bool = False) -> QPlainTextEdit:
    """Read-only view of a codeplug's own generate.log (cpgen.py's LOG_FILENAME) - plain
    text, not a table, since it's a stream of print()/warning lines, not tabular data.

    `failed` (True for a codeplug _codeplug_generation_failed() already found has no CSV
    output) colors the exact blocking error red, via _highlight_fatal_log_lines() - see its
    own docstring on the cpgen.FATAL_ERROR_MARKER sentinel it looks for. Always scrolls to the
    end on open regardless of `failed` - the most recent line (a plain run's own final summary,
    or a failed one's actual abort message - see cpgen.py's own _write_failure_log()) is always
    the last thing printed, so this is what makes it visible immediately without scrolling."""
    text_edit = QPlainTextEdit()
    text_edit.setReadOnly(True)
    text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    log_text = path.read_text(encoding="utf-8")
    text_edit.setPlainText(log_text)
    if failed:
        _highlight_fatal_log_lines(text_edit, log_text)
    cursor = text_edit.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    text_edit.setTextCursor(cursor)
    text_edit.ensureCursorVisible()
    return text_edit


# One row per GeneratedChannel, showing everything about it and its own Repeater -
# CodeplugViewerDialog's "Kanäle" tab (see _build_channel_properties_table()). Deliberately
# not tied to any one manufacturer's CSV column set (unlike the other, per-file tabs) -
# this is the same live channel list regardless of AnyTone/OpenGD77.
_CHANNEL_TABLE_COLUMNS: list[tuple[str, Any]] = [
    ("Name", lambda c: c.name),
    ("Modus", lambda c: c.mode),
    ("Netzwerk", lambda c: c.network or ""),
    ("Listen-only", lambda c: tr("Ja") if c.listen_only else tr("Nein")),
    ("25kHz (wide_band)", lambda c: tr("Ja") if c.wide_band else tr("Nein")),
    ("Rufzeichen", lambda c: c.repeater.callsign),
    ("RX-Frequenz", lambda c: f"{c.repeater.rx_frequency:.5f}"),
    ("TX-Frequenz", lambda c: f"{c.repeater.tx_frequency:.5f}"),
    ("Band", lambda c: c.repeater.band),
    ("Modi (Relais)", lambda c: ", ".join(sorted(c.repeater.modes))),
    ("Netzwerke (Relais)", lambda c: ", ".join(sorted(c.repeater.networks))),
    ("Ort", lambda c: c.repeater.city),
    ("Bundesland/Region", lambda c: c.repeater.state),
    ("Land", lambda c: c.repeater.country),
    ("Breitengrad", lambda c: "" if c.repeater.latitude is None else f"{c.repeater.latitude:.5f}"),
    ("Längengrad", lambda c: "" if c.repeater.longitude is None else f"{c.repeater.longitude:.5f}"),
    ("Locator", lambda c: c.repeater.grid_square),
    ("Color Code", lambda c: "" if c.repeater.color_code is None else str(c.repeater.color_code)),
    ("CTCSS TX", lambda c: "" if c.repeater.ctcss_uplink is None else f"{c.repeater.ctcss_uplink:.1f}"),
    ("CTCSS RX", lambda c: "" if c.repeater.ctcss_downlink is None else f"{c.repeater.ctcss_downlink:.1f}"),
    ("Hotspot", lambda c: tr("Ja") if c.repeater.is_hotspot else tr("Nein")),
    ("Notizen", lambda c: c.repeater.notes),
    ("Quellen", lambda c: ", ".join(sorted(str(k) for k in c.repeater.sources))),
]


def _build_channel_properties_table() -> QTableWidget:
    """Empty, read-only QTableWidget with _CHANNEL_TABLE_COLUMNS as its header - populated
    later by _fill_channel_properties_table() once CodeplugChannelsMapPanel.built fires."""
    table = QTableWidget()
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setColumnCount(len(_CHANNEL_TABLE_COLUMNS))
    table.setHorizontalHeaderLabels([tr(label) for label, _getter in _CHANNEL_TABLE_COLUMNS])
    return table


def _fill_channel_properties_table(table: QTableWidget, channels: list) -> None:
    table.setRowCount(len(channels))
    for row_index, channel in enumerate(channels):
        for col_index, (_label, getter) in enumerate(_CHANNEL_TABLE_COLUMNS):
            table.setItem(row_index, col_index, QTableWidgetItem(getter(channel)))
    table.resizeColumnsToContents()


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


def _keep_screen_awake(enable: bool) -> None:
    """Windows only (no-op elsewhere): while enabled, the calling thread keeps the display
    on and the system awake, so the screen saver/idle screen lock doesn't kick in. Must be
    called from the same thread for enable and disable (ES_CONTINUOUS is thread-scoped)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        es_continuous, es_system_required, es_display_required = 0x80000000, 0x1, 0x2
        flags = es_continuous | ((es_system_required | es_display_required) if enable else 0)
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:
        pass


class _HyteraRunWorker(_LowPriorityThread):
    """Runs hytera_automation.clear_and_fill_from_csv() on a background thread - see
    HyteraActionsWidget below. Imports hytera_automation lazily (inside run(), not at module
    import time) so this file still imports cleanly on a non-Windows dev machine, or one
    without pywin32/pywinauto installed - hytera_automation.py itself is Windows-only (see its
    own module docstring).

    If CPS was just launched fresh (ensure_main_window()) or is otherwise open with no project
    loaded (hytera_automation.has_codeplug_loaded() False - a real, confirmed-live state, not
    hypothetical), this asks the OPERATOR what to do rather than failing outright or guessing:
    request_codeplug_choice fires and blocks THIS thread (see _ask_codeplug_choice()) until
    HyteraActionsWidget, connected with Qt.ConnectionType.BlockingQueuedConnection, has shown a dialog on the
    GUI thread and recorded the answer in codeplug_choice_result - "read" runs
    hytera_automation.read_from_radio() (the same toolbar-Read sequence this project's own
    manual crash-recovery already used successfully), "manual" trusts the operator did it
    themselves in the real CPS window, "cancel" stops the whole run. Either way,
    has_codeplug_loaded() is checked again immediately after - explicitly requested ("schauen
    ob codeplug geladen, wenn nicht nochmal fragen") - looping back to the same dialog rather
    than assuming success, since a manual "File > Open" can be cancelled, and a radio read can
    fail with no radio connected."""

    progress = Signal(str)
    finished_run = Signal(str)
    failed = Signal(str)
    request_codeplug_choice = Signal()

    def __init__(self, codeplug_dir: Path, model_name: str, radio_id: str, radio_alias: str, parent=None):
        super().__init__(parent)
        self._codeplug_dir = codeplug_dir
        self._model_name = model_name
        self._radio_id = radio_id
        self._radio_alias = radio_alias
        self.codeplug_choice_result = "cancel"

    def _ask_codeplug_choice(self) -> str:
        self.codeplug_choice_result = "cancel"
        self.request_codeplug_choice.emit()
        return self.codeplug_choice_result

    def run(self) -> None:
        # The automation drives CPS with simulated clicks, so a locked/sleeping screen
        # would break it mid-run: keep display and system awake until this thread is done.
        # SetThreadExecutionState is per-thread, so it's set and cleared right here.
        _keep_screen_awake(True)
        try:
            self._run_automation()
        finally:
            _keep_screen_awake(False)

    def _run_automation(self) -> None:
        try:
            import hytera_automation

            main_hwnd = hytera_automation.ensure_main_window(
                launch_timeout=30.0, progress=self.progress.emit,
            )
            while not hytera_automation.has_codeplug_loaded(main_hwnd):
                choice = self._ask_codeplug_choice()
                if choice == "cancel":
                    self.failed.emit(
                        "Abgebrochen - im geöffneten Hytera CPS ist kein Codeplug geladen."
                    )
                    return
                if choice == "read":
                    try:
                        hytera_automation.read_from_radio(main_hwnd, progress=self.progress.emit)
                    except hytera_automation.HyteraAutomationError as exc:
                        self.progress.emit(f"Lesen vom Funkgerät fehlgeschlagen: {exc}")
                if not hytera_automation.has_codeplug_loaded(main_hwnd):
                    self.progress.emit("Noch immer kein Codeplug im CPS erkannt.")
            summary = hytera_automation.clear_and_fill_from_csv(
                main_hwnd, self._model_name, self._codeplug_dir,
                self._radio_id, self._radio_alias, progress=self.progress.emit,
            )
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.finished_run.emit(summary)


class HyteraActionsWidget(QWidget):
    """Vertical-tab "Actions" pane for a Hytera codeplug (see CodeplugViewerWidget) - a single
    button that drives a REAL, separately-running Hytera "Customer Programming Software"
    window via hytera_automation.py: clears its Digital Channel table, then re-fills it from
    this codeplug's own already-generated Channels.csv, using simulated clicks exactly like a
    human operator would (see that module's own docstring for the full reverse-engineering
    background this design is built on, and its explicit crash-avoidance notes - this fragile,
    legacy MFC application crashed twice during that exploration, both times immediately after
    a pywinauto automation_id lookup this module deliberately never performs).

    Only ever constructed by CodeplugViewerWidget for a successfully-generated Hytera codeplug
    on Windows - this widget itself does not re-check either condition. Contact, Rx Group List,
    Digital Channel, Analog Channel, and Zone are all synced, in that order (see
    hytera_automation.clear_and_fill_from_csv()'s own docstring on why Contact/Rx Group List
    have to go first) - each gets its own line in the run summary. Contact is a full reconcile
    driven by CPS's own native Export/Import Conventional Contact feature, not live grid
    clicking (see hytera_automation.sync_contacts_via_import()'s own docstring); the other three
    each get their own overwrite-first/add-extra/delete-extra pass via simulated clicks.

    Runs the automation itself on a background thread (_HyteraRunWorker) so the GUI's own
    event loop never blocks mid-run, with live progress lines appended to a read-only log
    below the button - the exact sequence of steps this automation performs against someone
    else's real, currently-open CPS window is deliberately never hidden behind a single
    "done"/"failed" popup."""

    def __init__(
        self, codeplug_dir: Path, model_name: str, radio_id: str, radio_alias: str, parent=None
    ):
        super().__init__(parent)
        self._codeplug_dir = codeplug_dir
        self._model_name = model_name
        self._radio_id = radio_id
        self._radio_alias = radio_alias
        self._worker: _HyteraRunWorker | None = None

        warning = _wrapped_label(tr(
            "Diese Aktion greift auf ein PARALLEL LAUFENDES Hytera CPS-Fenster zu (wird "
            "gestartet, falls es noch nicht läuft) und gleicht dort „Contact“, „Rx Group "
            "List“, „Digital Channel“, „Analog Channel“ und „Zone“ jeweils mit den hier generierten "
            "Daten ab: Contact wird komplett neu aufgebaut über CPS' eigenen Export/Import "
            "(alle Talkgroup-Kontakte mit „!“-Präfix, manuell konfigurierte Kontakte mit "
            "„%“-Präfix und kleingeschriebenem Rufzeichen - echte, vom Gerät selbst angelegte "
            "Kontakte bleiben unangetastet), bei den anderen drei werden bestehende Einträge "
            "zuerst überschrieben, überzählige am Ende gelöscht, fehlende neu angelegt - per "
            "simulierten Maus-/Tastatureingaben, wie eine Bedienperson. Vorher im CPS sichern/"
            "exportieren, falls der dortige Stand noch gebraucht wird. Wurde CPS gerade erst "
            "gestartet, muss darin zuerst ein Codeplug geöffnet oder vom Funkgerät gelesen "
            "werden, bevor diese Aktion erneut gestartet wird. Die gesamte Automatisierung "
            "einschließlich Zonen wurde ausführlich live gegen eine echte CPS-Instanz getestet. Bei Unsicherheit "
            "zuerst mit einem unwichtigen Test-Codeplug prüfen."
        ))
        warning.setStyleSheet("color: #b45309;")

        self.run_btn = QPushButton(tr("📥 Dateien in Hytera CPS importieren"))
        self.run_btn.clicked.connect(self._on_run_clicked)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_view.setPlaceholderText(tr(
            "Noch nicht ausgeführt. Hytera CPS muss bereits geöffnet und der passende "
            "Codeplug geladen sein."
        ))

        layout = QVBoxLayout(self)
        layout.addWidget(warning)
        layout.addWidget(self.run_btn)
        layout.addWidget(self.log_view, 1)

    def _append_log(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def _on_run_clicked(self) -> None:
        if self._worker is not None:
            return
        reply = QMessageBox.question(
            self, tr("Dateien in Hytera CPS importieren"),
            tr(
                "Dies löscht ALLE bestehenden Kanäle im geöffneten Hytera CPS-Fenster (Digital "
                "Channel) unwiderruflich und legt danach die hier generierten neu an. Ist das "
                "geöffnete CPS-Fenster bereit (richtiges Gerät, keine ungesicherten wichtigen "
                "Änderungen)?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.log_view.clear()
        self.run_btn.setEnabled(False)
        self.run_btn.setText(tr("Läuft …"))
        worker = _HyteraRunWorker(
            self._codeplug_dir, self._model_name, self._radio_id, self._radio_alias, self
        )
        worker.progress.connect(self._append_log)
        worker.finished_run.connect(self._on_finished)
        worker.failed.connect(self._on_failed)
        worker.finished_run.connect(lambda *_: self._clear_worker())
        worker.failed.connect(lambda *_: self._clear_worker())
        worker.request_codeplug_choice.connect(
            lambda w=worker: self._on_request_codeplug_choice(w), Qt.ConnectionType.BlockingQueuedConnection
        )
        self._worker = worker
        worker.start()

    def _clear_worker(self) -> None:
        self._worker = None
        self.run_btn.setEnabled(True)
        self.run_btn.setText(tr("📥 Dateien in Hytera CPS importieren"))

    def _on_request_codeplug_choice(self, worker: "_HyteraRunWorker") -> None:
        """Runs on THIS (the GUI) thread even though it's called from the worker's background
        thread - the Qt.ConnectionType.BlockingQueuedConnection in _on_run_clicked() queues this onto the GUI
        event loop and blocks the worker's own emit() call until it returns, which is exactly
        what lets a plain, synchronous QMessageBox be used here instead of a more elaborate
        async back-and-forth. Sets worker.codeplug_choice_result directly (read by
        _HyteraRunWorker._ask_codeplug_choice() right after emit() unblocks) rather than a
        second signal back - simplest correct way to return one answer across this boundary."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Kein Codeplug im CPS geladen"))
        box.setText(tr(
            "Im geöffneten Hytera CPS-Fenster ist noch kein Codeplug geladen.\n\n"
            "1. Automatisch vom angeschlossenen Funkgerät lesen, oder\n"
            "2. Die Datei manuell im CPS-Fenster öffnen (z. B. „Open“) und danach unten "
            "bestätigen."
        ))
        read_btn = box.addButton(tr("1: Automatisch vom Funkgerät lesen"), QMessageBox.ButtonRole.ActionRole)
        manual_btn = box.addButton(tr("2: Manuell geöffnet – weiter"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(tr("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is read_btn:
            worker.codeplug_choice_result = "read"
        elif clicked is manual_btn:
            worker.codeplug_choice_result = "manual"
        else:
            worker.codeplug_choice_result = "cancel"

    def _on_finished(self, summary: str) -> None:
        self._append_log(tr("Fertig: {summary}").format(summary=summary))

    def _on_failed(self, message: str) -> None:
        self._append_log(tr("Fehler: {message}").format(message=message))
        QMessageBox.critical(self, tr("Fehler bei Hytera CPS-Automatisierung"), message)

    def cancel_running_action(self) -> None:
        """Hard-terminates the background automation thread if one is running - same
        QThread.terminate() shortcut GenerationDialog.reject() already uses for its own
        worker; hytera_automation.py has no cooperative cancellation points at all (it drives
        a live external CPS window via simulated clicks), so there is no clean mid-action stop.
        Called by CodeplugViewerWidget.stop_running_hytera_actions() when the window holding
        this widget is closed."""
        worker = self._worker
        if worker is None or not worker.isRunning():
            return
        worker.terminate()
        worker.wait()
        self._append_log(tr("--- Abgebrochen (Fenster geschlossen) ---"))
        self._clear_worker()


class CodeplugActionsWidget(QWidget):
    """Shared actions for every completed codeplug, plus optional manufacturer actions."""

    def __init__(self, codeplug_dir: Path, snapshot: dict[str, Any] | None, hytera_widget=None, parent=None):
        super().__init__(parent)
        self.hytera_widget: HyteraActionsWidget | None = hytera_widget

        # cpgen.main() now always renders the PDF documentation as part of normal
        # generation and includes it in the zip (see cpgen.pdf_documentation_filename()) -
        # this button only shows the already-generated file, it never generates one itself
        # any more. `snapshot` is still accepted (unused otherwise) so every existing caller
        # keeps working unchanged.
        import cpgen as cpgen_module

        self._output_path = codeplug_dir / cpgen_module.pdf_documentation_filename(codeplug_dir.name)
        self.pdf_btn = QPushButton(tr("📄 PDF-Dokumentation anzeigen"))
        self.pdf_btn.setEnabled(self._output_path.is_file())
        self.pdf_btn.clicked.connect(self._show_pdf)
        self.pdf_status = _wrapped_label(
            tr("Übersichtskarte, Detailkarten und vollständige Zonen-/Listen-Tabellen aus diesem Lauf.")
            if self.pdf_btn.isEnabled()
            else tr("Dieser Codeplug hat noch keine PDF-Dokumentation. Bitte (neu) erzeugen.")
        )

        layout = QVBoxLayout(self)
        layout.addWidget(self.pdf_btn)
        layout.addWidget(self.pdf_status)
        if hytera_widget is not None:
            separator = QFrame()
            separator.setFrameShape(QFrame.Shape.HLine)
            layout.addWidget(separator)
            layout.addWidget(hytera_widget, 1)
        else:
            layout.addStretch(1)

    def _show_pdf(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._output_path)))


class CodeplugViewerWidget(QWidget):
    """Shows every generated codeplug's CSV files - one tab per codeplug along the top
    (QTabWidget's default position), each containing a further tab per CSV file on the left
    edge (QTabWidget.TabPosition.West, ordered per _sorted_csv_files()), preceded by a "Log" tab
    (cpgen.py's own generate.log, if present - always first, per this widget's own purpose
    of "what actually happened last run" coming before "what it produced"), plus two
    additional tabs: "Karte" (an on-demand, live preview via CodeplugChannelsMapPanel/cpgen.
    build_codeplug_channels()) and "Kanäle" (the same on-demand live channel list, but as a table of every
    GeneratedChannel/Repeater property instead of a map - see _CHANNEL_TABLE_COLUMNS -
    refreshed via CodeplugChannelsMapPanel.built rather than its own separate live
    computation, since map_panel already does the exact same fetch for "Karte"), plus an
    "Actions" tab for every completed codeplug (see CodeplugActionsWidget). Every one of
    these is read fresh from disk, matching by this codeplug's own "<callsign>-<device_id>"
    name - from `config_path` if the caller passed one (whichever file generation actually
    ran against - MainWindow.current_path/GenerationDialog.config_path; the SAME parameter
    _known_codeplug_names() already requires callers pass for this exact reason: a config
    saved anywhere other than the very first default USER_CONFIG_PATH would otherwise make
    every one of these lookups fail to find its own codeplug, well before the Actions tab
    even gets a chance to check its manufacturer), else USER_CONFIG_PATH.

    A codeplug whose last run FAILED (see _codeplug_generation_failed() - its files
    directory holds only generate.log, no CSVs, since cpgen.py's own _write_failure_log()
    deliberately leaves it that way rather than deleting the directory outright) shows only
    its "Log" tab - no CSV/Karte/Kanäle tabs, since there's nothing valid to show there - and
    its own top-level tab label is colored red, so a failed codeplug stands out at a glance
    among a run that generated several.

    A CodeplugStatusBar sits above the tabs and reads the snapshot written by that exact
    successful generation run. Opening or selecting a codeplug never starts a rebuild just
    for statistics; old output without a snapshot is explicitly marked unavailable instead.

    A plain QWidget (not a QDialog) so GenerationDialog can embed one directly in place of
    its own log view once a run finishes, with no separate window/button involved -
    CodeplugViewerDialog below wraps one for the standalone "Codeplugs anzeigen"
    window/menu/toolbar case instead, adding the window chrome and bottom button row this
    widget itself deliberately doesn't have."""

    _FAILED_TAB_COLOR = QColor("#c0392b")

    def __init__(self, codeplug_dirs: list[Path], config_path: Path | None = None, parent=None):
        super().__init__(parent)
        import cpgen as cpgen_module

        # See the class docstring - whichever config file generation actually ran against;
        # None means USER_CONFIG_PATH (config_gui.py's own convention for "no override", same
        # as _known_codeplug_names()'s own `config_path` parameter).
        self._config_path = config_path

        # Kept for current_codeplug_dir() (CodeplugViewerDialog's own "Ordner öffnen"
        # button, one level up) - same order _codeplug_tabs' own tabs were added in below.
        self.codeplug_dirs = codeplug_dirs

        # Every "Actions" tab's own HyteraActionsWidget added below - kept so
        # stop_running_hytera_actions() can reach down and hard-cancel a running CPS
        # automation when the window holding this viewer closes (CodeplugViewerDialog.reject()/
        # GenerationDialog.reject()); otherwise these are only ever referenced anonymously via
        # addTab().
        self._hytera_actions_widgets: list[HyteraActionsWidget] = []

        self.codeplug_status_bar = CodeplugStatusBar()
        self.codeplug_status_bar.clicked.connect(self._on_status_clicked)

        self._codeplug_tabs = QTabWidget()
        _disable_tab_wheel_scroll(self._codeplug_tabs)
        # tr()'d here too, not just at every addTab(map_panel, ...) call below - this is the
        # STABLE IDENTITY _restore_vertical_tab() compares actual tab text against (see
        # _remember_vertical_tab()/_restore_vertical_tab()), so it must already be whatever
        # the "Karte" tab's own displayed text will actually be, in the CURRENTLY active
        # language, not the literal German source string - translating only the addTab()
        # call itself would otherwise silently break restoring "Karte" as the default
        # vertical tab under any language but German.
        self._current_vertical_tab_label = tr("Vorschau-Karte")
        self._codeplug_tabs.currentChanged.connect(self._restore_vertical_tab)
        status_names = []
        for codeplug_dir in codeplug_dirs:
            failed = _codeplug_generation_failed(codeplug_dir)
            file_tabs = QTabWidget()
            _disable_tab_wheel_scroll(file_tabs)
            file_tabs.setTabPosition(QTabWidget.TabPosition.West)
            file_tabs.currentChanged.connect(
                lambda index, tabs=file_tabs: self._remember_vertical_tab(tabs, index)
            )
            log_path = codeplug_dir / cpgen_module.LOG_FILENAME
            snapshot = _load_view_snapshot(codeplug_dir)
            if not failed:
                # "Actions" is added first (leftmost/topmost among this codeplug's own
                # vertical tabs) so its own trigger button is the first thing visible -
                # explicitly requested. Only for a Hytera codeplug (the only manufacturer
                # hytera_automation.py targets) on Windows (that module's own hard
                # requirement) - resolved fresh from self._config_path (see the class
                # docstring) via the same _resolve_codeplug_for_map() the "Karte"/"Kanäle"
                # tabs below use, so this agrees with them on which codeplug entry (if any) a
                # given output directory actually belongs to. A ValueError (entry removed/
                # renamed since generation, unknown manufacturer, ...) just means no
                # "Actions" tab - the CSV/Log tabs below are unaffected either way.
                hytera_actions_widget = None
                if platform.system() == "Windows":
                    try:
                        _, hytera_model, resolved_codeplug, _label = _resolve_codeplug_for_map(
                            load_yaml(self._config_path or USER_CONFIG_PATH), codeplug_dir.name
                        )
                    except ValueError:
                        hytera_model = None
                        resolved_codeplug = None
                    if resolved_codeplug is not None and resolved_codeplug.manufacturer == "Hytera":
                        assert hytera_model is not None
                        identity = snapshot.get("identity") if isinstance(snapshot, dict) else None
                        snapshot_radio_id = identity.get("radio_id") if isinstance(identity, dict) else None
                        snapshot_radio_alias = identity.get("radio_alias") if isinstance(identity, dict) else None
                        hytera_actions_widget = HyteraActionsWidget(
                            codeplug_dir, hytera_model.name,
                            str(snapshot_radio_id or resolved_codeplug.dmr_id),
                            str(snapshot_radio_alias or resolved_codeplug.name),
                        )
                        self._hytera_actions_widgets.append(hytera_actions_widget)
                actions_widget = CodeplugActionsWidget(codeplug_dir, snapshot, hytera_actions_widget)
                file_tabs.addTab(actions_widget, tr("Actions"))
                map_panel = CodeplugChannelsMapPanel(show_open_window_button=False, show_build_button=False)
                map_panel.configure(
                    config_provider=lambda: load_yaml(self._config_path or USER_CONFIG_PATH),
                    match_provider=lambda name=codeplug_dir.name: name,
                )
                map_data = snapshot.get("map") if isinstance(snapshot, dict) else None
                if isinstance(map_data, dict):
                    saved_zones = list(map_data.get("zones") or [])
                    # FILTER_OV by default when this saved snapshot actually has an OV/
                    # Distrikt shape, same "show OV channels by default" as a live build's
                    # own _on_built() - explicitly requested.
                    default_selection = {map_panel.FILTER_GEO_ZONE}
                    if any(zone.get("is_dok_voronoi") or zone.get("is_dok_distrikt") for zone in saved_zones):
                        default_selection.add(map_panel.FILTER_OV)
                    map_panel.seed(
                        [tuple(channel) for channel in map_data.get("channels") or []],
                        set(map_data.get("geo_zone_channel_names") or []),
                        saved_zones, default_selection,
                        list(map_data.get("missing_geo_names") or []),
                        alphabetical_zone_names=list(map_data.get("alphabetical_zone_names") or []),
                        geo_zone_channel_map=dict(map_data.get("geo_zone_channel_map") or {}),
                    )
                file_tabs.addTab(map_panel, tr("Vorschau-Karte"))
                for csv_path in _sorted_csv_files(codeplug_dir):
                    file_tabs.addTab(_load_csv_into_table(csv_path), csv_path.name)
            # Statistics are a separate concern from the file tabs above - a FAILED codeplug
            # still shows only its "Log" tab there (nothing else survived), but a snapshot
            # can still exist for it (cpgen.py's own _write_failure_log() writes one when
            # the failure happened late enough that codeplug.zones/.channels were already
            # populated - e.g. a device-limits refusal, not an earlier generate_zones() one)
            # - explicitly requested, so the statistics bar isn't blank just because the run
            # was refused.
            if snapshot is not None:
                status_names.append(codeplug_dir.name)
                stats = snapshot.get("stats") if isinstance(snapshot, dict) else None
                if stats is not None:
                    self.codeplug_status_bar.update_stats(codeplug_dir.name, stats)
            if log_path.exists():
                file_tabs.addTab(_load_log_into_view(log_path, failed=failed), tr("Log"))
            tab_index = self._codeplug_tabs.addTab(file_tabs, codeplug_dir.name)
            if failed:
                self._codeplug_tabs.tabBar().setTabTextColor(tab_index, self._FAILED_TAB_COLOR)

        self.codeplug_status_bar.set_names(status_names)
        self.codeplug_status_bar.setMaximumHeight(min(self.codeplug_status_bar.natural_height(), 260))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.codeplug_status_bar)
        layout.addWidget(self._codeplug_tabs)

    def current_codeplug_dir(self) -> Path | None:
        """The Path behind whichever top-level codeplug tab is currently active - used by
        CodeplugViewerDialog's own "📂 Codeplug-Ordner öffnen" button. None if there are no
        tabs at all (shouldn't happen - both callers only ever construct this with at least
        one codeplug_dirs entry)."""
        index = self._codeplug_tabs.currentIndex()
        if 0 <= index < len(self.codeplug_dirs):
            return self.codeplug_dirs[index]
        return None

    def _remember_vertical_tab(self, tabs: QTabWidget, index: int) -> None:
        if index >= 0:
            self._current_vertical_tab_label = tabs.tabText(index)

    def _restore_vertical_tab(self, _index: int) -> None:
        tabs = self._codeplug_tabs.currentWidget()
        if not isinstance(tabs, QTabWidget):
            return
        for candidate in range(tabs.count()):
            if tabs.tabText(candidate) == self._current_vertical_tab_label:
                tabs.setCurrentIndex(candidate)
                return
        tabs.setCurrentIndex(0)

    def _on_status_clicked(self, name: str) -> None:
        for index in range(self._codeplug_tabs.count()):
            if self._codeplug_tabs.tabText(index) == name:
                self._codeplug_tabs.setCurrentIndex(index)
                return

    def stop_running_hytera_actions(self) -> None:
        """Hard-cancels any currently-running Hytera CPS automation in every "Actions" tab
        this viewer owns - see HyteraActionsWidget.cancel_running_action(). Called by
        CodeplugViewerDialog.reject()/GenerationDialog.reject() when the window closes."""
        for widget in self._hytera_actions_widgets:
            widget.cancel_running_action()


class CodeplugViewerDialog(QDialog):
    """Standalone window wrapper around CodeplugViewerWidget - used from MainWindow's Tools
    menu/toolbar "Codeplugs anzeigen" (any time) for a live, independent look at on-disk
    output. GenerationDialog instead embeds a CodeplugViewerWidget directly in place of its
    own log view once a run finishes (see its own docstring) - no separate window, no
    button, and none of this dialog's own window chrome/bottom buttons.

    Adds a bottom "📂 Codeplug-Ordner öffnen" (opens whichever codeplug tab is currently
    active - see CodeplugViewerWidget.current_codeplug_dir()) and "Schließen" button row,
    plus the window title/size/maximize flags. Maximize is enabled, since a wide CSV like
    Channel.CSV (or the "Kanäle" tab itself) benefits from all the screen space a viewer can
    get."""

    def __init__(self, codeplug_dirs: list[Path], config_path: Path | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(
            tr("Codeplug: {name}").format(name=codeplug_dirs[0].name) if len(codeplug_dirs) == 1
            else tr("Codeplug-Ansicht")
        )
        self.resize(1100, 700)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowMinimizeButtonHint)

        self.viewer = CodeplugViewerWidget(codeplug_dirs, config_path=config_path, parent=self)

        open_folder_btn = QPushButton(tr("📂 Codeplug-Ordner öffnen"))
        open_folder_btn.clicked.connect(self._open_folder)
        close_btn = QPushButton(tr("Schließen"))
        close_btn.clicked.connect(self.reject)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(open_folder_btn)
        bottom.addWidget(close_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(self.viewer)
        layout.addLayout(bottom)

    def _open_folder(self) -> None:
        """Opens the currently-active codeplug tab's own output directory - unlike
        GenerationDialog._open_folder()/MainWindow._open_codeplug_folder() (both always
        Windows-only via a hidden/absent button), this dialog isn't itself platform-gated,
        so the button always shows and this handler informs instead on anything else."""
        target = self.viewer.current_codeplug_dir()
        if target is None:
            return
        if platform.system() != "Windows":
            QMessageBox.information(
                self, tr("Nicht verfügbar"),
                tr("Automatisches Öffnen wird nur unter Windows unterstützt. Codeplug-Ordner: {target}").format(
                    target=target
                ),
            )
            return
        try:
            os.startfile(str(target))  # noqa: S606 - Windows-only, guarded above
        except OSError as exc:
            QMessageBox.warning(self, tr("Ordner öffnen fehlgeschlagen"), str(exc))

    def reject(self) -> None:
        """The "Schließen" button (close_btn.clicked.connect(self.reject) above) and the
        window's own close button/Escape (QDialog's default closeEvent() calls reject()) both
        funnel through here - hard-cancel any running Hytera CPS automation first, same
        reasoning as GenerationDialog.reject()."""
        self.viewer.stop_running_hytera_actions()
        super().reject()


class GenerationDialog(QDialog):
    """Live stdout/stderr view for one GenerationWorker run. An "Abbrechen" button (visible
    only while the worker is running) hard-terminates it - cpgen.main() is a fully
    synchronous call chain with no cooperative cancellation points, so there's no clean way
    to stop it mid-flight; whatever network call was in progress is simply abandoned, not
    unwound. The window's own close button/Escape do the same (see reject()), rather than
    being blocked while running as before.

    Once finished, the log view (self.text_edit, inside self.stack) is automatically
    replaced in place by an embedded CodeplugViewerWidget for the just-generated output -
    no button, no separate window (unlike MainWindow's own Tools-menu/toolbar "Codeplugs
    anzeigen", which still opens a standalone CodeplugViewerDialog - see _view_codeplugs()).
    Alongside that switch, this dialog shows either a Windows "📂 Codeplug-Ordner öffnen"
    button (opens `output_dir` in Explorer, without closing this dialog) plus a plain
    "Schließen" button next to it, or, everywhere else, the output path as text next to an
    OK button - these still control THIS dialog's own lifecycle/output_dir, independent of
    whichever codeplug tab the embedded viewer happens to have active.

    `only` (default None, meaning every configured codeplug): restricts the run to just one
    codeplug (see GenerationWorker/cpgen.main()'s own `only`) - the embedded viewer then also
    only ever shows that one codeplug's own directory, not every already-generated one under
    `output_dir` (see _on_finished()). config_gui.py's own codeplug-tab context menu ("Nur
    diesen Codeplug erzeugen") passes this; MainWindow._generate_codeplugs()'s own "Codeplugs
    generieren" menu/toolbar action leaves it at the default."""

    def __init__(
        self, output_dir: Path, ignore_codeplug_overrides: bool = False, config_path: Path | None = None,
        parent=None, only: str | None = None, log_level: str = "INFO",
    ):
        super().__init__(parent)
        self.setWindowTitle(
            tr("Codeplug {only!r} wird erzeugt…").format(only=only) if only
            else tr("Codeplugs werden erzeugt…")
        )
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowMinimizeButtonHint)
        self.output_dir = output_dir
        self.only = only
        # Set by _on_finished() once a CodeplugViewerWidget gets embedded in self.stack - lets
        # reject() reach down and hard-cancel any running Hytera CPS automation the same way
        # CodeplugViewerDialog.reject() does, since that widget is otherwise only reachable as
        # a local variable there.
        self._viewer: "CodeplugViewerWidget | None" = None
        # Same file GenerationWorker actually reads from (see its own docstring) - passed
        # through to _known_codeplug_names() by _on_finished()'s own orphan-check, so it
        # checks the SAME config generation just used, not always USER_CONFIG_PATH
        # regardless (see _known_codeplug_names()'s own docstring for why that distinction
        # matters - a just-generated codeplug would otherwise look orphaned).
        self.config_path = config_path

        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        # Holds self.text_edit (index 0) until _on_finished() embeds a CodeplugViewerWidget
        # and switches to it automatically - see that method. Hidden for the DURATION of a
        # non-DEBUG-level run (self.zone_bars below covers live progress on its own - see
        # log_level_combo's own tooltip, "Fortschrittsbalken bleiben in jeder Stufe aktiv")
        # since radiohorizon_zones.py's own report() (see log_levels.py) then suppresses
        # everything but WARNING-or-worse, leaving this box empty and pointless to show -
        # explicitly requested, a failure still surfaces via _on_finished()'s own embedded
        # result view instead (see there for why this becomes visible again unconditionally
        # once the run ends, even if that view itself has nothing to embed).
        self.stack = QStackedWidget()
        self.stack.addWidget(self.text_edit)
        self.stack.setVisible(log_level == "DEBUG")

        self.cancel_btn = QPushButton(tr("Abbrechen"))
        self.cancel_btn.clicked.connect(self.reject)

        self.path_label = QLabel()
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_label.setVisible(False)

        self.open_folder_btn = QPushButton(tr("📂 Codeplug-Ordner öffnen"))
        self.open_folder_btn.setVisible(False)
        self.open_folder_btn.clicked.connect(self._open_folder)

        # Windows-only, next to open_folder_btn - closes without opening Explorer, for
        # anyone who doesn't want a new window popping up just to dismiss this dialog.
        self.close_btn = QPushButton(tr("Schließen"))
        self.close_btn.setVisible(False)
        self.close_btn.clicked.connect(self.accept)

        self.ok_btn = QPushButton("OK")
        self.ok_btn.setVisible(False)
        self.ok_btn.clicked.connect(self.accept)

        bottom = QHBoxLayout()
        bottom.addWidget(self.cancel_btn)
        bottom.addWidget(self.path_label)
        bottom.addStretch(1)
        bottom.addWidget(self.open_folder_btn)
        bottom.addWidget(self.close_btn)
        bottom.addWidget(self.ok_btn)

        layout = QVBoxLayout(self)
        self.zone_bars = ZoneProgressWidget()
        layout.addWidget(self.zone_bars)
        layout.addWidget(self.stack)
        layout.addLayout(bottom)

        # Explicitly requested ("Fenstergröße an Inhalt anpassen und minimale Größe"): a
        # fixed 1200x700 regardless of content left a large blank area once
        # ZoneProgressWidget's own compact table redesign made its natural height far
        # smaller than before - most visible in the common non-DEBUG case, where self.stack
        # (holding the log view) starts hidden and contributes no size at all. log_level ==
        # "DEBUG" keeps a generous starting size instead of adjustSize()'s own (much smaller)
        # natural fit, since the log view genuinely benefits from real screen space to
        # actually read while streaming - text_edit has no size hint of its own that would
        # otherwise make adjustSize() reserve room for it.
        self.setMinimumSize(700, 220)
        if log_level == "DEBUG":
            self.resize(1200, 700)
        else:
            self.adjustSize()

        self.worker = GenerationWorker(output_dir, ignore_codeplug_overrides, config_path, self, only)
        self.worker.output_written.connect(self._append_text)
        self.worker.zone_progress.connect(self.zone_bars.on_event)
        self.worker.finished_generation.connect(self._on_finished)
        self.worker.start()

    def _append_text(self, text: str) -> None:
        # Insert via a detached cursor so a user's active selection (made to copy earlier
        # output while generation is still streaming) isn't collapsed by every incoming chunk.
        insert_cursor = QTextCursor(self.text_edit.document())
        insert_cursor.movePosition(QTextCursor.MoveOperation.End)
        insert_cursor.insertText(text)
        if not self.text_edit.textCursor().hasSelection():
            self.text_edit.setTextCursor(insert_cursor)
            self.text_edit.ensureCursorVisible()

    def _on_finished(self, exit_code: int) -> None:
        self.zone_bars.finish(tr("Fertig") if exit_code == 0 else tr("Fehler"))
        self._append_text(tr("\n--- Fertig (Exit-Code {exit_code}) ---\n").format(exit_code=exit_code))
        self.cancel_btn.setVisible(False)
        # Unconditionally, regardless of __init__'s own log_level-gated visibility above -
        # once the run is over there's always something worth looking at here: normally the
        # embedded result view added below, or, in the rare case nothing could be embedded
        # at all (see the empty-codeplug_dirs edge case just below), whatever this dialog's
        # own text_edit did capture instead of leaving it hidden with no explanation at all.
        self.stack.setVisible(True)
        # Switched to whenever there's anything to look at, not just on a fully clean
        # exit_code 0 run - a partial failure still leaves every SUCCEEDED codeplug's own
        # files there, plus a red, log-only tab for each one that failed (see
        # _codeplug_generation_failed()), so the viewer is worth showing either way.
        if self.only:
            # Scoped to just the one codeplug this run actually targeted (see this class's
            # own docstring) - not _find_codeplug_dirs()'s full sweep of everything ever
            # generated under output_dir, most of which this run never touched at all.
            only_dir = self.output_dir / self.only
            codeplug_dirs = [only_dir] if only_dir.is_dir() else []
        else:
            codeplug_dirs = _find_codeplug_dirs(self.output_dir)
            if codeplug_dirs:
                codeplug_dirs = _prune_orphaned_codeplug_dirs(
                    self, self.output_dir, codeplug_dirs, _known_codeplug_names(self.config_path)
                )
        if codeplug_dirs:
            viewer = CodeplugViewerWidget(codeplug_dirs, config_path=self.config_path, parent=self)
            self._viewer = viewer
            self.stack.addWidget(viewer)
            self.stack.setCurrentWidget(viewer)
            # The zone-progress bars above are done their job once the result view (map +
            # per-codeplug tabs) is actually shown - explicitly requested. Left visible in
            # the codeplug_dirs-empty case just above (falls back to the plain text_edit,
            # no map at all), so the run's own final "Fertig"/"Fehler" state stays visible
            # there instead of disappearing with nothing to look at in its place.
            self.zone_bars.setVisible(False)
            # Explicitly requested: the compact size __init__ starts with (see above) has no
            # room at all for the embedded map/per-codeplug tabs this view just switched
            # to - maximize rather than picking some other arbitrary fixed size, so this
            # always uses whatever screen space is actually available.
            self.showMaximized()
        if platform.system() == "Windows":
            self.open_folder_btn.setVisible(True)
            self.close_btn.setVisible(True)
        else:
            self.path_label.setText(str(self.output_dir))
            self.path_label.setVisible(True)
            self.ok_btn.setVisible(True)

    def _open_folder(self) -> None:
        try:
            os.startfile(str(self.output_dir))  # noqa: S606 - Windows-only, guarded above
        except OSError as exc:
            QMessageBox.warning(self, tr("Ordner öffnen fehlgeschlagen"), str(exc))

    def reject(self) -> None:
        """Escape, the window's own close button (QDialog's default closeEvent() itself
        calls reject()), and the "Abbrechen" button here all funnel through this - if the
        worker is still running, hard-terminate it first rather than blocking the close."""
        if self.worker.isRunning():
            self.worker.terminate()
            self.worker.wait()
            self._append_text(tr("\n--- Abgebrochen ---\n"))
        if self._viewer is not None:
            self._viewer.stop_running_hytera_actions()
        super().reject()


def _format_duration(days: float) -> str:
    """days -> "X Tag(e), Y Stunde(n), Z Minute(n)" (correct singular/plural in either
    language, zero components omitted except minutes when everything else is also zero)."""
    total_minutes = round(days * 24 * 60)
    day_count, remainder_minutes = divmod(total_minutes, 24 * 60)
    hour_count, minute_count = divmod(remainder_minutes, 60)
    parts = []
    if day_count:
        parts.append(tr("{count} Tag" if day_count == 1 else "{count} Tage").format(count=day_count))
    if hour_count:
        parts.append(tr("{count} Stunde" if hour_count == 1 else "{count} Stunden").format(count=hour_count))
    if minute_count or not parts:
        parts.append(tr("{count} Minute" if minute_count == 1 else "{count} Minuten").format(count=minute_count))
    return ", ".join(parts)


def _format_eta(seconds: float) -> str:
    """seconds -> "X Minute(n) Y Sekunde(n)"/"X Sekunde(n)" (correct singular/plural in
    either language) - used for ChannelComparisonWorker's own live per-country progress ETA
    (see ChannelComparisonTab._on_progress()), a much shorter timescale than
    _format_duration()'s own days/hours/minutes (cache validity), so this only ever goes up
    to minutes+seconds."""
    total_seconds = max(0, round(seconds))
    minute_count, second_count = divmod(total_seconds, 60)
    parts = []
    if minute_count:
        parts.append(tr("{count} Minute" if minute_count == 1 else "{count} Minuten").format(count=minute_count))
    if second_count or not parts:
        parts.append(tr("{count} Sekunde" if second_count == 1 else "{count} Sekunden").format(count=second_count))
    return " ".join(parts)


def _format_cache_status(status: dict) -> str:
    if not status["exists"]:
        return tr("kein Cache")
    remaining = status["remaining_days"]
    if remaining <= 0:
        return tr("abgelaufen (vor {duration})").format(duration=_format_duration(abs(remaining)))
    return tr("noch {duration} gültig").format(duration=_format_duration(remaining))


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
        self.setWindowTitle(tr("Cache-Management"))
        self._worker: CacheRefreshWorker | None = None
        self._rows: dict[str, dict[str, Any]] = {}
        self._last_background_error = ""

        # All boxes live in a scroll area; only the Close button stays fixed at the bottom.
        outer_layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        scroll.setWidget(content)
        outer_layout.addWidget(scroll, 1)
        layout.addWidget(_wrapped_label(tr(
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
        )))

        import cache_admin

        for source in cache_admin.SOURCES:
            layout.addWidget(self._build_source_box(source))
        layout.addWidget(self._build_last_heard_box())
        layout.addWidget(self._build_radiohorizon_cache_box())
        layout.addWidget(self._build_radiohorizon_background_box())
        layout.addWidget(self._build_elevation_box())

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)
        outer_layout.addWidget(buttons)
        self.resize(680, 800)
        self._refresh_status()
        self._background_status_timer = QTimer(self)
        self._background_status_timer.timeout.connect(self._refresh_radiohorizon_background_status)
        self._background_status_timer.start(1000)

    def _build_source_box(self, source: str) -> QGroupBox:
        import cache_admin

        box = QGroupBox(cache_admin.SOURCE_LABELS[source])
        box_layout = QVBoxLayout(box)

        country_list = None
        status_label = None
        if cache_admin.SOURCE_HAS_PER_COUNTRY_CACHE[source]:
            country_list = QListWidget()
            country_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            country_list.setMinimumHeight(140)
            box_layout.addWidget(country_list)

            selection_row = QHBoxLayout()
            invalidate_sel_btn = QPushButton(tr("Invalidieren (Auswahl)"))
            invalidate_sel_btn.clicked.connect(lambda _checked=False, s=source: self._invalidate(s, selection_only=True))
            refresh_sel_btn = QPushButton(tr("Aktualisieren (Auswahl)"))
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
        invalidate_all_btn = QPushButton(tr("Alle invalidieren") if country_list is not None else tr("Invalidieren"))
        invalidate_all_btn.clicked.connect(lambda _checked=False, s=source: self._invalidate(s, selection_only=False))
        refresh_all_btn = QPushButton(tr("Alle aktualisieren") if country_list is not None else tr("Aktualisieren"))
        refresh_all_btn.clicked.connect(lambda _checked=False, s=source: self._refresh(s, selection_only=False))
        all_row.addWidget(invalidate_all_btn)
        all_row.addWidget(refresh_all_btn)
        all_row.addStretch(1)
        box_layout.addLayout(all_row)

        self._rows[source] = {"status_label": status_label, "country_list": country_list}
        return box

    def _build_elevation_box(self) -> QGroupBox:
        """Copernicus DEM's own cache doesn't fit the per-country/single-shared-file model
        _build_source_box() renders (see cache_admin.py's own module docstring for why) -
        one tile per 1x1-degree map cell touched so far, no api_token, never stale, so no
        "Aktualisieren" either. Just a status line (tile/marker count, total size on disk)
        and one "Invalidieren" button that clears the whole cache."""
        box = QGroupBox(tr("Copernicus DEM (Höhendaten)"))
        box_layout = QVBoxLayout(box)
        self._elevation_status_label = _wrapped_label("…")
        box_layout.addWidget(self._elevation_status_label)
        invalidate_btn = QPushButton(tr("Invalidieren"))
        invalidate_btn.clicked.connect(self._invalidate_elevation)
        row = QHBoxLayout()
        row.addWidget(invalidate_btn)
        row.addStretch(1)
        box_layout.addLayout(row)
        return box

    def _build_radiohorizon_cache_box(self) -> QGroupBox:
        box = QGroupBox(tr("Radiohorizont"))
        box_layout = QVBoxLayout(box)
        self._radiohorizon_cache_status_label = _wrapped_label("…")
        box_layout.addWidget(self._radiohorizon_cache_status_label)
        row = QHBoxLayout()
        path_btn = QPushButton(tr("Dämpfungswerte invalidieren"))
        path_btn.clicked.connect(self._invalidate_radiohorizon_path_loss)
        membership_btn = QPushButton(tr("Zugehörigkeiten invalidieren"))
        membership_btn.clicked.connect(self._invalidate_radiohorizon_membership)
        plans_btn = QPushButton(tr("Kandidatenplanung invalidieren"))
        plans_btn.clicked.connect(self._invalidate_radiohorizon_plans)
        row.addWidget(path_btn)
        row.addWidget(membership_btn)
        row.addWidget(plans_btn)
        row.addStretch(1)
        box_layout.addLayout(row)
        return box

    def _build_last_heard_box(self) -> QGroupBox:
        box = QGroupBox(tr("BrandMeister Last Heard (Tagesläufe)"))
        box_layout = QVBoxLayout(box)
        box_layout.addWidget(_wrapped_label(tr(
            "Pro Tag und Abfrage wird ein Snapshot 90 Tage aufbewahrt. Die Codeplug-"
            "Erstellung verwendet die Vereinigungsmenge aller Snapshots. Wird der heutige "
            "Lauf gelöscht, ist bei der nächsten Erstellung eine neue Live-Abfrage möglich."
        )))
        day_row = QHBoxLayout()
        self._last_heard_day_combo = QComboBox()
        delete_day_btn = QPushButton(tr("Ausgewählten Tag löschen"))
        delete_day_btn.clicked.connect(self._invalidate_last_heard_day)
        day_row.addWidget(self._last_heard_day_combo, 1)
        day_row.addWidget(delete_day_btn)
        box_layout.addLayout(day_row)

        repeater_row = QHBoxLayout()
        self._last_heard_repeater_combo = QComboBox()
        delete_repeater_btn = QPushButton(tr("Ausgewähltes Relais löschen"))
        delete_repeater_btn.clicked.connect(self._invalidate_last_heard_repeater)
        repeater_row.addWidget(self._last_heard_repeater_combo, 1)
        repeater_row.addWidget(delete_repeater_btn)
        box_layout.addLayout(repeater_row)

        delete_all_btn = QPushButton(tr("Alle Last-Heard-Läufe löschen"))
        delete_all_btn.clicked.connect(self._invalidate_all_last_heard)
        all_row = QHBoxLayout()
        all_row.addWidget(delete_all_btn)
        all_row.addStretch(1)
        box_layout.addLayout(all_row)
        return box

    def _build_radiohorizon_background_box(self) -> QGroupBox:
        box = QGroupBox(tr("Radiohorizont-Hintergrundberechnung"))
        layout = QVBoxLayout(box)
        self._radiohorizon_background_label = _wrapped_label("…")
        layout.addWidget(self._radiohorizon_background_label)
        # Two separate bars: codeplugs, and unique (zone, device parameters) units over all codeplugs.
        # Same colored bar / "Background idle" text as the main toolbar (see _BackgroundStatusBar).
        self._radiohorizon_background_codeplug_progress = _BackgroundStatusBar(
            mode="codeplugs", bar_format=tr("Codeplugs: %v/%m"), limit_width=False
        )
        self._radiohorizon_background_progress = _BackgroundStatusBar(
            mode="units", bar_format=tr("Zonen: %v/%m (%p%)"), limit_width=False
        )
        layout.addWidget(self._radiohorizon_background_codeplug_progress)
        layout.addWidget(self._radiohorizon_background_progress)
        main_window = self.parent()
        general_tab = getattr(main_window, "general_tab", None)
        self._radiohorizon_background_enabled = QCheckBox(tr("Hintergrundberechnung aktiv"))
        self._radiohorizon_background_enabled.setChecked(
            general_tab.background_enabled_check.isChecked() if general_tab is not None else True
        )
        self._radiohorizon_background_enabled.toggled.connect(self._enable_radiohorizon_background)
        self._radiohorizon_background_workers = QSpinBox()
        import radiohorizon_background
        self._radiohorizon_background_workers.setRange(1, radiohorizon_background.max_workers())
        self._radiohorizon_background_workers.setValue(radiohorizon_background.workers())
        self._radiohorizon_background_workers.valueChanged.connect(
            self._set_radiohorizon_background_workers
        )
        enabled_row = QHBoxLayout()
        enabled_row.addWidget(self._radiohorizon_background_enabled)
        enabled_row.addStretch(1)
        enabled_row.addWidget(QLabel(tr("Worker:")))
        enabled_row.addWidget(self._radiohorizon_background_workers)
        layout.addLayout(enabled_row)
        row = QHBoxLayout()
        self._radiohorizon_background_toggle = QPushButton()
        self._radiohorizon_background_log = QPushButton(tr("📋 Log anzeigen"))
        self._radiohorizon_background_toggle.clicked.connect(self._toggle_radiohorizon_background)
        self._radiohorizon_background_log.clicked.connect(
            self._show_radiohorizon_background_log
        )
        row.addWidget(self._radiohorizon_background_toggle)
        row.addWidget(self._radiohorizon_background_log)
        row.addStretch(1)
        layout.addLayout(row)
        return box

    def _show_radiohorizon_background_log(self) -> None:
        _open_radiohorizon_background_log(self)

    def _enable_radiohorizon_background(self, enabled: bool) -> None:
        main_window = self.parent()
        if hasattr(main_window, "set_background_enabled"):
            main_window.set_background_enabled(enabled)
        self._refresh_radiohorizon_background_status()

    def _set_radiohorizon_background_workers(self, count: int) -> None:
        main_window = self.parent()
        if hasattr(main_window, "set_background_workers"):
            main_window.set_background_workers(count)

    def _toggle_radiohorizon_background(self) -> None:
        """One Start/Pause toggle (same behaviour as the main toolbar's): pauses a running
        job, otherwise (re)starts and re-plans."""
        import radiohorizon_background

        if _radiohorizon_background_is_active(radiohorizon_background.status()):
            _set_radiohorizon_background_running(False, None)
            self._refresh_status()
        else:
            self._resume_radiohorizon_background()

    def _resume_radiohorizon_background(self) -> None:
        self._last_background_error = ""
        parent = self.parent()
        source = parent._background_plan_source() if hasattr(parent, "_background_plan_source") else None
        _set_radiohorizon_background_running(True, source)
        self._refresh_status()

    def _refresh_radiohorizon_background_status(self) -> None:
        import radiohorizon_background
        background = radiohorizon_background.status()
        state = _radiohorizon_background_state_label(background["state"])
        current = background["zone"] or background["message"]
        text = tr("Status: {state}").format(state=state)
        if current:
            text += f"; {current}"
        self._radiohorizon_background_label.setText(text)
        self._radiohorizon_background_codeplug_progress.update_from_status(background)
        self._radiohorizon_background_progress.update_from_status(background)
        enabled = bool(background["enabled"])
        if self._radiohorizon_background_enabled.isChecked() != enabled:
            self._radiohorizon_background_enabled.blockSignals(True)
            self._radiohorizon_background_enabled.setChecked(enabled)
            self._radiohorizon_background_enabled.blockSignals(False)
        _style_background_toggle(self._radiohorizon_background_toggle, background)
        error = str(background["error"])
        if error and error != self._last_background_error:
            self._last_background_error = error
            QMessageBox.warning(
                self, tr("Hintergrundberechnung fehlgeschlagen"),
                tr("Die Radiohorizont-Hintergrundberechnung wurde angehalten.\n\n"
                   "{error}\n\nBeheben Sie die Ursache und klicken Sie danach auf "
                   "„Start“.").format(error=error),
            )

    def _last_heard_config(self):
        import config as config_module
        return config_module.CpgenConfig.load().brandmeister_config()

    def _show_last_heard_deleted(self, deleted: int) -> None:
        self._refresh_status()
        QMessageBox.information(
            self, tr("Gelöscht"),
            tr("{count} Last-Heard-Snapshot-Datei(en) gelöscht.").format(count=deleted),
        )

    def _invalidate_last_heard_day(self) -> None:
        import cache_admin
        day = self._last_heard_day_combo.currentData()
        if not day:
            QMessageBox.information(
                self, tr("Keine Auswahl"), tr("Es ist kein gecachter Tag zum Löschen vorhanden.")
            )
            return
        self._show_last_heard_deleted(cache_admin.invalidate_last_heard_day(day, self._last_heard_config()))

    def _invalidate_last_heard_repeater(self) -> None:
        import cache_admin
        repeater_id = self._last_heard_repeater_combo.currentData()
        if repeater_id is None:
            QMessageBox.information(
                self, tr("Keine Auswahl"), tr("Es ist kein gecachtes Relais zum Löschen vorhanden.")
            )
            return
        self._show_last_heard_deleted(
            cache_admin.invalidate_last_heard_repeater(repeater_id, self._last_heard_config())
        )

    def _invalidate_all_last_heard(self) -> None:
        import cache_admin
        self._show_last_heard_deleted(cache_admin.invalidate_all_last_heard(self._last_heard_config()))

    def _invalidate_elevation(self) -> None:
        import cache_admin

        deleted = cache_admin.elevation_invalidate_all()
        self._resume_radiohorizon_background()
        self._refresh_status()
        QMessageBox.information(
            self, tr("Invalidiert"), tr("{count} Cache-Datei(en) gelöscht.").format(count=deleted)
        )

    def _invalidate_radiohorizon_path_loss(self) -> None:
        import cache_admin
        import config as config_module

        deleted = cache_admin.invalidate_radiohorizon_path_loss(config_module.CpgenConfig.load().cache_dir)
        self._resume_radiohorizon_background()
        self._refresh_status()
        QMessageBox.information(
            self, tr("Invalidiert"),
            tr("{count} Dämpfungs-Cache-Datei(en) gelöscht.").format(count=deleted),
        )

    def _invalidate_radiohorizon_plans(self) -> None:
        import cache_admin
        import config as config_module

        deleted = cache_admin.invalidate_radiohorizon_plans(config_module.CpgenConfig.load().cache_dir)
        self._resume_radiohorizon_background()
        self._refresh_status()
        QMessageBox.information(
            self, tr("Invalidiert"),
            tr("{count} Kandidatenplanungs-Cache-Datei(en) gelöscht.").format(count=deleted),
        )

    def _invalidate_radiohorizon_membership(self) -> None:
        import cache_admin
        import config as config_module

        deleted = cache_admin.invalidate_radiohorizon_membership(config_module.CpgenConfig.load().cache_dir)
        self._resume_radiohorizon_background()
        self._refresh_status()
        QMessageBox.information(
            self, tr("Invalidiert"),
            tr("{count} Zugehörigkeits-Cache-Datei(en) gelöscht.").format(count=deleted),
        )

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
                previously_selected = {item.data(Qt.ItemDataRole.UserRole) for item in country_list.selectedItems()}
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
                    list_item.setData(Qt.ItemDataRole.UserRole, country)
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
                widgets["status_label"].setText(
                    tr("repeatermap.de: {status}").format(status=_format_cache_status(status))
                )

        elevation_status = cache_admin.elevation_cache_status(cpgen_config.copernicus_dem_config())
        size_mb = elevation_status["total_bytes"] / 1_000_000
        self._elevation_status_label.setText(
            tr("{count} Kachel(n) gecacht ({size:.1f} MB)").format(count=elevation_status["tile_count"], size=size_mb)
            + (
                tr(", {count} bekanntermaßen ohne Daten").format(count=elevation_status["missing_count"])
                if elevation_status["missing_count"] else ""
            )
        )
        radiohorizon_status = cache_admin.radiohorizon_cache_status(cpgen_config.cache_dir)
        path_status = radiohorizon_status["path_loss"]
        membership_status = radiohorizon_status["membership"]
        plans_status = radiohorizon_status["plans"]
        self._radiohorizon_cache_status_label.setText(
            tr("Dämpfungswerte: {path_count} Datei(en), {path_mb:.1f} MB; Zugehörigkeiten: "
               "{membership_count} Datei(en), {membership_mb:.1f} MB; Kandidatenplanung: "
               "{plans_count} Datei(en), {plans_mb:.1f} MB").format(
                plans_count=plans_status["file_count"], plans_mb=plans_status["total_bytes"] / 1_000_000,
                path_count=path_status["file_count"], path_mb=path_status["total_bytes"] / 1_000_000,
                membership_count=membership_status["file_count"],
                membership_mb=membership_status["total_bytes"] / 1_000_000,
            )
        )
        self._refresh_radiohorizon_background_status()
        entries = cache_admin.last_heard_cache_entries(brandmeister_config)
        selected_day = self._last_heard_day_combo.currentData()
        selected_repeater = self._last_heard_repeater_combo.currentData()
        self._last_heard_day_combo.clear()
        for day in entries["days"]:
            self._last_heard_day_combo.addItem(day, day)
        self._last_heard_repeater_combo.clear()
        for repeater_id, callsign in entries["repeaters"]:
            label = f"{callsign} ({repeater_id})" if callsign else str(repeater_id)
            self._last_heard_repeater_combo.addItem(label, repeater_id)
        day_index = self._last_heard_day_combo.findData(selected_day)
        repeater_index = self._last_heard_repeater_combo.findData(selected_repeater)
        if day_index >= 0:
            self._last_heard_day_combo.setCurrentIndex(day_index)
        if repeater_index >= 0:
            self._last_heard_repeater_combo.setCurrentIndex(repeater_index)

    def _selected_countries(self, source: str, selection_only: bool) -> list[str] | None:
        """None means "the whole source" (cache_admin.py's own convention) - only reachable
        for selection_only=False, since the "Alle ..." buttons operate that way."""
        if not selection_only:
            return None
        country_list = self._rows[source]["country_list"]
        return [item.data(Qt.ItemDataRole.UserRole) for item in country_list.selectedItems()]

    def _invalidate(self, source: str, selection_only: bool) -> None:
        import cache_admin
        import config as config_module

        countries = self._selected_countries(source, selection_only)
        if selection_only and not countries:
            QMessageBox.information(
                self, tr("Keine Auswahl"), tr("Bitte zuerst mindestens ein Land in der Liste auswählen.")
            )
            return
        cpgen_config = config_module.CpgenConfig.load()
        try:
            deleted = cache_admin.invalidate(
                source, countries,
                cpgen_config.brandmeister_config(), cpgen_config.repeaterbook_config(),
                cpgen_config.repeatermap_config(),
            )
        except cache_admin.CacheAdminError as exc:
            QMessageBox.warning(self, tr("Invalidieren nicht möglich"), str(exc))
            return
        self._refresh_status()
        QMessageBox.information(
            self, tr("Invalidiert"), tr("{count} Cache-Datei(en) gelöscht.").format(count=deleted)
        )

    def _refresh(self, source: str, selection_only: bool) -> None:
        import cache_admin
        import config as config_module

        countries = self._selected_countries(source, selection_only)
        if selection_only and not countries:
            QMessageBox.information(
                self, tr("Keine Auswahl"), tr("Bitte zuerst mindestens ein Land in der Liste auswählen.")
            )
            return
        if countries:
            cpgen_config = config_module.CpgenConfig.load()
            unused = sorted(set(countries) - cache_admin.expected_countries(cpgen_config))
            if unused:
                answer = QMessageBox.question(
                    self, tr("Nicht in der Konfiguration verwendet"),
                    tr(
                        "Folgende(s) Land/Länder wird/werden aktuell in keiner Zonen-/"
                        "Codeplug-Konfiguration referenziert: {countries}.\n\n"
                        "Trotzdem aktualisieren?"
                    ).format(countries=", ".join(unused)),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
        self.setEnabled(False)
        self.setWindowTitle(tr("Cache-Management - aktualisiere…"))
        self._worker = CacheRefreshWorker(source, countries, self)
        self._worker.finished_refresh.connect(self._on_refreshed)
        self._worker.failed.connect(self._on_refresh_failed)
        self._worker.start()

    def _on_refreshed(self, countries: list) -> None:
        self.setEnabled(True)
        self.setWindowTitle(tr("Cache-Management"))
        self._refresh_status()
        QMessageBox.information(
            self, tr("Aktualisiert"),
            tr("Aktualisiert: {countries}").format(countries=", ".join(countries)) if countries
            else tr("Nichts zu aktualisieren.")
        )

    def _on_refresh_failed(self, message: str) -> None:
        self.setEnabled(True)
        self.setWindowTitle(tr("Cache-Management"))
        QMessageBox.warning(self, tr("Fehler beim Aktualisieren"), message)


#: Input fields whose value a mouse-wheel tick would change (spin boxes, combo boxes,
#: sliders/dials). RULE (explicitly requested, see AGENTS.md "Hard rules"): the wheel NEVER
#: changes a value in these - a tick over one always scrolls the enclosing scroll area
#: instead (or is swallowed when there is none), so scrolling a page past a field can never
#: change it by accident. QScrollBar is a QAbstractSlider too but is not an input field: it
#: keeps scrolling its own area (see _wheel_hits_input_field()).
_WHEEL_INPUT_FIELD_TYPES = (QAbstractSpinBox, QComboBox, QAbstractSlider)


def _wheel_hits_input_field(hit: QWidget) -> bool:
    """Whether `hit` is (or sits inside, e.g. a QSpinBox's private line edit) a value input
    field a wheel tick would otherwise change - see _WHEEL_INPUT_FIELD_TYPES."""
    w = hit
    while w is not None:
        if isinstance(w, QScrollBar):
            return False
        if isinstance(w, _WHEEL_INPUT_FIELD_TYPES):
            return True
        w = w.parentWidget()
    return False


def _wheel_redirect_target(hit: QWidget) -> QAbstractScrollArea | None:
    """The nearest QAbstractScrollArea enclosing `hit` (whatever QApplication.widgetAt()
    found under the cursor) - what should exclusively receive this tick instead of any input
    field in between (see _WHEEL_INPUT_FIELD_TYPES). Only the INNERMOST scroll area is ever
    wanted - see _NestedScrollFilter's own docstring. A hit on a QScrollBar returns None so
    the bar keeps scrolling its own area."""
    w = hit
    while w is not None:
        if isinstance(w, QScrollBar):
            return None
        if isinstance(w, QAbstractScrollArea):
            return w
        w = w.parentWidget()
    return None


def _is_descendant(widget: QObject, ancestor: QWidget) -> bool:
    """Whether `widget` is `ancestor` itself or sits somewhere inside its widget subtree -
    walks parentWidget() (not just parent()), since `widget` here is a plain QObject event
    receiver (e.g. a QScrollBar or QAbstractButton) that may not itself be a QWidget."""
    w = widget
    while w is not None:
        if w is ancestor:
            return True
        w = w.parentWidget() if isinstance(w, QWidget) else None
    return False


def _widget_alive(widget: QWidget) -> bool:
    try:
        widget.isVisible()
        return True
    except RuntimeError:  # underlying C++ object already destroyed
        return False


class _NestedScrollFilter(QObject):
    """App-wide QEvent.Type.Wheel filter fixing two related, explicitly reported nested-scroll
    annoyances wherever one scrollable widget (QListWidget/QTreeWidget/a nested QScrollArea)
    sits inside another one (e.g. RoamingZonesEditor's checklists/cluster trees, themselves
    inside a per-codeplug zones override's own scroll area, itself inside CodeplugWidget's
    outer QScrollArea):

    Rather than relying on Qt's own default wheelEvent chaining (an ignored event bubbles to
    the parent widget - real, and already relied on by NoWheelComboBox above for the plain
    single-scroll-area case, but not something a synthetic/programmatic redelivery can lean
    on for the deeper "which of several nested scroll areas should this tick belong to"
    decision below), every relevant tick is routed explicitly, by directly resending a
    repositioned copy of the event straight to the intended target's own viewport:

    1. Containment ("dann stehenbleiben und nicht die nächsthöhere Ebene scrollen"): when
       the widget actually under the cursor (QApplication.widgetAt()) sits inside more than
       one QAbstractScrollArea, only the INNERMOST one (`_wheel_redirect_target()`'s own
       ancestor walk stops at the first one it finds) is ever handed the event - never
       whatever enclosing one(s) sit further out. So scrolling a short checklist to its own
       end never silently starts scrolling the whole page underneath it. See
       `_delivering_root` below for how a *further* escalation (the target itself also being
       at ITS limit) is kept from leaking past it.

    2. Stickiness ("wenn man beim Scrollen der übergeordneten Ebene mit der Maus in einen
       untergeordneten Scrollbereich reinfällt, dann trotzdem die übergeordnete Ebene
       weiterscrollen. Erst wenn man die Maus bewegt, die untergeordnete Scrollbar
       aktivieren"): while the OUTER level is being scrolled, its own content moves under a
       STATIONARY cursor and can slide a nested scrollable underneath it - naive per-event
       hit-testing (recomputing the target fresh on every tick) would then silently start
       scrolling that inner widget instead of the outer level the operator is actually still
       turning the wheel over. Tracked simply by comparing each wheel event's own global
       position against the previous one's (`_session_pos`) - wheel events always carry the
       OS's real current cursor position regardless of any widget's mouse-tracking setting,
       so this needs no separate QEvent.MouseMove bookkeeping at all: unchanged position =
       same session, keep routing to the same remembered target (even if a different widget
       geometrically sits there now); a genuinely different position on the very next wheel
       tick = the operator moved the mouse since the last one, re-evaluate from scratch
       (letting a now-deliberately-hovered inner scrollable take over, or the outer one if
       the mouse left the inner one's bounds).

    3. Input fields never change on the wheel (explicitly requested rule, see AGENTS.md):
    a tick over a spin box/combo box/slider (`_WHEEL_INPUT_FIELD_TYPES`) is redirected to the
    enclosing scroll area like any other inert widget, or swallowed when there is none - the
    wheel never changes a value. A hit on a scroll bar is left alone (it scrolls its own
    area). The filter bails out entirely while any popup (an open QComboBox dropdown, a
    QMenu, ...) is active, since those are separate top-level windows Qt already handles
    correctly on its own."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self._session_target: QAbstractScrollArea | None = None
        self._session_pos: QPoint | None = None
        # Re-entrancy guard: sendEvent() below is a synchronous, nested call - if `target`
        # itself ends up ignoring the very event we just handed it (already at ITS OWN limit
        # too), Qt's automatic ignore-bubbles-to-parent mechanism fires again for that
        # continuation, re-entering this same filter before our own sendEvent() call has even
        # returned. Anything delivered WITHIN `target`'s own widget subtree while this is set
        # is let through untouched (`return False`) - that covers Qt's OWN legitimate internal
        # wheel handling, which (for a real QAbstractScrollArea) forwards the viewport's wheel
        # event on to its own vertical/horizontal QScrollBar child via exactly this same
        # nested-sendEvent mechanism, not something to block. Only a delivery OUTSIDE that
        # subtree - i.e. to `target`'s own parent chain - can only be Qt's ignore-bubble
        # escalating past `target` altogether, which gets blocked (`return True`): that's the
        # containment behavior itself, stopping the bubble dead at `target` instead of letting
        # Qt carry it any further outward.
        self._delivering_root: QAbstractScrollArea | None = None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        # isinstance (not event.type() != QEvent.Type.Wheel) so this also narrows event to
        # QWheelEvent for _route_wheel() below - equivalent at runtime, since Qt always
        # delivers a real QWheelEvent instance when the type is Wheel.
        if not isinstance(event, QWheelEvent):
            return False
        return self._route_wheel(obj, event)

    def _route_wheel(self, obj: QObject, event: QWheelEvent) -> bool:
        if self._delivering_root is not None:
            return not _is_descendant(obj, self._delivering_root)
        if QApplication.activePopupWidget() is not None:
            return False

        pos = event.globalPosition().toPoint()
        if (
            self._session_target is not None
            and pos == self._session_pos
            and _widget_alive(self._session_target)
        ):
            target = self._session_target
        else:
            hit = QApplication.widgetAt(pos)
            if hit is None and isinstance(obj, QWidget):
                hit = obj  # e.g. a synthetic event; classify by the receiver instead
            target = _wheel_redirect_target(hit) if hit is not None else None
            if target is None:
                # Nothing under the cursor, a scroll bar, or no scroll area anywhere in its
                # ancestry - any prior session dropped. A wheel tick over an input field with
                # no scroll area around it is swallowed: the wheel never changes a value.
                self._session_target = None
                self._session_pos = None
                return hit is not None and _wheel_hits_input_field(hit)
            self._session_target = target
            self._session_pos = pos

        viewport = target.viewport()
        mapped = QWheelEvent(
            QPointF(viewport.mapFromGlobal(pos)), QPointF(pos), event.pixelDelta(), event.angleDelta(),
            event.buttons(), event.modifiers(), event.phase(), event.inverted(),
        )
        self._delivering_root = target
        try:
            QApplication.sendEvent(viewport, mapped)
        finally:
            self._delivering_root = None
        return True


class _TabBarWheelBlocker(QObject):
    """Swallows wheel events aimed at a QTabBar - Qt's default QTabBar.wheelEvent() changes
    the current tab, too easy to trigger by accident while scrolling nearby content close to
    a tab strip. See _disable_tab_wheel_scroll()."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        return event.type() == QEvent.Type.Wheel


def _disable_tab_wheel_scroll(tabs: QTabWidget) -> None:
    """Installs a _TabBarWheelBlocker on tabs' own tab bar - parented to tabs, so its
    lifetime is tied to it without needing a separate reference kept on self."""
    tabs.tabBar().installEventFilter(_TabBarWheelBlocker(tabs))


class _TabLabelStyle(QProxyStyle):
    """Renders specific QTabBar tab labels bold/italic by exact text match - plain
    QTabBar/QTabWidget has no per-tab font API at all (QSS only reaches :first/:last by
    position, not an arbitrary tab), so this overrides CE_TabBarTabLabel's own paint step
    instead: the base style already draws the label using whatever font is set on the
    painter at that point, so temporarily swapping it in only for a matching tab's own draw
    call is enough - no need to reimplement the drawing itself. Used for MainWindow's own
    top-level tab bar (see __init__): "Codeplugs" bold, "Kanäle (Quellenvergleich)"
    italic."""

    def __init__(
        self, bold_labels: AbstractSet[str] = frozenset(), italic_labels: AbstractSet[str] = frozenset(),
        *args, **kwargs,
    ):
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
        if element == QStyle.ControlElement.CE_TabBarTabLabel and (text in self._bold_labels or text in self._italic_labels):
            painter.save()
            painter.setFont(self._styled_font(painter.font(), text))
            super().drawControl(element, option, painter, widget)
            painter.restore()
            return
        super().drawControl(element, option, painter, widget)

    def sizeFromContents(self, contents_type, option, size, widget=None):
        # PySide6 types this override's own `widget` param as non-Optional QWidget, unlike
        # drawControl()'s otherwise-identical `widget=None` (both wrap the same underlying
        # Qt C++ API, which genuinely accepts a null widget pointer for either) - a verified
        # stub inconsistency between the two overloads, not a real type error here.
        result = super().sizeFromContents(contents_type, option, size, widget)  # pyright: ignore[reportArgumentType]
        text = getattr(option, "text", "")
        if contents_type == QStyle.ContentsType.CT_TabBarTab and (text in self._bold_labels or text in self._italic_labels):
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


class CodeplugStatusBar(QWidget):
    """Capacity-metrics table: one row per codeplug (stacked vertically, never side-by-side -
    unlike an earlier single-wrapping-QLabel design), one column per metric (Codeplug/
    Kanäle/Zonen/Kanäle je Zone/Kontakte-TGs - see _COLUMNS). A too-narrow window scrolls
    the table horizontally (QTableWidget's native behavior) rather than wrapping.

    Lives at the top of CodeplugViewerDialog (shown right after a real "Codeplugs
    generieren" run, or any time via "📄 Codeplugs anzeigen"), not MainWindow - stats used
    to live-recompute in the background on every config change while still editing (a full
    BrandMeister/RepeaterBook/repeatermap.de/geocoding fetch, same cost as a real generation
    run), which was expensive enough to be disruptive; showing them once, from what a real
    run actually generated, is both cheaper and more meaningful. Clicking anywhere in a row
    fires `clicked` with that codeplug's name (CodeplugViewerDialog switches to its own tab
    for it)."""

    clicked = Signal(str)  # codeplug name

    # The last five are AnyTone-only - blank for an OpenGD77 codeplug (no roaming or
    # scan-list concept at all there), same "just don't show a used/max bar" treatment
    # update_stats()/_refresh() already give Kontakte/TGs when max_contacts is None. The
    # roaming trio mirrors Kanäle/Zonen/Max. Kanäle in einer Zone exactly (count/count/
    # worst-case-per-group), just for roaming instead of regular zones; the scan-list pair
    # is the same idea one level simpler (no per-zone breakdown, since a scan list has no
    # further internal grouping to report on).
    _COLUMNS = (
        "Codeplug", "Kanäle", "Zonen", "Max. Kanäle in einer Zone", "Kontakte/TGs",
        "Roaming-Kanäle", "Roaming-Zonen", "Max. Roaming-Kanäle je Zone",
        "Scanlisten", "Max. Kanäle je Scanliste",
    )

    # <=70% used: green. <=100%: amber. Only above 100% (genuinely over the device's own
    # limit, not just at it): red.
    _COLOR_OK = "#1a7f37"
    _COLOR_WARNING = "#b7791f"
    _COLOR_CRITICAL = "#c0392b"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stats: dict[str, dict[str, Any]] = {}
        self._names: list[str] = []

        self.table = QTableWidget(0, len(self._COLUMNS))
        self.table.setHorizontalHeaderLabels([tr(column) for column in self._COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setFont(QFont("Consolas", self.table.font().pointSize()))
        self.table.cellClicked.connect(lambda row, _col: self._on_row_clicked(row))
        self.table.setCursor(Qt.CursorShape.PointingHandCursor)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for col in range(1, len(self._COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        self._refresh()

    def set_names(self, names: list[str]) -> None:
        """The full row list, in order - CodeplugViewerDialog calls this once with every
        successfully-generated codeplug's own name. Stats for a name no longer present are
        simply never shown again (kept in `_stats` rather than pruned - harmless)."""
        self._names = list(names)
        self._refresh()

    def update_stats(self, name: str, stats: dict[str, Any]) -> None:
        self._stats[name] = stats
        self._refresh()

    def _on_row_clicked(self, row: int) -> None:
        if 0 <= row < len(self._names):
            self.clicked.emit(self._names[row])

    def _refresh(self) -> None:
        self.table.setRowCount(len(self._names))
        row_height = self.table.fontMetrics().height() + 10
        rows_stats = [self._stats.get(name) for name in self._names]

        # The same "used/maximum" text width for every row within one column, so the bar -
        # and the percent after it - start at the same horizontal position in every row
        # instead of drifting with each row's own digit count (e.g. "175/250" vs
        # "3999/4000") - see _metric_item()'s own used_max_width param.
        def column_width(used_key: str, max_key: str) -> int:
            widths = [
                len(self._used_max_text(stats[used_key], stats[max_key]))
                for stats in rows_stats if stats is not None
            ]
            return max(widths, default=0)

        width_channels = column_width("channels", "max_channels")
        width_zones = column_width("zones", "max_zones")
        width_zone_channel = column_width("zone_channel_max", "max_channels_per_zone")
        width_contacts = max(
            (
                len(self._used_max_text(stats["contacts"], stats["max_contacts"]))
                for stats in rows_stats if stats is not None and stats.get("max_contacts") is not None
            ),
            default=0,
        )
        width_roaming_channels = max(
            (
                len(self._used_max_text(stats["roaming_channels"], stats["max_roaming_channels"]))
                for stats in rows_stats if stats is not None and stats.get("max_roaming_channels") is not None
            ),
            default=0,
        )
        width_roaming_zones = max(
            (
                len(self._used_max_text(stats["roaming_zones"], stats["max_roaming_zones"]))
                for stats in rows_stats if stats is not None and stats.get("max_roaming_zones") is not None
            ),
            default=0,
        )
        width_roaming_zone_channel = max(
            (
                len(self._used_max_text(stats["roaming_zone_channel_max"], stats["max_roaming_channels_per_zone"]))
                for stats in rows_stats
                if stats is not None and stats.get("max_roaming_channels_per_zone") is not None
            ),
            default=0,
        )
        width_scan_lists = max(
            (
                len(self._used_max_text(stats["scan_lists"], stats["max_scan_lists"]))
                for stats in rows_stats if stats is not None and stats.get("max_scan_lists") is not None
            ),
            default=0,
        )
        width_scan_list_channel = max(
            (
                len(self._used_max_text(stats["scan_list_channel_max"], stats["max_scan_list_channels"]))
                for stats in rows_stats if stats is not None and stats.get("max_scan_list_channels") is not None
            ),
            default=0,
        )

        for row, (name, stats) in enumerate(zip(self._names, rows_stats)):
            self.table.setRowHeight(row, row_height)
            name_item = QTableWidgetItem(name)
            self.table.setItem(row, 0, name_item)
            if stats is None:
                item = QTableWidgetItem(tr("Keine gespeicherten Statistiken (bitte neu generieren)"))
                font = item.font()
                font.setItalic(True)
                item.setFont(font)
                self.table.setSpan(row, 1, 1, len(self._COLUMNS) - 1)
                self.table.setItem(row, 1, item)
                continue
            self.table.setSpan(row, 1, 1, 1)
            self.table.setItem(
                row, 1, self._metric_item(stats["channels"], stats["max_channels"], used_max_width=width_channels)
            )
            self.table.setItem(
                row, 2, self._metric_item(stats["zones"], stats["max_zones"], used_max_width=width_zones)
            )
            zone_name = stats.get("zone_channel_max_name") or ""
            zone_item = self._metric_item(
                stats["zone_channel_max"], stats["max_channels_per_zone"], used_max_width=width_zone_channel,
                suffix=f" ({zone_name})" if zone_name else "",
            )
            zone_item.setToolTip(
                tr("Größte Zone: {name} mit {max} Kanälen. Kleinste: {min}. Ø {avg:.1f}.").format(
                    name=zone_name or "-", max=stats["zone_channel_max"],
                    min=stats["zone_channel_min"], avg=stats["zone_channel_avg"],
                )
            )
            self.table.setItem(row, 3, zone_item)
            if stats.get("max_contacts") is not None:
                self.table.setItem(
                    row, 4,
                    self._metric_item(stats["contacts"], stats["max_contacts"], used_max_width=width_contacts),
                )
            else:
                self.table.setItem(row, 4, QTableWidgetItem(str(stats["contacts"])))

            # Roaming/Scanlisten columns: blank for a manufacturer with no such concept at
            # all (OpenGD77 - max_roaming_channels/max_scan_list_channels are None there,
            # via _codeplug_stats()'s own getattr() defaults), same "nothing to show, not a
            # zero" treatment as Kontakte/TGs above.
            if stats.get("max_roaming_channels") is not None:
                self.table.setItem(
                    row, 5,
                    self._metric_item(
                        stats["roaming_channels"], stats["max_roaming_channels"],
                        used_max_width=width_roaming_channels,
                    ),
                )
            else:
                self.table.setItem(row, 5, QTableWidgetItem("-"))

            if stats.get("max_roaming_zones") is not None:
                self.table.setItem(
                    row, 6,
                    self._metric_item(
                        stats["roaming_zones"], stats["max_roaming_zones"], used_max_width=width_roaming_zones,
                    ),
                )
            elif stats.get("max_roaming_channels_per_zone") is not None:
                # Hytera: a real Roam List count exists (see _build_view_snapshot()'s own
                # Hytera-specific roaming_zones computation), but there's no known hard cap on
                # how many Roam Lists CPS itself allows - plain count instead of "-", same
                # "nothing to show a bar against, but still something real" treatment
                # Kontakte/TGs already gives max_contacts=None.
                self.table.setItem(row, 6, QTableWidgetItem(str(stats["roaming_zones"])))
            else:
                self.table.setItem(row, 6, QTableWidgetItem("-"))

            if stats.get("max_roaming_channels_per_zone") is not None:
                roaming_zone_name = stats.get("roaming_zone_channel_max_name") or ""
                roaming_zone_item = self._metric_item(
                    stats["roaming_zone_channel_max"], stats["max_roaming_channels_per_zone"],
                    used_max_width=width_roaming_zone_channel, suffix=f" ({roaming_zone_name})" if roaming_zone_name else "",
                )
                roaming_zone_item.setToolTip(
                    tr("Größte Roaming-Zone: {name} mit {count} Mitgliedern.").format(
                        name=roaming_zone_name or "-", count=stats["roaming_zone_channel_max"],
                    )
                )
                self.table.setItem(row, 7, roaming_zone_item)
            else:
                self.table.setItem(row, 7, QTableWidgetItem("-"))

            if stats.get("max_scan_lists") is not None:
                self.table.setItem(
                    row, 8,
                    self._metric_item(stats["scan_lists"], stats["max_scan_lists"], used_max_width=width_scan_lists),
                )
            else:
                self.table.setItem(row, 8, QTableWidgetItem("-"))

            if stats.get("max_scan_list_channels") is not None:
                scan_list_item = self._metric_item(
                    stats["scan_list_channel_max"], stats["max_scan_list_channels"],
                    used_max_width=width_scan_list_channel,
                )
                scan_list_item.setToolTip(
                    tr(
                        "Größte automatisch erkannte Scanliste - vorläufige Schätzung vor der "
                        "Länder-Aufteilung, siehe cpgen._check_device_limits() für die "
                        "endgültige Prüfung beim echten Erzeugen."
                    )
                )
                self.table.setItem(row, 9, scan_list_item)
            else:
                self.table.setItem(row, 9, QTableWidgetItem("-"))
        # No height cap here - the table's native vertical scrollbar (QAbstractScrollArea's
        # default "as needed" policy, untouched) appears on its own whenever the host gives
        # it too little room for every row, and stays hidden otherwise - exactly "scrollbar
        # only once not everything fits" without any extra code here. natural_height()/
        # row_height() below let a host size itself to fit every row exactly (see
        # CodeplugViewerDialog, which caps its own height at natural_height()).
        self.table.setMinimumHeight(self.table.horizontalHeader().height() + row_height)

    def row_height(self) -> int:
        return self.table.fontMetrics().height() + 10

    def natural_height(self) -> int:
        """The table's own height if every current row were shown with no scrollbar at
        all."""
        row_count = max(len(self._names), 1)
        return self.table.horizontalHeader().height() + row_count * self.row_height() + 6

    @staticmethod
    def _used_max_text(used: int | float, maximum: int) -> str:
        used_text = f"{used:g}" if isinstance(used, float) else str(used)
        return f"{used_text}/{maximum}"

    @classmethod
    def _metric_item(
        cls, used: int | float, maximum: int, used_max_width: int = 0, suffix: str = ""
    ) -> QTableWidgetItem:
        fraction = (used / maximum) if maximum else 0.0
        percent = round(fraction * 100)
        if fraction > 1.0:
            color = cls._COLOR_CRITICAL
        elif fraction > 0.70:
            color = cls._COLOR_WARNING
        else:
            color = cls._COLOR_OK
        # ljust()/the fixed-width "{:>3}%" both keep the bar - and the percent after it -
        # starting at the same column position across every row (see _refresh()'s own
        # column_width()), rather than drifting with each row's own digit count.
        used_max_text = cls._used_max_text(used, maximum).ljust(used_max_width)
        item = QTableWidgetItem(f"{used_max_text} {cls._text_bar(fraction)} {percent:>3}%{suffix}")
        item.setForeground(QColor(color))
        return item

    @staticmethod
    def _text_bar(fraction: float, width: int = 10) -> str:
        filled = max(0, min(width, round(fraction * width)))
        return "█" * filled + "░" * (width - filled)


# --------------------------------------------------------------------------------------
# Default ("Standardkonfiguration") for a brand-new config
# --------------------------------------------------------------------------------------

# Capital city for every repeaters.COUNTRY_INFO entry - used only to seed a freshly
# created config's one starter geo_zones entry (see build_default_cpgen_config()), not a
# general-purpose place-name lookup for anything else in this file.
_COUNTRY_CAPITALS: dict[str, str] = {
    "Germany": "Berlin",
    "Austria": "Vienna",
    "Switzerland": "Bern",
    "Liechtenstein": "Vaduz",
    "France": "Paris",
    "Italy": "Rome",
    "Spain": "Madrid",
    "Portugal": "Lisbon",
    "Netherlands": "Amsterdam",
    "Belgium": "Brussels",
    "Luxembourg": "Luxembourg",
    "United Kingdom": "London",
    "Ireland": "Dublin",
    "Denmark": "Copenhagen",
    "Norway": "Oslo",
    "Sweden": "Stockholm",
    "Finland": "Helsinki",
    "Iceland": "Reykjavik",
    "Poland": "Warsaw",
    "Czech Republic": "Prague",
    "Slovakia": "Bratislava",
    "Hungary": "Budapest",
    "Slovenia": "Ljubljana",
    "Croatia": "Zagreb",
    "Serbia": "Belgrade",
    "Bosnia and Herzegovina": "Sarajevo",
    "Montenegro": "Podgorica",
    "North Macedonia": "Skopje",
    "Albania": "Tirana",
    "Greece": "Athens",
    "Bulgaria": "Sofia",
    "Romania": "Bucharest",
    "Moldova": "Chisinau",
    "Ukraine": "Kyiv",
    "Belarus": "Minsk",
    "Russia": "Moscow",
    "Estonia": "Tallinn",
    "Latvia": "Riga",
    "Lithuania": "Vilnius",
    "Turkey": "Ankara",
    "Cyprus": "Nicosia",
    "Malta": "Valletta",
    "Andorra": "Andorra la Vella",
    "Monaco": "Monaco",
    "San Marino": "San Marino",
    "Vatican": "Vatican City",
    "United States": "Washington",
    "Canada": "Ottawa",
    "Mexico": "Mexico City",
    "Australia": "Canberra",
    "New Zealand": "Wellington",
    "Japan": "Tokyo",
    "South Korea": "Seoul",
    "China": "Beijing",
    "India": "New Delhi",
    "Brazil": "Brasilia",
    "Argentina": "Buenos Aires",
    "South Africa": "Pretoria",
}


def _detect_os_country() -> str:
    """Best-effort guess at the country the operating system itself is configured for -
    used to seed a freshly created config's own "zones: countries:" with something more
    useful than an empty list (see build_default_cpgen_config()). Windows: the user's own
    "Region" setting (Control Panel/Settings "geografischer Standort") via
    GetUserDefaultGeoName - a real country, unlike the DISPLAY LANGUAGE, which can easily
    differ (e.g. an English-language Windows install still set to Germany as its region).
    Falls back to the current locale's own country subtag (the best available on non-
    Windows, or if the Windows API call itself fails or isn't present - it needs Windows 10
    1709+) and finally to "Germany" - this project's own UI/documentation language and the
    amateur-radio country with by far the most existing coverage in repeaters.COUNTRY_INFO
    - if neither resolves to a country this project actually knows about."""
    iso_code: str | None = None
    if platform.system() == "Windows":
        try:
            import ctypes

            buffer = ctypes.create_unicode_buffer(6)
            if ctypes.windll.kernel32.GetUserDefaultGeoName(buffer, len(buffer)) > 0 and buffer.value:
                iso_code = buffer.value.strip()
        except Exception:  # noqa: BLE001 - best-effort only, must never block startup
            iso_code = None
    if not iso_code:
        try:
            import locale

            tag = locale.getlocale()[0] or locale.getdefaultlocale()[0]
        except Exception:  # noqa: BLE001
            tag = None
        if tag and "_" in tag:
            iso_code = tag.split("_", 1)[1].split(".", 1)[0]
    if iso_code:
        resolved = repeaters.normalize_country(iso_code)
        if resolved in repeaters.COUNTRY_INFO:
            return resolved
    return "Germany"


def build_default_cpgen_config(callsign: str) -> dict[str, Any]:
    """cpgen's own opinionated starter configuration for a brand-new user - a single-
    country setup with a reasonable, working out-of-the-box selection (every license-free
    listen-only zone and scan list on, one starter geo-zone around the detected country's
    own capital, no alphabetical country/prefix zones so the first generated codeplug stays
    small and geographically relevant) rather than an empty form nobody could generate
    anything useful from. Used by MainWindow._create_default_config() (see its own
    docstring) both for a missing USER_CONFIG_PATH at startup and for the "Datei" menu's
    "Neue Konfiguration…" action - never written to disk on its own, only ever populated
    into the form for the user to review/adjust before an explicit Save."""
    country = _detect_os_country()
    capital = _COUNTRY_CAPITALS.get(country, country)
    return {
        "callsign": callsign,
        "zones": {
            "countries": [country],
            "generate_country_zones": False,
            "restrict_country_zones_to_other_zones": False,
            "min_channels_to_split": 50,
            "marine": True,
            "marine_scan_list": True,
            "pmr": True,
            "pmr_scan_list": True,
            "freenet": True,
            "freenet_scan_list": True,
            "lpd": True,
            "lpd_scan_list": True,
            "license_free_scan_list": True,
            "geo_zones": [
                {"name": capital, "mode": "area", "radius_km": 50, "points": [f"{capital}, {country}"]},
            ],
        },
        "talkgroups": [91, 92],
        "default_talkgroup": 8,
        "generic": {"aprs_digipeater_path": "WIDE1-1WIDE2-1"},
        "codeplugs": [
            {
                "callsign": callsign,
                "device_id": "1",
                "manufacturer": "Anytone",
                "model": "AT-D890UV",
                # Primary table, code "[" = "Human/Person (SSID-7)" in APRS_PRIMARY_SYMBOLS -
                # matches the aprs_ssid below, the conventional SSID for a handheld/HT station.
                "aprs_ssid": "7",
                "aprs_symbol_table": "/",
                "aprs_symbol_code": "[",
            },
        ],
    }


# --------------------------------------------------------------------------------------
# New Codeplug Wizard
# --------------------------------------------------------------------------------------

# Suggested contact-form message for repeatermap.de's manual API-token request (see
# _WizardTokensPage._copy_request_text()) - repeatermap.de has no self-service signup or
# confirmed mailto:/URL-prefill support (a real HTML contact form, verified live), so this
# is offered for the user to copy into that form themselves rather than attempting to
# pre-fill it.
_REPEATERMAP_REQUEST_TEXT = "Bitte um API-Key für cpgen-radio Codeplug-Generator."


class _WizardTokensPage(QWizardPage):
    """Step 1 (only shown when NEITHER repeaterbook.com NOR repeatermap.de already has a
    stored token - see NewCodeplugWizard.__init__): both fields are mandatory
    (registerField(...*)), so QWizard's own built-in Next-button gating already implements
    "nicht weiter ohne Eingabe" without any custom validation code."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle(tr("API-Zugänge"))
        self.setSubTitle(tr(
            "cpgen lädt Relais-Daten von repeaterbook.com und repeatermap.de - beide "
            "vergeben ihre Zugänge nur manuell, nicht per Selbstregistrierung im Programm. "
            "Bitte zuerst beide besorgen, dann hier eintragen."
        ))

        self.repeaterbook_edit = QLineEdit()
        repeaterbook_link = QLabel(
            f'<a href="https://www.repeaterbook.com/user/api_apps.php">{tr("Token anfordern")}</a>'
        )
        repeaterbook_link.setOpenExternalLinks(True)
        repeaterbook_row = QHBoxLayout()
        repeaterbook_row.addWidget(self.repeaterbook_edit)
        repeaterbook_row.addWidget(repeaterbook_link)

        self.repeatermap_edit = QLineEdit()
        repeatermap_open_btn = QPushButton(tr("🌐 Seite öffnen"))
        repeatermap_open_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://repeatermap.de/Imprint.php"))
        )
        repeatermap_copy_btn = QPushButton(tr("📋 Anfrage-Text kopieren"))
        repeatermap_copy_btn.setToolTip(_REPEATERMAP_REQUEST_TEXT)
        repeatermap_copy_btn.clicked.connect(self._copy_request_text)
        repeatermap_row = QHBoxLayout()
        repeatermap_row.addWidget(self.repeatermap_edit)
        repeatermap_row.addWidget(repeatermap_open_btn)
        repeatermap_row.addWidget(repeatermap_copy_btn)

        form = QFormLayout()
        form.addRow(tr("repeaterbook.com-Token:"), repeaterbook_row)
        form.addRow(tr("repeatermap.de-Token:"), repeatermap_row)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_wrapped_label(tr(
            "repeatermap.de vergibt Zugänge nur auf Anfrage über das Kontaktformular - "
            "\"Seite öffnen\" öffnet es, \"Anfrage-Text kopieren\" legt einen Vorschlag "
            "dafür in die Zwischenablage, zum Einfügen in das Formular."
        )))

        self.registerField("repeaterbook_token*", self.repeaterbook_edit)
        self.registerField("repeatermap_token*", self.repeatermap_edit)

    def _copy_request_text(self) -> None:
        QApplication.clipboard().setText(_REPEATERMAP_REQUEST_TEXT)


def _default_wizard_device_name(existing: set[str]) -> str:
    """"Funkgerät" (tr()'d - "Radio" in English) - the Gerätename field's own prefill for a
    brand-new codeplug, explicitly requested as a friendlier starting point than an empty
    field. Numbered ("Funkgerät-2", "-3", ...) once that bare name is already used by
    another codeplug in the same config, same "-N" suffix convention as
    CodeplugsTab._next_clone_device_id() uses for a cloned tab, so two codeplugs never
    silently end up sharing a name."""
    base = tr("Funkgerät")
    if base not in existing:
        return base
    suffix = 2
    while f"{base}-{suffix}" in existing:
        suffix += 1
    return f"{base}-{suffix}"


class _WizardIdentityPage(QWizardPage):
    """Step 2: the same identity fields CodeplugWidget's own "Codeplug-Einstellungen" tab
    has (callsign/Gerätename/Hersteller/Modell) - device model list reuses
    _models_for_manufacturer(), the same lookup CodeplugWidget._refresh_models() uses, so
    the two never list different models for the same manufacturer."""

    def __init__(self, existing_device_names: set[str], parent=None):
        super().__init__(parent)
        self.setTitle(tr("Codeplug"))
        self.setSubTitle(tr("Grunddaten für den ersten Codeplug - weitere Einstellungen "
                             "verwenden sinnvolle Standardwerte und lassen sich danach "
                             "jederzeit anpassen."))

        self.name_edit = QLineEdit(_default_wizard_device_name(existing_device_names))
        self.callsign_edit = QLineEdit()
        self.manufacturer_combo = QComboBox()
        self.manufacturer_combo.addItems(MANUFACTURERS)
        self.model_combo = QComboBox()
        self.manufacturer_combo.currentTextChanged.connect(self._refresh_models)
        self._refresh_models(self.manufacturer_combo.currentText())

        form = QFormLayout(self)
        form.addRow(tr("Gerätename:"), self.name_edit)
        form.addRow(tr("Rufzeichen:"), self.callsign_edit)
        form.addRow(tr("Hersteller:"), self.manufacturer_combo)
        form.addRow(tr("Modell:"), self.model_combo)

        # manufacturer_combo/model_combo are never actually empty once populated (always a
        # valid current selection) - only the two free-text fields need QWizard's own
        # mandatory-field gate. registerField(...*) alone isn't enough here: its built-in
        # "is this mandatory field filled in" tracking only reacts to a field's OWN
        # textChanged signal firing - a field already non-empty at construction time (like
        # name_edit's own "Funkgerät" prefill, see _default_wizard_device_name()) never
        # fires that signal on its own, so QWizard kept treating this page as incomplete -
        # Next stayed permanently greyed out even with both fields visibly filled in.
        # Confirmed live (Next stuck disabled with Gerätename pre-filled and Rufzeichen
        # typed) and reproduced isolated in a minimal QWizardPage. isComplete() is
        # overridden below to compute freshly from the live widget text instead of relying
        # on that internal "was it ever (re-)typed" tracking.
        self.registerField("device_name*", self.name_edit)
        self.registerField("callsign*", self.callsign_edit)
        self.name_edit.textChanged.connect(self.completeChanged)
        self.callsign_edit.textChanged.connect(self.completeChanged)

    def isComplete(self) -> bool:
        return bool(self.name_edit.text().strip()) and bool(self.callsign_edit.text().strip())

    def _refresh_models(self, manufacturer: str) -> None:
        self.model_combo.clear()
        models = _models_for_manufacturer(manufacturer)
        self.model_combo.addItems(models)
        # "default-model anytone 890" - explicitly requested default, the most common
        # handheld this project targets; every other manufacturer keeps addItems()' own
        # first-entry default.
        if manufacturer == "Anytone" and "AT-D890UV" in models:
            self.model_combo.setCurrentText("AT-D890UV")


# Explicitly hardcoded personal default (this project's own maintainer's home city, not a
# geography-general fallback like build_default_cpgen_config()'s own detected-country
# capital) - the wizard's "Lokal"/"Global" DOK step falls back to this whenever no DOK was
# picked, see _WizardDokPage/NewCodeplugWizard.accept().
_WIZARD_FALLBACK_GEO_ZONE: dict[str, Any] = {
    "name": "Bayreuth", "mode": "area", "radius_km": 10, "points": ["Bayreuth, Germany"],
}


class _WizardDokPage(QWizardPage):
    """Step 3: optional Heimat-DOK pick - a plain searchable combo (not the Leaflet
    DokMapPickerDialog, which needs the optional PySide6-Addons/QtWebEngineWidgets this
    single pick shouldn't hard-depend on). "Kein DOK" is always the first entry and carries
    userData=None, so selected_dok() naturally returns None for it.

    Also asks whether the resulting zone selection (this DOK, or - if none was picked - the
    `_WIZARD_FALLBACK_GEO_ZONE` fallback) should apply "Lokal" (only this one codeplug, via
    its own "zones:" override - CodeplugWidget.zones_override) or "Global" (the shared
    "zones:" block every codeplug inherits from, main_window.zones_tab) - explicitly
    requested, with a live-updated `explanation_label` so the exact effect of the current
    Lokal/Global + DOK/kein-DOK combination is always visible before Finish, never a
    surprise afterward (see #364 in DECISIONS.md)."""

    def __init__(self, main_window: "MainWindow", fresh: bool, parent=None):
        super().__init__(parent)
        self._main_window = main_window
        # See _has_existing_global_zone()'s own docstring for why `fresh` (not a live
        # read of main_window.zones_tab) decides the "already has a global zone" branch on a
        # fresh install.
        self._fresh = fresh
        self.setTitle(tr("Heimat-DOK"))
        self.setSubTitle(tr(
            "Optional: Dein DARC-Ortsverband bekommt dann automatisch eine eigene Zone "
            "mit seiner Rundenfrequenz, falls vorhanden."
        ))

        self.dok_combo = QComboBox()
        self.dok_combo.setEditable(True)
        self.dok_combo.addItem(tr("Kein DOK / nicht in Deutschland"), None)
        for site in sorted(_cached_ov_sites(), key=lambda s: s.dok):
            self.dok_combo.addItem(f"{site.dok} {site.ortsverband}", site.dok)
        completer = QCompleter(
            [self.dok_combo.itemText(i) for i in range(self.dok_combo.count())], self.dok_combo
        )
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.dok_combo.setCompleter(completer)

        # "Global" stays the pre-selected default - this is the only behavior the wizard had
        # before this Lokal/Global choice existed (always adding the DOK to the shared
        # "zones:" block), so an unattended Next-Next-Finish click-through keeps working the
        # same way it always did.
        self.scope_local_radio = QRadioButton(tr("Lokal - nur für dieses Gerät"))
        self.scope_global_radio = QRadioButton(tr("Global - für alle Codeplugs"))
        scope_group = QButtonGroup(self)
        scope_group.addButton(self.scope_local_radio)
        scope_group.addButton(self.scope_global_radio)
        scope_box = QGroupBox(tr("Geltungsbereich"))
        scope_layout = QVBoxLayout(scope_box)
        scope_layout.addWidget(self.scope_local_radio)
        scope_layout.addWidget(self.scope_global_radio)
        # Checked only now, after both buttons are fully grouped/parented - checking it
        # earlier (right after construction, still parentless) was observed live to
        # sometimes leave "Lokal" visually selected instead on Windows' native radio-button
        # painting, despite scope_global_radio.isChecked() being True underneath.
        self.scope_global_radio.setChecked(True)

        self.explanation_label = QLabel()
        self.explanation_label.setWordWrap(True)
        explanation_box = QGroupBox(tr("Was passiert?"))
        explanation_layout = QVBoxLayout(explanation_box)
        explanation_layout.addWidget(self.explanation_label)

        form = QFormLayout()
        form.addRow(tr("Heimat-DOK:"), self.dok_combo)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(scope_box)
        layout.addWidget(explanation_box)

        self.dok_combo.currentTextChanged.connect(self._update_explanation)
        self.scope_local_radio.toggled.connect(self._update_explanation)
        self._update_explanation()

    def selected_dok(self) -> str | None:
        """None unless the field's displayed text still exactly matches the currently
        indexed entry. The combo is editable (free-text search via the completer), and an
        editable QComboBox's currentIndex/currentData only ever change when a dropdown/
        completer entry is actively confirmed - never merely from typing or clearing text -
        so without this check, exploring the search field and then clearing it back to
        "empty" could silently leave the last-confirmed DOK selected underneath."""
        index = self.dok_combo.currentIndex()
        if index < 0 or self.dok_combo.currentText() != self.dok_combo.itemText(index):
            return None
        return self.dok_combo.itemData(index)

    def is_local(self) -> bool:
        return self.scope_local_radio.isChecked()

    def _has_existing_global_zone(self) -> bool:
        """Whether the "Global" branch's own "keine andere Zone global vorhanden" fallback
        condition is already satisfied - true if a global geo-zone, DOK zone, or Distrikt
        zone is already configured, not just a geo-zone: the fallback geo-zone is only meant
        to give a config with genuinely NO zone selection yet something to work with, not to
        pile on next to a DOK/Distrikt selection someone already made. On a fresh install
        (`self._fresh`), reading main_window.zones_tab live would see whatever it happened
        to hold before this wizard ever ran (typically empty) - not the geo_zones entry
        build_default_cpgen_config() unconditionally seeds into the brand-new config
        NewCodeplugWizard.accept() is about to build, which is the zone that actually
        matters for "already has one" - so a fresh install always counts as already having a
        global zone instead."""
        if self._fresh:
            return True
        zones_tab = self._main_window.zones_tab
        return bool(
            zones_tab.geo_zones_editor.values()
            or zones_tab.dok_zones_editor.selected_doks()
            or zones_tab.dok_zones_editor.selected_distrikte()
        )

    def _update_explanation(self, *_args: Any) -> None:
        dok = self.selected_dok()
        dok_label = self.dok_combo.currentText().strip()
        if self.is_local():
            if dok:
                text = tr(
                    "Lokal: Dieser Codeplug bekommt eine eigene Zonen-Einstellung, die "
                    "ausschließlich die Ortsverband-Zone „{dok}“ aktiviert - alle "
                    "anderen Zonen bleiben für dieses Gerät aus, die globalen "
                    "Zonen-Einstellungen bleiben unverändert. „Funkabdeckung außerhalb "
                    "der Zonengrenzen“ wird für dieses Gerät aktiviert."
                ).format(dok=dok_label)
            else:
                text = tr(
                    "Lokal: Dieser Codeplug bekommt eine eigene Geo-Zone „Bayreuth, "
                    "Germany“ (10 km) als einzige Zone - die globalen "
                    "Zonen-Einstellungen bleiben unverändert. „Funkabdeckung außerhalb "
                    "der Zonengrenzen“ wird für dieses Gerät aktiviert."
                )
        else:
            if dok:
                text = tr(
                    "Global: Die Ortsverband-Zone „{dok}“ wird zu den globalen "
                    "Zonen hinzugefügt und gilt damit für alle Codeplugs. "
                    "„Funkabdeckung außerhalb der Zonengrenzen“ wird global "
                    "aktiviert."
                ).format(dok=dok_label)
            elif not self._has_existing_global_zone():
                text = tr(
                    "Global: Es sind noch keine globalen Zonen konfiguriert - stattdessen "
                    "wird eine globale Geo-Zone „Bayreuth, Germany“ (10 km) "
                    "angelegt, die für alle Codeplugs gilt. „Funkabdeckung außerhalb "
                    "der Zonengrenzen“ wird global aktiviert."
                )
            else:
                text = tr(
                    "Global: Es sind bereits globale Zonen konfiguriert - es wird keine "
                    "weitere Zone angelegt. „Funkabdeckung außerhalb der "
                    "Zonengrenzen“ wird global aktiviert."
                )
        self.explanation_label.setText(text)


def _wizard_local_zones_override(dok: str | None) -> dict[str, Any]:
    """The per-codeplug "zones:" override NewCodeplugWizard.accept() writes for the
    wizard's "Lokal" scope choice - only ever this DOK (or, with none picked, only the
    `_WIZARD_FALLBACK_GEO_ZONE` geo-zone) plus both coverage flags forced on, nothing else -
    "genau dieses DOK lokal auswählen und sonst nix", explicitly requested. Every other
    ZonesEditor field (countries, marine/pmr/freenet/lpd, ...) is left out here, which
    ZonesEditor.set_values() then applies as its own empty/off default - exactly this
    "nothing else" behavior - once CodeplugWidget.zones_override picks this dict up."""
    zones: dict[str, Any] = {"coverage_for_geo_zones": True, "coverage_for_dok_zones": True}
    if dok:
        zones["dok_zones"] = [dok]
    else:
        zones["geo_zones"] = [dict(_WIZARD_FALLBACK_GEO_ZONE)]
    return zones


class NewCodeplugWizard(QWizard):
    """Guided first-codeplug setup - auto-started when there's genuinely no config yet
    (MainWindow.__init__, replacing the old plain-callsign QInputDialog), or reachable any
    time via the Tools menu/toolbar. Explicitly requested: "New Codeplug Wizard... Fragt ab:
    0/1. API-Key (falls fehlend), 2. Name/Rufzeichen/Hersteller/Gerät, 3. Heimat-DOK - dann
    Codeplug mit diesen Einstellungen und ansonsten Default anlegen, bauen, anzeigen."

    Two Finish modes, decided once here (not per-page): `_fresh` (main_window's own
    "codeplugs:" list is empty when the wizard opens) rebuilds a WHOLE starter config via
    build_default_cpgen_config(), same as the flow it replaces; otherwise the wizard only
    ever ADDS one new codeplug entry to whatever's already loaded. Step 3 (_WizardDokPage)
    additionally decides "Lokal" (only this new codeplug's own "zones:" override - just the
    picked DOK, or `_WIZARD_FALLBACK_GEO_ZONE` if none, and nothing else) vs "Global" (the
    shared "zones:" every codeplug inherits - adds the picked DOK, or the same fallback
    geo-zone only if no global zone exists yet); either way "Funkabdeckung außerhalb der
    Zonengrenzen" is forced on at the matching scope - see accept() and DECISIONS.md #364."""

    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.setWindowTitle(tr("Neuer Codeplug"))
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        # Explicitly requested: an actual "Zurück" button in the button row, not just the
        # small header arrow the Windows 11/Vista wizard styles show for back navigation on
        # their own (easy to miss/not recognize as a working back button).
        self.setButtonLayout([
            QWizard.WizardButton.BackButton,
            QWizard.WizardButton.Stretch,
            QWizard.WizardButton.NextButton,
            QWizard.WizardButton.FinishButton,
            QWizard.WizardButton.CancelButton,
        ])
        # QWizard doesn't grow the dialog back when a later page (_WizardDokPage, with its
        # "Geltungsbereich"/"Was passiert?" boxes) needs more height than the first page it
        # sized itself from - confirmed live, the explanation text got clipped at the
        # window's own bottom edge. A fixed minimum tall enough for that page's longest
        # possible explanation text avoids depending on QWizard's own page-to-page resizing.
        self.setMinimumSize(560, 560)
        self._main_window = main_window
        self._fresh = main_window.codeplugs_tab.tabs.count() == 0

        # "wenn kein API-Key für repeatermap UND repeaterbook vorhanden" - both missing, not
        # just one; a config with at least one of the two already has SOME repeater data
        # access and doesn't need this step forced on it again.
        stored = main_window.general_tab._stored_secrets
        self._tokens_page: _WizardTokensPage | None = None
        if not stored.get("repeaterbook") and not stored.get("repeatermap"):
            self._tokens_page = _WizardTokensPage()
            self.addPage(self._tokens_page)

        existing_device_names = main_window.codeplugs_tab.device_ids()
        self._identity_page = _WizardIdentityPage(existing_device_names)
        self.addPage(self._identity_page)
        self._dok_page = _WizardDokPage(main_window, self._fresh)
        self.addPage(self._dok_page)

    def accept(self) -> None:
        main_window = self._main_window
        device_name = self.field("device_name")
        callsign = self.field("callsign")
        manufacturer = self._identity_page.manufacturer_combo.currentText()
        model = self._identity_page.model_combo.currentText()
        dok = self._dok_page.selected_dok()
        local = self._dok_page.is_local()

        if self._fresh:
            data = build_default_cpgen_config(callsign)
            entry = data["codeplugs"][0]
            entry["device_id"] = device_name
            entry["manufacturer"] = manufacturer
            entry["model"] = model
            if local:
                entry["zones"] = _wizard_local_zones_override(dok)
            else:
                zones = data.setdefault("zones", {})
                zones["coverage_for_geo_zones"] = True
                zones["coverage_for_dok_zones"] = True
                if dok:
                    zones["dok_zones"] = [dok]
                elif not (zones.get("geo_zones") or zones.get("dok_zones") or zones.get("dok_distrikt_zones")):
                    # Never actually reached today - build_default_cpgen_config() always
                    # seeds its own capital geo-zone above - but kept for symmetry with the
                    # "existing config" branch below and in case that default ever changes.
                    zones["geo_zones"] = [dict(_WIZARD_FALLBACK_GEO_ZONE)]
            main_window._populate(data)
        else:
            new_entry: dict[str, Any] = {
                "callsign": callsign, "device_id": device_name,
                "manufacturer": manufacturer, "model": model,
            }
            if local:
                new_entry["zones"] = _wizard_local_zones_override(dok)
            main_window.codeplugs_tab._add_tab(new_entry)
            if not local:
                zones_tab = main_window.zones_tab
                zones_tab.coverage_for_geo_zones_check.setChecked(True)
                zones_tab.coverage_for_dok_zones_check.setChecked(True)
                if dok:
                    dok_editor = zones_tab.dok_zones_editor
                    if dok not in dok_editor.selected_doks():
                        dok_editor.set_selected(
                            dok_editor.selected_doks() + [dok], dok_editor.selected_distrikte()
                        )
                elif not (
                    zones_tab.geo_zones_editor.values()
                    or zones_tab.dok_zones_editor.selected_doks()
                    or zones_tab.dok_zones_editor.selected_distrikte()
                ):
                    geo_editor = zones_tab.geo_zones_editor
                    geo_editor.set_values(geo_editor.values() + [dict(_WIZARD_FALLBACK_GEO_ZONE)])

        # Written AFTER _populate() above (which would otherwise overwrite these fields from
        # `data`, which never carries token info) - works identically for the "existing
        # config" branch too, since general_tab isn't touched by _add_tab() at all. The
        # normal "unsaved until Save" flow (values()'s own _resolve_secret() fallback,
        # save_file() -> collect() -> encrypt_secret_fields()) takes it from here, same as
        # if the user had typed it into the "Allgemein" tab directly.
        if self._tokens_page is not None:
            main_window.general_tab.repeaterbook_token_edit.setText(self.field("repeaterbook_token"))
            main_window.general_tab.repeatermap_token_edit.setText(self.field("repeatermap_token"))

        super().accept()
        # _generate_codeplugs() already handles the "never saved yet" case itself (its own
        # is_dirty()/save prompt - see its own docstring), and its GenerationDialog embeds
        # the finished codeplug's own viewer automatically once generation completes - no
        # separate "now show it" call needed to satisfy "anlegen, bauen, anzeigen".
        main_window._generate_codeplugs(only=f"{callsign}-{device_name}")


# --------------------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------------------


class RadioHorizonBackgroundLogWindow(QDialog):
    """Non-modal live view of the retained idle-planner event stream."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Hintergrund-Log"))
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.resize(900, 560)
        self._last_sequence = 0
        layout = QVBoxLayout(self)
        explanation = _wrapped_label(tr(RADIOHORIZON_PAUSE_EXPLANATION))
        explanation.setStyleSheet("color: #a05000;")
        layout.addWidget(explanation)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.text_edit, 1)  # the log takes all spare height
        # "Follow the tail" like a terminal: new lines keep the view at the bottom as long as
        # it IS at the bottom; scrolling up freezes the view (new lines append out of sight)
        # and shows this button; scrolling back down to the end - or the button - resumes.
        self.jump_to_end_button = QPushButton(tr("⬇ Zum Ende springen"), self.text_edit)
        self.jump_to_end_button.setToolTip(tr(
            "Das Log ist nach oben gescrollt und bleibt stehen. Neue Zeilen erscheinen unten. "
            "Springt ans Ende und folgt neuen Zeilen wieder automatisch (geschieht auch, wenn "
            "Sie selbst bis ganz nach unten scrollen)."
        ))
        self.jump_to_end_button.clicked.connect(self._scroll_to_end)
        self.jump_to_end_button.hide()
        self.text_edit.verticalScrollBar().valueChanged.connect(self._update_jump_button)
        self.text_edit.verticalScrollBar().rangeChanged.connect(self._update_jump_button)
        close_button = QPushButton(tr("Schließen"))
        close_button.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addStretch(1)
        # Same strip as the main window's top right (no Log button: this IS the log).
        if isinstance(parent, MainWindow):
            row.addWidget(_BackgroundControlsWidget(parent, show_log_button=False))
        row.addWidget(close_button)
        layout.addLayout(row)
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._poll)
        self._timer.start()
        self._poll()

    def _at_end(self) -> bool:
        bar = self.text_edit.verticalScrollBar()
        return bar.value() >= bar.maximum() - 2

    def _scroll_to_end(self) -> None:
        bar = self.text_edit.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _update_jump_button(self, *_args) -> None:
        self.jump_to_end_button.setVisible(not self._at_end())
        self.jump_to_end_button.move(
            self.text_edit.viewport().width() - self.jump_to_end_button.sizeHint().width() - 6,
            self.text_edit.viewport().height() - self.jump_to_end_button.sizeHint().height() - 6,
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_jump_button()

    def _poll(self) -> None:
        import radiohorizon_background

        entries = radiohorizon_background.log_entries(self._last_sequence)
        if not entries:
            return
        lines = []
        for entry in entries:
            self._last_sequence = max(self._last_sequence, int(entry["sequence"]))
            timestamp = time.strftime("%H:%M:%S", time.localtime(float(entry["timestamp"])))
            lines.append(f"[{timestamp}] [{entry['level']}] {entry['message']}")
        # Decide BEFORE appending whether the view is following the tail: the text grows below
        # the visible area, so afterwards the position alone no longer tells.
        following = self._at_end()
        bar = self.text_edit.verticalScrollBar()
        position = bar.value()
        insert_cursor = QTextCursor(self.text_edit.document())
        insert_cursor.movePosition(QTextCursor.MoveOperation.End)
        prefix = "" if self.text_edit.document().isEmpty() else "\n"
        insert_cursor.insertText(prefix + "\n".join(lines))
        if following:
            self._scroll_to_end()
        else:
            bar.setValue(position)  # scrolled up: stay exactly where the reader is
        self._update_jump_button()


def _open_radiohorizon_background_log(owner: QWidget) -> None:
    """Open or raise one non-modal planner log owned by the requesting window."""
    window = getattr(owner, "_radiohorizon_log_window", None)
    if window is None:
        window = RadioHorizonBackgroundLogWindow(owner)
        setattr(owner, "_radiohorizon_log_window", window)
    window.show()
    window.raise_()
    window.activateWindow()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        _restore_radiohorizon_background_settings()
        self.setWindowTitle("cpgen-config.yaml Editor")
        self.resize(1000, 800)
        self._restore_window_geometry()
        self.current_path: Path | None = None
        # The dict collect() produced right after the last successful load or save - used by
        # is_dirty() to detect unsaved changes (closeEvent()/_generate_codeplugs()/
        # _confirm_discard_before_opening() all warn on those) rather than trying to wire a
        # "changed" signal through every one of this form's many nested widgets. None (its
        # initial value, and the state whenever the form was pre-filled from
        # build_default_cpgen_config() rather than an actual load/save of USER_CONFIG_PATH)
        # always counts as dirty, since nothing has been saved yet.
        self._saved_snapshot: dict[str, Any] | None = None
        # "Zuletzt geöffnet" (recent files, up to 20, most-recent-first) - USER_SETTINGS_PATH's
        # only content; unlike _saved_snapshot this needs no separate dirty-tracking snapshot
        # at all, since it's persisted immediately on every change (_add_recent_file()/
        # _persist_recent_files()) rather than through the normal Save action - see
        # _ensure_settings_loaded().
        self._recent_files: list[str] = []
        self._recent_files_menu: "QMenu | None" = None
        # Kept alive/reused across repeated "📄 Codeplugs anzeigen" clicks (see
        # _view_codeplugs()) - a non-modal QDialog like this one still needs a real Python
        # reference somewhere, or it could be garbage-collected as soon as this method
        # returns despite still being shown.
        self._codeplug_viewer: "CodeplugViewerDialog | None" = None
        self._radiohorizon_log_window: "RadioHorizonBackgroundLogWindow | None" = None

        self.general_tab = GeneralTab()
        self.general_tab.background_enabled_check.toggled.connect(self.set_background_enabled)
        self.general_tab.background_workers_spin.valueChanged.connect(self.set_background_workers)
        self.general_tab.background_toggle_button.clicked.connect(
            self._toggle_radiohorizon_background_from_toolbar
        )
        self.device_defaults_tab = DeviceDefaultsTab()
        self.zones_tab = ZonesEditor()
        self.contacts_tab = ContactsTab()
        self.talkgroups_tab = TalkgroupsTab()
        self.aprs_talkgroups_tab = AprsTalkgroupsTab()
        self.manual_channels_tab = ManualChannelsEditor()
        self.channel_comparison_tab = ChannelComparisonTab()
        self.codeplugs_tab = CodeplugsEditor()
        self.codeplugs_tab.entry_normalized.connect(self._on_codeplug_entry_normalized)
        self.codeplugs_tab.full_config_provider = self.collect
        # Lets every codeplug's own "Globale Einstellungen in diesen codeplug kopieren (überschreibt im Codeplug vorhandene Einstellungen)" button (see
        # OverridableSection) copy from these same, stable global tab widgets - calling
        # .values() on them later (at click time) always reads their then-current, live
        # state, so this dict itself never needs to be refreshed/re-set.
        self.codeplugs_tab.global_section_widgets = {
            "aprs_talkgroups": self.aprs_talkgroups_tab.aprs_talkgroups_editor,
            "generic": self.device_defaults_tab.generic_editor,
            "radiohorizon_device": self.device_defaults_tab.radiohorizon_device_editor,
            "radiohorizon_repeater": self.general_tab.radiohorizon_repeater_editor,
            "zones": self.zones_tab,
            "contacts": self.contacts_tab.contacts_editor,
            "talkgroups": self.talkgroups_tab.talkgroups_editor,
            "manual_channels": self.manual_channels_tab,
        }
        self.codeplugs_tab.set_expert_mode(self.general_tab.expert_mode_check.isChecked())
        self.general_tab.expert_mode_check.toggled.connect(self.codeplugs_tab.set_expert_mode)
        self.device_defaults_tab.set_expert_mode(self.general_tab.expert_mode_check.isChecked())
        self.general_tab.expert_mode_check.toggled.connect(self.device_defaults_tab.set_expert_mode)
        self.zones_tab.set_expert_mode(self.general_tab.expert_mode_check.isChecked())
        self.general_tab.expert_mode_check.toggled.connect(self.zones_tab.set_expert_mode)
        # Greys/enables the global "Zone für alle manuellen Kanäle generieren" checkbox as
        # the global manual-channels list changes - see ZonesEditor.
        # set_manual_channels_available()'s own docstring. Not wired through OverridableSection
        # at all: this is the global tab itself, no override/inheritance involved.
        self.manual_channels_tab.changed.connect(
            lambda: self.zones_tab.set_manual_channels_available(bool(self.manual_channels_tab.values()))
        )
        self.zones_tab.set_manual_channels_available(bool(self.manual_channels_tab.values()))
        # "Nur diesen Codeplug erzeugen" (a codeplug tab's own context menu) - see
        # _generate_codeplugs()'s own `only` parameter.
        self.codeplugs_tab.generate_requested.connect(self._generate_codeplugs)
        self.codeplugs_tab.pdf_requested.connect(self._generate_one_codeplug_pdf)
        # "Diesen Codeplug anschauen" (same context menu) - see _view_one_codeplug().
        self.codeplugs_tab.view_requested.connect(self._view_one_codeplug)
        self.aprs_talkgroups_tab.aprs_talkgroups_editor.configure(self._all_known_callsigns)

        tabs = QTabWidget()
        _disable_tab_wheel_scroll(tabs)
        general_scroll = QScrollArea()
        general_scroll.setWidgetResizable(True)
        general_scroll.setWidget(self.general_tab)
        tabs.addTab(general_scroll, tr("Allgemein"))
        device_defaults_scroll = QScrollArea()
        device_defaults_scroll.setWidgetResizable(True)
        device_defaults_scroll.setWidget(self.device_defaults_tab)
        tabs.addTab(device_defaults_scroll, tr("Geräte-Standardwerte"))
        tabs.addTab(self.manual_channels_tab, tr("Manuelle Kanäle"))
        # ZonesEditor is a plain QWidget stacking several group boxes (Länder, Filter,
        # Aufteilung, Lizenzfreie Zonen, Geo-Zonen mit einer mindestens 320px hohen
        # Tabelle, Hotspot-Zonen) - their combined preferred height regularly exceeds the
        # window, and with no scroll wrapper here the tab simply clipped everything below
        # that point with no way to reach it. The per-codeplug zones override doesn't need
        # this fix - it already scrolls, since CodeplugWidget itself is a QScrollArea.
        zones_scroll = QScrollArea()
        zones_scroll.setWidgetResizable(True)
        zones_scroll.setWidget(self.zones_tab)
        # Kept on self - _apply_startup_tab_selection() needs to switch to this specific
        # tab page (not just self.zones_tab, which is wrapped inside it here).
        self._zones_tab_scroll = zones_scroll
        tabs.addTab(zones_scroll, tr("Zonen (global)"))
        tabs.addTab(self.contacts_tab, tr("Kontakte (global)"))
        tabs.addTab(self.talkgroups_tab, tr("Talkgroups (global)"))
        tabs.addTab(self.aprs_talkgroups_tab, tr("APRS-Talkgroups (global)"))
        tabs.addTab(self.codeplugs_tab, tr("Codeplugs"))
        tabs.addTab(self.channel_comparison_tab, tr("Kanäle (Quellenvergleich)"))
        # setStyle() doesn't take Qt-level ownership of the style object, so a plain local
        # variable here would get garbage-collected by Python once __init__ returns (with
        # every tab label silently reverting to the default style) - keeping it on self
        # instead ties its lifetime to MainWindow's own.
        self._tab_bar_style = _TabLabelStyle(
            bold_labels={tr("Codeplugs")}, italic_labels={tr("Kanäle (Quellenvergleich)")}
        )
        tabs.tabBar().setStyle(self._tab_bar_style)

        # No top status bar any more - live capacity stats used to be recomputed in the
        # background on every config change (a full BrandMeister/RepeaterBook/geocoding
        # fetch, same cost as a real generation run), which was expensive enough to be
        # disruptive rather than helpful. CodeplugStatusBar itself is still used, just
        # relocated to CodeplugViewerDialog - stats are now shown once, right after a real
        # "Codeplugs generieren" run, from what was actually generated, not live-guessed at
        # while still editing.
        self.setCentralWidget(tabs)
        self._main_tabs = tabs
        # Restores the last-selected per-codeplug sub-tab (see _restore_codeplug_tab_selection())
        # once, the first time the "Codeplugs" tab itself becomes active - whether that's
        # right at startup (_apply_startup_tab_selection() below already jumps straight
        # there once a country is configured) or only later, if the user starts on "Zonen
        # (global)" instead and switches over manually. Never repeated after that first time
        # in the same session, so a deliberate later switch to a different codeplug tab is
        # never overridden back.
        self._codeplug_tab_selection_restored = False
        self._main_tabs.currentChanged.connect(self._on_main_tab_changed)

        self._build_menu()
        self._build_toolbar()
        self.statusBar().showMessage(tr("Keine Datei geladen."))

        self._ensure_settings_loaded()
        startup_path = self._most_recent_existing_file()
        if startup_path is None and USER_CONFIG_PATH.exists():
            startup_path = USER_CONFIG_PATH
        if startup_path is not None:
            self.load_file(startup_path, confirm=False)
        else:
            # Genuinely nothing to load yet - guide a first-time user through the wizard
            # instead of just a bare callsign prompt. Cancelling out of the wizard entirely
            # still leaves a usable (if minimal) config, same as before this existed.
            if NewCodeplugWizard(self).exec() != QDialog.DialogCode.Accepted:
                self._create_default_config(confirm=False)
        self._apply_startup_tab_selection()

    def _most_recent_existing_file(self) -> Path | None:
        """The most recently opened file (self._recent_files, already most-recent-first)
        that still actually exists on disk - used at startup to reopen whatever was open
        last time, instead of always USER_CONFIG_PATH regardless (the same "always the
        default path, never whichever file was actually in use" bug class #56/#70 already
        fixed for generation and the orphaned-folder check). Skips over (rather than
        stopping at) an entry that's been deleted/moved/renamed since, so one stale recent-
        files entry doesn't fall all the way back to USER_CONFIG_PATH/a brand-new config
        when an older-but-still-real one is right underneath it in the list."""
        for path_str in self._recent_files:
            path = Path(path_str)
            if path.exists():
                return path
        return None

    def _ensure_settings_loaded(self) -> None:
        """Populates self._recent_files from USER_SETTINGS_PATH's own "recent_files:" key -
        the only thing that file holds. The "Allgemein" tab saves together with whichever
        cpgen-config.yaml is open, like every other tab (see collect()/_populate()) - a
        shared/portable config file this way always carries its own complete settings with
        it, and switching config files changes "Allgemein" right along with everything
        else, same as before. A missing/empty USER_SETTINGS_PATH just means no recent files
        yet - nothing to prompt for, and the file itself is created lazily the first time
        _add_recent_file() actually has something to remember."""
        settings = load_yaml(USER_SETTINGS_PATH)
        self._recent_files = [str(p) for p in (settings.get("recent_files") or [])][:20]

    def _add_recent_file(self, path: Path) -> None:
        """Moves `path` to the front of the "Zuletzt geöffnet" menu (capped at 20, most-
        recent first), persisting immediately to USER_SETTINGS_PATH - a plain
        read-modify-write against whatever's already there, so merely opening or saving a
        file is never itself an "unsaved change" needing its own confirmation."""
        resolved = str(path)
        self._recent_files = [p for p in self._recent_files if p != resolved]
        self._recent_files.insert(0, resolved)
        self._recent_files = self._recent_files[:20]
        self._rebuild_recent_files_menu()
        try:
            on_disk = load_yaml(USER_SETTINGS_PATH)
            on_disk["recent_files"] = self._recent_files
            save_yaml(USER_SETTINGS_PATH, on_disk)
        except Exception:  # noqa: BLE001 - recent-files bookkeeping only, never blocks opening a file
            pass

    def _rebuild_recent_files_menu(self) -> None:
        if self._recent_files_menu is None:
            return
        self._recent_files_menu.clear()
        if not self._recent_files:
            empty_action = self._recent_files_menu.addAction(tr("(keine)"))
            empty_action.setEnabled(False)
            return
        for path_str in self._recent_files:
            action = self._recent_files_menu.addAction(path_str)
            action.triggered.connect(lambda checked=False, p=path_str: self.load_file(Path(p)))

    def _confirm_discard_before_opening(self) -> bool:
        """True if it's fine to go ahead and replace the current in-memory state (opening a
        different config file, or building a fresh default one) - either there's nothing
        unsaved, or the user explicitly chose to save or discard it first. Same 3-button
        "Ungespeicherte Änderungen" pattern as closeEvent()/_generate_codeplugs(), used by
        every "Datei" menu action that would otherwise silently lose an in-progress edit
        (not the startup-time load/create in __init__ itself - there's nothing to lose yet
        at that point)."""
        if not self.is_dirty():
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Ungespeicherte Änderungen"))
        box.setText(tr("Es gibt ungespeicherte Änderungen. Vor dem Öffnen speichern?"))
        save_btn = box.addButton(tr("Speichern"), QMessageBox.ButtonRole.AcceptRole)
        discard_btn = box.addButton(tr("Verwerfen"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_btn:
            return self.save_file()
        return clicked is discard_btn

    def _reload_current_file(self) -> None:
        """"Konfiguration neu einlesen" - re-reads self.current_path from disk (see
        _build_menu(); disabled while current_path is None, so this is never reached without
        a real file behind it), discarding any unsaved in-memory changes. Deliberately NOT
        _confirm_discard_before_opening()'s own 3-button Speichern/Verwerfen/Abbrechen -
        offering to save first makes sense when switching to a genuinely different file, but
        re-reading THIS SAME file is inherently about throwing the in-memory edits away to
        get back what's actually on disk, so a plain two-way "Neu einlesen (verwirft
        Änderungen) / Abbrechen" is the honest choice here instead. A no-op prompt-wise if
        nothing is actually dirty."""
        if self.current_path is None:
            return
        if self.is_dirty():
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(tr("Ungespeicherte Änderungen"))
            box.setText(
                tr("Es gibt ungespeicherte Änderungen - beim erneuten Einlesen gehen sie verloren.")
            )
            reload_btn = box.addButton(tr("Neu einlesen"), QMessageBox.ButtonRole.DestructiveRole)
            cancel_btn = box.addButton(tr("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(cancel_btn)
            box.exec()
            if box.clickedButton() is not reload_btn:
                return
        self.load_file(self.current_path, confirm=False)

    def _create_default_config(self, *, confirm: bool = True) -> bool:
        """Prompts for a callsign, then populates the form with cpgen's own opinionated
        default configuration (build_default_cpgen_config()) - used both for a missing
        USER_CONFIG_PATH at startup (`confirm=False` - nothing unsaved to lose yet, see
        __init__) and by the "Datei" menu's "Neue Konfiguration…" action, mid-session
        (`confirm=True`, the default: checks _confirm_discard_before_opening() first).
        Never writes to disk on its own - leaves _saved_snapshot at None, so is_dirty()
        correctly still reports unsaved until an explicit Save. Returns False (form left
        untouched) if the user cancels the prompt or the discard confirmation.

        Leaves self.current_path at None (no filename yet, same as a brand-new document in
        most editors) rather than pre-assigning USER_CONFIG_PATH - save_file() already
        treats current_path is None as "needs Speichern unter" first (see its own body),
        so the first Save naturally asks WHERE to put this new config, defaulting that
        dialog's own suggestion to "cpgen-config-<callsign>.yaml" (see _save_as()) rather
        than silently deciding it for the user."""
        if confirm and not self._confirm_discard_before_opening():
            return False
        callsign, ok = QInputDialog.getText(self, tr("Neue Konfiguration"), tr("Rufzeichen:"))
        callsign = callsign.strip().upper()
        if not ok or not callsign:
            return False
        # build_default_cpgen_config()'s own "callsign" key sets general_tab.callsign_edit
        # too, via _populate() below - the same person operates the radio and holds the API
        # credentials, so one prompt covers both.
        self._populate(build_default_cpgen_config(callsign))
        self.current_path = None
        self._update_window_title()
        self._apply_startup_tab_selection()
        self.statusBar().showMessage(
            tr(
                "Neue Standardkonfiguration für {callsign} angelegt - noch nicht gespeichert "
                "(Speichern fragt zuerst nach einem Dateinamen, Vorschlag: {suggested_path})."
            ).format(
                callsign=callsign,
                suggested_path=USER_CONFIG_PATH.parent / f"cpgen-config-{callsign}.yaml",
            )
        )
        return True

    def _on_main_tab_changed(self, _index: int) -> None:
        """Fires on every top-level tab switch - only actually does anything the first time
        it sees "Codeplugs" become the current one (see the `_codeplug_tab_selection_restored`
        flag set in __init__), restoring whichever per-codeplug sub-tab was last selected
        when the window was closed - explicitly requested: "selektierten codeplug reiter im
        codeplug tab merken und beim nächsten start diesen wieder aktivieren, wenn der
        codeplug-tab aktiviert wird". Ignored entirely for every other top-level tab, and
        for "Codeplugs" itself on every subsequent visit this session, once already done."""
        if self._codeplug_tab_selection_restored or self._main_tabs.currentWidget() is not self.codeplugs_tab:
            return
        self._codeplug_tab_selection_restored = True
        self._restore_codeplug_tab_selection()

    def _restore_codeplug_tab_selection(self) -> None:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        name = settings.value("main_window/last_codeplug_tab")
        if name:
            self.codeplugs_tab.show_codeplug(name)

    def _save_codeplug_tab_selection(self) -> None:
        """Persists the currently active per-codeplug sub-tab's own name (never its plain
        index - a codeplug can be added/removed/reordered between sessions, so only its
        name reliably still means the same thing next time, same reasoning stats_updated's
        own docstring already gives) - called from closeEvent(), same lifecycle as
        _save_window_geometry(). An empty string (no codeplug tabs at all) is saved too,
        rather than leaving a stale name from a still-earlier session in place."""
        names = self.codeplugs_tab.current_names()
        index = self.codeplugs_tab.tabs.currentIndex()
        name = names[index] if 0 <= index < len(names) else ""
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        settings.setValue("main_window/last_codeplug_tab", name)

    def _apply_startup_tab_selection(self) -> None:
        """Once at least one country is configured under the global "Zonen (global)" tab,
        jump straight to "Codeplugs" - there's nothing left to configure there first. With
        none yet (a genuinely empty form, or one whose "Zonen (global)" tab still needs
        attention), start on "Zonen (global)" itself instead, since a country is the one
        thing every codeplug generation run needs before it can do anything useful (see
        ZonesEditor's own "Länder" positive list). Called once at startup and again after
        _create_default_config() populates a fresh default (which always sets a country)."""
        if self.zones_tab.countries_editor.values():
            self._main_tabs.setCurrentWidget(self.codeplugs_tab)
        else:
            self._main_tabs.setCurrentWidget(self._zones_tab_scroll)

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu(tr("&Datei"))

        new_config = menu.addAction(tr("&Neue Konfiguration…"))
        new_config.triggered.connect(self._create_default_config)

        # Label/enabled state is kept in sync with self.current_path by _update_window_title()
        # (the same already-established single hook point every current_path change already
        # calls through - see its own docstring) rather than a fixed path baked in here: this
        # used to always target USER_CONFIG_PATH regardless of what was actually open, so
        # reloading while a DIFFERENT file (opened via "Andere Datei öffnen…"/"Zuletzt
        # geöffnet") was current would silently discard THAT file's own edits and load an
        # unrelated one instead - exactly the "nowhere should silently fall back to the
        # default config file" class of bug this project explicitly wants to stay free of.
        self._reload_action = menu.addAction(tr("&Konfiguration neu einlesen"))
        self._reload_action.triggered.connect(self._reload_current_file)

        open_other = menu.addAction(tr("&Andere Datei öffnen…"))
        open_other.triggered.connect(self._open_other)

        self._recent_files_menu = menu.addMenu(tr("Zuletzt geöffnet"))
        self._rebuild_recent_files_menu()

        menu.addSeparator()
        save_action = menu.addAction(tr("&Speichern"))
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self.save_file)

        save_as_action = menu.addAction(tr("Speichern &unter…"))
        save_as_action.triggered.connect(self._save_as)

        menu.addSeparator()
        quit_action = menu.addAction(tr("&Beenden"))
        quit_action.triggered.connect(self.close)

        tools_menu = self.menuBar().addMenu(tr("&Tools"))
        generate_menu_action = tools_menu.addAction(tr("▶ &Alle Codeplugs generieren"))
        # Lambda, not a direct connection: QAction.triggered passes a "checked" bool that
        # would otherwise land in _generate_codeplugs()'s own `only` parameter (Qt matches a
        # signal's own arguments to however many a connected slot accepts) - `only=False`
        # would then filter every codeplug's own name against literal False, matching none.
        generate_menu_action.triggered.connect(lambda checked=False: self._generate_codeplugs())

        view_menu_action = tools_menu.addAction(tr("📄 Codeplugs anzeigen"))
        view_menu_action.triggered.connect(self._view_codeplugs)

        open_folder_action = tools_menu.addAction(tr("📂 Codeplug-Ordner öffnen"))
        open_folder_action.triggered.connect(self._open_codeplug_folder)

        geo_zones_map_action = tools_menu.addAction(tr("🗺️ Alle Geo-Zonen (global) auf Karte anzeigen"))
        geo_zones_map_action.triggered.connect(self.zones_tab.geo_zones_editor.show_map_window)

        radiohorizon_action = tools_menu.addAction(tr("📡 Radiohorizont berechnen"))
        radiohorizon_action.triggered.connect(
            lambda: RadioHorizonDialog(self.collect(), self).exec()
        )

        cache_action = tools_menu.addAction(tr("🗄️ Cache-Management"))
        cache_action.triggered.connect(lambda: CacheManagerDialog(self).exec())

        new_codeplug_wizard_action = tools_menu.addAction(tr("🧭 Neuer-Codeplug-Assistent"))
        new_codeplug_wizard_action.triggered.connect(lambda: NewCodeplugWizard(self).exec())

        self._build_language_menu(tools_menu)

        about_menu = self.menuBar().addMenu(tr("&Über"))
        about_action = about_menu.addAction(tr("ℹ️ Über cpgen Radio"))
        about_action.triggered.connect(self._show_about_dialog)
        data_sources_menu = about_menu.addMenu(tr("Datenquellen"))
        for url in DATA_SOURCE_URLS.values():
            attribution_action = data_sources_menu.addAction(
                tr("Daten bereitgestellt von {url}").format(url=url)
            )
            attribution_action.triggered.connect(lambda checked=False, u=url: QDesktopServices.openUrl(QUrl(f"https://{u}")))

    # (preference, display label) pairs, in menu order - "Systemsprache" first since it's the
    # default/recommended choice (auto-follows the OS), matching i18n.SUPPORTED_LANGUAGES'
    # own default preference.
    _LANGUAGE_MENU_ITEMS = (("system", "Systemsprache"), ("de", "Deutsch"), ("en", "English"))

    def _build_language_menu(self, tools_menu: "QMenu") -> None:
        """"Sprache" submenu (Tools) - three mutually exclusive, checkable entries (a
        QActionGroup, same "radio button" behavior a plain list of checkable QActions alone
        wouldn't give: checking one unchecks the others automatically) reflecting
        i18n.current_preference() at startup. Explicitly requested: "bau ein language
        menüpunkg in tools, mit dem man zwischen den unterstützten sprachen und einer
        autoauswahl der Sprache des Betriebssystems auswählen kann." Selecting a different
        one persists it (i18n.set_language_preference()) and tells the user a restart is
        needed - most of the UI isn't behind tr() yet, so there is no live-retranslate
        mechanism to trigger here (see i18n.py's own module docstring)."""
        language_menu = tools_menu.addMenu(tr("Sprache"))
        group = QActionGroup(language_menu)
        group.setExclusive(True)
        for preference, label in self._LANGUAGE_MENU_ITEMS:
            action = language_menu.addAction(tr(label))
            action.setCheckable(True)
            action.setChecked(i18n.current_preference() == preference)
            group.addAction(action)
            action.triggered.connect(
                lambda checked=False, p=preference: self._set_language_preference(p)
            )

    def _set_language_preference(self, preference: str) -> None:
        i18n.set_language_preference(preference)
        QMessageBox.information(
            self,
            tr("Sprache"),
            tr("Die Sprachänderung wird erst nach einem Neustart von cpgen wirksam."),
        )

    def _show_about_dialog(self) -> None:
        """"&Über" -> "ℹ️ Über cpgen Radio" - a small, static popup (name, GitHub link,
        license, issue-reporting hint, copyright), explicitly requested. A plain QMessageBox
        rather than a custom QDialog - rich-text body (Qt.TextFormat.RichText, set implicitly by the
        presence of an HTML tag) with a real clickable <a href> is enough here, and
        QMessageBox already opens such links in the system browser on its own (no
        linkActivated wiring needed, unlike a bare QLabel elsewhere in this file)."""
        box = QMessageBox(self)
        box.setWindowTitle(tr("Über cpgen Radio"))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(
            "<h3>cpgen Radio</h3>"
            "<p>Codeplug Generator for Amateur Radio</p>"
            f'<p><a href="https://{REPOSITORY_URL}">{REPOSITORY_URL}</a></p>'
            f"<p>{tr('Lizenziert unter der GNU General Public License v3 (GPLv3) - siehe die LICENSE-Datei im Repository.')}</p>"
            f"<p>{tr('Fehler oder Feature-Wünsche bitte als Issue im GitHub-Repository melden.')}</p>"
            "<p>© 2026 Christian Riede, DB9CR</p>"
        )
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _view_codeplugs(self) -> None:
        """Tools-menu/toolbar "📄 Codeplugs anzeigen" - same viewer and orphan-check as
        GenerationDialog's own button (see _find_codeplug_dirs()/_prune_orphaned_codeplug_dirs()),
        but available any time, not just right after a run - opens every already-generated
        codeplug under default_output_dir() at once."""
        output_dir = default_output_dir()
        codeplug_dirs = _find_codeplug_dirs(output_dir)
        if not codeplug_dirs:
            QMessageBox.information(
                self, tr("Kein Codeplug gefunden"),
                tr("Keine generierten CSV-Dateien unter {output_dir} gefunden.").format(output_dir=output_dir),
            )
            return
        codeplug_dirs = _prune_orphaned_codeplug_dirs(
            self, output_dir, codeplug_dirs, _known_codeplug_names(self.current_path)
        )
        if not codeplug_dirs:
            return
        # Non-modal (.show(), not .exec()) - editing the main window while the viewer is
        # open is allowed; a fresh instance each time (not reused) so its content always
        # reflects whatever's on disk right now, not a stale snapshot from an earlier click.
        self._codeplug_viewer = CodeplugViewerDialog(codeplug_dirs, config_path=self.current_path, parent=self)
        self._codeplug_viewer.show()
        self._codeplug_viewer.raise_()
        self._codeplug_viewer.activateWindow()

    def _view_one_codeplug(self, name: str) -> None:
        """"Diesen Codeplug anschauen" (a codeplug tab's own context menu, see
        CodeplugsEditor.view_requested) - opens a viewer scoped to just `name`'s own already-
        generated output directory (default_output_dir() / name, the same location
        cpgen.py's own main() writes to), same criterion _find_codeplug_dirs() uses for "was
        this actually generated" (at least one .csv, or a generate.log from a failed run) so
        an empty/stray folder someone put there by hand isn't treated as real output. Unlike
        _view_codeplugs(), never prunes/deletes anything - this is a single, explicitly-named
        lookup, not a sweep across everything under output_dir, so there's no "orphan" to
        even consider here."""
        import cpgen as cpgen_module

        codeplug_dir = default_output_dir() / name
        has_output = codeplug_dir.is_dir() and any(
            f.suffix.lower() == ".csv" or f.name == cpgen_module.LOG_FILENAME for f in codeplug_dir.iterdir()
        )
        if not has_output:
            QMessageBox.information(
                self, tr("Kein Codeplug gefunden"),
                tr('"{name}" wurde noch nicht generiert (kein Ordner unter {codeplug_dir}).').format(
                    name=name, codeplug_dir=codeplug_dir,
                ),
            )
            return
        # Non-modal, fresh instance each time - same reasoning as _view_codeplugs() above.
        self._codeplug_viewer = CodeplugViewerDialog([codeplug_dir], config_path=self.current_path, parent=self)
        self._codeplug_viewer.show()
        self._codeplug_viewer.raise_()
        self._codeplug_viewer.activateWindow()

    def _generate_one_codeplug_pdf(self, name: str) -> None:
        """Opens the already-generated PDF documentation next to this codeplug's own CSV/
        LST files - cpgen.main() now always renders it as part of normal generation (see
        cpgen.pdf_documentation_filename()), so there is nothing left for this action to
        generate on demand any more; it only shows what's already on disk."""
        codeplug_dir = self.general_tab.output_dir() / name
        import cpgen as cpgen_module

        pdf_path = codeplug_dir / cpgen_module.pdf_documentation_filename(codeplug_dir.name)
        if not pdf_path.is_file():
            QMessageBox.critical(
                self, tr("Keine PDF-Dokumentation vorhanden"),
                tr('"{name}" hat noch keine PDF-Dokumentation. Bitte den Codeplug (neu) erzeugen.').format(
                    name=name
                ),
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf_path)))

    def _open_codeplug_folder(self) -> None:
        """Same folder GenerationDialog's own "📂 Codeplug-Ordner öffnen" button opens after
        a run - available here too so it doesn't require generating again just to get back
        to already-generated files."""
        output_dir = default_output_dir()
        if platform.system() != "Windows":
            QMessageBox.information(
                self, tr("Nicht verfügbar"),
                tr("Automatisches Öffnen wird nur unter Windows unterstützt. Codeplug-Ordner: {output_dir}").format(
                    output_dir=output_dir,
                ),
            )
            return
        output_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(output_dir))  # noqa: S606 - Windows-only, guarded above
        except OSError as exc:
            QMessageBox.warning(self, tr("Ordner öffnen fehlgeschlagen"), str(exc))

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
            widget = self.codeplugs_tab._widget(index)
            callsigns.update(widget.channels_map_panel.ensure_built())
        return sorted(callsigns)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar(tr("Aktionen"), self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        content = QWidget(toolbar)
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        content_layout = QHBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(6)
        action_container = _FlowContainer(content)
        action_flow = _FlowLayout(action_container, margin=0, h_spacing=4, v_spacing=2)

        def add_button(text: str, callback: Callable[[], object]) -> QPushButton:
            button = QPushButton(text, action_container)
            button.setFlat(True)
            button.clicked.connect(callback)
            action_flow.addWidget(button)
            return button

        add_button(tr("💾 Speichern"), self.save_file)
        # See generate_menu_action's own comment above on why this can't be a direct connection.
        add_button(tr("▶ Alle Codeplugs generieren"), self._generate_codeplugs)
        add_button(tr("📄 Codeplugs anzeigen"), self._view_codeplugs)
        add_button(tr("📂 Codeplug-Ordner öffnen"), self._open_codeplug_folder)
        # The rest of the Tools menu's own actions, also as toolbar buttons - explicitly
        # requested ("alle Punkte im Tools-Menü auch als Knopf oben"). Same trigger
        # connections as their Tools-menu counterparts in _build_menu(); "Sprache" (a
        # submenu with three mutually exclusive choices, not a single action) has no
        # sensible one-click toolbar equivalent and is left out.
        add_button(
            tr("🗺️ Alle Geo-Zonen (global) auf Karte anzeigen"),
            self.zones_tab.geo_zones_editor.show_map_window,
        )
        add_button(
            tr("📡 Radiohorizont berechnen"),
            lambda: RadioHorizonDialog(self.collect(), self).exec(),
        )
        add_button(tr("🗄️ Cache-Management"), lambda: CacheManagerDialog(self).exec())
        add_button(tr("🧭 Neuer-Codeplug-Assistent"), lambda: NewCodeplugWizard(self).exec())
        content_layout.addWidget(action_container, 1)

        # CPU load, worker count, progress and Start/Pause - top right (shared with the log window).
        self._background_controls = _BackgroundControlsWidget(
            self, show_log_button=True, parent=content
        )
        content_layout.addWidget(self._background_controls, 0, Qt.AlignmentFlag.AlignTop)
        toolbar.addWidget(content)
        self._radiohorizon_toolbar_timer = QTimer(self)
        self._radiohorizon_toolbar_timer.setInterval(1000)
        self._radiohorizon_toolbar_timer.timeout.connect(self._refresh_radiohorizon_toolbar)
        self._radiohorizon_toolbar_timer.start()
        # Replan when the form (not only the saved file) changed and settled.
        self._form_watch_timer = QTimer(self)
        self._form_watch_timer.setInterval(2000)
        self._form_watch_timer.timeout.connect(self._watch_form_for_planner)
        self._form_watch_timer.start()
        self._refresh_radiohorizon_toolbar()

    def _show_radiohorizon_background_log(self) -> None:
        _open_radiohorizon_background_log(self)

    def _toggle_radiohorizon_background_from_toolbar(self) -> None:
        import radiohorizon_background

        background = radiohorizon_background.status()
        running = _radiohorizon_background_is_active(background)
        _set_radiohorizon_background_running(not running, self._background_plan_source())
        self._refresh_radiohorizon_toolbar()

    def _on_codeplug_entry_normalized(self, old: dict, new: dict) -> None:
        """A lazily built codeplug tab normalized its entry (see CodeplugsEditor.
        entry_normalized) - keep the saved snapshot comparable so opening a tab is not a change."""
        snapshot = self._saved_snapshot
        codeplugs = snapshot.get("codeplugs") if isinstance(snapshot, dict) else None
        if isinstance(codeplugs, list):
            for i, item in enumerate(codeplugs):
                if item == old:
                    codeplugs[i] = new
                    break

    #: Editing a codeplug (or any setting) restarts the background planning for the edited form
    #: once the form has stayed unchanged for this long - not only after Save.
    PLAN_FORM_SETTLE_S = 15.0

    def _form_digest(self) -> str:
        import hashlib

        return hashlib.sha1(
            json.dumps(self.collect(), sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()

    def _background_plan_source(self) -> "Path | dict[str, Any] | None":
        """What the planner should plan right now: the saved file if the form matches it, else
        the form itself (unsaved edits)."""
        if self.current_path is not None and self.current_path.exists() and not self.is_dirty():
            return self.current_path
        return self.collect()

    def _request_background_replan(self, *, only_if_changed: bool = False) -> None:
        """(Re)start the planner for the current form/file. `only_if_changed`: skip when exactly
        this form content is already planned (e.g. right after Save of edits the watcher already
        planned - saving must not restart a plan that is running for the same data)."""
        import radiohorizon_background

        digest = self._form_digest()
        if only_if_changed and digest == getattr(self, "_planned_form_digest", None):
            return
        self._planned_form_digest = digest
        source = self._background_plan_source()
        if source is not None:
            radiohorizon_background.request_replan(source)

    def _watch_form_for_planner(self) -> None:
        """Timer slot: replan when the form changed and then stayed unchanged for a moment."""
        import radiohorizon_background

        if not radiohorizon_background.status()["enabled"]:
            return
        try:
            digest = self._form_digest()
        except Exception:  # noqa: BLE001 - a half-edited form may not collect yet
            return
        if digest == getattr(self, "_planned_form_digest", None):
            self._form_pending = None
            return
        pending = getattr(self, "_form_pending", None)
        now = time.monotonic()
        if pending is None or pending[0] != digest:
            self._form_pending = (digest, now)
            return
        if now - pending[1] >= self.PLAN_FORM_SETTLE_S:
            self._form_pending = None
            self._request_background_replan()

    def _sync_background_controls_from_status(self, background: dict[str, Any]) -> None:
        """The toolbar/dialog Start button can re-enable the planner behind the Allgemein
        checkbox's back - mirror it (and persist it) so the config never disagrees."""
        check = self.general_tab.background_enabled_check
        enabled = bool(background["enabled"])
        if check.isChecked() != enabled:
            check.blockSignals(True)
            check.setChecked(enabled)
            check.blockSignals(False)
            self._persist_background_setting("radiohorizon_background_enabled", enabled)

    def _persist_background_setting(self, key: str, value: Any) -> None:
        """Writes just this one key into the config file on disk (the rest of the form may
        hold unsaved edits that must not be saved implicitly) and keeps the dirty-tracking
        snapshot in step so this alone never makes the form look modified."""
        if self._saved_snapshot is not None:
            self._saved_snapshot[key] = value
        path = self.current_path
        if path is None or not path.exists():
            return
        try:
            data = load_yaml(path)
            data[key] = value
            save_yaml(path, data)
        except Exception as exc:  # noqa: BLE001 - shown in the status bar, not a crash
            self.statusBar().showMessage(f"{path}: {exc}")

    def set_background_enabled(self, enabled: bool) -> None:
        """Single entry point (Allgemein checkbox, Cache-Management checkbox): starts or
        stops the planner and stores the state in the config file."""
        import radiohorizon_background

        check = self.general_tab.background_enabled_check
        if check.isChecked() != enabled:
            check.blockSignals(True)
            check.setChecked(enabled)
            check.blockSignals(False)
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        settings.setValue(RADIOHORIZON_BACKGROUND_ENABLED_KEY, enabled)
        settings.setValue(RADIOHORIZON_BACKGROUND_PAUSED_KEY, False)
        radiohorizon_background.set_enabled(enabled)
        if enabled:
            radiohorizon_background.set_paused(False)
            self._request_background_replan()
        self._persist_background_setting("radiohorizon_background_enabled", enabled)
        self._refresh_radiohorizon_toolbar()

    #: A worker-count change is applied only after the value has stopped changing for this
    #: long: every spin-box click otherwise cancelled and restarted the whole background
    #: planning, once per step (up/down through several values = several restarts).
    WORKER_CHANGE_SETTLE_MS = 1500

    def pending_background_workers(self) -> int | None:
        """The worker count the user has entered but that is not applied yet (None if none)."""
        return getattr(self, "_pending_workers", None)

    def set_background_workers(self, count: int) -> None:
        """Called on every change of any worker field. The fields show the new value at once;
        the planner is only reconfigured (and planning restarted, and the value saved) once
        the user has left the value alone for WORKER_CHANGE_SETTLE_MS."""
        self._pending_workers = count
        spin = self.general_tab.background_workers_spin
        if spin.value() != count:
            spin.blockSignals(True)
            spin.setValue(count)
            spin.blockSignals(False)
        controls = getattr(self, "_background_controls", None)
        if controls is not None:
            controls.refresh()  # keep the toolbar strip's spin in step at once
        timer = getattr(self, "_worker_settle_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._apply_pending_background_workers)
            self._worker_settle_timer = timer
        timer.start(self.WORKER_CHANGE_SETTLE_MS)

    def _apply_pending_background_workers(self) -> None:
        import radiohorizon_background

        count = self.pending_background_workers()
        if count is None:
            return
        self._pending_workers = None
        timer = getattr(self, "_worker_settle_timer", None)
        if timer is not None:
            timer.stop()
        if count == radiohorizon_background.workers():
            return
        radiohorizon_background.set_workers(count)
        self._persist_background_setting("radiohorizon_background_workers", count)
        # Takes effect for planning started from now on - restart it so the new count applies.
        if radiohorizon_background.status()["enabled"]:
            self._request_background_replan()

    def _apply_background_settings_from_form(self) -> None:
        """After a config file was loaded into the form: make the planner match it."""
        import radiohorizon_background

        radiohorizon_background.set_workers(self.general_tab.background_workers_spin.value())
        radiohorizon_background.set_enabled(self.general_tab.background_enabled_check.isChecked())

    def _refresh_radiohorizon_toolbar(self) -> None:
        import radiohorizon_background

        background = radiohorizon_background.status()
        import system_load

        self._background_controls.refresh()
        self._sync_background_controls_from_status(background)
        self.general_tab.update_background_status(background)

    def is_dirty(self) -> bool:
        return self.collect() != self._saved_snapshot

    def _update_window_title(self) -> None:
        """Keeps the title bar showing which file is actually open - the full path of
        whichever cpgen-config.yaml is currently loaded/being edited, or "Neue
        Konfiguration" while self.current_path is still None (a brand-new, not-yet-saved
        config - see _create_default_config()). Called explicitly wherever current_path
        itself changes (load_file()/_create_default_config()/_save_as()) rather than
        folded into _populate() - _create_default_config() sets current_path AFTER calling
        _populate(), so relying on _populate() alone would show the wrong (stale) path
        there.

        Also keeps the "Datei" menu's own "Konfiguration neu einlesen" action's label/enabled
        state matching current_path (see _build_menu()) - the same single hook point, so
        there's no separate place that could fall out of sync with it. Disabled while
        current_path is None: a brand-new, never-saved config has nothing on disk yet to
        discard the in-memory form and reload from."""
        suffix = str(self.current_path) if self.current_path is not None else tr("Neue Konfiguration")
        self.setWindowTitle(f"{suffix} - cpgen-config.yaml Editor")
        if self.current_path is not None:
            self._reload_action.setText(
                tr("&Konfiguration neu einlesen ({path})").format(path=self.current_path)
            )
            self._reload_action.setEnabled(True)
        else:
            self._reload_action.setText(tr("&Konfiguration neu einlesen"))
            self._reload_action.setEnabled(False)

    def _restore_window_geometry(self) -> None:
        """Restores the window position/size saved by the last closeEvent() (see
        WINDOW_STATE_PATH) - saveGeometry()/restoreGeometry() rather than tracking raw x/y/
        width/height ourselves, since Qt's own encoding also captures maximized state, not
        just a plain rect. Keeps the resize(1000, 800) default already set above (as-is, at
        whatever position Qt itself picked for a brand-new top-level window) if nothing was
        saved yet, restoreGeometry() itself rejects what's there, or the restored position
        no longer lands on any currently-connected screen at all (e.g. a monitor that's
        since been disconnected, or a resolution change that moved it out of range) - see
        _is_within_any_screen()."""
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        geometry = settings.value("main_window/geometry")
        if geometry is None:
            return
        if not self.restoreGeometry(geometry):
            return
        if not self._is_within_any_screen():
            self._center_default_geometry()

    def _is_within_any_screen(self) -> bool:
        frame = self.frameGeometry()
        return any(screen.availableGeometry().intersects(frame) for screen in QApplication.screens())

    def _center_default_geometry(self) -> None:
        """Falls back to the plain resize(1000, 800) default, centered on the primary
        screen's available area - used when a restored geometry turns out to be unreachable
        (see _is_within_any_screen()), so the window is never left stranded somewhere the
        user can't get to without manually moving it via the OS's own window-management
        shortcuts."""
        self.resize(1000, 800)
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        self.move(frame.topLeft())

    def _save_window_geometry(self) -> None:
        settings = QSettings(str(WINDOW_STATE_PATH), QSettings.Format.IniFormat)
        settings.setValue("main_window/geometry", self.saveGeometry())

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._apply_pending_background_workers()  # don't lose a value entered just before closing
        self._save_window_geometry()
        self._save_codeplug_tab_selection()
        if not self.is_dirty():
            event.accept()
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Ungespeicherte Änderungen"))
        box.setText(
            tr(
                "Es gibt ungespeicherte Änderungen. Vor dem Beenden speichern?\n\n"
                "Der Unterschied zwischen gespeicherter und aktueller Konfiguration steht "
                "unter „Details anzeigen“."
            )
        )
        box.setDetailedText(config_snapshot_diff(self._saved_snapshot, self.collect()))
        save_btn = box.addButton(tr("Speichern"), QMessageBox.ButtonRole.AcceptRole)
        discard_btn = box.addButton(tr("Verwerfen"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_btn:
            event.accept() if self.save_file() else event.ignore()
        elif clicked is discard_btn:
            event.accept()
        else:
            event.ignore()

    def _generate_codeplugs(self, only: str | None = None) -> None:
        """If there are unsaved changes, ask whether to save them or cancel (rather than
        silently saving - a person who typo'd the "generate" trigger should get a chance to
        back out, not have their half-finished edit persisted for them); confirmed or
        already clean, runs cpgen.main() on a background thread (GenerationWorker/
        GenerationDialog) with its output directed to the current General-tab output_dir,
        reading from self.current_path (cpgen.main()'s own `config_path` - see
        GenerationWorker) - always the file actually open in this editor, never silently
        USER_CONFIG_PATH regardless (self.current_path is guaranteed non-None by this
        point: is_dirty() is unconditionally True while it's still None - see
        _create_default_config() - so the save-prompt right below always establishes a real
        path first, via save_file()'s own Save-As-on-first-save behavior).

        Passes ignore_codeplug_overrides=True when "Expert-Modus" is off: the saved file on
        disk keeps every per-codeplug override exactly as configured (Expert-Modus never
        touches what gets written), but this generation run itself builds every codeplug as
        if only the global defaults existed - "act as if the overrides don't even exist",
        not "silently delete them".

        `only` (default None, meaning every configured codeplug): restricts the run to just
        one codeplug's own name - self.codeplugs_tab.generate_requested (a codeplug tab's own
        context menu, "Nur diesen Codeplug erzeugen") connects here directly, passing it
        through to GenerationDialog/cpgen.main()'s own `only`. The unsaved-changes prompt
        above still applies unconditionally even for a single-codeplug run - generation
        always reads from disk (self.current_path), so any unsaved edit (to this codeplug or
        a shared/global setting it inherits from) needs saving first regardless of scope."""
        if self.is_dirty():
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(tr("Ungespeicherte Änderungen"))
            box.setText(tr("Es gibt ungespeicherte Änderungen. Vor dem Generieren speichern?"))
            save_btn = box.addButton(tr("Speichern"), QMessageBox.ButtonRole.AcceptRole)
            box.addButton(tr("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(save_btn)
            box.exec()
            if box.clickedButton() is not save_btn or not self.save_file():
                return

        output_dir = self.general_tab.output_dir()
        ignore_overrides = not self.general_tab.expert_mode_check.isChecked()
        dialog = GenerationDialog(
            output_dir, ignore_overrides, self.current_path, self, only=only,
            log_level=self.general_tab.log_level_combo.currentText(),
        )
        dialog.exec()

    def _open_other(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, tr("Konfigurationsdatei öffnen"), str(Path.home()), "YAML (*.yaml *.yml)"
        )
        if path_str:
            self.load_file(Path(path_str))

    def _save_as(self) -> None:
        # self.current_path is None for a config that's never been saved anywhere yet (see
        # _create_default_config()) - suggest "cpgen-config-<callsign>.yaml" next to
        # USER_CONFIG_PATH then (the callsign from the "Allgemein" tab, the same one
        # cpgen.py's own CLI run and "Codeplugs generieren" would use), so several distinct
        # radios/operators don't all default to colliding on one bare "cpgen-config.yaml"
        # suggestion. Falls back to USER_CONFIG_PATH itself if the callsign is still blank.
        default_path = self.current_path
        if default_path is None:
            callsign = self.general_tab.callsign_edit.text().strip()
            default_path = (
                USER_CONFIG_PATH.parent / f"cpgen-config-{callsign}.yaml" if callsign else USER_CONFIG_PATH
            )
        path_str, _ = QFileDialog.getSaveFileName(
            self, tr("Konfigurationsdatei speichern unter"), str(default_path),
            "YAML (*.yaml *.yml)",
        )
        if path_str:
            self.current_path = Path(path_str)
            self._update_window_title()
            self.save_file()

    def load_file(self, path: Path, *, confirm: bool = True) -> None:
        """`confirm=False` (startup only, from __init__ - nothing unsaved to lose yet) skips
        _confirm_discard_before_opening(); every other caller (the "Konfiguration neu einlesen"/
        "Andere Datei öffnen…" menu actions, a "Zuletzt geöffnet" entry) uses the default."""
        if confirm and not self._confirm_discard_before_opening():
            return
        try:
            data = load_yaml(path)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not a crash
            QMessageBox.critical(self, tr("Fehler beim Laden"), f"{path}:\n{exc}")
            return
        data = self._check_structure(path, data)
        self.current_path = path
        self._update_window_title()
        self._populate(data)
        self._saved_snapshot = self.collect()
        if path.exists():
            self._add_recent_file(path)
        self.statusBar().showMessage(
            tr("Geladen: {path}").format(path=path) if path.exists()
            else tr("Neu (Datei existiert noch nicht): {path}").format(path=path)
        )
        self._request_background_replan()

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
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Unbekannte Konfigurationsbereiche"))
        box.setText(
            tr("{path} enthält Bereiche, die dieser Editor nicht kennt:\n\n  {unknown_list}").format(
                path=path, unknown_list="\n  ".join(unknown)
            )
            + "\n\n"
            + tr(
                "Beim Speichern würden sie sonst stillschweigend verloren gehen. Vor dem "
                "Entfernen wird die Originaldatei gesichert unter:\n\n  {backup_path}"
            ).format(backup_path=backup_path)
        )
        remove_btn = box.addButton(tr("Entfernen und fortfahren"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Abbrechen (Programm beenden)"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(remove_btn)
        box.exec()

        if box.clickedButton() is not remove_btn:
            sys.exit(1)

        backup_existing(path)
        return {key: value for key, value in data.items() if key in KNOWN_TOP_LEVEL_KEYS}

    def _populate(self, data: dict[str, Any]) -> None:
        # A different config file may have its own, different geoapi_world.api_key (or
        # none at all) - see _reset_geoapi_world_client()'s own docstring on why the cached
        # client can't just keep using whatever the FIRST-ever geocoding call this process
        # made built it from.
        _reset_geoapi_world_client()
        self.general_tab.set_values(data)
        self._apply_background_settings_from_form()
        import radiohorizon
        height_presets = radiohorizon.radio_antenna_height_presets(
            data.get("radiohorizon") or {}
        )
        device_horizon = _radiohorizon_device_defaults(data)
        self.device_defaults_tab.set_values(
            data.get("anytone") or {}, data.get("generic") or {}, device_horizon,
            height_presets,
        )
        self.zones_tab.set_values(data.get("zones") or {})
        self.contacts_tab.contacts_editor.set_values(data.get("contacts") or [])
        self.contacts_tab.set_receive_group_list_enabled(data.get("receive_group_list_enabled", True))
        self.talkgroups_tab.talkgroups_editor.set_values(data.get("talkgroups") or [])
        self.talkgroups_tab.set_default_talkgroup(data.get("default_talkgroup"))
        self.aprs_talkgroups_tab.aprs_talkgroups_editor.set_values(
            _normalize_aprs_talkgroups(data.get("aprs_talkgroups"))
        )
        self.manual_channels_tab.set_values(data.get("manual_channels") or [])
        self.codeplugs_tab.set_radio_height_presets(height_presets)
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
        data["generic"] = self.device_defaults_tab.generic_values()
        data["radiohorizon_device"] = self.device_defaults_tab.radiohorizon_device_values()
        zones = self.zones_tab.values()
        if zones:
            data["zones"] = zones
        contacts = self.contacts_tab.contacts_editor.values()
        if contacts:
            data["contacts"] = contacts
        data["receive_group_list_enabled"] = self.contacts_tab.receive_group_list_enabled()
        talkgroups = self.talkgroups_tab.talkgroups_editor.values()
        if talkgroups:
            data["talkgroups"] = talkgroups
        default_talkgroup = self.talkgroups_tab.default_talkgroup_value()
        if default_talkgroup is not None:
            data["default_talkgroup"] = default_talkgroup
        aprs_talkgroups = self.aprs_talkgroups_tab.aprs_talkgroups_editor.values()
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
            entry = self.codeplugs_tab._values_at(index)
            own_countries = (entry.get("zones") or {}).get("countries") or []
            if not (own_countries or global_countries):
                label = f"{str(entry.get('callsign') or '').strip() or '?'}-{str(entry.get('device_id') or '').strip() or '?'}"
                errors.append(
                    tr("Codeplug {label!r} hat keine Länder - weder in seiner eigenen "
                       "Zonen-Überschreibung noch global.").format(label=label)
                )
        return errors

    def save_file(self) -> bool:
        errors = self._countries_validation_errors()
        if errors:
            QMessageBox.warning(
                self,
                tr("Keine Länder konfiguriert"),
                tr(
                    "Jede Zonen-Definition (global oder je Codeplug) braucht mindestens ein Land "
                    "- ohne das wird beim Erzeugen gar nichts generiert:\n\n{errors}"
                ).format(errors="\n".join(errors)),
            )
            return False
        if self.current_path is None:
            self._save_as()
            return not self.is_dirty()
        data = self.collect()
        try:
            save_yaml(self.current_path, data)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not a crash
            QMessageBox.critical(self, tr("Fehler beim Speichern"), f"{self.current_path}:\n{exc}")
            return False
        self._saved_snapshot = data
        # A freshly typed token/key was just written to disk (see values()'s own
        # _resolve_secret()) - clear its field back to empty and let the hint label take
        # over again, exactly like reloading this same file would, so it doesn't linger
        # visible on screen now that it's "the stored one".
        self.general_tab.refresh_secret_fields(data)
        # A freshly saved geoapi_world.api_key must take effect for the REST of this
        # session too, not just after an app restart - see _reset_geoapi_world_client()'s
        # own docstring (the report that surfaced this): "Die neuen Token werden nicht
        # übernommen".
        _reset_geoapi_world_client()
        self._add_recent_file(self.current_path)
        self.statusBar().showMessage(
            tr("Gespeichert: {path} (vorherige Version als .bak gesichert)").format(path=self.current_path)
        )
        self._request_background_replan(only_if_changed=True)
        return True


class _GuiLogSink(io.TextIOBase):
    """Replaces sys.stdout/sys.stderr in the GUI process: whatever the shared generation code
    prints (cpgen.py's progress lines, warnings, ...) goes into the background log window's
    retained log instead of the terminal. A generation run still captures its own output first
    (contextlib.redirect_stdout) and only what is printed outside such a capture ends up here."""

    encoding = "utf-8"

    def __init__(self, level: str):
        super().__init__()
        self._level = level
        self._pending = ""
        self._lock = threading.Lock()

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return False

    def write(self, text: str) -> int:
        import radiohorizon_background

        with self._lock:
            self._pending += text
            *lines, self._pending = self._pending.split("\n")
        for line in lines:
            line = line.rstrip()
            if line:
                radiohorizon_background.append_external_log(line, self._level)
        return len(text)

    def flush(self) -> None:
        pass


def _install_gui_log_sink() -> None:
    """RULE (AGENTS.md): the GUI writes no log output to stdout/stderr. Set the environment
    variable CPGEN_CONSOLE_LOG=1 to keep console output for development."""
    if os.environ.get("CPGEN_CONSOLE_LOG"):
        return
    sys.stdout = _GuiLogSink("INFO")
    sys.stderr = _GuiLogSink("WARNING")


# Foreground work in the Radio Horizon sense: these stop the background planner while running
# (see _LowPriorityThread).
for _foreground_worker in (
    CodeplugChannelsWorker, RadioHorizonRepeaterWorker, RadioHorizonWorker, RadioHorizonZoneWorker,
    RadioHorizonHexGridWorker, RadioHorizonZoneCatalogWorker, GenerationWorker,
):
    _foreground_worker.HALTS_BACKGROUND = True


def _preload_heavy_modules() -> None:
    """numpy + numba (imported by radiohorizon) take 1-4 s to import and are needed while the
    main window is still being built. Importing them on a helper thread overlaps that
    disk/CPU time with widget construction; the main thread's own later `import` then finds
    them already loaded (or waits only for the remainder)."""
    try:
        import radiohorizon  # noqa: F401  (imports numpy and numba)
    except Exception:  # noqa: BLE001 - purely an optimization; the real import reports errors
        pass


def main() -> int:
    _install_gui_log_sink()
    threading.Thread(target=_preload_heavy_modules, name="preload-heavy-modules", daemon=True).start()
    app = QApplication(sys.argv)
    if APP_ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(APP_ICON_PATH)))
    # Must run before ANY widget that might call tr() is constructed - see
    # i18n.load_language_preference()'s own docstring.
    i18n.load_language_preference()
    # Kept as an explicit attribute (not just installEventFilter()'s own internal
    # registration) so the Python wrapper is guaranteed to outlive `app` for its own
    # lifetime - see _NestedScrollFilter's own docstring for what this fixes.
    app._nested_scroll_filter = _NestedScrollFilter(app)
    app.installEventFilter(app._nested_scroll_filter)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
