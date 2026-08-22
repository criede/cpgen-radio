#!/usr/bin/env python3
"""Generate every codeplug defined in cpgen-config.yaml."""

from __future__ import annotations

import sys
from pathlib import Path

import anytone
import config
import repeaters

# Maps Codeplug.manufacturer to the builder class that generates it. Only "Anytone" is
# implemented today; a future vendor registers its builder class here.
BUILDERS = {"Anytone": anytone.Anytone}


def main() -> int:
    cpgen_config = config.CpgenConfig.load()
    codeplugs = cpgen_config.anytone_codeplugs()
    if not codeplugs:
        print(
            "No codeplugs configured. Add an 'anytone:' or 'codeplugs:' section to cpgen-config.yaml.",
            file=sys.stderr,
        )
        return 1

    repeaterbook_config = cpgen_config.repeaterbook_config()
    brandmeister_config = cpgen_config.brandmeister_config()

    exit_code = 0
    for index, (output, backend_config, codeplug) in enumerate(codeplugs, start=1):
        label = f"{codeplug.callsign or '?'}-{codeplug.device_id or '?'}"

        builder_cls = BUILDERS.get(codeplug.manufacturer)
        if builder_cls is None:
            print(
                f"[{label}] unknown manufacturer {codeplug.manufacturer!r}; "
                f"supported: {', '.join(sorted(BUILDERS))}",
                file=sys.stderr,
            )
            exit_code = 1
            continue

        try:
            backend_config.resolved_model()
            backend_config.resolved_callsign()
            backend_config.resolved_device_id()
        except anytone.AnytoneError as exc:
            print(f"[codeplug {index}] {exc}", file=sys.stderr)
            exit_code = 1
            continue

        if not backend_config.countries:
            print(f"[{label}] no countries configured, skipping.", file=sys.stderr)
            exit_code = 1
            continue

        country_repeaters = []
        for country in backend_config.countries:
            country_repeaters.extend(
                repeaters.build_country_repeaters(
                    country,
                    repeaterbook_config=repeaterbook_config,
                    brandmeister_config=brandmeister_config,
                )
            )

        codeplug = builder_cls(backend_config).build_codeplug(country_repeaters, codeplug)
        zip_bytes = codeplug.to_zip_bytes()
        output_path = Path(output or f"{codeplug.name}.zip")
        output_path.write_bytes(zip_bytes)
        print(f"[{codeplug.name}] {len(country_repeaters)} repeaters -> {output_path} ({len(zip_bytes)} bytes)")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
