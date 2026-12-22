# cpgen Radio

Codeplug-Generator für den Amateurfunk - baut vollständige Codeplugs für DMR-/FM-Funkgeräte
aus aktuellen öffentlichen Relaisdaten und der eigenen Konfiguration. Mit GUI und
Kommandozeile.

*English version: [README.md](README.md). Diese deutsche Fassung wird parallel zur
englischen gepflegt.*

Erzeugte Codeplugs landen standardmäßig in `~/Documents/cpgen-Radio`. Ein anderer Ort lässt
sich mit `output_dir:` in `cpgen-config.yaml` (oder im GUI-Tab „Allgemein“) einstellen.

## So arbeitet cpgen

### Die Idee

Ein Codeplug wird meist von Hand gepflegt: Kanäle einzeln eingetippt, Zonen einmal
angelegt - und dann veralten sie langsam, weil Relais umziehen, QRT gehen oder ihren Ton
ändern. cpgen dreht das um. Man beschreibt, *was* man haben will - Rufzeichen, Geräte, die
Gegenden, in denen man unterwegs ist, die DOKs, die einen interessieren - in einer
Konfigurationsdatei (`cpgen-config.yaml`, bearbeitet über die GUI), und cpgen baut den
Codeplug bei jeder Erzeugung aus aktuellen öffentlichen Relaisdaten. Dieselbe Konfiguration
ergibt mit denselben Daten denselben Codeplug - ein neuer Codeplug ist ein Klick statt ein
Abend.

**Der Clou: Sag, wo du bist, und cpgen berechnet, welche Relais du erreichst** - statt
klassisch „sag mir, welche Relais in einem Bereich liegen“. Ein Relais 60 km entfernt auf einem
Berg kann das beste für dein Tal sein, während das 10 km entfernte hinter dem Kamm nutzlos ist.
cpgen rechnet das Gelände zwischen deinem Gebiet und jedem Relais ringsum durch (Hin- und
Rückweg, siehe [Radiohorizont](FEATURES.md#radio-horizon)) und nimmt die erreichbaren in deine
Zonen auf - auch von außerhalb der Gebietsgrenze.

### Woher die Daten kommen

| Daten | Kommen von |
|---|---|
| Relais (Frequenzen, Töne, Color Codes, Betriebsarten, Standort, Status) | repeatermap.de, RepeaterBook, BrandMeister, radioid.net; nationale Listen ÖVSV, USKA, DL3EL/DF6AX, SRAL, ukrepeater.net, przemienniki.net; weltweite Listen HearHam, ircDDB, Open Repeater |
| Netze und Online-Status eines Relais | EchoLink, FM-Funknetz, DF6AX-Netzdaten, BrandMeister |
| Eigene Kanäle | manuelle Relais und Simplex-Kanäle in der Konfiguration |
| Anruf- und APRS-Frequenzen, Relaisablagen | Bandpläne je ITU-Region und Land (mitgeliefert) |
| DOK-/Distrikt-Zonen und OV-Trefffrequenzen | DARC-DOK-Liste mit Locatoren der Ortsverbände (mitgeliefert) |
| Je Land erlaubte Frequenzen | CEPT-Liste (mitgeliefert) |
| Jedermannfunk-Kanäle | Kanalpläne PMR446, Freenet, LPD433, Seefunk UKW (mitgeliefert) |
| Talkgroups eines Relais, gehörte Stationen | BrandMeister (statische Talkgroups, Last-Heard-Verlauf) |
| DMR-IDs und Namen der Kontakte, eigene DMR-ID | radioid.net |
| Koordinaten von Ortsnamen in Geo-Zonen | geoapi.world |
| Gelände für die Erreichbarkeitsberechnung | Höhenmodell Copernicus DEM GLO-30 (ESA/Copernicus, ~30-m-Raster), über AWS Open Data |

Details und API-Schlüssel: siehe [Informationsquellen](#informationsquellen).

**Cache:** Die Daten jeder Quelle werden nach dem ersten Herunterladen auf der Festplatte
gespeichert. So lädt cpgen nicht bei jedem Lauf alles neu herunter und belastet die Quellen
nicht unnötig - die meisten werden von Freiwilligen betrieben. Nichts wird nach Zeitplan im
Hintergrund aktualisiert. Eine Quelle wird nur abgefragt, wenn ein Lauf ihre Daten wirklich
braucht - eine Erzeugung, die Kanalvorschau, der Quellenvergleich oder die
Hintergrund-Vorberechnung, und nur für die Länder, die dieser Lauf nutzt - und die
gespeicherte Kopie fehlt oder älter als ihr Höchstalter ist:

| Daten | Höchstalter |
|---|---|
| Relaislisten eines Landes | `max_cache_age_days` (Tab „Allgemein“, Standard 90 Tage) |
| EchoLink, FM-Funknetz (Online-Status ändert sich schnell) | 4 Stunden |
| BrandMeister Last Heard | eine Abfrage je Relais/Talkgroup und Tag |
| Copernicus-Geländekacheln | laufen nie ab |

**Hinweis:** Mit dem Standard von 90 Tagen kann es bis zu 90 Tage dauern, bis ein neues,
geändertes oder QRT gegangenes Relais im Codeplug ankommt. Weiß man von so einer Änderung,
vor dem Erzeugen den Cache dieses Landes unter „Tools → Cache-Management“ erneuern oder
löschen - oder ein kürzeres `max_cache_age_days` einstellen.

Schlägt eine Aktualisierung fehl, arbeitet cpgen mit der älteren Kopie weiter - eine veraltete
Liste ist besser als keine. „Tools → Cache-Management“ erneuert oder löscht einen Cache auf
Wunsch. Eine nicht erreichbare Quelle ohne vorhandenen Cache wird mit einer Warnung
ausgelassen. Jeder erzeugte Codeplug enthält eine `SOURCES.txt` mit den Quellen seiner Relaisdaten.

Jede Relaisquelle lässt sich im Tab „Allgemein“ („Repeater-Datenquellen“) abschalten,
gespeichert als `repeater_sources: {key: true/false}` in `cpgen-config.yaml`. Das Menü „Über“
und der Über-Dialog nennen die Quellen.

## Erste Schritte

- GUI: `python python/config_gui.py`
- Kommandozeile: `python python/cpgen.py` (liest `cpgen-config.yaml` aus dem
  Konfigurationsordner der Plattform)

In VS Code den Python-Interpreter mit den Abhängigkeiten des Projekts wählen, dann unter
„Ausführen und Debuggen“ `cpgen: GUI` oder `cpgen: CLI` wählen und F5 drücken. Diese
Startkonfigurationen brauchen die Erweiterung „Python Debugger“ und bauen vor dem Start die
Rust-Release mit Cargo. Die Rust-Beispiel-Debugkonfiguration bleibt verfügbar.

### Linux-Pakete

Die zur Distribution und x86_64-Architektur passende Datei unter „Releases“ herunterladen:
Debian 12/13 und Ubuntu 22.04/24.04/26.04 nutzen `.deb`; openSUSE Leap 16.0 und Tumbleweed
nutzen `.rpm`. Installieren mit `sudo apt install ./cpgen_*.deb` oder
`sudo zypper install ./cpgen-*.rpm` (nur die passende heruntergeladene Datei wählen). Das
gemeinsame `cpgen-linux-portable.zip` braucht dieselben Systembibliotheken wie das native
Paket. Gebaut wird direkt auf Ubuntu 22.04; andere Zieldistributionen werden nicht einzeln
getestet. Siehe [Linux-Paketierung](packaging/linux/README.md) für Umfang und
Bauanleitung.

## Weitere Dokumentation

- [FEATURES.md](FEATURES.md) (englisch) - einzelne Funktionen im Detail: qdmr-Export,
  Bluetooth-Programmierung des VR-N76, Quellenkonflikte, Erzeugungsfortschritt, Kontakte und
  Last Heard, Karte, Radiohorizont-Modell, AnyTone-Optionen.
- [TODO.md](TODO.md) - Roadmap.

## Mitwirken / KI-Agenten

Siehe [AGENTS.md](AGENTS.md) für die Konventionen des Repos, [ARCHITECTURE.md](ARCHITECTURE.md)
für das Zusammenspiel der Teile und [DECISIONS.md](DECISIONS.md) für die Gründe dahinter.
[CHANGELOG_AI.md](CHANGELOG_AI.md) verzeichnet KI-gestützte Änderungen.
