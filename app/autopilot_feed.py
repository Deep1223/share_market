"""Record a provider receipt only when a candle was already final when the request started."""
import math

import pandas as pd

from . import autopilot_store as store
from .research_features import available_at


def record(symbol, interval, frame, request_started, received_at):
    if frame.empty:
        return
    timestamps = pd.Series(frame.index.as_unit("ms").asi8)
    final = available_at(timestamps, interval)
    rows = [(symbol, interval, int(ts), float(close), int(end), received_at)
            for ts, close, end in zip(timestamps, frame.close, final)
            if end <= request_started <= received_at and math.isfinite(close) and close > 0]
    with store.connect() as conn:
        conn.executemany("INSERT INTO price_receipts VALUES (?,?,?,?,?,?) ON CONFLICT(symbol,interval,ts) DO UPDATE "
                         "SET close=excluded.close,observed_at=excluded.observed_at,available_ts=excluded.available_ts", rows)
        conn.execute("DELETE FROM price_receipts WHERE observed_at<?", (received_at - 60 * 86_400_000,))


def refresh(conn, symbol, interval):
    from .fetch import download, save, migrate_source, daily_from_hourly, rebuild_daily
    migrate_source(conn)
    now = store.now_ms()
    last = conn.execute("SELECT MAX(ts) FROM candles WHERE symbol=? AND interval=?", (symbol, interval)).fetchone()[0]
    with store.connect() as audit:
        pending = audit.execute("SELECT MIN(target_ts) FROM forecasts WHERE symbol=? AND interval=? AND resolution='pending'",
                                (symbol, interval)).fetchone()[0]
    since = min(v for v in (last, pending, now) if v is not None)
    period = "max" if last is None else f"{max(5, math.ceil((now - since) / 86_400_000) + 2)}d"
    frame = download(symbol, interval, period)
    received = store.now_ms()
    if frame.empty:
        return
    save(conn, symbol, interval, frame)
    record(symbol, interval, frame, now, received)
    if interval == "1h":
        rebuild_daily(conn, symbol, since=frame.index[0])
        daily = daily_from_hourly(frame)
        if not daily.empty and frame.index[0] > daily.index[0]:
            daily = daily.iloc[1:]
        record(symbol, "1d", daily, now, received)
