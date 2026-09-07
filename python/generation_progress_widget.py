"""One progress view for generation and channel-preview workers."""

import json
import math
import time

from PySide6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget

from generation_progress import PHASE_LABELS, ZoneProgress, format_eta_duration


class ZoneProgressWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("Zonen werden vorbereitet …")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.bars: dict[str, QProgressBar] = {}
        for key, label in (("zones", "Zonen abgeschlossen"), *PHASE_LABELS.items()):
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
            return format_eta_duration(0)
        if done <= 0 or total <= 0:
            return "—"
        elapsed = time.monotonic() - self.started.setdefault(phase, time.monotonic())
        return self._duration(elapsed * (total - done) / done)

    @staticmethod
    def _duration(remaining: float) -> str:
        seconds = math.ceil(max(0.0, remaining))
        return format_eta_duration(seconds)

    def _overall_eta(self, event: ZoneProgress) -> str:
        remaining = max(0, event.zones_total - event.zones_done)
        if not remaining:
            return format_eta_duration(0)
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
                          if event.zones_total else "0/0 · 100 % · ETA 0 s · Keine Funkabdeckungsprüfung")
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
            self._set_phase(
                event.phase, event.done, event.total, event.status,
                event.cached_link_count, event.calculated_link_count,
            )

    @staticmethod
    def _cache_hit_rate_text(cached_link_count: int, calculated_link_count: int) -> str:
        """Log-friendly cache hit ratio for the path-loss lookups behind the "reachability"
        bar - deliberately a tiny local copy of radiohorizon_zones.cache_hit_summary()'s own
        formatting (including its "n/a (0/0)" zero-request state, shown from the very first
        reachability event onward rather than only once a lookup has actually happened - a
        blank spot where a number is expected read as "missing", not "not yet available")
        rather than importing that (numpy/DEM-heavy) module just for this one function, same
        one-line-transform-isn't-worth-the-coupling reasoning _comparison_cache_slug()
        already uses in config_gui.py."""
        total = cached_link_count + calculated_link_count
        rate = "n/a (0/0)" if total == 0 else f"{100.0 * cached_link_count / total:.0f} % ({cached_link_count}/{total})"
        return f" · Cache-Hitrate {rate}"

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
        if status in ("cached", "skipped"):
            bar.setRange(0, 1)
            bar.setValue(1)
            bar.setFormat("100 % · ETA 0 s · " + ("Aus Cache" if status == "cached" else "Übersprungen"))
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
            cache_hit_rate = (
                self._cache_hit_rate_text(cached_link_count, calculated_link_count)
                if phase == "reachability" else ""
            )
            bar.setFormat(f"{done}/{total} · %p % · ETA {self._eta(phase, done, total)}{cache_hit_rate}" if total else
                          ("100 % · ETA 0 s · Fertig" if status == "done" else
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
