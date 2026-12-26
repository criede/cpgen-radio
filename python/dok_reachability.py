"""Shipped reachability of repeaters per DARC OV cell (`data/dok-reachable.json`).

Owner: DOK information is quasi-static and should hardly ever be computed again - "pro DOK
die erreichbaren Relais mit paketieren". For every territorial OV cell the list holds the
callsign/band pairs a new user's default Radio Horizon settings reach (callsign plus band,
owner's choice: a repeater moved a few metres or retuned within its band keeps its entry).
radiohorizon_zones.select_repeaters_for_zone() takes a shipped verdict for an outside
candidate it has no own verdict for, and computes only what the list does not know
(DECISIONS #561).

An entry is keyed by radiohorizon_zones.zone_verdict_digest() of the cell: outline,
stations, heights, quality and algorithm version. Any other setting, a changed DARC-DOK.yaml
or a new algorithm gives another digest, so the list silently does not apply instead of
giving a wrong answer.

Built with keyless sources only (owner: the build runs as a GitHub Action, where no user's
API key exists), for every country within reach of a German OV cell:

    python python/dok_reachability.py --out data/dok-reachable.json
    python python/dok_reachability.py --shard 0 --shards 8 --out part-0.json
    python python/dok_reachability.py --merge part-*.json --out data/dok-reachable.json

Locally, several processes share one queue instead of fixed shards (fixed blocks left the
slowest region running alone for hours):

    python python/dok_reachability.py --queue DIR --out DIR/part-1.json   (one per process)
    python python/dok_reachability.py --merge DIR/part-*.json --out data/dok-reachable.json
"""

from __future__ import annotations

import argparse
import datetime
import functools
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

# Bundled at the bundle root like dok-neighbors.json (build_portable.py).
DEFAULT_PATH = Path(getattr(sys, "_MEIPASS", None) or (Path(__file__).resolve().parent.parent / "data")) / "dok-reachable.json"
FORMAT = 1
# Countries whose territory comes this close (km) to a German OV site deliver candidates:
# the 350 km candidate radius (radiohorizon_zones.MAX_CANDIDATE_DISTANCE_KM) counts from the
# cell's edge, and the largest cells reach about 30 km beyond their site.
COUNTRY_MARGIN_KM = 50.0
# A queue claim older than this belongs to a process that died (a cell takes minutes).
CLAIM_STALE_AFTER_S = 6 * 3600


@dataclass(frozen=True)
class ShippedCell:
    reachable: frozenset[str]
    # Every callsign/band the build knew: one not in here was not decided by the build.
    known: frozenset[str]
    as_of: str
    # Coverage share counts (owner: "den flächenanteil bei der vorberechnung
    # berücksichtigen", DECISIONS #605): the cell's H3 support cell count and, per reachable
    # key, (cells reaching it, their mean quality %). Empty in a list built before them.
    cell_count: int = 0
    counts: dict[str, tuple[int, float]] | None = None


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
def _load(path: Path) -> tuple[dict[str, ShippedCell], dict[str, Any]]:
    """({digest: cell}, meta); empty when the file is missing or unreadable - the list is an
    accelerator, never a requirement."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if int(data.get("format", 0)) != FORMAT:
            return {}, {}
        known_list = [str(key) for key in data["known"]]
        known = frozenset(known_list)
        as_of = str(data.get("meta", {}).get("built", ""))
        cells = {
            str(digest): ShippedCell(
                frozenset(known_list[int(index)] for index in entry["reachable"]), known, as_of,
                int(entry.get("cell_count", 0)),
                {known_list[int(index)]: (int(reached), float(mean))
                 for index, reached, mean in entry.get("counts") or []},
            )
            for digest, entry in dict(data["cells"]).items()
        }
        return cells, dict(data.get("meta") or {})
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {}, {}


def shipped_cell(digest: str, path: Path = DEFAULT_PATH) -> ShippedCell | None:
    return _load(Path(path))[0].get(digest)


def shipped_sources(path: Path = DEFAULT_PATH) -> frozenset[str]:
    """Keys of the repeater sources the list was built from (its meta)."""
    return frozenset(str(key) for key in _load(Path(path))[1].get("sources") or [])


def shipped_built(path: Path = DEFAULT_PATH) -> str:
    """The date the list was built (ISO), or "" without a list."""
    return str(_load(Path(path))[1].get("built") or "")


def write(path: Path, meta: dict[str, Any], cells: dict[str, dict[str, Any]], known: Iterable[str]) -> None:
    """`cells`: {digest: {"doks": [...], "reachable": [band keys], optional "cell_count" and
    "counts": {band key: [reached cells, mean quality]}}}. Keys are stored as indexes into
    the sorted `known` list (a few hundred KB instead of several MB). The counts are an
    addition to FORMAT 1: an older reader ignores them."""
    import source_cache

    known_list = sorted(set(known) | {key for cell in cells.values() for key in cell["reachable"]})
    index = {key: position for position, key in enumerate(known_list)}
    data = {
        "format": FORMAT,
        "meta": meta,
        "known": known_list,
        "cells": {
            digest: {
                "doks": sorted(cell["doks"]),
                "reachable": sorted(index[key] for key in set(cell["reachable"])),
                **({"cell_count": int(cell["cell_count"]),
                    "counts": sorted([index[key], int(value[0]), round(float(value[1]), 1)]
                                     for key, value in cell["counts"].items() if key in index)}
                   if cell.get("counts") is not None else {}),
            }
            for digest, cell in sorted(cells.items())
        },
    }
    source_cache.write_atomic(Path(path), json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    _load.cache_clear()


def read_expanded(path: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[str]]:
    """(meta, cells with key lists, known) of a written file - for --merge and resuming."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    known = [str(key) for key in data["known"]]
    cells = {
        str(digest): {
            "doks": list(entry["doks"]), "reachable": [known[int(i)] for i in entry["reachable"]],
            **({"cell_count": int(entry["cell_count"]),
                "counts": {known[int(i)]: [int(n), float(m)] for i, n, m in entry["counts"]}}
               if "counts" in entry else {}),
        }
        for digest, entry in dict(data["cells"]).items()
    }
    return dict(data.get("meta") or {}), cells, known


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


def cell_digest(cell: list[tuple[float, float]], assumptions: Any, quality: float) -> str:
    """The key a cell's entry is stored under (radiohorizon_zones.zone_verdict_digest())."""
    import radiohorizon_zones

    return radiohorizon_zones.zone_verdict_digest(
        [cell], assumptions.repeater_station, assumptions.radio_station,
        assumptions.repeater_height_m, assumptions.radio_height_m, quality,
    )


def compute_cell(
    members: list[str], cell: list[tuple[float, float]], repeaters: list[Any], assumptions: Any,
    quality: float, elevations: Any, cache_dir: Path, *, use_shipped: bool,
    progress: Any = None, cancel_event: Any = None,
) -> Any:
    """One OV cell's repeater selection - the build of this list and the GUI's local
    precomputation of all DOKs (radiohorizon_background) compute a cell the same way, so the
    local run fills exactly the cache entries a DOK zone's part looks up later."""
    import radiohorizon_zones

    return radiohorizon_zones.select_repeaters_for_zone(
        f"DOK {'/'.join(members)}", [cell], repeaters,
        assumptions.repeater_station, assumptions.radio_station,
        assumptions.repeater_height_m, assumptions.radio_height_m,
        elevations, cache_dir, minimum_quality_percent=quality,
        progress=progress, cancel_event=cancel_event, use_shipped=use_shipped,
    )


def cell_coverage_counts(
    cell: list[tuple[float, float]], reachable: list[Any], assumptions: Any, quality: float,
    elevations: Any, cache_dir: Path,
) -> tuple[int, dict[str, list[float]]]:
    """(support cell count, {band key: [cells reaching it, mean quality]}) of one OV cell,
    from radiohorizon_zones.coverage_shares() - what a DOK zone's coverage share sums up at
    runtime instead of computing it (radiohorizon_zones._shipped_coverage_shares())."""
    import radiohorizon_zones

    shares = radiohorizon_zones.coverage_shares(
        [[cell]], reachable, assumptions.repeater_station, assumptions.radio_station,
        assumptions.repeater_height_m, assumptions.radio_height_m, elevations, cache_dir,
        minimum_quality_percent=quality, use_shipped=False,
    ) or {}
    cell_count = radiohorizon_zones.zone_support_cell_count([cell])
    counts: dict[str, list[float]] = {}
    for repeater in reachable:
        share = shares.get(radiohorizon_zones.coverage_share_key(repeater))
        if share is not None:
            counts[repeater_band_key(repeater)] = [round(share[0] * cell_count), share[1]]
    return cell_count, counts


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
    import repeater_sources
    import repeaters as repeaters_module

    cfg = config.CpgenConfig.from_dict({"cache_dir": str(cache_dir)} if cache_dir else {})
    # A new user's settings (owner: "erst nur die Standard-Einstellungen eines neuen Nutzers").
    assumptions = radiohorizon_zones.coverage_assumptions(cfg, None)
    quality = radiohorizon_zones.DEFAULT_MIN_DIRECTION_QUALITY_PERCENT
    sources = [
        source.unattended() for source in repeater_sources.build_sources(cfg) if not source.needs_token
    ]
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
        # Lists without coverage counts are rebuilt, not resumed (DECISIONS #605).
        "coverage_counts": 1,
        "minimum_quality_percent": quality,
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
        digest = cell_digest(cell, assumptions, quality)
        if digest in done or digest in finished_elsewhere:
            continue
        if queue is not None and not _claim(Path(queue) / "claims" / digest):
            continue
        result = compute_cell(
            members, cell, repeaters, assumptions, quality, elevations, cfg.cache_dir,
            use_shipped=False, progress=lambda message: print(message, flush=True),
        )
        reachable = [*result.inside_repeaters, *result.accepted_outside_repeaters]
        cell_count, counts = cell_coverage_counts(cell, reachable, assumptions, quality, elevations, cfg.cache_dir)
        done[digest] = {
            "doks": members,
            "reachable": [repeater_band_key(r) for r in reachable],
            "cell_count": cell_count,
            "counts": counts,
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
    cells: dict[str, dict[str, Any]] = {}
    known: set[str] = set()
    meta: dict[str, Any] = {}
    for part in parts:
        part_meta, part_cells, part_known = read_expanded(part)
        meta = meta or part_meta
        cells.update(part_cells)
        known.update(part_known)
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
    parser.add_argument("--queue", type=Path, help="directory shared by several local processes")
    args = parser.parse_args(argv)
    if args.merge:
        merge(args.merge, args.out)
        return 0
    if not 0 <= args.shard < args.shards:
        parser.error("--shard must be in 0..shards-1")
    build(
        args.out, args.cache_dir,
        {dok.strip() for dok in args.doks.split(",") if dok.strip()} if args.doks else None,
        args.shard, args.shards,
        [country.strip() for country in args.countries.split(",")] if args.countries else None,
        args.queue,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
