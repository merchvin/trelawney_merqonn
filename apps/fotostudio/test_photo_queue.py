import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from photo_queue import sync


class PhotoQueueTest(unittest.TestCase):
    def test_import_refresh_and_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shared = root / 'shared'
            shared.mkdir()
            path = shared / 'fotostudio_queue.json'
            path.write_text('{"items":[{"artikel_nr":"9"}]}')
            with sqlite3.connect(shared / 'trelawney.db') as db:
                db.execute("CREATE TABLE articles(artikel_nr, bezeichnung, hersteller, ean, ek_net)")
                db.execute("INSERT INTO articles VALUES ('1','Pinsel','Ciret','123',1)")
            source = root / 'projekte/01_handel/ebay_ausbau/Charge-15/Fotoliste.md'
            source.parent.mkdir(parents=True)
            source.write_text('<!-- fotostudio -->\n| flour |\n|---|\n| 1 | EAN 123 | 2 Pinsel | 12,99 € |')
            q = sync(root)
            self.assertEqual(q, sync(root))
            self.assertEqual(q['items'].pop(0)['ebay_qty'], 2)
            path.write_text(json.dumps(q))
            self.assertEqual(sync(root)['items'], [{'artikel_nr':'9'}])
            source.write_text(source.read_text().replace('EAN 123', 'EAN 999'))
            with self.assertRaises(ValueError):
                sync(root)
            self.assertEqual(json.loads(path.read_text()), q)
