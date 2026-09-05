#!/usr/bin/env python3
"""Precompute a DOK zone's terrain path-loss cache into radiohorizon_preload/, cpgen's
bundled, read-only preload cache - so a fresh installation already has a few zones' worth
of terrain calculations done instead of every new user recomputing them from scratch on
their own machine.

This is a maintainer tool, not part of the shipped application: scripts/ itself is never
bundled by build_portable.py (see AGENTS.md), but this script's OWN OUTPUT
(radiohorizon_preload/) is - build_portable.py bundles it the same way it already bundles
DARC-DOK.yaml/anytone_templates/, and radiohorizon_zones.PRELOAD_CACHE_DIR is where the
runtime cache lookup checks for it (before the user's own cache_dir - see
radiohorizon_zones._repeater_path_loss_cache()'s own docstring). radiohorizon_preload/ is
checked into git like any other bundled asset; re-run this and commit the result whenever
DOK B06 (or whichever other zone is added below) should be refreshed - e.g. after an
ALGORITHM_VERSION bump makes the previous data stale.

Wraps radiohorizon_precompute.py's own --dok/--repeater job-building/execution, passing
_run_jobs() the new path_loss_cache_dir override so only the resulting path-loss values
land in radiohorizon_preload/ - repeater lookups and Copernicus DEM tiles still go through
the given --config's own cache_dir, reusing whatever's already locally cached there instead
of re-fetching it.

Usage:
    python scripts/precompute_preload_cache.py [--dok DOK] [--config PATH] [--rust]
    python scripts/precompute_preload_cache.py --repeater CALLSIGN [--lookup-country COUNTRY] [--config PATH] [--rust]

--repeater precomputes every one of that callsign's own repeater entries (e.g. a 2m/70cm
cross-band pair, or several historical entries at different frequencies) - _repeater_jobs()
already matches by callsign alone, not callsign+frequency.

--rust hands the CPU-heavy DEM-sampling/terrain-propagation inner loop to the Rust
rust/radiohorizon_precompute binary instead of running it in pure Python - same cache
files, same DOK/repeater job resolution (still Python), just faster for a large run. Build
it first: cargo build --manifest-path rust/Cargo.toml -p radiohorizon_precompute
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

import config  # noqa: E402
import radiohorizon_precompute  # noqa: E402

PRELOAD_DIR = ROOT / "radiohorizon_preload"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    targets = parser.add_mutually_exclusive_group()
    targets.add_argument("--dok", metavar="DOK", help="DOK code to precompute (default: B06 if --repeater is not given).")
    targets.add_argument(
        "--repeater", "--Repeater", metavar="CALLSIGN",
        help="Precompute every one of this callsign's own repeater entries (all frequencies) instead of a DOK zone.",
    )
    parser.add_argument(
        "--lookup-country", metavar="COUNTRY",
        help="Restrict --repeater lookup to one country; otherwise configured/cached countries are used.",
    )
    parser.add_argument(
        "--config", type=Path, default=config.USER_CONFIG_PATH,
        help="cpgen YAML config path - repeater sources/DEM tiles still use its own "
        "cache_dir (so an already-warm local cache is reused instead of re-fetched); only "
        "the resulting path-loss values go to radiohorizon_preload/ instead.",
    )
    parser.add_argument(
        "--rust", action="store_true",
        help="Run the CPU-heavy DEM-sampling/terrain-propagation inner loop via the Rust "
        f"radiohorizon_precompute binary instead of pure Python (see "
        f"rust/radiohorizon_precompute; needs a build first, or set "
        f"{radiohorizon_precompute.RUST_BINARY_ENV}).",
    )
    args = parser.parse_args(argv)
    if not args.dok and not args.repeater:
        args.dok = "B06"
    label = f"repeater {args.repeater}" if args.repeater else f"DOK {args.dok}"
    try:
        cpgen_config = config.CpgenConfig.load(args.config)
        repeater_height_m = float(
            cpgen_config.radiohorizon_settings.get("repeater_antenna_height_m", 20.0)
        )
        if args.repeater:
            jobs = radiohorizon_precompute._repeater_jobs(
                cpgen_config, args.repeater, args.lookup_country, repeater_height_m,
            )
        else:
            jobs = radiohorizon_precompute._dok_jobs(cpgen_config, args.dok)
        if args.rust:
            radiohorizon_precompute._run_jobs_rust(
                jobs, cpgen_config, repeater_height_m, path_loss_cache_dir=PRELOAD_DIR,
            )
        else:
            radiohorizon_precompute._run_jobs(
                jobs, cpgen_config, repeater_height_m, path_loss_cache_dir=PRELOAD_DIR,
            )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"\nPreload cache for {label} written to {PRELOAD_DIR}")
    print("Commit radiohorizon_preload/ to check the result in.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
