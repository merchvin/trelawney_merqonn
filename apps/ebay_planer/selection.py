"""Read-only comparison of candidate quantities. Monetary inputs in cents."""
import re
from decimal import Decimal as D, ROUND_FLOOR, ROUND_HALF_UP

# Charge-15/Vorauswahl.md, 01.01.2027. Total delivered prices before 5 ct gap.
CHARGE15 = {
    "15930": ("4013307743286", [(1, 1837), (2, 3177)]),
    "15800": ("4013307819943", [(2, 2697)]),
    "15985": ("4013307742968", [(3, 1816), (4, 2255)]),
    "15984": ("4013307719410", [(2, 1797), (10, 1688)]),
}


def amount(fields, key, default=None, stock=False):
    raw = fields.get(key, "").strip().replace(",", ".")
    if not raw:
        return default
    if not re.fullmatch(r"[0-9]{1,7}" + ("" if stock else r"(?:[.][0-9]{1,2})?"), raw):
        raise ValueError("Bitte Bestand ganzzahlig und Eurobeträge mit maximal zwei Nachkommastellen eingeben.")
    return int(raw) if stock else int(D(raw) * 100)


def price_check(unit_eur, qty, target, postage):
    """Gross retail reference and shipping in cents. A flag requires review."""
    unit = D(str(unit_eur or 0))
    if not unit.is_finite() or unit <= 0:
        return None, None, "flour-Endkundenpreis fehlt"
    store = int((unit * qty * 100).quantize(D("1"), rounding=ROUND_HALF_UP))
    if store <= 0:
        return None, None, "flour-Endkundenpreis fehlt"
    premium = round((target - store) * 100 / store, 1)
    issue = "Über flour plus Porto · Preis prüfen" if target > store + postage else None
    return store, premium, issue


def evaluate(articles, fields, batch=CHARGE15, market=None):
    groups = []
    for sku, (ean, offers) in batch.items():
        article = articles.get(sku)
        stock = amount(fields, sku, stock=True)
        prices = {}
        coupons = {}
        for qty, baseline in offers:
            key = f"{sku}-{qty}"
            reference = (market or {}).get(key)
            if reference:
                baseline = int(D(str(reference["total"])) * 100)
            price = amount(fields, "market"+key, baseline) - amount(fields, "discount"+key, 0)
            if price <= 5:
                raise ValueError("Der Gesamtpreis nach Sofortrabatt muss über 0,05 € liegen.")
            prices[qty] = price
            coupon = amount(fields, "coupon"+key, 0)
            if coupon >= price:
                raise ValueError("Gutschein muss kleiner als der Gesamtpreis sein.")
            if coupon:
                coupons[qty] = price - coupon
        rows = []
        for qty, total in prices.items():
            # The ten-pack is a competitor reference only.
            if sku == "15984" and qty == 10:
                continue
            key = f"{sku}-{qty}"
            postage = amount(fields, "ship"+key, 505)
            target = total - 5
            net = D(target) / D("1.19")
            store, premium, issue = price_check(
                dict(article or {}).get("flour_vk"), qty, target, postage)
            problems = [issue] if issue else []
            reference = (market or {}).get(key)
            if market is not None and not reference:
                problems.append("Kein bestätigter EAN-Preis")
            if reference and reference.get("coupon"):
                problems.append("Gutscheinbedingungen prüfen")
            if stock is not None and stock < qty:
                problems.append("Bestand zu klein")
            if not article or article["ean"] != ean:
                problems.append("EAN fehlt oder weicht ab")
            larger = [(n, p) for n, p in prices.items() if n > qty]
            if any(p <= target for n, p in larger):
                problems.append("Mehr Ware zum gleichen oder niedrigeren Preis")
            if any(n >= qty and p <= target for n, p in coupons.items()):
                problems.append("Gutschein im Warenkorb prüfen")
            margin = limit = None
            if not article or not article["ek_net"] or article["ek_net"] <= 0:
                problems.append("EK fehlt")
            else:
                # Fee, packaging, five minutes at 24 €/h, listing fee.
                available = net - D(".12") * target - 35 - 50 - 200 - 12
                available -= D(str(article["ek_net"])) * 100 * qty
                margin = available - postage
                limit = (available - max(200, net / 10)).to_integral_value(rounding=ROUND_FLOOR)
                if postage > limit:
                    problems.append("DB-Ziel verfehlt")
            rows.append(dict(key=key, qty=qty, reference=reference, baseline=int(D(str(reference["total"])) * 100) if reference else dict(offers)[qty], target=target,
                             store=store, premium=premium, postage=postage, margin=margin, limit=limit, problems=problems, larger=larger,
                             cheaper_unit=any(p * qty < target * n for n, p in larger)))
        best = max((r for r in rows if not r["problems"]),
                   key=lambda r: (r["margin"], -r["qty"]), default=None)
        groups.append(dict(sku=sku, ean=ean, article=article, rows=rows, best=best, stock=stock))
    return groups


def euro(cents):
    if cents is None:
        return "–"
    return str((D(cents) / 100).quantize(D(".01"), rounding=ROUND_HALF_UP)).replace(".", ",")
