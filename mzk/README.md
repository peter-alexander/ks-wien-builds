# Wiener Mehrzweckkarte – Vektorprobe

Datenquelle: Stadt Wien – data.wien.gv.at (CC BY 4.0).

Die Vektorprobe konvertiert jedes GeoPackage ohne fachliche Filter in eigene
MBTiles. Alle vorhandenen Layer und Attribute werden übernommen. MVT enthält
zweidimensionale Geometrie; die ursprünglichen Z-Koordinaten bleiben in den
GeoPackages und sind für präzise Höhen- und Bordsteinanalysen maßgebend.

## Kacheleinstellungen

- Native Zoomstufen 16–18, Extent 16384, keine explizite Vereinfachung.
- Quell-CRS ausdrücklich EPSG:31256 (GK M34), Ziel EPSG:3857.
  Die eingebettete MA41-CRS des Testblattes hat die richtige Projektion,
  aber keine Datumstransformation; ohne Korrektur entstehen rund 105 m
  Versatz. Vor dem Überschreiben werden Projektionsparameter, Ellipsoid
  und Einheiten geprüft. Andere Grids werden abgelehnt.
  [Produktinformation der Stadt Wien](https://www.wien.gv.at/stadtplanung/mehrzweckkarte-produktinformation).
- `Real(Float32)=Real`: Die als FLOAT deklarierten MZK_OID-Werte im
  Milliardenbereich dürfen nicht auf Float32 gerundet werden.
- `Date=String`: Datumsattribute werden als OGR-Datumszeichenketten
  (`YYYY/MM/DD`) gespeichert. Nullwerte werden entsprechend dem MVT-Format
  nicht als Eigenschaften gespeichert.
- `-preserve_fid`: Original-FIDs werden als MVT-Feature-ID erhalten.
  FIDs sind nur innerhalb des Quelllayers eindeutig, nicht stadtweit;
  auch MZK_OID kann in der Quelle mehrfach vorkommen.

`tile-audit.json` vergleicht alle tatsächlich codierten Eigenschaften mit
der jeweiligen Originalzeile und dokumentiert die Anzahl der eindeutigen
Quell-FIDs je Zoomstufe und Layer. Fehlende Zeilen auf Zoom 18, unbekannte IDs
oder abweichende Attributwerte führen zum Abbruch. Auf niedrigeren Zoomstufen
wird quantisierungsbedingter Verlust ausgewiesen.
Die Position aller codierten Einzelpunkte wird ebenfalls anhand des
Original-FID geprüft: Sollkoordinate aus EPSG:31256 → EPSG:3857,
Istkoordinate aus der tatsächlichen MVT-Kachel (TMS-Zeile in XYZ umgerechnet).
Maximal zulässig ist eine Diagonale einer Quantisierungszelle (GDAL-Rundung).
Die Fehlerwerte in der JSON-Datei sind Web-Mercator-Meter, keine
Aussage zur absoluten Vermessungsgenauigkeit. Liniengeometrien und
Z-Koordinaten werden nicht auf exakte Parität geprüft.

Auf Blatt 105082 (Stand 2026-11-30) fehlt nach der korrekten Projektion
mit Extent 8192 auf Zoom 18 genau eine etwa 5,8 mm kurze Linie in XY.
Extent 16384 erhält dort alle 13.310 Quellzeilen bei rund 5,3 % größeren
komprimierten z18-Kacheln. MapLibre normalisiert Standardlinien intern
auf Extent 8192; die höhere Encoder-Auflösung ist keine Verdoppelung
der Renderer-Auflösung.

## Lokal ausführen

Mit GDAL CLI und Python-GDAL (Debian/Ubuntu: `gdal-bin python3-gdal`):

```sh
/usr/bin/python3 -m unittest discover -s mzk -p test_pilot.py
/usr/bin/python3 mzk/pilot.py sample
```

Der zweite Befehl erwartet die entpackten GeoPackages in `sample/` und einen
frischen Arbeitsordner ohne bestehende `result/*.mbtiles`. Der bestehende
Workflow `mzk-pilot.yml` führt beide Prüfungen aus und stellt das Ergebnis als
Pilot-Artefakt bereit. Er veröffentlicht keine Produktionskacheln.
