# MerQonn / Trelawney – Projektstand & Übergabe

**Nachfrage vor und nach der Wiederaufnahme getrennt bewerten.** Laut Händler am 01.01.2027 erst seit ca. drei Wochen wieder aktiv, nach mehrwöchiger Kontosperre. Historischer Bestseller war das 10er-Set A5-Spielblöcke (10 × 10167). Bei Sortimentsentscheidungen den [geschützten lokalen Vermerk zur Verkaufshistorie](shared/config/ebay_historie.md) berücksichtigen. Fehlende aktuelle Verkäufe belegen keine fehlende Nachfrage. Den 10er für eine erneute Wirtschaftlichkeitsprüfung priorisieren.

**01.01.2027 · [A5 live](projekte/01_handel/ebay_ausbau/Pruefung-2027-01-01/A5-Live.md)** · 345 Angebote. 4er, 10er und 20er beendet. 24er aktualisiert, 48er zweimal zu 59,99 € verfügbar. [77 weitere Kandidaten](projekte/01_handel/ebay_ausbau/Pruefung-2027-01-01/Rest-77.csv) getrennt prüfen.

**[Jahresabschluss 31.12.2026 und Wiedereinstieg](projekte/01_handel/ebay_ausbau/Wiedereinstieg-2027-01-01.md)** · Chargen 12, 13 und 14 live. Dieser Stand ersetzt die älteren Tageshinweise.

**Charge 14 · Ciret / Color Expert** – [Fotostandard nach Artikel 15940](apps/fotostudio/Ciret-Fotoworkflow.md) für Lieferant 70027 verwenden. Für andere Lieferanten als Vorlage nutzen.

**31.12.2026 · [Charge 12](projekte/01_handel/ebay_ausbau/Charge-12/Fotoliste.md) ist live.** Sechs Angebote geprüft, Stücklisten erfasst, IONOS auf 25 beobachtete Angebote erweitert. Beim nächsten Bericht prüfen. Danach Filmer. Die 14 gestaffelten Live-Hauptbilder haben Vorrang vor den alten Rastern.

**[Wiedereinstieg 31.12.2026](projekte/01_handel/ebay_ausbau/Wiedereinstieg-2026-12-31.md)** — Charge 12 abgeschlossen.

**Stand:** 19.12.2026

## 1. Systemlandschaft, Pfade & Ports
| Komponente | Port | Pfad | Status |
| :--- | :--- | :--- | :--- |
| **Trelawney Hub** | `8000` | `~/trelawney/hub/app.py` (`apps.json`, `start_hub.sh`) | Aktiv – zentrale Steuerung |
| **Lieferanten- & Artikel-Importer** | `5001` | `~/trelawney/apps/importer/app.py` (`dedup_flour.py`, `dedup_ledger.json`) | Im Einsatz – Regeln noch fest in `app.py` zu gießen |
| **MerQonn Fotostudio** | `5000` | `~/trelawney/apps/fotostudio/app.py` (`stage2.py`, `gemini_studio.py`, `uploader.py`) | Schritte 1–5 live – Feintest Schritt 4 & 5 steht als Nächstes an |
| **Gemeinsame Daten & Configs** | – | `~/trelawney/shared/` (`latest_flour.csv`, `config/gemini_config.json`, `imports/`, `clean_main/`, `articles/10833/`) | `latest_flour.csv` nach heutigem Import frisch aus flour exportieren |

---

## 2. Abgeschlossene Produktiv-Imports in flour
1. **Filmer (Lieferant `70023`):**
   - **200 Artikel** (`10836`–`11035`) vollständig importiert (nach kurzem Überschreib-Vorfall wieder sauber hergestellt).
2. **BGS technic KG (Lieferant `70028`):**
   - **56 Artikel** aus Rechnung `4989073` (`11037`–`11092`) importiert und per Update auf unrabattierten Listen-EK und korrigierte VKs aktualisiert.
3. **Interbosch (Lieferant `70029`):**
   - **4.693 bepreiste Artikel** (dedupliziert aus 4.700 eindeutigen `Code`-Artikeln / 12.496 Verpackungszeilen aus `20261219_PRODUCT.csv` + `20261219_IMAGE.csv`) erfolgreich als Neuanlage in flour hochgeladen.
   - **7 Artikel mit EK `0,00 €`** (`015618`–`015621`, `016321`, `016543`, `016576`) zur Sicherheit ausgeschlossen.
   - Alle 300 Kategorien (11 Haupt-, 62 Unter-, 227 Detailkategorien) sowie 86 Titel-Reste komplett ins Deutsche übersetzt (`Individualfeld: Shop-Kategorie`, `Tags`); 4.356 deutsche Langtexte bereinigt.
   - **3.236 Produktbilder (69,0 %)** direkt über saubere URLs in `Bild 0` eingelesen (inkl. +447 geretteter Bilder über Fallback auf `Afbeelding 1–6`).
   - **1.454 Artikel** mit Leerzeichen/Sonderzeichen in der Bild-URL sind in `interbosch_fehlende_1454_bilder.csv` für den Nachlauf vorgemerkt (3 weitere Artikel haben im Feed kein Bild: `015138`, `015478`, `016375`).

---

## 3. Verbindliche flour-Import-Regeln (erprobt & gesichert)
- **CSV-Standard:** UTF-8 mit BOM, Trennzeichen `;`, Textbegrenzung `"` mit **`csv.QUOTE_ALL`**. Mehrzeilige Texte (`Langtext`) mit ` | ` auf exakt eine physische Zeile pro Artikel zusammenziehen.
- **Zahlenformate (wichtig!):**
  - **Preise** (`Einkauf Preis 0`, `Preis: Endkundenpreis`): **Deutsches Komma (`,`)**.
  - **Maße** (`Länge`, `Breite`, `Höhe`): **Englischer Punkt (`.`)** – Kommas verursachen in flour `ValidationError: Cast to Number failed`.
- **Keine Rabatte in den EK einrechnen:** Für `Einkauf Preis 0` und die VK-Kalkulation gilt **immer** der unrabattierte Listenpreis (`Preis €` bzw. `Basisverkoopprijs`; keine Aktions- oder Staffelrabatte).
- **VK-Kalkulation:** 35 % Handelsspanne + 19 % MwSt. (durchgängig deutscher Steuersatz), aufgerundet auf volle 10-Cent-Schritte, Mindest-VK `1,00 €`.
- **Schutz gegen Überschreiben (`Artikel-Nr`):**
  - **Neuanlage:** Spalte **`Artikel-Nr` komplett weglassen** → flour vergibt automatisch die nächsten freien Nummern.
  - **Update bestehender Artikel:** Spalte **`Artikel-Nr`** exakt befüllen und im flour-Importdialog zuordnen.
- **Lieferantenzuordnung:** Nur **`Einkauf Lieferant Nummer 0`** (z. B. `70023`, `70028`, `70029`) in der CSV führen und `Einkauf Lieferant 0` weglassen, damit die flour-KI-Zuordnung sauber trifft.
- **Bilder über `Bild 0`:** flour lädt externe `.jpg`-URLs automatisch herunter, **sofern keine Leerzeichen oder Sonderzeichen** enthalten sind (`^https://[A-Za-z0-9._/-]+$`). Leerzeichen (auch `%20`) und Klammern werden ignoriert → für solche Bilder eigenen Webspace (1&1 `uploader.py`) mit sauberem Dateinamen (`<code>.jpg`) verwenden.

---

## 4. Nächste Schritte (Priorisierte Roadmap)

### Prio 1 – MerQonn Fotostudio (`Port 5000`)
1. Frischen Artikel-Export aus flour nach `~/trelawney/shared/latest_flour.csv` legen (enthält dann Filmer, BGS und Interbosch).
2. **Feintest Schritt 4 (`stage2.py`):** Textbesprechung & KI-Einstellungen mit Artikel `#10833` prüfen (inkl. sauberem Fehlerhandling ohne Free-Tier-429-Stolpersteine).
3. **Feintest Schritt 5:** 1&1-Bild-Upload (`uploader.py`), eBay-CSV & `ebay_carousel.html` sowie flour-Rückspiel (direkt im geprüften `QUOTE_ALL`-Format) testen.

### Prio 2 – Interbosch Restbilder & täglicher Neuheiten-Wächter (`Port 5001`)
1. **1.454 fehlende Bilder nachziehen:** Aus `interbosch_fehlende_1454_bilder.csv` per Python-Skript herunterladen, sauber als `<code>.jpg` via `uploader.py` auf 1&1 ablegen und über ein 2-Spalten-Update (`Artikel-Nr` + `Bild 0`, gematcht gegen den frischen flour-Export) in einem Rutsch in flour einspielen.
2. **Interbosch SQLite-Katalog & Diff-Tool im Importer:**
   - Nächtliche `*_PRODUCT.csv` + `*_IMAGE.csv` automatisch einlesen, deduplizieren (`STK` bevorzugt), übersetzen und mit allen bis zu 7 Bild-URLs in `~/trelawney/shared/catalogs/interbosch.db` speichern.
   - Täglichen Diff gegen Vortag erstellen: echte Neuheiten (`first_seen` + `Nieuw product`), Preis-/Bestandsänderungen und Auslauf-Warnungen (`Uitlopend`) für bereits gelistete Artikel.
   - Reiter „Katalog / Vorschläge“ in der Importer-UI (Filter nach Kategorie, EK-Spanne, Verfügbarkeit, Neuheiten) mit 1-Klick-Übergabe in den flour-Export.

### Prio 3 – Importer (`app.py`) dauerhaft härten & Ausbau
1. Alle verbindlichen Regeln aus Abschnitt 3 (kein Rabatt im EK, Neuanlage ohne `Artikel-Nr`, `QUOTE_ALL`, Dezimalpunkt bei Maßen, Auto-Commit in `dedup_ledger.json`) fest in `~/trelawney/apps/importer/app.py` (inkl. PDF-Parser-Prompt) verankern.
2. Online-Preisvergleich (Serper) verfeinern und später per Cronjob an **Funketiketten (ESL)** anbinden.
3. Übertragbare Architektur für lokale/LAN-KI-Modelle (Ollama für Text, ComfyUI für Bilder) beibehalten.
