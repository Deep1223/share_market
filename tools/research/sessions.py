"""Research for docs/knowledge/03-sessions.md: do trading-session features help on top of the higher-timeframe ones?

Today's models see the time only as minute_of_day in IST, a fixed UTC+5:30 clock. London and New York move their clocks
for summer time, so in IST their opens, the WM/R 4 pm London fix and the 5 pm New York rollover shift by an hour twice a
year. These features read each session on its own local clock:

- min_london, min_newyork, min_tokyo: minutes since local midnight in that city (DST-aware)
- to_fix: minutes from the 16:00 London WM/R fix (negative before it), capped at +/-180
- to_lbma: minutes from the nearer LBMA gold auction start (10:30 or 15:00 London), capped at +/-180
- to_rollover: minutes from 17:00 New York, capped at +/-180
- overlap: London (08:00-16:00) and New York (08:00-17:00) business hours both open

Usage: python tools/research/sessions.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import multi_timeframe as mt  # noqa: E402
import triple_barrier as tb  # noqa: E402

from app.config import TICKERS  # noqa: E402
from app.db import connect  # noqa: E402
from app.features import FEATURES, build  # noqa: E402

SESSION = ["min_london", "min_newyork", "min_tokyo", "to_fix", "to_lbma", "to_rollover", "overlap"]
CAP = 180


def _minutes(local: pd.Series) -> pd.Series:
    return local.dt.hour * 60 + local.dt.minute


def add_sessions(g: pd.DataFrame) -> pd.DataFrame:
    """Session clocks at each 15m bar's close (the moment it is decided)."""
    at = pd.to_datetime(g["ts"] + 15 * 60_000, unit="ms", utc=True)
    london = _minutes(at.dt.tz_convert("Europe/London"))
    newyork = _minutes(at.dt.tz_convert("America/New_York"))
    g = g.assign(min_london=london, min_newyork=newyork, min_tokyo=_minutes(at.dt.tz_convert("Asia/Tokyo")))
    g["to_fix"] = (london - 16 * 60).clip(-CAP, CAP)
    near = np.where((london - 630).abs() <= (london - 900).abs(), london - 630, london - 900)
    g["to_lbma"] = np.clip(near, -CAP, CAP)
    g["to_rollover"] = (newyork - 17 * 60).clip(-CAP, CAP)
    g["overlap"] = ((london >= 480) & (london < 960) & (newyork >= 480) & (newyork < 1020)).astype(float)
    return g


def main() -> None:
    conn = connect()
    parts = []
    for symbol in TICKERS:
        raw = pd.read_sql("SELECT * FROM candles WHERE symbol = ? AND interval = '15m' ORDER BY ts", conn, params=(symbol,))
        g = build(raw, "15m").assign(symbol=symbol)
        g = pd.concat([g, tb.barrier_labels(raw, 8, 1.0)], axis=1)
        g = add_sessions(mt.add_mtf(g, *mt.higher(conn, symbol)))
        g["cost"] = tb.COST[symbol] / g["close"]
        parts.append(g)
    df = pd.concat(parts, ignore_index=True).dropna(subset=["rsi_14", "volatility_12", "ret_12", "tb_width"])

    # How the pairs actually move by London hour (the data behind the session idea), mean 15m return in bps
    by_hour = df.assign(hour=df["min_london"] // 60).groupby(["symbol", "hour"])["next_ret"].agg(["mean", "std", "count"])
    print("mean next-15m return by London hour (bps), with t-stat:")
    table = (by_hour["mean"] * 1e4).round(2).unstack("hour")
    tstat = (by_hour["mean"] / (by_hour["std"] / np.sqrt(by_hour["count"]))).round(1).unstack("hour")
    if "--tables" in sys.argv:
        print(table.to_string())
        print(tstat.to_string())
    vol = (df.assign(hour=df["min_london"] // 60).groupby(["symbol", "hour"])["next_ret"].std() * 1e4).round(1).unstack("hour")
    if "--tables" in sys.argv:
        print("15m volatility by London hour (bps):")
        print(vol.to_string())

    base_feats = FEATURES + mt.MTF
    sets = [("16 + higher timeframe", base_feats), ("16 + higher timeframe + sessions", base_feats + SESSION)]
    if "--no-rollover" in sys.argv:
        # Train and test without the rollover hours: their bid-only jumps are a spread artifact, not a move to learn
        df = df[df["to_rollover"].abs() > 90].reset_index(drop=True)
        sets.insert(0, ("16 features (today)", list(FEATURES)))
        print(f"rollover window (+/-90 min around 17:00 New York) left out: {len(df)} rows")
    for name, feats in sets:
        tb.FEATURES[:] = feats
        base = tb.walk_forward(df, "label", purge=False)
        side = np.where(base["p"] >= 0.5, 1, -1)
        base = base.assign(right=(side == np.where(base["label"] == 1, 1, -1)),
                           gross=side * base["next_ret"], net=side * base["next_ret"] - base["cost"])
        print(f"{name} - next-candle model:")
        tb.report("all pairs", base, "net")
        # Bid-based bars rise as the rollover's wide spread narrows again: not tradable. Leave those hours out.
        tb.report("no rollover", base[base["to_rollover"].abs() > 90], "net")
        bar = tb.walk_forward(df, "tb_label", purge=True)
        side = np.where(bar["p"] >= 0.5, 1, -1)
        decided = bar["tb_label"].notna()
        right = decided & (side == np.where(bar["tb_label"] == 1, 1, -1))
        gross = np.where(decided, np.where(right, bar["tb_width"], -bar["tb_width"]),
                         np.where(bar["tb_both"], -bar["tb_width"], side * bar["tb_ret_h"]))
        bar = bar.assign(right=right, gross=gross, net=gross - bar["cost"])
        print(f"{name} - barrier model (2 h, timeouts counted):")
        tb.report("all pairs", bar, "net")
        tb.report("no rollover", bar[bar["to_rollover"].abs() > 90], "net")


if __name__ == "__main__":
    main()
