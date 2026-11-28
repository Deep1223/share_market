"""Failure/recovery, execution, history and calendar tests; no live orders/network."""
import copy
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from datetime import datetime,timedelta
from unittest.mock import patch

from app import auto_execution as execution, auto_calendar as calendar, auto_rules as rules
from app import auto_data_quality as quality, auto_market, auto_model, auto_evaluation
from app import local_backup, recovery, cloud
from app import auto_actions
from tests import test_auto_trader as ledger_tests
from tests.test_auto_claude_review import SERIES, DAY, forced


def ms(text): return int(datetime.fromisoformat(text).timestamp()*1000)
AT=ms('2026-11-20T11:00:00+05:30')


class ExecutionTests(unittest.TestCase):
    def quote(self,**changes):
        return dict(id='nse_cm|1',price=100,bid=99,ask=101,bid_quantity=100,ask_quantity=50,
                    depth_quantity_unit='shares',market_ts=AT,received_at=AT,stale=False,market_open=True,**changes)
    def test_depth_spread_slippage_and_partial_fill(self):
        buy=execution.quote_fill({'lot_size':1},'intraday','buy',self.quote(),20,AT)
        sell=execution.quote_fill({'lot_size':1},'intraday','sell',self.quote(),20,AT)
        self.assertEqual((buy['quantity'],buy['remaining']),(5,15))
        self.assertGreater(buy['price'],101)
        self.assertLess(sell['price'],99)
        self.assertGreater(buy['fee'],0)
    def test_missing_depth_unknown_units_and_crossed_book_wait(self):
        for changes in ({'depth_quantity_unit':'unknown'},{'ask_quantity':0},{'bid':102},{'market_ts':AT-121000}):
            q={**self.quote(),**changes}
            self.assertEqual(execution.quote_fill({},'intraday','buy',q,10,AT)['quantity'],0)
    def test_whole_lots(self):
        q={**self.quote(),'ask_quantity':550}
        fill=execution.quote_fill({'lot_size':20},'options','buy',q,100,AT)
        self.assertEqual(fill['quantity'],40)
    def test_contract_units_convert_only_when_explicit(self):
        q={**self.quote(),'ask_quantity':10,'depth_quantity_unit':'contracts'}
        fill=execution.quote_fill({'lot_size':20},'options','buy',q,100,AT)
        self.assertEqual(fill['quantity'],20)
    def test_custom_fee_components_and_effective_date(self):
        rates={key:0 for key in execution.RATE_FIELDS}
        rates.update(brokerage_flat=20,exchange_bps=1,sebi_bps=.01,stt_sell_bps=2,stamp_buy_bps=.3,gst_pct=18)
        p={'mode':'custom','confirmed':True,'tariffs':{'stock_intraday':rates},'effective_from':'2026-11-01'}
        buy=execution.fee({},'intraday','buy',10000,p,AT)
        self.assertAlmostEqual(buy['total'],20+1+.01+.3+21.01*.18)
        self.assertEqual(buy['mode'],'owner_verified')
        self.assertEqual(execution.fee({},'intraday','buy',10000,p,ms('2026-10-20T11:00:00+05:30'))['mode'],'estimate')
    def test_bad_rate_and_missing_fields_rejected(self):
        for p in ({'slippage_bps':float('nan')},{'depth_participation':2},{'mode':'custom','tariffs':{'stock_intraday':{}}}):
            with self.assertRaises(ValueError): execution.validate_profile(p)
    def test_replay_volume_must_be_known_before_fill(self):
        bar={'volume':1000000,'close_ms':AT+1}
        self.assertEqual(execution.bar_fill({},'intraday','buy',100,100,AT,bar=bar)['quantity'],0)
        bar['close_ms']=AT
        self.assertGreater(execution.bar_fill({},'intraday','buy',100,100,AT,bar=bar)['quantity'],0)


class RulesAndQualityTests(unittest.TestCase):
    def bars(self,count=8):
        start=ms('2026-11-20T09:15:00+05:30')
        return [dict(open_ms=start+i*300000,close_ms=start+(i+1)*300000,open=100,high=101,low=99,close=100,volume=1000) for i in range(count)]
    def test_swing_counts_completed_hours_not_three_calendar_days(self):
        rows=self.bars(6)
        for i,r in enumerate(rows):
            r.update(open_ms=AT+i*3600000,close_ms=AT+(i+1)*3600000)
        self.assertFalse(rules.holding_due(rows,AT,AT+4*3600000,'swing'))
        self.assertTrue(rules.holding_due(rows,AT,AT+5*3600000,'swing'))
        self.assertEqual(rules.exit_index(rows,0,'swing'),5)
        self.assertFalse(rules.holding_due([],AT,AT+10*86400000,'swing'))
    def test_partial_hour_does_not_count(self):
        rows=[{'open_ms':AT,'close_ms':AT+900000}]
        self.assertEqual(rules.completed_holding_bars(rows,AT,AT+900000,'swing'),0)
    def test_small_bonus_boundary_is_detected_from_verified_record(self):
        rows=self.bars(2)
        rows[0].update(open_ms=ms('2026-11-19T15:25:00+05:30'),close_ms=ms('2026-11-19T15:30:00+05:30'))
        r=quality.analyze(rows,'5min',instrument={'corporate_actions':[{'ex_date':'2026-11-20','purpose':'Bonus 1:10'}]})
        self.assertTrue(r['discontinuities'])
    def test_missing_whole_market_session_is_reported(self):
        r=quality.analyze(self.bars(),'5min',from_date='2026-11-19',to_date='2026-11-20',as_of_ms=ms('2026-11-20T16:00:00+05:30'))
        self.assertIn('2026-11-19',r['missing_sessions'])
    def test_gap_and_split_jump_break_sequences(self):
        rows=self.bars();rows.pop(3)
        for r in rows[4:]:
            for k in ('open','high','low','close'):r[k]/=2
        r=quality.analyze(rows,'5min')
        self.assertTrue(r['gaps']);self.assertTrue(r['discontinuities'])
        self.assertGreater(r['bars'][-1]['sequence_id'],0)
    def test_conflicting_duplicate_blocks_history(self):
        rows=self.bars();rows.append({**rows[0],'volume':999})
        self.assertEqual(quality.analyze(rows,'5min')['bars'],[])
    def test_expired_contract_and_forming_bar_excluded(self):
        rows=self.bars()
        self.assertEqual(quality.analyze(rows,'5min',instrument={'expiry':'2026-11-19'})['bars'],[])
        self.assertEqual(len(quality.analyze(rows,'5min',as_of_ms=rows[2]['close_ms'])['bars']),3)
    def test_unverified_adjustment_and_universe_disclosed(self):
        r=quality.analyze(self.bars(),'5min')
        self.assertFalse(r['adjustments_verified']);self.assertFalse(r['point_in_time_universe'])


class CalendarTests(unittest.TestCase):
    def setUp(self):self.db=sqlite3.connect(':memory:')
    def tearDown(self):self.db.close()
    def test_holiday_and_unknown_year(self):
        self.assertFalse(calendar.session('nse_cm',ms('2026-11-24T11:00:00+05:30'))['open'])
        self.assertFalse(calendar.session('nse_cm',ms('2026-01-15T11:00:00+05:30'))['open'])
        self.assertFalse(calendar.session('nse_cm',ms('2027-01-20T11:00:00+05:30'))['verified'])
    def test_ics_timezone_and_cancellation(self):
        body='BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART;TZID=America/New_York:20261120T083000\nSUMMARY:Jobs data\nEND:VEVENT\nEND:VCALENDAR'
        rows=calendar.parse_ics(body)
        self.assertEqual(rows[0]['at'],ms('2026-11-20T19:00:00+05:30'))
    def test_no_future_observation_leakage(self):
        row=calendar.event('Results','2026-11-20','NSE company events','https://www.nseindia.com',['TEST'],'company')
        calendar.save_snapshot(self.db,'NSE company events',[row],AT)
        self.assertEqual(calendar.view(self.db,AT-1)['events'],[])
        self.assertTrue(calendar.gate(calendar.view(self.db,AT),{'symbol':'TEST-EQ'},AT))
    def test_revised_event_snapshot_replaces_previous_asof(self):
        first=calendar.event('Results','2026-11-20','NSE company events','https://www.nseindia.com',['TEST'],'company')
        second=calendar.event('Results','2026-11-23','NSE company events','https://www.nseindia.com',['TEST'],'company')
        calendar.save_snapshot(self.db,'NSE company events',[first],AT-10)
        calendar.save_snapshot(self.db,'NSE company events',[second],AT)
        self.assertEqual(calendar.view(self.db,AT-1)['events'][0]['at'],first['at'])
        self.assertEqual(calendar.view(self.db,AT)['events'][0]['at'],second['at'])
    def test_outage_does_not_mean_event_free(self):
        def fail(url):raise OSError('offline')
        v=calendar.refresh(self.db,AT,fail)
        self.assertFalse(v['complete'])
        self.assertTrue(calendar.gate(v,{'symbol':'TEST'},AT))
    def test_csv_import_not_backdated(self):
        v=calendar.import_calendar(self.db,'title,time,symbols,source_url\nResults,2026-11-20,TEST,https://www.nseindia.com\n','csv',AT)
        self.assertEqual(v['events'][0]['observed_at'],AT)
        self.assertEqual(calendar.view(self.db,AT-1)['events'],[])
    def test_action_history_keeps_first_observation_and_no_hindsight(self):
        payload=json.dumps([{'symbol':'TEST','exDate':'20-Nov-2026','subject':'Bonus 1:10'}]).encode()
        auto_actions.refresh(self.db,'2026-11-01','2026-11-20',AT,lambda _:payload)
        self.assertFalse(auto_actions.known(self.db,'TEST','2026-11-01','2026-11-20',AT-1)['corporate_actions'])
        self.assertEqual(len(auto_actions.known(self.db,'TEST','2026-11-01','2026-11-20',AT)['corporate_actions']),1)


class RecoveryExecutionTests(unittest.TestCase):
    def setUp(self):
        self.fixture=ledger_tests.LedgerTests()
        self.fixture.setUp()
        self.at,self.session=self.fixture.at,self.fixture.session
        self.open,self.quote=self.fixture.open,self.fixture.quote
    def tearDown(self):self.fixture.tearDown()
    def test_partial_exit_persists_remainder_without_double_spend(self):
        p=self.open()[0]
        q=self.quote(price=110,bid_quantity=50)
        engine=__import__('app.auto_trader',fromlist=[''])
        engine.settle_quotes(self.session['id'],{q['id']:q},self.at)
        first=engine.view();self.assertEqual(first['positions'][0]['quantity'],p['quantity']-5)
        engine.settle_quotes(self.session['id'],{q['id']:q},self.at)
        self.assertEqual(engine.view()['session']['cash'],first['session']['cash'])
        q=self.quote(price=110,market_ts=self.at+1000,received_at=self.at+1000)
        engine.settle_quotes(self.session['id'],{q['id']:q},self.at+1000)
        v=engine.view();self.assertFalse(v['positions'])
        self.assertAlmostEqual(v['account']['equity'],10000+sum(t['net'] for t in v['trades']))
    def test_restart_database_reopen_keeps_cash_and_duplicate_guard(self):
        p=self.open()[0]
        engine=__import__('app.auto_trader',fromlist=[''])
        with engine.connect() as conn:
            session=engine.latest(conn)
            self.assertEqual(engine.positions(conn,session['id'])[0]['id'],p['id'])
        self.assertFalse(self.open())
    def test_disconnect_keeps_exit_pending_then_recovers(self):
        self.open();engine=__import__('app.auto_trader',fromlist=[''])
        engine.stop_session()
        engine.settle_quotes(self.session['id'],{},self.at)
        self.assertEqual(len(engine.view()['positions']),1)
        q=self.quote()
        engine.settle_quotes(self.session['id'],{q['id']:q},self.at)
        self.assertFalse(engine.view()['positions'])


class BackupTests(unittest.TestCase):
    def test_auto_database_in_both_backup_lists(self):
        self.assertIn('auto_trader.db',[p.name for p in local_backup.DATABASES])
        self.assertIn('auto_trader.db',cloud.DATABASES)
    def test_wal_snapshot_verified_restore_preserves_holdings_and_pauses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/'auto_trader.db'
            conn=sqlite3.connect(db);conn.execute('PRAGMA journal_mode=WAL')
            conn.executescript('CREATE TABLE auto_sessions(id TEXT,data TEXT); CREATE TABLE auto_positions(id TEXT,data TEXT); CREATE TABLE auto_lease(name TEXT); CREATE TABLE auto_settings(key TEXT,data TEXT);')
            conn.execute('INSERT INTO auto_sessions VALUES(?,?)',('s',json.dumps({'state':'running','cash':7654})))
            conn.execute('INSERT INTO auto_positions VALUES(?,?)',('p',json.dumps({'quantity':12})))
            conn.execute('INSERT INTO auto_settings VALUES(?,?)',('cost_profile','{}'));conn.execute("INSERT INTO auto_lease VALUES('work')");conn.commit()
            snapshot=root/'snapshot';snapshot.mkdir()
            record=local_backup._snapshot(db,snapshot/'auto_trader.db')
            archive=root/'backup.zip'
            with zipfile.ZipFile(archive,'w') as z:
                z.write(snapshot/'auto_trader.db','auto_trader.db');z.writestr('manifest.json',json.dumps({'databases':[record],'artifacts':[]}))
            self.assertTrue(recovery.drill(archive)['ok'])
            dest=root/'restored';self.assertTrue(recovery.restore(archive,dest)['ok'])
            with closing(sqlite3.connect(dest/'auto_trader.db')) as restored:
                state=json.loads(restored.execute('SELECT data FROM auto_sessions').fetchone()[0])
                self.assertEqual(state['cash'],7654);self.assertEqual(state['state'],'stopped')
                self.assertEqual(restored.execute('SELECT COUNT(*) FROM auto_positions').fetchone()[0],1)
                self.assertEqual(restored.execute('SELECT COUNT(*) FROM auto_lease').fetchone()[0],0)
            self.assertEqual(json.loads(conn.execute('SELECT data FROM auto_sessions').fetchone()[0])['state'],'running')
            conn.close()


class ScannerTests(unittest.TestCase):
    def test_full_universe_cursor_resume_and_outage(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(auto_market,'MARKET_DIR',Path(tmp)):
            rows=[dict(id=f'nse_cm|{i}',symbol=f'ZZ{i}',name=f'Unseeded {i}',segment='nse_cm',asset_class='stock',tradable=True) for i in range(121)]
            with patch.object(auto_market,'call',return_value={'ok':True,'instruments':rows,'segments':['nse_cm']}):auto_market.sync_catalog()
            self.assertEqual(len(auto_market.equity_universe()),121)
            calls=[]
            def quotes(ids):
                calls.extend(ids)
                return {'quotes':[{'id':i,'stale':False,'market_open':True} for i in ids]}
            with patch.object(auto_market,'quote_many',side_effect=quotes):
                a=auto_market.scan_equities(max_batches=1);self.assertEqual(a['processed'],50)
                b=auto_market.scan_equities(max_batches=2);self.assertEqual(b['processed'],121)
            self.assertEqual(len(set(calls)),121)
            with patch.object(auto_market,'quote_many',return_value={'quotes':[],'errors':['offline']}):
                c=auto_market.scan_equities(resume=False)
            self.assertEqual(c['processed'],0);self.assertEqual(c['state'],'unavailable')


class EvaluationTests(unittest.TestCase):
    def test_date_range_validation(self):
        self.assertEqual(len(auto_evaluation.dates_between('2026-11-16','2026-11-20')),5)
        for a,b in [('2026-11-20','2026-11-20'),('2026-11-20','2026-11-01')]:
            with self.assertRaises(ValueError):auto_evaluation.dates_between(a,b)
    def test_each_model_cutoff_precedes_its_test_day(self):
        result=auto_evaluation.evaluate(SERIES,['2026-11-19','2026-11-20'])
        for r in result['dates']:
            self.assertEqual(r['training']['cutoff_ms'],auto_model._day(r['date'])[0])
            if 'last_label_ms' in r['training']:self.assertLess(r['training']['last_label_ms'],r['training']['cutoff_ms'])
        self.assertEqual(result['summary']['cash_baseline_net'],0)
    def test_replay_custom_costs_and_volume_do_not_overspend(self):
        result=auto_model.replay(forced(),SERIES,DAY,execution_profile={'slippage_bps':5})
        self.assertGreaterEqual(result['cash'],0)
        self.assertAlmostEqual(result['equity'],result['cash']+sum(p['mark']*p['quantity']*p['price_multiplier'] for p in result['positions']))


if __name__=='__main__':unittest.main()
