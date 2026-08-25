# AI-assisted changelog

A curated, human-readable log of AI-assisted (Claude Code) work on cpgen, grouped by theme
rather than one line per commit - `git log` already has the full, exact commit history if
you need that level of detail. New entries go under "Unreleased"; when a release is tagged,
rename that heading to `## vX.Y.Z (date)` and start a fresh empty "Unreleased" above it -
`.github/workflows/release.yml` reads the section matching the pushed tag's own name
directly as that GitHub Release's body (see DECISIONS.md #21), so the rename has to happen
before the tag is pushed, not after.

## Unreleased

## v0.0.7 (2026-08-25)

Repo documentation overhaul: split README.md's old Roadmap section out into its own
[TODO.md](TODO.md) (with the rest of README.md kept focused on setup/API info), and added
[AGENTS.md](AGENTS.md) (repo conventions/hard rules for AI agents),
[ARCHITECTURE.md](ARCHITECTURE.md) (how the pieces fit together) and
[DECISIONS.md](DECISIONS.md) (why they fit together that way) alongside this file. Release
notes are now generated automatically from this file's own per-version section instead of
being left blank/to GitHub's bare commit list (see DECISIONS.md #21) - this very release is
the first one built with that automation.

## v0.0.6 (2026-08-24)

**AnyTone scan lists became fully automatic.** Which geo-zones become an AnyTone
`ScanList.CSV` entry is now decided from each geo-zone's own channel membership relative to
every other geo-zone (disjoint, outermost-container-of-a-nested-group, or a random
tie-break among equal zones - see `codeplug._determine_geo_zone_scan_lists()`), instead of
a manual per-zone `scan_list:`/`ov_scan_list:` config option. A zone already over the
device's own scan-list capacity is excluded from candidacy before that selection even runs.
The old cross-zone overlap-deduplication logic (`anytone._deduplicate_scan_list_overlaps()`)
was removed entirely, since the new selection guarantees no overlap by construction. A
resulting scan-list zone's name gets a `$` prefix and a visibly thicker outline on the map.

**New hard AnyTone device limits.** Total roaming zones (64) and channels-per-scan-list
(105, uniform across the whole D868UV/D878UV/D890UV/D578UV family - an earlier, incorrect
per-model guess of 50 for some of them was corrected) are now enforced the same way every
other real capacity limit is: `cpgen._check_device_limits()` refuses to generate at all
rather than silently trimming. The status bar's own capacity columns were split from two
combined ones ("Roaming"/"Scanliste") into five, mirroring the existing Kanäle/Zonen/Max.
Kanäle-in-einer-Zone pattern: Roaming-Kanäle, Roaming-Zonen, Max. Roaming-Kanäle je Zone,
Scanlisten, Max. Kanäle je Scanliste.

**Oversized geo-zones are auto-resolved instead of just warned about.** A `"waypoints"`
geo-zone too big for the device is split into 2, 3, 4, ... pieces (or radius-shrunk in
5&nbsp;km steps if splitting doesn't help), with the result written back to a
codeplug-local config override and reported. A country dropped for device-capacity reasons
during generation no longer takes its geo-zone-matched repeaters down with it - only its
remaining, geo-zone-unrelated repeaters are actually removed.

**Generation now leaves a paper trail.** Every codeplug's own `generate.log` (everything
printed/warned while generating it) is written next to its CSVs and into its zip. A failed
run keeps its own output directory reduced to just that log, rather than deleting the whole
thing - shown as a red, log-only tab in the codeplug viewer, which is also now non-modal so
the main window stays editable while it's open.

**Map/GUI improvements:** a split geo-zone's own pieces get distinct colors and a permanent
name label on the map; a per-zone multi-select (with all-on/all-off) controls which zones'
shapes are drawn and which channels count as "in geo-zones" for the channel filter; repeaters
that exist but didn't end up in the codeplug show as gray dots; "Kanäle anzeigen"/"Kanalnamen
anzeigen" became independent 4-tier filters (none / only geo-zones / only the codeplug / all).
Also: a sortable country list (its order now controls capacity-based drop priority), geo-zone
cloning, distance-sort for a single-point geo-zone's own channels, and auto-sized APRS
talkgroup tables.

**Background computation and startup responsiveness** (earlier in the same session, before
the scan-list work above): the very first stats computation per codeplug now runs in the
background instead of blocking the UI at startup; a background worker superseded by a newer
one is left running and its result discarded when stale, rather than hard-killed (an earlier
`QThread.terminate()`-based design caused a real, reproducible segfault); every background
worker was switched from `QThread` to a low-priority-thread subclass after measuring real
GIL-contention lag (4.2s -> 1.3s) when several ran at once; a codeplug's very first build is
now queued rather than started concurrently with every other codeplug's.

Tagged and released as `v0.0.6` (`.github/workflows/release.yml`, triggered by the `v*` tag
push).

## v0.0.1 - v0.0.5 (2026-08-22 - 2026-08-23)

The initial build-out of cpgen, from a bare repeater-data-source layer to a fully working
CLI + GUI generator, released in quick succession while the packaging/release pipeline
itself was being stood up (these five tags don't represent meaningfully distinct feature
sets - see `git log` for the real per-commit granularity).

- Repeater data layer: RepeaterBook, BrandMeister/radioid.net, repeatermap.de and manual
  entries merged into one deduplicated, cross-source-conflict-aware `Repeater` list per
  country, with per-source on-disk caching and RepeaterBook rate-limit handling.
- AnyTone codeplug generation: Channel.CSV, DMRZone.CSV, ScanList.CSV, RoamingChannel.CSV/
  RoamingZone.CSV, RadioIDList.CSV, DMRTalkGroups.CSV, APRS.CSV, packaged as an
  Import-From-File-List-ready zip; OpenGD77 Channels.csv generation alongside it.
  Manufacturer-agnostic zone/channel generation (country/prefix, geo-zones, hotspot zones,
  license-free listen-only zones, OV round-table channels, the CALL/APRS zone) shared by
  both backends.
  device-capacity-aware country-dropping, callsign-prefix zone chunking, and channel-name
  disambiguation to keep AnyTone's own CPS import from choking on it.
- `config_gui.py`: the full PySide6 editor - per-codeplug override sections, the geo-zone
  map preview/editor, live channel-map preview, cross-source channel comparison tooling, a
  cache-management dialog, and an APRS symbol picker.
- Packaging: portable PyInstaller build with a pre-seeded cache bootstrap, GitHub Actions
  release workflow building Windows/Linux/macOS portable + installer packages.
