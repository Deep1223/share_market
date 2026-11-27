"""The three pairs' candles from the MetaTrader 5 terminal on this PC (app/mt5_feed.py) into the local DB. A pair's
daily candles are built from its hourly ones under days.py's 09:30 IST day (daily_from_hourly).

Until 2026-11-23 the candles came from Yahoo Finance; migrate_source() moved those to intervals ending in _yahoo,
which nothing reads, and loaded MT5's full history in their place.

Usage: python -m app.fetch [15m|1h|1d ...]
"""
import math
import sys
import time

import numpy as np
import pandas as pd

from . import mt5_feed, outbound
from .config import INTERVALS, TICKERS
from .days import CUT_UTC_HOURS
from .db import connect

BARS_PER_DAY = {"15m": 96, "1h": 24}


def enabled(symbol: str) -> str:
    if symbol not in TICKERS:
        raise ValueError(f"Disabled symbol {symbol}: only {', '.join(TICKERS)}")
    return symbol


def bars_for(interval: str, period: str) -> int:
    """How many bars cover `period` ("5d", or "max" for all MT5 serves); weekends make it a little more than needed."""
    if period == "max":
        return mt5_feed.MAX_BARS
    return (int(period.removesuffix("d")) + 1) * BARS_PER_DAY[interval]


def download(symbol: str, interval: str, period: str) -> pd.DataFrame:
    """The pair's bars from MT5, audited like any market-data call: a pair outside the three is refused and logged
    before the terminal is asked."""
    symbol = outbound.market_target(symbol, interval, period)
    with outbound.request("mt5_market_data", "copy_rates", symbol, symbol=symbol, interval=interval,
                          period=period) as audit:
        df = mt5_feed.bars(symbol, interval, bars_for(interval, period))
        audit["rows"] = len(df)
    return df


CUT = pd.Timedelta(hours=CUT_UTC_HOURS)


def _day_start(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """The start (04:00 UTC, 09:30 IST) of the trading day each time falls in. Saturday's and Sunday's hours fall in
    Friday's day, so Friday's runs to Monday 09:30: the first price an Indian exchange can trade at again."""
    day = (idx - CUT).normalize()
    return day - pd.to_timedelta(np.maximum(day.day_of_week - 4, 0), unit="D") + CUT


def daily_from_hourly(hourly: pd.DataFrame) -> pd.DataFrame:
    """A pair's daily candles from its hourly ones, indexed by each day's start. A provider's own daily bars don't
    fit: MT5's end at its server's midnight, not 09:30 IST, and Yahoo's (until 2026-11-23) closed at the day's
    opening rate while their high and low spanned the whole day, which gave the day's move away."""
    if hourly.empty:
        return hourly
    days = hourly.groupby(_day_start(hourly.index))
    return pd.DataFrame({"open": days["open"].first(), "high": days["high"].max(), "low": days["low"].min(),
                         "close": days["close"].last(), "volume": days["volume"].sum()})


def save(conn, symbol: str, interval: str, df: pd.DataFrame, commit: bool = True) -> int:
    rows = [
        (symbol, interval, int(ts.value // 1_000_000), r.open, r.high, r.low, r.close, float(r.volume or 0))
        for ts, r in zip(df.index, df.itertuples(index=False))
    ]
    before = conn.total_changes
    # Upsert: the still-forming candle is saved mid-session and must be overwritten once it closes.
    conn.executemany(
        """INSERT INTO candles VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT(symbol, interval, ts) DO UPDATE SET
             open=excluded.open, high=excluded.high, low=excluded.low,
             close=excluded.close, volume=excluded.volume""",
        rows,
    )
    if commit:
        conn.commit()
    return conn.total_changes - before


def rebuild_daily(conn, symbol: str, since: pd.Timestamp | None = None, commit: bool = True) -> int:
    """The pair's daily candles again from its stored hourly ones: all of them, or from the day `since` falls in.
    Whole days from the DB, so a download that started mid-day never leaves a partial candle."""
    start = 0 if since is None else int(_day_start(pd.DatetimeIndex([since]))[0].value // 1_000_000)
    hourly = pd.read_sql("SELECT ts, open, high, low, close, volume FROM candles WHERE symbol = ? AND interval = '1h' "
                         "AND ts >= ? ORDER BY ts", conn, params=(symbol, start))
    if hourly.empty:
        return 0
    hourly.index = pd.to_datetime(hourly.pop("ts"), unit="ms", utc=True)
    daily = daily_from_hourly(hourly)
    if hourly.index[0] > daily.index[0]:
        daily = daily.iloc[1:]  # the stored hours start mid-day: that first day would be only part of one
    return save(conn, symbol, "1d", daily, commit=commit)


def refresh(conn, symbol: str, interval: str, period: str | None = None) -> int:
    period = period or INTERVALS[interval]
    symbol = enabled(symbol)
    if interval == "1d":  # the hourly bars, stored, then the days they touch rebuilt
        hourly = download(symbol, "1h", period)
        if hourly.empty:
            return 0
        save(conn, symbol, "1h", hourly)
        return rebuild_daily(conn, symbol, since=hourly.index[0])
    df = download(symbol, interval, period)
    return save(conn, symbol, interval, df) if not df.empty else 0


def catch_up(conn, symbol: str, interval: str) -> int:
    """Download everything newer than the last candle the DB has, however long the gap (the server off, the
    laptop asleep for days): MT5 keeps years. Without any candle yet, the full history."""
    migrate_source(conn)
    last = conn.execute("SELECT MAX(ts) FROM candles WHERE symbol = ? AND interval = ?", (symbol, interval)).fetchone()[0]
    if last is None:
        return refresh(conn, symbol, interval)
    days = math.ceil((time.time() * 1000 - last) / 86_400_000) + 2  # the last candle itself may have been forming
    return refresh(conn, symbol, interval, f"{max(5, days)}d")


SOURCE = "mt5"          # meta candles_source: where the stored candles come from
OLD_SOURCE = "_yahoo"   # Yahoo's candles (until 2026-11-23) stay under their interval + this suffix
_source_done = False    # migrate_source finished in this process


def _source(conn) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = 'candles_source'").fetchone()
    return row[0] if row else None


def migrate_source(conn) -> bool:
    """Once per data folder: Yahoo's candles moved aside (interval + OLD_SOURCE, never read again, not deleted) and
    MT5's full history stored in their place, the daily candles rebuilt from it. Everything is read from MT5 first,
    so with the terminal off nothing changes and the next call tries again. True once the DB holds MT5 candles."""
    global _source_done
    if _source_done or _source(conn) == SOURCE:
        _source_done = True
        return True
    frames = {(symbol, interval): download(symbol, interval, "max") for symbol in TICKERS for interval in ("15m", "1h")}
    if any(df.empty for df in frames.values()):
        return False
    conn.execute("BEGIN IMMEDIATE")  # one migration at a time, across the server's threads and other windows
    try:
        if _source(conn) != SOURCE:
            marks = ",".join("?" * len(TICKERS))
            for interval in ("15m", "1h", "1d"):
                conn.execute(f"UPDATE OR IGNORE candles SET interval = ? WHERE interval = ? AND symbol IN ({marks})",
                             (interval + OLD_SOURCE, interval, *TICKERS))
                # Rows the UPDATE ignored were already archived (same symbol and time): only duplicates go
                conn.execute(f"DELETE FROM candles WHERE interval = ? AND symbol IN ({marks})", (interval, *TICKERS))
            for (symbol, interval), df in frames.items():
                save(conn, symbol, interval, df, commit=False)
            for symbol in TICKERS:
                rebuild_daily(conn, symbol, commit=False)
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('candles_source', ?)", (SOURCE,))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    _source_done = True
    return True


DAILY_CUT = "0930-IST"     # meta daily_cut: the day the stored daily candles use (days.py)
OLD_DAILY = "1d_2200utc"   # the 22:00 UTC days used until 2026-11-22, kept under this interval name


def _daily_cut(conn) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = 'daily_cut'").fetchone()
    return row[0] if row else None


def migrate_daily(conn) -> None:
    """Once per data folder: every pair's daily candles rebuilt from its hourly ones under the 09:30 IST day. The
    old 22:00 UTC daily candles aren't deleted: they stay in the table as interval OLD_DAILY, which nothing reads."""
    if _daily_cut(conn) == DAILY_CUT:
        return
    conn.execute("BEGIN IMMEDIATE")  # one migration at a time, across the server's threads and other windows
    try:
        if _daily_cut(conn) != DAILY_CUT:
            marks = ",".join("?" * len(TICKERS))
            conn.execute(f"UPDATE OR IGNORE candles SET interval = ? WHERE interval = '1d' AND symbol IN ({marks})",
                         (OLD_DAILY, *TICKERS))
            # Rows the UPDATE ignored were already archived (same symbol and time): only duplicates go
            conn.execute(f"DELETE FROM candles WHERE interval = '1d' AND symbol IN ({marks})", tuple(TICKERS))
            for symbol in TICKERS:
                rebuild_daily(conn, symbol, commit=False)
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('daily_cut', ?)", (DAILY_CUT,))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def main(intervals: list[str]) -> None:
    unknown = set(intervals) - set(INTERVALS)
    if unknown:
        raise SystemExit(f"Unsupported interval(s): {', '.join(sorted(unknown))}; choose {', '.join(INTERVALS)}")
    # Always use dependency order. When hourly data was just downloaded, build daily candles from that stored data
    # instead of making the same three provider requests a second time.
    requested = [interval for interval in INTERVALS if interval in intervals]
    conn = connect()
    if migrate_source(conn):
        print("Candles come from MetaTrader 5 (Yahoo's are kept under intervals ending in _yahoo)")
    for interval in requested:
        for symbol in TICKERS:
            try:
                saved = rebuild_daily(conn, symbol) if interval == "1d" and "1h" in requested \
                    else refresh(conn, symbol, interval)
            except Exception as e:  # one bad ticker must not stop the rest
                print(f"[{interval}] {symbol:<11} FAILED: {e}")
                continue
            print(f"[{interval}] {symbol:<11} {saved:>6} candles saved")
    total = conn.execute("SELECT interval, COUNT(*) FROM candles GROUP BY interval").fetchall()
    print("DB totals:", dict(total))
    conn.close()


if __name__ == "__main__":
    main(sys.argv[1:] or list(INTERVALS))
