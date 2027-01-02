# cpgen Radio - Features in detail

Detailed documentation of individual features. [README.md](README.md) explains the idea,
the data sources and the setup; [ARCHITECTURE.md](ARCHITECTURE.md) the code behind it.

## qdmr export

Supported radios also receive `qdmr/codeplug.yaml` and usage notes in a `qdmr/`
subdirectory beside their CSV files, including in ZIP output. Open the YAML in
[qdmr](https://github.com/hmatuschek/qdmr) 0.15.1 or newer and select the target
listed in the accompanying notes. Export is automatic; no extra configuration is needed.

- AnyTone AT-D868UV, all cpgen AT-D878UV/Plus/II variants and AT-D578UV/Plus/III variants.
- All cpgen [OpenGD77](https://www.opengd77.com) models, running [OpenGD77](https://www.opengd77.com) firmware (not vendor firmware).
- No qdmr output for AT-D890UV, Hytera or VGC.
- [RadioFoundry](https://radiofoundry.org) radios get the same YAML as their only output - see below.

This exports channels, contacts, radio IDs, receive groups, zones and available
scan/DMR roaming lists. APRS channels are retained, but automatic APRS reporting,
GPS roaming circles and CPS optional settings/key assignments must be configured
separately in qdmr. Omission does not guarantee that existing radio settings survive
programming. Run qdmr's device validation before writing; this output has not yet
been tested on physical radios.

## RadioFoundry firmware

[RadioFoundry](https://radiofoundry.org) is an open firmware for several DMR radios. cpgen
writes `radiofoundry-codeplug.yaml` (qdmr 0.15 YAML) and a `README.md` with the steps:
open the Codeplug Editor at radiofoundry.org in Chrome or Edge, read and save the radio's
codeplug first, then "Open File" with the YAML, check and write.

- Limits are the firmware's own and the same on every radio: 1024 channels, 68 zones of
  80 channels, 1024 contacts, 76 RX group lists of 32 contacts, 16-character names
  (`core/codeplug/codeplug.h`). The RT10 has no display and a 16-position channel knob, so
  cpgen keeps its zones at 16 channels.
- Radios: every radio [RadioFoundry](https://radiofoundry.org) lists. Running on the radio: DM-32UV, DM-1701/RT84,
  DM-1801 Pro, DB25-D PRO/CDR-300UV, MD-380/MD-390/RT3 (one model each for the UHF and the
  VHF image), MD-UV380/MD-UV390/RT3S, MD-9600/RT90, RT10 (33 cm); partly tested: AT-D578UV.
  Unfinished, offered anyway: GD-88 and DM-36 (in development), the AT-D878UV, GD-77
  (GD-77S with 16 channels per zone), AT-D890UV, AT-D168UV and MD-2017 ports (in progress),
  DB40-D, AT-D868UV and DMR-6X2 (planned). For those the generation log warns, and the
  "Actions" tab shows the status.
- No scan lists: the radio scans a zone. DMR roaming zones are offered (no GPS roaming): the
  radio keeps the roaming flag of each zone in its settings, not in the codeplug, so the YAML
  import drops it and only cpgen's own transfer sets it (below). Only FM APRS goes into the
  file (the MD-380 gets no APRS configuration, "No APRS RX", but keeps the band plan's APRS
  channel for listening - the PDF says so); how the radio sends its position is a radio
  setting: "Send APRS via" in the codeplug's settings (Analog (FM), DMR (BrandMeister) or
  both, default analog), set by cpgen's transfer. Over DMR the destination is BrandMeister's
  APRS talkgroup from the APRS talkgroups tab, or without an entry the gateway of the
  callsign's country (262999 in Germany; the firmware's own default is the US 310999).
- C4FM: a [RadioFoundry](https://radiofoundry.org) codeplug gets a C4FM channel for every repeater with C4FM (a mode
  filter without C4FM leaves them out). The open-firmware record knows FM and DMR
  only: the record is the firmware's stand-in, a receive-only DMR channel (that is the
  `rxOnly` qdmr sees), and the channel tag makes it C4FM with transmit allowed. cpgen's own
  transfer writes the tag into the codeplug's settings area; the YAML carries the same in
  the [RadioFoundry](https://radiofoundry.org) editor's `radioFoundry` block (`mode: YSF`, `transmit`), so an editor
  import keeps C4FM too. Both carry the YSF callsign from the codeplug's callsign. DG-ID 00 both ways: no source lists a
  repeater's DG-ID; set one in the radio's channel editor. C4FM channels need room: a full
  geo, DOK or Distrikt zone loses the repeaters with the smallest coverage share.
- Modes: DMR, C4FM, P25 and NXDN are build options, so the firmware on the radio may come
  without some of them. "Generate channels for:" in the codeplug's settings says which get
  channels: DMR and C4FM are on by default, P25 and NXDN off (`dmr_channels`, `c4fm_channels`,
  `p25_channels`, `nxdn_channels`). A mode that is off gets no channel, the calling channels
  included; a repeater's other modes stay. The firmware builds C4FM, P25 and NXDN only together
  with DMR, so without DMR the codeplug is FM only: no contacts, no hotspot zones, no DMR
  roaming, and APRS only on FM.
- P25 and NXDN, when switched on: the same way, a channel for every repeater a source lists with the mode
  (RepeaterBook, HearHam, przemienniki.net, UK Repeater, SRAL), with `mode: P25` or
  `mode: NXDN` in the YAML and the matching channel tag in cpgen's transfer. No source
  gives a NAC, RAN or NXDN rate, so the channel gets what the
  [RadioFoundry](https://radiofoundry.org) editor gives a new one: P25 NAC 293 both ways;
  NXDN every RAN received, RAN 1 sent. The NXDN rate is 4800 bit/s, not the editor's 9600:
  MMDVM hotspots and repeaters (WPSD, Pi-Star) and the NXDN reflector network run NXDN at
  4800 bit/s only. The talk target is talk group 1. Change them in the radio's channel
  editor where a repeater uses others. The NXDN unit ID is the callsign's NXDN ID from
  radioid.net (its NXDN database, separate from the DMR one). With several, the "NXDN ID"
  dropdown on the codeplug's page picks one like the DMR ID (shown only with
  NXDN switched on; config key `nxdn_id`), else the smallest is used. Without one the radio sends unit ID 1 and the generation warns: hotspots,
  repeaters and the reflector network then show no callsign, and one that admits only
  registered IDs ignores the radio. Request an NXDN ID at radioid.net and generate again.
  The DMR ID is no fallback: a 7-digit one does not fit the 16-bit NXDN unit ID.
- A zone over the limit refuses the generation, as on AnyTone: the import would otherwise
  keep only its first channels without a word.
- No CSV files: [RadioFoundry](https://radiofoundry.org)'s own CSV columns are not documented and its import removes
  every record missing from the file, so cpgen does not guess them.

### Transfer by USB or programming cable

The codeplug viewer's "Actions" tab writes the codeplug straight into the radio: pick the
port (the radio's own USB port, or the programming cable's USB-serial adapter - radios
without USB such as the GD-88, DM-32UV, DB25-D and RT10 use the cable), then
"📡 Transfer codeplug". "Check device" shows the firmware version, "Back up…" saves the
radio's codeplug, "Restore backup…" writes one back. Not sure which port is the radio?
"Find port…" asks you to unplug the cable and plug it in again, and picks the port that went
away and came back.

A radio with [RadioFoundry](https://radiofoundry.org) can also be reached over the network: choose "Network (IP)"
as the port and type its address. cpgen remembers it per codeplug.

- **The radio itself is on the network** (USB network adapter, which Linux and OpenWrt drive
  with cdc_ncm/cdc_ether, or PPP over the programming cable): type only the IP address,
  `12.x.y.z` from the DMR ID, or the fixed link address set in the radio. cpgen sends the serial
  protocol in UDP datagrams to port 3334. The radio takes those only from the computer or router it is
  connected to, while its web server answers everyone. From another computer, the router must let UDP
  port 3334 through, and where that is not enough, it needs masquerading (NAT) on the interface to the
  radio; cpgen says so when only the web server answers.
- **A router or small computer holds the radio's USB or cable port** and passes it on over TCP,
  for example with ser2net: type address and port, such as `192.168.1.1:3333`. With
  `rfc2217://192.168.1.1:3333` the serial server's Telnet port control is used. ser2net needs
  the raw mode and 115200 baud without echo, local login or hardware flow control. This way fits
  radios whose firmware has no USB network, such as the AT-D578UV in its default build.
- "📡 Transfer codeplug", "Check device", backup, restore and the satellite data work as on the
  cable. If the radio is in network mode, cpgen makes it come back in that mode after the restart
  and then puts the radio's own start setting back.
- The radio's address follows the DMR ID. If the codeplug brings another DMR ID, cpgen looks for
  the radio at its new address; the route on the router must cover it (`12.0.0.0/8`).
- The connection has no password and no encryption. Use it only in your own network or through a
  VPN, and never open the port to the internet.
- Tested on a real AT-D578UV over UDP port 3334; the serial servers only with an emulated radio.

How the transfer works:

- It speaks the open-firmware CPS protocol of [OpenGD77](https://www.opengd77.com), which [RadioFoundry](https://radiofoundry.org) implements too
  (the one [RadioFoundry](https://radiofoundry.org)'s `cps_client.py` uses, 115200 baud on a cable). The same transfer
  therefore works for [OpenGD77](https://www.opengd77.com) on the STM32 radios: MD-UV380/RT3S (also GPS), MD-9600/RT90,
  DM-1701/RT-84 and MD-2017/RT-82, from their `qdmr/codeplug.yaml`. The GD-77, GD-77S,
  DM-1801 and RD-5R (MK22) hold the same codeplug in a real EEPROM plus their flash:
  cpgen writes the EEPROM part with the protocol's EEPROM write and the flash part without
  the STM32 radios' 128 KB offset ([RadioFoundry](https://radiofoundry.org) `open-firmware-cps.md` 7.1). Tested on a
  real GD-77 ([OpenGD77](https://www.opengd77.com) 20260202). The radio is read first and that image is saved as a `.bin`
  backup in `funkgeraet-sicherungen` next to the codeplug folders; the [RadioFoundry](https://radiofoundry.org) editor
  opens such a file too.
- cpgen replaces channels, zones, contacts, RX group lists, APRS configurations, the radio
  name (callsign) and the DMR ID; on [RadioFoundry](https://radiofoundry.org) also the channel tags and the YSF callsign
  in the codeplug settings area (other keys there stay; the area is in the backup too, and a
  backup restores it only if it holds one). Calibration, the radio's settings, VFOs and
  [RadioFoundry](https://radiofoundry.org)'s own settings area stay as read. The radio's settings block (EEPROM 0x604B
  on) is never written, as in the official CPS and the [RadioFoundry](https://radiofoundry.org) editor; the firmware
  of [OpenGD77](https://www.opengd77.com) never writes the quick keys (0x7524-0x7537), so its read-back leaves them out.
- On [OpenGD77](https://www.opengd77.com) the transfer also sets the boot melody to the codeplug's callsign in Morse
  (784 Hz), in the same write. The radio plays a melody on a 27 ms grid, so the asked
  25 WPM (48 ms dot) becomes a 54 ms dot, about 22 WPM. The boot image, satellites and
  theme in the same custom data area stay. An SWL codeplug keeps the radio's melody.
- A radio that ran another firmware before ([OpenGD77](https://www.opengd77.com), the stock one) can still hold that
  firmware's data where [RadioFoundry](https://radiofoundry.org) keeps its settings. [RadioFoundry](https://radiofoundry.org) then refuses every
  write - codeplug, C4FM channels, satellites - and forgets its settings at each restart.
  cpgen asks the radio first and stops with that explanation instead of a protocol error.
  The fix is "Speicher übergeben…" ([RadioFoundry](https://radiofoundry.org) only): it reads the area and the
  calibration twice, saves them as `radiofoundry-storage-*.bin` in the backup folder, and
  then [RadioFoundry](https://radiofoundry.org) erases the area and uses it. It acts only when the area really holds
  another firmware's data. [RadioFoundry](https://radiofoundry.org)'s own `tools/rfoundry_debug.py storage claim` does
  the same.
- Before it reads or writes, cpgen asks the radio its type and refuses a radio the
  codeplug's model doesn't fit - for example a codeplug set to MD-UV380RT/RT3S with a
  GD-77 connected, or an MD-9600 one with an RT3S. [OpenGD77](https://www.opengd77.com) models check the exact type
  (RD-5R 3, MD-9600 5, MD-UV380 6, DM-1701 8 or 10, MD-2017 9); the GD-77, GD-77S and
  DM-1801 accept every other MK22 type, as the spec doesn't name them apart. [RadioFoundry](https://radiofoundry.org)
  models check the family only.
- APRS frequency on [RadioFoundry](https://radiofoundry.org): the codeplug carries the band plan's frequency (144.800 MHz
  in Europe), but the firmware takes it only when it differs from the one it last saw there.
  The first time it sees a codeplug APRS record, it keeps its own region (default North
  America, 144.390 MHz) on purpose ([RadioFoundry](https://radiofoundry.org) `docs/spec/aprs.md`). So after the transfer
  cpgen reads the frequency the radio uses; if it differs, it says so and offers to set it
  (as the radio's APRS page does: the region, else Custom). Or pick the region once under
  Tools > APRS > Frequency; the radio then writes it to the codeplug and keeps it.
- Roaming zones ([RadioFoundry](https://radiofoundry.org)): after the write and the restart, cpgen selects each zone over
  [RadioFoundry](https://radiofoundry.org)'s debug link on the same port, checks its name against the codeplug, and
  switches "Roaming in this zone" on or off as the codeplug says - every zone, since the
  flags follow the zone index and a new codeplug moves zones. Then the radio is put back on
  the zone, channel and VFO it was on. The sites are the zone's BrandMeister DMR channels
  (they get the channel's Roaming flag; the radio takes at most 16, with the talkgroup of the
  channel you are on). `radiofoundry-transfer.json` next to the YAML holds the plan. After an
  editor import, switch roaming on per zone on the radio (Tools > Roaming). The same step
  sets "Send APRS via" (and its DMR destination) where the radio differs.
- Keys ([RadioFoundry](https://radiofoundry.org)): the transfer sets the standard key assignment (README, "Standard key
  assignment") in the codeplug's key slots (0x7524-0x7537) and reads it back. Keys cpgen has
  no function for keep the radio's own; `default_keys: false` leaves all of them alone. After
  an editor import, set the keys on the radio (Settings > Keys).
- Channel and dual watch ([RadioFoundry](https://radiofoundry.org)): before the transfer cpgen notes the zone and channel
  or VFO the radio is on and the dual watch pair, by name. After the transfer it finds them
  in the new codeplug and sets them again: a pair of two channels in one zone, or VFO A and
  B, with the same pane selected. A dual watch of two zones, or of a VFO and a channel, can't
  be set over the cable (the debug link has no command for it); cpgen then sets the selected
  channel and names the pair to start again on the radio. The transfer report says which.
- Channel per zone ([OpenGD77](https://www.opengd77.com), GD-77, DM-1801, RD-5R): each zone and All Channels keep the
  channel they were on, found by name in the new codeplug. Before a write cpgen has the
  radio save its last channels first (it keeps them in memory until power off), which costs
  one extra restart. The zone itself can't be set over the cable, and after a new channel
  list the firmware always switches to All Channels: pick your zone on the radio, its
  channel is already set.
- Radio settings in the backup ([RadioFoundry](https://radiofoundry.org)): a transfer and a restore change settings the
  radio keeps outside the codeplug image (roaming per zone, APRS region, frequency, send-via,
  DMR destination). So every backup, the one before a transfer too, first reads them over
  the debug link into a `.settings.json` next to the `.bin`, and "Restore backup…" sets them
  again after the restart. An older firmware without the debug link still gets its `.bin`.
  A restore also clears C4FM tags a transfer added to a radio that had none (it writes an
  empty settings area; the firmware ignores a blank one on purpose).
- Only sectors that changed are written, each read back and compared; the radio then
  restarts. On a cable the whole transfer takes about half a minute.
- Offered for radios with a board in the [RadioFoundry](https://radiofoundry.org) source (it tells cpgen where the
  codeplug sits in the radio's flash); planned radios have none and use the editor only.
- Tested on a GD-88 over a Prolific programming cable and on an RT3S with [OpenGD77](https://www.opengd77.com) over
  its USB port (read, write, read-back, restart; on the RT3S about 4 s).

### Satellites

[RadioFoundry](https://radiofoundry.org) and [OpenGD77](https://www.opengd77.com) radios have a satellite screen: passes over your position for the
next day and Doppler-corrected frequencies. It needs current orbital data (TLE) and the
satellites' frequencies, which cpgen installs over the same port, without the codeplug.

- Choose in the codeplug's own "Satelliten" tab (shown only for a radio that takes them): the list holds the FM satellites
  whose uplink and downlink lie in the radio's bands (FM must be one of its modes; the APRS
  digipeater only on a radio with analog APRS), at most as many as the radio holds
  ([RadioFoundry](https://radiofoundry.org) 10, [OpenGD77](https://www.opengd77.com) 25; README device table). Each line shows the AMSAT status
  reports of the latest day (active, beacon only, not heard), the tooltip every day of the
  last week. A dot colours it by that day's best report: green heard, yellow telemetry only,
  red not heard, blue crew active, grey no report. Each line also shows the age of its
  orbital data: "⚠" past 14 days (pass times become inaccurate), "⛔ too old" past 30 days
  ([RadioFoundry](https://radiofoundry.org)'s PC tool refuses those). AMSAT's own daily list carries such old TLEs for
  satellites nobody updates any more (2026-12-25: IO-86 160 days, LILIUM-4 270 days), so a
  new download does not help. The list fills the tab's width in columns. "All on" ticks the list from the top
  until the radio is full, "All off" clears it. "Load list" downloads the list again.
- Install with "🛰 Into the radio now…" there, "🛰 Install satellites" in the codeplug
  viewer's Actions tab, or "🛰 Install satellites…" in the codeplug tab's context menu.
  "📡 Transfer codeplug" installs the chosen satellites right after the codeplug as well
  ([OpenGD77](https://www.opengd77.com): once the radio is back from its restart); a failure there leaves the codeplug
  in and is reported. The
  orbital data is downloaded at that moment: the cache counts only while at most 10 minutes
  old, and a failed download stops the install instead of writing older data (owner). Renew
  it every one or two weeks - the radios warn at 14 days. The install dialog and the Actions
  tab remember the serial port (and the VR-N76 its Bluetooth radio) per codeplug.
- [RadioFoundry](https://radiofoundry.org): the radio's satellite store (debug link) takes the TLEs and a frequency
  profile each (downlink, uplink, CTCSS) in one step and is read back. It cannot be emptied
  again, only replaced; the backup next to the install lists what was there (catalog numbers,
  epochs, profiles).
- [OpenGD77](https://www.opengd77.com) (MD-UV380/RT3S, MD-9600, DM-1701, MD-2017): the satellite block of the radio's
  custom data area, in the official CPS's format (CTCSS, SO-50's arming tone, APRS digipeater
  and path); the area as read is saved as `opengd77-...satellites.bin` first. cpgen also sets
  the radio's clock to UTC - the passes need it - before writing and again once the radio
  is back from its save-and-reboot (the GD-77 family keeps time only while it runs). A
  radio without GPS needs its position entered under Radio info > Location; cpgen does not
  set it. The "Satellites" tab's "Own position" (fields, or a click on a map) keeps a fixed
  position in the codeplug (`satellite_position:` with latitude, longitude, altitude_m; a map
  click fills the altitude from the Copernicus DEM in the background) and shows what to
  enter on an [OpenGD77](https://www.opengd77.com) radio. [RadioFoundry](https://radiofoundry.org)'s passes need the altitude too (no altitude, no
  pass scan), which its debug link cannot set: enter it once under Settings > Location >
  Fixed position. [RadioFoundry](https://radiofoundry.org) has no clock command either; UTC comes from its GPS only. A [RadioFoundry](https://radiofoundry.org) radio gets it with the
  satellite install as its fixed position (debug link APRS SET latitude/longitude; a source
  of GPS or Computer becomes Auto, which uses the fixed position whenever no GPS fix is
  younger than 60 s), checked by read-back. Optional; on a radio without GPS (`supports_gps`) the install
  refuses until it is set. Tested on an RT3S. On the satellite screen
  the radio sends its own APRS position beacon (PTT sends one at once): no PC or phone
  needed. The path is the satellite's alias only (ISS and IO-86 ARISS, NO-44 W3ADO-1,
  SONATE-2 DP0SNX), never WIDE; a digipeater without a known path gets no APRS frequency.
  Send beacons only during a pass and at most every 1-2 minutes: many stations share the
  digipeater.
- Sources: orbital data AMSAT (<https://www.amsat.org/tle/dailytle.txt>), frequencies SatNOGS
  DB (<https://db.satnogs.org>, CC BY-SA 4.0), status AMSAT Satellite Status
  (<https://status.amsat.org>, CC BY 4.0). Check a satellite's status before transmitting.

### Firmware update

"⬆ Update firmware…" sits in the cable block of the codeplug viewer's Actions tab and in the
codeplug tab's context menu. It is there for every [OpenGD77](https://www.opengd77.com) radio and for the [RadioFoundry](https://radiofoundry.org)
radios that have a release build. cpgen flashes no firmware itself. It only checks and hands
over to the project's own tool:

- "Read firmware version" reads what the radio runs over its CPS port; nothing on the radio
  changes. The newest version and the download work without the radio too. Without an answer
  cpgen tries three times by itself, then names the port and what to check. A port that only
  sends the request back (cable without a switched-on radio, or another device) is told apart.
- [RadioFoundry](https://radiofoundry.org): the radio's commit is compared with the project's `main` branch on GitHub
  ("n changes since the radio's version"); "📋 Show changes…" lists them with their
  descriptions. "🌐 Open the web flasher (Update)" opens
  <https://radiofoundry.org/flash/index.html#update> (Chrome or Edge). The flasher builds the
  image for the radio's variant and languages; pick the same port there.
- [OpenGD77](https://www.opengd77.com): the radio's build date is compared with the newest release folder on
  <https://www.opengd77.com/downloads/releases/> (a radio built up to 3 days before the
  folder date counts as current). "⬇ Download firmware and donor file" fetches the chosen
  firmware zip and the donor file from their original sources (Radioddity for the MK22
  radios, the MD-9600 file for the STM32 radios, as the [OpenGD77](https://www.opengd77.com) user guide says) into
  `firmware/opengd77/<family>` of the output folder. The dialog then lists the steps in the
  [OpenGD77](https://www.opengd77.com) CPS's Extras > Firmware Loader, with the keys for the update mode where the user
  guide names them. The guide names no donor file for the MD-2017; cpgen offers it the
  STM32 donor.
- "🌐 Download the [OpenGD77](https://www.opengd77.com) CPS…" (firmware dialog, "Actions" tab) opens the CPS section of
  the [OpenGD77](https://www.opengd77.com) forum archive, which links the newest installer. The installer is on Proton
  Drive, Windows only, and there is no portable version, so cpgen neither downloads nor
  installs it; the forum asks other sites to link that section rather than the file.

## Repeater positions in the codeplug

On [OpenGD77](https://www.opengd77.com) and [RadioFoundry](https://radiofoundry.org) radios each repeater channel carries the repeater's
coordinates. A radio that knows its own position can then show distance and direction and sort a
zone by distance ([OpenGD77](https://www.opengd77.com)). The position is never sent by APRS. The CSV
("Latitude", "Longitude", "Use Location") holds it to about 10 m; `qdmr/codeplug.yaml`, the
[RadioFoundry](https://radiofoundry.org) YAML and the cable transfer hold an 8-character locator, a square of about 500 m.
Without a position: simplex channels, personal hotspots (it would be the owner's home) and
repeaters whose position cpgen only estimated from the town.

## VGC VR-N76: Bluetooth programming

VGC VR-N76 codeplugs can be written straight to the radio over Bluetooth LE: open the
codeplug's "Actions" tab after generation, pair the radio once ("Pair new device…" -
on the radio enable General Settings → Connection → Pairing and switch the phone's
Bluetooth off), then "📡 Transfer codeplug". cpgen first saves a backup of the whole radio
to `funkgeraet-sicherungen/` in the output folder. On Windows, pairing the radio also in the
Windows Bluetooth settings (classic Bluetooth) makes the transfer several times faster: cpgen
then uses the serial (SPP) connection and keeps BLE as fallback.

Slot 32 of every zone, the APRS channel, is muted, so the speaker does not play the
data bursts. Not yet tried on a real radio.

The transfer also sets the two side keys (README, "Standard key assignment"): the short and
long press of each; the double press stays. P1 is the upper key, P2 the lower (VR-N76 manual).
The channel/VFO function was seen on firmware 147 and 150; an older one may not know it. The backup
holds the old assignment and restoring puts it back; `default_keys: false` leaves the keys alone.
The key table was read from a real VR-N76 (firmware 150), writing it is not yet tried.

The transfer also sets APRS: callsign, SSID and symbol of the codeplug, the comment and
digipeater path from "APRS comment"/"APRS digipeater path" (the shared generic settings),
slot 32 as the APRS channel, and the packet format APRS (not the radio's own BSS format,
which APRS receivers do not decode). The radio takes a callsign of up to 6 letters/digits (no
"/"-prefix), SSID 0-15, a comment of 18 characters (longer ones are cut, with a warning;
empty keeps the radio's own comment) and up to 8 path hops; the path may be written
"WIDE1-1WIDE2-1" or "WIDE1-1,WIDE2-1". A value the radio cannot take is not sent - the
radio keeps its own, and the log says why. The confirm question lists what will be set.
An SWL profile leaves APRS alone. The backup holds the APRS settings too, and restoring
puts them back. Uses [bleak](https://github.com/hbldh/bleak);
the protocol follows [benlink](https://github.com/khusmann/benlink) (Apache-2.0), reimplemented.

## Channel generation: source conflicts

All available sources are used. API keys might be necessary, see above. Accessible Sources are correlated. Dupes are eliminated, conflicts are determined.

- Conflict in Frequency: When a single source lists more than one frequency per callsign, for each frequency a channel is generated. Otherwise, if a majority of sources lists one frequency, one channel with this frequency is generated. Otherwise, cpgen Radio decides by source trust for which frequency a channel is generated.
- Status: sources vote. A repeater gets no channel when more sources report it as QRT
  (inactive) or planned than as active; a dashboard seeing it online counts as active. On a
  tie the most trusted source decides. The comparison tab shows every disagreement; a
  click on a row opens all source records, each with a "Correct data" button that opens
  the source's correction page or a prepared email. "Report by e-mail" in the same window
  opens a mail draft without a recipient (German or English) with the whole comparison -
  every field per source, cpgen's result, conflicts, each source's entry and correction
  route - for the repeater's operator, asking them to correct the sources or send the right
  data back. mailto: carries plain text only, so the clipboard gets an HTML version (the
  window's table, clickable entry and correction links): pasted over the draft (Ctrl+A,
  Ctrl+V) it makes an HTML mail - and survives mail programs that cut long mailto texts.
  RepeaterBook's values are left out and the result is merged again without them; its entry
  is only linked, with a request to check it there too (also in per-source correction mails).
- Conflict in Color Code: If a majority of sources lists one color code, one channel with this color code is generated. Otherwise, cpgen Radio decides by source trust for which color code a channel is generated.
- CTCSS tones: a source writing a tone without its decimal (118 for 118.8 Hz) counts as agreeing;
  cpgen uses the standard tone and shows the source's own number behind it.
- Only channels for bands and modes are generated that are supported by the radio. No d-star channels on DMR radios, no 23cm channels on 2m/70cm dualbanders, no 2m channels on UHF Hytera devices.

## Generation progress and log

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

### Interim results in memory

General -> **Interim results in memory** (expert mode; `memory_cache: auto` or `off`). On
"Automatic", cpgen keeps finished results in RAM: which repeaters reach a DOK cell, how much of
a zone they cover, the merged repeater lists, and loaded path losses. Neighbouring zones and
other codeplugs use them again instead of reading or computing them. The result is the same
either way.

| Installed memory | Finished results, at most | Path losses, at most |
| --- | --- | --- |
| 8 GB | 256 MB | 512 MB |
| 16 GB | 1 GB | 2 GB |
| 32 GB | 2 GB | 6 GB |
| 64 GB and more | 4 GB | 16 GB |

Together never more than a quarter of the memory that is free at the moment. With less than
2 GB free (1 GB on an 8 GB computer) cpgen keeps nothing. After 15 minutes without
use it gives everything back. The number beside the setting shows what is in use now, usually
a few MB: a large codeplug's finished results take less than 10 MB.

## Recommendations and free space

When a codeplug exceeds a device limit, cpgen refuses it - it never cuts channels silently.
The viewer then shows an **Empfehlungen** tab next to the log. The recommendations start on
their own after the generation - for the one codeplug generated, or for every refused one
after "generate all" or the background generation (README, "What the precalculation
does"), one after another - and run in the background: the window stays
usable, and closing the viewer does not stop them. The result is kept in the codeplug's
folder (`recommendations.yaml`, API keys encrypted as in the config file) and shown again
when the codeplug is opened later, as long as the configuration and the generation are
unchanged. **Empfehlungen berechnen** starts a new computation by hand. Each proposal is a
change to the configuration, computed with the same code a real generation uses. How
proposals arise:

- The load is located first: how many channels and zones each zone kind (geo, OV, district,
  country, ...) brings in.
- Candidates remove load where it comes from: country zones off or only with repeaters no
  other zone has, one country dropped, a geo-zone radius shrunk by 30 %, fewer OV
  neighbours, one OV or district zone removed.
- A geo, OV or Distrikt zone with more channels than the device allows per zone is cut
  (zone setting "Volle Zonen kürzen nach", in the zone split box): by **coverage share**
  (default) it drops the repeaters the fewest of the zone's hexagons reach, then those with
  the lower mean quality, then the farthest; by **distance** it drops the farthest, as
  before. Coverage share needs Radio Horizon: it computes every repeater of that zone
  against every hexagon once (cached; for OV and Distrikt zones the shipped DOK list
  usually has the counts already), otherwise the cut goes by distance. Calling and OV
  channels always stay; the log and the map note say how many repeaters went, and the
  zone's tooltip under "Zonen im Codeplug" names the dropped channels. A scan list or
  a roaming list over the device's limit is cut the same way; its channels stay in the zone.
- When the channel memory already cut the countries (only the repeaters of geo/OV/district
  zones kept), "Länderzonen auf Kanäle beschränken, die auch in einer anderen Zone sind" is
  greyed in the codeplug's zone settings, with a note naming the countries.
- Each candidate is simulated. When none fits on its own, the closest one is combined with
  a further change, up to three steps - a combination of gentle changes usually keeps more
  channels than one drastic change.
- Order: proposals that fit first, then the fewest channels lost.

A generated codeplug gets a **Platz nutzen** tab doing the opposite: a bigger radius, more
OV neighbours, country zones back. Only proposals that leave at least 10 % of channels and
zones free are shown, because the live repeater lists grow and a full codeplug would break
with the next new repeater.

Every run that is computed - the current configuration first, then each variant - is listed
before it starts and checked off when done, with its reserve and every fill level of the
statistics bar (channels, zones, largest zone, contacts, roaming, scan lists).
**Variante übernehmen** applies a selected variant of **Platz nutzen** even when it is not
among the best proposals (for example one without a channel gain). A variant whose new
zones have no Radio Horizon coverage computed yet is an approximation without coverage; it
is compared with the current configuration computed the same way and says so.

Each proposal shows its numbers and the exact change to the configuration (YAML diff).
**Übernehmen** loads it into the editor without saving; **Bearbeiten > Übernommene Änderung
rückgängig** (Strg+Z) takes it back. Save and generate to use it. A simulation skips the
live BrandMeister look-ups of a real run (cluster roaming zones, static talkgroups, heard
contacts) and uses Radio Horizon coverage only when it is already calculated; otherwise the
proposal says it was computed without coverage.

**Bearbeiten > Änderungsprotokoll** lists every save and every applied change with its diff
(file `<config>.changes.jsonl` next to the configuration; each write also keeps a `.bak`
copy). Every generation writes `generation-diff.json` and a log line with the channels and
zones added, removed or changed since the previous run - including changes in the live data;
the viewer shows it in the **Änderungen** tab.

The zone filter **Nie aufnehmen** (`exclude_repeaters`) lists callsigns that never go into a
zone, whatever else is configured.

## MCP server (Claude Desktop and other assistants)

`cpgen-mcp` (in the installation folder next to `cpgen-cli`; from a checkout
`python python/cpgen_mcp.py`) lets an MCP client such as Claude Desktop work with a cpgen
configuration: list codeplugs, diagnose limits, compute the recommendations above, explain
why a repeater is missing, and - after you agreed to a shown diff - write a change and
generate. It talks over stdio only: the client starts it, there is no network port and no
login. API tokens are shown as `***`.

Claude Desktop: Settings > Developer > Edit Config, then add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "cpgen": {
      "command": "C:\\Users\\me\\AppData\\Local\\Programs\\cpgen\\cpgen-mcp.exe",
      "args": ["--config", "C:\\Users\\me\\.config\\cpgen\\cpgen-config.yaml"]
    }
  }
}
```

Adjust both paths to your installation and configuration file (`--config` defaults to the
file the GUI uses). `--no-generate` hides the generate tool. Close the cpgen GUI, or reload
the file there (Datei > Konfiguration neu einlesen), after the assistant changed the
configuration - the GUI does not see such a write in its open form yet.

The assistant learns how cpgen works from `docs/assistant.md` (tool `get_guide`) and the
sections of README/FEATURES (tool `read_document`). It never computes capacities itself;
every number comes from the generator's own code.

## Countries on the channel map

Countries with alphabetical zones (`#`) can be shown like a zone in the codeplug view:

- "Show on the map" has a group "Countries", off by default. A tick draws the country's border and
  the channels of its alphabetical zones. "Show channels" needs its tick at "Countries" for that
  (on by default).
- "Zones in the codeplug → table" has a row 🌍 per country, before its zones. A click lists the
  channels of all its alphabetical zones, each once.

## Contacts and talkgroups

A geo-zone's `read_static_talkgroups` option pins both the talkgroups currently configured
statically on its BrandMeister repeaters and every talkgroup active through those repeaters
during the last 90 days of available Last Heard history. A private call is no talkgroup: the
echo test (9990, in Germany also 262997) and other stations called directly are left out, also
when a few radios called them as a group by mistake.

A geo-zone can enable `collect_heard_contacts` to add radioid.net-known users from
BrandMeister's available Last Heard history. It includes users heard directly through the
zone's repeaters and users heard on talkgroups statically configured on those repeaters,
plus users who spoke through any other repeater on a TG that was dynamically active on a
zone repeater during that period. It keeps at most 90 days and names contacts
`CALLSIGN Firstname`.

`dok_read_static_talkgroups` and `dok_collect_heard_contacts` do the same for all DOK and
Distrikt zones of a codeplug. Both are on by default. The channel map does not make these
queries: its contact count leaves these talkgroups and contacts out.

A full contact memory is filled in this order:

1. your own contacts and talkgroups, and those the channels need (such as TG 99 for DMR calling);
2. the talkgroups of the repeaters. If they alone do not fit, the least used ones go, never one
   that is static on a repeater; the log names them;
3. heard stations: those heard on the zones' own repeaters first, then the others. Within each
   group frequency and recency count together: a transmission counts half after 14 days;
4. BrandMeister's general talkgroup list, in whole groups, as far as they fit.

Last Heard is fetched at most once per day for each repeater/TG query. Separate daily cache
snapshots are retained for 90 days and combined during generation, so older contacts do not
disappear merely because a busy source's newest 200 events displaced them. Cache Management
can remove snapshots for one day, one repeater, or the complete Last Heard history.

With the background computation on, it makes these queries, after midnight or once the program
is open. A build does not wait for them: it uses snapshots up to 7 days old, and static
talkgroups and DMR IDs up to 7 days past their cache age. Only what was never fetched is
queried during the build. What a build used past its due date is the first thing the background
fetches afterwards; each answer is stored at once, so closing the program loses nothing. Without the background computation, and on the command line, a build
makes the day's queries itself.

## Legal frame: license-free channels

Not legal advice; the current texts of the Bundesnetzagentur count. Researched 2026-12-25.

- **Freenet** (149.025-149.1125 MHz): general assignment Vfg. 45/2025 (corrected by
  Mitt. 193/2025), 2025-10-01 to 2035-09-30. 12.5 kHz analog or digital, 1 W ERP (0.5 W within
  10 km of the Belgian and Polish borders). Handheld radios with their own power supply and a
  built-in or plug-in antenna only; no fixed station, repeater, gateway or internet link, no
  continuous transmission.
- **PMR446** (446.0-446.2 MHz): SRD general assignment Vfg. 91/2025 (band 83, until
  2035-12-31), 500 mW ERP. Handheld only, built-in antenna, no base station or repeater.
- **LPD433** (433.05-434.79 MHz): Vfg. 91/2025, 10 mW ERP with a limited transmit time.
- Every general assignment covers only radios that conform for that use under the FuAG
  (§ 99 (6) TKG). An amateur radio does not, so transmitting with it is forbidden in Germany;
  receiving is allowed.

In the codeplug editor ("Lizenzfreie Zonen", expert mode) each plan has "ⓘ" with these points
and a link to the Bundesnetzagentur's list of general assignments, and "Senden erlauben (in DL
verboten)". Off (default) the channels are receive only. On - after a warning - they may
transmit, never with APRS and never in roaming. Marine VHF is in the business radio list,
receive only.

**Transmit power.** For PMR446 and LPD433 cpgen picks the highest power level that keeps the
allowed radiated power with a 40 cm rubber whip antenna. It counts the whip as a dipole
(2.15 dBi, the sellers' figure; no independent measurement found), so the radio may send
exactly the ERP limit. With a better antenna the limit is lower.

- PMR446, 500 mW: the 500 mW level on [OpenGD77](https://www.opengd77.com) radios and, with
  [RadioFoundry](https://radiofoundry.org), on the GD-88, DM-1701, MD-380 and MD-UV380; 250 mW on the DM-1801 Pro.
- LPD433, 10 mW: no radio whose levels are known goes that low, so the channels get the lowest level (50 mW on
  most [OpenGD77](https://www.opengd77.com) radios) and exceed the limit.
- Every other radio gets its lowest level, and so do Freenet channels everywhere. That keeps
  500 mW on the AT-D890UV, AT-D878UV II Plus and AT-D168UV (200 mW). It exceeds 500 mW on the
  other AnyTones and on Hytera radios (1 W), and with [RadioFoundry](https://radiofoundry.org) on
  the DM-32UV, MD-9600 and AT-D578UV. The watts of the VR-N76's lowest level are not known.

The generation log warns when the limit is exceeded or a radio's lowest level is not known in
watts. The level chosen for the codeplug (below) caps these channels too.

## Business radio: the legal frame

Not legal advice; the current texts of the Bundesnetzagentur count. Researched 2026-12-25.

- **Not amateur radio.** Business radio ("nichtöffentlicher mobiler Landfunk") transmits only
  with an individual frequency assignment of the Bundesnetzagentur and a radio that conforms
  for that use: its EU declaration of conformity must cover the land mobile standards (VVnömL
  1.1.9: EN 300 113/086/219/296/341/390/471, EN 301 166). An amateur radio unlocked for
  transmitting does not, and no declaration covers third-party firmware ([OpenGD77](https://www.opengd77.com),
  [RadioFoundry](https://radiofoundry.org)).
- **The known frequencies** come from the VVnömL (edition April 2025, retrieved 2026-12-25,
  `data/betriebsfunk-de.yaml`): frequencies the Bundesnetzagentur assigns to many users for
  shared use - 1.4 analog small handheld nets (20 kHz grid until 2028-12-31), 1.24 digital
  nets, 1.4.3 crane guidance, 1.24.5 retail (Vfg. 42/2022), 6.3 property radio (50 mW), 1.22
  demonstration. Sections for authorities (BOS, waterway and shipping administrations, road
  services) are never in the list. Marine VHF is in the list for listening only.
- **Listening:** § 5 (1) TDDDG allows receiving only messages meant for you, for radio
  amateurs, for the general public or an indefinite group of people; the sender's intention
  counts. A rally's spectator frequencies are fine where the organizer publishes them for
  spectators; its internal safety and organisation traffic is not. § 5 (2) TDDDG: never pass
  on the content of other messages, not even the fact that you received them.
- **Events and rallies** get short-term assignments per event and site (VVnömL 6.2), so there
  is no fixed rally list: enter the organizer's frequencies as your own channels.

How cpgen applies it:

- "Allgemein" > "Betriebsfunk aktivieren (kein Amateurfunk)" (expert mode) asks first; then
  the tabs "Betriebsfunk (global)" and "Betriebsfunk" per codeplug appear. Off keeps the
  rows saved and generation ignores them.
- Every row starts off and receive only. "Senden" warns by the radio's business radio
  conformity: strongly for AnyTone and [OpenGD77](https://www.opengd77.com)/[RadioFoundry](https://radiofoundry.org) radios (not declared), milder
  for the VR-N76 (no declaration found); Hytera radios count as declared (owner decision).
  Generation warns again for a transmitting channel on a radio that is not declared.
- Power: a transmitting channel gets the highest power level that keeps the frequency's max
  ERP, from the antenna gain and the cable loss of the codeplug's station
  (`P = ERP x 10^((2.15 - gain + loss) / 10)`; a gain below 2.15 dBi, also the preset 0, counts
  as 2.15). Example [OpenGD77](https://www.opengd77.com) handheld: 2 W for 2.5 W ERP, 500 mW for 1 W ERP. Where sources
  disagree about a radio's watts, the higher figure counts. Radios without
  known watts (VR-N76) and channels without a known ERP get the lowest level.
  The log names the allowed power and the chosen level per channel, and says when the limit is
  exceeded or not verified.
- No APRS: these channels, like PMR446, Freenet and LPD433, get no APRS on any radio. Functions
  the radio applies to every channel stay the radio's: a VR-N76 set to send its position when
  PTT is released, and [RadioFoundry](https://radiofoundry.org)'s APRS sent via DMR and DMR GPS info. Switch them off there.
- The zone is `/BETRIEBSFUNK`. Its channels are never in a scan list - not the zone's own,
  not a combined or automatic one; [OpenGD77](https://www.opengd77.com) marks them "Zone Skip"/"All Skip".
- A frequency or mode the radio cannot receive is dropped with a warning.
- PDF handbook: the zone gets a page of its own, "Betriebsfunk (kein Amateurfunk)": the legal
  frame in short and a table whose "Senden" column says per channel "nur Empfang" (receive
  only) or "erlaubt" (transmitting set), with CTCSS or DCS.
- Bandwidth: no supported radio has a 20 kHz setting, so a 20 kHz assignment (1.4's small
  handheld nets) is programmed as a 25 kHz channel; 12.5 kHz stays narrow.
- Marine channel names come prefilled with what the channel is for, at most 10 characters
  (`16 NOTRUF`, `70 DSC`, `72 SPORT`, `15 BORD`, `61 BORKUM` for a coast station, `13 TRAVE`
  for a traffic centre sector, `24 VDES`); other business radio rows keep `BF` and the
  frequency. A name you type replaces it.
- Per row: CTCSS ("67.0") or DCS ("D023N", inverted "D023I") per direction; for DMR the colour
  code, the timeslot (1/2) and the group call ID the channel transmits to. That ID becomes a
  contact named "Betriebsfunk" where the contact list has none (room for it is kept within
  the radio's contact limit). DCS is written for [OpenGD77](https://www.opengd77.com) and [RadioFoundry](https://radiofoundry.org) ([OpenGD77](https://www.opengd77.com) CSV
  "DnnnN"/"DnnnI", qdmr); AnyTone, Hytera and the CPSProgrammer files get no DCS yet (no
  verified notation) - the log names the channels. CPSProgrammer/Hytera write timeslot 2
  only.
- The configuration is never changed through the MCP server or an AI assistant (owner rule).

## Map

When first viewing the map and after every change, for a full display in the map, click on "🛰️ Calculate Channels".

The map type is one setting for every map, the codeplug PDF included: General → "Map type" -
street map (OpenStreetMap), topographic (OpenTopoMap), light and plain (CARTO Positron) or
satellite (Esri). OpenStreetMap's own tile server offers only the street map; the other
types come from those providers.

The list beside the map shows each zone type in its own group. "Scan lists" draws a dotted
outline around the repeaters a zone's scan list really holds (after a cut to the radio's
limit); off by default like roaming zones. The legend and the note on missing locations
stay above the map credits, however many lines those wrap to.

Click a channel marker to open "Channel `<callsign>` - all sources": this channel's record at
every source, with "Correct data" for the one that is wrong - also when no conflict was
detected, for example a wrong location. If more repeaters share the callsign (another
frequency or site), a yellow note above the table says so, with a "Details: …" button per
repeater that shows its page in the same window. In the zone table beside the map
a channel with a source conflict has the conflict's color (red critical, orange medium,
yellow harmless; legend below the table); a click on such a row opens its sources window
with the conflict. A right-click on a channel in the zone table beside the map or
in the codeplug viewer's channel files ("All sources / correct data…") opens the same window.

## Radio Horizon

**Shipped DOK list.** `data/dok-reachable.json` holds, per OV cell, the path loss from every
callsign/band that reaches the cell with up to 25 W: the lowest loss, and how the losses spread
over the cell's hexagons (the coverage share for cutting full zones). It is built from keyless sources for
DE and every country within 350 km, monthly. Transmit power, antenna gain, cable, sensitivity and
minimum quality only move the loss a link bears, so the list answers for all of them. It does not
apply with another antenna height, cell outline or algorithm, and a better link than it covers
(more than 25 W helps nothing, a gain antenna does) leaves the repeaters it does not hold to be
computed. Otherwise OV and Distrikt zones compute only repeaters the list does not know. Own results always win. The
zone's tooltip in the codeplug view and the log name the list and its date when it was used.
The list is built from the sources without a key only. A repeater found only in
repeatermap.de, RepeaterBook or Open Repeater has no entry and is computed on your machine
once; the log says per zone and per codeplug how many, by source.
When a codeplug with DOK or Distrikt zones uses other values, the "Calculate Channels" and
generation windows show a yellow warning naming them, each marked "local" (the codeplug's
own setting) or "global", with **Reset to defaults**: it sets the defaults where each value
comes from (undo with Ctrl+Z; a codeplug's own value in expert mode, otherwise the global
one - a codeplug whose own zone settings are off keeps them off) and starts the run again
with them - the channel calculation from the form, the generation after saving. Only the
changed fields are refilled; other unsaved edits stay.
Rebuild by hand: `python python/dok_reachability.py --out data/dok-reachable.json`
(`--doks`, `--shard`/`--shards`, `--merge`). With many parallel shards set
`CPGEN_DEM_MAX_TILES` (terrain tiles per Rust worker, default 32, ~50 MB each), e.g. 12.
Several local processes share the work with `--queue DIR --out DIR/part-N.json` (one
`--out` each; a process takes the next cell nobody has finished or claimed), then `--merge`.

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
section. Both editors warn when the shipped DOK list does not cover their values: every OV
cell is then computed, which is much slower.

**The radio's own power.** With "Use the radio's highest power" (on by default) the calculation
takes the highest level of the codeplug's radio in watts, separately for 2 m and 70 cm: an
AT-D890UV counts with 7 and 6 W. A radio whose watts are not known keeps the entered power, 5 W by
default. A power you entered yourself switches it off, and so do the preset buttons, which name
their watts. In the configuration it is `radiohorizon_device.radio_power`.
The Radio Horizon dialog selects which configured codeplug/radio to calculate;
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
Zones tab configures the minimum reciprocal quality (default 50%); a repeater counts as
reachable once one H3 cell of the zone reaches it in both directions (nearest cells
first). These defaults can be overridden per codeplug;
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
The progress bar at the top right shows the overall progress (every codeplug zone and,
with "Alle DOKs vorberechnen", every OV cell - not the current codeplug or zone), which
pass runs now (codeplugs or DOKs) and, after five minutes of running, the time left at the
rate of the last two hours of running time (pauses and foreground work do not count). Its
tooltip explains what came precomputed with cpgen (the DOK list: default radio parameters,
keyless sources) and what is computed again and why: repeaters from sources with an API
key, repeaters newer than the list, and every OV cell in full for a parameter set off the
defaults (e.g. a home station with a higher antenna). The Codeplug-Einstellungen tab shows
the radio's properties and which radios of the same manufacturer share them all.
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

## AnyTone optional settings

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

**Sendeleistung** ("Transmit power", codeplug settings, `tx_power`) is the power level all
channels of a codeplug transmit with, the APRS channels included. The list shows the levels of
the selected radio, with watts where they are known; the default is the highest:

- AnyTone: Low, Mid, High, Turbo. Also sets the transmit power of `APRS.CSV`.
- [OpenGD77](https://www.opengd77.com) and [RadioFoundry](https://radiofoundry.org): P1, P3, P6, P9, the levels both the
  CSV and the YAML can name. Every channel now has its own level. Until v0.0.44 the
  [OpenGD77](https://www.opengd77.com) channels were set to "Master", the level last chosen on the radio. On such a
  radio, changing the level on a channel now lasts only until you change the channel.
- Hytera: Low, High. VR-N76: Low, Medium, High.

CPSProgrammer's CSV knows only L and H: it says L for the lower half of the levels. PMR446,
Freenet, LPD433 and business radio channels keep their allowed power and never get more than
the chosen level. After a change to a radio without that level, the highest applies again.

The watts of each level are in the codeplug's "Geräteeigenschaften" box ("Sendeleistung je
Stufe"), for VHF and UHF where they differ. They are the makers' or the firmware's nominal
figures. A range means that a measurement or a hardware variant differs. "Watt nicht bekannt":
no source found.

**"Automatisch (fester Ort: nach Erreichbarkeit)"** (`tx_power: auto`) chooses the level per
repeater for a fixed place: a geo-zone marked as fixed station, or one with a single point and a
radius of at most 2 km. For such a circle cpgen calculates from the centre and eight points on the
rim, and the worst of them counts.

- cpgen calculates the path from the place to each repeater with the Radio Horizon model and
  takes the lowest level that still has 10 dB in reserve above full quality. Where no lower
  level does, the channel gets the highest.
- It uses the codeplug's Radio Horizon values: antenna height, gain and cable loss of the radio.
  Set them to your station first. With the preset for a handheld radio (1.5 m, no gain) most
  repeaters need full power. The transmit power entered there is not used for this, the watts
  of the levels are.
- These channels always get the highest level: simplex, APRS, repeaters without a position or
  with one only estimated from the town, and repeaters that are also in a zone for another
  place (route, area, OV, Distrikt), because you use them from there too. Country zones do not
  count.
- The generation log says how many channels got which level.
- Only for radios with known watts on every level. Not for the VR-N76, and with
  [RadioFoundry](https://radiofoundry.org) not for the DB25-D, DM-36, RT10 and the boards still
  in development.

The calculation does not know buildings, trees or the repeater's real receiver. If a repeater
does not hear you, choose a fixed level.

**APRS senden über** ("Send APRS via", codeplug settings, `aprs_via`) sets every channel's
"APRS Report Type": Analog (FM), the default, makes every channel, FM and DMR, beacon analog
APRS; DMR (BrandMeister) makes every channel beacon DMR APRS over the digital APRS channel;
both keeps FM channels analog and DMR channels digital. Without any APRS talkgroup a channel
stays analog. The band plan's own APRS channels stay analog. Without a configured
BrandMeister APRS talkgroup cpgen uses the gateway of the callsign's country: MCC + 999
(262999 for DL), the MCC read from that country's 6-digit repeater ids, since German personal
ids start 262, 263 or 264.

Hytera has one GPS/RRS report target for the whole radio ("Control Center ID"). cpgen takes
it from the APRS talkgroups: the talkgroup of the network with the most DMR channels (a
repeater's own entry counts for its channels), written to the bonus file `APRS.csv` and set
by the CPS automation. Without any APRS talkgroup it stays 262999.
