"""Price-only revisions, explicitly enabled per deployment."""
import json
import sqlite3
import time
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path
import ebay_carousel_sync as ebay

BASE = Path(__file__).resolve().parents[2]/'shared/config'
TEN = '880245005238'
CENT = D('.01')


def floor(rule):
    cost = (D(rule['ek'])*rule['qty'] + D(rule['postage']) + D('.85')
            + D('.40')*rule['minutes'])
    minimum = (cost / (1/D('1.19')-D('.12'))).quantize(CENT,rounding=ROUND_CEILING)
    return max(minimum,D(rule['minimum']))


def inspect(token, item, rule):
    body = ('<?xml version="1.0" encoding="utf-8"?><GetItemRequest xmlns="urn:ebay:apis:eBLBaseComponents">'
            f'<ItemID>{item}</ItemID><DetailLevel>ReturnAll</DetailLevel></GetItemRequest>')
    root,ack,_ = ebay._trading_call('GetItem',body,token)
    it = root.find('e:Item',ebay.NS)
    if ack!='Success' or it is None:
        raise ValueError('Abruf')
    expected = {'ItemID':item,'SKU':rule['sku'],'Title':rule['title'],'Seller/e:UserID':'merqonn',
                'Currency':'EUR','SellingStatus/e:ListingStatus':'Active','ListingType':'FixedPriceItem'}
    if any(it.findtext('e:'+k,'',ebay.NS)!=v for k,v in expected.items()):
        raise ValueError('Angebot geändert')
    opts = it.findall('e:ShippingDetails/e:ShippingServiceOptions',ebay.NS)
    if (len(opts)!=1 or opts[0].findtext('e:ShippingService','',ebay.NS)!=rule['service']
            or D(opts[0].findtext('e:ShippingServiceCost','',ebay.NS))!=0
            or it.find('e:Variations',ebay.NS) is not None
            or it.find('e:SellingStatus/e:PromotionalSaleDetails',ebay.NS) is not None):
        raise ValueError('Versand oder Variante')
    price=D(it.findtext('e:StartPrice','',ebay.NS))
    if price!=D(it.findtext('e:SellingStatus/e:CurrentPrice','',ebay.NS)):
        raise ValueError('Preis')
    return price


def reserve(db,item,old,goal,market,url,now):
    db.execute('BEGIN IMMEDIATE')
    last=db.execute('SELECT max(ts) FROM attempts WHERE item=?',(item,)).fetchone()[0]
    if last is not None and now-last<86400:
        db.rollback()
        return False
    db.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?)',
               (item,now,str(old),str(goal),str(market),url,'Versuch'))
    db.commit()
    return True


def revise(token,item,goal,rule):
    if not item.isdigit() or not floor(rule)<=goal<=D(rule['maximum']):
        raise ValueError('Preisgrenze')
    body=('<?xml version="1.0" encoding="utf-8"?><ReviseFixedPriceItemRequest xmlns="urn:ebay:apis:eBLBaseComponents">'
          f'<Item><ItemID>{item}</ItemID><StartPrice currencyID="EUR">{goal:.2f}</StartPrice></Item></ReviseFixedPriceItemRequest>')
    _,ack,_=ebay._trading_call('ReviseFixedPriceItem',body,token)
    if ack not in ('Success','Warning') or inspect(token,item,rule)!=goal:
        raise RuntimeError('Änderung nicht bestätigt')


def update(row,rule,db,token,apply):
    item=row['id']
    low=floor(rule)
    row['floor']=str(low)
    if 'market' not in row:
        return
    old=D(row['price'])
    market=D(str(row['market']))
    goal=(market*D('.975')).quantize(CENT,rounding='ROUND_DOWN')
    row.pop('goal',None)
    if goal<low:
        row['note']='Markt unter Kostengrenze · prüfen' if old<low else 'Untergrenze · Preis bleibt'
        return
    if goal>D(rule['maximum']) or not D('.97')*market<=goal<=D('.98')*market:
        row['note']='Außerhalb Preisband · prüfen'
        return
    row['goal']=str(goal)
    if inspect(token,item,rule)!=old:
        raise ValueError('Preis zwischenzeitlich geändert')
    if goal==old:
        row['note']='Unverändert'
        return
    if not apply:
        row['note']='Vorprüfung erfolgreich'
        return
    now=time.time()
    if now<rule.get('after',0) or not reserve(db,item,old,goal,market,row['url'],now):
        row['note']='24-Stunden-Sperre'
        return
    revise(token,item,goal,rule)
    db.execute("UPDATE attempts SET status='Bestätigt' WHERE item=? AND ts=?",(item,now))
    db.commit()
    row.update(price=str(goal),note=f'Geändert von {old:.2f} €')


def process(rows, cfg, apply):
    rules=json.loads((BASE/'price_rules.json').read_text())
    token=ebay._refresh_access_token(cfg)
    with sqlite3.connect(BASE/'price_log.sqlite') as db:
        db.execute('CREATE TABLE IF NOT EXISTS attempts(item TEXT,ts REAL,old TEXT,goal TEXT,market TEXT,url TEXT,status TEXT)')
        for row in rows:
            if row['id'] not in rules:
                continue
            try:
                update(row,rules[row['id']],db,token,apply and (BASE/'live.enabled').is_file())
            except Exception as exc:
                db.rollback()
                row['note']='Status prüfen · '+type(exc).__name__
            print(row['id'],row.get('floor'),row.get('goal'),row['note'],flush=True)
