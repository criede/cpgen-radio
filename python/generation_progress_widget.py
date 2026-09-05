"""One progress view for generation and channel-preview workers."""

import json
import math
import time

from PySide6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget

from generation_progress import ZoneProgress


class ZoneProgressWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("Zonen werden vorbereitet …")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.bars: dict[str, QProgressBar] = {}
        for key, label in (("zones", "Zonen abgeschlossen"), ("preparation", "Vorbereitung"),
                           ("prewarm1", "Prewarm 1"),
                           ("prewarm2", "Prewarm 2"), ("reachability", "Erreichbarkeitsprüfung")):
            layout.addWidget(QLabel(label))
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setFormat("0 % · ETA — · Wartet")
            self.bars[key] = bar
            layout.addWidget(bar)
        self.states: dict[str, str] = {}
        self.started: dict[str, float] = {}

    def _eta(self, phase: str, done: int, total: int) -> str:
        if done >= total and total > 0:
            return "0:00"
        if done <= 0 or total <= 0:
            return "—"
        elapsed = time.monotonic() - self.started.setdefault(phase, time.monotonic())
        return self._duration(elapsed * (total - done) / done)

    @staticmethod
    def _duration(remaining: float) -> str:
        seconds = math.ceil(max(0.0, remaining))
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"

    def _overall_eta(self, event: ZoneProgress) -> str:
        remaining = max(0, event.zones_total - event.zones_done)
        if not remaining:
            return "0:00"
        if not event.zones_calculated:
            return "—"
        return self._duration(event.zone_calculation_seconds / event.zones_calculated * remaining)

    def on_event(self, text: str) -> None:
        event = ZoneProgress(**json.loads(text))
        if event.phase == "zones":
            self.started["zones"] = time.monotonic()
        overall = self.bars["zones"]
        overall.setRange(0, max(1, event.zones_total))
        overall.setValue(event.zones_done if event.zones_total else 1)
        overall.setFormat(f"{event.zones_done}/{event.zones_total} · %p % · ETA "
                          f"{self._overall_eta(event)}"
                          if event.zones_total else "0/0 · 100 % · ETA 0:00 · Keine Funkabdeckungsprüfung")
        if event.phase == "zones" and not event.zones_total:
            self.title.setText(event.codeplug)
            for phase in ("preparation", "prewarm1", "prewarm2", "reachability"):
                self._set_phase(phase, 0, 0, "skipped")
        if event.phase == "zone":
            self.title.setText(f"{event.codeplug} · {event.zone}")
            if event.status == "running":
                for phase in ("preparation", "prewarm1", "prewarm2", "reachability"):
                    self._set_phase(phase, 0, 0, "waiting")
            elif event.status == "error":
                self.finish("Fehler / Abgebrochen")
            return
        if event.phase in self.bars and event.phase != "zones":
            self._set_phase(event.phase, event.done, event.total, event.status)

    def _set_phase(self, phase: str, done: int, total: int, status: str) -> None:
        bar = self.bars[phase]
        self.states[phase] = status
        if status == "waiting":
            self.started.pop(phase, None)
        else:
            self.started.setdefault(phase, time.monotonic())
        if status in ("cached", "skipped"):
            bar.setRange(0, 1)
            bar.setValue(1)
            bar.setFormat("100 % · ETA 0:00 · " + ("Aus Cache" if status == "cached" else "Übersprungen"))
        elif status == "waiting":
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setFormat("0 % · ETA — · Wartet")
        elif status == "partial":
            if bar.maximum() == 0:
                bar.setRange(0, max(1, total))
                bar.setValue(done)
            bar.setFormat("%p % · ETA — · Unvollständig — Python übernimmt")
        else:
            bar.setRange(0, total if total else (1 if status == "done" else 100))
            bar.setValue(done if total else (1 if status == "done" else 0))
            bar.setFormat(f"{done}/{total} · %p % · ETA {self._eta(phase, done, total)}" if total else
                          ("100 % · ETA 0:00 · Fertig" if status == "done" else
                           "0 % · ETA — · Wird vorbereitet …"))

    def finish(self, status: str) -> None:
        self.title.setText(f"{self.title.text()} — {status}")
        for phase, state in self.states.items():
            if state in ("waiting", "running"):
                bar = self.bars[phase]
                if bar.maximum() == 0:
                    bar.setRange(0, 100)
                    bar.setValue(0)
                bar.setFormat(f"%p % · ETA — · {status}")
