"""Local API + UI server.

Usage: python -m uvicorn app.server:app --port 8000
"""
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import lightgbm as lgb
import pandas as pd
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (ai_analyst, ai_auto, ai_review, auth, autopilot, broker, chart_model, cloud, final_prediction, lessons_db, live,
               monitor, overview, pair_model, paper, prediction_archive, research, scorekeeper)
from . import prediction_integrity as integrity
from .config import MARKETS, PREVIEW, ROOT, TICKERS
from .db import connect, set_meta
from .features import FEATURES, build
from .fetch import refresh
from .memory_db import connect as connect_memory
from .system import keep_awake

@asynccontextmanager
async def lifespan(_app: FastAPI):
    if PREVIEW:
        # Preview: the website only, no background work (no downloads, training, calls or uploads). For a
        # look at the UI against a scratch data folder (CANDLECAST_MARKET_DIR).
        yield
        return
    keep_awake()  # Windows doesn't fall asleep while the server runs (the screen may still turn off)
    chart_model.start()  # keeps retraining the chart models; each weekday morning, its call on every pair
    scorekeeper.start()  # scores the models' calls against the market every hour
    pair_model.start()  # each weekday morning, the call on every pair from the three pairs' daily moves
    final_prediction.start()  # the call to trade, from all of them (the AI Analyst's pasted answers first)
    ai_review.start()  # dispatch and settle dual-provider paper reviews
    ai_auto.start()  # each weekday morning, the AI Analyst's answers from Gemini and Claude Sonnet through agy
    paper.start()  # Paper Trading: stops, limits and auto mode every 5 minutes
    cloud.start()  # every hour, copies what changed to Cloudflare R2 (only once "upload" is on in cloud.json)
    monitor.start()  # watches all of them every 10 minutes and restarts a stopped one
    live.start()  # live prices from the MetaTrader 5 terminal on this PC, when it is running and logged in
    autopilot.start()  # durable research + prospective scoring; the standalone login worker may own the lease
    prediction_archive.start()  # local copy of saved forecasts and experiment results; never sends orders
    from . import auto_trader
    auto_trader.start_worker()
    try:
        yield
    finally:
        prediction_archive._stop.set()
        autopilot.stop()
        auto_trader._stop.set()


app = FastAPI(title="candlecast", lifespan=lifespan)
from .operations_api import router as operations_router
app.include_router(operations_router)
from .prediction_archive_api import router as prediction_archive_router
app.include_router(prediction_archive_router)
from .depth_api import router as depth_router
app.include_router(depth_router)
from .auto_trader_api import router as auto_trader_router
app.include_router(auto_trader_router)
PRODUCTION = os.environ.get("CANDLECAST_PRODUCTION") == "1"
allowed_hosts = [host.strip() for host in os.environ.get("CANDLECAST_ALLOWED_HOSTS", "").split(",") if host.strip()]
if allowed_hosts:
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=list(dict.fromkeys([*allowed_hosts, "localhost", "127.0.0.1", "app"])))


@app.middleware("http")
async def require_sign_in(request: Request, call_next):
    """Every API path but signing in itself needs a live session (app/auth.py). The UI's files load without one and
    show the sign-in page."""
    path = request.url.path
    if path.startswith("/api/") and path not in auth.OPEN and not auth.allowed(request):
        return JSONResponse({"detail": "Sign in first"}, status_code=401)
    return await call_next(request)


def _client(request: Request) -> str:
    return request.client.host if request.client else ""


def _session(response: Response, cookie: tuple[str, int]) -> None:
    token, max_age = cookie
    response.set_cookie(auth.COOKIE, token, max_age=max_age, httponly=True, secure=PRODUCTION,
                        samesite="strict", path="/")


@app.get("/healthz", include_in_schema=False)
def healthz():
    """Container/proxy health without returning paths, credentials, market data or other private details."""
    app_db = memory = None
    try:
        app_db, memory = connect(), connect_memory()
        app_db.execute("SELECT 1").fetchone()
        memory.execute("SELECT 1").fetchone()
        return {"status": "ok"}
    except Exception:
        raise HTTPException(503, "unhealthy")
    finally:
        if app_db is not None:
            app_db.close()
        if memory is not None:
            memory.close()


def _auth(fn, *args):
    try:
        return fn(*args)
    except auth.AuthError as e:
        raise HTTPException(e.status, str(e))


class SignupIn(BaseModel):
    email: str
    name: str
    password: str
    remember: bool = True


class LoginIn(BaseModel):
    email: str
    password: str
    code: str | None = None
    remember: bool = False


class PasswordIn(BaseModel):
    current: str
    new: str


class PasswordOnlyIn(BaseModel):
    password: str


class CodeIn(BaseModel):
    code: str
    password: str | None = None


@app.get("/api/auth/status")
def auth_status(request: Request):
    """Return this browser's account state without exposing other registered email addresses."""
    return _auth(auth.status, request)


@app.post("/api/auth/signup")
def auth_signup(body: SignupIn, response: Response):
    """Create a database account and sign the new account in."""
    _session(response, _auth(auth.signup, body.email, body.name, body.password, body.remember))
    return {"ok": True}


@app.post("/api/auth/login")
def auth_login(body: LoginIn, request: Request, response: Response):
    _session(response, _auth(auth.login, body.email, body.password, body.code, body.remember, _client(request)))
    return {"ok": True}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response):
    auth.logout(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@app.post("/api/auth/logout-everywhere")
def auth_logout_everywhere(request: Request, response: Response):
    """Ends every session, this one too."""
    auth.sign_out_everywhere(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@app.post("/api/auth/password")
def auth_password(body: PasswordIn, request: Request, response: Response):
    """A new password: every other session ends, this one carries on."""
    _session(response, _auth(auth.change_password, request.cookies.get(auth.COOKIE), body.current, body.new))
    return {"ok": True}


@app.post("/api/auth/totp/start")
def auth_totp_start(body: PasswordOnlyIn, request: Request):
    """A new authenticator key for the phone; it is on once /api/auth/totp/confirm sees a code from it."""
    return _auth(auth.totp_start, request.cookies.get(auth.COOKIE), body.password)


@app.post("/api/auth/totp/confirm")
def auth_totp_confirm(body: CodeIn, request: Request):
    _auth(auth.totp_confirm, request.cookies.get(auth.COOKIE), body.code)
    return {"ok": True}


@app.post("/api/auth/totp/disable")
def auth_totp_disable(body: CodeIn, request: Request):
    _auth(auth.totp_disable, request.cookies.get(auth.COOKIE), body.password or "", body.code)
    return {"ok": True}

# UI bar size (minutes) -> interval the models were trained on.
INTERVAL_FOR = {15: "15m", 60: "1h", 1440: "1d"}
REFRESH_EVERY = 15  # seconds between candle refreshes from MetaTrader 5 (the live price fills in between)
WARMUP = 300        # candles of history fed to the indicators (EMA/RSI need warm-up)

QUOTES_REFRESH_EVERY = 120  # seconds between background refreshes of every pair
IST = timezone(timedelta(hours=5, minutes=30))

_last_refresh: dict[tuple[str, str], float] = {}
_refreshing: set[tuple[str, str]] = set()  # (symbol, interval) with a background refresh running
_refresh_lock = threading.Lock()
_models: dict[str, lgb.Booster] = {}
_lock = threading.Lock()
_quotes_refreshing = threading.Event()
_quotes_last = 0.0


def interval_for(minutes: int) -> str:
    if minutes not in INTERVAL_FOR:
        raise HTTPException(400, f"Supported bar sizes: {sorted(INTERVAL_FOR)} minutes")
    return INTERVAL_FOR[minutes]


def market_for(market: str) -> str:
    if market not in MARKETS:
        raise HTTPException(400, f"market must be one of {list(MARKETS)}")
    return market


def latest_model(conn, interval: str, market: str = "forex"):
    row = conn.execute(
        "SELECT id, name, path, metrics FROM models WHERE interval = ? AND market = ? "
        "ORDER BY active DESC, id DESC LIMIT 1", (interval, market),
    ).fetchone()
    if row is None:
        raise HTTPException(503, f"No {market} {interval} model trained yet: the Chart Model trains one within the hour")
    return row


def load_booster(path: str) -> lgb.Booster:
    with _lock:
        if path not in _models:
            _models[path] = lgb.Booster(model_file=str(ROOT / path))
        return _models[path]


def worked_on(symbol: str) -> str:
    """The symbol, if it is one of the three pairs; anything else is refused, so nothing else downloads."""
    if symbol not in TICKERS:
        raise HTTPException(404, f"{symbol} isn't worked on: only {', '.join(TICKERS)}")
    return symbol


@app.get("/api/candles")
def candles(symbol: str, minutes: int, limit: int = 49):
    symbol = worked_on(symbol)
    interval = interval_for(minutes)
    conn = connect()
    try:
        key = (symbol, interval)
        if not PREVIEW and time.time() - _last_refresh.get(key, 0) > REFRESH_EVERY:
            have = conn.execute("SELECT COUNT(*) FROM candles WHERE symbol=? AND interval=?", key).fetchone()[0]
            if have:
                _refresh_later(symbol, interval)  # the chart gets the stored candles now, not after MT5 answers
            else:
                try:
                    refresh(conn, symbol, interval, None)
                    _last_refresh[key] = time.time()
                except Exception as e:
                    raise HTTPException(502, f"Download failed: {e}")
        rows = conn.execute(
            "SELECT ts, open, high, low, close, volume FROM candles WHERE symbol=? AND interval=? ORDER BY ts DESC LIMIT ?",
            (symbol, interval, limit),
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        raise HTTPException(404, f"No candles for {symbol}")
    keys = ("time", "open", "high", "low", "close", "volume")
    return [dict(zip(keys, r)) for r in reversed(rows)]



@app.get("/api/live")
def live_quote(symbol: str, minutes: int):
    """The pair's price this second and its newest bars from MetaTrader 5 (app/live.py);
    the chart polls it every second and falls back to /api/candles alone while live is False."""
    symbol = worked_on(symbol)
    interval_for(minutes)
    return live.quote(symbol, minutes)


@app.get("/api/live/prices")
def live_prices():
    """Every pair's MetaTrader 5 price this second; live False for a pair with none."""
    return live.prices()

class PredictIn(BaseModel):
    symbol: str
    market: str
    minutes: int
    candles: list[dict]


def _say_pct(prob_up: float) -> float:
    return round(max(prob_up, 1 - prob_up) * 100, 1)


def _refresh_soon(symbol: str, interval: str) -> None:
    """A background refresh, at most once a minute per pair and bar size (a closed market keeps asking)."""
    if not PREVIEW and time.time() - _last_refresh.get((symbol, interval), 0) > 60:
        _refresh_later(symbol, interval)


def chart_call(conn, symbol: str, interval: str, market: str = "forex", origin: str = "chart",
               now: int | None = None, serve_autopilot: bool = True) -> dict:
    """The Chart Model's call on the pair's newest FINAL candle, for the exact next bar (prediction_integrity).

    The server decides the source candle from what it has stored, never from the browser's list: a browser that
    counts a closed candle as forming, or sends a forming one, used to get a call for a candle already closed, or
    one made on half a candle. Recorded once per model and target, with its timing; never rewritten."""
    now = integrity.now_ms() if now is None else now
    # A promoted Autopilot model's forecast was already issued on time for its exact target and is immutable; it is
    # served as recorded (promoted_prediction only returns one whose target is not final yet).
    automated = autopilot.promoted_prediction(symbol, interval, now=now) if serve_autopilot else None
    if automated:
        prob_up = automated["prob_up"]
        trade_eligible = bool(automated.get("trade_eligible", abs(prob_up - .5) >= .05))
        state = "call" if trade_eligible else "wait"
        return {**automated, "state": state, "forecast_available": True, "trade_eligible": trade_eligible,
                "calibrated": True, "prob_up": prob_up, "timing": "prospective",
                "reason": "Forward-qualified shared-gate model" if trade_eligible else
                          "Model forecast only: it does not clear the frozen cost and signal rules",
                "direction": "up" if prob_up >= .5 else "down", "probability": _say_pct(prob_up)}
    times = [int(t) for t, in conn.execute(
        "SELECT ts FROM candles WHERE symbol=? AND interval=? ORDER BY ts DESC LIMIT 3", (symbol, interval))][::-1]
    refreshed = _last_refresh.get((symbol, interval))
    source = integrity.latest_source(times, interval, now, int(refreshed * 1000) if refreshed else None)
    if source is None:
        _refresh_soon(symbol, interval)
        return {"state": "waiting", "forecast_available": False, "trade_eligible": False,
                "reason": "The newest candle is still forming or not stored final yet"}
    target = integrity.target_of(source, interval)
    end = integrity.final_at(target, interval)
    when = integrity.timing(source, interval, now)
    base = {"source_ts": source, "target_ts": target, "target_end": end, "issued_at": now, "timing": when}
    if when == "expired":
        _refresh_soon(symbol, interval)
        return {**base, "state": "stale", "forecast_available": False, "trade_eligible": False,
                "reason": "Stored candles are behind: the next candle has closed already"}
    if integrity.in_rollover(source, interval):
        return {**base, "state": "wait", "forecast_available": False, "trade_eligible": False,
                "reason": "Rollover window (17:00 New York): the model is not trained here"}
    model_id, name, path, metrics = latest_model(conn, interval, market)
    hist = pd.read_sql(
        "SELECT ts, open, high, low, close, volume FROM candles WHERE symbol=? AND interval=? AND ts<=? "
        "ORDER BY ts DESC LIMIT ?", conn, params=(symbol, interval, source, WARMUP),
    ).iloc[::-1].reset_index(drop=True)
    raw = float(load_booster(path).predict(build(hist, interval).iloc[[-1]][FEATURES])[0])
    cal = integrity.calibrate(raw, json.loads(metrics or "{}").get("calibrator"))
    state, reason = integrity.decision(cal, interval)
    shown = cal if cal is not None else raw
    conn.execute(
        "INSERT OR IGNORE INTO predictions (model_id, symbol, interval, ts, prob_up, source_ts, target_end, issued_ms, "
        "prob_raw, calibrated, timing, origin) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (model_id, symbol, interval, target, shown, source, end, now, raw, int(cal is not None), when, origin),
    )
    conn.commit()
    trade_eligible = state == "call"
    return {**base, "state": state, "forecast_available": True, "trade_eligible": trade_eligible,
            "reason": reason, "model": name, "calibrated": cal is not None,
            "prob_up": shown, "prob_up_raw": raw, "direction": "up" if shown >= .5 else "down",
            "probability": _say_pct(shown)}


@app.post("/api/predict")
def predict(body: PredictIn):
    """Forecast the exact next candle from the newest final stored candle.

    `candles` remains a compatibility field; the server never trusts browser OHLC. `forecast_available` means the
    model produced an UP/DOWN lean. `trade_eligible` is deliberately stricter and is true only when that forecast
    clears the frozen validation/cost rule. `stale` or `waiting` means no forecast was produced.
    """
    worked_on(body.symbol)
    market_for(body.market)
    interval = interval_for(body.minutes)
    conn = connect()
    try:
        return chart_call(conn, body.symbol, interval, market_for(body.market))
    finally:
        conn.close()


@app.get("/api/history")
def history(symbol: str, minutes: int, limit: int = 12):
    """Saved calls for this pair, each against the EXACT candle it was about, newest first.

    Per target candle the first recorded call is kept (a later model's re-call of the same candle is not a new
    forecast). Only calls issued on time (timing prospective) are scored; late ones, and rows recorded before
    issue times were kept (unverified), are listed but never counted as right or wrong."""
    worked_on(symbol)
    interval = interval_for(minutes)
    now = integrity.now_ms()
    conn = connect()
    try:
        preds = conn.execute(
            "SELECT ts, prob_up, source_ts, timing, calibrated FROM predictions WHERE symbol=? AND interval=? "
            "AND id IN (SELECT MIN(id) FROM predictions WHERE symbol=? AND interval=? GROUP BY ts) "
            "ORDER BY ts DESC LIMIT ?", (symbol, interval, symbol, interval, limit * 3),
        ).fetchall()
        out = []
        for ts, prob_up, source_ts, when, calibrated in preds:
            # The database retains every prospective forecast for model evaluation. This endpoint is the UI's
            # trade-call history, so a lean that does not clear the current frozen gate must not become a scored call.
            gate_probability = float(prob_up) if calibrated else None
            if integrity.decision(gate_probability, interval)[0] != "call":
                continue
            # Older rows stored only "last candle + bar length" (a Saturday for a Friday's daily call)
            source = int(source_ts) if source_ts is not None else int(ts) - minutes * 60_000
            target = integrity.target_of(source, interval)
            end = integrity.final_at(target, interval)
            if end > now:
                continue  # outcome not known yet
            rows = dict(((int(t), (c, h, lo)) for t, c, h, lo in conn.execute(
                "SELECT ts, close, high, low FROM candles WHERE symbol=? AND interval=? AND ts IN (?, ?)",
                (symbol, interval, source, target))))
            if source not in rows or target not in rows:
                continue  # the exact candle is missing: never scored against a later one
            before = rows[source][0]
            close, high, low = rows[target]
            up = prob_up >= 0.5
            # An unchanged close has no direction: shown as flat and not scored (as the models train)
            actual = "up" if close > before else "down" if close < before else "flat"
            status = "flat" if actual == "flat" else "scored" if when == "prospective" else \
                "late" if when == "late" else "unverified"
            out.append({
                "start": target,
                "end": target + minutes * 60_000,
                "predicted": "up" if up else "down",
                "probability": round((prob_up if up else 1 - prob_up) * 100),
                "calibrated": bool(calibrated),
                "actual": actual,
                "movePct": (close - before) / before * 100,
                "hit": up == (actual == "up") if status == "scored" else None,
                "status": status,
                # In price: the close before, this candle's close, and how far it went up and down on the way
                "prevClose": before,
                "close": close,
                "high": high,
                "low": low,
                "highPct": (high - before) / before * 100,
                "lowPct": (low - before) / before * 100,
            })
            if len(out) == limit:
                break
        return out
    finally:
        conn.close()


def _refresh_later(symbol: str, interval: str) -> None:
    """Refreshes the pair's candles from MetaTrader 5 in the background, one refresh per pair and bar size at a time.
    A busy terminal (fetching history for another program) once held every chart request for minutes."""
    key = (symbol, interval)
    with _refresh_lock:
        if key in _refreshing:
            return
        _refreshing.add(key)

    def run():
        conn = None
        try:
            conn = connect()
            refresh(conn, symbol, interval, "5d")
            _last_refresh[key] = time.time()
        except Exception:
            pass  # MetaTrader 5 off or busy: the chart keeps the stored candles and the next poll tries again
        finally:
            if conn is not None:
                conn.close()
            with _refresh_lock:
                _refreshing.discard(key)

    threading.Thread(target=run, daemon=True, name=f"refresh {symbol} {interval}").start()


def _refresh_all_quotes():
    try:
        conn = connect()
        for symbol in TICKERS:
            try:
                refresh(conn, symbol, "15m", "5d")
                _last_refresh[(symbol, "15m")] = time.time()
            except Exception:
                pass  # keep the other symbols going
        conn.close()
    finally:
        _quotes_refreshing.clear()


def _freshen_quotes() -> None:
    """Refresh every pair's 15-minute candles in the background when the last refresh is older than
    QUOTES_REFRESH_EVERY: the pages showing a price now (the chart picker, the Final Prediction, Paper Trading)
    stay current."""
    global _quotes_last
    if PREVIEW:
        return
    if not _quotes_refreshing.is_set() and time.time() - _quotes_last > QUOTES_REFRESH_EVERY:
        _quotes_refreshing.set()
        _quotes_last = time.time()
        threading.Thread(target=_refresh_all_quotes, daemon=True).start()


@app.get("/api/quotes")
def quotes():
    """Last price, change vs the previous day's close and today's 15m closes for every pair, from the DB.

    Triggers a background refresh when stale, so the next poll gets fresher numbers.
    """
    _freshen_quotes()
    conn = connect()
    try:
        out = {}
        for symbol in TICKERS:
            rows = conn.execute(
                "SELECT ts, close FROM candles WHERE symbol=? AND interval='15m' ORDER BY ts DESC LIMIT 80",
                (symbol,),
            ).fetchall()
            if not rows:
                continue
            day = lambda ts: datetime.fromtimestamp(ts / 1000, IST).date()
            last_day = day(rows[0][0])
            today = [c for ts, c in rows if day(ts) == last_day]
            prev_close = next((c for ts, c in rows if day(ts) < last_day), today[-1])
            out[symbol] = {
                "price": rows[0][1],
                "changePct": (rows[0][1] - prev_close) / prev_close * 100,
                "closes": today[::-1],
            }
        return out
    finally:
        conn.close()


@app.get("/api/models")
def models(market: str = "forex"):
    """Name and walk-forward accuracy of the active model of each interval (market: forex)."""
    market_for(market)
    conn = connect()
    try:
        out = {}
        for interval in INTERVAL_FOR.values():
            try:
                _, name, _, metrics = latest_model(conn, interval, market_for(market))
            except HTTPException:
                continue
            m = json.loads(metrics or "{}")
            out[interval] = {
                "name": name, "accuracy": m.get("accuracy"),
                "confident_accuracy": m.get("confident_accuracy"),
                "majority_accuracy": m.get("majority_accuracy"),
                "edge_vs_majority_pp": m.get("edge_vs_majority_pp"),
                "quality": m.get("quality"), "per_symbol": m.get("per_symbol", {}),
            }
        return out
    finally:
        conn.close()


def _view(fn, *args):
    try:
        return fn(*args)
    except RuntimeError as e:  # E: disk not connected or locked
        raise HTTPException(503, str(e))
    except (ai_analyst.AnswerError, paper.PaperError, broker.BrokerError) as e:  # an answer or order not taken
        raise HTTPException(400, str(e))


@app.get("/api/overview")
def overview_view():
    """Whether every part is doing its job, the Final Prediction's strongest calls and the scorecard."""
    view = _view(overview.view)
    view["models"].append(monitor.health())
    return view


@app.get("/api/monitor")
def monitor_view():
    """What is wrong now, and what the Health Monitor fixed or found lately."""
    return _view(monitor.view)


@app.post("/api/monitor/check")
def monitor_check():
    """Check everything now (with the safe fix), instead of waiting for the next 10-minute round."""
    _view(monitor.run_check)
    return _view(monitor.view)


@app.get("/api/prediction")
def prediction_view():
    """The Final Prediction with each pair's price now, every model's scorecard and its scored past calls."""
    _freshen_quotes()  # its "now" column comes from the latest 15-minute candles
    return _view(final_prediction.view)


@app.get("/api/ai")
def ai_view():
    """The AI Analyst: today's prompt to copy, whether answers are taken now, the answers pasted so far."""
    return _view(ai_analyst.view)


class AnswerIn(BaseModel):
    source: str
    text: str


@app.post("/api/ai/answer")
def ai_answer(body: AnswerIn):
    """A reply pasted from Claude, ChatGPT, DeepSeek or another AI chat: checked, saved, and taken by the Final
    Prediction at once."""
    _view(ai_analyst.answer, body.source, body.text)
    return _view(ai_analyst.view)


@app.get("/api/ai-review")
def ai_review_view():
    """The header's AI switch, the 1h trades waiting for an AI review, the latest decided ones and the newest replay."""
    return _view(ai_review.view)


class AiSwitchIn(BaseModel):
    on: bool


@app.post("/api/ai-review/switch")
def ai_review_switch(body: AiSwitchIn):
    """Change the paper review policy and the daily AI Analyst participation setting."""
    _view(ai_review.set_enabled, body.on)
    return _view(ai_review.view)


class ReviewIn(BaseModel):
    id: int
    source: str
    text: str


@app.post("/api/ai-review/answer")
def ai_review_answer(body: ReviewIn):
    """An AI's reply to one trade's review prompt, pasted back within its deadline."""
    _view(ai_review.answer, body.id, body.source, body.text)
    return _view(ai_review.view)


@app.get("/api/lessons/{topic_id}")
def lesson_view(topic_id: int):
    """A lesson from the lessons database: the ones an AI answer cites open from the Final Prediction page."""
    found = _view(lessons_db.lesson, topic_id)
    if found is None:
        raise HTTPException(404, "No such lesson")
    return found


@app.get("/api/chart-model")
def chart_model_view(market: str = "forex"):
    """The Chart Model's latest daily call on every pair and how its daily model tested."""
    return _view(chart_model.view, market_for(market))


class ResearchIn(BaseModel):
    interval: str = "1h"
    max_days: int = Field(default=1260, ge=250, le=5000)
    costs_bps: dict[str, float] | None = None


@app.get("/api/trade-filter")
def trade_filter_view():
    from . import trade_shadow
    return _view(trade_shadow.view)


@app.get("/api/profit-filter")
def profit_filter_view():
    from . import profit_shadow
    return _view(profit_shadow.view)


@app.get("/api/research")
def research_view(interval: str = "1h"):
    if interval not in research.MINUTES:
        raise HTTPException(400, "Choose 15m, 1h or 1d")
    return research.view(interval)


@app.post("/api/research", status_code=202)
def research_start(body: ResearchIn, request: Request):
    user = _auth(auth.status, request).get("user")
    if not user or user.get("role") != "owner":
        raise HTTPException(403, "Only the workspace owner can start training experiments.")
    try:
        config = research.validate_config(body.interval, body.costs_bps, body.max_days)
        return research.start(config)
    except ValueError as exc:
        raise HTTPException(409 if "already running" in str(exc) else 400, str(exc))


@app.get("/api/research/{run_id}")
def research_report(run_id: str):
    # Resolve only IDs returned by the registry, never a caller-controlled filesystem path.
    record = next((r for r in research.records() if r["id"] == run_id), None)
    if record is None:
        raise HTTPException(404, "Experiment not found")
    return JSONResponse(record, headers={"Content-Disposition": f'attachment; filename="experiment-{record["id"]}.json"'})


class AutopilotIn(BaseModel):
    enabled: bool


@app.get("/api/autopilot")
def autopilot_view():
    return _view(autopilot.view)


@app.post("/api/autopilot")
def autopilot_control(body: AutopilotIn, request: Request):
    user = _auth(auth.status, request).get("user")
    if not user or user.get("role") != "owner":
        raise HTTPException(403, "Only the workspace owner can change automation.")
    autopilot.store.set_enabled(body.enabled)
    if body.enabled:
        autopilot.start()
    return _view(autopilot.view)


@app.get("/api/pair-model")
def pair_model_view():
    """The Pair Moves Model's latest call and the daily moves it read."""
    return _view(pair_model.view)


@app.get("/api/scores")
def scores_view():
    """The Scorekeeper's track records and the latest scored calls."""
    return _view(scorekeeper.view)


@app.get("/api/paper")
def paper_view():
    """Paper Trading: the account, each pair's price, call and position, the trades and the trust check."""
    _freshen_quotes()
    return _view(paper.view)


class OrderIn(BaseModel):
    symbol: str
    side: str      # buy | sell
    lots: int = 1


@app.post("/api/paper/order")
def paper_order(body: OrderIn):
    """A manual paper trade at the price now."""
    _view(paper.place, worked_on(body.symbol), body.side, body.lots)
    return _view(paper.view)


class CloseIn(BaseModel):
    id: int


@app.post("/api/paper/close")
def paper_close(body: CloseIn):
    """Close an open paper trade at the price now."""
    _view(paper.close, body.id)
    return _view(paper.view)


@app.post("/api/paper/settings")
def paper_settings(body: dict):
    """Change Paper Trading's settings (auto mode, lots, limits, the gold contract, USDINR…)."""
    _view(paper.save_settings, body)
    return _view(paper.view)


class SwitchIn(BaseModel):
    on: bool


@app.post("/api/paper/pause")
def paper_pause(body: SwitchIn):
    """Pause the paper simulator only. Never contact or flatten a broker account."""
    _view(paper.pause, body.on)
    return _view(paper.view)


@app.post("/api/paper/kill")
def paper_kill(body: SwitchIn):
    """The kill switch: on closes every open paper trade and the broker positions in the three contracts, and allows
    no new order, paper or broker, until it is off."""
    _view(paper.kill, body.on)
    if body.on and broker.connection():
        conn = _view(connect)
        try:
            broker.flatten(conn, "kill switch")
        finally:
            conn.close()
    return _view(paper.view)


@app.get("/api/desk")
def desk_view():
    """For the top bar and the dashboard: the paper account, the broker, today's AI prompt, the exchanges' hours."""
    return _view(overview.desk)


@app.get("/api/broker")
def broker_view():
    """The OpenAlgo connection, the contracts, the broker account and every order CandleCast sent."""
    return _view(broker.view)


class ConnectIn(BaseModel):
    host: str
    apikey: str


@app.post("/api/broker/connect")
def broker_connect(body: ConnectIn):
    """Save OpenAlgo's address and API key (in %APPDATA%, never in git or the cloud), then test them."""
    _view(broker.save_connection, body.host, body.apikey)
    return _view(broker.test)


class KotakIn(BaseModel):
    consumer_key: str
    mobile_number: str
    ucc: str
    mpin: str
    totp_secret: str


def _kotak_owner(request: Request) -> None:
    user = _auth(auth.status, request).get("user")
    if not user or user.get("role") != "owner":
        raise HTTPException(403, "Only the workspace owner can change the Kotak Neo connection.")


@app.get("/api/kotak")
def kotak_view():
    """Kotak Neo market-feed connection: configured or not, hints only (never a secret), and the feed's state."""
    from . import kotak_feed
    return kotak_feed.view()


@app.post("/api/kotak")
def kotak_save(body: KotakIn, request: Request):
    """Encrypt and save the credentials for this Windows user (%APPDATA%, DPAPI), outside the project and git."""
    _kotak_owner(request)
    from . import kotak_feed
    try:
        return kotak_feed.save(body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        raise HTTPException(503, str(e))


@app.post("/api/kotak/test")
def kotak_test(request: Request):
    """Log in once and look up the three MCX gold contracts (market data only), in the Kotak environment."""
    _kotak_owner(request)
    from . import kotak_feed
    return kotak_feed.test()


@app.post("/api/kotak/forget")
def kotak_forget(request: Request):
    _kotak_owner(request)
    from . import kotak_feed
    return kotak_feed.forget()


@app.post("/api/broker/disconnect")
def broker_disconnect():
    broker.forget()
    return _view(broker.view)


@app.post("/api/broker/test")
def broker_test():
    """Ask OpenAlgo now: the broker, analyze or live, and the three contracts with their lot sizes."""
    return _view(broker.test)


@app.post("/api/broker/settings")
def broker_settings(body: dict):
    """Auto mode at the broker, lots, the capital the daily loss limit uses, and the live-orders override."""
    _view(broker.save_settings, body)
    return _view(broker.view)


class BrokerOrderIn(BaseModel):
    pair: str
    side: str
    lots: int = 1


@app.post("/api/broker/order")
def broker_order(body: BrokerOrderIn):
    """A manual order at market through OpenAlgo."""
    _view(broker.order, worked_on(body.pair), body.side, body.lots)
    return _view(broker.view)


class PairIn(BaseModel):
    pair: str


@app.post("/api/broker/close")
def broker_close(body: PairIn):
    """Flatten one pair's contract at the broker."""
    _view(broker.close, worked_on(body.pair))
    return _view(broker.view)


class ResetIn(BaseModel):
    confirm: str


@app.post("/api/paper/reset")
def paper_reset(body: ResetIn):
    """Delete every paper trade and start the account again (the settings stay). confirm must be RESET."""
    if body.confirm != "RESET":
        raise HTTPException(400, 'confirm must be "RESET"')
    _view(paper.reset)
    return _view(paper.view)


def _alert_pct() -> int:
    """The Storage page's warning level (trading.db meta), or the default while the data folder can't be read."""
    try:
        conn = connect()
    except RuntimeError:
        return monitor.ALERT_PCT
    try:
        return monitor.alert_pct(conn)
    finally:
        conn.close()


@app.get("/api/storage")
def storage_view(refresh: bool = False):
    """Each database here and in Cloudflare R2, and how full the 10 GB is (R2 is asked at most every 10 minutes,
    or now with refresh=true)."""
    return cloud.storage_view(_alert_pct(), refresh)


class StorageIn(BaseModel):
    alert_pct: int


@app.post("/api/storage/settings")
def storage_settings(body: StorageIn):
    """The Storage page's warning level: 70, 80 or 90% full."""
    if body.alert_pct not in (70, 80, 90):
        raise HTTPException(400, "alert_pct must be 70, 80 or 90")
    conn = _view(connect)
    try:
        set_meta(conn, "storage", {"alert_pct": body.alert_pct})
    finally:
        conn.close()
    return cloud.storage_view(body.alert_pct)


class UIFiles(StaticFiles):
    """The built UI. Unknown non-API paths get index.html, so reloading a page such as /prediction works."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code != 404 or path.startswith("api"):
                raise
            return await super().get_response("index.html", scope)


DIST = ROOT / "web" / "dist"
if DIST.exists():
    app.mount("/", UIFiles(directory=DIST, html=True), name="ui")
else:
    @app.get("/", response_class=HTMLResponse)
    def no_ui():
        return "<p>UI not built. Run <code>build_ui.bat</code>, then restart.</p>"
