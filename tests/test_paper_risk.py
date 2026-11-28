"""Paper Trading's risk rules: the 1% position size, the shared budget of correlated pairs, the Monte Carlo check."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime
from unittest.mock import patch

_scratch = tempfile.TemporaryDirectory(prefix="candlecast-risk-")
os.environ.setdefault("CANDLECAST_MARKET_DIR", _scratch.name)
os.environ.setdefault("CANDLECAST_MODELS_DIR", os.path.join(_scratch.name, "models"))
os.environ.setdefault("CANDLECAST_PREVIEW", "1")

from app import db, paper  # noqa: E402
from app.days import IST  # noqa: E402

MOVES = {"EURUSD": 0.003, "GBPUSD": 0.003, "XAUUSD": 0.01}
TOGETHER = {frozenset(("EURUSD", "GBPUSD")): 0.85}


class RiskTests(unittest.TestCase):
    NOW = datetime(2026, 11, 20, 11, 5, tzinfo=IST)  # a Friday, NSE and MCX open

    def setUp(self):
        self.app = sqlite3.connect(":memory:", check_same_thread=False)
        self.app.executescript(db.SCHEMA)
        ts = int(self.NOW.timestamp() * 1000) - 5 * 60_000
        for symbol, price in (("EURUSD", 1.1), ("GBPUSD", 1.3), ("XAUUSD", 3500.0)):
            self.app.execute("INSERT INTO candles VALUES (?, '15m', ?, ?, ?, ?, ?, 0)", (symbol, ts, price, price, price, price))
        self.app.commit()
        self.s = paper.settings(self.app)
        self.s["start_balance"] = 100_000  # these sizing scenarios intentionally use a larger virtual account
        paper._store(self.app, self.s)
        self.patches = ExitStack()
        self.patches.enter_context(patch.object(paper, "say"))
        self.patches.enter_context(patch.object(paper, "_moves", return_value=MOVES))
        self.corr = self.patches.enter_context(patch.object(paper, "_correlations", return_value={}))

    def tearDown(self):
        self.patches.close()
        self.app.close()

    def lot_risk(self, symbol: str, price: float, contract: str | None = None) -> float:
        fill = price + paper.half_spread(contract or symbol, 92.5)
        return fill * 2 * MOVES[symbol] * paper.per_point(contract or symbol, 92.5)

    def test_a_manual_order_may_not_risk_more_than_one_percent(self):
        self.assertLess(self.lot_risk("EURUSD", 1.1), 1000)       # 1 lot: about ₹611 at the stop
        self.assertGreater(2 * self.lot_risk("EURUSD", 1.1), 1000)
        with self.assertRaises(paper.PaperError) as e:
            paper._open(self.app, self.s, "EURUSD", 1, 2, "manual", self.NOW)
        self.assertIn("Risk rule", str(e.exception))
        self.assertIn("At most 1 lot", str(e.exception))
        paper._open(self.app, self.s, "EURUSD", 1, 1, "manual", self.NOW)

    def test_auto_sizes_by_risk_up_to_the_most_lots(self):
        gold = self.lot_risk("XAUUSD", 3500.0, "GOLDPETAL")       # about ₹221: four lots fit in ₹1,000
        self.assertEqual(int(1000 // gold), 4)
        paper._open(self.app, {**self.s, "max_lots": 10}, "XAUUSD", 1, None, "auto", self.NOW)
        self.assertEqual(paper._open_trades(self.app)[0]["lots"], 4)
        paper._open(self.app, {**self.s, "max_lots": 10, "risk_pct": 0, "lots": 1}, "EURUSD", 1, None, "auto", self.NOW)
        self.assertEqual(paper._open_trades(self.app)[1]["lots"], 1)  # risk rule off: the lots setting

    def test_correlated_pairs_the_same_way_share_one_budget(self):
        self.corr.return_value = TOGETHER
        paper._open(self.app, self.s, "EURUSD", 1, 1, "manual", self.NOW)
        with self.assertRaises(paper.PaperError) as e:                 # 2 x ₹722 > ₹1,500 - ₹611
            paper._open(self.app, self.s, "GBPUSD", 1, 2, "manual", self.NOW)
        self.assertIn("EURUSD (+0.85)", str(e.exception))
        self.assertIn("At most 1 lot", str(e.exception))
        paper._open(self.app, self.s, "GBPUSD", 1, 1, "manual", self.NOW)  # ₹722 fits in the ₹889 left
        room, why = paper._risk_room(self.app, self.s, "GBPUSD", -1, "GBPUSD", 1.3, 1.3 * (1 + 2 * 0.003))
        self.assertEqual(room, 1)  # the opposite way is a hedge, not the same bet: its own ₹1,000
        self.assertNotIn("EURUSD", why)

    def test_a_negative_correlation_makes_the_opposite_side_the_same_bet(self):
        self.corr.return_value = {frozenset(("EURUSD", "GBPUSD")): -0.9}
        paper._open(self.app, self.s, "EURUSD", 1, 1, "manual", self.NOW)
        room, why = paper._risk_room(self.app, self.s, "GBPUSD", -1, "GBPUSD", 1.3, 1.3 * (1 + 2 * 0.003))
        self.assertIn("EURUSD (-0.90)", why)
        self.assertEqual(room, 1)
        room, why = paper._risk_room(self.app, self.s, "GBPUSD", 1, "GBPUSD", 1.3, 1.3 * (1 - 2 * 0.003))
        self.assertNotIn("EURUSD", why)

    def test_no_stop_loss_means_no_risk_sizing(self):
        self.assertEqual(paper._risk_room(self.app, self.s, "EURUSD", 1, "EURUSD", 1.1, None), (None, ""))

    def test_monte_carlo_risk_of_a_fall(self):
        self.assertIsNone(paper._ruin([100.0] * 29, 100_000))
        self.assertEqual(paper._ruin([500.0] * 40, 100_000), 0.0)
        self.assertEqual(paper._ruin([-500.0] * 40, 100_000), 100.0)  # 250 x ₹500 = ₹125,000 lost
        mixed = paper._ruin([900.0, -1000.0] * 20, 100_000)
        self.assertTrue(0 <= mixed < 100)

    def test_risk_settings_are_checked(self):
        path = os.path.join(_scratch.name, "risk-settings.db")

        def connect():
            conn = sqlite3.connect(path)
            conn.executescript(db.SCHEMA)
            return conn

        with patch.object(paper, "connect_app", side_effect=connect):
            for bad in ({"risk_pct": 6}, {"corr_limit": 1.5}):
                with self.subTest(bad=bad), self.assertRaises(paper.PaperError):
                    paper.save_settings(bad)
            self.assertEqual(paper.save_settings({"risk_pct": "0.5", "corr_limit": 0})["risk_pct"], 0.5)


if __name__ == "__main__":
    unittest.main()
