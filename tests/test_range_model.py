"""Range Model: past-only features, honest holdout, artifacts and forecast shape."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from app import range_model
from app.research_features import prepare


def candles(days=160, frequency="1h"):
    timestamps = []
    for date in pd.bdate_range("2024-01-01", periods=days, tz="UTC"):
        timestamps.extend(pd.date_range(date, periods=24, freq=frequency))
    rng = np.random.default_rng(11)
    parts = []
    hours = pd.DatetimeIndex(timestamps).hour.values
    for symbol, base in [("XAUUSD", 2000.), ("EURUSD", 1.1), ("GBPUSD", 1.3)]:
        # busier hours move more, so there is something real to learn
        scale = np.where((hours >= 12) & (hours <= 16), .003, .001)
        returns = rng.normal(0, 1, len(timestamps)) * scale
        close = base * np.exp(np.cumsum(returns))
        opened = np.r_[base, close[:-1]]
        wick = np.abs(rng.normal(0, 1, len(timestamps))) * scale * .5
        parts.append(pd.DataFrame({"symbol": symbol, "ts": pd.DatetimeIndex(timestamps).as_unit("ns").asi8 // 1_000_000,
                                   "open": opened, "close": close, "high": np.maximum(opened, close) * (1 + wick),
                                   "low": np.minimum(opened, close) * (1 - wick), "volume": 100.}))
    return pd.concat(parts, ignore_index=True)


class RangeFeatureTests(unittest.TestCase):
    def test_future_bars_cannot_change_past_features(self):
        raw = candles(120)
        cutoff = int(raw.ts.sort_values().iloc[len(raw) * 2 // 3])
        rows, _ = prepare(raw, "1h")
        old = range_model.add_range_features(rows, "1h")
        future = raw.copy()
        future.loc[future.ts > cutoff, ["open", "close", "high", "low"]] *= 1.7
        rows2, _ = prepare(future, "1h")
        new = range_model.add_range_features(rows2, "1h")
        # rows whose next bar is still before the cutoff must match exactly, targets included
        keep_old = old[old.ts + 3_600_000 <= cutoff].sort_values(["symbol", "ts"])
        keep_new = new[new.ts + 3_600_000 <= cutoff].sort_values(["symbol", "ts"])
        cols = range_model.RANGE
        pd.testing.assert_frame_equal(keep_old[cols].reset_index(drop=True), keep_new[cols].reset_index(drop=True))

    def test_next_season_never_reads_the_coming_bar(self):
        raw = candles(120)
        rows = range_model.add_range_features(prepare(raw, "1h")[0], "1h")
        one = rows[rows.symbol == "EURUSD"].sort_values("ts").reset_index(drop=True)
        i = len(one) - 50
        spiked = raw.copy()
        target_ts = int(one.ts[i]) + 3_600_000
        k = (spiked.symbol == "EURUSD") & (spiked.ts == target_ts)
        spiked.loc[k, "high"] *= 1.05  # a huge next bar
        again = range_model.add_range_features(prepare(spiked, "1h")[0], "1h")
        two = again[again.symbol == "EURUSD"].sort_values("ts").reset_index(drop=True)
        self.assertAlmostEqual(one.next_season[i], two.next_season[i])
        self.assertGreater(two.next_rng[i], one.next_rng[i])  # only the target moved

    def test_big_label_compares_next_bar_with_recent_median(self):
        rows = range_model.add_range_features(prepare(candles(80), "1h")[0], "1h")
        labeled = rows[rows.big.notna()]
        self.assertTrue(((labeled.next_rng > labeled.rng_med96) == (labeled.big == 1)).all())


class RangeModelTests(unittest.TestCase):
    def test_train_save_load_forecast(self):
        raw = candles(160)
        when = pd.to_datetime(raw.ts, unit="ms", utc=True)
        wednesday_10 = raw.ts[(when.dt.dayofweek == 2) & (when.dt.hour == 10)].max()
        raw = raw[raw.ts <= wednesday_10]  # the coming bar is a normal weekday slot (Friday night has none)
        with tempfile.TemporaryDirectory() as tmp, patch.object(range_model, "DIRECTORY", Path(tmp)):
            now = int(raw.ts.max()) + 2 * 3_600_000
            info = range_model.train("1h", raw=raw, now_ms=now, rounds=40)
            h = info["holdout"]
            self.assertLess(h["train"]["until"], h["test"]["from"])
            self.assertTrue(0 <= h["band_coverage"] <= 1)
            self.assertGreater(h["big_accuracy"], .55)  # busy hours are learnable
            out = range_model.forecast("1h", raw=raw, now_ms=now)
            self.assertEqual(out["state"], "ok")
            self.assertEqual(set(out["pairs"]), {"XAUUSD", "EURUSD", "GBPUSD"})
            for v in out["pairs"].values():
                self.assertLessEqual(v["band_low"], v["band_high"])
                self.assertTrue(0 <= v["p_big"] <= 1)
                self.assertGreater(v["expected_range"], 0)
                self.assertEqual(v["target_ts"] - v["source_ts"], 3_600_000)

    def test_untrained_and_stale_schema_are_not_served(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(range_model, "DIRECTORY", Path(tmp)):
            self.assertEqual(range_model.forecast("1h", raw=candles(30))["state"], "untrained")
            folder, files, meta = range_model._paths("1h")
            folder.mkdir(parents=True)
            for p in files.values():
                p.write_text("x")
            meta.write_text('{"version": "old", "columns": []}')
            self.assertIsNone(range_model.load("1h"))

    def test_rejects_daily(self):
        with self.assertRaises(ValueError):
            range_model.load_rows("1d", raw=candles(10))


if __name__ == "__main__":
    unittest.main()
