"""Research for docs/knowledge/01-target.md: on our 15-minute MT5 candles, does asking "which barrier is hit first"
(triple-barrier labels) beat asking "does the next candle close up" once the spread is paid?

Both models get the same 16 features (app/features.py) and the same walk-forward as app/train.py: the second half of
the days in 5 blocks, each predicted by a model trained only on earlier days. The barrier model is also purged: a
training label that ends inside the test block is dropped, so no outcome from the test period leaks into training.

Usage: python tools/research/triple_barrier.py [horizon_bars] [width_k]
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import lightgbm as lgb  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from app import mt5_feed  # noqa: E402
from app.config import TICKERS  # noqa: E402
from app.db import connect  # noqa: E402
from app.features import FEATURES, build  # noqa: E402
from app.train import FOLDS, PARAMS, ROUNDS  # noqa: E402

BAR_MS = 15 * 60_000
THRESHOLDS = (0.0, 0.02, 0.05, 0.08)  # trade only when |p - 0.5| is at least this
# Round-trip cost per trade, in price units. An ASSUMPTION for a retail account (spread + commission), not a fact:
# MetaQuotes-Demo's bars store a 0 spread for EURUSD/GBPUSD, so they can't tell us. Real costs vary by broker.
COST = {"XAUUSD": 0.35, "EURUSD": 0.00010, "GBPUSD": 0.00013}


def spreads() -> dict[str, float]:
    """Each pair's median spread over its last 20,000 15m bars, in price units (MT5 stores it in points)."""
    return {symbol: float(np.median(mt5_feed.rates(symbol, "15m", 20_000)["spread"])) * mt5_feed.point(symbol)
            for symbol in TICKERS}


def barrier_labels(g: pd.DataFrame, horizon: int, k: float) -> pd.DataFrame:
    """For each bar: barriers k * sigma * sqrt(horizon) above and below its close (sigma: EWM std of 15m returns,
    span 100, known at that close), then which one the next `horizon` bars touch first. Both touched in the same
    bar (order unknown) or neither: no label. A window across a weekend gap: no label."""
    c, hi, lo, ts = (g[col].to_numpy(float) for col in ("close", "high", "low", "ts"))
    n = len(g)
    sigma = pd.Series(c).pct_change().ewm(span=100, min_periods=100).std().to_numpy()
    width = k * sigma * np.sqrt(horizon)  # as a return
    up, dn = c * (1 + width), c * (1 - width)
    first_up = np.full(n, np.inf)
    first_dn = np.full(n, np.inf)
    for j in range(1, horizon + 1):
        hj = np.full(n, np.nan); lj = np.full(n, np.nan)
        hj[:-j], lj[:-j] = hi[j:], lo[j:]
        first_up = np.where(np.isinf(first_up) & (hj >= up), j, first_up)
        first_dn = np.where(np.isinf(first_dn) & (lj <= dn), j, first_dn)
    label = np.where(first_up < first_dn, 1.0, np.where(first_dn < first_up, 0.0, np.nan))
    end_j = np.minimum(np.minimum(first_up, first_dn), horizon)
    end_idx = np.minimum(np.arange(n) + np.where(np.isfinite(end_j), end_j, horizon).astype(int), n - 1)
    span_ok = np.zeros(n, dtype=bool)
    span_ok[:-horizon] = (ts[horizon:] - ts[:-horizon]) <= horizon * BAR_MS * 1.5
    label = np.where(span_ok, label, np.nan)
    ret_h = np.full(n, np.nan)
    ret_h[:-horizon] = c[horizon:] / c[:-horizon] - 1
    both = span_ok & np.isfinite(first_up) & (first_up == first_dn)  # both in one bar: order unknown
    return pd.DataFrame({"tb_label": label, "tb_width": width, "tb_end": ts[end_idx], "tb_ok": span_ok,
                         "tb_timeout": span_ok & np.isinf(first_up) & np.isinf(first_dn), "tb_both": both,
                         "tb_ret_h": ret_h})


def walk_forward(df: pd.DataFrame, label: str, purge: bool) -> pd.DataFrame:
    days = np.array(sorted(df["date"].unique()))
    blocks = np.array_split(days[len(days) // 2:], FOLDS)
    out = []
    for test_days in blocks:
        test = df[df["date"].isin(test_days)]
        train = df[df["date"] < test_days[0]]
        if purge:
            train = train[train["tb_end"] < test["ts"].min()]
        # Train on decided labels only; test on every bar a trade could be opened on, decided or not
        train = train.dropna(subset=[label])
        test = test[test["tb_ok"]] if label == "tb_label" else test.dropna(subset=[label])
        model = lgb.train({**PARAMS, "num_threads": 4}, lgb.Dataset(train[FEATURES], train[label]), ROUNDS)
        out.append(test.assign(p=model.predict(test[FEATURES])))
    return pd.concat(out)


def report(name: str, oos: pd.DataFrame, pnl_col: str) -> None:
    for t in THRESHOLDS:
        rows = oos[(oos["p"] - 0.5).abs() >= t]
        if rows.empty:
            continue
        pnl = rows[pnl_col] * 1e4  # basis points per trade, spread paid
        print(f"  {name:<11} conf>={t:.2f}: {len(rows):>7} trades ({len(rows) / len(oos):5.1%})  "
              f"right {rows['right'].mean():6.2%}  avg {pnl.mean():+6.2f} bps/trade  "
              f"gross {rows[pnl_col.replace('net', 'gross')].mean() * 1e4:+6.2f}")


def main(horizon: int = 8, k: float = 1.0) -> None:
    spread = COST
    try:
        print("median spread in MT5 bars:", {s: round(v, 5) for s, v in spreads().items()}, "| assumed cost:", COST)
    except mt5_feed.Unavailable as e:  # informational only: the costs used are the assumed ones
        print(f"(MT5 spreads not read: {e}) | assumed cost:", COST)
    conn = connect()
    parts = []
    for symbol in TICKERS:
        raw = pd.read_sql("SELECT * FROM candles WHERE symbol = ? AND interval = '15m' ORDER BY ts", conn, params=(symbol,))
        g = build(raw, "15m").assign(symbol=symbol)
        g = pd.concat([g, barrier_labels(raw, horizon, k)], axis=1)
        g["cost"] = spread[symbol] / g["close"]  # one spread per round trip, as a return
        parts.append(g)
    df = pd.concat(parts, ignore_index=True).dropna(subset=["rsi_14", "volatility_12", "ret_12", "tb_width"])
    tb = df.dropna(subset=["tb_label"])
    print(f"horizon {horizon} bars, width {k} sigma*sqrt(h): labelled {len(tb) / len(df):.1%} of bars "
          f"(timeouts {df['tb_timeout'].mean():.1%}); median barrier {tb['tb_width'].median() * 1e4:.1f} bps "
          f"vs median spread {df['cost'].median() * 1e4:.2f} bps; up-first {tb['tb_label'].mean():.2%}")

    base = walk_forward(df, "label", purge=False)
    side = np.where(base["p"] >= 0.5, 1, -1)
    base = base.assign(right=(side == np.where(base["label"] == 1, 1, -1)),
                       gross=side * base["next_ret"], net=side * base["next_ret"] - base["cost"])
    print("next-candle model (today's question):")
    report("all pairs", base, "net")

    bar = walk_forward(df, "tb_label", purge=True)
    side = np.where(bar["p"] >= 0.5, 1, -1)
    decided = bar["tb_label"].notna()
    right = decided & (side == np.where(bar["tb_label"] == 1, 1, -1))
    # A barrier first: its width won or lost; a timeout: the return at the time limit; both in one bar: a loss
    gross = np.where(decided, np.where(right, bar["tb_width"], -bar["tb_width"]),
                     np.where(bar["tb_both"], -bar["tb_width"], side * bar["tb_ret_h"]))
    bar = bar.assign(right=right, gross=gross)
    bar["net"] = bar["gross"] - bar["cost"]
    print(f"  test bars: {len(bar)}, decided {decided.mean():.1%}, timeouts {bar['tb_timeout'].mean():.1%}, "
          f"both-in-one-bar {bar['tb_both'].mean():.1%}")
    print("barrier model (which barrier first, symmetric, purged):")
    report("all pairs", bar, "net")
    for symbol, rows in bar.groupby("symbol"):
        report(symbol, rows, "net")


if __name__ == "__main__":
    args = sys.argv[1:]
    main(int(args[0]) if args else 8, float(args[1]) if len(args) > 1 else 1.0)
