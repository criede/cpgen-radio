# Design decisions

A record of deliberate design choices in cpgen and the reasoning behind them - especially
ones that might look surprising, or that a future change could easily undo without
realizing why it was done this way. See [ARCHITECTURE.md](ARCHITECTURE.md) for what the
system currently looks like; this file is about *why* it looks that way. New entries go at
the bottom; don't renumber or delete an old one even if it's later superseded - add a new
entry that says so instead (see #11).

1. **Never hard-kill a superseded background worker.** An early design cancelled a
   still-running `CodeplugChannelsWorker`/similar via `QThread.terminate()` when a newer one
   started. This caused a real, reproducible segfault (killing a thread mid-network-I/O
   corrupted process-wide state shared with unrelated threads). Fixed with a generation
   counter instead: a superseded worker is left running to completion, and its eventual
   result is discarded if it's no longer current by the time it reports back. Never
   reintroduce `.terminate()`/`.kill()` on one of these workers.

2. **Every GUI background worker inherits `_LowPriorityThread`, not `QThread` directly.**
   Measured GIL contention between several concurrent CPU-bound `QThread`s caused a real
   4.2s main-thread stall when switching tabs while multiple codeplugs were building at
   once; lowering OS thread priority (`_LowPriorityThread.start()`) cut that to 1.3s. A new
   worker class should subclass it too, not `QThread`.

3. **A codeplug's very first stats build is queued, not started immediately for every
   codeplug at once.** Starting all of them concurrently at startup measurably slowed the
   main thread down (same GIL-contention root cause as #2) - `CodeplugsEditor`'s own
   auto-build queue runs them one at a time instead.

4. **`_snapshot()` deep-copies the mutable fields it captures.** `codeplug.zone_filters` is
   the same dict object `build_codeplug_channels()` mutates in place (resolving geo_zones
   place names to coordinates) - an early staleness-detection design stored a bare reference
   to it, which meant the "before" and "after" snapshots were literally the same mutating
   object, causing every codeplug to show as stale immediately even with no real config
   change. Any future snapshot-style comparison of codeplug state needs the same
   `copy.deepcopy()` treatment on anything a worker might mutate in place.

5. **Status bar color thresholds: green up to and including 100% used, red only above it.**
   An earlier version turned red at 99% (i.e. essentially at the limit, not over it) - not
   "genuinely over the device's own limit", just close to it. Amber starts at >70%.

6. **A pinned-talkgroup budget overflow drops the whole BrandMeister catalog fill-in, never
   a partial/arbitrary slice of it.** When pinned + BrandMeister's global catalog together
   exceed a device's own talkgroup budget, `cpgen._resolve_talkgroups()` keeps only the
   pinned entries rather than filling in as much of the catalog as happens to fit - a
   partial fill would depend on BrandMeister's own largely-arbitrary ID ordering and change
   unpredictably as that catalog grows, which is worse than a clean, deliberate cutoff.

7. **OpenGD77 has no scan-list concept at all, by firmware design - not a gap to fill in
   later.** Confirmed via the OpenGD77 forums: its firmware deliberately scans zone-wise
   instead (the current zone's own channels), with no scan-list feature. Every scan-list
   related UI element and config option is hidden/no-op for an OpenGD77 codeplug rather than
   silently accepted and ignored - don't add a "scan list" checkbox back for it.

8. **Every geo-zone channel count used for capacity decisions includes the two always-added
   calling channels, not just the geographically-matched ones.** An early version of the
   geo-zone auto-split feature compared only geographically-matched channels against the
   device limit, undercounting the real, final zone size by 2 and producing a wrong number
   in the user-facing adjustment message. `_count_matched_channels()` returns
   `(geographic_count, total_count)` specifically so every size check/message can use the
   right one deliberately (geographic_count for "did this match anything real at all",
   total_count for "does the final zone fit").

9. **A country dropped for device-capacity reasons keeps its own geo-zone-matched
   repeaters instead of losing them with the rest of that country.** Dropping a whole
   country outright (the original design) could silently empty out a geo-zone explicitly
   configured around a place in that country. `build_codeplug_channels()`'s retry loop now
   filters a dropped country down to just its geo-zone-matched repeaters rather than
   removing it entirely, and never reconsiders that reduced remainder for a further drop
   (it can't shrink further, so re-popping it would loop forever without progress).

10. **AnyTone scan-list membership is decided automatically from geo-zone geometry, never
    a manual per-zone option.** The old design let a config author flag any geo_zones entry
    `scan_list: true` by hand, which could produce overlapping scan lists (AnyTone doesn't
    allow that) needing a separate cross-zone overlap-dedup pass to fix up afterward. The
    new design (`codeplug._determine_geo_zone_scan_lists()`) makes overlap structurally
    impossible by construction - disjoint zones each get their own, a nested group only
    gives its outermost zone one, and equal-membership zones resolve via a random
    tie-break - so the dedup pass was removed entirely rather than kept as a safety net.

11. **A geo-zone already over `max_scan_list_channels` is excluded from scan-list candidacy
    entirely, before the selection rules in #10 even run - not vetoed after the fact.**
    Vetoing it afterward would leave a smaller geo-zone it happens to properly contain
    permanently excluded too (per rule 2 of #10), even though that smaller zone might be
    perfectly fine on its own once the oversized outer one is out of the running. Excluding
    it from the candidate pool up front lets the smaller zone be reconsidered and win in
    its place.

12. **A hard device-capacity violation refuses to generate; nothing is silently trimmed to
    fit.** AnyTone's own ScanList.CSV capacity used to be enforced by silently dropping the
    channels farthest from a scan list's own centroid (`anytone._trim_scan_list_to_capacity()`,
    now removed) - the user never learned their config asked for more than the device could
    hold. Every real capacity limit (channels, zones, channels/zone, contacts, roaming
    channels/zones/channels-per-zone, total scan lists, scan-list channels) now raises
    `CodeplugLimitError` via `cpgen._check_device_limits()` instead, listing every violation
    at once so one fix-and-retry cycle can address them all.

13. **Every `max_*` device-capacity number is either from a vendor spec sheet or explicitly
    marked as an unverified, user-provided figure - never silently guessed.** `max_roaming_channels`
    (250), `max_roaming_zones` (64), `max_roaming_channels_per_zone` (64),
    `max_scan_list_channels` (105, uniform across the whole AnyTone D868UV/D878UV/D890UV/
    D578UV family - an earlier guess split it 250 default / 50 for three specific models,
    which was wrong) and `max_scan_lists` (250) are all user-confirmed numbers, not
    independently verified against a published spec sheet; their own docstrings say so.
    Don't tighten or loosen one of these without a real source or explicit user
    confirmation - a wrong hard limit either blocks valid work or lets an invalid codeplug
    through. `max_scan_lists` specifically didn't exist for a while: without a confirmed
    number, the status bar's own "Scanlisten" column showed a bare count instead of the
    usual used/max bar every other capacity column has - asked, rather than guessed
    (e.g. reusing `max_zones`), once that gap became visible.

14. **A failed generation run keeps its own output directory, reduced to just
    `generate.log` - it's never deleted outright.** The old behavior on a device-limit
    refusal (`_delete_stale_output()`) removed the whole directory and zip, leaving nothing
    for the user to inspect after a failure. Every failure path now calls
    `_write_failure_log()` instead: keep the directory, delete every file except the log,
    (re)write a zip containing only that log. This is also what lets the codeplug viewer
    show a consistent red, log-only tab for a failed codeplug alongside successfully
    generated ones.

15. **`CodeplugViewerDialog` is non-modal.** It used to block the main window
    (`.exec()`) while open, so editing config while checking generated output required
    closing the viewer first. Both places that open it now use `.show()` and keep a
    Python-side reference on `self` (Qt parenting alone doesn't reliably prevent premature
    garbage collection of a shown-but-not-executed dialog).

16. **Pieces of one auto-split geo-zone get visually DISTINCT colors on the map, not one
    shared color.** An earlier design deliberately gave every piece of a split zone the
    same color, reasoning it would "read as one thing, split into pieces" - live use showed
    the opposite: same-colored adjacent circles/hulls made it hard to see where one piece
    ended and the next began. Each piece now gets its own color from the normal per-zone
    palette (`color_key` defaults to the piece's own name instead of the original entry's).

17. **Repeaters not in the codeplug (gray dots on the map) never count toward the map's
    own initial zoom/pan fit.** They're background context only - letting one somewhere
    distant into the bounds calculation would zoom out past the point the actually-relevant
    zones/channels are recognizable.

18. **A geo-zone's channel membership, for the map's per-zone multi-select and the
    "Nur in Geo-Zonen" channel filter, is looked up by exact piece name
    (`Codeplug.geo_zone_channels`), never by reverse-parsing the final, sanitized zone
    name.** The final `GeneratedZone.name` can be marker-prefixed (`$`/`+`), truncated,
    character-filtered, and split across several zones (one per country) - none of that is
    reliably reversible. `_build_geo_zones()` records each piece's own channel names under
    its own pre-sanitization name while it still has them, specifically so a consumer that
    only knows a piece by that name doesn't have to guess.

19. **There's no in-repo version file - a pushed `v*` git tag is the only source of
    truth for the version.** `.github/workflows/release.yml` triggers on that tag pattern
    and reads `github.ref_name` directly for the version string; don't add a parallel
    `__version__`/`VERSION` file that could drift out of sync with the tag that actually
    triggered a given release.

20. **`ovfrequenzen.yaml` is intentionally tracked and committed in this repository.**
    An earlier version of this entry (and of AGENTS.md's own hard rules) said the opposite -
    that it was a private file deliberately kept out of version control, never to be read,
    edited, staged, or committed. That was wrong: it's source data (the German DARC
    Ortsverband round-table frequency list `codeplug.py` builds round-table channels from),
    meant to be hardcoded in the repo like any other checked-in file - confirmed directly by
    its owner after the stale rule caused this file to be treated as radioactive for an
    entire session. Don't reintroduce the old restriction.

21. **A GitHub Release's own body is generated from that tag's own section in
    [CHANGELOG_AI.md](CHANGELOG_AI.md), not left as GitHub's bare auto-generated commit
    list.** This repo doesn't use PRs (direct commits to `main`), so GitHub's own
    "generate release notes" feature alone would just be a flat, uncurated commit-message
    dump - unlike CHANGELOG_AI.md's own already-curated, thematically-grouped summary
    (which AGENTS.md's "Keeping the docs current" section already asks to be kept current
    per user-visible change anyway). The `release` job extracts the section between that
    tag's own `## vX.Y.Z (...)` heading and the next one and uses it as the release body,
    with GitHub's own auto-generated notes still appended below it for the full
    commit-level detail. A tag with no matching section still releases (a missing changelog
    entry shouldn't block shipping), just with a visible placeholder body and a workflow
    warning instead of silently looking like nothing happened in that release.

22. **Every `upload-artifact` step in `release.yml` sets `retention-days: 1`.** The default
    (90 days) is meant for artifacts someone actually downloads later; these three
    (`windows-artifacts`/`linux-artifacts`/`macos-artifacts`) exist only to hand the built
    files from each `build-*` job to the same run's `release` job, which immediately
    publishes them onto the GitHub Release itself (separate, effectively unbounded storage)
    - they have no purpose once that run finishes. Left at the default, they silently ate
    into the repo's own Actions storage quota release after release (worse on a
    `workflow_dispatch` test build, which has no `release` job to consume them at all) until
    a real run failed outright with "Artifact storage quota has been hit." A short retention
    is the standing fix; don't remove it without also handling cleanup some other way.

23. **There's exactly one committed app icon source, `assets/icon.png` - every
    platform-specific format is generated from it at build time, never committed
    alongside it.** `build_portable.py`'s `build_icon()` converts it to `.ico`/`.icns` (via
    Pillow) into the already-gitignored `build/` directory; `build_deb.sh` uses the PNG
    directly. Keeping only the one source file means there's nothing to keep in sync by
    hand if the logo ever changes - regenerating for every platform is one function call
    away, not a checklist of files to remember to update together.

24. **A `split_by_country`-flagged geo-zone piece bypasses the normal geometric re-match
    every other piece goes through, rather than being expressed as a geometric sub-spec.**
    `_build_geo_zones()`'s own Phase 1 re-derives each piece's channels from its own
    `GeoZoneSpec` (points/radius/mode) via `_repeaters_in_geo_zone()` - that works for a
    size-based route split (still real geometry) but not for a country split, since a
    country isn't expressible as geometry: a circle drawn to "just this country's
    repeaters" would still geographically catch nearby same-radius repeaters from a
    neighboring country right across a border, defeating the entire purpose.
    `_resolve_geo_zone_by_country()` matches the whole original spec geometrically exactly
    once, then filters by `Repeater.country` in Python and returns already-matched (spec,
    channels) pairs directly - `_build_geo_zones()`'s own Phase 1 loop skips the geometric
    re-match entirely for this path (see its own `continue` right after calling it).

25. **Only a real, >= 2-point "waypoints" route can be automatically split for size -
    everything else (an "area" zone, a single-point zone, or a route-split piece that
    already gave up) stays a hard `CodeplugLimitError` if still oversized.** Applies both
    to `split_by_country`'s own within-country split and to the automatic
    roaming-zone-size-split (`_build_roaming()`, via `GeneratedZone.route_points`) - neither
    has anything to split *along* without a real multi-point route, and a silent trim was
    already ruled out project-wide (#12). Consistent with how the original,
    non-country-first geo-zone size split (`_resolve_oversized_geo_zone()`) already treats
    "area"/single-point the same way: radius-shrink only, never a fabricated split.

26. **A roaming zone's map shape is a hull around its own member repeaters, appended to the
    same flat zone-payload list a geo-zone build already produces - not a separate signal,
    panel, or toggle.** A roaming zone has no configured points/radius of its own (unlike a
    geo-zone) to draw; `Codeplug.roaming_zone_points` (populated by `_build_roaming()`) is
    the only geography it has. Reusing `_build_map_html()`'s existing circle-and-hull
    renderer with `mode: "area"` and a small fixed buffer radius, then appending the result
    to the same `zones` list `CodeplugChannelsWorker` already emits, meant the existing
    per-zone multi-select (added earlier for geo-zones) picks roaming zones up
    automatically - no signal-arity change, no new UI element, no separate code path to
    keep in sync with the geo-zone one.

27. **A roaming zone's own size-split pieces are numbered with letters ("a", "b", ... -
    `_letter_suffix()`), deliberately not the same "1"/"2"/... numbers a geo-zone's own size
    split uses.** First implemented with matching "1"/"2"/... numbering (mirroring the
    geo-zone-level split's own naming), then explicitly corrected once pointed out: the two
    splits cut at different boundaries (member-repeater count against
    `max_roaming_channels_per_zone` vs. channel count against `max_channels_per_zone`), so
    "roaming piece 2" and "geo-zone piece 2" of the same underlying route are generally NOT
    the same stretch of it - sharing one numbering scheme would wrongly suggest they line
    up 1:1. Letters make that non-correspondence visually obvious instead.

28. **A blank `callsign` is valid, not a config error - it's normalized to the literal
    `"SWL"` and treated identically to writing `"SWL"` explicitly.** `resolved_callsign()`
    (both `anytone.py`/`opengd77.py`) used to reject blank outright
    (`"This codeplug has no 'callsign'"`); it no longer does, since a Short Wave Listener
    (no amateur license) is a real, intentional use case this generator should support, not
    a mistake to flag. Normalizing blank to `"SWL"` (rather than leaving it as `""`) avoids
    empty-string bugs the alternative would invite downstream - an empty
    `RadioIDList.CSV` `"Name"` column every channel's own `"Radio ID"` would then reference,
    an output filename/directory starting with `"-"` (`Codeplug.name` is
    `f"{callsign}-{device_id}"`), and similar. Don't reintroduce the blank-callsign rejection
    - see `codeplug.is_swl_callsign()`.

29. **An SWL codeplug's own DMR ID is forced to `"0"`, never looked up.** `"SWL"` (or a
    blank callsign, per #28) isn't a real, licensed callsign - querying radioid.net for it
    would always come back empty, so `cpgen._resolve_own_dmr_ids()` skips the network call
    entirely rather than making a request guaranteed to find nothing.
    `anytone.resolved_dmr_id()` already accepts any non-empty numeric `codeplug.dmr_id`
    string, `"0"` included, so this needed no change there - just making sure `dmr_id` is
    always populated for this case rather than left blank (which would otherwise hit that
    function's own hard-refuse-to-generate path, `AnytoneError`, exactly what an SWL
    codeplug should NOT do).

30. **Every channel in an SWL codeplug is marked listen-only - not just DMR ones, and not
    gated behind any config option.** An SWL operator has no transmitter at all, licensed or
    not - there's no reason a generated FM channel would need `"PTT Prohibit": "Off"` any
    more than a DMR one would. Contrast with the OTHER listen-only trigger (a real callsign
    with no registered DMR ID, #31) - there, only DMR channels are affected, since a missing
    DMR ID has no bearing on analog transmission at all.

31. **A real callsign with no DMR ID registered at radioid.net (and no `dmr_id:` override)
    marks only its DMR-mode channels listen-only, and prints a message rather than raising.**
    Before this, `anytone.resolved_dmr_id()` would hard-refuse to generate at all
    (`AnytoneError`, uncaught at the `Anytone.build_codeplug()` call site in `cpgen.main()`
    - a real bug, crashing the whole run instead of skipping just this one codeplug like
    every other `BUILDER_ERRORS` case does). `dmr_id` is now defaulted to `"0"` for this
    case too (see #29's own reasoning), and only the DMR channels - which genuinely can't
    transmit without a real ID - become listen-only; a printed message (not a warning, not
    a raise) points at https://radioid.net/register, since "haven't registered yet" is a
    recoverable, expected situation for someone new to DMR, not a device-capacity problem
    or a config mistake.

32. **AnyTone's own dedicated APRS channels (`anytone._aprs_channels()` - per-network
    digital ones, plus the `"APRS-2M"` analog fallback) are skipped entirely for an SWL
    codeplug, but built normally for a real callsign with no DMR ID.** These channels exist
    to TRANSMIT a position beacon - meaningless (and, since every other channel is already
    listen-only, actively misleading if left in) for an operator with no transmitter at all.
    A real callsign missing only a DMR ID can still transmit analog APRS fine, so its APRS
    channels are unaffected - this is deliberately narrower than the whole-codeplug
    listen-only case (#30), not a blanket "no APRS unless SWL" rule.

33. **`GeneratedChannel.listen_only` is now honored by `anytone._digital_channel()`, not
    just `_analog_channel()`.** Before the SWL/no-DMR-ID work, no DMR channel had ever
    needed `listen_only=True` (only `_build_license_free_zones()`'s fixed analog channels
    set it), so `_digital_channel()` never checked the flag at all - a real gap, silently
    a no-op if anything had ever set it on a DMR channel before now. OpenGD77's own
    `_common_fields()` already handled both modes uniformly (`"Rx Only"`), so needed no
    equivalent fix.

34. **A zone's final name always puts the country prefix right after the base name, before
    any size-split suffix - never the other way round, regardless of which split actually
    happened first.** Found as a real bug: the DEFAULT (non-`split_by_country`) order is
    still size-first (`_resolve_oversized_geo_zone()` runs before Phase 3's own country
    split), which baked the split index into a piece's own name (`"ROUTE 1"`) BEFORE Phase 3
    ever appended the country - producing `"+ROUTE 1 DL"` instead of the expected
    `"+ROUTE DL 1"`, and the same wrong order in any roaming zone derived from it. Fixed by
    tracking each piece's own ORIGINAL, un-split entry name alongside it through
    `_build_geo_zones()`'s Phase 1/2/3 (not by reverse-parsing the final sanitized name back
    apart - see #18, which already established why that's fragile) and re-assembling
    `[original name] [country, if any] [split suffix, if any]` in that fixed order at the
    very end, however the piece actually got built. Confirmed by direct reproduction
    (constructing a multi-country waypoints route where the size split genuinely succeeds
    before the country split runs) rather than just re-reading the code - the bug was real
    but only showed up for pieces that survived Phase 1's size-split escalation with more
    than one country still present, not the simpler cases tried first.

35. **A roaming zone has no per-piece channel-NAME tracking (unlike a geo-zone's
    `geo_zone_channels`) - the map's own roaming-zone channel filter
    (`CHANNEL_FILTER_ROAMING_ZONES`/`CHANNEL_FILTER_GEO_AND_ROAMING_ZONES`) matches by
    repeater COORDINATES instead.** `Codeplug.roaming_zone_points` (roaming-zone name -> its
    member repeaters' own (lat, lon), already built for the roaming-zone map visualization -
    see "Roaming zones") was reused rather than adding a parallel channel-name map purely for
    this filter - two repeaters essentially never share exact coordinates in practice, and
    building a real name-based map would have meant threading `GeneratedChannel` references
    (not just `Repeater` ones) through `_build_roaming()` for no real benefit over what's
    already there.

36. **A repeater marker's fill color follows its mode; roaming-zone membership is a
    separate, independent OUTLINE color on top of it - never a single combined
    color.** Overriding the fill entirely for a roaming-zone member would have hidden its
    mode, which is still useful information (a DMR vs. FM repeater, roaming or not, are
    different facts a user might care about independently). Keeping them as two independent
    visual channels (fill vs. outline) means neither has to be sacrificed to show the other.

37. **`repeaters.NETWORK_KEYWORDS` recognizes "bm" (bare, not just "brandmeister") and
    "dmr-plus" (hyphenated, not just "dmrplus") as their own keywords.** Found while
    investigating a user report of repeaters missing map coordinates (which turned out to be
    unrelated - real, expected data gaps, not a bug - see the "Ohne Geoposition" discussion
    this same stretch): checking radioid.net's own live cache directly showed `"BM"` is by
    far the single most common `ipsc_network` value (361 occurrences in one country's cache,
    versus 30 combined for "Brandmeister"/"BrandMeister"), and `"DMR-plus"` (197
    occurrences) was equally common and equally unmatched by the existing "dmrplus" keyword.
    Without this, the large majority of genuinely BrandMeister/DMR+-networked repeaters
    silently got an empty `networks` set - excluded from roaming zones, static-talkgroup
    reading, and anything else keyed on that network tag being present, with no warning that
    anything was wrong. Verified against real cached data, not just plausible-looking test
    strings, both before (repeaters incorrectly showing `networks=set()`) and after the fix.

38. **Capacity stats are never recomputed automatically in response to a config edit -
    only ever from an explicit trigger, and only ever shown in `CodeplugViewerDialog`
    (right after a real generation run, or any time via "📄 Codeplugs anzeigen"), never at
    the top of `MainWindow` while still editing.** The removed design polled a snapshot
    comparison every 2&nbsp;s (`CodeplugChannelsMapPanel._check_staleness()`) and
    auto-restarted a live BrandMeister/RepeaterBook/repeatermap.de/geocoding fetch (the same
    cost as a real generation run) the moment it detected a relevant change - live numbers
    while editing sound convenient, but doing that silently in the background, on every
    relevant keystroke, made ordinary editing itself expensive and network-chatty for a
    number a user hadn't actually asked to see yet. `CodeplugStatusBar` itself wasn't
    removed - just relocated: it now lives at the top of `CodeplugViewerDialog`, filled in
    by each codeplug's own "Karte" tab build (queued one at a time,
    `CodeplugViewerDialog._pump_auto_build_queue()`, same GIL-contention reasoning as
    `CodeplugsEditor`'s own queue - see #2/#3), so stats are always for something that was
    actually just generated (or last generated), never a live guess made mid-edit. The
    now-entirely-dead machinery this obsoleted was removed outright, not just disconnected:
    `_check_staleness()`, the 2&nbsp;s polling `QTimer`, `_snapshot()`/`_last_snapshot`
    (the deep-copy staleness-comparison state #4 is about), `_StatusSplitter`/
    `_StatusSplitterHandle` (the draggable MainWindow status/tabs boundary), and
    `CodeplugStatusBar.mark_stale()`/its "⏳" row marker (its only caller was the removed
    staleness poll) - all had zero remaining callers once the poll itself was gone, not
    merely an unused-but-harmless public API left for a hypothetical future caller.

39. **The generated-output viewer reads capacity statistics from a generation snapshot,
    not a fresh preview build.** `cpgen.main()` writes `view-snapshot.json` alongside every
    successful codeplug's CSV/LST files and adds the same file to its zip. It is created only
    after the manufacturer builder has completed, so its scan-list figures use the final
    post-country-split rows rather than the preview's estimate. `CodeplugViewerDialog` loads
    that snapshot directly and no longer queues a `CodeplugChannelsWorker` for every tab at
    open time. This keeps the displayed values tied to the files being viewed and avoids a
    second live repeater/talkgroup fetch; legacy output remains readable but explicitly says
    that no saved statistics are available. The Karte/Kanäle live preview is still available
    when explicitly requested, because it deliberately answers a different question: what
    the currently saved configuration would generate now.

40. **Map marker fill colors identify the generated channel's mode/network combination,
    not merely its mode.** A repeater can generate more than one DMR channel, one per
    network, so one shared DMR color hid a material distinction in the map. Plain channels
    retain their established per-mode colors; every networked combination currently visible
    receives a unique color and legend entry. The roaming-zone marker outline stays
    independent, preserving both membership and channel-transport information at once.

41. **Opening the Codeplugs editor never starts a live channel build.** The former queued
    first-build mechanism avoided concurrent GIL contention, but still made application
    startup fetch and process every configured codeplug even when the user only wanted to
    edit configuration. The generated-output viewer already has its authoritative statistics
    snapshot (#39); per-codeplug map data is a preview and therefore starts only when the
    user clicks "🛰️ Kanäle berechnen". The APRS repeater picker remains an intentional
    on-demand exception because it cannot offer meaningful choices without that one
    codeplug's computed channel list.

42. **An enabled local override serializes values that must suppress inherited values.**
    Zone mappings deep-merge, so omitting any false checkbox value would leave a global
    true effective; all zone checkboxes are therefore explicit in a local `zones:` mapping.
    The same applies to OpenGD77's flattened `include_gps_columns` backend override. For
    generic text fields, an intentionally cleared field is preserved as an explicit empty
    string rather than being omitted and inheriting global text. The global editors retain
    their compact default-omitting form because they have no parent value to suppress.
