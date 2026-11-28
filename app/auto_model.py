"""Small chronological models and a cash-funded historical paper replay.

This module has no broker, network, credential, news, or language-model access.
Models are plain JSON. Dates are Indian calendar dates, not the execution host's
local date. Every training label must have matured before the chosen day's start.
"""
from __future__ import annotations

import hashlib
import json
import math
import time as timer
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

import numpy as np
from . import auto_rules, auto_execution

IST = timezone(timedelta(hours=5, minutes=30))
VERSION = "cash-paper-logit-v3"
FEATURE_NAMES = ["return_1", "return_3", "return_10", "trend_5_20", "volatility_20",
                 "range_20", "body", "close_in_range", "volume_ratio_20", "rsi_14"]
STRATEGIES = auto_rules.STRATEGIES
MIN_TRAIN = 200
MIN_VALIDATION = 50
WARMUP = 20


def _finite(value: Any, name: str, low: float | None = None, high: float | None = None) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number.")
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{name} must be a finite number.") from None
    if not math.isfinite(number) or (low is not None and number < low) or (high is not None and number > high):
        raise ValueError(f"{name} is outside its allowed range.")
    return number


def _day(value: str, allow_future: bool = False) -> tuple[int, int]:
    if not isinstance(value, str):
        raise ValueError("Choose a date in YYYY-MM-DD format.")
    try:
        chosen = date.fromisoformat(value)
    except ValueError:
        raise ValueError("Choose a date in YYYY-MM-DD format.") from None
    if chosen.isoformat() != value:
        raise ValueError("Choose a date in YYYY-MM-DD format.")
    if not allow_future and chosen > datetime.now(IST).date():
        raise ValueError("A future date cannot be trained or replayed yet.")
    start = datetime.combine(chosen, time(), IST)
    return int(start.timestamp() * 1000), int((start + timedelta(days=1)).timestamp() * 1000)


def _bars(rows: list[dict], before_ms: int | None = None) -> list[dict]:
    """Validate OHLCV without silently accepting conflicting duplicate candles."""
    by_open: dict[int, dict] = {}
    for raw in rows:
        opened = int(_finite(raw.get("open_ms"), "candle open time", 0))
        closed = int(_finite(raw.get("close_ms"), "candle close time", opened + 1))
        if before_ms is not None and closed > before_ms:
            continue
        row = {"open_ms": opened, "close_ms": closed}
        if "sequence_id" in raw:
            row["sequence_id"] = raw["sequence_id"]
        for field in ("open", "high", "low", "close"):
            row[field] = _finite(raw.get(field), field, 1e-12)
        row["volume"] = _finite(raw.get("volume", 0) or 0, "volume", 0)
        if row["low"] > min(row["open"], row["close"]) or row["high"] < max(row["open"], row["close"]) or row["low"] > row["high"]:
            raise ValueError("A candle's high/low does not contain its open and close.")
        if opened in by_open and by_open[opened] != row:
            raise ValueError("Conflicting duplicate candles cannot be used for a model.")
        by_open[opened] = row
    ordered = sorted(by_open.values(), key=lambda item: item["open_ms"])
    if any(a["close_ms"] > b["open_ms"] for a, b in zip(ordered, ordered[1:])):
        raise ValueError("Overlapping candles cannot be used for a model.")
    return ordered


def features(bars: list[dict]) -> list[dict]:
    """Past/current completed-candle features; callers choose the availability cutoff."""
    rows = _bars(bars)
    result = []
    for index in range(WARMUP, len(rows)):
        row = rows[index]
        if rows[index - WARMUP].get("sequence_id", 0) != row.get("sequence_id", 0):
            continue
        window = rows[index - 19:index + 1]
        prices = np.asarray([r["close"] for r in rows[index - 20:index + 1]], dtype=float)
        returns = np.diff(np.log(prices))
        changes = np.diff(prices[-15:])
        up, down = float(np.maximum(changes, 0).mean()), float(np.maximum(-changes, 0).mean())
        rsi = up / (up + down) if up + down else .5
        avg_volume = float(np.mean([r["volume"] for r in window]))
        width = row["high"] - row["low"]
        volatility = float(np.std(returns))
        x = [float(returns[-1]), float(np.log(prices[-1] / prices[-4])),
             float(np.log(prices[-1] / prices[-11])),
             float(np.mean(prices[-5:]) / np.mean(prices[-20:]) - 1), volatility,
             float(np.mean([(r["high"] - r["low"]) / r["close"] for r in window])),
             row["close"] / row["open"] - 1,
             (row["close"] - row["low"]) / width - .5 if width else 0,
             min(row["volume"] / avg_volume, 10) - 1 if avg_volume else 0,
             rsi - .5]
        result.append({"open_ms": row["open_ms"], "close_ms": row["close_ms"], "x": x,
                       "close": row["close"], "volatility": volatility, "bar_index": index})
    return result


def _sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -35, 35)))


def _fit(x: np.ndarray, y: np.ndarray) -> dict:
    """Ridge-regularized Newton logistic fit; scaler sees the training block only."""
    mean, scale = x.mean(axis=0), x.std(axis=0)
    scale = np.where(scale < 1e-10, 1., scale)
    design = np.column_stack((np.ones(len(x)), np.clip((x - mean) / scale, -8, 8)))
    weights = np.zeros(design.shape[1], dtype=float)
    prior = float((y.sum() + 1) / (len(y) + 2))
    weights[0] = math.log(prior / (1 - prior))
    penalty = np.eye(design.shape[1]) * 5.0
    penalty[0, 0] = 1e-6
    for _ in range(40):
        probability = _sigmoid(design @ weights)
        curvature = np.maximum(probability * (1 - probability), 1e-6)
        gradient = design.T @ (probability - y) + penalty @ weights
        hessian = (design.T * curvature) @ design + penalty
        step = np.linalg.solve(hessian, gradient)
        weights -= np.clip(step, -1, 1)
        if float(np.max(np.abs(step))) < 1e-7:
            break
    return {"mean": mean.tolist(), "scale": scale.tolist(),
            "intercept": float(weights[0]), "coefficients": weights[1:].tolist()}


def _probabilities(model: dict, x) -> np.ndarray:
    coefficients = np.asarray(model["coefficients"], dtype=float)
    mean, scale = np.asarray(model["mean"], dtype=float), np.asarray(model["scale"], dtype=float)
    if any(a.shape != (len(FEATURE_NAMES),) for a in (coefficients, mean, scale)) or not all(np.all(np.isfinite(a)) for a in (coefficients, mean, scale)) or np.any(scale <= 0):
        raise ValueError("Invalid model coefficients or scaling data.")
    intercept = _finite(model["intercept"], "model intercept")
    transformed = np.clip((np.asarray(x, dtype=float) - mean) / scale, -8, 8)
    return _sigmoid(transformed @ coefficients + intercept)


def train(series: dict[str, list[dict]], test_day: str, strategy: str = "intraday", cost_bps: float = 20) -> dict:
    """Train before a chosen IST day; final block remains unused by scaler and fit.

    The label asks if a next-open entry, exited after the configured holding bars
    at another open, exceeded the assumed round-trip cost. The target candle must
    itself have completed before the training cutoff. No selected-day bars train.
    """
    started = timer.perf_counter()
    cutoff, _ = _day(test_day)
    if strategy not in STRATEGIES:
        raise ValueError("Choose a supported strategy.")
    cost_bps = _finite(cost_bps, "round-trip costs", 0, 1000)
    horizon = STRATEGIES[strategy]["holding_bars"]
    samples, data_errors, symbol_rows, intervals = [], [], {}, Counter()
    for symbol, raw in sorted(series.items()):
        try:
            rows = _bars(raw, cutoff - 1)
            intervals.update(r["close_ms"] - r["open_ms"] for r in rows)
            count = 0
            for row in features(rows):
                entry_index = row["bar_index"] + 1
                exit_index = auto_rules.exit_index(rows, entry_index, strategy)
                if exit_index >= len(rows):
                    continue
                entry, exit_ = rows[entry_index], rows[exit_index]
                if rows[row["bar_index"]].get("sequence_id", 0) != exit_.get("sequence_id", 0):
                    continue
                if exit_["close_ms"] >= cutoff or entry["open_ms"] < row["close_ms"]:
                    continue
                if strategy != "swing" and datetime.fromtimestamp(entry["open_ms"] / 1000, IST).date() != datetime.fromtimestamp(exit_["open_ms"] / 1000, IST).date():
                    continue
                gross = exit_["open"] / entry["open"] - 1
                samples.append({"id": str(symbol), "x": row["x"], "at": row["close_ms"],
                                "label_at": exit_["close_ms"], "y": int(gross > cost_bps / 10_000),
                                "net_return": gross - cost_bps / 10_000})
                count += 1
            symbol_rows[str(symbol)] = count
        except (ValueError, TypeError, KeyError) as exc:
            data_errors.append({"id": str(symbol), "reason": str(exc)})
    samples.sort(key=lambda row: (row["at"], row["id"]))
    base = {"version": VERSION, "strategy": strategy, "test_day": test_day, "cutoff_ms": cutoff,
            "feature_names": FEATURE_NAMES, "cost_bps": cost_bps,
            "bar_interval_ms": intervals.most_common(1)[0][0] if intervals else None,
            "threshold": STRATEGIES[strategy]["threshold"], "holding_bars": horizon,
            "rows": len(samples), "symbol_rows": symbol_rows, "symbols": sorted(s for s, n in symbol_rows.items() if n),
            "data_errors": data_errors,
            "historical_ai": "Excluded: current Claude knowledge and later-received news may reveal future outcomes.",
            "universe_note": "Using today's instrument list can omit delisted companies and create survivorship bias.",
            "target": "Long-only next-open return after assumed costs; no forecast of guaranteed profit."}
    if len(samples) < MIN_TRAIN + MIN_VALIDATION:
        return {**base, "status": "insufficient_data", "ready": False, "reason": f"Need at least {MIN_TRAIN} training rows and {MIN_VALIDATION} later validation rows before this date.",
                "duration_ms": round((timer.perf_counter() - started) * 1000)}
    boundary = samples[max(MIN_TRAIN, int(len(samples) * .8))]["at"]
    training = [r for r in samples if r["label_at"] < boundary]
    validation = [r for r in samples if r["at"] >= boundary]
    if len(training) < MIN_TRAIN or len(validation) < MIN_VALIDATION:
        return {**base, "status": "insufficient_data", "ready": False,
                "reason": "Not enough separate chronological training and validation rows after purging overlapping outcomes.",
                "train_rows": len(training), "validation_rows": len(validation),
                "duration_ms": round((timer.perf_counter() - started) * 1000)}
    x = np.asarray([r["x"] for r in training], dtype=float)
    y = np.asarray([r["y"] for r in training], dtype=float)
    if len(np.unique(y)) < 2:
        return {**base, "status": "insufficient_variation", "ready": False,
                "reason": "All training outcomes are the same. There is not enough variation to train a classifier.",
                "train_rows": len(training), "validation_rows": len(validation),
                "duration_ms": round((timer.perf_counter() - started) * 1000)}
    fitted = _fit(x, y)
    p = _probabilities(fitted, [r["x"] for r in validation])
    truth = np.asarray([r["y"] for r in validation])
    selected = p >= base["threshold"]
    accuracy = float(np.mean((p >= .5) == truth))
    baseline_class = int(float(y.mean()) >= .5)
    baseline_accuracy = float(np.mean(truth == baseline_class))
    predicted_returns = [r["net_return"] for r, take in zip(validation, selected) if take]
    independent, occupied_until = [], {}
    for row, take in zip(validation, selected):
        if take and row["at"] > occupied_until.get(row["id"], -1):
            independent.append(row["net_return"])
            occupied_until[row["id"]] = row["label_at"]
    validation_stats = {"rows": len(validation), "accuracy": accuracy,
                        "accuracy_pct": 100 * accuracy, "baseline_accuracy": baseline_accuracy,
                        "baseline_class_from_training": baseline_class,
                        "positive_outcome_rate": float(np.mean(truth)),
                        "brier_score": float(np.mean((p - truth) ** 2)),
                        "selected_samples": int(selected.sum()),
                        "selected_hit_rate": float(np.mean(truth[selected])) if selected.any() else None,
                        "selected_mean_net_return": float(np.mean(predicted_returns)) if predicted_returns else None,
                        "selected_returns_are_independent": False,
                        "nonoverlapping_selected_samples": len(independent),
                        "nonoverlapping_mean_net_return": float(np.mean(independent)) if independent else None,
                        "note": "Overlapping validation outcomes are classifier diagnostics, not an executable portfolio return."}
    digest = hashlib.sha256(json.dumps({"version": VERSION, "strategy": strategy, "cost_bps": cost_bps,
                                        "cutoff": cutoff, "samples": samples}, sort_keys=True,
                                       separators=(",", ":"), allow_nan=False).encode()).hexdigest()[:20]
    entry_eligible = (accuracy > baseline_accuracy and len(independent) >= 30
                      and bool(independent) and float(np.mean(independent)) > 0)
    return {**base, **fitted, "model_id": digest, "status": "ready", "fitted": True, "ready": entry_eligible,
            "reason": "Earlier validation passed the minimum paper-entry evidence checks; results remain experimental." if entry_eligible else "Fitted for testing, but not eligible for automatic entries: require accuracy above the baseline, at least 30 qualifying validation samples and positive average return after estimated costs.",
            "train_rows": len(training), "validation_rows": len(validation),
            "train_last_label_ms": max(r["label_at"] for r in training),
            "validation_start_ms": min(r["at"] for r in validation),
            "last_label_ms": max(r["label_at"] for r in samples),
            "validation": validation_stats, "duration_ms": round((timer.perf_counter() - started) * 1000)}


def predict(model: dict, bars: list[dict], as_of_ms: int) -> dict:
    """Predict only from candles complete at as_of_ms; forming candles are ignored."""
    output = {"ready": False, "probability": None, "score": None, "volatility": None,
              "source_close_ms": None, "side": "wait", "reason": ""}
    try:
        if model.get("status") != "ready" or model.get("version") != VERSION:
            raise ValueError(model.get("reason") or "Train a model first.")
        as_of_ms = int(_finite(as_of_ms, "decision time", 0))
        if as_of_ms < int(model["cutoff_ms"]):
            raise ValueError("This model was trained after the requested decision time.")
        closed = _bars(bars, as_of_ms)
        durations = Counter(r["close_ms"] - r["open_ms"] for r in closed[-100:])
        if not model.get("bar_interval_ms") or not durations or durations.most_common(1)[0][0] != model["bar_interval_ms"]:
            raise ValueError("Candle interval does not match the model's training interval.")
        rows = features(closed)
        if not rows:
            raise ValueError("At least 21 completed candles are needed for a prediction.")
        last = rows[-1]
        probability = float(_probabilities(model, [last["x"]])[0])
        take = probability >= _finite(model.get("threshold", .6), "signal threshold", .5, 1)
        return {"ready": True, "probability": probability, "score": probability,
                "volatility": last["volatility"], "source_close_ms": last["close_ms"],
                "side": "buy" if take else "wait", "signal": "buy" if take else "wait",
                "reason": "Numerical long-only score meets the threshold." if take else "The score is below the entry threshold."}
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        return {**output, "reason": str(exc)}


def allocate(candidates: list[dict], capital: float, available_cash: float, max_positions: int = 4,
             risk_pct: float = 1, allocation_pct: float = 25) -> dict:
    """Choose whole lots, no borrowing, <=80% deployed and <=1% batch stop risk by default.

    price is quoted per unit. price_multiplier converts that quote to INR and
    defaults to one. Foreign-quoted instruments require an explicit conversion.
    cost_bps includes estimated entry/exit fees, spread and slippage together.
    Planned stop losses are estimates, not guaranteed loss caps during price gaps.
    """
    capital = _finite(capital, "capital", 0)
    available_cash = _finite(available_cash, "available cash", 0)
    if isinstance(max_positions, bool) or not isinstance(max_positions, int) or not 1 <= max_positions <= 20:
        raise ValueError("Maximum positions must be between 1 and 20.")
    risk_pct = _finite(risk_pct, "risk percentage", .01, 5)
    allocation_pct = _finite(allocation_pct, "allocation percentage", .1, 100)
    exposure_room = max(0., min(available_cash, capital * .8 - max(0., capital - available_cash)))
    risk_room = capital * risk_pct / 100
    allocations, skipped, usable, seen = [], [], [], set()
    for candidate in candidates:
        identity = str(candidate.get("id", ""))
        try:
            if not identity or identity in seen:
                raise ValueError("Missing or duplicate instrument.")
            seen.add(identity)
            price = _finite(candidate.get("price"), "price", 1e-12)
            if identity.split("|", 1)[0] in ("nse_fo", "bse_fo", "mcx_fo", "cde_fo") and any(candidate.get(k) is None for k in ("lot_size", "price_multiplier")):
                raise ValueError("Verified contract lot size and quote units are required.")
            probability = _finite(candidate.get("probability"), "probability", 0, 1)
            threshold = _finite(candidate.get("threshold", .6), "threshold", .5, 1)
            if probability < threshold or candidate.get("side", "buy") != "buy":
                raise ValueError("The prediction does not qualify for a long entry.")
            volatility = _finite(candidate.get("volatility"), "volatility", 0, 1)
            raw_lot = _finite(candidate.get("lot_size", 1), "lot size", 1, 1e9)
            if raw_lot != int(raw_lot):
                raise ValueError("Lot size must be a whole number.")
            if candidate.get("currency", "INR") != "INR" and "price_multiplier" not in candidate:
                raise ValueError("A verified currency conversion is needed to size this instrument in rupees.")
            multiplier = _finite(candidate.get("price_multiplier", 1), "price multiplier", 1e-12)
            costs = _finite(candidate.get("cost_bps", 20), "round-trip costs", 0, 1000) / 10_000
            stop_pct = max(.005, volatility * 2)
            if stop_pct > .2:
                raise ValueError("Price variability is too high for this paper allocation.")
            usable.append({**candidate, "id": identity, "price": price, "probability": probability,
                           "volatility": volatility, "lot_size": int(raw_lot), "price_multiplier": multiplier,
                           "stop_pct": stop_pct, "cost_rate": costs})
        except (ValueError, TypeError) as exc:
            skipped.append({"id": identity, "reason": str(exc)})
    usable.sort(key=lambda item: (-item["probability"], item["id"]))
    for index, candidate in enumerate(usable):
        if len(allocations) >= max_positions:
            skipped.append({"id": candidate["id"], "reason": "The maximum number of simultaneous positions has been reached."})
            continue
        slots = min(max_positions - len(allocations), len(usable) - index)
        per_risk_budget = risk_room / max(1, slots)
        risk_per_rupee = candidate["stop_pct"] + candidate["cost_rate"]
        unit_value = candidate["price"] * candidate["price_multiplier"]
        max_notional = min(capital * allocation_pct / 100, exposure_room / (1 + candidate["cost_rate"] / 2),
                           per_risk_budget / risk_per_rupee)
        lots = int(max(0, max_notional) // (unit_value * candidate["lot_size"]))
        if lots < 1:
            skipped.append({"id": candidate["id"], "reason": "The smallest whole lot does not fit the available cash and planned loss limits."})
            continue
        quantity = lots * candidate["lot_size"]
        amount = quantity * unit_value
        entry_cost = amount * candidate["cost_rate"] / 2
        planned_risk = amount * risk_per_rupee
        allocations.append({"id": candidate["id"], "side": "buy", "lots": lots, "lot_size": candidate["lot_size"],
                            "quantity": quantity, "price": candidate["price"], "price_multiplier": candidate["price_multiplier"],
                            "amount": amount, "notional": amount, "entry_cost": entry_cost,
                            "cash_required": amount + entry_cost, "estimated_round_trip_cost": amount * candidate["cost_rate"],
                            "cost_bps": candidate["cost_rate"] * 10_000, "planned_stop_risk": planned_risk,
                            "stop_price": candidate["price"] * (1 - candidate["stop_pct"]),
                            "target_price": candidate["price"] * (1 + candidate["stop_pct"] * 2),
                            "probability": candidate["probability"],
                            "reason": "Whole-lot long entry, fully funded from virtual cash; allocation and planned stop-risk limits passed."})
        exposure_room -= amount + entry_cost
        risk_room -= planned_risk
    spent = sum(a["cash_required"] for a in allocations)
    return {"allocations": allocations, "skipped": skipped, "reserve": available_cash - spent,
            "deployed": sum(a["amount"] for a in allocations), "entry_costs": sum(a["entry_cost"] for a in allocations),
            "planned_risk": sum(a["planned_stop_risk"] for a in allocations),
            "note": "No borrowed money. Stops can slip; these planned losses are not guaranteed limits."}


def replay(model: dict, series: dict[str, list[dict]], test_day: str, capital: float = 10_000,
           cost_bps: float = 20, instruments: dict[str, dict] | None = None, execution_profile=None, end_day=None) -> dict:
    """A chronological, long-only portfolio replay of one IST day.

    Signals see completed candles only. Entry is at a later candle's open; normal
    exit is at a later open after holding_bars. Stops are checked using each bar's
    range after that bar finishes, with a loss chosen if both stop and target hit.
    Unfinished trades stay marked open; missing final bars never create exits.
    """
    started = timer.perf_counter()
    day_start, day_end = _day(test_day)
    entry_day_end = day_end
    if end_day is not None:
        _, day_end = _day(end_day)
        if day_end < entry_day_end:
            raise ValueError("Replay end precedes the entry date.")
    capital = _finite(capital, "capital", 1, 1e9)
    cost_bps = _finite(cost_bps, "round-trip costs", 0, 1000)
    if model.get("status") != "ready" or model.get("version") != VERSION:
        return {"status": "blocked", "reason": model.get("reason") or "Train a model first.", "trades": [], "curve": []}
    if int(model.get("cutoff_ms", day_end)) > day_start or int(model.get("last_label_ms", day_end)) >= day_start:
        raise ValueError("This model contains training outcomes from the replay day or later.")
    if abs(float(model.get("cost_bps", cost_bps)) - cost_bps) > 1e-9:
        raise ValueError("Replay costs must match the model's training cost assumption.")
    instruments = instruments or {}
    normalized, feature_by_index, errors = {}, {}, []
    events: dict[int, dict[str, list]] = {}
    for identity, raw in sorted(series.items()):
        try:
            rows = _bars(raw, min(day_end, int(datetime.now(IST).timestamp() * 1000)))
            normalized[identity] = rows
            feature_by_index[identity] = {row["bar_index"]: row for row in features(rows)}
            for index, row in enumerate(rows):
                if day_start <= row["open_ms"] < day_end and row["close_ms"] <= day_end:
                    events.setdefault(row["open_ms"], {"open": [], "close": []})["open"].append((identity, index, row))
                    events.setdefault(row["close_ms"], {"open": [], "close": []})["close"].append((identity, index, row))
        except (ValueError, TypeError, KeyError) as exc:
            errors.append({"id": identity, "reason": str(exc)})
    cash, positions, trades, decisions, curve = capital, {}, [], [], [{"at": day_start, "equity": capital}]
    peak, drawdown, drawdown_pct, day_stopped = capital, 0., 0., False
    threshold = float(model.get("threshold", .6))
    horizon = int(model.get("holding_bars", 1))

    def historical_fill(identity, side, price, quantity, at):
        # Only volume from a previously completed candle can constrain a fill.
        past = [b for b in normalized[identity] if b["close_ms"] <= at]
        return auto_execution.bar_fill(instruments.get(identity, {}), model["strategy"], side,
                                       price, quantity, at, execution_profile, past[-1] if past else None)

    def equity():
        return cash + sum(p["mark"] * p["quantity"] * p["price_multiplier"] for p in positions.values())

    def close_position(identity, price, at, reason):
        nonlocal cash
        position = positions[identity]
        if position.get("last_exit_fill_ms") == at:
            return
        quantity = position["quantity"]
        fill = historical_fill(identity, "sell", price, quantity, at) if execution_profile is not None else None
        if fill and not fill["quantity"]:
            position["pending_exit"] = reason
            return
        sold = fill["quantity"] if fill else quantity
        fraction = sold / quantity
        price = fill["price"] if fill else price
        exit_value = price * sold * position["price_multiplier"]
        exit_cost = fill["fee"] if fill else exit_value * cost_bps / 20_000
        amount, entry_cost = position["amount"] * fraction, position["entry_cost"] * fraction
        pnl = exit_value - amount - entry_cost - exit_cost
        cash += exit_value - exit_cost
        trades.append({**{k: v for k, v in position.items() if k not in ("mark", "exit_index")},
                       "quantity": sold, "amount": amount, "entry_cost": entry_cost,
                       "closed_ms": at, "exit_price": price, "exit_cost": exit_cost,
                       "costs": entry_cost + exit_cost, "pnl": pnl, "reason": reason})
        if sold == quantity:
            positions.pop(identity)
        else:
            position.update(quantity=quantity-sold, amount=position["amount"]-amount,
                            entry_cost=position["entry_cost"]-entry_cost, pending_exit=reason, last_exit_fill_ms=at)

    for at in sorted(events):
        group = events[at]
        for identity, index, row in group["close"]:
            position = positions.get(identity)
            if not position or position["entry_index"] > index:
                continue
            position["mark"] = row["close"]
            if row["low"] <= position["stop_price"]:
                close_position(identity, min(row["open"], position["stop_price"]), at, "stop_loss")
            elif row["high"] >= position["target_price"]:
                close_position(identity, position["target_price"], at, "target")
            elif model["strategy"] != "swing" and datetime.fromtimestamp(at / 1000, IST).time() >= time(15, 20):
                close_position(identity, row["close"], at, "end_of_day")
        for identity, index, row in group["open"]:
            position = positions.get(identity)
            if not position:
                continue
            position["mark"] = row["open"]
            if row["open"] <= position["stop_price"]:
                close_position(identity, row["open"], at, "gap_stop")
            elif row["open"] >= position["target_price"]:
                close_position(identity, row["open"], at, "gap_target")
            elif position.get("pending_exit") or index >= position["exit_index"] or day_stopped:
                close_position(identity, row["open"], at, "holding_period" if not day_stopped else "daily_loss_limit")
        current_equity = equity()
        if current_equity <= capital * .98:
            day_stopped = True
        candidates = []
        for identity, index, row in group["open"]:
            if identity in positions or day_stopped or at >= entry_day_end:
                continue
            if model["strategy"] != "swing" and datetime.fromtimestamp(at / 1000, IST).time() >= time(15):
                continue
            feature = feature_by_index[identity].get(index - 1)
            if not feature or feature["close_ms"] > at:
                continue
            probability = float(_probabilities(model, [feature["x"]])[0])
            if probability < threshold:
                continue
            metadata = instruments.get(identity, {})
            if identity.split("|", 1)[0] in ("nse_fo", "bse_fo", "mcx_fo", "cde_fo") and any(metadata.get(k) is None for k in ("lot_size", "price_multiplier")):
                decisions.append({"at": at, "id": identity, "action": "wait", "reason": "Verified contract lot size and quote units are required."})
                continue
            if metadata.get("tradable") is False:
                decisions.append({"at": at, "id": identity, "action": "wait", "reason": "Instrument metadata marks it unavailable."})
                continue
            candidate = {"id": identity, "price": row["open"], "probability": probability,
                         "threshold": threshold, "volatility": feature["volatility"],
                         "lot_size": metadata.get("lot_size", 1), "currency": metadata.get("currency", "INR"),
                         "cost_bps": cost_bps, "source_close_ms": feature["close_ms"], "entry_index": index}
            if "price_multiplier" in metadata:
                candidate["price_multiplier"] = metadata["price_multiplier"]
            candidates.append(candidate)
        room = max(0, 4 - len(positions))
        if candidates and room:
            # Existing positions consume part of the shared stop-risk budget.
            existing_risk = sum(max(0., (p["mark"] - p["stop_price"])) * p["quantity"] * p["price_multiplier"]
                                + p["mark"] * p["quantity"] * p["price_multiplier"] * cost_bps / 20_000
                                for p in positions.values())
            remaining_risk_pct = max(0., (current_equity * .01 - existing_risk) / max(current_equity, 1) * 100)
            if remaining_risk_pct >= .01 and current_equity > 0:
                plan = allocate(candidates, current_equity, max(0., cash), max_positions=room,
                                risk_pct=min(1., remaining_risk_pct))
                by_id = {c["id"]: c for c in candidates}
                for allocation in plan["allocations"]:
                    identity = allocation["id"]
                    candidate = by_id[identity]
                    if execution_profile is not None:
                        fill = historical_fill(identity, "buy", allocation["price"], allocation["quantity"], at)
                        if not fill["quantity"] or fill["notional"] + fill["fee"] > min(cash-current_equity*.2, current_equity*.25):
                            decisions.append({"at": at, "id": identity, "action": "wait", "reason": "Insufficient prior-candle liquidity or cash after charges."})
                            continue
                        ratio = fill["quantity"] / allocation["quantity"]
                        allocation.update(quantity=fill["quantity"], price=fill["price"], amount=fill["notional"],
                                          entry_cost=fill["fee"], cash_required=fill["notional"]+fill["fee"],
                                          planned_stop_risk=allocation["planned_stop_risk"]*ratio)
                    positions[identity] = {**allocation, "opened_ms": at, "entry_price": allocation["price"],
                                           "source_close_ms": candidate["source_close_ms"],
                                           "entry_index": candidate["entry_index"],
                                           "exit_index": auto_rules.exit_index(normalized[identity], candidate["entry_index"], model["strategy"]),
                                           "mark": allocation["price"]}
                    cash -= allocation["cash_required"]
                    decisions.append({"at": at, "id": identity, "action": "buy", "amount": allocation["amount"],
                                      "probability": allocation["probability"], "reason": allocation["reason"]})
                for skipped in plan["skipped"]:
                    decisions.append({"at": at, "action": "wait", **skipped})
        value = equity()
        peak = max(peak, value)
        drawdown = max(drawdown, peak - value)
        drawdown_pct = max(drawdown_pct, 100 * (peak - value) / peak if peak else 0)
        if group["close"] or (curve and value != curve[-1]["equity"]):
            curve.append({"at": at, "equity": value})
    open_positions = []
    for position in positions.values():
        marked = position["mark"] * position["quantity"] * position["price_multiplier"]
        exit_cost = (auto_execution.fee(instruments.get(position["id"], {}), model["strategy"], "sell", marked,
                                       execution_profile, day_end-1)["total"] if execution_profile is not None else marked * cost_bps / 20_000)
        open_positions.append({**position, "estimated_exit_cost": exit_cost,
                               "net_if_closed": marked - position["amount"] - position["entry_cost"] - exit_cost})
    realized = sum(t["pnl"] for t in trades)
    total_cost = sum(t["costs"] for t in trades) + sum(p["entry_cost"] for p in positions.values())
    wins = sum(t["pnl"] > 0 for t in trades)
    return {"status": "complete" if events else "no_data", "test_day": test_day,
            "model_id": model.get("model_id"), "strategy": model.get("strategy"), "capital": capital,
            "cash": cash, "equity": equity(), "realized": realized, "net": equity() - capital,
            "net_if_liquidated": realized + sum(p["net_if_closed"] for p in open_positions),
            "costs": total_cost, "trades": trades, "positions": open_positions, "curve": curve,
            "decisions": decisions, "trade_count": len(trades), "wins": wins,
            "win_rate": 100 * wins / len(trades) if trades else None,
            "max_drawdown": drawdown, "max_drawdown_pct": drawdown_pct,
            "daily_loss_limit_reached": day_stopped, "data_errors": errors,
            "duration_ms": round((timer.perf_counter() - started) * 1000),
            "execution_profile": execution_profile,
            "holding_rule": auto_rules.rules_view(model["strategy"]),
            "coverage": {"symbols": len(normalized), "symbols_on_day": len({identity for e in events.values() for identity, _, _ in e["open"]}), "bars_on_day": sum(len(e["open"]) for e in events.values()),
                         "last_event_ms": max(events) if events else None},
            "assumptions": ["Long-only, full-notional cash funding; no borrowed money or short option selling.",
                            "Entry uses the next candle open after a completed signal. Costs are an explicit estimate.",
                            "Configured replay fills use adverse slippage and prior completed candle volume; historical order-book depth is unavailable. Partial fills can remain open.",
                            "Single-date tests leave overnight swing holdings open at the cutoff; they never invent a three-day exit.",
                            "If stop and target both occur in one candle, the stop is chosen. Gaps can exceed planned losses.",
                            "Missing final prices leave positions open; open gains are not counted as finished wins.",
                            "Historical news and Claude are excluded to avoid future information leaking into the test.",
                            "A present-day instrument list can cause survivorship bias; this is not an all-market historical claim."]}
