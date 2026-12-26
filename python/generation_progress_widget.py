"""One progress view for generation and channel-preview workers."""

import json
import math
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QGridLayout, QLabel, QProgressBar, QSizePolicy, QVBoxLayout, QWidget

from i18n import tr
from generation_progress import (
    CHECKING_COLOR, COMPUTING_COLOR, LINK_PHASES, PHASE_LABELS, STEP_PHASES, ZoneProgress,
    format_eta_duration, overall_eta_seconds,
)

# Monospace so the numeric columns (count/percent/ETA/elapsed/cache-hit-rate) actually line
# up vertically between the 5 phase rows - a proportional font left them ragged even once
# each value lived in its own QGridLayout column (explicitly requested: "die Angaben hinter
# dem Fortschrittsbalken sauber in Spalten sortieren").
def bar_style(color: str) -> str:
    """The one progress-bar style sheet. Owner: "balken gleich dick" - only the bars with a
    chunk color had a style sheet, and a styled QProgressBar fills its whole height while the
    native Windows one draws a thin line, so styled and native bars stood side by side."""
    return (
        "QProgressBar { border: 1px solid #b0b0b0; border-radius: 3px; text-align: center; }"
        f"QProgressBar::chunk {{ background-color: {color}; border-radius: 2px; }}"
    )


_MONOSPACE_FONT = QFont("Consolas")
_MONOSPACE_FONT.setStyleHint(QFont.StyleHint.Monospace)



# The run labels cpgen.py/radiohorizon_background.py put before a codeplug's name in their
# English logs ("FOREGROUND | DL9XMPL-HT1") - shown in the GUI language in the title.
_RUN_ORIGINS = {"FOREGROUND": "Vordergrund", "BACKGROUND": "Hintergrund"}


def _codeplug_title(label: str) -> str:
    origin, separator, name = label.partition(" | ")
    if separator and origin in _RUN_ORIGINS:
        return f"{tr(_RUN_ORIGINS[origin])} | {name}"
    return label

class ZoneProgressWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.title = QLabel(tr("Zonen werden vorbereitet …"))
        self.title.setWordWrap(True)
        layout.addWidget(self.title)

        grid = QGridLayout()
        # Compact: explicitly requested ("das ganze Fenster kompakter, weniger freier
        # Raum") - the label and its own progress bar now share one grid row instead of
        # each phase taking two full-width stacked widgets (label above, bar below).
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        self.bars: dict[str, QProgressBar] = {}
        self._count_labels: dict[str, QLabel] = {}
        self._percent_labels: dict[str, QLabel] = {}
        self._eta_labels: dict[str, QLabel] = {}
        self._elapsed_labels: dict[str, QLabel] = {}
        self._cache_labels: dict[str, QLabel] = {}
        self._row_widgets: dict[str, list[QWidget]] = {}
        rows = (("zones", "Zonen abgeschlossen"), *PHASE_LABELS.items(), *STEP_PHASES.items())
        for row, (key, label_text) in enumerate(rows):
            label = QLabel(tr(label_text))
            grid.addWidget(label, row, 0)

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setTextVisible(False)
            bar.setFixedHeight(14)
            bar.setStyleSheet(bar_style(CHECKING_COLOR))
            bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.bars[key] = bar
            grid.addWidget(bar, row, 1)

            count_label = self._numeric_label()
            grid.addWidget(count_label, row, 2)
            self._count_labels[key] = count_label

            percent_label = self._numeric_label()
            grid.addWidget(percent_label, row, 3)
            self._percent_labels[key] = percent_label

            eta_label = self._numeric_label(align_right=False)
            grid.addWidget(eta_label, row, 4)
            self._eta_labels[key] = eta_label

            elapsed_label = self._numeric_label(align_right=False)
            grid.addWidget(elapsed_label, row, 5)
            self._elapsed_labels[key] = elapsed_label

            cache_label = self._numeric_label(align_right=False)
            grid.addWidget(cache_label, row, 6)
            self._cache_labels[key] = cache_label
            self._row_widgets[key] = [label, bar, count_label, percent_label, eta_label, elapsed_label, cache_label]

        self.states: dict[str, str] = {}
        self.started: dict[str, float] = {}
        self._zones_cumulative_cached = 0
        self._zones_cumulative_calculated = 0
        self._reset_row("zones")
        for phase in PHASE_LABELS:
            self._reset_row(phase)
        # Only a real generation runs these steps; the channel preview shares this widget.
        for step in STEP_PHASES:
            self._reset_row(step)
            for widget in self._row_widgets[step]:
                widget.setVisible(False)
            self._cache_labels[step].setText("")

    @staticmethod
    def _numeric_label(align_right: bool = True) -> QLabel:
        label = QLabel()
        label.setFont(_MONOSPACE_FONT)
        label.setAlignment(
            (Qt.AlignmentFlag.AlignRight if align_right else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignVCenter
        )
        return label

    def _reset_row(self, phase: str) -> None:
        self._count_labels[phase].setText("0/0")
        self._percent_labels[phase].setText("0 %")
        self._eta_labels[phase].setText(tr("ETA —"))
        self._elapsed_labels[phase].setText("")
        self._cache_labels[phase].setText(self._cache_hit_rate_text(0, 0))

    def _eta(self, phase: str, done: int, total: int) -> str:
        if done >= total and total > 0:
            return format_eta_duration(0)
        if done <= 0 or total <= 0:
            return "—"
        elapsed = time.monotonic() - self.started.setdefault(phase, time.monotonic())
        return self._duration(elapsed * (total - done) / done)

    @staticmethod
    def _duration(remaining: float) -> str:
        seconds = math.ceil(max(0.0, remaining))
        return format_eta_duration(seconds)

    def _elapsed_text(self, phase: str) -> str:
        started = self.started.get(phase)
        if started is None:
            return ""
        return format_eta_duration(math.floor(time.monotonic() - started))

    def _overall_eta(self, event: ZoneProgress) -> str:
        remaining = overall_eta_seconds(event)
        return "—" if remaining is None else self._duration(remaining)

    def on_event(self, text: str) -> None:
        event = ZoneProgress(**json.loads(text))
        if event.phase in STEP_PHASES:
            # Not a zone event: leaves the "Zonen abgeschlossen" row alone.
            for widget in self._row_widgets[event.phase]:
                widget.setVisible(True)
            self.title.setText(f"{_codeplug_title(event.codeplug)} · {tr(STEP_PHASES[event.phase])}")
            self._set_phase(event.phase, event.done, event.total, event.status)
            self._cache_labels[event.phase].setText("")
            return
        if event.phase == "zones":
            self.started["zones"] = time.monotonic()
        if event.phase == "reachability" and event.status == "done":
            # A running total across every zone this widget has seen so far (a fresh
            # instance is built per build/preview run - see _ChannelCalculationLogDialog/
            # GenerationDialog - so this never needs an explicit "new build" reset), shown
            # on the "Zonen abgeschlossen" row: each zone's own reachability phase reports
            # its FINAL cached/calculated counts exactly once, in its own "done" event.
            self._zones_cumulative_cached += event.cached_link_count
            self._zones_cumulative_calculated += event.calculated_link_count
        overall = self.bars["zones"]
        overall.setRange(0, max(1, event.zones_total))
        overall.setValue(event.zones_done if event.zones_total else 1)
        if event.zones_total:
            self._count_labels["zones"].setText(f"{event.zones_done}/{event.zones_total}")
            self._percent_labels["zones"].setText(
                f"{100 * event.zones_done // event.zones_total} %"
            )
            self._eta_labels["zones"].setText(tr("ETA {eta}").format(eta=self._overall_eta(event)))
        else:
            self._count_labels["zones"].setText("0/0")
            self._percent_labels["zones"].setText("100 %")
            self._eta_labels["zones"].setText(tr("ETA 0 s · Keine Funkabdeckungsprüfung"))
        self._elapsed_labels["zones"].setText(self._elapsed_text("zones"))
        self._cache_labels["zones"].setText(
            self._cache_hit_rate_text(self._zones_cumulative_cached, self._zones_cumulative_calculated)
        )
        if event.phase == "zones" and not event.zones_total:
            self.title.setText(_codeplug_title(event.codeplug))
            for phase in PHASE_LABELS:
                self._set_phase(phase, 0, 0, "skipped")
        if event.phase == "zone":
            self.title.setText(f"{_codeplug_title(event.codeplug)} · {event.zone}")
            if event.status == "running":
                for phase in PHASE_LABELS:
                    self._set_phase(phase, 0, 0, "waiting")
            elif event.status == "error":
                self.finish(tr("Fehler / Abgebrochen"))
            return
        if event.phase in self.bars and event.phase != "zones":
            self._set_phase(
                event.phase, event.done, event.total, event.status,
                event.cached_link_count, event.calculated_link_count,
            )

    @staticmethod
    def _cache_hit_rate_text(cached_link_count: int, calculated_link_count: int) -> str:
        """Log-friendly cache hit ratio for a path-loss-cache-backed phase - deliberately a
        tiny local copy of radiohorizon_zones.cache_hit_summary()'s own formatting
        (including its "n/a (0/0)" zero-request state, shown from the very first event
        onward rather than only once a lookup has actually happened - a blank spot where a
        number is expected read as "missing", not "not yet available") rather than
        importing that (numpy/DEM-heavy) module just for this one function, same
        one-line-transform-isn't-worth-the-coupling reasoning _comparison_cache_slug()
        already uses in config_gui.py."""
        total = cached_link_count + calculated_link_count
        if total == 0:
            return tr("n/a (0/0)")
        return f"{100.0 * cached_link_count / total:.0f} % ({cached_link_count}/{total})"

    def _set_phase(
        self, phase: str, done: int, total: int, status: str,
        cached_link_count: int = 0, calculated_link_count: int = 0,
    ) -> None:
        bar = self.bars[phase]
        self.states[phase] = status
        if status == "waiting":
            self.started.pop(phase, None)
        else:
            self.started.setdefault(phase, time.monotonic())
        # "preparation" (pure repeater discovery, no cache lookups at all) always passes
        # 0/0 here, shown as a static "n/a" rather than a fabricated number - same as any
        # other phase before its own first real lookup. "prewarm" and
        # "reachability" all pass real counts: radiohorizon_zones.py's _prewarm_via_rust()
        # pre-checks each cell against its own already-loaded path-loss cache before
        # handing the (unfiltered) job to Rust, purely for this reporting - it never
        # changes which cells actually get submitted.
        self._cache_labels[phase].setText(self._cache_hit_rate_text(cached_link_count, calculated_link_count))
        if phase in LINK_PHASES:
            # Owner: green while links are really computed, blue while they only come from the cache.
            color = COMPUTING_COLOR if calculated_link_count > 0 else CHECKING_COLOR
            bar.setStyleSheet(bar_style(color))
        self._elapsed_labels[phase].setText(self._elapsed_text(phase))
        if status in ("cached", "skipped"):
            bar.setRange(0, 1)
            bar.setValue(1)
            self._count_labels[phase].setText("–")
            self._percent_labels[phase].setText("100 %")
            self._eta_labels[phase].setText(tr("Aus Cache") if status == "cached" else tr("Übersprungen"))
        elif status == "waiting":
            bar.setRange(0, 100)
            bar.setValue(0)
            self._count_labels[phase].setText("0/0")
            self._percent_labels[phase].setText("0 %")
            self._eta_labels[phase].setText(tr("Wartet"))
        elif status == "partial":
            if bar.maximum() == 0:
                bar.setRange(0, max(1, total))
                bar.setValue(done)
            self._count_labels[phase].setText(f"{done}/{total}" if total else "–")
            self._percent_labels[phase].setText(
                f"{100 * done // total} %" if total else "0 %"
            )
            self._eta_labels[phase].setText(tr("Unvollständig — Python übernimmt"))
        else:
            bar.setRange(0, total if total else (1 if status == "done" else 100))
            bar.setValue(done if total else (1 if status == "done" else 0))
            if total:
                self._count_labels[phase].setText(f"{done}/{total}")
                self._percent_labels[phase].setText(f"{100 * done // total} %")
                self._eta_labels[phase].setText(tr("ETA {eta}").format(eta=self._eta(phase, done, total)))
            elif status == "done":
                self._count_labels[phase].setText("–")
                self._percent_labels[phase].setText("100 %")
                self._eta_labels[phase].setText(tr("Fertig"))
            elif phase in STEP_PHASES:
                bar.setRange(0, 0)  # busy: running, amount unknown
                self._count_labels[phase].setText("–")
                self._percent_labels[phase].setText("")
                self._eta_labels[phase].setText(tr("Läuft …"))
            else:
                self._count_labels[phase].setText("0/0")
                self._percent_labels[phase].setText("0 %")
                self._eta_labels[phase].setText(tr("Wird vorbereitet …"))

    def finish(self, status: str) -> None:
        self.title.setText(f"{self.title.text()} — {status}")
        for phase, state in self.states.items():
            if state in ("waiting", "running"):
                bar = self.bars[phase]
                if bar.maximum() == 0:
                    bar.setRange(0, 100)
                    bar.setValue(0)
                self._eta_labels[phase].setText(status)
