"""Point-in-time features for Prediction Lab; legacy model files keep their original schema."""
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import chart_patterns, higher_timeframe
from .chart_patterns import PATTERNS
from .higher_timeframe import HIGHER
from .config import TICKERS
from .days import FINAL_AT, IST, next_weekday
from .features import FEATURES, build

VERSION = "research-v2-rollover-higher-timeframe"
MINUTES = {"15m": 15, "1h": 60, "1d": 1440}
CONTEXT = [*[f"pair_{s.lower()}" for s in TICKERS], "london_session", "new_york_session",
           "session_overlap", "time_sin", "time_cos", "ret_24", "ret_96", "volatility_96",
           "volatility_ratio", "atr_fraction", "trend_strength"]
# Point-in-time bar microstructure proxies. MT5 volume is the number of ticks inside the completed bar; these do not
# pretend that sampled quotes are a historical tick tape.
MICRO = ["tick_rate", "tick_rate_ratio_96", "price_speed_3", "range_efficiency",
         "directional_tick_pressure"]
# MT5 bars are bid prices. Around the 17:00 New York rollover the spread blows out and then narrows, so the bid
# jumps back up: a drift that looks significant (t 3-8 on every pair) and cannot be traded. Decisions or outcomes
# within this many minutes of 17:00 New York are left out of training, every evaluation and live forecasts.
ROLLOVER_BAND = 90


def near_rollover(ts_ms: pd.Series) -> pd.Series:
    """True where an epoch-ms time is within ROLLOVER_BAND minutes of 17:00 New York (DST-aware). Missing: False."""
    ny = pd.to_datetime(ts_ms, unit="ms", utc=True).dt.tz_convert("America/New_York")
    return ((ny.dt.hour * 60 + ny.dt.minute - 17 * 60).abs() <= ROLLOVER_BAND).fillna(False).astype(bool)


def available_at(ts: pd.Series, interval: str) -> pd.Series:
    """Bars are open-stamped. Daily availability follows CandleCast's next-weekday finalization."""
    if interval != "1d":
        return ts.astype("int64") + MINUTES[interval] * 60_000
    days = pd.to_datetime(ts, unit="ms", utc=True).dt.tz_convert(IST).dt.date
    return days.map(lambda d: int(datetime.combine(next_weekday(d), FINAL_AT, IST).timestamp() * 1000))


def prepare(raw: pd.DataFrame, interval: str, now_ms: int | None = None) -> tuple[pd.DataFrame, dict]:
    """No future joins, fills or centered windows. Missing next bars do not become a one-bar target."""
    if interval not in MINUTES:
        raise ValueError("Choose 15m, 1h or 1d")
    if raw.empty:
        raise ValueError("No stored candles. Import MetaTrader 5 history first.")
    now_ms = now_ms if now_ms is not None else int(datetime.now(timezone.utc).timestamp() * 1000)
    frame = raw[raw.symbol.isin(TICKERS)].copy().sort_values(["symbol", "ts"])
    if frame.duplicated(["symbol", "ts"]).any():
        raise ValueError("Duplicate candle timestamps; repair the source before researching.")
    prices = frame[["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
    valid = np.isfinite(prices).all(axis=1) & (prices > 0).all(axis=1)
    valid &= (prices.high >= prices[["open", "close", "low"]].max(axis=1))
    valid &= (prices.low <= prices[["open", "close", "high"]].min(axis=1))
    invalid = int((~valid).sum())
    # Fail closed: silently deleting bad candles can manufacture returns across missing observations.
    if invalid:
        raise ValueError(f"{invalid} invalid OHLC candles. Repair source data before running the lab.")
    frame[prices.columns] = prices
    frame["available_ts"] = available_at(frame.ts, interval)
    forming = int((frame.available_ts > now_ms).sum())
    frame = frame[frame.available_ts <= now_ms]
    pieces, gaps = [], 0
    for symbol, bars in frame.groupby("symbol", sort=True):
        bars = bars.reset_index(drop=True)
        df = build(bars, interval)
        decision = pd.to_datetime(df.available_ts, unit="ms", utc=True)
        # Features describe the time of the decision, with real DST-aware exchange-local clocks.
        london, ny = decision.dt.tz_convert("Europe/London"), decision.dt.tz_convert("America/New_York")
        df["london_session"] = ((london.dt.hour >= 8) & (london.dt.hour < 17)).astype(int)
        df["new_york_session"] = ((ny.dt.hour >= 8) & (ny.dt.hour < 17)).astype(int)
        df["session_overlap"] = df.london_session * df.new_york_session
        minute = decision.dt.hour * 60 + decision.dt.minute
        df["time_sin"], df["time_cos"] = np.sin(2 * np.pi * minute / 1440), np.cos(2 * np.pi * minute / 1440)
        for pair in TICKERS:
            df[f"pair_{pair.lower()}"] = int(pair == symbol)
        c = df.close
        df["ret_24"], df["ret_96"] = c.pct_change(24, fill_method=None), c.pct_change(96, fill_method=None)
        df["volatility_96"] = df.ret_1.rolling(96).std()
        df["volatility_ratio"] = df.volatility_12 / df.volatility_96.replace(0, np.nan)
        tr = pd.concat([df.high - df.low, (df.high - c.shift()).abs(), (df.low - c.shift()).abs()], axis=1).max(axis=1)
        df["atr_fraction"] = tr.rolling(14).mean() / c
        df["trend_strength"] = df.ret_24 / (df.volatility_96 * np.sqrt(24)).replace(0, np.nan)
        minutes = MINUTES[interval]
        df["tick_rate"] = df.volume / minutes
        df["tick_rate_ratio_96"] = df.volume / df.volume.rolling(96).mean().replace(0, np.nan)
        df["price_speed_3"] = c.pct_change(3, fill_method=None).abs() / max(1., 3 * minutes / 60)
        span = (df.high - df.low).replace(0, np.nan)
        df["range_efficiency"] = (c - df.open).abs() / span
        df["directional_tick_pressure"] = df.body * df.tick_rate_ratio_96
        df = chart_patterns.add(df, interval)  # PATTERNS: levels, swings, SMC zones, candles, flags, Ichimoku
        df = higher_timeframe.add(df, interval)  # HIGHER: the last completed hour and day
        df = df.copy()  # one contiguous block after ~200 single-column inserts (values unchanged)
        df["label_end_ts"] = df.available_ts.shift(-1)
        df["target_ts"] = df.ts.shift(-1)
        if interval == "1d":
            dates = pd.to_datetime(df.ts, unit="ms", utc=True).dt.tz_convert(IST).dt.date
            contiguous = dates.shift(-1) == dates.map(next_weekday)
        else:
            contiguous = df.ts.shift(-1) - df.ts == MINUTES[interval] * 60_000
        gaps += int((~contiguous & df.target_ts.notna()).sum())
        df["next_ret"] = (c.shift(-1) / c - 1).where(contiguous)
        # Up versus not-up; flat closes remain in both the probability and cost evaluation.
        df["label"] = (df.next_ret > 0).astype(float).where(df.next_ret.notna())
        df["date"] = decision.dt.strftime("%Y-%m-%d")
        df["symbol"] = symbol
        pieces.append(df)
    if not pieces:
        raise ValueError("No closed candles available yet.")
    result = pd.concat(pieces, ignore_index=True).sort_values(["available_ts", "symbol"])
    columns = FEATURES + CONTEXT + MICRO + PATTERNS + HIGHER
    result[columns] = result[columns].replace([np.inf, -np.inf], np.nan)
    # Features were computed on the full series above; only the rows deciding or resolving near rollover go.
    rollover = near_rollover(result.available_ts) | near_rollover(result.label_end_ts)
    result = result[~rollover]
    return result, {"raw_rows": len(raw), "forming_excluded": forming, "gap_targets_excluded": gaps,
                    "rollover_excluded": int(rollover.sum()),
                    "symbols": sorted(frame.symbol.unique().tolist()), "feature_version": VERSION}
