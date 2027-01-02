# AI-assisted changelog

A curated, human-readable log of AI-assisted (Claude Code) work on cpgen, grouped by theme
rather than one line per commit - `git log` already has the full, exact commit history if
you need that level of detail. New entries go under "Unreleased"; when a release is tagged,
rename that heading to `## vX.Y.Z (date)` and start a fresh empty "Unreleased" above it -
`.github/workflows/release.yml` reads the section matching the pushed tag's own name
directly as that GitHub Release's body (see DECISIONS.md #21), so the rename has to happen
before the tag is pushed, not after.

## Unreleased

## v0.0.45 (2027-01-02)

- **Cut-off help text** under the IP address field of the radio transfer fixed.
- **Reachability with the radio's real power.** The calculation which repeaters reach a zone takes the
  highest level of the codeplug's radio, separately for 2 m and 70 cm, instead of always 5 W. The new
  switch "Use the radio's highest power" in the Radio Horizon device values turns it off. A power you
  entered yourself stays, and a radio without known watts keeps 5 W. Zones can therefore gain some
  repeaters with this version.
- **The shipped DOK list fits every transmit power.** It now holds path losses and not just who is
  reachable with 5 W. DOK and Distrikt zones stay fast with a mobile radio, a gain antenna or another
  minimum quality; only another antenna height is still computed on your machine. Codeplugs that differ
  only in power share their own results as well.

- **Codeplug over the network.** RadioFoundry radios have the new port "Network (IP)" in the Actions
  tab: type the address and transfer, check, back up and restore as on the cable. It reaches a radio
  on the network by USB network adapter or PPP (UDP port 3334), and a radio at a router or small
  computer that passes the serial port on (ser2net, address with port). The direct way is tested on a
  real AT-D578UV, the serial server only against an emulated radio.
- **Clear message when no radio answers.** A cable without a radio now says so after 5 seconds. It
  used to wait 40 seconds and report a radio that did not come back after a restart.
- **Radio Horizon cache files are written again when Windows holds them.** A virus scanner or a
  second cpgen window reading the file no longer stops the calculation ("WinError 5").

- **Transmit power per codeplug.** The codeplug's settings have a new line "Transmit power:" with the
  levels of the selected radio. All channels use the chosen level; the default is the highest. OpenGD77
  channels therefore change: until now they followed the level set on the radio ("Master"), now they
  transmit at the highest level (P9) unless you choose another. PMR446, Freenet, LPD433 and business
  radio keep their allowed power.
- **Automatic transmit power for fixed stations.** "Transmit power:" can be set to "Automatic (fixed
  place: by reachability)": each repeater of a fixed-station zone, or of a geo zone with one point and
  at most 2 km radius, gets the lowest level that still reaches it with 10 dB in reserve, all other channels the highest. Check the antenna height, gain and
  cable loss in the codeplug's Radio Horizon settings first. Not available on the VR-N76.
- **Watts per power level in the device properties**, separately for VHF and UHF. PMR446, LPD433 and
  business radio now also pick their level by watts on AnyTone and Hytera radios.
- **Wizard: fixed station or mobile/handheld radio.** The New Codeplug Wizard now asks how the radio is
  used. For a fixed station it asks for the coordinates or locator, typed or picked on the map, and
  builds one geo zone there with the nearest repeaters, nearest first, until the radio's zone is full.
  For a mobile or handheld radio everything stays as it was. Any geo zone with one point can be
  switched to this in its settings ("Fixed station").
- **No more talkgroup 9990.** BrandMeister's echo test is a private call and stays in the codeplug as
  the contact `*9990 Parrot` (until now `BM Parrot`), now the first entry of the contact list; cpgen also wrote it as a talkgroup, because the Last Heard history lists
  the target of private calls too. The same goes for 262997 and for stations that were called directly.
- **Choose the modes of a RadioFoundry codeplug.** Not every firmware build contains all modes, so the
  codeplug's settings have a new line "Generate channels for:" with DMR, C4FM, P25 and NXDN. DMR and
  C4FM are on, P25 and NXDN off: an existing codeplug loses its P25 and NXDN channels with the next
  generation until you tick them. Without DMR the codeplug is FM only, because the firmware has the
  other digital modes only together with DMR.
- **Roaming zones and scan lists are no longer split by country without need** (AnyTone). cpgen
  checks every repeater's input frequency against all the countries involved: if all are allowed
  everywhere (Germany with France, Austria, the Czech Republic, ...), it stays one list, and the
  radio also roams across the border. Denmark, with its smaller 70 cm band, still gets its own. The
  log names the reason for each split.
- **Business radio: power by the allowed limit.** A transmitting channel gets the highest level that
  keeps the frequency's allowed radiated power with your station's antenna, instead of always the
  lowest; the log names both. A radio whose levels are not known in watts (VR-N76)
  keeps the lowest. APRS is off on business radio, PMR446, Freenet and LPD433 channels.
- **PMR446 and LPD433 power set by the allowed limit**, assuming a 40 cm rubber whip antenna:
  PMR446 channels now use the 500 mW level where the radio has one. LPD433 allows 10 mW, which no
  radio with known levels reaches: it gets the lowest level, and the log warns. OpenGD77's CSV kept
  license-free and business radio channels at master power and gave them an APRS channel; both
  are fixed. The VR-N76 sent on them at high power; now low.
- **Repeater coordinates in OpenGD77 and RadioFoundry codeplugs**, for distance, direction and
  sorting on the radio. Not for simplex channels, personal hotspots and estimated positions.
- **VR-N76: the APRS channel is muted.** Not yet tried on a real radio.
- **VR-N76: the Bluetooth transfer sets the side keys**: upper key A/B, long
  dual channel; lower key channel/VFO, long 1750 Hz tone burst. The checkbox in the codeplug's settings keeps your own; the backup
  holds the old keys. Not yet tried on a real radio.
- **Standard key assignment on RadioFoundry radios**, set with every codeplug transfer: the key
  below PTT switches A/B (long: dual watch), the other side key sends the 1750 Hz tone burst
  while held, the top key switches the monitor (long: scan). It replaces the assignment on the
  radio; a checkbox in the codeplug's settings keeps your own. The README lists which radios
  have it. Not yet tried on a real radio.
- **CTCSS tones without their decimal are completed.** Some sources write 118 for 118.8 Hz
  (DF6AX: a third of its tones). cpgen now reads such a whole number as the standard tone it
  stands for, so it no longer counts as a contradiction and never reaches a channel as an
  invalid tone. The detail window shows the source's own value: "118.8 (source: 118)".
- **Downloaded lists are kept 30 days by default (was 90), at least 14.** "Max. Cache Age" no
  longer accepts less than 14 days; a smaller value in the configuration file counts as 14. The
  national lists and HearHam now follow this setting too, instead of being downloaded daily.
  ircDDB (24 hours), EchoLink and FM-Funknetz (4 hours) stay as they were. A configuration
  that already contains 90 keeps it.

## v0.0.44 (2026-12-27)

- **README: how cpgen uses each API, and the load it causes**: per service the request, how
  often it is made at most, its size, the pauses and what happens after "too many requests",
  with measured numbers. Corrected on the way: the national lists, HearHam and ircDDB are
  refreshed after 24 hours, not after `max_cache_age_days`, and the background does fetch
  Last Heard, talkgroups and contact names ahead.
- **Countries with alphabetical zones can be shown like a zone.** The channel map lists them under
  "Countries": a tick draws the border and the country's channels. "Zones in the codeplug → table"
  has one row per country with the channels of all its alphabetical zones.
- **"Transfer codeplug" is bold**, as the main action of the "Actions" tab.
- **Firmware dialog: the changes behind "33 changes", and one date format.** "Show changes…" lists
  what the newest RadioFoundry version has over the radio's, with descriptions. The radio's
  version and the newest one show their dates alike, in local time.
- **Clear message when no radio answers on a port.** Instead of "read 0x0: short reply" cpgen names
  the port and says when it only sends the request back (radio off, or the wrong port).
- **Better choice when the contact memory is full.** Heard stations are ranked by how often and
  how recently they were heard, not by number alone. If the repeaters' talkgroups alone do not
  fit, the least used ones are left out (never static ones) instead of refusing the codeplug.
- **Progress and ETA above the channel map.** While a codeplug's channels are calculated, the line
  above the map shows the zone, the step, a bar and the remaining time.
- **No more refusal with 1025 of 1024 contacts.** Contacts that channels bring themselves (the DMR
  calling channel's TG 99, business radio) were not counted when the heard contacts were cut to fit.
- **"Install codeplug…" in the context menu of a codeplug's tab.** It generates the codeplug (unless
  its files are current) and opens it directly on the "Actions" tab.
- **"Calculate Channels" is much faster for codeplugs with BrandMeister zones.** It no longer asks
  BrandMeister who was heard where; only generating needs that.
- **The channel map is filled when you open a codeplug.** The background computes the channels of
  every codeplug ahead; without a result, opening the tab computes it at once. The last result is
  kept over a restart, also after a night or an update of cpgen (the button then shows its date).
- **Notice instead of an empty map.** After a configuration change the map keeps the old result
  and says that a new calculation is needed, with a "Recalculate" button.
- **cpgen says when it can be closed.** The status bar shows whether the background still
  fetches data or generates codeplugs, and when everything is there.
- **Close now, finish anyway.** Closing cpgen while the background still works offers to finish
  in a minimized window and then quit by itself. Opening the window again cancels that.
- **Copy settings to several codeplugs at once.** "Copy settings to…" now has a list of targets
  to tick. Codeplug settings and device defaults are no longer ticked at first.
- **Talkgroups and contacts from DOK and Distrikt zones.** The talkgroups of the BrandMeister
  repeaters and the stations heard there were read for geo-zones only, so a codeplug made of DOK
  zones had almost no contacts. Two new options in "DOK zones (Voronoi)" do it for all DOK and
  Distrikt zones of a codeplug (on by default; many zones mean many queries at first).
- **Radios with 1024 contacts get the talkgroups that matter.** BrandMeister's list (over 1800)
  does not fit, so OpenGD77, RadioFoundry and Hytera codeplugs got none of it. They now get the
  worldwide ones, those of your own country and of the countries of the codeplug's repeaters.
- **Building a codeplug no longer waits for the daily Last Heard queries.** The background
  computation already fetched Last Heard and DMR IDs once a day, but only while the program was
  open; the first build of the morning then queried everything itself, several minutes. A build
  now uses the last known data (at most a week past its due date) and the background fetches
  today's right after the build, before anything else, so it is usually there before the
  program is closed again. Repeaters, talkgroups and DMR IDs never fetched before are still queried
  at once. The command line and the MCP server work as before.
- **Plainer note about zones that take long to calculate.** It now says what cpgen works out,
  that this is slow only the first time, and what is faster, without technical terms.
- **Codeplugs with many zones are built about ten times faster.** Zones and channels of a
  large DOK codeplug took over 5 minutes although everything was cached; now about half a
  minute, and 5 to 9 seconds when it is built again in the same session. The distances from
  thousands of repeaters to each part of a zone and the hexagons of a zone are computed in one
  step instead of one by one, and finished results stay in memory for neighbouring zones,
  other codeplugs and the next run. The codeplugs themselves are unchanged.
- **The program window no longer collects gigabytes of memory.** Loaded path losses stayed
  until the program ended. They now take about a seventh of the space and have a limit that
  depends on the installed and the free memory; after 15 minutes without use everything is
  given back. New setting in expert mode: General -> "Interim results in memory" (Automatic
  or Off).
- **Full roaming lists for DOK and Distrikt zones over the zone size.** The roaming members
  were chosen before the zone was cut and lost those the cut removed, so a list could hold 17
  repeaters although 31 fit. They are now chosen from the repeaters that stay.
- **Roaming lists are cut like zones and scan lists.** A roaming list over the radio's limit
  keeps the repeaters that cover the most of the zone (or the nearest, as set under "Cut full
  zones by"). Before, an OV or Distrikt zone kept those at one end of its area, and a circle
  stopped the generation. The log and the zone's tooltip name what was left out.
- MCP server: `list_devices` and `get_device` show the supported radios and each codeplug's
  radio with all device limits; `set_device` proposes another radio for a codeplug.
- MCP server: `zone_repeaters` tells how many repeaters each geo, DOK and Distrikt zone has
  before and after splitting and cutting, and how many of them can be and are in scan and
  roaming lists. The numbers are stored with every generation, so the answer is immediate.
- **A codeplug over the radio's limits is built in two passes instead of up to 24.** cpgen
  counts from the first build how many channels and zones each country needs, picks the
  countries that fit and builds once more. Before, it built everything again for every
  country it cut and for every country it tried to take back. The countries kept are the
  same.
- **Hytera and VGC radios no longer cut countries for nothing.** They get no country zones,
  so cutting a country never freed a channel. A codeplug that is too full there is refused at
  once, with the advice on what to make smaller.
- A cut country's repeater frequencies no longer come back as OV simplex channels.

## v0.0.43 (2026-12-26)

**Fixed: repeaters sharing a mast could be shown kilometres away on the map.** Their markers
are now placed again from the real position after every zoom (DECISIONS #684).

**Tidier interface.** Sections are cards with bold titles, input fields are as wide as their
content, margins are the same on every page, and the toolbar has two rows with one highlighted
main button. Colors follow the system's light or dark theme, so hints, warnings and conflict
rows stay readable in the dark one. A codeplug section using the global settings is marked
"(same as global)". The source comparison no longer shows huge, seemingly empty rows (DECISIONS #683).

- The generation window shows the steps after the last zone (building channels and zones, looking up contacts) as running, instead of standing on "57/57 100 %".
- Generation progress bars all have the same height (styled and native Windows bars were mixed).
- NXDN ID dropdown on a RadioFoundry codeplug's page: with several NXDN IDs at radioid.net, pick the one the radio sends, as for the DMR ID.
- Retrying countries cut for capacity now shows its own progress ("Retrying reduced countries 3/6") instead of standing on the last zone, and stops on an interrupt.
- RadioFoundry codeplugs get P25 and NXDN calling channels ("P25 CALL 2M", "NXDN CALL 70CM") on the IARU digital-voice calling frequencies.
- Stopping a background generation no longer hangs after the last zone: the BrandMeister and radioid.net lookups that follow now stop on the interrupt.
- RadioFoundry NXDN channels send the callsign's NXDN ID from radioid.net. Without one the unit ID is 1 and the generation warns what that means and how to request an NXDN ID.
- RadioFoundry codeplugs get P25 and NXDN channels for every repeater a source lists with the mode (RepeaterBook, HearHam, przemienniki.net, UK Repeater, SRAL), in the Codeplug Editor's YAML and in cpgen's own transfer. NAC, RAN and NXDN rate are the editor's defaults for a new channel (P25 NAC 293; NXDN RAN 1 sent, every RAN received), since no source lists them. NXDN runs at 4800 bit/s, the rate of MMDVM hotspots (WPSD, Pi-Star) and the NXDN reflector network.
- Cache files written by two processes at once (GUI and CLI, two GUIs) no longer fail on Windows with "PermissionError: [WinError 5]" while the other one reads the file; the write is retried for up to 3 s.
- GUI screenshots in README and QUICKSTART renewed; README shows Tools > AI integration.

## v0.0.42 (2026-12-26)

- [RadioFoundry](https://radiofoundry.org) and [OpenGD77](https://www.opengd77.com) qdmr YAML: a DMR channel's own contact is kept. Before, every channel sent to the default talkgroup (TG 8), the DMR calling channels' TG 99 and business radio contacts included.
- The FM calling channels are named after their mode and width like the digital ones: "FMW CALL 2M" and "FMW CALL 70CM" (25 kHz wide). On the VR-N76 (10 characters) they are "FMWCALL2M" and "FMWCALL70".

## v0.0.41 (2026-12-26)

- RadioFoundry: backup, install, restore and satellites first check that the connected radio is the codeplug's model (the board name the radio reports); another radio is refused before anything is read or written.
- DMR simplex channels on TG 99 (the DMR calling channels, manual simplex channels on TG 99) get their own receive group "Simplex" with TG 99 instead of "BM Pinned", so a radio that filters by receive group plays simplex calls.
- New calling channels for digital voice: "DMR CALL 2M/70CM" (CC1, TS1, TG 99 "Simplex") and "C4FM CALL 2M/70CM" on the IARU Region 1 digital-voice calling frequencies 145.375 and 433.450 MHz, placed like the FM calling channels; only for radios with that mode.
- RadioFoundry YAML: C4FM channels carry the editor's YSF block (C4FM, transmit allowed) and the YSF callsign, so an import in the RadioFoundry Codeplug Editor no longer makes them receive-only DMR channels.
- Background run with everything cached is much faster: coverage shares are cached per repeater (a cut pass with fewer repeaters computes nothing again) and the cache check reads a compact binary index. The old 2.1 GB JSON index is deleted.
- Progress bars that count radio links are green while links are computed and blue while they only come from the cache.
- Background codeplug generation shows its bar again, with the codeplug, the zone count and the ETA.
- OpenGD77 transfer: every zone stays on the channel it was on (by name), instead of starting at its first channel again; on the GD-77 family the radio saves its current channels first.
- A click on the background progress bar opens the background log, as the Log button does.
- Coverage share: after each zone's Rust run only that zone's path-loss caches are read again, not every loaded one (saved about 45 s per zone in a background run with everything cached).
- RadioFoundry transfer: the radio is put back on the zone, channel or VFO and the dual watch it had before, found by name in the new codeplug. A dual watch across two zones can't be set over the cable: the selected channel is set, the report names the pair.
- RadioFoundry transfer: the roaming/APRS step and the radio settings backup no longer fail
  with "radio did not select zone … within 3 s" while the radio sends on its own (APRS
  beacon, ARS); the zone request is repeated until the radio takes it.
- Background status: "Hintergrund fertig" when everything is computed and every codeplug
  is current, "Hintergrund: erzeuge `<codeplug>`" while it generates one, "wartet" while
  foreground work runs, "ruht" before anything was started.
- A manual generation no longer waits minutes for a background codeplug that is drawing
  its PDF; the wait message names that codeplug.
- OpenGD77 CPS download button: the tooltip says what the CPS is still needed for
  (firmware update; loading the codeplug, faster with "Transfer codeplug").

## v0.0.40 (2026-12-26)

- Cable transfer for the OpenGD77 GD-77, GD-77S, DM-1801 and RD-5R (MK22): EEPROM and
  flash written over their own wire paths. Before writing, cpgen checks that the connected
  radio is the configured type (e.g. an RT3S on a GD-77 codeplug is refused).
- RadioFoundry: new button "Hand over storage…" for a radio whose settings area still
  holds another firmware's data (it refused every write: codeplug, C4FM channels,
  satellites). It backs up the old content and the calibration first. A transfer to such
  a radio now says why it fails, and the satellite install says when the firmware has no
  satellite store.
- Firmware dialog and cable tab: a link to download the OpenGD77 CPS.
- Cable actions read the port list again before opening the port, so a swapped radio on
  another COM port is found.
- A read-back error names the addresses that differ.
- DF6AX list: no longer marks repeaters as EchoLink (e.g. DB0BT 70 cm).
- OpenGD77 cable transfer: the boot melody becomes the callsign in Morse (about 22 WPM,
  the nearest the radio's 27 ms grid allows to 25 WPM).
- GD-77, GD-77S, DM-1801 and RD-5R cable transfer fixed: backups and the kept bytes were
  read from the radio's flash instead of its EEPROM, and a transfer wrote the start of the
  radio's own settings block, so an aborted transfer reset every setting ("Settings
  update"). Both now match the official CPS; the quick keys no longer fail the read-back.
  Backups made on these radios before this fix are no EEPROM images.

- "Transfer codeplug" also installs the chosen satellites with fresh orbital data (TLEs).
- DOK and Distrikt map selection: a click no longer jumps back to the start zoom.
- The map selection named the radio "unknown" for radios without scan lists, which also
  lost their roaming limits; in the global zones it now says that no single radio applies.
- Background log of all DOKs: says that each cell takes the shipped list's verdicts and
  computes only the repeaters it does not know, and counts both; per OV zone one line with
  its repeaters and how many were computed anew.
- Radio Horizon settings (global and per codeplug) warn when the values differ from the
  defaults: no precomputed DOK data exists for them, so the calculation is much slower.
- Manual channels can be C4FM (a channel only on radios with C4FM, e.g. RadioFoundry).
- Switching between codeplugs keeps the open sub-tab (Zones, Contacts, ...).
- A manual channel named like a channel from the databases gets a `!` in front, and the
  log says so. The manual channel dialog explains how the channel gets into zones.
- The background precalculation of all DOKs skips the Radio Horizon parameters of
  codeplugs without DOK or Distrikt zones - with one such codeplug it took twice as long.
- README: hotspot zones (own, other people's, which networks) and manual channels in detail.
- Manual channels: new option "Calling frequency" (the channel is placed like the band plan's calling channels, not by its location) and checkboxes to pin a channel to GEO, DOK and Distrikt zones of the current configuration; a cut never removes a pinned channel.
- Background progress: the time left now appears even while you work in the GUI (only
  running time counts, across the restarts each map or generation causes); the tooltip
  explains what came precomputed and what is computed again, and why. Radio properties:
  which radios of the same manufacturer have the same ones. APRS SSID: the choices follow
  WB4APR's "APRS SSID Recommendations", with hints and the source in the tooltip.
- Zones too big for the radio: OpenGD77 (incl. GD77s) no longer cuts them off silently when
  writing the CSV; generation stops with a hint, as on every other radio (e.g. a hotspot,
  license-free or business radio zone). Business radio channels never go into a roaming
  list. The proposal to turn a full OV zone into a geo circle is gone: a full OV zone stays
  an OV zone and is cut by coverage share or by distance from its OV site. README: "When a
  zone is too big for the radio" describes every zone type as it now works.
- Radio Horizon: the check for uncached links before a zone's precomputation reads a small
  per-repeater index instead of each multi-megabyte cache file - about 4 times faster
  (a cached zone of 260 repeaters: about 10 s instead of 40 s).
- Background progress bar: says the percentage is the overall progress, which pass runs
  (codeplugs or all DOKs) and the time left. Codeplug-Einstellungen: the radio's properties
  (channels, zones, contacts, scan lists, roaming, GPS, APRS, satellites, ...) beside the form.
- Satellites tab: the altitude field is back; a click on the map fills it from the Copernicus terrain model. RadioFoundry needs it entered once on the radio.

## v0.0.39 (2026-12-25)

- Satellites: a RadioFoundry radio gets the fixed position from the Satellites tab with the install; the altitude field is gone.
- Business radio table: parameters a row's mode does not use (tones on DMR, colour code/slot/contact on FM) are grey and locked.
- Satellite position picker: the clicked point shows as a red circle instead of a broken marker image.
- MCP: switch a geo zone on/off, set DMR ID and APRS settings, add, copy and remove
  codeplugs; transmitting on license-free bands cannot be switched on from there.
- PDF: business radio zone on a page of its own with the legal frame and "receive only"/
  "allowed" per channel; DCS tones shown.
- "+ Neuer Codeplug" is now a "+" right behind the last codeplug tab, no row of its own.
- Firmware dialog (OpenGD77): explains the chosen file - radio, "_Japanese", "_10W_PLUS";
  no separate GPS firmware. Section tabs of a codeplug stand out more.
- GUI: the three tab levels (global, codeplugs, settings per codeplug) look different: filled
  main tabs, folder tabs with an accent line, flat underlined section tabs.
- Firmware dialog: the RadioFoundry web flasher opens in Chrome or Edge, not in a default
  browser without WebSerial; with neither installed, cpgen says how to install Chrome on
  this system.
- Business radio: marine channels come with short names saying their use (`16 NOTRUF`,
  `72 SPORT`, `61 BORKUM`); 20 kHz assignments are programmed as 25 kHz channels.
- Satellites tab: own fixed position (latitude/longitude fields or a map), required before
  an install on a radio without GPS; cpgen shows what to enter on the radio. README: why
  a radio needs the time and its position for the passes.

## v0.0.38 (2026-12-25)

- Satellites on OpenGD77: the radio's clock is set again once the radio is back from the
  save-and-reboot after the install, so it survives on radios that lose time in a reboot.
- Business radio: DCS (OpenGD77, RadioFoundry) and DMR timeslot and contact per channel; the
  contact is added to the contact list within the radio's limit. Fix: AnyTone digital
  non-amateur channels transmitted at "Turbo" instead of the lowest power.
- MCP/assistant: business radio is never configured from there - every proposal touching it
  (also via the old marine flag) is refused.
- Business radio GUI: "Betriebsfunk aktivieren" (expert mode, with a notice), tabs "Betriebsfunk
  (global)" and per codeplug with every known frequency, own channels, CTCSS and colour code;
  ticking "Senden" warns by the radio's conformity. Marine VHF moved from the license-free
  zones into it (old configs migrate by themselves). FEATURES: "Business radio: the legal frame".
- Satellites: each line shows the age of its orbital data, marked past 14 days and "too old"
  past 30; the list uses the tab's width in columns; an install always downloads data at most
  10 minutes old; the install button is bold and the dialog's log uses its height.
- Serial port (and VR-N76 Bluetooth radio) remembered per codeplug.
- Business radio (Germany, backend): known VVnömL frequencies in `data/betriebsfunk-de.yaml`,
  config `business_radio:` (global, per codeplug override), zone `/BETRIEBSFUNK`, never in a
  scan list, lowest power with a warning on the allowed maximum. GUI follows.
- README and QUICKSTART (both languages): a disclaimer - not fully tested, use at your own risk,
  check everything before use, no warranty, liability limited as far as the law allows.
- Band plans: 2 m APRS for Mexico (144.390 MHz) and South Korea (144.620 MHz). India has no
  national APRS frequency; set your regional one under "bandplans:".
- przemienniki.net's copies of ukrepeater.net (UK) and SRAL (Finland) no longer count as a
  second vote next to the original in frequency and status majorities.
- A route split by country that leaves a country and comes back gets one zone per pass, in
  route order (`+TOUR DL-1`, `+TOUR OE`, `+TOUR DL-2`), instead of one zone for both ends.
- The cache of merged repeater lists no longer grows without limit: at most four lists per
  country, and any list not used for two days is deleted.
- WIRES-X is a C4FM network, never FM: a repeater with a WIRES-X node gets a C4FM channel
  named after it (`DB0ABC-70WIRES-X`) instead of a WIRES-X label on its FM channel.
- Every radio now records whether its EU declaration of conformity covers business radio
  (README device table): AnyTone, OpenGD77 and RadioFoundry radios do not, Hytera is taken
  as approved, the VR-N76 is unknown. Groundwork for the business radio transmit warning.
- RadioFoundry: a channel whose TX lies outside the board's transmit ranges (from the
  RadioFoundry board sources) becomes RX only, with a warning.
- Satellites tab: a status dot per satellite (AMSAT, latest day) and "Alle an"/"Alle aus".
- License-free zones: "ⓘ" with the key points of the general assignment (Freenet
  Vfg. 45/2025, PMR446/LPD433 Vfg. 91/2025) and an opt-in "Senden erlauben (in DL verboten)"
  per band with a warning; such channels get the lowest power, no APRS and no roaming.
- Hytera: the "APRS-Talkgroups" settings now set the radio's "Control Center ID" (GPS/RRS
  report target) in the CPS automation instead of the fixed 262999.
- Map: new group "Scanlisten" in the zone list (every radio with scan lists, e.g. Hytera);
  the legend no longer covers the map credits.
- With auto-save on (also in expert mode), generating saves the configuration at once
  instead of asking first; only expert mode with auto-save off still asks.
- Satellites for RadioFoundry and OpenGD77 (STM32 radios): pick FM satellites in the
  codeplug's "Satelliten" section (bands, modes and capacity of the radio; AMSAT status per
  day), install them with fresh orbital data without the codeplug - from that section, the
  codeplug viewer's Actions or the codeplug tab's context menu. OpenGD77 also gets its clock
  set. New device property: number of satellites (README device table). The selection has
  its own codeplug tab "Satelliten".
- Firmware update check for RadioFoundry and OpenGD77 radios ("⬆ Firmware aktualisieren…"
  in the Actions tab and the codeplug tab's context menu): reads the radio's version and
  compares it with upstream. Then it opens RadioFoundry's web flasher in update mode, or
  downloads OpenGD77's firmware and donor file from their original sources with the CPS
  loader steps. cpgen flashes nothing itself.
- Licenses: every package (zip, setup, dmg) now carries cpgen's LICENSE, the LGPL-3.0 text
  for Qt and THIRD_PARTY_LICENSES.txt with the license texts of all bundled Python packages,
  Python and the Rust crates. The setup shows the GPL before installing. The About dialog
  has "Lizenzen Dritter…" and "Über Qt…" and names Copernicus DEM, GeoNames and the APRS
  symbols. THIRD_PARTY_NOTICES.md lists the data, assets and formats cpgen builds on.
- New AnyTone model AT-D168UV.
- Cutting a full zone by coverage share uses the same fine cells and path losses as the
  reachability check; the shipped DOK list carries per-cell coverage counts, so OV and
  Distrikt zones usually need no computation for it.
- The zone list's tooltip names the channels a cut took out of a zone or its scan list.

- C4FM channels are named with "C4" (`DB0BT-70C4`), not "C4FM".

- RadioFoundry codeplugs get C4FM channels by default; a full zone is cut by coverage share
  instead of needing C4FM named in the mode filter.

- Radios without analog APRS (Hytera, RadioFoundry MD-380/RT3) keep the band plan's APRS
  channel as a listening channel; the PDF notes below the table that the radio itself sends
  no position reports and decodes no APRS.

- Scan lists over the device's member limit are now cut by the same rule as a full zone
  (coverage share, then distance) for geo, DOK and Distrikt zones; the cut channels stay in
  the zone. The status bar counted every zone channel as a scan-list member (136/31 on a
  Hytera); it now counts the real members.
- Hytera (and every model without a GPS roaming table) no longer gets GPS roaming zones from
  a selection made for another device.

- AnyTone: "Send APRS via" (analog / DMR / both) sets every channel's APRS report type;
  default analog on every channel.
- Without a configured BrandMeister APRS talkgroup, cpgen takes the gateway of the
  callsign's country (262999 for a DL callsign).
- A source position far (over 30 km) outside the repeater's own country is ignored when
  merging: HearHam had put the Sardinian IR0EO near Mannheim, into the DOK zone -A07KARLSRUHE.
- FM-Funknetz is abbreviated "FN" in channel names (was "FFN").
- OpenGD77 cable backups are named `opengd77-...bin` instead of `radiofoundry-...bin`.
- DOK and Distrikt maps show the channels per zone against the radio's limit, recalculated
  in the background after each click.
- Full geo, OV and Distrikt zones are cut instead of refused: by default the repeaters the
  fewest of the zone's hexagons reach go first (Radio Horizon), or the farthest (zone
  setting "Cut full zones by").
- RadioFoundry: new codeplug setting "Send APRS via" (analog, DMR to BrandMeister, or both),
  set on the radio by cpgen's transfer.
- RadioFoundry backups also save the radio's own settings (roaming per zone, APRS region,
  frequency, send-via) next to the image, and "Restore backup…" puts them back.
- DOK and Distrikt map pickers name the device and whether it has DMR roaming, GPS roaming
  and scan lists.
- Help menu: "Roadmap" shows the open and done work (TODO.md).
- MCP server: `list_zones` and `get_zone` show every generated zone and its channels;
  `zone_options` and the new `propose_change` operations set any zone setting, switch
  roaming/GPS roaming/scan list per zone, and add or remove geo, OV and Distrikt zones.
- RadioFoundry C4FM: with C4FM in the codeplug's mode filter, every C4FM repeater gets a
  C4FM channel; cpgen's transfer writes it as one (and the YSF callsign).
- RadioFoundry transfer checks the APRS frequency the radio uses afterwards; if it is not
  the codeplug's (the firmware keeps North America the first time), cpgen explains why and
  offers to set it.
- RadioFoundry radios get DMR roaming zones: the codeplug viewer's transfer switches
  roaming on for every cpgen roaming zone on the radio (and off for the others), with the
  zone's BrandMeister channels as sites.
- After cutting countries for the radio's capacity, each cut country is tried again whole:
  a small country after a big one in the list is no longer lost (RT3S: Austria, Switzerland
  and Czech Republic back, 986 of 1024 channels).
- A country cut down for the radio's capacity no longer gets country zones holding only
  the repeaters of the geo/OV zones again (RT3S: 38 zones down to 13, same channels).
- Too many zones for the radio now drops countries the same way as too many channels,
  instead of refusing the codeplug (RT3S: 72 zones at a 68-zone limit was refused).
- RadioFoundry (GD-88): a successful generation no longer shows as failed (red) in the
  codeplug viewer, so its "Aktionen" tab with the USB transfer is there again.
- A DMR repeater listed on several networks (same color code) gets one channel instead of
  identical ones: `DB0FHC-70BMDMR+`. Analog entries on the 2 m APRS frequency (digipeaters)
  and shift typos with a correct twin entry no longer become channels.
- A slash (or another character no folder name may hold) in the device name no longer
  skips the codeplug: it is generated into a folder with "-" instead (GD77/RT3S ->
  DB9CR-GD77-RT3S). Before, the old files stayed on screen as if just generated.
- OpenGD77 on the RT3S, MD-9600, DM-1701 and MD-2017: the "Actions" tab writes the
  codeplug into the radio over USB, like RadioFoundry (same protocol). Tested on an RT3S.
- Recommendations: an OV zone too big for the device's zone can become a geo-zone around its
  cells, sorted by distance, so the farthest repeaters are cut.
- "Länderzonen auf Kanäle beschränken …" is greyed with a note when the channel memory
  already cut the countries to the repeaters of other zones.
- Switched-off geo-zones no longer show up in the map and its zone list (snapshot and live
  preview); they were never generated.
- The overview's capacity tooltips list every zone, roaming zone and scan list with its
  size, largest first, and mark the ones over the limit - not only the largest.
- The zone table of a refused codeplug shows the device order (country zones ascending)
  instead of sorting by name descending.
- Toolbar switch "Precompute all DOKs" (default) / "Precompute codeplug zones only": the
  background then computes every DARC OV cell too and adds the repeaters from your
  API-key sources (RepeaterBook, repeatermap.de) to the shipped DOK list, so DOK zones of
  any neighbour degree come from the cache.
- RadioFoundry: every radio RadioFoundry lists is offered, unfinished ports included (GD-88,
  DM-36, AT-D878UV, GD-77/GD-77S, AT-D890UV, AT-D168UV, MD-2017, DB40-D, AT-D868UV,
  DMR-6X2), with a warning. The "Actions" tab writes the codeplug into the radio by USB or
  programming cable at the push of a button, with a backup first and a read-back check;
  backups can be restored. Tested on a GD-88. "Find port…" identifies the radio's port by
  asking to unplug and replug the cable.
- New manufacturer RadioFoundry (open firmware, radiofoundry.org): DM-32UV, DM-1701/RT84,
  DM-1801 Pro, DB25-D PRO, MD-380 (UHF or VHF image), MD-UV380/RT3S, MD-9600/RT90,
  AT-D578UV and RT10, with the firmware's own limits (1024 channels, 68 zones of 80,
  1024 contacts, 16-character names). Output is one qdmr YAML file for the RadioFoundry
  Codeplug Editor; the "Actions" tab shows the steps.
- "Calculate Channels" and the generation log say per zone and per codeplug how many
  repeaters the shipped DOK list does not cover and why: only in sources the list was not
  built from (counted per source, e.g. repeatermap.de, RepeaterBook), or another
  callsign/band or new.
- The merged repeater list is stored once per country for all codeplugs; a codeplug's own
  manual channels are added afterwards. Codeplugs with different own channels no longer
  merge every country again. The geo-zone and source maps use the same stored list.
- Geo-zones take over the repeaters that an OV cell lying wholly inside them already reaches
  (shipped DOK list or an own result) instead of computing them again.
- "Calculate Channels" and the generation window warn about computing-intensive geo-zones
  and say what is faster: in Germany an OV zone with neighbours, abroad a smaller radius or
  radio coverage off.
- A restart after a program change merges the country repeater lists again only when code
  the merge runs changed, not for every edited file.
- General tab, data source access: each source has its own "Check" button in the table.
- Open Repeater: after a refusal (daily quota of 30 requests used up, HTTP 429) a country
  waits a day instead of 6 hours. A shift given in kHz (Italy: 5000) is read as kHz - it
  made a 5430 MHz input.
- New toolbar button "▶ Generate Codeplug" with a dropdown: generates only the chosen codeplug.
- README: the use case "exactly the repeaters reachable from one spot" (small geo-zone with
  radio coverage on).
- "Reset to defaults" in the Radio Horizon warning no longer rebuilds the whole window and
  keeps other unsaved edits; it no longer switches a codeplug's own zone settings on, and the
  warning says for each value whether it is the codeplug's own (local) or the global one.
- A source download that failed (for example Open Repeater's "too many requests") is not
  retried for 6 hours; runs no longer repeat the refusal and its warnings.
- The channel map zooms to all repeaters of the checked zones, not just the zone outline.
- "Calculate Channels" and the generation window warn when a codeplug's Radio Horizon values
  differ from the defaults (the shipped DOK list is then not used), with a button that resets
  them and starts the run again.
- No more black console window on Windows when a Radio Horizon worker starts (for example on
  File > Reload Configuration).
- The packages ship the precomputed DOK reachability list (953 OV cells): a new user's
  DOK zones no longer need the long Radio Horizon calculation first.
- A generation reuses each country's merged repeater list while no source cache changed:
  no more re-merging (about a minute for many countries) and no repeated source warnings.
  Several codeplugs over the same country merge it only once per run.
- The PDF documentation is rendered again only when what it shows changed (zones,
  channels, map type, cpgen version); an unchanged generation keeps the existing PDF and
  is much faster.
- Fix: an OV zone with a scan list appeared twice in the map's zone list ("$-B06BAYREUTH"
  and an empty "-B06BAYREUTH").
- Tools > KI-Integration: registers cpgen's MCP server in Claude Desktop, Claude Code,
  VS Code (Copilot), Cursor or OpenAI Codex / ChatGPT Desktop with one click each, keeps a
  backup of the tool's original file and restores it on "Rückgängig"; shows download links,
  what to do in the tool afterwards and example questions. README/QUICKSTART describe it
  and the manual setup.

## v0.0.37 (2026-12-24)

- Fix: v0.0.36 built no packages (the packaging stopped at the MCP SDK's optional
  command-line part); v0.0.37 contains everything of v0.0.36 plus the changes below.
- "Kanäle berechnen" shows the channels of the last generation directly when the codeplug
  was generated today from exactly the current configuration - no recomputation.
- Fix (recommendations): a variant whose new zones have no coverage computed yet was
  compared with the baseline including coverage and looked like a loss (OV degree 2 -> 3:
  79 instead of 148 channels). It is now compared with the baseline computed the same way
  and marked as an approximation.
- Fix (recommendations): "Länderzonen wieder erzeugen" is no longer proposed for radios
  without country zones (Hytera, VR-N76), where it could not change anything.

## v0.0.36 (2026-12-24)

- Recommendations / "Platz nutzen": the planned variants are listed at once (the current
  configuration first) and checked off when done, each with its reserve and all fill
  levels of the statistics bar. "Variante übernehmen" applies any computed variant.
- Channel detail window ("alle Quellen"): the table grows with the window instead of
  scrolling while space stays empty below it.
- Update check on an Intel Mac offers the Intel package first.
- macOS: three builds in parallel (macOS 26 and 27 for Apple Silicon, macOS 26 for Intel),
  so one busy GitHub runner no longer leaves a release without Mac packages. Intel Macs
  get their own `cpgen-macos-intel` packages; macOS 15 Sequoia or newer is required.
  QUICKSTART explains what to do when a download link shows 404, and Rosetta.
- The background coverage worker keeps at most 32 terrain tiles in memory (about
  1.6 GB) instead of every tile it ever loaded; long sessions no longer fill the RAM.
- Shipped DOK reachability list: with a new user's default Radio Horizon settings, OV and
  Distrikt zones take the reachable repeaters from a list built monthly (keyless sources)
  instead of computing the terrain; only repeaters it does not know are computed. The zone
  tooltip and the log name the list and its date. The first list ships once the monthly
  build has run; until then the zones are computed as before.
- README and Help menu ("⏱️ Was geht schnell, was dauert?"): which zone types and
  scenarios are fast and which need the slow coverage computation.
- Fix: France was missing from the border data (Clipperton Island replaced it), so the
  comparison's location check could not judge French repeaters.
- Faster coverage for OV and Distrikt zones: checked and cached per OV cell, the zone is the
  union. A zone grown by neighbours, a neighbour's zone and the Distrikt reuse cells already
  computed instead of recomputing the larger area (same result).
- Auto-save: the GUI saves the configuration one minute after the last change, without
  asking. On by default; switchable in expert mode ("Automatisch speichern", General tab),
  always on without it. It never overwrites a file another program changed meanwhile.
- Help menu: "⚙️ Vorberechnung und CPU-Last" opens the README at its new "CPU load" section
  (why the load is high, how long, nothing is lost when paused, how to reduce it).
- Fix: the README shown in the app stopped after the source-correction steps - a literal
  `<callsign>` placeholder was read as an HTML tag and swallowed the rest.
- Background generation: once the background coverage computation is done, the GUI generates
  every codeplug whose files are not from its current settings (saved config, one at a
  time), then computes recommendations for refused ones. Any manual computation interrupts
  it (finished codeplugs stay); generating by hand the codeplug it is working on takes that
  run over; saving a change to it restarts it. README: "Compute ahead in the background".
- Comparison: an input frequency guessed from the band plan is marked short and names the
  source, e.g. "430.4750 (geraten, HearHam ohne Eingabe)".
- Recommendations for a codeplug refused for device limits start by themselves after the
  generation (one codeplug or all refused ones, one after another), run in the background
  while the window stays usable, and are offered again when the codeplug is opened later,
  as long as configuration and generation are unchanged.
- OV (DOK) zones are no longer split into many small zones: one zone with the core OV and
  all neighbours up to the configured degree. Too big for the device, the codeplug is
  refused and "Empfehlungen" offers a lower degree.
- Faster recommendations (a simulated variant 13 s instead of ~110 s on an 11-country
  PD755 codeplug); generation and map preview profit from faster source parsing and OV
  assignment.
- Fix: after cancelling "Kanäle berechnen" the button is usable again at once (before, it
  stayed grey until the cancelled run noticed, minutes while loading repeaters); Escape
  now cancels too.
- A codeplug refused for device limits still shows what was generated: "Vorschau-Karte",
  "Zonen" and "Kanäle" tabs from its snapshot; it opens on "Empfehlungen".
- Recommendations list every variant before it is simulated and check it off as it
  finishes (fits / limits exceeded / could not be simulated), combination rounds included.
- Recommendations show "Variante n von höchstens m" with a progress bar and an estimate of
  the remaining time.
- Viewer: the recommendation tabs are bold; a refused codeplug opens on "Empfehlungen"
  (red) instead of the log.
- Release workflow runs only on `main`: a manual run from a branch or a tag on a
  commit not on `main` fails.
- Radio Horizon: after a repeater-list refresh only new or changed repeaters are
  re-checked per zone; before, one changed repeater re-checked the whole zone (minutes).
- Fix: a global geo zone picked for a codeplug ("include_global_geo_zones") is generated
  even when it is switched off globally - before, it showed on the preview map but the
  radio got no zone for it.
- Recommendations without AI: a codeplug refused for device limits gets an "Empfehlungen"
  tab with simulated fixes (numbers, channels lost, YAML diff); a generated one gets "Platz
  nutzen" with proposals that keep a 10 % reserve. "Übernehmen" loads the change into the
  editor, undoable with Bearbeiten > rückgängig (Strg+Z); save and generate to use it.
- Bearbeiten > Änderungsprotokoll lists saves and applied changes with their diff; config
  writes keep a `.bak` copy.
- New zone setting "Nie aufnehmen" (`exclude_repeaters`): callsigns that never go into a zone.
- Each generation logs and stores (`generation-diff.json`) what changed since the previous
  run - also changes in the live repeater data; the viewer shows it in the "Änderungen" tab.
- New MCP server `cpgen-mcp` for Claude Desktop and other MCP clients: diagnose a codeplug,
  get recommendations, apply a confirmed change, generate.
- Releases become "latest" as soon as Windows and Linux are built, without waiting for
  macOS.

## v0.0.35 (2026-12-24)

- Fix: on a fresh install (e.g. from the MSI) the first generation failed with
  `FileNotFoundError ... df6ax.json.lock` - a cache's lock file was created before its
  directory existed. The lock now creates the directory (Python and Rust alike).
- QUICKSTART links every package of the latest release directly (Windows, macOS, each
  Debian/Ubuntu/openSUSE version, portable archives). The Linux packages no longer carry
  the version in their file name, and a new release only becomes "latest" once all
  platforms are built, so the links never lead to a 404.

## v0.0.34 (2026-12-23)

- Repeater caches no longer all expire on the same day: each download is refreshed at a
  random point in the last 7 days before its maximum age, so a run does not have to fetch
  every country again at once (RepeaterBook allows only a few countries per day).

## v0.0.33 (2026-12-23)

- Closing the generation window mid-run no longer reports an "Unexpected error" and no
  longer replaces the codeplug's previous files with a failure log - they stay as they were.
- An unexpected error in one codeplug (e.g. a rejected API token) no longer stops the whole
  generation: the following codeplugs are still built, instead of showing an older run's
  result.
- RepeaterBook: a rejected token (HTTP 401) no longer fails the codeplug - generation goes on
  without RepeaterBook data and sends no further requests with that token. A web address
  pasted into the token field is recognised and not sent.

## v0.0.32 (2026-12-23)

- DOK zones include their direct neighbours (degree 1) by default; set the degree to "off"
  for the Ortsverband alone. Configs without the setting now get degree 1.
- Neighbouring DOKs: areas that come within 1 km of each other without touching count as
  neighbours too - on the map they look like they meet at a corner. Example: B01 Fürth and
  B16 Neustadt an der Aisch, 0.65 km apart with the B02/B40 border between them.
- README/QUICKSTART screenshots regenerated (wizard with neighbouring DOKs, DOK map with
  neighbour degree); the screenshot tour waits for events instead of fixed timers and runs
  both languages at once - about 70 s instead of 12 min.
- Channel detail window ("all sources"): a note when more repeaters share the callsign,
  with a button per repeater to open its page.
- README: a diagram of neighbouring DOKs as separate zones vs one neighbourhood zone, and
  what each puts into the radio.

## v0.0.31 (2026-12-23)

- Wizard, Heimat-DOK page: explanation and neighbour map side by side on wide screens,
  stacked on small ones, with scroll bars when needed.
- Wizard and README explain why an OV zone helps: field day, emergency exercise,
  blackout or a real emergency - the whole club has the same repeaters programmed.
- Codeplug names (callsign/device ID) may contain umlauts and other letters, e.g.
  "db9cr-Funkgerät-2" - before, such a codeplug was skipped.
- Wizard, Heimat-DOK page: the OV areas are computed in the background with a progress
  bar (picking a DOK no longer freezes the window), the window grows to fit the page and
  the page scrolls when the screen is too small.
- DOK zones: Ortsverbände now sit at their town's own point (GeoNames) where the name
  allows it, instead of the middle of a 6 × 4.6 km locator square - neighbouring towns such
  as Mannheim (A10) and Ludwigshafen (K06) get separate areas. OVs of one city that still
  share a point, and 17 OVs without an area (online, school, university, interest groups),
  share a local OV's area and repeaters; before, one of them got every repeater and the
  others none. On the DOK map a click on such an area asks which DOK is meant.
- VR-N76: "Transfer codeplug" sets the radio's packet format to APRS (not BSS), so its
  beacons reach APRS receivers.
- DOK map: only two greens - dark for selected DOKs, light for neighbours taken in.
  Unselected cells are no longer tinted, and DOKs sharing one locator no longer stack into a
  darker shade.
- DOK/Distrikt map: a device without roaming (OpenGD77, VR-N76) no longer offers DMR- or
  GPS-roaming there, and a notice names the features the device lacks.
- DOK zones can include their neighbouring DOKs: "Include neighbouring DOKs, degree" (DOK
  zone editor and DOK map) makes every DOK zone the Ortsverband plus all Ortsverbände up to
  n borders away. The DOK map shows such neighbours in the zone's colour, lighter. The
  neighbourhoods are precomputed and shipped (`data/dok-neighbors.json`).
- The new-configuration wizard asks whether the home DOK zone includes its neighbours and to
  which degree, explains why (one zone instead of many that would not fit), lists the DOKs
  that come in and shows the zone's area on a map.
- A Distrikt zone too big for the radio is halved along its longer side (north/south or
  west/east), then quartered along the diagonals (N/E/S/W), before the split by mode and
  network. Each piece has its own outline on the map. The compass letters follow the
  program language at generation time (N/O/S/W in German, N/E/S/W in English).
- Background calculation starts again after Cache Management invalidates or refreshes a
  repeater source, and recomputes zones whose repeater data changed the same day.
- Each API token/key field in the General tab has its own "💾 Save" button, active once
  something is typed; it saves the whole configuration.
- README, config example and the RepeaterBook token tooltip describe how to get the token
  (My Dashboard → API Access → API Apps & Tokens, app "cpgen – amateur radio codeplug
  generator").

## v0.0.30 (2026-12-23)

- **VR-N76: APRS over Bluetooth.** "Transfer codeplug" now also sets callsign, SSID,
  symbol, comment, digipeater path and slot 32 as the APRS channel; only those fields
  change, each is read back, and the backup holds the APRS settings (restore puts them
  back). Digipeater paths are checked the same way for OpenGD77, qdmr and VGC.
- **More security hardening.** Downloads are capped in size and time; cache files are
  written atomically; broken map and elevation tiles are deleted and fetched again; one
  malformed record no longer drops a whole repeater source. Maps use a bundled Leaflet
  (no CDN, works offline), a Content-Security-Policy and never navigate away; links open
  in the browser. Tooltips never render source data as HTML. Update downloads are checked
  against the release's SHA-256 checksum and discarded on a mismatch.
- Release builds: Python packages from a lock file with hashes (`uv.lock`), GitHub Actions
  pinned to commits, Inno Setup pinned; Dependabot proposes updates. From source: `uv sync`
  (`requirements.txt` is gone; without uv `pip install --group runtime`).
- "Report by e-mail" in the channel's "all sources" window: a mail draft (German or English,
  no recipient) with the whole comparison and every source's correction link, e.g. for the
  repeater's operator. RepeaterBook values are never in it, only its link. Correction mails
  to other sources also no longer carry a RepeaterBook value hidden in a conflict text
  (e.g. a tone "taken from another source"). An HTML version with the table and clickable
  links is put on the clipboard (paste over the draft for an HTML mail); mails without
  RepeaterBook data ask the reader to check its linked entry too.

## v0.0.29 (2026-12-22)

- **Security hardening against hostile source data.** Repeater records are sanitised on
  construction (callsigns, control characters, URLs, NaN/inf frequencies and coordinates);
  a malformed record or source is skipped with a warning. Map tooltips escape all source
  text (no script injection); links open only as http/https/mailto; CSV exports cannot be
  broken by line breaks or separators in source text; API tokens are never forwarded on a
  redirect; the channel-preview cache is authenticated with a per-installation key; the
  update check only accepts GitHub download links; unsafe output names are refused.
- README: "CTCSS tone" wording in the motivation.

## v0.0.28 (2026-12-22)

- Cached RepeaterBook data (its country lists, the source comparison and the saved channel preview, which contain it) is stored encrypted with the key built into cpgen, like the API key. Older plaintext files are still read and re-encrypted.
- RepeaterBook data is now kept 30 days (was 1 day) before it is deleted and fetched again; fetching follows only RepeaterBook's rate limit and `Retry-After`.
- Every view of repeater data names its sources, and only those whose data it really shows: maps (corner credit), source comparison, "all sources" window, Radio Horizon tool, each codeplug PDF page ("Repeater data: …"). RepeaterBook appears as "Data courtesy of RepeaterBook.com."
- Background precalculation never downloads RepeaterBook data; it uses only a fresh cache from a run you started (RepeaterBook allows no scheduled refresh).
- RepeaterBook terms: its data is kept one day at most (older files are deleted, the saved channel preview too); a 429 block lasts as long as `Retry-After` says; redirects are not followed with the token; `SOURCES.txt` says "Data courtesy of RepeaterBook.com" and that such a codeplug is for personal use only. The General tab and the READMEs say so too.
- Correction mails and form texts to other sources contain no RepeaterBook values or RepeaterBook-based conflicts, say why, and link the entries of all compared sources (RepeaterBook included).
- README: new section "How reachability is calculated" - the propagation model, its settings and what each changes.

- Channel map: the zone channel table colors a channel by its worst source conflict (critical/medium/harmless), with a legend below; a click on a colored row shows its sources and the conflict.
- Map marker click / channel right-click opens only the channel's "all sources" detail window, no extra list window.
- Map type in General ("Map type": street map, topographic, light, satellite) applies to every map and to the codeplug PDF; the per-map "Map:" selectors are gone.
- Data fusion: EchoLink/FM-Funknetz seeing a repeater online on its exact output frequency counts as FM there. DMR on BrandMeister that only radioid.net/other lists claim, while BrandMeister itself does not see the repeater on that frequency, is dropped in favour of FM; a "medium" conflict says so (e.g. DB0BLG).
- FM-Funknetz is an FM network: from its dashboard (and the DF6AX FM part) it joins the FM channel (e.g. `DB0ABC-70ELFFN`) instead of creating an extra DMR channel per frequency. Only radioid.net's DMR network field still yields a DMR "FFN" channel (network "FM-Funknetz (DMR)"). A zone filter that selected "FM-Funknetz" for DMR now needs "FM-Funknetz (DMR)".
- Channel map: "Distrikt" is its own entry under "Show channels"/"Show channel names" (was part of "DOK"); Geo-zone, DOK and Distrikt are on by default when present.
- Channel map: after a configuration change the shown channels are cleared and the button reads "Calculate channels (configuration changed)" - no outdated result, no automatic recalculation.
- Channel map: the first codeplug zone is selected by default, so its channels show in the table right away.
- "Calculate channels" log window closes by itself after a successful run without [ERROR] lines.
- FM-Funknetz: corrections are marked sysop-only (like EchoLink) instead of pointing to the ticket system.
- radioid.net: "Correct data" opens radioid.net/support (owner-confirmed route) instead of the home page; the hint adds that radioid.net normally checks the licence document, so wrong frequencies there are unlikely.
- Channel map: the result of "Calculate channels" is saved; opening the codeplug again with the same configuration and source data shows it right away, without recalculating.
- Source comparison: an input frequency filled in from the band plan now reads "(not in source, guessed from band plan)" instead of just "(band plan)".
- Channel map: the zone column left of the map is split in two lists - "Show on the map" (checkboxes for the drawn zone shapes) and "Codeplug zones → table" (click shows that zone's channels in the table right of the map).
- "All sources" window lists every entry for the callsign, also a source's entry at another frequency (before: only the one channel group, often a single source). Right-click in the map's zone channel table opens it too.
- New configuration: the alphabetical country/prefix zones (e.g. "#DL DB0A-DB0F") are now generated too.
- przemienniki.net: "Correct data" opens the pre-filled change form directly (repeate.rs, in the GUI language), not just the entry page.
- Codeplug viewer channel files say what a right-click on a channel does. Conflict texts show source names ("RepeaterBook" instead of "repeaterbook") and the country in the display language.
- README: step-by-step correction of a wrong repeater location.
- przemienniki.net links and "Correct data" open the site in the GUI language: German (repeate.rs/de) or English (repeate.rs/uk) instead of Polish; the fill-in help names that page's form fields.
- Source comparison: a source location more than 30 km outside the repeater's country is now a conflict (type "Locator"), e.g. two German repeaters a source placed in the English Channel. Islands count as land (Natural Earth 1:10m borders, downloaded once, about 13 MB).
- Correction mails and form comments list cpgen's findings for that source as the reason to look, and say they are no proof: the sender fills in how they checked it themselves.
- Correct a repeater without a detected conflict: click it on a codeplug map, or right-click its channel in a channel file of the codeplug viewer ("All sources / correct data…"). A window shows every source's record with "Correct data". German correction mails now use "du".
- New configuration: sources that need an API key (RepeaterBook, repeatermap.de, Open Repeater) start switched off in "General". The source comparison's "Listed in" and "Fault source" boxes follow the sources active in "General".
- "+ New Codeplug" now opens the New Codeplug Wizard. With a codeplug already there it asks only for device name, manufacturer and model (and the callsign only in expert mode; otherwise it reuses the existing one) and uses the global zones - no Ortsverband question, no zone changes.
- Without expert mode: changes are saved without asking (opening another file, quitting, generating); the background computation always runs on half the processor cores, and the toolbar shows only its progress and a short note (no CPU, worker, Start/Pause or Log); the tabs are just "Zones", "Contacts", "Talkgroups", "APRS talkgroups"; the codeplug map is always open and "Expand all / Collapse all" is gone.
- New Codeplug Wizard: when a home Ortsverband is picked, "What happens?" explains the DOK zone - it describes where you are, which repeaters it holds (inside the area, reachable from it, the round-table frequency).
- Radio coverage check: links the precalculation left out are calculated once more before a zone fails with "unexpected cache misses" (seen on the first codeplug of a new configuration).
- Codeplug tabs: device defaults, contacts, talkgroups, APRS talkgroups and manual channels hide the global values they take over, like the zones tab (before: grayed out).
- New configuration: with a home Ortsverband it gets only that zone; without one, a demo zone of 20 km around the capital that the wizard clearly marks as a demonstration to replace (before: always a 50 km capital zone).
- Codeplug tab "Zones": while the global zone settings are used, everything below "Zone settings" is hidden (before: grayed out). Zone content and DMR/GPS roaming zones then come from the global tab too; a codeplug that had its own roaming selection with global zones uses the global one after the next save.
- "General" tab, "Repeater data sources": a note on caching - when a source is downloaded again, the current max. cache age, how long a new repeater can take to show up, and where to refresh by hand.
- README and Quick Start show screenshots of the program (English and German): the wizard, the channel map of a codeplug, the geo-zone dialog, the DOK map and a generated codeplug with its source conflicts. `assets/readme/make_screenshots.py` regenerates them for a new version.
- English GUI completed: progress rows, map legends, geo-zone table columns and tooltips, VR-N76 Bluetooth dialogs, cache management, source names, connectivity check, APRS SSID list, FM quality labels and many messages were still German. Source-comparison conflicts and warnings now show in the GUI language (and stay in the source's language in correction mails). German labels no longer mix in English ("Hintergrund ruht" instead of "Background idle", "Farbcode").
- Generation and background logs are now English throughout (they were mixed German and English). Texts the GUI shows from them - geo-zone adjustment notes on the map, the background status, the band plan warning, the progress title - follow the display language.
- Codeplug viewer, "Actions" tab: AnyTone and OpenGD77 codeplugs now show "Load into the radio" - the steps in the CPS, the file to import (with "Copy path" and "Open folder") and where the qdmr and CPSProgrammer files are. Before, the tab showed only the PDF.
- README: "Expert mode" explains what it is, how to switch it on, its default (off in a new configuration, on in an older file without the entry) and the wizard's local/global question.
- First-start wizard: a new configuration starts without expert mode, and the wizard no longer offers "Local - this device only" there (per-device settings are ignored without expert mode). Its "What happens?" box now names the zone it really creates (50 km around the capital, plus the Ortsverband).
- "File → New Configuration…" now asks for the file name first and then runs the first-start wizard, which saves the new configuration there (before, it only asked for a callsign and filled in a default configuration).
- German GUI: country names are shown in German (the configuration keeps the English names, so existing files keep working; a German name can be typed too), and the APRS symbol picker shows German symbol names (search finds the English spec names as well).
- Fixed: the toolbar button "▶ Generate All Codeplugs" always failed with "No codeplug named False" (the menu entry worked).

- README: real example with picture of one AnyTone roaming channel shared by ten German repeaters (two only 14 km apart); country zones: whether to use them from outside that country is the operator's own decision, cpgen does not check it.

## v0.0.27 (2026-12-22)

- README: new section "Reporting problems" - where a problem belongs (source, DOK list, cpgen) and what an issue should contain; remove API tokens and own name/email before attaching the configuration.
- README: new section "Scanning and roaming on the radio" - what cpgen sets up for AnyTone and Hytera and what you do on the radio yourself.
- Fixed: with expert mode off, a codeplug tab showed only its map - callsign, device and model could not be edited. Now "Codeplug settings" stays; the override tabs (incl. "Zones" and "Manual channels", which stayed visible though ignored) and the default talkgroup are hidden.
- Every DMR codeplug now contains BrandMeister's echo test as a contact (`BM Parrot`, 9990, private call); not for FM-only radios or SWL profiles, and a configured contact with that ID keeps its name.
- README: where the OV round-table frequencies come from (DARC DOK list, the 2010 "OV-Frequenzen" PDF, AFU-Base), why they ship with cpgen instead of being downloaded, and how to report a wrong one - not as a manual channel.
- README: "What you add by hand" - when manual channels, talkgroups (e.g. 91 World-wide, static on no repeater) and contacts make sense, and what comes automatically.
- README "Information Sources" restructured: API keys, built-in data, sources without and with a key (one table row each), other services, switching off - no repeated information. "Zones across borders" has a circle-over-the-border example.
- Fixed: "For routes, split by country first" named every country's zone the same (`+COPENHAGEN` twice instead of `+COPENHAGEN DL`/`+COPENHAGEN OZ`) when the zone name was not all upper case.
- Zones across borders: the CEPT check now uses the countries where you stand when you use a zone. A geo-zone counts the countries its own area lies in - a repeater the coverage check adds from across the border no longer strips e.g. German 70 cm repeaters from a circle that lies entirely in Germany. DOK/Distrikt zones (in Germany) now check foreign repeaters the coverage check adds against Germany. README explains per zone type which country counts and how to influence it; the example zone is now called `Copenhagen`.
- README: ground rule "digital, not by hand"; worked examples for splitting a route; the roaming limit is per roaming zone (AnyTone 64, Hytera 31, AnyTone 250 in total); why AnyTone roaming channels are named by frequency and color code.
- README: two pictures show the key point - terrain decides which repeaters you reach, and a geo-zone takes in reachable repeaters outside its radius. They show in the in-app Help viewer too.
- README: seven more pictures (English and German) - data flow, geo-zone shapes, where to set waypoints, DOK/Distrikt Voronoi cells, route split, circle sorted by distance, the Hamburg-Copenhagen border example. New section on DOK/Distrikt zones: the Voronoi method and where the Ortsverband centres come from.
- Channel names that do not fit the radio now abbreviate the network or mode (BM, EL, AS, FFN, ...) and drop the hyphen before cutting: on a VR-N76 `DB0BT-2EL` instead of `DB0BT-2EC`; on 16-character radios `DB0ABC-70BM` instead of `DB0ABC-70BRANDMEI`.
- README: where simplex channels come from; marine VHF is no longer called license-free (who may transmit, what may be listened to); examples for geo-zone points.
- The download packages now contain the command line `cpgen-cli` beside the GUI (Linux: `/usr/bin/cpgen-cli`), with options `--config`, `--output-dir` and `--only`.
- Docs: "Getting started" lives entirely in QUICKSTART (README links to it); README and QUICKSTART open with what cpgen needs from you - callsign, radios, usual location, Ortsverband, travels - set in the GUI, saved in the configuration file. German and English kept identical.
- Background calculation: when Radio Horizon coverage is done but Last Heard/RadioID is still warming, the bar says so ("Coverage done – Last Heard / RadioID …") instead of showing 100 % beside an active log. Last Heard/RadioID is skipped for codeplugs already warmed today and for codeplugs without a Last Heard geo-zone, so replans no longer rebuild them and repeat their zone warnings.
- "Copy settings to" (codeplug tab context menu) now asks which sections to copy - codeplug settings, device defaults, zones, contacts, talkgroups, APRS talkgroups, manual channels - and shows which ones the source sets itself.
- Geo-zones across borders: with "one zone per country", each country's zone is now checked only against its own country's frequency rules - a route Hamburg → Copenhagen no longer loses all German 70 cm repeaters from its German zone. README explains the variants with this example.
- Help menu (was "Über"/"About"): Quick Start (F1), Manual (README) and Features open inside the app, in the GUI language; links between them work there too. The documents are bundled in the packages.
- Fixed: "Check for updates" asked GitHub for a wrong URL ("repos/github.com/..."), so it could never find a release.
- GUI language: Qt's own buttons and texts (wizard Back/Next/Finish, OK/Cancel, ...) now follow the selected language instead of always being English. The default "system language" now reads the OS display language via Qt, so a Windows locale such as "German_Germany" is recognized as German.
- New Codeplug Wizard: no longer asks for API keys - a first codeplug needs no registration anywhere.
- Docs: new QUICKSTART.md / QUICKSTART.de.md (download, wizard, loading into the radio, next steps); README starts with "Getting started" and now explains expert mode and the command line.
- Merge: a source without a repeater input no longer overrides another source's listed input (the channel used to become simplex). A channel with no input from any source is shown in the source comparison.
- Geo-zones: repeaters added from outside a route by the coverage check now count when the route is split and go only to the nearest piece instead of every piece; with "split by country first" they are no longer dropped.
- English GUI: the zone content choices ("Repeaters + calls/OV in one zone", "Repeaters and calls/OV separate (2 zones)", ...) and their "Default (...)" entries are now translated. README.md names GUI elements by their English labels, README.de.md by the German ones.
- Docs: README source overview for beginners - which sources work without setup, which need an API key later.
- Docs: README explains how cpgen works (the reachability idea, data sources, checking and merging, channels/zones/scan lists/roaming, a device table, how zones are built, ground rules, pitfalls, device limits, the precalculation). German version README.de.md. Feature details moved to FEATURES.md.
- Background calculation: skips codeplugs already computed today and continues with the missing ones; progress continues from there instead of starting at 0; Start reacts at once.
- Codeplug roaming/scan lists: a note says when the shown zones are global zones (and when the codeplug has no zones of its own); global zones are italic, and a list with only global zones says so in its title and drops its Alle-buttons.
- Faster start: each codeplug tab is prepared about a third faster (DOK lists are built when first opened; folding sections no longer moves their content).
- Fixed: windows no longer flash up briefly while the codeplug tabs are being prepared at start.
- Fixed: the GUI could hang at start ("Codeplug-Tabs werden vorbereitet") when a background task finished at the wrong moment.
- Maps: a note at the top says how many channel names are hidden for lack of room and that hovering or zooming in shows them.
- Maps: channel names stay next to their own marker and never overlap; names that do not fit are left out (hover still shows them) and appear when zooming in. Before, a dense map pushed names far outside the zones.
- Global zones imported into a codeplug now follow the global "Funkabdeckung außerhalb der Zonengrenzen" setting (on/off per zone kind and minimum quality) instead of the codeplug's own.
- Maps: the legend no longer covers the zoom buttons on a low map; it scrolls instead.
- Channel map: map and zone channel table side by side. "Ohne Geoposition" no longer lists
  simplex channels (e.g. CALL 70CM in a geo-zone) - only repeaters without coordinates.
- Channel map: after cancelling a calculation (closing its log window) the "Kanäle berechnen"
  button works again instead of staying greyed out.
- Heard contacts: instead of dropping all of them when they exceed the device's contact memory,
  the best ones (heard via your own repeaters, then most often heard) fill the free budget;
  only those are looked up on radioid.net. A log line explains where the many IDs come from.
- Background planning prepares Last Heard TGs and RadioID contacts in parallel with the Radio
  Horizon computation, starting with codeplugs whose zones are already cached. A codeplug that
  fails to build is skipped; the others continue.
- Background planning restarts when the calendar day changes, so the daily Last Heard queries
  are fetched in the background again instead of live during generation.
- "Zonen (global)": the "Scanlist aktivieren" checklists are usable again (they stayed greyed
  out there, since only a codeplug tab ever enabled them).
- Global zones picked under "Globale Zonen zusätzlich übernehmen" now appear in the codeplug's
  roaming and scan-list checklists. Their DMR-/GPS-roaming follows the global setting and is
  shown greyed (read-only); their scan list is chosen per codeplug.
- Hytera (and OpenGD77/VGC): no BrandMeister-cluster roaming zones are generated and their
  block is hidden - these radios have no roaming zones of their own (Hytera roams per zone).
- Codeplug tab context menu "Einstellungen kopieren nach": overwrites another codeplug's
  settings with this one's after a confirmation; the target keeps its callsign, device ID,
  manufacturer, model, DMR ID and APRS SSID/symbol.
- "Zonen (global)": folded sections sit together instead of spread over the tab, and the
  country list no longer cuts its entries in half (also in the codeplug tabs).
- Channel map: the zone list has a "Zonen im Codeplug" group with every generated zone;
  clicking one shows its channels in a table below the map. Without any positioned channel
  the map shrinks and the table takes the space. "Ohne Geoposition" is grouped by zone and
  no longer lists license-free or CALL/APRS channels, which never have a position.
- A failed channel calculation shows its error in a red line above the map (full log one
  click away) instead of a pop-up.
- Codeplug tabs can be reordered by dragging; the saved codeplug order follows.
- Closing the generation window while it runs no longer freezes the GUI: the run is
  cancelled in the background and its Rust worker is stopped.
- Callsigns with extra text after a space (BrandMeister "DB0AFZ DARC HQ") are cut to the
  callsign, so they match the other sources again; the listed text stays visible in the
  detail window with a harmless hint.
- Codeplug viewer actions page: scrolls when it does not fit the screen; the source-conflict
  table keeps a usable height. More compact: PDF button and text in one row, smaller device
  log, filter check boxes wrap instead of being cut off, and the long comparison explanation
  is now a one-line text with the details as tooltip (also in "Kanäle (Quellenvergleich)").
- FM-only codeplugs (VR-N76) no longer run BrandMeister Last Heard queries and radioid.net
  contact lookups for geo-zones - their results only matter for DMR.
- GUI much more responsive: tab switches no longer stall for seconds while a background
  task runs (the mouse-wheel guard is attached per widget instead of filtering every event),
  and reopening "Kanäle (Quellenvergleich)" no longer reloads unchanged countries.
- The Radio Horizon background planner now runs in its own low-priority process, so its work
  no longer slows down the GUI at all.
- Fixed a GUI crash ("QThread: Destroyed while thread is still running") when a background
  task was still running while closing the window, removing a codeplug or restarting a
  calculation.
- New button "⇧ Nach global verschieben" in a codeplug's own geo-zone list: moves the selected
  zones to "Zonen (global)" and keeps them in this codeplug via "Globale Zonen zusätzlich
  übernehmen".

## v0.0.26 (2026-12-21)

- Channel detail window: "n. v." (grey) marks a field the source does not deliver at all,
  "–" a value missing for this repeater. Sources without tone data (repeatermap.de's API)
  are no longer blamed for a missing CTCSS subtone.
- Wording: the FM-at-FM/DMR-repeater conflict and its correction text now say "CTCSS-Subton"
  instead of just "Ton".
- 1750 Hz in a source's CTCSS field is now read as a tone burst (new field "1750 Hz
  (Tonruf)"), not as a CTCSS tone, and reported as a harmless conflict. Fixes RepeaterBook
  repeaters that got a 1750 Hz CTCSS tone in generated channels.

## v0.0.25 (2026-12-21)

- ircDDB is now a network (for D-Star), shown under "Netze" like EchoLink for FM.
- Source comparison: a repeater listed with D-Star that ircDDB has not seen for over 30 days
  (or never) gets a harmless "Modi" hint. cpgen keeps its own ircDDB history for this, so
  a briefly offline repeater is not flagged; the hint starts after 30 days of history.
- CTCSS tones are now decided by majority of the sources; a tie goes to the tone EchoLink,
  FM-Funknetz or DF6AX confirm, only then to the best-ranked source. The RX tone is taken
  only from a source with the same TX tone, so a channel never mixes two sources' tones.
  Changes generated codeplugs (e.g. DB0ET now 67.0/67.0 Hz).
- Detail window: sources without a correction route (EchoLink, ircDDB) show a short note
  ("Nur Sysop: EchoLink-Einstellungen") instead of a greyed-out button.
- Channel detail window: a source's cell is colored whenever that source causes a conflict
  there, even if its value equals the result (e.g. all sources out of the band plan); the
  correction report includes such conflicts too.
- Source comparison: new filter row "Fehlerquelle" - show only conflicts caused by the checked
  sources. The existing source row is now labelled "Gelistet in".
- Channel detail window: more compact header, no empty space under the table, and the
  conflict list is sized for its wrapped lines - fits on screen without scroll bars where
  possible.
- Band-edge check now needs the whole channel (center +- half the bandwidth, 12.5 or 25 kHz)
  inside the band; a TX centered on the band edge counts as out of band.
- A reversed offset sign is now fixed on import for every source, not only radioid.net. A
  repeater known only to e.g. HearHam with such an error no longer ends up as a
  receive-only channel.
- Source comparison: a TX outside the band that a reversed offset sign would fix is now
  reported as a likely sign error ("Mittel") for every source, not as "Kritisch - not
  fixable".
- radioid.net and BrandMeister are now two separate data sources, each with its own column
  in the source comparison and its own "Daten korrigieren" target. BrandMeister counts only
  repeaters seen in the last 30 days and ranks ahead of radioid.net. A repeater BrandMeister
  knows but radioid.net does not is a critical conflict.
- Source comparison: a frequency cpgen corrects on import (radioid's reversed offset) now
  shows the source's own wrong value in the detail window, in the conflict color, and the
  correction report includes it.
- Codeplug viewer: CSV tables look cleaner (columns of semicolon files like Hytera/VGC
  are now split properly, alternating rows, numbers right-aligned, channel names tinted in
  their mode color) and channel files get a "Quellen" column - click to open the entry at
  each data source. Needs a new generation run.
- Same callsign, different modes and clearly different frequencies (e.g. DM0AX: DMR
  438.225 and FM 438.300) now count as two repeaters, not as one channel with frequency
  conflicts - in the comparison and in the generated codeplug.
- New conflict rule: at a repeater doing FM and DMR, FM only makes sense with a CTCSS tone.
  A source listing FM without one is flagged - "Harmlos" when another source has the tone
  (it is used), "Mittel" when none does; the detail window colors that empty cell and the
  correction report proposes the tone.
- Mode conflicts respect what a source can list at all: radioid.net/BrandMeister only DMR,
  ircDDB only D-Star, the DL3EL list only FM. A missing mode is a (harmless) conflict only for
  a source that could list it - e.g. HearHam "DMR" for a DMR+FM repeater - and the detail
  window colors and reports exactly that source.
- The codeplug's conflict list starts with a reassurance (cpgen already resolved the
  disagreements and very likely does the right thing) and asks to fix them at the sources
  by clicking a conflict.
- "Daten korrigieren" sends no report without your own callsign, name and email: if one is
  missing it asks for them, stores them in the "Allgemein" tab and then continues.
- Generated codeplug view, "Actions" tab: the source conflicts of this codeplug's channels
  (below the device actions, splitter-resizable) - the source comparison restricted to its
  countries and channels, with the same filters, search, detail window
  and "Daten korrigieren" buttons. Needs a codeplug generated with this version (the run's
  snapshot now lists its repeaters).
- "Allgemein" tab: own callsign, name and email address, independent of the codeplugs
  (`callsign`, `operator_name`, `operator_email`) - for update mails to database operators:
  the prepared correction mails and website comments are signed with them.
- HearHam "Daten korrigieren" opens the entry's comment page again (login); for every web
  form the prepared comment is put on the clipboard, ready to paste with Ctrl+V.
- Conflict colors are now a warm ramp: Kritisch red, Mittel orange, Harmlos pale yellow -
  no green, which read as "fine", and clearly apart from the fusion blue.
- Channel detail window: opens large enough to show the whole table without scrolling (as far
  as the screen allows). Values taken over by the data fusion - and the result column - are
  blue (a majority vote, not necessarily correct); deviating values are in their conflict's
  color, or white without a conflict.
- "Daten korrigieren": mails are prepared with how the deviation was found, the presumably
  correct values with the fusion's reasons (agreeing sources, more reliable source, band-plan
  shift, online sighting) and placeholders for how the sender confirmed them. Web forms open
  next to a fill-in help naming the form's own fields, with the comment text to paste.
  RepeaterBook opens "Report Update" directly, repeatermap.de the callsign's entries with
  "Korrigieren".
- Codeplug tabs build about three times faster at startup: a loaded override no longer
  first fills in the global values, unchanged zone lists no longer rebuild their combo boxes,
  and the tab content is created in place instead of being reparented.
- Channel detail window: a "Daten korrigieren" button per source opens that source's own
  correction route - entry page, correction form or a prepared email (DL3EL, ÖVSV, USKA,
  DF6AX, Open Repeater); disabled with a hint for EchoLink and ircDDB, whose data comes
  from the sysop's own software.
- Channel detail window: conflicts are colored by severity, like the comparison table's rows.
- New repeater source ircDDB (status.ircddb.net): the D-Star repeaters of the ircDDB
  network worldwide, keyless, ranked after HearHam. Traffic heard in the last 24 hours
  marks a repeater online; the list itself casts no QRT/active vote.
- Missing repeater inputs (a source lists only the output) are filled in from the band plan
  where exactly one shift applies - IARU Region 1 2 m (-0.6 MHz), DARC 70 cm for Germany
  (-7.6 / -9.4 MHz by range); otherwise they stay empty. The source comparison shows such
  inputs with "(Bandplan)" and unknown ones as "–".
- QRT tie: when as many sources say QRT as active, a dashboard that saw the repeater
  online (EchoLink, FM-Funknetz, DF6AX) now keeps the channel, instead of the best-ranked
  list deciding (a stale HearHam "inactive" dropped DM0BT).
- Locators are normalized ("JO50nw") and compared case-insensitively; the source
  comparison reports a "Locator" conflict when a source's locator does not fit its own
  coordinates (or, without coordinates, the ones the merge keeps).
- Source comparison: progress bar next to the "Aktualisiere N von M Ländern" text.
- Faster codeplug tab preparation: all tabs share one BrandMeister cluster fetch instead of
  one background fetch (and config snapshot) per tab.
- Source comparison: mode conflicts (sources whose modes share nothing, e.g. only FM vs.
  only DMR) are detected as "Harmlos" and selectable as conflict type "Modi".
- Source comparison: new columns "Frequenz (RX / TX)" (every distinct pair the sources
  report) and "Modi", both searchable with examples in the tooltip.
- Source comparison: search fields above the Rufzeichen, Land, Quellen, Details and Warnungen columns
  (substring, or wildcards * and ? matching the whole cell); counts follow the search.
- GUI background work (source comparison, cache management, repeater/BrandMeister/DMR-ID
  fetches) now uses the configuration as edited in the GUI. Before, it read the default
  `~/.config/cpgen/cpgen-config.yaml`, so a config opened from elsewhere showed the wrong
  countries in the source comparison.
- General tab: "Repeater-Datenquellen" is now a table - source name as a link to its
  website, active checkbox, API key field where one is needed, and a description.
- Source comparison: clicking a row opens a window with every source's record side by
  side, the merged channel the generation really builds from them (or why there is none),
  and the row's conflicts and warnings.
- Generation window: a "PDF-Dokumentation" progress row (zones done/total, ETA) while
  the handbook renders; the log notes progress every few seconds.
- Source comparison: no source checked now shows no channel, no conflict type checked
  shows no conflict (before: both meant "no filter"); "Alle Kanäle" no longer shows a
  share of all conflicts above 100%.
- Source comparison: toggling a source or conflict-type filter no longer freezes the GUI
  for seconds; the table only paints visible rows. Long details wrap again (row heights
  estimated, not measured).
- Source comparison: "Alle an"/"Alle aus" buttons for the source and conflict-type
  filter rows.
- The PDF handbook now lists zones in the codeplug's own zone order instead of all map
  zones first and every other zone in a table section at the end.
- New repeater sources: SRAL (Finland), ukrepeater.net (UK), przemienniki.net (Poland and
  neighbours), HearHam (worldwide) and Open Repeater (free API key).
- QRT/planned is now decided by majority vote of the sources instead of "any source says
  QRT"; a tie goes to the most trusted source.
- Every generated codeplug contains a SOURCES.txt naming the sources of its repeater data.
- Each repeater source can be switched off in the General tab ("Repeater-Datenquellen",
  `repeater_sources:` in the config). The About dialog and the "Datenquellen" menu name the
  new sources (ÖVSV data is CC BY 4.0).
- EchoLink and FM-Funknetz node lists add the network, online state and a missing CTCSS
  tone to matching repeaters.
- New source for Germany: the DF6AX relay map - DL3EL list FM channels with tones, plus
  BrandMeister/DMR+/FM-Funknetz/EchoLink membership and online state.
- New repeater sources: ÖVSV (Austria) and USKA (Switzerland) national lists, no key
  needed. They are in the comparison tab, the cache dialog and "Zugänge prüfen".
- Repeater fusion knows enrich-only sources (output frequency, tones, network) and drops
  repeaters any source reports as QRT or planned. The comparison tab shows CTCSS and status
  conflicts.
- Device-limit errors now say where it is too much: too many zones lists every zone with
  its channel count; too many channels lists how many new channels each zone adds (and how
  many are in no zone).
- VR-N76: names on the radio have no type character in front; OV and calling channels on
  2m end in the last three frequency digits ("B05BAYR287", "CALL 2M500"); the two zones of
  a split zone end in R (repeaters) and S (simplex: calling/OV), e.g. "BAYR~-200R"/
  "BAYR~-200S". cpgen's own zone list and map keep the marked names.
- Geo zone table: a "⠿" grip at the start of each row moves the zone by drag and drop;
  clicking the "Name" or "Kanäle" header sorts ascending/descending (Kanäle once every
  zone has a count).
- Too-long zone names now keep their start and end and drop the middle, marked with "~"
  (VR-N76: "+BAYR~-200" instead of "+BAYREUTH-"). Umlauts in names become plain letters
  instead of disappearing ("NURNBERG", not "NRNBERG").
- Geo zone table, "Kanäle" column: "nicht berechnet" instead of "-" until computed,
  "berechne…" while it runs, "(veraltet)" once the zone was changed afterwards; a
  "🛰️ Kanäle berechnen" button under the table in every codeplug too. Split zones show
  one number per device zone, e.g. "31 + 9" or "28 + 5 Anruf/OV" - counted by the
  configured zone, so split pieces and the calling/OV half are no longer missed.
- Geo zones: for a device without DMR (VR-N76) the BrandMeister options (static
  talkgroups, heard contacts) are hidden in the table and in the zone dialog; the values
  stay saved. Tooltips explain "area" vs. "waypoints" (especially with several points) and
  how to enter several points in the table ("; " between points).
- Geo zone table shows every zone setting as a column (active, mode, radius, points,
  distance sort, country splits, static talkgroups, heard contacts, band/mode/network
  filters) and lets you edit them in place: double-click text cells, click check boxes,
  pick the mode. "Bearbeiten" still opens the full dialog with the map.
- Geo zones: "Kanäle nach Abstand zu diesem Punkt sortieren" works again; the channels
  were re-sorted alphabetically at the end. Repeaters nearest first, then OV channels
  nearest first, then the calling channels; in combined and in split zones.
- VGC VR-N76 Bluetooth: transfer and restore end with a clear, bold green "FERTIG" line
  (radio ready to use), with the number of written slots and the backup path below it.
- New zone property for geo, OV and Distrikt zones, set per zone in the new
  "Zoneninhalt" section: repeaters and calling/OV channels in one zone, in two separate
  zones (the second named with "." in front, counted as its own zone against the device
  limit and placed right after its repeater zone), repeaters only, or calling/OV only. Global zones taken into a codeplug keep their
  setting unless the codeplug changes it, or the device has another default: the VR-N76
  splits by default, every other device keeps everything in one zone.
- VGC VR-N76: no separate CALL/APRS zone while geo/DOK/Distrikt zones exist. The calling
  channels are already in every geo zone and APRS is slot 32 of every zone, so one of the
  radio's 6 zones is freed.
- Radio horizon: zones with terrain below sea level (e.g. open-pit mines near Leipzig) no
  longer skip every candidate with "Antenna heights must not be negative".
- Band plan per codeplug: the codeplug's callsign determines the country and ITU region,
  and that country's band plan decides the band edges (out-of-band channels become
  RX-only; e.g. 70 cm is 432-438 MHz in Denmark), the FM calling channels and the APRS
  frequencies (e.g. 144.390 MHz in the US, 145.175 MHz in Australia). Countries without
  their own values use their region's values. The plans in use are written into
  `cpgen-config.yaml` under `bandplans:`, where they can be edited; the GUI and the CLI
  warn about every value that differs from the shipped data. A missing calling/APRS
  frequency leaves that channel out with a warning; AnyTone and VR-N76 refuse to generate
  without a 2 m APRS frequency.
- Radio horizon: the coarse coverage check no longer fails for the cell around a repeater
  ("The two points must be at least one meter apart") when that cell's centre coincides with
  the repeater's own snapped position; it counts as the repeater's own cell.
- VGC VR-N76: write the codeplug straight to the radio over Bluetooth LE from the codeplug's
  "Actions" tab: list of paired radios (last used preselected), pairing from cpgen with
  instructions for the radio, check, backup, transfer with read-back verification, restore.
  Every transfer first backs up the whole radio to `funkgeraet-sicherungen/` in the output
  folder. All 6 zones are written; unused slots and zones are cleared; slot 32 of every zone is
  the APRS channel (144.800 MHz FM narrow).
- VR-N76 Bluetooth is much faster: only slots that differ are written, and a radio also paired
  over classic Bluetooth (Windows settings) is reached over SPP - a full transfer of a test
  codeplug took 15 s instead of about 3 minutes. Radios without BLE work over classic Bluetooth
  (Windows); if one way fails, the other is tried.
- VGC VR-N76: channel names are now cut to 10 characters, the radio's real limit. Each VR-N76
  codeplug also contains `vgc-radio-image.json`, the complete radio memory used for the transfer.
- GUI: the codeplug's "Kontakte" and "Talkgroups" tabs are only shown for devices with DMR (hidden
  for the VGC VR-N76). Saved overrides are kept.
- Hotspot zones are only shown and generated for devices that support DMR. A device without DMR
  (VGC VR-N76) gets no hotspot zone - not even the automatic "My Hotspots" - and no hotspot lookup
  is made for it; the per-codeplug "Hotspot-Zonen" block is hidden.
- New device property: country zones (yes/no). No alphabetical country/prefix zones are generated
  for the VGC VR-N76, the OpenGD77 "GD77" and all Hytera models - their memory is too small. The
  configured countries are still loaded, because geo/DOK/hotspot zones need their repeater data.
  The GUI hides the whole "Aufteilung der Zonen" block for these models (per-codeplug zones;
  the global zones tab keeps it).
- RepeaterBook: when repeaterbook.com rejects the API token for the sent User-Agent
  ("ua_mismatch", "Stop retries"), cpgen now reports it once and sends no further requests until
  the token or the User-Agent changes - like the rate-limit block. Generation continues with the
  cached RepeaterBook data (or without it) instead of failing.
- Security: data-source error messages ("gesendete Header: ...") no longer show API tokens in
  plain text - credentials are masked to their last 4 characters in the log and the
  connectivity-check tooltips.
- New device property: APRS over DMR (yes/no) per device model - AnyTone and Hytera yes, OpenGD77
  and VGC no. The per-codeplug "APRS-Talkgroups" section follows it, so it now also shows for
  Hytera codeplugs (Hytera output does not use these talkgroups yet).
- New device property: analog APRS (yes/no) per device model. All models have it except the
  Hytera models. The GUI's analog-APRS fields (SSID, symbol) now follow the selected model.
- New device type: VGC VR-N76 (manufacturer "VGC"). FM only, 2m/70cm, 6 zones with 31 channels
  each (channel 32 of every zone is the radio's fixed APRS channel and stays free). Output is
  CPSProgrammer's CSV set, like Hytera. Selectable in the GUI and in `codeplugs:` entries.
- New device property: supported modulations (`modes`) - any combination of FM, DMR, C4FM and
  D-Star per device model, validated when the model table loads. All existing models keep FM + DMR,
  so generated codeplugs are unchanged.
- Fix: the per-codeplug "Globale Zonen zusätzlich übernehmen" picker no longer alternates between the
  zone checklists and an empty (smaller) view on every fold/unfold, and is no longer empty right after
  startup. Its checkbox grid is now reused instead of replaced - Qt refused the replacement while the
  old, deleteLater()'d grid layout still existed, orphaning every second rebuild's checkboxes.
  The checklists now also re-flow their columns on every resize, so the very first opening already
  shows the compact multi-column layout instead of a few tall columns sized for a not-yet-final width.
- New: a codeplug that has its OWN zone setting ("Eigene Zonen-Einstellung (statt der globalen)") can now
  additionally take over specific GLOBAL zones without inheriting the whole global set. The per-codeplug zones
  tab has a new "Globale Zonen zusätzlich übernehmen" box (geo-zones by name, DOKs, Distrikte) listing the
  global zones to import. The imported zones behave inside the codeplug exactly like locally configured zones
  (same roaming/scan-list/enabled/radio-horizon treatment). Only globally-existing zones are imported; a zone
  already present locally is never duplicated. Stored as `zones: include_global_geo_zones` /
  `include_global_dok_zones` / `include_global_dok_distrikt_zones`.
- Fixed: that new picker showed empty lists until "Globale Zonen neu laden" was pressed, because its
  lists were built once while the global zone source was not connected yet. The reload button is gone
  - the lists are simply rebuilt from the live global zone config every time the codeplug's zone
  editor is opened, and a loaded selection is applied as soon as the lists exist.
- Fixed: on startup, opening the Codeplugs tab popped one small floating window per codeplug showing
  "(keine globalen Distrikte konfiguriert)". Those "(none configured)" notes had been created without a
  parent and only shown/hidden - parentless Qt widgets appear as their own top-level window when shown.
  They are now regular layout items inside their group box (below the checkbox grid), shown/hidden as
  before, and _fill_check_grid() removes and re-adds the note on every rebuild so nothing accumulates.

## v0.0.24 (2026-11-02)

- New: the "Über" menu now has "🔄 Auf Updates prüfen" - it checks the cpgen Radio GitHub
  repository for a newer release (public API, no token) and, if one exists, offers a dialog
  with the release link and its own download assets (the one for the current platform is
  suggested first), a download button, and - once downloaded - "start on quit", "open
  folder" and "copy path". The same check also runs once per day on application startup
  (throttled, silent on error, and dismissible via "don't show again" / "don't check at
  startup"); a new release then only nudges through a small dialog that can open the full
  update dialog.
- Hytera CPS automation: a zone that is already full (e.g. 256 channels) can be rebuilt again - old members are now
  removed before new ones are added, instead of running into the CPS's silent refusal to add a 257th channel.
- Hytera CPS automation: frequency checks no longer fail on the CPS's own 32-bit float rounding (written 439.05000 reads
  back as 439.050018) - channels are no longer rewritten three times and then reported as failed with an identical
  Ist/Soll pair. Comparison tolerance is 1 kHz, well under the 6.25 kHz raster.
- Hytera CPS automation: adding a channel to a zone verifies the selected row before pressing Add and retries when CPS
  rebuilt the Available list underneath the click; the failure message now names the last selected row and the Members
  count before/after.
- Hytera CPS automation: selecting a Scan List/Roam List, Rx Group List or Tx Contact Name entry that sits below the
  dropdown's visible rows works again - the list is scrolled and the row clicked instead of arrowing down and pressing
  Enter, which silently stopped committing (a full run reported "Dropdown did not close" for every channel).
- Background planner also runs the Last Heard TG determination and the heard-contact collection (Last Heard per repeater/TG +
  radioid.net resolution) for each codeplug's geo-zone repeaters, filling the caches a real generation reads. Limits kept: one
  live Last Heard search per query and day, static-TG/radioid.net cache lifetime, radioid.net rate-limit cooldown, at least 5 s
  between repeaters/TGs needing a live request (1 s between radioid.net lookups); stops immediately when foreground work starts.
- Last Heard steps report progress: a line before each live query (which repeater/TG) and its result; cached steps only on a
  5 s wall-clock cadence instead of one line per repeater.
- Zones editor: the "Funkabdeckung außerhalb der Zonengrenzen" box has a prose explanation on the right (what it does, how it is calculated, how it is decided).
- Codeplug status table: in narrow columns the bar and zone-name suffix are dropped ("466/1024 46%" instead of a truncated bar).
- Channel calculation no longer fails hard when a Distrikt zone exceeds the device's per-zone limit: it keeps the one
  oversized zone and warns (real generation still refuses via the device-limit check). The map panel shows the device limits
  (same table as the codeplug viewer: used/maximum per metric) below the map, with a red background when exceeded.
- PDF documentation: page 1 now has a compact, clickable table of contents (multi-column, with page numbers; the
  entries are also PDF bookmarks) above the overview map, which takes the rest of the page. Page numbers come from a
  first, map-less layout pass.
- Codeplug tab: the "Eigene Zonen-Einstellung" checkbox line is a bordered, collapsible block of its own
  ("Zonen-Einstellung"), a top-level sibling of the zone boxes below it. Map pickers: the map takes all spare height (the counts line no longer grows).
- Selected DMR-roaming zones, GPS-roaming zones and scan lists (summed over geo/DOK/Distrikt) are counted live against the
  device maximum - in the roaming/scan selection section and under both map pickers; the count turns red when over the maximum.
- Fix: channel/zone name de-duplication could still leave duplicates (a repeat's "-2" suffix collided with an existing
  "X-2" from an earlier pass, e.g. after scan-list channel duplication), which aborted the qdmr export; suffixes are now
  chosen to be unique, and the qdmr error lists the duplicate names. Unexpected exceptions are recorded in generate.log.
- Codeplug tab: all zone sections (incl. the generated-channels map and roaming lists) are collapsible, start collapsed, and
  the fold state is stored per codeplug (`ui_expanded_sections`, written directly to the config file, never marks the form
  dirty). "Alle aufklappen/zuklappen" sit pinned above the map (they do not scroll with the form); collapsed sections leave no white space.
- Map pickers: higher-contrast colours (scan list is now yellow), thicker hatching; six coloured buttons at the bottom switch
  DMR-/GPS-roaming/scan list on or off for all selected zones (on = zone colour, off = grey).
- DOK and Distrikt map pickers have a third state "Scanliste" (own colour; right-click checkbox, greyed for
  manufacturers without scan lists) next to DMR- and GPS-roaming. Cells with two or three flags are
  hatched in the colours of those flags; the legend lists all combinations.
- The DOK/roaming/scan selection lists show all their rows (no scroll bars).
- Every framed section of the zones editor (and the roaming/scan boxes) folds away by clicking its title
  (`_CollapsibleGroupBox`); "Alle aufklappen"/"Alle zuklappen" buttons on top (above the zones section
  of a codeplug tab, where the inherited view is disabled and does not take title clicks).
- DOK zone selection and the DMR-/GPS-roaming and scan-list selections (geo, DOK, Distrikt zones)
  share one list base (`_ToggleList`): no check boxes any more, a click toggles an entry and
  selected entries are marked blue and bold.
- Fine-stage prewarm ("Ausbreitungsrechnung fein") only builds and sends the cells that are not in
  the path-loss cache yet (a fully cached zone no longer serialises/hashes/sends ~500k cells).
- Per-codeplug zones editor (the heaviest section, ~450 widgets) is built lazily by
  `OverridableSection` (inner factory + `defer()`): only when the section is first shown, when its
  override is enabled, or when something needs it; wiring and device-dependent settings are queued
  and replayed in order. The Ortsverband catalog for the DOK lists is computed once per process
  (`_dok_catalog()`). A codeplug tab now builds in ~0.07 s (was ~0.36 s at the start of this work).
- DOK list bug: checked entries had no visible check box (the style sheet on the list made the
  style draw checked indicators invisibly) - the style sheet is gone (transparent base via palette),
  and selected DOKs are additionally marked bold on a tinted background.
- DOK zone selection (global and per codeplug): the ~1000 per-Ortsverband checkboxes became one
  wrapping checkable list per Distrikt (`_DokCheckList`, items are model rows, not widgets; a click
  anywhere on an entry toggles it). A codeplug tab has ~930 instead of ~1800 widgets and builds about
  twice as fast; bulk actions ("DOKs an/aus", loading a selection) notify once instead of per entry.
- "Rechenaufträge vorbereiten" no longer reads every repeater's path-loss cache file in Python just to
  count cache hits (~21 s for 1700 candidates); the hit/calculated counts come from Rust's own
  progress instead.
- Codeplug tabs after loading: the visible tab appears at once, then all others are built back to
  back while a small modal window with a progress bar, centered over the main window, blocks the
  interface (replaces the delayed one-tab-per-250-ms background build and its status-bar bar).
- A progress bar in the status bar ("Codeplug-Tabs werden vorbereitet: n/m") shows the background
  pre-building of the codeplug tabs and disappears when done.
- radioid.net repeaters with a wrong offset (sign flipped, or rx/tx swapped when it was computed):
  when rx + offset lies outside the band and reversing the offset puts both frequencies inside it,
  the higher frequency is now used as the repeater output (RX) and the lower as TX, resolving both
  cases at once (before, only the sign was flipped and RX stayed the listed frequency). One shared
  helper `_radioid_rx_tx()` serves the import and the comparison view.
- Form-edit replanning waits 15 s (was 4 s) after the last edit.
- Editing the configuration now restarts the background planning for the edited form, not only after
  Save: once the form has stayed unchanged for 4 s the planner restarts with the form data (unsaved
  edits included; an incomplete form just waits, no error dialog). Load/Save/worker/enable changes
  and the Start button plan the same source; Save skips a restart when that exact content is
  already planned.
- The codeplug tabs not shown yet are pre-built one by one in the background after loading (1.5 s
  after load, one per 250 ms, nearest to the current tab first), so switching finds them ready.
- The background planner no longer aborts the whole plan (red error bar) when one codeplug's final
  channel/zone assembly fails (e.g. a zone over the device's channel limit): the Radio Horizon
  results were already cached by then, so it logs a warning with the reason and continues with the
  remaining codeplugs.
- Path-loss precompute is ~12x faster on a benchmark (136k links: 61 s -> 5 s, byte-identical
  values): the DEM reader no longer takes the shared tile-map lock for every elevation sample (the
  cause of the low CPU load and of ~500 CPU-seconds burnt in lock contention), the cells of a job
  are computed in parallel (no straggler jobs), and without an event consumer the worker no longer
  streams one JSON event per link to Python (`stream_results: false`; Python re-reads the cache
  files). Background requests carry 4 jobs per thread now. Needs a rebuilt Rust binary.
- New progress phase "Rechenaufträge vorbereiten" (`jobs`): after the Rust planning, the pass that
  decodes the cached plans and builds the Rust jobs is reported under its own label instead of a
  second "Relais im Umkreis bestimmen"; progress widget and log pick it up from `PHASE_LABELS`.
- Background planning is stopped completely while foreground work runs (generation, map/zone
  builds, Radio Horizon tools) and resumes afterwards ("Background wartet" in the status display).
- Decoding cached candidate plans no longer calls H3 once per cell (per-zone parent list): the
  second "Relais im Umkreis bestimmen" pass after the Rust planning was a slow Python-only decode.
- The reachability decision ("Erreichbarkeitsprüfung") now runs in Rust too (`--evaluate`, parallel
  on the background-worker threads) with the Python evaluation as fallback; verified identical
  verdicts and link counts against the Python loop and on a full zone run (same accepted set).
  The Rust DEM reader loads each tile once (single flight) instead of once per thread that needs
  it, cutting CPU and memory on the first touch. Needs a rebuilt Rust binary.
- The GUI no longer writes log output to stdout/stderr: both are replaced by a sink feeding the
  background log window (`CPGEN_CONSOLE_LOG=1` keeps console output for development). Worker-count
  changes are applied only after the value settled for 1.5 s.
- Background log window has the same control strip as the main toolbar (CPU load, worker count,
  colored progress / "Background idle", one Start/Pause toggle) via the shared
  `_BackgroundControlsWidget`; the strip's progress display is as tall as the buttons.
- The background-worker setting now reaches Rust: background path-loss requests carry `threads`
  (dedicated rayon pool of that size) and the scheduler sends that many jobs per request - before,
  background requests were one job each and therefore ran on a single Rust thread whatever the
  setting was. A change restarts planning, so it applies immediately. Needs a rebuilt Rust binary.
- Mouse wheel never changes input fields any more: a tick over a spin box/combo box/slider scrolls
  the enclosing scroll area (or is ignored without one). Enforced app-wide in
  `_NestedScrollFilter` and recorded as a hard rule in AGENTS.md.
- Cache-Management: scroll area, one Start/Pause toggle, colored progress bars / "Background idle"
  text (shared with the main toolbar, which also gained a worker-count field and the total CPU load).
- Background log window follows the tail like a terminal: stays put when scrolled up, resumes when
  scrolled back to the end, plus a "Zum Ende springen" button while scrolled up.
- Background progress: per-request Rust progress is accumulated across the one-job-at-a-time
  background requests (it repeated "1194/1194" for every job), and identical/rapid log lines are
  de-duplicated.
- Radio Horizon candidate planning ("Relais im Umkreis bestimmen") now runs in Rust
  (`radiohorizon_precompute --plan`, rayon-parallel, worker count from the background-worker
  setting) for every candidate not yet in the planning cache; the results land in the same cache.
  Python only does the H3 snap. Verified identical to the Python planner (ground height, gate
  decisions and cell order) on 1800 candidates x 4921 cells: 134 s single-threaded Python vs
  4 s Rust. Falls back to Python planning when the binary is missing or too old - rebuild the
  Rust binary to use it.
- Allgemein tab: explanation of the Radio Horizon background calculation (purpose, effect of
  switching it off, system load, how to influence it), the worker count field and a live total
  CPU load percentage (no bar; sampled only while the tab is visible).
- Codeplug tabs are built lazily: loading a config only creates placeholders, the real editor is
  built when a tab is first shown (or when its widget is needed). Startup with 10 codeplugs drops
  from ~5.4 s to ~1 s; the dirty-tracking snapshot is kept consistent when a tab gets built.
- Radio Horizon: the per-candidate planning step ("Relais im Umkreis bestimmen") is cached per
  zone (`radiohorizon-candidate-plan`), keyed by repeater callsign/frequency/position and the
  zone/antenna/link-budget parameters, so changed or removed repeaters miss/drop out automatically
  after a source update while unchanged ones are reused. Shared by codeplug generation, map
  previews, PDF runs and the background planner; new "Kandidatenplanung invalidieren" button in
  Cache-Management.
- Faster startup: libyaml loader, cached OV lookups, cached flow-layout heights, fewer redundant
  checklist rebuilds, numpy/numba preloaded on a helper thread.
- Repeaters without coordinates from any source (radioid.net only has a city name) now get an
  estimated position: the city is geocoded via geoapi.world, restricted to the country implied
  by the callsign prefix (no guess when the prefix is unknown). The estimate is used for the Radio
  Horizon calculation and drawn as a square (instead of a circle) on the Leaflet maps and in the
  PDF, with a legend entry.

## v0.0.23 (2026-09-20)

- Radio Horizon background planner: "Hintergrundberechnung aktiv" and a configurable worker count
  (1..logical cores, default half) now live in Allgemein and Cache-Management and are stored in
  the config file. The toolbar bar shows one overall percentage over unique (zone, device
  parameters) units; Cache-Management shows separate codeplug and zone bars.
- Map labels use PDF-style decluttering (longest first, avoid markers/zone labels).
- Screen lock/sleep is prevented while the Hytera CPS automation runs.
- Viewer tab "Karte" renamed to "Vorschau-Karte"; repeater preset button renamed
  "Zurücksetzen auf Relais 15W ERP".
- Main-toolbar actions now wrap onto additional rows in narrow windows instead of disappearing
  behind Qt's three-dot overflow menu; background progress and controls stay grouped on the right.
- Added a live Radio Horizon background-job progress bar and start/pause toggle to the right
  end of the main toolbar. It stays synchronized with Cache Management and persists its state.
  An adjacent button opens a non-modal, continuously updated background-job log whose own
  Pause and Start/Resume buttons control the same worker state. The window explains that
  pausing is safe because generation calculates missing data live, though it may take longer.
  Cache Management exposes the same live log directly beside its background controls.
- Localized the data-source attribution entries in the About menu instead of always showing
  their English wording in the German UI.
- Clearly mark idle Radio Horizon planner lines as `HINTERGRUND` when their process-wide
  output appears inside a concurrently running codeplug generation dialog.
- Mark active codeplug-generation lines as `VORDERGRUND` and report its major post-zone
  phases, so background precomputation cannot make a still-running foreground build look idle.
- Added phase 1 of the persistent Radio Horizon Rust worker. The existing handoff-file CLI
  remains compatible; `--protocol jsonl` now provides a versioned stdin/stdout handshake,
  configuration, blockwise requests, durable streamed cache/calculation results, structured
  progress and errors, and clean shutdown. Added the complete architecture and rollout plan
  in `RADIOHORIZON_WORKER.md`.
- Added phase 2 of the persistent Radio Horizon worker: Python can now own and reuse one
  worker, validate its handshake, correlate structured events, reconfigure it, restart it
  after failure, shut it down cleanly, and fall back to the existing one-shot handoff after
  two protocol failures.
- Added phase 3 of the persistent Radio Horizon worker. Foreground zone generation and the
  Radio Horizon map now reuse the managed process, and streamed durable results update live
  Python cache objects directly instead of scanning every retained cache file after each
  run. Existing cancellation can terminate only the managed request owned by that thread.
- Added phase 4 of the persistent Radio Horizon worker: a bounded scheduler prioritizes
  foreground requests, splits background work at job boundaries for safe preemption,
  deduplicates identical concurrent requests, applies backpressure, and keeps cancellation
  independent for every subscriber.
- Added phase 5 background Radio Horizon planning. Loading or saving a configuration now
  supersedes stale work and precomputes every configured codeplug at background priority;
  progress and the configuration fingerprint are persisted, while Cache Management shows
  live status and provides pause and resume/replan controls.
- Added phase 6 GUI control for background Radio Horizon planning. Cache Management now has
  a restart-persistent enable switch, separate pause/resume controls, live codeplug and zone
  progress, automatic replanning after cache invalidation, and actionable error dialogs.
- Completed phase 7 of the persistent Radio Horizon worker. Removed the one-shot JSON-file
  handoff and fallback; GUI, CLI, and idle work now use only the restartable JSONL worker.
  Portable and installed builds bundle the platform-native worker, and every release job
  smoke-tests its protocol on Windows, Linux, and macOS.

## v0.0.22 (2026-09-20)

- Hytera CPS channel-import errors about invalid Rx/Tx frequencies now name the model and
  band selected in cpgen and explain that the opened CPS codeplug may belong to the opposite
  VHF/UHF hardware variant.
- Fixed PD755 Conventional Channel XLS import rejecting row 2 in both Digital and Analog
  sheets as "Rx, Tx Frequency ... not valid": receive/transmit frequencies are now stored
  as numeric XLSX cells with six-decimal formatting instead of numeric-looking text cells.
- Removed the slow burst of small helper windows before the Windows GUI appeared. Hidden
  geo-zone and per-codeplug maps now create their QtWebEngine/Chromium processes only when
  first shown; the initially visible map starts after the main window has painted.
- Fixed Hytera CPS Scan/Roam List verification for every supported model line: after each
  tree double-click cpgen now checks the CPS record counter and retries when CPS silently
  leaves the preceding record open. This prevents a correctly written final Scan List from
  being read as a false duplicate of the first list and rejected.
- Added a New Codeplug Wizard (Tools menu, toolbar, and auto-started on a genuinely fresh
  install with no config yet): an optional, mandatory-together API-token step for
  repeaterbook.com/repeatermap.de (skipped once either already has one), then
  Gerätename/Rufzeichen/Hersteller/Modell, then an optional Heimat-DOK - creates a whole
  starter config on a fresh install, or just adds one new codeplug (and, additively, one
  Heimat-DOK) to an already-open one, then builds and shows the result. Renamed
  "Geräte-ID" to "Gerätename" in the Codeplugs editor to match.
- Wizard follow-up: Gerätename now prefills with "Funkgerät" (numbered "-2", "-3", ... if
  that name is already used by another codeplug in the same config), and Modell defaults to
  "AT-D890UV" when Hersteller is Anytone. Also fixed a stale-selection bug in the Heimat-DOK
  step: since that field is an editable search box, clearing its text after browsing it
  could leave an earlier, no-longer-displayed DOK match silently selected underneath.
- Wizard follow-up: the Heimat-DOK step now also asks "Lokal" (this codeplug's own zones
  override only) vs "Global" (the shared zones every codeplug inherits), with a live
  "Was passiert?" explanation of the exact effect. "Lokal" sets only the picked DOK (or,
  with none picked, a "Bayreuth, Germany" 10 km geo-zone) on the new codeplug, nothing else;
  "Global" adds the DOK to the shared zones, or that same geo-zone only if no global geo-,
  DOK-, or Distrikt-zone exists yet. Both enable "Funkabdeckung außerhalb der Zonengrenzen"
  at the matching scope.
- Wizard bugfixes: Next stayed permanently disabled once Gerätename/Rufzeichen were filled
  in, because the pre-filled Gerätename field never satisfied QWizard's own mandatory-field
  tracking (fixed with an explicit `isComplete()` check instead); the "Was passiert?" text
  on the Heimat-DOK step could get clipped at the window's own bottom edge (the wizard now
  has an explicit minimum size); the Lokal/Global default could show wrong on first paint on
  Windows; and an explicit "Zurück" button was added to the button row alongside the
  header's own back arrow. Also renamed the Tools-menu/toolbar action to
  "Neuer-Codeplug-Assistent".
- Fixed the codeplug viewer window's [X]/Escape close doing nothing (the bottom
  "Schließen" button still worked): `CodeplugActionsWidget.wait_for_pdf()`, dead code left
  over from before PDF generation moved elsewhere, referenced an attribute the class never
  set, silently aborting the close-button's own cleanup step with an uncaught error before
  it could actually close the window. Removed the dead method.

## v0.0.21 (2026-09-15)

- The generated PDF documentation is now localized the same way as the rest of the UI
  (codeplug_pdf.py uses i18n.tr() directly - a plain, Qt-independent module, so this also
  works unchanged from cpgen.py's CLI path). An automated audit (every literal tr() call
  checked against the English catalog) also closed every other gap it found across
  config_gui.py, including several the final_country_split/PDF-viewer work in v0.0.20 had
  itself introduced.

## v0.0.20 (2026-09-15)

- PDF overview country borders now use cached Natural Earth Admin-0 geometry. The former
  convex hull around country-zone repeater points connected outliers with long diagonal
  lines across Europe; it has been removed, with no invented fallback when border data is
  temporarily unavailable.

- The geo-zone editor now explains why `split_by_country` is disabled for `area`: final
  geo-zones are separated by country for frequency-plan safety by default, while this option
  only changes whether waypoint routes split by country before or after capacity splitting.
  Its label, tooltip, model comment and example configuration now state that distinction.

- The first PDF map now contains only repeater points and zone outlines. Repeater names,
  zone names and the map legend are suppressed there; detail maps remain labeled.

- Added a shipped, installed CEPT per-country allowed-frequency list
  (`data/cept-frequencies.yaml`, extracted from DARC's own compiled "Countries with CEPT
  Licence" list) and a new `cept_frequencies.py` loader. A geo-zone's own candidate relay
  selection now excludes any relay whose input frequency (what the radio would transmit on)
  isn't licensed for use, under at least one CEPT licence class, in every country the zone
  covers - with a clear warning naming the zone, the offending country, and the frequency.
  The previously always-on "one zone per covered country" split is now configurable per
  geo-zone (`final_country_split`, default `false`, every mode) - a multi-country zone now
  stays merged into one by default, relying on the new legality filter instead of physical
  separation to keep it usable everywhere it's offered; checking it restores the historical
  one-zone-per-country split.

- PDF generation now reports completed zones as both a count and percentage. The Actions
  tab shows a progress bar such as `Zonen 3/20 (15 %)`, and context-menu generation shows
  the same values in a modal progress dialog.

- PDF channel tables now use the full page width, with narrower fixed columns freeing up
  room for the "Kanal" column - by far the most variable-length one - which wraps an
  overlong name onto up to two lines before shrinking its font or truncating, instead of
  needing a barely-legible tiny font for a busy combined row. Roaming zones/lists and scan
  lists no longer get their own separate map+table pages; their member channels are marked
  ("R"/"S") right in the zone table they already appear in.

- DOK-Zones and Distrikt-Zones now also get the two always-added IARU Region 1 FM calling
  channels a geo-zone already got regardless of what matched geographically.

- PDF repeater-label leader lines are thicker (0.35pt -> 0.7pt) and label candidate positions
  are spaced further apart, reducing clutter around dense repeater clusters.

- PDF documentation is now always generated as part of normal codeplug generation and
  included in the zip, instead of only on demand from the GUI - `cpgen.main()` renders it
  right after building `view-snapshot.json`, best-effort (a failure there is logged, never
  turns an otherwise-successful generation into a failed one). The Actions-tab button and
  editor context-menu action now just open the already-generated file instead of rendering
  it themselves; the background PDF worker/progress-dialog machinery this replaced is gone.

- Every PDF page's footer now carries a fixed legend for the "R"/"S" roaming-list/scan-list
  membership markers. Country/prefix zone tables ("Tabellen aller Zonen und Listen") continue
  on the same page instead of each always starting a fresh one, with a fixed gap between
  chained tables so a table's title never overlaps the previous table's last row.

- PDF channel tables now collapse channels sharing the same RX/TX frequency pair into one
  row. Channel names, color codes and CTCSS values, modes, and networks are deduplicated
  and combined in their respective cells.

- PDF channel tables now print color codes only for DMR channels. FM and other analog
  channels show their CTCSS values and ignore stray source color-code fields.

- Repeater labels now show generated channel names instead of bare callsigns. Their
  background uses the marker's mode/network color, with automatically selected black or
  white text for contrast in both PDF and interactive maps.

- The first PDF page is again an overview map. It shows every codeplug repeater without
  repeater labels and adds labeled outlines for generated country, geo, DOK and district
  zones while preserving the following duplex map/table pairs.

- The PDF logo now stays fully above the header divider on portrait pages instead of
  overlapping it beside the callsign and DMR ID.

- Codeplug PDFs now use portrait pages and duplex pairing: a full-page labeled map starts
  on the left-hand page and its channel list follows on the right. Unlabeled maps and their
  captions are removed; required blank pages preserve the pairing after long lists.

- Repeater labels on PDF maps now use light-gray backgrounds and greedy placement around
  each marker. Dense maps try several positions and choose the least-overlapping fallback.
  Interactive map labels use the same light-gray background.

- Each editable codeplug tab now offers PDF generation in its context menu. The action
  rejects unsaved editor changes and generated output that predates the current saved
  configuration, instead of silently documenting stale data.

- Codeplug PDF maps now use the same OpenStreetMap tile background and mode/network color
  legend as the GUI, including streets, cities and attribution. Tiles are cached locally
  and reused across PDFs. The page header labels both the callsign and DMR ID explicitly
  and reserves the logo's space. Large codeplugs with more mode/network combinations than
  the fixed palette now use shared hexadecimal fallback colors, which both Leaflet and
  ReportLab accept.

- qdmr exports now include FM/DMR positioning systems, automatic APRS intervals and channel
  references. AnyTone exports also carry supported APRS extension fields for transmit and
  pre-wave delays, report filters and PTT reporting. Unsupported optional/key settings stay
  explicitly documented in the generated qdmr notes.

- AnyTone roaming-channel names now retain the real 12.5-kHz receive frequency instead of
  rounding it to 1 kHz (for example, 439.21250 is named `R439,2125...`, not
  `R439,212...`). Two-digit color codes still fit the CPS 15-character name limit.

- Every successfully generated codeplug now has an Actions tab with a PDF button. The
  landscape handbook uses the saved final-run data and includes the cpgen logo, an overview
  map, labeled and unlabeled detail maps for geo/DOK/district zones, scan lists and roaming
  lists, complete membership tables, frequencies, color code/CTCSS, mode/network, and a
  separate table for channels without coordinates.
- Radio-horizon generation now reads the current `log_level` setting for per-zone debug
  output instead of the removed legacy `verbose_generation_log` field.

- Copernicus DEM downloads now use the same per-tile cross-process lock in Python and the
  Rust prewarmer. Concurrent GUI, CLI, or prewarm runs sharing a cache download each tile
  once, reuse either the completed tile or missing marker, and still fetch different tiles
  in parallel.

- Right-click a geo-zone on the inline, overview, or codeplug map to open its existing
  editor. Split pieces open their source zone; codeplug maps edit the active local
  override or inherited global zone.

## v0.0.19 (2026-09-12)

- Linux releases now provide x86_64 DEBs for Debian 12/13 and Ubuntu
  22.04/24.04/26.04, plus RPMs for openSUSE Leap 16.0 and Tumbleweed.
  All packages share a portable payload built directly on Ubuntu 22.04, with
  distribution-specific runtime dependencies and filenames. The workflow checks
  every package and tests installed GUI startup on Ubuntu 22.04, without Docker.

## v0.0.18 (2026-09-12)

- Radio Horizon: clicking a repeater once its zone's own coverage has been calculated now
  zooms to fit both the repeater and the zone, and draws the zone's complete hex grid
  (not just already-computed cells) colored by the same signal-quality scale used elsewhere,
  with a thicker outline on any cell actually reachable from that repeater - computing
  whatever's still missing in the background instead of leaving it blank.

- Hytera: corrected the real per-list channel capacity for Roam Lists and Scan Lists from 32
  to 31 - CPS's own "Members" list always reserves its first row for a permanent, non-removable
  "Selected" placeholder, so only 31 of the 32 rows are ever available to real channels
  (confirmed live for Roam List after a generated 32-member list failed to program).

- Hytera/AnyTone: a zone that's both a roaming zone and a scan list now gets genuinely
  different Roam List and Scan List names (e.g. `~-B06BAYREUTH` vs. `$-B06BAYREUTH`) instead
  of both rendering the same one, so the two are distinguishable in CPS's own combined
  picker.

- Hytera CPS automation: Analog Channels now get their own Scan List reference set
  automatically (a new per-channel correction pass, mirroring the existing Digital Channel
  one), matching Digital Channels already getting their own Roam List reference - the two
  list kinds are now consistently assigned to the channel type each actually applies to.

- Hytera: an oversized OV/Distrikt roaming zone (more BrandMeister DMR repeaters than the
  device's own per-roaming-zone limit) is now truncated to fit instead of refusing to
  generate the codeplug at all - the same treatment an oversized scan-list selection already
  gets. Also fixed the device-limit check itself to evaluate a zone's own already-truncated
  membership instead of re-deriving it from scratch, which could still fail even after
  truncation had already fixed it.

- Hytera CPS automation: Scan Lists are now fully synced in two passes, mirroring Roam List -
  aliases reconciled right after Roam List's own first pass (before Channel clicking/import,
  so the Scan List/Roam List picker stays short and correct), then real membership
  (Available/Members) reconciled right after Roam List's own second pass. Any pre-existing
  Scan List not in the current codeplug is deleted, including one built manually outside
  cpgen - every run fully replaces CPS's own Scan List roster. A per-channel Scan List
  reference (the kind Roam List also writes per digital channel) is not written yet.

- Hytera and AnyTone: scan lists are now opt-in per geo-/OV-/Distrikt-zone ("Scanlist
  aktivieren" in the zone editor), replacing the old fit-based automatic assignment
  entirely. An oversized selection is truncated to the device's own per-list channel
  capacity instead of simply not becoming a scan list. AnyTone additionally duplicates a
  channel shared by more than one selected scan list, so each one keeps its own distinct
  `Channel.CSV` "Scan List" value instead of the channel being assigned to only one of them
  (Hytera's own `ScanList.csv` format has no such per-channel constraint and needs no
  duplication).

- Hytera: the CPS import action now uses the Radio ID and alias captured from the exact
  generation run. Profiles whose DMR ID is resolved through radioid.net no longer pass an
  empty ID from the raw YAML configuration to CPS. Newly generated view snapshots store
  this identity alongside the existing map and capacity data. The shared DMR-ID policy now
  also materializes the smallest registered ID on the codeplug; AnyTone had previously
  hidden this missing step with a backend-only fallback.

- Hytera: restore retrying while a non-record settings page is still loading.
  The Radio-ID validation fix had accidentally made a transient missing
  Accessories page fatal because both conditions use `HyteraAutomationError`.
  A dedicated validation-error subtype now propagates CPS rejections while page
  lookup failures keep retrying. Verified live on PD785G with every GPS/RRS
  Accessories value read back after commit.

- Fixed the DOK/Distrikt map picker's right-click DMR-/GPS-Roaming checkboxes: an HTML-
  attribute quoting bug (`JSON.stringify()`'s double quotes colliding with the
  double-quoted `onchange="..."` attribute they were embedded in) meant clicking either
  checkbox silently did nothing at all - no map repaint, no effect on the underlying
  checklist. Fixed for both pickers at once (shared JS).

- Hytera: fix PD785G Radio ID programming and verification. CPS validates the
  ID only when focus leaves its Basic page; retries now include that page change
  instead of repeating an unvalidated write. Settings navigation reports the
  validation message instead of silently dismissing it, binds to the known main
  window, and waits briefly for a newly opened ID field to populate before the
  final comparison. Verified live with `2632448 / DK0BT-Shack`.

- Fixed the codeplug status bar showing "-" for Hytera's "Roaming-Zonen"/"Max. Roaming-
  Kanäle je Zone" - an attribute-name mismatch (AnyTone's max_roaming_channels_per_zone
  vs. Hytera's max_channels_per_roaming_zone) meant the stat was never looked up
  correctly; the "used" value is now also computed the Hytera-appropriate way (real
  BrandMeister roaming-zone member counts) instead of AnyTone's deduplicated table.

- Hytera: fixed a Roam List membership sync failure ("Kanal ... konnte der Roam-Liste
  ... nicht hinzugefügt werden") when a Roam List is already at the device's real
  member cap and needs both a new member added and a stale one removed - stale
  members are now removed first (stopping short of ever touching the list's last
  row) to make room, before the usual add pass runs.

- Hytera: fixed a PD755-specific Accessories-page failure ("Nur 0 Wertefelder ... 'Report
  Interval Time [day]' ... gefunden") - its much larger Accessories page reuses that exact
  label for a second, unrelated Telemetry field, and the currently-inactive one's controls
  stay "parked" at a fixed corner position, sorting ahead of the real, active one. Both
  label-matching helpers now prefer a visible match over a parked/invisible one.

- Hytera: `_find_row_value_controls()`'s "not enough value fields found" error now lists
  every other control in that same row (class/text/position/visibility), to help diagnose
  any future model-specific Accessories-page layout difference in one round trip.

- Hytera: the Channel import/export round trip now waits up to 90s (was 20s) for each of
  CPS's own dialogs, instead of timing out - a large codeplug (160+ Digital Channels)
  needs longer than 20s for CPS to finish validating/reconciling that many rows.

- Hytera: a simplex repeater (rx frequency == tx frequency) is no longer offered as a
  DMR roaming member - confirmed live that Hytera CPS cannot enable "IP Multi-site
  Connect" on such a channel at all, and then refuses to show it in a Roam List's own
  "Available" pool, breaking the live sync outright. The channel stays a normal, non-
  roaming zone member; a distance-truncated roaming zone now lets the next-farther
  eligible repeater fill the freed slot instead. AnyTone's own roaming is unaffected.

- Hytera: a channel that ends up a roaming member of two or more `roaming_zone: true`
  zones at once now gets a distinct copy per zone (inserted into that zone's own
  channel list and Roam List) instead of one ambiguous shared channel - Hytera's
  RoamList.csv references a zone's regular member channels directly, so a shared
  channel could only ever belong to one Roam List on the real device. Generation is
  refused with a clear error if the extra copies push the codeplug over the device's
  total channel limit.

- A plain, network-less "DMR" channel is now dropped whenever the same repeater site
  also produced a real networked one (DMR + BrandMeister -> BrandMeister, DMR + DMR+ ->
  DMR+, etc.) - this only happens when a cross-source repeater merge left two separate
  records for the same site un-unified. Two genuinely different real networks at the
  same site (e.g. BrandMeister and DMR+ both matched) are both kept as before.

- A single-point geo-zone ("area", or a 1-point "waypoints" entry) too large for the
  target device now aborts generation with a clear error by default, instead of
  silently auto-shrinking its own radius. Turning on "Kanäle nach Abstand zu diesem
  Punkt sortieren" switches this to an automatic distance-based truncation instead
  (farthest channels dropped first), applied separately to the zone's own channel
  count and, for a roaming-flagged zone, to its roaming-eligible subset - the latter
  narrows only which channels count as roaming members, never removes them from the
  zone. A dropped channel disappears from the codeplug entirely only if no other zone
  (country, hotspot, another geo-zone, ...) still needs it. Multi-point "waypoints"
  routes are unaffected - they keep their existing route-splitting behavior.

- Hytera: automate GPS/RRS position reporting (Conventional > General Setting >
  Accessories/Network) and enable every "One Touch Call / Menu" item except
  "Rent", all run before every other CPS edit. Digital channels also get their
  own "Location Info Revert Channel"/"RRS Revert Channel" fields alongside the
  existing "IP Multi-site Connect". Menu items are discovered live (checkbox
  set is device-model-specific) rather than a hardcoded list; GPS/RRS target
  values are confirmed from real screenshots of an already-configured PD755.

- Pin the Hytera codeplug's shared default contact to the top of both the
  device's own alphabetically-sorted Contacts menu and CPS's unsorted Tx
  Contact Name combo, instead of relying on the device sort alone.

- Verify a Hytera Digital/Analog Channel XLS import actually created every
  target channel by re-exporting and comparing afterward, instead of trusting
  CPS's own success dialog alone - a live PD985 run had one analog channel
  silently missing despite a reported-successful import. Also fixes Zone/
  ScanList/RoamList generation silently dropping any listen-only member.

- Every digital channel's default Receive Group List/TG List now references
  every pinned talkgroup ("BM Pinned"), not just the ones normally running on
  TS2 ("BM Pinned TS2") - rewired rather than renamed, since both lists are
  independently useful and already exported.

- A repeater's "BrandMeister" network tag now requires an actively connected
  device (checked against the registry's own fetch time, not wall-clock "now"
  - the local device-registry cache is itself cached for up to 90 days), not
  just presence in BrandMeister's device registry.

- Speed up radioid.net DMR-ID resolution for a large Last Heard sweep: cache
  freshness for the whole batch is now determined from one directory scan
  instead of a stat() call pair per ID.

- Fix Hytera Roam reconciliation mixing stale tree captions with real record
  aliases after duplicate deletion. Re-read actual fields after every mutation
  and verify renamed records after reopening them. Roam navigation binds to the
  known main window and reports CPS alias rejection instead of searching for the
  navigation tree inside the error popup.

- Fix Hytera OV-channel imports rejected silently when CSV formula protection
  adds an apostrophe to an already 16-character alias. Decode that transport
  prefix before native import, preserving names and ZoneList references; write
  native XLSX values explicitly as text. A failing OV simplex channel was
  successfully imported and re-exported with the corrected alias. The subsequent
  full import's CPS tree matched all 69 digital and 182 analog target aliases.

- Hytera CSV import no longer treats a 1750-Hz repeater-access tone burst as
  RX/TX CTCSS. Keep these channels without CTCSS and warn that the tone burst
  must be triggered on the radio. Applies to existing generated CSVs and
  listen-only channels as well; ordinary CTCSS tones remain unchanged. Verified
  live: CPS rejects 1750-Hz CTCSS, and all five affected channels import correctly
  after the fix.

- Fix Hytera radio reads getting stuck and re-prompting when CPS parents its own
  "Read successfully" alert to the Read dialog instead of the main window. Stop
  contact export/import and channel export from silently accepting CPS rejections
  disguised behind the same "CPS" dialog title used for success. Truncate and
  deduplicate contact aliases to CPS's real 16-character, no-duplicates limit, and
  declare its real 1024-contact ceiling so oversized codeplugs get an early, clear
  warning instead of a failed live import.

- Fix Hytera contact references with duplicate names (e.g. TG 1 and TG 9 both named
  Local): import, RX groups and TX channels share canonical aliases by ID. Verify the
  imported contact roster before continuing; wait for RX membership changes and stop
  on unresolved groups. Roam reconciliation preserves aliases regardless of tree order,
  reuses obsolete records and verifies surplus deletions instead of rebuilding every list.

- Fix foreign repeatermap stations being assigned to Germany and appearing in `#DL`
  alphabetical zones. Partition the shared response by fixed-station callsign allocation
  before country-specific merging; generation and source comparison share the fix.
  Existing raw caches are filtered on read; old comparison snapshots are invalidated.

- Remove the 468 tracked Radiohorizon preload-cache files. Builds and runtime already
  support an absent preload directory; locally calculated user caches are unaffected.

**A combined FM channel's own multiple link-node networks now concatenate in a fixed
order - EchoLink, AllStar, IRLP - instead of alphabetically** (which used to put AllStar
before EchoLink). Applies to both the channel name and the channel's own "network" field.

**radioid.net/geoapi.world's own optional API-token/key fields now say plainly that they
work fine without one** (anonymous request; a token/key only raises the rate limit) -
unlike repeaterbook.com/repeatermap.de, which are skipped entirely without a token.

**HTTP 429 rate-limit messages (repeaterbook.com/radioid.net) now explain what an HTTP 429
actually means** - "too many requests in a short time, not a cpgen problem" - instead of
just citing the bare status code/cooldown timestamp.

**Each stored API-token/key field (repeaterbook.com/repeatermap.de/radioid.net/
geoapi.world) now has its own "🗑 Löschen" button** to actually clear it - previously the
only way to change one was to type a new value over it; there was no way to clear a stored
token/key back to "not configured" from the GUI at all.

**Fixed a freshly saved geoapi.world API key not taking effect until the app was
restarted** - the cached geoapi.world client is now rebuilt after every save and after
loading a different config file, instead of staying built from whatever was on disk the
first time this session ever needed it. Also added a persistent note above the token/key
section that a newly typed value only becomes the stored one after saving.

**A brand-new manual DMR channel's own color code now defaults to 1 instead of "(keine)",
and its bandwidth row is labeled "Bandbreite" instead of the incorrect "Kanalabstand".**

**The qdmr export now also covers the AT-D890UV (reusing the plain AT-D878UV qdmr target,
with a warning that this specific pairing isn't officially confirmed)** - fixing, along the
way, a real bug that would have made this crash: the digital-channel contact-name lookup
now reads AnyTone's own per-model `contact_column_name` instead of a hardcoded column name,
since the AT-D890UV alone names that column differently from every other model.

- Generate an additional `qdmr/codeplug.yaml` plus usage notes beside the native CSVs
  (also inside ZIP output) for all 18 supported cpgen AnyTone/OpenGD77 model variants.
  Preserve final FM/DMR channels, tones, RX-only flags, contacts, radio IDs, receive
  groups, zones and available scan/DMR roaming lists. AT-D890UV and Hytera are excluded.
  Document unsupported APRS reporting, GPS roaming circles and CPS/key settings.

**The codeplug map's zone list now defaults to showing only DOK-Zonen (Roaming-Zonen
off), and gained a new "GPS-Roaming-Zonen" group visualizing every GPS-Roaming zone's own
exact geofence circle, plus a per-heading "an"/"aus" button pair for every group** -
previously only a single global "Alle an"/"Alle aus" pair existed, DOK-Zonen defaulted off,
and there was no way to see a GPS-Roaming zone's own circle on the map at all.

**AnyTone Optional Settings import is now opt-in under Device defaults.** By default
its CSV is generated but excluded from the LST, preserving existing CPS key assignments.
A visible warning explains that enabling import sets the banner but resets all
programmable keys to Off. The LST count adjusts automatically.

**Fix AnyTone GPS-Roaming zone references being shifted by one.** GPS references now
use zero-based zone positions; normal Zone.CSV row numbers remain one-based. The previous
Neumarkt reference selected the following Freenet zone in the user's 878 CPS import.

**AnyTone OptionalSetting startup text now uses the codeplug callsign and device ID**
in `Start_Char` and `Start_Char2`, replacing reference-template operator text during export.
Shared templates remain unchanged between codeplugs.

**Overall zone ETA excludes zones without geographic support points or external
repeater candidates**, in addition to whole-zone cache hits.

**AT-D878UV models use the supplied OptionalSetting preferences** from a dedicated
878 template. The existing 868/578 and 890 templates remain separate.

**The DOK-/Distrikt-Zonen map pickers now color each zone by its DMR-/GPS-Roaming status
(Normal/DMR-Roaming/GPS-Roaming/both-as-a-two-color-hatch), with a corner legend, and a
right-click context menu to toggle both flags directly on the map** - they used to show
only a plain selected/not-selected color.

**The Roamingzonen device-limits label now covers GPS-Roaming too, with a live "X von
max. Y ausgewählt" count for both DMR-Roaming and GPS-Roaming, updating as you check
boxes** - it used to show only static DMR-roaming device maximums with no live count and
no mention of GPS-Roaming at all. The surrounding group box is now titled "DMR- und
GPS-Roamingzonen", and the BrandMeister-cluster catalog box (DMR-roaming only) is now
labeled as such.

**DMR (frequency-)roaming and GPS Roaming are now two entirely independent selections,
for Geo-/DOK-/Distrikt-Zonen alike, and GPS Roaming now also covers geo-zones (it never
did before at all).** A group of DMR repeaters a radio auto-switches between by signal
strength (DMR roaming) and a GPS-triggered zone auto-activation (GPS Roaming) are two
different AnyTone features that used to share one selection - now each zone kind gets its
own "... als DMR-Roamingzone aktivieren" and "... als GPS-Roamingzone aktivieren"
checklist, side by side, each with "Alle aktivieren"/"Alle deaktivieren" buttons and a
space-saving multi-column layout.

**Fixed a roaming OV zone that's too big and gets split into alphabetical prefix-range
chunks generating one duplicate GPS Roaming entry per chunk.** It now generates none at
all for that OV, instead of several identical (same center/radius) GPS Roaming zones that
could burn through AnyTone's hard 32-zone GPS Roaming cap and abort generation entirely.

**DOK zones (per-OV and per-Distrikt) now appear directly under the geo-zones in a
generated codeplug's zone list, ahead of the marine/PMR446/Freenet/LPD433 zones** - they
used to sit after all of those instead.

**An FM repeater that belongs to more than one of its own link-node networks (EchoLink/
IRLP/AllStar/WIRES-X) now gets a single combined channel instead of one per network.**
Scoped to FM only (not DMR, where different networks usually mean a genuinely different
color code/talkgroup setup). The combined channel's name abbreviates each network
(EchoLink->EL, IRLP->IRLP, AllStar->AS, WIRES-X->WX) and concatenates them with no
separator, to leave more of the channel name's 16-character limit for the callsign/band
prefix in front of it - e.g. a repeater on both EchoLink and IRLP now gets one
"...-70ELIRLP" channel instead of two separate "...-70ECHOLIN"/"...-70IRLP" ones.

**Removed the duplicate "default DMR contact" fields
(`default_contact_id`/`default_contact_name`/`default_contact_call_type`) - both the GUI
field and the underlying config field, entirely.** They duplicated the "Talkgroups" tab's
own `default_talkgroup` (already global-and-per-codeplug-overridable). Every builder
(AnyTone, OpenGD77, Hytera) now falls back to one shared hardcoded constant, TG 8
("Regional"), whenever no `default_talkgroup` is set - unifying four previously
independent fallback mechanisms (AnyTone's and OpenGD77's own GUI-editable fields, Hytera's
inert placeholders, and `cpsprogrammer.py`'s own separate hardcoded `(7, "XLX")`) into one.
An old saved config that still has one of the removed fields keeps loading fine - they're
now silently discarded on load, same as other removed legacy fields.

**"Manuelle Kanäle" is now overridable per codeplug, and each codeplug can opt into a
dedicated zone holding all of its own manual channels.** A new "Manuelle Kanäle" tab on
each codeplug lets it replace the global manual-channels list with its own (same
override pattern as Contacts/Talkgroups). `ZonesEditor` (global and per-codeplug) gained
a "Zone für alle manuellen Kanäle generieren" checkbox, greyed out unless that section
actually has manual channels to build a zone from - the zone is never built at all when
there are none, regardless of the checkbox.

**The zone-progress bars in the codeplug-generation dialog now hide once the map/result
view is shown**, instead of staying visible above it for no reason.

**Fixed "Ausbreitungsrechnung fein"'s progress bar sitting frozen for a long time before
suddenly finishing fast.** The decision loop behind it (which coarse cells came back
"undecided" and need fine-grained refinement) called a vectorized numpy function per
single cell instead of batching a whole candidate's cells at once - confirmed 35x faster
in a synthetic benchmark with identical results. The bar also now shows "wird vorbereitet"
instead of "wartet" while this decision is running.

**Each codeplug now has its own "Codeplug-Einstellungen" tab** (Rufzeichen, Geräte-ID,
Hersteller, Modell, DMR-ID, APRS-Einstellungen, Default-Talkgroup - previously sitting
directly above every sub-tab regardless of which one was open). Opening an existing
codeplug now shows "Zonen" by default instead of "Geräte-Standardwerte"; creating a brand-
new one ("+ Neuer Codeplug") jumps straight to the new "Codeplug-Einstellungen" tab
instead, since there's nothing to look at in "Zonen" yet.

**Mouse-wheel zoom over the DOK/Distrikt map pickers no longer scrolls the window behind
them instead of zooming the map** - both now always zoom on scroll, since (unlike the main
channel map) neither picker dialog has any other scrollable content the old click-to-
enable behavior was protecting.

**The DOK-Zonen editor's "+ auch alle DOKs im Distrikt" checkbox is gone, replaced by a
"DOKs an"/"DOKs aus" button pair on each Distrikt's own row** - "an" checks every one of
that Distrikt's own individual OV checkboxes at once (the same effect the removed checkbox
had), "aus" clears them again, both scoped to just that Distrikt. A new "🗺️ Distrikte auf
der Karte auswählen" button (placed just left of the existing per-OV map picker, both now
flush at the row's own right edge) opens a map picker for Distrikte (each one's own merged
territory, clickable, same idea as the existing per-OV map picker) that toggles a
Distrikt's own "Zone erzeugen" checkbox directly.

**Python no longer computes path loss for zone-coverage evaluation - only the Rust
`radiohorizon_precompute` binary does.** A link missing from the cache (no build of the
binary, a failed/cancelled Rust run, a genuine desync) now raises an error that skips just
the affected repeater (reported, same as before), instead of Python silently falling back
to its own copy of the same physics. That fallback (a second, independently-maintained
port of the same model Rust already implements) is removed entirely; the GUI's own
detailed single-link terrain view is untouched and still computes on demand.

**Renamed the three zone-progress phase labels to describe what they do, not their
internal stage name**: "Vorbereitung" -> "Relais im Umkreis bestimmen", "Prewarm 1"/"2" ->
"Ausbreitungsrechnung grob/fein". Now one shared label lookup instead of two
independent copies (the progress bars and the plain-text log lines, which previously
leaked the raw internal stage key).

**The codeplug generator's live log box is now hidden while a non-verbose run is in
progress**, since it stayed empty anyway ("Ausführliches Generierungsprotokoll" off
suppresses everything but rare important messages) - the per-zone progress bars stay
visible regardless. It reappears automatically once the run ends, showing the embedded
result view (a failed codeplug's own log tab lives there) or, if nothing could be
embedded, whatever the log did capture.

**A link Rust cannot compute at all (e.g. a target point genuinely outside DEM coverage)
is now recorded in the cache instead of silently dropped, and Python honors that record
instead of reporting it as an unexpected cache miss.** The record expires after 24h, so a
later run retries it in case the original failure was transient. Rust logs every such
event. Previously such a failure aborted the rest of that job's own cell list too, and a
live re-attempt of the same terrain-coverage gap could crash the whole zone check with an
uncaught exception every time it recurred.

**Removed the standalone Python/preload batch precompute tools and their three VS Code
launch entries.** Normal zone generation retains its Rust prewarm bridge and existing
preload-cache reading support.

**ETA displays now include explicit time units** (`h`, `min`, `s`) in zone progress
bars and Python/Rust precompute logs, including completed and cached phases (`0 s`).

**VS Code now offers GUI and CLI launch configurations**, alongside the existing
precompute configurations. Both build the Rust release before launching and use the
selected Python interpreter. Windows build tasks resolve Cargo from the rustup directory.

**Preparation and reachability progress now update every second while work completes,**
matching Rust prewarm progress. Detailed preparation logs retain their quieter cadence.

**The detailed-log switch also covers device-band exclusion counts and per-zone cache
hit summaries.** These generation-level messages previously bypassed the zone logger's
verbosity setting. Zone-start messages also require verbose logging. Quiet runs suppress
routine coverage logs; JSON progress and important warnings/errors remain independent.

**Zone generation and channel previews now show five progress bars with percentages and ETA.**
The current zone has preparation, Prewarm 1, Prewarm 2 and reachability bars; the overall bar
counts completed coverage zones for the current codeplug. Cached/skipped stages are
explicit, and failures do not advance the completed-zone count. Overall ETA samples only
completed non-cache zones, excluding both the duration and count of whole-zone cache hits.
Preparation reports candidate-planning progress before Prewarm 1. Rust and Python exchange
single-line JSON progress independently of the human-readable log. Under General,
`verbose_generation_log` enables detailed zone/Rust diagnostics (default off); concise
status, warnings and errors remain. Rebuild Rust and restart the GUI for JSON progress;
there is deliberately no text-log parsing fallback.

**Warm Rust prewarm skips redundant repeater DEM lookup.** Live prewarm passes the exact
site height already sampled by Python, in canonical integer millimetres. Rust can check
existing attenuation values without opening DEM tiles and batches cache-hit progress
updates per job. Older handoffs still resolve the height through DEM. Cache keys and
propagation results are unchanged; rebuild the Rust binary to enable the fast path.

**Rust prewarm now refreshes already-loaded Python attenuation caches.** Rust could finish
successfully and write all coarse/fine links while live evaluation still read a snapshot
from an earlier zone, reporting unexpected H3 cache misses. After each Rust invocation,
including partial failure, existing cache objects import new disk entries without losing
pending Python results. No cache deletion or propagation-version change is needed.

**A superseded codeplug build's worker thread now cooperatively stops itself instead of
running to completion in the background regardless.** Only its Rust subprocess used to be
killed; the Python thread kept going, silently touching shared cache files a newer build
also wrote to. It now checks a cancel flag between (and within) zones and stops promptly

- a still-running Rust subprocess gets killed within about a second of cancellation
instead of finishing its whole job list first.

**Path-loss cache writes now take a cross-process lock, not just an in-process one -
found and fixed the root cause of the still-unexplained live cache-miss regression.**
A superseded codeplug build's worker thread is deliberately left running in the background
(only its Rust subprocess gets killed - hard-killing the thread itself reproduced a real
segfault); that stale thread's own cache-file writes could race an independent process's
writes to the same file with no synchronization between them, silently dropping entries -
matching exactly what was observed (Rust reporting full success, yet specific cells
missing from the file it just wrote). Both `_RepeaterPathLossCache.flush()` (Python) and
`flush_cache_merge()` (Rust) now take a shared exclusive-create lockfile around their
read-merge-write cycle, with stale-lock stealing so a crashed writer can't wedge it forever.

**A zone check now aborts with a detailed error if the Rust prewarm and the real
evaluation drift out of sync (more than 20 unexpected cache misses), instead of silently
falling back to a slow, fully-live computation that would mask the regression.** Each miss
is logged with the repeater, frequency, radio height, the specific H3 cell (and whether
it's coarse or fine), and the exact cache filename it should have been in.

**Rust prewarm subprocesses no longer outlive a closed/superseded build, and (Windows)
can no longer survive the whole app being killed via Task Manager either.** Confirmed
live: ending the GUI via Task Manager "End Task" while a build's own Rust prewarm was
still running left it orphaned, independently writing to the same on-disk cache files a
later run also wrote to - two processes racing on one file can lose either one's values.
A superseded/closed build's own subprocess is now explicitly terminated; on Windows, every
such subprocess is additionally assigned to a Job Object that Windows itself kills the
subprocess through the moment this process exits, by any means.

**The Rust cache-prewarm's candidate-planning loop is now parallelized, and both its and
Python's own progress reporters show a cumulative-average rate instead of a windowed one.**
Confirmed live: a wide, multi-country GEO zone's planning loop (one DEM lookup per
candidate) ran candidates strictly one at a time despite different candidates typically
needing different, independently-fetchable DEM tiles - now uses the same thread-pool
pattern the real per-candidate evaluation loop already does. The previously EMA-smoothed
progress rate/ETA still visibly swung several-fold under real parallel load; both
implementations now report the cumulative average since start instead, which can only ever
move smoothly toward the true rate, never swing back and forth.

**The Rust cache-prewarm's candidate-planning loop no longer aborts entirely on one bad
candidate.** Confirmed live on a wide, multi-country GEO zone: a single candidate's DEM
lookup failure (e.g. a network hiccup fetching a not-yet-cached tile) previously killed
prewarming for every remaining candidate, since only the real per-candidate evaluation loop
(not this one) already isolated failures per candidate. Now matches that same fault
tolerance - one bad candidate is skipped and reported, the rest still get prewarmed.

**Terrain path-loss precompute has an optional Rust core (`rust/radiohorizon_precompute`,
`rust/copernicus_dem`).** Ports only the DEM-sampling/Deygout-diffraction math - H3, Voronoi
zone geometry, config, and live repeater APIs all stay in Python, unchanged. Cache-key
hashing and the on-disk cache format are byte-compatible with the existing Python
implementation, verified against real reference values (identical digests, path-loss within
1e-6 dB of a real `radiohorizon.calculate()` call), not assumed. `scripts/precompute_preload_cache.py --rust`
uses it for the maintainer's own bundled-cache build; it's entirely optional, at both build
and run time.

**Live codeplug generation now best-effort pre-warms the terrain path-loss cache via that
same Rust core before evaluating external zone candidates.** `radiohorizon_zones._prewarm_via_rust()`
mirrors the real per-candidate evaluation's own coarse-then-fine adaptive shape (two Rust
invocations: coarse H3 cells first, then only the fine children of whichever come back
"undecided"), sharing its candidate/cell-selection decision with the real evaluator via one
function (`_plan_candidate_cells()`) so the two can never disagree about what a candidate
needs. Verified against a real DOK zone: cache-hit rate on the real evaluation immediately
following the prewarm went from ~1% to 100%, with DEM/diffraction/geometry time in the
zone's own performance profile dropping to 0.0s/0% correspondingly. Missing Rust binary or
any handoff failure is caught and logged, never fatal - Python computes a resulting cache
miss itself exactly as before this change.

**Zone-type UI labels consistently say "DOK", never "OV", for the Voronoi-zone feature.**
Several checkbox/GroupBox labels and two warning messages still said "OV" (a leftover from
before the codebase settled on "DOK" as the abbreviation) while the internal code already
said "dok" throughout. Left untouched every place "OV" correctly names the real-world
Ortsverband entity or the separate `ov_frequenzen.py` round-table-channel feature.

**The Rust cache-prewarm's own candidate-planning loop, and both Rust's and Python's
progress reporters, now report on a wall-clock cadence instead of going silent or
jumping around.** A large GEO zone's candidate-planning loop (one DEM lookup per candidate)
could previously run for minutes with zero output, indistinguishable from a hang. Both
progress reporters' displayed rate/ETA also swung several-fold under real parallel-worker
load from being computed off only the last ~1-second interval; both now smooth it with a
matching exponential moving average.

**Concurrent DEM requests now share one tile download/decode per DEM instance.**
Workers waiting for the same tile receive the same result or failure, while different
tiles continue loading in parallel. Failed loads remain retryable, and tile refresh
waits for an active load before removing its cached data. Offline concurrency checks
covered 15 simultaneous readers, eviction, failures, missing tiles and refresh.

**DEM profile sampling now vectorizes tile grouping, pixel coordinates, and result placement.**
Offline comparisons matched the previous batch implementation and scalar lookup for
10,120 points, including tile boundaries, negative coordinates, nodata and missing tiles,
and repeated parallel reads. Cached-tile benchmarks improved longer profiles; small
profiles can still cost slightly more because of NumPy setup. Elevation values and
propagation cache identities are unchanged.

**Interior terrain-profile heights now retain DEM precision without millimetre rounding.**
Endpoint and antenna heights remain normalized for cache identity. Removing profile
rounding avoids per-sample conversion work; 120 synthetic links showed at most
0.00037 dB diffraction difference and no changes in line-of-sight or 50% quality
classification. Model version 7 invalidates older attenuation and zone-result caches,
so their first use requires recalculation; existing DEM tiles remain reusable.

**Zone reachability's per-candidate quality math is now vectorized and chunked.** The
per-cell link-quality formula runs as one NumPy call per 64-cell chunk instead of once per
cell in a Python loop, and candidate distance sorting uses a vectorized haversine batch
instead of a per-cell scalar `sorted()`. Exact per-cell early-exit order is unchanged.
Verified bit-identical accepted/rejected sets and support-point counts against the prior
scalar implementation on a synthetic zone.

**Zone reachability avoids unnecessary terrain work and reuses it per band.** Before
building any detailed profiles, a vectorized free-space/endpoint-horizon bound rejects
candidate relays whose potentially reachable H3 area cannot meet the configured minimum.
Zone support elevations are fetched in one DEM batch, scalar zone checks no longer build
GUI terrain-sample objects, and colocated channels in the same amateur band share one
band-centre attenuation cache. The recursive Deygout diffraction kernel is now compiled
with Numba while releasing the GIL; a representative benchmark measured 32x single-worker
and 57x 15-worker throughput for that kernel.

**Zone reachability reports an actionable performance profile.** Progress and completion
messages now separate accumulated worker time into terrain/DEM access, Deygout diffraction,
geometry, link setup, cache lookup, and scheduling/filtering overhead. They also report
effective parallelism and worker utilization; final output separately times H3 grid
construction, zone-elevation loading, and candidate discovery.

**Zone reachability now evaluates terrain adaptively.** External repeater coverage starts
with H3 resolution 7 representatives. Resolution 8 children are evaluated only for coarse
cells within 10 percentage points of the configured minimum link quality. Stable strong or
weak coarse cells represent their children by area, substantially reducing terrain paths;
a synthetic flat-terrain test needed 29 calculations for 145 fine support cells.

**Repository work now has mandatory reuse and clean-analysis rules.** `AGENTS.md` requires
one shared implementation for identical or similar behavior and requires the complete
source tree to pass compile and VS Code-compatible Pyright/Pylance checks before a change is
committed. Real defects may not be hidden by broad diagnostic suppression.

**Radio antenna-height presets now live in the configuration.** The shared
`radiohorizon.radio_antenna_height_presets_m` mapping drives the GUI, normal coverage
generation, and bulk cache precomputation. Existing files without it retain the standard
list; the example warns that changing heights invalidates reuse of prepared attenuation.

**Radio Horizon attenuation can now be precomputed from a separate CLI.**
`radiohorizon_precompute.py` accepts a mutually exclusive DOK, repeater, or country target,
fills the production H3 path-loss cache for every radio-height preset, sizes parallelism
from available CPU and memory, and continuously reports rate, percentage, cache hits, and
ETA. Concurrent writers to a shared physical repeater cache now merge safely.

**Radio antenna height is now preset-only.** Free numeric entry and the fixed-station
height choice were removed. Available choices are handheld 2 m, mobile 2 m, balcony 4 m, roof 8 m,
and mast 10/15/20/30/40 m. Existing fixed/custom configurations load as roof or the nearest
available height, while the saved numeric metre value remains explicit.

**Zone support points now use the global H3 grid.** Resolution-8 cell IDs replace
zone-origin-dependent rounded latitude/longitude cache keys, making path-loss reuse stable
across overlapping zones, computers, and architectures. Boundary cells are included and
weighted by their actual overlap with the zone, so the configured minimum remains a true
covered-area percentage. Repeater paths likewise start at the repeater's H3-cell center,
while endpoint ground elevation is sampled at its exact reported coordinates. Antenna and
endpoint terrain heights are normalized to integer millimetres internally and in cache
identity, with metre values retained in the UI. Cache algorithm/result versions were
advanced deliberately.

**Radio Horizon caches can be invalidated independently in Cache Management.** The dialog
shows file count and size for terrain attenuation and whole-zone membership, with a separate
button for each cache so DEM tiles and live repeater-source caches remain untouched.

**Codeplug zone coverage skips repeaters outside the target radio's RF capabilities.** The
same central model-band and explicit frequency-range predicate now gates both channel
creation and Radio Horizon candidates, preventing terrain attenuation work that cannot
produce a usable channel. Generation logs how many repeaters were excluded.

**Zone coverage no longer scans the path-loss cache for obsolete per-point files.** The
startup check could inspect thousands of unrelated files before doing useful work. Current
per-repeater cache files continue to load normally; obsolete files are simply ignored and
remain until the cache is manually cleared.

**External-repeater coverage checks now run concurrently.** Zone coverage uses a bounded
thread pool sized from the machine's logical CPU count while leaving one CPU available and
limiting simultaneous terrain profiles to eight. Mutable DEM-cache access remains
synchronized, result/log order remains nearest-first, and the log reports the selected
worker count.

**Zone coverage logs separate cache hit rates for reachability results and attenuation
values.** CLI generation reports cumulative hit/count ratios after every zone; live
candidate decisions include the running path-loss ratio. A complete zone-cache hit is no
longer conflated with a fresh decision built entirely from cached path losses. Candidate
logs include frequency so same-callsign records remain distinguishable. Per-codeplug
repeater-side Radio Horizon overrides now also feed automatic zone coverage.

**Radio Horizon information is consolidated into the terrain profile.** Repeater,
frequency, endpoint heights, and codeplug are already visible in the selectors, endpoint
buttons, and profile, so the redundant selected-link line remains removed. The FM quality
scale and live endpoint-specific digital threshold now form a two-line legend inside the
profile instead of consuming a separate information block above the controls.

**Radio Horizon exposes both endpoint parameters beside the terrain profile.** The left
button edits radio height/link-budget values and the right button edits repeater values.
Repeater assumptions can now be overridden per codeplug just like radio assumptions, and
both sides reload from the selected codeplug at startup and on every selector change.

**Roaming eligibility is now centralized and BrandMeister-only for every device.** The
generic codeplug layer accepts only a concrete DMR channel whose network is BrandMeister.
AnyTone and Hytera share that predicate, so DMR+, other digital networks, and FM cannot
enter roaming output through different manufacturer-specific interpretations.

**Radio Horizon terrain profiles now represent the physical cross-section directly.** The
radio is on the left and repeater on the right; one continuous brown terrain body rises
from N.N., both configured antenna heights are drawn above their endpoint ground, and the
blue Fresnel area remains transparent over the terrain.

**Zone coverage now uses a fixed 350 km candidate radius.** The former global/per-codeplug
maximum-distance control, YAML field, and calculation parameter are removed. Existing
saved `coverage_max_distance_km` keys are ignored during config loading; quality and
covered-area thresholds remain configurable.

**The zone horizon gate now handles repeaters below the entire zone.** It normally combines
nearest-grid distance with the zone's lowest support elevation. When repeater terrain is
lower than even that minimum, it uses the zone's highest support elevation instead, as
requested; progress now reports the complete grid elevation range.

**Geometric-horizon decisions now include DEM endpoint elevations.** For a zone repeater,
the test still uses the nearest grid point's distance but deliberately pairs it with the
lowest grid elevation in the whole zone; repeater terrain elevation and both antenna
heights complete the absolute-height horizon calculation. Point-to-point checks likewise
use both actual endpoint elevations before deciding whether a full profile is necessary.

**Radio Horizon batches consecutive geometric-horizon rejections in the log.** Repeaters that
fail immediately at their nearest support point are collected into one callsign line until
the next relay needs detailed terrain work (or the list ends), avoiding two repetitive log
lines per impossible candidate while retaining the skipped-point total.

**Every Radio Horizon content area is vertically resizable.** One six-pane splitter now
covers the information/scale text, map, selections/coordinates, terrain profile,
calculation log, and zone results. Text/control panes scroll internally at small sizes;
map, profile, log, and result list retain small nonzero minima, and Close remains fixed.

**Radio Horizon maps theoretical unobstructed height-difference ranges.** Four fixed-color
rings around the selected repeater show the 4/3-Earth geometric horizon for 500, 1000,
1500, and 2000 m elevation differences. The legend includes each difference and calculated
radius and explicitly identifies the rings as obstacle-free estimates.

**Radio Horizon's map height is now user-adjustable.** A vertical splitter separates the
map from the controls, terrain profile, logs, and zone result list. The lower pane scrolls
when it needs more room, while the close button remains permanently accessible outside it.

**Radio Horizon map symbols now keep a constant screen size.** Repeater dots and the legend
use explicit pixel dimensions, while Leaflet's marker-scaling zoom animation is disabled;
zooming changes geography and zone outlines without enlarging or shrinking those symbols.

**Zone coverage rejects impossible repeaters after one nearest-point horizon check.** If
the closest H3 support-cell center is already beyond the geometric radio horizon,
all farther points are treated as 0%/200 dB and the repeater is rejected immediately. The
progress/result text reports how many terrain calculations were avoided.

**The Radio Horizon map can no longer collapse to zero height.** Its growing set of link,
terrain, and zone-result controls exhausted the dialog's vertical layout at the former
initial size, leaving a valid QWebEngineView at 0 px. The map now has a guaranteed minimum
height and the dialog opens taller while remaining freely resizable/maximizable.

**Calculated zone repeaters now populate the Radio Horizon repeater selector.** After
“Relais der Zone ermitteln” completes, “Bekanntes Relais” contains exactly that zone's
geometric and reachable-external results. The current repeater is retained when present;
otherwise the first result is selected automatically.

**Radio Horizon now uses a two-stage reachability calculation.** It first checks whether
distance fits the unobstructed geometric horizon derived from both antenna heights and the
4/3-effective Earth radius. A path beyond that limit returns 0% and 200 dB after reading
only its endpoint elevations; only plausible paths run the detailed terrain calculation.

**Radio Horizon visualizes zone candidate processing on its map.** Selecting a GEO, OV,
or Distrikt zone draws its exact boundary, the fixed 350 km search outline,
and every repeater in that search area as initially unprocessed. After calculation, markers
distinguish geometric members, reachable external repeaters, and rejected external
repeaters; an always-visible legend explains all colors and outlines.

**Zone-wide coverage thresholds are configurable for GEO, OV, and Distrikt zones.** The
Zones tab exposes minimum reciprocal quality and minimum H3-covered zone area,
with global defaults and optional per-codeplug overrides; candidate distance is fixed at
350 km.
The expensive cache stores terrain path loss per repeater/H3-cell-center pair instead of a
whole membership result, so threshold and link-budget changes are applied immediately.

**Terrain-reachable external repeaters now enter generated GEO and OV zones.** The common
`build_codeplug_channels()` path runs the cached global-H3-grid coverage calculation
before `generate_zones()` and passes accepted repeaters as explicit per-zone additions.
CLI generation, GUI generation, and live previews therefore produce the same membership;
the Radio Horizon list is no longer an isolated display-only result.

**radioid.net HTTP 429 responses now start a two-hour request cooldown.** All RadioID
clients in the running process stop initiating new requests during that period. Existing
positive cache entries remain usable; an uncached callsign or ID is treated as temporarily
unresolvable without writing a negative cache entry, so it is queried again automatically
after the cooldown expires.

**Radio Horizon can now calculate the repeaters usable across a GEO or OV zone.** Every
repeater inside the exact zone polygon is included directly. External codeplug candidates
are checked nearest-boundary-first up to 350 km against a global H3 grid and are added only
when both directions reach at least 50% quality across at least 10% of zone area. The dialog
streams candidate/grid progress, lists the result alphabetically, and reuses an atomic,
input-addressed cache on subsequent identical calculations.

**OV zones now use their strict Voronoi membership exclusively.** The configurable
distance outside OV boundaries, its GUI control, saved YAML key, and additive zone-widening
calculation have been removed. Older configurations containing `ov_zone_buffer_km` remain
loadable, but the obsolete key is ignored.

**Radio Horizon radio assumptions are now device defaults with per-codeplug overrides.**
Power, cable loss, antenna gain, receiver sensitivity, antenna height, and presets moved
from General to Device Defaults. Each codeplug can enable its own override, and the
calculation dialog now selects the codeplug whose merged radio profile should be used;
legacy General-tab values migrate automatically.

**Radio Horizon now restores the last selected repeater.** It persists a stable composite
identity from callsign, output frequency, and coordinates and selects the matching entry
after the asynchronously loaded repeater lists become available.

**The multiple-edge Radio Horizon calculation no longer fails while building its terrain
height input.** It now reads the actual `TerrainSample.effective_terrain_m` field; a full
public `calculate()` regression test covers the path that the GUI invokes.

**Radio Horizon now remembers the last radio location across dialog and application
restarts.** A map click or completed manual coordinate edit updates local GUI state; the
next opening restores both coordinate fields and the blue map marker.

**The Radio Horizon FM legend now maps every percentage band to link margin in dB.** It
shows the linear five-percentage-points-per-dB relationship from 0% at 0 dB reserve through
25/50/75% at 5/10/15 dB to 100% at 20 dB or more.

**Radio Horizon now accounts for multiple obstructing terrain ridges.** Recursive Deygout
multiple-knife-edge diffraction replaces the optimistic dominant-single-edge calculation;
the result display identifies the new combined loss as `Mehrkantenbeugung`.

**The Radio Horizon window can now be maximized and uses its control-row space more
effectively.** The repeater selector expands and is wide enough to read its full repeater
details, while coordinate inputs and the calculation button stay at their natural widths.

**Component-based Radio Horizon power settings now show their effective ERP and EIRP.**
The readout updates immediately when transmitter power, cable loss, or antenna gain changes
and stays hidden for direct ERP/EIRP entry modes.

**The Radio Horizon repeater default is now 15 W ERP instead of EIRP.** The General-tab
preset button, fresh-config defaults, example configuration, and link-budget conversion
all consistently use ERP.

**Radio Horizon antenna-height assumptions are configurable and presettable.** Repeater
height is a freely editable 20 m default. Radio height uses the closed preset list described
above and has no independent numeric editor.

**Radio Horizon now selects a known repeater and visualizes its terrain path.** The repeater
picker uses cpgen's normal merged lists and shows callsign, location, output frequency,
band, and modes. Coordinates, calculation frequency, and band come from that selection;
only the radio position is clicked or entered manually. A profile graph renders effective
terrain including Earth curvature, line of sight, and first-Fresnel boundaries.

**A new Radio Horizon tool estimates mutual repeater coverage between two map points.**
The radiohorizon module builds a Copernicus DEM terrain profile and combines free-space
loss, effective-Earth curvature, Fresnel clearance, multiple-knife-edge diffraction, and
reciprocal link budgets into a documented 0-100% estimate. General settings support ERP,
EIRP, or transmitter/cable/antenna components plus repeater, handheld, mobile, and fixed
presets. The map calculation runs in a background worker and reports both directions,
clearance, path loss, diffraction, received powers, and link margins.

**Radio Horizon now identifies its percentage as an FM voice-quality estimate.** A visible
legend and every result translate percentage bands into no connection, barely intelligible,
strongly noisy, usable, good, or modeled noise-free. The UI also states that this is neither
a measured SINAD result nor a digital-mode cliff model. DMR, C4FM, and D-Star instead get
an explicit per-direction usable/not-usable threshold at the configured receiver
sensitivity, including the concrete dBm limit and a warning about zero fade margin.

**Recent-contact collection now follows dynamically active talkgroups.** In addition to
static TGs and users heard directly on selected repeaters, cpgen discovers every TG used on
those repeaters during the retained 90-day history and queries that TG globally. Registered
users heard on the same dynamic TG through other repeaters are therefore included too.

**Cache Management labels Last Heard repeaters with callsign and DMR ID.** Callsigns are
resolved exclusively from existing BrandMeister/radioid.net caches, so opening the dialog
does not cause an unexpected live API request.

**Last Heard history now accumulates daily snapshots.** Each repeater/TG query runs live at
most once per local calendar day, each day's finite result is cached separately, snapshots
older than 90 days are removed, and generation uses their deduplicated 90-day union. Cache
Management can delete every snapshot from one day, every snapshot for one repeater, or the
complete Last Heard snapshot cache.

**Last Heard processing reports visible progress.** Logs now announce that the first run
can take several minutes, show completed/total repeater and static-TG history queries with
their row/user counts, and periodically report completed RadioID lookups and known contacts.

**New `python/i18n.py`: a generic DE/EN localization mechanism for config_gui.py's UI, plus
a "Sprache" menu (Tools) to switch between German, English and an OS-auto-detected
"Systemsprache".** A plain source-text-keyed catalog (no Qt Linguist `.ts`/`.qm` toolchain);
`tr(text)` returns an English translation when English is active, else the original German
unchanged - including for any not-yet-migrated string, so nothing breaks or renders blank.
Preference persists to the same `cpgen-settings.yaml` "recent_files" already uses. Given
the file's size, this first change deliberately only builds the mechanism and migrates one
proving slice (the menu bar and part of GeneralTab); the rest of config_gui.py's hardcoded
German strings are migrated incrementally in later, separate changes. New project rule:
UI text is always added in both languages going forward.

**Removed the configurable "Mindestfläche der Zone" from external-repeater reachability -
one H3 cell reaching the configured quality is now enough, no minimum covered-area
percentage.** Every candidate is checked at the coarse H3 resolution first; the moment any
coarse cell already reaches the threshold it's accepted immediately, otherwise its finer
cells are checked one by one until one succeeds or all have been ruled out - the same
coarse-then-fine ("grob"/"fein") shape the progress bars already showed, just deciding
existence instead of accumulating area. The "Mindestqualität" tooltip documents the new
rule; the now-removed spinbox is gone from the zone-coverage settings.

**Localization: `ZonesEditor`'s labels, group-box titles and tooltips now go through
`tr()`.** The first incremental migration slice past the menu bar/GeneralTab infrastructure

- every checkbox, form-row label and tooltip in the zones-configuration block is now
translated in English, including the dynamic license-free scan-list count labels. The
`split_zones_by` dropdown's own stored values ("mode"/"network") are deliberately left
untranslated since they're written directly into the saved config.

**Localization: Hotspot-zone dialog and table now go through `tr()`.** Window title, field
labels, table column headers, button labels and the explanatory hints all translate to
English now.

**Localization: geo-zone editing (dialog, list, map overview) now goes through `tr()`.**
Every field, checkbox, tooltip, button and table column across `GeoZoneDialog`,
`GeoZonesEditor` and `GeoZonesMapWindow` translates to English now, including the live
"X gefunden" repeater-count label. Stored config values (the zone's own `mode`, a cloned
zone's generated name) are left untranslated on purpose.

**Localization: DOK/Distrikt zone selection (bulk buttons, both map pickers) now goes
through `tr()`.** Includes text embedded in the map's own generated HTML/JS, not just
native Qt widgets - fixed a real bug along the way where the roaming legend's labels were
frozen into a module-level constant at import time and could never actually change
language; it's now built fresh each time a picker opens.

**Localization: the Roamingzonen section (DMR-/GPS-Roaming checklists, BrandMeister
cluster catalog, device-limits label) now goes through `tr()`.** This completes every
widget embedded in the "Zonen" configuration block.

**Localization: the shared list/table editors (StringListEditor, KeyValueEditor,
ContactsEditor, TalkgroupsEditor, AprsTalkgroupsEditor, and friends) now go through
`tr()`.** These are reused across most other tabs, so their Add/Edit/Remove buttons and
table headers are now correctly localized everywhere they appear. Fixed two more cases of
text frozen at import time (a default-argument value and two class-level constants) that
could never actually have changed language - a general pattern to watch for through the
rest of this migration.

**Localization: the manual-channel dialog and list now go through `tr()`.** Window title,
field labels/placeholders, checkbox and validation messages all translate to English now.

**Localization: the Device Defaults and Talkgroups tabs now go through `tr()`.**

**Localization: the "copy global settings" override control and the generic APRS backend
settings now go through `tr()`.**

**Localization: the codeplug channels map (channel/label filters, zone list, build button)
now goes through `tr()`.** Refactored the shared multi-select filter button to separate a
stable internal key from its displayed label, so translating the filter options ("Geo-Zone",
"Roaming Zone", "DOK", "Codeplug", "All") can never break the many internal comparisons
that already relied on those exact strings as keys.

**Localization: the codeplug viewer window and the "generating codeplugs" progress dialog
now go through `tr()`.**

**Localization: the Cache Management dialog now goes through `tr()`,** including the
shared duration/ETA/cache-status formatting helpers (also used by the channel-comparison
tab), with correct singular/plural in both languages.

**Localization: the channel source comparison tab (filters, table, progress status) now
goes through `tr()`.**

**Localization: the Hytera CPS automation panel and the codeplug viewer's own vertical
tabs (Actions/Karte/Log) now go through `tr()`.** Fixed a real bug along the way: the
remembered "last open vertical tab" default would have silently stopped restoring the map
tab under English if only the tab's own display text had been translated, not the stored
default it's compared against.

**Localization: the Radio Horizon device/repeater link-budget settings now go through
`tr()`.**

**Localization: the Radio Horizon terrain-profile chart and its map legend now go through
`tr()`.** Caught and fixed an f-string escaping bug introduced during this same change
(the map's own embedded JavaScript has many single braces an f-string would have
misparsed) before it was ever committed - fixed by using targeted string replacement
instead.

**Localization: the Radio Horizon dialog itself now goes through `tr()`,** closing out the
feature - window title, device/repeater/zone selectors, coordinate form labels, and every
status/progress/failure message in the results panel all translate to English now.

**Localization: the main "Allgemein" settings tab (expert mode, output/cache directories,
API tokens/keys, Radio Horizon repeater defaults, connectivity check) now goes through
`tr()`.** Service/brand names (repeaterbook.com, repeatermap.de, radioid.net, geoapi.world,
BrandMeister) stay as-is; only the German text around them translates.

**Localization: the full per-codeplug editing form, its Add/Remove/clone tab bar, and the
APRS symbol picker now go through `tr()`.** Covers the identity fields, every override
section's label, the DMR-ID lookup's loading/failure/empty-result messages, the sub-tab
labels (including the "(global settings inherited)" suffix shown while a section is
unchecked), and the "+ New codeplug"/clone/delete context menu and confirmation dialog.

**The zone-build progress indicator's "reachability" bar now shows the path-loss cache hit
rate live, from the very first event onward** (or "n/a (0/0)" before the first lookup) -
the counters were already tracked for the log output, just not surfaced in the progress bar
itself.

**Renamed the "Codeplugs generieren" toolbar button/menu action to "Alle Codeplugs
generieren"**, to read unambiguously next to a codeplug tab's own "Nur diesen Codeplug
erzeugen" context-menu action.

**Fixed: an oversized DMR roaming zone with no "waypoints" route of its own (in practice,
almost always an OV/Distrikt DOK Voronoi zone) was never split to fit
`max_roaming_channels_per_zone`** - only a real, >=2-point route zone had a size-split at
all; every other shape was silently left oversized. Non-route zones now split along a
synthetic geographic axis instead of an actual route polyline.

**The zone-build progress indicator was reworked into a compact, column-aligned table**:
every one of its 5 phase rows (not just "reachability") now shows its own elapsed time, and
the "Zonen abgeschlossen" row shows a running cache-hit-rate aggregated across every zone
completed so far in the current build. The label/bar/count/percent/ETA/elapsed/cache-hit-
rate columns line up vertically across rows (a monospace font, one shared grid) instead of
each phase's numbers living in one long, ragged progress-bar caption - and the whole widget
takes noticeably less vertical space than before.

**The "Codeplugs werden erzeugt…" dialog now sizes itself to its actual content instead of
a fixed 1200x700, and maximizes once the generated codeplug(s) are shown.** The compact,
log-hidden case (the common one) now starts small with just a sensible minimum size, rather
than leaving a large blank area below the now-compact progress table; the log-visible case
is unchanged.

**The "Ausbreitungsrechnung grob"/"fein" progress rows now show a real, live cache-hit-rate
instead of a static "n/a".** Reported as implausible: those two rows (the phases that
actually do the slow computation) showed nothing, while "reachability" - downstream of
them, and structurally unable to ever show anything but ~100% - looked suspiciously
constant. The two Rust-driven phases now pre-check each cell against the existing
persistent cache before submitting work to Rust, so their own hit-rate genuinely varies
with how much of a zone's terrain data was already known.

**Localization: the capacity-metrics table atop the codeplug viewer now goes through
`tr()`.** Column headers, the "no saved statistics" placeholder, and the largest-zone/
largest-roaming-zone/largest-scan-list tooltips all translate now.

**Fixed: an oversized Hytera roaming zone was never automatically shrunk at all** ("PD755
UHF allows at most 32 channels per roaming zone, but zone ... has 71 BrandMeister DMR
members"), even though the exact same AnyTone-side check already worked - the shrink logic
was only ever looking for AnyTone's own attribute name, not Hytera's differently-named
equivalent.

**Likely fix (not yet live-verified) for the Hytera CPS "Read" automation getting stuck
after a real radio read** - CPS shows a separate "Read successfully!" confirmation the
automation never expected, leaving its own progress dialog open with a disabled OK until
timeout, then cpgen re-asked for a codeplug as if nothing had been read. Now dismisses that
confirmation the same way every other CPS operation in this automation already does.

**Localization: the main editor window itself now goes through `tr()`,** closing out
config_gui.py's own top-level surface - tab labels, the "Datei"/"Tools"/"Über" menus and
toolbar, every load/save/reload confirmation and error dialog, and the About box. Also
fixed a real bug this surfaced: the bold "Codeplugs"/italic "Kanäle (Quellenvergleich)" tab
styling matched tab text by exact string, which would have silently stopped working under
English once that tab's own label got translated - both now translate together.

## v0.0.17 (2026-08-31)

**Geo-zones can collect recent BrandMeister contacts.** The new optional
`collect_heard_contacts` setting reads the available Last Heard history both for the zone's
repeaters and for their static talkgroups, retains records from at most the last 90 days,
and adds radioid.net-known users as `CALLSIGN Firstname` contacts. A source installation
missing the new Socket.IO dependency reports one actionable warning rather than one warning
per repeater and static talkgroup. radioid.net lookups now run through a bounded eight-worker
pool, and the final generated personal-contact list is sorted alphabetically by display name.

**Pinned geo-zone talkgroups include recent activity.** In addition to current static
assignments, `read_static_talkgroups` now pins every DestinationID heard through the selected
BrandMeister repeaters during the last 90 days of their available Last Heard history.

**BrandMeister static talkgroups are no longer discarded when the separate global catalog
has no name for them.** Their numeric ID becomes the fallback name, and one warning names
every affected repeater for each unresolved static ID. Talkgroup names are resolved once and
reused for receive-group/default-talkgroup bookkeeping, eliminating the former triplicated
warnings. Before using the numeric fallback, cpgen now checks whether that TG number is a
registered radioid.net DMR user ID and uses its callsign as the TG name.

## v0.0.16 (2026-08-31)

**Opening and immediately closing the configuration editor stays clean after DMR-ID
lookups finish.** A radioid.net result may still select the smallest registered ID for the
display and generation default, but it is serialized only when the config already contained
an explicit per-codeplug `dmr_id` or the user selects one. An explicitly stored ID also
remains stable in snapshots while its asynchronous lookup is pending.

**The unsaved-changes close prompt now includes a configuration diff.** Its expandable
details compare the exact saved and current snapshots used by dirty tracking, while API
tokens and keys are redacted.

**Hytera CPS automation now writes the codeplug identity settings.** The selected DMR ID is
entered under `Conventional > Digital Common > Basic > Radio ID [Digital]`, and the generated
`<callsign>-<device_id>` codeplug name becomes `Common > Setting > Radio Alias`; both values
are committed through page navigation and verified by reading them back.

**Roam List membership reconciliation no longer rewrites an already-correct Alias.** This
avoids CPS raising its delayed `The alias exist!` validation dialog during a subsequent
member removal; Add/Remove actions now also surface any CPS dialog text directly.

**Zone membership now tolerates CPS's asynchronous ListView row publication.** Available and
Members reads retry when CPS reports a new row count before the corresponding row is readable,
matching the protection already used by Roam Lists. A channel missing from Available is also
accepted after a fresh Members read confirms CPS has already moved it there.

**Retained Hytera zones no longer rewrite an already-correct Zone Alias.** Membership is
reconciled directly, avoiding CPS's false `The alias exist!` rejection of a self-assignment.
CPS can nevertheless show that duplicate warning after successfully performing a member
action. Zone and Roam synchronization now dismiss it and continue only when the requested
Add/Remove/Move is confirmed in the resulting Members list; a failed action remains fatal.
Add/Remove success is based on the target Alias being present/absent, not a row-count delta,
because CPS can complete the move between the automation's asynchronous snapshots. The
semantic Alias state is polled for up to three seconds because a readable Members list may
still expose its old roster immediately after the action during a full post-import run.
If a retained Zone still reports the proven false duplicate-Alias error, automation reopens
that same record once and verifies it again; CPS sometimes publishes the successful Add only
on this navigation/commit boundary.

## v0.0.15 (2026-08-31)

**BrandMeister cluster zones and Roam Lists now use `~BMCL <name>` aliases, with the catalog
word `Region` removed.** Hytera zone synchronization retains all existing zone records when
the complete target Alias set is already present, even if CPS orders it differently, and only
reconciles membership in place.

**Hytera roaming synchronization now completes and verifies every digital channel before
filling Roam List membership.** This ensures Roam List, Auto Start Roam, and IP Multi-site
Connect are committed first. Analog/FM channels are excluded from roaming, and the CPS-owned
`Selected` sentinel is preserved instead of being removed or treated as a verification error.
Contact reconciliation now logs each differing row and field that causes an XLS re-import.
Digital-channel retry failures likewise report the exact mismatching service fields with
current and target values. Roam List verification recognizes CPS's `Selected` sentinel after
trimming/case normalization and includes actual/target rosters in genuine mismatch errors.
The Roam List ComboBox is now verified from its selected item instead of an empty WM_GETTEXT
result, and CPS's display-only trailing `+` member marker is ignored. Contact reconciliation
compares Alias/Call Type/Call ID independently of the device's own display sorting and `No.`
renumbering—the alias prefixes determine that display order—while still counting duplicates,
so unchanged contacts no longer re-import.
Existing Roam List records are now retained when their ordered Alias roster already matches
the generated target; only membership is reconciled in place. A full delete/rebuild occurs
only when the list names or their order actually differ.
Hytera listen-only channels are enabled exclusively through the native XLS `Rx Only` column.
Digital and Analog UI correction no longer reads or clicks that checkbox; Digital still treats
an XLS/read-back mismatch as an import failure alongside the other XLS-owned fields.
Hytera Roam Lists now contain only regular BrandMeister DMR channels from each roaming-flagged
zone. DMR+, other digital networks, and FM members remain in the normal Zone but are excluded
from `RoamList.csv`; capacity checks use the same filtered membership.
Roam List member order is no longer rewritten or verified. Automation now checks unordered
membership only, adding missing channels and removing stale ones while leaving CPS's existing
order, `Selected` sentinel, and display-only `+` markers alone.
Non-BrandMeister channels now have stale Roam List assignments and Auto Start Roam explicitly
cleared instead of merely failing verification. Roam membership editing also retries transient
ListView reads when CPS reports a new row count before that row can actually be retrieved.
Zone navigation now associates a record editor with the nearest navigation bar under their
shared active-page ancestor when CPS places them in separate immediate containers. Navigation
verification uses that category-specific match, so a stale visible sibling bar cannot count.
Digital Channel verification now reads Color Code, Power Level, Slot Operation, and Pseudo
Trunk Designated TX from each ComboBox's selected item instead of unreliable `WM_GETTEXT`.
Any remaining positional XLS safety failure reports exact current and target values per field.
When the Digital Channel Alias at a position matches, UI correction now repairs Color Code,
receive/transmit frequencies, and Power Level individually alongside service fields. Only an
Alias mismatch still requires a full XLS re-import; Rx Only remains exclusively XLS-owned.
Editable Digital ComboBoxes now fall back to their visible control text when CPS exposes no
selected-list index, preventing false empty Color Code/Power read-backs. Roam membership lookup
is case-insensitive and rechecks Members before rejecting an entry absent from Available.
Digital `Rx Only` is again read, repaired, and verified during the service pass that already
visits every Digital Channel. Analog `Rx Only` remains XLS-only, avoiding an otherwise
unnecessary full Analog UI traversal.

**Hytera CPS automation now programs Zones after its channel import.** It fully replaces the
existing Zone roster from `ZoneList.csv`, resolves CPSProgrammer's digital-channel display
suffixes back to real Hytera Channel Aliases, writes ordered mixed Digital/Analog membership,
and verifies every finished member list. The same work closes the remaining PD755 UHF import
failure: models with the verified 400--470 MHz range now reject out-of-range numeric channel
frequencies even when source metadata labels them as 70cm, and automation applies that guard
again to older generated directories. A live run successfully imported 56 digital and 103
analog UHF channels and programmed all eight generated zones.

**Hytera CPS automation now waits substantially longer for a record editor to become ready
after a native XLS import rebuilds the navigation tree.** It verifies that the requested
editor and its record-navigation bar are both present, retrying for about 15 seconds instead
of failing after three short attempts with “Record navigation bar not found”. Rx Group List
cleanup also no longer asks the nonexistent record-navigation bar for a count before opening
the first editor; it uses the already-read navigation-tree entries instead. The same retry
also covers a requested channel position not having appeared in the tree yet. Before the XLS
field correction begins, the automation now reads the Channel import's final CPS message and
raises its real error instead of treating every `CPS`-titled dialog as success (for example,
out-of-range VHF frequencies rejected by a 400–470 MHz PD755 UHF). Tail deletion uses the
same verified editor navigation, avoiding the equivalent silent double-click failure while
trimming excess records.

**OV zone and round-table channel names now use the original, written-out Ortsverband name
instead of a vehicle-registration code or another compact city abbreviation.** The name is
transliterated and only shortened as required by the selected radio's actual name-length
limit. Both use the unique `-` OV marker instead of the longer `OV-` prefix, with no space
between the DOK and Ortsverband name (for example `-B13SCHWABACH-ROTH`).

**A Hytera codeplug's "Actions" tab can now drive a real, separately-running Hytera CPS
window directly** (`hytera_automation.py`, via Win32 GUI automation - reverse-engineered live
against v2.06.01.001.EM5/PD755, no public automation surface exists for this app) - one button
syncs Contact, Rx Group List, Digital Channel, and Analog Channel to the codeplug's own
already-generated CSVs, in that dependency order (a Digital Channel's own Rx Group List/Tx
Contact Name fields can only reference a Rx Group List/Contact that already exists, and a Rx
Group List's own members likewise need their Contacts to exist first; Digital Channel sync
also sets 3 fixed BrandMeister multi-site fields - Slot Operation, Pseudo Trunk Designated TX,
IP Multi-site Connect). Rx Group List/Digital Channel/Analog Channel each get an
overwrite-existing/add-extra/delete-extra pass, skipping any record that's already correct.

Contact sync is a genuine full reconcile, driven by CPS's own native Tools > "Export/Import
Conventional Contact" menu commands rather than live grid clicking - the Contact grid turned
out to be a custom-drawn MFCGridCtrl with zero readable/writable child controls, making a
targeted "find and delete this one stale row" operation fundamentally unsafe to build by
clicking alone. Export/Import round-trips a real XLSX file (despite its own misleading ".xls"
extension) that this module edits directly with openpyxl: every pinned talkgroup gets rebuilt
fresh as a `!`-prefixed Group Call every run, every manually-configured `contacts:` entry gets
matched to an existing Contact by its real Call ID and renamed to a `%`-prefixed lowercase
callsign, and every other real Contact (private calls the radio itself auto-created from
receiving a call, "Alert Call" entries, ...) is left completely untouched. Confirmed live,
repeatedly: an unmodified export/import round trip is byte-for-byte identical, a single added/
removed row in the file changes exactly that one Contact, and a second sync run doesn't
duplicate anything. Driving the Export/Import dialogs also uncovered a real Windows COM
deadlock (`RPC_E_CANTCALLOUT_ININPUTSYNCCALL`) that happens if a button triggering a native
Save/Open dialog is clicked via `SendMessage` instead of genuine simulated input - worth
knowing for any future dialog automation in this app.

**Every generated codeplug now also gets a "cpsprogrammer/" subdirectory** alongside its
native AnyTone/OpenGD77 files, holding the exact same channels/zones/contacts/roaming
rendered into CPSProgrammer's (DL5MCC, <https://dl5mcc.de/cpsprogrammer>) own generic
Channels/ZoneList/ScanList/RXGroups[/RoamList].csv format - CPSProgrammer isn't a new
manufacturer here, it's a "programming robot" that drives an already-open vendor CPS window
from these same CSVs, so this is an alternate rendering of the same already-built codeplug,
not a second generation pass.

**Every manufacturer's receive-group/TG-list output was reworked from a single "every pinned
talkgroup" list into five fixed named lists**: "Brandmeister Regional" (TG8), "DMR+" (TG8+9),
"Brandmeister Pinned" (every pinned talkgroup), "Brandmeister Pinned TS2" (pinned talkgroups
that normally run on TS2, plus every manually-pinned one regardless of its own TS), and
"Brandmeister manual" (only this codeplug's own "talkgroups:" config entries). AnyTone gains
a ReceiveGroupCallList.CSV it never built before (every digital channel's own "Receive Group
List" now references "Brandmeister Pinned TS2"); OpenGD77's TG_Lists.csv gets the same five
lists in place of its former single "Angepinnt" entry.

**Added a new manufacturer, "Hytera" (model "PD755")** - unlike AnyTone/OpenGD77, this
manufacturer has no native cpgen-built CSV format at all: its output is exclusively
CPSProgrammer's own generic CSVs, written at the top level of the codeplug's own output
rather than a bonus "cpsprogrammer/" subdirectory. Roaming works differently for it than
AnyTone's own RoamingChannel.CSV/RoamingZone.CSV: a roaming-flagged zone's RoamList.csv entry
references that same zone's own regular member channels directly, not a deduplicated-by-
frequency roaming-channel list. A `listen_only` (license-free/SWL) channel is now omitted
entirely from every CPSProgrammer-rendered file (Channels/ZoneList/ScanList/RXGroups/
RoamList.csv), not merely left transmit-configured - this format has no TX-inhibit column at
all, unlike AnyTone's "PTT Prohibit"/OpenGD77's "Rx Only".

**Fixed a real CPSProgrammer import failure** ("Key or column [tg33] is missing", "Scanlists
written: 0") - ZoneList.csv/ScanList.csv/RoamList.csv/RXGroups.csv column counts are now
fixed to the real target device's own declared capacity (e.g. always "Ch1".."Ch256" for
Hytera's own zones), not dynamically sized to whichever list in that particular codeplug
happened to have the most members - CPSProgrammer's own parser expects every row's column
count to already match its current target device, not "as wide as this file's own content
needs." This also fixed a related capacity-check bug: the scan-list-membership fallback used
for OpenGD77/Hytera wasn't excluding `listen_only` channels from its own count, which could
make `cpgen._check_device_limits()` compare against a number more than what actually ends up
rendered.

**Hytera is now selectable in the GUI** (`config_gui.py`'s "Hersteller" dropdown) - the model
list, scan-list capacity display, and the license-free "Scan-Liste" checkboxes all now handle
it the same way they already did for AnyTone/OpenGD77; the APRS-talkgroups override panel is
hidden for it too, same as OpenGD77 (Hytera has no APRS output at all). The geo-zone editor's
own "Roaming-Zone erzeugen" checkbox label now mentions Hytera's RoamList.csv alongside
AnyTone's RoamingZone.CSV, since the underlying flag now feeds both.

**Hytera never generates the automatic alphabetical country/prefix zones now** - enforced in
`cpgen.build_codeplug_channels()` itself (so a hand-edited config or the GUI's own live
preview can't override it either), and the corresponding "Alphabetische Länder-/Präfix-Zonen
generieren" checkbox is hidden and force-unchecked in a Hytera codeplug's own local zones
override.

**Hytera's own model list is now split into a VHF and a UHF variant per model line**
(`hytera.HYTERA_MODELS`: "PD755 VHF"/"PD755 UHF", plus new "PD785 VHF"/"PD785 UHF" and "PD985
VHF"/"PD985 UHF" model lines) - a real PD-series radio is single-band hardware, so there's no
combined SKU to model as one entry; each variant's own `bands` field (already how
AnyTone/OpenGD77 declare supported bands) restricts channel generation to just that one band.
PD785/PD985's own capacity numbers reuse PD755's, since none specific to them were given.

**A codeplug tab's own context menu now has "Nur diesen Codeplug erzeugen"** - generates just
that one codeplug (`cpgen.main()`'s new `only` parameter) instead of every configured one,
then jumps straight to the embedded viewer showing only that codeplug's own output, same as
a normal full "Codeplugs generieren" run does for everything.

### Fixed "Unknown Hytera model 'PD755'" for any config saved before the VHF/UHF model split

- a bare "PD755" now transparently resolves to "PD755 UHF" (what it always meant when it was
the only variant), both at generation time and in the GUI's own model combo, which no longer
silently shows a misleading default when an old model name doesn't match anything.

**Every receive-group/TG-list name is now capped at 16 characters, uniform across every
manufacturer** - "Brandmeister Regional"/"Pinned"/"Pinned TS2"/"manual" are truncated to
"Brandmeister Reg"/"Pin"/"Pi2"/"man" (a numeric suffix disambiguates "Pinned" from "Pinned
TS2", which would otherwise both cut down to the identical "Brandmeister Pin").

## v0.0.14 (2026-08-28)

**Every AnyTone channel with TX disabled ("PTT Prohibit" = "On") now also gets "APRS Report
Type" set to "Off"**, instead of leaving whatever the network/talkgroup-based default (or
the DMR/analog template's own unconditional default) had picked - a channel that can't
transmit at all can't send an APRS beacon over it either.

**Every AnyTone channel with TX disabled also gets "Exclude channel from roaming" set,
and an SWL codeplug's own RoamingChannel.CSV/RoamingZone.CSV now always come out empty**
(previously still populated from every roaming-flagged geo-zone's repeaters regardless of
the operator having no transmitter at all).

## v0.0.13 (2026-08-28)

**Scrolling the mouse wheel over any tab bar in the GUI no longer switches the selected
tab.** Windows' "windows11" widget style turns on wheel-to-switch-tab by default
(`QStyle.SH_TabBar_AllowWheelScrolling`), which made it too easy to change tabs by accident
while scrolling nearby content close to a tab strip.

## v0.0.10 (2026-08-28)

**The map's channel-filter now defaults to also showing OV channels when this codeplug has
any OV/Distrikt zone**, not just Geo-Zone channels as before.

**Every repeater marker on the map now shows a hover tooltip with its callsign, frequency,
mode and network.**

**A codeplug's map panel now starts genuinely empty - no zones listed, nothing drawn - until
"Kanäle berechnen" has actually run at least once, with its button shown bold in the
meantime**, instead of silently pre-populating from a faster, partial geo-zone-only preview
that could look like a complete result.

**A background channel-computation failure (the map's own "Kanäle berechnen", or the live
preview generally) now shows its full log/traceback in a scrollable, copyable dialog**,
instead of a plain, often near-content-free message box.

**A failed codeplug generation run now also captures and shows statistics when there's
enough data to compute them** (a device-capacity refusal, not an earlier zone-generation
error) - previously every failed run showed no statistics at all, regardless of how far it
got.

**A Distrikt zone too large for a device now tries splitting by mode, then by mode and
network, before giving up** - previously it always refused outright the moment one exceeded
the device's own per-zone capacity, which happened almost immediately on OpenGD77's smaller
device family.

**OpenGD77's Channels.csv always includes the "APRS"/"Latitude"/"Longitude" columns now -
no config option controls this any more - and every channel defaults its own "APRS" column
to the 144.800 MHz APRS channel instead of "None".**

**Added an "ℹ️ Über cpgen Radio" entry to the "Über" menu** - name, a clickable link to the
GitHub repository, a license hint, an invitation to open GitHub issues for bugs/feature
requests, and a copyright note.

**Unchecking a Distrikt's own roaming zone on the map no longer also hides the Distrikt's
own outline (and vice versa)** - the two used to share one checkbox's worth of visibility by
name alone whenever they happened to have the exact same name, which was nearly always.

**Distrikt zones are never split into several sub-zones any more.** If a Distrikt's own real
channel count exceeds the device's per-zone capacity, generation now stops with a clear
error instead of silently fragmenting that Distrikt into multiple oddly-named zones.

**OV-Zonen gained a new "Entfernung von OV-Grenzen (km)" setting (default 50).** A channel
just outside an Ortsverband's own strict territory is now also included in that
Ortsverband's own zone if it's within this many kilometers of its border - in addition to,
never instead of, its already-existing members.

**Fixed two causes of a Distrikt zone showing the wrong member channels on the map**: two
Distrikte truncating to the exact same device-length zone name (e.g. "Sachsen"/
"Sachsen-Anhalt") could make one of them vanish from the map entirely, even though the
actual generated codeplug was already correct; and a repeater a data source itself
misattributes to "Germany" despite its real location being across the border (observed:
Austrian repeaters near the Bavarian border) could still be counted as a member of a German
Distrikt - both fixed, cutting a real-data mismatch rate of ~18% of member repeaters down to
~0.8% (the remainder being small, already-known coastal/island clipping precision, not a
new bug).

**A per-codeplug local "zones:" override that intentionally empties its geo-zones (or
hotspot-zones/OV-zones/Distrikt-zones) list now actually overrides the global list to
nothing**, instead of silently falling back to the global list the next time the config is
loaded.

**Every selected Distrikt zone now also becomes an AnyTone roaming zone (RoamingZone.CSV)
automatically** - previously only geo-zones flagged for it did. Per-OV zones are unaffected.

**Repeaters from a country other than Germany can no longer be claimed by a German
Ortsverband's or Distrikt's own zone**, even when one happens to be geographically closer
to it than any German repeater (e.g. Italian repeaters showing up under "Baden", Luxembourg
ones under "Rheinland-Pfalz") - DARC Ortsverbände/Distrikte are a Germany-only concept, so
only German repeaters are ever considered for that nearest-Ortsverband assignment now.

**A selected OV-Zone with no real member channels (no nearby repeater, no round-table
frequency of its own - e.g. "K38 Schifferstadt") now still shows up, empty, on the map**
with its own outline and label - previously it was completely invisible, including from the
"OV-Zonen" selection list itself, since there was nothing to build a real zone out of. Its
own generated codeplug is unaffected - an empty zone still isn't written to
Channel.CSV/DMRZone.CSV, only the map preview changed.

**A DMR channel's own "APRS Report Type" now falls back to "Analog" when there's nowhere
for it to digitally report to** (no network configured, or a network with no APRS
talkgroup defined for it) - previously always "Digital" regardless.

**The "Codeplugs" tab now reopens on whichever specific codeplug you had selected last
time**, instead of always the first (or last-added) one, the moment you switch into that
tab.

**Fixed an OV/Distrikt zone's map label sometimes appearing far outside Germany** (e.g. in
another country entirely) when its own shape wasn't drawn and one of its real member
repeaters happened to be geographically distant (a repeater always belongs to its
*nearest* Ortsverband/Distrikt, with no distance limit) - the label now always anchors to
that Ortsverband's/Distrikt's own real German location instead.

**The "Codeplugs anzeigen" viewer's own map now shows OV-Voronoi/Distrikt zone outlines
too**, matching what the live map preview already showed while editing - its saved snapshot
simply never included them before.

**OV/Ortsverband coordinates now come directly from `DARC-DOK.yaml`'s own Maidenhead
locator field, not from geocoding each Ortsverband's city.** Faster (no live lookups),
works fully offline, and an Ortsverband with no locator (or a malformed one) simply gets no
zone rather than a guessed location.

**OV zone generation is now per-Distrikt, not all-or-nothing, and gained a new Distrikt
zone level.** The "Zone mit allen OV-Frequenzen erzeugen"/"Zone für jeden OV erzeugen"
checkboxes are gone, replaced by exactly two checkboxes per DARC-Distrikt (24 of them):
"Zone erzeugen" (that Distrikt's own zone) and "+ auch alle OVs im Distrikt" (additionally
generates a zone for every Ortsverband in it). A Distrikt zone's own real repeaters are the
union of its member Ortsverbände's own Voronoi territories (not a separate, coarser
tessellation of its own), and it draws that union as a single, real, merged outline on the
map - not a rough outline around whichever repeaters happened to fall into the zone, and no
longer a patchwork of small per-OV facets either. On the map, individual OV-zone outlines
are hidden by default so only the clean Distrikt outlines show at first - checking one (or
several, or all) of a Distrikt's own OVs shows them alongside its Distrikt outline just
fine. Both zone kinds can be combined freely with each
other and with Geo-Zonen. An OV round-table channel now only survives in the generated
codeplug if it's covered by a selected OV zone, a selected Distrikt zone, or a Geo-Zone.
"Alle Distrikte an/aus" and "Alle OVs aus" buttons bulk-toggle the checkboxes across all 24
Distrikte at once (no bulk "an" for the OV checkboxes - that would always mean generating
all 982 Ortsverbände). Every OV/Distrikt zone shape is now also clipped to Germany's actual
national border (mainland and islands), not just a rough bounding box, so a border-region
Ortsverband's own territory no longer visibly spills into a neighboring country or the sea.

**AnyTone scan lists now only ever contain FM channels.** A DMR repeater a scan-list zone
also happens to cover (for example in an OV zone) still counts toward its normal zone
membership, just not toward that zone's scan list.

**OV/Ortsverband data now comes from `DARC-DOK.yaml`**, covering all ~980 German DARC
Ortsverbände instead of the previous ~70, with richer per-frequency detail (band and usage
type). It replaces the old `ovfrequenzen.yaml` and is bundled the same way in the portable
build.

**The codeplug-generation window switches itself to the finished output automatically -
no more "Codeplugs anzeigen" button.** The live log view is replaced in place by the
Codeplug viewer the instant generation completes. That viewer window itself gained a
"📂 Codeplug-Ordner öffnen"/"Schließen" button row at the bottom, and the main window's
toolbar now has a "📂 Codeplug-Ordner öffnen" button next to "Codeplugs anzeigen" (already
in the Tools menu).

**Codeplug generation ("Codeplugs generieren") now reads from whichever config file is
actually open in the editor, not always `~/.config/cpgen/cpgen-config.yaml`** - the old
"generation always reads from X, not the file you just saved" warning dialog is gone,
since it can no longer happen. A geo-zone radius auto-shrink write-back now lands in that
same file too. The window title bar shows the full path of the open file (or "Neue
Konfiguration" for an unsaved one).

**A new "Über" menu lists each live data source's own main site** ("Datenquellen" ->
"Data courtesy of `<domain>`", not the API endpoint).

**Every live API request now sends `cpgen-radio/<version> (<Rufzeichen-oder-E-Mail>)`**
as its User-Agent (the version is this build's own GitHub release tag) - previously each
of the five data-source modules had its own hardcoded product name and a fixed "/1.0".
The optional User-Agent override is now one shared field (Expert-Modus only) that applies
to all five sources, not just repeaterbook.com.

**repeaterbook.com is now optional, matching repeatermap.de** - without a configured
App-Token, it's skipped entirely (no request, no cache written) instead of trying an
unauthenticated request; the other sources still fill in the gap. The "Allgemein" tab's
own cache-directory default is also now consistently OS-specific across all five data
sources (previously only the shared top-level default was).

**"Codeplug-Ausgabeverzeichnis" and "Cache-Verzeichnis" each have a "Reset auf Standard"
button** next to "Durchsuchen…", resetting to the same values a newly created
configuration starts with.

**The per-codeplug "APRS-Talkgroups" tab is more compact**, matching the other per-
codeplug tabs (Zonen/Kontakte/Talkgroups): the two explanatory paragraphs are now a
tooltip instead of always-visible text; the global "APRS-Talkgroups (global)" tab keeps
them as full paragraphs.

**The "Allgemein" tab now has a "Zugänge prüfen" panel** reporting live reachability for
all five data sources (repeaterbook.com, repeatermap.de, radioid.net, geoapi.world,
BrandMeister) - a small, targeted request per source, not a full data fetch. Runs
automatically when the tab is opened and after editing a token/User-Agent field (throttled
to at most once every 30s), and on demand via its own button. repeaterbook.com and
repeatermap.de remain optional as before - a missing token is reported as "übersprungen",
not an error.

**The window title bar now shows the actual file being edited** ("Neue Konfiguration"
for a not-yet-saved one), and a brand-new configuration's first Save now suggests
`cpgen-config-<callsign>.yaml` as its filename instead of the bare default.

**`build_portable.py` now actually bundles the real release version into a packaged
build**, so `config._detect_app_version()`'s frozen-build path (reading `_version.txt`
next to the executable) resolves to the real tag instead of always falling back to
"0.0.0-dev" - the piece of the User-Agent work above that was still missing its build-time
half. `.github/workflows/release.yml`'s three "Build portable distribution" steps now set
`CPGEN_VERSION` from the pushed tag, matching the installer/`.deb` build steps that already
did.

**Clicking a data source in the "Über" menu now opens that site in the default browser**
instead of doing nothing (the entries were previously disabled, display-only text).

**`seed_cache/` and everything that bundled/restored it are gone.** A packaged build now
starts with an empty cache like a source checkout always did, filled in from live API
calls as it's used - removes an ~9 MB pre-fetched, occasionally-stale snapshot from the
repo and from every release artifact.

**The four API tokens/keys on the "Allgemein" tab are now encrypted at rest** (AES-256-GCM,
a fixed key built into cpgen itself - not real secrecy against anyone with a copy of the
app, but it keeps a token out of plain sight in the config file, a backup, or a support
screenshot). A config file saved before this existed still loads fine and gets encrypted
the next time it's saved.

**Every live API request's default User-Agent no longer includes your callsign or
contact email** - it's now a fixed `cpgen-radio/<version>
(https://github.com/criede/cpgen-radio; db9cr@darc.de)` identifying the project itself,
the same for every installation. The "Kontakt-E-Mail (Fallback für User-Agent)" field is
gone; the optional User-Agent override still works exactly as before.

**An "✗ nicht erreichbar" row in the "Zugänge prüfen" panel now shows exactly what was
sent** - hover its tooltip to see the actual `User-Agent`/token headers (or, for
geoapi.world, the query parameters) that request used, for any API error, not just an
authentication failure. Makes a wrong or stale token immediately obvious instead of
needing to go dig through logs.

**The four API token/key fields on "Allgemein" no longer show a stored value in plain
text** - a "🔒 ... hinterlegt" hint takes its place and the field stays empty. Type a new
value to replace it; leave the field empty and save to keep the existing one unchanged.

**Fixed: the User-Agent override was silently deleted the next time the config loaded
after being saved.** It was missing from the editor's list of recognized top-level config
keys, so reopening the file treated it as unrecognized and stripped it.

**"Zugänge prüfen" no longer runs automatically on startup or while editing a token** -
only when you click its own button, which now sits above the results table instead of
below it.

**A brand-new configuration's default DMR contact ID is now 8** (matching its own default
talkgroup), not the manufacturer backends' previous hardcoded 7. Only affects a newly
created config - an existing one is unchanged.

**The default User-Agent is now one fixed string,
`cpgen-radio/1.0 (https://github.com/criede/cpgen-radio;db9cr@darc.de)`**, sent by every
live API request unless overridden - it no longer changes with cpgen's own release
version. The "Allgemein" tab's User-Agent-Override field still works exactly as before.

**A "Token anfordern" link next to the repeaterbook.com and repeatermap.de token fields
opens each source's own token-request page** (repeaterbook.com's API-app page, repeatermap.de's
imprint/contact page) directly in the default browser.

**Fixed: repeatermap.de's RX/TX frequencies were swapped.** repeatermap.de reports "rx"/
"tx" from the repeater's own perspective, not the radio's - previously read through
unswapped (based on an incorrect assumption baked into the code), so every repeatermap.de-
sourced channel had its uplink and downlink frequencies backwards.

**Fixed: the "verwaiste Codeplug-Ordner" (orphaned folder) check offered to delete a
codeplug that was just generated, while leaving an actually orphaned one from an older
config untouched.** It always checked against `~/.config/cpgen/cpgen-config.yaml`
specifically, never whichever config file was actually open - exactly backwards for
anyone using a differently-named config file.

**cpgen now reopens whichever config file you had open last time, on every startup** -
previously it always reopened `~/.config/cpgen/cpgen-config.yaml` specifically, even if
you'd since switched to working in a different, differently-named file.

**In "Kanäle (Quellenvergleich)", a genuine RX/TX-frequency or color-code disagreement
between sources is now downgraded from "critical" to "medium" whenever a clear 2-out-of-3
source majority exists** - the same majority check the RX/TX-reversal case already used,
now applied to plain frequency/color-code mismatches too, with the conflict text stating
which value won and by which sources. A tie (only 2 sources contributing, or all 3
disagreeing) stays "critical", unresolvable either way. Purely a change to this review
tab's own severity display - actual codeplug generation is unaffected.

**New module: ground elevation lookup via Copernicus DEM GLO-30** (`copernicus_dem.py`) -
given coordinates, fetches the covering tile from the public Copernicus DEM dataset on AWS,
caches it locally forever (terrain doesn't go stale), and returns the elevation there. Its
cache is now part of the "Cache-Management" dialog (its own section: tile count, total
size, one "Invalidieren" button). Not yet used by any other feature - built as
standalone groundwork.

**New zone option under "Zonen" > "OV-Frequenzen": "Zone für jeden OV erzeugen"** - creates
one zone per DARC Ortsverband (from `ovfrequenzen.yaml`), each holding every real repeater
whose geographically nearest Ortsverband is that one (a Voronoi-cell assignment, no
distance limit). Independent of the existing "Zone mit allen OV-Frequenzen erzeugen"
checkbox (that one groups the OV round-table channels themselves, not repeaters) and of
geo-zones - a repeater can belong to its country zone, a geo-zone, and its nearest OV's
zone all at once.

**OV Voronoi zones now show up on the codeplug map preview**, with their own deselectable
"OV-Zonen" section next to "GEO-Zonen"/"Roaming-Zonen" - each drawn as a hull around its
own member repeaters, in its own distinct color. The "Kanäle anzeigen"/"Kanalnamen
anzeigen" filters are now checkboxes instead of a single dropdown choice, so any
combination of Geo-Zone/Roaming-Zone/OV/Codeplug/Alle can be shown or labeled at once.

### Every geo-zone and OV zone now becomes an AnyTone scan list, and scan lists can overlap

- a channel is allowed to be a real member of more than one at once now (previously, an
elaborate rule tried to keep scan lists from overlapping at all, which meant some zones
never became a scan list even though they obviously should have). Since a channel's own
Channel.CSV row still only has room for one "Scan List" reference, it's now filled in
with whichever of its candidate scan lists has the fewest channels overall - previously
this field was never actually written at all.

**"Konfiguration neu einlesen" now warns before discarding unsaved changes** (a plain
"Neu einlesen"/"Abbrechen" choice - re-reading the same file is inherently about throwing
the in-memory edits away, so there's no separate "save first" option here, unlike opening
a different file). Silent, as before, when there's nothing unsaved to lose.

**A brand-new configuration (missing `cpgen-config.yaml` at startup, or "Neue
Konfiguration…") has no filename until the first "Speichern" - which now behaves like
"Speichern unter…" for it, suggesting `cpgen-config.yaml`'s own usual location by
default**, instead of silently deciding that location in advance.

**`cache_dir`'s own default is now OS-specific** (a real `%APPDATA%\cpgen\cache` on
Windows, `~/Library/Caches/cpgen` on macOS, unchanged `~/.cache/cpgen` elsewhere) rather
than one hardcoded path for every platform. Still saved together with the rest of the
"Allgemein" tab, inside whichever `cpgen-config.yaml` is open, as before.

**The "Datei" menu now has a "Zuletzt geöffnet" (recent files, up to 20) submenu**,
tracked in a separate small `cpgen-settings.yaml` file next to `cpgen-config.yaml`, and
opening a different config file, a recent file, or a fresh default configuration now asks
about unsaved changes first (Speichern/Verwerfen/Abbrechen) - previously only quitting or
generating a codeplug asked.

**Fixed: every geo-zones map (the "Zonen (global)" tab's map window, its inline preview,
and a single zone's own edit dialog) now actually shows matched repeaters again.** A
JavaScript error on page load (`None is not defined`, from a value that skipped `json.dumps`)
silently aborted the script before it ever reached the code that draws repeater markers -
the zone shapes still drew fine, so "many found" with nothing plotted on the map was the
exact, reproducible symptom. Only the codeplug-specific channel map was unaffected.

**Bands/Modes/Networks filters (the global/Codeplug zones filter and the new per-geo-zone
filter) no longer have Up/Down buttons and always stay sorted alphabetically** - matching
is set-membership, so their order never affected generation; manual reordering was a
pointless extra step. Lists where order is actually meaningful (a geo-zone's own route
points, a hotspot zone's callsigns) are unaffected.

**A missing configuration file now prompts for a callsign and builds a real starter
config** (one detected-country zone, a starter geo-zone around its capital, license-free
zones/scan lists on, alphabetical zones off, one AT-D890UV codeplug entry) instead of
pre-filling from `cpgen-config.yaml.example`. The same default is available any time via the
"Datei" menu's new "Neue Konfiguration…" action. The main window now also opens on the
"Codeplugs" tab once at least one country is configured, or "Zonen (global)" otherwise.

**Fixed: explicitly turning off "Alphabetische Länder-/Präfix-Zonen generieren" on the
global Zones tab no longer silently reverts to on after the next save/reload.** Its
absent-from-file default is `true` (unlike every other zones checkbox, which defaults to
`false`), so the compact global serialization needed to write it explicitly whenever
unchecked instead of omitting it like the others.

**The OpenGD77-specific backend settings tab is now folded into "Geräte-Standardwerte"**
for an OpenGD77 codeplug, instead of its own separate tab - mirroring the global Device
Defaults tab's own layout. Its inherited-values graying now matches its new sibling.

**Every codeplug-tab override checkbox now bolds its own main label**, with the
"(statt der globalen)"-style parenthetical explanation in normal weight right after it.

**Geo-zones can now carry their own Bands/Modes/Networks filter.** Each geo-zone's edit
dialog has the same three filter fields as the global/Codeplug zones filter; a zone-level
value narrows what already passed the global filter and can never widen it. The global
filter's own label now says explicitly that it applies to every generated zone, alphabetical
and geo.

**Codeplug subtabs now show "(globale Einstellungen übernommen)" in their label whenever
that section isn't locally overridden**, so it's visible on the tab bar itself which
sections use the global default without opening each one.

**Codeplug device defaults ("Geräte-Standardwerte") is now the first Codeplug subtab and
follows the same inherited-values pattern as Zones/Contacts/Talkgroups**: it shows the
effective global defaults in gray until its own override checkbox is enabled.

**The codeplug editor's channel map no longer changes height when switching subtabs.** It
now keeps a fixed height regardless of which Zones/Contacts/Talkgroups/... subtab is open.

**Talkgroup editing is now split into Talkgroups and APRS-Talkgroups tabs.** The global
settings use these two tabs, and the Codeplug override area mirrors them alongside Zones,
Contacts, generic, and OpenGD77 settings.

**Dropdown fields now keep content width instead of stretching across their form.** Each
selection control remains wide enough for its longest option but can be narrower than the
window.

**Codeplug settings subtabs now lay out correctly on their first display.** Zones, Contacts,
and Talkgroups no longer need to be visited once before their labels and inherited content
are painted at their correct positions.

**All selection dropdowns now reserve the width of their longest option.** This prevents
option labels from being cut off, including dynamically populated model and map filters.

**The map's zone selector is now grouped by zone type.** Non-selectable `GEO-Zonen` and
`Roaming-Zonen` headings separate the two shape types while keeping the existing per-zone
show/hide controls and “Alle an/aus” actions.

**Codeplug Zones, Contacts, and Talkgroups are now sibling tabs.** Inherited values are
shown read-only in gray below each local-override checkbox; enabling the checkbox restores
that section's editable local values.

**The empty generated-codeplug “Kanäle” viewer tab was removed.** The saved map and the
manufacturer CSV tabs remain the authoritative output views.

**The generated-codeplug viewer opens on its saved map.** “Karte” is now the first vertical
tab, keeps the selected vertical tab when switching codeplugs, and reads finalized channel
and zone-map data from the generation snapshot instead of recomputing it.

**The GUI now recognizes `output_dir:` as a supported global setting.** Opening an existing
configuration with the new codeplug-output directory no longer offers to remove it.

**License-free scan lists now show their channel counts.** Individual ScanList.CSV names
end in their fixed count, and the summary shows its total; the codeplug editor warns against
the selected AnyTone model's per-scan-list channel limit before generation.

**RX/TX reversals between repeater databases no longer generate duplicate channels.** A
source majority determines the retained direction and yields a medium comparison conflict;
without a majority, the higher output frequency is retained and the conflict is critical.

**License-free scan lists can now be selected and summarized independently.** “Scanlisten
zusammenfassen” combines only the selected PMR446, FREENET, and LPD433 individual scan lists;
the generated combined list is named after its source zones.

**Codeplug output now has a configurable, user-visible home.** The General tab and
`output_dir:` configuration select the base directory for generation, viewing, and cleanup;
the default is now `~/Documents/cpgen-Radio` rather than an application-data folder.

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
points at <https://radioid.net/register> instead of a crash. See DECISIONS.md #28-33.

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
