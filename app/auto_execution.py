"""Deterministic PAPER fills and versioned, user-supplied cost schedules.

No broker orders. A quote is not a fill: only visible opposing depth may fill.
Tariffs remain estimates until the owner checks them against a contract note.
"""
from __future__ import annotations
import copy
import hashlib
import json
import math
from datetime import date

DEFAULT = {"name": "Kotak plan unconfirmed", "mode": "estimate", "confirmed": False,
           "effective_from": "2020-01-01", "estimated_round_trip_bps": 20.,
           "slippage_bps": 5., "depth_participation": .1, "bar_participation": .01,
           "tariffs": {}}
PRODUCTS = ("stock_intraday", "stock_delivery", "option", "future", "forex", "commodity")
RATE_FIELDS = {"brokerage_flat", "brokerage_bps", "brokerage_cap", "exchange_bps", "sebi_bps",
               "stt_buy_bps", "stt_sell_bps", "stamp_buy_bps", "gst_pct", "dp_sell"}


def validate_profile(value=None):
    p = copy.deepcopy(DEFAULT if value is None else value)
    if not isinstance(p, dict) or set(p) - (set(DEFAULT) | {"version"}):
        raise ValueError("Unknown cost setting.")
    p = {**copy.deepcopy(DEFAULT), **p}
    if p["mode"] not in ("estimate", "custom") or not isinstance(p["confirmed"], bool):
        raise ValueError("Choose estimated or custom charges.")
    if not isinstance(p["name"], str) or not 1 <= len(p["name"].strip()) <= 100:
        raise ValueError("Give the cost profile a short name.")
    date.fromisoformat(p["effective_from"])
    for key, low, high in (("estimated_round_trip_bps", 0, 1000), ("slippage_bps", 0, 100),
                           ("depth_participation", .01, 1), ("bar_participation", .0001, .1)):
        val = p[key]
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or not low <= val <= high:
            raise ValueError(f"Invalid {key.replace('_', ' ')}.")
    if not isinstance(p["tariffs"], dict) or set(p["tariffs"]) - set(PRODUCTS):
        raise ValueError("Unknown tariff product.")
    for rates in p["tariffs"].values():
        if not isinstance(rates, dict) or set(rates) != RATE_FIELDS:
            raise ValueError("Each tariff must include every brokerage, tax, exchange and depository field.")
        for val in rates.values():
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or not 0 <= val <= 10000:
                raise ValueError("Invalid tariff rate.")
    if p["mode"] == "custom" and not p["tariffs"]:
        raise ValueError("Enter at least one product tariff.")
    p.pop("version", None)
    p["version"] = hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()[:16]
    return p


def product(instrument, strategy):
    kind = instrument.get("asset_class", "stock")
    return ("stock_delivery" if strategy == "swing" else "stock_intraday") if kind == "stock" else kind


def fee(instrument, strategy, side, notional, profile=None, at_ms=None):
    p = validate_profile(profile)
    if side not in ("buy", "sell") or not math.isfinite(notional) or notional < 0:
        raise ValueError("Invalid fee inputs.")
    rates = p["tariffs"].get(product(instrument, strategy)) if p["mode"] == "custom" else None
    # A user tariff is never silently projected backwards before its effective date.
    if at_ms is not None:
        from datetime import datetime, timezone, timedelta
        trade_day = datetime.fromtimestamp(at_ms / 1000, timezone(timedelta(hours=5, minutes=30))).date()
        if trade_day < date.fromisoformat(p["effective_from"]):
            rates = None
    if rates is None:
        components = {"estimated_charges": notional * p["estimated_round_trip_bps"] / 20000}
        mode = "estimate"
    else:
        brokerage = rates["brokerage_flat"] + notional * rates["brokerage_bps"] / 10000
        if rates["brokerage_cap"] > 0:
            brokerage = min(brokerage, rates["brokerage_cap"])
        exchange = notional * rates["exchange_bps"] / 10000
        sebi = notional * rates["sebi_bps"] / 10000
        components = {"brokerage": brokerage, "exchange": exchange, "sebi": sebi,
                      "stt_ctt": notional * rates[f"stt_{side}_bps"] / 10000,
                      "stamp": notional * rates["stamp_buy_bps"] / 10000 if side == "buy" else 0.,
                      "gst": (brokerage + exchange + sebi) * rates["gst_pct"] / 100,
                      "depository_including_tax": rates["dp_sell"] if side == "sell" else 0.}
        mode = "owner_verified" if p["confirmed"] else "custom_unverified"
    components = {k: round(v, 8) for k, v in components.items()}
    return {"total": sum(components.values()), "components": components, "mode": mode,
            "label": p["name"], "profile_version": p["version"]}


def quote_fill(instrument, strategy, side, quote, quantity, at_ms, profile=None):
    p = validate_profile(profile)
    empty = {"quantity": 0, "remaining": quantity, "price": None, "notional": 0., "fee": 0., "source": "visible_depth"}
    if not quote or quote.get("stale", True) or not quote.get("market_open"):
        return {**empty, "reason": "Waiting for a fresh, open-market price."}
    if any(not isinstance(quote.get(k), (int, float)) or not -10000 <= at_ms - quote[k] <= 120000 for k in ("market_ts", "received_at")):
        return {**empty, "reason": "Exchange or receipt timestamp is missing or stale."}
    unit = quote.get("depth_quantity_unit", "unknown")
    lot = max(1, int(instrument.get("lot_size", 1)))
    if unit not in ("shares", "units", "contracts"):
        return {**empty, "reason": "Available depth quantity units are unverified."}
    bid, ask = quote.get("bid"), quote.get("ask")
    if not isinstance(bid, (int, float)) or not isinstance(ask, (int, float)) or not 0 < bid <= ask or not math.isfinite(ask):
        return {**empty, "reason": "A valid two-sided order book is required."}
    levels = (quote.get("depth") or {}).get("sell" if side == "buy" else "buy", [])
    if not levels:
        levels = [{"price": ask if side == "buy" else bid, "quantity": quote.get("ask_quantity" if side == "buy" else "bid_quantity", 0)}]
    valid = []
    for level in levels[:5]:
        price, size = level.get("price"), level.get("quantity")
        if isinstance(price, (int, float)) and isinstance(size, (int, float)) and math.isfinite(price) and math.isfinite(size) and price > 0 and size > 0:
            valid.append((price, int(size * (lot if unit == "contracts" else 1) * p["depth_participation"])))
    valid.sort(reverse=side == "sell")
    capacity = sum(size for _, size in valid)
    filled = min(int(quantity) // lot * lot, capacity // lot * lot)
    if filled <= 0:
        return {**empty, "reason": "Visible liquidity is insufficient for a whole lot."}
    left, total = filled, 0.
    for price, size in valid:
        take = min(left, size)
        total += take * price
        left -= take
        if not left:
            break
    price = total / filled * (1 + (1 if side == "buy" else -1) * p["slippage_bps"] / 10000)
    notional = price * filled * float(instrument.get("price_multiplier", 1))
    charge = fee(instrument, strategy, side, notional, p, at_ms)
    return {"quantity": filled, "remaining": quantity - filled, "price": price, "notional": notional,
            "fee": charge["total"], "charges": charge, "source": "visible_depth_with_adverse_slippage",
            "reason": "Partial fill; unfilled entry quantity cancelled." if filled < quantity else "Visible depth fill."}


def bar_fill(instrument, strategy, side, reference_price, quantity, at_ms, profile=None, bar=None):
    p = validate_profile(profile)
    lot = max(1, int(instrument.get("lot_size", 1)))
    volume = float((bar or {}).get("volume", 0))
    # Full-bar volume is used only once the bar has closed, never at its opening.
    known_volume = volume if bar and bar.get("close_ms", at_ms + 1) <= at_ms else 0
    filled = min(int(quantity), int(known_volume * p["bar_participation"]) // lot * lot)
    price = reference_price * (1 + (1 if side == "buy" else -1) * p["slippage_bps"] / 10000)
    notional = price * filled * instrument.get("price_multiplier", 1)
    charges = fee(instrument, strategy, side, notional, p, at_ms)
    return {"price": price, "quantity": filled, "fee": charges["total"] if filled else 0., "notional": notional,
            "remaining": quantity - filled, "source": "prior_completed_volume_proxy", "charges": charges}
