from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import blockpreis as bp


def offer(price):
    return dict(itemId='v1|358584903793|0', title=bp.TITLE, gtin=bp.EAN,
                seller=dict(username='cynotilapia'),conditionId='1000',
                price=dict(currency='EUR',value=price),
                shippingOptions=[dict(quantityUsedForEstimate=1,shippingCost=dict(value='1.80',currency='EUR'))],
                estimatedAvailabilities=[dict(deliveryOptions=['SHIP_TO_HOME'],estimatedAvailabilityStatus='IN_STOCK')])


class PriceTest(unittest.TestCase):
    def test_bounds_and_shipping(self):
        for price,result in [('11.00','14.10'),('12.98','14.68'),('14.00','15.70'),('22.00','16.49')]:
            self.assertEqual(bp.target(offer(price))[1], D(result))

    def test_wrong_item(self):
        for field in ('seller','title','gtin','shippingOptions','estimatedAvailabilities'):
            data=offer('14.00')
            del data[field]
            with self.assertRaises(ValueError):
                bp.target(data)

    def test_cooldown(self):
        with TemporaryDirectory() as tmp, patch.object(bp.ebay,'_refresh_access_token',return_value='mock'), \
             patch.object(bp,'competitor',return_value=offer('14.00')), \
             patch.object(bp,'current',return_value=bp.LOW), patch.object(bp,'change') as change:
            state=Path(tmp)/'log'
            self.assertEqual(bp.run(False,state),'Vorschau')
            self.assertEqual(bp.run(True,state),'Geändert')
            self.assertEqual(bp.run(True,state),'24h-Sperre')
            change.assert_called_once_with('mock',D('15.70'))
