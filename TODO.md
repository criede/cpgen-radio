# cpgen Roadmap

The living task list/roadmap for cpgen - moved out of `README.md` (which stays focused on
setup/API information) into its own file. Check items off when they are implemented; add
new ones under the appropriate category, or create a new category when necessary.

## Scan Lists & Roaming

- [x] Fix: the main-window scan-list display showed only a bare count rather than a fraction, bar graph, and percentage (now separate "Scan lists" / "Maximum channels per scan list" columns with bars).
- [ ] Document how geo-zones are selected automatically as scan lists (see `cpgen-config.yaml.example` and the docstrings in `codeplug.py`).
- [ ] Checkbox to suppress automatic scan-list generation altogether.
- [x] Visualize roaming zones on the map.
- [x] Split large roaming zones like geo-zones (waypoint type only), after country splitting.
- [x] Option to split large waypoint geo-zones by country before further splitting them for size limits.

## Geo-Zones

- [ ] Allow zones to be disabled so they are not generated without having to delete them.
- [ ] Allow global geo-zones to be enabled individually per codeplug. A zone created in a codeplug is created globally, then, after confirmation, enabled either everywhere or only in the current codeplug. Remove local geo-zones while retaining local zone settings.
- [ ] Refactor the zone model: classes for a geo-zone, a geo-zone country segment, and a geo-zone segment.
- [ ] Define the behavior when a waypoint zone leaves a country and later re-enters it.

## License-Free Zones (PMR/Freenet/LPD/Marine)

- [ ] Replace the shared license-free scan-list button with freely selectable combinations of individual scan lists (for example, PMR446 + Freenet without LPD433).
- [ ] Optionally combine selected PMR/Freenet/LPD zones (as scan lists were combined previously).
- [ ] Do not render license-free zone labels in bold.

## Map

- [ ] Open the zone editor directly from the map by clicking a zone.
- [ ] Make a repeater the centre of a zone.
- [ ] Set a zone centre by selecting it on the map.
- [ ] Enable the map mouse wheel only after an active click, so scrolling the window does not accidentally zoom the map.
- [ ] When selecting split geo-zones, channels are shown and hidden correctly, but the zone drawing still shows the whole unsplit zone.
- [ ] Separate list boxes for geo-zones and roaming zones in the map overview.
- [x] Show every mode/network channel combination in a distinct colour and update the legend.
- [ ] Apply repeater point colours to their labels too.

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
- [ ] Fix duplicate channels caused by sources reporting the same repeater's RX/TX pair in
  opposite directions (confirmed for DM0BT: radioid.net/BrandMeister has 439.875/430.475,
  repeatermap.de has 430.475/439.875). Decide whether to normalize the pair only when the
  callsign and the unordered frequency pair agree, without collapsing genuinely distinct
  same-callsign channels.

## Miscellaneous

- [ ] Translations, selected automatically by operating system or manually.
- [ ] Enable copy/paste in the generation log.
- [ ] Add a comment to OV frequencies: they are automatically included in geo-zones, where they may result in a scan list.
- [ ] Add a button to open the codeplug directory in the codeplug viewer.
- [ ] Make the codeplug directory configurable; default to Documents.
- [x] Create installation icons (Windows installer/shortcuts, macOS `.app`/`.dmg`, Linux `.desktop`; see `assets/icon.png` and `build_portable.py`'s `build_icon()`).
- [ ] Show the logo in the application itself (window/taskbar icon at runtime, not only in installed builds) and in generated PDFs.
- [ ] Title: CPGen.Radio - Codeplug Generator for Amateur Radio.
- [ ] Rename the repository.
- [ ] Program radios without the manufacturer CPS: read, modify, and write.
- [ ] Support additional devices:
  - Hytera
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
