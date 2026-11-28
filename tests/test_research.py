"""Scientific invariants, reproducibility, artifact round trips and API boundaries for Prediction Lab."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import lightgbm as lgb
import numpy as np
import pandas as pd

from app import research
from app.research_features import CONTEXT, available_at, prepare


def candles(days=300, frequency="1h"):
    timestamps = []
    for date in pd.bdate_range("2023-01-02", periods=days, tz="UTC"):
        timestamps.extend(pd.date_range(date + pd.Timedelta(hours=8), periods=8, freq=frequency))
    rng = np.random.default_rng(47)
    parts = []
    for symbol, base in [("XAUUSD", 2000.), ("EURUSD", 1.1), ("GBPUSD", 1.3)]:
        returns = rng.normal(0, .0015, len(timestamps))
        close = base * np.exp(np.cumsum(returns))
        opened = np.r_[base, close[:-1]]
        parts.append(pd.DataFrame({"symbol": symbol, "ts": pd.DatetimeIndex(timestamps).as_unit("ns").asi8 // 1_000_000,
                                   "open": opened, "close": close, "high": np.maximum(opened, close) * 1.0003,
                                   "low": np.minimum(opened, close) * .9997, "volume": 100.}))
    return pd.concat(parts, ignore_index=True)


class ResearchFeatureTests(unittest.TestCase):
    def test_future_prices_cannot_change_past_features(self):
        raw = candles(35)
        cutoff = int(raw.ts.sort_values().iloc[len(raw) // 2])
        old, _ = prepare(raw, "1h")
        future = raw.copy()
        future.loc[future.ts > cutoff, ["open", "close", "high", "low"]] *= 2
        new, _ = prepare(future, "1h")
        columns = research.FEATURES + CONTEXT
        pd.testing.assert_frame_equal(old.loc[old.ts <= cutoff, columns], new.loc[new.ts <= cutoff, columns])

    def test_forming_candle_and_gap_are_excluded(self):
        raw = candles(35)
        cutoff = int(raw.ts.max()) + 30 * 60_000
        frame, audit = prepare(raw, "1h", cutoff)
        self.assertEqual(audit["forming_excluded"], 3)
        self.assertTrue((frame.available_ts <= cutoff).all())
        self.assertTrue((frame.loc[frame.label.notna(), "target_ts"] - frame.loc[frame.label.notna(), "ts"] == 3_600_000).all())
        self.assertGreater(audit["gap_targets_excluded"], 0)

    def test_daily_friday_availability_is_monday(self):
        ts = pd.Series([int(pd.Timestamp("2025-01-03T04:00:00Z").timestamp() * 1000)])
        actual = pd.to_datetime(available_at(ts, "1d"), unit="ms", utc=True).iloc[0]
        self.assertEqual(actual, pd.Timestamp("2025-01-06T04:15:00Z"))

    def test_pair_identity_and_sessions_handle_dst(self):
        raw = candles(250)
        frame, _ = prepare(raw, "1h")
        self.assertTrue((frame.pair_xauusd == (frame.symbol == "XAUUSD")).all())
        at = pd.to_datetime(frame.available_ts, unit="ms", utc=True).dt.tz_convert("America/New_York")
        self.assertTrue((frame.new_york_session == ((at.dt.hour >= 8) & (at.dt.hour < 17))).all())

    def test_bad_prices_fail_instead_of_being_silently_removed(self):
        raw = candles(35)
        raw.loc[0, "high"] = 0
        with self.assertRaisesRegex(ValueError, "invalid OHLC"):
            prepare(raw, "1h")


class ResearchProtocolTests(unittest.TestCase):
    def test_all_boundaries_purge_labels_and_keep_pairs_together(self):
        frame, _ = prepare(candles(), "1h")
        rows = frame.dropna(subset=["label", "ret_96"])
        blocks, _ = research._partition(rows)
        names = list(blocks)
        for previous, following in zip(names, names[1:]):
            self.assertLess(blocks[previous].label_end_ts.max(), blocks[following].available_ts.min())
            self.assertTrue(set(blocks[previous].date).isdisjoint(blocks[following].date))
        self.assertEqual(set(blocks["holdout"].symbol), set(research.TICKERS))

    def test_calibration_reduces_overconfidence_without_inverting_rank(self):
        p = np.tile([.95, .05], 500)
        y = np.array(([1, 0] * 3 + [0, 1] * 2) * 100)
        params = research.fit_calibrator(y, p)
        adjusted = research.calibrated(p, params)
        self.assertGreaterEqual(params["slope"], 0)
        self.assertLess(np.mean((adjusted - y) ** 2), np.mean((p - y) ** 2))
        self.assertTrue(np.isfinite(adjusted).all())

    def test_costs_can_turn_a_correct_forecast_into_a_loss(self):
        rows = pd.DataFrame({"label": [1.] * 40, "next_ret": [.0001] * 40,
                             "date": [f"day-{i:03}" for i in range(40)], "available_ts": list(range(40)),
                             "symbol": ["EURUSD"] * 40})
        result = research.metrics(rows, np.full(40, .6), .5, research.DEFAULT_COSTS)
        self.assertEqual(result["accuracy"], 100.)
        self.assertLess(result["net_mean_bps"], 0)
        self.assertEqual(result["win_rate"], 0.)
        self.assertLess(result["double_cost_mean_bps"], result["net_mean_bps"])

    def test_abstention_is_not_manufactured_profit(self):
        rows = pd.DataFrame({"label": [1.] * 40, "next_ret": [.01] * 40,
                             "date": [f"day-{i:03}" for i in range(40)], "available_ts": list(range(40)),
                             "symbol": ["EURUSD"] * 40})
        result = research.metrics(rows, np.full(40, .51), .5, research.DEFAULT_COSTS)
        self.assertEqual(result["trades"], 0)
        self.assertEqual(result["net_return_pct"], 0.)
        self.assertIsNone(result["net_mean_bps"])
        self.assertIsNone(result["net_daily_mean_ci_bps"])

    def test_invalid_configuration_rejected(self):
        for costs in ({"EURUSD": 2}, {s: float("nan") for s in research.TICKERS}, {s: -1 for s in research.TICKERS}):
            with self.assertRaises(ValueError):
                research.validate_config(costs=costs)

    def test_real_fit_saves_loadable_models_and_deduplicates(self):
        raw, config = candles(250), research.validate_config(max_days=250)
        with tempfile.TemporaryDirectory() as temporary, patch.object(research, "ROUNDS", 8):
            directory = Path(temporary)
            result = research.experiment(raw, config, directory)
            json.dumps(result, allow_nan=False)
            self.assertEqual(len(result["forecasts"]), 3)
            self.assertEqual(result["split"]["holdout"]["rows"], result["holdout"]["n"])
            booster = lgb.Booster(model_file=str(directory / "direction.txt"))
            self.assertEqual(booster.feature_name(), result["features"])
            frame, _ = prepare(raw, "1h")
            latest = frame.groupby("symbol", sort=True).tail(1)
            p = research.calibrated(booster.predict(latest[result["features"]]), result["calibrator"])
            np.testing.assert_allclose(p, [r["prob_up"] for r in result["forecasts"]])
            for row in result["forecasts"]:
                self.assertEqual(row["price_quantiles"], sorted(row["price_quantiles"]))
            previous = [{"id": "old", "created_at": "2025", "status": "completed", "config": config, "report": result}]
            self.assertEqual(research.experiment(raw, config, directory, previous=previous), {"reused_run": "old"})
            self.assertFalse(research.assess(result, True)["checks"]["fresh_holdout"])

    def test_os_lock_prevents_parallel_workers(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(research, "DIRECTORY", Path(temporary)):
            with research.run_lock():
                with self.assertRaisesRegex(ValueError, "already running"):
                    with research.run_lock():
                        pass
            with research.run_lock():
                pass

    def test_holdout_cannot_choose_model_or_fit_calibration(self):
        raw, config = candles(250), research.validate_config(max_days=250)
        with tempfile.TemporaryDirectory() as temporary, patch.object(research, "ROUNDS", 5):
            original = research.experiment(raw, config, Path(temporary) / "a")
            cutoff = pd.Timestamp(original["split"]["holdout"]["from"], tz="UTC").timestamp() * 1000
            changed = raw.copy()
            changed.loc[changed.ts >= cutoff, ["open", "high", "low", "close"]] *= 1.3
            rerun = research.experiment(changed, config, Path(temporary) / "b")
            self.assertEqual(original["candidates"], rerun["candidates"])
            self.assertEqual(original["calibrator"], rerun["calibrator"])
            # 1h uses one joint DOWN/NEUTRAL/UP cost model with a temperature calibrator.
            self.assertEqual(original['cost_target']['kind'], 'joint_multiclass_v1')
            self.assertEqual(original['cost_target']['calibrator'], rerun['cost_target']['calibrator'])
            self.assertEqual((Path(temporary) / 'a' / 'cost_joint.txt').read_bytes(),
                             (Path(temporary) / 'b' / 'cost_joint.txt').read_bytes())
            self.assertFalse((Path(temporary) / 'a' / 'cost_up.txt').exists())
            self.assertEqual(original['rolling_joint']['evidence_type'], 'development_only')
            self.assertFalse(original['rolling_joint']['promotion_evidence'])
            self.assertEqual((Path(temporary) / "a" / "direction.txt").read_bytes(),
                             (Path(temporary) / "b" / "direction.txt").read_bytes())

    def test_failed_runs_are_persistent_and_do_not_replace_good_results(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(research, "DIRECTORY", Path(temporary)), \
                patch.object(research, "read_candles", side_effect=ValueError("No history")):
            outcome = research.execute(research.validate_config())
            self.assertEqual(outcome["status"], "failed")
            self.assertIn("No history", research.view()["history"][0]["error"])
            self.assertIsNone(research.view()["latest"])

    def test_api_enforces_owner_and_sign_in(self):
        import asyncio
        from test_forex_focus import request, server
        async def exercise():
            status, _ = await request("GET", "/api/research", signed_in=False)
            self.assertEqual(status, 401)
            with patch.object(server.auth, "status", return_value={"user": {"role": "member"}}):
                status, _ = await request("POST", "/api/research", {"interval": "1h"})
                self.assertEqual(status, 403)
            with patch.object(server.auth, "status", return_value={"user": {"role": "owner"}}), \
                    patch.object(research, "start", return_value={"id": "job", "status": "queued"}) as start:
                status, _ = await request("POST", "/api/research", {"interval": "bad"})
                self.assertEqual(status, 400)
                start.assert_not_called()
                status, body = await request("POST", "/api/research", {"interval": "1h"})
                self.assertEqual(status, 202)
                self.assertEqual(body["id"], "job")
        asyncio.run(exercise())

    def test_api_reads_reports_and_rejects_unknown_export_ids(self):
        import asyncio
        from test_forex_focus import request
        async def exercise():
            with tempfile.TemporaryDirectory() as temporary, patch.object(research, "DIRECTORY", Path(temporary)):
                entry = {"id": "test-run", "created_at": "2026-11-24T00:00:00Z", "status": "completed",
                         "config": research.validate_config(), "stage": "Finished", "report": {"selected": "pair_context"}}
                research._write(Path(temporary) / "test-run" / "report.json", entry)
                status, body = await request("GET", "/api/research?interval=1h")
                self.assertEqual(status, 200)
                self.assertEqual(body["latest"]["report"]["selected"], "pair_context")
                status, body = await request("GET", "/api/research?interval=1d")
                self.assertIsNone(body["latest"])
                status, body = await request("GET", "/api/research/test-run")
                self.assertEqual((status, body["id"]), (200, "test-run"))
                status, _ = await request("GET", "/api/research/unknown-file.json")
                self.assertEqual(status, 404)
        asyncio.run(exercise())

    def test_restart_reports_an_interrupted_worker(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(research, "DIRECTORY", Path(temporary)):
            entry = {"id": "old", "created_at": "2026-11-24T00:00:00Z", "status": "running",
                     "stage": "Fitting", "config": research.validate_config()}
            research._write(Path(temporary) / "old" / "report.json", entry)
            result = research.view()
            self.assertIsNone(result["running"])
            self.assertEqual(result["history"][0]["status"], "interrupted")


if __name__ == "__main__":
    unittest.main()
