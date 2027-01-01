# Architecture

How cpgen's pieces fit together. See [AGENTS.md](AGENTS.md) for repo conventions and where
each file lives, and [DECISIONS.md](DECISIONS.md) for the reasoning behind specific choices
described here.

## End-to-end pipeline

Hytera CPS automation resolves group contacts from RXGroups and digital TX references
through one numeric-ID alias catalog. Duplicate names across IDs receive disambiguating
ID suffixes; RX lists and channels use the same imported names. Contact import is checked
by a fresh export before RX reconciliation. RX membership writes wait for confirmed state;
unresolved groups stop the pipeline before channel import. Both Roam phases share one
alias reconciliation routine: preserve matching names independently of tree order, reuse
obsolete records, add missing records and delete only surplus records after verifying the
open alias. The membership phase also clears the mandatory placeholder for an empty target.
Roam reconciliation uses tree captions only to observe structural count changes;
it re-reads record fields after deletion or rename. Reopening records verifies
deferred alias validation before the next mutation. Roam navigation targets the
known main-window handle, so a CPS error popup cannot become the tree's parent.

The full Hytera sync run enables every "One Touch Call / Menu" checkbox except "Rent"
(discovered live, not a hardcoded per-model list) and sets GPS/RRS position reporting
(Accessories/Network) before every other CPS edit. Digital channels also get a Location
Info Revert Channel/RRS Revert Channel value alongside the existing IP Multi-site Connect,
Slot Operation, and Pseudo Trunk Designated TX fields the XLS channel import doesn't cover.

Hytera's channel reader decodes CPSProgrammer's CSV formula-protection prefix before
using a channel alias in CPS. The CSV remains protected for spreadsheet viewing, while
native XLSX import cells are explicitly text. Thus OV aliases retain their device-sized
names and match the unescaped member names in ZoneList.csv.

`RepeaterMap.get_country()` partitions its shared, multinational response by fixed-station
callsign allocation before `build_country_repeaters()` merges country-specific sources.
The same filtering applies to cached responses and the comparison view. The allocation
lookup in `repeaters.py` covers the supported country names and distinguishes allocations
such as DA-DR (Germany), PI (Netherlands) and SR (Poland) from representative zone labels.
Unrecognized/portable calls without an unambiguous allocation are reported and excluded
from this source instead of being assigned to Germany. Configured country selection still
applies; `_build_zones()` retains its existing per-country alphabetical packing.

After the native builder and CPSProgrammer renderer, `qdmr.build_files()` adds
`qdmr/codeplug.yaml` and `qdmr/README.md` for the explicit model allowlist in
`python/qdmr.py`. The existing directory/ZIP writer handles these paths without a
separate export pass. Native CSV channel rows preserve final frequencies, timeslots,
RX-only flags and backend-added channels; YAML references use stable generated IDs.
Contacts and receive groups reuse the shared codeplug data. FM/DMR positioning systems,
automatic reporting periods and per-channel APRS references come from the final native APRS
and channel tables. AnyTone's qdmr extensions additionally retain the supported transmit/
pre-wave delays, report filters and PTT reporting mode. Unsupported models add no files.
GPS roaming circles and unrelated CPS optional/key settings remain documented omissions.

```text
cpgen-config.yaml
      |
      v
  config.py            CpgenConfig.load()/.codeplugs() - merges global settings with each
                        codeplug's own overrides (zones:/contacts:/talkgroups:/
                        manual_channels:/generic:/anytone:/opengd77:/aprs_talkgroups:),
                        yielding one (backend_config, Codeplug) pair per "codeplugs:" entry
      |
      v
  repeaters.py          build_country_repeaters(country, sources) per configured country -
      |                 fetches every registered source covering it (repeater_sources.py)
      |                 and cross-source-merges them + manual_channels.py into one
      |                 deduplicated Repeater list. Exact RX/TX reversals use a source majority (or the
      |                 higher output frequency on a tie); hotspot_repeaters() separately,
      |                 by callsign. cached_country_repeaters() stores the merged source
      |                 list once per country under <cache_dir>/merged_repeaters and reuses
      |                 it while every source cache is fresh and unchanged (mtimes,
      |                 settings, code); each codeplug's manual channels go on top after;
      |                 (a call_frequency manual channel joins the calling channels instead,
      |                 a pinned one its zones' extra members - DECISIONS #643);
      |                 cpgen.main() also keeps one list per country for the whole run (pickled)
      v
  cpgen.build_codeplug_channels()
      |                 filters by bands/modes/networks, resolves any geo_zones place-name
      |                 strings to coordinates and builds once; over the device's channel or zone
      |                 limit it counts from that build what each country's own zones take
      |                 (Codeplug.country_zone_usage), keeps the countries that fit whole, in
      |                 list order (_countries_that_fit()), reduces the others to the repeaters
      |                 of their other zones and builds once more. No country zones: no retry
      v
  codeplug.Codeplug.generate_zones()
      |                 the manufacturer-agnostic core: turns the filtered Repeater list
      |                 into channels + country/prefix zones + geo-zones (with auto-split/
      |                 shrink and automatic scan-list selection) + hotspot zones +
      |                 license-free zones + the CALL/APRS zone + an opt-in manual-channels
      |                 zone + roaming channels/zones
      v
  anytone.Anytone.build_codeplug()  or  opengd77.OpenGD77.build_codeplug()
      |                 (or hytera.Hytera/vgc.Vgc.build_codeplug(), which just call
      |                 cpsprogrammer.build_files() themselves, unprefixed, as their ONLY
      |                 output - see hytera.py's/vgc.py's own module docstrings; or
      |                 radiofoundry.RadioFoundry.build_codeplug(), which builds OpenGD77's
      |                 tables and keeps only their qdmr.build_document() YAML for the
      |                 RadioFoundry Codeplug Editor; radiofoundry_image/_cps write that YAML (and OpenGD77's qdmr YAML)
      |                 into the radio's open-firmware image over USB, cable or the network
      |                 (radio_port.py: UDP to the radio, TCP to a serial server), from the GUI;
      |                 satellites.py's TLEs/frequencies go in separately, radiofoundry_cps
      |                 installs them, never with the codeplug; firmware_update.py only
      |                 compares the radio's firmware with upstream and hands over to the
      |                 project's own flasher, #612) -
      |                 manufacturer-specific: turns
      |                 codeplug.channels/.zones/... into the actual CSV/LST file contents
      |                 (codeplug.files)
      v
  cpsprogrammer.build_files()
      |                 skipped for Hytera/VGC (already ran above) and RadioFoundry (its editor
      |                 reads only its YAML) - for Anytone/OpenGD77, not a
      |                 manufacturer of its own, renders that SAME already-built codeplug a
      |                 second time into CPSProgrammer's own generic CSV format
      |                 (Channels/ZoneList/ScanList/RXGroups[/RoamList].csv), merged into
      |                 codeplug.files under a "cpsprogrammer/" prefix
      v
  cpgen.py main()        cpgen._check_device_limits() - hard capacity check (raises
      |                  CodeplugLimitError, refusing to generate, if still over any real
      |                  device limit at this point) - then writes files_dir/*.csv +
      |                  <name>.zip + generate.log + view-snapshot.json (or, on failure,
      |                  reduces files_dir to just generate.log instead of deleting it outright)
      v
  output_dir/<callsign>-<device_id>/*.csv, <callsign>-<device_id>.zip, generate.log, view-snapshot.json
  (folder name via codeplug.output_folder_name(): "/" and other unsafe characters -> "-")
```

`config_gui.py`'s own live preview (`CodeplugChannelsMapPanel`/`CodeplugChannelsWorker`)
calls `cpgen.build_codeplug_channels()` + `Codeplug.generate_zones()` directly - the same
functions `main()` uses - so the map/stats preview can never diverge from what a real
generation run would actually produce. It stops short of the manufacturer-specific
`build_codeplug()` step (no CSV files are written for a live preview), which is why
AnyTone-specific numbers that only exist post-build (e.g. the exact, country-split
`ScanList.CSV` row sizes) are upper-bound estimates in the GUI and only exactly right after
a real generation run.

`output_dir:` is a global configuration value used by both the GUI and CLI. It defaults to
`~/Documents/cpgen-Radio`; every codeplug's files directory and zip are written below it.
Each successful generation's `view-snapshot.json` also holds the finalized map markers and
zone shapes (geo-zones, roaming zones, and DOK-Voronoi/Distrikt zones - `cpgen._build_view_snapshot()`
calls `codeplug._dok_voronoi_zones_to_map_payload()` for the latter two, same payload shape
config_gui.py's own live map preview uses), plus the complete channel, zone, scan-list, and
roaming-list membership used by the PDF documentation generator (`codeplug_pdf.py`).
It also maps every channel name to its source links (`channel_sources`, from
`repeater_sources.record_links()`); the viewer's CSV tabs (`_load_csv_into_table()`, which
reads comma and semicolon files alike) tint channel names in their mode color and add a
clickable "Quellen" column from it.
`cpgen.main()` now always renders that PDF (`cpgen.pdf_documentation_filename(codeplug.name)`,
e.g. `"DB9CR-HT1-Dokumentation.pdf"`) right after building `view-snapshot.json`, straight into
`files_dir`, and folds its bytes into `codeplug.files` so it's written to disk and included in
the zip exactly like every other output file - a failure there (e.g. no network for a
first-time OSM tile/country-border fetch) is logged and never turns an otherwise-successful
CSV/zip generation into a failed one. The PDF never rebuilds a codeplug or fetches live
repeater data itself, so it documents the exact completed run; it does fetch and cache the
same background tiles the GUI shows (`map_tiles.py`, the global `map_provider` setting; one
tile-cache folder per provider under `<cache_dir>/map_tiles/`), so cached tiles support later
offline runs. The GUI's maps follow the same setting through `_MAP_STYLE` (a QObject whose
`changed` signal re-renders every open map) instead of a provider combo per map. `config_gui.py`'s Actions-tab button and the editor tab's context-menu action are both
now display-only - since the PDF always already exists after a successful run, they just
`QDesktopServices.openUrl()` `files_dir / pdf_documentation_filename(...)` (or tell the user
to (re)generate the codeplug first if it's missing) instead of rendering it themselves; the
background `_CodeplugPdfWorker`/progress-dialog machinery this replaced is gone.
Labeled PDF maps place label boxes greedily around their markers, reserve the legend area,
and use the least-overlapping position only when dense geography leaves no free candidate -
label leader lines are 0.7pt, and candidate positions step 7pt/14pt (horizontal/vertical)
apart rather than 4pt/10pt, so labels around a dense cluster read less cluttered. PDF pages
are portrait. Page one is a label-free all-repeater overview with outlines for country,
geo, DOK and district zones; each full-page detail map starts on an even left-hand
page and its channel table follows on the odd right-hand page. Duplex blank pages realign
the next pair after a table needs continuation pages. Every successful codeplug gets the shared
Actions tab; on Windows, Hytera adds its existing CPS import controls beneath the PDF action.
Country outlines come from Natural Earth's Admin-0 GeoJSON (`country_borders.py`, 1:110m),
cached beside the OSM tile cache. The same module loads the 1:10m file into
`<cache_dir>/natural-earth/` for the source comparison's `location_outside` check
(`repeaters._location_conflicts()`, more than `OUTSIDE_COUNTRY_KM` outside the repeater's
country); its mtime is part of the comparison cache fingerprint. `map_outlines()` simplifies it
once to `outlines-10m-v1.json` for the countries on the channel map. The merge uses the same
test (`repeaters._drop_positions_outside_country()`): such a source position is forgotten
before merging, so it never pulls a repeater into a geo/DOK zone; the border file's mtime is
part of the merged-list key. A missing download omits country borders instead of drawing false connections
between repeater outliers.
Repeater labels use the generated channel name and the marker's mode/network color as their
background; `map_style.contrasting_text_color()` selects black or white text for both PDF
and interactive renderers.
PDF channel tables group rows by the exact generated RX/TX frequency pair. Names, access
parameters, modes and networks remain visible as ordered, deduplicated comma-separated
values in the combined row. Columns use the full page width (matching the maps' own
`width - 64`) rather than leaving an unused right-hand margin, with the "Kanal" column
getting whatever's left after the other, narrower fixed-width columns - by far the most
variable-length one, since a combined row can join several repeater names. A "Kanal" cell
that doesn't fit at a normal font size wraps onto up to two lines (splitting on plain spaces -
`_combine_frequency_rows()` already joins several names with ", ", so a comma-space is
always a valid break point) before falling back to font-shrinking and, as a last resort,
ellipsis truncation - avoids the tiny, barely-legible font a single-line-only column forced
for a busy combined row. Roaming zones/lists and scan lists no longer get their own
dedicated map+table page pair (or table-only page, for one with no map) - `codeplug_pdf.py`
only ever draws a page per real zone (`Geo-Zone`/`DOK-Zone`/`Distrikt-Zone`/plain
country-prefix `Zone`) now. Each roaming-list/scan-list's own member channels are instead
marked right in whichever zone table they already appear in: `cpgen._build_view_snapshot()`
tracks Roaming-Liste/Scanliste membership per channel by object identity (not name - a
channel can be duplicated per list, see `Codeplug.duplicate_multi_scan_list_channels()`/
`duplicate_multi_roaming_zone_channels()`, so only the exact object actually in that list
should be marked), and a combined table row shows a bold "R"/"S" marker if any of its
constituent channels is a member of either - every page's own footer carries a fixed legend
explaining both letters, alongside the existing page number. The table-only "Tabellen aller
Zonen und Listen" section (every zone without its own map - country/prefix zones, plus
anything `dok_zones`/`dok_distrikt_zones`/`geo_zones` didn't already cover with one) no
longer forces a fresh page per zone: `draw_table()` returns its own ending `y`, and each
zone's table simply continues wherever the previous one left off on the same page; a table
that genuinely runs out of room still starts its own continuation page internally, titled
after that specific zone rather than the generic section heading.
The PDF follows the codeplug's own zone order (`documentation.all_groups`, i.e.
`codeplug.zones` as the radio shows them): a zone with a map gets its map and table pages
in place, and a run of consecutive zones without one shares chained table pages there,
so the table of contents lists zones in device order.
`codeplug_pdf.generate_codeplug_pdf()` reports `(completed_zones, total_zones)` after each
map/table pair via its own `progress_callback`, used by `cpgen.py`'s `main()` to relay
generation-time PDF progress the same way it already relays every other generation phase.
It arrives as `ZoneProgress` phase `PDF_PHASE` (`generation_progress.py`), shown as its own
row in `ZoneProgressWidget`, hidden until the first PDF event (the preview has none).
The channel/zone build, with its second pass when countries are cut, reports as
`BUILD_PHASE` and the live BrandMeister/radioid.net lookups as `CONTACTS_PHASE` (busy bars,
no total). All are `STEP_PHASES`, the steps after the zones, and check the run's cancel event.
The Codeplug viewer's first "Karte" tab displays that exact output without a second
repeater-data fetch or channel build.

## Zone types and how a channel ends up in one

`codeplug.generate_zones()` builds several independent kinds of zone from the same filtered
`Repeater`/channel pool, each with its own name-prefix marker (see `codeplug.py`'s
`*_ZONE_NAME_MARKER` constants):

- **Country/prefix zones** (`#`) - the default: one group per country, chunked by
  callsign-prefix run to fit `max_channels_per_zone`.
- **Geo-zones** (`+`) - explicit `geo_zones:` entries, matched by geographic radius/route
  rather than country. A repeater's channel can legitimately belong to both a geo-zone and
  its normal country/prefix zone at once. Each entry may also carry its own
  `bands`/`modes`/`networks` lists (`codeplug.GeoZoneSpec`, applied in
  `_repeaters_in_geo_zone()`) - same shape as the codeplug-wide `zones: bands:`/`modes:`/
  `networks:` filter, but scoped to just this one zone. It only ever narrows what the
  codeplug-wide filter already passed through; it can never re-include a repeater the
  codeplug-wide filter excluded. Every consumer that matches repeaters against a
  `GeoZoneSpec` (capacity checks, size splits, country splits) goes through
  `_repeaters_in_geo_zone()`, so this applies uniformly without a separate check in each one.
- **Hotspot zones** (`*`) - explicit `hotspot_zones:` entries, matched by callsign against
  live BrandMeister hotspot devices, never mixed with shared-repeater zones.
- **Business radio zone** (`/BETRIEBSFUNK`) - opt-in (`business_radio: {enabled,
  frequencies}`, global with a per-codeplug override). `business_radio.py` holds the known
  frequencies of `data/betriebsfunk-de.yaml` (VVnömL) plus marine VHF; a config row refers to
  one by id, so the catalog decides frequency, bandwidth and ERP (`resolve_rows()`).
  `codeplug._build_business_radio_zone()` builds it with the license-free zones; its channels
  carry `business_radio=True`, which `GeneratedZone.scan_members()` drops for every scan-list
  writer (DECISIONS #617, #624, #625). `max_power_w` (allowed watts at the radio, from the ERP)
  picks the channel's level in `low_power_step()`, as for PMR446/LPD433 (#707, #711). GUI: `BusinessRadioEditor`.
  Every writer asks `channel_power_level()` for a channel's level: the codeplug's `tx_power`
  out of the model's `power_levels` (default the highest), capped for non-amateur channels (#719).
  `tx_power.py` holds this, the `PowerLevel` type (watts per band) and the automatic choice:
  with `tx_power: auto`, `cpgen.assemble_codeplug()` calls `assign_automatic_levels()` after the
  zones are final; it writes `GeneratedChannel.automatic_power_level` (#720). The live preview
  does not calculate it.
- **License-free zones** (`_`) - fixed, non-amateur channel plans (PMR446/
  Freenet/LPD433; marine moved into business radio), not derived from any repeater data at all. Their individual PMR446,
  Freenet and LPD433 scan lists can additionally be summarized in one named-after-sources
  scan list; only the individually selected lists contribute to that summary. Every one of
  these ScanList.CSV names includes its member count, while the editor warns using the
  selected AnyTone model's per-list capacity.
- **CALL/APRS zone** (`.`) - always present: the calling and APRS frequencies of the
  codeplug's band plan (FM calling, and digital-voice calling as one DMR, C4FM, P25 and NXDN
  channel per band, `dv_call_plan()`, each where the radio, the codeplug's
  own mode switches (`RadioFoundryModel.optional_modes`) and the mode filter allow it) (`bandplan.py`: callsign -> country -> ITU region, country values
  over region values, config `bandplans:` over both; a value unknown there is left out with
  a warning); the calling channels are also appended to
  every geo-zone regardless of what matched geographically. Exception: a model with
  `call_aprs_zone = False` (VR-N76, only 6 zones) leaves this zone out while geo/DOK/
  Distrikt zones exist; they carry the calling channels, and APRS is slot 32 of every zone.
- **Zone content** - every geo/OV/Distrikt zone has a content setting
  (`codeplug.ZONE_CONTENTS`): repeaters plus calling/OV channels in one zone, in two zones
  (the second is prefixed `.`), repeaters only, or calling/OV only. Config
  `geo_zone_contents`/`dok_zone_contents`/`dok_distrikt_zone_contents` (name -> value)
  globally and per codeplug; `config.py` passes the global ones on as `global_*`, and
  `resolve_zone_content()` picks the codeplug's value, else the global one, unless the
  model declares another `zone_content_default` (VR-N76: `separate`). Geo zones run
  `_build_geo_zones()` once per part (repeater pool without OV channels / OV pool with the
  calling channels); OV/Distrikt groups are split before packing
  (`_split_groups_by_content()`). The GUI's `ZoneContentEditor` follows the roaming
  selection's ownership: the global tab has its own, each codeplug has its own next to the
  zones override - shown and saved only while that codeplug has its own zone set
  ("Eigene Zonen-Einstellung"); otherwise roaming and content come from global (#486).
- **Compact device names** (`compact_names`, VR-N76): `vgc.Vgc.build_codeplug()` writes its
  files from a copy whose zones come from `codeplug.compact_zones()` - no marker in front,
  R/S at the end of a split zone's halves, shortened in the middle from
  `GeneratedZone.full_name`. `codeplug.zones` keeps its markers, which statistics, map and
  limit advice read. OV/calling channel names are compact from the start
  (`_simplex_channel_name()`, 2m: last three frequency digits at the end).
- **OV/Distrikt zones** (`-`) - two independent, per-item-selectable kinds, both from
  `DARC-DOK.yaml` (all 982 German DARC "Ortsverbände" across 24 "Distrikte", not just the
  ~96 Ortsverbände with a documented round-table frequency - see `ov_frequenzen.py`'s
  `OvSite`/`OvChannelSpec` split below), both empty (no zones) by default: `dok_zones` (a
  list of selected DOK codes) picks which Ortsverbände get their own zone; `dok_distrikt_zones`
  (a list of selected Distrikt names) picks which Distrikte do. Real repeater channels from
  `country_channels` (excludes hotspot/license-free/OV-frequency/CALL-APRS channels, the
  same pool country/prefix zones themselves draw from) are narrowed to `channel.repeater.country
  == "Germany"` AND `_repeater_in_germany(lat, lon)` FIRST - DARC Ortsverbände/Distrikte are
  a Germany-only administrative concept, so a repeater from any other configured country
  (e.g. Italy, Luxembourg) must never be a candidate here, no matter how close it happens to
  be; the geographic check additionally catches a repeater a data source itself
  misattributes to "Germany" despite its real coordinate being across the border (observed
  with real data: Austrian OE7-prefix repeaters returned as part of Germany's own
  `build_country_repeaters()` result) - `repeater.country` alone can't catch that, since
  `build_country_repeaters()` FORCES it to the queried country regardless of the source's
  own location data. `_repeater_in_germany()` tests the coordinate against the same
  `_germany_multipolygon()` border polygon `_clip_to_germany()` clips every Ortsverband's own
  cell to, so membership and drawn shape stay geometrically consistent - then assigned to
  their nearest Ortsverband ONLY, by the standard nearest-site definition of a Voronoi cell
  (`_assign_nearest_site()`, great-circle distance via `_haversine_km()`, still with no "too
  far away" cutoff among that Germany-only candidate pool, computed once in
  `_dok_group_data()` over EVERY known Ortsverband regardless of selection - membership needs
  every neighboring site to be geometrically correct; with `dok_neighbor_degree` n > 0 (default 1, `codeplug.DEFAULT_DOK_NEIGHBOR_DEGREE`) a DOK
  zone is the union of its own and its neighbours' groups and cells up to n steps -
  `codeplug.dok_zone_members()` over the precomputed graph of `dok_neighbors.py` /
  `data/dok-neighbors.json`, shared by zone build, coverage polygons and background plan
  units, #529; OVs at one point and OVs without an area share a host's cell and channels,
  `codeplug.dok_cell_hosts()`, positions from `dok_geocode.py`, #533), plus, per Ortsverband, its own OV
  round-table channel if it has one (`_build_ov_channels()`'s own `OvChannelSpec`-derived
  channels, folded in by DOK), plus the same always-added band-plan FM calling
  channels a geo-zone already gets regardless of what matched geographically (see the module
  docstring above) - `_zones_from_groups()`'s own `call_channels` parameter, reserved for in
  its packing/single-zone capacity math the same way `_build_geo_zones()` already reserves
  for them. A Distrikt zone is NOT a second, separate Voronoi
  tessellation - it is the UNION of every one of that Distrikt's own Ortsverbände's
  already-computed groups (`_build_dok_distrikt_zones()`), covering the Distrikt's full
  administrative membership regardless of which individual Ortsverbände are themselves in
  `dok_zones`. Checking/unchecking a box only decides whether a given group is actually
  emitted as a zone at all, via `_zones_from_groups()`'s own `selected_keys` gate - it never
  changes who's nearest whom. Both zone kinds can freely overlap with each other, a
  repeater's own country/prefix zone, and any geo-zone it also matches - a repeater can
  belong to its nearest Ortsverband's zone AND that Ortsverband's Distrikt's zone AND a
  geo-zone all at once. The zones' real geometric map shapes (a single polygon for an OV
  zone, a multi-polygon union of its member OVs' own polygons for a Distrikt zone) are a
  separate computation - see "OV/Distrikt-Voronoi map rendering" below. An OV channel not
  folded into any selected OV/Distrikt zone and not covered by a geo-zone either is dropped
  entirely - see `generate_zones()`'s own orphan-channel check. A selected Ortsverband with
  zero real member channels and no round-table channel of its own gets no real zone here
  either (nothing for a device to show) - but see `_add_empty_dok_zone_map_entries()` below,
  which still makes it appear, empty, on the map. An OV or Distrikt zone individually
  selected in "roaming_dok_zones"/"roaming_distrikt_zones" (config_gui.py's
  RoamingZonesEditor) is additionally flagged `GeneratedZone.roaming_zone=True`, so
  `_build_roaming()` automatically also builds it a RoamingZone.CSV entry from its own
  BrandMeister-networked members, exactly like a geo-zone's own "roaming_zone" flag already
  does - no OV/Distrikt-specific logic in `_build_roaming()` itself, the existing generic
  per-zone flag check covers it. A completely independent selection,
  "gps_roaming_dok_zones"/"gps_roaming_distrikt_zones", similarly flags
  `GeneratedZone.gps_roaming_zone=True` for AnyTone's separate "GPS Ranging"/GPS Roaming
  feature (`_build_gps_roaming_zones()`, `Codeplug.gps_roaming_zones`/GPSRoaming.CSV) - a
  GPS-position-triggered auto-zone-activation, unrelated to DMR frequency-roaming despite
  the name, gated on its own `gps_roaming_circle` (center/radius, computed once per zone by
  whichever builder created it and shared across a capacity-split zone's own chunks so only
  one GPS Roaming entry - never a duplicate per chunk - is ever built for it). A zone can be
  flagged for DMR roaming, GPS roaming, both, or neither, independently; this GPS-Roaming
  selection is also available for a geo-zone via "gps_roaming_zone_names", the same way
  "roaming_zone_names" already activates DMR roaming for one. Since a DMR-roaming Distrikt zone's derived roaming zone almost
  always shares its Distrikt's own exact name (no country-split ever happens for a
  Germany-only Distrikt), `config_gui.py`'s own map checkbox for the two is disambiguated by
  `(name, _zone_kind(zone))`, not name alone - see "OV/Distrikt-Voronoi map rendering"
  below. An oversized Distrikt is split geographically first
  (`_split_distrikt_geographically()`, #527: halves along its main extent at the channel
  median, else quarters by the diagonals; compass suffixes in the active language via `i18n.compass_letters()` (#528), each piece with its
  own clipped outline, label anchor and GPS Roaming circle), then by mode/network
  (`_split_oversized_distrikt_group()`). Neither a Distrikt nor an OV zone (core OV plus
  its neighbours up to `dok_neighbor_degree`) is ever chunked by callsign prefix:
  `_zones_from_groups()`'s `allow_split=False` (passed by both `_build_dok_distrikt_zones()`
  and, since #555, `_build_dok_voronoi_zones()`) keeps an oversized one whole. Since #596
  `_cut_full_area_zones()` then cuts it to `max_channels_per_zone` (see "Cutting full
  zones" below); only what is still over the limit after that (calling and OV channels
  alone) makes `cpgen._check_device_limits()` refuse the codeplug.

`ov_frequenzen.py` loads `DARC-DOK.yaml`'s nested schema (`ortsverbaende: [{DOK, Distrikt,
status, Ortsverband, locator, frequenzen: [{band, typ, frequenz_mhz}, ...]}, ...]`,
replacing the old flat `ovfrequenzen.yaml`'s `2m_Frequenz`/`70cm_Frequenz`/`23cm_Frequenz`
columns) into two separate lists: `OvSite` (dok, ortsverband, distrikt - every
`status: aktiv` entry, 982 of them, used purely as a Voronoi-tessellation site, at both the
OV and Distrikt level) and `OvChannelSpec` (dok, ortsverband, band, frequency - only entries
with a `typ: trefffrequenz` frequency in a known band, ~96 of them, used to actually
generate round-table channels). Each entry's own `locator` field (a Maidenhead grid
locator, e.g. `"JN47oq"`) is converted straight to latitude/longitude by
`maidenhead_to_latlon()` inside `load()` itself - a pure, local, no-network computation, so
neither `ov_frequenzen.py` nor `cpgen.py`'s `_load_ov_data()` (a thin existence-check
wrapper around `load()` now) ever geocodes an Ortsverband's city through a live API, unlike
earlier revisions of this file. An entry with no `locator`, or an unparseable one, keeps
`latitude`/`longitude` at `None` - every downstream Voronoi/geo computation already treats
that as "no site here" and simply excludes it, satisfying "wenn keine Koordinaten in der
Datei sind, dann lässt man die Zone weg" without any extra code.
`codeplug.generate_zones()` takes both lists as separate `ov_sites`/`ov_channels`
parameters, alongside the `dok_zones`/`dok_distrikt_zones` selection lists. `config_gui.py`'s
`DokZonesEditor` has one "Zone erzeugen" checkbox per Distrikt (24 of them, from
`ov_frequenzen.all_distrikte()`, feeding `dok_distrikt_zones`) plus one small checkbox per
individual Ortsverband of that Distrikt (feeding `dok_zones`) - both additive, not
exclusive; a Distrikt's own OVs can be selected individually, all at once, or not at all,
independently of whether the Distrikt zone itself is generated. Two bulk-toggle button
rows sit above the grid: "Alle Distrikte an/aus" (every "Zone erzeugen" box at once) and
"Alle DOKs aus" only - no matching global "an" button, since turning on every Ortsverband
of every Distrikt at once would always generate all 982 of their own zones, never a
sensible bulk action. Each Distrikt's own row additionally has a "DOKs an"/"DOKs aus"
button pair, scoped to just that Distrikt's own individual OV checkboxes. Two map-based
pickers (`DokMapPickerDialog`/`DistriktMapPickerDialog`, both QWebEngineView/Leaflet,
degrading to a plain unavailability label without PySide6-Addons) offer the same two
selections by clicking a real territory instead of a checkbox: every Ortsverband's own
Voronoi cell (`codeplug._dok_group_data()`'s `cell_by_dok`, computed once over every known
site regardless of selection) toggles that one OV's own checkbox; every Distrikt's own
merged territory (`codeplug._merge_distrikt_cells()`, the same union-of-member-cells shape
its own zone ends up with - possibly more than one polygon for a genuinely disconnected
Distrikt) toggles that Distrikt's own "Zone erzeugen" checkbox. Neither picker duplicates
DokZonesEditor's own selection state - clicking a polygon flips the real checkbox
directly, so `changed`/`selected_doks()`/`selected_distrikte()` all stay authoritative.
Distrikt/DOK names come from `ov_frequenzen.load()` directly - a local file read, no
geocoding needed just to list names - cached process-wide via `_cached_ov_sites()` since
several `ZonesEditor` instances (global tab + one per per-codeplug override) would
otherwise re-parse the same ~7500-line file each.

## Cutting full zones

A geo, OV or Distrikt zone over the device's `max_channels_per_zone` loses repeaters as the
zone setting `cut_full_zones_by` says (#596). `"coverage"` (default): `cpgen` passes
`generate_zones()` a `zone_ranking` callback, which calls
`radiohorizon_zones.coverage_shares()` for that one zone - every repeater of the zone
against the zone's fixed H3-8 support cells, with the selection's own grid, plans and
path losses (`_ZoneLinkGrid`, #604; cells gate 2 excludes count as not reached, missing
links in one Rust run), giving each repeater its coverage share (cells reaching it at the
zone's minimum quality) and the mean quality over those, cached under
`radiohorizon-zone-shares/`: one file per zone and stations, a share per repeater, so a
later cut pass with fewer repeaters computes none again. For a DOK or Distrikt zone whose OV cells are all in the
shipped list with counts, the shares are summed from those counts instead (#605). A cut
records the channels it took out (`GeneratedZone.dropped_channels` /
`scan_dropped_channels`); `map_zone_details()` passes them to the zone list's tooltip.
Scan and roaming lists over the member limit are cut by the same rule (`_cut_member_list()`,
after the zone's own cut; `roaming_dropped_channels` for the tooltip).
`codeplug._cut_to_fit()` keeps the best repeaters (share, then mean, then distance) while
they fit; a repeater's channels go together, calling and OV round-table channels always
stay. Without Radio Horizon, or under `cached_only()` with nothing cached, the ranking is
None and the cut goes by distance (OV site, or the geo zone's points). `"distance"`: the
behaviour below, unchanged for geo zones; a DOK/Distrikt zone is cut from its OV site. Each
cut is a `GeoZoneAdjustment` (log, map note); a dropped repeater loses its channel only if
no other zone keeps it (`geo_zone_dropped_repeater_ids`).

## Geo-zone capacity handling

With `cut_full_zones_by: distance` (with `"coverage"`, the coverage cut above replaces the
single-point truncation and catches a route piece still too big after the split):

Only a real, >=2-point `"waypoints"` ROUTE gets auto-shrunk to fit `max_channels_per_zone`
(`codeplug._resolve_oversized_geo_zone()`): split into 2, 3, 4, ... contiguous pieces
(interpolating new points where a cut falls mid-leg) until every piece fits or splitting
stops helping, radius-shrink in 5&nbsp;km steps as a fallback if splitting doesn't (or can't)
help, and - if neither works - generate it oversized anyway with a warning. The resulting
adjustment is reported (`Codeplug.geo_zone_adjustments`) and, for a codeplug-local zone
override (never a shared global one), written back into `cpgen-config.yaml` so the next run
starts from a value already known to fit.

A single-point zone (`"area"`, or a 1-point `"waypoints"` entry - a genuine center point)
NEVER auto-shrinks its own radius: an oversized one hard-aborts generation
(`codeplug.GeoZoneCapacityError`, caught in `cpgen.build_codeplug_channels()` the same way as
an invalid config) unless its own `sort_by_distance` is on, in which case the farthest
channels (by distance to that one point) are truncated off instead, down to
`max_channels_per_zone`. `fixed_station: true` (one point; DECISIONS #717) implies
`sort_by_distance` and is meant to be cut: always by distance whatever `cut_full_zones_by`
says, without Radio Horizon additions (`config.zone_coverage_quality()` returns None), and
checked before the cut against the frequency rules of the one country the point lies in
(`cpgen._locate_fixed_stations()`). Its `GeoZoneAdjustment` carries the radius really reached,
which the maps draw. A `roaming_zone: true` piece's own roaming-eligible (BrandMeister
DMR) subset gets the identical treatment against whichever of AnyTone's
`max_roaming_channels_per_zone`/Hytera's `max_channels_per_roaming_zone` applies - but
truncating there only narrows `GeneratedZone.roaming_channels` (which channels count as
roaming members), never removes anything from the zone itself. A repeater a center-point
zone's own truncation drops loses its channel entirely only if no OTHER zone anywhere in the
final codeplug (country zone, hotspot zone, another geo-zone, ...) still references it -
checked once, globally, at the very end of `Codeplug.generate_zones()`.

**`split_by_country: true`** (only meaningful for `mode: waypoints`) reorders the above:
country comes first, size second - `codeplug._resolve_geo_zone_by_country()` splits the
route's matched repeaters by `Repeater.country` *before* any size check, and only applies
size-based splitting (route-chunking along the original route via
`_project_distance_along_route()`/`_split_sorted_into_chunks()`, not
`_split_waypoints_into()` - a country's own repeater subset isn't a new geometric spec)
*within* a country that's still oversized on its own. Area and single-point zones ignore
this option; see the final safety split below for whether they (or a waypoints zone) ever
get separated by country at all.
Bypasses the normal geometric re-match every other piece goes through (`_repeaters_in_geo_zone()`
per sub-spec) - a country isn't expressible as geometry, so `_resolve_geo_zone_by_country()`
returns already-matched (spec, channels) pairs directly instead of bare specs.

### CEPT frequency legality and the final country split

Every geo-zone piece (from every path above, plus every `split_by_country` piece - the two
are independent axes and can combine) goes through one more, uniform step in
`_build_geo_zones()`'s Phase 2, right before its `GeneratedZone`(s) are actually built:

- **Legality filter** (`cept_frequencies.frequency_allowed()`, fed by `cept-frequencies.yaml`
  - DARC's own compiled per-country CEPT allowed-frequency list, shipped and installed like
  `DARC-DOK.yaml`): a candidate channel is kept only if its `repeater.tx_frequency` (what the
  RADIO transmits on - the repeater's own RX/input, since that's the frequency that matters
  for wherever the *operator* happens to be standing, not wherever the repeater itself sits)
  is permitted, under at least one CEPT licence class, in *every* country the piece's
  unfiltered match covers - not just the channel's own repeater's home country. A dropped
  channel fires a `warnings.warn()` naming the zone, the offending country, and the
  frequency. This is unconditional (no config option disables it) and scoped to geo-zones
  only - country/prefix zones are already single-country by construction.
- **Final country split** (`GeoZoneSpec.final_country_split`, default `false`): whether a
  piece whose (legality-filtered) channels still span more than one country gets emitted as
  one `GeneratedZone` per country (e.g. `"+ALPINE DL"`/`"+ALPINE OE"`, name-suffixed with
  `country_prefix()`) or as a single combined zone with no country suffix. Applies to every
  mode (`area`/single-point/`waypoints` alike) - unlike `split_by_country` above, which only
  reorders *when* a waypoints route's own country split happens. This split used to be
  unconditional (the whole reason it existed at all: different countries permit different
  frequency ranges on the same band, e.g. Sweden's 70cm allocation, 432-438 MHz, is narrower
  than Germany's 430-440 MHz) - now that the legality filter above already removes anything
  actually illegal from a merged zone's own selection, the default is a single merged zone;
  a user sets `final_country_split: true` per zone to opt back into the old, always-split
  shape instead.
  Never affects how `_build_roaming()` and `anytone._split_scan_list_zone_by_country()` split a
  zone's derived `RoamingZone.CSV`/`ScanList.CSV` entries: both ask `country_suffixes()`, which
  splits only where an input is not allowed in all the countries (DECISIONS #713). See DECISIONS.md for why this reuses the same repeater-derived "which countries does
  this piece cover" notion the split itself already used, rather than a real country-border
  geometry check, and why the option defaults to keeping the split on.

## Opt-in Hytera/AnyTone scan-list selection

A geo-zone or an OV/Distrikt zone (both a selected per-Ortsverband Voronoi zone and a
selected per-Distrikt Voronoi zone) becomes a device scan list (AnyTone's `ScanList.CSV`, or
Hytera's own CPSProgrammer-format `ScanList.csv`) only when individually selected via
`"scan_zone_names"`/`"scan_dok_zones"`/`"scan_distrikt_zones"` (`Codeplug.generate_zones()`,
`config_gui.py`'s `RoamingZonesEditor` "... Scanlist aktivieren" checklists) - [OpenGD77](https://www.opengd77.com) has
no scan-list concept at all, so these three parameters are simply ignored for it.

This started Hytera-only ("Im Hytera-CPS die Scanlisten behandeln wir wie Roam-Lists") and
was later generalized to AnyTone the same way ("anytone-scanlists analog zum hytera bauen"),
which retired AnyTone's own earlier automatic, fit-based determination
(`codeplug._determine_geo_zone_scan_lists()`/`_fits_scan_list()` - every geo-/OV-zone that
happened to fit `max_scan_list_channels` became an automatic scan list) entirely, since it
had become unreachable for every real manufacturer once AnyTone adopted the opt-in
mechanism too - both functions were deleted rather than left dead.

An oversized selection is cut (analog/FM channels only) to fit `max_scan_list_channels` by
the same rule as a full zone - coverage share, then distance (`codeplug._cut_scan_list()`,
DECISIONS #600) - instead of the whole zone simply not becoming one - same "wie bei DMR-Roamingzonen" treatment an
oversized DMR-roaming selection already gets (see `GeneratedZone.roaming_channels`) - the
truncated membership is stored on `GeneratedZone.scan_channels`, consumed by
`anytone.build_scan_list_rows()`/`cpsprogrammer.scan_zones()` in place of re-deriving it from
`zone.channels`. Scan lists are explicitly allowed to overlap: the same channel can be a
genuine member of several `ScanList.CSV` rows at once (e.g. a geo-zone and a DOK Voronoi zone
both covering the same repeater, both individually selected) - there used to be a whole
set-containment computation here specifically to avoid that (disjoint/properly-nested/
tied-then-random-pick rules, since AnyTone's own scan lists previously had to be
non-overlapping by construction), removed entirely, explicitly requested.

AnyTone's `Channel.CSV` still needs exactly one answer for each channel's own single "Scan
List" field, though - unlike Hytera's `ScanList.csv`, which lists a scan list's own members
by name per row and so has no per-channel constraint to resolve at all.
`Codeplug.duplicate_multi_scan_list_channels()` (called from `anytone.Anytone.build_codeplug()`
right before `build_channels()` renders `Channel.CSV`, the same shape as
`duplicate_multi_roaming_zone_channels()` already uses for Hytera's own `RoamList.csv` - both
share one private helper, `Codeplug._duplicate_shared_zone_channels()`) gives every scan list
beyond a channel's first its own physical channel copy, rather than picking one scan list
over another the way `anytone._resolve_channel_scan_lists()` used to (that function still
exists as a deterministic fallback for anything duplication doesn't already resolve, e.g. a
channel shared with the combined `extra_scan_lists` license-free entry).

A resulting scan-list zone's name gets a `$` prefix (before the usual `+`/`-`), and
`Codeplug.geo_zone_channels`/`Codeplug.geo_zone_scan_lists` expose the per-zone membership/
decision for `config_gui.py`'s own map preview (per-zone multi-select, thicker outline for
a scan-list geo-zone specifically - not yet extended to an OV zone's own map styling)
without it having to reverse-parse the final, sanitized zone name.

Only FM channels ever become a `ScanList.CSV` **member**, explicitly requested -
`anytone.build_scan_list_rows()` filters each zone's channels to `mode == "FM"` before
building its scan list (a DMR channel a scan-list zone also happens to cover, e.g. an OV
Voronoi zone whose real-repeater membership is never mode-filtered, is simply left out of
that zone's own scan list; that DMR channel's own `Channel.CSV` "Scan List" field then
correctly stays "None" if it has no other FM-covering candidate). A zone left with no FM
members at all this way produces no `ScanList.CSV` row for itself either. This mode filter
is separate from, and applied before, `_resolve_channel_scan_lists()`'s scan-list-count
concerns above - it never affects a zone's own `DMRZone.CSV`/`Channel.CSV` membership,
which still includes both FM and DMR channels as normal.

`max_scan_list_channels` above caps how many channels *one* scan list may hold, applied
directly as a truncation (see above) rather than as an eligibility filter now. The device's
own total scan-list *count* is a separate, independent limit (`max_scan_lists`), checked the
same way as every other real capacity limit in `cpgen._check_device_limits()` (see
"End-to-end pipeline" above) against `Codeplug.built_scan_lists` - the actual, final,
post-country-split scan-list shape `anytone.build_scan_list_rows()` produces.

## Recent BrandMeister contacts

`cpgen._collect_geo_zone_static_talkgroups()` builds the pinned-TG set for every geo-zone
with `read_static_talkgroups: true` from two sources per repeater: its current static
assignments and every `DestinationID` in its available Last Heard records whose `Start` is
no older than 90 days and that is a talkgroup (`brandmeister.HeardTalkgroups`: not the target
of a private call, such as the 9990 echo test). The existing catalog/RadioID/numeric fallback then names the union.

After final geo-zone membership is known, `cpgen._collect_geo_zone_heard_contacts()` handles
each geo-zone with `collect_heard_contacts: true`. It asks BrandMeister's Socket.IO `/lh`
service for the latest 200 `searchHouse` matches separately for every zone repeater
(`ContextID`). Those results discover every talkgroup dynamically active there during the
90-day period. It then queries every discovered TG and every distinct statically configured
TG separately (`DestinationID`), which also includes users of those TGs heard through
other repeaters. The separate finite windows are unioned, filtered to at most 90 days,
deduplicated by `SourceID`, and resolved through radioid.net. Only registered users become
contacts, named `CALLSIGN Firstname`; the normal device contact-capacity check still applies.
Last Heard results are stored as one immutable snapshot per local calendar day and query
(repeater `ContextID` or talkgroup `DestinationID`). A query runs live at most once that
day. Snapshots older than 90 days are pruned, and generation consumes the deduplicated union
of all retained snapshots instead of only the latest finite 200-row response. Cache
Management can delete one day's snapshots, all snapshots for one repeater, or all Last Heard
snapshots; deleting today's snapshot explicitly permits another live query that day.
In the GUI process, while the background planner is enabled and not paused
(`source_cache.set_background_refresh()`), a snapshot up to 7 days old counts as current, as do
static talkgroups and DMR IDs up to 7 days past their cache age (`refresh_grace_days()`). The
planner's own process, the CLI and the MCP server have no such grace, so the planner fetches
what is due. Entries a build used past their due date are noted (`source_cache.note_overdue()`)
and passed to the next plan, whose first step fetches them in a thread of its own
(`radiohorizon_background._fetch_overdue()`, 1 s between requests). Deleting snapshots also clears its "done today" list
(`forget_last_heard_done()`) and replans.

The planner's status key `data` (`DATA_FETCHING`/`DATA_DONE`/`DATA_FAILED`) covers this fetching
alone; it is complete before the All-DOK pass starts. `config_gui._background_outstanding()` turns
it and `_BackgroundGenerator.settled()` into the one answer to "is there still work for the next
build", used by the status bar hint and by `MainWindow.closeEvent()`. With "finish minimized"
(`_quit_when_done`) the window plans from the saved file without the All-DOK pass, ignores form
edits and closes itself from the toolbar timer.

## Roaming zones

`codeplug.is_roaming_channel()` is the single manufacturer-independent eligibility rule:
only a generated DMR channel whose concrete network is `BrandMeister` may contribute to
frequency roaming. AnyTone's deduplicated RoamingChannel/GeneratedRoamingZone builder and
Hytera's normal-channel RoamList renderer both call it. Thus DMR+, other digital networks,
and FM remain available in ordinary zones but cannot enter roaming output merely because a
merged multi-network repeater record also mentions BrandMeister.

`codeplug._build_roaming()` splits a `roaming_zone: true` zone's repeaters by country *first*
(unlike the geo-zone-level split above, which normally goes size-then-country instead - see
"Geo-zone capacity handling"), but only where needed: `country_suffixes()` keeps countries
together when every input is CEPT-allowed in each of them and the list fits the radio, because
AnyTone could otherwise select a frequency not licensed where the radio is. A country without
CEPT data stays apart. Each resulting `GeneratedRoamingZone` gets its countries' prefixes
suffixed onto its name (`"~ALPINE DL"`, `"~ALPINE DL+F"`, three or more `"~ALPINE DL+"`). In practice this second step rarely needs
to go any further - there are far fewer BrandMeister-networked repeaters than the total, so a
country's own roaming-eligible share is usually already well under
`max_roaming_channels_per_zone` even for a geo-zone whose full (all-mode) channel count
needed splitting.

A group still over `model.max_roaming_channels_per_zone` afterward is further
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

Hytera has no AnyTone-style deduplicated RoamingChannel table at all - its RoamList.csv
references a `roaming_zone: true` zone's own regular member channels directly
(`cpsprogrammer.build_roam_rows_from_zones()`), so one `GeneratedChannel` can only ever carry
a single Roam List membership. The same channel object CAN legitimately end up shared (by
reference) across several `roaming_zone: true` zones at once - two overlapping geo-zones, or
a geo-zone and an OV/Distrikt zone both covering the same repeater, both roaming-flagged -
which would otherwise be ambiguous on the real device. `Codeplug.
duplicate_multi_roaming_zone_channels(model)`, called by `Hytera.build_codeplug()` right
before `build_files()` renders RoamList.csv, resolves this: the first such zone (by
`codeplug.zones` order) keeps the original channel object, every additional one gets its own
`dataclasses.replace()` copy swapped into just that zone's own `channels`/`roaming_channels`
list (any other, non-roaming zone still referencing the original is untouched), with
`_dedupe_channel_names()` assigning the copy its own name. The extra copies simply grow
`codeplug.channels`; no separate error type is needed for an over-capacity result -
`cpgen._check_device_limits()`'s existing "total channels > model.max_channels" check already
refuses generation with a clear message.

A simplex repeater (rx_frequency == tx_frequency) can never actually roam on Hytera, confirmed
live: CPS's own "IP Multi-site Connect" checkbox - what Hytera's roaming depends on entirely -
cannot be enabled on one at all, and its Roam List editor then refuses to even list such a
channel in its own "Available" pool, breaking the live membership sync outright.
`codeplug._channel_supports_frequency_roaming(channel, model)` is `is_roaming_channel()` plus
this one extra check, gated via `getattr(model, "max_channels_per_roaming_zone", None)` (unique
to `HyteraModel`, so AnyTone's own roaming - a different, non-IP-Multi-site-Connect mechanism -
is unaffected). Used both in `_build_geo_zones()`'s own `roaming_eligible` computation (so a
truncated single-point zone's distance-based top-N cutoff skips a simplex repeater and lets the
next-farther eligible one fill its slot instead) and inline in `cpsprogrammer.
build_roam_rows_from_zones()`'s own `is_roaming_channel()` fallback filter (the untruncated
case). Either way the excluded repeater keeps its completely normal, non-roaming zone channel.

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
  beacon; [OpenGD77](https://www.opengd77.com)'s own `APRS.csv` beacon-profile row is skipped the same way
  (`build_aprs_rows()`) - even though every [OpenGD77](https://www.opengd77.com) channel's own per-channel `"APRS"`
  column now defaults to the "APRS 2M" channel's own name (see
  `opengd77._default_aprs_channel_name()`), not a hardcoded `"None"` any more, skipping the
  APRS.csv row itself still means an SWL codeplug's `APRS.csv` doesn't carry a
  plausible-looking but meaningless callsign/SSID row. [OpenGD77](https://www.opengd77.com)'s Channels.csv
  `"APRS"`/`"Latitude"`/`"Longitude"` columns (`CHANNELS_CSV_GPS_COLUMNS`) are always
  written now - there is no config option gating them any more - and `_default_aprs_channel_name()`
  looks up "APRS 2M" (`bandplan.APRS_LABELS["2m"]`, the band plan's 2 m APRS entry in the
  CALL/APRS zone) by `repeater.callsign` (stable across name truncation/dedup, unlike `.name`) once per
  `build_channels()` call and threads it through as every OTHER channel's own "APRS" default
  too - falling back to `"None"` only if 2m itself is unsupported by the device (no such
  channel exists at all then). `"Latitude"`/`"Longitude"` stay `"0"` for every channel,
  same as APRS.csv's own single config row - GPS-tracked, not a fixed position.
- **Real callsign, no DMR ID registered, no `dmr_id:` override**: `dmr_id` is set to `"0"`
  too (so `anytone.resolved_dmr_id()` doesn't hard-error), but only DMR-mode channels become
  `listen_only` - a missing DMR ID doesn't stop analog/FM transmission. A message is printed
  (not raised) pointing at <https://radioid.net/register> - this is a recoverable, expected
  situation, not a device-capacity problem.

`GeneratedChannel.listen_only` (AnyTone `"PTT Prohibit"`/[OpenGD77](https://www.opengd77.com) `"Rx Only"`) previously
only ever applied to a license-free zone's fixed analog channels
(`_build_license_free_zones()`) - `anytone._digital_channel()` never checked it at all,
since no DMR channel had ever needed it before this. It now does.

## Recommendations, change log and MCP server

The generation loop in `cpgen.main()` is split: `generation_context()` loads what every
codeplug of a run shares (sources, BrandMeister client and talkgroup catalog, OV data, CEPT
data) and `assemble_codeplug()` builds one codeplug up to its manufacturer files (raises
`AssemblyFailed` for a handled failure). `main()` adds the radius write-back, CPSProgrammer/
qdmr files, `_check_device_limits()`, the view snapshot, the generation diff
(`generation-diff.json` from the previous `view-snapshot.json`), PDF and file writing.

`codeplug_analysis.py` turns a built codeplug into data: `limit_usages()` (used/max per
device limit, the input of `_check_device_limits()`), `diagnose()` (violations, headroom,
load per zone kind from the name markers and DOK/Distrikt bookkeeping), `explain_repeater()`,
`generation_diff()`, and `zone_listing()` / `zone_detail()` (the MCP's list_zones/get_zone).
`zone_repeater_counts()` counts the repeaters per configured geo/DOK/Distrikt zone before
(`Codeplug.zone_candidates`) and after splitting and cutting, with their scan and roaming
eligibility; it is stored as `zone_repeaters` in the view snapshot, where the MCP's
zone_repeaters reads it (also for a refused codeplug) and simulates only when it is missing.
`device_models.py` is the one register of manufacturers and models for the GUI's selection and
the MCP's list_devices/get_device; `config_tools.set_device()` changes a codeplug's radio.
`config_tools.zone_options()` takes the settable `zones:` keys from
`Codeplug.generate_zones()`'s own signature (minus the arguments cpgen computes), so a new
zone option is reachable over MCP without a second list.

`config_tools.py` holds operations on the raw config mapping (secrets decrypted); each
returns a `ConfigChange` (new mapping, `i18n.message` summary, target block) and never
writes. A zone change goes into the codeplug's own `zones:` with expert mode on, else into
the global block (where generation reads it). `codeplug_advisor.Advisor` simulates a mapping
with `CpgenConfig.from_dict()` + `assemble_codeplug(live_extras=False)` under
`radiohorizon_zones.cached_only()` and builds fixes/expansions from it (DECISIONS #546, #549).

`config_store.py` is the single config writer (lock, hash check, `.bak`, atomic write) and
keeps the change log `<config>.changes.jsonl`. GUI side: `RecommendationsWidget` (tabs
"Empfehlungen"/"Platz nutzen" in `CodeplugViewerWidget`) shows jobs of the app-wide
`_RecommendationRunner`, which runs one `AdvisorWorker` at a time (`_LowPriorityThread`,
halts the Radio Horizon background) on a `MainWindow.collect()` snapshot, independent of any
window. `GenerationDialog` queues a "fix" job for every refused codeplug of the run before
it builds the viewer; a finished job is saved with `codeplug_advisor.save_advice()` as
`recommendations.yaml` in the codeplug folder, keyed by `advice_key()` (config without UI
fold state + the view snapshot's mtime/size), and a widget offers it again while the key
matches (DECISIONS #557). The widget applies through `MainWindow.apply_config_change()` (undo/redo stacks of
`collect()` states, `_populate()`, change-log entry; unsaved until the user saves).

`cpgen_mcp.py` is an stdio MCP server (mcp 2.x `MCPServer`) over the same functions, in file
mode: proposals are kept in memory with the file hash they were computed on and written by
`config_store.write_config(expected_sha256=...)`. Its guide topics are the `##` sections of
`docs/assistant.md`; `read_document` cuts README/FEATURES/QUICKSTART sections at runtime.
Packaged as the console executable `cpgen-mcp` beside `cpgen-cli`.

## Config model

`cpgen-config.yaml` has global sections (`zones:`, `contacts:`, `talkgroups:`, `generic:`,
`radiohorizon_device:`, `anytone:`, `opengd77:`, `aprs_talkgroups:`) and a `codeplugs:` list, each entry a
`{callsign, device_id, manufacturer, ...}` dict whose own same-named sub-blocks deep-merge
onto (dict fields) or replace (list fields) the matching global one - see
`config.CpgenConfig.codeplugs()`'s own docstring for the exact merge rules per field.
An enabled local `zones:` override writes every zone checkbox explicitly, so either state
overrides the corresponding global setting rather than an omitted `false` being interpreted
as inherited. The same "must be explicit or an omission reads as inherit" concern applies
to `zones:`' own list fields
(`geo_zones`/`hotspot_zones`/`dok_zones`/`dok_distrikt_zones`) too, since `_deep_merge()` only
replaces a key the override dict actually contains: an enabled local override always writes
all four, even as `[]`, via `ZonesEditor.values(include_empty_lists=True)` - otherwise a
deliberately emptied local list (e.g. "no geo-zones for this one codeplug") would silently
come back as the global list on the next load instead of staying empty. The global "Zonen"
tab's own call keeps the compact, omit-if-empty form (`values()` with no arguments) - there's
no parent to inherit from at that level, so omission and an explicit `[]` mean the same
thing. Generic text fields also preserve a deliberate clear as an explicit empty value.
`config_gui.py`'s `OverridableSection` widget is the GUI counterpart: Zones, Contacts,
Talkgroups, APRS-Talkgroups, Manual Channels and Generic settings use side-by-side
per-codeplug tabs; unchecked Contacts, Talkgroups, APRS-Talkgroups, and Manual Channels
display their inherited global values in a disabled form, unchecked Zones hide the editor
below "Zonen-Einstellung" entirely (DECISIONS #485), while checking reveals
the remembered local override (initialized from global values the first time it is
enabled). Normal and APRS talkgroups are separate global main-editor tabs, too. Manual
Channels' own effective (local-or-inherited) values additionally drive `ZonesEditor`'s
"Zone für alle manuellen Kanäle generieren" checkbox (both the global tab's and each
per-codeplug override's own instance): greyed out unless that section currently has at
least one manual channel to build a zone from (see `ManualChannelsEditor.changed`/
`ZonesEditor.set_manual_channels_available()`). [OpenGD77](https://www.opengd77.com) has no manufacturer-specific
settings block of its own any more (its one field, `include_gps_columns`, was removed - see
below) - only "Generic" is shared across both manufacturers now.

## GUI architecture (`config_gui.py`)

The look lives in `ui_theme.py`: colours by role with a light and a dark value,
`CardGroupBox`, `FormLayout`, notices and the accent button. `style_text()`/`style_notice()`
remember their widget and restyle it when the system theme changes; there is no application
style sheet (DECISIONS #683).

- Localization (`i18n.py`): German is the source language; `tr()` looks a German text up
  in `_CATALOG_EN` when English is active. Texts built from data and stored before they
  are shown - source-comparison conflicts and warnings (`ChannelConflict.description` +
  `params`), connectivity-check results - are `i18n.message()` templates rendered by
  `i18n.render()` in the reader's language, so the comparison cache is language-neutral
  and a correction mail can be rendered in the source's language (DECISIONS #479).
  Country names are English data keys (config, caches, sources); the GUI shows them via
  `i18n.country()` (German names in `country_names.py`) and turns typed names back into
  keys with `i18n.country_key()` (DECISIONS #480). APRS symbol descriptions are German
  source texts with the spec's English wording as catalog entry (#481).
- `MainWindow` hosts one tab per config section (General, Device Defaults, Zones (global),
  Contacts, Talkgroups, Manual Channels, Channel Comparison, Codeplugs) - no top status
  bar; `CodeplugStatusBar` now lives in `CodeplugViewerDialog` instead (see below).
- Embedded QtWebEngine maps in the global geo-zone editor and every per-codeplug channel
  panel are created by one shared `_LazyWebEngineHost` only when their containing widget is
  first shown. Hidden codeplug tabs therefore do not start Chromium renderer processes
  during `MainWindow` construction, and the selected map is deferred until the event loop
  has first painted the main window.
- The "Allgemein" tab (`GeneralTab` - callsign, output_dir, cache_dir,
  max_cache_age_days, request_timeout, the four data-source API credential blocks,
  expert_mode) saves together with whichever `cpgen-config.yaml` is open, like every other
  tab (`MainWindow.collect()`/`_populate()`) - a shared/portable config file this way always
  carries its own complete settings with it, and switching config files changes
  "Allgemein" right along with everything else. `cache_dir`'s own default is OS-specific
  (`config._default_cache_dir()` - a real `%APPDATA%\cpgen\cache` on Windows,
  `~/Library/Caches/cpgen` on macOS, unchanged `~/.cache/cpgen` elsewhere) rather than one
  hardcoded path for every platform.
- The four API token/key fields never show a value that's already stored - `set_values()`
  clears the edit field and shows a "🔒 ... hinterlegt" hint label instead
  (`GeneralTab._stored_secrets` holds the real value); `values()`'s own `_resolve_secret()`
  falls back to that stored value when the field is left empty, so an untouched field means
  "keep what's on disk", only actually typing something new overwrites it. `save_file()`
  calls `refresh_secret_fields()` again right after a successful save (with the just-saved
  data) so a freshly typed token doesn't linger visible in its own field afterward - it
  clears and the hint takes back over, same as if that same value had just been loaded
  from disk.
- Each live data-source module (`repeaterbook.py`/`repeatermapde.py`/`radioid.py`/
  `geoapi_world.py`/`brandmeister.py`) exports its own `check_connectivity(config) ->
  ("ok"|"skipped"|"error", message)` - a single small real request through that module's
  own normal public method (`force_refresh=True`), scaled down to the smallest genuinely
  real probe available (a tiny fixed country, one callsign lookup, one place-name geocode),
  never a bulk fetch and never a fabricated "ping" endpoint. `GeneralTab`'s own "Zugänge
  prüfen" panel (`ConnectivityCheckWorker`, a `_LowPriorityThread`) runs all five at once on
  a background thread and reports the results - repeaterbook.com/repeatermap.de stay
  optional as they always were (a missing token still just means "skipped", not an error);
  this panel only ever reports reachability, it never blocks or fails real generation over
  it. Runs ONLY on an explicit click of `connectivity_check_btn` (positioned above the
  table, inside the same `connectivity_box`) - never automatically (not on tab-show/
  startup, not on editing a token/User-Agent field) - so cpgen never makes a live request,
  and possibly trips repeaterbook.com's own shared rate-limit cooldown, without the user
  deliberately asking for one. Every request each
  module's own `_download()` builds includes the actual sent headers (`User-Agent` plus
  whichever token/key header that source uses, or - geoapi.world's own `api_key`, which
  travels as a `key` query parameter, not a header - the full set of query params) in ANY
  error it raises, not only an authentication failure - `check_connectivity()` relays that
  message verbatim, so an "✗ nicht erreichbar" row's tooltip shows exactly what was sent,
  the easiest way to spot a stale/mistyped token. These are real credential values in
  plaintext, shown because this is a local diagnostic panel the user themselves is
  reading - never logged or sent anywhere else.
- `config.USER_SETTINGS_PATH` (`~/.config/cpgen/cpgen-settings.yaml`, right next to
  `USER_CONFIG_PATH`) holds only the "Zuletzt geöffnet" recent-files list (capped at 20,
  most-recent-first, `MainWindow._add_recent_file()`) - loaded once per run
  (`_ensure_settings_loaded()`) and persisted immediately on every change, independent of
  the normal Save action. `is_dirty()`/`_confirm_discard_before_opening()` (the
  "Ungespeicherte Änderungen" prompt shown before opening a different file, a recent file,
  or a fresh default configuration) never consider it - opening or saving a file is never
  itself an "unsaved change".
- At startup, `MainWindow._most_recent_existing_file()` tries `self._recent_files` first
  (most-recent-first; skips an entry that's since been deleted/moved rather than stopping
  there) and reopens whichever file was actually open last, falling back to
  `USER_CONFIG_PATH` (a pre-existing install with no recent-files entry yet) and then to
  `NewCodeplugWizard` (a genuinely fresh install) - `USER_CONFIG_PATH` is no longer
  tried unconditionally regardless of what was actually last open.
- `NewCodeplugWizard` (`QWizard`/`QWizardPage`) replaces the old plain-callsign
  `QInputDialog` for a genuinely fresh install, and is also reachable any time via the
  Tools menu/toolbar ("🧭 Neuer Codeplug-Assistent") and the "+" button right of the codeplug tabs
  (`CodeplugsEditor.new_codeplug_requested`). Pages: an identity page
  (Gerätename/Rufzeichen/Hersteller/Modell - the same manufacturer→model-list lookup
  `CodeplugWidget._refresh_models()` uses, factored into a shared `_models_for_manufacturer()`
  so the two can't drift; without expert mode and with a codeplug already there, the
  callsign row is hidden and the first codeplug's callsign reused; plus mobile/handheld or fixed
  station), then for a fixed station `_WizardStationPage` (coordinates or locator, or
  `PositionMapPickerDialog`; one `fixed_station` geo-zone, global or, in expert mode, in the new
  codeplug's own zones - DECISIONS #717), otherwise - only for a fresh
  config - an optional Heimat-DOK page (a searchable combo over
  `_cached_ov_sites()`, with an explicit "kein DOK" choice - not the Leaflet
  `DokMapPickerDialog`, to avoid a hard `QtWebEngineWidgets` dependency for a single pick).
  Its Finish step has two modes, decided once at construction by whether
  `codeplugs_tab.tabs.count() == 0`: **fresh** (nothing configured yet) rebuilds a whole
  starter config via `build_default_cpgen_config()`, patched with the wizard's own
  identity/DOK answers, through the normal `_populate()` path; otherwise the wizard only
  *adds* one new codeplug entry (`CodeplugsEditor._add_tab()`) that uses the global zones,
  touching no other setting but a fixed station's zone (DECISIONS #489, #717). Either way, Finish calls
  `MainWindow._generate_codeplugs(only=...)` directly - that method's own existing
  is_dirty()/save-prompt and its `GenerationDialog`'s own auto-embedded post-run viewer
  already cover "anlegen, bauen, anzeigen" (create, build, show) with no separate calls
  needed. Cancelling the wizard at the fresh-install entry point falls back to the old
  plain callsign prompt (`_create_default_config()`) so cancelling still leaves a usable,
  if minimal, config.
- "Datei > Neue Konfiguration…" (`_new_config()`) asks for the file name first, then runs
  `NewCodeplugWizard(fresh=True, save_to=path)`: Finish replaces the whole config and saves
  it to that file before generating; cancelling either step keeps the loaded config.
- At startup, a
  missing `USER_CONFIG_PATH` no longer pre-fills the form from `cpgen-config.yaml.example` -
  `_create_default_config()` prompts for a callsign and populates
  `build_default_cpgen_config()`'s own opinionated single-country starter config instead
  (detected OS country via `_detect_os_country()`, every license-free zone/scan list on, one
  starter geo-zone around that country's own capital, no alphabetical country/prefix zones,
  a single `codeplugs:` entry the wizard above further tailors with its own answers when
  it's the one driving this) - the same callsign also becomes `general_tab.callsign_edit`'s
  own value, via the normal `_populate()` path. `_apply_startup_tab_selection()` then opens
  on "Codeplugs" once at least one country is configured, "Zonen (global)" otherwise -
  called once at real startup and again after every default-config creation.
  `_create_default_config()` leaves `MainWindow.current_path` at `None` (no filename yet)
  rather than pre-assigning `USER_CONFIG_PATH` - `save_file()`'s existing `current_path is
  None -> _save_as()` branch means a brand-new config's first Save behaves like "Speichern
  unter…", suggesting `cpgen-config-<callsign>.yaml` next to `USER_CONFIG_PATH` rather than
  deciding the location silently. The title bar always shows `current_path`'s own full path
  (or "Neue Konfiguration").
- The last-selected per-codeplug sub-tab (inside `CodeplugsEditor.tabs`, e.g. "DB9CR-HT1")
  is remembered by NAME (never index - a codeplug can be added/removed/reordered between
  sessions) in `WINDOW_STATE_PATH` (`"main_window/last_codeplug_tab"`, the same
  `QSettings`-backed INI `_save_window_geometry()` already uses), saved once from
  `closeEvent()`, and restored via the already-existing `CodeplugsEditor.show_codeplug(name)`
  the first time the "Codeplugs" top-level tab itself becomes active in a session
  (`MainWindow._on_main_tab_changed()` on `self._main_tabs.currentChanged`, guarded by a
  one-shot flag so a later deliberate switch during the same session is never overridden
  back).
- "Codeplugs generieren" (`MainWindow._generate_codeplugs()`) reads from `current_path`
  itself, not always `config.USER_CONFIG_PATH` - `cpgen.main()`'s own `config_path`
  parameter (default `None` = `USER_CONFIG_PATH`, so a plain CLI run is unaffected),
  threaded through `config.CpgenConfig.load(path)` and `config.load_raw_config()`/
  `save_raw_config(data, path)` (so a geo-zone radius auto-shrink write-back also lands in
  the same file). `GenerationWorker`/`GenerationDialog` pass it through from
  `self.current_path`, which `is_dirty()`'s own save-prompt guarantees is a real, just-saved
  path by the time generation starts (see above).
- Every live data-source module's own `user_agent()` calls `config.default_user_agent()`
  unless overridden: a single hardcoded literal, `config.DEFAULT_USER_AGENT` -
  `"cpgen-radio/1.0 (https://github.com/criede/cpgen-radio;db9cr@darc.de)"` - the same
  string for every installation and every version, not composed from `config.APP_VERSION`
  (`_detect_app_version()`'s git-describe/`_version.txt` detection still exists and is
  still correct, just no longer consumed by the User-Agent). The optional override
  (`CpgenConfig.user_agent_override`, "Allgemein" tab, Expert-Modus only) is one shared
  field covering all five sources, not a per-source setting.
- The four API tokens/keys `GeneralTab` saves (`repeaterbook`/`repeatermap`/`radioid`'s own
  `api_token`, `geoapi_world`'s `api_key`) are encrypted at rest (AES-256-GCM, a fixed key
  hardcoded in `secret_store.py` - NOT real secrecy against anyone with a copy of cpgen
  itself, see that module's own docstring for exactly what it does and doesn't protect
  against) whenever `cpgen-config.yaml` is written, and transparently decrypted whenever
  it's read - everywhere else in the app (`CpgenConfig` fields, GUI widgets, in-memory YAML
  dicts) sees plaintext. `config.encrypt_secret_fields()`/`decrypt_secret_fields()`
  (`config.SECRET_FIELD_PATHS` lists exactly which fields) are the only two functions that
  ever touch the encrypted form, called from all four disk read/write choke points
  (`config._read_yaml()`/`save_raw_config()`, `config_gui.py`'s own `load_yaml()`/
  `save_yaml()`). A config file saved before this existed still loads (a value without the
  `enc:v1:` prefix is legacy plaintext, passed through unchanged) and gets encrypted on its
  next save.
- Every codeplug's own live channel/map preview runs on a background `QThread`
  (`CodeplugChannelsWorker`, subclassing `_LowPriorityThread` - see AGENTS.md) so the UI
  never blocks on a live BrandMeister/RepeaterBook/geocoding fetch. It starts from the
  "🛰️ Kanäle berechnen" button, from a dependent picker that needs its real repeater
  callsigns, or when a codeplug's tab opens without any stored result
  (`show_or_build()`; opening the next tab stops an automatic build). Unsaved edits never
  start one: an earlier design polled a
  snapshot comparison every 2&nbsp;s and auto-restarted the fetch on any detected change,
  which made routine editing trigger a live BrandMeister/RepeaterBook/geocoding fetch (the
  same cost as a real generation run) on every relevant keystroke.
  A finished result is kept under `<cache_dir>/channel-preview/<sha256>.pickle`, keyed by
  the codeplug's own entry plus global settings (fold state stripped), the source-cache
  mtimes of its countries (`_country_source_fingerprint()`) and the program files' mtime;
  opening a codeplug tab shows a matching result (younger than `max_cache_age_days`)
  without computing - a file read, no fetch. `latest-<sha256>.json` beside it names each
  codeplug's newest result and its config digest: it is shown when the exact key misses
  (newer source data, program update). A shown result whose config digest no longer matches
  the current form (checked on show and when the mouse enters the panel - there is no
  config-changed signal) stays under a notice.
  `_BackgroundPreviews` fills this cache for every codeplug of the saved configuration, one
  at a time, beside the planner. Its `BackgroundChannelsWorker` uses
  cached coverage only (`cached_only()`) and stops for any foreground work.
- The Codeplugs tab bar has a context menu for cloning or deleting an entry. A clone is
  inserted directly after its source, copies its complete current in-memory settings, and
  receives the first free `device_id` of the form `<old-id>-2`, `<old-id>-3`, ... so its
  generated-output name cannot collide with the source.
- A newly-superseded worker (the user changed something else while one was still running)
  is never hard-killed - it's left running and its result discarded if stale by the time it
  reports back (a generation counter, `self._generation`, tags which result is still
  wanted). `QThread.terminate()` was tried first and caused a real, reproducible segfault.
- Right-clicking a geo-zone's point, radius, route, or hull opens the existing
  `GeoZoneDialog` through its owning `GeoZonesEditor`. Codeplug maps resolve the
  active local override or global editor at click time; split map payloads retain
  their source geo-zone name. Saved-artifact maps remain read-only. After editing, the
  map keeps the old channels until "Neu berechnen" or the background after saving.
- The map itself is a self-contained Leaflet.js HTML page (`_build_map_html()`) rendered in
  a `QWebEngineView` - no external Leaflet plugins, just plain markers/circles/polygons, since
  `QWebEngineView` doesn't reliably resolve `L.marker()`'s own default icon image.
- `CodeplugChannelsMapPanel`'s "Kanäle anzeigen"/"Kanalnamen anzeigen" filters are
  `MultiSelectFilterButton`s (a `QToolButton` + popup `QMenu` holding one `QWidgetAction`-
  wrapped checkable `QListWidget` - the standard Qt trick for a multiselect "dropdown",
  since a plain `QMenu`'s own `QAction`s would close the menu on every click), not
  single-choice combo boxes - any combination of `FILTER_GEO_ZONE`/`FILTER_ROAMING_ZONE`/
  `FILTER_OV`/`FILTER_CODEPLUG`/`FILTER_ALL` can be shown or labeled at once
  (`_channels_for_tiers()` unions whichever are checked). `FILTER_ROAMING_ZONE`/`FILTER_OV`
  are greyed out (via `set_option_enabled()`, which also force-unchecks them) whenever the
  current build has no shape of that kind at all, rather than removed from the list -
  `_update_filter_availability()`, called from `_on_built()`/`seed()`. `FILTER_OV` is also
  included in the default selection (alongside `FILTER_GEO_ZONE`) whenever it's available -
  explicitly requested; `FILTER_GEO_ZONE` alone remains the default otherwise. The panel
  itself starts with an entirely empty zone list and no shapes drawn (its "Kanäle
  berechnen" button shown bold) until a build/`seed()` has actually happened once for this
  codeplug - a superseded revision auto-populated the list from a faster, geo-zone-only-
  shapes preview (`GeoZoneShapesWorker`) as soon as the panel was first shown, which could
  look like a complete result before any real channel was ever computed; removed entirely
  in favor of a genuinely blank first-time state, explicitly requested.
  OV and Distrikt Voronoi zones draw on this same map, but - unlike a roaming zone - with
  their own real geometric shape rather than a synthetic hull: `codeplug._bounded_voronoi_cells()`
  computes the actual `scipy.spatial.Voronoi` tessellation over every `OvSite`'s geocoded
  location (projected into the same local-xy plane `_haversine_km()`'s siblings already
  use), clips each site's own unbounded-by-default region down to a padded bounding box via
  a pure-Python Sutherland-Hodgman `_clip_polygon()` (the standard "bounded Voronoi diagram"
  technique: four far points added before computing the diagram so every real site's region
  comes out bounded), further clips that down to actual German territory via
  `_clip_to_germany()` (shapely, `germany_border.POLYGONS` - the mainland plus every real
  island Natural Earth's 1:10m "Admin 0 - Countries" dataset resolves, public domain -
  explicitly requested: "die Ausdehnung der OVs und Distrikte auf deutsches Staatsgebiet
  beschränken"; `_clip_polygon()`'s own Sutherland-Hodgman algorithm can't do this itself,
  since it assumes a CONVEX clip shape and Germany's real border isn't one - degrades
  gracefully to the bounding-box-only shape if shapely isn't installed, or for the rare
  edge case of a tiny island barely wider than its own Ortsverband's Maidenhead-locator
  precision), and `_dok_group_data()` returns this once as `cell_by_dok`, shared by both zone
  kinds. `_build_dok_voronoi_zones()` wraps each DOK's own single polygon in a one-element
  list; `_build_dok_distrikt_zones()` instead collects the polygon of EVERY Ortsverband
  contributing to a given Distrikt, then merges them into one real, single, unified outline
  via `_merge_distrikt_cells()` (shapely's own `unary_union()`) - not a separate coarser
  tessellation of its own (explicitly requested: "nimm als Distrikt-Zone nicht die
  Voronoi-Zone auf Distrikt-Ebene, sondern die Vereinigungsmenge aller OV-Zonen"), and NOT
  the earlier "many small facets sharing one color" look either - a real merge, since
  shapely is already a hard dependency (border clipping, above) by the time this runs, so
  the dependency-avoidance reasoning that originally justified the un-merged look no longer
  applies. Always computed once a Distrikt is itself selected, regardless of which (if any)
  of its own OVs also have their own separately selected zone - avoiding the double-drawn
  look this could create together with those same OVs' own individually-drawn cells is
  handled entirely by `config_gui._refresh_zone_select_list()`'s own per-group DEFAULT
  checked state instead - explicitly requested and confirmed: "wenn in der Karte ein
  Distrikt aktiviert wird, dann nur die Distrikt-Umrisse zeichnen, nicht die OVs innerhalb
  des Distrikts" means the DEFAULT view, not a hard suppression rule - a user who
  deliberately checks both a Distrikt and one of its own OVs sees both drawn together with
  no conflict. "DOK-Zonen"/"Distrikt-Zonen"/"GEO-Zonen" default checked; "Roaming-Zonen"/
  "GPS-Roaming-Zonen" default UNCHECKED - explicitly requested later, after DOK/Distrikt
  zones gained their own individually-selectable DMR-/GPS-roaming flags (making the same
  physical zone routinely appear under both its own heading and a roaming heading by
  default): "In der karte zum coplug per default nur die dok zonen aktivieren. die
  roamingzonen nicht." A zone's own map LABEL never comes from averaging its real member
  repeaters, unlike every other zone kind - `Codeplug.dok_voronoi_zone_label_points`/
  `dok_distrikt_zone_label_points` (name -> a fixed point, that Ortsverband's own geocoded
  site, or a Distrikt's own mean of its member Ortsverbände's sites) anchor it instead -
  a defensive choice, kept even now that generate_zones() restricts `_assign_nearest_site()`'s
  own candidate pool to Germany-only channels (see above), rather than trusting every
  future caller/data source to uphold that invariant before averaging real member points.
  `_build_map_html()` uses a payload's own `"label_anchor"` unconditionally when present,
  even over a real hull-based average. Both are stored as `Codeplug.dok_voronoi_zone_cells`/
  `dok_distrikt_zone_cells` (name -> list of polygons, lat/lon - always a list, even the
  single-polygon OV case) - but only ever ASSEMBLED into that final, name-keyed shape inside
  `generate_zones()` AFTER `_dedupe_zone_names()` has already run: `_zones_from_groups()`
  itself returns these keyed by `id(zone)`, not `zone.name`, since several different DOKs/
  Distrikte can truncate to the exact same device-length name (e.g. "Sachsen" and
  "Sachsen-Anhalt" both to "-DISTRIKT-SACHSE" on AnyTone's 16-character limit) - a plain
  `{zone.name: ...}` dict built BEFORE dedup would silently keep only the last of any such
  collision, and dedup renaming the second one afterwards can't recover data a dict
  comprehension already discarded. Keying by identity until the very end and only then
  writing under each zone's own FINAL `.name` guarantees no entry is ever lost this way, no
  matter how many different keys happen to collide. Each is kept separate from its own
  `Codeplug.dok_voronoi_zone_points`/`dok_distrikt_zone_points` (name -> member repeater
  coordinates, still needed for `_zone_coords_for()`'s own coordinate-based channel-filter
  matching, both folded into the same "OV" tier in `_channels_for_tiers()` rather than
  getting a separate tier each) - `_dok_voronoi_zones_to_map_payload()` (called once per
  kind, with a different `flag`/`color_prefix`/`note`) takes both dicts, putting the
  polygon list on the payload as `"cell_polygon"` and leaving `"points"` for matching only,
  never drawn. `_build_map_html()`'s hull-computation loop uses `cell_polygon` directly as
  its own "hulls" list when present, instead of deriving one from `points`/`radius_km`.
  Tagged `"is_dok_voronoi"`/`"is_dok_distrikt"` rather than `"is_roaming"` in the map-HTML JS
  so both kinds keep their own distinct per-zone palette color (there can be dozens
  tessellating the whole map at once, unlike the usual handful of roaming zones sharing one
  fixed color) while still skipping the per-point markers/radius-circle a real geo-zone gets
  (nothing configured to mark - the underlying repeaters already have their own markers).
  The OV-level Voronoi diagram itself is computed once over every known Ortsverband (982 of
  them), not just the subset that ends up with member channels - a real tessellation's cell
  boundaries depend on all neighboring sites, not only the ones with traffic; there is no
  separate Distrikt-level diagram at all any more. `zone_select_list` (the per-zone checkbox
  list left of the map) groups these under their own "DOK-Zonen"/"Distrikt-Zonen" headings,
  alongside "GEO-Zonen"/"Roaming-Zonen" and a "GPS-Roaming-Zonen" group (one real geofence
  circle per `Codeplug.gps_roaming_zones` entry, regardless of whether it originated from a
  geo-zone, an OV-Voronoi zone, or a Distrikt zone - `codeplug.
  _gps_roaming_zones_to_map_payload()`) - same deselectable-shape mechanism, no
  special-casing needed beyond the extra groups; every heading also has its own "an"/"aus"
  button pair (`setItemWidget()`-embedded), alongside the list's existing global "Alle
  an"/"Alle aus" pair. A selected Ortsverband whose own `groups[dok]` came back empty (no real
  repeater nearest it, no round-table channel of its own - e.g. "K38 Schifferstadt") still
  gets an entry here: `_add_empty_dok_zone_map_entries()` runs after `_build_dok_voronoi_zones()`
  in `generate_zones()`, adding a `[]`-points entry (plus that Ortsverband's own already-
  computed cell/label anchor) to `Codeplug.dok_voronoi_zone_points`/`_cells`/`_label_points`
  for every such DOK - since `_dok_voronoi_zones_to_map_payload()` iterates `zone_points`, not
  `Codeplug.zones`, this is enough for it to appear, outlined and labeled but with no
  channels, in both the live map preview and the saved view-snapshot; the actual generated
  codeplug (`self.zones`/DMRZone.CSV/Channel.CSV) is untouched - an empty zone still isn't
  written there. Scoped to OV zones only, as requested - a Distrikt zone already always gets
  its outline once selected regardless of channel content (see above). Each row's own
  `Qt.UserRole` data is `(name, _zone_kind(zone))`, not a bare name/`True` - a Distrikt zone
  and its own derived roaming zone (see above) almost always share one name, so matching by
  name alone would make checking/unchecking either row's own checkbox also affect the
  other; `_selected_zone_keys()` (formerly `_selected_zone_names()`) and every consumer
  (`visible_zones`, `_zone_coords_for()`, `_channels_for_tiers()`'s FILTER_GEO_ZONE branch)
  match by this same composite key instead.
- After a channel build, the map's top-right corner lists the final generated country/prefix
  zones (the `#` zones), derived from `Codeplug.zones` rather than configuration guesses.
  It is absent when country-zone generation produced none.
- The map's zone selector separates normal geo-zone shapes from roaming-zone shapes with
  non-selectable `GEO-Zonen` and `Roaming-Zonen` headings. Its bulk show/hide controls only
  affect actual zones, so the grouping does not alter the selected-zone filter semantics.
- `NoWheelComboBox` reserves the width of its longest option once populated, but uses a fixed
  content-width policy so form layouts do not stretch it across the whole window. This keeps
  every selection dropdown readable, including options inserted later by a live map build.
- The Codeplug override `QTabWidget` schedules a layout pass after the
  inherited global values have populated its initially hidden pages and after every page
  switch. This avoids stale first-paint geometry in Qt's nested scroll-area/tab layout.
- A repeater marker's own FILL color follows its exact mode/network combination: plain mode
  channels retain `REPEATER_MODE_COLORS`, while each networked combination gets a distinct
  visible color. `CodeplugChannelsMapPanel._channels` carries this as `(name, lat, lon,
  mode, network, callsign, freq_display)`; every other `_build_map_html()` caller may still
  pass plain 3-/5-tuples, which fall back to a flat default color and a tooltip built from
  whatever fields they do have. A marker whose own coordinates
  match a currently-shown roaming zone's own member points gets a bold, distinctly-colored
  OUTLINE on top of that (`ROAMING_MEMBER_OUTLINE_COLOR`) - fill and outline are independent,
  so both facts stay visible on the same marker at once. A small fixed legend
  (`#cpgen-legend`, mirroring the existing `#cpgen-missing-geo` corner box) lists only the
  mode/network combinations actually present among the markers being drawn, plus the roaming-outline swatch when
  any zone is roaming - omitted entirely when there's nothing to explain. Every marker also
  gets a hover tooltip (Rufzeichen/Frequenz/Mode/Netzwerk, whatever of those it actually
  has) - explicitly requested.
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
  now - see DECISIONS.md. A failed codeplug (`cpgen._write_failure_log()` - its files
  directory holds only `generate.log`, no CSVs) still gets a `view-snapshot.json` and a
  statistics-bar row when the failure happened late enough to have one (a
  `CodeplugLimitError` from `_check_device_limits()`, AFTER `build_codeplug()` already
  populated `codeplug.zones`/`.channels` - not an earlier `generate_zones()` failure, which
  has nothing to snapshot) - its own per-file tabs still show only "Log", in red, regardless;
  only the separate statistics bar's own gating changed. Its actual content-building logic
  lives in a separate
  `CodeplugViewerWidget(QWidget)` - `CodeplugViewerDialog` just wraps one with window chrome
  and a bottom "📂 Codeplug-Ordner öffnen" (opens whichever codeplug tab is currently active,
  via `CodeplugViewerWidget.current_codeplug_dir()`) / "Schließen" button row.
  `GenerationDialog` (the live log shown while `cpgen.main()` runs) embeds a
  `CodeplugViewerWidget` directly in its own `QStackedWidget` once the run finishes, swapping
  away from the log view automatically - no button, no separate window. That `QStackedWidget`
  itself stays hidden for the duration of a run started with "Ausführliches
  Generierungsprotokoll" off (the log box would otherwise just sit empty, since
  `radiohorizon_zones.py`'s own `verbose_log` gate suppresses everything but a rare important
  message; the per-zone progress bars stay visible either way), and is unconditionally shown
  again once the run ends regardless of that setting. `MainWindow`'s own
  Tools-menu/toolbar "Codeplugs anzeigen" still opens a standalone `CodeplugViewerDialog`
  instead, and the toolbar (like the Tools menu already did) also has a "📂 Codeplug-Ordner
  öffnen" action next to it, opening `output_dir` as a whole
  (`MainWindow._open_codeplug_folder()`).

## Repeater data sources (`repeater_sources.py`)

Every repeater source is one `RepeaterSource` subclass in the registry
(`repeater_sources.SOURCE_CLASSES`, built with configs by `CpgenConfig.repeater_sources()`).
Each declares:

- `key` and `label`
- the countries it covers
- whether its cache is per country
- whether it needs a token
- whether it owns its cache
- per-field-group `priority` (frequency, ctcss, color_code, location, status - lower wins;
  the CTCSS tone is decided by majority first, see `repeaters._tone_decision()`)

Each implements `fetch(country)`, returning a `SourceFetch` (the repeaters plus conflicts the
source reports itself), and the cache operations. `_fetch_sources()` then fixes a reversed
offset sign for every source alike (`fix_offset_sign()`).

### Source data is untrusted

Every record from a source (or its cache) is hostile input until proven otherwise
(DECISIONS #518). Sanitising happens once at the gate and again at each sink:

- Gate: `Repeater.__post_init__()` - callsigns lose markup/separator characters, every text
  field loses control characters (`repeaters.plain_text()`), `entry_url` must be `https://`,
  RX/TX must be finite and in range (else `ValueError`), invalid coordinates become `None`.
  `repeater_sources._converted()` and `_fetch_sources()` skip a malformed record or source
  (`_MALFORMED_DATA_ERRORS`) with a warning instead of failing the run.
- Map HTML (QWebEngine/Leaflet tooltips render HTML): every source text goes through the
  JS `esc()` (`config_gui._JS_ESC`), and data embedded in an inline `<script>` through
  `_script_json()` (escapes `<`, `>`, `&`), so a `</script>` in a callsign cannot break out.
- Opening links: `config_gui._open_external_url()` allows only http/https/mailto - a
  `file:`/UNC/custom scheme would reach ShellExecute. przemienniki pages are fetched only
  from its trusted hosts (`przemienniki.is_trusted_url()`).
- Output files: the CSV writers (AnyTone, [OpenGD77](https://www.opengd77.com), CPSProgrammer) strip control
  characters; CPSProgrammer's unquoted semicolon format also replaces `;` and `"`. A
  codeplug's output name (`callsign-device_id`) must pass `cpgen.is_safe_output_name()`.
- HTTP: `config.api_request()` attaches token/key headers with
  `add_unredirected_header`, so a redirect never forwards them. Server-sent counters are
  capped (RepeaterBook `Retry-After` at 7 days, radioid.net at 1000 pages).
- Downloads: `source_cache.read_response()` caps size and total time of every response;
  caches are written with `write_atomic()`; PDF map tiles and Copernicus DEM tiles are
  checked before use and deleted when bad (DECISIONS #523). Single-file parsers skip a
  malformed record (`repeaters.MalformedRecords`). Text fields lose `<`/`>` at the gate,
  since Qt renders tag-like tooltips and labels as rich text.
- Map pages: loaded only via `config_gui._set_map_html()` into a `_map_web_view()`:
  Leaflet inlined from `data/leaflet` (no CDN), a per-page nonce Content-Security-Policy
  (no inline event handlers - use listeners), no navigation away from the page (#520).
- Pickles: the channel-preview cache is a pickle, and `cache_dir` can come from a shared
  config, so it is encrypted with a per-installation random key
  (`secret_store.encrypt_local()`, `local-cache.key` next to the user config); a pickle
  written by anyone else fails authentication and is never unpickled.

Every consumer iterates the registry instead of naming sources:

- `build_country_repeaters()` and `compare_country_channels()` (shared `_fetch_sources()`; a
  `source_cache.SourceFetchError` only drops that source with a warning)
- `_resolve_group()` (per-field ranks)
- the comparison tab's source filter and cache fingerprint
- the channel detail window's "Daten korrigieren" buttons (`RepeaterSource.correction(record)`:
  a web page with its form's field labels, a mailto: address, or a hint whom to ask when the
  source has no route). `source_corrections.py` holds the detail window's field rows, the
  differences of one record from the merged channel with the fusion's reasons, and the
  report text used both for the prepared mail and the web form's fill-in help
  (`source_corrections.report()`: a report to any source but RepeaterBook leaves out
  RepeaterBook's record and conflicts, turns a value only it backs into "[bitte prüfen]",
  says why, and links every compared source's entry)
- `cache_admin.py` and the cache dialog
- the source credits: `used_source_keys()`/`used_attributions()` name exactly the sources
  behind shown data - SOURCES.txt, map credit (`_tile_layer_js()`), comparison/detail/Radio
  Horizon labels, PDF footer
- the "Zugänge prüfen" table

Roles: a `primary` source (`ROLE_PRIMARY`) lists real channels with input and output
frequency and votes on them. An `enrich` source (`ROLE_ENRICH` - EchoLink, FM-Funknetz,
DF6AX's network data) only knows an output frequency plus tones, networks and online
state:

- It joins a cluster only at the tight `FREQUENCY_MATCH_TOLERANCE_MHZ`, never at the
  comparison's wide tolerance (a site's other channel is often 0.2 MHz away).
- A group with only enrich sources is dropped (hotspots, links), in fusion and comparison.
- It never decides frequencies, color code or modes; its tone is used only when no primary
  source has one (rank last).

`Repeater.status` (active/inactive/planned) is a majority vote (`_status_decision()`):
every source stating a status votes, a dashboard seeing the node online votes "active",
a mere listing does not vote. "Off" (inactive/planned) needs more votes than "active" and
vice versa; a tie goes to the best `status`-ranked voter. `build_country_repeaters()` drops
inactive and planned repeaters with a warning; every generated codeplug gets a
`SOURCES.txt` naming the sources of its channels (`repeater_sources.sources_text()`).
The comparison adds `ctcss` (uplink tone) and `status` conflicts.

Registered sources: radioid.net (`radioid`) and BrandMeister (`brandmeister`, the device
registry's repeaters - 6-digit ids, seen in the last 30 days, rank 8 ahead of radioid's 10,
`owns_cache = False` on the registry radioid's cache download keeps next to it,
`expected_in = "radioid"`: a group without radioid is a critical `missing_listing`
conflict), RepeaterBook, repeatermap.de, ÖVSV
(`oevsv.py`, Austria), USKA (`uska.py`, Switzerland) and the two views of the DF6AX relay
map (`df6ax.py`, Germany): `dl3el` (the DL3EL list's FM channels, primary, owns the cache
file) and `df6ax` (its network part, enrich, `owns_cache = False`, `converter =
"to_enrich_repeaters"` on the same `cache_name`), plus the worldwide enrich sources EchoLink
(`echolink.py`) and FM-Funknetz (`fmfunknetz.py`, HTML dashboard; only the station buttons'
attributes are cached), both with a 4-hour cache. Further sources: SRAL (`sral.py`,
Finland, JSON API) and ukrepeater.net (`ukrepeater.py`, UK, CSV) rank like national lists;
przemienniki.net (`przemienniki.py`, RXF XML, Poland and neighbours) and HearHam
(`hearham.py`, worldwide JSON) and ircDDB (`ircddb.py`, worldwide D-Star XML; traffic in the
last 24 hours sets `online`, no status vote; `seen.json` keeps when each callsign was last
in the list, for the D-Star hint of `confirms_mode`/`unconfirmed_mode()`) are keyless single files; Open Repeater (`openrepeater.py`)
needs a free API key and is fetched and cached per country (`OpenRepeaterSource`). Their node callsign is reduced to the base
callsign and their country comes from the callsign prefix. A keyless list downloaded as one
file derives from `_SingleFileSource`: its module only has `download(SourceConfig)` and
`to_repeaters(data)`, the class does caching (one JSON file under `cache_dir/<key>/`,
`CpgenConfig.source_config()`), country filter and connectivity check. Parser modules never
import the registry, so there is no import cycle. Free-text tones go through the shared
`repeaters.parse_ctcss()` (67.0-254.1 Hz; a 1750 Hz burst is no tone); `complete_whole_tones()`
then turns a whole number (118) into its standard tone (118.8) for every source.

Enable flags: `repeater_sources: {key: bool}` in the config (`CpgenConfig.
repeater_source_enabled`, missing key = on), edited by the General tab's "Repeater-Datenquellen"
box. `CpgenConfig.repeater_sources()` returns only enabled sources, so generation, preview
and comparison skip the others; the cache dialog uses `include_disabled=True`, and the
connectivity check reports a disabled source as skipped. `attribution`/`url` of each source
feed the "Über" menu and the About dialog (`repeater_sources.attributions()`).

`source_cache.py` holds the shared cache-status helper, `http_get()` and `JsonFileCache`
(locked atomic write, falls back to a stale file when a download fails) for single-file
sources.

## Caching

### In RAM: `memory_store.STORE`

Results kept in memory only to be faster all go through one store with one byte budget per
pool, least recently used first out (DECISIONS #691):

- `results`: finished zone parts (`_KeptZoneResult`: positions in the sorted candidate keys,
  never repeater objects, which each build has its own of), coverage shares and support-cell
  digests per zone, pickled merged repeater lists. Keys hold everything a value depends on,
  file stamps included, so a changed file is a miss.
- `path_loss`: loaded `_RepeaterPathLossCache` objects. `_shared_repeater_caches` itself only
  holds weak references: one object per file while anyone uses it. Values are two sorted
  numpy arrays (`_LossTable`) plus a small dict of new ones. An entry with unsaved values is
  never dropped.

The budget is a tier by installed memory, at most a quarter of what is free now, and nothing
below a reserve of 2 GB (an eighth of the memory on a small computer). A daemon thread checks
every 20 s while the store holds anything, and empties it after 15 idle minutes.
`cache_admin.py` clears it with the files. `memory_cache: off` keeps nothing. The background
planner is its own process with its own store; both see the same free memory.

`select_repeaters_for_zone_parts()` prepares the candidates once per zone (`_CandidateSet`:
keys, coordinates, band keys) for all of its parts; distances and support cells are computed
as arrays (`shapely.points()`/`shapely.polygons()`), not one shapely object at a time.

### On disk

Each live data source (`repeaterbook.py`, `brandmeister.py`, `repeatermapde.py`,
`radioid.py`, `geoapi_world.py`) keeps its own on-disk JSON cache under a per-source
subdirectory of `cache_dir` (`config.CpgenConfig.cache_dir`, defaulting to
`~/.cache/cpgen` / `%LOCALAPPDATA%/cpgen`), with its own TTL
(`max_cache_age_days`, default 30, at least 14 - `config.cache_age_days()`; also for the keyless
single-file lists except ircDDB, EchoLink and FM-Funknetz; the freshness check is `source_cache.is_cache_fresh()`, which
refreshes each download at a random point up to 7 days - a quarter of a short TTL - before
the TTL, seeded by file name and mtime so it is stable until the next download) and, for RepeaterBook, a persisted rate-limit cooldown so a 429
doesn't get retried immediately by a later process (its length from `Retry-After` when
sent). RepeaterBook's own cache lives at most `REPEATERBOOK_MAX_CACHE_DAYS` (30 days, its
terms allow no lasting offline copy); an older file is deleted, not kept as a fallback, and the
channel-preview cache follows the same limit while a RepeaterBook token is set. The
background precalculation (`radiohorizon_background.py`) gets its sources through
`repeater_sources.unattended_sources()`: RepeaterBook there reads only a fresh cache and
never downloads (`RepeaterBookConfig.download_allowed`). RepeaterBook's country files, the
comparison cache and the channel-preview pickles are written through
`secret_store.encrypt_bytes()` (AES-GCM with the built-in key, like the API tokens;
obfuscation only); `decrypt_bytes()` passes legacy plaintext through. `cache_admin.py` is the GUI's
management dialog for inspecting/invalidating/refreshing this cache per country. A
packaged install starts with an empty cache and fills it from live API calls as it's used.

`copernicus_dem.py` (ground elevation via Copernicus DEM GLO-30, fetched as public
Cloud-Optimized GeoTIFFs from AWS Open Data) is a live data source too but doesn't fit
that per-country/TTL model: it caches one whole `.tif` file per 1x1-degree map tile
touched (`cache_dir/copernicus_dem/`), with no `max_cache_age_days` at all - terrain data
doesn't go stale - and a `.missing` marker file for a confirmed-uncovered cell (open ocean)
so a later lookup there skips the network entirely. Reading a tile needs `tifffile` +
`imagecodecs` (Copernicus DEM's own COGs use a TIFF "floating point predictor" tifffile
has no pure-Python fallback for) - both are runtime dependencies (`pyproject.toml`)
added specifically for this module, alongside `numpy`. `cache_admin.py`'s own
`elevation_cache_status()`/`elevation_invalidate_all()` (and `config_gui.py`'s
`CacheManagerDialog._build_elevation_box()`, its own UI section rather than forced through
the per-country list widget the other sources use) are its only cache-admin surface -
there is no per-tile selection (nothing enumerable to pick from in advance, unlike a fixed
country list) and no "Aktualisieren"/refresh concept (nothing to re-fetch that would ever
differ).

`radiohorizon_zones.py` builds the Radio Horizon repeater list for a GEO polygon, an OV's
exact Voronoi polygon, or a Distrikt's union of OV cells. Geometric members are
unconditional. It covers the polygon with deterministic global H3 resolution-8 cells and evaluates
external repeaters nearest-boundary-first up to a hard 350 km boundary distance. Minimum
reciprocal FM quality and minimum H3-covered zone area are zone settings (defaults
50% and 10%) with per-codeplug overrides; distance is intentionally not configurable. Edge
cells are weighted by their polygon intersection area. Terrain-derived path loss for each
repeater/H3-cell-center pair is content-addressed under `<cache_dir>/radiohorizon-path-loss/`;
complete membership results have a separate cache whose identity includes thresholds,
geometry, candidates, and link-budget assumptions. Propagation uses the containing amateur
band's midpoint, so colocated channels in one band share terrain work.
Both endpoints use canonical H3 centers for path geometry and cache identity. For the relay,
Copernicus ground elevation is nevertheless sampled once at its exact source coordinate and
passed explicitly into the model. Antenna and endpoint ground heights cross internal/cache
boundaries as integer millimetres; public GUI/config values remain metres. Interior
profile heights retain DEM precision without millimetre rounding. Propagation model
version 7 separates these results from the previously rounded-profile caches.
Coverage calculation never scans this directory for obsolete cache formats; incompatible
files are ignored and may be removed by manually clearing the cache.
Generation logs report whole-zone reachability-result and per-path attenuation caches as
separate hit/count ratios after each zone. Candidate lines include output frequency because
one callsign may identify multiple frequency records.
External candidates are evaluated by a CPU- and available-memory-bounded thread pool, with
a minimum of one worker. Results are
consumed in nearest-boundary order to keep selection logs deterministic. Terrain math can
run concurrently, while a synchronized elevation-source adapter protects Copernicus DEM's
mutable decoded-tile LRU and filesystem-backed tile access.
Per external repeater, H3 cell centers are ordered by distance. The precheck combines the
nearest center's distance with the lowest DEM elevation anywhere on the zone grid; the
repeater endpoint uses its own DEM elevation. Both configured antenna heights are added.
If repeater terrain is below the grid minimum, the grid maximum replaces that minimum for
the gate.
If this deliberately conservative zone-wide test fails, all remaining points are counted
as assumed 0%/200 dB without full profiles or redundant per-point cache files.
Otherwise, a vectorized second bound applies every cell's actual endpoint height and both
directions' free-space link budget. If the theoretically possible cells cannot cover the
configured minimum area, no terrain paths are calculated. Zone support elevations use one
batched DEM request. The DEM batch sampler groups coordinates by tile with NumPy, computes
clamped pixel indices in arrays, and scatters elevations back into input order while
preserving missing/nodata values. Within each DEM instance, an in-flight future per tile
shares downloads/decodes and their results or failures across workers. Waiting and I/O
occur outside the cache lock, so different tiles remain parallel; tile refresh waits for
an active load before invalidation. Separate Python instances and Python/Rust processes use
the same per-tile `<tile>.tif.lock` exclusive-create lock. A waiter rechecks both the final
tile and its `.missing` marker after acquiring the lock, so only one process downloads a
given tile while unrelated tiles remain parallel. Scalar coverage calls omit GUI-only
`TerrainSample` objects.
`cpgen.build_codeplug_channels()` invokes this before every real/preview zone generation and
passes the selected objects into `Codeplug.generate_zones()` as explicit per-zone mappings.
It resolves both radio-side and repeater-side global/per-codeplug Radio Horizon overrides
before calculating coverage.
Before calling the coverage engine it applies `codeplug.repeater_supported_by_model()`, the
same band and explicit frequency-range predicate used by `_build_channels()`. Unsupported RF
records therefore never trigger terrain attenuation work for a codeplug that cannot use them.
These mappings alter membership only, never the stored or displayed zone polygons.

The two cheap gates above (nearest-cell horizon check, per-cell free-space-loss-vs-link-
budget bound) and the resulting fine-cell list are one shared function,
`radiohorizon_zones._plan_candidate_cells()` - both `_evaluate_candidate_inner()` (the real
per-candidate loop) and the Rust cache-prewarm bridge below call it, so they can never
independently drift out of sync about what a candidate needs (an earlier version
reimplemented this twice and repeatedly did exactly that - see DECISIONS.md #212).

**Structured progress.** `generation_progress.ZoneProgress` carries phase/count/status,
codeplug/zone identity and completed/total coverage-zone counts. `cpgen` plans the real
coverage jobs before running them, then forwards callbacks through both GUI workers as
one JSON object per signal. Both dialogs use `ZoneProgressWidget`; percentages and ETA
derive from completed work and elapsed time, with unknown ETA before measurable progress.
Preparation is separate from the prewarm: it starts during grid/DEM setup and reports
completed candidate plans once their total is known. The overall ETA uses accumulated
time and count of completed non-cache zones supplied by `cpgen`, excluding whole-zone
cache-hit durations and counts, plus zones without support points or external candidates.
All successfully finished zones still advance completion.
Cached/skipped phases are explicit, while failed zones never increment completion.
Rust emits structured JSON Lines; the Python bridge separates these events from diagnostics
on stderr. No text-log parsing fallback exists.
`verbose_generation_log` (General, default false) controls detailed zone/Rust messages
independently of progress signals; important cache/prewarm failures remain visible.

**Rust cache prewarm.** `rust/radiohorizon_precompute` (a separate Cargo workspace; see
`rust/copernicus_dem` for its own DEM-tile reader, ported from `copernicus_dem.py`) is the
only remaining implementation of the free-space-loss and Deygout-diffraction math plus DEM
sampling `radiohorizon.calculate()` also implements (for the GUI's own uncached detailed
single-link view) - nothing else. Zone-coverage evaluation no longer has its own Python
fallback for this (see `radiohorizon_zones.MissingPathLossCacheError`'s own docstring), so
a build of this binary is no longer purely a speed optimization for that path - without
it, `select_repeaters_for_zone()` cannot evaluate ANY external candidate at all, only
report geometric zone members. All H3/Voronoi/config/live-
repeater-API logic stays in Python; the Rust binary only ever receives JSONL protocol jobs
containing already-resolved coordinates and H3 index strings (see
`rust/radiohorizon_precompute/src/protocol.rs`) and writes the exact same on-disk cache format
`select_repeaters_for_zone()` already reads. `radiohorizon_zones._prewarm_via_rust()` calls
it, best-effort, right before the real per-candidate loop starts: one invocation with every
gate-1 nearest cell and every not yet cached cell of each candidate's
`_plan_candidate_cells()` list - all of them, since the coverage share counts every cell
(a former coarse H3-7 pass that refined only on failure is gone, DECISIONS #602). Missing Rust binary, a failed worker request, or any other error here is caught
and logged, never fatal to THIS function - but Python itself never computes a link's path
loss (see `radiohorizon_zones.MissingPathLossCacheError`'s own docstring, and the git
history for why the two independent physics implementations this used to allow were
retired). A link this prewarm never ends up covering surfaces downstream as that
exception when `select_repeaters_for_zone()`'s own per-candidate loop reaches it, skipping
just that one repeater (reported, and counted toward `MAX_UNEXPECTED_CACHE_MISSES`) rather
than crashing the whole zone check.

The binary has one front door: `radiohorizon_precompute --protocol jsonl` is protocol
version 1 of the long-lived worker. stdin accepts configuration and blockwise request commands, while stdout
contains JSONL events only (results, per-cell failures, progress, request failures, and
completion). Newly calculated results are published only after their normal shared-cache
merge succeeds. The exact contract and rollout phases are documented in
`RADIOHORIZON_WORKER.md`.

`radiohorizon_worker.RadioHorizonWorkerManager` owns the phase-2 persistent subprocess. It
validates `hello` capabilities and protocol version, sends configuration only when it
changes, splits jobs into bounded blocks, assigns an opaque request ID, and rejects events
for any other request. A reader thread per output stream prevents stderr from blocking the
worker while the caller consumes stdout events. Requests are serialized until phase 4 adds
real scheduling. A dead or malformed worker is discarded and restarted once; a second
failure is returned to the caller. The manager is assigned to a Windows
kill-on-parent-exit Job Object and closes through an `atexit`
hook. Normal foreground zone and map prewarm now use
`radiohorizon_precompute.run_rust_jobs_managed()`. Each submitted job receives a request-local
ID; `result` and `failed_cell` events use it to identify the exact repeater/height cache key
and update an already-retained `_RepeaterPathLossCache` without marking it dirty. Rust sent
the event only after its disk merge, so Python must not rewrite or reread that same file.
Custom jobs without the canonical repeater ground height cannot reconstruct their
cache key and retain the disk refresh scan. The live protocol also
supplies the planner's canonical repeater ground height, so Rust can check fully cached
jobs without repeating DEM lookup/decoding. Jobs without this optional field still sample
the raw repeater location. Cache-hit progress updates are batched per job.
Disk additions become
visible to retained evaluators without discarding unflushed Python values or adding disk
checks to hot lookups. This prevents false misses from snapshots retained across zones.

`radiohorizon_scheduler.RadioHorizonScheduler` sits above the process manager. Its bounded
queue accounts for unique queued jobs and blocks producers when 4,096 jobs are already
waiting (one oversized request is allowed when otherwise empty, preventing self-deadlock).
An SHA-256 of canonical request JSON deduplicates identical concurrent submissions; each
subscriber keeps its own callback and cancellation event. Foreground requests retain their
whole-request shape. Background requests execute one job per worker request and re-enter the
priority heap after every job, so waiting foreground work runs at that durable boundary.
Cancellation returns immediately for one subscriber and stops Rust only after every
subscriber to that deduplicated work has cancelled. Scheduler shutdown forces cancellation
and drains the worker before process-manager shutdown.

`radiohorizon_background` is the idle planner. A saved configuration load or save
cancels the preceding plan and starts a pass over `CpgenConfig.codeplugs()`, using the
same `cpgen.build_codeplug_channels()` pipeline as real generation. With
`radiohorizon_background_scope: all_doks` (the default, toolbar switch) a second pass then
computes every OV cell (`dok_reachability.host_cells()`/`compute_cell()`, the same call the
shipped list's build makes) for each Radio Horizon parameter set the codeplugs use, with
the user's own sources and the shipped verdicts, so only repeaters from API-key sources are
computed. The pass runs in its own
below-normal-priority process (`multiprocessing` spawn, `_child_main()`), never in a GUI
thread: its Python work would hold the GIL and stall every Qt callback (DECISIONS #456). A
daemon supervisor thread in the GUI process blocks on the process's event pipe and relays
status updates, log lines and console output; cancelling sends "cancel" over a control pipe
(cooperative stop, Rust processes included; killed after 30 s), and the process cancels
itself when the GUI process disappears. An exit handler stops running plans cooperatively
before `multiprocessing` would terminate them. Since the scheduler is per process, foreground
work no longer shares it with the planner: `foreground_started()` cancels the plan instead.
A thread-local worker priority still marks the planner's Rust submissions as background.
Last Heard/RadioID warm-up runs in a second thread of that process, beside the Radio Horizon
pass: it first builds every codeplug whose zones are all cached
(`radiohorizon_zones.cached_only()` - an uncached zone raises `ZoneNotCached` and skips it),
warms those, then warms each codeplug the main pass hands over. A codeplug whose build fails
is skipped and the pass goes on. A codeplug without a geo-zone that reads static TGs or collects heard contacts (or an FM-only device) is skipped before its build, and so is one warmed today with the same zone entries (`last_heard_done` in the state file, key = label + hash of model and entries) - a replan no longer rebuilds it and repeats its zone warnings. While only this warm-up still runs, the GUI bar reads "Coverage done – Last Heard / RadioID …" instead of 100 %. The GUI replans when the local calendar day changes (Last
Heard is one live search per repeater and day). The planner writes an
atomic `radiohorizon-background-state.json` under the configured cache root with the config
SHA-256, completed/total codeplugs, timestamp, and the (zone, parameters) units finished today (`completed_units`; a geo zone's unit includes a hash of its definition) together with `completed_data`, a hash of the repeater caches' mtimes (`repeater_sources.cache_fingerprint()`; new data voids the day's units, and Cache Management's invalidate/refresh requests a replan, #526). A replan skips codeplugs whose units are all finished today and starts its progress from them, so frequent replans (form edits, end of foreground work) no longer redo the first codeplugs every time. A plan request shows "running" at once, not only after the process started. Cache Management polls live status once a
second and shows codeplug and zone progress. Its persistent local enable switch and separate
pause/resume controls cooperatively cancel work; cache invalidation resumes and replans it.
A compact progress bar and one start/pause toggle at the right end of the main toolbar expose
the same persisted control state continuously; both surfaces call the same control helpers.
The adjacent Log button opens a non-modal live window backed by a bounded, thread-safe planner
event buffer, so inspecting ongoing idle work never blocks the configuration editor.
The toolbar actions use the shared flow layout and wrap onto additional rows as the main
window narrows, while the background controls remain grouped at the right edge.
A plan exception is retained as structured status and shown once as an actionable dialog.
Planning stays sequential outside Rust and is cooperatively superseded on configuration changes.

After the planner, the GUI generates the codeplugs themselves (`_BackgroundGenerator` in
`config_gui.py`, driven by MainWindow's one-second toolbar timer, DECISIONS #558): while the
planner reports "done" and the form matches the saved file, it runs one
`BackgroundGenerationWorker` (`cpgen.main(only=name)`, not `HALTS_BACKGROUND`, no stdout
capture) for the first codeplug whose `generated-from.json` differs from
`_codeplug_fingerprints()` (global settings + own entry + date). Starting any
`HALTS_BACKGROUND` worker calls `_interrupt_background_generation()` from
`_LowPriorityThread.start()`; a save that changes the running codeplug's fingerprint cancels
it too. `GenerationDialog` adopts the running worker when it generates exactly that codeplug
with the same fingerprint, otherwise interrupts and polls `busy()` before starting its own
worker; both kinds of run write the markers (`_record_generated()`). Refused codeplugs are
handed to `_RecommendationRunner` when nothing is pending.

Both writers of `radiohorizon-path-loss/*.json` (Python's `_RepeaterPathLossCache.flush()`
and Rust's `cache::flush_cache_merge()`) take a cross-process lockfile (`<cache file
path>.lock`, exclusive-create, same naming scheme in both languages, stale-lock stealing
after 60s) around their read-merge-write cycle, not just an in-process one - needed because
`config_gui.py`'s `_start_worker()` cannot hard-kill a superseded codeplug build's own
worker thread (`QThread.terminate()` reproduced a real segfault), so that thread could still
be writing to the same cache files a new build's own writers touch. Separately,
`select_repeaters_for_zone()` accepts an optional `cancel_event` (a `threading.Event`,
threaded through `cpgen.build_codeplug_channels()` from `CodeplugChannelsWorker`) that a
superseded build's own thread cooperatively checks between/within zones, raising
`ZoneCheckCancelled` to actually stop early instead of running to completion in the
background regardless - the cross-process lock above only stops that overlap from
corrupting data, this stops the overlap (and the wasted work) itself. Forwarded into
`_prewarm_via_rust()`/`run_rust_jobs_managed()` too. The manager polls it every 100 ms, and
the existing GUI thread-targeted kill additionally terminates the singleton only when that
thread owns its active request.

Each `radiohorizon-path-loss/*.json` file also carries a `failed` map (cell_id -> unix
timestamp) alongside `values`, for a link neither language could compute at all (typically
no DEM elevation near the target point, e.g. genuinely outside coverage). `main.rs`'s
`process_job()` records a per-cell failure there and logs it instead of aborting the rest
of that job's own cell list; Python's `cached_path_loss_db()` treats a record younger than
`radiohorizon_zones.FAILED_LINK_RETRY_AFTER_S` (24h, sent to Rust via the worker's
`failed_link_retry_after_s`) as a settled non-miss (the existing 200 dB "assumed
unreachable" sentinel, `cache_hit=True`), and drops a stale one so the next attempt (a
later Rust run, or immediately, live) tries again - catching and re-recording the same
`radiohorizon.calculate()` failure itself if it recurs. `flush()`/`refresh()` merge this
map the same read-latest-then-apply way `values` already did, with an explicit removal set
so a deliberately-cleared stale entry can't be silently reimported from a disk copy older
than the removal.

The "uncached links" check before a zone's prewarm needs only which cells each candidate's
file holds, not their values: `_uncached_cells()` reads them from
`radiohorizon-path-loss-index2/<digest>.bin` (cell ids as int64, `failed` ids and times,
stamped with the path-loss file's size and mtime) and compares them with numpy; the full
file is read again only when the stamp no longer matches. The JSON index before it
(`radiohorizon-path-loss-index/`) is deleted when a background plan starts; invalidating
path losses deletes both.

The Radio Horizon dialog independently calls `zone_map_data()` when its zone selector
changes, drawing the exact polygon, buffered candidate-search outline, and all candidates
before any terrain work starts. `ZoneRepeaterResult` retains the inside/accepted/rejected
partitions so the GUI changes marker state only after the worker has completed successfully.
The same map also draws four client-side Leaflet circles centered on the selected repeater.
Python computes their radii with `geometric_radio_horizon_distance_m()` for effective
repeater height differences of 500/1000/1500/2000 m; the circles are explanatory
obstacle-free guides and do not alter candidate selection or propagation results.

`cache_admin.py` reports the independent `radiohorizon-path-loss/` and
`radiohorizon-zone-result/` file counts/sizes and deletes either exact directory's cache
files on explicit request from Cache Management. Neither action touches Copernicus DEM.

Normal zone evaluation uses `radiohorizon_zones.RepeaterPathLossEvaluator`; it alone owns canonical repeater endpoint
preparation, exact-site ground lookup, height normalization, cache lifecycle, and calls to
`cached_path_loss_db()`. That scalar function only ever reads the cache now - a value, or a
still-fresh Rust-recorded failure (see `FAILED_LINK_RETRY_AFTER_S`) - and raises
`MissingPathLossCacheError` for anything else; it no longer calls `radiohorizon.calculate()`
itself (see that exception's own docstring for why the two independent physics
implementations this allowed were retired). The GUI's
detailed single-link terrain profile calls `radiohorizon.calculate()` directly instead,
uncached, because it needs the complete profile rather than only a cached scalar
attenuation, and isn't part of this bulk zone-evaluation pipeline at all.

radiohorizon.py consumes CopernicusDem.elevation() along an interpolated path between two
map points. It first reads only both endpoint elevations and compares distance with the
geometric horizon implied by their absolute antenna heights over the same 4/3-effective
Earth. A path beyond that theoretical unobstructed limit returns 0%/200 dB immediately.
Otherwise it adds 4/3-effective-Earth curvature to each terrain sample, measures line of
sight and first-Fresnel clearance, applies recursive Deygout multiple-knife-edge diffraction
to free-space path loss, and evaluates the link budget in both directions. The shared
Deygout implementation is compiled by Numba with `nogil=True`, allowing zone-coverage
threads to execute its CPU-heavy ridge search concurrently; source checkouts without Numba
retain the same function as a slower pure-Python fallback. The reciprocal
quality is the worse direction, mapped from 0% at receiver sensitivity to 100% at 20 dB
margin as an FM voice-quality estimate. For DMR/C4FM/D-Star, each direction is instead
classified by the digital cliff at that receiving endpoint's configured sensitivity:
negative margin is not usable, non-negative margin theoretically usable.
The bulk zone selector passes an optional timing accumulator through this same propagation
function. Its progress log reports summed worker phase times and effective parallelism,
while its final preparation profile separately covers H3 construction, support-point DEM
loading, and candidate discovery. Timing therefore observes the production calculation
without introducing a second profiled implementation.
For external-repeater membership, resolution-8 support cells are grouped under their
resolution-7 parents. The parent center is evaluated first and represents its children's
clipped area when its reciprocal quality lies at least 10 percentage points above or below
the configured threshold. Only the transition band is refined to the resolution-8 children.
Both levels use the same path evaluator and cache; H3 identifiers keep their entries
unambiguous. The whole-zone result-cache version changes when this selection rule changes.
The whole-zone result is keyed by geometry, parameters AND the full candidate set, so any
refreshed repeater misses it. Beside it, `limits-<digest>.json` (same directory, keyed by
outline and antenna heights only) keeps per candidate the lowest path-loss limit that reached the
zone and the highest that did not. The stations and the quality decide a verdict only through that
limit (`maximum_link_loss_db()`), so codeplugs with different power share it (DECISIONS #723);
`verdicts-<digest>.json` of older versions is still read. On a miss only
candidates without a verdict are evaluated, and with none left the H3 grid and DEM are
skipped and the result is rebuilt (also under `cached_only()`, so simulations profit).
Skipped candidates (no terrain, path-loss miss) store no verdict.
OV and Distrikt zones are not checked as their merged outline: `cpgen` hands
`select_repeaters_for_zone_parts()` one part per OV cell (`codeplug.dok_zone_cell_parts()`),
each part is checked and cached on its own, and the zone is the union (DECISIONS #560) -
exact because acceptance is "at least one support cell" and the cells of a union are the
cells of its parts. One OV cell's cache entry serves every neighbour degree, every
neighbouring OV zone and its Distrikt. Geo zones stay one part.
Before computing, an OV cell part looks up the shipped list (`dok_reachability.py`,
`data/dok-reachable.json`, DECISIONS #561, #723) by `zone_loss_digest()`: outside candidates
without an own verdict whose callsign/band the list knows are decided from its path losses
(`ShippedCell.reachable()`), the rest is
computed; such a result is not saved as a zone result. `ZoneRepeaterResult.shipped_*`
carries the count and date to `cpgen`, which logs it and stores `Codeplug.coverage_notes`;
`map_zone_details()` hands it to the zone list's tooltip. The list is built by
`.github/workflows/dok-reachability.yml` (monthly on main, one job downloads the repeater lists for all 48 shards, merged into a PR). The Radio Horizon tool still
checks the merged outline it displays.
RadioHorizonRepeaterWorker loads the configured countries through the normal merged-
repeater pipeline; RadioHorizonDialog selects one known repeater and takes only the radio
endpoint from a Leaflet map click (or numeric coordinates). The repeater supplies
coordinates, output frequency, and band. TerrainProfileWidget draws effective terrain
(including Earth curvature) as a continuous brown body from N.N., oriented radio-left /
repeater-right, with endpoint antenna heights, line of sight, and a transparent
first-Fresnel overlay. Its reserved header contains the FM link-margin scale and the live
digital sensitivity thresholds for both selected endpoints, while
RadioHorizonWorker performs DEM downloads/profile work off the GUI thread. General-tab
`radiohorizon` settings hold the repeater endpoint. The global Device Defaults tab owns
`radiohorizon_device`, containing the radio endpoint's power model, antenna height, and
receiver sensitivity; a codeplug's same-named block deep-merges onto it while Expert Mode
is enabled. `ZoneCoverageAssumptions.radio_powers_w` carries the radio's own highest watts per
band (`radio_power`); `select_repeaters_for_zone_parts()` and `coverage_shares()` then compute the
bands one by one and unite them. The global `radiohorizon` repeater assumptions similarly accept a per-codeplug
`radiohorizon_repeater` override. RadioHorizonDialog exposes both endpoint editors beside
the terrain profile and resolves both merged profiles at startup and whenever its codeplug
selector changes. Radio height stores one closed preset plus its resolved numeric metre
value: handheld 1.5 m, mobile 2 m, balcony 4 m, roof 8 m, or mast 10/15/20/30/40 m. Legacy fixed
or custom values map to roof or the nearest available height when loaded. The closed list
itself lives in `radiohorizon.radio_antenna_height_presets_m`; the GUI, coverage pipeline,
and precompute CLI all resolve preset keys through that same mapping so their height-based
cache identities agree. The last radio endpoint is machine-local presentation
state in `window-state.ini`, not portable codeplug configuration, and is restored into both
the numeric fields and Leaflet marker. The selected repeater's callsign/frequency/coordinate
identity is kept in the same local state and matched after the asynchronous lists load.

## VR-N76 Bluetooth programming

Three layers, so the byte format can be tested without a radio:

- `benshi_protocol.py` - pure functions: message encode/decode, the 25-byte channel record,
  device info, current zone (region) from the HT status, zone names. No I/O.
- `benshi_transport.py` - two links with one request/reply interface (`BenshiLink`):
  `BenshiBleLink` (bleak; GAIA write/indicate characteristics, raw messages) and
  `BenshiSppLink` (Windows WinRT RFCOMM socket, GAIA-framed). `open_link()` tries a radio's
  transports in order - SPP first when paired both ways (much faster, DECISIONS.md #399),
  BLE as fallback. Also lists paired radios (Windows: GAIA service in the cached GATT
  database / SPP service in the cached SDP record), discovers advertising radios and pairs
  one over LE (WinRT custom pairing).
- `vgc.py` writes `vgc-radio-image.json` during generation: all 6 zones x 32 slots as exact
  radio records, slot 32 always APRS (DECISIONS.md #397). The transfer workflow reads only
  this image, never the CSVs. Its `"aprs"` block (`vgc.radio_aprs()`, version 2) holds the
  APRS identity, comment, path and channel slot; None for an SWL profile.

- `vgc_bluetooth.py` - the workflow: check the radio, read every zone (raw records, saved
  as the backup before the first write), write only the slots/zone names that differ
  (SET_REGION, zone name, records, each read back), switch back to the previously active zone. Cancel is
  cooperative between two channels. Details from live tests: DECISIONS.md #398. APRS
  (settings, BSS settings, path; `benshi_protocol.apply_aprs()`) is read and backed up with
  the zones, checked before the first write, and written last on a fresh read (#524). The key
  table (GET_PF/SET_PF, image block `"keys"`, version 3) goes the same way, after APRS (#710).
- GUI: `VgcBluetoothWidget` in the codeplug's "Actions" tab (`CodeplugActionsWidget`'s device
  block, gated by the model's `bluetooth_programming`); jobs run in `_BluetoothWorker`, a
  `_LowPriorityThread` with its own asyncio loop. Closing the viewer cancels and waits.

## Packaging and releases

Dependencies are in `pyproject.toml` (groups `runtime` and `build`), locked with hashes in
`uv.lock`; the release jobs run `uv sync --locked --group build`. Actions are pinned to
commit SHAs and Dependabot proposes updates (DECISIONS #521). Each job writes a
`<file>.sha256` per asset, which the GUI's update download checks (#522).
`build_portable.py` writes THIRD_PARTY_LICENSES.txt (`third_party_licenses.py`: the runtime
group's installed packages with their dist-info license files, Python's own license, and
every crate `cargo metadata` resolves for the build platform with the license files of its
source) and ships it with LICENSE and LICENSES/ under `_internal` (for the About dialog) and
at the top of the folder. The setup shows LICENSE before installing, the dmg carries both
files beside the app (#610).

`build_portable.py` runs PyInstaller (`--onedir --windowed`) to produce a portable
`dist/cpgen/` folder (optionally zipped). It builds `radiohorizon_precompute` with Cargo in
release mode and adds that native sidecar to PyInstaller's runtime directory; frozen Python
resolves it from `sys._MEIPASS`. Every platform release job locates the bundled executable
and verifies its JSONL hello event. `add_cli()` then builds `cpgen.py` (`cli()`) a second
time as a console onedir `cpgen-cli`, copies only its executable beside `cpgen` (and into
`cpgen.app/Contents/MacOS` on macOS), adds any `_internal` file the GUI build lacks, and runs
`cpgen-cli --help` as a check; the Linux packages link it to `/usr/bin/cpgen-cli`. The MCP
server `cpgen-mcp` (`cpgen_mcp.py`) is built and checked the same way (`add_cli(name=, entry=)`). Its `build_icon()`
step first converts the one committed app icon source (`assets/icon.png`) into whatever
format the current platform's own tooling wants (`.ico` on Windows, `.icns` on macOS, via
Pillow - not a runtime dependency of cpgen itself, only a build-time one) and passes it to
PyInstaller's `--icon`, so `cpgen.exe`/`cpgen.app` (and, on Windows, every shortcut Inno
Setup creates pointing at it, plus the installer `.exe` itself via `SetupIconFile`) carry it
automatically. Linux's shared `package_common.sh` stages the application, PNG icon,
license and desktop entry for DEB and RPM packages. GitHub Actions
(`.github/workflows/release.yml`) runs on version-tag pushes and manual triggers.
Windows and macOS produce a portable ZIP and installer (`.exe` / `.dmg`). Linux
builds one shared portable payload on `ubuntu-22.04`, the oldest supported Ubuntu
baseline, then `build_all.sh` wraps it for Debian 12/13, Ubuntu 22.04/24.04/26.04,
openSUSE Leap 16.0 and Tumbleweed. Target-specific runtime dependency lists supply
DEB/RPM metadata, including renamed t64 libraries. No Docker is used. Package
metadata is checked for all seven targets; the Ubuntu 22.04 package is installed
and smoke-tested under Xvfb. Other distributions are not tested natively by this
workflow. Version tags publish the resulting 12 files directly to GitHub Releases;
manual runs validate without publishing. See [Linux packaging](packaging/linux/README.md)
for lifecycle scope and compatibility limits. The release body is that tag's own
section from [CHANGELOG_AI.md](CHANGELOG_AI.md)
(everything between its `## vX.Y.Z (...)` heading and the next one), with GitHub's own
auto-generated commit list/compare-link appended below it - see the `create-release` job's
"Extract release notes from CHANGELOG_AI.md" step. A tag with no matching section still
releases, just with a placeholder body and a workflow warning - update CHANGELOG_AI.md
before tagging so this doesn't happen. A new release is created with `make_latest: false`
and the `mark-latest` job marks it latest once the Windows and Linux builds uploaded, so
QUICKSTART's direct links `releases/latest/download/<file>` never point at a release still
building. macOS does not hold it back (DECISIONS #564, #685): `build-macos` is a matrix of
macOS 27 arm64 (`xcode-27`) and macOS 26 Intel
(`macos-26-intel`), each running the composite action `.github/actions/build-macos` with
`MACOSX_DEPLOYMENT_TARGET=15.0`; arm64 uploads `cpgen.dmg` and `cpgen-macos-portable.zip`,
Intel uploads `cpgen-macos-intel*`. Every asset name is therefore free of the version
(`cpgen_debian-12_amd64.deb`, `cpgen-opensuse-tumbleweed.x86_64.rpm`; DECISIONS #544, #545).

AnyTone device defaults include `import_optional_settings` (false by default), using
the existing manufacturer-settings merge. The builder always personalizes and exports
OptionalSetting.CSV, but includes it in the LST only when enabled; the LST count is derived
from that filtered list. This is a verified exception to complete template import: CPS
resets programmable keys when importing this file, although its CSV export omits them.
