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
    channels/zones/channels-per-zone, scan-list channels) now raises `CodeplugLimitError`
    via `cpgen._check_device_limits()` instead, listing every violation at once so one
    fix-and-retry cycle can address them all.

13. **Every `max_*` device-capacity number is either from a vendor spec sheet or explicitly
    marked as an unverified, user-provided figure - never silently guessed.** `max_roaming_channels`
    (250), `max_roaming_zones` (64), `max_roaming_channels_per_zone` (64) and
    `max_scan_list_channels` (105, uniform across the whole AnyTone D868UV/D878UV/D890UV/
    D578UV family - an earlier guess split it 250 default / 50 for three specific models,
    which was wrong) are all user-confirmed numbers, not independently verified against a
    published spec sheet; their own docstrings say so. Don't tighten or loosen one of these
    without a real source or explicit user confirmation - a wrong hard limit either blocks
    valid work or lets an invalid codeplug through.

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

20. **`ovfrequenzen.yaml` is never read, written, staged, or committed by an agent, under
    any circumstances.** It's a real user's private German DARC Ortsverband frequency list,
    deliberately kept out of version control. See [AGENTS.md](AGENTS.md) for the git
    workflow (stash it before an operation that would touch it, pop it back after) this
    implies.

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
