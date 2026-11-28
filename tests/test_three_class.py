"""1h joint DOWN/NEUTRAL/UP cost model: labels, calibration, rolling purge/embargo, bundles, serving and evidence."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Establish the project's scratch environment before importing application modules (see test_autopilot).
from test_autopilot import NOW, FakeBundle, candidate, confirmed_frame, fresh_frame, winning_rows
from test_research import candles
import numpy as np
import pandas as pd

from app import autopilot as auto, autopilot_evidence as evidence, autopilot_models as models
from app import autopilot_store as store, cost_target, market_evidence as market, model_gate as gate, research, three_class
from app.research_features import CONTEXT, FEATURES, MICRO, prepare

COSTS = research.DEFAULT_COSTS
KEEP = ["label", "label_end_ts", "ret_12", "volatility_12", "ret_96"]


def rolling_rows(raw):
    return prepare(raw, "1h")[0].dropna(subset=KEEP)


class JointTargetTests(unittest.TestCase):
    def test_cost_band_boundaries_are_neutral_and_bad_rows_fail(self):
        cost = .0002 * 10000  # the same float the label computes, so the boundary case is exact
        rows = pd.DataFrame({"symbol": ["EURUSD"] * 5, "next_ret": [-.0003, -.0002, 0., .0002, .0003]})
        self.assertEqual(cost_target.joint_labels(rows, {"EURUSD": cost}).label.tolist(), [0, 1, 1, 1, 2])
        with self.assertRaisesRegex(ValueError, "finite"):
            cost_target.joint_labels(rows.assign(next_ret=[np.nan, 0, 0, 0, 0]), {"EURUSD": cost})
        with self.assertRaisesRegex(ValueError, "finite"):
            cost_target.joint_labels(rows.assign(symbol="XAUUSD"), {"EURUSD": cost})

    def test_temperature_softens_overconfidence_keeps_ranking_and_simplex(self):
        rng = np.random.default_rng(3)
        y = rng.integers(0, 3, 600)
        scores = rng.normal(0, 1, (600, 3))
        scores[np.arange(600), y] += .3  # a weak real signal
        loud = scores * 6  # the same ranking, far too confident
        fitted = cost_target.fit_temperature(y, loud)
        self.assertGreater(fitted["temperature"], 1.)
        self.assertLess(fitted["log_loss_calibrated"], fitted["log_loss_raw"])
        p = cost_target.calibrated_joint(loud, fitted)
        np.testing.assert_allclose(p.sum(axis=1), 1., atol=1e-9)
        np.testing.assert_array_equal(p.argmax(axis=1), loud.argmax(axis=1))
        with self.assertRaisesRegex(ValueError, "three classes"):
            cost_target.fit_temperature(np.zeros(100, int), loud[:100])
        with self.assertRaisesRegex(ValueError, "calibrator"):
            cost_target.calibrated_joint(loud, {"method": "platt", "fitted": True})
        with self.assertRaisesRegex(ValueError, "sum to one"):
            cost_target.validate_joint(np.array([[.5, .5, .5]]))

    def test_metrics_can_use_each_rows_own_prior(self):
        rows = pd.DataFrame({"symbol": ["EURUSD", "XAUUSD"] * 50, "next_ret": [.001, -.001] * 50})
        p = np.tile([.1, .1, .8], (100, 1))
        p[1::2] = [.8, .1, .1]
        prior = np.tile([1 / 3, 1 / 3, 1 / 3], (100, 1))
        result = cost_target.joint_metrics(rows, p, COSTS, prior)
        self.assertEqual(result["accuracy"], 100.)
        self.assertGreater(result["brier_skill"], 0)
        with self.assertRaisesRegex(ValueError, "simplex"):
            cost_target.joint_metrics(rows, p, COSTS, prior[:10])


class MicroFeatureTests(unittest.TestCase):
    def test_future_bars_and_tick_counts_cannot_change_past_micro_features(self):
        raw = candles(120)
        raw["volume"] = np.random.default_rng(5).integers(50, 500, len(raw)).astype(float)
        cutoff = int(raw.ts.sort_values().iloc[len(raw) // 2])
        old, _ = prepare(raw, "1h")
        future = raw.copy()
        later = future.ts > cutoff
        future.loc[later, ["open", "close", "high", "low"]] *= 1.5
        future.loc[later, "volume"] *= 7
        new, _ = prepare(future, "1h")
        self.assertTrue(old[MICRO].notna().any().all())
        pd.testing.assert_frame_equal(old.loc[old.ts <= cutoff, MICRO], new.loc[new.ts <= cutoff, MICRO])


class RollingScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = candles(250)
        cls.rows = rolling_rows(cls.raw)
        cls.features = FEATURES + CONTEXT + MICRO
        cls.training_label_ends = []
        original_fit = three_class._fit

        def spy(rows, features, costs):
            cls.training_label_ends.append(int(rows.label_end_ts.max()))
            return original_fit(rows, features, costs)
        with patch.object(three_class, "_fit", side_effect=spy):
            cls.report = cls.screen(cls.rows)

    @classmethod
    def screen(cls, rows):
        with patch.object(research, "ROUNDS", 5):
            return three_class.rolling_evaluate(rows, cls.features, COSTS, outer_folds=4)

    def test_report_is_development_only_and_random_walk_has_no_edge(self):
        report = self.report
        self.assertEqual(report["evidence_type"], "development_only")
        self.assertFalse(report["promotion_evidence"])
        self.assertEqual(report["state"], "development_edge_not_established")
        self.assertEqual(set(report["per_pair"]), set(research.TICKERS))
        self.assertTrue(report["per_session"])
        overall = report["overall"]
        self.assertEqual(sum(overall["class_counts"].values()), overall["n"])
        self.assertIsNotNone(overall["lean_accuracy"])
        json.dumps(report, allow_nan=False)

    def test_folds_are_ordered_purged_and_embargoed(self):
        folds = self.report["folds"]
        self.assertEqual(len(folds), 4)
        self.assertEqual(len(self.training_label_ends), 4)
        for fold, label_end in zip(folds, self.training_label_ends):
            self.assertLess(fold["train_until"], fold["calibration_from"])
            self.assertLess(fold["calibration_until"], fold["outer_from"])
            calibration_start = int(self.rows[self.rows.date == fold["calibration_from"]].available_ts.min())
            self.assertLess(label_end, calibration_start - three_class.EMBARGO_MS)
        for earlier, later in zip(folds, folds[1:]):
            self.assertLess(earlier["outer_until"], later["outer_from"])

    def test_later_prices_cannot_change_earlier_folds(self):
        third = self.report["folds"][2]["outer_from"]
        changed = self.raw.copy()
        later = changed.ts >= int(pd.Timestamp(third, tz="UTC").timestamp() * 1000)
        rng = np.random.default_rng(11)
        changed.loc[later, "close"] *= np.exp(rng.normal(0, .004, int(later.sum())))
        changed.loc[later, "high"] = changed.loc[later, ["open", "close"]].max(axis=1) * 1.0003
        changed.loc[later, "low"] = changed.loc[later, ["open", "close"]].min(axis=1) * .9997
        rerun = self.screen(rolling_rows(changed))
        self.assertEqual(self.report["folds"][:2], rerun["folds"][:2])
        self.assertNotEqual(self.report["folds"][3], rerun["folds"][3])

    def test_block_interval_never_wraps_the_sample_end(self):
        values = np.r_[np.full(50, -1.), np.full(50, 1.)]
        # One block as wide as the sample has exactly one start when blocks cannot wrap around.
        self.assertEqual(three_class.block_interval(values, samples=50, width=100), [0., 0.])
        self.assertIsNone(three_class.block_interval(values[:10]))


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.patches = [patch.object(store, "DIRECTORY", self.directory),
                        patch.object(research, "DIRECTORY", self.directory / "research"),
                        patch.object(research, "ROUNDS", 5)]
        for item in self.patches:
            item.start()
        auto._bundles.clear()

    def tearDown(self):
        auto._bundles.clear()
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()


class JointBundleTests(StoreCase):
    def test_joint_lineage_refits_a_joint_head_and_old_lineage_keeps_two_heads(self):
        raw = candles(250)
        record = {"id": "historical", "config": research.validate_config(max_days=250),
                  "report": {"features": FEATURES, "selected": "candle_baseline",
                             "cost_target": {"kind": cost_target.JOINT_KIND}}}
        joint_id = models.fit_bundle(record, raw)
        legacy_id = models.fit_bundle({**record, "report": {"features": FEATURES, "selected": "candle_baseline"}}, raw)
        frame = prepare(raw, "1h")[0].groupby("symbol").tail(1)
        with store.connect() as conn:
            joint_row = dict(conn.execute("SELECT * FROM candidates WHERE id=?", (joint_id,)).fetchone())
            legacy_row = dict(conn.execute("SELECT * FROM candidates WHERE id=?", (legacy_id,)).fetchone())
        manifest = json.loads(joint_row["manifest"])
        self.assertEqual(joint_row["status"], "shadow")
        self.assertEqual(manifest["artifact_schema"], 2)
        self.assertEqual(manifest["cost_target"]["class_order"], ["down", "neutral", "up"])
        self.assertIn("cost_joint", manifest["checksums"])
        joint = models.Bundle(joint_row).cost_predict(frame)
        np.testing.assert_allclose(joint["down"] + joint["neutral"] + joint["up"], 1., atol=1e-9)
        legacy_manifest = json.loads(legacy_row["manifest"])
        self.assertEqual(legacy_manifest["artifact_schema"], 1)
        self.assertIn("cost_up", legacy_manifest["checksums"])
        legacy = models.Bundle(legacy_row).cost_predict(frame)
        np.testing.assert_allclose(legacy["neutral"], 1 - legacy["up"] - legacy["down"])
        manifest["cost_target"]["class_order"] = ["up", "neutral", "down"]
        with self.assertRaisesRegex(ValueError, "class order"):
            models.Bundle({**joint_row, "manifest": json.dumps(manifest)}).cost_predict(frame)


class JointBundleFake(FakeBundle):
    values = {"down": .1, "neutral": .3, "up": .6}

    def cost_predict(self, frame):
        return {name: np.full(len(frame), value) for name, value in self.values.items()}


class JointServingTests(StoreCase):
    def joint_candidate(self, conn, status="active"):
        manifest = candidate(conn, status=status)
        manifest["cost_target"] = {"kind": cost_target.JOINT_KIND, "policy": cost_target.POLICY, "costs_bps": COSTS,
                                   "gate": {"direction_margin": .05, "matching_class_probability": .55},
                                   "class_priors": {s: [.4, .2, .4] for s in research.TICKERS}}
        conn.execute("UPDATE candidates SET manifest=? WHERE id=?", (json.dumps(manifest), manifest["id"]))

    def test_publish_records_the_joint_simplex_and_serving_names_the_cost_class(self):
        market.record_quote("EURUSD", {"bid": 100., "ask": 100.01, "time": NOW - 1000}, NOW)
        with store.connect() as conn, patch.object(models, "Bundle", JointBundleFake):
            self.joint_candidate(conn)
            auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW)
            store.put(conn, "heartbeat", NOW)
            stored = conn.execute("SELECT prob_up_after_cost,prob_down_after_cost FROM cost_forecasts").fetchall()
        self.assertEqual([tuple(row) for row in stored], [(.6, .1)] * 3)
        served = auto.promoted_prediction("EURUSD", "1h", now=NOW + 1000)
        self.assertTrue(served["trade_eligible"])
        self.assertEqual((served["trade_direction"], served["cost_class"]), ("up", "up"))
        self.assertAlmostEqual(served["prob_neutral_after_cost"], .3)
        self.assertEqual(served["cost_model_kind"], cost_target.JOINT_KIND)
        lean = auto.promoted_prediction("GBPUSD", "1h", now=NOW + 1000)  # no quote context: a lean, never a trade
        self.assertFalse(lean["trade_eligible"])
        self.assertIsNone(lean["trade_direction"])

    def test_a_weak_joint_class_keeps_the_call_a_lean(self):
        market.record_quote("EURUSD", {"bid": 100., "ask": 100.01, "time": NOW - 1000}, NOW)

        class Weak(JointBundleFake):
            values = {"down": .2, "neutral": .5, "up": .3}
        with store.connect() as conn, patch.object(models, "Bundle", Weak):
            self.joint_candidate(conn)
            auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW)
            store.put(conn, "heartbeat", NOW)
        served = auto.promoted_prediction("EURUSD", "1h", now=NOW + 1000)
        self.assertFalse(served["trade_eligible"])
        self.assertEqual(served["cost_class"], "neutral")

    def test_an_invalid_simplex_quarantines_before_any_forecast_is_written(self):
        class Broken(JointBundleFake):
            values = {"down": .5, "neutral": .5, "up": .5}
        with store.connect() as conn, patch.object(models, "Bundle", Broken):
            self.joint_candidate(conn, status="shadow")
            auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM forecasts").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT status FROM candidates").fetchone()[0], "quarantined")


def joint_columns(rows, informative=True):
    rows = rows.copy()
    rows["cost_model_kind"] = cost_target.JOINT_KIND
    won = rows.outcome > 0
    if informative:
        rows["prob_up_after_cost"] = np.where(won, .7, .1)
        rows["prob_down_after_cost"] = np.where(won, .1, .7)
    else:
        rows["prob_up_after_cost"] = .4
        rows["prob_down_after_cost"] = .4
    rows["prob_neutral_after_cost"] = .2
    for name, value in (("down", .4), ("neutral", .2), ("up", .4)):
        rows[f"prior_{name}_after_cost"] = value
    return rows


class JointEvidenceTests(unittest.TestCase):
    def test_joint_evidence_needs_a_valid_simplex_and_a_gain_over_the_prior(self):
        summary = evidence.summarize(joint_columns(winning_rows()))
        self.assertTrue(summary["joint_cost"]["simplex_valid"])
        self.assertTrue(summary["checks"]["joint_probability_edge"])
        # Random-walk-sized moves never produce NEUTRAL here, so class support must fail rather than be assumed.
        self.assertFalse(summary["checks"]["joint_class_support"])
        broken = evidence.summarize(joint_columns(winning_rows()).assign(prob_neutral_after_cost=.5))
        self.assertFalse(broken["checks"]["joint_simplex"])
        self.assertFalse(broken["eligible"])
        self.assertIsNone(evidence.summarize(winning_rows())["joint_cost"])  # legacy candidates are unchanged

    def test_days_without_trades_stay_in_the_net_interval(self):
        rows = winning_rows()
        quiet = rows.issued_at < rows.issued_at.min() + 20 * auto.DAY
        full = evidence.summarize(rows)["net_mean_ci_bps"]
        gapped = evidence.summarize(rows.assign(net_bps=rows.net_bps.where(~quiet)))["net_mean_ci_bps"]
        self.assertLess(gapped[0], full[0])  # zero-trade days pull the mean down instead of disappearing


class SharedGateTests(unittest.TestCase):
    def test_coverage_counts_only_the_shared_window_and_skipped_bars(self):
        reference = winning_rows(60)
        challenger = reference[reference.issued_at >= reference.issued_at.min() + 25 * auto.DAY].copy()
        newer = gate.comparison(challenger, reference)
        self.assertGreaterEqual(newer["shared_coverage"], .99)  # the reference's earlier history does not count
        self.assertTrue(newer["checks"]["shared_coverage"])
        skipping = gate.comparison(challenger.iloc[::3], reference)
        self.assertLess(skipping["shared_coverage"], .5)
        self.assertFalse(skipping["checks"]["shared_coverage"])

    def test_two_joint_models_are_also_compared_on_three_class_brier(self):
        reference = joint_columns(winning_rows(), informative=False)
        challenger = joint_columns(winning_rows())
        self.assertTrue(gate.comparison(challenger, reference)["checks"]["joint_brier"])
        self.assertFalse(gate.comparison(challenger.assign(cost_bps=3.), reference)["checks"]["joint_brier"])
        self.assertNotIn("joint_brier", gate.comparison(winning_rows(), winning_rows())["checks"])


if __name__ == "__main__":
    unittest.main()
