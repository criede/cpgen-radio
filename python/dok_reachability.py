"""Shipped reachability of repeaters per DARC OV cell (`data/dok-reachable.json`).

Owner: DOK information is quasi-static and should hardly ever be computed again - "pro DOK
die erreichbaren Relais mit paketieren". For every territorial OV cell the list holds the
path losses from every callsign/band that reaches it at all (callsign plus band, owner's
choice: a repeater moved a few metres or retuned within its band keeps its entry).
radiohorizon_zones.select_repeaters_for_zone() takes a shipped verdict for an outside
candidate it has no own verdict for, and computes only what the list does not know
(DECISIONS #561).

Losses, not verdicts: transmit power, antenna gain, cable and wanted quality only move the
loss a link bears, so one list answers for every radio (owner: "die Liste für alle real
vorkommenden Geräteleistungen", DECISIONS #723). An entry is keyed by
radiohorizon_zones.zone_loss_digest() of the cell: outline, antenna heights and algorithm
version. Another height, a changed DARC-DOK.yaml or a new algorithm gives another digest, so
the list silently does not apply instead of giving a wrong answer.

Built with keyless sources only (owner: the build runs as a GitHub Action, where no user's
API key exists), for every country within reach of a German OV cell:

    python python/dok_reachability.py --out data/dok-reachable.json
    python python/dok_reachability.py --fetch-sources   (once, for all shards: --cache-dir)
    python python/dok_reachability.py --shard 0 --shards 8 --out part-0.json
    python python/dok_reachability.py --merge part-*.json --out data/dok-reachable.json

Locally, several processes share one queue instead of fixed shards (fixed blocks left the
slowest region running alone for hours):

    python python/dok_reachability.py --queue DIR --out DIR/part-1.json   (one per process)
    python python/dok_reachability.py --merge DIR/part-*.json --out data/dok-reachable.json
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import functools
import itertools
import json
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from radiohorizon_zones import LINK_LOSS_TOLERANCE_DB, LossProfile

# Bundled at the bundle root like dok-neighbors.json (build_portable.py).
DEFAULT_PATH = Path(getattr(sys, "_MEIPASS", None) or (Path(__file__).resolve().parent.parent / "data")) / "dok-reachable.json"
# 2: path losses per repeater instead of verdicts for one transmit power (DECISIONS #723).
FORMAT = 2
# The list holds every repeater this transmit power reaches with the default stations. More adds
# nothing: from 24.6 W on, the assumed repeater (15 W ERP) is the weaker side (DECISIONS #723).
BUILD_POWER_W = 25.0
# Countries whose territory comes this close (km) to a German OV site deliver candidates:
# the 350 km candidate radius (radiohorizon_zones.MAX_CANDIDATE_DISTANCE_KM) counts from the
# cell's edge, and the largest cells reach about 30 km beyond their site.
COUNTRY_MARGIN_KM = 50.0
# A queue claim older than this belongs to a process that died (a cell takes minutes).
CLAIM_STALE_AFTER_S = 6 * 3600
# fetch_sources(): tries per list and the pause between them.
FETCH_ATTEMPTS = 4
FETCH_PAUSE_S = 60.0


@dataclass(frozen=True)
class ShippedCell:
    """What the list says about one OV cell."""

    # Path losses of every callsign/band that reaches the cell up to the list's limit.
    profiles: dict[str, LossProfile]
    # Every callsign/band the build decided; the others are computed by the user.
    known: frozenset[str]
    as_of: str
    cell_count: int
    limit_db: float

    def reachable(self, key: str, maximum_loss_db: float) -> bool | None:
        """Whether a link that bears `maximum_loss_db` reaches the cell; None: not in the list,
        or a better link than it was built for."""
        profile = self.profiles.get(key)
        if profile is not None and profile.losses_db[0] <= maximum_loss_db:
            return True
        if key not in self.known or maximum_loss_db > self.limit_db + LINK_LOSS_TOLERANCE_DB:
            return None
        return False


def repeater_band_key(repeater: Any) -> str:
    """"CALLSIGN|band" - band label from repeaters.BANDS, or the frequency outside them."""
    import repeaters as repeaters_module

    frequency = float(getattr(repeater, "rx_frequency", 0.0) or 0.0)
    band = next(
        (label for low, high, label in repeaters_module.BANDS if low <= frequency <= high),
        f"{frequency:.5f}",
    )
    return f"{str(getattr(repeater, 'callsign', '') or '').strip().upper()}|{band}"


@functools.lru_cache(maxsize=2)
def _load(path: Path) -> dict[str, Any]:
    """The file as read; empty when it is missing, unreadable or of another format - the list is
    an accelerator, never a requirement."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if int(data.get("format", 0)) != FORMAT:
            return {}
        return {"meta": dict(data["meta"]), "known": [str(key) for key in data["known"]],
                "known_set": frozenset(str(key) for key in data["known"]),
                "limit_db": float(data["meta"]["limit_db"]), "cells": dict(data["cells"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


@functools.lru_cache(maxsize=1000)
def _shipped_cell(path: Path, digest: str) -> ShippedCell | None:
    """Expanded one by one: a codeplug asks for a few of the hundreds of cells."""
    data = _load(path)
    entry = data.get("cells", {}).get(digest)
    if entry is None:
        return None
    try:
        cell = _expand(entry, data["known"], data["limit_db"])
    except (ValueError, KeyError, TypeError, IndexError):
        return None
    return ShippedCell(cell["losses"], data["known_set"] - set(cell["undecided"]),
                       str(data["meta"].get("built", "")), cell["cell_count"], data["limit_db"])


def shipped_cell(digest: str, path: Path = DEFAULT_PATH) -> ShippedCell | None:
    return _shipped_cell(Path(path), digest)


def shipped_limit_db(path: Path = DEFAULT_PATH) -> float | None:
    """The path loss up to which the list knows every repeater; None without a list."""
    return _load(Path(path)).get("limit_db")


def shipped_sources(path: Path = DEFAULT_PATH) -> frozenset[str]:
    """Keys of the repeater sources the list was built from (its meta)."""
    return frozenset(str(key) for key in _load(Path(path)).get("meta", {}).get("sources") or [])


def shipped_built(path: Path = DEFAULT_PATH) -> str:
    """The date the list was built (ISO), or "" without a list."""
    return str(_load(Path(path)).get("meta", {}).get("built") or "")


def write(path: Path, meta: dict[str, Any], cells: dict[str, dict[str, Any]], known: Iterable[str]) -> None:
    """`cells`: {digest: {"doks": [...], "cell_count": n, "losses": {band key: LossProfile},
    "undecided": [band keys]}}. Keys are stored as indexes into the sorted `known` list; an
    entry is [index, share in per mille, lowest loss in 0.1 dB, then the steps from one loss to
    the next] - a few small numbers instead of several MB."""
    import source_cache

    known_list = sorted(set(known) | {key for cell in cells.values() for key in cell["losses"]})
    index = {key: position for position, key in enumerate(known_list)}

    def entry(key: str, profile: Any) -> list[int]:
        tenths = [round(loss * 10) for loss in profile.losses_db]
        return [index[key], round(profile.share * 1000), tenths[0],
                *(later - earlier for earlier, later in zip(tenths, tenths[1:]))]

    data = {
        "format": FORMAT,
        "meta": meta,
        "known": known_list,
        "cells": {
            digest: {
                "doks": sorted(cell["doks"]),
                "cell_count": int(cell["cell_count"]),
                "losses": sorted(entry(key, profile) for key, profile in cell["losses"].items()),
                **({"undecided": sorted(index[key] for key in cell["undecided"] if key in index)}
                   if cell.get("undecided") else {}),
            }
            for digest, cell in sorted(cells.items())
        },
    }
    source_cache.write_atomic(Path(path), json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    _load.cache_clear()
    _shipped_cell.cache_clear()


def _expand(entry: dict[str, Any], known: list[str], limit_db: float) -> dict[str, Any]:
    """One cell as write() takes it."""
    return {
        "doks": list(entry["doks"]),
        "cell_count": int(entry["cell_count"]),
        "losses": {
            known[position]: LossProfile(
                share / 1000, tuple(tenths / 10 for tenths in itertools.accumulate(steps)), limit_db)
            for position, share, *steps in entry["losses"]
        },
        "undecided": [known[position] for position in entry.get("undecided") or []],
    }


def read_expanded(path: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[str]]:
    """(meta, cells as write() takes them, known) of a written file - for --merge and resuming."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if int(data.get("format", 0)) != FORMAT:
        raise ValueError(f"{path}: not a format {FORMAT} list")
    known = [str(key) for key in data["known"]]
    meta = dict(data["meta"])
    limit_db = float(meta["limit_db"])
    return meta, {digest: _expand(entry, known, limit_db) for digest, entry in data["cells"].items()}, known


# --- build ------------------------------------------------------------------------------


def host_cells(ov_sites: list[Any]) -> list[tuple[list[str], list[tuple[float, float]]]]:
    """(DOKs, cell) per distinct OV cell - the same cells cpgen's DOK/Distrikt zones split
    into (codeplug.dok_zone_cell_parts()), so a runtime part finds its entry by digest."""
    from codeplug import _dok_group_data

    _groups, cells, _names, _distrikte, _sites = _dok_group_data([], ov_sites, [])
    by_identity: dict[tuple[tuple[float, float], ...], tuple[list[str], list[tuple[float, float]]]] = {}
    for dok in sorted(cells):
        cell = cells[dok]
        if cell:
            by_identity.setdefault(tuple(cell), ([], cell))[0].append(dok)
    return list(by_identity.values())


def cell_digest(cell: list[tuple[float, float]], assumptions: Any) -> str:
    """The key a cell's entry is stored under (radiohorizon_zones.zone_loss_digest())."""
    import radiohorizon_zones

    return radiohorizon_zones.zone_loss_digest([cell], assumptions.repeater_height_m, assumptions.radio_height_m)


def compute_cell(
    members: list[str], cell: list[tuple[float, float]], repeaters: list[Any], assumptions: Any,
    quality: float, elevations: Any, cache_dir: Path, *, use_shipped: bool,
    progress: Any = None, cancel_event: Any = None,
) -> Any:
    """One OV cell's repeater selection - the build of this list and the GUI's local
    precomputation of all DOKs (radiohorizon_background) compute a cell the same way, so the
    local run fills exactly the cache entries a DOK zone's part looks up later."""
    import radiohorizon_zones

    return radiohorizon_zones.select_repeaters_for_zone_parts(
        f"DOK {'/'.join(members)}", [[cell]], repeaters,
        assumptions.repeater_station, assumptions.radio_station,
        assumptions.repeater_height_m, assumptions.radio_height_m,
        elevations, cache_dir, minimum_quality_percent=quality,
        progress=progress, cancel_event=cancel_event, use_shipped=use_shipped,
        radio_powers_w=assumptions.radio_powers_w,
    )


def cell_loss_profiles(
    cell: list[tuple[float, float]], reachable: list[Any], assumptions: Any, quality: float,
    elevations: Any, cache_dir: Path,
) -> tuple[int, dict[str, Any], list[str]]:
    """(support cell count, {band key: LossProfile}, band keys without a complete one) of one OV
    cell. Several records under one band key: the lowest loss of all of them, and the spread of
    the one covering most."""
    import radiohorizon_zones

    cell_count, by_repeater = radiohorizon_zones.zone_loss_profiles(
        [cell], reachable, assumptions.repeater_station, assumptions.radio_station,
        assumptions.repeater_height_m, assumptions.radio_height_m, elevations, cache_dir, quality,
    )
    profiles: dict[str, Any] = {}
    undecided: set[str] = set()
    for repeater in reachable:
        key = repeater_band_key(repeater)
        profile = by_repeater.get(radiohorizon_zones.coverage_share_key(repeater))
        if profile is None:
            undecided.add(key)
        elif profile.losses_db:
            widest = max(profile, profiles.get(key, profile), key=lambda entry: entry.share)
            lowest = min(profile.losses_db[0], profiles.get(key, profile).losses_db[0])
            profiles[key] = dataclasses.replace(widest, losses_db=(lowest, *widest.losses_db[1:]))
    return cell_count, profiles, sorted(undecided - profiles.keys())


def countries_in_reach(ov_sites: list[Any], cache_dir: Path) -> list[str]:
    """Every known country within the candidate radius of a German OV site (owner: "alle
    Länder, die von irgendeiner deutschen OV-Zelle aus innerhalb von 350 km liegen")."""
    import country_borders
    import radiohorizon_zones
    import repeaters as repeaters_module

    limit = radiohorizon_zones.MAX_CANDIDATE_DISTANCE_KM + COUNTRY_MARGIN_KM
    points = [(site.latitude, site.longitude) for site in ov_sites if site.latitude is not None and site.longitude is not None]
    result = []
    for country in repeaters_module.COUNTRY_INFO:
        if country == "Germany":
            result.append(country)
            continue
        distances = (country_borders.km_outside(country, lat, lon, cache_dir) for lat, lon in points)
        if any(distance is not None and distance <= limit for distance in distances):
            result.append(country)
    return result


def _keyless_sources(cfg: Any) -> list[Any]:
    import repeater_sources

    return [source.unattended() for source in repeater_sources.build_sources(cfg) if not source.needs_token]


def fetch_sources(cache_dir: Path | None, countries: list[str] | None = None) -> bool:
    """Downloads every source list the build needs into the cache. False if one is still
    missing after several tries: shards that each downloaded for themselves ended up with
    different lists when a server timed out for some of them (DECISIONS #726)."""
    import config
    import ov_frequenzen
    from source_cache import SourceFetchError

    cfg = config.CpgenConfig.from_dict({"cache_dir": str(cache_dir)} if cache_dir else {})
    countries = countries or countries_in_reach(ov_frequenzen.load()[0], cfg.cache_dir)
    missing = [(source, country) for source in _keyless_sources(cfg) for country in countries
               if source.covers(country)]
    for attempt in range(FETCH_ATTEMPTS):
        if attempt:
            time.sleep(FETCH_PAUSE_S)
        failed: list[tuple[Any, str]] = []
        down: set[str] = set()  # one try per source and round, not one per country
        for source, country in missing:
            if source.key not in down:
                try:
                    source.fetch(country, force_refresh=attempt > 0)
                    continue
                except SourceFetchError as exc:
                    print(f"DOK list: {source.label}, {country}: {exc}", flush=True)
                    down.add(source.key)
            failed.append((source, country))
        missing = failed
        if not missing:
            print(f"DOK list: every source list for {len(countries)} countries is there.", flush=True)
            return True
    print("DOK list: source lists missing: " + ", ".join(sorted({source.label for source, _country in missing})),
          flush=True)
    return False


def build(
    out: Path, cache_dir: Path | None = None, doks: set[str] | None = None,
    shard: int = 0, shards: int = 1, countries: list[str] | None = None,
    queue: Path | None = None,
) -> None:
    """Computes every (selected, this shard's) OV cell and writes `out`. Resumable: cells
    already in `out` with the same parameters are kept, the file is rewritten after each
    cell, so a cancelled run (or a GitHub job hitting its time limit) loses one cell.

    `queue`: a directory shared by several local processes, each with its own `out` in it.
    Every process walks all cells and takes the next one nobody finished (any part file
    there) or claimed (`claims/<digest>`, created exclusively) - no shard is left alone
    with a slow region at the end."""
    import config
    import copernicus_dem
    import ov_frequenzen
    import radiohorizon_zones
    import repeaters as repeaters_module

    cfg = config.CpgenConfig.from_dict({"cache_dir": str(cache_dir)} if cache_dir else {})
    # A new user's settings (owner: "erst nur die Standard-Einstellungen eines neuen Nutzers").
    defaults = radiohorizon_zones.coverage_assumptions(cfg, None)
    assumptions = radiohorizon_zones.ZoneCoverageAssumptions(
        defaults.repeater_station, dataclasses.replace(defaults.radio_station, power_w=BUILD_POWER_W),
        defaults.repeater_height_m, defaults.radio_height_m,
    )
    quality = radiohorizon_zones.DEFAULT_MIN_DIRECTION_QUALITY_PERCENT
    sources = _keyless_sources(cfg)
    ov_sites, _channels = ov_frequenzen.load()
    cells = host_cells(ov_sites)
    if doks:
        cells = [(members, cell) for members, cell in cells if set(members) & doks]
    # Contiguous blocks, not every n-th cell: cells sorted by DOK lie in one region, so a
    # shard's terrain tiles (kept in memory by the Rust worker) stay few.
    if queue is None:
        cells = cells[shard * len(cells) // shards:(shard + 1) * len(cells) // shards]
    countries = countries or countries_in_reach(ov_sites, cfg.cache_dir)
    print(f"DOK list: {len(cells)} cells, countries: {', '.join(countries)}", flush=True)
    repeaters = [
        repeater for country in countries
        for repeater in repeaters_module.build_country_repeaters(country, sources)
    ]
    known = {repeater_band_key(repeater) for repeater in repeaters}
    meta = {
        "built": datetime.date.today().isoformat(),
        "algorithm_version": radiohorizon_zones.ALGORITHM_VERSION,
        "limit_db": radiohorizon_zones.maximum_link_loss_db(
            assumptions.repeater_station, assumptions.radio_station, quality),
        "repeater_height_m": assumptions.repeater_height_m,
        "radio_height_m": assumptions.radio_height_m,
        "sources": sorted(source.key for source in sources),
        "countries": countries,
    }
    done: dict[str, dict[str, Any]] = {}
    if Path(out).exists():
        try:
            old_meta, done, _old_known = read_expanded(Path(out))
            if {k: v for k, v in old_meta.items() if k != "built"} != {k: v for k, v in meta.items() if k != "built"}:
                done = {}
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            done = {}
    finished_elsewhere: set[str] = set()
    if queue is not None:
        for part in Path(queue).glob("*.json"):
            if part.resolve() != Path(out).resolve():
                try:
                    finished_elsewhere.update(read_expanded(part)[1])
                except (OSError, ValueError, KeyError, TypeError, IndexError):
                    pass
    elevations = copernicus_dem.CopernicusDem(cfg.copernicus_dem_config())
    due = radiohorizon_zones._time_gated()
    started = time.monotonic()
    for position, (members, cell) in enumerate(cells, start=1):
        digest = cell_digest(cell, assumptions)
        if digest in done or digest in finished_elsewhere:
            continue
        if queue is not None and not _claim(Path(queue) / "claims" / digest):
            continue
        result = compute_cell(
            members, cell, repeaters, assumptions, quality, elevations, cfg.cache_dir,
            use_shipped=False, progress=lambda message: print(message, flush=True),
        )
        reachable = [*result.inside_repeaters, *result.accepted_outside_repeaters]
        cell_count, losses, undecided = cell_loss_profiles(cell, reachable, assumptions, quality, elevations, cfg.cache_dir)
        done[digest] = {
            "doks": members,
            "cell_count": cell_count,
            "losses": losses,
            "undecided": undecided,
        }
        write(Path(out), meta, done, known)
        if due() or position == len(cells):
            print(
                f"DOK list: {position}/{len(cells)} cells, {time.monotonic() - started:.0f} s",
                flush=True,
            )


def _claim(path: Path) -> bool:
    """True when this process may compute the cell: it created the claim file first."""
    import os

    path.parent.mkdir(parents=True, exist_ok=True)
    for _attempt in range(2):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime < CLAIM_STALE_AFTER_S:
                    return False
                path.unlink(missing_ok=True)
            except OSError:
                return False
    return False


def merge(parts: list[Path], out: Path) -> None:
    """A callsign/band counts as known if most parts had it. A part whose downloads lacked it
    never looked for it: undecided in its cells, not out of reach (DECISIONS #726)."""
    loaded = [read_expanded(part) for part in parts]
    counts = Counter(key for _meta, _cells, part_known in loaded for key in part_known)
    known = {key for key, count in counts.items() if count * 2 > len(loaded)}
    meta = loaded[0][0]
    cells: dict[str, dict[str, Any]] = {}
    for part, (_meta, part_cells, part_known) in zip(parts, loaded):
        unseen = known.difference(part_known)
        if unseen:
            print(f"DOK list: {part.name} did not know {len(unseen)} callsign/bands; undecided in its cells.")
        for digest, cell in part_cells.items():
            cells[digest] = {
                **cell,
                "losses": {key: profile for key, profile in cell["losses"].items() if key in known},
                "undecided": sorted((set(cell["undecided"]) & known) | unseen),
            }
    write(out, meta, cells, known)
    print(f"DOK list: merged {len(parts)} parts, {len(cells)} cells, {len(known)} callsign/bands.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the shipped per-OV-cell reachability list.")
    parser.add_argument("--out", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--doks", help="comma-separated DOKs (test runs)")
    parser.add_argument("--countries", help="comma-separated country keys (default: all in reach)")
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--merge", nargs="+", type=Path, help="part files to merge into --out")
    parser.add_argument("--fetch-sources", action="store_true",
                        help="only download the source lists into --cache-dir; fails if one is missing")
    parser.add_argument("--queue", type=Path, help="directory shared by several local processes")
    args = parser.parse_args(argv)
    if args.merge:
        merge(args.merge, args.out)
        return 0
    countries = [country.strip() for country in args.countries.split(",")] if args.countries else None
    if args.fetch_sources:
        return 0 if fetch_sources(args.cache_dir, countries) else 1
    if not 0 <= args.shard < args.shards:
        parser.error("--shard must be in 0..shards-1")
    build(
        args.out, args.cache_dir,
        {dok.strip() for dok in args.doks.split(",") if dok.strip()} if args.doks else None,
        args.shard, args.shards,
        countries,
        args.queue,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
