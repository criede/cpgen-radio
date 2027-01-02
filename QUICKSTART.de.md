# cpgen Radio - Schnellstart

Vom Download zum ersten Codeplug in wenigen Minuten. Im Programm: Hilfe → Schnellstart (F1). Hintergründe und Einzelheiten:
[README.de.md](README.de.md).

*English version: [QUICKSTART.md](QUICKSTART.md)*

> **Nutzung auf eigenes Risiko.** cpgen ist nicht vollständig getestet. Jeden erzeugten
> Codeplug (Frequenzen, Ablagen, Töne, Leistung, Sendeerlaubnis) vor dem Laden ins Gerät und
> vor dem Senden selbst prüfen. Keine Gewähr - siehe [Haftungsausschluss](README.de.md#haftungsausschluss).

## Was cpgen von dir wissen will

Die eigene Situation: Was ist mein Rufzeichen? Welche Geräte habe ich? Wo halte ich mich
normalerweise auf? Zu welchem Ortsverband gehöre ich? Wo bin ich unterwegs? Das stellt man
über die GUI ein; sie speichert es in einer Konfigurationsdatei. Über die GUI erzeugt man
daraus Codeplugs, die die eigene Situation widerspiegeln - aus aktuellen öffentlichen
Relaisdaten. Den ersten Teil fragt der Assistent unten ab; der Rest folgt unter „Wie es
weitergeht“.

## 1. Herunterladen und installieren

Das Paket für das eigene System aus dem
[neuesten Release](https://github.com/criede/cpgen-radio/releases/latest) herunterladen.
Python oder anderes braucht man nicht.

| System | Download (neuester Release) | So geht's |
| --- | --- | --- |
| Windows | [`cpgen-windows-setup.exe`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-windows-setup.exe) | Ausführen; cpgen steht danach im Startmenü. |
| Windows, ohne Installation | [`cpgen-windows-portable.zip`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-windows-portable.zip) | Irgendwohin entpacken und `cpgen.exe` starten. |
| macOS, Apple Silicon (M1 und neuer) | [`cpgen.dmg`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen.dmg) | Öffnen und cpgen in „Programme“ ziehen. |
| macOS, Apple Silicon, ohne Installation | [`cpgen-macos-portable.zip`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-macos-portable.zip) | Entpacken und `cpgen` starten. |
| macOS, Intel | [`cpgen-macos-intel.dmg`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-macos-intel.dmg) | Öffnen und cpgen in „Programme“ ziehen. |
| macOS, Intel, ohne Installation | [`cpgen-macos-intel-portable.zip`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-macos-intel-portable.zip) | Entpacken und `cpgen` starten. |
| Debian, Ubuntu | [Debian 12](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_debian-12_amd64.deb) · [Debian 13](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_debian-13_amd64.deb) · [Ubuntu 22.04](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_ubuntu-22.04_amd64.deb) · [Ubuntu 24.04](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_ubuntu-24.04_amd64.deb) · [Ubuntu 26.04](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen_ubuntu-26.04_amd64.deb) | `sudo apt install ./cpgen_*.deb` |
| openSUSE | [Leap 16.0](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-opensuse-leap-16.0.x86_64.rpm) · [Tumbleweed](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-opensuse-tumbleweed.x86_64.rpm) | `sudo zypper install ./cpgen-*.rpm` |
| Linux, ohne Installation | [`cpgen-linux-portable.zip`](https://github.com/criede/cpgen-radio/releases/latest/download/cpgen-linux-portable.zip) | Entpacken und `cpgen` starten. |

Linux: Die Pakete sind für x86_64. Debian 12/13 und Ubuntu 22.04/24.04/26.04 nutzen `.deb`,
openSUSE Leap 16.0 und Tumbleweed `.rpm`; nur die zur Distribution passende Datei wählen. Das
portable Zip braucht dieselben Systembibliotheken wie das native Paket. Gebaut wird auf
Ubuntu 22.04; andere Distributionen werden nicht einzeln getestet. Umfang und Bauanleitung:
[Linux-Paketierung](packaging/linux/README.md) (englisch).

macOS: cpgen braucht **macOS 15 Sequoia oder neuer** - die Versionen, die Apple noch pflegt.
Welcher Mac: Apfel-Menü → Über diesen Mac; „Chip Apple M…“ ist Apple Silicon, „Prozessor …
Intel“ ist Intel.

**Ein Download-Link zeigt „404“ / „Not Found“:** Dieses Paket wurde für den neuesten Release
nicht gebaut - GitHub hat manchmal keine freie macOS-Baumaschine. Was tun:

- Die [Liste der Releases](https://github.com/criede/cpgen-radio/releases) öffnen und die Datei
  aus dem neuesten Release nehmen, der sie hat (die Update-Meldung in cpgen bietet die neuere
  Version später an).
- Auf Apple Silicon geht auch das Intel-Paket. Es läuft über Apples Übersetzer Rosetta 2,
  etwas langsamer. Fehlt Rosetta, bietet macOS beim ersten Start die Installation an -
  zustimmen. Oder im Terminal: `softwareupdate --install-rosetta --agree-to-license`. Apple
  hält Rosetta für solche Apps nur bis macOS 27 bereit, das ist also eine Notlösung.

## 2. Erster Start: der Assistent

cpgen übernimmt die Sprache des Betriebssystems (Deutsch oder Englisch); ändern unter
**Tools → Sprache** (wirkt nach einem Neustart).

Beim allerersten Start öffnet cpgen von selbst den **Neuer-Codeplug-Assistenten**. Er fragt
zwei Dinge - ohne Anmeldung und ohne API-Schlüssel:

1. **Codeplug** - Rufzeichen, ein Name für das Gerät, Hersteller und Modell, dazu der Einsatz:
   Mobil- oder Handfunkgerät oder eine Feststation, die immer am selben Ort steht.
2. **Heimat-DOK** (Mobil- oder Handfunkgerät) - in Deutschland den eigenen DARC-Ortsverband wählen: Man bekommt eine
   Zone mit den Relais drumherum. Außerhalb Deutschlands „Kein DOK / nicht in Deutschland“
   wählen; dann bekommt die neue Konfiguration eine Demo-Zone von 20 km um die Hauptstadt des
   Landes. Sie dient nur der Vorführung - durch den eigenen Ort ersetzen (siehe „Wie es
   weitergeht“). Der Kasten „Was passiert?“ zeigt die Wirkung vor dem Abschluss. „Nachbar-DOKs
   einbeziehen“ erweitert die Zone um die benachbarten Ortsverbände (Grad 1, voreingestellt:
   alle angrenzenden, 2: auch deren Nachbarn, aus: nur der Ortsverband selbst); die Seite listet die hinzukommenden Ortsverbände auf
   und zeigt das Gebiet der Zone auf einer Karte. Es bleibt eine Zone, das spart Zonenplätze im
   Gerät. Jede neue
   Konfiguration bekommt außerdem die alphabetischen Länder-Zonen (z. B. „#DL DB0A-DB0F“), damit alle
   Relais des Landes im Gerät sind.

   **Standort der Feststation** (Feststation) - die Koordinaten (`49.4521, 11.0767`) oder einen
   6-stelligen Locator (`JN59NK`) eintippen oder den Ort auf der Karte anklicken und das Land
   wählen. Man bekommt eine Zone mit den nächstgelegenen Relais, das nächste zuerst, gefüllt bis
   zur Kanalzahl, die das Gerät je Zone erlaubt.

![Assistent, Seite 1: Rufzeichen, Gerätename, Hersteller und Modell](assets/readme/gui-wizard-1.de.png)
![Assistent, Seite 2: Heimat-DOK, was passiert, und die Nachbar-DOKs mit einer Karte des Zonengebiets](assets/readme/gui-wizard-2.de.png)
![Assistent, Seite 2 bei einer Feststation: Koordinaten oder Locator, Kartenknopf, Land und was passiert](assets/readme/gui-wizard-station.de.png)

„Weiter“ und dann **Abschließen** klicken: cpgen speichert die Konfiguration, lädt die Relaisdaten und baut
den Codeplug. Der erste Lauf kann ein paar Minuten dauern, weil die Daten geholt und die
erreichbaren Relais berechnet werden.

Den Assistenten kann man jederzeit für ein weiteres Gerät wieder starten: **+ Neuer
Codeplug** im Tab „Codeplugs“, **Tools → Neuer-Codeplug-Assistent** oder derselbe Knopf in
der Werkzeugleiste. Für ein weiteres Gerät fragt er nur Gerätename, Hersteller, Modell und Einsatz ab,
behält das Rufzeichen und nutzt die vorhandenen Zonen; eine Feststation ergänzt ihre eigene Zone. **Datei → Neue
Konfiguration…** legt eine eigene Konfiguration an (z. B. für einen zweiten Funkamateur): Es
fragt zuerst den Dateinamen ab, startet dann denselben Assistenten und speichert die neue
Konfiguration unter diesem Namen.

## 3. Ins Funkgerät laden

Die Dateien liegen unter `Documents/cpgen-Radio` im Benutzerordner (unter Windows als
„Dokumente“ angezeigt), ein Ordner je Codeplug (änderbar im Tab
„Allgemein“). **Tools → Codeplugs anzeigen** zeigt sie mit Karte, Kanallisten und einem Tab
„Aktionen“.

| Gerät | So geht's |
| --- | --- |
| AnyTone | In die AnyTone-CPS importieren: Tools → Import → Import from File List, die `.LST`-Datei wählen. Der Reiter „Aktionen“ zeigt die Schritte und die Datei. |
| [OpenGD77](https://www.opengd77.com)-Firmware | RT3S, MD-9600, DM-1701, MD-2017, GD-77, DM-1801, RD-5R: per USB anschließen und im Reiter „Aktionen“ „📡 Codeplug übertragen“ drücken. Sonst die CSV-Dateien in die [OpenGD77](https://www.opengd77.com)-CPS importieren (Schritte und Ordner im Reiter „Aktionen“). |
| Hytera | Die CPSProgrammer-CSVs nutzen; unter Windows kann der Tab „Aktionen“ die Hytera-CPS befüllen. |
| VGC VR-N76 | Über Bluetooth aus dem Tab „Aktionen“ übertragen. |
| [RadioFoundry](https://radiofoundry.org)-Firmware | Funkgerät per USB oder Programmierkabel anschließen („Anschluss suchen…“ findet den richtigen Anschluss durch Ab- und Wiederanstecken) und im Tab „Aktionen“ „📡 Codeplug übertragen“ drücken. Oder `radiofoundry-codeplug.yaml` im [RadioFoundry](https://radiofoundry.org) Codeplug Editor öffnen (radiofoundry.org, Chrome oder Edge). Übers Netz: [siehe unten](#radiofoundry-über-das-netzwerk-ip). |
| qdmr-Nutzer | `qdmr/codeplug.yaml` für die unterstützten AnyTone- und [OpenGD77](https://www.opengd77.com)-Modelle. |

Einzelheiten: [FEATURES.md](FEATURES.md) (englisch).

### RadioFoundry über das Netzwerk (IP)

Für ein Funkgerät, das nicht an diesem Rechner hängt, sondern an einem Router oder anderen Rechner:

1. **Tools → Codeplugs anzeigen**, Codeplug wählen, Tab „Aktionen“.
2. Als Anschluss **Netzwerk (IP)** wählen und die Adresse eintragen:
   - **Das Funkgerät ist selbst im Netz** (USB-Netz oder PPP): nur seine IP-Adresse, ohne Port. Sie
     beginnt mit `12.` und ergibt sich aus der DMR-ID. Das USB-Netz schaltet man am Funkgerät ein:
     Tools → USB network. Der Router braucht eine Route dorthin und muss UDP-Port 3334
     durchlassen. Antwortet das Funkgerät trotzdem nicht, hilft **Masquerading (NAT)** auf der
     Schnittstelle zum Funkgerät (OpenWrt: Netzwerk → Firewall, Zone der Schnittstelle), denn das
     Funkgerät nimmt den Codeplug nur von der Adresse seines direkten Nachbarn an. Sein Webserver
     antwortet auch ohne das.
   - **Der Router gibt den USB-Anschluss weiter** (zum Beispiel mit ser2net): Adresse des Routers mit
     Port, etwa `192.168.1.1:4000`. Dieser Weg passt für Geräte, deren Firmware kein USB-Netz hat,
     wie das AT-D578UV in der Standard-Firmware.
3. **Gerät prüfen** drücken. Meldet sich das Funkgerät, **📡 Codeplug übertragen**.

Beispiel für ser2net ab Version 4 (`/etc/ser2net.yaml`); der Gerätename kann auch `/dev/ttyUSB0` sein:

```yaml
connection: &radio
    accepter: tcp,4000
    connector: serialdev,/dev/ttyACM0,115200n81,local
```

Die Verbindung hat kein Passwort und ist nicht verschlüsselt: nur im eigenen Netz oder über ein VPN
benutzen, den Port nie ins Internet öffnen. UDP-Port 3334 ist an einem echten AT-D578UV
getestet, der Seriell-Server bisher nur mit einem nachgebildeten Funkgerät.

## 4. Wie es weitergeht

![Der Tab „Codeplugs“: Die Karte zeigt die tatsächlich erzeugten Kanäle, links die Zonen, unten die Grenzen des Geräts](assets/readme/gui-codeplug-map.de.png)

- **Weitere DOKs oder ganze Distrikte**: Tab „DOK-Zonen (Voronoi)“ - neben dem
  Heimat-Ortsverband weitere DOKs oder ganze Distrikte hinzufügen, aus der Liste oder per Klick
  auf die Zellen der Karte; jeder wird eine eigene Zone:
  [README](README.de.md#dok--und-distrikt-zonen).
- **Eigene Zonen**: Tab „Zonen (global)“ → Geo-Zonen. Ein Kreis um Zuhause, ein Gebiet um
  mehrere Orte oder eine Route für eine Reise. Wie sie gebildet und geteilt werden und welche
  wofür („Was wann wählen“): [README](README.de.md#wie-aus-den-daten-zonen-werden).
- **Neu erzeugen** nach Änderungen: **▶ Alle Codeplugs generieren** in der Werkzeugleiste (farbig), oder nur einen
  Codeplug mit **▶ Codeplug generieren** daneben.
- **Konflikte prüfen** zwischen den Quellen und eine Korrektur melden, wo man sicher weiß,
  was stimmt („Daten korrigieren“):
  [README](README.de.md#wie-die-daten-geprüft-und-zusammengeführt-werden).
- **Viel mehr Relais mit API-Schlüsseln**: RepeaterBook und repeatermap.de kennen viele
  Relais, die keine andere Quelle hat. In einer Stichprobe aus 11 europäischen Ländern
  (25.12.2026) kam fast ein Viertel aller Relais nur aus diesen beiden, fast alle aus
  RepeaterBook: etwa die Hälfte in Belgien und Rumänien, ein Drittel in Italien, ein Fünftel
  in Deutschland, wenige in Österreich, Polen und Tschechien (dort decken die Landeslisten
  sie ab). Meist sind es Relais ohne Netz (ein Drittel davon), vor allem FM, D-Star und C4FM,
  auf 2 m, 23 cm und 6 m mehr als auf 70 cm; DMR-Relais haben die Quellen ohne Schlüssel
  schon fast alle. So geht's: Schlüssel anfordern (RepeaterBook: registrieren und einen Token
  beantragen; repeatermap.de: per Mail beantragen - siehe
  [README](README.de.md#relaisquellen-mit-schlüssel)), in das Feld der Quelle im Tab
  „Allgemein“ einfügen und „Aktiv“ anhaken - in einer neuen Konfiguration sind diese Quellen
  aus. Was ein API-Schlüssel ist: [README](README.de.md#api-schlüssel).
- **Weitere Geräte** mit gleichen Einstellungen und Zonen: „+“ rechts neben den Codeplug-Tabs im Tab
  „Codeplugs“ - ohne Expert-Modus; jeder Codeplug nutzt die globalen Zonen. Ein Gerät, das
  nur FM oder nur DMR kann, bekommt automatisch nur die Kanäle, die es nutzen kann. Ein
  anderes Rufzeichen (z. B. eine Klubstation) ändert man im Tab „Codeplug-Einstellungen“ des
  Codeplugs - ebenfalls ohne Expert-Modus.
- **Expert-Modus** (Tab „Allgemein“; in einer neuen Konfiguration aus) zeigt eigene
  Einstellungen je Codeplug und die feineren Optionen; man braucht ihn erst, wenn Geräte
  unterschiedliche Einstellungen oder Zonen brauchen:
  [README](README.de.md#expert-modus).

## 5. Optional: einen KI-Assistenten fragen

cpgen zeigt Vorschläge schon ohne KI („Empfehlungen“ / „Platz nutzen“ in der
Codeplug-Ansicht). Wenn du Claude, ChatGPT, VS Code, Cursor oder Codex nutzt, können die über
das mitgelieferte Programm `cpgen-mcp` auch mit deiner Konfiguration arbeiten: erklären,
warum ein Codeplug nicht passt, Änderungen vorschlagen, generieren. Ohne dein OK ändert sich
nichts.

Am einfachsten: **Tools > KI-Integration** in cpgen. Werkzeug wählen, „Einrichten“
klicken (die Originaldatei wird gesichert; „Rückgängig“ stellt sie wieder her), dann die dort
gezeigten Schritte ausführen - zum Beispiel Claude Desktop beenden und neu starten.
Herunterladen: [Claude Desktop](https://claude.com/download) ·
[Claude Code](https://code.claude.com/docs/en/setup) ·
[VS Code](https://code.visualstudio.com/download) · [Cursor](https://cursor.com/downloads) ·
[ChatGPT Desktop](https://chatgpt.com/download) · [Codex CLI](https://github.com/openai/codex).

Von Hand stattdessen, Claude Desktop unter Windows: Settings > Developer > Edit Config (Menüs
von Claude Desktop), dies in `claude_desktop_config.json` einfügen, Claude Desktop neu
starten:

```json
{
  "mcpServers": {
    "cpgen": { "command": "C:\\Program Files\\cpgen\\cpgen-mcp.exe" }
  }
}
```

Dann fragen, zum Beispiel „Warum passt mein Codeplug nicht ins Funkgerät?“. Andere
Werkzeuge, Pfade für Linux und macOS: [README](README.de.md#den-mcp-server-mit-ki-werkzeugen-nutzen).
Hat der Assistent die Konfiguration geändert, cpgen schließen oder Datei > Konfiguration neu
einlesen.
