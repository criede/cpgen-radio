# cpgen Roadmap

The living task list/roadmap for cpgen - moved out of `README.md` (which stays focused on
setup/API information) into its own file. Check items off when they are implemented; add
new ones under the appropriate category, or create a new category when necessary.

## qdmr export

- [ ] Separate repeater-access tone bursts from CTCSS in shared source data and
  all exporters; the Hytera CSV reader already excludes the observed 1750-Hz value.

- [x] Add a shared YAML exporter alongside native CSV/ZIP output for supported devices.
- [x] Map automatic APRS reporting and supported device-specific settings to qdmr
  extensions.
- [ ] Verify generated configurations with qdmr and physical devices; current offline
  checks cover YAML structure, all model adapters and reference integrity.
- [ ] [RadioFoundry](https://radiofoundry.org): open a generated `radiofoundry-codeplug.yaml` in the real Codeplug
  Editor and on a radio. Open questions: does the per-channel `roaming` flag survive the
  import (its `codeplug.h` calls the field read only)? Is APRS sending possible on the
  MD-380 (only "No APRS RX" is documented)? Give the in-progress and planned ports their
  `cps_offset` once their boards appear in the [RadioFoundry](https://radiofoundry.org) source (until then they have no
  cable transfer). Check the cable transfer on a radio with a non-zero offset (DM-32UV,
  DM-1801 Pro, DM-36: 0x700000; RT10: 0x110000) - only the GD-88 (offset 0) was tested.
- [ ] [OpenGD77](https://www.opengd77.com) cable transfer for the MK22 radios (GD-77, GD-77S, DM-1801, RD-5R): real
  EEPROM written with `W` 4, flash image without the 0x20000 offset (open-firmware-cps.md
  7.1). Only the STM32 radios (RT3S tested) have it now. RT3S retest 2026-12-25: changed
  codeplug written (2 sectors), read back as encoded except the LUCZ block (0x6000, the
  radio's last-used channel per zone, rewritten by the radio after the reboot - harmless),
  original restored byte for byte.

## Country zones

- [x] Partition multinational repeatermap data before country merging, so alphabetical
  country zones contain only that country's stations; reuse filtering in comparisons.

## Contacts

- [ ] Receive groups lose talkgroups (all DMR radios, noticed with [RadioFoundry](https://radiofoundry.org)).
  Every DMR repeater channel uses the one list "BM Pinned": the codeplug's own talkgroups, 8, 9
  and the static ones of all repeaters. `codeplug.build_receive_group_lists()` sorts by ID and
  cuts at 32 members (Hytera 64) without a message, so long regional IDs (262xxx) go first, even
  ones the user entered by hand. Calls on them are not heard on a channel whose own contact is
  another talkgroup. First step: put the user's own talkgroups first and name what is left out in
  the log. Better: one list per repeater with 8, 9, the user's own and exactly that
  repeater's static talkgroups; equal lists shared. Where the radio has too few lists
  ([RadioFoundry](https://radiofoundry.org) and [OpenGD77](https://www.opengd77.com): 76), one list per zone, else "BM Pinned" as now. Open: the list
  limits of the other radios (vendor source, never guessed).
- [x] Fix Hytera duplicate talkgroup aliases and share ID-based references across contact,
  RX-group and TX-channel import; verify CPS contact import by exporting it back.
- [x] Reconcile Hytera roaming aliases without order-dependent full deletion and wait for
  actual list changes. Verify offline using simulated CPS state transitions.

- [x] Cache BrandMeister Last Heard as at most one run per day and repeater/query, retain
  each run separately for 90 days, use their union during codeplug generation, and let
  Cache Management delete one day's runs, every run for one repeater, or all runs.

## Scan Lists & Roaming

- [x] Keep the receive frequency encoded in AnyTone roaming-channel names consistent with
  the actual 12.5-kHz channel frequency while respecting CPS's 15-character name limit.
- [x] Centralize roaming eligibility for every device: only concrete BrandMeister DMR
  channels may contribute; exclude DMR+, other networks, and FM for AnyTone and Hytera.
- [x] Fix: the main-window scan-list display showed only a bare count rather than a fraction, bar graph, and percentage (now separate "Scan lists" / "Maximum channels per scan list" columns with bars).
- [x] ~~Document how geo-zones are selected automatically as scan lists~~ - obsolete: scan-list
  assignment is no longer automatic at all, see the next item.
- [x] Make scan-list assignment opt-in per geo-/OV-/Distrikt-zone ("Scanlist aktivieren", both
  Hytera and AnyTone), truncating an oversized selection to device capacity instead of
  leaving it unselected/refusing generation; duplicate a channel shared by several selected
  AnyTone scan lists so `Channel.CSV`'s single "Scan List" field stays correct for each one
  (see ARCHITECTURE.md's "Opt-in Hytera/AnyTone scan-list selection", DECISIONS.md #327/#328).
- [x] Hytera `max_channels_per_roaming_zone`/`max_scan_list_channels` corrected 32 -> 31: a
  live Roam List's own "Members" ListView always carries CPS's own permanent "Selected"
  sentinel row as entry 1, leaving only 31 of the 32 real slots for actual channels (confirmed
  live - a generated 32-member RoamList failed CPS's own live Add on the last channel); Scan
  List's own Members form has the identical shape, lowered the same way (not yet independently
  crash-confirmed for Scan List).
- [x] OV/Distrikt scan-list zones now get the same `$` `SCAN_LIST_NAME_MARKER` prefix a
  scan-flagged geo-zone's own name already got. Turned out incomplete on its own: a zone
  flagged BOTH `roaming_zone` and `scan_list` still rendered the IDENTICAL `$`-prefixed name
  for its RoamList.csv and ScanList.csv entries (both fell back to `zone.name`). Fixed with a
  new, separate `GeneratedZone.roaming_list_name` (`~` `ROAMING_LIST_NAME_MARKER`, always set
  when `roaming_zone`, independent of `scan_list_name`/`$`) that `_build_roaming()`/
  `cpsprogrammer.build_roam_rows_from_zones()` now prefer over `zone.name` - Roam List and
  Scan List entries for the same zone are now genuinely different names (`~-B06BAYREUTH` vs.
  `$-B06BAYREUTH`), for both Hytera and AnyTone.
- [x] An oversized OV/Distrikt roaming zone's own BrandMeister DMR membership is now
  truncated to `max_channels_per_roaming_zone`/`max_roaming_channels_per_zone` instead of
  hard-refusing generation - same "wie bei DMR-Roamingzonen" truncation an oversized scan-list
  selection already gets, applied unconditionally (no `sort_by_distance`-style opt-in exists
  for a DOK/Distrikt zone) unlike `_build_geo_zones()`'s own single-point case. Also fixed
  `cpgen._check_device_limits()`'s own hard check to prefer `zone.roaming_channels` when set,
  so an already-truncated zone isn't re-evaluated against its untruncated `zone.channels` and
  fail anyway.
- [x] Visualize roaming zones on the map.
- [x] Split large roaming zones like geo-zones, after country splitting - a waypoint-route
  zone splits along its own route, any other zone shape (OV/Distrikt DOK Voronoi zones
  included) along a synthetic geographic axis instead.
- [x] Option to split large waypoint geo-zones by country before further splitting them for size limits.
- [x] Keep automatically discovered BrandMeister static talkgroups even when the global
  catalog has no name; use the numeric ID and report the fallback once with affected repeaters.
- [x] Name a catalog-less static BrandMeister TG after its radioid.net callsign when its
  number is a registered user DMR ID.
- [x] Name a catalog-less static BrandMeister TG after its own repeater's callsign when its
  number turns out to be a known repeater's own BrandMeister device ID, not a real
  talkgroup (a cross-link/patch reference or data artifact) - skips the radioid.net lookup
  for that number entirely, since the repeater's own callsign is already a better name.

## GPS roaming circles (AnyTone) - plan

Planned 2026-12-29 at the owner's request (planning only); build on the owner's go. Case: the
AT-D890UV in Schwetzingen switched to the Karlsruhe zone (A07) instead of Mannheim (A10).

Cause: `codeplug._cell_circle()` encloses the zone's whole area, with neighbour degree 3 radii of
57-152 km. Schwetzingen lies in five circles. `GPSRoaming.CSV` is sorted by radius, A07 (76 km) is
row 7, A10 (83 km) row 13, and the radio seems to take the first match from the top (one user's
observation on an 878, <https://theblackmoor.net/anytone-878-gets-firmware-upgrade/>). By the same
rule the middle of Mannheim gets Dreieich (F29, row 1).

- [ ] Check in the AnyTone CPS what arrives after the import (owner): number of active GPS roaming
  rows on the 890, radius of A07 and A10. An open pull request
  (<https://github.com/mycodeplug/dzcb/pull/99>) says the 890 and the 578 (CPS 1.22) hold 16 points
  and the 878 holds 32, and that the radius has 16 bits (80467 m is imported as 14931 m). cpgen
  assumes 32 and writes 28 rows for the owner's 890, 26 of them above 65535 m. If the radius wraps,
  Schwetzingen is in no circle and Karlsruhe was only left over from before.
- [ ] New circle for DOK zones: center = the OV's own position, radius = 0.6 x the distance to the
  nearest other selected GPS zone, at most 65 km. The zone's channels stay as they are. Open: the
  same for Distrikt and geo-zones, whose center and radius the user partly sets.
- [ ] `max_gps_roaming_zones` per model and a radius limit, once confirmed. More zones than the
  radio holds: refuse with a clear message, never cut silently (proposed: the user picks the zones).
- [ ] Map preview: show the new circles and warn about overlaps.
- [ ] Coordinates: the pull request found whole minutes and hundredths of a minute in the two minute
  columns; `_to_degrees_minutes_seconds()` writes seconds (error below 1 km). Check with a
  point entered by hand in the CPS.
- [ ] Test on the radio: which circle wins on overlap, and does the zone stay outside all circles?

Rough simulation, 6000 random points around German OVs, 25 of the owner's 28 zones (no position
found for C11, S05, S54), first match wins: nearest zone / wrong zone / no zone is 35/29/35 % today
and 36/1/63 % with factor 0.6 (0.75: 41/4/56 %). With 0.6 Schwetzingen, Mannheim and Heidelberg get
A10 and Karlsruhe A07; Bruchsal gets none.

## Radio Horizon precomputation

- [x] Phase 1 of the persistent Rust worker: retain file handoffs and add a versioned JSONL
  stdin/stdout protocol with configuration, chunked requests, durable streamed results,
  structured errors/progress, and clean shutdown (`RADIOHORIZON_WORKER.md`).
- [x] Phase 2: add the Python worker process manager, handshake validation, event routing,
  restart handling, and legacy one-shot fallback.
- [x] Phase 3: route foreground codeplug prewarm through the persistent worker and consume
  streamed results without reopening cache files.
- [x] Phase 4: add foreground/background scheduling, cancellation, deduplication,
  backpressure, and priority preemption between job boundaries.
- [x] Phase 5: continuously plan missing data for all configured codeplugs while idle, with
  persisted plan state, bounded resources, config-change supersession, and Cache Management
  controls/status.
- [x] Phase 6: add persistent GUI enable/disable and pause/resume controls, live codeplug and
  zone progress in Cache Management, cache invalidation/replanning links, and actionable
  background failure dialogs.
- [x] Phase 7: remove the legacy handoff mode after GUI and CLI generation, cancellation,
  worker restart, Python/Rust cache equality, and worker inclusion in Windows, Linux, and
  macOS packages have all been verified.

- [x] Store the shared antenna-height preset mapping in configuration and resolve it
  consistently in the GUI, codeplug coverage, and cache precomputer.
- [x] Add a separate DOK/repeater/country CLI that precomputes every radio-height preset,
  adapts parallelism to CPU and available memory, and reports rate, percentage, and ETA.
- [x] In the Radio Horizon dialog, once a zone's repeaters have been calculated and a
  repeater is then clicked: zoom to the minimal extent containing the repeater and the zone,
  draw every H3 cell nominally inside the zone (not just already-computed ones -
  `radiohorizon_zones.support_cells_for_polygons()`), colored by the same FM quality scale as
  the terrain profile legend, with a thick outline on a reachable cell - computing any still-
  missing cells on demand via a scoped Rust prewarm
  (`radiohorizon_zones.prewarm_repeater_cells_via_rust()`, consistent with DECISIONS.md #230 -
  no live Python fallback). Not yet live-tested against a real zone/DEM cache/Qt event loop -
  only verified offline (the new pure functions, headless worker construction, and the map
  HTML containing the new JS).

### Shipped DOK reachability list (owner: "DOK -> Rufzeichenliste"; built, DECISIONS #561)

Goal: a new user does not wait hours for the first coverage run of OV/Distrikt zones. cpgen
ships, per DOK, the callsigns of the repeaters reachable from that OV cell, and uses it as a
fallback where its own cache has no verdict yet (per-cell caching, DECISIONS #560).

- [x] **Data file** `data/dok-reachable.json`, small and diff-friendly:
  - `meta`: build date, `ALGORITHM_VERSION`, H3 resolution, `MAX_CANDIDATE_DISTANCE_KM`, the
    evaluation profile (repeater/radio station, antenna heights, minimum quality) and the
    repeater-data stamp it was built from.
  - `known`: every callsign that was a candidate at build time (one list for the whole file).
  - `doks`: `{DOK: [callsign, ...]}` - reachable from that OV's cell (host cell, #533).
    A callsign in `known` but not in a DOK's list counts as rejected there.
- [x] **Build tool** `python/dok_reachability.py` (maintenance, like `dok_geocode.py`; run by
  the maintainer before a release, not in CI): for every territorial OV host cell run
  `select_repeaters_for_zone()` with the profile against all repeaters within 350 km (DE plus
  neighbour countries), resumable through the normal caches, wall-clock progress with ETA,
  `--doks` to rebuild a subset, writes the file atomically. Expect many hours per profile.
- [x] **Use at runtime**: `select_repeaters_for_zone_parts()` passes the part's DOK; in
  `select_repeaters_for_zone()` a candidate without an own verdict takes the shipped one when
  the profile and algorithm version match exactly (else the file is ignored). Own computed
  verdicts always win; unknown callsigns are computed live as today. Nothing is copied into
  the user's cache, so a new package replaces the old answers at once.
- [x] **Open decisions** (ask the owner before building):
  - Callsign only (owner's wording) loses two things: a callsign with several repeaters
    (2 m and 70 cm, several sites) gets one answer for all, although path loss depends on
    frequency and site; and a repeater that moved keeps its old answer until the next
    package. Alternative: callsign plus band, or callsign plus a short position hash.
  - Profiles: only the defaults, or also handheld / mobile / fixed station (each one more
    list and a full build run).
- [x] **Build on GitHub Actions instead of locally** (owner: "ja aufnehmen"): public repo, so
  standard runners are free (4 vCPU, 16 GB RAM, ~14 GB disk, 6 h per job, matrix up to 256
  jobs, ~20 at once). Rough estimate from a T01 test (5 cells x 40 candidates in 9 s):
  ~60 CPU hours on a 16-core desktop, several hundred on 4-vCPU runners - so ~50 matrix
  jobs of ~20 DOKs, ~12-15 h wall time. Very uncertain:
  - [x] First a single **timing job** (a handful of DOKs, all candidates) to measure time per
    DOK and DEM download size before sizing the matrix.
  - Workflow: `workflow_dispatch` on `main` only (owner rule, `main-only` guard as in
    release.yml); per job build the Rust worker, download the Copernicus tiles (DE + 350 km)
    from AWS open data, compute its DOK slice, upload the partial list as an artifact (also
    on timeout, so a rerun resumes); a final job merges the parts into
    `data/dok-reachable.json` and opens a PR - never a direct commit. Caches are not kept.
  - **Keyless sources only** (owner question "wie viel verlieren wir"): no API key as a
    GitHub secret, and nothing derived from RepeaterBook is redistributed (its terms).
    Measured in the comparison cache: 833 of 5182 channels (16 %) in DE and its neighbours
    are known only to RepeaterBook/repeatermap.de - DE 18.6 %, BE 50 %, FR 23 %, DK 22 %,
    NL 15 %, CH 9 %, AT/PL < 2 %. Those callsigns are not in `known`, so users with keys
    compute them live as today - fewer answers ahead, none wrong. Part of them is likely
    stale (RepeaterBook keeps QRT entries) - not checked.
  - Runner results must match local ones: same Rust source, `ALGORITHM_VERSION` and DEM in
    `meta`; the runtime ignores a file whose versions differ.
- [ ] **Checks before shipping**: for a sample of DOKs, compare the shipped list with a live
  run (must be identical for unchanged repeaters); file size; startup cost of loading it.
- [x] **Docs when built**: README "How reachability is calculated" (EN/DE), FEATURES,
  ARCHITECTURE, DECISIONS (why callsign lists, why a fallback layer and not a cache seed).
- [x] Decided (owner): callsign plus band; only a new user's default settings; all
  countries within 350 km of a German OV cell; monthly schedule on main; the timing job
  only once the branch goes to main; provenance only in log and zone tooltip.
  Implemented: keyed by the cell's `zone_verdict_digest()` instead of the DOK, so any
  changed parameter or cell outline makes an entry not apply by itself.
- [x] After merge to main: run `.github/workflows/dok-reachability.yml` once by hand as
  the timing job, size the 16-shard matrix from it, review and merge its PR.

### Reachability with the radio's real maximum power - plan, waits for the owner's go

Owner 2027-01-01: what if the propagation calculation uses the radio's maximum power, and what
if the shipped list is calculated for every power that real radios have?

- Path losses do not depend on power, their cache stays valid. Verdicts do: the power is part of
  `zone_verdict_digest()`, so any power but the default 5 W makes the shipped list not apply and
  every OV cell is computed locally. Therefore the list comes first, the real power after it.
- The models have 9 different maximum powers per band: 4, 4.5, 5, 6, 7, 8, 9, 20 and 25 W or
  more. Above about 25 W the assumed repeater (15 W ERP) is the limit, so 35 to 55 W are one step.
- [ ] `dok_reachability.py`: compute each cell once up to the 25 W step and store per repeater the
  smallest step that reaches it, plus the coverage counts per step. Measure the run time (the 5 W
  run took 27 min) and the file size (1.1 MB) with a few cells first.
- [ ] Runtime: look up the step of the repeater's band. A power between two steps takes the lower
  one. Another antenna, cable or height is computed locally as today.
- [ ] Local verdict cache: store the needed step too, so codeplugs that differ only in power share
  it. Old verdicts stay usable for 5 W.
- [ ] Only then: `coverage_assumptions()` takes the watts per band from the model's highest level
  (`RadioStation.power_w` is one value for both bands today). A power the user entered wins; a
  radio without known watts keeps 5 W.

## Faster builds: finished results in RAM

Owner 2026-12-26: "teile des caches im raum zu behalten, um das bauen zu beschleunigen", in
tiers per memory size; "RAM zur beschleunigung ausnutzen, aber nicht rumasen". Built; the
numbers are in DECISIONS #691.

- [x] 1. Limit the loaded path losses (and store them seven times smaller).
- [x] 2. Array geometry instead of one shapely object per repeater, and per hexagon.
- [x] 3. Merged repeaters per country across runs of one process.
- [x] 4. Finished zone-part results shared by neighbouring zones and codeplugs.
- [x] 5. Coverage shares and support-cell digests.
- [ ] Look at the memory of a GUI that has been open for a day. That path losses filled it before
  (7.9 GB seen) follows from the code and their size, but was not measured in that process.

## Configuration GUI

- [x] Lazily create embedded QtWebEngine maps when first shown so hidden codeplug tabs do
  not start multiple Chromium helper processes or delay the main window at startup.
- [x] New Codeplug Wizard (Tools menu, toolbar button, and auto-started on a genuinely
  fresh install): optional API-token step (repeaterbook.com/repeatermap.de, mandatory
  together and skipped once either already has a stored token), then Gerätename/Rufzeichen/
  Hersteller/Modell, then an optional Heimat-DOK - creates (or, if a config is already open,
  adds) the codeplug with these answers and sensible defaults otherwise, then builds and
  shows it. Renamed "Geräte-ID" to "Gerätename" in the Codeplugs editor to match.
- [x] Separate preparation progress from Prewarm 1 and exclude whole-zone cache hits
  from overall ETA timing/count samples while keeping them in completed-zone progress.
- [x] Show per-zone Prewarm 1/2 and reachability bars plus completed coverage-zone progress,
  with percentages and ETA, using JSON events independently of optional detailed logging.
- [x] Pass already-sampled repeater ground heights into Rust prewarm and batch cached-link
  progress, avoiding DEM tile reads for fully cached live-prewarm jobs.
- [x] Refresh retained Python attenuation-cache objects after Rust prewarm so disk
  additions are visible across zones without losing unflushed Python results.
- [x] Vectorize DEM batch tile grouping, pixel lookup, and result placement while
  preserving scalar elevation results.
- [x] Coordinate concurrent loads of the same DEM tile within the shared DEM instance to
  avoid duplicate downloads/decoding and partial-file contention; keep different tiles parallel.
- [x] Coordinate DEM downloads across separate instances/processes sharing a disk cache;
  Python and Rust use the same per-tile cross-process lock and recheck cached results after waiting.
- [x] Restrict radio antenna height to handheld/mobile/balcony/roof and 10–40 m mast
  presets; remove free numeric input and the fixed-station preset.
- [x] Replace zone-local 1 km support points with globally stable H3 resolution-8 cells,
  cache by cell ID, and area-weight clipped boundary cells.
- [x] Canonicalize repeater path positions to H3 centers while sampling their ground height
  at the exact source coordinate; normalize endpoint/cache-key heights to integer millimetres.
- [x] Preserve interior DEM profile precision without rounding; version the changed
  propagation model so earlier attenuation and zone results are not reused.
- [x] Show and separately invalidate Radio Horizon attenuation and membership caches in
  Cache Management.
- [x] Exclude repeaters outside the target device's supported bands/frequency ranges before
  calculating zone-coverage attenuation.
- [x] Remove the automatic obsolete per-support-point cache scan from zone coverage startup.
- [x] Parallelize independent external-repeater reachability checks according to available
  CPU cores while bounding memory use and preserving nearest-first results.
- [x] Log separate cache hit rates for whole-zone relay reachability and per-path
  attenuation values, including cumulative generation progress and unambiguous candidate
  frequencies.
- [x] Move the FM quality scale and endpoint-specific digital threshold into a legend
  inside the Radio Horizon terrain profile.
- [x] Remove the redundant selected-link summary line above the Radio Horizon controls.
- [x] Put radio and repeater parameter buttons on the corresponding sides of the Radio
  Horizon profile; support per-codeplug overrides for both endpoints and reload both on
  startup/codeplug selection.
- [x] Draw the Radio Horizon terrain profile as one brown body from N.N., with the radio
  on the left, repeater on the right, both antennas above local ground, and a transparent
  Fresnel overlay.
- [x] Use the zone's highest grid elevation for the horizon gate when repeater terrain lies
  below the zone's lowest grid elevation; otherwise keep using the lowest elevation.
- [x] Batch consecutive nearest-point geometric-horizon relay rejections into one log line
  until the next relay receives detailed terrain analysis.
- [x] Make every Radio Horizon area independently height-adjustable: information, map,
  controls, terrain profile, calculation log, and zone results.
- [x] Draw unobstructed Radio Horizon rings for 500/1000/1500/2000 m height differences
  around the selected repeater and include their calculated radii in the map legend.
- [x] Make the Radio Horizon map vertically resizable with a splitter and put the lower
  controls/results in a scrollable pane.
- [x] Keep Radio Horizon repeater dots and its legend at a constant screen size independent
  of map zoom.
- [x] Before evaluating every zone support point, reject an external repeater when even its
  nearest point is beyond the geometric horizon and assume 0%/200 dB for all farther points.
- [x] Prevent the Radio Horizon map from being squeezed to zero height by the terrain and
  zone-result controls.
- [x] Transfer the completed Radio Horizon zone repeater result into the "Known repeater"
  selector, retaining the current repeater when it remains part of the zone.
- [x] Make Radio Horizon two-stage: reject a path beyond the endpoint-height/distance
  geometric horizon as 0%/200 dB, then run full terrain modeling only for plausible paths.
- [x] For the zone-wide horizon prefilter, combine the repeater-nearest grid distance with
  the lowest grid-point elevation in the zone.
- [x] Visualize a selected Radio Horizon zone, its maximum-distance candidate area, and all
  candidate repeaters; color them as unprocessed, geometric members, reachable external,
  or unreachable external repeaters and show a legend.
- [x] Add a Radio Horizon map tool using a known merged-list repeater, its actual band and
  output frequency, a map-selected radio endpoint, a visual Copernicus DEM terrain/Fresnel
  profile, reciprocal link budgets, configurable ERP/EIRP/component assumptions, and
  repeater/handheld/mobile/fixed presets.
- [x] Add the resulting repeaters to each generated GEO, DOK-Voronoi, or Distrikt zone:
  include geometric members, evaluate external candidates nearest-first against a global
  H3 support grid, make reciprocal quality and covered area configurable globally/per codeplug,
  use a fixed 350 km candidate distance, report progress, and cache per-path terrain attenuation.
- [x] Fix the external zone-repeater candidate distance at 350 km and remove its global and
  per-codeplug configuration.

- [x] Show the saved-versus-current configuration diff in the unsaved-changes close prompt,
  with API credentials redacted.
- [x] Do not mark an untouched configuration dirty when asynchronous DMR-ID lookups select
  their display defaults; preserve real explicit DMR-ID overrides while lookup is pending.

## Hytera CPS Automation (`hytera_automation.py`)

- [x] Explain invalid Rx/Tx frequency imports as a possible mismatch between cpgen's
  selected VHF/UHF model and the hardware variant of the codeplug opened in CPS.
- [x] Write channel-import Rx/Tx frequencies as numeric XLSX cells so PD755 CPS accepts
  Digital and Analog Channel rows instead of rejecting both at row 2.
- [x] Verify the CPS record position after every Scan/Roam tree navigation so a silently
  missed double-click cannot read the first Alias twice and report a false duplicate.
- [x] Write the codeplug DMR ID to `Conventional > Digital Common > Basic > Radio ID [Digital]`
  and its `<callsign>-<device_id>` name to `Common > Setting > Radio Alias`, then verify both.
- [x] Verify and enable IP Multi-site Connect while clicking every digital channel, and add
  Roam List members only after Roam List/Auto Start Roam/IP Multi-site Connect are committed.
- [x] Preserve the CPS-owned `Selected` row when rebuilding Roam List membership.
- [x] Treat Roam List membership as unordered: add missing and remove stale channels without
  using Up/Down or rejecting an otherwise-correct list for a different member order.
- [x] Exclude analog/FM channels from Roam List membership.
- [x] Restrict Hytera Roam List membership to BrandMeister DMR channels; exclude DMR+ and
  every other network even when they share the same normal zone.
- [x] Clear stale Roam List/Auto Start Roam settings from non-BrandMeister channels, and retry
  transient Roam ListView reads while CPS is still publishing newly-added member rows.
- [x] Keep existing Roam List records when their Alias roster already matches; update only
  membership instead of deleting and recreating every list.
- [x] Do not rewrite an unchanged Roam List Alias during membership reconciliation; avoid
  CPS's delayed `The alias exist!` dialog blocking a later Add/Remove action.
- [x] Retry transient Zone ListView reads while CPS publishes a new row count before the
  corresponding Available/Members row can be read, as already done for Roam Lists.
- [x] Recheck Zone Members before rejecting a channel missing from Available, because CPS
  can move it asynchronously between the two lists after the first Members snapshot.
- [x] Do not rewrite an unchanged Zone Alias while reconciling a retained zone; CPS rejects
  the self-assignment with `The alias exist!`.
- [x] Treat CPS's false post-action `The alias exist!` dialog as harmless only after verifying
  that the requested Zone/Roam member Add/Remove/Move actually succeeded.
- [x] Verify Zone/Roam Add and Remove by target-member presence instead of row-count deltas;
  CPS may move the member asynchronously before the action's `before` snapshot is stable.
- [x] Poll for the requested Zone/Roam member state after Add/Remove/Move; readable ListView
  rows can still contain the old semantic roster for several seconds after Channel import.
- [x] Reopen and retry a retained Zone once after CPS's false duplicate-Alias dialog; some
  successful Adds become visible only after navigating away and reopening the record.
- [x] Name BrandMeister cluster zones and Roam Lists `~BMCL <name>` without the catalog word
  `Region`, and retain an existing complete CPS zone roster by Alias while reconciling members.
- [x] Report every differing Contact row and field that triggers a Contact XLS re-import.
- [x] Digital Channel sync (overwrite-existing/add-extra/delete-extra, skip-if-already-correct),
  including Slot Operation/Pseudo Trunk Designated TX/IP Multi-site Connect.
- [x] Read Digital ComboBox safety fields from their selected item rather than `WM_GETTEXT`,
  and report exact current/target values for any remaining XLS field mismatch.
- [x] Fall back to visible control text for editable Digital ComboBoxes that expose no selected
  index, and resolve Roam members case-insensitively across asynchronous Available/Members moves.
- [x] Repair Digital Color Code, receive/transmit frequencies, and Power Level through the UI
  when the Alias at that position matches, avoiding a full XLS re-import; keep Alias XLS-owned.
- [x] Analog Channel sync (same engine as Digital Channel).
- [x] Contact sync - full reconcile via CPS's own native Export/Import Conventional Contact
  (`sync_contacts_via_import()`), not live grid clicking: every pinned talkgroup rebuilt fresh
  as a "!"-prefixed Group Call, every manually-configured contact (`contacts:` config,
  `Contacts.csv`) matched by Call ID and renamed to a "%"-prefixed lowercase callsign, every
  other real Contact left untouched. Confirmed live idempotent (repeat runs don't duplicate).
  The older single-row `add_contact()` grid-clicking path is kept for one-off manual use only.
- [x] Rx Group List sync (rebuild Members from the Available/Members ListBoxes).
- [x] Zone sync (full replacement from `ZoneList.csv`, including ordered mixed
  Digital/Analog channel membership; confirmed live against PD755 CPS).
- [x] Resolve a Zone editor's navigation bar through its nearest shared page ancestor when
  CPS nests content and navigation under different sibling containers; reject stale/tied bars.
- [x] Scan List Phase 1 (aliases only) - `sync_scan_list_aliases()`, run directly after Roam
  List's own Phase 1 and before Channel import/clicking, same mechanism as Roam List Phase 1
  (generalized into shared `_reconcile_list_aliases()`/friends - see `hytera_automation.py`'s
  own "Roam List / Scan List alias automation" section header). Confirmed live tree path:
  `Conventional > Scan` - content dialog titled plain `"Scan"` (NOT `"Scan List"`, unlike a
  first, unconfirmed guess that crashed a live run - Scan behaves like Zone, tree category and
  content dialog sharing one name, not like Roam where they differ) - alias field `"Scan List
  Alias"`. Deletes any pre-existing Scan List alias not in the current codeplug's own
  selection, including a manually-built one unrelated to cpgen - explicitly requested.
- [x] Scan List Phase 2 (real membership) - `sync_scan_lists()`, run directly after Roam
  List's own Phase 2, same Available/Members mechanism confirmed live for Scan too (same
  2-SysListView32 + Add/Remove shape as Roam List's own form) - generalized into shared
  `_reconcile_list_membership()`. Deletes any pre-existing Scan List not in the current
  codeplug's own selection, including a manually-built one - explicitly requested.
- [x] Per-channel list reference: Digital Channels get their own Roam List (unchanged), Analog
  Channels now get their own Scan List (`HyteraAnalogChannelValues.scan_list`,
  `_load_scan_list_membership()` reading `ScanList.csv`, `set_analog_channel_fields()`/
  `read_analog_channel_fields()`/`analog_channel_matches()` updated, new
  `correct_analog_channel_service_fields()` - a narrower, single-field mirror of
  `correct_digital_channel_service_fields()` - run alongside the Digital pass in
  `clear_and_fill_from_csv()`). Confirmed live: Analog Channel's own standalone "Scan List"
  ComboBox (a real screenshot of an open record, already showing a `$`-prefixed Scan List
  name selected). Not yet independently confirmed live: whether `correct_analog_channel_
  service_fields()`'s write (no confirmed ordering dependency assumed, unlike Digital's Roam
  List/IP Multi-site Connect/Auto Start Roam sequencing) actually commits correctly on a real
  device.
- [x] Re-enable receive-only channels through XLS for both channel types. Also verify and
  correct Digital `Rx Only` during the already-required service pass; do not add an Analog
  pass whose sole purpose would be checking that checkbox.
- [x] Audit click-managed Digital Channel fields against the native Hytera XLS export. `Rx Only`
  is imported by XLS and additionally safeguarded during Digital clicking; Rx Group List, Tx Contact
  Name, Scan List/Roam List, Auto Start Roam, Slot Operation, Pseudo Trunk Designated TX, and
  IP Multi-site Connect have no columns in the verified PD755 export and remain click-only.

## Geo-Zones

- [x] Ship a CEPT per-country allowed-frequency list (cept-frequencies.yaml, from DARC's own
  compiled "Countries with CEPT Licence" list) and use it to exclude a candidate relay from a
  geo-zone's own selection when its RX/input frequency isn't licensed for use, under at
  least one CEPT licence class, in every country the zone covers - with a warning naming the
  zone, the offending country, and the frequency. Make the existing always-on "one zone per
  covered country" split configurable per geo-zone (`final_country_split`, default false) so a
  user can opt to keep a multi-country zone merged instead, relying on that same legality
  filter rather than physical separation.
- [x] Add the same always-on IARU Region 1 FM calling channels a geo-zone already gets
  (regardless of what matched geographically) to DOK-Zones and Distrikt-Zones too.
- [x] Allow zones to be disabled so they are not generated without having to delete them.
- [x] Per-zone content for geo/OV/Distrikt zones (combined, separate, repeaters only,
  calling/OV only), device default (VR-N76: separate).
- [x] Band plan per codeplug from its callsign (country -> ITU region), country band edges,
  calling and APRS frequencies; plans in use copied into the config, edits warned.
- [ ] Find sourced 2 m APRS frequencies for Mexico, South Korea and India (and calling
  frequencies outside Region 1/US) for `data/bandplans.yaml` - without them, AnyTone/VR-N76
  generation for those callsigns stops until the user adds one under `bandplans:`.
  Done 2026-12-25: Mexico 144.390 (IARU R2 plan), South Korea 144.620 (community list only,
  KARL has none). India stays open on purpose: no national frequency (WPC assigned none,
  regional 144.390/144.630). Still open: calling frequencies outside Region 1/US.
- [ ] Allow global geo-zones to be enabled individually per codeplug. A zone created in a codeplug is created globally, then, after confirmation, enabled either everywhere or only in the current codeplug.
- [ ] Refactor the zone model:
  - config zones
    - geo zone
    - ov zone
    - country zone
  - codeplug zone
    - country zone alphabetically
    - geo zone country segment
    - geo-zone segment
    - shrunk geo zone
  - Roaming zone
    - GEO-Zone
    - OV-Zone
- [x] Define the behavior when a waypoint zone leaves a country and later re-enters it.
  Owner 2026-12-25: one segment per pass, in route order (DE-1, AT, DE-2). Done
  (`codeplug._country_passes()`, DECISIONS #622).

## License-Free Zones (PMR/Freenet/LPD/Marine)

- [x] Replace the shared license-free scan-list button with freely selectable combinations of individual scan lists (for example, PMR446 + Freenet without LPD433).
- [x] Optionally combine selected PMR/Freenet/LPD zones (as scan lists were combined previously).
- [x] Do not render license-free zone labels in bold.

## Map

- [x] Open the zone editor directly from the map by clicking a zone. Already there: a right-click on a
  geo-zone opens its editor (f0bddde, `bindZoneEdit()`, `_dispatch_zone_edit()`).
- [x] Enable the map mouse wheel only after an active click, so scrolling the window does not accidentally zoom the map.
- [x] When selecting split geo-zones, channels are shown and hidden correctly, but the zone drawing still shows the whole unsplit zone.
- [x] Separate list boxes for geo-zones and roaming zones in the map overview.
- [x] Show every mode/network channel combination in a distinct colour and update the legend.
- [x] Apply repeater point colours to their labels too.
- [x] In der DOK-Auswahl-Karte unten Zeile ergänzen: Gerätetyp, DMR-Roaming Supported/Unsuported, GPS-Roaming supported/unsupported, Scanlists supported/Unsupported
- [x] DOK/Distrikt map pickers: show the fill of the zones, roaming lists, GPS roaming lists
  and scan lists, red past the device maximum; without a result start the calculation and
  show "calculating" until done. Done: the list counts were there already; "Kanäle je Zone"
  added (channels per OV/Distrikt zone against `max_channels_per_zone`, cut zones marked),
  a quiet preview rebuild after each click (DECISIONS #597).

## Codeplug PDF Documentation

- [x] Always generate the PDF documentation as part of normal codeplug generation
  (`cpgen.main()`) and include it in the zip, instead of only on demand from the GUI. The
  Actions-tab button and editor context-menu action now just open the already-generated file.
- [x] Add a footer legend for the "R"/"S" roaming-list/scan-list membership markers on every
  page.
- [x] Let country/prefix zone tables ("Tabellen aller Zonen und Listen") continue on the same
  page instead of always starting a fresh one; fixed the resulting title/last-row overlap
  with a fixed gap between chained tables.
- [x] Use the full page width for channel tables, with narrower fixed columns so "Kanal"
  gets more room; wrap an overlong channel name onto up to two lines before shrinking its
  font or truncating. Stop giving Roaming zones/lists and scan lists their own separate
  map+table pages; mark their member channels ("R"/"S") right in the zone table they already
  appear in instead.
- [x] Show PDF progress as completed zones, total zones, and percentage.
- [x] Use the same OpenStreetMap background and mode/network legend as the GUI maps.
- [x] Avoid overlapping repeater labels where possible.
- [x] Thicker repeater-label leader lines and more spread-out label candidate positions, for
  less cluttered dense clusters.
- [x] Use channel names in repeater labels and color each label like its marker with contrasting text.
- [x] Use portrait duplex pairs with a full-page labeled map on the left and its channel list on the right.
- [x] Put a label-free all-repeater overview with country, geo, DOK, and district outlines on page one.
- [x] Offer PDF generation in each codeplug tab's context menu and reject unsaved or stale output.
- [x] Generate a PDF documenting the codeplug:
  - Overview map of all included channels without callsign labels.
  - One page per geo-zone, DOK-Zone, District-Zone, scan list, and roaming zone/list, with maps both with and without callsign labels.
  - Choose page orientation for the best result.
  - Tables of all zones, geo-zones, scan lists and and roaming zones/lists  with containing channels, frequencies, color codes/CTCSS, mode, network
  - A table of channels not shown on any map.
- [ ] Where supported, make button assignments, auto-offset, etc. programmable and include them in the documentation, with sensible defaults in the example config.
  Done: standard keys on [RadioFoundry](https://radiofoundry.org) (DECISIONS #706), not tried on a radio yet. Open: AnyTone
  (keys are not in the CPS's CSV files; belongs to the CPS automation plan), Hytera (CPS
  automation), auto-offset. VGC VR-N76: done (DECISIONS #710), writing not tried on a radio yet; open:
  which of its two keys is number 1, and scan on a key (cpgen sets no channel's scan flag there).

## Additional repeater data sources

Goal (owner): good results without the RepeaterBook API. RepeaterBook now requires prior
approval and an app token, and allows personal use only. Sources were researched live on
2026-12-21. Ratings below come from that research and are not yet confirmed by code. Every new
source runs through the existing fusion (`_cluster_by_source()`/`_resolve_group()`) and appears
as its own column in the conflict tab.

- [ ] Check <http://xlxapi.rlx.lu/api/exportysfrepeaters.php> (owner 2026-12-25: "Können wir mit
  dieser Datenquelle was anfangen?"): a YSF repeater export of the XLX API. Open: format and
  fields (frequencies, offset, position?), coverage per country, terms of use, overlap with
  the existing C4FM/WIRES-X data; then decide on a `RepeaterSource`.

Ground work:

- [x] Source registry instead of hard-wired sources. Today each source is listed separately in
  `repeaters.build_country_repeaters()`, `repeaters.compare_country_channels()`,
  `_SOURCE_PRIORITY`, the conflict tab's source columns/labels, `cache_admin.py` and the
  API-token fields of `config.py`/GUI. One `RepeaterSource` description holds: key, label,
  countries covered, `get_country()`, record -> `Repeater` conversion, priority, needs token,
  cache dir, and terms/attribution text. Every consumer then iterates the registry. This must
  come first, otherwise each new source copies the same wiring again (hard rule: no
  duplicate code).
- [x] Per-field priority instead of one source order. National lists (ÖVSV, USKA,
  ukrepeater.net, 12db) are best for CTCSS/input frequency/status; BrandMeister/radioid for
  DMR fields; dashboards (FM-Funknetz, EchoLink) only for network membership and online
  state.
- [x] Enrich-only sources: a source that knows only the output frequency (EchoLink,
  FM-Funknetz) may add networks/talkgroups/online state to a matched repeater, but must
  never create a channel alone. A missing input frequency must not be guessed from the
  band plan into a transmit channel without a visible "derived" marker.
- [x] Status field on `Repeater` (active / inactive / planned / online now). This lets QRT
  entries from ÖVSV/USKA/DL3EL be filtered out, and lets the conflict tab show "one source
  says QRT" as a conflict.
- [x] Attribution/terms per source in the About dialog and in the generated docs (12db
  requires "Relaisdaten bereitgestellt von 12db.de"; ÖVSV data is CC BY 4.0). About dialog,
  "Datenquellen" menu and a `SOURCES.txt` in every generated codeplug.
- [x] Source attribution also in the codeplug PDF documentation (codeplug_pdf.py): already
  there, every page's footer names the sources behind the codeplug's channels.
- [x] Partner copies: przemienniki.net repeats ukrepeater.net/SRAL data for the UK, Sweden
  and Finland, so one original can count twice in frequency and status majorities. Mark
  such sources per country as non-voting copies. Done (`RepeaterSource.copies`, DECISIONS
  #623): UK -> ukrepeater, Finland -> sral; Sweden has no original among cpgen's sources.
- [ ] repeatermap.de mode details (researched 2026-12-21; owner 2026-12-25: postponed). The
  token API `api/v1/repeaters.php` returns only `id`, `call`, `locator`, `mode`, `rx`, `tx`,
  `remarks`, `qth`, `url`, `lat`, `lon` (the cache keeps the raw records, qdmr reads the same
  subset). The web map loads `api/v1/map.php?bounds=N,E,S,W` (optional `modes`, `bands`,
  `qrg`) without a token. It returns `mode_detail_defs` (field list per mode) and, per
  repeater in `locations[].relais[]`, `mode_details`:
  - FM: `ctcss_rx`, `ctcss_tx` (string), `open_1750` (bool), `open_carrier`, `open_dtmf`,
    `open_comment`, `wide_narrow` (`wide`/`narrow`), `echolink_id`.
  - DMR: `cc`, `dmr_id`, `network` (Brandmeister/DMR-MARC/DMRplus).

  Example: DB0WOT 438.6 has `ctcss_rx`/`ctcss_tx` 79.7, `open_1750` true, narrow.
  `api.php` says tokens are granted only for private, non-commercial use, and projects that
  publish the data are not supported. `map.php` is the map's internal endpoint, not the
  documented API. Options:
  1. Ask DK3ML to add `mode_details` to `repeaters.php` (clean).
  2. Query `map.php` with the token, tiled by country bounds.
  3. Build the parser now, source-agnostic, and contact DK3ML first.

  Parser plan: `ctcss_*` via `parse_ctcss`, `open_1750` to `tone_burst`, `narrow` to
  `wide_band=False`, and CC/network into the comparison.
- [ ] Open Repeater: verify the record format against a live response once a key exists
  (field names, whether `frequency` is the output, tone direction).

Sources, in suggested order:

- [x] **ÖVSV (Austria).** Clean, CC BY 4.0, no key. PostgREST JSON
  `https://repeater.oevsv.at/api/trx` + `/api/site`, joined on `site_name`; filter
  `type_of_station=repeater_voice`. Has output (`frequency_tx`)/input (`frequency_rx`),
  `ctcss_rx`/`ctcss_tx`, `cc`, mode flags, BrandMeister/IPSC2/EchoLink, status, coordinates
  via site. Good first source to build the registry against.
- [x] **USKA (Switzerland).** JSON `https://uska.ch/wp-json/uska/v1/repeaters`, no key, about 305
  entries. Output/input, tones, DMR CC/ID, D-Star/C4FM flags, status qrv/qrx/planned/qrt,
  locator only (no lat/lon). Terms not stated - ask USKA.
- [x] **ukrepeater.net (UK).** CSV `https://ukrepeater.net/csvcreate1.php`. Output/input,
  modes, CTCSS/CC, locator, lat/lon. Terms not checked yet.
- [ ] **DL3EL list = "DARC-Relaisliste" (relaislisten.darc.de).** Over 8,000 entries from over
  60 countries; strongest RepeaterBook replacement for DL and its neighbours. Output, input
  (absolute), CTCSS or "CCn", locator/coordinates, network (`BM#…`, Wires-X, FM-Funknetz).
  - Only query-based: a nearest-N CSV (HTML-wrapped, Latin-1) or the map's bbox JSON
    (`relais2.dl3el.de/cgi-bin/relais-mapdata.pl`, has an unused token parameter).
    Both are undocumented and need tiling.
  - No terms stated: ask DL3EL for permission and a bulk export before building on it.
  - Germany is covered now through DF6AX's copy (`dl3el` source); the other countries are not.
- [x] **DF6AX (Germany).** JSON `https://www.df6ax.de/data/relais.json`, about 1,100 relays,
  rebuilt about every 5 min. Aggregates BrandMeister, radioid, FM-Funknetz, DL3EL, EchoLink,
  ircDDB. Adds what cpgen lacks: FM-Funknetz talkgroups/CTCSS, DMR+ talkgroups, EchoLink/
  D-Star link state, online status. Undocumented, no terms - ask DF6AX. Since it partly
  repeats sources cpgen already has, the conflict tab must not count it as an independent
  vote for those fields.
- [ ] **12db.de (Germany)** (owner 2026-12-25: postponed, like DL3EL, until the operators
  are asked). Documented JSON API without key, best record quality (output,
  input, shift, CTCSS with direction, DCS, CC, 1750 Hz, per-record source list). Terms forbid
  mirroring the whole database (only per-query use, max 120 req/min, cache 1 h) - ask the
  operator before a full pull. Usable now as a per-zone lookup (`/nearby?lat=&lon=`) for geo
  zones.
- [x] **FM-Funknetz.** No API; the dashboard `fmdash.dg7aa.de/create_htmlnc3.php` is HTML
  with `data-*` attributes (connected nodes only, free-text CTCSS, no input frequency, mostly
  hotspots). Enrich-only, or take it through DF6AX instead.
- [x] **EchoLink.** JSON `https://www.echolink.org/location_json?mode=details` (-R/-L nodes
  online now, output frequency + tone, lat/lon, no offset). Enrich-only ("EchoLink" network +
  node). `links.jsp` is disallowed by robots.txt - do not use it.
- [ ] **Netherlands RDI licence register (ODS, dated URL)** - partly usable (in/out frequency,
  WGS84 position, no tones/modes). Later.

Researched and not worth adding:

- DO2DC list: stale since 2022, HTML/PDF only.
- DARC beacon and transponder lists.
- AFU-Base: copies DL3EL/ukrepeater/RepeaterBook.
- hearham.com: stale copies.
- Wires-X Active.xml: mostly hotspots.
- ircDDB, XLX, YSF, M17 reflector lists: no RF channel data.
- ATV and TETRA lists: offline.

## Bands and Radios

- [ ] Support radios with 10 m (FM repeaters 29.6 MHz) and 23 cm (owner: "perspektivisch:
  Unterstützung von Radios mit 10m und 23cm") - band plans, band filters, source parsing,
  a device model that has these bands.
- [ ] More radios (owner, planned): further analog radios, D-Star and C4FM radios, classic
  radios, Chinese radios - each needs a verified export format and verified capacity limits.
- [ ] Alinco DJ-G7 support
- [ ] Icom IC-E92D support
- [ ] GD-88 support
- [ ] Yaesu Ft-818 support
- [ ] Yaesu ft-3 support
- [ ] GD-73E support
- [ ] Kenwood TM-D700 support
- [ ] BAOFENG GT-5R
- [ ] Retevis A3 (10m/2m/70cm)
- [ ] Quansheng Radios: TK11 (10m/6m/2m/70cm)
- [ ] Icom IC705
- [ ] AnyTone programming by remote-controlling the original AnyTone CPS (owner), like
  `hytera_automation.py`: import cpgen's CSV/LST set and write the radio from cpgen
  (Windows). Alternative to a direct USB module (protocol reverse-engineered by qdmr, layout
  per model and firmware version).

## Direct radio programming (USB/serial) - plan

Owner-requested plan (2026-12-23), nothing built yet. Same pattern as the VR-N76 Bluetooth
transfer: one module per device; back the radio up first, change only cpgen's own fields,
keep unknown bytes, read everything back. Official protocol docs exist only for the Icom
IC-705 (CI-V) and the Kenwood TM-D700 (PC commands). Everything else is reverse-engineered,
mostly in CHIRP or qdmr. Both are GPLv3 like cpgen, so their code may be ported with
attribution. CPEditor (MM7DBT, GD-88/RT73/DB25-D) is closed source and not reusable.

Size: S small, M medium, L large, XL very large.

| Radio | Link | Source | Write style | Size | Route |
| --- | --- | --- | --- | --- | --- |
| AnyTone 868/878/578 | USB serial, no driver | qdmr, dmrconfig, dmr-tools memory maps | full image, layout per model and firmware | link S, layouts L | port qdmr layouts; check firmware, refuse unknown |
| AnyTone D890UV | as above | dmr-tools maps only, not in qdmr | image | L | own work |
| [OpenGD77](https://www.opengd77.com) (GD-77, 1801, RD-5R) | USB serial, [OpenGD77](https://www.opengd77.com) driver | qdmr `opengd77_*` | EEPROM + flash image | M | port from qdmr |
| [OpenGD77](https://www.opengd77.com) on STM32 (UV380, 1701, 2017, 9600?) | USB serial | qdmr `openuv380_*` | image | M | as above |
| Hytera PD7xx/9xx | USB | nothing open; Hytera forbids RE | - | XL | no; keep CPS automation |
| Baofeng GT-5R | K-plug cable | CHIRP `uv5r.py` | 6 KB image | S | port CHIRP |
| Quansheng TK11 | USB-C (CH340?) | CHIRP `tk11.py` | 140 KB image | S-M | port CHIRP |
| Retevis A3 | unknown | nothing found | ? | blocked | capture protocol first |
| Radioddity GD-73A/E | raw USB (libusb), no COM port | qdmr `gd73_*` | blocks | M | pyusb; Windows needs Zadig driver |
| Radioddity GD-88 | USB serial (PL2303) | CPEditor (closed); RT73-utils (Python, GPLv3) related | paged image, firmware-dependent | L | adapt RT73-utils; needs test radio |
| Yaesu FT-818 | ACC jack, CAT cable | CHIRP `ft818.py` | 6.5 KB image | S | port CHIRP |
| Yaesu FT3D | DATA jack (SCU-19) or microSD | CHIRP `ft2d.py` | 130 KB image | M | port CHIRP; or ADMS file for SD |
| Icom IC-705 | USB virtual COM | official CI-V `1A 00` (memory incl. D-STAR); CSV via microSD | per channel | S-M | small CI-V module |
| Kenwood TM-D700 | RS-232 + USB adapter | official MW/MR/MNA; CHIRP `kenwood_d7.py` | per channel | S | small module |
| Icom IC-E92D | OPC-1799 | CHIRP `ic9x*.py` | per channel | M | port CHIRP |
| Alinco DJ-G7 | ERW-7 + adapter | CHIRP `alinco.py` (fw 4_10+) | 108 KB image | M | port CHIRP |

Unchecked: cable chips (CT-62, ERW-7, SCU-19), IC-705 CSV columns, TK11 USB interface.

- [ ] Shared base, built once: `radio_serial.py` (pyserial, port by USB id, baud,
  timeouts; pyserial into `pyproject.toml`) and `radio_programming.py` (the
  `vgc_bluetooth` flow generalized: identify model/firmware, full read + backup, change own
  areas only, write, read back, compare, wall-clock progress, restore). Two kinds: image
  radios (write changed blocks only) and channel radios (per channel, like the VR-N76).
  Memory layouts as own bit tables like `benshi_protocol` (CHIRP is not on PyPI). GUI: the
  VR-N76 widget becomes a generic "program radio" block.
- [ ] Order: 1. AnyTone 878/868/578; 2. [OpenGD77](https://www.opengd77.com) (GD-77 family, then STM32); 3. TM-D700,
  IC-705, GT-5R, FT-818; 4. FT3D, TK11, IC-E92D, DJ-G7, GD-73; 5. waiting: GD-88, Retevis A3,
  D890UV; 6. Hytera stays on CPS automation.
- [x] Owner decisions (2026-12-25): (1) AnyTone programming postponed (neither direct USB
  nor CPS remote control for now; CPS remote control planned since 2026-12-27, next
  section); (2) no `dmrconf` route; (3) write tests allowed on the
  GD-77 family (MK22) only - analog radios postponed; (4) new radios postponed (no
  verified formats/limits yet).
- [ ] [RadioFoundry](https://radiofoundry.org) codeplug over Bluetooth / BLE (owner, 2026-12-26). Waiting on
  [RadioFoundry](https://radiofoundry.org): its host link (CPS) over the module's serial link, classic or Low Energy,
  is `CONFIG_BT_HOSTLINK`, off by default (anyone paired gets the debug link), the menu's
  "Computer link" starts off at every power-on, and only the AT-D578UV builds Bluetooth
  (`docs/spec/bluetooth.md` 6, `feature-matrix.md`). Measured on BLE: about 0.76 KB/s
  toward the radio (acknowledged writes of 96 bytes or less, 40 ms apart), so only the
  changed sectors would be sent. Reuse the VR-N76's Bluetooth/BLE transport, no second
  one. Revisit when a default build has it on a radio the owner has.

## AnyTone codeplug installation through the AnyTone CPS - plan

Owner-requested plan (2026-12-27), nothing built yet. It replaces the postponement of "CPS
remote control" in the decisions of 2026-12-25; a direct memory write stays postponed.
cpgen drives the vendor's own CPS, as with Hytera, so no memory layout is guessed: cpgen
itself only sends the identification to the radio.

What was found (read only: qdmr sources, the installed CPS files and this PC's registry;
no CPS started, no radio touched):

- Identification (qdmr `anytone_interface.cc`/`.hh`): 115200 baud, `PROGRAM` -> `QX` 0x06;
  0x02 -> 16 bytes (`I`, model, bands, version, 0x06); `END` leaves program mode. Model names:
  `D868UVE`, `D878UV`, `D878UV2`, `D578UV`, `D578UV2`, `D168UV`. The D890UV is not in qdmr.
- **The version in that answer may not be the firmware version**: qdmr calls it "either
  hardware or 'radio' version". The CPS has a "Local Information" page and a "Device
  Information" window with a version; what they show is unchecked.
- USB ids: 28E9:018A (GD32) and 2E3C:5740 in qdmr. On the owner's PC the D890UV CPS last used
  a port with 0483:5740, ST's generic id, which many other devices have too. So the USB id
  only suggests a port, the identification or unplugging and replugging confirms it.
- The CPS is a VB6 program (`MSVBVM60`), without dialog resources: controls have the
  `ThunderRT6...` classes. Captions come from `language/*.ini` by number, so texts are looked
  up there in the CPS's own language instead of being hard-coded.
- Installations are in the Windows uninstall list, one entry per version, several side by
  side (`D878UVII_4.00`, `D890UV_1.05`, `D578UV_1.21`). The EXE carries the exact version.
- The CPS keeps its port in `mysetup.ini` (`comPort=87`), below `Program Files` in the user's
  `VirtualStore`. The menu "Set > COM" does the same.
- Menus: "Program > Read From Radio / Write To Radio", "Tool > Import" with "Import From File
  List" (`.LST`), "File > Save As" (`.rdt`). The CPS warns that CSV files of one CPS version do
  not fit another. cpgen does not record which CPS versions its CSV layout was taken from.

Flow in the "Actions" tab, one button "Install codeplug" with a confirmation first:

1. Port: the same port list and "find port" dialog as the open-firmware radios. Move
   `list_ports()`/`PortFinder` out of `radiofoundry_cps.py` into a shared `radio_serial.py`.
2. Identify the radio and close the port again before the CPS opens it. A radio that is not the
   codeplug's model stops the run; an unknown answer is shown and stops it too.
3. Find the CPS: uninstall list, then a folder the user picks (remembered). Only programs for
   the identified model; choose by the firmware-to-CPS table (below), else the user picks from
   the list, newest first. cpgen never downloads or installs a CPS.
4. Start the CPS, or refuse if one is already open (it may hold unsaved work). Set the port
   through "Set > COM" and read it back.
5. Read the radio, wait for "completed", save this state at once as
   `anytone-cps/<codeplug>-<date>-<time>-before.rdt`. No backup file, no further step.
6. Import `Anytone.LST`. Any conflict or error window stops the run before the write.
7. Save as `anytone-cps/<codeplug>-<date>.rdt` **before** writing, so the file exists even if the write
   fails. An existing file of the same day is never overwritten (time appended).
8. Last question (model, port, CPS version, files), then write and wait for "completed".
9. Optional: read again, "Export All" and compare with cpgen's CSV files.

Safety: stop is possible up to step 8, never during a write. An unknown window is logged with
its text and stops the run, never clicked away. Reading and writing have a timeout without
progress, not a fixed total. Business radio stays untouched by MCP: this action gets no MCP
tool.

Structure: `anytone_automation.py` (CPS windows), shared Win32 helpers taken out of
`hytera_automation.py` instead of copied, `anytone_cps.py` (find CPS, versions, identification;
testable without Windows), `AnytoneCpsWidget` in the GUI. Windows only; elsewhere the present
instructions stay.

- [ ] Phase 0, live look with the owner at the AT-D578UV III Pro (ask first, no write): record windows and control
  classes; does the version in the identification equal the firmware version; which USB id has
  each radio; does the import replace the lists or add to them (old zones and channels left
  over?); does the empty digital contact list delete the radio's contact database; does the
  CPS ask for administrator rights (cpgen could then not operate it). The answers can change
  the flow above.
- [ ] Phase 1: `radio_serial.py`, identification, finding the CPS, port and model check.
- [ ] Phase 2: start, port, read, backup, import, save - ends before the write.
- [ ] Phase 3: write, comparison, one model at a time (AT-D578UV III Pro first), each released
  only after a live test.
- [ ] Firmware-to-CPS table: only from AnyTone's release notes, with source; no entry, no
  automatic choice.
- [x] Owner decisions (2026-12-27): (1) the AT-D578UV III Pro first, its identification is
  documented in qdmr; the D890UV later; (2) the `.rdt` files go to a folder `anytone-cps` in
  the output directory, outside the regenerated codeplug folders; (3) cpgen always asks
  before the write, with no setting to turn that off.

## RadioFoundry firmware update from cpgen - plan

Owner-requested plan (2026-12-26), nothing built yet. Decisions and reasons: DECISIONS #674.
Sources read: the [RadioFoundry](https://radiofoundry.org) repository at 7c8b0d6 (`docs/user/02-installing.md`,
`docs/dev/web-flasher.md`, `docs/dev/release.md`, `docs/spec/debuglink.md`,
`tools/rfoundry/README.md`, `rfoundry/cli.py`, `stub/USER-GUIDE.md`, `FORKING.md`,
`boards/*/board.toml`).

Scope: updates only, from [RadioFoundry](https://radiofoundry.org) to [RadioFoundry](https://radiofoundry.org). A first install (stock file, codec,
bootloader key, backup, codeplug conversion) stays with the web installer. Every flash runs
with `--no-reporting`.

How each radio updates (`[flash] family` in `board.toml`, `rfoundry flash` dispatch):

| Radio | Route | Tool | Update from cpgen |
| --- | --- | --- | --- |
| DM-1701, MD-380 (UHF/VHF), MD-UV380/RT3S, MD-9600 | `usb-dfu` | `rfoundry flash` | yes: the radio enters its bootloader itself, no keys; Windows needs WinUSB (Zadig) once |
| DM-32UV, DM-1801 Pro | `serial-loader` | `rfoundry flash --port` (stub route) | yes, marked untested: "neither route of rfoundry has flashed a radio yet" |
| AT-D578UV, AT-D578UV (AT32) | `anytone-update` | `rfoundry flash --board` | yes, with the key steps (power cable off, MENU+EXIT held, power on) |
| GD-88, DB25-D PRO | `serial-iap` | `rfoundry` refuses; web installer or `stub/stubtool.py` | no, until rfoundry supports it |
| DM-36 | `serial-loader` | rfoundry's serial route knows only DM-32UV and DM-1801 Pro | no |
| RT10 | `boot-rom` | none found | no |
| GD-77 family, AT-D878UV, AT-D890UV, AT-D168UV, MD-2017 | branches only | - | when merged and a build includes them |

- [ ] Build repository `criede/cpgen-radiofoundry-builds`, not cpgen's own releases. Its
  workflow (weekly and manual, `main` only) takes the newest [RadioFoundry](https://radiofoundry.org) `main` commit
  whose CI is green, builds every radio of the table above that cpgen can update with
  `make BOARD=<board>` (presets `full` and the release variants; no `custom`), writes the
  manifests with `tools/release.py` (it refuses an image that holds the codec), builds
  `rfoundry-tool.zip` from the same commit (`site/rfoundrysite/toolzip.py`: rfoundry,
  `serial_loader.py`, `hrc7000_codec.py`, `stubtool.py`), and publishes a release
  `rf-<date>-<commit>` with the images, manifests, the tool zip, `SHA256SUMS` and the
  license texts (`LICENSE`, `AUTHORS`, `CONTRIBUTORS`, `LICENSES/`, `platform/<p>/THIRD_PARTY`,
  BSD-3-Clause-Attribution of the SCT3258 boot block). Labelled everywhere "unofficial
  build of [RadioFoundry](https://radiofoundry.org) `main`, not a [RadioFoundry](https://radiofoundry.org) release".
- [ ] Read before building: the toolchains of `gd32f30x`/`at32f43x` (`platform.toml`);
  whether an update takes the start language from the image or the settings; the release
  variant names; how to query [RadioFoundry](https://radiofoundry.org)'s CI status.
- [ ] cpgen firmware dialog: read board, `preset=`, build options and commit over the debug
  link; compare with the newest build ("n changes"); download the matching image and tool
  zip on demand into the cache and check SHA-256; refuse with a pointer to the web
  installer on `preset=custom` or a missing variant; `rfoundry flash IMAGE --dry-run
  --no-reporting` and show the plan; after confirmation `--yes --no-reporting` in a
  `_LowPriorityThread`, output to the log, wall-clock progress; read the version back. Close
  cpgen's own port first. Key steps for AT-D578UV, Zadig steps on Windows, "run the same
  command again" after an interrupted write (the bootloader is never erased).
- [ ] Packages: pyusb, libusb-package, pyserial, certifi in `pyproject.toml`/`uv.lock`; a
  hidden entry `cpgen-rfoundry` runs the checked tool zip in its own process (the CLI uses
  `input()` and `print`). No firmware image in any package. Linux .deb/.rpm install
  [RadioFoundry](https://radiofoundry.org)'s udev rule for 0483:DF11; `dialout` and Zadig are shown as steps.
- [ ] Docs: FEATURES, README/README.de device table, ARCHITECTURE, THIRD_PARTY_NOTICES,
  CHANGELOG. Optional courtesy: a short issue at [RadioFoundry](https://radiofoundry.org) about the unofficial builds
  (text drafted by Claude, sent by the owner).
- [ ] Tests: offline `rfoundry flash ... --simulate rfoundry-codec`; then the RT3S (USB-DFU),
  only with the owner's go each time.
- [ ] Once [RadioFoundry](https://radiofoundry.org) publishes official releases: switch to them (`rfoundry flash
  --release`) and retire the build repository.

## Owner requests 2026-12-25 (radio features)

- [x] [RadioFoundry](https://radiofoundry.org) DMR roaming per zone: a cpgen roaming zone switches roaming on for that
  zone on the radio after a USB transfer (the zone flag lives in the radio's settings, not in
  the codeplug: debug link RADIO op 3 select zone, op 26 zone on/off, then back to the
  user's zone; [RadioFoundry](https://radiofoundry.org) `docs/spec/dmr-roaming.md` 5.1, `debuglink.md` 3.8). Zone bits
  follow the zone index, so every zone must be set, on or off. Done (DECISIONS #591);
  tested on the owner's GD-88 (2026-12-25: two zones switched on, restored after).
- [x] SAT mode as a device capability: the codeplug's "Satelliten" section picks FM
  satellites (SatNOGS DB frequencies, AMSAT daily TLEs, AMSAT status reports per day),
  capped by the model's `satellite_capacity` and filtered by its bands and modes; a button
  there, in the codeplug viewer's Actions and in the codeplug tab's context menu installs
  them without the codeplug (DECISIONS #606-#608). [RadioFoundry](https://radiofoundry.org): debug link 0x26, 10
  records with frequency profiles. [OpenGD77](https://www.opengd77.com) (STM32 radios): the custom data area's
  satellite block, 25 records, plus the radio clock. Tested on the owner's RT3S
  (2026-12-25: written, read back identical, original restored) and on the owner's GD-88
  (2026-12-25, with the owner's consent, kept: ISS, SO-50, AO-91 - [RadioFoundry](https://radiofoundry.org) cannot
  empty its satellite store again). The selection has its own codeplug tab "Satelliten".
- [x] License notices in every package (DECISIONS #610): LICENSE, LICENSES/LGPL-3.0.txt for
  Qt, generated THIRD_PARTY_LICENSES.txt (Python packages, Python, Rust crates),
  THIRD_PARTY_NOTICES.md (data, assets, formats); About dialog "Lizenzen Dritter…" and
  "Über Qt…", Copernicus DEM credit line.
- [x] SRAL ("nur nichtkommerzielle Nutzung", non-commercial use only) in the shipped
  `data/dok-reachable.json`: checked 2026-12-25, no conflict. The build lists every keyless
  source in its meta, but SRAL serves Finland only, Finland is not among the build's
  countries, and the file holds no OH callsign.
- [ ] Marine duplex channels (01-05, 07, 18-28, 60-66, 78-86): the catalog receives on the
  ship frequency only, so a listener hears ships, not the coast station 4.6 MHz above.
  Receive on the coast frequency - needs a migration of saved rows (the id holds rx).
- [ ] AnyTone satellites: AT-D890UV and AT-D168UV hold 25 records (one per transmitter);
  their CPS imports a CSV under Tool > GPS Satellite Data Update. cpgen could write that CSV
  with the codeplug once its columns are known (codeplug-studio `satellite-keps.md`).
- [x] Satellites tab: let the user pick a fixed position (lat, lon, altitude) for radios
  without GPS, which need one for the passes (owner request): fields and a map picker,
  required before an install without GPS, shown as what to enter on the radio.
- [ ] Write the fixed position with the install where the radio has a documented way. [RadioFoundry](https://radiofoundry.org): debug link APRS op 5 sets the fixed
  latitude/longitude and the position source, but no documented field sets the altitude.
  [OpenGD77](https://www.opengd77.com): Radio info > Location on the radio; no CPS command for it is known yet.
- [x] APRS settings set from the codeplug: beacon "send via" ([RadioFoundry](https://radiofoundry.org) AFSK/DMR/Both;
  AnyTone per channel Analog/Digital/Off, "Both" = decided per channel as now). [RadioFoundry](https://radiofoundry.org)
  keeps send via, interval etc. in its settings (`aprs_misc`), not in the codeplug record.
  Done for [RadioFoundry](https://radiofoundry.org) over the debug link's APRS SET (field 9 via, 10 DMR destination):
  codeplug setting "APRS senden über", set by the transfer (DECISIONS #595). Tested on the
  owner's GD-88 (2026-12-25): via both, destination 262999. Interval, SmartBeaconing etc. could follow the same way if wanted.
- [x] [RadioFoundry](https://radiofoundry.org) backups keep the radio settings outside the image (roaming per zone,
  APRS region/frequency/send-via/DMR destination) in a `.settings.json`; a restore sets them
  again (DECISIONS #595). Owner: "Einstellungen ausserhalb des Codeplugs wie roaming auch
  sichern und zurücksichern".
- [x] Check the APRS frequency on the radio during a transfer; if it differs from the
  codeplug, show what to do ([RadioFoundry](https://radiofoundry.org): Tools > APRS > Frequency; its first-look rule).
  Done for [RadioFoundry](https://radiofoundry.org) (DECISIONS #592), offers to set it; GD-88 read 144.800 MHz right
  (2026-12-25), the "set now" path is tested only offline.
  [OpenGD77](https://www.opengd77.com) has no debug link to read it.
- [x] [RadioFoundry](https://radiofoundry.org) C4FM: build C4FM channels for repeaters that have C4FM. Done, opt-in via
  the mode filter (DECISIONS #593); on the GD-88 (2026-12-25) the channel tag and the YSF
  callsign landed in the settings area; not yet listened on air. DOK zones are not cut to the
  radio's 80 channels yet (with C4FM three of the owner's went to 84-86): see the zone
  overflow item below.
- [x] Show which channels a zone cut dropped: the zone list's tooltip under "Zonen im
  Codeplug" names them, for the zone and for its scan list (owner: "Transparent machen,
  welche Kanäle weggefallen sind, z.B. bei Mouse-Over").
- [x] Firmware update from the codeplug viewer and the menu (DECISIONS #612): "⬆ Firmware
  aktualisieren…" in the cable block of the Actions tab and in the codeplug tab's context
  menu. cpgen reads the radio's version and compares it: [RadioFoundry](https://radiofoundry.org) against GitHub
  `main`, [OpenGD77](https://www.opengd77.com) against opengd77.com's newest release folder. Then it hands over:
  [RadioFoundry](https://radiofoundry.org)'s web flasher in update mode, or for [OpenGD77](https://www.opengd77.com) the firmware zip and the donor
  file downloaded from their original sources, plus the CPS firmware loader steps. cpgen
  flashes nothing itself (owner's choice).
- [ ] Possible later: flash directly. [RadioFoundry](https://radiofoundry.org) has a debug-link FOTA (0x2B, where built);
  [OpenGD77](https://www.opengd77.com) ships an official `opengd77_stm32_firmware_loader.py` in its release sources.
- [ ] Band limits on the radio during a transfer from the band plan and national limits, so
  every programmed channel (from several countries) is usable - [RadioFoundry](https://radiofoundry.org) first, others
  where possible.
  Concept (research 2026-12-25, nothing built):
  - Today: `model.bands` labels plus optional `frequency_ranges_mhz` (Hytera UHF only);
    `repeater_supported_by_model()` drops what the radio cannot do, a TX outside the band
    plan's amateur band becomes `listen_only` (RX only). No separate RX/TX ranges.
  - The radios cannot hold national limits: [RadioFoundry](https://radiofoundry.org) stores any channel and refuses TX
    only outside the board's TX bands (no user TX-limit setting, only a RAM test limit);
    [OpenGD77](https://www.opengd77.com) has Off / USA / CPS limits, not settable by the CSV cpgen writes. So the safe
    place is the codeplug itself.
  - Proposal: `tx_ranges_mhz` / `rx_ranges_mhz` per model, filled only from real sources
    ([RadioFoundry](https://radiofoundry.org) `boards/*/board.c`, e.g. GD-88 TX 136-174/400-480, DM-1801 Pro TX
    400-470; AnyTone D878UVII Plus leaflet 136-174/400-480; Hytera PD755/785/985 EU
    pages per variant), empty where none exists. RX outside: drop the channel; TX outside
    the device or the band plan of the channel's own country: RX only. On a [RadioFoundry](https://radiofoundry.org)
    transfer read `board.bands_tx` (debug link view 28) and warn on channels outside it.
  - Unverified (retailers disagree, not to be used as limits): D890UV, D578UV III Pro,
    D168UV, VR-N76.
  - Done 2026-12-25 (DECISIONS #616): `RadioFoundryModel.tx_ranges_mhz` from the board
    sources (`band_t` rows with tx=true, commit 1ba084bd) and
    `codeplug.transmit_supported_by_model()`: TX outside -> RX only with a warning, also for
    license-free channels allowed to transmit. Open: AnyTone/Hytera ranges (need a
    datasheet each), RX ranges (drop the channel), the band plan of the channel's own
    country instead of the callsign's, and reading `board.bands_tx` on a transfer.
- [x] Zone overflow: drop the worst-reachable repeaters instead of the farthest, for every
  zone type (geo, DOK, Distrikt). Done (owner chose "Beides": coverage share default,
  distance as zone setting; DECISIONS #596). Since DECISIONS #604/#605 the share uses the
  selection's fine cells and path losses, and the shipped DOK list carries per-cell counts
  (filled by the next build on main). Before that the share was not free: the
  precomputation never evaluates inside repeaters and stops at the first reaching cell, so
  `coverage_shares()` computes the full grid for a full zone once and caches it. A zone is an area with varying quality: proposals needed
  (best / worst / mean quality over the zone's hexagons, the count of hexagons reaching the
  repeater, or a user choice); cache it with the precomputation.
  Proposal (2026-12-25, owner to choose): rank each repeater of a zone by its **coverage
  share** - the part of the zone's hexagons that reach it at the zone's minimum quality
  (`coverage_min_quality_percent`) - and cut the lowest share first; ties by **mean quality**
  over the hexagons that reach it, then by distance. Why: "best" keeps a repeater that is
  excellent in one corner only, "worst" is 0 for almost every repeater of a large zone, and
  the mean alone ranks a repeater heard weakly everywhere above one heard well in half the
  zone. The share comes from the per-hexagon lists the precomputation already caches, so it
  costs no new propagation run; store it per zone with the zone cache. Options: (a) share +
  mean as the default, (b) a zone setting "cut by: coverage share / mean quality / distance",
  (c) distance stays for geo zones without coverage. Also lets DOK and Distrikt zones be cut
  at all (today they refuse past 80/250 channels).
- [x] MCP: full control over a codeplug's generated zones and all their properties, so the
  assistant can plan and apply proposals. Done: list_zones, get_zone, zone_options and the
  operations set_zone_option, set_zone_flag, set_geo_zone, remove_geo_zone, add_dok_zone,
  add_distrikt_zone (DECISIONS #594).
- [ ] Airband channels (AM, listen only): research which radios receive the airband in AM
  (known: VR-N76, some AnyTone models, Icom IC-E92D). Data source: OpenAIP. Own section for
  the radios that can: for the VR-N76 own zones like geo zones with the frequencies around a
  place; special frequencies (air-to-air, retrieve/"Rückholer", ...) to tick, either into an
  existing zone or a separate one. Check whether AnyTone holds airband channels in one zone
  only (owner's assumption: no several zones) and propose the AnyTone layout.
  Research (2026-12-25, nothing built):
  - Radios: D890UV AM 108-145 (retailers) with its own `AMAir.CSV` (No., Frequency[MHz],
    Name) and `AMZone.CSV` in the real export (`anytone_templates/d890uv`, LST slots 27/30);
    real maximum unknown (template ends at No. 257 = VFO, do not use as a limit). D578UV:
    separate air band bank of 100 entries with enable/scan bitmaps (dmr-tools 1.21 map), no
    AM zones seen. D878UV/UVII: no airband (manual). D168UV: no (retailer). [RadioFoundry](https://radiofoundry.org):
    no AM mode in the codeplug, an FM channel in 108-137 MHz is received in AM where the
    board can (`AM_RX` on DM-32UV, DM-1801 Pro, D578UV, DM-36; GD-88 unfinished; not on
    RT3S/MD-380/DM-1701/MD-9600; untested on a radio). [OpenGD77](https://www.opengd77.com): no AM (AT1846S). VR-N76:
    AM 108-136 receive; per-channel AM over Bluetooth to check in `vgc_bluetooth.py`.
  - D578 versions (second pass): only the D578UV Plus / III Plus with the D578UVII firmware
    V2.xx have the airband bank (100 channels, no zones; V2.02 raised the AM upper limit to
    145 MHz). D578UV Pro / III Pro and the plain D578UV: none (BridgeCom comparison table).
    D890UV: up to 16 AM zones of 31 members (dmr-tools); channel count 100 or 256, unclear.
    So a capability per model, never per manufacturer; the D578 CSV export format is unknown.
  - The owner's assumption is wrong for the D890UV: the real `AMZone.CSV` has 7 AM zones,
    members may repeat across zones. D578UV: one flat list.
  - Data: openAIP exports (`s3.openaip.net/openaip-system-exports/de_apt.json`, no key,
    CC BY-NC 4.0 - may be bundled in a free tool, not sold): 1369 German airfields, 883 with
    frequencies, positions. OurAirports `airport-frequencies.csv` public domain but partly
    stale. Prefer openAIP, credit it.
  - Germany special frequencies (NfL 1-1524-18 / 1-1525-18, check the current AIP): air-to-air
    122.540, 122.555, 130.430; glider retrieve 123.405; training 123.465; parachuting 126.730;
    balloon 122.255; airship 134.005; emergency 121.500; SAR 123.100. 8.33 kHz channel names
    are not the frequency (122.540 = 122.5417 MHz); which one the CPS wants is unknown.
  - Proposal: model capability `airband_channels` (getattr); a codeplug section "Flugfunk"
    with airfield zones like geo zones (airfields within a radius, their openAIP frequencies)
    plus the special frequencies to tick; D890UV writes AMAir/AMZone, [RadioFoundry](https://radiofoundry.org) writes
    RX-only FM channels in 108-137, VR-N76 AM memory channels if Bluetooth allows.
- [ ] FM broadcast stations: own section for radios with an FM broadcast receiver,
  configured like a geo max zone around a chosen place. Needs a data source for stations,
  frequencies and transmitter sites (to research).
  Research (2026-12-25, nothing built):
  - Radios: AnyTone D578/D878 FM bank of 100 frequencies (dmr-tools maps; `FM.CSV`
    No., Frequency[MHz], Scan; D890UV adds Name, 87.6-108). [RadioFoundry](https://radiofoundry.org) has no presets
    (tune by hand), so nothing to write. [OpenGD77](https://www.opengd77.com), Hytera: none. VR-N76: has FM radio,
    presets over Bluetooth unknown.
  - Data: no open, complete German source. FMLIST/FMSCAN best but no licence or API (only
    with written permission); Bundesnetzagentur XML only for a closed user group; ukwtv.de
    and radiomap.eu private, no licence. Open: UK Ofcom TxParams VHF (OGL), Switzerland
    BAKOM (opendata.swiss).
  - Proposal: a user list like `manual_channels` plus import of the open national CSVs;
    ask FMLIST for permission for DE/EU. With site + ERP: rough field strength
    106.9 + 10 log10(ERP kW) - 20 log10(d km) dBµV/m, keep above ~54 dBµV/m within the radio
    horizon, one frequency per programme, cut to the device limit (AnyTone 100). Owner to
    decide the data source.
- [ ] Check the next release build for the license files (DECISIONS #610): LICENSE,
  LICENSES/ and THIRD_PARTY_LICENSES.txt at the top of the zip folder and under `_internal`,
  the GPL page in the Windows setup, both files beside the app in the dmg. Also check that
  the Linux and macOS jobs list Rust crates (the build fails without them).
- [ ] Firmware update dialog on the real radios (DECISIONS #612): "Firmware-Stand lesen" on
  the GD-88 ([RadioFoundry](https://radiofoundry.org), expected: changes behind `main`) and the RT3S ([OpenGD77](https://www.opengd77.com), build of
  2024-07-14, expected: newer firmware available). Read only; ask the owner first.
- [x] Dependabot: 3 open alerts (2 high, 1 moderate) for `cryptography` 48.0.1, fixed in 49/50.
  Only the Intel Mac pin `cryptography<49` uses it (DECISIONS #565: no newer x86_64 macOS
  wheels); every other platform has 51.0.1. cpgen uses only AESGCM (`secret_store.py`); the
  alerts are about X.509 path building and PKCS#7 decryption, which cpgen never calls.
  Dismissed as "not used" (owner 2026-12-25, alerts 5-7); Intel Mac stays.
- [x] Shipped DOK reachability list with per-cell counts: cloud build on `main` 2026-12-25
  (run 51835531834, all shards green), merged as PR #4. 953 cells as before, now with
  counts; 7486 known callsigns (was 7915, fewer after the network fix).

## License-free channels: legal notes and optional TX - plan

Owner request 2026-12-25, plan only, nothing built. The codeplug editor's license-free zones
(PMR446, Freenet, LPD433; `license_free.py`, today always RX only) get the rules
they fall under, and transmitting becomes possible on the user's explicit choice.

- [x] Per plan an info line (button or tooltip) with the key points and a link to the
  general assignment. Research 2026-12-25, read from the Bundesnetzagentur PDFs:
  - Freenet: Vfg. 45/2025 (corrected by Mitt. 193/2025), valid 2025-10-01 to 2035-09-30;
    it replaced Vfg. 60/2019. 149.0250, .0375, .0500, .0875, .1000 and .1125 MHz at
    12.5 kHz, analog or digital (`FREENET_CHANNELS` matches), plus twelve 6.25 kHz
    channels, digital only. Handheld radios only, with their own power supply and used in
    one hand; no fixed stations. The radio's built-in or plug-in antenna only, no external
    antenna on a cable. Peer to peer only: no repeater, gateway or internet link. No
    continuous transmission (180 s, ETSI EN 303 405). 1 W ERP, 0.5 W within 10 km of the
    Belgian and Polish borders.
  - PMR446: now in the SRD general assignment Vfg. 91/2025 (band 83, valid until
    2035-12-31); it replaced Vfg. 46/2020. 446.0-446.2 MHz, 500 mW ERP. Handheld only,
    built-in antenna only, no base station or repeater, peer to peer.
  - LPD433: Vfg. 91/2025, 433.05-434.79 MHz, "nicht näher spezifizierte Anwendungen", 10 mW
    ERP with duty-cycle limits. Check the exact row (bands 44a/44b) before showing it.
  - Each general assignment: only with radios that conform to the FuAG (§ 99 (6) TKG).
    An amateur radio, with its detachable antenna and more power, does not.
  - Marine VHF moves to the business radio block (owner 2026-12-25, see there): it is
    no license-free service. The notes below go with it. No general assignment. Transmitting needs a ship station licence (Ship
    Station Licence with call sign/MMSI, Bundesnetzagentur) and an operator certificate
    (SRC/LRC, inland waters UBI). Owning a radio or a receiver needs no licence.
  - Listening to marine VHF (research 2026-12-25, no official statement found; not legal
    advice): no special rule, only § 5 TDDDG, like every radio service. Allowed: traffic
    meant for all stations or an indefinite group - distress, urgency and safety calls on
    channel 16/70, navigational and weather warnings, traffic-centre (VTS, Revierzentrale)
    broadcasts, calls to "all ships". Not allowed: a call meant for one station
    (ship-to-ship or ship-to-shore working traffic, harbour or pilot traffic addressed to one
    ship). The listener cannot tell in advance, so § 5 (2) matters most: never pass on what
    was heard, nor that it was received. ITU Radio Regulations Art. 17 (secrecy) says the
    same. The info line says so, with "Keine Rechtsberatung".
- [x] Per plan a checkbox "Senden erlauben (in DL verboten)" (owner's label), off by
  default. Switching it on shows a warning popup: in Germany only with a radio approved
  for that service, which an amateur radio is not; link to the legal frame; "Keine
  Rechtsberatung". Off: RX only as now (`listen_only`). On: the channels may transmit (proposal: with
  the power set to the radio's lowest level). Done (DECISIONS #615): `<band>_tx`,
  `GeneratedChannel.non_amateur` (lowest power on AnyTone/Hytera/qdmr/[RadioFoundry](https://radiofoundry.org), no APRS,
  no roaming); [OpenGD77](https://www.opengd77.com)'s CSV keeps "Master" power (its CSV power values are not verified).
- [x] Where the legal frame is shown: one FEATURES section "Rechtslage" (German and English
  in the GUI via `i18n`), linked from the license-free plans, the business radio tabs and
  the PDF. Every notice ends with "Keine Rechtsberatung".

## Business radio (Betriebsfunk, Germany) - plan

Owner request 2026-12-25. Built (DECISIONS #624, #625): catalog, config, zone, scan
exclusion, GUI tabs with TX warning, config_tools operations, marine migration, FEATURES
legal frame, README use cases, DCS and DMR timeslot/contact per row (DECISIONS #628). Never
over MCP (owner, unchangeable, DECISIONS #627). Open: the PDF section; DCS for AnyTone and
CPSProgrammer/Hytera (needs a real CPS export with a DCS channel); TS1 in CPSProgrammer
(needs a real sample); whether Hytera CPS automation creates a business radio group contact;
an RX group list per row; a real DoC for the VR-N76 before marking it declared.

- [ ] Goal: non-amateur business radio channels as an opt-in zone. Settings work like zones:
  a global list that a codeplug can override.
- [ ] Legal frame, shown in the GUI, the PDF and the README. Research 2026-12-25 from search
  summaries; check the exact wording before shipping. Not legal advice.
  - These are not amateur radio frequencies. Transmitting needs an individual frequency
    assignment (Frequenzzuteilung) from the Bundesnetzagentur and a device that conforms for
    that use (RED/CE). An amateur radio unlocked for transmitting does not. Business radio
    bands: 146-156, 156-174 and 440-470 MHz (Bundesnetzagentur "Betriebs- und
    Bündelfunk"). The channel grid is in the VVnömL (April 2025); the 20 kHz grid ends on
    2028-12-31, 12.5 kHz from 2029.
  - Listening: § 5 (1) TDDDG (formerly § 89 TKG / § 5 TTDSG) allows listening only to
    messages meant for the radio's operator, for radio amateurs, for the general public or an
    indefinite group of people. The sender's intention counts (BVerfG 1 BvR 411/00).
    Rally example: allowed only where the organizer publishes the frequencies for spectators.
    A rally's internal safety and organisation traffic is not meant for them.
  - § 5 (2) TDDDG: never pass on the content of other messages, not even the fact that they
    were received, also after an unintended reception.
  - BOS frequencies (police, fire brigade, rescue) are never in the list and cannot be
    added as known frequencies.
  - Every user must make sure themselves that they may use a frequency and that their radio
    is approved for it. cpgen says so when the feature is enabled and on the tab.
- [x] Switch: global "Betriebsfunk aktivieren", default off, shown and changeable in expert
  mode only. Enabling shows the notice above and needs a confirmation. Off: the tabs are hidden
  and generation ignores the lists, which stay saved.
- [ ] Config: global `business_radio: {enabled: false, frequencies: [...]}`, per codeplug an
  override like `zones` (OverridableSection, tab suffix "(wie global)"). Written only
  through `config_tools` and `config_store`. Never through MCP (owner 2026-12-25,
  unchangeable, DECISIONS #627): every MCP proposal touching it is refused.
- [x] Tabs "Betriebsfunk (global)" and "Betriebsfunk" in the codeplug, visible only while
  enabled. A table of every known frequency, with one row per mode: the device's modes
  (`model.modes`) in the codeplug tab, all modes in the global tab. Columns: active,
  transmit allowed, name, frequency, mode, plus the mode details per row (owner: set at the
  frequency): FM CTCSS/DCS (RX and TX) and bandwidth (12.5/20 kHz); DMR colour code, slot,
  contact and RX group list. Own rows can be added. The tab shows a link to the legal frame
  and "Keine Rechtsberatung".
- [ ] Known frequencies (owner: from the Bundesnetzagentur's publications, checked against
  what operators publish): `data/betriebsfunk-de.yaml`, each entry with its VVnömL section,
  bandwidth, max ERP and "only with an assignment". Research 2026-12-25 in the VVnömL
  (Stand April 2025, read from the PDF): these are frequencies the Bundesnetzagentur assigns
  to many users for shared use, the common ones in practice.
  - 1.4 analog "Kleinsprechfunkanwendungen", simplex: 146-174 MHz (1 W, 20 kHz grid e.g.
    150.990-151.150 and 170.310-170.830; 12.5 kHz grid e.g. 150.98125-151.05625 and
    170.30625-170.83125) and 450-470 MHz (2 W, e.g. 466.03125-466.46875); crane guidance
    459.39-459.43 / 459.43125 MHz. 20 kHz frequencies run out on 2028-12-31.
  - 1.24 digital "Kleinsprechfunkanwendungen" (also "Veranstaltungen mit professionellem
    Charakter"): e.g. 153.3125-153.7125 and 162.16875-162.5 MHz simplex (1 W), 450/460 MHz
    pairs with 10 MHz duplex spacing (2 W). 1.24.1 b: Vfg. 42/2022, a general assignment for
    retail chains, not within 20 km of BE, FR, CH, AT, CZ and PL.
  - 6.3 "Grundstückssprechfunk" (on one property): 456.49-456.65 / 466.49-466.65 MHz,
    50 mW, 500 mW inside buildings.
  - 1.8 road services, municipal and breakdown services of nationwide automobile clubs (the
    ADAC's breakdown service is such a user): 34.75-34.95 MHz (low VHF, beyond today's
    radios) and a 146-174 MHz table. 1.14 farm machinery rings: own table.
  - 1.17 waterway and shipping administrations, river and port authorities, pilots:
    159.450-159.810 / 164.050-164.410 MHz, 20 kHz, duplex spacing 4.6 MHz (semi-duplex),
    6 W ERP fixed and vehicle, 2.5 W handheld; no new nets, extendable until 2028-12-31.
    These are not marine VHF channels (156.025-157.425 / 160.625-162.025 MHz), so the
    marine plan in `license_free.py` does not cover them: they go into this list.
  - Marine VHF (owner 2026-12-25): the marine plan leaves the license-free zones and becomes
    a group of this list (`license_free.py`'s marine plan as its source, no copy), off by
    default like every entry, with the marine legal notes from the license-free plan
    (ship station licence, SRC/LRC/UBI, listening under § 5 TDDDG). Existing configs that
    had the marine license-free zone on get it as active business radio entries, RX only
    (migration through `config_tools`).
  - 1.22 demonstration use (manufacturers, dealers): 68-87.5 MHz (4 m) and more.
  - Left out (owner 2026-12-25): 1.5 digital simulcast systems, 1.9 airports, 1.10 DLRG,
    1.11 cash transport and justice.
  - 4 m and low VHF (owner: plan for it, radios may come): 34.75-34.95 and 68-87.5 MHz
    entries stay in the list. A band label "4m" in the model bands; a radio without it drops
    them like every other out-of-range frequency (see "Band limits on the radio").
  - Events and motorsport (rallies) get short-term assignments (VVnömL 6.2, VVKuNz). They
    are per event and site, at most 30 days, 6.25/12.5 kHz, and the Bundesnetzagentur may
    pick the frequencies itself. So there is no fixed rally list.
  - Operator check: no rally or ADAC publication with spectator frequencies was found. The
    Hombachtal Rallye spectator info is gone (404), the FIA/ADAC WRC spectator PDF and
    RadioReference's WRC page could not be read, and the 2019 ADAC Rallye Deutschland
    tender only names the deadline for the frequency application. A rally's spectator
    frequencies are therefore entered per event from the organizer's own publication.
  - Never in the list: BOS and every section meant for authorities' security work.
  - Open: extract the tables completely and check the 1.8/1.14/1.22 sections; read the
    Green List PDF (frequencies usable without a separate assignment).
- [x] Never in a scan list (owner, unchangeable decision 2026-12-25, DECISIONS #617): no
  business radio channel goes into any scan list - not the zone's own, not a combined
  one, not an automatic `$` list, no option to change it.
- [x] Warning when "Senden erlauben" is ticked for a business radio channel on a radio
  without business radio conformity (owner, 2026-12-25). Device property, done:
  `codeplug.business_radio_conformity(model)` - `not_declared` for every AnyTone (EU
  manuals: amateur use only, EU TX 144-146/430-440 MHz; D890UV DoC lists no land-mobile
  standard) and every [OpenGD77](https://www.opengd77.com)/[RadioFoundry](https://radiofoundry.org) radio (a manufacturer DoC never covers
  third-party firmware), `declared` for Hytera PD755/785/985 (owner decision, DECISIONS
  #619), `unknown` for the VR-N76 (no DoC found). Open: the popup itself in the Betriebsfunk tab ("not declared" - strong
  warning; "unknown" - weaker, with "Konformitätserklärung prüfen"), "Keine
  Rechtsberatung", the check again before generating; a real DoC for the VR-N76 (ask VGC)
  before marking it `declared`. Basis:
  VVnömL 1.1.9 (assumed standards EN 300 113/086/219/296/341/390/471, EN 301 166).
- [x] The GUI names the source of the known frequencies with its edition and the date it was
  read (owner): "VVnömL, Stand April 2025, abgerufen 25.12.2026", stored with
  `data/betriebsfunk-de.yaml` (`source`, `edition`, `retrieved`) and shown on both tabs.
- [ ] Generation: the active entries become one zone "Betriebsfunk" with one channel per
  (frequency, mode) under the given names. Reuse, no copy:
  - `license_free.py` / `codeplug._build_license_free_zones()` for fixed channel plans;
  - `manual_channels` for rows the user adds;
  - `GeneratedChannel.listen_only` for "transmit allowed" off (RX only).
  - Name marker `/` (owner decision 2026-12-25): the one character of
    `codeplug.DEFAULT_NAME_CHARS` still unused (`+ * # _ . $ ~ ! -` are taken). Check each
    model's name charset takes it.
  - Power (owner): a TX channel never exceeds the entry's max ERP. With the codeplug's
    configured antenna gain and cable loss (the Radio Horizon station, `radiohorizon.Station`
    `antenna_gain_dbi`/`cable_loss_db`, GUI "Antennengewinn"): needed TX power = max ERP -
    antenna gain + cable loss (ERP from EIRP: minus 2.15 dB). Pick the highest power level of
    the model at or below it; none low enough: RX only with a warning. Needs each model's
    power levels in watts (vendor spec only, never guessed).
  - Device limits as for every zone: `_check_device_limits()` refuses, never cuts silently.
  - A radio that cannot receive a frequency: drop it with a warning. Needs the model's
    RX/TX ranges, see "Band limits on the radio" above.
  - Today a TX outside the amateur bands becomes `listen_only`. Business radio may transmit
    only where the user ticks "transmit allowed" (owner); ticking shows a warning popup
    (assignment and approved radio needed, link to the legal frame, "Keine Rechtsberatung").
    That tick is the one exception to the out-of-band rule.
- [ ] Generation, built: zone `/BETRIEBSFUNK` from the active rows, catalog data by id, marine
  never TX, lowest power plus a warning with the allowed maximum, rows outside the assumed
  RX coverage dropped with a warning. Open: per-model power levels in watts (vendor spec),
  DMR slot/contact/RX group per channel, the [RadioFoundry](https://radiofoundry.org) image's scan skip, VVnömL 1.14.
- [x] PDF: the zone with the legal notice, marked RX only or TX per channel (own page).
- [x] README/README.de use cases, once built:
  - rally spectators listening to frequencies the organizer published for them (RX only);
  - a company's or club's own business radio net with its own assignment and approved
    radios (TX);
  - event helpers on the organizer's radios.
  Each with the legal notice; FEATURES gets the detail.

## MCP server and LLM assistant (hybrid) - plan

Owner-requested plan (2026-12-23), nothing built yet. Goal: change the config by text
("add DOK C12", "second codeplug for a D878") from an MCP client (Claude Desktop/Code) or
later a chat panel in the GUI. Changes show live when the GUI runs; the server still works
when it doesn't. No code duplication: every route calls the same core.

```text
MCP client --stdio--> cpgen-mcp --+-- GUI running --> named pipe --> GUI applies to form, diff dialog, live
                                  +-- GUI closed   --> config_store: file, lock, hash check, atomic write
                         both routes call config_tools (shared core)
```

Decisions (owner accepted the recommendations):

- stdio to the client, no login: the trust boundary is the OS user. No HTTP server in the
  GUI (port, token, DNS rebinding, GIL load, GUI-only) - the GUI is reached through a
  user-only `QLocalServer` named pipe instead.
- With the GUI running only the GUI writes; otherwise `config_store` writes the file.
- Every write needs confirmation with a diff: GUI dialog when the GUI runs, MCP
  elicitation otherwise (fallback: `propose` then `apply_change(id)`).
- An MCP change in a running GUI stays in memory; saving follows today's rules.
- `generate` allowed, switchable off (`mcp.allow_generate`).
- Secrets never reach the model (masked); no cache refresh/invalidate tool (RepeaterBook
  agreement #187). Source data in results marked as data (prompt injection, #518).
- Autosave not needed any more; optional comfort setting later.
- Chat panel after phase 4; default cloud model Claude Haiku 5.5, Sonnet 5.5 for hard tasks.

Control and transparency (owner: hams prefer control and transparency over automation) -
applies to every phase below; transparency comes before automation:

- Nothing happens by itself. Recommendations, "Platz nutzen", the wizard and the AI only
  propose. Applying needs a click, and every change can be deselected singly.
- Diffs in ham terms first ("Zone +A07 Nachbarn: +23 repeaters (DB0XYZ 439.125 DMR, ...),
  channels 171 -> 412"), with the YAML diff as an extra for experts.
- A global "KI aus" switch; phases 1c-1e work fully without AI.

- [ ] Transparency T1, channel provenance (phase 1, before any optimisation):
  - "Warum ist dieses Relais drin?": the rule (e.g. DOK A07 ring 2), sources (RepeaterBook,
    BrandMeister, ...), Radio Horizon quality from home, distance.
  - "Warum fehlt dieses Relais?" (`explain_missing_repeater`): outside the radius,
    filtered by band or mode, below the minimum quality, not CEPT-legal, device limit.
  - Right-click in the viewer and on the map; no AI needed.
- [ ] Transparency T2, diff between generations (phase 1c):
  - Keep the last generated channel list per codeplug.
  - After each run show "+3 repeaters, -1 (DB0ABC: removed from RepeaterBook), 2 changed
    (frequency, CC)". This also shows changes from live data, not only the user's own.
- [ ] Transparency T3, config change log (phase 1c): who (user, Empfehlung, wizard, AI),
  when, what, and why (the reason comes from the proposal). Browsable and searchable, with
  undo to an older state.
- [ ] Transparency T4, pin instead of hand over (phase 1c):
  - Pin repeaters "immer drin"/"nie drin", per codeplug or global. Optimiser, wizard and AI
    must respect them.
  - Protect zones: hand-made or marked zones are never touched by any proposal.
  - Check whether a per-repeater include/exclude exists today; none found in
    `cpgen-config.yaml.example`.
  - Everything the tools build is a normal, visible config entry the user can edit by
    hand. Profiles store their parameters visibly; no hidden logic.
- [ ] Transparency T5, open optimisation (phase 1d):
  - Ranking criteria and weights (reachability, distance, activity, mode) are visible and
    editable.
  - Alternatives side by side ("A: radius 30 km (+80, 92%)" vs "B: DOK ring 2 (+60, 85%)"),
    each with a map, instead of one "best" proposal.
  - Radio Horizon shows the link budget per repeater (power, antenna, loss, margin).
  - Same config means the same codeplug: determinism is promised in the docs and tested.
- [ ] Transparency T6, AI made transparent (phases 2-5):
  - The chat shows every tool call with its data, expandable.
  - The AI can only propose through the same tools as the buttons.
  - Answers name their source (tool result or `get_guide`).
  - There is a local option, and before any cloud use it shows which data leaves the
    machine.
- [ ] Transparency T7, docs: a FEATURES chapter on how proposals arise (algorithms in
  words), what the reserve is, and why nothing is ever truncated.

Build order (owner-approved), with transparency before automation:

1. Phase 0: facts.
2. Phase 1: core + T1 provenance.
3. Phase 1b: diagnosis and knowledge layer.
4. Phase 1c: "Empfehlungen" without AI + undo + T2 generation diff + T3 change log + T4 pins.
5. Phase 1d: use space optimally + T5.
6. Phase 1e: use-case wizard.
7. Phase 2: MCP file mode.
8. Phase 3: GUI bridge.
9. Phase 4: delivery.
10. Phase 5: chat panel + T6.
11. Phase 6: model test.
12. T7 docs alongside each phase.

Implementation status (branch `feature/assistant`, first running version, 2026-12-23):

- [x] `config_store.py` single writer (lock, hash check, `.bak`, atomic) - GUI `save_yaml()`
  uses it; `config.save_raw_config()` is switched over in the working tree but not committed
  (a local privacy hook blocks staging that file - commit it by hand).
- [x] `codeplug_analysis.py`: limit usages as data (`_check_device_limits()` reads them;
  messages unchanged), diagnosis by zone kind, `explain_repeater`, generation diff.
- [x] `cpgen.assemble_codeplug()`/`GenerationContext`: one assembly path for runs and
  simulations.
- [x] T2 generation diff: `generation-diff.json` + log line per run, viewer tab "Änderungen".
- [x] T3 change log: `<config>.changes.jsonl` (saves, recommendations, MCP), Bearbeiten >
  Änderungsprotokoll. Not yet searchable; undo to an older state only via `.bak`.
- [x] T4 pin "never" (`exclude_repeaters`, zone filter box). Missing: pin "always",
  protected zones.
- [x] Phase 1c: "Empfehlungen" tab (refused codeplug) and "Platz nutzen" tab (generated
  codeplug), apply via `MainWindow.apply_config_change()`, undo/redo (Strg+Z/Y).
- [x] `config_tools.py` (zone operations, masked diff, `summarize_intent`),
  `codeplug_advisor.py` (`simulate`, `suggest_fixes` with greedy combinations,
  `suggest_expansions` with 90 % reserve, `explain`).
- [x] Phase 2 basics: `cpgen_mcp.py` (mcp 2.x `MCPServer`, stdio, 13 tools, 2 prompts,
  `get_guide`/`read_document`, `docs/assistant.md`), propose/apply with hash check.
  Missing: elicitation, progress notifications.
- [x] Phase 4 part: `cpgen-mcp` executable, Linux symlink, `mcp>=2` in `pyproject.toml`.
  Missing: `.mcpb` bundle in the release workflow.
- [ ] Still open after the first running version:
  - [ ] Commit `config.save_raw_config()` via `config_store` by hand (see first item).
  - [ ] T1 in the GUI: right-click "Warum drin / warum fehlt?" in the viewer table and on the
    map. `codeplug_analysis.explain_repeater()` exists; its reasons are English (MCP only) and
    need `i18n.message` texts before the GUI shows them.
  - [ ] T3: search/filter in the change log window; undo to an older state from the log
    (today only the in-session undo stack and the single `.bak`).
  - [ ] T4: pin "always" (a repeater kept even when a fix shrinks its zone) and protected
    zones (never touched by `suggest_fixes`/`suggest_expansions`).
  - [ ] T5: visible weights and side-by-side alternatives in the recommendation tabs.
  - [ ] Phase 1d: zone layout goals (small vs. large zones), use-case profiles, splitting an
    area into overlapping GPS-roaming zones.
  - [ ] Phase 1e: use-case wizard that builds or extends a codeplug.
  - [ ] More `config_tools` operations: add/remove/copy codeplug, device, callsign,
    talkgroups, APRS, routes of places, scan lists, license-free channels. Today
    recommendations and MCP only change zones, countries, radius, DOK degree, flags, pins.
  - [ ] MCP reach (owner 2026-12-25, plan): everything below through `propose_change` ->
    `config_tools` -> `config_store`, the same operations for GUI recommendations and MCP.
    Checked against `cpgen_mcp.py`/`config_tools.py` on 2026-12-25:
    - Geo, DOK and Distrikt zones new, geo zones removed or switched on/off: reachable
      (`set_geo_zone`, `remove_geo_zone`, `add_dok_zone`, `add_distrikt_zone`,
      `remove_dok_zone`, `remove_distrikt_zone`, `set_geo_zone_enabled` since 2026-12-25).
    - Roaming, GPS roaming, scan lists: `set_zone_flag` covers the per-zone flags; missing:
      roaming clusters and the GPS-roaming radius as named operations (today only raw
      `set_zone_option`).
    - Marine, PMR, Freenet, LPD (incl. `<band>_tx`), country zones, band/mode/network
      filters: `set_zone_option` takes every `generate_zones()` argument. `<band>_tx` on is
      refused over MCP (2026-12-25; MCP elicitation could ask instead, later); open: a check
      that expert-only keys say so.
    - Radio Horizon (stations, heights, antenna gain, cable loss, quality), APRS (via,
      path, comment, talkgroups per network/repeater), DMR ID, talkgroups, contacts,
      repeater sources (on/off, API keys never readable, only "set"/"not set"): new
      operations, each with a schema from the config's own keys and value checks. Done
      2026-12-25: DMR ID and APRS SSID/symbol/send-via (`set_codeplug_field`); open: Radio
      Horizon, APRS path/comment/talkgroups, talkgroups, contacts, sources.
    - New codeplugs: done 2026-12-25 - `add_codeplug` (as the wizard's add mode),
      `copy_codeplug` (without business radio), `remove_codeplug`.
    - Each new operation: listed in `docs/assistant.md`, simulated before apply, in the
      change log, and undoable in the GUI.
  - [ ] Advisor candidates beyond zones: per-zone channel caps (e.g. a "Max. Kanäle in einer
    Zone" at 100 %), band/mode filters, scan-list and contact/TG reduction.
  - [ ] Output-dir lock: one generation per codeplug at a time (GUI, CLI, MCP).
  - [ ] MCP: elicitation (ask the user through the client) and progress notifications for
    long simulations/generations.
  - [ ] Phase 3: GUI bridge (`QLocalServer`), so MCP changes go through the open GUI.
  - [ ] Phase 4: `.mcpb` bundle in the release workflow; verify the packaged `cpgen-mcp`
    (`--help`, Linux `smoke_test.sh`) in CI.
  - [ ] Phase 5: chat panel with provider dialog (Ollama, local API, OpenAI/Anthropic) + T6.
  - [ ] Phase 6: model test (local models on CPU/8 GB GPU against fixed scenarios).
  - [ ] T7: FEATURES chapter on how proposals arise (algorithms in words, reserve, no
    truncation) - partly in "Recommendations and free space".
  - [x] Screenshot of Tools > KI-Integration (owner): `make_screenshots.py` grabs it
    (`gui-ai-integration`, Claude Desktop selected, home/repo paths shown as `~`/`cpgen`),
    embedded under "The easy way: Tools > AI integration" in README.md / README.de.md.
  - [ ] Try everything with real configs, above all the refused multi-limit case from the
    owner's screenshot; then merge `feature/assistant` into `main`.
- Known limits of the first version (by design for now, revisit later):
  - A simulation skips the live BrandMeister calls (cluster roaming, static talkgroups,
    heard contacts): contact/TG and roaming counts in a simulation can differ from a real
    run.
  - Without cached Radio Horizon coverage a simulation runs without it and is marked
    approximate; nothing is computed or downloaded for a simulation.
  - Only Radio Horizon is forced cache-only in a simulation; repeater sources use their
    normal cache/fetch rules, so an uncached country can make a simulation slow (network).
  - `suggest_fixes` combines at most 3 steps greedily from the closest non-fitting
    candidate - not an optimum, may miss a gentler combination.
  - `suggest_expansions` only proposes changes that keep a 90 % reserve on every limit.
  - "Übernehmen" only loads the proposal into the editor; the user still saves. In expert
    mode zone changes go to the codeplug's own `zones:`, otherwise to the global block (can
    affect other codeplugs - the diff shows it).
  - An MCP write is not seen by an open GUI (no bridge yet); the hash check refuses a
    stale proposal, but the GUI saves without a hash check, so a GUI save afterwards
    silently overwrites the MCP change. Auto-save already checks the hash (DECISIONS #559)
    and leaves such a file alone; to do: the explicit "Speichern" passes `expected_sha256`
    too and asks on `ConfigChangedError`.
  - The MCP server runs stdio only, single user, no auth beyond the OS account; `generate`
    can be disabled (`--no-generate`, `CPGEN_MCP_ALLOW_GENERATE=0`).
  - The undo/redo stack lives only in the session and is cleared when another file loads.
  - The lazily built zone editor adds default keys (`geo_zones: []` ...) to a codeplug
    override on first open - existing behaviour, shows up in diffs.
  - The generation diff compares only with the previous run's snapshot in the same output
    directory; the first run has no diff.

- [ ] Phase 0, facts: current `mcp` SDK (2.3.0 seen), elicitation and progress support;
  Claude Desktop menus ("Plugins", local MCP servers) and the `.mcpb` format;
  `QLocalServer` `UserAccessOption` really user-only on Windows/Linux/macOS.
- [ ] Phase 1, core:
  - `config_store.py`: `save_yaml()` moves out of `config_gui.py`.
    - Reading returns data and hash.
    - Writing takes a lock (`cache_lock`), checks the hash, writes with `write_atomic()`,
      and raises `ConfigChangedError` on mismatch.
    - GUI, CLI and MCP all write through it.
  - `config_tools.py`: pure operations on the config dict (no Qt, no MCP), strictly
    validated against `config.py`, each returning a diff.
    - Read: `list_codeplugs`, `get_codeplug`, `list_models`, `find_dok`/`find_district`,
      `preview_stats` (via `cpgen.build_codeplug_channels()`), `explain_missing_repeater`.
    - Write: `add_codeplug(copy_from)`, `remove_codeplug`, `set_device`, `set_callsign`,
      DOK, district and geo zones (also a route of places), talkgroups, APRS,
      license-free.
    - Action: `generate(only)`.
  - Output-dir lock: one generation per codeplug, whether from GUI, CLI or MCP.
  - Secret masking on every result.
- [ ] Phase 1b, diagnosis and advice (owner goal: in a limit-exceeded state the assistant
  recognises the intent behind the config and proposes fixes). Arithmetic lives in
  deterministic tools; the model only recognises intent and leads the dialog, which also
  makes smaller models usable.
  - `diagnose(codeplug)`: each limit violation as data (used/max) with its biggest
    contributors: zones with channel counts, zone type, countries, bands, modes, scan lists.
    - The data comes structured from `_check_device_limits()`/`CodeplugLimitError`, never
      parsed from the log; check whether the exception already carries it.
  - `simulate(codeplug, changes)`: dry run through the preview pipeline
    (`build_codeplug_channels()`), nothing written.
    - Returns the new numbers and the repeaters lost.
    - Radio Horizon is skipped or cached so a round stays at seconds.
  - `suggest_fixes(codeplug)`: deterministic candidates with their exact simulated effect,
    ranked by least coverage lost.
    - Examples: scan lists off for a small device, a smaller geo radius, DOK instead of
      all A07 zones, per-codeplug zones (needs expert mode), capped roaming zones.
    - Only real device limits from the code; never "truncate" as a fix (hard rule: refuse
      to generate on a violation).
  - `summarize_intent()`: a compact config overview.
    - Covers home location, zone types, countries, modes, differences between codeplugs,
      device limits per codeplug, and expert mode.
  - Knowledge layer - how the model learns cpgen. Compact, per topic, generated from code
    where possible; never whole md files (30-60k tokens, wrong audience, slow locally):
    - Server `instructions` (~500 tokens, English, always sent): what cpgen is for, global
      defaults vs per-codeplug overrides (expert mode), hard limits refuse generation,
      never truncate or invent limits, ask for intent first, prefer
      `suggest_fixes`/`simulate`, every write confirmed. Answers follow the user's
      language, and GUI labels are named as the user's GUI shows them.
    - Tool descriptions and schemas (~2-3k): enums for zone types, models, modes.
    - Tool results carry `hint`/`doc` fields (the cause and the lever), not just numbers.
    - `get_guide(topic)` tool plus the same topics as MCP resources (many clients never
      auto-load resources). Sources:
      - generated from code: the device table (modes, every `max_*`, roaming/scan-list
        capability), zone markers from `codeplug.py`, config keys from the comments in
        `cpgen-config.yaml.example`, GUI labels DE/EN from `i18n`;
      - README/FEATURES sections cut by heading at runtime, never copied;
      - one new small hand-written `docs/assistant.md` (purpose, how the parts fit,
        typical intents and levers, rules), kept current like the other docs.
    - MCP prompts, e.g. `/grenzfehler_loesen codeplug=...` and `/platz_nutzen
      codeplug=...`.
    - The chat panel (phase 5) uses the same instructions, tools and `get_guide`.
  - Dialog flow:
    1. clarifying questions about intent;
    2. `simulate` the variants;
    3. show the numbers and let the user choose;
    4. diff, confirm, apply.
  - GUI, owner request: an "Empfehlungen" button on the error page (the generation dialog's
    failed codeplug tab and the viewer's red tab).
    - It needs no LLM: it shows `diagnose` + `suggest_fixes` directly, as a list of fixes
      with their exact simulated numbers.
    - Each fix has "Übernehmen", which applies it via `config_tools` with a diff and undo,
      then "Neu erzeugen".
    - Input is the structured error event from `generation_progress`, never log text.
    - An optional "Mit Assistent besprechen" (model chosen on first use, see phase 5)
      passes the same context to the chat panel/MCP for intent questions and combined
      fixes.
  - Models:
    - advice: Claude Sonnet 5.5;
    - tangled multi-device cases: Opus 5.5;
    - simple edits: Haiku 5.5;
    - local: Qwen4-35B-A3B (Apache 2.0, MoE ~3B active, ~20 GB at Q4) or Qwen3.5-9B, only
      thanks to `suggest_fixes`. Phase 6 measures it.
    - Rough cost per advice case: 50-150k tokens, so 10-40 ct on Sonnet 5.5, less with
      caching. No extra cost via a Claude Desktop subscription.
- [ ] Phase 1c, recommendations without AI (owner request), shipped before any MCP or LLM work:
  - The "Empfehlungen" button described in 1b, built on `diagnose` + `suggest_fixes`.
  - Fixes are shown with exact numbers; "Übernehmen" applies one with diff and undo; then
    "Neu erzeugen".
  - Works for everyone with no model, GPU or key, and answers in seconds.
  - Brings forward from phase 3 the GUI undo/redo (Ctrl+Z/Y from config snapshots), which
    "Übernehmen" needs.
  - It is the baseline the assistant builds on: the LLM only adds intent questions and
    combined fixes on top of the same tools.
- [ ] Phase 1d, use the space optimally (owner request), the inverse of 1b: suggest
  additions until the limits are nearly reached. The same `simulate` machinery is used, and
  it is deterministic.
  - `headroom(codeplug)`: free space per limit (channels, zones, channels per zone, scan
    lists, contacts, roaming). The statistics exist already.
  - `suggest_expansions(codeplug, goal)`: candidates, each simulated ("+X repeaters, new
    use Y%") and fitting all limits. Levers:
    - neighbouring DOKs in rings from `dok-neighbors.json`;
    - whole districts;
    - the largest geo radius that fits (bisection);
    - neighbouring countries, or countries along a route;
    - roaming zones and scan lists where the device has them;
    - contacts from more radioid regions up to the contact limit;
    - missing hotspot, license-free and APRS channels.
  - Goals:
    - reachable (Radio Horizon from home or along a route first);
    - area around home;
    - travel route or places;
    - active repeaters (check whether BrandMeister activity data suffices);
    - device type (handheld compact and near, mobile wide).
  - Zone layout goal (owner request), separate from coverage and freely combinable:
    - compact: small zones, so little scrolling or knob turning. The target size is set by
      the user; knob positions per device only from a real source, never guessed.
    - large: few zone switches, so roaming finds the right repeater within one zone or
      roaming zone (where the device roams), bounded by `max_channels_per_zone`, scan-list
      and roaming-zone limits.
    - a target N channels per zone.
    - `suggest_layout(codeplug, layout)` re-zones without changing coverage: split or
      merge zones by distance ring, DOK, district or direction, and order channels by
      distance. The existing auto split/shrink and `max_channels_per_zone` are the levers;
      no second split algorithm.
    - Metrics shown with each proposal: zone count, average and maximum channels per zone,
      and zones needed along a route (switching effort). The trade-off is visible: compact
      costs zones, large costs scrolling.
    - Roaming note: large zones help only where the roaming zone covers the same
      repeaters; the proposal shows that.
  - Use-case profiles per zone (owner request): the goal differs by use case, even for the
    same area, so one codeplug can hold several zones for the same place with different
    profiles. Examples:
    - "Zuhause drinnen": compact zone with only what works reliably (handheld, indoor
      margin, high minimum quality);
    - "Notfunk draußen": large zone using every possibility (portable/mast, low minimum
      quality, all modes incl. FM and simplex, sorted by link quality).
    - A profile bundles: coverage goal, zone layout, station (antenna preset, power),
      environment margin (indoor/outdoor), minimum Radio Horizon quality, and the zone's
      bands/modes/networks filter (that filter exists per geo zone already).
    - Today the station is per codeplug (`radiohorizon_device`) and the quality threshold
      is global (`coverage_min_quality_percent`). Profiles need them per zone (new
      `GeoZoneSpec` fields).
    - Check first whether the attenuation cache allows an indoor margin without terrain
      recomputation. The cache is keyed by antenna height, so stick to the existing
      presets.
    - The margin dB values are user settings, never invented defaults presented as fact.
    - Each extra zone costs zones and possibly channels: check per device whether a
      channel shared by several zones is stored once. `headroom` and `simulate` show it.
    - Templates "Zuhause", "Unterwegs", "Notfunk" in the GUI. The assistant maps a
      description ("drinnen am Handfunkgerät" vs "Notfunk mit Mast") to a profile and asks
      when unsure.
  - Split an area zone into overlapping GPS roaming zones (owner request; AnyTone GPS
    roaming).
    - Facts in code: at most `max_gps_roaming_zones` (32) circle entries, confirmed from a
      real export; written sorted ascending by radius; each flagged zone's circle is
      today the smallest circle enclosing its geo zone or Voronoi cell
      (`_build_gps_roaming_zones()`); alphabetical split chunks never get GPS roaming (owner
      rule).
    - Goal: the radio switches by itself to a zone holding the nearby (or reachable)
      repeaters wherever it is in the area.
    - `suggest_gps_tiling(zone, budget)`: partition the area into k cells, with k at most
      the free GPS roaming slots and also within the zone limit. Constraints:
      - cell size adapts to repeater density (small in cities, large in the country), via
        weighted Voronoi or H3 like the existing code - no second tiling algorithm where
        the DOK Voronoi code can be reused;
      - each cell's zone holds its repeaters plus an overlap margin (or those reachable
        from anywhere in the cell, via Radio Horizon), so nothing is lost at a boundary
        or while the radio switches;
      - each zone fits `max_channels_per_zone`, or the cell is split further rather than
        truncated;
      - circle = smallest enclosing circle (existing code).
    - Objective: fewest cells that fit, or the best coverage for a given slot budget; the
      overlap width is a user setting.
    - Show: cells on the map, channels per cell, used slots N/32, total zone cost.
    - Open, needs a real radio test with the owner: which circle wins where circles overlap
      (the ascending-radius order suggests smallest first), and how the radio behaves when
      leaving every circle. The overlap design depends on it.
  - Greedy multi-constraint packing (knapsack-like): take the best value per space, check
    it with `simulate`, repeat. The model never guesses numbers.
  - Reserve: fill only up to a configurable margin (default about 90%), because live
    data grows and a 99% codeplug fails next time. Shown with every proposal. No
    truncation: only additions that fit whole.
  - GUI without AI, like 1c:
    - a "Platz nutzen" button in the statistics and the generation dialog when a codeplug
      stays well below its limits (e.g. < 50%);
    - choose the goal, then a list of proposals with numbers, then "Übernehmen" (diff and
      undo);
    - optional "Auffüllen bis 90 %", which combines proposals into one diff.
  - With AI: it asks for the purpose, picks the goal and combines proposals across
    codeplugs (e.g. the route for one, DOK neighbours for another, small radios stay lean).
  - Cost: a radius bisection is 5-8 simulations, so `simulate` must be fast (Radio
    Horizon from cache, reuse intermediate results). The "reachable" goal needs
    precomputed Radio Horizon data.
- [ ] Phase 1e, use-case wizard (owner request): asks for use cases and builds a codeplug
  or extends an existing one. No AI needed; the assistant can fill it from free text.
  - Extends the existing `NewCodeplugWizard` (identity and Heimat-DOK pages, fresh/add
    modes) with use-case pages and a third mode "Erweitern" for an existing codeplug -
    no second wizard.
  - Pages:
    1. device(s);
    2. home (DOK, or a fixed station's location, already there);
    3. use cases, several allowed: "Zuhause drinnen", "Auto/mobil", "Wandern/portabel",
       "Notfunk", "Reise/Route" (places or a route), "Klubstation";
    4. per use case: zone size (compact/large/N), modes (FM/DMR/both), reach (reliable vs
       everything), GPS roaming tiling yes/no (AnyTone);
    5. priorities when space is short (drag order);
    6. result preview.
  - Building: each use case becomes zones with its 1d profile, using the 1d tools
    (`suggest_expansions`, `suggest_layout`, `suggest_gps_tiling`).
    - The device budget is shared by priority, keeping the reserve (~90%).
    - On a shortfall `suggest_fixes` proposes what to drop; it never truncates.
  - Preview before finishing:
    - per use case its zones, channels, and the repeaters gained and lost;
    - `headroom` per limit;
    - map;
    - the whole diff.
  - Extend mode: reads the existing codeplug (`summarize_intent`), offers only what's
    missing, and shows the diff against today's config with undo.
  - Owner decision (b) (2026-12-23): use cases are global, like every non-expert zone.
    - Each codeplug gets the subset that fits its device, in the user's priority order
      with the reserve.
    - A small radio (e.g. a Hytera handheld) automatically keeps only the high-priority
      use cases that fit; the preview shows per device which use cases it got and which
      it skipped, and why.
    - Rejected: (a) switching on per-codeplug zones (expert mode) and (c) a separate
      non-expert per-codeplug concept.
    - Must stay deterministic and must never truncate. A skipped use case is dropped
      whole, never cut, and the hard limit check still refuses anything over the limit.
    - Record in DECISIONS when built.
  - All texts through `tr()`; wheel guard on inputs.
- [ ] Phase 2, `cpgen_mcp.py` file mode: FastMCP, 10-14 short tools from `config_tools`.
  - Writes run diff, then elicitation, then write.
  - stdout carries only the protocol: logs go to stderr or a file, and `cpgen.main()` output
    is redirected.
  - `generate` reports progress from `generation_progress`.
  - `--config PATH`, defaulting to the same file as GUI/CLI.
- [ ] Phase 3, GUI bridge:
  - The GUI runs a `QLocalServer`.
    - Name: `cpgen-<user>-<config path hash>`, with `UserAccessOption`.
    - It runs in the GUI event loop: no Python thread, no app-wide filter.
  - Protocol: JSON lines `{v, id, op, args}` -> `{id, result|error|progress}`, with a version
    check.
  - Router in `cpgen-mcp`: try the pipe on every call, otherwise fall back to file mode (a
    GUI started later is picked up).
  - The GUI applies a change as `collect()` -> `config_tools` op -> diff dialog -> refill
    only the affected tab. Reads see unsaved edits.
  - Long ops (`preview_stats`, `generate`) run on the existing workers and answer
    asynchronously with progress.
  - Undo/redo (built in phase 1c) also covers MCP changes. Status line "changed by
    assistant" with an undo link.
  - `show_in_gui(codeplug)`.
  - A GUI with another config open has a different pipe name, so file mode applies.
- [ ] Phase 4, delivery:
  - `cpgen-mcp` exe in `build_portable.py`.
  - A `cpgen.mcpb` per platform in the release workflow.
  - `mcp` in `pyproject.toml` (runtime), then `uv lock`.
- [ ] Phase 5, chat panel (later): GUI dock "Assistent".
  - Providers:
    - local Ollama;
    - other local OpenAI-compatible APIs already running (LM Studio, llama-server);
    - Anthropic (`anthropic` SDK, Haiku 5.5 default, Sonnet 5.5 for advice, prompt caching);
    - OpenAI;
    - other OpenAI-compatible cloud APIs (base URL + key).
  - Owner request - first use without a configured model: "Mit Assistent besprechen" (and
    the panel) opens a model choice dialog instead of failing.
    - It probes the local servers on localhost first, with a short timeout and loopback
      only: Ollama :11434 `/api/tags`, LM Studio :1234 and llama-server :8080 `/v1/models`.
    - Found local models are offered, with the hardware recommendation from phase 6 as a
      hint, e.g. "Qwen4-35B-A3B found - fine for advice, slow on CPU only".
    - Nothing found: offer to install Ollama with the recommended model (link plus
      the `ollama pull` command), or set up a cloud provider.
    - Cloud: provider, model and API key, plus the privacy notice.
    - Shows the expected speed and cost per advice case.
    - The choice is saved in the config (`assistant.provider/model/base_url`, key `enc:`).
      Changeable later in settings, "Assistent" section.
    - Also offered: "Extern (Claude Desktop/MCP)", which copies the structured context
      for an MCP client instead of chatting in the GUI.
    - Always offered too: "Ohne KI" - back to the deterministic recommendations of phase
      1c, which never need a model.
  - It uses the same in-GUI apply path as phase 3 (same diff dialog and undo, no pipe).
  - `_LowPriorityThread` workers.
  - API keys stored `enc:`.
  - A privacy notice to confirm before the first cloud use.
  - All texts through `tr()`; wheel guard on new inputs.
- [ ] Phase 6, local model test:
  - 15-20 real tasks with expected diffs.
  - Models:
    - candidates: Qwen3.5-4B/9B, Gemma 4 E4B, Bonsai-8B, Qwen4-35B-A3B (replaces
      Qwen3.5-35B-A3B, released 2026-12);
    - Meta Muse Glimmer 1.5 30B (Apache 2.0, dense; smarter than Qwen4-35B-A3B per
      Artificial Analysis 31 vs 24, but dense means a 24 GB GPU for speed - slow on CPU or an
      8 GB GPU; parallel tool calls had format quirks in a BFCL run);
    - optional, only on a 96-128 GB RAM workstation: Qwen3.8-Flash-Next (125B, 6B active,
      Qwen Community License, needs a recent llama.cpp; tool calling unverified);
    - reference: Haiku 5.5 and Sonnet 5.5.
  - Measure: correct tool calls, time to first answer, tokens/s on CPU and on an 8 GB GPU.
  - Also the advice cases from phase 1b, e.g. a small Hytera given a big shared zone set.
  - Hardware recommendation in FEATURES.md. Expected, to be confirmed by the test:
    - 8 GB GPU: Qwen3.5-9B;
    - 32 GB RAM: Qwen4-35B-A3B (MoE);
    - 24 GB GPU: Muse Glimmer 1.5 30B (best local advice quality);
    - weak CPU: 4B or Bonsai.
- [ ] Stays GUI-only:
  - map and zone drawing;
  - viewer and detail windows;
  - correction reports;
  - cache administration;
  - entering tokens and keys;
  - wizard and help;
  - direct radio programming.
- [ ] Docs when built:
  - ARCHITECTURE;
  - DECISIONS (hybrid instead of HTTP, stdio without login, single writer, undo, no cache
    tool, masked secrets);
  - FEATURES (Claude Desktop setup via `.mcpb` and JSON, tools, model recommendation);
  - README EN/DE short section;
  - AGENTS.md hard rule "write the config only through `config_store`, operations only in
    `config_tools`".

## Security

Findings of the security review (DECISIONS #518):

- [x] Response size limit and overall deadline for every download (`source_cache.read_response()`, #523).
- [x] Validate PDF map tiles (`Image.open` formats, `DecompressionBombError`, delete bad tile).
- [x] Validate Copernicus DEM tiles (Python and Rust prewarmer).
- [x] Atomic cache writes (`source_cache.write_atomic()`) for brandmeister/radioid/repeatermapde/geoapi/repeaterbook.
- [x] Validate geoapi.world results; cap long slug names.
- [x] CI: pin GitHub actions to SHAs, uv lock file with hashes, pinned Inno Setup, Dependabot (#521).
- [x] Verify update downloads: per-asset `.sha256` (#522).
- [ ] Sign the releases (minisign or Sigstore; public key built into cpgen) and verify the
  signature in the update download instead of the `.sha256` alone - protects against a
  compromised GitHub account or release, which a checksum from the same release cannot (#522).
- [x] Qt tooltips/labels with source data: angle brackets removed at the gate, tooltips escaped (#523).
- [x] QWebEngine maps: Content-Security-Policy, navigation blocked, Leaflet bundled instead of a CDN (#520).
- [x] `os.startfile(output_dir)`: only directories are opened.
- [ ] Shared configs carry encrypted secrets with a public key: move API keys into a separate
  `secrets.yaml` next to the config that is never shared or exported (owner decision; the OS
  keyring may follow later).
- [x] Single-file source parsers skip a malformed record (`repeaters.MalformedRecords`).
- [x] Update check: asset list parsed defensively.
- [ ] Check the first Dependabot `uv` and `github-actions` pull requests: they must update
  `uv.lock` and the SHA pins (with their `# vX` comments) and pass the release build.
  Checked 2026-12-25: github-actions PR #2 (checkout 7.0.1, setup-python 7.1.0) changed
  only the SHA pins with matching `# vX` comments, merged; the release build has not run
  with them yet (next tag). No `uv` version PR yet; its cryptography security updates
  failed, as the Intel Mac pin forbids 49 (alerts now dismissed). Open: the next release
  build and the first `uv` PR.

## Bugs & Open Questions

- [x] `merged_repeaters/` grows without limit: one pickle per country and merge key (code
  stamp, source fingerprint), never removed - 608 files, 87 MB on the owner's machine on
  2026-12-25 (dozens per country per day while developing). Keep only the newest per
  country (or delete those older than a day) when a new one is stored. Done (DECISIONS #621):
  at most 4 per country, every list unused for 2 days goes; a reused list is touched.

- [x] Replace diagonal country repeater hulls on the PDF overview with real cached Natural Earth borders.
- [x] Explain the always-on final geo-zone country split and why its ordering option is disabled for `area`.
- [x] Never display a DMR color code for an FM channel in PDF tables; show CTCSS instead.
- [x] Combine equal-frequency PDF table rows, including their channel names, access parameters, modes, and networks.
- [X] Why are many talkgroups not detected although they appear statically mapped on a repeater - or are they not actually static? What causes generation errors?
- [x] Fix duplicate channels caused by sources reporting the same repeater's RX/TX pair in
  opposite directions (confirmed for DM0BT: radioid.net/BrandMeister has 439.875/430.475,
  repeatermap.de has 430.475/439.875). Normalize only when the callsign and unordered
  frequency pair agree, without collapsing genuinely distinct same-callsign channels.

## Miscellaneous

- [X] Translations, selected automatically by operating system or manually.
- [x] Localize the generated PDF documentation (codeplug_pdf.py) the same way as the rest
  of the UI, via i18n.tr(). Closed every other tr()-wrapped-but-uncataloged string an
  automated audit (every literal tr() call vs. `_CATALOG_EN`'s own keys) found at the time,
  including gaps this same session's own new checkboxes/tooltips/dialogs had introduced.
- [x] Enable copy/paste in the generation log.
- [x] Add a comment to OV frequencies: they are automatically included in geo-zones, where they may result in a scan list.
- [x] Make the codeplug directory configurable; default to Documents/cpgen-Radio.
- [x] Create installation icons (Windows installer/shortcuts, macOS `.app`/`.dmg`, Linux `.desktop`; see `assets/icon.png` and `build_portable.py`'s `build_icon()`).
- [x] Show the logo in the application itself (window/taskbar icon at runtime, not only in installed builds).
- [x] Show the logo in generated PDFs.
- [X] Title: CPGen.Radio - Codeplug Generator for Amateur Radio.
- [X] Rename the repository.
- [X] Program radios without the manufacturer CPS: read, modify, and write.
- [ ] Support additional devices:
  - Yaesu C4FM
  - Yaesu all-mode transceivers
  - IC-705
  - IC-9700
  - IC-7610
  - [x] VR-N76 (VGC, FM-only, CPSProgrammer CSV output)
  - [x] VR-N76: verify real channel-name length (10, the radio's channel record field)
  - [x] VR-N76: write the codeplug over Bluetooth from the codeplug view (DECISIONS.md
    #396-#398).
  - [x] VR-N76 Bluetooth: speed up the transfer (SPP preferred, diff-only writes, fast BLE
    connection parameters - DECISIONS.md #399).
  - [x] VR-N76: classic-Bluetooth (SPP) transport (Windows), preferred when paired; BLE fallback.
- [x] Hytera: use the "APRS-Talkgroups" settings in the generated output (HyteraModel.dmr_aprs is
  True, the GUI shows the section, but cpsprogrammer.py/hytera_automation.py ignore it so far).
  Done: `hytera.aprs_control_center_id()` -> `APRS.csv` -> "Control Center ID"
  (DECISIONS #614). Not yet run against the real Hytera CPS.
  - DG G7
  - IC-E92D (D-Star)

## About Menu, Updates & Documentation

- [x] About menu with an update feature: check GitHub on application startup and on request for a new version, then offer download and installation.
- [x] Show the roadmap in the About menu (Hilfe > Roadmap shows this file).
- [x] ~~Publish documentation in the GitHub wiki and as a PDF~~ - owner 2026-12-25: "wir bleiben beim readme"; the Hilfe menu already shows the bundled Markdown files.
