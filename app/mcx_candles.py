"""MCX gold candles built from the project's depth-snapshot files (tick_store), one series per contract base.

Prices are the order book's mid (best bid + best ask) / 2, so a stale last trade never sets a close. Volume is the
exchange's own traded quantity (differences of the day's cumulative volume), open interest the bar's last value.
Each futures contract keeps its own rows (`symbol`): features and labels never cross a roll from one expiry to the
next, nor the overnight close. Finished days are cached under data/ticks/derived, so the daily run parses each
day's snapshots once.
"""
import sqlite3
from datetime import datetime

import numpy as np
import pandas as pd

from . import depth_research, tick_store
from .days import IST

MINUTES = {"15m": 15, "1h": 60}
COLUMNS = ["symbol", "date", "ts", "end_ts", "open", "high", "low", "close", "volume", "oi", "imbalance_5",
           "book_pressure", "spread_bps", "snapshots"]


def days_of(base: str) -> list[str]:
    found = set()
    for symbol in tick_store.symbols("mcx"):
        if depth_research.base_of(symbol) == base:
            found.update(p.name for p in (tick_store.directory() / "mcx" / symbol).iterdir() if p.is_dir())
    return sorted(found)


def snapshots(base: str, days: list[str]) -> pd.DataFrame:
    parts = []
    for symbol in tick_store.symbols("mcx"):
        if depth_research.base_of(symbol) != base:
            continue
        snaps = [s for s in (depth_research.snapshot(r) for r in tick_store.read("mcx", symbol, days)) if s]
        if snaps:
            parts.append(pd.DataFrame(snaps).assign(symbol=symbol))
    if not parts:
        return pd.DataFrame()
    frame = pd.concat(parts, ignore_index=True).sort_values(["r", "symbol"]).reset_index(drop=True)
    frame["at"] = pd.to_datetime(frame.r, unit="ms", utc=True).dt.tz_convert(IST)
    frame["date"] = frame["at"].dt.strftime("%Y-%m-%d")
    return frame


def aggregate(frame: pd.DataFrame, interval: str) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=COLUMNS)
    minutes = MINUTES[interval]
    frame = frame.copy()
    frame["start"] = frame["at"].dt.floor(f"{minutes}min")
    traded = frame.groupby(["symbol", "date"]).volume.diff()
    frame["traded"] = traded.where(traded > 0, 0).fillna(0)
    frame["spread_bps"] = (frame.ask / frame.bid - 1) * 10000
    out = frame.groupby(["symbol", "start"]).agg(
        date=("date", "last"), open=("mid", "first"), high=("mid", "max"), low=("mid", "min"), close=("mid", "last"),
        volume=("traded", "sum"), oi=("oi", "last"), imbalance_5=("imbalance_5", "mean"),
        book_pressure=("book_pressure", "last"), spread_bps=("spread_bps", "mean"), snapshots=("r", "size")).reset_index()
    out["ts"] = out.start.map(lambda t: int(t.timestamp() * 1000))
    out["end_ts"] = out.ts + minutes * 60_000
    return out[COLUMNS]


def bars(base: str, interval: str, days: list[str] | None = None, now_ms: int | None = None) -> pd.DataFrame:
    """Bars for the given IST dates (default: every stored date). With now_ms, a bar still forming is left out."""
    today = datetime.fromtimestamp((now_ms or datetime.now().timestamp() * 1000) / 1000, IST).strftime("%Y-%m-%d")
    parts = []
    for day in days if days is not None else days_of(base):
        cache = tick_store.directory() / "derived" / base / f"{day}-{interval}.csv"
        if day < today and cache.is_file():
            parts.append(pd.read_csv(cache, dtype={"symbol": str, "date": str}))
            continue
        frame = snapshots(base, [day])
        part = aggregate(frame, interval)
        if day < today and not part.empty:  # a finished day never changes: parse it once, for every bar size
            cache.parent.mkdir(parents=True, exist_ok=True)
            for other in MINUTES:
                other_part = part if other == interval else aggregate(frame, other)
                other_part.to_csv(cache.with_name(f"{day}-{other}.csv"), index=False)
        parts.append(part)
    parts = [p for p in parts if not p.empty]
    if not parts:
        return pd.DataFrame(columns=COLUMNS)
    out = pd.concat(parts, ignore_index=True).sort_values(["ts", "symbol"]).reset_index(drop=True)
    if now_ms is not None:
        out = out[out.end_ts <= now_ms]
    return out


def spot_closes(since_ms: int, until_ms: int | None = None) -> pd.Series:
    """MT5 XAUUSD 15m closes indexed by bar END (UTC ms), read-only from the market database."""
    from .config import DB_PATH
    if not DB_PATH.is_file():
        return pd.Series(dtype=float)
    query = "SELECT ts, close FROM candles WHERE interval='15m' AND symbol='XAUUSD' AND ts>=?"
    params = [int(since_ms) - 15 * 60_000]
    if until_ms is not None:
        query += " AND ts<=?"
        params.append(int(until_ms))
    with sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True, timeout=30) as conn:
        frame = pd.read_sql(query + " ORDER BY ts", conn, params=params)
    return pd.Series(frame.close.to_numpy(float), index=frame.ts.to_numpy(np.int64) + 15 * 60_000)
