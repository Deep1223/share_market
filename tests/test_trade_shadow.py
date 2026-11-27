import json
import sqlite3
import unittest

import pandas as pd

from test_forex_focus import server  # initialize isolated configuration
from app import autopilot_store, trade_filter, trade_shadow


class ShadowEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(autopilot_store.SCHEMA)
        self.source = trade_filter.ms("2026-11-25 10:00")
        self.at = self.source + trade_filter.HOUR
        self.report = {"id": "frozen", "ready_at": self.source, "last_label_end": self.source,
                       "policies": {"range_meta": {"threshold": .45}}}
        self.r = dict(ts=self.source, symbol="EURUSD", available_ts=self.at, close=1.0, chart=.51,
                      long_side=1, p_trade=.46, range_bps=25, p_big=.7, width_bps=30)
        self.conn.execute("INSERT INTO price_receipts VALUES (?,'1h',?,?,?,?)",
                          ("EURUSD", self.source, 1, self.at, self.at))

    def test_frozen_calls_and_future_context(self):
        cal = {"as_of": self.at, "feed":{"state":"current", "at": self.at, "provider_observed_at": self.at},
               "upcoming": [], "released": []}
        self.conn.execute("INSERT INTO decision_context VALUES (?,'1h',?,?,?,?,?,?,?,?,?,?)",
                          ("EURUSD", self.source, self.at+100, self.at, self.at, 1, 1.0001, .5, 1, 0, json.dumps(cal)))
        trade_shadow.record(self.conn, self.report, [self.r], self.at)
        trade_shadow.record(self.conn, self.report, [self.r], self.at+200)
        row, = self.conn.execute("SELECT * FROM trade_filter_calls").fetchall()
        self.assertEqual(row["action"], "WAIT")
        self.assertEqual(json.loads(row["context_json"])["reasons"], ["missing_decision_context"])
        self.assertTrue(trade_shadow.context(self.conn, "EURUSD", self.source, self.at+200)["calendar_current"])
        self.assertFalse(trade_shadow.context(self.conn, "EURUSD", self.source, self.at+200000)["calendar_current"])

    def test_inference_deadline_and_pretraining_guard(self):
        trade_shadow.record(self.conn, self.report, [self.r], self.at+180001)
        trade_shadow.record(self.conn, dict(self.report, ready_at=self.at+1), [self.r], self.at+2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM trade_filter_calls").fetchone()[0], 0)

    def test_purge_labels_at_boundary(self):
        cutoff = trade_filter.ms("2025-01-01")
        rows = pd.DataFrame({"available_ts": [cutoff-7200000, cutoff-3600000], "label_end_ts":[cutoff-3600000,cutoff]})
        self.assertEqual(list(trade_filter.block(rows, "2024-01-01", "2025-01-01").index), [0])

    def test_settlement_requires_exact_target_receipt(self):
        trade_shadow.record(self.conn, self.report, [self.r], self.at)
        end = self.at + trade_filter.HOUR
        self.conn.execute("INSERT INTO price_receipts VALUES ('EURUSD','1h',?,?,?,?)",(self.at, 1.01, end, end+200))
        trade_shadow.settle(self.conn, end+100000)
        row = self.conn.execute("SELECT * FROM trade_filter_calls").fetchone()
        self.assertAlmostEqual(row["outcome"], .01)
        self.assertIsNone(row["net_quote_bps"])
