"""Kotak Neo adapter: encrypted credentials, TOTP, contract choice, the depth worker (fake SDK) and supervision."""
import asyncio
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

# Establish the project's scratch environment before importing application modules (see test_autopilot).
from test_forex_focus import request, server

from app import depth_research as depth, kotak_feed, kotak_worker, mcx_feed, tick_store

GOOD = {"consumer_key": "abcdEFGH1234-key", "mobile_number": "9876543210", "ucc": "AB123",
        "mpin": "246810", "totp_secret": "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"}


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"CANDLECAST_KOTAK_FILE": str(root / "kotak.dat"),
                                           "CANDLECAST_TICK_DIR": str(root / "ticks"),
                                           "CANDLECAST_KOTAK_PYTHON": sys.executable})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()


class CredentialTests(Case):
    def test_totp_matches_rfc_6238(self):
        secret = GOOD["totp_secret"]  # base32 of "12345678901234567890"
        self.assertEqual([kotak_feed.totp(secret, at) for at in (59, 1111111109, 1234567890)],
                         ["287082", "081804", "005924"])

    def test_saved_details_are_encrypted_and_never_shown(self):
        view = kotak_feed.save(GOOD)
        raw = Path(os.environ["CANDLECAST_KOTAK_FILE"]).read_bytes()
        for secret in ("246810", GOOD["totp_secret"], GOOD["consumer_key"]):
            self.assertNotIn(secret.encode(), raw)
            self.assertNotIn(secret, json.dumps(view))
        self.assertEqual((view["configured"], view["mobile_hint"], view["ucc"]), (True, "…3210", "AB123"))
        self.assertEqual(kotak_feed.credentials()["mobile_number"], "+919876543210")
        self.assertFalse(kotak_feed.forget()["configured"])
        self.assertIsNone(kotak_feed.credentials())

    def test_bad_details_are_refused_before_saving(self):
        for key, value in (("mpin", "12a4"), ("totp_secret", "not base32!"), ("mobile_number", "123")):
            with self.assertRaises(ValueError):
                kotak_feed.save({**GOOD, key: value})
        self.assertFalse(kotak_feed.configured())

    def test_error_texts_lose_every_saved_secret(self):
        kotak_feed.save(GOOD)
        self.assertEqual(kotak_worker.scrub("bad mpin 246810 for AB123"), "bad mpin *** for ***")


class ContractTests(unittest.TestCase):
    rows = [
        {"pSymbol": "1", "pSymbolName": "GOLDM", "pOptionType": "XX", "pExpiryDate": "03Dec2026", "pTrdSymbol": "GOLDM26DECFUT"},
        {"pSymbol": "2", "pSymbolName": "GOLDM", "pOptionType": "XX", "pExpiryDate": "05Jan2027", "pTrdSymbol": "GOLDM27JANFUT"},
        {"pSymbol": "3", "pSymbolName": "GOLDM", "pOptionType": "CE", "pExpiryDate": "01Dec2026"},
        {"pSymbol": "4", "pSymbolName": "GOLD", "pOptionType": "XX", "pExpiryDate": "04Dec2026"},
    ]

    def test_front_month_of_exactly_this_base_with_roll_days(self):
        chosen = kotak_worker.front_month(self.rows, "GOLDM", date(2026, 11, 28))
        self.assertEqual((chosen["token"], chosen["symbol"]), ("1", "GOLDM03DEC26FUT"))
        rolled = kotak_worker.front_month(self.rows, "GOLDM", date(2026, 12, 1))  # 2 days left: next month
        self.assertEqual(rolled["token"], "2")
        self.assertEqual(depth.base_of(chosen["symbol"]), "GOLDM")
        with self.assertRaises(LookupError):
            kotak_worker.front_month(self.rows, "GOLDPETAL", date(2026, 11, 28))
        with self.assertRaisesRegex(LookupError, "No data found"):  # the SDK's no-match reply is a dict
            kotak_worker.front_month({"message": "No data found with the given search information."}, "GOLDM",
                                     date(2026, 11, 28))

    def test_login_uses_totp_then_mpin(self):
        calls = []

        class FakeNeo:
            def __init__(self, **kwargs):
                calls.append(("init", kwargs))

            def totp_login(self, **kwargs):
                calls.append(("totp_login", kwargs))

            def totp_validate(self, **kwargs):
                calls.append(("totp_validate", kwargs))
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CANDLECAST_KOTAK_FILE": temp + "/k.dat"}):
            kotak_feed.save(GOOD)
            kotak_worker.login(FakeNeo)
        self.assertEqual([c[0] for c in calls], ["init", "totp_login", "totp_validate"])
        self.assertEqual(calls[0][1], {"consumer_key": GOOD["consumer_key"], "environment": "prod"})
        self.assertEqual(len(calls[1][1]["totp"]), 6)
        self.assertEqual(calls[2][1], {"mpin": "246810"})


class FakeToken:
    def __init__(self, segment, token):
        self.segment, self.token = segment, token


class FakeScrip:
    def __init__(self, token, price):
        self.instrument_token, self.price = token, price

    def model_dump(self):
        return {"instrument_token": self.instrument_token, "last_traded_price": self.price, "volume_traded_today": 10,
                "total_buy_quantity": 300, "total_sell_quantity": 100, "open_interest": float("nan"),
                "buy": [{"price": self.price - 1, "quantity": 30, "orders": 2}],
                "sell": [{"price": self.price + 1, "quantity": 10, "orders": 1}]}


class FakeSocket:
    def __init__(self, messages, full_depth=True):
        self.messages, self.full_depth, self.subscribed, self.closed = list(messages), full_depth, [], False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def subscribe_full_depth(self, tokens):
        if not self.full_depth:
            raise RuntimeError("full depth not allowed")
        self.subscribed.append(("full", [t.token for t in tokens]))

    async def subscribe_depth(self, tokens):
        self.subscribed.append(("depth", [t.token for t in tokens]))

    async def close(self):
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.closed:
            raise StopAsyncIteration
        if self.messages:
            await asyncio.sleep(0)
            return self.messages.pop(0)
        await asyncio.sleep(.05)
        return object()


class WorkerTests(Case):
    def run_worker(self, socket, stop_after):
        class Client:
            def create_websocket(self):
                return socket
        stop = threading.Event()
        worker = kotak_worker.Worker(Client(), stop, hours=lambda: True, types=(FakeScrip, FakeToken))
        original = worker.writer.write

        def write(*args, **kwargs):
            original(*args, **kwargs)
            if worker.writer.written >= stop_after:
                stop.set()
        worker.writer.write = write
        chosen = [{"base": "GOLDM", "token": "11", "symbol": "GOLDM03DEC26FUT", "expiry": "2026-12-03"}]
        outcome = asyncio.run(asyncio.wait_for(worker.run(chosen), 20))
        worker.writer.close()
        return outcome

    def test_full_depth_snapshots_are_filed_and_understood(self):
        socket = FakeSocket([FakeScrip("99", 1.), FakeScrip("11", 76000.), FakeScrip("11", 76002.)])
        self.assertEqual(self.run_worker(socket, 2), "stopped")
        self.assertEqual(socket.subscribed, [("full", ["11"])])
        rows = list(tick_store.read("mcx", "GOLDM03DEC26FUT"))
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]["d"]["open_interest"])  # NaN stored as null
        snap = depth.snapshot(rows[0])
        self.assertEqual((snap["bid"], snap["ask"], snap["ltp"]), (75999., 76001., 76000.))
        self.assertAlmostEqual(snap["book_pressure"], .5)
        self.assertEqual(kotak_feed.read_status()["mode"], "kotak_full_depth")

    def test_falls_back_to_five_level_depth(self):
        socket = FakeSocket([FakeScrip("11", 76000.)], full_depth=False)
        self.run_worker(socket, 1)
        self.assertEqual(socket.subscribed, [("depth", ["11"])])
        self.assertEqual(tick_store.read("mcx", "GOLDM03DEC26FUT").__next__()["mode"], "kotak_depth")


class SupervisionTests(Case):
    def test_worker_process_stops_when_its_stdin_closes(self):
        process = mcx_feed.KotakProcess([sys.executable, "-c", "import sys\nfor _ in sys.stdin: pass"])
        with patch.object(mcx_feed.outbound, "record") as record:
            process.start()
            self.assertTrue(process.running())
            process.stop()
        self.assertFalse(process.running())
        self.assertEqual(record.call_args.args[3], "success")

    def test_saved_kotak_details_take_over_the_feed_in_market_hours(self):
        kotak_feed.save(GOOD)
        stop = threading.Event()

        class FakeProcess:
            started = 0

            def running(self):
                return False

            def reap(self):
                return None

            def start(self):
                FakeProcess.started += 1

            def stop(self):
                pass
            retry_at = 0.
        with patch.object(mcx_feed, "collecting_hours", return_value=True), \
                patch.object(mcx_feed.broker, "connection", side_effect=AssertionError("OpenAlgo must not be used")):
            mcx_feed.run(stop, sleep=lambda seconds: stop.set(), kotak=FakeProcess())
        self.assertEqual(FakeProcess.started, 1)
        self.assertEqual(mcx_feed.read_status()["source"], "kotak")


class ApiTests(Case):
    def test_only_the_owner_changes_kotak_and_secrets_never_come_back(self):
        async def exercise():
            with patch.object(server.auth, "status", return_value={"user": {"role": "member"}}):
                status, _ = await request("POST", "/api/kotak", GOOD)
                self.assertEqual(status, 403)
            with patch.object(server.auth, "status", return_value={"user": {"role": "owner"}}):
                status, body = await request("POST", "/api/kotak", GOOD)
                self.assertEqual(status, 200)
                status, body = await request("GET", "/api/kotak")
                self.assertEqual(status, 200)
                self.assertTrue(body["configured"])
                for secret in ("246810", GOOD["totp_secret"], GOOD["consumer_key"]):
                    self.assertNotIn(secret, json.dumps(body))
                status, body = await request("POST", "/api/kotak", {**GOOD, "mpin": "x"})
                self.assertEqual(status, 400)
        asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
