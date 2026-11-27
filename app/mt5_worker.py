"""The one process that talks to the MetaTrader 5 terminal (app/mt5_feed.py starts it and asks it over a pipe).

The MetaTrader5 package keeps Python's GIL for the whole of each call. Inside the server, one call the terminal didn't
answer (busy fetching deep history for another program, on 2026-11-24) froze every thread: the website, the API and
the live prices all stopped for good. Here a stuck call stops this process alone; mt5_feed kills it after its time
limit and starts a fresh one on the next call.

Nothing here is imported from app/ at load time: the child starts quickly and the server never loads MetaTrader5.
"""
import time

ASKS = 3  # the first ask for deep history makes the terminal fetch it from its server: ask again a few times


class Unavailable(RuntimeError):
    """The terminal can't serve data now: package missing, terminal not running or not logged in, pair not listed."""


def serve(conn, names: list[str]) -> None:
    """Answers (op, args) requests on `conn` until the server closes its end. `names`: the pairs' terminal names,
    each selected in Market Watch on connecting."""
    try:
        import MetaTrader5 as mt5
    except ImportError:
        mt5 = None
    ready = False

    def connect() -> None:
        """Reaches the terminal (starting it when closed) once, and again whenever it went away."""
        nonlocal ready
        if mt5 is None:
            raise Unavailable("The MetaTrader5 package isn't installed (Windows only: pip install MetaTrader5)")
        if ready and mt5.terminal_info() is not None:
            return
        ready = False
        if not mt5.initialize(timeout=60_000):
            _, message = mt5.last_error()
            mt5.shutdown()
            raise Unavailable(f"MetaTrader 5 isn't ready ({message}): open it and log in to an account")
        if mt5.account_info() is None:
            mt5.shutdown()
            raise Unavailable("MetaTrader 5 has no account: log in (a free MetaQuotes-Demo account is enough)")
        missing = [name for name in names if not mt5.symbol_select(name, True)]
        if missing:
            mt5.shutdown()
            raise Unavailable(f"Your MetaTrader 5 server doesn't list {', '.join(missing)}")
        ready = True

    def rates(name: str, timeframe: str, count: int):
        for ask in range(ASKS):
            got = mt5.copy_rates_from_pos(name, getattr(mt5, timeframe), 0, count)
            if got is not None and len(got):
                return got
            if ask < ASKS - 1:
                time.sleep(2)
        raise Unavailable(f"MetaTrader 5 sent no {timeframe} bars for {name} ({mt5.last_error()[1]})")

    def tick(name: str):
        t = mt5.symbol_info_tick(name)
        return (float(t.bid), int(t.time_msc)) if t is not None and t.time_msc else None

    def bidask(name: str):
        t = mt5.symbol_info_tick(name)
        return (float(t.bid), float(t.ask), int(t.time_msc)) if t is not None and t.time_msc else None

    def connected() -> bool:
        info = mt5.terminal_info()
        return bool(info and info.connected)

    def point(name: str) -> float:
        info = mt5.symbol_info(name)
        if info is None:
            raise Unavailable(f"MetaTrader 5 has no symbol info for {name}")
        return float(info.point)

    ops = {"rates": rates, "tick": tick, "bidask": bidask, "connected": connected, "point": point}
    while True:
        try:
            op, args = conn.recv()
        except (EOFError, OSError):  # the server stopped or dropped this worker
            break
        try:
            connect()
            reply = ("ok", ops[op](*args))
        except Unavailable as e:
            ready = False
            reply = ("unavailable", str(e))
        except Exception as e:  # a failure drops the connection so the next call reconnects
            ready = False
            reply = ("error", f"{type(e).__name__}: {e}")
        try:
            conn.send(reply)
        except (EOFError, OSError):
            break
    if mt5 is not None:
        mt5.shutdown()
