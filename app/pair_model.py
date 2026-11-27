"""The Pair Moves Model: predicts XAUUSD, EURUSD and GBPUSD from the three pairs' own stored daily changes.

Only the three enabled instruments are downloaded. Their daily candles are built from hourly data under days.py's
09:30 IST day, final at 09:45 IST on the next weekday. Context is read from those same stored candles, never from
extra indices, rates, commodities or currency feeds. Each training day uses only changes dated before that day.
The Scorekeeper scores the resulting calls in shared memory (signals, model pairs).

Usage: started by app/server.py (checks every hour; one call per weekday, from 09:45 IST until 15:30);
or by hand, printing a walk-forward test first: python -m app.pair_model
"""
import json
import threading
from datetime import datetime

import lightgbm as lgb
import pandas as pd

from .config import TICKERS
from .days import IST, calling, final_day
from .db import connect as connect_app
from .fetch import refresh
from .memory_db import connect as connect_memory
from .scorekeeper import closes
from .system import logger, nap
from .train import PARAMS, ROUNDS, walk_forward

MODEL = "pairs"      # its key in signals and scores
EVERY = 60 * 60      # seconds between checks
# The cues are the three pairs' own daily changes, read from their stored candles: nothing else is downloaded.
CONTEXT = {symbol.lower(): symbol for symbol in TICKERS}
GLOBAL = {key: TICKERS[symbol] for key, symbol in CONTEXT.items()}
FEATURES = [f"{name}_ret" for name in CONTEXT] + ["symbol"]

say = logger("pair_model")  # also appended to <market dir>/logs/pair_model.log


def cues(sessions: list[str], px: dict | None = None) -> pd.DataFrame:
    """Each pair's last stored daily change before the day; never downloads anything."""
    if px is None:
        app = connect_app()
        try:
            px = closes(app)
        finally:
            app.close()
    out = pd.DataFrame({"date": pd.to_datetime(sessions)}).sort_values("date")
    for name, symbol in CONTEXT.items():
        close = pd.Series(px.get(symbol, {}), dtype=float).sort_index()
        if close.empty:
            out[f"{name}_ret"] = float("nan")
            continue
        g = pd.DataFrame({"date": pd.to_datetime(close.index),
                          f"{name}_ret": close.pct_change(fill_method=None).to_numpy()})
        out = pd.merge_asof(out, g.sort_values("date"), on="date", direction="backward",
                            allow_exact_matches=False, tolerance=pd.Timedelta(days=7))
    return out


def calendars(px: dict, now: datetime) -> dict[str, list[str]]:
    """Each pair's final days."""
    return {s: [d for d in sorted(px.get(s, {})) if final_day(d, now)] for s in TICKERS}


def dataset(px: dict, calendar: dict[str, list[str]], cue: pd.DataFrame) -> pd.DataFrame:
    """A row per pair per day of its calendar: the cues before it and whether the pair closed up."""
    rows = [(s, day, px[s][day] / px[s][prev] - 1)
            for s, days in calendar.items() for prev, day in zip(days, days[1:])
            if prev in px.get(s, {}) and day in px[s]]
    df = pd.DataFrame(rows, columns=["symbol", "date", "next_ret"])
    df = df[df["next_ret"] != 0]  # an unchanged close has no direction (see features.build)
    df["date"] = pd.to_datetime(df["date"])
    df["label"] = (df["next_ret"] > 0).astype(int)
    df["symbol"] = pd.Categorical(df["symbol"], categories=list(TICKERS))
    return df.merge(cue, on="date", how="left").dropna(subset=FEATURES[:-1], how="all")


def all_dates(calendar: dict[str, list[str]], now: datetime) -> list[str]:
    """Every day of every calendar, plus today: the dates cues() must cover."""
    return sorted({d for days in calendar.values() for d in days} | {now.date().isoformat()})


def prices() -> dict:
    """Freshly refreshed daily closes of the pairs."""
    app = connect_app()
    try:
        for symbol in TICKERS:
            try:
                refresh(app, symbol, "1d", "5d")
            except Exception:
                pass  # MetaTrader 5 not reachable: work with what the DB has
        return closes(app)
    finally:
        app.close()


def once() -> int:
    """Make today's call if it's due (weekday, 09:45 IST until 15:30, not made yet); returns calls saved."""
    now = datetime.now(IST)
    if not calling(now):
        return 0
    mem = connect_memory()
    try:
        return call(mem, now)
    finally:
        mem.close()


def call(mem, now: datetime) -> int:
    """The call for each pair's day after its last final one, unless it's already made; returns calls saved."""
    px = prices()
    calendar = calendars(px, now)
    due = {s: days[-1] for s, days in calendar.items() if days}  # symbol -> the day its call uses
    if not due:
        return 0
    if mem.execute(f"SELECT 1 FROM signals WHERE model = ? AND symbol IN ({','.join('?' * len(due))}) AND as_of = ?",
                   (MODEL, *due, max(due.values()))).fetchone():
        return 0
    cue = cues(all_dates(calendar, now), px)
    rows = dataset(px, calendar, cue)
    today = cue[cue["date"] == pd.Timestamp(now.date())].iloc[0]
    cues_read = {k: round(float(today[k]), 5) for k in FEATURES if k != "symbol" and today[k] == today[k]}
    symbols = list(due)
    model = lgb.train(PARAMS, lgb.Dataset(rows[FEATURES], rows["label"]), ROUNDS)
    x = pd.DataFrame({name: [today[name]] * len(symbols) for name in FEATURES if name != "symbol"})
    x["symbol"] = pd.Categorical(symbols, categories=list(TICKERS))
    probs = dict(zip(symbols, model.predict(x[FEATURES])))
    detail = json.dumps({"trained_on": len(rows), "cues": cues_read})
    with mem:
        for symbol, prob_up in probs.items():
            mem.execute("INSERT OR IGNORE INTO signals (model, symbol, as_of, prob_up, detail) VALUES (?, ?, ?, ?, ?)",
                        (MODEL, symbol, due[symbol], float(prob_up), detail))
    say(f"call saved after {max(due.values())}: " + ", ".join(f"{s} {p:.0%} up" for s, p in probs.items()))
    return len(probs)


def report() -> None:
    """Walk-forward test of the three-pair context on past days."""
    now = datetime.now(IST)
    px = prices()
    calendar = calendars(px, now)
    df = dataset(px, calendar, cues(all_dates(calendar, now), px))
    print(f"{len(df):,} rows, {df['date'].nunique():,} days from {df['date'].min():%Y-%m-%d}")
    print("Out-of-sample:", json.dumps(walk_forward(df, PARAMS, features=FEATURES)))


def view() -> dict:
    """For the website: the latest call on every pair and the moves it read."""
    mem = connect_memory()
    try:
        rows = mem.execute("SELECT symbol, prob_up, detail, created_at, as_of FROM signals s WHERE model = ? "
                           "AND as_of = (SELECT MAX(as_of) FROM signals WHERE model = s.model AND symbol = s.symbol) "
                           f"AND symbol IN ({','.join('?' * len(TICKERS))}) ORDER BY prob_up DESC",
                           (MODEL, *TICKERS)).fetchall()
        as_of = max((r[4] for r in rows), default=None)
        detail = json.loads(rows[0][2] or "{}") if rows else {}
        return {"as_of": as_of, "made_at": max((r[3] for r in rows), default=None),
                "cues": {k: v for k, v in detail.get("cues", {}).items() if k in FEATURES},
                "trained_on": detail.get("trained_on"), "tickers": GLOBAL,
                "calls": [{"symbol": s, "prob_up": p} for s, p, _, _, _ in rows]}
    finally:
        mem.close()


def run() -> None:
    while True:
        try:
            once()
        except Exception as e:  # MetaTrader 5 off, disk unplugged…: try again next hour
            say(f"error — {type(e).__name__}: {e}")
        nap(EVERY)


def start() -> None:
    threading.Thread(target=run, daemon=True, name="pair_model").start()


if __name__ == "__main__":
    report()
    print(f"{once()} calls saved (only on weekdays from 09:45 IST until 15:30)")
