"""Shared promotion, real quote provenance, cost labels and point-in-time calendar regressions."""
import csv
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from test_autopilot import NOW, candidate, fresh_frame, winning_rows
from app import autopilot as auto, autopilot_store as store, market_evidence as market, model_gate as gate, cost_target


class GateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.patcher=patch.object(store,'DIRECTORY',self.root/'autopilot'); self.patcher.start()

    def tearDown(self):
        self.patcher.stop(); self.temp.cleanup()

    def test_matching_requires_identical_targets_context_and_observed_execution(self):
        new=winning_rows(); old=new.copy(); old.prob_up=.5; old.net_bps=None
        self.assertTrue(gate.comparison(new,old)['passed'])
        changed=old.copy(); changed.target_ts+=1
        self.assertFalse(gate.comparison(new,changed)['passed'])
        changed=old.copy(); changed.context_at+=1
        self.assertFalse(gate.comparison(new,changed)['passed'])
        changed=old.copy(); changed.execution_verified=False
        self.assertFalse(gate.comparison(new,changed)['passed'])
        changed=old.copy(); changed.execution_entry_ts+=1
        self.assertFalse(gate.comparison(new,changed)['passed'])
        self.assertFalse(gate.comparison(new.iloc[:0],old.iloc[:0])['passed'])

    def test_missing_reference_cannot_promote_even_an_apparent_winner(self):
        with store.connect() as conn, patch.object(auto,'forward_rows',return_value=winning_rows()):
            candidate(conn)
            auto.review(conn,NOW)
            self.assertEqual(conn.execute('SELECT status FROM candidates').fetchone()[0],'shadow')
            saved=json.loads(conn.execute('SELECT evidence FROM candidates').fetchone()[0])
            self.assertFalse(saved['checks']['paired_reference'])

    def test_training_stages_a_challenger_without_replacing_active_chart(self):
        conn=sqlite3.connect(':memory:')
        try:
            conn.execute('CREATE TABLE models(id INTEGER,interval TEXT,active INTEGER)')
            conn.executemany('INSERT INTO models VALUES (?,?,?)',[(1,'1h',1),(2,'1h',0)])
            with patch.object(gate,'register_chart',return_value='chart-2') as register:
                gate.stage(conn,2,pd.DataFrame())
                register.assert_called_once()
            self.assertEqual(conn.execute('SELECT id FROM models WHERE active=1').fetchone()[0],1)
        finally:
            conn.close()

    def test_registered_chart_bundle_uses_frozen_artifact_and_calibration(self):
        import lightgbm as lgb
        from app import autopilot_models, research
        from app.features import FEATURES
        frame=fresh_frame().dropna(subset=['label','ret_12'])
        fitted=research._fit(frame,FEATURES)
        path=self.root/'chart.txt'; fitted.save_model(str(path))
        conn=sqlite3.connect(':memory:')
        try:
            conn.execute('CREATE TABLE models(id INTEGER,name TEXT,path TEXT,interval TEXT,metrics TEXT)')
            metrics={'calibrator':{'slope':.3,'intercept':0.,'fitted':True}}
            conn.execute('INSERT INTO models VALUES (1,?,?,?,?)',('test',str(path),'1h',json.dumps(metrics)))
            ident=gate.register_chart(conn,1,frame,incumbent=True)
            with store.connect() as ledger:
                row=ledger.execute('SELECT * FROM candidates WHERE id=?',(ident,)).fetchone()
            bundle=autopilot_models.Bundle(row)
            latest=frame.groupby('symbol').tail(1)
            actual,ranges=bundle.predict(latest)
            np.testing.assert_allclose(actual,research.calibrated(fitted.predict(latest[FEATURES]),metrics['calibrator']))
            self.assertEqual(ranges.shape,(3,3))
            self.assertEqual(row['status'],'incumbent')
            self.assertEqual(gate.register_chart(conn,1,frame),ident)
            self.assertNotEqual(Path(row['path'])/'direction.txt',path)
        finally:
            conn.close()

    def test_quotes_reject_stale_future_and_crossed_books(self):
        for quote in ({'bid':1.,'ask':.9,'time':NOW},{'bid':1.,'ask':1.1,'time':NOW+1},
                      {'bid':1.,'ask':1.1,'time':NOW-100_000}):
            with self.assertRaises(ValueError):
                market.record_quote('EURUSD',quote,NOW)
        market.record_quote('EURUSD',{'bid':1.,'ask':1.01,'time':NOW-1000},NOW)
        with store.connect() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM market_quotes').fetchone()[0],1)

    def test_decision_context_cannot_use_a_future_quote_or_change_after_issuance(self):
        frame=fresh_frame(); row=next(frame[frame.symbol=='EURUSD'].tail(1).itertuples())
        market.record_quote('EURUSD',{'bid':100.,'ask':100.01,'time':NOW},NOW+1000)
        with store.connect() as conn:
            self.assertIsNone(market.context(conn,row,'1h',frame,NOW))
            first=market.context(conn,row,'1h',frame,NOW+1000)
            self.assertEqual(first['bid'],100.)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute('UPDATE decision_context SET bid=999')
        market.record_quote('EURUSD',{'bid':200.,'ask':201.,'time':NOW+2000},NOW+2000)
        with store.connect() as conn:
            self.assertEqual(market.context(conn,row,'1h',frame,NOW+2000)['bid'],100.)

    def test_execution_uses_ask_to_buy_bid_to_sell_and_frozen_cost_assumptions(self):
        from test_autopilot import FakeBundle,confirmed_frame
        from app import autopilot_models
        frame=fresh_frame()
        market.record_quote('EURUSD',{'bid':100.,'ask':101.,'time':NOW-1000},NOW)
        with store.connect() as conn, patch.object(autopilot_models,'Bundle',FakeBundle):
            candidate(conn)
            auto.publish(conn,confirmed_frame(conn,frame),'1h',{},NOW)
            f=dict(conn.execute("SELECT * FROM forecasts WHERE symbol='EURUSD'").fetchone())
        market.record_quote('EURUSD',{'bid':100.5,'ask':101.5,'time':NOW+1000},NOW+1000)
        market.record_quote('EURUSD',{'bid':102.,'ask':103.,'time':f['target_end']+1000},f['target_end']+2000)
        with store.connect() as conn:
            market.execution(conn,f,f['target_end']+2000)
            result=conn.execute('SELECT * FROM execution_results WHERE forecast_id=?',(f['id'],)).fetchone()
            self.assertAlmostEqual(result['net_bps'],(102/101.5-1)*10000-market.SLIPPAGE_BPS)
            self.assertLess(result['stress_net_bps'],result['net_bps'])
            self.assertEqual(conn.execute('SELECT quote_ts FROM execution_entries').fetchone()[0],NOW+1000)

    def test_short_entry_waits_until_all_matched_forecasts_are_issued(self):
        from test_autopilot import FakeBundle,confirmed_frame
        from app import autopilot_models
        class DownBundle(FakeBundle):
            def predict(self,frame):
                p,ranges=super().predict(frame)
                return 1-p,ranges
        auto._bundles.clear()
        market.record_quote('EURUSD',{'bid':100.,'ask':101.,'time':NOW-1000},NOW)
        with store.connect() as conn,patch.object(autopilot_models,'Bundle',DownBundle):
            candidate(conn,'down1'); candidate(conn,'down2')
            auto.publish(conn,confirmed_frame(conn,fresh_frame()),'1h',{},NOW,clock=iter([NOW,NOW+2000]).__next__)
            forecasts=[dict(r) for r in conn.execute("SELECT * FROM forecasts WHERE symbol='EURUSD'")]
        market.record_quote('EURUSD',{'bid':100.,'ask':101.,'time':NOW+1000},NOW+1000)
        market.record_quote('EURUSD',{'bid':101.,'ask':102.,'time':NOW+3000},NOW+3000)
        end=forecasts[0]['target_end']
        market.record_quote('EURUSD',{'bid':98.,'ask':99.,'time':end+1000},end+1000)
        with store.connect() as conn:
            for forecast in forecasts:
                market.execution(conn,forecast,end+1000)
            for row in conn.execute('SELECT * FROM execution_results'):
                self.assertAlmostEqual(row['net_bps'],(1-99/101)*10000-market.SLIPPAGE_BPS)
            self.assertEqual({r[0] for r in conn.execute('SELECT quote_ts FROM execution_entries')},{NOW+3000})
        auto._bundles.clear()

    def test_serving_honors_the_same_cost_filter_and_missing_context_waits(self):
        from test_autopilot import FakeBundle,confirmed_frame
        from app import autopilot_models
        auto._bundles.clear()
        market.record_quote('EURUSD',{'bid':100.,'ask':100.01,'time':NOW-1000},NOW)
        with store.connect() as conn,patch.object(autopilot_models,'Bundle',FakeBundle):
            candidate(conn,status='active')
            auto.publish(conn,confirmed_frame(conn,fresh_frame()),'1h',{},NOW)
            store.put(conn,'heartbeat',NOW)
        self.assertTrue(auto.promoted_prediction('EURUSD','1h',now=NOW+1000)['trade_eligible'])
        self.assertFalse(auto.promoted_prediction('GBPUSD','1h',now=NOW+1000)['trade_eligible'])
        with store.connect() as conn:
            forecast=conn.execute("SELECT id FROM forecasts WHERE symbol='EURUSD'").fetchone()[0]
            conn.execute('INSERT INTO cost_forecasts VALUES (?,?,?,?,?)',(forecast,.4,.2,2.,cost_target.POLICY))
        self.assertFalse(auto.promoted_prediction('EURUSD','1h',now=NOW+1000)['trade_eligible'])
        auto._bundles.clear()

    def test_small_moves_remain_negative_examples_for_both_cost_heads(self):
        rows=pd.DataFrame({'symbol':['EURUSD']*5,'next_ret':[-.002,-.00001,0.,.00001,.002]})
        self.assertEqual(cost_target.labels(rows,{'EURUSD':2},1).label.tolist(),[0,0,0,0,1])
        self.assertEqual(cost_target.labels(rows,{'EURUSD':2},-1).label.tolist(),[1,0,0,0,0])
        up,down=cost_target.probabilities(np.array([.9]),np.array([.8]))
        self.assertLessEqual(float(up[0]+down[0]),1.)

    def test_event_revisions_are_only_visible_after_local_receipt(self):
        path=self.root/'calendar.csv'
        row={'value_id':'v1','event_id':'e1','scheduled_utc_ms':NOW-1000,'observed_utc_ms':NOW-500,
             'currency':'USD','event':'Test release','importance':3,'actual':'','forecast':'1.0','previous':'.5','revision':'0'}
        def write():
            with path.open('w',newline='',encoding='utf-8') as f:
                w=csv.DictWriter(f,fieldnames=list(row),delimiter=';'); w.writeheader(); w.writerow(row)
        write(); self.assertEqual(market.ingest_calendar(path,NOW),1)
        self.assertEqual(market.ingest_calendar(path,NOW+1),0)
        row['actual']='2.0'; row['observed_utc_ms']=NOW+100; write()
        self.assertEqual(market.ingest_calendar(path,NOW+200),1)
        with store.connect() as conn:
            self.assertEqual(market.event_context(conn,'GBPUSD',NOW+50)['released'],[])
            self.assertEqual(market.event_context(conn,'GBPUSD',NOW+250)['released'][0]['actual'],2.)
        row['actual']=''; row['observed_utc_ms']=NOW+300; write()
        self.assertEqual(market.ingest_calendar(path,NOW+400),1)
        with store.connect() as conn:
            self.assertEqual(market.event_context(conn,'GBPUSD',NOW+450)['released'],[])


if __name__=='__main__':
    unittest.main()
