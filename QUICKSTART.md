# cpgen Radio - Quick start

From download to a first codeplug in a few minutes. In the app: Help → Quick Start (F1). Background and details:
[README.md](README.md).

*Deutsche Fassung: [QUICKSTART.de.md](QUICKSTART.de.md)*

## 1. Download and install

Download the package for your system from the
[latest release](https://github.com/criede/cpgen-radio/releases/latest). You do not need
Python or anything else.

| System | File | How |
|---|---|---|
| Windows | `cpgen-windows-setup.exe` | Run it; cpgen then appears in the Start menu. |
| Windows, without installing | `cpgen-windows-portable.zip` | Unzip anywhere and start `cpgen.exe`. |
| macOS | `cpgen.dmg` | Open it and drag cpgen into Applications. |
| Debian, Ubuntu | `cpgen_..._amd64.deb` (pick your version) | `sudo apt install ./cpgen_*.deb` |
| openSUSE | `cpgen-....x86_64.rpm` | `sudo zypper install ./cpgen-*.rpm` |
| Linux, without installing | `cpgen-linux-portable.zip` | Unzip and start `cpgen`. |

## 2. First start: the wizard

cpgen uses the language of your operating system (German or English); change it under
**Tools → Language** (takes effect after a restart).

On the very first start cpgen opens the **New Codeplug Wizard** by itself. It asks two
things - no registration and no API key needed:

1. **Codeplug** - your callsign, a name for the radio, manufacturer and model.
2. **Home Ortsverband** - in Germany pick your DARC Ortsverband: you get a zone with the repeaters
   around it. Outside Germany pick "No Ortsverband / not in Germany"; you then get an example zone
   around Bayreuth, which you replace with your own place (see "Next steps"). Also choose whether this
   applies to this radio only ("Local - this device only") or to all codeplugs
   ("Global - all codeplugs"); the box "What
   happens?" shows the effect before you finish.

Click Next, then **Finish**: cpgen saves the configuration, downloads the repeater data and builds the
codeplug. The first run can take a few minutes, because it fetches the data and calculates
which repeaters you can reach.

You can start the wizard again at any time for another radio: **Tools → New Codeplug
Wizard**, or the same button in the toolbar.

## 3. Load it into the radio

The files are in `Documents/cpgen-Radio` in your home folder, one folder per codeplug (changeable in the
"General" tab). **Tools → View Codeplugs** shows them with a map, the channel lists and a
tab "Actions".

| Radio | How |
|---|---|
| AnyTone | Import into the AnyTone CPS (the `.LST` file loads the CSV set). |
| OpenGD77 firmware | Import the CSV files into the OpenGD77 CPS. |
| Hytera | Use the CPSProgrammer CSVs; on Windows the "Actions" tab can fill the Hytera CPS. |
| VGC VR-N76 | Send it over Bluetooth from the "Actions" tab. |
| qdmr users | `qdmr/codeplug.yaml` for the supported AnyTone and OpenGD77 models. |

Details: [FEATURES.md](FEATURES.md).

## 4. Next steps

- **Your own zones**: tab "Zones (global)" → geo-zones. A circle around home, an area
  around several places, or a route for a trip. How they are built and split:
  [README](README.md#how-zones-are-built-from-the-data).
- **Generate again** after changes: **Tools → Generate All Codeplugs**.
- **Check the conflicts** between the sources and report a correction where you know for
  sure what is right ("Correct data"):
  [README](README.md#how-the-data-is-checked-and-merged).
- **More repeaters**: later add API keys in the "General" tab (what an API key is:
  [README](README.md#information-sources)).
- **Expert mode** (General tab) shows per-codeplug overrides and the finer settings; you
  only need it for several radios with different settings:
  [README](README.md#expert-mode).
