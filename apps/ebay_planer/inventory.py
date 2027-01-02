"""Lesender Vergleich eigener eBay-Angebote mit flour und eBay Browse."""
from concurrent.futures import ThreadPoolExecutor
import base64
import json
import re
from collections import defaultdict, Counter
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import ebay_carousel_sync as ebay
from online_pricing import _calc_offer_margin


def tokens(title):
    return set(re.findall(r'[a-zäöüß]{3,}|\d+(?:/\d+)?', title.lower()))


def compare(active, articles, cfg, sets=None):
    vat = 1 + cfg["vat_pct"] / 100
    by_nr = {a['artikel_nr']: a for a in articles}
    index = defaultdict(list)
    for a in articles:
        if not a['is_bundle']:
            words = tokens(a['bezeichnung'])
            for word in words:
                index[word].append((a, words))
    bundles = {(a['bundle_ref'], a['bundle_menge']): a for a in articles if a['is_bundle']}
    result = []
    for row in active:
        title = row['title']
        if re.search('interbos?ch|benson', title, re.I):
            continue
        article = by_nr.get(row['sku'])
        exact = bool(article)
        match = re.match(r'^\s*(\d+)\s*(?:x|×|er\b|stück\b)', title.lower())
        count = int(match[1]) if match else None
        # Ein Titel wie „1x SET ... 990/40+52“ beschreibt mehrere Komponenten.
        # Ein einzelner Titel-Treffer liefert dafür keinen vollständigen EK.
        check_set = bool(re.search(r'\bset\b|\+|\bsortiment\b|\bmischpaket\b', title, re.I))
        if not check_set and not article and count:
            words = tokens(title[match.end():])
            scores = {}
            for word in words:
                for a, tags in index[word]:
                    common = tags & words
                    if len(common) >= 3 and any(t[0].isdigit() for t in common):
                        scores[a['artikel_nr']] = len(common) / len(tags | words)
            ranked = sorted(scores, key=scores.get, reverse=True)
            if ranked and scores[ranked[0]] >= .45 and (len(ranked)==1 or scores[ranked[0]] > scores[ranked[1]]):
                article = bundles.get((ranked[0], count), by_nr[ranked[0]])
        a = article or {}
        if a.get('lieferant_nr') == '70029':
            continue
        pack = a.get('bundle_menge') if a.get('is_bundle') else (1 if exact else count)
        conflict = exact and count and pack != count
        ek = a.get('ek_net') or 0
        if conflict or check_set:
            ek = 0
        nr = a.get('artikel_nr','')
        status = ('Set prüfen' if check_set else 'Menge prüfen' if conflict else
                  'SKU' if exact else 'Vorschlag' if nr else 'Offen')
        base = '' if check_set else (a.get('bundle_ref') or nr)
        name = a.get('bezeichnung','')
        suppliers = [a.get('lieferant_nr','')]
        parts = (sets or {}).get(row.get('item_id'), {})
        components = []
        if parts:
            suppliers = []
            for code, units in parts.items():
                product = by_nr.get(code, {})
                suppliers.append(product.get('lieferant_nr',''))
                cost = None if product.get('is_bundle') else product.get('ek_net')
                components.append(dict(nr=code, qty=units, ek=cost,
                                       name=product.get('bezeichnung','Artikel fehlt')))
            if '70029' in suppliers:
                continue
            valid = all((c['ek'] or 0) > 0 for c in components)
            status = 'Set' if valid else 'Set prüfen'
            nr, pack = '', 1
            base = 'set:' + json.dumps(parts,sort_keys=True)
            name = ' · '.join(f"{c['qty']} × {c['nr']} {c['name']}" for c in components)
            ek = round(sum(c['qty'] * c['ek'] for c in components), 6) if valid else 0
        margins = {}
        if ek > 0 and pack and row['price'] and row['shipping'] is not None and row['listing_type'] in ('FixedPriceItem','StoresFixedPrice'):
            total = float(row['price']) + float(row['shipping'])
            for key in ('ebay_ship_gross','warensendung','ware2kg','kleinpaket'):
                if cfg.get(key,0) > 0:
                    postage = cfg[key] / vat if key == "ebay_ship_gross" else cfg[key]
                    # Das bestehende Kalkulationsmodell erwartet Bruttoversand.
                    costs = dict(cfg, pack_minutes=row.get('pack_minutes', cfg.get('pack_minutes', 5)), ebay_ship_gross=(postage + row.get('material', 0)) * vat)
                    m = _calc_offer_margin(ek, pack, total, 0, costs)
                    margins[key] = {k:m[k] for k in ('floor_vk','db','db_pct','margin_state')}
        result.append(dict(row,nr=nr,base=base,pack=pack,ek=ek,components=components,
                           supplier=suppliers[0],suppliers=suppliers,name=name,
                           base_ean=by_nr.get(base,{}).get("ean",""),match=status,margins=margins))
    counts = Counter((r['base'],r['pack']) for r in result if r['base'])
    for row in result:
        row['duplicate'] = counts[row['base'],row['pack']] > 1
    return result


SERVICES = {
    'DE_DPBuecherWarensendung': ('warensendung', 'Post Warensendung'),
    'DE_DEPOST_BUECHER_WAREN_MAXI': ('warensendung', 'Post Warensendung 1 kg'),
    'DE_DEPOST_BUECHER_WAREN_MAXI2': ('ware2kg', 'Post Warensendung 2 kg'),
    'DE_HermesPackchen': ('ebay_ship_gross', 'Hermes Päckchen'),
    'DE_DHLKleinpaket': ('kleinpaket', 'DHL Kleinpaket'),
}


def service_details(token, item_id):
    if not re.fullmatch(r'[0-9]+', item_id):
        return {}
    xml = ('<?xml version="1.0" encoding="utf-8"?>'
           '<GetItemRequest xmlns="urn:ebay:apis:eBLBaseComponents">'
           f'<ItemID>{item_id}</ItemID><DetailLevel>ReturnAll</DetailLevel>'
           '<IncludeItemSpecifics>false</IncludeItemSpecifics></GetItemRequest>')
    root, ack, _ = ebay._trading_call('GetItem', xml, token)
    options = root.findall('e:Item/e:ShippingDetails/e:ShippingServiceOptions', ebay.NS)
    if ack not in ('Success', 'Warning') or len(options) != 1:
        return {}
    code = options[0].findtext('e:ShippingService', '', ebay.NS)
    cost = options[0].findtext('e:ShippingServiceCost', None, ebay.NS)
    method, label = SERVICES.get(code, (None, code))
    return dict(service=code, actual=method, service_label=label, shipping=cost)


def read_active(approved=None):
    cfg = ebay._load_json(ebay.API_CFG_PATH, {})
    token = ebay._refresh_access_token(cfg)
    rows = ebay.fetch_all_active_listings(token)
    def inspect(row):
        try:
            row.update(service_details(token, row['item_id']))
        except (OSError, RuntimeError, ebay.ET.ParseError):
            row['service_error'] = True

    # Profilnamen dienen nur zur Auswahl der zusätzlich zu prüfenden Angebote.
    targets = [r for r in rows if r['item_id'] in (approved or {})
               or 'warensendung' in (r.get('profile') or '').lower()]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(inspect, targets))
    return rows


def browse_headers(zip_code):
    cfg = ebay._load_json(ebay.API_CFG_PATH, {})
    credentials = base64.b64encode((cfg['client_id']+':'+cfg['client_secret']).encode()).decode()
    data = urlencode(dict(grant_type='client_credentials',scope='https://api.ebay.com/oauth/api_scope')).encode()
    with urlopen(Request(ebay.TOKEN_URL,data,{'Authorization':'Basic '+credentials}),timeout=15) as response:
        token = json.load(response)['access_token']
    return {'Authorization':'Bearer '+token,'X-EBAY-C-MARKETPLACE-ID':'EBAY_DE',
               'X-EBAY-C-ENDUSERCTX':'contextualLocation=country%3DDE%2Czip%3D'+zip_code}


def browse_rows(headers, **params):
    url = 'https://api.ebay.com/buy/browse/v1/item_summary/search?'+urlencode(dict(
        **params, limit=50, filter='buyingOptions:{FIXED_PRICE},deliveryCountry:DE'))
    with urlopen(Request(url,headers=headers),timeout=20) as response:
        hits = json.load(response).get('itemSummaries',[])
    rows = []
    for hit in hits:
        seller = hit.get('seller',{}).get('username','')
        price = hit.get('price',{})
        if not seller or seller.lower()=='merqonn' or price.get('currency')!='EUR':
            continue
        item = hit['itemId'].split('|')
        if len(item)!=3 or not item[1].isdigit():
            continue
        rows.append(dict(title=hit['title'],seller=seller,item_id=item[1],variant=item[2]!='0',
                         price=float(price['value'])))
    return rows


def detail_reader(headers):
    def fetch(item_id, units):
        detail_url = ('https://api.ebay.com/buy/browse/v1/item/v1%7C'+item_id+
                      '%7C0?quantity_for_shipping_estimate='+str(units))
        with urlopen(Request(detail_url,headers=headers),timeout=10) as response:
            return json.load(response)
    return fetch


def search(query, zip_code, target=1, ean=""):
    from ebay_compare import compare_hits
    headers = browse_headers(zip_code)
    return compare_hits(browse_rows(headers, q=query), target, ean, detail_reader(headers))

METHODS = ('warensendung', 'ware2kg', 'kleinpaket', 'ebay_ship_gross')


def assess(row, cfg, approved=None):
    """Prüfhinweise können sich überschneiden. Ohne Freigabe nur simulieren."""
    flags = []
    result = dict(flags=flags, approved=approved, best=None, larger=None)
    if approved and row.get('actual') not in approved:
        flags.append('mismatch' if row.get('service') else 'unchecked')
    elif 'warensendung' in (row.get('profile') or '').lower() and row.get('actual') not in ('warensendung','ware2kg'):
        flags.append('mismatch' if row.get('service') else 'unchecked')
    if row['match'] not in ('SKU','Set') or row['duplicate']:
        flags.append('mapping')
    options = [key for key in METHODS if key in row['margins']
               and (approved is None or key in approved)]
    if not options:
        flags.append('shipping' if row['margins'] else 'missing')
        return result
    vat = 1 + cfg['vat_pct']/100
    def cost(key):
        return cfg[key]/vat if key == 'ebay_ship_gross' else cfg[key]
    best = result['best'] = min(options, key=cost)
    margin = row['margins'][best]
    if approved is None or row.get('actual') != best:
        flags.append('shipping')
    if margin['margin_state'] == 'ok':
        if not flags:
            flags.append('ok')
        return result
    if margin['db'] < 0:
        flags.append('loss')
    if margin['floor_vk'] > 0:
        flags.append('raise')
    # Vergleich zum gleichen Gesamtpreis je Stück bei unverändertem Porto.
    unit = (float(row['price']) + float(row['shipping'])) / row['pack']
    target = row['pack'] * 2
    if target <= 9999 and margin['floor_vk'] > 0:
        alt = _calc_offer_margin(row['ek'], target, unit*target, 0,
                                  dict(cfg, pack_minutes=row.get('pack_minutes', cfg.get('pack_minutes', 5)), ebay_ship_gross=(cost(best) + row.get("material", 0))*vat))
        if alt['margin_ok']:
            flags.append('bundle')
            result['larger'] = target
    return result
