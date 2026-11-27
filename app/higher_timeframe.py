"""Higher-timeframe context for the Prediction Lab: the last completed hour (15m rows) and the last completed
CandleCast day (15m and 1h rows), built from the rows' own candles.

Suggested and first tested by the multi-timeframe study (tools/research/multi_timeframe.py), where it was the one
feature family that helped consistently; here the lab's selection and holdout decide. A higher bar is joined only
once it has closed: an hour from its end, a day from the next day's start (Friday's day from Monday's, see
days.py). The forming hour or day never leaks in, in research or live.
"""
import numpy as np
import pandas as pd

from .chart_patterns import trading_day
from .days import CUT_UTC_HOURS
from .features import _rsi

HOUR = 3_600_000
HOURLY = ["h1_ret_1", "h1_ret_4", "h1_ema_21", "h1_rsi_14"]
DAILY = ["d1_ret_1", "d1_ret_5", "d1_ema_21", "d1_range_pos", "since_d1_close"]
HIGHER = HOURLY + DAILY
BAR_MINUTES = {"15m": 15, "1h": 60}


def _join(df: pd.DataFrame, decided: pd.Series, table: pd.DataFrame) -> pd.DataFrame:
    """For every row, the latest `table` row available (column `avail`) by the row's decision time."""
    left = pd.DataFrame({"decided": decided.to_numpy("int64"), "row": np.arange(len(df))}).sort_values("decided")
    right = table.astype({"avail": "int64"}).sort_values("avail")
    joined = pd.merge_asof(left, right, left_on="decided", right_on="avail", direction="backward")
    return joined.sort_values("row").drop(columns=["decided", "row", "avail"]).set_index(df.index)


def _trend(close: pd.Series, prefix: str) -> pd.DataFrame:
    return pd.DataFrame({f"{prefix}_ret_1": close.pct_change(fill_method=None),
                         f"{prefix}_ema_21": close / close.ewm(span=21, adjust=False).mean() - 1}, index=close.index)


def add(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """One pair's candles (ts, high, low, close), sorted by ts, with the HIGHER columns added (NaN for 1d rows)."""
    out = pd.DataFrame(np.nan, index=df.index, columns=HIGHER)
    if interval not in BAR_MINUTES:
        return df.assign(**out)
    ts = df["ts"].astype("int64")
    decided = ts + BAR_MINUTES[interval] * 60_000
    c, h, l = df["close"], df["high"], df["low"]

    if interval == "15m":  # hours from the 15m bars: an hour is known from its end
        hour = (ts // HOUR).to_numpy()
        close = c.groupby(hour).last()
        hours = _trend(close, "h1").assign(h1_ret_4=close.pct_change(4, fill_method=None), h1_rsi_14=_rsi(close),
                                           avail=(close.index.to_numpy() + 1) * HOUR)
        out[HOURLY] = _join(df, decided, hours[["avail"] + HOURLY])

    key = trading_day(ts, interval).to_numpy()  # days from the bars: a day is known from the next day's start
    days = pd.DataFrame({"high": h.groupby(key).max(), "low": l.groupby(key).min(), "close": c.groupby(key).last()})
    days = days.join(_trend(days["close"], "d1")).assign(d1_ret_5=days["close"].pct_change(5, fill_method=None))
    number = days.index.to_numpy()
    friday = (number + 3) % 7 == 4  # trading_day counts days from 1970-01-01, a Thursday
    days["avail"] = ((number + np.where(friday, 3, 1)) * 24 + CUT_UTC_HOURS) * HOUR
    last_day = _join(df, decided, days[["avail", "high", "low", "close", "d1_ret_1", "d1_ret_5", "d1_ema_21"]])
    out[["d1_ret_1", "d1_ret_5", "d1_ema_21"]] = last_day[["d1_ret_1", "d1_ret_5", "d1_ema_21"]]
    out["d1_range_pos"] = (c - last_day["low"]) / (last_day["high"] - last_day["low"]).replace(0, np.nan)
    out["since_d1_close"] = c / last_day["close"] - 1
    return df.assign(**out)
