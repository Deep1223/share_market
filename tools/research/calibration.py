"""Research for docs/knowledge/21-calibration.md: when CandleCast's 15-minute model says "58%", is it right 58% of the
time? Reliability of the walk-forward probabilities (16 + higher-timeframe features, rollover window left out), and
what histogram-binning calibration fitted on EARLIER folds does to them.

Usage: python tools/research/calibration.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import multi_timeframe as mt  # noqa: E402
import sessions as ss  # noqa: E402
import triple_barrier as tb  # noqa: E402

from app.config import TICKERS  # noqa: E402
from app.db import connect  # noqa: E402
from app.features import FEATURES, build  # noqa: E402

EDGES = np.array([0, 0.42, 0.45, 0.48, 0.50, 0.52, 0.55, 0.58, 1.0])


def reliability(p: np.ndarray, y: np.ndarray) -> tuple[pd.DataFrame, float]:
    """Per probability band: count, mean forecast, observed up-rate; and the expected calibration error (ECE)."""
    band = np.digitize(p, EDGES[1:-1])
    rows = []
    for b in range(len(EDGES) - 1):
        m = band == b
        if m.any():
            rows.append({"band": f"{EDGES[b]:.2f}-{EDGES[b + 1]:.2f}", "n": int(m.sum()),
                         "forecast": p[m].mean(), "observed": y[m].mean()})
    t = pd.DataFrame(rows)
    ece = float((t["n"] * (t["forecast"] - t["observed"]).abs()).sum() / t["n"].sum())
    return t, ece


def binning_calibrate(train_p, train_y, p, bins=20):
    """Histogram binning: replace a forecast by the observed up-rate of its quantile bin in earlier data."""
    edges = np.unique(np.quantile(train_p, np.linspace(0, 1, bins + 1)))
    idx_train = np.clip(np.searchsorted(edges, train_p, side="right") - 1, 0, len(edges) - 2)
    rate = pd.Series(train_y).groupby(idx_train).mean()
    idx = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, len(edges) - 2)
    return pd.Series(idx).map(rate).fillna(train_y.mean()).to_numpy()


def main() -> None:
    conn = connect()
    parts = []
    for symbol in TICKERS:
        raw = pd.read_sql("SELECT * FROM candles WHERE symbol = ? AND interval = '15m' ORDER BY ts", conn, params=(symbol,))
        g = build(raw, "15m").assign(symbol=symbol)
        g = pd.concat([g, tb.barrier_labels(raw, 8, 1.0)], axis=1)
        g = ss.add_sessions(mt.add_mtf(g, *mt.higher(conn, symbol)))
        parts.append(g)
    df = pd.concat(parts, ignore_index=True).dropna(subset=["rsi_14", "volatility_12", "ret_12", "tb_width"])
    df = df[df["to_rollover"].abs() > 90].reset_index(drop=True)
    tb.FEATURES[:] = FEATURES + mt.MTF

    for label, purge in (("label", False), ("tb_label", True)):
        oos = tb.walk_forward(df, label, purge=purge).dropna(subset=[label])
        oos = oos.sort_values("ts")
        p, y = oos["p"].to_numpy(), oos[label].to_numpy()
        table, ece = reliability(p, y)
        name = "next-candle" if label == "label" else "barrier (decided bars)"
        print(f"\n{name}: raw walk-forward probabilities, ECE {ece * 100:.2f} pp, Brier {np.mean((p - y) ** 2):.4f}")
        print(table.round(4).to_string(index=False))
        # calibrate each later fifth with everything before it
        cuts = np.array_split(np.arange(len(oos)), 5)
        cal = np.full(len(oos), np.nan)
        for k in range(1, 5):
            before = np.concatenate(cuts[:k])
            cal[cuts[k]] = binning_calibrate(p[before], y[before], p[cuts[k]])
        m = ~np.isnan(cal)
        table2, ece2 = reliability(cal[m], y[m])
        _, ece_raw_same = reliability(p[m], y[m])
        print(f"{name}: calibrated on earlier data (last 4/5), ECE {ece2 * 100:.2f} pp vs raw {ece_raw_same * 100:.2f} pp, "
              f"Brier {np.mean((cal[m] - y[m]) ** 2):.4f} vs {np.mean((p[m] - y[m]) ** 2):.4f}")
        print(table2.round(4).to_string(index=False))
        print(f"share of forecasts at >= 0.58 or <= 0.42 (Paper Trading's auto threshold): raw {np.mean(np.abs(p - 0.5) >= 0.08):.2%}, "
              f"calibrated {np.mean(np.abs(cal[m] - 0.5) >= 0.08):.2%}")


if __name__ == "__main__":
    main()
