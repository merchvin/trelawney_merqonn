import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import app
import market_research as research
import test_pricing


def sample():
    return dict(title="Pica 559", seller="Beispiel", link="https://example.org/stift",
                price="80,00 €", shipping=None)


class TestResearch(unittest.TestCase):
    def test_queries(self):
        p = dict(name="Pica Classic 559", brand="Pica", qty=50, order="559",
                 ean="4260056153020", single="4260056153013", mpn="")
        self.assertEqual(research.searches(p), [
            "Pica Classic 559 50 Stück", "Pica Classic 559", "Pica 559", p["ean"]])
        self.assertEqual(len(research.merge([sample(),sample()],50)),1)

    @patch("market_research.post")
    def test_evidence(self, post):
        p = dict(qty=50, ean="4260056153020", mpn="", single="4260056153013")
        check = dict(id=0, size=50, price_cents=8000, shipping_cents=490, match=True,
                     available=True, ean=p["ean"], reason="Beispiel 50 Stück")
        for change, expected in [({}, "exact"), ({"size":10,"ean":"other"}, "scaled"),
                ({"available":False}, "excluded"), ({"ean":"other"}, "open"),
                ({"shipping_cents":None}, "open"), ({"price_cents":900}, "open")]:
            hits = research.merge([sample()], 50)
            text = json.dumps(dict(checks=[{**check, **change}]))
            reply = {"content":{"parts":[{"text":text}]}}
            post.return_value = {"candidates":[reply]}
            research.inspect_pages(p, hits, {"api_key":"test"})
            self.assertEqual(hits[0]["rating"], "open")
            reply["urlContextMetadata"] = {"urlMetadata":[dict(retrievedUrl=sample()["link"],
                urlRetrievalStatus="URL_RETRIEVAL_STATUS_SUCCESS")]}
            research.inspect_pages(p,hits,{"api_key":"test"})
            self.assertEqual(hits[0]["rating"], expected)
            if expected == "exact":
                self.assertEqual(hits[0]["comparison"]["total"],84.90)


class TestStorage(unittest.TestCase):
    setUp = test_pricing.PriceTest.setUp

    @patch("app._load_ai_cfg", return_value={"serper_api_key":"test","api_key":"test"})
    @patch("market_research.inspect_pages", side_effect=HTTPError("",402,"",{},None))
    @patch("market_research.shopping", return_value=[sample()])
    def test_cache(self, shopping, inspect, config):
        endpoint = "/api/pricing/search/" + str(self.item["id"])
        first = self.client.post(endpoint,json={"inspect":True}).json
        self.assertIn("402",first["warning"])
        self.assertEqual(shopping.call_count,2)
        with patch.object(app, '_get_live_ebay_sku_map', return_value=({}, '')):
            cached = self.client.get('/api/offers').json["offers"][0]["research"]
        self.assertEqual(cached["results"],first["results"])
        self.assertEqual(cached["checked"],0)
        self.client.post(endpoint,json={})
        self.assertEqual(shopping.call_count,2)
        self.client.post(endpoint,json={"refresh":True})
        self.assertEqual(shopping.call_count,4)
        self.assertEqual(inspect.call_count,1)


class TestShortlist(unittest.TestCase):
    def test_pica(self):
        product = dict(name="Pica Classic 559 DOUBLE BLAU & ROT 17,5 cm", brand="Pica",
                       ean="", single="", mpn="", order="559")
        titles = ["PICA ECO Kreide schwarz, 12 Stück", "Pica DOUBLE blau/rot",
                  "Pica Markierstift Double schwarz 17,5cm", "Sanitärreiniger 12 Stück",
                  "Pica Classic Double 559 Rouge et Bleu"]
        data = dict(product=product, checked=0, results=[dict(title=t) for t in titles])
        for _ in range(2):
            research.shortlist(data)
            self.assertEqual([x["title"] for x in data["results"]], [titles[1], titles[4]])
            self.assertEqual(len(data["other"]), 3)
