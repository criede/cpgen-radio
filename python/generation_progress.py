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
# Owner: the background button stood on "Zone 57/57" for half an hour while every country cut
# for capacity was tried again whole - each try a full zone build, minutes each, unreported.
CAPACITY_PHASE = "capacity"
CAPACITY_PHASE_LABEL = "Gekürzte Länder erneut probieren"
# Owner, window at "57/57 100 %" with the run going on for minutes: "gehts hier noch weiter
# oder ist der fertig?" - the channel/zone build and the live lookups were not reported.
BUILD_PHASE = "build"
CONTACTS_PHASE = "contacts"
# Steps after the zones, in run order: each has its own bar, and leaves the zone rows alone.
# One without a total (build, contacts) shows a busy bar.
STEP_PHASES: dict[str, str] = {
    BUILD_PHASE: "Kanäle und Zonen bauen",
    CAPACITY_PHASE: CAPACITY_PHASE_LABEL,
    CONTACTS_PHASE: "Kontakte und Talkgroups abfragen",
    PDF_PHASE: PDF_PHASE_LABEL,
}


# Owner: a progress bar shows whether links are really computed or only checked in the cache.
COMPUTING_COLOR = "#2e9e4f"
CHECKING_COLOR = "#3a7bd5"
LINK_PHASES = ("prewarm", "reachability")


def is_computing(event: ZoneProgress) -> bool:
    """Whether this event's phase is computing path losses itself, not only finding them in
    the cache (its calculated_link_count, counted by Rust or Python while it runs)."""
    return event.phase in LINK_PHASES and event.status == "running" and event.calculated_link_count > 0


def overall_eta_seconds(event: ZoneProgress) -> float | None:
    """Seconds until every zone of the run is done, at the rate of the zones computed so far;
    None before the first computed zone."""
    remaining = max(0, event.zones_total - event.zones_done)
    if not remaining:
        return 0.0
    if not event.zones_calculated:
        return None
    return event.zone_calculation_seconds / event.zones_calculated * remaining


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
