import copy
import math
import unittest
import numpy as np
from app import auto_model as model


def sample_bars(start, count, seed=6):
    random = np.random.default_rng(seed)
    price = 100.
    rows = []
    for n in range(count):
        end = price * math.exp(float(random.normal(.0001,.006)))
        rows.append(dict(open_ms=start+n*300000, close_ms=start+(n+1)*300000,
                         open=price, close=end, high=max(price,end)*1.001, low=min(price,end)*.999, volume=1000+n%27))
        price = end
    return rows


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.day='2026-11-20'
        self.cutoff,_=model._day(self.day)
        self.rows=sample_bars(self.cutoff-1200*300000,1500)

    def test_future_prices_cannot_change_training_or_validation(self):
        a=model.train({'A':self.rows},self.day)
        changed=copy.deepcopy(self.rows)
        for row in changed:
            if row['close_ms']>=self.cutoff:
                for key in ('open','high','low','close'): row[key]*=10
        b=model.train({'A':changed},self.day)
        self.assertEqual(a['status'], 'ready')
        for key in ('model_id','coefficients','mean','scale','validation'):
            self.assertEqual(a[key],b[key])
        self.assertLess(a['last_label_ms'],self.cutoff)
        self.assertLess(a['train_last_label_ms'],a['validation_start_ms'])

    def test_future_rows_cannot_change_prediction(self):
        fitted=model.train({'A':self.rows},self.day)
        at=self.cutoff+5*300000
        a=model.predict(fitted,self.rows,at)
        changed=copy.deepcopy(self.rows)
        for row in changed:
            if row['close_ms']>at:
                for key in ('open','high','low','close'): row[key]*=5
        b=model.predict(fitted,changed,at)
        self.assertEqual(a,b)
        self.assertLessEqual(a['source_close_ms'],at)

    def test_wrong_day_model_is_rejected(self):
        fitted=model.train({'A':self.rows},self.day)
        with self.assertRaises(ValueError): model.replay(fitted,{'A':self.rows},'2026-11-19')

    def test_replay_never_enters_before_signal_completes(self):
        fitted=model.train({'A':self.rows},self.day)
        fitted.update(coefficients=[0.]*len(model.FEATURE_NAMES),intercept=5.)
        result=model.replay(fitted,{'A':self.rows},self.day,10000,instruments={'A':{'lot_size':1,'price_multiplier':1}})
        self.assertGreater(len(result['trades']),0)
        for trade in result['trades']:
            self.assertLessEqual(trade['source_close_ms'],trade['opened_ms'])
            self.assertGreaterEqual(trade['closed_ms'],trade['opened_ms'])
        self.assertAlmostEqual(result['cash']+sum(p['mark']*p['quantity']*p['price_multiplier'] for p in result['positions']),result['equity'])
        self.assertGreaterEqual(result['cash'],0)

    def test_duplicate_conflicts_rejected(self):
        rows=self.rows[:30]+[{**self.rows[0], 'volume':7}]
        with self.assertRaises(ValueError): model.features(rows)

    def test_insufficient_data_does_not_invent_metrics(self):
        fitted=model.train({'A':self.rows[:25]},self.day)
        self.assertFalse(fitted['ready'])
        self.assertNotIn('validation',fitted)

    def test_allocator_never_borrows_or_uses_fractional_lots(self):
        candidates=[dict(id=str(n),price=101.,probability=.8,volatility=.01,lot_size=3) for n in range(10)]
        plan=model.allocate(candidates,10000,10000)
        self.assertGreaterEqual(plan['reserve'],2000)
        self.assertLessEqual(plan['planned_risk'],100)
        for a in plan['allocations']:
            self.assertEqual(a['quantity']%3,0)
            self.assertLessEqual(a['amount'],2500)

    def test_missing_fx_conversion_is_not_assumed(self):
        p=model.allocate([dict(id='FX',price=1.1,probability=.9,volatility=.01,currency='USD')],10000,10000)
        self.assertEqual(p['allocations'],[])

    def test_foreign_contract_without_metadata_never_trades(self):
        fitted=model.train({'A':self.rows},self.day)
        fitted.update(coefficients=[0.]*len(model.FEATURE_NAMES),intercept=5.)
        r=model.replay(fitted,{'nse_fo|99':self.rows},self.day,10000)
        self.assertEqual(r['trades'],[])
        self.assertEqual(r['positions'],[])

    def test_model_interval_is_enforced(self):
        fitted=model.train({'A':self.rows},self.day)
        other=sample_bars(self.cutoff,40)
        for n,r in enumerate(other):
            r['open_ms']=self.cutoff+n*3600000
            r['close_ms']=r['open_ms']+3600000
        p=model.predict(fitted,other,self.cutoff+40*3600000)
        self.assertFalse(p['ready'])
        self.assertIn('interval',p['reason'])
