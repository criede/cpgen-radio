"""Graphical editor for cpgen-config.yaml (PySide6).

Edits the raw YAML tree directly (a plain nested dict, loaded with yaml.safe_load) rather
than going through config.CpgenConfig - CpgenConfig.load() deep-merges the system and user
config files into one runtime view, which is the right shape for cpgen.py/cpgen-config's
own consumers but the wrong one for an editor: this tool edits exactly one file (either
SYSTEM_CONFIG_PATH or USER_CONFIG_PATH, picked via File -> Open) and must round-trip its
content faithfully, not a merged view of both.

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

import shutil
import sys
from pathlib import Path
from typing import Any

import yaml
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
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import repeaters
from config import CONFIG_FILENAME, SYSTEM_CONFIG_PATH, USER_CONFIG_PATH

COUNTRY_SUGGESTIONS = sorted(repeaters.COUNTRY_INFO)
BAND_SUGGESTIONS = [label for _low, _high, label in repeaters.BANDS]
MODE_SUGGESTIONS = ["FM", "DMR", "C4FM", "D-Star", "NXDN", "P25", "M17", "TETRA"]
NETWORK_SUGGESTIONS = sorted(repeaters.NETWORK_MODES)
MANUFACTURERS = ["Anytone", "OpenGD77"]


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


def save_yaml(path: Path, data: dict[str, Any]) -> None:
    """Write `data` to `path` as YAML, first copying any existing file content to
    "<name>.bak" alongside it (overwriting a previous backup - only the most recent
    pre-edit version is kept). This is the only safety net against PyYAML's lossy
    round-trip (see the module docstring) - not a full undo history."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copyfile(path, path.with_name(path.name + ".bak"))
    with path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(data, handle, allow_unicode=True, sort_keys=False)


# --------------------------------------------------------------------------------------
# Small reusable helpers
# --------------------------------------------------------------------------------------


def _prompt_value(parent: QWidget, title: str, label: str, suggestions: list[str], current: str = "") -> str | None:
    if suggestions:
        text, ok = QInputDialog.getItem(parent, title, label, suggestions, 0, editable=True)
    else:
        text, ok = QInputDialog.getText(parent, title, label, text=current)
    if not ok or not text.strip():
        return None
    return text.strip()


class StringListEditor(QWidget):
    """A QListWidget-like editor for a flat list[str] (countries, bands, modes, networks,
    callsigns, ...), with Add/Edit/Remove/Up/Down buttons. `suggestions` (if given)
    populates an editable combo box when adding/editing, instead of a plain text prompt."""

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

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        current = self.table.item(row, 0).text()
        value = _prompt_value(self, "Bearbeiten", self._add_label, self._suggestions, current)
        if value:
            self.table.item(row, 0).setText(value)

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)

    def _move(self, delta: int) -> None:
        row = self.table.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < self.table.rowCount()):
            return
        a, b = self.table.item(row, 0).text(), self.table.item(target, 0).text()
        self.table.item(row, 0).setText(b)
        self.table.item(target, 0).setText(a)
        self.table.setCurrentCell(target, 0)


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
    -> talkgroup ID)."""

    def __init__(self, key_suggestions: list[str] | None = None, key_label: str = "Netzwerk", parent=None):
        super().__init__(parent)
        self._key_suggestions = key_suggestions or []
        self._key_label = key_label

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels([key_label, "Talkgroup-ID"])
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

    def values(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for row in range(self.table.rowCount()):
            key_item = self.table.item(row, 0)
            value_item = self.table.item(row, 1)
            if not key_item or not key_item.text().strip():
                continue
            try:
                result[key_item.text().strip()] = int(value_item.text()) if value_item else 0
            except ValueError:
                continue
        return result

    def set_values(self, values: dict[str, Any]) -> None:
        self.table.setRowCount(0)
        for key, value in values.items():
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(str(key)))
            self.table.setItem(row, 1, QTableWidgetItem(str(value)))

    def _add(self) -> None:
        key = _prompt_value(self, "Hinzufügen", self._key_label, self._key_suggestions)
        if not key:
            return
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(key))
        self.table.setItem(row, 1, QTableWidgetItem("0"))

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)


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
        layout.addWidget(QLabel(
            "Rufzeichen: DMR-ID wird beim Erzeugen live bei radioid.net nachgeschlagen.\n"
            "DMR-ID: fester Eintrag ohne Nachschlagen, z.B. für ein Reflektor-Modul."
        ))
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _add_row(self, kind: str, value: str, name: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        combo = QComboBox()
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


class GeoZoneDialog(QDialog):
    """One geo_zones entry: name, mode (area/waypoints), radius_km, points (place-name
    strings or "lat, lon" pairs - order matters for "waypoints" mode, since each
    consecutive pair of points becomes one leg of the route), scan_list, roaming_zone."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Geo-Zone")
        self.name_edit = QLineEdit()
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["area", "waypoints"])
        self.radius_spin = QDoubleSpinBox()
        self.radius_spin.setRange(0, 10000)
        self.radius_spin.setValue(50)
        self.radius_spin.setSuffix(" km")
        self.points_editor = StringListEditor(add_label='Ort ("Stadt, Land") oder "lat, lon"')
        self.scan_list_check = QCheckBox("Scanliste erzeugen (AnyTone ScanList.CSV)")
        self.roaming_zone_check = QCheckBox("Roaming-Zone erzeugen (AnyTone RoamingZone.CSV)")

        form = QFormLayout()
        form.addRow("Name:", self.name_edit)
        form.addRow("Modus:", self.mode_combo)
        form.addRow("Radius:", self.radius_spin)
        form.addRow(self.scan_list_check)
        form.addRow(self.roaming_zone_check)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("Punkte (Reihenfolge zählt bei \"waypoints\"):"))
        layout.addWidget(self.points_editor)
        layout.addWidget(buttons)
        self.resize(640, 520)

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
        }

    def load(self, entry: dict[str, Any]) -> None:
        self.name_edit.setText(str(entry.get("name", "")))
        mode = str(entry.get("mode", "area"))
        if mode in ("area", "waypoints"):
            self.mode_combo.setCurrentText(mode)
        self.radius_spin.setValue(float(entry.get("radius_km", 50) or 0))
        self.scan_list_check.setChecked(bool(entry.get("scan_list", False)))
        self.roaming_zone_check.setChecked(bool(entry.get("roaming_zone", False)))
        rendered = []
        for point in entry.get("points") or []:
            if isinstance(point, (list, tuple)) and len(point) == 2:
                rendered.append(f"{point[0]}, {point[1]}")
            else:
                rendered.append(str(point))
        self.points_editor.set_values(rendered)


class GeoZonesEditor(QWidget):
    """List of geo_zones entries, each edited via GeoZoneDialog."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: list[dict[str, Any]] = []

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

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _refresh_row(self, row: int) -> None:
        entry = self._entries[row]
        self.table.setItem(row, 0, QTableWidgetItem(str(entry.get("name", ""))))
        self.table.setItem(row, 1, QTableWidgetItem(str(entry.get("mode", ""))))
        self.table.setItem(row, 2, QTableWidgetItem(str(entry.get("radius_km", ""))))
        self.table.setItem(row, 3, QTableWidgetItem(str(len(entry.get("points") or []))))

    def _add(self) -> None:
        dialog = GeoZoneDialog(self)
        if dialog.exec() == QDialog.Accepted:
            self._entries.append(dialog.to_dict())
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._refresh_row(row)

    def _edit(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        dialog = GeoZoneDialog(self)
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
        layout.addWidget(QLabel(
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
# Zones block (used both for the global "zones:" and each codeplug's own override)
# --------------------------------------------------------------------------------------


class ZonesEditor(QWidget):
    """One "zones:" block - see Codeplug.generate_zones()/the module docstring in
    codeplug.py for what each field does."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.countries_editor = StringListEditor(COUNTRY_SUGGESTIONS, "Land")
        self.bands_editor = StringListEditor(BAND_SUGGESTIONS, "Band")
        self.modes_editor = StringListEditor(MODE_SUGGESTIONS, "Modus")
        self.networks_editor = StringListEditor(NETWORK_SUGGESTIONS, "Netzwerk")

        self.split_zones_by_combo = QComboBox()
        self.split_zones_by_combo.addItems(["(keine)", "mode", "network"])

        self.max_channels_per_zone = OptionalInt(1, 100000)
        self.min_channels_to_split = OptionalInt(0, 100000)

        self.marine_check = QCheckBox("Marine (VHF)")
        self.pmr_check = QCheckBox("PMR446")
        self.freenet_check = QCheckBox("Freenet")
        self.lpd_check = QCheckBox("LPD433")

        self.geo_zones_editor = GeoZonesEditor()
        self.hotspot_zones_editor = HotspotZonesEditor()

        filter_box = QGroupBox("Filter - nur Relais einschließen, die hierauf passen (leer = alle)")
        filter_form = QFormLayout(filter_box)
        filter_form.addRow("Länder:", self.countries_editor)
        filter_form.addRow("Bänder:", self.bands_editor)
        filter_form.addRow("Modi:", self.modes_editor)
        filter_form.addRow("Netzwerke:", self.networks_editor)

        form = QFormLayout()
        form.addRow("Zonen zusätzlich aufteilen nach:", self.split_zones_by_combo)
        form.addRow("Max. Kanäle je Zone:", self.max_channels_per_zone)
        form.addRow("Min. Kanäle, ab denen aufgeteilt wird:", self.min_channels_to_split)

        license_free_box = QGroupBox("Lizenzfreie Zonen (Listen-only)")
        license_free_layout = QHBoxLayout(license_free_box)
        for cb in (self.marine_check, self.pmr_check, self.freenet_check, self.lpd_check):
            license_free_layout.addWidget(cb)
        license_free_layout.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(filter_box)
        layout.addLayout(form)
        layout.addWidget(license_free_box)
        layout.addWidget(QLabel("Geo-Zonen:"))
        layout.addWidget(self.geo_zones_editor)
        layout.addWidget(QLabel("Hotspot-Zonen:"))
        layout.addWidget(self.hotspot_zones_editor)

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
    "talkgroups:"."""

    def __init__(self, label: str, inner: QWidget, parent=None):
        super().__init__(parent)
        self.inner = inner
        self.checkbox = QCheckBox(label)
        self.checkbox.toggled.connect(inner.setEnabled)
        inner.setEnabled(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.checkbox)
        layout.addWidget(inner)

    def enabled(self) -> bool:
        return self.checkbox.isChecked()

    def set_enabled(self, value: bool) -> None:
        self.checkbox.setChecked(value)
        self.inner.setEnabled(value)


# --------------------------------------------------------------------------------------
# One codeplug entry
# --------------------------------------------------------------------------------------


class CodeplugWidget(QScrollArea):
    """Full form for one "codeplugs:" list entry."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        body = QWidget()
        self.setWidget(body)

        self.callsign_edit = QLineEdit()
        self.device_id_edit = QLineEdit()
        self.output_edit = QLineEdit()
        self.manufacturer_combo = QComboBox()
        self.manufacturer_combo.addItems(MANUFACTURERS)
        self.model_combo = QComboBox()
        self.manufacturer_combo.currentTextChanged.connect(self._refresh_models)

        self.aprs_ssid_edit = QLineEdit()
        self.aprs_symbol_table_edit = QLineEdit()
        self.aprs_symbol_code_edit = QLineEdit()
        self.aprs_talkgroups_editor = KeyValueEditor(NETWORK_SUGGESTIONS, "Netzwerk")
        self.dmr_id_edit = QLineEdit()
        self.dmr_id_edit.setPlaceholderText("leer = kleinste registrierte ID des Rufzeichens")

        self.countries_editor = StringListEditor(COUNTRY_SUGGESTIONS, "Land")

        # Anytone-specific backend overrides
        self.default_contact_name_edit = QLineEdit()
        self.default_contact_call_type_edit = QLineEdit()
        self.default_contact_id_edit = QLineEdit()
        self.aprs_digipeater_path_edit = QLineEdit()
        self.aprs_comment_edit = QLineEdit()
        self.latitude_edit = QLineEdit()
        self.longitude_edit = QLineEdit()

        # OpenGD77-specific backend override
        self.include_gps_columns_check = QCheckBox("APRS/Latitude/Longitude-Spalten in Channels.csv aufnehmen")

        self.anytone_group = QGroupBox("AnyTone-spezifische Einstellungen (überschreiben die gemeinsamen)")
        anytone_form = QFormLayout(self.anytone_group)
        anytone_form.addRow("Default-Kontaktname:", self.default_contact_name_edit)
        anytone_form.addRow("Default-Anrufart:", self.default_contact_call_type_edit)
        anytone_form.addRow("Default-Kontakt-ID:", self.default_contact_id_edit)
        anytone_form.addRow("APRS-Digipeater-Pfad:", self.aprs_digipeater_path_edit)
        anytone_form.addRow("APRS-Kommentar:", self.aprs_comment_edit)
        anytone_form.addRow("Breitengrad:", self.latitude_edit)
        anytone_form.addRow("Längengrad:", self.longitude_edit)

        self.opengd77_group = QGroupBox("OpenGD77-spezifische Einstellungen")
        opengd77_layout = QVBoxLayout(self.opengd77_group)
        opengd77_layout.addWidget(self.include_gps_columns_check)

        identity_form = QFormLayout()
        identity_form.addRow("Rufzeichen:", self.callsign_edit)
        identity_form.addRow("Geräte-ID:", self.device_id_edit)
        identity_form.addRow("Hersteller:", self.manufacturer_combo)
        identity_form.addRow("Modell:", self.model_combo)
        identity_form.addRow("Ausgabedatei (optional):", self.output_edit)
        identity_form.addRow("DMR-ID (optional):", self.dmr_id_edit)
        identity_form.addRow("APRS-SSID:", self.aprs_ssid_edit)
        identity_form.addRow("APRS-Symboltabelle:", self.aprs_symbol_table_edit)
        identity_form.addRow("APRS-Symbolcode:", self.aprs_symbol_code_edit)

        self.zones_override = OverridableSection("Eigene Zonen-Einstellung (statt der globalen)", ZonesEditor())
        self.contacts_override = OverridableSection("Eigene Kontaktliste (statt der globalen)", ContactsEditor())
        self.talkgroups_override = OverridableSection(
            "Eigene Talkgroup-Liste (statt der globalen)", TalkgroupsEditor()
        )
        self.default_talkgroup_edit = QLineEdit()
        self.default_talkgroup_edit.setPlaceholderText("leer = globaler Wert / Hersteller-Default")

        layout = QVBoxLayout(body)
        layout.addLayout(identity_form)
        layout.addWidget(QLabel("APRS-Talkgroups je Netzwerk (digitales APRS/GPS-Beacon):"))
        layout.addWidget(self.aprs_talkgroups_editor)
        layout.addWidget(QLabel("Länder, deren Relais-Daten für dieses Codeplug geladen werden:"))
        layout.addWidget(self.countries_editor)
        layout.addWidget(self.anytone_group)
        layout.addWidget(self.opengd77_group)
        layout.addWidget(QLabel("Default-Talkgroup (ID oder Name, überschreibt global):"))
        layout.addWidget(self.default_talkgroup_edit)
        layout.addWidget(self.zones_override)
        layout.addWidget(self.contacts_override)
        layout.addWidget(self.talkgroups_override)
        layout.addStretch(1)

        self._refresh_models(self.manufacturer_combo.currentText())

    def _refresh_models(self, manufacturer: str) -> None:
        current = self.model_combo.currentText()
        self.model_combo.clear()
        models = _anytone_models() if manufacturer == "Anytone" else _opengd77_models()
        self.model_combo.addItems(models)
        if current in models:
            self.model_combo.setCurrentText(current)
        self.anytone_group.setVisible(manufacturer == "Anytone")
        self.opengd77_group.setVisible(manufacturer == "OpenGD77")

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
        if self.aprs_ssid_edit.text().strip():
            result["aprs_ssid"] = self.aprs_ssid_edit.text().strip()
        if self.aprs_symbol_table_edit.text().strip():
            result["aprs_symbol_table"] = self.aprs_symbol_table_edit.text().strip()
        if self.aprs_symbol_code_edit.text().strip():
            result["aprs_symbol_code"] = self.aprs_symbol_code_edit.text().strip()
        result["aprs_talkgroups"] = self.aprs_talkgroups_editor.values()
        if self.countries_editor.values():
            result["countries"] = self.countries_editor.values()

        if self.manufacturer_combo.currentText() == "Anytone":
            if self.default_contact_name_edit.text().strip():
                result["default_contact_name"] = self.default_contact_name_edit.text().strip()
            if self.default_contact_call_type_edit.text().strip():
                result["default_contact_call_type"] = self.default_contact_call_type_edit.text().strip()
            if self.default_contact_id_edit.text().strip():
                result["default_contact_id"] = self.default_contact_id_edit.text().strip()
            if self.aprs_digipeater_path_edit.text().strip():
                result["aprs_digipeater_path"] = self.aprs_digipeater_path_edit.text().strip()
            if self.aprs_comment_edit.text().strip():
                result["aprs_comment"] = self.aprs_comment_edit.text().strip()
            if self.latitude_edit.text().strip():
                try:
                    result["latitude"] = float(self.latitude_edit.text().strip())
                except ValueError:
                    pass
            if self.longitude_edit.text().strip():
                try:
                    result["longitude"] = float(self.longitude_edit.text().strip())
                except ValueError:
                    pass
        else:
            if self.include_gps_columns_check.isChecked():
                result["include_gps_columns"] = True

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
        self.aprs_ssid_edit.setText(str(entry.get("aprs_ssid", "")))
        self.aprs_symbol_table_edit.setText(str(entry.get("aprs_symbol_table", "")))
        self.aprs_symbol_code_edit.setText(str(entry.get("aprs_symbol_code", "")))
        self.aprs_talkgroups_editor.set_values(entry.get("aprs_talkgroups") or {})
        self.countries_editor.set_values(entry.get("countries") or [])

        self.default_contact_name_edit.setText(str(entry.get("default_contact_name", "")))
        self.default_contact_call_type_edit.setText(str(entry.get("default_contact_call_type", "")))
        self.default_contact_id_edit.setText(str(entry.get("default_contact_id", "")))
        self.aprs_digipeater_path_edit.setText(str(entry.get("aprs_digipeater_path", "")))
        self.aprs_comment_edit.setText(str(entry.get("aprs_comment", "")))
        self.latitude_edit.setText(str(entry.get("latitude", "")) if entry.get("latitude") is not None else "")
        self.longitude_edit.setText(str(entry.get("longitude", "")) if entry.get("longitude") is not None else "")
        self.include_gps_columns_check.setChecked(bool(entry.get("include_gps_columns", False)))

        default_talkgroup = entry.get("default_talkgroup")
        self.default_talkgroup_edit.setText(str(default_talkgroup) if default_talkgroup is not None else "")

        if "zones" in entry:
            self.zones_override.set_enabled(True)
            self.zones_override.inner.set_values(entry.get("zones") or {})
        if "contacts" in entry:
            self.contacts_override.set_enabled(True)
            self.contacts_override.inner.set_values(entry.get("contacts") or [])
        if "talkgroups" in entry:
            self.talkgroups_override.set_enabled(True)
            self.talkgroups_override.inner.set_values(entry.get("talkgroups") or [])


class CodeplugsEditor(QWidget):
    """QTabWidget of CodeplugWidget instances, one per "codeplugs:" entry, with Add/Remove."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self._remove_tab)

        add_btn = QPushButton("+ Neues Codeplug")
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


# --------------------------------------------------------------------------------------
# General settings tab
# --------------------------------------------------------------------------------------


class GeneralTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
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
        self.radioid_token_edit = QLineEdit()
        self.geoapi_world_key_edit = QLineEdit()

        form = QFormLayout(self)
        form.addRow("Rufzeichen (für API-Zugriffe):", self.callsign_edit)
        form.addRow("Kontakt-E-Mail (Fallback für User-Agent):", self.contact_email_edit)
        form.addRow("Cache-Verzeichnis:", cache_dir_row)
        form.addRow("Max. Cache-Alter:", self.max_cache_age_spin)
        form.addRow("HTTP-Timeout:", self.request_timeout_spin)
        form.addRow(QLabel("<b>repeaterbook.com</b>"))
        form.addRow("App-Token:", self.repeaterbook_token_edit)
        form.addRow("User-Agent (optional):", self.repeaterbook_user_agent_edit)
        form.addRow(QLabel("<b>radioid.net</b>"))
        form.addRow("API-Token (optional):", self.radioid_token_edit)
        form.addRow(QLabel("<b>geoapi.world</b> (Ortsnamen in geo_zones/OV-Frequenzen)"))
        form.addRow("API-Key (optional):", self.geoapi_world_key_edit)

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
        }
        repeaterbook = {}
        if self.repeaterbook_token_edit.text().strip():
            repeaterbook["api_token"] = self.repeaterbook_token_edit.text().strip()
        if self.repeaterbook_user_agent_edit.text().strip():
            repeaterbook["user_agent"] = self.repeaterbook_user_agent_edit.text().strip()
        if repeaterbook:
            result["repeaterbook"] = repeaterbook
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
        repeaterbook = data.get("repeaterbook") or {}
        self.repeaterbook_token_edit.setText(str(repeaterbook.get("api_token", "")))
        self.repeaterbook_user_agent_edit.setText(str(repeaterbook.get("user_agent", "")))
        radioid = data.get("radioid") or {}
        self.radioid_token_edit.setText(str(radioid.get("api_token", "")))
        geoapi_world = data.get("geoapi_world") or {}
        self.geoapi_world_key_edit.setText(str(geoapi_world.get("api_key", "")))


class DeviceDefaultsTab(QWidget):
    """Shared "anytone:"/"opengd77:" settings blocks - every "codeplugs:" entry of that
    manufacturer layers its own overrides onto these."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.countries_editor = StringListEditor(COUNTRY_SUGGESTIONS, "Land")
        self.default_contact_name_edit = QLineEdit()
        self.default_contact_call_type_edit = QLineEdit()
        self.default_contact_id_edit = QLineEdit()
        self.aprs_digipeater_path_edit = QLineEdit()
        self.aprs_comment_edit = QLineEdit()
        self.latitude_edit = QLineEdit()
        self.longitude_edit = QLineEdit()

        anytone_form = QFormLayout()
        anytone_form.addRow("Länder:", self.countries_editor)
        anytone_form.addRow("Default-Kontaktname:", self.default_contact_name_edit)
        anytone_form.addRow("Default-Anrufart:", self.default_contact_call_type_edit)
        anytone_form.addRow("Default-Kontakt-ID:", self.default_contact_id_edit)
        anytone_form.addRow("APRS-Digipeater-Pfad:", self.aprs_digipeater_path_edit)
        anytone_form.addRow("APRS-Kommentar:", self.aprs_comment_edit)
        anytone_form.addRow("Breitengrad:", self.latitude_edit)
        anytone_form.addRow("Längengrad:", self.longitude_edit)
        anytone_box = QGroupBox("AnyTone (gemeinsame Standardwerte)")
        anytone_box.setLayout(anytone_form)

        self.opengd77_countries_editor = StringListEditor(COUNTRY_SUGGESTIONS, "Land")
        self.include_gps_columns_check = QCheckBox("APRS/Latitude/Longitude-Spalten in Channels.csv aufnehmen")
        opengd77_layout = QVBoxLayout()
        opengd77_form = QFormLayout()
        opengd77_form.addRow("Länder:", self.opengd77_countries_editor)
        opengd77_layout.addLayout(opengd77_form)
        opengd77_layout.addWidget(self.include_gps_columns_check)
        opengd77_box = QGroupBox("OpenGD77 (gemeinsame Standardwerte)")
        opengd77_box.setLayout(opengd77_layout)

        layout = QVBoxLayout(self)
        layout.addWidget(anytone_box)
        layout.addWidget(opengd77_box)
        layout.addStretch(1)

    def anytone_values(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if self.countries_editor.values():
            result["countries"] = self.countries_editor.values()
        if self.default_contact_name_edit.text().strip():
            result["default_contact_name"] = self.default_contact_name_edit.text().strip()
        if self.default_contact_call_type_edit.text().strip():
            result["default_contact_call_type"] = self.default_contact_call_type_edit.text().strip()
        if self.default_contact_id_edit.text().strip():
            result["default_contact_id"] = self.default_contact_id_edit.text().strip()
        if self.aprs_digipeater_path_edit.text().strip():
            result["aprs_digipeater_path"] = self.aprs_digipeater_path_edit.text().strip()
        if self.aprs_comment_edit.text().strip():
            result["aprs_comment"] = self.aprs_comment_edit.text().strip()
        if self.latitude_edit.text().strip():
            try:
                result["latitude"] = float(self.latitude_edit.text().strip())
            except ValueError:
                pass
        if self.longitude_edit.text().strip():
            try:
                result["longitude"] = float(self.longitude_edit.text().strip())
            except ValueError:
                pass
        return result

    def opengd77_values(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if self.opengd77_countries_editor.values():
            result["countries"] = self.opengd77_countries_editor.values()
        if self.include_gps_columns_check.isChecked():
            result["include_gps_columns"] = True
        return result

    def set_values(self, anytone: dict[str, Any], opengd77: dict[str, Any]) -> None:
        self.countries_editor.set_values(anytone.get("countries") or [])
        self.default_contact_name_edit.setText(str(anytone.get("default_contact_name", "")))
        self.default_contact_call_type_edit.setText(str(anytone.get("default_contact_call_type", "")))
        self.default_contact_id_edit.setText(str(anytone.get("default_contact_id", "")))
        self.aprs_digipeater_path_edit.setText(str(anytone.get("aprs_digipeater_path", "")))
        self.aprs_comment_edit.setText(str(anytone.get("aprs_comment", "")))
        lat = anytone.get("latitude")
        lon = anytone.get("longitude")
        self.latitude_edit.setText(str(lat) if lat is not None else "")
        self.longitude_edit.setText(str(lon) if lon is not None else "")

        self.opengd77_countries_editor.set_values(opengd77.get("countries") or [])
        self.include_gps_columns_check.setChecked(bool(opengd77.get("include_gps_columns", False)))


class TalkgroupsTab(QWidget):
    """Global "talkgroups:" pin list plus "default_talkgroup"."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.talkgroups_editor = TalkgroupsEditor()
        self.default_talkgroup_edit = QLineEdit()
        self.default_talkgroup_edit.setPlaceholderText("leer = Hersteller-Default (z.B. AnyTones XLX/7)")

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Angepinnte Talkgroups (an den Anfang jeder DMRTalkGroups.CSV) - der Rest kommt live "
            "aus BrandMeisters globaler Talkgroup-Liste:"
        ))
        layout.addWidget(self.talkgroups_editor)
        layout.addWidget(QLabel("Default-Talkgroup (ID oder Name) für jeden digitalen Kanal:"))
        layout.addWidget(self.default_talkgroup_edit)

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
# Main window
# --------------------------------------------------------------------------------------


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("cpgen-config.yaml Editor")
        self.resize(1000, 800)
        self.current_path: Path | None = None

        self.general_tab = GeneralTab()
        self.device_defaults_tab = DeviceDefaultsTab()
        self.zones_tab = ZonesEditor()
        self.contacts_tab = ContactsEditor()
        self.talkgroups_tab = TalkgroupsTab()
        self.codeplugs_tab = CodeplugsEditor()

        tabs = QTabWidget()
        tabs.addTab(self.general_tab, "Allgemein")
        tabs.addTab(self.device_defaults_tab, "Geräte-Standardwerte")
        tabs.addTab(self.zones_tab, "Zonen (global)")
        tabs.addTab(self.contacts_tab, "Kontakte (global)")
        tabs.addTab(self.talkgroups_tab, "Talkgroups (global)")
        tabs.addTab(self.codeplugs_tab, "Codeplugs")
        self.setCentralWidget(tabs)

        self._build_menu()
        self.statusBar().showMessage("Keine Datei geladen.")

        if USER_CONFIG_PATH.exists():
            self.load_file(USER_CONFIG_PATH)
        else:
            self.current_path = USER_CONFIG_PATH

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu("&Datei")

        open_user = menu.addAction(f"&Benutzer-Konfiguration öffnen ({USER_CONFIG_PATH})")
        open_user.triggered.connect(lambda: self.load_file(USER_CONFIG_PATH))

        open_system = menu.addAction(f"&System-Konfiguration öffnen ({SYSTEM_CONFIG_PATH})")
        open_system.triggered.connect(lambda: self.load_file(SYSTEM_CONFIG_PATH))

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
        self.current_path = path
        self.general_tab.set_values(data)
        self.device_defaults_tab.set_values(data.get("anytone") or {}, data.get("opengd77") or {})
        self.zones_tab.set_values(data.get("zones") or {})
        self.contacts_tab.set_values(data.get("contacts") or [])
        self.talkgroups_tab.talkgroups_editor.set_values(data.get("talkgroups") or [])
        self.talkgroups_tab.set_default_talkgroup(data.get("default_talkgroup"))
        self.codeplugs_tab.set_values(data.get("codeplugs") or [])
        self.statusBar().showMessage(f"Geladen: {path}" if path.exists() else f"Neu (Datei existiert noch nicht): {path}")

    def collect(self) -> dict[str, Any]:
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
        codeplugs = self.codeplugs_tab.values()
        if codeplugs:
            data["codeplugs"] = codeplugs
        return data

    def save_file(self) -> None:
        if self.current_path is None:
            self._save_as()
            return
        data = self.collect()
        try:
            save_yaml(self.current_path, data)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not a crash
            QMessageBox.critical(self, "Fehler beim Speichern", f"{self.current_path}:\n{exc}")
            return
        self.statusBar().showMessage(f"Gespeichert: {self.current_path} (vorherige Version als .bak gesichert)")


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
