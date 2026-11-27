"""The MetaTrader 5 terminal on this PC: the source of every candle and live price (since 2026-11-23; Yahoo before).

The MetaTrader5 package talks to the terminal (C:\\Program Files\\MetaTrader 5) on this PC only. The terminal keeps
its own copy of each pair's history, fetched from its broker server the first time it is asked for and kept up to
date after that. It must be installed and logged in to an account; a free MetaQuotes-Demo account is enough.
initialize() starts the terminal when it isn't running.

Every call goes to one worker process (app/mt5_worker.py), never to the package inside this process: the package
keeps the GIL while it waits on the terminal, so a call the terminal didn't answer froze the whole server (2026-11-24).
Each call has a time limit; past it the worker is killed, the call raises Unavailable and the next call starts a
fresh worker. One lock: one request at a time on the pipe, shared by the server's threads.
MT5 stamps bars and ticks in its server's time zone, not UTC: MT5_SERVER_TZ (MetaQuotes-Demo keeps Cyprus time,
UTC+2, UTC+3 in European summer time; checked hour by hour against Yahoo's UTC bars back to 2024). Every time this
module hands out is UTC.
"""
import importlib.util
import multiprocessing
import threading
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import mt5_worker
from .config import MT5_SERVER_TZ, TICKERS
from .mt5_worker import Unavailable

# Windows only: the package isn't there on the Linux server (deploy/), where there is no data source
AVAILABLE = importlib.util.find_spec("MetaTrader5") is not None
MAX_BARS = 99_000  # the terminal's "Max bars in chart" is 100,000 by default and asking for all of them fails
TIMEFRAMES = {"15m": "TIMEFRAME_M15", "1h": "TIMEFRAME_H1"}  # daily candles are built from the hourly ones
SERVER_TZ = ZoneInfo(MT5_SERVER_TZ)
WAIT = {"rates": 120, "tick": 15, "bidask": 15, "connected": 15, "point": 15}  # seconds each call may take
CONNECT_WAIT = 70  # extra seconds while a new worker reaches the terminal (initialize waits up to 60)

_ctx = multiprocessing.get_context("spawn")
_lock = threading.Lock()
_proc = None
_conn = None
_reached = False  # the current worker has answered once: no connect time needed


def _stop() -> None:
    """Kills the worker (stuck or not) and forgets it. Call under _lock."""
    global _proc, _conn, _reached
    if _proc is not None:
        _proc.kill()
        _proc.join(5)
    if _conn is not None:
        _conn.close()
    _proc = _conn = None
    _reached = False


def _ask(op: str, *args):
    """op(*args) in the worker, started first when there is none; Unavailable when it can't answer in time."""
    global _proc, _conn, _reached
    if not AVAILABLE:
        raise Unavailable("The MetaTrader5 package isn't installed (Windows only: pip install MetaTrader5)")
    if not _lock.acquire(timeout=WAIT[op] + CONNECT_WAIT):
        raise Unavailable("MetaTrader 5 is still busy with an earlier request")
    try:
        if _proc is None or not _proc.is_alive():
            _stop()
            _conn, child = _ctx.Pipe()
            _proc = _ctx.Process(target=mt5_worker.serve, args=(child, list(TICKERS.values())), name="mt5",
                                 daemon=True)
            _proc.start()
            child.close()
        limit = WAIT[op] if _reached else WAIT[op] + CONNECT_WAIT
        try:
            _conn.send((op, args))
            if not _conn.poll(limit):  # waits without the GIL: the rest of the server keeps running
                _stop()
                raise Unavailable(f"MetaTrader 5 didn't answer in {limit} s (busy or frozen): trying again shortly")
            kind, value = _conn.recv()
        except (EOFError, OSError) as e:
            _stop()
            raise Unavailable(f"The MetaTrader 5 worker stopped ({e or type(e).__name__}): trying again shortly")
        _reached = kind == "ok" or _reached
    finally:
        _lock.release()
    if kind == "ok":
        return value
    if kind == "unavailable":
        raise Unavailable(value)
    raise RuntimeError(value)


def utc_ms(server_seconds) -> np.ndarray:
    """MT5 server-time stamps (seconds) as UTC epoch milliseconds. The hour a clock goes back is never in the data:
    it falls on Sunday night, with the market shut; True picks summer time for it all the same."""
    local = pd.DatetimeIndex(pd.to_datetime(np.asarray(server_seconds, dtype="int64"), unit="s"))
    if local.empty:
        return np.array([], dtype="int64")
    utc = local.tz_localize(SERVER_TZ, ambiguous=np.ones(len(local), dtype=bool), nonexistent="shift_forward")
    return utc.tz_convert("UTC").as_unit("ms").asi8  # as_unit: built from seconds, asi8 alone would stay in seconds


def rates(symbol: str, interval: str, count: int) -> np.ndarray:
    """The pair's newest `count` bars as MT5 sends them (server-time stamps, spread in points, tick volume)."""
    return _ask("rates", TICKERS[symbol], TIMEFRAMES[interval], max(1, min(int(count), MAX_BARS)))


def bars(symbol: str, interval: str, count: int) -> pd.DataFrame:
    """The pair's newest `count` bars (the last one still forming), indexed by UTC start time; volume is the tick
    count, the only volume an over-the-counter market has."""
    got = rates(symbol, interval, count)
    index = pd.to_datetime(utc_ms(got["time"]), unit="ms", utc=True)
    return pd.DataFrame({"open": got["open"], "high": got["high"], "low": got["low"], "close": got["close"],
                         "volume": got["tick_volume"].astype(float)}, index=index)


def tick(symbol: str) -> tuple[float, int] | None:
    """The pair's last bid and its UTC time in ms; None before the terminal has a tick for it."""
    t = _ask("tick", TICKERS[symbol])
    if t is None:
        return None
    bid, time_msc = t
    return bid, int(utc_ms([time_msc // 1000])[0]) + int(time_msc % 1000)


def point(symbol: str) -> float:
    """The pair's price step (MT5 stores spreads in these)."""
    return _ask("point", TICKERS[symbol])


def bidask(symbol: str):
    got = _ask('bidask', TICKERS[symbol])
    if got is None:
        return None
    bid, ask, stamp = got
    return {'bid':bid,'ask':ask,'time':int(utc_ms([stamp//1000])[0])+int(stamp%1000)}


def connected() -> bool:
    """Whether the terminal is up and talking to its broker server (a logged-in terminal can still lose the line)."""
    try:
        return _ask("connected")
    except Unavailable:
        return False
