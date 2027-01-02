# Trelawney Hub – Übergabe & Projektstand

**Pause 02.01.2027 · [Wiedereinstieg Shop und Zahlungsanbieter](projekte/02_plattform/eigener_shop/STATUS.md)** · Zuerst SSL-Status prüfen und IONOS-Postfach für PayPal klären. Keine Änderung am alten PayPal-Konto.

**02.01.2027 · eBay unverändert lassen.** Keine Änderungen an Konto, Angeboten oder Automatik veranlassen. Schließung geplant, erst auf ausdrücklichen Auftrag durchführen. Vorher die eBay-Kauflinks im Shop durch einen eigenen Bestellweg ersetzen.
**02.01.2027 · [2D-Katalog live](https://trelawney-group.com/shop/)** · Kauf über eBay, Betreiberin Trelawney MerQonn GmbH & Co. KG. Lokale Dateien in projekte/02_plattform/eigener_shop/shop/. Vor Werbung Charge 15 nachprüfen.
**02.01.2027 · [Eigener Shop](projekte/02_plattform/eigener_shop/STATUS.md) hat Vorrang vor Charge 16.** Lokaler Prototyp mit JavaScript-Anbindung für das spätere eigene 3D-Frontend.
**Preisprüfung vor jedem eBay-Upload und jeder Preisänderung** · [Marktregel](projekte/01_handel/ebay_ausbau/Marktregel.md) und AGENTS.md beachten. Charge 15 ist zur Nachprüfung markiert.
**02.01.2027 · [Charge 15](projekte/01_handel/ebay_ausbau/Charge-15/Fotoliste.md) live.** Drei Ciret-Angebote mit Hermes geprüft. Stücklisten im Planer erfasst.

**[Wiedereinstieg 02.01.2027](projekte/01_handel/ebay_ausbau/Wiedereinstieg-2027-01-02.md)** · Lokale Sicherung snapshots/2027-01-01-hOqjIK

**01.01.2027 · [Entscheidungen & nächste Schritte](http://localhost:8000/#entscheidungen)** · Eigene Produktionsfirma beschlossen, noch nicht gegründet. Haftungstrennung als Ziel prüfen. Notizen in `hub/entscheidungen.md`, Anfrageentwurf aus dem Projekt Eigenproduktion.

**01.01.2027 · [Eigenproduktion von Spielzubehör](projekte/01_handel/eigenproduktion/STATUS.md)** · Separat vorgemerkt. Laserdrucker vorhanden, Anfrage an nahe Buchbinderei vorbereitet. A5-Spielblöcke zuerst, danach Spielkartenhalter. eBay-Ausbau bleibt aktiv.

**Nachfrage vor und nach der Wiederaufnahme getrennt bewerten.** Laut Händler am 01.01.2027 erst seit ca. drei Wochen wieder aktiv, nach mehrwöchiger Kontosperre. Historischer Bestseller war das 10er-Set A5-Spielblöcke (10 × 10167). Bei Sortimentsentscheidungen den [geschützten lokalen Vermerk zur Verkaufshistorie](shared/config/ebay_historie.md) berücksichtigen. Fehlende aktuelle Verkäufe belegen keine fehlende Nachfrage. Den 10er für eine erneute Wirtschaftlichkeitsprüfung priorisieren.

**01.01.2027 · [A5 live](projekte/01_handel/ebay_ausbau/Pruefung-2027-01-01/A5-Live.md)** · 345 Angebote. 4er, 10er und 20er beendet. 24er aktualisiert, 48er zweimal zu 59,99 € verfügbar. [77 weitere Kandidaten](projekte/01_handel/ebay_ausbau/Pruefung-2027-01-01/Rest-77.csv) getrennt prüfen.


**01.01.2027 · [Marktregel für alle Angebote](projekte/01_handel/ebay_ausbau/Marktregel.md)** · Günstigsten Gesamtpreis prüfen, bei unwirtschaftlichem Marktpreis Menge neu kalkulieren oder Beendigung vorbereiten. [Auswertung](projekte/01_handel/ebay_ausbau/Pruefung-2027-01-01/Markt.html)

**[Jahresabschluss 31.12.2026 und Wiedereinstieg](projekte/01_handel/ebay_ausbau/Wiedereinstieg-2027-01-01.md)** · Chargen 12, 13 und 14 live. Dieser Stand ersetzt die älteren Tageshinweise.

**Charge 14 · Ciret / Color Expert** – [Fotostandard nach Artikel 15940](apps/fotostudio/Ciret-Fotoworkflow.md) für Lieferant 70027 verwenden. Für andere Lieferanten als Vorlage nutzen.

**31.12.2026 · [Charge 12](projekte/01_handel/ebay_ausbau/Charge-12/Fotoliste.md) ist live.** Sechs Angebote geprüft, Stücklisten erfasst, IONOS auf 25 beobachtete Angebote erweitert. Beim nächsten Bericht prüfen. Danach Filmer. Die 14 gestaffelten Live-Hauptbilder haben Vorrang vor den alten Rastern.

**[Wiedereinstieg 31.12.2026](projekte/01_handel/ebay_ausbau/Wiedereinstieg-2026-12-31.md)** — Charge 12 abgeschlossen.

Stand: 18.12.2026

## 1. Verzeichnisstruktur (`~/trelawney`)
- `hub/`
  - `app.py` (ThreadingHTTPServer auf Port 8000, steuert Apps über `apps.json`)
  - `apps.json` (App-Registry für die Kacheln auf der Hub-Startseite)
  - `start_hub.sh` (Startet Hub auf Port 8000 mit Log unter `hub/logs/hub.log` und öffnet Browser)
  - `logs/` (`hub.log`, `fotostudio.log`)
- `apps/importer/`
  - `app.py` (Flask-App auf Port 5001 – vorgeschalteter Lieferanten- & Artikel-Importer)
- `apps/fotostudio/`
  - `app.py` (Flask-App auf Port 5000 – MerQonn Fotostudio)
  - `stage2.py` (Routen & Logik für Schritt 4 Textbesprechung, Schritt 5 Übersicht/Export & KI-Einstellungen)
  - `gemini_studio.py`, `uploader.py`, `requirements.txt`, `setup.sh`, `cert.pem`, `key.pem`
  - `app.py.bak_*` (automatische Backups aus den Patches)
- `shared/`
  - `latest_flour.csv` (aktueller Artikel-Export aus flour)
  - `imports/` (Archiv für erzeugte Lieferanten- & Artikel-Import-CSVs)
  - `csv_backups/` (`flour_20261217_141327.csv`)
  - `clean_main/` (`10833.jpg`)
  - `articles/` (`10833/`)
  - `templates/` (`ebay_carousel.html`)
  - `config/` (`gemini_config.json`, `ebay_export.json`, `upload_config.json`, `ek.json`, `carousel.json`, `pricing.json`, `gpsr.json`)

## 2. Anwendungen & Ports
| ID | Name | Port | Workdir | Status |
| :--- | :--- | :--- | :--- | :--- |
| `importer` | Lieferanten- & Artikel-Importer | 5001 | `../apps/importer` | Neu angelegt, bereit zum Test |
| `fotostudio` | MerQonn Fotostudio | 5000 | `../apps/fotostudio` | Schritte 1–5 live, Schritt 4 & 5 noch im Feintest |
| Hub | Trelawney Hub | 8000 | `~/trelawney/hub` | Startseite mit Kacheln aus `apps.json` |

## 3. flour-CSV-Konventionen
- Trennzeichen: Semikolon (`;`), Dezimalzeichen: Komma (`,`), Export mit UTF-8-BOM.
- Reihenfolge in flour: **erst Lieferant anlegen, dann Artikel**.
- **Lieferanten (`businesspartners`):** 65 Spalten, Nummernkreis ab `70000` (nächste freie Nr. `70028`), `Typ=Kontakt`, `Ist Kunde=nein`, `Ist Lieferant=ja`, `Archiviert=nein`, `Preisliste=Endkundenpreis`, `Rabatt=0`.
- **Artikel (`articles`):** 50 Spalten, Nummernkreis ab `10011` (nächste freie Nr. `10836`), `Kontenzuordnung=10000`, `Leistung=0`, `Bestandsführung=1`, `Negativbestand erlaubt=1`, `Rabattfähig=1`, `Einkauf VPE0=1`, `Einkauf Menge 0=1`.
- **`Individualfeld: Eigentümer-ID`:** Bleibt im Importer standardmäßig frei.
- **API-Option (später):** flour REST API v3 verfügbar (50 €/Monat Basic, 10 Req./Min.; 119 €/Monat, 30 Req./Min.) – aktuell bewusst **CSV-Workflow**.

## 4. Aktueller Fokus (Nächster Schritt)
1. **Zuerst Importer testen:**
   - `importer`-Kachel in `~/trelawney/hub/apps.json` eintragen (Port 5001, `command`: `["/home/trelawney_f/trelawney/apps/fotostudio/venv/bin/python", "app.py"]`).
   - Importer über den Trelawney Hub starten (`http://localhost:8000`).
   - Erste Lieferanten-CSV oder PDF-Rechnung einlesen, Lieferanten-CSV (65 Spalten) und Artikel-CSV (50 Spalten) exportieren und in flour mit einem Testdatensatz importieren (prüfen, ob leere/interne Spalten wie `_id` akzeptiert werden).
2. **Danach Fotostudio weiter testen:**
   - Schritt 4 (Textbesprechung) & Schritt 5 (Übersicht, 1&1-Upload, eBay-CSV, flour-ZIP) mit Artikel `#10833`.

## 5. KI- & Hardware-Hinweis
- Gemini-API-Key liegt in `~/trelawney/shared/config/gemini_config.json` (`chmod 600`).
- Bildmodell `gemini-2.5-flash-image` lieferte im Free Tier `HTTP 429`.
- Langfristiges Ziel: übertragbare Architektur für spätere lokale/LAN-Modelle (Ollama für Text, ComfyUI für Bilder).
