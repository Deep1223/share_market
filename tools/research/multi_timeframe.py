"""Research for docs/knowledge/02-multi-timeframe.md: do higher-timeframe features (the last completed hour, the last
completed 09:30 IST day, and the move since that day's close) help the 15-minute models?

A 15m bar starting at t is decided at its close, t + 15 min. A higher bar may feed it only once that bar has closed:
an hour starting at T is usable from T + 1 h, a day from the next day's start. merge_asof on those "available from"
times does the alignment, and a leak test recomputes the features with every later price changed and checks that
nothing moves.

Same walk-forward, purging, timeouts and assumed costs as triple_barrier.py.

Usage: python tools/research/multi_timeframe.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import triple_barrier as tb  # noqa: E402

from app.config import TICKERS  # noqa: E402
from app.db import connect  # noqa: E402
from app.features import FEATURES, _rsi, build  # noqa: E402

HOUR, DAY = 3_600_000, 86_400_000
MTF = ["h1_ret_1", "h1_ret_4", "h1_ema_21", "h1_rsi_14", "d1_ret_1", "d1_ret_5", "d1_ema_21", "d1_range_pos",
       "since_d1_close"]


def higher(conn, symbol: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The pair's hourly and daily features, each row stamped with the time it becomes known (`avail`)."""
    h = pd.read_sql("SELECT ts, close FROM candles WHERE symbol = ? AND interval = '1h' ORDER BY ts", conn, params=(symbol,))
    h["avail"] = h["ts"] + HOUR
    c = h["close"]
    h["h1_ret_1"], h["h1_ret_4"] = c.pct_change(), c.pct_change(4)
    h["h1_ema_21"] = c / c.ewm(span=21, adjust=False).mean() - 1
    h["h1_rsi_14"] = _rsi(c)
    d = pd.read_sql("SELECT ts, high, low, close FROM candles WHERE symbol = ? AND interval = '1d' ORDER BY ts", conn, params=(symbol,))
    d["avail"] = d["ts"].shift(-1).fillna(np.inf)  # a day is final when the next one starts (Friday's: Monday)
    c = d["close"]
    d["d1_ret_1"], d["d1_ret_5"] = c.pct_change(), c.pct_change(5)
    d["d1_ema_21"] = c / c.ewm(span=21, adjust=False).mean() - 1
    d["d1_close"], d["d1_high"], d["d1_low"] = c, d["high"], d["low"]
    return h, d


def add_mtf(g: pd.DataFrame, h: pd.DataFrame, d: pd.DataFrame) -> pd.DataFrame:
    """Higher-timeframe features joined to 15m rows by what was known at each 15m bar's close."""
    g = g.assign(decided=(g["ts"] + 15 * 60_000).astype(float)).sort_values("decided")
    hcols = ["avail", "h1_ret_1", "h1_ret_4", "h1_ema_21", "h1_rsi_14"]
    dcols = ["avail", "d1_ret_1", "d1_ret_5", "d1_ema_21", "d1_close", "d1_high", "d1_low"]
    g = pd.merge_asof(g, h[hcols].astype(float).sort_values("avail"), left_on="decided", right_on="avail",
                      direction="backward").drop(columns="avail")
    g = pd.merge_asof(g, d[dcols].astype(float).replace(np.inf, np.nan).dropna(subset=["avail"]).sort_values("avail"),
                      left_on="decided", right_on="avail", direction="backward").drop(columns="avail")
    g["d1_range_pos"] = (g["close"] - g["d1_low"]) / (g["d1_high"] - g["d1_low"])
    g["since_d1_close"] = g["close"] / g["d1_close"] - 1
    return g.drop(columns=["d1_close", "d1_high", "d1_low", "decided"]).sort_values("ts").reset_index(drop=True)


def leak_test(conn, symbol: str) -> None:
    """Features up to a cut-off must not change when every later price changes."""
    raw = pd.read_sql("SELECT * FROM candles WHERE symbol = ? AND interval = '15m' ORDER BY ts", conn, params=(symbol,))
    h, d = higher(conn, symbol)
    cut = raw["ts"].iloc[len(raw) * 3 // 4]
    base = add_mtf(build(raw, "15m"), h, d)
    noisy = [x.copy() for x in (h, d)]
    for x in noisy:  # wreck everything known only after the cut-off
        later = x["avail"] > cut + 15 * 60_000
        for col in [c for c in x.columns if c.startswith(("h1_", "d1_"))]:
            x.loc[later, col] = 999.0
    test = add_mtf(build(raw, "15m"), *noisy)
    keep = base["ts"] <= cut
    a, b = base.loc[keep, MTF].to_numpy(), test.loc[keep, MTF].to_numpy()
    assert np.allclose(np.nan_to_num(a, nan=-1), np.nan_to_num(b, nan=-1)), f"{symbol}: future data leaks into features"
    print(f"leak test {symbol}: OK ({keep.sum()} rows unchanged)")


def main() -> None:
    conn = connect()
    leak_test(conn, "EURUSD")
    parts = []
    for symbol in TICKERS:
        raw = pd.read_sql("SELECT * FROM candles WHERE symbol = ? AND interval = '15m' ORDER BY ts", conn, params=(symbol,))
        g = build(raw, "15m").assign(symbol=symbol)
        g = pd.concat([g, tb.barrier_labels(raw, 8, 1.0)], axis=1)
        g = add_mtf(g, *higher(conn, symbol))
        g["cost"] = tb.COST[symbol] / g["close"]
        parts.append(g)
    df = pd.concat(parts, ignore_index=True).dropna(subset=["rsi_14", "volatility_12", "ret_12", "tb_width"])
    print(f"rows {len(df)}; higher-timeframe features present on {df[MTF].notna().all(axis=1).mean():.1%}")

    for name, feats in (("16 features (today)", FEATURES), ("16 + higher timeframe", FEATURES + MTF)):
        tb.FEATURES[:] = feats  # triple_barrier's walk_forward reads this list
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
            tb.report(symbol, rows[(rows["p"] - 0.5).abs() >= 0.05], "net")


if __name__ == "__main__":
    main()
