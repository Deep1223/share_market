"""For the website's home page: whether every part is doing its job on schedule, the Final Prediction's strongest
calls and the scorecard.

Each part gets a state: ok (did its job on schedule), waiting (its next run isn't due yet, or it waits for you),
late (overdue: usually the server isn't running) or off (skipped today, or switched off). A pair's day is final at
09:45 IST on the next weekday, and every model calls on the last final day.
"""
from datetime import datetime, time

from . import ai_analyst, broker, final_prediction, paper
from .config import TICKERS
from .days import CALLS_UNTIL, FINAL_AT, FREEZE_AT, IST, called_day, final_day
from .db import connect as connect_app
from .memory_db import connect as connect_memory
from .scorekeeper import closes

GRACE = time(10, 15)  # IST: a model that hasn't called the day by then is late (calls start at FINAL_AT)


def _utc(sqlite_time: str | None) -> str | None:
    """SQLite's datetime('now') text (UTC, no zone) as ISO 8601 with Z, for the browser."""
    return sqlite_time.replace(" ", "T") + "Z" if sqlite_time else None


def models(mem, app) -> list[dict]:
    now = datetime.now(IST)
    ref = next(iter(TICKERS))
    final = [d for d in sorted(closes(app).get(ref, {})) if final_day(d, now)]
    last_final = final[-1] if final else None  # every model calls on the day after it
    morning_due = now.weekday() < 5 and GRACE <= now.time() < CALLS_UNTIL
    one = lambda sql, *args: mem.execute(sql, args).fetchone()[0]
    marks = ",".join("?" * len(TICKERS))
    later = f" · next call on weekdays from {FINAL_AT:%H:%M} IST"

    def signal_model(key: str) -> tuple[str | None, str | None]:
        return mem.execute(f"SELECT as_of, MAX(created_at) FROM signals WHERE model = ? AND symbol IN ({marks}) AND "
                           f"as_of = (SELECT MAX(as_of) FROM signals WHERE model = ? AND symbol IN ({marks}))",
                           (key, *TICKERS, key, *TICKERS)).fetchone()

    def called(as_of: str | None) -> str:
        return f"Call for {called_day(as_of)}" if as_of else "No call yet"

    out = []
    for key, name, role in (("chart", "Chart Model", "Candles and indicators"),
                            ("pairs", "Pair Moves Model", "The three pairs' moves")):
        as_of, made = signal_model(key)
        state = ("ok" if as_of is not None and as_of == last_final else "late" if morning_due else "waiting")
        out.append({"key": key, "name": name, "role": role, "last": _utc(made), "state": state,
                    "detail": called(as_of) + ("" if morning_due or state == "ok" else later)})

    as_of, made = signal_model(ai_analyst.MODEL)
    s = ai_analyst.status(mem, now, app)
    if as_of is not None and as_of == last_final:
        state, detail = "ok", f"{called(as_of)}, from {s['answered']} pasted answer{'s' if s['answered'] != 1 else ''}"
    elif s["ready"] and s["accepting"]:
        until = datetime.fromisoformat(s["deadline"]).strftime("%H:%M")
        state, detail = "waiting", f"Prompt ready: paste an AI answer by {until} IST"
    elif s["ready"]:
        state, detail = "off", (f"No answer pasted for {called_day(s['as_of'])}: the Final Prediction used the two "
                                "models' average")
    else:
        state, detail = "waiting", f"The prompt is ready on weekdays from {FINAL_AT:%H:%M} IST"
    out.append({"key": "ai", "name": "AI Analyst", "role": "Your pasted AI answers", "last": _utc(made),
                "state": state, "detail": detail})

    as_of, made = signal_model(final_prediction.MODEL)
    state = ("ok" if as_of is not None and as_of == last_final else "late" if morning_due else "waiting")
    out.append({"key": "final", "name": "Final Prediction", "role": "The call to trade", "last": _utc(made),
                "state": state, "detail": called(as_of) + ("" if morning_due or state == "ok" else later)})

    scored = one(f"SELECT MAX(scored_at) FROM scores WHERE symbol IN ({marks})", *TICKERS)
    overdue = one(f"SELECT COUNT(*) FROM signals g WHERE g.as_of < ? AND g.symbol IN ({marks}) "
                  "AND instr(g.model, '@') = 0 AND NOT EXISTS "
                  "(SELECT 1 FROM scores s WHERE s.model = g.model AND s.ref = 'signal:' || g.as_of "
                  "AND s.symbol = g.symbol)", last_final or "", *TICKERS)
    total = one(f"SELECT COUNT(*) FROM scores WHERE symbol IN ({marks})", *TICKERS)
    out.append({"key": "scorekeeper", "name": "Scorekeeper", "role": "Scores every call", "last": _utc(scored),
                "state": "late" if overdue else "ok" if total else "waiting",
                "detail": f"{total:,} calls scored" + (f", {overdue} overdue" if overdue else "")
                          + ("" if total else f" · scores come each weekday from {FINAL_AT:%H:%M} IST")})

    p = paper.settings(app)
    open_n = app.execute("SELECT COUNT(*) FROM paper_trades WHERE closed_at IS NULL").fetchone()[0]
    last_trade = app.execute("SELECT MAX(COALESCE(closed_at, opened_at)) FROM paper_trades").fetchone()[0]
    stopped = app.execute("SELECT stopped FROM paper_days WHERE day = ?", (now.date().isoformat(),)).fetchone()
    if p["kill"]:
        state, detail = "off", "Kill switch on: no new trade"
    elif stopped and stopped[0]:
        state, detail = "off", f"Stopped for today: {stopped[0]}"
    else:
        state = "ok"
        detail = f"Auto {'on' if p['auto'] else 'off'} · {open_n} open position{'s' if open_n != 1 else ''}"
    out.append({"key": "paper", "name": "Paper Trading", "role": "Dummy money", "last": last_trade, "state": state,
                "detail": detail})
    return out


def desk() -> dict:
    """For the top bar and the dashboard: the paper account, the broker connection, today's AI prompt, the
    exchanges' hours and today's schedule."""
    now = datetime.now(IST)
    today = now.date().isoformat()
    app, mem = connect_app(), connect_memory()
    try:
        s = paper.settings(app)
        a = paper.account(app, s)
        start = app.execute("SELECT start_equity FROM paper_days WHERE day = ?", (today,)).fetchone()
        open_n = app.execute("SELECT COUNT(*) FROM paper_trades WHERE closed_at IS NULL").fetchone()[0]
        ai = ai_analyst.status(mem, now, app)
        trusted = paper.trust_passed(app)
        made = mem.execute("SELECT COUNT(*) FROM signals WHERE model = ? AND as_of = ?",
                           (final_prediction.MODEL, ai["as_of"] or "")).fetchone()[0] if ai["as_of"] else 0
    finally:
        app.close()
        mem.close()
    weekday = now.weekday() < 5
    for_today = bool(ai["as_of"]) and called_day(ai["as_of"]) == today
    t = now.time()

    def step(at, label: str, done: bool) -> dict:
        return {"at": f"{at:%H:%M}", "label": label, "done": done, "due": weekday and not done and t >= at}

    schedule = [
        step(FINAL_AT, "Models call the day; the AI prompt is ready", for_today and ai["ready"]),
        step(FREEZE_AT, "Paste AI answers before this", for_today and ai["answered"] > 0),
        step(FREEZE_AT, "Final Prediction fixed; auto mode trades", for_today and made > 0 and t >= FREEZE_AT),
        step(CALLS_UNTIL, "No new calls after this", t >= CALLS_UNTIL),
    ] if weekday else []
    return {"now": now.isoformat(timespec="seconds"), "weekday": weekday,
            "paper": {"equity": a["equity"], "today": a["equity"] - (start[0] if start else a["equity"]),
                      "open": open_n, "auto": s["auto"], "kill": s["kill"], "start": s["start_balance"]},
            "trust_passed": trusted, "broker": broker.brief(), "ai": {**ai, "for_today": for_today},
            "markets": {"NSE": paper.is_open("NSE", now), "MCX": paper.is_open("MCX", now)},
            "schedule": schedule}


def view() -> dict:
    mem, app = connect_memory(), connect_app()
    try:
        health = models(mem, app)
    finally:
        mem.close()
        app.close()
    calls = final_prediction.view()
    strongest = sorted(calls["calls"], key=lambda c: -abs(c["prob_up"] - 0.5))[:5]
    return {"models": health, "as_of": calls["as_of"], "day": calls["day"], "made_at": calls["made_at"],
            "strongest": strongest, "scorecard": calls["scorecard"]}
