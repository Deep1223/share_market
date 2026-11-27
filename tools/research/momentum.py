"""Research for docs/knowledge/06-momentum-carry.md, on our daily candles (09:30 IST days, built from MT5 hourly bars,
about 16 years: XAUUSD from 2009-12, EURUSD and GBPUSD from 2010-12).

1. Time-series momentum (Moskowitz, Ooi and Pedersen 2012) in its simplest form: each day hold the sign of the pair's
   return over the past L days, sized to a constant volatility, and earn the next day's return; L = 20, 60, 120, 250.
   Costs: the assumed round-trip cost (triple_barrier.COST) on every change of position.
2. Do momentum features help the daily LightGBM model? 16 features vs 16 + momentum, walk-forward as app/train.py.

Usage: python tools/research/momentum.py
"""
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import triple_barrier as tb  # noqa: E402

from app.config import TICKERS  # noqa: E402
from app.db import connect  # noqa: E402
from app.features import FEATURES, build  # noqa: E402
from app.train import FOLDS, PARAMS, ROUNDS  # noqa: E402

LOOKBACKS = (20, 60, 120, 250)
TARGET_VOL = 0.10  # annualised, per pair
MOM = ["mom_20", "mom_60", "mom_120", "mom_250", "mom_250_skip20"]


def daily(conn, symbol: str) -> pd.DataFrame:
    d = pd.read_sql("SELECT * FROM candles WHERE symbol = ? AND interval = '1d' ORDER BY ts", conn, params=(symbol,))
    return d.iloc[:-1].reset_index(drop=True)  # the newest day is still forming


def tsmom(d: pd.DataFrame, symbol: str) -> dict:
    """Annualised Sharpe and return of the vol-scaled sign-of-past-return rule, per lookback, before and after cost."""
    r = d["close"].pct_change()
    vol = r.ewm(span=60, min_periods=60).std() * np.sqrt(260)
    cost = tb.COST[symbol] / d["close"]
    out = {}
    for L in LOOKBACKS:
        pos = (np.sign(d["close"] / d["close"].shift(L) - 1) * (TARGET_VOL / vol)).clip(-3, 3)
        gross = pos.shift(1) * r  # decided at today's close, earns tomorrow
        net = gross - pos.diff().abs().shift(1) * cost
        rows = {}
        for name, x in (("gross", gross), ("net", net)):
            x = x.dropna()
            rows[name] = (x.mean() * 260, x.mean() / x.std() * np.sqrt(260))
        recent = net[d["ts"] >= pd.Timestamp("2022-01-01", tz="UTC").value // 1_000_000].dropna()
        rows["net_2022+"] = (recent.mean() * 260, recent.mean() / recent.std() * np.sqrt(260))
        out[L] = rows
    return out


def momentum_features(d: pd.DataFrame) -> pd.DataFrame:
    c = d["close"]
    vol = c.pct_change().rolling(60).std()
    for L in LOOKBACKS:  # past return scaled by volatility over the same span: a "how many sigmas" trend
        d[f"mom_{L}"] = (c / c.shift(L) - 1) / (vol * np.sqrt(L))
    d["mom_250_skip20"] = (c.shift(20) / c.shift(250) - 1) / (vol * np.sqrt(230))  # classic 12-1 month momentum
    return d


def walk_forward(df: pd.DataFrame, feats: list[str]) -> pd.DataFrame:
    days = np.array(sorted(df["date"].unique()))
    blocks = np.array_split(days[len(days) // 2:], FOLDS)
    out = []
    for test_days in blocks:
        train, test = df[df["date"] < test_days[0]], df[df["date"].isin(test_days)]
        model = lgb.train({**PARAMS, "num_threads": 4}, lgb.Dataset(train[feats], train["label"]), ROUNDS)
        out.append(test.assign(p=model.predict(test[feats])))
    return pd.concat(out)


def main() -> None:
    conn = connect()
    print(f"1. Time-series momentum, vol-scaled to {TARGET_VOL:.0%} a year (annual return, Sharpe):")
    for symbol in TICKERS:
        d = daily(conn, symbol)
        print(f"  {symbol} {len(d)} days from {pd.to_datetime(d['ts'].iloc[0], unit='ms').date()}")
        for L, rows in tsmom(d, symbol).items():
            print("    L=%3d  gross %+6.2f%% (SR %+.2f)  net %+6.2f%% (SR %+.2f)  net since 2022 %+6.2f%% (SR %+.2f)" % (
                L, rows["gross"][0] * 100, rows["gross"][1], rows["net"][0] * 100, rows["net"][1],
                rows["net_2022+"][0] * 100, rows["net_2022+"][1]))

    parts = []
    for symbol in TICKERS:
        d = momentum_features(daily(conn, symbol))
        g = build(d, "1d").assign(symbol=symbol)
        for col in MOM:
            g[col] = d[col].to_numpy()
        g["cost"] = tb.COST[symbol] / g["close"]
        parts.append(g)
    df = pd.concat(parts, ignore_index=True).dropna(subset=["label", "rsi_14", "ret_12", "mom_250_skip20"])
    print(f"2. Daily model, {len(df)} rows; walk-forward over the second half of the days:")
    for name, feats in (("16 features (today)", FEATURES), ("16 + momentum", FEATURES + MOM)):
        oos = walk_forward(df, feats)
        side = np.where(oos["p"] >= 0.5, 1, -1)
        right = side == np.where(oos["label"] == 1, 1, -1)
        net = side * oos["next_ret"] - oos["cost"]
        brier = np.mean((oos["p"] - oos["label"]) ** 2)
        conf = (oos["p"] - 0.5).abs() >= 0.05
        print(f"  {name:<20} right {right.mean():6.2%}  Brier {brier:.4f}  avg net {net.mean() * 1e4:+6.2f} bps/day  "
              f"confident {conf.mean():5.1%} right {right[conf].mean():6.2%} net {net[conf].mean() * 1e4:+6.2f} bps")


if __name__ == "__main__":
    main()
