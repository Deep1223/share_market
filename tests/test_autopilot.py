"""No network, real account, real market DB or OS startup changes in these tests."""
import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Establish the project's scratch environment before importing application config, regardless of discovery order.
from test_forex_focus import request, server
from test_research import candles
import numpy as np
import pandas as pd

from app import autopilot as auto, autopilot_evidence as evidence, autopilot_models as models
from app import autopilot_store as store, research
from app.research_features import FEATURES, VERSION, prepare

NOW = int(pd.Timestamp("2026-11-24T10:00:30Z").timestamp() * 1000)


def candidate(conn, name="candidate", status="shadow", interval="1h", ready=NOW - 60_000):
    manifest = {"id": name, "selected": "pair_context", "interval": interval, "features": FEATURES,
                "feature_version": VERSION, "max_days": 504, "training_until": "2026-10-01",
                "costs_bps": research.DEFAULT_COSTS, "prior_up": {s: .5 for s in research.TICKERS},
                "checksums": {}, "calibrator": {"slope": 1, "intercept": 0}}
    conn.execute("INSERT INTO candidates(id,interval,run_id,created_at,ready_at,path,status,manifest,promoted_at) VALUES (?,?,?,?,?,?,?,?,?)",
                 (name, interval, "test-run", ready, ready, "test-bundle", status, json.dumps(manifest), ready if status == "active" else None))
    return manifest


class FakeBundle:
    def __init__(self, row):
        self.manifest = json.loads(row["manifest"])

    def predict(self, frame):
        return np.full(len(frame), .8), np.tile([-.002, .001, .004], (len(frame), 1))


def fresh_frame():
    raw = candles(40)
    # Shift the entire synthetic history so every pair's last 1h bar closes 30s before NOW.
    raw.ts += NOW - 30_000 - 3_600_000 - int(raw.ts.max())
    return prepare(raw, "1h", NOW)[0]


def confirmed_frame(conn, frame):
    for row in frame.groupby("symbol").tail(1).itertuples():
        conn.execute("INSERT OR REPLACE INTO price_receipts VALUES (?,?,?,?,?,?)",
                     (row.symbol, "1h", int(row.ts), float(row.close), int(row.available_ts), NOW - 1000))
    return frame


def winning_rows(days=40):
    rows = []
    for d in range(days):
        for i in range(10):
            for symbol in research.TICKERS:
                issued = NOW - (days - d) * auto.DAY + i * 60_000
                won = i < 8
                rows.append({"symbol": symbol, "source_ts": issued - 3_600_000, "issued_at": issued,
                             "target_ts":issued,"context_at":issued,"execution_verified":True,"stress_net_bps":16. if won else -24.,
                             'execution_entry_ts':issued+1000,'execution_exit_ts':issued+3_600_000,
                             "available_ts": issued, "target_end": issued + 3_600_000,
                             "entry_price": 100., "outcome": .002 if won else -.002,
                             "prob_up": .8, "prior_up": .5, "net_bps": 18. if won else -22., "cost_bps": 2.})
    return pd.DataFrame(rows)


class AutopilotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.path_patch = patch.object(store, "DIRECTORY", self.directory)
        self.path_patch.start()
        auto._bundles.clear()

    def tearDown(self):
        auto._bundles.clear()
        self.path_patch.stop()
        self.temp.cleanup()

    def test_live_forecasts_are_idempotent_and_immutable(self):
        frame = fresh_frame()
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            quotes = {s: (float(frame[frame.symbol == s].close.iloc[-1]), NOW - 1000) for s in research.TICKERS}
            self.assertEqual(auto.publish(conn, confirmed_frame(conn, frame), "1h", quotes, NOW), 3)
            self.assertEqual(auto.publish(conn, confirmed_frame(conn, frame), "1h", quotes, NOW + 1000), 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM forecasts").fetchone()[0], 3)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "cannot be rewritten"):
                conn.execute("UPDATE forecasts SET prob_up=.99")

    def test_no_backfilled_or_pretraining_forecasts(self):
        frame = fresh_frame()
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn, ready=NOW + 1)
            self.assertEqual(auto.publish(conn, confirmed_frame(conn, frame), "1h", {}, NOW), 0)
            self.assertEqual(auto.publish(conn, confirmed_frame(conn, frame), "1h", {}, NOW + 600_000), 0)

    def test_inference_time_cannot_backdate_a_late_forecast(self):
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            self.assertEqual(auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW, clock=lambda: NOW + 300_000), 0)

    def test_stale_quote_does_not_invent_a_trade_entry(self):
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {s: (10., NOW - 300_000) for s in research.TICKERS}, NOW)
            self.assertTrue(all(r[0] is None for r in conn.execute("SELECT entry_price FROM forecasts")))

    def test_exact_outcomes_and_issue_time_entry_costs(self):
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            frame = fresh_frame()
            quotes = {s: (float(frame[frame.symbol == s].close.iloc[-1]) * 1.001, NOW - 1000) for s in research.TICKERS}
            auto.publish(conn, confirmed_frame(conn, frame), "1h", quotes, NOW)
            predicted = conn.execute("SELECT * FROM forecasts").fetchall()
            future = pd.DataFrame([{"symbol": r["symbol"], "ts": r["target_ts"], "close": r["source_price"] * 1.002} for r in predicted])
            end = predicted[0]["target_end"]
            for r in predicted:
                conn.execute("INSERT INTO price_receipts VALUES (?,?,?,?,?,?)", (r["symbol"], "1h", r["target_ts"],
                             r["source_price"] * 1.002, end, end))
            self.assertEqual(auto.settle(conn, future, "1h", end - 1), 0)
            self.assertEqual(auto.settle(conn, future, "1h", end), 3)
            scored = conn.execute("SELECT * FROM forecasts").fetchone()
            self.assertAlmostEqual(scored["outcome"], .002)
            self.assertAlmostEqual(scored["net_bps"], (1.002 / 1.001 - 1) * 10000 - scored["cost_bps"])
            future.close *= 2
            self.assertEqual(auto.settle(conn, future, "1h", end + 1000), 0)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "cannot be rewritten"):
                conn.execute("UPDATE forecasts SET outcome=.99")

    def test_missing_target_never_uses_a_later_bar(self):
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW)
            forecasts = conn.execute("SELECT * FROM forecasts").fetchall()
            later = pd.DataFrame([{"symbol": r["symbol"], "ts": r["target_ts"] + 3_600_000, "close": 999.} for r in forecasts])
            self.assertEqual(auto.settle(conn, later, "1h", NOW + 8 * auto.DAY), 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM forecasts WHERE resolution='missing_target'").fetchone()[0], 3)

    def test_daily_target_matches_the_next_weekday_candle(self):
        source = int(pd.Timestamp("2025-01-03T04:00:00Z").timestamp() * 1000)
        target, end = auto.target_window(source, "1d")
        self.assertEqual(pd.Timestamp(target, unit="ms", tz="UTC"), pd.Timestamp("2025-01-06T04:00:00Z"))
        self.assertEqual(pd.Timestamp(end, unit="ms", tz="UTC"), pd.Timestamp("2025-01-07T04:15:00Z"))

    def test_evidence_requires_real_time_and_profit_after_costs(self):
        rows = winning_rows()
        self.assertTrue(evidence.summarize(rows)["eligible"])
        self.assertFalse(evidence.summarize(winning_rows(5))["eligible"])
        rows.net_bps = -10
        self.assertFalse(evidence.summarize(rows)["eligible"])
        self.assertTrue(evidence.deteriorated(evidence.summarize(rows)))

    def test_champion_comparison_uses_matching_timestamps(self):
        challenger, champion = winning_rows(), winning_rows()
        champion.prob_up = .6
        self.assertTrue(evidence.beats_champion(challenger, champion))
        champion.source_ts += 365 * auto.DAY
        self.assertFalse(evidence.beats_champion(challenger, champion))

    def test_promotion_and_checkpoints_do_not_repeat_on_same_evidence(self):
        rows = winning_rows()
        reference=rows.copy(); reference.prob_up=.5; reference.net_bps=None
        with store.connect() as conn, patch.object(auto, "forward_rows", side_effect=lambda _,name: reference if name=='reference' else rows):
            candidate(conn)
            candidate(conn,'reference','incumbent')
            auto.review(conn, NOW)
            self.assertEqual(conn.execute("SELECT status FROM candidates WHERE id='candidate'").fetchone()[0], "active")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM events WHERE kind='promoted'").fetchone()[0], 1)
            auto.review(conn, NOW + 1000)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM events WHERE kind='promoted'").fetchone()[0], 1)

    def test_weak_model_is_not_promoted_and_review_waits_for_new_days(self):
        rows = winning_rows(); rows.net_bps = -1
        with store.connect() as conn, patch.object(auto, "forward_rows", return_value=rows):
            candidate(conn)
            auto.review(conn, NOW)
            auto.review(conn, NOW + 1000)
            self.assertEqual(conn.execute("SELECT status FROM candidates").fetchone()[0], "shadow")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM events WHERE kind='review_wait'").fetchone()[0], 1)

    def test_deterioration_rolls_back_only_to_a_qualified_standby(self):
        bad, good = winning_rows(), winning_rows(); bad.net_bps = -20
        reference=good.copy(); reference.prob_up=.5; reference.net_bps=None
        with store.connect() as conn:
            candidate(conn, "bad", "active"); candidate(conn, "good", "standby")
            candidate(conn,'reference','incumbent')
            with patch.object(auto, "forward_rows", side_effect=lambda _, name: bad if name == "bad" else reference if name=='reference' else good):
                auto.review(conn, NOW)
            states = dict(conn.execute("SELECT id,status FROM candidates").fetchall())
            self.assertEqual(states, {"bad": "quarantined", "good": "active",'reference':'incumbent'})

    def test_serving_requires_live_worker_exact_horizon_and_enabled_state(self):
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn, status="active")
            auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW)
            store.put(conn, "heartbeat", NOW)
            source = conn.execute("SELECT source_ts FROM forecasts LIMIT 1").fetchone()[0]
        self.assertIsNotNone(auto.promoted_prediction("EURUSD", "1h", source_ts=source, now=NOW + 1000))
        self.assertIsNone(auto.promoted_prediction("EURUSD", "1h", source_ts=source - 1, now=NOW + 1000))
        self.assertIsNone(auto.promoted_prediction("EURUSD", "1h", source_ts=source, now=NOW + 400_000))
        store.set_enabled(False)
        self.assertIsNone(auto.promoted_prediction("EURUSD", "1h", source_ts=source, now=NOW + 1000))

    def test_pause_survives_new_connections_and_blocks_new_forecasts(self):
        store.set_enabled(False)
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            self.assertEqual(auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW), 0)
        self.assertFalse(auto.view()["enabled"])
        self.assertFalse(auto.train_next())

    def test_failed_training_has_persistent_backoff(self):
        with store.connect() as conn:
            store.put(conn, "latest_1h", NOW)
        with patch.object(research, "execute", side_effect=ValueError("feed unavailable")):
            self.assertFalse(auto.train_next())
        with store.connect() as conn:
            job = conn.execute("SELECT * FROM schedule WHERE interval='1h'").fetchone()
            self.assertEqual(job["failures"], 1)
            self.assertGreater(job["next_due"], store.now_ms())
        with patch.object(research, "execute") as run:
            self.assertFalse(auto.train_next()); run.assert_not_called()

    def test_full_shadow_pool_caps_compute(self):
        with store.connect() as conn:
            candidate(conn, "one"); candidate(conn, "two")
            store.put(conn, "latest_1h", NOW)
        with patch.object(research, "execute") as run:
            self.assertFalse(auto.train_next()); run.assert_not_called()

    def test_changed_feature_rules_force_fresh_evidence(self):
        with store.connect() as conn:
            manifest = candidate(conn)
            manifest["feature_version"] = "old-feature-rules"
            conn.execute("UPDATE candidates SET manifest=?", (json.dumps(manifest),))
            conn.execute("UPDATE schedule SET next_due=?", (NOW + auto.DAY,))
        auto.reconcile_versions()
        with store.connect() as conn:
            self.assertEqual(conn.execute("SELECT status FROM candidates").fetchone()[0], "quarantined")
            self.assertEqual(conn.execute("SELECT next_due FROM schedule WHERE interval='1h'").fetchone()[0], 0)

    def test_rollover_target_is_blocked_even_before_target_bar_exists(self):
        frame = fresh_frame().groupby("symbol").tail(1).copy()
        decision = int(pd.Timestamp("2026-11-24T20:00:00Z").timestamp() * 1000)
        frame["ts"], frame["available_ts"] = decision - 3_600_000, decision
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            self.assertEqual(auto.publish(conn, confirmed_frame(conn, frame), "1h", {}, decision + 30_000), 0)

    def test_daily_candidate_has_time_to_collect_more_than_300_outcomes(self):
        with store.connect() as conn, patch.object(auto, "forward_rows", return_value=winning_rows(5)):
            candidate(conn, interval="1d", ready=NOW - 150 * auto.DAY)
            auto.review(conn, NOW)
            self.assertEqual(conn.execute("SELECT status FROM candidates").fetchone()[0], "shadow")

    def test_missing_quotes_cannot_pass_promotion_or_comparison(self):
        rows, champion = winning_rows(), winning_rows()
        rows["entry_price"] = None
        self.assertFalse(evidence.summarize(rows)["eligible"])
        self.assertFalse(evidence.beats_champion(rows, champion))

    def test_failed_feed_uses_persistent_retry_without_blocking_status(self):
        with patch.object(auto, "fetch_data", side_effect=RuntimeError("MT5 offline")) as fetch, \
                patch.object(auto, "recent_candles", return_value=pd.DataFrame()), patch.object(auto, "review"):
            auto.cycle(now=NOW)
            with store.connect() as conn:
                due = store.get(conn, "feed_next_due")
            auto.cycle(now=due - 1)
            self.assertEqual(fetch.call_count, 1)
            self.assertIn("MT5 offline", auto.view()["errors"][0])

    def test_background_feed_does_not_block_forecast_and_score_loop(self):
        with store.connect() as conn:
            store.put(conn, "feed_errors", ["Terminal busy; retrying"])
        with patch.object(auto, "fetch_data") as fetch, patch.object(auto, "recent_candles", return_value=pd.DataFrame()), \
                patch.object(auto, "review"):
            auto.cycle(download=False, background_feed=True)
            fetch.assert_not_called()
            state = auto.view()
            self.assertTrue(state["online"])
            self.assertEqual(state["errors"], ["Terminal busy; retrying"])

    def test_prediction_api_preserves_the_promoted_model_source(self):
        async def exercise():
            with patch.object(auto, "promoted_prediction", return_value={"prob_up": .7, "source": "autopilot", "candidate_id": "reviewed"}):
                status, body = await request("POST", "/api/predict", {
                    "symbol": "EURUSD", "market": "forex", "minutes": 60, "candles": [{"time": NOW}]})
                self.assertEqual(status, 200)
                self.assertEqual(body["source"], "autopilot")
                self.assertEqual(body["probability"], 70)
        asyncio.run(exercise())

    def test_refit_starts_with_zero_forward_evidence_and_checks_artifacts(self):
        raw = candles(250)
        record = {"id": "historical", "config": research.validate_config(max_days=250),
                  "report": {"features": FEATURES, "selected": "candle_baseline"}}
        with patch.object(research, "DIRECTORY", self.directory / "research"), patch.object(research, "ROUNDS", 5):
            name = models.fit_bundle(record, raw)
        with store.connect() as conn:
            row = conn.execute("SELECT * FROM candidates WHERE id=?", (name,)).fetchone()
            self.assertEqual(row["status"], "shadow")
            self.assertIsNone(row["evidence"])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM forecasts").fetchone()[0], 0)
            bundle = models.Bundle(row)
            frame = prepare(raw, "1h")[0].groupby("symbol").tail(1)
            self.assertEqual(len(bundle.predict(frame)[0]), 3)
            (Path(row["path"]) / "direction.txt").write_text("corrupt", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "integrity"):
                models.Bundle(row)

    def test_api_controls_are_owner_only(self):
        async def exercise():
            status, _ = await request("GET", "/api/autopilot", signed_in=False)
            self.assertEqual(status, 401)
            with patch.object(server.auth, "status", return_value={"user": {"role": "member"}}):
                status, _ = await request("POST", "/api/autopilot", {"enabled": False})
                self.assertEqual(status, 403)
            with patch.object(server.auth, "status", return_value={"user": {"role": "owner"}}):
                status, body = await request("POST", "/api/autopilot", {"enabled": False})
                self.assertEqual(status, 200); self.assertFalse(body["enabled"])
        asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
