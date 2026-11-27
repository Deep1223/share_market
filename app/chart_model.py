"""The Chart Model: LightGBM models of the three pairs' candles, kept learning for as long as the server runs.

Every cycle, for each interval (15m, 1h, 1d): download the pairs' newest candles, then score two LightGBM settings
walk-forward on the same data — the current best and one random variation of it. The winner is trained on
everything and enters the shared shadow registry. The frozen display reference is retained until a candidate
passes the common prospective gate. Historical accuracy alone never replaces a serving model.

After the daily model's turn, its call for every pair's next day goes to the shared memory (signals, model
chart), where the Scorekeeper scores it. The 15m and 1h models serve the Chart page.

Usage: started by app/server.py; or once by hand: python -m app.chart_model
"""
import json
import random
import threading
import time
from datetime import datetime, timezone

import lightgbm as lgb
import pandas as pd

from .config import INTERVALS, MARKET, MARKETS, ROOT
from .days import IST, day_of, final_day
from .db import connect
from .features import FEATURES, build
from .fetch import SOURCE, catch_up
from .memory_db import connect as connect_memory
from .prediction_integrity import calibrate
from .system import logger, nap
from .train import DATASET, PARAMS, load_dataset, save, walk_forward

MODEL = "chart"   # its key in signals and scores
EVERY = 60 * 60   # seconds between learning cycles
FIRST_DELAY = 60  # let the server start and the UI load before the first cycle
WARMUP = 300      # daily candles fed to the indicators for the daily call (EMA/RSI need warm-up)
# Range each tunable LightGBM setting may wander in (ints stay ints)
SEARCH = {
    "learning_rate": (0.005, 0.1),
    "num_leaves": (7, 63),
    "min_data_in_leaf": (50, 1000),
    "feature_fraction": (0.4, 1.0),
    "lambda_l2": (0.0, 30.0),
}

say = logger("chart_model")  # also appended to <market dir>/logs/chart_model.log


def champion(conn, interval: str, market: str = MARKET) -> dict | None:
    """Metrics of the model the server uses now for this market and interval."""
    row = conn.execute(
        "SELECT metrics FROM models WHERE interval = ? AND market = ? ORDER BY active DESC, id DESC LIMIT 1",
        (interval, market)).fetchone()
    return json.loads(row[0] or "{}") if row else None


def mutate(params: dict) -> dict:
    """The same settings with one of them nudged up or down."""
    key = random.choice(list(SEARCH))
    lo, hi = SEARCH[key]
    value = min(max(params[key] * random.uniform(0.6, 1.6), lo), hi)
    return {**params, key: int(round(value)) if isinstance(lo, int) else round(value, 4)}


def learn(conn, interval: str, market: str) -> None:
    from . import model_gate
    model_gate.bootstrap(conn)
    if model_gate.chart_pending(interval):
        return  # one frozen Chart challenger per horizon earns evidence before another is tried
    for symbol in MARKETS[market]:
        try:
            catch_up(conn, symbol, interval)  # every candle since the last one in the DB, however long the gap
        except Exception:
            pass  # MetaTrader 5 not reachable: learn from what the DB has

    df = load_dataset(conn, interval, market)
    if df.empty:
        return
    data_until = int(df["ts"].max())
    best = champion(conn, interval, market) or {}
    if best.get("data_until") == data_until and best.get("source") == SOURCE and best.get("dataset") == DATASET:
        return  # no new candle since the active model was trained, on the same source and the same kind of rows

    base = {**PARAMS, **best.get("params", {})}
    trials = [base, mutate(base)]
    scored = [(walk_forward(df, p, log=lambda *_: None), p) for p in trials]
    metrics, params = max(scored, key=lambda s: s[0]["accuracy"])
    model_id = save(conn, df, interval, params, {**metrics, "data_until": data_until, "source": SOURCE, "dataset": DATASET}, market)
    model_gate.stage(conn, model_id, df)
    tried = ", ".join(f"{m['accuracy']}%" for m, _ in scored)
    say(f"{market} {interval}: new model #{model_id} staged for forward comparison — tried {tried}, kept {metrics['accuracy']}% "
        f"(was {best.get('accuracy', '–')}%)")


def publish(conn, market: str = MARKET) -> int:
    """The daily model's call for every pair's next day; returns how many were new. Made on the latest final daily
    candle (09:45 IST on the next weekday): the models never train on a forming candle, so it can't have leaked
    into them."""
    row = conn.execute("SELECT id, name, path, metrics FROM models WHERE interval = '1d' AND market = ? "
                       "ORDER BY active DESC, id DESC LIMIT 1", (market,)).fetchone()
    if row is None:
        return 0
    model_id, name, path, metrics = row
    calibrator = json.loads(metrics or "{}").get("calibrator")
    booster = lgb.Booster(model_file=str(ROOT / path))
    now = datetime.now(IST)
    mem = connect_memory()
    try:
        before = mem.total_changes
        for symbol in MARKETS[market]:
            hist = pd.read_sql("SELECT ts, open, high, low, close, volume FROM candles WHERE symbol = ? AND "
                               "interval = '1d' ORDER BY ts DESC LIMIT ?", conn, params=(symbol, WARMUP + 2))
            if hist.empty:
                continue
            hist = hist.iloc[::-1].reset_index(drop=True)
            days = [day_of(int(ts)) for ts in hist["ts"]]
            while days and not final_day(days[-1], now):
                hist, days = hist.iloc[:-1], days[:-1]  # the forming candle: call on the last final one
            if hist.empty:
                continue
            as_of = days[-1]
            raw = float(booster.predict(build(hist, "1d").iloc[[-1]][FEATURES])[0])
            # The calibrated probability (fitted on the model's earlier out-of-sample calls) is the call; the raw
            # LightGBM output overstated its confidence (docs/prediction-diagnosis.md). Raw kept in detail.
            cal = calibrate(raw, calibrator)
            prob_up = cal if cal is not None else raw
            mem.execute("INSERT OR IGNORE INTO signals (model, symbol, as_of, prob_up, detail) VALUES (?, ?, ?, ?, ?)",
                        (MODEL, symbol, as_of, prob_up, json.dumps({"model_id": model_id, "name": name, "prob_raw": raw,
                                                                    "calibrated": cal is not None,
                                                                    "issued_utc": datetime.now(timezone.utc)
                                                                    .isoformat(timespec="seconds")})))
        mem.commit()
        return mem.total_changes - before
    finally:
        mem.close()


def view(market: str = MARKET) -> dict:
    """For the website: the latest daily call on every pair, and how the daily model tested."""
    symbols = list(MARKETS.get(market, {})) or [""]  # [""]: a valid IN () that matches nothing
    marks = ",".join("?" * len(symbols))
    mem = connect_memory()
    try:
        as_of = mem.execute(f"SELECT MAX(as_of) FROM signals WHERE model = ? AND symbol IN ({marks})",
                            (MODEL, *symbols)).fetchone()[0]
        rows = mem.execute(f"SELECT symbol, prob_up, created_at FROM signals WHERE model = ? AND as_of = ? "
                           f"AND symbol IN ({marks}) ORDER BY prob_up DESC", (MODEL, as_of, *symbols)).fetchall()
    finally:
        mem.close()
    conn = connect()
    try:
        tested = champion(conn, "1d", market) or {}
    finally:
        conn.close()
    return {"market": market, "as_of": as_of, "made_at": max((r[2] for r in rows), default=None),
            "calls": [{"symbol": s, "prob_up": p} for s, p, _ in rows],
            "accuracy": tested.get("accuracy"), "confident_accuracy": tested.get("confident_accuracy"),
            "confident_share": tested.get("confident_share")}


def cycle() -> None:
    for interval in INTERVALS:
        for market in MARKETS:
            conn = connect()
            try:
                learn(conn, interval, market)
                if interval == "1d" and (made := publish(conn, market)):
                    say(f"{market} 1d: call for the next day saved for {made} pairs")
            except Exception as e:  # one interval or market failing must not stop the others
                say(f"{market} {interval}: failed — {type(e).__name__}: {e}")
            finally:
                conn.close()


def run() -> None:
    time.sleep(FIRST_DELAY)
    while True:
        cycle()
        nap(EVERY)


RECORD_EVERY = 20  # seconds between checks for a newly closed candle to call


def record() -> None:
    """Every pair's call on every newly closed 15m, 1h and daily candle, recorded within a minute of the close
    whether or not a chart is open (origin "recorder"). The chart used to record a call only while someone looked,
    so the serving model had no complete forward record to compare a challenger with on the same candles.
    Each call is the chart's own (server.chart_call): exact target, timing, calibration, recorded once."""
    from .server import chart_call  # the server imports this module; it is fully loaded once this thread runs

    time.sleep(FIRST_DELAY)
    while True:
        for interval in INTERVALS:
            for symbol in MARKETS[MARKET]:
                conn = None
                try:
                    conn = connect()
                    chart_call(conn, symbol, interval, origin="recorder", serve_autopilot=False)
                except Exception:
                    pass  # no model yet, the data folder busy: the next check tries again
                finally:
                    if conn is not None:
                        conn.close()
        time.sleep(RECORD_EVERY)


def start() -> None:
    # The Health Monitor calls this again when "chart_model" stops: start only the thread that is missing
    alive = {t.name for t in threading.enumerate() if t.is_alive()}
    if "chart_model" not in alive:
        threading.Thread(target=run, daemon=True, name="chart_model").start()
    if "chart_recorder" not in alive:
        threading.Thread(target=record, daemon=True, name="chart_recorder").start()
    say(f"started — learns every {EVERY // 60} min while the server runs; records every closed candle's call")


if __name__ == "__main__":
    cycle()
