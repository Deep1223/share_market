"""Paper Trading: a virtual rupee account that trades the three pairs the way an Indian broker would, to test the
calls with dummy money before any real money.

Contracts (as Indian exchanges list them; none lists XAUUSD, so gold is MCX gold):
- EURUSD, GBPUSD: NSE cross-currency futures, 1 lot = 1,000 euros / pounds, priced in US dollars, paid in rupees;
- XAUUSD: MCX Gold Petal (1 g), Gold Guinea (8 g) or Gold Mini (100 g), priced in rupees (gold in dollars x USDINR x India's
  import duty).
Prices are proxy 15-minute candles from MetaTrader 5, not executable exchange quotes.
Every fill pays half the spread plus configurable adverse slippage. Orders use an illustrative fee model (brokerage 0.03% or
₹20, exchange transaction charges, SEBI fee, stamp duty on a buy, CTT on an MCX sell, 18% GST). Orders fill only
while the exchange is open (NSE 09:00-17:00, MCX 09:00-23:30 IST, weekdays). USDINR is a setting: no INR feed is
downloaded.

Manual entries require today's eligible signal, fresh prices and affordable whole lots. Auto mode: each weekday at 11:00 IST (days.FREEZE_AT,
when the Final Prediction is fixed) it buys a pair whose call is at least 0.5 + edge, sells one at most 0.5 - edge
and stays out otherwise. A position whose call stays the same is kept (no new charges); one whose call flips or
fades is closed. Risk limits for both modes: most lots per pair, a stop loss and a target at a number of the pair's
typical days' moves, a daily loss limit (closes everything and stops for the day) and a kill switch (closes
everything; no new trade until it is off).

Position sizing (the "1% rule"): with a stop loss, a trade may lose at most risk_pct of equity at its stop. Auto mode
buys as many lots as that allows (up to the most lots per pair); a manual order that would risk more is refused.
The three pairs are all priced in US dollars, so they often move together: trades the same way on pairs whose
60-day correlation is at least corr_limit share one risk budget of SHARED_RISK trades (a buy of EURUSD and a buy of
GBPUSD are mostly one bet against the dollar). The trust check also asks a Monte Carlo question of the closed
trades: replayed in random order, how often would the next RUIN_TRADES trades fall RUIN_FALL from a peak?

The account lives in trading.db: paper_trades, paper_days, and meta 'paper' for the settings.

Usage: started by app/server.py (checks every 5 minutes); the website's Paper Trading page.
"""
import json
import math
import threading
from datetime import date, datetime, time, timedelta, timezone
from itertools import combinations

import numpy as np

from .config import PREVIEW, TICKERS
from .days import CALLS_UNTIL, FREEZE_AT, IST, called_day, final_day
from .db import connect as connect_app
from .fetch import refresh
from .memory_db import connect as connect_memory
from .scorekeeper import closes
from .system import logger, nap

EVERY = 5 * 60       # seconds between checks (stops, targets, the daily loss limit, auto mode)
FRESH = 40 * 60      # seconds: an older price (MetaTrader 5 off, the laptop asleep) isn't traded at
MOVE_DAYS = 60       # daily moves that set a pair's typical move (stops, targets, break-even)
CORR_DAYS = 60       # daily changes the pairs' correlations are measured on
SHARED_RISK = 1.5    # correlated trades the same way may together risk this many single trades' budgets
RUIN_TRADES, RUIN_FALL, RUIN_PATHS, RUIN_MIN = 250, 0.20, 2000, 30  # Monte Carlo: horizon, fall, paths, trades needed
OZ = 31.1035         # grams in a troy ounce
GOLD_DUTY = 0.06     # India's import duty, part of MCX's gold price
CONTRACTS = {
    "EURUSD": {"symbol": "EURUSD", "exchange": "NSE", "name": "EURUSD futures (NSE), 1 lot = 1,000 EUR",
               "units": 1000, "spread": 0.0002, "margin": 0.035},
    "GBPUSD": {"symbol": "GBPUSD", "exchange": "NSE", "name": "GBPUSD futures (NSE), 1 lot = 1,000 GBP",
               "units": 1000, "spread": 0.0002, "margin": 0.035},
    "GOLDPETAL": {"symbol": "XAUUSD", "exchange": "MCX", "name": "Gold Petal (MCX), 1 lot = 1 g",
                  "grams": 1, "spread_inr_g": 1.0, "margin": 0.0925},
    "GOLDGUINEA": {"symbol": "XAUUSD", "exchange": "MCX", "name": "Gold Guinea (MCX), 1 lot = 8 g",
                   "grams": 8, "spread_inr_g": 0.5, "margin": 0.0925},
    "GOLDM": {"symbol": "XAUUSD", "exchange": "MCX", "name": "Gold Mini (MCX), 1 lot = 100 g",
              "grams": 100, "spread_inr_g": 0.2, "margin": 0.0925},
}
GOLD = ["GOLDPETAL", "GOLDGUINEA", "GOLDM"]
# Illustrative legacy discount-broker fee schedule, not a verified current Kotak tariff.
FEES = {"NSE": {"exchange": 0.0000035, "stamp": 0.000001, "ctt": 0.0},
        "MCX": {"exchange": 0.000021, "stamp": 0.00002, "ctt": 0.0001}}
BROKERAGE, BROKERAGE_CAP, SEBI_FEE, GST = 0.0003, 20.0, 0.000001, 0.18
HOURS = {"NSE": (time(9, 0), time(17, 0)), "MCX": (time(9, 0), time(23, 30))}

DEFAULTS = {
    "start_balance": 1_000.0,    # virtual rupees; existing accounts keep their starting capital
    "slippage_bps": 2.0,        # illustrative adverse price movement per fill; 1 bp = 0.01%
    "usdinr": 92.5,              # rupees per US dollar, for the rupee amounts
    "gold": "GOLDPETAL",         # the MCX contract XAUUSD trades as
    "auto": False,               # follow the Final Prediction
    "edge": 0.08,                # auto trades a call at least this far from 0.5 (0.58 / 0.42)
    "lots": 1,                   # lots per auto trade
    "max_lots": 2,               # most open lots per pair, manual and auto together
    "day_loss_pct": 2.0,         # stop for the day after losing this % of the day's starting equity
    "stop_days": 2.0,            # stop loss this many typical days' moves away (0 = none)
    "target_days": 0.0,          # target this many typical days' moves away (0 = none)
    "risk_pct": 1.0,             # most % of equity one trade may lose at its stop loss (0 = fixed lots)
    "corr_limit": 0.7,           # pairs this correlated share one risk budget (0 = off)
    "kill": False,               # kill switch
    "paused": False,             # paper-only pause; never used by the broker worker
}
LIMITS = {"start_balance": (1_000, 1e9), "slippage_bps": (0, 100), "usdinr": (50, 200), "edge": (0, 0.45), "lots": (1, 100),
          "max_lots": (1, 100), "day_loss_pct": (0.1, 100), "stop_days": (0, 20), "target_days": (0, 20),
          "risk_pct": (0, 5), "corr_limit": (0, 1)}
WHOLE = {"lots", "max_lots"}

say = logger("paper")  # also appended to <market dir>/logs/paper.log
_lock = threading.RLock()  # one change to the account at a time: the thread, the page's orders


class PaperError(ValueError):
    """An order or setting that can't be taken; the message says why, in words for the page."""


class PriceError(PaperError):
    """No fresh price to trade at right now: worth trying again at the next check."""


# Money

def per_point(contract: str, usdinr: float) -> float:
    """Rupees one lot makes when the pair's price rises by 1.0."""
    c = CONTRACTS[contract]
    if "units" in c:
        return c["units"] * usdinr
    return c["grams"] / OZ * usdinr * (1 + GOLD_DUTY)


def notional(contract: str, price: float, lots: int, usdinr: float) -> float:
    return price * per_point(contract, usdinr) * lots


def half_spread(contract: str, usdinr: float) -> float:
    """Half the bid-ask spread, in the pair's own price."""
    c = CONTRACTS[contract]
    if "spread" in c:
        return c["spread"] / 2
    return c["spread_inr_g"] / 2 * OZ / (usdinr * (1 + GOLD_DUTY))


def execution_offset(contract: str, price: float, usdinr: float, slippage_bps: float) -> float:
    """Adverse spread and slippage in price units; embedded in fills, never deducted twice."""
    return half_spread(contract, usdinr) + price * slippage_bps / 10_000


def round_trip_cost(contract: str, price: float, usdinr: float, slippage_bps: float) -> float:
    offset = execution_offset(contract, price, usdinr, slippage_bps)
    return (order_charges(contract, notional(contract, price + offset, 1, usdinr), True)
            + order_charges(contract, notional(contract, price - offset, 1, usdinr), False)
            + 2 * offset * per_point(contract, usdinr))


def order_charges(contract: str, value: float, buy: bool) -> float:
    """Rupees one order of this value pays: brokerage, exchange, SEBI, GST, and stamp duty on a buy or CTT on a sell."""
    f = FEES[CONTRACTS[contract]["exchange"]]
    brokerage = min(BROKERAGE_CAP, BROKERAGE * value)
    exchange, sebi = f["exchange"] * value, SEBI_FEE * value
    return brokerage + exchange + sebi + GST * (brokerage + exchange + sebi) + value * (f["stamp"] if buy else f["ctt"])


def is_open(exchange: str, at: datetime) -> bool:
    start, end = HOURS[exchange]
    at = at.astimezone(IST)
    return at.weekday() < 5 and start <= at.time() < end


def _utc(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Settings

def settings(app) -> dict:
    row = app.execute("SELECT value FROM meta WHERE key = 'paper'").fetchone()
    stored = json.loads(row[0]) if row else {}
    if "start_balance" not in stored and app.execute("SELECT 1 FROM paper_trades LIMIT 1").fetchone():
        stored["start_balance"] = 100_000.0  # preserve the pre-practice default for an existing ledger
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}


def save_settings(change: dict) -> dict:
    """Check and store a change to the settings; returns them all."""
    with _lock:
        app = connect_app()
        try:
            s = settings(app)
            for key, value in change.items():
                if key not in DEFAULTS or key in ("kill", "paused"):
                    continue  # the kill switch has its own call (kill)
                if key == "gold":
                    if value not in GOLD:
                        raise PaperError(f"Gold contract must be one of {', '.join(GOLD)}.")
                    s[key] = value
                elif key == "auto":
                    s[key] = bool(value)
                else:
                    try:
                        v = float(value)
                    except (TypeError, ValueError):
                        raise PaperError(f"{key} must be a number.")
                    lo, hi = LIMITS[key]
                    if not lo <= v <= hi:
                        raise PaperError(f"{key} must be between {lo:g} and {hi:g}.")
                    s[key] = int(v) if key in WHOLE else v
            if s["start_balance"] != settings(app)["start_balance"]:
                if app.execute("SELECT 1 FROM paper_trades LIMIT 1").fetchone():
                    raise PaperError("Starting capital is fixed once a paper trade exists. Reset the paper account first.")
                with app:
                    app.execute("DELETE FROM paper_days")  # no trades: remove old empty-account baselines
            _store(app, s)
            return s
        finally:
            app.close()


def _store(app, s: dict) -> None:
    with app:
        app.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('paper', ?)", (json.dumps(s),))


def contract_for(symbol: str, s: dict) -> str:
    return s["gold"] if symbol == "XAUUSD" else symbol


# Prices

def _latest(app, symbol: str) -> tuple[int, float] | None:
    """(time ms, price) of the pair's latest 15-minute candle."""
    return app.execute("SELECT ts, close FROM candles WHERE symbol = ? AND interval = '15m' ORDER BY ts DESC LIMIT 1",
                       (symbol,)).fetchone()


def _price(app, symbol: str, now: datetime) -> float:
    """The pair's price now, refusing a stale one."""
    row = _latest(app, symbol)
    if row is None:
        raise PriceError(f"No price for {symbol} yet: open its chart once, or wait for the next check.")
    age = now.timestamp() - row[0] / 1000
    if not isinstance(row[1], (int, float)) or not math.isfinite(row[1]) or row[1] <= 0:
        raise PriceError(f"No valid price for {symbol}.")
    if age < -60:
        raise PriceError(f"{symbol}'s price is dated in the future: not traded at.")
    if age > FRESH:
        raise PriceError(f"{symbol}'s last price is {age / 60:,.0f} minutes old (MetaTrader 5 off, or the market closed): "
                         "not traded at.")
    return row[1]


def _moves(app) -> dict[str, float]:
    """Each pair's average daily move over the last MOVE_DAYS final days (0.01 = 1%)."""
    now = datetime.now(IST)
    out = {}
    for symbol, days in closes(app).items():
        series = [c for d, c in sorted(days.items()) if final_day(d, now)][-(MOVE_DAYS + 1):]
        moves = [abs(b / a - 1) for a, b in zip(series, series[1:]) if a]
        if moves:
            out[symbol] = sum(moves) / len(moves)
    return out


def _correlations(app) -> dict[frozenset, float]:
    """The correlation of each two pairs' daily changes over the last CORR_DAYS final days, keyed by the pair of
    symbols."""
    now = datetime.now(IST)
    changes = {}
    for symbol, days in closes(app).items():
        series = [(d, c) for d, c in sorted(days.items()) if final_day(d, now)][-(CORR_DAYS + 1):]
        changes[symbol] = {d: b / a - 1 for (_, a), (d, b) in zip(series, series[1:]) if a}
    out = {}
    for a, b in combinations(sorted(changes), 2):
        common = sorted(set(changes[a]) & set(changes[b]))
        if len(common) >= 20:
            r = np.corrcoef([changes[a][d] for d in common], [changes[b][d] for d in common])[0, 1]
            if np.isfinite(r):
                out[frozenset((a, b))] = float(r)
    return out


def _at_stop(t: dict) -> float:
    """Rupees an open trade loses if its stop loss is hit (0 without a stop)."""
    if t["stop_price"] is None:
        return 0.0
    return _stop_risk(t["contract"], t["open_price"], t["stop_price"], t["side"],
                      t["usdinr"], t["slippage_bps"]) * t["lots"]


def _stop_risk(contract: str, fill: float, stop: float, side: int, usdinr: float, slippage: float) -> float:
    exit_fill = stop - side * execution_offset(contract, stop, usdinr, slippage)
    return (max(0, (fill - exit_fill) * side) * per_point(contract, usdinr)
            + order_charges(contract, notional(contract, fill, 1, usdinr), side == 1)
            + order_charges(contract, notional(contract, exit_fill, 1, usdinr), side == -1))


def _risk_room(app, s: dict, symbol: str, side: int, contract: str, fill: float, stop: float | None) -> tuple[int | None, str]:
    """How many lots of a new trade the risk rules allow, and why not more. (None, "") when they don't apply: no
    stop loss, or risk_pct 0. Trades already open the same way on the same pair use up the trade's budget; those on
    a pair correlated at least corr_limit (a sell counts as the same way on a negatively correlated pair) share
    SHARED_RISK budgets with it."""
    if not s["risk_pct"] or stop is None:
        return None, ""
    per_lot = _stop_risk(contract, fill, stop, side, s["usdinr"], s["slippage_bps"])
    if per_lot <= 0:
        return None, ""
    budget = account(app, s)["equity"] * s["risk_pct"] / 100
    trades = _open_trades(app)
    same = sum(_at_stop(t) for t in trades if t["symbol"] == symbol and t["side"] == side)
    room = budget - same
    why = (f"1 lot loses ₹{per_lot:,.0f} at the stop loss; {s['risk_pct']:g}% of equity is ₹{budget:,.0f}"
           + (f", ₹{same:,.0f} of it already at risk on {symbol}." if same else "."))
    if s["corr_limit"]:
        corr = _correlations(app)
        together, names = 0.0, set()
        for t in trades:
            r = corr.get(frozenset((symbol, t["symbol"])))
            if t["symbol"] != symbol and r is not None and abs(r) >= s["corr_limit"] and t["side"] == side * np.sign(r):
                together += _at_stop(t)
                names.add(f"{t['symbol']} ({r:+.2f})")
        if names and SHARED_RISK * budget - same - together < room:
            room = SHARED_RISK * budget - same - together
            why = (f"{symbol} moves with {', '.join(sorted(names))}: trades the same way share one risk budget of "
                   f"₹{SHARED_RISK * budget:,.0f}, and ₹{same + together:,.0f} of it is already at risk.")
    return max(0, int(room // per_lot)), why


# The account

def _open_trades(app) -> list[dict]:
    cols = ("id", "symbol", "contract", "side", "lots", "mode", "call_day", "prob_up", "usdinr", "opened_at",
            "open_price", "open_charges", "stop_price", "target_price", "checked_ts", "slippage_bps", "open_impact")
    return [dict(zip(cols, r)) for r in app.execute(
        f"SELECT {', '.join(cols)} FROM paper_trades WHERE closed_at IS NULL ORDER BY id")]


def _gross(t: dict, price: float) -> float:
    return (price - t["open_price"]) * t["side"] * per_point(t["contract"], t["usdinr"]) * t["lots"]


def account(app, s: dict | None = None) -> dict:
    """Balance (start, plus closed trades' results, less open trades' charges paid), equity (plus open trades at
    today's price), margin blocked and margin free, in rupees."""
    s = s or settings(app)
    realized = app.execute("SELECT COALESCE(SUM(pnl), 0) FROM paper_trades WHERE closed_at IS NOT NULL").fetchone()[0]
    balance, unrealized, margin = s["start_balance"] + realized, 0.0, 0.0
    for t in _open_trades(app):
        row = _latest(app, t["symbol"])
        mark = row[1] if row else t["open_price"]
        balance -= t["open_charges"]
        unrealized += _gross(t, mark)
        margin += notional(t["contract"], mark, t["lots"], t["usdinr"]) * CONTRACTS[t["contract"]]["margin"]
    equity = balance + unrealized
    return {"balance": balance, "unrealized": unrealized, "equity": equity, "margin": margin, "free": equity - margin,
            "realized": realized}


def _today(app, now: datetime, equity: float | None = None) -> dict:
    """Today's row (IST date), made with the equity now when it's the day's first look."""
    day = now.astimezone(IST).date().isoformat()
    row = app.execute("SELECT start_equity, acted, stopped FROM paper_days WHERE day = ?", (day,)).fetchone()
    if row is not None and not app.execute("SELECT 1 FROM paper_trades LIMIT 1").fetchone():
        # Older untouched accounts may have a day baseline from the former Rs 100,000 default.
        start = equity if equity is not None else account(app)["equity"]
        if row[0] != start:
            with app:
                app.execute("UPDATE paper_days SET start_equity=?, stopped=NULL WHERE day=?", (start, day))
            row = (start, row[1], None)
    if row is None:
        start = equity if equity is not None else account(app)["equity"]
        with app:
            app.execute("INSERT OR IGNORE INTO paper_days (day, start_equity) VALUES (?, ?)", (day, start))
        row = (start, 0, None)
    return {"day": day, "start_equity": row[0], "acted": bool(row[1]), "stopped": row[2]}


def _entry_plan(app, s: dict, symbol: str, side: int, lots: int | None, now: datetime) -> dict:
    """Validate a proposed paper entry without placing it. Used by the UI and order path."""
    if symbol not in TICKERS:
        raise PaperError(f"{symbol} isn't traded: only {', '.join(TICKERS)}.")
    if side not in (1, -1):
        raise PaperError("side must be buy or sell.")
    if lots is not None and (not isinstance(lots, int) or lots < 1):
        raise PaperError("lots must be a whole number, 1 or more.")
    if s["kill"]:
        raise PaperError("The kill switch is on: no new trade until you turn it off.")
    if s["paused"]:
        raise PaperError("Paper trading is paused: no new virtual trade.")
    today = _today(app, now)
    if today["stopped"]:
        raise PaperError(f"Stopped for today: {today['stopped']}")
    equity = account(app, s)["equity"]
    if today["start_equity"] > 0 and today["start_equity"] - equity >= today["start_equity"] * s["day_loss_pct"] / 100:
        raise PaperError("Daily virtual loss limit reached: no new paper trade today.")
    contract = contract_for(symbol, s)
    exchange = CONTRACTS[contract]["exchange"]
    if not is_open(exchange, now):
        start, end = HOURS[exchange]
        raise PaperError(f"{exchange} is closed now: it trades {start:%H:%M}-{end:%H:%M} IST on weekdays.")
    trades = [t for t in _open_trades(app) if t["symbol"] == symbol]
    if any(t["side"] != side for t in trades):
        raise PaperError(f"{symbol} has an open {'sell' if side == 1 else 'buy'}: close it first.")
    held = sum(t["lots"] for t in trades)
    if held + (lots or 1) > s["max_lots"]:
        raise PaperError(f"At most {s['max_lots']} open lots per pair (Settings).")
    usdinr = s["usdinr"]
    price = _price(app, symbol, now)
    offset = execution_offset(contract, price, usdinr, s["slippage_bps"])
    fill = price + side * offset
    move = _moves(app).get(symbol)
    stop = fill * (1 - side * s["stop_days"] * move) if move and s["stop_days"] else None
    target = fill * (1 + side * s["target_days"] * move) if move and s["target_days"] else None
    if s["risk_pct"] and stop is None:
        raise PaperError("Not enough price history for a stop and risk estimate: no paper trade.")
    if (stop is not None and stop <= 0) or (target is not None and target <= 0):
        raise PaperError("The configured stop or target is not a valid positive price.")
    allowed, why = _risk_room(app, s, symbol, side, contract, fill, stop)
    free = account(app, s)["free"]
    one_value = notional(contract, fill, 1, usdinr)
    one_need = one_value * CONTRACTS[contract]["margin"] + order_charges(contract, one_value, side == 1)
    if lots is None:
        lots = min(s["lots"] if allowed is None else allowed, s["max_lots"] - held,
                   max(0, int(free // one_need)))
        if lots < 1:
            if free < one_need:
                raise PaperError(f"One lot needs about Rs {one_need:,.2f}; only Rs {free:,.2f} virtual margin is free.")
            raise PaperError(f"Risk rule: {why}")
    elif allowed is not None and lots > allowed:
        raise PaperError(f"Risk rule: {why} At most {allowed} lot{'' if allowed == 1 else 's'} now.")
    value = notional(contract, fill, lots, usdinr)
    charges = order_charges(contract, value, buy=side == 1)
    need = value * CONTRACTS[contract]["margin"] + charges
    if free < need:
        raise PaperError(f"Not enough free margin: this trade blocks ₹{need:,.0f}, ₹{free:,.0f} is free.")
    return {"contract": contract, "lots": lots, "fill": fill, "stop": stop, "target": target,
            "value": value, "charges": charges, "impact": offset * per_point(contract, usdinr) * lots}


def _open(app, s: dict, symbol: str, side: int, lots: int | None, mode: str, now: datetime,
          call: tuple[str, float] | None = None) -> int:
    plan = _entry_plan(app, s, symbol, side, lots, now)
    contract, lots, fill = plan["contract"], plan["lots"], plan["fill"]
    charges, value = plan["charges"], plan["value"]
    with app:
        # Freeze the initial capital before the first row; legacy accounts retain their own capital.
        app.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('paper', ?)", (json.dumps(s),))
        cur = app.execute(
            "INSERT INTO paper_trades (symbol, contract, side, lots, mode, call_day, prob_up, usdinr, opened_at, "
            "open_price, open_charges, stop_price, target_price, checked_ts, slippage_bps, open_impact) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (symbol, contract, side, lots, mode, call and call[0], call and call[1], s["usdinr"], _utc(now), fill, charges,
             plan["stop"], plan["target"], _latest(app, symbol)[0], s["slippage_bps"], plan["impact"]))
    say(f"{mode}: {'bought' if side == 1 else 'sold'} {lots} lot {contract} at {fill:.5g} "
        f"(Rs {value:,.0f}, charges Rs {charges:,.2f})")
    return cur.lastrowid


def _close(app, t: dict, reason: str, at: datetime, price: float) -> float:
    """Close a trade at a price (before the spread); returns its result in rupees."""
    offset = execution_offset(t["contract"], price, t["usdinr"], t["slippage_bps"])
    fill = price - t["side"] * offset
    value = notional(t["contract"], fill, t["lots"], t["usdinr"])
    charges = order_charges(t["contract"], value, buy=t["side"] == -1)
    pnl = _gross(t, fill) - t["open_charges"] - charges
    with app:
        app.execute("UPDATE paper_trades SET closed_at = ?, close_price = ?, close_charges = ?, reason = ?, pnl = ?, "
                    "close_impact = ? WHERE id = ? AND closed_at IS NULL",
                    (_utc(at), fill, charges, reason, pnl, offset * per_point(t["contract"], t["usdinr"]) * t["lots"], t["id"]))
    say(f"closed #{t['id']} {t['contract']} ({reason}) at {fill:.5g}: Rs {pnl:+,.2f}")
    return pnl


def _close_now(app, t: dict, reason: str, now: datetime) -> bool:
    """Close at the price now if the trade's exchange is open and the price fresh; False when it has to wait."""
    if not is_open(CONTRACTS[t["contract"]]["exchange"], now):
        return False
    try:
        price = _price(app, t["symbol"], now)
    except PriceError:
        return False
    _close(app, t, reason, now, price)
    return True


# What the page calls

def _refresh(app, symbols) -> None:
    if PREVIEW:
        return  # a preview never downloads
    for symbol in symbols:
        try:
            refresh(app, symbol, "15m", "1d")
        except Exception:
            pass  # MetaTrader 5 not reachable: the price check says so


def place(symbol: str, side: str, lots: int) -> int:
    """A manual order from the page; returns the new trade's id."""
    with _lock:
        app = connect_app()
        try:
            _refresh(app, [symbol] if symbol in TICKERS else [])
            now, s = datetime.now(IST), settings(app)
            mem = connect_memory()
            try:
                row = mem.execute("SELECT prob_up, as_of FROM signals WHERE model='final' AND symbol=? "
                                  "ORDER BY as_of DESC LIMIT 1", (symbol,)).fetchone()
            finally:
                mem.close()
            decision = _setup(app, s, symbol, now, row[0] if row else None,
                              called_day(row[1]) if row else None)
            if not decision["ready"] or decision["side"] != side:
                raise PaperError(decision["reason"] if not decision["ready"] else "Only the current paper setup's direction is allowed.")
            return _open(app, s, symbol, {"buy": 1, "sell": -1}.get(side, 0), lots, "manual", now,
                         (called_day(row[1]), row[0]))
        finally:
            app.close()


def close(trade_id: int) -> float:
    """A manual close from the page; returns the trade's result in rupees."""
    with _lock:
        app = connect_app()
        try:
            t = next((t for t in _open_trades(app) if t["id"] == trade_id), None)
            if t is None:
                raise PaperError("That trade isn't open.")
            now = datetime.now(IST)
            exchange = CONTRACTS[t["contract"]]["exchange"]
            if not is_open(exchange, now):
                start, end = HOURS[exchange]
                raise PaperError(f"{exchange} is closed now: it trades {start:%H:%M}-{end:%H:%M} IST on weekdays.")
            _refresh(app, [t["symbol"]])
            return _close(app, t, "manual", now, _price(app, t["symbol"], now))
        finally:
            app.close()


def kill(on: bool) -> dict:
    """The kill switch: on closes every open trade whose exchange is open (the rest at its next open) and allows no
    new trade until it is turned off."""
    return _set_pause(on, "kill")


def pause(on: bool) -> dict:
    """Pause only virtual entries/exits; leave the broker's global kill flag untouched."""
    return _set_pause(on, "paused")


def _set_pause(on: bool, key: str) -> dict:
    with _lock:
        app = connect_app()
        try:
            s = settings(app)
            s[key] = bool(on)
            _store(app, s)
            say(f"{key} {'on' if on else 'off'}")
            if on:
                now = datetime.now(IST)
                trades = _open_trades(app)
                _refresh(app, {t["symbol"] for t in trades})
                for t in trades:
                    _close_now(app, t, "paper pause" if key == "paused" else "kill switch", now)
            return s
        finally:
            app.close()


def reset() -> None:
    """Start the account again: every paper trade and day is deleted (the settings stay)."""
    with _lock:
        app = connect_app()
        try:
            with app:
                app.execute("DELETE FROM paper_trades")
                app.execute("DELETE FROM paper_days")
            say("account reset")
        finally:
            app.close()


# The background check

def _stops(app, now: datetime) -> None:
    """Close the trades whose stop or target was reached, at that level (or at the open when the price jumped past
    it), counting only the candles while the exchange was open."""
    now_ms = now.timestamp() * 1000
    for t in _open_trades(app):
        exchange = CONTRACTS[t["contract"]]["exchange"]
        if t["stop_price"] is None and t["target_price"] is None:
            continue
        last, hit = t["checked_ts"] or 0, None
        for ts, o, h, l in app.execute("SELECT ts, open, high, low FROM candles WHERE symbol = ? AND interval = '15m' "
                                       "AND ts > ? ORDER BY ts", (t["symbol"], t["checked_ts"] or 0)).fetchall():
            at = datetime.fromtimestamp(ts / 1000, IST)
            if is_open(exchange, at):
                stop, target, side = t["stop_price"], t["target_price"], t["side"]
                if stop is not None and (l <= stop if side == 1 else h >= stop):
                    hit = ("stop loss", min(stop, o) if side == 1 else max(stop, o), at)
                elif target is not None and (h >= target if side == 1 else l <= target):
                    hit = ("target", max(target, o) if side == 1 else min(target, o), at)
                if hit:
                    break
            if ts + 15 * 60_000 <= now_ms:
                last = ts  # a complete candle; the forming one is looked at again next time
        if hit:
            _close(app, t, hit[0], hit[2], hit[1])
        elif last != (t["checked_ts"] or 0):
            with app:
                app.execute("UPDATE paper_trades SET checked_ts = ? WHERE id = ?", (last, t["id"]))


def _prev_weekday(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _auto(app, s: dict, today: dict, now: datetime) -> None:
    """Follow today's Final Prediction once it is fixed (11:00 IST)."""
    if not s["auto"] or s["kill"] or s["paused"] or today["stopped"] or today["acted"] or now.weekday() >= 5 or now.time() < FREEZE_AT:
        return
    as_of = _prev_weekday(now.date()).isoformat()  # the final day today's call uses
    mem = connect_memory()
    try:
        calls = dict(mem.execute("SELECT symbol, prob_up FROM signals WHERE model = 'final' AND as_of = ?", (as_of,)))
    finally:
        mem.close()
    if not calls and now.time() < CALLS_UNTIL:
        return  # the Final Prediction isn't made yet (the server started late): look again at the next check
    acted = True
    for symbol in TICKERS:
        p = calls.get(symbol)
        want = 0 if p is None else 1 if p >= 0.5 + s["edge"] else -1 if p <= 0.5 - s["edge"] else 0
        exchange = CONTRACTS[contract_for(symbol, s)]["exchange"]
        if not is_open(exchange, now):
            acted = False  # e.g. NSE closed before the server started: tried again while the day lasts
            continue
        held = [t for t in _open_trades(app) if t["symbol"] == symbol and t["mode"] == "auto"]
        for t in held:
            if t["side"] != want:
                why = "no call today" if p is None else "call changed" if want else "call too weak"
                if not _close_now(app, t, why, now):
                    acted = False  # no fresh price: tried again at the next check
        if want and not any(t["side"] == want for t in held):
            try:
                decision = _setup(app, s, symbol, now, p, called_day(as_of))
                if not decision["ready"]:
                    if decision["retry"]:
                        acted = False
                    say(f"auto: {symbol} not traded: {decision['reason']}")
                    continue
                _open(app, s, symbol, want, None, "auto", now, (called_day(as_of), p))
            except PriceError:
                acted = False
            except PaperError as e:
                say(f"auto: {symbol} not traded: {e}")
    if acted or now.time() >= CALLS_UNTIL:
        with app:
            app.execute("UPDATE paper_days SET acted = 1 WHERE day = ?", (today["day"],))


def check() -> None:
    """Stops and targets, the kill switch, the daily loss limit and auto mode."""
    with _lock:
        now = datetime.now(IST)
        app = connect_app()
        try:
            s = settings(app)
            acted = app.execute("SELECT acted FROM paper_days WHERE day = ?", (now.date().isoformat(),)).fetchone()
            due = s["auto"] and not (acted and acted[0]) and now.weekday() < 5 and now.time() >= FREEZE_AT
            if (_open_trades(app) or due) and now.weekday() < 5 and time(9, 0) <= now.time() < time(23, 30):
                _refresh(app, TICKERS)  # prices only while an exchange is open and something needs them
            _stops(app, now)
            a = account(app, s)
            today = _today(app, now, a["equity"])
            if s["kill"] or s["paused"]:
                for t in _open_trades(app):
                    _close_now(app, t, "paper pause" if s["paused"] else "kill switch", now)
                return
            lost = today["start_equity"] - a["equity"]
            if not today["stopped"] and today["start_equity"] > 0 and lost >= today["start_equity"] * s["day_loss_pct"] / 100:
                why = (f"daily loss limit: down ₹{lost:,.0f} ({100 * lost / today['start_equity']:.1f}%) today, "
                       f"the limit is {s['day_loss_pct']:g}%")
                with app:
                    app.execute("UPDATE paper_days SET stopped = ? WHERE day = ?", (why, today["day"]))
                today["stopped"] = why
                say(why)
            if today["stopped"]:
                for t in _open_trades(app):
                    _close_now(app, t, "daily loss limit", now)
                return
            _auto(app, s, today, now)
        finally:
            app.close()


# The page

def _month(iso: str) -> str:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(IST).strftime("%Y-%m")


def _trust(app, s: dict, closed: list[dict], first_day: str | None, moves: dict[str, float]) -> dict:
    """The checks the plan sets before real money: each {key, label, ok, value}, plus the numbers behind them."""
    now = datetime.now(IST)
    pnl = [t["pnl"] for t in closed]
    days = (now.date() - date.fromisoformat(first_day)).days if first_day else 0
    months = days / 30.44
    curve, peak, drawdown = s["start_balance"], s["start_balance"], 0.0
    for x in pnl:
        curve += x
        peak = max(peak, curve)
        drawdown = max(drawdown, (peak - curve) / peak if peak > 0 else 0)
    by_month: dict[str, float] = {}
    for t in closed:
        by_month[_month(t["closed_at"])] = by_month.get(_month(t["closed_at"]), 0) + t["pnl"]
    last6 = [by_month[m] for m in sorted(by_month)[-6:]]
    # The Final Prediction's calls since paper trading began, against simple rules on the same days
    mem = connect_memory()
    try:
        scored = mem.execute("SELECT symbol, session, said, move, hit FROM scores WHERE model = 'final' AND hit IS NOT NULL "
                             "AND session >= ?", (first_day or "9999",)).fetchall()
    finally:
        mem.close()
    px = closes(app)
    hits = [h for *_, h in scored]
    right = 100 * sum(hits) / len(hits) if hits else None
    up = 100 * sum(1 for *_, m, _ in scored if m > 0) / len(scored) if scored else None
    same = []
    for symbol, session, _, move, _ in scored:
        days_ = sorted(px.get(symbol, {}))
        i = days_.index(session) if session in days_ else -1
        if i >= 2:
            before = px[symbol][days_[i - 1]] / px[symbol][days_[i - 2]] - 1
            if before:
                same.append((before > 0) == (move > 0))
    simple = max([v for v in (up, None if up is None else 100 - up,
                              100 * sum(same) / len(same) if same else None) if v is not None], default=None)
    per_pair = {}
    for symbol in TICKERS:
        contract = contract_for(symbol, s)
        row = _latest(app, symbol)
        move = moves.get(symbol)
        if not row or not move:
            continue
        value = notional(contract, row[1], 1, s["usdinr"])
        cost = (order_charges(contract, value, True) + order_charges(contract, value, False)) / value \
            + 2 * execution_offset(contract, row[1], s["usdinr"], s["slippage_bps"]) / row[1]
        pair_hits = [h for sym, *_, h in scored if sym == symbol]
        per_pair[symbol] = {"contract": contract, "break_even": 50 + 100 * cost / (2 * move), "cost_pct": 100 * cost,
                            "move_pct": 100 * move, "right": 100 * sum(pair_hits) / len(pair_hits) if pair_hits else None,
                            "calls": len(pair_hits)}
    traded = {t["symbol"] for t in closed}
    beats_even = [v for sym, v in per_pair.items() if sym in traded]
    ruin = _ruin(pnl, s["start_balance"] + sum(pnl))

    def pair_line(symbol: str, v: dict) -> str:
        got = "–" if v["right"] is None else f"{v['right']:.1f}%"
        return f"{symbol} {got} vs {v['break_even']:.1f}%"

    checks = [
        {"key": "time", "label": "6 months and 300+ paper trades", "ok": months >= 6 and len(closed) >= 300,
         "value": f"{months:.1f} months, {len(closed)} trades"},
        {"key": "profit", "label": "Profit after charges, and 4 of the last 6 months positive",
         "ok": sum(pnl) > 0 and len(last6) >= 6 and sum(1 for m in last6 if m > 0) >= 4,
         "value": f"₹{sum(pnl):+,.0f}; {sum(1 for m in last6 if m > 0)} of the last {len(last6)} months positive"},
        {"key": "break_even", "label": "Hit rate above each traded pair's break-even",
         "ok": bool(beats_even) and all(v["right"] is not None and v["right"] > v["break_even"] for v in beats_even),
         "value": ", ".join(pair_line(sym, v) for sym, v in per_pair.items() if sym in traded) or "no trades yet"},
        {"key": "drawdown", "label": "Largest fall from the peak under 10%", "ok": bool(closed) and drawdown < 0.10,
         "value": f"{100 * drawdown:.1f}%"},
        {"key": "ruin", "label": f"Chance of a {100 * RUIN_FALL:.0f}% fall in the next {RUIN_TRADES} trades under 5% "
                                 "(Monte Carlo)",
         "ok": ruin is not None and ruin < 5,
         "value": f"needs {RUIN_MIN} closed trades" if ruin is None else f"{ruin:.1f}%"},
        {"key": "simple", "label": 'Better than "always buy", "always sell" and "same as yesterday"',
         "ok": right is not None and simple is not None and right > simple,
         "value": "no scored calls yet" if right is None else f"{right:.1f}% vs {simple:.1f}%"},
    ]
    return {"checks": checks, "passed": all(c["ok"] for c in checks), "months": months, "drawdown_pct": 100 * drawdown,
            "final_right": right, "simple_best": simple, "pairs": per_pair, "months_pnl": by_month, "ruin_pct": ruin}


def _ruin(pnl: list[float], equity: float) -> float | None:
    """Monte Carlo: the closed trades' results drawn at random (with replacement) RUIN_PATHS times into the next
    RUIN_TRADES trades from today's equity; the % of those paths that fall RUIN_FALL or more from a peak. None
    before RUIN_MIN closed trades: too few to say."""
    if len(pnl) < RUIN_MIN or equity <= 0:
        return None
    draws = np.random.default_rng(7).choice(np.asarray(pnl, dtype=float), size=(RUIN_PATHS, RUIN_TRADES))
    curve = equity + np.cumsum(draws, axis=1)
    peak = np.maximum(np.maximum.accumulate(curve, axis=1), equity)
    fall = ((peak - curve) / peak).max(axis=1)
    return float(100 * np.mean(fall >= RUIN_FALL))


def _closed(app) -> list[dict]:
    cols = ("id", "symbol", "contract", "side", "lots", "mode", "call_day", "prob_up", "opened_at", "open_price",
            "closed_at", "close_price", "open_charges", "close_charges", "reason", "pnl", "open_impact", "close_impact")
    return [dict(zip(cols, r)) for r in app.execute(
        f"SELECT {', '.join(cols)} FROM paper_trades WHERE closed_at IS NOT NULL ORDER BY closed_at, id")]


def _setup(app, s: dict, symbol: str, now: datetime, probability: float | None, call_day: str | None) -> dict:
    """A rule-based paper candidate, never a promised return or a broker instruction."""
    result = {"symbol": symbol, "ready": False, "side": None, "lots": 0, "reason": "", "round_trip_cost": None,
              "retry": False}
    try:
        if symbol not in TICKERS:
            raise PaperError("Unsupported paper symbol.")
        contract = contract_for(symbol, s)
        if s["kill"] or s["paused"]:
            raise PaperError("Paper trading is paused.")
        if not is_open(CONTRACTS[contract]["exchange"], now):
            raise PaperError("The market is closed. No new practice trade is available right now.")
        price = _price(app, symbol, now)
        cost = round_trip_cost(contract, price, s["usdinr"], s["slippage_bps"])
        result["round_trip_cost"] = cost
        if now.astimezone(IST).time() < FREEZE_AT:
            raise PaperError(f"Wait for today's final signal at {FREEZE_AT:%H:%M} IST.")
        if call_day != now.astimezone(IST).date().isoformat() or probability is None or not math.isfinite(probability):
            raise PaperError("No current final signal. Wait for the next market check.")
        if not 0 <= probability <= 1 or abs(probability - 0.5) < s["edge"] or probability == 0.5:
            raise PaperError("Signal too weak for the configured threshold. No practice trade right now.")
        side = 1 if probability > 0.5 else -1
        result["side"] = "buy" if side == 1 else "sell"
        move = _moves(app).get(symbol)
        if not move or not math.isfinite(move) or move <= 0:
            raise PaperError("Not enough history to compare movement with estimated costs.")
        if notional(contract, price, 1, s["usdinr"]) * move <= cost:
            raise PaperError("Typical movement does not cover estimated round-trip costs.")
        if any(t["symbol"] == symbol for t in _open_trades(app)):
            raise PaperError("A paper position is already open; manage it before adding another.")
        plan = _entry_plan(app, s, symbol, side, None, now)
        result.update(ready=True, lots=plan["lots"], reason="Passes the current paper rules; profit is uncertain.")
    except PaperError as exc:
        result["reason"] = str(exc)
        result["retry"] = isinstance(exc, PriceError)
    return result


def _performance(closed: list[dict], start: float, observed_days: list[str]) -> dict:
    """Net closed-trade results by IST closing day. Open/unrealized P&L is excluded."""
    days = {day: {"day": day, "trades": 0, "net": 0.0, "charges": 0.0} for day in observed_days}
    strategies = {}
    curve, peak, drawdown, drawdown_pct = start, start, 0.0, 0.0
    points = []
    for trade in closed:
        day = datetime.fromisoformat(trade["closed_at"].replace("Z", "+00:00")).astimezone(IST).date().isoformat()
        daily = days.setdefault(day, {"day": day, "trades": 0, "net": 0.0, "charges": 0.0})
        mode = strategies.setdefault(trade["mode"], {"mode": trade["mode"], "trades": 0, "wins": 0, "net": 0.0})
        daily["trades"] += 1
        daily["net"] += trade["pnl"]
        daily["charges"] += trade["open_charges"] + trade["close_charges"]
        mode["trades"] += 1
        mode["wins"] += int(trade["pnl"] > 0)
        mode["net"] += trade["pnl"]
        curve += trade["pnl"]
        peak = max(peak, curve)
        drawdown = max(drawdown, peak - curve)
        drawdown_pct = max(drawdown_pct, 100 * (peak - curve) / peak if peak > 0 else 0)
        points.append({"at": trade["closed_at"], "equity": curve})
    known = [t for t in closed if t["open_impact"] is not None and t["close_impact"] is not None]
    return {"days": sorted(days.values(), key=lambda d: d["day"], reverse=True),
            "strategies": list(strategies.values()), "losing_days": sum(d["net"] < -0.005 for d in days.values()),
            "worst_day": min(0.0, min((d["net"] for d in days.values()), default=0.0)),
            "worst_trade": min(0.0, min((t["pnl"] for t in closed), default=0.0)),
            "max_drawdown": drawdown, "max_drawdown_pct": drawdown_pct,
            "execution_impact": sum(t["open_impact"] + t["close_impact"] for t in known),
            "impact_trades": len(known), "curve": points}


def _first_day(app) -> str | None:
    first = app.execute("SELECT MIN(opened_at) FROM paper_trades").fetchone()[0]
    return first and datetime.fromisoformat(first.replace("Z", "+00:00")).astimezone(IST).date().isoformat()


def trust_passed(app) -> bool:
    """Whether every check of the trust check passes: the gate for live orders at a broker (app/broker.py)."""
    return _trust(app, settings(app), _closed(app), _first_day(app), _moves(app))["passed"]


def view() -> dict:
    """For the website: the account, each pair's price, call and position, the trades, the trust check."""
    with _lock:
        now = datetime.now(IST)
        app = connect_app()
        try:
            s = settings(app)
            a = account(app, s)
            today = _today(app, now, a["equity"])
            moves = _moves(app)
            mem = connect_memory()
            try:
                as_of = _prev_weekday(now.date()).isoformat() if now.weekday() < 5 else None
                calls = {sym: (p, a_) for sym, p, a_ in mem.execute(
                    "SELECT symbol, prob_up, as_of FROM signals s WHERE model = 'final' AND as_of = "
                    "(SELECT MAX(as_of) FROM signals WHERE model = 'final' AND symbol = s.symbol)")}
            finally:
                mem.close()
            open_trades = _open_trades(app)
            positions = []
            for t in open_trades:
                row = _latest(app, t["symbol"])
                mark = row[1] if row else t["open_price"]
                exit_fill = mark - t["side"] * execution_offset(t["contract"], mark, t["usdinr"], t["slippage_bps"])
                exit_charges = order_charges(t["contract"], notional(t["contract"], exit_fill, t["lots"], t["usdinr"]),
                                             t["side"] == -1)
                positions.append({**t, "side": "buy" if t["side"] == 1 else "sell", "price": mark,
                                  "pnl": _gross(t, mark) - t["open_charges"],
                                  "net_if_closed": _gross(t, exit_fill) - t["open_charges"] - exit_charges,
                                  "price_stale": row is None or now.timestamp() - row[0] / 1000 > FRESH,
                                  "value": notional(t["contract"], mark, t["lots"], t["usdinr"])})
            closed, first_day = _closed(app), _first_day(app)
            budget = a["equity"] * s["risk_pct"] / 100
            pairs = []
            for symbol in TICKERS:
                contract = contract_for(symbol, s)
                row = _latest(app, symbol)
                p, call_as_of = calls.get(symbol, (None, None))
                exchange = CONTRACTS[contract]["exchange"]
                move = moves.get(symbol)
                # Rupees one lot loses at the stop loss, and the lots the risk rule allows before correlation
                lot_risk = row[1] * s["stop_days"] * move * per_point(contract, s["usdinr"]) \
                    if row and move and s["stop_days"] else None
                pairs.append({
                    "symbol": symbol, "contract": contract, "contract_name": CONTRACTS[contract]["name"],
                    "exchange": exchange, "open": is_open(exchange, now),
                    "hours": "{:%H:%M}-{:%H:%M} IST".format(*HOURS[exchange]),
                    "price": row and row[1], "price_age_min": row and round((now.timestamp() - row[0] / 1000) / 60),
                    "call": p, "call_day": call_as_of and called_day(call_as_of), "call_today": call_as_of == as_of,
                    "lot_value": row and notional(contract, row[1], 1, s["usdinr"]),
                    "lot_margin": row and notional(contract, row[1], 1, s["usdinr"]) * CONTRACTS[contract]["margin"],
                    "typical_move_pct": moves.get(symbol) and 100 * moves[symbol],
                    "lots_open": sum(t["lots"] for t in open_trades if t["symbol"] == symbol),
                    "lot_risk": lot_risk,
                    "risk_lots": int(budget // lot_risk) if lot_risk and s["risk_pct"] else None,
                    "setup": _setup(app, s, symbol, now, p, called_day(call_as_of) if call_as_of else None),
                })
            wins = [t for t in closed if t["pnl"] > 0]
            performance = _performance(closed, s["start_balance"],
                                       [r[0] for r in app.execute("SELECT day FROM paper_days")])
            points = performance.pop("curve")
            return {
                "settings": s, "account": a, "today": today, "pairs": pairs, "positions": positions,
                "performance": performance,
                "simulation": {"only": True, "fee_model": "Illustrative discount-broker schedule; not a Kotak contract note",
                               "price_model": "MT5 spot candles mapped to futures; not executable exchange quotes",
                               "slippage_bps": s["slippage_bps"]},
                "trades": [{**t, "side": "buy" if t["side"] == 1 else "sell"} for t in reversed(closed[-200:])],
                "stats": {"trades": len(closed), "wins": len(wins),
                          "win_rate": 100 * len(wins) / len(closed) if closed else None,
                          "net": sum(t["pnl"] for t in closed),
                          "charges": sum(t["open_charges"] + (t["close_charges"] or 0) for t in closed),
                          "since": first_day, "curve": points},
                "trust": _trust(app, s, closed, first_day, moves),
                "correlations": {"/".join(sorted(k)): round(r, 2) for k, r in _correlations(app).items()},
                "contracts": {k: v["name"] for k, v in CONTRACTS.items()},
                "gold_contracts": GOLD,
                "auto_at": f"{FREEZE_AT:%H:%M}",
            }
        finally:
            app.close()


def run() -> None:
    from . import broker  # it reads this module
    while True:
        try:
            check()
        except Exception as e:  # the disk, a DB lock…: try again at the next check
            say(f"check failed — {type(e).__name__}: {e}")
        try:
            broker.check()  # the same limits and auto mode at the broker, when OpenAlgo is connected
        except Exception as e:
            say(f"broker check failed — {type(e).__name__}: {e}")
        nap(EVERY)


def start() -> None:
    threading.Thread(target=run, daemon=True, name="paper").start()


if __name__ == "__main__":
    v = view()
    print(json.dumps({"account": v["account"], "positions": len(v["positions"]), "trades": v["stats"]["trades"]}, indent=1))
