import sqlite3
import unittest
from unittest.mock import patch
import preiswatch
import price_live as live
from decimal import Decimal as D


class PriceTests(unittest.TestCase):
    def setUp(self):
        self.rule=dict(ek='0.5',qty=20,minutes=5,postage='6',minimum='0',maximum='27.48')
        self.row=dict(id='880209034440',price='21.98',market=27.55,url='test')

    def test_floor(self):
        self.assertEqual(live.floor(self.rule),D('26.17'))
        for value in (20, 50):
            row=dict(self.row,market=value)
            live.update(row,self.rule,None,None,True)
            self.assertNotIn('goal',row)

    def test_24h(self):
        db=sqlite3.connect(':memory:')
        db.execute('CREATE TABLE attempts(item TEXT,ts REAL,old TEXT,goal TEXT,market TEXT,url TEXT,status TEXT)')
        with patch.object(live,'inspect',return_value=D('21.98')),patch.object(live,'revise') as change:
            live.update(self.row.copy(),self.rule,db,None,False)
            change.assert_not_called()
            for _ in range(2):
                live.update(self.row.copy(),self.rule,db,None,True)
            change.assert_called_once_with(None,self.row['id'],D('26.86'),self.rule)
            self.assertEqual(db.execute('SELECT status FROM attempts').fetchone()[0],'Bestätigt')
            db.execute('UPDATE attempts SET ts=0')
            db.commit()
            change.side_effect=TimeoutError
            with self.assertRaises(TimeoutError):
                live.update(self.row.copy(),self.rule,db,None,True)
            live.update(self.row.copy(),self.rule,db,None,True)
            self.assertEqual(change.call_count,2)

    def test_no_market(self):
        live.update(dict(id='42'),self.rule,None,None,True)

    def test_manual_change(self):
        with patch.object(live,'inspect',return_value=D('24')):
            with self.assertRaises(ValueError):
                live.update(self.row,self.rule,None,None,True)
