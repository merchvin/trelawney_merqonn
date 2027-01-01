# Fotostudio – Status (22.12.2026)

**Alle KI-Szenen ab 31.12.2026** · MerQonn AI-Support · Lieferung ohne Dekoration. Beide Hinweise immer nebeneinander. Das Fotostudio ergänzt die Zeile automatisch. Auf eBay als HTML unter der Szene in der Beschreibung.

**Charge 14 · Ciret / Color Expert** – [Fotostandard nach Artikel 15940](Ciret-Fotoworkflow.md) für Lieferant 70027 verwenden. Für andere Lieferanten als Vorlage nutzen.

- Erledigt:
  - MerQonn-Grün (#1B5352) in gemini_studio.py, stage2.py & ebay_planer/app.py synchronisiert (inkl. Syntax-Fix).
  - Schritt 3 mit frei verschiebbarem Hinweis-Stempel (/api/render/extra_badge) erweitert.
  - GPSR-Telefonnummer für global_partner bereinigt (Soft-Hyphen entfernt).
- Bundles:
  - #10835 (Heftzwecken) & #10834 (Verschluss-Clips): CSV-Testlauf scheiterte an eBay-Kategorien (107/87) bzw. Telefonnummer (2191421); gültige Blatt-Kategorien offen.
  - #10833 (Spielblöcke): Szenenfotos ausstehend (Bildlimit im Chat erreicht).

## 29.12.2026 · Gemeinsame Szenenvorlagen
In Schritt 1 eBay-Nummer aus scene_articles.json, SKU oder flour-Artikel eingeben. Schritt 3 bietet gespeicherte Zusatzfotos und die Originalvorlagen in shared/catalogs/scene_sources/<Basisnummer> als KI-Vorlage an. Erst die KI-Schaltfläche sendet das Bild an Gemini. Das Speichern einer neuen KI-Szene erfordert ein vorhandenes Hauptbild. Lokale Galerie und eBay-Bilderfolge bleiben getrennt. Vor einem Update aktuelle Live-Bilder erneut abgleichen und manuell ergänzte Fotos erhalten.

## 29.12.2026 · Gemeinsame Zusatzbilder

Schritt 3 zeigt die Bildbibliothek des Basisartikels. „Für alle Größen teilen“ gibt ein gespeichertes Zusatzfoto nach Bestätigung frei. „Als Zusatzbild übernehmen“ hängt es lokal an die gewählte Galerie an. Hauptbilder bleiben je Packung separat. Neue KI-Motive erst nach Sichtprüfung freigeben. Die Dateien unter shared/catalogs/product_gallery sind lokale Daten außerhalb von Git und gehören in die Datensicherung.

## 30.12.2026 · Mengenbilder

Für Mengenbilder ausschließlich 02.webp mit einem Einzelstück verwenden. Niemals das bisherige Hauptbild oder den gespeicherten Freisteller vervielfältigen. Nach dem Speichern bleibt Bild 02 an seiner Position. Die Warteschlange setzt die Anzahl für die Hauptbildvorschau. 20 Stück ergeben vier Reihen zu fünf, andere Stückzahlen werden automatisch verteilt. Bei fertigen Sets und Mischungen 1 wählen. Nicht die Packungsinhaltzahl mit der Zahl der Packungen verwechseln. Keine zusätzlichen Texte oder Grafiken für eBay verwenden.

332 aktive eBay-Angebote gesichtet, 35 Galerien per GetItem nach Änderung geprüft. Sicherungen und Protokoll unter shared/catalogs/Bildpruefung. Charge 12 nur lokal vorbereitet.
