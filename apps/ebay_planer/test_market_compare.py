import unittest
from market_compare import compare_hit, pack_size


class PackTests(unittest.TestCase):
    def test_screenshot(self):
        for title, price, unit, goods in [
            ("Pica Classic 559 Rouge et Bleu 18 cm, Lot de 10", "17,90 €", 1.79, 89.50),
            ("17,5 cm, 10er-Schachtel - Pica 559-10", "12,28 €", 1.228, 61.40),
        ]:
            result = compare_hit(dict(title=title, price=price), 50)
            self.assertEqual(result, dict(size=10, unit=unit, packs=5, pieces=50, goods=goods))

    def test_unclear(self):
        for title in ("Pica DOUBLE blau/rot", "DOUBLE 559", "559/50 17,5 cm",
                      "10er oder 50 Stück", "2 x 10 Stück", "10-50 Stück"):
            self.assertIsNone(pack_size(title))

    def test_shipping(self):
        hit = dict(title="Pica 50 Stück", price="73,90 €", delivery="4,90 € Versand")
        self.assertEqual(compare_hit(hit, 50)["total"], 78.80)
        self.assertNotIn("total", compare_hit(hit, 100))
        hit.update(delivery="Kostenloser Versand", title="12er-Pack")
        result = compare_hit(hit, 50)
        self.assertEqual((result["pieces"], result["total"]), (60, 369.5))
        self.assertEqual(pack_size("1 Stück"), 1)
        self.assertEqual(pack_size("50x Pica Classic"), 50)
