# eBay-Ausbau – 28.12.2026

**Nachfrage vor und nach der Wiederaufnahme getrennt bewerten.** Laut Händler am 01.01.2027 erst seit ca. drei Wochen wieder aktiv, nach mehrwöchiger Kontosperre. Historischer Bestseller war das 10er-Set A5-Spielblöcke (10 × 10167). Bei Sortimentsentscheidungen den [geschützten lokalen Vermerk zur Verkaufshistorie](../../../shared/config/ebay_historie.md) berücksichtigen. Fehlende aktuelle Verkäufe belegen keine fehlende Nachfrage. Den 10er für eine erneute Wirtschaftlichkeitsprüfung priorisieren.

**01.01.2027 · [A5 live](Pruefung-2027-01-01/A5-Live.md)** · 345 Angebote. 4er, 10er und 20er beendet. 24er aktualisiert, 48er zweimal zu 59,99 € verfügbar. [77 weitere Kandidaten](Pruefung-2027-01-01/Rest-77.csv) getrennt prüfen.


**01.01.2027 · [Marktregel für alle Angebote](Marktregel.md)** · Günstigsten Gesamtpreis prüfen, bei unwirtschaftlichem Marktpreis Menge neu kalkulieren oder Beendigung vorbereiten. [Auswertung](Pruefung-2027-01-01/Markt.html)

**[Jahresabschluss 31.12.2026 und Wiedereinstieg](Wiedereinstieg-2027-01-01.md)** · Chargen 12, 13 und 14 live. Dieser Stand ersetzt die älteren Tageshinweise.

**Charge 14 · Ciret / Color Expert** – [Fotostandard nach Artikel 15940](../../../apps/fotostudio/Ciret-Fotoworkflow.md) für Lieferant 70027 verwenden. Für andere Lieferanten als Vorlage nutzen.

**31.12.2026 · [Charge 12](Charge-12/Fotoliste.md) ist live.** Sechs Angebote geprüft, Stücklisten erfasst, IONOS auf 25 beobachtete Angebote erweitert. Beim nächsten Bericht prüfen. Danach Filmer. Die 14 gestaffelten Live-Hauptbilder haben Vorrang vor den alten Rastern.

**[Wiedereinstieg 31.12.2026](Wiedereinstieg-2026-12-31.md)** — Charge 12 abgeschlossen.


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

## 29.12.2026 · Charge 03 veröffentlicht

GetItem bestätigt beide Angebote als aktiv, je zwei Sets, kostenlose Warensendung (268911798013). Entwurf.csv nicht erneut hochladen.
- 880244907972 · MQ-54024-10-560 · 24,99 € · je 10 × 10647 und 1 × 10711. Set ohne eigene EAN.
- 880244907995 · MQ-170-MIX4 · 36,99 € · je 1 × 10715, 10717, 10719, 10721.

Bei weiteren Freigaben Komponenten mit Altangeboten abgleichen. Keine automatische Reservierung in flour. 3030 + 4050 bereits aktiv unter 880209035683. 10714 zurückgestellt, Wettbewerb 97,80 € inklusive einmalig 2,90 € Versand für zehn Stück bestätigt.

### 29.12.2026 · Setbilder und Artikelvorlage
880244907972 und 880244907995 überarbeitet. Live geprüft, vollständiges Setfoto zuerst, danach bisherige Detailbilder. Für jedes neue Set alle Komponenten und Stückzahlen im Hauptfoto sichtbar zeigen. Originalfotos mit ImageMagick montieren, vor Veröffentlichung visuell gegen Stückliste prüfen. Für den Artikeltext shared/merqonn_bundle.py verwenden (render_listing und render_description). Nach dem Einstellen Hauptbild und Text per GetItem abgleichen. Der Helfer ist separat, im Planer noch nicht eingebunden.

## 29.12.2026 · Charge 04 aktiv
GetItem bestätigt je 2 Sets, Warensendung kostenlos, vollständige MerQonn-Beschreibungen und Bildreihenfolge inklusive Setfoto. Keine erneute Veröffentlichung. Stücklisten je Set unter shared/catalogs/pica/Charge-04.
- 880244944247 · MQ-7070-SET · 34,99 € · 10652, 10676, 10675, 10677
- 880244944325 · MQ-990-RW · 38,49 € · 10665, 10666, 10664, 10661
- 880244944362 · MQ-991-MIX · 31,49 € · 10664, 10661, 10663, 10662

Keine flour-Buchung. Je 4 Packungen 10664 und 10661 sowie je 2 aller übrigen Komponenten berücksichtigen. Nächste Idee ohne Bestandsfreigabe: zwei VISOR-Marker mit allen vier Minenfarben. Überschneidungen und Verbrauch prüfen.

## 29.12.2026 · Versandkorrektur und Angebotskontrolle
Der Name des Profils 253834972013 täuscht. Es sendet DE_HermesPackchen. Für Charge 03 und 04 wurde ausschließlich an den fünf Angeboten auf 268911798013 gewechselt. GetItem bestätigt DE_DPBuecherWarensendung und 0 € sowie unveränderte Preise, Mengen, Texte, erste Bilder und Bearbeitungszeit. 13 weitere Konflikte im alten Profil zur Einzelprüfung. Kein globaler Profilwechsel.
Vor Freigabe und nach Veröffentlichung ShippingDetails/ShippingServiceOptions/ShippingService, Kosten und DispatchTimeMax prüfen. Bei unklarem Dienst keine Versandfreigabe. Profilnamen allein reichen nicht. Planer als Kontrollansicht, CSV als Reserve.

## 29.12.2026 · Prüfung der 13 Altangebote
[Einzelprüfung mit vier Versandvarianten](Versandpruefung-2026-12-29.csv). Alle 13 am 29.12. bei GetItem mit DE_HermesPackchen, 0 € Käuferporto und Profil 253834972013. Keine Live-Änderung. Keine verpackten Maße und Gewichte belegt. Zehn EAN-Treffer, dabei Clips in 10er-, Pfannenwender in 2er- und Gleiter in 50er-Einheiten. Drei Fine Dry 7070 mit EAN 4260056158384 nur als Szenario mit EK der Blistervariante 10652 (4260056158414, 7,20 €). Tatsächlichen Einkauf vor Entscheidung klären.

Modell je Verkaufseinheit, Beträge in Euro. Hermes 6 brutto / 1,19, Post 1 kg 3,10 netto, Post 2 kg 4 netto und Kleinpaket 3,73 netto als Planwerte. Material 0,50 geschätzt, Arbeit 2, Gebühren 12 % vom Brutto-VK + 0,35, USt 19 %. Mindest-VK für 4 € und 15 % vom Nettoumsatz. Alle zehn sicheren Zuordnungen negativ in allen vier Szenarien. Nur 4 × 7070 bei den günstigeren Versandarten mit positivem DB, maximal 1,14 € und damit unter Ziel. Versandwechsel allein reicht nicht. Zuerst 534 und Clips neu bündeln oder Preise überarbeiten. Kein automatischer Wechsel.

## 29.12.2026 · Konkurrenzvergleich und Beendigung
[Marktvergleich](Konkurrenzvergleich-2026-12-29.csv) für 13 Positionen, Neuware, eBay Browse PLZ 83512, Bestellmenge inkl. Porto, keine Warenkorbprüfung oder optionalen Gutscheine. Zehn mit bestätigter EAN und EK nach Freigabe [beendet](Beendigung-2026-12-29.csv). Beim Spielblock stieg der angezeigte Preis zwischen Abrufen von 11,99 auf 14,32 €, weiterhin unter Mindestpreis. 301 aktive Angebote nach Abgleich. Drei Fine Dry 7070 bleiben aktiv, EK und EAN 7070 ohne SB prüfen. Maximaler Netto-EK je Stift für den Viererpack zum Vergleichspreis 46,91 € bei Warensendung ca. 5,48 €.

[Vorprüfung der 285 weiteren Angebote ohne SKU](Vorpruefung-Restbestand-2026-12-29.csv) mit Post 1 kg als Szenario, kein Versandnachweis. 110 negativ bereits vor Wareneinsatz, 60 weitere unter 4 € vor Wareneinsatz. Noch keine Vergleichspreise oder Beendigungsfreigabe für diese Gruppe.

## 29.12.2026 · Altangebote nach Produktgruppen
[110 Positionen](Altangebote-110-2026-12-29.csv), [Spielblöcke](Knobelblock-Szenarien-2026-12-29.csv), [Mengenvergleich](Bundlevergleich-2026-12-29.csv). Keine Live-Änderungen. Im GetItem-Abruf 107 Warensendungen und 3 Briefe. eBay-Verkäufe vor Umfirmierung fehlen. Laut Händler rund 550 Verkäufe des beendeten A5-Zehnerpacks. Historische Nachfrage bei Wiedereinstellungsentscheidung berücksichtigen.

Alle Werte in Euro je Bestellung. Simulation mit Post 1 kg zu 3,10 netto, 0,50 geschätztem Material, 24 €/h, fünf Minuten außer wo angegeben, 19 % USt, 12 % vom Brutto und 0,35 Gebühren. Preisstufen für absolute DB ohne zusätzliche 15-%-Vorgabe. Abweichende Portokosten in Szenarien ausgewiesen. Keine Freigabe nach Maßen oder Gewicht. Die echten Kosten der Brief-, DHL- und Hermes-Angebote sind separat zu prüfen.

eBay Browse, Neuware, Festpreis, PLZ 83512, Momentaufnahme mit Versand für Zielmenge und ohne Gutscheine. Vergleich über EAN und Titel, teils mehrere Einzelpackungen beim selben Verkäufer. Vergleichspreise sind keine bestätigten Verkaufspreise. Gleiche EAN kann für mehrere Varianten oder Packungsgrößen gelten. Vor Änderungen Farbe, Menge und direkte Konkurrenzsets prüfen. Fehlender Wert bedeutet keine belastbare Zuordnung. 93 EK-Kalkulationen, 73 Vergleichspreise, 66 Überschneidungen. Davon 42 negativ und 24 positiv beim jeweiligen Vergleichspreis. 4 € als Szenario, Systemeinstellungen unverändert.

Knobelblock 10167. Vergleich 358584903793 zu 12,98 je 10 + einmalig 1,80 für eine bis drei Packungen. Viererpack 267833458224 Variante 567781478397 zu 11,29, ähnliches Angebot 198283144685 ohne passende EAN zu 7,99. 20er 880209034440 mit DHL-Päckchen und 24er 880213980547 mit Hermes-Paket aktiv. Vor einer Neuauflage des Zehnerpacks verpacktes Gewicht, Außenmaße und vollständige Bearbeitungszeit messen. Bei 3,10 Versand und drei Minuten Arbeit Test zu 15,49 erwägen.

## 29.12.2026 · Charge 05 veröffentlicht
[Zehn Angebote](../../../shared/catalogs/Charge-05/index.html) mit je zwei Einheiten, GetItem bestätigt Bilder, Beschreibungen, Preise und DE_DPBuecherWarensendung zu 0 €. [Stücklisten](../../../shared/catalogs/Charge-05/Bestand.csv) im Planer geführt. In flour keine Reservierung. Bei weiteren Angeboten zusätzlich 20 × 10167, je 28 × 10648, 10703, 10162 und 10183 sowie je 2 × 10665, 10666, 10664, 10661, 10663, 10662 berücksichtigen. Live-Abgleich 311 Angebote.

A5-Zehnerpack unter 880245005238 mit neuem Setfoto zu 15,49 €. Nur dieses Angebot wird stündlich bei laufendem Planer mit 358584903793 verglichen, Preis einschließlich Versand für 83512 angleichen, mindestens 15,49 €, höchstens 16,49 €, maximal eine Änderung in 24 Stunden. Drei Minuten Arbeit, DB zum Start 1,01 €. Kein automatisches Unterbieten. Die übrigen neun bleiben bei Festpreisen.

## 29.12.2026 · Aktualisierte Regel für 880245005238
Die vorherige Preisregel ist abgelöst. Gesamtpreis von 358584903793 für 83512 minus 0,10 €, begrenzt auf 14,10–16,49 €, stündliche Prüfung im laufenden Planer, höchstens eine Änderung in 24 Stunden. Live bestätigt 14,68 € bei 14,78 € Konkurrenz, kostenlose Warensendung, neues Hauptfoto mit zehn überlappenden Blöcken. Bei drei Minuten Arbeit kalkuliert 0,43 € DB, am unteren Limit rund 0,01 €. Änderungen an Kosten vorab prüfen. Die Untergrenze hat praktisch keine Reserve.

## 29.12.2026 · Knobelblock-Fotos
10er 880245005238 und 20er 880209034440 jeweils sieben Bilder live bestätigt. Bestehende Bilder 1–3 erhalten. Positionen 4, 6, 8, 9 aus dem 24er 880213980547 angehängt. 24er unverändert. Rekonstruktion aus lokaler Fotogalerie allein würde Bilder verlieren, daher vor Aktualisierungen immer aktuellen Live-Stand einlesen. Zwei neue [Vorschauen](../../../shared/catalogs/Knobelblock/index.html) wegen geänderter Druckdetails nur lokal gespeichert.

## 29.12.2026 · Charge 06 veröffentlicht

[Pica Classic 520 Rot und Schwarz](../../../shared/catalogs/Charge-06/index.html) mit je zwei Sets. 880245542892 mit 3+3 zu 15,99 €, 880245542966 mit 4+4 zu 18,99 €. GetItem bestätigt aktive Angebote, Preis, Menge, kostenlose Warensendung, Bilder und Beschreibung. Zusätzlich je 14 Stück 10648 und 10703 einplanen. Keine Reservierung in flour.

## 29.12.2026 · Charge 07 veröffentlicht

[Pica Classic 520 Blau/Rot und Blau/Schwarz](../../../shared/catalogs/Charge-07/index.html) je 2 Sets pro Angebot. Blau/Rot 880245547314 und 880245547373, Blau/Schwarz 880245547430 und 880245547470. Jeweils 3+3 zu 15,99 € und 4+4 zu 18,99 €. GetItem bestätigt aktive Angebote, Preis, Menge, kostenlose Warensendung, drei Bilder und Beschreibung. Zusätzlich 28 × 10702 und je 14 × 10648 und 10703 einplanen. Keine Reservierung in flour. Kein eindeutiger Konkurrenztreffer mit identischem Lieferumfang.

## 29.12.2026 · Charge 08 veröffentlicht

[Pica 520](../../../shared/catalogs/Charge-08/index.html) je zwei Sets. Blau 880245553252 und 880245553420 zu 14,79 und 17,49 €. Dreifarbig 880245553567 und 880245553734 zu 15,99 und 20,49 €. GetItem bestätigt aktive Angebote, Menge, Preis, kostenlose Warensendung, Bilder und Beschreibung. Zusätzlich 38 × 10702 und je 10 × 10648 und 10703 einplanen. Keine Reservierung in flour. Damit je 66 Stück pro Farbe für Chargen 05 bis 08 bei Startmengen, Altangebote separat berücksichtigen.

Vergleich 267492009744 zu 1,35 € je blauem Marker und einmal 6,77 € für 6 und 8 Stück laut eBay. Dreifarbig bei 134011532171, 134010712022, 134011536264 rechnerisch 16,89 und 22,36 € bei einmal 5,95 € Versand. Kombiversand zwischen Farben unbestätigt.

## 29.12.2026 · Charge 09 und Filmer

[Pica BIG Dry 6040 + 6071](https://www.ebay.de/itm/880245563386) live bestätigt, 2 Sets je 28,99 € inklusive Warensendung. Zusätzlich je 2 × 10682 und 10685 einplanen, keine Reservierung in flour. [Vergleich und nächste Vorschläge](Charge-09-Vergleich.csv). eBay-Preise inklusive Versand für PLZ 83512. Kalkulation mit 3,10 € Versand, 0,50 € Material, 5 Minuten Arbeit zu 24 €/h, 19 % USt und 12 % + 0,35 € Gebühren. Jeweils geschätzter DB je Bestellung. Keine automatischen Preisänderungen.

## 29.12.2026 · Filmer und Buchbutler

**Filmer (70023)** hat einen API-Zugang angeboten. Laut Händler ist das Sortiment deutlich größer als bei Pica. Die rund 200 lokalen Artikel sind nur der bisherige Datenbestand. Als Nächstes E-Mail-Verlauf und technische Unterlagen auswerten. Prüfen, ob die API Artikelnummern, EAN, EK, Verfügbarkeit, Maße, Gewichte, Bilder und Herstellerangaben liefert und welche Bildnutzung auf Marktplätzen gestattet ist. Vor dem Import anhand der drei Filmer-Kandidaten die Zuordnung zu flour testen.

**Buchbutler** ist als späteres Handelsziel im Masterplan vorgemerkt. Die API-Freischaltung läuft. Ziel ist der Verkauf von Büchern per Dropshipping. Nach Freischaltung ISBN, Verfügbarkeit, Preisbindung, Gebühren und Versandkosten sowie Bestellübermittlung, Versandstatus, Storno und Retouren prüfen. Vertriebskanal noch offen.

## 29.12.2026 · Filmer-Schriftwechsel und ProNa

Die zweiseitige filmer.pdf bestätigt tägliche CSV-Bereitstellung per SFTP. Eine API ist in diesem Schriftwechsel nicht dokumentiert. WinSCP klärt die Serverrolle nicht. Musterdateien fehlen in der PDF. [Antwortentwurf](Filmer-Antwortentwurf.md) noch nicht versandt. Nach Eingang Artikel, Kategorie und Bestand über die Lieferantenartikelnummer abgleichen. Zunächst Test ohne Änderungen in flour oder eBay.

ProNa 70022 hat 45 Einzelpositionen mit EK und EAN. Vier EAN-Treffer bei eBay, teils abweichende Formate oder Mengen. Titelvergleich für 10741, A5 Lineatur 1, [10 Stück zu 15,99 € inklusive Versand](https://www.ebay.de/itm/257854203416). Bei 14,99 € bleiben kalkuliert 2,05 € DB mit EK 2,80 €, Warensendung 3,10 €, Material 0,50 €, Arbeit 2 €, Gebühren 12 % + 0,35 €, USt 19 %. Vor Freigabe Blattzahl, Ausführung, Bestand, verpackte Maße, Gewicht und Originalfoto prüfen. Vergleich für [5 A4-Hefte](https://www.ebay.de/itm/183907472844) 5,94 € + 4,00 € Porto. Bei 0,48 € EK je Heft rund −1,19 € DB, daher zurückgestellt.

## 29.12.2026 · ProNa 10741 korrigierter Preisvergleich

Der Vorschlag 14,99 € für zehn A5-Hefte Lineatur 1 ist verworfen. EK 0,28 € netto je Heft, Endkundenpreis laut flour 0,45 €. eBay für 83512 inkl. Porto, andere Marken mit gleicher Lineatur und Menge. Gewerblich [Landré](https://www.ebay.de/itm/264736174948) 8,49 €, privat [umixx](https://www.ebay.de/itm/177885305095) 5,40 €. Der frühere Vergleich 257854203416 zu 15,99 € hatte laut eBay keine Verkäufe. DB bei 8,49 € mit bisheriger Warensendungskalkulation und fünf Minuten Arbeit −2,63 €. Kostendeckung ab 12,15 €. Kein Upload. Zwanzig Hefte zu 16,89 € nur bei bestätigtem Versand bis 1 kg weiter prüfen. Vergleich Landré zweimal 8,49 € ohne Porto.

## 29.12.2026 · ProNa-Schulhefte mit Blauem Engel

Laut Händler tragen alle ProNa-Schulhefte im Bestand den Blauen Engel. Für den Preisvergleich zuerst die EAN aus flour mit der GTIN der Produktseite abgleichen. Marken, Motive und Blattzahl je Artikel prüfen.

10743, EAN 4015290470057, EK 0,28 € netto. Exakter GTIN-Treffer bei [memo S217005](https://www.memo.de/bund-heft-a5-lineatur-5-kariert-s2170). Tabelle und Maße bestätigen DIN A5 trotz A4 im Fließtext. BUND, Europäischer Wolf, Lineatur 5 kariert ohne Rand, 80 g/m² Recyclingpapier, Blauer Engel UZ 14b. memo nennt 16 Blatt (32 Seiten), Händler 16 Seiten. Vor Veröffentlichung am Exemplar prüfen. 0,79 € je Heft, ab 25 Stück 0,70 €. 20 Stück bei memo inklusive 5,99 € Versand für 21,79 €. Testpreis 18,99 € mit geschätzt 2,13 € DB bei Warensendung bis 1 kg. Gewicht inklusive Verpackung offen.

## 29.12.2026 · EAN-Abgleich aller neun ProNa-A5-Lineaturen

[Preise und Quellen](ProNa-A5-2026-12-29.csv) für 10741 bis 10749. Alle GTINs stimmen mit BUND bei memo überein, jeweils 16 Blatt und Blauer Engel UZ 14b. Aktionspreise für 1, 4 und 9. Für 2, 3, 5, 6, 7 und 10 sind 20er-Sets zu 18,99 € Kandidaten, sofern das versandfertige Set innerhalb des 1-kg-Tarifs bleibt. DB 2,13 € bei fünf Minuten Arbeit. Keine Veröffentlichung. Tatsächliche Motive, Blattzahl, freie Bestände und verpacktes Gewicht prüfen. Vergleich für eine Bestellung nur dieser Hefte ohne Warenkorbprüfung.

## 29.12.2026 · Korrektur ProNa A5 nach Wiegung

20 Hefte allein wiegen laut Händler etwas über 1 kg. Für sämtliche 20er-Sets ersetzt ware2kg (4,00 € laut Planer) die bisherige 3,10-€-Annahme. Die DB-Spalte in ProNa-A5-2026-12-29.csv wurde um 0,90 € nach unten korrigiert. DB bei 18,99 € jetzt 1,23 €, bei 19,99 € 1,95 €. Preisvorschlag offen. Händler erstellt [eigene Fotos für Charge 10](ProNa-Fotos-Charge-10.md). Keine Veröffentlichung.

## 29.12.2026 · Charge 10 im Fotostudio

Sechs [Beschreibungsvorschauen](../../../shared/catalogs/Charge-10/index.html) und Fotoaufträge für je 20 Hefte zu 19,99 € vorbereitet. Reihenfolge 10742, 10745, 10743, 10749, 10748, 10746. EAN-Zuordnung für alle sechs bestätigt. Fotos, Motive, Blattzahl, freie Setmengen und Verpackungsmaße noch prüfen. eBay-Profilabruf per Account API mit HTTP 403 abgewiesen. Versandprofil für Warensendung mit Zuschlag noch offen. Keine Veröffentlichung.

## 29.12.2026 · Charge 10a veröffentlicht

10742 Luchsgeschwister 880245932441, 10745 Eisvogel 880245932496, 10743 Europäischer Wolf 880245932564. GetItem jeweils aktiv, 1 × 20 Hefte zu 19,99 €, vier Fotos und Vorlage bestätigt. Je 20 Hefte einplanen, keine Reservierung in flour. Hersteller laut Rückseite VENCEREMOS. Kostenloser Dienst DE_DEPOST_BUECHER_WAREN_MAXI2, Profil 269369463013, zwei Tage Bearbeitungszeit. Planer ware2kg. Übrige Entwürfe 10749, 10748 und 10746 offen.

## 29.12.2026 · Fotoprüfung Charge 10b

[Alle 24 Originalfotos](../../../shared/catalogs/Charge-10/Fotos.html) lokal vorhanden. Die neuen Serien 10749 Raufußkauz, 10748 Fischotter und 10746 Laubfrosch stimmen mit den Entwürfen überein. Jeweils 16 Blatt A5 mit 80 g/m² laut Umschlag. EAN, Lineatur und VENCEREMOS auf den eigenen Fotos kontrolliert. Für Lineatur 10 ist die Herstellernummer 47010.

## 29.12.2026 · Charge 10b veröffentlicht

10749 Raufußkauz 880245987198, 10748 Fischotter 880245987302 und 10746 Laubfrosch 880245987411. GetItem bestätigt je 1 Set aus 20 Heften, 19,99 €, 4 Fotos, Standardbeschreibung, 2 Tage Bearbeitungszeit und kostenlose DE_DEPOST_BUECHER_WAREN_MAXI2 mit Profil 269369463013. Alle sechs Angebote der Charge 10 zusammen binden zum Start 120 Hefte. Keine Reservierung in flour.
