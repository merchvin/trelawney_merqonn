"""Vergleich von Shopping-Treffern anhand expliziter Packungsangaben."""
import re
from decimal import Decimal, ROUND_HALF_UP

_COUNT = re.compile(
    r"(?<![\w.,/\-])([1-9]\d{0,4})\s*(?:"
    r"er\b|[- ]?(?:stück|stueck|stk|pcs|pieces|pack|packs|stifte|schachtel)\b"
    r"|[x×](?!\s*\d))"
    r"|\b(?:lot de|pack of|set of|box of|vpe|packung à|set à)\s*:?\s*([1-9]\d{0,4})\b",
    re.I,
)


def pack_size(title):
    # Maße, Modellnummern und Mehrfachpacks nicht als Stückzahl raten.
    if re.search(r"\d\s*[x×]\s*\d|\d\s*[-–/]\s*\d+\s*(?:er|stk|stück|pack)\b", title, re.I):
        return None
    counts = {int(a or b) for a, b in _COUNT.findall(title)}
    if re.search(r"\b(?:einzelstück|einzelstift|einzeln)\b", title, re.I):
        counts.add(1)
    return counts.pop() if len(counts) == 1 else None


def euro_cents(value):
    match = re.fullmatch(r"(\d{1,3}(?:\.\d{3})+|\d+)(?:[,.](\d{2}))?\s*(?:€|EUR)",
                         str(value).strip(), re.I)
    if match:
        return int(match[1].replace(".", "")) * 100 + int(match[2] or 0)
    return None


def compare_hit(hit, target):
    size = pack_size(hit.get("title") or "")
    price = euro_cents(hit.get("price"))
    result = dict(size=size)
    if not size or not price:
        return result
    packs = (target + size - 1) // size
    goods = packs * price
    unit = (Decimal(price) / (100 * size)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    result.update(unit=float(unit), packs=packs, pieces=packs * size, goods=goods / 100)
    delivery = str(hit.get("delivery") or "").strip().lower()
    if re.fullmatch(r"versandkostenfrei|gratisversand|kostenloser versand|free shipping|gratis versand", delivery):
        result["total"] = goods / 100
    elif packs == 1:
        fee = euro_cents(re.sub(r"^(?:versand|lieferung)\s*:?\s*|\s+(?:versand|lieferung)$", "", delivery))
        if fee is not None:
            result["total"] = (goods + fee) / 100
    return result
