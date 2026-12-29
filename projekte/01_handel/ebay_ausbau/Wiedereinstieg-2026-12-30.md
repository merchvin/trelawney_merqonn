# Wiedereinstieg am 30.12.2026 · MerQonn

**Erster Schritt** — Wirtschaftlichkeit der ProNa-A4-Hefte und Collegeblöcke prüfen. Mit der folgenden Liste aus `shared/latest_flour.csv` beginnen. Einkaufspreise und aktive eBay-Angebote aktualisieren. Zuerst identische EANs suchen, dann vergleichbare Packungsgrößen und Lineaturen. Gesamtpreis inklusive mengenabhängigem Versand nach 83512 prüfen. Varianten, Aktionspreise und unbestätigten Kombiversand kennzeichnen.

| flour | Artikel | EAN | EK netto € |
|---|---|---|---:|
| 10750 | A4 Grundschulheft Lin. 7 | 4015290470477 | 0,48 |
| 10751 | A4 Grundschulheft Lin. 3 | 4015290470439 | 0,48 |
| 10752 | A4 Grundschulheft Lin. 2 | 4015290470422 | 0,48 |
| 10753 | A4 Heft Lin. 21 | 4015290470217 | 0,48 |
| 10754 | A4 Heft Lin. 20 | 4015290470200 | 0,48 |
| 10755 | Notenheft A4 Lin. 14 | 4015290474147 | 0,6 |
| 10756 | A4 Heft Lin. 26 | 4015290470262 | 0,48 |
| 10757 | A4 Heft Lin. 25 | 4015290470255 | 0,48 |
| 10758 | A4 Heft Lin. 22 | 4015290470224 | 0,48 |
| 10759 | A4 Heft Lin. 28 | 4015290470286 | 0,48 |
| 10760 | A4 Heft Lin. 27 | 4015290470279 | 0,48 |
| 10761 | A4 Collegeblock kariert m. Randlinien | 4015290472624 | 1,37 |
| 10762 | A4 Collegeblock liniert mit Randlinien | 4015290472617 | 1,37 |

Mengen nach Gewicht und Außenmaßen der verpackten Ware vergleichen. Planwerte für Warensendung bis 1 kg 3,10 €, bis 2 kg 4,00 €, Material 0,50 €, fünf Minuten zu 24 €/h, 19 % USt, 12 % eBay plus 0,35 €. Tatsächlichen Tarif prüfen. Keine starre 4-€-DB-Grenze. Erst wirtschaftliche Kandidaten vorschlagen, dann Bestand, Versand und Fotos klären. Als weiterer Lieferant ist BGS technic vorgemerkt.

## Abschluss 29.12. · Charge 10

[Übersicht](../../../shared/catalogs/Charge-10/index.html) und [24 eigene Fotos](../../../shared/catalogs/Charge-10/Fotos.html). Bei Veröffentlichung je ein 20er-Set zu 19,99 €, kalkulierter DB 1,95 €. Alle sechs per GetItem bestätigt. 120 Hefte in den Stücklisten des Planers, keine Reservierung in flour. Vor weiteren Angeboten Verkäufe und Restmengen abgleichen.

- [20 BUND Schulhefte DIN A5 Lineatur 2 liniert Blauer Engel](https://www.ebay.de/itm/880245932441) · MQ-10742-20
- [20 BUND Schulhefte DIN A5 Lineatur 3 liniert Blauer Engel](https://www.ebay.de/itm/880245932496) · MQ-10745-20
- [20 BUND Schulhefte DIN A5 Lineatur 5 kariert Blauer Engel](https://www.ebay.de/itm/880245932564) · MQ-10743-20
- [20 BUND Schulhefte DIN A5 Lineatur 6 blanko Blauer Engel](https://www.ebay.de/itm/880245987198) · MQ-10749-20
- [20 BUND Schulhefte DIN A5 Lineatur 7 Großkaro Blauer Engel](https://www.ebay.de/itm/880245987302) · MQ-10748-20
- [20 BUND Schulhefte DIN A5 Lineatur 10 kariert mit Rand Blauer Engel](https://www.ebay.de/itm/880245987411) · MQ-10746-20

A5-Lineaturen 1, 4 und 9 wegen memo-Aktionen zurückgestellt. [Preisvergleich](ProNa-A5-2026-12-29.csv). Motive können trotz gleicher EAN abweichen. Eigene Fotos und Herstelleraufdruck prüfen. Originale bei Bedarf mit ImageMagick montieren, vollständiges Set aufs Hauptbild, neue KI-Szenen erst als Vorschau. MerQonn-Standardvorlage mit Karussell, direkter API-Upload mit Vorprüfung und anschließendem GetItem-Abgleich. Versanddienst und Kosten kontrollieren, Profilnamen allein reichen nicht. 2 kg kostenlos bei Charge 10 über Profil 269369463013 und DE_DEPOST_BUECHER_WAREN_MAXI2. Das Profil 253834972013 hatte trotz Namen Hermes Päckchen geliefert.

## Lieferantenschnittstellen

- **Filmer 70023** bietet laut filmer.pdf täglich CSV per SFTP an. Die erwähnten Anhänge fehlten. [Antwortentwurf](Filmer-Antwortentwurf.md) noch nicht versandt. Serverrolle, Zugangsweg, Uhrzeit, Voll- oder Änderungsdatei, Bestände, Kategorien, EK, Maße, Bild-URLs und Nutzungsrechte klären. Muster zunächst lokal über Lieferantenartikelnummer und EAN prüfen. Pilotartikel 10887, 10918 und 10883 aus dem [Vergleich](Charge-09-Vergleich.csv). Bis dahin mit ProNa weiterarbeiten.
- **Buchbutler** API-Freischaltung läuft laut Händler. Später Bücher per Dropshipping. ISBN, Verfügbarkeit, Preisbindung, Gebühren, Bestellübergabe, Versandstatus, Storno und Retouren prüfen. Vertriebskanal offen.
- **Gemeinsames Ziel** ist ein wiederverwendbarer Import für verschiedene Lieferanten mit separater Anbindung je Datenquelle, Zuordnung zu flour und Prüfung vor Live-Änderungen.

[Ausführliche Historie](STATUS.md) einschließlich Pica und Knobelblock-Preisregel. Nutzer wünscht bei Antworten aktuelle Codex-Auslastung beider Zeitfenster mit Rücksetzung in deutscher Ortszeit und ab 80 % einen Warnhinweis. Nur tatsächlich verfügbare Messwerte angeben.
