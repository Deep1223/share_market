"""Live prices from the MetaTrader 5 terminal on this PC (app/mt5_feed.py), so the chart moves every second.

The stored candles come from the same terminal (app/fetch.py), refreshed every few seconds at most; this thread
reads each pair's last tick and newest 15-minute and hourly bars every second, for the chart's forming candle and
the pair tabs. Without the terminal, /api/live says why and the chart shows the stored candles alone.
"""
import threading
import time

from . import mt5_feed
from .config import TICKERS

THREAD = "live"
TICK_EVERY = 1.0  # seconds between reads of the terminal
RETRY_EVERY = 30  # seconds between attempts to reach a terminal that isn't there or isn't logged in
STALE_AFTER = 300  # seconds: an older last tick (terminal offline, market shut) isn't shown as live
BARS = 4  # newest bars sent per bar size: the forming one and the last few closed
MINUTES = {15: "15m", 60: "1h"}  # the daily bar only moves with the price (its day starts 09:30 IST)

_lock = threading.Lock()
_state: dict = {"state": "off", "reason": "Not started", "prices": {}, "bars": {}}


def _set(**changes) -> None:
    with _lock:
        _state.update(changes)


def status() -> dict:
    with _lock:
        return {"state": _state["state"], "reason": _state["reason"]}


def quote(symbol: str, minutes: int) -> dict:
    """The pair's live price and newest bars; live False (with the reason) when there is nothing current to show."""
    with _lock:
        price = _state["prices"].get(symbol)
        bars = _state["bars"].get(symbol, {}).get(minutes, [])
        state, reason = _state["state"], _state["reason"]
    if state != "live":
        return {"live": False, "reason": reason}
    if price is None:
        return {"live": False, "reason": f"No {symbol} tick yet"}
    if time.time() * 1000 - price["time"] > STALE_AFTER * 1000:
        return {"live": False, "reason": f"No {symbol} tick in the last {STALE_AFTER // 60} minutes"}
    return {"live": True, "price": price["price"], "time": price["time"], "bars": bars}


def prices() -> dict:
    """Every pair's live price (no bars), for the chart's pair tabs."""
    out = {}
    for symbol in TICKERS:
        q = quote(symbol, 15)
        out[symbol] = {"live": q["live"], "price": q.get("price"), "time": q.get("time")}
    return out


def _bars(symbol: str, interval: str) -> list[dict]:
    df = mt5_feed.bars(symbol, interval, BARS)
    return [{"time": int(ts.value // 1_000_000), "open": float(r.open), "high": float(r.high), "low": float(r.low),
             "close": float(r.close), "volume": float(r.volume)} for ts, r in zip(df.index, df.itertuples(index=False))]


def _loop() -> None:
    while True:
        try:
            ticks = {s: mt5_feed.tick(s) for s in TICKERS}
            prices_now = {s: {"price": t[0], "time": t[1]} for s, t in ticks.items() if t is not None}
            bars = {s: {m: _bars(s, interval) for m, interval in MINUTES.items()} for s in TICKERS}
            if mt5_feed.connected():
                _set(state="live", reason=None, prices=prices_now, bars=bars)
            else:
                _set(state="off", reason="MetaTrader 5 lost its connection to its server")
            time.sleep(TICK_EVERY)
        except Exception as e:  # terminal closed, not logged in, package failed: say why and try again
            _set(state="off", reason=str(e) if isinstance(e, mt5_feed.Unavailable) else f"MetaTrader 5 stopped answering ({e})")
            time.sleep(RETRY_EVERY)


def start() -> None:
    """Starts the live-price thread (once); without the MetaTrader5 package it only records why prices are off."""
    if not mt5_feed.AVAILABLE:
        _set(state="off", reason="The MetaTrader5 package isn't installed (Windows only: pip install MetaTrader5)")
        return
    if any(t.name == THREAD and t.is_alive() for t in threading.enumerate()):
        return
    threading.Thread(target=_loop, name=THREAD, daemon=True).start()
