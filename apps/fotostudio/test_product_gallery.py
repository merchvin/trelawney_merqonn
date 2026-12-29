import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import app


class ProductGalleryTest(unittest.TestCase):
    def test_share_and_append(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.multiple(app, ARTICLES_DIR=root, LIBRARY_DIR=root/'library',
                                SCENE_SOURCES=root/'refs'), \
                    patch.object(app, 'manufacturer_images', return_value={}), \
                    patch.object(app, 'lookup_flour_by_query', return_value=None):
                self.check_gallery(root)

    def check_gallery(self, root):
        client = app.app.test_client()
        variants = app.product_gallery.variants('10167')
        for v in variants:
            folder = root/v['article']
            folder.mkdir()
            Image.new('RGB', (32,32), (v['qty'],0,0)).save(folder/'01.webp')
        Image.new('RGB', (32,32), 'green').save(root/'10833/02.webp')
        target = root/'MQ-A5-10'
        meta = target/'meta.json'
        meta.write_text('{"price":14.68,"shipping":"Warensendung","uploaded_1und1_at":"alt"}')
        def gallery(nr):
            return client.get('/api/gallery/'+nr).get_json()
        def update(nr, op, key, snapshot):
            return client.post('/api/gallery/'+nr+'/library', json=dict(
                operation=op, key=key, base='10167', snapshot=snapshot)).status_code
        source = gallery('10833')['snapshot']
        self.assertEqual(update('10833','share','01.webp',source),400)
        self.assertEqual(update('10833','share','02.webp',source),200)
        self.assertFalse(gallery('999')['library']['images'])
        nr = 'MQ-A5-10'
        before = gallery(nr)
        key = before['library']['images'][0]['key']
        self.assertEqual(key, source['02.webp'])
        self.assertEqual(update(nr,'append',key,before['snapshot']),200)
        self.assertEqual(update(nr,'append',key,before['snapshot']),409)
        after = gallery(nr)['snapshot']
        self.assertEqual(after, {**before['snapshot'], '02.webp': key})
        self.assertEqual(update(nr,'append',key,after),409)
        self.assertEqual(client.post('/api/gallery/'+nr, json=dict(
            snapshot=after,order=['02.webp','01.webp'])).status_code,400)
        self.assertEqual(list(gallery('880209034440')['snapshot']), ['01.webp'])
        data = json.loads(meta.read_text())
        self.assertEqual((data['price'],data['shipping'],data['uploaded_1und1_at']),
                         (14.68,'Warensendung',''))
