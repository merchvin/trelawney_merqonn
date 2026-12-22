# Online- & Bundle-Planer (eBay & Webshop) – Status
Stand: 22.12.2026

## Gerade abgeschlossen
- Umbau auf saubere 2-Tab-Logik ohne Laden-VK-Ballast (Laden bleibt im Importer/flour).
- Tab 1: `flour`-Basisartikel flexibel filtern (Lieferant, EK, EAN, Bild 0) und einzeln oder per Massenregel (`1×` oder Bundle) planen.
- Tab 2: Eigene Tabelle `online_offers` in `shared/trelawney.db` mit 5-Punkte-Ampel (flour-Nr., Marge, GPSR, Foto/1&1, Text/Kategorie), automatischer Übernahme bestehender Bundles, Fotostudio-Queue-Übergabe, Batch-KI-Text und direktem eBay-CSV-Export.

## Nächster Schritt
- Kompletter End-to-End-Durchlauf mit einem Lieferanten (z. B. `70023` Filmer oder `70029` Interbosch) bis zum erfolgreichen Import der ersten eBay-CSV im Verkäufer-Cockpit.
