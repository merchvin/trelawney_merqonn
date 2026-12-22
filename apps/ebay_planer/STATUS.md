# Omnichannel-Kalkulator & eBay-Planer – Status
Stand: 22.12.2026

## Gerade abgeschlossen
- Komplettumbau auf SQLite (`shared/trelawney.db`, WAL-Modus, indiziert für 100.000+ Artikel) mit serverseitiger Paginierung (100/Seite).
- Automatische Vor-Segmentierung nach EK, EAN und sauberem `Bild 0` (`fast_track`, `bundle_studio`, `kein_bild`, `nogo`, `unvollstaendig`).
- Regelbasierte Massen-Aktionen ohne manuelles Anhaken auf den gesamten aktiven Filter (Laden-VK-Massenberechnung, flour-Update-CSV, eBay-Bundle-CSV, „Top N automatisch für Fotostudio freigeben“ in `shared/fotostudio_queue.json`).

## Nächster Schritt
- Im Trelawney Hub (Port 8000) den eBay-Planer neu starten und per 1-Klick-Filter erste Laden-VKs exportieren & Top-N ans Fotostudio übergeben.
- Danach: Automatischen eBay Browse API Worker (Konkurrenzpreise per EAN im Hintergrund) an `shared/trelawney.db` andocken.
