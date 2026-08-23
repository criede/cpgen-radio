#!/usr/bin/env python3
"""Generate every codeplug defined in cpgen-config.yaml.

For each codeplug (named "<callsign>-<device_id>", e.g. "DB9CR-HT1"), its individual
CSV/LST files are written unzipped into a same-named subdirectory of the current working
directory, and also packaged as a same-named ".zip" (or the codeplug entry's own "output"
path, if set) directly in the current working directory.

If ovfrequenzen.yaml (a German DARC "Ortsverband" round-table-frequency list) exists next to
this file, every codeplug also gets one channel per listed Ortsverband/band, named "<DOK>
<Kfz-Kennzeichen-or-Ortsverband>" - not behind any config flag, see _load_ov_channels()/
ov_frequenzen.py. Each one's Ortsverband city is geocoded, so it automatically joins any
configured geo_zones entry its city falls within, same as a real repeater would.
"""

from __future__ import annotations

import sys
from pathlib import Path

import anytone
import brandmeister
import config
import geoapi_world
import manual_channels
import opengd77
import ov_frequenzen
import radioid
import repeatermapde
import repeaters
from brandmeister import ascii_safe_name
from codeplug import GEO_ZONE_NAME_MARKER, CodeplugError

# Maps Codeplug.manufacturer to the builder class that generates it.
BUILDERS = {"Anytone": anytone.Anytone, "OpenGD77": opengd77.OpenGD77}

# Errors any builder can raise while resolving its config (unknown model/callsign/device_id).
BUILDER_ERRORS = (anytone.AnytoneError, opengd77.OpenGD77Error)


def _resolve_contacts(entries, radioid_client: "radioid.Radioid", label: str) -> list[tuple[str, int]]:
    """Resolve raw "contacts:" entries (plain callsign strings, or {"dmr_id"/"callsign",
    "name"} dicts) into (name, dmr_id) pairs, in order. An entry that can't be resolved
    (unknown callsign, missing required key) is skipped with a warning, not fatal.

    A callsign-based entry (no explicit "dmr_id") expands to one pair per DMR ID
    radioid.net has registered for it - a callsign can have more than one. With more
    than one ID, each pair's name gets that ID appended for disambiguation (e.g.
    "DB9CR-2621823"), same as RadioIDList.CSV's own multi-ID naming in anytone.py; with
    exactly one ID the plain name is kept as-is."""
    resolved = []
    for entry in entries:
        if isinstance(entry, str):
            callsign, explicit_name, explicit_id = entry, None, None
        elif isinstance(entry, dict):
            callsign = entry.get("callsign")
            explicit_name = entry.get("name")
            explicit_id = entry.get("dmr_id")
        else:
            print(f"[{label}] invalid contacts entry {entry!r}, skipping.", file=sys.stderr)
            continue

        if explicit_id is not None:
            if not explicit_name:
                print(f"[{label}] contacts entry {entry!r} has 'dmr_id' but no 'name', skipping.", file=sys.stderr)
                continue
            resolved.append((ascii_safe_name(str(explicit_name), str(explicit_id)), int(explicit_id)))
            continue

        if not callsign:
            print(f"[{label}] invalid contacts entry {entry!r}, skipping.", file=sys.stderr)
            continue
        ids = radioid_client.get_dmr_ids(callsign)
        if not ids:
            print(f"[{label}] no DMR ID found for contact callsign {callsign!r}, skipping.", file=sys.stderr)
            continue
        callsign_upper = callsign.strip().upper()
        base_name = ascii_safe_name(explicit_name, callsign_upper) if explicit_name else callsign_upper
        multiple = len(ids) > 1
        resolved.extend((f"{base_name}-{dmr_id}" if multiple else base_name, dmr_id) for dmr_id in ids)
    return resolved


def _talkgroup_names(pinned: list, catalog: dict[int, str], label: str) -> dict[int, str]:
    """Resolve raw "talkgroups:" pin entries into id -> name overrides on top of `catalog`
    (every talkgroup ID -> name BrandMeister's live global registry has - see
    brandmeister.Brandmeister.get_talkgroups()).

    Each pinned entry is either a plain talkgroup ID (its name looked up in `catalog`,
    skipped with a warning if not found there) or a {"id": ..., "name": ...} dict for an
    explicit name - needed for an ID `catalog` doesn't have, e.g. 7 for the XLX-reflector
    local module, which isn't a BrandMeister-network talkgroup at all."""
    names: dict[int, str] = {}
    for entry in pinned:
        if isinstance(entry, dict):
            raw_id, name = entry.get("id"), entry.get("name")
            if raw_id is None or not name:
                print(f"[{label}] invalid talkgroups entry {entry!r}, skipping.", file=sys.stderr)
                continue
        else:
            raw_id, name = entry, None
        try:
            talkgroup_id = int(raw_id)
        except (TypeError, ValueError):
            print(f"[{label}] invalid talkgroups entry {entry!r}, skipping.", file=sys.stderr)
            continue
        if name is None:
            name = catalog.get(talkgroup_id)
            if name is None:
                print(f"[{label}] unknown talkgroup ID {talkgroup_id} in 'talkgroups', skipping.", file=sys.stderr)
                continue
            names[talkgroup_id] = str(name)
        else:
            names[talkgroup_id] = ascii_safe_name(str(name), str(talkgroup_id))
    return names


def _resolve_talkgroups(pinned: list, catalog: dict[int, str], label: str) -> list[tuple[int, str]]:
    """Resolve raw "talkgroups:" config entries into (talkgroup_id, "<id>/<name>") pairs: the
    pinned entries first (ascending by ID, duplicates collapsed - see _talkgroup_names()),
    then every remaining `catalog` entry (also ascending)."""
    names = _talkgroup_names(pinned, catalog, label)
    remaining_ids = sorted(set(catalog) - set(names))
    ordered = [(talkgroup_id, names[talkgroup_id]) for talkgroup_id in sorted(names)]
    ordered += [(talkgroup_id, catalog[talkgroup_id]) for talkgroup_id in remaining_ids]
    return [(talkgroup_id, f"{talkgroup_id}/{name}") for talkgroup_id, name in ordered]


def _resolve_default_talkgroup(
    value: object, pinned: list, catalog: dict[int, str], label: str
) -> tuple[int, str] | None:
    """Resolve a raw "default_talkgroup" config value into a (talkgroup_id, "<id>/<name>")
    pair - every digital channel's Channel.CSV "Contact/Talk Group"/"Contact/Talk Group
    TG/DMR ID" then uses that pair instead of the manufacturer's own built-in default (e.g.
    AnyTone's "XLX"/7 - see AnytoneConfig.default_contact_name/_id). None (unset, or a value
    that can't be resolved) leaves that manufacturer default in place. The "<id>/<name>"
    format matches DMRTalkGroups.CSV's own Name column exactly (see _resolve_talkgroups()),
    since Channel.CSV's "Contact/Talk Group" must reference that same name.

    `value` is either a talkgroup ID (numeric) or its name (a string, matched case-
    insensitively) - resolved against the same names this codeplug's own "talkgroups:" pin
    entries give _resolve_talkgroups() (see _talkgroup_names()) plus `catalog` itself, so
    e.g. "XLX" resolves correctly whenever 7 is pinned with that name, same as it would
    appear in DMRTalkGroups.CSV."""
    if value is None or value == "":
        return None
    names = _talkgroup_names(pinned, catalog, label)
    try:
        talkgroup_id = int(value)
    except (TypeError, ValueError):
        wanted = str(value).strip().lower()
        for candidate_id in sorted(set(names) | set(catalog)):
            name = names.get(candidate_id, catalog.get(candidate_id))
            if name and name.lower() == wanted:
                return candidate_id, f"{candidate_id}/{name}"
        print(f"[{label}] no talkgroup named {value!r} found for 'default_talkgroup', ignoring.", file=sys.stderr)
        return None
    name = names.get(talkgroup_id, catalog.get(talkgroup_id))
    if name is None:
        print(f"[{label}] unknown talkgroup ID {talkgroup_id} for 'default_talkgroup', ignoring.", file=sys.stderr)
        return None
    return talkgroup_id, f"{talkgroup_id}/{name}"


def _collect_geo_zone_static_talkgroups(
    zones: list, brandmeister_client: "brandmeister.Brandmeister", label: str
) -> set[int]:
    """Every geo-zone repeater's own statically-subscribed talkgroups (Brandmeister.
    get_static_talkgroups(), reading https://api.brandmeister.network/v2/device/<id>/
    talkgroup) - only geo-zones flagged "read_static_talkgroups" (GeoZoneSpec.
    read_static_talkgroups, opt-in - this costs one live API call per BrandMeister repeater
    the zone matches), never the auto-generated country/prefix zones, which cover a whole
    country's worth of repeaters rather than the specific ones a geo-zone was set up around.
    A repeater with no live BrandMeister device (Repeater.sources["brandmeister"] is None -
    not every repeater in a geo-zone is BrandMeister-networked) is silently skipped; a
    device the API lookup fails for is skipped with a warning, not fatal - one broken
    lookup shouldn't drop every other geo-zone's static talkgroups."""
    device_ids: set[int] = set()
    for zone in zones:
        if not zone.name.startswith(GEO_ZONE_NAME_MARKER) or not zone.read_static_talkgroups:
            continue
        for channel in zone.channels:
            device_id = channel.repeater.sources.get("brandmeister")
            if device_id is not None:
                device_ids.add(int(device_id))

    talkgroup_ids: set[int] = set()
    for device_id in sorted(device_ids):
        try:
            talkgroup_ids.update(
                talkgroup_id for talkgroup_id, _slot in brandmeister_client.get_static_talkgroups(device_id)
            )
        except brandmeister.BrandmeisterError as exc:
            print(
                f"[{label}] could not read static talkgroups for BrandMeister device {device_id}: {exc}",
                file=sys.stderr,
            )
    return talkgroup_ids


def _resolve_geo_zones(geo_zones: list, geoapi_world_client: "geoapi_world.GeoApiWorld", label: str) -> list:
    """Resolve any plain place-name string in a "geo_zones" entry's "points" list into a
    [latitude, longitude] pair via geoapi.world's place-search API (cached - see
    geoapi_world.GeoApiWorld.geocode()); a point already given as a [lat, lon] pair is left
    as-is. A name geoapi.world has no match for is dropped with a warning, not fatal - the
    resulting entry might then have too few points for its own "mode" ("waypoints" needs
    >= 2), which Codeplug.generate_zones() itself already validates.

    Returns a new list (entries and their "points" are copied, not mutated in place), so the
    same raw config entries can be resolved again for another codeplug without carrying over
    a previous resolution."""
    resolved = []
    for entry in geo_zones:
        entry = dict(entry)
        resolved_points = []
        for point in entry.get("points") or []:
            if isinstance(point, str):
                coordinates = geoapi_world_client.geocode(point)
                if coordinates is None:
                    print(
                        f"[{label}] could not geocode {point!r} for geo_zones entry "
                        f"{entry.get('name')!r}, skipping that point.",
                        file=sys.stderr,
                    )
                    continue
                resolved_points.append(list(coordinates))
            else:
                resolved_points.append(point)
        entry["points"] = resolved_points
        resolved.append(entry)
    return resolved


def _load_ov_channels(
    geoapi_world_client: "geoapi_world.GeoApiWorld", label: str
) -> list[ov_frequenzen.OvChannelSpec]:
    """Load ovfrequenzen.yaml (see ov_frequenzen.load()) - present, i.e. not behind any
    config flag - whenever ov_frequenzen.DEFAULT_PATH exists next to cpgen.py - and geocode
    each distinct Ortsverband's city (ov_frequenzen.resolve_city_name() - the Ortsverband
    name itself is routinely not a geocodable place on its own, e.g. "Nürnberg-Süd" is a
    district label, not anything geoapi.world's place index would recognize) via
    geoapi.world, appending ", Germany" to the query to disambiguate from a same-named place
    elsewhere (cached per resolved city name - see geoapi_world.GeoApiWorld.geocode()). An
    Ortsverband whose city can't be geocoded is dropped (all of its channel specs with it)
    with a single warning, not fatal."""
    if not ov_frequenzen.DEFAULT_PATH.exists():
        return []

    specs = ov_frequenzen.load()
    coordinates_by_city: dict[str, tuple[float, float] | None] = {}
    for spec in specs:
        city = ov_frequenzen.resolve_city_name(spec.ortsverband)
        if city in coordinates_by_city:
            continue
        coordinates = geoapi_world_client.geocode(f"{city}, Germany")
        coordinates_by_city[city] = coordinates
        if coordinates is None:
            print(
                f"[{label}] could not geocode Ortsverband {spec.ortsverband!r} ({city!r}), "
                f"skipping its channel(s).",
                file=sys.stderr,
            )

    resolved = []
    for spec in specs:
        coordinates = coordinates_by_city[ov_frequenzen.resolve_city_name(spec.ortsverband)]
        if coordinates is None:
            continue
        spec.latitude, spec.longitude = coordinates
        resolved.append(spec)
    return resolved


def build_codeplug_channels(
    codeplug,
    model,
    repeaterbook_config: "repeaterbook.RepeaterBookConfig",
    brandmeister_config: "brandmeister.BrandmeisterConfig",
    repeatermap_config: "repeatermapde.RepeaterMapConfig",
    manual_channels_config: "manual_channels.ManualChannelsConfig",
    geoapi_world_client: geoapi_world.GeoApiWorld,
    ov_channels: list[ov_frequenzen.OvChannelSpec],
    label: str,
) -> int | None:
    """Fetch this codeplug's own configured countries'/hotspot repeaters, resolve any
    geo_zones place-name points, and call codeplug.generate_zones() - retrying with the
    least-recently-added country dropped from the end of "countries:" if the device's
    channel capacity is exceeded (down to zero countries left, if even that doesn't fit) -
    populating codeplug.channels/.zones/.roaming_channels/.roaming_zones. Extracted from
    main()'s own per-codeplug loop so config_gui.py's live channel-map previews (the
    codeplug editor's own "Karte" section and the generated-codeplug viewer's "Karte" tab)
    can compute exactly the same channel set main() would actually generate, without
    reimplementing the country-dropping retry logic or the geo_zones/hotspot resolution a
    second time. Stops short of talkgroups/contacts resolution and file writing, which
    only main() itself still does. Returns the total number of repeaters (across whichever
    countries ended up kept after the capacity-based drop) that were fed into
    generate_zones() on success, or None (only prints to stderr, never raises) if there's
    nothing configured to generate from, or generate_zones() itself fails - the caller
    decides what that means for its own exit code / UI state.
    """
    countries = codeplug.zone_filters.get("countries") or []
    if not countries:
        print(f"[{label}] no countries configured, skipping.", file=sys.stderr)
        return None

    # (country, repeaters) pairs, in the configured "countries:" order - kept separate
    # rather than one flat list so a whole country can be dropped by name below if the
    # device's channel limit is exceeded.
    country_repeaters = [
        (
            country,
            repeaters.build_country_repeaters(
                country,
                repeaterbook_config=repeaterbook_config,
                brandmeister_config=brandmeister_config,
                repeatermap_config=repeatermap_config,
                manual_channels_config=manual_channels_config,
            ),
        )
        for country in countries
    ]

    hotspot_callsigns = {
        callsign
        for entry in (codeplug.zone_filters.get("hotspot_zones") or [])
        for callsign in entry.get("callsigns") or []
    }
    hotspot_repeaters = (
        repeaters.hotspot_repeaters(sorted(hotspot_callsigns), brandmeister_config=brandmeister_config)
        if hotspot_callsigns
        else []
    )

    if codeplug.zone_filters.get("geo_zones"):
        codeplug.zone_filters["geo_zones"] = _resolve_geo_zones(
            codeplug.zone_filters["geo_zones"], geoapi_world_client, label
        )

    def _try_generate() -> bool:
        combined = [repeater for _, country_reps in country_repeaters for repeater in country_reps]
        try:
            codeplug.generate_zones(
                model, combined + hotspot_repeaters, ov_channels=ov_channels, **codeplug.zone_filters
            )
            return True
        except (CodeplugError, TypeError) as exc:
            print(f"[{label}] zone generation failed: {exc}", file=sys.stderr)
            return False

    generation_ok = _try_generate()
    dropped_countries: list[str] = []
    # A country too many for the device's own channel capacity is dropped from the end
    # of the configured "countries:" list (not just truncated arbitrarily) and zone
    # generation retried, until it fits - even down to zero countries left, for a
    # device tight enough that no single country fits (e.g. OpenGD77's 1023-channel
    # cap). What's left at that point is whatever hotspot_zones/geo_zones still match -
    # geo_zones only ever draw from the same repeater set passed in here, so with zero
    # countries they only see hotspot repeaters, if any are configured.
    while generation_ok and len(codeplug.channels) > model.max_channels and country_repeaters:
        dropped_country, _ = country_repeaters.pop()
        dropped_countries.append(dropped_country)
        generation_ok = _try_generate()

    if not generation_ok:
        return None

    if dropped_countries:
        kept = ", ".join(country for country, _ in country_repeaters) or "(none)"
        print(f"[{label}] countries in: {kept}")
        print(
            f"[{label}] countries out (didn't fit {model.name}'s {model.max_channels}-channel "
            f"limit): {', '.join(dropped_countries)}"
        )
    return sum(len(country_reps) for _, country_reps in country_repeaters)


def main(output_dir: Path | None = None, ignore_codeplug_overrides: bool | None = None) -> int:
    """Build every configured codeplug. `output_dir` (default: the current directory,
    matching the CLI's own longstanding behavior) is the base a relative "output:"/the
    default "<name>.zip" and "<name>/" files directory are resolved against - an absolute
    "output:" path is used as-is regardless. Passing a custom `output_dir` is how a caller
    other than this module's own __main__ block (e.g. config_gui.py's "generate" button)
    places the generated files somewhere other than the process's own working directory.
    `ignore_codeplug_overrides` (default None): passed straight through to
    config.CpgenConfig.codeplugs(); None (the plain CLI's own default) instead derives it
    from the loaded config's own "expert_mode" field (config_gui.py's "Expert-Modus"
    checkbox - not True/False here means "on"/"off" wasn't given explicitly by a caller),
    so a plain `python cpgen.py` run honors the same setting the GUI would have saved.
    config_gui.py's own GenerationWorker still passes it explicitly (the live, possibly
    not-yet-saved checkbox state at the moment "Generieren" was clicked)."""
    base_dir = output_dir or Path.cwd()
    cpgen_config = config.CpgenConfig.load()
    if ignore_codeplug_overrides is None:
        ignore_codeplug_overrides = not cpgen_config.expert_mode
    codeplugs = cpgen_config.codeplugs(ignore_overrides=ignore_codeplug_overrides)
    if not codeplugs:
        print(
            "No codeplugs configured. Add an 'anytone:' or 'codeplugs:' section to cpgen-config.yaml.",
            file=sys.stderr,
        )
        return 1

    repeaterbook_config = cpgen_config.repeaterbook_config()
    brandmeister_config = cpgen_config.brandmeister_config()
    repeatermap_config = cpgen_config.repeatermap_config()
    manual_channels_config = cpgen_config.manual_channels_config()
    radioid_config = cpgen_config.radioid_config()

    brandmeister_client = brandmeister.Brandmeister(brandmeister_config)
    talkgroup_catalog = brandmeister_client.get_talkgroups()
    geoapi_world_client = geoapi_world.GeoApiWorld(cpgen_config.geoapi_world_config())
    # Same for every codeplug (not derived from any codeplug's own config), so loaded once
    # here rather than inside the per-codeplug loop below.
    ov_channels = _load_ov_channels(geoapi_world_client, "ovfrequenzen")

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
            model = backend_config.resolved_model()
            backend_config.resolved_callsign()
            backend_config.resolved_device_id()
        except BUILDER_ERRORS as exc:
            print(f"[codeplug {index}] {exc}", file=sys.stderr)
            exit_code = 1
            continue

        radioid_client = radioid.Radioid(radioid_config)
        codeplug.available_dmr_ids = radioid_client.get_dmr_ids(codeplug.callsign)
        codeplug.resolved_contacts = _resolve_contacts(codeplug.contacts, radioid_client, label)

        total_repeaters = build_codeplug_channels(
            codeplug, model, repeaterbook_config, brandmeister_config, repeatermap_config,
            manual_channels_config, geoapi_world_client, ov_channels, label,
        )
        if total_repeaters is None:
            exit_code = 1
            continue

        # 8 ("Regional"/Cluster) and 9 ("Local") are DMR-MARC/BrandMeister-wide standard
        # talkgroups nearly every repeater carries statically - always pinned, on top of
        # whatever "talkgroups:" itself configures, plus every geo-zone repeater's own
        # actual static talkgroups (read live from BrandMeister - see
        # _collect_geo_zone_static_talkgroups()). Only possible now, after generate_zones()
        # has populated codeplug.zones with the final geo-zone membership.
        static_talkgroups = _collect_geo_zone_static_talkgroups(codeplug.zones, brandmeister_client, label)
        pinned_talkgroups = list(codeplug.talkgroups) + [8, 9] + sorted(static_talkgroups)
        codeplug.resolved_talkgroups = _resolve_talkgroups(pinned_talkgroups, talkgroup_catalog, label)
        codeplug.resolved_default_talkgroup = _resolve_default_talkgroup(
            codeplug.default_talkgroup, pinned_talkgroups, talkgroup_catalog, label
        )

        codeplug = builder_cls(backend_config).build_codeplug(codeplug)

        files_dir = base_dir / codeplug.name
        files_dir.mkdir(parents=True, exist_ok=True)
        for filename, content in codeplug.files.items():
            (files_dir / filename).write_bytes(content)

        zip_bytes = codeplug.to_zip_bytes()
        output_path = base_dir / (output or f"{codeplug.name}.zip")
        output_path.write_bytes(zip_bytes)
        print(
            f"[{codeplug.name}] {total_repeaters} repeaters -> {files_dir}/ "
            f"({len(codeplug.files)} files), {output_path} ({len(zip_bytes)} bytes)"
        )

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
