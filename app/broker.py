"""Auto trading with a broker, by way of OpenAlgo (github.com/marketcalls/openalgo): an open-source gateway you run
yourself that speaks one API to 30+ Indian brokers. CandleCast never holds a broker login. OpenAlgo does, and it is
where SEBI's retail algo rules are met: orders from the static IP your broker whitelists, a broker login each day,
the broker's algo tag.

OpenAlgo has two modes (its /analyzer): analyze, where every order is simulated against the broker's real prices
with virtual money, and live. Live risk-increasing orders require broker-held entry protection. The current
standalone market-order adapter only permits live reductions.

Contracts: EURUSD and GBPUSD as NSE currency futures (exchange CDS), XAUUSD as MCX gold (Paper Trading's gold
contract). The nearest expiry at least roll_days away (OpenAlgo's /expiry) is written <BASE><DDMMMYY>FUT, and its lot
size comes from /symbol. Orders are MARKET and NRML (carried overnight), quantity = lots x lot size. A pair's
position is set by comparing the wanted net position with /openposition and sending the difference.

Auto mode (auto): at 11:00 IST on weekdays it sets each pair's position from the Final Prediction (the same edge as
Paper Trading), keeping a position whose call stays the same. The kill switch and a daily loss limit (on the three
contracts' P&L against `capital`) flatten all three. Every order sent is logged in trading.db (orders).

Settings: the host and API key in %APPDATA%/candlecast/broker.json (never in git or the cloud copy); the rest in
trading.db meta 'broker'.
"""
import json
import os
import threading
import time as clock
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

from .config import TICKERS
from . import broker_risk, outbound
from .days import CALLS_UNTIL, FREEZE_AT, IST
from .db import connect as connect_app, get_meta, set_meta
from .memory_db import connect as connect_memory
from .system import logger

SECRETS = Path(os.environ.get("CANDLECAST_BROKER_FILE")
               or Path(os.environ.get("APPDATA", str(Path.home()))) / "candlecast" / "broker.json")
STRATEGY = "CandleCast"
EXCHANGE = {"EURUSD": "CDS", "GBPUSD": "CDS", "XAUUSD": "MCX"}
HOURS = {"CDS": ("NSE", (9, 0), (17, 0)), "MCX": ("MCX", (9, 0), (23, 30))}
DEFAULTS = {"auto": False, "lots": 1, "live_ok": False, "roll_days": 3, "capital": 100_000.0}
LIMITS = {"lots": (1, 100), "roll_days": (0, 15), "capital": (1_000, 1e9)}
STATUS_EVERY = 60  # seconds the connection's status is reused

say = logger("broker")  # also appended to <market dir>/logs/broker.log
_lock = threading.RLock()
_status: dict = {"at": 0.0, "value": None}
_contracts: dict[tuple, dict] = {}


class BrokerError(RuntimeError):
    """OpenAlgo unreachable, a refused order, or a rule that stops one; the message says why, in words for the page."""


# Settings

def connection() -> dict | None:
    try:
        s = json.loads(SECRETS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return s if s.get("host") and s.get("apikey") else None


def save_connection(host: str, apikey: str) -> None:
    host = host.strip().rstrip("/")
    if not host.startswith(("http://", "https://")):
        raise BrokerError("The OpenAlgo address starts with http:// or https://, e.g. http://127.0.0.1:5000")
    if len(apikey.strip()) < 16:
        raise BrokerError("That doesn't look like an OpenAlgo API key (OpenAlgo → API Key).")
    SECRETS.parent.mkdir(parents=True, exist_ok=True)
    SECRETS.write_text(json.dumps({"host": host, "apikey": apikey.strip()}), encoding="utf-8")
    try:
        os.chmod(SECRETS, 0o600)
    except OSError:
        pass
    _status.update(at=0.0, value=None)
    _contracts.clear()


def forget() -> None:
    SECRETS.unlink(missing_ok=True)
    _status.update(at=0.0, value=None)
    _contracts.clear()


def settings(app) -> dict:
    return {**DEFAULTS, **{k: v for k, v in (get_meta(app, "broker") or {}).items() if k in DEFAULTS}}


def save_settings(change: dict, app=None) -> dict:
    own = app is None
    app = app or connect_app()
    try:
        s = settings(app)
        for key, value in change.items():
            if key in ("auto",):
                s[key] = bool(value)
            elif key == "live_ok":
                if value and change.get("confirm") != "LIVE":
                    raise BrokerError('Type LIVE to allow live orders before the trust check passes.')
                s[key] = bool(value)
            elif key in LIMITS:
                try:
                    v = float(value)
                except (TypeError, ValueError):
                    raise BrokerError(f"{key} must be a number.")
                lo, hi = LIMITS[key]
                if not lo <= v <= hi:
                    raise BrokerError(f"{key} must be between {lo:g} and {hi:g}.")
                s[key] = v if key == "capital" else int(v)
        set_meta(app, "broker", s)
        return s
    finally:
        if own:
            app.close()


# OpenAlgo's API

def _post(path: str, body: dict, timeout: float = 10) -> dict:
    c = connection()
    if not c:
        raise BrokerError("Not connected to OpenAlgo: add its address and API key in Settings.")
    req = urllib.request.Request(f"{c['host']}/api/v1/{path}", json.dumps({"apikey": c["apikey"], **body}).encode(),
                                 {"Content-Type": "application/json"}, method="POST")
    with outbound.request("openalgo", path, outbound.openalgo_target(c["host"], path)) as audit:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                audit["http_status"] = getattr(r, "status", 200)
                out = json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            audit.update(http_status=e.code, status=f"http_{e.code}")
            try:
                msg = json.loads(e.read() or b"{}").get("message")
            except ValueError:
                msg = None
            raise BrokerError(f"OpenAlgo said {e.code}: {msg or e.reason}" + (
                " (wrong API key, or the broker isn't logged in today)" if e.code in (401, 403) else ""))
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise BrokerError(f"OpenAlgo isn't reachable at {c['host']} ({getattr(e, 'reason', e)}): is it running?")
        except ValueError:
            raise BrokerError("OpenAlgo's reply wasn't JSON: is the address right?")
        if out.get("status") != "success":
            audit["status"] = "provider_rejected"
            raise BrokerError(f"OpenAlgo: {out.get('message') or out}")
    return out


def status(fresh: bool = False) -> dict:
    """{connected, broker, mode (analyze | live), error}, asked of OpenAlgo at most every STATUS_EVERY seconds."""
    with _lock:
        if not fresh and _status["value"] is not None and clock.time() - _status["at"] < STATUS_EVERY:
            return _status["value"]
        c = connection()
        value = {"connected": False, "configured": bool(c), "host": c and c["host"],
                 "key_hint": c and f"…{c['apikey'][-4:]}", "broker": None, "mode": None, "error": None}
        if c:
            try:
                value["broker"] = (_post("ping", {}).get("data") or {}).get("broker")
                a = _post("analyzer", {}).get("data") or {}
                flag = a.get("analyze_mode")
                if type(flag) is not bool:
                    raise BrokerError("OpenAlgo returned an unknown trading mode")
                value.update(connected=True, mode="analyze" if flag else "live")
            except BrokerError as e:
                value["error"] = str(e)
        _status.update(at=clock.time(), value=value)
        return value


def _expiry(text: str) -> date | None:
    """An expiry date as OpenAlgo writes it (10-JUL-25 in its docs), or None."""
    for fmt in ("%d-%b-%y", "%d-%b-%Y", "%d%b%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(text).strip(), fmt).date()
        except ValueError:
            continue
    return None


def contract(pair: str, gold: str, roll_days: int, today: date | None = None) -> dict:
    """The futures contract a pair trades as now: {pair, base, symbol, exchange, expiry, lotsize}."""
    if pair not in TICKERS:
        raise BrokerError(f"{pair} isn't traded: only {', '.join(TICKERS)}.")
    today = today or _now().date()
    base, exchange = (gold if pair == "XAUUSD" else pair), EXCHANGE[pair]
    key = (base, exchange, roll_days, today)
    if key in _contracts:
        return _contracts[key]
    dates = _post("expiry", {"symbol": base, "exchange": exchange, "instrumenttype": "futures"}).get("data") or []
    expiries = sorted(d for d in (_expiry(x) for x in dates) if d)
    if dates and not expiries:
        raise BrokerError(f"Couldn't read OpenAlgo's {base} expiry dates (e.g. {dates[0]!r}).")
    usable = [d for d in expiries if (d - today).days >= roll_days]
    if not usable:
        raise BrokerError(f"OpenAlgo lists no {base} futures on {exchange} expiring {roll_days}+ days from now.")
    symbol = f"{base}{usable[0]:%d%b%y}FUT".upper()
    info = _post("symbol", {"symbol": symbol, "exchange": exchange}).get("data") or {}
    found = {"pair": pair, "base": base, "symbol": info.get("symbol") or symbol, "exchange": exchange,
             "expiry": usable[0].isoformat(), "lotsize": max(1, int(float(info.get("lotsize") or 1)))}
    _contracts[key] = found
    return found


def _now() -> datetime:
    return datetime.now(IST)


def exchange_open(exchange: str, at: datetime | None = None) -> bool:
    at = at or _now()
    _, start, end = HOURS[exchange]
    return at.weekday() < 5 and start <= (at.hour, at.minute) < end


def _log(app, mode: str, c: dict, side: str | None, quantity: int | None, reason: str, status_: str,
         orderid: str | None = None, message: str | None = None) -> None:
    with app:
        app.execute("INSERT INTO orders (at, mode, pair, symbol, exchange, side, quantity, reason, status, orderid, "
                    "message) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), mode, c["pair"], c.get("symbol"),
                     c.get("exchange"), side, quantity, reason, status_, orderid, (message or "")[:300]))


def _guard(app, opening: bool = True) -> str:
    """The rules an order passes: connected always; for one that opens or adds risk, not killed, not stopped for the
    day, and live only once trusted. Returns OpenAlgo's mode."""
    from . import paper  # paper reads this module
    st = status(fresh=True)
    if not st["connected"]:
        raise BrokerError(st["error"] or "Not connected to OpenAlgo: add its address and API key in Settings.")
    if not opening:
        return st["mode"]
    if paper.settings(app)["kill"]:
        raise BrokerError("The kill switch is on: no new order until you turn it off.")
    today = get_meta(app, "broker_day") or {}
    if today.get("day") == _now().date().isoformat() and today.get("stopped"):
        raise BrokerError(f"Stopped for today: {today['stopped']}")
    if st["mode"] != "analyze":
        raise BrokerError(broker_risk.ENTRY_BLOCK)
    return st["mode"]


def _simulation_budget(app, c, wanted):
    """Evaluate a projected futures position against the configured stop and shared risk budgets."""
    from . import paper
    import math
    rules = paper.settings(app)
    limits = settings(app)
    risk = limits["capital"] * rules["risk_pct"] / 100
    if risk <= 0 or rules["stop_days"] <= 0:
        raise BrokerError("Enable stop distance and position risk limits before adding exposure")
    projected_lots = abs(wanted) / c["lotsize"]
    if projected_lots > rules["max_lots"]:
        raise BrokerError("Target position exceeds the maximum lots per pair")
    moves = paper._moves(app)
    correlations = paper._correlations(app)
    def position_risk(pair, base, lots):
        move = moves.get(pair, 0)
        try:
            price = paper._price(app, pair, _now())
        except paper.PaperError as exc:
            raise BrokerError(str(exc)) from exc
        amount = lots * move * price * rules["stop_days"] * paper.per_point(base, rules["usdinr"])
        if not math.isfinite(amount) or amount <= 0:
            raise BrokerError("Stop risk needs fresh prices and measured daily moves")
        return amount
    projected = position_risk(c["pair"], c["base"], projected_lots)
    if projected > risk:
        raise BrokerError("Target position exceeds the per-position stop risk budget")
    shared = projected
    if rules["corr_limit"]:
        for pair in TICKERS:
            if pair == c["pair"]:
                continue
            other = _contract_for(app, pair)
            held = position(other)
            corr = correlations.get(frozenset([c["pair"], pair]))
            if held and (corr is None or corr * (1 if held * wanted > 0 else -1) >= rules["corr_limit"]):
                shared += position_risk(pair, other["base"], abs(held) / other["lotsize"])
        if shared > risk * paper.SHARED_RISK:
            raise BrokerError("Target position exceeds the correlated exposure budget")
    return {"modeled_stop_risk_inr": projected, "shared_stop_risk_inr": shared, "budget_inr": risk}


def _send(app, mode: str, c: dict, side: str, quantity: int, reason: str, held: int) -> str:
    wanted = held + (quantity if side == "BUY" else -quantity)
    opening = not broker_risk.reducing(held, wanted)
    if opening and mode != "analyze":
        raise BrokerError(broker_risk.ENTRY_BLOCK)
    for key, order_id, state in broker_risk.pending(app, c["symbol"], mode):
        if order_id:
            _reconcile(app, key, order_id)
        if broker_risk.pending(app, c["symbol"], mode):
            raise BrokerError("Previous order outcome is unresolved. Check the broker order book before retrying.")
        # Reconciliation may have changed the position since the caller read it.
        if position(c) != held:
            raise BrokerError("Position changed during reconciliation. Refresh and retry.")
    snapshot = {"held": held, "target": wanted}
    if opening:
        snapshot.update(_simulation_budget(app, c, wanted))
    try:
        quote = _post("quotes", {"symbol": c["symbol"], "exchange": c["exchange"]}, timeout=2).get("data") or {}
        if isinstance(quote, dict) and 0 < float(quote.get("bid", 0)) <= float(quote.get("ask", 0)) < float("inf"):
            snapshot.update(bid=float(quote["bid"]), ask=float(quote["ask"]), quote_received_at=broker_risk.now_ms())
    except (TypeError, ValueError, BrokerError):
        pass  # missing cost evidence must not prevent an exit
    if mode != _guard(app, opening=opening):
        raise BrokerError("OpenAlgo mode changed while preparing the order")
    key = broker_risk.create_intent(app, mode, c, side, quantity, opening, reason, snapshot)
    try:
        out = _post("placeorder", {"strategy": STRATEGY, "symbol": c["symbol"], "action": side,
                                   "exchange": c["exchange"], "pricetype": "MARKET", "product": "NRML",
                                   "quantity": str(quantity)})
        broker_risk.acknowledge(app, key, str(out.get("orderid") or ""))
    except (BrokerError, ValueError) as e:
        broker_risk.uncertain(app, key, str(e))
        _log(app, mode, c, side, quantity, reason, "unknown", message=str(e))
        say(f"{reason}: {side} {quantity} {c['symbol']} failed: {e}")
        raise BrokerError(f"Order outcome unknown. Verify at the broker before retrying. {e}") from e
    orderid = str(out.get("orderid") or "")
    _log(app, mode, c, side, quantity, reason, "sent", orderid, out.get("message"))
    say(f"{reason}: {side} {quantity} {c['symbol']} sent ({mode}), order {orderid}")
    return orderid


def _reconcile(app, key, order_id):
    try:
        data = _post("orderstatus", {"strategy": STRATEGY, "orderid": order_id}).get("data")
        if isinstance(data, dict):
            broker_risk.reconcile(app, key, data)
    except (BrokerError, ValueError, TypeError):
        return  # preserve the unresolved intent for the next provider receipt


def position(c: dict) -> int:
    """The account's net position in a contract, in units (negative: short)."""
    out = _post("openposition", {"strategy": STRATEGY, "symbol": c["symbol"], "exchange": c["exchange"],
                                 "product": "NRML"})
    try:
        return broker_risk.whole(out.get("quantity"), "broker position")
    except ValueError as exc:
        raise BrokerError(str(exc)) from exc


def _contract_for(app, pair: str) -> dict:
    from . import paper
    return contract(pair, paper.settings(app)["gold"], int(settings(app)["roll_days"]))


def order(pair: str, side: str, lots: int, reason: str = "manual") -> str:
    """A manual order: buy or sell lots of the pair's contract at market. Returns OpenAlgo's order id."""
    side = side.upper()
    if side not in ("BUY", "SELL"):
        raise BrokerError("side must be buy or sell.")
    if not isinstance(lots, int) or lots < 1:
        raise BrokerError("lots must be a whole number, 1 or more.")
    with _lock:
        app = connect_app()
        try:
            c = _contract_for(app, pair)
            if not exchange_open(c["exchange"]):
                name, start, end = HOURS[c["exchange"]]
                raise BrokerError(f"{name} is closed now: it trades {start[0]:02d}:{start[1]:02d}-{end[0]:02d}:{end[1]:02d} "
                                  "IST on weekdays.")
            quantity = lots * c["lotsize"]
            held = position(c)
            wanted = held + (quantity if side == "BUY" else -quantity)
            mode = _guard(app, opening=not broker_risk.reducing(held, wanted))
            return _send(app, mode, c, side, quantity, reason, held)
        finally:
            app.close()


def set_target(app, pair: str, lots: int, reason: str, checked: bool = True) -> str | None:
    """Make the account's net position in the pair's contract `lots` lots (negative: short, 0: flat) with one order
    for the difference. Returns the order id, or None when it already is."""
    c = _contract_for(app, pair)
    if not exchange_open(c["exchange"]):
        raise BrokerError(f"{HOURS[c['exchange']][0]} is closed now.")
    held = position(c)
    wanted = lots * c["lotsize"]
    delta = wanted - held
    if delta == 0:
        return None
    reduces = abs(wanted) < abs(held) and (wanted == 0 or (wanted > 0) == (held > 0))
    mode = _guard(app, opening=not reduces)
    return _send(app, mode, c, "BUY" if delta > 0 else "SELL", abs(delta), reason, held)


def close(pair: str) -> str | None:
    """Flatten the pair's contract (allowed in live mode even before trust: it only reduces risk)."""
    with _lock:
        app = connect_app()
        try:
            return set_target(app, pair, 0, "close")
        finally:
            app.close()


def flatten(app, reason: str) -> list[str]:
    """Flatten all three contracts (the kill switch, the daily loss limit); the ones whose exchange is shut wait."""
    done = []
    for pair in TICKERS:
        try:
            if set_target(app, pair, 0, reason, checked=False):
                done.append(pair)
        except BrokerError as e:
            say(f"{reason}: {pair} not flattened yet: {e}")
    return done


def _today_pnl(app) -> float:
    """The P&L today on the three contracts CandleCast trades, from OpenAlgo's position book."""
    symbols = {_contract_for(app, pair)["symbol"] for pair in TICKERS}
    rows = _post("positionbook", {}).get("data") or []
    return sum(float(r.get("pnl") or 0) for r in rows if r.get("symbol") in symbols)


def check() -> None:
    """Paper Trading's 5-minute check calls this: the kill switch, the daily loss limit and auto mode."""
    from . import paper
    if not connection():
        return
    with _lock:
        app = connect_app()
        try:
            s, p = settings(app), paper.settings(app)
            broker_risk.ensure(app)
            mode = status(fresh=True)["mode"]
            for key, order_id in app.execute("SELECT id,orderid FROM broker_execution_intents WHERE mode=? "
                                             "AND state='acknowledged' LIMIT 20", (mode,)).fetchall():
                _reconcile(app, key, order_id)
            now = _now()
            day = now.date().isoformat()
            if p["kill"]:
                flatten(app, "kill switch")
                return
            if (get_meta(app, "broker_day") or {}).get("day") != day:
                set_meta(app, "broker_day", {"day": day, "acted": False, "stopped": None})
            today = get_meta(app, "broker_day")
            if today["stopped"]:
                flatten(app, "daily loss limit")
                return
            if now.weekday() >= 5 or not status()["connected"]:
                return
            if (pnl := _today_pnl(app)) <= -s["capital"] * p["day_loss_pct"] / 100:
                today["stopped"] = f"daily loss limit: Rs {-pnl:,.0f} lost today on the broker account"
                set_meta(app, "broker_day", today)
                say(today["stopped"])
                flatten(app, "daily loss limit")
                return
            if not s["auto"] or today["acted"] or now.time() < FREEZE_AT:
                return
            as_of = paper._prev_weekday(now.date()).isoformat()
            mem = connect_memory()
            try:
                calls = dict(mem.execute("SELECT symbol, prob_up FROM signals WHERE model = 'final' AND as_of = ?",
                                         (as_of,)))
            finally:
                mem.close()
            if not calls and now.time() < CALLS_UNTIL:
                return  # the Final Prediction isn't made yet
            acted = True
            for pair in TICKERS:
                pr = calls.get(pair)
                want = 0 if pr is None else 1 if pr >= 0.5 + p["edge"] else -1 if pr <= 0.5 - p["edge"] else 0
                try:
                    set_target(app, pair, want * int(s["lots"]), "auto")
                except BrokerError as e:
                    say(f"auto: {pair} not set: {e}")
                    acted = acted and "closed now" not in str(e) and "isn't reachable" not in str(e)
            if acted or now.time() >= CALLS_UNTIL:
                today["acted"] = True
                set_meta(app, "broker_day", today)
        finally:
            app.close()


def view() -> dict:
    """For the website: the connection, the contracts, the account at the broker and CandleCast's orders."""
    from . import paper
    app = connect_app()
    try:
        s, st = settings(app), status()
        out = {"settings": s, "status": st, "contracts": [], "funds": None, "positions": [], "errors": [],
               "execution_policy": broker_risk.capabilities(), "execution_intents": broker_risk.recent(app),
               "trust_passed": paper.trust_passed(app), "today": get_meta(app, "broker_day"),
               "orders": [dict(zip(("id", "at", "mode", "pair", "symbol", "exchange", "side", "quantity", "reason",
                                    "status", "orderid", "message"), r)) for r in app.execute(
                   "SELECT id, at, mode, pair, symbol, exchange, side, quantity, reason, status, orderid, message "
                   "FROM orders ORDER BY id DESC LIMIT 100")]}
        if st["connected"]:
            for pair in TICKERS:
                try:
                    c = _contract_for(app, pair)
                    out["contracts"].append({**c, "open": exchange_open(c["exchange"]),
                                             "hours": "{:02d}:{:02d}-{:02d}:{:02d} IST".format(
                                                 *HOURS[c["exchange"]][1], *HOURS[c["exchange"]][2])})
                except BrokerError as e:
                    out["errors"].append(f"{pair}: {e}")
            try:
                out["funds"] = _post("funds", {}).get("data")
                out["positions"] = _post("positionbook", {}).get("data") or []
            except BrokerError as e:
                out["errors"].append(str(e))
        return out
    finally:
        app.close()


def test() -> dict:
    """Settings' "Test connection": the status asked now, and every contract resolved."""
    _contracts.clear()
    st = status(fresh=True)
    if not st["connected"]:
        return {"status": st, "contracts": [], "errors": [st["error"]]}
    app = connect_app()
    try:
        contracts, errors = [], []
        for pair in TICKERS:
            try:
                contracts.append(_contract_for(app, pair))
            except BrokerError as e:
                errors.append(f"{pair}: {e}")
        return {"status": st, "contracts": contracts, "errors": errors}
    finally:
        app.close()


def brief() -> dict:
    """For the top bar: the connection's last known status, without asking OpenAlgo when it isn't set up."""
    if not connection():
        return {"configured": False, "connected": False, "mode": None, "broker": None}
    st = status()
    return {"configured": True, "connected": st["connected"], "mode": st["mode"], "broker": st["broker"]}
