import unittest
from ebay_compare import compare_hits, pack_size


class ComparisonTest(unittest.TestCase):
    def test_dimensions(self):
        self.assertEqual(pack_size("Bauplane 4 x 5 m = 20 m²"), 1)
        self.assertEqual(pack_size("2 Stück Bauplane 4 × 5 m"), 2)

    def detail(self, sku, quantity):
        return dict(conditionId='1000',seller={'username':'shop'},lotSize=0,
                    gtin='4260056154966',price=dict(currency='EUR',value='1.48'),
                    estimatedAvailabilities=[dict(deliveryOptions=['SHIP_TO_HOME'],
                        estimatedAvailabilityStatus='IN_STOCK',estimatedRemainingQuantity=10)],
                    shippingOptions=[dict(quantityUsedForEstimate=quantity,
                        shippingCost=dict(currency='EUR',value='6.71'))])

    def check_hit(self, title, **override):
        row=dict(item_id='123',variant=False,title=title,seller='shop',price=1.48)
        return compare_hits([row],10,'4260056154966',
            lambda n,q: dict(self.detail(n,q),**override))[0]

    def test_exact_packs(self):
        for title,units,total in [('Pica 532/52',10,21.51),('2x Pica',5,14.11),('10er PACK Pica',1,8.19)]:
            hit=self.check_hit(title)
            self.assertEqual(hit['units'],units)
            self.assertEqual(hit['total'],total)

    def test_exclusions(self):
        self.assertIsNone(pack_size('10 Stück Ersatzminen'))
        self.assertNotIn('total',self.check_hit('4x Pica'))
        for data in [dict(quantityLimitPerBuyer=9),dict(gtin='999'),dict(estimatedAvailabilities=[]),
                     dict(shippingOptions=self.detail('123',1)['shippingOptions']),dict(conditionId='3000')]:
            self.assertNotIn('total',self.check_hit('Pica',**data))
