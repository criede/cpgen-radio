"""Returns country repeater lists sourced from radioid.net, enriched with live BrandMeister device attributes, cached locally."""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from collections.abc import Iterable
from typing import Any

from config import DEFAULT_CACHE_DIR, DEFAULT_MAX_CACHE_AGE_DAYS, api_request, headers_for_log
from source_cache import cache_file_status as _cache_file_status
from source_cache import is_cache_fresh, note_overdue, read_response, refresh_grace_days, write_atomic
from radioid import Radioid, RadioidConfig
import i18n

DEVICE_API_URL = "https://api.brandmeister.network/v2/device"
TALKGROUP_API_URL = "https://api.brandmeister.network/v2/talkgroup"
MASTER_API_URL = "https://api.brandmeister.network/v2/master"
CLUSTER_API_URL = "https://api.brandmeister.network/v2/cluster"
LAST_HEARD_URL = "https://api.brandmeister.network"
# BrandMeister service IDs every DMR codeplug gets as a private-call contact (owner: "Echo-/
# Papagei-Dienst automatisch hinzufügen"). Only IDs whose use is documented by BrandMeister:
# 9990 Parrot - private call, plays your transmission back (echo test). 4000 (unlink) is
# left out: sources disagree whether it is a group or a private call. The "*" and the number
# put it on top of a list sorted by name too (owner: "am Anfang leicht auffindbar").
SERVICE_CONTACTS: tuple[tuple[str, int], ...] = (("*9990 Parrot", 9990),)
_SERVICE_IDS = frozenset(dmr_id for _name, dmr_id in SERVICE_CONTACTS)


def contact_sort_key(contact: tuple[str, int]) -> tuple[bool, str, int]:
    """(name, DMR ID) contacts by name, the service IDs first."""
    name, dmr_id = contact
    return dmr_id not in _SERVICE_IDS, name.casefold(), dmr_id


def is_service_contact(dmr_id: int) -> bool:
    return dmr_id in _SERVICE_IDS


class HeardTalkgroups:
    """Which destinations of Last Heard rows are talkgroups. A row's DestinationID is also the
    other station or service of a private call ("CallTypes" then lacks "Group"), and some
    radios call a private service as a group: on the owner's repeaters 262997 was called 2512
    times privately and 79 times as a group. So an ID counts as a talkgroup only if it was
    called as a group at least as often as privately, and never for SERVICE_CONTACTS (owner:
    "Papagei 9990 ist ein direkter Kontakt, keine TG")."""

    def __init__(self) -> None:
        self._balance: dict[int, int] = {}

    def add(self, row: dict[str, Any], destination_id: int) -> bool:
        """Counts one row; True if it is a group call to a possible talkgroup."""
        if destination_id <= 0 or destination_id in _SERVICE_IDS:
            return False
        # A row without the field says nothing about the call: counted as a group call.
        group = "Group" in (row.get("CallTypes") or ("Group",))
        self._balance[destination_id] = self._balance.get(destination_id, 0) + (1 if group else -1)
        return group

    def ids(self) -> set[int]:
        return {destination_id for destination_id, balance in self._balance.items() if balance >= 0}


def static_talkgroup_ids(rows: Iterable[tuple[int, int]]) -> set[int]:
    """The talkgroups of get_static_talkgroups(), without a private service set there."""
    return {talkgroup_id for talkgroup_id, _slot in rows} - _SERVICE_IDS


LAST_HEARD_PATH = "lh"
LAST_HEARD_RETENTION_DAYS = 90
_LAST_HEARD_SNAPSHOT_RE = re.compile(
    r"^last_heard_(contextid|destinationid)_(\d+)_(\d{4}-\d{2}-\d{2})\.json$"
)
_LAST_HEARD_LOCKS: dict[tuple[str, int], threading.Lock] = {}
_LAST_HEARD_LOCKS_GUARD = threading.Lock()


def ascii_safe_name(text: str, fallback: str) -> str:
    """Best-effort transliteration of `text` to plain ASCII - AnyTone's own real DMRZone.CSV/
    Channel.CSV exports are ASCII-only (see codeplug.DEFAULT_NAME_CHARS), but BrandMeister's
    global talkgroup registry carries arbitrary Unicode names (Greek, Turkish, German
    umlauts, ...), which likely contributed to a real AnyTone CPS import failing on
    DMRTalkGroups.CSV (and every file after it in the LST) - reproduced against 112 such
    names in the live registry. Decomposes accented Latin letters ("ü" -> "u") and drops
    anything left un-ASCII (Greek/Cyrillic script has no meaningful ASCII form); if nothing
    usable survives, returns `fallback` (e.g. the talkgroup's own numeric ID) instead of an
    empty field."""
    normalized = unicodedata.normalize("NFKD", text)
    safe = normalized.encode("ascii", "ignore").decode("ascii").strip()
    return safe or fallback

# BrandMeister's own device-type label for a personal hotspot (Raspberry Pi + MMDVM board,
# openSPOT, ZUMspot, DVMega, jumbospot, BlueDV, ...), as opposed to a real repeater
# ("Homebrew Repeater", "Motorola IP Site Connect", "Hytera Multi-Site Connect", ...).
# Verified against the live device list: "MMDVM Host" covers 29298 of 33167 devices
# worldwide (88%), the overwhelming majority and the only category small/cheap enough to
# be a personal device rather than a shared community repeater.
HOTSPOT_LINKNAME = "MMDVM Host"

# How recently a device (one entry from _download_devices()'s own live global registry) must
# have reported its own "last_seen" heartbeat, AS OF THE MOMENT THAT REGISTRY WAS ACTUALLY
# FETCHED (see device_actively_connected()'s own `as_of` parameter - never real wall-clock
# "now"), to count as ACTIVELY connected, not just present in that registry at all. CONFIRMED
# against a real 33124-device snapshot: relative to that snapshot's own fetch time, every
# single device's own "last_seen" was under 24h old (median ~2 minutes, max 23.9996h) -
# BrandMeister's own device-list endpoint evidently already applies a hard ~24h cutoff of its
# own, so this window matches its own apparent definition rather than being arbitrary. The
# actual bug this whole `as_of` mechanism guards against isn't BrandMeister returning stale
# entries - it's THIS PROJECT's own devices.json cache being reused for up to
# max_cache_age_days: comparing "last_seen" against real wall-clock "now" instead of the
# cache's own fetch time made a real 9-day-old cache show 0 of 33124 devices as "connected",
# just from the cache itself having aged past this window.
DEVICE_ACTIVE_WINDOW = timedelta(hours=24)


def device_actively_connected(device: dict[str, Any] | None, as_of: datetime) -> bool:
    """Whether `device` (one raw device dict from _download_devices()'s own registry, or {}/
    None for a repeater with no BrandMeister device at all) was ACTIVELY connected as of
    `as_of`, not merely a device that's ever been registered - see DEVICE_ACTIVE_WINDOW's own
    docstring. `as_of` MUST be when that registry snapshot was actually fetched (see
    Brandmeister._devices_as_of()), never real wall-clock "now" - devices.json is itself
    cached for up to max_cache_age_days, so comparing against true "now"
    would make every device in an otherwise still-fresh-by-policy cache look "disconnected"
    the instant the CACHE FILE ITSELF turns older than DEVICE_ACTIVE_WINDOW, conflating this
    project's own caching policy with the device's real connection state (confirmed live: a
    real 9-day-old devices.json cache made 0 of 33124 devices look "connected" under that
    mistake). A missing or unparseable "last_seen" counts as not connected (a genuinely live
    device reports one on every real heartbeat, so its absence already means something is
    wrong with treating this as live). Used by get_hotspots() (a stale-but-listed hotspot
    shouldn't count as "currently online") and repeaters.from_brandmeister_repeater() (a repeater's BrandMeister network
    tag should reflect an active link, not a historical one)."""
    return bool(device) and last_seen_within(device or {}, as_of, DEVICE_ACTIVE_WINDOW)


# A BrandMeister repeater counts only when its device reported within this window of the
# registry fetch (owner decision, DECISIONS #444). The device endpoint itself already seems
# to cut at ~24h (see DEVICE_ACTIVE_WINDOW), so this mainly bounds an aging cached copy.
REPEATER_LISTED_WINDOW = timedelta(days=30)


def is_repeater_device_id(device_id: Any) -> bool:
    """Repeaters have 6-digit DMR ids (MCC + 3); personal ids are 7 digits and hotspots
    9. Checked against the German registry: all 307 six-digit devices are radioid.net
    repeaters, none of the 1901 longer ones - so the id, not the "MMDVM Host" link name
    (also used by many real repeaters), tells a repeater from a hotspot."""
    text = str(device_id or "")
    return text.isdigit() and len(text) == 6


def last_seen_within(device: dict[str, Any], as_of: datetime, window: timedelta) -> bool:
    try:
        seen_at = datetime.strptime(str(device.get("last_seen") or ""), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False
    return as_of - seen_at < window


class BrandmeisterError(RuntimeError):
    """Raised when repeater data cannot be fetched from or parsed from BrandMeister."""


@dataclass
class BrandmeisterConfig:
    """Access data and cache settings for enriching radioid.net data with BrandMeister attributes."""

    callsign: str = ""
    user_agent_override: str = ""
    cache_dir: Path = DEFAULT_CACHE_DIR / "brandmeister"
    max_cache_age_days: int = DEFAULT_MAX_CACHE_AGE_DAYS
    request_timeout: float = 30.0

    @classmethod
    def from_file(cls, path: str | Path) -> "BrandmeisterConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if "cache_dir" in data:
            data["cache_dir"] = Path(data["cache_dir"])
        return cls(**data)

    def user_agent(self) -> str:
        if self.user_agent_override:
            return self.user_agent_override
        from config import default_user_agent

        return default_user_agent()

    def radioid_config(self) -> RadioidConfig:
        return RadioidConfig(
            callsign=self.callsign,
            user_agent_override=self.user_agent_override,
            cache_dir=self.cache_dir / "radioid",
            max_cache_age_days=self.max_cache_age_days,
            request_timeout=self.request_timeout,
        )


@dataclass(frozen=True)
class RoamingCluster:
    """One BrandMeister regional cluster (api.brandmeister.network/v2/cluster), enriched with
    its own master server's country (api.brandmeister.network/v2/master, joined by masterId) -
    see Brandmeister.get_roaming_clusters()'s own docstring. `external_talkgroup` is 0 when
    this specific cluster has none configured - CONFIRMED LIVE against the real, current
    catalog: without a unique external talkgroup, there is no public API field identifying
    which repeaters actually belong to this cluster (its own `talkgroup` is near-universally
    8, shared by dozens of same-country clusters, so it can't disambiguate on its own) - a
    caller that ever needs real repeater membership should treat external_talkgroup == 0
    accordingly (this module has no such membership-resolving code yet - see
    config_gui.RoamingZonesEditor's own docstring)."""

    id: int
    name: str
    country: str
    talkgroup: int
    external_talkgroup: int


class Brandmeister:
    """Combines radioid.net's DMR repeater list with the live BrandMeister device registry, cached as JSON per country."""

    def __init__(self, config: BrandmeisterConfig | None = None):
        self.config = config or _default_config()
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)
        self._radioid = Radioid(self.config.radioid_config())

    def get_country(self, country: str, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Return all repeaters for `country`, each carrying its radioid.net fields plus a `brandmeister` dict of live attributes."""
        cache_path = self._cache_path(country)
        if not force_refresh and self._is_cache_fresh(cache_path):
            return self._read_cache(cache_path)
        data = self._build(country, force_refresh)
        self._write_cache(cache_path, data)
        return data

    def get_hotspots(self, callsigns: list[str], force_refresh: bool = False) -> list[dict[str, Any]]:
        """Return the live BrandMeister hotspot device (HOTSPOT_LINKNAME) for each of
        `callsigns` that currently has one ACTIVELY connected as of this registry's own last
        fetch (see device_actively_connected() - a locally cached devices.json can be read
        back for up to max_cache_age_days, so "present in it at all" alone stopped being
        reliable evidence of a live connection the moment the CACHE ITSELF ages past
        DEVICE_ACTIVE_WINDOW), from the same global device registry get_country() enriches
        repeaters with. A callsign with none actively connected as of that fetch (or that
        only has a real repeater, not a hotspot) is silently skipped - not every operator
        runs one. Cached like get_country() (one shared
        file - see _download_devices()) - every codeplug defaults to a "My Hotspots"
        hotspot_zones entry (see config.CpgenConfig.codeplugs()), so this runs on essentially
        every generation/live-preview call; it used to always be a live fetch of BrandMeister's
        entire global device registry on every single one of those.
        """
        devices = self._download_devices(force_refresh=force_refresh)
        as_of = self._devices_as_of()
        wanted = {callsign.strip().upper() for callsign in callsigns}
        return [
            device
            for device in devices.values()
            if device.get("linkname") == HOTSPOT_LINKNAME
            and (device.get("callsign") or "").strip().upper() in wanted
            and device_actively_connected(device, as_of)
        ]

    def get_talkgroups(self, force_refresh: bool = False) -> dict[int, str]:
        """Return every talkgroup ID -> name in BrandMeister's live global registry
        (cached like get_country()), each name passed through ascii_safe_name() - real
        entries include Greek/Turkish/German-umlaut names that broke a real AnyTone CPS
        import once written verbatim. Any ID with no registry entry (e.g. 7, the
        XLX-reflector local module) isn't included here - see cpgen.py's
        _resolve_talkgroups(), which lets the "talkgroups:" config supply an explicit
        name for those instead of looking one up here."""
        cache_path = self.config.cache_dir / "talkgroups.json"
        if not force_refresh and self._is_cache_fresh(cache_path):
            raw = self._read_cache(cache_path)
        else:
            raw = self._download_talkgroups()
            self._write_cache(cache_path, raw)
        return {
            int(talkgroup_id): ascii_safe_name(name, talkgroup_id) for talkgroup_id, name in raw.items()
        }

    def get_masters(self, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Every BrandMeister master server (api.brandmeister.network/v2/master) -
        {"id", "country" (ISO 3166-1 alpha-2), "address"}, one per real master - several
        countries (Germany, USA, Russia, France, ...) have more than one. CONFIRMED LIVE: no
        authentication needed at all, a plain GET. Cached like get_talkgroups() (one shared
        file, not per-country - there are only a few dozen masters worldwide total)."""
        cache_path = self.config.cache_dir / "masters.json"
        if not force_refresh and self._is_cache_fresh(cache_path):
            return self._read_cache(cache_path)
        data = self._download_masters()
        self._write_cache(cache_path, data)
        return data

    def get_clusters(self, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Every BrandMeister regional cluster (api.brandmeister.network/v2/cluster) -
        {"id", "clusterName", "masterId", "talkgroup", "clusterExternalTalkgroup"} - e.g.
        Germany's own "Region Franken" (masterId 2621, talkgroup 8,
        clusterExternalTalkgroup 26284). CONFIRMED LIVE: no authentication needed. Cached
        like get_masters(). Most callers want get_roaming_clusters() instead (already joined
        against get_masters() for country)."""
        cache_path = self.config.cache_dir / "clusters.json"
        if not force_refresh and self._is_cache_fresh(cache_path):
            return self._read_cache(cache_path)
        data = self._download_clusters()
        self._write_cache(cache_path, data)
        return data

    def get_roaming_clusters(self, force_refresh: bool = False) -> list[RoamingCluster]:
        """get_clusters() joined against get_masters() by masterId -> country -
        config_gui.py's own RoamingZonesEditor uses this directly to group its cluster
        picker by country. A cluster whose own masterId has no matching master (shouldn't
        happen against the real live catalog, but the API gives no hard guarantee) gets
        country "" rather than being dropped outright, so it's still visible/selectable,
        just grouped under an "(unbekannt)" heading by the UI."""
        masters_by_id = {int(m["id"]): str(m.get("country") or "") for m in self.get_masters(force_refresh)}
        return [
            RoamingCluster(
                id=int(c["id"]),
                name=str(c["clusterName"]).strip(),
                country=masters_by_id.get(int(c["masterId"]), ""),
                talkgroup=int(c.get("talkgroup") or 0),
                external_talkgroup=int(c.get("clusterExternalTalkgroup") or 0),
            )
            for c in self.get_clusters(force_refresh)
        ]

    def get_cluster_members(self, cluster_id: int, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Every repeater currently assigned to BrandMeister cluster `cluster_id`
        (api.brandmeister.network/v2/cluster/<id>/members - not documented anywhere public,
        found by grepping the real BrandMeister dashboard's own JS bundle for how its
        "Cluster Repeaters" table gets its data, then CONFIRMED LIVE against real cluster
        200001/"Region Franken"). Crucially, this is only ONE call per CLUSTER, not one per
        repeater like get_static_talkgroups() - the earlier assumption that resolving
        cluster membership needed a live BrandMeister call for every repeater in the
        country (see RoamingCluster's own docstring) turned out to be wrong once this
        endpoint was found; a caller wiring an actual roaming zone per cluster can use this
        directly instead.

        Each entry is {"repeaterid", "slot", "device": {...a raw device dict, same shape as
        get_country()'s own un-enriched repeater fields: "callsign"/"tx"/"rx"/"colorcode"/
        "lat"/"lng"/"city"/...}}. The real API always wraps its answer in a one-element list
        ([{"clusterid":..., "members": [...]}]) for reasons undocumented - this method
        unwraps that and returns just the inner `members` list directly; empty if
        `cluster_id` doesn't exist or genuinely has no members right now. Cached per
        cluster_id, same on-disk convention as get_static_talkgroups()'s own per-device
        cache."""
        cache_path = self.config.cache_dir / f"cluster_members_{cluster_id}.json"
        if not force_refresh and self._is_cache_fresh(cache_path):
            raw = self._read_cache(cache_path)
        else:
            raw = self._download_cluster_members(cluster_id)
            self._write_cache(cache_path, raw)
        return raw[0].get("members", []) if raw else []

    def get_static_talkgroups(self, device_id: int, force_refresh: bool = False) -> list[tuple[int, int]]:
        """Return [(talkgroup_id, slot), ...] for `device_id`'s own statically-subscribed
        talkgroups (https://api.brandmeister.network/v2/device/<id>/talkgroup) - cached per
        device_id (same on-disk convention as get_country()'s own per-country cache), not a
        live fetch every time anymore - a geo-zone with "read_static_talkgroups" set makes
        one of these calls per matched repeater, and (since CodeplugChannelsWorker started
        resolving talkgroups too, for MainWindow's own status bar) this can now run far more
        often than "a handful of times per real generation run", the reasoning that used to
        justify never caching it. An empty list means the device genuinely has none
        configured, not necessarily an error - and is itself cached too, since re-fetching
        "still nothing configured" on every call would be exactly the waste this exists to
        avoid."""
        cache_path = self.config.cache_dir / f"static_talkgroups_{device_id}.json"
        if not force_refresh and not self.static_talkgroups_need_live_query(device_id):
            if not self._is_cache_fresh(cache_path):
                note_overdue("static", device_id)
            raw = self._read_cache(cache_path)
        else:
            raw = self._download_static_talkgroups(device_id)
            self._write_cache(cache_path, raw)
        return [
            (int(entry["talkgroup"]), int(entry["slot"]))
            for entry in raw
            if "talkgroup" in entry and "slot" in entry
        ]

    def get_last_heard(
        self, field: str, value: int, amount: int = 200, force_refresh: bool = False
    ) -> list[dict[str, Any]]:
        """Return BrandMeister's most recent matching Last Heard records.

        Dashboard 2.0 uses Socket.IO event ``searchHouse`` on path ``/lh``. Historical
        rows arrive as ``mqtt`` messages with topic ``LH-Startup`` and end with
        ``searchHouseComplete``. Only the two numeric filters cpgen needs are accepted.
        At most one live search is made per local calendar day and filter. Each day's
        result remains a separate snapshot; the returned records are the deduplicated
        union of the last 90 calendar days. This preserves users/TGs that disappear from
        BrandMeister's limited 200-row response on busier days.

        While the background planner refreshes the snapshots, one from the last few days is
        enough (last_heard_needs_live_query()).
        """
        if field not in {"ContextID", "DestinationID"}:
            raise ValueError(f"Unsupported Last Heard field: {field}")
        value = int(value)
        key = (field.lower(), value)
        with _LAST_HEARD_LOCKS_GUARD:
            query_lock = _LAST_HEARD_LOCKS.setdefault(key, threading.Lock())
        with query_lock:
            today = datetime.now().astimezone().date()
            self._prune_last_heard_snapshots(today)
            self._migrate_legacy_last_heard_snapshot(field, value, amount, today)
            today_path = self._last_heard_snapshot_path(field, value, today)
            # force_refresh deliberately does not bypass this guard: deleting today's run
            # in Cache Management is the explicit way to permit another live run today.
            if self.last_heard_needs_live_query(field, value):
                rows = self._download_last_heard(field, value, amount)
                self._write_cache(today_path, rows)
            elif not today_path.exists():
                note_overdue(field, value)
            return self._merged_last_heard_snapshots(field, value, today)

    def last_heard_needs_live_query(self, field: str, value: int) -> bool:
        """True if get_last_heard() would have to make its one live search for today (no snapshot
        of today's run exists yet, nor a recent one while the background fetches today's -
        source_cache.refresh_grace_days()) - lets a background caller pace/skip without
        triggering it."""
        today = datetime.now().astimezone().date()
        return not any(
            self._last_heard_snapshot_path(field, int(value), today - timedelta(days=age)).exists()
            for age in range(refresh_grace_days() + 1)
        )

    def static_talkgroups_need_live_query(self, device_id: int) -> bool:
        """True if get_static_talkgroups() would fetch live (no fresh cache entry)."""
        return not is_cache_fresh(
            self.config.cache_dir / f"static_talkgroups_{device_id}.json",
            self.config.max_cache_age_days + refresh_grace_days(),
        )

    def last_heard_snapshot_days(self) -> list[str]:
        """Dates for which at least one retained Last Heard snapshot exists."""
        self._prune_last_heard_snapshots(datetime.now().astimezone().date())
        return sorted({match.group(3) for path in self.config.cache_dir.glob("last_heard_*.json")
                       if (match := _LAST_HEARD_SNAPSHOT_RE.match(path.name))}, reverse=True)

    def last_heard_repeaters(self) -> list[tuple[int, str]]:
        """Repeater IDs and locally cached callsigns for Cache Management.

        This must never trigger a live device download merely to render a cache dialog.
        Prefer the shared BrandMeister device cache, then fill gaps from radioid.net's
        per-country caches; an ID remains usable with an empty callsign if neither cache
        currently knows it.
        """
        self._prune_last_heard_snapshots(datetime.now().astimezone().date())
        repeater_ids = {
            int(match.group(2))
            for path in self.config.cache_dir.glob("last_heard_contextid_*.json")
            if (match := _LAST_HEARD_SNAPSHOT_RE.match(path.name))
        }
        callsigns: dict[int, str] = {}
        device_path = self.config.cache_dir / "devices.json"
        if device_path.exists():
            try:
                for device in self._read_cache(device_path):
                    device_id = int(device.get("id") or 0)
                    callsign = str(device.get("callsign") or "").strip().upper()
                    if device_id in repeater_ids and callsign:
                        callsigns[device_id] = callsign
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                pass
        unresolved = repeater_ids - callsigns.keys()
        if unresolved:
            for path in (self.config.cache_dir / "radioid").glob("*.json"):
                try:
                    records = self._read_cache(path)
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(records, list):
                    continue
                for record in records:
                    try:
                        device_id = int(record.get("locator") or 0)
                    except (AttributeError, TypeError, ValueError):
                        continue
                    callsign = str(record.get("callsign") or "").strip().upper()
                    if device_id in unresolved and callsign:
                        callsigns[device_id] = callsign
                unresolved = repeater_ids - callsigns.keys()
                if not unresolved:
                    break
        return [(device_id, callsigns.get(device_id, "")) for device_id in sorted(repeater_ids)]

    def invalidate_last_heard_day(self, snapshot_day: str) -> int:
        """Delete every Last Heard query snapshot made on one ISO calendar day."""
        date.fromisoformat(snapshot_day)
        return self._delete_last_heard_snapshots(lambda match: match.group(3) == snapshot_day)

    def invalidate_last_heard_repeater(self, device_id: int) -> int:
        """Delete every retained ContextID snapshot for one repeater."""
        return self._delete_last_heard_snapshots(
            lambda match: match.group(1) == "contextid" and int(match.group(2)) == int(device_id)
        )

    def invalidate_all_last_heard(self) -> int:
        """Delete every daily and legacy Last Heard cache file."""
        count = self._delete_last_heard_snapshots(lambda _match: True)
        for path in self.config.cache_dir.glob("last_heard_*.json"):
            path.unlink()
            count += 1
        return count

    def _last_heard_snapshot_path(self, field: str, value: int, day: date) -> Path:
        return self.config.cache_dir / f"last_heard_{field.lower()}_{value}_{day.isoformat()}.json"

    def _last_heard_snapshot_matches(self, field: str, value: int) -> list[tuple[date, Path]]:
        prefix = f"last_heard_{field.lower()}_{value}_"
        matches = []
        for path in self.config.cache_dir.glob(f"{prefix}*.json"):
            match = _LAST_HEARD_SNAPSHOT_RE.match(path.name)
            if match:
                matches.append((date.fromisoformat(match.group(3)), path))
        return matches

    def _merged_last_heard_snapshots(self, field: str, value: int, today: date) -> list[dict[str, Any]]:
        cutoff = today - timedelta(days=LAST_HEARD_RETENTION_DAYS - 1)
        rows_by_key: dict[tuple, dict[str, Any]] = {}
        for snapshot_day, path in sorted(self._last_heard_snapshot_matches(field, value)):
            if snapshot_day < cutoff or snapshot_day > today:
                continue
            for row in self._read_cache(path):
                key = (
                    row.get("SessionID"), row.get("Start"), row.get("SourceID"),
                    row.get("DestinationID"), row.get("ContextID"), row.get("Slot"),
                )
                rows_by_key[key] = row
        return sorted(rows_by_key.values(), key=lambda row: str(row.get("Start") or ""), reverse=True)

    def _prune_last_heard_snapshots(self, today: date) -> int:
        cutoff = today - timedelta(days=LAST_HEARD_RETENTION_DAYS - 1)
        return self._delete_last_heard_snapshots(
            lambda match: date.fromisoformat(match.group(3)) < cutoff
        )

    def _delete_last_heard_snapshots(self, predicate) -> int:
        count = 0
        for path in self.config.cache_dir.glob("last_heard_*.json"):
            match = _LAST_HEARD_SNAPSHOT_RE.match(path.name)
            if match and predicate(match):
                path.unlink()
                count += 1
        return count

    def _migrate_legacy_last_heard_snapshot(self, field: str, value: int, amount: int, today: date) -> None:
        legacy_path = self.config.cache_dir / f"last_heard_{field.lower()}_{value}_{amount}.json"
        if not legacy_path.exists():
            return
        legacy_day = datetime.fromtimestamp(legacy_path.stat().st_mtime).astimezone().date()
        cutoff = today - timedelta(days=LAST_HEARD_RETENTION_DAYS - 1)
        if cutoff <= legacy_day <= today:
            target = self._last_heard_snapshot_path(field, value, legacy_day)
            if not target.exists():
                legacy_path.replace(target)
                return
        legacy_path.unlink()

    def _download_last_heard(self, field: str, value: int, amount: int) -> list[dict[str, Any]]:
        try:
            import socketio
        except ImportError as exc:
            raise BrandmeisterError(
                "Last Heard contact collection needs the 'python-socketio[client]' dependency"
            ) from exc

        client = socketio.Client(reconnection=False, logger=False, engineio_logger=False)
        rows: list[dict[str, Any]] = []
        completed = threading.Event()

        @client.event
        def connect():
            client.emit(
                "searchHouse",
                {
                    "query": {
                        "condition": "AND",
                        "rules": [{"id": field, "operator": "equal", "value": value}],
                    },
                    "amount": amount,
                },
            )

        def on_mqtt(message):
            if not isinstance(message, dict) or message.get("topic") != "LH-Startup":
                return
            payload = message.get("payload")
            try:
                row = json.loads(payload) if isinstance(payload, str) else payload
            except json.JSONDecodeError:
                return
            if isinstance(row, dict):
                rows.append(row)

        def on_complete(*_args):
            completed.set()

        client.on("mqtt", handler=on_mqtt)
        client.on("searchHouseComplete", handler=on_complete)

        try:
            client.connect(
                LAST_HEARD_URL,
                headers={"Origin": "https://brandmeister.network"},
                socketio_path=LAST_HEARD_PATH,
                transports=["websocket"],
                wait_timeout=max(1, int(self.config.request_timeout)),
            )
            if not completed.wait(self.config.request_timeout):
                raise BrandmeisterError(
                    f"Timed out reading BrandMeister Last Heard {field}={value}"
                )
        except BrandmeisterError:
            raise
        except Exception as exc:
            raise BrandmeisterError(
                f"Failed to read BrandMeister Last Heard {field}={value}: {exc}"
            ) from exc
        finally:
            if client.connected:
                client.disconnect()
        return rows

    def _download_static_talkgroups(self, device_id: int) -> list[dict[str, Any]]:
        headers = {"User-Agent": self.config.user_agent()}
        request = api_request(f"{DEVICE_API_URL}/{device_id}/talkgroup", headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                return json.loads(read_response(response).decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise BrandmeisterError(
                f"Failed to fetch static talkgroups for device {device_id}: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc
        except json.JSONDecodeError as exc:
            raise BrandmeisterError(
                f"Invalid JSON for device {device_id}'s static talkgroups: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc

    def cached_countries(self) -> list[str]:
        """Countries with an on-disk cache file for this (outer, BrandMeister-enriched)
        layer - used by cache_admin.py's cache-management dialog."""
        from repeaters import COUNTRY_INFO  # local import - repeaters.py imports this module at load time

        return sorted(country for country in COUNTRY_INFO if self._cache_path(country).exists())

    def invalidate_country(self, country: str) -> int:
        """Deletes this country's own cache file AND the underlying raw radioid.net one
        (self._radioid) - both must go for the next fetch to be genuinely fresh, not just
        re-enriched on top of a still-stale radioid.net layer. Returns how many files were
        actually deleted (0, 1 or 2)."""
        count = 0
        path = self._cache_path(country)
        if path.exists():
            path.unlink()
            count += 1
        if self._radioid.invalidate_country(country):
            count += 1
        return count

    def invalidate_all(self) -> int:
        """Deletes every cache file this client (and its own underlying Radioid client) has
        ever written - every country's own enriched cache, plus get_talkgroups()'s own
        cache and every raw radioid.net cache file. Returns how many files were deleted."""
        count = 0
        for path in self.config.cache_dir.glob("*.json"):
            path.unlink()
            count += 1
        count += self._radioid.invalidate_all()
        return count

    def _download_talkgroups(self) -> dict[str, str]:
        headers = {"User-Agent": self.config.user_agent()}
        request = api_request(TALKGROUP_API_URL, headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                return json.loads(read_response(response).decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise BrandmeisterError(
                f"Failed to fetch BrandMeister talkgroup list: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc
        except json.JSONDecodeError as exc:
            raise BrandmeisterError(
                f"Invalid JSON from BrandMeister talkgroup list: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc

    def _download_masters(self) -> list[dict[str, Any]]:
        headers = {"User-Agent": self.config.user_agent()}
        request = api_request(MASTER_API_URL, headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                return json.loads(read_response(response).decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise BrandmeisterError(
                f"Failed to fetch BrandMeister master list: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc
        except json.JSONDecodeError as exc:
            raise BrandmeisterError(
                f"Invalid JSON from BrandMeister master list: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc

    def _download_clusters(self) -> list[dict[str, Any]]:
        headers = {"User-Agent": self.config.user_agent()}
        request = api_request(CLUSTER_API_URL, headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                return json.loads(read_response(response).decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise BrandmeisterError(
                f"Failed to fetch BrandMeister cluster list: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc
        except json.JSONDecodeError as exc:
            raise BrandmeisterError(
                f"Invalid JSON from BrandMeister cluster list: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc

    def _download_cluster_members(self, cluster_id: int) -> list[dict[str, Any]]:
        headers = {"User-Agent": self.config.user_agent()}
        request = api_request(f"{CLUSTER_API_URL}/{cluster_id}/members", headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                return json.loads(read_response(response).decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise BrandmeisterError(
                f"Failed to fetch members for BrandMeister cluster {cluster_id}: {exc} "
                f"(sent headers: {headers_for_log(headers)})"
            ) from exc
        except json.JSONDecodeError as exc:
            raise BrandmeisterError(
                f"Invalid JSON for BrandMeister cluster {cluster_id}'s members: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc

    def _build(self, country: str, force_refresh: bool) -> list[dict[str, Any]]:
        """radioid.net's list as is. The device registry is downloaded alongside, so a
        refresh of this cache also refreshes BrandmeisterSource's data; joining the two is
        the merge's job since the split (DECISIONS #444)."""
        repeaters = self._radioid.get_country(country, force_refresh=force_refresh)
        self._download_devices(force_refresh=force_refresh)
        return repeaters

    def repeater_devices(self, country: str, force_refresh: bool = False) -> tuple[list[dict[str, Any]], datetime]:
        """The registry's repeaters (is_repeater_device_id()) of `country` - by callsign
        prefix, the device carries no country - seen within REPEATER_LISTED_WINDOW, plus
        the registry's fetch time (device_actively_connected()'s `as_of`)."""
        from bandplan import country_for_callsign
        from repeaters import normalize_country

        wanted = normalize_country(country)
        devices = self._download_devices(force_refresh=force_refresh)
        as_of = self._devices_as_of()
        result = [
            device for device_id, device in devices.items()
            if is_repeater_device_id(device_id)
            and last_seen_within(device, as_of, REPEATER_LISTED_WINDOW)
            and normalize_country(country_for_callsign(str(device.get("callsign") or "")) or "") == wanted
        ]
        return result, as_of

    def _devices_as_of(self) -> datetime:
        """The real-world moment _download_devices()'s own current result reflects - its
        devices.json cache file's own mtime, always present by the time this is called (a
        fresh fetch writes that file via _write_cache() before returning). Comparing a
        device's own "last_seen" against this, not true wall-clock "now", is what
        device_actively_connected() needs to stay correct against a merely-aging (but still
        within max_cache_age_days) cached snapshot."""
        try:
            return datetime.utcfromtimestamp(self._devices_cache_path().stat().st_mtime)
        except FileNotFoundError:
            return datetime.utcnow()

    def _devices_cache_path(self) -> Path:
        return self.config.cache_dir / "devices.json"

    def _download_devices(self, force_refresh: bool = False) -> dict[Any, dict[str, Any]]:
        """BrandMeister's entire global device registry, keyed by device id - cached as one
        shared file (same age convention as every other cache here), not a live fetch on
        every call anymore. Feeds both get_hotspots() and repeater_devices() (BrandmeisterSource),
        so caching it here benefits both at once. This endpoint's own devices all had a
        "last_seen" under 24h old relative to their own fetch time in a real 33124-device
        snapshot - genuinely reflecting active connections as of that fetch - but the LOCAL
        copy of that snapshot is itself cached for up to max_cache_age_days: being present
        here says nothing about connection state as of whenever a caller actually reads this
        cached copy back, only as of the original fetch - see device_actively_connected()."""
        cache_path = self._devices_cache_path()
        if not force_refresh and self._is_cache_fresh(cache_path):
            devices = self._read_cache(cache_path)
        else:
            devices = self._download_devices_live()
            self._write_cache(cache_path, devices)
        return {device["id"]: device for device in devices}

    def _download_devices_live(self) -> list[dict[str, Any]]:
        headers = {"User-Agent": self.config.user_agent()}
        request = api_request(DEVICE_API_URL, headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout) as response:
                devices = json.loads(read_response(response).decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise BrandmeisterError(
                f"Failed to fetch BrandMeister device list: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc
        except json.JSONDecodeError as exc:
            raise BrandmeisterError(
                f"Invalid JSON from BrandMeister device list: {exc} (sent headers: {headers_for_log(headers)})"
            ) from exc
        return devices

    def cache_status(self, country: str) -> dict[str, Any]:
        """Whether this country's own cache file exists and, if so, how many days remain
        before get_country() would consider it stale (config.max_cache_age_days) - used by
        cache_admin.py's cache-management dialog."""
        return _cache_file_status(self._cache_path(country), self.config.max_cache_age_days)

    def _cache_path(self, country: str) -> Path:
        return self.config.cache_dir / f"{_slugify(country)}.json"

    def _is_cache_fresh(self, path: Path) -> bool:
        return is_cache_fresh(path, self.config.max_cache_age_days)

    def _read_cache(self, path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_cache(self, path: Path, data: Any) -> None:
        write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


def check_connectivity(config: BrandmeisterConfig | None = None) -> tuple[str, Any]:
    """Live reachability probe for BrandMeister - used by config_gui.py's "Allgemein" tab.
    Fetches the global talkgroup registry (get_talkgroups(), the smallest of this module's
    own real endpoints - the device registry is far larger, and repeaters need a country to
    even ask for) rather than anything country- or device-specific. BrandMeister's API is
    unauthenticated (BrandmeisterConfig has no api_token field at all), so this never
    returns "skipped" - only ("ok" | "error", message)."""
    client = Brandmeister(config)
    try:
        talkgroups = client.get_talkgroups(force_refresh=True)
    except BrandmeisterError as exc:
        return "error", str(exc)
    return "ok", i18n.message("{count} Talkgroups geladen", count=len(talkgroups))


def _default_config() -> BrandmeisterConfig:
    from config import CpgenConfig

    return CpgenConfig.load().brandmeister_config()



def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.strip().lower())
