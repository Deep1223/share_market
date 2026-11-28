"""MCX depth: project-file storage, the OpenAlgo WebSocket collector (fake local server) and the delayed test."""
import asyncio
import gzip
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

# Establish the project's scratch environment before importing application modules (see test_autopilot).
import test_forex_focus  # noqa: F401
import numpy as np

from app import depth_research as depth, mcx_feed, tick_store
from app.days import IST

SYMBOL = "GOLDM05DEC26FUT"


def ms(at: datetime) -> int:
    return int(at.timestamp() * 1000)


def depth_data(bid, ask, bid_qty=100., ask_qty=100., volume=0.):
    return {"ltp": (bid + ask) / 2, "volume": volume,
            "depth": {"buy": [{"price": bid - i, "quantity": bid_qty, "orders": 1} for i in range(5)],
                      "sell": [{"price": ask + i, "quantity": ask_qty, "orders": 1} for i in range(5)]}}


class FolderCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        # Never the owner's real Kotak details: with them saved, the feed would (rightly) prefer Kotak over OpenAlgo.
        self.env = patch.dict(os.environ, {"CANDLECAST_TICK_DIR": self.temp.name,
                                           "CANDLECAST_KOTAK_FILE": os.path.join(self.temp.name, "no-kotak.dat")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()


class StorageTests(FolderCase):
    def test_hours_are_compressed_in_order_and_a_crash_loses_only_the_unfinished_line(self):
        start = datetime(2026, 11, 30, 9, 59, 58, tzinfo=IST)
        writer = tick_store.Writer("mcx")
        for i in range(4):  # two snapshots in the 09 hour, two in the 10 hour
            writer.write(SYMBOL, 3, depth_data(76000 + i, 76001 + i), ms(start + timedelta(seconds=i)))
        writer.flush()
        day = Path(self.temp.name) / "mcx" / SYMBOL / "2026-11-30"
        self.assertTrue((day / "09.jsonl.gz").is_file())  # finished hour compressed when the next began
        self.assertTrue((day / "10.jsonl").is_file())
        with (day / "10.jsonl").open("ab") as raw:
            raw.write(b'{"r": 1, "half')  # a crash in the middle of a line
        for _, handle in writer.handles.values():  # the process died: the OS closes files, nothing is compressed
            handle.close()
        again = tick_store.Writer("mcx")
        again.write(SYMBOL, 3, depth_data(76010, 76011), ms(start + timedelta(seconds=9)))
        for _, handle in again.handles.values():
            handle.close()
        rows = list(tick_store.read("mcx", SYMBOL))
        self.assertEqual([r["d"]["depth"]["buy"][0]["price"] for r in rows], [76000, 76001, 76002, 76003, 76010])
        self.assertEqual(tick_store.compact(ms(start + timedelta(hours=2))), 1)
        self.assertFalse((day / "10.jsonl").exists())
        archived = gzip.decompress((day / "10.jsonl.gz").read_bytes()).splitlines()
        self.assertEqual(sum(1 for line in archived if line.startswith(b'{"r":') and line.endswith(b"}}")), 3)
        stats = tick_store.stats("mcx")
        self.assertEqual(stats["symbols"][SYMBOL]["days"], 1)
        self.assertGreater(stats["bytes"], 0)


class FakeOpenAlgo:
    def __init__(self, key="secret-key-123", messages=()):
        self.key, self.messages, self.seen = key, list(messages), []

    async def handler(self, ws):
        auth = json.loads(await ws.recv())
        self.seen.append(auth)
        if auth.get("api_key") != self.key:
            await ws.send(json.dumps({"type": "auth", "status": "error", "message": "Invalid API key"}))
            return
        await ws.send(json.dumps({"type": "auth", "status": "success", "message": "Authentication successful",
                                  "broker": "testbroker", "supported_features": {"depth": True}}))
        self.seen.append(json.loads(await ws.recv()))
        await ws.send(json.dumps({"type": "subscribe", "status": "success",
                                  "subscriptions": [{"symbol": SYMBOL, "status": "success", "mode": 3, "depth": 5}]}))
        for message in self.messages:
            await ws.send(json.dumps(message))
        await asyncio.sleep(5)


class CountingWriter(tick_store.Writer):
    def __init__(self, stop, enough):
        super().__init__("mcx")
        self.stop, self.enough = stop, enough

    def write(self, *args, **kwargs):
        super().write(*args, **kwargs)
        if self.written >= self.enough:
            self.stop.set()


class CollectorTests(FolderCase):
    def session(self, server, key):
        import websockets
        stop = threading.Event()
        writer = CountingWriter(stop, 2)

        async def main():
            async with websockets.serve(server.handler, "127.0.0.1", 0) as running:
                port = running.sockets[0].getsockname()[1]
                return await mcx_feed.Session(stop, writer, hours=lambda: True).run(
                    f"ws://127.0.0.1:{port}", key, [SYMBOL])
        try:
            return asyncio.run(asyncio.wait_for(main(), 20))
        finally:
            writer.close()

    def test_subscribes_to_depth_and_files_only_subscribed_snapshots_without_the_key(self):
        data = depth_data(76000, 76001, 150, 50, volume=10)
        server = FakeOpenAlgo(messages=[
            {"type": "market_data", "symbol": "SILVERM", "exchange": "MCX", "mode": 3, "data": data},
            {"type": "market_data", "symbol": SYMBOL, "exchange": "MCX", "mode": 3, "data": data},
            {"type": "market_data", "symbol": SYMBOL, "exchange": "MCX", "mode": 3, "data": data}])
        self.assertEqual(self.session(server, "secret-key-123"), "stopped")
        auth, subscribe = server.seen
        self.assertEqual(auth, {"action": "authenticate", "api_key": "secret-key-123"})
        self.assertEqual((subscribe["action"], subscribe["mode"], subscribe["depth"]), ("subscribe", "Depth", 5))
        self.assertEqual(subscribe["symbols"], [{"exchange": "MCX", "symbol": SYMBOL}])
        rows = list(tick_store.read("mcx", SYMBOL))
        self.assertEqual(len(rows), 2)
        self.assertEqual(tick_store.symbols("mcx"), [SYMBOL])
        for path in Path(self.temp.name).rglob("*"):
            if path.is_file():
                body = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
                self.assertNotIn(b"secret-key-123", body)
        self.assertEqual(mcx_feed.read_status()["state"], "streaming")

    def test_a_refused_key_is_an_error_not_silence(self):
        with self.assertRaisesRegex(PermissionError, "Invalid API key"):
            self.session(FakeOpenAlgo(), "wrong")

    def test_no_connection_or_closed_market_never_connects(self):
        stop = threading.Event()
        with patch.object(mcx_feed.broker, "connection", return_value=None):
            mcx_feed.run(stop, sleep=lambda seconds: stop.set())
        self.assertEqual(mcx_feed.read_status()["state"], "not_configured")
        stop = threading.Event()
        with patch.object(mcx_feed.broker, "connection", return_value={"host": "http://127.0.0.1:5000", "apikey": "k"}), \
                patch.object(mcx_feed, "collecting_hours", return_value=False), \
                patch.object(mcx_feed, "Session", side_effect=AssertionError("must not connect")):
            mcx_feed.run(stop, sleep=lambda seconds: stop.set())
        self.assertEqual(mcx_feed.read_status()["state"], "waiting_market")

    def test_hours_and_addresses(self):
        self.assertTrue(mcx_feed.collecting_hours(datetime(2026, 11, 30, 23, 50, tzinfo=IST)))  # winter close 23:55
        self.assertFalse(mcx_feed.collecting_hours(datetime(2026, 11, 28, 12, 0, tzinfo=IST)))  # Saturday
        self.assertFalse(mcx_feed.collecting_hours(datetime(2026, 11, 30, 8, 0, tzinfo=IST)))
        self.assertEqual(mcx_feed.ws_url("http://127.0.0.1:5000"), "ws://127.0.0.1:8765")
        self.assertEqual(mcx_feed.ws_url("https://algo.example.com"), "wss://algo.example.com/ws")


def write_days(days, strength, seed=7, symbol=SYMBOL):
    """`days` weekdays of one snapshot a minute (300 minutes a day); `strength` bps per minute of planted signal."""
    rng = np.random.default_rng(seed)
    writer = tick_store.Writer("mcx")
    day = datetime(2026, 9, 1, 9, 0, tzinfo=IST)
    written = 0
    while written < days:
        if day.weekday() < 5:
            mid, volume = 76000., 0.
            for minute in range(300):
                imbalance = rng.uniform(-1, 1)
                volume += rng.integers(1, 20)
                writer.write(symbol, 3, depth_data(mid - 1, mid + 1, 100 * (1 + imbalance), 100 * (1 - imbalance), volume),
                             ms(day + timedelta(minutes=minute)))
                mid *= 1 + (strength * imbalance + rng.normal(0, 3)) / 10000
            written += 1
        day += timedelta(days=1)
    writer.close()
    tick_store.compact(ms(datetime(2027, 1, 1, tzinfo=IST)))


class DelayedTestTests(FolderCase):
    def test_parser_reads_stream_and_rest_depth_shapes(self):
        stream = depth.snapshot({"r": 1, "d": depth_data(100, 101, 300, 100)})
        rest = depth.snapshot({"r": 1, "d": {"bids": [{"price": 100, "quantity": 300}], "asks": [{"price": 101, "quantity": 100}]}})
        self.assertAlmostEqual(stream["imbalance_top"], .5)
        self.assertAlmostEqual(rest["imbalance_5"], .5)
        self.assertIsNone(depth.snapshot({"r": 1, "d": depth_data(101, 100)}))  # crossed book is rejected

    def test_too_few_days_only_collects_and_keeps_orders_locked(self):
        write_days(5, 15)
        report = depth.run()
        self.assertEqual((report["stage"], report["days"]), ("collecting", 5))
        self.assertFalse(report["fast_orders"]["allowed"])
        self.assertIn("5 of 20", report["fast_orders"]["reason"])
        self.assertEqual(depth.read_report()["stage"], "collecting")

    def test_labels_never_cross_the_trading_day(self):
        write_days(2, 0)
        bars = depth.features(depth.minute_bars(tick_store.read("mcx", SYMBOL)))
        moves = depth.labels(bars, 15)
        last = bars.groupby("date").tail(15).index
        self.assertTrue(moves.loc[last].isna().all())
        self.assertTrue(moves.drop(last).notna().all())

    def test_a_planted_order_book_signal_is_found_and_random_books_are_not(self):
        write_days(42, 15)
        found = depth.run()
        self.assertEqual(found["stage"], "final")
        five = found["contracts"]["GOLDM"]["horizons"]["5"]
        self.assertGreater(five["hit_rate"], 55)
        self.assertTrue(found["edge_proven"])
        self.assertTrue(found["fast_orders"]["allowed"])
        self.assertIn("GOLDM 5 min", found["passed"])

    def test_random_books_fail_the_final_test(self):
        write_days(42, 0, seed=8)
        report = depth.run()
        self.assertEqual(report["stage"], "final")
        self.assertFalse(report["edge_proven"])
        self.assertFalse(report["fast_orders"]["allowed"])
        self.assertTrue(all(abs(r["lean_accuracy"] - 50) < 3 for r in report["contracts"]["GOLDM"]["horizons"].values()))


if __name__ == "__main__":
    unittest.main()
