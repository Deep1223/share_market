"""MCX gold live market-depth collector: OpenAlgo WebSocket -> files in the project (tick_store).

Collection only. Nothing here forecasts or places orders. The broker's stream is a series of snapshots (best five
levels, last price, day volume), not the exchange's tick-by-tick tape, and that is how the data is labelled.
The OpenAlgo address and API key come from Settings (broker.connection()); the key is sent only to that server and is
never written to the data files, the status file or logs.
"""
import asyncio
import json
import os
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from . import broker, kotak_feed, outbound, tick_store
from .config import ROOT
from .days import IST

BASES = ("GOLD", "GOLDM", "GOLDPETAL")  # front-month contracts: 1 kg, 100 g and 1 g lots
EXCHANGE = "MCX"
MODE, LEVELS = "Depth", 5
# MCX gold trades 09:00-23:30 IST, and to 23:55 while US daylight saving is off (Nov-Mar): cover both.
OPEN, CLOSE = (8, 55), (23, 59)
STALE_SECONDS = 120  # no snapshot this long while the market is open: reconnect
STATUS_EVERY = 10

_status: dict = {"state": "not_started"}
_lock = threading.Lock()


def status_path() -> Path:
    return tick_store.directory() / "status-mcx.json"


def _save_status(**change) -> None:
    with _lock:
        _status.update(change, updated_at=int(time.time() * 1000))
        snapshot = dict(_status)
    path = status_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(snapshot, indent=1, allow_nan=False), encoding="utf-8")
    os.replace(temporary, path)


def read_status() -> dict:
    try:
        return json.loads(status_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "not_started"}


def collecting_hours(at: datetime | None = None) -> bool:
    at = at or datetime.now(IST)
    return at.weekday() < 5 and OPEN <= (at.hour, at.minute) < CLOSE


def ws_url(host: str) -> str:
    """OpenAlgo's WebSocket proxy: ws://<host>:8765 locally, wss://<domain>/ws behind a reverse proxy."""
    override = os.environ.get("CANDLECAST_OPENALGO_WS")
    if override:
        return override
    parts = urlsplit(host)
    if parts.scheme == "https":
        return f"wss://{parts.netloc}/ws"
    return f"ws://{parts.hostname or '127.0.0.1'}:8765"


def contracts(today=None) -> list[str]:
    roll = int(broker.DEFAULTS["roll_days"])
    return [broker.contract("XAUUSD", base, roll, today)["symbol"] for base in BASES]


class Session:
    """One authenticated WebSocket connection; returns when stopped, closed, stale or outside collection hours."""

    def __init__(self, stop: threading.Event, writer: tick_store.Writer, now=time.time, hours=collecting_hours,
                 yield_to=kotak_feed.configured):
        self.stop, self.writer, self.now, self.hours, self.yield_to = stop, writer, now, hours, yield_to
        self.counts: dict[str, int] = {}

    async def run(self, url: str, apikey: str, symbols: list[str]) -> str:
        import websockets
        async with websockets.connect(url, open_timeout=10, ping_interval=20, ping_timeout=20,
                                      max_size=4 * 1024 * 1024) as ws:
            await ws.send(json.dumps({"action": "authenticate", "api_key": apikey}))
            deadline = self.now() + 15
            while True:
                reply = json.loads(await asyncio.wait_for(ws.recv(), max(.1, deadline - self.now())))
                if reply.get("type") in ("auth", "authenticate") or "status" in reply:
                    break
            if reply.get("status") != "success":
                raise PermissionError(f"OpenAlgo WebSocket refused the API key: {reply.get('message') or reply}")
            await ws.send(json.dumps({"action": "subscribe", "mode": MODE, "depth": LEVELS,
                                      "symbols": [{"exchange": EXCHANGE, "symbol": s} for s in symbols]}))
            _save_status(state="streaming", broker=reply.get("broker"), contracts=symbols,
                         features=reply.get("supported_features"), connected_at=int(self.now() * 1000), error=None)
            last_data, last_status = self.now(), 0.
            while not self.stop.is_set():
                if not self.hours():
                    return "market_closed"
                if self.yield_to():
                    return "kotak_configured"  # one writer per contract: the Kotak route takes over
                try:
                    message = json.loads(await asyncio.wait_for(ws.recv(), 1.0))
                except asyncio.TimeoutError:
                    message = None
                received = int(self.now() * 1000)
                if message and message.get("type") == "market_data" and message.get("symbol") in symbols:
                    data = message.get("data")
                    if isinstance(data, dict):
                        self.writer.write(message["symbol"], message.get("mode"), data, received)
                        self.counts[message["symbol"]] = self.counts.get(message["symbol"], 0) + 1
                        last_data = self.now()
                elif message and message.get("type") == "subscribe":
                    _save_status(subscriptions=[{k: s.get(k) for k in ("symbol", "status", "mode", "depth", "message")}
                                                for s in message.get("subscriptions") or []])
                elif message and message.get("status") == "error":
                    _save_status(last_server_error=str(message.get("message") or message)[:300])
                if self.now() - last_status >= STATUS_EVERY:
                    self.writer.flush()
                    _save_status(last_data_at=int(last_data * 1000), messages=dict(self.counts),
                                 records_written=self.writer.written)
                    last_status = self.now()
                if self.now() - last_data > STALE_SECONDS:
                    raise TimeoutError(f"No market-depth snapshot for {STALE_SECONDS} s")
            return "stopped"


class KotakProcess:
    """The .venv-kotak worker (app/kotak_worker.py) as a child process; its stdin is our lifeline to it."""

    def __init__(self, command=None):
        self.command = command or [str(kotak_feed.python()), "-u", "-m", "app.kotak_worker"]
        self.process, self.started, self.backoff, self.retry_at = None, 0., 5, 0.

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self) -> None:
        log = tick_store.directory() / "kotak-worker.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as output:
            self.process = subprocess.Popen(self.command, cwd=ROOT, stdin=subprocess.PIPE, stdout=output,
                                            stderr=subprocess.STDOUT,
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.started = time.time()

    def reap(self) -> int | None:
        """Exit code of a finished worker (once), with backoff after failures; None while running or idle."""
        if self.process is None or self.process.poll() is None:
            return None
        code, self.process = self.process.returncode, None
        outbound.record("kotak", "market_feed", "kotak-neo", "success" if code == 0 else "error",
                        round((time.time() - self.started) * 1000), f"exit_{code}")
        self.retry_at = time.time() + (5 if code == 0 else self.backoff)
        self.backoff = 5 if code == 0 else min(300, self.backoff * 2)
        return code

    def stop(self) -> None:
        if not self.running():
            self.reap()
            return
        try:
            self.process.stdin.close()
            self.process.wait(timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.process.wait(timeout=15)
        self.reap()


def _kotak_step(kotak: KotakProcess, sleep) -> None:
    if not kotak_feed.python().is_file():
        _save_status(state="error", source="kotak", error="Kotak environment missing: run setup_kotak.bat once")
        sleep(60)
        return
    kotak.reap()
    if not kotak.running() and time.time() >= kotak.retry_at:
        kotak.start()
    worker = kotak_feed.read_status()
    _save_status(state=worker.get("state", "starting"), source="kotak", error=worker.get("error"),
                 contracts=[c.get("symbol") for c in worker.get("contracts") or []] or None,
                 mode=worker.get("mode"), last_data_at=worker.get("last_data_at"),
                 records_written=worker.get("records_written", 0), retry_at=int(kotak.retry_at * 1000) or None)
    try:
        from . import mcx_model
        mcx_model.forecast_if_due()  # shadow forecasts for closed bars, once per 15 minutes; never an order
    except Exception as exc:
        _save_status(forecast_error=f"{type(exc).__name__}: {exc}"[:300])
    sleep(5)


def run(stop: threading.Event, sleep=None, kotak=None) -> None:
    """Supervised loop (inside the research worker): connect in MCX hours, reconnect with backoff, file everything.

    Source: the Kotak Neo worker when Kotak credentials are saved, otherwise OpenAlgo's WebSocket."""
    sleep = sleep or stop.wait
    writer = tick_store.Writer("mcx")
    kotak = kotak or KotakProcess()
    backoff, symbols, resolved_day = 5, [], None
    tick_store.compact()
    try:
        while not stop.is_set():
            if kotak_feed.configured() and collecting_hours():
                writer.close()
                _kotak_step(kotak, sleep)
                continue
            kotak.stop()
            connection = broker.connection()
            if not connection and not kotak_feed.configured():
                _save_status(state="not_configured", error="Add Kotak Neo or OpenAlgo in Settings → Broker")
                sleep(60)
                continue
            if not collecting_hours():
                writer.close()
                tick_store.compact()
                _save_status(state="waiting_market", error=None, source="kotak" if kotak_feed.configured() else "openalgo")
                try:
                    from . import depth_research
                    depth_research.maybe_run()
                except Exception as exc:
                    _save_status(test_error=f"{type(exc).__name__}: {exc}"[:300])
                try:
                    from . import mcx_model
                    mcx_model.maybe_run()  # daily: rebuild candles, walk-forward test, refit the shadow model
                except Exception as exc:
                    _save_status(model_error=f"{type(exc).__name__}: {exc}"[:300])
                sleep(60)
                continue
            target = outbound.openalgo_target(connection["host"], "websocket")
            started = time.perf_counter()
            try:
                today = datetime.now(IST).date()
                if resolved_day != today:
                    symbols, resolved_day = contracts(today), today
                _save_status(state="connecting", contracts=symbols)
                outcome = asyncio.run(Session(stop, writer).run(ws_url(connection["host"]), connection["apikey"], symbols))
                outbound.record("openalgo", "websocket", target, "success", round((time.perf_counter() - started) * 1000),
                                outcome)
                backoff = 5
            except Exception as exc:
                writer.flush()
                outbound.record("openalgo", "websocket", target, "error", round((time.perf_counter() - started) * 1000),
                                type(exc).__name__)
                _save_status(state="error", error=f"{type(exc).__name__}: {exc}"[:300],
                             retry_at=int((time.time() + backoff) * 1000))
                if isinstance(exc, broker.BrokerError):
                    resolved_day = None  # contract lookup failed: ask again next time
                sleep(backoff)
                backoff = min(300, backoff * 2)
    finally:
        kotak.stop()
        writer.close()


def next_session_start(at: datetime | None = None) -> datetime:
    at = at or datetime.now(IST)
    day = at
    while True:
        start = day.replace(hour=OPEN[0], minute=OPEN[1], second=0, microsecond=0)
        if day.weekday() < 5 and start > at:
            return start
        day = (day + timedelta(days=1)).replace(hour=0, minute=0)
