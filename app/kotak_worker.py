"""Kotak Neo MCX gold depth worker. Runs in .venv-kotak: `.venv-kotak\\Scripts\\python.exe -m app.kotak_worker`.

Started and stopped by app/mcx_feed.py during MCX hours. It logs in with TOTP + MPIN, finds the front-month GOLD,
GOLDM and GOLDPETAL futures, subscribes to full depth (falls back to 5-level depth) and files every snapshot through
tick_store. It exits when its parent closes stdin (parent stopped or died), when the market closes, or on a lasting
error, and the parent restarts it. Market data only: no order, position or funds call is made.
"""
import asyncio
import json
import math
import re
import sys
import threading
import time
from datetime import date, datetime

from . import kotak_feed, tick_store
from .days import IST

BASES = ("GOLD", "GOLDM", "GOLDPETAL")
SEGMENT = "mcx_fo"
ROLL_DAYS = 3
STALE_SECONDS = 120
OPEN, CLOSE = (8, 55), (23, 59)


def collecting_hours(at: datetime | None = None) -> bool:
    at = at or datetime.now(IST)
    return at.weekday() < 5 and OPEN <= (at.hour, at.minute) < CLOSE


def _expiry(row: dict) -> date | None:
    for key in ("pExpiryDate", "pExpiry", "expiry"):
        text = str(row.get(key) or "").strip()
        for fmt in ("%d%b%Y", "%d-%b-%Y", "%d %b %Y", "%Y-%m-%d", "%d-%m-%Y", "%d%b%y", "%d-%b-%y"):
            try:
                return datetime.strptime(text.title() if "%b" in fmt else text, fmt).date()
            except ValueError:
                continue
    match = re.search(r"(\d{2})([A-Z]{3})(\d{2})FUT$", str(row.get("pTrdSymbol") or "").upper())
    if match:
        try:
            return datetime.strptime("".join(match.groups()).title(), "%d%b%y").date()
        except ValueError:
            return None
    return None


def front_month(rows: list[dict], base: str, today: date, roll_days: int = ROLL_DAYS) -> dict:
    """The nearest futures contract of exactly this base (GOLDM is not GOLD) at least roll_days from expiry."""
    if isinstance(rows, dict):  # the SDK returns a dict (message / error) instead of a list when nothing matched
        raise LookupError(f"Kotak search for {base} on {SEGMENT}: "
                          f"{rows.get('message') or rows.get('error') or rows.get('Error') or 'no result'}")
    found = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("pSymbolName") or row.get("pSymbol_name") or "").upper()
        if name and name != base:
            continue
        if str(row.get("pOptionType") or "XX").upper() not in ("XX", "FUT", ""):
            continue
        expiry = _expiry(row)
        token = str(row.get("pSymbol") or "").strip()
        if expiry and token and (expiry - today).days >= roll_days:
            found.append((expiry, token, row))
    if not found:
        raise LookupError(f"No {base} futures on {SEGMENT} at least {roll_days} days from expiry")
    expiry, token, row = min(found, key=lambda item: item[0])
    return {"base": base, "token": token, "expiry": expiry.isoformat(), "trading_symbol": row.get("pTrdSymbol"),
            "lot": row.get("lLotSize") or row.get("iLotSize"),
            # Same folder naming as the OpenAlgo route, so both sources land in one series per contract.
            "symbol": f"{base}{expiry:%d%b%y}FUT".upper()}


def _plain(value):
    """JSON-safe copy of an SDK message: NaN/inf become None, unknown objects become text."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if value is None or isinstance(value, (bool, int, str)):
        return value
    return str(value)


def login(neo_api=None):
    values = kotak_feed.credentials()
    if not values:
        raise PermissionError("Kotak credentials are missing or cannot be decrypted for this Windows user")
    if neo_api is None:
        from neo_api_client import NeoAPI as neo_api
    client = neo_api(consumer_key=values["consumer_key"], environment="prod")
    client.totp_login(mobile_number=values["mobile_number"], ucc=values["ucc"], totp=kotak_feed.totp(values["totp_secret"]))
    client.totp_validate(mpin=values["mpin"])
    return client


def contracts(client, today: date | None = None) -> list[dict]:
    today = today or datetime.now(IST).date()
    return [front_month(client.search_scrip(exchange_segment=SEGMENT, symbol=base, expiry="", option_type="FUT",
                                            strike_price=""), base, today) for base in BASES]


class Worker:
    def __init__(self, client, stop: threading.Event, writer=None, hours=collecting_hours, now=time.time, types=None):
        self.client, self.stop, self.hours, self.now, self.types = client, stop, hours, now, types
        self.writer = writer or tick_store.Writer("mcx")
        self.reason, self.counts, self.last_data = None, {}, now()

    async def _watch(self, ws):
        while True:
            await asyncio.sleep(1)
            if self.stop.is_set():
                self.reason = "stopped"
            elif not self.hours():
                self.reason = "market_closed"
            elif self.now() - self.last_data > STALE_SECONDS:
                self.reason = "stale"
            if self.reason:
                await ws.close()
                return

    async def run(self, chosen: list[dict]) -> str:
        if self.types is None:
            from neo_api_client.websocket.feed import SFeedScrip, WsToken
        else:
            SFeedScrip, WsToken = self.types
        by_token = {c["token"]: c for c in chosen}
        tokens = [WsToken(SEGMENT, c["token"]) for c in chosen]
        async with self.client.create_websocket() as ws:
            mode = "kotak_full_depth"
            try:
                await ws.subscribe_full_depth(tokens)
            except Exception:
                mode = "kotak_depth"
                await ws.subscribe_depth(tokens)
            kotak_feed.write_status(state="streaming", source="kotak", mode=mode, contracts=chosen)
            self.last_data = self.now()
            watchdog = asyncio.create_task(self._watch(ws))
            last_status = 0.
            try:
                async for message in ws:
                    if isinstance(message, SFeedScrip) and str(message.instrument_token) in by_token:
                        contract = by_token[str(message.instrument_token)]
                        data = _plain(message.model_dump() if hasattr(message, "model_dump") else vars(message))
                        self.writer.write(contract["symbol"], mode, data, int(self.now() * 1000))
                        self.counts[contract["symbol"]] = self.counts.get(contract["symbol"], 0) + 1
                        self.last_data = self.now()
                    if self.now() - last_status >= 10:
                        self.writer.flush()
                        kotak_feed.write_status(state="streaming", source="kotak", mode=mode, contracts=chosen,
                                                last_data_at=int(self.last_data * 1000), messages=dict(self.counts),
                                                records_written=self.writer.written)
                        last_status = self.now()
                    if self.reason:
                        break
            finally:
                watchdog.cancel()
                self.writer.flush()
        if self.reason == "stale":
            raise TimeoutError(f"No Kotak depth snapshot for {STALE_SECONDS} s")
        return self.reason or "closed"


def _watch_stdin(stop: threading.Event) -> None:
    """The parent holds our stdin open; EOF means it stopped us or died."""
    try:
        while sys.stdin.readline():
            pass
    finally:
        stop.set()


def check() -> int:
    """`--test`: log in, find the contracts, print one JSON line without any secret, exit."""
    try:
        chosen = contracts(login())
        print(json.dumps({"ok": True, "contracts": chosen}, default=str))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": scrub(f"{type(exc).__name__}: {exc}")[:300]}))
        return 1


def main() -> int:
    if "--test" in sys.argv[1:]:
        return check()
    stop = threading.Event()
    threading.Thread(target=_watch_stdin, args=(stop,), daemon=True).start()
    try:
        kotak_feed.write_status(state="logging_in", source="kotak")
        client = login()
        chosen = contracts(client)
        kotak_feed.write_status(state="connecting", source="kotak", contracts=chosen)
        outcome = asyncio.run(Worker(client, stop).run(chosen))
        kotak_feed.write_status(state="stopped", source="kotak", outcome=outcome)
        return 0
    except Exception as exc:
        kotak_feed.write_status(state="error", source="kotak", error=scrub(f"{type(exc).__name__}: {exc}")[:300])
        return 1


def scrub(text: str) -> str:
    """Remove every saved credential value from an error text before it is written anywhere."""
    for value in (kotak_feed.credentials() or {}).values():
        if value and len(value) >= 4:
            text = text.replace(value, "***")
    return text


if __name__ == "__main__":
    sys.exit(main())
