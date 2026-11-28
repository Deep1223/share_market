"""Paper-only practice: conservative fills, low-capital refusals, truthful results and broker isolation."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

_scratch = tempfile.TemporaryDirectory(prefix="candlecast-practice-")
os.environ.setdefault("CANDLECAST_MARKET_DIR", _scratch.name)
os.environ.setdefault("CANDLECAST_MODELS_DIR", str(Path(_scratch.name) / "models"))
os.environ.setdefault("CANDLECAST_PREVIEW", "1")

from app import db, memory_db, paper  # noqa: E402
from app.days import IST  # noqa: E402


class PracticeTests(unittest.TestCase):
    NOW = datetime(2026, 11, 20, 11, 5, tzinfo=IST)

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(dir=_scratch.name)
        self.path = str(Path(self.scratch.name) / "practice.db")
        self.app = self.connect()
        ts = int((self.NOW - timedelta(minutes=5)).timestamp() * 1000)
        for symbol, price in (("EURUSD", 1.1), ("GBPUSD", 1.3), ("XAUUSD", 3500)):
            self.app.execute("INSERT INTO candles VALUES (?, '15m', ?, ?, ?, ?, ?, 0)",
                             (symbol, ts, price, price, price, price))
        self.app.commit()
        self.s = paper.settings(self.app)
        self.patches = ExitStack()
        self.patches.enter_context(patch.object(paper, "say"))
        self.patches.enter_context(patch.object(paper, "_moves", return_value={"EURUSD": .003, "GBPUSD": .003, "XAUUSD": .01}))
        self.patches.enter_context(patch.object(paper, "_correlations", return_value={}))
        self.patches.enter_context(patch.object(paper, "connect_app", side_effect=self.connect))

    def connect(self):
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.executescript(db.SCHEMA)
        return conn

    def tearDown(self):
        self.patches.close()
        self.app.close()
        self.scratch.cleanup()

    def funded(self):
        s = {**self.s, "start_balance": 100_000}
        paper._store(self.app, s)
        return s

    def test_new_account_starts_with_one_thousand_virtual_rupees_and_auto_off(self):
        self.assertEqual(paper.account(self.app)["equity"], 1000)
        self.assertFalse(self.s["auto"])
        self.assertEqual(paper._performance([], 1000, []), {
            "days": [], "strategies": [], "losing_days": 0, "worst_day": 0, "worst_trade": 0,
            "max_drawdown": 0, "max_drawdown_pct": 0, "execution_impact": 0, "impact_trades": 0, "curve": []})

    def test_minimum_lot_does_not_fit_small_account_and_does_not_create_trade(self):
        for symbol in paper.TICKERS:
            result = paper._setup(self.app, self.s, symbol, self.NOW, .75, "2026-11-20")
            self.assertFalse(result["ready"])
            self.assertTrue("lot" in result["reason"].lower())
        self.assertEqual(paper._open_trades(self.app), [])

    def test_both_sides_pay_spread_slippage_and_fees_exactly_once(self):
        s = self.funded()
        for side in (1, -1):
            paper._open(self.app, s, "EURUSD", side, 1, "manual", self.NOW)
            trade = paper._open_trades(self.app)[0]
            expected_offset = .0001 + 1.1 * 2 / 10_000
            self.assertAlmostEqual(trade["open_price"], 1.1 + side * expected_offset)
            # Changing today's assumption must not rewrite the trade's saved execution model.
            paper.save_settings({"slippage_bps": 90})
            pnl = paper._close(self.app, trade, "manual", self.NOW, 1.1)
            closed = paper._closed(self.app)[-1]
            self.assertAlmostEqual(closed["close_price"], 1.1 - side * expected_offset)
            total_cost = closed["open_charges"] + closed["close_charges"] + closed["open_impact"] + closed["close_impact"]
            self.assertAlmostEqual(pnl, -total_cost)
            self.assertAlmostEqual(total_cost, paper.round_trip_cost("EURUSD", 1.1, 92.5, 2))

    def test_missing_weak_old_and_unfixed_signals_all_wait(self):
        s = self.funded()
        for probability, day in ((None, None), (.52, "2026-11-20"), (.75, "2026-11-19"), (float("nan"), "2026-11-20")):
            self.assertFalse(paper._setup(self.app, s, "EURUSD", self.NOW, probability, day)["ready"])
        with patch.object(paper, "_price", return_value=1.1):
            before = self.NOW.replace(hour=10)
            self.assertIn("Wait", paper._setup(self.app, s, "EURUSD", before, .75, "2026-11-20")["reason"])

    def test_cost_filter_can_reject_a_strong_signal(self):
        s = {**self.funded(), "slippage_bps": 100}
        result = paper._setup(self.app, s, "EURUSD", self.NOW, .8, "2026-11-20")
        self.assertFalse(result["ready"])
        self.assertIn("costs", result["reason"])

    def test_stale_future_invalid_prices_and_closed_sessions_never_get_a_setup(self):
        s = self.funded()
        for at in (self.NOW + timedelta(hours=1), self.NOW - timedelta(minutes=10), self.NOW + timedelta(days=1)):
            self.assertFalse(paper._setup(self.app, s, "EURUSD", at, .75, "2026-11-20")["ready"])
        self.app.execute("UPDATE candles SET close = 0 WHERE symbol='EURUSD'")
        self.assertFalse(paper._setup(self.app, s, "EURUSD", self.NOW, .75, "2026-11-20")["ready"])

    def test_valid_setup_and_open_use_the_same_lot_and_risk_checks(self):
        s = self.funded()
        decision = paper._setup(self.app, s, "EURUSD", self.NOW, .75, "2026-11-20")
        self.assertTrue(decision["ready"])
        self.assertEqual((decision["side"], decision["lots"]), ("buy", 1))
        paper._open(self.app, s, "EURUSD", 1, decision["lots"], "manual", self.NOW)
        self.assertFalse(paper._setup(self.app, s, "EURUSD", self.NOW, .75, "2026-11-20")["ready"])
        self.assertLessEqual(paper._at_stop(paper._open_trades(self.app)[0]), 1000)

    def test_missing_stop_history_does_not_disable_risk_rules(self):
        with patch.object(paper, "_moves", return_value={}):
            with self.assertRaisesRegex(paper.PaperError, "history"):
                paper._open(self.app, self.funded(), "EURUSD", 1, 1, "manual", self.NOW)

    def test_loss_limit_is_checked_at_entry_without_waiting_for_worker(self):
        s = self.funded()
        paper._open(self.app, s, "GBPUSD", 1, 1, "manual", self.NOW)
        self.app.execute("DELETE FROM paper_days")
        self.app.execute("INSERT INTO paper_days (day, start_equity) VALUES ('2026-11-20', 110000)")
        with self.assertRaisesRegex(paper.PaperError, "loss limit"):
            paper._open(self.app, s, "EURUSD", 1, 1, "manual", self.NOW)

    def test_existing_capital_is_preserved_and_cannot_be_rewritten(self):
        paper._open(self.app, self.funded(), "EURUSD", 1, 1, "manual", self.NOW)
        with self.assertRaisesRegex(paper.PaperError, "fixed"):
            paper.save_settings({"start_balance": 1000})
        self.app.execute("DELETE FROM meta WHERE key='paper'")
        self.app.commit()
        self.assertEqual(paper.settings(self.app)["start_balance"], 100_000)

    def test_starting_capital_change_clears_only_empty_day_baselines(self):
        paper._today(self.app, self.NOW)
        paper.save_settings({"start_balance": 2000})
        self.assertEqual(self.app.execute("SELECT COUNT(*) FROM paper_days").fetchone()[0], 0)
        self.assertEqual(paper.account(self.app)["equity"], 2000)

    def test_untouched_legacy_day_does_not_create_a_fake_ninety_nine_thousand_loss(self):
        self.app.execute("INSERT INTO paper_days (day, start_equity) VALUES ('2026-11-20', 100000)")
        self.assertEqual(paper._today(self.app, self.NOW)["start_equity"], 1000)

    def test_manual_api_path_cannot_bypass_missing_signal(self):
        def memory():
            conn = sqlite3.connect(":memory:")
            conn.executescript(memory_db.SCHEMA)
            return conn
        self.funded()
        with patch.object(paper, "connect_memory", side_effect=memory), patch.object(paper, "_refresh"), \
             patch.object(paper, "datetime", wraps=datetime) as clock:
            clock.now.return_value = self.NOW
            with self.assertRaisesRegex(paper.PaperError, "No current final signal"):
                paper.place("EURUSD", "buy", 1)
        self.assertEqual(paper._open_trades(self.app), [])

    def test_pause_route_never_contacts_broker(self):
        from app import server
        with patch.object(paper, "pause") as pause, patch.object(paper, "view", return_value={"paper": True}), \
             patch.object(server.broker, "connection") as connection, patch.object(server.broker, "flatten") as flatten:
            self.assertEqual(server.paper_pause(server.SwitchIn(on=True)), {"paper": True})
            pause.assert_called_once_with(True)
            connection.assert_not_called()
            flatten.assert_not_called()

    def test_paper_pause_cannot_trigger_the_broker_workers_global_kill(self):
        with patch.object(paper, "_refresh"):
            paused = paper.pause(True)
        self.assertTrue(paused["paused"])
        self.assertFalse(paused["kill"])
        self.assertFalse(paper.settings(self.app)["kill"])
        with self.assertRaisesRegex(paper.PaperError, "paused"):
            paper._entry_plan(self.app, paused, "EURUSD", 1, 1, self.NOW)


class PerformanceTests(unittest.TestCase):
    def trade(self, pnl, at, mode="manual", impact=1):
        return {"pnl": pnl, "closed_at": at, "mode": mode, "open_charges": 2, "close_charges": 3,
                "open_impact": impact, "close_impact": impact}

    def test_daily_results_use_ist_net_results_and_peak_drawdown(self):
        trades = [self.trade(50, "2026-11-19T18:00:00Z"), self.trade(-80, "2026-11-19T19:00:00Z", "auto"),
                  self.trade(10, "2026-11-20T10:00:00Z", impact=None)]
        result = paper._performance(trades, 1000, ["2026-11-21"])
        self.assertEqual([(d["day"], d["net"]) for d in result["days"]],
                         [("2026-11-21", 0), ("2026-11-20", -70), ("2026-11-19", 50)])
        self.assertEqual((result["losing_days"], result["worst_day"], result["worst_trade"]), (1, -70, -80))
        self.assertEqual(result["max_drawdown"], 80)
        self.assertAlmostEqual(result["max_drawdown_pct"], 80 / 1050 * 100)
        self.assertEqual(result["curve"][-1]["equity"], 980)
        self.assertEqual((result["impact_trades"], result["execution_impact"]), (2, 4))
        self.assertEqual({r["mode"]: r["net"] for r in result["strategies"]}, {"manual": 60, "auto": -80})

    def test_long_history_curve_includes_first_trades(self):
        trades = [self.trade(1, "2026-11-20T10:00:00Z") for _ in range(305)]
        result = paper._performance(trades, 1000, [])
        self.assertEqual(result["curve"][-1]["equity"], 1305)
        self.assertEqual(result["worst_trade"], 0)

    def test_legacy_migration_keeps_unknown_costs_and_is_repeatable(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE paper_trades (id INTEGER, pnl REAL)")
        conn.execute("INSERT INTO paper_trades VALUES (1, 17)")
        db.migrate_paper(conn)
        db.migrate_paper(conn)
        self.assertEqual(conn.execute("SELECT pnl, slippage_bps, open_impact, close_impact FROM paper_trades").fetchone(),
                         (17, 0, None, None))


if __name__ == "__main__":
    unittest.main()
