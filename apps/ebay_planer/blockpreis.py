"""Preissteuerung ausschließlich für das A5-Zehnerpack. Ohne --apply nur lesen."""
import argparse
import base64
import csv
import json
import sqlite3
import sys
import time
from decimal import Decimal as D
from pathlib import Path
from urllib.request import Request, urlopen

SHARED = Path(__file__).resolve().parents[2] / 'shared'
sys.path.insert(0, str(SHARED))
import ebay_carousel_sync as ebay
from ebay_compare import calculate

OWN = '880245005238'
OTHER = '358584903793'
EAN = '4030681015464'
LOW, HIGH = D('14.10'), D('16.49')
STATE = SHARED / 'knobelpreis.sqlite'
TITLE = '10x Spielblock Würfelspiel Knobel Block große Schrift 10 Blöcke = 400 Seiten'


def competitor(cfg):
    basic = base64.b64encode((cfg['client_id']+':'+cfg['client_secret']).encode()).decode()
    req = Request(ebay.TOKEN_URL, b'grant_type=client_credentials&scope=https%3A%2F%2Fapi.ebay.com%2Foauth%2Fapi_scope',
                  {'Authorization':'Basic '+basic})
    with urlopen(req, timeout=20) as res:
        token = json.load(res)['access_token']
    url = f'https://api.ebay.com/buy/browse/v1/item/v1%7C{OTHER}%7C0?quantity_for_shipping_estimate=1'
    headers = {'Authorization':'Bearer '+token, 'X-EBAY-C-MARKETPLACE-ID':'EBAY_DE',
               'X-EBAY-C-ENDUSERCTX':'contextualLocation=country%3DDE%2Czip%3D83512'}
    with urlopen(Request(url,headers=headers),timeout=20) as res:
        return json.load(res)


def target(data):
    if data.get('title') != TITLE or data.get('gtin') != EAN or data.get('itemId') != f'v1|{OTHER}|0':
        raise ValueError('Vergleichsartikel geändert')
    row = calculate(dict(pack=1,variant=False,item_id=OTHER,seller='cynotilapia'),1,EAN,lambda *_:data)
    if 'total' not in row:
        raise ValueError(row['reason'])
    total = D(str(row['total']))
    if total <= 0 or not total.is_finite():
        raise ValueError('Vergleichspreis ungültig')
    return total, min(HIGH,max(LOW,total - D('0.10'))).quantize(D('.01'))


def current(token):
    body = (f'<?xml version="1.0" encoding="utf-8"?><GetItemRequest xmlns="urn:ebay:apis:eBLBaseComponents"><ItemID>{OWN}</ItemID>'
            '<DetailLevel>ReturnAll</DetailLevel><IncludeItemSpecifics>false</IncludeItemSpecifics></GetItemRequest>')
    root,ack,_ = ebay._trading_call('GetItem',body,token)
    it = root.find('e:Item',ebay.NS)
    if ack != 'Success' or it is None:
        raise RuntimeError('Kein eindeutiger Artikelstatus')
    fields = {'ItemID':OWN,'SKU':'MQ-A5-10','Currency':'EUR','SellingStatus/e:ListingStatus':'Active',
              'Title':'10 x A5 Spielblock Würfelspiel Knobelblock große Schrift 400 Blatt'}
    if any(it.findtext('e:'+key,'',ebay.NS)!=val for key,val in fields.items()):
        raise ValueError('Eigenes Angebot geändert oder beendet')
    opts=it.findall('e:ShippingDetails/e:ShippingServiceOptions',ebay.NS)
    if len(opts)!=1 or opts[0].findtext('e:ShippingService','',ebay.NS)!='DE_DPBuecherWarensendung' or D(opts[0].findtext('e:ShippingServiceCost','',ebay.NS))!=0:
        raise ValueError('Versand prüfen')
    return D(it.findtext('e:StartPrice','',ebay.NS))


def change(token,price):
    if not LOW <= price <= HIGH:
        raise ValueError('Preis außerhalb der Freigabe')
    xml=(f'<?xml version="1.0" encoding="utf-8"?><ReviseFixedPriceItemRequest xmlns="urn:ebay:apis:eBLBaseComponents"><Item>'
         f'<ItemID>{OWN}</ItemID><StartPrice currencyID="EUR">{price:.2f}</StartPrice>'
         '</Item></ReviseFixedPriceItemRequest>')
    _,ack,_ = ebay._trading_call('ReviseFixedPriceItem',xml,token)
    if ack not in ('Success','Warning') or current(token)!=price:
        raise RuntimeError('Preisänderung nicht bestätigt')


def run(apply=False,path=STATE):
    cfg=ebay._load_json(ebay.API_CFG_PATH,{})
    token=ebay._refresh_access_token(cfg)
    total,price=target(competitor(cfg))
    with open(SHARED/'latest_flour.csv',encoding='utf-8-sig') as f:
        costs=[r['Einkauf Preis 0'].replace(',','.') for r in csv.DictReader(f,delimiter=';')
               if r['Artikel-Nr']=='10167' and r['EAN']==EAN]
    if len(costs)!=1 or not 0 < D(costs[0]) <= D('0.50'):
        raise ValueError('Einkaufspreis prüfen')
    with sqlite3.connect(path,timeout=60) as db:
        db.execute('CREATE TABLE IF NOT EXISTS checks(ts REAL,market TEXT,old TEXT,target TEXT,status TEXT)')
        db.execute('BEGIN IMMEDIATE')
        old=current(token)
        if not LOW<=old<=HIGH:
            raise ValueError('Manueller Preis außerhalb der Automatik')
        last=db.execute("SELECT max(ts) FROM checks WHERE status IN ('Versuch','Geändert')").fetchone()[0]
        now=time.time()
        status=('Unverändert' if old==price else 'Vorschau' if not apply else
                '24h-Sperre' if last and now-last<86400 else 'Versuch')
        db.execute('INSERT INTO checks VALUES(?,?,?,?,?)',(now,str(total),str(old),str(price),status))
        if status=='Versuch':
            db.commit()  # Auch bei Netzabbruch keine zweite Änderung binnen 24 Stunden.
            change(token,price)
            status='Geändert'
            db.execute('UPDATE checks SET status=? WHERE ts=?',(status,now))
    print(OWN,total,old,price,status)
    return status


def monitor():
    """Lokaler Zeitgeber für den laufenden Planer."""
    import logging
    while True:
        try:
            if not (SHARED / 'knobelpreis.pause').exists():
                run(apply=True)
        except Exception as exc:
            logging.warning('Knobelpreis prüfen (%s)', type(exc).__name__)
        time.sleep(3600)


def status():
    paused = (SHARED / 'knobelpreis.pause').exists()
    if not STATE.exists():
        return dict(paused=paused)
    try:
        with sqlite3.connect(f'file:{STATE}?mode=ro', uri=True) as db:
            row=db.execute('SELECT ts,market,target,status FROM checks ORDER BY ts DESC LIMIT 1').fetchone()
    except sqlite3.Error:
        return dict(paused=paused)
    if not row:
        return dict(paused=paused)
    return dict(paused=paused, ts=row[0], market=row[1], target=row[2], result=row[3])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    run(parser.parse_args().apply)
