"""Idle background planning for every codeplug in the saved configuration.

The plan itself runs in a separate process (`_child_main()`); this process keeps only the
control state (enabled/paused/foreground, status, log) and one light supervisor thread per
plan. In a thread of the GUI process the planner's Python work held the GIL, and every Qt
callback of the GUI thread had to wait for it - tab switches took seconds (DECISIONS #455,
#456)."""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import queue
import sys
import threading
import time
from collections import deque
from multiprocessing import connection as mp_connection
from pathlib import Path
from typing import Any, Callable

import i18n
import generation_progress
import source_cache
from generation_progress import PHASE_LABELS

_lock = threading.Lock()
_cancel: threading.Event | None = None
_thread: threading.Thread | None = None
# Planner processes still running, for the exit handler (cooperative stop before exit).
_processes: list[Any] = []
_enabled = True
_paused = False
_workers: int | None = None
# Foreground work (generation, map/zone builds, Radio Horizon tools) currently running: while
# > 0 the planner is stopped and does not start; the last requested plan is resumed when the
# count returns to 0.
_foreground_count = 0
_last_source: "Path | dict[str, Any] | None" = None
_status: dict[str, Any] = {
    "state": "idle", "done": 0, "total": 0, "message": "", "error": "",
    "zone": "", "zones_done": 0, "zones_total": 0,
    # Unique (zone, device parameters) units across ALL codeplugs - the overall progress.
    "units_done": 0, "units_total": 0,
    # Which pass runs: PASS_CODEPLUGS (the loaded codeplugs' zones) or PASS_ALL_DOKS (every OV
    # cell) - owner: the progress bar says which of the two it is counting right now.
    "pass": "",
    # What the All-DOK pass computes and why (_dok_plan_info()), for the progress tooltip.
    "dok_info": {},
    # Whether the live data of the loaded codeplugs (repeater lists, Last Heard, DMR IDs) is
    # here: DATA_FETCHING, DATA_DONE or DATA_FAILED (service not reachable) - the "cpgen may be
    # closed" note. Independent of the All-DOK pass, which can take days.
    "data": "",
    # Whether path losses are computed right now, not only found in the cache (bar color).
    "computing": False,
}
DATA_FETCHING = "fetching"
DATA_DONE = "done"
DATA_FAILED = "failed"
PASS_CODEPLUGS = "codeplugs"
PASS_ALL_DOKS = "all_doks"
_log_sequence = 0
_log_entries: deque[dict[str, Any]] = deque(maxlen=5000)
# (run clock, units_done) for the remaining-time estimate. The run clock (_run_clock_s)
# advances only while the state is "running", so pauses and foreground work never count as
# slow progress. Kept across plans: every map preview or generation stops the plan and
# starts a new one afterwards, and a per-plan rate never reached ETA_MIN_SPAN_S while the
# user worked in the GUI (owner: "da fehlt noch die ETA"). Cleared when the plan's scope
# (units_total) changes.
_unit_samples: deque[tuple[float, int]] = deque(maxlen=2000)
_run_clock_s = 0.0
_run_clock_at = time.monotonic()
_run_clock_running = False
# The estimate uses the progress of the last ETA_WINDOW_S only: the start of a plan marks
# whole cached codeplugs done in seconds, and its rate would promise far too early an end.
ETA_WINDOW_S = 2 * 3600.0
# Below this much observed time or this few units the rate is noise - no estimate yet.
ETA_MIN_SPAN_S = 300.0
ETA_MIN_UNITS = 2


# Toolbar switch (config key radiohorizon_background_scope). Owner: "Lokale Vorberechnung
# aller DOKs / nur Zonen in den aktuellen Codeplugs ... alle DOKs soll der Default sein".
SCOPE_ALL_DOKS = "all_doks"
SCOPE_CODEPLUGS = "codeplugs"
SCOPES = (SCOPE_ALL_DOKS, SCOPE_CODEPLUGS)


def _state_path(cache_dir: Path) -> Path:
    return Path(cache_dir) / "radiohorizon-background-state.json"


def max_workers() -> int:
    """Logical CPU count, hyper-threading cores included."""
    return max(1, os.cpu_count() or 1)


def default_workers() -> int:
    return max(1, max_workers() // 2)


def workers() -> int:
    with _lock:
        return _workers_locked()


def _workers_locked() -> int:
    return _workers if _workers is not None else default_workers()


def set_workers(count: int | None) -> None:
    """Worker cap for planning started from now on (1..max_workers(); None = default)."""
    global _workers
    with _lock:
        _workers = None if count is None else min(max(1, int(count)), max_workers())
    _append_log(f"Background workers: {workers()}")


def status() -> dict[str, Any]:
    with _lock:
        return dict(_status, enabled=_enabled, paused=_paused, eta_s=_eta_seconds_locked())


def _tick_run_clock_locked() -> float:
    """Advances the run clock by the time since the last tick if the state was "running"
    then; call before every state change (and on every status read)."""
    global _run_clock_s, _run_clock_at, _run_clock_running
    now = time.monotonic()
    if _run_clock_running:
        _run_clock_s += now - _run_clock_at
    _run_clock_at = now
    _run_clock_running = _status["state"] == "running"
    return _run_clock_s


def _eta_seconds_locked() -> int | None:
    """Seconds until every unit is done at the rate of the recent window, or None while there
    is no running plan or not enough progress to tell."""
    now = _tick_run_clock_locked()
    if _status["state"] != "running" or len(_unit_samples) < 2:
        return None
    total, done = int(_status["units_total"]), int(_status["units_done"])
    if done >= total:
        return None
    start = next(
        (sample for sample in _unit_samples if now - sample[0] <= ETA_WINDOW_S), _unit_samples[-1]
    )
    span, units = now - start[0], done - start[1]
    if span < ETA_MIN_SPAN_S or units < ETA_MIN_UNITS:
        return None
    return int((total - done) * span / units)


def log_entries(after_sequence: int = 0) -> list[dict[str, Any]]:
    """Return retained planner messages newer than ``after_sequence`` for live GUI views."""
    with _lock:
        return [dict(entry) for entry in _log_entries if entry["sequence"] > after_sequence]


def _append_log(message: str, level: str = "INFO") -> None:
    global _log_sequence
    with _lock:
        _log_sequence += 1
        _log_entries.append({
            "sequence": _log_sequence,
            "timestamp": time.time(),
            "level": level,
            "message": message,
        })


def append_external_log(message: str, level: str = "INFO") -> None:
    """Adds a line to the retained log shown in the GUI's background log window - used by the
    GUI's stdout/stderr sink (config_gui._install_gui_log_sink()) for everything printed."""
    _append_log(message, level)


def set_enabled(enabled: bool) -> None:
    """Enable idle planning globally; disabling cooperatively stops current work."""
    global _enabled, _paused
    with _lock:
        _enabled = enabled
        _paused = False if not enabled else _paused
        source_cache.set_background_refresh(_enabled and not _paused)
        cancel = _cancel
        if not enabled:
            _tick_run_clock_locked()
            _status.update(state="disabled", message="", error="", zone="")
            _tick_run_clock_locked()
        elif _status["state"] == "disabled":
            _tick_run_clock_locked()
            _status.update(state="foreground" if _foreground_count else "idle", message="", error="")
            _tick_run_clock_locked()
    if not enabled and cancel is not None:
        cancel.set()
    _append_log("Background computation enabled." if enabled else "Background computation switched off.")


def set_paused(paused: bool) -> None:
    global _paused
    with _lock:
        if not _enabled:
            return
        _paused = paused
        source_cache.set_background_refresh(not paused)
        cancel = _cancel
        # Unpausing during foreground work: say that it waits, not "idle" (Start looked dead).
        _tick_run_clock_locked()
        _status["state"] = "paused" if paused else ("foreground" if _foreground_count else "idle")
        _tick_run_clock_locked()
    if paused and cancel is not None:
        cancel.set()
    _append_log("Background computation paused." if paused else "Background computation resumed.")


def foreground_started() -> None:
    """Foreground work begins: stop the background planner completely (cooperative cancel, also
    kills its Rust processes) so the foreground job gets the whole machine."""
    global _foreground_count
    with _lock:
        _foreground_count += 1
        first = _foreground_count == 1
        cancel = _cancel
        if first and _enabled and not _paused:
            _tick_run_clock_locked()
            _status.update(state="foreground", message="", zone="", error="")
            _tick_run_clock_locked()
    if first:
        if cancel is not None:
            cancel.set()
        _append_log("Foreground work running - background computation paused.")


def foreground_finished() -> None:
    """Foreground work ended; when the last one is done the interrupted plan starts again."""
    global _foreground_count
    with _lock:
        _foreground_count = max(0, _foreground_count - 1)
        resume = _foreground_count == 0
        path = _last_source
        if resume and _status["state"] == "foreground":
            _tick_run_clock_locked()
            _status.update(state="idle")
            _tick_run_clock_locked()
    if resume:
        _append_log("Foreground work finished.")
        if path is not None:
            request_replan(path)


def request_replan(source: "Path | dict[str, Any]") -> None:
    """Supersede stale work and start one low-priority plan - from the saved config file (a
    Path) or from the editor's current, possibly unsaved form data (a dict, same shape as the
    file). Planning only fills content-addressed caches, so planning unsaved edits is harmless
    and has them ready by the time they are saved and used."""
    global _cancel, _thread, _last_source
    is_form = isinstance(source, dict)
    with _lock:
        _last_source = source if is_form else Path(source)
        if _cancel is not None:
            _cancel.set()
        if not _enabled or _paused or _foreground_count > 0:
            return
        if not is_form and not Path(source).is_file():
            return
        cancel = threading.Event()
        _cancel = cancel
        thread = threading.Thread(
            target=_supervise_plan, args=(_last_source, cancel, _workers_locked()),
            name="radiohorizon-background-planner", daemon=True,
        )
        _thread = thread
        # At once, not when the planner process reports it: starting that process and loading
        # the config takes seconds, and until then Start looked dead (status "idle").
        # units_done/units_total stay as they were: the new plan reports today's finished
        # zones right after loading the config, so the bar continues instead of falling to 0.
        _tick_run_clock_locked()
        _status.update(state="running", message=PREPARING_MESSAGE, zone="", error="", data=DATA_FETCHING)
        _tick_run_clock_locked()
        thread.start()
    _append_log(f"New planning started: {'form (unsaved)' if is_form else source}")


# Status texts are i18n.message()s: the GUI's background status bar shows them in its
# language (config_gui renders them); the log lines below stay English.
PREPARING_MESSAGE = i18n.message("Planung wird vorbereitet …")


def _plan_units(cpgen_config: Any, codeplug: Any, dok_data: Any) -> set[tuple[str, str]]:
    """The (zone name, device parameters) units this codeplug's coverage phase computes -
    same selection rules as cpgen.build_codeplug_channels()'s coverage_jobs. Two codeplugs
    with the same zone and the same Radio Horizon parameters share one unit (one cache entry)."""
    import config
    import codeplug as codeplug_module
    import radiohorizon_zones

    filters = codeplug.zone_filters
    assumptions = radiohorizon_zones.coverage_assumptions(cpgen_config, codeplug)
    units: set[tuple[str, str]] = set()

    def add(kind: str, key: str, name: str, shape: str = "") -> None:
        quality = config.zone_coverage_quality(filters, kind, key)
        if quality is not None:
            units.add((name, f"{assumptions!r}|{quality}|{shape}"))

    for entry in codeplug_module.enabled_geo_zone_entries(filters):
        if entry.get("name"):
            # The zone's own definition too: a reshaped zone keeping its name is a new unit
            # (see _completed_units_today()).
            shape = hashlib.sha256(json.dumps(entry, sort_keys=True, default=str).encode()).hexdigest()[:16]
            add("geo", str(entry["name"]), f"GEO: {entry['name']}", shape)
    _groups, cells, dok_names, distrikte, _sites = dok_data
    for dok in sorted(set(filters.get("dok_zones") or ())):
        if cells.get(dok):
            # The neighbour degree changes the zone's area (codeplug.dok_zone_members()).
            add("dok", dok, f"DOK: {dok} {dok_names.get(dok, '')}".strip(),
                f"neighbors={codeplug_module.dok_neighbor_degree(filters)}")
    for distrikt in sorted(set(filters.get("dok_distrikt_zones") or ())):
        if any(cell and distrikte.get(dok) == distrikt for dok, cell in cells.items()):
            add("distrikt", distrikt, f"Distrikt: {distrikt}")
    return units


def _repeater_data_stamp(cpgen_config: Any, definitions: list[Any]) -> str:
    """Hash of every source cache's mtime for the plan's countries
    (repeater_sources.cache_fingerprint()). Owner: after RepeaterBook's cache was invalidated
    and fetched again, the background did not run - its units were "done today" against the
    old data."""
    import repeater_sources

    countries = set(cpgen_config.zone_settings.get("countries") or [])
    for _backend, codeplug in definitions:
        countries.update(codeplug.zone_filters.get("countries") or [])
    sources = cpgen_config.repeater_sources()
    stamp = {country: repeater_sources.cache_fingerprint(sources, country) for country in sorted(countries)}
    return hashlib.sha256(json.dumps(stamp, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _completed_units_today(cache_dir: Path, data_stamp: str) -> set[tuple[str, str]]:
    """(zone, parameters) units an earlier plan finished today. A replan (every form edit,
    the end of each foreground job) used to rebuild every codeplug from the first one, so
    codeplugs late in the list were rarely reached before the next replan; a codeplug whose
    units are all in here is skipped instead. Today only and only for the same repeater
    data (`data_stamp`, _repeater_data_stamp()): new data means computing again."""
    try:
        data = json.loads(_state_path(cache_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if data.get("completed_day") != time.strftime("%Y-%m-%d") or data.get("completed_data") != data_stamp:
        return set()
    return {(str(name), str(sig)) for name, sig in data.get("completed_units") or []}


def _last_heard_key(codeplug: Any, model: Any, codeplug_label: str) -> str | None:
    """What one codeplug's Last Heard/RadioID warm-up depends on, or None when it has none to
    do (no geo-, DOK or Distrikt zone with static TGs or heard contacts, or an FM-only device - the
    build strips both there). Lets the warmer skip a codeplug it already did today without
    building it - the build alone printed every zone warning again on each replan (owner:
    "Hintergrund 100 % fertig, aber trotzdem Aktivität im Log")."""
    from codeplug import enabled_geo_zone_entries

    entries = [
        entry for entry in enabled_geo_zone_entries(codeplug.zone_filters)
        if (entry.get("read_static_talkgroups") or entry.get("collect_heard_contacts"))
    ]
    filters = codeplug.zone_filters
    dok_options = [bool(filters.get(key, True)) for key in ("dok_read_static_talkgroups", "dok_collect_heard_contacts")]
    dok_selection = [filters.get(key) or [] for key in ("dok_zones", "dok_distrikt_zones")]
    if any(dok_options) and any(dok_selection):
        entries.append({"dok": [dok_options, dok_selection, filters.get("dok_neighbor_degree")]})
    if not entries or "DMR" not in getattr(model, "modes", {"DMR"}):
        return None
    digest = hashlib.sha256(
        json.dumps([getattr(model, "name", ""), entries], sort_keys=True, default=str).encode()
    ).hexdigest()[:16]
    return f"{codeplug_label}|{digest}"


def _last_heard_done_today(cache_dir: Path) -> set[str]:
    """Last Heard keys (_last_heard_key()) warmed today - its snapshots are per day too."""
    try:
        data = json.loads(_state_path(cache_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if data.get("last_heard_day") != time.strftime("%Y-%m-%d"):
        return set()
    return {str(key) for key in data.get("last_heard_done") or []}


def _mark_last_heard_done(cache_dir: Path, key: str) -> None:
    done = _last_heard_done_today(cache_dir) | {key}
    _save_state(cache_dir, {"last_heard_day": time.strftime("%Y-%m-%d"), "last_heard_done": sorted(done)})


def forget_last_heard_done(cache_dir: Path) -> None:
    """After snapshots were deleted in Cache Management: today's warm-up runs again. Builds
    use recent older snapshots meanwhile, so nothing else would fetch today's."""
    _save_state(cache_dir, {"last_heard_done": []})


# The main pass and the Last Heard warmer thread both write the state file.
_STATE_LOCK = threading.Lock()


def _save_state(cache_dir: Path, data: dict[str, Any]) -> None:
    """Updates the given keys, keeping the others (progress, completed units and Last Heard
    are written at different moments, from two threads)."""
    with _STATE_LOCK:
        _save_state_locked(cache_dir, data)


def _save_state_locked(cache_dir: Path, data: dict[str, Any]) -> None:
    path = _state_path(cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        merged = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(merged, dict):
            merged = {}
    except (OSError, ValueError):
        merged = {}
    merged.update(data)
    source_cache.write_atomic(path, json.dumps(merged, indent=2).encode("utf-8"))


# Minimum pause between two repeaters that need a live BrandMeister request (static TGs or the
# Last Heard search) in the background. On top of the limits brandmeister.py already enforces:
# one live Last Heard search per repeater and day, static TGs cached for max_cache_age_days.
LAST_HEARD_MIN_INTERVAL_S = 5.0
# The same pause for what a build just used although it was due (_fetch_overdue()): shorter,
# to be through before the user closes the window. Without the grace the build would have made
# exactly these requests itself, with no pause at all.
OVERDUE_MIN_INTERVAL_S = 1.0
# In a row. Offline, every request fails after its timeout: give up instead of holding back the warm-up.
OVERDUE_MAX_FAILURES = 3


Report = Callable[..., None]
Log = Callable[..., None]


def _fetch_overdue(
    cpgen_config: Any, overdue: list[tuple[str, int]], cancel: threading.Event, log: Log,
) -> None:
    """First thing of a plan (owner: "im Hintergrund diese Abfrage zuerst, damit das möglichst
    vor Schließen des Programms kommt"): fetches what the last builds used past its due date
    (source_cache.overdue_today()), without building a codeplug to find out what is needed.
    Every answer is stored at once, so an interrupted run goes on where it stopped."""
    import brandmeister
    import cpgen
    import radiohorizon_zones
    import radioid

    try:
        client = brandmeister.Brandmeister(cpgen_config.brandmeister_config())
        pacer = cpgen._LivePacer(cancel, OVERDUE_MIN_INTERVAL_S)
        queries = [
            (kind, value) for kind, value in overdue
            if (kind == "static" and client.static_talkgroups_need_live_query(value))
            or (kind in ("ContextID", "DestinationID") and client.last_heard_needs_live_query(kind, value))
        ]
        users = [value for kind, value in overdue if kind == "user"]
        if queries:
            log(f"Fetching first what the last build used although it was due: {len(queries)} "
                "Last Heard/talkgroup queries.")
        due = radiohorizon_zones._time_gated()
        failed = 0
        for index, (kind, value) in enumerate(queries, start=1):
            if not pacer.wait():
                return
            try:
                if kind == "static":
                    client.get_static_talkgroups(value)
                else:
                    client.get_last_heard(kind, value)
                failed = 0
            except brandmeister.BrandmeisterError as exc:
                failed += 1
                log(f"Overdue {kind} {value} not fetched: {exc}", "WARNING")
                if failed >= OVERDUE_MAX_FAILURES:
                    log("Overdue queries stopped: BrandMeister does not answer.", "WARNING")
                    break
            pacer.done()
            if due() or index == len(queries):
                log(f"Overdue Last Heard/talkgroup queries: {index}/{len(queries)}.")
        if users and not cancel.is_set():
            log(f"Refreshing {len(users)} overdue DMR IDs.")
            radioid.Radioid(cpgen_config.radioid_config()).get_users_by_ids(
                users, cancel_event=cancel, min_miss_interval_s=cpgen.RADIOID_BACKGROUND_MIN_INTERVAL_S,
            )
            if not cancel.is_set():
                log("Overdue DMR IDs done.")
    except Exception as exc:  # noqa: BLE001 - optional; the normal warm-up follows
        if not cancel.is_set():
            log(f"Fetching overdue data failed ({type(exc).__name__}: {exc})", "WARNING")


def _warm_last_heard(
    cpgen_config: Any, codeplug: Any, model: Any, label: str, codeplug_label: str, cancel: threading.Event,
    report: Report, log: Log,
) -> bool:
    """Last Heard TG determination and heard-contact collection for this codeplug's geo-zone
    repeaters, in the background: fills the same per-day snapshots/caches a real generation
    reads, so its Last Heard steps find everything already there. Only geo-zones with the
    matching option take part (as in generation); failures are logged, never fatal for the plan.
    True when it ran through (then recorded for today - see _last_heard_key())."""
    import brandmeister
    import cpgen

    try:
        client = brandmeister.Brandmeister(cpgen_config.brandmeister_config())
        report(message=f"{codeplug_label}: Last Heard", zone="")
        static_talkgroup_sources, _names, active_usage = cpgen._collect_geo_zone_static_talkgroups(
            codeplug.zones, client, label, cancel_event=cancel, min_live_interval_s=LAST_HEARD_MIN_INTERVAL_S,
        )
        if cancel.is_set():
            return False
        # Contact collection (geo-zones with "collect heard contacts"): the same Last Heard
        # snapshots per repeater/TG plus the radioid.net resolution, filling the caches a real
        # generation reads. Same limits (daily snapshot per query, caches, rate-limit cooldown)
        # and the pacing above.
        import radioid

        # Same budget as generation, so only the IDs generation would resolve are looked up.
        static_talkgroup_sources = cpgen.drop_rare_talkgroups(
            codeplug, model, static_talkgroup_sources, active_usage, label
        )
        cpgen.add_heard_contacts(
            codeplug, model, static_talkgroup_sources, client,
            radioid.Radioid(cpgen_config.radioid_config()), label,
            cancel_event=cancel, min_live_interval_s=LAST_HEARD_MIN_INTERVAL_S,
        )
    except Exception as exc:  # noqa: BLE001 - optional warm-up
        if not cancel.is_set():
            log(f"{codeplug_label}: Last Heard TG lookup failed ({type(exc).__name__}: {exc})", "WARNING")
        return False
    if cancel.is_set():
        return False
    # Single failures are only logged by the collectors. Most repeaters without today's
    # snapshot means BrandMeister (or the network) was away: not done, the next plan retries.
    # A few are broken entries that would fail every time.
    devices = {
        device for option in ("read_static_talkgroups", "collect_heard_contacts")
        for device in cpgen.zone_brandmeister_devices(codeplug.zones, option)
    }
    missing = sum(client.last_heard_needs_live_query("ContextID", device) for device in devices)
    if missing * 2 > len(devices) or radioid.rate_limit_remaining_seconds() > 0:
        log(f"{codeplug_label}: Last Heard/RadioID incomplete ({missing} of {len(devices)} repeaters missing).",
            "WARNING")
        return False
    key = _last_heard_key(codeplug, model, codeplug_label)
    if key is not None:
        _mark_last_heard_done(cpgen_config.cache_dir, key)
    return True


def _last_heard_needed(cpgen_config: Any, codeplug: Any, model: Any, codeplug_label: str, log: Log) -> bool:
    """Whether the warmer has anything to do for this codeplug (see _last_heard_key())."""
    key = _last_heard_key(codeplug, model, codeplug_label)
    if key is None:
        return False
    if key in _last_heard_done_today(cpgen_config.cache_dir):
        log(f"{codeplug_label}: Last Heard/RadioID already done today - skipped.")
        return False
    return True


def _warm_cached_codeplugs_first(
    cpgen_config: Any, geo_client: Any, ov_channels: Any, ov_sites: Any, cept_data: Any,
    cancel: threading.Event, report: Report, log: Log, failed: list[str],
) -> "set[int] | None":
    """Quick first pass of the warmer thread, ahead of the Radio Horizon computation running
    beside it (owner: "Last Heard für alle Codeplugs vor der langen Radiohorizont-Berechnung,
    RadioID-Auflösung auch"): every
    codeplug whose zones are all cached already is built (cached_only() - an uncached zone
    skips the codeplug instead of computing it) and gets its Last Heard and RadioID warm-up
    now. Returns the indexes warmed (the main pass skips their warm-up), None if cancelled.
    Codeplugs whose data could not be fetched are added to `failed`."""
    import cpgen
    import repeater_sources
    import radiohorizon_zones

    warmed: set[int] = set()
    log("Last Heard/RadioID first for codeplugs with a complete Radio Horizon cache.")
    with radiohorizon_zones.cached_only():
        # Fresh definitions: a build fills its Codeplug in place; the main pass builds its own.
        for index, (backend, codeplug) in enumerate(cpgen_config.codeplugs(), start=1):
            if cancel.is_set():
                log("Background planning cancelled.")
                return None
            if backend is None:
                continue
            codeplug_label = f"{codeplug.callsign or '?'}-{codeplug.device_id or '?'}"
            label = f"BACKGROUND | {codeplug_label}"
            model = backend.resolved_model()
            if not _last_heard_needed(cpgen_config, codeplug, model, codeplug_label, log):
                warmed.add(index)  # nothing to do: the main pass must not hand it over either
                continue
            report(message=i18n.message("{codeplug}: Last Heard (vorab)", codeplug=codeplug_label), zone="")
            try:
                result = cpgen.build_codeplug_channels(
                    codeplug, model, repeater_sources.unattended_sources(cpgen_config.repeater_sources()),
                    cpgen_config.brandmeister_config(),
                    geo_client, ov_channels, ov_sites, cept_data, label,
                    coverage_cpgen_config=cpgen_config, cancel_event=cancel, failure_messages=[],
                )
            except radiohorizon_zones.ZoneCheckCancelled:
                if cancel.is_set():
                    log("Background planning cancelled.")
                    return None
                log(f"{codeplug_label}: Radio Horizon not cached yet - Last Heard follows afterwards.")
                continue
            except Exception as exc:  # noqa: BLE001 - the main pass reports real failures
                log(f"{codeplug_label}: early Last Heard skipped ({type(exc).__name__}: {exc}).", "WARNING")
                continue
            if result is None:
                continue
            if not _warm_last_heard(cpgen_config, codeplug, model, label, codeplug_label, cancel, report, log):
                failed.append(codeplug_label)
            if cancel.is_set():
                log("Background planning cancelled.")
                return None
            warmed.add(index)
    return warmed


def _last_heard_warmer(
    cpgen_config: Any, geo_client: Any, ov_channels: Any, ov_sites: Any, cept_data: Any,
    warm_queue: "queue.Queue[tuple[int, Any, Any, str, str] | None]",
    cancel: threading.Event, report: Report, log: Log, overdue_thread: threading.Thread,
) -> None:
    """Thread beside the main pass (owner: "geht statt vorher auch parallel?"): warms the
    cached codeplugs first, then each codeplug the main pass hands over (skipping those
    already warmed), until the None sentinel. Never raises - a failure only costs warm-up.
    Waits for _fetch_overdue() first: two threads would double the request rate. At the end
    reports whether the data is here (status "data")."""
    failed: list[str] = []
    try:
        overdue_thread.join()  # ends soon after `cancel`, at most one request later
        warmed = _warm_cached_codeplugs_first(
            cpgen_config, geo_client, ov_channels, ov_sites, cept_data, cancel, report, log, failed,
        )
        while True:
            item = warm_queue.get()
            if item is None or cancel.is_set() or warmed is None:
                if item is None or cancel.is_set():
                    break
                continue
            index, codeplug, model, label, codeplug_label = item
            if index not in warmed and _last_heard_needed(cpgen_config, codeplug, model, codeplug_label, log):
                if not _warm_last_heard(cpgen_config, codeplug, model, label, codeplug_label, cancel, report, log):
                    failed.append(codeplug_label)
    except Exception as exc:  # noqa: BLE001 - optional warm-up
        failed.append("")
        if not cancel.is_set():
            log(f"Last Heard preparation failed ({type(exc).__name__}: {exc})", "WARNING")
    if not cancel.is_set():
        report(data=DATA_FAILED if failed else DATA_DONE)
        log("Live data incomplete." if failed else "Live data complete - the program may be closed.")


def _run_plan(
    source: "Path | dict[str, Any]", cancel: threading.Event, worker_count: int, report: Report, log: Log,
    overdue: list[tuple[str, int]],
) -> None:
    """The plan, run inside the planner process: `report(**status)` and `log(message, level)`
    reach this module's status and log in the GUI process (see _supervise_plan())."""
    import config
    import cpgen
    import geoapi_world
    import radiohorizon_precompute

    is_form = isinstance(source, dict)
    config_path = "form (unsaved)" if is_form else source
    try:
        if is_form:
            raw = json.dumps(source, sort_keys=True, default=str).encode("utf-8")
        else:
            raw = source.read_bytes()
        fingerprint = hashlib.sha256(raw).hexdigest()
        try:
            cpgen_config = (
                config.CpgenConfig.from_dict(source) if is_form else config.CpgenConfig.load(source)
            )
            definitions = cpgen_config.codeplugs()
        except Exception as exc:  # noqa: BLE001
            if not is_form:
                raise
            # A form being typed into is often incomplete/invalid for a while - not an error to
            # report, the planner just waits for the next valid version.
            report(state="idle", message="", zone="", error="")
            log(f"Form cannot be planned yet ({type(exc).__name__}: {exc}).", "WARNING")
            return
        report(
            state="running", done=0, total=len(definitions), message="", error="",
            zone="", zones_done=0, zones_total=0,
        )
        log(f"Plan contains {len(definitions)} codeplug(s).")
        overdue_thread = threading.Thread(
            target=_fetch_overdue, args=(cpgen_config, overdue, cancel, log),
            name="overdue-fetch", daemon=True,
        )
        overdue_thread.start()
        import memory_store
        import radiohorizon_zones

        memory_store.STORE.configure(cpgen_config.memory_cache)
        radiohorizon_zones.remove_legacy_path_loss_index(cpgen_config.cache_dir, log)
        ov_sites, ov_channels = cpgen._load_ov_data()
        cept_data = cpgen._load_cept_frequencies()
        codeplug_units: dict[int, set[tuple[str, str]]] = {}
        try:
            dok_data = cpgen._dok_group_data([], ov_sites, [])
            for index, (backend, codeplug) in enumerate(definitions, start=1):
                if backend is not None:
                    codeplug_units[index] = _plan_units(cpgen_config, codeplug, dok_data)
        except Exception as exc:  # noqa: BLE001 - progress estimate only, planning still runs
            log(f"Progress scope not determinable: {exc}", "WARNING")
            codeplug_units = {}
        all_units = set().union(*codeplug_units.values()) if codeplug_units else set()
        dok_jobs: list[tuple[tuple[str, str], list[str], Any, Any]] = []
        if getattr(cpgen_config, "radiohorizon_background_scope", SCOPE_ALL_DOKS) == SCOPE_ALL_DOKS:
            try:
                dok_jobs = _all_dok_jobs(cpgen_config, definitions, ov_sites)
            except Exception as exc:  # noqa: BLE001 - the codeplugs' own zones still run
                log(f"All-DOK precomputation not plannable: {type(exc).__name__}: {exc}", "WARNING")
            all_units |= {unit for unit, _members, _cell, _assumptions in dok_jobs}
            try:
                report(dok_info=_dok_plan_info(cpgen_config, dok_jobs) if dok_jobs else {})
            except Exception as exc:  # noqa: BLE001 - only the tooltip's explanation
                log(f"All-DOK plan summary not determinable: {type(exc).__name__}: {exc}", "WARNING")
        data_stamp = _repeater_data_stamp(cpgen_config, definitions)
        done_today = _completed_units_today(cpgen_config.cache_dir, data_stamp)
        completed_units: set[tuple[str, str]] = done_today & all_units
        report(units_done=len(completed_units), units_total=len(all_units))
        log(f"{len(all_units)} unique zone/device parameter combination(s), "
            f"{len(completed_units)} of them already computed today.")

        def mark_units(units: set[tuple[str, str]]) -> None:
            new = (units & all_units) - completed_units
            if not new:
                return
            completed_units.update(new)
            done_today.update(new)
            report(state="running", units_done=len(completed_units))
            _save_state(cpgen_config.cache_dir, {
                "completed_day": time.strftime("%Y-%m-%d"),
                "completed_data": data_stamp,
                "completed_units": sorted([name, sig] for name, sig in done_today),
            })
        geo_client = geoapi_world.GeoApiWorld(cpgen_config.geoapi_world_config())
        import radiohorizon_zones

        with radiohorizon_precompute.worker_priority("background"),                 radiohorizon_zones.worker_limit(worker_count):
            # Last Heard/RadioID run in parallel (network-bound, beside the CPU-bound Radio
            # Horizon work): cached codeplugs first, then each codeplug as this pass builds it.
            warm_queue: "queue.Queue[tuple[int, Any, Any, str, str] | None]" = queue.Queue()
            warm_thread = threading.Thread(
                target=_last_heard_warmer,
                args=(cpgen_config, geo_client, ov_channels, ov_sites, cept_data, warm_queue, cancel, report, log,
                      overdue_thread),
                name="last-heard-warmer", daemon=True,
            )
            warm_thread.start()
            try:
                report(**{"pass": PASS_CODEPLUGS})
                _run_main_pass(
                    definitions, cpgen_config, geo_client, ov_channels, ov_sites, cept_data,
                    codeplug_units, completed_units, mark_units, warm_queue, cancel, report, log,
                    config_path, fingerprint,
                )
                # Nothing more to warm: the thread ends, and with it the data is complete, not
                # only after the All-DOK pass.
                warm_queue.put(None)
                if dok_jobs and not cancel.is_set():
                    report(**{"pass": PASS_ALL_DOKS})
                    _run_all_doks_pass(cpgen_config, ov_sites, dok_jobs, completed_units, mark_units, cancel, report, log)
            finally:
                warm_queue.put(None)
                if not cancel.is_set():
                    log("Radio Horizon done - waiting for Last Heard/RadioID.")
                warm_thread.join()
            if cancel.is_set():
                return
        report(**{"state": "done", "done": len(definitions), "message": "", "zone": "",
                  "units_done": len(all_units), "pass": ""})
        log("Background planning finished.")
    except Exception as exc:  # noqa: BLE001 - visible through Cache Management status
        if cancel.is_set():
            log("Background planning cancelled.")
            return
        report(state="error", error=f"{type(exc).__name__}: {exc}", message="", zone="")
        log(f"{type(exc).__name__}: {exc}", "ERROR")


def _all_dok_jobs(cpgen_config: Any, definitions: list, ov_sites: Any) -> list[tuple[tuple[str, str], list[str], Any, Any]]:
    """(unit, DOKs, cell, assumptions) for every OV cell and every Radio Horizon parameter
    set of the codeplugs with a DOK or Distrikt zone (the global one if there is none) - the
    parts a DOK or Distrikt zone of any neighbour degree is made of
    (codeplug.dok_zone_cell_parts()), so every such zone later reads its parts from the cache.
    Owner: a codeplug without DOK/Distrikt zones (DB9CR's "Home", 50 W/8 dBi/8 m) made every
    one of the 953 cells compute a second time for days; its own zones come from the
    codeplug pass anyway (DECISIONS #645)."""
    import dok_reachability
    import radiohorizon_zones

    quality = radiohorizon_zones.DEFAULT_MIN_DIRECTION_QUALITY_PERCENT
    parameter_sets: dict[str, Any] = {}
    for backend, codeplug in definitions:
        filters = getattr(codeplug, "zone_filters", None) or {}
        if backend is not None and (filters.get("dok_zones") or filters.get("dok_distrikt_zones")):
            assumptions = radiohorizon_zones.coverage_assumptions(cpgen_config, codeplug)
            parameter_sets.setdefault(repr(assumptions), assumptions)
    if not parameter_sets:
        assumptions = radiohorizon_zones.coverage_assumptions(cpgen_config, None)
        parameter_sets[repr(assumptions)] = assumptions
    return [
        ((f"DOK: {'/'.join(members)}", f"{key}|{quality}|cell"), members, cell, assumptions)
        # Best link first: what does not reach a cell there is decided for every weaker radio too.
        for key, assumptions in sorted(parameter_sets.items(), key=lambda item: -_best_link_db(item[1], quality))
        for members, cell in dok_reachability.host_cells(ov_sites)
    ]


def _best_link_db(assumptions: Any, quality: float) -> float:
    import radiohorizon_zones

    return max(radiohorizon_zones.maximum_link_loss_db(
        assumptions.repeater_station,
        radiohorizon_zones.station_at(assumptions.radio_station, assumptions.radio_powers_w, mhz), quality,
    ) for mhz in (145.0, 435.0))


def _dok_plan_info(cpgen_config: Any, jobs: "list[tuple[tuple[str, str], list[str], Any, Any]]") -> dict[str, Any]:
    """Why the All-DOK pass still computes although cpgen ships a reachability list per OV
    cell (owner: the progress tooltip explains what came precomputed and what is computed
    again): the list holds a new user's default Radio Horizon parameters and the keyless
    sources only (dok_reachability), so a parameter set off the defaults computes every cell
    in full, and the repeaters of a source the list was not built from are computed in each
    cell. Plain data - the GUI words it."""
    import dok_reachability
    import radiohorizon_zones

    sets = {repr(assumptions): assumptions for _unit, _members, _cell, assumptions in jobs}
    shipped = dok_reachability.shipped_sources()
    enabled = list(cpgen_config.repeater_sources())
    return {
        "cells": len({tuple(members) for _unit, members, _cell, _assumptions in jobs}),
        "sets": len(sets),
        "custom_sets": sum(not radiohorizon_zones.shipped_list_serves(assumptions) for assumptions in sets.values()),
        "built": dok_reachability.shipped_built(),
        "shipped_sources": sorted(source.label for source in enabled if source.key in shipped),
        "extra_sources": sorted(source.label for source in enabled if source.key not in shipped),
    }


def _run_all_doks_pass(
    cpgen_config: Any, ov_sites: Any, jobs: "list[tuple[tuple[str, str], list[str], Any, Any]]",
    completed_units: "set[tuple[str, str]]", mark_units: Callable[[set[tuple[str, str]]], None],
    cancel: threading.Event, report: Report, log: Log,
) -> None:
    """Computes every OV cell not done today with the user's sources, API-key ones
    included. The shipped list is built from keyless sources only (dok_reachability); its
    verdicts are taken and only the repeaters it does not know are computed, so this adds
    RepeaterBook/repeatermap.de repeaters to what is already there."""
    import copernicus_dem
    import dok_reachability
    import radiohorizon_zones
    import repeater_sources
    import repeaters as repeaters_module

    pending = [job for job in jobs if job[0] not in completed_units]
    if not pending:
        log(f"All DOKs: {len(jobs)} OV cell(s) already computed today.")
        return
    label = i18n.message("Alle DOKs")
    report(state="running", message=label, zone="", zones_done=0, zones_total=len(pending))
    sources = repeater_sources.unattended_sources(cpgen_config.repeater_sources())
    countries = dok_reachability.countries_in_reach(ov_sites, cpgen_config.cache_dir)
    repeaters: list[Any] = []
    for country in countries:
        if cancel.is_set():
            return
        repeaters.extend(repeaters_module.cached_country_repeaters(country, sources))
    log(f"All DOKs: {len(pending)} of {len(jobs)} OV cell(s) to check, "
        f"{len(repeaters)} repeaters from {len(countries)} countries.")
    # Owner: "953 of 953 to compute" read as every cell computed again in full - say that
    # only the repeaters the shipped list does not know are computed (DECISIONS #647).
    shipped_names = sorted(
        source.label for source in sources if source.key in dok_reachability.shipped_sources()
    )
    other_names = sorted(
        source.label for source in sources if source.key not in dok_reachability.shipped_sources()
    )
    log(f"All DOKs: per cell the shipped DOK list (as of {dok_reachability.shipped_built()}, sources "
        f"{', '.join(shipped_names) or '-'}) decides every repeater it knows; only the others are "
        f"computed - repeaters of {', '.join(other_names) or 'no other source'}, and repeaters new or "
        "changed since the list was built. A cell is checked as long as at least one of its "
        "candidates is not in the list.")
    shipped_total = 0
    computed_total = 0
    unshipped: list[Any] = []
    elevations = copernicus_dem.CopernicusDem(cpgen_config.copernicus_dem_config())
    quality = radiohorizon_zones.DEFAULT_MIN_DIRECTION_QUALITY_PERCENT
    due = radiohorizon_zones._time_gated()
    for position, (unit, members, cell, assumptions) in enumerate(pending, start=1):
        if cancel.is_set():
            log("All DOKs: cancelled.")
            return
        report(state="running", message=label, zone=unit[0], zones_done=position - 1, zones_total=len(pending))
        try:
            result = dok_reachability.compute_cell(
                members, cell, repeaters, assumptions, quality, elevations, cpgen_config.cache_dir,
                use_shipped=True, progress=lambda message: log(f"BACKGROUND | {message}"),
                cancel_event=cancel,
            )
        except Exception as exc:  # noqa: BLE001 - one cell must not stop the others
            if cancel.is_set():
                return
            log(f"All DOKs: {unit[0]} skipped ({type(exc).__name__}: {exc}).", "WARNING")
            continue
        mark_units({unit})
        shipped_total += result.shipped_verdict_count
        computed_total += result.computed_count
        unshipped.extend(result.unshipped_repeaters)
        # Owner: per OV zone how many repeaters it has and how many were computed anew.
        cached = max(0, result.outside_candidate_count - result.shipped_verdict_count - result.computed_count)
        log(f"All DOKs: {unit[0]}: {result.inside_count} repeaters inside, "
            f"{result.outside_candidate_count} candidates outside - {result.shipped_verdict_count} "
            f"from the shipped list, {cached} from the cache, {result.computed_count} computed anew; "
            f"{result.accepted_outside_count} outside reach the zone.")
        if due():
            log(f"All DOKs: {position}/{len(pending)} OV cell(s) checked; repeater verdicts so far "
                f"{shipped_total} from the shipped list, {computed_total} computed anew.")
    report(state="running", message=label, zone="", zones_done=len(pending), zones_total=len(pending))
    log(f"All DOKs: {len(pending)} OV cell(s) checked; repeater verdicts {shipped_total} from the "
        f"shipped list, {computed_total} computed anew.")
    summary = radiohorizon_zones.unshipped_summary(unshipped)
    if summary is not None:
        log(f"All DOKs: {i18n.render(summary, translate=i18n.english)}")


def _run_main_pass(
    definitions: list, cpgen_config: Any, geo_client: Any, ov_channels: Any, ov_sites: Any,
    cept_data: Any, codeplug_units: "dict[int, set[tuple[str, str]]]",
    completed_units: "set[tuple[str, str]]",
    mark_units: Callable[[set[tuple[str, str]]], None],
    warm_queue: "queue.Queue[tuple[int, Any, Any, str, str] | None]",
    cancel: threading.Event, report: Report, log: Log, config_path: Any, fingerprint: str,
) -> None:
    """Builds every codeplug (computing Radio Horizon results) and hands each built one to
    the Last Heard warmer thread."""
    import cpgen
    import repeater_sources

    for index, (backend, codeplug) in enumerate(definitions, start=1):
        if cancel.is_set():
            log("Background planning cancelled.")
            return
        if backend is None:
            continue
        model = backend.resolved_model()
        codeplug_label = f"{codeplug.callsign or '?'}-{codeplug.device_id or '?'}"
        # GenerationWorker redirects process-wide stdout/stderr while its dialog is
        # open. Idle-planner output from this independent thread therefore appears
        # in that same log and must identify its origin on every prefixed line.
        label = f"BACKGROUND | {codeplug_label}"
        current_units = codeplug_units.get(index, set())
        if current_units and current_units <= completed_units:
            # Its Radio Horizon results are cached; Last Heard/RadioID come from the warmer's
            # cached-first pass. Building it again would only delay the codeplugs still missing.
            log(f"{codeplug_label}: already computed today - skipped.")
            report(state="running", done=index, message=codeplug_label, zone="", zones_done=0, zones_total=0)
            continue
        log(f"{codeplug_label}: preparation started.")
        report(state="running", message=codeplug_label, zone="")

        logged = {"text": "", "key": ("", ""), "at": 0.0}

        def progress(event: Any) -> None:
            if cancel.is_set():
                return
            if event.phase == "zone" and event.status == "done" and event.zone:
                mark_units({unit for unit in current_units if unit[0] == event.zone})
            report(
                state="running", message=codeplug_label, zone=event.zone,
                zones_done=event.zones_done, zones_total=event.zones_total,
                computing=generation_progress.is_computing(event),
            )
            phase = i18n.english(PHASE_LABELS.get(event.phase, event.phase))
            amount = f" {event.done}/{event.total}" if event.total else ""
            zone = f" – {event.zone}" if event.zone else ""
            text = f"{codeplug_label}: {phase}{amount}{zone}"
            # The worker repeats identical progress events (e.g. "1194/1194" over and
            # over once a phase is complete) and can send them many times a second:
            # log only changed text, at most once per second - except immediately
            # when the phase or zone changes.
            key = (str(event.phase), str(event.zone))
            now = time.monotonic()
            if text != logged["text"] and (key != logged["key"] or now - logged["at"] >= 1.0):
                logged.update(text=text, key=key, at=now)
                log(text)

        failure_messages: list[str] = []
        try:
            result = cpgen.build_codeplug_channels(
                codeplug, model, repeater_sources.unattended_sources(cpgen_config.repeater_sources()),
                cpgen_config.brandmeister_config(),
                geo_client, ov_channels, ov_sites, cept_data, label,
                coverage_cpgen_config=cpgen_config, cancel_event=cancel,
                zone_progress=progress, failure_messages=failure_messages,
            )
        except Exception as exc:  # noqa: BLE001 - one broken codeplug must not stop the others
            if cancel.is_set():
                log(f"{codeplug_label}: background planning cancelled.")
                return
            # Owner: codeplugs that do not build are skipped, the others go on. No Last Heard/
            # RadioID warm-up for it either: its zones (and so its repeaters) are unknown.
            log(f"{codeplug_label}: skipped - generation failed ({type(exc).__name__}: {exc}).", "WARNING")
            report(done=index, message=codeplug_label, zone="", zones_done=0, zones_total=0)
            continue
        if cancel.is_set():
            log(f"{codeplug_label}: background planning cancelled.")
            return
        if result is None:
            # The Radio Horizon results this planner exists for were already computed
            # and cached (they are filled while the zones are built); what failed is the
            # final channel/zone assembly - a configuration problem (e.g. a zone over the
            # device's channel limit) that real generation would report too. That must
            # not stop the plan for the remaining codeplugs, so log it and go on.
            reason = failure_messages[-1] if failure_messages else "no channels generated"
            log(
                f"{codeplug_label}: Radio Horizon precomputation done, but codeplug "
                f"generation would fail: {reason}", "WARNING",
            )
        mark_units(current_units)
        if result is not None:
            warm_queue.put((index, codeplug, model, label, codeplug_label))
        report(done=index, message=codeplug_label, zone="", zones_done=0, zones_total=0)
        log(f"{codeplug_label}: preparation finished ({index}/{len(definitions)}).")
        _save_state(cpgen_config.cache_dir, {
            "config_path": str(config_path), "fingerprint": fingerprint,
            "done": index, "total": len(definitions), "updated_at": time.time(),
        })


# Seconds a cancelled planner process gets to stop cooperatively (it also stops its Rust
# processes) before it is killed.
CANCEL_GRACE_S = 30.0
# Seconds the exit handler waits for running planner processes to stop.
EXIT_GRACE_S = 5.0


def _supervise_plan(source: "Path | dict[str, Any]", cancel: threading.Event, worker_count: int) -> None:
    """Runs one plan in its own process and relays its status, log and console output here.
    Blocks in connection.wait() (no GIL held) between messages, so it costs the GUI nothing."""
    context = multiprocessing.get_context("spawn")
    events_in, events_out = context.Pipe(duplex=False)
    control_in, control_out = context.Pipe(duplex=False)
    process = context.Process(
        target=_child_main, args=(source, events_out, control_in, worker_count, source_cache.overdue_today()),
        name="radiohorizon-background-planner", daemon=True,
    )
    try:
        process.start()
    except Exception as exc:  # noqa: BLE001 - visible in status and log
        _apply_report(cancel, {"state": "error", "error": f"{type(exc).__name__}: {exc}", "message": "", "zone": ""})
        _append_log(f"Planner process could not be started: {type(exc).__name__}: {exc}", "ERROR")
        return
    events_out.close()
    control_in.close()
    with _lock:
        _processes.append(process)
    finished = False
    cancel_deadline: float | None = None
    try:
        while True:
            ready = mp_connection.wait([events_in, process.sentinel], timeout=0.25)
            if events_in in ready:
                try:
                    message = events_in.recv()
                except (EOFError, OSError):
                    ready = [process.sentinel]
                else:
                    finished |= _handle_child_message(cancel, message)
                    continue
            if process.sentinel in ready:
                break
            if cancel.is_set():
                if cancel_deadline is None:
                    cancel_deadline = time.monotonic() + CANCEL_GRACE_S
                    try:
                        control_out.send("cancel")
                    except (OSError, EOFError):
                        pass
                elif time.monotonic() > cancel_deadline:
                    process.kill()
                    _append_log("Planner process did not respond to cancellation and was terminated.", "WARNING")
                    break
        process.join(timeout=5)
        if not finished and not cancel.is_set():
            error = f"Planner process ended unexpectedly (exit code {process.exitcode})"
            _apply_report(cancel, {"state": "error", "error": error, "message": "", "zone": ""})
            _append_log(error, "ERROR")
    finally:
        with _lock:
            if process in _processes:
                _processes.remove(process)
        for conn in (events_in, control_out):
            conn.close()


def _handle_child_message(cancel: threading.Event, message: tuple) -> bool:
    """Applies one message of the planner process; True for its final "finished"."""
    kind = message[0]
    if kind == "status":
        _apply_report(cancel, message[1])
    elif kind == "log":
        _append_log(message[1], message[2])
    elif kind == "output":
        # Same path as when the plan ran in this process: the GUI's stdout/stderr sink.
        stream = sys.stderr if message[1] == "stderr" else sys.stdout
        if stream is not None:
            stream.write(message[2])
    elif kind == "finished":
        return True
    return False


def _apply_report(cancel: threading.Event, updates: dict[str, Any]) -> None:
    """Only the current, not cancelled plan may change the status - a superseded or paused
    one would otherwise overwrite the newer state."""
    with _lock:
        if _cancel is cancel and not cancel.is_set():
            if "units_total" in updates and updates["units_total"] != _status["units_total"]:
                _unit_samples.clear()
            _tick_run_clock_locked()
            _status.update(updates)
            _tick_run_clock_locked()
            clock = _tick_run_clock_locked()
            if "units_done" in updates and (
                not _unit_samples or _unit_samples[-1][1] != int(updates["units_done"])
            ):
                _unit_samples.append((clock, int(updates["units_done"])))


class _PipeWriter:
    """stdout/stderr of the planner process: complete lines go to the GUI process."""

    encoding = "utf-8"

    def __init__(self, send: Callable[[tuple], None], name: str):
        self._send = send
        self._name = name
        self._buffer = ""
        # The main pass and the Last Heard warmer thread print concurrently.
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        with self._lock:
            self._buffer += text
            if "\n" in self._buffer:
                complete, self._buffer = self._buffer.rsplit("\n", 1)
                self._send(("output", self._name, complete + "\n"))
        return len(text)

    def flush(self) -> None:
        with self._lock:
            if self._buffer:
                self._send(("output", self._name, self._buffer))
                self._buffer = ""

    def isatty(self) -> bool:
        return False


def _lower_process_priority() -> None:
    """Below-normal priority, like the Rust prewarm processes - the GUI stays first."""
    try:
        if os.name == "nt":
            import ctypes

            below_normal = 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), below_normal)
        else:
            os.nice(10)
    except Exception:  # noqa: BLE001 - priority is an optimization only
        pass


def _child_main(
    source: "Path | dict[str, Any]", events: Any, control: Any, worker_count: int,
    overdue: list[tuple[str, int]],
) -> None:
    """Entry point of the planner process. A "cancel" from the GUI process - or the control
    pipe closing because the GUI process is gone - cancels cooperatively, so the plan stops
    its Rust processes itself."""
    _lower_process_priority()
    # A spawned process starts with the default language; zone names follow the saved one.
    i18n.load_language_preference()
    cancel = threading.Event()
    send_lock = threading.Lock()

    def send(message: tuple) -> None:
        with send_lock:
            try:
                events.send(message)
            except (OSError, EOFError):
                cancel.set()  # GUI process gone

    def listen() -> None:
        try:
            while control.recv() != "cancel":
                pass
        except (EOFError, OSError):
            pass
        cancel.set()

    sys.stdout = _PipeWriter(send, "stdout")
    sys.stderr = _PipeWriter(send, "stderr")
    threading.Thread(target=listen, name="planner-control", daemon=True).start()
    try:
        _run_plan(
            source, cancel, worker_count,
            report=lambda **updates: send(("status", updates)),
            log=lambda message, level="INFO": send(("log", message, level)),
            overdue=overdue,
        )
    finally:
        for stream in (sys.stdout, sys.stderr):
            stream.flush()
        send(("finished",))


def _stop_processes_at_exit() -> None:
    """Cooperative stop of running planner processes before this process exits; registered
    after multiprocessing's own handler, so it runs first (atexit is LIFO) - that one would
    only terminate them hard."""
    with _lock:
        cancel = _cancel
        processes = list(_processes)
    if not processes:
        return
    if cancel is not None:
        cancel.set()
    deadline = time.monotonic() + EXIT_GRACE_S
    for process in processes:
        process.join(timeout=max(0.0, deadline - time.monotonic()))


import atexit  # noqa: E402 - registered last on purpose, see _stop_processes_at_exit()
import multiprocessing.util  # noqa: E402,F401 - makes sure its exit handler is registered first

atexit.register(_stop_processes_at_exit)
