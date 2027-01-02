# cpgen Radio - Quick start

From download to a first codeplug in a few minutes. In the app: Help → Quick Start (F1). Background and details:
[README.md](README.md).

*Deutsche Fassung: [QUICKSTART.de.md](QUICKSTART.de.md)*

> **Use at your own risk.** cpgen is not fully tested. Check every generated codeplug
> (frequencies, offsets, tones, power, transmit permissions) yourself before you load it into
> a radio or transmit with it. No warranty - see [Disclaimer](README.md#disclaimer).

## What cpgen needs from you

Your own situation: What is my callsign? Which radios do I have? Where am I usually? Which
Ortsverband do I belong to? Where do I travel? You set this in the GUI, which saves it in a
configuration file. From the GUI you then generate codeplugs that reflect your situation,
from current public repeater data. The wizard below asks for the first part; the rest
follows under "Next steps".

## 1. Download and install

Download the package for your system from the
[latest release](https://github.com/criede/cpgen-radio/releases/latest). You do not need
Python or anything else.

| System | Download (latest release) | How |
| --- | --- | --- |
| Windows | [`cpgen-windows-setup.exe`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-windows-setup.exe) | Run it; cpgen then appears in the Start menu. |
| Windows, without installing | [`cpgen-windows-portable.zip`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-windows-portable.zip) | Unzip anywhere and start `cpgen.exe`. |
| macOS, Apple Silicon (M1 and newer) | [`cpgen.dmg`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen.dmg) | Open it and drag cpgen into Applications. |
| macOS, Apple Silicon, without installing | [`cpgen-macos-portable.zip`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-macos-portable.zip) | Unzip and start `cpgen`. |
| macOS, Intel | [`cpgen-macos-intel.dmg`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-macos-intel.dmg) | Open it and drag cpgen into Applications. |
| macOS, Intel, without installing | [`cpgen-macos-intel-portable.zip`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-macos-intel-portable.zip) | Unzip and start `cpgen`. |
| Debian, Ubuntu | [Debian 12](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_debian-12_amd64.deb) · [Debian 13](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_debian-13_amd64.deb) · [Ubuntu 22.04](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_ubuntu-22.04_amd64.deb) · [Ubuntu 24.04](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_ubuntu-24.04_amd64.deb) · [Ubuntu 26.04](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_ubuntu-26.04_amd64.deb) | `sudo apt install ./cpgen_*.deb` |
| openSUSE | [Leap 16.0](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-opensuse-leap-16.0.x86_64.rpm) · [Tumbleweed](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-opensuse-tumbleweed.x86_64.rpm) | `sudo zypper install ./cpgen-*.rpm` |
| Linux, without installing | [`cpgen-linux-portable.zip`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-linux-portable.zip) | Unzip and start `cpgen`. |

Linux: the packages are for x86_64. Debian 12/13 and Ubuntu 22.04/24.04/26.04 use `.deb`,
openSUSE Leap 16.0 and Tumbleweed `.rpm`; select only the file matching your distribution.
The portable zip needs the same system libraries as the native package. Builds run on
Ubuntu 22.04; other distributions are not individually tested. Scope and build
instructions: [Linux packaging](packaging/linux/README.md).

macOS: cpgen needs **macOS 15 Sequoia or newer** - the versions Apple still maintains. Which
Mac you have: Apple menu → About This Mac; "Chip Apple M…" is Apple Silicon, "Processor …
Intel" is Intel.

**A download link shows "404" / "Not Found":** that package was not built for the latest
release - GitHub sometimes has no free macOS build machine. What to do:

- Open the [list of releases](https://github.com/criede/cpgen-radio/releases) and take the
  file from the newest release that has it (an update notice in cpgen then offers the newer
  version later).
- On Apple Silicon you can also take the Intel package. It runs through Apple's translator
  Rosetta 2, a little slower. If Rosetta is missing, macOS offers to install it on the first
  start - agree. Or in Terminal: `softwareupdate --install-rosetta --agree-to-license`.
  Apple keeps Rosetta for such apps only up to macOS 27, so this is a stopgap.

## 2. First start: the wizard

cpgen uses the language of your operating system (German or English); change it under
**Tools → Language** (takes effect after a restart).

On the very first start cpgen opens the **New Codeplug Wizard** by itself. It asks two
things - no registration and no API key needed:

1. **Codeplug** - your callsign, a name for the radio, manufacturer and model, and how you use
   it: mobile or handheld radio, or a fixed station that always stays at the same place.
2. **Home Ortsverband** (mobile or handheld radio) - in Germany pick your DARC Ortsverband: you get a zone with the repeaters
   around it. Outside Germany pick "No Ortsverband / not in Germany"; the new configuration
   then gets a demo zone of 20 km around your country's capital. It only demonstrates how
   it works - replace it with your own place (see "Next steps"). The box "What happens?"
   shows the effect before you finish. "Include neighbouring DOKs" widens the zone to the
   neighbouring Ortsverbände (degree 1, the default: all bordering ones, 2: their neighbours
   too, off: the Ortsverband alone); the page
   lists the Ortsverbände that come in and shows the zone's area on a map. It stays one zone,
   which saves zone slots in the radio. Every new configuration also gets the alphabetical
   country zones (e.g. "#DL DB0A-DB0F"), so every repeater of the country is on the radio.

   **Location of the fixed station** (fixed station) - type the coordinates
   (`49.4521, 11.0767`) or a 6-character locator (`JN59NK`), or click the place on the map, and
   choose the country. You get one zone with the nearest repeaters, nearest first, filled until
   it holds as many channels as the radio allows per zone.

![Wizard, page 1: callsign, device name, manufacturer and model](assets/readme/gui-wizard-1.en.png)
![Wizard, page 2: home Ortsverband, what will happen, and the neighbouring DOKs with a map of the zone's area](assets/readme/gui-wizard-2.en.png)
![Wizard, page 2 for a fixed station: coordinates or locator, map button, country, and what will happen](assets/readme/gui-wizard-station.en.png)

Click Next, then **Finish**: cpgen saves the configuration, downloads the repeater data and builds the
codeplug. The first run can take a few minutes, because it fetches the data and calculates
which repeaters you can reach.

You can start the wizard again at any time for another radio: **+** right of the codeplug tabs in the
"Codeplugs" tab, **Tools → New Codeplug Wizard**, or the same button in the toolbar. For a
further radio it asks only for device name, manufacturer, model and use, keeps your callsign and
uses the zones you already have; a fixed station adds its own zone to them. **File → New Configuration…** starts a
separate configuration (e.g. for a second operator): it asks for the file name first, then
runs the same wizard and saves the new configuration under that name.

## 3. Load it into the radio

The files are in `Documents/cpgen-Radio` in your home folder, one folder per codeplug (changeable in the
"General" tab). **Tools → View Codeplugs** shows them with a map, the channel lists and a
tab "Actions".

| Radio | How |
| --- | --- |
| AnyTone | Import into the AnyTone CPS: Tools → Import → Import from File List, pick the `.LST` file. The "Actions" tab lists the steps and the file. |
| [OpenGD77](https://www.opengd77.com) firmware | RT3S, MD-9600, DM-1701, MD-2017, GD-77, DM-1801, RD-5R: connect by USB and press "📡 Transfer codeplug" in the "Actions" tab. Otherwise import the CSV files into the [OpenGD77](https://www.opengd77.com) CPS (steps and folder in the "Actions" tab). |
| Hytera | Use the CPSProgrammer CSVs; on Windows the "Actions" tab can fill the Hytera CPS. |
| VGC VR-N76 | Send it over Bluetooth from the "Actions" tab. |
| [RadioFoundry](https://radiofoundry.org) firmware | Connect the radio by USB or programming cable ("Find port…" finds the right port by unplugging and replugging it) and press "📡 Transfer codeplug" in the "Actions" tab. Or open `radiofoundry-codeplug.yaml` in the [RadioFoundry](https://radiofoundry.org) Codeplug Editor (radiofoundry.org, Chrome or Edge). Over the network: [see below](#radiofoundry-over-the-network-ip). |
| qdmr users | `qdmr/codeplug.yaml` for the supported AnyTone and [OpenGD77](https://www.opengd77.com) models. |

Details: [FEATURES.md](FEATURES.md).

### RadioFoundry over the network (IP)

For a radio that is connected to a router or another computer instead of this one:

1. **Tools → View Codeplugs**, pick the codeplug, tab "Actions".
2. Choose **Network (IP)** as the port and enter the address:
   - **The radio itself is on the network** (USB network or PPP): only its IP address, without a port.
     It starts with `12.` and follows from the DMR ID. The USB network is switched on at the radio:
     Tools → USB network. The router needs a route to it and must let UDP port 3334
     through. If the radio still does not answer, switch on **masquerading (NAT)** on the interface
     to the radio (OpenWrt: Network → Firewall, zone of the interface), because the radio takes the
     codeplug only from the address of its direct neighbour. Its web server answers without that, too.
   - **The router passes the USB port on** (for example with ser2net): the router's address with the
     port, such as `192.168.1.1:4000`. This way fits radios whose firmware has no USB network, such
     as the AT-D578UV with its default firmware.
3. Press **Check device**. If the radio answers, press **📡 Transfer codeplug**.

Example for ser2net from version 4 on (`/etc/ser2net.yaml`); the device name can also be `/dev/ttyUSB0`:

```yaml
connection: &radio
    accepter: tcp,4000
    connector: serialdev,/dev/ttyACM0,115200n81,local
```

The connection has no password and no encryption: use it only in your own network or through a VPN,
and never open the port to the internet. UDP port 3334 is tested on a
real AT-D578UV, the serial server so far only with an emulated radio.

## 4. Next steps

![The "Codeplugs" tab: the map shows the channels actually generated, the zones on the left, the limits of the radio below](assets/readme/gui-codeplug-map.en.png)

- **More DOKs or whole Distrikte**: tab "DOK zones (Voronoi)" - besides your home
  Ortsverband, add further DOKs or entire Distrikte, from the list or by clicking the cells on
  the map; each becomes its own zone:
  [README](README.md#dok-and-distrikt-zones).
- **Your own zones**: tab "Zones (global)" → geo-zones. A circle around home, an area
  around several places, or a route for a trip. How they are built and split, and which
  one for what ("What to choose when"): [README](README.md#how-zones-are-built-from-the-data).
- **Generate again** after changes: **▶ Generate All Codeplugs** in the toolbar (highlighted), or only one
  codeplug with **▶ Generate Codeplug** next to it.
- **Check the conflicts** between the sources and report a correction where you know for
  sure what is right ("Correct data"):
  [README](README.md#how-the-data-is-checked-and-merged).
- **Many more repeaters with API keys**: RepeaterBook and repeatermap.de know many repeaters
  no other source lists. In a sample of 11 European countries (2026-12-25) almost a quarter
  of all repeaters came only from these two, nearly all from RepeaterBook: about half in
  Belgium and Romania, a third in Italy, a fifth in Germany, few in Austria, Poland and the
  Czech Republic (their national lists cover them). Most of them are repeaters in no network
  (a third of those), above all FM, D-Star and C4FM, on 2 m, 23 cm and 6 m more than on
  70 cm; DMR repeaters are almost all in the keyless sources already. How: request the
  key (RepeaterBook: register and ask for a token; repeatermap.de: apply by mail - see
  [README](README.md#repeater-sources-with-a-key)), paste it into the source's field in the
  "General" tab and tick "Active" - in a new configuration these sources are off. What an
  API key is: [README](README.md#api-keys).
- **More radios** with the same settings and zones: "+" right of the codeplug tabs in the "Codeplugs"
  tab - no expert mode needed; every codeplug uses the global zones. An FM-only or DMR-only
  radio automatically gets only the channels it can use. A different callsign (e.g. a club
  station) is changed in the codeplug's "Codeplug settings" tab - also without expert mode.
- **Expert mode** (General tab; off in a new configuration) shows per-codeplug overrides
  and the finer settings; you only need it when radios need different settings or zones:
  [README](README.md#expert-mode).

## 5. Optional: ask an AI assistant

cpgen already shows proposals without any AI ("Empfehlungen" / "Platz nutzen" in the
viewer). If you use Claude, ChatGPT, VS Code, Cursor or Codex, they can also work with your
configuration through the included program `cpgen-mcp`: explain why a codeplug does not
fit, propose changes, generate. Nothing changes without your OK.

Easiest way: **Tools > AI integration** in cpgen. Pick your tool, click "Set up" (the
original file is backed up; "Undo" restores it), then follow the steps shown there - for
example quit and restart Claude Desktop. Downloads: [Claude Desktop](https://claude.com/download) ·
[Claude Code](https://code.claude.com/docs/en/setup) ·
[VS Code](https://code.visualstudio.com/download) · [Cursor](https://cursor.com/downloads) ·
[ChatGPT Desktop](https://chatgpt.com/download) · [Codex CLI](https://github.com/openai/codex).

By hand instead, Claude Desktop on Windows: Settings > Developer > Edit Config, paste this
into `claude_desktop_config.json`, restart Claude Desktop:

```json
{
  "mcpServers": {
    "cpgen": { "command": "C:\\Program Files\\cpgen\\cpgen-mcp.exe" }
  }
}
```

Then ask, for example "Why does my codeplug not fit into the radio?". Other tools, Linux and
macOS paths: [README](README.md#using-the-mcp-server-with-ai-tools). After the assistant
changed the configuration, close cpgen or use File > Reload Configuration.
