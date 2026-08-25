# cpgen Roadmap

The living task list/roadmap for cpgen - moved out of `README.md` (which stays focused on
setup/API info) into its own file. Check items off as they're implemented; add new ones
under whichever category fits, or a new category if none does.

## Scanlisten & Roaming

- [ ] Bugfix: Scanlisten-Anzeige im Hauptfenster zeigte nur eine nackte Zahl statt Bruch, Balkengrafik und Prozentangabe (jetzt eigene Spalten "Scanlisten"/"Max. Kanäle je Scanliste" mit Balken)
- [ ] Doku: wie werden Geo-Zonen ausgewählt, die automatisch zu Scanlisten werden (siehe cpgen-config.yaml.example und die Docstrings in codeplug.py)
- [ ] Checkbox, um die automatische Scanlisten-Erzeugung komplett zu unterdrücken
- [ ] Visualisierung von Roaming-Zonen in der Karte
- [ ] Große Roaming-Zonen aufteilen, wie bei Geo-Zonen (nur Waypoint-Typ) - muss nach der Länderaufteilung erfolgen
- [ ] Option, große Waypoint-Geo-Zonen erst nach Ländern aufzuteilen, bevor sie wegen Größenbeschränkung weiter zerlegt werden

## GEO-Zonen

- [ ] Zonen deaktivierbar machen, so dass sie nicht generiert werden, man sie aber auch nicht löschen muss.
- [ ] Globale GEO-Zonen im Codeplug einzeln aktivierbar machen. Eine Zone, die im Codeplug angelegt wird, wird global angelegt, aber nach Rückfrage entweder überall oder nur im aktuellen Codeplug aktiviert. Lokale GEO-Zonen abschaffen. Lokale Zonen-Einstellungen behalten.

## Lizenzfreie Zonen (PMR/Freenet/LPD/Marine)

- [ ] Statt eines Buttons für die gemeinsame lizenzfreie Scanliste: frei wählbare Kombination der einzelnen Scanlisten (z. B. PMR446 + Freenet, ohne LPD433)
- [ ] PMR/Freenet/LPD: ausgewählte Zonen optional zusammenfassen (wie früher bei den Scanlisten)
- [ ] Text der lizenzfreien Zonen nicht fett darstellen

## Karte

- [ ] Zonen-Editor direkt aus der Karte per Klick auf eine Zone öffnen
- [ ] Ein Relais zum Mittelpunkt einer Zone machen
- [ ] Mittelpunkt einer Zone durch Auswahl auf der Karte setzen
- [ ] Mausrad in der Karte erst aktivieren, nachdem man aktiv reingeklickt hat. Nicht schon, wenn man beim Scrollen des Fensters zufällig mit der Maus über die Karte kommt.

## Codeplug-PDF-Dokumentation

- [ ] PDF generieren, das den Codeplug dokumentiert:
  - Übersichtskarte mit allen enthaltenen Kanälen, ohne Rufzeichen-Beschriftung
  - für jede Geo-Zone, Scanliste und Roaming-Zone je eine Karte mit und eine ohne Rufzeichen-Beschriftung auf einer Seite
  - Seitenausrichtung je nach bestem Ergebnis wählen
  - Tabellen mit allen Zonen, Geo-Zonen und Roaming-Zonen
  - Tabelle mit Kanälen, die auf keiner Karte erscheinen
  - Tabelle mit allen Kanälen inkl. Frequenzen, Standort (GPS und Ort), Farbcode/Subton, Zonenzugehörigkeit
  - Bei Geräten, die das unterstützen, die Button-Belegung, auto-offset etc. programmierbar machen und in die Doku aufnehmen. Sinnvolle Defaults in die Beispielconfig

## Bugs & offene Fragen

- [ ] Warum werden viele Talkgroups nicht erkannt, obwohl sie bei einem Relais statisch gemappt sind - oder sind sie das gar nicht? Woher kommen die Fehler beim Generieren?
- [ ] Warum sind z. B. DM0BT-70FM und DM0BT-70FM-2 bei DMR identisch? Gleiches bei DB0BT-2FM/DB0BT-2FM-2

## Sonstiges

- [ ] Übersetzungen, automatisch nach Betriebssystem oder manuell auswählbar
- [ ] Copy/Paste im Generierungs-Log aktivieren
- [ ] Kommentar bei OV-Frequenzen ergänzen: werden automatisch in Geo-Zonen aufgenommen, dort kann ggf. eine Scanliste erzeugt werden
- [ ] Im Codeplug-Anzeigen-Fenster auch Button um den Codeplug-Ordner öffnen
- [ ] Codeplug-Ordner konfigurierbar machen. Default unter Documents
- [ ] Hübsches Logo generieren und im Programm/PDF anzeigen bzw. bei der Installation als Icon anlegen.
- [ ] Titel: CPGen.Radio - Codeplug Generator for Amateur Radio
- [ ] Repo umbenennen
- [ ] Programmierung ohne Hersteller-CPS: Auslesen, anpassen, schreiben.
- [ ] Weitere Geräte unterstützen:
  - Hytera
  - Yaesu C4FM
  - Yaesu Allmode-Transceiver
  - IC705
  - IC9700
  - IC7610
  - VR-N76
  - DG G7
  - IC-E92D (D-Star)

## About-Menü, Updates & Dokumentation

- [ ] About-Menü mit Update-Funktion: prüft beim Programmstart und auf Anfrage im About-Menü auf GitHub, ob eine neue Version verfügbar ist, und bietet Download/Installation an
- [ ] Anzeige der Roadmap im About-Menü
- [ ] Dokumentation im GitHub-Wiki sowie als PDF beilegen, beides über das About-Menü aufrufbar
