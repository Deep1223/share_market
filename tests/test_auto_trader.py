"""Money invariants and lifecycle checks using isolated data, never broker orders."""
import math
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

_scratch = tempfile.TemporaryDirectory(prefix="auto-paper-tests-")
os.environ.setdefault("CANDLECAST_MARKET_DIR", _scratch.name)
os.environ.setdefault("CANDLECAST_MODELS_DIR", str(Path(_scratch.name) / "models"))
os.environ.setdefault("CANDLECAST_PREVIEW", "1")
from app import auto_trader as engine, auto_market, auto_model


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=_scratch.name)
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(engine, "MARKET_DIR", Path(self.temp.name)))
        self.stack.enter_context(patch.object(auto_market, "MARKET_DIR", Path(self.temp.name)))
        self.stack.enter_context(patch.object(auto_market, "catalog_status", return_value={"count": 1, "ok": True, "counts": {"stock": 1}}))
        self.stack.enter_context(patch.object(engine, "launch", return_value=True))
        self.stack.enter_context(patch.object(engine, "monitor_positions"))
        self.stack.enter_context(patch.object(engine.auto_actions,"refresh",return_value={"state":"available"}))
        self.at = int(datetime(2026, 11, 20, 11, 0, tzinfo=engine.IST).timestamp() * 1000)
        self.stack.enter_context(patch.object(engine, "now_ms", return_value=self.at))
        engine.save_cost_profile({"slippage_bps":0})
        self.session = engine.start_session(10000, ["intraday"], False)["session"]

    def tearDown(self):
        self.stack.close()
        self.temp.cleanup()

    def candidate(self, ident="nse_cm|1", **kw):
        return {"id": ident, "name": "Test stock", "symbol": "TEST", "strategy": "intraday", "price": 100.,
                "probability": .8, "threshold": .6, "volatility": .005, "source_close_ms": self.at - 60_000,
                "price_multiplier": 1., "lot_size": 1, "reason": "Fixture only", **kw}

    def quote(self, ident="nse_cm|1", **kw):
        price=kw.get("price",100.)
        return {"id": ident, "price": price, "bid":price,"ask":price,"bid_quantity":100000,"ask_quantity":100000,
                "depth_quantity_unit":"shares", "market_ts": self.at, "received_at": self.at, "stale": False, "market_open": True, **kw}

    def open(self, candidates=None):
        candidates = candidates or [self.candidate()]
        return engine.open_candidates(self.session["id"], candidates, {c["id"]: self.quote(c["id"]) for c in candidates}, self.at)[0]

    def test_cash_costs_and_equity_reconcile(self):
        p = self.open()[0]
        v = engine.view()
        self.assertAlmostEqual(v["session"]["cash"] + p["allocated"] + p["entry_cost"], 10000)
        self.assertAlmostEqual(v["account"]["net"], -p["allocated"] * .002)
        q = self.quote(price=110)
        engine.settle_quotes(self.session["id"], {q["id"]: q}, self.at)
        v = engine.view()
        self.assertEqual(len(v["positions"]), 0)
        self.assertEqual(len(v["trades"]), 1)
        self.assertAlmostEqual(v["account"]["equity"], 10000 + v["trades"][0]["net"])
        self.assertAlmostEqual(v["account"]["net"], v["account"]["realized"])

    def test_stale_or_closed_quotes_cannot_enter_or_exit(self):
        c = self.candidate()
        for q in [self.quote(stale=True), self.quote(market_open=False), self.quote(market_ts=self.at-121_000)]:
            self.assertFalse(engine.open_candidates(self.session["id"], [c], {c["id"]: q}, self.at)[0])
        self.open()
        engine.settle_quotes(self.session["id"], {c["id"]: self.quote(price=10, stale=True)}, self.at)
        self.assertEqual(len(engine.view()["positions"]), 1)

    def test_stop_during_review_blocks_later_entry(self):
        engine.stop_session()
        self.assertFalse(self.open())

    def test_stopped_positions_cannot_be_reset(self):
        self.open()
        engine.stop_session()
        with self.assertRaises(ValueError):
            engine.start_session(20000, ["swing"], False)
        q = self.quote()
        engine.settle_quotes(self.session["id"], {q["id"]: q}, self.at)
        new = engine.start_session(20000, ["swing"], False)
        self.assertNotEqual(new["session"]["id"], self.session["id"])
        with engine.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM auto_trades").fetchone()[0], 1)

    def test_concurrent_requests_cannot_duplicate_fills(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.open(), range(4)))
        self.assertEqual(sum(len(r) for r in results), 1)
        p = engine.view()["positions"][0]
        q = self.quote(price=110)
        engine.settle_quotes(self.session["id"], {q["id"]: q}, self.at)
        self.assertFalse(self.open(), "Same candle must not reopen after closing")

    def test_whole_lots_reserve_and_shared_risk(self):
        self.open([self.candidate(f"nse_cm|{n}") for n in range(1,9)])
        v = engine.view()
        self.assertLessEqual(len(v["positions"]), 4)
        self.assertGreaterEqual(v["session"]["cash"], 2000)
        self.assertLessEqual(sum(p["planned_stop_risk"] for p in v["positions"]), 100)
        self.open([self.candidate("nse_cm|9")])
        self.assertLessEqual(sum(p["planned_stop_risk"] for p in engine.view()["positions"]), 100)

    def test_unknown_units_and_unaffordable_lots_wait(self):
        self.assertFalse(self.open([self.candidate(price_multiplier=None)]))
        self.assertFalse(self.open([self.candidate(lot_size=10000)]))

    def test_gap_losses_can_exceed_stop_and_daily_stop_persists(self):
        p = self.open()[0]
        engine.settle_quotes(self.session["id"], {p["instrument_id"]: self.quote(price=20)}, self.at)
        self.assertTrue(engine.view()["session"]["daily_stopped"])
        self.assertFalse(self.open([self.candidate("nse_cm|2")]))
        self.assertLess(engine.view()["trades"][0]["net"], -200)

    def test_invalid_capital(self):
        for amount in [True, float('nan'), float('inf'), 0, -1, 1e9]:
            with self.assertRaises(ValueError): engine.validate_capital(amount)

    def test_price_move_during_review_rejected(self):
        c = self.candidate()
        result = engine.open_candidates(self.session["id"], [c], {c["id"]: self.quote(price=103)}, self.at)
        self.assertFalse(result[0])
        self.assertIn("moved", result[1][0]["reason"])

    def test_legacy_partial_cache_is_retried(self):
        with auto_market.connect() as conn:
            auto_market._put(conn,'history:nse_cm|1:5min',{'ok':True,'errors':['A later chunk failed'],
                'from_date':'2026-10-01','to_date':'2026-11-20','at':self.at})
        with patch.object(auto_market,'history',return_value={'ok':False,'errors':['Still unavailable']} ) as fetch:
            engine.get_series('intraday','2026-11-20',[{'id':'nse_cm|1','symbol':'TEST'}])
            self.assertEqual(fetch.call_count,1)


if __name__ == "__main__":
    unittest.main()
