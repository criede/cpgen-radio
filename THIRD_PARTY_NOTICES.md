# Third-party notices

cpgen Radio is licensed under the GNU General Public License v3 ([LICENSE](LICENSE)). This
file names the work of others that cpgen ships or builds on. A package also carries
`THIRD_PARTY_LICENSES.txt`, made at build time (`python/third_party_licenses.py`). It holds
this file and the license text of every bundled Python package, of Python itself and of the
Rust worker's crates.

## Qt and PySide6

The interface uses Qt and PySide6 under the GNU Lesser General Public License v3
([LICENSES/LGPL-3.0.txt](LICENSES/LGPL-3.0.txt)). The Qt libraries stay separate files in the
package and can be replaced with compatible builds of your own. Source code:
<https://download.qt.io/official_releases/qt/> (Qt) and
<https://download.qt.io/official_releases/QtForPython/> (PySide6). Qt WebEngine contains
Chromium. Its third-party notices are listed at
<https://doc.qt.io/qt-6/qtwebengine-licensing.html>. The About dialog's "Über Qt" button
shows Qt's own license information.

## Bundled files

- **Leaflet 1.9.4** (`data/leaflet`), BSD-2-Clause, © 2010-2023 Volodymyr Agafonkin, © 2010-2011 CloudMade:
  `data/leaflet/LICENSE`.
- **APRS symbols** (`aprs-symbols-primary.png`, `aprs-symbols-alternate.png`), the sprite
  sheets of <https://github.com/OK-DMR/aprs-symbols> (MIT, © 2019 Marek Sebera). They are
  built from Heikki Hannikainen's (OH7LZB) set at <https://github.com/hessu/aprs-symbols>.
  Copyright there is per symbol (its COPYRIGHT.md). The symbols drawn by OH7LZB are
  CC BY-SA 2.0. The vectorized classic symbols (designed by G4IDE, KH4G and WA8LMF) are of
  unknown license. A few are brand logos of their owners.
- **AnyTone CSV templates** (`anytone_templates/`): the column headers and default values of
  an export of the AnyTone CPS, used so the CPS imports the files cpgen writes.

## Data cpgen ships

- **DARC-DOK.yaml**: the DOKs of the DARC (German amateur radio club) district and local
  club lists. Positions were refined with GeoNames (<https://www.geonames.org>,
  CC BY 4.0).
- **dok-reachable.json**: which repeaters reach each DOK cell. It holds only callsign, band and
  calculated path losses, derived from the repeater lists of BrandMeister, DF6AX, DL3EL, EchoLink,
  FM-Funknetz, HearHam, ircDDB, ÖVSV (CC BY 4.0), przemienniki.net, RadioID, SRAL,
  UKRepeater and USKA. Coverage was computed with the Copernicus DEM (below).
- **dok-neighbors.json**: the neighbourhood of the DOKs above, computed from their positions.
- **cept-frequencies.yaml**, **bandplans.yaml**: frequency plans, sources cited in the files.

## Data cpgen downloads

The About dialog and every generated PDF name the repeater sources a codeplug uses. Each
source's terms are in `python/repeater_sources.py`. Other downloads:

- **Copernicus DEM GLO-30**: produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014
  and © Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the European
  Union and ESA; all rights reserved. Used for the Radio Horizon coverage.
- **Natural Earth** country borders: public domain.
- **Map tiles**: OpenStreetMap contributors (ODbL), OpenTopoMap (CC BY-SA), CARTO and Esri,
  credited on every map.
- **Satellites**: AMSAT TLEs (<https://www.amsat.org>), SatNOGS DB (CC BY-SA 4.0,
  <https://db.satnogs.org>) and the AMSAT status reports (CC BY 4.0,
  <https://status.amsat.org>).

## Formats and protocols

cpgen writes and reads these formats with its own code. It follows their public
descriptions and source code:

- **qdmr** (GPL-3.0, <https://github.com/hmatuschek/qdmr>): the codeplug YAML schema and
  the APRS icon names.
- **[RadioFoundry](https://radiofoundry.org)** (MIT, © 2026 The [RadioFoundry](https://radiofoundry.org) Authors,
  <https://github.com/radiofoundry/radiofoundry>): the codeplug image records, the open
  firmware CPS protocol and the debug link (`radiofoundry_image.py`,
  `radiofoundry_cps.py`).
- **[OpenGD77](https://www.opengd77.com)** (<https://www.opengd77.com>): the CPS protocol and the custom data area.
- **benlink** (Apache-2.0): the VR-N76 Bluetooth protocol.
- **CPSProgrammer** (DL5MCC): the CSV column layout.
