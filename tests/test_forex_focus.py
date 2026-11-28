r"""Regression checks for the three-pair boundary, the day, the AI Analyst's pasted answers and Paper Trading; no
downloads or real databases are used.

Run: .venv\Scripts\python -m unittest discover -s tests -v
"""
import asyncio
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import pandas as pd
import numpy as np

_scratch = tempfile.TemporaryDirectory(prefix="candlecast-focus-")
os.environ["CANDLECAST_MARKET_DIR"] = _scratch.name
os.environ["CANDLECAST_MODELS_DIR"] = os.path.join(_scratch.name, "models")
os.environ["CANDLECAST_PREVIEW"] = "1"
os.environ["CANDLECAST_MONGO_URI"] = ""  # accounts in the scratch trading.db, never the real MongoDB
os.environ["CANDLECAST_BROKER_FILE"] = os.path.join(_scratch.name, "broker.json")

from app import (ai_analyst, auth, broker, db, fetch, local_backup, memory_db, monitor, outbound, overview,  # noqa: E402
                 pair_model, paper, quality, scorekeeper, server, train)
from app.days import IST, called_day, final_day, freeze_time  # noqa: E402

PAIRS = {"XAUUSD", "EURUSD", "GBPUSD"}
DISABLED = {"USDINR", "EURINR", "GBPINR", "JPYINR", "NIFTY 50", "RELIANCE"}


def tearDownModule():
    _scratch.cleanup()


async def raw_request(method, url, body=None, cookie=None):
    """Call the actual ASGI app, including routing, validation and feature dependencies: (status, JSON, headers)."""
    parsed = urlsplit(url)
    payload = json.dumps(body).encode() if body is not None else b""
    messages = []
    headers = [(b"content-type", b"application/json")] + ([(b"cookie", cookie.encode())] if cookie else [])

    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}

    async def send(message):
        messages.append(message)

    await server.app({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": parsed.path, "raw_path": parsed.path.encode(),
        "query_string": parsed.query.encode(), "root_path": "",
        "headers": headers, "client": ("127.0.0.1", 1), "server": ("test", 80),
    }, receive, send)
    start = next(m for m in messages if m["type"] == "http.response.start")
    data = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], json.loads(data), [(k.decode(), v.decode()) for k, v in start.get("headers", [])]


async def request(method, url, body=None, signed_in=True):
    """raw_request as a signed-in owner (or not): (status, JSON)."""
    with patch.object(auth, "allowed", return_value=True) if signed_in else ExitStack():
        status, data, _ = await raw_request(method, url, body)
    return status, data


def app_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.executescript(db.SCHEMA)
    return conn


def memory() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.executescript(memory_db.SCHEMA)
    return conn


class FocusPolicyTests(unittest.TestCase):
    def test_provider_requests_are_limited_to_three_feeds(self):
        with patch.object(fetch.mt5_feed, "bars", return_value=pd.DataFrame()) as provider:
            for symbol in ("USDINR", "RELIANCE", "^GSPC", "^IXIC", "BZ=F", "^TNX", "DX-Y.NYB", "GC=F", "EURUSD=X"):
                with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                    fetch.download(symbol, "1h", "max")
            provider.assert_not_called()
            for symbol in PAIRS:
                fetch.download(symbol, "15m", "5d")
            self.assertEqual({call.args[0] for call in provider.call_args_list}, PAIRS)
            self.assertEqual(provider.call_count, 3)

    def test_mt5_server_time_becomes_utc_across_summer_time(self):
        from app import mt5_feed
        # MetaQuotes-Demo keeps Cyprus time: 12:00 there is 09:00 UTC in July (UTC+3), 10:00 UTC in January (UTC+2)
        july, january = datetime(2025, 7, 15, 12), datetime(2025, 1, 15, 12)
        server = [int(july.replace(tzinfo=timezone.utc).timestamp()), int(january.replace(tzinfo=timezone.utc).timestamp())]
        self.assertEqual(list(mt5_feed.utc_ms(server)),
                         [int(datetime(2025, 7, 15, 9, tzinfo=timezone.utc).timestamp() * 1000),
                          int(datetime(2025, 1, 15, 10, tzinfo=timezone.utc).timestamp() * 1000)])
        self.assertEqual(len(mt5_feed.utc_ms([])), 0)

    def test_full_refresh_reuses_hourly_data_for_daily_candles(self):
        conn = app_db()
        with patch.object(fetch, "connect", return_value=conn), \
             patch.object(fetch, "migrate_source", return_value=True), \
             patch.object(fetch, "refresh", return_value=1) as refresh, \
             patch.object(fetch, "rebuild_daily", return_value=1) as daily:
            fetch.main(["1d", "15m", "1h"])
        self.assertEqual(refresh.call_count, 6)  # three pairs x (15m + 1h), no second 1h provider pass
        self.assertEqual(daily.call_count, 3)
        self.assertEqual({call.args[2] for call in refresh.call_args_list}, {"15m", "1h"})

    def test_legacy_environment_cannot_reenable_other_work(self):
        for old_focus in ("", "USDINR,RELIANCE", "XAUUSD,EURUSD,GBPUSD,JPYINR"):
            with self.subTest(old_focus=old_focus):
                env = {**os.environ, "CANDLECAST_FOCUS": old_focus, "CANDLECAST_LEARN": "1", "CANDLECAST_NARAD": "1"}
                output = subprocess.check_output([
                    sys.executable, "-c", "import json; from app.config import *; "
                    "print(json.dumps([list(TICKERS), list(MARKETS)]))",
                ], env=env, text=True)
                pairs, markets = json.loads(output)
                self.assertEqual(set(pairs), PAIRS)
                self.assertEqual(markets, ["forex"])

    def test_disabled_symbols_never_reach_price_downloads(self):
        with patch.object(fetch, "download") as download, patch.object(fetch, "rebuild_daily") as daily:
            for symbol in DISABLED | {"AUDUSD", "BTCUSD", "ANYTHING"}:
                with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                    fetch.refresh(None, symbol, "15m")
            download.assert_not_called()
            daily.assert_not_called()

    def test_removed_workers_cannot_be_launched_as_python_modules(self):
        for name in ("narad", "knowledge", "keeper", "download_nse", "download_yahoo", "backtest",
                     # renamed on 2026-11-22, and the AI writers the app no longer runs
                     "autolearn", "chanakya", "chitragupta", "drona_call", "trikal", "krishna", "knowledge_db",
                     "teacher", "agy_cli", "codex_cli", "claude_cli"):
            with self.subTest(module=name):
                self.assertIsNone(importlib.util.find_spec(f"app.{name}"))

    def test_server_starts_only_active_workers(self):
        async def startup():
            async with server.lifespan(server.app):
                pass

        with ExitStack() as stack:
            stack.enter_context(patch.object(server, "PREVIEW", False))
            stack.enter_context(patch.object(server, "keep_awake"))
            threads = stack.enter_context(patch("threading.Thread"))
            stopped = stack.enter_context(patch.object(server.autopilot, "stop"))
            archive_stop = stack.enter_context(patch.object(server.prediction_archive, "_stop"))
            # The automatic paper trader (2026-11-28) starts its own position monitor from the lifespan.
            auto_trader = importlib.import_module("app.auto_trader")
            auto_start = stack.enter_context(patch.object(auto_trader, "start_worker"))
            auto_stop = stack.enter_context(patch.object(auto_trader, "_stop"))
            starts = {name: stack.enter_context(patch.object(getattr(server, name), "start"))
                      for name in ("chart_model", "scorekeeper", "pair_model", "final_prediction", "ai_review",
                                   "ai_auto", "paper", "cloud", "monitor", "live", "autopilot", "prediction_archive")}
            asyncio.run(startup())
            for name, start in starts.items():
                self.assertEqual(start.call_count, 1, name)
            threads.assert_not_called()
            stopped.assert_called_once()
            archive_stop.set.assert_called_once()
            auto_start.assert_called_once()
            auto_stop.set.assert_called_once()
        self.assertTrue({"knowledge", "narad", "keeper", "backtest_auto", "ai_analyst"}.isdisjoint(monitor.THREADS))

    def test_api_rejects_disabled_symbols_before_database_access(self):
        with patch.object(server, "connect", side_effect=AssertionError("database should not be opened")):
            for symbol in DISABLED:
                for endpoint in ("candles", "history"):
                    status, _ = asyncio.run(request("GET", f"/api/{endpoint}?symbol={symbol.replace(' ', '%20')}&minutes=15"))
                    self.assertEqual(status, 404, (endpoint, symbol))
                status, _ = asyncio.run(request("POST", "/api/predict", {
                    "symbol": symbol, "market": "forex", "minutes": 15, "candles": [{"time": 1}],
                }))
                self.assertEqual(status, 404, symbol)
                status, _ = asyncio.run(request("POST", "/api/paper/order", {"symbol": symbol, "side": "buy", "lots": 1}))
                self.assertEqual(status, 404, symbol)
            status, _ = asyncio.run(request("GET", "/api/models?market=stocks"))
            self.assertEqual(status, 400)

    def test_disabled_and_renamed_api_routes_are_gone(self):
        cases = [
            ("GET", "/api/news", None), ("GET", "/api/readers", None),
            ("GET", "/api/writers", None), ("GET", "/api/teacher/status", None),
            ("GET", "/api/data/summary", None), ("GET", "/api/data/bars?interval=1d&symbol=RELIANCE", None),
            ("GET", "/api/backtest", None), ("POST", "/api/backtest/resume", None),
            ("POST", "/api/backtest/run", {}), ("POST", "/api/backtest/auto", {"on": True}),
            ("POST", "/api/data/sync", None), ("POST", "/api/teacher/ask", {"question": "RELIANCE"}),
            ("POST", "/api/keys", {"provider": "gemini", "key": "test"}),
            ("GET", "/api/trikal", None), ("GET", "/api/sanjay", None), ("GET", "/api/world", None),
            ("GET", "/api/krishna", None), ("POST", "/api/krishna/review", None), ("GET", "/api/teacher/lesson/1", None),
        ]
        for method, url, body in cases:
            with self.subTest(url=url):
                status, data = asyncio.run(request(method, url, body))
                self.assertIn(status, (404, 405))
                self.assertIn("detail", data)

    def test_paper_reset_needs_its_confirm_word(self):
        with patch.object(paper, "reset", side_effect=AssertionError("reset without confirm")):
            status, _ = asyncio.run(request("POST", "/api/paper/reset", {"confirm": "yes"}))
        self.assertEqual(status, 400)


class OutboundAuditTests(unittest.TestCase):
    """The audit proves the boundary without ever retaining a credential, payload, query or raw reply."""

    def setUp(self):
        conn = memory_db.connect()
        with conn:
            conn.execute("DELETE FROM outbound_api_log")
        conn.close()

    def test_allowed_and_blocked_market_data_calls_are_audited_and_redacted(self):
        with patch.object(fetch.mt5_feed, "bars", return_value=pd.DataFrame()) as provider:
            fetch.download("XAUUSD", "15m", "5d")
            unsafe = "https://outside.example/candles?apikey=DO-NOT-STORE"
            with self.assertRaises(ValueError):
                fetch.download(unsafe, "15m", "5d")
        provider.assert_called_once()
        events = outbound.recent()
        allowed = next(event for event in events if event["outcome"] == "success")
        blocked = next(event for event in events if event["outcome"] == "blocked")
        self.assertEqual((allowed["target"], allowed["meta"]["symbol"], allowed["meta"]["rows"]),
                         ("XAUUSD", "XAUUSD", 0))
        self.assertEqual(blocked["target"], "<redacted-invalid-target>")
        serialized = json.dumps(events)
        self.assertNotIn("DO-NOT-STORE", serialized)
        self.assertNotIn("outside.example", serialized)
        self.assertEqual(provider.call_count, 1)

    def test_provider_errors_store_only_the_exception_class(self):
        with patch.object(fetch.mt5_feed, "bars", side_effect=RuntimeError("private provider reply TOKEN-123")):
            with self.assertRaises(RuntimeError):
                fetch.download("EURUSD", "1h", "5d")
        event = outbound.recent(1)[0]
        self.assertEqual((event["outcome"], event["status"], event["target"]),
                         ("error", "RuntimeError", "EURUSD"))
        self.assertNotIn("TOKEN-123", json.dumps(event))

    def test_openalgo_rejection_is_an_error_and_url_secrets_are_absent(self):
        class Reply:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"status": "error", "message": "private reply SECRET-456"}).encode()

        connection = {
            "host": "https://user:password@openalgo.local:5000/private?token=QUERY-789",
            "apikey": "APIKEY-0123456789",
        }
        with patch.object(broker, "connection", return_value=connection), \
             patch.object(broker.urllib.request, "urlopen", return_value=Reply()):
            with self.assertRaises(broker.BrokerError):
                broker._post("ping", {"account": "BODY-SECRET"})
        event = outbound.recent(1)[0]
        self.assertEqual((event["outcome"], event["status"], event["target"]),
                         ("error", "provider_rejected", "https://openalgo.local:5000/api/v1/ping"))
        serialized = json.dumps(event)
        for secret in ("password", "QUERY-789", "APIKEY-0123456789", "BODY-SECRET", "SECRET-456"):
            self.assertNotIn(secret, serialized)
        self.assertEqual(outbound.openalgo_target("http://host.example:bad/path?token=secret", "status"),
                         "http://configured-host/api/v1/status")

    def test_r2_proxy_does_not_log_bucket_or_arguments(self):
        class FakeS3:
            def put_object(self, **kwargs):
                return {"ETag": "private raw reply"}

        result = outbound.AuditedS3(FakeS3()).put_object(
            Bucket="secret-bucket", Key="signed/private/path", Body=b"BODY-SECRET")
        self.assertIn("ETag", result)
        event = outbound.recent(1)[0]
        self.assertEqual((event["service"], event["operation"], event["target"], event["outcome"]),
                         ("cloudflare_r2", "put_object", "Cloudflare R2", "success"))
        serialized = json.dumps(event)
        for secret in ("secret-bucket", "signed/private/path", "BODY-SECRET", "private raw reply"):
            self.assertNotIn(secret, serialized)

        outbound.record("future_service", "request", "https://service.example/SIGNED-PATH?token=QUERY-SECRET",
                        "success")
        generic = outbound.recent(1)[0]
        self.assertEqual(generic["target"], "https://service.example")
        self.assertNotIn("SIGNED-PATH", json.dumps(generic))
        self.assertNotIn("QUERY-SECRET", json.dumps(generic))

    def test_retention_is_bounded_and_monitor_survives_audit_db_failure(self):
        with patch.object(outbound, "MAX_EVENTS", 3):
            for number in range(5):
                self.assertTrue(outbound.record("test", "call", f"target-{number}", "success"))
        self.assertEqual(len(outbound.recent(20)), 3)
        with patch.object(outbound, "connect", side_effect=sqlite3.OperationalError("private path")):
            view = outbound.view()
            findings = monitor._outbound()
        self.assertFalse(view["available"])
        self.assertEqual(view["events"], [])
        self.assertEqual(findings[0]["area"], "Outbound API")
        self.assertIn("unavailable", findings[0]["message"])


class ProductionSafetyTests(unittest.TestCase):
    def test_public_health_check_reads_both_databases_without_auth(self):
        status, body, _ = asyncio.run(raw_request("GET", "/healthz"))
        self.assertEqual(status, 200)
        self.assertEqual(body, {"status": "ok"})

    def test_production_session_cookie_is_secure_http_only_and_strict(self):
        response = server.Response()
        with patch.object(server, "PRODUCTION", True):
            server._session(response, ("signed-value", 60))
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("secure", cookie)
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)

    def test_local_database_backup_is_consistent_and_verified(self):
        with tempfile.TemporaryDirectory(prefix="candlecast-backup-test-") as folder:
            root = Path(folder)
            source, destination = root / "source.db", root / "backups"
            conn = sqlite3.connect(source)
            conn.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, symbol TEXT)")
            conn.executemany("INSERT INTO calls(symbol) VALUES (?)", [("XAUUSD",), ("EURUSD",), ("GBPUSD",)])
            conn.commit()
            conn.close()
            with patch.object(local_backup, "BACKUP_DIR", destination), \
                 patch.object(local_backup, "STATUS", destination / "backup-status.json"), \
                 patch.object(local_backup, "DATABASES", (source,)):
                archive = local_backup.once()
                self.assertTrue(archive.is_file())
                self.assertEqual(local_backup.verify(archive), [])
                self.assertTrue(local_backup.healthy())


class DayTests(unittest.TestCase):
    def test_a_day_runs_0930_to_0930_ist_and_friday_runs_to_monday(self):
        idx = pd.DatetimeIndex(["2026-11-19 04:00", "2026-11-20 03:00",   # Thursday's day: 09:30 to 09:30 IST
                                "2026-11-20 04:00", "2026-11-20 21:00",   # Friday's…
                                "2026-11-22 22:00", "2026-11-23 03:00",   # …runs through Sunday night to Monday 09:30
                                "2026-11-23 04:00"], tz="UTC")            # Monday's
        hourly = pd.DataFrame({"open": range(7), "high": range(7), "low": range(7), "close": range(7),
                               "volume": [0] * 7}, index=idx, dtype=float)
        daily = fetch.daily_from_hourly(hourly)
        self.assertEqual([str(t) for t in daily.index], ["2026-11-19 04:00:00+00:00", "2026-11-20 04:00:00+00:00",
                                                          "2026-11-23 04:00:00+00:00"])
        self.assertEqual(list(daily["close"]), [1.0, 5.0, 6.0])  # Friday closes at Monday 09:30's price
        self.assertEqual(list(daily["open"]), [0.0, 2.0, 6.0])

    def test_a_day_is_final_at_0945_on_the_next_weekday(self):
        self.assertFalse(final_day("2026-11-20", datetime(2026, 11, 22, 23, 0, tzinfo=IST)))  # Friday, on Sunday
        self.assertFalse(final_day("2026-11-20", datetime(2026, 11, 23, 9, 44, tzinfo=IST)))
        self.assertTrue(final_day("2026-11-20", datetime(2026, 11, 23, 9, 45, tzinfo=IST)))
        self.assertEqual(called_day("2026-11-20"), "2026-11-23")
        self.assertEqual(freeze_time("2026-11-20"), datetime(2026, 11, 23, 11, 0, tzinfo=IST))

    def test_old_daily_candles_are_kept_aside_and_rebuilt_once(self):
        conn = app_db()
        old = int(datetime(2026, 11, 19, tzinfo=timezone.utc).timestamp() * 1000)
        conn.execute("INSERT INTO candles VALUES ('EURUSD', '1d', ?, 1, 1, 1, 1, 0)", (old,))
        start = int(datetime(2026, 11, 19, 4, tzinfo=timezone.utc).timestamp() * 1000)
        for h in range(24):
            conn.execute("INSERT INTO candles VALUES ('EURUSD', '1h', ?, 1.1, 1.2, 1.0, ?, 0)",
                         (start + h * 3_600_000, 1.1 + h / 1000))
        conn.commit()
        fetch.migrate_daily(conn)
        fetch.migrate_daily(conn)  # a second run changes nothing
        rows = conn.execute("SELECT interval, ts, close FROM candles WHERE interval LIKE '1d%' ORDER BY interval").fetchall()
        self.assertEqual(rows, [("1d", start, 1.1 + 23 / 1000), (fetch.OLD_DAILY, old, 1.0)])


class MemoryRenameTests(unittest.TestCase):
    def test_old_model_keys_and_log_are_renamed_not_deleted(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript("""
            CREATE TABLE signals (model TEXT, symbol TEXT, as_of TEXT, prob_up REAL, detail TEXT,
                                  created_at TEXT DEFAULT (datetime('now')), PRIMARY KEY (model, symbol, as_of));
            CREATE TABLE scores (model TEXT, ref TEXT, symbol TEXT, session TEXT, said REAL, confidence REAL,
                                 move REAL, market REAL, outcome REAL, hit INTEGER, scored_at TEXT,
                                 PRIMARY KEY (model, ref, symbol));
            CREATE TABLE krishna_log (id INTEGER PRIMARY KEY, kind TEXT, area TEXT, message TEXT, at TEXT);
            INSERT INTO signals VALUES ('trikal', 'EURUSD', '2026-11-19', 0.6,
                                        '{"sanjay": 0.5, "chanakya": 0.6, "drona": 0.7, "drona_first": true}', NULL);
            INSERT INTO signals VALUES ('sanjay', 'EURUSD', '2026-11-19', 0.5, '{}', NULL);
            INSERT INTO scores VALUES ('drona_call', 'signal:2026-11-18', 'EURUSD', '2026-11-19', 0.2, 0.2, 0.01, 0, 0.01, 1, NULL);
            INSERT INTO krishna_log VALUES (1, 'fixed', 'Chanakya', 'restarted', NULL);
        """)
        memory_db._rename(conn)
        memory_db._rename(conn)
        self.assertEqual(json.loads(conn.execute("SELECT detail FROM signals WHERE model = 'final'").fetchone()[0]),
                         {"chart": 0.5, "pairs": 0.6, "ai": 0.7, "ai_first": True})
        self.assertEqual({m for m, in conn.execute("SELECT model FROM signals")}, {"final", "chart"})
        self.assertEqual(conn.execute("SELECT model FROM scores").fetchone()[0], "ai")
        self.assertEqual(conn.execute("SELECT area FROM monitor_log").fetchone()[0], "Pair Moves Model")

    def test_unscored_calls_of_the_old_day_are_parked_once(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(memory_db.SCHEMA)
        conn.execute("INSERT INTO signals (model, symbol, as_of, prob_up) VALUES ('chart', 'EURUSD', '2026-11-20', 0.6)")
        conn.execute("INSERT INTO signals (model, symbol, as_of, prob_up) VALUES ('chart', 'EURUSD', '2026-11-18', 0.6)")
        conn.execute("INSERT INTO scores (model, ref, symbol, session, said, confidence, move, market, outcome, hit) "
                     "VALUES ('chart', 'signal:2026-11-18', 'EURUSD', '2026-11-19', 0.2, 0.2, 0.01, 0, 0.01, 1)")
        conn.commit()  # connect() parks right after opening, with nothing pending
        memory_db._park(conn)
        conn.execute("INSERT INTO signals (model, symbol, as_of, prob_up) VALUES ('chart', 'EURUSD', '2026-11-20', 0.4)")
        conn.commit()
        memory_db._park(conn)  # once only: the new day's call stays
        self.assertEqual(sorted(conn.execute("SELECT model, as_of, prob_up FROM signals")),
                         [("chart", "2026-11-18", 0.6), ("chart", "2026-11-20", 0.4), ("chart@2200utc", "2026-11-20", 0.6)])


class StoredDataTests(unittest.TestCase):
    def setUp(self):
        self.appdb = app_db()
        self.mem = memory()
        for symbol in PAIRS | DISABLED:
            for day, price in (("2025-01-06", 100), ("2025-01-07", 102)):
                ts = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp() * 1000)
                self.appdb.execute("INSERT INTO candles VALUES (?, '1d', ?, ?, ?, ?, ?, 1)", (symbol, ts, price, price, price, price))
            for model in ("chart", "pairs", "ai", "final"):
                self.mem.execute("INSERT INTO signals (model, symbol, as_of, prob_up, detail) VALUES (?, ?, '2025-01-06', 0.7, '{}')", (model, symbol))
        self.appdb.commit()
        self.mem.commit()

    def tearDown(self):
        self.appdb.close()
        self.mem.close()

    def test_scoring_ignores_old_instruments_without_deleting_data(self):
        self.assertEqual(scorekeeper.score(self.mem, self.appdb), 4 * len(PAIRS))
        self.assertEqual({s for s, in self.mem.execute("SELECT DISTINCT symbol FROM scores")}, PAIRS)
        self.assertEqual({s for s, in self.appdb.execute("SELECT DISTINCT symbol FROM candles")}, PAIRS | DISABLED)
        self.assertEqual(scorekeeper.score(self.mem, self.appdb), 0)

    def test_old_scores_do_not_affect_overview_or_model_trust(self):
        for i in range(ai_analyst.MIN_CALLS):
            day = f"legacy-{i}"
            for model, p in (("chart", 0.9), ("pairs", 0.9), ("ai", 0.01)):
                self.mem.execute("INSERT INTO signals (model, symbol, as_of, prob_up) VALUES (?, 'USDINR', ?, ?)", (model, day, p))
            self.mem.execute("INSERT INTO scores (model, ref, symbol, session, said, confidence, move, market, outcome, hit) "
                             "VALUES ('ai', ?, 'USDINR', ?, -0.9, 0.9, 0.02, 0, 0.02, 0)", (f"signal:{day}", day))
        self.mem.commit()
        models = overview.models(self.mem, self.appdb)
        self.assertEqual({m["key"] for m in models}, {"chart", "pairs", "ai", "final", "scorekeeper", "paper"})
        self.assertTrue(next(m for m in models if m["key"] == "scorekeeper")["detail"].startswith("0 calls scored"))
        self.assertEqual(scorekeeper.track_record(self.mem), [])
        self.assertTrue(ai_analyst.trusted(self.mem)[0])
        self.assertIn("0 so far", ai_analyst.trusted(self.mem)[1])
        self.assertEqual(monitor._scores(self.mem), [])

    def test_pair_moves_metadata_comes_from_enabled_pairs(self):
        self.mem.execute("UPDATE signals SET as_of = '2099-01-01', prob_up = 0.99, "
                         "detail = '{\"trained_on\": 999, \"cues\": {\"usdinr_ret\": 1}}' WHERE symbol = 'USDINR'")
        self.mem.commit()
        # view() owns its connection; use a separate copy so tearDown can keep its fixture.
        conn = sqlite3.connect(":memory:")
        self.mem.backup(conn)
        with patch.object(pair_model, "connect_memory", return_value=conn):
            result = pair_model.view()
        self.assertEqual({c["symbol"] for c in result["calls"]}, PAIRS)
        self.assertEqual(result["as_of"], "2025-01-06")
        self.assertNotEqual(result["trained_on"], 999)
        self.assertNotIn("usdinr", result["tickers"])
        self.assertEqual(set(result["tickers"]), {"xauusd", "eurusd", "gbpusd"})

    def test_pair_context_uses_past_stored_candles_without_downloads(self):
        prices = {symbol: {"2025-01-06": 100, "2025-01-07": 102, "2025-01-08": 1000} for symbol in PAIRS | DISABLED}
        with patch.object(fetch.mt5_feed, "bars", side_effect=AssertionError("extra API call")):
            context = pair_model.cues(["2025-01-07", "2025-01-08", "2025-01-20"], prices)
        self.assertEqual(set(context.columns), {"date", "xauusd_ret", "eurusd_ret", "gbpusd_ret"})
        for field in ("xauusd_ret", "eurusd_ret", "gbpusd_ret"):
            self.assertTrue(pd.isna(context.iloc[0][field]))  # the previous day has no earlier close
            self.assertAlmostEqual(context.iloc[1][field], .02)  # Jan 8's extreme move must not leak in
            self.assertTrue(pd.isna(context.iloc[2][field]))  # context older than seven days expires
        text = ai_analyst._world(scorekeeper.closes(self.appdb), "2025-01-07")
        for symbol in PAIRS:
            self.assertIn(symbol, text)
        for symbol in DISABLED:
            self.assertNotIn(symbol, text)

    def test_pair_model_can_train_and_predict_with_only_three_pair_inputs(self):
        days = ["2025-01-06", "2025-01-07", "2025-01-08", "2025-01-09", "2025-01-10",
                "2025-01-13", "2025-01-14", "2025-01-15", "2025-01-16", "2025-01-17"]
        prices = {symbol: {day: 100 + (i % 3) for i, day in enumerate(days)} for symbol in PAIRS | DISABLED}
        now = datetime(2025, 1, 20, 10, tzinfo=IST)  # Monday after 09:45: Friday's day is final
        with patch.object(pair_model, "prices", return_value=prices), \
             patch.object(pair_model, "PARAMS", {**pair_model.PARAMS, "num_threads": 1}), \
             patch.object(pair_model, "ROUNDS", 2), patch.object(pair_model, "say"), \
             patch.object(fetch.mt5_feed, "bars", side_effect=AssertionError("extra API call")):
            self.assertEqual(pair_model.call(self.mem, now), 3)
        rows = self.mem.execute("SELECT symbol, prob_up, detail FROM signals WHERE model = 'pairs' AND as_of = '2025-01-17'").fetchall()
        self.assertEqual({row[0] for row in rows}, PAIRS)
        for symbol, probability, detail in rows:
            self.assertTrue(0 <= probability <= 1, symbol)
            self.assertEqual(set(json.loads(detail)["cues"]), {"xauusd_ret", "eurusd_ret", "gbpusd_ret"})

    def test_training_uses_only_enabled_pairs(self):
        for symbol in PAIRS | DISABLED:
            for i in range(100):
                self.appdb.execute("INSERT INTO candles VALUES (?, '15m', ?, 100, 103, 99, ?, 1000)",
                                   (symbol, 1736121600000 + i * 900000, 100 + (i % 10) / 10))
        self.appdb.commit()
        dataset = train.load_dataset(self.appdb, "15m")
        self.assertEqual(set(dataset["symbol"]), PAIRS)
        with self.assertRaises(ValueError):
            train.load_dataset(self.appdb, "15m", "stocks")

    def test_training_metrics_report_the_majority_baseline(self):
        metrics = train.evaluate(np.array([1, 1, 1, 0]), np.array([.8, .7, .4, .3]),
                                 np.array([.01, .01, .01, -.01]))
        self.assertEqual(metrics["accuracy"], 75.0)
        self.assertEqual(metrics["majority_accuracy"], 75.0)
        self.assertEqual(metrics["edge_vs_majority_pp"], 0.0)
        self.assertIn("brier_score", metrics)

    def test_quality_metrics_include_calibration_win_rate_and_drawdown(self):
        calibration = train.calibration(np.array([0, 0, 1, 1]), np.array([.1, .2, .8, .9]))
        self.assertEqual(calibration["calibration_error_pct"], 15.0)
        frame = pd.DataFrame({
            "label": [1, 0, 1], "prob_up": [.8, .8, .8], "next_ret": [.10, -.20, .05],
            "ts": [1, 2, 3], "symbol": ["EURUSD"] * 3,
        })
        metrics = train.quality_metrics(frame)
        self.assertEqual(metrics["accuracy"], 66.67)
        self.assertEqual(metrics["win_rate"], 66.67)
        self.assertEqual(metrics["max_drawdown_pct"], 20.0)
        self.assertEqual(metrics["gross_return_pct"], -7.6)

    def test_scores_and_auto_paper_trade_reconcile_to_real_closes(self):
        app, mem = app_db(), memory()
        first = int(datetime(2026, 11, 19, 4, tzinfo=timezone.utc).timestamp() * 1000)
        second = int(datetime(2026, 11, 20, 4, tzinfo=timezone.utc).timestamp() * 1000)
        app.execute("INSERT INTO candles VALUES ('EURUSD','1d',?,1,1,1,1,0)", (first,))
        app.execute("INSERT INTO candles VALUES ('EURUSD','1d',?,1.1,1.1,1.1,1.1,0)", (second,))
        mem.execute("INSERT INTO scores (model,ref,symbol,session,said,confidence,move,market,outcome,hit) "
                    "VALUES ('final','signal:2026-11-19','EURUSD','2026-11-20',.2,.2,.1,0,.1,1)")
        expected_pnl = (1.1 - 1.0) * paper.per_point("EURUSD", 92.5) - 20
        app.execute("INSERT INTO paper_trades (symbol,contract,side,lots,mode,call_day,prob_up,usdinr,opened_at,"
                    "open_price,open_charges,closed_at,close_price,close_charges,reason,pnl) VALUES "
                    "('EURUSD','EURUSD',1,1,'auto','2026-11-20',.6,92.5,'2026-11-20T05:30:00Z',1,10,"
                    "'2026-11-20T10:00:00Z',1.1,10,'call changed',?)", (expected_pnl,))
        app.commit()
        mem.commit()
        report = quality.view(app, mem)
        self.assertEqual(report["outcomes"]["status"], "verified")
        self.assertEqual((report["outcomes"]["verified"], report["outcomes"]["mismatched"]), (1, 0))
        self.assertEqual(report["paper"]["status"], "verified")
        self.assertEqual((report["paper"]["pnl_verified"], report["paper"]["auto_linked"]), (1, 1))
        self.assertEqual(report["paper"]["side_mismatches"], 0)
        app.close()
        mem.close()

    def test_enabled_pairs_still_receive_predictions(self):
        ts = 1736121600000
        for symbol in PAIRS:
            for i in range(100):
                self.appdb.execute("INSERT INTO candles VALUES (?, '15m', ?, 100, 103, 99, ?, 1000)",
                                   (symbol, ts + i * 900000, 100 + (i % 10) / 10))
        self.appdb.execute("INSERT INTO models (id, name, interval, path, market, active) VALUES (1, 'test', '15m', 'unused', 'forex', 1)")
        self.appdb.commit()
        for symbol in PAIRS:
            with self.subTest(symbol=symbol), ExitStack() as stack:
                conn = sqlite3.connect(":memory:", check_same_thread=False)
                self.appdb.backup(conn)
                stack.enter_context(patch.object(server, "connect", return_value=conn))
                model = stack.enter_context(patch.object(server, "load_booster"))
                model.return_value.predict.return_value = [0.75]
                # One minute into the newest candle: the call is made on the one before it, which has closed
                stack.enter_context(patch.object(server.integrity, "now_ms", return_value=ts + 99 * 900000 + 60_000))
                status, result = asyncio.run(request("POST", "/api/predict", {
                    "symbol": symbol, "market": "forex", "minutes": 15,
                    "candles": [{"time": ts + 99 * 900000}],
                }))
                self.assertEqual(status, 200)
                self.assertEqual((result["direction"], result["probability"]), ("up", 75.0))
                # No calibrator on this model: its raw output is shown as a lean, never as a call
                self.assertEqual((result["state"], result["calibrated"]), ("wait", False))
                self.assertEqual(result["source_ts"], ts + 98 * 900000)

    def test_overview_only_adds_the_health_monitor(self):
        with patch.object(overview, "view", return_value={"models": []}):
            status, result = asyncio.run(request("GET", "/api/overview"))
        self.assertEqual(status, 200)
        self.assertEqual([m["key"] for m in result["models"]], ["monitor"])

    def test_quotes_and_candles_use_only_enabled_pairs_without_preview_downloads(self):
        for symbol in PAIRS | DISABLED:
            self.appdb.execute("INSERT INTO candles VALUES (?, '15m', 1736121600000, 100, 102, 99, 101, 1)", (symbol,))
        self.appdb.commit()
        urls = ["/api/quotes"] + [f"/api/candles?symbol={s}&minutes=15" for s in PAIRS]
        for url in urls:
            with self.subTest(url=url), ExitStack() as stack:
                conn = sqlite3.connect(":memory:", check_same_thread=False)
                self.appdb.backup(conn)
                stack.enter_context(patch.object(server, "connect", return_value=conn))
                stack.enter_context(patch.object(server, "refresh", side_effect=AssertionError("preview downloaded prices")))
                thread = stack.enter_context(patch("threading.Thread"))
                status, data = asyncio.run(request("GET", url))
                self.assertEqual(status, 200)
                if url == "/api/quotes":
                    self.assertEqual(set(data), PAIRS)
                else:
                    self.assertEqual(data[0]["close"], 101)
                thread.assert_not_called()


class AIAnswerTests(unittest.TestCase):
    PROMPT = {"as_of": "2026-11-19", "lessons": {"XAUUSD": [{"id": 12, "title": "Gold and real yields"}],
                                                 "EURUSD": [], "GBPUSD": []}}

    def test_a_chat_reply_with_fences_words_and_trailing_commas_is_read(self):
        reply = ('Sure! ```json\n{"day": "2026-11-20", "calls": [{"symbol": "XAU/USD", "prob_up": "58%", '
                 '"confidence": "Medium", "reasons": "one reason", "lessons": [12, 99]}, {"symbol": "EURUSD", '
                 '"prob_up": 0.45,},]}\n``` Hope this helps.')
        got = ai_analyst.parse(reply, self.PROMPT)
        self.assertEqual(set(got), {"XAUUSD", "EURUSD"})
        self.assertAlmostEqual(got["XAUUSD"]["prob_up"], 0.58)
        self.assertEqual(got["XAUUSD"]["reasons"], ["one reason"])
        self.assertEqual(got["XAUUSD"]["lessons"], [{"id": 12, "title": "Gold and real yields"}])  # 99 wasn't given
        self.assertEqual(got["XAUUSD"]["confidence"], "medium")

    def test_unclear_or_stale_replies_are_refused(self):
        for reply in ("no json at all", '{"day": "2026-11-18", "calls": [{"symbol": "EURUSD", "prob_up": 0.5}]}',
                      '{"calls": [{"symbol": "EURUSD", "prob_up": 55}]}', '{"calls": [{"symbol": "BTCUSD", "prob_up": 0.5}]}',
                      '{"calls": [{"symbol": "EURUSD", "prob_up": 0.5}'):
            with self.subTest(reply=reply), self.assertRaises(ai_analyst.AnswerError):
                ai_analyst.parse(reply, self.PROMPT)

    def test_answers_are_refused_after_the_freeze(self):
        mem = memory()
        with patch.object(ai_analyst, "connect_memory", return_value=mem), \
             patch.object(ai_analyst, "prompt", return_value=self.PROMPT):
            with self.assertRaises(ai_analyst.AnswerError) as e:
                ai_analyst.answer("chatgpt", '{"calls": []}', now=datetime(2026, 11, 20, 11, 0, tzinfo=IST))
        self.assertIn("Too late", str(e.exception))

    def test_each_source_is_kept_and_their_average_is_the_call(self):
        mem = memory()
        mem.execute("INSERT INTO signals (model, symbol, as_of, prob_up) VALUES ('ai_claude', 'EURUSD', '2026-11-19', 0.6)")
        mem.execute("INSERT INTO signals (model, symbol, as_of, prob_up) VALUES ('ai_chatgpt', 'EURUSD', '2026-11-19', 0.4)")
        mem.execute("INSERT INTO signals (model, symbol, as_of, prob_up) VALUES ('ai_deepseek', 'XAUUSD', '2026-11-19', 0.7)")
        ai_analyst._combine(mem, "2026-11-19")
        calls = dict(mem.execute("SELECT symbol, prob_up FROM signals WHERE model = 'ai'"))
        self.assertAlmostEqual(calls["EURUSD"], 0.5)
        self.assertAlmostEqual(calls["XAUUSD"], 0.7)


class PaperTests(unittest.TestCase):
    NOW = datetime(2026, 11, 20, 11, 5, tzinfo=IST)  # a Friday, NSE and MCX open

    def setUp(self):
        self.app = app_db()
        ts = int(self.NOW.timestamp() * 1000) - 5 * 60_000
        for symbol, price in (("EURUSD", 1.1), ("GBPUSD", 1.3), ("XAUUSD", 3500.0)):
            self.app.execute("INSERT INTO candles VALUES (?, '15m', ?, ?, ?, ?, ?, 0)", (symbol, ts, price, price, price, price))
        self.app.commit()
        self.s = paper.settings(self.app)
        self.s.update(start_balance=100_000, slippage_bps=0)  # legacy spread-only scenario
        paper._store(self.app, self.s)
        self.patches = ExitStack()
        self.patches.enter_context(patch.object(paper, "say"))
        self.patches.enter_context(patch.object(paper, "_moves", return_value={"EURUSD": 0.003}))

    def tearDown(self):
        self.patches.close()
        self.app.close()

    def test_charges_follow_a_discount_brokers_rates(self):
        value = paper.notional("GBPUSD", 1.3, 1, 92.5)
        self.assertAlmostEqual(value, 1.3 * 1000 * 92.5)
        # ₹20 brokerage (0.03% would be more) + exchange + SEBI + 18% GST on them + stamp duty on a buy
        expected = 20 + value * 3.5e-6 + value * 1e-6 + 0.18 * (20 + value * 3.5e-6 + value * 1e-6) + value * 1e-6
        self.assertAlmostEqual(paper.order_charges("GBPUSD", value, buy=True), expected)
        gold = paper.notional("GOLDPETAL", 3500.0, 1, 92.5)
        self.assertAlmostEqual(gold, 3500 / 31.1035 * 92.5 * 1.06)
        self.assertGreater(paper.order_charges("GOLDPETAL", gold, buy=False), paper.order_charges("GOLDPETAL", gold, buy=True))

    def test_a_trade_opens_with_spread_charges_and_a_stop_then_closes(self):
        trade_id = paper._open(self.app, self.s, "EURUSD", 1, 1, "manual", self.NOW)
        t = paper._open_trades(self.app)[0]
        self.assertEqual(t["id"], trade_id)
        self.assertAlmostEqual(t["open_price"], 1.1 + 0.0001)
        self.assertAlmostEqual(t["stop_price"], t["open_price"] * (1 - 2 * 0.003))
        pnl = paper._close(self.app, t, "manual", self.NOW, 1.1)
        self.assertLess(pnl, 0)  # flat price: the spread and both orders' charges
        self.assertEqual(paper._open_trades(self.app), [])

    def test_limits_refuse_orders(self):
        cases = [({"kill": True}, "kill switch"), ({"max_lots": 1}, "At most")]
        for change, words in cases:
            with self.subTest(change=change):
                s = {**self.s, **change}
                with self.assertRaises(paper.PaperError) as e:
                    paper._open(self.app, s, "EURUSD", 1, 2 if "max_lots" in change else 1, "manual", self.NOW)
                self.assertIn(words, str(e.exception))
        saturday = datetime(2026, 11, 21, 11, 0, tzinfo=IST)
        with self.assertRaises(paper.PaperError) as e:
            paper._open(self.app, self.s, "EURUSD", 1, 1, "manual", saturday)
        self.assertIn("closed", str(e.exception))
        late = datetime(2026, 11, 20, 18, 0, tzinfo=IST)  # NSE closed, MCX open
        with self.assertRaises(paper.PaperError):
            paper._open(self.app, self.s, "EURUSD", 1, 1, "manual", late)
        self.assertTrue(paper.is_open("MCX", late))

    def test_settings_are_checked(self):
        path = os.path.join(_scratch.name, "paper-settings.db")

        def connect():
            conn = sqlite3.connect(path)
            conn.executescript(db.SCHEMA)
            return conn

        with patch.object(paper, "connect_app", side_effect=connect):
            with self.assertRaises(paper.PaperError):
                paper.save_settings({"edge": 0.9})
            with self.assertRaises(paper.PaperError):
                paper.save_settings({"gold": "GOLD1KG"})
            self.assertEqual(paper.save_settings({"lots": "3", "auto": 1})["lots"], 3)


class AuthTests(unittest.TestCase):
    def setUp(self):
        conn = db.connect()
        with conn:
            conn.execute("DELETE FROM auth_sessions")
            conn.execute("DELETE FROM users")
        conn.close()
        auth._fails.clear()
        auth._locked_until.clear()
        auth._pending_totp.clear()

    tearDown = setUp

    def test_the_api_needs_a_session_but_signing_in_does_not(self):
        status, _ = asyncio.run(request("GET", "/api/overview", signed_in=False))
        self.assertEqual(status, 401)
        for endpoint in ("/api/prediction-data", "/api/prediction-data/records", "/api/prediction-data/export"):
            status, _ = asyncio.run(request("GET", endpoint, signed_in=False))
            self.assertEqual(status, 401)
        status, data = asyncio.run(request("GET", "/api/auth/status", signed_in=False))
        self.assertEqual((status, data["setup"], data["signed_in"]), (200, False, False))
        status, _ = asyncio.run(request("POST", "/api/auth/signup", {
            "name": "Owner", "email": "owner@example.com", "password": "correct horse battery",
        }, signed_in=False))
        self.assertEqual(status, 200)

    def test_signup_stores_an_account_and_signs_it_in(self):
        status, _, headers = asyncio.run(raw_request("POST", "/api/auth/signup", {
            "name": "Candle Owner", "email": "OWNER@Example.com ", "password": "correct horse battery",
        }))
        self.assertEqual(status, 200)
        cookie = next(v for k, v in headers if k == "set-cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=strict", cookie)
        session = cookie.split(";")[0]
        status, data, _ = asyncio.run(raw_request("GET", "/api/auth/status", cookie=session))
        self.assertEqual(status, 200)
        self.assertTrue(data["signed_in"])
        self.assertEqual(data["user"], {"id": data["user"]["id"], "email": "owner@example.com",
                                        "name": "Candle Owner", "role": "owner"})
        conn = db.connect()
        password_hash, stored_token = conn.execute(
            "SELECT u.password_hash,s.token_hash FROM users u JOIN auth_sessions s ON s.user_id=u.id"
        ).fetchone()
        conn.close()
        self.assertNotEqual(password_hash, "correct horse battery")
        self.assertNotIn(session.split("=", 1)[1], stored_token)
        status, _, _ = asyncio.run(raw_request("POST", "/api/auth/signup", {
            "name": "Duplicate", "email": "owner@example.com", "password": "another long password",
        }))
        self.assertEqual(status, 409)
        status, _, _ = asyncio.run(raw_request("POST", "/api/auth/signup", {
            "name": "Another User", "email": "member@example.com", "password": "another long password",
        }))
        self.assertEqual(status, 403)

    def test_invalid_email_name_and_short_password_are_refused(self):
        with self.assertRaises(auth.AuthError) as e:
            auth.signup("owner@example.com", "Owner", "seven77")
        self.assertIn("8", str(e.exception))
        with self.assertRaises(auth.AuthError) as e:
            auth.signup("not-an-email", "Owner", "a long enough password")
        self.assertIn("email", str(e.exception).lower())
        with self.assertRaises(auth.AuthError):
            auth.signup("owner@example.com", "x", "a long enough password")
        auth.signup("owner@example.com", "Owner", "exactly8")  # the minimum length itself is accepted

    def test_wrong_tries_lock_signing_in(self):
        auth.signup("owner@example.com", "Owner", "the right password!")
        for i in range(auth.MAX_TRIES - 1):
            with self.assertRaises(auth.AuthError) as e:
                auth.login("owner@example.com", "wrong", None, False, "127.0.0.1")
            self.assertEqual(e.exception.status, 401)
        with self.assertRaises(auth.AuthError) as e:
            auth.login("owner@example.com", "wrong", None, False, "127.0.0.1")
        self.assertEqual(e.exception.status, 429)
        with self.assertRaises(auth.AuthError) as e:  # even the right password waits out the lock
            auth.login("owner@example.com", "the right password!", None, False, "127.0.0.1")
        self.assertEqual(e.exception.status, 429)

    def test_a_new_password_ends_the_old_sessions(self):
        old, _ = auth.signup("owner@example.com", "Owner", "first password here")
        self.assertTrue(auth.valid(old))
        other, _ = auth.login("owner@example.com", "first password here", None, False, "another-client")
        new, _ = auth.change_password(old, "first password here", "second password here")
        self.assertFalse(auth.valid(old))
        self.assertFalse(auth.valid(other))
        self.assertTrue(auth.valid(new))
        self.assertFalse(auth.valid(new[:-1] + ("0" if new[-1] != "0" else "1")))
        auth.sign_out_everywhere(new)
        self.assertFalse(auth.valid(new))

    def test_authenticator_codes(self):
        session, _ = auth.signup("owner@example.com", "Owner", "password with a code")
        key = auth.totp_start(session, "password with a code")["key"].replace(" ", "")
        now = int(__import__("time").time() // 30)
        auth.totp_confirm(session, auth._code(key, now))
        with self.assertRaises(auth.AuthError):  # the code is now needed…
            auth.login("owner@example.com", "password with a code", None, False, "127.0.0.1")
        with self.assertRaises(auth.AuthError):  # …and the one used to confirm can't be used again
            auth.login("owner@example.com", "password with a code", auth._code(key, now), False, "127.0.0.1")
        token, _ = auth.login("owner@example.com", "password with a code", auth._code(key, now + 1), False,
                              "127.0.0.1")
        self.assertTrue(auth.valid(token))
        self.assertEqual(auth._code("JBSWY3DPEHPK3PXP", 1), "996554")  # RFC 6238's usual test key, step 1


class BrokerTests(unittest.TestCase):
    """OpenAlgo itself is faked: what CandleCast sends and when it refuses."""

    def setUp(self):
        self.db = os.path.join(_scratch.name, "broker-test.db")
        if os.path.exists(self.db):
            os.remove(self.db)
        self.sent = []
        self.held = {}
        broker._contracts.clear()

        def connect():
            conn = sqlite3.connect(self.db)
            conn.executescript(db.SCHEMA)
            return conn

        def fake(path, body, timeout=10):
            self.sent.append((path, body))
            if path == "expiry":
                return {"status": "success", "data": ["24-NOV-26", "26-DEC-26", "27-JAN-27"]}
            if path == "symbol":
                return {"status": "success", "data": {"symbol": body["symbol"], "lotsize": "1000" if body["exchange"] == "CDS" else "1"}}
            if path == "openposition":
                return {"status": "success", "quantity": str(self.held.get(body["symbol"], 0))}
            if path == "placeorder":
                return {"status": "success", "orderid": "42"}
            if path == "orderstatus":
                return {"data": {"orderid": "42", "symbol": "EURUSD26DEC26FUT", "exchange": "CDS",
                                 "action": "BUY", "product": "NRML", "quantity": 2000, "average_price": 1.1,
                                 "timestamp": datetime.now(IST).strftime("%d-%b-%Y %H:%M:%S"), "order_status": "complete"}}
            return {"status": "success", "data": []}

        self.patches = ExitStack()
        for target in (broker, paper):
            self.patches.enter_context(patch.object(target, "connect_app", side_effect=connect))
        self.patches.enter_context(patch.object(broker, "_post", side_effect=fake))
        self.patches.enter_context(patch.object(broker, "connection", return_value={"host": "http://x", "apikey": "k" * 20}))
        self.patches.enter_context(patch.object(broker, "exchange_open", return_value=True))
        self.patches.enter_context(patch.object(broker, "_now", return_value=datetime(2026, 11, 22, 11, 5, tzinfo=IST)))
        self.patches.enter_context(patch.object(broker, "say"))
        self.status = {"connected": True, "mode": "analyze", "broker": "zerodha", "error": None}
        self.patches.enter_context(patch.object(broker, "status", side_effect=lambda fresh=False: self.status))

    def tearDown(self):
        self.patches.close()

    def test_the_contract_is_the_nearest_expiry_far_enough_away(self):
        c = broker.contract("EURUSD", "GOLDPETAL", 3, today=datetime(2026, 11, 22).date())
        self.assertEqual((c["symbol"], c["exchange"], c["lotsize"]), ("EURUSD26DEC26FUT", "CDS", 1000))
        g = broker.contract("XAUUSD", "GOLDPETAL", 1, today=datetime(2026, 11, 22).date())
        self.assertEqual((g["symbol"], g["exchange"]), ("GOLDPETAL24NOV26FUT", "MCX"))

    def test_orders_are_lots_times_the_lot_size_and_targets_send_the_difference(self):
        self.patches.enter_context(patch.object(paper, "_price", return_value=1.1))
        self.patches.enter_context(patch.object(paper, "_moves", return_value={"EURUSD": .001}))
        broker.order("EURUSD", "buy", 2)
        place = [b for p, b in self.sent if p == "placeorder"][-1]
        self.assertEqual((place["action"], place["quantity"], place["product"], place["exchange"]), ("BUY", "2000", "NRML", "CDS"))
        self.held = {"EURUSD26DEC26FUT": 1000}  # 1 lot long now
        conn = sqlite3.connect(self.db)
        conn.executescript(db.SCHEMA)
        self.assertIsNone(broker.set_target(conn, "EURUSD", 1, "auto"))  # already there: no order
        broker.set_target(conn, "EURUSD", -1, "auto")  # flip: sell 2 lots
        place = [b for p, b in self.sent if p == "placeorder"][-1]
        self.assertEqual((place["action"], place["quantity"]), ("SELL", "2000"))
        logged = conn.execute("SELECT reason, status, orderid FROM orders ORDER BY id").fetchall()
        self.assertEqual(logged, [("manual", "sent", "42"), ("auto", "sent", "42")])
        conn.close()

    def test_live_mode_waits_for_trust_and_the_kill_switch_blocks_new_risk(self):
        self.status = {"connected": True, "mode": "live", "broker": "zerodha", "error": None}
        with self.assertRaises(broker.BrokerError) as e:
            broker.order("GBPUSD", "sell", 1)
        self.assertIn("LIVE", str(e.exception))
        self.status = {**self.status, "mode": "analyze"}
        conn = sqlite3.connect(self.db)
        conn.executescript(db.SCHEMA)
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('paper', ?)", (json.dumps({"kill": True}),))
        conn.commit()
        conn.close()
        with self.assertRaises(broker.BrokerError) as e:
            broker.order("GBPUSD", "sell", 1)
        self.assertIn("kill switch", str(e.exception))
        self.held = {"GBPUSD26DEC26FUT": -1000}
        broker.close("GBPUSD")  # closing is always allowed
        place = [b for p, b in self.sent if p == "placeorder"][-1]
        self.assertEqual((place["action"], place["quantity"], place["symbol"]), ("BUY", "1000", "GBPUSD26DEC26FUT"))

    def test_live_orders_need_typed_consent_to_skip_the_trust_check(self):
        with self.assertRaises(broker.BrokerError):
            broker.save_settings({"live_ok": True})
        self.assertTrue(broker.save_settings({"live_ok": True, "confirm": "LIVE"})["live_ok"])
        self.status["mode"] = "live"
        with self.assertRaisesRegex(broker.BrokerError, "protective stop"):
            broker.order("EURUSD", "buy", 1)
        self.assertFalse(any(path == "placeorder" for path, body in self.sent))

    def test_combined_exposure_blocks_simulated_entry(self):
        with patch.object(paper, "_moves", return_value={"EURUSD": .004, "GBPUSD": .004}), \
             patch.object(paper, "_price", return_value=1.1), \
             patch.object(paper, "_correlations", return_value={frozenset(["EURUSD", "GBPUSD"]): .8}):
            self.held["GBPUSD26DEC26FUT"] = 1000
            with self.assertRaisesRegex(broker.BrokerError, "correlated"):
                broker.order("EURUSD", "buy", 1)

    def test_unconfirmed_close_does_not_send_twice(self):
        self.status["mode"] = "live"
        self.held["GBPUSD26DEC26FUT"] = -1000
        broker.close("GBPUSD")
        with self.assertRaisesRegex(broker.BrokerError, "unresolved"):
            broker.close("GBPUSD")
        self.assertEqual(len([p for p,b in self.sent if p == "placeorder"]), 1)


class MongoAccountTests(unittest.TestCase):
    """The MongoDB account store (app/auth.py _Mongo) against mongomock, an in-memory MongoDB."""

    def setUp(self):
        try:
            import mongomock
        except ImportError:
            self.skipTest("mongomock is not installed")
        self.db = mongomock.MongoClient().candlecast
        self.store = auth._Mongo()
        self.patches = [patch.object(auth.mongo, "db", return_value=self.db),
                        patch.object(auth, "_store", return_value=self.store)]
        for p in self.patches:
            p.start()
        for cleared in (auth._fails, auth._locked_until, auth._pending_totp, auth._cache):
            cleared.clear()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        auth._cache.clear()

    def test_signup_sign_in_and_out_round_trip(self):
        token, _ = auth.signup("Owner@Example.com ", "Owner", "exactly8")
        self.assertEqual(auth._session_user(token), {"id": 1, "email": "owner@example.com", "name": "Owner",
                                                     "role": "owner", "totp": False})
        stored = self.db.users.find_one({"_id": 1})
        self.assertNotEqual(stored["password_hash"], "exactly8")
        self.assertIsNone(self.db.auth_sessions.find_one({"_id": token}))  # only the digest is stored
        self.assertIsNotNone(self.db.auth_sessions.find_one({"_id": auth._token_hash(token)}))
        with self.assertRaises(auth.AuthError) as e:
            auth.signup("owner@example.com", "Again", "another pass")
        self.assertEqual(e.exception.status, 409)
        with self.assertRaises(auth.AuthError) as e:
            auth.signup("second@example.com", "Second", "another pass")
        self.assertEqual(e.exception.status, 403)  # the first account closes registration

        auth.logout(token)
        self.assertFalse(auth.valid(token))
        with self.assertRaises(auth.AuthError) as e:
            auth.login("owner@example.com", "wrong pass", None, False, "test")
        self.assertEqual(e.exception.status, 401)
        again, _ = auth.login("OWNER@example.com", "exactly8", None, False, "test")
        self.assertTrue(auth.valid(again))
        self.assertIsNotNone(self.db.users.find_one({"_id": 1})["last_login_at"])

    def test_password_change_and_sign_out_everywhere_end_old_sessions(self):
        first, _ = auth.signup("owner@example.com", "Owner", "first pass")
        second, _ = auth.login("owner@example.com", "first pass", None, True, "test")
        self.assertTrue(auth.valid(second))  # now cached
        fresh, _ = auth.change_password(first, "first pass", "second pass")
        self.assertFalse(auth.valid(first))
        self.assertFalse(auth.valid(second))
        self.assertTrue(auth.valid(fresh))
        auth.sign_out_everywhere(fresh)
        self.assertFalse(auth.valid(fresh))
        self.assertEqual(self.db.auth_sessions.count_documents({}), 0)

    def test_an_unreachable_database_is_a_clear_503(self):
        from pymongo.errors import ServerSelectionTimeoutError
        with patch.object(auth.mongo, "db", side_effect=ServerSelectionTimeoutError("down")):
            with self.assertRaises(auth.AuthError) as e:
                auth.signup("owner@example.com", "Owner", "exactly8")
            self.assertEqual(e.exception.status, 503)
            self.assertFalse(auth.valid("no-such-token"))  # a cold session is refused, not a crash


if __name__ == "__main__":
    unittest.main()
