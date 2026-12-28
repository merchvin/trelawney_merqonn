import io
import json
import unittest
from unittest.mock import patch

import app
import gpsr_search


class ResearchTest(unittest.TestCase):
    @patch("app._db")
    def test_supplier(self, db):
        query = db.return_value.__enter__.return_value.execute
        client = app.app.test_client()
        query.return_value = [("Pica",)]
        result = client.post("/api/gpsr/search", json={"supplier": "70021"})
        self.assertEqual(result.json["fields"]["postal_code"], "91356")
        query.return_value = [("Pica",), ("Other",)]
        self.assertEqual(client.post("/api/gpsr/search", json={"supplier": "1"}).status_code, 400)

    @patch("urllib.request.urlopen")
    def test_sources(self, urlopen):
        candidate = {"content": {"parts": [{"text": '{"name":"Test","country":"DE"}'}]}}
        def response():
            urlopen.return_value = io.BytesIO(json.dumps({"candidates":[candidate]}).encode())
            return gpsr_search.lookup("Test", {"api_key":"test"})
        with self.assertRaises(ValueError):
            response()
        candidate["groundingMetadata"] = {"groundingChunks":[{"web":{"uri":"https://example.org"}}]}
        self.assertEqual(response()[1], ["https://example.org"])
