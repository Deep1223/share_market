"""Independent review tests for automatic paper trading (Claude, 2026-11-28).

Scope: app/auto_model.py, app/auto_context.py, app/auto_market.py, app/auto_market_worker.py as they existed at
review time. Deterministic synthetic candles, fake providers and temporary databases only: no network, no Kotak
login, no Claude/agy call, and no access to the user's data folder.

Former expected-failure cases now enforce the fixes integrated by Codex. The Stop race test uses a real concurrent
thread so the new SQLite transaction can serialize the two operations without a nested same-thread deadlock.

Run: .venv\\Scripts\\python.exe -m unittest tests.test_auto_claude_review -v
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import subprocess
import tempfile
import time as clock
import unittest
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np

from app import auto_context, auto_market, auto_market_worker as worker, auto_model as am

IST = am.IST
DAY = "2026-11-20"  # a Friday
DAY_START = int(datetime.combine(date.fromisoformat(DAY), time(), IST).timestamp() * 1000)
DAY_END = DAY_START + 86_400_000
COST = 20 / 10_000
ROOT = Path(__file__).resolve().parent.parent


def weekdays(first, last):
    day, out = date.fromisoformat(first), []
    while day <= date.fromisoformat(last):
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def candles(seed, price=100.0, vol=.003, minutes=15, per_day=25, first="2026-10-26", last=DAY):
    """Random-walk 15-minute NSE-session candles, 09:15-15:30 IST."""
    rng, out = np.random.default_rng(seed), []
    for day in weekdays(first, last):
        start = int(datetime.combine(day, time(9, 15), IST).timestamp() * 1000)
        for i in range(per_day):
            o = price * math.exp(rng.normal(0, vol / 3))
            c = o * math.exp(rng.normal(0, vol))
            h = max(o, c) * (1 + abs(rng.normal(0, vol / 2)))
            low = min(o, c) * (1 - abs(rng.normal(0, vol / 2)))
            opened = start + i * minutes * 60_000
            out.append({"open_ms": opened, "close_ms": opened + minutes * 60_000, "open": o, "high": h,
                        "low": low, "close": c, "volume": float(rng.integers(1_000, 5_000))})
            price = c
    return out


def scaled(bar, factor):
    return {**bar, **{k: bar[k] * factor for k in ("open", "high", "low", "close")}}


def close(a, b, tol=1e-6):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=tol)


SERIES = {"nse_cm|1": candles(1), "nse_cm|2": candles(2, 250)}
_cache = {}


def model():
    if "model" not in _cache:
        _cache["model"] = am.train(SERIES, DAY)
    return _cache["model"]


def forced():
    """Same provenance as model(), but every score is ~0.998, so the replay must exercise money handling."""
    return {**model(), "intercept": 6.0, "coefficients": [0.0] * len(am.FEATURE_NAMES)}


def buys(result):
    return [d for d in result["decisions"] if d["action"] == "buy"]


class Leakage(unittest.TestCase):
    """Check 1: inputs and labels strictly before the selected IST day; chronological, purged validation."""

    def test_fixture_model_is_ready(self):
        self.assertEqual(model()["status"], "ready", model().get("reason"))

    def test_training_ignores_selected_day_and_later_bars(self):
        future = {k: [scaled(b, 3.0) if b["open_ms"] >= DAY_START else b for b in rows] for k, rows in SERIES.items()}
        for rows in future.values():
            last = rows[-1]
            rows.append({**scaled(last, 9.0), "open_ms": last["close_ms"] + 86_400_000,
                         "close_ms": last["close_ms"] + 86_400_000 + 900_000})
        again = am.train(future, DAY)
        self.assertEqual(again["model_id"], model()["model_id"])
        self.assertEqual(again["coefficients"], model()["coefficients"])
        self.assertLess(model()["last_label_ms"], model()["cutoff_ms"])
        self.assertEqual(model()["cutoff_ms"], DAY_START)

    def test_scaler_and_fit_never_see_validation_rows(self):
        m = model()
        boundary = m["validation_start_ms"]
        self.assertLess(m["train_last_label_ms"], boundary)
        moved = {k: [scaled(b, 1.37) if boundary <= b["open_ms"] < DAY_START else b for b in rows]
                 for k, rows in SERIES.items()}
        again = am.train(moved, DAY)
        self.assertEqual(again["train_rows"], m["train_rows"])
        for key in ("mean", "scale", "coefficients"):
            for a, b in zip(again[key], m[key]):
                self.assertTrue(close(a, b, 1e-12), key)
        self.assertTrue(close(again["intercept"], m["intercept"], 1e-12))

    def test_prediction_ignores_forming_candle_and_refuses_pre_cutoff_time(self):
        rows = SERIES["nse_cm|1"]
        as_of = rows[-3]["close_ms"] + 60_000  # one minute into a forming candle
        forming = rows[-2]
        wild = {**forming, "high": forming["high"] * 5, "close": forming["close"] * 4}
        base = am.predict(model(), rows[:-2], as_of)
        self.assertTrue(base["ready"])
        self.assertLessEqual(base["source_close_ms"], as_of)
        self.assertEqual(am.predict(model(), rows[:-2] + [wild], as_of)["probability"], base["probability"])
        early = am.predict(model(), rows, model()["cutoff_ms"] - 1)
        self.assertFalse(early["ready"])
        self.assertIn("trained after", early["reason"])

    def test_replay_refuses_model_with_replay_day_outcomes(self):
        with self.assertRaisesRegex(ValueError, "replay day or later"):
            am.replay({**model(), "last_label_ms": DAY_START}, SERIES, DAY)
        with self.assertRaisesRegex(ValueError, "replay day or later"):
            am.replay({**model(), "cutoff_ms": DAY_START + 1}, SERIES, DAY)
        with self.assertRaisesRegex(ValueError, "costs must match"):
            am.replay(model(), SERIES, DAY, cost_bps=5)

    def test_replay_decisions_before_t_do_not_depend_on_later_candles(self):
        cut = DAY_START + int(12.25 * 3_600_000)  # 12:15 IST
        full = am.replay(forced(), SERIES, DAY)
        early = am.replay(forced(), {k: [b for b in rows if b["open_ms"] < cut] for k, rows in SERIES.items()}, DAY)
        self.assertEqual([d for d in full["decisions"] if d["at"] < cut], [d for d in early["decisions"] if d["at"] < cut])
        self.assertEqual([t for t in full["trades"] if t["closed_ms"] < cut], [t for t in early["trades"] if t["closed_ms"] < cut])
        self.assertTrue([d for d in buys(full) if d["at"] < cut])

    def test_replay_enters_at_a_later_open_not_the_signal_close(self):
        result = am.replay(forced(), SERIES, DAY)
        bars = {(k, b["open_ms"]): b for k, rows in SERIES.items() for b in rows}
        opened = result["trades"] + result["positions"]
        self.assertTrue(opened)
        for item in opened:
            bar = bars[(item["id"], item["opened_ms"])]
            self.assertEqual(item["entry_price"], bar["open"])
            self.assertLessEqual(item["source_close_ms"], item["opened_ms"])
            self.assertTrue(DAY_START <= item["opened_ms"] < DAY_END)

    def test_bug3_model_without_validation_evidence_is_not_ready(self):
        """BUG-3: train() says 'ready' with accuracy equal to the majority baseline and zero selected samples."""
        v = model()["validation"]
        self.assertTrue(v["accuracy"] <= v["baseline_accuracy"] or not v["selected_samples"], "fixture has no edge")
        self.assertFalse(model()["ready"])

    def test_bug4_prediction_rejects_candles_of_another_interval(self):
        """BUG-4: the model does not record its candle interval; predict() accepts daily bars for a 15-minute model."""
        daily = [{"open_ms": int(datetime.combine(d, time(9, 15), IST).timestamp() * 1000),
                  "close_ms": int(datetime.combine(d, time(15, 30), IST).timestamp() * 1000),
                  "open": 100 + i, "high": 102 + i, "low": 99 + i, "close": 101 + i, "volume": 1_000}
                 for i, d in enumerate(weekdays("2026-09-01", "2026-11-27"))]
        at = int(datetime(2026, 11, 28, 12, tzinfo=IST).timestamp() * 1000)
        self.assertFalse(am.predict(model(), daily, at)["ready"])


def candidate(ident, price=10.0, **extra):
    return {"id": ident, "price": price, "probability": .9, "threshold": .6, "volatility": .002, **extra}


class Money(unittest.TestCase):
    """Check 2: cash reconciles, costs counted once, whole lots, no borrowing, reserve and risk limits."""

    def test_replay_cash_equity_and_costs_reconcile(self):
        r = am.replay(forced(), SERIES, DAY)
        trades, held = r["trades"], r["positions"]
        self.assertTrue(trades)

        def value(p, price):
            return price * p["quantity"] * p["price_multiplier"]

        for t in trades:
            self.assertTrue(close(t["entry_cost"], t["amount"] * COST / 2))
            self.assertTrue(close(t["exit_cost"], value(t, t["exit_price"]) * COST / 2))
            self.assertTrue(close(t["costs"], t["entry_cost"] + t["exit_cost"]))
            self.assertTrue(close(t["pnl"], value(t, t["exit_price"]) - t["amount"] - t["costs"]))
            self.assertEqual(t["quantity"] % t["lot_size"], 0)
        cash = (r["capital"] - sum(p["amount"] + p["entry_cost"] for p in trades + held)
                + sum(value(t, t["exit_price"]) - t["exit_cost"] for t in trades))
        self.assertTrue(close(r["cash"], cash))
        self.assertTrue(close(r["equity"], r["cash"] + sum(value(p, p["mark"]) for p in held)))
        self.assertTrue(close(r["net"], r["realized"] + sum(value(p, p["mark"]) - p["amount"] - p["entry_cost"] for p in held)))
        self.assertTrue(close(r["costs"], sum(t["costs"] for t in trades) + sum(p["entry_cost"] for p in held)))

    def test_replay_cash_never_goes_negative(self):
        r = am.replay(forced(), SERIES, DAY)
        flows = [(p["opened_ms"], 1, -(p["amount"] + p["entry_cost"])) for p in r["trades"] + r["positions"]]
        flows += [(t["closed_ms"], 0, t["exit_price"] * t["quantity"] * t["price_multiplier"] - t["exit_cost"])
                  for t in r["trades"]]
        cash = r["capital"]
        for _, _, amount in sorted(flows):  # exits before entries at one moment, as replay() does
            cash += amount
            self.assertGreaterEqual(cash, -1e-6)

    def test_allocation_keeps_reserve_and_never_borrows_with_existing_positions(self):
        plan = am.allocate([candidate(f"nse_cm|{i}") for i in range(4)], capital=10_000, available_cash=3_000)
        # 7,000 already invested: only 8,000 - 7,000 = 1,000 may be added.
        self.assertTrue(plan["allocations"])
        self.assertLessEqual(sum(a["cash_required"] for a in plan["allocations"]), 1_000 + 1e-9)
        self.assertLessEqual(sum(a["planned_stop_risk"] for a in plan["allocations"]), 100 + 1e-9)
        fresh = am.allocate([candidate(f"nse_cm|{i}") for i in range(10)], 10_000, 10_000, max_positions=10,
                            allocation_pct=100)
        self.assertLessEqual(sum(a["cash_required"] for a in fresh["allocations"]), 8_000 + 1e-9)

    def test_allocation_uses_whole_lots_and_skips_unaffordable_lots(self):
        plan = am.allocate([candidate("nse_fo|1", price=2.0, lot_size=75, price_multiplier=1), candidate("nse_fo|2", price=200.0, lot_size=75, price_multiplier=1)],
                           10_000, 10_000)
        by_id = {a["id"]: a for a in plan["allocations"]}
        self.assertEqual(by_id["nse_fo|1"]["quantity"] % 75, 0)
        self.assertIn("nse_fo|2", {s["id"] for s in plan["skipped"]})

    def test_allocation_blocks_foreign_quote_without_verified_conversion(self):
        plan = am.allocate([candidate("cde_fo|1", currency="USD")], 10_000, 10_000)
        self.assertFalse(plan["allocations"])
        self.assertIn("required", plan["skipped"][0]["reason"])

    def test_replay_blocks_catalogue_contract_with_unknown_multiplier(self):
        meta = {"mcx_fo|77": worker.normalize_instrument(
            {"pSymbol": "77", "pTrdSymbol": "GOLDM30DECFUT", "pExpiryDate": "31Dec2030", "lLotSize": "1"}, "mcx_fo")}
        self.assertIsNone(meta["mcx_fo|77"]["price_multiplier"])
        self.assertFalse(buys(am.replay(forced(), {"mcx_fo|77": candles(4, 120)}, DAY, instruments=meta)))

    def test_bug1_replay_without_contract_metadata_must_not_buy_derivatives(self):
        """BUG-1: replay()/allocate() default lot_size=1 and price_multiplier=1 when metadata is missing."""
        self.assertFalse(buys(am.replay(forced(), {"nse_fo|88": candles(3, 100), "mcx_fo|77": candles(4, 120)}, DAY)))

    def test_bug2_intraday_replay_finishes_flat(self):
        """BUG-2: intraday replay opens entries at 15:00/15:15 IST and carries them overnight."""
        result = am.replay(forced(), SERIES, DAY)
        self.assertEqual(forced()["strategy"], "intraday")
        self.assertEqual(result["positions"], [])


def rss(*items):
    body = "".join(f"<item><title>{t}</title><link>{u}</link><pubDate>{p}</pubDate></item>" for t, u, p in items)
    return f"<rss><channel>{body}</channel></rss>".encode()


def rfc(ms):
    return datetime.fromtimestamp(ms / 1000, IST).strftime("%a, %d %b %Y %H:%M:%S +0530")


CANDIDATES = [{"id": "nse_cm|1", "name": "A"}, {"id": "nse_cm|2", "name": "B"}]
ARTICLES = [{"id": "n1", "title": "Headline"}]


class NewsAndClaude(unittest.TestCase):
    """Check 1/4: news is point-in-time; a failed or invalid Claude review makes entries wait."""

    def test_news_feed_rejects_future_stale_undated_and_doctype_items(self):
        now = 1_790_000_000_000
        rows = auto_context.parse_feed(rss(("Fresh", "https://x.test/a", rfc(now - 60_000)),
                                           ("From the future", "https://x.test/b", rfc(now + 3_600_000)),
                                           ("Too old", "https://x.test/c", rfc(now - 80 * 3_600_000)),
                                           ("Plain http", "http://x.test/d", rfc(now - 60_000)),
                                           ("Undated", "https://x.test/e", "")), "Test", now)
        self.assertEqual([r["title"] for r in rows], ["Fresh"])
        with self.assertRaises(ValueError):
            auto_context.parse_feed(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>', "Test", now)

    def test_news_as_of_excludes_items_received_after_the_decision(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(auto_context.NEWS_SCHEMA)
        at = 1_790_000_000_000
        conn.executemany("INSERT INTO auto_news VALUES (?,?,?,?,?,?)",
                         [("seen", "Seen", "https://x.test/1", "T", at - 600_000, at - 300_000),
                          ("late", "Received later", "https://x.test/2", "T", at - 600_000, at + 1)])
        self.assertEqual([r["id"] for r in auto_context.news_asof(conn, at)], ["seen"])

    def test_bug6_partial_news_failure_is_not_reported_as_current(self):
        """BUG-6: one of two feeds fails, yet fetch_news() reports state 'current'."""
        now = int(clock.time() * 1000)

        def fetcher(url):
            if "bbc" in url:
                raise TimeoutError("feed down")
            return rss(("Market headline", "https://x.test/m", rfc(now - 60_000)))

        result = auto_context.fetch_news(sqlite3.connect(":memory:"), now=now, fetcher=fetcher)
        self.assertTrue(result["errors"])
        self.assertNotEqual(result["state"], "current")

    def test_bad_claude_reply_makes_every_candidate_wait(self):
        replies = [TimeoutError("slow"), "not json",
                   json.dumps({"decisions": [{"id": "nse_cm|9", "action": "allow"}]}),
                   json.dumps({"decisions": [{"id": "nse_cm|1", "action": "buy"}]}),
                   json.dumps({"decisions": [{"id": "nse_cm|1", "action": "allow", "news_ids": ["invented"]}]}),
                   json.dumps({"decisions": [{"id": "nse_cm|1", "action": "allow"}, {"id": "nse_cm|1", "action": "wait"}]}),
                   json.dumps({"decisions": [{"id": "nse_cm|1", "action": "allow", "news_ids": [{"x": 1}]}]})]
        for reply in replies:
            with self.subTest(reply=str(reply)[:60]):
                def reviewer(prompt, reply=reply):
                    if isinstance(reply, Exception):
                        raise reply
                    return reply
                result = auto_context.review_candidates(CANDIDATES, ARTICLES, 1_790_000_000_000, reviewer=reviewer)
                self.assertEqual(result["state"], "unavailable")
                self.assertEqual({d["action"] for d in result["decisions"]}, {"wait"})

    def test_claude_can_only_veto_and_unmentioned_candidates_wait(self):
        reply = json.dumps({"summary": "ok", "risks": [],
                            "decisions": [{"id": "nse_cm|1", "action": "allow", "news_ids": ["n1"]}]})
        seen, at = [], 1_790_000_000_000
        result = auto_context.review_candidates(CANDIDATES, ARTICLES, at, reviewer=lambda p: seen.append(p) or reply)
        self.assertEqual(result["state"], "reviewed")
        self.assertEqual([d["action"] for d in result["decisions"]], ["allow", "wait"])
        self.assertIn("UNTRUSTED DATA", seen[0])
        self.assertIn(datetime.fromtimestamp(at / 1000, timezone.utc).isoformat(), seen[0])


class FakeClient:
    def __init__(self, history=None):
        self._history, self.calls = history, []

    def scrip_master(self, exchange_segment=None):
        self.calls.append("scrip_master")
        return {}

    def quotes(self, instrument_tokens=None, quote_type=None):
        self.calls.append("quotes")
        return {}

    def historical_data(self, neosymbol, interval, from_date, to_date):
        self.calls.append("historical_data")
        return self._history

    def __getattr__(self, name):  # any order, login, funds or portfolio method
        raise AssertionError(f"Unexpected SDK call: {name}")


class KotakBridge(unittest.TestCase):
    """Check 4/6: read-only market data; provider failures are visible and never echo secrets."""

    def test_worker_refuses_non_market_data_actions(self):
        client = FakeClient()
        for action in ("place_order", "login", "positions", "limits", None):
            with self.assertRaises(ValueError):
                worker.execute(client, action, {})
        self.assertEqual(client.calls, [])

    def test_worker_reports_rejected_and_unsupported_history_without_inventing_bars(self):
        client = FakeClient(history={"StatusCode": 401, "message": "token secret-abc"})
        result = worker.execute(client, "history", {"id": "nse_cm|1", "interval": "D",
                                                     "from_date": "2026-11-01", "to_date": "2026-11-10"})
        self.assertFalse(result["ok"])
        self.assertFalse(result["bars"])
        self.assertIn("rejected", result["errors"][0])
        self.assertNotIn("secret-abc", json.dumps(result))
        mcx = worker.execute(client, "history", {"id": "mcx_fo|1", "interval": "D",
                                                  "from_date": "2026-11-01", "to_date": "2026-11-10"})
        self.assertFalse(mcx["ok"])
        self.assertIn("not available for MCX", mcx["errors"][0])

    def test_bug7_non_429_error_is_not_reported_as_rate_limit(self):
        """BUG-7: the SDK attaches rateLimit headers to ordinary responses; safe_error() calls them all rate limits."""
        message = worker.safe_error({"status": "error", "StatusCode": 400, "rateLimit": {"X-RateLimit-Remaining": "99"}})
        self.assertNotIn("rate limit", message.lower())

    def test_quotes_mark_old_timestamps_stale_and_drop_bad_rows(self):
        now = 1_790_000_000_000
        row = {"exchange": "nse_cm", "exchange_token": "1", "ltp": "101.5"}
        self.assertFalse(worker.normalize_quote({**row, "lstup_time": str(now // 1000 - 5)}, ["nse_cm|1"], now)["stale"])
        self.assertTrue(worker.normalize_quote({**row, "lstup_time": str(now // 1000 - 600)}, ["nse_cm|1"], now)["stale"])
        self.assertTrue(worker.normalize_quote(row, ["nse_cm|1"], now)["stale"])  # no exchange timestamp
        self.assertIsNone(worker.normalize_quote({**row, "lstup_time": str(now // 1000)}, ["nse_cm|2"], now))
        self.assertIsNone(worker.normalize_quote({**row, "ltp": "0", "lstup_time": str(now // 1000)}, ["nse_cm|1"], now))

    def test_history_drops_forming_and_impossible_candles(self):
        now = int(datetime(2026, 11, 27, 11, 7, tzinfo=IST).timestamp() * 1000)
        done = int(datetime(2026, 11, 27, 10, 45, tzinfo=IST).timestamp())
        forming = int(datetime(2026, 11, 27, 11, 0, tzinfo=IST).timestamp())
        bars = worker.normalize_bars([[done, 100, 101, 99, 100.5, 10], [forming, 100, 101, 99, 100, 5],
                                      [done - 900, 100, 99, 98, 100, 5], [done - 1800, "nan", 1, 1, 1, 1]],
                                     "15min", "nse_cm", now)
        self.assertEqual([b["open_ms"] for b in bars], [done * 1000])

    def test_catalogue_marks_unknown_units_and_expired_contracts(self):
        norm, today = worker.normalize_instrument, date(2026, 11, 28)
        self.assertIsNone(norm({"pSymbol": "1", "pTrdSymbol": "USDINR26DECFUT", "pExpiryDate": "29Dec2026"}, "cde_fo", today)["price_multiplier"])
        self.assertIsNone(norm({"pSymbol": "2", "pTrdSymbol": "GOLDM26DECFUT", "pExpiryDate": "05Dec2026"}, "mcx_fo", today)["price_multiplier"])
        self.assertFalse(norm({"pSymbol": "3", "pTrdSymbol": "NIFTY25NOVFUT", "pExpiryDate": "27Nov2025"}, "nse_fo", today)["tradable"])
        self.assertFalse(norm({"pSymbol": "4", "pTrdSymbol": "NIFTYBEES-EQ", "pGroup": "EQ",
                               "pDesc": "NIPPON NIFTY BEES ETF"}, "nse_cm", today)["tradable"])
        self.assertTrue(norm({"pSymbol": "5", "pTrdSymbol": "RELIANCE-EQ", "pGroup": "EQ",
                              "pISIN": "INE002A01018"}, "nse_cm", today)["tradable"])

    def test_bug1b_derivative_without_lot_size_is_not_tradable(self):
        """BUG-1b: a derivative catalogue row without a lot-size column becomes lot_size=1, multiplier 1, tradable."""
        row = worker.normalize_instrument({"pSymbol": "9", "pTrdSymbol": "NIFTY26DECFUT", "pExpiryDate": "29Dec2026"},
                                          "nse_fo", date(2026, 11, 28))
        self.assertFalse(row["tradable"])

    def test_bridge_refuses_unlisted_actions_without_starting_a_process(self):
        with patch.object(subprocess, "run", side_effect=AssertionError("subprocess must not start")):
            for action in ("order", "place_order", "login", "funds"):
                self.assertFalse(auto_market.call(action)["ok"])

    def test_bridge_failures_are_visible_and_never_echo_worker_output(self):
        outcomes = [(subprocess.TimeoutExpired("x", 1), "timed out"),
                    (subprocess.CompletedProcess([], 1, stdout="Traceback: consumer_key=abc\n", stderr="secret"),
                     "did not return valid data"),
                    (subprocess.CompletedProcess([], 0, stdout="[1,2]\n", stderr=""), "did not return valid data")]
        with tempfile.TemporaryDirectory() as folder:
            python = Path(folder) / "python.exe"
            python.write_text("")
            for outcome, expected in outcomes:
                with self.subTest(expected=expected), \
                        patch.object(auto_market.kotak_feed, "python", return_value=python), \
                        patch.object(auto_market.kotak_feed, "configured", return_value=True), \
                        patch.object(subprocess, "run", side_effect=outcome if isinstance(outcome, Exception) else None,
                                     return_value=outcome):
                    result = auto_market.call("quotes", {"ids": ["nse_cm|1"]})
                    self.assertFalse(result["ok"])
                    self.assertIn(expected, result["errors"][0])
                    self.assertNotIn("secret", json.dumps(result))
                    self.assertNotIn("consumer_key", json.dumps(result))

    def test_cached_history_is_point_in_time(self):
        now = int(clock.time() * 1000)
        old = now - 10 * 86_400_000
        bars = [{"open_ms": old + i * 900_000, "close_ms": old + (i + 1) * 900_000, "open": 10, "high": 11, "low": 9,
                 "close": 10, "volume": 1} for i in range(4)]
        future = {"open_ms": now + 60_000, "close_ms": now + 960_000, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1}
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(auto_market, "path", return_value=Path(folder) / "auto_trader.db"), \
                patch.object(auto_market, "call", return_value={"ok": True, "bars": bars + [future], "errors": []}):
            auto_market.history("nse_cm|1", "15min", "2026-11-01", "2026-11-02")
            self.assertEqual(len(auto_market.cached_bars("nse_cm|1", "15min")), 4)
            cut = bars[1]["close_ms"]
            self.assertEqual([b["close_ms"] for b in auto_market.cached_bars("nse_cm|1", "15min", before_ms=cut + 1)],
                             [bars[0]["close_ms"], cut])


def fresh_quote(ident, price, at, **extra):
    return {"id": ident, "price": price, "market_ts": at - 1_000, "received_at": at - 500, "stale": False,
            "market_open": True, "bid":price,"ask":price,"bid_quantity":100000,"ask_quantity":100000,"depth_quantity_unit":"shares", **extra}


def swing(ident="nse_cm|1", price=100.0, close_ms=1):
    # Swing avoids the 15:00 IST cut-off for new short-term entries, so the test does not depend on the clock.
    return {"id": ident, "name": "Test Co", "symbol": "TEST-EQ", "strategy": "swing", "source_close_ms": close_ms,
            "price": price, "probability": .9, "threshold": .6, "volatility": .002, "lot_size": 1,
            "price_multiplier": 1.0, "reason": "test"}


class LiveTrader(unittest.TestCase):
    """Checks 2/3: persisted paper portfolio, stale prices, repeat scans, Stop, restart."""

    def setUp(self):
        from app import auto_trader
        self.at = auto_trader
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.patches = [patch.object(auto_trader, "MARKET_DIR", root),
                        patch.object(auto_market, "path", return_value=root / "auto_trader.db"),
                        patch.object(auto_trader, "launch", return_value=False),
                        patch.object(auto_market, "call", side_effect=AssertionError("no provider in tests"))]
        for item in self.patches:
            item.start()
        with self.at.connect() as conn:
            self.at.save_session(conn, {"id": "s1", "capital": 10_000.0, "cash": 10_000.0, "state": "running",
                                        "started_at": 1, "strategies": ["swing"], "use_claude": False, "day": "",
                                        "day_equity": 10_000.0, "daily_stopped": False,"cost_profile":{"slippage_bps":0}})

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.folder.cleanup()

    def session(self):
        with self.at.connect() as conn:
            return self.at.latest(conn), self.at.positions(conn, "s1"), \
                [json.loads(r[0]) for r in conn.execute("SELECT data FROM auto_trades WHERE session_id='s1'")]

    def test_stale_quote_or_stopped_session_never_opens(self):
        at = self.at.now_ms()
        opened, skipped = self.at.open_candidates("s1", [swing()], {"nse_cm|1": fresh_quote("nse_cm|1", 100, at, stale=True)}, at)
        self.assertFalse(opened)
        self.assertIn("fresh price", skipped[0]["reason"])
        old = fresh_quote("nse_cm|1", 100, at, market_ts=at - 600_000)
        self.assertFalse(self.at.open_candidates("s1", [swing()], {"nse_cm|1": old}, at)[0])
        with self.at.connect() as conn:
            s = self.at.latest(conn)
            s["state"] = "stopped"
            self.at.save_session(conn, s)
        self.assertFalse(self.at.open_candidates("s1", [swing()], {"nse_cm|1": fresh_quote("nse_cm|1", 100, at)}, at)[0])
        self.assertEqual(self.session()[0]["cash"], 10_000)

    def test_repeat_scan_of_the_same_candle_does_not_refill(self):
        at = self.at.now_ms()
        quotes = {"nse_cm|1": fresh_quote("nse_cm|1", 100, at)}
        self.assertEqual(len(self.at.open_candidates("s1", [swing()], quotes, at)[0]), 1)
        self.assertIn("Already held", self.at.open_candidates("s1", [swing()], quotes, at)[1][0]["reason"])
        target = self.session()[1][0]["target_price"]
        self.at.settle_quotes("s1", {"nse_cm|1": fresh_quote("nse_cm|1", target + 1, at)}, at)
        opened, skipped = self.at.open_candidates("s1", [swing()], quotes, at)
        self.assertFalse(opened)
        self.assertIn("already opened a trade", skipped[0]["reason"])

    def test_stop_waits_for_fresh_price_then_cash_reconciles(self):
        at = self.at.now_ms()
        opened, _ = self.at.open_candidates("s1", [swing()], {"nse_cm|1": fresh_quote("nse_cm|1", 100, at)}, at)
        p = opened[0]
        session, held, _ = self.session()
        self.assertAlmostEqual(session["cash"], 10_000 - p["cash_required"])
        self.assertLessEqual(p["cash_required"], 8_000)
        with self.at.connect() as conn:
            session["state"] = "stopped"
            self.at.save_session(conn, session)
        self.at.settle_quotes("s1", {"nse_cm|1": fresh_quote("nse_cm|1", 101, at, stale=True)}, at)
        session, held, trades = self.session()
        self.assertEqual(len(held), 1)
        self.assertTrue(held[0]["stale"])
        self.assertFalse(trades)
        self.at.settle_quotes("s1", {"nse_cm|1": fresh_quote("nse_cm|1", 101, at)}, at)
        session, held, trades = self.session()  # a fresh connection: what a restarted server would read
        self.assertFalse(held)
        self.assertEqual(trades[0]["reason"], "Session stopped")
        value = 101 * p["quantity"]
        self.assertAlmostEqual(trades[0]["fees"], p["entry_cost"] + value * COST / 2)
        self.assertAlmostEqual(session["cash"], 10_000 + trades[0]["net"])
        self.assertAlmostEqual(self.at.account(session, [], trades)["net"], trades[0]["net"])

    def test_new_session_refused_while_one_is_running(self):
        with self.assertRaisesRegex(ValueError, "Stop the current session"):
            self.at.start_session(10_000, ["swing"], False)

    def test_bug8_stop_during_scan_is_not_overwritten(self):
        """A concurrent Stop waits for the day rollover transaction, then remains durable."""
        import threading
        real = self.at.roll_day
        started, finished = threading.Event(), threading.Event()
        def stop():
            started.set()
            with self.at.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                current = self.at.latest(conn)
                current["state"] = "stopped"
                self.at.save_session(conn, current)
            finished.set()
        workers = []
        def roll(session, now):
            worker = threading.Thread(target=stop)
            workers.append(worker)
            worker.start()
            started.wait(2)
            real(session, now)
        class Halt(Exception):
            pass
        with patch.object(self.at, "roll_day", roll), patch.object(self.at, "monitor_positions", lambda: None), patch.object(auto_market, "catalog_status", side_effect=Halt):
            with self.assertRaises(Halt):
                self.at.scan()
        for worker in workers:
            worker.join(5)
        self.assertTrue(finished.is_set())
        self.assertEqual(self.session()[0]["state"], "stopped")

    def test_bug9_partial_history_download_is_not_cached_as_complete(self):
        """BUG-9: a history download that failed part-way is stored as ok for the whole requested range, so
        get_series() never fetches the missing part again."""
        first = int(datetime(2026, 8, 25, 9, 15, tzinfo=IST).timestamp() * 1000)
        part = [{"open_ms": first + i * 3_600_000, "close_ms": first + (i + 1) * 3_600_000, "open": 10, "high": 11,
                 "low": 9, "close": 10, "volume": 1} for i in range(5)]
        partial = {"ok": True, "bars": part, "errors": ["2026-09-23 to 2026-11-20: Kotak returned no usable market data."]}
        instrument = [{"id": "nse_cm|1", "symbol": "TEST-EQ"}]
        with patch.object(auto_market, "call", return_value=partial) as call:
            self.at.get_series("swing", DAY, instrument)
            self.at.get_series("swing", DAY, instrument)
        self.assertEqual(call.call_count, 2)


FORBIDDEN = re.compile(r"\.(place_order|modify_order|cancel_order|totp_login|totp_validate|login|session_2fa|"
                       r"positions|holdings|limits|margin_required|order_report|trade_report)\s*\(")


class NoBrokerOrders(unittest.TestCase):
    """Check 6: no automatic-trading module calls a broker order, login, funds or portfolio method."""

    def test_auto_trader_modules_never_call_broker_account_methods(self):
        files = sorted((ROOT / "app").glob("auto_*.py"))
        self.assertTrue(files)
        for file in files:
            hits = FORBIDDEN.findall(file.read_text(encoding="utf-8"))
            self.assertFalse(hits, f"{file.name} calls {hits}")


if __name__ == "__main__":
    unittest.main()
