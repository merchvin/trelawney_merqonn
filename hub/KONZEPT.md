# Trelawney Hub – Konzept

## Ziel & Vision
Dauerhafte Browser-Startseite (`http://localhost:8000`) für Betrieb und Entwicklung aller Trelawney-/MerQonn-Projekte.

## Feste Regeln & Entscheidungen
- Läuft als leichtgewichtiger Python-Dienst ohne Fremd-Abhängigkeiten automatisch beim Systemstart (`systemd --user` Service `trelawney-hub.service`).
- Vereint App-Steuerung (`apps.json`), Projekt-Übersicht (Ebenen 1–4 aus `MASTERPLAN.md`), 1-Klick-Gemini-Snapshots, Projektakten-Editor (`STATUS.md`, `IDEEN.md`, `KONZEPT.md`), Neues-Projekt-Assistent und GitHub-Tresor-Ampel.
- Umbauten am Hub selbst werden vorab über `hub/test_hub.sh` auf Port `8001` getestet, damit die Startseite auf Port `8000` stabil bleibt.
