import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask
import app
import stage2
import pica_catalog


class CatalogTest(unittest.TestCase):
    def test_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            art = root/'articles'/'10724'
            art.mkdir(parents=True)
            folder = root/'catalogs'/'pica'
            folder.mkdir(parents=True)
            (folder/'Katalog-DE_EN_FR.pdf').touch()
            flour = root/'articles.csv'
            flour.write_text('Artikel-Nr;EAN;Bundle Artikelnummer: 0;Bundle Menge: 0;Einkauf Lieferant Nummer 0;Bezeichnung;Herstellernummer\n'
                             '10654;4260056153013;;;70021;Pica;70021\n10724;4260056153020;10654;50;;50x Pica 17,5 cm;70021\n')
            meta = art/'meta.json'
            old = json.dumps(dict(html='<p>Test</p>',ebay_merkmale='EAN=4260056153013',vk_brutto='80,79'))
            meta.write_text(old)
            studio = Flask('test')
            stage2.register_stage2(studio,root,art.parent,root,flour,'')
            client = studio.test_client()
            row = ('559-50',53,'4260056153013',50,'4260056153020','Double 50 pcs box 18 cm')
            with patch.object(pica_catalog,'index',return_value=[row]):
                d=client.get('/api/article/catalog/10724').json
                self.assertEqual(d['specs']['Herstellernummer'],'559-50')
                self.assertEqual(len(d['warnings']),2)
                self.assertNotIn('cm',d['title'])
                self.assertEqual(d['preview'].count('class="mq-stage"'), 1)
                self.assertNotIn('mq-stage',d['html'])
                self.assertIn('1 Originalschachtel mit 50',d['html'])
                self.assertIn('<td>4260056153020</td>',d['html'])
                self.assertNotIn('17,5 cm', d['html'])
                self.assertNotIn('18 cm', d['html'])
                self.assertLessEqual(len(d['title']),80)
                self.assertEqual(meta.read_text(),old)
                client.post('/api/batch/quantity',json=dict(artikel_nr='10724',quantity=2))
                result=client.post('/api/batch/export_ebay_csv',json=dict(artikel_nrs=['10724']))
                export=next(csv.DictReader(io.StringIO(result.data.decode('utf-8-sig')),delimiter=';'))
                self.assertEqual(export['Product:EAN'],row[4])
                self.assertEqual(export['C:EAN'],row[4])
                flour.write_text(flour.read_text().replace(row[4],row[2]))
                self.assertEqual(client.get('/api/article/catalog/10724').status_code,422)
