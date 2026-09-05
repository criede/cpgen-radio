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

    def to_json(self) -> str:
        return json.dumps(vars(self), ensure_ascii=False, separators=(",", ":"))


ProgressSink = Callable[[ZoneProgress], None]


def format_eta_duration(total_seconds: int) -> str:
    hours, remainder = divmod(max(0, total_seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours} h {minutes:02} min {seconds:02} s"
    if minutes:
        return f"{minutes} min {seconds:02} s"
    return f"{seconds} s"
