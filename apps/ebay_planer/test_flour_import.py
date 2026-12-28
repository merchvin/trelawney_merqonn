import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class FlourImportTest(unittest.TestCase):
    def test_upload_and_sync(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.multiple(app, SHARED_DIR=root, DB_PATH=root / "test.db",
                                FLOUR_CSV=root / "test.csv"):
                client = app.app.test_client()

                def upload(rows):
                    data = "Artikel-Nr;Einkauf Preis 0;Bundle Artikelnummer: 0\n" + rows
                    return client.post("/api/flour/upload", data={
                        "csv": (io.BytesIO(data.encode()), "Export.csv")})

                self.assertFalse(app._flour_csv_stats()["exists"])
                first = upload("1;1,20;\n2;5;").get_json()
                self.assertEqual(first["diff"]["added"], 2)
                rows = "1;1,25;\n3;5;1"
                result = upload(rows).get_json()
                self.assertEqual(result["diff"], dict(added=1, removed=1, changed=1, prices=1))
                self.assertEqual((result["articles"], result["bundles"]), (2, 1))
                self.assertEqual(result["filename"], "Export.csv")
                self.assertEqual(upload(";3;").status_code, 400)
                client.post("/api/sync")
                self.assertEqual(app._flour_csv_stats()["imported"], result["imported"])
                self.assertEqual(app._flour_csv_stats()["diff"], result["diff"])
                self.assertFalse(any(upload(rows).get_json()["diff"].values()))
