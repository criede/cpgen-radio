"""Structured device-limit usage, diagnosis and provenance of a built codeplug.

cpgen._check_device_limits() renders its refusal messages from limit_usages(), so the hard
check, the recommendations (codeplug_advisor.py), the MCP tools and the GUI all read the same
numbers - one definition of "used" and "allowed" per limit. Nothing here changes a codeplug.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from codeplug import (
    CALL_APRS_ZONE_NAME_MARKER,
    COUNTRY_ZONE_NAME_MARKER,
    GEO_ZONE_NAME_MARKER,
    HOTSPOT_ZONE_NAME_MARKER,
    LICENSE_FREE_ZONE_NAME_MARKER,
    MANUAL_CHANNELS_ZONE_NAME_MARKER,
    OV_ZONE_NAME_MARKER,
    SCAN_LIST_NAME_MARKER,
    is_roaming_channel,
)

# Limit keys in the order cpgen._check_device_limits() has always reported them.
LIMIT_KEYS = (
    "channels", "zones", "channels_per_zone", "contacts", "radio_alias",
    "roaming_channels", "roaming_channels_per_zone", "roaming_zones", "gps_roaming_zones",
    "channels_per_roaming_zone", "scan_list_channels", "scan_lists",
)


def capacity_country_stats(codeplug: Any) -> dict[str, list[str]]:
    """The countries the channel memory cut (Codeplug.capacity_reduced_countries/_dropped_)
    for the stats of the snapshot and of the live preview."""
    return {
        "capacity_reduced_countries": list(getattr(codeplug, "capacity_reduced_countries", [])),
        "capacity_dropped_countries": list(getattr(codeplug, "capacity_dropped_countries", [])),
    }


def named_sizes(items: Any, size: Any) -> list[list[Any]]:
    """[[name, size], ...] of every zone/roaming zone/scan list, largest first - stored in the
    capacity stats so the overview's tooltips list all of them, not only the largest (owner:
    "Alle Zonen, nicht nur die größte angeben. So bei allen Limits analog")."""
    return sorted(([item.name, size(item)] for item in items), key=lambda row: (-row[1], row[0]))


@dataclass(frozen=True)
class LimitUsage:
    """One device limit and how much of it a codeplug uses. `scope` is "" for a whole-codeplug
    limit, else the zone/roaming zone/scan list it is about. A per-item limit (channels per
    zone, ...) has one row per item over the limit plus one row for the largest item, so the
    headroom of every limit is visible even when nothing is exceeded."""

    key: str
    used: int
    maximum: int
    scope: str = ""
    largest: bool = False

    @property
    def over(self) -> bool:
        return self.used > self.maximum

    @property
    def percent(self) -> float:
        return 100.0 * self.used / self.maximum if self.maximum else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "over": self.over, "percent": round(self.percent, 1)}


def hytera_roaming_members(zone) -> list:
    """A Hytera roaming zone's real Roam-List members: the zone's own BrandMeister DMR
    channels (or its already-truncated roaming selection) - see hytera.py."""
    if zone.roaming_channels is not None:
        return list(zone.roaming_channels)
    return [channel for channel in zone.channels if is_roaming_channel(channel)]


def _per_item(key: str, maximum: int, items: list[tuple[str, int]]) -> list[LimitUsage]:
    rows = [LimitUsage(key, used, maximum, name) for name, used in items if used > maximum]
    if items:
        name, used = max(items, key=lambda item: item[1])
        rows.append(LimitUsage(key, used, maximum, name, largest=True))
    return rows


def limit_usages(codeplug, model) -> list[LimitUsage]:
    """Every device limit `model` declares, measured on the fully built `codeplug` (after the
    manufacturer builder ran - built_scan_lists is only final then). A capability a model
    doesn't declare (roaming, scan lists, ...) is read via getattr and simply absent."""
    rows: list[LimitUsage] = [
        LimitUsage("channels", len(codeplug.channels), model.max_channels),
        LimitUsage("zones", len(codeplug.zones), model.max_zones),
    ]
    # Every manufacturer (owner, DECISIONS #641): OpenGD77 used to cut an oversized zone at
    # CSV-write time instead, silently dropping its channels.
    rows += _per_item(
        "channels_per_zone", model.max_channels_per_zone,
        [(zone.name, len(zone.channels)) for zone in codeplug.zones],
    )
    max_contacts = getattr(model, "max_contacts", None)
    if max_contacts is not None:
        rows.append(LimitUsage(
            "contacts", len(codeplug.resolved_talkgroups) + len(codeplug.resolved_contacts), max_contacts,
        ))
    alias_max = getattr(model, "radio_alias_max_length", None)
    if alias_max is not None:
        rows.append(LimitUsage("radio_alias", len(codeplug.name), alias_max, codeplug.name))
    max_roaming_channels = getattr(model, "max_roaming_channels", None)
    if max_roaming_channels is not None:
        rows.append(LimitUsage("roaming_channels", len(codeplug.roaming_channels), max_roaming_channels))
    max_roaming_per_zone = getattr(model, "max_roaming_channels_per_zone", None)
    if max_roaming_per_zone is not None:
        rows += _per_item(
            "roaming_channels_per_zone", max_roaming_per_zone,
            [(zone.name, len(zone.channel_indexes)) for zone in codeplug.roaming_zones],
        )
    max_roaming_zones = getattr(model, "max_roaming_zones", None)
    if max_roaming_zones is not None:
        rows.append(LimitUsage("roaming_zones", len(codeplug.roaming_zones), max_roaming_zones))
    max_gps = getattr(model, "max_gps_roaming_zones", None)
    if max_gps is not None:
        rows.append(LimitUsage("gps_roaming_zones", len(codeplug.gps_roaming_zones), max_gps))
    max_hytera_roaming = getattr(model, "max_channels_per_roaming_zone", None)
    if max_hytera_roaming is not None:
        rows += _per_item(
            "channels_per_roaming_zone", max_hytera_roaming,
            [(zone.name, len(hytera_roaming_members(zone))) for zone in codeplug.zones if zone.roaming_zone],
        )
    max_scan_channels = getattr(model, "max_scan_list_channels", None)
    if max_scan_channels is not None:
        rows += _per_item(
            "scan_list_channels", max_scan_channels,
            [(scan.name, len(scan.channels)) for scan in codeplug.built_scan_lists],
        )
    max_scan_lists = getattr(model, "max_scan_lists", None)
    if max_scan_lists is not None:
        rows.append(LimitUsage("scan_lists", len(codeplug.built_scan_lists), max_scan_lists))
    return rows


def violations(usages: list[LimitUsage]) -> list[LimitUsage]:
    """The rows that refuse generation (a per-item limit's "largest" summary row is a
    duplicate of an item row and never counted twice)."""
    return [row for row in usages if row.over and not row.largest]


def headroom(usages: list[LimitUsage]) -> list[LimitUsage]:
    """One row per limit: the whole-codeplug row, or a per-item limit's largest item."""
    return [row for row in usages if row.largest or row.key not in _PER_ITEM_KEYS]


_PER_ITEM_KEYS = frozenset({
    "channels_per_zone", "roaming_channels_per_zone", "channels_per_roaming_zone", "scan_list_channels",
})


def zone_kind(codeplug, zone_name: str) -> str:
    """What kind of zone a generated zone is, from the codeplug's own bookkeeping first and its
    name marker (codeplug.py's *_ZONE_NAME_MARKER) second."""
    if zone_name in codeplug.dok_voronoi_zone_points:
        return "dok"
    if zone_name in codeplug.dok_distrikt_zone_points:
        return "distrikt"
    name = zone_name.lstrip(SCAN_LIST_NAME_MARKER)
    for marker, kind in (
        (GEO_ZONE_NAME_MARKER, "geo"), (HOTSPOT_ZONE_NAME_MARKER, "hotspot"),
        (COUNTRY_ZONE_NAME_MARKER, "country"), (LICENSE_FREE_ZONE_NAME_MARKER, "license_free"),
        (CALL_APRS_ZONE_NAME_MARKER, "call_aprs"), (MANUAL_CHANNELS_ZONE_NAME_MARKER, "manual"),
        (OV_ZONE_NAME_MARKER, "ov"),
    ):
        if name.startswith(marker):
            return kind
    return "other"


@dataclass
class ZoneContribution:
    name: str
    kind: str
    channels: int
    new_channels: int  # channels this zone is the first to use (a channel counts once)
    scan_list: bool = False
    roaming: bool = False


def zone_contributions(codeplug) -> list[ZoneContribution]:
    """Every zone with its channel count and the channels it adds first - the same counting
    cpgen._channel_overview() reports, as data."""
    counted: set[int] = set()
    rows = []
    scan_names = {scan.name for scan in codeplug.built_scan_lists}
    for zone in codeplug.zones:
        new = {id(channel) for channel in zone.channels} - counted
        counted |= new
        rows.append(ZoneContribution(
            zone.name, zone_kind(codeplug, zone.name), len(zone.channels), len(new),
            scan_list=zone.name in scan_names or bool(getattr(zone, "scan_channels", None)),
            roaming=bool(zone.roaming_zone),
        ))
    return rows


def zone_listing(codeplug) -> list[dict[str, Any]]:
    """Every generated zone in order, as data: kind, size, the channels it adds first, its
    flags and the countries and modes of its channels - the MCP's list_zones."""
    rows = []
    for row, zone in zip(zone_contributions(codeplug), codeplug.zones):
        rows.append({
            "index": len(rows), "name": row.name, "kind": row.kind, "channels": row.channels,
            "new_channels": row.new_channels, "scan_list": row.scan_list, "roaming": row.roaming,
            "gps_roaming": bool(getattr(zone, "gps_roaming_zone", False)),
            "countries": sorted({str(channel.repeater.country or "") for channel in zone.channels} - {""}),
            "modes": sorted({str(channel.mode) for channel in zone.channels}),
        })
    return rows


def zone_detail(codeplug, zone_name: str) -> dict[str, Any]:
    """One generated zone with every channel's properties - the MCP's get_zone."""
    for row in zone_listing(codeplug):
        if row["name"] == zone_name:
            zone = codeplug.zones[row["index"]]
            row["members"] = [{
                "name": channel.name, "callsign": channel.repeater.callsign, "mode": channel.mode,
                "network": channel.network, "rx_mhz": channel.repeater.rx_frequency,
                "tx_mhz": channel.repeater.tx_frequency, "country": channel.repeater.country,
                "city": getattr(channel.repeater, "city", None), "listen_only": channel.listen_only,
                "color_code": getattr(channel.repeater, "color_code", None),
                "sources": sorted(getattr(channel.repeater, "sources", None) or []),
            } for channel in zone.channels]
            return row
    raise KeyError(f"no generated zone named {zone_name!r}")


def _repeater_ids(channels) -> set[int]:
    """The repeaters behind `channels`. Simplex channels (calling and OV round-table
    frequencies, rx == tx) are in every zone and no repeater. By object, so a repeater's FM
    and DMR channels and the copies made per scan or roaming list count once."""
    return {id(c.repeater) for c in channels if c.repeater.rx_frequency != c.repeater.tx_frequency}


def zone_repeater_counts(codeplug, model) -> dict[str, Any]:
    """Repeaters per configured geo, DOK and Distrikt zone: "before" as matched (area, coverage
    check, DOK neighbours), "after" in the generated zones (split, shrunk, cut to the device),
    and how many of each a scan or roaming list could hold and does hold. Stored in the view
    snapshot, so the MCP's zone_repeaters answers without building (DECISIONS #687)."""
    def eligible(channels) -> dict[str, int]:
        return {
            "repeaters": len(_repeater_ids(channels)),
            "scan_eligible": len(_repeater_ids(
                c for c in channels if c.mode == "FM" and not c.listen_only and not c.business_radio)),
            "roaming_eligible": len(_repeater_ids(c for c in channels if is_roaming_channel(c))),
        }

    def scan_members(zone) -> list:
        return zone.scan_members() if zone.scan_list else []

    def roaming_members(zone) -> list:
        return hytera_roaming_members(zone) if zone.roaming_zone else []

    def after(zones) -> dict[str, int]:
        return {
            **eligible([channel for zone in zones for channel in zone.channels]),
            "in_scan_lists": len(_repeater_ids(c for zone in zones for c in scan_members(zone))),
            "in_roaming_lists": len(_repeater_ids(c for zone in zones for c in roaming_members(zone))),
        }

    built: dict[tuple[str, str], list] = {}
    for zone in codeplug.zones:
        if zone.content_key and not zone.calls_part:
            built.setdefault((zone_kind(codeplug, zone.name), zone.content_key), []).append(zone)
    rows = []
    for (kind, name), before in codeplug.zone_candidates.items():
        zones = built.get((kind, name), [])
        rows.append({
            "kind": kind, "name": name, "before": eligible(before), "after": after(zones),
            "generated_zones": [{
                "name": zone.name, "channels": len(zone.channels),
                "repeaters": len(_repeater_ids(zone.channels)),
                "scan_list": bool(zone.scan_list), "scan_list_channels": len(scan_members(zone)),
                "roaming": bool(zone.roaming_zone), "roaming_channels": len(roaming_members(zone)),
            } for zone in zones],
        })
    return {
        "limits": {
            "channels_per_zone": model.max_channels_per_zone,
            "scan_list_channels": getattr(model, "max_scan_list_channels", None),
            "roaming_channels_per_list": (getattr(model, "max_roaming_channels_per_zone", None)
                                          or getattr(model, "max_channels_per_roaming_zone", None)),
        },
        # Every repeater once, however many zones hold it - the rows count it per zone.
        "distinct": {
            "before": eligible([c for channels in codeplug.zone_candidates.values() for c in channels]),
            "after": after([zone for zones in built.values() for zone in zones]),
        },
        "zones": rows,
    }


@dataclass
class Diagnosis:
    codeplug: str
    model: str
    usages: list[LimitUsage]
    zones: list[ZoneContribution] = field(default_factory=list)
    unzoned_channels: int = 0

    @property
    def violations(self) -> list[LimitUsage]:
        return violations(self.usages)

    def by_kind(self) -> dict[str, dict[str, int]]:
        """Zones, channels and first-used channels per zone kind - where the load comes from."""
        result: dict[str, dict[str, int]] = {}
        for zone in self.zones:
            entry = result.setdefault(zone.kind, {"zones": 0, "channels": 0, "new_channels": 0})
            entry["zones"] += 1
            entry["channels"] += zone.channels
            entry["new_channels"] += zone.new_channels
        return result

    def as_dict(self, top_zones: int = 15) -> dict[str, Any]:
        biggest = sorted(self.zones, key=lambda zone: zone.new_channels, reverse=True)[:top_zones]
        return {
            "codeplug": self.codeplug,
            "model": self.model,
            "fits": not self.violations,
            "violations": [row.as_dict() for row in self.violations],
            "headroom": [row.as_dict() for row in headroom(self.usages)],
            "load_by_zone_kind": self.by_kind(),
            "biggest_zones": [asdict(zone) for zone in biggest],
            "zone_count": len(self.zones),
            "unzoned_channels": self.unzoned_channels,
        }


def diagnose(codeplug, model) -> Diagnosis:
    zones = zone_contributions(codeplug)
    counted = sum(zone.new_channels for zone in zones)
    return Diagnosis(
        codeplug.name, model.name, limit_usages(codeplug, model), zones,
        unzoned_channels=max(0, len(codeplug.channels) - counted),
    )


# --- provenance (T1) -----------------------------------------------------------------------

def repeater_key(repeater) -> tuple[str, float]:
    return (str(repeater.callsign or "").upper(), round(float(repeater.rx_frequency or 0.0), 5))


def _match(repeater, query: str) -> bool:
    text = query.strip().upper()
    return bool(text) and (str(repeater.callsign or "").upper() == text or text in str(repeater.callsign or "").upper())


def explain_repeater(codeplug, model, candidates: list, query: str) -> list[dict[str, Any]]:
    """Why a repeater is (or isn't) in this codeplug. `candidates` are every repeater the build
    looked at (cpgen.build_codeplug_channels(collect_all_repeaters=...)). One entry per matching
    repeater record: the zones holding its channels, or the reasons it was left out."""
    from codeplug import _filter_repeaters, repeater_supported_by_model

    filters = codeplug.zone_filters
    in_codeplug: dict[tuple[str, float], list[str]] = {}
    for zone in codeplug.zones:
        for channel in zone.channels:
            if _match(channel.repeater, query):
                in_codeplug.setdefault(repeater_key(channel.repeater), []).append(zone.name)
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, float]] = set()
    for zone in codeplug.zones:
        for channel in zone.channels:
            repeater = channel.repeater
            key = repeater_key(repeater)
            if key in seen or key not in in_codeplug:
                continue
            seen.add(key)
            results.append({
                "callsign": repeater.callsign, "rx_mhz": repeater.rx_frequency, "country": repeater.country,
                "included": True, "zones": sorted(set(in_codeplug[key])),
                "sources": sorted(repeater.sources), "modes": sorted(repeater.modes),
                "networks": sorted(repeater.networks),
            })
    for repeater in candidates:
        key = repeater_key(repeater)
        if key in seen or not _match(repeater, query):
            continue
        seen.add(key)
        reasons = []
        if not repeater_supported_by_model(model, repeater):
            reasons.append("outside the device's bands/frequency ranges or modes")
            optional_modes = {optional.mode: optional for optional in getattr(model, "optional_modes", ())}
            for optional in optional_modes.values():
                if optional.mode in repeater.modes and optional.mode not in model.modes:
                    off = optional_modes[optional.needs] if optional.needs and optional.needs not in model.modes else optional
                    reasons.append(
                        f"no {optional.mode} channel: {off.mode} is switched off for this codeplug "
                        f"({off.key}: true switches it on)")
        if not _filter_repeaters([repeater], filters.get("countries"), None, None, None):
            reasons.append("country not in 'countries'")
        if not _filter_repeaters([repeater], None, filters.get("bands"), None, None):
            reasons.append("band filtered out by 'bands'")
        if not _filter_repeaters([repeater], None, None, filters.get("modes"), None):
            reasons.append("mode filtered out by 'modes'")
        if not _filter_repeaters([repeater], None, None, None, filters.get("networks")):
            reasons.append("network filtered out by 'networks'")
        if str(repeater.callsign or "").upper() in {
            str(value).upper() for value in (filters.get("exclude_repeaters") or [])
        }:
            reasons.append("pinned 'never include' (exclude_repeaters)")
        if not reasons:
            reasons.append(
                "no zone covers it: outside every geo/DOK/Distrikt zone and its coverage, and not "
                "in an alphabetical country zone (country zones off, or the country was dropped "
                "for the channel limit)"
            )
        results.append({
            "callsign": repeater.callsign, "rx_mhz": repeater.rx_frequency, "country": repeater.country,
            "included": False, "reasons": reasons, "sources": sorted(repeater.sources),
            "modes": sorted(repeater.modes), "networks": sorted(repeater.networks),
        })
    return results


# --- generation diff (T2) ------------------------------------------------------------------

def _snapshot_channels(snapshot: dict[str, Any] | None) -> dict[tuple, dict[str, Any]]:
    rows = ((snapshot or {}).get("documentation") or {}).get("channels") or []
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = (str(row.get("callsign") or ""), str(row.get("mode") or ""), str(row.get("network") or ""),
               str(row.get("name") or ""))
        result[key] = row
    return result


_COMPARED_FIELDS = ("rx_frequency", "tx_frequency", "color_code", "ctcss_uplink", "ctcss_downlink")


def generation_diff(previous: dict[str, Any] | None, current: dict[str, Any]) -> dict[str, Any] | None:
    """What changed between two view snapshots of the same codeplug: channels added, removed
    and changed (frequency, colour code, tone). None when there is no previous snapshot.
    Shows changes from the live data as well as the user's own - the point of T2."""
    if not previous:
        return None
    old = _snapshot_channels(previous)
    new = _snapshot_channels(current)

    def label(row: dict[str, Any]) -> str:
        return f"{row.get('name')} ({row.get('callsign')} {row.get('rx_frequency')} {row.get('mode')})"

    added = [label(new[key]) for key in sorted(set(new) - set(old))]
    removed = [label(old[key]) for key in sorted(set(old) - set(new))]
    changed = []
    for key in sorted(set(old) & set(new)):
        diffs = [
            f"{name} {old[key].get(name)} -> {new[key].get(name)}"
            for name in _COMPARED_FIELDS if old[key].get(name) != new[key].get(name)
        ]
        if diffs:
            changed.append(f"{label(new[key])}: {', '.join(diffs)}")
    old_zones = {group.get("name") for group in ((previous.get("documentation") or {}).get("all_groups") or [])}
    new_zones = {group.get("name") for group in ((current.get("documentation") or {}).get("all_groups") or [])}
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "zones_added": sorted(str(name) for name in new_zones - old_zones),
        "zones_removed": sorted(str(name) for name in old_zones - new_zones),
    }


def generation_diff_summary(diff: dict[str, Any] | None) -> str:
    if diff is None:
        return "Changes since the last generation: none recorded (first run)."
    return (
        f"Changes since the last generation: +{len(diff['added'])} channels, -{len(diff['removed'])} "
        f"channels, {len(diff['changed'])} changed, +{len(diff['zones_added'])} zones, "
        f"-{len(diff['zones_removed'])} zones."
    )
