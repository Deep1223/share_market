"""The Scorekeeper: scores every call the models make against what the pair actually did.

Each call (Chart Model, Pair Moves Model, AI Analyst, Final Prediction in signals) is a probability that the pair's
next day closes above the close of the day it used. It is judged on that next day's plain up/down move, once the
day is final (days.py: a day runs 09:30 to 09:30 IST and is final at 09:45 on the next weekday). Only prices decide
a score, never another model's opinion. Scores go to <data folder>/memory.db (scores).

Usage: started by app/server.py (every hour); or once by hand, printing the track record:
python -m app.scorekeeper
"""
import threading
from datetime import datetime

from .config import TICKERS
from .days import IST, called_day, day_of, final_day
from .db import connect as connect_app
from .fetch import refresh
from .memory_db import connect
from .system import logger, nap

EVERY = 60 * 60    # seconds between scoring rounds

say = logger("scorekeeper")  # also appended to <market dir>/logs/scorekeeper.log


def closes(app) -> dict[str, dict[str, float]]:
    """{symbol: {YYYY-MM-DD: close}} from the daily candles of the pairs."""
    out = {}
    for symbol, ts, close in app.execute(
            f"SELECT symbol, ts, close FROM candles WHERE interval = '1d' AND symbol IN ({','.join('?' * len(TICKERS))})",
            tuple(TICKERS)):
        out.setdefault(symbol, {})[day_of(ts)] = close
    return out


def score(conn, app) -> int:
    """Score every call whose day is over and isn't scored yet; returns how many new scores."""
    px = closes(app)
    now = datetime.now(IST)
    before = conn.total_changes
    for model, symbol, as_of, prob_up in conn.execute(
            f"SELECT model, symbol, as_of, prob_up FROM signals WHERE symbol IN ({','.join('?' * len(TICKERS))}) "
            "AND instr(model, '@') = 0",  # not the calls parked at the day's change (memory_db._park)
            tuple(TICKERS)).fetchall():
        c = px.get(symbol, {})
        # The exact day the call is for: the next weekday. Its candle missing (a holiday, a data gap) leaves the call
        # unscored; it is never judged on a later day's close instead, which is a longer, different move.
        target = called_day(as_of)
        if as_of not in c or target not in c or not final_day(target, now):
            continue
        move = c[target] / c[as_of] - 1
        said = round(2 * prob_up - 1, 4)
        # A neutral call, or a price that didn't move, has no direction to be right or wrong about
        hit = None if said == 0 or move == 0 else int((said > 0) == (move > 0))
        conn.execute("INSERT OR IGNORE INTO scores (model, ref, symbol, session, said, confidence, move, market, "
                     "outcome, hit) VALUES (?,?,?,?,?,?,?,0,?,?)",
                     (model, f"signal:{as_of}", symbol, target, said, abs(said), move, move, hit))
    conn.commit()
    return conn.total_changes - before


def track_record(conn) -> list[tuple]:
    """(model, calls, % right, average move in the called direction %) for every model, on the pairs."""
    return conn.execute(
        "SELECT model, COUNT(*), ROUND(100.0 * AVG(hit), 1), "
        "ROUND(100 * AVG(CASE WHEN said > 0 THEN outcome ELSE -outcome END), 2) FROM scores "
        f"WHERE hit IS NOT NULL AND symbol IN ({','.join('?' * len(TICKERS))}) GROUP BY model ORDER BY model",
        tuple(TICKERS)).fetchall()


def view() -> dict:
    """For the website: every model's track record and the latest scored calls."""
    from .quality import view as quality_view

    marks = ",".join("?" * len(TICKERS))
    conn = connect()
    try:
        recent = conn.execute(
            "SELECT model, symbol, session, said, move, outcome, hit FROM scores "
            f"WHERE symbol IN ({marks}) ORDER BY session DESC, scored_at DESC LIMIT 500", tuple(TICKERS)).fetchall()
        return {
            "total": conn.execute(f"SELECT COUNT(*) FROM scores WHERE symbol IN ({marks})", tuple(TICKERS)).fetchone()[0],
            "models": [{"model": m, "calls": n, "right_pct": r, "gain_pct": g} for m, n, r, g in track_record(conn)],
            "recent": [{"model": m, "symbol": s, "session": d, "said": said, "move": move, "outcome": o, "hit": h}
                       for m, s, d, said, move, o, h in recent],
            "quality": quality_view(mem=conn),
        }
    finally:
        conn.close()


def once() -> int:
    """One scoring round with fresh daily closes; returns how many new scores."""
    app, conn = connect_app(), connect()
    try:
        for symbol in TICKERS:
            try:
                refresh(app, symbol, "1d", "5d")
            except Exception:
                pass  # MetaTrader 5 not reachable: score with what the DB has
        new = score(conn, app)
        if new:
            say(f"scored {new} new calls — " + "; ".join(
                f"{m}: {right}% right on {n}" for m, n, right, _ in track_record(conn)))
        return new
    finally:
        app.close()
        conn.close()


def run() -> None:
    while True:
        try:
            once()
        except Exception as e:  # disk unplugged, DB locked…: try again next round
            say(f"error — {type(e).__name__}: {e}")
        nap(EVERY)


def start() -> None:
    threading.Thread(target=run, daemon=True, name="scorekeeper").start()


if __name__ == "__main__":
    print(f"{once()} new scores")
    for model, n, right, gain in track_record(connect()):
        print(f"{model:<12} {n:>5} calls  {right:>5}% right  {gain:+.2f}% in the called direction")
