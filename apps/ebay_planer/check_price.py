"""Read-only preflight for direct eBay listings, including mixed sets."""
import argparse
import csv
from decimal import Decimal
from pathlib import Path

from selection import price_check, euro


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("total", help="Gesamtpreis inkl. Käuferporto in Euro")
    parser.add_argument("shipping", help="Tatsächliches Porto je Sendung in Euro")
    parser.add_argument("parts", nargs="+", help="flour-Nr=Menge je Set")
    args = parser.parse_args()
    path = Path(__file__).resolve().parents[2] / "shared/latest_flour.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = {r["Artikel-Nr"]: r for r in csv.DictReader(stream, delimiter=";")}

    def cents(value):
        try:
            n = Decimal(value.replace(",", ".")) * 100
            if n.is_finite() and n >= 0 and n == int(n):
                return int(n)
        except ArithmeticError:
            pass
        parser.error("Ungültiger oder fehlender Eurobetrag")

    total, shipping = cents(args.total), cents(args.shipping)
    if not total:
        parser.error("Gesamtpreis fehlt")
    store = 0
    seen = set()
    for part in args.parts:
        sku, _, qty = part.partition("=")
        if sku not in rows or sku in seen or not qty.isdecimal() or int(qty) < 1:
            parser.error("Stückliste prüfen · " + part)
        seen.add(sku)
        unit = cents(rows[sku].get("Preis: Endkundenpreis", ""))
        if not unit:
            parser.error("flour-Preis fehlt · " + sku)
        store += unit * int(qty)
        print(sku, qty, "×", euro(unit), "€")
    _, premium, issue = price_check(Decimal(store)/100, 1, total, shipping)
    print("flour", euro(store), "€ · Porto", euro(shipping), "€ · eBay", euro(total),
          "€ · Aufschlag", premium, "%")
    if issue:
        raise SystemExit(issue + " · keine automatische Freigabe")
    print("Ladenpreisvergleich bestanden. Markt, Nachfrage und DB separat prüfen.")


if __name__ == "__main__":
    main()
