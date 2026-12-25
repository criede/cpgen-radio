"""Business radio (Betriebsfunk, Germany): the known frequencies of data/betriebsfunk-de.yaml
and the user's rows for them (DECISIONS #624).

The config keeps one row per channel the user switched on or added (`business_radio:
frequencies:`); a row with an `id` refers to a known frequency of the catalog, a row without
one is the user's own. codeplug._build_business_radio_zone() turns the active rows into one
zone. Nothing here may put a business radio channel into a scan list (DECISIONS #617).
"""

from __future__ import annotations

import copy
import functools
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(getattr(sys, "_MEIPASS", None) or (Path(__file__).resolve().parent.parent / "data")) / "betriebsfunk-de.yaml"

# ERP is referenced to a half-wave dipole (2.15 dBi): TX power at the radio = ERP + 2.15 dB
# - antenna gain (dBi) + cable loss (dB).
DIPOLE_GAIN_DBI = 2.15
MODES = ("FM", "DMR")


@dataclass(frozen=True)
class KnownFrequency:
    """One known channel: a frequency (pair) of one catalog group, in one mode."""

    id: str
    group: str
    section: str
    title: str
    rx: float
    tx: float
    mode: str
    bandwidth_khz: float
    max_erp_w: float | None
    until: str
    note: str
    transmit_possible: bool
    default_name: str


@dataclass(frozen=True)
class Catalog:
    source: str
    edition: str
    retrieved: str
    url: str
    frequencies: tuple[KnownFrequency, ...]

    def by_id(self) -> dict[str, KnownFrequency]:
        return {frequency.id: frequency for frequency in self.frequencies}

    def source_line(self) -> tuple[str, str, str]:
        """(source, edition, retrieved) - the GUI shows "VVnömL, Stand April 2025, abgerufen
        25.12.2026" (owner)."""
        return self.source, self.edition, self.retrieved


@dataclass(frozen=True)
class BusinessChannel:
    """One active row, resolved against the catalog: what the zone builder needs."""

    name: str
    rx: float
    tx: float
    mode: str
    transmit: bool
    bandwidth_khz: float
    max_erp_w: float | None
    ctcss_rx: float | None = None
    ctcss_tx: float | None = None
    color_code: int | None = None
    slot: int | None = None
    contact: int | None = None
    known_id: str = ""
    dcs_rx: str | None = None  # "023N" / "023I" (dcs_code())
    dcs_tx: str | None = None


def frequency_id(group: str, rx: float, tx: float, mode: str) -> str:
    return f"{group}|{rx:.5f}|{tx:.5f}|{mode}"


_DCS = re.compile(r"D?([0-7]{3})([NI])")


def dcs_code(value: Any) -> str | None:
    """A DCS code as "023N" (normal) or "023I" (inverted): three octal digits, the form
    OpenGD77's CSV writes with a leading "D" (OpenGD77 CPS CSV guide: "DnnnN or DnnnI").
    None for anything else."""
    match = _DCS.fullmatch(str(value or "").strip().upper())
    return f"{match.group(1)}{match.group(2)}" if match else None


def _slot(value: Any) -> int | None:
    slot = _optional(value, int)
    return slot if slot in (1, 2) else None


def _name(group: str, label: str, rx: float) -> str:
    if group == "marine":
        import license_free

        return license_free.MARINE_CHANNEL_NAMES.get(label, f"SEE{label}")
    return "BF" + f"{rx:.5f}".rstrip("0").rstrip(".")


@functools.lru_cache(maxsize=2)
def load_catalog(path: Path = DEFAULT_PATH) -> Catalog:
    import yaml

    import license_free

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    frequencies: list[KnownFrequency] = []
    for group in data.get("groups") or []:
        group_id = str(group["id"])
        pairs: list[tuple[str, float, float]] = []
        if group.get("source") == "license_free.MARINE_CHANNELS":
            pairs = [(label, frequency, frequency) for label, frequency in license_free.MARINE_CHANNELS]
        pairs += [("", float(value), float(value)) for value in group.get("simplex") or []]
        pairs += [("", float(rx), float(tx)) for rx, tx in group.get("duplex") or []]
        erp = group.get("max_erp_w")
        for mode in group.get("modes") or ["FM"]:
            for label, rx, tx in pairs:
                frequencies.append(KnownFrequency(
                    id=frequency_id(group_id, rx, tx, str(mode)), group=group_id,
                    section=str(group.get("section") or ""), title=str(group.get("title") or ""),
                    rx=rx, tx=tx, mode=str(mode), bandwidth_khz=float(group.get("bandwidth_khz") or 12.5),
                    max_erp_w=float(erp) if erp is not None else None,
                    until=str(group.get("until") or ""), note=str(group.get("note") or ""),
                    transmit_possible=bool(group.get("transmit", True)),
                    default_name=_name(group_id, label, rx),
                ))
    return Catalog(
        source=str(data.get("source") or ""), edition=str(data.get("edition") or ""),
        retrieved=str(data.get("retrieved") or ""), url=str(data.get("url") or ""),
        frequencies=tuple(frequencies),
    )


def max_tx_power_w(max_erp_w: float, antenna_gain_dbi: float = 0.0, cable_loss_db: float = 0.0) -> float:
    """Highest power at the radio's socket that keeps the entry's ERP limit (owner: "Erlaubte
    Leistungen beachten ... konfigurierten Antennengewinn")."""
    return max_erp_w * math.pow(10.0, (DIPOLE_GAIN_DBI - antenna_gain_dbi + cable_loss_db) / 10.0)


def _optional(value: Any, kind):
    if value is None or value == "":
        return None
    try:
        return kind(value)
    except (TypeError, ValueError):
        return None


def resolve_rows(rows: list[dict[str, Any]], catalog: Catalog | None = None) -> list[BusinessChannel]:
    """The active rows as channels. A known row takes frequency, mode, bandwidth and ERP
    from the catalog (an edited copy of the file must not move a channel elsewhere), a
    user row its own; a known frequency that cannot transmit (marine) never does."""
    catalog = catalog or load_catalog()
    known = catalog.by_id()
    channels: list[BusinessChannel] = []
    for row in rows or []:
        if not isinstance(row, dict) or not row.get("active"):
            continue
        entry = known.get(str(row.get("id") or ""))
        if row.get("id") and entry is None:
            continue  # a frequency dropped from the catalog
        if entry is not None:
            rx, tx, mode = entry.rx, entry.tx, entry.mode
            bandwidth, erp = entry.bandwidth_khz, entry.max_erp_w
            transmit = bool(row.get("transmit")) and entry.transmit_possible
            name = str(row.get("name") or entry.default_name)
        else:
            rx = _optional(row.get("rx"), float)
            tx = _optional(row.get("tx"), float) or rx
            mode = str(row.get("mode") or "FM").upper()
            if rx is None or tx is None or mode not in MODES:
                continue
            bandwidth = _optional(row.get("bandwidth_khz"), float) or 12.5
            erp = _optional(row.get("max_erp_w"), float)
            transmit = bool(row.get("transmit"))
            name = str(row.get("name") or _name("", "", rx))
        channels.append(BusinessChannel(
            name=name, rx=rx, tx=tx, mode=mode, transmit=transmit, bandwidth_khz=bandwidth,
            max_erp_w=erp, ctcss_rx=_optional(row.get("ctcss_rx"), float),
            ctcss_tx=_optional(row.get("ctcss_tx"), float),
            color_code=_optional(row.get("color_code"), int), slot=_slot(row.get("slot")),
            contact=_optional(row.get("contact"), int), known_id=entry.id if entry else "",
            dcs_rx=dcs_code(row.get("dcs_rx")), dcs_tx=dcs_code(row.get("dcs_tx")),
        ))
    return channels


def migrate_marine_rows(rows: list[dict[str, Any]], catalog: Catalog | None = None) -> list[dict[str, Any]]:
    """The marine group's channels as active, receive-only rows on top of `rows` - for a
    config that had the license-free marine zone on (owner: "Seefunkkanäle in den
    Betriebsfunk-Block"; config_tools.migrate_marine_to_business_radio())."""
    catalog = catalog or load_catalog()
    present = {str(row.get("id")) for row in rows if isinstance(row, dict)}
    added = [
        {"id": entry.id, "active": True, "transmit": False}
        for entry in catalog.frequencies
        if entry.group == "marine" and entry.id not in present
    ]
    return [dict(row) for row in rows] + added


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def migrate_marine_config(data: dict[str, Any]) -> dict[str, Any] | None:
    """`data` with every license-free marine zone flag (`zones: marine:`) turned into active,
    receive-only marine rows of the business radio block, or None when there is none (owner
    2026-12-25: marine VHF moves from the license-free zones into business radio). The global
    flag fills the global rows; a codeplug's own flag fills its own override (a copy of the
    global rows when it had none). Enables business radio: marine rows never transmit, so
    the switch only keeps showing what the user already had. Pure: the config loader applies
    it in memory, the GUI writes it on the next save (never MCP, DECISIONS #627)."""
    def has_marine(zones: Any) -> bool:
        return isinstance(zones, dict) and ("marine" in zones or "marine_scan_list" in zones)

    entries = [e for e in data.get("codeplugs") or [] if isinstance(e, dict)]
    if not has_marine(data.get("zones")) and not any(has_marine(e.get("zones")) for e in entries):
        return None
    new = copy.deepcopy(data)
    block = _mapping(new.get("business_radio"))
    new["business_radio"] = block
    global_rows = [r for r in block.get("frequencies") or [] if isinstance(r, dict)]
    enabled = bool(block.get("enabled"))
    zones = _mapping(new.get("zones"))
    global_marine = bool(zones.pop("marine", False))
    zones.pop("marine_scan_list", None)
    if global_marine:
        global_rows = migrate_marine_rows(global_rows)
        enabled = True
    block["frequencies"] = global_rows
    for entry in new.get("codeplugs") or []:
        own_zones = entry.get("zones") if isinstance(entry, dict) else None
        if not isinstance(own_zones, dict) or not has_marine(own_zones):
            continue
        marine = own_zones.pop("marine", None)
        own_zones.pop("marine_scan_list", None)
        if marine is None or bool(marine) == global_marine:
            continue
        own = _mapping(entry.get("business_radio"))
        own_rows = own.get("frequencies")
        source = own_rows if isinstance(own_rows, list) else global_rows
        rows = [r for r in source if isinstance(r, dict)]
        if marine:
            rows = migrate_marine_rows(rows)
            enabled = True
        else:
            rows = [r for r in rows if not str(r.get("id") or "").startswith("marine|")]
        entry["business_radio"] = {**own, "frequencies": rows}
    block["enabled"] = enabled
    return new
