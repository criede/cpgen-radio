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

7. **[OpenGD77](https://www.opengd77.com) has no scan-list concept at all, by firmware design - not a gap to fill in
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
    publishes them onto the GitHub Release itself (separate, effectively unbounded storage) - they have no purpose once that run finishes. Left at the default, they silently ate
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
    `f"{callsign}-{device_id}"`), and similar. Don't reintroduce the blank-callsign rejection - see `codeplug.is_swl_callsign()`.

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
    (`AnytoneError`, uncaught at the `Anytone.build_codeplug()` call site in `cpgen.main()` - a real bug, crashing the whole run instead of skipping just this one codeplug like
    every other `BUILDER_ERRORS` case does). `dmr_id` is now defaulted to `"0"` for this
    case too (see #29's own reasoning), and only the DMR channels - which genuinely can't
    transmit without a real ID - become listen-only; a printed message (not a warning, not
    a raise) points at <https://radioid.net/register>, since "haven't registered yet" is a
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

43. **An exact cross-source RX/TX reversal is one channel, not two, and is resolved by
    source majority rather than generic source priority.** The normal same-callsign clustering
    is deliberately broad enough to flag bad source data, but frequency direction is a special
    case: when every source agrees on the unordered pair and one or more merely swap RX/TX,
    those are plainly competing descriptions of one physical repeater. A majority safely selects
    the generated orientation and is shown as a medium conflict; a tie has no trustworthy source
    preference, so the generator retains the higher receiver/output frequency and reports a
    critical conflict for review. The unordered-pair test stays tight (the normal frequency-match
    tolerance, not the broad comparison tolerance), preserving genuinely distinct channels that
    share a callsign.

44. **Inherited Zones, Contacts, and Talkgroups are visible as disabled forms inside their
    per-codeplug tabs.** This deliberately supersedes the hidden-inheritance display described
    by the v0.0.9 release notes: once these large areas became sibling tabs rather than stacked
    blocks, an empty tab gave no useful indication of what the codeplug would actually inherit.
    The disabled form keeps that effective configuration inspectable without creating a second
    editable source of truth. Toggling the local override still restores its remembered local
    state rather than serializing the displayed global values.

45. **A geo-zone's own Bands/Modes/Networks filter (`GeoZoneSpec.bands`/`modes`/`networks`)
    narrows the codeplug-wide `zones:` filter; it can never widen it.** Both filters use the
    exact same shape and the same `_filter_repeaters()` check (applied inside
    `_repeaters_in_geo_zone()`, so every consumer that matches repeaters against a `GeoZoneSpec` - capacity checks, size splits, country splits - gets it automatically, with no separate
    check duplicated in each one) precisely so a reader can't mistake this for an independent,
    zone-scoped override of the global filter: a repeater the global filter already excluded is
    gone from the shared repeater/channel pool before any geo-zone ever sees it (see "Zone types
    and how a channel ends up in one" in ARCHITECTURE.md), so no zone-level list could
    re-include it even if it wanted to. Empty (the default) means "no extra restriction beyond
    the global filter", not "no filter at all".

46. **A missing `USER_CONFIG_PATH` populates a real, opinionated starter config instead of
    `cpgen-config.yaml.example`.** The example file is a schema reference for hand-editing, not
    a sensible starting point for any particular user (it isn't even guaranteed to describe a
    runnable setup for every field). `build_default_cpgen_config()` instead builds one country
    (from `_detect_os_country()` - the OS's own "Region"/geo setting on Windows via
    `GetUserDefaultGeoName`, not the display language, which can easily disagree with it), one
    starter geo-zone around that country's own capital, every license-free zone/scan list on,
    alphabetical country/prefix zones off (so a first generated codeplug stays small and
    geographically relevant instead of dumping the whole country's repeater list into it), and
    one AT-D890UV codeplug entry under the same callsign. This only ever populates the in-memory
    form - it's never written to disk on its own, matching every other "Datei" menu action's own
    "no unsaved-changes confirmation, Save is the only thing that writes" convention, and
    `_saved_snapshot` deliberately stays `None` afterward so `is_dirty()` still reports it as
    unsaved. The same builder backs both the missing-file startup path and the new "Neue
    Konfiguration…" menu action, so they can never drift apart.

47. **`ZonesEditor.values()` always writes an explicit `generate_country_zones: false`, even
    in its otherwise-compact global form.** Every other zones boolean here defaults to `False`
    when absent from a `"zones:"` mapping (`set_values()`'s own `data.get(key, False)`), so the
    global tab's compact serialization can safely omit an unchecked one - absence already means
    "off". `generate_country_zones` is the one exception: it defaults to `True` when absent
    (`data.get("generate_country_zones", True)`, matching `codeplug.generate_zones()`'s own
    signature default), so applying that same "omit when unchecked" rule to it was actually a
    bug - a config saved with alphabetical zones deliberately turned off silently reverted to
    them being on again the next time that file was loaded, since an absent key now meant the
    opposite of what the user had actually set. Found while building the default config (#46),
    which turns this checkbox off deliberately and needs it to actually stay off across a
    save/reload. Fixed by writing it explicitly whenever unchecked, regardless of
    `include_false_booleans` - the same "false must never be assumed, only true may be omitted"
    reasoning `include_false_booleans` already exists for on every other field here, just scoped
    to this one field's own inverted default instead of gated behind that flag.

48. **`_build_map_html()`'s `labeledNames` variable silently broke every repeater marker on
    every map in the app that didn't pass its own `labeled_repeater_names`.** Its default-None
    branch wrote the bare Python object straight into the generated `<script>` via plain f-string
    interpolation (`var labeledNames = {labeled_repeater_names}`, not `json.dumps(...)`) -
    Python's `str(None)` is `"None"`, which isn't a JavaScript keyword, so the browser threw
    `Uncaught ReferenceError:
    None is not defined` on that line and aborted the rest of the script - including the
    `repeaters.forEach(...)` loop that actually creates every repeater's `L.circleMarker(...)`,
    several lines further down the SAME script block. The zone shapes above that line had
    already been drawn by the time the error hit, so a zone's own circles/hull still rendered
    fine, making "the zones show up but repeaters never do, no matter how many were found"
    exactly the symptom this actually produced - confirmed by instrumenting a real
    `QWebEnginePage.javaScriptConsoleMessage()` (`leaflet-interactive` element count: 3 before
    the fix, 106 after, for the same 57 matched repeaters). Every caller that left
    `labeled_repeater_names` at its default `None` (every one of them except
    `CodeplugChannelsMapPanel`, which always supplies a real set) was affected: `GeoZoneDialog`,
    `GeoZonesEditor`'s inline preview, `GeoZonesMapWindow`, `CodeplugViewerDialog`. Fixed by
    routing the `None` case through `json.dumps` too (`"null"`), same as every other value
    embedded into this script - the general lesson: an f-string interpolation into generated
    JS/HTML must ALWAYS go through `json.dumps()` (or equivalent escaping), never a bare Python
    value, even in a branch that "obviously" only ever produces `None`.

49. **`StringListEditor`'s Bands/Modes/Networks instances (both the codeplug-wide filter in
    `ZonesEditor` and the per-geo-zone filter in `GeoZoneDialog`, #45) drop the Up/Down buttons
    and stay sorted alphabetically instead**, via a new `sort_alphabetically` flag rather than
    changing the class's own default - most `StringListEditor` uses (`GeoZoneDialog.points_editor`,
    a hotspot zone's callsign list) have order that's actually meaningful (a route's own leg
    order, a list a human reads top-to-bottom) and keep manual Up/Down reordering. A
    bands/modes/networks filter has none: matching is `_filter_repeaters()`'s own set-membership
    check (codeplug.py), so its position in the list has zero effect on generation - Up/Down
    there was a pointless extra step, and an alphabetically-stable order makes a longer filter
    list actually scannable at a glance.

50. **The "Allgemein" tab is machine-local settings, not part of any one
    `cpgen-config.yaml`.** Callsign/API tokens/cache_dir/output_dir/expert_mode describe the
    person and machine running cpgen, not the radio config being edited - saving them inside
    whichever `cpgen-config.yaml` happened to be open meant switching config files (a normal
    workflow once "Zuletzt geöffnet" existed - see #51) silently swapped your own API tokens
    and cache location out from under you too, and every portable config file you might hand
    someone else or check into version control carried your own contact email and tokens along
    with it whether you meant to share them or not. Moved to its own file
    (`config.USER_SETTINGS_PATH`) that's loaded once per run and never touched by opening a
    different config file. `config.CpgenConfig.load()` merges it in transparently
    (`GENERAL_SETTINGS_KEYS`) so `python cpgen.py` standalone - which has zero command-line
    flags of its own and therefore no other way to learn any of these values - keeps working
    exactly as before; an old-format file's own top-level keys are a one-time migration
    fallback on both the GUI and CLI side, never a second permanent source of truth once
    `USER_SETTINGS_PATH` exists. `cache_dir`'s own default also became OS-specific in the same
    change (`config._default_cache_dir()` - `%APPDATA%\cpgen\cache` on Windows, the existing
    `~/.cache/cpgen` elsewhere) since it was already being pulled out of one-size-fits-all
    territory; `USER_CONFIG_PATH`/`USER_SETTINGS_PATH` themselves deliberately did NOT get the
    same treatment - they stay the same simple `~/.config/cpgen/`-shaped path on every OS,
    since being simple to explain and find (one location, no per-OS lookup table to remember)
    matters more for a settings file a user might need to point at manually than the extra
    idiomaticity would buy.

51. **Opening a different config file (or creating a fresh default one) asks about unsaved
    changes; recent-files bookkeeping never does.** `_confirm_discard_before_opening()` reuses
    `is_dirty()` unchanged (it already covers both `cpgen-config.yaml` and "Allgemein" - #50),
    so a dirty edit in either one is caught before it's silently discarded by opening something
    else - previously only quitting or generating asked. Choosing "Verwerfen" (discard) also
    reverts `general_tab` to its own last-saved values (`_revert_settings_to_saved()`), not just
    whatever the newly-opened file provides - otherwise "discard my changes" would silently
    leave an unsaved Allgemein edit sitting in the form uncommitted, half-discarded. The
    "Zuletzt geöffnet" list (up to 20, most-recent-first) is deliberately NOT part of this
    dirty-tracking at all: it's updated and persisted immediately, byte for byte, the moment a
    file is opened or saved (`_add_recent_file()`, a targeted read-modify-write against
    USER_SETTINGS_PATH's own `recent_files:` key, never through `general_tab`'s in-memory
    state) - treating "you just opened a file" as an "unsaved change" needing its own
    confirmation would be absurd.

52. **#50 reverted: the "Allgemein" tab saves together with whichever `cpgen-config.yaml`
    is open again, exactly as it did before #50.** On reflection, keeping one config file
    self-contained (portable, and directly usable by a plain CLI run on its own, no companion
    settings file to also carry around or keep in sync) outweighed #50's own "don't swap my
    tokens out from under me when I switch files" motivation. `USER_SETTINGS_PATH` now holds
    only the "Zuletzt geöffnet" list (#51's own reasoning for keeping THAT out of the portable
    config still applies unchanged - it's pure GUI bookkeeping, not configuration a CLI run or
    a shared file would ever want). `config.CpgenConfig.load()` no longer reads
    `USER_SETTINGS_PATH` at all; `is_dirty()` is back to comparing `collect()` alone
    (`general_tab.values()` is part of that dict again, not tracked separately); and
    `_confirm_discard_before_opening()`'s "Verwerfen" branch needs no explicit revert step any
    more - the caller's own subsequent `_populate()` call already restores `general_tab` along
    with everything else, since it's populated from the same `data` dict again. One practical
    consequence worth calling out on its own: creating `USER_SETTINGS_PATH` for the first time
    (the first file ever opened or saved) no longer prompts for a callsign - it holds nothing
    callsign-shaped any more, so there's nothing left to ask about.

53. **repeaterbook.com/repeatermap.de stay optional and silently skip without a token -
    "Zugänge prüfen" (each `*.check_connectivity()`) reports reachability instead of gating
    generation on it.** The original ask was "abort with a popup if no token is configured" for
    both sources, but repeatermap.de's own "optional, silently skip" design (`get_country()`'s
    own docstring) is deliberate: its tokens aren't self-service, so most users will never have
    one, and hard-erroring there would break German-country generation for essentially everyone.
    Rather than making the two sources inconsistent (repeaterbook hard-fails, repeatermap
    silently skips) or breaking repeatermap's own existing contract, the feature became a
    reporting tool instead: a small "Zugänge" panel on the "Allgemein" tab, covering all five
    live sources uniformly (not just these two), that answers "is this reachable right now"
    without ever blocking or failing a real generation run over it. Each source's own
    `check_connectivity()` (repeaterbook.py/repeatermapde.py/radioid.py/geoapi_world.py/
    brandmeister.py) deliberately reuses the SAME real request path real generation would use
    (`force_refresh=True` through the normal public method, not a bespoke "ping"), scaled down
    to the smallest genuinely real probe available per source (a tiny fixed country for
    repeaterbook, a single callsign lookup for radioid, a single place-name geocode for
    geoapi.world) rather than a fabricated lightweight endpoint - so a green check here means
    generation would actually work, not just that a socket connected. repeatermap.de/radioid.net
    report `"skipped"` (not `"ok"` or `"error"`) when their own prerequisite (a token / a
    configured callsign) is missing, matching their real "quietly not used" behavior instead of
    implying either success or failure. Auto-triggered checks (tab shown, a token/User-Agent
    field's `editingFinished`) are throttled to at most once every 30s specifically because
    repeaterbook.com's own rate-limit cooldown (`RATE_LIMIT_COOLDOWN_HOURS` in repeaterbook.py)
    is shared across every country - an unthrottled check firing on every tab switch could trip
    it and block real generation for hours, which would be a much worse outcome than the check
    being slightly stale.

54. **#53's own description ("repeaterbook.com/repeatermap.de stay optional and silently
    skip without a token") is now actually true of repeaterbook.com too, not just repeatermap.de.**
    At the time #53 was written, `RepeaterBook.get_country()` still tried an unauthenticated
    request whenever `api_token` was empty (repeaterbook.com's API docs now say a token is
    required - see the module docstring - so that request would just fail anyway, with a
    confusing error deep in an exception rather than a clear, immediate "skipped"). Explicitly
    requested afterward: `get_country()` now returns `[]` immediately without a token, exactly
    mirroring `RepeaterMap.get_country()`'s own established contract - no request, no cache
    write, the other sources (BrandMeister/radioid.net/repeatermap.de) still fill in the gap.
    `check_connectivity()` was updated to match (now also returns `"skipped"`, not attempting a
    request either) - the two sources' own connectivity-check behavior needed to change
    together with their real fetch behavior, or the panel would report "reachable" for a
    request that was never actually made.

55. **Every live API client now sends the SAME User-Agent shape,
    `cpgen-radio/<APP_VERSION> (<callsign-or-email>)`, and shares ONE optional override field
    across all five sources instead of each having its own.** Previously each of the five
    data-source modules had its own hardcoded product name
    ("cpgen-repeaterbook-client"/"cpgen-radioid-client"/...) and a fixed, never-updated "/1.0" -
    neither told repeaterbook.com's own operators anything real about which cpgen version was
    actually making a request, and geoapi_world.py sent no User-Agent header at all. `config.
    _detect_app_version()` resolves the real version two ways: a frozen/packaged build reads a
    small `_version.txt` build_portable.py bundles next to the executable (from the
    `CPGEN_VERSION` environment variable release.yml sets from the pushed git tag - there's no
    `.git` directory once packaged); a source checkout asks `git describe --tags` directly, so a
    development build never silently claims to be an official release. Falls back to
    "0.0.0-dev" if neither resolves - this is only ever a courtesy identification string, never
    load-bearing, so it deliberately never raises. The override (`user_agent_override`, GUI:
    "Allgemein" tab, Expert-Modus only) moved from repeaterbook-only to a single top-level
    `CpgenConfig` field threaded through all five `*_config()` builders - the identifying
    string an API sees isn't a per-source concern, it's "who is this app pretending to be" as a
    whole. An old config's own `repeaterbook: user_agent:` (its previous, sole location) is
    honored as a one-time migration fallback, same pattern as every other moved-field migration
    in this file.

56. **Codeplug generation reads from whichever `cpgen-config.yaml` is actually open in the
    editor (`MainWindow.current_path`), not always `config.USER_CONFIG_PATH`.** Previously
    `cpgen.main()` had no way to load a config from anywhere else, so `_generate_codeplugs()`
    had to warn "this will generate from X, not the file you just saved to Y" whenever they
    differed - a confusing gap between what the user just edited/saved and what actually got
    built, exactly the opposite of what a "Codeplugs generieren" button should do. `cpgen.main()`
    gained a `config_path` parameter (default `None`, meaning `USER_CONFIG_PATH` - a plain `python
    cpgen.py` CLI run is completely unaffected), threaded through `config.CpgenConfig.load()`
    (now also `path`-parameterized) and `config.load_raw_config()`/`save_raw_config()` (so a
    geo-zone radius auto-shrink write-back lands in the SAME file generation read from, not
    always `USER_CONFIG_PATH` regardless - the two must never diverge, or the write-back would
    silently edit a file nobody asked it to). `config_gui.py`'s `GenerationWorker`/
    `GenerationDialog` pass `self.current_path` through; the old warning dialog was removed
    entirely, since the situation it warned about can no longer happen -
    `_generate_codeplugs()`'s own is_dirty()-triggered save-prompt already guarantees
    `current_path` is a real, just-saved file by the time generation actually starts (see
    `_create_default_config()` leaving `current_path` at `None` until a first "Speichern"
    behaves like "Speichern unter…" and actually succeeds).

57. **`AprsTalkgroupsEditor`'s two explanatory paragraphs moved out of the shared editor and
    into `AprsTalkgroupsTab` (the global-only wrapper); the shared editor itself now shows a
    short bold label plus a tooltip instead.** The editor is used both as the whole "APRS-
    Talkgroups (global)" tab's own content (a full main-window tab's worth of vertical room to
    spend on prose) and, unmodified, as the per-codeplug override's inner widget (nested inside
    `CodeplugWidget.section_tabs`, competing for space with Zonen/Kontakte/Talkgroups/Geräte-
    Standardwerte/OpenGD77). `TalkgroupsEditor`/`TalkgroupsTab` already establish this same
    split - the reusable, both-contexts editor stays lean (just its table + buttons), and only
    the global-only wrapper adds explanatory paragraphs above it. `AprsTalkgroupsEditor` was the
    one exception, baking its own two paragraphs directly into the shared class, so the per-
    codeplug tab paid their full vertical cost too even though it has far less room to spare.
    Fixed by moving the paragraph TEXT itself onto `AprsTalkgroupsEditor.NETWORKS_HELP`/
    `REPEATERS_HELP` class-level constants (a single source of truth for the wording, not
    duplicated across two places) - the shared editor uses them as tooltips, `AprsTalkgroupsTab`
    still renders them as full paragraphs by reading the same constants.

58. **`build_portable.py` now writes and bundles `_version.txt`; the three "Build portable
    distribution" steps in `release.yml` now set `CPGEN_VERSION`.** #55 built
    `config._detect_app_version()`'s frozen-build path expecting a `_version.txt` next to the
    executable, but never actually implemented the write/bundle side that produces it - a real
    packaged build would have silently always fallen back to "0.0.0-dev" in its User-Agent,
    never the real tag, even though the installer/`.deb` build steps in the same workflow
    already set `CPGEN_VERSION` for their own purposes. Found by auditing "is anything still
    open" after #55-#57 landed, not reported by the user. `build_portable.py` gained
    `write_version_file()` (reads `CPGEN_VERSION`, defaults to "0.0.0-dev", writes it to
    `build/_version.txt`), called before constructing the PyInstaller args and added via the
    same `--add-data` pattern already used for `cpgen-config.yaml.example`/`ovfrequenzen.yaml`/
    the APRS sprite sheets. `release.yml`'s portable-build steps now carry the identical
    `env: CPGEN_VERSION: ${{ github.ref_type == 'tag' && github.ref_name || '0.0.0' }}` block
    the installer steps already had.

59. **"Über" > "Datenquellen" entries now open the source's site in the default browser
    when clicked**, instead of being disabled, display-only text. Requested right after #55
    shipped the attribution list itself - `QDesktopServices.openUrl()` against
    `https://<domain>` from `DATA_SOURCE_URLS`, no new state.

60. **`seed_cache/` (the ~9 MB curated pre-fetched cache snapshot bundled into every
    release) is removed entirely**, along with `build_portable.py`'s `seed_cache()`/
    `--no-cache-seed`, `config.bootstrap_cache_from_bundle()`, and every doc/CI reference to
    either. Explicitly requested. A packaged install now starts with an empty cache and fills
    it from live API calls on first use, exactly like a source checkout always did - simpler
    than keeping a second, occasionally-stale copy of repeater/talkgroup/geocoding data in
    sync by hand, and removes both the repo weight and the per-release build step that copied
    it into `dist/cpgen/cache/`.

61. **The four API tokens/keys `GeneralTab` saves are now encrypted at rest with
    AES-256-GCM (`secret_store.py`), a fixed key hardcoded in that file.** Explicitly
    requested. This is deliberately NOT real secrecy - the key is a constant shipped in this
    same open-source file, identical in every checkout/build, so anyone with a copy of cpgen
    can trivially decrypt any blob it produces; there is no user passphrase or per-machine
    key. What it actually buys: a stray `cat`/`grep`/screen-share of `cpgen-config.yaml`, an
    unencrypted backup/cloud-sync snapshot, or a support screenshot no longer hands over a
    plaintext token - see `secret_store.py`'s own docstring for the honest scope of this.
    Encryption happens ONLY at the disk boundary - `config.encrypt_secret_fields()`/
    `decrypt_secret_fields()` (`config.SECRET_FIELD_PATHS`: `repeaterbook`/`repeatermap`/
    `radioid`'s `api_token`, `geoapi_world`'s `api_key`), called from the four places that
    actually read/write `cpgen-config.yaml` bytes (`config._read_yaml()`/`save_raw_config()`,
    `config_gui.py`'s `load_yaml()`/`save_yaml()`) - `CpgenConfig` fields, GUI widgets, and
    every in-memory YAML dict elsewhere in the app stay plaintext, so nothing downstream needed
    to change. Both transform functions return a NEW dict rather than mutating their argument
    in place - `config_gui.py`'s `save_file()` keeps its own plaintext `data` around afterward
    as `_saved_snapshot` for `is_dirty()`'s comparison; mutating it into ciphertext there would
    have made every file look permanently dirty right after being saved. A value without the
    `enc:v1:` prefix is treated as legacy plaintext (a config saved before this existed) and
    passed through unchanged on read, encrypted on the next save - same one-time, read-side
    migration pattern used elsewhere in `config.py`. A blob that fails to decrypt (hand-edited,
    truncated, corrupted) is treated as empty rather than raising - losing one token just means
    re-entering it, far less disruptive than the whole config file failing to load. Added
    `cryptography` as a new runtime dependency (`requirements.txt`) for `AESGCM`; `PyYAML`/
    `PySide6` were previously the only two. `build_portable.py` bundles it via
    `--collect-all cryptography`, same pattern as `--collect-all PySide6` for `QtWebEngine`'s
    own binary pieces.

62. **Every live API client's default User-Agent no longer identifies the installation
    (callsign/contact_email) - it's now a fixed `cpgen-radio/<version>
    (https://github.com/criede/cpgen-radio; db9cr@darc.de)` for every installation, and the
    "Kontakt-E-Mail (Fallback für User-Agent)" field is removed entirely.** Explicitly
    requested, right after #55 shipped the previous per-installation ident
    (`<callsign-or-contact-email>`). The new fixed pair - a link to the project itself (so an
    API operator can see what's making the request and why) plus the maintainer's own contact - follows the same convention as other self-identifying bot/client User-Agents (e.g.
    Googlebot's own docs URL); nothing about who's running any particular copy of cpgen
    belongs in a value every installation now sends identically.
    `config.PROJECT_URL`/`CONTACT_EMAIL`/`default_user_agent()` are the one shared source of
    truth; each of the five data-source modules' own `user_agent()` calls
    `config.default_user_agent()` unless `user_agent_override` is set (unchanged). Removed
    `contact_email` from `CpgenConfig` and from all five `*_config()` builders/API dataclasses - its only use anywhere in the codebase was this ident fallback (confirmed by search - not
    used in any actual request body/params, unlike `callsign`, which radioid.net's own
    `check_connectivity()` still uses for a real DMR-ID lookup and therefore stays). Also
    removed from `config_gui.py`'s `GeneralTab` (widget, form row, `values()`/`set_values()`)
    and `KNOWN_TOP_LEVEL_KEYS` - an old config file's leftover `contact_email:` key is now
    flagged by `_check_structure()` as unrecognized and offered for removal, the same
    migration path used for any other retired top-level key.

63. **Every error a live data-source module's own `_download()` raises now includes the
    actual request headers sent (`User-Agent` plus whichever token/key header that source
    uses), not only for an authentication failure - any API error.** Explicitly requested,
    first scoped to "on an auth error" then broadened to "on every API error" in the same
    breath - the point is debugging a wrong/stale token from the "Zugänge prüfen" panel
    without having to go add print statements, and a malformed request can fail in ways that
    don't come back as a clean 401/403 (a network error, an unexpected body), so restricting
    this to auth errors specifically would have missed exactly the cases where seeing what was
    actually sent matters most. `geoapi_world.py` is the one exception among the five - its
    `api_key` travels as a `key` query parameter, not a header, so its error messages show the
    full `query_params` dict instead (still built alongside `headers`, both included).
    `check_connectivity()` (all five modules) already just relays `str(exc)` verbatim, so this
    message reaches `GeneralTab`'s connectivity table with no separate plumbing; a plain
    `item.setToolTip(message)` was added there since the "Status" column itself is usually too
    narrow to show the full text at once. These are real credential values shown in plaintext - deliberately so, since this is a local panel the user themselves is reading to debug
    their own setup, never logged or transmitted anywhere else.

64. **The four API token/key fields on the "Allgemein" tab no longer show a value that's
    already stored - they stay empty, with a "🔒 ... hinterlegt" hint label taking their place;
    typing a new value overwrites the stored one, leaving the field empty on save keeps it
    unchanged.** Explicitly requested. Previously `set_values()` put the loaded (decrypted)
    token straight back into its own edit field - anyone glancing at the "Allgemein" tab, or a
    screen-share/screenshot of it, saw the plaintext token, which rather undercut #61's own
    at-rest encryption (the value was still one screen-look away in the UI that edits it).
    `GeneralTab._stored_secrets` now holds the actual loaded value per field; `values()`'s
    `_resolve_secret()` returns the typed value if the field is non-empty, else falls back to
    `_stored_secrets` - an empty field is therefore unambiguous ("keep what's stored"), never
    confused with "clear the token" (there is currently no UI action that clears a token once
    set - typing a space-only value would still count as empty after `.strip()`, same
    intentional interpretation the field's other whitespace-stripping already has). Both
    `values()` and `set_values()` needed this specifically because they're the same two
    methods `is_dirty()`'s `collect() != _saved_snapshot` comparison and `MainWindow.save_file()`
    build on - an empty field silently returning `""` instead of falling back would have
    either dropped every stored token on the next save, or made every file with a token look
    permanently dirty right after loading it; both were checked against directly (load a file
    with a token, confirm not dirty; leave the field empty and save, confirm the token
    round-trips unchanged in the file). `save_file()` also calls the same
    `refresh_secret_fields()` right after a successful save (passing the just-saved `data`) so
    a freshly typed token doesn't sit visible in its own field afterward - it clears and the
    hint reappears, exactly as if that value had just been loaded from disk. The two fields
    gated by Expert-Modus (`radioid_token_edit`/`geoapi_world_key_edit`) needed their hint
    label wrapped into the same row layout as the edit field (`_radioid_token_row`/
    `_geoapi_key_row`) so `set_expert_mode()`'s existing `QHBoxLayout`-aware visibility toggle
    (already used for `_cache_dir_row`) shows/hides the hint along with its field, not just the
    field alone.

65. **Bug fix: `"user_agent_override"` was missing from `KNOWN_TOP_LEVEL_KEYS`, so it was
    silently stripped from every config on the very next load after being saved.** User-
    reported: the override showed in the UI and worked, was saved, but was gone after a
    program restart. Root cause: #55 moved `user_agent_override` out of
    `repeaterbook: user_agent:` to become its own top-level YAML key, but never added it to
    `config_gui.py`'s `KNOWN_TOP_LEVEL_KEYS` - `_check_structure()` (`load_file()`'s own
    unknown-top-level-key check, meant for genuinely stale config sections) therefore saw it as
    unrecognized on every load and offered to strip it, and "Entfernen und fortfahren" is the
    only way past that dialog (there's no "keep it, I don't know why you're asking" option) -
    so the very next load after saving an override deleted it. Fixed by adding
    `"user_agent_override"` to `KNOWN_TOP_LEVEL_KEYS`. Verified with a save→fresh-load round
    trip asserting `QMessageBox.exec()` is never called (would mean the dialog fired again) and
    the field's value survives unchanged.

66. **"Zugänge prüfen" no longer runs automatically - only on an explicit click of its own
    button, now positioned above the table instead of below it.** Explicitly requested:
    "nicht bei jedem Start prüfen, sondern nur auf Knopfdruck." Previously
    `GeneralTab.showEvent()` ran a check every time the tab was shown (including at startup,
    since it's often the first tab open), and `editingFinished` on any token/User-Agent field
    ran one too, both throttled to at most once every 30s
    (`_AUTO_CHECK_MIN_INTERVAL_SECONDS`) specifically to keep that automatic behavior from
    tripping repeaterbook.com's own shared rate-limit cooldown - the throttle was a mitigation
    for a problem the auto-triggers themselves created. Removing the auto-triggers removes the
    need for it: `_check_connectivity()` no longer takes a `force` parameter, no longer checks
    elapsed time, and `_last_connectivity_check`/`_AUTO_CHECK_MIN_INTERVAL_SECONDS` are gone -
    the only guard left is "don't start a second worker while one's already running" (a
    same-instant double-click, not a rate concern). `showEvent()` itself is removed entirely
    (it did nothing else). Verified: emitting a field's `editingFinished` and calling
    `showEvent()` directly both leave `_check_connectivity()` uncalled; `connectivity_check_btn`
    still triggers it, and now sits above `connectivity_table` in `connectivity_box`'s layout,
    not below.

67. **A brand-new configuration's default DMR contact/talkgroup ID is now `8`, matching
    its own `default_talkgroup` (already `8`) - not `AnytoneConfig`/`OpenGD77Config`'s own
    dataclass default of `"7"`.** Explicitly requested. `build_default_cpgen_config()` now
    sets `generic: {default_contact_id: "8", ...}` explicitly, rather than leaving the key
    absent and letting it fall through to the manufacturer backends' own hardcoded `"7"` - the
    same `_deep_merge(generic_settings, generic_override)` path `CpgenConfig.codeplugs()`
    already resolves `aprs_digipeater_path` through. This only changes what a NEW config
    starts with; an existing config's own `generic:`/`anytone:`/`opengd77:` value (or the
    unchanged `"7"` default for one that never set it) is untouched.

68. **The default User-Agent is now one hardcoded literal, `config.DEFAULT_USER_AGENT`
    (`"cpgen-radio/1.0 (https://github.com/criede/cpgen-radio;db9cr@darc.de)"`), the same
    string for every installation and every version - no longer composed from
    `config.APP_VERSION`.** Explicitly requested, exact string specified verbatim (including
    no space after the `;`, unlike #62's own formatting). `PROJECT_URL`/`CONTACT_EMAIL` (two
    separate constants #62 introduced) are removed - `DEFAULT_USER_AGENT` replaces both, and
    `default_user_agent()` now just returns it directly rather than formatting an f-string.
    `config_gui.py`'s `user_agent_override_edit` tooltip was updated to show
    `DEFAULT_USER_AGENT` verbatim instead of composing the old `<Version> (<url>; <email>)`
    shape. `config.APP_VERSION`/`_detect_app_version()` (the git-describe/`_version.txt`
    detection #58 built out, `build_portable.py`'s version bundling and
    `release.yml`'s/`.gitlab-ci.yml`'s `CPGEN_VERSION` env var included) are left in place
    unchanged, even though the User-Agent was their only consumer - removing that
    infrastructure is a separate decision this request didn't ask for, and `APP_VERSION`
    remains correct as general-purpose "what version is this" plumbing regardless of what, if
    anything, currently reads it. The optional override
    (`CpgenConfig.user_agent_override`, "Allgemein" tab, Expert-Modus only) is unaffected -
    still one shared field covering all five sources, checked unchanged before this line was
    added.

69. **Bug fix: `repeaters._from_repeatermap()` now swaps repeatermap.de's own "rx"/"tx"
    fields - they're from the REPEATER's own perspective, not the operator's radio's, the
    opposite of what an earlier version of this module claimed.** User-reported, stated with
    confidence as a correction, not a question - repeatermap.de's "rx" is what the repeater
    itself receives (the radio's own transmit/uplink frequency), and "tx" is what the repeater
    transmits (the radio's own receive/downlink frequency) - exactly backwards from
    `Repeater.rx_frequency`/`tx_frequency`'s own convention (the radio's perspective, what
    every other source here already matches). The previous code took `record.get("rx")`/
    `record.get("tx")` straight through unswapped, with a module docstring in
    `repeatermapde.py` explicitly claiming this had been "verified against qdmr's own Channel-
    filling code" - that claim was wrong (or repeatermap.de's own field semantics differ from
    however that verification read them; either way, the resulting behavior was wrong). Fixed
    by swapping in `_from_repeatermap()` (`rx = record.get("tx")`, `tx = record.get("rx")`) -
    the exact same correction `_from_hotspot_device()` already applies to BrandMeister's own
    hotspot "tx"/"rx" pair, which uses the identical repeater/device-perspective convention.
    Both the function's own docstring and `repeatermapde.py`'s module docstring were corrected
    to describe the real (repeater's-perspective) convention rather than the disproven claim -
    per this repo's own append-only convention, the wrong claim was corrected in place rather
    than silently deleted, since the code comment IS the artifact being fixed here, not a
    separate decision record.

70. **Bug fix: the "verwaiste Codeplug-Ordner" (orphaned codeplug folder) check offered to
    delete a codeplug that was just generated and definitely still exists in the open config,
    while a genuinely orphaned folder from a DIFFERENT config went unflagged.** User-reported
    with a screenshot, then confirmed by a second report identifying the actual orphan
    (`DA1EE-1`) that should have been flagged instead. Root cause: `_known_codeplug_names()`
    always called `CpgenConfig.load()` with no path, i.e. always `USER_CONFIG_PATH` - the
    exact same class of bug #56 already fixed for generation itself (`cpgen.main()`'s own
    `config_path`), just missed here. Anyone whose open config lives anywhere other than
    `USER_CONFIG_PATH` (any file that isn't the very first one ever created - see
    `MainWindow._save_as()`'s own suggested-filename logic, which defaults to
    `cpgen-config-<callsign>.yaml`) got exactly backwards results: every codeplug in their
    REAL, currently-open config looked orphaned (nothing in `USER_CONFIG_PATH` matched it),
    while whatever `USER_CONFIG_PATH` happened to still contain (an older config, from before
    they started using a named file) was wrongly treated as still-legitimate and never
    flagged, however stale. Fixed by giving `_known_codeplug_names()` a `config_path`
    parameter (default `None` -> `USER_CONFIG_PATH`, same default `CpgenConfig.load()` itself
    uses, so nothing else calling it without one silently breaks) and threading the real path
    through both call sites: `GenerationDialog._view_codeplug()` now passes
    `self.config_path` (a new attribute - the constructor already received it for
    `GenerationWorker`, just never stored it) and `MainWindow._view_codeplugs()` now passes
    `self.current_path`. Verified by reproducing the exact reported scenario: a config at
    `USER_CONFIG_PATH` defining `DA1EE-1`, a second, actually-open config elsewhere defining
    `DB9CR-890`, both folders present on disk - before the fix, `DB9CR-890` was the one
    flagged as orphaned; after, only `DA1EE-1` (absent from the real, open config) is.

71. **Startup now reopens whichever config file was actually open last, not always
    `USER_CONFIG_PATH` regardless.** Explicitly requested - the same underlying gap #70 (and #56 before it) already fixed elsewhere: `USER_CONFIG_PATH` is only ever the very first
    config a fresh install creates (see `MainWindow._save_as()`'s own suggested-filename
    logic), so anyone who saved theirs anywhere else (`cpgen-config-<callsign>.yaml`, a
    portable/shared file, one moved by hand) had every session start back at whatever's still
    sitting at `USER_CONFIG_PATH` - stale, unrelated, or simply absent - instead of the file
    they actually work in. `MainWindow.__init__()` now calls a new
    `_most_recent_existing_file()` first: walks `self._recent_files` (already most-recent-
    first, populated by `_ensure_settings_loaded()`) and returns the first entry that still
    exists on disk, skipping - not stopping at - one that's been deleted/moved/renamed since,
    so a single stale entry doesn't fall all the way back past an older-but-still-real one.
    Falls back to `USER_CONFIG_PATH` (existing behavior, unaffected for anyone who's never had
    a recent-files entry - a pre-existing install upgrading into this feature) and then to
    `_create_default_config()` (a genuinely fresh install), same two-step fallback order as
    before, just with the actual last-opened file tried first. Verified all four paths: fresh
    install (still creates a default config), a legacy `USER_CONFIG_PATH`-only setup with no
    recent-files entry (still opens it), a last-opened file that differs from
    `USER_CONFIG_PATH` (now correctly reopened instead of `USER_CONFIG_PATH`), and that
    entry having been deleted since (falls through to the next fallback rather than crashing
    or silently opening nothing).

72. **`_compare_group()`'s RX/TX-frequency and color-code disagreements now get a
    source-majority check too, downgrading "critical" to "medium" when one is possible -**
    generalizing the majority-vote severity logic `_swapped_frequency_orientations()`/
    `_resolved_frequency_primary()` already used, until now, only for an exact RX/TX
    reversal. Explicitly requested. New `_majority_value(values, tolerance=0.0)`: buckets a
    disputed field's per-source values by agreement (within `FREQUENCY_MATCH_TOLERANCE_MHZ`
    for a frequency, exact equality - `tolerance=0` - for an int like color_code), returns
    `(majority_value, agreeing_sources)` only if the largest bucket is STRICTLY bigger than
    every other one - with at most 3 contributing sources (`_SOURCE_PRIORITY`), that only ever
    fires on a genuine 2-out-of-3 split; a 2-source disagreement (always an unbreakable 1-1
    tie) or a 3-way split (1-1-1) correctly stays `None` -> `"critical"`. Each of
    `rx_frequency`/`tx_frequency`/`color_code`'s own conflict message now also states which
    outcome it reached ("Mehrheit `<value>`: `<sources>`" or "keine Mehrheit"), matching
    `frequency_direction`'s own established wording. Deliberately scoped to
    `ChannelComparison`'s own review-tab severity display ONLY -
    `_resolve_group()`/`build_country_repeaters()` (the real merge behind actual codeplug
    generation) is UNCHANGED: a disputed rx_frequency/tx_frequency/color_code still takes the
    highest-`_SOURCE_PRIORITY` source's value there regardless of any majority, exactly as
    before. The RX/TX-reversal case is the one pre-existing exception where a majority genuinely
    does drive real resolution (`_resolved_frequency_primary()`, unaffected by this entry) -
    extending majority-based resolution to the real merge path for the other three fields as
    well was considered but not implemented: nothing asked for it, and it would change actual
    generated channel data rather than only a diagnostic label, a materially bigger and riskier
    change than what was requested here.

73. **New module `copernicus_dem.py`: ground elevation lookup for a (lat, lon) via
    Copernicus DEM GLO-30, ESA/Copernicus' public ~30m global DEM, fetched as Cloud-Optimized
    GeoTIFFs from AWS Open Data (`https://copernicus-dem-30m.s3.amazonaws.com`, no AWS
    credentials needed).** Explicitly requested: a module that, given coordinates, fetches the
    right tile, caches it for later lookups in the same tile, and returns the elevation - plus
    integration into the existing Cache-Management dialog. Tile naming
    (`Copernicus_DSM_COG_10_<N/S><lat:02d>_00_<E/W><lon:03d>_00_DEM`) and georeferencing
    (`ModelPixelScaleTag`/`ModelTiepointTag`, read per-tile rather than assumed fixed - column
    count varies by latitude band, row count doesn't) were both verified against a real
    downloaded tile, not taken from documentation alone; a computed elevation for Berlin
    (35.7m) and Buenos Aires (18.7m) matched real-world plausibility as an end-to-end sanity
    check. Needs `tifffile` (pure-Python GeoTIFF reader) + `imagecodecs` (a compiled
    dependency tifffile delegates to) - Copernicus DEM's own COGs use TIFF's "floating point
    predictor" (predictor 3), confirmed empirically that tifffile has no pure-Python fallback
    for it (`ValueError: PREDICTOR.FLOATINGPOINT requires the 'imagecodecs' package`) -
    implementing that predictor's own byte-plane un-shuffling by hand to avoid the dependency
    was considered and rejected: correctness-critical numeric decoding is exactly the kind of
    thing to trust a mature, widely-used library for rather than reimplementing, especially
    when the dependency (like `cryptography` before it) has solid prebuilt-wheel support and
    is a bounded, one-time cost. `numpy` (`tifffile`'s own dependency, and used directly here
    for pixel-value access) was added alongside both. Caching: the whole tile file (several MB
    to several tens of MB) is cached forever under `cache_dir/copernicus_dem/` - no
    `max_cache_age_days`, since terrain data doesn't go stale like a live repeater database -
    plus a `.missing` marker for a confirmed-uncovered cell (open ocean far from any
    coastline) so a later lookup there skips the network entirely; a bounded (8-tile)
    in-memory LRU of decoded arrays avoids re-decoding the same tile's TIFF repeatedly within
    one process without ever needing a second download (an evicted tile just gets re-decoded
    from the still-cached file). `CopernicusDemConfig` gained the same `user_agent()`/
    `user_agent_override` pattern the other five sources share (`config.CpgenConfig` gained a
    matching `copernicus_dem_config()` builder) - `default_user_agent()`'s own docstring/
    comments updated from "five" to "six" data-source modules accordingly. Cache-management
    integration: `cache_admin.py`'s own module docstring explains why Copernicus DEM is
    deliberately NOT part of `SOURCES`/the per-country model the other three sources share (no
    enumerable tile list the way a fixed country list is, no `api_token`, no refresh concept) -
    `elevation_cache_status()`/`elevation_invalidate_all()` are its own small, parallel surface
    instead, and `config_gui.py`'s `CacheManagerDialog` gives it its own UI section
    (`_build_elevation_box()`: a status line - tile/marker count, total size on disk - plus one
    "Invalidieren" button, no per-item list, no "Aktualisieren") rather than forcing it through
    `_build_source_box()`'s per-country widget. Added `numpy`/`tifffile`/`imagecodecs` to
    `requirements.txt` and `--collect-all` entries for all three to `build_portable.py`
    (`imagecodecs` especially ships many compiled codec extensions plain import analysis can't
    enumerate in advance). No existing feature calls this module yet - it was requested and
    built as standalone, verified groundwork, not wired into any specific consumer (e.g.
    antenna-height/coverage estimates) that wasn't actually asked for.

74. **New zone type: "Zone für jeden OV erzeugen" (`zones: ov_voronoi_zones`) - one zone
    per geocoded Ortsverband, holding every real repeater whose geographically nearest
    Ortsverband is that one (a Voronoi-cell assignment).** Explicitly requested, a genuinely
    different kind of zone from the pre-existing `ov_zone` (which bundles the OV round-table
    channels themselves, not repeaters) - both share `ov_frequenzen.OvChannelSpec`'s own
    already-geocoded Ortsverband locations, but group entirely different things.
    `_build_ov_voronoi_zones()` (`codeplug.py`) computes cell membership directly via argmin
    over great-circle distance (`_haversine_km()`, new - a real spherical distance, not the
    existing `_local_xy()` flat approximation, since that one assumes one fixed origin stays
    accurate around, which doesn't hold for comparing distances from many different points at
    once) to every geocoded Ortsverband (deduped by DOK, since one Ortsverband's several bands
    in `ov_channels` all share one location) - this IS the standard nearest-site definition of
    a Voronoi cell, so there was no need to construct the tessellation's own cell polygons at
    all, only which site is nearest to each point. No distance cutoff - every Ortsverband
    claims unbounded territory, matching a real Voronoi diagram's own unbounded cells (a
    repeater in a region with sparse OV coverage can end up assigned to a fairly distant one;
    nothing was asked for a cutoff, and adding one would just be an arbitrary, unrequested
    threshold). Draws from `country_channels` (excludes hotspot/license-free/OV-frequency/
    CALL-APRS channels, the same pool country/prefix zones use) rather than a broader pool -
    this is about real repeaters specifically, and membership is independent of - freely
    overlapping with - a repeater's own country/prefix zone and any geo-zone, the same multi-
    zone-membership pattern already used throughout `generate_zones()`.

    Naming: originally planned as a new marker character (`#`), but a real end-to-end test
    caught it colliding with `COUNTRY_ZONE_NAME_MARKER` (also `"#"`, already in use for
    country/prefix zones) BEFORE this shipped - every other "unconfirmed but safe" character
    in `DEFAULT_NAME_CHARS` turned out already claimed too (`_`/`.`/`+`/`*` all pre-existing),
    so introducing yet another untested character was rejected in favor of reusing
    `OV_ZONE_NAME_MARKER` (`"-"`) instead - these zones ARE conceptually part of the same "OV"
    family as the combined round-table zone, just grouping repeaters instead of round-table
    channels, and `ov_frequenzen.channel_label(dok, ortsverband)` (e.g. "OV-B01 B") already
    reads naturally with that marker prepended ("-OV-B01 B"), distinct from the combined
    zone's own fixed "-OV-FREQUENZEN" name. Verified with a synthetic 3-OV/4-repeater scenario
    (correct nearest-neighbor assignment, a no-coordinates repeater correctly left
    unassigned), the disabled-flag and no-geocoded-Ortsverband no-op cases, a full
    `generate_zones()` run confirming multi-zone membership and correct, non-colliding names
    when both `ov_zone` and `ov_voronoi_zones` are on at once, and the full GUI-to-
    `zone_filters` plumbing (new `ZonesEditor.ov_voronoi_zones_check`, same
    `boolean_controls`/`set_values()` pattern as `ov_zone`, working in both the global "Zonen"
    tab and a per-codeplug override since both reuse the one `ZonesEditor` class). No config.py
    schema changes were needed - `zone_filters` is already a free-form dict passed straight
    through to `generate_zones()`'s own kwargs.

75. **OV Voronoi zones are now visualized on `CodeplugChannelsMapPanel`'s own map, with
    their own deselectable "OV-Zonen" section, and the "Kanäle anzeigen"/"Kanalnamen anzeigen"
    filters became multiselect (`FILTER_GEO_ZONE`/`FILTER_ROAMING_ZONE`/`FILTER_OV`/
    `FILTER_CODEPLUG`/`FILTER_ALL`, any combination) instead of single-choice dropdowns.**
    Explicitly requested, in three parts. (1) Since an OV Voronoi zone has no configured shape
    of its own to draw (unlike a geo-zone's points/radius) - same situation a roaming zone is
    already in - `codeplug.Codeplug` gained `ov_voronoi_zone_points` (populated in
    `generate_zones()` right alongside `roaming_zone_points`, from each `_build_ov_voronoi_zones()`
    zone's own member repeaters' coordinates) and `config_gui._ov_voronoi_zones_to_map_payload()`
    (new, mirrors `_roaming_zones_to_map_payload()` almost exactly: same
    circle-around-each-point/convex-hull rendering, `mode: "area"`, the same
    `_ROAMING_ZONE_MAP_BUFFER_KM` buffer radius), appended into `CodeplugChannelsWorker`'s own
    flat `zones` list right after the roaming-zone payloads, so the existing per-zone
    multi-select and channel-filter machinery pick it up with no further plumbing. Tagged
    `"is_ov_voronoi"` rather than reusing `"is_roaming"`, deliberately: `_build_map_html()`'s
    JS still skips per-point markers for it (same as roaming - nothing configured to mark), but
    keeps each OV zone in its own distinct palette color rather than roaming's one fixed
    orange, since there can be dozens of these tessellating the whole map at once, unlike the
    usual handful of roaming zones. (2) `zone_select_list` (the per-zone checkbox list left of
    the map, already handling GEO-Zonen/Roaming-Zonen as separate deselectable groups) now
    lists OV Voronoi zones under a third "OV-Zonen" heading - the exact same mechanism, just
    one more group in `_refresh_zone_select_list()`'s own tuple, and GEO-Zonen's own filter
    predicate extended to also exclude `is_ov_voronoi` zones (so one doesn't show up twice).
    (3) The channel/label filters (`channel_filter_combo`/`show_labels_combo`, single-choice
    `QComboBox`es before this) became `MultiSelectFilterButton` (new, reusable `QToolButton` +
    popup `QMenu` holding one `QWidgetAction`-wrapped checkable `QListWidget` - the standard Qt
    trick for a multiselect "dropdown", since plain `QAction`s in a `QMenu` close it on every
    click) - `_channels_for_tiers()` replaces `_channels_for_tier()`, taking a `set[str]` of
    checked tiers and unioning whichever of GEO_ZONE/ROAMING_ZONE/OV/CODEPLUG match (ALL still
    short-circuits to everything, including the gray background-repeater dots
    `_render_map()` draws only for it - a plain union of the other four could never produce
    that on its own, since none of them ever include a non-codeplug repeater). This also let
    `CHANNEL_FILTER_GEO_AND_ROAMING_ZONES`/`CHANNEL_FILTER_NONE` (the old dropdown's own
    combined/empty options) disappear entirely - checking both Geo-Zone and Roaming-Zone
    together, or checking nothing at all, are now just directly expressible states rather than
    needing their own dedicated dropdown entries. `_update_roaming_filter_availability()`
    (added/removed dropdown ITEMS depending on whether a roaming shape existed) became
    `_update_filter_availability()` (greys out - and force-unchecks - the ROAMING_ZONE/OV
    checkboxes instead, extended to gate OV the same way roaming already was) - the multiselect's
    own shape now stays stable regardless of what's currently available, matching this control's
    own new nature (a fixed small set of checkboxes, not a dynamically-shaped list). `seed()`/
    `_open_in_window()`'s own `channel_filter`/`label_filter` parameters changed from a single
    string to a `set[str]` accordingly. Verified: a synthetic 4-channel/2-zone-kind scenario
    confirming `_refresh_zone_select_list()` produces a genuine third "OV-Zonen" section,
    `_channels_for_tiers()`'s union logic across every tier combination (Geo-Zone alone,
    OV alone, both together, all three with Roaming-Zone, Codeplug), `_update_filter_availability()`
    correctly disabling OV when no OV-Voronoi zone exists in the current build, a full
    `_render_map()` call with OV selected not crashing, the generated map HTML actually
    carrying `"isOvVoronoi": true`/`"isRoaming": false` for an OV zone payload, a `seed()`
    round trip with set-based filters, and a full `MainWindow` construction (exercising the
    whole rewritten panel inside the real app, not just in isolation).

76. **Removed the whole scan-list overlap-avoidance system - every geo-zone AND every OV
    zone (both kinds) now becomes an AnyTone scan list unconditionally, and a channel can be a
    genuine member of several ScanList.CSV rows at once.** Explicitly requested: "ein Kanal
    darf in mehreren Scanlisten sein." `_determine_geo_zone_scan_lists()`'s old
    set-containment computation (disjoint-becomes-its-own-list / properly-contains-becomes-
    the-list-for-that-nested-group / exact-tie-picked-at-random - the whole reason AnyTone
    scan lists "must not overlap" existed as a constraint here at all) is gone, replaced by a
    five-line function: every piece becomes a scan list except one already too big for
    `max_scan_list_channels` on its own. The `channel_sets` parameter (each piece's own
    frozenset of channel ids, only ever needed for the removed overlap comparisons) is gone
    from its signature too - just `count`/`size_ok` now. `random` became an unused import in
    `codeplug.py` as a result and was removed. `_build_ov_zone()` (the combined
    `-OV-FREQUENZEN` round-table zone) and `_build_ov_voronoi_zones()` (#74's own per-
    Ortsverband zones) both gained the identical treatment via a new shared `_fits_scan_list()`
    helper - this REVERSES `_build_ov_zone()`'s own prior "Never itself a scan list - the OV
    zone's own scan-list option was removed" behavior (see its now-updated docstring), since
    that removal's whole rationale (an OV channel could only safely join a scan list
    indirectly, via a geo-zone it happened to also fall within, precisely BECAUSE two
    independent scan lists covering the same channel used to be disallowed) no longer applies
    now that overlap is fine.

    Since a channel's own `Channel.CSV` row still has exactly one "Scan List" field (a single
    value, not a list) even though it can now belong to several ScanList.CSV rows, something
    has to pick one - explicitly specified: "die am wenigsten Kanäle enthält" (whichever has
    the fewest channels). New `anytone._resolve_channel_scan_lists()` does this as a post-pass
    over the already-built Channel.CSV row dicts (mutated in place), run in
    `Anytone.build_codeplug()` right after `build_scan_list_rows()` sets
    `codeplug.built_scan_lists` (the real, final, post-country-split shape - not the pre-split
    `codeplug.zones`, since country-splitting can change which channels actually end up
    together) but before `Channel.CSV` is serialized - this field was previously NEVER
    populated at all (always left at its "None" template default, confirmed via
    `ANALOG_ROW_TEMPLATE`/`DIGITAL_ROW_TEMPLATE`), since under the old non-overlapping design a
    channel only ever had at most one real candidate scan list to begin with, so nothing ever
    needed to choose between several. Picks the smallest by iterating every scan list once and
    keeping, per channel name, whichever candidate has the fewest total members so far (a
    strict `<` comparison, so a tie deterministically keeps whichever scan list was seen first
    in `built_scan_lists`' own fixed order - never `random.choice()`, unlike the just-removed
    tie-break this replaces). A channel in no scan list at all keeps the "None" default.

    Verified: `_determine_geo_zone_scan_lists()`/`_fits_scan_list()` in isolation (overlapping
    pieces all now True; a size-ineligible one still excluded; OpenGD77 - no
    `max_scan_list_channels` at all - always False, unchanged); `_resolve_channel_scan_lists()`
    in isolation (a channel in a 3-member and a 1-member candidate correctly gets the
    1-member one; a channel in only one candidate keeps it; a channel in none stays "None");
    and a full `generate_zones()` -> `Anytone.build_codeplug()` pipeline with a real,
    deliberately-overlapping geo-zone + OV Voronoi zone (both covering the same repeater) -
    confirming both actually appear as separate `ScanList.CSV` rows (real overlap, nothing
    deduped away) and the shared channel's own `Channel.CSV` "Scan List" field lands on
    whichever of the two has fewer members. Deliberately did NOT extend `config_gui.py`'s own
    map-preview "thicker outline for a scan-list zone" styling to OV zones - that's a purely
    cosmetic detail already scoped to `geo_zone_scan_lists` (geo-zones only), and extending it
    wasn't part of what was asked.

77. **Only FM channels become AnyTone `ScanList.CSV` members; OV-Voronoi zones now draw
    their real geometric Voronoi cell on the map instead of a hull around member repeaters; and
    the whole OV-frequency data source moved from `ovfrequenzen.yaml` (~70 rows, 2m/70cm/23cm
    columns) to `DARC-DOK.yaml` (982 Ortsverbände, nested per-entry frequency lists).** Three
    explicitly requested changes landed together since all three touch the same OV-zone code
    path.

    *FM-only scan-list membership*: "nimm nur FM frequenzen in die scanlist auf" -
    `anytone.build_scan_list_rows()` now filters each zone's channels to `mode == "FM"` before
    building the `GeneratedZone` it hands to `_split_scan_list_zone_by_country()`, rather than
    filtering `codeplug.zones`/`extra_scan_lists` themselves. This matters because an OV Voronoi
    zone's real-repeater membership (`_build_ov_voronoi_zones()`) is never mode-filtered - a
    zone can hold both FM and DMR repeaters nearest that Ortsverband - and that membership must
    stay intact for `DMRZone.CSV`; only the *temporary* zone built purely to decide scan-list
    membership gets FM-filtered. A DMR channel a scan-list zone also covers is simply absent
    from that zone's own scan list; if it has no other FM-covering candidate its own
    `Channel.CSV` "Scan List" field correctly stays "None" (`_resolve_channel_scan_lists()`, #76,
    only ever sees it as a candidate for lists it's actually a member of). A zone left with zero
    FM members this way produces no `ScanList.CSV` row for itself either - not a special case,
    just naturally empty.

    *Real Voronoi-cell map rendering*: "die ov zone soll nicht als umrandung aller kanäle in der
    zone auf der karte dargestellt werden, sondern als voronoi-zone des OVs" - the map used to
    draw a convex hull around wherever a zone's member repeaters happened to be (same treatment
    as a roaming zone, since neither has a "configured shape" of its own); this is not the same
    thing as the Ortsverband's actual Voronoi cell, and visibly diverges from it whenever an
    OV's members cluster off to one side of its true cell. Fixed by actually computing the
    tessellation: new `codeplug._bounded_voronoi_cells()` runs `scipy.spatial.Voronoi` over
    every `OvSite`'s geocoded location (projected into the same local-xy plane
    `_haversine_km()`'s siblings already use, for consistency with every other geometric
    computation in the module rather than a raw lon/lat Euclidean diagram that would visibly
    distort at Germany's latitude), and a new pure-Python `_clip_polygon()` (Sutherland-Hodgman)
    clips each site's region down to a padded bounding box - the standard "bounded Voronoi
    diagram" technique, since scipy's raw output gives unbounded regions for every site on the
    outer hull of the input, which is most of them once padding is applied. Prototyped standalone
    against synthetic points first (confirmed each site's own cell contains its own point, and
    the sum of all cell areas exactly equals the bounding-box area - a strong correctness signal
    for a proper, gap-free, non-overlapping tessellation) before committing to the new `scipy`
    dependency (bundled the same `--collect-all` way as numpy/cryptography/imagecodecs already
    were, see `build_portable.py`). Crucially, the diagram is computed once over ALL 982
    `OvSite`s, not just the ones that end up with member channels - a real tessellation's cell
    boundaries depend on every neighboring site, so computing it over a filtered subset would
    give geometrically wrong cells. The result (`Codeplug.ov_voronoi_zone_cells`, name -> real
    cell polygon) is a NEW field kept separate from the pre-existing
    `Codeplug.ov_voronoi_zone_points` (name -> member repeater coordinates) rather than
    replacing it - `_zone_coords_for()`'s coordinate-based channel matching for the map's own
    "OV" filter tier (`_channels_for_tiers()`) still needs the member-point list, only the
    *drawn shape* needed to change. First attempt at this rewrite dropped `points` entirely
    (reasoning: no longer needed for hull computation) and broke that "OV" filter tier silently - caught by re-reading the new code before testing, fixed by keeping both dicts and passing
    both into `_ov_voronoi_zones_to_map_payload()`, which puts the real polygon on the payload as
    `"cell_polygon"` (used directly by `_build_map_html()`'s hull loop when present, bypassing
    hull computation from `points`/`radius_km` entirely) while leaving `"points"` for matching
    only, never drawn.

    *DARC-DOK.yaml migration*: "nutze an allen stellen, wo bisher die datei ovfrequenzen.yaml
    genutzt wurde, stattdessen die datei DARC-DOK.yaml" - the old file's flat
    `2m_Frequenz`/`70cm_Frequenz`/`23cm_Frequenz` string columns (band inferred from the
    frequency value's range) covered only ~70 Ortsverbände; the new file has a nested
    `frequenzen: [{band, typ, frequenz_mhz}, ...]` list per entry, explicit `band`/`typ` fields
    (no more inference), and covers all 982 - but only ~96 of those have any documented
    `typ: trefffrequenz` entry at all. Real Voronoi tessellation needs every site regardless of
    whether it has a channel (see above), so `ov_frequenzen.py` now loads two separate lists
    instead of one: `OvSite` (dok, ortsverband - every `status: aktiv` entry, used purely as a
    tessellation site) and `OvChannelSpec` (dok, ortsverband, band, frequency - only entries with
    a known-band `trefffrequenz`, used to actually generate `-OV-FREQUENZEN` channels) - unchanged
    in shape from before. `cpgen._load_ov_channels()` was renamed to `_load_ov_data()` and now
    geocodes and returns both lists; `codeplug.generate_zones()` gained a new `ov_sites`
    parameter alongside the pre-existing `ov_channels`, threaded through to
    `_build_ov_voronoi_zones()` (which now takes `ov_sites` instead of `ov_channels` - it never
    needed the frequency data, only the site locations). `config_gui.py`'s
    `CodeplugChannelsWorker` and its two DARC-DOK.yaml-mentioning tooltips were updated to match.
    `build_portable.py`'s `--add-data` bundling entry and module docstring now reference
    `DARC-DOK.yaml`; `ovfrequenzen.yaml` was removed from git tracking (`git rm`) since nothing
    still depends on it functionally. Verified: `ov_frequenzen.load()` against the real file
    returns 982 sites / 180 channel specs with every spec's DOK present among the sites, and a
    small-scale real-geocoding test (3 Ortsverbände) via the actual `geoapi_world.GeoApiWorld`
    client resolved real coordinates end-to-end through `cpgen._load_ov_data()`.

    All three verified together: a mixed FM+DMR repeater pair assigned to the same OV Voronoi
    zone produces a `DMRZone.CSV` row with both channels, a `ScanList.CSV` row with only the FM
    one, and the DMR channel's own `Channel.CSV` "Scan List" field stays "None"; the generated
    map HTML's `"hulls"` for that zone matches the `cell_polygon` vertices computed in Python
    exactly, not a hull re-derived from member points.

78. **Replaced the two blanket "generate one combined OV zone"/"generate a Voronoi zone for
    every OV" booleans with per-item selection - a checkbox per Ortsverband, a checkbox per
    DARC-Distrikt, and bulk on/off buttons for both scopes - and added the Distrikt tessellation
    as a genuinely new, coarser zone kind.** Explicitly requested: "erzeuge eine checkbox für
    jeden OV ... erzeuge zusätzlich eine checkbox für jeden distrikt ... erzeuge ausserdem
    buttons, die die ov-zonen insgesamt oder distriktweise komplett aktivieren und
    deaktivieren. entferne den vorhandenen knopf zone für jeden ov erzeugen und den knopf zone
    mit allen OV-Frequenzen erzeugen."

    *Data model*: `ov_frequenzen.OvSite` gained a `distrikt: str` field (`load()` now reads the
    file's own "Distrikt" key) plus a small `all_distrikte()` helper (24 distinct values in the
    real `DARC-DOK.yaml`) - needed because per-Distrikt selection requires grouping sites by
    Distrikt, which nothing previously tracked at all.

    *Zone generation*: `codeplug.generate_zones()`'s `ov_zone: bool`/`ov_voronoi_zones: bool`
    parameters became `ov_zones: list[str]` (selected DOK codes) / `ov_distrikt_zones: list[str]`
    (selected Distrikt names). `_build_ov_zone()` (the old combined "-OV-FREQUENZEN" zone) is
    gone entirely - every OV round-table channel it used to guarantee a home for now instead
    gets folded directly into its own OV's per-OV zone (by DOK) and/or its own Distrikt's zone
    (by administrative Distrikt membership), each only if that specific zone is actually
    selected/generated. `_build_ov_voronoi_zones()` was rewritten to take a `selected_doks: set[str]`
    gate instead of a blanket bool - critically, the nearest-Ortsverband assignment for every
    real repeater is still computed over ALL 982 `OvSite`s regardless of selection (a new shared
    `_assign_nearest_site()` helper), since real-world Voronoi geometry must not depend on which
    boxes happen to be checked - checking/unchecking one OV must never shift a neighboring,
    still-selected OV's own territory. A new `_build_ov_distrikt_zones()` builds the same kind
    of zone one level up: one Voronoi tessellation over 24 Distrikt centroids instead of 982 OV
    locations, each centroid being the plain mean lat/lon of that Distrikt's own geocoded OVs -
    "der Mittelpunkt eines Distrikts soll der Mittelpunkt aller OVs sein", explicitly specified.
    Both builders' "chunk into several zones if oversized, else one zone, and remember its
    Voronoi cell for the map" logic was identical, so it was factored into a new shared
    `_zones_from_groups()` helper rather than duplicated a second time - genuine, newly-
    introduced duplication from adding a second Voronoi-zone builder, not a speculative
    refactor. A repeater (or an OV's own round-table channel) can now belong to its country/
    prefix zone, a geo-zone, its nearest Ortsverband's own zone, AND its nearest Distrikt's own
    zone all at once - same unrestricted multi-zone-membership pattern already used everywhere
    else in this module.

    The existing "an OV channel in zero zones gets dropped" rule (`orphaned_ids` in
    `generate_zones()`) needed no code change at all to satisfy "genau die OV-Kanäle, die in
    einer generierten OV- oder Distrikt-Zone oder in einer GEO-Zone liegen, sollen hinterher in
    der Channelliste stehen" - it already drops any OV channel absent from every zone that
    actually got emitted, and folding a selected OV's/Distrikt's own round-table channels
    directly into that zone's own `channels` list (described above) is what makes this rule
    produce exactly the requested outcome without any special-casing.

    *Config schema*: `zones: {ov_zone: bool, ov_voronoi_zones: bool}` became
    `zones: {ov_zones: [DOK, ...], ov_distrikt_zones: [Distrikt, ...]}` - plain lists, following
    the exact same "list replaces wholesale on a per-codeplug override merge" convention
    `geo_zones`/`hotspot_zones`/`countries` already use (`config._deep_merge()`), rather than
    inventing a new per-item-boolean-map shape. No `config.py` dataclass change was needed -
    `zone_settings`/`zone_filters` was already an untyped dict forwarded via `**kwargs`; only
    its own docstring example and `cpgen-config.yaml.example`'s doc-comment block needed
    updating. The stale `"ov_zone": True` line in `config_gui.py`'s brand-new-config template
    was simply removed - a fresh config now starts with no OV/Distrikt zones selected, since
    there's no sensible default selection to guess for a user who hasn't chosen any OVs yet.

    *GUI*: new `config_gui.OvZonesEditor(QWidget)` replaces the two removed checkboxes -
    populated from `ov_frequenzen.load()` directly (a local file read; no geocoding needed just
    to list DOK/Ortsverband/Distrikt names), cached process-wide via a `functools.lru_cache`-
    wrapped `_cached_ov_sites()` since the global "Zonen" tab and every per-codeplug override
    tab each construct their own `ZonesEditor`/`OvZonesEditor` instance, and re-parsing the same
    ~7500-line YAML file per instance would be wasteful. A `QListWidget` (reusing the map
    panel's own `zone_select_list` header-row-grouping pattern from #74) holds one checkable
    row per Ortsverband (982 total) under a per-Distrikt header row (24 of them) that is ITSELF
    checkable - representing that Distrikt's own zone selection, distinct from the bulk buttons
    above it ("Alle OV-Zonen an/aus" for all 982 at once, a Distrikt combo + "Distrikt an/aus"
    for just that Distrikt's own OVs) which only ever act on the per-OV child rows, never the
    per-Distrikt header checkboxes themselves. A filter `QLineEdit` (substring match on DOK/
    Ortsverband/Distrikt) was added on top - not part of the literal request, but necessary for
    982 checkboxes to be usable at all, the same way a search box is necessary for any list at
    that scale.

    *Map preview*: `_ov_voronoi_zones_to_map_payload()` gained `flag`/`color_prefix`/`note`
    keyword parameters (defaulting to the OV kind's own values) instead of getting a duplicate
    twin function for the Distrikt kind - called twice now, once per kind, from
    `CodeplugChannelsWorker.run()`. New `Codeplug.ov_distrikt_zone_points`/
    `ov_distrikt_zone_cells` fields mirror the existing `ov_voronoi_zone_points`/`_cells` ones.
    Both kinds fold into the SAME `FILTER_OV` channel-filter tier (`_ov_voronoi_zone_coords()`
    now unions both flags' own coordinates) rather than giving Distrikt zones a whole separate
    filter checkbox - deliberately keeps the map's channel-filter UI unchanged. `zone_select_list`
    gained a new "Distrikt-Zonen" heading alongside "GEO-Zonen"/"Roaming-Zonen"/"OV-Zonen"; the
    map-HTML JS's `isHullOnly`/hull-styling logic was extended to also treat `isOvDistrikt` the
    same way `isOvVoronoi` already was (real polygon, own palette color, no per-point marker).

    Verified: `ov_frequenzen.load()`/`all_distrikte()` against the real file (982 sites, 24
    distinct Distrikte, every site's own Distrikt non-empty); `generate_zones()` with a small
    synthetic repeater set confirming (a) nothing selected drops both the real repeater and the
    OV round-table channel entirely, (b) selecting one OV's own DOK produces exactly that OV's
    zone with its round-table channel folded in, (c) selecting a Distrikt produces one Distrikt
    zone covering every OV administratively in it plus their nearest real repeaters, and (d) a
    repeater ends up in both its own OV zone AND its own Distrikt zone simultaneously when both
    are selected, each independently eligible as its own AnyTone scan list; and, in an offscreen
    Qt session, `OvZonesEditor`'s widget construction (982 OV items, 24 Distrikt headers),
    `selected_doks()`/`selected_distrikte()`/`set_selected()` round-tripping correctly, both
    bulk-toggle buttons, and `ZonesEditor.values()`/`set_values()` round-tripping the new
    `ov_zones`/`ov_distrikt_zones` list keys with the two old boolean keys gone entirely.

79. **Removed the "📄 Codeplugs anzeigen" button from the codeplug-generation window - the
    live log view there now switches itself over to the same content automatically, in place,
    the instant generation finishes.** Explicitly requested: "entferne den button codeplugs
    anzeigen im fenster zum codeplugs erzeugen. stattdessen, schalte die Log-Anzeige nach
    abschluss der erzeugung automatisch sofort um auf die Ansicht des fenster codeplugs
    anzeigen." Implemented by first splitting `CodeplugViewerDialog`'s own content-building body
    (the `CodeplugStatusBar` + per-codeplug `QTabWidget`s, previously built directly into the
    `QDialog` itself) out into a new, standalone `CodeplugViewerWidget(QWidget)` -
    `CodeplugViewerDialog` now just wraps one, adding only window chrome and its own bottom
    button row (see #80). `GenerationDialog` then replaces its single always-visible
    `self.text_edit` with a `QStackedWidget` holding it at index 0; once `_on_finished()` has a
    non-empty (post-orphan-pruning) codeplug directory list, it builds a `CodeplugViewerWidget`
    for that same run's `output_dir`, adds it to the stack, and immediately calls
    `setCurrentWidget()` on it - no button, no separate window, and `MainWindow`'s own
    "Codeplugs anzeigen" (Tools menu/toolbar) is untouched, still opening a standalone
    `CodeplugViewerDialog` for a look at output from ANY prior run, not just the one just shown
    inline here. `GenerationDialog`'s own bottom-row "📂 Codeplug-Ordner öffnen"/"Schließen"/"OK"
    controls (opening/closing the WHOLE run's `output_dir`, independent of whichever codeplug
    tab the embedded viewer happens to have active) are unchanged.

80. **Added a "📂 Codeplug-Ordner öffnen" + "Schließen" button row to the bottom of the
    "Codeplugs anzeigen" window, which previously had no bottom bar at all.** Explicitly
    requested: "ergänze im codeplugs anzeigen fenser unten den knopf codeplug ordner öffnen und
    schließen." `CodeplugViewerWidget` (see #79) gained a `codeplug_dirs`/`current_codeplug_dir()`
    so `CodeplugViewerDialog` can resolve which specific codeplug's own output folder to open -
    whichever top-level tab is currently active, not the shared base `output_dir` every other
    "Ordner öffnen" button in this codebase opens (`GenerationDialog`/`MainWindow`'s own), since
    this window can show several codeplugs from different runs at once and opening the "right"
    one specifically is more useful here. Reuses the `os.startfile()`-on-Windows-else-message-box
    pattern from `MainWindow._open_codeplug_folder()`, rather than `GenerationDialog`'s own
    hide-the-button-outside-Windows pattern - this dialog isn't itself platform-gated anywhere
    else, so always showing the button and informing on non-Windows fits its own existing style
    better. "Schließen" is a plain `self.reject()`.

81. **Added a "📂 Codeplug-Ordner öffnen" toolbar button next to the Main window's existing
    "📄 Codeplugs anzeigen" one.** Explicitly requested: "ergänze im Hauptfenster neben Codeplugs
    anzeigen den knopf codeplug ordner öffnen." The Tools MENU already had this action right
    next to "Codeplugs anzeigen" (from an earlier feature); only `MainWindow._build_toolbar()`
    was missing the equivalent toolbar button. `_open_codeplug_folder()` already existed and
    needed no changes - just one more `toolbar.addAction(...)` line wiring it up, mirroring the
    existing menu action exactly.

82. **`DARC-DOK.yaml` gained its own `locator` field (a Maidenhead grid locator, e.g.
    "JN47oq") per Ortsverband - OV coordinates now come from that field directly, converted by
    a new `ov_frequenzen.maidenhead_to_latlon()`, instead of geocoding each Ortsverband's city
    through geoapi.world.** Explicitly requested: "Es wurden Geo-Koordinaten ergänzt. Passe die
    Verarbeitung an. Nutze die gegebenen Koordinaten. Wenn keine Koordinaten in der Datei sind,
    dann lass die Zone weg."

    `maidenhead_to_latlon()` implements the standard Maidenhead grid: a 2-letter field
    (20°lon x 10°lat, A-R), 2-digit square (2°lon x 1°lat within the field), and - for a
    6-character locator - a 2-letter subsquare (5'lon x 2.5'lat, A-X, 24 divisions per
    square); returns the CENTER of whichever cell the locator identifies (a locator names an
    area, not a point), since that is the conventional representative point for a grid square.
    A 4-character locator (field+square only) is also accepted, giving the square's own center
    instead - a reasonable, essentially free fallback for a shorter locator, even though the
    real file only ever uses 6. Verified against the real file: "JN47oq" (A01, Konstanz) ->
    (47.6875, 9.2083), matching Konstanz's real-world location to well within the ~5km a 6-
    character locator's own subsquare resolution implies; all 982 entries in the shipped file
    have a well-formed 6-character locator, and every resolved coordinate falls inside
    Germany's rough bounding box.

    `ov_frequenzen.load()` now calls `maidenhead_to_latlon()` directly while parsing each entry
    and sets the resulting `OvSite`/`OvChannelSpec`'s own `latitude`/`longitude` immediately -
    no more two-phase "parse now, geocode later" split. An entry with no `locator` at all, or
    one `maidenhead_to_latlon()` can't parse (wrong length, an out-of-range field/subsquare
    letter, a non-digit square character), is still added to `sites`/`specs` (same "still a
    real, existing Ortsverband" reasoning `load()` already applied to a missing round-table
    frequency) just with `latitude`/`longitude` left at `None` - deliberately NOT filtered out
    of the returned lists here, since every downstream consumer (`_build_ov_voronoi_zones()`'s/
    `_build_ov_distrikt_zones()`'s own `sites`/centroid dicts, both already built only from
    entries with a resolved coordinate) already excludes a `None`-coordinate site from ever
    becoming - or contributing to - a zone. This is exactly "wenn keine Koordinaten in der
    Datei sind, dann lässt man die Zone weg", achieved for free by an existing filter rather
    than a new one.

    `cpgen.py`'s `_load_ov_data()` lost its entire geocoding body (the per-city
    `geoapi_world_client.geocode()` loop, its own local geocode cache dict, and the
    `geoapi_world_client`/`label` parameters that existed only for it) - it's now a two-line
    existence-check wrapper around `ov_frequenzen.load()`. Both call sites
    (`cpgen.main()`/`config_gui.CodeplugChannelsWorker.run()`) were updated to call it with no
    arguments; `geoapi_world_client` itself is untouched at both sites, since it's still needed
    there for `geo_zones` place-name resolution, just no longer for OV data. `ov_frequenzen.
    resolve_city_name()` (still used by `channel_label()`'s own Kfz-Kennzeichen lookup, an
    unrelated naming concern) had its docstring's now-false "used for geocoding" claim removed.

    Verified: `maidenhead_to_latlon()` against known-good and deliberately malformed inputs
    (too short/long, a field letter past "R", a subsquare letter past "X" - all `None`); a full
    `ov_frequenzen.load()` pass over the real file (982/982 sites resolved, 0 missing
    coordinates, every coordinate within Germany's bounding box); `cpgen._load_ov_data()`'s new
    no-argument signature; and a full `codeplug.generate_zones()` run using real
    `_load_ov_data()` output end-to-end (an OV zone and a Distrikt zone both built correctly
    from real Maidenhead-derived coordinates, with no network access anywhere in the path).

83. **Replaced the ~980-checkbox per-Ortsverband OV-zone picker (#78's own filter box, bulk
    buttons, and per-OV `QListWidget` rows) with exactly two checkboxes per DARC-Distrikt (24 of
    them) - no more per-OV granularity in the GUI at all.** Explicitly requested: "Pro distrikt
    eine checkbox: erzeugen ja/nein. dazu eine checkbox pro distrikt, die aktiviert wird wenn
    die erste checkbox aktiviert ist. wenn die zweite checkbox aktiv ist, dann werden
    zusätzlich zum gesamtdistrikt auch zonen für alle OVs im distrikt angelegt. entferne alle
    anderen knöpfe zur ov zonenauswahl." Landed less than a session after #78 introduced the
    per-OV picker - 982 individual checkboxes turned out to be more control than actually
    wanted; picking whole Distrikte at a time is the coarser, simpler interaction requested
    instead.

    `config_gui.OvZonesEditor` was rewritten (not merely trimmed) around a plain `QGridLayout`,
    one row per Distrikt: a "Zone erzeugen" `QCheckBox` (drives `ov_distrikt_zones`, unchanged)
    and a "+ auch alle OVs im Distrikt" `QCheckBox` wired via `toggled` so it's disabled AND
    force-unchecked whenever its own row's "Zone erzeugen" box is off - the second box only
    ever makes sense as an addition to the Distrikt zone ("zusätzlich zum Gesamtdistrikt"), so
    letting it hold a checked-but-meaningless state while its own prerequisite is off would be
    actively misleading. When the second box IS checked, `selected_doks()` expands it to every
    DOK `_cached_ov_sites()` reports for that Distrikt - functionally identical to what
    individually checking every one of that Distrikt's own OV boxes in the now-removed picker
    would have produced, so **no backend change was needed at all**: `codeplug.py`'s
    `ov_zones`/`ov_distrikt_zones` parameters, `_build_ov_voronoi_zones()`/
    `_build_ov_distrikt_zones()`, and the config schema are all completely unchanged from #78 -
    this was a pure `config_gui.py` GUI rewrite, since "select all OVs in a Distrikt" was always
    just a particular, valid `ov_zones` value as far as the backend is concerned.

    The filter `QLineEdit`, the "Alle OV-Zonen an/aus" bulk buttons, and the per-Distrikt bulk
    combo+buttons from #78 are all gone along with the per-OV list itself - none of them have
    any remaining purpose once there's no long per-OV list left to filter/bulk-toggle. A config
    saved by the OLD picker with a genuinely partial per-Distrikt OV selection (e.g. 3 of a
    Distrikt's 12 OVs individually checked - possible under the old UI, impossible to produce
    under this one) still loads without error, but `set_selected()` can only show that
    Distrikt's own "+ auch alle OVs" box as unchecked (a partial selection has no honest
    two-checkbox representation any more) - saving again from this editor would then silently
    drop that partial selection down to nothing for that Distrikt, a one-time, one-directional
    information loss accepted as the cost of the simpler model requested; documented in
    `OvZonesEditor.set_selected()`'s own docstring/logic rather than silently.

    Verified (offscreen Qt): 24 Distrikt rows built; "+ auch alle OVs" starts disabled and
    becomes enabled only once "Zone erzeugen" is checked; checking it selects exactly that
    Distrikt's own DOKs (49 for Baden); unchecking "Zone erzeugen" force-unchecks and re-disables
    "+ auch alle OVs" and clears its own contribution to `selected_doks()`; and a full
    `ZonesEditor.values()`/`set_values()` round trip through the real `ov_zones`/
    `ov_distrikt_zones` config keys reproduces the exact same selection state.

84. **A Distrikt zone is no longer its own, separate, coarser Voronoi tessellation (a
    Distrikt centroid as its own tessellation site) - it is now the UNION of its member
    Ortsverbände's own already-computed per-OV Voronoi groups/cells.** Explicitly requested:
    "nimm als distrikt-zone nicht die voronoi-zone auf distrikt-ebene, sondern die
    vereinigungsmenge aller ov-zonen." Landed the same session as #83's own coarser, per-
    Distrikt-only GUI - once the GUI no longer let the user pick individual OVs at all, a
    Distrikt zone built from an INDEPENDENT centroid-based tessellation (#78's original design)
    could disagree with what the union of its own OVs' territories would have been, which no
    longer matched user expectations once "generate this Distrikt's zone" and "generate all its
    OVs' zones" became the two checkboxes actually offered.

    `codeplug.py`'s `_build_ov_voronoi_zones()`/`_build_ov_distrikt_zones()` both used to run
    their OWN independent `_assign_nearest_site()` call (one against every geocoded `OvSite`,
    the other against every Distrikt's own centroid) and their OWN independent
    `_bounded_voronoi_cells()` call. Replaced with a new shared `_ov_group_data()` that computes
    the per-Ortsverband nearest-neighbor grouping and per-Ortsverband Voronoi cell polygons
    ONCE - `_build_ov_voronoi_zones()` now just filters/chunks that shared data by
    `selected_doks` (unchanged in effect from before); `_build_ov_distrikt_zones()` instead
    aggregates it by Distrikt: for every Ortsverband administratively in a selected Distrikt
    (`dok_to_distrikt`, from `_ov_group_data()`, built from ALL `ov_sites` regardless of
    selection - a Distrikt zone always covers its FULL membership, not just the OVs that also
    happen to have their own zone individually selected), its own `groups[dok]` (real repeaters
    nearest it, PLUS its own round-table channel, already folded in by `_ov_group_data()`) is
    unioned into the Distrikt's own channel list, and its own `cell_by_dok[dok]` polygon is
    appended to the Distrikt's own cell list. Since each real channel is assigned to exactly
    one nearest Ortsverband and no Ortsverband belongs to two Distrikte, this union has no
    duplicates by construction - no dedup step needed. The Distrikt-centroid computation (mean
    lat/lon of a Distrikt's own Ortsverbände, from #78) is gone entirely - `_bounded_voronoi_cells()`
    is now called exactly once per `generate_zones()` run (over the 982 Ortsverbände), not
    twice.

    This changes what "cells" data looks like everywhere it flows: `_zones_from_groups()`'s own
    `cell_by_key` (and its returned `cells` dict) is now always {key -> LIST of polygons}, not
    {key -> a single polygon}, since a Distrikt zone's own map shape is a genuine multi-polygon
    (one polygon per contributing Ortsverband - a real "union" for the map, achieved by simply
    drawing every member OV's own cell under one shared zone color, rather than computing an
    actual merged/dissolved outline via a general polygon-union algorithm - not worth a new
    dependency like `shapely` for what's ultimately a cosmetic rendering choice: several
    adjacent Voronoi-cell-shaped patches read the same as one merged outline would). An OV
    zone's own single polygon is just wrapped in a one-element list for consistency, so
    `Codeplug.ov_voronoi_zone_cells`/`ov_distrikt_zone_cells` share one uniform
    `dict[str, list[list[tuple[float, float]]]]` shape. `config_gui._ov_voronoi_zones_to_map_payload()`
    needed no logic change (it already just passes `zone_cells.items()` values through as
    `"cell_polygon"`), only its own docstring; `_build_map_html()`'s own hull-computation loop
    changed from `hulls_latlon = [zone["cell_polygon"]]` to `hulls_latlon = zone["cell_polygon"]`
    directly, since that value is already the right shape (a list of polygons) now.

    Verified: a real `generate_zones()` run with `ov_distrikt_zones=["Baden"]` (49 real
    Ortsverbände) produces a `-DISTRIKT-BADEN` zone whose own `ov_distrikt_zone_cells` entry
    holds exactly 49 polygons (one per Baden Ortsverband) regardless of whether any specific
    Baden DOK is also in `ov_zones`; a repeater's own Distrikt-zone membership matches the
    per-OV nearest-neighbor partition exactly (channel counts changed from the old centroid-
    based assignment in a mixed real-data test, confirming the reassignment actually took
    effect, not just the map shape); and the map payload builder correctly passes a real
    multi-polygon `"cell_polygon"` list through unchanged.

85. **Added bulk-toggle buttons to `OvZonesEditor` (#83/#84): "Alle Distrikte an/aus" for
    every "Zone erzeugen" checkbox, and "Alle OVs aus" (deliberately with no "an" counterpart)
    for every "+ auch alle OVs im Distrikt" checkbox.** Explicitly requested, including the
    asymmetry itself: "hier kein knopf zum einschalten, weil das in jedem fall zu viele zonen
    erzeugen würde" - bulk-enabling "+ auch alle OVs im Distrikt" for all 24 Distrikte at once
    would always mean generating a zone for every one of the 982 Ortsverbände, never a
    plausible thing to want in one click, unlike bulk-DISABLING it (a quick "start over" action
    that's always sensible).

    Implemented as two plain iteration helpers (`_set_all_zone_checked(checked)`,
    `_turn_off_all_ov_zones()`) wired to three `QPushButton`s in a new row above the existing
    grid - no new state, since setting a "Zone erzeugen" checkbox's own state already fires
    its existing `toggled` handler (enables/disables and, when turning off, force-unchecks
    that row's own "+ auch alle OVs" box - see #83), so "Alle Distrikte an/aus" gets the
    correct enable/disable cascade on every row for free, with no bulk-specific logic of its
    own needed for that part.

    Verified (offscreen Qt): "Alle Distrikte an" checks all 24 "Zone erzeugen" boxes and
    enables (without checking) all 24 "+ auch alle OVs" boxes; "Alle OVs aus" clears every
    checked "+ auch alle OVs" box without touching any "Zone erzeugen" state; "Alle Distrikte
    aus" clears and disables every "+ auch alle OVs" box along with its own "Zone erzeugen"
    box; and no "Alle OVs an" button exists on the widget at all.

86. **A Distrikt zone's map shape only shows its OV-level decomposition (the multi-polygon
    union from #84) when that Distrikt's own OVs are ALSO all selected for their own zones -
    otherwise it draws no shape at all.** Explicitly requested: "auf der karte die zerlegung
    der distrikte in ovs nur anzeigen, wenn die ov-zonen für den distrikt auch erzeugt werden."
    Before this, `_build_ov_distrikt_zones()` always populated the full per-OV polygon
    breakdown regardless of whether those OVs' own zones were independently selected - showing
    the same fine facet detail whether or not it was actually relevant to anything else visible
    on the map.

    `_build_ov_distrikt_zones()` gained a `selected_doks` parameter (the same `ov_zones` set
    `_build_ov_voronoi_zones()` already uses) - for a given Distrikt, its own cell list is only
    populated if EVERY one of its own DOKs (not just some) is in `selected_doks`, matching
    `OvZonesEditor`'s own all-or-nothing "+ auch alle OVs im Distrikt" checkbox exactly (#83).
    The Distrikt zone's own real membership (channels, both real repeaters and OV round-table
    frequencies) is completely unaffected either way - only whether its `cells` entry ends up
    populated or empty. Since `_zones_from_groups()` already only writes a `cells[name]` entry
    when its own `cell` argument is truthy, an empty cell list there simply means the zone's own
    name never becomes a key in `Codeplug.ov_distrikt_zone_cells` at all once generation
    finishes.

    This exposed a genuine gap in `config_gui._ov_voronoi_zones_to_map_payload()`: it used to
    iterate `zone_cells.items()`, so a zone with no cell entry got skipped from the map payload
    ENTIRELY - not just its shape, but its whole selectable listing in `zone_select_list` and
    its member coordinates for the "OV" channel-filter tier. Fixed by iterating `zone_points`
    instead (every zone this kind ever actually generates, cells or not) and reading
    `zone_cells.get(name) or []` per zone - a Distrikt zone without decomposition now still
    gets a full payload entry (selectable, filterable) with `"cell_polygon": []`, which
    `_build_map_html()` already treats as "draw nothing" (falsy, so neither the hull branch nor
    the point/circle branch - real geo-zone markers - fires, since the zone is still tagged
    hull-only via `is_ov_distrikt`) without any further changes needed there.

    Verified: a real `generate_zones()` run with `ov_distrikt_zones=["Baden"]` and `ov_zones=[]`
    produces an EMPTY `ov_distrikt_zone_cells` for Baden while its zone still holds its full 17
    real channels; the same run with every one of Baden's 49 DOKs also in `ov_zones` produces
    exactly 49 cell polygons; a run with only some of Baden's DOKs in `ov_zones` (a partial
    selection - not producible by the current GUI, but a hand-edited config could try it) also
    correctly produces no decomposition, matching the "ALL, not some" semantic; and the map
    payload builder still returns a normal, selectable entry (with real "points") for a
    Distrikt zone that has no cell polygon at all.

87. **OV and Distrikt Voronoi cell shapes on the map are now clipped to Germany's actual
    national border, not just a padded rectangular bounding box.** Explicitly requested: "die
    ausdehnung der ovs und distrikte auf deutsches staatsgebiet beschränken." Before this, a
    border-region Ortsverband's own cell (e.g. Aachen, right at the Dutch/Belgian border) could
    visibly extend into a neighboring country or out to sea, since `_bounded_voronoi_cells()`'s
    own existing clip (`_clip_polygon()`, Sutherland-Hodgman, against a padded rectangle around
    every site) has no relationship at all to Germany's real, irregular outline.

    Sutherland-Hodgman fundamentally can't solve this itself - the algorithm only produces
    correct results when clipping against a CONVEX shape, and Germany's real border is not
    convex (bays, a jagged inland border with several neighbors, offshore islands). Getting
    this right for real needs a general polygon-intersection algorithm, which is exactly what
    `shapely` (wrapping the well-established GEOS library) provides - added as a new dependency
    for the same reason scipy was added for the Voronoi diagram itself: a real geometric need a
    hand-rolled algorithm genuinely can't correctly satisfy, not a hand-wave "might be useful"
    addition.

    New `germany_border.py` holds Germany's own national outline (mainland + every island large
    enough for Natural Earth's 1:10m "Admin 0 - Countries" dataset to resolve, 22 polygon parts,
    ~3000 points total) as a plain tuple-of-tuples constant - sourced from
    github.com/nvkelso/natural-earth-vector (the official Natural Earth Vector repository),
    whose own data is explicit public domain. A coarser, easier-to-find 1:50m version was tried
    first and rejected: it omits several small-but-real German islands (the East Frisian
    Islands among them) where an actual DARC Ortsverband exists, which would have clipped their
    own Voronoi cells down to nothing. A GADM-derived alternative (structurally very similar,
    and what a naive search turns up first) was also deliberately rejected despite looking
    otherwise suitable - GADM's own data license explicitly forbids redistribution/commercial
    use without prior permission, incompatible with bundling it into an open-source project at
    all; Natural Earth carries no such restriction.

    New `codeplug._clip_to_germany()` (via a `functools.lru_cache`-wrapped `_germany_multipolygon()`,
    built once) intersects a candidate cell polygon (already bounding-box-clipped, in the same
    lat/lon coordinate space as `germany_border.POLYGONS` - shapely does pure planar geometry,
    so consistent axis order is all that matters, not any particular geographic meaning of
    "x"/"y") against Germany's own outline, keeping only the largest resulting piece if a
    MultiPolygon comes back (a candidate polygon straddling a strait to a nearby island, say -
    a rare, purely cosmetic edge case). Degrades gracefully - falls back to the caller's own
    already-computed bounding-box-clipped shape, never a hard failure - if shapely isn't
    installed, or if the intersection comes out empty/degenerate: a real Ortsverband's own
    Voronoi cell always contains its own generating site, itself somewhere in Germany, so a
    genuinely empty intersection should never actually happen; the one real, low-stakes
    exception found during testing was a site whose own Maidenhead-locator-derived coordinate
    (±a few km at 6-character precision) landed just outside a tiny island's own outline even
    at 1:10m resolution - accepted as a reasonable precision limit rather than chasing an even
    higher-resolution dataset for a single-digit-km² landmass.

    `build_portable.py` gained `--collect-all shapely` (its own compiled GEOS library needs the
    same treatment as scipy/numpy/cryptography/imagecodecs already get) and `germany_border` in
    `HIDDEN_IMPORTS`, matching `ov_frequenzen`/`license_free`'s own existing entries there
    (same top-level-only-import situation). `requirements.txt` gained `shapely`.

    Verified: the real border polygon data is geometrically valid (`shapely`'s own
    `is_valid`) and correctly discriminates real test points (German cities True, Paris/Vienna/
    Zurich/Warsaw/Copenhagen/Amsterdam all False); a synthetic two-site test (Berlin, deep
    inside Germany, vs Aachen, right on the border) shows Aachen's own cell measurably shrinking
    westward once border-clipping is enabled (5.35°E unclipped vs 5.85°E clipped - stopping at
    Germany's real edge instead of extending into Belgium/the Netherlands) while Berlin's stays
    unaffected; and a full run over all 982 real Ortsverbände from `DARC-DOK.yaml` (0.7s, no
    `None` cells) leaves zero cell vertices meaningfully outside Germany's own border (checked
    with a small tolerance buffer against the same shapely geometry used for clipping itself).

88. **An OV/Distrikt Voronoi zone's map label is now anchored to that Ortsverband's/
    Distrikt's own real geocoded site location, never to an average of its real member
    repeaters.** Reported directly by the user: "der label des distrikts baden liegt in
    italien, der von bayern in rumänien. was ist da passiert?" - root-caused, not guessed at:
    `_assign_nearest_site()` (the plain nearest-Ortsverband/Distrikt assignment every real
    repeater channel goes through) has NO distance cutoff at all - "every Ortsverband claims
    territory regardless of distance" is deliberate (#78/#84's own design), but its side effect
    is that a repeater from a wholly different, distant country configured alongside Germany
    can genuinely end up "belonging" to a border-region German Ortsverband/Distrikt if nothing
    closer exists to claim it. `_build_map_html()`'s own label-position code (`label_point`,
    shared by every zone kind) averaged a zone's own hull outline if it had one, otherwise its
    real member points - for an OV/Distrikt zone with no decomposition shown (#86 - only drawn
    when that Distrikt's own OVs are ALSO all selected), there is no hull, so the fallback
    kicked in and averaged in that one wildly-distant foreign repeater's own real coordinate
    directly - reproduced conclusively with a minimal 2-site test: a single Rome repeater
    assigned (correctly, per the existing no-cutoff design) to a two-OV Bavarian test Distrikt
    with nothing closer to claim it put the OLD label computation's own average literally in
    Rome, Italy. The user's own live cache directory (RepeaterBook/BrandMeister JSON for Italy
    and Romania, left over from an earlier, broader "countries:" list) was consistent with this
    exact mechanism having actually fired for them, even though their currently-saved config
    lists only Germany - almost certainly a stale map view from before they narrowed it down,
    not a currently-reproducible state, but the underlying fragility is real regardless of how
    it gets triggered.

    `_zones_from_groups()` (shared by `_build_ov_voronoi_zones()`/`_build_ov_distrikt_zones()`)
    gained a third parallel dict, `label_anchor_by_key`/`label_anchors`, built and returned
    exactly alongside `cell_by_key`/`cells` (same per-chunk carry-over: every chunk of one
    oversized key's zone shares that key's own single anchor, same as its own polygon(s)).
    `_ov_group_data()` now also returns `site_by_dok` (each Ortsverband's own geocoded (lat,
    lon), the very site `_assign_nearest_site()` tessellates around - always genuinely within
    Germany, per #82's Maidenhead-based resolution) - a per-OV zone's own anchor is simply
    `site_by_dok[dok]` directly; a per-Distrikt zone's own anchor is the mean of
    `site_by_dok[dok]` over EVERY Ortsverband administratively in that Distrikt (not just
    selected ones - same "full membership" reasoning `distrikt_groups` already uses), computed
    unconditionally (regardless of whether the cell decomposition itself is shown) so a
    Distrikt zone's label lands somewhere sensible even with no shape drawn at all. New
    `Codeplug.ov_voronoi_zone_label_points`/`ov_distrikt_zone_label_points` fields carry this
    through to `config_gui.py`; `_ov_voronoi_zones_to_map_payload()` puts it on each payload as
    `"label_anchor"`, and `_build_map_html()`'s own label-position code now uses it directly,
    unconditionally, whenever present - overriding even a real hull-based average, since the
    anchor is always at least as correct and never worse. Every other zone kind (geo-zones,
    roaming zones) is completely unaffected - they carry no `"label_anchor"` at all, so the
    existing hull-or-points-average logic keeps working exactly as before for them.

    The "missing outlines" half of the user's own report is NOT a bug - it's #86's own
    "nur anzeigen, wenn die OV-Zonen für den Distrikt auch erzeugt werden" behavior, explicitly
    requested one session earlier: a Distrikt zone whose own OVs aren't ALSO all individually
    selected draws no shape at all, by design. Left unchanged here; only the label-position
    fragility this surfaced needed fixing.

    Verified: a minimal, controlled 2-OV-site reproduction confirms the OLD averaging logic
    really would have placed a label in Rome, Italy, for a real (if extreme) input, while the
    NEW `label_anchor` for the same scenario stays at the two OVs' own real midpoint in
    Bavaria; a full real-data run (Baden, 49 OVs, one real repeater) produces a label anchor of
    (48.62, 8.48) - squarely inside Baden-Württemberg; and the fix required no change to zone
    membership, scan-list eligibility, or the cell-polygon/decomposition logic from #84/#86 at
    all - purely an additional, parallel "where does the text go" data path.

89. **The last-selected per-codeplug sub-tab (inside the "Codeplugs" tab's own
    `CodeplugsEditor.tabs`) is now remembered across restarts, and reactivated the first time
    the "Codeplugs" top-level tab itself becomes active.** Explicitly requested: "selektierten
    codeplug reiter im codeplug tab merken und beim nächsten start diesen wieder aktivieren,
    wenn der codeplug-tab aktiviert wird."

    Persisted into `WINDOW_STATE_PATH` (the same `window-state.ini`/`QSettings` file
    `_save_window_geometry()` already uses, new key `"main_window/last_codeplug_tab"`) - by
    NAME (`CodeplugsEditor.current_names()[index]`, e.g. "DB9CR-HT1"), never by plain index,
    since a codeplug can be added/removed/reordered between sessions and only its name still
    reliably means the same thing next time (same reasoning `stats_updated`'s own docstring
    already gives for identifying a codeplug by name elsewhere in this file). Saved once, from
    `MainWindow.closeEvent()` alongside `_save_window_geometry()` - not on every tab switch -
    consistent with how window geometry itself is already only persisted at that same point,
    not continuously.

    Restored via `CodeplugsEditor.show_codeplug(name)` - an existing public method (already
    used by the status bar's own "click a codeplug's name to jump to its tab" feature), reused
    as-is rather than adding new API surface. Wired through a new `MainWindow._on_main_tab_changed()`
    handler on `self._main_tabs.currentChanged`, restoring exactly ONCE per session - guarded by
    a `self._codeplug_tab_selection_restored` flag - the first time it observes "Codeplugs"
    become the current top-level tab, whether that happens immediately at startup
    (`_apply_startup_tab_selection()` already jumps straight there once a country is
    configured) or only later, when the user starts on "Zonen (global)" instead and switches
    over manually mid-session. Never repeated after that first restore, so a deliberate later
    switch to a different codeplug tab during the same session is never silently overridden
    back to the remembered one.

90. **The "Codeplugs anzeigen" viewer's own "Karte" tab never drew an OV-Voronoi or Distrikt
    zone shape at all - a pre-existing gap since #74 first introduced OV-Voronoi zones,
    unrelated to #86/#88's own recent work, only now surfaced because the user went looking for
    Distrikt outlines specifically.** Reported directly: "die karte zeigt immer noch keine
    umrandungen für distrikte" (after #88's label-position fix had already landed, ruling that
    out as the cause - the "still" was the tell).

    Root cause: `cpgen._build_view_snapshot()` (the function that captures a completed
    generation run's own map/stats data into `view-snapshot.json`, which "Codeplugs anzeigen"
    reads back later - see its own docstring, "without rebuilding") only ever built `map_zones`
    from `codeplug.zone_filters["geo_zones"]` and `codeplug.roaming_zone_points` - it never once
    referenced `ov_voronoi_zone_points`/`ov_distrikt_zone_points`/their own `_cells` at all.
    config_gui.py's own LIVE "🛰️ Kanäle berechnen" map preview (`CodeplugChannelsWorker.run()`)
    has always called `_ov_voronoi_zones_to_map_payload()` to add these; the SAVED snapshot the
    viewer reads instead simply never had an equivalent call, so an OV/Distrikt zone was always
    invisible there specifically, regardless of any checkbox state or the #86/#88 fixes - those
    only ever affected the live preview path.

    `_ov_voronoi_zones_to_map_payload()` moved from `config_gui.py` to `codeplug.py` to fix this
    properly rather than duplicating its body: the function is pure dict-shaping with no Qt
    dependency at all, so it belongs in the non-GUI module both `cpgen.py` and `config_gui.py`
    already depend on - `cpgen.py` cannot import `config_gui.py` itself (the GUI module imports
    FROM `cpgen.py`, never the reverse; doing so would be a circular import). `config_gui.py`
    now imports it from `codeplug` instead of defining it locally - its two existing
    `CodeplugChannelsWorker.run()` call sites needed no changes beyond the import.
    `_build_view_snapshot()` gained two new calls (mirroring `CodeplugChannelsWorker.run()`'s
    own two, one per zone kind) appending to the same `map_zones` list geo-zones/roaming zones
    already populate.

    Verified: a full `_build_view_snapshot()` run (real Baden OVs + Distrikt zone, real repeater
    data) produces 8 OV/Distrikt entries in the snapshot's own `"map"."zones"` list, each with
    its real `cell_polygon`/`label_anchor` intact; and a full `json.dumps()`/`json.loads()`
    round-trip (the exact path `view-snapshot.json` itself goes through) preserves every field
    `_build_map_html()` needs, tuples becoming plain JSON arrays as expected (already handled
    by existing code, e.g. `list(zone["label_anchor"])`).

91. **A Distrikt zone's own map outline is now a single, real, geometrically-merged shape
    (via shapely's `unary_union()`), always available once the Distrikt itself is selected -
    superseding #86's own generation-time gate entirely - and the map's per-zone selection list
    now defaults individual OV-zone checkboxes to UNCHECKED (Distrikt/GEO/Roaming zones still
    default to checked), so a build with both kinds present shows just the clean Distrikt
    outlines out of the box.** Explicitly requested and confirmed via follow-up questions after #86's own original design turned out not to match what was actually wanted: "wenn in der
    karte ein distrikt aktiviert wird, dann nur die distrikt-umrisse zeichnen, nicht die ovs
    innerhalb des distrikts" - clarified to mean the DEFAULT map view, not a hard suppression
    rule (confirmed: when a user deliberately checks both a Distrikt AND one of its own OVs,
    both draw together with no conflict - "Beide werden gezeichnet").

    Three confirmed sub-decisions, each implemented as asked: - **Real merge, not many small facets**: new `_merge_distrikt_cells()` runs
    `shapely.ops.unary_union()` over a Distrikt's own list of per-OV Voronoi cell polygons
    (already border-clipped by `_clip_to_germany()`, so the merge stays within Germany too,
    automatically) - #84's own reasoning for avoiding a real polygon-union algorithm ("avoids
    a general polygon-union algorithm/dependency for a purely cosmetic map-rendering nicety")
    no longer applies now that shapely is already a hard dependency (#87, for border
    clipping). Falls back to returning the unmerged per-OV cell list unchanged if shapely
    isn't installed - same "optional enhancement degrades gracefully" pattern
    `_clip_to_germany()` already uses. A merge landing on a MultiPolygon (a genuinely
    disconnected Distrikt, e.g. one member Ortsverband on an island with no adjacent
    neighbor) keeps every one of its own pieces, not just the largest - unlike
    `_clip_to_germany()`'s own "largest piece only" rule, a real gap in a Distrikt's own
    territory is exactly that, not a clipping artifact to discard. - **Always available**: `_build_ov_distrikt_zones()` lost the `all(dok in selected_doks for
    dok in doks_here)` gate entirely - a selected Distrikt's own `cells` entry (now always the
    single merged outline) no longer depends on whether its own OVs are ALSO all individually
    selected via "+ auch alle OVs im Distrikt". The now-unused `selected_doks` parameter was
    removed from the function's own signature (and its call site in `generate_zones()`)
    rather than left as dead weight. - **Default-unchecked OV zones, not a drawing-time suppression rule**:
    `config_gui._refresh_zone_select_list()`'s per-group default-checked state (previously a
    single hardcoded `True` for every zone kind) became per-group - "OV-Zonen" now defaults
    new entries to unchecked, every other group (including the new "Distrikt-Zonen")
    unchanged at checked. Deliberately NOT a mutual-exclusion/suppression rule between an
    already-checked Distrikt and an already-checked OV (that was the original plan, rejected
    on confirmation) - both simply draw together once a user has explicitly opted into seeing
    both, exactly like any other independent pair of checkboxes in that same list.

    Verified: a real Baden-Distrikt build with ZERO OVs individually selected (`ov_zones=[]`)
    now still produces a fully populated, single-polygon (339-vertex) merged outline for
    `-DISTRIKT-BADEN` - previously this would have been completely empty under #86's own gate;
    `_merge_distrikt_cells()`'s own shapely-missing fallback returns its input completely
    unmerged, byte-for-byte; and a `CodeplugChannelsMapPanel._refresh_zone_select_list()` test
    with one OV zone and its own parent Distrikt zone present confirms the Distrikt defaults to
    checked and the OV to unchecked, and that manually checking the OV too puts BOTH in
    `_selected_zone_names()` (i.e. both would draw) with no additional logic suppressing either
    one.

92. **A DMR channel's own "APRS Report Type" (Channel.CSV) now falls back to "Analog"
    whenever there's no real APRS talkgroup for the radio to digitally report through -
    previously always "Digital" unconditionally for every digital channel.** Explicitly
    requested: "wenn für einen Repeater entweder kein Netz konfiguriert ist oder ein Netz
    konfiguriert ist, aber für das Netz keine APRS-Talkgroup definiert ist, dann setze den APRS
    Report Type auf Analog." `DIGITAL_ROW_TEMPLATE`'s own hardcoded "Digital" default assumed a
    working digital APRS destination always existed; it doesn't when a channel has no network
    at all, or when its network is real but nothing resolves an APRS talkgroup for it.

    `_digital_channel()` gained one check at the end, reusing `_resolve_aprs_talkgroup()` (the
    same repeater-override-then-network-default resolution `_aprs_channels()` already relies on
    to decide whether a network gets its own dedicated APRS beacon channel) rather than
    inventing a second, narrower one - a repeater-level `aprs_repeater_talkgroups[callsign]`
    entry (including an explicit `None`, "no digital APRS for this repeater") still applies
    even for a network-less channel, consistent with how that override already behaves
    everywhere else. `_analog_channel()` needed no change - `ANALOG_ROW_TEMPLATE`'s own default
    is already "Analog" unconditionally, already correct for every analog channel regardless of
    network/talkgroup.

    Verified with four cases via `_digital_channel()` directly: a channel on a network with a
    resolved talkgroup stays "Digital"; a channel with no network at all becomes "Analog"; a
    channel on a real but talkgroup-less network becomes "Analog"; and a channel whose own
    repeater has an explicit `aprs_repeater_talkgroups[callsign] = None` override (disabling
    digital APRS for that specific repeater regardless of its network's own default) also
    becomes "Analog".

93. **Investigated a report that OV "K38" (Schifferstadt) draws its map outline but not its
    own name label - confirmed both the source data (`DARC-DOK.yaml`'s own K38 entry, locator
    "JN49ej") and the full computation (cell polygon, label anchor, and the exact JSON payload
    `_build_map_html()` embeds) are correct in every test, both in isolation and at full
    982-Ortsverband scale.** The most likely explanation, given #91's own very recent change:
    individual "OV-Zonen" map checkboxes now default to UNCHECKED, so what's visible for K38's
    own area is its parent Distrikt's ("Rheinland-Pfalz") own single merged outline and label -
    not K38's own, which only renders once its own checkbox is explicitly checked. Not
    confirmed as the actual cause (no live repro available in this environment) - flagged to
    the user to verify by checking K38's own "OV-Zonen" entry directly, rather than assumed and
    "fixed" without evidence; no code change made pending that confirmation.

    The user's follow-up was actually a different, more precise report: "k38 fehlt in der
    Auswahl in der Karte" - K38 is missing from the "OV-Zonen" selection list ENTIRELY, not
    just unchecked. Investigated directly: K38 has zero real repeater channels assigned to it
    (`_assign_nearest_site()` never picks it as anyone's nearest Ortsverband, given the other
    repeaters/sites in play) AND zero round-table frequency of its own (`frequenzen: []` in
    `DARC-DOK.yaml`), so `_zones_from_groups()`'s own `not member_channels` gate means no
    `GeneratedZone` is ever created for it - correctly absent from the selection list, since
    (before #94 below) there was nothing to select. Separately re-confirmed (after first
    catching my own test bug of looking up the wrong, untruncated dict key) that K38's own
    territory still correctly contributes to its parent Distrikt's own merged outline
    regardless. Asked the user directly whether this behavior ("no channels -> no zone") was
    what they wanted, or whether an OV should be selectable/visible even with zero channels -
    see #94.

94. **A selected OV-Zone with zero real member channels now still gets a map-only entry -
    an empty, labeled outline, selectable in the "OV-Zonen" list - instead of being completely
    absent.** Direct answer to #93's own open question: "im Falle von OVs die Zone auf der
    Karte zeigen, auch wenn sie keine Kanäle beinhaltet." Scoped to OVs only, as asked - Distrikt
    zones already always get an outline once selected regardless of channel content (#91).

    Deliberately NOT implemented by loosening `_zones_from_groups()`'s own `not member_channels`
    gate (which would mean writing an empty, memberless zone into `self.zones`/DMRZone.CSV/
    Channel.CSV too - a real behavior change to the generated codeplug itself, never asked for,
    and of dubious value to an actual radio). Instead, new `_add_empty_ov_zone_map_entries()`
    runs after `_build_ov_voronoi_zones()` in `generate_zones()`, adding an entry with an empty
    "points" list (there's no real member channel to list) - plus that OV's own already-computed
    cell polygon and label anchor, both already available from `_ov_group_data()` regardless of
    membership - to `Codeplug.ov_voronoi_zone_points`/`_cells`/`_label_points` for every selected
    DOK `_build_ov_voronoi_zones()` didn't already give a real zone. Since
    `_ov_voronoi_zones_to_map_payload()` (shared by the live map preview and the saved
    view-snapshot) iterates `zone_points` - not `zone_cells` or `self.zones` - this is the only
    change needed for K38 to appear, selectable and correctly outlined/labeled, in both places;
    the actual generated codeplug output is untouched.

    Verified directly: a synthetic OV with a real Voronoi cell/site but zero member channels and
    zero round-table frequency produces no real `GeneratedZone` (`_build_ov_voronoi_zones()`
    still correctly returns `[]` for it) but does end up in `zone_points` with `[]` points and a
    populated cell/label anchor after `_add_empty_ov_zone_map_entries()` runs, exactly matching
    K38's real situation.

95. **Repeaters from a country other than Germany can no longer be assigned to any German
    Ortsverband's or Distrikt's own Voronoi zone, regardless of geographic distance.** Reported
    directly: "Wenn ich nur Baden selektiere, dann erscheint der Umriss von Baden an der
    richtigen Stelle auf der Karte, aber auf der Karte kommen Relais aus Italien mit
    italienischen Rufzeichen. Das gleiche passiert bei Rheinland-Pfalz mit Relais aus
    Luxemburg." Root cause: `_assign_nearest_site()` has always deliberately had no "too far
    away" distance cutoff (#74/#78/#84 - "matching a real Voronoi diagram's own unbounded
    cells"), so with Italy/Luxembourg also configured as source countries, a repeater near the
    Alps or the Luxembourg border could end up geographically nearest a southern-Baden or
    western-Rheinland-Pfalz Ortsverband, with no closer German repeater to claim it first - and
    since the map's own "OV" channel-filter tier matches a channel against a zone by real member
    coordinate (`zone["points"]`, built from exactly this membership), that foreign repeater
    then visibly appeared whenever the German zone was selected on the map.

    Not a bug in `_assign_nearest_site()`'s own "no cutoff" behavior itself, which stays exactly
    as designed for the actual candidate pool it's given - DARC Ortsverbände/Distrikte are
    inherently a Germany-only administrative concept, so the fix instead narrows WHAT that
    candidate pool is allowed to contain: `generate_zones()` now filters `country_channels` down
    to `channel.repeater.country == "Germany"` before ever calling `_ov_group_data()` (which is
    what feeds `_assign_nearest_site()`), the same direct-equality check `_filter_repeaters()`
    already uses elsewhere against a repeater's own (already-canonical) `country` field. A
    repeater from any other configured country remains fully available via its own normal
    country/prefix zone or a geo_zones entry - only OV/Distrikt zone MEMBERSHIP is restricted,
    nothing else.

    Verified directly with a synthetic Italian repeater placed closer to a test Ortsverband than
    any German repeater: unfiltered, `_ov_group_data()` assigns it as that Ortsverband's own
    member (reproducing the reported bug exactly); with the Germany-only filter applied first,
    the same Italian repeater is assigned to no Ortsverband/Distrikt group at all, while the
    German repeater in the same test is assigned normally. Also updated the several docstrings
    (`_ov_group_data()`, `_zones_from_groups()`, `_ov_voronoi_zones_to_map_payload()`) that had
    previously documented the old cross-border behavior as an accepted, deliberate trade-off -
    it no longer occurs, so keeping that reasoning stated as current fact would have been
    actively misleading to a future reader.

96. **Every selected Distrikt zone now also becomes an AnyTone roaming zone
    (RoamingZone.CSV), automatically.** Explicitly requested: "generiere eine Roamingzone pro
    Distrikt, sobald der Distrikt aktiviert ist." Implemented as a single added flag, not new
    machinery: `_zones_from_groups()` gained a `roaming_zone: bool = False` keyword, stamped
    onto every `GeneratedZone` (and each chunk of one, if oversized) it emits;
    `_build_ov_distrikt_zones()` passes `roaming_zone=True`, `_build_ov_voronoi_zones()` (per-OV
    zones) leaves it `False` - a per-OV roaming zone was not asked for and would be a strange
    scale (982 possible tiny roaming zones) compared to 24 Distrikt-sized ones. `_build_roaming()`
    already handles any `roaming_zone=True` GeneratedZone completely generically regardless of
    origin (geo-zone or, now, Distrikt zone) - it filters a zone's own members down to
    BrandMeister-networked repeaters before building RoamingChannel/RoamingZone.CSV entries, so
    a Distrikt zone's own folded-in OV round-table channels (never BrandMeister) are silently
    excluded from its derived roaming zone, exactly like a CALL/APRS channel already is inside a
    geo-zone's own roaming zone. No changes needed in cpgen.py's device-capacity checks
    (max_roaming_zones/max_roaming_channels/max_roaming_channels_per_zone) or config_gui.py's
    roaming-zone map rendering - both already key off `Codeplug.roaming_zones`/
    `roaming_channels`/`roaming_zone_points`, populated the same way regardless of which zones
    contributed to them.

    Verified directly: a synthetic Baden Distrikt zone with two BrandMeister DMR repeaters
    (distinct RX/TX/color-code) produces one `GeneratedZone` flagged `roaming_zone=True`,
    `_build_roaming()` turns it into two deduplicated `RoamingChannel` entries and one
    `GeneratedRoamingZone` referencing both by index; the equivalent per-OV zone build for the
    same data stays `roaming_zone=False`, confirming the OV/Distrikt split is scoped correctly.

97. **A per-codeplug "zones:" override that intentionally empties its local geo_zones (or
    hotspot_zones/ov_zones/ov_distrikt_zones) list now actually overrides the global list to
    nothing, instead of silently falling back to inheriting it.** Reported directly: "wenn die
    Zonen im Codeplug lokal definiert werden und nicht von global übernommen werden, und die
    Liste der lokalen Geo-Zonen ist leer, dann diese leere Liste übernehmen und nicht die global
    definierten Geo-Zonen."

    Root cause: `ZonesEditor.values()` (shared by the global "Zonen" tab's own serialization AND,
    wrapped in `OverridableSection`, a per-codeplug local override's serialization) has always
    omitted a list key entirely when its own list is empty - `if self.geo_zones_editor.values():
    result["geo_zones"] = ...`, no `else` branch at all. For the GLOBAL tab this is harmless (an
    absent key and an explicit `[]` mean the same "no zones" thing, since there's no parent to
    fall back to) - but for a LOCAL OVERRIDE, `config._deep_merge(self.zone_settings,
    zone_overrides)` only ever replaces a key `zone_overrides` actually CONTAINS; an omitted key
    means "inherit the global value" by design (see config.py's own `codeplugs()` docstring) -
    so a deliberately emptied local list, once serialized without its own key, silently came
    back as the global list on the very next load. Exactly the same "omission means inheritance"
    problem `include_false_booleans` already exists to solve for this same method's boolean
    fields - one line up in that very same `values()` method - just never extended to its list
    fields.

    Fix mirrors that existing pattern precisely: `ZonesEditor.values()` gained a sibling
    `include_empty_lists: bool = False` keyword; when True, `ov_zones`/`ov_distrikt_zones`/
    `geo_zones`/`hotspot_zones` are always written (even as `[]`), same as
    `include_false_booleans` already does for the boolean controls. `AnytoneWidget.values()`'s
    own local-override call site now passes both flags together
    (`self.zones_override.inner.values(include_false_booleans=True, include_empty_lists=True)`);
    the global "Zonen" tab's own call (`self.zones_tab.values()`) is unchanged, keeping its
    existing compact, omit-if-empty YAML form. Applied to all four list fields, not just
    geo_zones - `hotspot_zones`/`ov_zones`/`ov_distrikt_zones` shared the exact same bug for the
    exact same reason, even though only geo_zones was reported; leaving the other three broken
    would have been an inconsistent, surprising trap for later.

98. **A Distrikt zone's own map data (outline/label/member points) could silently lose an
    entire Distrikt's worth of channels whenever two Distrikte truncated to the same
    device-length zone name, and a repeater a data source itself misattributed to "Germany"
    could end up a member of a German Distrikt despite its real coordinate being in a
    neighboring country.** Reported directly: "eine Distrikt Zone sollte alle Kanäle innerhalb
    des Distrikts beinhalten. Aktuell beinhalten sie manchmal gar keine Channels, manchmal
    Channels ausserhalb der Distrikt-Zone." Investigated with the user's own real `Germany`-only
    repeater data (984 OVs, 2123 fetched repeaters) rather than a synthetic reproduction, since
    neither symptom showed up in the small hand-built tests #95/#96 had used - two distinct,
    confirmed root causes:

    - **Zero-channel symptom**: AnyTone's 16-character name limit truncates "Sachsen" and
    "Sachsen-Anhalt" to the identical "-DISTRIKT-SACHSE" (same for "Westfalen-Nord"/
    "Westfalen-Süd" -> "-DISTRIKT-WESTFA") - confirmed directly against the real DARC-DOK.yaml
    Distrikt list. `_dedupe_zone_names()` (already existed, already ran on the full zone list)
    correctly resolves this for the actual generated codeplug (`self.zones` ends up with
    "-DISTRIKT-SACHSE" and "-DISTRIKT-SACHSE-2" as two distinct, correctly-populated zones) -
    but `generate_zones()` was building `ov_distrikt_zone_points`/`_cells`/`_label_points`
    (the dicts config_gui.py's map preview and cpgen.py's saved view-snapshot actually read)
    as a plain `{zone.name: ...}` comprehension BEFORE `_dedupe_zone_names()` ever ran - at
    that point both Distrikte's own zone objects still shared the pre-dedup name, so the
    dict comprehension silently kept only the LAST one, and no rename afterwards could recover
    the other's lost entry (there was nothing left under either name to reassign). One of every
    colliding pair was consequently invisible on the map - selecting its own checkbox in the
    "Distrikt-Zonen" list would show either the wrong Distrikt's channels or nothing distinct
    at all, even though `self.zones`/DMRZone.CSV were already correct.

    Fixed by deferring the name lookup: `_zones_from_groups()` (shared by
    `_build_ov_voronoi_zones()`/`_build_ov_distrikt_zones()`) now returns its `cells`/
    `label_anchors` dicts keyed by `id(zone)` instead of `zone.name`, and `generate_zones()`
    only translates them into the final name-keyed `Codeplug.ov_voronoi_zone_cells`/
    `ov_distrikt_zone_cells`/etc. AFTER `_dedupe_zone_names(zones, model)` has already run and
    assigned every zone its final, unique name - by which point looking a zone's own data up
    by `id(zone)` and writing it under that zone's OWN final `.name` can never collide, since
    `id()` is unique per object regardless of what name two different objects happen to share.
    Verified directly: with all 24 real Distrikte selected, `Codeplug.ov_distrikt_zone_points`
    now has exactly 24 entries (both "-DISTRIKT-SACHSE" and "-DISTRIKT-SACHSE-2" present, same
    for the Westfalen pair), and every one of the 24 entries' own point count exactly matches
    its `GeneratedZone.channels` count in `self.zones` - previously two of the 24 were missing
    from the map dicts entirely.

    - **Foreign-repeater symptom** (a continuation of #95, not yet fully fixed by it): a direct
    point-in-polygon check against the user's real data (every Distrikt-zone member channel's
    own coordinate vs. that Distrikt's own drawn Voronoi-cell polygon) found 379 of 2135
    member coordinates (~18%) falling geographically outside their own zone's drawn shape -
    overwhelmingly Austrian OE7-prefix repeaters (e.g. near Kufstein/Tyrol) appearing as
    members of "-DISTRIKT-OBERBA" (Oberbayern, which borders Austria). #95's own
    `channel.repeater.country == "Germany"` filter did nothing to stop this, because
    `repeaters.build_country_repeaters()`'s own docstring says every repeater it returns has
    its `.country` FORCED to whichever country was queried, "rather than trusting either
    source's own raw field" - a border-region repeater some data source itself misattributes
    to "Germany" still reads as `.country == "Germany"` even though its own real coordinate is
    across the border, so #95's filter was blind to exactly this case.

    Fixed with a second, geographic check: new `_repeater_in_germany(lat, lon)` tests the
    coordinate directly against `_germany_multipolygon()` - the SAME Natural Earth border
    polygon `_clip_to_germany()` already clips every Ortsverband's own Voronoi cell to - via
    shapely, so a channel considered "in Germany" for OV/Distrikt membership purposes is now
    geometrically consistent BY CONSTRUCTION with what's drawn as that Ortsverband's own cell
    shape, regardless of what a data source's own `.country` attribution says. Kept alongside
    the existing `.country == "Germany"` check (cheaper, still catches the ORIGINAL #95
    scenario - a repeater genuinely fetched under a different `countries:` entry - without
    needing a geometry test at all) rather than replacing it. Fails open (returns True) if
    shapely isn't installed or a coordinate is unknown, same "optional enhancement degrades
    gracefully" pattern as `_clip_to_germany()` itself.

    Verified directly: re-running the same point-in-polygon check after this fix, with the
    same real data, dropped the mismatch count from 379/2135 (~18%) to 16/1896 (~0.8%) - every
    one of the 16 remaining is a genuinely German repeater (DB0/DM0-prefix), mostly within a
    few kilometers of its own cell's boundary (coastal Schleswig-Holstein/Mecklenburg-
    Vorpommern/Hamburg), consistent with `_clip_to_germany()`'s own already-documented "keeps
    only the largest piece" trade-off for a cell whose real shape spans a mainland-plus-island
    MultiPolygon (e.g. Sylt) - a separate, narrower, already-accepted edge case, not a new bug
    introduced or left by this fix.

99. **Added an "ℹ️ Über cpgen Radio" entry to the "&Über" menu.** Explicitly requested (name,
    clickable GitHub link, license hint, issue-reporting invitation, copyright note). A plain
    `QMessageBox` with `Qt.RichText` and a real `<a href>` - Qt already opens such a link in the
    system browser on its own, no extra wiring needed. New module-level `REPOSITORY_URL`
    constant (`github.com/criede/cpgen-radio`, from `git remote -v`) next to the existing
    `DATA_SOURCE_URLS` it sits alongside in the same menu.

100. **A Distrikt zone's own map checkbox and its derived roaming zone's own map checkbox
     no longer control each other** - explicitly reported: "wenn ein Distrikt zur Anzeige in der
     Karte ausgewählt ist, dann nicht automatisch auch die Roamingzone anzeigen... Aktuell wird
     die Distrikt-Roamingzone immer angezeigt, wenn der Distrikt angezeigt wird, egal ob man die
     Roamingzone des Distrikts an oder ausschaltet." Root cause: #96's own Distrikt-zone roaming
     flag means a Distrikt's own roaming zone (`_build_roaming()`) almost always ends up with the
     EXACT SAME name as the Distrikt zone itself (no country-split ever happens for a
     Germany-only Distrikt) - but `CodeplugChannelsMapPanel._selected_zone_names()`/
     `visible_zones` matched a zone by NAME ALONE, with no regard for which of the four
     zone_select_list headings (GEO-/Roaming-/OV-/Distrikt-Zonen) a checked row actually belonged
     to. Checking either one of the two same-named rows made BOTH shapes "selected" by name,
     regardless of the OTHER row's own state - unchecking the Roaming-Zonen row did nothing as
     long as the Distrikt-Zonen row (sharing that name) stayed checked.

     Fixed with a composite identity instead of a bare name: new module-level `_zone_kind(zone)`
     returns which of the four headings a zone payload belongs to
     ("roaming"/"ov"/"distrikt"/"geo"), and every zone_select_list row now stores `(name, kind)`
     as its own `Qt.UserRole` data (previously a bare `True`) - `_selected_zone_names()` (renamed
     `_selected_zone_keys()`) returns THAT tuple set, and every consumer (`visible_zones` in
     `_render_map()`, `_zone_coords_for()`, the FILTER_GEO_ZONE branch in
     `_channels_for_tiers()`) matches by the same composite key. `previously_checked` (state
     preserved across a rebuild) is keyed the same way, so round-tripping a user's own selection
     across a background rebuild still works exactly as before - only the DISAMBIGUATION between
     two same-named rows from different headings actually changed.

     Verified directly with two synthetic zone payloads sharing one name (one `is_ov_distrikt`,
     one `is_roaming`): both default-checked as before, but unchecking only the roaming row's
     own checkbox now correctly leaves just the Distrikt shape selected - previously either row's
     own check state alone controlled both.

101. **Two more Distrikt-zone requests, both scoped narrowly to Distrikt zones (never
     per-OV zones):**

     - **"distrikt-zonen nie in Unterzonen aufteilen. Fehlermeldung, wenn die Anzahl Kanäle in
     einer Zone die Kapazität des spezifischen Geräts überschreitet und Codeplug nicht
     generieren."** `_zones_from_groups()` (shared by both OV and Distrikt zone building)
     gained an `allow_split: bool = True` keyword; `_build_ov_distrikt_zones()` passes `False`,
     turning its own existing oversized-group chunking branch into a `raise CodeplugError(...)`
     instead (naming the Distrikt, its channel count, the device's own limit, and what to do
     about it) - `_build_ov_voronoi_zones()` keeps the default `True`, so per-OV chunking is
     completely unchanged. `CodeplugError` is already an established "abort this codeplug
     entirely" signal throughout this module (unknown manufacturer, invalid geo_zones/
     hotspot_zones entries) - `cpgen.py`'s own `build_codeplug_channels()` already catches it,
     prints "[label] zone generation failed: ..." to stderr, and returns `None`, which
     `main()` already treats as "skip this codeplug, exit code 1" - no new plumbing needed, an
     existing precedent already does exactly what was asked. Confirmed this does NOT trigger
     `main()`'s own country-dropping retry loop either: that loop's own `while` condition
     requires `generation_ok` (i.e. NO exception was raised) to even be True before it runs at
     all - it only ever activates for the unrelated "generation succeeded but the total channel
     count is still too high" case, never for a raised CodeplugError. Verified directly: a
     synthetic Distrikt with more members than an (artificially shrunk) `model.max_channels_per_zone`
     raises `CodeplugError` with a clear message; the equivalent per-OV build with the same tiny
     capacity still chunks normally, unaffected.
     - **"bei der Auswahl von OV-Zonen ein Eingabefeld, default 50, Entfernung in km von den
     Grenzen des OVs, innerhalb derer alle Kanäle in die OV-Zone aufgenommen werden sollen."**
     New `OvZonesEditor` spin box ("Entfernung von OV-Grenzen (km)", default 50, range 0-500) ->
     `generate_zones()`'s new `ov_zone_buffer_km: float = 50.0` parameter -> new
     `_widen_ov_groups_with_buffer()`, called from `_build_ov_voronoi_zones()` only (never
     `_build_ov_distrikt_zones()` - the request was specifically about "der Auswahl von
     OV-Zonen"). ADDITIVE, not a redefinition of membership: a selected Ortsverband's own
     strict nearest-neighbor members (from `_assign_nearest_site()`) stay exactly as before;
     any OTHER real channel within `buffer_km` of that Ortsverband's own Voronoi cell polygon
     (shapely `Polygon.distance()`, in a local-xy km plane centered on that Ortsverband's own
     site - consistent with every other geometric computation in this module, and accurate
     enough at this radius that a per-DOK origin over the module's usual shared, nationwide one
     introduces no meaningful distortion) is ADDED on top - a channel can end up a member of
     several neighboring OVs' own zones this way. Returns a brand-new dict rather than mutating
     `groups` in place, since that same dict is also read by `_build_ov_distrikt_zones()`,
     whose own membership (and the Voronoi cell shapes drawn on the map, for both zone kinds)
     must stay exactly the strict nearest-neighbor partition, completely unaffected by this
     buffer. No-op (falls back to the pre-existing strict-only behavior) if `buffer_km <= 0` or
     shapely isn't installed - same "optional enhancement degrades gracefully" pattern used
     throughout this module.

     Verified directly: a synthetic repeater ~44 km from OV "B01" but strictly nearest OV
     "B02" is, as expected, a member of only B02's own zone at `buffer_km=0`; at
     `buffer_km=100` it becomes a member of BOTH B01's and B02's own zones; the ORIGINAL
     `groups` dict passed in is confirmed byte-for-byte unchanged after the call (B01's own
     strict membership still empty), proving the Distrikt-builder's own shared input is never
     mutated.

102. **OpenGD77's Channels.csv "APRS"/"Latitude"/"Longitude" columns are always written now
     (no config option controls this any more), and every channel's own "APRS" column defaults
     to the codeplug's own 144.800 MHz APRS channel instead of "None".** Explicitly requested:
     "nimm die lat/lng Informationen immer im OpenGD77 Codeplug auf. Entferne die
     Konfigurationsmöglichkeit dafür. Setze jeden Channel im OpenGD77 per default auf APRS im
     ersten Kanal, den wir in der APRS-Tabelle auf 144.800 konfiguriert haben."

     `OpenGD77Config.include_gps_columns` (the toggle) is deleted entirely - `_channels_to_csv()`
     now unconditionally appends `CHANNELS_CSV_GPS_COLUMNS` to the header, and `_analog_channel()`/
     `_digital_channel()` always merge in `_gps_fields()`'s result rather than gating it. New
     `_default_aprs_channel_name(codeplug)` finds the "APRS 2M" channel (codeplug.py's own
     `APRS_FREQUENCIES[0]`, the 144.800 MHz entry in the CALL/APRS zone - "die APRS-Tabelle, die
     wir auf 144.800 konfiguriert haben") by matching `repeater.callsign` (the plan's own label,
     stable across name truncation/dedup) rather than by name, and `build_channels()` computes it
     once and threads it through to every row as that channel's own default "APRS" value -
     falling back to "None" only if 2m itself is ruled out by `model.bands` (so no such channel
     exists at all for this device). `codeplug._APRS_FREQUENCIES` was renamed to the public
     `APRS_FREQUENCIES` (dropping its leading underscore) since it's now genuinely needed
     cross-module, matching this project's own convention (no underscore = used outside its
     defining module, e.g. `OV_ZONE_NAME_MARKER`) - its sibling `_CALL_FREQUENCIES` stays private,
     since nothing outside codeplug.py needs it.

     Since `include_gps_columns` was the ONLY OpenGD77-specific backend-settings field that ever
     existed (everything else - `default_contact_id`/`aprs_digipeater_path`/`aprs_comment` -
     already lives under the manufacturer-independent "generic:" block), removing it leaves
     `OpenGD77BackendSettingsEditor` (config_gui.py) with zero remaining fields - deleted
     entirely, along with its per-codeplug `opengd77_override` `OverridableSection` and the
     global "Geräte-Standardwerte" tab's own `opengd77_editor`/"OpenGD77" box, and every place
     that wired either one (visibility toggling, tab-label-suffix logic, `_global_section_values`
     registration, the `set_values()`/`values()` migration for a flat `include_gps_columns` key).
     `DeviceDefaultsTab.opengd77_values()` now just returns `{}` unconditionally (so
     `collect()`'s own unconditional `data["opengd77"] = ...` still writes a harmless empty
     block, matching "anytone:"'s own already-established near-empty-passthrough precedent) -
     deliberately NOT given a new orphaned-field passthrough the way AnyTone's 4 YAML-only
     fields have (`_orphaned_anytone_fields`): there is currently nothing left under "opengd77:"
     worth preserving, and adding a passthrough mechanism for a purely hypothetical future field
     would be speculative, unrequested scope. `config.py`'s own `_BACKEND_OVERRIDE_FIELDS`
     (a frozenset whose one and only member was `"include_gps_columns"`) and the
     `ignore_overrides` branch that filtered by it are both removed as dead code rather than
     left as an empty, do-nothing frozenset. The general "anytone:"/"opengd77:" shared-settings-
     block MECHANISM in config.py itself is untouched (still generic, still able to support a
     real per-manufacturer backend field again in the future) - only the one now-nonexistent
     field and its own GUI plumbing are gone.

     Verified: the user's own real `cpgen-config.yaml` has no `include_gps_columns` key anywhere
     (confirmed by direct grep), so this is not a breaking change for any config that actually
     exists right now - a config that DID still set it would raise `TypeError` when constructing
     `OpenGD77Config(**backend_merged)` (config.py has never filtered unknown backend kwargs for
     any manufacturer), same as removing any other dataclass field already would; no
     backwards-compatibility shim was added for that hypothetical case, consistent with this
     project's own stated preference against unneeded compat hacks. A real OpenGD77 generation
     run (`MD9600/RT90` model, one German repeater) confirms every emitted Channels.csv row -
     the two CALL channels, both APRS channels (including "APRS 2M" itself), and the real
     repeater channel - has "APRS" set to "APRS 2M" and the header always carries "APRS"/
     "Latitude"/"Longitude"; a GUI smoke test confirms `CodeplugWidget`/`DeviceDefaultsTab`
     construct, refresh, and round-trip `values()`/`set_values()` without error post-removal.

103. **A Distrikt zone too large for a device now tries splitting by mode, then by
     mode+network, before finally giving up and raising `CodeplugError` (#101's own final
     fallback) - refining, not reverting, that entry.** Explicitly requested after a real
     OpenGD77/RT3S generation failed outright the moment any Distrikt was selected, since
     `max_channels_per_zone=80` (vs. AnyTone's 250) made #101's own blunt "never split, just
     error" trigger almost immediately for real data (#98's own real-Distrikt sizes routinely
     exceed 80). New `_split_oversized_distrikt_group()` tries, in order: (1) group by `mode`
     alone (FM/DMR/C4FM/...) - if every resulting group then fits, use that; (2) otherwise
     group by `(mode, network)` instead - if every resulting group fits that way, use that; (3)
     otherwise leave the single, still-oversized group unchanged, letting
     `_zones_from_groups()`'s existing `allow_split=False` raise exactly as before. Each attempt
     that actually helps `warnings.warn()`s - explicitly requested ("Meldung im Log in dem
     Fall"). `_build_ov_distrikt_zones()` expands each selected Distrikt into one or more
     synthetic `"<distrikt>\x00<suffix>"` sub-keys before ever calling `_zones_from_groups()`
     (never seen outside this function - the real zone name is `"-DISTRIKT-<distrikt> <suffix>"`),
     each sharing that Distrikt's own already-computed cell/label anchor unchanged - splitting is
     about device capacity, never geography, same principle every other oversized-group split in
     this module already follows. Per-OV zones (`_build_ov_voronoi_zones()`) are unaffected -
     still `allow_split=True`, unchanged chunking.

     Verified directly: a synthetic 100-channel Distrikt (50 FM + 50 DMR) on a
     `max_channels_per_zone=80` OpenGD77 model splits by mode into two 50-channel zones, warning
     once; a 90-channel, single-mode-but-two-network Distrikt splits by mode+network into two
     45-channel zones, warning once; a 200-channel, single-mode-single-network Distrikt (neither
     split can possibly help) still raises `CodeplugError` exactly as before. Confirmed via the
     full `generate_zones()` pipeline that a truncation collision between two split pieces
     (mode-suffix squeezed out entirely by AnyTone/OpenGD77's own short name limits) is still
     correctly resolved by the pre-existing `_dedupe_zone_names()` - the build succeeds with
     distinct final names even when the suffix itself doesn't survive truncation.

104. **A failed codeplug generation run now behaves consistently and completely: output
     directory and generate.log are kept, CSV/LST output is deleted, statistics are captured
     whenever the failure happened late enough to have them, and the viewer's own red, log-only
     tab reflects all of that.** Reported: "gerade hat das nicht funktioniert bei DB9CRGD77/RT3S,
     weil die Distrikt-Zonen zu gross waren" - alongside an explicit statement of the full
     intended behavior. Investigation found `cpgen.py`'s own `_write_failure_log()` (log-only
     directory, red tab in the viewer) and `config_gui._codeplug_generation_failed()`/
     `_load_view_snapshot()` already existed and worked correctly - but no failure path EVER
     built or wrote a `view-snapshot.json`, since `_build_view_snapshot()` was only ever called
     from the SUCCESS branch, after `codeplug.files[...]` was already being written. A codeplug
     whose own `generate_zones()` raised `CodeplugError` (e.g. #103's own final fallback) never
     has a populated `codeplug.zones`/`.channels` to snapshot at all - genuinely nothing to show
     statistics from - but a `CodeplugLimitError` failure (`_check_device_limits()`, AFTER
     `build_codeplug()` already ran) DOES have a fully-populated codeplug at that point, so this
     case now captures `_build_view_snapshot(codeplug, model)` (best-effort, swallowing its own
     exception rather than masking the real failure) and passes it to a widened
     `_write_failure_log(..., snapshot=...)`, which writes `view-snapshot.json` alongside
     generate.log (and deletes any STALE one from an earlier, unrelated successful run, same as
     every other non-log file there) whenever one was actually captured.
     `config_gui.CodeplugViewerWidget.__init__` now updates the statistics bar for ANY codeplug
     with a loadable snapshot, not only a non-failed one - the per-file tabs stay exactly
     "Log only, red title" for a failed run regardless (that part was already correct and is
     untouched); only the SEPARATE statistics bar's own gating changed, from "not failed" to
     "has a snapshot", so a device-limits-exceeded failure's own numbers (which will naturally
     show red/over-100% via the SAME existing color thresholds a success would use) are visible
     instead of that codeplug simply being absent from the statistics view entirely.

     Verified directly: `_write_failure_log()` with a synthetic snapshot writes both
     generate.log and view-snapshot.json to the files directory AND the zip;
     `_codeplug_generation_failed()` still correctly reports this directory as failed (no CSVs);
     `_load_view_snapshot()` reads the file back intact; a live `CodeplugViewerWidget` built from
     that directory shows the failed codeplug's name in its own statistics bar with the correct
     numbers.

105. **A background computation failure (either "Kanäle berechnen" in the map, or an
     unexpected exception anywhere in that same live-preview worker) now shows its full,
     scrollable, copyable log/traceback in a proper dialog, instead of a plain QMessageBox
     carrying either no real content at all or just `str(exc)`.** Investigated per the request
     and found `CodeplugChannelsWorker.run()`'s two failure paths were both effectively useless
     for actually diagnosing anything from the GUI: `build_codeplug_channels()` returning `None`
     (e.g. from a `CodeplugError` deep inside `generate_zones()`) emitted a hardcoded "siehe
     Konsole/Terminal-Log" message - printing the REAL error via a bare `print(..., file=sys.stderr)`
     inside `cpgen._try_generate()`'s own except block, invisible in a packaged build with no
     console at all; the bare `except Exception` at the end of `run()` emitted only `str(exc)`,
     usually useless without the traceback that produced it.

     Fixed by wrapping the WHOLE `run()` body (not just the one call) in the same `cpgen._TeeStream`
     main() already uses per-codeplug - captured text still also forwards to the real
     stdout/stderr for a CLI-launched GUI, nothing about a terminal-based run changes. The
     `total_repeaters is None` branch now emits the captured log text (falling back to a short
     generic message only if literally nothing was printed); the bare `except Exception` branch
     now emits the captured log PLUS a full `traceback.format_exc()`, since an unexpected
     exception usually needs the traceback specifically to diagnose. New `_ErrorLogDialog`
     (read-only `QPlainTextEdit`, monospace, scrollable, and copyable via normal text selection -
     a `QPlainTextEdit` with `setReadOnly(True)` still allows both, unlike `setEnabled(False)`)
     replaces the plain `QMessageBox.warning()` in `CodeplugChannelsMapPanel._on_failed()`
     specifically - the ONE `_on_failed()` this request actually named ("beim Klick auf Kanäle
     berechnen in der Karte"); the unrelated Channel-Comparison tool's own same-named method was
     left alone, out of scope.

106. **The map's "Kanäle anzeigen" filter now defaults to also showing OV channels
     whenever this codeplug's build actually has an OV/Distrikt shape, not just Geo-Zone.**
     Explicitly requested. Applied everywhere a default channel-filter selection gets
     established - `CodeplugChannelsMapPanel._on_built()`'s own live-build default, AND
     `CodeplugViewerWidget`'s own saved-snapshot "Karte" tab seeding - by checking the exact same
     `is_ov_voronoi`/`is_ov_distrikt` condition `_update_filter_availability()` itself uses to
     decide whether FILTER_OV should even be enabled at all. Deliberately NOT a bare
     `{FILTER_GEO_ZONE, FILTER_OV}` constant: `MultiSelectFilterButton.set_selected()` doesn't
     consult the enabled/disabled state at all, so unconditionally including FILTER_OV would
     leave it checked-but-greyed-out whenever a build genuinely has no OV/Distrikt shape at all -
     confirmed this exact inconsistency would occur before adding the conditional. The "in
     separatem Fenster öffnen" popup needed no change - it already just mirrors whatever the
     source panel's own live selection currently is.

107. **Every repeater marker on the map now shows a hover tooltip (Rufzeichen, Frequenz,
     Mode, Netzwerk) - previously none did at all.** Explicitly requested:
     "bei mouseover ein Relay in der Karte Rufzeichen, Frequenz, Mode und Netzwerk anzeigen in
     einem Popup." `CodeplugChannelsWorker.run()`'s own per-channel marker tuple widened from
     `(name, lat, lon, mode, network)` to `(name, lat, lon, mode, network, callsign,
     freq_display)` - `freq_display` pre-formatted in Python ("438.72500 / 430.12500 MHz",
     RX/TX) rather than built in JS, keeping the actual number formatting in one place.
     `_build_map_html()`'s own JS marker-building loop (`repeaters.forEach()`) already computed
     `mode`/`network` per marker for its fill color - now also reads the two new fields (`None`
     for every OTHER caller's shorter 3-/5-tuples, exactly like `mode`/`network` already were for
     a plain 3-tuple caller) and calls `bindTooltip()` with whatever's actually available,
     falling back to the bare label when there's no callsign at all (every non-CodeplugChannelsMapPanel
     caller). Uses `bindTooltip()` (Leaflet's own hover-triggered tooltip), not `bindPopup()`
     (click-triggered) - matches "mouseover" literally, and every other informational tooltip
     already in this map (zone name/note, background-repeater callsign) already uses
     `bindTooltip()` for the same reason.

     Verified directly: generated map HTML for a synthetic 7-tuple marker contains the callsign,
     the formatted frequency string, and a `bindTooltip()` call; a plain 3-tuple marker (every
     other caller) still generates valid HTML with a `bindTooltip()` call, confirming the
     backward-compatible fallback works.

108. **A codeplug's own live map panel now starts genuinely empty (no zone list entries, no
     shapes drawn, both channel filters unchecked) until "Kanäle berechnen" has actually run at
     least once for it - previously it auto-populated the zone list (and drew geo-zone outlines)
     from a faster, geo-zone-only-shapes preview (`GeoZoneShapesWorker`) as soon as the panel was
     first shown, before any real channel had ever been computed.** Explicitly requested: "wenn
     die Kanäle für einen Karte seit Programmstart noch nie berechnet wurden, dann mit leerer
     Zonenliste starten" - a user could mistake that early, partial preview for a complete
     result. `GeoZoneShapesWorker` (class), `CodeplugChannelsMapPanel._resolve_shapes_only()`/
     `_on_shapes_built()`, and the `showEvent()` override that triggered them were removed
     entirely rather than left as now-dead-weight background computation whose own result would
     just be discarded - new `_channels_ever_built` (set by `_on_built()`/`seed()`, the two paths
     that actually represent real, complete data) is checked nowhere else, since there's no
     early-preview path left to gate. The "Kanäle berechnen" button is bold
     (`_set_build_btn_bold()`) until the first real build (or `seed()` with already-computed
     data) completes - explicitly requested alongside the empty start, drawing the eye to the one
     action needed on a map that hasn't produced anything yet.

     Verified directly: a freshly constructed `CodeplugChannelsMapPanel` has an empty
     `zone_select_list` and a bold `build_btn`; calling `_on_built()` (simulating a completed
     build) flips both `_channels_ever_built` to `True` and the button back to normal weight.

109. **`release.yml`'s three `build-*` jobs now upload their own two files straight onto
     the GitHub Release with `softprops/action-gh-release`, instead of stashing them via
     `upload-artifact` for a separate `release` job to `download-artifact` and publish at the
     end.** Explicitly requested ("Artefakt-Upload überspringen und direkt ins Release
     schreiben") to drop the round trip through Actions' own artifact storage entirely - the
     `upload-artifact`/`download-artifact` pair existed only as a same-run hand-off, and entry #22's `retention-days: 1` was already a workaround for that storage costing a real quota hit
     once; removing the round trip removes the reason #22 existed, though the entry is kept per
     this file's own "never delete an old entry" rule. A new `create-release` job (tag pushes
     only) runs first and creates the release with its CHANGELOG_AI.md-derived body but no files,
     so the release (and its notes) exist before any `build-*` job's own upload step runs; each
     `build-*` job depends on it (`needs: create-release`, with an `if:` that still lets the job
     run when `create-release` was skipped, i.e. on a non-tag `workflow_dispatch` test build) but
     only actually uploads to the release when `github.ref` is a `v*` tag. Calling
     `action-gh-release` multiple times against the same release from parallel jobs is safe for
     adding files (each job's `files:` only add its own two assets) as long as the release itself
     already exists before they run, which is exactly what `create-release` guarantees.

110. **Mouse-wheel scrolling over any `QTabWidget`'s tab bar no longer switches the
     selected tab, anywhere in `config_gui.py`.** Not a Qt default in general, but the
     `windows11` widget style (Windows' own native style, and this app's default since it never
     calls `QApplication.setStyle()`) turns on `QStyle.SH_TabBar_AllowWheelScrolling`, which
     changes the current tab on any wheel event landing on the tab bar - easy to trigger by
     accident scrolling a page's content close to a tab strip (worst on the codeplug viewer's
     vertical, `QTabWidget.West`-positioned file tabs, a narrow strip easy to overshoot into
     while scrolling a CSV/log view next to it). Fixed with a small `_TabBarWheelBlocker`
     (`QObject` event filter that swallows `QEvent.Wheel`, returning `True` before Qt's own
     `QTabBar.wheelEvent()` ever runs) installed via `_disable_tab_wheel_scroll()` on every
     `QTabWidget` construction site (`CodeplugWidget.section_tabs`, `CodeplugsEditor.tabs`,
     `CodeplugViewerWidget._codeplug_tabs` and its per-codeplug `file_tabs`,
     `MainWindow`'s own top-level `tabs`) - not a `QTabBar` subclass, since `QTabWidget`'s tab bar
     is a plain `QTabBar()` instance created internally, and swapping it via `setTabBar()` for a
     custom subclass is more invasive than filtering the one event type that needs to be killed.
     The filter is parented to the `QTabWidget` it's installed on (`QObject(tabs)`) rather than
     kept as a `self` attribute, since `installEventFilter()` doesn't take ownership on its own
     and Qt's own parent-child ownership is enough to keep the Python wrapper alive for as long as
     the tab widget itself is.

111. **`anytone._analog_channel()`/`_digital_channel()` now set Channel.CSV's own "APRS
     Report Type" to `"Off"` on any channel with `generated.listen_only` set (TX-disabled,
     `"PTT Prohibit"` already `"On"`), unconditionally overriding whatever the rest of each
     function had already picked for that field.** Explicitly requested: "auf allen Kanälen, bei
     denen Senden disabled ist, auch APRS upload type auf none setzen." A receive-only channel
     can't transmit an APRS beacon over itself either, regardless of which report type the usual
     logic would otherwise land on - `ANALOG_ROW_TEMPLATE`'s own unconditional `"Analog"` default,
     or `_digital_channel()`'s network/talkgroup-based `"Digital"`/`"Analog"` choice (see entry #92). In `_digital_channel()`, the `listen_only` override was moved after the
     talkgroup-resolution check specifically so it always wins last, rather than risking that
     check's own `"Analog"` fallback silently re-enabling APRS reporting on a channel that can't
     transmit at all.

     Verified directly via `_analog_channel()`/`_digital_channel()`: a `listen_only=True` analog
     channel gets `"APRS Report Type": "Off"` (was `"Analog"`); a `listen_only=True` digital
     channel on a network with a resolvable APRS talkgroup also gets `"Off"` (would otherwise have
     stayed `"Digital"`) while the same channel with `listen_only=False` still gets `"Digital"`.

112. **A `listen_only` AnyTone channel now also gets `"Exclude channel from roaming"` set to
     `"1"`, and `cpgen._apply_dmr_id_policy()`'s SWL branch now force-clears
     `codeplug.roaming_channels`/`roaming_zones`/`roaming_zone_points` to empty.** Explicitly
     requested: "deaktiviere in allen receive only channels das Roaming. wenn du einen SWL
     codeplug erzeugst, erzeuge immer eine leere Liste von Roamingzonen." Per-channel exclusion
     alone wasn't enough for the SWL case: `codeplug.roaming_channels`/`roaming_zones` are built
     by `_build_roaming()` straight from each roaming-flagged geo-zone's own member repeaters
     (`codeplug.py`'s `generate_zones()`), not from `codeplug.channels` - marking every channel
     `listen_only` in `_apply_dmr_id_policy()`'s existing SWL branch (see its own docstring on why
     that's safe post-`generate_zones()`) never touched them, so RoamingChannel.CSV/
     RoamingZone.CSV would otherwise still list roaming data for an operator with no transmitter
     at all. Both changes only affect AnyTone - OpenGD77 has no roaming concept, and
     `anytone._analog_channel()`/`_digital_channel()`'s `Exclude channel from roaming` line sits
     right alongside their existing `listen_only` `"PTT Prohibit"`/`"APRS Report Type"` overrides
     (see entry #111).

     Verified directly: `_analog_channel()`/`_digital_channel()` with `listen_only=True` produce
     `"Exclude channel from roaming": "1"` (default `"0"` otherwise); a `Codeplug` seeded with a
     non-empty `roaming_channels`/`roaming_zones`/`roaming_zone_points` and `callsign="SWL"` comes
     out with all three empty after `_apply_dmr_id_policy()` runs.

113. **Receive-group/TG-list output across every manufacturer now comes from
     `codeplug.build_receive_group_lists()` - five fixed named lists ("Brandmeister Regional",
     "DMR+", "Brandmeister Pinned", "Brandmeister Pinned TS2", "Brandmeister manual" - see that
     function's own docstring for exactly what each holds) - replacing OpenGD77's former single
     "Angepinnt" TG_Lists.csv entry outright and giving AnyTone a ReceiveGroupCallList.CSV it
     never built before.** Explicitly requested, spelling out each list's own membership rule in
     detail. Two new `Codeplug` fields back this: `pinned_talkgroup_ids` (this codeplug's own
     resolved pinned-prefix IDs - `talkgroups:` config + the always-pinned 8/9 + geo-zone static
     reads) and `manual_talkgroup_ids` (just the `talkgroups:` config entries, resolved). Both are
     populated in `cpgen.py`'s `main()` via a second, separate `_talkgroup_names()` call rather
     than reusing `_resolve_talkgroups()`'s own internal one - that function's return value mixes
     the pinned prefix with its BrandMeister-catalog auto-fill tail with no boundary marker
     exposed to the caller, which is exactly the imprecision the old `resolved_talkgroups[:32]`
     slice OpenGD77's "Angepinnt" list used to risk whenever there were fewer than 32 real pins
     (it would silently pull in unrelated catalog entries to pad out to 32). `_assign_timeslot()`
     (opengd77.py's own TS-convention heuristic - see its docstring) moved to `codeplug.py` since
     the "Brandmeister Pinned TS2" list needs it too, not just OpenGD77's own Contacts.csv "TS
     Override" column any more. Every list is capped at 32 members
     (`codeplug.MAX_RECEIVE_GROUP_LIST_MEMBERS` - explicitly a uniform limit across manufacturers,
     not tracked per-model, since AnyTone and OpenGD77 already agreed on it); `AnytoneModel`
     gained matching `max_tg_lists`/`max_contacts_per_tg_list` fields (250/32) alongside
     `OpenGD77Model`'s pre-existing ones (76/32) - not wired into `cpgen._check_device_limits()`,
     since five lists of ≤32 members each can never exceed either budget by construction, making a
     runtime check dead code. Every digital channel's own "Receive Group List"
     (AnyTone)/"TG List" (OpenGD77) column references "Brandmeister Pinned TS2" specifically - but
     only if `build_receive_group_lists()` actually built one (it can come out empty and so be
     omitted if nothing is pinned and nothing was configured manually), computed once per
     `build_channels()` call rather than per channel, falling back to the manufacturer's own
     existing "None" default otherwise.

     ReceiveGroupCallList.CSV's own header (`"G List Name"` + `Contact1`..`Contact32`) is
     user-provided, not independently verified against a real CPS export - this project had never
     built this file before. Its exact filename slot in `Anytone.LST` is unknown too (see
     `LST_SLOT_INDEX`'s own comment on a wrong slot index there previously causing real import
     corruption for every file after it), so it's deliberately written into `codeplug.files`
     *after* `Anytone.LST` is already built, not wired into "Import from File List"'s own
     automatic file-type recognition - still lands in the zip/output directory for a manual
     per-file import in CPS until the real slot number is confirmed.

     Verified directly: a `Codeplug` with `talkgroups: [9]`, `pinned_talkgroup_ids={8,9}`,
     `manual_talkgroup_ids={9}` produces "Brandmeister Regional"=[8], "DMR+"=[8,9], "Brandmeister
     Pinned"=[8,9], "Brandmeister Pinned TS2"=[9] (9 is 1-digit/TS1 by `_assign_timeslot()`'s own
     convention, but included anyway because it was manually pinned), "Brandmeister manual"=[9];
     every digital channel's own Receive Group List/TG List column reads "Brandmeister Pinned
     TS2"; a `Codeplug` with nothing pinned/configured at all produces zero lists and every
     channel falls back to "None" with no crash.

114. **A new `cpsprogrammer.py` module renders an already-built `Codeplug` a second time
     into CPSProgrammer's (DL5MCC, <https://dl5mcc.de/cpsprogrammer>) own generic CSV format,
     written into a `codeplug.files["cpsprogrammer/..."]` subdirectory right after the real
     manufacturer's own `build_codeplug()` runs (see `cpgen.py`'s `main()`).** Explicitly
     requested - and explicitly NOT a new manufacturer: "der cpsprogrammer ist kein neuer
     hersteller, sondern eine alternative generierungsmethode für den gleichen CPS [Zielgerät]."
     CPSProgrammer itself is a "programming robot" that drives an already-open vendor CPS window
     (Anytone, Hytera, TYT, Retevis, ...) from generic CSVs rather than importing a codeplug file
     directly, so this reuses the SAME already-capacity-checked channels/zones/contacts/roaming
     the real manufacturer builder just produced, rather than a second, independent generation
     pass with its own model/capacity concept.

     Every column layout is taken verbatim from CPSProgrammer's own real sample files and its
     "CPSProgrammer.INI - Documentation" PDF (both downloaded directly, not just the project's own
     web page, whose prose turned out to paraphrase a few details incorrectly against the real
     files - e.g. claiming a `pwr` value of lowercase `"h"` where every real sample actually has
     uppercase `"H"`, and describing a `"c"` CTCSS-applies-to-both-directions column that doesn't
     exist in any real header at all). Two format-critical details came from the INI PDF
     specifically: - A channel's own on-radio display name is `callsign + " " + NET-delimiter + CallExt1/2`,
     and `NET-delimiter` is looked up per network name from a `[NetDelimiter]` section in the
     END USER's OWN LOCAL `CPSProgrammer.ini` (e.g. `dmr-plus=#`) - unknowable to this project,
     since it's personal, unshared configuration on whatever machine actually runs
     CPSProgrammer. `cpsprogrammer.py` always leaves Channels.csv's own `net` column BLANK,
     guaranteeing no delimiter ever applies (an unmatched net name falls back to none) - the
     alternative (populating it with the repeater's real network name) would only produce a
     CORRECT ZoneList.csv/ScanList.csv cross-reference for a user who happens to already have
     that exact network name mapped to the empty string in their own ini, silently breaking for
     everyone else. - cpgen's own channel model has exactly one contact per DMR channel (every digital channel
     shares `codeplug.resolved_default_talkgroup`, or a fixed manufacturer default if that's
     unset - unlike CPSProgrammer's own native TS1+TS2-per-row convention (`callext1`/
     `txcontact1`/`rxgroup1` for TS1, `callext2`/`txcontact2`/`rxgroup2` for TS2, `mix` empty
     producing two physical channels per row). Every digital row here uses `mix=s2`
     (single-timeslot) and fills only the TS2 columns, matching every other cpgen-generated
     channel's own fixed TS2 default (`anytone._digital_channel()`/`opengd77._digital_channel()`)
     rather than inventing a second TS1 contact this project doesn't otherwise track.

     ZoneList.csv/ScanList.csv/RoamList.csv member-column width (`Ch1`..`Ch<N>`) is sized to the
     largest list actually being written, not a fixed count - real sample files vary this width
     themselves (`Ch1..Ch16` in one, `Ch1..Ch32` in another), and since this module never
     re-truncates a zone/scan-list/roaming-zone the source manufacturer's own `build_codeplug()`
     already sized correctly for the real target device, there's no fixed cap of its own to size
     against. `ScanList.csv` prefers `codeplug.built_scan_lists` (AnyTone's own final,
     country-split, FM-only-membership shape) when the source manufacturer populated it, falling
     back to the same `scan_list=True`-zones-plus-`extra_scan_lists`, FM-only-membership policy
     directly for a manufacturer (OpenGD77) whose own CSV format has no scan-list concept and so
     never populates it. `RoamList.csv`'s own member names reuse
     `anytone.build_roaming_channel_rows()`'s "Name" computation verbatim rather than re-deriving
     that frequency/color-code-based naming a second time - roaming channels aren't
     `GeneratedChannel` instances at all, so the regular channel-display-name lookup doesn't cover
     them.

     Every column value is written with `_write_semicolon_csv()` - CPSProgrammer's own dialect
     (semicolon-delimited, unquoted) confirmed from every real sample - not this project's shared,
     comma-delimited `csv.QUOTE_ALL` writer, since a quoted field would likely just become part of
     the value as far as CPSProgrammer's own parser is concerned. OWASP CSV-formula-injection
     mitigation (`anytone._csv_safe_value()`, reused directly rather than duplicated) is applied
     only to genuinely free-text columns (`callsign`/`city`/`cnty`/`country`/`ctry`/`longcall`/
     `txcontact*`/`rxgroup*`/`scanlist*`) - critically NOT to `shift`, whose real values are
     routinely negative (e.g. `-7.600` for a standard 70cm repeater pair); applying it uniformly
     the way `anytone._write_csv()` does elsewhere would have silently corrupted every such value
     into `"'-7.600"`, since `-` is one of the mitigation's own trigger characters.

     `cpgen.py`'s own file-writing loop (`(files_dir / filename).write_bytes(content)`) and
     `_write_failure_log()`'s stale-file cleanup (previously `if existing.is_file(): ...unlink()`,
     silently ignoring any subdirectory entirely) both needed fixing for a `codeplug.files` key
     containing `/` to work at all - the writer now creates `path.parent` first, and the cleanup
     now `shutil.rmtree()`s a stale subdirectory wholesale rather than leaving it untouched
     between runs.

     Verified directly: a synthetic `Codeplug` (one DMR channel on a scan-list zone, one FM
     channel, a roaming zone, five receive-group lists) run through `anytone.Anytone.build_codeplug()`
     then `cpsprogrammer.build_files()` produces correct `Channels.csv` (`mix=s2`, `shift=-7.600`
     un-mangled, `callext2=2TG9`, `rxgroup2=Brandmeister Pinned TS2`), `ZoneList.csv` (both
     channels present, DMR referenced as `"DB0TEST-70DMR 2TG9"`), `ScanList.csv` (FM channel
     only, matching AnyTone's own scan-list policy), `RXGroups.csv` (dynamically sized to 2
     columns, matching the largest list's real member count), and `RoamList.csv` (channel name
     identical to `RoamingChannel.CSV`'s own `"R438,975-7,6-1"`); the same run through
     `opengd77.OpenGD77.build_codeplug()` with no talkgroups configured at all produces
     header-only `RXGroups.csv`/`ScanList.csv` with no crash, and falls back to `cpsprogrammer.py`'s
     own `7/XLX` default contact (`codeplug.resolved_default_talkgroup` was `None`, and this
     module has no access to OpenGD77Config's own, different `7/7` default). `codeplug.files`
     disk-writing and failure-cleanup were verified directly too: a `"cpsprogrammer/Channels.csv"`
     key writes correctly through the fixed loop, and a subsequent failure-log cleanup pass
     removes the whole subdirectory.

115. **A new manufacturer, `hytera.py` (model `PD755`), has no native cpgen-built CSV format
     of its own at all - its entire output is `cpsprogrammer.build_files(codeplug, prefix="", ...)`
     (see entry #114), written at the top level of its own output directory/zip rather than a
     bonus `"cpsprogrammer/"` subdirectory.** Explicitly requested: "Erzeuge für diesen Hersteller
     ausschließlich die Dateien im Format von CPSProgrammer" - and directly follows from the
     earlier abandoned attempt at a real native Hytera format (entry logged only as a dropped
     `TODO.md` wishlist item, no code was ever written): the real Hytera CPS exports available had
     no Zone/RadioID/ScanList data at all, and even the Digital Channel sheet had no contact/
     timeslot column, with no verified public spec to fall back on. CPSProgrammer sidesteps all of
     that - it's a generic, already-verified format, so it never needed a Hytera-specific CSV spec
     to begin with. `cpgen.py`'s own unconditional post-`build_codeplug()` `cpsprogrammer.
     build_files()` call (entry #114) is skipped for `codeplug.manufacturer == "Hytera"`, since
     `hytera.Hytera.build_codeplug()` already did the exact same thing itself, unprefixed - running
     it again would just duplicate every file a second time under a redundant prefix.

     Every `HyteraModel` capacity number is user-provided, not independently verified (see
     `AGENTS.md`'s own "never fabricate a device capacity number" rule) - `max_channels`/
     `max_zones`/`max_channels_per_zone` (1024/64/256) feed `Codeplug.generate_zones()`'s own
     zone-sizing directly, same as any other model; `max_tg_lists`/`max_contacts_per_tg_list`
     (32/64) are passed straight into `codeplug.build_receive_group_lists()`'s now-parameterized
     `max_members` argument (previously a fixed module constant, `codeplug.
     MAX_RECEIVE_GROUP_LIST_MEMBERS = 32` - AnyTone/OpenGD77 keep that as their own default,
     Hytera's own real per-list capacity is double it); `max_scan_lists`/`max_scan_list_channels`
     (32/32) reuse `cpgen._check_device_limits()`'s existing, already-manufacturer-generic
     (`getattr`/`codeplug.built_scan_lists`, no manufacturer gate) checks for free -
     `Hytera.build_codeplug()` populates `codeplug.built_scan_lists` itself via
     `cpsprogrammer.scan_zones()` (renamed from `_scan_zones` - now used by two callers) before
     that check runs, since Hytera has no manufacturer-specific scan-list builder of its own the
     way `anytone.build_scan_list_rows()` is. `channel_name()`/`channel_name_max_length`/
     `channel_name_allowed_chars` copy AnyTone's own naming convention verbatim as a reasonable
     default, NOT sourced from anything PD755-specific. `bands=("70cm",)` IS sourced, from that
     same earlier abandoned CPS-export attempt's own "Basic Information" sheet ("Frequency Range
     [MHz]: 400-470") - PD755 is UHF-only, no 2m, unlike every other model this project supports.

     **Roaming works differently for Hytera than AnyTone's own deduplicated-by-frequency
     RoamingChannel.CSV/RoamingZone.CSV mechanism** - explicitly requested: "zum Roaming werden
     die normalen Channels verwendet, keine speziellen Roamingchannels." New
     `cpsprogrammer.build_roam_rows_from_zones()` builds a roaming-flagged zone's own RoamList.csv
     entry from that SAME zone's regular member channels directly (identical structure to
     `build_zone_rows()`, just filtered to `zone.roaming_zone`) - `codeplug.roaming_channels`/
     `roaming_zones` (still populated by `Codeplug.generate_zones()`'s own manufacturer-agnostic
     core, which runs before any manufacturer is even chosen) are simply never read for Hytera.
     `cpsprogrammer.build_files()` gained a `roaming_from_zones: bool = False` parameter selecting
     between the two conventions - `hytera.py` passes `True`, the AnyTone/OpenGD77 bonus-
     subdirectory case keeps `False` (its own `build_roam_rows()`, unchanged). Correspondingly,
     `cpgen._check_device_limits()` gained a new, genuinely generic (`getattr(model,
     "max_channels_per_roaming_zone", None)`, no manufacturer gate needed - only `HyteraModel`
     defines that attribute at all) check against `zone.channels` directly for any
     `zone.roaming_zone` entry, alongside the pre-existing AnyTone-only `codeplug.roaming_zones`/
     `channel_indexes`-based one. The existing hard per-zone `max_channels_per_zone` check
     (previously gated `if codeplug.manufacturer == "Anytone"`, since OpenGD77 has its own CSV-
     write-time truncation safety net instead - see that check's own docstring) was extended to
     `("Anytone", "Hytera")`, since Hytera's own cpsprogrammer.py-based output has no such
     truncation safety net either.

     **A `listen_only` channel is now omitted entirely from every `cpsprogrammer.py`-rendered
     file** (`Channels.csv` and, transitively, every `Zone/ScanList/RoamList/RXGroups.csv`
     reference to it), not merely left transmit-configured - CPSProgrammer's own real `Channels.csv`
     header (verified in entry #114) has no TX-inhibit column of any kind, unlike AnyTone's
     explicit `"PTT Prohibit"`/OpenGD77's `"Rx Only"`, so omission is the only way this format can
     guarantee such a channel stays non-transmitting once imported - a real, safety-motivated
     behavioral divergence from both native formats worth knowing about (a license-free/SWL
     channel that's fully absent from a Hytera codeplug, rather than present-but-marked-receive-
     only the way it is for AnyTone/OpenGD77). This surfaced a real bug in `cpsprogrammer.
     scan_zones()`'s own fallback path (used by OpenGD77's bonus subdirectory too, not just
     Hytera): its FM-only member filter didn't ALSO exclude `listen_only` channels, so
     `codeplug.built_scan_lists`'s own member count (what `cpgen._check_device_limits()` checks
     `max_scan_list_channels` against) could overcount relative to what `build_scan_rows()` would
     actually render - fixed by adding `and not c.listen_only` to that filter. The pre-existing,
     generic `max_channels_per_zone`/new `max_channels_per_roaming_zone` checks still read
     `zone.channels` directly (unfiltered) rather than the post-omission rendered count, which can
     make them slightly over-conservative for a zone mixing `listen_only` and regular channels -
     accepted deliberately rather than entangling the manufacturer-agnostic `_check_device_limits()`
     with cpsprogrammer.py's own rendering decisions, since the failure direction is a safe one (an
     occasional unnecessary refusal, never a silent oversized pass).

     `HyteraConfig` also declares `default_contact_id`/`default_contact_name`/
     `aprs_digipeater_path`/`aprs_comment` fields that nothing in this module actually reads -
     needed only so `config.py`'s own `CpgenConfig.codeplugs()` (which unconditionally merges the
     global `"generic:"` settings block into every manufacturer's own backend config) doesn't raise
     a `TypeError` for a Hytera entry when that global block happens to be set.

     Verified directly: a synthetic `Codeplug` (`manufacturer="Hytera"`, one DMR channel, one FM
     channel, one `listen_only` FM channel, a roaming-flagged zone reusing the DMR channel) run
     through `hytera.Hytera(HyteraConfig(model="PD755", ...)).build_codeplug()` produces files at
     the top level (no `"cpsprogrammer/"` prefix) with the `listen_only` channel absent from
     `Channels.csv`/`ZoneList.csv`/`ScanList.csv` entirely, `RoamList.csv` referencing the DMR
     channel's own regular display name (not a synthetic roaming-channel name), and
     `built_scan_lists` correctly excluding the `listen_only` channel from its own member count;
     `cpgen._check_device_limits()` correctly refuses an oversized roaming zone against a test
     `HyteraModel`'s own `max_channels_per_roaming_zone`; `config.py`'s `CpgenConfig.codeplugs()`
     correctly resolves a `{"manufacturer": "Hytera", "model": "PD755"}` entry into a working
     `HyteraConfig`; the pre-existing AnyTone bonus-subdirectory `cpsprogrammer.build_files()` path
     was re-verified unaffected by the `scan_zones()` fix.

116. **`cpsprogrammer.py`'s ZoneList.csv/ScanList.csv/RoamList.csv/RXGroups.csv column
     counts are now fixed to the real target device's own declared per-list capacity, not
     dynamically sized to the widest list this particular codeplug's own data happened to
     build - superseding entry #114's own claim that a dynamic width was correct.** A real
     CPSProgrammer import against the dynamic-width output from entries #114/#115 failed outright:
     "Fatal Error: The selected CSV seems to be incompatible. Key or column [tg33] is missing."
     (RXGroups.csv) and a scanlist import that finished with "Scanlists written: 0". Re-examining
     the real sample files that entry #114 was built from: their own header-width VARIATION
     (`Ch1..Ch16` in one file, `Ch1..Ch32` in another) is per TARGET DEVICE, not per actual
     content - within any one real sample file, every row is the same, full width regardless of
     how few members it actually uses (trailing unused columns stay empty, `";;;;"`) - a detail
     entry #114 noted in passing ("Empty channels use zero-strings") without drawing the
     conclusion that the width itself has to be fixed, not content-derived. CPSProgrammer's own
     parser evidently expects a row's column count to already match whichever target device is
     currently selected in its own UI, not "as wide as this file's own content needs."

     `build_files()` gained three new required (no default) parameters -
     `max_zone_channels`/`max_scan_list_channels`/`max_roaming_zone_channels` - forcing every
     caller to supply its own real per-model capacity rather than risk silently falling back to
     the broken dynamic behavior. `hytera.py`'s own call site passes `HyteraModel`'s own
     `max_channels_per_zone`/`max_scan_list_channels`/`max_channels_per_roaming_zone` directly;
     `cpgen.py`'s bonus-subdirectory call site passes the source manufacturer's own
     `max_channels_per_zone` (present on every model) plus `getattr(model,
     "max_scan_list_channels"/"max_roaming_channels_per_zone", <AnyTone's own real number>)` -
     OpenGD77 has neither attribute at all (no native scan-list/roaming concept), so its own
     bonus-subdirectory files fall back to AnyTone's real numbers, a reasonable stand-in given
     CPSProgrammer's own supported targets were never tied to cpgen's "manufacturer" concept to
     begin with (see entry #114's own note that CPSProgrammer drives Anytone/Hytera/TYT/Retevis
     alike from the exact same generic CSVs). `_write_list_csv()` also gained an explicit
     `member_prefix` parameter (`"Ch"` vs. RXGroups.csv's own `"tg"`) rather than inferring it,
     and now builds its header from `width` directly instead of `rows[0].keys()`, so an empty
     list (e.g. no scan lists configured at all) still gets the full target-device-width header
     instead of shrinking to just the list-name column.

     Verified directly: a `HyteraModel(max_contacts_per_tg_list=64, max_channels_per_zone=256,
     max_scan_list_channels=32, max_channels_per_roaming_zone=32)` run through
     `hytera.Hytera.build_codeplug()` produces exactly 65/257/33/33-column headers (list-name
     column + declared width) for RXGroups/ZoneList/ScanList/RoamList.csv regardless of how many
     members any individual row actually has; the AnyTone bonus-subdirectory path re-verified
     against `AnytoneModel`'s own real 250/105/32 limits produces the matching 251/106/33-column
     headers.

117. **`config_gui.py` now lets "Hytera" be selected in the "Hersteller" dropdown** - entry #115 added the manufacturer to `cpgen.py`/`config.py` but never wired it into the GUI at all,
     so it existed only as a config-file-only manufacturer until "neuer Hersteller Hytera ist im
     Codeplug nicht auswählbar" pointed that out directly. `MANUFACTURERS` gained `"Hytera"`; a new
     `_hytera_models()` mirrors `_anytone_models()`/`_opengd77_models()`; `CodeplugWidget.
     _refresh_models()`/`_refresh_scan_list_capacity()` both gained a real `elif manufacturer ==
     "Hytera":` branch (`hytera.HYTERA_MODELS`, `model.max_scan_list_channels`) rather than falling
     into the existing `else` (which was OpenGD77's own "no such concept" branch - Hytera DOES have
     a real scan-list capacity, via `cpsprogrammer.py`'s own `ScanList.csv`, unlike OpenGD77). The
     APRS-talkgroups override panel is now hidden for Hytera too (`manufacturer not in
     ("OpenGD77", "Hytera")`, was just `!= "OpenGD77"`) - Hytera has no APRS output at all (see
     entry #115). `_oversized_device_models()` (the geo-zones table's own per-model capacity
     warning column) now also checks every `HyteraModel`. The scan-lists-supported toggle
     (`!= "OpenGD77"`) needed no change - Hytera already falls on the "supported" side of that one
     inequality check, correctly, since it does have real scan lists.

     Also fixed a related clarity gap surfaced while auditing every remaining `manufacturer ==`/
     `!=` branch in `config_gui.py`: the geo-zone editor's own "Roaming-Zone erzeugen" checkbox was
     still labeled `"(AnyTone RoamingZone.CSV)"` specifically, even though the underlying
     `roaming_zone` flag (`GeoZoneSpec`/`GeneratedZone`) has been manufacturer-agnostic all along
     (`Codeplug.generate_zones()`'s own core sets it regardless of which manufacturer eventually
     consumes it) and now feeds Hytera's own `RoamList.csv` too (entry #115) - relabeled to
     `"(AnyTone RoamingZone.CSV / Hytera RoamList.csv)"`. Deliberately NOT extended further this
     pass: the GUI's own live map/status-bar roaming statistics
     (`_build_view_snapshot()`-adjacent code reading `codeplug.roaming_zones`/
     `roaming_channels`/`roaming_zone_channel_max`) still only reflects AnyTone's own
     deduplicated-by-frequency roaming structures, which stay empty for a Hytera codeplug even
     when it has real roaming-flagged zones going into `RoamList.csv` - a real but separate,
     deeper preview-accuracy gap flagged to the user rather than silently addressed alongside a
     "make it selectable" request.

     Verified directly (live `QApplication`/`CodeplugWidget` instantiation, not just a syntax
     check): switching the manufacturer combo to `"Hytera"` populates the model combo with exactly
     `["PD755"]`, hides the APRS-talkgroups tab, and `_refresh_scan_list_capacity("PD755")` reports
     `(32, "PD755")`; `values()` round-trips `{"manufacturer": "Hytera", "model": "PD755"}`
     correctly, and `set_values()` restores the same combo state from a saved entry.

118. **A Hytera codeplug never gets the automatic alphabetical country/prefix ("#") zones,
     enforced in `cpgen.build_codeplug_channels()` itself, not just the GUI.** Explicitly
     requested, no reason given: "auf Hytera nie alphabetische Länder-Zonen generieren." The
     enforcement point is `build_codeplug_channels()` - right after the "no countries configured"
     early-return, before `codeplug.generate_zones(**codeplug.zone_filters)` runs -
     `codeplug.zone_filters["generate_country_zones"] = False` whenever
     `codeplug.manufacturer == "Hytera"`, unconditionally overriding whatever the config file (or
     a stray GUI override) says. This one function is shared by `cpgen.py`'s own `main()` AND
     `config_gui.py`'s live map/channel preview (`CodeplugChannelsMapPanel`/
     `CodeplugChannelsWorker` - see `ARCHITECTURE.md`), so a hand-edited
     `generate_country_zones: true` in a Hytera codeplug's own config, or a stale GUI override
     from before it was switched to Hytera, can't silently re-enable it either way - the GUI-side
     change below is a UX nicety on top, not the actual enforcement.

     `ZonesEditor` (used both by the global "Zonen (global)" tab and each codeplug's own local
     "Eigene Zonenfilter" override) gained `set_country_zones_supported(bool)`, mirroring
     `set_scan_lists_supported()`'s own established pattern exactly: hides
     `generate_country_zones_check`/`restrict_country_zones_check` and force-unchecks the first
     when disabled. `CodeplugWidget._refresh_models()` calls it with `manufacturer != "Hytera"` -
     only the LOCAL per-codeplug override, never the global tab (same reasoning
     `set_scan_lists_supported()` already documents: the global tab is manufacturer-agnostic,
     since an AnyTone codeplug in the same config file could still be inheriting from it even
     while a Hytera one overrides locally).

     Verified directly: calling `set_country_zones_supported(False)` unchecks
     `generate_country_zones_check` and hides both checkboxes (confirmed via a live, actually-
     `.show()`n `QApplication`/`CodeplugWidget`, with the zones-override section expanded and its
     own tab selected - `isVisible()` on a Qt widget reflects the WHOLE ancestor chain, so testing
     it against a hidden/inactive tab gives a false negative regardless of the code under test);
     switching back to `"Anytone"` restores both to visible. The `build_codeplug_channels()` -
     level enforcement was verified by mirroring its exact inserted code against a `Codeplug`
     seeded with `zone_filters={"generate_country_zones": True}` and confirming it flips to
     `False`.

119. **`hytera.HYTERA_MODELS` now has a VHF and a UHF variant per model line (`"PD755 VHF"`/
     `"PD755 UHF"`, plus new `"PD785 VHF"`/`"PD785 UHF"` and `"PD985 VHF"`/`"PD985 UHF"` lines) -
     no bare `"PD755"` entry any more.** Explicitly requested: "den Gerätetyp PD785 unterteilen in
     eine VHF und eine UHF Variante, diese Eigenschaft beim Gerätetyp speichern. Beim Generieren
     des Codeplugs dann nur Kanäle für die unterstützten Bänder generieren" - clarified via
     `AskUserQuestion` (the request named "PD785" specifically, a genuinely different Hytera model
     from the "PD755" this project had actually built so far - not a typo to just silently
     correct) to also cover PD755 and a new "PD985" line: "generate both in vhf anf uhf variants,
     als[o] create a 985 in both variants." A real PD-series portable is single-band hardware (no
     combined VHF+UHF SKU exists to model as one entry), so "this property" is just `HyteraModel`'s
     own pre-existing `bands` field (`bands=("2m",)` for VHF, the existing default `("70cm",)` for
     UHF) - no new field needed. "Only generate channels for the supported bands" was already true
     generically before this request (`codeplug._filter_repeaters()`/`_build_channels()` already
     drop any repeater whose band isn't in `model.bands`, for every manufacturer, not something
     Hytera-specific to add) - this entry just makes sure each variant's own `bands` tuple is
     actually a single real band instead of the old bare `"PD755"` entry's implicit UHF-only
     default covering the whole model line ambiguously.

     PD785/PD985's own capacity numbers (`max_channels`/`max_zones`/`max_channels_per_zone`/etc.)
     are NOT independently sourced - reusing PD755's own already-user-provided numbers verbatim
     (see entry #115), since none specific to PD785/PD985 were given this time either; flagged in
     `hytera.py`'s own module docstring as a stand-in, not a verified fact, consistent with
     `AGENTS.md`'s "never fabricate a device capacity number" rule (there was nothing left to
     fabricate here - PD755's own numbers are simply being reused, not invented fresh, but the
     docstring says so explicitly rather than implying they're PD785/PD985-confirmed).

     Verified directly: `HYTERA_MODELS` contains exactly six entries with the right `bands`
     (`("2m",)`/`("70cm",)`) split; `Codeplug.generate_zones()` run against one 2m and one
     70cm repeater with `HYTERA_MODELS["PD755 UHF"]` produces only the 70cm repeater's own channel
     (plus the UHF-band CALL/APRS synthetic channels); the same run with `"PD755 VHF"` instead
     produces the VHF-band synthetic channels and would keep only the 2m repeater; `config_gui.py`'s
     own model combo lists all six entries once "Hytera" is selected.

120. **A codeplug tab's own context menu gained "Nur diesen Codeplug erzeugen"**, generating
     just that one codeplug and jumping straight into a viewer scoped to only it - explicitly
     requested: "direkt in die Anzeige springen, in der Anzeige dann auch nur diesen Codeplug
     anzeigen." `cpgen.main()` gained an `only: str | None = None` parameter (matching each
     codeplug's own `"<callsign>-<device_id>"` name, the same format `CodeplugsEditor._tab_title()`/
     `current_names()` already use) - every OTHER configured codeplug is skipped outright (not
     fetched, not built, its own on-disk output untouched), not merely hidden from the result.
     Threaded straight through `GenerationWorker`/`GenerationDialog`, both of which already existed
     for the "generate everything" path (`MainWindow._generate_codeplugs()`) - reused rather than
     duplicated, since the only real difference is this one parameter and which directories the
     embedded viewer ends up showing afterward.

     `GenerationDialog._on_finished()` already embeds a `CodeplugViewerWidget` in place once
     generation finishes for the FULL run too ("direkt in die Anzeige springen" was already true
     generically, nothing new needed there) - the only piece missing was scoping which directories
     it shows: normally `_find_codeplug_dirs(output_dir)` sweeps every already-generated codeplug's
     own directory under `output_dir` (from ANY past run, not just this one) then prunes ones no
     longer in the config; with `only` set, it uses `[output_dir / only]` directly instead if that
     directory exists, skipping both the sweep and the prune - correct by construction, since
     `only` already came from the live, currently-open config's own tab list.

     `CodeplugsEditor` gained a new `generate_requested = Signal(str)`, emitted by the context
     menu with that tab's own `_tab_title()` name, connected directly to
     `MainWindow._generate_codeplugs` (now accepting `only: str | None = None` as its first
     parameter). This exposed a real, easy-to-miss Qt footgun: the two PRE-EXISTING
     `QAction.triggered.connect(self._generate_codeplugs)` connections (the "Codeplugs
     generieren" menu item and toolbar button) used to work by relying on `_generate_codeplugs`
     having zero extra parameters, so Qt silently dropped `triggered`'s own `checked: bool`
     argument; once it gained a parameter Qt COULD deliver that bool into, it would have started
     receiving `only=False` on every ordinary "generate everything" click - `False is not None`,
     so the new `only is not None` filter in `cpgen.main()` would have started matching zero
     codeplugs by name, silently breaking the main "generate everything" action entirely. Both
     call sites were rewritten as `lambda checked=False: self._generate_codeplugs()` to force
     `only` to its real default regardless of what `triggered` passes - `CodeplugsEditor.
     generate_requested`'s own connection is unaffected (a `Signal(str)` genuinely providing a
     name the slot should receive, not a spurious bool to discard).

     Verified directly: filtering a two-codeplug `CpgenConfig.codeplugs()` result by
     `f"{c.callsign}-{c.device_id}" == only` correctly isolates the second entry; a live
     `CodeplugsEditor`'s context-menu action correctly emits the clicked tab's own name (not
     whichever tab happens to be current); a live `MainWindow` wired end-to-end confirms
     `generate_requested.emit("DB9CR-HT2")` calls `_generate_codeplugs(only="DB9CR-HT2")`, while
     actually triggering the two pre-existing "Codeplugs generieren" `QAction`s both still call it
     with `only=None` (the lambda fix in effect, not the `checked` bool leaking through).

121. **`hytera.HyteraConfig.resolved_model()` now resolves a bare `"PD755"` to `"PD755 UHF"`
     before looking it up, instead of raising `HyteraError` outright** - real fallout from entry #119's VHF/UHF split: a codeplug saved (in the GUI or by hand) back when `"PD755"` was the
     only Hytera model name now fails generation with "Unknown Hytera model 'PD755'" the moment
     that entry shipped, since the bare name no longer exists in `HYTERA_MODELS` at all. New
     `_LEGACY_MODEL_ALIASES = {"PD755": "PD755 UHF"}` plus a small public `resolve_model_name()`
     function resolve it transparently - `"PD755 UHF"` specifically because that's what the name
     always meant in practice (the only variant that existed at the time, itself UHF-only per
     entry #115's own sourced `bands=("70cm",)`).

     This also fixed a related, easy-to-miss GUI bug: `CodeplugWidget.set_values()`'s own
     `self.model_combo.setCurrentText(model)` silently does nothing when `model` doesn't match any
     combo item (a bare `"PD755"` doesn't, once the split shipped) - the combo was left showing
     whichever item happened to be first alphabetically (`"PD755 UHF"`, coincidentally the exact
     right answer here, which is precisely what made the underlying bug so easy to miss: the GUI
     LOOKED correctly selected while the value actually stored on disk was still the stale,
     invalid `"PD755"`). `set_values()` now calls `hytera.resolve_model_name()` on a Hytera
     codeplug's own `model` value before handing it to `setCurrentText()`, so the combo's own
     selection is the TRUE resolved value, not a coincidental fallback - and since `values()`
     reads back `model_combo.currentText()` for serialization, the next save self-heals the
     stale `"PD755"` in the file to `"PD755 UHF"` without needing a one-off migration script.

     Verified directly: `HyteraConfig(model="PD755").resolved_model().name == "PD755 UHF"`; a
     genuinely unknown model (`"PD999"`) still raises `HyteraError` normally; a live
     `CodeplugWidget.set_values({"manufacturer": "Hytera", "model": "PD755", ...})` leaves the
     model combo showing `"PD755 UHF"` and `values()`'s own `"model"` key already reads back as
     `"PD755 UHF"`, not the stale input.

122. **Every receive-group/TG-list NAME is now capped at 16 characters, uniform across every
     manufacturer - `codeplug.RX_GROUP_REGIONAL`/`RX_GROUP_PINNED`/`RX_GROUP_PINNED_TS2`/
     `RX_GROUP_MANUAL` are now `"Brandmeister Reg"`/`"Brandmeister Pin"`/`"Brandmeister Pi2"`/
     `"Brandmeister man"` instead of their own full, readable labels (`RX_GROUP_DMRPLUS`, `"DMR+"`,
     was already short enough, unchanged).** Explicitly requested: "limitation rxgroup name length
     für alle devices 16 zeichen. ggf kürzen und Eindeutigkeit herstellen." New
     `codeplug._truncate_unique()` (same disambiguating-suffix idiom as
     `_dedupe_channel_names()`/`anytone.build_roaming_channel_rows()` elsewhere in this codebase,
     just returning a new list of strings instead of mutating `GeneratedChannel` objects in place)
     computes all five constants ONCE at module load, from their own full labels, truncating each
     to `MAX_RECEIVE_GROUP_LIST_NAME_LENGTH` (16) and appending a numeric suffix to any that would
     otherwise collide after truncation - `"Brandmeister Pinned"` and `"Brandmeister Pinned TS2"`
     both cut down to the identical `"Brandmeister Pin"`, so the second one processed
     (`RX_GROUP_PINNED_TS2`) gets bumped to `"Brandmeister Pi2"`.

     Critically, the CONSTANTS THEMSELVES had to become their own truncated values - not just the
     list's own name truncated separately inside `build_receive_group_lists()` while leaving
     `RX_GROUP_PINNED_TS2` etc. at their old, full values - since `anytone.py`/`opengd77.py`/
     `cpsprogrammer.py` all check membership like `RX_GROUP_PINNED_TS2 in receive_group_names`
     (the set of names `build_receive_group_lists()` actually returned) to decide what to write
     into a channel's own "Receive Group List"/"TG List"/"rxgroup2" column: if only the RETURNED
     list names were shortened while the constant a caller compares against stayed full-length,
     that check would always be `False` (the truncated name never equals the untruncated constant),
     silently breaking every channel's own RX-group reference across all three manufacturer
     modules at once. Making the constants themselves the already-truncated values means every
     existing consumer picks up the fix automatically through its existing import, with no changes
     needed in `anytone.py`/`opengd77.py`/`cpsprogrammer.py` beyond one docstring clarification
     (`anytone.build_receive_group_rows()`) pointing at the real, current values instead of the
     conceptual full names still used for readability in prose elsewhere.

     Verified directly: `RX_GROUP_REGIONAL`/`RX_GROUP_PINNED`/`RX_GROUP_PINNED_TS2`/
     `RX_GROUP_MANUAL` are all exactly 16 characters and mutually unique (`RX_GROUP_DMRPLUS` stays
     `"DMR+"`, unaffected); a full Hytera build's own `RXGroups.csv`/`Channels.csv` shows
     `"Brandmeister Pi2"` as both the list's own row name and the digital channel's own
     `rxgroup2` reference, correctly matching; the same cross-check against a full AnyTone build's
     own `ReceiveGroupCallList.CSV`/`Channel.CSV` confirms the "Receive Group List" column also
     reads `"Brandmeister Pi2"`, not the old, now-broken full-length name.

123. **OV zone names use the original Ortsverband name, while OV round-table channel names
     keep their compact Kfz-based label.** The two previously shared `channel_label()`, so a zone
     for Schwabach could inherit a short vehicle-registration label intended to conserve scarce
     channel-name space. A separate `ov_frequenzen.zone_label()` now returns `OV-<DOK>
     <Ortsverband>` from the source data; the existing device sanitizer remains the only place
     that transliterates and, where unavoidable, truncates it to the model's real limit. Both
     real OV zones and empty map-only OV entries use the same new label.

124. **OV round-table channel names now follow #123 and also use the original Ortsverband
     name.** The Kfz lookup and city-normalization table existed only to abbreviate these channel
     labels, so both were removed rather than retaining a second, hidden shortening policy.
     `channel_label()` now delegates to the same full `zone_label()` source label; the selected
     radio's existing sanitizer remains responsible for unavoidable length truncation.

125. **OV zone and round-table channel names use `-` as their unique one-character prefix,
     then concatenate DOK and Ortsverband without a space (for example
     `-B13SCHWABACH-ROTH`).** This deliberately reuses the established OV zone marker instead of
     spending three characters on `OV-`, and spends no character on a separator whose boundary
     is already clear from the fixed DOK format. `ov_frequenzen.OV_NAME_MARKER` is the shared
     source for both paths so their prefixes cannot drift or accidentally double up.

126. **Navigation immediately after a native Hytera CPS import is treated as an asynchronous
     readiness wait, not a three-click retry.** A real 58-contact import returned from its success
     dialog while CPS was still rebuilding the tree; all three old attempts landed before the Rx
     Group List editor could open, ending in the misleading “Record navigation bar not found”
     error. `_navigate_to_channel_resilient()` now retries once per second for about 15 seconds
     and verifies both the requested category's content dialog and the generic record-navigation
     bar. Checking the content dialog too prevents an unrelated editor left open from an earlier
     category from producing a false success merely because its navigation bar still exists.

127. **An Rx Group List orphan cleanup counts the already-read tree entries; it never calls
     `record_total()` before opening an editor.** The first attempted fix in #126 addressed a real
     post-import timing weakness but not this deterministic failure: when generated group names
     changed (in the reproduced run, four old `Brandmeister ...` aliases became `BM ...`), the
     orphan branch ran and immediately asked `_find_nav_bar()` for the record total even though no
     record had been opened yet. No amount of waiting can make a navigation bar appear in that
     state. `_sync_channel_category()` already has the complete `existing_names` tree snapshot,
     so `len(existing_names)` supplies the same safety check without depending on editor state;
     the deletion loop then opens each actual record before using navigation-bar controls.

128. **The resilient navigation retry includes `navigate_to_channel()` itself, not only the
     subsequent editor verification.** During the failed-import investigation, service correction
     requested index 13 while the unchanged old tree still contained only 13 entries;
     `navigate_to_channel()` raised before the old `try` block began, bypassing the retry entirely.
     The final root cause was the rejected import (#129), not a slowly growing tree, but keeping
     the call inside the retry closes the same real control-flow hole for a genuinely transient
     tree rebuild and makes the function match its existing retry contract.

129. **A Hytera Channel import is only successful if its final `CPS` dialog says so; the
     window title alone is not evidence.** The apparent “only overwrites existing slots” behavior
     was a misdiagnosis: direct inspection confirmed the workbook held all 59 digital/160 analog
     rows (`A1:N60`/`A1:AC161`), and the final dialog revealed that CPS rejected the entire import
     because Digital row 23 and Analog row 89 contained frequencies outside the PD755 UHF's own
     400–470 MHz range. `import_channel_list()` previously clicked OK on every `CPS`-titled dialog
     without reading its Static text, then incorrectly reported “XLS-Import fertig” and attempted
     service-field correction against the unchanged old tree. It now raises the complete CPS
     message whenever it contains `Fail`/`not valid`, stopping at the real cause.

130. **Hytera CPS Zone sync is a full, channel-dependent reconcile performed after Channel
     import and service-field correction.** The real PD755 editor stores mixed Digital/Analog
     members in one ordered Zone record and exposes two report-style ListViews rather than the
     Rx Group List editor's ListBoxes. CPS refuses both deleting its final Zone and removing a
     Zone's final member, so `sync_zones()` keeps one physical record, adds missing target members
     before removing stale ones, then uses Up to restore exact `ZoneList.csv` order. ZoneList's
     digital references are CPSProgrammer display names with a trailing receive-group hint; they
     are translated back to an unambiguous real Channel Alias before clicking. Confirmed live:
     56 digital and 103 analog PD755 UHF channels imported successfully, followed by all eight
     generated Zones with verified membership. The same run established that source band metadata
     alone is insufficient: two 145 MHz DMR rows were incorrectly labelled as supported and a
     zero-frequency row also survived. `HyteraModel.frequency_ranges_mhz` therefore records only
     the verified PD755 UHF export's 400--470 MHz range and is checked numerically during generation
     and again by automation for stale output; no unsourced VHF range is fabricated.

131. **A Hytera digital channel that's a member of a roaming-flagged zone now gets its own
     "Scan List/Roam List" combo and "Auto Start Roam" checkbox set during
     `correct_digital_channel_service_fields()`, alongside the pre-existing Rx Group List/Tx
     Contact Name fields.** Explicitly requested: "wenn auf hytera ein kanal mitglied einer
     roamingzone ist, dann setze diese roamingzone und aktiviere Roaming im Kanal." Confirmed live
     via two real screenshots from the project owner: the Digital Channel form's Scan List and Roam
     List are actually ONE combined ComboBox (not two separate fields, despite this module's own
     older "Scan List/Roam List" docstring phrasing), and "Auto Start Roam" is a separate checkbox
     that's greyed out/un-settable until a real Roam List is already chosen in that combo - so
     `set_digital_channel_fields()`/`correct_digital_channel_service_fields()` only ever touch the
     checkbox when a Roam List is also being written, and always write the combo first.
     `HyteraChannelValues` gained `roam_list: str | None` and `auto_start_roam: bool`.
     `load_channels_from_csv()`'s new `_load_roam_list_membership()` helper reads the already-
     generated `RoamList.csv` (built by `cpsprogrammer.build_roam_rows_from_zones()` - see #115) and
     maps each member's own on-radio display name back to its bare Channel Alias, the same
     unambiguous-prefix translation `load_zones_from_csv()` already does for `ZoneList.csv`; a
     channel absent from every Roam List keeps `roam_list=None`/`auto_start_roam=False` and is left
     untouched, matching this module's own "None = leave unset" convention elsewhere. This module's
     own Channels.csv-driven native XLS import still can't cover either field (confirmed by the
     project owner: "das musst du per klick im cps einstellen, das geht nicht per xls"), so both are
     set through the same live-clicking service-field correction pass as Rx Group List/Tx Contact
     Name, not the XLS round-trip.

132. **`sync_channels_via_import()` now skips the whole write_channel_roster()/
     import_channel_list() round trip when the just-exported current roster already matches the
     target roster on every XLS-covered field, and `correct_digital_channel_service_fields()` now
     writes only the specific service fields that are actually wrong per channel, plus verifies (but
     never tries to fix) the XLS-covered fields as a safety net.** Explicitly requested: "wenn die
     liste der kanalnamen schon korrekt ist, dann überspringe den import per xls. Beim manuellen
     durchklicken nur das klicken, was falsch ist. Dabei auch die Felder prüfen, die vom XLS-Import
     gefüllt werden." New `_read_exported_channel_rows()` reads export_channel_list()'s own
     just-produced file back into the same plain positional string-list shape
     `_build_digital_channel_xls_row()`/`_build_analog_channel_xls_row()` build for the target roster
     (normalizing numeric "Frequency [MHz]" cells to the same 6-decimal string, since openpyxl hands
     back int/float there rather than the exact string the builder writes) - equal to the target on
     both sheets means the live roster is already correct, so the function returns immediately
     without ever calling write_channel_roster()/import_channel_list(); any difference (including a
     formatting-normalization miss, which only costs an unnecessary but harmless reimport) falls
     through to the full write/import exactly as before. New `_xls_channel_fields_match()` checks
     Channel Alias/Color Code/both frequencies/Power Level/Rx Only (float-tolerant on frequency,
     since the live Edit control's own text isn't guaranteed to keep `_parse_channels_csv_rows()`'s
     exact decimal formatting) between a live-read record and its target; `correct_digital_channel_
     service_fields()` now fails a channel immediately on a mismatch there WITHOUT attempting any of
     its own 7 writes, since fixing an XLS-covered field here would mean touching Channel Alias -
     exactly the collision-deadlock risk the whole two-phase XLS-then-click design exists to avoid
     (see #129-ish "Single-Contact grid automation" section reasoning) - a mismatch means
     `sync_channels_via_import()` itself needs to be re-run for this position, not something this
     pass can paper over. For channels that pass that check but aren't `already_ok`, each of the
     7 fields (rx_group_list, tx_contact_name, the roam_list/auto_start_roam pair kept as one unit
     since changing the combo can reset the checkbox, slot_operation, pseudo_trunk_designated_tx,
     ip_multi_site_connect) is now compared against a running `known` state (the initial read, then
     each retry attempt's own post-navigate recheck) and only written when it actually differs,
     instead of unconditionally reissuing all 7 combo/checkbox writes whenever even one of them was
     wrong.

133. **`_read_exported_channel_rows()` (see #132) must copy its ".xls"-named export to a
     ".xlsx"-named temp file before handing it to openpyxl, exactly like `read_contact_roster()`
     already does - a real live run hit "openpyxl does not support the old .xls file format" because
     the first version skipped that dance and opened `export_path` directly.** Root cause: Hytera
     CPS's own "Export Conventional Channel" writes a real XLSX (ZIP/`PK\x03\x04`) file under a
     ".xls" extension (the same confirmed-live quirk `read_contact_roster()`'s own docstring already
     documented for the Contact export) - openpyxl refuses to open a path based on its own ".xls"
     extension regardless of the real content, so `_read_exported_channel_rows()` now does the same
     `shutil.copyfile(export_path, export_path.with_suffix(".xlsx"))` / load-from-the-copy /
     `finally: unlink` dance `read_contact_roster()`/`write_contact_roster()`/`write_channel_roster()`
     already use, rather than duplicating a second, subtly-different assumption about the same file
     format.

134. **`sync_contacts_via_import()` now skips write_contact_roster()/import_contact_list()
     entirely when the reconciled Contact roster it just computed is already identical to what
     export_contact_list() just read back.** Explicitly requested (alongside #132's Channel-side
     equivalent): "Prüf auch bei den Contacts, ob alles ok ist, bevor du neu importierst." Simpler
     than the Channel case: `read_contact_roster()` already returns a plain list of the frozen
     `HyteraContactRosterEntry` dataclass, and `build_reconciled_contact_rows()`'s own output
     (`new_rows`) is the exact same type/shape - so `new_rows == existing` is already a real,
     exact field-by-field list comparison with no format-normalization step needed at all. Skipping
     the import here isn't just a speed optimization: import_contact_list() unconditionally wipes
     every existing Rx Group List's own Members as a side effect (see this function's own docstring),
     so avoiding a no-op Contact import also avoids an unnecessary full Rx Group List rebuild
     immediately after. Returns `(talkgroup_count, 0, 0)` when skipped, matching "nothing was added
     or renamed this run" for a roster that needed no changes at all.

135. **Hytera Roam Lists are now programmed through their own real CPS category ("Conventional > Roam"), the same Alias + Available/Members two-list mechanism as Zone, run right after the
     Channel import but before the Digital Channel service-field correction pass.** Explicitly
     requested: "die roamingzonen (im menü unter Roam) wie die normalen zonen eintragen"; "und zwar
     bevor die Kanäle bearbeitet werden, damit die Roamingzonen schon da sind, wenn sie im Kanal
     gesetzt werden sollen"; "roam muss gemacht werden, bevor die channels bearbeitet werden. die
     zonen danach." Tree path CONFIRMED LIVE by the project owner: "`<model>` > Conventional > Roam" -
     a sibling of "Conventional > Zone", NOT under "DMR Services" alongside Rx Group List/Contact.
     New `_roam_tree_node()`/`roam_list_names()`/`navigate_to_roam_list()`/`_add_roam_list()`/
     `_roam_listviews()`/`set_roam_list_fields()`/`sync_roam_lists()` are direct structural mirrors
     of their Zone counterparts (`_zone_tree_node()` et al. - see #130) - only the tree category
     name changes and, per this module's own established "`<tree category name>` Alias" convention
     (Zone Alias/Rx Group List Alias/Channel Alias), the inferred (not yet independently
     live-confirmed) "Roam Alias" field label - flag for correction if the real form differs.
     `load_zones_from_csv()`/new `load_roam_lists_from_csv()` now share one `_load_named_channel_
     list_csv()` helper, since ZoneList.csv/RoamList.csv are cpsprogrammer.py's own identical
     generic "<ZoneList|RoamList>;Ch1;Ch2;..." shape (see cpsprogrammer.build_zone_rows()/
     build_roam_rows_from_zones()) - only the CSV filename and its own list-name column differ, and
     unlike ZoneList.csv (always written), a missing RoamList.csv (no roaming-flagged zones in this
     codeplug at all) means "no Roam Lists to program", not an error.

     `clear_and_fill_from_csv()`'s fixed step order gained Roam List between the Channel XLS import
     and `correct_digital_channel_service_fields()`: a Roam List's own members are references to
     already-existing Channel Aliases (exactly like a Zone's), so it can only run after Channel
     import, but the Digital Channel service-field pass's own "Scan List/Roam List" combo write
     (added in #131) needs a real, already-existing Roam List to select
     (`_set_combo_by_text()`'s own "needs to already exist" check) - the same reasoning
     Contact/Rx Group List already had to run before Digital Channel for their own referenced
     fields. Zone itself is unaffected, staying after the service-field correction pass as before.

136. **The Roam List editor's own Alias field is "Roam List Alias", not "Roam Alias".**
     Confirmed live via a real screenshot ("Roam List Alias: ROAM-BT-DL") right after #135 shipped
     with the inferred "`<tree category name>` Alias" guess ("Roam Alias") - this one field broke that
     otherwise-consistent convention (Zone Alias/Rx Group List Alias/...). `set_roam_list_fields()`
     and its own error message now use "Roam List Alias" exactly.

137. **Roam List programming is split into two passes around the Channel XLS import, not one - #135's single post-Channel-import pass had a genuine mutual dependency it couldn't satisfy
     alone.** Explicitly requested after a real live run hit it: "es gibt noch eine Race-Condition:
     in Roam kann man Kanäle erst hinzufügen, wenn sie angelegt sind, in Channels kann man die
     Roaming-List erst eintragen, wenn sie existiert. Daher Roam in zwei Phasen. Phase 1 vor den
     Channels: Alle Listen[aliase] anlegen. Dann Channels wie gehabt. Dann nochmal Roam und die
     Channels in die Listen [tun]." Neither ordering alone works: a Roam List's own Alias must
     already exist as a selectable combo item before `correct_digital_channel_service_fields()`'s
     "Scan List/Roam List" write can reference it, but a Roam List's own MEMBERS are references to
     already-existing Channel Aliases that don't exist until the Channel import has run.

     New `_set_roam_list_alias()` factors out just the Alias-writing half of `set_roam_list_fields()`
     (#135), used by both: new `sync_roam_list_aliases()` (Phase 1) runs right after
     `load_channels_from_csv()` but BEFORE the Channel XLS import, creating/renaming every target
     Roam List's own Alias with membership deliberately left untouched (empty) - channels don't
     exist yet at this point, so `set_roam_list_fields()`'s own Available/Members manipulation would
     just fail. `sync_roam_lists()` (Phase 2, unchanged from #135 otherwise) still runs after the
     Channel import as before, now purely to rebuild real membership since every target Alias
     already exists from Phase 1. `clear_and_fill_from_csv()`'s `available_channel_names`/
     `load_roam_lists_from_csv()` calls moved up to right after `load_channels_from_csv()` so both
     phases can share the same computed roam-list targets.

138. **`navigate_to_zone()`/`navigate_to_roam_list()` needed the same resilient retry
     `_navigate_to_channel_resilient()` already has for Channel/Contact/Rx Group List navigation -
     a real live run hit "No open 'Roam' record editor found - double-click a channel in the tree
     first" because Roam List Phase 2 (#137) navigates immediately after the Channel XLS import.**
     Root cause identical to `_navigate_to_channel_resilient()`'s own documented one: CPS rebuilds
     its tree asynchronously for a moment after an XLS import's own success dialog already closed,
     and a double-click landing in that window silently opens nothing - the old
     `navigate_to_zone()`/`navigate_to_roam_list()` each did exactly ONE click-then-verify attempt
     with a 5-second `_find_content_dialog()` poll, which just waits out that one dialog check
     rather than re-clicking, so it always failed once the click itself had landed on nothing. Both
     functions now retry the WHOLE click-then-verify cycle up to 15 times (1-second settle between
     attempts, 0.2-second `_find_content_dialog()` probe per attempt) - the identical shape
     `_navigate_to_channel_resilient()` already uses, just inlined directly into each function
     instead of one more layer of wrapping, since Zone/Roam navigate via their own tree-node
     getters (`_zone_tree_node()`/`_roam_tree_node()`) rather than `navigate_to_channel()`'s shared
     one. Zone sync (`sync_zones()`) had this exact same latent bug even before Roam List existed -
     it also runs right after an XLS-import-heavy step (the Digital Channel service-field
     correction pass) - so this fix covers both, not just the one actually reported live.

139. **The Roam List record editor's own "#32770" content dialog is titled "Roam List", not
     "Roam" - #135/#138's own `_find_content_dialog(main_hwnd, "Roam")` calls kept failing with "No
     open 'Roam' record editor found" even with the editor genuinely, visibly open live.** Root
     cause found by directly inspecting the live, already-open CPS window via a plain win32gui
     script (`EnumWindows`/`EnumChildWindows`/`GetWindowText` only - never
     `print_control_identifiers()`, which the module docstring already flags as crash-prone) rather
     than guessing again: the real dialog's own window text is "Roam List"
     (`hwnd=... text='Roam List' rect=(256, 121, 1920, 947)`), title bar showing
     "[ROAM-BT-Regional]" for the record actually open at the time. "Roam" is only the TREE
     category's own name (correctly confirmed live in #135) - unlike Zone, where the tree category
     and its content dialog happen to share the exact same title "Zone", Roam List's tree category
     ("Roam") and content dialog ("Roam List") DON'T match, so the "reuse the tree label as the
     dialog title" assumption that worked for Zone silently didn't generalize.
     `navigate_to_roam_list()`/`_set_roam_list_alias()`/`set_roam_list_fields()` now all use "Roam
     List" for `_find_content_dialog()`. Also confirmed live in the same session: the "Roam List
     Alias" field sits BELOW the Available/Members tables on the real form (Zone's own "Zone Alias"
     sits above them) - noted in `_set_roam_list_alias()`'s own docstring, but doesn't need a code
     change, since `_find_value_control()`'s label-to-the-right proximity search only cares about a
     label's own Y band, not its position relative to unrelated ListView controls.

140. **`_find_nav_bar()` could silently return a STALE nav bar left over from a previously-
     visited category instead of the current one's - `sync_roam_list_aliases()`'s Delete click
     (running right after Rx Group List sync) had no visible effect on the Roam List's own record
     count, because it was actually clicking the stale Rx Group List nav bar's own Delete button
     several categories away.** Root cause found by directly poking the live, already-open CPS
     window with plain win32gui scripts rather than guessing (the project owner invited this: "ja
     ist weg" confirmed a manual click on the real "red X" DID delete the record, proving the
     button itself was never the problem). `_find_nav_bar()`'s old, only behavior picked "the first
     visible, empty-titled #32770 dialog" - and TWO such dialogs existed simultaneously (Roam
     List's own real nav bar, plus Rx Group List's stale one, parked per the module docstring's own
     "hidden/inactive sibling pages" note, still `IsWindowVisible() == True`) - direct `GetParent()`
     inspection of both pairs confirmed a genuine content-dialog/nav-bar pair always share the exact
     same real parent hwnd, while the stale pair does not.

     `_find_nav_bar()` now takes an optional `content_hwnd` and, when given, only accepts a
     candidate sharing that parent - raising a clear error (rather than silently falling back) if
     none match. Threading that through required a `category_title: str | None = None` parameter on
     every function between a sync loop and `_find_nav_bar()` that didn't already have direct access
     to the content dialog: `_nav_button()`, `_click_nav_button()`, `delete_current_channel()`,
     `go_to_first_channel()`, `record_count_text()`, `record_total()` - each now looks up its own
     `_find_content_dialog(main_hwnd, category_title)` when given a title. Every call site across
     `delete_last_channels()`/`clear_all_channels()`/`sync_zones()`/`sync_roam_list_aliases()`/
     `sync_roam_lists()`/`_sync_channel_category()` now passes the category string it already had in
     scope (`category` where a parameter already existed, `"Zone"`/`"Roam List"` where hardcoded).
     `None` still falls back to the old ambiguous-but-harmless behavior for the few purely
     existence-checking callers (e.g. `_navigate_to_channel_resilient()`'s own post-navigation
     verification, which never reads a value off the nav bar it finds).

141. **Hytera receive-only channels use both the native Channel XLS column and a post-import
     UI checkbox repair.** `Channels_ListenOnly.csv` already preserves channels that the generic
     CPSProgrammer CSV must omit because that format cannot prohibit transmission, and Hytera's
     native workbook maps those rows to `Rx Only = Enable`. The live verification pass previously
     treated a mismatching Digital `Rx Only` value as an unrepairable XLS failure and did not
     recheck Analog Channels at all. `Rx Only` is safe to repair without rewriting Channel Alias,
     so Digital verification now includes it among the click-managed fields, while the new Analog
     pass validates all other XLS fields and writes only that checkbox. Both navigate away and
     read back the record with the existing retry policy before accepting the result; Alias,
     frequency, power, Color Code, and CTCSS remain read-only safety checks to avoid reviving the
     live Alias-collision deadlock described in #132.

142. **Hytera Roam Lists contain only normal BrandMeister DMR channels, even when their source
     zone also contains DMR+, another digital network, or FM.** The manufacturer-agnostic roaming
     builder already filters repeaters to BrandMeister, but Hytera deliberately bypasses its
     deduplicated roaming-channel output and references normal zone channels directly. That
     shortcut previously copied every zone member into `RoamList.csv`, producing references such
     as a DMR+ channel that Hytera CPS did not offer in the Roam editor's Available list.
     `build_roam_rows_from_zones()` now requires `mode == "DMR"` and
     `network == "BrandMeister"`; the Hytera capacity check counts the identical filtered subset
     so it neither rejects harmless normal-zone members nor permits an oversized real Roam List.

143. **Hytera Roam List membership is unordered.** Unlike a normal Zone or Rx Group List, only
     the presence of each roaming channel matters; forcing `RoamList.csv` order through the form's
     Up/Down buttons added work and produced false failures when CPS retained the same members in a
     different order. `set_roam_list_fields()` now only adds missing members, removes stale ones,
     and verifies set equality after normalizing CPS's `Selected` sentinel and display-only `+`
     suffix. Roam List Alias roster order remains significant for position-based record navigation
     and is unaffected by this decision.

144. **Channel roaming state is actively cleared when a channel is not a BrandMeister roaming
     member, and Roam ListView reads tolerate CPS's asynchronous row publication.** A `None` target
     previously skipped the write block entirely, leaving stale Roam List/Auto Start Roam settings
     on non-BrandMeister channels. Clearing must uncheck Auto Start Roam before selecting the
     combo's `None` item because that selection disables the checkbox. Separately, CPS can report
     an incremented ListView item count immediately after Add while `get_item(last_index)` still
     fails; bounded 100-ms retries read a coherent snapshot without hiding a persistent failure.

145. **`Rx Only` is exclusively XLS-owned for Hytera; #141's post-import Digital/Analog UI
     repair is removed.** The native Conventional Channel workbook reliably imports the checkbox
     for both channel types, so reading every Analog record solely to verify it adds substantial
     work without correcting a real failure. Digital records are still visited for fields absent
     from XLS, but `Rx Only` is neither compared nor clicked there. The pre-import exported-workbook
     comparison continues to include the `Rx Only` column, ensuring a no-op import is skipped only
     when the workbook-owned state already matches.

146. **Navigation-bar ownership uses the nearest non-main common ancestor, with exact-parent
     matching still preferred.** #140's immediate-parent rule correctly rejected stale category
     bars but proved too strict for the Zone editor, where CPS can nest the visible content and its
     visible navigation bar beneath separate sibling containers of the same active page. The new
     fallback scores candidates by combined ancestor distance, refuses ties, and never accepts a
     candidate sharing only the main window. Channel, Zone, and Roam navigation now verify against
     their just-found content dialog rather than accepting any visible nav bar.

147. **Digital ComboBox read-back uses selected-item messages, and XLS safety mismatches name
     the exact field and values.** `WM_GETTEXT` had already proved unreliable for the Roam List
     ComboBox and could similarly make Color Code or Power look different after a successful XLS
     import. `read_digital_channel_fields()` now consistently uses `_get_combo_text()` for those
     fields plus Slot Operation and Pseudo Trunk Designated TX. If Alias/frequency/XLS-owned combo
     state still genuinely differs, progress output includes `Ist`/`Soll` per field rather than the
     old four-field umbrella message.

148. **A matching Digital Channel Alias permits click-repair of Color Code, both frequencies,
     and Power Level instead of another full XLS import.** Those controls can be safely updated
     without touching Alias; the existing navigate-away/read-back retry verifies the commit and
     only writes fields that differ. Alias itself remains a hard positional guard because live
     renaming can collide with another record and deadlock CPS (#132). `Rx Only` also remains
     exclusively XLS-owned per #145.

149. **Editable Digital ComboBoxes use selected-item text with a visible-text fallback, and
     Roam member identity is case-insensitive across both moving ListViews.** Color Code returned
     an empty selected index for many visibly populated controls, so #147's selected-item-only read
     created false mismatches; `_get_combo_or_control_text()` retains the reliable selected-item
     path but falls back to `WM_GETTEXT`. CPS can also publish Available and Members at different
     times, so a missing Available entry is accepted if a fresh Members snapshot already contains
     the normalized Alias; a genuine failure now reports that snapshot.

150. **Digital `Rx Only` gets a UI safety check; Analog `Rx Only` remains XLS-only, refining #145.** Every Digital record must already be opened for service fields absent from the native
     workbook, so reading and repairing its checkbox adds negligible work and provides a useful
     second guard. Analog has no other post-import work; traversing every Analog record solely for
     this checkbox is still intentionally avoided. XLS remains the primary writer for both types.

151. **BrandMeister cluster zones and their derived roaming groups share the alias
     `~BMCL <cluster name without the word Region>`, and a complete existing Hytera zone Alias set
     is retained independent of order.** Both CSV records already originate from the same
     `GeneratedZone.name`, so naming is applied once before sanitizing/truncating for the target
     model. For CPS automation, Alias identity rather than tree position determines whether the
     roster is complete; when every target name exists exactly once, membership is reconciled in
     place. Full replacement remains necessary when names are missing, stale, or duplicated.

152. **Hytera Radio ID [Digital] and Radio Alias are written directly from the resolved Codeplug at
     the start of CPS synchronization.** The Actions widget already owns that exact generated
     Codeplug, so it passes `dmr_id` and the canonical `<callsign>-<device_id>` name explicitly
     rather than attempting to infer identity from channel/contact CSV content. Static settings
     pages use the same label-to-control lookup as record forms, but commit by navigating between
     `Conventional > Digital Common > Basic` and `Common > Setting`; both values are then reopened
     and verified before destructive list synchronization begins.

153. **An unchanged Hytera Roam List Alias must not be written again during Phase 2.** CPS
     can defer duplicate-Alias validation until the next Members action, where `The alias exist!`
     blocks Add/Remove and misleadingly looks like a member-selection failure. Phase 1 already
     guarantees the target Alias roster; Phase 2 now compares the visible Alias first and writes
     only a genuine difference. Add and Remove additionally inspect and report any CPS dialog
     immediately instead of reducing it to a generic unchanged-row-count error.

154. **Transient ListView row publication is a shared Hytera Zone/Roam behavior, not a
     Roam-only exception.** A real Zone run exposed `item_index = 4` immediately after CPS reported
     five rows, identical to the earlier Roam race. Both membership editors therefore use the same
     bounded retry reader. Its three-second window accounts for the large Available list being
     rebuilt after Channel XLS import even when the retained Zone itself was correct before that
     import; persistent unreadability still fails explicitly rather than silently accepting an
     incomplete member list.

155. **A Zone channel absent from Available is not an error if a fresh Members snapshot now
     contains it.** CPS rebuilds both ListViews independently after Channel import: a real run's
     first Members snapshot omitted `DBA0U-70BRANDMEI`, then Available also omitted it because CPS
     had already moved it into Members, visibly confirmed in the open form. Zone reconciliation
     now uses the same second Members check already established for Roam Lists; absence from both
     fresh views remains a hard, roster-reporting error.

156. **An unchanged Hytera Zone Alias is never written during retained-zone membership
     reconciliation.** The name-based preservation path deliberately opens an existing record with
     that exact Alias; assigning the same string again makes CPS raise `The alias exist!`, just as
     with Roam Lists in #153. New or genuinely renamed records retain the normal write-and-dialog-
     check path.

157. **A retained Zone/Roam Alias clears its Edit modified flag with Win32 message `0xB9`
     before membership actions.** Avoiding a fresh Alias write (#153/#156) is insufficient after a
     previous failed run already left the Edit dirty: the next Add triggers delayed duplicate
     validation anyway. The prior constant incorrectly assigned both `EM_GETMODIFY` and
     `EM_SETMODIFY` to `0xB8`; Win32 defines SET as `0xB9`. Correcting it makes both existing
     write-intent signaling and the new `SETMODIFY(FALSE)` recovery perform their documented jobs.

158. **#157's dirty-Alias explanation was disproved live: CPS can show `The alias exist!`
     after a Zone member Add even with an exact saved Alias and `EM_GETMODIFY == 0`, while the Add
     itself succeeds.** Direct inspection confirmed the target member present and the complete
     roster correct after the reported failure. Zone/Roam member actions therefore dismiss this
     specific delayed dialog, then judge success from the resulting Members state; only a matching
     successful state makes the warning harmless. The speculative `SETMODIFY(FALSE)` calls from #157 are removed, while the independently-correct Win32 `EM_SETMODIFY = 0xB9` constant remains.

159. **Zone/Roam member action success is Alias-presence based, never row-count-delta based.**
     The first #158 implementation still failed live when CPS asynchronously moved `DB0AU` into
     Members before the nominal Add's `before` count stabilized: the final roster was correct but
     did not equal `before + 1`. Add now succeeds when the target Alias is present afterward;
     Remove succeeds when it is absent. This is the actual requested invariant and is independent
     of when CPS publishes intermediate counts.

160. **A readable Hytera Members ListView is not necessarily semantically current.** The
     presence-based fix in #159 passed an isolated live Add/Remove test but still failed in the
     full post-import run: immediately after dismissing `The alias exist!`, the ListView was
     readable yet had not published the successfully-added Alias. Zone/Roam Add, Remove, and Zone
     Move now poll their requested semantic state for up to three seconds. This complements the
     row-read retry (#154): one handles invalid rows, the other valid-but-stale rosters.

161. **A retained Zone gets one reopen-and-reconcile retry after the specific false
     `The alias exist!` member-action failure.** Full live synchronization disproved that time
     alone is sufficient: after three seconds the open Members ListView still omitted `DB0AU`, but
     immediately reopening the Zone showed the Add had been saved and the complete target roster
     was correct. The retry is limited to the name-preserving path and this exact CPS message;
     every other error remains immediate, and a second failure after reopening remains fatal.

162. **The close warning explains dirty state using a unified YAML diff of the same two
     snapshots that `is_dirty()` compares.** This makes otherwise invisible normalization or form
     changes diagnosable without inventing a second definition of modified state. API tokens and
     keys are replaced with `<hidden>` in both sides before rendering, so the diagnostic cannot
     expose credentials on screen.

163. **A Codeplug DMR-ID combo's displayed selection and its explicit YAML override are
     separate state.** radioid.net lookup automatically selects the smallest registered ID because
     generation uses that same fallback, but an asynchronous display update must not mutate an
     untouched configuration. `dmr_id` is therefore collected only if it was loaded explicitly or
     the user activated a combo choice; a loaded value remains collectable from retained state
     while the combo temporarily contains its lookup placeholder.

164. **A static talkgroup returned by BrandMeister's per-device endpoint remains pinned even
     when BrandMeister's separate global talkgroup catalog has no name for it.** Device owners can
     configure IDs that are routable but absent from the naming registry, including a Radio ID used
     as a talkgroup. cpgen uses the decimal ID itself as the fallback name and warns once, listing
     every geo-zone repeater whose per-device response supplied that ID. The
     resolved pinned-name map is then reused by contact generation, receive-group classification,
     and default-talkgroup resolution instead of rerunning the same warning-producing lookup.

165. **A static BrandMeister TG absent from the global naming catalog is checked against
     radioid.net before falling back to its number.** BrandMeister explicitly permits a registered
     seven-digit Radio ID to be used as a talkgroup. Such an ID receives its registered callsign as
     the contact name; only an ID absent from both registries uses the numeric fallback and warning.

166. **Recent-contact collection queries every selected repeater and every distinct static
     TG separately, then unions the results.** BrandMeister Dashboard 2.0 exposes only a finite
     `searchHouse` result window (200 rows used here), not a date-range query. Combining busy
     wide-area TGs and quiet repeaters into one OR query would let the busiest source crowd the
     others out. Separate queries preserve each source's available history; cpgen then applies
     the requested 90-day cutoff, deduplicates SourceIDs, and admits only radioid.net-known users.

167. **Last-Heard RadioID resolution uses at most eight concurrent requests.** radioid.net's
     user endpoint resolves one DMR ID per request, so several hundred IDs took minutes when run
     serially. Eight workers substantially reduce that wall time without turning an opt-in codeplug
     generation into an unbounded request burst; each ID writes a distinct cache file. Once merged
     with manually configured contacts, the complete personal-contact list is sorted case-
     insensitively by display name and then DMR ID for deterministic output.

168. **`read_static_talkgroups` pins the union of configured-static and recently-active
     destinations.** A repeater can carry useful dynamic TG traffic that is absent from its current
     static configuration. For every opted-in geo-zone repeater, cpgen therefore adds each
     `DestinationID` present in its finite Last Heard window and no older than 90 days to the same
     pinned-name pipeline. The existing BrandMeister-catalog, RadioID-callsign, then numeric
     fallback policy applies unchanged, and the per-repeater source map keeps warnings actionable.

169. **Last Heard uses daily immutable snapshots and a rolling 90-day union.** The Dashboard
     API returns only a finite 200-row window, so replacing one cache file daily still loses quiet
     users and TGs whenever newer traffic crowds them out. cpgen performs at most one live query
     per local calendar day and repeater/TG filter, retains each result separately, prunes files
     outside the inclusive 90-day window, and deduplicates their union for generation. Even
     `force_refresh` cannot silently violate the daily limit; deleting today's run in Cache
     Management is the explicit retry mechanism. Cache Management also supports deleting every
     run for a selected repeater and deleting all Last Heard runs.

170. **Recent-contact collection expands locally active dynamic TGs globally.** A repeater's
     `ContextID` history identifies every `DestinationID` used there within the 90-day window,
     including dynamically activated TGs absent from its current static configuration. cpgen
     queries each such TG separately, exactly like a static TG, so registered users heard on that
     TG through other repeaters are also eligible contacts. Static and discovered-active TG sets
     are unioned first, preventing duplicate queries when a TG belongs to both.

171. **Radio Horizon reports a reciprocal terrain-aware link estimate, not a binary
     promise of coverage.** Bare-earth DEM data cannot model buildings, foliage, local noise,
     polarization, installation faults, or antenna patterns. The reusable model therefore
     combines free-space loss, 4/3-Earth curvature, Fresnel clearance, and the dominant
     single-knife-edge approximation, computes each transmit direction independently, and uses
     the worse direction as the mutual result. A transparent link-margin scale maps sensitivity
     to 0% and 20 dB reserve to 100%; the GUI states the omitted effects rather than presenting
     the percentage as measured field strength. Presets remain editable assumptions, with cable
     losses explicitly described as 430 MHz approximations. DMR/C4FM/D-Star use the configured
     receiver sensitivity itself as their per-direction digital-cliff threshold; the UI warns
     that zero positive margin still leaves such a nominally usable link vulnerable to fading.

172. **Radio Horizon chooses a known merged repeater rather than accepting an arbitrary
     repeater coordinate.** A manually entered endpoint and frequency can silently disagree
     with the actual repeater being evaluated. The tool therefore loads the same merged country
     lists as generation, admits only repeaters with coordinates and a valid output frequency,
     and derives coordinates, frequency, and band from that selection. Only the radio endpoint
     remains a map click/manual coordinate. The rendered profile shows effective terrain,
     line-of-sight, and first-Fresnel boundaries so the reported diffraction/clearance result is
     visually inspectable.

173. **Radio Horizon stores a radio-height preset and its resolved numeric height.** The
     calculation consumes only meters, while the GUI must preserve whether the user selected a
     handheld, mobile, fixed-station, or custom assumption. Saving both keeps the form stable
     across reloads without making the propagation model depend on UI labels. Manual numeric
     editing selects custom; defaults are 20 m for the repeater and handheld/2 m for the radio,
     with mobile/2 m and fixed/8 m available.

174. **Radio Horizon evaluates multiple terrain edges with recursive Deygout diffraction.**
     The former dominant-single-edge approximation could report a very large link margin even
     when several separate ridges obstructed the path, because every ridge except the strongest
     was discarded. The strongest edge is now evaluated first and its left and right sub-paths
     are recursively decomposed, adding every relevant secondary knife-edge loss. This preserves
     the prior result for a true single obstruction while giving irregular multi-ridge terrain a
     more conservative link budget. The model remains a bare-earth approximation rather than a
     coverage guarantee.

175. **The last Radio Horizon radio endpoint is local GUI state, not codeplug configuration.**
     It is a workstation convenience unrelated to generated radio contents, so latitude and
     longitude are stored in `window-state.ini`. Map clicks save immediately; completed manual
     edits and calculations do likewise. Reopening the tool restores both numeric fields and the
     map marker without making a portable YAML configuration machine-location-specific.

176. **Radio Horizon identifies its remembered repeater by callsign, output frequency, and
     coordinates.** Callsign alone is not unique across source records or installations, while a
     combo-box index changes whenever caches or sort order change. The composite identity is
     stored beside the remembered radio endpoint in `window-state.ini` and matched only after the
     asynchronous repeater list has loaded; if it disappeared, the normal first entry is used.

177. **Radio Horizon radio assumptions follow device-default inheritance.** Transmitter
     power, cable loss, antenna gain, receiver sensitivity, and antenna height describe the
     configured radio, not the application or repeater. They therefore live in a global
     `radiohorizon_device` block under Device Defaults, with an independently enabled block of
     the same name on each codeplug. The calculation dialog explicitly selects a codeplug and
     deep-merges its radio station fields onto the global values; Expert Mode off ignores the
     local override consistently with all other codeplug overrides. Legacy radio-side fields
     under the general `radiohorizon` block migrate in the GUI on the next save.

178. **OV zones use strict Voronoi membership without a boundary-distance expansion.** The
     former `ov_zone_buffer_km` setting made repeaters outside an OV's nearest-site territory
     members of several neighboring OV zones. That optional widening, its GUI control, and its
     geometry helper have been removed so an OV zone once again means exactly the repeaters
     assigned to that OV by the shared nearest-site partition. The config loader discards the
     obsolete key solely to keep existing YAML files loadable; it no longer affects generation.

179. **Zone-wide Radio Horizon selection separates geometric membership from modeled
     coverage additions.** A repeater physically inside a GEO or OV-Voronoi polygon is always a
     member and needs no propagation estimate. Only external codeplug candidates are ordered by
     projected distance to the polygon and tested, with a hard 100 km boundary-distance limit.
     The fixed acceptance rule is reciprocal FM quality of at least 50% at at least 10% of the
     deterministic 1 km support points. Because this can require many terrain profiles, the
     calculation reports incremental progress and stores only completed, content-addressed
     results whose key includes geometry, repeater inventory, radio assumptions, and algorithm
     constants; changing any of them causes a fresh calculation rather than a stale cache hit.

180. **A radioid.net HTTP 429 applies a process-wide two-hour circuit breaker without
     negative caching.** Parallel contact resolution creates many short-lived `Radioid`
     instances, so a per-instance flag would continue hammering the service. The shared client
     layer records one monotonic deadline checked before every uncached request. Positive cache
     records may still be read, including stale ones while blocked, but an uncached lookup
     returns no records and never writes that temporary result. Consequently IDs appear
     unresolvable for the remainder of the cooldown and become eligible for a real lookup again
     as soon as it expires.

181. **Radio-Horizon zone coverage is generation input, not merely a diagnostic list.**
     The first implementation calculated and cached correct external-repeater results but only
     displayed them inside its dialog, leaving `Codeplug.generate_zones()` on geometric members
     alone. The shared `build_codeplug_channels()` path now performs the calculation and passes
     per-GEO-name/per-OV-DOK additions explicitly into generation. This preserves strict zone
     polygons while allowing modeled coverage membership, keeps real generation and previews
     identical, and retains an accepted repeater when capacity handling drops its normal country
     pool for as long as that GEO/OV zone still needs it.

182. **Cache Radio-Horizon path loss, not a zone-membership decision.** Zone membership
     depends on user-configurable reciprocal quality, covered-area, maximum-distance, and radio
     link-budget assumptions. Caching the final roster makes those settings part of cache
     invalidation and duplicates work between overlapping GEO, OV, and Distrikt zones. The
     expensive invariant is terrain-derived attenuation for one repeater/support-point path, so
     that is cached by coordinates, frequency, antenna heights, and propagation-model version;
     membership and directional link budgets are deliberately recomputed on every run.

183. **Radio-Horizon zone-map state follows the calculation lifecycle.** A selected zone
     shows every repeater inside its configurable boundary-distance search area as unprocessed;
     only the completed selector result changes those markers to geometric member, reachable
     external, or rejected external. This keeps the map honest during long terrain runs and
     leaves markers neutral after a failure instead of presenting a partial roster as final.

184. **The geometric radio horizon is a cheap hard gate before terrain propagation.** The
     configured antenna heights and 4/3-effective Earth radius define whether an unobstructed
     path of the requested length is possible at all. If not, querying Copernicus DEM and
     running Fresnel/Deygout analysis cannot rescue it, so the shared model returns the requested
     0% quality and 200 dB total attenuation immediately. This gate lives in `radiohorizon.py`,
     not the zone caller, so point calculations and every zone type behave identically.

185. **A failed nearest support-point horizon check rejects the whole repeater.** Zone
     support points are processed in ascending distance from each external repeater. The
     geometric horizon depends only on the two configured heights, so when the nearest point is
     beyond it every remaining point is necessarily beyond it as well. Only the nearest 200 dB
     path is stored in the attenuation cache; writing identical assumed failures for every
     farther point would create cache files without performing or saving useful terrain work.

186. **Absolute DEM endpoint heights supersede the above-ground-only horizon gate in #184
     and refine #185's zone prefilter.** Mast/device heights alone make a mountain repeater look
     no higher than a valley installation. The shared point model therefore reads both endpoint
     elevations before its cheap gate. For a zone, the requested conservative combination uses
     the nearest support point's distance but the lowest support-point DEM elevation; the relay
     uses its own DEM elevation. Full intermediate profiles are still avoided after a failed
     gate, and path-cache algorithm version 4 prevents reuse of version 3's old 200 dB decisions.

187. **A repeater below the entire zone uses the grid maximum in the preliminary horizon
     gate.** The normal conservative reference remains the zone's minimum DEM support height.
     The explicit exception compares repeater ground elevation with that minimum and, only when
     the repeater is lower, substitutes the maximum grid elevation. Distance still comes from
     the nearest support point; this changes only the synthetic zone-side endpoint height.

188. **The external zone-candidate boundary distance is fixed at 350 km.** This supersedes #179's fixed 100 km and #182's configurable-distance design. Quality and covered area remain
     legitimate global/per-codeplug policy choices, but candidate discovery must consistently
     consider the same wide region. The setting and API parameter are removed; legacy YAML keys
     are discarded during config loading rather than breaking `generate_zones()` kwargs.

189. **The terrain-profile plot is a physical cross-section from N.N., not a floating data
     range.** Effective terrain remains in the propagation model's curved-Earth coordinate
     system so Fresnel intersections match the calculation, but it is filled as one brown body
     down to the zero-elevation baseline. The display reverses calculation order only at its
     single x-coordinate transform (radio left, repeater right), and draws each configured
     antenna from local endpoint ground to the corresponding line-of-sight endpoint. This keeps
     terrain, antenna heights, sightline, and transparent Fresnel overlay in one coordinate
     system and prevents visually plausible but mathematically mismatched layers.

190. **DMR roaming eligibility is decided once from a concrete generated channel.** A
     channel is eligible only when its mode is DMR and its network is exactly BrandMeister;
     AnyTone's frequency/color-code roaming builder and Hytera's regular-channel RoamList
     renderer both call `codeplug.is_roaming_channel()`. Testing only the merged repeater's
     network set is too broad because one physical relay can expose separate BrandMeister and
     DMR+ channel representations. Such a relay remains eligible through its BrandMeister
     channel, but its DMR+ channel, every DMR+-only relay, other networks, and FM never authorize
     roaming. This supersedes #142's Hytera-local predicate without changing its policy.

191. **Radio Horizon owns two symmetric, codeplug-resolved endpoint profiles.** Global radio
     defaults remain in `radiohorizon_device`; global repeater defaults remain in
     `radiohorizon`, while a codeplug may now override them through `radiohorizon_device` and
     `radiohorizon_repeater` respectively. The dialog resolves both blocks on startup and every
     codeplug change, and places transient editors on the matching left/right sides of the
     terrain plot. This keeps the picture's endpoint semantics visible and prevents a codeplug
     switch from retaining either endpoint's previous assumptions.

192. **FM and digital interpretation belong inside the terrain plot as its legend.** The
     former fixed information block duplicated space above the Radio Horizon controls and
     visually separated the scale from the result it explains. `TerrainProfileWidget` now owns
     a reserved header containing the complete FM link-margin mapping and both live endpoint
     sensitivity values. Reserving plot space, rather than simply painting over the graph, keeps
     terrain and Fresnel geometry readable at every supported widget size.

193. **Zone-result and path-loss cache hits are distinct metrics.** A fresh zone decision
     whose every attenuation value was cached is still a zone-result miss; previously the shared
     `cache_hit` flag incorrectly called it a hit. `ZoneRepeaterResult.cache_hit` now means only
     that the complete reachability roster was loaded, while cached/calculated link counters
     measure attenuation reuse. CLI and GUI logs expose both ratios with numerator/denominator;
     candidate progress carries frequency to distinguish legitimate same-callsign records.

194. **Zone coverage parallelizes by repeater with a bounded thread pool.** Repeater paths
     are independent and NumPy-heavy, so concurrent candidate evaluation reduces wall time
     without changing link math. Worker count is the smaller of candidate count, eight, and one
     less than the logical CPU count (minimum one): this leaves the GUI responsive and bounds
     simultaneous profile memory. Results are consumed in nearest-boundary order for deterministic
     logs and output. A synchronized adapter serializes elevation-source calls because
     `CopernicusDem` mutates an in-memory decoded-tile LRU; the remaining calculation runs in
     parallel, and each worker owns a distinct per-repeater path-loss cache file.

195. **Coverage calculation never performs legacy cache housekeeping.** Scanning thousands
     of path-loss files before evaluating a zone adds startup latency unrelated to the requested
     calculation. Cache readers already reject incompatible formats, so obsolete per-support-point
     files are left untouched and may be removed by manually clearing the cache.

196. **Device RF eligibility is decided before coverage work as well as channel creation.**
     `repeater_supported_by_model()` centralizes the model's declared bands and any explicit
     frequency ranges. Both `_build_channels()` and codeplug-generation coverage candidates use
     it, so a repeater that the radio cannot tune never causes terrain calculations or cache
     lookups merely to be discarded later during channel construction.

197. **Coverage support locations use global H3 resolution-8 cell IDs.** Zone-local
     projected grids made nominally identical terrain points differ with polygon origin and
     floating-point rounding, preventing reliable cross-zone and cross-machine cache reuse. H3
     provides a canonical worldwide integer identity; path-loss cache entries therefore use the
     cell ID and calculate at its center. Resolution 8 averages about 0.737 km² per hexagon,
     close to the former 1 km² sampling target. Overlapping boundary cells are clipped against
     the zone and weighted by intersection area, so acceptance measures covered area rather than
     unequal cell count. This supersedes #182's zone-local one-kilometre support grid and requires
     new path-loss algorithm and whole-zone result cache versions.

198. **Both path endpoints and all cache-relevant heights are canonical.** A repeater path
     uses the center of its resolution-8 H3 cell, enabling reuse for equivalent positions, while
     its Copernicus ground height is deliberately sampled at the exact reported relay coordinate
     and injected as the endpoint height. `GeoPoint`, resolved zone assumptions, and cache-key
     height fields normalize metres to integer millimetres; GUI/config boundaries continue to
     use metres. This removes architecture-dependent floating height identities without losing
     the real site's terrain elevation. Radio Horizon attenuation and whole-zone membership
     caches remain separate and therefore receive separate explicit invalidation controls.

199. **Radio antenna height is a closed operational preset, not free numeric input.** The
     allowed choices are handheld/mobile 2 m, balcony 4 m, roof 8 m, and mast
     10/15/20/30/40 m. This removes arbitrary height identities from coverage/cache generation
     while keeping the repeater height independently editable. Legacy `fixed` maps to roof and
     other custom values to the nearest available preset; both preset key and resolved metre
     value remain saved. This supersedes #173's fixed-station/custom radio-height UI.

200. **Radio Horizon bulk precomputation writes the production cache directly.** The
     standalone CLI delegates link calculation and cache keys to `radiohorizon_zones.py` rather
     than maintaining an export/import format. DOK mode uses the real OV Voronoi H3 cells and
     repeaters whose maximum-preset unobstructed horizon intersects them; repeater/country modes use all resolution-8 centers
     inside the height-only unobstructed horizon. Equal-height presets share cache work. Worker
     count is bounded by both logical CPUs and currently available RAM, while per-worker DEM
     instances avoid serializing their mutable tile LRUs. Per-cache-path merge locks preserve
     results when colocated same-frequency repeaters are processed concurrently.

201. **Antenna-height presets are configuration data but retain canonical defaults.** The
     global `radiohorizon.radio_antenna_height_presets_m` mapping is the sole configured source
     for GUI choices, ordinary zone coverage, and bulk precomputation. Configurations that
     predate the field receive the unchanged built-in defaults and acquire them on their next
     GUI save. Customization remains technically possible, but the example discourages it
     because path-loss keys contain the resolved millimetre height: changing a height prevents
     reuse of prepared cache entries and can move expensive terrain work into generation.

202. **Every attenuation path shares one propagation function and one reusable evaluator.**
     GUI terrain profiles use `radiohorizon.calculate()` directly because they need the complete
     sample/profile result. Zone coverage, ordinary codeplug generation, and the precompute CLI
     all use `radiohorizon_zones.RepeaterPathLossEvaluator`, which centralizes H3 endpoint
     canonicalization, exact-site ground lookup, millimetre heights, cache construction, and
     flush behavior. Its scalar cache operation delegates every miss to that same
     `radiohorizon.calculate()`. The command-line tool therefore cannot drift to a separate
     formula, endpoint normalization, frequency key, or cache format.

203. **Zone coverage uses conservative analytical rejection and band-centre cache identity.**
     Detailed DEM profiles are necessary only where a link could still satisfy the requested
     reciprocal quality. After the existing nearest-point horizon gate, one vectorized pass uses
     each H3 cell's endpoint height and free-space loss to compute an upper bound on qualifying
     area; diffraction can only worsen that bound, so rejecting an insufficient candidate is
     exact, not heuristic. Propagation/cache frequency is the midpoint of the frequency's
     canonical amateur band: channel-level differences add cache fragmentation while changing
     free-space loss by only a fraction of a decibel on supported VHF/UHF bands. The algorithm
     version changes so old exact-frequency entries cannot mix with this identity. Zone support
     elevations use the DEM batch API, and non-visual calculations omit profile objects.

204. **The shared Deygout kernel is JIT-compiled instead of copied into worker processes.**
     Profiling identified recursive multiple-knife-edge diffraction as the remaining CPU-bound
     Python/GIL bottleneck for candidates that must examine most zone cells. NumPy vectorization
     and Windows process-pool prototypes increased runtime through temporary-array, startup, and
     serialization costs. Numba compiles the existing shared function and releases the GIL, so
     the established low-priority thread pool can use multiple cores without another propagation
     implementation or process protocol. A representative identical-function benchmark measured
     32x single-worker and 57x 15-worker kernel throughput; Numba is therefore a standard runtime
     dependency, with the undecorated function retained only as an installation fallback.

205. **Performance instrumentation travels through the shared production propagation path.**
     Optimization decisions must distinguish terrain access, compiled diffraction, array
     geometry, cache lookup, candidate filtering, and scheduler utilization rather than infer a
     bottleneck from Task Manager CPU graphs. `radiohorizon.calculate()` therefore accepts an
     optional accumulator used by the zone selector; absent it, ordinary GUI calculations pay
     only one null check per phase. H3 preparation and candidate discovery remain separately
     timed at the selector level because they occur outside point-to-point propagation.

206. **Zone terrain coverage uses adaptive H3 resolution 7-to-8 sampling.** Evaluating
     every resolution-8 support center dominates cold-cache generation, while changing the
     entire zone permanently to resolution 7 would discard too much spatial detail. Each
     resolution-7 parent center therefore represents stable links at least 10 quality points
     away from the configured threshold; only its transition band is expanded to the existing
     resolution-8 children. Child areas remain the acceptance weights, so clipped zone
     boundaries retain their resolution-8 geometry. This is an explicit bounded approximation:
     terrain can vary inside a coarse cell, but the refinement band concentrates detailed work
     where the modeled link is closest to changing classification.

207. **Vectorize terrain-profile rounding without changing the propagation model.**
     The geometry phase previously called two Python conversion functions for every DEM
     sample, adding GIL-bound work to each uncached link. NumPy now performs the same
     multiply-by-1000, ties-to-even rounding, and divide-by-1000 sequence in bulk. NaN,
     infinity, and multiplication overflow retain the scalar conversion's exceptions.
     Rounding boundary checks and complete link comparisons preserve existing results, so
     the attenuation cache needs no version change. Interior profile heights are not cache
     keys: their rounding preserves the current model, rather than being necessary for key
     identity. Removing that rounding would be a separate model change requiring cache
     versioning. Worker phase timings include scheduling/GIL waits and must not be read as
     CPU utilization.

208. **Interior DEM samples retain source precision, superseding profile rounding in #207.**
     Only endpoint and antenna heights participate in canonical cache inputs. Rounding every
     interior sample is unnecessary for key stability and adds array passes even after
     vectorization. The shared propagation calculation now uses finite DEM samples directly;
     endpoint normalization and missing/nonfinite sample rejection remain. A 120-link
     synthetic comparison measured at most 0.00037 dB diffraction difference, with no observed
     line-of-sight or 50% quality classification changes; this does not guarantee unchanged
     classification at all thresholds. ALGORITHM_VERSION is therefore 7, changing both
     attenuation and zone-result identities and rejecting older bundled or writable path-loss
     entries. DEM tile caches are unaffected. A five-run alternating benchmark measured about
     4% lower median link runtime than vectorized rounding; live-zone speedup is unverified.

209. **DEM batch sampling uses array operations across each tile's points.**
     The previous batch API still grouped every point, calculated every pixel index, and
     copied every result in Python. It now sorts floored coordinate pairs into tile groups,
     computes clipped row/column arrays, and scatters valid elevations into original order.
     Pixel values convert to float64 before nodata comparison to match scalar float(pixel),
     including float32 rasters with non-representable nodata metadata. Edge clamping, missing
     tiles, and returned Python float/None values are preserved. Synthetic checks compared
     10,120 points with both prior batch and scalar lookup, also under 15 concurrent readers.
     Longer cached-tile profiles benefit most; NumPy setup can slightly penalize short profiles.
     The model and cache versions are unchanged because sampled elevations are unchanged.

210. **Share active DEM loads with per-instance, per-tile futures.**
     The previous double-checked LRU insertion avoided retaining duplicate arrays but still
     allowed workers to download/decode the same tile concurrently, including writes to its
     shared partial-download path. One owner now performs I/O while other callers await its
     future outside the cache lock. Different tiles remain parallel. The future also retains
     the result for waiters after LRU eviction and broadcasts failures; completed entries are
     removed so later requests can retry. Tile invalidation waits for an active owner before
     removing files and decoded data, preventing a late result from undoing refresh. This
     coordination covers workers sharing one CopernicusDem instance, not separate instances
     or processes. Offline tests covered 15 same-tile readers, independent-tile overlap,
     immediate eviction, failure propagation/retry, missing markers, and concurrent refresh.

211. **Terrain path-loss precompute gets an optional Rust core; H3/Voronoi/config/live-API
     logic all stays in Python.** DEM sampling and Deygout diffraction dominate precompute
     wall-clock time; H3/Voronoi zone geometry and live repeater APIs are comparatively cheap
     and already correct/tested in Python. `rust/radiohorizon_precompute` (workspace also
     containing `rust/copernicus_dem`, a from-scratch DEM tile reader) therefore ports only
     `radiohorizon.calculate()`'s free-space-loss/diffraction math and DEM sampling; it receives
     a JSON handoff of already-resolved coordinates and H3 index strings and knows nothing about
     H3, Voronoi, or band tables itself. The pure-Rust `tiff` crate decodes Copernicus DEM's
     floating-point TIFF predictor natively - no GDAL dependency needed, confirmed via a throwaway
     feasibility probe before committing to the port. Cache-key hashing and the on-disk cache file
     format are byte-compatible with the existing Python implementation, verified against real
     reference values, not assumed: identical sha256 digests for identical inputs, and path-loss
     values matching a real `radiohorizon.calculate()` call to within 1e-6 dB. `radiohorizon_precompute.py`
     gained `--rust`/`_run_jobs_rust()` for the maintainer's own `scripts/precompute_preload_cache.py`
     build; the Rust binary is optional at both build and run time - its absence just means the
     existing pure-Python path runs, same as before this decision.

212. **Candidate-cell selection for the Rust cache prewarm is not a second implementation of
     `_evaluate_candidate_inner()`'s own two gates - it calls the same one.** An initial version of
     the live-zone Rust prewarm (see #211) hand-reimplemented `_evaluate_candidate_inner()`'s
     gate 1 (nearest-cell-vs-single-reference-elevation horizon check) and gate 2 (per-cell
     free-space-loss-vs-link-budget bound) to decide what to prewarm. Confirmed live on real DOK
     zones, this repeatedly drifted out of sync as subtleties surfaced one at a time: missing
     gate 1 entirely (real cache-hit rate ~1%), then using the repeater's raw position instead of
     its H3-snapped one for distance math (~29%), then missing that the adaptive evaluation's
     coarse H3 resolution-7 cells are a third, separately-cached step neither gate replicates.
     `radiohorizon_zones._plan_candidate_cells()` now holds this whole decision (purely from
     geometry/link-budget thresholds, never an actual path-loss calculation) as the single
     function both `_evaluate_candidate_inner()` and the new `_prewarm_via_rust()` call, so the
     two can never again independently disagree about what a candidate needs. `_prewarm_via_rust()`
     also mirrors the real loop's coarse-then-fine adaptive shape with two Rust invocations
     (coarse cells first, then only the fine children of whichever coarse cells come back
     "undecided" after reading stage 1's results back) instead of computing every fine cell
     unconditionally. Verified against a real DOK zone (A02 Bruchsal): 100% cache-hit rate
     (20438/20438, 0 newly calculated) on the live evaluation immediately following the prewarm,
     versus ~1% before this fix - DEM/Deygout/geometry time in the zone's own performance profile
     dropped to 0.0s/0% correspondingly. A long-running GUI process must be restarted to pick up
     this fix - Python does not hot-reload already-imported modules.

213. **The zone-type UI label is "DOK", never "OV", everywhere it names the Voronoi-zone
     feature.** `config_gui.py` had both spellings live at once: internal names already said
     "dok" (`dok_zones_box`, `is_dok_voronoi`, `coverage_for_dok_zones_check`) while several
     user-facing strings (the "Kanäle anzeigen" filter checkbox, two GroupBox titles, a
     zone-list section header, two warning messages in `anytone.py`/`cpgen.py`) still said "OV" -
     a leftover from before the codebase settled on "DOK" as the zone-type abbreviation
     throughout. Fixed every confirmed zone-type-label occurrence. Left alone every place "OV"
     correctly means the real-world Ortsverband entity (distinct from "DOK", its code) or the
     unrelated `ov_frequenzen.py`/"OV-Frequenzen" round-table-channel feature - e.g. "Zeigt jedes
     bekannte OV als eigene, anklickbare Voronoi-Zelle - Klick wählt genau dieses DOK aus"
     deliberately keeps both words, since it's naming the club and its code in the same sentence.

214. **The live Rust-prewarm candidate-planning loop, and both Rust's and Python's own
     progress reporters, must never go silent for a real stretch of wall-clock time.** A GEO
     zone's own candidate list (not filtered as tightly as a DOK zone's own maximum-horizon
     check) can run well past a thousand repeaters; planning each one's prewarm job needs a real
     DEM elevation lookup, so this loop alone measured minutes on a real machine with zero
     progress output - confirmed live, indistinguishable from a hang. `_prewarm_via_rust()` now
     reports an initial "N Kandidaten vorbereitet" line plus `_time_gated()`-throttled progress
     during that loop, matching the wall-clock-cadence hard rule (see AGENTS.md) already applied
     elsewhere. Separately, both the Rust and Python progress reporters computed their displayed
     rate from only the last ~1-second interval - confirmed live to swing several-fold under real
     parallel-worker load (thread scheduling jitter, a burst of cache hits vs. a burst of full
     DEM/diffraction work), making the reported ETA jump distractingly. Both now smooth that rate
     with an exponential moving average (factor 0.25, kept identical in both implementations so
     they behave the same way regardless of which one is running).

215. **The Rust-prewarm planning loop isolates each candidate's own failure, matching the
     real per-candidate loop's own fault tolerance.** Confirmed live on a wide, multi-country GEO
     zone (1742 candidates spanning several countries): one candidate's `elevations.elevation()`
     call throwing (a network hiccup fetching a not-yet-cached DEM tile, in territory a
     tighter-filtered DOK zone's own candidate list rarely reaches) silently aborted planning for
     every remaining candidate in the list, since the loop had no per-candidate try/except of its
     own - only one outer try/except around the whole function. The real per-candidate
     `ThreadPoolExecutor` loop already tolerates exactly this (each future's exception is caught
     independently in `as_completed`); the sequential planning loop now does too, reporting and
     skipping just that one candidate instead of losing prewarm coverage for everything after it
     in iteration order.

216. **The Rust-prewarm candidate-planning loop is parallelized; both progress reporters
     report a cumulative average rate, never a windowed one.** Confirmed live: a wide,
     multi-country GEO zone's planning loop (one `elevations.elevation()` DEM lookup per
     candidate, well over a thousand candidates) was a plain sequential `for` loop - each
     candidate's tile fetch waited for the previous one even though different candidates
     typically need different, independent tiles, and `copernicus_dem.CopernicusDem` is
     explicitly designed to let many threads download/decode different tiles concurrently (see
     its own docstring). Now uses the same `ThreadPoolExecutor`/`_coverage_worker_count()`
     pattern (64 MiB/worker override) `_evaluate_candidate_inner()`'s own pool already uses,
     sharing one `CopernicusDem` instance. Rust was deliberately not the fix here: the cost is
     network-bound (fetching a not-yet-cached tile), not CPU-bound, and moving this planning
     step to Rust would also drag H3 into it (see #211 on deliberately keeping H3 out of Rust).
     Separately, #214's exponential-moving-average rate smoothing still visibly swung several-
     fold under real parallel load, confirmed live - both Rust's and Python's progress reporters
     now use the cumulative average (`done / elapsed since start`) instead, superseding #214's
     own EMA: its divisor only grows, so it can only move smoothly toward the true rate, never
     swing back and forth, at the cost of reacting slower to a genuine sustained rate change
     (e.g. DEM tiles warming up).

217. **Rust prewarm subprocesses are tracked per Python thread and killed on window-close/
     build-supersede, plus (Windows) auto-killed if the whole app dies via a Windows Job Object.**
     Confirmed live: the user ends the GUI process via Task Manager "End Task" (not a graceful
     close) while a build's own Rust prewarm subprocess is still running. `subprocess.Popen`
     does not link a child's lifetime to its parent's on Windows at all, so that subprocess kept
     running fully orphaned, independently writing to the same on-disk path-loss cache files a
     later, unrelated run then also wrote to concurrently - two processes read-merge-writing the
     same file with no cross-process lock can lose either one's own values (cache.rs's own
     CACHE_WRITE_LOCK only guards concurrent writers within one process). Two independent fixes,
     covering different failure modes: - `radiohorizon_precompute.kill_rust_processes_for_thread()` terminates every Rust
     subprocess a given Python thread (`threading.get_ident()`, not a Qt thread handle)
     currently has running; `config_gui.py` calls it both when `_start_worker()` supersedes an
     older still-running build and when `_ChannelCalculationLogDialog.closeEvent()` fires
     before the build it belongs to finished - covers a graceful close/new-build-supersedes-
     old-one on every platform. The underlying Python worker thread itself is still never
     hard-killed (unchanged from the existing QThread.terminate()-segfault policy) - only its
     Rust subprocess, which has no such risk. - `_assign_to_windows_job_object()` (Windows only, no-op elsewhere or if pywin32 is
     missing) assigns every spawned Rust subprocess to one shared Win32 Job Object configured
     with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, so Windows itself kills it the moment this
     process's own last handle to the job closes - which happens on ANY exit of this process,
     including TerminateProcess from Task Manager, closing the gap the graceful-close handling
     above cannot reach.

218. **More than 20 unexpected cache misses during a zone's real evaluation now abort the
     whole zone check with a detailed error, instead of silently falling back to full live
     computation.** A correctly working Rust prewarm should leave essentially zero cache misses
     on the "full" plan path (it computes exactly the same links via the same shared
     `_plan_candidate_cells()` decision, see #212) - a handful can still legitimately happen
     (the prewarm binary genuinely unavailable, one Rust job failing) and are not worth aborting
     over, but many misses means the prewarm and the real evaluation have silently drifted apart
     again (exactly the kind of regression #212/#215 each already happened once), which is worth
     surfacing immediately with concrete detail rather than quietly masking it behind a slow
     live fallback. Each miss is logged with the repeater/frequency/radio height, the specific
     H3 cell and whether it's a coarse or fine one, and the exact cache filename it should have
     been in - directly checkable against what's actually on disk. Verified: forcing every link
     to miss (Rust binary hidden) raises with that detail after the threshold; a normal run
     against a real DOK zone with Rust available produces zero miss log lines.

219. **`_save_zone_result()` now uses a thread-unique temp filename, matching
     `_RepeaterPathLossCache.flush()`'s own existing pattern.** Confirmed live: two threads
     concurrently evaluating the same zone-result identity (its cache key deliberately excludes
     `zone_name`, so even differently-NAMED zone checks can collide - see
     ZONE_RESULT_CACHE_VERSION's own comment) both wrote to the same shared `<digest>.tmp` file,
     and `os.replace()` on Windows raised a sharing-violation WinError 32 when both tried to
     rename it at nearly the same moment. Now `<digest>.<thread_ident>.tmp`, one per thread, so
     concurrent saves of the same identity can never collide on the temp file itself - whichever
     finishes last simply wins the final `os.replace()`, same last-writer-wins semantics as
     before, just without the temp-file collision. Does not by itself explain a separately
     reported live cache-miss regression on the path-loss cache (unrelated file, already using a
     thread-unique temp name) - confirmed via a direct concurrent-access test that still shows
     zero misses after this fix.

220. **Path-loss cache writes (Python's `_RepeaterPathLossCache.flush()` and Rust's
     `cache::flush_cache_merge()`) now take a cross-process lockfile around their read-merge-
     write cycle, not just an in-process one.** Root cause of the still-unexplained #218-style
     live cache-miss regression, finally found: `config_gui.py`'s `_start_worker()` deliberately
     leaves a superseded codeplug build's worker THREAD running in the background instead of
     hard-killing it (a `QThread.terminate()` reproduced a real segfault when tried, see that
     function's own docstring) - only its Rust prewarm subprocess gets killed. That stale thread
     keeps calling `flush()` on the same repeater cache files a new build's own Rust subprocess
     or worker thread writes to, and two independent writers each doing their own
     unsynchronized read-merge-write on one file lose whichever one wrote first - exactly
     matching what was observed: Rust reporting 100%/0 failed, yet specific H3 cells missing
     from the very file it just finished writing. `_PATH_CACHE_LOCKS`/Rust's `CACHE_WRITE_LOCK`
     only ever serialized writers within one process; neither said anything about a second,
     independent OS process. Now both languages take an exclusive-create `<cache file
     path>.lock` file (same naming scheme in both, so either language's writer waits for the
     other's) around the cycle, with staleness-based lock-stealing (a crashed owner can't wedge
     it forever) and a timeout. Verified: a concurrent-thread test confirms the lock fully
     serializes access with no interleaving and leaves no lock file behind afterward; Rust's own
     unit tests (digest/physics reference values) still pass unchanged.

221. **A superseded codeplug build's worker thread now cooperatively cancels itself,
     instead of only having its Rust subprocess killed while the Python thread runs to
     completion in the background regardless.** `_start_worker()`'s own docstring already
     documented this gap - hard-killing the `QThread` reproduced a real segfault, so the thread
     was deliberately left running, "harmlessly" per that comment - but #220 found it was not
     harmless: that stale thread's own cache writes could race a newer build's writes with no
     synchronization (the actual root cause of the live cache-miss regression this whole
     session's DECISIONS.md #211-#220 chased). #220 closed the *data-loss* hole with a
     cross-process lock; this closes the *overlap* itself. `CodeplugChannelsWorker` now carries
     a `threading.Event`; `cancel()` sets it, called both from `_start_worker()` (superseding) and
     `_ChannelCalculationLogDialog.closeEvent()` (window closed early). The event threads through
     `cpgen.build_codeplug_channels()` -> its per-zone `coverage_for()` closure ->
     `select_repeaters_for_zone(cancel_event=...)`, which raises the new `ZoneCheckCancelled`
     (caught quietly in `CodeplugChannelsWorker.run()`, no `failed` signal - an intentional stop,
     not an error) at three points: before starting a zone's real work, right after
     `_prewarm_via_rust()` returns, and on every iteration of the per-candidate result loop
     (its existing `finally: executor.shutdown(wait=True, cancel_futures=True)` then cleans up).
     `_prewarm_via_rust()`/`run_rust_jobs()`/`_run_rust_binary_streaming()` all forward the same
     event so a Rust subprocess that's still running when cancellation fires gets
     `terminate()`d within about a second (polled once per character of its own throttled
     progress output) instead of being left to finish its whole job list first. Verified: a
     pre-set cancel_event makes `select_repeaters_for_zone()` raise `ZoneCheckCancelled`
     immediately (confirmed via a minimal zone/repeater-free call), a live-set one during a
     running dummy subprocess terminates it in ~0.14s instead of running to completion, and
     `run_rust_jobs()` skips starting the subprocess at all when already cancelled - all
     without changing behavior when no `cancel_event` is given at all (CLI path, unaffected).

222. **Refresh existing Python cache objects after Rust prewarm writes.**
     The shared per-repeater cache reads disk only at construction. Rust writes outside those
     objects, so a cache retained from a previous zone could miss coarse H3 links already
     present on disk even after both prewarm stages completed successfully. Each invocation
     now imports disk additions into existing objects in its cache directory, including
     partial writes after failure/cancellation. Clearing the registry would leave evaluators
     holding stale references, and replacing the contents would risk losing unflushed Python
     values. Refresh therefore merges missing entries under the same per-path lock as flush,
     preserving local values and dirty state. This avoids filesystem checks on every hot cache
     lookup. Synthetic regression checks reproduce the stale hit/miss discrepancy and verify
     in-place visibility, pending values, separate cache roots and partial writes. Cache keys,
     the propagation model and the unexpected-miss guard remain unchanged.

223. **Reuse the planner's exact-site height for warm Rust cache lookup.**
     Rust previously loaded the repeater's DEM tile before it could build the attenuation
     cache key, even for jobs whose every requested cell already existed. Python's live
     planner already has that same exact-site ground elevation. Its handoff now includes
     optional `repeater_ground_height_mm`; Rust uses it directly and retains the original
     DEM fallback for older/standalone handoffs. No key or model version changes. Cached
     cells are counted in one progress update per job, avoiding a global progress mutex per
     hit; missing cells retain the existing propagation and persistence path. Offline checks
     verify full-cache operation with an unreadable DEM tile, mixed cached/missing cells,
     legacy handoffs and repeated all-hit runs. A synthetic debug-build comparison of 50,000
     hits measured 0.82 s with supplied heights versus 1.00 s with repeated DEM lookup; this
     is not a live-zone or release-build speedup claim.

224. **Progress is a JSON event stream independent of optional verbose logging.**
     Generation and preview workers emit one shared event shape; both dialogs use the same
     four-bar widget. Coverage jobs are collected before evaluation so totals count actual
     enabled jobs, including zone-cache hits, rather than guessed configuration entries.
     Rust opts into JSON Lines through the handoff; Python forwards counts/status without
     parsing human log wording. The user explicitly rejected a text parsing fallback, so
     updated Rust binaries are required for intermediate prewarm progress. Percentages use
     counts and ETA uses elapsed average throughput; unknown estimates display a dash.
     General's `verbose_generation_log` defaults false and suppresses detailed zone/Rust
     messages independently of progress, retaining concise status and important failures.
     Offline tests cover phase transitions, ETA, cached/skipped/error states, configuration
     roundtrip, real JSON subprocess transport and exact completed-zone counts.

225. **Preparation has its own bar; whole-zone cache hits never train overall ETA.**
     Candidate planning and endpoint DEM lookup happen before Rust starts and previously
     looked like Prewarm 1 stuck at zero. The preparation phase now spans initial grid/DEM
     setup and exposes completed/total candidate plans on a wall-clock cadence. The GUI has
     four per-zone bars plus the completed-zone bar. Overall ETA now divides accumulated
     completed non-cache zone time by the count of those zones, rather than wall time by all
     completed zones as in #224. Whole-zone cache hits contribute neither time nor samples,
     but still reduce the remaining-zone count. Until a non-cache zone completes, ETA is
     unknown. Future cache hits are not known in advance, so remaining zones are provisionally
     estimated using the non-cache mean. Backend events carry these timing/count aggregates,
     making the estimate independent of GUI scheduling and discarded cached-zone durations.

226. **Remove standalone batch precompute, retain the live Rust bridge.** The DOK,
     repeater and country CLI job planners and preload-writing script are removed at user
     request, along with their VS Code entries. The same Python module still serves normal
     zone generation through `run_rust_jobs()` and owns subprocess cancellation and structured
     progress. Existing preload data remains readable; removing a maintainer tool must not
     break the application cache pipeline.

227. **A link Rust cannot compute at all is now recorded in the cache, not silently
     dropped - Python honors that record instead of treating it as a cache miss, and expires it
     after 24h so a later run tries again.** Previously, a per-cell `path_loss_db()` failure
     (main.rs's own DEM-elevation lookup for the target point, typically "no terrain elevation
     available near ..." for a point genuinely outside DEM coverage, e.g. far offshore) simply
     stopped that job's loop early via `?` - every cell after the failing one in that job's own
     list never got a value written either, surfacing later as an "unerwarteter Cache-Miss" at
     live-eval time even though nothing was actually out of sync (see #218's own threshold).
     Each cache file now carries a second map alongside `values`: `failed` (cell_id -> unix
     timestamp). `main.rs`'s `process_job()` catches a per-cell `path_loss_db()` error instead
     of propagating it, records the cell into `failed` with the current time, logs it
     (`eprintln!`), and continues to the next cell - only the repeater's own ground-elevation
     lookup (needed just to compute the cache digest, unrecoverable per-cell) still fails the
     whole job. Python's `cached_path_loss_db()` checks the same map before computing
     anything: a record younger than `FAILED_LINK_RETRY_AFTER_S` (24h, the single source of
     truth, sent to Rust via the handoff JSON's new `failed_link_retry_after_s` field) returns
     the existing 200 dB "assumed unreachable" sentinel with `cache_hit=True` - explicitly not a
     miss, since a terrain-coverage gap is not a prewarm/live-eval desync. Once stale, the
     record is dropped (`_RepeaterPathLossCache.clear_failed()`) and the link is attempted
     again right then and there; if it fails again for the same reason (a genuinely permanent
     terrain gap, not merely a transient tile-fetch hiccup), Python re-records it itself the
     same way, so the previously-uncaught `ValueError` from `radiohorizon.calculate()` no
     longer crashes the whole zone check every ~24h either. `flush()`/`refresh()` merge
     `failed` the same read-latest-then-apply way `values` already did, with an explicit
     per-cache-object removal set (`_failed_removed`) so a deliberately-cleared stale entry
     can't be silently reimported from a disk copy that predates the removal - a plain
     `dict.update()` can only add/overwrite keys, never delete one. Verified: a scripted test
     confirms a fresh failure returns the sentinel without any computation attempted, a stale
     one gets cleared and recomputed (succeeding against a stub elevation source), and the
     on-disk file reflects exactly that after a flush; Rust's own new unit test round-trips
     both maps through `flush_cache_merge()`/`read_cache_body()`, including a cell present in
     both `values` and `failed` correctly keeping only the value.

228. **GenerationDialog's live log box is hidden for the duration of a non-verbose
     codeplug generation run.** With "Ausführliches Generierungsprotokoll" off,
     `radiohorizon_zones.py`'s own `verbose_log` gate already suppresses everything but a rare
     "important" message (see #212's `report()`), leaving the box empty and pointless to show
     while running - explicitly requested. `self.stack` (holding the log `QPlainTextEdit` until
     `_on_finished()` embeds the result viewer) is now hidden in `__init__()` when the caller's
     new `verbose_log` argument is False; `self.zone_bars` (the per-zone progress bars) is
     untouched, staying visible either way per its own tooltip ("Fortschrittsbalken bleiben
     immer aktiv"). `_on_finished()` now unconditionally makes `self.stack` visible again once
     the run ends, regardless of that setting - normally to show the embedded result view (a
     failure's own red, log-only tab lives there, matching where the user expects to find it),
     or, in the rare case nothing could be embedded at all (e.g. a single-codeplug run whose
     target directory was never created), to fall back to showing whatever the log did capture
     rather than leaving the dialog looking blank with no explanation.

229. **Renamed the three zone-progress phase labels to describe what each one actually
     does, not its internal stage name.** "Vorbereitung" -> "Relais im Umkreis bestimmen",
     "Prewarm 1" -> "Ausbreitungsrechnung grob", "Prewarm 2" -> "Ausbreitungsrechnung fein"
     (explicitly requested, iterated twice in the same request - an intermediate "Geländedämpfung
     grob/fein berechnen" wording was replaced with "Ausbreitungsrechnung grob/fein"). The
     internal stage keys
     ("preparation"/"prewarm1"/"prewarm2", used in `ZoneProgress.phase`/the handoff-adjacent
     Python code) are unchanged - only the human-readable label moved into one shared
     `PHASE_LABELS` dict in `generation_progress.py` (the module both `generation_progress_
     widget.py`'s `ZoneProgressWidget` and `radiohorizon_zones.py` already imported
     `ZoneProgress`/`ProgressSink` from), so the progress bars and the plain-text
     `run_stage()` log lines (which previously leaked the raw stage key, e.g. "Zone X:
     prewarm1: ...") can never independently drift into calling the same stage something
     different again.

230. **Python no longer computes path loss for zone-coverage evaluation at all - a
     missing cache entry is now an error that skips the affected repeater, not a live
     fallback.** Explicitly requested: "entferne den Code in Python komplett, der aktuell von
     Rust gerechnet wird. Wenn kein Cache -> Fehler, Meldung, Relais überspringen." Previously
     `cached_path_loss_db()` fell back to calling `radiohorizon.calculate()` (a second,
     independently-maintained Python port of the exact physics `rust/radiohorizon_precompute/
     src/radiohorizon.rs` already implements - the two were only ever correct by construction,
     and this whole session's #211-#227 chased regressions caused by exactly that kind of
     drift) whenever a link wasn't cached; it also duplicated Rust's own repeater-own-cell
     "distance zero -> 0 dB" shortcut inline. Both are removed. `cached_path_loss_db()` now
     only reads the cache - a value, or a still-fresh Rust-recorded failure (unchanged, still
     returns the 200 dB sentinel with `cache_hit=True`, still expires and clears a stale one
     the same way) - and raises the new `MissingPathLossCacheError` for anything else. Its
     signature dropped the now-unused `elevations` parameter, and `RepeaterPathLossEvaluator`
     no longer stores that dependency either (still needed in its own `__init__`, just not
     threaded further). `_evaluate_candidate_inner()`'s "full"-plan handling is now wrapped in
     a `try/except MissingPathLossCacheError` (alongside its existing `except ValueError` for
     a missing repeater-site elevation): the whole candidate is skipped - reported via
     `record_cache_miss()` (simplified to take a pre-built detail string, since the exception
     already carries repeater/cell/digest) and still counted toward
     `MAX_UNEXPECTED_CACHE_MISSES` - rather than partially scored on an incomplete cell set.
     The now-permanently-empty `radiohorizon.calculate()` timing breakdown (DEM/Deygout/
     Geometrie/Link-Setup, always zero since nothing calls it here anymore) was removed from
     `_ZonePerformanceTimings`/`_performance_summary()` rather than left showing dead zeros.
     Every docstring claiming a miss "falls back to Python computing it live" (`cached_path_
     loss_db()`, `_prewarm_via_rust()`, `run_rust_jobs()`, `select_repeaters_for_zone()`, and
     the matching ARCHITECTURE.md passages) was corrected - the Rust prewarm is no longer
     "purely a speed optimization, entirely transparent to the result": without it (or a
     build of the binary at all), external-candidate evaluation cannot proceed at all anymore.
     `radiohorizon.calculate()` itself is untouched and still used, uncached, by the GUI's own
     detailed single-link terrain view - an unrelated, non-bulk use this change never touches.
     Verified: a scripted zone check against a repeater with an entirely empty cache reports
     one "unerwarteter Cache-Miss"/"übersprungen" message pair and returns a valid
     `ZoneRepeaterResult` with that repeater excluded (no crash), while a direct unit test of
     `cached_path_loss_db()` confirms a fresh recorded failure still returns the sentinel
     without raising and a genuinely unknown cell still raises `MissingPathLossCacheError`.

231. **`DokZonesEditor` gained a per-Distrikt "DOKs aus" button.** Explicitly requested:
     "Knopf im Zoneneditor um pro Distrikt alle DOKs auszuschalten." Each Distrikt's own row
     already had "+ auch alle DOKs im Distrikt" (`all_dok_check`) and a flow of individual
     per-Ortsverband checkboxes (`dok_checks`) as two independent, additive OV-selecting
     mechanisms (see this class's own docstring); the existing bulk "Alle DOKs aus" button
     above the grid already cleared both for every Distrikt at once
     (`_turn_off_all_dok_zones()`), but nothing did it for just one row. The new button
     (`dok_off_btn`, placed between `all_dok_check` and the individual-DOK flow container, one
     per Distrikt row) does the identical clear scoped to that Distrikt only, via a closure
     capturing `all_dok_check`/`dok_checks` as default arguments (the same late-binding-safe
     idiom `_on_zone_toggled` already uses in this same loop) - leaves that Distrikt's own
     "Zone erzeugen" and every other Distrikt's selections untouched. Verified: a headless Qt
     smoke test pre-selects DOKs in two different Distrikte, clicks the first Distrikt's own
     button, and confirms only that Distrikt's `all_dok_check` and individual checkboxes
     cleared while the second Distrikt's own selections survived unchanged.

232. **Removed `DokZonesEditor`'s "+ auch alle DOKs im Distrikt" checkbox (`all_dok_check`
     from #231); added a matching per-Distrikt "DOKs an" button next to "DOKs aus", and a
     map-based Distrikt picker analogous to the existing per-OV one.** Explicitly requested:
     "bau mir wie den dok karteneditor auch einen editor für distrikte, auswahl auf der karte.
     neben DOKs aus auch ein knopf DOKs an. Den Knopf +auch alle DOKs im Distrikt weg." The
     removed checkbox was a persistent per-Distrikt "select every one of this Distrikt's own
     OVs" flag, additive with (but otherwise redundant next to) the individual per-OV
     checkboxes it now folds into: "DOKs an" (new) checks every one of a Distrikt's own
     individual OV checkboxes at once - the same practical effect as `all_dok_check`, but as a
     one-shot bulk action instead of a separate, always-present flag - "DOKs aus" (from #231)
     unchecks them all again. `selected_doks()`/`set_selected()` simplified accordingly (no more
     union-with-`all_dok_checks`/"only the individually-picked subset" bookkeeping - every DOK
     selection is now tracked by exactly one checkbox). A new "🗺️ Distrikte auf der Karte
     auswählen" button opens `DistriktMapPickerDialog` (modeled directly on the existing
     `DokMapPickerDialog`/`_build_dok_picker_map_html()`): every Distrikt's own real territory -
     the SAME union-of-member-OV-cells shape its own zone ends up with
     (`codeplug._merge_distrikt_cells()`, computed once over all 24 Distrikte via
     `codeplug._dok_group_data()`'s own `cell_by_dok`/`dok_to_distrikt`, grouped and merged
     lazily on first open, cached like `_dok_picker_cells`) - drawn as one or more clickable
     polygons (a `list` per Distrikt, not a single polygon, since a genuinely disconnected
     Distrikt's own merge can come back as more than one piece), colored by whether its "Zone
     erzeugen" checkbox is checked. Clicking any of a Distrikt's own polygons toggles that one
     checkbox directly (via `self._zone_checks`, no separate data model), using the identical
     `document.title` JS->Python signaling trick as the DOK picker, just with its own
     "cpgen-distrikt-picker:" prefix so the two pickers can never be confused for one another.
     Verified: a scripted run of the same `_dok_group_data()`/`_merge_distrikt_cells()` pipeline
     `_open_distrikt_map_picker()` uses confirms all 24 Distrikte get at least one merged piece;
     `DistriktMapPickerDialog` constructs without error and a simulated
     `cpgen-distrikt-picker:<name>:<ts>` title change correctly toggles exactly that Distrikt's
     own `zone_check` and nothing else; the "DOKs an"/"DOKs aus" per-row buttons and the
     simplified `selected_doks()`/`set_selected()` round-trip were re-verified against a
     headless Qt instance of the whole editor.

233. **Fixed mouse-wheel-over-map scrolling the window behind it instead of zooming, on
     both DOK/Distrikt map pickers.** Explicitly reported: "wenn ich mit der Maus in der DOK
     Karte stehe und das Mausrad drehe, dann sollte die Karte zoomen. Stattdessen scrollt das
     Fenster dahinter... gleiches Problem bei der Distriktkarte?" - yes, same root cause in
     both. Both pickers' own Leaflet maps had copied the main channel map's own
     `scrollWheelZoom: false` + click-to-enable/mouseleave-to-disable dance verbatim - a
     deliberate choice THERE (see that map's own comment) so scrolling PAST an embedded map in
     a bigger scrollable page doesn't accidentally zoom it. Neither picker dialog has any such
     surrounding scrollable content, though - each one's entire content IS the map (plus a
     Close button) - so with scroll-zoom off by default, a wheel-over-the-map event had nothing
     in the map to consume it and fell through to whatever sat behind the (non-blocking, it
     turns out) modal dialog instead. Both `_build_dok_picker_map_html()` and
     `_build_distrikt_picker_map_html()` now construct their own Leaflet map with
     `scrollWheelZoom: true` unconditionally, with the click/mouseleave listeners removed
     entirely (nothing left for them to toggle). The main channel map and the RadioHorizon
     dialog's own map (both embedded alongside other content/controls, where the original
     concern is real) are untouched. Verified: both HTML builders' output contains
     `scrollWheelZoom: true` and no longer references `scrollWheelZoom.enable`.

234. **`CodeplugWidget` reorganized: its own identity fields moved into a new
     "Codeplug-Einstellungen" tab, and "Zonen" is now the default shown sub-tab.** Explicitly
     requested: "im codeplug ein eigener reiter 'Codeplug-Einstellungen' mit Rufzeichen,
     Geräte-ID, Hersteller, Modell, DMR-ID, APRS-Settings und default-talkgroup" plus "Beim
     öffnen eines codeplugs per default den zonen-reiter aktivieren." `identity_form`
     (Rufzeichen/Geräte-ID/Hersteller/Modell/DMR-ID/Analog-APRS-SSID/APRS-Symbol row) and
     `default_talkgroup_edit` previously sat directly above `section_tabs` in the outer scroll
     body, ahead of every sub-tab regardless of which one was open. Both now live in a new
     `self.identity_page` widget, inserted as `section_tabs`' own first tab
     (`insertTab(0, ...)`, since `identity_page` isn't built until after the other tabs already
     are - no constructor reordering needed) labeled "Codeplug-Einstellungen" - the same
     QFormLayout/QLineEdit/QComboBox objects, just relocated, so nothing about DMR-ID lookup,
     APRS-symbol picking, manufacturer-dependent field visibility, or values()/set_values()
     needed to change. Separately, `self.section_tabs.setCurrentWidget(self.zones_container)`
     right after all tabs are added makes "Zonen" (not index 0's now-former "Geräte-
     Standardwerte", nor the new "Codeplug-Einstellungen" tab) the sub-tab shown whenever a
     codeplug's own editing widget is first created (`CodeplugsEditor._add_tab()`, once per
     codeplug on config load or "+ Neuer Codeplug") - opening/creating a codeplug's own tab is
     most often to look at or change its zones. Verified: a headless Qt `CodeplugWidget`
     instance shows "Codeplug-Einstellungen" as tab index 0 and `zones_container` as the
     current tab immediately after construction, with `callsign_edit` (and, by the same
     `identity_form` move, every other identity field) confirmed reachable inside
     `identity_page`.

235. **Reordered `DokZonesEditor`'s two map-picker buttons.** Explicitly requested:
     "einzelne DOKs auf der Karte auswählen ganz rechts, und Distrikte auf der Karte auswählen
     links daneben." The bulk row's trailing `addStretch(1)` moved from after both map-picker
     buttons to before them, so they sit flush at the row's own right edge instead of
     left-aligned with the stretch trailing after; `distrikt_map_picker_btn` now comes right
     before `dok_map_picker_btn` in that row, putting the DOK picker last/rightmost as asked.

236. **A brand-new codeplug ("+ Neuer Codeplug") now jumps straight to its own
     "Codeplug-Einstellungen" tab, not "Zonen".** Explicitly requested: "wenn ein codeplug neu
     erstellt wird, dann zuerst in die codeplug einstellungen springen." #234 made "Zonen"
     `CodeplugWidget`'s own unconditional default sub-tab, reasonable for an existing/loaded
     codeplug (there's already something to look at there) but not for one with nothing set
     yet - there's nothing useful to see in "Zonen" before even a callsign exists.
     `CodeplugsEditor._add_tab(entry, ...)` already distinguishes the two cases via its own
     `entry` argument: empty (`{}`) only for "+ Neuer Codeplug" itself, never for a config load
     or `_clone_tab()`'s own already-populated copy (which both call `widget.set_values(entry)`
     instead). The new `else` branch there calls
     `widget.section_tabs.setCurrentWidget(widget.identity_page)` for exactly that empty-entry
     case, overriding `CodeplugWidget.__init__`'s own "Zonen" default after construction - a
     clone still lands on "Zonen" like any other already-configured codeplug, only a truly
     blank one jumps to "Codeplug-Einstellungen" first. Verified: a headless Qt test confirms
     `_add_tab({})` ends up on `identity_page` while `_add_tab({"callsign": ..., "device_id":
     ...})` still ends up on `zones_container`.

237. **Vectorized `_prewarm_via_rust()`'s stage-2 "which coarse cells need refining"
     decision loop, fixing "Ausbreitungsrechnung fein"'s progress bar sitting frozen for a long
     time before suddenly finishing fast.** Reported: "bei der ausbreitungsrechnung fein dauert
     es im progress indicator sehr lange bis der erste balken kommt, dann geht es sehr schnell
     weiter." Root cause: this loop (deciding, per "full"-plan candidate, which of stage 1's own
     coarse cells came back "undecided" and need their fine children prewarmed) ran ENTIRELY
     before `run_stage("prewarm2", ...)` - and therefore this phase's own progress bar, whose
     `total` is only known once `stage2_jobs` is fully built - could show anything at all. Its
     own per-cell body called `_direction_quality_percent_batch()` (a vectorized numpy function)
     TWICE per single coarse cell, each wrapped in its own freshly-allocated length-one
     `np.array([path_loss_db])` - for a large zone's coarse-cell count (potentially in the
     thousands per candidate, times hundreds of candidates), that's overwhelmingly numpy
     per-call/array-allocation overhead, not real work. Now batches all of one candidate's own
     known coarse-cell path-loss values into a single array and calls the quality function
     exactly twice per CANDIDATE instead of twice per CELL - confirmed via a synthetic
     benchmark (500 candidates x 80 cells) to produce byte-identical refine-cell selections
     35x faster (0.975s -> 0.028s); a real zone with more candidates/cells scales the same way,
     so a wait that previously ran into real seconds should now be near-instant. Also: `emit
     ("prewarm2", status="running")` right as this loop starts (so the bar shows "wird
     vorbereitet" instead of "wartet" the whole time), and a `report()` progress line on the
     existing wall-clock cadence in case a truly huge zone still takes a noticeable moment. A
     stale comment ("Rust never computed this one - Python will, live.") describing behavior
     already removed by #230 was corrected in the same edit.

238. **`GenerationDialog`'s zone-progress bars now hide once the result view (map + per-
     codeplug tabs) is actually shown.** Explicitly requested: "wenn nach dem erzeugen des/der
     codeplugs die karte angezeigt wird dann oben den progressindicator weg." Previously
     `self.zone_bars` stayed visible above `self.stack` permanently, including after
     `_on_finished()` embedded a `CodeplugViewerWidget` and switched to it - redundant once
     there's an actual result (map, per-codeplug tabs) to look at instead. Now hidden right
     after that embed, but only in the `codeplug_dirs`-non-empty branch - the rare fallback
     case (nothing could be embedded at all, `self.stack` shows the plain log `text_edit`
     instead) leaves the bars visible, so the run's own final "Fertig"/"Fehler" state has
     somewhere to still show if there's no viewer to show it in its place.

239. **"Manuelle Kanäle" (manual_channels) is now overridable per codeplug, and each
     codeplug can opt into a dedicated zone holding all of its own manual channels.**
     Explicitly requested: "Manuelle kanäle auch auf Codeplugebene konfigurierbar
     überschreibbar machen. im zoneneditor global und pro codeplug haken, ob eine zone für
     alle manuellen kanäle erzeugt werden soll. den haken grau machen, wenn es global bzw im
     codeplug keine manuellen Kanäle gibt" - plus a follow-up confirming the zone must only
     ever be built when there actually are manual channels, which the design already
     guaranteed (see below).

     Per-codeplug override: `Codeplug` gained a `manual_channels` field (raw config list, same
     shape/replace-not-merge lifecycle as `contacts`/`talkgroups` - see `config.CpgenConfig.
     codeplugs()`'s own docstring). `cpgen.build_codeplug_channels()` now builds each
     codeplug's own `manual_channels.ManualChannelsConfig` from `codeplug.manual_channels`
     internally instead of taking one shared instance as a parameter built once, globally, by
     the caller - the parameter was removed from its signature and all 2 real call sites
     (cpgen.py's own `main()`, config_gui.py's `CodeplugChannelsWorker`); two OTHER call sites
     that fetch repeaters directly by country with no codeplug context at all
     (`GeoZoneRepeaterFetchWorker`/`BrandmeisterClusterFetchWorker`-adjacent workers) correctly
     keep using the global config, since there's no per-codeplug identity to resolve against
     there. `config_gui.py` gained `ManualChannelsEditor.changed` (emitted on add/edit/remove/
     `set_values()`) and a new per-codeplug `manual_channels_override` (`OverridableSection`,
     same pattern as `contacts_override`/`talkgroups_override`) in its own new "Manuelle
     Kanäle" tab.

     Zone: `Codeplug.generate_zones()` gained a `manual_channels_zone` flag (default False,
     lives in `zone_filters` like `generate_country_zones` - no separate wiring needed since
     `cpgen.py` already unpacks the whole dict as `**codeplug.zone_filters`). When on,
     `_build_manual_channels_zone()` (marker "!", added to `DEFAULT_NAME_CHARS`/the marker
     constant list alongside `CALL_APRS_ZONE_NAME_MARKER` etc.) collects every channel whose
     `Repeater.sources` carries `{"manual": True}` (`manual_channels.ManualChannelSpec.
     to_repeater()`'s own existing marker - no new tagging needed) into one dedicated zone,
     pulled out of its normal country/prefix zone the same way hotspot/license-free/OV/CALL-
     APRS channels already are (see `excluded_from_country_zones`). Returns `None` - no zone
     built at all - the moment there are no manual channels, REGARDLESS of the flag: the
     follow-up request ("nur erzeugen, wenn es manuelle Kanäle gibt") was already exactly this
     existing behavior, confirmed by a dedicated test rather than needing a new code path.

     GUI checkbox: `ZonesEditor` gained `manual_channels_zone_check` ("Zone für alle manuellen
     Kanäle generieren", disabled by default) and `set_manual_channels_available(available)`
     (enables it, or force-unchecks+disables it - same enable-cascade pattern as
     `generate_country_zones_check`/`restrict_country_zones_check`). Since a `ZonesEditor` has
     no manual-channels list of its own to check, this is driven from outside: `MainWindow`
     wires the global "Zonen (global)" tab's checkbox to `manual_channels_tab.changed`;
     `CodeplugWidget` wires its own per-codeplug zones override's checkbox to
     `manual_channels_override.inner.changed` - `inner` always reflects whichever of the local
     override or the inherited global list `OverridableSection` is CURRENTLY showing (see its
     own docstring), so this one signal correctly covers both "checked" and "unchecked/
     inherited" states without needing to track which mode is active separately. `values()`/
     `set_values()` persist `manual_channels_zone` as a plain boolean alongside
     `restrict_country_zones_to_other_zones`/the marine/pmr/freenet/lpd flags.

     Found and fixed live while testing: `CodeplugWidget.set_values()` originally applied
     `manual_channels_override` AFTER `zones_override.inner.set_values(zones_entry)` (matching
     where `contacts`/`talkgroups` are applied) - but enabling `manual_channels_override`
     mid-load can itself momentarily call `_show_global_values()` with stale/empty data before
     the real saved list is applied a line later, force-unchecking `manual_channels_zone_check`
     via the availability signal and silently reverting a saved "manual_channels_zone: true"
     back to unchecked on every reload. Moved the `manual_channels_override` block to run
     BEFORE `zones_override.inner.set_values(...)` instead, so that call's own saved checked
     state is never clobbered by an intermediate availability update. Verified: a scripted
     `CodeplugWidget` round-trip (enable override, set an entry, check the zone box, call
     `values()`, feed that into a fresh widget's `set_values()`) failed before this reordering
     and passes after it; a backend-only test confirms `config.CpgenConfig.codeplugs()`
     correctly resolves inherited-vs-overridden `manual_channels` for two sibling codeplug
     entries, and a `Codeplug.generate_zones()` test confirms the flag builds the "!"-prefixed
     zone and excludes those channels from the country zone only when explicitly enabled.

240. **Removed the duplicate "default DMR contact" fallback fields
     (`default_contact_id`/`default_contact_name`/`default_contact_call_type`) entirely -
     GUI field and underlying config field both gone - in favor of the "Talkgroups" tab's own
     `default_talkgroup`.** Explicitly reported: "eine default talkgroup wrd aktuell im reiter
     talkgroups und im reiter geráte-standardwerte gesetzt. denin geräte-Standardwerte entfernen
     und in allen funktionen den aus dem reiter talkgroups nehmen" (confirmed in scope for both
     "global und pro codeplug"). Before this: `AnytoneConfig` had a GUI-editable
     `default_contact_id` (rendered by `GenericSettingsEditor` as "Default-DMR-Kontakt-ID:",
     shared generic/per-codeplug like `aprs_digipeater_path`/`aprs_comment`) plus two
     YAML-only, no-GUI-field siblings `default_contact_name`/`default_contact_call_type`;
     `OpenGD77Config` had its own separate GUI-editable `default_contact_id` plus a
     `_resolve_default_contact()` helper; `HyteraConfig` had all three as inert
     generic-kwarg-only placeholders never read by `_digital_channel()`; and
     `cpsprogrammer.py`'s own Hytera `_default_contact()` already had a *fourth*, independent
     hardcoded fallback `(7, "7/XLX")` unrelated to any of the above. All of these existed
     alongside, and largely duplicated the purpose of, `codeplug.Codeplug.default_talkgroup`
     ("Talkgroups" tab, resolved via `cpgen._resolve_default_talkgroup()` into
     `resolved_default_talkgroup: tuple[int, str] | None`, already both a global AND
     per-codeplug-overridable setting).

     Asked via `AskUserQuestion` whether to keep the removed fields' underlying config support
     for backward compatibility or drop them outright - explicit answer: "GUI-Feld UND
     Fallback-Feld komplett entfernen". Also asked what numeric fallback the one remaining,
     now-unified hardcoded constant should use when `resolved_default_talkgroup` is `None` (no
     "Talkgroups" tab default set at all) - after an initial typo'd "9", corrected explicitly:
     "die default talkgroup soll nicht 7, nicht 9, sondern 8 sein. 8 ist richtig" (TG 8 is
     "Regional" in this codebase's own established BrandMeister talkgroup naming, same
     convention `_resolve_talkgroups()`/`DMRTalkGroups.CSV` generation already uses elsewhere).

     Implementation: added `codeplug.DEFAULT_CONTACT_TALKGROUP_ID = 8`,
     `DEFAULT_CONTACT_TALKGROUP_NAME = "Regional"`, `DEFAULT_CONTACT_CALL_TYPE = "Group Call"` -
     the one shared, hardcoded, non-configurable fallback every builder now uses whenever
     `resolved_default_talkgroup` is `None`. Removed `default_contact_id`/`default_contact_name`/
     `default_contact_call_type` entirely from `AnytoneConfig`, `default_contact_id` from
     `OpenGD77Config` (and its now-unused `_resolve_default_contact()` helper), and all three
     placeholder fields from `HyteraConfig`. `anytone.py`'s and `opengd77.py`'s own
     `_digital_channel()` functions now fall straight through to the shared constants in their
     `else:` branch (no `resolved_default_talkgroup`), dropping their now-unused `config`
     parameter along the way since nothing else on it was still read there.
     `cpsprogrammer.py`'s `_default_contact()` now uses the same shared constants instead of its
     own independent `(7, "7/XLX")` literal, unifying Hytera's fallback with every other
     manufacturer's for the first time. `config.CpgenConfig.codeplugs()` gained three
     `backend_merged.pop("default_contact_id"/"default_contact_name"/"default_contact_call_type",
     None)` calls (same "discard a removed field so an old saved config keeps loading" pattern
     already used for `zone_filters`' own legacy pops) so a config saved before this change never
     raises a `TypeError` constructing the backend dataclass.

     GUI: removed `GenericSettingsEditor.default_contact_id_edit` (the `QLineEdit`, its
     `textChanged` wiring, its "Default-DMR-Kontakt-ID:" form row, its `values()`/`set_values()`
     handling, and its slot in `_explicitly_cleared`) - the class now only edits
     `aprs_digipeater_path`/`aprs_comment`. Removed `"default_contact_id"` from
     `_GENERIC_FIELD_NAMES` and from `_create_default_config()`'s own seeded `"generic:"` dict
     (the seeded config's `default_talkgroup: 8` already covers the same intent). Removed
     `"default_contact_name"`/`"default_contact_call_type"` from `CodeplugWidget`'s
     `_orphaned_anytone_fields` preservation tuple (kept `latitude`/`longitude`, which are
     unrelated AnyTone-only YAML fields for its "Fixed Location Beacon" feature) - a codeplug
     entry that still happens to have one of the two removed field names sitting on it now just
     silently drops out on the next save, same as any other removed field.

     Updated `data/cpgen-config.yaml.example`'s own `"generic:"` block and its `"anytone:"`
     comment to match (dropped the `default_contact_id: "8"` example line, added a note pointing
     at `default_talkgroup: 8` instead).

241. **An FM repeater that's a member of more than one of its own link-node networks
     (EchoLink/IRLP/AllStar/WIRES-X) now gets a single combined channel instead of one per
     network.** Explicitly requested: "wenn ein FM relais in mehreren Netzen mitglied ist, dann
     nur einen Kanal erzeugen und die Netze abkürzen und ohne trennzeichen verketten, so dass sie
     in den Kanalnamen passen", clarified on request for scope: "also ein FM relais auf der
     gleichen frequenz" - confirming this is about one physical repeater/frequency carrying
     several link backends, not about genuinely different repeaters. Deliberately scoped to FM
     only, not DMR: DMR's own multi-network case (BrandMeister/DMR+/...) normally means a
     genuinely different color code/talkgroup structure per network, so those still get one
     channel each, unchanged - only FM's link-node networks are all the same plain analog channel
     underneath regardless of which backend bridges it.

     Implementation: `repeaters.py` gained `FM_NETWORK_ABBREVIATIONS` (EchoLink->EL, IRLP->IRLP,
     AllStar->AS, WIRES-X->WX) next to `NETWORK_MODES`/`NETWORK_REQUIRES_MODE`.
     `codeplug._build_channels()` - the shared, single fan-out function every manufacturer's
     `generate_zones()` already goes through - now special-cases `mode == "FM"` with more than one
     network: builds ONE `GeneratedChannel` instead of looping, using a new
     `_combined_fm_network_label()` (abbreviates each network via `FM_NETWORK_ABBREVIATIONS`,
     concatenates with no separator - explicitly requested "ohne trennzeichen", to leave more of
     the channel name's 16-char limit for the callsign/band prefix in front of it) as the
     `network` argument passed to the manufacturer's own `channel_name()` (identical shared shape
     across `anytone.py`/`opengd77.py`/`hytera.py` - no changes needed there, they already just
     take whatever string is passed as the name's own network-or-mode label). The resulting
     channel's own `.network` attribute (used for display/grouping only - "Netzwerk" GUI column,
     CSV export, `split_zones_by="network"`, Distrikt-zone oversized-group splitting - never for
     per-network configuration lookup on an FM channel, confirmed by grep) stores the full,
     unabbreviated names joined with "+" instead (e.g. "EchoLink+IRLP"), kept separate from the
     abbreviated, separator-free label used only for the channel name text itself.

     Verified via a scripted `_build_channels()` call across all three manufacturers: a
     single-network FM repeater is completely unaffected (still one channel, full unabbreviated
     network name, same truncation behavior as before); a two-network FM repeater
     (EchoLink+IRLP) collapses to one channel named e.g. "DB0XYZ-70ELIRLP" with
     `.network == "EchoLink+IRLP"`; a three-network repeater still collapses to one channel; a
     DMR repeater on two DMR networks still gets two separate channels, confirming the FM-only
     scoping; and a repeater with both FM (multi-network) and DMR modes gets exactly one combined
     FM channel plus its own separate DMR channel(s).

242. **Reordered `Codeplug.generate_zones()`'s own zone list: DOK zones (per-OV Voronoi and
     per-Distrikt) now sit directly under the geo-zones, ahead of hotspot/license-free
     (marine/PMR446/Freenet/LPD433) zones - instead of after them.** Explicitly requested: "im
     codeplug die dok zonen ganz oben direkt unter den geo-zonen einsortieren, vor den marine
     zonen", confirmed to mean every license-free zone, not just marine: "und für
     freenet/pmr/..". `other_zone_list`'s own concatenation order changed from `geo_zone_list +
     hotspot_zone_list + license_free_zone_list + dok_voronoi_zone_list + dok_distrikt_zone_list + call_aprs_zone_list + manual_channels_zone_list` to `geo_zone_list + dok_voronoi_zone_list + dok_distrikt_zone_list + hotspot_zone_list + license_free_zone_list + call_aprs_zone_list + manual_channels_zone_list` - a pure list-concatenation reorder, no zone-membership logic
     touched. `self.zones` is never re-sorted as a whole afterwards (each group is only sorted
     alphabetically within itself beforehand), and every manufacturer's own Zone.CSV writer
     (`build_zone_rows()`) iterates `codeplug.zones` in that exact order to assign zone numbers,
     so this list order is what actually determines the zone order on the radio. Verified with a
     scripted `generate_zones()` call (one geo-zone, one selected OV zone, one selected Distrikt
     zone, marine/PMR446/Freenet/LPD433 all enabled): the resulting `codeplug.zones` order is
     geo-zone, then the OV zone, then the Distrikt zone, then every license-free zone, then
     CALL/APRS, then the auto-generated country zone.

243. **An oversized, roaming-flagged OV zone that had to be split by device channel
     capacity into several alphabetical "`<base>` \<first\>-\<last\>" prefix-range chunks now gets
     NO GPS Roaming zone at all for any of its chunks, instead of one duplicate GPS Roaming entry
     per chunk.** Explicitly requested: "alphabetische zonen nicht fürs GPS-Roaming verwenden.
     keine gps roaming zones anlegen" - explicitly chosen over the alternative (deduping down to
     one representative GPS Roaming entry per split OV instead) via `AskUserQuestion`: "Skip
     entirely (0 entries)".

     Root cause: `_zones_from_groups()`'s own splitting (only ever for an oversized OV - a
     Distrikt zone raises instead of splitting, see its own `allow_split=False`) gives every
     resulting chunk zone `roaming_zone=key_roams` - the SAME flag, computed once per key, not
     per chunk - and every chunk shares that key's exact same cell polygon list OBJECT (not
     just equal content - the same object reference; see that function's own docstring: "every
     chunk of one oversized key's zone still shares that exact same key's own polygon(s)").
     `_build_gps_roaming_zones()` used to build one `GPSRoamingZone` per roaming-flagged zone
     unconditionally, so 2 alphabetical chunks of one oversized roaming OV meant 2 duplicate
     GPS Roaming entries (identical center/radius, only the name differing) - burning through
     AnyTone's hard 32-zone GPS Roaming cap (`AnytoneModel.max_gps_roaming_zones`) on redundant
     copies of the very same physical area. Exceeding that cap doesn't get silently trimmed -
     `cpgen._check_device_limits()` raises `CodeplugLimitError` and aborts generation entirely
     until fewer zones are selected for roaming or a bigger-capacity device is chosen.

     Fix: `_build_gps_roaming_zones()` now first counts, per zone_list (OV list and Distrikt
     list separately), how many roaming-flagged zones resolve to each distinct cell object
     (`id(polygons)`) - a count above 1 identifies a split key, and every zone sharing that cell
     is skipped entirely, contributing no GPS Roaming zone at all. Detected purely by object
     identity, matching how `_zones_from_groups()` already documents the sharing - no separate
     "was this split" flag needed. A single (unsplit) roaming OV/Distrikt zone, or two distinct
     roaming OVs whose cells merely happen to have equal content but are different objects, are
     both unaffected - verified via a scripted `_build_gps_roaming_zones()` call covering all
     four cases (split roaming OV -> zero entries, single roaming OV -> one entry, non-roaming
     zone -> zero entries regardless, two distinct-object equal-content cells -> two entries).

244. **DMR (frequency-)roaming and GPS Roaming are now two entirely independent
     selections, for all three zone kinds (Geo-/DOK-/Distrikt-Zonen), instead of GPS Roaming
     reusing the DMR-roaming selection (#243's own mechanism) - and GPS Roaming now also covers
     geo-zones, which it never did before at all.** Explicitly corrected: "dagehts um DMR
     roamingzonen, nicht um GPS-Roaming. Eine DMR-Roamingzone ist eine gruppe von DMR-Relais,
     zwischen denen unabhängig von GPS gerroamt wird, wenn das aktive relais nicht miehr
     erreichbar ist. GPS-Roaming bedeutet, dass per GPS-Position eine normale ZONE automatisch
     aktiviert wird, wenn das Gerät in den geo-fence der zone kommt. Kennzeiche die aktuellen
     Roaminzonen als DMR-Roaminzonen. Wir brauchen dann noch ein widget, das analog zu
     geo-zonen als roaming-zone (dann DMR-Roamingzone) aktivieren eine geo-zone als
     GPS-Roamingzone aktivierbar mancht. Dito mit DOK-Zonen ... und auch für distrikt-zonen."
     Also explicitly requested in the same exchange, once the two were separated and each
     needed its own checklist: "die geo-zonen, dok-zonen und distrik-zonen bei DMR-Roaming und
     GPS-Roaming platzsparend mehrspaltig und mit knöpfen alle aktivieren und alle
     deaktivieren" - and, confirmed already satisfied without any change needed:
     "gos-roamingzones dem radius nach sortiert in den codeplug schreiben, beginnend beim
     kleinsten" (`_build_gps_roaming_zones()` already sorted its result ascending by
     `radius_km`, unaffected by this rework).

     Backend (`codeplug.py`): `GeneratedZone.roaming_zone` is now explicitly documented as
     DMR-only; a new, independent `GeneratedZone.gps_roaming_zone: bool` plus
     `gps_roaming_circle: tuple[float, float, float] | None` (center_lat, center_lon, radius_km)
     carry the GPS-Roaming flag/geo-fence. `GeoZoneSpec` gained its own `gps_roaming_zone: bool`
     field, threaded through `_parse_geo_zone()`'s new `gps_roaming_zone_names` parameter and
     every place a `GeoZoneSpec` gets reconstructed for a size/country/route split
     (`_split_waypoints_into()`, `_resolve_oversized_geo_zone()`,
     `_resolve_oversized_roaming_zone()`, `_resolve_geo_zone_by_country()`'s own `_spec_like()`
     and its oversized-shrink branch) - all six construction sites now copy it across, same as
     `roaming_zone` already did. New `_geo_zone_circle(spec)`: for "area"/single-point
     "waypoints" mode, the circle IS just that one point + `radius_km`, directly; for a real
     `>= 2`-point "waypoints" route, the minimal circle enclosing every route point
     (`_min_enclosing_circle()`), expanded by `radius_km` (the real corridor an operator drew
     extends that far beyond each point). `_build_geo_zones()` computes this once per PIECE
     (before its own by-country split loop) and shares the SAME object across every country-split
     `GeneratedZone` that piece produces - letting `_build_gps_roaming_zones()` detect (and
     skip, same "keine gps roaming zones anlegen" policy as #243) the one remaining case where a
     single circle-shaped geo-zone piece happens to span more than one country, exactly
     mirroring how an oversized OV's own capacity-split chunks already shared one cell.

     New `_cell_circle(cell)` factors the enclosing-circle computation `_build_gps_roaming_zones()`
     used to do inline out into its own function, now called from `_zones_from_groups()` itself
     (new `gps_roaming_keys` parameter, parallel to and fully independent from the existing
     `roaming_keys`) - computed once per key and shared by reference across every capacity-split
     chunk, same mechanism #243 already relied on, just moved one level down so the circle lives
     on the zone itself rather than in a side dict. `_build_dok_voronoi_zones()`/
     `_build_dok_distrikt_zones()` each gained their own `gps_roaming_doks`/
     `gps_roaming_distrikte` parameter, resolved and passed through exactly like
     `roaming_doks`/`roaming_distrikte` already were (a Distrikt's own synthetic oversized-split
     sub-keys included, same as the DMR-roaming resolution).

     `_build_gps_roaming_zones()` itself is now dramatically simpler as a result: takes the
     FULL, already-assembled `zones` list (self.zones - the same list `_build_roaming()` already
     consumes) instead of separate DOK-Voronoi/Distrikt lists-plus-cell-dicts, filters to
     `zone.gps_roaming_zone and zone.gps_roaming_circle is not None`, dedupes by
     `id(gps_roaming_circle)` (count > 1 means a shared/split circle, skipped entirely), builds
     one `GPSRoamingZone` per surviving zone directly from its own already-computed circle, and
     sorts ascending by radius - the enclosing-circle math itself moved out to `_cell_circle()`/
     `_geo_zone_circle()`, called once each by whichever builder actually creates the zone,
     rather than being recomputed inline here from raw cell/name lookups.

     `Codeplug.generate_zones()` gained three new parameters, `gps_roaming_zone_names`/
     `gps_roaming_dok_zones`/`gps_roaming_distrikt_zones`, wired straight through to
     `_build_geo_zones()`/`_build_dok_voronoi_zones()`/`_build_dok_distrikt_zones()` - no
     `config.py` changes needed at all, since `zone_filters`/the per-codeplug "zones:" override
     both already deep-merge generically and pass every key straight through
     `generate_zones(**codeplug.zone_filters)`'s own `**kwargs`.

     GUI (`config_gui.py`): `RoamingZonesEditor` now has SIX checklists instead of three - each
     of Geo-/DOK-/Distrikt-Zonen gets its own DMR-Roaming checklist (renamed "... als
     DMR-Roamingzone aktivieren", same underlying mechanism as before) AND its own,
     independently-selectable GPS-Roaming checklist ("... als GPS-Roamingzone aktivieren"),
     fed the exact same name catalog by `set_geo_zone_names()`/`set_dok_zone_names()`/
     `set_distrikt_zone_names()` (each now populates both lists at once, one call site each -
     `_refresh_roaming_dok_distrikt_names()` needed no changes at all as a result). Laid out as
     three side-by-side (DMR | GPS) row pairs via a new `_build_roaming_checklist_box(title,
     checklist)` helper, avoiding six near-identical blocks of button-wiring boilerplate.
     `_RoamingNameChecklist` (the shared `QListWidget` subclass all six checklists already used)
     gained `setFlow(LeftToRight)`/`setWrapping(True)`/`setResizeMode(Adjust)` in its own
     `__init__` - native Qt list-flow wrapping, automatically multi-column at whatever width is
     available, no manual resize handling needed (unlike this same editor's own BrandMeister-
     cluster columns, a hand-rolled multi-QTreeWidget split needed there only because each
     country keeps its own native collapse/expand - these items are flat, nothing per-item to
     preserve that a plain wrapping list can't already do) - plus new `select_all()`/
     `deselect_all()` methods, wired to "Alle aktivieren"/"Alle deaktivieren" buttons in the new
     helper. `values()`/`set_values()` (on `RoamingZonesEditor` itself, and both places that
     build/apply its dict manually - `ZonesEditor.set_values()`'s legacy-inline-roaming-name
     migration, and `CodeplugWidget.set_values()`'s own equivalent, both of which construct the
     dict by hand rather than passing `values()`/`set_values()` straight through) now carry the
     three new `gps_roaming_*` keys alongside the three existing `roaming_*` ones;
     `ZonesEditor.values()`'s explicit per-key `include_empty_lists`-gated block gained three
     more matching entries; `CodeplugWidget`'s own `_roaming_only_zone_keys` set (deciding
     whether a "zones:" mapping is JUST a roaming-only local override, leaving the rest
     inherited) gained the three new keys too, so a codeplug that ONLY locally overrides its GPS
     Roaming selection (geo_zones/dok_zones themselves still fully inherited) doesn't spuriously
     re-check "Eigene Zonen-Einstellung", same treatment the DMR-roaming keys already had.
     `CodeplugWidget.values()`'s own wholesale `zones_result.update(self.roaming_zones_editor.
     values())` needed no changes at all - it already just spreads whatever keys `values()`
     returns.

     Verified: a scripted `generate_zones()` call confirms a geo-zone flagged ONLY for DMR
     roaming produces a DMR roaming zone and no GPS roaming zone, ONLY for GPS roaming produces
     the reverse, BOTH flags produce both independently, and NEITHER produces neither; a
     GPS-roaming-flagged "area" geo-zone's own `GPSRoamingZone` has exactly that zone's own
     point/radius; a GPS-roaming-flagged multi-point "waypoints" route zone's own circle
     encloses every route point plus its `radius_km` buffer; the OV/Distrikt split-chunk dedup
     from #243 still holds after moving the circle computation into `_zones_from_groups()`
     itself (a scripted `_build_gps_roaming_zones()` call across split/unsplit/unflagged/
     DMR-only-flagged/multiple-distinct-circles cases); and a headless Qt smoke test confirms
     `RoamingZonesEditor`'s six checklists populate/select/round-trip independently, and that
     `ZonesEditor`/`CodeplugWidget`'s own `values()`/`set_values()` correctly carry all six
     roaming keys end-to-end through a fresh instance.

245. **`RoamingZonesEditor`'s device-limits label now separately covers DMR-Roaming and
     GPS-Roaming, each with a live "X von max. Y ausgewählt" count read from the checklists
     below it - not just the static device maximums #244 left it showing (still DMR-only, even
     after DMR-roaming/GPS-Roaming became independent selections there).** Explicitly reported:
     "Oben: DMR- unr GPS roamingzonen." (the surrounding "Roamingzonen" group box title, both in
     `ZonesEditor` and `CodeplugWidget`, renamed to "DMR- und GPS-Roamingzonen"), "Unten: Der
     Text bezieht sich auf DMR-Roamingzonen. Information für GPS-Roamingzonen ergänzen." and
     "Bei beiden limits den aktuellen stand aufgrund der weiter unten gesetzten Haken
     darstellen." Also explicitly requested in the same exchange: the BrandMeister-cluster
     catalog box (feeds only DMR-roaming, per #243's own docstring - GPS-Roaming has no cluster
     concept at all) renamed to "BrandMeister-Cluster nach Land (DMR-Roaming - Katalog, ...)" so
     it doesn't read as applying to both - "hier gehts auch um DMR-Roamingzonen. Kenntlich
     machen."

     `set_device_limits()` gained a fifth parameter, `max_gps_roaming_zones` (from
     `AnytoneModel.max_gps_roaming_zones`, `None` via `getattr()` for every other manufacturer,
     same as the three DMR-roaming limits already were), and now only CACHES its five arguments
     (`_device_model_name`/`_max_roaming_channels`/`_max_roaming_channels_per_zone`/
     `_max_roaming_zones`/`_max_gps_roaming_zones`) rather than drawing the label directly - a
     new `_refresh_device_limits_label()` does the actual drawing, reading those cached values
     together with a fresh count of currently-checked items across `roaming_zone_names()` +
     `roaming_dok_zones()` + `roaming_distrikt_zones()` (DMR) and the three `gps_roaming_*()`
     equivalents (GPS). Every one of the six checklists' own `itemChanged` signal (fired by
     `_RoamingNameChecklist`'s underlying `QListWidgetItem.setCheckState()`, whether from a
     direct click, `set_selected_keys()`, or `select_all()`/`deselect_all()`) is connected to
     `_refresh_device_limits_label()` in `__init__`, so the label recomputes on every toggle
     without `CodeplugWidget` needing to re-push anything - `set_device_limits()` itself is
     still only called once per resolved-model change, exactly as before.

     This live count is explicitly documented as an approximation, not the true post-generation
     RoamingZone.CSV/GPSRoaming.CSV entry count (a single checked geo-zone can still expand into
     several real entries after a country/capacity split) - same "state it at configuration
     time, not after a full generation run" reasoning `max_roaming_channels` already carried
     before this change.

     Verified with a headless Qt smoke test: the initial label (before any checkbox is touched)
     shows "0 von max. N" for both DMR and GPS; checking one DMR geo-zone entry and two GPS
     entries (one geo-zone, one DOK) updates both counts live to "1 von max. 64"/"2 von max. 32"
     purely from the `itemChanged` wiring, with no explicit re-call to `set_device_limits()`; a
     Hytera-like model (`max_gps_roaming_zones=None`) omits the GPS-Roaming line entirely,
     keeping only its own (partial) DMR-Roaming line; and every argument `None` still hides the
     label outright, unchanged from before.

246. **The DOK-/Distrikt-Zonen map pickers (`DokMapPickerDialog`/`DistriktMapPickerDialog`)
     now color each polygon by its own DMR-/GPS-Roaming status (Normal/DMR-Roaming/GPS-Roaming/
     both, the last as a two-color diagonal hatch) instead of just selected-vs-not, with a
     corner legend, and a right-click context menu to toggle both flags per zone directly on the
     map.** Explicitly requested: "in der kartenauswahl für distrikt und dok die zonen färben:
     Normal, DMR-Roaming, GPS-Roaming. Wenn DMR- und GPS-Roaming, zweifarbig in farbe von
     DMR-Roaming und GPS-Roaming schraffieren. per rechtsklick auf dok oder distrik zone in der
     karte DMR- und GPS-Roaming per Kontextmenü ein- und ausschalten per checkbox", plus
     "Legende für dei Färbung an den Kartenrand".

     Colors: Normal keeps the existing selected-green (`#2e7d32`, unchanged from before this
     feature existed at all); DMR-Roaming reuses `ROAMING_MEMBER_OUTLINE_COLOR`'s own red
     (`#e3342f`) - keeping "red = DMR roaming" consistent with the main channel map's own
     roaming-member marker outline; GPS-Roaming gets its own, otherwise-unused blue (`#1e6fff`).
     A zone flagged for both renders as a diagonal two-color hatch, built as a raw SVG
     `<pattern>` def (`_dok_roaming_map_script()`'s own `ensureHatchPattern()`) injected once
     into the map's SVG root, referenced as a plain `fillColor: 'url(#...)'` - Leaflet itself has
     no pattern-fill support and no such plugin is loaded here (confirmed: no
     "leaflet.pattern"/`fillPattern` anywhere in this file), but its SVG renderer happily accepts
     any valid SVG paint-server string as `fillColor`, so no lower-level DOM bypass was needed -
     just `L.svg().addTo(map)` called immediately after map creation, forcing the root `<svg>` to
     exist up front so even the very FIRST cell can safely reference the pattern (Leaflet would
     otherwise only create it lazily, on the first polygon's own `addTo()`). A fixed top-right
     corner legend (`_DOK_ROAMING_LEGEND_HTML`/`_DOK_ROAMING_LEGEND_CSS`, matching this codebase's
     established `#cpgen-legend`/`.cpgen-dok-hint` corner-box convention) lists all four states
     unconditionally (unlike the main channel map's own "only combinations actually present"
     legend - only four fixed states exist here, no need for that dynamism).

     Both HTML builders (`_build_dok_picker_map_html()`/`_build_distrikt_picker_map_html()`)
     share one new JS block, `_dok_roaming_map_script()`, parameterized only by which
     `document.title` message prefix to use ("cpgen-dok-roaming"/"cpgen-distrikt-roaming", same
     "never confused for one another" reasoning the existing selection-toggle prefixes already
     follow) - covering the hatch-pattern setup, the 4-state `cellStyle()`, `refreshCellStyle()`/
     `setCellSelected()`/`setCellRoaming()` (recomputing a cell's fill from its current
     selection+roaming state; `asLayerArray()` transparently handles a DOK cell's single layer
     vs. a Distrikt cell's array of layers, since a Distrikt can be more than one disjoint
     polygon), and the context menu itself (`openRoamingContextMenu()` - refuses to open at all
     for an unselected cell, showing an explanatory message instead, since only an
     already-selected DOK/Distrikt can be roaming-flagged at the backend level either;
     `toggleRoaming()` applies the new state to the JS-side `Set`s and repaints immediately
     BEFORE sending its own `document.title` message, so there's no visible round-trip lag
     waiting on Python). Right-click is captured via Leaflet's own `layer.on('contextmenu', ...)`
     with `L.DomEvent.preventDefault()` (confirmed: no existing context-menu mechanism anywhere
     in this file to reuse - this is new infrastructure, alongside `L.popup()` for the menu's own
     rendering, also not used elsewhere in this file before now).

     Python side: `DokZonesEditor` gained `set_roaming_zones_editor(editor)`, called by
     `ZonesEditor`/`CodeplugWidget` right next to their own existing
     `_refresh_roaming_dok_distrikt_names()` wiring (same "which RoamingZonesEditor instance
     goes with this DokZonesEditor instance" bridge, just for writing a toggle back instead of
     only reading the selection catalog). `_open_dok_map_picker()`/`_open_distrikt_map_picker()`
     read the currently wired editor's own `roaming_dok_zones()`/`gps_roaming_dok_zones()` (or
     Distrikt equivalents) to pass into the dialog, and build a small closure calling a new
     shared helper, `_toggle_roaming_selection(get_current, set_current, key, value)`, which
     flips exactly one key's own membership while preserving every other already-selected one
     (`set_roaming_dok_zones()` etc. REPLACE the whole selection with whatever they're given, so
     naively passing just the one toggled key would have wiped out every other DOK/Distrikt's
     own roaming flag). Toggling on the map immediately updates the SAME live
     `RoamingZonesEditor` instance's own checklist widget (not a copy), so its checkbox state
     and #245's own live device-limits count both reflect the change the moment the context menu
     checkbox is ticked - no separate sync mechanism needed, confirmed reasonable since neither
     picker dialog needs to reflect changes made elsewhere WHILE it's still open (both are
     rebuilt fresh, reading current state, every time their own picker button is clicked).

     Verified: a scripted headless Qt test loads both map builders' actual HTML into a real
     (offscreen) `QWebEngineView`, confirming zero JavaScript console errors and successfully
     calling `toggleRoaming()` (including the "both flags -> hatch fill" code path) and
     `openRoamingContextMenu()` directly; `_toggle_roaming_selection()` is verified to add/remove
     exactly one key while preserving the rest; `DokMapPickerDialog`/`DistriktMapPickerDialog`
     constructed directly (bypassing their own blocking `.exec()`) confirm `_on_title_changed()`
     correctly parses a roaming-toggle title and invokes the callback with the right
     (key, kind, value); and both real construction sites (`ZonesEditor`, `CodeplugWidget`) are
     confirmed to actually wire `dok_zones_editor._roaming_zones_editor` to their own respective
     `RoamingZonesEditor` instance.

247. **Keep operator-supplied 878 preferences separate from other AnyTone templates.**
     The new OptionalSetting values are explicitly for the 878 family. The 868/578 historically
     share its base templates, but this does not establish compatibility with the new operator
     preferences; the 890 already uses a different format. Overlay only OptionalSetting for
     878 models and preserve the supplied/reference header byte-for-byte, including its
     unusual trailing columns, rather than guessing a corrected CPS schema.

248. **Exclude geometry-free and inside-only zones from overall ETA samples.**
     Only completed uncached zones with geographic support points and external candidates
     contribute elapsed time and sample count. A zone that evaluated external candidates but
     accepted none still counts: it incurred actual coverage work. Completion counters remain
     independent of ETA sampling; zones without usable geometry never enter coverage jobs.

249. **GPS-Roaming zone references use zero-based positions, not Zone.CSV row numbers.**
     The actual DH8VV-878 export contains Neumarkt at No. 13, Freenet at 14, and Marine at 15.
     Its GPS circle (49 degrees 15 minutes 11 seconds N, 11 degrees 28 minutes 12 seconds E,
     18620 m) referenced 13, but CPS displayed Freenet. This establishes the one-position
     error in the earlier interpretation. Emit 12 for Neumarkt and retain one-based normal
     zone row numbers. Freenet/Marine have no generated GPS circles. A reported further shift
     on repeated import remains unverified; it needs a fresh CPS import to distinguish
     import-state behavior from the corrected export.

250. **OptionalSetting is a verified exception to importing the complete AnyTone LST.**
     The eimer5/eimer6 exports were byte-identical despite a PF1 assignment change. Importing
     the CPS-generated export cleared all keys; removing only OptionalSetting from the LST
     and decrementing its count preserved them. Keep the personalized CSV available, but
     make its LST inclusion a default-off AnyTone device setting with an explicit warning.
     This avoids silently sacrificing key assignments to apply a startup banner.

251. **The codeplug map's own zone-select list defaults ONLY DOK-Zonen on (Roaming-Zonen
     off), and gained a new "GPS-Roaming-Zonen" group visualizing every GPS-Roaming-flagged
     zone's own exact geofence circle (geo-/OV-/Distrikt-zones alike), plus a per-heading
     "an"/"aus" button pair for every group.** Explicitly requested: "In der karte zum coplug
     per default nur die dok zonen aktivieren. die roamingzonen nicht. weiterhin anbieten, auch
     die durch die geo-zonen definierten Kreise zu visualisieren durch auswahl wie eine geo oder
     roamingzone links in der liste. Köpfe um alle zonen eines typs gesammelt an und
     auszuschalten. aktuell nur alle an/alle aus." Scope for the GPS-circle overlay confirmed via
     `AskUserQuestion`: "All GPS-Roaming zones (geo + DOK + Distrikt)", not just geo-zones.

     Defaults: "DOK-Zonen" flipped False->True, "Roaming-Zonen" flipped True->False - reasoning:
     now that a DOK/Distrikt zone can be individually DMR-roaming-flagged (see #244), the SAME
     physical zone routinely appears under both its own heading and "Roaming-Zonen" at once by
     default, looking like an accidental duplicate; defaulting Roaming-Zonen off avoids that.
     "GEO-Zonen"/"Distrikt-Zonen" stay on by default, unchanged - the earlier "Distrikt outline
     by default, individual OV cells opt-in" reasoning (`CodeplugChannelsMapPanel.
     _refresh_zone_select_list()`'s own prior docstring) still applies and wasn't touched. The
     new "GPS-Roaming-Zonen" group defaults off, same "opt-in overlay" reasoning as
     Roaming-Zonen now has.

     New `codeplug._gps_roaming_zones_to_map_payload(gps_roaming_zones)` (lives in codeplug.py,
     not config_gui.py - same "cpgen.py's own `_build_view_snapshot()` needs the exact same
     transform for a saved map snapshot" reasoning `_dok_voronoi_zones_to_map_payload()`'s own
     docstring already gives) turns each `Codeplug.gps_roaming_zones` entry into a payload with
     a SINGLE point (its own center) and its own real `radius_km` - drawn by the EXISTING
     point+circle renderer in `_build_map_html()`'s zone loop completely unmodified (a
     GPSRoamingZone already IS an exact circle, no hull/approximation needed the way a DMR
     roaming zone's own payload needs one from member repeaters), tagged `"is_gps_roaming"` for
     its own fixed color (`_DOK_ZONE_GPS_ROAMING_COLOR`, the same blue already used for the
     DOK-/Distrikt-picker maps' own GPS-Roaming color - see #246) and its own legend line.
     Deliberately NOT fed into `config_gui._zone_coords_for()`'s own channel-filter-tier
     matching (unlike a real DOK/Distrikt/DMR-roaming zone) - its "points" is a synthetic circle
     center, not a real member repeater's coordinate, so there is no sensible "which channels
     does this cover" question to answer for it; it is a pure visual geofence overlay. Wired
     into both places that build this zone-payload list: `CodeplugChannelsWorker.run()`'s own
     live preview AND `cpgen._build_view_snapshot()`'s saved-to-disk snapshot (the "Codeplugs
     anzeigen" viewer's own "Karte" tab reads only that snapshot, never rebuilding live - it
     would otherwise silently never have shown this new group at all, the same "missing from the
     saved snapshot" gap OV-/Distrikt-Voronoi zones themselves had before their own equivalent
     fix). `config_gui._zone_kind()` gained its own
     "gpsroaming" kind, keeping a GPS-Roaming zone's own row a distinct, independently
     selectable identity even when it shares an exact name with its originating zone.

     Per-heading bulk toggle: each heading in `_refresh_zone_select_list()` is now a genuine
     `QListWidgetItem` with an embedded `QWidget` (via `setItemWidget()` - a header row was
     previously plain, non-interactive bold text) holding the heading label plus "an"/"aus"
     buttons, each wired (via a default-argument closure capturing that heading's own row keys)
     to a new shared `_set_zones_selected(keys, selected)` - alongside, not instead of, the
     existing global "Alle an"/"Alle aus" pair below the whole list.

     Verified: a scripted headless Qt test confirms the five groups' own new default-checked
     states exactly (GEO/Distrikt on, Roaming/GPS-Roaming off, DOK now on), that every header row
     has its own embedded button widget, and that clicking one heading's own "aus"/"an" button
     toggles only that heading's own rows, leaving every other heading's own rows untouched; a
     live (offscreen) `QWebEngineView` load of the updated `_build_map_html()` output with a
     GPS-Roaming zone produces zero JavaScript console errors; and an end-to-end
     `generate_zones()` run (a GPS-Roaming-flagged geo-zone) confirms
     `_gps_roaming_zones_to_map_payload()` correctly turns the resulting `Codeplug.
     gps_roaming_zones` entry into a payload with the exact configured center/radius.

252. **qdmr is an additional final-table exporter, with explicit device support.**
     `python/qdmr.py` adapts native CSV channel rows rather than rerunning channel/zone
     algorithms. This preserves backend-specific timeslots, scan assignments and synthetic
     APRS channels. Shared codeplug contacts/receive groups are linked by numeric/type
     identity; YAML uses generated IDs rather than CPS row offsets. The allowlist covers
     cpgen's supported AnyTone 868/878/578 families and OpenGD77 firmware models, and excludes
     890/Hytera. The ordinary directory/ZIP writer writes the additional `qdmr/` paths.
     The generated usage notes explicitly identify omitted automatic APRS reporting,
     GPS roaming circles and optional/key settings. A valid channel/list configuration is
     not advertised as a lossless conversion of all CPS settings or as preserving existing
     radio settings. Format references: qdmr's `test/data/config_test.yaml`,
     `test/data/opengd77_simple_config.yaml`, `lib/channel.hh` and `lib/radioinfo.cc`.

253. **Partition repeatermap's region response before country merging.**
     The real shared cache contained 1,437 rows from ten countries, including 228 foreign
     rows previously forced to Germany by `build_country_repeaters()`. The source does not
     provide a country field. `RepeaterMap.get_country()` now uses a shared fixed-station
     callsign-allocation lookup (ITU Appendix 42; HB0 distinguished as Liechtenstein), on
     both downloads and cached reads. It contributes only matching records to each selected
     country. Unknown/portable calls are reported and omitted instead of guessed as Germany.
     The same API feeds source comparison, whose persisted fingerprint now includes an
     assignment version. Existing alphabetical country packing and configured country
     selection remain authoritative. No raw cache rewrite or network refresh is required.
     Verified offline with every existing raw row, per-country merge/comparison and 76
     alphabetical zones: no mixed-country zone and no lost raw row in this cache. Separate
     synthetic checks cover downloads, aliases, HB0, 5P and unknown-call reporting.

254. **A combined FM channel's own multiple link-node networks (see #241) now concatenate
     in a fixed order - EchoLink, AllStar, IRLP - not alphabetically.** Explicitly requested:
     "wenn FM netzwerk im kanalbnamen zusammengefasst werden, dann sortierung immer echolink,
     allstar, irlp" - alphabetical order would have put AllStar before EchoLink (e.g.
     "DB0XYZ-70ASELIRL" instead of the now-correct "DB0XYZ-70ELASIRL"). New
     `repeaters._fm_network_sort_key()` (alongside `FM_NETWORK_ABBREVIATIONS`) implements this
     fixed `_FM_NETWORK_ORDER = ("EchoLink", "AllStar", "IRLP")` - a network not in that tuple
     (WIRES-X, or any future addition) sorts after all three, alphabetically among itself.
     `codeplug._build_channels()` re-sorts `mode_networks` with this key ONLY for the FM
     multi-network-collapse branch (`mode == "FM" and len(mode_networks) > 1`) - every other
     mode's own network fan-out (DMR's BrandMeister/DMR+/etc.) keeps its original alphabetical
     order, since no fixed order was requested for those and their per-network channels don't
     get concatenated into one label at all. Applied to BOTH the channel name label
     (`_combined_fm_network_label()`) and the "+"-joined `GeneratedChannel.network` attribute
     (e.g. "EchoLink+AllStar+IRLP") - the same readability reasoning covers both, and nothing
     in the request called for two different orderings between them. Verified: a repeater on
     all three networks produces `network == "EchoLink+AllStar+IRLP"` and a name starting
     "...ELASIRL..." (fixed order, confirmed NOT "...ASELIRL..."); a two-network combination
     (EchoLink+IRLP, no AllStar) still keeps EchoLink first; and a single-network repeater is
     completely unaffected.

255. **radioid.net/geoapi.world's own optional API-token/key fields (General-Tab) gained a
     tooltip explicitly stating they work fine without one (anonymous request, a token/key only
     raises the rate limit) - unlike repeaterbook.com/repeatermap.de right above them, which
     already had a tooltip explaining the OPPOSITE (no token means that source is skipped
     entirely).** Explicitly requested: "bei radioid ist kein token hinterlegt. bei geoapi auch
     nicht. ausgabe korrigieren, ist bei denen beiden auch nicht notwendig. sie können auch so
     abgefragt werden. repeaterbook und repeatermap brauchen ein token, sonst werden sie
     übersprungen." Investigated the two other candidate explanations first (both already
     correct in current source, so no code CHANGE was needed for either): `refresh_secret_fields()`'s
     `hint.setVisible(bool(stored))` already hides the "🔒 ... hinterlegt" hint whenever the
     field is genuinely empty (confirmed `secret_store.encrypt("")` round-trips to `""`, not
     some noisy always-truthy blob); and `radioid.check_connectivity()`/`geoapi_world.
     check_connectivity()` already never return `"skipped"` for a missing token/key (their own
     docstrings already say so) - only `repeaterbook.check_connectivity()`/`repeatermapde.
     check_connectivity()` do, correctly, matching the user's own contrast. The only real,
     addressable gap was the missing "this one's optional and works anyway" tooltip itself.

256. **HTTP 429 rate-limit messages (repeaterbook.com/radioid.net) now explain WHAT an
     HTTP 429 actually means, not just that one happened.** Explicitly requested: "die http 429
     sperre in den fehlermeldungen inhaltlich erläutern." Both modules' own rate-limit exception
     messages, and radioid's own `check_connectivity()` "skipped" status text, used to lead with
     a bare technical fact ("repeaterbook.com is rate-limited until ...", "HTTP-429-Sperre noch
     X Minuten aktiv") - in English for repeaterbook.com/radioid.net's own raised exceptions
     (inconsistent with the rest of this German-language GUI) and, even where already German,
     never explaining that HTTP 429 itself means "too many requests in a short time" rather than
     some cpgen-side problem. New shared `_RATE_LIMIT_EXPLANATION` constant in each module
     (`repeaterbook.py`/`radioid.py` - not shared between the two modules themselves, since
     `repeaterbook.py` cannot import from `radioid.py` or vice versa without an unwanted
     cross-dependency, and the two sentences differ slightly - cooldown duration, source name)
     is now prefixed onto every rate-limit message: `RepeaterBookRateLimitedError`'s own two
     raise sites, `RadioidRateLimited`'s raise site and its matching `warnings.warn()`, and
     `radioid.check_connectivity()`'s own "skipped" status string - the existing technical
     detail (timestamp, remaining time, raw HTTP body/headers) still follows it, for a bug
     report or curious technical user, just no longer leads with it. These messages reach the
     user two ways: directly, if a live generation run hits an active cooldown or a fresh 429
     (propagates as `RepeaterBookError`/`RadioidError`); and via config_gui.py's own "Zugänge
     prüfen" connectivity check, which just displays `str(exception)` (or the "skipped" tuple's
     own message) verbatim - both automatically pick up the improved text with no separate
     config_gui.py change needed. Verified: a scripted, forced-cooldown `RepeaterBook._download()`
     call raises a message containing "HTTP 429", "zu viele Anfragen", and "keine Störung von
     cpgen"; and a scripted, forced-cooldown `radioid.check_connectivity()` call returns
     `("skipped", ...)` with the same explanatory content plus its own accurate remaining-minutes
     figure.

257. **Each of the four stored API-token/key fields (repeaterbook.com/repeatermap.de/
     radioid.net/geoapi.world, General-Tab) gained its own "🗑 Löschen" button, shown only
     alongside its own "🔒 ... hinterlegt" hint.** Explicitly requested: "jeweils ein knopf zum
     löschen der gespeicherten API-Keys einbauen". Before this, the only way to make a stored
     token/key actually go away was to type something else over it (an empty field always meant
     "keep whatever's already stored" - see `_resolve_secret()`'s own docstring) - there was no
     way to genuinely clear one back to "not configured" from the GUI at all. New
     `_delete_stored_secret(storage_key, edit, hint, delete_btn)` clears `_stored_secrets[
     storage_key]` itself (not just the edit field, which is already empty whenever the button
     is even visible) - `_resolve_secret()`'s own "empty field falls back to _stored_secrets"
     path then has nothing left to fall back to, so `values()` genuinely omits that token/key on
     the next save instead of silently keeping the old one. `refresh_secret_fields()` (already
     responsible for the hint's own visibility) now toggles the matching delete button
     alongside it, so both always agree on whether there's currently anything to show/delete.
     Verified with a scripted `GeneralTab`: loading two stored secrets shows both hints/delete
     buttons; clicking one's own delete button hides only that hint/button, clears only that
     one's `_stored_secrets` entry, and leaves the OTHER secret's own hint/button/stored value
     completely untouched; and the next `values()` call correctly omits the deleted key's own
     section entirely while still writing back the untouched one.

258. **A freshly saved `geoapi_world.api_key` now actually takes effect for the rest of the
     CURRENT session, not just after restarting the app - `_geoapi_world_client()`'s own
     process-wide cached singleton is now invalidated after every save and after loading a
     different config file.** Explicitly reported: "Die neuen Token werden nicht übernommen."
     Root cause: `_geoapi_world_client()` builds its `geoapi_world.GeoApiWorld` client ONCE, on
     first use (the first geo_zones/OV-Frequenzen place-name lookup this whole process ever
     makes), from whatever `CpgenConfig.load()` returned AT THAT MOMENT - and never rebuilds it
     afterward, for the rest of the process's lifetime. A user who saved a new `api_key` after
     that first lookup had already happened would keep hitting the SAME stale client (empty or
     old key) for every geocode this session, even though the file on disk already had the new
     key - `save_file()` itself worked correctly the whole time (verified separately: `values()`
     correctly captures a freshly typed token via `_resolve_secret()`), so nothing was actually
     lost, it just silently never took effect live. New `_reset_geoapi_world_client()` clears
     the module-level singleton back to `None`, called from `MainWindow.save_file()` (right
     after a successful save, alongside the existing `refresh_secret_fields()` call) and from
     `MainWindow._populate()` (loading a different config file, which may have its own,
     different key) - the next `_geoapi_world_client()` call after either rebuilds fresh from
     the CURRENT config. `radioid.py`/`repeaterbook.py`/`repeatermapde.py` clients were checked
     too and don't have this problem: `ConnectivityCheckWorker.run()` and every other call site
     construct a fresh client per call, never caching one across saves.

     Also explicitly requested, addressing the surrounding confusion rather than just the root
     cause: "hinweis, dass man speichern muss, um die neuen tokens zu setzen" - a persistent
     (not just hover-tooltip) label now sits above the repeaterbook.com/repeatermap.de/
     radioid.net/geoapi.world token section explaining that a newly typed token/key only
     becomes the actual stored value once the configuration is saved, and that the "🔒 ...
     hinterlegt" hint until then still describes the last SAVED state, not what's currently
     typed - the exact ambiguity that made a successfully-saved token look like it "wasn't
     accepted" before the next save's own `refresh_secret_fields()` call caught up.

259. **`ManualChannelDialog`'s wide_band row is now labeled "Bandbreite (nur FM):"
     instead of "Kanalabstand (nur FM):", and a brand-new manual DMR channel's own color code
     now defaults to 1 instead of "(keine)".** Both explicitly requested: "manueller kanal
     statt kanalabstand besser bandbreite" and "bei manuellen dmr kanälen den color code per
     default auf 1 setzen". The row's own widget (`wide_band_combo`, choices "12,5 kHz
     (Standard)"/"25 kHz") was always about channel BANDWIDTH (`manual_channels.
     ManualChannelSpec.wide_band`/`repeaters.Repeater.wide_band`/`codeplug.GeneratedChannel.
     wide_band` - the same "Band Width"/"Bandwidth (kHz)" CSV column every other repeater's
     channel already uses), never about channel SPACING (the frequency step between adjacent
     channel slots) - the row's own label was simply the wrong term for what it already
     controlled; no behavior change, pure label fix. The color-code default only applies to a
     BRAND NEW dialog (`ManualChannelDialog.__init__`) - `load()` (editing an existing entry)
     always overwrites it with whatever was actually saved, including "(keine)"/0 if that's
     genuinely what an existing entry has, so no already-saved data is affected; 1 is the
     conventional default color code most real DMR repeaters use. Verified: a fresh dialog's
     own `color_code_spin.value() == 1`; loading an existing entry with no saved `color_code`
     still shows "(keine)"/0; loading one WITH a saved `color_code` shows that exact value; and
     the row's own label now reads "Bandbreite" in the constructed form.

260. **Verified (no code change needed): a manual channel with real geo-coordinates is
     already correctly considered for every zone kind - country/prefix, geo-zones, AND
     OV-/Distrikt-Voronoi zones - exactly like a live-fetched repeater.** Investigated in
     response to: "wenn manuelle kanäle geo-koordinaten haben, dann bei der generierung aller
     zonen berücksichtigen." `manual_channels.ManualChannelSpec.to_repeater()` already produces
     a plain `repeaters.Repeater` (with real `latitude`/`longitude` whenever configured,
     tagged only via `sources={"manual": True}`) that `repeaters.build_country_repeaters()`
     merges into the SAME per-country repeater list every other source contributes to -
     downstream, `codeplug.generate_zones()` never special-cases a manual-channel-derived
     `Repeater` at all (nothing in `_repeaters_in_geo_zone()`/`_assign_nearest_site()`/
     `_dok_group_data()` checks `sources`), so it's genuinely indistinguishable from a live one
     by the time zone assignment runs - the ONLY way it's ever excluded from country/geo/DOK
     zones is the same OPT-IN "manual_channels_zone" exclusive-membership flag every other
     "has its own dedicated zone" channel kind (OV, hotspot, license-free, CALL-APRS) already
     uses, and that's off by default. Verified end-to-end with a scripted `generate_zones()`
     call: a manual FM repeater with real coordinates inside a configured geo-zone's radius AND
     near a selected Ortsverband's own Voronoi cell correctly appears in that geo-zone, that
     DOK-Voronoi zone, AND its own country/prefix zone, all three at once, with
     `manual_channels_zone` left at its own default (off).

261. **`qdmr.py`'s TARGETS allowlist now includes AT-D890UV (reusing the plain `d878uv`
     target), even though qdmr itself lists no AT-D890UV-specific target at all - and, in fixing
     this, found and fixed a real bug in the existing DMR-contact-name lookup that would have
     made this crash for AT-D890UV, and any other model with the same column-naming
     difference.** Explicitly requested: "bau die qdmr datei auch für das 890, obwohl das
     aktuell noch nicht untestützt wird. bau es wie das 878." A README.md warning paragraph
     (new `_UNOFFICIAL_TARGETS = {"AT-D890UV"}`) makes clear this specific model/target pairing
     isn't an officially confirmed qdmr match, on top of the export's own normal caveats.

     Root cause of the crash this surfaced: `build_files()` read `row["Contact"]` unconditionally
     for every AnyTone digital channel's own contact name - but `anytone.AnytoneModel.
     contact_column_name` (its own docstring: "Channel.CSV's digital-contact column is named
     'Contact' on every model except the AT-D890UV, which alone calls it 'Contact/Talk Group' -
     same content") already documents that this ONE model genuinely uses a different column
     name for the exact same field - confirmed live: an AT-D890UV `Channel.CSV` digital row has
     no `"Contact"` key at all, only `"Contact/Talk Group"`, while AT-D878UV's has `"Contact"`
     but no bare `"Contact/Talk Group"`. `build_files()` now resolves `ANYTONE_MODELS[codeplug.
     device_type].contact_column_name` once up front and reads that column instead of the
     hardcoded `"Contact"` literal - fixes AT-D890UV without touching the already-working
     878/868/578 family (whose own `contact_column_name` default is still `"Contact"`), and
     stays correct automatically for any future model that reuses this same per-model field one
     way or the other, without needing its own qdmr.py-side special case.

     Verified: a scripted end-to-end `generate_zones()` -> `Anytone.build_codeplug()` ->
     `qdmr.build_files()` run for AT-D890UV (previously an immediate `KeyError: 'Contact'` on
     its first digital channel) now succeeds, producing a correctly-resolved DMR contact
     (`{"name": "8/Regional", "number": 8}`, matching the codeplug's own resolved default
     talkgroup) in the generated `codeplug.yaml`; the SAME scripted run for AT-D878UV (the
     already-supported case) is confirmed unaffected, producing the identical channel/contact
     shape as before this change.

262. **New `python/i18n.py` module: a generic DE/EN localization mechanism for
     config_gui.py's UI, plus a "Sprache" menu (Tools) to switch between German, English and
     "Systemsprache" (auto-detect from the OS locale).** Explicitly requested: "bau eine
     generische lokalisierung für sämtliche texte in der UI. Generiere eine deutsche und einen
     englische lokalisierung. bau ein language menüpunkg in tools, mit dem man zwischen den
     unterstützten sprachen und einer autoauswahl der Sprache des Betriebssystems auswählen
     kann. Neue regel: UI-Texte immer in allen sprachen erzeugen." Given the file's size
     (14,000+ lines, several thousand hardcoded German strings), asked the user to choose a
     rollout strategy up front rather than guessing; they picked "Infrastructure + incremental
     migration": build the `tr()` mechanism, the language menu and persistence now, prove it
     end-to-end on one slice of the UI, and migrate the rest of the file incrementally in later,
     separate commits - this entry covers only that first slice.

     Deliberately a plain, source-text-keyed catalog (German source strings are literally the
     dict keys) rather than Qt's own `.ts`/`.qm` Linguist toolchain - keeps every translation a
     plain, greppable, git-diffable Python dict entry with no extra build step or binary
     artifact. `tr(text)` returns `_CATALOG_EN[text]` when English is active, else `text`
     unchanged (covers both "German is active" and "no translation exists yet for this exact
     string" - a not-yet-migrated string is simply not translated instead of raising or showing
     nothing). New project-wide rule this same request establishes: "UI-Texte immer in allen
     sprachen erzeugen" - any `tr()`-wrapped string, new or changed, gets its `_CATALOG_EN`
     entry updated in the SAME change, so an orphaned catalog entry (leftover after a German
     source string itself changes) should stay rare, and is harmless either way.

     Language preference ("system"/"de"/"en") persists to the same `cpgen-settings.yaml`
     (`USER_SETTINGS_PATH`) config_gui.py's own "recent_files" already uses, via a plain
     read-modify-write merge (never clobbers other keys already in that file) - read/written
     directly via `yaml.safe_load`/`yaml.safe_dump`, NOT through config_gui.py's own
     `load_yaml()`/`save_yaml()`, to keep the strict layering rule "i18n.py must never import
     FROM config_gui.py" (same rule this project already applies elsewhere, e.g. cpgen.py can
     import a plain codeplug.py helper but never config_gui.py itself). System-language
     detection via Python's own `locale.getlocale()`/`getdefaultlocale()` (no QApplication
     dependency in the core module): collapses to "de" if the locale starts with "de", else
     "en"; falls back to "de" - this app's own original, always-available default, under which
     every not-yet-migrated string already looks correct - if no locale info is available at
     all.

     The "Sprache" submenu (`MainWindow._build_menu()`, under Tools) is three mutually
     exclusive, checkable `QAction`s (a `QActionGroup`) - Systemsprache/Deutsch/English -
     reflecting `i18n.current_preference()` at startup; picking one calls
     `i18n.set_language_preference()` (persists + re-resolves immediately) and shows a message
     that a restart is needed. Switching language does NOT retroactively retranslate
     already-built widgets - most of the UI isn't behind `tr()` yet, so there is no
     retranslate-the-whole-tree mechanism to hook into; explicitly documented as a known
     limitation of this infra-first phase rather than silently half-working.

     First migrated slice, proving the mechanism end-to-end: the entire menu bar
     (`MainWindow._build_menu()`) and a subset of `GeneralTab`'s own labels (callsign,
     codeplug/cache directories, cache age, HTTP timeout, User-Agent override, the three
     token/key row labels, "Token anfordern" links, "🗑 Löschen" buttons). The rest of
     config_gui.py's hardcoded German strings are migrated incrementally in later, separate
     changes.

     Verified: a scripted check of `i18n.py` directly (default "system" preference, `tr()`
     returns unchanged text with German active and catalog translations with English active,
     an unknown string falls back to the original unchanged, persistence round-trips
     `language` without disturbing a pre-existing `recent_files` key, "system" resolves to a
     valid language, an unsupported preference raises `ValueError`) and a headless Qt test of
     `MainWindow` itself (the "Sprache" submenu exists under Tools with exactly the 3 expected
     entries in order, all checkable, exactly one checked by default ("Systemsprache" on a
     fresh settings file), and triggering "Deutsch" persists the preference via
     `i18n.set_language_preference()`). `python -m pyright python/i18n.py python/config_gui.py`
     reports 0 errors/warnings.

263. **Removed the configurable "Mindestfläche der Zone" (`coverage_min_area_percent`)
     entirely from external-repeater reachability - one reachable H3 cell now suffices, checked
     coarse-then-fine.** Explicitly requested: "konfigurierbare mindestfláche bei der
     relaiserreichbarkeit komplett entfernen. Ein Relais ist erreichbar, wenn es mindestens ein
     sechseck in der zone gibt, aus dem es mit der konfigurierten Mindestqualität erreichbar
     ist. Wenn im grossem sechseck erreichbar, dann ok. Sonst dies grossen sechsecke auf die
     nächste stufe verkleinern." Replaces the former rule (a configurable minimum percentage of
     the zone's H3-resolution-8 support-cell area, weighted by overlap, had to individually
     reach the configured quality - see #179/#181/#182/#206, all now superseded, left in place
     as history) with a pure existence check: is there at least one H3 cell, at any resolution
     this candidate is checked at, whose computed quality (both directions) reaches
     `coverage_min_quality_percent`?

     The user also asked outright: "müssen wir dann die Erreichbarkeitsprüfung in 2 Phasen
     machen? grob und fein?" - the answer turned out to be that this was ALREADY exactly how
     `radiohorizon_zones.py` worked (an adaptive coarse-H3-7-then-fine-H3-8 pass, previously
     used to keep a `±10`-point "stable" quality band from needing full-resolution evaluation
     everywhere - see #206). Reusing that same two-phase shape, just with a different per-cell
     decision: every candidate's coarse (H3-7) cells are checked first; the moment any one of
     them already reaches `coverage_min_quality_percent`, the candidate is accepted immediately
     without looking at anything finer. Only if NONE of them do are that candidate's fine (H3-8)
     children checked one by one, again stopping at the first hit - a rejection now means every
     coarse AND fine cell was genuinely checked and none reached the threshold, not "not enough
     combined area did." `evaluate_cells()` (inside `_evaluate_candidate_inner()`) itself stops
     the moment ANY cell within its current batch (`_CANDIDATE_CELL_BATCH_SIZE = 64`) reaches
     the threshold, so a candidate that succeeds early on genuinely skips computing/looking up
     the rest, not just skipping a summary step after the fact (the OLD area-accumulation code
     also called `evaluate_cells()` eagerly for a whole cell list before its own "break early"
     logic ran, so that former break saved no real computation - confirmed by re-reading it
     during this change).

     `_SupportCell.covered_area_m2` (the per-cell clipped-boundary area weight) is removed
     entirely - nothing needs a cell's area once membership is a plain existence check, not an
     area accumulation - along with `support_areas_m2`, `required_area_m2`,
     `ADAPTIVE_REFINEMENT_MARGIN_PERCENT`, `DEFAULT_MIN_COVERED_SUPPORT_PERCENT`, and
     `minimum_covered_support_percent` as a parameter of `_plan_candidate_cells()`,
     `_prewarm_via_rust()`, `select_repeaters_for_zone()` and `_zone_result_cache_key()`. Gate 2
     (`_plan_candidate_cells()`'s cheap per-cell free-space-loss-vs-link-budget pre-filter,
     needing zero DEM/cache lookups) now rejects a candidate outright the moment NOT EVEN ONE
     cell could possibly reach the configured quality under this generous best-case bound,
     instead of comparing a summed possible-area against a required area - same analytic
     soundness, just keyed to "any" instead of "enough area." `_prewarm_via_rust()`'s own stage-2
     mirror (which decides which coarse cells' fine children to prewarm via Rust before the real
     Python loop runs) now prewarms a candidate's fine children only when NONE of its known
     coarse cells already reached the threshold (previously: only cells landing in the
     `±10`-point "undecided" band) - since we can no longer assume "coarse quality far from the
     threshold means children behave the same way" once ANY hidden fine-grained success matters,
     every fine cell of a not-yet-succeeding candidate must be considered, not just a band around
     the threshold.

     `ZONE_RESULT_CACHE_VERSION` bumped 3 -> 4 (not `ALGORITHM_VERSION`, which is reserved for
     the terrain/path-loss model itself, unaffected here - see its own docstring) to invalidate
     every previously cached zone-repeater-selection result, since the acceptance rule
     fundamentally changed even though the underlying terrain calculations did not.

     GUI: `ZonesEditor` (`config_gui.py`) lost the "Mindestfläche der Zone:" spinbox/row/tooltip
     entirely; the "Mindestqualität Up-/Downlink:" tooltip gained a paragraph documenting the new
     one-cell-suffices, coarse-then-fine rule. `RadioHorizonZoneWorker` and its "Zonenraster"
     preview call site lost the now-nonexistent `minimum_area_percent`/
     `minimum_covered_support_percent` argument. `data/cpgen-config.yaml.example`'s
     `coverage_min_area_percent` documentation and example value are removed.

     Backward compatibility: `Codeplug.generate_zones()` keeps accepting (but ignoring)
     `coverage_min_area_percent` as a parameter - `cpgen.py`'s own real usage of it is gone, but
     `generate_zones(**codeplug.zone_filters)` (`cpgen.py`) would otherwise raise `TypeError` for
     any existing saved config whose `zone_filters` still has this key on disk from before this
     change, exactly the same reasoning already established for `coverage_for_geo_zones` and
     friends staying accepted-but-unused. Verified: `generate_zones()`'s own signature still
     lists it; `ZonesEditor.set_values()` tolerates an old dict still containing the key without
     raising, and `.values()` no longer emits it (self-heals on next save).

     Progress bars needed NO structural changes - `generation_progress.py`'s existing
     `PHASE_LABELS` already read "Ausbreitungsrechnung grob"/"Ausbreitungsrechnung fein" for the
     `prewarm1`/`prewarm2` phases (pre-existing, from the original adaptive-refinement design),
     which is exactly the coarse/fine split this rule reuses; the `reachability` phase's own
     progress unit (candidates completed, not cells) is unaffected by the internal per-candidate
     decision logic changing.

     Verified via a scripted, mocked-cache end-to-end test (`select_repeaters_for_zone()` with a
     fake config-less `ElevationSource` so Rust prewarm skips itself cleanly, and a directly
     pre-populated on-disk path-loss cache standing in for what Rust prewarm would normally
     write): a repeater whose every coarse cell already passes is accepted with zero fine
     refinements logged; a repeater whose coarse cells all fail but exactly one fine child of one
     of them passes is accepted after refining; a repeater failing every coarse AND fine cell is
     rejected. Also verified structurally: `minimum_covered_support_percent` no longer exists as
     a parameter anywhere in `radiohorizon_zones.py`, `_SupportCell` carries exactly
     `(cell_id, lat, lon)`, and `python -m pyright` across every touched file reports 0
     errors/warnings.

264. **First incremental i18n migration slice after #262's infrastructure: all of
     `ZonesEditor` (config_gui.py) wrapped in `tr()`.** Continuing the "infrastructure now,
     migrate incrementally in later, separate commits" plan from #262, at the user's own
     explicit follow-up request ("danach nächsten schritt der lokalisierung ausführen").
     `ZonesEditor` was picked as the next slice since it was already fresh in context (just
     touched by #263) and is reasonably self-contained: every checkbox label, group-box title,
     form-row label and tooltip in the class now goes through `tr()`, including the
     dynamically-built license-free scan-list labels (`"Scanlist PMR446 ({count})"` etc.) and
     the over-limit warning message, each rewritten from an f-string to a `tr("...{placeholder}
     ...").format(...)` call so the exact TEMPLATE (not a per-count-value string) is the
     catalog key. Two pure protocol-name checkboxes ("PMR446", "LPD433") were deliberately left
     unwrapped - identical in both languages, wrapping would add pure catalog noise. The
     `split_zones_by_combo`'s own items ("(keine)"/"mode"/"network") were deliberately NOT
     translated either: `"mode"`/`"network"` are stored directly as the `split_zones_by` config
     value (`.currentText()` read straight into `zone_filters`), and `"(keine)"` is compared by
     identity as the "unset" sentinel in the same code - translating any of them would silently
     break existing saved configs and the sentinel comparison, not just relabel the UI.

     Verified: a headless Qt test built `ZonesEditor` once under each of "de"/"en", collected
     every `QGroupBox.title()`/`QCheckBox.text()`/`QLabel.text()` plus every non-empty
     `.toolTip()` recursively, and spot-checked known English translations appear under "en" and
     the untranslated German originals do not; a separate check toggled the PMR446/Freenet
     checkboxes live and confirmed the dynamic count-carrying labels
     ("Scan list PMR446 (1)" etc.) render with the live count substituted into the translated
     template. `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

265. **Second incremental i18n migration slice: `HotspotZoneDialog`/`HotspotZonesEditor`
     (config_gui.py) wrapped in `tr()`.** Continuing #262/#264's incremental plan - dialog
     window title, "Name:" field label, callsign-list add-label, the "Rufzeichen (jeweils
     aktuelle BrandMeister-Hotspots):" hint, the missing-fields warning title/message, the
     table's "Name"/"Rufzeichen" column headers, the add/edit/remove button labels, and the
     "Ohne Eintrag: automatisch eine..." explanatory hint below the table all now go through
     `tr()`. Several catalog entries here ("Name", "Bearbeiten", "Entfernen", "Rufzeichen") are
     deliberately generic, reusable button/column labels rather than hotspot-specific text -
     later migration slices for other editors sharing the same button/column conventions can
     reuse these same catalog entries rather than duplicating them.

     Verified: a headless Qt test built both `HotspotZoneDialog` and `HotspotZonesEditor` under
     "en" and confirmed the window title and table column headers translate correctly, then
     rebuilt both under "de" and confirmed the original German text is unchanged.
     `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

266. **Fourth incremental i18n migration slice: `GeoZoneDialog`, `GeoZonesEditor` and
     `GeoZonesMapWindow` (config_gui.py) wrapped in `tr()`.** Continuing #262/#264/#265's
     incremental plan, at the user's own explicit "mach schrittweise weiter bis du fertig
     bist" (keep going step by step until done). Covers every field label, checkbox, tooltip,
     group-box title, button, table column header and message box in all three classes,
     including the dynamic "🛰️ Relais laden und anzeigen ({count} gefunden)" button label
     (rewritten from an f-string to a `tr("...{count}...").format(...)` call, same pattern as #264's scan-list labels). `self.mode_combo.addItems(["area", "waypoints"])` stays
     untranslated - these are stored directly as the zone's own `mode` config value, same
     "never translate a value read back into the saved config" rule already applied to
     `split_zones_by`'s combo items in #264. `_unique_clone_name()`'s generated "(Kopie)"/
     "(Kopie {suffix})" suffix also stays untranslated - it becomes part of the cloned zone's
     own NAME (user data persisted in the config), not a fixed UI label.

     Several catalog entries here are shared verbatim across `GeoZoneDialog` and
     `GeoZonesMapWindow` (both have their own "Karte:"/"🛰️ Relais laden und anzeigen"/"Relais
     anzeigen"/"Kanalnamen anzeigen" controls with near-identical wording) - each exact source
     string only needs ONE catalog entry regardless of how many classes use it verbatim; where
     the two dialogs' own tooltip wording genuinely differs (singular "dieser Zone" vs. plural
     "irgendeiner der Zonen"), both variants got their own separate entry instead of forcing a
     shared key onto slightly different text.

     Verified: a headless Qt test built `GeoZoneDialog`/`GeoZonesEditor`/`GeoZonesMapWindow`
     under "en" and confirmed window titles, table headers (`["Name", "Active", "Mode", "Radius
     (km)", "Points", "Channels", "Warning"]`), and spot-checked button/tooltip translations;
     rebuilt all three under "de" and confirmed the original German table headers/window titles
     are unchanged. A first test run caught a real gap - the bare `GeoZonesEditor` table-header
     string `"Modus"` (no trailing colon, distinct from the form-label `"Modus:"` already
     catalogued) had no catalog entry and silently fell back to German under "en" - fixed by
     adding its own entry, a concrete example of why this project verifies with an ACTUAL
     constructed widget rather than trusting the wrapped-call-sites review alone.
     `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

267. **Next incremental i18n migration slice: `DokMapPickerDialog`, `DistriktMapPickerDialog`
     and `DokZonesEditor` (config_gui.py) wrapped in `tr()`, including user-facing text embedded
     in generated map HTML/JS, not just native Qt widgets.** Continuing #262/#264-266's
     incremental plan, at the user's own explicit "mach schrittweise weiter bis du fertig bist".

     Found and fixed a real architectural gap while doing this: `_DOK_ROAMING_LEGEND_HTML` was a
     MODULE-LEVEL constant, built once via an f-string at `config_gui.py`'s own import time -
     long before `main()` ever calls `i18n.load_language_preference()`. Wrapping its embedded
     "Normal"/"DMR- + GPS-Roaming" legend labels in `tr()` as-is would have been a lie: `tr()`
     would always resolve against whatever language happened to be active at import time
     (always "de", the module-level default, since the real preference hasn't loaded yet),
     and switching language later would never change this text no matter how many times a
     picker dialog was reopened. Fixed by turning it into a function, `_dok_roaming_legend_html()`,
     called from `_build_dok_picker_map_html()`/`_build_distrikt_picker_map_html()` each time a
     picker dialog actually opens - well after startup - so `tr()` resolves against the
     currently active language every time, not a frozen import-time snapshot. This is a general
     rule for the rest of this migration, not specific to this one constant: any hardcoded
     string baked into a MODULE-LEVEL constant via an f-string can never participate in
     language switching and must become a function (or be moved inside a method/call site)
     before `tr()`-wrapping it does anything real. The dialog-embedded popup hint ("Erst per
     Klick als Zone auswählen...") and the two pickers' own bottom-left hint text were already
     inside functions called at render time (`_dok_roaming_map_script()`/the two
     `_build_*_picker_map_html()` functions themselves), so those needed no such restructuring,
     just the `tr()` wrap itself.

     `DokZonesEditor`'s per-row DOK/Distrikt NAMES themselves (`distrikt_label = QLabel(distrikt)`,
     each individual OV checkbox's own `f"{dok} {ortsverband}"` label) stay untranslated -
     real DARC-DOK.yaml data (Distrikt/Ortsverband names), not fixed UI chrome, same "never
     translate a value that IS the data, only the label describing it" rule already applied to
     zone names/mode combo values in earlier slices. "DMR-Roaming"/"GPS-Roaming" themselves also
     stay untranslated everywhere in this slice (both the legend and the popup checkbox labels) - this project already treats them as fixed, hybrid German/English technical terms even in
     otherwise-German UI text elsewhere (e.g. existing `RoamingZonesEditor` titles), not
     translatable prose.

     Verified: a headless Qt test built `DokZonesEditor` under "en" (this dev machine has a real
     DARC-DOK.yaml, so the full picker/bulk-button UI - not just the "no DARC-DOK.yaml" fallback
     path - was actually exercised) and spot-checked known English translations; separately
     confirmed `_dok_roaming_legend_html()` itself returns different text depending on the
     CURRENTLY active language at call time (not a frozen import-time value), and that
     `DokMapPickerDialog`/`DistriktMapPickerDialog`'s own window titles translate correctly.
     `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

268. **Next incremental i18n migration slice: `RoamingZonesEditor` (config_gui.py, plus its
     `_build_roaming_checklist_box()` helper) wrapped in `tr()` - this completes every widget
     embedded inside `ZonesEditor` (the last of #264/#266/#267's remaining siblings), at the
     user's own explicit "mach schrittweise weiter bis du fertig bist".** Covers all six
     DMR-/GPS-Roamingzone checklist box titles (Geo-/DOK-/Distrikt-Zonen x DMR/GPS), the shared
     "Alle aktivieren"/"Alle deaktivieren" buttons, the BrandMeister-cluster catalog's status
     label/reload button/tooltip/group title, and the live device-limits label - the last of
     these needed FOUR separate f-string-to-`tr("...{ph}...").format(...)` conversions (one per
     sentence fragment: the roaming-zone count, the per-zone repeater cap, the total-channel
     cap, and the GPS-roaming line), since each fragment is conditionally included and
     independently worded.

     Verified: a headless Qt test built `RoamingZonesEditor` under "en" and spot-checked
     checklist-box titles/buttons/cluster-catalog tooltip translate correctly (this construction
     also triggers a real, non-blocking BrandMeister cluster fetch in the background - the test
     only asserts the label's own initial "Loading..." text, not the fetch's eventual result,
     so it stays fast and network-independent); separately called `set_device_limits(...)` with
     concrete numbers and confirmed the assembled label ("DMR roaming zones (AT-D878UV): 0 of
     max. 10 roaming zones selected, max. 16 repeaters per roaming zone, max. 100 roaming
     channels total (after dedup). | GPS roaming zones (AT-D878UV): 0 of max. 5 selected.")
     renders correctly with live values substituted into the translated templates; rebuilt under
     "de" and confirmed the original German checklist titles are unchanged.
     `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

269. **Next incremental i18n migration slice: the foundational shared widgets
     (`StringListEditor`, `MultiColumnStringListEditor`, `OptionalInt`, `KeyValueEditor`,
     `AprsTalkgroupsEditor`, `ContactsEditor`, `ContactsTab`, `TalkgroupsEditor`) wrapped in
     `tr()`.** Continuing #262/#264-268's incremental plan. These are reused across many other
     not-yet-migrated tabs/dialogs, so migrating them now means every future caller inherits
     correct localization for their shared chrome (Add/Edit/Remove buttons, table headers) for
     free, rather than needing to touch them again later.

     Found and fixed TWO more instances of the same "frozen at class-definition time" bug class
     first caught in #267 (`_DOK_ROAMING_LEGEND_HTML`): - `StringListEditor`/`MultiColumnStringListEditor`/`KeyValueEditor`'s own `add_label`/
     `key_label` PARAMETERS defaulted directly to a literal string (`add_label: str = "Wert"`) - a default argument value is evaluated once, at class-body execution (this module's own
     import), so `add_label: str = tr("Wert")` would have frozen at whatever language was
     active at import time (always "de") forever, regardless of later language switches.
     Fixed by defaulting to `None` and resolving `tr("Wert")` inside `__init__`'s own body
     instead, where it runs fresh every time an instance is constructed. No caller anywhere
     in the codebase relied on the default value (all pass an explicit label), confirmed by
     grep before making this change - the fix is purely forward-looking, not a live bug fix. - `KeyValueEditor.NONE_VALUE_TEXT` and `AprsTalkgroupsEditor.NETWORKS_HELP`/`REPEATERS_HELP`
     were plain CLASS-LEVEL string constants, also evaluated once at import time, and each was
     read both from inside their own class and externally (`KeyValueEditor.NONE_VALUE_TEXT`
     from `AprsTalkgroupsEditor`'s own docstring/tooltip text; `AprsTalkgroupsEditor.
     NETWORKS_HELP`/`REPEATERS_HELP` from `AprsTalkgroupsTab`, a different class entirely) -
     turning them into instance properties alone wouldn't fix the external, class-level access
     pattern. Fixed by converting all three into `@staticmethod`s (`none_value_text()`,
     `networks_help()`, `repeaters_help()`), callable identically as `self.none_value_text()`
     or `KeyValueEditor.none_value_text()` (same for the other two), each resolving `tr()`
     fresh on every call. Established as a general rule going forward for the rest of this
     migration: any class-level constant or default-argument value containing a `tr()`-wrapped
     string must become a function/method instead, never stay a plain frozen value.

     `ContactsEditor`'s own type-selector combo box ("Rufzeichen"/"DMR-ID") used to compare
     `combo.currentText()` directly against the literal `"DMR-ID"` to decide which dict shape
     `values()` produces - translating the displayed text alone would have silently broken that
     comparison under English (comparing against a German literal that no longer matches what's
     displayed). Fixed properly rather than left unwrapped: the combo's items now carry a
     stable, untranslated `itemData` (`"callsign"`/`"dmr_id"`) alongside their translated
     display text, and the comparison switched to `combo.currentData() == "dmr_id"` - the same
     "translate the label, never the value it's keyed by" rule already applied to stored config
     values elsewhere in this migration, just needing an actual code change here (item data)
     rather than only skipping the wrap.

     Verified: a headless Qt test built one instance of every touched class under "en" and
     confirmed: `StringListEditor`/`MultiColumnStringListEditor`'s own default `add_label`
     resolves to "Value" (not frozen German); `KeyValueEditor`'s default `key_label` resolves to
     "Network" and its table header embeds the live-translated `none_value_text()`;
     `AprsTalkgroupsEditor.networks_help()`/`repeaters_help()` return English text matching what
     the actual constructed widget's own tooltip shows; `ContactsEditor`'s table headers
     translate while `_add_row("dmr_id", ...)` + `.values()` still round-trips to
     `{"dmr_id": 123, "name": "Test"}` correctly (confirming the combo-data fix works); rebuilt
     several instances under "de" and confirmed defaults/headers revert to the original German.
     `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

270. **Next incremental i18n migration slice: `ManualChannelDialog`/`ManualChannelsEditor`
     (config_gui.py) wrapped in `tr()`.** Continuing #262/#264-269's incremental plan. Covers
     the window title, every field label/placeholder, the "Simplex" checkbox, the
     `wide_band_combo` display items, and every validation message box.
     `wide_band_combo.currentIndex()`/`.setCurrentIndex()` (not `.currentText()`) already
     decided the stored `wide_band` boolean before this change, so translating its two display
     strings ("12,5 kHz (Standard)"/"25 kHz") needed no further code change, unlike
     `ContactsEditor`'s combo in #269 - confirmed by re-reading `to_dict()`/`load()` first.
     `mode_combo`'s own items (`MANUAL_CHANNEL_MODES`, e.g. "FM"/"DMR") and `country_combo`'s
     `COUNTRY_SUGGESTIONS`/`network_combo`'s `NETWORK_SUGGESTIONS` stay untranslated - real
     protocol names and free-editable suggestion lists, not fixed UI chrome.

     Verified: a headless Qt test built `ManualChannelDialog` under "en" and confirmed the
     window title, "Simplex" checkbox and `wide_band_combo` items translate; separately set
     `wide_band_combo` to index 1 and confirmed `to_dict()` still returns `wide_band: True`
     regardless of the translated display text (no combo-data fix needed here, verifying the
     docstring claim above); confirmed `ManualChannelsEditor`'s table headers translate to
     `["Callsign", "Country", "RX (MHz)", "TX (MHz)", "Mode", "Network"]`; rebuilt both under
     "de" and confirmed the original German window title/headers are unchanged.
     `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

271. **Next incremental i18n migration slice: `DeviceDefaultsTab` and `TalkgroupsTab`
     (config_gui.py) wrapped in `tr()`.** Continuing #262/#264-270's incremental plan. The
     imported `anytone.OPTIONAL_SETTINGS_IMPORT_WARNING` string itself stays untouched -
     migrating anytone.py's own strings is out of scope for this config_gui.py-focused pass;
     only the "Warnung: " prefix literal this file adds on top of it was wrapped. The "AnyTone"
     group-box title also stays unwrapped - a brand name, identical in both languages.

     Verified: a headless Qt test built both tabs under "en" and confirmed the "Import Optional
     Settings" checkbox and the default-talkgroup placeholder translate; rebuilt under "de" and
     confirmed the original German checkbox text is unchanged. `python -m pyright
     python/i18n.py python/config_gui.py` reports 0 errors/warnings.

272. **Next incremental i18n migration slice: `OverridableSection` and
     `GenericSettingsEditor` (config_gui.py) wrapped in `tr()`.** Continuing #262/#264-271's
     incremental plan. `OverridableSection.__init__`'s own `label: str` constructor parameter
     stays as-is here - it's supplied BY EVERY CALLER (e.g. `OverridableSection("Zonen (...)",
     ...)` from `CodeplugWidget`), so wrapping those call sites' own label text belongs to
     whichever future slice migrates the calling class, not this one; only the widget's own
     internal strings (copy button, confirm dialog, tooltip) were in scope here.
     `GenericSettingsEditor.DIGIPEATER_PATH_OPTIONS` (`["WIDE1-1WIDE2-1", "WIDE1-1",
     "WIDE2-1"]`) stays untranslated - real AX.25 digipeater-path values written directly into
     the saved config via `currentText()`, not display labels, same "never translate a stored
     value" rule as every combo/mode elsewhere in this migration.

     Verified: a headless Qt test built `OverridableSection`/`GenericSettingsEditor` under "en"
     and confirmed the copy button and digipeater-path tooltip translate; rebuilt under "de" and
     confirmed the original German text is unchanged. `python -m pyright python/i18n.py
     python/config_gui.py` reports 0 errors/warnings.

273. **Next incremental i18n migration slice: `CodeplugChannelsMapPanel`/`_ErrorLogDialog`
     (config_gui.py) wrapped in `tr()`, including a real refactor of the shared
     `MultiSelectFilterButton` widget to separate a stable internal key from its displayed
     label.** Continuing #262/#264-272's incremental plan.

     `CodeplugChannelsMapPanel.FILTER_GEO_ZONE`/`FILTER_ROAMING_ZONE`/`FILTER_OV`/
     `FILTER_CODEPLUG`/`FILTER_ALL` (plain German strings like `"Geo-Zone"`, `"DOK"`) are used
     BOTH as `MultiSelectFilterButton`'s own displayed option text AND, extensively, as
     in-memory comparison keys throughout this class (`self.FILTER_GEO_ZONE in tiers`,
     `button.set_option_enabled(self.FILTER_OV, has_dok)`, etc. - over a dozen call sites).
     Translating the displayed text directly would have silently broken every one of those
     comparisons under English, the same class of bug #269 already fixed for `ContactsEditor`'s
     own combo box, just at much larger scale here (a dozen-plus comparison sites instead of
     one). Rather than leaving this untranslated or rewriting every comparison site,
     `MultiSelectFilterButton` itself was changed to accept `list[tuple[str, str]]` (key,
     label) pairs instead of a flat `list[str]` - `selected()`/`set_selected()`/
     `set_option_enabled()` all already operated on the key (never the display text) except
     for `_item()`'s old `findItems(option, MatchExactly)` lookup, which matched the OLD
     list against the widget's own displayed item text; now each `QListWidgetItem` also
     carries its own key in a `self._items: dict[str, QListWidgetItem]`, decoupling lookup from
     display entirely. The FILTER_* constants themselves are UNCHANGED (still the literal
     German strings, e.g. `FILTER_GEO_ZONE = "Geo-Zone"`) - since none of these are ever
     serialized to a saved config (purely an in-memory UI selection), keeping the existing
     values as the stable keys meant NONE of the class's own dozen-plus `self.FILTER_X in
     tiers`-style comparisons needed to change at all; only the two `MultiSelectFilterButton(...)`
     construction call sites needed updating, to `[(key, tr(key)) for key in self.FILTER_OPTIONS]`.

     Verified: a headless Qt test built `CodeplugChannelsMapPanel` under "en", confirmed the
     build button translates, called `channel_filter_button.set_selected({FILTER_GEO_ZONE})` and
     confirmed `.selected()` still returns the STABLE key `{"Geo-Zone"}` (not a translated
     string) while `.text()` shows the translated label ("Geo-zone"); confirmed
     `_channels_for_tiers({FILTER_CODEPLUG})` (an internal comparison method) still works
     correctly against the unchanged key; confirmed the empty-selection placeholder translates
     to "(none)"; rebuilt under "de" and confirmed the original German button text is
     unchanged. `python -m pyright python/i18n.py python/config_gui.py` reports 0
     errors/warnings.

274. **Next incremental i18n migration slice: `CodeplugViewerDialog` and `GenerationDialog`
     (config_gui.py) wrapped in `tr()`.** Continuing #262/#264-273's incremental plan. Every
     window title, button, message box and status text in both dialogs now goes through
     `tr()`, including the dynamic single-codeplug window title ("Codeplug: {name}") and the
     generation-progress log's own dynamic strings ("Codeplug {only!r} wird erzeugt…",
     "--- Fertig (Exit-Code {exit_code}) ---"). `CacheManagerDialog` (the next class in file
     order) is deliberately NOT covered by this slice - large enough (multiple source boxes,
     Last Heard/Radiohorizont/Elevation cache sections) to warrant its own dedicated slice.

     Verified: a headless Qt test built `CodeplugViewerDialog` under "en" both with zero
     codeplug directories (generic "Codeplug View" title) and with one real directory
     ("Codeplug: DB9CR-878", the callsign-device_id name substituted into the translated
     template); rebuilt under "de" and confirmed the original German title is unchanged.
     `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

275. **Next incremental i18n migration slice: `CacheManagerDialog` wrapped in `tr()`,
     including the shared `_format_duration()`/`_format_eta()`/`_format_cache_status()`
     module-level helpers.** Continuing #262/#264-274's incremental plan, at the user's own
     explicit "bau die lokalisierung schrittweise fertig" (keep building out the localization
     step by step until done).

     `_format_duration()`/`_format_eta()` build a German singular/plural string
     ("1 Tag"/"2 Tage", "1 Minute"/"2 Minuten", ...) piece by piece - each piece now picks
     between two SEPARATE catalog entries (`"{count} Tag"` vs `"{count} Tage"`, etc.) based on
     the same singular/plural branch the German text itself already used, rather than trying to
     express English's own (different, but here coincidentally identical-shaped: bare word vs.
     "+s") pluralization rule as a single parameterized template - keeping each exact
     count-word pair a plain, independently-editable catalog entry rather than introducing any
     plural-handling logic into `tr()` itself, consistent with this module's own "plain
     source-text-keyed dict, no template engine" design (see `i18n.py`'s own module docstring).
     Both helpers are also used by `ChannelComparisonTab` (per their own docstrings) - a future
     slice for that tab inherits this translation for free, needing no changes of its own.

     `cache_admin.SOURCE_LABELS[source]` (the per-source group-box titles: "radioid.net /
     BrandMeister", "RepeaterBook", "repeatermap.de") stays untouched - defined in cache_admin.py,
     out of scope for this config_gui.py-focused migration, same boundary already drawn for
     anytone.py's `OPTIONAL_SETTINGS_IMPORT_WARNING` in #271.

     Verified: a headless Qt test called `_format_duration()`/`_format_cache_status()` directly
     under "en" and confirmed correct singular/plural output ("1 day"/"2 days", "no cache",
     "valid for 2 days more", "expired (1 day ago)"); built `CacheManagerDialog` and confirmed
     its window title and three group-box titles (Copernicus DEM/Radio Horizon/BrandMeister
     Last Heard) translate while the out-of-scope `cache_admin`-sourced ones stay German;
     rebuilt under "de" and confirmed the original German window title and `_format_duration()`
     output are unchanged. A first draft accidentally left a broken `.replace("{ies}", ...)`
     hack in the "country/countries" confirmation message's own catalog entry (an attempt at
     English singular/plural agreement that produced nonsense grammar) - caught and fixed
     before verification, rewritten as a single plain sentence that reads correctly regardless
     of how many countries are listed. `python -m pyright python/i18n.py python/config_gui.py`
     reports 0 errors/warnings.

276. **Next incremental i18n migration slice: `ChannelComparisonTab` (config_gui.py) wrapped
     in `tr()`, plus `_prune_orphaned_codeplug_dirs()` (missed by #274's CodeplugViewerDialog
     slice - it lives in the same file region but wasn't part of either class).** Continuing #262/#264-275's incremental plan, at the user's own explicit "bau die lokalisierung
     schrittweise fertig".

     Unlike `CodeplugChannelsMapPanel` (#273), this class's own `FILTER_OPTIONS`/
     `CONFLICT_TYPE_OPTIONS` (already `(key, label)` pairs) and `SOURCE_DISPLAY_NAMES`/
     `SEVERITY_LABELS` (key -> label dicts) needed NO structural refactor at all: every one of
     them is a plain class-level constant whose VALUES are only ever read and displayed inside
     a method (`tr(label)` at the point of use), never baked into the constant's own definition - so there is no frozen-at-import risk (see #269/#272's docstrings on that bug class) and
     no risk to the filtering logic either, since every comparison elsewhere in the class
     already worked against the KEY half of these pairs, never the label. This class's own
     design already followed the "separate stable key from displayed label" rule from the
     start (see its own pre-existing "(key, base label)" comment) - #273's `MultiSelectFilterButton`
     refactor exists specifically because `CodeplugChannelsMapPanel` did NOT already follow it;
     here nothing needed retrofitting.

     Verified: a headless Qt test built `ChannelComparisonTab` under "en" and confirmed table
     headers, the status label, conflict-type checkboxes, and the filter combo's own per-entry
     labels (e.g. "Critical conflicts (0 of 0)") all translate, while the three source-name
     checkboxes (radioid.net/BrandMeister, RepeaterBook, repeatermap.de - real product names)
     correctly stay unchanged as expected; rebuilt under "de" and confirmed the original German
     table headers are unchanged. Separately exercised `_prune_orphaned_codeplug_dirs()` under
     "en" and confirmed it constructs without error. `python -m pyright python/i18n.py
     python/config_gui.py` reports 0 errors/warnings.

277. **Next incremental i18n migration slice: `HyteraActionsWidget`, `CodeplugViewerWidget`
     and the (currently uncalled but still compiled) `_CHANNEL_TABLE_COLUMNS`/
     `_build_channel_properties_table()` wrapped in `tr()`.** Continuing #262/#264-276's
     incremental plan, at the user's own explicit "bau die lokalisierung schrittweise fertig".

     Found and fixed one more instance of a stable-identity-vs-display-text bug (see #269's
     `ContactsEditor` combo and #273's `CodeplugChannelsMapPanel` FILTER_* refactor for the
     established pattern): `CodeplugViewerWidget.__init__` sets `self._current_vertical_tab_label
     = "Karte"` as the REMEMBERED default vertical sub-tab, and `_restore_vertical_tab()` later
     compares this stored value against each sub-tab's own LIVE `tabText()` (which becomes
     whatever `tr("Karte")` resolves to once the "Karte" tab itself is added) to decide which
     one to re-select. Wrapping only the `addTab(map_panel, tr("Karte"))` call and leaving the
     stored default as the bare literal `"Karte"` would have silently broken restoring the
     default vertical tab under English (comparing a live "Map" tab against a remembered
     "Karte" would never match). Fixed by wrapping the STORED DEFAULT in `tr()` too, at the
     exact same call site, so both sides of the later comparison are guaranteed to agree
     regardless of which language is active - no restructuring needed here (unlike #273's
     key/label split), since this is a plain "translate both occurrences of the same value the
     same way" fix, not a case of the value being compared against something structurally
     different from what's displayed.

     Verified: a headless Qt test built `HyteraActionsWidget` and confirmed its run button
     translates; built `CodeplugViewerWidget([])` under "en" and confirmed
     `_current_vertical_tab_label` itself reads "Map" (not the raw German "Karte") - the actual
     regression the fix above targets; called `_build_channel_properties_table()` directly and
     confirmed its headers translate (e.g. "Networks (repeater)", "City"); rebuilt under "de"
     and confirmed the original German default tab label and button text are unchanged.
     `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

278. **Next incremental i18n migration slice: `RadioStationSettingsWidget`,
     `RadioHorizonDeviceSettingsEditor` and `RadioHorizonRepeaterSettingsEditor` wrapped in
     `tr()`.** Continuing #262/#264-277's incremental plan, at the user's own explicit "bau die
     lokalisierung schrittweise fertig". `RadioStationSettingsWidget.__init__`'s own `title: str`
     constructor parameter is supplied by each caller (`tr("Funkgerät")`/`tr("Relais")` at the
     two call sites in this slice) rather than inside the shared widget itself - same
     "translate at the call site, not inside the reusable widget" pattern #272 already
     established for `OverridableSection`'s own `label` parameter. `power_mode`'s "EIRP"/"ERP"
     combo items stay untranslated (identical acronyms in both languages); its own itemData
     ("eirp"/"erp"/"components") was already the stable comparison key before this change
     (`power_mode.currentData() == "components"`), so translating "Sender + Kabel + Antenne"'s
     own displayed text needed no further code change. `set_height_presets()`'s antenna-height
     preset labels (Handfunkgerät/Autofunkgerät/Balkon/Dach/"Mast" for any `mast_*` key) are
     built into `f"{base} ({height:g} m)"` display text only - the combo's own itemData is
     still the untranslated `key`, so no structural change was needed there either, only
     wrapping each label in `tr()` at the point it's assembled (not the labels dict's own
     values, which are still resolved via `tr()` calls made fresh inside the method body, not
     frozen at class-definition time - see #269/#272/#277 on why that distinction matters).

     The `RadioHorizonZoneCatalogWorker`/`_radiohorizon_zone_catalog()` "GEO: {name}"/
     "DOK: {code} {name}"/"Distrikt: {name}" catalog-entry labels stay untouched - a mix of a
     short category prefix and real zone/OV/Distrikt names (user data), not fixed UI chrome,
     and no code anywhere parses/compares them by this prefix (confirmed via grep before
     leaving them as-is).

     Verified: a headless Qt test built `RadioHorizonDeviceSettingsEditor`/
     `RadioHorizonRepeaterSettingsEditor` under "en" and confirmed the embedded
     `RadioStationSettingsWidget`'s own group-box title ("Radio"/"Repeater"), the antenna-height
     preset combo's own labels (e.g. "Handheld radio (1.5 m)"), and the power-mode combo's
     "Transmitter + cable + antenna" entry all translate while its own `itemData` stays the
     stable `"components"` key; rebuilt under "de" and confirmed the original German group-box
     titles are unchanged. `python -m pyright python/i18n.py python/config_gui.py` reports 0
     errors/warnings.

279. **Next incremental i18n migration slice: `TerrainProfileWidget` (the paintEvent-drawn
     terrain/Fresnel chart) and `_radiohorizon_map_html()` wrapped in `tr()`.** Continuing #262/#264-278's incremental plan, at the user's own explicit "bau die lokalisierung
     schrittweise fertig".

     Found and fixed a real bug INTRODUCED during this same change, caught before it was ever
     committed: `_radiohorizon_map_html()` builds a large Leaflet HTML/JS page as one triple-
     quoted string; a first attempt converted its opening `"""` to an f-string (`f"""`) so the
     handful of German legend/hint/tooltip strings inside it could use `{tr(...)}` inline - but
     the SAME string's own embedded JavaScript (object literals, function bodies) is full of
     single `{`/`}` braces that an f-string tries to parse as its own format fields, which would
     have raised (or silently mangled) the page at first real use. Caught via a direct
     `_radiohorizon_map_html()` unit check confirming the JS body's own braces (e.g.
     `{scrollWheelZoom:false...}`) survived intact - fixed by reverting to a PLAIN (non-f)
     string with the original literal German text unchanged, and applying a short list of
     targeted `.replace(original, translated)` pairs afterward instead - each keyed to a full,
     uniquely-shaped substring (JS string-literal quotes included where relevant, e.g.
     `"bindTooltip('Relais',"` not bare `"Relais"`), so translating one piece can never
     accidentally clobber an unrelated occurrence elsewhere on the same page. General lesson
     for the rest of this migration: an f-string (or `.format()`) is only safe on a string
     that's ENTIRELY free of literal braces outside the intended `{}` interpolation - anything
     embedding real JS/CSS/JSON needs the `.replace()` (or explicit brace-doubling) approach
     instead.

     `TerrainProfileWidget`'s own drawn strings needed no such restructuring - each `drawText()`
     call already receives a small, self-contained Python string built via ordinary f-strings
     (no embedded braces of its own), so wrapping each with `tr("...").format(...)` was a direct,
     uneventful substitution, same as every other slice. `radiohorizon.fm_quality_label()`/
     `radiohorizon.digital_quality_label()` calls (both from a different module, `radiohorizon.py`)
     stay untouched - out of scope for this config_gui.py-focused migration, same boundary as
     `anytone.OPTIONAL_SETTINGS_IMPORT_WARNING` in #271. "N.N." (Normalnull, the German
     geodetic sea-level reference) is translated to "AMSL" (Above Mean Sea Level), the closest
     real English equivalent, rather than left as an untranslatable abbreviation.

     Verified: a headless Qt test called `_radiohorizon_map_html()` directly under "en" and
     confirmed the JS body's own single-brace object literals survived unmangled (the actual
     regression the fix targets), the hint/legend/tooltip text translates ("Repeater"/"Radio"
     tooltips, English legend labels), and no sanity-check string appeared where it shouldn't;
     rebuilt under "de" and confirmed the original German HTML is byte-for-byte unchanged from
     before this slice. Separately built `TerrainProfileWidget` and confirmed its own FM-scale/
     digital-threshold legend text translates; rebuilt under "de" and confirmed it reverts.
     `python -m pyright python/i18n.py python/config_gui.py` reports 0 errors/warnings.

280. **`RadioHorizonDialog` (the whole dialog class, closing out the Radio Horizon feature's
     i18n migration started in #278/#279) wrapped in `tr()`.** Continuing #262/#264-279's
     incremental plan, at the user's own explicit "bau die lokalisierung schrittweise fertig".

     Covers every hardcoded German string in the class: window title (reusing the existing
     "Radiohorizont" catalog entry from `CacheManagerDialog`), the device/repeater/zone combo
     placeholder and empty-state entries, the "Relais der Zone ermitteln" button, the coordinate
     form row labels, `result_text`'s many status/progress/failure messages (loading, no
     countries configured, per-country counts, zone-catalog build/failure, zone-repeater
     calculation progress/result/failure, geometric-horizon-first-then-DEM notice, calculation
     failure), the "Funkgerät-/Relais-Parameter" dialog titles and their two-line parameter
     button labels (`"Funkgerät-\nparameter …\n{power:g} W · {height:g} m"` etc. - `\n` kept
     inside the translated string itself, not appended separately), and the close-while-running
     `QMessageBox.information`. Zone names threaded through `zone_combo`'s `(name, polygons,
     scoped, circle)` payload stay untouched - real GEO/DOK/Distrikt zone identifiers are user
     data, not UI chrome (same boundary as #-prior slices' zone/contact name handling).

     No new bug class this time - every string here is either a static label/button/placeholder
     assigned once, or a small f-string-built status message with no embedded literal braces of
     its own, so straightforward `tr("...").format(...)` substitution sufficed throughout (same
     pattern as `TerrainProfileWidget` in #279, unlike `_radiohorizon_map_html()`'s embedded-JS
     case in the same entry). This closes out `RadioHorizonDialog`'s own container class; its
     constituent widgets (`RadioStationSettingsWidget`, `RadioHorizonDeviceSettingsEditor`,
     `RadioHorizonRepeaterSettingsEditor`, `TerrainProfileWidget`, `_radiohorizon_map_html()`)
     were already migrated in #278/#279.

     Verified via a headless Qt test constructing `RadioHorizonDialog` with an empty, isolated
     `cache_dir` (never the real on-disk cache, to avoid touching genuinely cached country data
     or spinning up a live network-fetching `RadioHorizonRepeaterWorker` during a test run) and
     exercising both the `known_repeaters=[]` (empty-result) and `known_repeaters=None` +
     no-countries construction paths, plus `_zone_catalog_ready`/`_zone_catalog_failed`/
     `_show_repeaters_in_selector`/`_repeaters_failed`/`_update_parameter_buttons` directly,
     under "en" (confirming translated text) and "de" (confirming the original German is
     unchanged). `python -m pyright python/config_gui.py` reports 0 errors/warnings. Duplicate-
     key check against the full `_CATALOG_EN` (486 keys after this slice) found no duplicates.

281. **`GeneralTab` (the main "Allgemein" settings tab: expert mode, output/cache
     directories, API tokens/keys, Radio Horizon repeater defaults, connectivity check) wrapped
     in `tr()`.** Continuing #262/#264-280's incremental plan, at the user's own explicit "bau
     die lokalisierung schrittweise fertig".

     Covers the expert-mode/verbose-log checkboxes and their tooltips, the output-/cache-
     directory browse and reset buttons (reusing one shared "Durchsuchen…"/"Reset auf Standard"
     catalog entry across both rows, since both use the identical German text), the max-cache-
     age spinbox's " Tage" suffix, every stored-secret hint label and its tooltip
     (repeaterbook.com/repeatermap.de/radioid.net/geoapi.world - the brand names themselves stay
     untranslated, only the German parenthetical/tooltip text around them goes through `tr()`),
     the Radio Horizon repeater-defaults group box (reusing the existing "Radiohorizont" catalog
     entry from `CacheManagerDialog`/`RadioHorizonDialog`) and its explanatory hint, and the
     "Zugänge prüfen" connectivity-check group box/button/tooltip/table.

     Found the same frozen-at-import-time bug class as #264/#266/#267 elsewhere in this
     migration, this time in `_CONNECTIVITY_STATUS_LABELS = {"ok": "✓ erreichbar", ...}` - a
     CLASS-LEVEL dict literal, so calling `tr()` on its values directly at the dict-literal site
     would freeze them to whatever language was active at class-body-execution time (i.e.
     import time, always "de"). Left the dict itself holding the raw German values unchanged and
     instead wrapped the read side: `_on_connectivity_checked()` now does
     `label = tr(self._CONNECTIVITY_STATUS_LABELS.get(status, status))`, resolving `tr()` fresh
     on every call (same fix pattern as `ChannelComparisonTab.SEVERITY_LABELS`/
     `SOURCE_DISPLAY_NAMES` in #276). The per-source `check_connectivity()` failure/success
     `message` text itself (from `repeaterbook.py`/`repeatermapde.py`/`radioid.py`/
     `geoapi_world.py`/`brandmeister.py`, each a different module) stays untouched - out of
     scope for this config_gui.py-focused migration, same boundary as `anytone.
     OPTIONAL_SETTINGS_IMPORT_WARNING` in #271 and `radiohorizon.fm_quality_label()` in #279.
     `CONNECTIVITY_SOURCES`' own keys ("repeaterbook.com", "repeatermap.de", "radioid.net",
     "geoapi.world", "BrandMeister") are real service/brand names, never translated.

     Verified via a headless Qt test building `GeneralTab()` directly and confirming the
     checkbox/button/suffix/table-header text translates under "en" (including calling
     `_on_connectivity_checked()` with synthetic "ok" results and confirming the resolved status
     label - not the raw dict value - appears in the table); rebuilt under "de" and confirmed the
     original German is unchanged. `python -m pyright python/config_gui.py` reports 0 errors/
     warnings. Duplicate-key check against the full `_CATALOG_EN` (516 keys after this slice)
     found no duplicates.

282. **`CodeplugWidget` (the full per-codeplug editing form), `CodeplugsEditor` (its
     Add/Remove/clone tab container), and the small standalone `AprsSymbolPickerDialog`/
     `_ChannelCalculationLogDialog` leftovers wrapped in `tr()`.** Continuing #262/#264-281's
     incremental plan, at the user's own explicit "bau die lokalisierung schrittweise fertig".

     `CodeplugWidget` covers the channels-map group box, the APRS-symbol-pick button and its
     tooltip, every `OverridableSection` label passed at the call site (same pattern as
     `RadioStationSettingsWidget`'s title in #278 - the label lives with the caller, not inside
     `OverridableSection` itself), the identity form's row labels, the DMR-ID combo's async-
     lookup placeholder/empty-result/failure messages (`_refresh_dmr_id_options()`/
     `_apply_dmr_id_options()`/`_dmr_id_lookup_failed()`), the receive-group-list combo (reusing
     `currentData()` for the actual tri-state bool/None value, same as every other combo in this
     migration - see `_repeaters_fetched()` in #280 for the precedent), and every sub-tab label
     in `section_tabs` including the dynamic "(globale Einstellungen übernommen)" suffix
     `_update_section_tab_label()`/`_update_device_defaults_tab_label()` append while a section
     is unchecked. That suffix and the base tab labels (`self._section_tab_base_labels`) are
     built fresh in `__init__` (an INSTANCE attribute, not a class-level constant), so - unlike
     `_CONNECTIVITY_STATUS_LABELS` in #281 - resolving `tr()` right there at construction time is
     safe: `i18n.load_language_preference()` has already run in `main()` by the time any
     `CodeplugWidget` is ever constructed, so there's no frozen-at-import risk here.

     `CodeplugsEditor` covers the "+ Neuer Codeplug" button, the per-tab right-click context menu
     (generate/view/clone/delete this codeplug), and the delete-confirmation `QMessageBox`
     (reusing the existing "Löschen"/"Behalten"/"Löschen fehlgeschlagen" catalog entries from #276's `_prune_orphaned_codeplug_dirs`). The device-ID clone fallback `"Kopie"` (used only
     when the source device ID was itself blank) stays untranslated - it becomes part of the
     saved device-ID VALUE (e.g. "Kopie-2"), i.e. user configuration data rather than UI chrome,
     the same "(Kopie)" zone-name-suffix boundary already established for cloned zones earlier
     in this migration.

     Also finished two small leftovers noticed while scanning nearby code: `AprsSymbolPickerDialog`
     (window title + search placeholder - the 188 APRS symbol descriptions themselves are the
     real, English-language APRS spec text from `APRS_PRIMARY_SYMBOLS`/`APRS_ALTERNATE_SYMBOLS`,
     never German, so out of scope) and `_ChannelCalculationLogDialog`'s own "Schließen" button
     (reusing the existing catalog entry - `_ErrorLogDialog`'s identical button was already
     wrapped).

     No new bug class this time. Verified via a headless Qt test constructing
     `AprsSymbolPickerDialog()`, `CodeplugWidget()` and `CodeplugsEditor()` directly under "en"
     and confirming window title/placeholder/tab-label/DMR-ID-combo text translates (including
     driving `_refresh_dmr_id_for_edited_callsign()`/`_dmr_id_lookup_failed()`/
     `_apply_dmr_id_options()` through their loading/failure/empty-result paths and checking the
     resulting combo text); rebuilt under "de" and confirmed the original German is unchanged.
     `python -m pyright python/config_gui.py python/i18n.py` reports 0 errors/warnings.
     Duplicate-key check against the full `_CATALOG_EN` (566 keys after this slice, after
     deleting one accidentally re-added "DMR- und GPS-Roamingzonen" entry already catalogued
     earlier in this same migration) found no further duplicates.

283. **The zone-build progress indicator's "reachability" bar now shows the path-loss
     cache hit rate live** (e.g. "10/20 · 50 % · ETA 3 s · Cache-Hitrate 60 % (6/10)"),
     explicitly requested. `ZoneProgress` (generation_progress.py) gained two new fields,
     `cached_link_count`/`calculated_link_count`, both defaulting to 0 so every existing
     call site not touched by this change keeps constructing a valid event unchanged.
     `radiohorizon_zones.py`'s reachability-phase loop already tracked these two counters for
     its own periodic log line ("Dämpfungswerte-Cache-Hitrate bisher ...") - the three
     `ZoneProgress("reachability", ...)` emission sites now also pass them through, so no new
     counting logic was needed, only plumbing already-live numbers into the existing event.
     `ZoneProgressWidget._set_phase()` (generation_progress_widget.py) appends a
     `" · Cache-Hitrate {pct} % ({hits}/{total})"` suffix to the reachability bar's format
     string on every reachability event, including the very first one (0/0 lookups so far,
     shown as "n/a (0/0)" - fixed after live testing showed the initial cut of this feature
     wrongly suppressed the suffix entirely until the first candidate actually completed,
     which on a slow zone could look like the feature was simply missing; a 0 %/n/a value
     should still be visible, not blank, matching `cache_hit_summary()`'s own zero-request
     convention elsewhere), via a small local `_cache_hit_rate_text()` helper - deliberately
     NOT importing
     `radiohorizon_zones.cache_hit_summary()` for this, since that would pull the whole numpy/
     DEM-heavy module into this lightweight, PySide6-only widget module just for one
     formatting function; same "not worth the coupling" reasoning `config_gui.py`'s own
     `_comparison_cache_slug()` already documents for its own small duplicated helper. Every
     other progress phase (preparation/prewarm1/prewarm2) is unaffected - the suffix is only
     ever computed/appended for `phase == "reachability"`.

     `generation_progress_widget.py`/`generation_progress.py` are NOT part of this session's
     config_gui.py-focused i18n migration (see #262 and onward) - same "different module, out
     of scope" boundary already drawn for `anytone.OPTIONAL_SETTINGS_IMPORT_WARNING` (#271) and
     `radiohorizon.fm_quality_label()` (#279) - so the new "Cache-Hitrate" label stays German-
     only for now, consistent with every other string already in this widget (PHASE_LABELS,
     "Wartet", "Aus Cache", "Fertig", etc., none of which go through `tr()` either).

     Verified via a headless Qt test driving `ZoneProgressWidget.on_event()` through a
     "reachability" phase sequence with synthetic `ZoneProgress` events: confirms no
     "Cache-Hitrate" text appears before any lookup (total=0), confirms the correct percentage/
     counts appear mid-run and at the final "done" event, and confirms the "preparation" phase's
     own bar text is completely unaffected. `python -m pyright python/generation_progress.py
     python/generation_progress_widget.py python/radiohorizon_zones.py` reports 0 errors/
     warnings.

284. **Renamed the "▶ Codeplugs generieren" toolbar button and Tools-menu action to
     "▶ Alle Codeplugs generieren"/"▶ &Alle Codeplugs generieren"**, explicitly requested - both
     trigger `_generate_codeplugs()` with no `only` filter (every configured codeplug), unlike a
     codeplug tab's own right-click "Nur diesen Codeplug erzeugen" (#282's `CodeplugsEditor`
     context menu), so the new wording makes the "every codeplug" scope explicit at the point
     where it could otherwise read as ambiguous next to that single-codeplug alternative. The
     toolbar action's own string was also wrapped in `tr()` while being touched (it had been
     missed in an earlier slice - the menu counterpart already went through `tr()`). Both catalog
     entries updated in `i18n.py` accordingly. Verified via a small headless check that
     `tr("▶ Alle Codeplugs generieren")`/`tr("▶ &Alle Codeplugs generieren")` translate under
     "en" and stay unchanged under "de". `python -m pyright python/config_gui.py python/i18n.py`
     reports 0 errors/warnings; duplicate-key check against `_CATALOG_EN` (567 keys) found none.

285. **Fixed: `model.max_roaming_channels_per_zone` was never enforced for a roaming zone
     with no "waypoints" route of its own** - in practice, this meant OV/Distrikt DOK Voronoi
     roaming zones (the common case for German ham-radio use) and "area"/single-point geo-zone
     roaming selections could silently exceed the per-roaming-zone channel limit, with nothing
     ever splitting them - `_build_roaming()`'s own size-split only ever triggered when
     `GeneratedZone.route_points is not None`, which only a real >=2-point "waypoints" geo-zone
     ever sets. Explicitly reported: "das limit wirkt nicht für die Roamingzonen" (the limit
     doesn't work for the roaming zones).

     Root cause, traced via `_build_geo_zones()`/`_resolve_oversized_roaming_zone()`
     (codeplug.py:2521): that function only ever runs for a `GeoZoneSpec` (radius+points
     model) fed from a `geo_zones` config entry - it shrinks `radius_km` in
     `_GEO_ZONE_RADIUS_STEP_KM` steps, which has no meaning at all for an OV/Distrikt zone (a
     fixed Voronoi-cell polygon, not a circle). Those zones get `roaming_zone=True` set directly
     by `_build_dok_voronoi_zones()`/`_build_dok_distrikt_zones()`, entirely bypassing
     `_build_geo_zones()`'s own resolution phase - the only other place a size fix could have
     happened was `_build_roaming()`'s own route-based chunk-split, gated on `route_points`,
     which these zones also never have.

     Fix: new `_project_distance_along_spread_axis()` (codeplug.py, next to
     `_project_distance_along_route()`) - `_build_roaming()`'s existing
     `_split_sorted_into_chunks()` split now runs whenever a (zone, country) group exceeds
     `max_roaming_channels_per_zone`, REGARDLESS of whether a route exists: a real route uses
     `_project_distance_along_route()` as before, and everything else (OV/Distrikt Voronoi
     zones, "area"/single-point geo-zones) now falls back to a synthetic geographic axis -
     approximates the group's own "diameter" (farthest-point-from-centroid, then farthest point
     from THAT - a cheap O(n) stand-in for the true O(n²) diameter) and projects every member
     onto it, giving `_split_sorted_into_chunks()` a geography-respecting 1D ordering to cut
     contiguous pieces from without needing an actual route polyline. Naming
     (" a"/" b"/... via `_letter_suffix()`), give-up behavior (leave a group that still doesn't
     fit as one oversized `GeneratedRoamingZone`, same as before), and every other aspect of
     `_build_roaming()` are unchanged.

     Verified with a synthetic test: 9 DMR/BrandMeister repeaters spread west-to-east
     (longitude 6°-14°) in one `GeneratedZone` with `roaming_zone=True, route_points=None`
     (simulating an OV/Distrikt Voronoi roaming zone) and `max_roaming_channels_per_zone=4` -
     confirms the zone splits into 3 pieces ("... a"/"... b"/"... c") of 3 members each (none
     over the limit), confirms every original repeater is still accounted for across the split
     (no member lost), and confirms an already-fitting small zone stays a single, unsuffixed
     `GeneratedRoamingZone` (no regression for the existing route-split or already-fitting
     cases). `python -m pyright python/codeplug.py` reports 0 errors/warnings. Updated
     `GeneratedZone.route_points`'s own field comment and `_build_roaming()`'s docstring to
     describe the new fallback; updated TODO.md's "Split large roaming zones" item to drop its
     now-inaccurate "(waypoint type only)" qualifier.

286. **`ZoneProgressWidget` (generation_progress_widget.py) reworked from 5 stacked
     [label, progress-bar-with-everything-crammed-into-its-caption] pairs into one compact
     `QGridLayout` table**, explicitly requested after live screenshots showed the caption text
     misaligned between rows and the whole widget taking far more vertical space than its actual
     content needed ("die Angaben hinter dem Fortschrittsbalken sauber in Spalten sortieren";
     "das ganze Fenster kompakter, weniger freier Raum").

     Each of the 5 rows (zones/preparation/prewarm1/prewarm2/reachability) now has its own grid
     row: phase label, a slim (14px) progress bar with `setTextVisible(False)` (all the numbers
     that used to live inside its caption now live in dedicated columns instead), then separate
     count/percent/ETA/elapsed/cache-hit-rate `QLabel`s sharing one `Consolas` monospace font -
     `QGridLayout` sizes each column to its own widest cell automatically, so values land in
     clean vertical columns across every row without any manual width bookkeeping. Grid/layout
     margins and spacing are all near-zero (`setContentsMargins(0,0,0,0)`, small
     `setHorizontalSpacing`/`setVerticalSpacing`) and each bar has a fixed compact height,
     cutting the widget's own `sizeHint()` height dramatically compared to the old stacked
     label-then-bar-then-next-label arrangement (verified: 92px tall for the title + 5 rows in a
     synthetic render, vs. the several-hundred-px-tall screenshot that prompted this).

     Two further, explicitly requested additions land in the same rework rather than as
     separate features, since both needed the new per-row label infrastructure to have anywhere
     to go: **elapsed time now shows for every phase** (a new `_elapsed_text()` reusing the
     `self.started[phase]` timestamps `_eta()` already tracked, formatted via the same
     `format_eta_duration()` the ETA column uses), and **the "Zonen abgeschlossen" row now shows
     a cache-hit-rate too** - a running total across every zone completed so far in the CURRENT
     build, accumulated in the widget itself (`self._zones_cumulative_cached`/
     `_zones_cumulative_calculated`, incremented by each zone's own final `cached_link_count`/
     `calculated_link_count` the moment its "reachability" phase reports `status == "done"`).
     No explicit "new build" reset is needed for that accumulator: `_ChannelCalculationLogDialog`/
     `GenerationDialog` each construct a fresh `ZoneProgressWidget` per build/preview run, so the
     running total's own lifetime already matches "this one build" exactly.

     Explicitly requested "in allen 5 Phasen" (all 5 phases) - but "preparation"
     ("Relais im Umkreis bestimmen") and the two Rust-driven "prewarm1"/"prewarm2" phases
     ("Ausbreitungsrechnung grob"/"fein") have no path-loss-cache concept of their own to
     report: preparation does no cache lookups at all (pure repeater discovery), and Rust's own
     `run_rust_jobs()` progress callback reports raw job done/total counts, never a hit/miss
     split, back to Python. Rather than fabricate a number for these three, their cache-hit-rate
     column stays a static, honest `"n/a (0/0)"` - same zero-request text
     `_cache_hit_rate_text()` already shows for "reachability" before its own first real lookup.
     Adding real tracking for the Rust-driven phases would need a genuine backend change (a
     cache pre-check in `_prewarm_via_rust()` before building its Rust job list, or a hit/miss
     split reported back from the Rust binary itself) - left for a follow-up, not silently
     faked here.

     Verified via a headless Qt test driving the widget through a full synthetic sequence
     (`zones`/`zone`/`preparation`/`reachability` events matching cpgen.py's own `publish()`
     wrapper convention of injecting `zones_done`/`zones_total` onto every event, not just
     dedicated "zones" ones - an earlier draft of this same test omitted that and produced a
     misleading "the zones row didn't update" false alarm, since a raw hand-built `ZoneProgress`
     without an explicitly given `zones_total` looks exactly like the "no candidates at all"
     zero-total case the widget already renders differently): confirms every row starts at
     an honest "n/a (0/0)" cache-hit-rate rather than a fabricated non-zero number, confirms
     "preparation"'s cache-hit-rate column never changes from "n/a" even mid-run, confirms
     "reachability" shows its own real, changing cache-hit-rate exactly as before this rework,
     and confirms the "Zonen abgeschlossen" row's cache-hit-rate correctly accumulates across
     two separate zones within the same widget instance (75% after zone 1, 57% cumulative after
     zone 2 adds its own, worse-hit-rate numbers in). Also rendered the widget offscreen and
     grabbed a pixmap to confirm the overall compact shape independent of the automated text
     assertions. `python -m pyright python/generation_progress_widget.py` reports 0 errors/
     warnings.

287. **`GenerationDialog` no longer starts at a fixed 1200x700 regardless of content, and
     maximizes once the generated codeplug(s) are actually shown.** Explicitly requested after #286's `ZoneProgressWidget` compaction left a large blank area in the common
     `verbose_log=False` case (the log view starts hidden there and contributed no size at all
     once the progress table itself shrank): "Fenstergröße an Inhalt anpassen und minimale
     Größe" (fit the window to its content, and give it a minimum size).

     `self.resize(1200, 700)` (previously unconditional, set before any widget even existed) is
     now decided at the END of `__init__`, once the whole layout is built: `verbose_log=True`
     keeps that same generous size (the log view genuinely benefits from real screen space to
     read while streaming, and `QPlainTextEdit` has no size hint of its own that would make
     `adjustSize()` reserve room for it), `verbose_log=False` instead calls `self.adjustSize()`
     to fit the now-compact progress table plus buttons. `self.setMinimumSize(700, 220)` applies
     unconditionally either way, satisfying "minimale Größe" and preventing the dialog from
     being resized down to something unreadable.

     Separately, but for the same underlying reason (a compact starting size has no room for
     what comes next): "wenn die Rechnung abgeschlossen ist und der/die Codeplugs angezeigt
     werden, dann das Fenster maximieren" - `_on_finished()`'s own `if codeplug_dirs:` branch
     (where it embeds the just-generated `CodeplugViewerWidget` - map, per-codeplug tabs - into
     `self.stack`) now also calls `self.showMaximized()` right after switching to it, so the
     result view always gets whatever screen space is actually available instead of whatever
     arbitrary size the dialog happened to start at.

     Verified via a headless Qt test constructing `GenerationDialog` (worker thread terminated
     immediately after construction, before any real generation work could complete, to
     isolate just the `__init__`-time sizing decision from `cpgen.main()`'s own behavior)
     with `verbose_log=False`: confirms it starts clamped to the new `setMinimumSize(700, 220)`
     floor (its own `adjustSize()`-computed natural size is smaller still); with
     `verbose_log=True`: confirms it starts at the unchanged 1200x700. The `showMaximized()`
     addition itself is a single, low-risk line at an already-exercised call site (the existing
     "embed the viewer" branch) - not separately end-to-end tested here, since a realistic test
     would need a real generated codeplug output directory for `CodeplugViewerWidget` to parse,
     disproportionate to the size of this change. `python -m pyright python/config_gui.py`
     reports 0 errors/warnings.

288. **Real cache-hit-rate tracking for the "prewarm1"/"prewarm2" ("Ausbreitungsrechnung
     grob"/"fein") progress rows, replacing their static "n/a".** Explicitly reported as
     implausible: a live run showed "Zonen abgeschlossen"/"Erreichbarkeitsprüfung" pinned at a
     suspicious, unmoving 100% (hundreds of thousands of lookups, not a single recorded miss)
     while the two Rust-driven phases that actually do the slow work showed nothing at all.

     Root cause, NOT a display bug: `_evaluate_candidate_inner()`'s own per-candidate loop
     (behind "reachability") never computes a path-loss value live any more - `cached_path_loss_
     db()` either returns a cached (or fresh-failure-record) hit, or raises
     `MissingPathLossCacheError` and the caller skips that candidate outright (see that
     exception's own docstring: "Python never computes a link itself"). There is structurally NO
     code path where this loop's own `calculated_link_count` becomes nonzero - by the time
     "reachability" runs, `_prewarm_via_rust()` has already computed and cached everything it
     could moments earlier in the SAME zone check, so a report of "100%, zero misses" is
     technically *correct* for what it measures, just an near-constant, uninformative one - the
     real "how much of this run's own work was avoided by an existing cache" question can only
     be answered by looking at the phases that actually perform the computation.

     Fix: `_prewarm_via_rust()` (radiohorizon_zones.py) now pre-checks each cell against its own
     already-loaded, in-memory `_RepeaterPathLossCache` (`_repeater_path_loss_cache()` - the same
     shared instance the real reachability loop reads from later, so this costs nothing beyond
     existing in-memory dict lookups, no extra disk I/O) BEFORE handing the (still unfiltered,
     behavior-unchanged) job list to Rust, tallying how many of the cells about to be requested
     were already there vs. genuinely need computing. New module-level
     `_is_cell_path_loss_cached()` mirrors `cached_path_loss_db()`'s own "hit" definition exactly
     (a real cached value, OR a still-fresh failure record) so "hit" means the same thing in
     both places - a stale failure record correctly counts as "needs computing" in both, since
     `cached_path_loss_db()` itself discards it and raises for exactly that case. `emit()`/
     `run_stage()` (both local to `_prewarm_via_rust()`) now thread `cached_link_count`/
     `calculated_link_count` through every `ZoneProgress` emission for a stage, using the SAME
     pre-check counts throughout that stage's own running/partial/done events (known upfront,
     before Rust starts - the Rust binary's own progress callback reports raw job done/total
     counts only, no hit/miss split, so nothing from mid-run onward could refine this further
     even if it tried).

     `generation_progress_widget.py` needed NO changes at all: #286's redesign already forwarded
     `event.cached_link_count`/`calculated_link_count` generically for every phase, not just
     "reachability" - it was only ever the BACKEND that had nothing real to report for
     "prewarm1"/"prewarm2" before this. Only a stale comment (claiming these two phases have
     "no path-loss-cache concept of their own") got corrected; "preparation" (pure repeater
     discovery, genuinely no cache lookups) still, correctly, always shows "n/a".

     Verified with a standalone unit test against `_is_cell_path_loss_cached()` (a real cached
     value hits; a fresh failure record hits, matching `cached_path_loss_db()`'s own semantics;
     a STALE failure record - older than `FAILED_LINK_RETRY_AFTER_S` - does NOT count as a hit;
     a never-seen cell doesn't either; and `cached_path_loss_db()` itself agrees with
     `_is_cell_path_loss_cached()` for the same cached cell) plus a widget-level check driving a
     synthetic `ZoneProgress("prewarm1", cached_link_count=300, calculated_link_count=700, ...)`
     event through `ZoneProgressWidget` end-to-end and confirming its cache-hit-rate column
     shows "30 % (300/1000)" instead of the old static "n/a". A full Rust-integration test was
     not attempted - `_prewarm_via_rust()` returns immediately whenever
     `radiohorizon_precompute.rust_binary_available()` is false, so it wouldn't exercise the new
     code at all without a real built Rust binary and DEM/H3 test fixtures, disproportionate to
     this change. `python -m pyright python/radiohorizon_zones.py
     python/generation_progress_widget.py` reports 0 errors/warnings.

289. **`CodeplugStatusBar` (the capacity-metrics table atop `CodeplugViewerDialog`) wrapped
     in `tr()`.** Continuing #262/#264-289's incremental plan, at the user's own explicit "bau
     die lokalisierung schrittweise fertig" - the first slice of `MainWindow`-area code touched
     since #281's `GeneralTab`.

     `_COLUMNS` (the 10 column headers) is a CLASS-level tuple - same frozen-at-import risk as
     `_CONNECTIVITY_STATUS_LABELS` in #281 and `_CHANNEL_TABLE_COLUMNS` in #277, so it stays raw
     German at the class-body level and is only ever resolved through `tr()` at the actual
     `setHorizontalHeaderLabels([tr(column) for column in self._COLUMNS])` call inside
     `__init__` (an instance method, safe). Reused three already-catalogued keys ("Codeplug",
     "Kanäle", "Zonen") verbatim. Also covers the "no saved statistics" placeholder row and the
     three per-row tooltips (largest zone/largest roaming zone/largest scan list) - each
     converted from an f-string to `tr("...").format(...)` the same way every previous slice's
     dynamic status text has been. The zone/roaming-zone NAMES embedded in those tooltips
     (`zone_channel_max_name`/`roaming_zone_channel_max_name`) stay untouched - real GEO/DOK/
     Distrikt zone identifiers are user data, not UI chrome, same boundary as every earlier
     zone-name-handling decision in this migration.

     Verified via a headless Qt test building `CodeplugStatusBar()` directly, confirming all 10
     column headers translate under "en", confirming the no-saved-statistics placeholder and all
     three per-row tooltips (fed a synthetic stats dict) translate with their embedded values
     correctly interpolated; rebuilt under "de" and confirmed the headers exactly match the raw
     `_COLUMNS` tuple unchanged. `python -m pyright python/config_gui.py python/i18n.py` reports
     0 errors/warnings. Duplicate-key check against the full `_CATALOG_EN` (577 keys after
     deleting one accidentally re-added "Roaming-Zonen" entry, already catalogued earlier in
     this migration) found no further duplicates.

290. **Fixed: `_resolve_oversized_roaming_zone()` never actually shrunk a Hytera roaming
     zone**, real-world-reported: "PD755 UHF allows at most 32 channels per roaming zone, but
     zone '+BAYREUTH MAX DL' has 71 BrandMeister DMR members" on a plain, non-route (`mode:
     area`, `radius_km: 150.0`, `split_by_country: false`) geo-zone.

     Root cause: the function only ever read `getattr(model, "max_roaming_channels_per_zone",
     None)` - AnyTone's own attribute name. `HyteraModel` (hytera.py) declares the same concept
     under a DIFFERENT name, `max_channels_per_roaming_zone` (32 for every PD-series model) - so
     for a Hytera `model`, this getattr always returned `None` and the function bailed out
     immediately with no shrink attempted at all, regardless of how oversized the zone actually
     was. The function's own docstring even asserted this was "None for a manufacturer/model
     with no roaming concept at all (OpenGD77, **Hytera**)" - simply wrong; Hytera has this
     concept, just under its own name (see `cpgen._check_device_limits()`'s own comment on why:
     Hytera's RoamList.csv reads a roaming-flagged zone's plain `zone.channels` directly,
     filtered to DMR/BrandMeister, never `codeplug.roaming_zones`/`_build_roaming()`'s
     AnyTone-only deduplicated-by-frequency mechanism - a structurally different roaming
     representation, not just a differently-named limit).

     Also chased down, before finding the real cause, why the failing zone's name carried a
     country suffix ("...DL") despite `split_by_country: false`: `_build_geo_zones()`'s own
     Phase 3 does an UNCONDITIONAL per-country split for ANY geo-zone whose matched repeaters
     happen to span more than one country (a licensing/frequency-plan safety measure - see that
     phase's own existing comment) - entirely independent of the `split_by_country` config flag,
     which only reorders country-vs-size splitting for a "waypoints" route. Bayreuth's 150 km
     radius genuinely reaches across the Czech border, so a `split_by_country: false` "area"
     zone still ended up split per-country downstream, explaining the "DL"-suffixed name in the
     error message without there being a second bug in the country-split logic itself - see the
     function's own expanded docstring for why shrinking against the FULL, pre-split,
     cross-country candidate count (rather than a per-country one) is not just adequate but the
     only correct approach: `_resolve_oversized_roaming_zone()` runs BEFORE Phase 3's split, so
     once the cross-country total fits, every later per-country subset necessarily fits too (a
     subset can never exceed the whole it was drawn from).

     Fix: `max_per_zone` now checks BOTH attribute names (`getattr(...,
     "max_roaming_channels_per_zone", None) or getattr(..., "max_channels_per_roaming_zone",
     None)`), so Hytera's own zones now go through the exact same shrink loop AnyTone's already
     did. `_count_roaming_repeaters()`'s repeater-level count (vs. Hytera's own channel-level
     one) stays a deliberate, accepted over-estimate - same tolerance already documented for
     AnyTone, and a repeater contributing more than one DMR/BrandMeister channel to the same
     zone is rare.

     Verified with a synthetic scenario reproducing the exact real-world shape: a `HyteraModel`
     ("PD755 UHF", `max_channels_per_roaming_zone=32`) and 71 DMR/BrandMeister/color-coded
     repeaters (63 Germany, 8 "Czech Republic") spread outward from a center point matching a
     150 km-radius "area" `GeoZoneSpec` flagged `roaming_zone=True` - confirms the pre-fix
     `getattr` genuinely returns `None` for this model (`max_roaming_channels_per_zone` truly
     absent), confirms `_resolve_oversized_roaming_zone()` now returns a real adjustment
     (radius shrunk from 150 km to 60 km, 71 → 31 total), confirms the shrunk zone's own
     cross-country total fits `max_channels_per_roaming_zone`, and confirms the Germany-only
     subset (simulating Phase 3's later split) also fits - the concrete "does shrinking the
     total actually protect the later per-country piece" question this whole investigation
     turned on. `python -m pyright python/codeplug.py` reports 0 errors/warnings.

291. **Likely fix for `hytera_automation.read_from_radio()` getting stuck/timing out after
     a real Hytera CPS "Read successfully!" confirmation** - real-world reported: CPS's own
     toolbar "Read" completes and shows this separate success alert, but the automation's own
     "Read" progress dialog stays open behind it with a disabled OK, so the existing polling
     loop (which only ever checked THAT dialog's own OK button) spun until timeout and cpgen
     re-asked "kein Codeplug im CPS geladen" as if nothing had been read at all.

     Every OTHER CPS operation in this module (export/import contact, export/import channel)
     already expects and dismisses this exact same separate top-level "CPS"-titled success
     alert as its own explicit step (`_wait_for_window(lambda h, t: t == "CPS", ...)` +
     `_click_dialog_button(success_dlg, "OK")`) - `read_from_radio()` was the one function that
     never did, apparently written against (or tested live against) a CPS build/flow that didn't
     show it, or that enabled the "Read" dialog's own OK directly instead.

     Fix: `_dismiss_error_dialog_if_any()` (previously specific to CPS's own "The alias exist!"
     validation popup, but already a generic "find any owned dialog and click its OK via a real
     click" mechanism - BM_CLICK is confirmed live NOT reliable against this class of dialog,
     see that function's own docstring) gained an `exclude` parameter, passed through to its own
     `_find_owned_dialog()` call. `read_from_radio()`'s final polling loop now calls it with
     `exclude=read_dialog` on every iteration BEFORE checking the "Read" dialog's own OK button -
     `exclude` is needed because BOTH the "Read" dialog and the success alert are owned by
     `main_hwnd` at once, and a plain `_find_owned_dialog(main_hwnd)` call could return either
     one depending on EnumWindows' own (not z-order) enumeration order; without it, the function
     could easily "find" the "Read" dialog itself again and do nothing useful. Also handles the
     alert closing the "Read" dialog along with itself (rather than leaving it open for its own
     now-enabled OK to additionally be clicked) by checking `win32gui.IsWindow(read_dialog)`
     after each dismissal - if the whole thing is simply gone, that's success too, not a
     still-pending state to keep polling for.

     NOT verified live against a real Hytera CPS instance/connected radio - this whole module's
     own established convention (see its many "confirmed live" docstring notes) is that
     correctness here can only really be confirmed against the genuine application, which this
     environment has no access to. `python -m pyright python/hytera_automation.py` reports 0
     errors/warnings (syntactic/type correctness only). Needs the user's own live confirmation
     that a real "Read" -> "Read successfully!" sequence now completes without cpgen re-
     prompting for "kein Codeplug im CPS geladen".

292. **`MainWindow` (the whole main editor window: top-level tabs, "Datei"/"Tools"/"Über"
     menus, toolbar, load/save/reload flows, the "keine Länder konfiguriert" validation, the
     about dialog) wrapped in `tr()`.** Continuing #262/#264-291's incremental plan, at the
     user's own explicit "bau die lokalisierung schrittweise fertig" - this closes out
     `config_gui.py`'s own top-level tab bar and window-chrome text; the "Datei"/"Tools" menu
     actions and the "Sprache" submenu were already `tr()`-wrapped from the original i18n
     infrastructure work, before this slice-by-slice migration began.

     Covers the 8 top-level tab labels (reusing "Geräte-Standardwerte"/"Manuelle Kanäle" from
     earlier slices), the status bar's initial/loaded/saved/new-file messages, every "Datei"-menu
     confirmation dialog (unsaved-changes prompts before opening/generating/closing/reloading,
     each reusing one shared "Ungespeicherte Änderungen"/"Speichern"/"Verwerfen"/"Abbrechen" set
     of catalog entries across all four call sites), the "Neue Konfiguration"/"Konfigurationsdatei
     öffnen"/"...speichern unter" dialog titles, the "unbekannte Konfigurationsbereiche" recovery
     prompt, the "keine Länder konfiguriert" validation warning, load/save error dialogs, the
     "Kein Codeplug gefunden"/"Nicht verfügbar" informational popups, the toolbar (including its
     own `QToolBar("Aktionen", ...)` title-for-customization-dialogs string), and the About
     dialog's licensing/issue-reporting text (its own tagline and copyright line stay as-is:
     already-English and a proper name/year respectively).

     Found and fixed one real stable-key-vs-display-label bug (the same class as #267/#(map
     panel filters)/#280's `CodeplugViewerWidget`): `_TabLabelStyle` (a `QProxyStyle` paint-time
     override giving specific tab labels bold/italic by EXACT TEXT MATCH against the tab bar's
     own real, currently-displayed text - see its own class docstring) was constructed with
     `bold_labels={"Codeplugs"}, italic_labels={"Kanäle (Quellenvergleich)"}` - raw German
     literals that would silently stop matching the moment the SAME tab's own `addTab()` call
     got wrapped in `tr()` and started showing "Channels (Source Comparison)" under English
     instead, quietly dropping the italic styling with no error or warning anywhere. Fixed by
     constructing both sets with `tr(...)` too, at the exact same call site, so both sides of the
     later per-paint text comparison always agree regardless of active language - "Codeplugs"
     happens to be identical in both languages, but "Kanäle (Quellenvergleich)" is not.

     Verified two ways, since a full `MainWindow()` construction is impractical to test headlessly
     here: (1) a plain `tr()` catalog test covering all 26 non-format-string keys plus 6 dynamic
     format-string ones from this slice, confirming correct English translation and unchanged
     German defaults; (2) a direct, standalone test of `_TabLabelStyle` (no `MainWindow` needed -
     it's a self-contained `QProxyStyle`) confirming its own `_italic_labels`/`_bold_labels` sets
     contain the CORRECTLY TRANSLATED text under "en" (`{"Channels (Source Comparison)"}`, not
     the raw German) and the original German text under "de", proving the stable-key fix actually
     holds under both languages. Constructing `MainWindow()` itself was not attempted - an
     earlier, unrelated investigation this session already confirmed live that it can hang
     indefinitely, almost certainly on `GeneralTab`'s own live country-cache network lookup when
     no local cache exists yet, which this sandboxed environment has no path to complete.
     `python -m pyright python/config_gui.py python/i18n.py` reports 0 errors/warnings.
     Duplicate-key check against the full `_CATALOG_EN` (620 keys after this slice, after
     deleting one accidentally re-added "Nicht verfügbar" entry already catalogued earlier in
     this migration) found no further duplicates.

     This closes out the config_gui.py-focused i18n migration's originally-scoped surface -
     every top-level tab, dialog, and menu built directly by this file now goes through `tr()`.
     Genuinely remaining, explicitly out-of-scope-by-design text: other-module strings
     (anytone.py/radiohorizon.py/repeaterbook.py/... - #271/#279/#281's own boundary), user DATA
     rather than UI chrome (zone/contact/codeplug names throughout), and proper nouns/brand names
     (manufacturer names, data-source domains). A remaining, not-yet-investigated area is
     whether any dynamically-built widget content elsewhere in this file (e.g. per-manufacturer
     settings editors reached only conditionally) still has an untouched corner - a final full-
     file grep sweep would be the natural next step if further slices are wanted.

293. **Hytera list references use stable identities and confirmed CPS state.**
     The user's RXGroups.csv contains both 9/Local and 1/Local. Importing both as !Local
     makes alias-based selection ambiguous; repeated IDs can also arrive under different
     labels. One canonical catalog now reads RX-group and digital TX references, deduplicates
     by ID and disambiguates colliding names with ID suffixes. All consumers use that catalog.
     A fresh contact export verifies the native import before RX lists proceed. Missing RX
     contacts are checked before clearing members; remove/add operations wait for readback,
     and failed groups stop the full import rather than cascading into channel/roam errors.
     Roam phases share alias reconciliation: tree order alone does not trigger deletion;
     stale records are reused for missing aliases, only surplus records are deleted, and the
     open alias and resulting roster must match. Delayed tree publication does not trigger
     another destructive click. Multiple equally close navigation bars are rejected.
     Verified with the user's generated CSVs and isolated simulated CPS transitions, including
     reordered rosters, delayed/blocked deletion, empty targets and incomplete contact import.
     No live CPS interaction was performed for this change.

294. **#291's `read_from_radio()` fix was itself wrong; found and fixed live, plus four
     more real bugs found by actually driving CPS end-to-end against a connected radio.** At
     the user's own explicit direction ("geh den kompletten weg durch und fixe alle
     auftretenden fehler") this session drove a real, running Hytera CPS and a real connected
     PD755 UHF radio directly via standalone scripts calling into `hytera_automation.py`
     (Qt widgets can't be clicked directly), peeling back one masked bug at a time:

     (1) #291's `exclude=read_dialog` fix checked only `_dismiss_error_dialog_if_any(main_hwnd,
     exclude=read_dialog)`, which never finds a "CPS" success alert owned by the Read dialog
     itself rather than by `main_hwnd` - confirmed live via direct `GW_OWNER` inspection that
     this is exactly what happens. `read_from_radio()` now also checks
     `_dismiss_error_dialog_if_any(read_dialog)` (no exclude) every iteration, and polls
     `has_codeplug_loaded(main_hwnd)` for up to 10s after the dialogs clear before declaring
     success, rather than trusting dialog dismissal alone. Confirmed live: reads a real
     codeplug from a real connected radio without cpgen re-prompting "kein Codeplug im CPS
     geladen".

     (2) Every CPS operation that blindly clicked OK on a "CPS"-titled dialog was masking
     real rejections - CPS reuses that exact window title for both success confirmations and
     failure messages, distinguishable only by the Static text inside. Fixed via
     `_click_cps_dialog_or_raise()` (reads the message, raises with it if it contains "fail",
     applied at contact export/import and channel export - channel import already had its own
     equivalent check).

     (3) Once (2) stopped masking errors, contact import failed live with "The length of Call
     Alias in row: 32 ... is too long!". Bisected CPS's real limit at exactly 16 characters
     (`probe_alias_length.py`, minimal single-row imports; 16 = accepted, 17 = the whole import
     rejected, not just the offending row). Fixed via `HYTERA_CONTACT_ALIAS_MAX_LENGTH = 16` +
     `_truncate_contact_alias()`, applied in `build_reconciled_contact_rows()` and (for
     consistency with what CPS actually stores) in #293's own `_group_contact_aliases()`.

     (4) Truncation alone then surfaced CPS's "already exists!" rejection for two manual
     contacts sharing one truncated alias - a real, pre-existing risk since the same
     callsign can legitimately hold multiple DMR IDs (radioid.net). Fixed via
     `_dedupe_contact_alias()`, appending a numeric suffix and shrinking the base string to
     stay within 16 chars.

     (5) With (2)-(4) fixed, the user's actual codeplug (1073 manual contacts + 81
     talkgroups = 1185) still failed: CPS has a hard, previously-undeclared 1024-contact
     ceiling on the DMR Services Contact sheet. `HyteraModel.max_contacts = 1024` added,
     activating `cpgen.py`'s existing generic `_check_device_limits()` warning for Hytera the
     same way it already fires for AnyTone/OpenGD77 - this turns a deep, confusing live-CPS
     failure into an early, actionable pre-generation warning, but does NOT itself shrink the
     user's contact list; the user's current config still exceeds the limit by 161 contacts
     and needs `collect_heard_contacts`/`read_static_talkgroups` scope reduced, or manual
     `contacts:`/`talkgroups:` trimming, before Contact sync can succeed end-to-end.

     Bugs (1)-(4) confirmed live against the real CPS/radio; (4) additionally has an offline
     unit test. `python -m pyright python/hytera_automation.py python/hytera.py` reports 0
     errors/warnings. Rx Group List/Digital/Analog Channel/Zone sync stages were not yet
     exercised live in this session - blocked on the still-open 1024-contact overflow in (5).

295. **Setting a channel's Tx Contact in CPS is slow with a long Contact list - the
     codeplug's one shared default contact now always sorts to the very top, both in CPS and
     on the device.** Explicitly requested ("das setzen des TX-Kontakts im hytera-CPS ist sehr
     langsam, wenn die Kontaktliste lang ist"), then clarified live: the device already sorts
     its own Contacts menu alphabetically, but CPS's own Contact grid/Tx Contact Name combo
     does NOT re-sort at all (see `_set_contact_list_sort()`'s own docstring - that checkbox is
     a device-only runtime flag) - it lists rows in plain import/"No." order, so a text prefix
     alone can't move anything to the top of THAT list; only actual row position can.

     Two independent fixes, since the two lists (CPS's own unsorted grid vs. the device's
     alphabetically-sorted Contacts menu) are ordered completely differently:

     - `CONTACT_DEFAULT_PREFIX = "!!"` (vs. the existing `CONTACT_TG_PREFIX = "!"` every other
     pinned talkgroup gets) wins the device's own alphabetical sort against every other
     talkgroup too, not just against `CONTACT_MANUAL_PREFIX = "%"` contacts.
     - `build_reconciled_contact_rows()` now takes `default_contact_id` and always places that
     one entry as row No. 1, ahead of every kept/manual/other talkgroup row - the actual fix
     for CPS's own unsorted Tx Contact Name combo.

     The default contact's ID is found via the new `_default_contact_id_from_channels_csv()`:
     since cpsprogrammer.py's own module docstring already establishes that every DMR channel
     in a cpgen codeplug shares the exact same Tx Contact, the first `type == "d"` row's own
     `txcontact2` already identifies it - no need to re-derive `codeplug.resolved_default_talkgroup`
     from a live `Codeplug` object this file-based automation module never has access to.
     `_group_contact_aliases()` (RX Group List Member/TX Contact Name lookups) applies the same
     prefix substitution, otherwise it would compute the wrong, no-longer-real alias for that one
     talkgroup and every reference into it would fail to resolve.

296. **A real PD985 Zone sync failed with "Kanal 'DB0BT-70FM' ist weder in CPS Available noch
     bereits in Members vorhanden" - the generation side was already correct; the gap was a silent
     partial Channel-import failure with no post-import verification.** Investigated on the
     operator's own request to re-check Zone generation ordering ("zonen erst, wenn digitale und
     analoge kanäle stimmen"). Two findings, only one of which explains the live crash:

     (1) `clear_and_fill_from_csv()`'s own order was already correct - `sync_channels_via_import()`
     (Digital+Analog Channel, full "Erasure" reconcile) already runs strictly before
     `load_zones_from_csv()`/`sync_zones()`. Directly inspecting this operator's own real generated
     output (`Documents/cpgen-Radio/DB9CR-1 PD985/`) confirmed both `DB0BT-70BRANDMEI` (digital) and
     `DB0BT-70FM` (analog) are legitimately, consistently present in both `Channels.csv` and
     `ZoneList.csv` - no naming collision (checked every alias in `Channels.csv`+
     `Channels_ListenOnly.csv` case-insensitively, all unique), no stale reference. Not a generation
     bug.

     (2) The actual root cause: CPS reported the Channel-Import as successful (no "fail"/"not valid"
     text `_check_channel_import_result()` already knows to catch - the same narrow-wording gap the
     module's own "Erasure" header comment already documents for a DIFFERENT, whole-workbook
     rejection once caught the same way), yet apparently didn't actually create every target row -
     Zone sync then failed several steps later trying to reference a channel that was never really
     there, a confusing place to first surface a Channel-Import problem. `sync_channels_via_import()`
     now re-exports and re-compares the full roster against the target immediately after
     `import_channel_list()` returns (reusing the same `_read_exported_channel_rows()` comparison
     already used to skip a no-op import), raising an immediate, actionable
     error naming exactly which digital/analog Channel Aliases are missing instead of trusting the
     dialog text alone.

     Separately, while reading this code: `cpsprogrammer.build_files()` computed a SECOND
     `display_names` dict from its own listen_only `build_channel_rows()` call (Channels_ListenOnly.csv)
     and discarded it (`listen_only_rows, _ = build_channel_rows(..., listen_only_only=True)`) - a
     real, if unrelated to today's crash (DB0BT isn't listen_only), bug: `build_zone_rows()`/
     `build_scan_rows()`/`build_roam_rows()`'s own `id(c) in display_names` filter silently dropped
     any Zone/ScanList/RoamList member that happened to be a listen_only (SWL/license-free/marine)
     channel, even though that channel DOES become a real, importable device channel via Hytera CPS's
     native "Rx Only" column - leaving it real but orphaned, referenced by no Zone. Fixed by merging
     both dicts before calling build_zone_rows()/build_scan_rows()/build_roam_rows().

297. **radioid.net DMR-ID caching was already correct (confirmed live: 2805 of 2486+ cached
     `user_id_*.json` files were from the previous day, only ~161 genuinely new that day) - the
     operator's own "die wurden gestern schon runtergeladen, werden die nicht gecacht?" was solved by
     explaining the existing cache, then asked to be made faster regardless.** `get_user_by_id()`'s
     own freshness check (`_is_cache_fresh()`) issued TWO filesystem syscalls per ID
     (`path.exists()` then `path.stat()`) - fixed to one (`stat()` in a try/except), a small but
     universal win. The bigger one: a ~2500-ID Last Heard sweep - almost entirely cache hits -
     still issued that stat pair once per ID sequentially, worse under Windows' real-time AV
     scanning of individual file opens. New `Radioid.get_users_by_ids()` determines the WHOLE
     batch's freshness from one `os.scandir()` of `cache_dir` up front (its own `DirEntry.stat()`
     is served from the directory-listing data the scan already fetched, no extra per-file
     syscall), then still reads each hit's own JSON content exactly once and still resolves a
     genuine miss one at a time via `get_user_by_id()` itself (this module's own "no parallel
     pool" rate-limit history untouched). `cpgen.py`'s Last Heard resolution loop now calls this
     instead of `get_user_by_id()` per ID; verified byte-for-byte identical results against the
     real 2000+-entry production cache before and after. `on_error`/`progress` callback
     parameters keep the exact same per-ID error-reporting and wall-clock-gated progress printing
     the old inline loop had.

298. **A 1750-Hz repeater-access burst must not become Hytera RX/TX CTCSS.**
     The failing PD985 dataset contained five analog rows with `ctcss=1750.0`.
     The shared Hytera CSV reader previously accepted any positive number and wrote it
     as CTCSS on both sides. Exclude this known tone-burst value in that reader, which
     also protects already-generated files and listen-only input. Keep the channel and
     warn that the operator must trigger the burst on the radio; do not invent a
     replacement CTCSS frequency. Tone-burst access and continuous-tone access are
     separate mechanisms (<https://ukrepeater.net/access.html>). Offline regression
     checks cover both input files, ordinary CTCSS, no-tone rows and XLS fields.
     Live CPS rejected a single 1750-Hz test row with `The "CTCSS" in row: 5 of sheet:
     Analog Channel is not valid!`. All five affected real channels then imported
     successfully with the correction; a fresh export matched every XLS field.
     The original 69 digital / 3 analog rows were restored and verified afterward.
     This test did not verify the full 182-channel target import; see #299 for the
     additional OV-alias defect. The initially suspected
     `Monitor Squelch Mode` value was accepted in a live one-channel round trip and
     is deliberately unchanged.

299. **CSV formula protection is transport encoding, not part of a Hytera alias.**
     The OV names `-B11NURNBERG-SUD`, `-B25NURNBERG-NOR`, and `-B40HERZOGENAURA`
     already fill the 16-character Channel Alias field. CPSProgrammer's CSV writer
     prefixes them with an apostrophe because they start with `-`. Hytera automation
     previously copied that prefix literally, producing 17-character aliases. Live
     CPS accepted the shorter prefixed OV name but silently rejected the long one;
     removing only the transport apostrophe made the same simplex channel import and
     re-export exactly. Simplex and the OV frequency were unchanged in this comparison.
     This is a second issue beyond the 1750-Hz tone-burst bug in #298.

     Keep CSV protection in the writer. Its shared decoder recognizes the writer's
     own prefix using `_csv_safe_value`; both digital and analog CSV paths apply it
     to aliases. Native XLSX cells explicitly use string type so decoded `=` names
     cannot turn into formulas. Do not truncate the protected string: that would
     still leave a bogus apostrophe and break ZoneList references to the original
     name. Offline tests cover the real dataset's 251 unique aliases, both CSV input
     files, OV zone membership and literal formula-like XLSX text.

     A subsequent running automation imported the full dataset: a read-only CPS tree
     comparison matched all 69 digital and 182 analog target aliases in order, with
     no test aliases remaining. The one-channel corrected OV test also verified every
     native XLS field by export; the full-tree check verifies aliases, not every field.

300. **Roam tree captions must never replace the field-based alias roster.**
     After duplicate deletion on a PD755, the visible captions were OBERFRANKEN,
     BMCL BAYERN OBE, BMCL FRANKEN, BMCL INGOLSTADT and BMCL MNCHEN, but opening
     records showed BAYREUTH MAX, OBERFRANKEN, BMCL BAYERN OBE, BMCL FRANKEN and
     BMCL INGOLSTADT. The old duplicate-removal loop assigned those stale captions
     back into `names`, undoing its own initial field-based read. Subsequent rename
     and surplus-deletion decisions therefore used a false roster. An alias popup
     then became `app.top_window()`, causing a misleading SysTreeView32 lookup error.

     Observe structural deletion by count, then re-read all actual alias fields and
     verify that the duplicate count fell. Apply the same field-based refresh after
     surplus deletion and rename; reopening records catches deferred validation or
     rollback before declaring a rename successful. Pin Roam tree lookups to the
     known main-window handle and surface pending/navigation-time CPS errors directly.
     The field refresh belongs in the shared reconciliation used by both Roam phases.
     Offline replay demonstrates that the previous code fails with shifted captions;
     it covers single/both duplicate disappearance, rename rollback, unchanged second
     runs, popup error reporting and main-window binding.

301. **A repeater's "BrandMeister" network tag must reflect an ACTIVE connection, not mere
     presence in BrandMeister's own device registry - and the freshness check needed the
     registry's own fetch time as its reference, not real wall-clock "now".** Explicitly
     requested ("bei der Quelle Brandmeister nicht nur prüfen, ob vorhanden, sondern auch ob
     aktiv verbunden"), as part of a broader "majority vote across sources" ask for DMR repeater
     network affiliation. `repeaters._from_radioid()` used to add "BrandMeister" the moment
     `Brandmeister._build()`'s own device-registry lookup found ANY match at all
     (`devices.get(repeater.get("locator"))`), regardless of how stale that match's own
     "last_seen" was.

     First attempt compared a device's own "last_seen" against `datetime.utcnow()` directly -
     wrong, confirmed against the real cached `devices.json` (33124 devices): that file is itself
     cached for up to `max_cache_age_days` (90), so every device's own `last_seen` ages together
     with the LOCAL COPY of the registry, not with the device's real connection state. Against a
     real 9-day-old cache, this made 0 of 33124 devices look "connected" - a regression, not a
     fix. The correct comparison is against the registry's own FETCH time (`Brandmeister.
     _devices_as_of()` - the `devices.json` cache file's own mtime), not real "now" - against
     that reference, all 33124 devices had a "last_seen" under 24h old (median ~2 minutes, max
     23.9996h), suggesting BrandMeister's own endpoint already applies roughly that same cutoff
     internally. `Brandmeister._build()` now computes `device_actively_connected(device, as_of)`
     ONCE, at the one point it actually knows the registry's own fetch time, and bakes the result
     into the merged/cached per-country record as `"brandmeister_active"` - `_from_radioid()`
     just reads that precomputed field back (falling back to plain presence for an
     already-cached, pre-fix country file) rather than ever recomputing it later against a
     wall-clock "now" that could be arbitrarily far from when the underlying snapshot was
     actually taken. `get_hotspots()` (BrandMeister's own live device-registry-backed "My
     Hotspots" default) applies the identical fix for the same reason.

302. **Every digital channel's default Receive Group List/TG List now references "BM
     Pinned" (every pinned talkgroup, any timeslot), not "BM Pinned TS2" (only the ones normally
     running on TS2, plus manual entries).** Explicitly requested, and explicitly NOT resolved by
     renaming a label: `RX_GROUP_PINNED` ("BM Pinned") and `RX_GROUP_PINNED_TS2` ("BM Pinned
     TS2") are two genuinely different, independently useful lists build_receive_group_lists()
     already built (see its own docstring) - renaming one to collide with the other would have
     broken whichever CPS reconcile/import relies on every list name being unique. Rewired
     instead: `anytone.build_channels()`, `opengd77.build_channels()`, and
     `cpsprogrammer.build_channel_rows()` (Hytera's own "rxgroup2") all now check for and
     reference `RX_GROUP_PINNED` where they used to reference `RX_GROUP_PINNED_TS2` -
     `cpsprogrammer.py`'s own `rx_group_ts2_name` parameter/variable renamed to `rx_group_name`
     throughout to stop implying a TS2-specific meaning it no longer has. `RX_GROUP_PINNED_TS2`
     itself, and its own `_assign_timeslot()`-based computation, are UNCHANGED - it's still built
     and still exported as a selectable list on the radio, just no longer the one any channel
     references by default. User-facing strings (config_gui.py's global/per-codeplug
     "receive_group_list_enabled" checkbox/combo labels and tooltips, plus their i18n.py
     translations) updated to say "gepinnte Talkgroups"/"Brandmeister Pinned" rather than the now
     inaccurate "TS2"-qualified wording.

303. **Hytera GPS/RRS position reporting and "One Touch Call / Menu" automation, run before
     every other CPS edit.** Explicitly requested in stages: first a general spec typed from
     memory (field names like "RRS & GPS Radio ID"), then corrected against three real screenshots
     of an already-configured PD755 once it became clear the typed spec didn't match the real CPS
     field names/layout at all (the real field is "Control Center ID", not "RRS & GPS Radio ID" -
     exactly the kind of mismatch this project's own history keeps finding whenever a spec is
     typed from memory instead of read off a live screen). Implemented once, from the screenshots,
     not guessed beforehand.

     Three genuinely different UI shapes needed three different helpers, none of which existed
     yet: (1) `_set_static_field()` auto-detects checkbox/combo/edit by control class for the many
     plain "label: value" fields on Accessories/Network; (2) `_find_row_value_controls()` (plus
     `_set_row_fields()`) anchors on a row's own UNIQUE leading label (e.g. "Report Interval Time",
     "RRS Port") to reach several Edit controls sharing one row whose own short sub-labels
     ("[hour]", "Identifier") repeat once per row and can't be searched by text alone - extended
     with an `occurrence` parameter because "Netmask" itself repeats TWICE on the whole Network
     page (Radio to PC Network vs. Radio to Radio Network) with two different target values; (3)
     `_menu_checkboxes()`/`set_general_menu_settings()` discovers the Menu page's own checkboxes
     live by BS_CHECKBOX/BS_AUTOCHECKBOX/BS_3STATE/BS_AUTO3STATE style bits rather than a
     hardcoded list - the operator's own direct observation is that the checkbox SET differs
     between real Hytera models, unlike every other page this module automates. Enabling repeats
     in passes (up to 10) since checking a parent checkbox can only newly enable a child starting
     the NEXT pass; a checkbox still disabled after every pass is tolerated (nothing this function
     can do), but one that's enabled and still unchecked raises an error.

     Two digital-channel-level fields (Location Info Revert Channel, RRS Revert Channel) were
     added to the ALREADY-EXISTING `correct_digital_channel_service_fields()` pass alongside IP
     Multi-site Connect - both show the same colored-circle-icon combo control as Scan List/Roam
     List in the real screenshot, both fixed at "Selected" for every channel this module
     generates, no per-codeplug config concept.

     The user's own direct question - "does 262999 need to exist as a Contact?" - is answered by
     the screenshot itself: "Control Center ID" is a plain numeric Edit field, not a combo tied to
     the Contact list (unlike a channel's own Tx Contact Name), so no.

     NOT YET CONFIRMED LIVE (flagged directly in the code, unlike everything else in this
     session): the "One Touch Call / Menu" tree item's own CONTENT DIALOG TITLE once opened - "Menu"
     is this module's own first guess (matching how every other page's title is just its own last
     tree segment), but it could be the full "One Touch Call / Menu", or a page with its own
     internal nav-bar splitting the two into separate sections the way Zone/Roam/Rx Group List
     already do - needs a live run to confirm or correct. "PC IP"/"Control Center IP" (Network
     page) are deliberately never written, based on their own visibly different (non-editable-
     looking) rendering in the same screenshots relative to every real editable field around them -
     not independently confirmed either way, since testing a write risks a rejected/no-op edit
     derailing every subsequent field write on that same page.

304. **#303's Menu tree path guess was wrong: "Menu" is its own standalone tree item, a
     SIBLING of "One Touch Call / Menu" - not the same page under two names.** Confirmed live, the
     hard way, on a real PD985: `set_general_menu_settings()` targeted tree path
     `["Conventional", "General Setting", "One Touch Call / Menu"]`, which opened a real page (a
     One-Touch-Call/numeric-keypad speed-dial grid - Call Mode/Call List/Call Type/Menu-Feature-
     List columns, nothing resembling a checkbox list at all) whose own tab title is literally "One
     Touch Call / Menu" - so `_find_content_dialog(main_hwnd, "Menu", ...)` correctly found no
     dialog titled exactly "Menu" and raised, failing the whole CPS run's very first step ("No open
     'Menu' record editor found"). A real PD985 tree screenshot afterward showed "Menu" as its own
     distinct item directly below "One Touch Call / Menu" in the General Setting group. Fixed by
     targeting that real sibling tree item text directly.

305. **#304's fix worked (Menu: 55/61 enabled live on a real PD985) - the very next step then
     failed on "Report Interval Time [day]" being one combined Static label, not "Report Interval
     Time" alone.** Confirmed live: this CPS form's own convention (already correctly guessed for
     "GPS Update Time [s]"/"Report Interval Distance[m]", both single-value fields) also applies to
     a MULTI-part row's own anchor - the bracketed FIRST unit ("[day]") is part of the SAME Static
     control as the row's leading text, while the remaining units ("[hour]"/"[minute]"/"[second]")
     are separate short Static labels of their own. `_find_row_value_controls()`'s own generic
     row-matching logic needed no change, only the two literal anchor strings
     (`_set_row_fields(content_hwnd, "Report Interval Time", ...)`/`"The Longest Report Time"`)
     did - now `"Report Interval Time [day]"`/`"The Longest Report Time [day]"`.

306. **"The Longest Report Time" dropped from set_general_accessories_settings() entirely,
     not just re-anchored.** #305's `"The Longest Report Time [day]"` guess still failed live
     ("found 0x") - explained by the operator directly: on the real device this whole row is
     greyed out (only editable while Report Start/Stop Time is enabled, and GPS_ACCESSORIES_FIELDS
     explicitly turns both off), so its own real label text was never actually confirmable live at
     all. Rather than keep guessing at a disabled control's own text, dropped the write entirely
     per the operator's own explicit "die Einstellung ist grau, kannst du weglassen" -
     GPS_LONGEST_REPORT_TIME constant removed, "Report Interval Time" (which IS live, GPS Trigger
     having Time/Distance enabled) kept as the only four-part time row this function still sets.

307. **set_general_network_settings() now touches ONLY "Control Center ID" - every IP/
     netmask/subnet/port/identifier/checkbox field #303 originally tried to set there was wrong to
     ever touch at all.** The `_find_row_value_controls(content_hwnd, "Radio Control Station IP",
     4)` attempt failed live ("Nur 0 Wertefelder ... gefunden") before the deeper problem ever
     surfaced: explicitly requested, "In dieser Maske ausschließlich die Control Center ID setzen,
     alles andere so lassen wie es ist" - every other field on this page is real per-radio network
     configuration (confirmed live: "Radio IP"/"Control Center IP" differ between two real
     screenshots of what should otherwise be an identical page), not something this project's
     generic GPS/RRS automation has any business overwriting. NETWORK_PORT_ROWS/NETWORK_IP_ROWS
     removed entirely rather than fixed - there was never a right set of values for this module to
     write there in the first place.

308. **Location Info Revert Channel/RRS Revert Channel writes moved to AFTER the Roam
     List/Auto Start Roam block, not interleaved between IP Multi-site Connect and Roam List.** A
     live PD985 run after #303-#307 showed a real channel's own Roam List still "None" (should
     have been a real list) with Auto Start Roam left off - the operator's own diagnosis, matching
     this exact code's own pre-existing comment almost verbatim ("Auto Start Roam ist grau, solange
     keine Roam List gesetzt ist. Also erst Roam List setzen, dann Auto Start Roam"): the Roam
     List combo's own item list only shows real configured lists once IP Multi-site Connect is
     already checked (see that block's own docstring, itself from an earlier live debugging
     session). #303 had inserted the two new Revert Channel writes RIGHT BETWEEN IP Multi-site
     Connect and Roam List - not proven to be the actual cause (the target roam_list value itself
     was never independently checked), but a needless risk regardless: that exact three-field
     ordering was already fragile enough to need one real live-debugging session of its own, so
     nothing unrelated gets inserted into the middle of it again. Both fields now write after the
     whole Roam List/Auto Start Roam block completes instead.

309. **A leftover Hytera Roam List keeps a stale zone's own real name after that zone's
     "roaming_zone" flag is removed entirely, and "IP Multi-site Connect" was unconditionally True
     for every digital channel regardless of whether it's actually a roaming member.** Explicitly
     requested after the operator renamed a zone ("Bayreuth Max" -> "Franken Max") and discovered
     no zone was flagged `roaming_zone` at all this run: `RoamList.csv` then goes entirely missing
     (build_roam_rows_from_zones() returns `[]`), so `_reconcile_roam_aliases()`'s own targets list
     is empty - its existing delete loop already deletes every roaming zone down to `max(1,
     len(targets))` == 1 (CPS won't let the very last Roam List record be deleted at all, same as
     Contact/Zone/Rx Group List), but that ONE surviving record keeps whatever name it happened to
     have (the stale "$+BAYREUTH MAX"), which reads as real, still-active roaming configuration.
     Fixed: once `targets` is empty and exactly one record remains, it's renamed to a fixed,
     unmistakably-inert sentinel (`ROAM_LIST_EMPTY_PLACEHOLDER_NAME = "KEIN ROAMING"`) via the
     same field-verified rename path `_reconcile_roam_aliases()` already uses elsewhere.

     Separately, `ip_multi_site_connect` (a `HyteraChannelValues` field previously hardcoded True
     for every generated digital channel - see #303/DIGITAL_CHANNEL_IP_MULTI_SITE_CONNECT) is now
     tied to the SAME per-channel `roam_list` membership `auto_start_roam` already depends on: True
     only when `load_channels_from_csv()`'s own `roam_list_by_channel` lookup finds a real target
     for that channel, False otherwise (including the "no roaming zone at all" case, where every
     channel now correctly gets it unchecked instead of forced on). Explicitly requested: "im Fall,
     dass keine Roaminzone im cpgen selektiert ist ... IP Multisite connect aus."

310. **Hytera has no "GPS-Roaming" concept at all (AnyTone's own "GPS Ranging" feature) -
     its three checklists ("Geo-/DOK-/Distrikt-Zonen: GPS-Roamingzone aktivieren") are now greyed
     out, not just silently ineffective, when the config editor's manufacturer is Hytera.**
     Confirmed by grep: hytera.py has zero references to "gps_roaming" anywhere -
     `codeplug._build_gps_roaming_zones()` only ever gets called from AnyTone's own build path, so
     a Hytera codeplug's own `gps_roaming_zone_names`/`gps_roaming_dok_zones`/
     `gps_roaming_distrikt_zones` config would be silently read and then simply never acted on -
     the exact same class of gap `set_analog_aprs_supported()` (Hytera has no analog APRS) and
     `set_country_zones_supported()` (no alphabetical country/prefix zones) already close for
     their own manufacturer-specific dead ends. New `RoamingZonesEditor.set_gps_roaming_supported()`
     disables (Qt's own automatic title-and-contents greying, not just hiding - DMR-Roaming stays
     fully usable for Hytera via RoamList.csv) the three GPS-Roaming QGroupBoxes, called from the
     same manufacturer-change handler that already toggles `roaming_zones_box`'s own visibility for
     OpenGD77. Known gap left open: the DOK/Distrikt map pickers' own right-click GPS-Roaming
     toggle (`_on_roaming_toggle`, JS-driven) reaches the exact same config keys and isn't blocked
     yet.

311. **#310's own "known gap" closed: the DOK/Distrikt map pickers' right-click GPS-Roaming
     checkbox is now greyed out for Hytera too, not just the three static checklists.**
     `RoamingZonesEditor` gained a `gps_roaming_supported()` getter alongside #310's own
     `set_gps_roaming_supported()` so `_open_dok_map_picker()`/`_open_distrikt_map_picker()` can
     read the same manufacturer-driven flag when building `DokMapPickerDialog`/
     `DistriktMapPickerDialog`. `_dok_roaming_map_script()` (shared by both pickers' own right-
     click popup) takes a new `gps_roaming_supported` parameter: the GPS-Roaming `<label>`/
     `<input>` in the popup stay visible (same "grey out, don't hide" choice as the checklists -
     still shows a previously-set flag) but get a real HTML `disabled` attribute plus greyed
     label text when False, so the checkbox can't be (re-)toggled while Hytera is selected. Both
     dialog classes also gained a Python-side `kind == "gps" and not self._gps_roaming_supported:
     return` guard in their own `_on_title_changed()` before invoking `on_roaming_toggle` -
     defense in depth against the JS `disabled` attribute somehow being bypassed, not something
     believed to be reachable in practice.

312. **A single-point geo-zone ("area", or a 1-point "waypoints" entry - a genuine center
     point) that's too big for the target device now hard-aborts generation by default, instead
     of automatically shrinking its own radius - GeoZoneSpec.sort_by_distance (already existed,
     previously only an output-ordering hint) now also switches this to an automatic, distance-
     based truncation instead.** Explicitly requested across several messages, converging on:
     "Wenn zu viele Kanäle in der Zone oder zu viele Roaming-Kanäle in der Roaming-Zone für das
     Gerät [sind], dann abbrechen mit Fehlermeldung ... [sort_by_distance an ->] weiter entfernte
     Kanäle, die nicht in die Zone passen, automatisch weglassen ... nach Abschneiden der
     überzähligen weiter außen." A real, >=2-point "waypoints" ROUTE is completely unaffected -
     its own existing country/size-split-along-the-route behavior (`_resolve_oversized_geo_zone()`)
     is unchanged, and never raises the new `GeoZoneCapacityError` - a route has no single "center
     point" to abort or truncate around in the first place, and splitting it never risks losing
     the specific place the zone was built to cover the way shrinking a center-point zone's own
     radius could.

     Two independent capacity checks, both now living directly in `_build_geo_zones()`'s own
     per-piece loop (removed `_resolve_oversized_roaming_zone()`/`_count_roaming_repeaters()`/
     `is_roaming_repeater()` entirely - all three were only ever called from the old radius-shrink
     path this replaces): (1) the zone's own total channel count against
     `model.max_channels_per_zone` - truncating (closest-first, via the existing
     `_zone_channel_sort_key()`) removes a repeater's channel from the zone ENTIRELY; (2) for a
     `roaming_zone=True` piece, its own roaming-ELIGIBLE subset (BrandMeister DMR channels, via
     the shared `is_roaming_channel()`) against whichever of AnyTone's
     `max_roaming_channels_per_zone`/Hytera's `max_channels_per_roaming_zone` the model has -
     truncating this one only narrows which channels count as ROAMING members, via a new
     `GeneratedZone.roaming_channels: list[GeneratedChannel] | None` override field (None = derive
     the old way, filter `zone.channels` by `is_roaming_channel()` at build time) - the excluded
     channels stay completely normal, transmittable zone members, never removed from the zone
     itself. `cpsprogrammer.build_roam_rows_from_zones()` (Hytera) and `_build_roaming()`
     (AnyTone) both prefer `zone.roaming_channels` over deriving it themselves when set.

     Third piece, explicitly requested separately ("nur Kanäle anlegen, die entweder in der Zone
     oder in der Roamingzone gelandet sind", then "Global prüfen: nur entfernen, wenn in KEINER
     Zone Mitglied" over the simpler "just check this one geo-zone" alternative): a repeater a
     center-point zone's own truncation dropped doesn't necessarily lose its channel altogether -
     some OTHER, independent zone (country zone, hotspot zone, another geo-zone, ...) might still
     legitimately want one. `_build_geo_zones()` now returns the set of dropped repeater ids
     alongside its usual results; `Codeplug.generate_zones()` does the actual, whole-codeplug
     pruning itself, right before its own final `self.channels = channels` assignment - the one
     point every zone kind (not just geo-zones) has already been built into `zones` - removing a
     dropped repeater's channel(s) only if NO zone anywhere in the final codeplug still references
     it. Verified with a synthetic Codeplug/FakeModel/Repeater smoke test (not a checked-in test
     file - this project doesn't have a test suite): confirmed the hard-abort fires without
     sort_by_distance, closest-N truncation with call-channel budget subtracted correctly with it
     on, a roaming-only overflow narrows only `roaming_channels` while the full zone (all 6 test
     repeaters) stays intact, cpsprogrammer's own RoamList.csv output reflects the narrowed
     roaming_channels directly, and a dropped repeater's channel is removed from
     `codeplug.channels` when no other zone exists but correctly KEPT once a country zone (or any
     other zone) also happens to reference the same repeater.

313. **A plain, network-less "DMR" channel is now dropped when the same repeater site also
     produced a real networked one (BrandMeister, DMR+, ...).** Explicitly requested: "DMR und
     Brandmeister -> Brandmeister, DMR und DMR+ -> DMR+, etc." `_build_channels()` itself only
     ever generates EITHER networked channels (one per matched network) OR a single network-less
     one for a given `Repeater` object's own `mode` - never both from the SAME repeater (see its
     own docstring) - so this situation can only arise when the cross-source repeater merge
     (RepeaterBook/radioid.net/BrandMeister/RepeaterMap.de) leaves two DIFFERENT `Repeater`
     objects representing the same physical site un-unified: one source's own data knows this
     repeater's network membership, another's doesn't, and both survived as separate objects
     into the final filtered list. New `_prefer_networked_dmr_channels()`, called at the end of
     `_build_channels()` itself (so both the regular-repeater and hotspot-pool calls in
     `generate_zones()` get it), groups `channels` by `(repeater.callsign, rx_frequency,
     tx_frequency)` and drops the network-less one(s) from any group that also has at least one
     real network - never picks between two GENUINELY different real networks (e.g. BrandMeister
     and DMR+ both matched for the same site), which stay exactly as they were. Verified with a
     synthetic `_build_channels()` smoke test covering all three cases: networked+network-less ->
     only the networked channel survives; two different real networks -> both kept; a lone,
     genuinely network-less repeater with no duplicate -> still gets its normal plain channel.

314. **Hytera: a channel shared across two or more `roaming_zone=True` zones now gets a
     distinct copy per zone instead of one ambiguous shared object.** Explicitly requested:
     "wenn bei hytera ein kanal in mehreren zonen mitglied ist, für die eine Roamingzone gebaut
     werden soll, dann leg für den Kanal Kopien an und füge Kopien des Kanals in die Roaminglists
     und die Zone ein, damit ein Kanal eindeutig einer Roamingzone zugeordnet werden kann.
     Fehlermeldung, wenn das die gesamtzahl der Kanäle sprengt." Unlike AnyTone's own
     deduplicated-by-frequency RoamingChannel/RoamingZone.CSV table, Hytera's RoamList.csv
     references a roaming-flagged zone's own regular member channels DIRECTLY
     (cpsprogrammer.build_roam_rows_from_zones()) - one Channels.csv row/device channel can only
     ever carry a single "Roam List" value, so a `GeneratedChannel` object shared (by reference,
     the same multi-zone-membership pattern used throughout `generate_zones()`) across two
     roaming-flagged zones at once left it ambiguous which Roam List it actually belongs to on
     the real device. New `Codeplug.duplicate_multi_roaming_zone_channels(model)`, called by
     `Hytera.build_codeplug()` right before `cpsprogrammer.build_files()` renders RoamList.csv:
     for every channel that's a roaming member (via `is_roaming_channel()`, or the zone's own
     already-truncated `roaming_channels` override if set) of 2+ `roaming_zone=True` zones, the
     first such zone keeps the original object untouched (so any OTHER zone also referencing it -
     e.g. a plain country zone - is unaffected), and every additional zone gets a fresh
     `dataclasses.replace()` copy swapped into just that zone's own `channels`/`roaming_channels`
     list. Every copy starts out sharing the original's exact name; `_dedupe_channel_names()`
     (same call shape as `add_cluster_roaming_zones()`) assigns the disambiguating "-2"/"-3"/...
     suffix. Deliberately raises nothing itself for the "Fehlermeldung" half - the extra copies
     simply grow `codeplug.channels`, and `cpgen._check_device_limits()`'s own pre-existing "total
     channels > model.max_channels" check (already running right after `Hytera.build_codeplug()`
     returns) already refuses generation with a clear violation message, reused as-is rather than
     inventing a second, redundant capacity error. Verified with a synthetic
     `Codeplug`/`GeneratedZone`/`FakeModel` smoke test: two roaming zones sharing one channel ->
     exactly one extra copy, correctly renamed, first zone's own reference untouched; a third,
     non-roaming zone also referencing the same original channel keeps pointing at the
     untouched original; no shared channel at all -> no-op; a zone's own `roaming_channels`
     override list gets kept in sync with its `channels` list; and shrinking `max_channels` below
     the post-duplication total is correctly caught by the existing `_check_device_limits()`.

315. **A simplex repeater (rx_frequency == tx_frequency) is now excluded from Hytera DMR
     roaming entirely.** Discovered live, the hard way, immediately after #314 above: a real Hytera
     sync run consistently failed at the exact same channel across two independent full attempts -
     its "Scan List/Roam List" combo never offered the real Roam List item, and Roam List Phase 2
     then hard-crashed with "Kanal ... ist weder in CPS Available noch bereits in Members
     vorhanden". Direct inspection of the actual generated files (Channels.csv, RoamList.csv,
     `hytera_automation.load_channels_from_csv()` run against the real output directory) confirmed
     the generated data itself was completely correct - roam_list/ip_multi_site_connect targets
     were exactly right, the Roam List was at exactly 32/32 members, nothing overflowed - ruling
     out both a generation bug and the #314 duplication feature (which never even triggers here,
     this codeplug has only one roaming-flagged zone). The project owner then supplied the missing
     fact directly from CPS: "Bei simplex-Kanälen (TX=RX) kann die Funktion IP Multisite connect
     nicht aktiviert werden. Solche Kanäle bekommen dann Scan-list/Roam-List none, IP Multisite
     connect off (grau), auto start roam off (grau). Sie werden auch nicht in die Roaminglist
     aufgenommen. Stattdessen können ggf weiter entfernte Relais in die Roaminglist aufgenommen
     werden." - a real Hytera CPS/hardware constraint, not a cpgen bug: IP Multi-site Connect (the
     mechanism Hytera's roaming depends on entirely) simply cannot be enabled on a simplex
     channel, and CPS's own live Roam List editor then refuses to even list such a channel in its
     "Available" pool at all, which is exactly what broke hytera_automation.py's membership sync.
     New `codeplug._channel_supports_frequency_roaming(channel, model)` - `is_roaming_channel()`
     plus this one additional check, gated via `getattr(model, "max_channels_per_roaming_zone",
     None)` (the attribute name unique to HyteraModel, so AnyTone's own roaming - a different
     mechanism entirely, no "IP Multi-site Connect" concept at all - stays completely unaffected).
     Used in `_build_geo_zones()`'s own `roaming_eligible` computation (so a single-point zone's
     distance-based top-N truncation skips a simplex repeater and correctly lets the next-farther
     eligible one take its slot instead, exactly as the project owner described) and, for the
     untruncated case, directly inline in `cpsprogrammer.build_roam_rows_from_zones()`'s own
     `is_roaming_channel()` fallback filter. Either way the excluded channel stays a completely
     normal, non-roaming zone member - only its roaming eligibility is affected. Verified with a
     synthetic `_build_geo_zones()`/`cpsprogrammer.build_roam_rows_from_zones()` smoke test: a
     simplex repeater 2nd-closest to a roaming zone's center point is excluded from
     `roaming_channels` while a farther, non-simplex repeater fills the freed slot (truncated
     case) and from RoamList.csv's own member list (untruncated/fallback case) in both cases
     remaining a normal zone member; and a plain `_channel_supports_frequency_roaming()` unit
     check confirming an AnyTone-shaped model (`max_roaming_channels_per_zone` instead of
     `max_channels_per_roaming_zone`) is completely unaffected.

316. **Raised the Hytera Channel import/export round trip's own dialog-wait timeout from 20s
     to 90s.** After #315 above, the next live sync (a real, large codeplug - 160+ Digital Channels
     alone) got past the "Import successfully, please re-check the parameters related with
     channel!" dialog but then failed with the generic "Timeout beim Warten auf ein erwartetes
     Dialogfenster." - `_wait_for_window()`'s own 20-second default, already proven fine for
     Contact and for smaller Channel rosters, wasn't enough for CPS to finish
     validating/reconciling this many rows before showing its own next dialog (either the
     post-import success dialog itself or one of the dialogs in the immediately-following
     re-verification export - the generic error message doesn't say which). Explicitly requested:
     "hier länger warten". New `_CHANNEL_IMPORT_TIMEOUT = 90.0` module constant, passed explicitly
     to all three `export_channel_list()`/`import_channel_list()`/`export_channel_list()` calls
     inside `sync_channels_via_import()` (the only caller whose own duration scales with codeplug
     size) rather than raising `_wait_for_window()`'s module-wide default - Contact's own
     `sync_contacts_via_import()` keeps the original 20s unchanged, since it hasn't shown this
     symptom. No live-confirmed exact duration needed - generously sized rather than tuned to the
     one observed failure; raise further if a real run still times out at this value.

317. **Fixed the DOK/Distrikt map picker's right-click DMR-/GPS-Roaming checkboxes: they had
     NO effect at all, ever.** Reported live: "wenn ich hier DMR Roaming wähle, dann wird die
     Schraffur/Farbe nicht angepasst. hat der Haken überhaupt eine Wirkung? unten bei DOK-Zonen:
     DMR-Roamingzone aktivieren jedenfalls nicht" - neither the map's own live color/hatch repaint
     nor the underlying RoamingZonesEditor checklist ever reflected a checkbox toggle in the
     right-click popup, for either DMR or GPS. Root-caused by actually driving the real generated
     HTML end-to-end in a live `QWebEngineView` (`QT_QPA_PLATFORM=offscreen`, no display needed) -
     programmatically opening the popup and `.click()`-ing its checkbox - rather than guessing from
     a static read: `openRoamingContextMenu()`'s `onchange="toggleRoaming(" + JSON.stringify(key) +
     ...")"` embeds `JSON.stringify(key)`'s own DOUBLE-quoted output (e.g. `"B19"`) directly inside
     an `onchange="..."` attribute ALSO delimited by double quotes - the browser's own HTML parser
     treats the first embedded quote as the attribute's closing quote, silently truncating the
     handler down to just `toggleRoaming(` and turning the rest of the intended text into bogus
     extra attributes on the `<input>`. This bug predates this session entirely (not something #310/#311 introduced) and, since neither checkbox's onchange ever parsed correctly, has
     apparently never worked since this whole roaming-toggle-popup feature was first built - a live
     DevTools inspection would have shown the same mangled attribute at any point. Fixed with a new
     `attrKey(key)` JS helper (`JSON.stringify(key).replace(/"/g, '&quot;')`) used in place of the
     bare `JSON.stringify(key)` call for both the DMR and GPS onchange attributes - HTML-entity-
     escaping the embedded quotes lets the browser decode them back to real `"` characters before
     ever parsing the attribute text as JS, with no change to the attribute's own delimiter or
     quoting convention anywhere else. Shared by both DokMapPickerDialog and DistriktMapPickerDialog
     (`_dok_roaming_map_script()`), so one fix covers both. Verified via the same live
     `QWebEngineView` harness: after the fix, clicking the DMR checkbox correctly updates the
     `dmrRoaming` JS Set, repaints the polygon fill to the real DMR-Roaming red, and fires the
     `document.title` message Python's `_on_title_changed()` reads - confirmed the GPS checkbox
     stays properly `disabled` throughout (Hytera - see #311) and is unaffected by this fix.

318. **`_find_row_value_controls()` now dumps every other same-row control's class/text/rect
     into its own error when it comes up short.** Reported live: PD755's Accessories page failed
     "Nur 0 Wertefelder in derselben Zeile wie 'Report Interval Time [day]' gefunden, 4 erwartet" -
     the exact same row/label/field-count that already works confirmed-live on PD985 (#309) found
     ZERO matching controls here, even though the row visibly has 4 populated spinboxes on screen.
     Most likely cause: PD755's own Accessories page is laid out differently from PD985's (the
     live screenshot shows GPIO Pins/Multi-PTT Buttons sections that don't appear to exist on
     PD985's version of this page at all), so its four day/hour/minute/second value fields may use
     a different underlying Win32 control class, or sit outside the existing ±15px row-band/
     strictly-right-of-label position filter - but which, exactly, can't be determined without
     seeing the real live control list. Rather than guess a third time, `_find_row_value_controls()`
     now includes every OTHER child within the same vertical band (ignoring the existing class
     filter and the "strictly right of the label" X cutoff entirely) in its own error message -
     real class names, text, and rects - so the next live failure hands over the exact evidence
     needed to adjust the class filter/position logic correctly on the first try instead of another
     round of speculation.

319. **Root cause of #318's PD755 "Report Interval Time [day]" failure found and fixed:
     `_find_row_value_controls()`/`_find_value_control()` didn't prefer a VISIBLE label match over
     an invisible one.** The diagnostic dump #318 added came back live and was immediately
     conclusive: hundreds of controls from completely unrelated PD755-only sections (Ignition
     Sense, GPIO Pins x6, Multi-PTT Buttons, Time Zone, GPS Generator, Man Down, LIP, Call
     Recording, ...) all reported the exact same degenerate corner rect (258, 123, ...) - exactly
     the module docstring's own already-documented "every hidden/inactive sibling page's own
     controls stay parked at the exact same corner position (258, 123) until their own page
     becomes active" phenomenon, previously assumed harmless because "this module scopes every
     lookup to the ONE currently-named '#32770' content dialog specifically... those parked
     siblings are never even visible to it." That assumption was PD985-specific and wrong for
     PD755: its own much larger Accessories page reuses the exact label "Report Interval Time
     [day]" for a SECOND, unrelated field under a "Periodical Report"/"Smart Battery Report"
     telemetry section, visible right next to it in the dump - a currently-inactive/parked
     duplicate of that exact label sitting at the tiny Y≈123 corner sorts BEFORE any real, further-
     down-the-page active row under the previous plain ascending-Y sort, so `occurrence=1` (the
     default, used for this field) could silently anchor on the wrong, parked copy - whose own
     value controls are ALSO parked at that same corner, well outside the row-band/position check
     once the real label's coordinates are used, producing exactly the observed "Nur 0 Wertefelder
     ... gefunden."

     Fixed in both `_find_row_value_controls()` (the label search AND its own value-control
     candidate list) and `_find_value_control()` (the label search AND its own best-match search):
     each now computes the VISIBLE-only subset first and uses that if non-empty, falling back to
     the full (possibly-invisible) set only if NOTHING is visible - a strict refinement, not a
     behavior change, for any page where the label was already unique or already disambiguated via
     `min_x`/`max_x` (a visible-only page's own visible subset already equals its full set).
     `_find_row_value_controls()`'s own diagnostic dump (#318) is kept as a defensive fallback for
     any future, still-unknown mismatch, now also reporting each entry's own visibility flag.

     Verified with a `unittest.mock.patch`-based reconstruction of the exact live scenario from the
     diagnostic dump (a parked/invisible duplicate "Report Interval Time [day]" row at the
     degenerate corner alongside a real, visible one further down the page): both functions now
     correctly anchor on the visible row/field and ignore the parked duplicate entirely; a plain,
     single-occurrence case (PD985's own normal shape) is provably unaffected; and the "nothing at
     all is visible" edge case still falls back to the exact prior behavior rather than newly
     raising, since there is no live evidence such a case exists or should behave differently.

320. **Fixed `set_roam_list_fields()`'s Phase 2 membership sync failing on a Roam List
     already at CPS's own real hard member cap.** Reported live on a PD755: "Kanal
     'OK0BL-70BRANDMEI' konnte der Roam-Liste '-B06BAYREUTH' nicht hinzugefügt werden" on exactly
     the LAST of that Distrikt zone's real target members - independently confirmed the generated
     RoamList.csv itself has no more than `model.max_channels_per_roaming_zone` (32) real members
     for this zone, ruling out a generation bug; the live Members list already held that many rows
     before the failed add. Root cause: this function's own "add missing targets first, then
     remove stale ones" ordering (kept specifically because CPS refuses to remove a Roam List's
     last remaining row) breaks down precisely when the list is ALREADY at real capacity with
     genuine churn needed (at least one truly new target plus at least one now-unwanted stale
     member) - there is no room to add before something stale is removed. Refactored the removal
     loop into `remove_stale_members(*, keep_one: bool)`, called BOTH before the add loop
     (`keep_one=True` - removes stale members but stops rather than ever touching the last
     remaining row, leaving anything it couldn't safely remove for later) AND after (`keep_one=
     False`, byte-for-byte the function's original single removal pass, unconditional). This frees
     room for the pre-pass to run without reintroducing the exact "remove the last member" failure
     the original ordering existed to avoid in the first place (a fresh/mostly-different Roam List
     whose CURRENT members are entirely stale) - the final pass, now safe since the add loop will
     have grown the list past one member whenever there was anything real left to add, cleans up
     whatever the pre-pass had to leave behind. Not verified with a synthetic test (this function's
     own win32/pywinauto ListView interactions have no clean mocking seam, unlike the plain
     win32gui calls #319 already mocked) - the `keep_one=False` path is a byte-identical extraction
     of the function's own pre-existing, already-live-verified removal logic, so the only new
     behavior is the early, defensively-guarded pre-pass call; verification is via the next live
     sync run, per this module's established workflow throughout this whole file.

321. **Fixed CodeplugStatusBar showing "-" for Hytera's "Roaming-Zonen"/"Max. Roaming-Kanäle
     je Zone" columns.** Reported: "Roaming-Kanäle gibt's nicht bei Hytera, das ist ok. aber
     Roaming-Zonen = Roam Lists und max Roaming-Kanäle je Zone = max Kanäle je Roaming List sollte
     angezeigt werden." Root cause, found by reading rather than guessing: AnyToneModel names its
     own per-zone roaming-member cap `max_roaming_channels_per_zone`; HyteraModel names the
     identical concept `max_channels_per_roaming_zone` - swapped word order, a genuine attribute-
     name mismatch. `cpgen._build_view_snapshot()`'s stats dict only ever looked up the AnyTone
     name via `getattr(model, "max_roaming_channels_per_zone", None)`, silently returning None for
     every Hytera codeplug and blanking both columns (the second column's own "used" value,
     `largest_roaming_zone.channel_indexes`, would ALSO have been wrong for Hytera even with the
     name fixed - AnyTone's own deduplicated-by-frequency RoamingChannel/RoamingZone.CSV table,
     which `codeplug.roaming_zones` is shaped around, has no Hytera meaning at all - see hytera.py's
     own module docstring on why Hytera never reads it). Fixed both together:
     `max_roaming_channels_per_zone` now falls back to HyteraModel's own attribute name (same
     `or getattr(...)` pattern `codeplug._build_geo_zones()`'s own `max_roaming_per_zone` lookup
     already uses); a Hytera codeplug's own `roaming_zones`/`roaming_zone_channel_max` are now
     computed directly from `codeplug.zones` (count of `zone.roaming_zone=True` zones, and the
     largest one's real BrandMeister roaming-member count via `zone.roaming_channels` or
     `is_roaming_channel()` - the same rule `cpsprogrammer.build_roam_rows_from_zones()`'s own
     fallback branch and `_check_device_limits()`'s own Hytera-only per-zone check already use)
     instead of reading the AnyTone-shaped `codeplug.roaming_zones` list at all. Since Hytera has
     no known hard cap on how many Roam Lists CPS itself allows (only on members per list),
     `CodeplugStatusBar` now shows a plain count for "Roaming-Zonen" (same "no bar, but a real
     number, not a dash" treatment already used for Kontakte/TGs when `max_contacts` is None) for
     any manufacturer where `max_roaming_channels_per_zone` resolves but `max_roaming_zones`
     doesn't - which today only means Hytera; "Max. Roaming-Kanäle je Zone" needed no separate
     config_gui.py change at all, since it was already correctly gated on the now-fixed stats key.
     Verified with a synthetic `_build_view_snapshot()` smoke test: two Hytera roaming-flagged
     zones (2 and 1 real BrandMeister members respectively) correctly report `roaming_zones=2`,
     `max_roaming_zones=None`, `roaming_zone_channel_max=2` (naming the right zone), and
     `max_roaming_channels_per_zone=32`, entirely independent of `codeplug.roaming_zones` (left
     empty in the test to prove the Hytera path never reads it).

322. **`set_radio_identity()`'s Radio ID write now retries on rejection - UNVERIFIED,
     speculative fix, flag if it doesn't hold up live.** Reported live on a PD785 UHF, a model
     never programmed by this project before: CPS rejected "Please enter a Radio ID between 1 and
     16776415" for a write of "2632448" (well in range) - and the field's own visible text ALREADY
     showed the correct value at the moment the rejection dialog appeared. Best-effort hypothesis
     (not independently confirmed, unlike this project's usual live-confirmed fixes): "Radio ID
     [Digital]" is very likely an Edit paired with an `msctls_updown32` spinner buddy - the same
     pattern already confirmed live elsewhere on this app (e.g. the Accessories page's day/hour/
     minute/second rows, see `_find_row_value_controls()`'s own docstring) - and a plain WM_SETTEXT
     on the Edit half may not update that buddy's own internal numeric position/range, which real
     per-app initialization might only set up lazily on a field's first genuine interaction; a
     device "noch nie programmiert" (never programmed before) would hit exactly this lazy-init gap
     where an already-programmed device's own prior real edit had already primed it. Fixed by
     retrying the write up to `_MAX_COMMIT_ATTEMPTS` times (same constant/reasoning as every other
     "confirmed live, sometimes just needs a retry" Hytera field write in this module) before
     raising - a genuinely still-invalid value keeps failing every attempt and still raises with a
     clear error; a lazy-init-only hiccup should resolve itself once dismissing the first
     rejection has given CPS a chance to catch up. Not verified with a synthetic test (no clean
     mocking seam for this exact live dialog-rejection sequence) and NOT confirmed to actually fix
     the real failure - purely a reasonable, low-risk retry matching this module's own established
     pattern; report back if the same error persists across all `_MAX_COMMIT_ATTEMPTS` retries, so
     the real mechanism can be diagnosed from a fresh, more specific live symptom.

323. **Found the real timing of #322's PD785 Radio ID rejection, and fixed the cascading
     failure it caused - `_navigate_to_settings_page()` now dismisses a stray dialog before AND
     after its own tree click.** Live evidence from two simultaneous dialogs settled it: the
     "Please enter a Radio ID between 1 and 16776415" dialog was STILL open (never dismissed) at
     the exact moment a SEPARATE error appeared - "CPS-Seite 'Common > Setting' konnte nicht
     geöffnet werden: {'class_name': 'SysTreeView32', ... 'parent': <HwndElementInfo - 'CPS', #32770, ...>}". This is precisely the cascading-failure class `_dismiss_error_dialog_if_any()`'s
     own docstring already documents for a DIFFERENT dialog ("The alias exist!"): a still-open
     dialog owned by main_hwnd is ALSO class "#32770" and ALSO titled "CPS", so
     `Application(...).top_window()` picks IT UP as the app's own top window instead of the real
     main frame, and the very next `child_window(class_name="SysTreeView32")` lookup fails with a
     confusing, unrelated-looking ElementNotFoundError. This reveals #322's own retry loop was
     solving the wrong problem: `_set_edit_text()` (WM_SETTEXT + EM_SETMODIFY) never moves focus
     away from the field it just wrote, so Hytera CPS's real per-field validation - which typically
     only runs on FOCUS LOSS, not immediately on WM_SETTEXT - had no reason to fire yet during that
     retry loop at all. It fires instead on the VERY NEXT navigation
     (`_navigate_to_settings_page(..., setting_path, "Setting")`, called right after, which moves
     focus away from the Basic page as part of its own tree double-click) - explaining why the
     Radio ID dialog was still open precisely when the "Common > Setting" navigation failed.
     `_navigate_to_settings_page()` had no dismiss-check of its own at all before this. Fixed by
     calling `_dismiss_error_dialog_if_any(main_hwnd)` both immediately before `app.top_window()`
     (clears anything left over from an earlier step) and immediately after the tree double-click
     (clears a validation dialog THIS click's own focus-loss just triggered) - on every retry
     attempt, not just once. This does not by itself explain WHY CPS rejects "2632448" (a value
     well inside the stated range) for a device profile never programmed before - that remains
     unconfirmed, unlike this project's usual live-verified fixes - but it turns the confusing
     cascading crash into either a successful write (if dismissing is all that was needed to let
     CPS re-settle) or `set_radio_identity()`'s own EXISTING final Ist/Soll verification correctly
     catching a genuine silent-revert instead, either way a strict improvement over an unrelated-
     looking crash. Kept #322's retry loop alongside this as harmless defense in depth. Not
     verified with a synthetic test (no clean mocking seam for this live dialog-timing sequence);
     report back with the exact next symptom if Radio ID still doesn't end up set correctly.

324. **The PD785G Radio ID retry must include CPS's focus-loss validation, and settings
     navigation must never swallow that validation result.** A DK0BT run ended with `Radio ID
     Ist='', Soll='2632448'`, although live inspection immediately afterward showed the real
     `Digital Common > Basic > Radio ID [Digital]` field contained `2632448` and a full identity
     sync completed successfully. The control is a plain Edit, not the spinner buddy guessed in #322. The prior retry wrote the same text repeatedly without leaving the field, so none of
     those attempts caused CPS to validate it. The next tree-page click did; #323 then dismissed
     the resulting dialog without returning its message to the writer.

     `set_radio_identity()` now treats write plus navigation to `Common > Setting` as one attempt.
     A focus-loss rejection is dismissed, surfaced, and retried from a freshly reopened Basic
     page. `_navigate_to_settings_page()` binds to the known main frame instead of pywinauto's
     modal-sensitive `top_window()` heuristic, and raises any validation text it dismisses. Final
     Radio ID verification tolerates a short asynchronous empty-read interval after navigation.
     A synthetic test forces the first focus-loss validation to fail and confirms the second
     attempt and final values; repository compile and Pyright checks pass. The finished path was
     also verified live against the open PD785G as `2632448 / DK0BT-Shack`.

325. **Settings validation failures and transient page-loading failures require distinct
     error types.** After #324, a PD785G run opened the visible Accessories page but failed with
     `No open "Accessories" record editor found`. Live inspection confirmed that the page's real
     dialog title was exactly `Accessories` and its GPS controls were present. The failure was a
     normal timing race: `_find_content_dialog(..., timeout=0.2)` ran before CPS finished swapping
     the page. Before #324, `_navigate_to_settings_page()` retried that
     `HyteraAutomationError`; #324's broad `except HyteraAutomationError: raise` accidentally
     made it fatal while ensuring a Radio-ID validation rejection was not swallowed.

     Use `_SettingsValidationError` only for a CPS dialog found and dismissed during settings
     navigation. That subtype propagates immediately to the field writer; ordinary navigation
     and content-dialog errors retain the established retry loop. A synthetic regression forces
     the first Accessories lookup to fail and the second to succeed, while separately confirming
     that validation still propagates. The completed Accessories writer was then verified live
     on the PD785G after a Network-page commit: all fourteen GPS/RRS fields and the four-part
     `0 day / 0 hour / 5 minute / 0 second` interval read back exactly.

326. **Hytera CPS actions take radio identity from the completed-run snapshot.** The raw
     configuration may intentionally omit `dmr_id`: generation then gets all registered IDs from
     radioid.net. Previously the shared policy left `codeplug.dmr_id` empty in that normal case;
     only AnyTone's backend selected the smallest ID later, while the Hytera viewer received an
     empty value and made CPS reject the write. The shared policy now materializes the smallest
     registered ID before any backend runs. Snapshot schema 3 stores that final Radio ID and
     alias, and the Hytera action consumes those captured values, keeping the device write tied
     to the same artifact as its CSV files. Older snapshots remain readable and fall back to an
     explicitly configured identity.

327. **Hytera scan lists became opt-in per zone, truncated like DMR-roaming, instead of
     automatic and fit-gated.** Hytera's own `ScanList.csv` (via `cpsprogrammer.scan_zones()`)
     had been picking up the SAME automatic, all-or-nothing scan-list determination AnyTone's
     `ScanList.CSV` always used (`codeplug._determine_geo_zone_scan_lists()`/`_fits_scan_list()` -
     every geo-/OV-/Distrikt-zone that fit `max_scan_list_channels` became a scan list, one that
     didn't simply got none), with no documented decision behind it applying to Hytera at all -
     `TODO.md`'s own "Document how geo-zones are selected automatically as scan lists" item had
     sat unchecked. Explicitly requested instead: "Im Hytera-CPS die Scanlisten behandeln wir wie
     Roam-Lists" - a per-zone opt-in selection (`scan_zone_names`/`scan_dok_zones`/
     `scan_distrikt_zones`, mirroring the existing `roaming_zone_names` trio), analog/FM-only
     membership ("In die Scanlisten kommen nur analoge Kanäle"), and an oversized selection
     truncated to fit `max_scan_list_channels` rather than the whole zone silently not becoming
     one ("wie bei DMR-Roamingzonen" truncation). New `GeneratedZone.scan_channels` holds that
     truncated override, same shape as the existing `roaming_channels` override for an oversized
     single-point roaming geo-zone. Applied only for `manufacturer == "Hytera"` at the time
     (generalized to AnyTone too in #328) - `config_gui.py`'s `RoamingZonesEditor` gained three
     matching "... Scanlist aktivieren" checklists, gated to Hytera by
     `set_hytera_scan_zones_supported()` (renamed in #328). Verified with synthetic scratch
     scripts (no pytest suite exists) covering geo-zone and OV/Distrikt truncation, the
     manufacturer gate, and that a stale selection can't leak into AnyTone/OpenGD77 output after a
     codeplug's manufacturer is switched away from Hytera.

328. **Generalized #327's opt-in scan-list mechanism to AnyTone; removed the now-dead
     automatic path; duplicate a channel instead of picking one scan list over another.**
     Explicitly requested: "anytone-scanlists analog zum hytera bauen. aktivierung einer zone geo,
     dok, distrikt. overflow handling. kanäle duplizieren bei überlappung." AnyTone's own
     `_determine_geo_zone_scan_lists()`/`_fits_scan_list()` (the automatic mechanism #327 already
     replaced for Hytera) became unreachable for every real manufacturer the moment AnyTone
     adopted the same opt-in selection - OpenGD77 never had a scan-list concept at all - so both
     functions were deleted outright rather than left wired-but-dead, and the `automatic_scan_lists`
     parameter threaded through `_build_geo_zones()`/`_zones_from_groups()`/
     `_build_dok_voronoi_zones()`/`_build_dok_distrikt_zones()` for it went with them.

     AnyTone's `Channel.CSV`, unlike Hytera's own CPSProgrammer-format `ScanList.csv` (which lists
     a scan list's members by name per row, with no per-channel field to conflict over), has a
     single "Scan List" value per channel row - `anytone._resolve_channel_scan_lists()` used to
     resolve a channel landing in several scan lists at once by picking whichever had the fewest
     members, silently dropping that channel's membership in every other one. Replaced with
     duplication instead - the same fix already shipped for Hytera's own `RoamList.csv`
     (`Codeplug.duplicate_multi_roaming_zone_channels()`, commit 8392cb5): every scan list beyond
     a channel's first gets its own physical channel copy
     (`Codeplug.duplicate_multi_scan_list_channels()`, called from `anytone.Anytone.build_codeplug()`
     right before `build_channels()` renders `Channel.CSV` - a copy created any later would never
     get its own row). Both duplication methods now share one private helper,
     `Codeplug._duplicate_shared_zone_channels()`, extracted from the original roaming-only
     implementation rather than copy-pasting the algorithm a second time (`AGENTS.md`'s own "never
     duplicate the same algorithm" rule). Gated on `model.scan_lists_supported` so the AT-D890UV
     (scan-list generation disabled outright - see `build_scan_list_rows()`'s own docstring) never
     wastes `max_channels` headroom on copies that would never be rendered anyway. Also fixed:
     `GeneratedZone.scan_channels`' own truncation had been computed from `zone_channels` alone,
     silently dropping a geo-zone's own two always-added CALL/APRS calling channels from an
     explicitly-selected scan list - they're now included as truncation candidates, same as the
     old automatic FM-filter-over-`zone.channels` path always included them. Verified with
     synthetic scratch scripts covering AnyTone truncation, the "no selection -> no scan list"
     behavior (replacing the old automatic one), channel duplication across two overlapping
     selected scan zones (confirmed zero shared channel objects and distinct `ScanList.CSV` member
     names after `duplicate_multi_scan_list_channels()` runs), and that OpenGD77 output is
     unaffected.

329. **Hytera Scan List Phase 1 (aliases) reuses Roam List's own alias-reconciliation
     mechanism, generalized rather than duplicated.** `hytera_automation.py`'s Roam List
     programming was already split into two passes around the Channel XLS import
     (`sync_roam_list_aliases()` Phase 1, `sync_roam_lists()` Phase 2) because of a real,
     live-confirmed mutual dependency: a Roam List Alias must exist before a Digital Channel's own
     "Scan List/Roam List" combo can reference it, but membership needs the channels to already
     exist. Scan List sync itself had never been implemented at all (`clear_and_fill_from_csv()`'s
     own docstring said so outright). Explicitly requested, confirmed live by the project owner:
     every channel (digital AND analog) always has both Scan List and Roam List selectable in CPS,
     and that picker gets long - and less reliable for this module's own click-by-text
     automation - if stale Scan Lists from an earlier run are still present once Channel clicking
     begins. Tree path/field names confirmed live the same naming shape as Roam: `"Scan"` ->
     `"Scan List"` -> `"Scan List Alias"`.

     Rather than copy `_reconcile_roam_aliases()` and its own support functions (`_roam_tree_node`,
     `roam_list_names`, `navigate_to_roam_list`, `_add_roam_list`, `_set_roam_list_alias`,
     `_find_roam_list_index_by_alias`, `_roam_list_field_aliases[_one]` - ~250 lines of hard-won,
     live-debugged reliability logic: duplicate-alias collapsing, stale-tree-caption workarounds,
     deferred-validation re-reads, the "CPS always keeps >= 1 record" placeholder-rename rule) a
     second time for Scan List (`AGENTS.md`'s own "never duplicate the same algorithm" rule), every
     one of those functions gained a `category`/`content_title`/`alias_label` parameter set -
     verified none are called from outside `hytera_automation.py` first, so this was a safe
     in-module generalization - the same "generic function parametrized by category" shape this
     file already used for Digital/Analog Channel (`_channel_category_tree_node(...,
     category, parent)`). The original Roam-specific names/signatures became thin wrappers over the
     new generic versions (`category="Roam"`, `content_title="Roam List"`,
     `alias_label="Roam List Alias"`), so every existing Roam List Phase 2 call site keeps working
     completely unmodified. `sync_scan_list_aliases()` is the new Scan-specific wrapper
     (`category="Scan"`, `SCAN_LIST_EMPTY_PLACEHOLDER_NAME = "KEIN SCAN"`, mirroring
     `ROAM_LIST_EMPTY_PLACEHOLDER_NAME`), called from `clear_and_fill_from_csv()` directly after
     `sync_roam_list_aliases()`, still before the Channel XLS import. `load_scan_lists_from_csv()`
     reuses the already-generic `_load_named_channel_list_csv()` reader against `ScanList.csv`
     (written unconditionally by `cpsprogrammer.build_files()`, unlike the conditional
     `RoamList.csv`, so a missing file raises rather than being treated as "nothing to program",
     matching `load_zones_from_csv()`'s own contract instead).

     **Deliberately scoped to Phase 1 (aliases) only** - Scan List has no Phase 2/membership sync:
     nothing writes a channel's own Scan List combo value or a Scan List's own Available/Members
     yet, since exactly how Scan List membership is represented in CPS hasn't been confirmed live
     (unlike Roam List, which was explicitly walked through with the project owner). Verified
     offline with a synthetic `ScanList.csv` fixture (`load_scan_lists_from_csv()`'s member-name
     translation, missing-file-raises, and empty-file-is-valid cases) and full-repo compile/Pyright
     checks; the live CPS path itself (tree navigation, Alias field writes) was NOT exercised
     against a real device in this change - AGENTS.md requires asking before any such live
     interaction test, every time.

330. **Scan List's content dialog is titled "Scan", not "Scan List"; Scan List Phase 2
     (membership) added, replacing unrelated Scan Lists outright.** The first live run of #329's
     own Phase 1 crashed immediately: `_navigate_to_list_record()` searched for a "#32770" dialog
     titled "Scan List" (guessed by naming analogy with Roam List, where tree category "Roam" and
     content dialog "Roam List" genuinely differ) and never found one. A read-only win32gui
     inspection of the operator's own already-open "Scan Simplex" record (`EnumChildWindows`/
     `GetWindowText` only - no clicks, no writes, same safe pattern this module already uses
     everywhere) confirmed the real dialog title is plain `"Scan"` - Scan behaves like Zone (tree
     category and content dialog share one name), not like Roam. The `"Scan List Alias"` field
     label guess was correct; only `content_title` needed fixing, in `sync_scan_list_aliases()`'s
     own `_reconcile_list_aliases(...)` call.

     The same inspection also surfaced a real safety question before it could cause any damage:
     CPS's own `"Scan"` category held 15+ manually-built scan lists (`Scan Simplex`, `Scan Bayern`,
     `Scan Hamburg`, ...) entirely unrelated to cpgen - unlike Roam List, where every existing Roam
     List is assumed cpgen-managed. `_reconcile_list_aliases()`'s existing "delete anything not in
     the current target list" behavior would have started deleting these the moment the title bug
     was fixed. Asked the operator directly rather than assuming a safety net was wanted: explicit
     answer was **"schmeiss die fremden scanlists einfach weg"** - every run should fully replace
     CPS's own Scan List roster with exactly this codeplug's own selection, no exceptions. No
     `$`-prefix or other ownership-marker filtering was added; the destructive default from #329
     stands, now documented as deliberate rather than an oversight.

     Scan List Phase 2 (`sync_scan_lists()`, `set_scan_list_fields()`) was then explicitly
     requested too: "den phase 2 membership run auf die scanlist brauchen wir auch. machs direkt
     nach dem phase 2 durchgang auf die roam list." The same read-only inspection had already
     confirmed the Scan record editor carries the exact same 2-`SysListView32` Available/Members
     pair plus `"&Add >>"`/`"<< &Remove"` buttons as Roam List's own form - enough live confirmation
     to implement it confidently. `set_roam_list_fields()`'s own ~130-line Available/Members
     reconciliation body was generalized into `_reconcile_list_membership()` (category/
     content_title/alias_label-parametrized, same shape as #329's own alias-reconciliation
     generalization) rather than duplicated a second time; `set_roam_list_fields()`/
     `set_scan_list_fields()` are now thin wrappers, and `sync_scan_lists()` is a direct structural
     mirror of `sync_roam_lists()`, called from `clear_and_fill_from_csv()` right after it.

     Scope still deliberately stops at the Scan List record's own Available/Members - neither phase
     writes a channel's own Scan List combo value or the Analog Channel's own separate "Scan List"
     field, mirroring the exact scope Roam List Phase 2 has for Roam List's own record. Whether a
     channel also needs its own per-channel reference for the real device to actually scan using
     these lists remains unconfirmed and is tracked as open in TODO.md.

331. **Hytera roaming-zone/scan-list capacity lowered 32 -> 31 for CPS's own permanent
     "Selected" sentinel row; OV/Distrikt scan-list zones now get the `$` marker geo-zones already
     had.** The very first live run of Scan List Phase 2 (#330) hit `HyteraModel.
     max_channels_per_roaming_zone = 32` head-on: `set_roam_list_fields()`'s live Add loop failed
     on the LAST of 32 generated members ("Kanal 'OK0BL-70BRANDMEI' konnte der Roam-Liste
     '-B06BAYREUTH' nicht hinzugefügt werden"). The operator's own diagnosis, confirmed against the
     live Members list: entry 1 is always CPS's own "Selected" sentinel (already documented in
     `_canonical_roam_member_name()` as non-removable, never a real channel) - the real usable
     capacity for actual channels is 31, not 32. `max_channels_per_roaming_zone` lowered to 31.
     `max_scan_list_channels` lowered the same way, by inference rather than an independent crash:
     the Scan record editor's own Members list was directly observed (via the read-only inspection
     in #330) carrying that identical "Selected" sentinel in the identical 2-`SysListView32` form
     shape - flagged in its own docstring as not yet independently confirmed, in case 31 also turns
     out wrong there.

     Also explicitly requested in the same exchange: "im Moment für roam lists und scan lists der
     gleiche Prefix -. unterschiedliche Prefixe verwenden." `_zones_from_groups()` (OV/Distrikt
     zones) had never applied `SCAN_LIST_NAME_MARKER` ("$") the way `_build_geo_zones()` already
     does for a scan-flagged geo-zone - an OV/Distrikt zone that was both `roaming_zone=True` and
     `scan_list=True` produced the exact same plain `-<name>` for its Roam List and Scan List
     entries (both ultimately just `zone.name`), unlike a geo-zone's own already-distinguishable
     `+<name>` (roaming-only) vs. \$`+<name>` (also scan-flagged). Fixed by prefixing
     `SCAN_LIST_NAME_MARKER` onto `base_name` in `_zones_from_groups()` whenever `key_scans`,
     mirroring the geo-zone convention exactly (\$`-<name>` now, same marker-before-kind-prefix
     order) - verified with a synthetic OV zone flagged both scan and roaming, producing
     \$`-A01TESTVERBAND` instead of the previous bare `-A01TESTVERBAND`. Deliberately scoped to
     closing this one gap, not a broader redesign that would decouple a dual-flagged zone's own
     Roam List name from its Scan List name entirely (they still share one `zone.name`, same as a
     dual-flagged geo-zone already did) - not what was asked.

332. **An oversized OV/Distrikt roaming zone is truncated instead of hard-refused, same as an
     oversized scan-list selection already is.** #331's own 32 -> 31 capacity fix immediately
     surfaced the next real problem: a live PD785 UHF run hard-refused to generate at all -
     "allows at most 31 channels per roaming zone, but zone '$-B06BAYREUTH' has 32 BrandMeister DMR
     members" - because `_zones_from_groups()` (OV/Distrikt zones) had no truncation mechanism for
     oversized roaming membership at all, unlike `_build_geo_zones()`'s own single-point geo-zone
     case (`roaming_channels_override`, gated behind `GeoZoneSpec.sort_by_distance`). Explicitly
     asked to confirm this wasn't a hardcoded limit and should check the device's own real value
     ("sollte das limit vom Gerät prüfen") - confirmed it already did
     (`getattr(model, "max_channels_per_roaming_zone", ...)`, not a literal number) - the actual
     gap was that nothing truncated this zone kind's own oversized roaming selection at all.

     Added `_roaming_channels_for()` in `_zones_from_groups()`, a direct structural sibling of the
     `_scan_channels_for()` helper already there: filters to `_channel_supports_frequency_roaming()`-
     eligible channels, and if still over `max_roaming_channels_per_zone`/
     `max_channels_per_roaming_zone`, truncates via the same `_project_distance_along_spread_axis()`
     ordering `_scan_channels_for()` already uses for the no-route case. Unlike the geo-zone case,
     this truncation is **unconditional** - no `sort_by_distance`-equivalent opt-in exists for a
     DOK/Distrikt zone, and doesn't need one: `roaming_dok_zones`/`roaming_distrikt_zones` is
     already itself an explicit per-zone selection, the same reasoning `scan_dok_zones`/
     `scan_distrikt_zones` truncation (#327) already established. Verified with a synthetic
     32-BrandMeister-repeater Distrikt: `zone.roaming_channels` truncates to exactly 31.

     Also fixed a related bug this exposed: `cpgen._check_device_limits()`'s own
     `max_channels_per_roaming_zone` hard check re-derived roaming membership from
     `zone.channels` directly instead of preferring `zone.roaming_channels` when set - the
     existing preview-stats helper (`_hytera_roaming_member_count()`, same function) already got
     this right, but the actual hard check didn't, so even a correctly-truncated zone would still
     have failed this check afterward. Now prefers `zone.roaming_channels`, matching
     `_build_roaming()`'s and `_hytera_roaming_member_count()`'s own existing preference.

333. **Roam List and Scan List need genuinely different rendered names, not just the `$`
     marker on one of them.** #331's own OV/Distrikt `$` `SCAN_LIST_NAME_MARKER` fix was incomplete:
     a zone flagged BOTH `roaming_zone` and `scan_list` still rendered the IDENTICAL name for its
     RoamList.csv and ScanList.csv entries, since both fall back to the one shared `zone.name`,
     which only ever gains the scan marker. Called out directly: "jetzt haben sowohl scanlisten
     als auch roam lists ein \$-Prefix. Der Plan war dass die unterschiedliche Prefixe bekommen,
     damit man sie unterscheiden kann."

     Fixed with a new, independent field, `GeneratedZone.roaming_list_name` (mirroring
     `scan_list_name`'s own "override, falls back to `name` when None" shape), prefixed with a new
     `ROAMING_LIST_NAME_MARKER` ("~", already in `DEFAULT_NAME_CHARS`, unused until now) instead of
     `$` - set unconditionally whenever `roaming_zone` is True (in both `_build_geo_zones()` and
     `_zones_from_groups()`, from the zone's own marker-less base label, never from the
     possibly-`$`-prefixed `name`/`base_name`), and consumed by `_build_roaming()` (AnyTone's
     shared core, so `GeneratedRoamingZone.name` benefits too) and
     `cpsprogrammer.build_roam_rows_from_zones()` (Hytera's own RoamList.csv) in place of
     `zone.name`. `zone.name` itself (Zone.CSV/DMRZone.CSV, the regular zone list) is untouched -
     still gets `$` when scan-flagged, preserving the original explicitly-requested visual cue.
     Verified with a synthetic Distrikt zone flagged both roaming and scan: `zone.name`
     (`"$-DISTRIKT-BAYERN"`), the real ScanList.csv row (`"$-DISTRIKT-BAYERN"`), and the real
     RoamList.csv row (`"~-DISTRIKT-BAYERN"`) now differ exactly where they need to; a geo-zone
     case confirmed the same split for AnyTone's `codeplug.roaming_zones`.

     Also clarified, in the same exchange, the actual END GOAL this naming distinction serves:
     "Ziel ist, dass Digitale Kanäle im Kanaleditor die Roam List und Analoge Kanäle die Scan List
     bekommen." Digital Channels already get their own Roam List reference
     (`correct_digital_channel_service_fields()`/`HyteraChannelValues.roam_list`, loaded from
     RoamList.csv - now correctly distinguishable from a same-zone Scan List name). Analog Channels
     getting their own Scan List reference is NOT implemented at all yet - tracked as open in
     TODO.md (needs a `_load_scan_list_membership()` mirroring `_load_roam_list_membership()`, a
     new `HyteraAnalogChannelValues.scan_list` field, and a new Analog Channel service-field
     correction pass, since none exists today the way `correct_digital_channel_service_fields()`
     does for Digital).

334. **Implemented Analog Channel's own Scan List reference - the goal #333 was fixing the
     naming for.** Confirmed live via a real screenshot of an open Analog Channel record: the
     standalone "Scan List" ComboBox exists exactly where expected, already showing a
     `$`-prefixed Scan List name. `HyteraAnalogChannelValues` gained a `scan_list: str | None`
     field (mirroring `HyteraChannelValues.roam_list`'s own "None = leave unset, must already
     exist" shape); `ANALOG_CHANNEL_LABELS` gained `"scan_list": "Scan List"`;
     `set_analog_channel_fields()`/`read_analog_channel_fields()`/`analog_channel_matches()`
     updated to write/read/compare it (write via `_set_combo_by_text()`, read via
     `_get_combo_or_control_text()` - deliberately the defensive variant, since it wasn't
     independently confirmed live whether this specific combo is the "WM_GETTEXT doesn't reflect
     selection" variant Digital's own Roam List combo is).

     `_load_roam_list_membership()`'s own reader was generalized into `_load_membership_csv()`
     (category/`list_column`-parametrized, per `AGENTS.md`'s "never duplicate the same algorithm"
     rule) rather than copy-pasted a second time for `_load_scan_list_membership()`
     (`ScanList.csv`). `load_channels_from_csv()` now resolves both memberships, wiring Digital
     Channels to Roam List and Analog Channels to Scan List, never the other way around - the
     explicitly stated goal: "Ziel ist, dass Digitale Kanäle im Kanaleditor die Roam List und
     Analoge Kanäle die Scan List bekommen."

     New `correct_analog_channel_service_fields()` is a deliberately narrow, single-field
     structural mirror of `correct_digital_channel_service_fields()` (same skip-if-correct/
     verify-after-navigate-away/retry-up-to-`_MAX_COMMIT_ATTEMPTS` mechanics), not a full 9-field
     port - Analog's own frequencies/Power/Rx Only are already covered by the Channel XLS import
     (same as Digital's), and Scan List is the only field that needed a click-based correction
     pass at all (previously Analog got none - "Analog remains XLS-only" - since Rx Only alone
     never justified one). Called from `clear_and_fill_from_csv()` right alongside the existing
     Digital correction pass, since the Scan List combo only needs its own Alias to already exist
     (Scan List Phase 1, already run before Channel import) - not membership - so it doesn't need
     to wait for Scan List Phase 2. No confirmed-live ordering dependency assumed for the write
     itself, unlike Digital's own Roam List/IP Multi-site Connect/Auto Start Roam sequencing;
     flagged as such in case one turns out to exist. Verified offline (compile/Pyright, a
     synthetic RoamList.csv/ScanList.csv fixture through the now-shared `_load_membership_csv()`);
     the live write itself has not been exercised against a real device yet.

335. **Radio Horizon: full H3 hex-grid coverage display for one clicked repeater, computing
     missing cells via a scoped Rust prewarm rather than a live Python fallback.** Explicitly
     requested: once a zone's repeaters have been calculated ("Relais der Zone ermitteln") and a
     repeater is then clicked, zoom to the minimal extent containing the repeater and the zone,
     draw every H3 cell nominally inside the zone (not just ones some earlier run happened to
     compute), color each by the same FM quality scale used elsewhere, and thickly outline a
     reachable one - "es müssen ggf. mehr als für die Codeplugerzeugung berechnet werden", since
     `select_repeaters_for_zone()` stops evaluating a candidate's own cells the moment ONE reaches
     the configured quality (see its own docstring) - the full per-cell picture for one specific
     repeater has never existed anywhere, cached or not.

     `radiohorizon_zones.support_cells_for_polygons()` (already existed, unused until now) supplies
     the full zone grid. Missing per-cell path loss is filled via a new
     `prewarm_repeater_cells_via_rust()` - a single, direct Rust job scoped to just the clicked
     repeater and its own missing cells (no `_plan_candidate_cells()` coarse/fine planning, unlike
     `_prewarm_via_rust()`'s own zone-evaluation prewarm) - explicitly chosen over a live Python
     `radiohorizon.calculate()` fallback per cell, consistent with DECISIONS.md #230's own "Python
     never computes path loss for bulk evaluation, Rust-only" rule (confirmed with the project
     owner rather than assumed, given #230's own explicit history). A new
     `reciprocal_quality_percent()` exposes the exact same "min(quality_ab, quality_ba)" reachability
     rule `_evaluate_candidate_inner()` uses internally, as a public per-cell scalar. Both new
     functions avoid reaching into `radiohorizon_zones`'s own private helpers
     (`_rust_prewarm_job()`/`_direction_quality_percent_batch()`) from `config_gui.py`, keeping the
     existing public/private module boundary intact.

     New `RadioHorizonHexGridWorker` (a `_LowPriorityThread`, sibling to `RadioHorizonZoneWorker`)
     runs this off the UI thread; a superseded run (repeater/zone changed again while it was still
     computing) is left to finish and its result discarded if stale
     (`_hex_grid_completed()`'s own check) rather than hard-killed - see DECISIONS.md #1 on why a
     `QThread.terminate()` here has caused a real segfault before. New JS
     (`setHexGrid()`/`clearHexGrid()`/`fitRepeaterAndZone()`) added to `_radiohorizon_map_html()`,
     following the same inline-JS-per-page pattern the rest of that map already uses (no shared
     Python-level "compute Leaflet bounds" helper exists anywhere in this file - every map page
     hand-rolls its own `fitBounds()` calls). Verified offline only (the new pure functions'
     arithmetic, headless worker construction, the map HTML containing the new JS) - not yet
     exercised against a real zone/DEM cache/Qt event loop.

336. **Build Linux once on Ubuntu 22.04 and wrap the shared payload in target-specific
     DEB/RPM packages, without Docker.** A binary built on `ubuntu-latest` can require
     newer glibc symbols than older supported desktops provide. The oldest supported
     Ubuntu baseline is therefore explicit. The user requested distribution packages
     without Docker; this workflow does not claim native tests on every target.
     `build_all.sh` covers Debian 12/13, Ubuntu 22.04/24.04/26.04, openSUSE Leap 16.0 and
     Tumbleweed. `package_common.sh` owns staging; `runtime_dependencies.sh` owns the
     package-family names and target-dependent ALSA/GLib t64 transition. RPM preserves
     frozen files instead of stripping them again. All package metadata is checked;
     the Ubuntu 22.04 DEB is installed and the GUI must survive 30 seconds under Xvfb
     without loader errors or Python tracebacks. This is a startup check, not full GUI
     coverage. Other distributions still need native installation testing.
     Scope is public security maintenance including Debian LTS as of 2026-09-12;
     subscription-only/ELTS and experimental releases are excluded (see the lifecycle
     sources in packaging/linux/README.md). Distribution names avoid release asset
     collisions. This retains #109's direct-to-release upload policy.

337. **Copernicus DEM downloads use one cross-language filesystem lock per tile.** The GUI,
     CLI, and Rust prewarmer can run concurrently against the same permanent DEM cache. An
     in-process future only coordinates callers sharing one Python `CopernicusDem` instance, so
     separate instances could still download into the same `.part` path. Python and Rust now
     exclusive-create the identical `<tile>.tif.lock`, hold it through the network request and
     atomic rename, then recheck both `.tif` and `.missing` after waiting. Lock scope stays per
     tile so unrelated terrain downloads remain parallel. Download locks use a minimum five-minute
     stale threshold, extended to twice the configured request timeout, because the 60-second
     stale policy used for tiny attenuation-cache merges would steal a valid large download.

338. **Codeplug PDF documentation is built from the completed-run snapshot.** Rebuilding
     from the current configuration would let cache, API, or config changes make the handbook
     disagree with the CSV files beside it. Snapshot schema 4 therefore stores detailed channels
     and the final zone, scan-list, and manufacturer-specific roaming memberships. The shared
     Actions tab gives every successful codeplug an offline PDF button; Hytera's Windows-only CPS
     controls remain an optional part of that same tab. Landscape pages fit paired labeled and
     unlabeled maps beside wide frequency/tone/network tables, and channels without coordinates
     are listed separately because they cannot appear on any map.

339. **AnyTone roaming names retain four receive-frequency decimals.** Three decimals made
     a valid 12.5-kHz channel visibly disagree with its own CSV frequency, such as 439.21250
     becoming `R439,212...`. Four decimals preserve the supported 2m/70cm raster. The established
     frequency/offset/color-code form remains; only its cosmetic leading `R` is omitted when a
     two-digit color code needs that character to stay inside CPS's 15-character limit.

340. **qdmr APRS export reads the final native tables and emits generic positioning plus
     supported extensions.** The manufacturer builder already resolves digital APRS destinations,
     analog fallback, RX-only suppression and model-specific APRS columns. Reusing those rows
     keeps qdmr aligned without rebuilding policy. Generic FM/DMR positioning objects carry the
     automatic interval and channel references. AnyTone's documented APRS extension carries
     transmit/pre-wave delays and report flags; its channel extension carries APRS PTT mode when
     enabled. Secondary-table APRS symbols fall back to qdmr's `None`, because qdmr exposes no
     distinct secondary-table icon enum. GPS roaming and unrelated OptionalSetting/key fields
     remain omitted until cpgen owns verified configuration values for them.

341. **PDF maps use the GUI's OpenStreetMap tiles and a shared disk cache.** The previous
     coordinate grid showed relay positions but lacked the cities and roads that make the GUI map
     useful. PDF rendering now computes a Web Mercator viewport, downloads the same OSM raster
     tiles with an identifying user agent, prints the required attribution and the shared
     mode/network legend, and stores tiles under cpgen's cache directory for reuse. A failed tile
     request leaves the neutral background while relay markers and labels still render, so
     temporary network failure does not lose the PDF.

342. **Shared map fallback colors are hexadecimal.** Leaflet accepted the old CSS
     `hsl(...)` fallback, but ReportLab's `HexColor` parsed it as a hexadecimal integer and
     aborted PDF generation once a real large codeplug exceeded the twelve fixed network colors.
     `map_style.mode_network_colors()` now converts the same deterministic HSL selection to hex
     once, keeping UI and PDF colors identical without renderer-specific duplicate conversion.

343. **Editor-triggered PDFs require an exact saved-generation match.** A generated PDF is
     presented as documentation of the current codeplug, so the editor tab context action must
     not silently use an older run. Each generation snapshot records the SHA-256 digest of its
     source configuration file. The action rejects unsaved editor state, missing legacy digests,
     and digest mismatches, and asks for save plus regeneration. Both the editor action and the
     generated-codeplug viewer use the same background PDF worker entry point.

344. **PDF repeater labels use bounded greedy placement.** Fixed right-or-left labels made
     dense cities unreadable. Labels are now placed longest-first through positions spanning the
     map height, while treating prior labels and the legend as occupied rectangles. When no free
     position exists, the candidate with the smallest overlap is used, so generation stays
     bounded. Colored boxes and leader lines keep displaced labels readable over map tiles.

345. **PDF detail sections are duplex page pairs.** Portrait output uses page one as a
     overview, then starts every full-page labeled map on an even (left-hand) page and its channel
     table on the following odd (right-hand) page. A blank page realigns the next pair after a
     table needs continuation pages. The former split detail maps are removed.

346. **The PDF overview combines snapshot zone geometry with real country borders.** Geo,
     DOK and district outlines come from the completed-run map snapshot, using the same hulls or
     Voronoi cells as the GUI. Country borders come from Natural Earth's Admin-0 GeoJSON and are
     cached beside map tiles. The earlier convex hull over a country's repeater sites was
     removed because one outlier created long false diagonals across Europe. If Natural Earth
     is unavailable and uncached, country borders are omitted instead of invented. The overview
     viewport includes all available outline vertices. Repeater labels, zone labels and the
     legend are hidden on this page, leaving only repeater points and zone borders.

347. **Repeater labels carry channel identity and marker color.** A bare callsign can map to
     several generated channels, so labels now use the generated channel name. The exact
     mode/network marker color fills the label background. A shared relative-luminance helper
     selects black or white text, keeping PDF and interactive maps readable and consistent.

348. **PDF channel-table identity is the RX/TX frequency pair.** Several generated channels
     can describe the same RF path while differing by name, mode, access parameter or network.
     The table collapses those rows by rounded five-decimal RX/TX values and combines every
     distinct name, CC/CTCSS value, mode and network in source order. Keeping both frequencies
     in the key prevents a simplex channel and repeater shift with the same receive frequency
     from being merged incorrectly.

349. **PDF progress counts completed zone pairs.** The PDF generator owns the map-group
     loop, so it emits `(completed, total)` there instead of making either GUI caller estimate
     work from thread state. The worker forwards one shared progress signal to both entry points.
     A zone counts as complete after its map and full channel table have been written.

350. **CEPT frequency legality reuses the geo-zone's own repeater-derived "covered
     countries" set, not real country-border geometry.** A geo-zone whose matched repeaters span
     several countries was already, unconditionally, emitting one `GeneratedZone` per represented
     country - not a geometric "which countries does this shape actually overlap" check, but a
     `Repeater.country` grouping. Filtering a candidate relay's frequency for CEPT legality
     (`cept_frequencies.frequency_allowed()`, fed by the newly shipped `cept-frequencies.yaml` -
     DARC's own compiled per-country allowed-frequency list) reuses that exact same notion rather
     than computing which real country borders (cpgen already has Natural Earth's Admin-0
     GeoJSON, cached for PDF map rendering) the zone's shape actually crosses - a materially
     bigger, separate undertaking (a geo-zone with no matched repeater in some country it
     geometrically clips would need that repeater-blind border check to catch at all, which
     neither this filter nor the pre-existing split ever did). Consistent with the existing
     mechanism rather than mixing two different definitions of "covers" in the same code path.

351. **`GeoZoneSpec.final_country_split` defaults to `false` (merged), not `true`
     (always-split) - explicitly requested, superseding this entry's own first draft.** The
     initial implementation of #350 defaulted the new opt-out to `true` (keep the historical
     always-split shape unless a user opts out), reasoning that an existing saved config
     shouldn't silently change its own generated zone shapes/names just because this feature
     shipped. Flipped to default `false` on explicit instruction ("zone nach ländern aufteilen:
     default off") right after that implementation landed: now that the CEPT legality filter (see #350) already keeps a merged multi-country zone safe on its own, a single combined zone per
     geo-zone is the more useful default shape, and a user who wants the old one-zone-per-country
     split sets `final_country_split: true` explicitly instead. This DOES mean an existing saved
     config's own multi-country geo-zones change shape (fewer, larger zones) on its next
     regeneration after upgrading - accepted as the intended, requested outcome, not an oversight.

352. **PDF Roaming zones/lists and scan lists lost their own dedicated map+table pages;
     membership is marked in the owning zone's table instead.** Every Roaming-Zone/-Liste and
     Scanliste had been included in `documentation.map_groups` (and so got a full page pair, or a
     table-only page for one with no map of its own) alongside real Geo-/DOK-/Distrikt-/
     country-prefix zones - explicitly requested to stop, since a roaming list/scan list's own
     membership is already a subset of some other, real zone's own channels, making its dedicated
     pages pure duplication. `cpgen._build_view_snapshot()` now only builds membership LOOKUPS (keyed by channel object
     identity, not name - a channel can be duplicated per list, see
     `Codeplug.duplicate_multi_scan_list_channels()`/`duplicate_multi_roaming_zone_channels()`,
     so only the exact object actually in that list should be marked) from the same roaming/
     scan-list source data, attaches the resulting list name(s) to each channel row
     (`roaming_lists`/`scan_lists`), and no longer adds the roaming/scan groups themselves to
     `map_groups`/`all_groups` at all. `codeplug_pdf.py` shows a compact "R"/"S" marker per table
     row instead of the specific list name(s) - narrow columns, and a zone's own table is
     virtually always looking at that SAME zone's own derived roaming/scan list anyway.

353. **DOK-Zones and Distrikt-Zones get the same always-added CALL/APRS calling channels a
     geo-zone already gets.** `_build_geo_zones()` has always appended the two IARU Region 1 FM
     calling channels to every geo-zone regardless of what matched geographically, so an operator
     always has a calling frequency available in any geo-zone. OV/Distrikt Voronoi zones never got
     the same treatment, an inconsistency with no functional reason behind it - explicitly
     requested to close. `_zones_from_groups()` (shared by `_build_dok_voronoi_zones()` and
     `_build_dok_distrikt_zones()`) now takes the same `call_channels` list and appends it to
     every resulting zone's own `channels`, reserving room for it in the single-zone-vs-chunk
     capacity decision and the packing cap the same way `_build_geo_zones()` already reserves for
     it - except inside `_split_oversized_distrikt_group()`'s own internal per-mode/per-network
     thresholds, left unadjusted (using the device's real, unreserved limit) since that path only
     matters for an already-oversized Distrikt; a piece that lands exactly at that real limit
     could in principle end up 1-2 channels over once `call_channels` is appended, caught safely
     by `cpgen._check_device_limits()`'s existing hard refusal rather than silently shipped -
     accepted as a reasonable scope boundary rather than threading the reservation through that
     function's own thresholds too.

354. **PDF documentation generation moved from an on-demand GUI action into `cpgen.main()`
     itself, best-effort.** Previously the PDF was only ever rendered when a user clicked a
     button (Actions tab) or a context-menu action, each running its own background
     `_CodeplugPdfWorker` with its own progress dialog - explicitly requested to change, so the
     PDF is simply always there once a codeplug has been generated at all, in the zip alongside
     every other output file, with no separate step to remember. `cpgen.main()` now calls
     `codeplug_pdf.generate_codeplug_pdf()` synchronously right after building
     `view-snapshot.json` (reusing that same snapshot dict), writes the PDF straight into
     `files_dir` (reportlab needs a real path, not an in-memory bytes API), then reads it back
     into `codeplug.files` so both the files-directory write loop and `Codeplug.to_zip_bytes()`
     pick it up automatically - the existing "files_dir and zip stay equivalent" invariant this
     loop already relied on, rather than a special-cased zip append. Wrapped in a bare
     `try`/`except` that only logs: PDF documentation is secondary to the actual CSV/zip
     deliverable, so a rendering failure (most likely no network for a first-time OSM tile or
     Natural Earth border fetch) must never turn an otherwise-successful generation into a failed
     one. `config_gui.py`'s Actions-tab button and editor context-menu action both became
     simple `QDesktopServices.openUrl()` calls against the now-guaranteed-to-exist file (or a
     "please (re)generate" message if it's genuinely missing, e.g. an older codeplug from before
     this change) - the background worker, its progress signal plumbing, and the SHA-256
     freshness check the context-menu action used to gate on-demand generation were all removed
     as dead weight once nothing triggers generation from the GUI any more.

355. **`codeplug_pdf.py` imports `i18n.tr()` directly rather than getting German/English
     text handed in from its GUI caller.** `i18n.py` has no Qt dependency at all (it reads/writes
     `USER_SETTINGS_PATH` and a plain module-level `_active` flag) - only `config_gui.py`
     happens to be the one place that calls `set_language_preference()`/
     `load_language_preference()` today. Importing `tr` straight into `codeplug_pdf.py` means
     the exact same generator function localizes correctly whether it's driven by the GUI
     (which already resolved the user's chosen language before generation starts) or by
     `cpgen.main()`'s own CLI path (which never touches `i18n` at all, so `tr()` simply keeps
     returning the unchanged German source text, `i18n._active`'s hardcoded default) - no second
     localization mechanism, and no parameter threading German/English strings through
     `generate_codeplug_pdf()`'s own call chain.

356. **A coverage gap in the tr()/`_CATALOG_EN` migration is checked mechanically, not by
     rereading the file.** Prompted by discovering that this same session's own new strings
     (the `final_country_split` checkbox/tooltips, the PDF-viewer button/messages) had been
     wrapped in `tr()` - following the existing convention - but never given an English catalog
     entry, an `ast`-based one-off script (`ast.walk()` for every `Call` node whose `func` is the
     bare name `tr`, taking its first argument when it's a plain string `Constant`) enumerated
     every literal `tr()` call in `config_gui.py`/`codeplug_pdf.py` and diffed the exact text
     against `_CATALOG_EN`'s own keys. Found 69 real gaps (mostly pre-existing - Radio Horizon
     dialog strings, a stale context-menu label ("PDF-Dokumentation erzeugen", never updated
     when that action became view-only), a couple of this session's own orphaned tooltip
     entries after the German source text changed) - all now closed. The two entries the audit
     still reports (a bare "Zone" combo-box item, one interpolated string built from it) are
     identical in both languages by inspection, not translation gaps - left uncataloged on
     purpose, since an identical mapping would be pure noise. This script is not part of the
     repo (a scratch one-off, per AGENTS.md's own testing conventions) - rerunning the same
     `ast.walk()` approach is cheap enough to redo from scratch whenever a similar audit is
     warranted again, rather than carrying dead tooling in the tree.

357. **The New Codeplug Wizard is a real `QWizard`, the first one in this codebase.**
     Every other multi-field dialog here (`CacheManagerDialog`, `GeoZoneDialog`, ...) is a plain
     `QDialog` because it's a single-screen form - this is the first genuinely sequential,
     Next/Back/Finish flow, and Qt's own `QWizard`/`QWizardPage`/`registerField(...*)` already
     give correct native Next-button gating for free (see #358 on why the token page needed
     none of its own custom validation code at all) rather than hand-rolling a `QStackedWidget`
     with bespoke page-transition/validation logic.

358. **The wizard's API-token step is gated on BOTH repeaterbook.com and repeatermap.de
     being absent, not either.** A config that already has at least one of the two already has
     *some* live repeater-data access - re-forcing a mandatory, blocking token prompt (explicitly
     requested: "nicht weiter ohne Eingabe", `registerField(...*)`, no skip option) on a user who
     already went through this once, just because the other one is still empty, would be a
     needless re-interruption for a source that's already known to gracefully no-op when its own
     token is missing (`repeaterbook.py`/`repeatermapde.py` already skip, not error, per
     ARCHITECTURE.md's own connectivity-check section). The page's own `initializePage()`/
     `__init__` check reads `GeneralTab._stored_secrets` directly (the same "is a value actually
     on disk" signal its own hint-label visibility already uses) rather than re-deriving a
     separate "is this token set" check.

359. **No URL-parameter or `mailto:` prefill was attempted for repeatermap.de's own
     contact-form request.** Fetching `https://repeatermap.de/Imprint.php` live during planning
     found a genuine HTML contact form with no confirmed field `name=` attributes and no
     `mailto:` link (its contact address is shown only as obfuscated plain text) - guessing at
     either would risk silently submitting to the wrong place or simply not working, with no way
     to verify from here. The wizard instead opens the page and puts a suggested message
     ("Bitte um API-Key für cpgen-radio Codeplug-Generator.") on the clipboard for the user to
     paste in themselves - slower, but never silently wrong.

360. **The wizard's Finish step has two modes decided once, by whether any codeplug
     already exists, rather than one dialog always doing the same thing.** A genuinely fresh
     install (the auto-start case) needs a WHOLE starter config (countries, license-free zones,
     a starter geo-zone, ...) that today's own `build_default_cpgen_config()` already builds -
     the wizard just patches its one `codeplugs[0]` entry with real answers instead of the
     hardcoded `"Anytone"`/`"AT-D890UV"`/`"1"` defaults. Reaching the SAME wizard later, from the
     Tools menu, on an already-configured setup instead only ever *adds* one new codeplug entry
     (`CodeplugsEditor._add_tab()`) and, additively, one more selected Heimat-DOK
     (`DokZonesEditor.set_selected()`) - it must never silently reset a working global
     configuration (countries, existing codeplugs, zones) just because someone opened the
     wizard again to add a second radio.

361. **"Geräte-ID" renamed to "Gerätename" in the Codeplugs editor.** Explicitly requested,
     alongside the wizard which introduces the same field under that clearer name (a "device
     name", not a real hardware ID - `device_id` is, and always was, a free-text discriminator
     used only to build the output folder name and tab title, e.g. `"DB9CR-HT1"` - see
     `CodeplugsEditor._tab_title()`). Only the UI label and its `i18n` catalog entry changed;
     the underlying dict key `device_id` is untouched, so no config migration is needed.

362. **Wizard Gerätename prefill and Modell default, explicitly requested.**
     `_WizardIdentityPage.name_edit` now starts pre-filled with `tr("Funkgerät")` (already an
     existing catalog string - `"Radio"` in English, reused from `RadioStationSettingsWidget`
     rather than adding a near-duplicate key) instead of empty, numbered `"-2"`/`"-3"`/... if
     that bare name is already taken by another codeplug in the currently open config - the same
     `"-N"` suffix convention `CodeplugsTab._next_clone_device_id()` already uses for a cloned
     tab, computed once in `NewCodeplugWizard.__init__` from `main_window.codeplugs_tab`'s
     current tabs (empty on a fresh install, so the bare name always wins there) and handed to
     the page as `existing_device_names`. `_refresh_models()` now also selects `"AT-D890UV"` as
     the current entry whenever Hersteller is Anytone (the wizard's own already-selected default
     manufacturer) - every other manufacturer keeps `addItems()`'s own first-entry default, since
     only a default for Anytone specifically was requested.

363. **Fixed a stale-selection bug in the wizard's Heimat-DOK combo.**
     `_WizardDokPage.dok_combo` is `setEditable(True)` with a `QCompleter` for free-text search -
     but an editable `QComboBox`'s `currentIndex()`/`currentData()` only change when a dropdown
     or completer entry is actively confirmed (click, or Enter on a match), never merely from
     typing or deleting characters in the line edit. Concretely: browse to a real DOK (confirming
     it, e.g. via the completer popup), then clear the field back to "" expecting that to mean
     "no DOK" again - `currentIndex()` stays on the last-confirmed entry, so the old
     `selected_dok() -> self.dok_combo.currentData()` still returned that DOK's code even though
     the field looked empty/reset on screen, silently adding a `dok_zones` entry (and its own
     generated zone) the user never consciously (re-)selected. `selected_dok()` now also checks
     `currentText() == itemText(currentIndex())` and returns `None` on any mismatch, i.e.
     whenever the displayed text no longer matches the indexed entry's own label.

364. **The wizard's Heimat-DOK step also asks "Lokal" vs "Global", explicitly requested,
     with a live `explanation_label` describing exactly what Finish will do.** Before this, a
     picked DOK always went into the shared "zones:" block (`main_window.zones_tab`) - every
     codeplug in the config got that Ortsverband zone whether wanted there or not. "Lokal" now
     writes the new codeplug's own "zones:" override instead (`_wizard_local_zones_override()`):
     just `dok_zones: [dok]` (or, with no DOK picked, a single geo-zone -
     `_WIZARD_FALLBACK_GEO_ZONE`, hardcoded to this project's own maintainer's home city
     "Bayreuth, Germany" at 10 km - a deliberate personal default, not a geography-general one
     like `build_default_cpgen_config()`'s own detected-country capital) plus both
     `coverage_for_*_zones` flags forced on, and nothing else - "genau dieses DOK lokal
     auswählen und sonst nix". Every other `ZonesEditor` field is simply left out of that dict,
     which `ZonesEditor.set_values()` already treats as its own empty/off default once
     `CodeplugWidget.zones_override` is enabled with it - no separate "clear everything else"
     step needed. "Global" keeps close to the old behavior (add the DOK to
     `main_window.zones_tab.dok_zones_editor`, additively) but only falls back to the same
     geo-zone when no DOK was picked AND no geo-zone, DOK zone, or Distrikt zone exists globally
     yet (`_has_existing_global_zone()` - explicitly broadened past geo-zones alone, since a
     config with an existing DOK/Distrikt selection but no geo-zone shouldn't get a competing
     fallback geo-zone either) - never a second zone alongside a selection a user already made.
     That existence check always answers "yes" on a fresh install rather than reading the
     not-yet-populated `main_window.zones_tab` widget live, because `build_default_cpgen_config()`
     unconditionally seeds its own capital geo-zone into the config being built regardless of what
     the pre-load widget currently shows - the two branches (`_WizardDokPage.
     _has_existing_global_zone()`'s `self._fresh` shortcut and `NewCodeplugWizard.accept()`'s own
     `data["zones"]`-based fresh-install code, which checks the same three keys) must, and do,
     agree on the same answer. "Global"/"Lokal" is a `QRadioButton` pair defaulting to "Global" -
     the wizard's own pre-existing, only-ever-global behavior - so an unattended Next-Next-Finish
     click-through keeps behaving exactly as it did before this change.

365. **A mandatory `QWizardPage` field pre-filled at construction time never satisfies
     `registerField(...*)`'s own completeness check, confirmed live and reproduced in isolation.**
     `_WizardIdentityPage.name_edit` starts pre-filled with `tr("Funkgerät")` (see #362) - with
     Next staying permanently disabled even once every field was visibly filled in, live (`Next`
     grey with Gerätename pre-filled and Rufzeichen typed by hand). Reproduced in a minimal
     `QWizardPage` with two `registerField(...*)` fields, one constructed non-empty: even after
     the OTHER (empty-at-construction) field received a real `setText()`-driven `textChanged`,
     `isComplete()` stayed `False` - only re-touching the PRE-FILLED field's own text (to a
     genuinely different value) made it flip to `True`. So `registerField`'s own mandatory
     tracking isn't "is the field currently non-empty" but "did I see this specific field's OWN
     change signal fire at least once since it started being tracked" - a field whose value was
     already fine from the very start, and that the user has no reason to ever touch, permanently
     reads as unset. Not an umlaut/encoding issue despite looking like one at a glance (the
     pre-filled text happened to be "Funkgerät") - a purely-ASCII repro (`QLineEdit('prefilled')`)
     hit the exact same bug. Fixed by overriding `_WizardIdentityPage.isComplete()` to compute
     fresh from the live widget text (`bool(text.strip())` for both fields) instead of relying on
     `registerField`'s own tracking, with `textChanged.connect(self.completeChanged)` on both so
     the wizard re-queries it on every keystroke. `registerField(...*)` itself is kept (still
     needed for `self.field("device_name")`/`self.field("callsign")` lookups in `accept()`) - only
     its mandatory-completeness role is replaced. Any FUTURE mandatory wizard field that starts
     pre-filled needs the same explicit `isComplete()` override, not bare `registerField(...*)`.

366. **`CodeplugActionsWidget.wait_for_pdf()` referenced `self._worker`, an attribute the
     class never set anywhere - reported live as "the codeplug viewer window's own [X] close
     button does nothing, but its bottom 'Schließen' button works."** Root cause: the window's
     [X]/Escape route through `CodeplugViewerDialog.reject()`/`GenerationDialog.reject()`, both of
     which call `CodeplugViewerWidget.stop_running_hytera_actions()`, which looped over every
     `CodeplugActionsWidget` calling `.wait_for_pdf()` - an `AttributeError` there aborts
     `reject()` before it reaches `super().reject()`, so the dialog silently never closes; the
     bottom "Schließen" button calls `self.accept()` directly instead, missing this path entirely,
     which is why only the [X]/Escape route was broken. `wait_for_pdf()` was leftover, never-
     cleaned-up dead code from before `CodeplugActionsWidget` stopped running its own PDF-
     generation worker (see that class's own docstring - `cpgen.main()` now always renders the
     PDF as part of normal generation; the button only shows the already-generated file). Fixed
     by deleting `wait_for_pdf()` and its now-pointless `_codeplug_actions_widgets` tracking list
     entirely, rather than adding a `self._worker = None` - there is nothing left to wait for.

367. **Hytera list-record navigation must verify the CPS `N of M` counter after every tree
     double-click, for every model line.** A PD755 Scan List run showed the final requested tree
     row while the editor silently remained on row 1. Alias verification consequently read the
     first Alias twice and rejected the otherwise-correct roster as a duplicate. Merely finding
     the expected content dialog and its navigation bar cannot detect this because both belong
     to the still-open preceding record. `_navigate_to_list_record()` now accepts navigation only
     when the counter position equals the requested zero-based tree index plus one and its total
     equals the current tree child count; otherwise its existing bounded retry loop clicks again.
     This belongs in the shared Scan/Roam mechanism, not in a PD755/PD785/PD985 branch, because
     the CPS UI and failure mode are the same across those devices.

368. **Embedded maps are created on first visibility through one shared lazy host.** The
     main window constructs every codeplug tab before it can be shown. Eagerly constructing each
     tab's `QWebEngineView` therefore started several Chromium renderer processes for maps the
     operator had not opened, causing a long blank startup and brief helper-window flashes in
     the packaged Windows build. `_LazyWebEngineHost` now creates the global geo-zone preview and
     each codeplug channel map only when its visible widget receives `showEvent`; a zero-delay
     event-loop callback lets the main window paint before even the initially selected map starts
     Chromium. Data and render requests made while a map is hidden remain in the owning widget
     and are rendered by its creation callback, so lazy construction does not discard state.

369. **Hytera channel-import frequencies are numeric XLSX cells, not strings that merely
     look numeric.** A PD755 rejected row 2 of both `Digital Channel` and `Analog Channel` with
     `Rx, Tx Frequency ... not valid` when cpgen forced every generated cell to Excel's string
     type. CPS validates those columns' underlying cell type. `write_channel_roster()` now writes
     every header containing `Frequency [MHz]` as `float` with `0.000000` number formatting while
     retaining text cells for aliases and enumerated settings. The shared writer applies this to
     all Hytera models and both channel sheets; no model-specific import path is needed.

370. **An invalid Hytera `Rx, Tx Frequency` import error must include the configured band
     and point to a possible CPS hardware-variant mismatch.** The live PD755 failure was valid:
     cpgen was configured for `PD755 VHF`, while the codeplug opened in CPS belonged to a UHF
     radio. CPS reports only the affected row/sheet and never identifies this cause. The shared
     import-result check now receives the resolved model name and appends the selected VHF/2 m or
     UHF/70 cm band plus a concrete instruction to compare it with the codeplug opened in CPS.
     The original CPS text remains intact because the same validation can still have other causes.

371. **Evolve the Radio Horizon Rust precomputer through a versioned JSONL mode while
     retaining the one-shot file interface.** The current Python callers already rely on atomic,
     cross-process cache files and must keep working during migration. Replacing their interface
     in one step would tie protocol, process lifetime, scheduling, and idle planning into one
     unreviewable change. Phase 1 therefore adds `--protocol jsonl` beside the existing handoff
     argument and makes both paths call the same calculation/cache executor. stdin carries
     explicit configuration and blockwise requests; stdout is protocol JSON only and stderr is
     reserved for human diagnostics. A calculated result is emitted only after its cache merge
     succeeds, so an event is a durable acknowledgement and the disk cache remains the shared
     source of truth. Python process ownership, foreground routing, priority/cancellation, and
     idle planning remain separate later phases documented in `RADIOHORIZON_WORKER.md`.

372. **Keep one process manager, serialize phase-2 requests, and retry a failed worker once
     before using the legacy handoff.** Rust protocol version 1 executes each `end_request`
     synchronously, so concurrent Python writes cannot improve throughput yet and would make
     event ownership and restart boundaries harder to prove. The manager therefore locks one
     whole request, assigns and validates an opaque request ID, and drains stdout/stderr on
     dedicated reader threads. A crash or protocol violation discards the process and repeats the
     idempotent cache-backed request once; receiving calculated results only after their cache
     merge (decision #371) makes that replay safe. The second failure uses the established
     one-shot file path. Normal generation does not call the manager until phase 3 can update
     retained Python caches from result events, avoiding a half-migration where it would still
     reread every just-written cache file.

373. **Foreground prewarm imports durable worker events directly into retained Python cache
     objects.** Refreshing every cache file under the root after each Rust run made the new
     persistent transport pay the old handoff's synchronization cost anyway. Phase 3 assigns a
     request-local ID to each copied job, maps `result`/`failed_cell` events back to the same
     digest inputs used by `_repeater_cache_key()`, and updates only an object already present in
     `_shared_repeater_caches`. The imported value stays clean because Rust emitted it only after
     the disk merge succeeded. A cache with no retained object needs no memory update. A custom
     legacy job lacking canonical `repeater_ground_height_mm` cannot reconstruct the key and uses
     the old refresh path. GUI cancellation still targets by originating Python thread: the
     manager records the active owner and terminates its singleton process only for that exact
     thread, avoiding cancellation of an unrelated queued caller.

374. **Schedule above the process manager and preempt background work only at job
     boundaries.** Rust version 1 completes one submitted request synchronously and cache-merges
     each job before acknowledging its results. Killing it inside a job would waste computation
     and complicate result ownership; waiting for a whole country-sized background request would
     delay an interactive codeplug. The Python scheduler therefore submits foreground requests
     whole, but submits background requests one job at a time and re-enters a foreground-first
     heap after each. The queue is bounded by unique jobs, exact canonical request hashes share
     one execution, and subscribers cancel independently; Rust is stopped only when every
     subscriber has cancelled. This provides priority, deduplication and backpressure without a
     second cache or an independently maintained Rust scheduler.

375. **Idle precomputation reuses the real codeplug build planner instead of maintaining a
     second zone planner.** On every saved configuration load/save, a daemon resolves the same
     `CpgenConfig.codeplugs()` entries and calls `build_codeplug_channels()` with Radio Horizon
     requests marked background. Thus every configured geo/DOK/Distrikt rule, candidate gate,
     height preset and future planner fix stays shared with generation. A new configuration sets
     the preceding plan's cooperative cancel event before starting its replacement. State
     (configuration SHA-256, completed/total codeplugs, timestamp) is written atomically under
     the cache root; Cache Management exposes live status plus pause and explicit resume/replan.
     Actual Rust work remains bounded and foreground-preemptible by decision #374.

376. **Background Radio Horizon control is local GUI state, while computation status stays
     in the planner.** Whether this installation may spend idle resources and whether the operator
     paused it are workstation preferences, so the GUI persists them in `window-state.ini` rather
     than the portable codeplug configuration. Live codeplug/zone counters and exceptions belong
     to `radiohorizon_background.status()`, allowing Cache Management to remain a thin polling
     view. Disabling or pausing uses the existing cooperative cancellation path; invalidating a
     dependent cache resumes and replans through the same public controls.

377. **The persistent JSONL worker is the only Radio Horizon batch interface.** Phase 7
     removes the one-shot temporary-file CLI and its Python manager/scheduler fallback after live
     checks covered durable cache compatibility, forced worker restart, and active cancellation.
     Keeping both paths would double failure handling and leave the packaged application able to
     silently fall back to a path no longer exercised by normal generation. PyInstaller now
     bundles a Rust release binary built on the target host; each Windows, Linux, and macOS
     release job locates that sidecar and completes a protocol handshake before packaging passes.

378. **Idle-planner log labels carry an explicit `HINTERGRUND` marker.** Qt generation
     redirects `sys.stdout` and `sys.stderr` process-wide, so output from the independent idle
     planner thread can legitimately appear in the active generation dialog. Prefixing the
     shared `build_codeplug_channels()` label marks all downstream zone and Rust messages without
     duplicating logging code; Cache Management continues to display the plain codeplug name.

379. **Foreground generation labels and phase boundaries stay visible beside idle work.**
     Once zone coverage is complete, contact discovery, talkgroup resolution, backend rendering,
     PDF rendering, and disk/ZIP output can still take time. `cpgen.main()` now labels all of its
     per-codeplug diagnostics `VORDERGRUND` and prints these major boundaries. This uses the same
     shared label passed downstream, so foreground and background output remain distinguishable
     even when Qt's process-wide stream redirection combines both threads in one log.

380. **A ComboBoxEx32 dropdown item is always reached by real-clicking its row in the popup
     listbox, never by `{DOWN}`/`{ENTER}` keystrokes.** The keyboard path (entry-less, added for
     targets past the first visible screenful) failed live for 474+ Digital Channels in a row:
     the `{DOWN}` presses highlighted exactly the right item, screenshot-confirmed, but `{ENTER}`
     never committed or closed the dropdown, so every field aborted on the still-open-dropdown
     guard. `hytera_automation._set_comboex_by_text()` now has one path for every index: open the
     dropdown (F4), find its own top-level `ComboLBox` popup, scroll the target into view with
     `LB_SETTOPINDEX`, and click the row - the mechanism that already worked for short lists.
     Row geometry is asked of the popup live (`LB_GETITEMHEIGHT`, `LB_GETTOPINDEX` re-read after
     scrolling, because `LB_SETTOPINDEX` clamps at the list's end) instead of assuming a fixed
     17px row and that the list opens at item 0; `CB_SETCURSEL(0)`, which only existed to make
     that open position predictable, is gone with it.

381. **Frequencies read back from Hytera CPS are compared at 1 kHz, never bit-exact.** The CPS
     stores a frequency as a 32-bit float, so a written "439.05000" reads back as "439.050018" and
     "431.45000" as "431.449982" (both live-confirmed). The Analog/Digital service-field correction
     compared at 1e-5 MHz (10 Hz), below that round-trip error, so every affected record rewrote the
     identical value `_MAX_COMMIT_ATTEMPTS` times and was then reported as failed with an Ist/Soll
     pair naming the same channel. All frequency comparisons now go through one helper,
     `hytera_automation._frequencies_match()` (`_FREQUENCY_TOL_MHZ = 1e-3`): above the float32 error
     even at 1.2 GHz, still far below the tightest 6.25 kHz raster, so a genuinely wrong frequency
     is still caught. `_floats_close()` keeps its own default for CTCSS tones.

382. **A Zone member Add is verified on the selected row and retried, not fired once.** Adding a
     channel to a zone selects a row in the Available list by the index of a snapshot taken moments
     earlier, but CPS rebuilds that list asynchronously while it reconciles Zone references, so Add
     can act on a different row than intended - the wanted channel then never appears and CPS shows
     no error at all. `set_zone_fields()` now reads the real selection back (LVM_GETNEXTITEM, via
     `_selected_listview_name()`) before pressing Add, re-aims when it doesn't match, and retries the
     whole add up to `_MAX_COMMIT_ATTEMPTS` times. The final error reports the last selected row and
     the Members count before/after, because an unchanged count with no CPS dialog points at a silent
     refusal (e.g. the zone's own channel limit) rather than a mis-aimed click.

383. **Zone membership prunes stale members BEFORE adding new ones.** `set_zone_fields()` used
     to add every missing target first and only then remove stale members, so that a fresh zone never
     ran into CPS's refusal to remove a Zone's last member. On a zone already at this model's per-zone
     channel limit that ordering can't work: a live '+FRANKEN MAX' holding 256 channels (numbered
     1-256) silently swallowed every further Add - no error dialog, the member simply never appeared,
     which is what #382's retry then reported. The order is now prune (keeping one stale member so the
     list is never empty) -> add the first target -> prune that last stale member immediately, before
     the next Add needs its slot -> add the rest. Verified offline against a fake Zone form with a
     256-row cap that ignores Add when full: the rebuild completes, never exceeds the cap, and the
     pre-change code fails that same scenario exactly as the live run did.

384. **The GitHub update check is best-effort and never blocks or crashes the GUI.** A
     new "🔄 Auf Updates prüfen" entry in the "Über" menu (plus an automatic, once-per-day check
     on application startup) asks GitHub's public `releases/latest` API for a newer release than
     `config.APP_VERSION` and, if one exists, offers a dialog with the release link and its
     download assets (the current platform's own installer/zip suggested first), a download
     button, and - once downloaded - "start on quit", "open folder" and "copy path". Deliberate
     choices: (a) the network call runs on a background `_LowPriorityThread` (`GitHubUpdateWorker`)
     and a failure (offline, rate-limited, API change) is reported as a warning, never raised -
     the check must not make the app unusable when there's no connection; (b) the startup check
     is throttled to at most once per 24 h and persisted in `USER_SETTINGS_PATH`'s own
     `update_check:` section (the same file the recent-files list uses, so no new file to create
     or back up), is completely silent on error, and can be switched off for good by a
     "don't show again" / "don't check at startup" checkbox offered the first time a new release
     is found; (c) a manual menu click is never throttled. "Installation" means launching the
     downloaded file: the Windows installer self-relocates, the portable .zip/.dmg get "open
     folder"/"copy path" - the app itself never extracts or replaces anything, and "start on
     quit" only launches the file after the app has actually closed (closeEvent), so a running
     executable is never in the way.

385. **A codeplug with its own local zone set can additionally import specific GLOBAL zones by name, without inheriting the whole global set.** Turning on "Eigene Zonen-Einstellung (statt der globalen)" makes the codeplug's `geo_zones`/`dok_zones`/`dok_distrikt_zones` REPLACE the global lists wholesale (`_deep_merge` replaces lists) - before this there was no way to keep a local zone set and still pull in a few chosen global ones. The fix is a post-merge step, not a change to the merge itself: `config._add_included_global_zones()` runs right after `_deep_merge(global, local)` in `CpgenConfig.codeplugs()` and appends, to this codeplug's effective list, the globally-defined entries named by three new `zones:` keys - `include_global_geo_zones` (geo-zone NAMES, matched against the global `geo_zones` dicts), `include_global_dok_zones` (DOK codes) and `include_global_dok_distrikt_zones` (Distrikt names) - then strips those three keys (they are config-level bookkeeping, not a `generate_zones()` argument). Deliberate choices: (a) resolution happens at LOAD time against `self.zone_settings`, so a name that doesn't exist globally (a typo, or a global zone deleted since) imports nothing instead of creating a phantom zone, and a zone already present locally (same name/DOK/Distrikt) is never duplicated; (b) the imported entries are appended as plain members of the codeplug's own list, so `generate_zones()` consumes them EXACTLY like any locally configured zone - same roaming/scan-list (name-based `roaming_zone_names`/`scan_zone_names` etc.), `enabled`, and radio-horizon coverage treatment (coverage is computed over the final merged list in `cpgen.build_codeplug_channels()`), which is what "behave like a locally configured zone" requires; (c) the GUI picker (`_IncludedGlobalZonesEditor`, in the per-codeplug zones tab only, never the global tab which IS the source) reads the live global tab via a provider callable and only exists when the codeplug has its own zone set - it serializes into the three include-keys and `CodeplugWidget.set_values()` treats a non-empty include-key as a real override (re-checks "Eigene Zonen-Einstellung"), so a codeplug that ONLY imports global zones still keeps the override box on and `config.py` still sees the keys.

386. **The "include global zones" picker refreshes on every `showEvent()`, not once in `__init__`, and has no manual reload button.** As originally built (same unreleased cycle as #385) the picker constructed its three checklists in `__init__` and offered a "🔄 Globale Zonen neu laden" button, so the FIRST time a codeplug's zones editor was opened all three lists were empty - the global zone source is only reachable through `ZonesEditor._current_global_zone_values()`, which returns an empty dict until `CodeplugsEditor._build_page()` calls `configure_include_global_provider()` right AFTER the (lazily built) editor already exists. Any `__init__`-time build of these lists is therefore reliably empty; a one-shot deferred refresh is equally fragile because the lazy build and the provider wiring are not ordered against the widget ever becoming visible. Deliberate choices: (a) rebuild in `showEvent()` - that is exactly "the operator opened this codeplug's zones editor", it needs no wiring knowledge, and the lists are at most a few dozen short names, so re-reading them on each open is free; (b) no reload button - the user's own call: the list is too short for the button to be worth a click, and a button whose absence means an empty dialog is a trap; (c) the checked selection lives in `_selected_geo/_selected_dok/_selected_distrikt` sets, NOT in the check boxes, so rebuilding the boxes on every show cannot lose it, and a `set_values()` that arrives before the lists exist (the usual order in a lazy build) is still applied in full by the next refresh - `values()` then only writes names that currently exist globally, and `config._add_included_global_zones()` ignores non-existent names anyway (see #385a); (d) `set_values()` must update those sets IN PLACE - every check box's `toggled` handler holds a reference to the set it was built with, so rebinding the attribute silently disconnects all existing boxes (this was a real bug, caught by the offline test, not a hypothetical); (e) because the lists now exist only once the picker has been SHOWN, `values()` must not blindly filter the selection against them: a codeplug tab whose zones section was never expanded has a picker that never got a `showEvent`, and filtering its (empty) list would have silently DELETED a saved `include_global_*` selection on the next save. `values()` therefore returns the `set_values()`-loaded lists verbatim until the first refresh, and filters against the live global names afterwards.

387. **Empty-list "(keine ... konfiguriert)" notes in the include-global-zones picker are
     laid-out children, never standalone widgets.** The picker's three "(none configured)"
     labels were originally created with no parent and only `setVisible()` toggled, but a
     parentless Qt widget that becomes visible appears as its own top-level window - so on
     startup, opening the Codeplugs tab popped one small floating window per codeplug. They
     are now regular QVBoxLayout items inside their group box, below the checkbox grid.
     Deliberate choices: (a) `_fill_check_grid()` takes the note as a parameter and, on every
     rebuild, removes every widget from the box's layout except the `_GRID_SLOT_NAME`
     placeholder (including a stale note from a previous rebuild) before re-adding it - this
     keeps the grid slot at a stable position and prevents accumulation across the many
     rebuilds a session can trigger; (b) `removeWidget()` + `setParent(None)` detaches without
     destroying the note, so the same object stays referenced by the picker and simply moves
     back into the layout each time.

388. **Device models declare supported modulations as a validated `frozenset` (`modes`),
     restricted to `codeplug.DEVICE_MODULATIONS` = {FM, DMR, C4FM, D-Star}.** The field already
     existed as an unchecked tuple and gated `_build_channels()`. It is now a set (any
     combination, order irrelevant, default `DEFAULT_DEVICE_MODES` = {FM, DMR} for every model
     shipped so far) and every model's `__post_init__` runs the one shared
     `codeplug.normalize_device_modes()`. Reasons: (a) the names are intersected directly with
     `Repeater.modes`, so they must use that exact spelling ("D-Star", not "DSTAR") - a typo
     would otherwise silently drop every channel of that mode instead of failing; (b) an empty
     set is rejected for the same reason; (c) the check runs at import time, when the model
     tables are built, so a bad entry can never reach a generation run.

389. **VGC VR-N76 is a CPSProgrammer-only manufacturer (`vgc.py`), sized 6 zones x 31
     channels.** No native VGC format is known, so it reuses Hytera's approach: its own
     `build_codeplug()` calls `cpsprogrammer.build_files(prefix="")`; cpgen.py's
     `CPSPROGRAMMER_ONLY_MANUFACTURERS` (Hytera, VGC) skips the bonus `cpsprogrammer/` copy and
     enables the per-zone capacity check for both. 31, not 32, channels per zone: the owner
     confirmed slot 32 of every zone is always the radio's own APRS channel and unusable; for
     the same reason the synthetic APRS calling channels are excluded (the radio already has
     one). `max_channels` is derived (zones x channels), not a separate unverified figure.
     Channel-name length (16) is the shared default, not verified for this radio. In the same
     change the three identical manufacturer `channel_name()` bodies were merged into
     `codeplug.default_channel_name()` (hard rule: no duplicated operations).

390. **Analog APRS is a per-model capability (`analog_aprs: bool`), not a manufacturer check.**
     True for every AnyTone/OpenGD77/VGC model, False for every Hytera model. It drives Hytera's
     `exclude_aprs_channels` and the GUI's analog-APRS fields, which now follow the selected model
     via `config_gui._device_model()` (one manufacturer->model registry lookup instead of
     if-chains). VGC still excludes the synthetic APRS channels for a different reason - its
     fixed APRS slot 32, see #389 - so there `exclude_aprs_channels` stays True even though
     `analog_aprs` is True.

391. **APRS over DMR is a per-model capability (`dmr_aprs: bool`): AnyTone and Hytera True,
     OpenGD77 and VGC False.** The GUI's per-codeplug "APRS-Talkgroups" section (visibility and
     whether `values()` writes `aprs_talkgroups`) now reads it from the selected model in
     `CodeplugWidget._refresh_model_capabilities()` (renamed from `_refresh_scan_list_capacity`,
     which by now refreshed more than scan lists) instead of a manufacturer-name list. Consequence,
     accepted deliberately: the section now shows for Hytera, because the hardware supports it,
     even though Hytera's output does not consume it yet (tracked in TODO.md).

392. **Logged request headers mask credentials (`config.headers_for_log()`).** Every data-source
     error appends the sent headers for diagnosis (User-Agent/token mismatches are a real,
     recurring failure). That put the full RepeaterBook app token into the GUI log, from where
     it was pasted elsewhere. Any header whose name contains token/authorization/key/secret/
     cookie is now shown as `***` plus its last 4 characters - enough to tell which token was
     sent, useless to anyone else. The User-Agent stays in clear text because it is exactly what
     a `ua_mismatch` diagnosis needs. Do not log raw `headers` again.

393. **A RepeaterBook "Stop retries" rejection (`ua_mismatch`) blocks further requests until the
     token or User-Agent changes.** repeaterbook.com explicitly asks clients to stop retrying; doing
     so anyway on every generation risks the app token being revoked. The rejection is stored in
     `credentials_rejected.json` in the RepeaterBook cache dir as a SHA-256 of (token, User-Agent),
     never the token itself (cache dirs get zipped into bug reports). A marker for a different pair
     is deleted on the next request, so changing either lifts the block with no manual step; there
     is deliberately no time-based expiry, unlike the 4 h rate-limit block, because waiting never
     fixes a mismatch. `invalidate_all()` keeps the marker. Both blocks share the base class
     `RepeaterBookBlockedError`: stale-cache fallback in `get_country()`, warn-and-continue in
     `repeaters.py`. Detection is by error_code (`_STOP_RETRY_ERROR_CODES`) or a message containing
     "stop retries", so a new code of that kind is honored without a code change.

394. **Country zones are a per-model capability (`country_zones: bool`), not a Hytera check.**
     False for every Hytera model (#-zones were already suppressed for Hytera by manufacturer
     name), the VGC VR-N76 and the OpenGD77 "GD77" (owner: their memory is too small for country
     zones). Only the zones are suppressed: `cpgen.build_codeplug_channels()` still fetches every
     configured country, because geo/DOK/hotspot zones draw their repeaters from that data - so
     "countries:" stays required for these models. Enforced there via
     `getattr(model, "country_zones", True)`; the GUI only hides the checkbox per selected model.
     Only the model literally named "GD77" is affected; other OpenGD77 models keep country zones.

395. **Hotspot zones require DMR in the model's `modes`.** Hotspots are BrandMeister DMR devices,
     so a model without DMR (today: VGC VR-N76) could never put a hotspot channel into a zone;
     before, it still did a hotspot lookup and warned "matched no hotspots" for config.py's
     automatic "My Hotspots" default. `cpgen.build_codeplug_channels()` clears
     `zone_filters["hotspot_zones"]` for such a model before the lookup (single enforcement point,
     like `country_zones`, #394); the GUI only hides the per-codeplug block. No new model field:
     `"DMR" in model.modes` already says it (#388).

396. **VR-N76 Bluetooth programming uses our own protocol code over BLE, not benlink.**
     benlink 0.1.1 (Apache-2.0) was the reference for command numbers and the channel bit layout,
     but it rejects the real VR-N76's replies (padding bits and extra bytes it treats as errors),
     its RFCOMM transport cannot connect on Windows, and it has no region (zone) commands. The
     needed subset is small: `benshi_protocol.py` (pure bytes, verified against a capture of a
     real radio) and `benshi_transport.py` (bleak). BLE only, no classic-Bluetooth SPP path: BLE
     works the same on all three OSes; SPP needed separate WinRT socket code for nothing extra.
     Pairing on Windows goes through WinRT custom pairing (CONFIRM_ONLY), because bleak's
     `pair=True` fails and Windows' settings dialog creates only a classic bond, which does not
     unlock the radio's encrypted GATT characteristics. Safety rule before every write: a record
     read from the radio must re-encode byte-identically (`channel_roundtrip_ok()`).

397. **The VR-N76 transfer source is a full radio image (`vgc-radio-image.json`), not the CSVs.**
     CPSProgrammer's Channels.csv has no bandwidth and no receive tone, so `vgc.py` writes the
     exact radio records too. Owner rules: the image always covers all 6 zones x 32 slots; slots
     1-31 hold the zone's channels, unused slots are cleared; slot 32 of every zone - also of an
     unused trailing zone - is actively written as APRS 144.800 MHz FM narrow (same flags as the
     radio's factory APRS slot), so the radio's APRS function always finds its channel. The
     synthetic "APRS 2M"/"APRS 70CM" channels are left out (`is_synthetic_aprs_channel()`, shared
     with cpsprogrammer.py). Zone names are cut to the radio's 10 bytes.

398. **VR-N76 transfer details, from live tests on a real radio.** (a) Bytes after a channel
     name's NUL terminator are tolerated by the pre-write rule (`channel_roundtrip_ok()`) - five
     empty slots of an unused zone carried 2 such bytes, stable over reads, likely a side
     effect of an early zone-name write test; rejecting them would make the radio unwritable.
     (b) Backups store and restore raw records, so a restore is byte-exact including those
     bytes. (c) The read-back check (`same_stored_channel()`) ignores what the radio changes on its
     own: the `sign` bit (forced on for some records, kept off for an all-zero record) and the
     transmit frequency of a transmit-disabled channel (stored as 0) - both seen live - and
     counts every empty slot (no frequency, no name) as equal, because the radio keeps an
     empty slot's other bits unpredictably (the same written empty slot later read back as
     wide+sign in some zones, all zero in others). Consequence: a restore is byte-exact for
     every real channel, not for the flag bits of empty slots. (d) An empty slot is written as the
     radio's own factory empty slot (wide + sign). (e) The link scans up to 20 s before
     connecting and retries 3 times: the radio advertises only intermittently and refuses a
     new connection for a few seconds after the previous one. (f) Backups go to
     `<output_dir>/funkgeraet-sicherungen/`: a sibling of the codeplug folders, never deleted
     by generation, never listed as a codeplug (it holds no CSV).

399. **VR-N76: classic-Bluetooth SPP is back, and preferred over BLE when both are paired;
     only differing slots are written.** Supersedes the "BLE only" part of #396. Measured on a
     real VR-N76: full read of all zones 15 s over SPP vs 38 s over BLE; transfer of a test
     codeplug 15 s vs 68 s. BLE round trips are bound by the connection interval Windows
     picks (25-136 s for the same read before; now Windows is asked for throughput-optimized
     parameters, accepted by the radio). The radio's write characteristic offers no
     write-without-response, so that cannot help. SPP is Windows only (WinRT StreamSocket via
     SDP; asyncio RFCOMM cannot connect on Windows) and needs a classic pairing from the
     Windows settings; BLE stays the path on Linux/macOS and the fallback on Windows
     (`benshi_transport.open_link()` tries the radio's transports in order). The VR-N76 uses
     one address for both. Independently, every transfer/restore now writes only slots and
     zone names that differ from what it has just read for the backup
     (`vgc_bluetooth._changes()`, same comparison as the read-back check): 42 instead of 198
     writes for the test codeplug, none for a repeated transfer. Consequence: a real channel
     differing only in the `sign` bit is not rewritten on restore.

400. **A coverage cell whose centre coincides with the snapped repeater point has 0 dB path
     loss, like the repeater's own cell.** The repeater endpoint is snapped to its resolution-8
     H3 cell centre; a resolution-7 (coarse) cell has exactly the same centre as its centre
     child, so for a repeater in that child the coarse cell's link has length 0. The Rust
     prewarmer only special-cased `cell_id == repeater_h3_cell` (same resolution), passed the
     zero-length path to `path_loss_db()`, got "The two points must be at least one meter
     apart" and recorded the cell as failed (retried only after a day) - the coarse check then
     treated the cell around the repeater as unreachable. Now any cell centre closer than 1 m
     to the repeater point counts as the own cell (`main.rs`). No algorithm-version bump: only
     previously failed cells change, and their failure records expire by themselves.

401. **Band plan per codeplug, chosen from its callsign: country -> ITU region.** Owner: take
     country and region from the codeplug's callsign and use that country's band plan. ITU
     *region* (1/2/3), not ITU *zone*: band plans are set per IARU region and nationally; the
     90 ITU zones are a contest grid with no band-plan meaning. `bandplan.py` resolves, later
     wins: region -> CEPT country ranges (`data/cept-frequencies.yaml`, owner: "Bandgrenzen pro
     Land", e.g. 70 cm Denmark 432-438 vs Germany 430-440) -> `data/bandplans.yaml` country
     entry -> config `bandplans:`. Band edges are a list of ranges per band, because some
     allocations have gaps (Italy 70 cm). A country with an empty CEPT list (San Marino,
     Vatican: no privileges for visitors) falls back to its region instead of "no band". A
     country with no values of its own takes the region's (owner). Only sourced values are
     shipped. An unknown value is never guessed: that calling/APRS channel is left out with a
     warning, and AnyTone APRS.CSV / VR-N76 slot 32 refuse to generate without a 2 m APRS
     frequency. That is the case today for Mexico, South Korea and India until the user adds
     one. A callsign without a known country falls back to Region 1 (the old behaviour), with
     a warning. Portable forms count where the operator is: "OE/DB9CR" means Austria. Owner:
     the plans in use belong in the config file. The GUI's `collect()` fills missing
     `bandplans:` entries (codeplug countries and their regions) from the data file only (not
     CEPT, otherwise those would read as edits). Every value that differs from the data file
     is warned about on load (GUI) and at CLI start. The out-of-band check (RX-only) uses the
     codeplug's home plan, not the repeater's country: a cross-border repeater outside the home
     allocation stays RX-only. Repeater source cleaning (`repeaters.frequency_in_amateur_band`)
     uses the repeater's own country, from the shipped data only.

402. **Geometric radio horizon accepts absolute heights below sea level.** Gate 1 of the
     candidate planning and the path-loss short cut pass absolute heights (ground + antenna).
     The zone "Leipzig-200" has support cells below 0 m (open-pit mines), so every candidate
     failed to plan with "Antenna heights must not be negative" and was skipped by the Rust
     prewarm. Rust's path loss even returned NaN, so it never rejected. Now
     `geometric_radio_horizon_distance_m()` (Python and Rust alike) lowers the reference
     sphere to the lower endpoint when one is negative. Both heights grow and the horizon gets
     longer, so a rejection beyond it stays conservative. Values with both heights >= 0 are
     unchanged, so there is no algorithm-version bump.

403. **VR-N76 drops the CALL/APRS zone while geo/DOK/Distrikt zones exist.** One real config
     needed 8 zones (5 geo zones, CALL/APRS, PMR446, Freenet), but the radio holds 6, and
     `_check_device_limits()` refused, correctly. Owner chose to drop the CALL/APRS zone and
     not to merge the license-free zones: geo/DOK/Distrikt zones already carry the calling
     channels, and APRS is the radio's fixed slot 32 in every zone. This is a model capability
     (`VgcModel.call_aprs_zone = False`, read with getattr), not a manufacturer branch. Without
     any geo/DOK/Distrikt zone the CALL/APRS zone stays, so the calling channels never vanish.
     This is not truncation: anything still over the limit is still refused.

404. **Zone content as a per-zone property of geo/OV/Distrikt zones.** Owner: repeaters and
     calling/OV channels in one zone (default for large-zone devices and global zones), in
     two separate zones (VR-N76 default), repeaters only, or calling/OV only. The setting is
     stored as name -> value mappings (`geo_zone_contents`, `dok_zone_contents`,
     `dok_distrikt_zone_contents`), not inside a geo entry. Reasons: OV/Distrikt zones are
     plain string lists, and a codeplug must be able to set a value for global zones it
     inherits or includes, the same way roaming/scan selections already work. This also
     means `ZoneContentEditor` sits beside the zones override, like the roaming selection.
     Copying global zones into a codeplug therefore does not freeze the global value as the
     codeplug's own. Owner rule for adopting a global zone: take the global value, but if
     the device's default differs from the global default, the device's default wins
     (`resolve_zone_content()`). The global values reach `generate_zones()` as `global_*`
     keys, so the rule needs the resolved model and nothing in config.py. - **Geo zones:** "separate" builds through `_build_geo_zones()` twice, once with the
     repeater pool (OV channels removed) and no calling channels, so that part keeps full
     capacity, and once with the OV pool plus the calling channels. Splitting and
     truncation behave as before. - **OV/Distrikt zones:** groups are split before packing, so for Distrikte only the
     repeater part is ever split by mode/network. - **The calling half:** its name gets "." in front, so it survives truncation to short
     device names, and it carries no roaming or talkgroup flags. - **Device limits:** the hard zone-limit check counts the generated zones, so a
     separate zone counts twice.

405. **The calling/OV half of a split zone sits directly after its repeater zone.** Owner
     request: with plain name sorting, all "." halves ended up together after every repeater
     zone. `GeneratedZone.content_key` (the configured zone) and `calls_part` let
     `_place_calls_zones()` move each half to just after the last piece of its repeater zone.
     For that, geo zones are now built with one `_build_geo_zones()` call per (entry, part),
     so each zone knows its entry. A half whose repeater part came out empty stays at the end
     of its zone kind.

406. **"Sort by distance" survives the final per-zone sort.** `generate_zones()` re-sorts
     every zone's channels by name at the end, with OV and calling channels moved to the
     back. That silently undid a single-point geo zone's distance order from
     `_zone_channel_sort_key()`, in combined and separate zones alike: owner saw DB0ANN first
     in Bayreuth. Such zones now carry `GeneratedZone.keep_channel_order`, and the final pass
     keeps their order: repeaters nearest first, then OV channels nearest first, then the
     calling channels.

407. **Per-codeplug geo zone channel counts use `GeneratedZone.content_key`.** The old
     count re-derived one expected zone name per entry. It therefore missed size-split
     pieces, the "." half of a separate zone, and deduplicated names, and showed 0 or "-".
     Counts now group the generated zones by their configured zone. The value is (channels
     per repeater zone, channels per calling/OV zone); owner: a split zone shows each number.
     The "Kanäle" cell distinguishes four states: not computed, computing (panel
     `build_started`), result, and stale. A result is stale when the entry differs from its
     snapshot taken at the build.

408. **Zone names lose their middle, not their end, when too long.** Owner request after a
     VR-N76 (10 characters) showed "+BAYREUTH-" and ".+BAYREUTH": the "-200" and the
     difference between a zone and its calling/OV half were gone. `sanitize_zone_name()`
     (`sanitize_channel_name(..., keep_ends=True)`) keeps the start and the end and marks
     the gap with "~" ("+BAYR~-200"), stripping a marker at the gap so a re-shortened name
     never gets two. All final zone/zone-list names use it. Channel names keep cutting at the
     end because the callsign at their start is what identifies them. The intermediate
     country-split spec name in `_resolve_geo_zone_by_country()` stays plain, because
     `_build_geo_zones()` recovers the split suffix by exact prefix match against it.
     `sanitize_channel_name()` now reduces accents to ASCII via `brandmeister.ascii_safe_name()`
     first (as OV labels already did). Before, the allowed-character filter dropped them, so
     "NÜRNBERG" became "NRNBERG".

409. **Geo zone table order: drag grip and header sort change the list itself.** Column 0
     holds a "⠿" grip, the only drag-enabled cell. `_RowDragTable` takes the drop over,
     because Qt's own InternalMove in a QTableWidget moves items and loses cell widgets such
     as the mode combo. Clicking the Name or Kanäle header sorts the entries list
     (ascending, then descending). This is no view-only sort: the order is saved like a
     drag would save it. Kanäle sorts only once every zone has a count (the total over all
     split pieces and calling/OV halves).

410. **VR-N76 compact names (`compact_names`), applied only to the device output.** Owner
     request: - No type marker in front of zone and channel names. - OV and calling channels on 2m end in the last three digits of their frequency
     ("B05BAYR287", "CALL 2M500"). - The halves of a "separate" zone end in R (repeaters) or S (simplex) instead of the
     "." in front.

     Zone names are not changed in `codeplug.zones`. Statistics, the map, the GUI channel
     counts and limit advice tell zone kinds apart by their marker prefix. Instead
     `vgc.Vgc.build_codeplug()` renders its files from a shallow copy with
     `codeplug.compact_zones()`. That function shortens from `GeneratedZone.full_name` (the
     unshortened name), so the dropped marker frees a real character. It then dedupes.
     `GeneratedZone.repeaters_part` marks the R half (geo:
     `_build_geo_zones_by_content()`, OV/Distrikt: `_ContentGroups.split_repeater_keys`).
     Channel names carry no logic, so `_simplex_channel_name()` builds them compact right
     away.

411. **Repeater sources go through one registry (`repeater_sources.py`).** Before, the three
     sources were wired by hand in about ten places, including two copies of the fetch code
     in `build_country_repeaters()`/`compare_country_channels()` and three copies of the
     cache-status helper. Adding the planned sources (ÖVSV, USKA, DF6AX, EchoLink,
     FM-Funknetz) would have multiplied that. The single source priority list became a
     per-field-group rank, so a national list can win for tones and status while radioid.net
     keeps winning for the color code. The existing three sources keep their old relative
     order in every field group and the old registry order. A synthetic before/after run of
     both fusion and comparison produced identical output. radioid.net's own conflicts (offset
     fix, BrandMeister differences) moved into `RadioidSource.fetch()` as generic
     `SourceFetch.conflicts`.

412. **Primary and enrich sources; QRT is dropped.** The new sources split in two kinds.
     National lists (ÖVSV, USKA, DL3EL) give full channels. EchoLink, FM-Funknetz and
     DF6AX's network data only know the output frequency (or a node), tones and online
     state. Letting them vote would make a node without input frequency look like a
     frequency conflict. Clustering them at the wide comparison tolerance would put
     EchoLink's FM tone on the site's DMR channel 0.2 MHz away. So enrich sources join only
     at exact output frequency, never decide frequency/color code/modes, and their tone is
     the last fallback. A group known only to enrich sources is no channel. Owner decision:
     a repeater any source reports as QRT or planned gets no channel ("qrt weglassen"), even
     when another source still lists it; the comparison shows it as a `status` conflict.

413. **National lists rank first, except for the color code; same-source status is
     lenient.** ÖVSV and USKA are maintained by the clubs that coordinate the repeaters, so
     they win frequency, tone, location and status (rank 5, before radioid.net's 10). The
     DMR color code stays with radioid.net/BrandMeister (national 15), which reads it from the
     running repeater. ÖVSV keeps a "historic" row next to the active row of the same
     channel; within one source the most active status wins (`_dedupe_source_repeaters()`),
     otherwise the old row would drop a live channel. Across sources, QRT still wins (#412).
     The parsers live in their own modules without importing `repeater_sources.py`; the
     source classes import them lazily, so neither import order can cycle.

414. **DF6AX is two sources on one file.** Its `relais.json` mixes the DL3EL list's FM
     channels (input frequency, tone - real channels) with dashboard data (BrandMeister,
     DMR+, FM-Funknetz, EchoLink, D-Star). One source would have to be either primary (then
     a dashboard's DMR-only relay at an output frequency would vote and make channels) or
     enrich (then the DL3EL channels would be lost). So `dl3el` (primary) and `df6ax`
     (enrich) share `cache_name`; only `dl3el` owns the cache, so the cache dialog and the
     connectivity check show it once. DL3EL ranks after radioid.net for frequencies (15 vs
     10: radioid reads the running DMR repeater) but first for tones. FM-Funknetz and
     EchoLink are placed on the FM channel only when DL3EL lists exactly one; with several
     they stay at the relay's main output frequency instead of guessing. A "D114"-style DCS
     code is never read as a CTCSS tone (`repeaters.parse_ctcss()`).

415. **EchoLink and FM-Funknetz: enrich only, tone for both directions, 4-hour cache.** Both
     list nodes logged in now with only an output frequency, often hotspots. As enrich
     sources (#412) they can't create channels or a wrong input frequency. Owner decision:
     their tone is applied to uplink and downlink. The cache lasts 4 hours (not 24) because
     "online now" goes stale fast; a failed download still falls back to the stale file.
     EchoLink's `nearby` ends in a US state for US nodes ("CA" would read as Canada), so the
     country comes from the callsign prefix first. FM-Funknetz has no API; the HTML page is
     parsed with the stdlib `HTMLParser` and only the station buttons' attributes are cached.

416. **Repeater sources are on unless switched off.** `repeater_sources:` stores a flag per
     key, and a missing key means on, so a source added later is used by existing configs
     without a migration - the goal is good results without a RepeaterBook token. Turning a
     source off removes it from generation, preview and comparison, but not from cache
     management: its cache files stay visible and deletable.

417. **QRT by majority (supersedes the "any source says QRT" part of #412).** Owner
     request: with HearHam's 3,400 "not operational" entries, one stale vote dropped many
     live repeaters. Every source that states a status votes; a dashboard seeing the node
     online votes "active"; a plain listing does not vote, because radioid.net and
     RepeaterBook keep dead repeaters listed. "Off" needs strictly more votes than "active",
     and vice versa; a tie goes to the best status-ranked voter, so a national list beats
     HearHam. ukrepeater.net lists only licensed repeaters and has no status column, so each
     row is an "active" vote. Status conflicts are "medium" with a majority and "critical"
     on a tie.

418. **Five more sources; ranks and limits.** SRAL and ukrepeater.net are national lists
     (rank 5 like ÖVSV/USKA). przemienniki.net ranks 25 (curated, but for the UK, Sweden and
     Finland largely a partner copy), HearHam 35 (crowd-sourced like RepeaterBook, less
     reviewed), Open Repeater 40 (young, format only known from its documentation). Open
     Repeater allows 30 requests per key and day, so it is fetched per country and cached
     for the general cache age, never per zone or search. Every codeplug gets a
     `SOURCES.txt` with the attribution of the sources whose data it holds - ÖVSV's CC BY 4.0
     and SRAL's non-commercial terms ask for that when data is passed on.

419. **PDF follows the codeplug zone order.** Owner request. The handbook used to show all
     map zones (geo/DOK/district) first and then every other zone in one table section, so
     its order differed from the radio. It now walks `all_groups` (codeplug.zones order):
     map zones keep their own map+table pages, consecutive zones without a map share
     chained table pages at their place, and "Kanäle ohne Kartendarstellung" stays last.

420. **Source comparison table is model/view, no auto-sizing.** Toggling a filter with tens
     of thousands of channels froze the GUI (one QTableWidgetItem per cell plus
     resizeRows/ColumnsToContents over every row). It now uses a QAbstractTableModel; columns
     0-3 are sized from the longest strings, rows from the line count of Details/Warnungen,
     and word wrap is off (overlong lines elided, tooltip has the full text). Do not switch
     back to ResizeToContents or word wrap - both measure every row through the view.

421. **Source comparison: unchecked means hidden.** With the "Alle aus" buttons, "none
     checked = no filter" showed a full table under empty checkboxes. Now no source checked
     shows nothing and no conflict type checked shows no conflicted channel; channels without
     a conflict have no type and pass the type filter. The "Alle Kanäle" entry drops its
     "of all conflicts" share, which exceeded 100% there.

422. **Source comparison rows wrap again (amends #420).** Elided details hid the text the
     tab exists to show. Word wrap is back on; row heights come from a character-count
     estimate per column width (`_update_row_heights()`, rerun on column resize), still
     without Qt measuring every row. "Quellen" is capped at 260 px and wraps too.

423. **Comparison detail shows the real merge.** The detail window does not imitate the
     merge rules: `repeaters.resolve_comparison()` runs `_resolve_group()` on the clicked
     group, which is valid because comparison and merge share `_cluster_by_source()`. Manual
     channels and the codeplug's band/mode/zone filters apply later; the window says so.

424. **GUI background work uses the edited config, not a file.** Workers called
     `CpgenConfig.load()` without a path, i.e. the default file, while the user edited a
     config saved elsewhere - the source comparison showed only that old file's countries.
     `MainWindow` registers `collect()`; `_load_active_config()` builds `from_dict()` from it
     on the GUI thread. collect() reads widgets, so workers snapshot it in `__init__` (GUI
     thread), and a call from another thread gets the last snapshot. Generation itself still
     runs from the saved file, as before.

425. **Mode conflicts only without overlap, severity low.** Many lists carry one mode only
     (radioid.net DMR, DL3EL FM), so a subset (DMR vs. DMR+FM) is normal and not flagged. Only
     voting sources whose mode sets are disjoint raise a `modes` conflict. It is "low" because
     `_resolve_group()` unions the modes: a wrong mode adds a channel, it never drops one.
     `comparison_version` 4 recomputes cached comparisons.

426. **One BrandMeister cluster fetch for all codeplug tabs.** Every RoamingZonesEditor
     started its own `BrandmeisterClusterFetchWorker`: while the tabs were prebuilt that parsed
     the same cached cluster list once per tab, in threads competing with the GUI thread for
     the GIL, and (since #424) collected the whole GUI config once per tab. `_SharedClusterFetch`
     runs one fetch and hands its result to every editor; "Neu laden" still refetches.

427. **Locator conflicts: own coordinates only.** Sources reporting their own locator (USKA,
     SRAL, ukrepeater.net, przemienniki.net, DF6AX) wrote it upper case, so "JO50NW" differed
     from computed "JO50nw"; `normalize_locator()` fixes the spelling. A `locator` conflict
     (low) compares a locator with the same source's coordinates; only a source without
     coordinates is compared with the coordinates the merge keeps. Comparing with another
     source's coordinates would flag plain position differences of a few hundred metres that
     cross a subsquare border. `comparison_version` 5.

428. **A live online sighting wins a status tie (amends #417).** DM0BT: FM-Funknetz saw it
     online, HearHam lists it inactive, the other sources only list it - 1:1, and the tie went
     to HearHam (rank 35) over the enrich-only dashboard (rank 90), dropping a working
     repeater. A dashboard sighting is at most hours old, a list's QRT entry can be years
     stale, so on a tie an online sighting now decides "active". Majorities are unchanged.

429. **Missing inputs from the band plan, only when unambiguous.** Owner: fill a source's
     missing input (tx == rx) from the band plan, and "wenn nicht eindeutig bestimmbar, dann
     leer lassen, nicht raten". `repeater_shifts` in `data/bandplans.yaml` lists output ranges
     with their shift, each cited: IARU R1 2 m RV48-RV63, DARC 70 cm 05/2025 for Germany
     (three -7.6 MHz blocks, 439.8125-439.9875 at -9.4 MHz). `Bandplan.repeater_input()` returns
     a value only if exactly one shift applies; `complete_missing_inputs()` runs in
     `_fetch_sources()` for every source and skips a country missing from the data (no
     region fallback). 70 cm stays Germany-only: other Region 1 countries use other shifts
     (e.g. 1.6 MHz). The shifts are not copied into the config's `bandplans:` - source
     cleaning always uses the shipped plan, so a copy there would do nothing.

430. **ircDDB as a source: no status vote, traffic means online.** Owner asked for ircDDB.
     `status.ircddb.net/rptr-xml.php` is the only machine-readable list with frequencies
     (the gateway JSON has none); keyless, no stated terms, so cpgen uses its generic user
     agent and the 24-hour single-file cache. It holds only active="yes" modules, so
     "active" would be a vote from every entry, not information - none is cast. `lastact`
     is the last D-Star traffic, not reachability (130 of 608 entries over 30 days quiet),
     so only traffic within 24 hours of the download sets `online`. Input = `qrg` + `shift`
     (verified DB0AFZ 439.475 -7.6, GB3BZ 430.85 +7.6). The module letter is dropped from
     the callsign (other lists omit it; it is not reliably the band - DB0BA A is 70 cm) and
     kept in the provenance id. Rank 38: after HearHam (35), sysop-registered without
     review, but taken from the live gateway configuration, so ahead of Open Repeater (40).

431. **"Daten korrigieren": only routes the sources publish.** Owner: a button per source
     column that opens the source's page or an email draft. Each route was read from the
     source's own site on 2026-12-21: DL3EL <relais@beiderwieden.de> (its "Fehler melden"
     mailto, whose alt:/neu: body every mailed source reuses), DF6AX <frank@df6ax.de> (imprint),
     ÖVSV <ukw@oevsv.at> (the ticket form needs an ÖVSV login), USKA <qrg@uska.ch>,
     repeatermap.de new_repeater.php, RepeaterBook ROW details.php?state_id=`<ISO>`&ID=`<id>` (the
     US/Canada page needs a numeric state id the export lacks: contact form), BrandMeister
     ?page=device&id=, SRAL /station/`<id>`, ukrepeater.net my_repeater.php?callsign=,
     przemienniki.net the export's own `<link>` (its form keys on an id the export lacks),
     HearHam /repeaters/`<id>`/, FM-Funknetz ticket.fm-funknetz.de, Open Repeater
     <contributors@openrepeater.org> (whether the API id is its entry UUID is unverified).
     EchoLink and ircDDB have no route - the sysop's own software sets the data - so their
     button is disabled with that hint instead of pointing at a general webmaster address.

432. **Codeplug tab build: three load shortcuts that look redundant.** Profiled with the
     owner's 11-codeplug config (17 s of GUI-thread time under the profiler, now 6 s; the
     values of every tab unchanged): (1) `OverridableSection.load_local()` - set_enabled(True)
     pre-filled the editor with the global values, which set_values() then replaced, a
     second full load per override; (2) `_ZoneContentList.set_items()` returns early on an
     unchanged list - the zone-name refreshes fire about ten times per tab while loading,
     each rebuilding every combo box (3.6 s of QComboBox.addItem); (3) `CodeplugWidget(page)`
     is created inside its page - adding the finished tree reparented thousands of widgets.

433. **Correction reports state the fusion's reasons, never the sender's confirmation
     (amends #431).** Owner: mails with context, the presumably correct data and a gap for how
     the sender confirmed it, reasons pre-formulated from the fusion. `source_corrections.py`
     derives them only from what the comparison knows - agreeing sources, a better-ranked
     source, the band plan's unique repeater shift, a dashboard's online sighting; the
     confirmation stays a bracketed placeholder, since a report must not claim a check
     nobody made. Field rows, differences and text are one module, so the table, the mail
     and the fill-in help cannot disagree. Routes re-read on 2026-12-21: repeatermap.de
     `new_repeater.php?callsign=` (its per-entry `change_repeater.php?id=` id is not in the API
     data cpgen reads), RepeaterBook `repeaters/update2.php?state_id=&ID=` (login), form labels
     of repeatermap.de and przemienniki.net as the forms show them (tones named from the
     repeater's side, so our uplink is their "Receive"/"RX"). HearHam by mail to
     <contact@hearham.live> at the owner's request - its own correction route is a comment
     behind a login. Detail-window colors: fused values blue (green is the "Harmlos" color),
     a deviation in its conflict's color via `CONFLICT_ROWS`, a deviation without conflict white.

434. **HearHam back to its comment form; form comments via the clipboard (amends #433).**
     Owner reversed the mail route: open `hearham.com/repeaters/<id>/comment` and have the
     comment ready. A foreign web form cannot be pre-filled from the desktop app and HearHam
     offers no URL parameter for it, so every web-form correction copies the prepared
     comment to the clipboard before opening the page; the fill-in help says so.

435. **Operator identity for correction reports: the existing `callsign` plus two keys.**
     Owner: own callsign, name and email in the general settings, independent of codeplugs,
     for update mails to database operators. The top-level `callsign` already was that
     (API checks, "My Hotspots"), so it is reused, relabeled, instead of adding a second
     callsign; `operator_name`/`operator_email` are new and only written when set. They go
     only into the mail drafts and form comments the user sends themselves
     (`source_corrections.Sender`); the User-Agent stays fixed - an installation's own
     identity is never sent to an API. A missing part stays a bracketed placeholder. Read
     live from the editor (`_load_active_config()`), so an unsaved edit already applies.

436. **Per-codeplug conflict list reuses ChannelComparisonTab.** Owner: the comparison of
     all channels of one generated codeplug, clickable with the same detail window. Instead
     of a second table, `ChannelComparisonTab(countries=, channel_keys=)` and
     `ChannelComparisonWorker(countries=)` restrict the existing tab and its cached
     comparison. The channel set comes from the run's view snapshot (`"repeaters"`:
     callsign, RX, country of every channel's repeater), not a rebuild, so the list matches
     the files on disk; a record matches by `comparison_channel_key()` (callsign, RX to the
     kHz). Older snapshots lack the key: the tab asks for a regeneration instead of guessing.

437. **No anonymous correction report (amends #435).** Owner: no report while callsign,
     name or email is unset; ask, store on the general page, then continue. `_ask_sender()`
     asks only for what is missing, requires all three (email with "@"), writes them through
     `_set_operator_store()` (registered by MainWindow, so the detail dialog needs no
     reference to it) into the "Allgemein" fields - unsaved like any edit - and cancel
     aborts the report. The bracketed placeholders of #435 remain only for text built
     outside this path.

438. **Codeplug conflicts in "Actions", not a tab (amends #436).** Owner: no separate tab -
     the conflicts belong on the "Actions" page. `_codeplug_conflicts_widget()` sits there in
     a vertical splitter below the device actions (VR-N76 Bluetooth, Hytera CPS), so both
     stay usable and resizable; without device actions it fills the page alone.

439. **Mode conflicts: a missing mode within what the source can list (supersedes the
     "disjoint only" rule of the mode-conflict entry).** Owner, DB0WMB (DL3EL FM, HearHam DMR,
     radioid DMR, repeatermap DMR+FM): HearHam must be corrected, radioid/BrandMeister not -
     a digital-only registry cannot know FM - and DL3EL not either, since cpgen reads only
     the analog FM part of its list (df6ax.py sets every record to FM). So
     `RepeaterSource.listed_modes` scopes a source (radioid DMR, ircDDB D-Star, DL3EL FM;
     DF6AX's network part resets it to None), and `_mode_conflicts()` flags every voting source
     missing a mode another source reports within that scope. The disjoint-only rule both
     missed HearHam (DMR is a subset of DMR+FM) and flagged radioid against DL3EL. The detail
     window and correction reports use the same scope (`source_corrections.agrees()`,
     `_mode_difference()`). Still "low": the merge unions all modes.

440. **FM at an FM+DMR repeater needs a tone.** Owner: "FM und DMR am gleichen Relais macht
     bei FM nur mit CTCSS Sinn" - without one every DMR burst opens the FM side. The rule
     lives once in `repeaters.fm_tone_gaps()` (sources listing FM without an uplink tone,
     scoped by `listed_modes`), used by the conflict (`_fm_tone_conflicts()`: "low" when
     another source has the tone the merge fills in, "medium" when none does - the FM
     channel then most likely cannot open the repeater), the detail window (the empty cell
     gets the conflict color) and the correction report (`_tone_difference()`). Limited to
     DMR as the owner stated it; other digital modes sharing an FM repeater are not covered.

441. **Disjoint modes at different frequencies are two repeaters.** Owner (DM0AX: radioid
     DMR 438.225/430.625, RepeaterBook FM 438.300/430.700, shown as frequency conflicts):
     "das ist kein konflikt, das sind tatsächlich 2 unterschiedliche Relais mit
     unterschiedlichen Modes". `repeaters._distinct_channels()` now keeps two same-callsign
     records apart when their modes don't overlap and their RX differ by more than
     `FREQUENCY_MATCH_TOLERANCE_MHZ` (and they aren't a swapped pair). `_cluster_bucket()`
     refuses a merge if ANY cross pair is distinct, so a third FM+DMR record can't bridge
     them. Same frequency with disjoint modes stays one channel - there a missing mode is a
     data gap reported by the mode-conflict rules (#438/#439). Shared by merge and
     comparison, so both now show two channels; comparison cache version 11.

442. **Source links in the viewer's channel table reuse the correction routes.** Owner:
     "Die Channeltabelle hübsch machen und Links zu den Datenquellen ergänzen".
     `repeater_sources.record_links()` takes each source's `correction()` URL when it is a web
     page (for most sources the record's own entry), else the source's homepage - no second
     set of per-record URLs, and none guessed (#431). The links are written into
     `view-snapshot.json` (`channel_sources`) at generation time, because the viewer shows a
     past run's files and must not rebuild a codeplug to find them; older output simply has
     no "Quellen" column. The channel-name column is found by content (names known to the
     snapshot), since every format names it differently (CPSProgrammer: "callsign"). The CSV
     reader now detects ";" - the CPSProgrammer files (Hytera, VGC) were shown as one column.

443. **The comparison shows what a source lists, not what cpgen corrected it to.** Owner
     (DB0PEG: radioid's reversed offset, TX 446.5375 corrected to 431.3375 on import): "der
     unten dargestellte Konflikt ist oben nicht sichtbar, weil oben schon die korrigierten
     daten stehen". `Repeater.listed` keeps the raw value the importer replaced;
     `source_corrections.listed_text()` puts it in the detail window's cell (conflict
     color, tooltip with the corrected value) and in the correction report, with the
     band-plan reason. The merge and the codeplug still use the corrected value.

444. **radioid.net and BrandMeister are two sources.** Before, BrandMeister's device registry
     only enriched radioid.net's records (coordinates, network tag, a private radioid-vs-BM
     diff). Now `BrandmeisterSource` lists the registry's repeaters as records of their own,
     and the normal merge and comparison join them. Owner decisions: only devices seen in
     the last 30 days (`brandmeister.REPEATER_LISTED_WINDOW`); ranks BrandMeister 8 (data
     from the running repeater), radioid.net 10; a repeater BrandMeister knows but radioid.net
     does not is a critical conflict ("Relais, die brandmeister kennt, aber radioid nicht, ist
     ein kritischer konflikt") - `RepeaterSource.expected_in`. Such a repeater still becomes a
     channel like any other single-source record. Repeaters are told from hotspots by the
     6-digit id, not by the "MMDVM Host" link name many real repeaters use too: in the German
     registry all 307 six-digit devices were radioid.net repeaters and none of the 1901
     seven/nine-digit ones. The BrandMeister network tag and `online` still need a link
     within 24 h of the registry fetch (`device_actively_connected()`). radioid.net records
     carry no coordinates any more; BrandMeister's or the city estimate supply them.

445. **An out-of-band TX that the offset sign fixes is "medium", from any source.** Owner
     (DB0AWI, HearHam TX 446.0000 at RX 438.4000 reported as "auch mit umgekehrtem
     Offset-Vorzeichen nicht behebbar"): "ist das mit umgekehrtem vorzeichen wirklich nicht
     behebbar?" - it was: 438.4 - 7.6 = 430.8. The check assumed every source had been
     sign-fixed on import, which only radioid is. `_compare_group()` now tests the reversal
     (`rx_tx_fixing_offset_sign()`, formerly `_radioid_rx_tx()`) and reports a medium
     `tx_offset_sign`; only a TX out of band both ways stays critical `tx_out_of_band`.
     `offset_sign_error_tx()` gives the correction report the same reason for every source.

446. **The offset-sign fix runs on import for every source.** Owner, after #445: "haben wir
     das problem noch an anderer stelle?" - yes: only radioid was fixed on import, so a
     HearHam/RepeaterBook/... record with a reversed offset reached the merge as listed; as
     the only or deciding source it gave an out-of-band TX, which the codeplug's safety net
     then turned into an RX-only channel. `repeaters.fix_offset_sign()` now runs in
     `_fetch_sources()` for every source (shared by merge and comparison), keeps the raw
     values in `Repeater.listed` and adds the "medium" `tx_offset_sign` conflict. The
     radioid-only fix in `_from_radioid()`/`RadioidSource.fetch()` and #445's separate
     comparison branch are gone; `tx_out_of_band` (critical) is left for a TX out of band
     either way.

447. **The band-edge check covers the whole channel, not just its center.** Owner: "eine fm
     frequenz mit mittenfrequenz auf der bandgrenze ist zur hälfte ausserhalb des bandes.
     mittenfrequenz plus minus halbe bandbreite muss im band sein". `BandPlan.in_amateur_band()`
     takes `bandwidth_khz`; center +- half of it must lie inside the allocation.
     `repeaters.channel_bandwidth_khz()` gives 25 kHz for a wide analog channel, else 12.5 kHz
     (narrower digital modes fit inside). Used by the codeplug's RX-only safety net, the
     offset-sign fix and the comparison's `tx_out_of_band`. E.g. TX 440.0000 or 430.0000 in
     Germany (430-440) now counts as out of band; 439.9875 narrow still fits.

448. **Comparison filter by error source, apart from the listing filter.** Owner: "Hier auch
     die quelle des fehlers selektierbar machen" - "die vorhandene zeile ist die datenquelle,
     in der das relais drinstehen muss". The existing row is renamed "Gelistet in:"; a new
     "Fehlerquelle:" row keeps a channel when one of its conflicts (of a checked type) is
     caused by a checked source. Attribution (`source_corrections.conflict_fault_sources()`):
     a rule that knows the culprit names it (`ChannelConflict.sources`: missing_listing ->
     the source lacking the entry, tx_out_of_band/tx_offset_sign -> the listing source);
     otherwise the sources whose correction report changes a row the conflict concerns
     (`CONFLICT_ROWS`), else any record disagreeing there - the same logic that drives the
     "Daten korrigieren" mail, so the filter and the report never disagree. Cached per
     comparison in the tab; computed only while the row filters something.

449. **Detail-window cells are colored by fault attribution, not by deviation.** Owner
     (ES3DMR: BrandMeister and radioid list TX 431.2, outside Estonia's 432-438, but their
     cells stayed blue because the merged value is the same): "brandmeister sollte hier auch
     rot sein. radioid auch. haben wir das noch an anderer stelle?" - a cell now gets a
     conflict color exactly when `source_corrections.fault_cells()` blames that source for
     a conflict in that row, the same `conflict_fault_sources()` the "Fehlerquelle" filter
     uses (now per source with the rows at fault). The second place was the correction
     report: `differences()` only listed deviations from the merged channel, so a conflict
     blamed on a source with the merged value (ChannelConflict.sources) went unreported; it
     is now added with "[bitte prüfen]" and the conflict text as reason. `tx_offset_sign`
     concerns only the TX row now.

450. **The access tone is decided by majority, ties by enrich confirmation, RX tone only
     with its TX tone.** Owner, on DB0ET (DL3EL 88.5 Hz against RepeaterBook and EchoLink
     67.0, result TX 88.5 / RX 67.0 under a "Mehrheitsentscheid" label): asked whether that
     is sensible, then agreed to change it. Before, `_resolve_group()` took the best
     tone-ranked source with a tone (no majority at all), and the RX tone separately - so
     one channel could mix two sources' tones. `_tone_decision()` (shared by the merge and
     `_ctcss_conflicts()`): majority of the voting sources; a tie goes to the value an
     enrich source confirms (EchoLink/FM-Funknetz/DF6AX: the sysop's node settings or a live
     dashboard - like the status tie rule for "online seen"), only then to the best rank
     ("critical"); only enrich sources: the best of them. The RX tone comes only from a
     source whose TX tone is the chosen one.

451. **ircDDB checks D-Star as a hint only, with its own "last seen" history.** Owner:
     "können wir mit ircddb prüfen, ob d-star eine sinnvolle betriebsart ist, ohne dass
     kurzfristig offline befindliche Relais rausfliegen?" The list only holds currently
     active modules, so `IrcddbSource.raw()` folds every new download into
     `cache_dir/ircddb/seen.json` (`ircddb.update_seen()`: base callsign -> last seen).
     `_compare_group()` asks every `confirms_mode` source (`unconfirmed_mode()`): a group
     whose sources list D-Star, without an ircDDB record, gets a "low" `modes` conflict
     blamed on those sources when ircDDB has not seen the callsign for 30 days
     (`ircddb.STALE_AFTER`) or never. Silent while cpgen's own history is younger than 30
     days and for countries without any ircDDB repeater (Japan's D-Star runs outside it).
     "Harmlos", not more: many D-Star repeaters run without ircDDB (DCS/XLX, QuadNet, no
     gateway). The merge and the codeplug are unaffected - the mode stays.

452. **ircDDB is a network (D-Star), like EchoLink for FM.** Owner: "ircDDB als Netz
     führen". `NETWORK_MODES["ircDDB"] = "D-Star"`; every ircDDB record carries it (the list
     holds only registered modules), and "ircDDB" in a source's free-text network field is
     recognized (`NETWORK_KEYWORDS`). Today display only - no shipped radio does D-Star - but
     a future D-Star model gets an ircDDB-labeled channel the same way FM gets EchoLink.

453. **A 1750 Hz value in a tone field is a tone burst, kept apart from CTCSS.** Owner:
     "1750 ist kein sinnvoller ctcss. das ist tbst. ob ein relais tbst akzeptiert ist ein
     sinnvoller weiterer parameter. wenn in einer quelle bei ctcss der tbst drinsteht, dann
     unter tbst speichern und den ctcss leer lassen. das ist ein konflikt" (also "1750.0").
     `Repeater.tone_burst` (True/None) is new; `parse_ctcss()` returns `TONE_BURST_HZ` for
     1750 (+-1 Hz, any spelling) and `split_tone_burst()` in `_fetch_sources()` moves it there
     for every source, keeps the listed value in `Repeater.listed` and adds a "low"
     `tone_burst` conflict blamed on that source (CTCSS TX row). RepeaterBook's PL fields now
     go through `parse_ctcss()` too - before, its "1750" (95 German records in the owner's
     cache) became a 1750 Hz CTCSS tone in generated channels. The merge ORs `tone_burst`;
     the detail window shows it as row "1750 Hz (Tonruf)". Codeplug output does not use it yet.

454. **"Missing in the source" vs "never delivered by the source", taken from the data.**
     Owner: "in der tabelle unterscheiden zwischen in der quelle fehlenden werten und werten,
     die die quelle gar nicht liefern kann". `repeaters.provided_fields()` takes, per source
     and country, the Repeater attributes it fills for at least one record - from the data,
     not a hand-kept list per source that could drift from the parsers. Stored as
     `ChannelComparison.provided` (cached). The detail window shows "n. v." (grey) for a
     field the source never delivers, "–" for a gap in this record. The FM-without-subtone
     rule (`fm_tone_gaps()`) no longer blames a source delivering no tones at all: the
     repeatermap.de API cpgen uses has no tone fields (its website shows ctcss_rx/tx, 1750 Hz,
     DTMF, but `api/v1/repeaters.php` returns only call, mode, rx, tx, locator, lat/lon, qth,
     remarks, url), so it was flagged for something it cannot report (DM0BT).

455. **Wheel guard per widget, not app-wide; the source comparison skips unchanged countries.**
     Owner: "die ui ist unendlich zäh ... wechseln zwischen codeplugs und quellenvergleich
     dauert sekunden ... eigentlich alle umschaltungen zwischen tabs". Measured offscreen
     (`QTest.wheelEvent`, real config copy): a tab switch took 41 ms bare, 58 ms with the
     app-wide `_NestedScrollFilter`, but 3.3 s with that filter plus one busy Python thread -
     each of ~500 filter calls per switch waits for the GIL. `sys.setswitchinterval()` did not
     help reliably (Windows wait granularity). Now `_WheelGuardStyle` (a `QProxyStyle`)
     installs the same filter in `polish()` only on input fields, scroll-area viewports (via
     the scroll area: polish() can pass a stale wrapper for a C++-created viewport) and web
     views' render widgets: 0.5-0.7 s with a busy thread, identical wheel behavior in all
     tested cases. `ChannelComparisonTab` re-ran its worker on every show, which reloaded and
     deserialized every country's JSON (the busy thread itself) and rebuilt the table per
     country; the worker now gets the fingerprints already shown and skips those countries.
     Do not reintroduce an app-wide filter or a reload-on-show.

456. **The background planner runs in its own process.** Owner: "Hintergrundplaner in einen
     eigenen Prozess auslagern", after #455 showed that any busy Python thread in the GUI
     process makes every Qt callback wait for the GIL (0.5-0.8 s per tab switch remained).
     `radiohorizon_background` keeps all control state (enabled/paused/foreground, status, log)
     in the GUI process; only `_run_plan()` moved into a `multiprocessing` spawn child, which
     reports through `report(**status)`/`log()` callbacks over a pipe and forwards its
     stdout/stderr. Status from a superseded or cancelled plan is dropped, so a paused plan
     cannot overwrite "paused". One process per plan (not a persistent server): imports cost
     a few seconds, but a plan starts at most after 15 s of unchanged form, and a fresh
     process cannot leak state between configurations. The packaged app needs
     `multiprocessing.freeze_support()` in `config_gui.py`'s `__main__` block - do not remove it.

457. **Workers are never Qt children; running ones are kept alive centrally.** Owner reported
     the GUI dying with "QThread: Destroyed while thread '' is still running". Qt aborts the
     process when a running QThread is destroyed, and that happened in two ways: a worker
     parented to a widget died with it (main window torn down after `app.exec()` returned,
     `CodeplugsEditor._remove_tab()`'s `deleteLater()`), and a replaced, unparented worker
     lost its last Python reference. Reproduced offscreen (a replaced running plain QThread
     aborts with exit 127). `_LowPriorityThread` now ignores the parent and `_LIVE_WORKERS`
     keeps each started worker until its queued `finished` (released on the GUI thread, after
     `run()` returned). At exit, `main()` cancels and waits up to 5 s; a worker still stuck
     makes it leave via `os._exit()` after running the exit handlers, instead of crashing.
     Which worker ran in the reported case is unknown - the fix covers every worker.

458. **Local geo-zones can be moved to the global level per button.** Owner: "per button
     lokale geo-zonen auf globale ebene verschiebbar machen". "⇧ Nach global verschieben" in a
     codeplug's own geo-zone list moves the selected zones to "Zonen (global)" and selects them
     in that codeplug's "Globale Zonen zusätzlich übernehmen", so its generated zones stay the
     same. Codeplugs without their own zone set inherit all global zones, so they get the
     moved zones too - the confirmation lists them instead of silently changing them. A
     different global zone of the same name is overwritten, again only after the confirmation
     says so.

459. **FM-only devices skip Last Heard and heard-contact collection.** Owner: "Können wir das
     bei FM-Only-Codeplugs überspringen?" (a VR-N76 run resolved 3,207 DMR IDs). The geo-zone
     options "Statische TGs"/"Kontakte 90 T." stay saved when the GUI hides them for a device
     without DMR, so generation, preview and the background planner still ran them.
     `_build_geo_zones()` now clears both flags on the parsed spec when
     `codeplug.model_has_dmr(model)` is false - one place, read by all three callers. The saved
     entry is untouched, so switching back to a DMR device brings the options back.

460. **A callsign field is cut at its first space, for every source.** Owner: "das rufzeichen ist
     quatsch ... nach dem ersten leerzeichen abschneiden" (BrandMeister "DB0AFZ DARC HQ").
     BrandMeister's device callsign is free text: 363 of 2,955 repeater records in the live
     device list (2026-12-22) carry a place or label after a space; 6 German ones. Such a
     record matched no other source and raised "BrandMeister kennt das Relais, radioid nicht"
     (critical). `trim_callsign_text()` runs first among the import fixes in
     `_fetch_sources()` (the others key conflicts by callsign), keeps the listed text in
     `Repeater.listed` (shown in the detail window) and reports a harmless "callsign" conflict
     so the entry can be fixed at the source. Not handled: dash suffixes without a space
     ("HB9DM-2", "DB0WZ-DMR_BM") - some are real repeater designators, not junk.

461. **Closing the generation window cancels cooperatively and never blocks.** Owner:
     "codepluggenerierung hängt nach klick auf fenster schliessen". `GenerationDialog.reject()`
     called `QThread.terminate()` then an unbounded `wait()`. On Windows that kills the thread
     wherever it is - while it held the GIL, the GUI thread then waited for the GIL forever,
     and the generation's Rust worker kept running. Now `reject()` sets the worker's cancel
     flag (`cpgen.main(cancel_event=...)`, checked between codeplugs and passed into
     `build_codeplug_channels()`, which raises `ZoneCheckCancelled` mid-zone), kills the
     thread's Rust request (`kill_rust_processes_for_thread()`), disconnects the worker's
     signals so a late finish cannot re-open the closed dialog, and closes at once.
     `_LIVE_WORKERS` keeps the thread alive until it ends. Don't bring `terminate()` back.

462. **Map panel: per-zone channel table; "Ohne Geoposition" lists only data gaps.** Owner,
     after a codeplug with only LPD/PMR/CALL zones showed "3 Zonen" but an empty zone list and
     a map of grey dots: "alles umsetzen" (zone table, smaller map, grouped box, no
     license-free entries), and "die Karte nicht ganz ausblenden ... nur erheblich kleiner".
     `cpgen.map_zone_details()` is the one place that builds per-zone channel rows and the
     missing-position list, for both the live preview worker and the saved view snapshot.
     Channels in license-free ("_") and calling/CALL-APRS (".") zones are simplex and never
     have a position, so they are not data gaps and stay out of "Ohne Geoposition". Old
     snapshots with a flat "missing_geo_names" list still show it, ungrouped.

463. **Device property `separate_roaming_zones`; BrandMeister-cluster roaming only where it
     exists.** Owner: "Beim Hytera hängt Roaming immer an der Zone. Es gibt keine separaten
     Roamingzonen als Objekt ... GD77 hat auch keine Roamingzonen. Bei Geräten ohne separate
     Roamingzonen diesen Block ausblenden, und keine solchen Zonen erzeugen". Every model
     declares it (AnyTone True; Hytera, OpenGD77, VGC False). `cpgen._build_cluster_roaming_zones()` - the one place shared by generation and the live preview - returns no zones for such a
     device and says so in the log; the GUI hides the "BrandMeister-Cluster nach Land" block
     (`RoamingZonesEditor.set_separate_roaming_zones_supported()`). A saved cluster selection
     stays in the config, so switching back to AnyTone restores it. Hytera's zone-attached
     roaming (roaming-flagged geo/DOK/Distrikt zones -> RoamList.csv) is unaffected.

464. **A taken-over global zone keeps its global DMR-/GPS-roaming setting, shown read-only.**
     Owner: "wenn eine Zone von global übernommen wird, dann die DMR- und GPS-Roamingzonen-
     einstellungen der globalen Zonen anzeigen, aber nicht editierbar machen" (supersedes the
     per-codeplug switch added just before). `config._add_included_global_zones()` replaces an
     imported zone's membership in the codeplug's `roaming_*`/`gps_roaming_*` lists with the
     global block's; a same-named local zone is not imported and keeps its local setting. The
     GUI shows those entries greyed with the global state (`_RoamingNameChecklist.set_locked()`)
     and never saves them locally. Scan lists of taken-over zones stay a per-codeplug choice.

465. **Last Heard/RadioID warm-up runs in parallel with the Radio Horizon pass.** Owner: "Last
     Heard für alle Codeplugs vor der langen Radiohorizont-Berechnung, RadioID-Auflösung auch",
     then "geht statt vorher auch parallel?". The warm-up is network-bound (paced BrandMeister/
     radioid.net requests), the Radio Horizon pass CPU-bound, so a second thread in the planner
     process does the warm-up: codeplugs whose zones are all cached first (built under
     `radiohorizon_zones.cached_only()`, which raises `ZoneNotCached` - a `ZoneCheckCancelled`
     subclass, so every caller already stops quietly - instead of computing), then each codeplug
     the main pass finishes. Owner: codeplugs that do not build are skipped and the others go on;
     an exception in one codeplug's build no longer ends the whole plan.

466. **Heard contacts are trimmed to the device budget, not dropped.** Owner: "C bauen" after
     a PD985 run collected 8078 DMR IDs (360 TG-wide Last Heard queries) and then, over the
     1024-entry contact memory, discarded every heard contact. `cpgen.heard_contact_budget()`:
     model.max_contacts minus manual contacts minus the always-written talkgroups (manual, 8/9,
     the repeaters' static ones) - talkgroups keep priority, as before. IDs are ranked (heard
     through the zones' own repeaters first, then most often heard) and resolved via
     radioid.net in that order only until the budget is filled, so the rest costs no lookup.
     `cpgen.add_heard_contacts()` is the one path for generation, preview and background
     warm-up; a log line explains where the many IDs come from (TG-wide queries).

467. **Imported global zones use the global coverage setting.** Owner: the "Funkabdeckung
     außerhalb der Zonengrenzen" switch of "Zonen (global)" had no effect on global zones
     imported into a codeplug. A local zones block always carries explicit
     `coverage_for_*`/`coverage_min_quality_percent` values, which won for every zone.
     `config._add_included_global_zones()` now records the global on/off and minimum
     quality per imported zone (`included_global_coverage`), and
     `config.zone_coverage_quality()` is the one lookup both `cpgen.build_codeplug_channels()`
     and the background planner use - same owner rule as the roaming setting (#463/#464).
     Zone contents already fall back to the global value; scan lists stay per codeplug.

468. **Map repeater labels stay next to their marker or are left out.** Owner: on a dense
     geo-zone map the channel names seemed to come from all known repeaters, not the ones in
     the zones. The greedy placement in `_build_map_html()` pushed a label up to 120 px off
     its marker, far outside the zone. Now a label tries at most two rows away and never
     covers another label; one that finds no free spot is left out (the hover tooltip stays).
     Labels are placed again on every zoom, so zooming in shows more names.

469. **No SingleShotConnection on a signal emitted from a worker thread.** The GUI hung at
     start while prebuilding codeplug tabs. py-spy: the GUI thread (holding the GIL) waited
     for Qt's signal-slot lock in `connectImpl`; a finishing worker thread held that lock in
     `removeConnection` (the single-shot connection on `QThread::finished` removes itself)
     and waited for the GIL in PySide's disconnect hook. `_LowPriorityThread.start()` now
     connects `finished` normally, once per worker.

470. **Codeplug tabs build less up front.** Owner asked to speed up preparing the tabs
     (~0.4 s each, measured). Two changes, ~35 % less per tab: `_CollapsibleGroupBox` creates
     its content widget (`body`) at construction and callers lay out into it - moving a
     finished layout into a new content widget on the first fold reparented every child, and
     most sections start folded. `DokZonesEditor` builds its ~1000 Ortsverband entries only
     when first shown; until then the individual DOK selection is a plain set. Sharing the
     entries between tabs is not possible (a Qt item/widget has one owner); the catalog data
     behind them was already shared (`_dok_catalog()`). The per-codeplug zones editor stays
     eager: its zone names feed the roaming lists, map and values.

471. **The background planner remembers what it finished today.** Owner: a zone of a later
     codeplug was computed in the foreground although the background had been "idle", and
     the progress stayed at 0 for long. Every replan (each form edit, the end of each
     foreground job) rebuilt all codeplugs from the first one, so later codeplugs were rarely
     reached. The state file now keeps the finished (zone, parameters) units of the current
     day; a codeplug whose units are all in it is skipped (its Last Heard warm-up comes from
     the cached-first pass), and progress starts from them. Same day only, because repeater
     data - part of the cache key - changes daily. Geo units include a hash of the zone
     definition, so a reshaped zone with the same name is computed again. Zone-done marking
     now matches by zone name (units of one codeplug can differ in quality since #467).
     Also: a plan request shows "running" immediately, unpausing during foreground work shows
     "wartet", and progress reports carry "running" - Start no longer looked dead.

472. **Only sources with an input decide the input; coverage extras follow route pieces.**
     Owner-approved. (1) `_resolve_group()` took TX from the frequency-ranked source even when
     that source listed no input (TX == RX), so a lower-ranked source's real input was lost
     and a duplex repeater became a simplex channel. `_resolved_input()` now prefers a listed
     input, then a band-plan-filled one, then none; among equals the frequency ranking
     decides. A missing input next to a listed one is a "low" conflict, not a TX
     disagreement; no input anywhere is a "low" conflict (the channel is simplex - right for
     a real simplex repeater, so not higher). (2) The coverage check's outside repeaters of a
     route were added to every split piece and not counted when deciding the split, so
     pieces overflowed; with "split by country first" they were dropped. They now count in
     the split decision and each goes to the nearest piece (`_extras_by_piece()`), and the
     by-country path includes them.

473. **The New Codeplug Wizard no longer asks for API keys.** Supersedes #358. Owner: enough
     sources work without a key (radioid.net, BrandMeister, the national lists, HearHam,
     ...), and a beginner does not know what an API key is. The mandatory token page blocked
     a first start until two manually issued tokens had arrived. Keys are added later in the
     "Allgemein" tab; the README explains them. `_WizardTokensPage` and its strings were
     removed.

474. **With "one zone per country", each country's zone is checked against its own country
     only.** Owner-approved. The CEPT legality filter in `_build_geo_zones()` ran before the
     final per-country split and checked every channel against every country the piece
     covered, so e.g. on a route Hamburg → Copenhagen all German 70 cm repeaters (inputs
     431.0-431.8 MHz, Denmark allows 432-438 MHz) were dropped and "+NORD DL" vanished. With
     `final_country_split` a channel is now checked against its repeater's own country - the
     zone it lands in is used only there. The combined default keeps the all-countries check
     (that zone is used everywhere); `split_by_country` pieces were single-country already.

475. **The background Last Heard/RadioID warm-up runs once per codeplug and day, and the bar
     says when only it is left.** The owner saw the bar at 100 % while the log kept printing
     zone warnings (e.g. "125 zones > 68") and Last Heard lines. The bar counts only Radio
     Horizon units, which fill at once on a replan; the warm-up then rebuilt every codeplug
     from cache (repeating all build warnings) and re-read Last Heard, on every load/save
     replan. Now the warmer skips, before building, a codeplug without a geo-zone that uses
     static TGs or heard contacts, an FM-only device, and one whose key (label + hash of model
     name and those zone entries) is in today's `last_heard_done` in the state file - Last
     Heard snapshots are per day anyway. `_save_state()` takes a lock since the main pass and
     the warmer thread both write that file. While units are done but the plan still runs,
     the bar shows "Coverage done – Last Heard / RadioID …" instead of a bare 100 %.

476. **The packages ship the command line as a second, console executable `cpgen-cli`.**
     The owner asked why the packages held only the GUI. The PyInstaller executable is
     `--windowed`: on Windows it has no console, so a `--cli` switch in it would print
     nothing (AttachConsole returns the prompt before the output). `build_portable.add_cli()`
     builds `cpgen.py` as its own console onedir and copies only the executable into the GUI
     folder - the executable carries its own Python modules, the shared `_internal` the
     binaries; files the GUI build lacks are copied over, and `cpgen-cli --help` must work
     or the build fails. One install, both programs, no second copy of Qt/numpy.

477. **A channel name that does not fit is abbreviated before it is cut.** Owner: on the
     VR-N76 (10 characters) "DB0BT-2ECHOLINK" became "DB0BT-2EC"; network abbreviations
     existed only for an FM repeater in several networks. `default_channel_name()` now tries
     the full name, then the label from `repeaters.CHANNEL_LABEL_ABBREVIATIONS` (which
     includes `FM_NETWORK_ABBREVIATIONS`, so EchoLink is "EL" alone and combined), then that
     without the hyphen, and cuts only the hyphen-less form - it keeps the label's first
     letters, so two networks of one repeater stay distinct. Names that fit are unchanged;
     on 16-character radios e.g. "DB0ABC-70BRANDMEI" becomes "DB0ABC-70BM".

478. **The CEPT check uses the country where you stand, not where the repeater is.** Owner:
     "man sagt cpgen, wo man ist, wenn man eine Zone konstruiert" - cpgen does not know where
     the PTT is pressed, but the user picks the zone that fits. A geo-zone's countries were
     the countries of every matched repeater, coverage extras included, so a circle lying
     entirely in Germany lost its German 70 cm repeaters as soon as the coverage check added
     one Danish repeater. Now a piece is checked against the countries of the repeaters
     inside its area (`area_countries`; cpgen has no world border map, the repeaters inside
     stand in for it), falling back to all involved countries when the area holds none.
     DOK/Distrikt zones lie in Germany: their coverage extras are now checked against
     Germany (`_legal_extras()`); before, they were not checked at all. Country/prefix zones
     stay unchecked - they hold only that country's repeaters and are used there.
     `final_country_split` keeps checking each zone against its own country (#474).

479. **A text that is stored before it is shown keeps its German template and parameters,
     not the finished string.** Owner: "zu jedem deutschen Text muss es eine englische
     Entsprechung geben und umgekehrt, keine Texte plain, alle über die
     Lokalisierungsfunktion". The source comparison's conflict and warning texts were German
     f-strings: built once, written to the comparison cache, and also put into correction
     mails, which go out in the source's own language. A finished string can be translated
     neither later nor into a second language. `i18n.message(template, **params)` keeps the
     German template (the catalog key) and its parameters; `i18n.render(value, translate)`
     produces it in the GUI language (`tr`), English (`english`) or German (`str`). A
     parameter may itself be a message (a status word such as "aktiv") or a list of them.
     `ChannelConflict.description` is now that template, with `params` beside it and `.text`
     to show it; `Difference.reasons` (source_corrections) were already template/params
     pairs and now render through the same function. The comparison cache stores template
     and params (comparison_version 25), so it is language-neutral. Connectivity-check
     results follow the same rule. Plain GUI strings keep using `tr()` directly.

480. **Country names stay English keys; the GUI shows them in its language.** Owner:
     "Ländernamen in der Anzeigesprache". "Germany" is a key everywhere below the GUI: the
     config's `countries:`, cache file names, RepeaterBook/BrandMeister requests,
     `repeaters.COUNTRY_INFO`. Translating the stored value would break every one of them,
     and the catalog cannot help either - its keys are German. So `i18n.country(key)` gives
     the display name (German names in `country_names.py`, several source spellings per
     country), and `i18n.country_key(text)` maps a typed German name back; anything it does
     not know (an ISO code, a ham prefix, an unlisted country) passes through unchanged, as
     before. Editors keep the key in the item's UserRole (`MultiColumnStringListEditor`
     `display`/`key`), so the YAML never receives a German name.

481. **APRS symbol descriptions are German source texts; the English UI shows the spec's
     wording.** Owner: "APRS-Symbolnamen übersetzen". The descriptions came verbatim from
     WB4APR's symbolsX.txt and were English in the German UI. They are now German in
     `APRS_PRIMARY_SYMBOLS`/`APRS_ALTERNATE_SYMBOLS`, each with the original English text as
     its catalog entry, so the English UI still shows exactly the spec. The picker's search
     matches both, since APRS users know the symbols by their English names (aprs.fi).

482. **"Datei > Neue Konfiguration…" asks for the file name, then runs the first-run
     wizard.** Owner: "Dateinamen abfragen für die neue Konfiguration, dann first time
     wizard". Before, it only asked for a callsign and filled in the default config with no
     file behind it, so the name came only at the first save. Now `_new_config()` asks for
     the file first and starts `NewCodeplugWizard(fresh=True, save_to=path)`. `fresh=True` is
     passed explicitly, because the wizard otherwise decides "fresh" from an empty codeplug
     list and would just add a codeplug to the loaded config. Finish saves to that file
     before generating, so generation does not ask about unsaved changes again. Nothing is
     replaced before Finish, so cancelling keeps the loaded config. The cancelled wizard at
     first start still falls back to `_create_default_config()`.

483. **The wizard offers "Lokal" only in expert mode; a new config starts without it.**
     Owner: "der first time wizard landet nicht im advanced mode, da haben wir kein lokal".
     "Lokal" writes a per-codeplug zones override, and without expert mode the GUI hides
     overrides and generation ignores them (`ignore_codeplug_overrides`). So "Lokal" without
     expert mode was a choice with no effect. `build_default_cpgen_config()` now writes
     `expert_mode: false`, the first-run/"Neue Konfiguration" wizard has no "Geltungsbereich"
     box, and its explanation names what it really creates: the capital geo-zone (50 km)
     plus the DOK. Before, it said "Es sind bereits globale Zonen konfiguriert" for a config
     that did not exist yet. From the Tools menu the box appears only when expert mode is on.

484. **Backend log and exception texts are English; what the GUI shows of them is an
     i18n.message().** Owner: "Log- und Fehlermeldungen im Backend durchgehend englisch".
     About 230 German print/warn/raise texts (most in hytera_automation.py, cpgen.py and
     radiohorizon_*) were translated, and the run labels became `FOREGROUND |`/`BACKGROUND |`.
     A few backend texts reach the GUI, and those must follow the display language: the
     geo-zone adjustment messages (map hover note, also stored in the view snapshot), the
     background planner's status text (status bar, cache management), the band plan edit
     lines (warning dialog) and the run label in the progress title. They are i18n.message()
     templates (German key, English catalog entry), rendered in English for the log
     (`GeoZoneAdjustment.text`, `i18n.render(m, i18n.english)`) and with `tr` in the GUI;
     `i18n.render(separator=" ")` joins a list of sentences. Catalog strings stay German by
     design. `cpgen.FATAL_ERROR_MARKER` is now English; the viewer still finds the old German
     marker (`LEGACY_FATAL_ERROR_MARKERS`) in generate.log files written before.

485. **A codeplug's Zones tab hides the zones editor while the global zones are used, instead
     of showing it grayed out.** Owner: "wenn global übernommen, dann unten alles ausser
     Zonen-Einstellung weg, nicht grau". The inherited zones editor is a dozen collapsible
     boxes; disabled, it read as broken settings rather than "comes from global". The
     zones `OverridableSection` now uses `show_inherited_values=False`: only the
     "Zonen-Einstellung" box (the override checkbox) and the always-local "Zoneninhalt" and
     roaming boxes remain. Checking "Eigene Zonen-Einstellung" shows the editor as before.
     The other override tabs (contacts, talkgroups, manual channels, device defaults) keep
     showing the inherited values grayed out.

486. **Zone content and DMR/GPS roaming of a codeplug follow its zone set: with the global
     zones they come from global.** Owner: "zoneninhalt und dmr und gps roamingzonen
     übernehmen wir, wenn globale einstellungen übernommen, auch von global, da ist lokal
     nichts zu tun. also ausblenden". This overturns the earlier request that roaming stays
     locally choosable while the geo-zones are inherited ("die Aktivierung als Roamingzone
     ist lokal"). The codeplug tab now hides "Zoneninhalt" and "DMR- und GPS-Roamingzonen"
     unless "Eigene Zonen-Einstellung" is on, and `CodeplugWidget.values()` writes their keys
     only then. Consequence for an existing file: a codeplug that inherits the global zones
     but had its own roaming/content selection loses it at the next save from the GUI and
     uses the global one; the CLI still honors such keys in a hand-edited file.

487. **Override tabs hide inherited values; the wizard's demo zone only without a DOK.**
     Owner: "die anderen Tabs (Geräte-Standardwerte, Kontakte, Talkgroups, manuelle Kanäle)
     übernommene Werte auch ausblenden" (extends #485 to every `OverridableSection`; the
     `show_inherited_values` option is gone). Code that needed the inherited values from the
     hidden editor now asks `OverridableSection.effective_values()` (manual-channel zone
     availability, refreshed once after `configure()` and before loading the entry, so a
     saved "manual_channels_zone" is not force-unchecked). Owner on the wizard: "Die
     Geo-Zone Berlin nur generieren, wenn kein DOK ausgewählt ... ausdrücklich beschreiben,
     dass das der Demonstration dient und angepasst werden muss. Die Berlin-Zone nur 20km".
     `_demo_geo_zone()` (capital of the detected country, 20 km) is the one demo zone for
     the default config and every wizard fallback (it replaced the Bayreuth 10 km fallback);
     with a DOK the fresh config has no geo-zone, and every explanation calls the demo zone
     a demonstration to replace.

488. **Zone check: missing path-loss links are prewarmed once more before the zone fails.**
     Owner, after the first codeplug of a new configuration aborted with "Zone DOK: A02
     Bruchsal: more than 20 unexpected cache misses": "Können wir eleganter mit dieser
     Situation umgehen?". A miss means the Rust prewarm left a link out - a failed or
     interrupted job, or a cache file being written by another process (the background
     computation runs on the same cache) - not necessarily a desync. `select_repeaters_for_zone()`
     now collects the candidates whose Rust verdict is "missing", runs `_prewarm_via_rust()`
     for exactly those (Rust skips links already cached) and evaluates them again. Only what
     is still missing afterwards counts toward `MAX_UNEXPECTED_CACHE_MISSES` (#212/#215 keep
     their meaning: many misses after the retry still stop the zone loudly).

489. **Without expert mode the GUI does things instead of asking (supersedes the wizard's
     Lokal/Global choice of #364).** Owner, in one session: "+ Neuer Codeplug soll den
     Neuer-Codeplug-Assistent aufrufen. wenn schon ein Codeplug existiert, dann nicht nach
     DOK o.ä. fragen ... einfach die globalen Zonen verwenden"; "expert mode aus: Assistent
     fragt nur beim ersten Codeplug nach dem Callsign"; "wenn expert aus, nie fragen, ob
     gespeichert werden soll"; background bar "weg, wenn expert mode aus. stillschweigend mit
     50% der Kerne rechnen" (keep the progress bar, add a short note). So: - "+ Neuer Codeplug" opens `NewCodeplugWizard` (signal `new_codeplug_requested`). The
     DOK page exists only for a whole new config (`_fresh`); adding a codeplug shows only
     the identity page and adds an entry without "zones:", changing no global zone. The
     Lokal/Global radios, `_wizard_local_zones_override()` and the demo-zone fallback for
     an existing config are gone. - Without expert mode the identity page hides the callsign row and reuses the first
     codeplug's callsign; with expert mode it always asks. - Without expert mode, opening another file, quitting and generating save unsaved
     changes silently (`MainWindow._asks_before_saving()`); "Konfiguration neu einlesen"
     still asks, it exists to discard edits. - Without expert mode the background job always runs, on `default_workers()` (half the
     logical cores), ignoring the saved enabled/worker values (kept for expert mode). The
     toolbar strip shows only the progress and a note; CPU, worker spin, Start/Pause and Log
     are hidden, and so are the matching "Allgemein" controls. - Without expert mode the global tabs drop "(global)" ("Zonen", "Kontakte", ...), the
     codeplug map cannot be folded (`_CollapsibleGroupBox.set_collapsible()`) and "Alle
     aufklappen/zuklappen" is hidden: "(global)" and folding only matter next to the
     per-codeplug overrides that exist only in expert mode.

490. **Key-needing sources start off; the comparison filters follow "Allgemein".** Owner:
     "alle Quellen, die einen API-Key brauchen, bei neuer Konfiguration per default aus
     unter Allgemein. In der Anzeige der Quellenkonflikte nur die anschalten, die auch unter
     Allgemein aktiv sind." `build_default_cpgen_config()` writes `repeater_sources:` false
     for every registry source with `needs_token` (derived from the registry, not a list).
     A config without the key still means "all on", so older files are unchanged.
     `MainWindow._sync_comparison_sources()` (debounced, one run per burst of toggles such as
     a file load) sets "Gelistet in" and "Fehlerquelle" to exactly the active sources; the
     user may tick more there afterwards, until the next change in "Allgemein".

491. **"Daten korrigieren" for any repeater, from the map and the channel table.** Owner, on
     two repeaters a source placed in the English Channel: "das ist ja kein Konflikt, der
     detektiert wird". `RepeaterSourcesDialog` is the codeplug conflict list's own
     `ChannelComparisonTab`, restricted to one `comparison_channel_key()`, filter "all", and
     opening its single row's detail window at once - no second comparison/lookup path.
     The repeater reference [callsign, RX, country] (`cpgen.channel_repeater_ref()`) rides on
     each map marker (`cpgen.map_channel_markers()`, now the one builder for both the
     snapshot and the live preview, which had two copies) and in the snapshot's
     `channel_repeaters` for the CSV tabs' context menu. A map click reaches Python through
     the same document-title bridge as zone editing ("cpgen-repeater-sources:").
     Older snapshots lack both and simply offer nothing. German correction mails use "du"
     (owner: "bei Korrekturmails immer in der Du-Form").

492. **Correction reports name cpgen's findings as the reason, not as proof.** Owner: "in
     den Korrekturmails die Findings von cpgen aufführen als Grund, warum man der Sache
     nachgegangen ist. Das reicht nicht als Nachweis, dass es wirklich so ist. Immer selbst
     prüfen." `source_corrections.findings()` renders the conflicts that
     `conflict_fault_sources()` blames on the reported source, in the recipient's language;
     the closing line says they were only the trigger and asks for the sender's own check.

493. **A source location far outside the repeater's country is a conflict.** Owner, after
     the English Channel case: "Erkennung dieses Konflikts umsetzen, sofern möglich" - and
     Helgoland and Rügen must not count. Natural Earth 1:10m (13 MB, public domain, all
     countries, islands included; 1:50m drops some German islands, see germany_border.py)
     is downloaded once into `<cache_dir>/natural-earth/`; the country is matched by ISO
     code (ISO_A2_EH, as the PDF did). Tolerance `OUTSIDE_COUNTRY_KM` = 30: a 4-character
     locator centre is the coarsest position a source gives, and border/coast sites sit a
     few km off the outline; the real error was ~620 km. Severity "medium", blamed on the
     source (`ChannelConflict.sources`), rows Locator/Koordinaten. A position cpgen geocoded
     itself is skipped. No border data: no check, never a guessed finding; the border file's
     mtime and comparison_version 26 are in the cache fingerprint. The PDF's own loader moved
     into the same module (one download/match implementation).

494. **przemienniki.net pages in the GUI language.** Owner: "bei Links auf przemienniki die
     Sprache korrekt setzen gem. Sprache der GUI, notfalls Englisch". The entry page's own
     hreflang links (checked 2026-12-22) put German at repeate.rs/de/repeaters/`<band>`/`<call>`
     and British English at repeate.rs/uk/repeaters/...; their correction buttons ("Korrektur
     melden", "Report correction") post to repeate.rs/de/neuer-repeater/ and
     repeate.rs/uk/report-a-change/, whose field labels the fill-in help now uses.
     `PrzemiennikiSource.correction()` rewrites the export's przemienniki.net link at click
     time (cached comparisons keep the raw link); any language other than German gets
     English. The report text stays English - przemienniki's team reads it.

495. **przemienniki.net: straight into the pre-filled change form; readable conflict texts.**
     Owner: "bei repeate.rs direkt in die Seite zum Ändern springen". The change form is a
     POST with a hidden repeater_id that only the entry page carries (the export's `<id>` is a
     different number; a GET with the id shows an empty form - checked 2026-12-22).
     `RepeaterSource.correction_page()` (default: the route's URL) lets przemienniki read
     the entry page and open a local page that posts that form; any failure falls back to the
     entry page. Conflict texts: `ChannelConflict.message` replaces source keys in its params
     by the registry labels and passes "country" as `i18n.country_message()`, rendered in
     the reader's language - at render time, so cached comparisons stay valid.

496. **A new configuration generates the alphabetical country zones.** Owner: "bei neuer
     Konfiguration auch die alphabetischen DL-Zonen generieren". `build_default_cpgen_config()`
     sets `generate_country_zones: True` (before: off, to keep the first codeplug small);
     the geo-/DOK zone stays as before.

497. **"All sources" shows every group of the callsign (amends #491).** Owner: "da kommt
     immer nur die eine Quelle, da sollten alle kommen". Restricting to the clicked channel's
     (callsign, RX) key showed only its own comparison group; a source listing the repeater at
     another frequency (or as a separate cluster) is a group of its own. `ChannelComparisonTab`
     now takes `callsign` (base callsign, `repeaters._base_callsign()`) and `open_key` (the
     group opened in the detail window). The map panel's zone table gets the same right-click
     (`_repeater_sources_menu()`, shared with the CSV tabs); a channel without a position has
     no marker reference, so it searches every configured country.

498. **Map zones and table zones in two separate lists (amends the single zone list).** Owner:
     "oben gehts um zonen die in der karte dargestellt werden, unten um die zone, die rechts in
     der tabelle erscheint. das besser trennen". One list mixed checkable map shapes with
     clickable "Zonen im Codeplug" rows, so a click in the upper part seemed to do nothing for
     the table. Now a vertical splitter holds `zone_select_list` ("Auf der Karte zeigen",
     checkboxes only, drives `_render_map()`) and `codeplug_zone_list` ("Zonen im Codeplug →
     Tabelle", current row drives `_show_zone_channels()`), the latter hidden while no build
     has produced zone details.

499. **"Kanäle berechnen" result cached on disk per input hash.** Owner: "Ergebnis von calculate
     channels besser cachen und verwenden, falls sich nichts an der Konfiguration geändert hat".
     `CodeplugChannelsWorker` pickles its nine `finished_build` values to
     `<cache_dir>/channel-preview/<hash>.pickle`; the hash covers the codeplug's entry plus all
     global settings (another codeplug's entry and the section fold state excluded), the
     source-cache mtimes of its countries (computed after the build, so a source it just
     re-fetched counts with its new mtime) and the newest mtime of the program's `.py`/`data`
     files (the executable when frozen), so a code change never reuses an old result. A hit
     is restored once after `configure()` (not on tab switches, AGENTS.md) and only while
     younger than `max_cache_age_days` - the age after which a build would re-fetch the
     sources anyway; radioid/BrandMeister contact caches are not in the key and age out the
     same way. Pickle, not JSON: the result holds tuples the map code relies on, and the file
     is a local cache in the user's own cache dir.

500. **radioid.net correction route: the support page (amends #431's home-page route).** Owner
     gave <https://radioid.net/support> as the place to report errors, and added: radioid.net
     normally checks the repeater's licence document, so a frequency error there is unlikely -
     the hint says so, pointing the user at the other sources first.

501. **FM-Funknetz errors are sysop-only, like EchoLink (amends the ticket route listed in an
     earlier entry).** Owner: "Fehler bei FM-Funknetz müssen wie bei EchoLink durch den Sysop
     korrigiert werden." The dashboard shows what the repeater reports to the network, so the
     detail window shows "Nur Sysop" instead of a button to ticket.fm-funknetz.de.

502. **"cpgen: GUI" launch config replaces a running instance.** Owner: kill a running instance
     instead of VS Code's "already running - start another?" prompt. `suppressMultipleSessionWarning`
     drops the prompt; the preLaunchTask first stops every python process whose command line
     names `config_gui.py` (PowerShell `Win32_Process` filter, `pkill -f` elsewhere), then runs
     the cargo build. Unsaved edits in the old window are lost - accepted for development.

503. **An outdated channel-map result is cleared, never silently kept (amends #499).** Owner
     turned on a global DOK zone and the map still showed the cached result: "Cache
     invalidieren, Anzeige leer, nur auf Knopfdruck neu berechnen". The panel remembers the
     `_channels_cache_config()` of the result on display and compares it on showEvent and
     enterEvent (no config-changed signal exists; `collect()` measured at 0.3 ms). A mismatch
     empties the map; it never starts a build (#-old: auto-rebuild on edits was rejected as
     a live fetch per keystroke). The VS Code cargo tasks got an inline rustc problem
     matcher: `$rustc` needs the rust-analyzer extension and failed the launch without it.

504. **Distrikt zones get their own channel-filter tier.** Owner: "Default aktiv: GEO, DOK,
     Distrikt" and asked whether Distrikt zones were missing - they were folded into the
     "DOK" tier, invisible as such. `FILTER_DISTRICT` matches by `is_dok_distrikt` shape
     coordinates, `FILTER_OV` now only by `is_dok_voronoi`; the default selection is one
     classmethod (`default_channel_filter()`) for the live build and the codeplug viewer.

505. **FM-Funknetz is an FM network; radioid's DMR field gets its own tag.** Owner: "FM-Funknetz
     ist kein DMR-Netz. Netz vom Dashboard gilt als FM-Netz und wird an den FM-Kanal gehängt.
     Kommt es aus dem DMR-Netzfeld von radioid.net, bleibt es ein DMR-Netz." Before, one tag
     "FM-Funknetz" mapped to DMR (NETWORK_MODES), so the dashboard's tag on a multi-mode
     repeater like DB0BLG made an extra DMR "FFN" channel per frequency (4 markers on one
     spot). Now "FM-Funknetz" -> FM (abbreviation FFN, joined into the FM channel name) and
     radioid's `funknetz` keyword -> `FM_FUNKNETZ_DMR` = "FM-Funknetz (DMR)" -> DMR. Comparison
     cache version 27.

506. **FM networks vote for FM; unconfirmed BrandMeister DMR yields (amends #412).** Owner on
     DB0BLG: "FM-Funknetz + EchoLink spricht klar für FM und gegen BrandMeister ...
     Mehrheitsentscheidung, wohl aber der Konflikt bleibt. Bei BrandMeister schauen, ob das
     Relais mit der Frequenz online ist." #412 kept enrich sources out of the mode vote; they
     join only at the exact output frequency, so an online FM link network there is now an
     FM vote (`_fm_network_seen()`). When voting sources claim DMR on BrandMeister but the
     active BrandMeister source (repeaters seen in 30 days) has no record in the group, and an
     FM network sees it online, `_unconfirmed_brandmeister_dmr()` drops DMR and the DMR
     networks from the merged channel and `_compare_group()` adds a "medium" modes conflict.
     With BrandMeister switched off nothing is dropped - there is nobody to check with.
     Comparison cache version 28.

507. **One map type for all maps and the PDF.** Owner: "in den allgemeinen Einstellungen
     auswählbar machen: welcher Kartentyp ... auf alle Kartendarstellungen inkl. PDF anwenden".
     The provider table moved to `map_tiles.py` (the PDF must not import the GUI); the
     global `map_provider` key (written only when not OpenStreetMap, so old configs stay
     clean) replaces the three per-map combos. The provider list stays the four already in
     use - OpenStreetMap's tile server has only its standard style, and no new provider URL
     was added without checking its terms. The PDF caches tiles per provider (OSM keeps the
     old `osm` folder) and prints that provider's attribution.

508. **Marker click / channel right-click opens only the detail window (amends #491, #497).**
     Owner: "das Fenster links oben reicht, das in der Mitte nicht öffnen". The
     RepeaterSourcesDialog is never shown; it holds the ChannelComparisonTab that computes
     the comparison and opens the `open_key` group's detail window, and deletes itself when
     that window closes (`detail_done`). With no matching group a message says so. The
     callsign's other groups (#497) are only in the source comparison now.

509. **Zone channel table colored by source conflict.** Owner: "Kanäle mit Konflikten gemäß
     Konfliktfarbe färben. Legende!" `CodeplugChannelsWorker` appends each row's worst
     severity (`_channel_severities()`, matched by `comparison_channel_key()`) as a 6th row
     field; the comparison per country comes from `_country_comparisons()`, now shared with
     ChannelComparisonWorker (persisted result, computed when missing). Saved view
     snapshots have no 6th field and stay uncolored. Colors and labels are the comparison
     tab's own; a legend sits under the table.

510. **FM vote only from records naming FM networks alone (amends #506).** DF6AX's record
     for DB0BLG at 439.8875 carried BrandMeister + EchoLink + FM-Funknetz (it joins a
     callsign's networks at one frequency) and made a wrong FM channel there. Only an enrich
     record whose networks are all FM networks counts as FM evidence. Comparison version 29.

511. **Every Leaflet page takes its tile layer from `_tile_layer_js()` (amends #507).** The
     DOK and Distrikt pickers and the Radio Horizon map had OpenStreetMap hard-coded and
     ignored the "Kartentyp" setting. They render with the type current at load time; only the
     `_build_map_html()` maps re-render live on a change.

512. **RepeaterBook data: one day, personal use, never in another source's correction.**
     Owner request, matching RepeaterBook's data-use policy
     (<https://www.repeaterbook.com/wiki/doku.php?id=data_use>: no redistribution, offline
     bundling or refreshing another directory without written permission; attribution
     "Data courtesy of RepeaterBook.com"). `REPEATERBOOK_MAX_CACHE_DAYS = 1` caps the
     country files whatever `max_cache_age_days` says; an expired file is deleted before the
     download instead of serving as a rate-limit fallback (so a blocked day has no
     RepeaterBook data). The channel-preview pickle cache uses the same cap while a token is
     set. `source_corrections.report()` drops RepeaterBook's record and every conflict that
     names it (in `sources` or a param) from a report to any other source; a difference left
     without any reason can only stem from RepeaterBook and becomes "[bitte prüfen]", a
     tone or mode only RepeaterBook reports is not named. A report to RepeaterBook itself
     keeps its own data. `SOURCES.txt` of a codeplug with RepeaterBook channels carries a
     personal-use notice. The comparison cache is not capped: its fingerprint holds the
     RepeaterBook file's mtime, so it is recomputed when that file is renewed.

513. **RepeaterBook client: no redirects, Retry-After honored; User-Agent stays fixed.**
     RepeaterBook's API terms ask to stop at a redirect on an authenticated request and to
     honor Retry-After. `_NO_REDIRECT_OPENER` never follows 3xx (urlopen would resend
     X-RB-App-Token to the new address); the 3xx is an error. A 429 cooldown is
     Retry-After (seconds or HTTP date) when sent, else `RATE_LIMIT_COOLDOWN_HOURS`. The
     terms also want a version in the User-Agent, but #68 fixed one literal on owner request
     and RepeaterBook binds app tokens to the exact User-Agent (`ua_mismatch`, #393): a
     version that changes per release would lock every user out after each update. Left
     fixed until the owner decides.

514. **Background precalculation never downloads RepeaterBook data.** RepeaterBook's
     distributed-app review asks for the "user action that triggers a request"; scheduled
     refreshes need written approval. With a one-day cache (#512) the idle precalculation
     would otherwise fetch every country again each day unasked. `RepeaterSource.unattended()`
     (default: the source itself) lets a source opt out; RepeaterBook's returns a copy with
     `download_allowed=False`, which reads a fresh cache or skips the source like a block.
     `radiohorizon_background.py` uses `unattended_sources()`. A precalculation result
     without RepeaterBook simply misses later; the next user-started run fetches it.

515. **Every view names the sources of the data it shows - only those.** Owner: "alle
     Quellen kennzeichnen", "nur wenn tatsächlich RepeaterBook-Daten verwendet wurden";
     RepeaterBook's review asks where "Data courtesy of RepeaterBook.com." appears.
     `repeater_sources.used_source_keys()`/`used_attributions()` are the one derivation
     (SOURCES.txt uses them too). Leaflet maps add "Relaisdaten: ..." to the tile credit via
     `_tile_layer_js(source_keys)` - plain text, since a link would navigate the embedded
     view away; Qt views (comparison tab, detail window, Radio Horizon) use a link label
     (`_set_source_attribution()`); the PDF prints it in every page footer from the
     snapshot's `documentation.source_attributions`. `cpgen.map_zone_details()` carries
     `source_keys` for the channel map (live and saved), the worker adds the gray "Alle"
     repeaters' `unused_source_keys`; channel-preview cache version 2.

516. **RepeaterBook cache: 30 days, not 1 (amends #512).** Owner: one day "ist Quark" -
     each country costs one export request against an unpublished rate limit, so a daily
     expiry would keep refetching and, under a block, leave no RepeaterBook data at all.
     `REPEATERBOOK_MAX_CACHE_DAYS = 30`; the file is still deleted after that (no lasting
     offline copy), never kept as a stale fallback. No own request quota: cpgen fetches
     what a user action needs as far as RepeaterBook's rate limit allows, and stops for
     `Retry-After` / the 4 h default on a 429 (#513). The channel-preview cache cap and the
     background precalculation's cache-only rule (#514) are unchanged.

517. **Cached RepeaterBook data is encrypted on disk, with the built-in key.** Owner request:
     the same AES-256-GCM key as the API tokens (`secret_store.py`) - obfuscation, not
     secrecy, since the key ships in cpgen. `encrypt_bytes()`/`decrypt_bytes()` mark a blob
     with `CPGENC1\n`; a file without it is legacy plaintext and passes through (the
     RepeaterBook country file is rewritten encrypted on read). Applied to RepeaterBook's
     country files and to the two caches that copy its data: the per-country comparison
     (every source's records) and the channel-preview pickles. Other sources' caches stay
     plaintext - none of their terms ask for it. A damaged blob is a cache miss
     (RepeaterBook: refetched), never a failed run.

518. **Repeater source data is treated as hostile; sanitise at the gate and at every sink.**
     A full security review (owner request) found that source text reached HTML (Leaflet
     tooltips are innerHTML; `json.dumps` inside `<script>` allows a `</script>` breakout),
     ShellExecute (`QDesktopServices.openUrl` with a source `file:`/UNC URL), unquoted CSV
     (CPSProgrammer semicolons, row breaks), and that NaN/inf/wrong types crashed a whole
     run. Fix: one gate (`Repeater.__post_init__`) plus escaping at each sink - not one or
     the other, since cached comparisons and hand-built Repeaters bypass parsers, and a sink
     cannot know every upstream. Further: tokens are `add_unredirected_header` (urllib
     forwards ordinary headers to a redirect target); the channel-preview pickle is
     encrypted with a per-installation random key, not the built-in one, because the
     built-in key is public and `cache_dir` can come from a shared config - unpickling
     someone else's file is code execution; output names must match
     `cpgen._SAFE_OUTPUT_NAME` (path traversal through `callsign-device_id`). Do not
     remove an escape because "the gate already cleaned it". Lower-risk findings are in
     TODO.md ("Security").

519. **Mails without RepeaterBook data recompute the conflicts without it.** Owner request: a
     "Report per E-Mail" button sends the whole detail window to anyone (typically the
     repeater's operator), so RepeaterBook's data-use policy applies as for correction mails
     (#512). Dropping RepeaterBook's column and the conflicts naming it was not enough: a
     conflict among the other sources carried its value ("Subton 123.0 Hz von anderer Quelle
     übernommen" for DB0ADB, the tone only RepeaterBook had). `repeaters.comparison_without()`
     therefore reruns the cross-source checks on the group without the withheld source and
     keeps only the non-reproducible conflicts (a source's own, border checks) that do not
     name it; the "Ergebnis" column of the mail is merged again from the remaining sources.
     Both the new report and the per-source correction mails use it
     (`source_corrections._shareable()`). No recipient is filled in - cpgen does not know the
     operator's address; the text also goes to the clipboard because mail programs may cut a
     long mailto body.

520. **Map pages: Leaflet bundled and inlined, a nonce CSP, no navigation.** Owner choice
     (security review, option "mitliefern" over CDN+SRI). Leaflet 1.9.4 lives in
     `data/leaflet` (from the npm registry, sha512 checked against its published integrity,
     BSD-2-Clause LICENSE kept) and `_harden_map_html()` inlines it - images as data URLs -
     into every page: no third-party script, maps also work offline. The same function gives
     every `<script>` a fresh nonce and adds a Content-Security-Policy allowing only those
     scripts, inline styles, and images over https or data: - a tag injected into a tooltip
     can neither run an event handler nor load a script. Inline `onchange` handlers (roaming
     checkboxes) became one delegated listener with data attributes for that reason. Pages
     are loaded only through `_set_map_html()` into a `_map_web_view()`, whose page refuses
     every navigation except its own load; a clicked http(s) link opens in the browser. Do
     not add `'unsafe-inline'` to script-src to make a new inline handler work - use a
     listener.

521. **Supply chain: actions pinned to SHAs, Python packages from uv.lock, Dependabot.**
     Owner choice: uv and Dependabot pull requests. The dependency list moved from
     `requirements.txt` into `pyproject.toml` dependency groups (`runtime`, `build`) - one
     list, not two - and `uv.lock` pins every package for every platform with hashes; the
     release jobs install it with `uv sync --locked --group build` and put `.venv` on PATH.
     Without uv, `pip install --group runtime` (pip 25.1+) still works (GitLab CI uses it).
     Every GitHub Action is pinned to a commit SHA with the tag as a comment; Inno Setup to
     6.7.1 (the runner's version at the time). `.github/dependabot.yml` proposes weekly,
     grouped updates for both; a tag or `@stable` is never used again in a workflow.

522. **Update downloads are checked against a per-asset `.sha256`; signing later.** Owner
     choice: checksums now, signatures as a later step (TODO). Each release job writes
     `<file>.sha256` for its own files (`packaging/write_checksums.py`) - one per asset, not
     one SHA256SUMS, so a re-run job (macOS runner shortage) never leaves a stale combined
     list. The update dialog pairs each asset with its checksum file and hides the checksum
     files; `GitHubAssetDownloadWorker` downloads the checksum first, hashes while streaming
     and renames the `.part` file only on a match. No checksum, no file - releases before
     this change have none, but only the newest release is ever offered. This catches a
     broken or swapped download, not a compromised GitHub account (the checksum comes from
     the same release) - that needs the signature.

523. **Untrusted downloads are bounded, cached atomically and validated before use.**
     Security review follow-up (#518): every download goes through
     `source_cache.read_response()` (200 MB cap, 10 min overall deadline - a socket timeout
     alone restarts with every trickled byte), error pages through `error_text()` (bounded,
     one line, no angle brackets). Cache files are written by `write_atomic()` (temp file +
     `os.replace`). PDF map tiles must be PNG/JPEG/WEBP and tile-sized; Copernicus DEM tiles
     must be at most 100 MB, at most 4096 px a side, float32 with a sane georeference - the
     same rule in Python and Rust; a bad file is deleted so the next run fetches it again.
     Single-file parsers wrap each record in `repeaters.MalformedRecords`, so one malformed
     record no longer drops a whole source. `Repeater.__post_init__` turns `<`/`>` in text
     fields into look-alikes, because Qt renders a tag-like tooltip, label or message box
     as rich text; tooltips that show source data or server messages also go through the
     escaping `_wrapped_tooltip()`.

524. **VR-N76 APRS is set over Bluetooth, only the fields cpgen owns, verified like channels.**
     Three blocks, all probed on a real radio (firmware 150): READ/WRITE_SETTINGS (26 bytes;
     the APRS channel is `auto_share_loc_ch_upper << 5 | auto_share_loc_ch`, 0 = current
     channel, else slot + 1), READ/WRITE_BSS_SETTINGS (50 bytes, benlink's BSSSettings:
     callsign 6, SSID, symbol 2, beacon message 18) and GET/SET_APRS_PATH (text + NUL,
     commas between hops). Writing each block back unchanged succeeds and reads back
     identical. Every other bit is written back as read; the blocks are re-read after the
     channel writes (zone switches may change settings) and only changed ones are written,
     each read back. A re-encode roundtrip proves nothing here - the layouts cover every
     bit - so `check_aprs_layout()` requires the exact lengths and printable text fields
     instead, and refuses before the first write. The radio stores any path text (64 x
     "A", empty, no NUL): `codeplug.aprs_path_hops()` validates (AX.25 hops, SSID 0-15, at
     most 8) and is now the one path parser of OpenGD77, qdmr and VGC. A value the radio
     cannot take is left out with a warning rather than sent mangled; an empty comment keeps
     the radio's. Radio image and backup are version 2; version 1 is still read and changes
     no APRS setting.

525. **Pillow alert GHSA-rr9w-vmjp-9cg9 (ImageMath INT32_MIN / -1) dismissed as tolerable.**
     All Pillow versions up to 13.0.0 (the newest) are affected; there is no patched release.
     cpgen never calls ImageMath, and the PDF opens map tiles only as PNG/JPEG/WEBP
     (`_TILE_FORMATS`), so a crafted mode-I TIFF never reaches it. The weekly Dependabot uv
     update bumps Pillow once a fixed version exists. Do not add ImageMath on untrusted images.

526. **The background plan's "done today" is tied to the repeater data.** Owner: after
     invalidating RepeaterBook's cache the background calculation did not start, although new
     data had come in. `_completed_units_today()` only keyed on day + (zone, parameters), so
     every unit stayed "done" against the old data, and nothing requested a replan after a
     cache-dialog action. Now the state stores `completed_data`, a hash of every source cache's
     mtime for the plan's countries (`repeater_sources.cache_fingerprint()`, the same signature
     the comparison and channel-preview caches use); a different hash means computing again.
     The cache dialog's invalidate/refresh requests a replan right away. A background download
     during a plan changes the hash once more, so the next plan recomputes once - accepted,
     the zone caches underneath are content-addressed.

527. **An oversized Distrikt zone is split geographically first.** Owner: halve it along its
     main extent (north/south for Baden or Hessen, west/east for Sachsen or
     Mecklenburg-Vorpommern); if a half is still too big, quarter it along the diagonals into
     north/east/south/west. Only then does the older mode and mode/network split (#103) run.
     The main extent is taken from the Distrikt's merged outline, which is the real territory,
     not the channel spread. The cut lies at the channels' median, not the outline's middle:
     the goal is that both halves fit the device, and a geometric middle can leave one half
     as full as the whole. Each geographic piece gets its own outline (the Distrikt cell
     clipped to its half-plane or quadrant), label anchor and therefore its own GPS Roaming
     circle. This deliberately replaces #103's "pieces share one cell": these pieces are
     different areas, unlike mode pieces of one area. Suffixes are English compass letters
     (N/S/W/E), like the other fixed zone-name parts.

528. **A split Distrikt's compass letters follow the program language (supersedes #527's
     English-only suffixes).** Owner: the letters are those of the language set when the
     codeplug is generated (German N/O/S/W, English N/E/S/W), falling back to English for a
     language whose four letters are not distinct (`i18n.compass_letters()`). This is the one
     generated zone-name part that is translated. Therefore the CLI (`cpgen.cli()`) and the
     background planner process (`_child_main()`) load the saved GUI language first - both
     used to run with the module default - and the channel-preview cache key includes the
     language, so switching language does not reuse a preview with the other letters.

529. **DOK zones can include neighbouring DOKs up to degree n; the neighbourhood graph is
     precomputed.** Owner request. Two DOKs are neighbours when their Voronoi cells (clipped to
     Germany, the cells the map shows) share at least ~10 m of border - a corner point is not
     enough; an island cell bordering nothing gets its nearest cell (Helgoland, Norderney,
     Fehmarn). `dok_neighbors.py` writes the graph with a digest of the DOK sites to
     `data/dok-neighbors.json` (bundled); a file whose digest no longer matches DARC-DOK.yaml
     is ignored and the graph computed once per process, so a stale file can never give
     wrong neighbours. One global zone setting, `dok_neighbor_degree` (0 = off), applies to
     every DOK zone (owner: "Eigenschaft für alle DOK-Zonen"). `codeplug.dok_zone_members()`
     is the single expansion used by the zone build, the Radio Horizon coverage polygons
     (merged cells) and the background plan units (degree in the unit signature). A zone keeps
     its core DOK's name and label anchor; zones of neighbouring cores overlap, like any other
     zones. Map: a neighbour cell takes the colour of the nearest selected core (multi-source
     search, ties by name) at fill opacity 0.38 with a dashed border; a cell that is itself
     selected keeps its normal style.

530. **The wizard asks for the DOK neighbour degree and shows the area.** Owner request: right
     after the home DOK, `_WizardDokPage` asks for `dok_neighbor_degree` (#529), explains
     "one wider zone instead of a zone per neighbour" (zone slots, repeated repeaters - too
     many zones do not fit), lists the DOKs the degree adds (`codeplug.dok_zone_members()`,
     the same expansion as generation) and draws only those cells on a read-only map fitted
     around them (`_build_dok_area_map_html()`, 8 px padding). The map is optional: without
     QtWebEngine the page works as before, matching the page's own "no hard WebEngine
     dependency" rule.

531. **DOK/Distrikt map pickers honour the device's roaming support.** Owner: on a VR-N76
     the DOK map offered DMR- and GPS-roaming. The codeplug already hid its roaming section
     for OpenGD77/VGC (`CodeplugWidget._roaming_supported`), but the map pickers only knew
     "GPS unsupported" (Hytera) and "scan list unsupported". `RoamingZonesEditor` now also
     caches `dmr_roaming_supported()`; GPS is supported only with roaming at all and not on
     Hytera. Unsupported toggles are greyed out (popup, bulk buttons), their counts drop from
     the limits line, flags kept in the config are not coloured (they do nothing there), and
     a yellow notice names the features this device lacks (owner request).

532. **DOK map: two fills only, and same-shape cells drawn once.** Owner: "nur 2 Farben:
     dunkel = ausgewählt, hell = über Nachbarschaft hinzugefügt". Two causes of a third
     green: unselected cells had a 0.15 grey fill that read as pale green over the tiles (now
     no fill; the SVG path stays clickable), and 68 groups of DOKs share one locator and
     therefore one identical Voronoi cell (A10/K06, five DOKs in Berlin-Mitte), whose stacked
     semi-transparent fills added up to darker shades. The picker groups same-shape cells:
     only the top layer (the one taking clicks, as before) is drawn, in the group's strongest
     state (selected > neighbour > none), tooltip naming every DOK; the wizard map dedupes the
     same way. Clicking still toggles only the top DOK of such a group - unchanged.

533. **DOK positions from GeoNames town points; shared cells instead of duplicate sites.**
     Owner on A10 Mannheim / K06 Ludwigshafen: one locator square, so one point. Worse than
     the colour: `_assign_nearest_site()`'s tie gave the first DOK at a point every channel
     and the others none. Three parts, all agreed with the owner:
     (1) `dok_geocode.py` (maintenance tool, GeoNames `DE.txt`, CC BY 4.0) writes `lat`/`lon`
     for 725 of 982 entries; `ov_frequenzen` prefers them over the square. Only a name match
     within 15 km of the old point counts, so a same-named place elsewhere never moves an OV.
     A compass suffix ("Bochum-Ost") keeps the old point - it was set off the centre on
     purpose ("richtungssektor"); "City-District" for a city of 100,000+ takes the district or
     nothing, because the city point would land on the main OV again; twin towns take the
     midpoint only if both are found. 68 co-located groups -> 14.
     (2) `ueberoertlich: true` on 17 OVs without an area (online, schools/universities,
     interest groups): no Voronoi site, so they take no area from local OVs.
     (3) `codeplug.dok_cell_hosts()`: an OV at an already-used point, or non-territorial,
     shares the cell and channels of its host (first territorial OV at that point, else the
     nearest one - which is the cell containing its point). Distrikt unions dedupe channels by
     id. The DOK picker opens a chooser for such a cell (left click: tick DOKs; right click:
     pick the DOK for roaming) - replacing #532's "click toggles only the top DOK".
     `dok_neighbors.sites_digest()` includes the territorial flag; the graph file is
     regenerated.

534. **Output folder names allow Unicode letters.** Owner: "db9cr-Funkgerät-2" was refused
     ("umlaute erlauben"). `cpgen._SAFE_OUTPUT_NAME` uses `\w` (Unicode) instead of
     `A-Za-z0-9`; #518's purpose is untouched - path separators, drive colons, "..", a
     leading dot and a trailing space/dot are still refused.

535. **Wizard DOK page: background cell build, scrolling, window grows to fit.** Building
     every OV's Voronoi cell froze the wizard for seconds after picking a DOK; `_DokAreaWorker`
     now starts with the page and an indeterminate bar shows until it is done. The page sits
     in a QScrollArea and grows the wizard up to the screen height
     (`_fit_wizard_to_content()`, never shrinking): squeezed into the fixed 640 px the wrapped
     labels overlapped the degree row once the neighbour list got long.

536. **Wizard DOK page: two columns on wide screens.** Owner: "passt das auf kleine
     Bildschirme? besser nebeneinander?" Explanation left, neighbour box with map right when
     the screen is at least 1100 px wide (`_WIZARD_DOK_TWO_COLUMN_MIN_SCREEN`), stacked
     otherwise. `_fit_wizard_to_content()` grows the width first, then the height for that
     width, both capped at the screen; the page scrolls in either direction when it is still
     too small.

537. **DOK neighbours include corner contacts (cells within 1 km).** Owner: "benachbart über
     eine gemeinsame Ecke auch als benachbart zählen". A true corner-only contact does not
     occur in a Voronoi diagram: every corner joins three cells that pairwise share borders.
     What reads as a corner on the map is two corners close together with a short border of
     two other cells between them (B01 Fürth / B16: ~0.7 km). `dok_neighbors.compute_graph()`
     therefore links cells less than `_CORNER_GAP_KM` = 1 km apart, measured in km (degrees
     differ by direction), replacing the old "at least 1e-4° of shared border" rule: 125
     more pairs, 6.1 instead of 5.9 neighbours per DOK. The gap is part of
     `sites_digest()`, so a graph file from another rule is recomputed.

538. **#537 is a near-miss rule, not a corner rule - kept on purpose.** #537 described the
     1 km rule as "corner contacts". Owner: "deine Erklärung ist nicht schlüssig". Correct
     account: a real shared corner changes nothing (every Voronoi corner joins three cells
     that pairwise share borders; switching to "touch, even in one point" left the graph
     identical). The rule adds cells that do NOT touch: B01 Fürth and B16 Neustadt an der
     Aisch share no border, between their corners runs the 0.65 km border of B02 Ansbach and
     B40 Herzogenaurach; at map scale the gap is invisible and reads as a corner. Owner:
     "lass es so, aber die Erklärung sauber dokumentieren". README EN/DE, the module
     docstring, the wizard text and the tooltip now say "or come within 1 km".

539. **DOK neighbour degree defaults to 1.** Owner: "Defaultwert: direkte Nachbarn Grad 1
     einschließen". `codeplug.DEFAULT_DOK_NEIGHBOR_DEGREE` and `dok_neighbor_degree(filters)`
     are the one place every reader (generate_zones, cpgen coverage polygons, background plan
     units, GUI load) takes it from; an absent key now means 1, an explicit 0 stays 0. The GUI
     saves the key whenever it differs from the default (so "aus" survives), and the wizard
     always writes it. Existing configs without the key change from 0 to 1 - intended.

540. **A cancelled generation keeps the previous output.** Owner report: closing the
     generation window mid-run produced "=== ERROR (prevents codeplug generation) ===
     Unexpected error ... ZoneCheckCancelled: build cancelled (superseded by a newer build)".
     GenerationWorker.cancel() (window closed) is a deliberate stop, but cpgen.main()'s
     per-codeplug `finally` treated the exception like a bug: it wrote a failure log, which
     also deletes the previous run's CSVs/zip (_write_failure_log()). Now a
     ZoneCheckCancelled there only prints "Generation cancelled; previous output kept." and
     leaves the files alone; the exception still ends the run. The message no longer claims
     "superseded by a newer build", which was only true for the live preview.

541. **One codeplug's unexpected error no longer ends the whole generation run.** Owner
     report: after a run, PD985's tab showed an old "build cancelled" traceback. Cause: the
     D890UV codeplug before it hit an unexpected error (RepeaterBook rejected a newly entered
     API token, HTTP 401). cpgen.main()'s per-codeplug `try` had only a `finally`, so the
     exception left main() after writing D890UV's failure log; every later codeplug was never
     built and its folder kept an earlier run's output, which the viewer showed as if it were
     this run's result. Now an `except Exception` records the traceback as that codeplug's
     failure (same failure log as before) and the loop continues. ZoneCheckCancelled is
     re-raised (window closed: stop the run, #540); BaseException (Ctrl+C) still ends it.

542. **RepeaterBook: HTTP 401 stops requests for that token; a URL is never sent as token.**
     Owner report: after the app approval the page address (https://...php) was pasted into
     the token field; every country then got HTTP 401 "auth_invalid / Invalid token header
     format", raised as a plain RepeaterBookError, which failed the codeplug. A 401 can never
     succeed for the same token, and retrying it per country only risks the app token, so it
     now counts like an explicit "Stop retries": the credentials marker (fingerprint of
     token + User-Agent) is written and the run continues without RepeaterBook data; a new
     token lifts it. A token containing "://" is refused before any request.

543. **Cache refreshes are spread over the 7 days before expiry.** Owner request: every
     country of one generation run is downloaded at once, so with a hard TTL they all
     expired on the same day and had to be fetched again together - RepeaterBook allows only
     5 regions per rolling 24 h (app agreement). `source_cache.refresh_age_days()` moves each
     download's refresh to a random point in the last min(7 days, TTL/4); the random draw is a
     hash of file name and mtime, not `random`, so every check and every process agrees until
     the file is rewritten (a fresh draw per check would flip it between fresh and stale).
     It is never later than the TTL. RepeaterBook still deletes a file only at its 30-day
     retention limit (`_may_keep()`), so a refresh blocked inside the window falls back to
     the cached copy. The five copies of the freshness check now share `is_cache_fresh()`.

544. **A release becomes "latest" only once its Windows installer is uploaded.** Owner
     request: QUICKSTART links the installer directly via
     `releases/latest/download/cpgen-windows-setup.exe` (a stable asset name, no version).
     The workflow used to publish the release first and attach files 18-40 minutes later, so
     that link answered 404 after every tag (checked right after v0.0.34). `create-release`
     and every upload now pass `make_latest: false`; `build-windows` runs `gh release edit
     --latest` after its upload. If the Windows build fails, the previous release stays
     latest and the link keeps working.

545. **Every release asset has a version-free name; "latest" waits for all builds.** Owner
     request: direct latest-download links for every platform in QUICKSTART. A
     `releases/latest/download/<file>` link needs a stable file name, so the .deb/.rpm
     files lose the version (`cpgen_<distro>_amd64.deb`, `cpgen-<distro>.x86_64.rpm`); the
     package metadata still carries it, and `apt`/`zypper install ./file` do not care about
     the name. Supersedes #544's "build-windows marks latest": a separate `mark-latest` job
     needs all three builds, because Linux finishes up to 20 minutes after Windows and
     macOS sometimes gets no runner at all - marking latest after Windows would point the
     Linux/macOS links at missing files. A failed platform build now keeps the previous
     release latest for every platform.

546. **One assembly path for generation and simulation (`cpgen.assemble_codeplug()`).**
     The assistant plan needs "what if" numbers for proposed config changes. A second,
     lighter pipeline would drift from the real one, so `main()` was split: everything up to
     the manufacturer's files is `assemble_codeplug()`, shared by `main()` and
     `codeplug_advisor.simulate()`. A simulation passes `live_extras=False` (skips cluster
     roaming, static talkgroups and heard contacts - minutes of per-repeater BrandMeister
     look-ups that no proposal changes) and runs under `radiohorizon_zones.cached_only()`;
     an uncached coverage zone repeats the simulation without coverage and marks the result
     approximate. The radius write-back stays in `main()` only: a simulation never writes.

547. **Limit usages are data; `_check_device_limits()` only words them.**
     `codeplug_analysis.limit_usages()` returns every limit's used/max rows (per-item limits:
     rows over the limit plus the largest item, so headroom is always visible).
     `_check_device_limits()` turns the violating rows into the exact messages it printed
     before (verified against the old function on synthetic over-limit codeplugs), and
     `CodeplugLimitError.usages` carries the rows. Diagnosis, recommendations and the MCP
     server read the rows, never the log text.

548. **Every config write goes through `config_store`.** One writer: cross-process lock,
     optional hash check against the state a change was computed on (`ConfigChangedError`),
     `.bak` copy, atomic write, secrets encrypted. GUI saves, `config.save_raw_config()` and
     the MCP server use it. Changes are logged to `<config>.changes.jsonl` (actor, i18n
     summary, reason, diff) - transparency for a user who wants control (T3).

549. **Recommendations are deterministic and need no model.** `codeplug_advisor` builds
     candidates from where the load comes from (country zones, countries, geo radius x0.7,
     OV neighbour degree, OV/district zones), simulates each, and combines the closest
     non-fitting one greedily (up to 3 steps), because single changes often fit only by
     dropping a whole country. Ranking: fits, overload, channels lost, steps. Expansions
     keep a 10 % reserve on channels and zones (owner: "Reserve ~90 %"). The GUI tabs and
     the MCP tools call the same functions; an LLM only explains and chooses.

550. **Applied recommendations are unsaved and undoable.** `MainWindow.apply_config_change()`
     pushes the `collect()` state on an undo stack, loads the new mapping with `_populate()`
     and leaves saving to the user (Bearbeiten > rückgängig/wiederherstellen, Strg+Z/Y; a
     focused text field keeps its own Ctrl+Z). The staleness check before applying compares
     with `_without_ui_state()`; a lazily built codeplug zone editor adds default keys to
     `collect()` and would otherwise always look changed.

551. **Pin "never include" is a zone key (`exclude_repeaters`).** It filters the repeater
     pool after `collect_all_repeaters`, so the preview map and `explain_repeater` still see
     the repeater and can name the pin as the reason. It stays in `zone_filters` and is
     stripped from `generate_zones()`'s keyword arguments. The GUI writes it even with
     expert mode off, so a pin set by a tool survives a save.

552. **The MCP server is stdio-only, file mode, mcp 2.x.** No port, no login: the client
     starts `cpgen-mcp` itself. Writes need a proposal id whose base hash still matches the
     file; the instructions require showing the diff and the user's consent first. cpgen's
     prints are redirected to stderr during a tool (stdout is the protocol). Handled
     refusals are raised as `ToolError` so the model sees the reason. Generation can be
     switched off (`--no-generate`, `CPGEN_MCP_ALLOW_GENERATE=0`) - not a config key: an
     unknown top-level key would make the GUI offer to delete it. Until the GUI bridge
     (phase 3) exists, a write here is not seen by a GUI with unsaved edits; the
     instructions tell the model to ask the user to close or reload the GUI.

553. **An explicitly imported global geo zone is always enabled in the importing codeplug
     (partly overturns #385(b)).** `_add_included_global_zones()` copied the global entry
     unchanged, including `enabled: false`. A global zone switched off only so it stays out
     of the global set, then picked by name in a codeplug's "include_global_geo_zones",
     showed on the preview map but was silently dropped by `generate_zones()` - a VR-N76
     with six picked zones got one. The pick itself is the user's "on": the imported copy
     gets `enabled: True`; the global entry stays untouched. To leave a zone out of a
     codeplug, remove it from the pick list.

554. **Radio Horizon keeps a per-repeater verdict beside the whole-zone result.** The
     zone-result key contains the whole candidate set (1,100-1,800 repeaters per zone), so
     one refreshed repeater (DB0BW moved a few metres) re-checked five zones for minutes,
     with every path loss cached and four of five results unchanged. A candidate's verdict
     depends only on its own key and the zone geometry/parameters, never on the other
     candidates, so `verdicts-<digest>.json` (key without the candidate set) is reused and
     only new or changed repeaters are evaluated. The whole-zone key stays as it is (its
     hit skips even the candidate catalog). Skipped candidates store no verdict, so they
     are retried. Both files live in `radiohorizon-zone-result/`: the cache dialog clears
     them together, and `ZONE_RESULT_CACHE_VERSION` invalidates both.

555. **OV (DOK) zones are never split either (overturns the per-OV chunking kept in the
     Distrikt entry and #243).** Owner: "es soll eine Zone werden mit dem Kern-OV und allen
     Nachbarn n-ten Grades". An oversized OV zone (A07 Karlsruhe on a PD755 UHF: 253
     repeaters, 215 of them from radio coverage, degree 3) was chunked by callsign prefix
     into 23 zones of ~18 channels - unreadable on the radio and 23 scan lists against a
     limit of 32. `_build_dok_voronoi_zones()` now passes `allow_split=False` like the
     Distrikt builder: one zone, a warning, and `cpgen._check_device_limits()` refuses the
     codeplug ("Max. Kanäle in einer Zone"); the recommendations then offer a lower
     `dok_neighbor_degree` or removing the zone. #243's split-zone GPS-roaming handling no
     longer applies to OV zones.

556. **Recommendation simulations reuse what does not change between variants.** Profile of
     one PD755 UHF simulation (11 countries, 57 OVs): 137 s, so 37 variants took over an
     hour. (a) `_SingleFileSource.fetch()` parsed the whole file once per country (HearHam
     ~2.8 s each) - now parsed once per file version (path + mtime) and grouped by country,
     every caller gets a deep copy because the merge changes repeaters in place. (b)
     `codeplug._assign_nearest_site()` made 16.8 million `_haversine_km()` calls - now
     numpy-vectorized over the sites, same formula, argmin keeps min()'s tie-break. (c)
     `cpgen.country_repeater_memo()` keeps each country's merged list for one advisor session
     (copies again). Result: 25 s for the first simulation, 13 s for each further one, zones
     identical to a fresh run. (a) and (b) speed up generation and the map preview too.

557. **Recommendations run in an app-wide background queue and are remembered per
     codeplug.** Owner: after a generation the conflict resolution starts by itself for every
     refused codeplug, the GUI stays usable, and the results are offered again on reopening
     while the codeplug is unchanged. So the computation moved out of `RecommendationsWidget`
     into `_RecommendationRunner` (one job at a time - each variant is a full assembly, two
     in parallel only compete for the CPU); closing the viewer no longer cancels it (before,
     it did). "Unchanged" is `codeplug_advisor.advice_key()`: the config as the widget would
     compute on (form incl. unsaved edits, without the section fold state) plus the view
     snapshot's mtime/size, i.e. the generation run - a new generation can bring other live
     data, so an old result is not offered for it. The file stores each proposal's whole
     config (needed to apply it) with `config.encrypt_secret_fields()`, never API keys in
     plain text in the output folder. A cancelled or failed run is not stored.

558. **The GUI generates codeplugs in the background after the planner, per codeplug.**
     Owner: interactive generation is slow, so compute as much as possible ahead (README
     ground rule). `_BackgroundGenerator` starts when `radiohorizon_background` reports
     "done", from the saved file only (generation reads the file; unsaved edits wait), one
     codeplug at a time via `cpgen.main(only=...)` (owner variant B over one run for all:
     an interruption loses at most one codeplug). Up to date means `generated-from.json` in
     the codeplug folder matches `_codeplug_fingerprints()`: global settings + the
     codeplug's own entry + today's date - editing one codeplug requeues only it, a global
     edit all, a new day all (live data). Manual and background runs both write the marker.
     Any `HALTS_BACKGROUND` worker start cancels the running codeplug (cooperative, Rust
     killed), and the planner leaving "done" does too; a manual generation of another
     codeplug waits until the cancelled one stopped writing. Owner variant C: a manual
     generation of exactly the running codeplug with the same fingerprint adopts the
     background worker (its dialog connects to it; "Abbrechen" cancels it) instead of
     computing twice. The worker is `HALTS_BACKGROUND = False` (it must not stop the planner
     it follows, else foreground_finished() would replan and loop) and does not redirect the
     process-wide stdout. Refused codeplugs get recommendations only when the queue is empty:
     the advisor is foreground work and would interrupt the next codeplug.

559. **Auto-save one minute after the last change, with a hash check.** Owner: save without
     asking once the form stayed unchanged for a minute; default on, switchable only in
     expert mode (`auto_save`), always on without it. It rides on the existing two-second
     form-watch timer (one `collect()` digest for planner and auto-save, not a second
     timer). Unlike the explicit "Speichern", auto-save passes `expected_sha256` - the hash
     of the file as the GUI last read or wrote it (`_GUI_KNOWN_FILE_SHA`, kept by
     `save_yaml()` and `load_file()`) - so a file changed by the CLI, `cpgen-mcp` or an editor
     is never silently overwritten every minute; the status bar says so instead. It shows no
     dialog ever: no file yet (Save As), a form that would not validate, or an error leave the
     form unsaved, and each form state is tried once.

560. **OV and Distrikt zone coverage is computed per OV cell and united.** Owner: OV cells
     are quasi-static; a zone grown by its neighbours should take their known repeaters
     instead of computing the larger area again. Before, the coverage caches (zone result
     and per-candidate verdicts, #554) were keyed by the merged outline, so every neighbour
     degree, every neighbouring OV zone and every Distrikt computed the same cells under a
     new key. Now `select_repeaters_for_zone_parts()` checks each OV cell as its own zone and
     returns the union. Exact, not an approximation: acceptance is "at least one support
     cell reaches the quality" (also with the coarse-parent shortcut, whose parent decides
     the same way for each part that contains its children), the support cells of a union
     are those of its parts, and inside any part means inside the union. Verified on T01
     with degree 1 (real DEM, 40 candidates): identical selection merged vs. per cell; degree
     2 then computed only the 10 new cells. Cost: a new cell may evaluate a candidate its
     neighbour already accepted (no early stop across parts) - paid once per cell, then
     cached. Not shipped precomputed: results depend on device parameters, minimum quality
     and live repeater data, and the path-loss cache is gigabytes.

561. **Shipped per-OV-cell reachability list, keyed by the cell's verdict digest.** Owner:
     DOK data is quasi-static and should be shipped ("pro DOK die erreichbaren Relais mit
     paketieren"); decisions: callsign plus band, only a new user's default settings, all
     countries within 350 km of a German OV cell, built monthly on main by a GitHub Action
     with keyless sources only, result as a PR. `data/dok-reachable.json` maps
     `radiohorizon_zones.zone_verdict_digest()` of each OV host cell (outline + stations,
     heights, quality, algorithm) to the reachable callsign/band pairs, plus one `known`
     list. Keyed by digest, not by DOK: a changed DARC-DOK.yaml, setting or algorithm makes
     the entry silently not apply, never wrong. A fallback layer, not a cache seed: own
     verdicts always win, a callsign/band not in `known` is computed live, and a result that
     used shipped verdicts is not saved as a whole-zone result - so a new package replaces
     the old answers at once and nothing stale lands in the user's cache. The list's own
     build passes `use_shipped=False`. Callsign plus band accepts that a repeater moved
     within its band keeps its old answer until the next list.

562. **Country borders join every feature of one ISO code.** Natural Earth has two "FR"
     features (France and Clipperton Island); the later one replaced France, which then lay
     ~11,000 km from Saarbrücken - the comparison's location check and the DOK list's country
     selection lost it. `country_borders.country_features()` joins all parts into one
     MultiPolygon.

563. **The Rust worker's terrain tiles are a bounded LRU.** The tile map was unbounded on the
     premise of a short-lived batch CLI; the worker is now persistent (`--protocol jsonl`).
     Twelve local DOK-list shards grew to ~1-1.3 GB each and filled a 32 GB machine. Now at
     most 32 decoded tiles (~1.6 GB) by default, `CPGEN_DEM_MAX_TILES` lower for many
     parallel workers; measured 0.7 GB per worker with 12. An evicted tile still in use stays
     alive through its `Arc`; fewer tiles cost re-decoding, never a different result.

564. **macOS builds fall back to Intel; "latest" no longer waits for macOS.** Since November
     2026 GitHub's hosted macOS arm64 pool often has no capacity: the job waits ~15 minutes
     and is cancelled ("The job was not acquired by Runner of type hosted even after multiple
     attempts", notice "capacity constraints"), no step runs. v0.0.32-0.0.35 got no macOS
     packages, and with #545 v0.0.35 (a first-run crash fix) never became latest, so the
     download links kept the broken v0.0.32. Now `build-macos-intel` (`macos-26-intel`, not
     affected) runs the same composite action when the arm64 job did not succeed - Intel
     builds run on Apple Silicon through Rosetta - and, owner's choice, a release becomes
     latest once Windows and Linux are uploaded. Supersedes #545's "waits for all builds".
     The Intel images end with macOS 26's x64 support (2027); revisit then.

565. **macOS: three parallel builds, macOS 15 as the floor, pinned mac wheels.** Owner:
     build macOS 26 arm64 (`macos-latest`), macOS 27 arm64 (`xcode-27`) and macOS 26 Intel
     (`macos-26-intel`) in parallel (a matrix with `fail-fast: false`; GitHub has no
     macOS 27 Intel image). Both arm64 jobs make the same `cpgen.dmg`: the first to upload
     wins, the other skips - a second capacity-starved runner no longer means no package.
     Intel gets its own names (`cpgen-macos-intel*.{dmg,zip}`), which the update dialog
     prefers on an Intel Mac (not under Rosetta). Owner: only macOS versions Apple still
     maintains (15, 26, 27), so `MACOSX_DEPLOYMENT_TARGET=15.0`. The wheels' real minimum
     (LC_BUILD_VERSION, not the wheel tag): PySide6/shiboken6 6.12 need macOS 26 despite
     their `macosx_14_0` tag, 6.11 needs 15.0 - so macOS stays on `PySide6<6.12`. Intel Macs
     get no x86_64 wheels from cryptography >= 49, h3 >= 4.4, numba 0.68/llvmlite 0.50: pinned
     to cryptography<49 and h3<4.4 there, numba left out (radiohorizon falls back to Python).
     These pins hold those platforms back from fixes: a security alert on one of them needs
     a decision (drop Intel, build from source, accept) - Windows/Linux stay unpinned.

566. **The preview reuses the generation, not the other way round; approximate variants
     compare with an approximate baseline.** A generation leaves `view-snapshot.json` and
     `generated-from.json` (fingerprint of global settings + the codeplug entry + today's
     date). When the preview's config gives the same fingerprint, "Kanäle berechnen" seeds
     the map from that snapshot instead of computing (owner). The reverse - generation
     taking the preview's result - is not done: the preview keeps map rows only, a
     generation needs the full codeplug objects plus live BrandMeister data; what both
     share already is the per-cell coverage cache (100 % hits after a preview). In the
     advisor a variant whose coverage is not cached runs without coverage; comparing it
     with the baseline including coverage made a bigger OV degree look like a loss, so it
     is compared with the baseline computed without coverage (computed once) and marked.

567. **AI integration edits other tools' files only with a backup and only when they parse.**
     Owner: a menu that writes the MCP entry into each tool's own config, with a backup to
     revert to. `ai_integration` adds or replaces only the `cpgen` server, keeps every other
     key, writes atomically, and keeps the first original as `<file>.before-cpgen.bak` (or an
     `.absent` marker) - later installs never overwrite that backup, so "Rückgängig" always
     returns to the state before cpgen, at the price of losing the tool's own edits since.
     A file that is not plain JSON (VS Code's JSONC) is refused rather than rewritten without
     its comments; Codex's TOML is checked with `tomllib` before and after. User scope only
     (Claude Code `~/.claude.json`, VS Code user `mcp.json`), so it works in every project.

568. **The PDF is re-rendered only when its inputs change.** Owner: "PDF-Doku nur bei
     Änderungen neu generieren" - one map page per zone made it the slowest step of an
     unchanged run. `cpgen._pdf_fingerprint()` hashes the view snapshot without
     `source_config_sha256` (that hash changes with any edit anywhere in the config file),
     the map type and the renderer (`codeplug_pdf.py` bytes, else `APP_VERSION`); it is kept
     in `.pdf-source.sha256` beside the PDF, outside the zip. A PDF rendered while map tiles
     could not be fetched stays until the next real change - accepted.

569. **The DOK list workflow runs 48 shards, not 16.** Locally 8 workers on 16 threads did
     about 28 cells/h, so a 4-core runner manages roughly 5-7 cells/h (estimate, not yet
     measured in CI). 16 shards meant about 60 cells each, 9-12 h, far beyond the
     350-minute job limit, which would lose the shard. 48 shards give about 20 cells
     (3-4 h); free accounts run 20 jobs at a time, so the run comes in three waves.

570. **The merged country repeater list is stored and reused.** Owner: every generation
     merged every country again from the source caches (about 60 s for 11 countries) and
     repeated all its warnings, though nothing had changed. `repeaters.cached_country_repeaters()`
     pickles the result under `<cache_dir>/merged_repeaters/` with a key over the source
     caches' mtimes (`repeater_sources.cache_fingerprint()`), the source settings, the manual
     channels and the code (all `python/*.py` plus `data/*.yaml`; packaged: `APP_VERSION`).
     It is used only while every covering source would answer without a download
     (`RepeaterSource.cache_fresh()`); otherwise the normal fetch refreshes the expired source
     first - reusing it there would freeze a source's data forever. `cpgen.main()` also runs
     inside `country_repeater_memo()`, so several codeplugs over one country merge it once.
     A reused list prints no merge warnings; they reappear when a source changes.

571. **Non-default Radio Horizon values are shown in the window, with a reset button.**
     Owner: a warning in the calculation and generation windows, not only in the log, when
     a codeplug's parameters keep the shipped DOK list from serving its DOK/Distrikt zones.
     `radiohorizon_zones.shipped_list_mismatches()` compares `coverage_assumptions()` and each
     DOK/Distrikt zone's quality with a new user's defaults (the list's own build settings),
     so both windows and any later check share one rule. `config_tools.reset_radio_parameters()`
     writes explicit defaults: in expert mode into that codeplug only (`radiohorizon_device`,
     `radiohorizon_repeater`, its quality) - a global reset would change the owner's other
     codeplugs (roof antenna, 50 W) too; without expert mode the globals, which are then the
     codeplug's. Applied like a recommendation: into the form, undoable. Owner: the reset
     restarts the run at once - "Kanäle berechnen" in the codeplug's rebuilt tab (from the
     form, unsaved); a generation saves first (it reads the file) and starts only after the
     cancelled run's worker has ended, so two runs never write one output folder.
     Also: native workers start with `CREATE_NO_WINDOW` (`radiohorizon_worker.child_process_flags()`);
     without a console (packaged app, VS Code internal console) every worker start opened a
     black console window.

572. **A failed source download is not retried for 6 hours.** Owner, about Open Repeater's
     HTTP 429: every run asked again, was refused again, warned again, and the refusal kept
     the stored merged country list (#570) from being used. `source_cache.JsonFileCache`
     writes a `<file>.failed` marker; for `RETRY_AFTER_FAILURE_S` the cache counts as fresh
     (a stale file is used, a missing one stays missing) and `get()` tries no download.
     A forced refresh (cache dialog) ignores the marker, `invalidate()` deletes it. Also
     applies when offline - a refresh in the cache dialog is the way out.

573. **The channel map fits to the checked zones' repeaters, not only their shapes.** Owner:
     "zoom auf alle relais in der zone, nicht auf die zone selbst" - a GEO zone's Radio
     Horizon members lie far outside its circle. `_build_map_html(fit_points=...)` adds the
     visible channels that belong to a checked zone; `fit_to_zones_only` stays, so "alle
     Kanäle" still does not zoom out to whole countries.

574. **A form change refills only what changed, and the radio reset writes where each value
     comes from.** Owner: "Auf Standard zurücksetzen" rebuilt every codeplug tab behind a
     progress window and lost unsaved edits ("einfach den Parameter setzen"), and it
     switched a codeplug's own zone settings on. `MainWindow._populate_changes()` compares
     the `collect()` mappings: changed codeplug entries go to
     `CodeplugsEditor.replace_entry()`, changed `zones`/`radiohorizon`/`radiohorizon_device`
     to their global tabs; any other changed key still takes the full `_populate()`.
     `config_tools.reset_radio_parameters()` writes the device, repeater and quality values
     into the codeplug only where it already has its own value (expert mode), otherwise
     globally - a codeplug without its own value inherits the global one. The warning
     (`shipped_list_mismatches()`) names each value local or global by the same rule.

575. **Open Repeater waits a day after a failure; its shift may be in kHz.** Live check: HTTP
     429, the 30 requests per key and day were used up (one per country, plus the access
     check's forced reload). A 6 h wait (#572) asks again the same day and only uses up the
     next day's quota, so `JsonFileCache` takes `retry_after_failure_s` and the source passes
     `openrepeater.RETRY_AFTER_FAILURE_S` (24 h). The API mixes units: Germany `offset`
     -7.6 (MHz), Italy 5000 (kHz); `openrepeater.offset_mhz()` reads 100 and more as kHz,
     100000 and more as Hz - no amateur repeater shift reaches 100 MHz.

576. **A geo zone takes over what OV cells wholly inside it reach.** Owner: "die Geo-Zonen
     sollten die beinhalteten DOK-Zonen nutzen". Exact under the acceptance rule (at least
     one support cell reaches the quality): the H3 cells of an OV cell lying wholly inside
     the zone are support cells of the zone too, so a repeater accepted for that cell - own
     cached verdict or shipped list, same parameters - is accepted for the zone. Only
     "reachable" carries over; the zone has more cells, so the rest is still computed.
     `select_repeaters_for_zone(contained_parts=...)`, filled by `cpgen` with every OV cell
     for geo zones. A shipped verdict keeps the whole-zone result unsaved, as in #561.

577. **Computing-intensive zones are named in the calculation and generation windows.**
     Owner: warn and say what to do instead, Germany (precomputed OV cells) apart from
     abroad. `radiohorizon_zones.expensive_zone_hints()` names each enabled geo zone with
     coverage: in Germany an OV zone with neighbours, abroad a smaller radius or coverage
     off. Germany is read from the point text (country after the last comma) or a rough box
     around coordinates - a hint, no geocoding. Information only, no button: which zones
     to keep is the user's choice. OV/Distrikt zones off the shipped list stay with #571.

578. **The merged-list code stamp covers only code the merge runs.** Owner: after a restart
     every country was merged again. `_code_stamp()` hashed every `python/*.py`, so editing
     the GUI or the Radio Horizon code invalidated all lists. Now the local import closure
     of `repeaters` and `repeater_sources` (import lines, also inside functions; a regex,
     since a full parse took 0.8 s), without `i18n`/`country_names` (display only). A
     packaged build still uses its version.

579. **The merged list is stored per country, without the manual channels.** Owner: "global
     pro Land cachen". The key of #570 held the codeplug's manual channels, so codeplugs with
     different own channels each merged every country. `merge_country_sources()` (the
     expensive part, the same for every codeplug) is stored by `cached_country_sources()`;
     `add_manual_channels()` puts a codeplug's own channels on top of a fresh copy. The
     run memo in `cpgen` is keyed the same way. The GUI's map workers use the stored list
     too instead of merging again.

580. **The log names the repeaters the shipped DOK list does not cover.** Owner: show in
     calculation and generation how many are not covered because they are only in sources
     the list does not contain. The cloud build reads keyless sources only (#569), so a
     repeater only in repeatermap.de, RepeaterBook or Open Repeater has no shipped verdict
     and is computed locally once. `ZoneRepeaterResult.unshipped_repeaters` (per cell,
     united over a zone's cells), `unshipped_summary()` splits them by `Repeater.sources`
     against the list's own `meta.sources`: only in missing sources (counted per source) or
     anything else (another callsign/band, new since the build). Per cell DEBUG, per zone
     and per codeplug INFO.

581. **[RadioFoundry](https://radiofoundry.org) gets qdmr YAML only, built from OpenGD77's tables.** Owner: add
     RadioFoundry with its radios, limits and features. Its Codeplug Editor opens qdmr 0.15
     YAML (documented, carries DMR data); its own CSV columns are undocumented and its import
     removes every record missing from the file, so cpgen does not guess them, and OpenGD77
     CSV is no documented import. The firmware's limits equal OpenGD77's (`codeplug.h`: 1024
     channels, 68 zones of 80, 1024 contacts, 76 lists of 32, names 16), so
     `RadioFoundryModel` subclasses `OpenGD77Model` and the builder reuses
     `opengd77.OpenGD77`; `qdmr.build_document()` was split out of `build_files()` so the
     YAML has one writer. A zone over its limit is refused (per-zone check), since the
     import keeps the first 80 channels without a word. No scan lists or roaming zones (the
     import drops both; the radio scans a zone and roams per zone); FM APRS only, the APRS
     name and comment cut to 8 and 23 characters. Models: only radios RadioFoundry lists as
     running on the radio (plus the partly tested AT-D578UV); MD-380 one model per band
     image, without APRS; RT10 33 cm with 16 channels per zone (16-position knob, the rule
     of the GD-77S).

582. **RadioFoundry radios are programmed by cable through the open-firmware CPS protocol,
     from cpgen's own YAML.** Owner: "mach den generierten codeplug per knopfdruck
     installierbar ähnlich wie beim N76", and "nimm alle geräte auf, auch die unfertigen".
     The radio's shim (`core/cps/cps_openfw.c`) speaks the open-firmware CPS protocol, which
     RadioFoundry documents (`docs/spec/open-firmware-cps.md` 1-2, 7) and its
     `cps_client.py` and web editor use; qdmr's own writer reads the radio first and fails
     against RadioFoundry (`codeplug_port.py`), and dmrconf would be an extra install. So
     `radiofoundry_image.encode()` writes the generated YAML into the image read from the
     radio, and `radiofoundry_cps` writes the changed sectors back with read-back. cpgen
     owns channels, zones, contacts, RX lists, APRS records, radio name and DMR ID and
     replaces them whole (channels from the editor's blank record, since numbers shift);
     everything else stays as read, and the settings area at 0xE000 is never written. The
     shim takes physical addresses, so each model carries its board's `openfw_eeprom` as
     `cps_offset`; a radio without a board has None and no cable transfer. Unfinished ports
     are offered with a `status`, a generation warning and a note in the "Actions" tab.
     First tested on a GD-88 on a programming cable: 121 KB read in 12 s, 16 sectors written
     in 13 s, the codeplug shown after the restart.

583. **The background precomputes every OV cell by default, with the user's own sources.**
     Owner: "Lokale Vorberechnung aller DOKs / nur Zonen in den aktuellen Codeplugs ...
     vorhandene Daten ergänzen mit Relais, die durch lokal vorhandene API-Keys hinzukommen.
     Das soll der Default sein." The shipped list is built without API keys, so every DOK
     zone computed RepeaterBook/repeatermap.de candidates live. After the codeplugs, the
     planner now computes each OV cell through `dok_reachability.compute_cell()` (shared
     with the list's build) with `use_shipped=True`: shipped verdicts stay, only the
     unknown repeaters are computed, and their verdicts land in the cache every DOK zone
     part reads. One pass per Radio Horizon parameter set the codeplugs use, at the
     default quality. The setting lives in the config file
     (`radiohorizon_background_scope`) like the other planner settings, so the planner
     process reads it with the plan source.

584. **OpenGD77 radios on STM32 get the cable/USB transfer of RadioFoundry.** Owner: "Am USB
     hängt jetzt noch ein RT3S mit OpenGD77. Bau dafür auch einen Codeplug-Installer analog
     zum GD88". RadioFoundry implements OpenGD77's open-firmware CPS protocol and image
     layout, so `radiofoundry_cps`/`radiofoundry_image` write OpenGD77's
     `qdmr/codeplug.yaml` unchanged; `OpenGD77Model.cps_offset` (0) enables it for the
     STM32 radios only. The MK22 radios keep a real EEPROM written with `W` 4 and an
     unshifted flash image (open-firmware-cps.md 7.1) and get no transfer until that is
     built. OpenGD77 answers at most 2045 bytes per read: the sector read-back after a
     write asked 3968 bytes at once and failed on the RT3S, so every read now goes in
     `READ_BLOCK` pieces (`CpsLink.read_range()`).

585. **An OV zone over the zone limit is proposed as a sorted geo-zone.** Owner: "Landau und
     Wasgau ... als kleine GEO-Zone ... GEO-Zone im Radius des Umkreises des DOKs, nach
     Abstand sortieren und entfernte Relais weg". A single-point geo-zone with
     `sort_by_distance` already keeps its nearest channels when it overflows (coverage
     extras included), an OV zone cannot be cut. The advisor offers, for each OV zone over
     `channels_per_zone`, a geo-zone at the mean of its cells' vertices with the radius to
     the farthest vertex (`codeplug.enclosing_circle()`), replacing the OV zone.

586. **A codeplug's folder name maps unsafe characters to "-" instead of skipping it.**
     Owner: "slash im devicenamen ist erlaubt. sinnvoll auf dateinamen abbilden". The
     path check of #518 skipped "DB9CR-GD77/RT3S" with only a log line, and the GUI kept
     showing the September output as if freshly generated. `codeplug.output_folder_name()`
     (one function, used for folder, zip, PDF name and every GUI and MCP lookup) turns
     each run of characters outside letters, digits, space and `_ . + -` into "-"
     (DB9CR-GD77-RT3S); `is_safe_output_name()` still refuses "..". Name lookups accept
     either form (`same_codeplug_name()`), because the viewer and recommendations know only
     the folder. Two codeplugs whose names map to one folder: the later one is refused, as
     it would overwrite the first.

587. **One channel for a DMR repeater on several networks; unusable source entries dropped.**
     Owner, on a crowded B06 zone: "Mehrere Kanäle für gleiches Relais, aber
     unterschiedliches Netz bei gleicher Modulation". DB0FHC-70BM and DB0FHC-70DMR+ were the
     same channel on every radio: contact, timeslot and talkgroup list do not depend on the
     network. `codeplug._merge_identical_dmr_networks()` keeps one channel per callsign,
     RX/TX and color code, names every network ("BMDMR+") and keeps the first as `network`
     (BrandMeister first, for roaming and AnyTone's digital APRS); a different color code
     stays a second channel. Same review: `repeaters.drop_implausible_entries()` (end of
     the country merge, once per country) drops analog entries on the 2 m APRS frequency
     (digipeaters, 16 in Germany) and an in-band entry whose input misses the band-plan
     shift when the same callsign has a band-plan entry sharing its output or input
     (DB0PEG 439.9375/431.3375 beside 438.9375/431.3375). The twin must have a real shift:
     against a simplex twin the first version dropped real cross-band repeaters (OE5XBR).
     Colour code 1 on 69 of 72 digital channels is real data (BrandMeister, radioid.net),
     not a default.

588. **The country loop also drops countries for the zone limit.** Owner, on the RT3S
     log ("Warum verändert sich die zahl der generierten zonen und wird sogar niedriger?"):
     the loop in `cpgen.build_codeplug_channels()` dropped countries only while the channel
     count was over `max_channels`, printing a zone warning on every attempt; at 72 zones
     against 68 it stopped and the hard check refused the run. Country zones are what a
     dropped country takes along, so the loop now runs while channels or zones are over the
     limit, and the per-attempt zone warning is gone (the hard check still refuses a final
     count over the limit).

589. **A country reduced for capacity gets no country zones; no per-device switch-off.**
     Owner: "sind länderzonen beim rt3s sinnvoll? oder lieber auch da ganz abschalten? prüf
     zusätzlich das auch bei allen anderen Geräten und herstellern". Germany has about 1850
     FM/DMR channels on 2 m/70 cm, Italy about 2000: neither fits a 1024-channel radio
     (OpenGD77, RadioFoundry, Hytera), so the country loop (#588) cuts them to their
     geo/DOK/Distrikt zone repeaters - and their country zones then held exactly those
     repeaters again, 25 of the RT3S's 68 zones without a new channel. Switching country
     zones off for every 1024-channel model (as #118/GD77 did) would also take them from an
     Austrian or Swiss user, whose whole country (about 250-280 channels) fits. So
     `generate_zones(no_country_zone_countries=...)` (passed by the loop: the reduced
     countries) builds country zones only for countries kept whole; AnyTone (4000 channels)
     is unchanged. Still open: the loop drops countries from the end of the list, so a small
     country listed after a big one can be dropped although it would fit once the big one is
     reduced.

590. **Cut countries are tried again whole after the country loop.** Owner: "ja einbauen"
     (the open point of #589). The loop cuts from the end of the list, so on the RT3S
     Austria and Switzerland were dropped before Germany was reduced, leaving 274 of 1024
     channels and 13 of 68 zones. `build_codeplug_channels()` now tries every dropped or
     reduced country again whole, in list order, and keeps it when channels and zones fit
     (`_try_generate(trial=True)`: a failed trial is no failure of the codeplug, neither
     printed nor reported). RT3S: Austria, Switzerland and Czech Republic back (986
     channels, 51 zones); GD-88: Austria and Switzerland (895, 43). Costs one zone build per
     cut country, about 35 s for the RT3S's whole run.

591. **RadioFoundry roaming zones are set over the debug link after the transfer.** Owner:
     "kannst du per usb das roaming in einer zone anschalten, wenn sie in cpgen eine
     roamingzone ist". The flag is `roam_zones` in the radio's settings (bit per zone index,
     RadioFoundry `dmr-roaming.md` 5.1), which the CPS shim refuses to write; the radio's
     own menu path is RADIO op 3 (select zone) plus op 26 (zone on/off, stored), so cpgen
     does exactly that over the debug link (`set_zone_roaming()`), then restores the user's
     zone, channel and VFO. Every zone is visited, on or off, because a new codeplug moves
     zones under the old index bits; a flag is written only where it differs, and each
     zone's name is checked first so a bit never lands on another zone. Sites: the firmware
     would take every DMR repeater channel with the same talk target, DMR+ included; cpgen
     sets the per-channel Roaming flag (0x26 bit 0) on the `is_roaming_channel()` ones, the
     rule every renderer follows, and a roaming zone without one is written as no roaming
     zone. A failed roaming step after a verified write is reported, not a failed transfer.

592. **RadioFoundry's APRS frequency is checked after the transfer, and set only when the
     user says yes.** Owner: "beim installieren prüfen ob aprs frequenz korrekt im gerät,
     wenn nicht requester mit instruktionen zur Abhilfe". The debug-link session of #591
     reads `aprs.freq_hz` (view 13) once the radio shows the written zones. A difference is
     expected once per radio (the firmware's first-look rule keeps its own region), so the
     requester names the cause and the menu path, and offers APRS SET (region by frequency,
     else Custom plus the frequency). Not set without asking: the radio's APRS region is its
     owner's setting, and a revert channel may sit on the codeplug's frequency by design.

593. **RadioFoundry C4FM channels: stand-in record plus channel tag, opt-in.** Owner:
     "radiofoundry unterstützt c4fm. bau entsprechende Kanäle, wenn ein Relais das
     unterstützt." The open-firmware record has no C4FM, so a YSF channel is the firmware's
     own safe stand-in (receive-only DMR) plus a kind-103 tag in the codeplug settings area
     (0xE000 "RFKV", `channel-modes.md` 2): the YAML and every other tool see a harmless
     channel, cpgen's transfer writes the tag. The area is read, backed up and rewritten for
     RadioFoundry only; cpgen drops every old channel tag there (they belong to channels it
     replaces, and an old live tag on a same-named channel would turn it into another mode)
     and keeps all other keys byte for byte. A restore writes the area only from a backup
     that holds one, so an older backup can't wipe the radio's keys. C4FM is opt-in
     (`model.opt_in_modes`, the mode filter must name it): on by default it added a channel
     per C4FM repeater and made the owner's GD-88 refuse (three OV zones at 84-86 of 80),
     and an update must not break a codeplug that generated before.

594. **The MCP's zone options come from `generate_zones()`'s signature.** Owner: "Per MCP
     maximale Kontrolle über inhalte generierte Zonen herstellen, Zugriff auf alle
     Eigenschaften eines Codeplugs und dessen Zonen". A hand-kept list of settable keys
     would fall behind the generator; the signature is the list generation itself accepts.
     Excluded are the arguments cpgen computes (repeaters, OV data, coverage extras,
     no-country-zone countries, global contents); added are the keys cpgen reads before
     (`exclude_repeaters`, the `include_global_*` keys). A value must match its default's
     type, since a wrong one would only fail inside generation. Every change is still a
     proposal with a diff, applied only after the user agreed.

595. **RadioFoundry's APRS send-via is a codeplug setting, and backups keep the radio
     settings a transfer changes.** Owner: APRS "senden über" from the codeplug ("Ja,
     bauen", default analog), and for the device tests "Einstellungen ausserhalb des
     Codeplugs wie roaming auch sichern und zurücksichern". Send-via and the DMR destination
     live in the radio's settings (`aprs_misc`, `aprs_dmr_dst`), not in the image, so the
     transfer sets them over the debug link's APRS SET (fields 9 and 10), only where they
     differ. The DMR destination is the BrandMeister APRS talkgroup from `aprs_talkgroups`,
     since the firmware's default (310999) is the US gateway. The setting is a backend field
     (`RadioFoundryConfig.aprs_via`, a flat codeplug key), shown only for a model with
     `aprs_send_via`, and written only for one, since another backend's config would refuse
     the key. A transfer now changes roaming flags, send-via and (on request) the APRS
     region: radio settings that neither the `.bin` nor its restore bring back. So a backup
     first reads them (every zone walked as the roaming step does, then put back on the
     user's zone) into a `.settings.json` next to the `.bin`, and a restore sets them again
     after its reboot. A firmware without the debug link still gets its image backup, with
     the reason logged, rather than no backup at all. Tested on the owner's GD-88: a radio
     whose area was blank (0xFF) kept a C4FM tag after the restore, since the restore only
     wrote areas with the RFKV magic. The `.settings.json` now says the area was read
     (`settings_area`), and such a blank area goes back as a valid area with no entries:
     the firmware keeps its own sector against a blank one on purpose
     (`codeplug-settings.md` 6, so tools without the area never erase keys), and the
     read-back verify then fails.

596. **Full zones are cut by coverage share, and OV/Distrikt zones are cut at all.** Owner:
     "Worst-reachable instead of farthest when cutting zones ... Die, die von am wenigsten
     Sechsecken erreicht werden in der zone?", then "Beides": coverage share by default,
     distance as a zone setting (`cut_full_zones_by`). Ranked by share of the zone's
     hexagons reaching the repeater at the zone's minimum quality, then mean quality over
     those, then distance: "best" keeps a repeater excellent in one corner, "worst" is 0 for
     nearly every repeater of a large zone, and the mean alone puts a repeater heard weakly
     everywhere above one heard well in half the zone. The share is computed per full zone
     (`radiohorizon_zones.coverage_shares()`, own cache), not read from the precomputation:
     that never evaluates inside repeaters and stops at a candidate's first reaching cell.
     Only a full zone pays, at the adaptive hex resolution. It overturns #555's "an
     oversized OV/Distrikt zone is refused": the owner wants it cut, and every cut is
     reported (log, map note), so it is no silent truncation; calling and OV round-table
     channels are never cut. A single-point geo zone with `"distance"` keeps its old rule
     (cut only with `sort_by_distance`, else refuse), so that setting is the previous
     behaviour; with `"coverage"` and no ranking (no Radio Horizon, cached-only preview) it
     cuts the farthest rather than refuse.

597. **The map pickers' zone fill rebuilds the preview quietly.** Owner: under the DOK map,
     the fill of every zone, red past the maximum, "calculating" until known. The fill is
     read from the map data the preview shows (zone payloads plus `zone_channels`), not
     from the worker's codeplug, because a result seeded from a generation snapshot or the
     preview cache has no codeplug; only the "(cut)" mark needs a live build. A click
     starts `start_build(show_log=False)` after 1.5 s: the picker is modal, so the usual
     log window would open behind an input block and could not even be cancelled; the
     line itself says "calculating…". A 1 s timer reads the panel's state, since the panel
     has no signal for "result dropped" and the read is a cached dict.

598. **A source position far outside its country is dropped before merging.** Owner:
     DOK zone -A07KARLSRUHE listed France, Germany and Italy. France was real (Alsace
     repeaters in reach); Italy was HearHam's IR0EO (Arbus, Sardinia) at 49.52 N 8.54 E
     near Mannheim. The source comparison already flagged such positions
     (`location_outside`, #26 of its version list) but the merge still used them. Now
     `_drop_positions_outside_country()` forgets coordinates more than
     `OUTSIDE_COUNTRY_KM` (30 km) outside the repeater's country, per source and before
     clustering, so another source's position still wins; with none the repeater keeps
     its country zone only. Dropped, not moved: there is no right position to move it to.

599. **APRS send-via is one setting for AnyTone and RadioFoundry; the BrandMeister APRS
     talkgroup defaults from the callsign's country.** Owner: "Funk: alle Kanäle FM und DMR
     senden normales APRS; DMR: alle senden DMR; Beides: FM-Kanäle Funk, DMR-Kanäle DMR;
     Voreinstellung immer nur FM". So the old AnyTone default, a DMR channel reporting
     digital whenever a talkgroup resolved, is now "both", and the default "rf" makes every
     channel analog. `codeplug.APRS_VIAS`/`resolve_aprs_via()` are shared;
     RadioFoundry sets its radio setting, AnyTone writes "APRS Report Type" per channel
     (the band plan's APRS channels always analog, "Digital" only when a digital APRS
     channel exists). The automatic talkgroup (`cpgen._apply_default_aprs_talkgroup()`)
     is MCC + 999 per BrandMeister's wiki; the MCC comes from the country's own 6-digit
     repeater ids (MCC + 3), not the operator's id (German ids start 262, 263 or 264) and
     not a hand-written MCC table. A configured value always wins.

600. Scan lists over `max_scan_list_channels` are cut by `_cut_to_fit()`, the same
     coverage-share-then-distance rule as a full zone (owner: "Scanlisten, wenn zu gross,
     nach gleichen kriterien wie Kanäle in einer Zone kürzen"), replacing the spread-axis
     order for DOK/Distrikt zones and the first-N cut for single-point geo-zones. The cut
     only removes scan membership, never zone membership. `GeneratedZone.scan_members()` is
     the one member rule for every writer and the live status bar. GPS roaming flags are
     dropped in `generate_zones()` for a model without `max_gps_roaming_zones` (owner:
     "Hytera kann kein GPS-Roaming").

601. A radio without analog APRS (`analog_aprs` False: Hytera, RadioFoundry MD-380/RT3)
     keeps the band plan's "APRS 2M"/"APRS 70CM" channels as listening channels; only the
     APRS configuration is left out. Owner choice, overturning the earlier "auf Hytera keine
     APRS-Frequenzen als Kanal anlegen": the PDF listed the channel while the files had none.
     The PDF now prints a note below every table holding such a channel (snapshot row flag
     `aprs_listen_only`). The VR-N76 still drops them for its fixed APRS slot.

602. The coarse H3-7 pass of the zone reachability check is gone (owner: "wenn wir sowieso die
     von einem relais abgedeckte fläche in der Zone brauchen, können wir dann gleich fein
     rechnen und den grobschritt komplett eliminieren?"). It overturns the earlier "Wenn im
     grossem sechseck erreichbar, dann ok. Sonst dies grossen sechsecke auf die nächste
     stufe verkleinern.": the coverage share (#596) needs every fine cell's path loss
     anyway, and a coarse cell's centre could lie outside the zone and accept a repeater no
     zone cell reaches. `_plan_candidate_cells()` returns the fine cells nearest first;
     Python and Rust (`--evaluate`) stop at the first reaching one; the prewarm is one Rust
     run over every uncached plan cell (progress phase "prewarm", "Ausbreitungsrechnung").
     The plan cache digest keeps `"coarse_h3_resolution": 7` as a literal, because the
     stored plans (fine indices only) did not change and replanning costs about a second per
     candidate. Verdict caches and the shipped DOK list are not invalidated: they were made
     with the coarse rule and stay until the next rebuild, since recomputing them all costs
     hours.

603. RadioFoundry generates C4FM channels by default; the `opt_in_modes` mechanism (its only
     user) is gone. It existed because C4FM pushed the owner's GD-88 DOK zones past 80
     channels, which refused the generation; full DOK zones are cut by coverage share since
     #596, so that reason is gone (owner chose "Standard an").

604. `coverage_shares()` uses the selection's own fixed H3-8 support cells, plans and
     path-loss cache (`_ZoneLinkGrid`, shared with `select_repeaters_for_zone()`) instead of
     an adaptive grid (owner: "Flächenanteil nutzt dasselbe feine Raster"). Cells gate 2
     excludes count as not reached, so only plan cells need links, and an outside
     repeater's links are mostly cached by the selection already. The plan cache gets a
     merge mode (`keep_unused`): the coverage share touches other repeaters than the
     selection of the same zone and must not drop its entries on flush.

605. The shipped DOK list stores, per OV cell, its support cell count and per reachable
     callsign/band the cells reaching it with their mean quality (owner: "den flächenanteil
     bei der vorberechnung berücksichtigen"). Additive to FORMAT 1 (old readers ignore it);
     the build meta gains `coverage_counts`, so the next build recomputes instead of resuming
     a list without counts. `coverage_shares()` sums them for a zone whose polygons are all
     shipped cells with counts and whose repeaters are all known there; a border H3 cell
     counts in both neighbouring OV cells, close enough for ranking a cut. A test on B06
     gave the same shares summed as computed.

606. Satellites are installed on their own, not with the codeplug (owner: "Seprarates
     update der TLEs im Gerät aus der SAT-Sektion ohne Installation des Codeplugs"): orbital
     elements age by the day, a codeplug does not. The selection is the codeplug entry's
     `satellites:` (catalog numbers, popped by config.py like the other GUI-only keys); the
     TLEs are fetched at the click (AMSAT `dailytle.txt`, cached 12 h; the bulletin RadioFoundry
     itself uses) and the frequencies come from SatNOGS DB (CC BY-SA 4.0, cached a week,
     reduced to FM pairs with an uplink and a downlink, no crew-voice channels). A satellite
     is offered only where the model's bands hold both its frequencies and FM is among its
     modes; an APRS digipeater only with `analog_aprs` (owner: "nur unterstützte
     Modulationen des Geräts anbieten"). The status column is AMSAT's status API
     (`status.amsat.org/api/v1`, CC BY 4.0), cached an hour against its 5-minute polling
     rule; only per-day counts are kept, never a reporter's callsign or locator.

607. The OpenGD77 satellite record follows the official CPS, not qdmr. Read from records the
     official CPS left on the owner's RT3S: every TLE character is one nibble with 0xB for
     a blank (qdmr writes a leading zero and no sign), 0x38 holds the CTCSS as u16 and 0x3A
     the arming tone (SO-50: 670 and 744; qdmr has one u32), 0x44 the beacon (the downlink)
     and 0x4C the APRS path as 7-byte hops ("ARISS 0", "WIDE2 1"). The path itself is
     cpgen's own, one hop per satellite (`satellites.APRS_PATHS`: ISS and IO-86 ARISS,
     NO-44 W3ADO-1, SONATE-2 DP0SNX, LilacSat-2 BJ1SI-1), never WIDE: operators and aprs.fi
     say WIDE does not help there. A digipeater without a known path gets no APRS frequency
     (CSS Tianhe), and PO-101's never ran. cpgen's records for the
     same satellites decode to the same fields. The block lives in the custom data area at
     the flash image's start (image 0x20000, 0x11A0 bytes) and is replaced in place; the
     other blocks (boot image, melody) stay. The radio's clock is set too (C 6 7 with the
     Unix time, qdmr's SET_DATETIME): without UTC the passes are wrong.

608. `satellite_capacity` is a model field read with getattr (0 = none): RadioFoundry 10
     where the board builds `CONFIG_SATELLITE_TLE` by default (it needs a display and a
     satellite flash area: not the AT-D578UV, not the RT10), OpenGD77 25 (qdmr's satellite
     bank; GD-77S 0, no display), AnyTone AT-D890UV and AT-D168UV 25 (owner research from
     codeplug-studio and qdmr, one record per transmitter), the other AnyTone models 0. cpgen
     installs only where `satellites.installable()`: a capacity and a cable transfer
     (`cps_offset`). The AT-D168UV joined the AnyTone models on the owner's request with qdmr's
     limits (the D878UVII family's); its CSV columns are assumed to be the family's.

609. A RadioFoundry satellite install cannot be undone to an empty store: the firmware has no
     clear operation and refuses a replacement with 0 records (`core/satellite/store.c`). So
     the backup next to a RadioFoundry install is only the inventory (IDs, epochs) and the
     frequency profiles: the radio gives no TLE line back. A test on the owner's GD-88 needs
     the owner's consent to leave satellites on it.

610. Every package carries the license texts of what it bundles. An audit found the zip,
     setup and dmg shipped no license at all, not even cpgen's GPL; PySide6's wheels carry
     only LicenseRef-Qt-Commercial.txt, the wrong license for this use. MIT, BSD, Apache,
     MPL, ISC, Unicode and Zlib all require their notice in a binary copy, and the LGPL needs
     its text and replaceable Qt libraries (onedir keeps them separate files). The list is
     generated at build time from what is installed and from `cargo metadata`, not kept by
     hand, so a new dependency cannot be forgotten; the build fails when no crate is listed.
     The source checkout builds the Python part live for the About dialog. Copernicus DEM's
     licence asks for one exact credit line; it is in the About dialog and
     THIRD_PARTY_NOTICES.md. pyserial's wheel has no license file, so its text is kept in
     LICENSES/.

611. The satellite selection is a codeplug section tab "Satelliten", not a row of the
     identity form (owner request). The tab is hidden for a radio that takes no satellites;
     `SatelliteSelectionEditor.set_model()` returns whether to show it, because a tab page
     that hides itself leaves its tab behind, empty. This supersedes the placement in #606.
     The GD-88 test of #609 was done on 2026-12-25 with the owner's consent: ISS, SO-50 and
     AO-91 stay on it.

612. cpgen checks firmware versions but does not flash (owner's choice, 2026-12-25). Each
     project's own tool knows what cpgen would have to copy and keep in step. RadioFoundry
     has no release images: its build service builds each image on request, and its web
     flasher's Update picks the radio's variant, languages and size. Its `rfoundry` tool
     refuses the HR_C7000 radios such as the GD-88. OpenGD77's CPS firmware loader merges
     the vendor's donor file into the image, which cpgen may not ship. A wrong flash can
     brick a radio. So the dialog reads the radio's version over the CPS port (area 9) and
     compares it. RadioFoundry: the radio's commit against GitHub `main` (compare API, "n
     changes"). OpenGD77: its build date against the newest `R<date>` folder; 3 days of
     slack, because R20260131 holds builds of 2026-01-30. Then the dialog opens the web
     flasher, or downloads the firmware zip and the donor file from the original sources
     named in the OpenGD77 user guide. The donor is matched by its file name only (no path
     from the archive). The capability is `model.firmware_update` (OpenGD77 models with a
     `firmware_family`, RadioFoundry boards with a CPS offset that are not "in progress" or
     "planned").

613. **Auto-save also saves on demand.** Owner: with "Automatisch speichern" on, an action
     that needs the saved file - generating reads the configuration from disk - saves at once
     instead of asking. `MainWindow._asks_before_saving()` is now `not auto_save_enabled()`
     (was: expert mode on), so opening another file and quitting follow the same rule; only
     expert mode with auto-save off keeps the "Ungespeicherte Änderungen" box. Extends #559.

614. **Hytera's "Control Center ID" comes from the APRS talkgroups.** Owner: use the
     "APRS-Talkgroups" section the GUI shows for Hytera. A Hytera has one GPS/RRS report
     target per radio, not one per network like AnyTone's digital APRS channels, so
     `hytera.aprs_control_center_id()` takes the talkgroup most DMR channels resolve to
     (`anytone._resolve_aprs_talkgroup()`, so a repeater's own entry counts). It goes to the
     bonus file `APRS.csv`, as the automation reads only the output folder; no file keeps the
     fixed 262999 of #307. Not yet tested against the live CPS.

615. **License-free channels may transmit only on the user's explicit choice.** Owner:
     a checkbox "Senden erlauben (in DL verboten)" per plan, a warning popup when switched
     on, a pointer to the general assignment and "Keine Rechtsberatung". Keys `pmr_tx`,
     `freenet_tx`, `lpd_tx` (expert only, like the zones themselves); marine never
     (`codeplug.LICENSE_FREE_TX_BANDS`: it needs a ship station licence, not an approved
     radio). Every license-free channel is `GeneratedChannel.non_amateur`: no APRS beacon,
     out of roaming, and the lowest power where cpgen sets one (AnyTone "Low", CPSProgrammer
     "L", qdmr/RadioFoundry "Min"), as the plans allow 10 mW to 1 W ERP. OpenGD77's CSV keeps
     "Master": its power values are not verified. The link goes to the Bundesnetzagentur's
     overview page, not the PDFs, whose URLs carry a changing version. The popup uses a link
     in its text, because every QMessageBox button closes the box.

616. **RadioFoundry transmit ranges from the board sources.** Owner: band limits on the
     radio, so every programmed channel is usable. `RadioFoundryModel.tx_ranges_mhz` holds
     the `band_t` rows with tx=true from `boards/<board>/board.c` or `bands.h` (commit
     1ba084bd): 136-174/400-480 MHz on most boards, 400-470 on the DM-1801 Pro, one band per
     MD-380 image, 902-928 on the RT10; nothing for a radio without a board. A TX outside
     becomes RX only with a warning (`codeplug.transmit_supported_by_model()`), as the core
     refuses it anyway. No numbers for AnyTone or Hytera until a datasheet gives them.

617. **Business radio channels never go into a scan list.** Owner, stated as unchangeable:
     "Betriebsfunkkanäle kommen niemals in Scanlisten. Unter keinen Umständen." No zone scan
     list, no combined list, no automatic `$` list, and no setting that turns it on. Do not
     add one later "for convenience".

618. **Business radio conformity is a device property, never assumed.**
     `codeplug.business_radio_conformity(model)` (getattr, default `unknown`) gates the
     warning when transmitting is allowed on a business radio channel. Basis: VVnömL
     (Stand April 2025) 1.1.9 assumes the land-mobile standards EN 300 113/086/219/296/341/
     390/471 and EN 301 166. AnyTone is `not_declared` even where its DoC lists EN 300 113:
     every EU manual restricts TX to licensed amateurs (EU 144-146/430-440 MHz), and the
     AT-D890UV DoC lists no land-mobile standard. OpenGD77 and RadioFoundry are
     `not_declared`: the Commission's RED guide (2026, 1.5 and 2.1) has the manufacturer
     assess the radio with its own embedded software, so its DoC does not cover a
     third-party firmware. Hytera PD755/785/985 and the VR-N76 stay `unknown` - no
     model-specific DoC was found (a successor's DoC and a seller's claim are not one).
     Mark a radio `declared` only with its real DoC in hand. Not legal advice.

619. **Hytera PD radios count as business-radio approved (owner).** Owner decision
     2026-12-25: "geh bei den Hytera-Geräten von einer Zulassung aus". `HyteraModel` is
     `declared` without a model-specific DoC (none was found for PD755/785/985; the HP78x
     successor's DoC lists EN 300 113/086). This overrides #618's "only with the real DoC
     in hand" for Hytera alone; every other radio still needs its DoC.

620. **WIRES-X is C4FM, never FM (owner).** "wires-x ist immer c4fm, kein fm".
     `repeaters.NETWORK_MODES["WIRES-X"]` is "C4FM", and a RepeaterBook record with a Wires
     node gets the C4FM mode even without its YSF flag. This replaces the old workaround
     (`NETWORK_REQUIRES_MODE`, network on the FM channel, dropped on radios without C4FM):
     the network now simply lives on the C4FM channel, so an FM/DMR-only radio gets no
     WIRES-X channel, and its FM channel of the same repeater carries no WIRES-X label.
     WX leaves the combined FM-network abbreviations (#-joined EL/AS/IRLP/FN only) and
     stays a channel-name abbreviation.

621. **Merged repeater lists: 4 per country, 2 days unused.** `_prune_merged()` runs after
     each store, over every country: a list not read or written for 2 days goes, and a
     country keeps its 4 newest. A reused list is touched, so a codeplug with its own
     source settings keeps its key alive. The old rule (14 days, only the stored country)
     let 608 files and 87 MB pile up while developing (every code change is a new key).

622. **A route's country split goes by pass (owner).** "Je Durchgang ein Abschnitt":
     DE -> AT -> DE is `DL-1`, `OE`, `DL-2` in route order (`_country_passes()`). Two of a
     country's channels, adjacent along the route, start a new pass only when another
     country's channel lies between them and they are farther apart than the zone's
     diameter - otherwise sparse repeaters, and repeaters of both countries interleaving
     at a border, would cut one stay into many small zones.

623. **A partner copy does not vote next to its original.** `RepeaterSource.copies`
     (country -> original source keys); `repeaters._voting()` drops the copy from a group
     that holds the original, so one original never counts twice in a majority. Without
     the original (source switched off) the copy votes as usual. przemienniki.net: UK ->
     ukrepeater, Finland -> sral; its Swedish data copies a list cpgen does not read.

624. **Business radio: catalog by id, lowest power, never scanned.** The known frequencies
     live in `data/betriebsfunk-de.yaml` (VVnömL, April 2025; no authority sections, owner
     2026-12-25: 1.17 and 1.8 left out). A config row of a known frequency stores its id
     (`group|rx|tx|mode`) plus the user's choices; frequency, bandwidth and max ERP come from
     the catalog at generation (`business_radio.resolve_rows()`), so a corrected catalog
     reaches every config. Marine rows never transmit. No model has verified power levels in
     watts, so a TX channel gets the lowest power level and a warning names the maximum
     transmit power from the max ERP, antenna gain and cable loss
     (`max_tx_power_w()`). Reception is assumed for 136-174, 400-480 and 66-88 MHz per band
     label until each model has datasheet RX ranges; other rows are dropped with a warning.
     The zone `/BETRIEBSFUNK` sits with the license-free zones (no country). Scan lists:
     `GeneratedZone.scan_members()` leaves business channels out for every writer, a zone of
     only business channels gets no scan list, OpenGD77 rows get Zone/All Skip (also in its
     qdmr YAML) - DECISIONS #617. The RadioFoundry image has no skip field yet.

625. **Marine VHF moves into business radio; the switch is GUI expert mode only.** Owner
     2026-12-25. `business_radio.migrate_marine_config()` turns every `zones: marine:` flag
     (global or per codeplug) into active, receive-only marine rows and enables business
     radio, so nothing an old config showed disappears. It is pure: the config loader applies
     it in memory (CLI), the GUI applies it on load and the next save writes it
     (`config_tools.migrate_marine_to_business_radio()` for the assistant). The license-free
     zone box no longer offers marine; a new config gets no business radio. The tabs show
     only while the switch is on and expert mode is on; generation follows the switch alone,
     so turning expert mode off does not silently drop channels the user chose.

626. **Satellites go into a radio only with orbital data at most 10 minutes old (owner).**
     `satellites.load_catalog(for_install=True)` downloads unless the cache is younger than
     `INSTALL_TLE_MAX_AGE_HOURS` and does not fall back to an older cache on a failed
     download: the install stops with the error. The list still opens from the cache. Each
     line shows its TLE age; past 14 days it is marked, past 30 days "too old" - the
     RadioFoundry thresholds (satellite.md 5 and 6). AMSAT's daily list itself carries such
     old TLEs for satellites no longer updated, so the mark names the satellite, not the
     download. The last serial port and Bluetooth radio are remembered per codeplug
     (`_last_connection()`), falling back to the last one of any codeplug.

627. **Business radio is never configured over MCP (owner, unchangeable).** "Der
     Betriebsfunk wird niemals per MCP konfiguriert. Diese Regel ist unumstößlich."
     `config_tools.ensure_business_radio_untouched()` compares what generation would use
     (global block and each codeplug's own, after the marine migration) before and after a
     proposal; `cpgen_mcp` calls it when a proposal is stored and again before it is
     written. A new codeplug may not bring a block of its own. The server instructions and
     `docs/assistant.md` say so. Reading stays allowed. This replaces #625's note that
     `migrate_marine_to_business_radio()` serves the assistant: it is for the GUI only.

628. **Business radio DCS and DMR contact/timeslot per channel.** Rows carry `dcs_rx`/`dcs_tx`
     ("023N"/"023I", `business_radio.dcs_code()`), `slot` and `contact`. The channel gets
     `GeneratedChannel.contact`/`timeslot`; every writer reads `codeplug.channel_contact()`
     and `channel_timeslot()`, which fall back to the codeplug's default talkgroup - the
     former per-writer default-contact copies are gone. cpgen keeps room for these IDs in
     the device's contact list before filling it from the catalog, then
     `attach_channel_contacts()` uses the list's entry for an ID or adds one named
     "Betriebsfunk"; OpenGD77 writes it without a TS Override, so the channel's timeslot
     counts. DCS only where the notation is verified: OpenGD77 CSV "DnnnN"/"DnnnI" (OpenGD77
     CPS CSV guide) and qdmr `{dcs: n}`, negative inverted (`model.dcs_tones`); AnyTone
     ("D023N" is only a forum report), Hytera and CPSProgrammer drop it with a warning.
     CPSProgrammer writes TS2 only and warns for TS1. Found on the way: AnyTone digital
     non-amateur channels kept "Turbo" power; `_restrict_channel()` now applies the
     lowest power to analog and digital alike. Hytera automation takes the most frequent
     Tx contact as the codeplug default, no longer the first.

629. **OpenGD77 satellite install sets the clock again after the save-and-reboot.** The
     clock was set only inside the write session, which ends with a save-and-reboot; the
     OpenGD77 user guide says the clock keeps time only while the radio runs, so on the
     GD-77 family a clock set before the reboot may be gone. `install_opengd77_satellites()`
     now also waits for the radio to answer again (`_after_reboot()`, shared with the
     RadioFoundry debug-link wait) and sets it once more; the result reports that second
     attempt. Do not drop the second set as redundant: the RT3S keeps its clock through the
     reboot, other radios may not.

630. **Fixed satellite position: kept in the codeplug, shown for entry, never written.** Owner:
     a fixed position in the satellites tab, optional, required for radios without GPS, with
     a map picker and latitude/longitude fields. `satellite_position:` (latitude, longitude,
     altitude_m) per codeplug; `satellites.position_required()` is `not supports_gps`, and the
     install refuses without it there. cpgen does not write it into the radio: no documented
     OpenGD77 command sets Radio info > Location, and RadioFoundry's debug link sets latitude
     and longitude but no altitude (debuglink.md 3.16), which the passes need. The GUI shows
     what to enter on the radio instead. 0/0 counts as unset, as on RadioFoundry.

631. **WebSerial pages open in Chrome or Edge, never in a default browser without it.** Owner:
     take Chrome or Edge explicitly, not the default browser, and say per operating system how
     to install Chrome when neither is there. `webserial_browser.find()` looks in the Windows
     App Paths and install folders, macOS /Applications, Linux PATH (Chrome first); the GUI's
     `_open_in_webserial_browser()` shows the install hint with a fallback button for the
     default browser. Firefox and Safari have no WebSerial, which the web flasher needs.

632. **Marine names prefilled; 20 kHz programmed as 25 kHz.** Owner: marine channel names
     with the official channel and its use, short enough for the radios' name fields
     (`license_free.MARINE_CHANNEL_NAMES`, at most 10 characters for the VR-N76, uses from the
     German and English Wikipedia channel tables). They are catalog default names, so a name
     the user typed stays. Owner: a radio without 20 kHz gets 25 kHz channels; no supported
     radio has 20 kHz (every backend writes 12.5 or 25 kHz), so anything wider than 12.5 kHz
     is wide.

633. **Three tab levels, three visual weights.** Owner: set the tab bars of global settings,
     codeplugs and per-codeplug settings apart so the scheme shows. Level 1 (main window):
     filled tabs, larger font, the selected one in the accent colour and bold, painted by
     `_TabLabelStyle(filled=True)` - a style sheet there would bypass its per-tab bold
     ("Codeplugs") and italic ("Kanäle"). Level 2 (codeplugs): file-folder tabs with an
     accent line on top of the selected one. Level 3 (sections of a codeplug): flat text
     tabs, underlined in the accent colour. `_style_tab_level()` puts its style sheet on the
     tab bar only, never on the tab widget, so it cannot cascade into the pages. All colours
     are palette roles, for light and dark themes.

634. **The firmware dialog explains which OpenGD77 file is right.** Owner: explain which file
     to pick, for the RT3S without GPS and in general. `firmware_update.firmware_variant()`
     reads the name: the base is the radio (OpenGD77 user guide's radio names), "_Japanese"
     has Japanese and English menus only (user guide), "_10W_PLUS" is the MD-UV380 "10W
     Plus" version, and there is no GPS-specific file. The dialog preselects the file
     without suffix. Which 10 W radios exactly need the 10W_PLUS file the guide does not
     say verbatim; the hint says to check the type label rather than guess.

635. **Business radio has its own PDF page.** Owner: a business radio section in the PDF. The
     view snapshot marks the zone whose channels are all business radio as kind
     "Betriebsfunk" (no map group: it has no positions), and each channel row carries
     `business_radio`, `listen_only` and DCS. `codeplug_pdf` gives that zone a page with the
     legal frame in short and the table's network column replaced by "Senden" (receive only
     or allowed; a combined frequency row is "allowed" only if every channel on it is). The
     access column shows DCS as `D023N`.

636. **MCP reach: geo zone on/off, codeplug fields, add/copy/remove codeplug; license-free TX
     refused.** `config_tools` gains `set_geo_zone_enabled`, `set_codeplug_field` (DMR ID,
     APRS SSID, symbol, send-via - a closed list with value checks), `add_codeplug` (the
     wizard's add mode: identity only, global zones), `copy_codeplug` and
     `remove_codeplug`. A copy drops the source's own business radio block, since the guard
     of #627 refuses a new codeplug that brings one. `pmr_tx`/`freenet_tx`/`lpd_tx` on are
     refused over MCP: the GUI asks the user before transmitting on a license-free band
     ("in DL verboten"), and MCP has no such confirmation yet; switching them off is
     allowed.

637. The satellite fixed position (`satellite_position:`) has no altitude any more (owner: "die
     Höhe auch nicht im gui abfragen, die brauchen wir nicht"); an old `altitude_m` is
     ignored. RadioFoundry gets latitude and longitude with every satellite install over the
     debug link (APRS SET fields 4/5, 1e-7 degree, saved like a menu change; verified in
     `debuglink_proto.h`, `debuglink_position.c`, `position.c`), read back from the aprs_set
     view. Its position source changes only from GPS or Computer to Auto: Auto already falls
     back to the fixed position, and Fixed stays. A failed position write is reported but does
     not undo the installed satellites. OpenGD77 stays manual: no USB command sets its
     Location (Radio info menu), and the only way is a raw write of `locationLat/Lon` in the settings block
     (0x604B, guarded only by a firmware-version magic number, overwritten from RAM by every
     save), too fragile across firmware builds (research 2026-12-25).

638. The satellite position has its altitude again, overturning #637's removal: RadioFoundry
     computes no passes from a fixed position without an altitude (`core/satellite/service.c`,
     `position_fix_for_satellite()`), and its debug link sets only latitude and longitude, so
     the GUI says to enter the altitude once on the radio. Owner: the altitude is set
     automatically on a map click from the existing geo data - the Copernicus DEM of the
     Radio Horizon, looked up in a background worker (a tile may need a download), a later
     pick superseding a running lookup. No clock is set on RadioFoundry: there is no command,
     no RTC, and host NMEA time lasts 60 s and is lost at a restart (research 2026-12-25).

639. Background progress: the remaining time is computed from the units done in the last
     two hours of the current plan only (radiohorizon_background.ETA_WINDOW_S), and not
     before five minutes and two units have passed. The start of a plan marks whole cached
     codeplugs done in seconds; a rate over the whole run would promise far too early an end.
     A paused or replanned run starts a new rate (samples are kept per plan), so paused time
     never counts as slow progress. Owner: the bar names what its percentage refers to (the
     whole plan, not the current codeplug or zone) and which pass runs. The radio properties
     beside the Codeplug-Einstellungen form are read from the model fields with getattr
     (_device_property_rows()), so a new manufacturer needs no branch.

640. The path-loss index (`radiohorizon-path-loss-index/`) is stamped with the path-loss
     file's size and mtime, not kept in step by its writers: Rust and Python both write the
     path-loss files, and making both maintain a second file would be one more place to
     forget. The file is stat'ed before it is read, so an index can hold more cells than
     its stamp promises but never fewer; a cell wrongly missing would only be sent to Rust,
     which checks the cache itself anyway. No in-memory copy: thousands of repeaters with up
     to 100k cells each would take gigabytes in the long All-DOK pass. The remaining cost
     (about 35 ms per repeater) is building the set of cell ids.

641. Owner: a zone over the radio's channels per zone refuses generation on every radio,
     with a hint naming the zone (hotspot, license-free, business radio, an `area` cut by
     distance, ...). OpenGD77 used to cut it to 80 (GD77s 16) when writing Zones.csv with
     only a log warning - channels silently gone, against the hard rule that a capacity
     violation refuses and never truncates. The per-zone check now runs for every
     manufacturer in codeplug_analysis.limit_usages(), the one place the limits are
     measured. Owner, like #617 for scan lists: a business radio channel never goes into a
     roaming list - is_roaming_channel(), the predicate every renderer uses, refuses it.
     Owner, overturning #585: a full OV zone is not proposed as a geo circle any more; it
     stays an OV zone and is cut by coverage share or by distance, measured from its own
     OV's site (the zone's label anchor).

642. The remaining-time estimate runs on a run clock that advances only while the
     background state is "running", and its samples are kept across plans (cleared only
     when units_total changes). #639 kept them per plan, but every map preview or
     generation stops the plan and starts a new one, so while the owner worked in the GUI
     the five minutes the estimate needs never came together ("da fehlt noch die ETA").
     The APRS SSID choices follow WB4APR's "APRS SSID Recommendations"
     (<http://www.aprs.org/aprs11/SSIDs.txt>, 2012-02-06) instead of descriptions of our
     own; -5 was wrongly "other mobile use" (the source: other networks such as D-Star and
     smartphone apps).

643. Manual channels can decide their zones themselves (owner: "eine eigenschaft, die aus
     dem kanal einen call-frequenz macht ... Ausserdem zonen auswählbar machen ..., denen
     die Frequenz hart zugeordnet werden kann"). `call_frequency: true` makes the channel
     one of the calling channels (codeplug._build_manual_call_channels(), appended to the
     band plan's): every zone with calls, the CALL/APRS zone, protected from cuts, no
     country zone - it is left out of the country pool (ManualChannels.get_country()), so
     it also needs no configured country. `zones: [geo:<name>, dok:<DOK>, distrikt:<name>]`
     pins it: cpgen._pin_manual_channels() adds the pool's own repeater object to the
     zones' extra members (the same path as Radio Horizon coverage, so a country dropped
     for capacity keeps it), and generate_zones(pinned_repeaters=...) protects its channels
     in every cut - the geo cut, the sort-by-distance slice and the DOK/Distrikt cut. The
     protection holds in every zone the channel is in, not only the pinned ones; one set
     instead of one per zone kept the plumbing small. A pinned channel outside the
     codeplug's countries is reported and not pinned: generate_zones() never creates an
     out-of-scope channel.

644. A manual channel named like a channel from the sources is renamed, not just numbered
     (owner: "loggen und den manuellen Kanal umbenennen mit einem Prefix-Zeichen, das bei
     einem Kanal aus den Datenbanken nie vorkommt"): `codeplug._rename_manual_name_conflicts()`
     puts `MANUAL_CHANNEL_NAME_MARKER` ("!", the manual-channels zone marker, allowed on every
     radio) in front and logs a warning, before the generic `_dedupe_channel_names()`.
     `default_channel_name()` drops "!" from every callsign, so only this rename can put it
     into a channel name. Only a channel whose sources are "manual" alone is renamed; a
     manual entry merged into a source repeater is that repeater. The manual channel dialog
     explains how a channel gets into zones (owner: coordinates, Radio Horizon, no
     coordinates, calling frequency, BrandMeister hotspots need no entry).

645. The All-DOK precalculation computes only the Radio Horizon parameter sets of codeplugs
     with a DOK or Distrikt zone, and the global set if none has one (owner: "Parametersätze
     überspringen, deren Codeplug keine DOK- oder Distrikt-Zonen hat"). DB9CR's "Home"
     codeplug (50 W, 8 dBi, 8 m, no DOK zones) doubled the pass to 1906 cell units, about
     three days; its own GEO zones come from the codeplug pass anyway. A codeplug that gets
     a DOK zone later brings its set back at the next plan.

646. The Radio Horizon device and repeater editors (global and per codeplug) say when their
     values differ from the shipped DOK list's (owner: "Meldung, dass veränderte Parameter
     die Berechnung verlangsamen, weil keine vorberechneten Daten vorhanden sind"). One
     reference for every comparison: `radiohorizon_zones.shipped_list_assumptions()`, also
     used by `shipped_list_mismatches()` and the background plan's info. Manual channels
     also take mode C4FM (owner: "c4FM-Kanäle auch manuell eintragbar machen"); like a C4FM
     repeater it gives a channel only on a radio with C4FM (RadioFoundry), without CTCSS or
     bandwidth choice in the dialog.

647. The All-DOK log says that a pending cell is only checked, not computed in full (owner:
     "in jeder Zelle ist mindestens ein solches Relais übrig - diesen Umstand im Log
     klarstellen"). "953 of 953 OV cells to compute" read as days of work again. The start
     line names the shipped list's date and sources, and which repeaters are computed
     instead (sources it is not built from, new or changed ones); the progress and final
     lines count verdicts from the list and computed ones, and the end gives
     `unshipped_summary()` per source - the same text the codeplug pass logs.
     Each cell also gets one line (owner: "Angabe wie viele Relais in der OV-Zone und wie
     viele neu berechnet"): repeaters inside, candidates outside, from the list, from the
     cache, computed anew (`ZoneRepeaterResult.computed_count`), reaching the zone.

648. The DOK and Distrikt map pickers fit their cells only until the user clicks, drags or
     zooms (`_PICKER_FIT_JS`, shared by both). The fit also ran on every map resize, and a
     click changes the labels under the map ("Kanäle je Zone"), which resized it - owner:
     "die Karte springt beim Klicken auf ein DOK zurück auf den Start-Zoomwert". The same
     dialogs named no device for a radio without scan lists: `set_device_limits()` got the
     name and roaming limits from the scan-list model only; it now reads the device itself.

649. A codeplug transfer installs the chosen satellites with fresh TLEs too (owner: "beim
     Übertragen des Codeplugs immer die Satelliten TLEs auch installieren"), in the same
     worker job after the codeplug. Skipped without a log line when the radio cannot take
     satellites or none are chosen; a radio without GPS and no fixed position logs why.
     OpenGD77 restarts after the write, so `radiofoundry_cps.wait_for_opengd77()` waits for
     it first (RadioFoundry's debug link waits by itself). A satellite failure never
     undoes or hides the codeplug: it is one line of the transfer report. The button and
     the transfer share `_satellite_job()`/`_satellite_lines()`.

650. A satellite install on a radio whose RadioFoundry firmware has no satellite store
     (debug-link command 0x26 answered with status 4, "unavailable") shows a German message
     naming the likely causes - older firmware, a build without the store, or an
     unrecognized memory chip - and the fix: update the firmware, then install again. The
     raw status line alone left the user guessing whether the radio could do satellites at
     all; RadioFoundry builds the store for every radio with a debug link and a display.

651. DF6AX's EchoLink part (`el`) is no longer read, neither as network nor as online
     state. DF6AX pairs an EchoLink node with a relay by callsign alone and has no node
     frequency, so the node DB0BT-R of the Bayreuth 2 m repeater showed up as EchoLink on
     the 70 cm DMR/FM repeater DB0BT 439.900 (owner: "macht kein EchoLink"). The EchoLink
     node list (echolink.py) carries the frequency, and RepeaterBook names the link per
     channel, so EchoLink comes only from those.

652. Before a RadioFoundry transfer or restore, and when the satellite store answers
     "unavailable", cpgen asks the radio's storage state (debug link STORAGE INFO, 0x0F).
     A region of another firmware ("foreign", left by OpenGD77 or the stock firmware) or
     no usable flash ("none") makes the firmware refuse every write, so the codeplug, the
     C4FM tags and the satellites all failed with bare protocol errors on the owner's RT3S
     ("prepare sector 0x1 refused", "status 4"). cpgen now stops before writing with
     `radiofoundry_cps.StorageNotOurs` and says how to hand the area over
     (`rfoundry_debug.py storage claim`). cpgen does not claim the area itself: that
     erases radio data. A firmware without the command goes on as before.

653. RadioFoundry's cable block has a "Speicher übergeben…" button (owner: "knopf für
     radiofoundry bauen"), revising #652's "cpgen does not claim the area itself". It does
     what `rfoundry_debug.py storage claim` does: reads the settings ring, the journal and
     the calibration copy twice over the debug link (STORAGE READ), refuses on a
     difference, saves them as `radiofoundry-storage-*.bin` in the backup folder, then
     sends STORAGE CLAIM with the chip UID's low word and waits up to 20 s for "ours". It
     acts only on a "foreign" region, after a confirmation that says radio data is
     erased; the radio erases the ring and the journal itself and keeps the calibration.

654. Every open-firmware cable read or write first checks the radio type in the CPS
     info: an MK22 radio (types 0-4: GD-77, DM-1801, RD-5R) is refused with
     `radiofoundry_cps.WrongRadio` before anything is read or written. Their codeplug is
     in a real EEPROM written with other commands (open-firmware-cps.md 7.1); the owner's
     GD-77, whose codeplug was set to MD-UV380RT/RT3S, got "prepare sector 0x0 refused".
     "Gerät prüfen" warns too. A failed sector write now sends C 5, so the radio leaves
     the "cpgen Writing" screen instead of staying there until switched off.

655. The OpenGD77 MK22 radios (GD-77, GD-77S, DM-1801, RD-5R) get the cable transfer
     (owner: "hier fehlt jetzt der knopf zum direkt installieren"). The image is the same
     as on the STM32 radios; only the wire paths differ (RadioFoundry
     open-firmware-cps.md 7.1): EEPROM image addresses go to the real EEPROM (`R` 2, `W`
     4), flash image addresses go to flash without the 128 KB offset (flash codeplug at
     0x7B000), and writes use `W` instead of `X`. `CpsLink(mk22=True)` maps them, from
     `OpenGD77Model.cps_mk22`. Every MK22 write is 32 bytes, as qdmr writes them: the
     original firmware's request buffer size is not documented. Checked against a
     simulated radio only so far.

656. Every OpenGD77 cable action first checks the exact radio type
     (`OpenGD77Model.cps_radio_types`, `radiofoundry_cps.check_radio_type()`; owner: "vor
     dem installieren des codeplugs prüfen, ob der richtige gerätetyp per USB verbunden
     ist"). Only the types open-firmware-cps.md 4 names are pinned: RD-5R 3, MD-9600 5,
     MD-UV380 6, DM-1701 8 and 10, MD-2017 9. The GD-77, GD-77S and DM-1801 accept the
     unnamed MK22 types 0, 1, 2 and 4, rather than a guessed mapping that could refuse a
     right radio. RadioFoundry models have no types (most boards report 6); the family
     check of #654 covers them.

657. The OpenGD77 CPS gets a link button, not a download or a portable install (owner:
     "Downloadlink zum CPS. Können wir hier eine portable installation starten?"). The
     CPS is published only as a Windows installer on Proton Drive, announced in the
     forum's CPS section (now a static archive), and VK3KYY asks other sites to link
     that section rather than the file (archive t=5049, 2025-04-13). A Proton share
     cannot be fetched without its web page, and no portable build exists, so the
     button opens `firmware_update.OPENGD77_CPS_URL`.

658. A cable action reads the port list again before it opens the selected port
     (`OpenFirmwareCableWidget._action_port()`). The list was read when the tab opened, so
     after the owner swapped the GD-77 (COM60) for the RT3S (COM61) the transfer still
     went to COM60 ("cannot open COM60") and the radio showed nothing. A port that is gone
     is replaced by the one radio USB port if exactly one is there, with a log line;
     otherwise the list is refreshed and the user picks.

659. The MK22 radios' EEPROM regions are read through `CpsLink.wire()` too, and a transfer
     no longer writes 0x604B-0x6060. `_read_regions()` read area 1 at address + offset,
     which on a GD-77 is flash (MK22 flash 0 is the custom data), so the backups and the
     bytes cpgen keeps "as read" came from flash and went into the EEPROM: on the owner's
     GD-77, 40,768 bytes of the three regions. The read now goes through `read_range()`,
     the one mapped reader. Region 1 stopped at qdmr's 0x6060, which covers the start of
     the radio's own settings block (OpenGD77 `settingsStorage.c`, `STORAGE_BASE_ADDRESS`
     0x604B). The official CPS ends that segment at 0x6000 (opengd77_web_cps
     `webserial.js`, `writeCodeplugMK22Serial`, `writeCodeplugSTM32`) and the RadioFoundry
     editor keeps 0x604B-0x6060 out (`transport.js`, `KEEP_OUT`). A transfer that failed
     before "save and reboot" (`C` 6 0, which saves the settings again) left bad bytes
     there, the radio booted with a wrong magic and reset every setting ("Settings
     update"). Region 1 now ends at 0x604B; the LUCZ (0x6000-0x6049) is still written, as
     both firmwares handle a rewritten one (`usb_com.c`, `luczRewritten`). The quick-key
     slots 0x7524-0x7537 are left out of the read-back: OpenGD77's EEPROM write never
     writes them (`usb_com.c`, "Temporary hack to prevent the QuickKeys getting
     overwritten"). The owner's GD-77 was repaired once by hand: every byte still equal to
     the first flash read went to 0xFF, as the official CPS's `G77.serialize()` fills
     unknown bytes, with boot screen and password flags 0; then the codeplug was written
     and read back equal after the reboot. Owner rule from this: never guess a protocol,
     read the original sources first.

660. An OpenGD77 cable transfer writes the callsign in Morse as the boot melody (owner:
     "als Startup-Melodie bei OpenGD77 das Rufzeichen in 25wpm morsen"). The format is
     the firmware's (MK22 20260131): custom data block 2, read into a 512 byte buffer
     (`uiSplashScreen.c`), pairs of a `freqs[]` index and a duration in 27 ms units, ended
     by duration 0 (`sound.c`, `soundCreateSong()`). 25 WPM is a 48 ms dot; the grid
     gives 54 ms (about 22 WPM) or 27 ms (44 WPM), so cpgen rounds to 2 units. The block
     is always 512 bytes, zero padded, the size the official CPS had left on the owner's
     GD-77: the first test wrote 76 bytes, which moved the satellite and theme blocks
     after it, and the radio hung after the reboot (no USB, no power knob, battery out).
     The firmware finds blocks by walking the chain, so the move should be harmless and
     the cause is not proven, but with 512 bytes nothing moves and the reboot came back
     in 2 s. `opengd77_set_custom_block()` is now the one block writer; the satellite
     install uses it too. The melody goes in the transfer's own write, one save and
     reboot for both.

661. The PDF documentation step checks the cancel flag on every zone page. A manual
     generation waits until a running background codeplug has stopped writing, and the
     background job was cancelled only between zones and codeplugs, so while it drew its
     PDF (one map page per zone, 29 MB for the owner's RT3S) the dialog sat on "Warte,
     bis die Hintergrund-Generierung angehalten hat" for minutes while the toolbar said
     "Hintergrund ruht" (that label is the Radio Horizon planner's). The cancel raises
     `ZoneCheckCancelled` through the best-effort PDF handler into the codeplug's own
     cancel path; the PDF fingerprint is written only after a finished PDF, so the next
     run draws it again. The wait message now names the codeplug it waits for.

662. A zone selection over the RadioFoundry debug link is sent again each second until the
     core view shows the zone, for 20 s (`_select_zone()`). The firmware drops a zone
     request without a reply while the radio transmits or is a hotspot (`radio_sm.c`,
     `zone_request()`, busy = `RS_TX` or hotspot), and the radio transmits on its own
     (`debuglink.md` core `tx_auto`: APRS boot beacon, ARS, roaming probe). Once the
     owner's RT3S had claimed its storage, its APRS and data settings took effect, and the
     GUI transfer failed its roaming and APRS step and the settings backup with "radio
     did not select zone 13 within 3 s" (one request, 3 s). The error now names the
     radio's state.

663. A RadioFoundry transfer puts the radio back on the channel and dual watch it had, by
     name (`radio_position()`, `named_position()`, `restore_position()`): the new codeplug
     moves zones and positions, and after the channel bank write the radio is on All
     Channels. The debug link sets a dual watch only as two positions of the current zone
     (op 20 3) or VFO A and B (op 20 8), and selects a pane (op 20 7), all in
     `debuglink_view_radio.c`; the UI's own pair (`UI_SET_DUAL_B`, settings `dual_b` and
     `dual_state`) has no setter on the cable. So for a pair across zones, or a VFO and a
     channel, cpgen sets only the selected channel and the report names the pair
     (`DualWatchNotSet`). The firmware's own power-on resume (`ui_dual.c`,
     `resume_poll()`) brings back a watch from `dual_b`, a codeplug channel number found
     in the current zone first; in a live test on the RT3S it came back with another
     channel than before, so cpgen does not count on it.

664. After a Rust prewarm request whose per-link results Python does not import, only the
     cache files of that request's jobs are read again (`job_cache_path()`,
     `refresh_shared_repeater_caches(paths=...)`), not every path-loss cache the process
     has loaded. A background run re-read all 659 loaded caches after each zone, about
     45 s per zone, although every link was cached and Rust had touched only that zone's
     candidates. A job without the ground height still refreshes every cache: its key is
     then Rust's own.

665. An OpenGD77 transfer carries each zone's and All Channels' last channel (LUCZ, EEPROM
     0x6000) into the new codeplug by name (`last_used()`, `put_last_used()` in `encode()`),
     instead of resetting every zone to its first channel. LUCZ indexes zone slots and raw
     member positions (codeplug.c `codeplugZoneGetDataForNumber()`,
     `codeplugGetLastUsedChannelInZone()`). An MK22 radio holds the LUCZ in RAM and writes it
     only at power off (main.c) or at `C 6 0` (usb_com.c), so before a write cpgen sends
     `C 6 0` and reads the LUCZ again (`_fresh_last_used()`, one extra reboot; the owner's
     GD-77 had a zone two channels further than its EEPROM said). The written LUCZ is kept:
     the radio then does not save its own copy over it (luczRewritten). The current zone is
     not restored: no CPS command sets it, after a write into channel bank 0 the firmware
     always switches to All Channels (channelsRewritten), and its settings field moves by
     4 bytes in the NMEA builds (`gpsLogMemOffset`, LOG_GPS_DATA), which the radio info does
     not tell apart. STM32 OpenGD77 radios get the LUCZ carried as read, without the
     `C 6 0` first: their firmware source is not at hand.

666. Three changes for a background run where everything is cached. Coverage shares are
     cached per repeater in one file per zone (`COVERAGE_SHARE_CACHE_VERSION` 3), not per
     repeater set: a share depends on the zone and the repeater only, and each cut pass
     asked with fewer repeaters (owner's log, 236 then 160), so everything ran again. The
     "uncached links" index is binary int64 with a numpy check (16 ms instead of about
     170 ms per candidate of 30000 cells), since the JSON index had grown to 2.1 GB and
     the check took 10 to 20 s a pass. And `write_atomic()` names its temporary file per
     thread too: worker threads of one process write the same zone's share file. Bars that
     count links are green while links are computed and blue while they only come from
     the cache (`generation_progress.is_computing()`, background status `computing`).

667. The RadioFoundry YAML carries each C4FM channel's `radioFoundry` block (`mode: YSF`,
     `transmit`) and the YSF callsign under the top-level block's `modeSettings`
     (RadioFoundry `docs/spec/qdmr-yaml.md` 3.7, `_add_mode_blocks()`). Before, only the
     cable transfer's channel tags made a channel C4FM; the editor imported the YAML's
     receive-only DMR stand-in as it stands, a channel that never transmits. The channel
     element stays the stand-in (`rxOnly: true`), as the spec has it, so qdmr still reads a
     channel that never transmits. DG-IDs and DN/VW are left out: the kind's defaults, the
     same as the tag.

668. **Digital-voice calling channels from the band plan (owner: "gibt es eine simplex c4fm
     anruffrequenz? dann die in den codeplug aufnehmen. dito Dmr?").** IARU Region 1 names
     one digital-voice calling frequency per band for every digital mode (145.375 and
     433.450 MHz), not one per mode. `bandplans.yaml` gets it as `dv_call` (Region 1 only;
     no source for the other regions, and it is not in `Bandplan.missing()`, so they get no
     warning that never goes away). cpgen writes one channel per mode on it, "DMR CALL 2M"
     and "C4FM CALL 2M", placed with the FM calling channels; a mode the radio lacks or the
     codeplug's mode filter leaves out is skipped (the FM calling channels stay unfiltered,
     as before). The DMR channel uses the simplex convention CC1, TS1, talkgroup 99, as its
     own contact (`GeneratedChannel.contact`/`timeslot`, the business radio mechanism);
     `attach_channel_contacts()` now names a missing contact as the channel names it
     ("99/Simplex"). Hytera's CPSProgrammer format writes TS2 only and warns, as for
     business radio.

669. **DMR simplex channels on TG 99 get the receive group "Simplex" (owner: "Brauchen wir
     eine eigene empfangsgruppe für die simplex-verbindungen?" - "ja").** "BM Pinned", the
     group every other DMR channel references, lacks 99: a radio that filters by receive
     group dropped every simplex call, and a simplex frequency needs none of the network
     talkgroups. `is_simplex_talkgroup_channel()` (DMR, no network, RX = TX, contact 99,
     never business radio) covers the DMR calling channel and a manual simplex channel with
     `default_talkgroup: 99`; `build_receive_group_lists()` adds the group only when such a
     channel exists. The choice per channel is `receive_group_chooser()`, shared by AnyTone,
     OpenGD77 and CPSProgrammer, which before each computed the "BM Pinned" or none choice
     on their own.

670. **RadioFoundry cable jobs check the board name (owner: "prüft der radiofoundry
     installer ob das richtige gerät dran hängt?" - "ja").** The radio type of the CPS info
     (6) is the same for every HR_C7000 board and the MD-UV380, so only the family check
     (MK22 or STM32) ran, and a GD-88 took an RT3S codeplug. The radio's debug link names
     its board (view 28 `board.name`); `RadioFoundryModel.board_names` holds the names of
     `boards/<board>/board.c` (`BOARD_T_NAME` in `board.mk` for the AT-D578UV and its Artery
     build), and `check_board()` refuses any other name, and a firmware that names none,
     before anything is read or written. Checked live: the GD-88 reports "GD-88", the RT3S
     "MD-UV380"; each was refused for the other's model.

671. **FM calling channels are named "FMW CALL 2M" (owner: "die FM Call Frequenz im Codeplug
     analog zu c4fm und dmr mit fm bezeichnen. ist das wide oder narrow? entsprechende FMW
     oder FMN").** They run 25 kHz wide (`call_plan()`), so the prefix is "FMW";
     `bandplan.CALL_MODE_PREFIX` follows `CALL_WIDE_BAND`, so the name can't disagree with
     the bandwidth. A radio with `compact_names` (VR-N76: FM only, 10 characters) drops the
     prefix: it said nothing there and cut the name to "FMW CAL500".

672. **qdmr YAML takes an OpenGD77 row's contact from its "Contact" name; the VR-N76's FM
     calling channels are "FMWCALL2M"/"FMWCALL70" (owner: "die dmr call frequenzen stehen
     hier auf TG8 senden. das ist falsch", "FMWCALL70 ist am besten").** `qdmr.py` gave
     every OpenGD77/RadioFoundry channel the default talkgroup, because the OpenGD77 table
     has no contact number column; it now looks the row's contact name up in
     `resolved_talkgroups` (empty or "None", the C4FM stand-in, is the default) and refuses
     an unknown name instead of guessing a number. This also fixes business radio contacts.
     Overrides #671 for `compact_names`: the radio keeps the mode prefix without blanks and
     drops the frequency digits (`bandplan.COMPACT_CALL_LABELS`).

673. **`write_atomic()` retries `os.replace()` on PermissionError for up to 3 s.** On
     Windows a replace fails while another process has the target open (Python opens files
     without FILE_SHARE_DELETE). The screenshot tour's two language processes share one
     cache and the English map showed "PermissionError: [WinError 5]" with the user's
     path; the GUI and the CLI, or two GUIs, hit the same. A reader holds a cache file for
     milliseconds, so a short retry with backoff (10 ms doubling to 200 ms) is enough; a
     file still locked after `REPLACE_RETRY_S` raises as before.

674. **RadioFoundry updates from cpgen, from our own unofficial builds; never a first install
     (owner, 2026-12-26: "#612 -> flasht keine initialinstallation. wenn radiofoundry schon
     drauf ist, können wir das tun", "immer mit --no-reporting flashen").** Narrows #612.
     Planned, not built (TODO "RadioFoundry firmware update from cpgen"). Reasons:
     (1) RadioFoundry has no release yet, and its web installer builds every image on
     request at its build service (`POST /v1/builds`, `docs/dev/web-flasher.md`), which is
     internal and has no download; using it without the project's consent would be guessing
     an unpublished interface. (2) The repository builds everything except the AMBE codec
     (submodules in `third_party/`, `arm-none-eabi-gcc`, `csky-elf-gcc`), and an update
     needs no codec: `rfoundry` keeps the one in the radio, and where it has to move
     (MD-380, MD-9600) reads it back over the debug link first. (3) MIT allows building and
     shipping images without asking (`FORKING.md`), on condition that the notices travel
     with them; the name is not licensed, so our builds say "unofficial build of
     RadioFoundry `main`". (4) The flashing stays RadioFoundry's own code: `rfoundry`
     from `rfoundry-tool.zip` of the same commit as the image (the manifest check refuses a
     board or codec profile the tool doesn't know), run unchanged in its own process,
     because its CLI asks with `input()`; calling its internals would copy `cmd_flash`'s
     order of steps. So neither a uv git dependency (only the package, without the serial
     tools) nor a submodule in cpgen (58 MB, a second pinning mechanism next to `uv.lock`).
     (5) Images come on demand from the release of a separate build repository, never
     inside cpgen's packages: weekly builds would always be newer than a cpgen release, a
     user needs one image of about 25, and cpgen's own "latest" release stays clean.
     (6) Only the presets are built; the radio reports `preset=` over the debug link, and a
     custom build goes to the web installer instead of losing features. (7) A first
     install needs the stock file, codec, bootloader key, backup and codeplug conversion,
     which the web installer does and cpgen would have to keep in step.

675. **RadioFoundry codeplugs get P25 and NXDN channels (owner, 2026-12-26: "bau auf
     radiofoundry kanäle für alle unterstützten Modulationen, soweit sie in den Quellen
     stehen").** RadioFoundry's kind registry (channel-modes.md 4) has, besides FM and DMR,
     YSF (103), P25 conventional (2), P25 trunked (3), NXDN conventional (4), DMR Tier III
     (1) and DMR AES (5). Repeater sources list P25 and NXDN (RepeaterBook, HearHam,
     przemienniki.net, UK Repeater, SRAL); no source lists trunked systems, Tier III or
     AES, and RadioFoundry has no M17 or D-Star kind, so only P25 and NXDN are added
     (`DEVICE_MODULATIONS`, `RadioFoundryModel.modes`). They are stored like C4FM (#603,
     #668): the open-firmware record as the safe stand-in (receive-only DMR, contact none =
     talk group 1, `opengd77.STAND_IN_MODES`), the YAML block `radioFoundry: {mode,
     transmit}` for an editor import, and a channel tag in cpgen's transfer
     (`radiofoundry_image.KIND_TAGS`). No source gives a NAC, RAN or NXDN rate, so nothing
     is guessed: the YAML leaves `settings` out and the tag's parameter block is zeroed,
     both of which the editor and the firmware read as a new channel of the kind (P25: NAC
     0x293 both ways, normal squelch; NXDN: 9600 bit/s, every RAN received, RAN 1 sent,
     RAN squelch; p25-codeplug.md 2, nxdn-codeplug.md 2, `mode_p25.js`/`mode_nxdn.js`
     `newParams`). The transfer file's list is now `kinds` with each entry's kind; a file
     written before lists its C4FM channels under `ysf`, read as YSF
     (`radiofoundry.plan_kinds()`). No NXDN unit ID is written: the radio uses its DMR ID
     where it fits 16 bits, else 1.

676. **NXDN channels run at 4800 bit/s by default (owner, 2026-12-26: "mit welcher nxdn
     bitrate arbeitet wpsd? Die sollte der default sein").** Overrides #675's NXDN rate,
     which was RadioFoundry's editor default (9600 bit/s). WPSD and Pi-Star run MMDVMHost
     on the MMDVM firmware, whose NXDN demodulator is fixed at 4800 bit/s: g4klx/MMDVM
     `NXDNDefines.h` has `NXDN_RADIO_SYMBOL_LENGTH = 10` samples at 24 kHz, so 2400
     symbols/s of 2 bits, and a 384-bit frame. The author moved MMDVM to NXDN 4800 in
     December 2017 and did not make 9600 switchable, so that systems stay compatible with
     the existing network. A RadioFoundry channel at 9600 bit/s would neither reach a
     hotspot nor an MMDVM repeater. The tag's NXDN block sets byte 0 bit 2
     (`radiofoundry_image.NXDN_RATE_4800`, nxdn-codeplug.md 2) and the YAML block carries
     `settings: {rate9600: false}` (`radiofoundry.KIND_SETTINGS`); RAN and squelch stay
     the editor's defaults.

677. **The NXDN unit ID comes from radioid.net's NXDN database; without one it is 1, with a
     warning (owner, 2026-12-26: "ermittle die nxdn ID eines rufzeichens wie die DMR id.
     wenn keine vorhanden, nimm 1 und gib eine warnung aus").** NXDN IDs are their own
     16-bit numbers (MMDVMHost `NXDNControl.cpp` reads the source as `unsigned short
     srcId` and looks the callsign up by it), so a 7-digit DMR ID is no fallback;
     RadioFoundry itself would send 1 for it (nxdn-codeplug.md 1). radioid.net answers
     `/api/nxdn/user/?callsign=` like its DMR user API, the ID in `radio_id`
     (`radioid.Radioid.get_nxdn_ids()`, cached per callsign). cpgen asks only for a radio
     with NXDN in `modes` (`cpgen._resolve_own_nxdn_id()`, `Codeplug.nxdn_id`, the
     smallest of several) and writes it only with NXDN channels: the YAML's
     `modeSettings: {NXDN: {unitId}}` and kind 4's radio-wide record (key 0x0A04, the
     unit ID over its front, later bytes kept) in cpgen's transfer. An SWL profile
     writes none. Missing: unit ID 1 and a warning that names the effects (no callsign on
     hotspots, repeaters and reflectors; ignored where only registered IDs are admitted)
     and how to get one (request it at radioid.net, then generate again).

678. **The live lookups after the zone build honour the cancel event.** A manual
     generation hung on "waiting for the background generation to stop" while the
     background job showed "Zone 57/57": after the zones, `assemble_codeplug()` ran cluster
     roaming, the static-talkgroup and heard-contact BrandMeister lookups and the per-ID
     radioid.net talkgroup names without ever checking `cancel_event`, so an interrupt waited
     for all of them. `_raise_if_cancelled()` now runs between these steps, the static-TG,
     heard-contact and `_radioid_talkgroup_names()` loops get the event, and the existing
     `ZoneCheckCancelled` path ends the run.

679. **P25 and NXDN calling channels on the IARU digital-voice calling frequency.** IARU
     Region 1 names one "Digital Voice calling" frequency per band (145.375 and 433.450 MHz)
     and no separate one for P25 or NXDN, so `bandplan.DV_CALL_MODES` gains both and a radio
     with the mode (RadioFoundry today) gets "P25 CALL 2M" and
     "NXDN CALL 2M" next to DMR and C4FM. They run with the modes' default parameters
     (P25 NAC 0x293, NXDN 4800 bit/s, TX RAN 1, RX every RAN) - no invented calling
     convention; a radio without the mode keeps getting none (`model.modes`).

680. **The capacity take-back is a reported, cancellable step.** Owner screenshot: the
     background button stood on "Zone 57/57" for over 30 minutes while the log showed
     "trying Italy again whole", then Czech Republic, Poland and so on - #590 tries each
     country cut for capacity again whole, and each try is a full `generate_zones()` of
     several minutes for a many-country codeplug, with no progress event and no cancel check,
     so a manual generation also waited for it. The take-back now sends `CAPACITY_PHASE`
     events (`generation_progress.STEP_PHASES`, shared with the PDF step: own bar, button
     text "Retrying reduced countries 3/6"), checks the cancel event before every try, and
     `generate_zones()` takes a `cancel_check` it calls between its build stages.

681. **Several NXDN IDs are chosen like DMR IDs, through one shared selector.** Owner: a
     user with several NXDN IDs gets a dropdown as for DMR. The per-codeplug config key
     `nxdn_id` (also settable through `config_tools`/MCP) is preferred, else the smallest of
     `available_nxdn_ids`; a saved ID radioid.net no longer lists stays selectable. The GUI's
     DMR-ID dropdown logic moved into `_OwnIdSelector` (lookup method, texts) with
     `OwnIdLookupWorker`, and both dropdowns use it instead of a second copy; the NXDN row is
     shown only for a model with NXDN in `modes`.

682. **Every step after the zones has a bar, a busy one when its amount is unknown.** Owner,
     with the window at "57/57 100 %": "gehts hier noch weiter oder ist der fertig?" The
     channel/zone build (repeated per country cut) and the live contact lookups ran for
     minutes unreported. `BUILD_PHASE` and `CONTACTS_PHASE` join `STEP_PHASES` (extends #680);
     without a total they show a busy bar and "Running", not an invented percentage.

683. **One place for the GUI's look (`ui_theme.py`); no application style sheet.** Owner: improve
     design, style and usability "ohne die Funktionalität zu ändern". Colours are looked up by
     role (text, notices, row tints), each with a light and a dark value readable on that theme
     (WCAG AA for text): fixed greys and pastel rows left white text on pink in the dark theme.
     `CardGroupBox` and `FormLayout` replace the plain Qt classes. An application style sheet
     would put hundreds of widgets behind Qt's style-sheet style, and drawing overrides in the
     application's proxy style cost a Python call per control (GIL, tab-switch rule), so only
     the few widgets concerned are styled. Measured: window build and tab switch as before,
     and the collected config is identical. The toolbar has two rows (actions, background
     work) and one accent button. A codeplug section that follows the global settings is now
     marked " (wie global)" with a tooltip instead of the long " (globale Einstellungen
     übernommen)", which pushed tabs out of the window. The source comparison caps the
     frequency, mode and source columns: one repeater with many frequencies had made a row
     taller than the window, seen as an empty red box.

684. **Spread markers are laid out again after every zoom, from the true position.** Repeaters
     on one mast are drawn as a small ring measured in pixels. It was computed once, while the
     map could still be at a low zoom because its container had no final size; a pixel ring
     then meant kilometres, and after the map refitted, the repeaters stayed there (seen in a
     README screenshot: `DB0ZB-2FM` outside its zone). Each entry keeps its real position in
     `site`, and the ring is recomputed on `zoomend`, before the labels are placed.

685. **One macOS arm64 build again: `xcode-27`; `macos-latest` dropped.** Owner: "nimm das was
     funktioniert und lass das andere weg." Overturns the double arm64 build of #565 (Intel,
     the macOS 15 floor and the pins stay). `macos-latest` got no runner for v0.0.41 and
     v0.0.42, which showed complete releases as failed; `xcode-27` built v0.0.40 to v0.0.42.
     The cost: `xcode-27` also got no runner once (v0.0.39), and then the release has no
     Apple Silicon package until the job is run again. With one job per file name the
     "first upload wins" step went too, so a re-run replaces its own files.

686. **The countries that fit are counted from one build, not tried out.** Owner, PD985 stuck
     at "Belgium cut, building again": "versuch mal hier inteligenter zu raten was weg kann",
     "das dauert ewig so, das geht so nicht". The loops of #588 and #590 built the whole
     codeplug once per country cut and once per country taken back (24 builds with 11
     countries). Cutting a country frees only the channels that no other zone holds, plus its
     own country zones; every other zone stays the same. So `generate_zones()` records both
     numbers per country (`Codeplug.country_zone_usage`), `_countries_that_fit()` keeps whole
     countries in list order while they fit, and one more build makes the result. Compared
     with the old loops on sample configs: the AT-D890UV is identical (2 builds instead of
     14), the GD-88 keeps the same countries (2 instead of 24). No bisection: the count is
     exact, so there is nothing to search. Should a build still be over, the selection gives
     up its last country with zones and is built again. A model without country zones (Hytera,
     VGC) is never retried: there, all 24 builds had the same 1340 channels. Also changed:
     the members of every non-country zone are kept with the coverage check off too, and
     `known_repeaters` keeps a cut country's repeater frequencies from returning as OV simplex
     channels (the GD-88's one channel less). `CAPACITY_PHASE` (#680) is gone with its step.

687. **The MCP reads repeater counts per zone from the last generation.** Owner: "gib dem
     mcp server zugriff auf die gecachte information: wie viele relais pro geo zone, pro dok,
     pro distrikt und zwar vor und nach zerlegung/anpassung", and how many can be in scan and
     roaming lists. A simulation takes minutes with many DOK zones, so every generation stores
     the counts in `view-snapshot.json` (`zone_repeaters`), a refused one too - that is where
     they matter most. "Before" is recorded inside `generate_zones()`
     (`Codeplug.zone_candidates`), because split pieces and shrunk radii no longer show it.
     Repeaters are counted, not channels: simplex channels (calling, OV round tables) are in
     every zone, and scan or roaming lists get channel copies. The answer says when the
     configuration file changed since, instead of silently simulating again.

688. **One register of radios for the GUI and the MCP, and the MCP may change a codeplug's
     radio.** Owner: "der ki auch zugriff auf die Geräteauswahl pro Codeplug und die
     gerätegrenzen geben". The manufacturer list, model registries and capability sets lived
     in `config_gui.py`, which the MCP server must not import; they moved to
     `device_models.py` instead of getting a second copy. `device_info()` reads every limit
     from the model object. `set_device` accepts only known models and removes the settings
     the new manufacturer's config class does not have (`aprs_via`,
     `import_optional_settings`, ...), since that class refuses unknown fields and the whole
     file would no longer load. Business radio stays untouched (#627).

689. **A cut DOK/Distrikt zone chooses its roaming members after the cut.** Owner: "beheben".
     The members were cut to the roaming list size when the zone was built and the zone was
     cut to the device size later; members the second cut dropped were not replaced (17 of 31
     places used with 72 candidates, seen in the numbers of #687). `_cut_full_area_zone()` now
     calls `_area_roaming_channels()` on what stayed. Geo zones already did it in this order.
     The rule itself (position along the zone's main axis) is unchanged.

690. **Roaming lists are cut by the zone rule.** Owner: "Roaming auf dieselbe Regel
     umstellen". A DOK/Distrikt zone's roaming list kept the first members along the zone's
     main axis, so those at one end; a circle was cut by distance only with
     `sort_by_distance` and refused otherwise. Both now go through `_cut_member_list()`, which
     the scan lists already used: coverage share, mean quality, distance, as
     `cut_full_zones_by` says (#596). Changes the last sentence of #689. With `"distance"` a
     circle behaves as before, refusal included. An AnyTone route is still split along the
     route instead. The cut is reported (it was silent) and named in the zone's tooltip.

691. **Results kept in RAM share one budget, and the slow part was geometry, not reading.**
     Owner: keep parts of the cache in memory to build faster, in tiers per memory size, "RAM
     zur beschleunigung ausnutzen, aber nicht rumasen", and small computers must stay usable.
     Profile first: with every verdict cached, a DOK codeplug still took over five minutes. More
     than half of that was one shapely `Point` per repeater and zone part, and one `Polygon` per
     hexagon for the coverage shares; reading files was under a tenth.
     Array geometry: `_project_points()` with `shapely.points()`, `shapely.distance()` and
     `shapely.polygons()` - the same arithmetic and library calls on arrays, so the same results
     to the last digit. The candidates' keys and coordinates are prepared once per zone
     (`_CandidateSet`), not once per part.
     RAM: `memory_store.STORE`, two pools, least recently used first out. A kept zone result is a
     few KB: positions in the sorted candidate keys, never repeater objects, because every
     build changes its own. A result that used other zones' cells (`contained_parts`) is not kept,
     as its key cannot say when those change. Elevation tiles and candidate plans are not kept:
     tens of GB, and only needed when something is really computed.
     `_shared_repeater_caches` kept every loaded path-loss file until the process ended, meant for
     a short command line run. It is now a weak dictionary (one object per file while anyone holds
     it - Rust results are imported into that object) and the store keeps them within its limit,
     never dropping unsaved values. Two sorted arrays replace the dictionary of texts: 16 bytes a
     cell, about a seventh.
     Limits: 8 GB in all on a 32 GB machine (owner), other sizes scaled; at most a quarter of the
     free memory; nothing below a reserve of 2 GB, or an eighth of the installed memory where that
     is less, since an 8 GB machine rarely has 2 GB free. The results come before the path losses
     when memory is short. A thread checks every 20 s and empties the store after 15 idle minutes,
     so an open window does not hold memory for nothing.
     Compared with the code before on copies of the owner's caches (AT-D890UV and PD755): same
     channels and zones; 334 s and 302 s became 30 s and 34 s, a second build in the same process 9 s
     and 6 s. The finished results of three large codeplugs took 10 MB. A simulated 8 GB machine
     with 1.5 GB free was as fast; with the store off the builds took 60 s and 34 s. Really
     computed zones (Rust, elevation data) gave the same verdicts, shares and path-loss files.
     Only the order inside `accepted_outside_repeaters` of a freshly computed zone varies, as it did
     before (worker threads).

692. **A build does not wait for Last Heard the background fetches anyway.** Owner: "Können wir das
     vorab automatisch im Hintergrund tun". The warm-up (#465, #475) already ran at each change of
     day, but only with the window open. Opened in the morning, a build started at once stopped
     the planner (foreground work) and made 91 Last Heard queries and over 200 radioid.net
     lookups itself. Now the GUI process accepts data up to 7 days overdue while the planner is
     on, and the planner, a process of its own, refreshes it by the strict rule. Seven days: the
     90-day union of the snapshots hardly changes in that time; after a longer break the build
     queries live again. Not for repeater lists: a build should have current repeaters, and they
     are a few downloads. A codeplug built with yesterday's snapshots counts as built today, so
     heard contacts may lag a day. No scheduled system task: cpgen installs nothing that runs
     while it is closed.

693. **What a build used past its due date is fetched first.** Owner: a user who only opens the
     program to build and closes it again never gets the background's data (#692). The warm-up had
     to build every codeplug again before it knew which queries were due. The build knows them, so
     the GUI process notes each one and hands the list to the plan that starts after the build. A
     pause of 1 s instead of 5 s: without #692 the build would have made the same requests with no
     pause. The normal warm-up waits for this thread, so the rates do not add up. The list is
     neither stored nor older than today: stored, it would keep asking for repeaters no codeplug
     uses. Whoever closes the program at once still gets the live queries in the build after 7 days.

694. **BrandMeister's talkgroup list is cut to whole groups, not dropped (supersedes #6).** Owner:
     a GD-88 with 11 DOK zones had seven contacts ("viel zu wenige"). #6 kept only the pinned
     talkgroups when the list does not fit, because a cut by ID order is arbitrary. Whole groups
     are not: up to 99, each country's MCC (the callsign's country, then the codeplug's repeaters'
     countries by number), then the other 3-digit ones; a group that does not fit completely is
     left out. MCCs come from the repeaters' DMR ids (`country_mccs()`, shared with the APRS
     talkgroup). Heard contacts keep their priority: the list only fills what they leave.

695. **DOK and Distrikt zones have the geo-zones' BrandMeister options, once per codeplug.** Same
     request. `dok_read_static_talkgroups` and `dok_collect_heard_contacts` mark the built zones;
     the collectors now follow the zone's flag, not its "+" name. One pair per codeplug, since DOK
     zones are a list of names without settings of their own. Off by default like the geo-zones':
     a codeplug with 28 DOKs and their neighbours has several hundred BrandMeister repeaters, one
     daily query each plus one per talkgroup.

696. **cpgen says when it can be closed, and can finish on its own.** Owner: a hint when the data
     is fetched, and an offer on closing to finish minimized and then quit. Both leave the All-DOK
     pass out: it can take days, so nobody would ever see "can be closed". Finishing minimized
     therefore plans with scope "codeplugs", from the saved file, since discarded edits must not
     come back. An error also ends it, because nobody watches a minimized window. Restoring the
     window cancels the quitting: the user is working there again. No question while the
     operating system ends the session, which would block the shutdown.

697. **Copying settings: several targets, two sections off at first.** Owner request. "Codeplug
     settings" and "Device defaults" mostly describe one radio, so copying them by accident
     changed more than wanted. No target is ticked at first, and "Overwrite" needs at least one
     target and one section.

698. **The channel map is never empty without need (amends #108, #499, #503).** Owner: compute the
     channels of all codeplugs in the background, at the latest when a codeplug's tab opens; keep
     the result over restarts; and say when a configuration change needs a new calculation.
     #503 emptied the map after a change; now the old result stays under a notice, and only the
     values used elsewhere (zone fill, channel counts, the pickers) treat it as missing. #499's
     exact key includes source mtimes and the program stamp, so nearly every morning and every
     update missed it: a pointer per codeplug now names its newest result, and the button shows
     that result's date. Edits still start no build (#503's reason holds); the background
     computes from the saved configuration only. It waits until the planner's data is fetched,
     so both never query the same service twice, and leaves codeplugs to the generation once the
     planner is done, whose snapshot is the same result. An automatic build that failed is not
     repeated for the same configuration.

699. **DOK zones read talkgroups and heard contacts by default; the channel map never does
     (amends #695, #698).** Owner. `dok_read_static_talkgroups` and `dok_collect_heard_contacts`
     are on when the config does not name them; a saved `false` stays. Off by default had left
     codeplugs with a handful of contacts and nobody knew why. Measured on the owner's cache: 167
     repeaters name 443 different talkgroups, which fits a 1024-entry contact memory. The preview
     (`CodeplugChannelsWorker`) skips these queries, since they change no channel, and says below
     its limits that the contact count is incomplete. So the background previews need not wait
     for the planner's data either: they start at once and skip codeplugs whose coverage is not
     cached yet.

700. **"Install codeplug…" generates only when needed.** Owner: a context menu entry that starts
     the calculation and jumps to the "Aktionen" tab. Files already generated from the saved
     configuration today are opened directly; a refused codeplug opens on its recommendations.

701. **Contacts of channels count in both contact budgets; the map's ETA uses the last run.** A
     GD-88 with 803 heard contacts was refused with 1025 of 1024 entries: `heard_contact_budget()`
     did not know `channel_contact_ids()`, while the talkgroup budget kept room for them. Both
     budgets now count them, once. The channel calculation knows its amount of work only while it
     computes coverage; the remaining time of everything else comes from the duration of this
     codeplug's last calculation, stored beside its result. Background runs do not replace that
     value, since they share the machine with the planner.

702. **Contact memory: frequency with recency, and rare talkgroups give way.** Owner chose this
     over a fixed share for stations. A record counts half after 14 days
     (`HEARD_HALF_LIFE_DAYS`), so somebody heard yesterday beats six calls 80 days ago. Stations
     heard on the zones' own repeaters still come first. Talkgroups that were only active, static
     on no repeater, are optional extras: when the talkgroups alone exceed the memory, the least
     used go, named in the log. That is no silent truncation of configured data; manual and static
     talkgroups are never dropped, and if they do not fit the codeplug is refused as before.

703. **A country is a map entry of its own, not a zone.** Owner: the countries with alphabetical
     zones should be shown "wie eine zone". `cpgen.map_zone_details()` names the country of each
     `#` zone; `_country_map_zones()` joins them for the map and the table. They stay out of
     the panel's `_zones`, which other parts read as the codeplug's real zones. Off by default,
     since a country's channels bury the geo-zones. The border is Natural Earth's 1:10m,
     simplified once to a 2 MB file, because parsing the 13 MB original holds the GIL for half a
     second. Parts outside the box around the country's channels are left out (France's
     overseas departments zoomed the map out to the Atlantic).

704. **Maximum cache age: default 30 days, never below 14, and one setting for all lists.**
     Owner. `DEFAULT_MAX_CACHE_AGE_DAYS` is the only place with the default (the clients had
     their own 90). `cache_age_days()` lifts a smaller value on load, so a hand-edited file
     cannot go below what the GUI allows. The single-file lists had a fixed 24 hours (HearHam:
     11 MB a day) although the GUI's hint promised the setting for them; they now follow it.
     Exceptions: EchoLink and FM-Funknetz (4 h, online state) and ircDDB (24 h): its list holds
     only what is active at that moment, and `ircddb.STALE_AFTER` (30 days) is judged from these
     samples - with one sample a month a single absence would flag a repeater. A 90 stored in an
     existing file is not migrated, since it cannot be told from a deliberate choice.

705. **A whole-number CTCSS tone is completed to the standard tone, without a conflict.**
     Owner, on DB0IO: FM-Funknetz and DF6AX list 118.0, the others 118.8. In the owner's cache
     137 of 387 DF6AX tones and 24 of 395 FM-Funknetz tones had lost or rounded their decimal.
     `complete_whole_tones()` runs for every source in `_fetch_sources()`, before the vote.
     No two standard tones share a whole number, cut off or rounded, so the match is
     unambiguous. Only whole numbers: 103.8 or 130 could mean several tones or a typing error,
     so they stay and are reported as before. The merge tolerance was not widened instead: that would let
     an invalid 118.0 win and be written into a channel. The source gets no correction report,
     since it means the same tone. Hand-entered channels are not touched.

706. **The transfer sets a standard key assignment, on RadioFoundry only.** Owner: key below PTT
     A/B, long dual watch; PTT plus that key the 1750 Hz burst, or else the other side key while
     held; top key DMR monitor, long scan; "wenn möglich auf dem Gerät beim installieren".
     RadioFoundry keeps the assignment in the codeplug's quick-key slots (`keyassign.h` layout 2),
     so it goes in with the same write (`radiofoundry_image.put_keys()`). It has no function for
     PTT plus a key, so the burst is on the other side key; its monitor has two states, not
     three. Which key lies below PTT differs per radio (`RadioFoundryModel.default_keys`, from the
     firmware's docs); for the DM-1801 Pro they only say upper and lower. The assignment
     overwrites the radio's own, because the owner wants it there after an install; the backup
     holds the old one and `default_keys: false` turns it off. Emergency on SOS or SK3 goes with
     it. OpenGD77's keys are fixed in its source (PTT plus SK2 already sends 1750 Hz) and it
     refuses writes to these slots; AnyTone's `OptionalSetting.CSV` has no key fields (#250).
     The read-back compares the slots only when cpgen wrote them, since OpenGD77 changes them.

707. **PMR446 and LPD433 power follows the ERP limit with a 40 cm whip.** Owner: "Leistung korrekt
     setzen unter Annahme von 40cm-gummiwurst als antenne". `low_power_step()` takes the highest
     level of the model's `low_power_steps` within `business_radio.max_tx_power_w()`, else the lowest,
     and warns. The whip counts as 2.15 dBi, the sellers' figure; at 3 dBi (the top of BTECH's range)
     500 mW would be slightly too much, but a whip on a handheld hardly reaches a dipole. Only P1
     and P3 are used, since the YAML has no name for P2. The watts are the firmwares' own level
     names; for the DM-32UV RadioFoundry's measured 0.75 W counts instead of the label 500 mW. A
     model without sourced watts gets its lowest level and a "not verified" warning. Freenet
     was not asked for and keeps the lowest level, as does business radio. OpenGD77's rows now
     carry the level (`P1`), so the CSV no longer sends these channels at master power.

708. **Repeater channels carry the repeater's position, other channels none.** Owner, for OpenGD77
     and RadioFoundry. `channel_position()` leaves out simplex channels, personal hotspots (the
     owner's home) and positions estimated from a town. The firmware uses the position only for
     distance, bearing and sorting, so the earlier "0" had no purpose. The CPS (2025-03-23) writes
     and reads a last column "Use Location", without which it would ignore the coordinates, and
     swaps the dot for the system's decimal separator itself. The YAML only takes a locator; the
     cable transfer is built from the YAML, so it has 8 characters (about 500 m), enough for this
     use and without a second data path.

709. **The VR-N76's APRS slot is muted.** Owner. The channel record's own `mute` flag; the factory
     slot has it off, so a transfer changes that slot in every zone once.

710. **The VR-N76 transfer sets its two side keys, after RadioFoundry's assignment (#706).** Owner.
     Commands from HTCommander and benlink; the slots were read from the owner's radio (firmware
     150). Key 1 already had A/B and, long, dual channel. Key 2 gets the monitor (short; its
     effect 27 there is in no source) and the tone call on the long press, where the radio had it
     already. The sources do not say how long that call lasts, so nothing promises "while held".
     No scan: the radio scans only channels with the scan flag, which cpgen does not set, and the
     double press keeps its function. The radio numbers its keys, no source says which is the
     upper one, so the texts say 1 and 2. A radio that refuses GET_PF is transferred without keys;
     one with other slots is refused before the first write.

711. **Business radio channels get their power by the ERP limit too (overturns #707's last part).**
     Owner: "auch beim betriebsfunk die erlaubte Leistung berücksichtigen". The channel now carries
     `max_power_w`, the watts allowed at the radio, computed once where the antenna is known: the
     whip for PMR446/LPD433, the station's gain and loss for business radio. The gain counts as at
     least 2.15 dBi, because 0 dBi is the station's untouched default and would allow 1.64 times the
     ERP. New step P6 ("Mid" in the YAML); not P9, which is 5 or 10 W by the radio's variant.
     APRS was already off on every channel outside the amateur service in all file formats. What
     a radio does on all channels (VR-N76 position at PTT release, RadioFoundry APRS via DMR and
     DMR GPS info) has no channel setting, so FEATURES.md names it.

712. **VR-N76 lower side key: channel/VFO, long 1750 Hz (changes #710).** Owner. The effect 27 that
     #710 found in no source is "Toggle Memory/VFO" in FieldHT (`Models/PF.swift`, firmware 147), and
     the owner's radio (firmware 150) had it on that press. The VR-N76 manual says T-CALL sends
     1750 Hz and draws P1 above P2 below the PTT. That the protocol's first button is P1 is
     assumed from the order, not stated anywhere. The monitor has no key any more.

713. **Roaming zones and scan lists are split by country only where a frequency requires it.**
     Owner: "Braucht's das im Fall von DL-Frankreich? Können wir dynamisch erkennen ob das notwendig
     ist". The split protects against the radio picking an input that is not allowed where it is;
     with equal ranges it only forced a manual zone change at the border and used up roaming zones.
     In the owner's AT-D890UV codeplug 17 of 18 split zones did not need it (55 zones become 30);
     Schleswig does, Denmark has 432-438 MHz. `country_suffixes()` serves both lists and checks
     every input against every country of the group. A country without CEPT data stays apart:
     `frequency_allowed()` says yes there only for want of information. Countries whose lists
     together exceed the radio's limit stay apart too, so a merge never causes a refusal. The table
     covers frequencies only, not power or licence class.

714. **RadioFoundry's P25 and NXDN channels are off until switched on (changes #675 and #679).**
     Owner: "NXDN ist nicht zwingend in die radiofoundry firmware einkompiliert", a check box per
     mode in the codeplug's settings, the same for P25. `CONFIG_P25` and `CONFIG_NXDN` are build
     options (`config/features.mk`); a channel of a missing mode only shows as "not in this build".
     Existing codeplugs are not migrated: nobody but the operator knows the firmware.
     `RadioFoundryModel.optional_modes` names mode and config key, and `resolved_model()` takes the
     modes that are off out of `modes`, so every later step (channels, calling channels, NXDN ID
     lookup, diagnosis) follows without a check of its own. C4FM has a build option too
     (`CONFIG_YSF`), but stays on: the owner named only these two.

715. **DMR and C4FM can be switched off too, both on by default (extends #714).** Owner: "c4fm wie
     p25 und nxdn abschaltbar. kann man dmr auch weglassen? Dann die auch dekonfigurierbar machen".
     `CONFIG_DMR=n` is an FM-only build, and `features.mk` refuses P25, NXDN and YSF without DMR, so
     `OptionalMode.needs` switches them off with it while their own ticks stay. The default stays on
     because every normal build has both and the change must not empty existing codeplugs. Without
     DMR the contacts are left out and the APRS send-via is FM whatever `aprs_via` says.

716. **A Last Heard destination is a talkgroup only if it was called as a group (narrows #168).** Owner:
     "Papagei 9990 ist ein direkter Kontakt, keine TG". The rows also list private calls; their
     `CallTypes` lacks "Group". The flag alone is not enough: in the owner's cache 9990 was called
     990 times privately and 222 times as a group by wrongly programmed radios, 262997 2512 to 79.
     So the majority over all repeaters of the codeplug decides, and 9990 is out in any case. A
     static talkgroup and one the user configures stay.

717. **A fixed station gets one geo zone filled to the device's limit (extends #489, excepts #596).**
     Owner: the wizard asks "ob eine Feststation oder ein Mobil/Handfunkgerät konfiguriert werden
     soll", then for the first "eine GEO-Zone mit maximalem Inhalt, sortiert nach Entfernung". A
     key of its own (`fixed_station`) and not just a large radius with `sort_by_distance`: the
     default cut by coverage share ranks by the zone's hexagons, which says nothing about one
     point, and Radio Horizon would compute a 300 km area for it. 300 km is only the outer limit,
     so that sparse countries fill the zone too. Filling up is the request, so the repeaters left
     out are not listed as dropped; the log and the map give the distance reached. The frequency
     rules are those of the country the point lies in, from the country borders: told by the
     repeaters around it, a station in Flensburg lost the German 70 cm repeaters, whose inputs
     Denmark does not allow. Without borders the countries of the repeaters within 30 km count. In
     an existing config the zone goes into the global zones, as codeplug-own zones are ignored
     without expert mode; the page says that the other codeplugs get it too. With expert mode it
     goes into the new codeplug's own zones, with the global settings copied but not their places.

718. **The echo test is the first contact, named `*9990 Parrot`.** Owner, after #716 had removed the
     wrong talkgroup: "jetzt finde ich den 9990 nicht mehr ... irgendwo am Anfang leicht
     auffindbar". The private contact had been there all along, behind about 960 talkgroups.
     `codeplug.contact_list()` now gives the one order all writers use: service contacts,
     talkgroups, other private contacts. The `*` and the number also put it on top where a CPS or
     a radio sorts by name. A contact the user configured for 9990 keeps its name and moves up too.

719. **One transmit power level per codeplug, default the radio's highest; OpenGD77 no longer uses "Master".**
     Owner: "bei allen Codeplugs gerätespezifisch die TX-Leistungsstufe auswählbar machen. Default:
     Maximale Leistung", used for all channels. The level is a key of the model's own list
     (`power_levels`, replaces `low_power_steps`), not a common scale: a radio shows its own names.
     "Master" is whatever level the radio's menu has, so it is no maximum and no choice; P9 is.
     OpenGD77 and RadioFoundry offer P1, P3, P6 and P9 of nine, because qdmr's YAML, which cpgen's
     transfer reads, names no others; the "+W-" level is the operator's own calibration. Channels
     outside the amateur service keep the legal level of #707 and #711, and the chosen level caps
     them. As it caps business radio too, MCP may not change it where business radio is on (#627).
     An unknown level means the highest instead of an error, so a change of radio never refuses
     the config.

720. **Watts per power level are device properties; "auto" picks the level per repeater for a fixed station.**
     Owner: "die Leistungen unter Geräteeigenschaften speichern und die Auswahl der Leistung wie
     vorgeschlagen umsetzen". `PowerLevel` has nominal watts per band plus, where sources disagree
     (data sheet against a measurement, 5 and 10 W variants of one model), the higher figure. A legal
     limit is checked against the higher one, a link is calculated with the lower one, so each errs on
     its safe side. Levels without a source stay unknown and the radio offers no "auto". The manual of
     the AT-D878UV series gives 1 W for Low, the leaflet of the II Plus 0.2 W and the ARRL measured
     0.23 W there, so only the II Plus has 0.2 W.
     "auto" needs 30 dB over the repeater's sensitivity: 20 dB is 100 % quality in Radio Horizon, 10 dB
     are reserve for buildings and trees. It applies only where the place of use is known: channels of
     a fixed-station zone that are in no zone of another place. Everything else keeps the highest
     level, because too much power is harmless and too little loses the contact. The default stays the
     highest level of #719.
721. **RadioFoundry over the network: one byte link, three kinds of address (owner: "installation per IP
     bei allen RadioFoundry-Geräten, die diese Möglichkeit haben").** `radio_port.open_port()` returns a
     serial port, a UDP port or a TCP port, and the protocols above it do not know which. RadioFoundry's
     own documents (usb-network.md, ppp.md, debuglink.md) put the serial protocols into UDP datagrams on
     port 3334; the radio drops IP fragments and large frames, so a datagram holds at most 548 bytes and
     a write block 512. An address with another port is a serial server on TCP. That second way exists
     because some default builds have no USB network for lack of RAM, the AT-D578UV among them.
     The restart after the transfer normally leaves the network mode, and the radio would be gone.
     cpgen therefore sets "start in network mode" before it and puts the stored value back afterwards,
     also after an error. OpenGD77 has no network port and does not get the entry.
722. **Every Radio Horizon cache writer uses `source_cache.write_atomic()`.** Three writers had their own
     temporary file and `os.replace()` without a retry. Windows refuses the replace while another
     process reads the target, and that stopped a whole generation. The shared function retries for up
     to 3 seconds. If a zone result still cannot be saved, the run goes on: the file is only a cache.
723. **The shipped DOK list and the verdict cache hold path losses, not verdicts per power (owner: "wenn
     wir die Liste für alle real vorkommende Geräteleistungen rechnen", then "go für alles").** The plan
     was nine power steps per repeater. But power, antenna gain, cable, sensitivity and minimum quality
     decide a verdict through one number only, the highest path loss the weaker direction bears
     (`maximum_link_loss_db()`). Storing the lowest loss per OV cell and repeater answers all of them
     with the same file size. The list goes up to 25 W: from 24.6 W on the assumed repeater with 15 W
     ERP is the weaker side. Beside it stand the losses that 2, 5, 10 ... 100 % of the hexagons stay
     within, for the coverage share; on three test cells that share was within 5 percentage points (more where a callsign has several records on a band), good
     enough to rank a cut. Losses are rounded to 0.1 dB, so a repeater exactly on the edge can differ
     from a full calculation. The list is keyed by outline, antenna heights and algorithm only.
     Own verdicts are kept the same way, as the lowest limit that reached and the highest that did not,
     and are shared by all codeplugs; the old verdict files are still read.
     Overturns the part of #561 and #571 that any value off the defaults makes the list not apply.
724. **Radio Horizon calculates with the radio's highest level, per band (owner: "wenn wir bei der
     ausbreitungsrechnung mit der maximalleistung des geräts rechnen").** `radiohorizon_device` gets
     `radio_power`. Configurations without the key cannot tell a 5 W the user typed from the default the
     GUI always wrote, so the untouched 5 W counts as "the radio's own" and any other value as entered.
     ERP and EIRP already are the radiated power and stay. Unknown watts keep the entered value, never a
     guess. Bands with different watts are selected separately and united, which is exact because each
     repeater is judged on its own.
725. **"auto" power also works for a small circle, not only for a marked fixed station (owner: a repeater in
     sight kept 50 W).** His home is a geo zone of one point and 1 km, not marked as fixed station,
     because that mark also fills the zone up to the radio's limit. Extends #720: one point and at most
     2 km radius count as one place. The level must do from the centre and eight rim points, so the
     worst spot decides. A larger circle keeps the highest level, and the log says why.
726. **All shards of the DOK list build use the same downloaded repeater lists.** Each of the 48 shards
     downloaded the source lists itself. In the run of 2027-01-01 hearham.com or przemienniki.net did not
     answer for seven of them, and their cells lacked up to 2353 callsign/bands. The merge called everything
     any shard knew "known", so those counted as checked and out of reach: a repeater covering two thirds
     of the cell S48 was gone. Now one job downloads the lists, tries a missing one again, and fails
     without it; the old list then stays. The merge also marks what a part did not know as undecided in its
     cells, so cpgen computes it itself instead of leaving it out.
