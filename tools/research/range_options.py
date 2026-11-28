"""Can the Range Model's idea (move size is predictable) make money with gold options?

The owner asked on 2026-11-28 ("range model ko options ke liye test karo"). Options are priced from implied
volatility, so a size forecast only helps if it beats what option prices already expect. No option price history is
available, so this uses CBOE's Gold Volatility Index (GVZ, 30-day implied volatility of gold ETF options, FRED
GVZCLS) as the market's expectation and prices a synthetic 30-day at-the-money straddle with Black-Scholes.

Everything below was fixed before the first run:
- Daily gold bars end at 17:00 New York (MT5 XAUUSD 1h, 2015 onward: earlier MT5 gold bars are an hour late).
  Hours starting 17:00-18:59 New York are left out of range/volatility inputs (rollover spread artifact).
- Target: next day's realized volatility (square root of summed squared hourly log returns), in logs.
- Forecasts, refitted every quarter on all earlier days only (walk-forward, test from 2017):
  iv_only (linear on log GVZ), har (linear on 1/5/22-day realized vol), range (LightGBM on Range-Model-style
  features: realized vol 1/5/22 days, today's range and move, next weekday's own history), range_iv (range + log GVZ).
- Options trade: buy or sell one 30-day ATM straddle at the day's close at GVZ, close it at the next day's close at the
  next GVZ (calendar time decay, weekends included). Signal: buy if forecast > implied move x 1.10, sell if
  < implied move x 0.90, else no trade. Implied move = GVZ x sqrt(calendar days held / 365).
  Primary strategy: range_iv. Baselines: always sell, always buy. Costs: 0.5%, 1%, 2%, 5% of premium per side.

Usage: python tools/research/range_options.py [fetch]
"""
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import lightgbm as lgb  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.stats import norm  # noqa: E402

from app import outbound, research  # noqa: E402
from app.config import MARKET_DIR  # noqa: E402

CACHE = MARKET_DIR / "research" / "world"
SERIES = "GVZCLS"
START, TEST_START = "2015-01-01", "2017-01-01"
TENOR_DAYS = 30
MARGIN = .10
COSTS = (0., .005, .01, .02, .05)
PARAMS = dict(objective="regression", learning_rate=.03, num_leaves=15, min_data_in_leaf=50, feature_fraction=.8,
              bagging_fraction=.8, bagging_freq=1, seed=1729, deterministic=True, verbosity=-1, num_threads=2)
ROUNDS = 300
RANGE_FEATURES = ["lrv0", "lrv5", "lrv22", "lrange0", "labsret0", "season_next", "dow_next"]


def fetch() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={SERIES}"
    for attempt in range(3):
        try:
            with outbound.request("fred", "fredgraph_csv", "https://fred.stlouisfed.org", ticker=SERIES) as audit:
                body = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "curl/8.4.0"}),
                                              timeout=60).read()
                audit["rows"] = body.count(b"\n") - 1
            break
        except OSError as exc:
            print(f"FRED {SERIES}: {exc}; trying again", flush=True)
            time.sleep(10)
    else:
        raise SystemExit(f"FRED didn't answer for {SERIES}")
    path = CACHE / f"{SERIES}.csv"
    path.write_bytes(body)
    return path


def implied() -> pd.Series:
    path = CACHE / f"{SERIES}.csv"
    if not path.is_file():
        path = fetch()
    frame = pd.read_csv(path)
    frame.columns = ["date", "gvz"]
    frame["gvz"] = pd.to_numeric(frame.gvz, errors="coerce")
    frame = frame.dropna()
    return frame.set_index(pd.to_datetime(frame.date).dt.date).gvz / 100


def daily_gold() -> pd.DataFrame:
    raw = research.read_candles("1h")
    raw = raw[(raw.symbol == "XAUUSD") & (raw.ts >= pd.Timestamp(START, tz="UTC").value // 1_000_000)].copy()
    ny = pd.to_datetime(raw.ts, unit="ms", utc=True).dt.tz_convert("America/New_York")
    raw["day"] = (ny + pd.Timedelta(hours=7)).dt.date  # the FX day ends at 17:00 New York
    raw["rollover"] = ny.dt.hour.isin([17, 18])
    raw = raw.sort_values("ts")
    raw["lret"] = np.log(raw.close / raw.close.shift())
    clean = raw[~raw.rollover]
    days = raw.groupby("day").agg(close=("close", "last"), bars=("close", "size"))
    days["high"] = clean.groupby("day").high.max()
    days["low"] = clean.groupby("day").low.min()
    days["rv"] = np.sqrt(clean.groupby("day").lret.apply(lambda r: float(np.nansum(r.to_numpy() ** 2))))
    days = days[(days.bars >= 20) & (days.rv > 0)]
    days["ret"] = np.log(days.close / days.close.shift())
    return days


def table() -> pd.DataFrame:
    days = daily_gold().join(implied().rename("iv"), how="inner")
    days.index = pd.to_datetime(days.index)
    d = days.copy()
    d["lrv0"] = np.log(d.rv)
    d["lrv5"] = np.log(d.rv.rolling(5).mean())
    d["lrv22"] = np.log(d.rv.rolling(22).mean())
    d["lrange0"] = np.log((d.high - d.low) / d.close)
    d["labsret0"] = np.log(d.ret.abs() + 1e-5)
    d["next_date"] = pd.Series(d.index, index=d.index).shift(-1)
    d["dow_next"] = d.next_date.dt.day_of_week
    # The next weekday's own history: mean log RV of the last 20 days with that weekday, all already known.
    by_dow = d.lrv0.groupby(d.index.day_of_week)
    season = by_dow.transform(lambda s: s.rolling(20, min_periods=5).mean())
    d["season_next"] = [season[(season.index <= today) & (season.index.day_of_week == nd.day_of_week)].iloc[-1]
                        if pd.notna(nd) and ((season.index <= today) & (season.index.day_of_week == nd.day_of_week)).any()
                        else np.nan for today, nd in zip(d.index, d.next_date)]
    d["liv"] = np.log(d.iv / math.sqrt(252))
    d["y"] = d.lrv0.shift(-1)
    d["cal_days"] = (d.next_date - pd.Series(d.index, index=d.index)).dt.days
    d["next_close"], d["next_iv"] = d.close.shift(-1), d.iv.shift(-1)
    return d.dropna(subset=RANGE_FEATURES + ["liv", "y", "cal_days", "next_iv"])


def straddle(s, k, t, sigma):
    sd = sigma * np.sqrt(t)
    d1 = (np.log(s / k) + sd ** 2 / 2) / sd
    d2 = d1 - sd
    return s * norm.cdf(d1) - k * norm.cdf(d2) + k * norm.cdf(-d2) - s * norm.cdf(-d1)


def forecasts(d: pd.DataFrame) -> pd.DataFrame:
    """Quarterly refits on all earlier days; a training row's label (the next day) must precede the test block."""
    out = []
    quarters = pd.period_range(TEST_START, d.index.max(), freq="Q")
    for q in quarters:
        start, end = q.start_time, q.end_time
        test = d[(d.index >= start) & (d.index <= end)]
        train = d[d.next_date < start]
        if test.empty or len(train) < 300:
            continue
        f = pd.DataFrame(index=test.index)
        slope, intercept = np.polyfit(train.liv, train.y, 1)
        f["iv_only"] = intercept + slope * test.liv
        har = np.linalg.lstsq(np.column_stack([np.ones(len(train)), train[["lrv0", "lrv5", "lrv22"]]]), train.y, rcond=None)[0]
        f["har"] = np.column_stack([np.ones(len(test)), test[["lrv0", "lrv5", "lrv22"]]]) @ har
        for name, cols in (("range", RANGE_FEATURES), ("range_iv", RANGE_FEATURES + ["liv"])):
            model = lgb.train(PARAMS, lgb.Dataset(train[cols], train.y), ROUNDS)
            f[name] = model.predict(test[cols])
        out.append(f)
    return pd.concat(out)


def block_ci(values: np.ndarray, block=20, samples=2000):
    values = np.asarray(values, dtype=float)
    n = len(values)
    if n < 3 * block:
        return None
    rng = np.random.default_rng(1729)
    starts = rng.integers(0, n - block + 1, size=(samples, int(np.ceil(n / block))))
    idx = (starts[:, :, None] + np.arange(block)).reshape(samples, -1)[:, :n]
    means = values[idx].mean(axis=1)
    return [float(np.quantile(means, .025)), float(np.quantile(means, .975))]


def evaluate(d: pd.DataFrame, f: pd.DataFrame) -> dict:
    rows = d.loc[f.index]
    y = rows.y.to_numpy()
    result = {"period": [str(f.index.min().date()), str(f.index.max().date())], "days": int(len(f)), "forecast": {}}
    base = (y - rows.liv.to_numpy()) ** 2  # raw implied move as a forecast (no fitting)
    for name in f.columns:
        err = (y - f[name].to_numpy()) ** 2
        result["forecast"][name] = {"mse_log_rv": float(err.mean()), "corr": float(np.corrcoef(y, f[name])[0, 1]),
                                    "gain_vs_iv_only_ci": block_ci((y - f.iv_only.to_numpy()) ** 2 - err)}
    result["forecast"]["raw_gvz_mse"] = float(base.mean())
    # Options: synthetic 30-day ATM straddle, entry at today's close/GVZ, exit at tomorrow's close/GVZ.
    s0, s1 = rows.close.to_numpy(), rows.next_close.to_numpy()
    t0 = TENOR_DAYS / 365
    t1 = (TENOR_DAYS - rows.cal_days.to_numpy()) / 365
    p0 = straddle(s0, s0, t0, rows.iv.to_numpy())
    p1 = straddle(s1, s0, t1, rows.next_iv.to_numpy())
    long_bps = (p1 - p0) / s0 * 1e4
    premium_bps = (p0 + p1) / s0 * 1e4  # both sides' premium, for proportional costs
    move = np.log(rows.iv.to_numpy() * np.sqrt(rows.cal_days.to_numpy() / 365))
    result["long_straddle_wins_pct"] = float(100 * np.mean(long_bps > 0))
    strategies = {"always_short": -np.ones(len(rows)), "always_long": np.ones(len(rows))}
    for name in ("range_iv", "range", "har", "iv_only"):
        gap = f[name].to_numpy() - move
        strategies[f"timed_{name}"] = np.where(gap > np.log(1 + MARGIN), 1, np.where(gap < np.log(1 - MARGIN), -1, 0))
        # Accuracy of "will a long straddle win (before costs)?" from this forecast alone
        result["forecast"][name]["long_win_accuracy_pct"] = float(100 * np.mean((gap > 0) == (long_bps > 0)))
    # Calendar-day Black-Scholes gives a weekend hold three days of time decay; real option prices move part of that
    # decay into Friday, so weekend results here are the least trustworthy. Weekday-only holds are reported too.
    weekday = rows.cal_days.to_numpy() == 1
    for name in list(strategies):
        strategies[name + "_weekday"] = np.where(weekday, strategies[name], 0)
    result["options"] = {}
    for name, side in strategies.items():
        traded = side != 0
        per_cost = {}
        for cost in COSTS:
            pnl = side * long_bps - traded * cost * premium_bps
            equity = np.cumsum(pnl)
            per_cost[f"{cost:.1%}"] = {
                "mean_bps_per_day": float(pnl.mean()), "mean_ci": block_ci(pnl),
                "sharpe": float(pnl.mean() / pnl.std() * math.sqrt(252)) if pnl.std() > 0 else None,
                "total_bps": float(equity[-1]), "max_drawdown_bps": float((np.maximum.accumulate(equity) - equity).max()),
                "worst_day_bps": float(pnl.min()),
                "win_rate_pct": float(100 * np.mean(pnl[traded] > 0)) if traded.any() else None}
        result["options"][name] = {"trades": int(traded.sum()), "long": int((side > 0).sum()),
                                   "gross_win_rate_pct": float(100 * np.mean(side[traded] * long_bps[traded] > 0))
                                   if traded.any() else None,
                                   "short": int((side < 0).sum()), "by_cost": per_cost}
    halves = np.array_split(np.arange(len(rows)), 2)
    result["halves"] = {name: [float((side[h] * long_bps[h] - (side[h] != 0) * .01 * premium_bps[h]).mean())
                               for h in halves] for name, side in strategies.items()}
    return result


def main():
    if "fetch" in sys.argv[1:]:
        fetch()
    d = table()
    f = forecasts(d)
    report = evaluate(d, f)
    report["setup"] = {"data_from": str(d.index.min().date()), "series": SERIES, "tenor_days": TENOR_DAYS,
                       "margin": MARGIN, "costs_per_side_of_premium": list(COSTS),
                       "note": "Synthetic Black-Scholes straddles on spot gold at GVZ; not MCX option quotes"}
    out = CACHE / "range_options.json"
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
