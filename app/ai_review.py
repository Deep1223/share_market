"""Independent automatic AI reviews of the frozen 1h filter's prospective paper trades.

The header switch enables point-in-time reviews. Every reviewer of the review's policy must approve and the
original market checks must pass. Since 2026-11-27 (policy agy-v1) the reviewers are Gemini and Claude Sonnet through
the agy CLI, with no reply pasted by hand; earlier reviews (dual-v1) were Claude Opus and Codex. See
app/review_workers.py. Historical prompt replays are kept outside this journal.
"""
import argparse
import hashlib
import json
import re
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .ai_analyst import AnswerError, _json, _rsi
from .config import FOREX_KIND, MODELS_DIR
from .db import connect as connect_app, get_meta, set_meta
from .days import IST
from .memory_db import connect as connect_memory
from .system import logger, nap
from . import review_workers

SETTING = "ai_review"       # trading.db meta: {"enabled": true}, the header's AI switch
REVIEW_MINUTES = 15         # replies are taken this long after the model's call; later the hour is well under way
HOUR = 3_600_000
DAY = 86_400_000
CUT = 4 * HOUR              # a CandleCast day starts at 04:00 UTC, 09:30 IST (app/days.py)
BARS = 24                   # hourly bars quoted in a prompt
DAYS = 10                   # daily closes quoted in a prompt
HISTORY = 600               # hourly bars read for the indicators
QUOTE_AGE = 90_000          # a recorded quote prices an entry or exit only this soon after the moment it is for
EVERY = 30                  # seconds between checks
CAPITAL = 1000.0            # rupees the results are shown on, with no leverage
SOURCES = {"claude": "Claude", "codex": "Codex", "chatgpt": "ChatGPT", "deepseek": "DeepSeek", "other": "Other AI",
           "gemini": "Gemini", "sonnet": "Claude Sonnet"}
# An unverified calendar may still be reviewed for observation, but cannot qualify a paper trade.
# Every other blocker (stale quote, event due, costs above the range) prevents opening a review.
REVIEWABLE = {"calendar_unverified"}
CURRENCIES = {"XAUUSD": "USD", "EURUSD": "EUR and USD", "GBPUSD": "GBP and USD"}
AUTOMATION_DB = MODELS_DIR / "autopilot" / "automation.db"
REPLAYS = MODELS_DIR / "ai_review" / "replays"

say = logger("ai_review")
_lock = threading.Lock()
_predictions: dict[str, pd.DataFrame] = {}
_failed: set[tuple[str, int]] = set()

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_reviews (
  id INTEGER PRIMARY KEY,
  model_id TEXT NOT NULL,        -- the trade filter bundle that made the call
  symbol TEXT NOT NULL,
  source_ts INTEGER NOT NULL,    -- the decision bar's open (ms UTC); the call is made on its close
  called_at INTEGER NOT NULL,    -- when the model's call was recorded (ms)
  deadline INTEGER NOT NULL,     -- replies after this are refused (ms)
  target_end INTEGER NOT NULL,   -- the trade's exit: the next bar's close (ms)
  side INTEGER NOT NULL,         -- +1 buy, -1 sell
  close REAL NOT NULL,
  model TEXT NOT NULL,           -- the model's numbers and its own checks (JSON)
  prompt TEXT NOT NULL,
  prompt_sha TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'open',   -- open, answered, expired, scored, unpriced
  decision TEXT,                 -- TAKE, WAIT, or NONE when no reply came in time
  decided_by TEXT,               -- the source of the reply that decided
  answered_at INTEGER,
  model_net_bps REAL,            -- the model alone, entered at its call
  net_bps REAL,                  -- with the review: entered at a TAKE reply, 0 otherwise
  scored_at INTEGER,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(model_id, symbol, source_ts)
);
CREATE TABLE IF NOT EXISTS ai_review_replies (
  review_id INTEGER NOT NULL REFERENCES ai_reviews(id),
  source TEXT NOT NULL,
  received_at INTEGER NOT NULL,
  reply TEXT NOT NULL,
  decision TEXT NOT NULL,
  detail TEXT NOT NULL,          -- confidence, reasons, risks, what it checked (JSON)
  PRIMARY KEY (review_id, source)
);
CREATE TABLE IF NOT EXISTS ai_review_jobs (
  review_id INTEGER NOT NULL REFERENCES ai_reviews(id) ON DELETE CASCADE,
  source TEXT NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(review_id, source)
);
CREATE TABLE IF NOT EXISTS ai_review_comparisons (
  review_id INTEGER NOT NULL REFERENCES ai_reviews(id) ON DELETE CASCADE,
  method TEXT NOT NULL, taken INTEGER NOT NULL, net_bps REAL,
  PRIMARY KEY(review_id, method)
);
"""


# The switch

def enabled(app=None) -> bool:
    """Whether the header's AI switch is on. It is on unless it was turned off."""
    if app is not None:
        return bool((get_meta(app, SETTING) or {}).get("enabled", True))
    app = connect_app()
    try:
        return enabled(app)
    finally:
        app.close()


def set_enabled(on: bool) -> dict:
    with _lock, closing(connect_app()) as app:
        previous = get_meta(app, SETTING) or {}
        if previous.get("enabled") is not bool(on):
            set_meta(app, SETTING, {"enabled": bool(on), "changed_at": datetime.now(IST).isoformat(),
                                    "since": _now() if previous.get("enabled") is False and on else 0})
        if not on:
            with closing(_memory()) as mem, mem:
                mem.execute("UPDATE ai_reviews SET state='expired',decision='NONE' WHERE state='open'")
                mem.execute("UPDATE ai_review_jobs SET state='expired',detail='AI review switched off' "
                            "WHERE state='running'")
    say(f"AI switch {'on' if on else 'off'}")
    return {"enabled": bool(on)}


# The prompt

def _ist(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, IST).strftime("%Y-%m-%d %H:%M")


def _digits(price: float) -> int:
    return 2 if price >= 100 else 5  # gold 2, EURUSD and GBPUSD 5


def _session(ms: int) -> str:
    hour = datetime.fromtimestamp(ms / 1000, timezone.utc).hour
    return ("Asia (Tokyo)" if hour < 7 else "London" if hour < 12 else "London and New York together" if hour < 16
            else "New York" if hour < 21 else "late New York, near the daily rollover")


def _market(bars: pd.DataFrame, source_ts: int) -> str:
    """The pair's last BARS hourly bars, its last DAYS days and the indicators, from bars up to the decision bar
    only: nothing that closes after the decision can get in."""
    bars = bars[bars.ts <= source_ts].sort_values("ts").tail(HISTORY).reset_index(drop=True)
    if len(bars) < 130 or int(bars.ts.iloc[-1]) != source_ts:
        raise AnswerError("Too little hourly history before this decision to write the review prompt.")
    c = bars.close
    last = float(c.iloc[-1])
    d = _digits(last)
    change = c.pct_change()
    rows = [f"{_ist(int(r.ts))}: open {r.open:.{d}f}, high {r.high:.{d}f}, low {r.low:.{d}f}, close {r.close:.{d}f} "
            f"({100 * g:+.2f}%)" for r, g in zip(bars.tail(BARS).itertuples(), change.tail(BARS))]
    ema = lambda n: float(c.ewm(span=n, adjust=False).mean().iloc[-1])
    true_range = pd.concat([bars.high - bars.low, (bars.high - c.shift()).abs(), (bars.low - c.shift()).abs()],
                           axis=1).max(axis=1)
    atr = float(true_range.ewm(alpha=1 / 14, adjust=False).mean().iloc[-1])
    from .fetch import _day_start  # the app's one day rule: Saturday's and Sunday's hours are in Friday's day
    starts = _day_start(pd.DatetimeIndex(pd.to_datetime(bars.ts, unit="ms", utc=True)))
    day = pd.Series(starts.as_unit("ms").asi8, index=bars.index)  # the start (ms) of the day each bar is in
    daily = bars.groupby(day).agg(close=("close", "last"), high=("high", "max"), low=("low", "min"))
    current = int(day.iloc[-1])
    today = daily.loc[current]
    done = daily[daily.index < current].tail(DAYS + 1)
    days = [f"{_ist(int(k))[:10]}: close {v:.{d}f} ({100 * (v / p - 1):+.2f}%)"
            for k, v, p in zip(done.index[1:], done.close.iloc[1:], done.close.iloc[:-1])]
    spread = today.high - today.low
    where = f"{100 * (last - today.low) / spread:.0f}%" if spread > 0 else "50%"
    lines = [f"RSI(14) {float(_rsi(c).iloc[-1]):.1f}",
             f"close vs EMA 20: {100 * (last / ema(20) - 1):+.2f}%, vs EMA 50: {100 * (last / ema(50) - 1):+.2f}%, "
             f"vs EMA 200: {100 * (last / ema(200) - 1):+.2f}%",
             f"ATR(14): {10_000 * atr / last:.0f} bps",
             f"change over the last 24 bars: {100 * (last / c.iloc[-25] - 1):+.2f}%, over the last 120 bars: "
             f"{100 * (last / c.iloc[-121] - 1):+.2f}%",
             f"this day so far (since {_ist(current)} IST): high {today.high:.{d}f}, low {today.low:.{d}f}; the close "
             f"is {where} of the way from the low to the high"]
    return "\n".join(["Last 24 hourly bars (times in IST, bar open; bid prices):", *rows,
                      "Indicators at the last close (hourly):", *lines,
                      "Last 10 days (each 09:30 to 09:30 IST):", *days])


def _record(predictions: pd.DataFrame, threshold: float, before: int) -> dict:
    """The filter's selected calls whose outcome was known before `before` (ms): how often its direction was right
    and its average after costs. The saved test predictions start in 2025."""
    known = predictions[(predictions.available_ts + HOUR <= before) & (predictions.range_meta >= threshold)]
    if known.empty:
        return {"calls": 0}
    return {"calls": int(len(known)), "since": str(known.date.min()), "right": float((known.gross > 0).mean()),
            "net_bps": float(known.net.mean())}


INTRO = ("You are a careful intraday trader. A model has proposed ONE 1-hour trade. Review it before it is placed "
         "and answer TAKE or WAIT.")


def prompt(symbol: str, side: int, close: float, source_ts: int, model: dict, record: dict, bars: pd.DataFrame,
           live: bool, checks: dict | None = None) -> str:
    """The review prompt for the model's call on the bar that opened at source_ts (its close is the decision).
    Both live reviews and replays use only the evidence in the message."""
    called, end = source_ts + HOUR, source_ts + 2 * HOUR
    cost = float(model["cost_bps"])
    rules = ["Rules:"]
    if live:
        rules.append("- Review the supplied snapshot independently. Use only this evidence. Do not browse, "
                     "use external tools, infer unreported news or assume an order has filled.")
    else:
        rules.append("- Use only the data in this message. Do not browse the web or use prices or news you remember.")
    rules += [f"- Costs: a round trip costs about {cost:.1f} bps ({cost / 100:.2f}%) of the price. Say TAKE only when "
              "the move you expect in the trade's direction over the hour clearly beats that; otherwise WAIT.",
              "- Be calibrated: most hours are close to a coin toss. The model's record below says how far to trust "
              "it; a record near 50% right has no edge on its own."]
    if live and checks and not checks.get("calendar_current"):
        rules.append(f"- The app could not verify the economic calendar for {CURRENCIES[symbol]}. Answer WAIT.")
    d = _digits(close)
    verb = "BUY" if side > 0 else "SELL"
    trade = [f"Proposed trade: {verb} {symbol} ({FOREX_KIND[symbol]}) at {close:.{d}f}, the close of the "
             f"{_ist(source_ts)[11:]}-{_ist(called)[11:]} IST hourly bar. Decision at {_ist(called)} IST "
             f"({_session(called)} session); exit at the next bar's close, {_ist(end)} IST.",
             "The model (frozen 1h trade filter: LightGBM on this pair's candles and indicators, fitted on data "
             "before 2024):",
             f"- chance the next hourly close is higher: {100 * model['chart']:.1f}%, so it says {verb}",
             f"- trade-selection score {model['p_trade']:.3f} against its threshold {model['threshold']:.3f}: selected",
             f"- expected high-low range of the next hour: {model['range_bps']:.0f} bps; chance that range is bigger "
             f"than the median of the last 96 hours: {100 * model['p_big']:.0f}%",
             f"- 80% band of the next hour's close: {model['width_bps']:.0f} bps wide"]
    if record.get("calls"):
        trade.append(f"- its record: {record['calls']:,} selected calls since {record['since']} whose result was known "
                     f"before this decision; direction right {100 * record['right']:.1f}%, average "
                     f"{record['net_bps']:+.1f} bps per call after costs")
    else:
        trade.append("- its record: no scored calls yet")
    if live and checks:
        spread = checks.get("spread_bps")
        trade.append("The app's own checks: " + (f"spread now {spread:.1f} bps; " if spread is not None else "")
                     + ("economic calendar verified, no high-impact release due in the hour" if checks.get("calendar_current")
                        else "economic calendar not verified by the app"))
        if checks.get("snapshot"):
            trade.append("Observed MT5 quote and economic release data (UTC epoch milliseconds): "
                         + json.dumps(checks["snapshot"], ensure_ascii=False))
    reply = (f'Reply with this JSON only, nothing before or after it:\n{{"symbol": "{symbol}", "decision_at": '
             f'"{_ist(called)}", "decision": "WAIT", "confidence": "low", "reasons": ["2 to 4 short reasons, strongest '
             'first"], "risks": ["what would make this trade lose"], "checked": ["news or calendar items you checked, '
             'with their times; [] if none"]}')
    return "\n\n".join([INTRO, "\n".join(rules), "\n".join(trade), _market(bars, source_ts), reply])


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse(text: str, symbol: str, source_ts: int) -> dict:
    """A pasted reply to the review of `symbol`'s call on the bar that opened at source_ts, checked:
    {decision, confidence, reasons, risks, checked}."""
    got = _json(text)
    if isinstance(got, list):
        got = next((x for x in got if isinstance(x, dict)), None)
    if not isinstance(got, dict):
        raise AnswerError('No review in the reply: paste the whole JSON with "decision".')
    named = re.sub(r"[^A-Z]", "", str(got.get("symbol") or symbol).upper())
    if named != symbol:
        raise AnswerError(f"This reply is about {named}, but the trade is {symbol}: copy this trade's prompt and ask again.")
    at = str(got.get("decision_at") or "").strip()[:16]
    if at and at != _ist(source_ts + HOUR):
        raise AnswerError(f"This reply is for the {at} decision, not {_ist(source_ts + HOUR)}: copy this trade's "
                          "prompt and ask again.")
    decision = str(got.get("decision") or "").strip().upper()
    if decision not in ("TAKE", "WAIT"):
        raise AnswerError(f'"decision" must be TAKE or WAIT, not {got.get("decision")!r}.')

    def texts(key: str, n: int) -> list[str]:
        v = got.get(key)
        if v is None:
            return []
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list) or any(not isinstance(x, str) for x in v):
            raise AnswerError(f'"{key}" must be text or a list of text items.')
        return [x[:300] for x in v if x.strip()][:n]

    return {"decision": decision, "confidence": str(got.get("confidence") or "")[:10].lower(),
            "reasons": texts("reasons", 5), "risks": texts("risks", 4), "checked": texts("checked", 6)}


# Live reviews

def _memory():
    mem = connect_memory()
    mem.executescript(SCHEMA)
    return mem


def _now() -> int:
    return int(datetime.now(IST).timestamp() * 1000)


def _filter():
    """(report, saved predictions) of the trade filter the live calls come from, or (None, None)."""
    from . import trade_filter
    report = trade_filter.latest()
    if report is None:
        return None, None
    if report["id"] not in _predictions:
        _predictions.clear()
        _predictions[report["id"]] = pd.read_csv(trade_filter.DIRECTORY / report["id"] / "predictions.csv.gz",
                                                 usecols=["symbol", "ts", "available_ts", "date", "gross", "net",
                                                          "range_meta"])
    return report, _predictions[report["id"]]


def _automation():
    return closing(sqlite3.connect(AUTOMATION_DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=30))


def _calls(now: int) -> list[dict]:
    """Read selected 1h calls and the event snapshot available at their issue time."""
    if not AUTOMATION_DB.is_file():
        return []
    with _automation() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT model_id, symbol, source_ts, issued_at, target_end, close, side, chart_score, "
                            "trade_probability, context_json FROM trade_filter_calls WHERE selected = 1 AND issued_at >= ? "
                            "AND issued_at <= ?", (now - REVIEW_MINUTES * 60_000, now)).fetchall()
        calls = []
        for r in rows:
            checks = json.loads(r["context_json"])
            if set(checks.get("reasons") or []) <= REVIEWABLE:
                context = conn.execute("SELECT quote_ts,bid,ask,recorded_at,calendar FROM decision_context "
                                       "WHERE symbol=? AND interval='1h' AND source_ts=? AND recorded_at<=?",
                                       (r["symbol"], r["source_ts"], r["issued_at"])).fetchone()
                if context:
                    calendar = json.loads(context["calendar"])
                    stamp = context["recorded_at"]
                    checks["snapshot"] = {key: context[key] for key in ("quote_ts", "bid", "ask", "recorded_at")}
                    if calendar.get("as_of", now + 1) <= stamp:
                        for group in ("upcoming", "released"):
                            fields = ("scheduled_at", "observed_at", "name", "currency", "importance", "forecast")
                            if group == "released":
                                fields += ("actual",)
                            checks["snapshot"][group] = [
                                {k: e.get(k) for k in fields} for e in calendar.get(group, [])
                                if e["observed_at"] <= stamp and (group != "released" or e["scheduled_at"] <= stamp)
                            ][:12]
                calls.append({**dict(r), "checks": checks})
    return calls


def _open(mem, app, call: dict, report: dict, predictions: pd.DataFrame) -> None:
    symbol, source = call["symbol"], int(call["source_ts"])
    checks = call["checks"]
    from .research import DEFAULT_COSTS
    spread = checks.get("spread_bps")
    cost = (spread + (checks.get("slippage_bps") or 0) + (checks.get("commission_bps") or 0)) if spread is not None \
        else DEFAULT_COSTS[symbol]
    threshold = report["policies"]["range_meta"]["threshold"]
    model = {"chart": call["chart_score"], "p_trade": call["trade_probability"], "threshold": threshold,
             "range_bps": checks.get("range_bps", 0), "p_big": checks.get("p_big", 0),
             "width_bps": checks.get("band_width_bps", 0), "cost_bps": cost, "checks": checks,
             "review_policy": review_workers.POLICY}
    bars = pd.read_sql("SELECT ts, open, high, low, close FROM candles WHERE symbol = ? AND interval = '1h' AND ts <= ? "
                       "ORDER BY ts DESC LIMIT ?", app, params=(symbol, source, HISTORY))
    if bars.empty or int(bars.iloc[0].ts) != source or float(bars.iloc[0].close) != float(call["close"]):
        raise AnswerError("Source candle disagrees with the model's recorded close.")
    text = prompt(symbol, int(call["side"]), float(call["close"]), source, model,
                  _record(predictions[predictions.symbol == symbol], threshold, int(call["issued_at"])),
                  bars, live=True, checks=checks)
    mem.execute("INSERT OR IGNORE INTO ai_reviews (model_id, symbol, source_ts, called_at, deadline, target_end, side, "
                "close, model, prompt, prompt_sha) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (call["model_id"], symbol, source, int(call["issued_at"]),
                 int(call["issued_at"]) + REVIEW_MINUTES * 60_000, int(call["target_end"]), int(call["side"]),
                 float(call["close"]), json.dumps(model, allow_nan=False), text, sha(text)))
    say(f"review opened: {'BUY' if call['side'] > 0 else 'SELL'} {symbol} at {_ist(source + HOUR)} IST")


def _quote(conn, symbol: str, start: int, upper: int, now: int):
    return conn.execute("SELECT quote_ts, bid, ask FROM market_quotes WHERE symbol = ? AND quote_ts BETWEEN ? AND ? "
                        "AND received_at BETWEEN quote_ts AND ? ORDER BY quote_ts, id LIMIT 1",
                        (symbol, start, min(start + QUOTE_AGE, upper), now)).fetchone()


def _net(side: int, entry, exit_, extra_bps: float) -> float:
    """Signed result in bps from recorded quotes: a buy pays the ask and sells at the bid, a sell the reverse."""
    ratio = exit_[1] / entry[2] if side > 0 else exit_[2] / entry[1]
    return side * (ratio - 1) * 10_000 - extra_bps


def _score(mem, now: int) -> None:
    due = mem.execute("SELECT id, symbol, called_at, target_end, side, model, decision, answered_at FROM ai_reviews "
                      "WHERE state IN ('answered', 'expired') AND target_end + ? <= ?", (QUOTE_AGE, now)).fetchall()
    if not due or not AUTOMATION_DB.is_file():
        return
    with _automation() as conn:
        for rid, symbol, called, end, side, model, decision, answered in due:
            checks = json.loads(model).get("checks", {})
            extra = (checks.get("slippage_bps") or 0) + (checks.get("commission_bps") or 0)
            exit_ = _quote(conn, symbol, end, end + QUOTE_AGE, now)
            entry = _quote(conn, symbol, called + 1, end - 1, now)
            mine = _quote(conn, symbol, answered + 1, end - 1, now) if decision == "TAKE" else None
            alone = _net(side, entry, exit_, extra) if entry and exit_ else None
            reviewers = review_workers.POLICIES.get(json.loads(model).get("review_policy"))
            dual = reviewers is not None
            allowed = not checks.get("reasons") and checks.get("calendar_current") is True
            if dual and not allowed:
                alone = 0.0
            if decision == "TAKE":
                net = _net(side, mine, exit_, extra) if mine and exit_ else None
            else:
                net = 0.0
            priced = alone is not None and net is not None
            variants = []
            if dual:
                votes = dict(mem.execute("SELECT source,received_at FROM ai_review_replies "
                                         "WHERE review_id=? AND decision='TAKE'", (rid,)))
                variants = [("model", int(allowed), alone), ("both", int(decision == "TAKE"), net)]
                for method in reviewers:
                    take = allowed and method in votes
                    q = _quote(conn, symbol, votes[method]+1, end-1, now) if take else None
                    value = _net(side, q, exit_, extra) if q and exit_ else None if take else 0.0
                    variants.append((method, int(take), value))
            if (not priced or any(v[2] is None for v in variants)) and now - end < DAY:
                continue  # quotes may still be on their way
            mem.executemany("INSERT OR IGNORE INTO ai_review_comparisons VALUES (?,?,?,?)",
                            [(rid, *v) for v in variants])
            mem.execute("UPDATE ai_reviews SET state = ?, model_net_bps = ?, net_bps = ?, scored_at = ? WHERE id = ?",
                        ("scored" if priced else "unpriced", alone, net, now, rid))


def cycle(now: int | None = None) -> None:
    """Open a review for each new selected call (switch on), close the ones past their deadline, score the ended."""
    now = now or _now()
    with _lock:
        mem = _memory()
        try:
            with mem:
                mem.execute("UPDATE ai_reviews SET state = 'expired', decision = 'NONE' WHERE state = 'open' "
                            "AND deadline < ?", (now,))
            app = connect_app()
            try:
                if enabled(app):
                    since = (get_meta(app, SETTING) or {}).get("since", 0)
                    calls = [c for c in _calls(now) if c["issued_at"] >= since]
                    if calls:
                        report, predictions = _filter()
                        for call in calls:
                            if report is None or call["model_id"] != report["id"] or mem.execute(
                                    "SELECT 1 FROM ai_reviews WHERE model_id = ? AND symbol = ? AND source_ts = ?",
                                    (call["model_id"], call["symbol"], call["source_ts"])).fetchone():
                                continue
                            try:
                                with mem:
                                    _open(mem, app, call, report, predictions)
                            except Exception as e:  # too little history, a bad row: the other calls still open
                                key = (call["symbol"], int(call["source_ts"]))
                                if key not in _failed:
                                    _failed.add(key)
                                    say(f"no review for {key[0]} at {_ist(key[1] + HOUR)}: {type(e).__name__}: {e}")
            finally:
                app.close()
            with mem:
                _score(mem, now)
        finally:
            mem.close()


def answer(review_id: int, source: str, text: str, now: int | None = None) -> dict:
    """Save the first timely vote per source. Two independent TAKE votes qualify a paper call."""
    if source not in SOURCES:
        raise AnswerError(f"Unknown source {source!r}: one of {', '.join(SOURCES)}.")
    if not text.strip():
        raise AnswerError("Nothing was pasted.")
    with _lock:
        if not enabled():
            raise AnswerError("AI review is off.")
        mem = _memory()
        try:
            mem.execute("BEGIN IMMEDIATE")
            now = _now() if now is None else now
            row = mem.execute("SELECT symbol, source_ts, deadline, state, called_at, model FROM ai_reviews WHERE id = ?",
                              (review_id,)).fetchone()
            if row is None:
                raise AnswerError("No such review.")
            symbol, source_ts, deadline, state, called, model_json = row
            if now < called or now > deadline or state not in ("open", "answered"):
                raise AnswerError(f"Too late: replies for this trade were taken until {_ist(deadline)[11:]} IST.")
            model = json.loads(model_json)
            reviewers = review_workers.POLICIES.get(model.get("review_policy"))
            dual = reviewers is not None
            if dual and source not in reviewers:
                raise AnswerError(f"This trade requires independent {' and '.join(reviewers.values())} reviews.")
            reply = parse(text, symbol, source_ts)
            with mem:
                inserted = mem.execute("INSERT OR IGNORE INTO ai_review_replies (review_id, source, received_at, "
                                       "reply, decision, detail) VALUES (?,?,?,?,?,?)", (review_id, source, now,
                                       text[:20_000], reply["decision"], json.dumps(reply))).rowcount
                if not inserted:
                    raise AnswerError("This source already submitted a review.")
                if dual:
                    votes = mem.execute("SELECT decision,received_at FROM ai_review_replies WHERE review_id=? "
                                        f"AND source IN ({','.join('?' * len(reviewers))})",
                                        (review_id, *reviewers)).fetchall()
                    if len(votes) == len(reviewers):
                        checks = model["checks"]
                        take = (not checks.get("reasons") and checks.get("calendar_current") is True
                                and all(v[0] == "TAKE" for v in votes))
                        mem.execute("UPDATE ai_reviews SET state='answered',decision=?,decided_by=?,answered_at=? "
                                    "WHERE id=? AND state='open'", ("TAKE" if take else "WAIT",
                                    " + ".join(reviewers.values()),
                                    max(v[1] for v in votes), review_id))
                elif state == "open":
                    mem.execute("UPDATE ai_reviews SET state = 'answered', decision = ?, decided_by = ?, answered_at = ? "
                                "WHERE id = ?", (reply["decision"], source, now, review_id))
        finally:
            mem.close()
    say(f"review {review_id}: {SOURCES[source]} says {reply['decision']}")
    return reply


def view(now: int | None = None) -> dict:
    """For the header and its drawer: the switch, the reviews waiting for a reply, the latest decided ones and the
    newest replay."""
    now = now or _now()
    mem = _memory()
    try:
        def review(r) -> dict:
            (rid, symbol, source_ts, called, deadline, end, side, close, model, state, decision, by, answered,
             alone, net) = r
            out = {"id": rid, "symbol": symbol, "side": "buy" if side > 0 else "sell", "close": close,
                   "decision_at": datetime.fromtimestamp((source_ts + HOUR) / 1000, IST).isoformat(),
                   "deadline": datetime.fromtimestamp(deadline / 1000, IST).isoformat(),
                   "exit_at": datetime.fromtimestamp(end / 1000, IST).isoformat(), "state": state,
                   "decision": decision, "decided_by": SOURCES.get(by or "", by), "model_net_bps": alone,
                   "net_bps": net, "chart": json.loads(model)["chart"]}
            out["model_inr"] = None if alone is None else round(CAPITAL * alone / 10_000, 2)
            out["inr"] = None if net is None else round(CAPITAL * net / 10_000, 2)
            return out

        columns = ("id, symbol, source_ts, called_at, deadline, target_end, side, close, model, state, decision, "
                   "decided_by, answered_at, model_net_bps, net_bps")
        waiting = [{**review(r), "prompt": text} for *r, text in mem.execute(
            f"SELECT {columns}, prompt FROM ai_reviews WHERE state = 'open' AND deadline >= ? ORDER BY called_at",
            (now,))]
        recent = [review(r) for r in mem.execute(
            f"SELECT {columns} FROM ai_reviews WHERE state <> 'open' ORDER BY called_at DESC LIMIT 12")]
        for r in waiting:
            r["received"] = [x[0] for x in mem.execute("SELECT source FROM ai_review_replies WHERE review_id=?",
                                                       (r["id"],))]
            # Each automatic reviewer's progress on this trade: its vote, or its attempt's state and why it failed
            r["votes"] = dict(mem.execute("SELECT source, decision FROM ai_review_replies WHERE review_id=?", (r["id"],)))
            r["jobs"] = {s: {"state": st, "detail": d} for s, st, d in mem.execute(
                "SELECT source, state, detail FROM ai_review_jobs WHERE review_id=?", (r["id"],))}
        providers = []
        for key, label in review_workers.REVIEWERS.items():
            job = mem.execute("SELECT state,detail FROM ai_review_jobs WHERE source=? "
                              "ORDER BY review_id DESC LIMIT 1", (key,)).fetchone()
            providers.append({"key": key, "label": label, "installed": bool(review_workers.executable(key)),
                              "status": job[0] if job else "untested", "detail": job[1] if job else ""})
        comparisons = [dict(method=m, opportunities=n, priced=p, taken=t, mean_bps=b) for m,n,p,t,b in
                       mem.execute("SELECT method,count(*),count(net_bps),sum(taken),avg(net_bps) "
                                   "FROM ai_review_comparisons GROUP BY method")]
        summary = dict(zip(("reviews", "taken", "scored", "model_net_bps", "net_bps"), mem.execute(
            "SELECT COUNT(*), COUNT(CASE WHEN decision = 'TAKE' THEN 1 END), COUNT(CASE WHEN state = 'scored' THEN 1 END), "
            "AVG(CASE WHEN state = 'scored' THEN model_net_bps END), AVG(CASE WHEN state = 'scored' THEN net_bps END) "
            "FROM ai_reviews").fetchone()))
    finally:
        mem.close()
    latest = REPLAYS / "latest.json"
    replay_ = None
    if latest.is_file():
        try:
            day = json.loads(latest.read_text(encoding="utf-8"))["day"]
            replay_ = json.loads((REPLAYS / day / "report.json").read_text(encoding="utf-8"))["summary"]
            dual_result = REPLAYS / day / "dual-summary.json"
            if dual_result.is_file():
                comparison = json.loads(dual_result.read_text(encoding="utf-8"))
                if comparison["model_id"] == replay_["model_id"] and comparison["date"] == day:
                    replay_["dual"] = comparison
        except (OSError, KeyError, ValueError):
            replay_ = None
    return {"enabled": enabled(), "minutes": REVIEW_MINUTES, "capital": CAPITAL,
            "sources": [{"key": k, "label": v} for k, v in review_workers.REVIEWERS.items()],
            "policy": review_workers.POLICY, "providers": providers, "comparisons": comparisons,
            "open": waiting, "recent": recent, "summary": summary, "replay": replay_}


def run() -> None:
    while True:
        try:
            cycle()
            review_workers.dispatch()
        except Exception as e:  # a locked database or a missing file: try again at the next check
            say(f"error — {type(e).__name__}: {e}")
        nap(EVERY)


def start() -> None:
    if not any(t.name == "ai_review" for t in threading.enumerate()):
        threading.Thread(target=run, daemon=True, name="ai_review").start()


# Replay of a past day

def _path(rows: pd.DataFrame, take: pd.Series, capital: float = CAPITAL) -> list[float]:
    """Money after each decision hour: the hour's taken trades share the money equally (never more than the money,
    so no leverage), each returns its net."""
    money, out = capital, []
    for _, hour in rows.groupby("available_ts", sort=True):
        chosen = hour[take.loc[hour.index]]
        if len(chosen):
            money *= 1 + chosen.net_bps.mean() / 10_000
        out.append(money)
    return out


def _ceiling(rows: pd.DataFrame, capital: float = CAPITAL, costs: bool = False) -> float:
    """Money at the end with perfect hindsight: each hour, all of it on the pair that moved most, the right way."""
    money = capital
    for _, hour in rows.groupby("available_ts", sort=True):
        best = (hour.ret_bps.abs() - (hour.cost_bps if costs else 0)).max()
        money *= 1 + max(best, 0) / 10_000
    return money


def replay(day: str, replies: Path | None = None) -> dict:
    """The AI review method over the IST day `day`, from the frozen trade filter's saved predictions (fitted before
    2024, threshold set on 2024, so none of it saw the day). Writes the prompts first (packs/ with their hashes), then
    reads the outcomes. With `replies` (JSON {"reviewer": ..., "replies": {pack file: reply text}}), the AI's
    decisions are applied too. The live records are not touched."""
    from . import research, trade_filter
    report = trade_filter.latest()
    if report is None:
        raise ValueError("No trade filter bundle: run python -m app.trade_filter first.")
    threshold = report["policies"]["range_meta"]["threshold"]
    predictions = pd.read_csv(trade_filter.DIRECTORY / report["id"] / "predictions.csv.gz")
    on_day = pd.to_datetime(predictions.available_ts, unit="ms", utc=True).dt.tz_convert(IST).dt.strftime("%Y-%m-%d")
    rows = predictions[on_day == day].sort_values(["available_ts", "symbol"]).reset_index(drop=True)
    if rows.empty:
        raise ValueError(f"The trade filter has no saved 1h predictions for {day}.")
    candles = research.read_candles("1h")
    folder = REPLAYS / day

    # 1. The prompts, from data up to each decision only. Written once, before any outcome is read.
    rows["selected"] = rows.range_meta >= threshold
    rows["side"] = np.where(rows.long_side == 1, 1, -1)
    rows["pack"] = ""
    packs, texts = {}, {}
    for i, r in rows[rows.selected].iterrows():
        bars = candles[(candles.symbol == r.symbol) & (candles.ts <= r.ts)]
        model = {"chart": r.chart, "p_trade": r.range_meta, "threshold": threshold, "range_bps": r.range_bps,
                 "p_big": r.p_big, "width_bps": r.width_bps, "cost_bps": r.cost_bps}
        text = prompt(r.symbol, int(r.side), float(r.close), int(r.ts), model,
                      _record(predictions, threshold, int(r.available_ts)), bars, live=False)
        name = f"{len(packs) + 1:02d}-{r.symbol}-{_ist(int(r.available_ts))[11:].replace(':', '')}.txt"
        texts[name] = text
        packs[name] = {"row": int(i), "symbol": r.symbol, "decision_at": _ist(int(r.available_ts)), "sha256": sha(text),
                       "newest_bar_in_prompt": _ist(int(bars.ts.max()))}
        rows.loc[i, "pack"] = name
    manifest = folder / "packs.json"
    if manifest.is_file():
        first = json.loads(manifest.read_text(encoding="utf-8"))["packs"]
        if {n: p["sha256"] for n, p in first.items()} != {n: p["sha256"] for n, p in packs.items()}:
            raise ValueError(f"The prompts for {day} differ from the ones first written: the data or the code changed.")
    else:
        (folder / "packs").mkdir(parents=True, exist_ok=True)
        for name, text in texts.items():
            (folder / "packs" / name).write_text(text, encoding="utf-8")
        manifest.write_text(json.dumps({"made_at": datetime.now(IST).isoformat(timespec="seconds"),
                                        "model_id": report["id"], "packs": packs}, indent=2), encoding="utf-8")

    # 2. The AI's decisions, if its replies are given.
    rows["ai"] = None
    rows["ai_reason"] = ""
    reviewer = None
    if replies is not None:
        given = json.loads(Path(replies).read_text(encoding="utf-8"))
        reviewer = {k: v for k, v in given.items() if k != "replies"}
        for name, text in given["replies"].items():
            i = packs[name]["row"]
            got = parse(text, rows.loc[i, "symbol"], int(rows.loc[i, "ts"]))
            rows.loc[i, "ai"] = got["decision"]
            rows.loc[i, "ai_reason"] = "; ".join(got["reasons"][:2])

    # 3. The outcomes: the next bar's close, from the candles, checked against the filter's own label.
    bars = candles.set_index(["symbol", "ts"]).close
    rows["exit_close"] = [bars.get((s, int(t) + HOUR)) for s, t in zip(rows.symbol, rows.ts)]
    rows = rows.dropna(subset=["exit_close"]).reset_index(drop=True)
    ret = rows.exit_close / rows.close - 1
    if not np.allclose(ret, rows.next_ret, rtol=0, atol=1e-9):
        raise ValueError("Candle closes disagree with the filter's saved outcomes.")
    rows["ret_bps"] = ret * 10_000
    rows["net_bps"] = rows.side * rows.ret_bps - rows.cost_bps
    model_take = rows.selected
    ai_take = rows.selected & (rows.ai == "TAKE")
    model_path, ai_path = _path(rows, model_take), _path(rows, ai_take)
    hours = rows.groupby("available_ts", sort=True).ngroup()
    rows["model_money"] = [model_path[h] for h in hours]
    rows["ai_money"] = [ai_path[h] for h in hours]

    mem = connect_memory()
    try:
        mem.executescript(SCHEMA)
        start_ms = int(pd.Timestamp(day, tz=IST).timestamp() * 1000)
        recorded = mem.execute("SELECT COUNT(*) FROM ai_reviews WHERE called_at >= ? AND called_at < ?",
                               (start_ms, start_ms + DAY)).fetchone()[0]
        analyst = mem.execute("SELECT COUNT(*) FROM ai_answers WHERE as_of = ?",
                              ((pd.Timestamp(day) - pd.offsets.BDay(1)).strftime("%Y-%m-%d"),)).fetchone()[0]
    finally:
        mem.close()
    best = _ceiling(rows)
    taken = rows[model_take]
    summary = {
        "day": day, "interval": "1h", "capital_inr": CAPITAL, "model_id": report["id"],
        "decisions": int(len(rows)), "hours": int(hours.nunique()),
        "first_decision": _ist(int(rows.available_ts.min())), "last_decision": _ist(int(rows.available_ts.max())),
        "model": {"trades": int(model_take.sum()), "right": int((taken.side * taken.ret_bps > 0).sum()),
                  "end_inr": round(model_path[-1], 2), "pnl_inr": round(model_path[-1] - CAPITAL, 2)},
        "ai": None if replies is None else {
            "reviewed": int(rows.ai.notna().sum()), "take": int(ai_take.sum()),
            "right": int((rows[ai_take].side * rows[ai_take].ret_bps > 0).sum()),
            "end_inr": round(ai_path[-1], 2), "pnl_inr": round(ai_path[-1] - CAPITAL, 2), "reviewer": reviewer},
        "recorded_at_the_time": {"ai_reviews": int(recorded), "ai_analyst_answers": int(analyst)},
        "hindsight_best_inr": round(best, 2), "hindsight_best_after_costs_inr": round(_ceiling(rows, costs=True), 2),
        "target_inr": 1100.0,
        "leverage_for_target_with_hindsight": round(100 / (best - CAPITAL), 1) if best > CAPITAL else None,
        "costs_bps": research.DEFAULT_COSTS,
        "notes": ["Model: the frozen 1h trade filter, fitted on data before 2024 with its threshold set on 2024. "
                  "Outcomes: close to close of the next hourly bar, minus the assumed round-trip cost.",
                  "The money is shared equally by the trades of the same hour, so it is never more than the capital "
                  "(no leverage).",
                  "Replay prompts carry no news or calendar check (web off), so the replayed review tests the chart "
                  "part of the method only. Live reviews also receive available MT5 calendar evidence."]}
    keep = ["available_ts", "symbol", "selected", "side", "chart", "range_meta", "range_bps", "close", "exit_close",
            "ret_bps", "cost_bps", "net_bps", "pack", "ai", "ai_reason", "model_money", "ai_money"]
    table = rows.reindex(columns=keep).assign(decision_ist=lambda d: d.available_ts.map(lambda t: _ist(int(t))))
    table = table.drop(columns="available_ts").round(4)
    table.to_csv(folder / "trades.csv", index=False, encoding="utf-8")
    (folder / "report.json").write_text(json.dumps({"summary": summary}, indent=2, allow_nan=False), encoding="utf-8")
    (REPLAYS / "latest.json").write_text(json.dumps({"day": day}), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI review: switch, replay of a past day")
    parser.add_argument("--replay", metavar="YYYY-MM-DD")
    parser.add_argument("--replies", type=Path)
    parser.add_argument("--switch", choices=["on", "off"])
    args = parser.parse_args()
    if args.switch:
        print(set_enabled(args.switch == "on"))
    if args.replay:
        print(json.dumps(replay(args.replay, args.replies), indent=2))
