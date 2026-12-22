# eBay-Ausbau – Ideen-Parkplatz

- (Alle spontanen Einfälle einfach hier als Stichpunkt parken.)

---

## eBay Dynamic-Pricing-Tool (Repricer mit Preisuntergrenzen-Schutz)
**Stand:** 22.12.2026 | **Status:** Geparkt (startet, sobald ausreichend aktive eBay-Angebote laufen)

### Ziel
Automatische, regelbasierte Preisanpassung aktiver eBay-Angebote (Einzelartikel & Bundles) anhand der günstigsten vergleichbaren Konkurrenzangebote – ohne jemals in den Verlust zu rutschen.

### Kernlogik & Preisuntergrenzen-Schutz (Hard Floor)
- **Datenbasis:** `shared/latest_flour.csv` (`Einkauf Preis 0` netto, unrabattiert) + `meta.json` (Bundle-Menge, Versandkosten, Kategorie-Gebührensatz).
- **Stückpreis-Normalisierung:** Konkurrenzangebote mit anderer Packungsgröße werden auf den **Stückpreis brutto inkl. Versand** umgerechnet (`Gesamtpreis / Menge`) und mit dem eigenen Bundle-Stückpreis verglichen.
- **Harter Mindestpreis (Hard Floor):**
  - Deckt zwingend `EK netto × Menge` + `Versand netto` + `eBay-Gebühr (% + 0,35 €)` + `19 % MwSt.` + **konfigurierbaren Mindest-Deckungsbeitrag** (z. B. `≥ 15 %` vom Netto-Umsatz **und** `≥ 4,00 €` pro Paket).
  - Liegt die Konkurrenz unter dem Hard Floor, bleibt der eigene Preis strikt auf dem Hard Floor stehen (kein Mitgehen in den Verlust) und der Artikel bekommt ein Warn-Flag.
- **Zielpreis-Regel:** Bei Spielraum über dem Hard Floor wird die günstigste relevante Konkurrenz gezielt leicht unterboten (z. B. `−0,01 €` bis `−0,02 €` je Stück bzw. `−1 %` auf den Bundle-Gesamtpreis) – nach oben begrenzt durch einen Maximalpreis.

### Technische Architektur (modular & übertragbar)
- **Schnittstellen:** eBay Browse API (Konkurrenzpreise per EAN/MPN abrufen) + eBay Inventory/Trading API (Preise aktualisieren).
- **Sicherheit:** Alle API-Zugangsdaten ausschließlich in `shared/config/` (niemals in Git/Logs).
- **Schutzmechanismen gegen Preisfehler:**
  - **Trockenlauf-Modus (Dry Run)** als Standard für neue Artikel (Änderungsvorschläge erst prüfen/freigeben).
  - **Maximaler Preissprung** pro Lauf (z. B. max. `±10 %` pro Tag) + Cooldown-Sperre gegen Preisspiralen mit anderen Repricern.
  - **Änderungs-Log** (SQLite/CSV) mit Altpreis, Neupreis, Referenz-Konkurrenzangebot und erwartetem DB.

### Nächster Schritt (bei Aktivierung)
1. eBay-Developer-Account & API-Zugang (Browse + Inventory) in `shared/config/` hinterlegen.
2. Kleines Read-Only-Prüfskript bauen, das für bestehende Angebote täglich den Konkurrenz-Stückpreis gegen den Hard Floor abgleicht (ohne automatische Preisänderung).
