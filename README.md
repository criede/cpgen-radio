# cpgen Radio

Codeplug Generator for Amateur Radio

Generated codeplugs are written to `~/Documents/cpgen-Radio` by default. Change the
`output_dir:` setting in `cpgen-config.yaml` (or the General tab in the GUI) to use another
location.

Supported radios also receive `qdmr/codeplug.yaml` and usage notes in a `qdmr/`
subdirectory beside their CSV files, including in ZIP output. Open the YAML in
[qdmr](https://github.com/hmatuschek/qdmr) 0.15.1 or newer and select the target
listed in the accompanying notes. Export is automatic; no extra configuration is needed.

- AnyTone AT-D868UV, all cpgen AT-D878UV/Plus/II variants and AT-D578UV/Plus/III variants.
- All cpgen OpenGD77 models, running OpenGD77 firmware (not vendor firmware).
- No qdmr output for AT-D890UV, Hytera or VGC.

This exports channels, contacts, radio IDs, receive groups, zones and available
scan/DMR roaming lists. APRS channels are retained, but automatic APRS reporting,
GPS roaming circles and CPS optional settings/key assignments must be configured
separately in qdmr. Omission does not guarantee that existing radio settings survive
programming. Run qdmr's device validation before writing; this output has not yet
been tested on physical radios.

VGC VR-N76 codeplugs can be written straight to the radio over Bluetooth LE: open the
codeplug's "Actions" tab after generation, pair the radio once ("Neues Gerät koppeln…" -
on the radio enable General Settings → Connection → Pairing and switch the phone's
Bluetooth off), then "Codeplug übertragen". cpgen first saves a backup of the whole radio
to `funkgeraet-sicherungen/` in the output folder. On Windows, pairing the radio also in the
Windows Bluetooth settings (classic Bluetooth) makes the transfer several times faster: cpgen
then uses the serial (SPP) connection and keeps BLE as fallback. Uses [bleak](https://github.com/hbldh/bleak);
the protocol follows [benlink](https://github.com/khusmann/benlink) (Apache-2.0), reimplemented.

In VS Code, select the Python interpreter containing the project's dependencies, then
choose `cpgen: GUI` or `cpgen: CLI` under Run and Debug and press F5. These launch
configurations require the Python Debugger extension and build the Rust release with
Cargo before starting. The Rust sample debug configuration remains available.

## Linux release packages

Download the file matching your distribution and x86_64 architecture from Releases:
Debian 12/13 and Ubuntu 22.04/24.04/26.04 use `.deb`; openSUSE Leap 16.0 and
Tumbleweed use `.rpm`. Install with `sudo apt install ./cpgen_*.deb` or
`sudo zypper install ./cpgen-*.rpm` (select only the matching downloaded file).
The shared `cpgen-linux-portable.zip` requires the same system libraries as the
native package. Builds run directly on Ubuntu 22.04; other target distributions
are not individually smoke-tested. See [Linux packaging](packaging/linux/README.md)
for scope and build instructions.

## Information Sources

### Hardcoded

- List of all DARC DOKs and districts with OV Frequencies and locators
- Band plans per ITU region and country (`data/bandplans.yaml`, band edges also from the
  CEPT country list): band edges, APRS frequencies 2m and 70cm (Analog, not LORA) and FM
  calling frequencies 2m and 70cm (25kHz). The codeplug's callsign selects the country; the
  plans in use are copied into `cpgen-config.yaml` under `bandplans:` and can be edited there
- Repeater input shifts from the band plans (IARU Region 1 2 m, DARC 70 cm for Germany): a
  source that lists a repeater without its input gets it filled in where the output lies in
  exactly one repeater range; otherwise the input stays empty - never guessed

### Queries to public databases via API

To download data from repeaterbook and repeatermap, you need API tokens. All other APIs being used by cpgen work without API keys.

#### Repeatermap

Apply for API here: <https://repeatermap.de/Imprint.php> . Mention that you are using my cpgen application to generate a codeplug.

The response can contain multiple countries. cpgen assigns fixed repeater callsigns to
their country before merging the selected countries' sources and creating alphabetical
zones (`#DL`, `#OE`, `#HB9`, etc.). Existing caches are handled automatically. Callsigns
with unknown or ambiguous allocations are reported instead of being assigned to Germany.

#### Repeaterbook

The exact procedure is still unclear. Information on repeaterbook API keys will be updated here when available.

#### Radioid.net

The API can be used without authentication.

#### Brandmeister

The API can be used without authentication.

#### geoapi.world

The API can be used without authentication.

#### ÖVSV (Austria) and USKA (Switzerland)

The national repeater lists of the Austrian and Swiss clubs, used for repeaters in Austria
and Switzerland. No authentication. ÖVSV data: repeater.oevsv.at, CC BY 4.0. USKA data:
uska.ch. Their frequencies, tones and status rank before the other sources; repeaters they
report as QRT or planned get no channel (by majority, see "Channel generation").

#### DF6AX relay map (Germany)

df6ax.de publishes the DL3EL list (the DARC relay list: FM channels with input frequency and
CTCSS tone) together with what it collects from BrandMeister, DMR+, FM-Funknetz and
EchoLink. No authentication. cpgen uses the DL3EL channels as a normal source and the
network part only to add networks, online state and a missing tone.

#### EchoLink and FM-Funknetz

The EchoLink node list (echolink.org) and the FM-Funknetz dashboard (fmdash.dg7aa.de). No
authentication, refreshed every 4 hours. They only know a node's output frequency, so they
never create a channel; they add the network, the online state and a missing CTCSS tone
(used for uplink and downlink) to a repeater another source lists.

#### SRAL, ukrepeater.net, przemienniki.net, HearHam, ircDDB

No authentication. SRAL (automatic.sral.fi, Finland; non-commercial use only) and
ukrepeater.net (United Kingdom) are national lists. przemienniki.net covers Poland and its
neighbours (partly copies of other national lists), HearHam (hearham.com) the whole world. ircDDB (status.ircddb.net) lists the D-Star repeaters
registered with the ircDDB network worldwide.

#### Open Repeater

Needs a free API key: register on openrepeater.org and enter it in the "Allgemein" tab.
Each key allows 30 requests per day; cpgen asks once per country and cache age.

Every generated codeplug contains a `SOURCES.txt` naming the sources of its repeater data.

Every repeater source can be switched off in the "Allgemein" tab ("Repeater-Datenquellen"),
saved as `repeater_sources: {key: true/false}` in `cpgen-config.yaml`. The "Über" menu and
the About dialog name the sources.

## Channel generation

All available sources are used. API keys might be nessary, see above. Accessible Sources are correlated. Dupes are eliminated, conflicts are determined.

- Conflict in Frequency: When a single source lists more than one frequency per callsign, for each frequency a channel is generated. Otherwise, if a majority of sources lists one frequency, one channel withthis frequency is generated. Otherwise, cpgen Radio decides by source trust for which frequency an channel is generated.
- Status: sources vote. A repeater gets no channel when more sources report it as QRT
  (inactive) or planned than as active; a dashboard seeing it online counts as active. On a
  tie the most trusted source decides. The comparison tab shows every disagreement; a
  click on a row opens all source records, each with a "Daten korrigieren" button that opens
  the source's correction page or a prepared email.
- Conflict in Color Code: If a majority of sources lists one color code, one channel with this color code is generated. Otherwise, cpgen Radio decides by source trust for which color code an channel is generated.
- Only channels for bands and modes are generated that are supported bu the radio. No d-star channels on DMR radios, no 23cm channels on 2m/70cm dualbanders, no 2m channels on UHF Hytera devices.

## Zone generation

Generation and channel-preview dialogs show preparation, Prewarm 1, Prewarm 2, reachability and completed
coverage-zone progress, each with percentage and estimated remaining time. The overall
counter applies to the current codeplug's planned GEO/DOK/Distrikt coverage zones. ETA is
unknown until measurable work completes; cached or skipped stages show 100% and zero remaining time.
Overall ETA uses only completed zones that required evaluation, excluding the count and
duration of whole-zone cache hits and zones without geographic support points or external
repeater candidates. Finished zones still advance the completed-zone counter.
General -> **Ausführliches Generierungsprotokoll** (`verbose_generation_log: false` by
default) enables detailed zone/Rust messages. Progress bars, concise status and warnings/
errors remain available with it off. Progress uses JSON Lines, not parsing of log text;
after updating, rebuild the Rust binary and restart the GUI.

## Contacts and talkgroups

A geo-zone's `read_static_talkgroups` option pins both the talkgroups currently configured
statically on its BrandMeister repeaters and every destination active through those repeaters
during the last 90 days of available Last Heard history.

A geo-zone can enable `collect_heard_contacts` to add radioid.net-known users from
BrandMeister's available Last Heard history. It includes users heard directly through the
zone's repeaters and users heard on talkgroups statically configured on those repeaters,
plus users who spoke through any other repeater on a TG that was dynamically active on a
zone repeater during that period. It keeps at most 90 days and names contacts
`CALLSIGN Firstname`.
Last Heard is fetched at most once per day for each repeater/TG query. Separate daily cache
snapshots are retained for 90 days and combined during generation, so older contacts do not
disappear merely because a busy source's newest 200 events displaced them. Cache Management
can remove snapshots for one day, one repeater, or the complete Last Heard history.

## APRS

## Map

When first viewing the map and after every change, for a full display in the map, click on "calculate channels".

### Radio Horizon

Tools -> Radiohorizont berechnen estimates reciprocal reachability between a known
repeater selected from cpgen's merged repeater lists and a radio location selected on the
map (coordinates can also be entered manually). The last radio location is retained as
local GUI state and restored in both the coordinate fields and map on the next opening;
the last selected repeater is restored as well when it remains in the loaded repeater lists.
The selected repeater supplies its
coordinates, output frequency, and band automatically. The tool draws the effective
terrain as one brown body from N.N., with the radio on the left and repeater on the right,
shows both configured antenna heights above their local ground, and overlays the first
Fresnel zone transparently. It combines free-space loss,
4/3-Earth curvature, first-Fresnel-zone clearance, and recursive Deygout multiple-knife-edge
diffraction. Secondary terrain ridges therefore add loss instead of being ignored after only
the dominant obstruction was evaluated.
Buttons directly to the left and right of the profile open the radio-side and repeater-side
parameters. Both endpoint configurations can be overridden per codeplug; opening the tool
and changing its codeplug selector reloads the merged values for both sides.
The profile's own header legend contains the complete FM link-margin scale and the current
digital sensitivity threshold for each endpoint.
The model first reads only the two endpoint elevations and compares path distance with the
geometric radio horizon from their absolute antenna heights and the 4/3-effective Earth
radius. A path beyond that unobstructed limit stops immediately at 0% quality and 200 dB
total loss; only a path inside the limit proceeds to the detailed Fresnel/Deygout profile.
For zone calculations, distance comes from the support point nearest the repeater while
the conservative endpoint height comes from the zone's lowest support point. If that test
fails, the repeater is rejected immediately and every other grid point is treated as
0%/200 dB without individual terrain or propagation work.
If the repeater terrain itself lies below the zone's lowest grid point, the zone endpoint
instead uses its highest grid elevation for this preliminary decision.
The displayed percentage maps link margin linearly at five percentage points per dB: 0%
at or below receiver sensitivity, 25% at 5 dB, 50% at 10 dB, 75% at 15 dB, and 100% at
20 dB or more. This is an FM voice-quality approximation, not a measured SINAD value and not a
digital-mode cliff model. The tool labels the scale from no connection through strongly
noisy, usable, and good to modeled noise-free. It is an estimate: buildings, vegetation,
local noise, polarization, antenna patterns, and weather are not present in the terrain
model.

For DMR, C4FM, and D-Star the tool additionally shows a digital usability threshold in
each direction: received power below that endpoint's configured receiver sensitivity is
marked not usable, while power at or above it is marked theoretically usable. This models
the digital cliff, but a link directly at the threshold has no fade margin and can still
drop out.

Repeater power, height, and sensitivity are stored under General -> Radio Horizon. Radio
power, cable loss, antenna gain, height, and sensitivity are device defaults under Device
Defaults -> Radio Horizon and can be overridden by each codeplug in its Device Defaults
section. The Radio Horizon dialog selects which configured codeplug/radio to calculate;
frequency always comes from the selected repeater. Power can be specified as ERP, EIRP, or transmitter power
plus cable loss and antenna gain. Presets cover a 15 W ERP repeater (default), 5 W
handheld, 20 W mobile, and 50 W fixed station; cable-loss preset values are editable
430 MHz approximations. Component-based input immediately displays the resulting ERP and
EIRP. Repeater antenna height defaults to 20 m and remains directly
editable. Radio height is selected exclusively from handheld 1.5 m (default), mobile 2 m,
balcony 4 m, roof 8 m, or mast 10/15/20/30/40 m; free numeric input is intentionally absent.
The available choices are stored as `radiohorizon.radio_antenna_height_presets_m` in the
configuration. GUI selection, codeplug generation, and cache precomputation resolve the
same mapping. Changing its names or heights is supported but discouraged: prepared
path-loss entries are keyed by height, so a changed height can trigger expensive terrain
recalculation during later codeplug generation.

Generated GEO, DOK-Voronoi, and Distrikt zones can also add repeaters outside their exact
geographic boundary when the modeled uplink and downlink cover enough of the zone. The
Zones tab configures minimum reciprocal quality (default 50%) and minimum covered share of
the deterministic global H3 resolution-8 grid (default 10%). Boundary cells are weighted by
their actual overlap with the zone. These defaults can be overridden per codeplug;
the candidate search distance is deliberately fixed at 350 km. Terrain path loss is
cached per repeater/grid-point pair; changing a threshold or radio link budget therefore
re-evaluates membership without recalculating unchanged terrain paths.
Coverage progress logs separate hit rates, including hit/lookup counts, for complete relay
reachability results and individual terrain-attenuation values.
Path-loss entries use the stable H3 cell ID rather than rounded floating-point coordinates,
so overlapping zones and different computer architectures address the same global point.
The repeater endpoint is also represented by its H3 cell center, but its terrain elevation
is sampled at the exact reported repeater location. Endpoint and antenna heights are
canonical integer millimetres internally/cache-side and continue to appear as metres in the
GUI. Interior terrain samples retain the DEM's precision. Model version 7 recalculates
older attenuation and zone-result caches while reusing downloaded DEM tiles.
Cache Management reports sizes and separately invalidates attenuation values or cached
zone memberships. It also controls idle Radio Horizon precomputation: enable or disable it,
pause or resume it, and inspect live codeplug/zone progress. Invalidating related caches
automatically starts a fresh plan when background calculation is enabled.
Independent external-repeater checks run concurrently. Worker count follows the available
logical CPU count, leaves one CPU free, and is capped at eight concurrent terrain profiles.
During codeplug generation, repeaters outside the selected radio model's supported bands or
explicit hardware frequency range are removed before any coverage attenuation is calculated.
Selecting one of these zones in Radio Horizon draws the exact zone boundary and its
maximum-distance search outline. All repeaters in that area start gray; after the zone
calculation, blue marks geometric members, green reachable external repeaters, and red
unreachable external repeaters. The map includes a permanent legend.
After the zone calculation completes, the known-repeater selector is narrowed to the
resulting zone members, so any of them can immediately be selected for a detailed
point-to-point terrain profile.
All six content areas have their own draggable divider: information/scale text, map,
selection/coordinates, terrain profile, calculation log, and zone results. Compact text
and control panes scroll internally when reduced, while the dialog's close button remains
fixed outside the splitter.
Four dashed rings around the selected repeater show the theoretical unobstructed geometric
horizon for 500, 1000, 1500, and 2000 m height differences. Their legend entries include
the resulting radii; these guides deliberately ignore terrain and other obstacles.

## Roadmap

See [TODO.md](TODO.md) for the current roadmap/task list.

## Contributing / AI agents

See [AGENTS.md](AGENTS.md) for repo conventions, [ARCHITECTURE.md](ARCHITECTURE.md) for how
the pieces fit together, and [DECISIONS.md](DECISIONS.md) for why they fit together that
way. [CHANGELOG_AI.md](CHANGELOG_AI.md) tracks AI-assisted changes.

The AT-D878UV family uses the operator-supplied `anytone_templates/d878uv/OptionalSetting.CSV`
preferences. During export, `Start_Char` and `Start_Char2` in every AnyTone OptionalSetting
file receive the codeplug callsign and device ID, respectively. Other models retain their existing
OptionalSetting templates; compatibility of these 878 preferences with the 868/578 is
unverified, and the 890 has a separate format.

Under **Device defaults -> AnyTone**, **Import Optional Settings** defaults to off
(`anytone.import_optional_settings: false`). `OptionalSetting.CSV` is still generated,
but omitted from `Anytone.LST` unless enabled. Importing it can set the startup banner
with callsign/device ID, but resets all programmable key assignments to Off in CPS.
The GUI and enabled generation runs show this warning.
