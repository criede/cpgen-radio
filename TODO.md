# cpgen Roadmap

The living task list/roadmap for cpgen - moved out of `README.md` (which stays focused on
setup/API information) into its own file. Check items off when they are implemented; add
new ones under the appropriate category, or create a new category when necessary.

## Scan Lists & Roaming

- [x] Fix: the main-window scan-list display showed only a bare count rather than a fraction, bar graph, and percentage (now separate "Scan lists" / "Maximum channels per scan list" columns with bars).
- [ ] Document how geo-zones are selected automatically as scan lists (see `cpgen-config.yaml.example` and the docstrings in `codeplug.py`).
- [x] Visualize roaming zones on the map.
- [x] Split large roaming zones like geo-zones (waypoint type only), after country splitting.
- [x] Option to split large waypoint geo-zones by country before further splitting them for size limits.

## Hytera CPS Automation (`hytera_automation.py`)

- [ ] IP Multisite connect ist nicht bei allen Kanälen an, deshalb funktioniernen die Roamingzonen nicht. Beim prüfen der Channels anschalten. Oder geht das vielleicht in der xls?- [ ] Eintragen der Channels in die Roamingzonenen erst, wenn die Channels nicht nur importiert, sondern auch geklickt sind, damit IP Multi Site Connect, Roam list und Auto Start Roam dann schon an sind. 
- [ ] Das Listenelement Selected kann man nicht aus einer Roamingzone entfernen. Einfach drinlassen.

- [ ] aus irgendeinem Grund landen FM-Kanäle in der Roaminglist. Das kann der CPS nicht einfügen. Keine FM-Kanäle in die Roamingchannels schreiben.
- [ ] Kontakte werden immer neu per XLS importiert, auch wenn sie eigentlich unverändert sind. warum? Debug-Ausgabe: Welcher Vergleich hat das verursacht. 
- [x] Digital Channel sync (overwrite-existing/add-extra/delete-extra, skip-if-already-correct),
  including Slot Operation/Pseudo Trunk Designated TX/IP Multi-site Connect.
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
- [ ] Scan List sync - channels must exist before their Scan List references; place this
  after the combined Digital/Analog native import and before Zone sync. Exact mechanism and
  mapping still need to be discussed before implementing.
- [ ] receive only kanäle wieder reaktivieren. das hatten wir vorher deaktiviert, weil nicht klar war, wie das geht. Man kann aber rx only sowohl beim xls import setzen als auch in der oberfläche in den Kanaleinstellungen klicken. Beim überprüfen der Einstellungen im Kanal muss das auch geprüft und korrigiert werden.

## Geo-Zones

- [ ] Allow zones to be disabled so they are not generated without having to delete them.
- [ ] Allow global geo-zones to be enabled individually per codeplug. A zone created in a codeplug is created globally, then, after confirmation, enabled either everywhere or only in the current codeplug. Remove local geo-zones while retaining local zone settings.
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
- [ ] Define the behavior when a waypoint zone leaves a country and later re-enters it.

## License-Free Zones (PMR/Freenet/LPD/Marine)

- [x] Replace the shared license-free scan-list button with freely selectable combinations of individual scan lists (for example, PMR446 + Freenet without LPD433).
- [x] Optionally combine selected PMR/Freenet/LPD zones (as scan lists were combined previously).
- [x] Do not render license-free zone labels in bold.

## Map

- [ ] Open the zone editor directly from the map by clicking a zone.
- [ ] Make a repeater the centre of a zone.
- [ ] Set a zone centre by selecting it on the map.
- [ ] Enable the map mouse wheel only after an active click, so scrolling the window does not accidentally zoom the map.
- [ ] When selecting split geo-zones, channels are shown and hidden correctly, but the zone drawing still shows the whole unsplit zone.
- [x] Separate list boxes for geo-zones and roaming zones in the map overview.
- [x] Show every mode/network channel combination in a distinct colour and update the legend.
- [x] Apply repeater point colours to their labels too.

## Codeplug PDF Documentation

- [ ] Generate a PDF documenting the codeplug:
  - Overview map of all included channels without callsign labels.
  - One page per geo-zone, scan list, and roaming zone, with maps both with and without callsign labels.
  - Choose page orientation for the best result.
  - Tables of all zones, geo-zones, and roaming zones.
  - A table of channels not shown on any map.
  - A table of all channels including frequencies, location (GPS and place), colour code/tone, and zone membership.
  - Where supported, make button assignments, auto-offset, etc. programmable and include them in the documentation, with sensible defaults in the example config.

## Bugs & Open Questions

- [ ] Why are many talkgroups not detected although they appear statically mapped on a repeater - or are they not actually static? What causes generation errors?
- [x] Fix duplicate channels caused by sources reporting the same repeater's RX/TX pair in
  opposite directions (confirmed for DM0BT: radioid.net/BrandMeister has 439.875/430.475,
  repeatermap.de has 430.475/439.875). Normalize only when the callsign and unordered
  frequency pair agree, without collapsing genuinely distinct same-callsign channels.

## Miscellaneous

- [ ] Translations, selected automatically by operating system or manually.
- [ ] Enable copy/paste in the generation log.
- [ ] Add a comment to OV frequencies: they are automatically included in geo-zones, where they may result in a scan list.
- [x] Make the codeplug directory configurable; default to Documents/cpgen-Radio.
- [x] Create installation icons (Windows installer/shortcuts, macOS `.app`/`.dmg`, Linux `.desktop`; see `assets/icon.png` and `build_portable.py`'s `build_icon()`).
- [ ] Show the logo in the application itself (window/taskbar icon at runtime, not only in installed builds) and in generated PDFs.
- [X] Title: CPGen.Radio - Codeplug Generator for Amateur Radio.
- [X] Rename the repository.
- [ ] Program radios without the manufacturer CPS: read, modify, and write.
- [ ] Support additional devices:
  - Yaesu C4FM
  - Yaesu all-mode transceivers
  - IC-705
  - IC-9700
  - IC-7610
  - VR-N76
  - DG G7
  - IC-E92D (D-Star)

## About Menu, Updates & Documentation

- [ ] About menu with an update feature: check GitHub on application startup and on request for a new version, then offer download and installation.
- [ ] Show the roadmap in the About menu.
- [ ] Publish documentation in the GitHub wiki and include it as a PDF; make both available from the About menu.
