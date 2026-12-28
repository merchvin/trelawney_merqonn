# eBay-Ausbau – 28.12.2026

## Ausgangslage
- Lokale flour-Datei vom 23.12., 5.678 Artikel in SQLite. Der Export enthält keine erkennbare verfügbare Stückzahl.
- 19 geplante Angebote. Die Live-Abfrage bestätigt 10833, 10834 und 10835. Die zwei lokal grünen Angebote gehören dazu. Bei 10833 fehlt lokal der Fotonachweis.
- Die 16 weiteren Bundles scheitern an Preis/Marge, GPSR und Fotos, sechs zusätzlich an Text/Kategorie.
- Am 28.12.2026 bleibt Lieferant 70029 (Interbosch) einschließlich der bisherigen Prüfliste bei Auswahl, Bearbeitung und Export ausgeschlossen.

## Erste Charge
Zuerst die 21 Einzelartikel von Lieferant 70021 mit EK, EAN und erkanntem Bildlink prüfen. Filmer (70023) hat 202 Einzelartikel mit EK und EAN, aber keine vom Planer erkannten sauberen Bildlinks.

1. Aktuellen verkaufbaren Bestand je SKU und Versandkosten beschaffen. Schwere Ware und Kabelrollen gesondert kalkulieren. Beide Exporte benötigen eine individuell gespeicherte eBay-Menge je Artikel. Bei Bundles gemeinsamen Bestand beachten.
2. Im Planer gezielt freigegebene Einzelartikel anlegen. VK bestätigen, Herstellerprofil je Produkt, Bilder, Titel, Beschreibung, Kategorie und Pflichtmerkmale prüfen.
3. Live-SKUs erneut abrufen, CSV zunächst für wenige Positionen prüfen und im Verkäufer-Cockpit testen. Importbericht und Live-Artikelnummern abgleichen. Nur erfolgreiche Positionen als veröffentlicht zählen. Dann weitere Chargen freigeben.
4. Danach Bestandsabgleich, automatische Veröffentlichung, Repricing im Simulationsmodus und kanalabhängige Preise für Amazon und Shop ausbauen. [Marketingplan](MARKETING.md) anschließen.

## MerQonn 3D-Karussell
- Das Karussell ist das gemeinsame Erkennungszeichen. Fotostudio und eBay-Planer verwenden für Vorschau und eBay-CSV die Vorlage in `shared/templates/ebay_carousel.html`. Der bearbeitbare Artikeltext bleibt separat.
- Erfolgreiche Live-Abfragen des Planers erneuern den lokalen Pool in `shared/config/carousel.json`. Das Fotostudio verwendet beim nächsten Rendern den zuletzt abgeglichenen Stand.
- Am 28.12.2026 ausdrücklich nur Vorschau und Export freigegeben. Keine automatische Änderung veröffentlichter Angebote. Vor späterer Freigabe den Live-Abgleich auf Austausch ausschließlich des Karussells begrenzen.
- Amazon soll den MerQonn-Auftritt über passende A+-Module erhalten. Vorab Berechtigung je Marke prüfen. Keine eBay-Links im Amazon-Export.

## 28.12.2026 · Neue Angebote zuerst

10724 ist auf eBay unter 880242632623 erschienen. 80,79 € je 50er-Packung, zwei Packungen. Drehung und Links des Karussells vom Händler bestätigt. Für die sieben weiteren Pica-Bundles liegen lokale Entwürfe unter shared/catalogs/pica/Charge-02/index.html. Vorläufig zwei Packungen je SKU, noch keine Bestandsfreigabe. Alte Angebote auch anhand von Modell, Farbe und Stückzahl auf Überschneidungen prüfen, da teilweise keine SKU hinterlegt ist.

## Danach · Rund 300 Altangebote mit Postversand

- Aktive Angebote samt Versandprofilen, Preisen und Mengen erfassen. Neue Tarife zum Jahreswechsel mit Gültigkeit, Maßen und Gewicht prüfen. Je Angebot DB vorher und nachher einschließlich Verpackung und Gebühren berechnen. Verlustfälle zuerst prüfen.
- Pro Modell wirtschaftliche Stückzahlen für Warensendung simulieren. Bestände aller Packungsgrößen gemeinsam führen und Nachbestellbarkeit getrennt betrachten.
- Gemischte Bundles mit kompatiblen Ergänzungen, etwa Stift und passenden Ersatzminen, über Stücklisten kalkulieren. Versand, Bestand je Komponente und Marge prüfen.
- Änderungen an laufenden Angeboten erst nach gesonderter Freigabe.
