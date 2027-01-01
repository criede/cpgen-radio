# cpgen Radio

Codeplug Generator for Amateur Radio - builds complete codeplugs for DMR/FM radios from
current public repeater data and your own configuration. GUI and command line.

*Deutsche Fassung: [README.de.md](README.de.md)*

> **Use at your own risk.** cpgen is not fully tested. Check every generated codeplug
> (frequencies, offsets, tones, power, transmit permissions) yourself before you load it into
> a radio or transmit with it. No warranty - see [Disclaimer](#disclaimer).

## Motivation

I want to pull out my radio almost anywhere in the world and work the repeaters I can reach there:

- **At home, at work?** I want every repeater I can reach from there in the radio.
- **A new holiday spot, a family gathering?** I want to prepare it at home: enter the place,
  and the right channels are in the radio at the push of a button.
- **On the road along a route?** I want the repeaters along the way in the radio, and as
  little fiddling with it as possible while driving. Ideally the radio finds out by itself
  where I am and offers the right channels.
- **Somewhere unplanned?** I want to pick as many repeaters as possible straight by callsign
  - I find the nearest repeater's callsign, for example, in a smartphone app such as
  RepeaterBook.
- **What works from here?** I want to know which repeaters I can realistically try from
  where I am - the distant one on a mountain too, but not the nearby one behind the hill.
  And I want to scan exactly these potentially reachable repeaters, depending on where I am.

No radio holds the whole world. What I can have in it depends on the radio:

| Channel memory | Example | Bands | What I can have in it |
| --- | --- | --- | --- |
| Large | AnyTone | 2 m and 70 cm; FM, DMR | All repeaters of several countries; those around the places where I stay, with automatic DMR roaming; those along my travel routes |
| Medium | Hytera PD755/785/985 | 2 m **or** 70 cm (per variant); FM, DMR | Those around the places where I stay, with automatic DMR roaming; those along my travel routes |
| Medium | GD77 ([OpenGD77](https://www.opengd77.com)) | 2 m and 70 cm; FM, DMR | Those around the places where I stay (the radio cannot roam); those along my travel routes |
| Medium | DM-32UV, MD-UV380 and others ([RadioFoundry](https://radiofoundry.org) firmware) | 2 m and 70 cm; FM, DMR | Those around the places where I stay; those along my travel routes |
| Small | VGC VR-N76 | 2 m and 70 cm; FM only | Those around one or a few places where I stay |

I do not want to type channels. The codeplug should build itself and stay current as
repeaters appear, move or go off the air. Keeping DMR roaming for many zones by hand above
all is hard work, and at scale next to impossible.

And I want the best out of every available source: no repeater list is complete and free of
errors. Together they know more, and where they contradict each other you see what should be
corrected. Users of my software should actively help to maintain the sources: what they notice should flow
back into the sources as corrections.

Later I would like to support radios with 10 m and 23 cm as well, more analog radios, D-Star
and C4FM radios, classic radios and Chinese radios.

## Getting started

Download, first start, loading into the radio and the next steps: **[QUICKSTART.md](QUICKSTART.md)** -
also in the app under Help → Quick Start (F1), next to this manual (Help → Manual).

## How cpgen works

### The idea

A codeplug is usually maintained by hand: channels typed in one by one, zones arranged once
and then slowly going out of date as repeaters move, go QRT or change their CTCSS tone. cpgen turns
this around. You describe your own situation: What is my callsign? Which radios do I have?
Where am I usually? Which Ortsverband do I belong to? Where do I travel? You set this in the
GUI, which saves it in one configuration file (`cpgen-config.yaml`). From the GUI you then
generate codeplugs that reflect exactly this situation - from current public repeater data,
every time you generate. The same configuration yields the same codeplug for the same data, so a new
codeplug is one click instead of an evening.

![From your situation to the codeplug: your configuration and public data are checked and merged, zones are built, device limits checked, files written per radio](assets/readme/data-flow.en.png)

**The key point: say where you are, and cpgen works out which repeaters you can reach** - instead
of the classic "tell me which repeaters lie in this area". A repeater 60 km away on a
mountain can be the best one for your valley, while the one 10 km away behind the ridge is
useless. cpgen models the terrain between your area and every repeater around it (uplink and
downlink, see [Radio Horizon](FEATURES.md#radio-horizon)) and puts the reachable ones into
your zones - also from outside the area's border.

![Terrain profile: from your area in the valley, repeater B 60 km away on a mountain is reachable, repeater A 10 km away behind a ridge is not](assets/readme/radio-horizon-profile.en.png)

![Map: the geo-zone (centre and radius) is the area you are in; repeaters inside are always in the zone; outside it, those reachable from somewhere in the area are added, those hidden from everywhere in it stay out](assets/readme/radio-horizon-map.en.png)

### Channels and zones on a radio

- A **channel** is one frequency setup: receive and transmit frequency, mode (FM, DMR, ...),
  and the mode's parameters - CTCSS tone for FM; color code, timeslot and talkgroup/contact
  for DMR. A repeater channel transmits on the repeater's input and listens on its output
  (duplex). A **simplex** channel transmits and listens on the same frequency. In a cpgen
  codeplug simplex channels come from:
  - the calling frequencies of the band plan (`.` zones) and analog APRS;
  - the DARC Ortsverband round-table frequencies (DOK zones);
  - your own simplex channels in the configuration;
  - the PMR446/Freenet/LPD433 channel plans (listen only) and, opt-in, business radio and
    marine VHF (Germany);
  - simplex repeaters and hotspots from the databases - they work on one frequency;
  - as a fallback, a repeater whose input frequency no source knows (shown as a conflict,
    see [How the data is checked and merged](#how-the-data-is-checked-and-merged)).
- A repeater channel's **name** is callsign, band and network or mode: `DB0BT-70DMR`,
  `DB0BT-2ECHOLINK`. If that does not fit the radio (16 characters, VR-N76 10), the network
  or mode is abbreviated - BM (BrandMeister), EL (EchoLink), AS (AllStar), WX (WIRES-X),
  FN (FM-Funknetz), FDMR (freeDMR), IRC (ircDDB), DS (D-Star), C4 (C4FM) - then the
  hyphen is dropped, and only then the end is cut: `DB0BT-2EL`, `DB0ABC70EL`. An FM
  repeater in several networks gets one channel with the abbreviations joined: `DB0ABC-70ELAS`.
  So does a DMR repeater listed on several networks with the same color code:
  `DB0FHC-70BMDMR+` (the radio makes no difference between the two).
  FM-Funknetz is an FM network and goes onto the FM channel; only a DMR repeater whose
  radioid.net network field names it gets its own DMR channel "FN". WIRES-X is always C4FM,
  never FM: it goes onto the C4FM channel (`DB0ABC-70WIRES-X`), and a radio without C4FM
  gets no WIRES-X channel.
- Source entries no radio can use get no channel (log line): an analog entry on the 2 m
  APRS frequency (a digipeater), and an entry whose shift does not match the band plan when
  the same callsign has a matching entry sharing its output or input (a typo).
- A **zone** is a named list of channels the radio shows together; the channel knob steps
  through the current zone. One channel can be in several zones.
- A **scan list** is a list of channels the radio scans for activity. On AnyTone each channel
  has one "scan list" field, so a channel in two scan lists needs two channel entries.
  cpgen puts only FM channels into scan lists.
- **DMR roaming** (AnyTone, Hytera): a roaming zone is a group of DMR repeaters of one
  network; when the current repeater is no longer reachable, the radio switches to the
  strongest one of the group by itself - no GPS involved. cpgen builds roaming zones only
  from BrandMeister DMR repeaters, so the radio cannot roam into another network.
- **GPS roaming** (AnyTone "GPS Ranging"): a normal zone is switched on automatically when
  the radio's GPS position enters a circle around it. Despite the name it has nothing to do
  with DMR roaming.
- **Contacts, talkgroups, receive groups**: the DMR IDs the radio can call or show by name,
  and which talkgroups a channel listens to.
- **APRS**: position beacons on the band plan's APRS frequency (analog) or a DMR APRS
  talkgroup.

### Where the data comes from

| Data | Comes from |
| --- | --- |
| Repeaters (frequencies, tones, color codes, modes, location, status) | repeatermap.de, RepeaterBook, BrandMeister, radioid.net; national lists ÖVSV, USKA, DL3EL/DF6AX, SRAL, ukrepeater.net, przemienniki.net; worldwide lists HearHam, ircDDB, Open Repeater |
| Networks and online state of a repeater | EchoLink, FM-Funknetz, DF6AX network data, BrandMeister |
| Your own channels | manual repeaters and simplex channels in the configuration |
| Calling and APRS frequencies, repeater shifts | band plans per ITU region and country (shipped) |
| DOK/Distrikt zones and OV round-table frequencies | DARC DOK list with Ortsverband locators (shipped) |
| Frequencies allowed per country | [DARC CEPT country list](https://www.darc.de/der-club/referate/ausland/funken-im-ausland/cept-laenderliste/) (shipped, as of 2026-08-30) |
| License-free channels | PMR446, Freenet, LPD433 channel plans (shipped) |
| Business radio and marine channels | Germany: VVnömL (Bundesnetzagentur, April 2025) and the marine VHF channel plan (shipped) |
| Talkgroups of a repeater, heard stations | BrandMeister (static talkgroups, Last Heard history) |
| DMR IDs and names of contacts, your own DMR and NXDN ID | radioid.net |
| Coordinates of place names in geo-zones | geoapi.world |
| Terrain for the reachability calculation | Copernicus DEM GLO-30 elevation model (ESA/Copernicus, ~30 m grid), via AWS Open Data |

Details and API keys: see [Information Sources](#information-sources). Number of requests per
service: see [How cpgen uses the APIs](#how-cpgen-uses-the-apis-and-the-load-it-causes).

**Cache:** every source's data is stored on disk after the first download, so cpgen does not
download everything again on each run and does not put needless load on the sources - most
of them are run by volunteers. A source
is only contacted when its data is needed - by a generation, the channel preview,
the source comparison or the background precalculation (never for RepeaterBook: the
precalculation only reads its fresh cache), and only for the countries in use - and the
cached copy is missing or older than its maximum age. While the program is open, the
precalculation also fetches Last Heard, static talkgroups and contact names ahead of the
next generation, slowly and with pauses:

| Data | Maximum age |
| --- | --- |
| Repeater lists, static talkgroups, DMR IDs, place names | `max_cache_age_days` (General tab, default 30 days, at least 14) |
| RepeaterBook (its terms allow no lasting offline copy) | 30 days, then deleted |
| ircDDB (lists only what is active right now) | 24 hours |
| EchoLink, FM-Funknetz (online state changes quickly) | 4 hours |
| BrandMeister Last Heard | one query per repeater/talkgroup and day |
| Copernicus terrain tiles | never expire |

**Note:** with the default of 30 days, a repeater that is new, changed or QRT can take up
to 30 days to show up in your codeplug. If you know of such a change, refresh or clear that
country's cache in Tools → Cache Management before generating, or set a shorter
`max_cache_age_days`.

Each download is refreshed at a random point in the last 7 days before its maximum age
(a quarter of it for short ones), so countries fetched together do not all expire on the
same day - RepeaterBook in particular allows only a few countries per day.

If a refresh fails, cpgen keeps working with the older copy - an outdated list is better
than none - except RepeaterBook, whose copy is deleted after 30 days. Tools → Cache Management refreshes or clears a cache on request. A source that is
unreachable and has no cache yet is left out with a warning. Every generated codeplug contains a
`SOURCES.txt` naming the sources of its channels.

### How the data is checked and merged

1. **Clean each record**:
   - *Reversed offset sign*: a repeater's input is its output plus the offset (70 cm in
     Germany: -7.6 MHz). Some sources store the offset with the wrong sign, or with input and
     output swapped. Example: output 438.400 MHz with +7.6 MHz gives an input of 446.000 MHz -
     outside the 70 cm amateur band, so no repeater can listen there. cpgen only steps in when
     the listed input lies outside every amateur band *and* the reversed offset puts it inside
     (438.400 - 7.6 = 430.800 MHz). Then the higher of the two frequencies becomes the
     repeater output (what the radio receives), the lower one its input (what the radio
     transmits) - this fixes a wrong sign and a swapped pair alike. The source's own value
     stays visible in the source comparison as a "Medium" conflict. A pair that lies inside
     the band either way is left as listed; if sources disagree on its direction, step 3
     decides by majority.
   - Callsign text and tone burst remarks are separated, CTCSS values outside
     67.0-254.1 Hz are discarded, a missing input frequency is filled from the band plan only
     when the output lies in exactly one repeater range.
2. **Group records that describe the same channel**: by base callsign (a "-suffix" may
   differ) and output frequency proximity. A group never holds two records of the same
   source, so one source listing a 2 m and a 70 cm repeater under one callsign gives two
   channels. Sources that only know an output frequency (EchoLink, FM-Funknetz, the network
   part of DF6AX) join a group only at a tight tolerance and never create a channel of their
   own - they only add networks, online state and a missing tone.
3. **Decide each field**: frequencies and color code by majority of the sources, on a tie by
   the source ranked best for that field; an exactly swapped RX/TX pair by majority
   orientation; the input only from sources that list one (a listed input beats one filled
   from the band plan; with none at all the channel becomes simplex and the comparison shows
   it); the CTCSS tone by majority first. Status (active / QRT / planned) is a vote
   too: a repeater gets no channel when more sources report it QRT or planned than active; a
   dashboard seeing it online counts as active.
4. **Filter for the radio**: only bands and modes the selected radio supports (no D-Star on
   a DMR radio, no 23 cm on a 2 m/70 cm dual-bander, no 2 m on a UHF-only Hytera), then the
   codeplug's own band/mode/network filters.

The "Channels (Source Comparison)" tab shows every remaining disagreement; a click opens all
source records of a channel, each with a button to report a correction to that source.

**Please help keep the databases up to date.** cpgen resolves conflicts for your codeplug, but the
wrong entry stays in the source - for you next time and for everyone else using it. Check
the conflicts either after generating a codeplug (Tools → View Codeplugs, tab "Actions",
box "Source conflicts of this codeplug's channels") or in general in the "Channels (Source
Comparison)" tab. Where you **know for sure** what is right - you use the repeater, you are
its sysop, or the sysop's own page says so - click the conflict, then "Correct data" at the
source with the wrong entry. cpgen opens that source's correction page or a prepared email;
your name and email for it are set once in the "General" tab ("Own name (update mails)",
"Own email address (update mails)"). The report lists what cpgen found as the reason you
looked - that is no proof, so it asks how you checked it yourself. Do not report a guess: a
wrong correction does more harm than the conflict.

![A generated codeplug with its source conflicts: severity, sources and what they disagree on, for example a repeater BrandMeister knows but radioid.net does not](assets/readme/gui-codeplug-viewer.en.png)

Such errors show up on the map, too. In this country zone for Germany, two repeaters sit in
the English Channel, near Guernsey - no German repeater is there. That is a data error: a
source has wrong coordinates for them.

How to correct them:

1. Open the map of the codeplug (its tab in "Codeplugs", "🛰️ Calculate Channels"; or Tools →
   View Codeplugs → "Preview map") and zoom to the point.
2. Click the point. The window "Channel `<callsign>` - all sources" opens with this channel's
   record at every source; the source with the wrong position is marked (conflict "location
   ... lies ... km outside Germany"). The same window opens with a right-click on a channel
   in the zone table beside the map, or in a codeplug's channel file → "All sources /
   correct data…".
3. Find the real location yourself - the sysop's or the repeater operator's page, the
   regional repeater list, your own knowledge of the site. cpgen's finding is only the reason
   to look, not proof.
4. Click "Correct data" under the source with the wrong entry. cpgen opens that source's
   correction page or a prepared email, and puts a report text on the clipboard; for
   przemienniki.net it opens the pre-filled change form in your GUI language. Fill in how you
   checked it, and send.
   Don't know the right data yourself? "Report by e-mail" at the bottom of the window opens a
   mail draft (German or English, no recipient) with the whole comparison and every source's
   correction link - e.g. to the repeater's operator, asking them to correct the entries or
   to send you the right data. RepeaterBook's values are left out (its terms of use), only
   its entry is linked, with a request to check it there too. For an HTML mail with a table and
   clickable links, select everything in the draft and paste (Ctrl+A, Ctrl+V): the HTML
   version is on the clipboard.
5. Once the source has fixed it, refresh its data (Tools → 🗄️ Cache Management) and calculate
   again: the point moves to the right place.

cpgen also finds such points by itself: a source position more than 30 km outside the
repeater's own country is a "medium" conflict ("location ... lies ... km outside ...", type
"Locator"), blamed on that source. Islands count as land - Helgoland, Rügen, the Frisian
Islands, Shetland or the Croatian islands are inside. The borders come from Natural Earth
1:10m (public domain), downloaded once (about 13 MB) into the cache; without them the check
is skipped. A position cpgen estimated itself from a place name is not checked. Please help fix such errors in the
sources.

![Map of a country zone for Germany: the repeaters cover the country, but two points lie in the English Channel near Guernsey - wrong coordinates in a source](assets/readme/data-error-channel.png)

### What the radios implement

Numbers are per radio; "–" means the radio has no such function. Where no vendor
specification exists, the limit was confirmed by the project owner or live in the CPS (see
the model definitions in `python/anytone.py`, `opengd77.py`, `hytera.py`, `vgc.py`,
`radiofoundry.py`). The [RadioFoundry](https://radiofoundry.org) limits are the firmware's own, the same on every radio
(`core/codeplug/codeplug.h` in its source code); the radio list follows its README, unfinished
ports included (marked).

| | AnyTone | [OpenGD77](https://www.opengd77.com) firmware | Hytera | VGC | [RadioFoundry](https://radiofoundry.org) firmware |
| --- | --- | --- | --- | --- | --- |
| Models | AT-D868UV, AT-D878UV (Plus, II, II Plus), AT-D890UV, AT-D168UV, AT-D578UV (Plus, III, III Pro) | GD77, GD77s, DM1801, RD5R, MD9600/RT90, MD-UV380/RT3S (also GPS), DM-1701/RT-84, MD-2017/RT-82 | PD755, PD785, PD985 (VHF or UHF) | VR-N76 | DM-32UV, DM-1701/RT84, DM-1801 Pro, DB25-D PRO/CDR-300UV, MD-380/MD-390/RT3 (UHF or VHF image), MD-UV380/MD-UV390/RT3S, MD-9600/RT90, AT-D578UV (partly tested), RT10; unfinished: GD-88, DM-36 (in development); AT-D878UV, GD-77/GD-77S/RD-5R, AT-D890UV, AT-D168UV, MD-2017 (port in progress); DB40-D, AT-D868UV, DMR-6X2 (planned) |
| Bands / modes | 2 m, 70 cm / FM, DMR | 2 m, 70 cm / FM, DMR | 2 m **or** 70 cm (one per variant) / FM, DMR | 2 m, 70 cm / FM only | 2 m, 70 cm (MD-380: one of them; RT10: 33 cm only) / FM, DMR, C4FM, P25, NXDN (all but FM can be switched per codeplug; P25 and NXDN are off by default) |
| Channels | 4000 | 1024 | 1024 | 186 (6 × 31) | 1024 |
| Zones × channels per zone | 250 × 250 | 68 × 80 (GD77s: 16 per zone) | 64 × 256 | 6 × 31 (+ fixed APRS slot) | 68 × 80 (RT10: 16 per zone, 16-position knob) |
| Contacts | 10000 | 1024 | 1024 | – | 1024 (RX group lists: 76 × 32) |
| Name length | 16 | 16 | 16 | 10 | 16 |
| Scan lists | 250 × 50 channels (868: 32, 890: 100; 890 currently off) | – | 32 × 31 channels | – | – (the radio scans a zone) |
| DMR roaming | separate roaming zones: 64 zones × 64 channels, 250 roaming channels | – | roaming on normal zones (Roam List), 31 channels each, no simplex repeaters | – | roaming on normal zones, up to 16 sites (BrandMeister channels) each; set by cpgen's own transfer |
| GPS roaming | 32 zones | – | – | – | – |
| Transmit power levels (one per codeplug, default the highest; automatic per repeater for a fixed station, not on the VR-N76) | Low, Mid, High, Turbo | P1, P3, P6, P9 | Low, High | Low, Medium, High | P1, P3, P6, P9 (MD-9600 without P3; RT10: P1, P9) |
| APRS | analog and DMR | analog | DMR | analog (identity, path, channel set over Bluetooth) | analog (not MD-380) |
| Satellites | AT-D890UV, AT-D168UV: 25 (not installed by cpgen yet); others – | 25 (GD77s –), installed by cpgen on the STM32 radios | – | – | 10 (AT-D578UV, RT10 –), installed by cpgen |
| Transmit ranges of the radio | – | – | – | – | yes, from the board source (e.g. 136-174/400-480 MHz, DM-1801 Pro 400-470): TX outside becomes RX only |
| Business radio conformity (EU DoC) | no (EU: amateur use only, TX 144-146/430-440 MHz) | no (open firmware) | yes (professional radio; assumed, owner decision) | unknown (no DoC found) | no (open firmware) |
| Firmware update check | – | yes: version read (STM32 radios), download of firmware and donor file for the CPS loader | – | – | yes (radios with a release build): version read, web flasher's Update |
| Output | AnyTone CPS CSV + LST, CPSProgrammer CSV, qdmr (not 890) | [OpenGD77](https://www.opengd77.com) CPS CSV, CPSProgrammer CSV, qdmr; transfer by USB (RT3S, MD-9600, DM-1701, MD-2017, GD-77, DM-1801, RD-5R) | CPSProgrammer CSV, CPS automation (Windows) | CPSProgrammer CSV, Bluetooth transfer | qdmr YAML for the [RadioFoundry](https://radiofoundry.org) Codeplug Editor, transfer by USB, programming cable or network (IP) |

### Satellites: the radio needs the time and its position

A radio computes the passes itself, from the orbit data cpgen installs, the time (UTC) and
its own position. Without the time or the position its satellite screen stays empty, even
with fresh orbit data.

- **Time.** On [OpenGD77](https://www.opengd77.com) radios cpgen sets the clock with every satellite install, and again
  after the radio's restart. The GD-77 family keeps the time only while the radio is on:
  after a power-off install again or set it under Radio info > Time clock. A [RadioFoundry](https://radiofoundry.org)
  radio takes the time from its GPS.
- **Position.** A radio with GPS takes it from there. Without GPS (or without a fix, e.g.
  indoors) set a fixed position in the codeplug's "Satellites" tab (latitude, longitude and
  altitude, as fields or on a map; a click on the map fills the altitude from the Copernicus
  terrain model). A [RadioFoundry](https://radiofoundry.org) radio gets latitude and longitude with the satellite
  install; enter the altitude once on the radio under Settings > Location > Fixed position,
  without it the radio computes no passes. [OpenGD77](https://www.opengd77.com) has no command for the position: enter
  it under Radio info > Location; cpgen shows the values. For a radio without GPS it is
  required before an install.
- **[RadioFoundry](https://radiofoundry.org) and the time.** [RadioFoundry](https://radiofoundry.org) has no clock command and the GD-88 no clock
  of its own: it takes UTC from its GPS only, so its passes need a GPS fix now and then.

### Standard key assignment

When cpgen transfers a codeplug by cable or Bluetooth, it also sets these keys, where the radio allows it:

| Key | Short press | Long press |
| --- | --- | --- |
| Key below PTT | Switch A/B | Dual watch on/off |
| Other side key | 1750 Hz tone burst while held, FM only | – |
| Top key | Monitor on/off (DMR: all talkgroups, both timeslots) | Start/stop scan |

The tone burst key transmits by itself, without PTT; a tap sends for one second. [RadioFoundry](https://radiofoundry.org)
has no "PTT plus key" function, so the burst sits on the other side key, and its DMR monitor
has two states only (off, or both timeslots).

| Radio | Implemented |
| --- | --- |
| [RadioFoundry](https://radiofoundry.org): GD-88 | yes: SK2 below PTT, SK1 above it, SOS on top |
| [RadioFoundry](https://radiofoundry.org): DM-1801 Pro | yes: SK2 (lower side key) as the key below PTT, SK1 (upper) burst, SOS on top |
| [RadioFoundry](https://radiofoundry.org): DM-1701/RT84 | yes: SK2 below PTT, SK1 above it; no top key, so SK3 (lowest) takes its functions |
| [RadioFoundry](https://radiofoundry.org): MD-UV380/MD-UV390/RT3S | yes, without a top key: SK2 below PTT, SK1 above it. Monitor: `*`, `5`; scan from the menu |
| [RadioFoundry](https://radiofoundry.org): DM-32UV, DM-36 | yes, without a top key: SK1 below PTT, SK2 below that. Monitor: `*`, `5`; scan from the menu |
| [RadioFoundry](https://radiofoundry.org): MD-380/MD-390/RT3 | in part: SK2 A/B and dual watch, SK1 monitor and scan. The firmware can't send a tone burst on this radio |
| [RadioFoundry](https://radiofoundry.org): mobiles, RT10 | no: PTT is on the microphone; the RT10 has no dual watch |
| [OpenGD77](https://www.opengd77.com) | no: the firmware's keys are fixed. PTT together with SK2 sends 1750 Hz on FM anyway (MD-9600: PTT with the A/B key) |
| AnyTone | no: the CPS's CSV files don't contain the keys. Set them in the CPS |
| VGC VR-N76 | yes, by Bluetooth: upper side key (P1) switches A/B, long dual channel; lower side key (P2) switches channel/VFO, long 1750 Hz tone burst. No monitor and no scan; the double press keeps its function |
| Hytera | no: cpgen has no way to set the keys yet |

The transfer replaces what was set for these keys on the radio; the backup made before holds
the old assignment. To keep your own keys, clear "Set the standard key assignment on
transfer" in the codeplug's settings (`default_keys: false`). Setting the keys has not been
tried on a real radio yet.

### How zones are built from the data

cpgen builds several independent kinds of zone from the same channel pool. A marker in
front of the name shows the kind on the radio:

| Marker | Zone | Built from | Example (AnyTone, 16 characters) |
| --- | --- | --- | --- |
| `#` | Country/prefix zones | All repeaters of a configured country, sorted by callsign and cut into zones that fit the radio (optionally split by mode or network). The name gives the country prefix, the split key and the callsign range. | `#DL DB0A-DB0F`, `#OE OE1X-OE3X`, `#DL FM DM0A-DO0X` |
| `+` | Geo-zones | Repeaters inside an area: a circle around one place, an outline enclosing several places (`area`), or a corridor along a route of waypoints (`waypoints`) - see below. Optional own band/mode/network filter. | `+BAYREUTH`, `+ROUTE A9 2` (piece 2 of a split route), `+ALPEN DL` (country part) |
| `-` | DOK/Distrikt zones | The area of a German DARC Ortsverband, as the place where you are: every place belongs to the nearest Ortsverband (Voronoi cell, Germany only); the repeaters inside plus those reachable from somewhere in it. A Distrikt zone joins the areas of its Ortsverbände. Plus the OV round-table frequency - see below. | `-B01BAMBERG`, `-DISTRIKT-B` |
| `*` | Hotspot zones | Your BrandMeister hotspots, by callsign; the zone name is your own. | `*HOME` |
| `_` | License-free zones | PMR446, Freenet, LPD433 - fixed channel plans, **listen only** by default: the radio cannot transmit on them (see below). | `_PMR446`, `_FREENET` |
| `/` | Business radio zone | Opt-in (expert mode): the business radio and marine channels you switch on - receive only unless you allow transmitting; never in a scan list (see below). | `/BETRIEBSFUNK` |
| `.` | CALL/APRS zone | Calling and APRS frequencies of the band plan of your callsign's country; also the calling-channel half of a zone whose content is "Repeaters and calls/OV separate (2 zones)". | `.CALL APRS`, `.+BAYREUTH` |
| `!` | Manual channels | Optional: all your own channels from the configuration in one zone. | `!MANUELLE KANALE` |

Two more markers do not stand for a zone of their own; they change the name of a zone above:

- `$` in front: the zone is also a scan list - e.g. `$+BAYREUTH`.
- `~` inside the name: the name was shortened in the middle to fit the radio - e.g.
  `+NUERNBE~ALZBURG` from `+Nuernberg-Muenchen-Salzburg`, or `#DL DMR~0A-DB0K` from
  `#DL DMR DB0A-DB0K`.

**License-free channels are listen only by default.** Each of PMR446, Freenet and LPD433
has "ⓘ" with the key points of its general assignment and a link to the Bundesnetzagentur,
and a box "Allow transmitting (forbidden in Germany)". It asks before it switches on, and the
channels then transmit at the highest level that stays allowed with a 40 cm rubber whip antenna
(PMR446 500 mW, LPD433 10 mW), else at the radio's lowest - for LPD433 that is still too much on
every radio whose levels are known ([details](FEATURES.md)). In Germany the general assignments cover
only radios approved for that service - an amateur radio is not - so transmitting with it is
forbidden there. This is not legal advice.

**Business radio (Germany) is opt-in.** In expert mode, "General" > "Enable business radio
(not amateur radio)" asks first and then shows the "Business radio" tabs (global and per
codeplug): every known frequency of the Bundesnetzagentur's VVnömL for shared use (small
handheld nets, digital nets, cranes, property radio, demonstration) and the marine VHF
channels, each off until you tick it, plus your own channels. Use cases: listening to the
frequencies a rally organizer publishes for spectators; a company's or club's own net with
its own assignment and approved radios; event helpers on the organizer's radios. Transmitting
needs your own frequency assignment and a radio declared for business radio - an amateur
radio is not. Ticking "Transmit" warns, more strongly for a radio cpgen knows is not
declared; cpgen then sets the highest power level that keeps the allowed radiated power, else
the lowest, and names the maximum. Business radio channels never go into a scan list. Details: [FEATURES.md](FEATURES.md#business-radio-the-legal-frame).
This is not legal advice.

**Marine VHF is not license-free.** Transmitting needs a marine radio operator certificate
(in Germany SRC for the sea, UBI for inland waterways) and a licensed ship station. A ham
radio may not transmit there, so cpgen offers the marine channels in the business radio
list, receive only (an older configuration's marine zone moves there by itself). Listening is limited too: in Germany § 5 TDDDG allows
receiving only messages meant for you, the general public or an unspecified group of people -
e.g. calls to all stations, weather and safety reports. Do not deliberately listen to
conversations between particular stations, and never pass on what you heard from them.
Other countries have their own rules; this is not legal advice.

Geo-, DOK- and Distrikt zones also get the calling frequencies. For each of them you choose
the **content**: repeaters and calling/OV channels in one zone, in two zones, or only one of
the two. Each zone can additionally be a **DMR roaming zone**, a **GPS roaming zone** and/or
a **scan list**, chosen per zone - see [Scanning and roaming on the radio](#scanning-and-roaming-on-the-radio).

**Coverage outside the zone border**: a repeater just outside a geo-zone can still be the
best one inside it (a mountain-top site 60 km away). With "Radio coverage outside zone
boundaries" on, cpgen checks every repeater within 350 km with a terrain-aware propagation
model (see [Radio Horizon](FEATURES.md#radio-horizon)) and adds those that reach enough of the zone in
both directions with the configured minimum quality.

#### Geo-zones: area or waypoints

A geo-zone is a list of points - a place ("City, Country") or coordinates ("lat, lon") -
plus a radius in km. Examples of points: `Bayreuth, Germany`, `Innsbruck, Austria`,
`49.9456, 11.5713` (latitude, longitude in degrees, north and east positive). Places and
coordinates can be mixed in one list, e.g. a route `Hamburg, Germany` → `Kiel, Germany` →
`55.6761, 12.5683` (Copenhagen). The mode decides the shape drawn around them:

![The geo-zone dialog: name, mode, radius and points on the left, the zone with the repeaters it finds on the map](assets/readme/gui-geo-zone-dialog.en.png)

| Mode | Shape | Good for |
| --- | --- | --- |
| `area`, one point | A circle of the radius around the point. | Home, a holiday place. |
| `area`, several points | One outline around the circles of all points (convex hull) - a single region that also covers the space between the points. | A region: a county, a group of valleys. |
| `waypoints`, two or more points | A corridor of the radius along each leg from point to point. A repeater belongs to the zone if any leg reaches it; land far beside the route is not included. | A route: a drive, a tour. |

![The same three points as a circle (one point, area or waypoints alike), an outline around all points (area, several points) and a corridor along the legs (waypoints)](assets/readme/geo-shapes.en.png)

`waypoints` with only one point is a circle, like `area` with one point. Each geo-zone can
also have its own band/mode/network filter; the codeplug-wide filters always apply first.

**Fixed station.** For a radio that always stays at one place, tick "Fixed station: fill the
zone up to the radio's limit" in a geo-zone with one point (the wizard does it for you). The
nearest repeaters go into the zone, nearest first, until it holds as many channels as the radio
allows per zone; the radius (300 km from the wizard) is only the outermost limit. No repeaters are
added by radio coverage, and only the frequency rules of the country the point lies in count.
Repeaters of a neighbouring country come in only if that country is in the zones' country list.

**Setting waypoints.** Each leg is a straight line, not the road. Put a point where the road
turns, so that each straight leg stays well inside the radius of the road - at motorway
junctions, not at every town. A few points too many do no harm; one too few lets a leg cut
across country while the road runs 30 km beside it. The **radius** is how far beside the road
a repeater may stand: about 20-30 km - what a mobile radio reaches on 2 m/70 cm. A larger radius
only brings more repeaters you will hardly reach, and the route is then cut into more
pieces. Repeaters farther out that you can still reach from the road - on a mountain, say -
the coverage check adds by itself.

Example Bayreuth → Karlsruhe (A9, A6, A5, about 290 km), radius 25 km:

| Point | Why |
| --- | --- |
| `Bayreuth, Germany` | Start. |
| `Nürnberg, Germany` | A9 meets A6; the road turns west. |
| `Heilbronn, Germany` | The A6 bends from west towards north-west. |
| `49.30, 8.66` | Walldorf junction, A6 meets A5 - coordinates, because there is more than one Walldorf. Without this point the leg Heilbronn → Karlsruhe would run straight via Bretten, about 25 km south of the road. |
| `Karlsruhe, Germany` | Destination. |

On an AnyTone the route usually stays one zone; on a radio with small zones cpgen cuts it
into pieces along the way (`+BT-KA 1`, `+BT-KA 2`, ...).

![Bayreuth to Karlsruhe: without a point at Walldorf the last leg cuts across country and repeaters along the motorway fall outside; with it the corridor follows the road](assets/readme/waypoints-placement.en.png)

#### DOK and Distrikt zones

For the German DARC Ortsverbände (tab "DOK zones (Voronoi)"; pick them in a list or by
clicking cells on the map).

![The DOK map: one cell per Ortsverband; a click selects it, a right-click adds roaming or a scan list](assets/readme/gui-dok-map.en.png)

**Why?** Field day, emergency-communication exercise, blackout or a real emergency: when
every radio amateur of your club has the same OV zone with all repeaters of the area in the
codeplug, everybody can talk on the programmed channels at once - nobody has to look up or
program a frequency first.

An OV zone is built like a geo-zone: you say **where you are** - "in the area of my
Ortsverband" - and cpgen works out which repeaters you reach from there. Only, an
Ortsverband has no official area; the DOK list only names its town. So cpgen draws one:
**every place belongs to the Ortsverband whose town is nearest.** Like every house
belonging to its nearest fire station, the map of Germany falls into areas, one per
Ortsverband. Where two areas meet, you are exactly as far from the one Ortsverband as from
the other - the border runs halfway between them. Such areas are called **Voronoi cells**
after the mathematician who described them; that is the whole trick.

The area is the place where you are - your radio, not the repeater:

- **A repeater inside the area** is always in the zone.
- **A repeater outside it** comes in if you reach it from somewhere in the area - the same
  coverage check as for a geo-zone (terrain, both directions). From abroad only if its input
  frequency is legal in Germany. "Apply to DOK zones" / "Apply to Distrikt zones" in the
  Radio Horizon settings switches this off; then the zone holds only the repeaters inside.
- Plus the Ortsverband's round-table frequency, if the DOK list knows it.
- **A Distrikt zone** (`-DISTRIKT-B`) puts the areas of all its Ortsverbände together into
  one area, so its border follows exactly the OV borders.

**Including neighbouring DOKs.** "Include neighbouring DOKs, degree" (in the DOK zone editor
and in the DOK map) applies to every DOK zone: with degree 1 a DOK zone is the Ortsverband
together with every Ortsverband whose area borders it; with degree 2 also their neighbours,
and so on. The zone keeps its name (`-P11STUTTGART`), holds the repeaters and round-table
frequencies of all these areas, and the coverage check uses their joined area. The default
is degree 1 (direct neighbours); off (0) is the Ortsverband alone. On the DOK map, a cell a zone takes in as a neighbour is shown in that
zone's colour, lighter and with a dashed border; a cell that is selected itself stays in its
normal colour even if it is also another zone's neighbour. cpgen works out these
neighbourhoods once from the DOK list and ships them (`data/dok-neighbors.json`).

Under the DOK and Distrikt maps, "Channels per zone" lists every OV/Distrikt zone with its
channel count against the radio's limit (red past it, "(cut)" when cpgen had to cut it).
After a click the preview is recalculated in the background; until then the line reads
"calculating…".

When are two areas neighbours? When they share a border, or when they come within 1 km of
each other without touching. An island Ortsverband counts its nearest area across the water.

The second rule needs a word, because it is not what it looks like. On the map, B01 Fürth and
B16 Neustadt an der Aisch seem to touch at a corner. They do not: between their two corners
runs a 0.65 km border between B02 Ansbach and B40 Herzogenaurach, so B01 and B16 are 0.65 km
apart and share no border at all. At the map's scale (areas 10-30 km across) that gap is
invisible and reads as a shared corner - that is why such pairs count as neighbours.

A real shared corner adds nothing: in these maps every corner joins three areas, and each
two of them already share a border. Only near-misses like Fürth/B16 are added - 125 pairs in
Germany, on average 6.1 instead of 5.9 neighbours per Ortsverband.

![Left: Ortsverband E and its six neighbours as seven separate zones - seven zone slots, 59 channel entries, because repeaters near the borders are in several zones. Right: one zone "E + neighbours", degree 1 - one zone slot, 36 channel entries, each repeater once](assets/readme/dok-neighbours.en.png)

What it does in the radio: on the left you would have selected E and its six neighbours one by
one - the radio gets seven zones, one per Ortsverband, and a repeater near a border is in two
or three of them. On the right you selected only E with degree 1 - the radio gets one zone
with every repeater of the seven areas, each once. Switching zones while driving through the
area is not needed: everything is in one zone.

Why one wider zone rather than a zone for every neighbour? Every zone takes a zone slot in
the radio, and neighbouring zones repeat the repeaters they share - many single zones often
do not fit. One wider zone takes one slot; it is still limited to the radio's channels per
zone, so choose a smaller degree if it gets too big. The new-configuration wizard asks for
the degree right after the home Ortsverband (for a mobile or handheld radio), lists the Ortsverbände it adds and shows the
zone's area on a map.

What follows from the areas:

- Where Ortsverbände are close together (a city), the areas are small; in the countryside
  they are large.
- The areas are drawn with all Ortsverbände on the map, also those you did not select. Your
  OV's area stays the same size whether you pick one OV or all of them.
- The areas end at the German border, because Ortsverbände are German.

**Why this way?** "Where I usually am" is, for many, the area of their Ortsverband: around
its town, up to where the next Ortsverband is closer. A circle around every Ortsverband
would not describe that: what radius? In a city the circles would overlap, in the
countryside gaps would remain. The nearest-town rule needs nothing but the one place per
Ortsverband that the list has, covers all of Germany without gaps or overlaps, needs no
invented number and gives the same result for everyone.

**How do you come up with it?** From the question itself: "In which Ortsverband's area am
I?" - in the area of the Ortsverband whose town is nearest. Ask that for every spot on the map,
and the areas appear by themselves. The idea is old and everyday: your mobile phone uses the
nearest mast, an emergency call goes to the nearest station.

![The area of an Ortsverband: every place belongs to the nearest OV centre; repeaters inside are in the zone, outside ones reachable from somewhere in the area are added; a Distrikt zone puts the areas of its Ortsverbände together](assets/readme/dok-voronoi.en.png)

**Where the centres come from.** The DOK list ([Built-in data](#built-in-data)) holds a
6-character Maidenhead locator for every Ortsverband; cpgen uses the centre of that locator
square (about 6 × 4.6 km). The locators were determined once, when the list was compiled,
from the Ortsverband's name: matched against a place and postcode directory of Germany
(GeoNames, CC BY 4.0), limited to the federal states of the Distrikt; the position is the
mean of that place's postcode points. An Ortsverband named after a county gets the middle of
the county, one of a city district a chosen postcode there. Nothing is guessed: an
Ortsverband with no place in its name gets the middle of its Distrikt and is marked for
checking. Where the name is a town or a city district that GeoNames knows near that square,
the centre is that place's own point instead (725 of 982 Ortsverbände) - the square alone
put neighbouring towns such as Mannheim (A10) and Ludwigshafen (K06) onto the same spot.
Twin-town names ("Kamen-Unna") get the middle of both towns; a name with a compass suffix
("Bochum-Ost") keeps its square, which was set off the town centre on purpose. So the centre
is the Ortsverband's town - not its club station or where its members live. A centre in the
wrong place moves the borders: report it like a wrong frequency, as an issue (see
[Reporting problems](#reporting-problems)).

Some Ortsverbände still share one point (several OVs of one city, such as the five in
Dresden), and some have no area at all - online, school, university and interest-group OVs
(17, marked in the list). Both share the area of a local Ortsverband instead of cutting
their own out of it: the same area, the same repeaters. On the DOK map such an area names
all its DOKs, and a click asks which one you mean.

#### Hotspot zones

A hotspot zone (`*`) holds personal hotspots - your own and, if you want, other people's.
Only **BrandMeister DMR hotspots** are found: a device registered at BrandMeister under
the callsign as "MMDVM Host" and connected within the last 24 hours. Its channel is DMR on
BrandMeister, with the frequency and color code BrandMeister reports.

- **Own hotspots**: with no hotspot zone configured, every codeplug gets the zone "My
  Hotspots" with its own callsign (`*MY HOTSPOTS`). Every one of your hotspots that is
  online then gets a channel there - nothing to enter.
- **Other people's hotspots**: tab "Zones" (global or the codeplug's), "Hotspot zones",
  "+ New Hotspot Zone": a name and the callsigns. Once you configure a hotspot zone, the
  automatic "My Hotspots" is gone - add your own callsign to one of your zones if you
  still want it.
- A hotspot that is not online at generation time gets no channel; a zone with none left
  is skipped with a warning.
- Hotspots never go into country or DOK zones. A hotspot whose position BrandMeister knows
  also lands in every GEO zone it lies in.
- A radio without DMR (VR-N76) gets no hotspot zones. A hotspot zone too big for the radio
  is not cut: generation stops and names it.
- **Other networks are not looked up**: a DMR hotspot on DMR+ or TGIF, an FM hotspot or a
  C4FM/WIRES-X hotspot has no list cpgen could read. Enter it as a
  [manual channel](#what-you-add-by-hand) (mode FM, DMR or C4FM; a C4FM channel appears
  only on a radio with C4FM, such as [RadioFoundry](https://radiofoundry.org)). WIRES-X nodes RepeaterBook lists are repeaters, not hotspots: they get a
  C4FM channel with the label WX on a radio with C4FM, and on any other radio only their
  FM channel (without WX), if they have FM.

#### When a zone is too big for the radio

A radio holds only so many channels per zone (AnyTone 250, Hytera 256, [OpenGD77](https://www.opengd77.com) 80, GD77s 16,
VR-N76 31), on every radio cpgen supports. cpgen fits each zone type in its own way,
because each type means something different. A zone that is still too big after that is
never cut off silently: generation stops and names the zone and what to change.

Geo, DOK and Distrikt zones that are full are cut by the zone setting "Cut full zones by":

- **Coverage share** (default): the repeaters the fewest of the zone's hexagons reach go
  first, then those with the lower mean quality, then the farthest. Needs Radio Horizon;
  without it, the cut goes by distance.
- **Distance**: the farthest repeaters go first.

Calling and OV channels always stay. The log and the map note say how many repeaters went,
and the zone's tooltip under "Zones in the codeplug" names the dropped channels.

- **Country/prefix zones** are only an index, so cpgen cuts them freely. The channels are
  sorted by callsign and cut into zones of about equal size - roughly √n zones of √n
  channels, e.g. 400 channels into 20 zones of 20 - instead of full zones plus one tiny
  rest. A callsign prefix (`DB0A`) is never split; if one prefix alone is too big, one more
  letter is used (`DB0AA`, `DB0AB`, ...). Settings (tab "Zones"):
  - "Max. channels per zone" makes the zones smaller than the radio allows - shorter zones are
    quicker to step through.
  - "Min. channels before splitting" keeps a small country in one zone instead of
    several tiny ones.
  - "Additionally split zones by" `mode` or `network` first separates FM from DMR (or
    one network from another), then cuts each part.

  If that gives more zones than the radio holds, the zone size is raised up to the radio's
  limit.
- **DOK zones** are never split: a DOK zone is the OV with its neighbours, and stays one
  zone. A full one is cut as above; distance is measured from the site of the zone's own OV.
- **Distrikt zones** that are too big are halved along their longer side: north/south for
  a tall Distrikt (Baden, Hessen), west/east for a wide one (Sachsen,
  Mecklenburg-Vorpommern) - `-DISTRIKT-P N`, `-DISTRIKT-P S`. The cut splits the channels
  evenly. If a half is still too big, the Distrikt is quartered along its diagonals into
  north, east, south and west. Only if quarters are still too big is it split by mode, then
  by mode and network. Each piece has its own outline on the map and its own GPS Roaming
  area. The compass letters follow the language set in cpgen when the codeplug is
  generated: N/E/S/W in English, N/O/S/W in German (a language whose letters would be
  ambiguous uses the English ones). The command line uses the language last set in the
  program, too. A piece that is still too big is cut like a DOK zone; distance is measured
  from the mean of the Distrikt's OV sites.
- **A route (`waypoints`)** is split along its path into 2, 3, ... up to 12 pieces of equal
  length until each piece fits: `+A7 1`, `+A7 2`, ... The pieces follow the route in driving
  order, so you switch to the next zone as you go. If more pieces stop helping (all
  repeaters sit close together), the radius is reduced in 5 km steps instead, and the
  new radius is written back into the configuration. With "Coverage share", a piece that
  is still too full is cut. Repeaters added from outside the
  border (coverage check) count too, and each goes to the piece whose part of the route
  passes nearest. Examples:
  - A route of 800 km with 120 channels, on an AnyTone (250 per zone): fits, stays one zone `+A7`.
  - A route of 800 km with 600 channels on an AnyTone: 2 pieces of 400 km - the larger still
    has 340 channels; 3 pieces of 267 km - 262; 4 of 200 km - the largest has 205, all fit:
    `+A7 1` ... `+A7 4`. On a Hytera (256 per zone) the same: 262 is too many there as well.
    The pieces are equally long, not equally full - one through a city holds more channels
    than one through the countryside, and the fullest piece decides.
  - A route that runs through one dense city on most of its pieces: from some count on,
    one more piece no longer makes the fullest piece smaller, splitting stops, and the
    radius shrinks instead.

  ![An 800 km route with 600 channels on an AnyTone: 1 to 3 equal pieces are still too big, 4 pieces of 200 km fit](assets/readme/route-split.en.png)

- **A circle (one point)** keeps its radius: it exists for one place, and a smaller radius
  could drop exactly the repeater it was built around. With "Coverage share" a full circle
  is cut as above. With "Distance" and "Sort channels by distance to this point" on, the
  farthest channels are dropped until the zone fits; with "Distance" and without that
  option, generation stops with a message. So pick a generous radius (e.g. 200 km): the
  zone then fills up with the best repeaters until it is full, in a dense area as well as
  in an empty one.

  ![A 200 km circle sorted by distance: in a dense region the zone is full at 30 km, in a sparse one at 165 km](assets/readme/circle-distance-sort.en.png)

- **An `area` with several points** is cut with "Coverage share". With "Distance" it is not
  changed; generation stops with the device-limit message. Reduce the radius or the points,
  or add a band/mode filter.
- **Hotspot zones** (`*`), **license-free zones** (`_`, e.g. LPD433 with 69 channels on a
  GD77s with 16) and the **business radio zone** (`/`) are never split or cut: generation
  stops and names the zone. The CALL/APRS zone (`.`) has at most four channels.
- **Several countries**: see "Zones across borders" below.
- **Content "Repeaters and calls/OV separate (2 zones)"** moves the calling/OV channels into
  their own zone, which frees room in the repeater zone. It is the default on the VR-N76,
  whose zones hold only 31 channels.
- **Roaming zones** have their own, smaller limit on the **number of channels per roaming
  zone** - the repeaters the radio may roam between: AnyTone 64, Hytera 31 (a normal zone
  holds 250 and 256). On AnyTone all roaming zones together also share at most 250 roaming
  channels. A route's roaming zone is split along the route as well; a circle, OV or
  Distrikt zone keeps the repeaters "Cut full zones by" prefers, like the zone itself. With
  "Distance", a circle needs "Sort channels by distance to this point"; without it,
  generation stops. The zone itself keeps all its channels; only fewer of them roam. Business radio channels
  never go into a roaming list, just as they never go into a scan list.

  **Roaming channel names on AnyTone** are frequency and color code, not a callsign:
  `R439,0000-7,6-1` is output 439.0000 MHz, input 7.6 MHz below, color code 1. AnyTone keeps
  roaming channels in a separate list, and a roaming channel is only a frequency and color
  code. cpgen therefore enters each combination only once, even if several repeaters share
  it (in different regions) - with at most 250 roaming channels per radio, one entry per
  repeater would run out quickly. A callsign would then be wrong for all but one of them.
  The flip side: after the radio has roamed, the display shows only this name, so you do not
  see which repeater on that frequency you reached. Where it matters, switch to the normal
  zone - its channels carry the callsign. On Hytera, a roam list refers to the normal
  channels, so the callsign stays visible there.

  A real example (BrandMeister device list, 22 Dec 2026): ten German repeaters send on
  439.9500 MHz with input 9.4 MHz below and color code 1 - from Lübeck to Sonthofen. On the
  AnyTone they are all the one roaming channel `R439,9500-9,4-1`. Two of them, DO0NMD
  (Neumagen-Dhron) and DO0PD (Wittlich), stand only 14 km apart: roaming along the Moselle,
  the display does not tell you which of the two you reached.

  ![Ten German BrandMeister repeaters on 439.9500 MHz, color code 1, become one AnyTone roaming channel; DO0NMD and DO0PD are only 14 km apart, and after roaming the display shows only R439,9500-9,4-1](assets/readme/roaming-shared-channel.en.png)

#### Zones across borders

Abroad you transmit under the host country's rules (CEPT licence), and they differ, most
of all on 70 cm. cpgen does not know in which country you press the PTT - but you do: you
pick the zone that fits the country you are in. And when you build a zone, you tell cpgen
where you will be (the ground rule "say where you are"). So cpgen checks each repeater's
**input frequency** - the frequency your radio transmits on - against the
[CEPT country list](#built-in-data) of **the countries where you stand when you use the zone**,
and leaves the repeater out of that zone where it would be illegal (with a warning in the
log naming the repeater and the country). The country the repeater itself is in does not
decide; where you are does.

| Zone type | Where you stand | Checked against |
| --- | --- | --- |
| Country/prefix zone (`#DL ...`, `#OZ ...`) | In that country - abroad you switch to that country's zones. | Nothing is checked: the zone holds only that country's own repeaters, whose input frequencies are legal there. Whether you may use them from a place outside that country - near the border, say - every operator decides for themselves; for country zones cpgen gives no help with that. |
| DOK/Distrikt zone | In Germany (DARC Ortsverbände). | Germany. The zone's own repeaters are German; a foreign repeater the coverage check adds from across the border must have an input frequency legal in Germany. |
| Geo-zone, circle or `area` | Anywhere in the area. | Every country the area lies in. An area that reaches over a border (a circle around Flensburg reaching into Denmark) keeps only repeaters whose input frequency is legal in both countries. A repeater the coverage check adds from outside does not bring its country in - you do not stand there. |
| Geo-zone, route (`waypoints`) | Somewhere along the route. | Each piece separately: the countries its part of the route lies in. A piece only in Germany keeps everything legal in Germany. |

cpgen has no map of national borders; "the countries the area lies in" are the countries of
the repeaters inside the area. An area with no repeater of its own (only ones added from
outside) is checked against all their countries, to be safe.

**Example: a route Hamburg → Flensburg → Copenhagen, zone name `Copenhagen`.** Germany
allows 430-440 MHz, Denmark (like Sweden and Norway) only 432-438 MHz. German 70 cm repeaters
send around 438.6-439.4 MHz and listen around 431.0-431.8 MHz - in Denmark you may not
transmit there.

| Setting | Zones | German 70 cm repeaters |
| --- | --- | --- |
| Default | `+COPENHAGEN` (pieces `+COPENHAGEN 1`, `+COPENHAGEN 2`, ... if too big) | Left out of every piece whose part of the route also lies in Denmark - that piece is used on both sides of the border, so it must be legal on both. Pieces only in Germany keep them. |
| "Split the zone into one zone per country when it covers several countries" | `+COPENHAGEN DL`, `+COPENHAGEN OZ` | Kept in `+COPENHAGEN DL`: each zone is checked against its own country only, because you use it only there. |
| "For routes, split by country first" | `+COPENHAGEN DL`, `+COPENHAGEN OZ` (then `+COPENHAGEN DL 1`, `+COPENHAGEN DL 2`, ... if a country's part is too big) | Kept, same as above; also no piece ever mixes two countries. |

![Two maps of the route Hamburg - Flensburg - Copenhagen: by default the piece across the border loses the German 70 cm repeaters; split by country, the DL zone keeps them](assets/readme/border-route.en.png)

**Example: a circle around Flensburg, 40 km**, reaching into Denmark. You may stand on
either side, so by default it becomes one zone `+FLENSBURG` without the German 70 cm
repeaters (input frequencies 431.0-431.8 MHz, not allowed in Denmark); the Danish ones stay (input frequencies
432-438 MHz, allowed in Germany too). With "Split the zone into one zone per country when
it covers several countries" you get `+FLENSBURG DL` with the German repeaters and
`+FLENSBURG OZ` with the Danish ones - each checked only against its own country, and you
pick the one of the country you are in. "For routes, split by country first" applies to
routes only. A route that leaves a country and comes back gets one zone per pass, in route
order: `+TOUR DL-1`, `+TOUR OE`, `+TOUR DL-2`.

**How to influence it:**

- For a trip across a border with different ranges, choose one of the two split options and
  switch to the zone of the country you are in. The default suits borders where the ranges
  are the same (Germany, Austria, Switzerland: 430-440 MHz each).
- Keep a circle or area on one side of the border if you only stay on that side - a smaller
  radius or a point further inland. Repeaters across the border that you can reach still
  come in through the coverage check, if their input frequency is legal where you are.
- Abroad, the country zones of that country (`#OZ ...`) always hold all its repeaters - unchecked:
  using them from outside that country is your own decision.
- A country gets country zones only when it fits on the radio whole. A country the radio
  is too small for (Germany on any 1024-channel radio) keeps only the repeaters of your
  geo, OV and Distrikt zones, and no country zones. cpgen counts what each country needs and
  keeps those that fit, in the order of your list, so a small country listed after a big
  one still makes it when it fits.
- The log lists every repeater left out, with the country it would be illegal in.

In roaming zones and scan lists the radio switches repeaters by itself, so it must never pick
one you may not use. AnyTone roaming zones and scan lists are therefore split by country, but
only where needed: if every repeater's input frequency is allowed in all the countries, they stay
one list (Germany with France, Austria or the Czech Republic). Otherwise the country that does
not fit gets its own (`~FLENSBURG DL`, `~FLENSBURG OZ`), and the log says why. Countries that fit
together share one: `DL+F`, three or more `DL+`.

**What the country/prefix zones do:** one set of zones per country in "Countries (allowlist …)" (tab
"Zones (global)"). A repeater belongs to the country its source data gives; the zones hold only
repeaters of that country, sorted by callsign and cut to the radio's zone size (see above).
They are not checked against the CEPT list - you use `#OZ` in Denmark with Danish repeaters.
Independent of that, the band plan of your callsign's country supplies the calling and APRS
frequencies and the repeater shifts, and a channel whose input lies outside every amateur
band of that band plan is made receive-only.

**What to choose when:**

| You want | Choose |
| --- | --- |
| Repeaters around home or a holiday place | `area` with one point and a large radius (e.g. 200 km), "Sort channels by distance to this point" on - the zone fills up with the nearest repeaters until it is full. |
| Exactly the repeaters you can reach from one spot (home QTH, a shack) | `area` with that point and a small radius (e.g. 1 km), "Radio coverage outside zone boundaries" on - the zone takes the repeaters reachable from at least one terrain cell (about 0.7 km² each) touching the circle, wherever they stand. Cells reaching over the border count too. |
| Repeaters along a trip | `waypoints` with the stops as points; let cpgen cut the route into pieces. |
| A trip abroad with one zone set per country | `waypoints` plus "For routes, split by country first". |
| A whole region | `area` with several points and a moderate radius, or a band/mode filter if it gets too big. |
| Everything of a country, sorted | Country/prefix zones; split by `mode` if you use FM and DMR separately. |

#### Scanning and roaming on the radio

What cpgen sets up and what you do on the radio. Common to both makes: you choose per geo-,
DOK or Distrikt zone whether it also becomes a scan list, a DMR roaming zone and (AnyTone) a
GPS roaming zone; without that, nothing of it is generated. Scan lists hold only FM
channels; roaming takes only BrandMeister DMR repeaters (Hytera: no simplex repeaters).
Receive-only channels never roam.

**AnyTone** - roaming zone and scan list are chosen on the radio, **independently of the
zone you have selected**:

- **Scan lists**: cpgen writes them and enters each FM channel's own scan list in its "Scan
  List" field as the default; "Auto Scan" stays off. You start the scan on the radio and
  pick the scan list there; it does not follow the selected zone.
- **DMR roaming**: roaming channels (frequency + color code) and roaming zones are lists of
  their own, separate from channels and zones. Switch roaming on and pick the roaming zone on
  the radio; cpgen sets no radio settings for it ("Import Optional Settings" is off by
  default and only sets the boot text). The radio then changes by itself to the strongest
  repeater of that roaming zone, whichever normal zone is selected.
- **GPS roaming**: cpgen enters the circles, each switched on. When GPS puts the radio inside
  a circle, it switches to the matching normal zone by itself. GPS must be on in the radio.

**Hytera** - scan list and roaming hang on the channel; what happens depends on the channel
you are on:

| Channel | Set by cpgen | What happens |
| --- | --- | --- |
| DMR channel of a roaming zone | Roam List = that zone, "Auto Start Roam" on, "IP Multi-site Connect" on | Roaming starts by itself: when the repeater gets weak, the radio changes to the strongest one in the list. DMR channels get no scan list. |
| DMR channel of no roaming zone | none of these | No roaming, no scanning. |
| Analog channel | Scan List = the scan list of its zone, if that zone is one | No roaming (FM never roams). You start the scan yourself ("Auto Scan" is not set); it scans this channel's list. |

The roaming thresholds (when to change) stay as set in the CPS; cpgen does not touch them.

### How reachability is calculated

cpgen estimates whether a repeater and a radio can hear each other, in both directions,
from the terrain between them. It is used in two places: "Radio coverage outside zone
boundaries" (Zones tab), which adds outside repeaters to geo-, DOK- and Distrikt zones,
and the tool "Tools -> Calculate Radio Horizon", which shows one path in detail.

**How it works.** The terrain comes from the Copernicus DEM (about 30 m grid). Along the
path cpgen adds up the losses: free space, the Earth's curvature (4/3 Earth radius for
normal refraction), obstacles in the first Fresnel zone and diffraction over several
ridges in a row (Deygout). What is left of the transmit power at the receiver, compared
with the receiver's sensitivity, is the **link margin**. The quality shown is that margin
on a simple scale: 0 % at the sensitivity limit, 50 % at 10 dB margin, 100 % at 20 dB or
more. The weaker direction counts. For a zone, the zone is split into small hexagons
(H3 cells) and every hexagon is checked.

**What you can change, and what it does:**

| Setting | Where | Effect | What to expect |
| --- | --- | --- | --- |
| Antenna height above ground (radio) | Device defaults -> Radio Horizon, per codeplug | The most effective setting: a higher antenna sees over nearby obstacles and further over the horizon | From handheld (1.5 m) to roof (8 m) or mast, clearly more repeaters reach the zone, often much further away |
| Antenna height above ground (repeater) | General -> Radio Horizon | Assumed height of the repeater antenna (default 20 m) | Higher: more distant repeaters count as reachable |
| Power (ERP, EIRP, or transmitter + cable + antenna) | Both places | More power = more link margin, in dB: double the power gives only 3 dB more. By default cpgen takes the radio's own highest level on 2 m and 70 cm ("Use the radio's highest power") | Little effect alone; a hill in the way stays a hill |
| Cable loss, antenna gain | Both places, with "Transmitter + cable + antenna" | Cable loss subtracts, antenna gain adds, directly in dB | A 6 dBi mobile antenna instead of a rubber duck is worth as much as four times the power |
| Receiver sensitivity | Both places | Lower (more negative) dBm = hears weaker signals | A few dB change the quality by 5 % per dB |
| Minimum quality up-/downlink | Zones tab, "Radio coverage outside zone boundaries" | How good both directions must be for an outside repeater to count | Low (e.g. 25 %): more repeaters, some noisy; high (75 %): fewer, but reliable ones |
| On/off per zone type (geo, DOK, Distrikt) | Zones tab | Whether outside repeaters are added at all | Off: only the repeaters inside the zone border |

An OV or Distrikt zone is checked OV cell by OV cell, and each cell's result is kept: a
zone grown by its neighbours, a neighbour's own zone or the Distrikt reuse the cells already
computed instead of computing the larger area again (the result is the same).

**Shipped DOK list.** For every OV cell, cpgen ships which repeaters (callsign and band) a
new user's default settings reach from it - built once a month from the sources without a
key. With those default settings an OV or Distrikt zone then needs no terrain calculation
for the repeaters in the list; only repeaters the list does not know are computed. Your own
results always win. With other settings (antenna height, power, quality …) the list does
not apply and everything is computed as before. Where the list was used, the zone's tooltip
and the log say so, with the list's date.

The calculation looks at most 350 km around a zone; that distance is fixed. The result
is an estimate: buildings, trees, local noise, antenna patterns and the weather are not
in the model. A repeater shown as reachable is worth trying, not a promise. For DMR,
C4FM and D-Star there is no gradual noise: below the sensitivity the signal is gone, so
for digital modes keep a margin. Details: [Radio Horizon](FEATURES.md#radio-horizon).

### Ground rules

- **Digital, not by hand.** No channel is typed in, no zone arranged by hand. cpgen uses the
  data that already exists - repeater lists, band plans, DOK list, terrain model - and works
  automatically and reproducibly: the same configuration and the same data give the same
  codeplug, today and in a year, for you and for anyone else.
- **Never guess.** A value no source provides stays empty (e.g. a repeater input the band
  plan cannot derive unambiguously). A wrong frequency in a radio is worse than a missing one.
- **Never silently drop.** When something does not fit the radio, cpgen refuses to generate
  and says what is too big, instead of cutting channels off without telling you. Where it
  does shrink something on purpose (a route split into pieces, the farthest channels of a
  distance-sorted zone), it reports it.
- **Sources vote, the user corrects the source.** Disagreements between sources are resolved by majority
  and source trust, and every disagreement stays visible in the comparison tab, where you can
  report a correction to the source. Typical faults: QRT repeaters that linger in a list,
  offsets entered the wrong way round, missing tones.
- **Correct at the source, not in your own data.** Do not patch a wrong repeater by hand in
  your codeplug or as a manual channel - that helps nobody else, and the wrong value stays in
  the source for everyone else. Report it to the source instead ("Correct
  data"): once fixed there, everyone using that source gets it right.
- **Compute ahead in the background.** Generating a codeplug interactively is slow (coverage,
  live data, assembly). So cpgen computes as much as it can in advance while the GUI is open -
  coverage, then the codeplugs themselves, then recommendations for refused ones - and what
  you start by hand finds it ready. Your own action always comes first: it interrupts the
  background, which continues afterwards.

### What you add by hand

Almost everything comes from the sources. By hand you add only what no source can know -
not corrections (those go to the source, see above).

**Manual channels** (tab "Manual channels") make sense for:

- Frequencies that belong in no list: a field-day or contest frequency, the simplex
  frequency of a group that is not an Ortsverband, a private link. Not your Ortsverband's
  round-table frequency - it comes from the DOK list (see
  [Built-in data](#built-in-data)); correct it there.
- A new repeater that no list has yet - and report it to a source at the same time; once
  it is listed, delete your entry again.

They go through the same filters and zones as every other repeater; "Generate a zone for
all manual channels" (tab "Zones (global)") also collects them in a zone `!MANUELLE KANALE`
of their own. Not for a
repeater whose data is wrong - correct it at the source.

How a manual channel gets into zones (the channel's dialog says the same):

- It goes through the codeplug's band, mode and network filters like every repeater from
  the databases, and into a country zone (`#`) of its country. A network filter drops a
  channel without that network.
- **With coordinates**: into every GEO zone it lies in, and in Germany into the DOK zone
  of the nearest Ortsverband (and its Distrikt). With Radio Horizon it is computed like a
  repeater (the repeater values of the device defaults) and also goes into every GEO, DOK
  and Distrikt zone it serves well enough.
- **Without coordinates, with a place**: the position is estimated from the place name
  (a square on the map) and then used the same way.
- **Without coordinates and place**: only the country zone - no GEO, DOK or Distrikt zone,
  no Radio Horizon.
- With "Generate a zone for all manual channels" on, it goes into `!MANUELLE KANALE`
  instead of the country and DOK zones.
- **Calling frequency**: the channel is treated like the band plan's calling channels - it
  goes into every GEO, DOK and Distrikt zone that gets calling channels and into the
  CALL/APRS zone, at the end of the zone, and a full zone is never cut there. It goes into
  no country zone and is not placed by its location. For a frequency needed everywhere,
  such as a club frequency.
- **Pinned zones**: check the GEO, DOK and Distrikt zones the channel always belongs to,
  wherever it lies; cutting a full zone never removes it there. The list holds the zones
  of the global settings and of every codeplug, so a global channel can be pinned to one
  codeplug's own zone: the pin names the zone, and it works in every codeplug that has a
  zone of that name. The channel must lie in one of the codeplug's countries.
- **Name conflict**: if a channel from the databases has the same name, the manual one
  gets a `!` in front (`!DB0XX-70FM`) and the log says so. No channel from the databases
  ever has a `!` in its name.
- Not for BrandMeister hotspots: they come by themselves (see
  [Hotspot zones](#hotspot-zones)).

A codeplug's own list (tab "Manual channels" in the codeplug, "Own manual channels")
replaces the global list for that codeplug; it is not added to it.

**Talkgroups** (tab "Talkgroups") - automatically you get:

- 8 (Regional) and 9 (Local), always pinned;
- with "Pin static and recently active TGs of the BrandMeister repeaters" (per geo-zone,
  or for all DOK and Distrikt zones together):
  the talkgroups static on the zone's repeaters plus every talkgroup used through them in
  the last 90 days;
- BrandMeister's whole talkgroup list behind that, if it fits the radio (AnyTone yes).
  Radios with 1024 contacts ([OpenGD77](https://www.opengd77.com), [RadioFoundry](https://radiofoundry.org), Hytera) get the part that matters:
  worldwide, your own country, then the countries of the codeplug's repeaters.

Pin a talkgroup by hand when you want it for sure and it is static on none of your
repeaters - e.g. **91 World-wide**, **92 Europe** or a talkgroup of your interest group: you
switch it on dynamically by keying it, so no repeater lists it as static. Pinned talkgroups
come first in the list and form the receive group "BM Pinned" (which every DMR channel
listens to, except the simplex channels on TG 99: they get the receive group "Simplex",
TG 99 alone), your own ones also "BM manual". Also needed for IDs BrandMeister's registry
does not know, e.g. 7 for an XLX reflector module (enter them with a name).

**Contacts** (tab "Contacts") - automatically you get, with "Collect contacts from the
last 90 days of the repeaters and their static TGs" (per geo-zone, or for all DOK and Distrikt zones), everyone heard there,
named `CALLSIGN Firstname`. That can be thousands of DMR IDs (whole talkgroups are
queried); cpgen keeps the ones heard on your zones' repeaters first, then the most
frequent, up to the radio's free contact memory. Add by hand:

- people you call privately who are rarely heard on your repeaters - a callsign is enough,
  cpgen looks up the DMR ID at radioid.net;
- special IDs with no callsign, entered as ID and name - e.g. a reflector.

Every DMR codeplug also gets BrandMeister's echo test automatically: contact
`*9990 Parrot`, the first entry of the contact list - call it as a private call, it plays your transmission back.

### Device limits

Every radio has hard limits: number of channels, zones, channels per zone, contacts, scan
lists, roaming channels and zones, name length. cpgen knows them per model (from vendor
specifications, or marked as user-confirmed where no specification exists) and checks the
finished codeplug against them right before writing. Over a limit, generation is refused
with a message naming the limit, the count and what to change (smaller zones, fewer
countries, fewer DOKs, ...). It never writes a codeplug the radio or its CPS would truncate.
The GUI shows the counts against the limits while you edit.

Channel counts grow faster than the repeater count: a repeater in a geo-zone, a DOK zone
and two scan lists becomes several channel entries on AnyTone (one per scan list), on
Hytera one per roaming zone.

### What the precalculation does

The coverage check (above) is expensive: a zone can need hundreds of thousands of terrain
profiles - which is why the first run (downloading lists and terrain tiles, computing
coverage) can take a long time. cpgen therefore calculates in the background while the GUI is open (the bottom
row of the toolbar, "Start/Pause"):

- It goes through all codeplugs of the current configuration, including unsaved edits, and
  computes the coverage of every geo-, DOK- and Distrikt zone into the cache. A later
  generation or map preview then finds the result ready.
- It then computes the channel map of every codeplug, so a codeplug's tab shows its channels at
  once. If there is no result yet, opening the tab computes it right away. The last result
  survives a restart of cpgen (as long as the "max. cache age" allows). After a change to the
  configuration the map keeps the old result and says so; "Recalculate" renews it, or the
  background does after saving.
- The switch in the bottom toolbar row sets how much: "Precompute all DOKs" (default)
  then computes every DARC OV cell as well. It takes the shipped DOK list and adds the
  repeaters that only your sources with an API key know (RepeaterBook, repeatermap.de), so
  any DOK zone with any neighbour degree comes from the cache later. The first run keeps the
  CPU busy for a long time. "Precompute codeplug zones only" stops after the codeplugs.
- Results are cached by content (zone shape, repeater candidates, radio parameters): the same
  zone with the same settings in two codeplugs is computed once. Codeplugs finished today are
  skipped on the next run.
- In parallel it fetches the BrandMeister Last Heard history and resolves DMR IDs at
  radioid.net, slowly enough to respect the services' limits. A build in the meantime uses
  the data of the last days instead of waiting.
- The status bar at the bottom right says when you can close cpgen: "✅ Data fetched - cpgen can
  be closed". If you close it earlier, it offers to finish in a minimized window and then quit
  by itself. Opening the window again cancels that. "Precompute all DOKs" is not waited for:
  it continues at the next start.
- When the coverage is done, it generates the codeplugs themselves, one after another, from
  the saved configuration (unsaved edits wait for Save). A codeplug is generated again only
  when its own settings, a global setting or the day (live data) changed; one refused for
  device limits then gets its recommendations computed too.
- Foreground work (generating, a map calculation, recommendations, the Radio Horizon tool)
  pauses it so it gets the whole machine; afterwards it continues by itself - the codeplugs
  already generated stay, only the interrupted one is generated again. Generating by hand
  exactly the codeplug the background is working on takes that run over instead of starting
  again. Saving a change to the codeplug being generated restarts it. The worker count sets
  how many CPU cores it may use; the log button shows what it does.

#### CPU load

While the GUI is open, high CPU load and a running fan are normal: cpgen is computing ahead
(see above), so that generating, maps and recommendations are fast when you need them.

- **How much:** the coverage uses as many processor cores as the worker count allows
  (default: half of the logical cores), the background generation one more. Everything
  runs at low priority: your other programs and cpgen's own foreground work get the
  processor first, so the computer stays usable.
- **How long:** the first run on a new configuration can take hours (terrain data, many
  zones). After that only what changed is computed - a changed codeplug, new repeater data,
  a new day. When everything is done, the load drops to nearly zero.
- **Nothing is lost when stopped:** every result is cached as soon as it is finished.
  Pausing, switching off or closing cpgen only means that what is missing is computed
  later - in the background again, or when you generate.
- **Reducing it:** fewer workers, or "Start/Pause" in the bottom toolbar row to pause it for
  a while (e.g. on battery), or "Hintergrundberechnung aktiv" off in the settings to switch
  it off. Worker count, Start/Pause and the log need expert mode; without it the toolbar
  only shows the progress.

#### What is fast, what needs computing

Most of a codeplug is quick to build; only the terrain coverage is slow. This list says which
is which, so you know when a wait is normal.

**Fast (seconds), never computed:**

- Country and prefix zones (`#`), hotspot zones (`*`), license-free zones (`_`), calling and
  APRS zones (`.`), OV round-table frequencies, manual channels.
- Geo-, DOK- and Distrikt zones with "Radio coverage outside zone boundaries" off: only the
  repeaters inside the border, a plain geometric test.
- Everything the precalculation has already computed: same zone, same settings, same
  repeater data. A generation or map preview then only reads the cache.
- OV and Distrikt zones with the default antenna heights, whatever the transmit power: the shipped DOK
  list (see [How reachability is calculated](#how-reachability-is-calculated)) answers for
  the repeaters it knows.

**Slow (minutes, the first run hours), computed once and then cached:**

- Geo-zones with radio coverage on: every geo-zone is its own area. Repeaters an OV cell
  lying wholly inside it already reaches (shipped list or your own result) are taken over;
  the rest is computed. Changing its outline or waypoints computes it again. In Germany an
  OV zone with neighbours is faster; abroad nothing is precomputed. The "Calculate
  Channels" and generation windows name such zones and what to do instead.
- OV and Distrikt zones with another antenna height, or with a better link than the shipped list
  covers (more antenna gain or sensitivity, less minimum quality). Each OV cell is computed
  once; neighbours and Distrikts then reuse it. More transmit power alone costs nothing.
- Any change of those settings: all coverage zones they affect are computed again.
- New repeater data (refreshed lists): only repeaters not seen before are checked - usually
  quick, after a large source change longer.
- The very first run: downloading the repeater lists and the terrain tiles (Copernicus DEM)
  comes on top.
- Recommendations: they generate the codeplug several times with variants - fast when the
  coverage is cached, slow when a variant needs new coverage.

The precalculation does the slow part in the background as soon as you change something, so
by the time you generate it is usually done.

## Information Sources

Which data comes from which source is in the table [Where the data comes from](#where-the-data-comes-from).
This section describes each source: what it covers, what it needs, and its terms.

### API keys

**For beginners:** cpgen works right away, without registering anywhere. Start without API
keys; add them later when you want more repeaters, especially outside Germany, Austria and
Switzerland.

**What is an API key?** cpgen fetches repeater lists from websites of other operators. It
does not read their web pages like a person does; it asks their servers directly for the
data. That access is called an *API* ("application programming interface"). Most sources
allow it to anyone. A few want to know who is asking, so that they can keep the load on
their - often volunteer-run - server under control: they hand out an *API key*, a long
string of letters and digits that works like a personal password for this access. You get
it from the source (by registering on its website or asking its operator), copy it into
cpgen's "General" tab, and from then on cpgen sends it with every request. Treat it like a
password: do not share it or post it publicly. Without the key cpgen simply skips that
source; everything else still works.

Only three sources need a key: repeatermap.de, RepeaterBook and Open Repeater (see
[Repeater sources with a key](#repeater-sources-with-a-key)).

### Built-in data

Shipped with cpgen, no download:

- **DARC DOK list** (`data/DARC-DOK.yaml`): all DARC DOKs and districts with OV round-table
  frequencies and locators - for the DOK/Distrikt zones and the OV round-table channels.
  It is compiled from DARC's [DOK list](https://www.darc.de/fileadmin/filemounts/referate/dx/DOK-Liste.pdf),
  the "OV-Frequenzen" list on darc.de
  ([PDF](https://www.darc.de/fileadmin/filemounts/distrikte/l/OV-Frequenzen/OV-Frequenzen.pdf),
  compiled by the Aktivitätsgruppe Wolfsburg-Gifhorn, as of 1 January 2010) and the
  [AFU-Base DOK list](https://afu-base.de/dok-liste/); a frequency is entered only where it
  was found, never guessed - an empty entry means "not known", not "none". These sources are
  PDFs and web pages, not machine-readable data, so cpgen does not download them: the list
  ships with cpgen, and a change needs a developer and a new release. A missing or wrong OV
  frequency: report it as an issue (see [Reporting problems](#reporting-problems)) with a
  reference (e.g. the Ortsverband's web page) - not as a manual channel.
- **DOK neighbourhoods** (`data/dok-neighbors.json`): which Ortsverband areas border each
  other, computed from the DOK list (`python python/dok_neighbors.py` after changing it; an
  outdated file is ignored and the neighbourhoods are computed at run time).
- **Band plans** per ITU region and country (`data/bandplans.yaml`, band edges also from the
  CEPT country list): band edges, APRS frequencies 2 m and 70 cm (analog, not LoRa), FM
  calling frequencies 2 m and 70 cm (25 kHz) and the digital-voice calling frequencies
  (Region 1: 145.375 and 433.450 MHz, one channel each for DMR - CC1, TS1, TG 99 -,
  C4FM, P25 and NXDN, where the radio has the mode and the codeplug uses it). The codeplug's callsign selects the country;
  the plans in use are copied into `cpgen-config.yaml` under `bandplans:` and can be edited
  there.
- **Repeater shifts** from the band plans (IARU Region 1 2 m, DARC 70 cm for Germany): a
  source that lists a repeater without its input gets it filled in where the output lies in
  exactly one repeater range; otherwise the input stays empty - never guessed.
- **Frequencies allowed per country for visitors** (`data/cept-frequencies.yaml`): taken
  from DARC's compiled [CEPT country list](https://www.darc.de/der-club/referate/ausland/funken-im-ausland/cept-laenderliste/)
  ("Countries with CEPT Licence", as of 2026-08-30). A range counts as allowed when at least
  one licence class of that country may use it. It is DARC's compilation, not checked
  against each country's own law; a country missing from the list blocks nothing. Used for
  [Zones across borders](#zones-across-borders).
- **PMR446, Freenet, LPD433 channel plans** for the listen-only zones.
- **Business radio frequencies (Germany)** from the VVnömL (Bundesnetzagentur, edition April
  2025, retrieved 2026-12-25) and the **marine VHF channel plan** - `data/betriebsfunk-de.yaml`.

### Repeater sources without a key

| Source | Covers | Role |
| --- | --- | --- |
| radioid.net | DMR repeaters worldwide; DMR IDs and names of contacts, your own DMR and NXDN ID | Creates channels. |
| BrandMeister | DMR repeaters worldwide; static talkgroups, Last Heard | Creates channels. |
| ÖVSV (repeater.oevsv.at, CC BY 4.0) | Austria | Creates channels; ranks first for frequencies, tones and status there. |
| USKA (uska.ch) | Switzerland | As ÖVSV. |
| DL3EL list via df6ax.de | Germany: the DARC relay list, FM with input frequency and CTCSS tone | The list creates channels; the network data df6ax.de collects (BrandMeister, DMR+, FM-Funknetz, EchoLink) only adds networks, online state and a missing tone. |
| SRAL (automatic.sral.fi) | Finland; non-commercial use only | Creates channels. |
| ukrepeater.net | United Kingdom | Creates channels. |
| przemienniki.net | Poland and neighbours (partly copies of other national lists) | Creates channels. Its copies of ukrepeater.net (UK) and SRAL (Finland) do not vote next to the original. |
| HearHam (hearham.com) | Worldwide, all modes | Creates channels. |
| ircDDB (status.ircddb.net) | D-Star repeaters registered with ircDDB, worldwide | Creates channels. |
| EchoLink (echolink.org), FM-Funknetz (fmdash.dg7aa.de) | Nodes with their output frequency only; refreshed every 4 hours | Never creates a channel; adds the network, the online state and a missing CTCSS tone (for uplink and downlink) to a repeater another source lists. |

Repeaters a national list reports as QRT or planned get no channel - by majority, see
[How the data is checked and merged](#how-the-data-is-checked-and-merged).

### Repeater sources with a key

| Source | Covers | How to get the key |
| --- | --- | --- |
| repeatermap.de | Large European list, many FM and digital repeaters | Apply at <https://repeatermap.de/Imprint.php> and mention that you use cpgen to generate codeplugs. |
| RepeaterBook | Large list, strong in North America, also Europe | Register at repeaterbook.com, then My Dashboard → API Access → API Apps & Tokens and request a token for the app "cpgen – amateur radio codeplug generator". Direct link: <https://www.repeaterbook.com/user/api_apps.php> |
| Open Repeater (openrepeater.org) | Further repeaters | Free: register on openrepeater.org. A key allows 30 requests per day; cpgen asks once per country and cache age, and after a refusal (quota used up) waits a day. |

**What is missing without a key (as of end of 2026).** Measured on the merged repeater
lists of 11 European countries (7,040 repeaters in modes cpgen supports): 23 % of them
(1,614) come only from a source with a key - 1,464 only from RepeaterBook, 61 only from
repeatermap.de, 89 from both. What is missing is mostly:

| Share missing without a key | By network | By mode | By band |
| --- | --- | --- | --- |
| Highest | no network 33 % | D-Star 29 %, FM 27 % | 10 m 40 % (of 43), 23 cm 39 %, 6 m 37 % (of 52), 2 m 31 % |
| Lowest | in a network 10 % | C4FM 23 %, DMR 5 % | 70 cm 19 % |

DMR repeaters are nearly all in the keyless sources (BrandMeister and others), repeaters in
no network are not. By country: Belgium 53 %, Romania 54 %, Italy 34 %, France 24 %,
Denmark 23 %, Germany 18 %, Netherlands 15 %, Switzerland 10 %, Czech Republic 8 %,
Austria 2 %, Poland 2 % - countries with a complete national list of their own (ÖVSV,
przemienniki.net) lose almost nothing. The numbers change as the sources change.

**RepeaterBook data is for personal use.** RepeaterBook's data-use policy
(<https://www.repeaterbook.com/wiki/doku.php?id=data_use>) forbids passing its data on
without its written permission. A codeplug built with a RepeaterBook token is therefore
for your own radio only - do not share it, publish it or hand it to others. Its
`SOURCES.txt` says so ("Data courtesy of RepeaterBook.com."). cpgen keeps RepeaterBook data
for 30 days at most, stores it encrypted on disk (with the key built into cpgen, like the
API key: it keeps the data out of plain sight, it is not real secrecy), does not follow redirects with the token, waits as long as
RepeaterBook's `Retry-After` asks after a block, and never puts RepeaterBook values into a
correction mail to another source - the mail only links to the RepeaterBook entry.

repeatermap.de answers with several countries at once. cpgen assigns fixed repeater
callsigns to their country before merging, so each repeater lands in the right country
zone; a callsign whose allocation is unknown or ambiguous is reported instead of being
assigned to Germany.

### Other services

- **geoapi.world** - coordinates for place names in geo-zone points. No key.
- **Copernicus DEM GLO-30** - the global elevation model of ESA's Copernicus programme
  (about 30 m grid), for the reachability calculation. cpgen downloads the 1° × 1° tiles it
  needs as public GeoTIFF files from AWS Open Data
  (<https://registry.opendata.aws/copernicus-dem/>) - plain download, no account, no key.
  A tile is several MB to a few tens of MB and stays in the cache for good, as terrain does
  not change; only the first calculation in a new region downloads.

### How cpgen uses the APIs, and the load it causes

For users who want to know what cpgen does on the network, and for the operators of these
services. All requests come from the user's own computer; there is no cpgen server in between.

#### Rules for every source

- One download is shared by all codeplugs, the GUI and the command line, through the cache on
  disk. A second generation on the same day normally asks no repeater source again.
- A source that is switched off, or that covers none of the configured countries, is not asked.
- cpgen names itself in the User-Agent, so an operator can recognise it (the "General" tab
  can override this).
- After a failed download of a list, the next try comes 6 hours later at the earliest (Open
  Repeater: a day). Until then the older copy is used.
- "Refresh" in Tools → Cache Management and the access check in the "General" tab ask at once,
  whatever the age of the cache, except while a service blocks cpgen (see below).

#### Repeater lists

| Service | Request | How often at most | Load |
| --- | --- | --- | --- |
| radioid.net | `/api/dmr/repeater/`, by country | once per country in `max_cache_age_days` (30 days) | one request per result page |
| BrandMeister | `/v2/device`, the whole register | once in 30 days, for all countries together | 1 request, about 13 MB |
| repeatermap.de | `/api/v1/repeaters.php` | once in 30 days, for all countries together | 1 request, about 0.4 MB |
| RepeaterBook | `/api/export.php` (North America) or `/api/exportROW.php`, by country | once per country in 30 days | 1 request, up to about 1.4 MB; only when you start something, never from the background |
| Open Repeater | `/api/v1/country/…` | once per country in 30 days | 1 request |
| HearHam | `/api/repeaters/v1` | once in 30 days | 1 request, about 11 MB |
| ÖVSV | `/api/trx` and `/api/site` | once in 30 days | 2 requests, about 0.4 MB |
| SRAL | `/api/stations`, `/api/radiomodes`, `/api/networks` | once in 30 days | 3 requests, about 0.2 MB |
| USKA, DF6AX, ukrepeater.net, przemienniki.net | one file each | once in 30 days | 1 request each, 0.1 to 0.9 MB |
| ircDDB | one file | once a day | 1 request, about 0.2 MB |
| EchoLink, FM-Funknetz | one file each | every 4 hours | 1 request each, 0.4 and 0.1 MB |

"30 days" stands for `max_cache_age_days`; the General tab allows 14 days or more. All of
these are upper limits that apply only while cpgen is used: with
no run there is no request. The sizes are those of the copies in the cache; what goes over
the network can differ.

#### Talkgroups and contacts

The larger part of the requests, because here each repeater,
talkgroup and station is a request of its own. Only made when a codeplug uses static
talkgroups or contacts from Last Heard:

| Service | Request | How often at most | Load |
| --- | --- | --- | --- |
| BrandMeister | `/v2/talkgroup`, `/v2/master`, `/v2/cluster` (names and clusters) | once in 30 days | 1 request each, plus 1 per roaming cluster used |
| BrandMeister | `/v2/device/…/talkgroup` (static talkgroups) | once per repeater in 30 days | 1 small request per repeater in the zones |
| BrandMeister | Last Heard search (websocket) | once per repeater or talkgroup and calendar day | 1 short connection, up to 200 rows |
| radioid.net | `/api/dmr/user/` (callsign and name of a heard DMR ID) | once per DMR ID in 30 days, also when the ID is unknown | 1 small request per station |
| radioid.net | `/api/dmr/user/`, `/api/nxdn/user/` (your own IDs) | once per callsign in 30 days | 1 request each |

These requests run one after another, never in parallel. In the background cpgen also pauses
between them: 5 seconds between BrandMeister requests (1 second for data the last generation
used although it was due) and 1 second between radioid.net requests. A generation makes
missing requests without a pause. The channel preview makes no Last Heard or static
talkgroup requests at all.

#### When a service says "too many requests" (HTTP 429)

- radioid.net: no request for 2 hours.
- RepeaterBook: no request for as long as `Retry-After` says, otherwise 4 hours, also after
  a restart of cpgen. A rejected key is not tried again until it is changed.
- Open Repeater: next try after a day.
- BrandMeister background: stops after 3 failures in a row.

#### Maps, terrain and other services

| Service | When | Load |
| --- | --- | --- |
| geoapi.world | a new place name in a geo-zone | 1 request per name in 30 days, also when it is not found |
| Copernicus DEM (AWS Open Data) | first reachability calculation in a region | 1 file per 1° × 1° tile, about 35 MB, once |
| Natural Earth (GitHub) | country borders on the map | 1 file of about 13 MB, once; a small one for the PDF |
| Map tiles (OpenStreetMap, OpenTopoMap, CARTO, Esri) | while you look at a map, and for the PDF | the tiles of the visible area, from the map type you chose; the PDF's are cached |
| AMSAT, SatNOGS | only when you use the satellite functions | orbit data at most every 12 hours (fresh for an installation), status at most once an hour, SatNOGS 2 requests a week |
| GitHub | cpgen's update check at start | 1 request a day at most; can be switched off |
| GitHub, [opengd77.com](https://www.opengd77.com) | when you open the firmware dialog | a few requests |

**Example.** The developer's own cache, several codeplugs and about 25 countries, in
December 2026: 290 repeaters with static talkgroups, 953 Last Heard searches on the busiest
day (91 on the two quietest), and 16,609 DMR IDs looked up in about four months, at
most 3,981 on one day. That is a heavy user. A codeplug for one country without Last Heard
contacts needs roughly one to two dozen requests the first time (estimate), and after that
only ircDDB, EchoLink and FM-Funknetz until the 30 days are over. The numbers above were
measured with the earlier default of 90 days; with 30 days the DMR IDs are looked up about
three times as often.

### Switching sources off, naming them

Every repeater source can be switched off in the "General" tab ("Repeater data sources"),
saved as `repeater_sources: {key: true/false}` in `cpgen-config.yaml`; API keys are entered
there too. A new configuration starts with the sources that need an API key (RepeaterBook,
repeatermap.de, Open Repeater) switched off: tick "Active" once the key is entered. The
"Channels (source comparison)" tab follows these switches - its "Listed in" and "Fault
source" boxes are ticked for exactly the active sources whenever one is switched on or off.
Every generated codeplug contains a `SOURCES.txt` naming the sources of its
repeater data, and the "Help" menu ("Data Sources") and the About dialog name them as well.
Every view of repeater data names the sources whose data it really shows ("Repeater data:
..."): the maps (in their corner, next to the map credit), the source comparison, the
"all sources" window, the Radio Horizon tool and every page of the codeplug PDF.

## Expert mode

**What it is:** a switch between a simple and a full view of the configuration. Without it,
every codeplug uses the global settings and cpgen's defaults - enough for one radio. With it,
each codeplug can have its own settings that override the global ones, and finer settings
(filters, zone splitting, license-free zones, cache and network options, log level) appear.

**How to switch it on:** tab "General" → tick "Expert mode (shows codeplug-specific
overrides of the global settings and makes them usable during codeplug generation)", then
save. It takes effect at once in the GUI and is stored in the configuration file
(`expert_mode: true`), so the CLI (`cpgen-cli`) uses the same setting. Unticking it hides
the extra settings again; nothing is deleted.

**Default:** a new configuration - from the first-start wizard or **File → New
Configuration…** - starts with expert mode **off**. A configuration file without an
`expert_mode` entry (written by an older cpgen version) counts as on, so it keeps working as
before.

**When off**, cpgen shows and uses only the global settings:

- Each codeplug tab shows only its map and the sub-tab "Codeplug settings" (callsign,
  device, model, DMR ID, APRS) - without the default talkgroup. Its own overrides of the global settings are
  hidden and ignored when generating - but stay saved, and come back when you switch it on.
- The "Zones (global)" tab hides the band/mode/network filter, "Zone splitting" and the license-free
  zones; they count as not set (no filter, no extra splitting, no PMR446/Freenet/LPD433
  zones).
- The "General" tab hides "Cache Directory", "Max. Cache Age", "HTTP Timeout", "User-Agent
  Override", the radioid.net and geoapi.world keys, the log level and "Interim results in
  memory".
- The AnyTone box in "Device defaults" is hidden and "Import Optional Settings" is switched
  off (it can overwrite the radio's own boot text and key assignments).

**When on**, each codeplug tab also has its own sub-tabs for zones, contacts, talkgroups, APRS
talkgroups and more. "(same as global)" in a sub-tab's name means: this codeplug uses the
global settings there, not its own.

**When you need it on:**

- Several radios that need different settings - one with its own zones, contacts or
  talkgroups, or one deliberately filtered to only DMR or only FM. A radio that can only do
  DMR or only FM gets only matching channels anyway - that needs no expert mode.
- Your own band/mode/network filter, zone size and split settings, or license-free zones.
- A shorter max. cache age (new repeaters sooner), a longer "HTTP Timeout" on a slow connection, or
  the DEBUG log level when something goes wrong.
- AnyTone's optional settings import.

With one radio and the defaults, you can leave it off.

Also when off:

- The global tabs are just "Zones", "Contacts", "Talkgroups" and "APRS talkgroups" (with
  expert mode on: "Zones (global)" and so on). The codeplug map is always open; "Expand all"
  and "Collapse all" are hidden.
- Changes are saved without asking - when opening another file, quitting or generating.
  Only "Reload configuration" still asks, since it throws changes away.
- Auto-save is always on: one minute after the last change the configuration is saved by
  itself. With expert mode it can be switched off ("Save automatically" at the bottom of
  "General"; on by default). Auto-save never overwrites a file another program (command line,
  MCP server, an editor) changed in the meantime - then the status bar asks you to save or
  reload yourself. While it is on (in expert mode too), generating, opening another file and
  quitting save at once instead of asking or waiting for the minute.
- The background computation always runs, on half the processor cores at low priority. The
  toolbar shows only its progress and the note "High CPU load is normal - cpgen is
  precomputing radio coverage in the background."; CPU load, worker count, Start/Pause and Log appear with expert mode on.
- "+" right of the codeplug tabs (and the wizard from the Tools menu) asks only for device name,
  manufacturer, model and use (mobile/handheld or fixed station) and reuses the callsign of the existing codeplug; with expert mode
  on it also asks for the callsign. A codeplug with its own callsign (e.g. a club station)
  needs no expert mode: change the callsign in its "Codeplug settings" tab, which is always
  shown. The new codeplug uses the global zones either way. A fixed station also gets its own
  geo-zone: as a global zone (so in every codeplug) without expert mode, only in the new codeplug
  with it.

To load a codeplug into the radio, right-click its tab → "Install codeplug…". cpgen generates it
if its files are not current and opens it on the "Actions" tab.

To give other radios the settings of one, right-click the source codeplug's tab → "Copy
settings to…". Tick one or more target codeplugs and the sections (codeplug settings, device
defaults, zones, contacts, talkgroups, APRS talkgroups, manual channels); the dialog shows for
each section whether the source has its own settings there or uses the global ones. Codeplug
settings and device defaults are not ticked at first, because they usually belong to one radio.
Only the ticked sections are replaced. The targets' callsign, device ID, manufacturer, model,
DMR ID and APRS settings always stay.

## Command line

Every download package also contains the command line `cpgen-cli` (`cpgen-cli.exe` on
Windows), next to the GUI program `cpgen` in the installation folder; the Linux packages
put it on the path as `/usr/bin/cpgen-cli`. Example (Windows, default installation folder):

```text
"%LOCALAPPDATA%\Programs\cpgen\cpgen-cli.exe" --help
```

It reads the same configuration the GUI writes (`~/.config/cpgen/cpgen-config.yaml`),
builds every codeplug in it - one `<name>/` folder and one `<name>.zip` each, in the
configured `output_dir:` - and prints its progress. The exit code is 0 when all codeplugs
were built. "Expert mode" is taken from the configuration as well. So set things up once in
the GUI, then rebuild from a script or a scheduled task, for example to pick up new repeater
data. Options:

| Option | Effect |
| --- | --- |
| `--config FILE` | Use another configuration file. |
| `--output-dir DIR` | Write to another folder than `output_dir:`. |
| `--only CALLSIGN-DEVICE` | Build only this codeplug, e.g. `N0CALL-GD77`. |

From the source code (Python; the releases are built with 3.12) the same is
`python python/cpgen.py`:

```text
git clone https://github.com/criede/cpgen-radio.git
cd cpgen-radio
uv sync
uv run python python/cpgen.py
```

## Recommendations and AI assistants

A codeplug refused for exceeding a device limit gets an "Empfehlungen" tab in the viewer:
cpgen tries changes to the configuration, computes each one completely and shows the best
with their numbers and the exact change; "Übernehmen" loads one into the editor (undoable).
A generated codeplug gets "Platz nutzen" with proposals that use free space and keep a 10 %
reserve. No AI is needed for this. For Claude Desktop and other MCP clients the packages
also contain the MCP server `cpgen-mcp`, which offers the same functions to an assistant -
setup and details in [FEATURES.md](FEATURES.md#mcp-server-claude-desktop-and-other-assistants).

### Using the MCP server with AI tools

`cpgen-mcp` is a local MCP server over stdio: the AI tool starts it as a program on your
computer and talks to it through stdin/stdout. No network port, no account at cpgen, your
configuration never leaves the machine except for what the assistant itself sends to its
AI provider. Every tool below needs the same two things: the program path and, optionally,
`--config` with your configuration file.

Downloads: [Claude Desktop](https://claude.com/download) ·
[Claude Code](https://code.claude.com/docs/en/setup) ·
[VS Code](https://code.visualstudio.com/download) · [Cursor](https://cursor.com/downloads) ·
[ChatGPT Desktop](https://chatgpt.com/download) · [Codex CLI](https://github.com/openai/codex).

**The easy way: Tools > AI integration.** The dialog lists Claude Desktop, Claude Code,
VS Code (GitHub Copilot), Cursor and OpenAI Codex / ChatGPT Desktop, each with its download
link and whether it was found. "Set up" writes the entry shown below into that tool's own
configuration file - only the `cpgen` server, every other setting stays - after keeping the
original next to it (`<file>.before-cpgen.bak`; a marker when there was no file yet).
"Undo (restore original)" puts exactly that original back. A file that is not plain JSON
(VS Code allows comments) is left alone; add the entry by hand as below. The dialog then
lists what to do in the tool (quit it completely, restart, switch the server on) and
example questions to copy. "Assistant may generate codeplugs" off adds `--no-generate`.

![Tools > AI integration: the AI tools on the left, the file and the entry cpgen writes for Claude Desktop, the steps in the tool and example questions](assets/readme/gui-ai-integration.en.png)

Files the dialog writes (user scope, valid for every project):

| Tool | File | Entry |
| --- | --- | --- |
| Claude Desktop | Windows `%APPDATA%\Claude\claude_desktop_config.json` (Store version: under `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude`), macOS `~/Library/Application Support/Claude/`, Linux `~/.config/Claude/` | `mcpServers.cpgen` |
| Claude Code | `~/.claude.json` | `mcpServers.cpgen` |
| VS Code | Windows `%APPDATA%\Code\User\mcp.json`, macOS `~/Library/Application Support/Code/User/mcp.json`, Linux `~/.config/Code/User/mcp.json` | `servers.cpgen` with `"type": "stdio"` |
| Cursor | `~/.cursor/mcp.json` | `mcpServers.cpgen` |
| Codex / ChatGPT Desktop | `~/.codex/config.toml` (or `$CODEX_HOME`) | `[mcp_servers.cpgen]` |

**By hand** - the same entries, for a tool not in the list or a file the dialog leaves alone:

| Installed from | Program path |
| --- | --- |
| Windows installer | `C:\Program Files\cpgen\cpgen-mcp.exe` (per-user install: `%LOCALAPPDATA%\Programs\cpgen\cpgen-mcp.exe`) |
| Windows portable ZIP | `cpgen-mcp.exe` in the unpacked folder |
| Linux `.deb`/`.rpm` | `/usr/bin/cpgen-mcp` |
| macOS | `/Applications/cpgen.app/Contents/MacOS/cpgen-mcp` |
| Source checkout | `python python/cpgen_mcp.py` (command `python`, script as first argument) |

Without `--config` the server uses the file the GUI uses (`~/.config/cpgen/cpgen-config.yaml`).
`--no-generate` hides the generate tool, so the assistant can only read and propose.

**Claude Desktop** - Settings > Developer > Edit Config, add to `claude_desktop_config.json`,
restart Claude Desktop:

```json
{
  "mcpServers": {
    "cpgen": {
      "command": "C:\\Program Files\\cpgen\\cpgen-mcp.exe",
      "args": ["--config", "C:\\Users\\me\\.config\\cpgen\\cpgen-config.yaml"]
    }
  }
}
```

**Claude Code** - in a terminal (`--` separates Claude's options from the server's):

```text
claude mcp add cpgen -- "C:\Program Files\cpgen\cpgen-mcp.exe" --config "C:\Users\me\.config\cpgen\cpgen-config.yaml"
```

**VS Code (GitHub Copilot, agent mode)** - `.vscode/mcp.json` in a workspace, or "MCP: Open
User Configuration" for all workspaces; the root key is `servers`:

```json
{
  "servers": {
    "cpgen": {
      "type": "stdio",
      "command": "/usr/bin/cpgen-mcp",
      "args": ["--config", "/home/me/.config/cpgen/cpgen-config.yaml"]
    }
  }
}
```

**Cursor** - `~/.cursor/mcp.json` (all projects) or `.cursor/mcp.json` (one project), same
`mcpServers` form as Claude Desktop.

**OpenAI Codex CLI and ChatGPT Desktop** - Codex reads `~/.codex/config.toml`:

```toml
[mcp_servers.cpgen]
command = "/Applications/cpgen.app/Contents/MacOS/cpgen-mcp"
args = ["--config", "/Users/me/.config/cpgen/cpgen-config.yaml"]
```

or `codex mcp add cpgen -- <program path> --config <file>`. The ChatGPT desktop app adds
local servers under its MCP server settings (type STDIO, same command and arguments) and
shares them with Codex; reports from 2026 say such local tools do not show up in every kind
of chat yet - if cpgen does not appear, use Codex. ChatGPT in the browser cannot start a
program on your computer: it only reaches MCP servers on the internet, so it does not work
with `cpgen-mcp`.

Then ask in plain words, for example "Why does my PD785 codeplug not fit?", "Which repeaters
around Bayreuth are missing and why?" or "Use the free space of DL9XMPL-Home". The assistant
shows each change as a diff and writes it only after you agree. Close the cpgen GUI, or
reload the file there (File > Reload Configuration), after the assistant changed the
configuration. Tool list and details: [FEATURES.md](FEATURES.md#mcp-server-claude-desktop-and-other-assistants).

The dependencies are in `pyproject.toml`, pinned with hashes in `uv.lock`
([uv](https://docs.astral.sh/uv/)). Without uv: `pip install --group runtime` (pip 25.1 or
newer), then `python python/cpgen.py`.

The GUI from source: `python python/config_gui.py`. The coverage calculation is much faster
with its Rust helper: `cargo build --release` in `rust/` (optional; without it cpgen
calculates in Python). In VS Code, select the Python interpreter with the project's
dependencies, then choose `cpgen: GUI` or `cpgen: CLI` under Run and Debug and press F5.
These launch configurations require the Python Debugger extension and build the Rust release
with Cargo before starting.

## Reporting problems

First decide where the problem belongs:

| Problem | Where to report it |
| --- | --- |
| A repeater's data is wrong (frequency, offset, tone, QRT) | Not to cpgen: at the source, with "Correct data" in the source comparison - see [How the data is checked and merged](#how-the-data-is-checked-and-merged). Then every user of that source gets it right. |
| An OV round-table frequency or an Ortsverband's centre is wrong or missing | As a cpgen issue - the DOK list ships with cpgen (see [Built-in data](#built-in-data)). |
| cpgen does something wrong, crashes, or you miss a feature | As a cpgen issue. |

**How to open an issue:**

1. You need a free GitHub account.
2. Open [github.com/criede/cpgen-radio/issues](https://github.com/criede/cpgen-radio/issues) and search whether the problem is already
   reported; if so, add what you know there instead of opening a new one.
3. Otherwise click "New issue". One problem per issue; a title that says what is wrong
   (e.g. "AnyTone 878: zone +BAYREUTH missing after generating").
4. Write in English or German, and include:
   - the cpgen version (the release, e.g. `v0.0.9`, from the download's file name), your
     operating system, and whether you used the GUI or `cpgen-cli`;
   - the manufacturer and model selected in the codeplug;
   - what you did step by step, what you expected, and what happened instead;
   - the log: `generate.log` in the codeplug's output folder (also inside its zip file; in
     the GUI the "Log" tab of the codeplug viewer). For a problem with the background
     calculation, the text from "Show background log";
   - a screenshot, for a problem in the GUI;
   - for data: the Ortsverband or repeater (DOK, callsign, frequency) and a reference - e.g.
     the Ortsverband's web page that names its frequency.
5. Attach your `cpgen-config.yaml` only if it is needed to reproduce the problem, and only
   **after removing** your API tokens (`api_token`, `api_key`) and your name and email
   address (`operator_name`, `operator_email`) - an issue is public.

A fix in the DOK list or in cpgen itself needs a developer and reaches you with the next
release; the update check tells you when it is out. An update downloaded there is checked
against the release's SHA-256 checksum and discarded if it does not match.

## Further documentation

- [QUICKSTART.md](QUICKSTART.md) - from download to a first codeplug.
- [FEATURES.md](FEATURES.md) - individual features in detail: qdmr export, VR-N76 Bluetooth
  programming, source conflicts, generation progress, contacts and Last Heard, map, Radio
  Horizon model, AnyTone optional settings.
- [TODO.md](TODO.md) - roadmap.

## Contributing / AI agents

See [AGENTS.md](AGENTS.md) for repo conventions, [ARCHITECTURE.md](ARCHITECTURE.md) for how
the pieces fit together, and [DECISIONS.md](DECISIONS.md) for why they fit together that
way. [CHANGELOG_AI.md](CHANGELOG_AI.md) tracks AI-assisted changes.

## Disclaimer

cpgen is free software, provided "as is" and not fully tested. It may contain errors, and the
repeater data it uses comes from third parties and may be wrong, incomplete or out of date.
To the extent permitted by applicable law, there is no warranty of any kind, express or
implied, including fitness for a particular purpose (GPL v3, sections 15 and 16).

You use cpgen and everything it generates at your own risk. Before you load a codeplug into a
radio or transmit, check it yourself. You alone are responsible for operating your radio
lawfully: only on frequencies, with powers and in modes your licence or the applicable rules
permit. cpgen gives no legal advice; its notes on regulations are information without
guarantee.

To the extent permitted by law, the authors are not liable for any damage arising from the
use of cpgen, including damage to radios, data loss or regulatory consequences. Liability
that cannot be excluded by law (in particular for intent, gross negligence, and injury to
life, body or health) remains unaffected.

## License

cpgen is licensed under the GNU General Public License v3 ([LICENSE](LICENSE)).
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) names the software, data and formats of
others that it ships or builds on; every package also carries their license texts
(`THIRD_PARTY_LICENSES.txt`, also under Help > About cpgen Radio > "Third-party licenses…").
