import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask
import app
import ebay_carousel_sync as carousel
import stage2


class CarouselTest(unittest.TestCase):
    def test_preview_export_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root/'carousel.json'
            cfg.write_text('{"mode":"fill_shop","items":[]}')
            art = root/'articles'/'10724'
            art.mkdir(parents=True)
            body = '<p>50 Stifte</p>'
            (art/'meta.json').write_text(json.dumps(dict(html=body,titel='Pica')))
            studio = Flask('test')
            stage2.register_stage2(studio, app.SHARED_DIR, art.parent, root, root/'flour.csv', '')
            client = studio.test_client()
            with patch.multiple(carousel, CONFIG_DIR=root, CAROUSEL_CFG_PATH=cfg, ARTICLES_DIR=art.parent):
                def listing(sku):
                    return dict(sku=sku,item_id='8802139'+sku,title='Test',gallery_url='https://example.org/a.jpg')

                def preview():
                    return client.post('/api/studio/ebay-preview',json=dict(artikel_nr='10724',html=body)).json['html']

                carousel.refresh_local_pool([listing('10724'), listing('10833')])
                html = preview()
                self.assertEqual(html.count('class="mq-stage"'), 1)
                self.assertIn('880213910833',html)
                self.assertNotIn('880213910724',html)
                self.assertEqual(carousel.render_description(html,'10724'),html)
                self.assertEqual(client.post('/api/batch/export_ebay_csv',json=dict(artikel_nrs=['10724'])).status_code,400)
                for qty in (0,-1,1.5,True):
                    self.assertEqual(client.post('/api/batch/quantity',json=dict(artikel_nr='10724',quantity=qty)).status_code,400)
                self.assertTrue(client.post('/api/batch/quantity',json=dict(artikel_nr='10724',quantity=2)).json['success'])
                response = client.post('/api/batch/export_ebay_csv',json=dict(artikel_nrs=['10724']))
                export = next(csv.DictReader(io.StringIO(response.data.decode('utf-8-sig')),delimiter=';'))
                self.assertEqual(export['*Quantity'],'2')
                self.assertEqual(export['*Description'],html)
                self.assertEqual(json.loads((art/'meta.json').read_text())['html'],body)
                carousel.refresh_local_pool([listing('10834')])
                self.assertNotIn('880213910833',preview())
                self.assertIn('880213910834',preview())
