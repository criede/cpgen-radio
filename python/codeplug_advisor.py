"""Recommendations without AI (phase 1b/1c/1d of the assistant plan): simulate a config
change, propose fixes for a codeplug over its device limits, and propose ways to use free
space. The chat assistant and the MCP server call the same functions - the model only
explains and picks, it never computes capacities itself.

Every proposal is simulated with the real assembly path (cpgen.assemble_codeplug()), so the
numbers shown are what a real run would produce, with two deliberate gaps, both stated in
the result: the live BrandMeister extras (cluster roaming, static talkgroups, heard
contacts) are skipped (`live_extras=False`, minutes of per-repeater lookups and not what a
proposal changes), and Radio Horizon zones are taken from the cache only - a proposal that
would need a new propagation calculation is simulated without coverage and marked
approximate. Nothing here writes a file."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

import codeplug as codeplug_module
import codeplug_analysis
import config
import config_tools
import cpgen
import i18n
import radiohorizon_zones
import source_cache

# Free space a proposal to grow the codeplug leaves at least (owner decision in the plan:
# "reserve ~90 %" - grow to at most 90 % of each limit, so the next live-data update with a
# few new repeaters does not immediately break the codeplug).
EXPANSION_RESERVE_PERCENT = 90.0
# Greedy combination depth when no single change makes a codeplug fit.
MAX_COMBINED_STEPS = 3
GEO_SHRINK_FACTOR = 0.7
GEO_GROW_FACTOR = 1.3

ProgressCallback = Callable[[int, int, str], None]
# Owner: the variants to try are listed up front and checked off as they finish. Events:
# {"event": "planned", "round": n, "summaries": [...]} before a round, and
# {"event": "result", "round": n, "index": i, "ok", "fits", "channels", "violations"} after each one.
VariantCallback = Callable[[dict[str, Any]], None]


@dataclass
class SimulationResult:
    codeplug: str
    ok: bool
    failure: str = ""
    approximate: bool = False
    channels: int = 0
    zones: int = 0
    usages: list[codeplug_analysis.LimitUsage] = field(default_factory=list)
    diagnosis: codeplug_analysis.Diagnosis | None = None
    candidates: list = field(default_factory=list)  # every repeater considered (provenance)
    built: Any = None  # the assembled codeplug (explain_repeater needs it)
    model: Any = None

    @property
    def violations(self) -> list[codeplug_analysis.LimitUsage]:
        return codeplug_analysis.violations(self.usages)

    @property
    def fits(self) -> bool:
        return self.ok and not self.violations

    def overload(self) -> float:
        """Sum of how far each violated limit is exceeded, relative - smaller is closer to fitting."""
        if not self.ok:
            return float("inf")
        return sum((row.used - row.maximum) / max(1, row.maximum) for row in self.violations)

    def max_percent(self, keys: tuple[str, ...] = ("channels", "zones")) -> float:
        rows = [row for row in self.usages if row.key in keys and not row.scope]
        return max((row.percent for row in rows), default=0.0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "codeplug": self.codeplug,
            "ok": self.ok,
            "failure": self.failure,
            "approximate": self.approximate,
            "fits": self.fits,
            "channels": self.channels,
            "zones": self.zones,
            "diagnosis": self.diagnosis.as_dict() if self.diagnosis else None,
        }


@dataclass
class Recommendation:
    change: config_tools.ConfigChange
    result: SimulationResult
    baseline_channels: int
    steps: int = 1

    @property
    def channels_lost(self) -> int:
        return max(0, self.baseline_channels - self.result.channels)

    @property
    def channels_gained(self) -> int:
        return max(0, self.result.channels - self.baseline_channels)

    def as_dict(self, before: dict[str, Any]) -> dict[str, Any]:
        return {
            **self.change.as_dict(before),
            "fits": self.result.fits,
            "approximate": self.result.approximate,
            "channels": self.result.channels,
            "zones": self.result.zones,
            "channels_lost": self.channels_lost,
            "channels_gained": self.channels_gained,
            "steps": self.steps,
            "remaining_violations": [row.as_dict() for row in self.result.violations],
        }


class Advisor:
    """One advisor session for one config mapping: loads the shared generation context
    (talkgroup catalog, OV data, ...) once and reuses it for every simulation."""

    def __init__(self, data: dict[str, Any], *, cancel_event: threading.Event | None = None):
        self.data = data
        self.cancel_event = cancel_event
        self._context: cpgen.GenerationContext | None = None
        # Merged repeaters per country, shared by every simulation of this session.
        self._repeater_memo: dict = {}
        # The baseline without coverage, computed once when a variant needs it.
        self._approximate_baseline: SimulationResult | None = None
        # (OV sites, DOK -> Ortsverband name) for the DOK-to-geo-zone proposal.
        self._ov_cache: tuple[list[Any], dict[str, str]] | None = None

    def _context_for(self, cpgen_config: config.CpgenConfig) -> cpgen.GenerationContext:
        if self._context is None:
            self._context = cpgen.generation_context(cpgen_config)
        # Sources and coverage settings come from the simulated config; the catalogs and
        # static data are the same for every variant.
        return dataclasses.replace(
            self._context, cpgen_config=cpgen_config, repeater_sources=cpgen_config.repeater_sources(),
            brandmeister_config=cpgen_config.brandmeister_config(),
        )

    def _cancelled(self) -> bool:
        return self.cancel_event is not None and self.cancel_event.is_set()

    @staticmethod
    def _codeplug_pair(cpgen_config: config.CpgenConfig, name: str):
        """(backend_config, codeplug) of codeplug `name`, or None."""
        for backend_config, codeplug in cpgen_config.codeplugs(ignore_overrides=not cpgen_config.expert_mode):
            if codeplug_module.same_codeplug_name(f"{codeplug.callsign or '?'}-{codeplug.device_id or '?'}", name):
                return backend_config, codeplug
        return None

    def _model(self, data: dict[str, Any], name: str):
        """The device model of codeplug `name`, None when it cannot be resolved."""
        pair = self._codeplug_pair(config.CpgenConfig.from_dict(copy.deepcopy(data)), name)
        if pair is None:
            return None
        try:
            return pair[0].resolved_model()
        except Exception:  # noqa: BLE001 - the simulation reports a broken model itself
            return None

    def simulate(self, data: dict[str, Any], name: str, *, coverage: bool = True) -> SimulationResult:
        """`coverage=False` computes without Radio Horizon, like a variant whose coverage
        is not cached yet (approximate) - the comparison base for such a variant."""
        cpgen_config = config.CpgenConfig.from_dict(copy.deepcopy(data))
        pair = self._codeplug_pair(cpgen_config, name)
        if pair is None:
            return SimulationResult(name, ok=False, failure=f"no codeplug named {name!r}")
        backend_config, codeplug = pair
        ctx = self._context_for(cpgen_config)
        approximate = False
        candidates: list = []
        try:
            with radiohorizon_zones.cached_only(), cpgen.country_repeater_memo(self._repeater_memo):
                try:
                    if not coverage:
                        raise radiohorizon_zones.ZoneNotCached("coverage not wanted")
                    built, model, _total = cpgen.assemble_codeplug(
                        ctx, backend_config, copy.deepcopy(codeplug), name, live_extras=False,
                        collect_all_repeaters=candidates, cancel_event=self.cancel_event,
                    )
                except radiohorizon_zones.ZoneNotCached:
                    approximate = True
                    candidates = []
                    built, model, _total = cpgen.assemble_codeplug(
                        ctx, backend_config, copy.deepcopy(codeplug), name, live_extras=False,
                        with_coverage=False, collect_all_repeaters=candidates,
                        cancel_event=self.cancel_event,
                    )
        except cpgen.AssemblyFailed as exc:
            return SimulationResult(name, ok=False, failure=exc.message or "assembly failed", approximate=approximate)
        usages = codeplug_analysis.limit_usages(built, model)
        return SimulationResult(
            name, ok=True, approximate=approximate, channels=len(built.channels), zones=len(built.zones),
            usages=usages, diagnosis=codeplug_analysis.diagnose(built, model), candidates=candidates,
            built=built, model=model,
        )

    # --- candidates -------------------------------------------------------------------------

    def _shrink_candidates(self, data: dict[str, Any], name: str, baseline: SimulationResult) -> list[config_tools.ConfigChange]:
        """Changes that each remove load, chosen from where the load actually comes from."""
        changes: list[config_tools.ConfigChange] = []
        value = config_tools.effective_zone_value
        kinds = baseline.diagnosis.by_kind() if baseline.diagnosis else {}
        targeted = any(kind in kinds for kind in ("geo", "dok", "distrikt", "hotspot"))
        if kinds.get("country") and value(data, name, "generate_country_zones", True) is not False:
            if targeted and not value(data, name, "restrict_country_zones_to_other_zones", False):
                changes.append(config_tools.set_flag(
                    data, name, "restrict_country_zones_to_other_zones", True,
                    i18n.message("Länderzonen nur mit Relais, die keine andere Zone schon hat"), ["shrink"],
                ))
            if targeted:
                changes.append(config_tools.set_flag(
                    data, name, "generate_country_zones", False,
                    i18n.message("Keine Länderzonen mehr (nur Geo-/OV-/Distrikt-Zonen)"), ["shrink"],
                ))
        countries = value(data, name, "countries", []) or []
        if len(countries) > 1:
            changes.extend(config_tools.remove_country(data, name, country) for country in countries)
        for zone in value(data, name, "geo_zones", []) or []:
            if isinstance(zone, dict) and zone.get("radius_km"):
                radius = float(zone["radius_km"])
                if radius * GEO_SHRINK_FACTOR >= 1.0:
                    changes.append(config_tools.set_geo_zone_radius(
                        data, name, str(zone.get("name")), radius * GEO_SHRINK_FACTOR,
                    ))
        doks = value(data, name, "dok_zones", []) or []
        changes.extend(self._dok_to_geo_candidates(data, name, baseline, doks))
        if doks:
            degree = codeplug_module.dok_neighbor_degree({"dok_neighbor_degree": value(data, name, "dok_neighbor_degree")})
            if degree > 0:
                changes.append(config_tools.set_dok_neighbor_degree(data, name, degree - 1))
            if len(doks) > 1:
                changes.extend(config_tools.remove_dok_zone(data, name, dok) for dok in doks[:8])
        for distrikt in (value(data, name, "dok_distrikt_zones", []) or [])[:8]:
            changes.append(config_tools.remove_distrikt_zone(data, name, distrikt))
        return changes

    def _dok_to_geo_candidates(
        self, data: dict[str, Any], name: str, baseline: SimulationResult, doks: list[str],
    ) -> list[config_tools.ConfigChange]:
        """A DOK zone over the device's channels per zone as a geo-zone around its cells,
        sorted by distance (config_tools.dok_zone_to_geo_zone()) - only for those zones."""
        built, model = baseline.built, baseline.model
        if built is None or model is None:
            return []
        over = {
            usage.scope.lstrip(codeplug_module.SCAN_LIST_NAME_MARKER)
            for usage in baseline.usages if usage.key == "channels_per_zone" and usage.over
        }
        if not over:
            return []
        _ov_sites, names = self._ov_names()
        changes = []
        for dok in doks:
            zone_name = codeplug_module.dok_zone_name(dok, names.get(dok, ""), model)
            if zone_name not in over:
                continue
            cells = built.dok_voronoi_zone_cells.get(zone_name) or built.dok_voronoi_zone_cells.get(
                codeplug_module.SCAN_LIST_NAME_MARKER + zone_name)
            circle = codeplug_module.enclosing_circle(cells or [])
            if circle is None:
                continue
            geo_name = f"{dok} {names.get(dok, '')}".strip()
            changes.append(config_tools.dok_zone_to_geo_zone(data, name, dok, geo_name, *circle))
        return changes

    def _ov_names(self) -> tuple[list[Any], dict[str, str]]:
        if self._ov_cache is None:
            ov_sites, _channels = cpgen._load_ov_data()
            names = codeplug_module._dok_group_data([], ov_sites, [])[2]
            self._ov_cache = (ov_sites, names)
        return self._ov_cache

    def expansion_candidates(self, name: str) -> list[config_tools.ConfigChange]:
        """Round 1 of suggest_expansions(), without simulating: the GUI applies a listed
        variant the ranking left out (owner: every variant can be applied)."""
        return self._grow_candidates(self.data, name)

    def _grow_candidates(self, data: dict[str, Any], name: str) -> list[config_tools.ConfigChange]:
        changes: list[config_tools.ConfigChange] = []
        value = config_tools.effective_zone_value
        # A model without country zones (Hytera, VGC) ignores the flag (cpgen forces it
        # off), so proposing it only repeated the baseline.
        country_zones = getattr(self._model(data, name), "country_zones", True)
        for zone in value(data, name, "geo_zones", []) or []:
            if isinstance(zone, dict) and zone.get("radius_km"):
                changes.append(config_tools.set_geo_zone_radius(
                    data, name, str(zone.get("name")), float(zone["radius_km"]) * GEO_GROW_FACTOR,
                ))
        if value(data, name, "dok_zones", []):
            degree = codeplug_module.dok_neighbor_degree({"dok_neighbor_degree": value(data, name, "dok_neighbor_degree")})
            if degree < 3:
                changes.append(config_tools.set_dok_neighbor_degree(data, name, degree + 1))
        if country_zones and value(data, name, "restrict_country_zones_to_other_zones", False):
            changes.append(config_tools.set_flag(
                data, name, "restrict_country_zones_to_other_zones", False,
                i18n.message("Länderzonen wieder mit allen Relais"), ["grow"],
            ))
        if country_zones and value(data, name, "generate_country_zones", True) is False:
            changes.append(config_tools.set_flag(
                data, name, "generate_country_zones", True,
                i18n.message("Länderzonen wieder erzeugen"), ["grow"],
            ))
        return changes

    @staticmethod
    def _plan(variants: VariantCallback | None, round_number: int, changes: list[config_tools.ConfigChange]) -> None:
        if variants is not None:
            variants({"event": "planned", "round": round_number,
                      "summaries": [change.summary_text() for change in changes]})

    def _comparison_base(self, name: str, baseline: SimulationResult, result: SimulationResult) -> int:
        """Channels to compare `result` with. A variant computed without coverage (its new
        zones are not cached) against a baseline with coverage looked like a loss (owner:
        OV degree 2 -> 3 showed 79 instead of 148 channels); it is compared with the
        baseline computed without coverage as well."""
        if not result.approximate or baseline.approximate:
            return baseline.channels
        if self._approximate_baseline is None:
            self._approximate_baseline = self.simulate(self.data, name, coverage=False)
        return self._approximate_baseline.channels

    @staticmethod
    def _report(
        variants: VariantCallback | None, round_number: int, index: int, result: SimulationResult,
        compared_with: int | None = None,
    ) -> None:
        if variants is not None:
            variants({"event": "result", "round": round_number, "index": index,
                      "ok": result.ok, "fits": result.fits,
                      "channels": result.channels,
                      "approximate": result.approximate, "compared_with": compared_with,
                      "violations": len(result.violations) if result.ok else None,
                      # Owner: every fill level of the viewer's statistics bar, plus the
                      # reserve the expansion ranking keeps (EXPANSION_RESERVE_PERCENT).
                      "usages": [dataclasses.asdict(row) for row in codeplug_analysis.headroom(result.usages)],
                      "reserve": 100.0 - result.max_percent() if result.ok else None})

    def _baseline(
        self, name: str, variants: VariantCallback | None,
        first_round: list[config_tools.ConfigChange] | None = None,
    ) -> SimulationResult:
        """The unchanged config, listed as round 0 (owner: every planned run is shown and
        checked off - the baseline alone takes as long as one variant). `first_round`, when
        already known, is listed before the baseline runs."""
        if variants is not None:
            variants({"event": "planned", "round": 0,
                      "summaries": [i18n.tr("Aktuelle Konfiguration (Ausgangspunkt)")]})
        if first_round is not None:
            self._plan(variants, 1, first_round)
        baseline = self.simulate(self.data, name)
        self._report(variants, 0, 0, baseline)
        return baseline

    def _evaluate(
        self, changes: list[config_tools.ConfigChange], name: str, baseline: SimulationResult,
        progress: ProgressCallback | None, done: int, total: int,
        variants: VariantCallback | None = None, round_number: int = 1, planned: bool = False,
    ) -> list[Recommendation]:
        if not planned:
            self._plan(variants, round_number, changes)
        results = []
        for index, change in enumerate(changes):
            if self._cancelled():
                break
            if progress is not None:
                progress(done, total, change.summary_text())
            done += 1
            result = self.simulate(change.data, name)
            base_channels = self._comparison_base(name, baseline, result) if result.ok else baseline.channels
            self._report(variants, round_number, index, result, base_channels)
            if result.ok:
                results.append(Recommendation(change, result, base_channels))
        return results

    # --- public -----------------------------------------------------------------------------

    def suggest_fixes(
        self, name: str, *, limit: int = 5, progress: ProgressCallback | None = None,
        variants: VariantCallback | None = None,
    ) -> tuple[SimulationResult, list[Recommendation]]:
        """Proposals that make codeplug `name` fit its device, best first: fitting before
        not fitting, then the fewest channels lost. Single changes alone often fit only by
        dropping almost everything (a whole country), so the closest non-fitting change is
        also combined greedily with further changes (up to MAX_COMBINED_STEPS) - a gentler
        combination usually keeps far more channels."""
        baseline = self._baseline(name, variants)
        if not baseline.ok or baseline.fits:
            return baseline, []
        candidates = self._shrink_candidates(self.data, name, baseline)
        total = len(candidates) * MAX_COMBINED_STEPS
        evaluated = self._evaluate(candidates, name, baseline, progress, 0, total, variants, 1)
        current = min(
            (rec for rec in evaluated if not rec.result.fits),
            key=lambda rec: rec.result.overload(), default=None,
        )
        steps = 1
        while current is not None and steps < MAX_COMBINED_STEPS and not self._cancelled():
            if current.result.overload() >= baseline.overload():
                break  # this change does not help, combining it would not either
            steps += 1
            follow_ups = [
                _combine(current.change, change)
                for change in self._shrink_candidates(current.change.data, name, current.result)
                if change.data != current.change.data
            ]
            next_round = self._evaluate(
                follow_ups, name, baseline, progress, len(candidates) * (steps - 1), total,
                variants, steps,
            )
            for rec in next_round:
                rec.steps = steps
            evaluated.extend(next_round)
            current = min(
                (rec for rec in next_round if not rec.result.fits and rec.result.overload() < current.result.overload()),
                key=lambda rec: rec.result.overload(), default=None,
            )
        fitting = [rec for rec in evaluated if rec.result.fits]
        ranked = sorted(
            fitting or evaluated,
            key=lambda rec: (not rec.result.fits, rec.result.overload(), rec.channels_lost, rec.steps),
        )
        return baseline, _unique(ranked)[:limit]

    def suggest_expansions(
        self, name: str, *, limit: int = 5, progress: ProgressCallback | None = None,
        variants: VariantCallback | None = None,
    ) -> tuple[SimulationResult, list[Recommendation]]:
        """Proposals that use free space while keeping EXPANSION_RESERVE_PERCENT: only
        changes that still fit with channels and zones at or below the reserve, most
        channels gained first. The candidates do not depend on the baseline, so they are
        listed before it runs."""
        candidates = self._grow_candidates(self.data, name)
        baseline = self._baseline(name, variants, candidates)
        if not baseline.fits:
            return baseline, []
        evaluated = self._evaluate(candidates, name, baseline, progress, 0, len(candidates), variants, 1, planned=True)
        usable = [
            rec for rec in evaluated
            if rec.result.fits and rec.channels_gained > 0
            and rec.result.max_percent() <= EXPANSION_RESERVE_PERCENT
        ]
        usable.sort(key=lambda rec: -rec.channels_gained)
        return baseline, _unique(usable)[:limit]

    def explain(self, name: str, query: str) -> list[dict[str, Any]]:
        result = self.simulate(self.data, name)
        if not result.ok:
            return [{"error": result.failure}]
        return codeplug_analysis.explain_repeater(result.built, result.model, result.candidates, query)


def _combine(first: config_tools.ConfigChange, second: config_tools.ConfigChange) -> config_tools.ConfigChange:
    first_summary = first.summary if isinstance(first.summary, list) else [first.summary]
    return config_tools.ConfigChange(
        summary=first_summary + [second.summary], data=second.data, target=second.target,
        key=second.key, value=second.value, tags=sorted(set(first.tags) | set(second.tags)),
    )


def _unique(recommendations: list[Recommendation]) -> list[Recommendation]:
    seen: set[str] = set()
    result = []
    for rec in recommendations:
        key = config_tools.config_diff({}, rec.change.data)
        if key not in seen:
            seen.add(key)
            result.append(rec)
    return result


# --- remembered results ---------------------------------------------------------------------
# Owner: recommendations run in the background after a refused generation and are offered
# again when the codeplug is opened later, as long as it is unchanged. Stored next to the
# codeplug's own files; `key` ties them to the exact config and generation run.
ADVICE_FILENAME = "recommendations.yaml"
_ADVICE_FORMAT = 1


def advice_key(data: dict[str, Any], codeplug_dir: Path) -> str:
    """Config content plus the identity of the generation run (its view snapshot): a new
    generation or any config edit makes remembered recommendations stale."""
    try:
        stat = (codeplug_dir / cpgen.VIEW_SNAPSHOT_FILENAME).stat()
        run = f"{stat.st_mtime_ns}:{stat.st_size}"
    except OSError:
        run = "-"
    text = json.dumps(data, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(f"{run}\n{text}".encode("utf-8")).hexdigest()


def _result_to_dict(result: SimulationResult) -> dict[str, Any]:
    return {
        "codeplug": result.codeplug, "ok": result.ok, "failure": result.failure,
        "approximate": result.approximate, "channels": result.channels, "zones": result.zones,
        "usages": [dataclasses.asdict(row) for row in result.usages],
    }


def _result_from_dict(raw: dict[str, Any]) -> SimulationResult:
    return SimulationResult(
        codeplug=str(raw["codeplug"]), ok=bool(raw["ok"]), failure=str(raw.get("failure") or ""),
        approximate=bool(raw.get("approximate")), channels=int(raw.get("channels") or 0),
        zones=int(raw.get("zones") or 0),
        usages=[
            codeplug_analysis.LimitUsage(
                key=str(row["key"]), used=int(row["used"]), maximum=int(row["maximum"]),
                scope=str(row.get("scope") or ""), largest=bool(row.get("largest")),
            )
            for row in raw.get("usages") or []
        ],
    )


def save_advice(
    path: Path, key: str, mode: str, baseline: SimulationResult,
    recommendations: list[Recommendation], variants: list[dict[str, Any]],
) -> None:
    """Each proposal's full config goes in with its API keys encrypted, as in the config
    file itself (config.encrypt_secret_fields) - never as plain text in the output folder."""
    payload = {
        "format": _ADVICE_FORMAT, "key": key, "mode": mode,
        "baseline": _result_to_dict(baseline),
        "recommendations": [
            {
                "summary": rec.change.summary, "target": rec.change.target,
                "key": rec.change.key, "value": rec.change.value, "tags": list(rec.change.tags),
                "data": config.encrypt_secret_fields(rec.change.data),
                "result": _result_to_dict(rec.result),
                "baseline_channels": rec.baseline_channels, "steps": rec.steps,
            }
            for rec in recommendations
        ],
        "variants": variants,
    }
    text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
    source_cache.write_atomic(path, text.encode("utf-8"))


def load_advice(
    path: Path, key: str, mode: str,
) -> tuple[SimulationResult, list[Recommendation], list[dict[str, Any]]] | None:
    """None when missing, unreadable, from another format, or stale (other `key`/`mode`)."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            raw = yaml.load(handle, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        if (
            not isinstance(raw, dict) or raw.get("format") != _ADVICE_FORMAT
            or raw.get("key") != key or raw.get("mode") != mode
        ):
            return None
        baseline = _result_from_dict(raw["baseline"])
        recommendations = [
            Recommendation(
                change=config_tools.ConfigChange(
                    summary=entry["summary"], data=config.decrypt_secret_fields(entry["data"]),
                    target=str(entry["target"]), key=str(entry.get("key") or ""),
                    value=entry.get("value"), tags=list(entry.get("tags") or []),
                ),
                result=_result_from_dict(entry["result"]),
                baseline_channels=int(entry["baseline_channels"]), steps=int(entry.get("steps") or 1),
            )
            for entry in raw.get("recommendations") or []
        ]
        variants = [event for event in raw.get("variants") or [] if isinstance(event, dict)]
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError):
        return None
    return baseline, recommendations, variants
