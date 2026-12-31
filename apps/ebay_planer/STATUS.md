# eBay-Planer · Angebotskontrolle
Stand 29.12.2026

**31.12.2026 · [Charge 12](../../projekte/01_handel/ebay_ausbau/Charge-12/Fotoliste.md) ist live.** Sechs Angebote geprüft, Stücklisten erfasst, IONOS auf 25 beobachtete Angebote erweitert. Beim nächsten Bericht prüfen. Danach Filmer. Die 14 gestaffelten Live-Hauptbilder haben Vorrang vor den alten Rastern.

Die Startansicht lädt aktive Angebote. Die Kontrolle ruft für Warensendungsprofile und lokal zugeordnete Versandarten den konkreten Dienst per GetItem ab. Andere Dienste bleiben ausdrücklich ungeprüft. Der Filter „Versandkonflikt“ zeigt Abweichungen. Die Kontrollansicht ändert keine eBay-Angebote.

Die fünf Pica-Stücklisten aus Charge 03 und 04 werden einmalig aus pica_sets.json übernommen. Die Kalkulation enthält 0,50 € geschätztes Verpackungsmaterial für unveränderte Stücklisten. Mengen sind keine Reservierungen in flour.

Sortiment, Planung und CSV bleiben verfügbar. Die Veröffentlichung per API erfolgt separat. Vor und nach Änderungen den tatsächlichen Versanddienst prüfen. Als Nächstes die 13 Altangebote mit irreführendem Profilnamen einzeln beurteilen.

## Charge 05 und Preisautomatik
Die zehn Stücklisten aus charge05.json werden einmal übernommen. Die Preisautomatik in blockpreis.py betrifft ausschließlich 880245005238. Sie läuft beim Start von app.py und danach stündlich, solange der Prozess läuft und die Verbindung steht. Vergleich 358584903793, Neuware, EAN, Verkäufer und Titel müssen passen. Porto für PLZ 83512 wird berücksichtigt. Der Zielpreis liegt 0,10 € unter dem Vergleich inklusive Porto. Preisband 14,10 bis 16,49 Euro, Sperre für 24 Stunden auch bei unklarem Schreibausgang. Dann Angebot manuell prüfen. Verlauf in shared/knobelpreis.sqlite erhalten. Die Datei shared/knobelpreis.pause pausiert die Hintergrundprüfung. Einzelprüfung ohne Schreibzugriff auf eBay mit python3 apps/ebay_planer/blockpreis.py aus dem Projektordner. Allgemeine Margenvorgaben gelten weiterhin als Hinweis. Bei geänderten Porto-, Material- oder Zeitkosten Preisband erneut kalkulieren.

## 29.12.2026 · Angebotskontrolle und Fotostudio

„Bilder“ öffnet die lokale Galerie bei bekannter Angebotszuordnung oder eindeutigem SKU-Treffer. Die Zahl zählt gemeinsame Motive des Basisartikels. Die eBay-Bildfolge vor jedem Upload separat prüfen. Preise und Versand bleiben je Angebot erhalten.

## Preiswächter · 30.12.2026

IONOS-Cron startet unter ~/.mq-preiswatch alle drei Stunden zur Minute 17 den Preiswächter. Der Planer lädt über /preiswatch den aktuellen Bericht per SFTP. Zeitstempel prüfen. Lokale Altregel für 880245005238 mit shared/knobelpreis.pause stillgelegt, Autostart entfernt. Kein zweiter Preisschreiber.

Serverseitig aktiviert shared/config/live.enabled die Übermittlung. Zum Pausieren die Datei umbenennen. Ohne diese Datei erfolgt nur die Vorprüfung. Verkäuferdaten bleiben im HTTP-gesperrten Serverordner, Dateirechte 600. Den Refresh-Token niemals ins Repository übernehmen. Die App-Datei price_rules.json enthält die Planwerte ohne Zugangsdaten. Die Serverkopie in shared/config enthält zusätzlich die einmalige Übergangssperre des A5-Zehnerpacks. Bei Kosten-, Sortiments- oder Tarifänderungen Regeln und EAN-Auszug auf dem Server aktualisieren.

19 beobachtete Angebote. Für drei Zubehörsets fehlt der eindeutige Vergleich. Vor jeder Preisänderung prüft GetItem Eigentümer, Titel, SKU, Versanddienst, Käuferporto und bisherigen Preis. Bei Neuware mit bestätigter EAN, Menge und Versand nach 83512 gilt der günstigste bestätigte Gesamtpreis mal 0,975, abgerundet auf Cent. Keine Änderung außerhalb der Preisgrenzen. Obergrenzen rund 125 % vom Ausgangspreis, beim A5-Zehnerpack weiter 16,49 €. Beim A5-Viererpack übersteigt die Kostengrenze die Obergrenze, vor einer Freigabe kalkulatorisch prüfen.

Planwerte je Sendung in Euro. EK laut flour, Material 0,50, Arbeit 24 pro Stunde für fünf Minuten (A5-Zehner drei), USt 19 %, eBay 12 % plus 0,35. Versandansatz Brief und Warensendung 3,10, Warensendung mit Zuschlag 4,00, Hermes S 4,87, Hermes Paket 5,05, DHL Päckchen 6,00. Mindestpreis auf volle Cent aufgerundet. Keine zusätzliche Gewinnreserve. Jeder Versuch sperrt weitere automatische Änderungen für 24 Stunden, auch nach einem Timeout. Nachprüfung per GetItem. Änderungsjournal shared/config/price_log.sqlite, Bericht und Verlauf unter shared/catalogs/Preiswatch auf dem Server.
