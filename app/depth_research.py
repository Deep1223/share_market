"""Order-book features and the predeclared, delayed test for MCX gold depth snapshots.

Flow agreed with the user (2026-11-28): collect now; test only after 20 trading days (preliminary) and decide at 40
(about 8 weeks); fast orders stay locked unless the final test proves an edge after costs. Everything is computed from
the project's tick files (tick_store); reports are files too.

Primary test, fixed before any data exists: for each contract and horizon (5, 15, 60 minutes), a walk-forward ridge
logistic model on the six features below, refitted each day on all earlier days and scored on the next day only.
Trades are taken when its probability is >= 55% or <= 45%. Bonferroni over 3 contracts x 3 horizons.
"""
import json
import math
import os
import re
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import tick_store
from .days import IST

MIN_DAYS, FULL_DAYS = 20, 40
MIN_MINUTES_PER_DAY = 240
FIRST_TRAIN_DAYS = 10
HORIZONS = (5, 15, 60)
TRADE_MARGIN = .05
MIN_TRADES = 300
FEATURES = ["imbalance_top", "imbalance_5", "book_pressure", "flow_1", "flow_5", "move_5"]
GRAMS_PER_QUOTE = {"GOLD": 10, "GOLDM": 10, "GOLDPETAL": 1, "GOLDGUINEA": 8}  # MCX price units
LOT_GRAMS = {"GOLD": 1000, "GOLDM": 100, "GOLDPETAL": 1, "GOLDGUINEA": 8}
SOURCE = "broker_depth_snapshots_not_exchange_tick_by_tick"


def report_path() -> Path:
    return tick_store.directory() / "reports" / "depth-test.json"


def base_of(symbol: str) -> str:
    """GOLDM05DEC26FUT -> GOLDM. Longest known prefix first, so GOLDM and GOLDPETAL are never read as GOLD."""
    text = symbol.upper()
    for base in sorted(GRAMS_PER_QUOTE, key=len, reverse=True):
        if re.fullmatch(base + r"\d{2}[A-Z]{3}\d{2}FUT", text):
            return base
    match = re.match(r"^([A-Z]+?)(\d{2}[A-Z]{3}\d{2})FUT$", text)
    return match.group(1) if match else text


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def levels(data: dict, side: str) -> list[tuple[float, float]]:
    """Depth levels: OpenAlgo's stream (depth.buy / depth.sell), Kotak SFeed (buy / sell) or REST (bids / asks)."""
    other = {"buy": "bids", "sell": "asks"}[side]
    depth = data.get("depth") if isinstance(data.get("depth"), dict) else {}
    rows = depth.get(side) or depth.get(other) or data.get(side) or data.get(other) or []
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        price, quantity = _number(row.get("price")), _number(row.get("quantity", row.get("qty")))
        if price and price > 0 and quantity is not None and quantity >= 0:
            result.append((price, quantity))
    return result


def snapshot(row: dict) -> dict | None:
    data = row.get("d") or {}
    bids, asks = levels(data, "buy"), levels(data, "sell")
    if not bids or not asks or bids[0][0] >= asks[0][0]:
        return None
    bid, ask = bids[0][0], asks[0][0]
    top = bids[0][1] + asks[0][1]
    five_bid, five_ask = sum(q for _, q in bids[:5]), sum(q for _, q in asks[:5])
    total_buy = _number(data.get("total_buy_quantity") or data.get("totalbuyqty"))
    total_sell = _number(data.get("total_sell_quantity") or data.get("totalsellqty"))
    pressure = np.nan
    if total_buy is not None and total_sell is not None and total_buy + total_sell > 0:
        pressure = (total_buy - total_sell) / (total_buy + total_sell)
    return {"r": int(row["r"]), "bid": bid, "ask": ask, "mid": (bid + ask) / 2,
            "ltp": _number(data.get("ltp", data.get("last_traded_price"))),
            "volume": _number(data.get("volume", data.get("volume_traded_today"))),
            "imbalance_top": (bids[0][1] - asks[0][1]) / top if top > 0 else 0.,
            "imbalance_5": (five_bid - five_ask) / (five_bid + five_ask) if five_bid + five_ask > 0 else 0.,
            "book_pressure": pressure,
            "oi": _number(data.get("oi", data.get("open_interest")))}


def minute_bars(rows) -> pd.DataFrame:
    """One row per IST minute: closing mid/spread, mean book imbalance and signed traded volume (tick rule)."""
    snaps = [s for s in (snapshot(r) for r in rows) if s]
    if not snaps:
        return pd.DataFrame()
    frame = pd.DataFrame(snaps).sort_values("r")
    frame["minute"] = pd.to_datetime(frame.r, unit="ms", utc=True).dt.tz_convert(IST).dt.floor("min")
    frame["date"] = frame.minute.dt.strftime("%Y-%m-%d")
    # Day volume is cumulative: the traded quantity between snapshots, signed by where it printed vs the prior mid.
    traded = frame.groupby("date").volume.diff()
    prior_mid = frame.groupby("date").mid.shift()
    side = np.sign(frame.ltp - prior_mid).fillna(0)
    frame["signed"] = (side * traded.where(traded > 0, 0)).fillna(0)
    frame["traded"] = traded.where(traded > 0, 0).fillna(0)
    bars = frame.groupby("minute").agg(date=("date", "last"), mid=("mid", "last"), bid=("bid", "last"),
                                       ask=("ask", "last"), imbalance_top=("imbalance_top", "mean"),
                                       imbalance_5=("imbalance_5", "mean"), book_pressure=("book_pressure", "last"),
                                       signed=("signed", "sum"), traded=("traded", "sum"), snapshots=("r", "size"))
    bars["spread_bps"] = (bars.ask / bars.bid - 1) * 10000
    return bars


def features(bars: pd.DataFrame) -> pd.DataFrame:
    """Point-in-time: every value uses only that minute and earlier minutes of the same day."""
    out = bars.copy()
    by_day = out.groupby("date")
    out["flow_1"] = (out.signed / out.traded.replace(0, np.nan)).fillna(0)
    signed5 = by_day.signed.transform(lambda s: s.rolling(5, min_periods=1).sum())
    traded5 = by_day.traded.transform(lambda s: s.rolling(5, min_periods=1).sum())
    out["flow_5"] = (signed5 / traded5.replace(0, np.nan)).fillna(0)
    out["move_5"] = (out.mid / by_day.mid.shift(5) - 1) * 10000
    out["book_pressure"] = pd.to_numeric(out.book_pressure, errors="coerce").fillna(0)
    out[FEATURES] = out[FEATURES].astype(float)
    return out


def labels(frame: pd.DataFrame, horizon: int) -> pd.Series:
    """Mid move in bps over exactly `horizon` minutes within the same trading day (NaN if that minute is missing)."""
    target = frame.index + pd.Timedelta(minutes=horizon)
    future_mid = frame.mid.reindex(target).to_numpy(dtype=float)
    future_day = frame.date.reindex(target).to_numpy()
    move = (future_mid / frame.mid.to_numpy(dtype=float) - 1) * 10000
    return pd.Series(np.where(future_day == frame.date.to_numpy(), move, np.nan), index=frame.index)


def _fit_logistic(x: np.ndarray, y: np.ndarray, ridge=1.) -> np.ndarray:
    beta = np.zeros(x.shape[1])
    for _ in range(50):
        p = 1 / (1 + np.exp(-np.clip(x @ beta, -30, 30)))
        gradient = x.T @ (p - y) / len(y) + ridge * beta / len(y)
        hessian = (x.T * (p * (1 - p))) @ x / len(y) + np.eye(x.shape[1]) * ridge / len(y)
        step = np.linalg.solve(hessian, gradient)
        beta -= step
        if np.abs(step).max() < 1e-8:
            break
    return beta


def walk_forward(frame: pd.DataFrame, horizon: int) -> pd.DataFrame:
    rows = frame.assign(move=labels(frame, horizon)).dropna(subset=FEATURES + ["move"])
    rows = rows[rows.move != 0]
    days = sorted(rows.date.unique())
    out = []
    for i, day in enumerate(days):
        if i < FIRST_TRAIN_DAYS:
            continue
        # Training labels must have finished before the test day starts (same-day horizons never cross midnight).
        train, test = rows[rows.date < day], rows[rows.date == day]
        mean, std = train[FEATURES].mean(), train[FEATURES].std().replace(0, 1)
        design = lambda part: np.column_stack([np.ones(len(part)), ((part[FEATURES] - mean) / std).to_numpy()])
        beta = _fit_logistic(design(train), (train.move > 0).to_numpy(float))
        p = 1 / (1 + np.exp(-np.clip(design(test) @ beta, -30, 30)))
        out.append(test[["date", "move", "spread_bps"]].assign(p_up=p))
    return pd.concat(out) if out else pd.DataFrame(columns=["date", "move", "spread_bps", "p_up"])


def fee_bps(base: str, price: float) -> float:
    """Round-trip broker + exchange charges for one lot, in bps of its value (paper.py's Zerodha schedule)."""
    from . import paper
    value = price / GRAMS_PER_QUOTE.get(base, 10) * LOT_GRAMS.get(base, 100)
    if value <= 0:
        return float("nan")
    return (paper.order_charges("GOLDM", value, True) + paper.order_charges("GOLDM", value, False)) / value * 10000


def _day_block(values: pd.Series, days: pd.Series, lower_q: float, samples=2000):
    daily = values.groupby(days.to_numpy()).agg(["sum", "count"])
    if len(daily) < 5:
        return None
    rng = np.random.default_rng(1729)
    picks = rng.integers(0, len(daily), size=(samples, len(daily)))
    sums, counts = daily["sum"].to_numpy()[picks].sum(axis=1), daily["count"].to_numpy()[picks].sum(axis=1)
    means = sums / np.maximum(counts, 1)
    return [float(np.quantile(means, lower_q)), float(np.quantile(means, 1 - lower_q))]


def evaluate(predictions: pd.DataFrame, cost: float, lower_q: float) -> dict:
    side = np.where(predictions.p_up >= .5 + TRADE_MARGIN, 1, np.where(predictions.p_up <= .5 - TRADE_MARGIN, -1, 0))
    traded = predictions[side != 0].assign(side=side[side != 0])
    lean_right = (np.where(predictions.p_up >= .5, 1, -1) * predictions.move > 0)
    result = {"n": int(len(predictions)), "days": int(predictions.date.nunique()),
              "lean_accuracy": float(100 * lean_right.mean()) if len(predictions) else None,
              "trades": int(len(traded)), "coverage": float(100 * len(traded) / max(len(predictions), 1)),
              "cost_bps": cost}
    if len(traded):
        right = (traded.side * traded.move > 0).astype(float)
        net = traded.side * traded.move - cost
        halves = np.array_split(np.array(sorted(traded.date.unique())), 2)
        result.update(hit_rate=float(100 * right.mean()), hit_ci=_day_block(right * 100, traded.date, lower_q),
                      net_mean_bps=float(net.mean()), net_ci=_day_block(net, traded.date, lower_q),
                      halves_net_bps=[float(net[traded.date.isin(h)].mean()) for h in halves if len(h)])
    checks = {"enough_trades": result["trades"] >= MIN_TRADES,
              "hit_rate": bool(result.get("hit_ci") and result["hit_ci"][0] > 50),
              "net_after_costs": bool(result.get("net_ci") and result["net_ci"][0] > 0),
              "both_halves": bool(result.get("halves_net_bps")) and all(v > 0 for v in result["halves_net_bps"])}
    result["checks"], result["passed"] = checks, all(checks.values())
    return result


def run(now_ms: int | None = None) -> dict:
    """Rebuild features from every stored day and write the report. Cheap before MIN_DAYS: it only counts days."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    contracts, frames = {}, {}
    for symbol in tick_store.symbols("mcx"):
        bars = minute_bars(tick_store.read("mcx", symbol))
        if bars.empty:
            continue
        base = base_of(symbol)
        frames.setdefault(base, []).append(bars)
    usable_days = set()
    for base, parts in frames.items():
        bars = pd.concat(parts).sort_index()
        bars = bars[~bars.index.duplicated(keep="last")]
        per_day = bars.groupby("date").size()
        good = per_day[per_day >= MIN_MINUTES_PER_DAY].index
        bars = bars[bars.date.isin(good)]
        usable_days.update(good)
        contracts[base] = {"days": int(len(good)), "minutes": int(len(bars)),
                           "median_spread_bps": float(bars.spread_bps.median()) if len(bars) else None,
                           "bars": bars}
    days = max((c["days"] for c in contracts.values()), default=0)
    stage = "collecting" if days < MIN_DAYS else "preliminary" if days < FULL_DAYS else "final"
    report = {"at": now_ms, "stage": stage, "days": days, "minimum_days": MIN_DAYS, "final_days": FULL_DAYS,
              "source": SOURCE, "horizons_min": list(HORIZONS), "trade_rule": f"p_up >= {.5 + TRADE_MARGIN:.2f} or "
              f"<= {.5 - TRADE_MARGIN:.2f}", "contracts": {}, "edge_proven": False}
    if stage != "collecting":
        tests = len(contracts) * len(HORIZONS)
        lower_q = .05 / max(tests, 1)  # one-sided, Bonferroni
        for base, info in contracts.items():
            frame = features(info["bars"])
            cost = (info["median_spread_bps"] or 0) + fee_bps(base, float(frame.mid.median()))
            results = {}
            for horizon in HORIZONS:
                predictions = walk_forward(frame, horizon)
                results[str(horizon)] = evaluate(predictions, cost, lower_q) if len(predictions) else {"n": 0}
            report["contracts"][base] = {k: v for k, v in info.items() if k != "bars"} | {"horizons": results}
        passed = [f"{base} {h} min" for base, c in report["contracts"].items()
                  for h, r in c["horizons"].items() if r.get("passed")]
        report["passed"] = passed
        report["edge_proven"] = stage == "final" and bool(passed)
    else:
        report["contracts"] = {base: {k: v for k, v in info.items() if k != "bars"} for base, info in contracts.items()}
    report["fast_orders"] = gate(report)
    path = report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(report, indent=1, allow_nan=False, default=_json), encoding="utf-8")
    os.replace(temporary, path)
    return report


def _json(value):
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    raise TypeError(type(value).__name__)


def gate(report: dict | None) -> dict:
    if not report:
        return {"allowed": False, "reason": "No test yet: the feed is still collecting"}
    if report.get("stage") == "collecting":
        return {"allowed": False, "reason": f"Collecting: {report.get('days', 0)} of {MIN_DAYS} trading days"}
    if report.get("stage") == "preliminary":
        return {"allowed": False, "reason": f"Preliminary: decision at {FULL_DAYS} trading days"}
    if not report.get("edge_proven"):
        return {"allowed": False, "reason": "Final test found no edge after costs"}
    return {"allowed": True, "reason": "Final test passed: " + ", ".join(report.get("passed", []))}


def read_report() -> dict | None:
    try:
        return json.loads(report_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def maybe_run(now_ms: int | None = None) -> dict | None:
    """Once per IST day, outside collection hours, if any tick file exists."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if not tick_store.symbols("mcx"):
        return None
    previous = read_report()
    today = datetime.fromtimestamp(now_ms / 1000, IST).date()
    if previous and datetime.fromtimestamp(previous["at"] / 1000, IST).date() == today:
        return None
    return run(now_ms)


def view() -> dict:
    from . import mcx_feed
    feed = mcx_feed.read_status()
    report = read_report()
    return {"feed": feed, "storage": tick_store.stats("mcx"), "test": report, "fast_orders": gate(report),
            "plan": {"minimum_days": MIN_DAYS, "final_days": FULL_DAYS, "horizons_min": list(HORIZONS),
                     "source": SOURCE}}
