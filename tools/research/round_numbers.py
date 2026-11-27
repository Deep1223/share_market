"""Research for docs/knowledge/07-round-numbers.md: do round numbers act as Osler (2000, 2003, 2005) describes, on our
15-minute MT5 candles (about 4 years, rollover window left out)?

Two events per level, judged at a bar's close:
- touch: the bar's high reaches a level from below (or its low from above) but the bar closes back on the near side.
  Osler: take-profit orders cluster AT round numbers, so the price should tend to turn back (predicted: reversal).
- cross: the close moves through a level. Osler: stop-loss orders cluster just BEYOND round numbers, so crossing should
  speed the move up (predicted: continuation).
For each, the next 4 bars' (1 hour's) return signed in the predicted direction, in bps, with a t-statistic. The
control is the same grid shifted by an arbitrary 37% of a step: if round levels matter, they should beat it.

Usage: python tools/research/round_numbers.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions as ss  # noqa: E402

from app.db import connect  # noqa: E402

GRIDS = {"XAUUSD": (10.0, 50.0), "EURUSD": (0.0050, 0.0100), "GBPUSD": (0.0050, 0.0100)}
AHEAD = 4
SHIFT = 0.37


def events(g: pd.DataFrame, step: float, offset: float) -> pd.DataFrame:
    """Touch and cross events against levels k*step + offset, with the next-hour return signed by the prediction."""
    c, h, lo, prev = g["close"].to_numpy(), g["high"].to_numpy(), g["low"].to_numpy(), g["close"].shift().to_numpy()
    ahead = (g["close"].shift(-AHEAD) / g["close"] - 1).to_numpy()
    # the nearest level above and below the previous close
    above = np.ceil((prev - offset) / step) * step + offset
    below = np.floor((prev - offset) / step) * step + offset
    rows = []
    up_touch = (h >= above) & (c < above)       # tested a level above and fell back: predicted down
    dn_touch = (lo <= below) & (c > below)      # tested a level below and bounced: predicted up
    up_cross = (prev < above) & (c >= above)    # closed through a level above: predicted up (continuation)
    dn_cross = (prev > below) & (c <= below)    # closed through a level below: predicted down
    for kind, mask, sign in (("touch", up_touch, -1), ("touch", dn_touch, 1), ("cross", up_cross, 1), ("cross", dn_cross, -1)):
        sel = mask & np.isfinite(ahead) & np.isfinite(prev)
        rows.append(pd.DataFrame({"kind": kind, "signed": sign * ahead[sel]}))
    return pd.concat(rows)


def summary(e: pd.DataFrame) -> str:
    out = []
    for kind in ("touch", "cross"):
        x = e.loc[e["kind"] == kind, "signed"] * 1e4
        t = x.mean() / (x.std() / np.sqrt(len(x))) if len(x) > 1 else np.nan
        out.append(f"{kind}: n={len(x):>6} mean {x.mean():+5.2f} bps (t {t:+5.1f})")
    return "   ".join(out)


def main() -> None:
    conn = connect()
    print(f"next {AHEAD} bars' return, signed so that + = Osler's prediction (touch: reversal, cross: continuation)")
    for symbol, steps in GRIDS.items():
        raw = pd.read_sql("SELECT * FROM candles WHERE symbol = ? AND interval = '15m' ORDER BY ts", conn, params=(symbol,))
        g = ss.add_sessions(raw)
        g = g[g["to_rollover"].abs() > 90].reset_index(drop=True)
        for step in steps:
            print(f"{symbol} step {step:g}")
            print("   round  ", summary(events(g, step, 0.0)))
            print("   control", summary(events(g, step, SHIFT * step)))




ROUND = ["round_dist", "round_touch"]


def add_round(g: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Signed distance from the close to the nearest big round level (100 pips / $50), in units of recent 15m
    volatility, and whether this bar touched one and closed back (the 'magnet' events above)."""
    step = GRIDS[symbol][1]
    c, h, lo = g["close"], g["high"], g["low"]
    nearest = (c / step).round() * step
    vol = c.pct_change().rolling(96).std() * c
    g["round_dist"] = (c - nearest) / vol
    above = np.ceil(c.shift() / step) * step
    below = np.floor(c.shift() / step) * step
    g["round_touch"] = np.where((h >= above) & (c < above), -1.0, np.where((lo <= below) & (c > below), 1.0, 0.0))
    return g


def model_test() -> None:
    import multi_timeframe as mt
    import triple_barrier as tb
    from app.config import TICKERS
    from app.features import FEATURES, build
    conn = connect()
    parts = []
    for symbol in TICKERS:
        raw = pd.read_sql("SELECT * FROM candles WHERE symbol = ? AND interval = '15m' ORDER BY ts", conn, params=(symbol,))
        g = build(raw, "15m").assign(symbol=symbol)
        g = pd.concat([g, tb.barrier_labels(raw, 8, 1.0)], axis=1)
        g = add_round(ss.add_sessions(mt.add_mtf(g, *mt.higher(conn, symbol))), symbol)
        g["cost"] = tb.COST[symbol] / g["close"]
        parts.append(g)
    df = pd.concat(parts, ignore_index=True).dropna(subset=["rsi_14", "volatility_12", "ret_12", "tb_width", "round_dist"])
    df = df[df["to_rollover"].abs() > 90].reset_index(drop=True)
    base = FEATURES + mt.MTF
    for name, feats in (("16 + higher timeframe", base), ("16 + higher timeframe + round numbers", base + ROUND)):
        tb.FEATURES[:] = feats
        bar = tb.walk_forward(df, "tb_label", purge=True)
        side = np.where(bar["p"] >= 0.5, 1, -1)
        decided = bar["tb_label"].notna()
        right = decided & (side == np.where(bar["tb_label"] == 1, 1, -1))
        gross = np.where(decided, np.where(right, bar["tb_width"], -bar["tb_width"]),
                         np.where(bar["tb_both"], -bar["tb_width"], side * bar["tb_ret_h"]))
        bar = bar.assign(right=right, gross=gross, net=gross - bar["cost"])
        print(f"{name} - barrier model (2 h, timeouts counted, rollover left out):")
        tb.report("all pairs", bar, "net")
        for symbol, rows in bar.groupby("symbol"):
            tb.report(symbol, rows[(rows["p"] - 0.5).abs() >= 0.08], "net")


if __name__ == "__main__":
    model_test() if "--model" in sys.argv else main()
