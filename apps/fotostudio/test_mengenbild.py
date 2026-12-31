import unittest
from PIL import Image
from mengenbild import layout


class TestLayout(unittest.TestCase):
    def test_grid(self):
        image = Image.new("RGB",(70,100),"navy")
        self.assertIs(layout(image,1),image)
        grid = layout(image,20,500)
        def runs(line):
            mask = [pixel != (255,255,255) for pixel in line]
            return sum(a and not b for a,b in zip(mask[1:],mask))
        self.assertEqual(runs(grid.crop((0,50,500,51)).getdata()),5)
        self.assertEqual(runs(grid.crop((250,0,251,500)).getdata()),4)
        for n in (0,-1,101):
            with self.assertRaises(ValueError):
                layout(image,n)

    def test_second_photo_is_only_source(self):
        import app
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.object(app,'ARTICLES_DIR',Path(tmp)):
            folder=Path(tmp)/'42'
            folder.mkdir()
            Image.new('RGB',(90,120),'red').save(folder/'01.webp')
            c=app.app.test_client()
            req=dict(artikel_nr='42',copies=20)
            def preview():
                return c.post('/api/load_clean_main',json=req).json
            self.assertFalse(preview()['success'])
            second=folder/'02.webp'
            Image.new('RGB',(90,120),'blue').save(second)
            original=second.read_bytes()
            sid=preview()['shot_id']
            self.assertEqual(app.pending_shots[sid]['clean_bytes'],original)
            req.update(shot_id=sid,force_main=True,keep_main=True)
            self.assertTrue(c.post('/api/render/main',json=req).json['success'])
            result=c.post('/api/save_shot',json=req).json
            self.assertTrue(result['success'],result)
            self.assertEqual(second.read_bytes(),original)
            self.assertFalse((folder/'03.webp').exists())
            with Image.open(folder/'01.webp') as im:
                self.assertGreater(im.getpixel((1000,250))[2],200)
            app.pending_shots.pop(sid)

    def test_stack(self):
        from mengenbild import stack
        from unittest.mock import patch
        for shape, count in [((70,100),20), ((100,70),48), ((70,100),5)]:
            image = Image.new("RGB",shape,"navy")
            with patch.object(Image.Image, "paste", autospec=True, side_effect=Image.Image.paste) as paste:
                result = stack(image,count,500)
            self.assertEqual(paste.call_count,count)
            tile, (x,y) = paste.call_args.args[1:]
            self.assertGreater(max(tile.size),350)
            self.assertEqual(result.size,(500,500))
            self.assertGreaterEqual(min(x,y),0)
            self.assertLessEqual(max(x+tile.width,y+tile.height),500)
        with self.assertRaises(ValueError):
            stack(Image.new("RGB",(20,20),"white"),48)
