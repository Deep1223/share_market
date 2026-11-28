"""Isolated Kotak market-data bridge. No trading, portfolio, login or order APIs.

Runs in .venv-kotak; accepts a single JSON request on stdin. Only the saved
consumer key is used, and it never leaves this process or appears in replies.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, time as daytime, timedelta, timezone

os.environ["NEO_LOG_FILE_ENABLED"] = "false"
os.environ["NEO_LOG_LEVEL"] = "CRITICAL"

from .days import IST

SEGMENTS = ("nse_cm", "bse_cm", "nse_fo", "bse_fo", "cde_fo", "mcx_fo")
INTERVALS = {"1min": (1, 30), "5min": (5, 30), "15min": (15, 60), "60min": (60, 90), "D": (1440, 180)}
MAX_CSV = 70_000_000
INDEX_QUOTE_NAMES = {"nse_cm|26000": "Nifty 50", "bse_cm|1": "SENSEX"}


def number(value, default=None):
    try:
        out = float(str(value).replace(",", ""))
        return out if math.isfinite(out) else default
    except (TypeError, ValueError):
        return default


def pick(row, *names, default=""):
    for name in names:
        value = row.get(name)
        if value not in (None, "", "nan", "NaN", "None"):
            return str(value).strip()
    return default


def epoch_ms(value):
    value = str(value or "").strip()
    numeric = number(value)
    if numeric is not None:
        if 1_000_000_000 <= numeric < 10_000_000_000:
            return int(numeric * 1000)
        if 1_000_000_000_000 <= numeric < 10_000_000_000_000:
            return int(numeric)
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        stamp = int(dt.timestamp() * 1000)
        return stamp if stamp >= 0 else None
    except ValueError:
        # Neo REST quotes use a JavaScript-style timestamp with a named zone.
        try:
            text = re.sub(r"\s*\([^)]*\)\s*$", "", value)
            stamp = int(datetime.strptime(text, "%a %b %d %Y %H:%M:%S GMT%z").timestamp() * 1000)
            return stamp if stamp >= 0 else None
        except ValueError:
            return None


def expiry_date(value, segment=None):
    value = str(value or "").strip()
    timestamp = epoch_ms(value)
    if timestamp:
        # Kotak instruments.md: NSE derivatives use an exchange epoch;
        # MCX/BSE use UTC dates, not local date rollover at midnight UTC.
        if segment in ("nse_fo", "cde_fo"):
            timestamp += 315511200 * 1000
        return datetime.fromtimestamp(timestamp / 1000, IST if segment in ("nse_fo", "cde_fo") else timezone.utc).date().isoformat()
    for fmt in ("%Y-%m-%d", "%d%b%Y", "%d-%b-%Y", "%d %b %Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(value.title(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def normalize_instrument(raw, segment, today=None):
    row = {str(key).strip().rstrip(";"): value for key, value in raw.items() if key}
    token = pick(row, "pSymbol", "instrument_token", "token", "exchange_token")
    symbol = pick(row, "pTrdSymbol", "trading_symbol", "symbol")
    if not token or not symbol or segment not in SEGMENTS:
        return None
    name = pick(row, "pDesc", "pCompanyName", "company_name", "pSymbolName", default=symbol)
    base = pick(row, "pSymbolName", "underlying", default=symbol.split("-")[0])
    series = pick(row, "pGroup", "pSeries", "series", "pScripGroup").upper()
    kind = pick(row, "pInstType", "pInstrumentType", "instrument_type").upper()
    option = pick(row, "pOptionType", "option_type").upper()
    expiry = expiry_date(pick(row, "lExpiryDate", "pExpiryDate", "expiry"), segment)
    raw_lot = number(pick(row, "lLotSize", "iLotSize", "lot_size"))
    lot_known = raw_lot is not None and raw_lot >= 1 and raw_lot.is_integer()
    lot = int(raw_lot) if lot_known else 1
    isin = pick(row, "pISIN", "pIsin", "isin")
    today = today or datetime.now(IST).date()
    asset = "stock" if segment.endswith("_cm") else "forex" if segment == "cde_fo" else "commodity" if segment == "mcx_fo" else "option" if option in ("CE", "PE", "CA", "PA") else "future"
    stock_like = True
    if asset == "stock":
        # Cash master files include bonds, ETFs, preference shares and odd-lot series.
        # Eligibility is deliberately stricter than catalogue visibility.
        known_equity = (series == "EQ" or symbol.endswith("-EQ")) if segment == "nse_cm" else (series in {"A", "B", "T", "X", "XT", "Z"} or kind == "EQUITY")
        stock_like = known_equity and (not isin or isin.startswith("INE")) and not any(
            word in f" {name.upper()} {symbol.upper()} {kind} " for word in (" ETF", "BEES", " BOND", "DEBENTURE", " MUTUAL", " REIT", " INVIT", " SGB", " PREFERENCE"))
    expiry_ok = asset == "stock" or (expiry is not None and date.fromisoformat(expiry) >= today)
    multiplier = None if asset in ("forex", "commodity") else 1.0
    unit_note = "Cash units or fully paid equity/index contract units."
    # NSE: one USD/EUR/GBP-INR futures contract denotes 1,000 base
    # currency units quoted in INR. Require the vendor's multiplier to agree.
    if asset == "forex":
        unit_note = "A verified conversion to rupees is still required."
        if (base in ("USDINR", "EURINR", "GBPINR") and kind == "FUTCUR" and option not in ("CE", "PE", "CA", "PA")
                and lot_known and lot == 1 and number(pick(row, "lMultiplier")) == 1000):
            multiplier, unit_note = 1000.0, "One contract = 1,000 base currency units; the quote is INR per unit. Full notional funding, no margin assumption."
    return {"id": f"{segment}|{token}", "token": token, "symbol": symbol, "name": name,
            "segment": segment, "asset_class": asset, "lot_size": lot, "expiry": expiry,
            "underlying": base, "option_type": option if option in ("CE", "PE", "CA", "PA") else None,
            "strike_raw": number(pick(row, "dStrikePrice", "strike_price", "strike")), "isin": isin or None,
            "series": series, "instrument_type": kind, "tradable": bool(stock_like and expiry_ok and (asset == "stock" or lot_known)),
            "lot_verified": lot_known or asset == "stock",
            "tradable_note": "Catalogue eligibility only; broker permissions, margin and fresh prices are separate checks.",
            "price_multiplier": multiplier, "unit_note": unit_note, "currency": "INR" if multiplier is not None else "unverified"}


def session_open(segment, at_ms):
    from .auto_calendar import session
    return session(segment, at_ms)["open"]


def normalize_quote(raw, requested, received_at):
    segment = pick(raw, "exchange", "exchange_segment", "segment")
    token = pick(raw, "exchange_token", "instrument_token", "token", "pSymbol")
    ident = f"{segment}|{token}"
    if ident not in requested:
        # The quotes endpoint identifies indices by a case-sensitive name.
        name = pick(raw, "display_symbol", "instrument_name", "symbol", default=token)
        ident = next((key for key, value in INDEX_QUOTE_NAMES.items()
                      if key in requested and key.startswith(segment + "|") and (token == value or name == value)), ident)
    if ident not in requested:
        return None
    price = number(raw.get("ltp", raw.get("last_traded_price")))
    if price is None or price <= 0:
        return None
    stamp = epoch_ms(raw.get("lstup_time", raw.get("last_update_time", raw.get("last_trade_time"))))
    depth = raw.get("depth") if isinstance(raw.get("depth"), dict) else raw
    def best(side):
        levels = depth.get(side) or []
        if levels and isinstance(levels[0], dict):
            return number(levels[0].get("price"))
        return None
    bid, ask = best("buy"), best("sell")
    book = {}
    for side in ("buy", "sell"):
        book[side] = [{"price": number(l.get("price")), "quantity": number(l.get("quantity", l.get("qty")), 0)}
                      for l in (depth.get(side) or [])[:5] if isinstance(l, dict)]
    fresh = stamp is not None and -10_000 <= received_at - stamp <= 120_000
    from .auto_calendar import session
    schedule = session(segment, received_at)
    return {"id": ident, "price": price, "bid": bid, "ask": ask,
            "depth": book, "bid_quantity": book["buy"][0]["quantity"] if book["buy"] else 0,
            "ask_quantity": book["sell"][0]["quantity"] if book["sell"] else 0,
            "depth_quantity_unit": "shares" if segment in ("nse_cm", "bse_cm") else "unknown",
            "volume": number(raw.get("last_volume", raw.get("volume_traded_today")), 0),
            "change_pct": number(raw.get("per_change", raw.get("net_change_percent"))),
            "market_ts": stamp, "received_at": received_at, "stale": not fresh,
            "market_open": schedule["open"], "session_verified": schedule["verified"],
            "source": "Kotak Neo", "session_note": schedule["note"]}


def normalize_bars(candles, interval, segment, now_ms=None):
    if interval not in INTERVALS:
        raise ValueError("Unsupported history interval")
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    bars = {}
    for row in candles:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        stamp = epoch_ms(row[0])
        values = [number(v) for v in row[1:6]]
        if stamp is None or any(v is None for v in values) or min(values[:4]) <= 0 or values[4] < 0:
            continue
        o, h, l, c, volume = values
        if h < max(o, c, l) or l > min(o, c, h):
            continue
        close = stamp + INTERVALS[interval][0] * 60_000
        if interval != "D" and segment in ("nse_cm", "bse_cm", "nse_fo", "bse_fo"):
            local = datetime.fromtimestamp(stamp / 1000, IST)
            close = min(close, int(datetime.combine(local.date(), daytime(15, 30), IST).timestamp() * 1000))
        if interval == "D":
            local = datetime.fromtimestamp(stamp / 1000, IST)
            end = daytime(23, 30) if segment == "mcx_fo" else daytime(17) if segment == "cde_fo" else daytime(15, 30)
            close = int(datetime.combine(local.date(), end, IST).timestamp() * 1000)
        if close > now_ms or stamp >= close:
            continue
        bars[stamp] = {"open_ms": stamp, "close_ms": close, "open": o, "high": h, "low": l, "close": c, "volume": volume}
    return sorted(bars.values(), key=lambda row: row["open_ms"])


def _rows(response):
    if isinstance(response, list):
        return response
    if isinstance(response, dict):
        data = response.get("data")
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("candles", data.get("quotes", []))
    return []


def safe_error(response):
    # Never return arbitrary provider payloads, echoed headers or request URLs.
    if not isinstance(response, dict):
        return "Kotak returned no usable market data."
    code = response.get("StatusCode") or (response.get("fault") or {}).get("code")
    if str(code) in ("401", "403"):
        return "Kotak market-data access was rejected. Check the saved Trade API key."
    if str(code) == "429":
        return "Kotak rate limit reached. Try again after a short wait."
    return "Kotak returned no usable market data. Check market-data access and the instrument/date range."


def _download_csv(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".kotaksecurities.com"):
        raise ValueError("Unexpected instrument catalogue host")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "CandleCast market-data/1.0"}), timeout=30) as response:
        final = urllib.parse.urlparse(response.url)
        if final.scheme != "https" or not (final.hostname or "").endswith(".kotaksecurities.com"):
            raise ValueError("Unexpected catalogue redirect")
        body = response.read(MAX_CSV + 1)
    if len(body) > MAX_CSV:
        raise ValueError("Instrument catalogue exceeded its size limit")
    return csv.DictReader(io.StringIO(body.decode("utf-8-sig")))


def execute(client, action, payload):
    now = int(time.time() * 1000)
    if action == "catalog":
        response = client.scrip_master()
        paths = response.get("filesPaths", []) if isinstance(response, dict) else []
        if not paths:
            return {"ok": False, "instruments": [], "errors": [safe_error(response)]}
        output, errors, loaded = {}, [], []
        for segment in SEGMENTS:
            urls = [url for url in paths if isinstance(url, str) and urllib.parse.urlparse(url).path.split("/")[-1].split(".")[0].split("-v")[0] == segment]
            if not urls:
                errors.append(f"{segment}: not supplied by the current Kotak catalogue.")
                continue
            try:
                for row in _download_csv(urls[0]):
                    normalized = normalize_instrument(row, segment)
                    if normalized:
                        output[normalized["id"]] = normalized
                loaded.append(segment)
            except Exception as exc:
                errors.append(f"{segment}: catalogue download failed ({type(exc).__name__}).")
        return {"ok": bool(output), "instruments": list(output.values()), "segments": loaded, "errors": errors, "received_at": now}
    if action == "quotes":
        ids = list(dict.fromkeys(payload.get("ids") or []))
        if len(ids) > 1000:
            raise ValueError("At most 1000 quote instruments per request")
        output, errors = [], []
        for start in range(0, len(ids), 50):
            batch = ids[start:start + 50]
            tokens = []
            for ident in batch:
                segment, token = split_id(ident)
                tokens.append({"exchange_segment": segment, "instrument_token": INDEX_QUOTE_NAMES.get(ident, token)})
            response = client.quotes(instrument_tokens=tokens, quote_type="all")
            received = int(time.time() * 1000)
            found = []
            for row in _rows(response):
                if isinstance(row, dict):
                    normalized = normalize_quote(row, batch, received)
                    if normalized:
                        found.append(normalized)
            output.extend(found)
            if len(found) != len(batch):
                errors.append(f"{len(batch) - len(found)} quote(s) unavailable in batch {start // 50 + 1}.")
            if start + 50 < len(ids):
                time.sleep(.12)
        return {"ok": bool(output), "quotes": output, "errors": errors, "received_at": now}
    if action == "history":
        ident, interval = payload["id"], payload.get("interval", "D")
        segment, _ = split_id(ident)
        if interval not in INTERVALS:
            raise ValueError("Choose 1min, 5min, 15min, 60min or D history")
        if segment == "mcx_fo":
            return {"ok": False, "id": ident, "interval": interval, "bars": [], "errors": ["Kotak historical candles are not available for MCX. Collect forward data or connect a verified history provider."]}
        start, finish = date.fromisoformat(payload["from_date"]), date.fromisoformat(payload["to_date"])
        if finish < start or (finish - start).days > 1826:
            raise ValueError("Choose a history period of at most five years")
        output, errors = {}, []
        cursor = start
        while cursor <= finish:
            end = min(finish, cursor + timedelta(days=INTERVALS[interval][1] - 1))
            provider_id = segment + "|" + INDEX_QUOTE_NAMES.get(ident, ident.split("|", 1)[1])
            response = client.historical_data(neosymbol=provider_id, interval=interval, from_date=cursor.isoformat(), to_date=end.isoformat())
            candles = _rows(response)
            normalized = normalize_bars(candles, interval, segment, now)
            if normalized:
                for row in normalized:
                    output[row["open_ms"]] = row
            elif not isinstance(response, dict) or response.get("status", "").lower() not in ("success", "ok"):
                errors.append(f"{cursor} to {end}: {safe_error(response)}")
                break
            cursor = end + timedelta(days=1)
            if cursor <= finish:
                time.sleep(.15)
        return {"ok": bool(output), "id": ident, "interval": interval, "bars": sorted(output.values(), key=lambda row: row["open_ms"]), "errors": errors, "received_at": now}
    raise ValueError("Only catalog, quotes and history market-data operations are supported")


def split_id(ident):
    if not isinstance(ident, str) or not re.fullmatch(r"(?:nse_cm|bse_cm|nse_fo|bse_fo|cde_fo|mcx_fo)\|[A-Za-z0-9_.-]{1,40}", ident):
        raise ValueError("Invalid Kotak instrument identifier")
    return ident.split("|", 1)


def main():
    from . import kotak_feed
    values = kotak_feed.credentials()
    if not values:
        print(json.dumps({"ok": False, "errors": ["Kotak credentials are missing or cannot be decrypted by this Windows user."]}))
        return
    try:
        request = json.loads(sys.stdin.read(2_000_000))
        from neo_api_client import NeoAPI
        client = NeoAPI(consumer_key=values["consumer_key"], environment="prod", timeout=20)
        result = execute(client, request.get("action"), request.get("payload") or {})
    except Exception as exc:
        result = {"ok": False, "errors": [f"Kotak market-data request failed ({type(exc).__name__}). Check access and retry."]}
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))


if __name__ == "__main__":
    main()
