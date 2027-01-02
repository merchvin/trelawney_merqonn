import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class PriceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cfg = patch.multiple(app, DB_PATH=root/'prices.db', FLOUR_CSV=root/'test.csv',
                             ARTICLES_DIR=root, SHARED_DIR=root)
        cfg.start()
        self.addCleanup(cfg.stop)
        app.FLOUR_CSV.write_text("Artikel-Nr;Bezeichnung;Einkauf Preis 0;Preis: Endkundenpreis;Bundle Artikelnummer: 0;Bundle Menge: 0\n"
                                 "10654;Pica;0,77;1,42;;\n10724;50x Pica;38,50;71;10654;50\n")
        app.sync_flour_csv()
        with app._db() as db:
            db.execute("UPDATE online_offers SET selected=1")
            self.item = dict(id=db.execute("SELECT id FROM online_offers").fetchone()[0], qty=50)
        self.client = app.app.test_client()

    def preview(self, market):
        r = self.client.post('/api/pricing/preview', json=dict(items=[dict(self.item, market=market)]))
        return r.json['plans'][0]

    def apply(self, plan):
        return self.client.post('/api/pricing/apply', json=dict(items=[plan])).status_code

    def test_reference(self):
        self.assertIsNone(self.preview(0)['price'])
        low = self.preview(59.90)
        self.assertEqual(low['price'], 73.86)
        self.assertEqual(self.apply(low), 409)
        flagged = self.preview(89.90)
        self.assertIn('flour', flagged['retail_issue'])
        self.assertEqual(self.apply(flagged), 409)
        with app._db() as db:
            db.execute("UPDATE articles SET flour_vk=1.80 WHERE artikel_nr='10654'")
        high = self.preview(89.90)
        self.assertEqual(high['old'], 0)
        self.assertEqual(high['price'], 88.10)
        self.assertEqual(self.apply(dict(high, price=1)), 409)
        self.assertEqual(self.apply(high), 200)
        self.assertEqual(self.apply(high), 409)
        app.sync_flour_csv(force=True)
        self.assertEqual(self.preview(89.90)['old'], 88.10)
        with app._db() as db:
            self.assertEqual(db.execute("SELECT flour_vk FROM articles WHERE artikel_nr='10724'").fetchone()[0], 71)

    def test_legacy(self):
        with app._db() as db:
            db.execute("UPDATE online_offers SET offer_vk=71")
            with patch.object(app, '_get_live_ebay_sku_map', return_value=({}, '')):
                rows, _ = app._load_evaluated_offers(db)
            self.assertEqual([rows[0][k] for k in ('offer_vk','store_vk','cost_total','floor_vk')], [0,71,38.50,73.86])

    def test_export_bundle_ean(self):
        import csv
        import io
        import json
        app.FLOUR_CSV.write_text("Artikel-Nr;Bezeichnung;Einkauf Preis 0;EAN;Bundle Artikelnummer: 0;Bundle Menge: 0\n"
                                 "10654;Pica;0,77;4260056153013;;\n10724;50x Pica;38,50;4260056153020;10654;50\n")
        app.sync_flour_csv(force=True)
        art = app.ARTICLES_DIR/'10724'
        art.mkdir()
        (art/'01.webp').touch()
        (art/'meta.json').write_text(json.dumps(dict(titel='Pica',html='<p>Test</p>',gpsr_key='pica',
            ebay_quantity=2,uploaded_1und1_at='test',ebay_kategorie='178968',ebay_merkmale='EAN=4260056153013')))
        with app._db() as db:
            db.execute("UPDATE online_offers SET offer_vk=80.79,konk_unit=1.4")
        with patch.object(app,'_get_live_ebay_sku_map',return_value=({},'')), \
                patch.object(app,'_load_gpsr_profiles',return_value={'pica':{'name':'Pica'}}):
            self.assertEqual(self.client.post('/api/offers/export_ebay_csv',json={}).status_code,400)
            with app._db() as db:
                row=app._load_evaluated_offers(db)[0][0]
            self.assertEqual(self.client.post('/api/offers/'+str(row['id'])+'/release',
                json=dict(confirm=True,key=row['pending_key'])).status_code,200)
            result = self.client.post('/api/offers/export_ebay_csv',json={})
        self.assertEqual(result.status_code,200)
        export=next(csv.DictReader(io.StringIO(result.data.decode('utf-8-sig')),delimiter=';'))
        self.assertEqual(export['*Quantity'],'2')
        self.assertEqual(export['Product:EAN'],'4260056153020')
        self.assertEqual(export['C:EAN'],'4260056153020')
        self.assertEqual(export['*Description'].count('class="mq-stage"'),1)

    def test_explicit_market_release(self):
        offer='/api/offers/'+str(self.item['id'])
        with app._db() as db:
            db.execute("UPDATE articles SET ek_net=3.83 WHERE artikel_nr='10654'")
            db.execute("UPDATE online_offers SET offer_qty=10")
            db.execute("UPDATE articles SET bundle_menge=10 WHERE artikel_nr='10724'")
        self.item['qty']=10
        self.client.post('/api/settings',json={'include_work':1,'hourly_cost':24,'pack_minutes':5})
        p=self.preview(70.89)
        self.assertEqual(p['floor'],76.89)
        self.assertTrue(p['above'])
        self.assertEqual(self.apply(p),409)
        def evaluate():
            with app._db() as db, patch.object(app,'_get_live_ebay_sku_map',return_value=({},'')):
                return app._load_evaluated_offers(db)[0][0]
        def save(price):
            self.assertEqual(self.client.post(offer,json=dict(offer_vk=price,market_total=70.89)).status_code,200)
            return evaluate()
        def release(key):
            return self.client.post(offer+'/release',json=dict(confirm=True,key=key)).status_code
        x=save(79.90)
        self.assertEqual(x['a2_state'],'premium')
        self.assertIn('11,86',x['a2_txt'])
        self.assertFalse(x['a2_ok'])
        self.assertEqual(release(x['pending_key']),200)
        self.assertTrue(evaluate()['a2_ok'])
        self.client.post('/api/settings',json={'hourly_cost':25})
        self.assertFalse(evaluate()['a2_ok'])
        self.assertEqual(release(x['pending_key']),409)
        self.assertEqual(save(73.53)['a2_state'],'warn')
        self.assertEqual(save(40)['a2_state'],'bad')
        self.assertEqual(release(None),409)
        self.client.post('/api/settings',json={'include_work':0})
        self.assertEqual(self.preview(70.89)['floor'],73.53)
        self.assertTrue(self.client.post(offer,json=dict(offer_vk=80,market_total=0)).json['success'])
        # Even without a market reference a high retail premium needs separate review.
        self.assertFalse(evaluate()['a2_ok'])
        self.assertIn('flour', evaluate()['a2_txt'])
        key = evaluate()['pending_key']
        with app._db() as db:
            db.execute("UPDATE articles SET flour_vk=2 WHERE artikel_nr='10654'")
        self.assertEqual(release(key),409)
