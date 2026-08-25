# Architecture

How cpgen's pieces fit together. See [AGENTS.md](AGENTS.md) for repo conventions and where
each file lives, and [DECISIONS.md](DECISIONS.md) for the reasoning behind specific choices
described here.

## End-to-end pipeline

```
cpgen-config.yaml
      |
      v
  config.py            CpgenConfig.load()/.codeplugs() - merges global settings with each
                        codeplug's own overrides (zones:/contacts:/talkgroups:/generic:/
                        anytone:/opengd77:/aprs_talkgroups:), yielding one
                        (backend_config, Codeplug) pair per "codeplugs:" entry
      |
      v
  repeaters.py          build_country_repeaters(country) per configured country - fetches
      |                 and cross-source-merges RepeaterBook + BrandMeister/radioid.net +
      |                 repeatermap.de + manual_channels.py into one deduplicated
      |                 Repeater list; hotspot_repeaters() separately, by callsign
      v
  cpgen.build_codeplug_channels()
      |                 filters by bands/modes/networks, resolves any geo_zones place-name
      |                 strings to coordinates, then retries with the least-recently-added
      |                 country dropped (keeping only its geo-zone-matched repeaters, not
      |                 dropping it outright) until the device's channel capacity fits
      v
  codeplug.Codeplug.generate_zones()
      |                 the manufacturer-agnostic core: turns the filtered Repeater list
      |                 into channels + country/prefix zones + geo-zones (with auto-split/
      |                 shrink and automatic scan-list selection) + hotspot zones +
      |                 license-free zones + the CALL/APRS zone + roaming channels/zones
      v
  anytone.Anytone.build_codeplug()  or  opengd77.OpenGD77.build_codeplug()
      |                 manufacturer-specific: turns codeplug.channels/.zones/... into the
      |                 actual CSV/LST file contents (codeplug.files)
      v
  cpgen.py main()        cpgen._check_device_limits() - hard capacity check (raises
      |                  CodeplugLimitError, refusing to generate, if still over any real
      |                  device limit at this point) - then writes files_dir/*.csv +
      |                  <name>.zip + generate.log (or, on failure, reduces files_dir to
      |                  just generate.log instead of deleting it outright)
      v
  <callsign>-<device_id>/*.csv, <callsign>-<device_id>.zip, generate.log
```

`config_gui.py`'s own live preview (`CodeplugChannelsMapPanel`/`CodeplugChannelsWorker`)
calls `cpgen.build_codeplug_channels()` + `Codeplug.generate_zones()` directly - the same
functions `main()` uses - so the map/stats preview can never diverge from what a real
generation run would actually produce. It stops short of the manufacturer-specific
`build_codeplug()` step (no CSV files are written for a live preview), which is why
AnyTone-specific numbers that only exist post-build (e.g. the exact, country-split
`ScanList.CSV` row sizes) are upper-bound estimates in the GUI and only exactly right after
a real generation run.

## Zone types and how a channel ends up in one

`codeplug.generate_zones()` builds several independent kinds of zone from the same filtered
`Repeater`/channel pool, each with its own name-prefix marker (see `codeplug.py`'s
`*_ZONE_NAME_MARKER` constants):

- **Country/prefix zones** (`#`) - the default: one group per country, chunked by
  callsign-prefix run to fit `max_channels_per_zone`.
- **Geo-zones** (`+`) - explicit `geo_zones:` entries, matched by geographic radius/route
  rather than country. A repeater's channel can legitimately belong to both a geo-zone and
  its normal country/prefix zone at once.
- **Hotspot zones** (`*`) - explicit `hotspot_zones:` entries, matched by callsign against
  live BrandMeister hotspot devices, never mixed with shared-repeater zones.
- **License-free zones** (`_`) - fixed, non-amateur channel plans (Marine/PMR446/
  Freenet/LPD433), not derived from any repeater data at all.
- **CALL/APRS zone** (`.`) - always present: IARU Region 1 calling frequencies plus the
  German 2m/70cm APRS gateway frequencies; the two calling channels are also appended to
  every geo-zone regardless of what matched geographically.

## Geo-zone capacity handling

A geo-zone that doesn't fit `max_channels_per_zone` is resolved automatically, in
`codeplug._resolve_oversized_geo_zone()`:

1. If it's a multi-point `"waypoints"` route, try splitting it into 2, 3, 4, ... contiguous
   pieces (interpolating new points where a cut falls mid-leg) until every piece fits, or
   splitting stops helping.
2. Otherwise (or if splitting didn't help), shrink `radius_km` in 5&nbsp;km steps until it
   fits.
3. If neither helps, generate it oversized anyway with a warning - correctness over silently
   dropping configured coverage.

The resulting adjustment is reported (`Codeplug.geo_zone_adjustments`) and, for a
codeplug-local zone override (never a shared global one), written back into
`cpgen-config.yaml` so the next run starts from a value already known to fit.

## Automatic AnyTone scan-list selection

Which geo-zones become an AnyTone `ScanList.CSV` entry is decided automatically by
`codeplug._determine_geo_zone_scan_lists()`, from each geo-zone's own channel-set
relationship to every other geo-zone - never a manual per-zone option:

- Fully disjoint from every other geo-zone -> becomes its own scan list.
- Properly contains one or more other geo-zones (and isn't itself contained by a bigger
  one) -> becomes the scan list for that whole nested group.
- Several geo-zones with the exact same channel membership -> one is picked at random
  (AnyTone scan lists must not overlap).
- Already over the device's own `max_scan_list_channels` on its own -> excluded from
  candidacy entirely, before the rules above even run - so a smaller geo-zone it happens to
  contain can still win in its place.

A resulting scan-list zone's name gets a `$` prefix (before the usual `+`), and
`Codeplug.geo_zone_channels`/`Codeplug.geo_zone_scan_lists` expose the per-zone membership/
decision for `config_gui.py`'s own map preview (per-zone multi-select, thicker outline for
a scan-list zone) without it having to reverse-parse the final, sanitized zone name.

## Config model

`cpgen-config.yaml` has global sections (`zones:`, `contacts:`, `talkgroups:`, `generic:`,
`anytone:`, `opengd77:`, `aprs_talkgroups:`) and a `codeplugs:` list, each entry a
`{callsign, device_id, manufacturer, ...}` dict whose own same-named sub-blocks deep-merge
onto (dict fields) or replace (list fields) the matching global one - see
`config.CpgenConfig.codeplugs()`'s own docstring for the exact merge rules per field.
`config_gui.py`'s `OverridableSection` widget is the GUI counterpart: unchecked shows the
inherited global value (greyed out, not editable); checked switches to this codeplug's own
local override.

## GUI architecture (`config_gui.py`)

- `MainWindow` hosts one tab per config section (General, Device Defaults, Zones (global),
  Contacts, Talkgroups, Manual Channels, Channel Comparison, Codeplugs) plus a top
  `CodeplugStatusBar` (one row per codeplug, live capacity metrics with used/max bars).
- Every codeplug's own live channel/map/stats computation runs on a background `QThread`
  (`CodeplugChannelsWorker`, subclassing `_LowPriorityThread` - see AGENTS.md) so the UI
  never blocks on a live BrandMeister/RepeaterBook/geocoding fetch. Staleness is detected by
  polling a snapshot comparison every 2&nbsp;s (`CodeplugChannelsMapPanel._check_staleness()`),
  not by wiring a `changed` signal through every one of the dozens of relevant fields.
- A newly-superseded worker (the user changed something else while one was still running)
  is never hard-killed - it's left running and its result discarded if stale by the time it
  reports back (a generation counter, `self._generation`, tags which result is still
  wanted). `QThread.terminate()` was tried first and caused a real, reproducible segfault.
- The map itself is a self-contained Leaflet.js HTML page (`_build_map_html()`) rendered in
  a `QWebEngineView` - no external Leaflet plugins, just plain markers/circles/polygons, since
  `QWebEngineView` doesn't reliably resolve `L.marker()`'s own default icon image.
- `CodeplugViewerDialog` (generated-codeplug CSV/log viewer) is non-modal (`.show()`, not
  `.exec()`) so the main window stays editable while it's open.

## Caching

Each live data source (`repeaterbook.py`, `brandmeister.py`, `repeatermapde.py`,
`radioid.py`, `geoapi_world.py`) keeps its own on-disk JSON cache under a per-source
subdirectory of `cache_dir` (`config.CpgenConfig.cache_dir`, defaulting to
`~/.cache/cpgen` / `%LOCALAPPDATA%/cpgen`), with its own TTL
(`max_cache_age_days`)  and, for RepeaterBook, a persisted rate-limit cooldown so a 429
doesn't get retried immediately by a later process. `cache_admin.py` is the GUI's
management dialog for inspecting/invalidating/refreshing this cache per country. A packaged
release ships pre-seeded with `seed_cache/`'s data (see `build_portable.py`) so a fresh
install has usable data immediately instead of an empty cache.

## Packaging and releases

`build_portable.py` runs PyInstaller (`--onedir --windowed`) to produce a portable
`dist/cpgen/` folder (optionally zipped), seeding it with `seed_cache/`. GitHub Actions
(`.github/workflows/release.yml`) builds this for Windows/Linux/macOS on every push and
manual trigger, and additionally wraps it into an installer (Inno Setup `.exe`, `.deb`,
`.dmg`) and publishes all six files as a GitHub Release whenever the pushed ref is a `v*`
tag. The release body is that tag's own section from [CHANGELOG_AI.md](CHANGELOG_AI.md)
(everything between its `## vX.Y.Z (...)` heading and the next one), with GitHub's own
auto-generated commit list/compare-link appended below it - see the `release` job's
"Extract release notes from CHANGELOG_AI.md" step. A tag with no matching section still
releases, just with a placeholder body and a workflow warning - update CHANGELOG_AI.md
before tagging so this doesn't happen.
