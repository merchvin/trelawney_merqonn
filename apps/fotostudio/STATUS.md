# MerQonn Fotostudio – Status
Stand: 20.12.2026 (Pause vor eBay-Ersttest)

## Gerade abgeschlossen
- `app.py`, `gemini_studio.py` und `stage2.py` gepatcht (Syntax-Check OK):
  - 5 Bugs behoben (1&1-Sammelupload `upload_article_folder`, doppelte Schritt-4/5-Blöcke, `window.currentArt`-Übergabe, VK aus `Preis: Endkundenpreis`, Thumbnail-Pfad `/article_img/...`).
  - KI-Prompt unterscheidet jetzt Einzelartikel vs. Bundle und nimmt `Marke` + `Herstellernummer` aktiv auf.
  - EU-GPSR-Herstellerregister (`shared/config/gpsr_hersteller.json`) für Filmer (`70023`), BGS (`70028`) und Interbosch (`70029`) eingebaut; eBay-CSV schreibt `C:Marke`, `C:Herstellernummer` und die offiziellen `Manufacturer ...`-Spalten.

## Exakter nächster Handgriff (Wiederaufnahme)
1. Im Trelawney Hub (Port `8000`) das Fotostudio einmal neu starten und im Browser mit `Strg + Umschalt + R` neu laden.
2. Frischen Artikel-Export aus `flour` ziehen und in Schritt 1 über „Neue flour-CSV einlesen“ hochladen (aktuell liegt dort noch der alte 264,6-KB-Stand ohne Filmer/BGS/Interbosch).
3. Funktionstest Schritt 4 & 5 mit `#10833` oder dem ersten Filmer-Artikel durchführen (Marke, GPSR-Profil, KI-Text, 1&1-Upload, eBay-CSV prüfen).

## Wichtige Hinweise beim Weiterarbeiten
- `shared/config/ebay_export.json` steht aktuell pauschal auf `default_quantity: 24` und `shipping_profile: "MerQonn Hermes kostenlos"` – vor einem echten Filmer-Upload auf eBay unbedingt prüfen.
- `shared/config/gemini_config.json` hat aktuell `text_model: "gemini-3.5-flash-lite"` – falls Schritt 4 HTTP 404 liefert, in „KI-Einstellungen“ auf `gemini-2.5-flash` umstellen.
- Vorgemerkte Erweiterung (bewusst noch nicht eingebaut): Felder für individuelle `eBay-Menge` und Versandprofil-Auswahl direkt in Schritt 4.
