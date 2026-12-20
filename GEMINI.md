# Trelawney / MerQonn – Projekt-Leitlinien (GEMINI.md)
Stand: 20.12.2026

## Architektur-Grundsätze
- **Laufende Apps nicht zerbrechen:** `hub/` (Port 8000), `apps/fotostudio/` (Port 5000), `apps/importer/` (Port 5001) und `shared/` behalten ihre Pfade.
- **Übertragbarkeit:** Alle Lösungen modular und server-unabhängig entwickeln (späterer Umzug auf eigene Server/Cluster, lokale/LAN-KI wie Ollama & ComfyUI statt Cloud-Abhängigkeit).
- **Sicherheit:** Niemals API-Keys (`shared/config/`), Zertifikate (`*.pem`, `*.key`) oder Passwörter in Git, Logs oder Chat-Snapshots aufnehmen.
- **Arbeitsregel („1 Motor + 1 Labor“):** Immer max. 1 aktives Hauptprojekt aus Ebene 1 (Handel) und max. 1 Nebenprojekt aus Ebene 2/3. Neue Geistesblitze kommen sofort in die jeweilige `IDEEN.md`.

## Verbindliche flour-Import-Regeln
- **CSV-Format:** UTF-8-BOM, Semikolon `;`, `csv.QUOTE_ALL`, einzeilige Langtexte (` | `).
- **Zahlenformate:** Preise mit deutschem Komma (`,`), Maße (`Länge`/`Breite`/`Höhe`) mit englischem Punkt (`.`).
- **EK-Regel:** Niemals Rabatte in `Einkauf Preis 0` einrechnen – immer unrabattierter Listenpreis.
- **VK-Regel:** 35 % Handelsspanne + 19 % MwSt., auf volle 10 Cent aufgerundet, Mindest-VK `1,00 €`.
- **Artikel-Nr:** Bei Neuanlagen Spalte `Artikel-Nr` komplett weglassen; nur bei gezielten Updates befüllen.
- **Lieferant:** Nur `Einkauf Lieferant Nummer 0` (z. B. `70023` Filmer, `70028` BGS, `70029` Interbosch) führen.
- **Bild 0:** Nur saubere `.jpg`-URLs ohne Leerzeichen/Sonderzeichen; Sonderzeichen-Bilder über eigenen 1&1-Webspace als `<code>.jpg` nachziehen.
