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
            db.execute("UPDATE online_offers SET offer_vk=80.79")
        with patch.object(app,'_get_live_ebay_sku_map',return_value=({},'')), \
                patch.object(app,'_load_gpsr_profiles',return_value={'pica':{'name':'Pica'}}):
            result = self.client.post('/api/offers/export_ebay_csv',json={})
        self.assertEqual(result.status_code,200)
        export=next(csv.DictReader(io.StringIO(result.data.decode('utf-8-sig')),delimiter=';'))
        self.assertEqual(export['*Quantity'],'2')
        self.assertEqual(export['Product:EAN'],'4260056153020')
        self.assertEqual(export['C:EAN'],'4260056153020')
        self.assertEqual(export['*Description'].count('class="mq-stage"'),1)
