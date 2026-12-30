import unittest
from decimal import Decimal as D
import preiswatch as w


class TestWatch(unittest.TestCase):
    def test_rounding_and_bounds(self):
        self.assertEqual(w.target(30.99,D('26.99')),D('30.21'))
        self.assertEqual(w.target(20,D('26.99')),D('26.99'))
        self.assertEqual(w.target(30,D('14.10'),D('16.49')),D('16.49'))
        self.assertEqual(w.target(14.78,D('14.10')),D('14.41'))

    def test_variant(self):
        key='v1|123|45'
        class API:
            def get(self,path,**params):
                hit=dict(itemId=key,title='BUND Schulheft',seller=dict(username='shop'))
                if 'search' in path:
                    return dict(itemSummaries=[hit])
                return dict(**hit,gtin='1234',conditionId='1000',
                    price=dict(currency='EUR',value='1.25'),
                    estimatedAvailabilities=[dict(deliveryOptions=['SHIP_TO_HOME'],
                        estimatedAvailabilityStatus='IN_STOCK',estimatedAvailableQuantity=20)],
                    shippingOptions=[dict(quantityUsedForEstimate=20,
                        shippingCost=dict(currency='EUR',value='5.99'))])
        self.assertEqual(w.best(API(),{},'1234',20)[0]['market'],30.99)
        for own,ean,qty in [({'123':{}},'1234',20),({},'9999',20),({},'1234',21),({},'1234',10)]:
            self.assertFalse(w.best(API(),own,ean,qty)[0])
        self.assertFalse(w.best(API(),{},'1234',20,True)[0])
