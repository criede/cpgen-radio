# cpgen
Codeplug generator

#API 
To download data from repeaterbook and repeatermap, you need API tokens. All other APIs being used by cpgen work without API keys.

##Repatermap
Apply for APi here: https://repeatermap.de/Imprint.php . Mention that you are using my cpgen application to generate a codeplug. 

##Repeaterbook
The  exacy procedure is still unclear. Information on repeaterbook API keys will be updated here when avilable. 

##Radioid.net
The API can be used without authentication

##Brandmeister
The API can be used without authentication

##geoapi.world
The API can be used without authentication

#Roadmap

bugfix: Scanlisten in main window just shows a number, not a frction and a bar graph and a percentage
Translations, auto selected by OS or manually selected

visualisation of roaming zones in the map

split of large roaming zones like geo zones (only waypoint type). This split needs to be done after spliiting in countries

option to split large waypoing geo zones by countries before spliiting into smaller groups due to size limitations

generate PDF that documents the codeplug: 
- overview map with all included channels without callsign label
- for each geo zone, scanlist, roaming zone, a map with all channels with callsign label and another without callsign label on one page.
- flip page orientation according to what fits best
- tables with all zones and geo-zones and roaming zones.
- table with channels not on map. 
- table with all channels with frequencies, location (gps and city), color code/subtone, membership of zones.  

instead of a button to generate a joint license free scan list, offer to combine the selected scanlists into one list, allowing to generate a scanlist with PDM and Freene, leaving out LPD433. 

access the zone editor from the map by klicking on the zone

checkbox to inhibit scanlist generation 

copy/paste aktivieren im log beim generieren

Bugfix: Warum werden viele TGs nicht erkannt, obwohl sie in einem Repeater statisc gemappt sind? oder sind sie das gar nciht? woher kommen die Fehler beim generieren?

warum dm0bt-70fm und dm0bt070fm2  das gleiche mit dmr..? das gleiche bei db0bt-2fm und db0bt-2fm-2

about-Menü mit Update-Funktion. update-funktion soll beim programmstart ud auf anfrage im about-Menü auf github schauen, ob es eine neue Version gibt, und diese zur Installation downloaden und installieren.

Anzeige der Roadmap im about-menü

Dokumentation im Wiki bei github und als PDF beilegen, per about aufrufbar machen.

pmr/freenet/lpd: selektierte zonen optional zusammenfassen (wie scanlists vorher)

lizenzfreie zonen: text nicht fett

kommentar bei OV-Frequenzen: Werden automatisch in GEO-Zonen aufgenommen. Dort kann ggf eine Scanlist erzeugt werden.

Doku: wie werden geo-zonen selektiert, die scanlists erzeugen

mach ein relais zum mittelpunkt einer zone

mittelpunkt einer zone aus der karte selektieren
