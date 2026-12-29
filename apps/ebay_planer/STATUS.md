# eBay-Planer · Angebotskontrolle
Stand 29.12.2026

Die Startansicht lädt aktive Angebote. Die Kontrolle ruft für Warensendungsprofile und lokal zugeordnete Versandarten den konkreten Dienst per GetItem ab. Andere Dienste bleiben ausdrücklich ungeprüft. Der Filter „Versandkonflikt“ zeigt Abweichungen. Die Kontrollansicht ändert keine eBay-Angebote.

Die fünf Pica-Stücklisten aus Charge 03 und 04 werden einmalig aus pica_sets.json übernommen. Die Kalkulation enthält 0,50 € geschätztes Verpackungsmaterial für unveränderte Stücklisten. Mengen sind keine Reservierungen in flour.

Sortiment, Planung und CSV bleiben verfügbar. Die Veröffentlichung per API erfolgt separat. Vor und nach Änderungen den tatsächlichen Versanddienst prüfen. Als Nächstes die 13 Altangebote mit irreführendem Profilnamen einzeln beurteilen.

## Charge 05 und Preisautomatik
Die zehn Stücklisten aus charge05.json werden einmal übernommen. Die Preisautomatik in blockpreis.py betrifft ausschließlich 880245005238. Sie läuft beim Start von app.py und danach stündlich, solange der Prozess läuft und die Verbindung steht. Vergleich 358584903793, Neuware, EAN, Verkäufer und Titel müssen passen. Porto für PLZ 83512 wird berücksichtigt. Der Zielpreis liegt 0,10 € unter dem Vergleich inklusive Porto. Preisband 14,10 bis 16,49 Euro, Sperre für 24 Stunden auch bei unklarem Schreibausgang. Dann Angebot manuell prüfen. Verlauf in shared/knobelpreis.sqlite erhalten. Die Datei shared/knobelpreis.pause pausiert die Hintergrundprüfung. Einzelprüfung ohne Schreibzugriff auf eBay mit python3 apps/ebay_planer/blockpreis.py aus dem Projektordner. Allgemeine Margenvorgaben gelten weiterhin als Hinweis. Bei geänderten Porto-, Material- oder Zeitkosten Preisband erneut kalkulieren.

## 29.12.2026 · Angebotskontrolle und Fotostudio

„Bilder“ öffnet die lokale Galerie bei bekannter Angebotszuordnung oder eindeutigem SKU-Treffer. Die Zahl zählt gemeinsame Motive des Basisartikels. Die eBay-Bildfolge vor jedem Upload separat prüfen. Preise und Versand bleiben je Angebot erhalten.
