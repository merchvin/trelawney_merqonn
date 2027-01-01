import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import app


class TestCaption(unittest.TestCase):
    def test_caption(self):
        self.assertEqual(app.AI_BADGE_TEXT, "MerQonn AI-Support · Lieferung ohne Dekoration")
        image = Image.new("RGB", (1254, 1254), "white")
        result = app.label_ai_scene(image)
        self.assertEqual(result.size, (1254, 1320))
        self.assertEqual(result.crop((0, 0, *image.size)).tobytes(), image.tobytes())
        self.assertEqual(result.crop((400, 1254, 800, 1320)).getextrema()[0][1], 255)

    def test_ai_only_and_no_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app, "ARTICLES_DIR", Path(tmp)):
            folder = Path(tmp)/"42"
            folder.mkdir()
            image = Image.new("RGB", (800, 800), "white")
            image.save(folder/"01.webp")
            buf = io.BytesIO()
            image.save(buf, "PNG")
            client = app.app.test_client()
            for ai in (False, True):
                sid = app.store_pending(buf.getvalue(), is_ai=ai)
                try:
                    if ai:
                        for enabled in (True, False):
                            client.post("/api/render/extra_badge",json=dict(shot_id=sid,enabled=enabled,text="MerQonn AI-Support"))
                    data = client.post("/api/save_shot",json=dict(artikel_nr="42",shot_id=sid)).json
                    self.assertTrue(data["success"],data)
                    with Image.open(folder/data["filename"]) as out:
                        self.assertEqual(out.height,842 if ai else 800)
                finally:
                    app.pending_shots.pop(sid,None)
