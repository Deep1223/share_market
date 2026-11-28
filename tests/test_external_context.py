"""Prospective dollar/yield vintages and sampled-quote context: local receipt time only, never backfilled, fail-safe."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

# Establish the project's scratch environment before importing application modules (see test_autopilot).
from test_autopilot import NOW, fresh_frame

from app import autopilot_store as store, external_context as external, market_evidence as market


def fred_csv(series, rows):
    return "\n".join(["observation_date," + series] + [f"{date},{value}" for date, value in rows]) + "\n"


def fetcher(values):
    def fetch(series, now):
        if series not in values:
            raise OSError("offline")
        return fred_csv(series, values[series])
    return fetch


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patches = [patch.object(store, "DIRECTORY", Path(self.temp.name)),
                        patch.dict(os.environ, {"CANDLECAST_EXTERNAL_CONTEXT": "1"})]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()


class ExternalContextTests(StoreCase):
    def test_values_exist_only_from_local_receipt_and_revisions_are_new_immutable_vintages(self):
        first = {series: [("2026-11-20", "1.0"), ("2026-11-23", "1.5")] for series in external.SERIES.values()}
        self.assertEqual(external.collect(NOW, fetcher(first)), 4)
        self.assertEqual(external.collect(NOW + 1000, fetcher(first)), 0)  # not due: no request at all
        self.assertEqual(external.collect(NOW + 2000, fetcher(first), force=True), 0)  # unchanged value
        revised = {series: [("2026-11-20", "1.0"), ("2026-11-23", "1.7")] for series in external.SERIES.values()}
        self.assertEqual(external.collect(NOW + 3000, fetcher(revised), force=True), 4)
        with store.connect() as conn:
            self.assertIsNone(external.asof(conn, NOW - 1)["values"]["yield_10y"])  # nothing before receipt
            self.assertEqual(external.asof(conn, NOW + 10)["values"]["yield_10y"], 1.5)
            later = external.asof(conn, NOW + 3000)
            self.assertEqual(later["values"]["yield_10y"], 1.7)
            self.assertFalse(later["ready_for_model"])  # one observation date is far from 252 days
            self.assertEqual(later["point_in_time_days"]["yield_10y"], 1)
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("UPDATE external_vintages SET value=9")
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("DELETE FROM external_vintages")

    def test_missing_marker_falls_back_and_bad_numbers_are_errors(self):
        values = {"DGS10": [("2026-11-20", "4.1"), ("2026-11-23", ".")], "DGS2": [("2026-11-23", "inf")]}
        self.assertEqual(external.collect(NOW, fetcher(values)), 1)
        with store.connect() as conn:
            row = conn.execute("SELECT observation_date,value FROM external_vintages").fetchone()
            self.assertEqual(tuple(row), ("2026-11-20", 4.1))
            feed = store.get(conn, "external_feed")
            self.assertEqual(feed["state"], "partial")
            self.assertEqual(len(feed["errors"]), 3)
            self.assertEqual(store.get(conn, "external_next_due"), NOW + external.EVERY)

    def test_offline_feed_retries_in_fifteen_minutes_and_switch_off_makes_no_request(self):
        self.assertEqual(external.collect(NOW, fetcher({})), 0)
        with store.connect() as conn:
            self.assertEqual(store.get(conn, "external_feed")["state"], "error")
            self.assertEqual(store.get(conn, "external_next_due"), NOW + 15 * 60_000)
        fetch = Mock()
        with patch.dict(os.environ, {"CANDLECAST_EXTERNAL_CONTEXT": "0"}):
            self.assertEqual(external.collect(NOW + 3_600_000, fetch, force=True), 0)
        fetch.assert_not_called()
        with store.connect() as conn:
            self.assertEqual(store.get(conn, "external_feed")["state"], "disabled")


class MarketContextTests(StoreCase):
    def test_sampled_quotes_count_only_after_their_receipt(self):
        market.record_quote("EURUSD", {"bid": 1.1, "ask": 1.1002, "time": NOW - 120_000}, NOW - 119_000)
        market.record_quote("EURUSD", {"bid": 1.1001, "ask": 1.1003, "time": NOW - 30_000}, NOW - 29_000)
        market.record_quote("EURUSD", {"bid": 1.2, "ask": 1.3, "time": NOW + 5_000}, NOW + 6_000)
        with store.connect() as conn:
            context = market.microstructure_context(conn, "EURUSD", NOW)
            self.assertEqual(context["state"], "current")
            self.assertEqual(context["source"], "sampled_quotes_not_tick_tape")
            self.assertEqual((context["quote_count_15m"], context["quote_count_1m"]), (2, 1))
            self.assertEqual(context["last_quote_ts"], NOW - 30_000)
            self.assertAlmostEqual(context["spread_bps"], (1.1003 / 1.1001 - 1) * 10000)
            self.assertEqual(market.microstructure_context(conn, "GBPUSD", NOW)["state"], "missing")
            self.assertEqual(market.microstructure_context(conn, "EURUSD", NOW + 10 * 60_000)["state"], "stale")

    def test_calendar_features_use_only_released_actuals(self):
        features = market.calendar_features({
            "as_of": NOW,
            "upcoming": [{"scheduled_at": NOW + 30 * 60_000, "importance": 3},
                         {"scheduled_at": NOW + 10 * 60_000, "importance": 1}],
            "released": [{"actual": 2., "forecast": 1., "previous": .5},
                         {"actual": None, "forecast": 1., "previous": 1.}]})
        self.assertEqual(features["minutes_to_high_impact"], 30)
        self.assertEqual((features["recent_release_count"], features["recent_surprise_count"]), (2, 1))
        self.assertAlmostEqual(features["recent_surprise_mean"], 1.)

    def test_a_collector_failure_never_stops_the_decision_record(self):
        frame = fresh_frame()
        row = next(frame[frame.symbol == "EURUSD"].tail(1).itertuples())
        market.record_quote("EURUSD", {"bid": 1.1, "ask": 1.1002, "time": NOW - 1000}, NOW)
        with store.connect() as conn, patch.object(market, "microstructure_context", side_effect=RuntimeError("boom")), \
                patch.object(external, "asof", return_value={"value": float("nan")}):
            saved = market.context(conn, row, "1h", frame, NOW)
            self.assertIsNotNone(saved)
            stored = json.loads(saved["calendar"])
            self.assertEqual(stored["microstructure"]["state"], "error")
            self.assertIsNone(stored["external"]["value"])  # NaN is stored as null, never as invalid JSON
            self.assertIn("features", stored)
            status = market.status(conn)
            self.assertEqual(status["microstructure"]["EURUSD"]["state"], "error")


if __name__ == "__main__":
    unittest.main()
