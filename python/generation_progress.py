"""Structured progress stays available when human-readable detail logging is disabled."""

from dataclasses import dataclass
from typing import Callable

import json


@dataclass(frozen=True)
class ZoneProgress:
    phase: str
    done: int = 0
    total: int = 0
    status: str = "running"
    codeplug: str = ""
    zone: str = ""
    zones_done: int = 0
    zones_total: int = 0
    zones_calculated: int = 0
    zone_calculation_seconds: float = 0.0
    cached_link_count: int = 0
    calculated_link_count: int = 0

    def to_json(self) -> str:
        return json.dumps(vars(self), ensure_ascii=False, separators=(",", ":"))


ProgressSink = Callable[[ZoneProgress], None]

# Human-readable label for each ZoneProgress.phase/emit() stage key - the single source of
# truth for both ZoneProgressWidget's own bar labels and radiohorizon_zones.py's log text,
# so the two can never drift apart into calling the same stage something different.
PHASE_LABELS: dict[str, str] = {
    "preparation": "Relais im Umkreis bestimmen",
    "jobs": "Rechenaufträge vorbereiten",
    "prewarm": "Ausbreitungsrechnung",
    "reachability": "Erreichbarkeitsprüfung",
}


# The PDF handbook step after the zones - deliberately not in PHASE_LABELS, which lists
# the per-zone radio-horizon stages (radiohorizon_zones.py emits each of those per zone).
PDF_PHASE = "pdf"
PDF_PHASE_LABEL = "PDF-Dokumentation"


def format_eta_duration(total_seconds: int) -> str:
    hours, remainder = divmod(max(0, total_seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours >= 24:
        # Seconds are noise at this length (the All-DOK precomputation runs for days).
        return f"{hours // 24} d {hours % 24} h"
    if hours:
        return f"{hours} h {minutes:02} min {seconds:02} s"
    if minutes:
        return f"{minutes} min {seconds:02} s"
    return f"{seconds} s"
