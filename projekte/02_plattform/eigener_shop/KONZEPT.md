# MerQonn · Vom Einzelshop zum Marktplatz

Zuerst ein klassischer, per Suche erreichbarer Shop mit einzelnen Produktseiten. WooCommerce ist ein Kandidat für Warenkorb und Checkout. Die spätere Mehrhändlerfähigkeit und die Anbindung eigener JavaScript-Bibliotheken sind Auswahlkriterien. Kein festgelegtes 3D-Framework.

Auf der [Startseite](https://trelawney-group.com/) werden zsas.js und js001.js geladen. Die [Galerie](https://trelawney-group.com/002/index.html) nutzt ge1doot.js und imageTransform3D.js. Ihre Kamera fährt bei Auswahl zur Bildfläche. Die Demo enthält Autoren- und Lizenzhinweise. Keine fremden Grafiken oder Bibliotheken übernommen.

## Lokale Anbindung

Die eigene 3D-Bibliothek kann in derselben Seite über `MerQonn.list()` Angebote lesen, über `MerQonn.select('merqonn-15930')` die Produktkarte fokussieren und mit `MerQonn.add('merqonn-15930')` eine Einheit hinzufügen. Ein Regalplatz referenziert eine Angebots-ID. Die Kamerabewegung steuert der eigene Code. Produktansicht und Kaufen bleiben getrennte Aktionen.

## Späterer Betrieb

Produktidentität, Händler und Angebot getrennt halten. Die EAN ist in der Demo ein vorläufiger Produktschlüssel. Im Betrieb stabile interne IDs und eine separate EAN vorsehen. Der Server prüft Preis und Verfügbarkeit je Angebot bei jeder Warenkorbänderung. Beide Ansichten nutzen dieselbe Sitzung. Nur freigegebene Felder aus flour ausgeben. Keine Zugangsdaten im Browser.

Vor dem zweiten Händler Verkäuferrolle, Versandgruppen, Teilbestellungen, Retouren, Provisionen, Auszahlungen und Berechtigungen entwerfen. Ein Warenkorb kann mehrere Händler enthalten. Ein gemeinsames Paket darf dann nicht vorausgesetzt werden.
