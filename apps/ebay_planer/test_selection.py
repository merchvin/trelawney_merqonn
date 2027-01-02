import unittest
from selection import CHARGE15, evaluate, euro


class SelectionTest(unittest.TestCase):
    def setUp(self):
        self.items = {sku: dict(ean=CHARGE15[sku][0], ek_net=cost, flour_vk=20) for sku, cost in
                      [('15930', 3.54), ('15800', 4.02), ('15985', 1.53), ('15984', .96)]}

    def choose(self, fields):
        return {g['sku']: g['best'] for g in evaluate(self.items, fields)}

    def test_reference(self):
        picks = self.choose({})
        self.assertIsNone(picks['15984'])
        for sku, qty, db, limit in [('15930', 2, '7,75', 1013), ('15800', 2, '3,33', 611),
                                    ('15985', 4, '2,07', 511)]:
            row = picks[sku]
            self.assertEqual((row['qty'], euro(row['margin']), row['limit']), (qty, db, limit))

    def test_stock_and_postage(self):
        self.assertIsNone(self.choose({'15930': '0'})['15930'])
        self.assertEqual(self.choose({'15930':'1', 'ship15930-1':'3,10'})['15930']['qty'], 1)
        self.assertIsNone(self.choose({'ship15985-4':'5.12'})['15985'])

    def test_discount_and_coupon(self):
        self.assertEqual(self.choose({'discount15800-2':'1'})['15800']['target'], 2592)
        row = evaluate(self.items, {'coupon15800-2':'1'})[1]['rows'][0]
        self.assertTrue(row['problems'])
        self.assertEqual(row['target'], 2692)

    def test_missing_data(self):
        self.items['15800']['ean'] = ''
        del self.items['15985']
        for sku in ('15800', '15985'):
            self.assertIsNone(self.choose({})[sku])
        with self.assertRaises(ValueError):
            self.choose({'15930':'-1'})

    def test_live_market(self):
        from shortlist import market_matches
        rows = [{'total': 10, 'reason': 'Modell und Packung prüfen'},
                {'total': 27, 'reason': 'Einzel-EAN passt'}]
        market = market_matches({'15800-2': rows})
        groups = evaluate(self.items, {}, market=market)
        self.assertIsNone(groups[0]['best'])
        self.assertEqual(groups[1]['best']['target'], 2695)
        rows[1]['coupon'] = True
        self.assertIsNone(evaluate(self.items, {}, market=market)[1]['best'])

    def test_charge15_actual_retail_blocks_profitable_offers(self):
        for sku, price in [('15930',6.50), ('15800',7.40), ('15985',2.90)]:
            self.items[sku]['flour_vk'] = price
        groups = evaluate(self.items, {})
        self.assertTrue(all(g['best'] is None for g in groups))
        brush = groups[0]['rows'][1]
        self.assertEqual((brush['store'], brush['premium'], euro(brush['margin'])), (1300,144.0,'7,75'))
        self.assertIn('Über flour', brush['problems'][0])

    def test_retail_boundary_and_missing(self):
        from selection import price_check
        self.assertIsNone(price_check('6.50', 2, 1805, 505)[2])
        self.assertTrue(price_check('6.50', 2, 1806, 505)[2])
        del self.items['15930']['flour_vk']
        self.assertIsNone(self.choose({})['15930'])
