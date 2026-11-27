"""Research for docs/knowledge/05-volatility-regime.md, on 15-minute MT5 candles:

1. Is volatility more predictable than direction? A HAR-style regression (Corsi 2009) of the next 2 hours' realized
   volatility on the last 2 hours, 8 hours and day, trained on the first half of the data and scored on the second.
2. Do regime features (volatility ratios, Kaufman's efficiency ratio, Wilder's ADX) help the models on top of the
   higher-timeframe set? Same walk-forward, purging, timeouts, assumed costs; the rollover window is left out.

Usage: python tools/research/regime.py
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

REGIME = ["rv_8_96", "rv_96_1920", "er_12", "er_48", "adx_14"]


def realized(r: pd.Series, n: int) -> pd.Series:
    return np.sqrt((r ** 2).rolling(n, min_periods=n).mean())


def add_regime(g: pd.DataFrame) -> pd.DataFrame:
    """Regime features from the bar's own past only."""
    c, h, lo = g["close"], g["high"], g["low"]
    r = np.log(c).diff()
    g["rv_8_96"] = realized(r, 8) / realized(r, 96)            # last 2 h vs last day
    g["rv_96_1920"] = realized(r, 96) / realized(r, 1920)      # last day vs last ~20 days
    for n in (12, 48):  # Kaufman: |net move| / sum of |bar moves|, 1 = straight line, 0 = churn
        g[f"er_{n}"] = (c - c.shift(n)).abs() / c.diff().abs().rolling(n).sum()
    tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(axis=1)
    up, down = h.diff(), -lo.diff()
    plus = np.where((up > down) & (up > 0), up, 0.0)
    minus = np.where((down > up) & (down > 0), down, 0.0)
    a = 1 / 14  # Wilder's smoothing
    atr = tr.ewm(alpha=a, adjust=False).mean()
    pdi = 100 * pd.Series(plus, index=g.index).ewm(alpha=a, adjust=False).mean() / atr
    mdi = 100 * pd.Series(minus, index=g.index).ewm(alpha=a, adjust=False).mean() / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi)
    g["adx_14"] = dx.ewm(alpha=a, adjust=False).mean()
    return g


def volatility_vs_direction(df: pd.DataFrame) -> None:
    """Out-of-sample R^2 of next-2h log realized volatility (HAR) vs of next-2h return (same regressors)."""
    print("Is volatility predictable? (train on first half of time, score on second half)")
    for symbol, g in df.groupby("symbol"):
        g = g.sort_values("ts").copy()
        r = np.log(g["close"]).diff()
        rv = lambda n: np.log(realized(r, n) + 1e-12)  # noqa: E731
        x = pd.DataFrame({"rv8": rv(8), "rv32": rv(32), "rv96": rv(96)})
        y_vol = np.log(realized(r, 8).shift(-8) + 1e-12)
        y_ret = np.log(g["close"]).shift(-8) - np.log(g["close"])
        keep = x.notna().all(axis=1) & y_vol.notna() & np.isfinite(y_vol) & y_ret.notna()
        x, y_vol, y_ret = x[keep], y_vol[keep], y_ret[keep]
        half = len(x) // 2
        X = np.column_stack([np.ones(len(x)), x.to_numpy()])
        for name, y in (("volatility", y_vol.to_numpy()), ("direction (return)", y_ret.to_numpy())):
            beta, *_ = np.linalg.lstsq(X[:half], y[:half], rcond=None)
            pred = X[half:] @ beta
            r2 = 1 - np.sum((y[half:] - pred) ** 2) / np.sum((y[half:] - y[:half].mean()) ** 2)
            print(f"  {symbol} next 2h {name:<19} out-of-sample R^2 = {r2:7.3f}")


def main() -> None:
    conn = connect()
    parts = []
    for symbol in TICKERS:
        raw = pd.read_sql("SELECT * FROM candles WHERE symbol = ? AND interval = '15m' ORDER BY ts", conn, params=(symbol,))
        g = build(raw, "15m").assign(symbol=symbol)
        g = pd.concat([g, tb.barrier_labels(raw, 8, 1.0)], axis=1)
        g = add_regime(ss.add_sessions(mt.add_mtf(g, *mt.higher(conn, symbol))))
        g["cost"] = tb.COST[symbol] / g["close"]
        parts.append(g)
    df = pd.concat(parts, ignore_index=True)
    volatility_vs_direction(df)
    df = df.dropna(subset=["rsi_14", "volatility_12", "ret_12", "tb_width", "rv_96_1920"])
    df = df[df["to_rollover"].abs() > 90].reset_index(drop=True)
    for col in REGIME:
        df[col] = df[col].replace([np.inf, -np.inf], np.nan)
    print(f"rows {len(df)} (rollover window left out)")

    base_feats = FEATURES + mt.MTF
    for name, feats in (("16 + higher timeframe", base_feats), ("16 + higher timeframe + regime", base_feats + REGIME)):
        tb.FEATURES[:] = feats
        base = tb.walk_forward(df, "label", purge=False)
        side = np.where(base["p"] >= 0.5, 1, -1)
        base = base.assign(right=(side == np.where(base["label"] == 1, 1, -1)),
                           gross=side * base["next_ret"], net=side * base["next_ret"] - base["cost"])
        print(f"{name} - next-candle model:")
        tb.report("all pairs", base, "net")
        bar = tb.walk_forward(df, "tb_label", purge=True)
        side = np.where(bar["p"] >= 0.5, 1, -1)
        decided = bar["tb_label"].notna()
        right = decided & (side == np.where(bar["tb_label"] == 1, 1, -1))
        gross = np.where(decided, np.where(right, bar["tb_width"], -bar["tb_width"]),
                         np.where(bar["tb_both"], -bar["tb_width"], side * bar["tb_ret_h"]))
        bar = bar.assign(right=right, gross=gross, net=gross - bar["cost"])
        print(f"{name} - barrier model (2 h, timeouts counted):")
        tb.report("all pairs", bar, "net")
        for symbol, rows in bar.groupby("symbol"):
            tb.report(symbol, rows[(rows["p"] - 0.5).abs() >= 0.08], "net")
        if "regime" in name:  # where does the confident barrier model make or lose money, by efficiency ratio?
            conf = bar[(bar["p"] - 0.5).abs() >= 0.08].copy()
            conf["er_band"] = pd.qcut(conf["er_48"], 3, labels=["choppy", "middle", "trending"])
            print("  confident barrier trades by 12-hour efficiency ratio (gross / net bps):")
            print((conf.groupby("er_band", observed=True)[["gross", "net"]].mean() * 1e4).round(2).to_string())


if __name__ == "__main__":
    main()
