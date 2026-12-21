# MerQonn / Trelawney – Projektstand & Übergabe
**Stand:** 21.12.2026

## 1. Systemlandschaft, Pfade & Ports
| Komponente | Port | Pfad | Status |
| :--- | :--- | :--- | :--- |
| **Trelawney Hub** | `8000` | `~/trelawney/hub/app.py` (`apps.json`, `start_hub.sh`) | Aktiv – zentrale Steuerung |
| **Lieferanten- & Artikel-Importer** | `5001` | `~/trelawney/apps/importer/app.py` (`dedup_flour.py`, `dedup_ledger.json`) | **Gehärtet** – alle flour-Import-Regeln fest im Code verankert (Neustart im Hub prüfen) |
| **MerQonn Fotostudio** | `5000` | `~/trelawney/apps/fotostudio/app.py` (`stage2.py`, `gemini_studio.py`, `uploader.py`) | Schritte 1–5 live – Feintest Schritt 4 & 5 steht an |
| **Gemeinsame Daten & Configs** | – | `~/trelawney/shared/` (`latest_flour.csv`, `config/gemini_config.json`, `imports/`, `clean_main/`, `articles/10833/`) | Frischen flour-Export nach `latest_flour.csv` legen & `--sync-art` ausführen |

---

## 2. Erledigt am 21.12.2026
- **Importer & Dedup gehärtet (`app.py` + `dedup_flour.py`):**
  - `csv.QUOTE_ALL`, UTF-8-BOM, Semikolon `;` und Einzeiler (` | `) fest eingebaut.
  - Preise mit Komma (`,`), Maße (`Länge`/`Breite`/`Höhe`) mit Punkt (`.`).
  - EK-Regel (unrabattierter Listenpreis) in KI-Text-/Vision-Prompts & CSV-Export verankert (`Einkauf Rabatt 0` bleibt leer); fehlender VK wird automatisch mit 35 % Handelsspanne + 19 % MwSt. (10-Cent-Aufrundung, min. `1,00 €`) berechnet.
  - Überschreib-Schutz: Standardmodus `Neuanlage` lässt `Artikel-Nr` komplett weg; `Update`-Modus schaltbar. `Einkauf Lieferant 0` entfällt immer (nur `Einkauf Lieferant Nummer 0`).
  - Saubere `.jpg/.jpeg`-Prüfung für `Bild 0` + Auto-Commit in `dedup_ledger.json`.
- **Lieferanten-Anfrage (FTP):** Rückfrage formuliert (Pull von Lieferanten-FTP vs. Push auf separaten 1&1-SFTP/FTP-Briefkasten, Protokoll, Format/Takt) → **warten auf Antwort**.

---

## 3. Abgeschlossene Produktiv-Imports in flour
1. **Filmer (`70023`):** 200 Artikel (`10836`–`11035`) vollständig importiert.
2. **BGS technic KG (`70028`):** 56 Artikel (`11037`–`11092`) auf unrabattierten Listen-EK & korrigierte VKs aktualisiert.
3. **Interbosch (`70029`):** 4.693 bepreiste Artikel (aus `20261219_PRODUCT.csv` + `20261219_IMAGE.csv`) importiert; 3.236 Bilder über `Bild 0` geladen; 1.454 Sonderzeichen-Bilder in `interbosch_fehlende_1454_bilder.csv` vorgemerkt (7 Nullpreis-Artikel ausgeschlossen, 3 ohne Bild).

---

## 4. Nächste Schritte für morgen (22.12.2026)

### Direktstart Importer (`Port 5001`)
1. **Bestand abgleichen:** Frischen flour-Export als `~/trelawney/shared/latest_flour.csv` ablegen und `python3 ~/trelawney/apps/importer/dedup_flour.py --sync-art ~/trelawney/shared/latest_flour.csv` ausführen.
2. **Interbosch SQLite-Katalog & Tages-Diff (`19.12.` vs. `21.12.`):**
   - Pfade & Spaltenköpfe der `*_PRODUCT.csv` / `*_IMAGE.csv` kurz ausgeben (`find` + `head`), dann Skript für `~/trelawney/shared/catalogs/interbosch.db` + Diff (Neuheiten, Preis-/Bestandsänderungen, Auslaufartikel) bauen.
3. **Interbosch 1.454 Restbilder:** Download aus `interbosch_fehlende_1454_bilder.csv` → Upload als `<code>.jpg` auf 1&1 (`uploader.py`) → 2-Spalten-Update (`Artikel-Nr` + `Bild 0`) nach flour.
4. **Lieferanten-FTP:** Sobald die Antwort da ist, entweder Python-Abruf-Cronjob (Pull) oder separaten 1&1-SFTP-Briefkasten (Push) einrichten.

### Weitere offene Baustellen
- **MerQonn Fotostudio (`Port 5000`, Prio 1 laut Masterplan):** Feintest Schritt 4 (`stage2.py`, `#10833`) & Schritt 5 (1&1-Upload, eBay-CSV, `ebay_carousel.html`, flour-Rückspiel).
- **Importer Ausbau:** Online-Preisvergleich (Serper) verfeinern (später Cronjob für ESL), übertragbare Architektur für lokale/LAN-KI (Ollama/ComfyUI) beibehalten.
