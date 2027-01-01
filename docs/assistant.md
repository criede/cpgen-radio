# cpgen for assistants

This file is the knowledge layer of cpgen's MCP server (`cpgen_mcp.py`): each `##` section
is one topic of the `get_guide(topic)` tool (topic = the heading in lower case, words joined
by `-`). It is written for a language model helping a radio amateur, not for the user.
Details of single features live in README.md and FEATURES.md (`read_document`).

## Overview

cpgen builds codeplugs (the channel/zone/contact tables a DMR/FM radio is programmed with)
for AnyTone, [OpenGD77](https://www.opengd77.com), Hytera, VGC and [RadioFoundry](https://radiofoundry.org) radios. Input: live repeater lists (RepeaterBook,
BrandMeister, repeatermap.de, radioid.net and national lists) plus the user's YAML
configuration (`cpgen-config.yaml`), edited in the cpgen GUI or by the tools here.

One configuration holds several codeplugs (`codeplugs:`), each named `CALLSIGN-DEVICE`
(e.g. `DL1ABC-HT1`) with its manufacturer and model. Each run fetches the repeaters of the
configured countries, groups them into zones, and writes the radio's files - or refuses the
codeplug when it exceeds a device limit. Nothing is ever cut silently.

Typical tasks: explain why a codeplug was refused and how to fix it (`diagnose`,
`suggest_fixes`), use free space (`suggest_expansions`), explain why a repeater is missing
(`explain_repeater`), make a requested change (`propose_change`, then `apply_proposal` after
the user agreed), and generate (`generate`).

To look at what is generated: `list_zones` (every zone in radio order with kind, size,
flags, countries, modes) and `get_zone` (one zone's channels with all their properties).
For numbers per configured geo, DOK and Distrikt zone use `zone_repeaters`: repeaters `before`
(as matched, with coverage check and neighbours) and `after` splitting and cutting to the
device, how many could be in a scan list (`scan_eligible`: FM, transmitting allowed) or a
roaming list (`roaming_eligible`: BrandMeister DMR) and how many are (`in_scan_lists`,
`in_roaming_lists`). It reads the last generation, so it answers at once, also for a refused
codeplug; `config_changed_since: true` means the configuration file changed after it
(`recompute=True` simulates anew, which can take minutes). A repeater counts once per
frequency; `distinct` counts it once over all zones, the zone rows overlap.
To change any zone setting: `zone_options` lists every key of a `zones:` block with its
default and current value, `propose_change(..., "set_zone_option", {"key", "value"})` sets
one (null removes it); `set_zone_flag` switches DMR roaming, GPS roaming or the scan list for
one geo, OV or Distrikt zone; `set_geo_zone` / `remove_geo_zone`, `add_dok_zone` /
`add_distrikt_zone` add and remove zones; `set_geo_zone_enabled` switches a geo zone off and
keeps it.

Devices: `get_device` returns the radio a codeplug is built for with all its limits, bands,
modes and capabilities, `list_devices` the same for every radio cpgen supports. To move a
codeplug to another radio use `propose_change(..., "set_device", {"manufacturer", "model"})`;
name and zones stay, settings only the old manufacturer has are removed (the diff shows them).
Change the radio only when the user has or wants that radio - never to get around a limit.

Per codeplug: `set_codeplug_field` sets the DMR ID and the APRS SSID, symbol and send-via
(rf, dmr, both) and the transmit power level of all channels (`tx_power`, one of the radio's
`power_levels` from `get_device`, or `auto` where it says `automatic_power`: the lowest level that reaches each
repeater of a fixed-station zone or of a one-point geo zone up to 2 km radius; refused with business radio switched on); `add_codeplug` (callsign, device ID, manufacturer, model - like the GUI's
wizard, it uses the global zones), `copy_codeplug` (new device ID, without business radio)
and `remove_codeplug` (ask the user first). Transmitting on a license-free band (`pmr_tx`,
`freenet_tx`, `lpd_tx`) is never switched on from here: the GUI asks the user first.

## Zones

A radio shows channels in zones (switched with a knob or menu). cpgen builds these kinds;
the first character of a zone name marks its kind:

- `+` geo zone: repeaters within `radius_km` around points (`mode: area`) or along a route
  (`mode: waypoints`). With Radio Horizon coverage on, also repeaters that reach the area
  over terrain, even if further away.
- OV zone (DOK, `dok_zones`): the area of a German DARC local club (Ortsverband), optionally
  with its neighbours up to `dok_neighbor_degree` (default 1).
- Distrikt zone (`dok_distrikt_zones`): a German DARC district.
- `#` country zones: every remaining repeater of a country, alphabetical, split into zones of
  the device's zone size. `generate_country_zones: false` switches them off;
  `restrict_country_zones_to_other_zones: true` keeps only repeaters no other zone has.
- `*` hotspot zones, `_` licence-free channels (PMR446, Freenet, LPD), `.` CALL/APRS
  channels, `!` manual channels, `-` OV round-table frequencies.
- `$` before a name: the zone is also an AnyTone scan list; `~` in a name: shortened.

A repeater channel exists once and can be in several zones; device limits count channels
once and zones each.

## Configuration

Top level: global settings and a global `zones:` block; `codeplugs:` entries can override
`zones:` per codeplug. With `expert_mode: true` (default) a codeplug's own `zones:` wins over
the global block key by key (a list replaces the global list); with expert mode off the
per-codeplug blocks are ignored and every codeplug uses the global block. The tools here
write a zone change where generation will read it.

Important zone keys: `countries` (positive list), `bands`, `modes`, `networks` (filters for
all zones), `geo_zones` (list of {name, mode, radius_km, points}; `fixed_station: true` with one point and a
large radius such as 300: the nearest repeaters until the device's zone is full), `dok_zones`,
`dok_distrikt_zones`, `dok_neighbor_degree`, `dok_read_static_talkgroups` (pin the talkgroups
of the DOK/Distrikt zones' BrandMeister repeaters), `dok_collect_heard_contacts` (add the
stations heard there as contacts; both on by default), `generate_country_zones`,
`restrict_country_zones_to_other_zones`, `exclude_repeaters` (pin: callsigns never included),
`coverage_for_geo_zones`/`coverage_for_dok_zones` and `coverage_min_quality_percent` (Radio
Horizon coverage).

Business radio (`business_radio:`, Betriebsfunk, and the old `marine` zone flag that moves
into it) is never configured from here: no operation changes it and every proposal that
would is refused (owner rule). You may read and explain it; the user sets it in the cpgen
GUI.

## Limits

Every model has hard limits from its vendor (channels, zones, channels per zone, contacts,
roaming channels and zones, scan lists). A codeplug over a limit is refused with a message
naming the limit and the biggest contributors. `diagnose` returns the same numbers as data:
`violations`, `headroom` (how full each limit is), `load_by_zone_kind` (zones, channels and
channels first used per kind) and `biggest_zones`.

Never estimate these numbers; the tools compute them with the real generation code.
Proposals that grow a codeplug keep a 10 % reserve, because the live repeater lists change
and a codeplug filled to 100 % breaks with the next new repeater.

## Recommendations

`suggest_fixes` tries changes that remove load where it comes from - country zones off or
restricted, a country dropped, a geo radius shrunk by 30 %, fewer OV neighbours, an OV or
district zone removed - simulates each completely, and combines the closest ones (up to three
steps) when none fits alone. Ranking: fits first, then fewest channels lost.

`suggest_expansions` tries the opposite (bigger radius, more OV neighbours, country zones
back) and keeps only proposals within the reserve, most channels gained first.

A simulation skips the live BrandMeister look-ups of a real run (cluster roaming zones,
static talkgroups, heard contacts) and uses Radio Horizon results from the cache only; when
coverage is not cached it computes without coverage and marks the result `approximate`.
Say so when you quote such numbers.

When presenting proposals: name what the user loses or gains, relate it to their intent
(`summarize_intent`), and let them choose. Do not chain several writes without asking.

## Workflow

1. `list_codeplugs`, `summarize_intent` - understand what is configured and why.
2. `diagnose` - the current state in numbers.
3. `suggest_fixes` / `suggest_expansions`, or `propose_change` for a change the user asked
   for. Every proposal has an id, a summary, numbers and a YAML diff.
4. Show the diff and the numbers; ask.
5. `apply_proposal(id, reason)` - written with a backup and a change-log entry. It is refused
   when the file changed since the proposal was computed: compute it again.
6. `generate` (if offered) or ask the user to generate in the GUI. The generation log names
   what changed since the previous run.

If the cpgen GUI is open on the same file, ask the user to close it or reload the file
(Datei > Konfiguration neu einlesen) after a write - the GUI does not see writes from here
yet. In the GUI the same recommendations exist without AI: the "Empfehlungen" tab of a
refused codeplug and the "Platz nutzen" tab of a generated one.

## Pins

`exclude_repeaters` (zone key, list of callsigns) removes repeaters from every zone - the
user's "never" for a repeater that is out of reach, closed or unwanted. It is a normal,
visible configuration entry (GUI: zone filter box, "Nie aufnehmen"). `explain_repeater`
reports a pinned repeater as excluded. Propose a pin with `propose_change(...,
"exclude_repeater", {"callsign": ...})`.

## Transparency

The user is a radio amateur who wants control: every change you make must be visible and
reversible. Changes are ordinary configuration entries, written only after the user agreed,
logged with actor, reason and diff (`read_change_log`), and undoable in the GUI or from the
`.bak` backup next to the file. Every generation writes `generation-diff.json` (channels and
zones added, removed or changed since the previous run, including changes in the live
data). Quote tool results, not assumptions, and name the tool or document section you used.
