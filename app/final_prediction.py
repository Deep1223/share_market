"""The Final Prediction: one call per pair for its next day, made from the other models.

A forward-qualified Autopilot call takes priority when available. Otherwise the AI Analyst's call comes first
(app/ai_analyst.py): the average of the answers pasted from AI chats, which read
the chart and both models' calls with the lessons. Without one (no answer pasted for the day, or the AI Analyst's
record has fallen behind the plain average, see ai_analyst.trusted), the call is the plain average of the Chart
Model's probability of closing up and the Pair Moves Model's.

It is made on weekdays from 09:45 IST, once both models have called. Until 11:00 IST (days.FREEZE_AT) each call
replaces the last, so a pasted AI answer takes over at once; after that it stays as it is, and Paper Trading's auto
mode follows it. It goes to the shared memory (signals, model final), where the Scorekeeper scores it.

Usage: started by app/server.py; or once by hand: python -m app.final_prediction
"""
import json
import threading
from datetime import datetime

import numpy as np
import pandas as pd

from . import ai_analyst, ai_review, autopilot, chart_model, pair_model
from .config import MARKETS, TICKERS
from .days import IST, calling, called_day, day_of, final_day, freeze_time
from .db import connect as connect_app
from .memory_db import connect as connect_memory
from .scorekeeper import closes, score, track_record
from .system import logger, nap

MODEL = "final"      # its key in signals and scores
EVERY = 15 * 60      # seconds between checks: the models' own threads do the heavy work
TYPICAL_DAYS = 60    # days whose moves set a pair's typical day's move

say = logger("final_prediction")  # also appended to <market dir>/logs/final_prediction.log


def call(mem, now: datetime) -> int:
    """Bring the models' calls up to date, then make the Final Prediction; returns how many pairs it covers."""
    pair_model.call(mem, now)  # refreshes the daily candles; the Pair Moves Model's call if it isn't made yet
    app = connect_app()
    try:
        for market in MARKETS:
            chart_model.publish(app, market)  # the Chart Model's call, if it wasn't made already
        score(mem, app)  # the day that just ended is scored before the AI Analyst's prompt quotes the records
    finally:
        app.close()
    return combine(mem, now)


def combine(mem, now: datetime) -> int:
    """The Final Prediction from the calls already made, with no download (a pasted AI answer calls this at once);
    returns how many pairs it covers."""
    app = connect_app()
    try:
        px = closes(app)
    finally:
        app.close()
    calendar = pair_model.calendars(px, now)
    as_of = {s: calendar[s][-1] for s in TICKERS if calendar[s]}  # symbol -> the day its call uses
    open_ = {s for s, d in as_of.items() if now < freeze_time(d)}  # calls that may still change
    made = {sym for sym, d in mem.execute("SELECT symbol, as_of FROM signals WHERE model = ?", (MODEL,))
            if as_of.get(sym) == d}
    wanted = [s for s in as_of if s in open_ or s not in made]
    if not wanted:
        return 0
    live = pd.read_sql(f"SELECT model, symbol, as_of, prob_up FROM signals WHERE model IN ('chart', 'pairs') "
                       f"AND symbol IN ({','.join('?' * len(wanted))})", mem, params=wanted)
    live = live[[as_of[sym] == d for sym, d in zip(live["symbol"], live["as_of"])]]
    if live.empty:
        return 0
    live = live.pivot(index="symbol", columns="model", values="prob_up").reset_index()
    if not {"chart", "pairs"} <= set(live.columns):
        return 0  # one of them hasn't called yet
    rows = live.dropna(subset=["chart", "pairs"])
    if rows.empty:
        return 0
    ai = {sym: p for sym, d, p in mem.execute("SELECT symbol, as_of, prob_up FROM signals WHERE model = ?",
                                              (ai_analyst.MODEL,)) if as_of.get(sym) == d}
    rows = rows.assign(ai=rows["symbol"].map(ai).astype(float))
    first = ai_analyst.trusted(mem)[0] and ai_review.enabled()  # the header's AI switch off: the models alone
    average = (rows["chart"] + rows["pairs"]) / 2
    # The AI Analyst's call first: it has already weighed both models with the lessons
    rows["prob_up"] = (rows["ai"] if first else pd.Series(np.nan, index=rows.index)).fillna(average).clip(0.01, 0.99)
    automated = {symbol: autopilot.promoted_prediction(symbol, "1d", as_of=as_of[symbol], now=int(now.timestamp() * 1000))
                 for symbol in rows["symbol"]}
    for index, row in rows.iterrows():
        if selected := automated.get(row["symbol"]):
            rows.loc[index, "prob_up"] = selected["prob_up"]
    with mem:
        for _, r in rows.iterrows():
            inputs = {k: None if pd.isna(r[k]) else round(float(r[k]), 4) for k in ("chart", "pairs", "ai")}
            inputs["ai_first"] = bool(first and pd.notna(r["ai"]))
            if selected := automated.get(r["symbol"]):
                r["prob_up"] = selected["prob_up"]
                inputs["autopilot"] = selected
                inputs["ai_first"] = False
            verb = "INSERT OR REPLACE" if r["symbol"] in open_ else "INSERT OR IGNORE"
            mem.execute(f"{verb} INTO signals (model, symbol, as_of, prob_up, detail) VALUES (?, ?, ?, ?, ?)",
                        (MODEL, r["symbol"], as_of[r["symbol"]], float(r["prob_up"]), json.dumps(inputs)))
    say("call: " + ", ".join(f"{s} {p:.0%} up" for s, p in zip(rows["symbol"], rows["prob_up"])))
    return len(rows)


def once() -> int:
    """Make or refresh today's call when it's due (weekday, 09:45 IST until 15:30); returns pairs called."""
    now = datetime.now(IST)
    if not calling(now):
        return 0
    mem = connect_memory()
    try:
        return call(mem, now)
    finally:
        mem.close()


def prices_now(app) -> dict[str, dict]:
    """Per pair: its last closes (final days only, newest last) and its latest 15-minute price, for the 'now' and
    'if up / if down' columns. Only the last ~120 days are read: enough for TYPICAL_DAYS days."""
    now = datetime.now(IST)
    since = int((now.timestamp() - 120 * 86400) * 1000)
    marks = ",".join("?" * len(TICKERS))
    daily: dict[str, list[tuple[str, float]]] = {}
    for symbol, ts, close in app.execute("SELECT symbol, ts, close FROM candles WHERE interval = '1d' AND ts >= ? "
                                         f"AND symbol IN ({marks}) ORDER BY ts", (since, *TICKERS)):
        day = day_of(ts)
        if final_day(day, now):
            daily.setdefault(symbol, []).append((day, close))
    latest = dict(app.execute("SELECT c.symbol, c.close FROM candles c JOIN (SELECT symbol, MAX(ts) AS ts FROM candles "
                              f"WHERE interval = '15m' AND symbol IN ({marks}) GROUP BY symbol) m "
                              "ON c.symbol = m.symbol AND c.ts = m.ts WHERE c.interval = '15m'", tuple(TICKERS)).fetchall())
    return {s: {"daily": d, "now": latest.get(s)} for s, d in daily.items()}


def typical_move(daily: list[tuple[str, float]]) -> float | None:
    """The median size of the last TYPICAL_DAYS daily moves (0.01 = 1%)."""
    series = [c for _, c in daily]
    moves = sorted(abs(b / a - 1) for a, b in list(zip(series, series[1:]))[-TYPICAL_DAYS:] if a)
    return moves[len(moves) // 2] if moves else None


def levels(call: dict, prices: dict) -> dict:
    """What the call means in price: the close it was made on, the price now, and where a typical day's move
    would take it up or down. The models call the direction only, never the size: these are a typical day's reach,
    not a target."""
    p = prices.get(call["symbol"])
    if not p:
        return {}
    close = dict(p["daily"]).get(call["as_of"])
    typical = typical_move(p["daily"])
    if close is None or typical is None:
        return {"price": p["now"]}
    return {"last_close": close, "price": p["now"], "typical_move": typical,
            "up_to": close * (1 + typical), "down_to": close * (1 - typical)}


def _ai_call(mem, symbol: str, as_of: str) -> dict | None:
    """The AI Analyst's call on a pair with every source's answer, for the page's "Why"."""
    row = mem.execute("SELECT prob_up, created_at FROM signals WHERE model = ? AND symbol = ? AND as_of = ?",
                      (ai_analyst.MODEL, symbol, as_of)).fetchone()
    if row is None:
        return None
    sources = []
    for model, prob, detail, at in mem.execute(
            f"SELECT model, prob_up, detail, created_at FROM signals WHERE symbol = ? AND as_of = ? AND model IN "
            f"({','.join('?' * len(ai_analyst.SOURCE_MODELS))}) ORDER BY model",
            (symbol, as_of, *ai_analyst.SOURCE_MODELS)):
        key = model.removeprefix(f"{ai_analyst.MODEL}_")
        sources.append({"source": key, "label": ai_analyst.SOURCES.get(key, key), "prob_up": prob,
                        "at": at.replace(" ", "T") + "Z", **json.loads(detail or "{}")})
    return {"prob_up": row[0], "made_at": row[1].replace(" ", "T") + "Z", "sources": sources}


def view() -> dict:
    """For the UI: the latest call on every pair with its inputs, every model's scorecard and the Final Prediction's
    scored past calls."""
    now = datetime.now(IST)
    marks = ",".join("?" * len(TICKERS))
    mem = connect_memory()
    try:
        rows = mem.execute("SELECT symbol, prob_up, as_of, detail, created_at FROM signals s WHERE model = ? "
                           "AND as_of = (SELECT MAX(as_of) FROM signals WHERE model = s.model AND symbol = s.symbol) "
                           f"AND symbol IN ({marks}) ORDER BY prob_up DESC", (MODEL, *TICKERS)).fetchall()
        calls = [{"symbol": s, "prob_up": p, "as_of": a, **json.loads(d or "{}")} for s, p, a, d, _ in rows]
        app = connect_app()
        try:
            prices = prices_now(app)
        finally:
            app.close()
        for c in calls:
            c.update(levels(c, prices))
            c["ai_call"] = _ai_call(mem, c["symbol"], c["as_of"])
        first, why = ai_analyst.trusted(mem)
        if not ai_review.enabled():
            first, why = False, "The AI switch in the header is off: the call is the two models' average."
        as_of = max((r[2] for r in rows), default=None)
        return {
            "as_of": as_of,
            "day": called_day(as_of) if as_of else None,
            "made_at": max((r[4] for r in rows), default=None),
            "fixed_at": freeze_time(as_of).isoformat() if as_of else None,
            "fixed": bool(as_of) and now >= freeze_time(as_of),
            "ai": {"first": first, "why": why},
            "calls": calls,
            "scorecard": [{"model": m, "calls": n, "right_pct": right, "gain_pct": gain}
                          for m, n, right, gain in track_record(mem)],
            "past": [{"session": s, "symbol": sym, "prob_up": (said + 1) / 2, "move": move, "hit": hit}
                     for s, sym, said, move, hit in mem.execute(
                         "SELECT session, symbol, said, move, hit FROM scores WHERE model = ? "
                         f"AND symbol IN ({marks}) ORDER BY session DESC, said DESC LIMIT 300", (MODEL, *TICKERS))],
        }
    finally:
        mem.close()


def run() -> None:
    while True:
        try:
            once()
        except Exception as e:  # MetaTrader 5 off, disk unplugged…: try again at the next check
            say(f"error — {type(e).__name__}: {e}")
        nap(EVERY)


def start() -> None:
    threading.Thread(target=run, daemon=True, name="final_prediction").start()


if __name__ == "__main__":
    print(f"{once()} pairs called (weekdays from 09:45 IST until 15:30)")
