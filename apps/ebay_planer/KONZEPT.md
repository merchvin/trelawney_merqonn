# Omnichannel-Preiskalkulator & eBay-Planer – Konzept

## Ziel
Bindeglied zwischen **Importer (Port 5001)** und **Fotostudio (Port 5000)**:
1. **Laden-Kalkulation:** Berechnet aus unrabattiertem Listen-EK (`Einkauf Preis 0`) den stationären VK (Standard: 35 % Handelsspanne + 19 % MwSt., auf 0,10 € gerundet, mind. 1,00 €) und exportiert eine gezielte `flour`-Update-CSV.
2. **eBay-Selektion & Bundle-Planung:** Prüft mit eigener Online-Zielmarge (z. B. 15 % Netto-DB, mind. 4,00 €/Paket), ab welcher Menge ein Artikel inkl. Versand & eBay-Gebühr günstiger ist als die Konkurrenz, und exportiert neue Bundles als `flour`-Import-CSV (ohne `Artikel-Nr`).
3. **Spätere Erweiterung:** Zentrale Basis für das eBay Dynamic-Pricing-Tool (Konkurrenzpreise & Preisuntergrenzen liegen bereits hier).
