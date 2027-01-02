"""eBay Browse: eine Bestellung beim selben Verkäufer für die Zielmenge."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import re

PACK = re.compile(r'(?<![\w.,/])(\d{1,4})\s*(?:[x×](?!\d)|er\b|stück\b|stk\b|pcs\b|pack\b)', re.I)


def pack_size(title):
    if re.search(r'\bset\b|\+|ersatzminen|refills|\bminen\b|\bwahl\b|\bvarianten?\b', title, re.I):
        return None
    # Dimensions such as "4 x 5 m" describe one sheet, not four packs.
    title = re.sub(r'\b\d+(?:[.,]\d+)?\s*[x×]\s*\d+(?:[.,]\d+)?\s*(?:mm|cm|m)\b', '', title, flags=re.I)
    sizes = {int(n) for n in PACK.findall(title)}
    if len(sizes) > 1 or 0 in sizes:
        return None
    return next(iter(sizes), 1)


def calculate(row, target, ean, fetch):
    pack = row['pack']
    if not pack or row['variant']:
        return dict(row, reason='Variante oder Inhalt prüfen')
    if target % pack:
        return dict(row, reason='Keine exakte Zielmenge')
    units = target // pack
    row = dict(row, units=units)
    d = fetch(row['item_id'], units)
    if d.get('conditionId') != '1000' or d.get('seller',{}).get('username','').lower() != row['seller'].lower():
        return dict(row, reason='Anbieter oder Zustand prüfen')
    if d.get('price',{}).get('currency') != 'EUR':
        return dict(row, reason='Preis offen')
    price = Decimal(d['price']['value'])
    row.update(price=float(price), gtin=d.get('gtin',''), goods=float(price*units))
    if int(d.get('lotSize',1)) not in (0,1,pack):
        return dict(row, reason='Abweichende Packungsgröße')
    if ean and d.get('gtin') and pack == 1 and d['gtin'] != ean:
        return dict(row, reason='Einzel-EAN abweichend')
    if d.get('quantityLimitPerBuyer') is not None and int(d['quantityLimitPerBuyer']) < units:
        return dict(row, reason='Kauflimit zu niedrig')
    enough = False
    for a in d.get('estimatedAvailabilities',[]):
        if 'SHIP_TO_HOME' not in a.get('deliveryOptions',[]) or a.get('estimatedAvailabilityStatus') != 'IN_STOCK':
            continue
        limits = [int(a[k]) for k in ('estimatedAvailableQuantity','estimatedRemainingQuantity') if k in a]
        if limits:
            row['stock'] = min(limits)
            enough = row['stock'] >= units
        elif a.get('availabilityThresholdType') == 'MORE_THAN':
            enough = units <= int(a['availabilityThreshold'])+1
        else:
            enough = units == 1
        if enough:
            break
    if not enough:
        return dict(row, reason='Bestand reicht nicht' if 'stock' in row else 'Bestand offen')
    costs = [Decimal(o['shippingCost']['value']) for o in d.get('shippingOptions',[])
             if str(o.get('quantityUsedForEstimate')) == str(units)
             and o.get('shippingCost',{}).get('currency') == 'EUR']
    if not costs:
        return dict(row, reason='Versand für Zielmenge offen')
    total = price*units + min(costs)
    return dict(row, shipping=float(min(costs)), total=float(total),
                reason='Einzel-EAN passt' if pack==1 and ean and d.get('gtin')==ean else 'Modell und Packung prüfen',
                coupon=bool(d.get('availableCoupons')))


def compare_hits(rows, target, ean, fetch):
    for row in rows:
        row['pack'] = pack_size(row['title'])
    def priority(r):
        p = r['pack']
        if not p or target % p or r['variant']:
            return 2, 0
        return (0 if p>1 else 1), r['price']*target/p
    ordered = sorted(rows,key=priority)
    def check(pair):
        i,row = pair
        if i >= 16 and priority(row)[0] < 2:
            return dict(row,reason='Prüflimit · Suche eingrenzen')
        try:
            return calculate(row,target,ean,fetch)
        except Exception:
            return dict(row,reason='Detailabruf fehlgeschlagen')
    with ThreadPoolExecutor(max_workers=4) as pool:
        return sorted(pool.map(check,enumerate(ordered)),key=lambda r:r.get('total',float('inf')))
