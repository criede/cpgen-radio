# AI-assisted changelog

A curated, human-readable log of AI-assisted (Claude Code) work on cpgen, grouped by theme
rather than one line per commit - `git log` already has the full, exact commit history if
you need that level of detail. New entries go under "Unreleased"; when a release is tagged,
rename that heading to `## vX.Y.Z (date)` and start a fresh empty "Unreleased" above it -
`.github/workflows/release.yml` reads the section matching the pushed tag's own name
directly as that GitHub Release's body (see DECISIONS.md #21), so the rename has to happen
before the tag is pushed, not after.

## Unreleased

## v0.0.9 (2026-08-26)

**Inherited codeplug settings are no longer shown as disabled duplicate forms.** Local
override sections now reveal their fields only when enabled; the global tab remains the
single place to inspect inherited settings. Enabling one for the first time still starts it
from the current global values.

**Maps now list their final alphabetic country/prefix zones.** After calculating channels,
the map shows a scrollable top-right box with every generated `#` zone and their total count; no box
appears if country-zone generation is disabled or produces none.

**Codeplug tabs can now be cloned or deleted from their context menu.** Cloning copies the
complete current configuration, inserts the result next to its source, and automatically
changes its device ID to the first free `-2`, `-3`, ... suffix; deleting uses the existing
confirmation and generated-output cleanup.

**Local overrides now reliably turn inherited settings off as well as on.** An enabled
per-codeplug `zones:` mapping writes every checkbox explicitly, so local Marine, PMR,
Freenet, LPD, scan-list, country-zone, restriction, and OV choices no longer accidentally
inherit a global `true`. The same fix applies to OpenGD77 GPS columns; a deliberately
cleared generic text field is also saved as an empty local value instead of inheriting the
global text. Codeplug maps now begin with channel labels hidden, and both map-filter menus
are ordered from no channels through zone membership to codeplug/all channels.

**The Codeplug tab now opens with its map first, and Freenet channels use clear names.**
The map precedes the long per-codeplug settings form, while generated Freenet channels are
named `FREENET01` through `FREENET06` instead of the ambiguous `FRN01` through `FRN06`.

**Startup no longer rebuilds every codeplug.** The Codeplugs editor used to queue one full
live map/channel build per configured codeplug as the application opened. Those builds are
now strictly on demand through "🛰️ Kanäle berechnen" (or the one picker that explicitly
needs a computed repeater list), so startup neither fetches live data nor contends for the
GUI thread.

**Map markers and their legend now distinguish every mode/network combination.** Plain
channels retain their mode colour, while networked channels such as `DMR / BrandMeister`
and `DMR / DMR+` each receive their own visible colour. Roaming-zone membership remains an
independent marker outline, so it does not conceal the channel combination.

**Codeplug-view capacity statistics now come from the exact completed generation run.**
Each successful output gains a `view-snapshot.json` in both its directory and zip, written
after the manufacturer-specific builder so final scan-list splits are represented exactly.
The viewer reads that snapshot immediately and no longer rebuilds every codeplug or fetches
live repeater/talkgroup data just to fill its statistics table. Older output remains
viewable and is clearly marked as having no saved statistics; Karte/Kanäle previews are now
only calculated on explicit request.

## v0.0.8 (2026-08-25)

**Capacity stats no longer recompute live in the background while editing - shown once,
after generation, in the codeplug viewer instead.** The top-of-window status bar used to
poll for config changes every 2&nbsp;s and silently kick off a full live BrandMeister/
RepeaterBook/repeatermap.de/geocoding fetch (the same cost as a real generation run) the
moment it detected one - expensive and network-chatty for numbers nobody had explicitly
asked to see yet. `CodeplugStatusBar` (the actual table widget) moved to the top of
`CodeplugViewerDialog` instead: it now fills in once, right after a real "Codeplugs
generieren" run (or any time via "📄 Codeplugs anzeigen"), one codeplug at a time via the
same background-computation-queue pattern `CodeplugsEditor` already used to avoid GIL
contention. See DECISIONS.md #38.

**Fixed a real network-detection gap: "BM" and "DMR-plus" weren't recognized at all.**
`repeaters.NETWORK_KEYWORDS` only matched the spelled-out "brandmeister"/"dmrplus" - but
radioid.net's own live data overwhelmingly uses the short forms "BM" and "DMR-plus"
(hyphenated) instead, so most genuinely BrandMeister/DMR+-networked repeaters silently got
an empty `networks` set (excluded from roaming zones, static-talkgroup reading, ...) with no
indication anything was wrong. Found and verified against the real cache, not just a
plausible-looking guess - see DECISIONS.md #37.

**Map: repeaters colored by mode and roaming-zone membership, a legend, two new roaming
channel filters, and a real bug fix for country-split zone naming.** Every repeater marker
on the codeplug map is now colored by its own mode (FM/DMR/C4FM/...), with a bold, separate
outline color for one that's a member of a currently-shown roaming zone - both facts stay
visible on the same marker at once, explained by a small legend in the map's own corner
(only showing what's actually present, hidden entirely when there's nothing to explain).
"Kanäle anzeigen"/"Kanalnamen anzeigen" gain two more options - "Nur in Roaming-Zonen"/"Nur
in Geo-Zonen und Roaming-Zonen" - but only while the map actually has a roaming-zone shape
to filter by. Also fixed a real bug found while reproducing this: a country-split zone's own
name could end up as `"+ROUTE 1 DL"` (size-split number before the country) instead of the
intended `"+ROUTE DL 1"`, whenever the default (non-`split_by_country`) size-first split
happened to succeed while a piece still spanned more than one country - the country prefix
now always comes right after the base name, before any split suffix, regardless of which
split ran first. See DECISIONS.md #34-36.

**SWL (Short Wave Listener) profiles, and a real bug fix for callsigns with no DMR ID.**
`callsign: SWL` (or leaving it blank - now normalized to `"SWL"` rather than rejected as a
config error) builds a fully listen-only codeplug for someone with no amateur radio license:
`dmr_id` forced to `"0"` without ever querying radioid.net (nothing to look up for a
non-existent callsign), every channel - analog and digital alike - marked listen-only
(AnyTone `"PTT Prohibit"`/OpenGD77 `"Rx Only"`), and AnyTone's own dedicated APRS channels
(plus OpenGD77's APRS.csv beacon row) left out entirely, since they only exist to transmit.
Separately, a real callsign that simply has no DMR ID registered yet (and no `dmr_id:`
override) used to crash the ENTIRE generation run outright (`AnytoneError`, uncaught -
skipping just that one codeplug like every other builder error does was the intended
behavior, but this path never actually hit that handling) - now `dmr_id` defaults to `"0"`
there too, only its DMR channels become listen-only (analog is unaffected), and a message
points at https://radioid.net/register instead of a crash. See DECISIONS.md #28-33.

**Roaming zones: map visualization, automatic size-splitting, and a country-first option
for waypoint geo-zones.** Roaming zones now show on the codeplug map (a hull around each
zone's own member repeaters, distinct orange dashed style - `Codeplug.roaming_zone_points`,
`config_gui._roaming_zones_to_map_payload()`), picked up automatically by the existing
per-zone multi-select. A roaming zone over the device's own per-zone member cap
(`max_roaming_channels_per_zone`) is now automatically split into contiguous route segments
(named "... a"/"... b"/... - letters, not numbers, since these pieces don't line up 1:1 with
a geo-zone's own "1"/"2"/... size-split pieces) instead of hard-refusing generation - but
only when it came from a real multi-point "waypoints" geo-zone route
(`GeneratedZone.route_points`); an "area"/single-point-derived one still hard-fails as before,
same as an oversized "area"/single-point geo-zone always has - splitting that kind
automatically needs its own strategy, not decided yet. New geo_zones option
`split_by_country` (waypoints-mode only)
reorders the existing size-vs-country split: country first, size-based splitting only
afterward and only within a still-oversized country's own share - "wie bei Roamingzonen",
which already split by country first. A single-point zone with this set can't sensibly
become several country-specific zones, so it instead keeps only the country its own matched
repeaters mostly belong to, dropping any other country's (e.g. border spillover) entirely.
See DECISIONS.md #24-26.

**A real app icon, everywhere the OS shows one.** `assets/icon.png` (the one committed
source) now shows up as `cpgen.exe`'s own icon, its Start Menu/Desktop shortcuts and the
Windows installer itself, the macOS `.app`/`.dmg`, and the Linux `.desktop` entry -
generated into `.ico`/`.icns` at build time (`build_portable.py`'s `build_icon()`, via
Pillow) rather than committing pre-converted copies (see DECISIONS.md #23).

**Release workflow: build artifacts now expire after 1 day instead of the default 90.**
`release.yml`'s three intermediate `upload-artifact` steps (Windows/Linux/macOS build
outputs, handed off to the same run's `release` job and then published onto the GitHub
Release itself) had been silently eating into the repo's own Actions storage quota release
after release - a real release build failed outright with "Artifact storage quota has been
hit." (see DECISIONS.md #22).

**Status bar: total scan lists now shows a real used/max bar, not a bare count.** The
"Scanlisten" column briefly went back to just a plain number after v0.0.7's column split -
there was no confirmed AnyTone device-wide scan-list-count limit to show it against yet.
Now that there is (`max_scan_lists` = 250, uniform across the family, user-confirmed), it's
enforced as a hard `CodeplugLimitError` like every other real capacity limit
(`cpgen._check_device_limits()`), and the status bar shows it the same used/max-bar way as
every other column.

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
