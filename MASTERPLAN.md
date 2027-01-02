# Trelawney / MerQonn – Masterplan

**01.01.2027 · [Eigenproduktion von Spielzubehör](projekte/01_handel/eigenproduktion/STATUS.md)** · Separat vorgemerkt. Laserdrucker vorhanden, Anfrage an nahe Buchbinderei vorbereitet. A5-Spielblöcke zuerst, danach Spielkartenhalter. eBay-Ausbau bleibt aktiv.

**Handel · [Wiedereinstieg 30.12.2026](projekte/01_handel/ebay_ausbau/Wiedereinstieg-2026-12-30.md)** — Charge 10 abgeschlossen. Weiter mit ProNa A4 und Collegeblöcken. Filmer und Buchbutler sind vorgemerkt.

Stand: 02.01.2027

> **Arbeitsregel:** Maximal **1 aktives Motor-Projekt** (Ebene 1) + **1 aktives Nebenprojekt** (Ebene 2/3). Alles andere bleibt sauber geparkt.

## Ebene 1 – Der Motor (Handel, Umsatz & Datenfundament)
| Projekt | Ordner | Status | Nächster Meilenstein |
| :--- | :--- | :--- | :--- |
| **Trelawney Hub** | `hub/` | Aktiv (Port 8000) | Zentrale App-Steuerung |
| **Lieferanten- & Artikel-Importer** | `apps/importer/` | Aktiv (Port 5001) | Import-Regeln härten, Interbosch Restbilder & SQLite-Diff |
| **MerQonn Fotostudio** | `apps/fotostudio/` | Aktiv (Port 5000) | Feintest Schritt 4 & 5 (`#10833`), eBay-CSV & 1&1-Upload |
| **[eBay-Ausbau](projekte/01_handel/ebay_ausbau/STATUS.md)** | `apps/ebay_planer/` | Bestandspflege | Charge 15 nachprüfen, neuer Shop vor Charge 16 |
| **Eigenproduktion Spielzubehör** | `projekte/01_handel/eigenproduktion` | Gründung beschlossen | Haftungstrennung klären und Buchbinderei anfragen |
| **Filmer-Datenimport** | `apps/importer/` | Tägliche CSV per SFTP angeboten | Serverzuständigkeit, Musterdateien und Bildrechte klären |
| **Buchbutler – Bücher per Dropshipping** | `projekte/01_handel/` | Für später vorgemerkt, API-Freischaltung läuft | Nach Freischaltung Sortiment, Kalkulation und Bestellablauf bis zur Retoure prüfen |
| **[Verpackungsdatenbank](projekte/01_handel/ebay_ausbau/STATUS.md#verpackungsdatenbank)** | `apps/ebay_planer/` | Geplant nach der Pica-Charge | Versandgewicht, Außenmaße und Materialkosten je Verkaufseinheit erfassen |
| **[Marketing und Social Media](projekte/01_handel/ebay_ausbau/MARKETING.md)** | `projekte/01_handel/ebay_ausbau/` | Geplant | Instagram und Facebook für rentable Angebote testen |
| **Verkaufskonzept Weiterverkaufspreis** | `projekte/01_handel/weiterverkaufspreis/` | Geplant (kurzfristig) | Geschäftslogik & flour-Feld `Individualfeld: Weiterverkaufspreis` |

## Ebene 2 – Eigene Plattform (mittelfristig, nutzt Ebene 1)
| Projekt | Ordner | Status | Nächster Meilenstein |
| :--- | :--- | :--- | :--- |
| **Eigener Online-Shop** | `projekte/02_plattform/eigener_shop/` | Aktiv | [Shop-Demo](projekte/02_plattform/eigener_shop/STATUS.md) und gemeinsame Warenkorbanbindung |
| **3D-Online-Shop (Shutterbrille)** | `projekte/02_plattform/3d_shop_shutter/` | Geplant | Eigene JavaScript-Bibliotheken, später Marktplatz |
| **Mitbestimmungsverfahren (Zufallsauswahl)** | `projekte/02_plattform/mitbestimmung/` | Geparkt | Konzept & Prototyp als eigenständiges Web-Modul |

## Ebene 3 – F&E-Labor (unabhängige Inkubator-Projekte)
| Projekt | Ordner | Status | Nächster Meilenstein |
| :--- | :--- | :--- | :--- |
| **Modulares Straßensystem (Blender)** | `projekte/03_labor/blender_strassensystem/` | Geparkt | Parametrisches Blender-Skript → 3D-Druck → Spritzguss |
| **RGB-Farbmischanlage (Handy-Steuerung)** | `projekte/03_labor/farbmischanlage_rgb/` | Geparkt | Architektur, Hardware-Konzept & Steuerungs-Mockup |
| **Schlüsselerkennung** | `projekte/03_labor/schluesselerkennung/` | Geparkt | Erkennungsverfahren & Testaufbau |

## Ebene 4 – Eigene Visionen & Unternehmungen (unabhängig vom Hub)
| Projekt | Ordner | Status | Nächster Meilenstein |
| :--- | :--- | :--- | :--- |
| **Motorsportinternat Ampfing** | `projekte/04_visionen/motorsportinternat_ampfing/` | Geparkt | 1-Seiten-Exposé für Unterstützer & Schulpartner |
