"""Market comparison with optional price-only revisions on IONOS."""
import base64
import csv
import fcntl
import json
import re
import sys
import time
from datetime import datetime
from decimal import Decimal as D, ROUND_DOWN
from html import escape
from pathlib import Path
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
SHARED = ROOT / 'shared'
sys.path.insert(0, str(SHARED))

from ebay_compare import calculate, pack_size

OUT = SHARED / 'catalogs' / 'Preiswatch'
BOOKS = dict(zip('880245932441 880245932496 880245932564 880245987198 880245987302 880245987411 880247789081 880247789109 880247789132 880247789141'.split(),
                 '10742 10745 10743 10749 10748 10746 10751 10759 10753 10757'.split(), strict=True))
BOOKS.update({
    "880250574204": "10754",
    "880250574293": "10756",
    "880250574341": "10758",
    "880250574479": "10750",
    "880250574631": "10752",
    "880250574686": "10760"
})
BLOCKS = {
    '880245005238': ('10167', 10), '880209034440': ('10167', 20),
    '880209034447': ('10167', 4), '880213980547': ('10167', 24),
    '880209034404': ('10168', 8), '880209034405': ('10168', 10)}
EXTRAS = {'880209034376': '4 Spielblock 6 Würfel',
          '880209035616': 'Spielblock Würfel Rommé', '880209035666': 'Spielblock Würfel Skat'}
RULES = {**{k:(v,20) for k,v in BOOKS.items()}, **BLOCKS,
         **{k:('',1) for k in EXTRAS}}
CENT = D('.01')


def target(total, low, high=None):
    raw = (D(str(total))*D('.975')).quantize(CENT, rounding=ROUND_DOWN)
    if not raw.is_finite() or raw <= 0:
        raise ValueError('Preis')
    return max(low, min(raw, high)) if high else max(low, raw)


class Browse:
    def __init__(self, cfg):
        auth = base64.b64encode((cfg['client_id']+':'+cfg['client_secret']).encode()).decode()
        req = Request("https://api.ebay.com/identity/v1/oauth2/token", urlencode(dict(grant_type='client_credentials',
            scope='https://api.ebay.com/oauth/api_scope')).encode(), {'Authorization':'Basic '+auth})
        with urlopen(req, timeout=20) as res:
            token = json.load(res)['access_token']
        self.headers = {'Authorization':'Bearer '+token,'X-EBAY-C-MARKETPLACE-ID':'EBAY_DE',
                        'X-EBAY-C-ENDUSERCTX':'contextualLocation=country%3DDE%2Czip%3D83512'}
        self.cache = {}

    def get(self, route, **params):
        url = 'https://api.ebay.com/buy/browse/v1/'+route+'?'+urlencode(params)
        if url not in self.cache:
            with urlopen(Request(url,headers=self.headers), timeout=15) as res:
                self.cache[url] = json.load(res)
        return self.cache[url]


def best(api, own, query, qty, extra=False):
    data = api.get('item_summary/search', q=query, limit=50,
                   filter='buyingOptions:{FIXED_PRICE},deliveryCountry:DE')
    valid, reasons = [], set()
    for hit in data.get('itemSummaries', []):
        key = hit['itemId']
        _, item, variant = key.split('|')
        seller = hit['seller']['username']
        if item in own or seller.lower()=='merqonn' or not item.isdigit():
            continue
        if extra:
            reasons.add('Zubehör manuell abgleichen')
            continue
        title = hit['title'].lower()
        if re.search(r'würfel\b|spielkarten|sortiment|\bmix\b',title):
            continue
        pack = pack_size(title)
        if not pack or qty % pack:
            reasons.add('Packungsgröße prüfen')
            continue
        if pack == 1 and (re.search(r'\b\d+\s*(hefte|schulhefte|blöcke|spielblöcke)\b',title)
                          or query.startswith('403')):
            reasons.add('Stückzahl offen')
            continue
        try:
            d = api.get('item/'+quote(key,safe=''), quantity_for_shipping_estimate=qty//pack)
            if d.get('title',hit['title'])!=hit['title'] or d.get('itemId')!=key or d.get('gtin')!=query:
                reasons.add('EAN oder Variante offen')
                continue
            row = calculate(dict(pack=pack, variant=False, item_id=item, seller=seller),
                            qty, query, lambda *_:d)
            if 'total' in row:
                valid.append((row['total'], item, variant, row['units'], pack, row['coupon']))
            else:
                reasons.add(row['reason'])
        except Exception as exc:
            reasons.add('Abruf prüfen '+type(exc).__name__)
    if any(reason.startswith('Abruf prüfen') for reason in reasons):
        return {}, 'Vergleich unvollständig · keine Änderung'
    if not valid:
        return {}, ', '.join(sorted(reasons)) or 'Kein passender Treffer'
    price, item, variant, units, pack, coupon = min(valid)
    url = 'https://www.ebay.de/itm/'+item+('?var='+variant if variant!='0' else '')
    return dict(market=price, url=url, order=f'{units} × {pack}', coupon=coupon), ''


def check(api, own, articles, item):
    nr, qty = RULES[item]
    live = own.get(item)
    row = dict(id=item, title=live['title'] if live else item)
    if not live or live['shipping'] is None or D(live['shipping'])!=0 or not live['price']:
        return dict(row, note='Angebot oder Versand prüfen')
    price = D(live['price'])
    row['price'] = str(price)
    if item in BOOKS and live.get('sku') is not None and live['sku']!=f'MQ-{nr}-20':
        return dict(row,note='SKU prüfen')
    query = EXTRAS[item] if item in EXTRAS else articles[nr]['EAN']
    if not query:
        return dict(row,note='EAN fehlt')
    hit, note = best(api, own, query, qty, item in EXTRAS)
    row.update(hit)
    if not hit:
        return dict(row,note=note)
    legacy = item=='880245005238'
    low = D('14.10') if legacy else price
    high = D('16.49') if legacy else None
    goal = target(hit['market'],low,high)
    notes = []
    if legacy:
        notes.append('Live-Regel separat · 14,10–16,49 €')
    if goal==low:
        notes.append('Untergrenze')
    if hit['coupon']:
        notes.append('ohne Gutschein')
    return dict(row, goal=str(goal), note=' · '.join(notes) or 'Vorschau')


def report(rows, stamp, mode="Beobachten"):
    def eur(value):
        return '—' if value is None else f'{D(str(value)):.2f} €'.replace('.',',')
    html = """<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Preiswächter · MerQonn</title><style>body{font:16px system-ui;color:#183735;background:#f4f8f6;margin:4%}
table{width:100%;background:white;border-collapse:collapse}th,td{text-align:left;padding:12px;border-bottom:1px solid #ddd}
a{color:#006858}td:nth-child(2),td:nth-child(3),td:nth-child(4){white-space:nowrap}th{background:#154944;color:white}</style>
<h1>Preiswächter · Beobachten</h1>"""
    html = html.replace('Beobachten',mode)
    html += f'<p>{stamp} · Gesamtpreise nach 83512 · Ziel 2,5 % unter dem günstigsten bestätigten Treffer.</p>'
    html += """<p>Versand inklusive, ohne optionale Gutscheine. Höchstens eine automatische Änderung je Angebot in 24 Stunden. Ohne sicheren Vergleich oder außerhalb des Preisbands bleibt der Preis unverändert. Mindestpreise beruhen auf Plankosten.</p>
<table><tr><th>Angebot</th><th>Aktuell</th><th>Konkurrenz</th><th>Minimum</th><th>Ziel</th><th>Bestellung</th><th>Hinweis</th></tr>"""
    for r in rows:
        market = f'<a href="{escape(r["url"])}">{eur(r["market"])}</a>' if 'url' in r else '—'
        html += (f'<tr><td><a href="https://www.ebay.de/itm/{r["id"]}">{escape(r["title"])}</a></td>'
                 f'<td>{eur(r.get("price"))}</td><td>{market}</td><td>{eur(r.get("floor"))}</td><td>{eur(r.get("goal"))}</td>'
                 f'<td>{r.get("order","")}</td><td>{escape(r["note"])}</td></tr>')
    tmp = OUT/'index.tmp'
    tmp.write_text(html+'</table></html>',encoding='utf8')
    tmp.replace(OUT/'index.html')


def public_listing(api, item, seller):
    data = api.get('item/get_item_by_legacy_id', legacy_item_id=item,
                   quantity_for_shipping_estimate=1)
    if (data.get('itemId') != f'v1|{item}|0' or
            data['seller']['username'].casefold() != seller.casefold() or
            data['price']['currency'] != 'EUR' or
            'FIXED_PRICE' not in data.get('buyingOptions', []) or
            not any(x.get('estimatedAvailabilityStatus') == 'IN_STOCK'
                    for x in data.get('estimatedAvailabilities', []))):
        raise ValueError('Eigenes Angebot nicht bestätigt')
    costs = [D(o['shippingCost']['value']) for o in data.get('shippingOptions', [])
             if o.get('shippingCost', {}).get('currency') == 'EUR']
    return dict(title=data['title'],price=data['price']['value'],
                shipping=min(costs) if costs else None)


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    with (OUT/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        cfg = json.loads((SHARED/'config'/'ebay_api.json').read_text())
        api = Browse(cfg)
        if 'refresh_token' in cfg and not (SHARED/'config/price_rules.json').is_file():
            import ebay_carousel_sync as ebay
            own = {r['item_id']:r for r in ebay.fetch_all_active_listings(ebay._refresh_access_token(cfg))}
        else:
            own = {}
            for item in RULES:
                try:
                    own[item] = public_listing(api, item, cfg.get('seller','merqonn'))
                except Exception as exc:
                    print(item, type(exc).__name__, flush=True)
            if not own:
                raise RuntimeError('Kein eigenes Angebot bestätigt')
        with (SHARED/'latest_flour.csv').open(encoding='utf-8-sig') as file:
            articles = {r['Artikel-Nr']:r for r in csv.DictReader(file,delimiter=';')}
        rows = []
        for item in RULES:
            try:
                row = check(api,own,articles,item)
            except Exception as exc:
                row = dict(id=item,title=own.get(item,{}).get('title',item),note='Prüffehler '+type(exc).__name__)
            rows.append(row)
            print(item,row.get('market'),row.get('goal'),row['note'],flush=True)
        mode = 'Beobachten'
        if (SHARED/'config/price_rules.json').is_file():
            from price_live import process
            enabled = (SHARED/'config/live.enabled').is_file()
            process(rows,cfg,enabled)
            mode = 'Automatik' if enabled else 'Vorprüfung'
        stamp = datetime.now(ZoneInfo('Europe/Berlin')).strftime('%d.%m.%Y %H:%M %Z')
        with (OUT/'history.jsonl').open('a') as log:
            print(json.dumps(dict(stamp=stamp,rows=rows)),file=log)
        report(rows,stamp,mode)


if __name__=='__main__':
    run()
