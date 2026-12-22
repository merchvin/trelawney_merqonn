# Omnichannel-Preiskalkulator & eBay-Planer – Status
Stand: 22.12.2026

## Gerade abgeschlossen
- Grundgerüst `apps/ebay_planer/` (Port 5002) angelegt.
- Liest `shared/latest_flour.csv`, speichert Planungsdaten persistent in `shared/ebay_planer_state.json`.
- Live-Kalkulation für Laden-VK und eBay-Einzel-/Bundle-Rentabilität + 2 `flour`-CSV-Exporte (Laden-VK-Update & Bundle-Neuanlage).

## Nächster Schritt
- In `hub/` als dritte laufende Anwendung (Port 5002) eintragen.
- Mit frischer `latest_flour.csv` (Filmer/BGS/Interbosch) erste Laden-VKs & eBay-Bundles exportieren.
