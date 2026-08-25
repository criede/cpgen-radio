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
      |                  <name>.zip + generate.log + view-snapshot.json (or, on failure,
      |                  reduces files_dir to just generate.log instead of deleting it outright)
      v
  <callsign>-<device_id>/*.csv, <callsign>-<device_id>.zip, generate.log, view-snapshot.json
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

**`split_by_country: true`** (only meaningful for `mode: waypoints`) reorders the above:
country comes first, size second - `codeplug._resolve_geo_zone_by_country()` splits the
route's matched repeaters by `Repeater.country` *before* any size check, and only applies
size-based splitting (route-chunking along the original route via
`_project_distance_along_route()`/`_split_sorted_into_chunks()`, not
`_split_waypoints_into()` - a country's own repeater subset isn't a new geometric spec)
*within* a country that's still oversized on its own. A single-point zone can't sensibly
become several country-specific zones (one circle), so it instead keeps only the
(majority-vote) country its own matched repeaters mostly belong to, dropping any other
country's repeaters (e.g. border spillover) entirely rather than creating a zone for them.
Bypasses the normal geometric re-match every other piece goes through (`_repeaters_in_geo_zone()`
per sub-spec) - a country isn't expressible as geometry, so `_resolve_geo_zone_by_country()`
returns already-matched (spec, channels) pairs directly instead of bare specs.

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

`max_scan_list_channels` above caps how many channels *one* scan list may hold, and only
affects which geo-zones are candidates in the first place. The device's own total scan-list
*count* is a separate, independent limit (`max_scan_lists`), checked the same way as every
other real capacity limit in `cpgen._check_device_limits()` (see "End-to-end pipeline"
above) against `Codeplug.built_scan_lists` - the actual, final, post-country-split scan-list
shape `anytone.build_scan_list_rows()` produces.

## Roaming zones

`codeplug._build_roaming()` splits every `roaming_zone: true` geo-zone's own repeaters by
country *first* - always, regardless of that geo-zone's own `split_by_country` setting
(unlike the geo-zone-level split above, which normally goes size-then-country instead - see
"Geo-zone capacity handling") - since a roaming zone spanning several countries could offer a
frequency AnyTone auto-selects that isn't actually licensed for use in whichever country the
radio is currently in. Each resulting per-country `GeneratedRoamingZone` gets that country's
own amateur-radio prefix suffixed onto its name (e.g. `"+ALPINE DL"`/`"+ALPINE OE"`), same as
a multi-country geo-zone's own per-country pieces. In practice this second step rarely needs
to go any further - there are far fewer BrandMeister-networked repeaters than the total, so a
country's own roaming-eligible share is usually already well under
`max_roaming_channels_per_zone` even for a geo-zone whose full (all-mode) channel count
needed splitting.

A (zone, country) group still over `model.max_roaming_channels_per_zone` afterward is further
split into contiguous route segments, same `_project_distance_along_route()`/
`_split_sorted_into_chunks()` machinery as the geo-zone-level `split_by_country` path - but
only if the originating geo-zone was a real multi-point `"waypoints"` route
(`GeneratedZone.route_points is not None`). These pieces are numbered with letters
(`"a"`, `"b"`, ... - `_letter_suffix()`), deliberately NOT the geo-zone-level split's
`"1"`/`"2"`/... scheme: the two splits cut at different boundaries (member-repeater count
against `max_roaming_channels_per_zone` vs. channel count against `max_channels_per_zone`),
so a roaming piece and a geo-zone piece sharing the same route are generally NOT congruent,
even when both happen to apply to the same underlying route.

A `GeneratedZone`'s (and so also its derived roaming zone's) own final name always puts the
country prefix right after the base geo-zone name, before any size-split suffix - e.g.
`"+ROUTE DL 1"`, never `"+ROUTE 1 DL"` - regardless of whether the size split happened
before or after the country split for that particular piece. This matters because the
DEFAULT (non-`split_by_country`) order is still size-first (`_resolve_oversized_geo_zone()`
runs before Phase 3's own country split - see "Geo-zone capacity handling"), which would
otherwise bake the split index into the piece's own name BEFORE the country gets appended.
`_build_geo_zones()`'s Phase 3 avoids that by tracking each piece's own ORIGINAL,
un-split entry name alongside it (not by reverse-parsing the final sanitized name - see
DECISIONS.md #18) and re-assembling `[original name] [country, if any] [split suffix, if
any]` in that fixed order every time, however the piece actually got there.

An "area"- or single-point-derived roaming zone that's still oversized (no route to split
along) is left as one single, still-oversized `GeneratedRoamingZone` - same as an "area"/
single-point geo-zone that's still oversized after radius-shrinking (see "Geo-zone capacity
handling"). Neither auto-splits any further today - that needs its own strategy, still
undecided - so both simply hard-refuse to generate instead:
`cpgen._check_device_limits()` raises `CodeplugLimitError` rather than silently shipping an
oversized zone or partially-generated codeplug.

A roaming zone has no configured shape of its own to draw on the map (unlike a geo-zone's
own points/radius) - `Codeplug.roaming_zone_points` (final roaming-zone name -> its member
repeaters' own coordinates, populated by `_build_roaming()`) feeds
`config_gui._roaming_zones_to_map_payload()`, which reuses the same circle-and-hull renderer
`_build_map_html()` already has for a geo-zone (`mode: "area"`, a small fixed buffer radius
instead of a configured one) purely to get a coverage-area outline. Appended to the same flat
zone-payload list a geo-zone build already produces, so the existing per-zone multi-select
(map's own show/hide list) picks roaming zones up automatically, with no separate signal or
UI needed - `_build_map_html()`'s own JS distinguishes a roaming zone's shape (`isRoaming`)
with a fixed orange, more-sparsely-dashed outline instead of the usual per-zone color
palette, and skips the per-repeater point markers/circles a real geo-zone gets (there's no
real per-point radius to show, since a roaming zone's own "points" are just its member
repeaters).

## SWL and no-DMR-ID handling

`codeplug.is_swl_callsign()` - a blank callsign or the literal `"SWL"` (case-insensitive) -
marks a Short Wave Listener profile: someone with no amateur radio license, so there's no
real callsign for radioid.net to ever have a DMR ID for. `cpgen.py`'s `main()` (and
`config_gui.py`'s equivalent per-codeplug resolver) normalizes a blank callsign to the
literal `"SWL"` right after `resolved_callsign()` (which no longer rejects blank - it's a
valid state now, not a config error), then skips the radioid.net lookup entirely for it
(`cpgen._resolve_own_dmr_ids()`).

`cpgen._apply_dmr_id_policy()`, run once per codeplug after both `channels` and
`available_dmr_ids` are known (that's true at a different point in each of `main()`'s and
`CodeplugChannelsWorker`'s own pipeline - both call it once they get there), covers two
distinct cases:

- **SWL**: `dmr_id` forced to `"0"`, and *every* channel (analog and digital) is marked
  `listen_only` in place - safe to do here, not inside `generate_zones()` itself, because
  every zone/roaming-channel/scan-list already references these same `GeneratedChannel`
  objects, not copies. AnyTone's own dedicated APRS channels (`anytone._aprs_channels()` -
  per-network digital ones plus the `"APRS-2M"` analog fallback) are skipped entirely for an
  SWL callsign in `build_channels()`, since they exist purely to *transmit* a position
  beacon; OpenGD77's own `APRS.csv` beacon-profile row is skipped the same way
  (`build_aprs_rows()`) - it's otherwise-inert already (no OpenGD77 channel ever references
  it - the per-channel `"APRS"` column is a hardcoded `"None"` throughout this generator),
  but skipping it too means an SWL codeplug's `APRS.csv` doesn't carry a plausible-looking
  but meaningless callsign/SSID row.
- **Real callsign, no DMR ID registered, no `dmr_id:` override**: `dmr_id` is set to `"0"`
  too (so `anytone.resolved_dmr_id()` doesn't hard-error), but only DMR-mode channels become
  `listen_only` - a missing DMR ID doesn't stop analog/FM transmission. A message is printed
  (not raised) pointing at https://radioid.net/register - this is a recoverable, expected
  situation, not a device-capacity problem.

`GeneratedChannel.listen_only` (AnyTone `"PTT Prohibit"`/OpenGD77 `"Rx Only"`) previously
only ever applied to a license-free zone's fixed analog channels
(`_build_license_free_zones()`) - `anytone._digital_channel()` never checked it at all,
since no DMR channel had ever needed it before this. It now does.

## Config model

`cpgen-config.yaml` has global sections (`zones:`, `contacts:`, `talkgroups:`, `generic:`,
`anytone:`, `opengd77:`, `aprs_talkgroups:`) and a `codeplugs:` list, each entry a
`{callsign, device_id, manufacturer, ...}` dict whose own same-named sub-blocks deep-merge
onto (dict fields) or replace (list fields) the matching global one - see
`config.CpgenConfig.codeplugs()`'s own docstring for the exact merge rules per field.
An enabled local `zones:` override writes every zone checkbox explicitly, so either state
overrides the corresponding global setting rather than an omitted `false` being interpreted
as inherited. The OpenGD77 GPS-column checkbox follows the same rule. Generic text fields
also preserve a deliberate clear as an explicit empty value. `config_gui.py`'s
`OverridableSection` widget is the GUI counterpart: unchecked hides inherited settings;
checked reveals this codeplug's own local override, initialized from global values the first
time it is enabled.

## GUI architecture (`config_gui.py`)

- `MainWindow` hosts one tab per config section (General, Device Defaults, Zones (global),
  Contacts, Talkgroups, Manual Channels, Channel Comparison, Codeplugs) - no top status
  bar; `CodeplugStatusBar` now lives in `CodeplugViewerDialog` instead (see below).
- Every codeplug's own live channel/map preview runs on a background `QThread`
  (`CodeplugChannelsWorker`, subclassing `_LowPriorityThread` - see AGENTS.md) so the UI
  never blocks on a live BrandMeister/RepeaterBook/geocoding fetch. It starts only from an
  explicit user request - the "🛰️ Kanäle berechnen" button or a dependent picker that needs
  its real repeater callsigns - never merely because the application or a codeplug tab opens;
  an earlier design polled a
  snapshot comparison every 2&nbsp;s and auto-restarted the fetch on any detected change,
  which made routine editing trigger a live BrandMeister/RepeaterBook/geocoding fetch (the
  same cost as a real generation run) on every relevant keystroke.
- The Codeplugs tab bar has a context menu for cloning or deleting an entry. A clone is
  inserted directly after its source, copies its complete current in-memory settings, and
  receives the first free `device_id` of the form `<old-id>-2`, `<old-id>-3`, ... so its
  generated-output name cannot collide with the source.
- A newly-superseded worker (the user changed something else while one was still running)
  is never hard-killed - it's left running and its result discarded if stale by the time it
  reports back (a generation counter, `self._generation`, tags which result is still
  wanted). `QThread.terminate()` was tried first and caused a real, reproducible segfault.
- The map itself is a self-contained Leaflet.js HTML page (`_build_map_html()`) rendered in
  a `QWebEngineView` - no external Leaflet plugins, just plain markers/circles/polygons, since
  `QWebEngineView` doesn't reliably resolve `L.marker()`'s own default icon image.
- After a channel build, the map's top-right corner lists the final generated country/prefix
  zones (the `#` zones), derived from `Codeplug.zones` rather than configuration guesses.
  It is absent when country-zone generation produced none.
- A repeater marker's own FILL color follows its exact mode/network combination: plain mode
  channels retain `REPEATER_MODE_COLORS`, while each networked combination gets a distinct
  visible color. `CodeplugChannelsMapPanel._channels` carries this as `(name, lat, lon,
  mode, network)`; every other `_build_map_html()` caller may still pass plain 3-tuples,
  which fall back to a flat default color. A marker whose own coordinates
  match a currently-shown roaming zone's own member points gets a bold, distinctly-colored
  OUTLINE on top of that (`ROAMING_MEMBER_OUTLINE_COLOR`) - fill and outline are independent,
  so both facts stay visible on the same marker at once. A small fixed legend
  (`#cpgen-legend`, mirroring the existing `#cpgen-missing-geo` corner box) lists only the
  mode/network combinations actually present among the markers being drawn, plus the roaming-outline swatch when
  any zone is roaming - omitted entirely when there's nothing to explain.
- `CodeplugChannelsMapPanel`'s own "Kanäle anzeigen"/"Kanalnamen anzeigen" combos
  (`CHANNEL_FILTER_*`) gain two more tiers - `CHANNEL_FILTER_ROAMING_ZONES`/
  `CHANNEL_FILTER_GEO_AND_ROAMING_ZONES` - but only while the current build actually has a
  roaming-zone shape at all (`_update_roaming_filter_availability()`, called from
  `_on_built()`/`_on_shapes_built()`/`seed()`); they're added to/removed from the combo
  itself rather than merely disabled, so there's never a "pick this, nothing happens" option
  for a codeplug with no `roaming_zone: true` geo-zones. There's no roaming-zone equivalent
  of `geo_zone_channel_map` to filter by channel NAME (a roaming zone has no such per-piece
  channel-name tracking, unlike a geo-zone) - `_roaming_zone_coords()` matches a channel by
  its own repeater's (lat, lon) against the currently-selected roaming zone shapes' own
  member points instead, reusing the very data already being drawn.
- `CodeplugViewerDialog` (generated-codeplug CSV/log viewer) is non-modal (`.show()`, not
  `.exec()`) so the main window stays editable while it's open. Its own `CodeplugStatusBar`
  reads the `view-snapshot.json` written by the completed generation run, so opening the
  viewer never rebuilds a codeplug just to show capacity figures. The Karte/Kanäle live
  preview remains available only on explicit request; older output without a snapshot is
  shown as having no saved statistics. This is the only place capacity stats are shown at all
  now - see DECISIONS.md.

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
`dist/cpgen/` folder (optionally zipped), seeding it with `seed_cache/`. Its `build_icon()`
step first converts the one committed app icon source (`assets/icon.png`) into whatever
format the current platform's own tooling wants (`.ico` on Windows, `.icns` on macOS, via
Pillow - not a runtime dependency of cpgen itself, only a build-time one) and passes it to
PyInstaller's `--icon`, so `cpgen.exe`/`cpgen.app` (and, on Windows, every shortcut Inno
Setup creates pointing at it, plus the installer `.exe` itself via `SetupIconFile`) carry it
automatically. `build_deb.sh` uses `assets/icon.png` directly (no conversion needed) for the
`.desktop` entry's `Icon=`. GitHub Actions
(`.github/workflows/release.yml`) builds this for Windows/Linux/macOS on every push and
manual trigger, and additionally wraps it into an installer (Inno Setup `.exe`, `.deb`,
`.dmg`) and publishes all six files as a GitHub Release whenever the pushed ref is a `v*`
tag. The release body is that tag's own section from [CHANGELOG_AI.md](CHANGELOG_AI.md)
(everything between its `## vX.Y.Z (...)` heading and the next one), with GitHub's own
auto-generated commit list/compare-link appended below it - see the `release` job's
"Extract release notes from CHANGELOG_AI.md" step. A tag with no matching section still
releases, just with a placeholder body and a workflow warning - update CHANGELOG_AI.md
before tagging so this doesn't happen.
