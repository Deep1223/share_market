"""Separate MCX gold model: candles from depth files, no roll/overnight leakage, stages, edge test, shadow forecasts."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

# Establish the project's scratch environment before importing application modules (see test_autopilot).
import test_forex_focus  # noqa: F401
import numpy as np
import pandas as pd

from app import mcx_candles, mcx_model, tick_store
from app.days import IST

SYMBOL, NEXT = "GOLDM04DEC26FUT", "GOLDM05FEB27FUT"


def ms(at: datetime) -> int:
    return int(at.timestamp() * 1000)


def snapshot(mid, imbalance=0., volume=0., oi=1000.):
    bid_qty, ask_qty = 100 * (1 + imbalance), 100 * (1 - imbalance)
    return {"last_traded_price": mid, "volume_traded_today": volume, "open_interest": oi,
            "total_buy_quantity": 500 * (1 + imbalance), "total_sell_quantity": 500 * (1 - imbalance),
            "buy": [{"price": mid - 1 - i, "quantity": bid_qty, "orders": 1} for i in range(5)],
            "sell": [{"price": mid + 1 + i, "quantity": ask_qty, "orders": 1} for i in range(5)]}


def weekdays(count, start=datetime(2026, 9, 1, tzinfo=IST)):
    day, found = start, []
    while len(found) < count:
        if day.weekday() < 5:
            found.append(day)
        day += timedelta(days=1)
    return found


def write_sessions(days, strength, seed=3, symbol=SYMBOL, start_price=76000., minutes=870, every=5):
    """A snapshot every `every` minutes, 09:00-23:30 IST. Each 15m bar's book imbalance moves the NEXT bar by
    `strength` bps."""
    rng = np.random.default_rng(seed)
    writer = tick_store.Writer("mcx")
    mid = start_price
    for day in days:
        volume, oi, drift, imbalance = 0., 1000., 0., 0.
        for minute in range(0, minutes, every):
            at = day.replace(hour=9, minute=0) + timedelta(minutes=minute)
            if minute % 15 == 0:
                drift, imbalance = strength * imbalance, rng.uniform(-1, 1)  # the previous bar's book sets this one
            volume += rng.integers(1, 30)
            oi += rng.integers(-3, 4)
            writer.write(symbol, "kotak_full_depth", snapshot(mid, imbalance, volume, oi), ms(at))
            mid *= 1 + (drift * every / 15 + rng.normal(0, 1) * every ** .5) / 10000
    writer.close()
    return mid


def spot_for(days):
    index = [ms(day.replace(hour=9) + timedelta(minutes=15 * i)) for day in days for i in range(70)]
    return pd.Series(2000 * np.exp(np.cumsum(np.random.default_rng(5).normal(0, 1e-3, len(index)))), index=index)


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"CANDLECAST_TICK_DIR": self.temp.name})
        self.env.start()
        mcx_model._last_boundary["ms"] = 0

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def spot(self, days):
        return patch.object(mcx_candles, "spot_closes", return_value=spot_for(days))


class CandleTests(Case):
    def test_bars_use_mids_exchange_volume_and_cache_finished_days(self):
        day = weekdays(1)[0]
        writer = tick_store.Writer("mcx")
        for minute, (mid, volume) in enumerate([(100., 10.), (104., 15.), (98., 25.), (101., 26.)]):
            writer.write(SYMBOL, 3, snapshot(mid, volume=volume, oi=50 + minute), ms(day.replace(hour=9, minute=minute)))
        writer.close()
        bars = mcx_candles.bars("GOLDM", "15m")
        row = bars.iloc[0]
        self.assertEqual((row.open, row.high, row.low, row.close), (100., 104., 98., 101.))
        self.assertEqual((row.volume, row.oi, row.snapshots), (16., 53., 4))  # 5 + 10 + 1 traded after the first
        self.assertEqual(row.end_ts - row.ts, 15 * 60_000)
        with patch.object(mcx_candles, "snapshots", side_effect=AssertionError("finished days are cached")):
            self.assertEqual(len(mcx_candles.bars("GOLDM", "15m")), 1)

    def test_features_and_labels_never_cross_a_roll_or_the_night(self):
        days = weekdays(6)
        write_sessions(days[:3], 0, symbol=SYMBOL)
        write_sessions(days[3:], 0, symbol=NEXT, start_price=79000.)  # next expiry trades at a premium
        with self.spot(days):
            data = mcx_model.dataset("GOLDM", "15m")
        first_of_next = data[data.symbol == NEXT].iloc[0]
        self.assertTrue(np.isnan(first_of_next.ret_1))  # no jump from the old contract's last close
        last_bars = data.groupby(["symbol", "date"]).tail(1)
        self.assertTrue(last_bars.label.isna().all() and last_bars.next_ret.isna().all())
        self.assertGreater(data.label.notna().sum(), 300)


class PlantedSignalTests(unittest.TestCase):
    """One planted data set (written once): stages, leakage and the shadow forecasts, in this order."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.env = patch.dict(os.environ, {"CANDLECAST_TICK_DIR": cls.temp.name})
        cls.env.start()
        mcx_model._last_boundary["ms"] = 0
        cls.days = weekdays(26)
        cls.spot = patch.object(mcx_candles, "spot_closes", return_value=spot_for(cls.days))
        cls.spot.start()
        write_sessions(cls.days[:5], 20)
        cls.early = mcx_model.run(ms(cls.days[4] + timedelta(days=1)))
        cls.models_after_early = (tick_store.directory() / "models").exists()
        write_sessions(cls.days[5:25], 20, seed=4)
        cls.report = mcx_model.run(ms(cls.days[24] + timedelta(days=1)))

    @classmethod
    def tearDownClass(cls):
        cls.spot.stop()
        cls.env.stop()
        cls.temp.cleanup()

    def test_a_stages_gate_and_the_planted_signal(self):
        self.assertEqual(self.early["models"]["GOLDM_15m"], {"stage": "collecting", "days": 5})
        self.assertFalse(self.models_after_early)
        entry = self.report["models"]["GOLDM_15m"]
        self.assertEqual((entry["stage"], entry["days"]), ("preliminary", 25))
        self.assertGreater(entry["walk_forward"]["hit_rate"], 55)
        self.assertFalse(self.report["edge_proven"])  # never before the final stage
        self.assertTrue((tick_store.directory() / "models" / "mcx-GOLDM-15m.json").is_file())

    def test_b_later_days_cannot_change_earlier_walk_forward_predictions(self):
        data = mcx_model.dataset("GOLDM", "15m")
        kept = mcx_model.usable_days(data, "15m")
        before = mcx_model.walk_forward(data, kept)
        changed = data.copy()
        last = changed.date == kept[-1]
        changed.loc[last, ["ret_1", "imbalance_5", "next_ret"]] *= -3
        changed.loc[last, "label"] = 1 - changed.loc[last, "label"]
        after = mcx_model.walk_forward(changed, kept)
        np.testing.assert_allclose(before[before.date < kept[-1]].p_up.to_numpy(),
                                   after[after.date < kept[-1]].p_up.to_numpy())

    def test_c_one_shadow_forecast_per_closed_bar_then_scored(self):
        today = self.days[25]
        write_sessions([today], 20, seed=13, minutes=200)  # the current session, 09:00-12:20 IST
        now = ms(today.replace(hour=12, minute=16, second=40))  # 90 s+ after the 12:15 boundary
        self.assertGreaterEqual(mcx_model.forecast_if_due(now), 1)
        self.assertEqual(mcx_model.forecast_if_due(now + 1000), 0)  # same boundary: nothing new
        self.assertEqual(mcx_model.forecast_closed_bars(now + 2000), 0)  # same bar: never twice
        rows = mcx_model.forecasts("15m")
        self.assertEqual(rows[-1]["bar_end"], ms(today.replace(hour=12, minute=15)))
        self.assertGreaterEqual(rows[-1]["issued_at"], rows[-1]["bar_end"])
        self.assertEqual(rows[-1]["status"], "shadow")
        scored = mcx_model.score_forward("GOLDM", "15m", mcx_model.dataset("GOLDM", "15m"))
        self.assertEqual(scored["issued"], 1)


class RandomFinalTests(Case):
    def test_random_books_do_not_pass_the_final_test(self):
        days = weekdays(40)
        write_sessions(days, 0, seed=9)
        with self.spot(days):
            report = mcx_model.run(ms(days[-1] + timedelta(days=1)))
        entry = report["models"]["GOLDM_15m"]
        self.assertEqual(entry["stage"], "final")
        self.assertFalse(entry["walk_forward"]["passed"])
        self.assertFalse(report["edge_proven"])


if __name__ == "__main__":
    unittest.main()
