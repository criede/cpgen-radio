# cpgen Radio

Codeplug-Generator für den Amateurfunk - baut vollständige Codeplugs für DMR-/FM-Funkgeräte
aus aktuellen öffentlichen Relaisdaten und der eigenen Konfiguration. Mit GUI und
Kommandozeile.

*English version: [README.md](README.md). Diese deutsche Fassung wird parallel zur
englischen gepflegt.*

> **Nutzung auf eigenes Risiko.** cpgen ist nicht vollständig getestet. Jeden erzeugten
> Codeplug (Frequenzen, Ablagen, Töne, Leistung, Sendeerlaubnis) vor dem Laden ins Gerät und
> vor dem Senden selbst prüfen. Keine Gewähr - siehe [Haftungsausschluss](#haftungsausschluss).

## Motivation

Ich möchte mein Funkgerät möglichst überall auf der Welt herausziehen und über die dort
erreichbaren Relais funken:

- **Zuhause, am Arbeitsort?** Ich will alle von dort erreichbaren Relais im Gerät haben.
- **Neuer Urlaubsort, Familientreffen?** Ich will das zuhause vorbereiten: Ort eintragen,
  und die passenden Kanäle sind auf Knopfdruck im Gerät.
- **Unterwegs auf einer Fahrtroute?** Ich will die Relais entlang der Strecke im Gerät haben
  und während der Fahrt möglichst wenig daran herumfummeln müssen. Am besten findet das Gerät
  selbst heraus, wo ich bin, und stellt die richtigen Kanäle bereit.
- **Ungeplant irgendwo?** Ich will möglichst viele Relais direkt über ihr Rufzeichen anwählen
  können - das Rufzeichen des nächsten Relais finde ich z. B. in einer Smartphone-App wie
  RepeaterBook.
- **Was geht von hier aus?** Ich will wissen, welche Relais ich von meinem Standort aus
  realistisch probieren kann - auch das ferne auf dem Berg, nicht aber das nahe hinter dem
  Hügel. Und ich will je nach Standort über genau diese potenziell erreichbaren Relais
  scannen können.

Die ganze Welt passt in kein Funkgerät. Was ich darin haben kann, hängt vom Gerät ab:

| Kanalspeicher | Beispiel | Bänder | Was ich darin haben kann |
| --- | --- | --- | --- |
| Groß | AnyTone | 2 m und 70 cm; FM, DMR | Alle Relais mehrerer Länder; die rund um meine Aufenthaltsorte, mit automatischem DMR-Roaming; die entlang meiner Fahrrouten |
| Mittel | Hytera PD755/785/985 | 2 m **oder** 70 cm (je nach Variante); FM, DMR | Die rund um meine Aufenthaltsorte, mit automatischem DMR-Roaming; die entlang meiner Fahrrouten |
| Mittel | GD77 ([OpenGD77](https://www.opengd77.com)) | 2 m und 70 cm; FM, DMR | Die rund um meine Aufenthaltsorte (das Gerät kann kein Roaming); die entlang meiner Fahrrouten |
| Mittel | DM-32UV, MD-UV380 und andere ([RadioFoundry](https://radiofoundry.org)-Firmware) | 2 m und 70 cm; FM, DMR | Die rund um meine Aufenthaltsorte; die entlang meiner Fahrrouten |
| Klein | VGC VR-N76 | 2 m und 70 cm; nur FM | Die rund um einen oder wenige Aufenthaltsorte |

Kanäle abtippen will ich nicht. Der Codeplug soll von selbst entstehen und aktuell bleiben,
wenn Relais dazukommen, umziehen oder abgeschaltet werden. Vor allem DMR-Roaming für viele
Zonen von Hand zu pflegen ist harte Arbeit und in großem Umfang kaum machbar.

Und ich will das Beste aus allen verfügbaren Quellen: Keine Relaisliste ist vollständig und
fehlerfrei. Zusammen wissen sie mehr, und wo sie sich widersprechen, sieht man, was korrigiert
werden sollte. Anwender meiner Software sollen aktiv bei der Pflege der Quellen mithelfen: Was ihnen auffällt,
soll als Korrektur zurück in die Quellen fließen.

Perspektivisch möchte ich auch Funkgeräte mit 10 m und 23 cm unterstützen, weitere
Analoggeräte, D-Star- und C4FM-Geräte, klassische Geräte und China-Radios.

## Erste Schritte

Herunterladen, erster Start, ins Funkgerät laden und wie es weitergeht:
**[QUICKSTART.de.md](QUICKSTART.de.md)** - auch im Programm unter Hilfe → Schnellstart (F1),
neben diesem Handbuch (Hilfe → Handbuch).

## So arbeitet cpgen

### Die Idee

Ein Codeplug wird meist von Hand gepflegt: Kanäle einzeln eingetippt, Zonen einmal
angelegt - und dann veralten sie langsam, weil Relais umziehen, QRT gehen oder ihren Subton
ändern. cpgen dreht das um. Man beschreibt die eigene Situation: Was ist mein Rufzeichen?
Welche Geräte habe ich? Wo halte ich mich normalerweise auf? Zu welchem Ortsverband gehöre
ich? Wo bin ich unterwegs? Das stellt man über die GUI ein; sie speichert es in einer
Konfigurationsdatei (`cpgen-config.yaml`). Über die GUI erzeugt man daraus Codeplugs, die
genau diese Situation widerspiegeln - bei jeder Erzeugung aus aktuellen öffentlichen
Relaisdaten. Dieselbe Konfiguration
ergibt mit denselben Daten denselben Codeplug - ein neuer Codeplug ist ein Klick statt ein
Abend.

![Von deiner Situation zum Codeplug: Konfiguration und öffentliche Daten werden geprüft und zusammengeführt, Zonen gebaut, Gerätegrenzen geprüft, Dateien je Gerät geschrieben](assets/readme/data-flow.de.png)

**Der Clou: Sag, wo du bist, und cpgen berechnet, welche Relais du erreichst** - statt
klassisch „sag mir, welche Relais in einem Bereich liegen“. Ein Relais 60 km entfernt auf einem
Berg kann das beste für dein Tal sein, während das 10 km entfernte hinter dem Kamm nutzlos ist.
cpgen rechnet das Gelände zwischen deinem Gebiet und jedem Relais ringsum durch (Hin- und
Rückweg, siehe [Radiohorizont](FEATURES.md#radio-horizon)) und nimmt die erreichbaren in deine
Zonen auf - auch von außerhalb der Gebietsgrenze.

![Geländeschnitt: Von deinem Aufenthaltsraum im Tal aus ist Relais B 60 km entfernt auf einem Berg erreichbar, Relais A 10 km entfernt hinter einem Kamm nicht](assets/readme/radio-horizon-profile.de.png)

![Karte: Die Geo-Zone (Mittelpunkt und Radius) ist dein Aufenthaltsraum; Relais darin sind immer in der Zone; außerhalb kommen die dazu, die von irgendwo im Raum erreichbar sind, die von überall verdeckten bleiben draußen](assets/readme/radio-horizon-map.de.png)

### Kanäle und Zonen im Funkgerät

- Ein **Kanal** ist eine Frequenzeinstellung: Empfangs- und Sendefrequenz, Betriebsart (FM,
  DMR, ...) und deren Parameter - CTCSS-Ton bei FM; Color Code, Zeitschlitz und
  Talkgroup/Kontakt bei DMR. Ein Relaiskanal sendet auf der Eingabe des Relais und hört auf
  dessen Ausgabe (Duplex). Ein **Simplex**-Kanal sendet und hört auf derselben Frequenz. In
  einem cpgen-Codeplug kommen Simplex-Kanäle aus:
  - den Anruffrequenzen des Bandplans (`.`-Zonen) und analogem APRS;
  - den Trefffrequenzen der DARC-Ortsverbände (DOK-Zonen);
  - eigenen Simplex-Kanälen in der Konfiguration;
  - den Kanalplänen PMR446/Freenet/LPD433 (nur Empfang) und, wenn eingeschaltet, Betriebsfunk
    und Seefunk UKW (Deutschland);
  - Simplex-Relais und Hotspots aus den Datenbanken - sie arbeiten auf einer Frequenz;
  - notfalls einem Relais, dessen Eingabefrequenz keine Quelle kennt (als Konflikt angezeigt,
    siehe [Wie die Daten geprüft und zusammengeführt werden](#wie-die-daten-geprüft-und-zusammengeführt-werden)).
- Der **Name** eines Relaiskanals ist Rufzeichen, Band und Netz oder Betriebsart:
  `DB0BT-70DMR`, `DB0BT-2ECHOLINK`. Passt das nicht ins Gerät (16 Zeichen, VR-N76 10), wird
  Netz oder Betriebsart abgekürzt - BM (BrandMeister), EL (EchoLink), AS (AllStar), WX
  (WIRES-X), FN (FM-Funknetz), FDMR (freeDMR), IRC (ircDDB), DS (D-Star), C4 (C4FM) -,
  dann der Bindestrich weggelassen und erst dann das Ende abgeschnitten: `DB0BT-2EL`,
  `DB0ABC70EL`. Ein FM-Relais in mehreren Netzen bekommt einen Kanal mit verketteten
  Kürzeln: `DB0ABC-70ELAS`. Ebenso ein DMR-Relais, das in mehreren Netzen mit gleichem
  Farbcode steht: `DB0FHC-70BMDMR+` (das Funkgerät macht zwischen beiden keinen Unterschied).
  Das FM-Funknetz ist ein FM-Netz und kommt an den FM-Kanal; nur ein
  DMR-Relais, dessen DMR-Netzfeld bei radioid.net es nennt, bekommt einen eigenen DMR-Kanal „FN“.
  WIRES-X ist immer C4FM, nie FM: es kommt an den C4FM-Kanal (`DB0ABC-70WIRES-X`), ein Gerät
  ohne C4FM bekommt keinen WIRES-X-Kanal.
- Quelleinträge, die kein Funkgerät nutzen kann, bekommen keinen Kanal (Log-Zeile): ein
  analoger Eintrag auf der 2-m-APRS-Frequenz (ein Digipeater) und ein Eintrag, dessen Ablage
  nicht zum Bandplan passt, wenn dasselbe Rufzeichen einen passenden Eintrag mit gleicher
  Ausgabe oder Eingabe hat (ein Tippfehler).
- Eine **Zone** ist eine benannte Liste von Kanälen, die das Gerät zusammen zeigt; der
  Kanalknopf schaltet durch die aktuelle Zone. Ein Kanal kann in mehreren Zonen stehen.
- Eine **Scanliste** ist eine Liste von Kanälen, die das Gerät auf Aktivität absucht. Bei
  AnyTone hat jeder Kanal genau ein Feld „Scanliste“ - ein Kanal in zwei Scanlisten braucht
  also zwei Kanaleinträge. cpgen nimmt nur FM-Kanäle in Scanlisten auf.
- **DMR-Roaming** (AnyTone, Hytera): Eine Roamingzone ist eine Gruppe von DMR-Relais eines
  Netzes; ist das aktuelle Relais nicht mehr erreichbar, wechselt das Gerät selbst zum
  stärksten der Gruppe - ganz ohne GPS. cpgen bildet Roamingzonen nur aus
  BrandMeister-DMR-Relais, damit das Gerät nicht in ein anderes Netz roamt.
- **GPS-Roaming** (AnyTone „GPS Ranging“): Eine normale Zone wird automatisch aktiviert,
  wenn die GPS-Position des Geräts in einen Kreis um sie kommt. Hat trotz des Namens nichts mit
  DMR-Roaming zu tun.
- **Kontakte, Talkgroups, Empfangsgruppen**: die DMR-IDs, die das Gerät rufen oder mit Namen
  anzeigen kann, und welche Talkgroups ein Kanal mithört.
- **APRS**: Positionsbaken auf der APRS-Frequenz des Bandplans (analog) oder über eine
  DMR-APRS-Talkgroup.

### Woher die Daten kommen

| Daten | Kommen von |
| --- | --- |
| Relais (Frequenzen, Töne, Color Codes, Betriebsarten, Standort, Status) | repeatermap.de, RepeaterBook, BrandMeister, radioid.net; nationale Listen ÖVSV, USKA, DL3EL/DF6AX, SRAL, ukrepeater.net, przemienniki.net; weltweite Listen HearHam, ircDDB, Open Repeater |
| Netze und Online-Status eines Relais | EchoLink, FM-Funknetz, DF6AX-Netzdaten, BrandMeister |
| Eigene Kanäle | manuelle Relais und Simplex-Kanäle in der Konfiguration |
| Anruf- und APRS-Frequenzen, Relaisablagen | Bandpläne je ITU-Region und Land (mitgeliefert) |
| DOK-/Distrikt-Zonen und OV-Trefffrequenzen | DARC-DOK-Liste mit Locatoren der Ortsverbände (mitgeliefert) |
| Je Land erlaubte Frequenzen | [CEPT-Länderliste des DARC](https://www.darc.de/der-club/referate/ausland/funken-im-ausland/cept-laenderliste/) (mitgeliefert, Stand 30.08.2026) |
| Jedermannfunk-Kanäle | Kanalpläne PMR446, Freenet, LPD433 (mitgeliefert) |
| Betriebsfunk- und Seefunk-Kanäle | Deutschland: VVnömL (Bundesnetzagentur, April 2025) und der Seefunk-Kanalplan UKW (mitgeliefert) |
| Talkgroups eines Relais, gehörte Stationen | BrandMeister (statische Talkgroups, Last-Heard-Verlauf) |
| DMR-IDs und Namen der Kontakte, eigene DMR- und NXDN-ID | radioid.net |
| Koordinaten von Ortsnamen in Geo-Zonen | geoapi.world |
| Gelände für die Erreichbarkeitsberechnung | Höhenmodell Copernicus DEM GLO-30 (ESA/Copernicus, ~30-m-Raster), über AWS Open Data |

Details und API-Schlüssel: siehe [Informationsquellen](#informationsquellen). Zahl der Abfragen
je Dienst: siehe [Wie cpgen die APIs nutzt](#wie-cpgen-die-apis-nutzt-und-welche-last-das-erzeugt).

**Cache:** Die Daten jeder Quelle werden nach dem ersten Herunterladen auf der Festplatte
gespeichert. So lädt cpgen nicht bei jedem Lauf alles neu herunter und belastet die Quellen
nicht unnötig - die meisten werden von Freiwilligen betrieben. Eine Quelle wird nur
abgefragt, wenn ihre Daten gebraucht werden - von einer Erzeugung, der Kanalvorschau, dem
Quellenvergleich oder der Hintergrund-Vorberechnung (nie bei RepeaterBook: die Vorberechnung
liest nur dessen frischen Cache), und nur für die genutzten Länder - und die gespeicherte
Kopie fehlt oder älter als ihr Höchstalter ist. Solange das Programm offen ist, holt die
Vorberechnung auch Last Heard, statische Talkgroups und Kontaktnamen für die nächste
Erzeugung voraus, langsam und mit Pausen:

| Daten | Höchstalter |
| --- | --- |
| Relaislisten, statische Talkgroups, DMR-IDs, Ortsnamen | `max_cache_age_days` (Tab „Allgemein“, Standard 30 Tage, mindestens 14) |
| RepeaterBook (seine Regeln erlauben keine dauerhafte Offline-Kopie) | 30 Tage, dann gelöscht |
| ircDDB (führt nur, was gerade aktiv ist) | 24 Stunden |
| EchoLink, FM-Funknetz (Online-Status ändert sich schnell) | 4 Stunden |
| BrandMeister Last Heard | eine Abfrage je Relais/Talkgroup und Tag |
| Copernicus-Geländekacheln | laufen nie ab |

**Hinweis:** Mit dem Standard von 30 Tagen kann es bis zu 30 Tage dauern, bis ein neues,
geändertes oder QRT gegangenes Relais im Codeplug ankommt. Weiß man von so einer Änderung,
vor dem Erzeugen den Cache dieses Landes unter „Tools → Cache-Management“ erneuern oder
löschen - oder ein kürzeres `max_cache_age_days` einstellen.

Jeder Download wird zu einem zufälligen Zeitpunkt in den letzten 7 Tagen vor seinem
Höchstalter erneuert (bei kurzen Höchstaltern im letzten Viertel), damit gemeinsam geholte
Länder nicht alle am selben Tag ablaufen - gerade RepeaterBook erlaubt nur wenige Länder
pro Tag.

Schlägt eine Aktualisierung fehl, arbeitet cpgen mit der älteren Kopie weiter - eine veraltete
Liste ist besser als keine - außer bei RepeaterBook, dessen Kopie nach 30 Tagen gelöscht wird. „Tools → Cache-Management“ erneuert oder löscht einen Cache auf
Wunsch. Eine nicht erreichbare Quelle ohne vorhandenen Cache wird mit einer Warnung
ausgelassen. Jeder erzeugte Codeplug enthält eine `SOURCES.txt` mit den Quellen seiner Relaisdaten.

### Wie die Daten geprüft und zusammengeführt werden

1. **Jeden Datensatz bereinigen**:
   - *Vertauschtes Ablage-Vorzeichen*: Die Eingabe eines Relais ist seine Ausgabe plus die
     Ablage (70 cm in Deutschland: -7,6 MHz). Manche Quellen speichern die Ablage mit falschem
     Vorzeichen oder mit vertauschter Ein- und Ausgabe. Beispiel: Ausgabe 438,400 MHz mit
     +7,6 MHz ergibt eine Eingabe von 446,000 MHz - außerhalb des 70-cm-Amateurfunkbands, dort
     kann kein Relais hören. cpgen greift nur ein, wenn die gelistete Eingabe außerhalb jedes
     Amateurfunkbands liegt *und* die umgekehrte Ablage sie ins Band bringt
     (438,400 - 7,6 = 430,800 MHz). Dann wird die höhere der beiden Frequenzen die
     Relais-Ausgabe (darauf empfängt das Gerät), die niedrigere die Eingabe (darauf sendet das
     Gerät) - das behebt ein falsches Vorzeichen und ein vertauschtes Paar gleichermaßen. Der
     Originalwert der Quelle bleibt im Quellenvergleich als Konflikt „Mittel“ sichtbar. Ein
     Paar, das so oder so im Band liegt, bleibt wie gelistet; sind sich die Quellen über seine
     Richtung uneinig, entscheidet Schritt 3 per Mehrheit.
   - Rufzeichen-Zusätze und Tonruf-Hinweise werden abgetrennt, CTCSS-Werte außerhalb
     67,0-254,1 Hz verworfen, eine fehlende Eingabefrequenz wird nur dann aus dem Bandplan
     ergänzt, wenn die Ausgabe in genau einem Relaisbereich liegt.
2. **Datensätze zum selben Kanal gruppieren**: nach Grund-Rufzeichen (ein „-Zusatz“ darf
   abweichen) und Nähe der Ausgabefrequenz. Eine Gruppe enthält nie zwei Datensätze derselben
   Quelle - listet eine Quelle ein 2-m- und ein 70-cm-Relais unter einem Rufzeichen, gibt das
   zwei Kanäle. Quellen, die nur eine Ausgabefrequenz kennen (EchoLink, FM-Funknetz, der
   Netzteil von DF6AX), treten einer Gruppe nur bei enger Toleranz bei und erzeugen nie einen
   eigenen Kanal - sie ergänzen nur Netze, Online-Status und einen fehlenden Ton.
3. **Jedes Feld entscheiden**: Frequenzen und Color Code per Mehrheit der Quellen, bei
   Gleichstand nach der für dieses Feld am besten bewerteten Quelle; ein genau vertauschtes
   RX/TX-Paar per Mehrheit der Richtung; die Eingabe nur aus Quellen, die eine nennen (eine
   gelistete Eingabe schlägt eine aus dem Bandplan ergänzte; gibt es gar keine, wird der Kanal
   simplex, und der Quellenvergleich zeigt das); den CTCSS-Ton zuerst per Mehrheit. Auch der Status
   (aktiv / QRT / geplant) wird abgestimmt: Ein Relais bekommt keinen Kanal, wenn mehr Quellen
   es als QRT oder geplant melden als aktiv; ein Dashboard, das es online sieht, zählt als
   aktiv.
4. **Für das Gerät filtern**: nur Bänder und Betriebsarten, die das gewählte Gerät kann (kein
   D-Star auf einem DMR-Gerät, kein 23 cm auf einem 2-m/70-cm-Gerät, kein 2 m auf einem
   UHF-Hytera), danach die eigenen Band-/Betriebsart-/Netzfilter des Codeplugs.

Der Tab „Kanäle (Quellenvergleich)“ zeigt jeden verbliebenen Widerspruch; ein Klick öffnet
alle Quelldatensätze eines Kanals, jeweils mit einem Knopf, um der Quelle eine Korrektur zu
melden.

**Bitte helft, die Datenbanken aktuell zu halten.** cpgen löst Konflikte für den eigenen
Codeplug auf, aber der falsche Eintrag bleibt in der Quelle - beim nächsten Mal und für alle
anderen, die sie nutzen. Die Konflikte entweder nach dem Erzeugen eines Codeplugs prüfen
(„Tools → Codeplugs anzeigen“, Tab „Aktionen“, Kasten „Quellenkonflikte der Kanäle dieses
Codeplugs“) oder allgemein im Tab „Kanäle (Quellenvergleich)“. Wo man **sicher weiß**, was
stimmt - man nutzt das Relais, ist sein Sysop, oder die eigene Seite des Sysops sagt es -,
den Konflikt anklicken und bei der Quelle mit dem falschen Eintrag „Daten korrigieren“
wählen. cpgen öffnet die Korrekturseite der Quelle oder eine vorbereitete E-Mail; Name und
E-Mail dafür stehen einmalig im Tab „Allgemein“ („Eigener Name (Update-Mails):“, „Eigene
E-Mail-Adresse (Update-Mails):“). Die Meldung nennt, was cpgen gefunden hat, als Anlass
zum Nachsehen - ein Nachweis ist das nicht, deshalb fragt sie, wie man es selbst geprüft hat.
Keine Vermutung melden: Eine falsche Korrektur schadet mehr als der Konflikt.

![Ein erzeugter Codeplug mit seinen Quellenkonflikten: Schweregrad, Quellen und worin sie sich widersprechen, z. B. ein Relais, das BrandMeister kennt, radioid.net aber nicht](assets/readme/gui-codeplug-viewer.de.png)

Solche Fehler sieht man auch auf der Karte. In dieser Länder-Zone für Deutschland liegen
zwei Relais im Ärmelkanal, bei Guernsey - dort steht kein deutsches Relais. Das ist ein
Datenfehler: Eine Quelle hat falsche Koordinaten für sie.

So korrigiert man sie:

1. Die Karte des Codeplugs öffnen (sein Tab unter „Codeplugs“, „🛰️ Kanäle berechnen“; oder
   Tools → Codeplugs anzeigen → „Vorschau-Karte“) und zum Punkt zoomen.
2. Den Punkt anklicken. Das Fenster „Kanal `<Rufzeichen>` - alle Quellen“ zeigt diesen Kanal bei
   jeder Quelle; die Quelle mit der falschen Position ist markiert (Konflikt „Standort ... liegt
   ... km außerhalb von Deutschland“). Dasselbe Fenster öffnet ein Rechtsklick auf
   einen Kanal in der Zonen-Kanaltabelle neben der Karte oder in der Kanaldatei eines Codeplugs
   → „Alle Quellen / Daten korrigieren…“.
3. Den echten Standort selbst herausfinden - Seite des Sysops oder Relaisbetreibers, die
   regionale Relaisliste, eigene Kenntnis des Standorts. Der Befund von cpgen ist nur der
   Anlass zum Nachsehen, kein Nachweis.
4. Bei der Quelle mit dem falschen Eintrag „Daten korrigieren“ klicken. cpgen öffnet die
   Korrekturseite der Quelle oder eine vorbereitete Mail und legt einen Meldetext in die
   Zwischenablage; bei przemienniki.net öffnet sich gleich das vorausgefüllte Änderungsformular
   in der Sprache der Oberfläche. Eintragen, wie man es geprüft hat, und absenden.
   Die richtigen Daten selbst nicht bekannt? „Report per E-Mail“ unten im Fenster öffnet einen
   Mail-Entwurf (deutsch oder englisch, ohne Empfänger) mit dem ganzen Vergleich und den
   Korrekturlinks aller Quellen - z. B. an den Relaisbetreiber, mit der Bitte, die Einträge zu
   korrigieren oder einem die richtigen Daten zu schicken. RepeaterBook-Werte stehen nicht
   drin (Nutzungsbedingungen), nur der Link auf den Eintrag, mit der Bitte, ihn dort auch zu
   prüfen. Für eine HTML-Mail mit Tabelle und klickbaren Links im Entwurf alles markieren und
   einfügen (Strg+A, Strg+V): Die HTML-Fassung liegt in der Zwischenablage.
5. Hat die Quelle es behoben, ihre Daten aktualisieren (Tools → 🗄️ Cache-Management) und neu
   berechnen: Der Punkt liegt dann an der richtigen Stelle.

cpgen findet solche Punkte auch selbst: Eine Quellposition mehr als 30 km außerhalb des Landes
des Relais ist ein Konflikt „Mittel“ („Standort ... liegt ... km außerhalb von ...“, Typ
„Locator“), der dieser Quelle zugeordnet wird. Inseln zählen als Land - Helgoland, Rügen, die
Friesischen Inseln, Shetland oder die kroatischen Inseln liegen innerhalb. Die Grenzen kommen
von Natural Earth 1:10m (gemeinfrei), einmalig heruntergeladen (etwa 13 MB) in den Cache; ohne
sie entfällt die Prüfung. Eine Position, die cpgen selbst aus einem Ortsnamen geschätzt hat,
wird nicht geprüft. Helfen Sie mit,
solche Fehler in den Quellen zu beheben.

![Karte einer Länder-Zone für Deutschland: Die Relais decken das Land ab, aber zwei Punkte liegen im Ärmelkanal bei Guernsey - falsche Koordinaten in einer Quelle](assets/readme/data-error-channel.png)

### Was die Geräte können

Die Zahlen gelten je Gerät; „–“ heißt, das Gerät hat diese Funktion nicht. Wo es keine
Herstellerangabe gibt, wurde die Grenze vom Projektinhaber oder live im CPS bestätigt (siehe
die Modelldefinitionen in `python/anytone.py`, `opengd77.py`, `hytera.py`, `vgc.py`,
`radiofoundry.py`). Die [RadioFoundry](https://radiofoundry.org)-Grenzen sind die der Firmware selbst, auf jedem Gerät
gleich (`core/codeplug/codeplug.h` in ihrem Quellcode); die Geräteliste folgt ihrem README, unfertige
Portierungen eingeschlossen (gekennzeichnet).

| | AnyTone | [OpenGD77](https://www.opengd77.com)-Firmware | Hytera | VGC | [RadioFoundry](https://radiofoundry.org)-Firmware |
| --- | --- | --- | --- | --- | --- |
| Modelle | AT-D868UV, AT-D878UV (Plus, II, II Plus), AT-D890UV, AT-D168UV, AT-D578UV (Plus, III, III Pro) | GD77, GD77s, DM1801, RD5R, MD9600/RT90, MD-UV380/RT3S (auch GPS), DM-1701/RT-84, MD-2017/RT-82 | PD755, PD785, PD985 (VHF oder UHF) | VR-N76 | DM-32UV, DM-1701/RT84, DM-1801 Pro, DB25-D PRO/CDR-300UV, MD-380/MD-390/RT3 (UHF- oder VHF-Image), MD-UV380/MD-UV390/RT3S, MD-9600/RT90, AT-D578UV (teilweise getestet), RT10; unfertig: GD-88, DM-36 (in Entwicklung); AT-D878UV, GD-77/GD-77S/RD-5R, AT-D890UV, AT-D168UV, MD-2017 (Portierung läuft); DB40-D, AT-D868UV, DMR-6X2 (geplant) |
| Bänder / Betriebsarten | 2 m, 70 cm / FM, DMR | 2 m, 70 cm / FM, DMR | 2 m **oder** 70 cm (je Variante) / FM, DMR | 2 m, 70 cm / nur FM | 2 m, 70 cm (MD-380: eines davon; RT10: nur 33 cm) / FM, DMR, C4FM, P25, NXDN (außer FM je Codeplug schaltbar; P25 und NXDN sind ab Werk aus) |
| Kanäle | 4000 | 1024 | 1024 | 186 (6 × 31) | 1024 |
| Zonen × Kanäle je Zone | 250 × 250 | 68 × 80 (GD77s: 16 je Zone) | 64 × 256 | 6 × 31 (+ fester APRS-Platz) | 68 × 80 (RT10: 16 je Zone, Drehschalter mit 16 Stellungen) |
| Kontakte | 10000 | 1024 | 1024 | – | 1024 (RX-Gruppenlisten: 76 × 32) |
| Namenslänge | 16 | 16 | 16 | 10 | 16 |
| Scanlisten | 250 × 50 Kanäle (868: 32, 890: 100; 890 derzeit aus) | – | 32 × 31 Kanäle | – | – (das Gerät scannt eine Zone) |
| DMR-Roaming | eigene Roamingzonen: 64 Zonen × 64 Kanäle, 250 Roamingkanäle | – | Roaming an normalen Zonen (Roam List), je 31 Kanäle, keine Simplex-Relais | – | Roaming an normalen Zonen, je bis zu 16 Standorte (BrandMeister-Kanäle); gesetzt von cpgens eigener Übertragung |
| GPS-Roaming | 32 Zonen | – | – | – | – |
| Sendeleistungsstufen (eine je Codeplug, Standard: die höchste; für Feststationen automatisch je Relais, nicht beim VR-N76) | Low, Mid, High, Turbo | P1, P3, P6, P9 | Low, High | Low, Medium, High | P1, P3, P6, P9 (MD-9600 ohne P3; RT10: P1, P9) |
| APRS | analog und DMR | analog | DMR | analog (Kennung, Pfad, Kanal per Bluetooth gesetzt) | analog (nicht MD-380) |
| Satelliten | AT-D890UV, AT-D168UV: 25 (installiert cpgen noch nicht); sonst – | 25 (GD77s –), installiert cpgen auf den STM32-Geräten | – | – | 10 (AT-D578UV, RT10 –), installiert cpgen |
| Senderbereiche des Geräts | – | – | – | – | ja, aus dem Board-Quelltext (z. B. 136-174/400-480 MHz, DM-1801 Pro 400-470): TX außerhalb wird nur Empfang |
| Betriebsfunk-Konformität (EU-Erklärung) | nein (EU: nur Amateurfunk, TX 144-146/430-440 MHz) | nein (offene Firmware) | ja (Profigerät; angenommen, Entscheidung des Eigentümers) | unbekannt (keine Erklärung gefunden) | nein (offene Firmware) |
| Firmware-Prüfung | – | ja: Stand lesen (STM32-Geräte), Firmware und Spenderdatei für den CPS-Loader laden | – | – | ja (Geräte mit Release-Build): Stand lesen, Web-Flasher „Update“ |
| Ausgabe | AnyTone-CPS-CSV + LST, CPSProgrammer-CSV, qdmr (nicht 890) | [OpenGD77](https://www.opengd77.com)-CPS-CSV, CPSProgrammer-CSV, qdmr; Übertragung per USB (RT3S, MD-9600, DM-1701, MD-2017, GD-77, DM-1801, RD-5R) | CPSProgrammer-CSV, CPS-Automatisierung (Windows) | CPSProgrammer-CSV, Bluetooth-Übertragung | qdmr-YAML für den [RadioFoundry](https://radiofoundry.org) Codeplug Editor, Übertragung per USB, Programmierkabel oder Netzwerk (IP) |

### Satelliten: Das Funkgerät braucht Uhrzeit und Position

Das Funkgerät berechnet die Überflüge selbst, aus den Bahndaten, die cpgen installiert, der
Uhrzeit (UTC) und der eigenen Position. Fehlt Uhrzeit oder Position, bleibt der
Satelliten-Bildschirm leer, auch mit frischen Bahndaten.

- **Uhrzeit.** Auf [OpenGD77](https://www.opengd77.com)-Geräten stellt cpgen die Uhr bei jeder Satelliten-Installation,
  und nach dem Neustart des Geräts noch einmal. Die GD-77-Familie hält die Uhrzeit nur,
  solange das Gerät an ist: nach dem Ausschalten neu installieren oder unter Radio info >
  Time clock stellen. Ein [RadioFoundry](https://radiofoundry.org)-Gerät nimmt die Uhrzeit vom GPS.
- **Position.** Ein Gerät mit GPS nimmt sie von dort. Ohne GPS (oder ohne Empfang, etwa im
  Haus) im Tab „Satelliten“ des Codeplugs eine feste Position festlegen (Breite, Länge und
  Höhe, als Felder oder auf der Karte; ein Klick in die Karte setzt die Höhe aus dem
  Copernicus-Geländemodell). Ein [RadioFoundry](https://radiofoundry.org)-Gerät bekommt Breite und Länge bei der
  Satelliten-Installation; die Höhe einmal am Gerät unter Settings > Location > Fixed
  position eintragen, ohne sie berechnet es keine Überflüge. [OpenGD77](https://www.opengd77.com) hat für die Position
  keinen Befehl: unter Radio info > Location eintragen; cpgen zeigt die Werte. Für ein Gerät
  ohne GPS ist sie vor der Installation Pflicht.
- **[RadioFoundry](https://radiofoundry.org) und die Uhrzeit.** [RadioFoundry](https://radiofoundry.org) hat keinen Befehl zum Stellen der Uhr, und
  das GD-88 keine eigene Uhr: Es nimmt UTC nur vom GPS, seine Überflüge brauchen also ab und
  zu einen GPS-Empfang.

### Standard-Tastenbelegung

Beim Übertragen des Codeplugs per Kabel oder Bluetooth belegt cpgen auch diese Tasten, wo das Gerät es zulässt:

| Taste | Kurz | Lang |
| --- | --- | --- |
| Taste unter der PTT | A/B umschalten | Dual Watch an/aus |
| Andere Seitentaste | Tonruf 1750 Hz, solange gedrückt, nur FM | – |
| Taste oben | Monitor an/aus (DMR: alle Talkgroups, beide Zeitschlitze) | Scan starten/stoppen |

Die Tonruftaste sendet von selbst, ohne PTT; kurz angetippt eine Sekunde lang. [RadioFoundry](https://radiofoundry.org)
kennt keine Funktion „PTT plus Taste“, darum liegt der Tonruf auf der anderen Seitentaste.
Der DMR-Monitor hat dort nur zwei Stufen: aus oder beide Zeitschlitze.

| Gerät | Umgesetzt |
| --- | --- |
| [RadioFoundry](https://radiofoundry.org): GD-88 | ja: SK2 unter der PTT, SK1 darüber, SOS oben |
| [RadioFoundry](https://radiofoundry.org): DM-1801 Pro | ja: SK2 (untere Seitentaste) als Taste unter der PTT, SK1 (obere) Tonruf, SOS oben |
| [RadioFoundry](https://radiofoundry.org): DM-1701/RT84 | ja: SK2 unter der PTT, SK1 darüber; keine Taste oben, deren Funktionen liegen auf SK3 (ganz unten) |
| [RadioFoundry](https://radiofoundry.org): MD-UV380/MD-UV390/RT3S | ja, ohne Taste oben: SK2 unter der PTT, SK1 darüber. Monitor: `*`, `5`; Scan im Menü |
| [RadioFoundry](https://radiofoundry.org): DM-32UV, DM-36 | ja, ohne Taste oben: SK1 unter der PTT, SK2 darunter. Monitor: `*`, `5`; Scan im Menü |
| [RadioFoundry](https://radiofoundry.org): MD-380/MD-390/RT3 | teilweise: SK2 A/B und Dual Watch, SK1 Monitor und Scan. Einen Tonruf kann die Firmware auf diesem Gerät nicht senden |
| [RadioFoundry](https://radiofoundry.org): Mobilgeräte, RT10 | nein: Die PTT sitzt am Mikrofon; das RT10 hat kein Dual Watch |
| [OpenGD77](https://www.opengd77.com) | nein: Die Tasten der Firmware sind fest. PTT zusammen mit SK2 sendet bei FM ohnehin 1750 Hz (MD-9600: PTT mit der A/B-Taste) |
| AnyTone | nein: Die CSV-Dateien der CPS enthalten die Tasten nicht. In der CPS einstellen |
| VGC VR-N76 | ja, per Bluetooth: Obere Seitentaste (P1) schaltet A/B um, lang Doppelkanal; untere Seitentaste (P2) schaltet Kanal/VFO um, lang Tonruf 1750 Hz. Kein Monitor und kein Scan; der Doppeldruck behält seine Funktion |
| Hytera | nein: cpgen kann die Tasten dort noch nicht setzen |

Die Übertragung ersetzt, was für diese Tasten im Gerät eingestellt war; die Sicherung davor
enthält die alte Belegung. Wer eigene Tasten behalten will, schaltet in den
Codeplug-Einstellungen „Standard-Tastenbelegung beim Übertragen setzen“ aus
(`default_keys: false`). Das Setzen der Tasten ist noch an keinem echten Gerät erprobt.

### Wie aus den Daten Zonen werden

cpgen bildet aus demselben Kanalbestand mehrere unabhängige Zonenarten. Ein Zeichen vor dem
Namen zeigt im Gerät die Art:

| Zeichen | Zone | Gebildet aus | Beispiel (AnyTone, 16 Zeichen) |
| --- | --- | --- | --- |
| `#` | Länder-/Präfixzonen | Alle Relais eines eingestellten Landes, nach Rufzeichen sortiert und in gerätegerechte Zonen geteilt (wahlweise nach Betriebsart oder Netz getrennt). Der Name nennt Landespräfix, Trennmerkmal und Rufzeichenbereich. | `#DL DB0A-DB0F`, `#OE OE1X-OE3X`, `#DL FM DM0A-DO0X` |
| `+` | Geo-Zonen | Relais in einem Gebiet: Kreis um einen Ort, ein Umriss, der mehrere Orte umschließt (`area`), oder Korridor entlang einer Route aus Wegpunkten (`waypoints`) - siehe unten. Optional mit eigenem Band-/Betriebsart-/Netzfilter. | `+BAYREUTH`, `+ROUTE A9 2` (Teil 2 einer geteilten Route), `+ALPEN DL` (Länderteil) |
| `-` | DOK-/Distrikt-Zonen | Das Gebiet eines DARC-Ortsverbands als Ort, an dem man ist: Jeder Ort gehört zum nächsten Ortsverband (Voronoi-Zelle, nur Deutschland); die Relais darin plus die von irgendwo darin erreichbaren. Eine Distrikt-Zone legt die Gebiete ihrer Ortsverbände zusammen. Dazu die OV-Trefffrequenz - siehe unten. | `-B01BAMBERG`, `-DISTRIKT-B` |
| `*` | Hotspot-Zonen | Die eigenen BrandMeister-Hotspots, nach Rufzeichen; den Zonennamen wählt man selbst. | `*HOME` |
| `_` | Jedermannfunk-Zonen | PMR446, Freenet, LPD433 - feste Kanalpläne, standardmäßig **nur Empfang**: Das Gerät kann darauf nicht senden (siehe unten). | `_PMR446`, `_FREENET` |
| `/` | Betriebsfunk-Zone | Nur wenn eingeschaltet (Expertenmodus): die eingeschalteten Betriebsfunk- und Seefunkkanäle - nur Empfang, außer Senden ist erlaubt; nie in einer Scanliste (siehe unten). | `/BETRIEBSFUNK` |
| `.` | CALL/APRS-Zone | Anruf- und APRS-Frequenzen aus dem Bandplan des Landes zum eigenen Rufzeichen; außerdem die Anrufkanal-Hälfte einer Zone mit Inhalt „Relais und Anruf/OV getrennt (2 Zonen)“. | `.CALL APRS`, `.+BAYREUTH` |
| `!` | Manuelle Kanäle | Optional: alle eigenen Kanäle aus der Konfiguration in einer Zone. | `!MANUELLE KANALE` |

Zwei weitere Zeichen stehen für keine eigene Zone, sie ändern den Namen einer Zone von oben:

- `$` vorne: Die Zone ist zugleich eine Scanliste - z. B. `$+BAYREUTH`.
- `~` im Namen: Der Name wurde in der Mitte gekürzt, damit er ins Gerät passt - z. B.
  `+NUERNBE~ALZBURG` aus `+Nuernberg-Muenchen-Salzburg` oder `#DL DMR~0A-DB0K` aus
  `#DL DMR DB0A-DB0K`.

**Jedermannfunk-Kanäle sind standardmäßig nur zum Empfang.** PMR446, Freenet und LPD433
haben je ein „ⓘ“ mit den wichtigsten Punkten der Allgemeinzuteilung und einem Link zur
Bundesnetzagentur sowie ein Kästchen „Senden erlauben (in DL verboten)“. Es fragt vor dem
Einschalten nach; die Kanäle senden dann mit der höchsten Stufe, die mit einer
40-cm-Gummiantenne erlaubt bleibt (PMR446 500 mW, LPD433 10 mW), sonst mit der kleinsten des
Geräts - für LPD433 ist auch die bei jedem Gerät mit bekannten Stufen zu viel
([Details, englisch](FEATURES.md)). In
Deutschland gelten die Allgemeinzuteilungen nur für Geräte, die für diesen Funkdienst
zugelassen sind - ein Amateurfunkgerät ist das nicht -, Senden damit ist dort also verboten.
Das ist keine Rechtsberatung.

**Betriebsfunk (Deutschland) muss man einschalten.** Im Expertenmodus fragt „Allgemein“ >
„Betriebsfunk aktivieren (kein Amateurfunk)“ erst nach und zeigt dann die Tabs
„Betriebsfunk“ (global und je Codeplug): jede bekannte Frequenz der VVnömL der
Bundesnetzagentur für die gemeinsame Nutzung (Kleinsprechfunk, Digitalfunk, Kranfunk,
Grundstücksfunk, Vorführung) und die Seefunkkanäle, jede aus, bis man sie ankreuzt, dazu
eigene Kanäle. Anwendungen: Mithören der Frequenzen, die ein Rallye-Veranstalter für
Zuschauer veröffentlicht; das eigene Netz einer Firma oder eines Vereins mit eigener
Zuteilung und zugelassenen Geräten; Helfer einer Veranstaltung mit den Geräten des
Veranstalters. Senden braucht eine eigene Frequenzzuteilung und ein für Betriebsfunk
erklärtes Gerät - ein Amateurfunkgerät ist das nicht. „Senden“ ankreuzen warnt, stärker bei
einem Gerät, von dem cpgen weiß, dass es nicht erklärt ist; cpgen stellt dann die
höchste Leistungsstufe ein, die die zulässige Strahlungsleistung einhält, sonst die kleinste, und
nennt die zulässige Höchstleistung. Betriebsfunkkanäle kommen nie in eine
Scanliste. Einzelheiten (englisch): [FEATURES.md](FEATURES.md#business-radio-the-legal-frame).
Das ist keine Rechtsberatung.

**Seefunk ist kein Jedermannfunk.** Senden darf nur, wer ein Seefunkzeugnis hat (in
Deutschland SRC für die See, UBI für Binnengewässer) und eine zugeteilte Schiffsfunkstelle
betreibt. Ein Amateurfunkgerät darf dort nicht senden; cpgen bietet die Seefunkkanäle deshalb
in der Betriebsfunk-Liste an, nur zum Empfang (die Seefunk-Zone einer älteren Konfiguration
zieht von selbst dorthin um). Auch das Mithören ist
begrenzt: In Deutschland erlaubt § 5 TDDDG nur das Abhören von Nachrichten, die für einen
selbst, die Allgemeinheit oder einen unbestimmten Personenkreis bestimmt sind - etwa Anrufe
an alle, Wetter- und Sicherheitsmeldungen. Gespräche zwischen bestimmten Stationen nicht
absichtlich mithören und Gehörtes daraus nie weitergeben. Andere Länder haben eigene Regeln;
das ist keine Rechtsberatung.

Geo-, DOK- und Distrikt-Zonen bekommen zusätzlich die Anruffrequenzen. Für jede wählt man
den **Inhalt**: Relais und Anruf-/OV-Kanäle in einer Zone, in zwei Zonen oder nur eines von
beiden. Jede Zone kann außerdem **DMR-Roamingzone**, **GPS-Roamingzone** und/oder
**Scanliste** sein, je Zone wählbar - siehe [Scannen und Roaming am Gerät](#scannen-und-roaming-am-gerät).

**Funkabdeckung außerhalb der Zonengrenze**: Ein Relais knapp außerhalb einer Geo-Zone kann
trotzdem das beste darin sein (ein Bergstandort 60 km entfernt). Ist „Funkabdeckung außerhalb
der Zonengrenzen“ an, prüft cpgen jedes Relais im Umkreis von 350 km mit einem
geländebezogenen Ausbreitungsmodell (siehe [Radiohorizont](FEATURES.md#radio-horizon)) und
nimmt die auf, die in beide Richtungen genug von der Zone mit der eingestellten
Mindestqualität erreichen.

#### Geo-Zonen: area oder waypoints

Eine Geo-Zone ist eine Liste von Punkten - ein Ort („Stadt, Land“) oder Koordinaten
(„lat, lon“) - plus ein Radius in km. Beispiele für Punkte: `Bayreuth, Germany`,
`Innsbruck, Austria`, `49.9456, 11.5713` (Breite, Länge in Grad, Nord und Ost positiv). Orte
und Koordinaten lassen sich in einer Liste mischen, z. B. eine Route `Hamburg, Germany` →
`Kiel, Germany` → `55.6761, 12.5683` (Kopenhagen). Der Modus bestimmt die Form um diese Punkte:

![Der Geo-Zonen-Dialog: links Name, Modus, Radius und Punkte, rechts die Zone mit den gefundenen Relais auf der Karte](assets/readme/gui-geo-zone-dialog.de.png)

| Modus | Form | Gut für |
| --- | --- | --- |
| `area`, ein Punkt | Ein Kreis mit dem Radius um den Punkt. | Zuhause, einen Urlaubsort. |
| `area`, mehrere Punkte | Ein Umriss um die Kreise aller Punkte (konvexe Hülle) - ein einziges Gebiet, das auch den Raum zwischen den Punkten abdeckt. | Eine Region: einen Landkreis, eine Gruppe von Tälern. |
| `waypoints`, zwei oder mehr Punkte | Ein Korridor mit dem Radius entlang jeder Teilstrecke von Punkt zu Punkt. Ein Relais gehört zur Zone, wenn irgendeine Teilstrecke es erreicht; Land weit neben der Route gehört nicht dazu. | Eine Route: eine Fahrt, eine Tour. |

![Dieselben drei Punkte als Kreis (ein Punkt, area oder waypoints gleich), als Umriss um alle Punkte (area, mehrere Punkte) und als Schlauch entlang der Teilstücke (waypoints)](assets/readme/geo-shapes.de.png)

`waypoints` mit nur einem Punkt ist ein Kreis, wie `area` mit einem Punkt. Jede Geo-Zone kann
zusätzlich einen eigenen Band-/Betriebsart-/Netzfilter haben; die Filter des ganzen Codeplugs
gelten immer zuerst.

**Feststation.** Für ein Funkgerät, das immer an einem Ort steht, in einer Geo-Zone mit einem
Punkt „Feststation: Zone füllen, bis das Gerät voll ist“ anhaken (der Assistent macht das
selbst). Die nächstgelegenen Relais kommen in die Zone, das nächste zuerst, bis sie so viele
Kanäle hat, wie das Gerät je Zone erlaubt; der Radius (300 km beim Assistenten) ist nur die
äußerste Grenze. Relais nach Funkabdeckung kommen nicht dazu, und es zählen nur die
Frequenzregeln des Landes, in dem der Punkt liegt. Relais eines Nachbarlandes kommen nur hinein,
wenn das Land in der Länderliste der Zonen steht.

**Wegpunkte setzen.** Jedes Teilstück ist eine gerade Linie, nicht die Straße. Einen Punkt dort
setzen, wo die Straße abbiegt, so dass jedes gerade Stück deutlich innerhalb des Radius um die
Straße bleibt - an Autobahnkreuzen, nicht an jedem Ort. Ein paar Punkte zu viel schaden nicht;
einer zu wenig lässt ein Stück querfeldein laufen, während die Straße 30 km daneben liegt. Der
**Radius** ist, wie weit neben der Straße ein Relais stehen darf: etwa 20-30 km - so weit
reicht ein Mobilgerät auf 2 m/70 cm. Ein größerer Radius bringt nur mehr Relais, die man kaum
erreicht, und die Route wird dann in mehr Stücke geteilt. Weiter entfernte Relais, die man von
der Straße aus trotzdem erreicht - etwa auf einem Berg -, fügt die Abdeckungsprüfung von
selbst hinzu.

Beispiel Bayreuth → Karlsruhe (A9, A6, A5, etwa 290 km), Radius 25 km:

| Punkt | Warum |
| --- | --- |
| `Bayreuth, Germany` | Start. |
| `Nürnberg, Germany` | A9 trifft A6; die Straße biegt nach Westen ab. |
| `Heilbronn, Germany` | Die A6 knickt von West nach Nordwest. |
| `49.30, 8.66` | Walldorfer Kreuz, A6 trifft A5 - als Koordinaten, weil es mehrere Walldorf gibt. Ohne diesen Punkt liefe das Stück Heilbronn → Karlsruhe gerade über Bretten, etwa 25 km südlich der Straße. |
| `Karlsruhe, Germany` | Ziel. |

Auf einem AnyTone bleibt die Route meist eine Zone; auf einem Gerät mit kleinen Zonen teilt
cpgen sie unterwegs in Stücke (`+BT-KA 1`, `+BT-KA 2`, ...).

![Bayreuth nach Karlsruhe: Ohne Punkt bei Walldorf läuft das letzte Stück querfeldein und Relais an der Autobahn fallen heraus; mit dem Punkt folgt der Schlauch der Straße](assets/readme/waypoints-placement.de.png)

#### DOK- und Distrikt-Zonen

Für die deutschen DARC-Ortsverbände (Tab „DOK-Zonen (Voronoi)“; Auswahl in einer Liste oder
per Klick auf die Zellen der Karte).

![Die DOK-Karte: eine Zelle je Ortsverband; Klick wählt sie aus, Rechtsklick ergänzt Roaming oder Scanliste](assets/readme/gui-dok-map.de.png)

**Wozu?** Fieldday, Notfunkübung, Blackout oder ein echter Notfall: Haben alle
Funkamateure deines Clubs dieselbe OV-Zone mit allen Relais der Gegend im Codeplug, können
alle sofort über die programmierten Kanäle miteinander funken - niemand muss erst eine
Frequenz suchen oder einprogrammieren.

Eine OV-Zone entsteht wie eine Geo-Zone: Man sagt, **wo man ist** - „im Gebiet meines
Ortsverbands“ -, und cpgen berechnet, welche Relais man von dort erreicht. Nur hat ein
Ortsverband kein amtliches Gebiet; die DOK-Liste nennt nur seinen Ort. Also zeichnet cpgen
eins: **Jeder Ort gehört zu dem Ortsverband, dessen Ort am nächsten liegt.** Wie jedes Haus
zur nächsten Feuerwache gehört, zerfällt die Deutschlandkarte in Gebiete, eins je
Ortsverband. Wo zwei Gebiete aneinanderstoßen, ist man von beiden Ortsverbänden genau gleich
weit weg - die Grenze liegt in der Mitte zwischen ihnen. Solche Gebiete heißen nach dem
Mathematiker, der sie beschrieben hat, **Voronoi-Zellen**; mehr steckt nicht dahinter.

Das Gebiet ist der Ort, an dem man ist - das Funkgerät, nicht das Relais:

- **Ein Relais im Gebiet** ist immer in der Zone.
- **Ein Relais außerhalb** kommt dazu, wenn man es von irgendwo im Gebiet erreicht -
  dieselbe Abdeckungsprüfung wie bei einer Geo-Zone (Gelände, beide Richtungen). Aus dem
  Ausland nur, wenn seine Eingabefrequenz in Deutschland erlaubt ist. „Für DOK-Zonen
  anwenden“ / „Für Distrikt-Zonen anwenden“ in den Radiohorizont-Einstellungen schaltet das
  ab; dann enthält die Zone nur die Relais im Gebiet.
- Dazu die Trefffrequenz des Ortsverbands, wenn die DOK-Liste sie kennt.
- **Eine Distrikt-Zone** (`-DISTRIKT-B`) legt die Gebiete aller ihrer Ortsverbände zu einem
  Gebiet zusammen; ihre Grenze folgt also genau den OV-Grenzen.

**Benachbarte DOKs einschließen.** „Benachbarte DOKs einschließen, Grad“ (im
DOK-Zonen-Editor und in der DOK-Karte) gilt für alle DOK-Zonen: Bei Grad 1 besteht eine
DOK-Zone aus dem Ortsverband und allen Ortsverbänden, deren Gebiet an seines grenzt; bei
Grad 2 auch aus deren Nachbarn, und so weiter. Die Zone behält ihren Namen
(`-P11STUTTGART`), enthält die Relais und Trefffrequenzen all dieser Gebiete, und die
Abdeckungsprüfung nimmt ihr gemeinsames Gebiet. Voreingestellt ist Grad 1 (direkte Nachbarn);
aus (0) heißt: nur der Ortsverband selbst.
In der DOK-Karte erscheint eine Zelle, die eine Zone als Nachbarn aufnimmt, in der Farbe
dieser Zone, heller und gestrichelt umrandet; eine selbst ausgewählte Zelle bleibt normal
gefärbt, auch wenn sie zugleich Nachbar einer anderen Zone ist. Zwei Gebiete sind
Nachbarn, wenn sie eine gemeinsame Grenze haben oder sich, ohne sich zu berühren, bis auf
1 km nahekommen. Ein Insel-Ortsverband zählt das nächste Gebiet jenseits des Wassers.

Unter der DOK- und der Distrikt-Karte nennt „Kanäle je Zone:" jede OV-/Distrikt-Zone mit
ihrer Kanalzahl gegen die Grenze des Funkgeräts (rot darüber, „(gekürzt)", wenn cpgen sie
kürzen musste). Nach einem Klick rechnet die Vorschau im Hintergrund neu; bis dahin steht
dort „wird berechnet…".

Die zweite Regel braucht eine Erklärung, denn sie ist nicht, wonach sie aussieht. Auf der
Karte scheinen sich B01 Fürth und B16 Neustadt an der Aisch an einer Ecke zu berühren. Das
tun sie nicht: Zwischen ihren beiden Ecken verläuft eine 0,65 km lange Grenze zwischen B02
Ansbach und B40 Herzogenaurach. B01 und B16 liegen also 0,65 km auseinander und haben keine
gemeinsame Grenze. Im Maßstab der Karte (Gebiete 10-30 km groß) ist diese Lücke unsichtbar
und wirkt wie eine gemeinsame Ecke - darum zählen solche Paare als Nachbarn.

Eine echte gemeinsame Ecke ändert nichts: In diesen Karten treffen sich an jeder Ecke drei
Gebiete, und je zwei davon haben schon eine gemeinsame Grenze. Dazu kommen nur Beinahe-
Berührungen wie Fürth/B16 - in Deutschland 125 Paare, im Schnitt 6,1 statt 5,9 Nachbarn je
Ortsverband. cpgen berechnet diese Nachbarschaften einmal aus der
DOK-Liste und liefert sie mit (`data/dok-neighbors.json`).

![Links: Ortsverband E und seine sechs Nachbarn als sieben einzelne Zonen - sieben Zonenplätze, 59 Kanaleinträge, weil Relais an den Grenzen in mehreren Zonen stehen. Rechts: eine Zone „E + Nachbarn“, Grad 1 - ein Zonenplatz, 36 Kanaleinträge, jedes Relais einmal](assets/readme/dok-neighbours.de.png)

Was das im Funkgerät bewirkt: Links hätte man E und seine sechs Nachbarn einzeln ausgewählt -
das Gerät bekommt sieben Zonen, eine je Ortsverband, und ein Relais an einer Grenze steht in
zwei oder drei davon. Rechts ist nur E mit Grad 1 gewählt - das Gerät bekommt eine Zone mit
allen Relais der sieben Gebiete, jedes einmal. Wer durch die Gegend fährt, muss die Zone
nicht wechseln: Alles steht in einer Zone.

Warum eine größere Zone statt einer Zone je Nachbar? Jede Zone belegt einen Zonenplatz im
Gerät, und benachbarte Zonen wiederholen die Relais, die sie gemeinsam haben - viele einzelne
Zonen passen oft nicht hinein. Eine größere Zone braucht einen Platz; sie bleibt aber auf die
Kanalzahl pro Zone des Geräts begrenzt, wird sie zu groß, einen kleineren Grad wählen. Der
Assistent für eine neue Konfiguration fragt den Grad direkt nach dem Heimat-DOK ab (bei Mobil- oder Handfunkgeräten), listet
die hinzukommenden Ortsverbände auf und zeigt das Gebiet der Zone auf einer Karte.

Was aus den Gebieten folgt:

- Wo Ortsverbände dicht liegen (in der Stadt), sind die Gebiete klein, auf dem Land groß.
- Die Gebiete werden mit allen Ortsverbänden auf der Karte gezeichnet, auch den nicht
  ausgewählten. Das Gebiet des eigenen OVs bleibt gleich groß, ob man einen OV wählt oder
  alle.
- Die Gebiete enden an der deutschen Grenze, denn Ortsverbände sind deutsch.

**Warum so?** „Wo ich mich normalerweise aufhalte“ ist für viele das Gebiet ihres
Ortsverbands: rund um seinen Ort, bis dorthin, wo der nächste Ortsverband näher liegt. Ein
Kreis um jeden Ortsverband beschriebe das nicht: Welcher Radius? In der Stadt würden sich die
Kreise überlappen, auf dem Land blieben Lücken. Die Regel „nächster Ort“ braucht nur den einen
Ort je Ortsverband, den die Liste hat, deckt ganz Deutschland ohne Lücken und Überlappungen
ab, kommt ohne ausgedachte Zahl aus und liefert für alle dasselbe Ergebnis.

**Wie kommt man darauf?** Aus der Frage selbst: „Bei welchem Ortsverband halte ich mich auf,
in welchem Gebiet?“ - bei dem, dessen Ort am nächsten liegt. Stellt man die Frage für jeden
Punkt der Karte, entstehen die Gebiete von selbst. Die Idee ist alt und alltäglich: Das Handy bucht sich beim
nächsten Mast ein, ein Notruf geht an die nächste Leitstelle.

![Das Gebiet eines Ortsverbands: Jeder Ort gehört zum nächsten OV-Mittelpunkt; Relais im Gebiet sind in der Zone, von irgendwo im Gebiet erreichbare Relais außerhalb kommen dazu; eine Distrikt-Zone legt die Gebiete ihrer Ortsverbände zusammen](assets/readme/dok-voronoi.de.png)

**Woher die Mittelpunkte kommen.** Die DOK-Liste ([Fest eingebaut](#fest-eingebaut)) enthält
für jeden Ortsverband einen 6-stelligen Maidenhead-Locator; cpgen nimmt die Mitte dieses
Locator-Felds (etwa 6 × 4,6 km). Die Locatoren wurden einmal beim Zusammenstellen der Liste
aus dem Namen des Ortsverbands bestimmt: abgeglichen mit einem Orts- und
Postleitzahlenverzeichnis Deutschlands (GeoNames, CC BY 4.0), beschränkt auf die
Bundesländer des Distrikts; die Position ist der Mittelpunkt der Postleitzahl-Punkte dieses
Orts. Ein Ortsverband, der nach einem Landkreis heißt, bekommt die Mitte des Kreises, einer
eines Stadtteils eine dort gewählte Postleitzahl. Geraten wird nichts: Ein Ortsverband ohne
Ort im Namen bekommt die Mitte seines Distrikts und ist zur Prüfung markiert. Ist der Name
ein Ort oder Stadtteil, den GeoNames nahe diesem Feld kennt, ist der Mittelpunkt stattdessen
der Punkt dieses Orts (725 von 982 Ortsverbänden) - das Feld allein legte Nachbarstädte wie
Mannheim (A10) und Ludwigshafen (K06) auf denselben Punkt. Doppelnamen („Kamen-Unna“)
bekommen die Mitte beider Orte; ein Name mit Himmelsrichtung („Bochum-Ost“) behält sein
Feld, das absichtlich neben die Stadtmitte gesetzt wurde. Der
Mittelpunkt ist also der Ort des Ortsverbands - nicht seine Clubstation oder die Wohnorte
der Mitglieder. Ein falsch gesetzter Mittelpunkt verschiebt die Grenzen: wie eine
falsche Frequenz als Issue melden (siehe [Probleme melden](#probleme-melden)).

Manche Ortsverbände teilen sich weiter einen Punkt (mehrere OVs einer Stadt, etwa die fünf
in Dresden), und manche haben gar kein Gebiet - Online-, Schul-, Hochschul- und
Interessen-OVs (17, in der Liste markiert). Beide teilen sich das Gebiet eines örtlichen
Ortsverbands, statt sich ein eigenes herauszuschneiden: dasselbe Gebiet, dieselben Relais.
Auf der DOK-Karte nennt so ein Gebiet alle seine DOKs, und ein Klick fragt, welches gemeint
ist.

#### Hotspot-Zonen

Eine Hotspot-Zone (`*`) enthält persönliche Hotspots - die eigenen und, wenn man will,
fremde. Gefunden werden nur **BrandMeister-DMR-Hotspots**: ein Gerät, das bei BrandMeister
unter dem Rufzeichen als „MMDVM Host“ angemeldet und in den letzten 24 Stunden verbunden
war. Sein Kanal ist DMR auf BrandMeister, mit der Frequenz und dem Farbcode, die
BrandMeister meldet.

- **Eigene Hotspots**: Ist keine Hotspot-Zone eingestellt, bekommt jeder Codeplug die Zone
  „My Hotspots“ mit seinem eigenen Rufzeichen (`*MY HOTSPOTS`). Jeder eigene Hotspot, der
  online ist, bekommt dort einen Kanal - nichts einzutragen.
- **Fremde Hotspots**: Tab „Zonen“ (global oder die des Codeplugs), „Hotspot-Zonen“,
  „+ Neue Hotspot-Zone“: ein Name und die Rufzeichen. Sobald eine Hotspot-Zone eingestellt
  ist, fällt das automatische „My Hotspots“ weg - das eigene Rufzeichen dann in eine der
  Zonen mit aufnehmen, wenn man es weiter will.
- Ein Hotspot, der bei der Erzeugung nicht online ist, bekommt keinen Kanal; eine Zone, in
  der keiner übrig bleibt, wird mit Warnung übersprungen.
- Hotspots kommen nie in Länder- oder DOK-Zonen. Ein Hotspot, dessen Position BrandMeister
  kennt, landet zusätzlich in jeder GEO-Zone, in der er liegt.
- Ein Gerät ohne DMR (VR-N76) bekommt keine Hotspot-Zonen. Eine Hotspot-Zone, die zu groß
  fürs Gerät ist, wird nicht gekürzt: Die Erzeugung bricht ab und nennt sie.
- **Andere Netze werden nicht abgefragt**: Ein DMR-Hotspot auf DMR+ oder TGIF, ein
  FM-Hotspot oder ein C4FM-/WIRES-X-Hotspot steht in keiner Liste, die cpgen lesen kann.
  Ihn als [manuellen Kanal](#was-man-von-hand-anlegt) eintragen (Modus FM, DMR oder C4FM;
  ein C4FM-Kanal erscheint nur auf einem Gerät mit C4FM, etwa [RadioFoundry](https://radiofoundry.org)). WIRES-X-Knoten, die RepeaterBook
  listet, sind Relais, keine Hotspots: Sie bekommen auf einem Gerät mit C4FM einen
  C4FM-Kanal mit der Kennung WX, auf jedem anderen Gerät nur ihren FM-Kanal (ohne WX), wenn
  sie FM haben.

#### Wenn eine Zone zu groß fürs Gerät ist

Ein Gerät fasst nur eine bestimmte Zahl von Kanälen je Zone (AnyTone 250, Hytera 256,
[OpenGD77](https://www.opengd77.com) 80, GD77s 16, VR-N76 31), bei jedem Gerät, das cpgen unterstützt. cpgen passt jede
Zonenart auf eigene Weise an, weil jede etwas anderes bedeutet. Eine Zone, die danach noch
zu groß ist, wird nie stillschweigend abgeschnitten: Die Erzeugung bricht ab und nennt die
Zone und was zu ändern ist.

Volle Geo-, DOK- und Distrikt-Zonen werden nach der Zoneneinstellung „Volle Zonen kürzen
nach“ gekürzt:

- **Flächenanteil** (Standard): Zuerst fallen die Relais weg, die die wenigsten Sechsecke
  der Zone erreichen, dann die mit der geringeren mittleren Güte, dann die entferntesten.
  Braucht Radiohorizont; ohne wird nach Abstand gekürzt.
- **Entfernung**: Zuerst fallen die entferntesten Relais weg.

Anruf- und OV-Kanäle bleiben immer. Log und Kartenhinweis sagen, wie viele Relais
weggefallen sind, und der Tooltip der Zone unter „Zonen im Codeplug“ nennt die gestrichenen
Kanäle.

- **Länder-/Präfixzonen** sind nur ein Verzeichnis, darum schneidet cpgen sie frei. Die Kanäle
  werden nach Rufzeichen sortiert und in etwa gleich große Zonen geteilt - ungefähr √n Zonen
  mit je √n Kanälen, z. B. 400 Kanäle in 20 Zonen zu 20 - statt voller Zonen plus einem
  winzigen Rest. Ein Rufzeichenpräfix (`DB0A`) wird nie geteilt; ist ein Präfix allein zu
  groß, wird ein Buchstabe mehr genommen (`DB0AA`, `DB0AB`, ...). Einstellungen (Tab „Zonen“):
  - „Max. Kanäle je Zone“ macht die Zonen kleiner, als das Gerät erlaubt - kürzere Zonen
    sind schneller durchgeschaltet.
  - „Min. Kanäle, ab denen aufgeteilt wird“ hält ein kleines Land in einer Zone statt in
    mehreren winzigen.
  - „Zonen zusätzlich aufteilen nach“ `mode` oder `network` trennt zuerst FM von DMR (oder
    ein Netz vom anderen) und schneidet dann jeden Teil.

  Ergibt das mehr Zonen, als das Gerät fasst, wird die Zonengröße bis zur Gerätegrenze erhöht.
- **DOK-Zonen** werden nie geteilt: Eine DOK-Zone ist der OV mit seinen Nachbarn und bleibt
  eine Zone. Eine volle wird wie oben gekürzt; der Abstand zählt vom Standort des eigenen
  OVs der Zone.
- **Distrikt-Zonen**, die zu groß sind, werden entlang ihrer längeren Seite halbiert:
  Nord/Süd bei einem hohen Distrikt (Baden, Hessen), West/Ost bei einem breiten (Sachsen,
  Mecklenburg-Vorpommern) - `-DISTRIKT-P N`, `-DISTRIKT-P S`. Der Schnitt teilt die Kanäle
  gleichmäßig. Ist eine Hälfte noch zu groß, wird der Distrikt an den Diagonalen in Nord,
  Ost, Süd und West geviertelt. Erst wenn auch die Viertel zu groß sind, wird nach Mode und
  dann nach Mode und Netz geteilt. Jedes Teil hat auf der Karte seinen eigenen Umriss und
  seinen eigenen GPS-Roaming-Bereich. Die Himmelsrichtungen folgen der Sprache, die beim
  Erzeugen des Codeplugs in cpgen eingestellt ist: N/O/S/W auf Deutsch, N/E/S/W auf
  Englisch (eine Sprache, deren Buchstaben mehrdeutig wären, nimmt die englischen). Auch
  die Kommandozeile nimmt die zuletzt im Programm eingestellte Sprache. Ein Teil, das dann
  noch zu groß ist, wird wie eine DOK-Zone gekürzt; der Abstand zählt vom Mittel der
  OV-Standorte des Distrikts.
- **Eine Route (`waypoints`)** wird entlang ihres Wegs in 2, 3, ... bis 12 gleich lange
  Stücke geteilt, bis jedes passt: `+A7 1`, `+A7 2`, ... Die Stücke folgen der Route in
  Fahrtrichtung, man schaltet unterwegs einfach zur nächsten Zone. Helfen mehr Stücke nicht
  mehr (alle Relais liegen dicht beieinander), wird stattdessen der Radius in 5-km-Schritten
  verkleinert und der neue Radius in die Konfiguration zurückgeschrieben. Mit „Flächenanteil“
  wird ein Stück, das dann noch zu voll ist, gekürzt. Relais von außerhalb
  der Grenze (Abdeckungsprüfung) zählen mit; jedes kommt in das Stück, dessen Routenabschnitt
  am nächsten vorbeiführt. Beispiele:
  - Eine Route von 800 km mit 120 Kanälen auf einem AnyTone (250 je Zone): passt, bleibt eine
    Zone `+A7`.
  - Eine Route von 800 km mit 600 Kanälen auf einem AnyTone: 2 Stücke à 400 km - das größere
    hat noch 340 Kanäle; 3 à 267 km - 262; 4 à 200 km - das größte hat 205, alle passen:
    `+A7 1` ... `+A7 4`. Auf einem Hytera (256 je Zone) genauso: 262 sind auch dort zu viel.
    Die Stücke sind gleich lang, nicht gleich voll - eines durch eine Großstadt hat mehr
    Kanäle als eines über Land, und das vollste Stück entscheidet.
  - Eine Route, deren Relais fast alle in einer dichten Stadt liegen: Ab einer bestimmten
    Anzahl macht ein weiteres Stück das vollste nicht mehr kleiner, das Teilen hört auf, und
    stattdessen schrumpft der Radius.

  ![Eine 800-km-Route mit 600 Kanälen auf einem AnyTone: 1 bis 3 gleich lange Stücke sind noch zu groß, 4 Stücke zu 200 km passen](assets/readme/route-split.de.png)

- **Ein Kreis (ein Punkt)** behält seinen Radius: Er steht für einen Ort, und ein kleinerer
  Radius könnte genau das Relais verlieren, um das herum er gebaut wurde. Mit
  „Flächenanteil“ wird ein voller Kreis wie oben gekürzt. Mit „Entfernung“ und „Kanäle nach
  Abstand zu diesem Punkt sortieren“ werden die entferntesten Kanäle weggelassen, bis die
  Zone passt; mit „Entfernung“ ohne diese Option bricht die Erzeugung mit einer Meldung ab.
  Also einen großzügigen Radius wählen (z. B. 200 km): Die Zone füllt sich dann mit den
  besten Relais, bis sie voll ist - in dichten Gegenden wie in leeren.

  ![Ein 200-km-Kreis nach Abstand sortiert: In einer dichten Gegend ist die Zone bei 30 km voll, in einer dünnen bei 165 km](assets/readme/circle-distance-sort.de.png)

- **Ein `area` mit mehreren Punkten** wird mit „Flächenanteil“ gekürzt. Mit „Entfernung“ wird
  es nicht verändert; die Erzeugung bricht mit der Meldung zur Gerätegrenze ab. Radius oder
  Punkte verkleinern oder einen Band-/Betriebsartfilter setzen.
- **Hotspot-Zonen** (`*`), **Jedermannfunk-Zonen** (`_`, z. B. LPD433 mit 69 Kanälen auf
  einem GD77s mit 16) und die **Betriebsfunk-Zone** (`/`) werden nie geteilt oder gekürzt:
  Die Erzeugung bricht ab und nennt die Zone. Die CALL/APRS-Zone (`.`) hat höchstens vier
  Kanäle.
- **Mehrere Länder**: siehe „Zonen über Grenzen“ unten.
- **Inhalt „Relais und Anruf/OV getrennt (2 Zonen)“** legt die Anruf-/OV-Kanäle in eine eigene
  Zone und schafft so Platz in der Relaiszone. Beim VR-N76 ist das Standard, seine Zonen
  fassen nur 31 Kanäle.
- **Roamingzonen** haben eine eigene, kleinere Grenze für die **Anzahl der Kanäle je
  Roamingzone** - also der Relais, zwischen denen das Gerät wechseln darf: AnyTone 64, Hytera
  31 (eine normale Zone fasst 250 bzw. 256). Bei AnyTone teilen sich alle Roamingzonen
  zusammen außerdem höchstens 250 Roamingkanäle. Die Roamingzone einer Route wird ebenfalls
  entlang der Route geteilt; ein Kreis, eine OV- oder Distrikt-Zone behält die Relais, die
  „Volle Zonen kürzen nach“ bevorzugt, wie die Zone selbst. Mit „Entfernung“ braucht ein
  Kreis „Kanäle nach Abstand zu diesem Punkt sortieren“, sonst bricht die Erzeugung ab. Die
  Zone selbst behält alle
  Kanäle, nur weniger davon roamen. Betriebsfunkkanäle kommen nie in eine Roamingliste,
  so wie sie nie in eine Scanliste kommen.

  **Namen der Roamingkanäle bei AnyTone** sind Frequenz und Color Code, kein Rufzeichen:
  `R439,0000-7,6-1` heißt Ausgabe 439,0000 MHz, Eingabe 7,6 MHz darunter, Color Code 1.
  AnyTone führt Roamingkanäle in einer eigenen Liste, und ein Roamingkanal ist nur Frequenz
  und Color Code. cpgen trägt deshalb jede Kombination nur einmal ein, auch wenn sich
  mehrere Relais (in verschiedenen Gegenden) sie teilen - bei höchstens 250 Roamingkanälen
  je Gerät wäre mit einem Eintrag je Relais schnell Schluss. Ein Rufzeichen wäre dann für
  alle außer einem falsch. Die Kehrseite: Nach dem Roamen zeigt das Display nur diesen
  Namen, man sieht also nicht, welches Relais auf dieser Frequenz man erreicht hat. Wo das
  wichtig ist, in die normale Zone wechseln - deren Kanäle tragen das Rufzeichen. Bei Hytera
  verweist eine Roamliste auf die normalen Kanäle, dort bleibt das Rufzeichen sichtbar.

  Ein echtes Beispiel (BrandMeister-Geräteliste, 22.12.2026): Zehn deutsche Relais senden auf
  439,9500 MHz mit Eingabe 9,4 MHz darunter und Color Code 1 - von Lübeck bis Sonthofen. Auf
  dem AnyTone sind sie alle der eine Roamingkanal `R439,9500-9,4-1`. Zwei davon, DO0NMD
  (Neumagen-Dhron) und DO0PD (Wittlich), stehen nur 14 km auseinander: Roamt man an der Mosel,
  sagt das Display nicht, welches der beiden man erreicht hat.

  ![Zehn deutsche BrandMeister-Relais auf 439,9500 MHz, Color Code 1, werden ein AnyTone-Roamingkanal; DO0NMD und DO0PD stehen nur 14 km auseinander, und nach dem Roamen zeigt das Display nur R439,9500-9,4-1](assets/readme/roaming-shared-channel.de.png)

#### Zonen über Grenzen

Im Ausland funkt man nach den Regeln des Gastlandes (CEPT-Lizenz), und die unterscheiden
sich, vor allem auf 70 cm. cpgen weiß nicht, in welchem Land man die PTT drückt - aber man
selbst weiß es: Man wählt die Zone, die zum Land passt, in dem man ist. Und wer eine Zone
baut, sagt cpgen damit, wo er sein wird (Grundsatz „Sag, wo du bist“). Darum prüft cpgen die
**Eingabefrequenz** jedes Relais - die Frequenz, auf der das eigene Gerät sendet - gegen die
[CEPT-Länderliste](#fest-eingebaut) **der Länder, in denen man steht, wenn man die Zone
benutzt**, und lässt das Relais aus dieser Zone weg, wo es verboten wäre (mit Warnung im Log,
die Relais und Land nennt). Nicht das Land des Relais entscheidet, sondern wo man selbst ist.

| Zonenart | Wo man steht | Geprüft gegen |
| --- | --- | --- |
| Länder-/Präfixzone (`#DL ...`, `#OZ ...`) | In diesem Land - im Ausland wechselt man zu dessen Zonen. | Nichts wird geprüft: Die Zone enthält nur die Relais dieses Landes, deren Eingabefrequenzen dort erlaubt sind. Ob man sie von einem Standort außerhalb dieses Landes nutzen darf - etwa nahe der Grenze -, muss jeder OM selbst entscheiden; bei Länderzonen hilft cpgen dabei nicht. |
| DOK-/Distrikt-Zone | In Deutschland (DARC-Ortsverbände). | Deutschland. Die eigenen Relais der Zone sind deutsch; ein ausländisches Relais, das die Abdeckungsprüfung von jenseits der Grenze hinzufügt, braucht eine in Deutschland erlaubte Eingabefrequenz. |
| Geo-Zone, Kreis oder `area` | Irgendwo im Gebiet. | Jedes Land, in dem das Gebiet liegt. Ein Gebiet über eine Grenze (ein Kreis um Flensburg, der nach Dänemark reicht) behält nur Relais, deren Eingabefrequenz in beiden Ländern erlaubt ist. Ein Relais, das die Abdeckungsprüfung von außen hinzufügt, bringt sein Land nicht mit - dort steht man nicht. |
| Geo-Zone, Route (`waypoints`) | Irgendwo entlang der Route. | Jedes Stück für sich: die Länder, in denen sein Teil der Route liegt. Ein Stück nur in Deutschland behält alles, was in Deutschland erlaubt ist. |

cpgen hat keine Karte der Staatsgrenzen; „die Länder, in denen das Gebiet liegt“ sind die
Länder der Relais im Gebiet. Ein Gebiet ohne eigenes Relais (nur von außen hinzugefügte)
wird zur Sicherheit gegen alle deren Länder geprüft.

**Beispiel: eine Route Hamburg → Flensburg → Kopenhagen, Zonenname `Kopenhagen`.**
Deutschland erlaubt 430-440 MHz, Dänemark (wie Schweden und Norwegen) nur 432-438 MHz.
Deutsche 70-cm-Relais senden um 438,6-439,4 MHz und hören um 431,0-431,8 MHz - in Dänemark
darf man dort nicht senden.

| Einstellung | Zonen | Deutsche 70-cm-Relais |
| --- | --- | --- |
| Standard | `+KOPENHAGEN` (Stücke `+KOPENHAGEN 1`, `+KOPENHAGEN 2`, ... wenn zu groß) | Fehlen in jedem Stück, dessen Teil der Route auch in Dänemark liegt - das Stück wird diesseits und jenseits der Grenze benutzt, muss also auf beiden Seiten legal sein. Stücke nur in Deutschland behalten sie. |
| „Zone bei mehreren abgedeckten Ländern in je eine Zone pro Land aufteilen“ | `+KOPENHAGEN DL`, `+KOPENHAGEN OZ` | Bleiben in `+KOPENHAGEN DL`: Jede Zone wird nur nach ihrem eigenen Land geprüft, weil man sie nur dort benutzt. |
| „Bei Routen zuerst nach Ländern aufteilen“ | `+KOPENHAGEN DL`, `+KOPENHAGEN OZ` (danach `+KOPENHAGEN DL 1`, `+KOPENHAGEN DL 2`, ... wenn der Teil eines Landes zu groß ist) | Bleiben, wie oben; außerdem mischt kein Stück zwei Länder. |

![Zwei Karten der Route Hamburg - Flensburg - Kopenhagen: standardmäßig verliert das Stück über die Grenze die deutschen 70-cm-Relais; nach Ländern aufgeteilt behält die DL-Zone sie](assets/readme/border-route.de.png)

**Beispiel: ein Kreis um Flensburg, 40 km**, der nach Dänemark reicht. Man kann auf beiden
Seiten stehen, also wird daraus standardmäßig eine Zone `+FLENSBURG` ohne die deutschen
70-cm-Relais (Eingabefrequenzen 431,0-431,8 MHz, in Dänemark verboten); die dänischen bleiben
(Eingabefrequenzen 432-438 MHz, auch in Deutschland erlaubt). Mit „Zone bei mehreren abgedeckten
Ländern in je eine Zone pro Land aufteilen“ entstehen `+FLENSBURG DL` mit den deutschen und
`+FLENSBURG OZ` mit den dänischen Relais - jede nur gegen ihr eigenes Land geprüft, und man
wählt die des Landes, in dem man ist. „Bei Routen zuerst nach Ländern aufteilen“ gilt nur
für Routen. Eine Route, die ein Land verlässt und wiederkommt, bekommt je Durchgang eine
Zone, in Routenreihenfolge: `+TOUR DL-1`, `+TOUR OE`, `+TOUR DL-2`.

**So beeinflusst man es:**

- Für eine Reise über eine Grenze mit unterschiedlichen Bereichen eine der beiden
  Trenn-Optionen wählen und unterwegs zur Zone des Landes wechseln, in dem man ist. Der
  Standard passt an Grenzen mit gleichen Bereichen (Deutschland, Österreich, Schweiz: je
  430-440 MHz).
- Einen Kreis oder ein Gebiet auf einer Seite der Grenze halten, wenn man nur dort ist -
  kleinerer Radius oder ein Punkt weiter im Landesinneren. Erreichbare Relais jenseits der
  Grenze kommen trotzdem über die Abdeckungsprüfung dazu, wenn ihre Eingabefrequenz dort erlaubt ist,
  wo man ist.
- Im Ausland enthalten die Länderzonen des Landes (`#OZ ...`) immer alle seine Relais -
  ungeprüft: Sie von außerhalb dieses Landes zu nutzen, entscheidet man selbst.
- Länderzonen gibt es nur für ein Land, das ganz aufs Gerät passt. Ein Land, für das das
  Gerät zu klein ist (Deutschland auf jedem Gerät mit 1024 Kanälen), behält nur die Relais
  deiner Geo-, OV- und Distrikt-Zonen, ohne Länderzonen. cpgen zählt, was jedes Land
  braucht, und behält die passenden in der Reihenfolge deiner Länderliste, so kommt ein
  kleines Land hinter einem großen trotzdem rein, wenn es passt.
- Das Log nennt jedes weggelassene Relais mit dem Land, in dem es verboten wäre.

In Roamingzonen und Scanlisten wechselt das Gerät selbst das Relais und darf nie eines wählen,
das man nicht benutzen darf. AnyTone-Roamingzonen und -Scanlisten werden deshalb nach Ländern
getrennt, aber nur, wo es nötig ist: Ist jede Eingabefrequenz in allen beteiligten Ländern erlaubt,
bleibt es eine Liste (Deutschland mit Frankreich, Österreich oder Tschechien). Sonst bekommt das
Land, das nicht passt, eine eigene (`~FLENSBURG DL`, `~FLENSBURG OZ`), und das Log nennt den Grund.
Länder, die zueinander passen, teilen sich eine: `DL+F`, ab drei Ländern `DL+`.

**Was die Länder-/Präfixzonen machen:** ein Satz Zonen je Land unter „Länder (Positivliste …)“ (Tab
„Zonen (global)“). Ein Relais gehört zu dem Land, das seine Quelldaten angeben; die Zonen enthalten
nur Relais dieses Landes, nach Rufzeichen sortiert und auf die Zonengröße des Geräts
geschnitten (siehe oben). Gegen die CEPT-Liste werden sie nicht geprüft - `#OZ` benutzt man
in Dänemark mit dänischen Relais. Unabhängig davon liefert der Bandplan des Landes zum eigenen
Rufzeichen die Anruf- und APRS-Frequenzen und die Relaisablagen, und ein Kanal, dessen
Eingabe außerhalb aller Amateurfunkbänder dieses Bandplans liegt, wird nur zum Empfang
angelegt.

**Was wann wählen:**

| Ziel | Wahl |
| --- | --- |
| Relais um Zuhause oder einen Urlaubsort | `area` mit einem Punkt und großem Radius (z. B. 200 km), „Kanäle nach Abstand zu diesem Punkt sortieren“ an - die Zone füllt sich mit den nächsten Relais, bis sie voll ist. |
| Genau die Relais, die von einem Standort erreichbar sind (Heimat-QTH, Shack) | `area` mit diesem Punkt und kleinem Radius (z. B. 1 km), „Funkabdeckung außerhalb der Zonengrenzen“ an - die Zone nimmt die Relais, die aus mindestens einer Geländezelle (je etwa 0,7 km²) erreichbar sind, die den Kreis berührt, egal wo sie stehen. Zellen über den Rand zählen mit. |
| Relais entlang einer Reise | `waypoints` mit den Stationen als Punkte; cpgen teilt die Route in Stücke. |
| Reise ins Ausland, je Land eigene Zonen | `waypoints` plus „Bei Routen zuerst nach Ländern aufteilen“. |
| Eine ganze Region | `area` mit mehreren Punkten und maßvollem Radius, oder ein Band-/Betriebsartfilter, wenn es zu groß wird. |
| Alles eines Landes, sortiert | Länder-/Präfixzonen; nach `mode` trennen, wenn man FM und DMR getrennt nutzt. |

#### Scannen und Roaming am Gerät

Was cpgen einrichtet und was man am Gerät tut. Für beide Hersteller gilt: Je Geo-, DOK- oder
Distrikt-Zone wählt man, ob sie zusätzlich Scanliste, DMR-Roamingzone und (AnyTone)
GPS-Roamingzone wird; ohne diese Wahl entsteht nichts davon. Scanlisten enthalten nur
FM-Kanäle; ins Roaming kommen nur BrandMeister-DMR-Relais (Hytera: keine Simplex-Relais).
Reine Empfangskanäle roamen nie.

**AnyTone** - Roamingzone und Scanliste wählt man am Gerät, **unabhängig von der gewählten
Zone**:

- **Scanlisten**: cpgen schreibt sie und trägt bei jedem FM-Kanal seine Scanliste als Vorgabe
  im Feld „Scan List“ ein; „Auto Scan“ bleibt aus. Den Scan startet man am Gerät und wählt
  dort die Scanliste; sie folgt nicht der gewählten Zone.
- **DMR-Roaming**: Roamingkanäle (Frequenz + Color Code) und Roamingzonen sind eigene
  Listen, getrennt von Kanälen und Zonen. Roaming am Gerät einschalten und die Roamingzone
  wählen; cpgen setzt dafür keine Geräteeinstellung („Optional Settings mit importieren“ ist
  standardmäßig aus und setzt nur den Einschalttext). Das Gerät wechselt dann von selbst
  zum stärksten Relais dieser Roamingzone, egal welche normale Zone gewählt ist.
- **GPS-Roaming**: cpgen trägt die Kreise ein, jeden eingeschaltet. Bringt GPS das Gerät in
  einen Kreis, schaltet es von selbst auf die zugehörige normale Zone. GPS muss im Gerät an
  sein.

**Hytera** - Scanliste und Roaming hängen am Kanal; was passiert, hängt davon ab, auf welchem
Kanal man steht:

| Kanal | Von cpgen gesetzt | Was passiert |
| --- | --- | --- |
| DMR-Kanal einer Roamingzone | Roam List = diese Zone, „Auto Start Roam“ an, „IP Multi-site Connect“ an | Roaming startet von selbst: Wird das Relais schwach, wechselt das Gerät zum stärksten der Liste. DMR-Kanäle bekommen keine Scanliste. |
| DMR-Kanal ohne Roamingzone | nichts davon | Kein Roaming, kein Scan. |
| Analoger Kanal | Scan List = die Scanliste seiner Zone, falls diese eine ist | Kein Roaming (FM roamt nie). Den Scan startet man selbst („Auto Scan“ wird nicht gesetzt); gescannt wird die Liste dieses Kanals. |

Die Roaming-Schwellen (ab wann gewechselt wird) bleiben, wie im CPS eingestellt; cpgen fasst
sie nicht an.

### Wie die Erreichbarkeit berechnet wird

cpgen schätzt aus dem Gelände dazwischen, ob sich ein Relais und ein Funkgerät in beide
Richtungen hören. Das wird an zwei Stellen genutzt: „Funkabdeckung außerhalb der
Zonengrenzen“ (Tab „Zonen“) nimmt Relais von außerhalb in Geo-, DOK- und Distrikt-Zonen
auf, und das Werkzeug „Tools -> 📡 Radiohorizont berechnen“ zeigt einen Funkweg im Detail.

**So wird gerechnet.** Das Gelände stammt aus dem Copernicus-DEM (etwa 30-m-Raster).
Entlang des Wegs zählt cpgen die Verluste zusammen: Freiraum, Erdkrümmung (4/3-Erdradius
für normale Brechung), Hindernisse in der ersten Fresnelzone und Beugung über mehrere
Kämme hintereinander (Deygout). Was von der Sendeleistung beim Empfänger ankommt,
verglichen mit dessen Empfindlichkeit, ist die **Reserve** (Link-Margin). Die angezeigte
Qualität ist diese Reserve auf einer einfachen Skala: 0 % an der Empfindlichkeitsgrenze,
50 % bei 10 dB Reserve, 100 % ab 20 dB. Es zählt die schwächere Richtung. Für eine Zone
wird die Zone in kleine Sechsecke (H3-Zellen) zerlegt und jedes Sechseck geprüft.

**Was man einstellen kann und was es bewirkt:**

| Einstellung | Wo | Wirkung | Was zu erwarten ist |
| --- | --- | --- | --- |
| Antennenhöhe über Grund (Funkgerät) | Geräte-Standardwerte -> Radiohorizont, pro Codeplug | Die wirksamste Einstellung: eine höhere Antenne sieht über nahe Hindernisse und weiter über den Horizont | Vom Handfunkgerät (1,5 m) zu Dach (8 m) oder Mast kommen deutlich mehr Relais in die Zone, oft viel weiter entfernte |
| Antennenhöhe über Grund (Relais) | Allgemein -> Radiohorizont | Angenommene Höhe der Relaisantenne (Standard 20 m) | Höher: mehr entfernte Relais gelten als erreichbar |
| Leistung (ERP, EIRP oder Sender + Kabel + Antenne) | An beiden Stellen | Mehr Leistung = mehr Reserve, in dB: doppelte Leistung bringt nur 3 dB. Ohne eigene Angabe nimmt cpgen die höchste Stufe des Funkgeräts auf 2 m und 70 cm („Höchste Leistung des Funkgeräts verwenden“) | Allein wenig Wirkung; ein Berg im Weg bleibt ein Berg |
| Kabelverlust, Antennengewinn | An beiden Stellen, bei „Sender + Kabel + Antenne“ | Kabelverlust zieht ab, Antennengewinn kommt dazu, direkt in dB | Eine 6-dBi-Mobilantenne statt Gummiwendel bringt so viel wie vierfache Leistung |
| Empfängerempfindlichkeit | An beiden Stellen | Niedrigere (negativere) dBm = hört schwächere Signale | Jedes dB ändert die Qualität um 5 % |
| Mindestqualität Up-/Downlink | Tab „Zonen“, „Funkabdeckung außerhalb der Zonengrenzen“ | Wie gut beide Richtungen sein müssen, damit ein Relais von außerhalb zählt | Niedrig (z. B. 25 %): mehr Relais, manche verrauscht; hoch (75 %): weniger, aber verlässliche |
| Ein/aus je Zonentyp (Geo, DOK, Distrikt) | Tab „Zonen“ | Ob Relais von außerhalb überhaupt dazukommen | Aus: nur die Relais innerhalb der Zonengrenze |

Eine OV- oder Distrikt-Zone wird OV-Zelle für OV-Zelle geprüft, und jede Zelle bleibt
gespeichert: Eine um Nachbarn vergrößerte Zone, die Zone eines Nachbarn oder der Distrikt
nutzen die schon berechneten Zellen, statt die größere Fläche neu zu rechnen (das Ergebnis
ist dasselbe).

**Mitgelieferte DOK-Liste.** Für jede OV-Zelle liefert cpgen mit, welche Relais (Rufzeichen
und Band) die Standard-Einstellungen eines neuen Nutzers von dort erreichen - einmal im Monat
aus den Quellen ohne Schlüssel berechnet. Mit diesen Standard-Einstellungen braucht eine OV-
oder Distrikt-Zone für die Relais der Liste keine Geländeberechnung; berechnet werden nur
Relais, die die Liste nicht kennt. Eigene Ergebnisse gehen immer vor. Mit anderen
Einstellungen (Antennenhöhe, Leistung, Qualität …) gilt die Liste nicht, und alles wird wie
bisher berechnet. Wo die Liste genutzt wurde, sagen es der Tooltip der Zone und das Log, mit
dem Stand der Liste.

Gesucht wird höchstens 350 km um eine Zone; dieser Abstand ist fest. Das Ergebnis ist
eine Schätzung: Gebäude, Bäume, örtliche Störungen, Antennendiagramme und Wetter stehen
nicht im Modell. Ein als erreichbar gezeigtes Relais ist einen Versuch wert, kein
Versprechen. Bei DMR, C4FM und D-Star gibt es kein allmähliches Rauschen: unter der
Empfindlichkeit ist das Signal weg, also bei Digitalbetrieb Reserve einplanen. Details:
[Radio Horizon](FEATURES.md#radio-horizon) (englisch).

### Grundsätze

- **Digital statt von Hand.** Kein Kanal wird eingetippt, keine Zone von Hand sortiert.
  cpgen nutzt die Daten, die es schon gibt - Relaislisten, Bandpläne, DOK-Liste,
  Geländemodell - und arbeitet automatisch und reproduzierbar: Dieselbe Konfiguration mit
  denselben Daten ergibt denselben Codeplug, heute wie in einem Jahr, bei dir wie bei
  jedem anderen.
- **Nie raten.** Ein Wert, den keine Quelle liefert, bleibt leer (z. B. eine Relaisablage,
  die der Bandplan nicht eindeutig ergibt). Eine falsche Frequenz im Gerät ist schlimmer als
  eine fehlende.
- **Nie stillschweigend weglassen.** Passt etwas nicht ins Gerät, verweigert cpgen die
  Erzeugung und sagt, was zu groß ist, statt ohne Hinweis Kanäle abzuschneiden. Wo es
  absichtlich verkleinert (eine Route in Stücke geteilt, die entferntesten Kanäle einer nach
  Entfernung sortierten Zone), meldet es das.
- **Die Quellen stimmen ab, der Nutzer korrigiert die Quelle.** Widersprüche zwischen Quellen werden
  per Mehrheit und Vertrauen in die Quelle aufgelöst; jeder Widerspruch bleibt im
  Vergleichs-Tab sichtbar, von wo aus man der Quelle eine Korrektur melden kann. Typische
  Fehler: QRT-Relais, die in einer Liste stehen bleiben, falsch herum eingetragene Ablagen,
  fehlende Töne.
- **In der Quelle korrigieren, nicht in den eigenen Daten.** Ein falsches Relais nicht von
  Hand im eigenen Codeplug oder als manuellen Kanal zurechtbiegen - davon hat niemand sonst
  etwas, und überall anders bleibt der falsche Wert stehen. Stattdessen der Quelle melden
  („Daten korrigieren“): Ist es dort behoben, haben alle, die diese Quelle nutzen, etwas
  davon.
- **Im Hintergrund vorrechnen.** Einen Codeplug interaktiv zu erzeugen ist langsam
  (Abdeckung, Live-Daten, Zusammenbau). Deshalb rechnet cpgen, solange die GUI offen ist, so
  viel wie möglich vorab - die Abdeckung, dann die Codeplugs selbst, dann Empfehlungen für
  abgelehnte - und was man von Hand startet, findet es fertig vor. Die eigene Aktion geht
  immer vor: Sie unterbricht den Hintergrund, der danach weitermacht.

### Was man von Hand anlegt

Fast alles kommt aus den Quellen. Von Hand legt man nur an, was keine Quelle wissen kann -
keine Korrekturen (die gehören in die Quelle, siehe oben).

**Manuelle Kanäle** (Tab „Manuelle Kanäle“) sind sinnvoll für:

- Frequenzen, die in keine Liste gehören: eine Fieldday- oder Contestfrequenz, die
  Simplex-Frequenz einer Runde, die kein Ortsverband ist, einen privaten Link. Nicht die
  Trefffrequenz des eigenen OVs - die kommt aus der DOK-Liste (siehe
  [Fest eingebaut](#fest-eingebaut)); dort korrigieren.
- Ein neues Relais, das noch keine Liste kennt - und es gleichzeitig einer Quelle melden;
  sobald es dort steht, den eigenen Eintrag wieder löschen.

Sie laufen durch dieselben Filter und Zonen wie jedes andere Relais; „Zone für alle
manuellen Kanäle generieren“ (Tab „Zonen (global)“) sammelt sie zusätzlich in einer eigenen
Zone `!MANUELLE KANALE`.
Nicht für ein Relais mit falschen Daten - das in der Quelle korrigieren.

So kommt ein manueller Kanal in Zonen (der Dialog des Kanals sagt dasselbe):

- Er läuft durch die Band-, Modus- und Netzfilter des Codeplugs wie jedes Relais aus den
  Datenbanken und kommt in eine Länderzone (`#`) seines Landes. Ein Netzfilter wirft einen
  Kanal ohne dieses Netz hinaus.
- **Mit Koordinaten**: in jede GEO-Zone, in der er liegt, und in Deutschland in die
  DOK-Zone des nächsten Ortsverbands (und dessen Distrikt). Mit Ausbreitungsrechnung wird
  er wie ein Relais gerechnet (Relais-Werte der Geräte-Standardwerte) und kommt zusätzlich
  in jede GEO-, DOK- und Distrikt-Zone, die er ausreichend versorgt.
- **Ohne Koordinaten, mit Ort**: Die Position wird aus dem Ortsnamen geschätzt (auf der
  Karte ein Quadrat) und dann genauso verwendet.
- **Ohne Koordinaten und Ort**: nur die Länderzone - keine GEO-, DOK-, Distrikt-Zone und
  keine Ausbreitungsrechnung.
- Ist „Zone für alle manuellen Kanäle generieren“ an, kommt er in `!MANUELLE KANALE` statt
  in Länder- und DOK-Zonen.
- **Anruffrequenz**: Der Kanal wird wie die Anruffrequenzen des Bandplans behandelt - er
  kommt in jede GEO-, DOK- und Distrikt-Zone mit Anruffrequenzen und in die CALL/APRS-Zone,
  ans Zonenende, und wird beim Kürzen einer vollen Zone nie gestrichen. In keine
  Länderzone, nicht nach seinem Ort. Für eine Frequenz, die überall gebraucht wird, etwa
  eine Vereinsfrequenz.
- **Fest zugeordnete Zonen**: Die GEO-, DOK- und Distrikt-Zonen anhaken, zu denen der
  Kanal immer gehört, egal wo er liegt; beim Kürzen einer vollen Zone wird er dort nie
  gestrichen. Die Liste enthält die Zonen der globalen Einstellungen und aller Codeplugs,
  also lässt sich ein globaler Kanal auch der eigenen Zone eines Codeplugs zuordnen: Die
  Zuordnung nennt die Zone und wirkt in jedem Codeplug mit einer Zone dieses Namens. Der
  Kanal muss in einem Land des Codeplugs liegen.
- **Namenskonflikt**: Heißt ein Kanal aus den Datenbanken genauso, bekommt der manuelle ein
  `!` vorn (`!DB0XX-70FM`), und das Log sagt es. Kein Kanal aus den Datenbanken hat je ein
  `!` im Namen.
- Nicht für BrandMeister-Hotspots: Die kommen von selbst (siehe
  [Hotspot-Zonen](#hotspot-zonen)).

Die eigene Liste eines Codeplugs (Tab „Manuelle Kanäle“ im Codeplug, „Eigene manuelle
Kanäle“) ersetzt für diesen Codeplug die globale Liste; sie kommt nicht hinzu.

**Talkgroups** (Tab „Talkgroups“) - automatisch bekommt man:

- 8 (Regional) und 9 (Local), immer angepinnt;
- mit „Statische und kürzlich aktive TGs der BrandMeister-Relais anpinnen“ (je Geo-Zone
  oder für alle DOK- und Distrikt-Zonen zusammen):
  die auf den Relais der Zone statisch geschalteten Talkgroups plus alle, die dort in den
  letzten 90 Tagen benutzt wurden;
- dahinter die ganze Talkgroup-Liste von BrandMeister, wenn sie ins Gerät passt (AnyTone
  ja). Geräte mit 1024 Kontakten ([OpenGD77](https://www.opengd77.com), [RadioFoundry](https://radiofoundry.org), Hytera) bekommen den
  wichtigen Teil: weltweit, das eigene Land, dann die Länder der Relais im Codeplug.

Von Hand anpinnen, wenn man eine Talkgroup sicher haben will und sie auf keinem der eigenen
Relais statisch ist - z. B. **91 World-wide**, **92 Europe** oder die Talkgroup der eigenen
Interessengruppe: Die schaltet man dynamisch durch Drücken auf, also listet sie kein Relais
als statisch. Angepinnte Talkgroups stehen vorne in der Liste und bilden die Empfangsgruppe
„BM Pinned“ (die jeder DMR-Kanal mithört, außer den Simplexkanälen auf TG 99: die bekommen
die Empfangsgruppe „Simplex“, nur TG 99), die eigenen zusätzlich „BM manual“. Auch nötig
für IDs, die die BrandMeister-Liste nicht kennt, z. B. 7 für ein XLX-Reflektormodul (mit
Namen eintragen).

**Kontakte** (Tab „Kontakte“) - automatisch bekommt man mit „Kontakte aus den letzten 90
Tagen der Relais und ihrer statischen TGs sammeln“ (je Geo-Zone oder für alle DOK- und Distrikt-Zonen) alle, die dort gehört
wurden, benannt `RUFZEICHEN Vorname`. Das können Tausende DMR-IDs sein (ganze Talkgroups werden
abgefragt); cpgen behält zuerst die über die Relais der eigenen Zonen gehörten, dann die
häufigsten, bis der freie Kontaktspeicher des Geräts voll ist. Von Hand ergänzen:

- Leute, die man privat anruft und die auf den eigenen Relais selten zu hören sind - das
  Rufzeichen genügt, cpgen holt die DMR-ID von radioid.net;
- Sonder-IDs ohne Rufzeichen, als ID und Name eingetragen - z. B. ein Reflektor.

Jeder DMR-Codeplug bekommt außerdem automatisch den Echotest von BrandMeister: Kontakt
`*9990 Parrot`, der erste Eintrag der Kontaktliste - als Einzelruf (Private Call) anrufen, er spielt den eigenen Durchgang
zurück.

### Gerätegrenzen

Jedes Gerät hat harte Grenzen: Anzahl Kanäle, Zonen, Kanäle je Zone, Kontakte, Scanlisten,
Roamingkanäle und -zonen, Namenslänge. cpgen kennt sie je Modell (aus Herstellerangaben oder,
wo es keine gibt, als vom Nutzer bestätigt gekennzeichnet) und prüft den fertigen Codeplug
direkt vor dem Schreiben dagegen. Über einer Grenze wird die Erzeugung mit einer Meldung
verweigert, die Grenze, Anzahl und Abhilfe nennt (kleinere Zonen, weniger Länder, weniger
DOKs, ...). Es wird nie ein Codeplug geschrieben, den das Gerät oder sein CPS abschneiden
würde. Die GUI zeigt die Zahlen gegen die Grenzen schon beim Bearbeiten.

Kanalzahlen wachsen schneller als die Relaiszahl: Ein Relais in einer Geo-Zone, einer
DOK-Zone und zwei Scanlisten wird bei AnyTone mehrere Kanaleinträge (je Scanliste), bei
Hytera einer je Roamingzone.

### Was die Vorberechnung macht

Die Abdeckungsprüfung (oben) ist aufwendig: Eine Zone kann Hunderttausende Geländeprofile
brauchen - deshalb kann der erste Lauf (Listen und Geländekacheln laden, Abdeckung
berechnen) lange dauern. cpgen rechnet deshalb im Hintergrund, solange die GUI offen ist (die unterste Zeile
der Werkzeugleiste, „Start/Pause“):

- Es geht alle Codeplugs der aktuellen Konfiguration durch, auch ungespeicherte Änderungen,
  und berechnet die Abdeckung jeder Geo-, DOK- und Distrikt-Zone in den Cache. Eine spätere
  Erzeugung oder Kartenvorschau findet das Ergebnis dann fertig vor.
- Danach berechnet es die Kanalkarte jedes Codeplugs, damit sein Tab die Kanäle sofort zeigt.
  Gibt es noch kein Ergebnis, wird es beim Öffnen des Tabs sofort berechnet. Das letzte
  Ergebnis übersteht einen Neustart von cpgen (solange das maximale Cache-Alter es erlaubt).
  Nach einer Änderung der Konfiguration bleibt das alte Ergebnis stehen, mit einem Hinweis;
  „Neu berechnen“ erneuert es, oder nach dem Speichern der Hintergrund.
- Der Schalter in der untersten Zeile der Werkzeugleiste legt fest, wie viel: „Alle DOKs vorberechnen“
  (Standard) berechnet danach auch jede DARC-OV-Zelle. Es nimmt die mitgelieferte DOK-Liste
  und ergänzt die Relais, die nur Ihre Quellen mit API-Schlüssel kennen (RepeaterBook,
  repeatermap.de); jede DOK-Zone mit jeder Nachbarschaftstiefe kommt später aus dem Cache.
  Der erste Lauf lastet die CPU lange aus. „Nur Codeplug-Zonen vorberechnen“ hört nach den
  Codeplugs auf.
- Ergebnisse werden nach Inhalt gecacht (Zonenform, Relaiskandidaten, Geräteparameter):
  Dieselbe Zone mit denselben Einstellungen in zwei Codeplugs wird einmal berechnet. Heute
  schon fertige Codeplugs werden beim nächsten Durchlauf übersprungen.
- Parallel holt es den BrandMeister-Last-Heard-Verlauf und löst DMR-IDs bei radioid.net auf,
  langsam genug, um die Grenzen der Dienste einzuhalten. Ein Codeplug, der währenddessen
  erzeugt wird, nimmt die Daten der letzten Tage, statt zu warten.
- Rechts unten in der Statusleiste steht, wann man cpgen schließen kann: „✅ Daten geholt -
  cpgen kann geschlossen werden“. Schließt man es früher, bietet es an, im minimierten Fenster
  fertig zu machen und sich dann selbst zu beenden. Öffnet man das Fenster wieder, ist das
  abgebrochen. Auf „Alle DOKs vorberechnen“ wartet es nicht: das geht beim nächsten Start weiter.
- Ist die Abdeckung fertig, erzeugt es die Codeplugs selbst, einen nach dem anderen, aus der
  gespeicherten Konfiguration (ungespeicherte Änderungen warten aufs Speichern). Ein
  Codeplug wird nur neu erzeugt, wenn sich seine eigenen Einstellungen, eine globale
  Einstellung oder der Tag (Live-Daten) geändert haben; wird er wegen Gerätegrenzen
  abgelehnt, rechnet es danach auch seine Empfehlungen.
- Vordergrundarbeit (Erzeugen, eine Kartenberechnung, Empfehlungen, das
  Radiohorizont-Werkzeug) hält es an, damit sie den ganzen Rechner bekommt; danach geht es
  von selbst weiter - schon erzeugte Codeplugs bleiben, nur der unterbrochene wird neu
  erzeugt. Erzeugt man genau den Codeplug von Hand, an dem der Hintergrund gerade arbeitet,
  übernimmt man diesen Lauf, statt neu anzufangen. Speichert man eine Änderung an dem
  Codeplug, der gerade erzeugt wird, beginnt er neu. Die Worker-Zahl legt fest, wie viele
  CPU-Kerne es nutzen darf; der Log-Knopf zeigt, was es tut.

#### CPU-Last

Solange die GUI offen ist, sind hohe CPU-Last und ein laufender Lüfter normal: cpgen rechnet
vor (siehe oben), damit Erzeugen, Karten und Empfehlungen schnell gehen, wenn man sie
braucht.

- **Wie viel:** Die Abdeckung nutzt so viele Prozessorkerne, wie die Worker-Zahl erlaubt
  (Standard: die Hälfte der logischen Kerne), die Hintergrund-Erzeugung einen weiteren.
  Alles läuft mit niedriger Priorität: Andere Programme und cpgens eigene
  Vordergrundarbeit bekommen den Prozessor zuerst, der Rechner bleibt bedienbar.
- **Wie lange:** Der erste Lauf mit einer neuen Konfiguration kann Stunden dauern
  (Geländedaten, viele Zonen). Danach wird nur berechnet, was sich geändert hat - ein
  geänderter Codeplug, neue Relaisdaten, ein neuer Tag. Ist alles fertig, sinkt die Last
  fast auf null.
- **Anhalten verliert nichts:** Jedes Ergebnis wird gespeichert, sobald es fertig ist.
  Pausieren, Abschalten oder cpgen Schließen heißt nur, dass das Fehlende später berechnet
  wird - wieder im Hintergrund oder beim Erzeugen.
- **Weniger Last:** weniger Worker, oder „Start/Pause“ in der untersten Zeile der Werkzeugleiste, um eine
  Weile zu pausieren (z. B. im Akkubetrieb), oder „Hintergrundberechnung aktiv“ in den
  Einstellungen ausschalten. Worker-Zahl, Start/Pause und Log gibt es mit Expert-Modus;
  ohne zeigt die Werkzeugleiste nur den Fortschritt.

#### Was schnell geht, was gerechnet werden muss

Das meiste an einem Codeplug ist schnell gebaut; langsam ist nur die Geländeabdeckung. Diese
Liste sagt, was wohin gehört, damit man weiß, wann Warten normal ist.

**Schnell (Sekunden), nie gerechnet:**

- Länder- und Präfix-Zonen (`#`), Hotspot-Zonen (`*`), lizenzfreie Zonen (`_`), Anruf- und
  APRS-Zonen (`.`), OV-Frequenzen, eigene Kanäle.
- Geo-, DOK- und Distrikt-Zonen mit „Funkabdeckung außerhalb der Zonengrenzen“ aus: nur die
  Relais innerhalb der Grenze, ein einfacher geometrischer Test.
- Alles, was die Vorberechnung schon gerechnet hat: gleiche Zone, gleiche Einstellungen,
  gleiche Relaisdaten. Erzeugen oder Kartenvorschau lesen dann nur den Zwischenspeicher.
- OV- und Distrikt-Zonen mit den Standard-Antennenhöhen, bei jeder Sendeleistung:
  Die mitgelieferte DOK-Liste (siehe
  [Wie die Erreichbarkeit berechnet wird](#wie-die-erreichbarkeit-berechnet-wird)) beantwortet
  die Relais, die sie kennt.

**Langsam (Minuten, beim ersten Mal Stunden), einmal gerechnet und dann gespeichert:**

- Geo-Zonen mit Funkabdeckung an: Jede Geo-Zone ist eine eigene Fläche. Relais, die eine
  ganz darin liegende OV-Zelle schon erreicht (mitgelieferte Liste oder eigenes Ergebnis),
  werden übernommen; der Rest wird gerechnet. Umriss oder Wegpunkte ändern rechnet sie neu.
  In Deutschland ist eine OV-Zone mit Nachbarschaft schneller, im Ausland ist nichts
  vorberechnet. Die Fenster „Kanäle berechnen“ und Generieren nennen solche Zonen und was
  man stattdessen tun kann.
- OV- und Distrikt-Zonen mit anderer Antennenhöhe oder einer besseren Funkstrecke, als die
  mitgelieferte Liste abdeckt (mehr Antennengewinn oder Empfindlichkeit, weniger
  Mindestqualität). Jede OV-Zelle wird einmal gerechnet; Nachbarn und Distrikte nutzen sie
  danach mit. Mehr Sendeleistung allein kostet nichts.
- Jede Änderung dieser Einstellungen: Alle betroffenen Abdeckungs-Zonen werden neu gerechnet.
- Neue Relaisdaten (aktualisierte Listen): Geprüft werden nur noch nicht bekannte Relais -
  meist schnell, nach einer großen Änderung einer Quelle länger.
- Der allererste Lauf: Dazu kommt das Herunterladen der Relaislisten und der Geländekacheln
  (Copernicus DEM).
- Empfehlungen: Sie erzeugen den Codeplug mehrfach mit Varianten - schnell, wenn die
  Abdeckung gespeichert ist, langsam, wenn eine Variante neue Abdeckung braucht.

Die Vorberechnung erledigt den langsamen Teil im Hintergrund, sobald man etwas ändert; bis
man erzeugt, ist er meist fertig.

## Informationsquellen

Welche Daten aus welcher Quelle kommen, steht in der Tabelle [Woher die Daten kommen](#woher-die-daten-kommen).
Dieser Abschnitt beschreibt die Quellen selbst: was sie abdecken, was sie brauchen und ihre
Bedingungen.

### API-Schlüssel

**Für Einsteiger:** cpgen funktioniert sofort, ohne sich irgendwo anzumelden. Am besten ohne
API-Schlüssel anfangen und sie später ergänzen, wenn man mehr Relais haben möchte, vor allem
außerhalb von Deutschland, Österreich und der Schweiz.

**Was ist ein API-Schlüssel?** cpgen holt Relaislisten von Webseiten anderer Betreiber. Es
liest dabei nicht deren Webseiten wie ein Mensch, sondern fragt ihre Server direkt nach den
Daten. Diesen Zugang nennt man *API* („Programmierschnittstelle“). Die meisten Quellen
erlauben ihn jedem. Einige wollen wissen, wer fragt, damit sie die Last auf ihrem - oft
ehrenamtlich betriebenen - Server im Griff behalten: Sie vergeben einen *API-Schlüssel*
(englisch „API key“), eine lange Folge aus Buchstaben und Ziffern, die wie ein persönliches
Passwort für diesen Zugang wirkt. Man bekommt ihn von der Quelle (Registrierung auf ihrer
Webseite oder Anfrage beim Betreiber), kopiert ihn in cpgen in den Tab „Allgemein“, und ab
dann schickt cpgen ihn bei jeder Abfrage mit. Wie ein Passwort behandeln: nicht weitergeben
und nicht öffentlich posten. Ohne Schlüssel lässt cpgen diese Quelle einfach weg; alles
andere funktioniert trotzdem.

Nur drei Quellen brauchen einen Schlüssel: repeatermap.de, RepeaterBook und Open Repeater
(siehe [Relaisquellen mit Schlüssel](#relaisquellen-mit-schlüssel)).

### Fest eingebaut

Mit cpgen mitgeliefert, ohne Download:

- **DARC-DOK-Liste** (`data/DARC-DOK.yaml`): alle DARC-DOKs und -Distrikte mit
  OV-Trefffrequenzen und Locatoren - für die DOK-/Distrikt-Zonen und die OV-Kanäle.
  Zusammengestellt aus der [DOK-Liste](https://www.darc.de/fileadmin/filemounts/referate/dx/DOK-Liste.pdf)
  des DARC, der Liste „OV-Frequenzen“ auf darc.de
  ([PDF](https://www.darc.de/fileadmin/filemounts/distrikte/l/OV-Frequenzen/OV-Frequenzen.pdf),
  zusammengestellt von der Aktivitätsgruppe Wolfsburg-Gifhorn, Stand 1. Januar 2010) und der
  [DOK-Liste von AFU-Base](https://afu-base.de/dok-liste/); eine Frequenz steht nur dort, wo
  sie gefunden wurde, nie geraten - ein leerer Eintrag heißt „nicht bekannt“, nicht „keine“.
  Diese Quellen sind PDFs und Webseiten, keine maschinenlesbaren Daten; cpgen lädt sie
  deshalb nicht herunter: Die Liste ist im Paket dabei, und eine Änderung braucht einen
  Entwickler und ein neues Release. Fehlt eine OV-Frequenz oder stimmt sie nicht: als
  Issue melden (siehe [Probleme melden](#probleme-melden)), mit Beleg (z. B. die Webseite
  des Ortsverbands) - nicht als manuellen Kanal anlegen.
- **DOK-Nachbarschaften** (`data/dok-neighbors.json`): welche Ortsverbandsgebiete
  aneinandergrenzen, berechnet aus der DOK-Liste (`python python/dok_neighbors.py` nach
  einer Änderung; eine veraltete Datei wird ignoriert und die Nachbarschaften zur Laufzeit
  berechnet).
- **Bandpläne** je ITU-Region und Land (`data/bandplans.yaml`, Bandgrenzen auch aus der
  CEPT-Länderliste): Bandgrenzen, APRS-Frequenzen 2 m und 70 cm (analog, nicht LoRa),
  FM-Anruffrequenzen 2 m und 70 cm (25 kHz) und die Digital-Voice-Anruffrequenzen (Region 1:
  145,375 und 433,450 MHz, je ein Kanal für DMR - CC1, TS1, TG 99 -, C4FM, P25 und NXDN, wenn das
  Gerät die Betriebsart kann und der Codeplug sie nutzt). Das Rufzeichen des Codeplugs bestimmt das Land;
  die genutzten Pläne werden in `cpgen-config.yaml` unter `bandplans:` kopiert und lassen
  sich dort ändern.
- **Relaisablagen** aus den Bandplänen (IARU Region 1 2 m, DARC 70 cm für Deutschland):
  Listet eine Quelle ein Relais ohne Eingabe, wird sie ergänzt, wenn die Ausgabe in genau
  einem Relaisbereich liegt; sonst bleibt die Eingabe leer - nie geraten.
- **Je Land für Gäste erlaubte Frequenzen** (`data/cept-frequencies.yaml`): übernommen aus
  der vom DARC zusammengestellten [CEPT-Länderliste](https://www.darc.de/der-club/referate/ausland/funken-im-ausland/cept-laenderliste/)
  („Countries with CEPT Licence“, Stand 30.08.2026). Ein Bereich gilt als erlaubt, wenn
  mindestens eine Lizenzklasse des Landes ihn nutzen darf. Es ist die Zusammenstellung des
  DARC, nicht gegen das Recht jedes Landes geprüft; ein Land, das in der Liste fehlt, sperrt
  nichts. Genutzt für [Zonen über Grenzen](#zonen-über-grenzen).
- **Kanalpläne PMR446, Freenet, LPD433** für die Zonen nur zum Empfang.
- **Betriebsfunkfrequenzen (Deutschland)** aus der VVnömL (Bundesnetzagentur, Stand April
  2025, abgerufen 25.12.2026) und der **Seefunk-Kanalplan UKW** - `data/betriebsfunk-de.yaml`.

### Relaisquellen ohne Schlüssel

| Quelle | Deckt ab | Rolle |
| --- | --- | --- |
| radioid.net | DMR-Relais weltweit; DMR-IDs und Namen der Kontakte, eigene DMR- und NXDN-ID | Erzeugt Kanäle. |
| BrandMeister | DMR-Relais weltweit; statische Talkgroups, Last Heard | Erzeugt Kanäle. |
| ÖVSV (repeater.oevsv.at, CC BY 4.0) | Österreich | Erzeugt Kanäle; hat dort Vorrang bei Frequenzen, Tönen und Status. |
| USKA (uska.ch) | Schweiz | Wie ÖVSV. |
| DL3EL-Liste über df6ax.de | Deutschland: die DARC-Relaisliste, FM mit Eingabefrequenz und CTCSS-Ton | Die Liste erzeugt Kanäle; die Netzdaten, die df6ax.de sammelt (BrandMeister, DMR+, FM-Funknetz, EchoLink), ergänzen nur Netze, Online-Status und einen fehlenden Ton. |
| SRAL (automatic.sral.fi) | Finnland; nur nichtkommerzielle Nutzung | Erzeugt Kanäle. |
| ukrepeater.net | Vereinigtes Königreich | Erzeugt Kanäle. |
| przemienniki.net | Polen und Nachbarländer (teils Kopien anderer nationaler Listen) | Erzeugt Kanäle. Seine Kopien von ukrepeater.net (UK) und SRAL (Finnland) stimmen neben dem Original nicht mit ab. |
| HearHam (hearham.com) | Weltweit, alle Betriebsarten | Erzeugt Kanäle. |
| ircDDB (status.ircddb.net) | Im ircDDB-Netz registrierte D-Star-Relais, weltweit | Erzeugt Kanäle. |
| EchoLink (echolink.org), FM-Funknetz (fmdash.dg7aa.de) | Knoten nur mit Ausgabefrequenz; alle 4 Stunden aktualisiert | Erzeugt nie einen Kanal; ergänzt Netz, Online-Status und einen fehlenden CTCSS-Ton (für Ein- und Ausgabe) bei einem Relais, das eine andere Quelle listet. |

Relais, die eine nationale Liste als QRT oder geplant meldet, bekommen keinen Kanal - per
Mehrheit, siehe [Wie die Daten geprüft und zusammengeführt werden](#wie-die-daten-geprüft-und-zusammengeführt-werden).

### Relaisquellen mit Schlüssel

| Quelle | Deckt ab | So bekommt man den Schlüssel |
| --- | --- | --- |
| repeatermap.de | Große europäische Liste, viele FM- und Digitalrelais | Unter <https://repeatermap.de/Imprint.php> beantragen und angeben, dass man cpgen zum Erzeugen von Codeplugs nutzt. |
| RepeaterBook | Große Liste, stark in Nordamerika, auch Europa | Auf repeaterbook.com registrieren, dann My Dashboard → API Access → API Apps & Tokens und dort ein Token für die App „cpgen – amateur radio codeplug generator“ anfordern. Direkter Link: <https://www.repeaterbook.com/user/api_apps.php> |
| Open Repeater (openrepeater.org) | Weitere Relais | Kostenlos: auf openrepeater.org registrieren. Ein Schlüssel erlaubt 30 Abfragen am Tag; cpgen fragt einmal je Land und Cache-Alter und wartet nach einer Ablehnung (Kontingent verbraucht) einen Tag. |

**Was ohne Schlüssel fehlt (Stand Ende 2026).** Gemessen an den zusammengeführten
Relaislisten von 11 europäischen Ländern (7.040 Relais in Betriebsarten, die cpgen
unterstützt): 23 % davon (1.614) kommen nur aus einer Quelle mit Schlüssel - 1.464 nur aus
RepeaterBook, 61 nur aus repeatermap.de, 89 aus beiden. Es fehlen vor allem:

| Anteil ohne Schlüssel fehlend | Nach Netz | Nach Betriebsart | Nach Band |
| --- | --- | --- | --- |
| Am höchsten | ohne Netz 33 % | D-Star 29 %, FM 27 % | 10 m 40 % (von 43), 23 cm 39 %, 6 m 37 % (von 52), 2 m 31 % |
| Am niedrigsten | in einem Netz 10 % | C4FM 23 %, DMR 5 % | 70 cm 19 % |

DMR-Relais stehen fast alle in den Quellen ohne Schlüssel (BrandMeister und andere),
Relais ohne Netz nicht. Nach Land: Belgien 53 %, Rumänien 54 %, Italien 34 %, Frankreich
24 %, Dänemark 23 %, Deutschland 18 %, Niederlande 15 %, Schweiz 10 %, Tschechien 8 %,
Österreich 2 %, Polen 2 % - Länder mit einer vollständigen eigenen Landesliste (ÖVSV,
przemienniki.net) verlieren fast nichts. Die Zahlen ändern sich mit den Quellen.

**RepeaterBook-Daten sind zur persönlichen Nutzung.** Die Datennutzungsregeln von
RepeaterBook (<https://www.repeaterbook.com/wiki/doku.php?id=data_use>) verbieten die
Weitergabe der Daten ohne schriftliche Erlaubnis. Ein Codeplug, der mit RepeaterBook-Token
erzeugt wurde, ist darum nur für das eigene Funkgerät - nicht weitergeben, veröffentlichen
oder anderen überlassen. Seine `SOURCES.txt` sagt das („Data courtesy of RepeaterBook.com.“).
cpgen behält RepeaterBook-Daten höchstens 30 Tage, speichert sie verschlüsselt (mit dem in
cpgen eingebauten Schlüssel, wie den API-Schlüssel: das hält sie aus dem Klartext heraus, ist
aber kein echter Schutz), folgt mit dem Token keiner
Weiterleitung, wartet nach einer Sperre so lange, wie RepeaterBooks `Retry-After` verlangt,
und schreibt nie RepeaterBook-Werte in eine Korrekturmail an eine andere Quelle - die Mail
verlinkt den RepeaterBook-Eintrag nur.

repeatermap.de antwortet mit mehreren Ländern auf einmal. cpgen ordnet feste
Relaisrufzeichen vor dem Zusammenführen ihrem Land zu, damit jedes Relais in der richtigen
Länderzone landet; ein Rufzeichen mit unbekannter oder mehrdeutiger Zuteilung wird gemeldet
statt Deutschland zugeordnet.

### Weitere Dienste

- **geoapi.world** - Koordinaten für Ortsnamen in den Punkten einer Geo-Zone. Ohne
  Schlüssel.
- **Copernicus DEM GLO-30** - das weltweite Höhenmodell des Copernicus-Programms der ESA
  (etwa 30-m-Raster), für die Erreichbarkeitsberechnung. cpgen lädt die benötigten
  1° × 1°-Kacheln als öffentliche GeoTIFF-Dateien von AWS Open Data
  (<https://registry.opendata.aws/copernicus-dem/>) - einfacher Download, ohne Konto, ohne
  Schlüssel. Eine Kachel ist einige MB bis einige zehn MB groß und bleibt dauerhaft im Cache,
  weil sich Gelände nicht ändert; nur die erste Berechnung in einer neuen Gegend lädt
  herunter.

### Wie cpgen die APIs nutzt und welche Last das erzeugt

Für alle, die wissen wollen, was cpgen im Netz tut, und für die Betreiber dieser Dienste. Alle
Abfragen kommen vom Rechner des Nutzers; ein cpgen-Server steht nicht dazwischen.

#### Regeln für jede Quelle

- Ein Download gilt für alle Codeplugs, die Oberfläche und die Kommandozeile gemeinsam, über
  den Cache auf der Festplatte. Eine zweite Erzeugung am selben Tag fragt normalerweise keine
  Relaisquelle erneut ab.
- Eine abgeschaltete Quelle oder eine, die keines der eingestellten Länder abdeckt, wird nicht
  abgefragt.
- cpgen nennt sich im User-Agent, damit ein Betreiber es erkennen kann (im Tab „Allgemein“
  überschreibbar).
- Nach einem fehlgeschlagenen Download einer Liste folgt der nächste Versuch frühestens nach
  6 Stunden (Open Repeater: nach einem Tag). Bis dahin gilt die ältere Kopie.
- Das Erneuern unter „Tools → Cache-Management“ und „Zugänge prüfen“ im Tab „Allgemein“
  fragen sofort ab, egal wie alt der Cache ist - außer ein Dienst sperrt cpgen gerade (siehe
  unten).

#### Relaislisten

| Dienst | Abfrage | Höchstens wie oft | Last |
| --- | --- | --- | --- |
| radioid.net | `/api/dmr/repeater/`, je Land | einmal je Land in `max_cache_age_days` (30 Tage) | eine Abfrage je Ergebnisseite |
| BrandMeister | `/v2/device`, das ganze Verzeichnis | einmal in 30 Tagen, für alle Länder zusammen | 1 Abfrage, etwa 13 MB |
| repeatermap.de | `/api/v1/repeaters.php` | einmal in 30 Tagen, für alle Länder zusammen | 1 Abfrage, etwa 0,4 MB |
| RepeaterBook | `/api/export.php` (Nordamerika) oder `/api/exportROW.php`, je Land | einmal je Land in 30 Tagen | 1 Abfrage, bis etwa 1,4 MB; nur wenn man selbst etwas startet, nie aus dem Hintergrund |
| Open Repeater | `/api/v1/country/…` | einmal je Land in 30 Tagen | 1 Abfrage |
| HearHam | `/api/repeaters/v1` | einmal in 30 Tagen | 1 Abfrage, etwa 11 MB |
| ÖVSV | `/api/trx` und `/api/site` | einmal in 30 Tagen | 2 Abfragen, etwa 0,4 MB |
| SRAL | `/api/stations`, `/api/radiomodes`, `/api/networks` | einmal in 30 Tagen | 3 Abfragen, etwa 0,2 MB |
| USKA, DF6AX, ukrepeater.net, przemienniki.net | je eine Datei | einmal in 30 Tagen | je 1 Abfrage, 0,1 bis 0,9 MB |
| ircDDB | eine Datei | einmal am Tag | 1 Abfrage, etwa 0,2 MB |
| EchoLink, FM-Funknetz | je eine Datei | alle 4 Stunden | je 1 Abfrage, 0,4 und 0,1 MB |

„30 Tage“ steht für `max_cache_age_days`; der Tab „Allgemein“ erlaubt 14 Tage oder mehr. Alle
Werte sind Obergrenzen und gelten nur, solange cpgen benutzt
wird: ohne Lauf keine Abfrage. Die Größen sind die der Kopien im Cache; über das Netz kann es
mehr oder weniger sein.

#### Talkgroups und Kontakte

Der größere Teil der Abfragen, denn hier ist jedes Relais, jede
Talkgroup und jede Station eine eigene Abfrage. Nur wenn ein Codeplug statische Talkgroups
oder Kontakte aus Last Heard nutzt:

| Dienst | Abfrage | Höchstens wie oft | Last |
| --- | --- | --- | --- |
| BrandMeister | `/v2/talkgroup`, `/v2/master`, `/v2/cluster` (Namen und Cluster) | einmal in 30 Tagen | je 1 Abfrage, dazu 1 je genutztem Roaming-Cluster |
| BrandMeister | `/v2/device/…/talkgroup` (statische Talkgroups) | einmal je Relais in 30 Tagen | 1 kleine Abfrage je Relais in den Zonen |
| BrandMeister | Last-Heard-Suche (Websocket) | einmal je Relais oder Talkgroup und Kalendertag | 1 kurze Verbindung, bis 200 Zeilen |
| radioid.net | `/api/dmr/user/` (Rufzeichen und Name einer gehörten DMR-ID) | einmal je DMR-ID in 30 Tagen, auch wenn die ID unbekannt ist | 1 kleine Abfrage je Station |
| radioid.net | `/api/dmr/user/`, `/api/nxdn/user/` (eigene IDs) | einmal je Rufzeichen in 30 Tagen | je 1 Abfrage |

Diese Abfragen laufen nacheinander, nie parallel. Im Hintergrund macht cpgen dazwischen
Pausen: 5 Sekunden zwischen BrandMeister-Abfragen (1 Sekunde bei Daten, die die letzte
Erzeugung trotz Fälligkeit benutzt hat) und 1 Sekunde zwischen radioid.net-Abfragen. Eine
Erzeugung holt Fehlendes ohne Pause. Die Kanalvorschau fragt weder Last Heard noch statische
Talkgroups ab.

#### Wenn ein Dienst „zu viele Anfragen“ meldet (HTTP 429)

- radioid.net: 2 Stunden keine Abfrage.
- RepeaterBook: keine Abfrage, solange `Retry-After` es verlangt, sonst 4 Stunden, auch über
  einen Neustart von cpgen hinweg. Ein abgelehnter Schlüssel wird erst nach einer Änderung
  wieder benutzt.
- Open Repeater: nächster Versuch nach einem Tag.
- BrandMeister im Hintergrund: Schluss nach 3 Fehlern in Folge.

#### Karten, Gelände und weitere Dienste

| Dienst | Wann | Last |
| --- | --- | --- |
| geoapi.world | neuer Ortsname in einer Geo-Zone | 1 Abfrage je Name in 30 Tagen, auch wenn er nicht gefunden wird |
| Copernicus DEM (AWS Open Data) | erste Erreichbarkeitsberechnung in einer Gegend | 1 Datei je 1° × 1°-Kachel, etwa 35 MB, einmalig |
| Natural Earth (GitHub) | Ländergrenzen auf der Karte | 1 Datei mit etwa 13 MB, einmalig; eine kleine für das PDF |
| Kartenkacheln (OpenStreetMap, OpenTopoMap, CARTO, Esri) | beim Ansehen einer Karte und für das PDF | die Kacheln des sichtbaren Ausschnitts vom gewählten Kartentyp; die des PDF bleiben im Cache |
| AMSAT, SatNOGS | nur bei Nutzung der Satellitenfunktionen | Bahndaten höchstens alle 12 Stunden (für eine Installation frisch), Status höchstens einmal pro Stunde, SatNOGS 2 Abfragen pro Woche |
| GitHub | Update-Prüfung von cpgen beim Start | höchstens 1 Abfrage am Tag; abschaltbar |
| GitHub, [opengd77.com](https://www.opengd77.com) | beim Öffnen des Firmware-Dialogs | wenige Abfragen |

**Beispiel.** Der Cache des Entwicklers, mehrere Codeplugs und etwa 25 Länder, im Dezember
2026: 290 Relais mit statischen Talkgroups, 953 Last-Heard-Suchen am stärksten Tag (91 an
den zwei ruhigsten) und 16.609 abgefragte DMR-IDs in rund vier Monaten, höchstens 3.981
an einem Tag. Das ist ein Vielnutzer. Ein Codeplug für ein Land ohne Last-Heard-Kontakte
braucht beim ersten Mal rund ein bis zwei Dutzend Abfragen (Schätzung), danach bis zum
Ablauf der 30 Tage nur noch ircDDB, EchoLink und FM-Funknetz. Die Zahlen oben sind mit dem
früheren Standard von 90 Tagen gemessen; mit 30 Tagen werden die DMR-IDs etwa dreimal so oft
abgefragt.

### Quellen abschalten und nennen

Jede Relaisquelle lässt sich im Tab „Allgemein“ („Repeater-Datenquellen“) abschalten,
gespeichert als `repeater_sources: {key: true/false}` in `cpgen-config.yaml`; dort werden auch
die API-Schlüssel eingetragen. Eine neue Konfiguration beginnt mit ausgeschalteten Quellen,
die einen API-Schlüssel brauchen (RepeaterBook, repeatermap.de, Open Repeater): nach dem
Eintragen des Schlüssels „Aktiv“ anhaken. Der Tab „Kanäle (Quellenvergleich)“ folgt diesen
Schaltern - „Gelistet in“ und „Fehlerquelle“ sind genau für die aktiven Quellen angehakt,
sobald eine ein- oder ausgeschaltet wird. Jeder erzeugte Codeplug enthält eine `SOURCES.txt` mit den
Quellen seiner Relaisdaten, und das Menü „Hilfe“ („Datenquellen“) und der Über-Dialog nennen
sie ebenfalls. Jede Ansicht von Relaisdaten nennt die Quellen, deren Daten sie wirklich
zeigt („Relaisdaten: …“): die Karten (in der Ecke, neben dem Kartennachweis), der
Quellenvergleich, das Fenster „alle Quellen“, das Radiohorizont-Werkzeug und jede Seite des
Codeplug-PDFs.

## Expert-Modus

**Was er ist:** ein Schalter zwischen einfacher und vollständiger Ansicht der Konfiguration.
Ohne ihn nutzt jeder Codeplug die globalen Einstellungen und die Standardwerte von cpgen -
das reicht für ein Gerät. Mit ihm kann jeder Codeplug eigene Einstellungen haben, die die
globalen überschreiben, und die feineren Einstellungen (Filter, Aufteilung der Zonen,
lizenzfreie Zonen, Cache- und Netzwerkoptionen, Log-Level) erscheinen.

**Einschalten:** Tab „Allgemein“ → „Expert-Modus (zeigt Codeplug-eigene Überschreibungen der
globalen Einstellungen und macht sie bei der Codeplug-Generierung nutzbar)“ anhaken, dann
speichern. Er wirkt sofort in der Oberfläche und steht in der Konfigurationsdatei
(`expert_mode: true`), sodass auch die Kommandozeile (`cpgen-cli`) dieselbe Einstellung
nutzt. Abhaken blendet die zusätzlichen Einstellungen wieder aus; gelöscht wird nichts.

**Standard:** Eine neue Konfiguration - aus dem Assistenten beim ersten Start oder über
**Datei → Neue Konfiguration…** - beginnt mit ausgeschaltetem Expert-Modus. Eine
Konfigurationsdatei ohne Eintrag `expert_mode` (von einer älteren cpgen-Version geschrieben)
gilt als eingeschaltet und verhält sich damit wie bisher.

**Ausgeschaltet** zeigt und nutzt cpgen nur die globalen Einstellungen:

- Jeder Codeplug-Tab zeigt nur seine Karte und den Unter-Tab „Codeplug-Einstellungen“
  (Rufzeichen, Gerät, Modell, DMR-ID, APRS) - ohne Default-Talkgroup. Seine eigenen Überschreibungen der globalen
  Einstellungen sind ausgeblendet und werden beim Erzeugen nicht genutzt - bleiben aber
  gespeichert und sind nach dem Einschalten wieder da.
- Der Tab „Zonen (global)“ blendet den Band-/Modus-/Netzfilter, „Aufteilung der Zonen“ und die
  lizenzfreien Zonen aus; sie gelten als nicht gesetzt (kein Filter, keine zusätzliche
  Aufteilung, keine PMR446-/Freenet-/LPD433-Zonen).
- Der Tab „Allgemein“ blendet „Cache-Verzeichnis“, „Max. Cache-Alter“, „HTTP-Timeout“,
  „User-Agent-Override“, die Schlüssel für radioid.net und geoapi.world, das Log-Level und
  „Zwischenergebnisse im Arbeitsspeicher“ aus.
- Der AnyTone-Kasten in „Geräte-Standardwerte“ ist ausgeblendet und „Optional Settings mit
  importieren“ ausgeschaltet (es kann Starttext und Tastenbelegung des Geräts überschreiben).

**Eingeschaltet** hat jeder Codeplug-Tab zusätzlich eigene Unter-Tabs für Zonen, Kontakte,
Talkgroups, APRS-Talkgroups und mehr. „(wie global)“ im Namen eines Unter-Tabs heißt: Dieser
Codeplug nutzt dort die globalen Einstellungen, keine eigenen.

**Wann man ihn eingeschaltet braucht:**

- Mehrere Geräte, die unterschiedliche Einstellungen brauchen - eines mit eigenen Zonen,
  Kontakten oder Talkgroups, oder eines bewusst nur auf DMR oder nur auf FM gefiltert. Ein
  Gerät, das nur DMR oder nur FM kann, bekommt ohnehin nur passende Kanäle - dafür braucht
  man den Expert-Modus nicht.
- Eigener Band-/Modus-/Netzfilter, Zonengröße und Aufteilung, oder lizenzfreie Zonen.
- Ein kürzeres max. Cache-Alter (neue Relais früher), ein längeres „HTTP-Timeout“ bei langsamer
  Verbindung oder das Log-Level DEBUG, wenn etwas schiefgeht.
- Der Import der AnyTone-Optional-Settings.

Mit einem Gerät und den Standardwerten kann man ihn ausgeschaltet lassen.

Außerdem, wenn ausgeschaltet:

- Die globalen Tabs heißen nur „Zonen“, „Kontakte“, „Talkgroups“ und „APRS-Talkgroups“ (mit
  Expert-Modus: „Zonen (global)“ usw.). Die Karte des Codeplugs ist immer offen; „Alle
  aufklappen“ und „Alle zuklappen“ sind ausgeblendet.
- Änderungen werden ohne Nachfrage gespeichert - beim Öffnen einer anderen Datei, beim
  Beenden und beim Erzeugen. Nur „Konfiguration neu einlesen“ fragt noch, denn es verwirft
  Änderungen.
- Automatisches Speichern ist immer an: Eine Minute nach der letzten Änderung wird die
  Konfiguration von selbst gespeichert. Mit Expert-Modus lässt es sich abschalten
  („Automatisch speichern“ unten in „Allgemein“; Standard an). Es überschreibt nie eine
  Datei, die ein anderes Programm (Kommandozeile, MCP-Server, ein Editor) inzwischen geändert
  hat - dann bittet die Statuszeile, selbst zu speichern oder neu einzulesen. Solange es an
  ist (auch im Expert-Modus), speichern Erzeugen, Öffnen einer anderen Datei und Beenden
  sofort, statt zu fragen oder die Minute abzuwarten.
- Die Hintergrundberechnung läuft immer, mit der Hälfte der Prozessorkerne und niedriger
  Priorität. Die Werkzeugleiste zeigt nur ihren Fortschritt und den Hinweis „Hohe CPU-Last
  ist normal - cpgen berechnet im Hintergrund die Funkreichweite vor.“; CPU-Last, Worker-Zahl, Start/Pause und Log gibt es mit
  Expert-Modus.
- „+“ rechts neben den Codeplug-Tabs (und der Assistent aus dem Tools-Menü) fragt nur Gerätename, Hersteller,
  Modell und Einsatz (Mobil-/Handfunkgerät oder Feststation) ab und übernimmt das Rufzeichen des vorhandenen Codeplugs; mit Expert-Modus
  fragt er auch das Rufzeichen. Ein Codeplug mit eigenem Rufzeichen (z. B. eine Klubstation)
  braucht keinen Expert-Modus: das Rufzeichen in seinem Tab „Codeplug-Einstellungen“ ändern,
  der immer angezeigt wird. Der neue Codeplug nutzt in beiden Fällen die globalen Zonen.
  Eine Feststation bekommt dazu ihre eigene Geo-Zone: ohne Expert-Modus als globale Zone (also in
  jedem Codeplug), mit Expert-Modus nur im neuen Codeplug.

Um einen Codeplug ins Funkgerät zu laden: Rechtsklick auf seinen Tab → „Codeplug
installieren…“. cpgen erzeugt ihn, falls seine Dateien nicht aktuell sind, und öffnet ihn im
Tab „Aktionen“.

Um anderen Geräten die Einstellungen eines Geräts zu geben: Rechtsklick auf den Tab des
Quell-Codeplugs → „Einstellungen kopieren nach…“. Dort einen oder mehrere Ziel-Codeplugs
anhaken und die Bereiche (Codeplug-Einstellungen, Geräte-Standardwerte, Zonen, Kontakte,
Talkgroups, APRS-Talkgroups, Manuelle Kanäle); der Dialog zeigt je Bereich, ob die Quelle dort
eigene Einstellungen hat oder die globalen nutzt. Codeplug-Einstellungen und
Geräte-Standardwerte sind anfangs nicht angehakt, weil sie meist zu einem Gerät gehören. Nur
die angehakten Bereiche werden ersetzt. Rufzeichen, Geräte-ID, Hersteller, Modell, DMR-ID und
APRS-Angaben der Ziele bleiben immer.

## Kommandozeile

Jedes Download-Paket enthält auch die Kommandozeile `cpgen-cli` (unter Windows
`cpgen-cli.exe`), im Installationsordner neben dem GUI-Programm `cpgen`; die Linux-Pakete
legen sie als `/usr/bin/cpgen-cli` in den Suchpfad. Beispiel (Windows, Standard-
Installationsordner):

```text
"%LOCALAPPDATA%\Programs\cpgen\cpgen-cli.exe" --help
```

Sie liest dieselbe Konfiguration, die die GUI schreibt (`~/.config/cpgen/cpgen-config.yaml`),
baut jeden Codeplug darin - je einen Ordner `<name>/` und eine `<name>.zip` im eingestellten
`output_dir:` - und gibt ihren Fortschritt aus. Der Exit-Code ist 0, wenn alle Codeplugs
gebaut wurden. Auch der Expert-Modus kommt aus der Konfiguration. So richtet man einmal alles
in der GUI ein und baut dann per Skript oder geplanter Aufgabe neu, etwa um neue Relaisdaten
zu übernehmen. Optionen:

| Option | Wirkung |
| --- | --- |
| `--config DATEI` | Eine andere Konfigurationsdatei nehmen. |
| `--output-dir ORDNER` | In einen anderen Ordner als `output_dir:` schreiben. |
| `--only RUFZEICHEN-GERÄT` | Nur diesen Codeplug bauen, z. B. `N0CALL-GD77`. |

Aus dem Quellcode (Python; die Releases werden mit 3.12 gebaut) geht dasselbe mit
`python python/cpgen.py`:

```text
git clone https://github.com/criede/cpgen-radio.git
cd cpgen-radio
uv sync
uv run python python/cpgen.py
```

## Empfehlungen und KI-Assistenten

Ein Codeplug, der wegen überschrittener Gerätegrenzen abgelehnt wurde, bekommt im Viewer
den Reiter „Empfehlungen“: cpgen probiert Änderungen an der Konfiguration aus, rechnet jede
vollständig durch und zeigt die besten mit ihren Zahlen und der genauen Änderung;
„Übernehmen“ lädt eine davon in den Editor (rückgängig machbar). Ein erzeugter Codeplug
bekommt „Platz nutzen“ mit Vorschlägen, die freien Platz nutzen und 10 % Reserve lassen.
Dafür braucht es keine KI. Für Claude Desktop und andere MCP-Clients enthalten die Pakete
außerdem den MCP-Server `cpgen-mcp`, der einem Assistenten dieselben Funktionen anbietet -
Einrichtung und Details in [FEATURES.md](FEATURES.md#mcp-server-claude-desktop-and-other-assistants).

### Den MCP-Server mit KI-Werkzeugen nutzen

`cpgen-mcp` ist ein lokaler MCP-Server über stdio: Das KI-Werkzeug startet ihn als Programm
auf Ihrem Rechner und spricht über stdin/stdout mit ihm. Kein Netzwerk-Port, kein Konto bei
cpgen; die Konfiguration verlässt den Rechner nur mit dem, was der Assistent selbst an
seinen KI-Anbieter schickt. Jedes Werkzeug unten braucht dieselben zwei Angaben: den
Programmpfad und, wahlweise, `--config` mit Ihrer Konfigurationsdatei.

Herunterladen: [Claude Desktop](https://claude.com/download) ·
[Claude Code](https://code.claude.com/docs/en/setup) ·
[VS Code](https://code.visualstudio.com/download) · [Cursor](https://cursor.com/downloads) ·
[ChatGPT Desktop](https://chatgpt.com/download) · [Codex CLI](https://github.com/openai/codex).

**Der einfache Weg: Tools > KI-Integration.** Der Dialog listet Claude Desktop, Claude Code,
VS Code (GitHub Copilot), Cursor und OpenAI Codex / ChatGPT Desktop, jeweils mit
Download-Link und ob das Werkzeug gefunden wurde. „Einrichten“ schreibt den unten gezeigten
Eintrag in die Konfigurationsdatei des Werkzeugs - nur den Server `cpgen`, alle anderen
Einstellungen bleiben - und legt vorher das Original daneben ab (`<Datei>.before-cpgen.bak`;
eine Markierung, wenn es die Datei noch nicht gab). „Rückgängig (Original wiederherstellen)“
legt genau dieses Original zurück. Eine Datei, die kein reines JSON ist (VS Code erlaubt
Kommentare), bleibt unangetastet; dann den Eintrag wie unten von Hand einfügen. Danach zeigt
der Dialog, was im Werkzeug zu tun ist (ganz beenden, neu starten, Server einschalten), und
Beispiel-Fragen zum Kopieren. Ohne Haken bei „Assistent darf Codeplugs generieren“ kommt
`--no-generate` dazu.

![Tools > KI-Integration: links die KI-Werkzeuge, rechts Datei und Eintrag, den cpgen für Claude Desktop schreibt, die Schritte im Werkzeug und Beispiel-Fragen](assets/readme/gui-ai-integration.de.png)

Dateien, die der Dialog schreibt (für den Benutzer, gültig in jedem Projekt):

| Werkzeug | Datei | Eintrag |
| --- | --- | --- |
| Claude Desktop | Windows `%APPDATA%\Claude\claude_desktop_config.json` (Store-Version: unter `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude`), macOS `~/Library/Application Support/Claude/`, Linux `~/.config/Claude/` | `mcpServers.cpgen` |
| Claude Code | `~/.claude.json` | `mcpServers.cpgen` |
| VS Code | Windows `%APPDATA%\Code\User\mcp.json`, macOS `~/Library/Application Support/Code/User/mcp.json`, Linux `~/.config/Code/User/mcp.json` | `servers.cpgen` mit `"type": "stdio"` |
| Cursor | `~/.cursor/mcp.json` | `mcpServers.cpgen` |
| Codex / ChatGPT Desktop | `~/.codex/config.toml` (oder `$CODEX_HOME`) | `[mcp_servers.cpgen]` |

**Von Hand** - dieselben Einträge, für ein Werkzeug, das nicht in der Liste steht, oder eine
Datei, die der Dialog nicht anfasst:

| Installiert aus | Programmpfad |
| --- | --- |
| Windows-Installer | `C:\Program Files\cpgen\cpgen-mcp.exe` (Installation nur für den Benutzer: `%LOCALAPPDATA%\Programs\cpgen\cpgen-mcp.exe`) |
| Windows-ZIP (portabel) | `cpgen-mcp.exe` im entpackten Ordner |
| Linux `.deb`/`.rpm` | `/usr/bin/cpgen-mcp` |
| macOS | `/Applications/cpgen.app/Contents/MacOS/cpgen-mcp` |
| Quellcode | `python python/cpgen_mcp.py` (Befehl `python`, Skript als erstes Argument) |

Ohne `--config` nimmt der Server die Datei der GUI (`~/.config/cpgen/cpgen-config.yaml`).
`--no-generate` blendet das Werkzeug zum Generieren aus; der Assistent kann dann nur lesen
und vorschlagen.

**Claude Desktop** - Settings > Developer > Edit Config (Menüs von Claude Desktop), in
`claude_desktop_config.json` eintragen, Claude Desktop neu starten:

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

**Claude Code** - im Terminal (`--` trennt Claudes Optionen von denen des Servers):

```text
claude mcp add cpgen -- "C:\Program Files\cpgen\cpgen-mcp.exe" --config "C:\Users\me\.config\cpgen\cpgen-config.yaml"
```

**VS Code (GitHub Copilot, Agent-Modus)** - `.vscode/mcp.json` im Arbeitsbereich, oder
„MCP: Open User Configuration“ für alle Arbeitsbereiche; der oberste Schlüssel heißt
`servers`:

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

**Cursor** - `~/.cursor/mcp.json` (alle Projekte) oder `.cursor/mcp.json` (ein Projekt), in
derselben `mcpServers`-Form wie bei Claude Desktop.

**OpenAI Codex CLI und ChatGPT Desktop** - Codex liest `~/.codex/config.toml`:

```toml
[mcp_servers.cpgen]
command = "/Applications/cpgen.app/Contents/MacOS/cpgen-mcp"
args = ["--config", "/Users/me/.config/cpgen/cpgen-config.yaml"]
```

oder `codex mcp add cpgen -- <Programmpfad> --config <Datei>`. Die ChatGPT-Desktop-App
nimmt lokale Server in ihren MCP-Server-Einstellungen auf (Typ STDIO, gleicher Befehl und
gleiche Argumente) und teilt sie mit Codex; Berichte aus 2026 sagen, dass solche lokalen
Werkzeuge noch nicht in jeder Art von Chat erscheinen - taucht cpgen nicht auf, Codex
nehmen. ChatGPT im Browser kann kein Programm auf Ihrem Rechner starten: Es erreicht nur
MCP-Server im Internet und funktioniert daher nicht mit `cpgen-mcp`.

Dann einfach fragen, zum Beispiel „Warum passt mein PD785-Codeplug nicht?“, „Welche Relais
um Bayreuth fehlen und warum?“ oder „Nutze den freien Platz von DL9XMPL-Home“. Der Assistent
zeigt jede Änderung als Diff und schreibt sie erst nach Ihrer Zustimmung. Danach die
cpgen-GUI schließen oder dort die Datei neu einlesen (Datei > Konfiguration neu einlesen).
Werkzeuge und Einzelheiten: [FEATURES.md](FEATURES.md#mcp-server-claude-desktop-and-other-assistants).

Die Abhängigkeiten stehen in `pyproject.toml`, mit Hashes festgeschrieben in `uv.lock`
([uv](https://docs.astral.sh/uv/)). Ohne uv: `pip install --group runtime` (pip 25.1 oder
neuer), dann `python python/cpgen.py`.

Die GUI aus dem Quellcode: `python python/config_gui.py`. Die Abdeckungsberechnung ist mit
ihrem Rust-Helfer viel schneller: `cargo build --release` in `rust/` (optional; ohne ihn
rechnet cpgen in Python). In VS Code den Python-Interpreter mit den Abhängigkeiten des
Projekts wählen, dann unter „Ausführen und Debuggen“ `cpgen: GUI` oder `cpgen: CLI` wählen und
F5 drücken. Diese Startkonfigurationen brauchen die Erweiterung „Python Debugger“ und bauen
vor dem Start die Rust-Release mit Cargo.

## Probleme melden

Erst klären, wohin das Problem gehört:

| Problem | Wo melden |
| --- | --- |
| Die Daten eines Relais sind falsch (Frequenz, Ablage, Ton, QRT) | Nicht bei cpgen, sondern bei der Quelle, mit „Daten korrigieren“ im Quellenvergleich - siehe [Wie die Daten geprüft und zusammengeführt werden](#wie-die-daten-geprüft-und-zusammengeführt-werden). Dann haben es alle Nutzer dieser Quelle richtig. |
| Eine OV-Trefffrequenz oder der Mittelpunkt eines Ortsverbands ist falsch oder fehlt | Als Issue bei cpgen - die DOK-Liste ist fest in cpgen eingebaut (siehe [Fest eingebaut](#fest-eingebaut)). |
| cpgen macht etwas falsch, stürzt ab, oder es fehlt eine Funktion | Als Issue bei cpgen. |

**So legt man ein Issue an:**

1. Man braucht ein kostenloses GitHub-Konto.
2. [github.com/criede/cpgen-radio/issues](https://github.com/criede/cpgen-radio/issues) öffnen und suchen, ob das Problem schon gemeldet
   ist; dann dort ergänzen, was man weiß, statt ein neues anzulegen.
3. Sonst auf „New issue“ klicken. Ein Problem je Issue; ein Titel, der sagt, was falsch ist
   (z. B. „AnyTone 878: Zone +BAYREUTH fehlt nach dem Erzeugen“).
4. Auf Deutsch oder Englisch schreiben und angeben:
   - die cpgen-Version (das Release, z. B. `v0.0.9`, aus dem Namen der Download-Datei), das
     Betriebssystem und ob GUI oder `cpgen-cli`;
   - Hersteller und Modell, die im Codeplug gewählt sind;
   - was man Schritt für Schritt getan hat, was man erwartet hat und was stattdessen passiert
     ist;
   - das Log: `generate.log` im Ausgabeordner des Codeplugs (auch in seiner Zip-Datei; in der
     GUI der Tab „Log“ der Codeplug-Anzeige). Bei einem Problem mit der Hintergrundberechnung
     den Text aus „Hintergrund-Log anzeigen“;
   - bei einem Problem in der GUI einen Screenshot;
   - bei Daten: den Ortsverband oder das Relais (DOK, Rufzeichen, Frequenz) und einen Beleg -
     z. B. die Webseite des Ortsverbands, die seine Frequenz nennt.
5. Die eigene `cpgen-config.yaml` nur anhängen, wenn sie nötig ist, um das Problem
   nachzustellen, und erst **nach dem Entfernen** der API-Tokens (`api_token`, `api_key`)
   sowie des eigenen Namens und der E-Mail-Adresse (`operator_name`, `operator_email`) - ein
   Issue ist öffentlich.

Eine Korrektur in der DOK-Liste oder in cpgen selbst braucht einen Entwickler und kommt mit
dem nächsten Release; die Update-Prüfung meldet, wenn es da ist. Ein dort heruntergeladenes
Update wird gegen die SHA-256-Prüfsumme des Releases geprüft und bei Abweichung verworfen.

## Weitere Dokumentation

- [QUICKSTART.de.md](QUICKSTART.de.md) - vom Download zum ersten Codeplug.
- [FEATURES.md](FEATURES.md) (englisch) - einzelne Funktionen im Detail: qdmr-Export,
  Bluetooth-Programmierung des VR-N76, Quellenkonflikte, Erzeugungsfortschritt, Kontakte und
  Last Heard, Karte, Radiohorizont-Modell, AnyTone-Optionen.
- [TODO.md](TODO.md) - Roadmap.

## Mitwirken / KI-Agenten

Siehe [AGENTS.md](AGENTS.md) für die Konventionen des Repos, [ARCHITECTURE.md](ARCHITECTURE.md)
für das Zusammenspiel der Teile und [DECISIONS.md](DECISIONS.md) für die Gründe dahinter.
[CHANGELOG_AI.md](CHANGELOG_AI.md) verzeichnet KI-gestützte Änderungen.

## Haftungsausschluss

cpgen ist freie Software, wird ohne Gewähr ("wie besehen") bereitgestellt und ist nicht
vollständig getestet. Sie kann Fehler enthalten; die verwendeten Relaisdaten stammen von
Dritten und können falsch, unvollständig oder veraltet sein. Soweit gesetzlich zulässig,
wird keinerlei Gewährleistung oder Garantie übernommen, weder ausdrücklich noch
stillschweigend, auch nicht für die Eignung zu einem bestimmten Zweck (GPL v3, Abschnitte 15
und 16).

Die Nutzung von cpgen und allem, was es erzeugt, erfolgt auf eigenes Risiko. Vor dem Laden
eines Codeplugs ins Gerät und vor dem Senden ist alles selbst zu prüfen. Für den
rechtmäßigen Betrieb des Funkgeräts ist allein die Nutzerin oder der Nutzer verantwortlich:
nur auf Frequenzen, mit Leistungen und in Betriebsarten, die die eigene Zulassung oder die
geltenden Vorschriften erlauben. cpgen leistet keine Rechtsberatung; seine Hinweise zu
Vorschriften sind unverbindliche Informationen.

Soweit gesetzlich zulässig, haften die Autoren nicht für Schäden aus der Nutzung von cpgen,
einschließlich Schäden an Funkgeräten, Datenverlust oder behördlicher Folgen. Gesetzlich
zwingende Haftung (insbesondere bei Vorsatz und grober Fahrlässigkeit, nach dem
Produkthaftungsgesetz sowie bei Verletzung von Leben, Körper oder Gesundheit) bleibt
unberührt.

## Lizenz

cpgen steht unter der GNU General Public License v3 ([LICENSE](LICENSE)).
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) nennt Software, Daten und Formate anderer,
die cpgen mitliefert oder nutzt; jedes Paket enthält auch deren Lizenztexte
(`THIRD_PARTY_LICENSES.txt`, auch unter Hilfe > Über cpgen Radio > "Lizenzen Dritter…").
