r"""Regression tests for the defects found by the prediction diagnosis (docs/prediction-diagnosis.md).

Each test names the concrete failure it guards against; every one failed on the code before 2026-11-24.
Run: .venv\Scripts\python -m unittest tests.test_prediction_integrity -v
"""
import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

# Establish the project's scratch environment before importing application config, regardless of discovery order.
from test_forex_focus import app_db, memory, request, server

from app import db, prediction_integrity as integrity, scorekeeper, train

M15 = 15 * 60_000
H1 = 60 * 60_000


def ms(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp() * 1000)


CALIBRATOR = {"slope": 0.25, "intercept": 0.0, "fitted": True}


class Fixture:
    """A scratch app DB with one pair's candles, an active model (mocked booster) and a fixed clock."""

    def __init__(self, stack: ExitStack, interval: str, times: list[int], now: int, raw_p: float = 0.62,
                 calibrator: dict | None = CALIBRATOR, symbol: str = "EURUSD"):
        folder = stack.enter_context(tempfile.TemporaryDirectory(prefix="candlecast-integrity-", ignore_cleanup_errors=True))
        self.path = os.path.join(folder, "trading.db")
        self.conn = sqlite3.connect(self.path)
        self.conn.executescript(db.SCHEMA)
        for i, ts in enumerate(times):
            price = 1.10 + 0.001 * np.sin(i)
            self.conn.execute("INSERT INTO candles VALUES (?, ?, ?, ?, ?, ?, ?, 100)",
                              (symbol, interval, ts, price, price + .0005, price - .0005, price))
        metrics = {"calibrator": calibrator} if calibrator else {}
        self.conn.execute("INSERT INTO models (id, name, interval, path, market, active, metrics) "
                          "VALUES (7, 'test-model', ?, 'unused', 'forex', 1, ?)", (interval, json.dumps(metrics)))
        self.conn.commit()
        self.booster = MagicMock()
        self.booster.predict.return_value = [raw_p]
        self.conn.close()
        stack.enter_context(patch.object(server, "connect", side_effect=lambda: sqlite3.connect(self.path)))
        stack.enter_context(patch.object(server, "load_booster", return_value=self.booster))
        stack.enter_context(patch.object(integrity, "now_ms", return_value=now))
        stack.enter_context(patch.object(server.autopilot, "promoted_prediction", return_value=None))
        stack.enter_context(patch.object(server, "_last_refresh", {}))

    def rows(self):
        conn = sqlite3.connect(self.path)
        try:
            return conn.execute("SELECT ts, source_ts, timing, prob_up, prob_raw, calibrated, origin FROM predictions "
                                "ORDER BY id").fetchall()
        finally:
            conn.close()


def predict(minutes: int, last_client_ts: int, symbol: str = "EURUSD"):
    return asyncio.run(request("POST", "/api/predict", {"symbol": symbol, "market": "forex", "minutes": minutes,
                                                        "candles": [{"time": last_client_ts}]}))


class SourceAndTargetTests(unittest.TestCase):
    def test_a_forming_candle_is_never_the_source(self):
        # Before: the browser sent the newest stored 15m candle (still forming at 08:28:46, like predictions 1-3 of
        # 2026-11-23) and the server predicted on its half-built OHLC.
        times = [ms("2026-11-23T05:00") + i * M15 for i in range(14)]  # newest starts 08:15, forming until 08:30
        now = ms("2026-11-23T08:28:46")
        with ExitStack() as stack:
            f = Fixture(stack, "15m", times, now)
            status, result = predict(15, times[-1])
            self.assertEqual(status, 200)
            self.assertEqual(result["source_ts"], times[-2])  # 08:00, closed at 08:15
            self.assertEqual(result["target_ts"], times[-1])  # the candle forming now
            self.assertEqual(result["timing"], "late")  # 13 minutes after 08:15: shown, never scored
            self.assertEqual(f.rows()[0][:3], (times[-1], times[-2], "late"))

    def test_a_call_whose_target_already_closed_is_not_made(self):
        # Before: stale stored candles got a "next candle" call for a candle that had closed 22 minutes earlier
        # (prediction 41, EURUSD 16:45 issued 17:07:38, browser dropping the stored 16:45 as "forming"), and it was
        # scored as a forecast.
        times = [ms("2026-11-23T12:00") + i * M15 for i in range(20)]  # newest 16:45, stored at 16:50
        now = ms("2026-11-23T17:07:38")
        with ExitStack() as stack:
            f = Fixture(stack, "15m", times, now)
            server._last_refresh[("EURUSD", "15m")] = ms("2026-11-23T16:50") / 1000
            status, result = predict(15, times[-2])
            self.assertEqual(status, 200)
            self.assertIn(result["state"], {"waiting", "stale"})
            self.assertNotIn("direction", result)
            self.assertEqual(f.rows(), [])
        # The rule itself: issued after the target closed is "expired"; issued before the source closed "forming".
        self.assertEqual(integrity.timing(times[-3], "15m", now), "expired")
        self.assertEqual(integrity.timing(times[-1], "15m", times[-1] + 60_000), "forming")

    def test_a_closed_candle_stored_while_forming_waits_for_a_refresh(self):
        times = [ms("2026-11-23T12:00") + i * M15 for i in range(10)]  # newest 14:15, closed 14:30, no successor
        now = ms("2026-11-23T14:30:20")
        with ExitStack() as stack:
            f = Fixture(stack, "15m", times, now)
            status, result = predict(15, times[-1])
            self.assertEqual(result["state"], "waiting")
            self.assertFalse(result["forecast_available"])
            self.assertFalse(result["trade_eligible"])
            self.assertEqual(f.rows(), [])
            server._last_refresh[("EURUSD", "15m")] = now / 1000  # a refresh finished after 14:30
            status, result = predict(15, times[-1])
            self.assertEqual((result["source_ts"], result["timing"]), (times[-1], "prospective"))
            self.assertTrue(result["forecast_available"])
            self.assertFalse(result["trade_eligible"])  # directional lean, frozen trade gate remains closed

    def test_the_daily_call_on_friday_is_for_monday_not_saturday(self):
        # Before: target = last candle + 1440 minutes, a Saturday that never exists (predictions 124 and 136).
        days = ["2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-23"]
        times = [ms(f"{d}T04:00") for d in days]
        now = ms("2026-11-23T04:30")  # Monday 10:00 IST: Friday's day final at 09:45, Monday's forming
        with ExitStack() as stack:
            f = Fixture(stack, "1d", times, now)
            status, result = predict(1440, times[-1])
            self.assertEqual(result["source_ts"], ms("2026-11-20T04:00"))
            self.assertEqual(result["target_ts"], ms("2026-11-23T04:00"))
            self.assertEqual(result["timing"], "prospective")
            self.assertEqual(f.rows()[0][0], ms("2026-11-23T04:00"))

    def test_no_call_in_the_rollover_band_the_model_never_trained_on(self):
        # Before: 20:15-20:30 UTC calls (predictions 115, 117, 120) were served although training drops that band.
        times = [ms("2026-11-23T16:00") + i * M15 for i in range(18)]  # newest 20:15 (successor present)
        now = ms("2026-11-23T20:15:30")
        with ExitStack() as stack:
            f = Fixture(stack, "15m", times, now)
            status, result = predict(15, times[-1])
            self.assertEqual(result["state"], "wait")
            self.assertFalse(result["forecast_available"])
            self.assertFalse(result["trade_eligible"])
            self.assertIn("Rollover", result["reason"])
            self.assertEqual(f.rows(), [])


class RecorderTests(unittest.TestCase):
    def test_the_recorder_records_the_serving_chart_model_even_when_an_autopilot_model_serves(self):
        # The serving model needs its own complete forward record to be compared with challengers candle by candle.
        times = [ms("2026-11-23T12:00") + i * M15 for i in range(12)]
        now = ms("2026-11-23T15:00:30")
        with ExitStack() as stack:
            f = Fixture(stack, "15m", times, now)
            stack.enter_context(patch.object(server.autopilot, "promoted_prediction",
                                             return_value={"prob_up": .7, "source": "autopilot"}))
            server._last_refresh[("EURUSD", "15m")] = now / 1000  # a refresh finished after the 14:45 close
            conn = sqlite3.connect(f.path)
            try:
                served = server.chart_call(conn, "EURUSD", "15m")
                recorded = server.chart_call(conn, "EURUSD", "15m", origin="recorder", serve_autopilot=False)
                again = server.chart_call(conn, "EURUSD", "15m", origin="recorder", serve_autopilot=False)
            finally:
                conn.close()
            self.assertEqual(served["source"], "autopilot")
            self.assertTrue(served["forecast_available"])
            self.assertTrue(served["trade_eligible"])
            self.assertEqual((recorded["source_ts"], recorded["timing"]), (times[-1], "prospective"))
            self.assertEqual(again["prob_up"], recorded["prob_up"])
            self.assertEqual([(r[2], r[6]) for r in f.rows()], [("prospective", "recorder")])  # once per target


class ProbabilityTests(unittest.TestCase):
    def test_raw_output_is_calibrated_and_without_an_edge_the_state_is_wait(self):
        # Before: a raw 0.62 was shown as "UP 62%"; the walk-forward said such calls were right ~53% of the time.
        times = [ms("2026-11-23T12:00") + i * M15 for i in range(12)]
        now = ms("2026-11-23T15:00:40")  # newest 14:45 closed 15:00, a refresh ran after it
        with ExitStack() as stack:
            f = Fixture(stack, "15m", times, now, raw_p=0.62)
            server._last_refresh[("EURUSD", "15m")] = now / 1000
            status, result = predict(15, times[-1])
            self.assertEqual(result["state"], "wait")
            self.assertTrue(result["forecast_available"])
            self.assertFalse(result["trade_eligible"])
            self.assertEqual(result["direction"], "up")
            self.assertTrue(result["calibrated"])
            self.assertAlmostEqual(result["prob_up_raw"], 0.62)
            self.assertLess(abs(result["prob_up"] - .5), abs(.62 - .5))
            ts, source, timing, shown, raw, calibrated, origin = f.rows()[0]
            self.assertEqual((timing, calibrated, origin), ("prospective", 1, "chart"))
            self.assertAlmostEqual(raw, 0.62)
            self.assertAlmostEqual(shown, result["prob_up"])

    def test_uncalibrated_model_can_only_be_a_non_trade_lean(self):
        state, reason = integrity.decision(None, "15m", margin=0.01)
        self.assertEqual(state, "wait")
        self.assertIn("Uncalibrated", reason)
        self.assertEqual(integrity.decision(0.6, "15m", margin=0.05)[0], "call")
        self.assertEqual(integrity.decision(0.53, "15m", margin=0.05)[0], "wait")
        self.assertEqual(integrity.decision(0.9, "15m")[0], "wait")  # frozen: no validated margin

        times = [ms("2026-11-23T12:00") + i * M15 for i in range(12)]
        now = ms("2026-11-23T15:00:40")
        with ExitStack() as stack:
            Fixture(stack, "15m", times, now, raw_p=.6, calibrator=None)
            server._last_refresh[("EURUSD", "15m")] = now / 1000
            _, result = predict(15, times[-1])
            self.assertEqual(result["state"], "wait")
            self.assertTrue(result["forecast_available"])
            self.assertFalse(result["trade_eligible"])
            self.assertFalse(result["calibrated"])
            self.assertEqual(result["direction"], "up")

    def test_only_a_forecast_that_clears_the_gate_is_trade_eligible(self):
        times = [ms("2026-11-23T12:00") + i * M15 for i in range(12)]
        now = ms("2026-11-23T15:00:40")
        with ExitStack() as stack:
            Fixture(stack, "15m", times, now, raw_p=.62)
            server._last_refresh[("EURUSD", "15m")] = now / 1000
            stack.enter_context(patch.object(integrity, "decision", return_value=("call", "Validated edge")))
            _, result = predict(15, times[-1])
            self.assertEqual(result["state"], "call")
            self.assertTrue(result["forecast_available"])
            self.assertTrue(result["trade_eligible"])

    def test_promoted_forecast_below_its_cost_rule_remains_a_lean(self):
        times = [ms("2026-11-23T12:00") + i * M15 for i in range(12)]
        now = ms("2026-11-23T15:00:40")
        with ExitStack() as stack:
            Fixture(stack, "15m", times, now)
            stack.enter_context(patch.object(server.autopilot, "promoted_prediction", return_value={
                "prob_up": .53, "source": "autopilot", "trade_eligible": False,
            }))
            _, result = predict(15, times[-1])
            self.assertEqual(result["state"], "wait")
            self.assertTrue(result["forecast_available"])
            self.assertFalse(result["trade_eligible"])
            self.assertEqual(result["direction"], "up")

    def test_recorded_calls_cannot_be_rewritten(self):
        conn = app_db()
        conn.execute("INSERT INTO predictions (model_id, symbol, interval, ts, prob_up) VALUES (1,'EURUSD','15m',1,.6)")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE predictions SET prob_up = .4")

    def test_old_prediction_tables_gain_provenance_columns_without_changing_rows(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE predictions (id INTEGER PRIMARY KEY AUTOINCREMENT, model_id INTEGER, symbol TEXT NOT NULL,"
                     " interval TEXT NOT NULL, ts INTEGER NOT NULL, prob_up REAL NOT NULL, created_at TEXT NOT NULL "
                     "DEFAULT (datetime('now')))")
        conn.execute("INSERT INTO predictions (model_id, symbol, interval, ts, prob_up, created_at) "
                     "VALUES (1, 'EURUSD', '15m', 5, .55, '2026-11-23 08:28:46')")
        db.migrate_predictions(conn)
        columns = [r[1] for r in conn.execute("PRAGMA table_info(predictions)")]
        self.assertTrue(set(db.PREDICTION_COLUMNS) <= set(columns))
        self.assertEqual(conn.execute("SELECT model_id, ts, prob_up, created_at, timing FROM predictions").fetchone(),
                         (1, 5, .55, "2026-11-23 08:28:46", None))

    def test_walk_forward_carries_a_calibrator_fitted_out_of_sample(self):
        rng = np.random.default_rng(3)
        n = 4000
        p = rng.uniform(.35, .65, n)  # overconfident: the truth is much closer to 50%
        y = (rng.uniform(size=n) < .5 + .2 * (p - .5)).astype(float)
        out = train.calibrator_metrics(pd.DataFrame({"ts": np.arange(n), "label": y, "prob_up": p}))
        self.assertTrue(out["calibrator"]["fitted"])
        self.assertLess(out["calibrator"]["slope"], .6)
        check = out["calibration_check"]
        self.assertLess(check["brier_calibrated"], check["brier_raw"])


class HistoryTests(unittest.TestCase):
    def _history(self, conn, now, minutes=15):
        with ExitStack() as stack:
            stack.enter_context(patch.object(server, "connect", return_value=conn))
            stack.enter_context(patch.object(integrity, "now_ms", return_value=now))
            stack.enter_context(patch.dict(integrity.WAIT_MARGIN, {server.INTERVAL_FOR[minutes]: .05}))
            return asyncio.run(request("GET", f"/api/history?symbol=EURUSD&minutes={minutes}"))[1]

    def test_a_missing_target_is_not_scored_against_the_next_available_candle(self):
        # Before: "ts >= target ORDER BY ts LIMIT 1" scored the call on whatever candle came next.
        conn = app_db()
        base = ms("2026-11-23T10:00")
        for ts, close in ((base, 1.10), (base + 2 * M15, 1.20)):  # the 10:15 target candle is missing
            conn.execute("INSERT INTO candles VALUES ('EURUSD','15m',?,?,?,?,?,1)", (ts, close, close, close, close))
        conn.execute("INSERT INTO predictions (model_id, symbol, interval, ts, prob_up, source_ts, timing, calibrated) "
                     "VALUES (1,'EURUSD','15m',?,.6,?, 'prospective', 1)", (base + M15, base))
        self.assertEqual(self._history(conn, base + 10 * M15), [])

    def test_a_weak_lean_never_enters_trade_call_history(self):
        conn = app_db()
        base = ms("2026-11-23T10:00")
        for i, close in enumerate((1.10, 1.11, 1.09)):
            conn.execute("INSERT INTO candles VALUES ('EURUSD','15m',?,?,?,?,?,1)",
                         (base + i * M15, close, close + .01, close - .01, close))
        conn.execute("INSERT INTO predictions (model_id,symbol,interval,ts,prob_up,source_ts,timing,calibrated) "
                     "VALUES (1,'EURUSD','15m',?,.52,?,'prospective',1)", (base + M15, base))
        conn.execute("INSERT INTO predictions (model_id,symbol,interval,ts,prob_up,source_ts,timing,calibrated) "
                     "VALUES (1,'EURUSD','15m',?,.60,?,'prospective',1)", (base + 2 * M15, base + M15))
        history = self._history(conn, base + 10 * M15)
        self.assertEqual([row["start"] for row in history], [base + 2 * M15])
        self.assertEqual(history[0]["predicted"], "up")

    def test_only_on_time_calls_are_scored_and_the_first_call_per_candle_is_kept(self):
        conn = app_db()
        base = ms("2026-11-23T10:00")
        for i, close in enumerate((1.10, 1.11, 1.09, 1.12)):
            conn.execute("INSERT INTO candles VALUES ('EURUSD','15m',?,?,?,?,?,1)",
                         (base + i * M15, close, close + .01, close - .01, close))
        rows = [  # (model, target, prob, source, timing)
            (1, base + M15, .40, base, "prospective"),  # first call for 10:15: DOWN, and 10:15 went up -> wrong
            (2, base + M15, .70, base, "late"),          # a newer model re-calling 10:15 later: not a new forecast
            (1, base + 2 * M15, .60, base + M15, "late"),  # issued late: listed, not scored
            (1, base + 3 * M15, .55, None, None),        # an old row without provenance: unverified, not scored
        ]
        for model, ts, p, source, timing in rows:
            conn.execute("INSERT INTO predictions (model_id, symbol, interval, ts, prob_up, source_ts, timing, calibrated) "
                         "VALUES (?,?,?,?,?,?,?,1)", (model, "EURUSD", "15m", ts, p, source, timing))
        got = {h["start"]: h for h in self._history(conn, base + 10 * M15)}
        self.assertEqual(got[base + M15]["predicted"], "down")
        self.assertEqual((got[base + M15]["status"], got[base + M15]["hit"]), ("scored", False))
        self.assertEqual((got[base + 2 * M15]["status"], got[base + 2 * M15]["hit"]), ("late", None))
        self.assertEqual((got[base + 3 * M15]["status"], got[base + 3 * M15]["hit"]), ("unverified", None))


class TrainingRowTests(unittest.TestCase):
    def _candles(self, times):
        conn = app_db()
        for i, ts in enumerate(times):
            close = 100 + (i % 7) * .1 + i * .01
            conn.execute("INSERT INTO candles VALUES (?, '15m', ?, ?, ?, ?, ?, 1000)",
                         ("EURUSD", ts, close, close + .2, close - .2, close))
        conn.commit()
        return conn

    def test_no_label_comes_from_a_candle_still_forming(self):
        # Before: MT5 stores the forming candle; the row before it was labelled by a half-built close.
        times = [ms("2026-11-23T00:00") + i * M15 for i in range(60)]
        now = datetime.fromtimestamp((times[-1] + 5 * 60_000) / 1000, timezone.utc)  # newest is 5 min old
        with patch.object(train, "MARKETS", {"forex": {"EURUSD": "EURUSD"}}):
            df = train.load_dataset(self._candles(times), "15m", now=now)
        self.assertNotIn(times[-2], set(df["ts"]))  # its label would be the forming candle's close
        self.assertTrue((df["target_avail"] <= now.timestamp() * 1000).all())

    def test_no_label_spans_a_gap(self):
        times = [ms("2026-11-23T00:00") + i * M15 for i in range(60) if i != 40]  # 10:00 candle missing
        now = datetime(2026, 11, 24, tzinfo=timezone.utc)
        with patch.object(train, "MARKETS", {"forex": {"EURUSD": "EURUSD"}}):
            df = train.load_dataset(self._candles(times), "15m", now=now)
        self.assertNotIn(times[39], set(df["ts"]))  # 09:45 -> next stored 10:15 is a 30-minute move
        self.assertIn(times[38], set(df["ts"]))


class ScorekeeperTests(unittest.TestCase):
    def test_a_call_is_never_scored_on_a_later_day_when_its_day_is_missing(self):
        # Before: bisect picked "the first final day after as_of", e.g. Tuesday when Monday's candle was missing.
        app, mem = app_db(), memory()
        for day, close in (("2026-11-20", 1.0), ("2026-11-24", 1.1)):  # Friday, then Tuesday; Monday missing
            app.execute("INSERT INTO candles VALUES ('EURUSD','1d',?,?,?,?,?,0)", (ms(f"{day}T04:00"), close, close, close, close))
        mem.execute("INSERT INTO signals (model, symbol, as_of, prob_up) VALUES ('chart','EURUSD','2026-11-20',.6)")
        app.commit()
        mem.commit()
        with patch.object(scorekeeper, "datetime") as clock:
            clock.now.return_value = datetime(2026, 11, 30, tzinfo=timezone.utc)
            self.assertEqual(scorekeeper.score(mem, app), 0)
        app.execute("INSERT INTO candles VALUES ('EURUSD','1d',?,1.05,1.05,1.05,1.05,0)", (ms("2026-11-23T04:00"),))
        with patch.object(scorekeeper, "datetime") as clock:
            clock.now.return_value = datetime(2026, 11, 30, tzinfo=timezone.utc)
            self.assertEqual(scorekeeper.score(mem, app), 1)
        self.assertEqual(mem.execute("SELECT session, hit FROM scores").fetchone(), ("2026-11-23", 1))


if __name__ == "__main__":
    unittest.main()
