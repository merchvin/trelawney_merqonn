import unittest
from unittest.mock import patch
import app
import inventory


class InventoryTest(unittest.TestCase):
    def test_comparison(self):
        base = dict(artikel_nr='10647', bezeichnung='Pica Classic 540/24 Zimmermannstift 24 cm',
                    lieferant_nr='70021',is_bundle=0,ek_net=.57)
        pack = dict(base,artikel_nr='10723',bundle_ref='10647',is_bundle=1,bundle_menge=100)
        row = dict(title='100x Pica Classic 540/24 Zimmermannstift 24 cm',sku='',price='95.07',
                   shipping='0',listing_type='FixedPriceItem')
        rows = inventory.compare([row,dict(row,sku='10723'),dict(row,title='10x '+base['bezeichnung']),
                                  dict(row,title='Unbekannt'),dict(row,title='10x falsch',sku='10723')],
                                 [base,pack],dict(app.DEFAULT_SETTINGS,warensendung=2,kleinpaket=0))
        self.assertEqual(rows[0]['nr'],'10723')
        self.assertEqual(rows[0]['match'],'Vorschlag')
        self.assertTrue(rows[1]['duplicate'])
        self.assertEqual(rows[0]['margins']['ebay_ship_gross']['floor_vk'],104.99)
        self.assertNotIn('kleinpaket',rows[0]['margins'])
        self.assertEqual(rows[0]['margins']['warensendung']['db'],9.13)
        labor = inventory.compare([row],[base,pack],dict(app.DEFAULT_SETTINGS,include_work=1))[0]['margins']
        self.assertEqual(labor['ebay_ship_gross']['db'],4.09)
        self.assertEqual(labor['ware2kg']['db'],5.13)
        self.assertEqual(labor['kleinpaket']['db'],5.40)
        self.assertFalse(rows[2]['duplicate'])
        self.assertEqual(rows[2]['pack'],10)
        self.assertFalse(rows[3]['margins'])
        self.assertFalse(rows[4]['margins'])

    def test_offline(self):
        with patch.object(inventory,'read_active',side_effect=TimeoutError):
            client=app.app.test_client()
            self.assertEqual(client.get('/api/inventory').status_code,502)
            self.assertEqual(client.get('/api/inventory/search?q=Pica&zip=bad').status_code,400)

    def test_set_does_not_inherit_single_marker_cost(self):
        red = dict(artikel_nr='10665', bezeichnung='Pica VISOR 990/40/SB Permanent Marker ROT',
                   lieferant_nr='70021',is_bundle=0,ek_net=4.88)
        single = dict(title='1x '+red['bezeichnung'],sku='10665',price='23.22',
                      shipping='0',listing_type='FixedPriceItem')
        mixed = dict(single, title='1x SET-Pica VISOR permanent Marker ROT+WEIß - 990/40+52')
        rows = inventory.compare([single,mixed,dict(mixed,sku='')],[red],app.DEFAULT_SETTINGS)
        self.assertTrue(rows[0]['margins'])
        self.assertFalse(rows[0]['duplicate'])
        for row in rows[1:]:
            self.assertEqual(row['match'],'Set prüfen')
            self.assertFalse(row['margins'])
            self.assertFalse(row['duplicate'])

    def test_persistent_mixed_set(self):
        import tempfile
        from pathlib import Path
        row = dict(item_id='880209034408',title='1x SET-Pica VISOR ROT+WEIß',sku='',
                   price='23.22',shipping='0',listing_type='FixedPriceItem')
        with tempfile.TemporaryDirectory() as tmp, patch.object(app,'DB_PATH',Path(tmp)/'test.db'), \
                patch.object(inventory,'read_active',return_value=[row]):
            app.init_db()
            with app._db() as c:
                c.executemany("INSERT INTO articles(artikel_nr,bezeichnung,ek_net) VALUES (?, ?, 4.88)",
                              [('10665','VISOR Rot'),('10666','VISOR Weiß')])
            client=app.app.test_client()
            path='/api/inventory/sets/'+row['item_id']
            def current():
                return client.get('/api/inventory').json['rows'][0]
            self.assertEqual(len(client.get('/api/inventory/components?q=visor').json['items']),2)
            for bad in [{'10665':1},{'10665':1,'10666':0},{'10665':True,'10666':1},{'10665':1,'999':1}]:
                self.assertEqual(client.put(path,json=bad).status_code,400)
            self.assertTrue(client.put(path,json={'10665':1,'10666':1}).json['success'])
            saved=current()
            self.assertEqual(saved['ek'],9.76)
            self.assertEqual(len(saved['margins']),4)
            self.assertEqual(saved['margins']['ebay_ship_gross']['db'],1.57)
            shipping=path.replace('/sets/', '/shipping/')
            self.assertEqual(client.put(shipping,json=['brief']).status_code,400)
            self.assertTrue(client.put(shipping,json=['ebay_ship_gross']).json['success'])
            self.assertEqual(current()['best'],'ebay_ship_gross')
            self.assertEqual(current()['margins']['ebay_ship_gross']['floor_vk'],26.59)
            client.put(path,json={'10665':2,'10666':1})
            self.assertIsNone(current()['approved'])
            self.assertEqual(current()['ek'],14.64)
            with app._db() as c:
                c.execute("UPDATE articles SET ek_net=0 WHERE artikel_nr='10666'")
            self.assertFalse(current()['margins'])
            self.assertTrue(client.delete(path).json['success'])
            self.assertFalse(current()['components'])

    def test_shipping_review(self):
        row = dict(match='Set',duplicate=False,profile='Postbrief',price='23.22',shipping='0',
                   pack=1,ek=9.76,margins={
                       'warensendung':dict(db=3.51,floor_vk=23.90,margin_state='warn'),
                       'ebay_ship_gross':dict(db=-.43,floor_vk=29.37,margin_state='bad')})
        a=inventory.assess(row,app.DEFAULT_SETTINGS)
        self.assertEqual(a['best'],'warensendung')
        self.assertIn('shipping',a['flags'])
        self.assertEqual(a['larger'],2)
        b=inventory.assess(row,app.DEFAULT_SETTINGS,['ebay_ship_gross'])
        self.assertIn('loss',b['flags'])
        self.assertEqual(b['best'],'ebay_ship_gross')
        self.assertIsNone(inventory.assess(row,app.DEFAULT_SETTINGS,[])['best'])
        row.update(profile='Hermes',actual='ebay_ship_gross',margins={'ebay_ship_gross':dict(db=9,floor_vk=20,margin_state='ok')})
        self.assertEqual(inventory.assess(row,app.DEFAULT_SETTINGS,['ebay_ship_gross'])['flags'],['ok'])


class ShippingControlTest(unittest.TestCase):
    def test_service_overrides_profile(self):
        row = dict(match='Set', duplicate=False, profile='DE_DPBuecherWarensendung',
                   margins={'warensendung':dict(margin_state='ok',db=6,floor_vk=20)})
        def flags():
            return inventory.assess(row, app.DEFAULT_SETTINGS,['warensendung'])['flags']
        self.assertIn('shipping', flags())
        for code, expected in [('DE_HermesPackchen','mismatch'), ('DE_DPBuecherWarensendung','ok')]:
            xml = f"""<GetItemResponse xmlns="urn:ebay:apis:eBLBaseComponents">
            <Item><ShippingDetails><ShippingServiceOptions>
            <ShippingService>{code}</ShippingService><ShippingServiceCost>0.0</ShippingServiceCost>
            </ShippingServiceOptions></ShippingDetails></Item></GetItemResponse>"""
            with patch.object(inventory.ebay,'_trading_call',return_value=(inventory.ebay.ET.fromstring(xml),'Success',[])):
                row.update(inventory.service_details('token','123456789012'))
            self.assertIn(expected, flags())
