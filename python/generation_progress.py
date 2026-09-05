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
