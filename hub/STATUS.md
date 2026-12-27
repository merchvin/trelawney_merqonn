# Trelawney Hub – Status
Stand: 27.12.2026

## Aktueller Stand
- E-Mail über IONOS unter `http://localhost:8000/mail` nur am Hub-Rechner. „Kurzanleitung vorbereiten“ lädt `Trelawney-Kurzanleitung.pdf` aus dem Projektordner (lokal, nicht in Git). Alternativ eine PDF-, CSV-, TXT- oder Markdown-Datei bis 10 MB auswählen. Vorschau prüfen, Postfachpasswort eingeben und „Jetzt senden“ wählen. Der Hub speichert das Passwort nicht.
- Versand über `hub/mailer.py` mit SMTP über TLS. Tests im Projektordner mit `python3 -m unittest hub.test_mailer` simulieren den Versand. Der erste echte Versand steht noch aus.
- Ausgebaut zur vollständigen Startseite für Betrieb & Entwicklung (Apps, Masterplan Ebenen 1–4, 1-Klick-Snapshot-Download, Akten-Editor, Neues-Projekt-Dialog, GitHub-Ampel & 1-Klick-Backup).
- Autostart über systemd-Benutzerdienst (`trelawney-hub.service`) und Test-Modus auf Port 8001 (`hub/test_hub.sh`) eingerichtet.

## Nächster Schritt
- `http://localhost:8000` im Browser als feste Startseite eintragen und künftig alle Projekte (als Nächstes: Importer) direkt per 1-Klick-Snapshot aus dem Hub starten.
