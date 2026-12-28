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

## Bestandsabgleich vom 28.12.2026

Nach der Umfirmierung fehlt die frühere Verkaufshistorie. Wenige erfasste Verkäufe deshalb nicht als Nachfragesignal verwenden. Lesender Abruf ergab 302 Angebote, davon 277 Brief, 20 Warensendung, 4 Hermes und 1 DHL-Päckchen. Vier SKU-Treffer, 177 unverbindliche Titelvorschläge und 121 offene Zuordnungen. 10723 vor Neuerstellung zurückstellen, mögliches bestehendes Angebot 880209035682 mit 15 verfügbaren Einheiten prüfen. Neue Versandkalkulation nur mit Warensendung, DHL-Kleinpaket und Hermes (Paketshop im Laden). In Reiter 3 sind die ersten beiden Tarife als effektive Nettokosten einzutragen. Keine automatische Versandfreigabe nach Maßen oder Gewicht.

## Verpackungsdatenbank

Beschlossen am 28.12.2026. Zuerst die sechs Pica-Zehnerpackungen 10714, 10716, 10718, 10720, 10722 und 10695 auf eBay prüfen und geeignete Angebote gemeinsam vorbereiten. 10723 wegen des bestehenden 100er-Angebots zurückstellen. Danach die Verpackungsdatenbank im Online-Planer umsetzen. Eine flächendeckende Gewichtspflege in flour ist nicht erforderlich.

- Wiederverwendbare Verpackungsprofile für Luftpolstertaschen, Versandkartons und gebrauchte Kartons mit Bezeichnung, Leergewicht, Außenmaßen und tatsächlichen Materialkosten pflegen. Beispielwerte nicht als Ist-Kosten übernehmen.
- Je Verkaufseinheit wahlweise das fertig verpackte Bundle wiegen und vermessen oder die Gewichte aller Bestandteile mit ihren Stückzahlen multiplizieren und Verpackung sowie Füllmaterial einmal addieren. Direktmessungen haben Vorrang. Messwerte und Schätzungen getrennt kennzeichnen.
- Bei Änderung von Menge, Zusammensetzung oder Verpackung die Eignung neu prüfen. Fehlende Daten offen lassen. Für Warensendung, DHL-Kleinpaket und Hermes die zulässigen Maße und Gewichte prüfen und die günstigste passende Option samt Mindestpreis anzeigen.
- Materialkosten einmal je Sendung neben Porto, optionaler Arbeitszeit, Einkauf und Gebühren in Mindestpreis und Deckungsbeitrag einrechnen. Die wirtschaftliche Stückzahl je Versandart ermitteln und die tatsächliche Passform vor Freigabe bestätigen.
- Testfall mit dem rot-weißen VISOR-Set und einem Doppelset durchspielen. Keine automatischen Änderungen an Live-Angeboten.

## Pica-Charge · eBay-Prüfung 28.12.2026

Unter 302 aktiven Angeboten kein eindeutiges eigenes Duplikat der sechs Zehnerpacks anhand von SKU und Titel gefunden. Vor Mengenfreigabe Bestände mit kleineren Packungen abgleichen. eBay.de-Festpreissuche für PLZ 83512 nach Modellnummer und Packungsgröße, bis 50 Treffer pro Anfrage. Keine automatischen Preisänderungen.

| flour | Mindestpreis mit Hermes und 2 € Arbeit | Ergebnis |
| --- | ---: | --- |
| 10714 | 122,66 € | Kein eindeutiger Zehnerpack. Treffer mit zehn Ersatzminen aussortiert. |
| 10716, 10718, 10720, 10722 | 76,89 € | Keine eindeutigen Zehnerpacks gefunden. |
| 10695 | 27,34 € | 123493356205 zu 21,32 € inkl. Porto. 254247331265 zu 22,29 € inkl. Porto als weiterer Kandidat. Versandalternative prüfen. |

Kalkulation mit 6 € Hermes brutto, 15 % Ziel-DB, mindestens 4 € DB, ohne Verpackungsmaterial. Frühere Preisentwürfe berücksichtigen keine Arbeitszeit.

### Nachtrag · Einzelangebote auf zehn Stück hochgerechnet

28.12.2026, eBay Browse API, Ziel-PLZ 83512. Einzel-EAN mit flour abgeglichen, Neuware, mindestens zehn verfügbar, Versand für zehn Stück abgefragt. Keine Warenkorbprüfung. Momentaufnahme ohne automatische Preisänderung.

| flour | eBay-ID | 10 Stück + Versand | Gesamt |
|---|---|---|---|
| 10714 | 163579714005 | 94,90 + 2,90 | 97,80 € |
| 10716 | 314097698602 | 63,70 + 7,19 | 70,89 € |
| 10718 | 125449214495 | 63,70 + 7,19 | 70,89 € |
| 10720 | 125449214489 | 63,70 + 7,19 | 70,89 € |
| 10722 | 125449214491 | 63,70 + 7,19 | 70,89 € |
| 10695 | 407262492885 | 14,80 + 6,71 | 21,51 € |

Bei 10695 bleibt der direkte Zehnerpack für 21,32 € günstiger. Für BIG Ink kleinere Versandarten prüfen. Die fünf ursprünglichen Startpreisvorschläge liegen oberhalb der Einzelpreisvergleiche.

## Tagesabschluss 28.12.2026

Der Live-Abgleich bestätigt alle fünf Pica-Angebote. Diese Artikel nicht erneut als neue Angebote hochladen.

| flour | Angebot | Preis | eBay-Nr. |
|---|---|---|---|
| 10724 | 50 × Classic Double 559 | 80,79 € | 880242632623 |
| 10720 | 10 × BIG Ink Rot | 79,90 € | 880243054494 |
| 10722 | 10 × BIG Ink Blau | 79,90 € | 880243398328 |
| 10718 | 10 × BIG Ink Schwarz | 79,90 € | 880243398331 |
| 10716 | 10 × BIG Ink Weiß | 79,90 € | 880243398333 |

Jeweils zwei Sets beim Einstellen. Der verfügbare eBay-Ergebnisbericht und die lokale SQLite-Sicherung liegen unter Abschluss-2026-12-28.

Als Nächstes #10714 (10 × Pica Dry 3030) und #10723 (100 × Zimmermannsstifte) kalkulieren. eBay-Wettbewerb inklusive Versand prüfen, bei #10723 auch Angebot 124792570584. Preis und reservierte Mengen vor Export bestätigen. Bestehende Angebote unverändert lassen.
