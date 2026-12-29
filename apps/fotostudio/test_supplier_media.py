import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import app


class GalleryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.folder = root / '10724'
        self.folder.mkdir()
        (self.folder/'meta.json').write_text('{"uploaded_1und1_at":"gestern","titel":"Pica"}')
        Image.new('RGB', (32,32), 'blue').save(self.folder/'01.webp')
        self.original = (self.folder/'01.webp').read_bytes()
        img = root/'source.png'
        Image.new('RGBA',(1800,900),(0,0,0,0)).save(img)
        self.key = hashlib.sha256(img.read_bytes()).hexdigest()+'.png'
        img.rename(root/self.key)
        (root/'manifest.json').write_text(json.dumps({'10724':dict(name='Pica Test',qty='50',
            images=[dict(file=self.key,name='test.png',width=1800,height=900)])}))
        flour = root/'flour.csv'
        flour.write_text('Artikel-Nr;Bezeichnung;Bundle Menge: 0;Hersteller\n10724;Pica Test;50;Pica\n')
        cfg = patch.multiple(app, ARTICLES_DIR=root, PICA_DIR=root, FLOUR_CSV=flour)
        cfg.start()
        self.addCleanup(cfg.stop)
        self.client = app.app.test_client()
        self.url = '/api/gallery/10724'
        self.snapshot = self.client.get(self.url).json['snapshot']

    def save(self, order):
        return self.client.post(self.url, json=dict(snapshot=self.snapshot,order=order))

    def test_own_set_photo_keeps_details(self):
        for name, color in [('02.webp', 'green'), ('03.webp', 'yellow')]:
            Image.new('RGB', (32, 32), color).save(self.folder/name)
        old = [(self.folder/f'{i:02}.webp').read_bytes() for i in range(1, 4)]
        shot = app.store_pending(old[1])
        self.addCleanup(app.pending_shots.pop, shot, None)
        response = self.client.post('/api/save_shot', json=dict(
            artikel_nr='10724', shot_id=shot, force_main=True, keep_main=True))
        self.assertTrue(response.json['success'], response.json)
        self.assertNotEqual((self.folder/'01.webp').read_bytes(), self.original)
        self.assertEqual(old, [(self.folder/f'{i:02}.webp').read_bytes() for i in range(2, 5)])
        meta = json.loads((self.folder/'meta.json').read_text())
        self.assertEqual(meta['uploaded_1und1_at'], '')
        self.assertEqual(meta['titel'], 'Pica')

    def test_import_and_move(self):
        self.assertEqual(self.client.get('/api/article/check?q=10724').json['manufacturer_count'],1)
        result = self.save([self.key,'01.webp'])
        self.assertEqual(result.status_code,200)
        self.assertEqual((self.folder/'02.webp').read_bytes(), self.original)
        with Image.open(self.folder/'01.webp') as image:
            self.assertEqual(image.size,(1600,800))
            self.assertGreater(min(image.getpixel((0,0))),250)
            self.assertNotIn(33432,image.getexif())
        meta = json.loads((self.folder/'meta.json').read_text())
        self.assertEqual(meta['titel'],'Pica')
        self.assertFalse(meta['uploaded_1und1_at'])
        self.assertEqual(self.save([self.key,'01.webp']).status_code,409)
        self.snapshot = result.json['snapshot']
        self.assertEqual(self.save(['01.webp','02.webp',self.key]).status_code,400)
        self.assertEqual(self.save(['02.webp','01.webp']).json['sources']['02.webp'],self.key)
        self.assertEqual((self.folder/'01.webp').read_bytes(), self.original)

    def test_invalid_selection(self):
        for order in [[self.key],['01.webp','../../test'],['01.webp',self.key,self.key]]:
            self.assertEqual(self.save(order).status_code,400)
        self.assertEqual(self.client.get('/api/manufacturer/123/'+self.key).status_code,404)
        self.assertEqual((self.folder/'01.webp').read_bytes(),self.original)


class SceneSourceTest(unittest.TestCase):
    def test_existing_and_shared_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/'10833'
            folder.mkdir()
            base=root/'sources'/'10167'
            base.mkdir(parents=True)
            for path in (folder/'01.webp', folder/'02.webp', base/'Innenseite.jpg'):
                Image.new('RGB',(90,100),'green').save(path)
            with patch.multiple(app, ARTICLES_DIR=root, SCENE_SOURCES=base.parent), \
                 patch.object(app,'lookup_flour_by_query',return_value={'bundle_ref':'10167'}), \
                 patch.object(app,'manufacturer_images',return_value={}):
                c=app.app.test_client()
                url='/api/gallery/10833'
                d=c.get(url).json
                self.assertEqual(d['scene_sources'],['Innenseite.jpg'])
                src=url+'/scene/'
                self.assertEqual(c.post(src+'01.webp').status_code,404)
                self.assertEqual(c.post(src+'02.webp?version=old').status_code,409)
                for endpoint in ['02.webp?version='+d['snapshot']['02.webp'],'Innenseite.jpg?source=base']:
                    self.assertTrue(c.post(src+endpoint).json['scene_only'])
                self.assertEqual(c.get(url).json['snapshot'],d['snapshot'])

    def test_ai_cannot_replace_or_become_main(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app,'ARTICLES_DIR',Path(tmp)):
            import io
            buf=io.BytesIO()
            Image.new('RGB',(32,32),'green').save(buf,'JPEG')
            sid=app.store_pending(buf.getvalue(),is_ai=True)
            for main in (False,True):
                result=app.app.test_client().post('/api/save_shot',json=dict(artikel_nr='104',shot_id=sid,force_main=main))
                self.assertFalse(result.json['success'])
            self.assertEqual(app.list_article_images('104'),[])
