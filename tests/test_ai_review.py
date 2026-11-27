"""AI review: prompts hold nothing after the decision, replies are checked, the switch, deadlines, and the live flow
from the model's call to a scored trade. Scratch databases only."""
import json
import sqlite3
import subprocess
import unittest
from contextlib import closing
from unittest.mock import patch

import numpy as np
import pandas as pd

from test_forex_focus import server  # noqa: F401  (isolated scratch configuration first)
from app import ai_review, autopilot_store, db
from app.ai_analyst import AnswerError

HOUR = ai_review.HOUR
START = int(pd.Timestamp("2026-10-01T00:00Z").timestamp() * 1000)


def bars(n=320, base=3500.0, seed=3):
    rng = np.random.default_rng(seed)
    close = base * np.exp(np.cumsum(rng.normal(0, .002, n)))
    opened = np.r_[base, close[:-1]]
    return pd.DataFrame({"ts": START + HOUR * np.arange(n), "open": opened, "close": close,
                         "high": np.maximum(opened, close) * 1.001, "low": np.minimum(opened, close) * .999})


MODEL = {"chart": .57, "p_trade": .42, "threshold": .39, "range_bps": 60, "p_big": .6, "width_bps": 95, "cost_bps": 3}
RECORD = {"calls": 100, "since": "2025-01-02", "right": .5, "net_bps": -3.0}


class PromptTests(unittest.TestCase):
    def test_a_later_bar_cannot_change_the_prompt(self):
        frame = bars()
        source = int(frame.ts[250])
        first = ai_review.prompt("XAUUSD", 1, float(frame.close[250]), source, MODEL, RECORD, frame, live=False)
        later = frame.copy()
        later.loc[later.ts > source, ["open", "high", "low", "close"]] *= 1.5
        self.assertEqual(first, ai_review.prompt("XAUUSD", 1, float(frame.close[250]), source, MODEL, RECORD, later,
                                                 live=False))
        shown = [line[:16] for line in first.splitlines() if line[:4] == "2026" and ": open " in line]
        self.assertEqual(shown[-1], ai_review._ist(source))
        self.assertIn("Do not browse the web", first)

    def test_live_prompt_waits_when_calendar_is_unavailable(self):
        frame = bars()
        source = int(frame.ts.iloc[-1])
        text = ai_review.prompt("EURUSD", -1, 1.1, source, MODEL, RECORD, frame, live=True,
                                checks={"calendar_current": False, "spread_bps": 0.8})
        self.assertIn("SELL EURUSD", text)
        self.assertIn("economic calendar for EUR and USD. Answer WAIT", text)
        self.assertIn("spread now 0.8 bps", text)

    def test_reply_is_checked_against_its_trade(self):
        source = START + 10 * HOUR
        at = ai_review._ist(source + HOUR)
        got = ai_review.parse(f'```json\n{{"symbol": "XAUUSD", "decision_at": "{at}", "decision": "take", '
                              '"reasons": ["trend"], "risks": "news",}\n```', "XAUUSD", source)
        self.assertEqual((got["decision"], got["risks"]), ("TAKE", ["news"]))
        for reply in ('{"symbol": "EURUSD", "decision": "TAKE"}', '{"decision_at": "2026-01-01 10:30", "decision": "WAIT"}',
                      '{"decision": "BUY"}', 'no json here', '{"decision":"TAKE","reasons":3}',
                      '{"decision":"TAKE","risks":{"news":true}}', '{"decision":"TAKE","checked":[3]}'):
            with self.assertRaises(AnswerError):
                ai_review.parse(reply, "XAUUSD", source)


class MoneyTests(unittest.TestCase):
    def test_trades_of_one_hour_share_the_money(self):
        rows = pd.DataFrame({"available_ts": [1, 1, 2], "net_bps": [10.0, -20.0, 30.0], "ret_bps": [13.0, -17.0, 33.0],
                             "cost_bps": [3.0, 3.0, 3.0]})
        path = ai_review._path(rows, pd.Series([True, True, True]))
        self.assertAlmostEqual(path[0], 1000 * (1 - 5 / 10_000))
        self.assertAlmostEqual(path[1], path[0] * (1 + 30 / 10_000))
        self.assertEqual(ai_review._path(rows, pd.Series([False, False, False])), [1000.0, 1000.0])
        self.assertAlmostEqual(ai_review._ceiling(rows), 1000 * (1 + 17 / 10_000) * (1 + 33 / 10_000))


class SwitchTests(unittest.TestCase):
    def test_on_unless_turned_off(self):
        self.addCleanup(ai_review.set_enabled, True)
        self.assertTrue(ai_review.enabled())
        ai_review.set_enabled(False)
        self.assertFalse(ai_review.enabled())
        self.assertFalse(ai_review.view()["enabled"])


class LiveFlowTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(ai_review.set_enabled, True)
        with closing(db.connect()) as app, app:
            app.execute("DELETE FROM meta WHERE key=?", (ai_review.SETTING,))
        ai_review.set_enabled(True)
        ai_review.AUTOMATION_DB.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(ai_review.AUTOMATION_DB)) as conn, conn:
            conn.executescript(autopilot_store.SCHEMA)
            conn.execute("DELETE FROM trade_filter_calls")
            conn.execute("DELETE FROM market_quotes")
        self.frame = bars()
        self.source = int(self.frame.ts.iloc[-1])
        app = db.connect()
        with app:
            app.execute("DELETE FROM candles WHERE symbol = 'XAUUSD' AND interval = '1h'")
            app.executemany("INSERT INTO candles VALUES (?,?,?,?,?,?,?,?)",
                            [("XAUUSD", "1h", int(r.ts), r.open, r.high, r.low, r.close, 0.0) for r in self.frame.itertuples()])
        app.close()
        self.called = self.source + HOUR + 30_000
        checks = {"reasons": [], "calendar_current": True, "spread_bps": 1.0, "slippage_bps": 1.0,
                  "commission_bps": 0.0, "range_bps": 60.0, "p_big": .6, "band_width_bps": 95.0}
        with closing(sqlite3.connect(ai_review.AUTOMATION_DB)) as conn, conn:
            conn.execute("INSERT INTO trade_filter_calls(model_id,symbol,source_ts,issued_at,target_end,close,side,"
                         "chart_score,trade_probability,selected,action,context_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         ("frozen", "XAUUSD", self.source, self.called, self.source + 2 * HOUR,
                          float(self.frame.close.iloc[-1]), 1, .57, .42, 1, "WAIT", json.dumps(checks)))
        predictions = pd.DataFrame({"symbol": ["XAUUSD"] * 2, "ts": [START, START + HOUR],
                                    "available_ts": [START + HOUR, START + 2 * HOUR], "date": ["2026-10-01"] * 2,
                                    "gross": [5.0, -4.0], "net": [2.0, -7.0], "range_meta": [.5, .5]})
        report = {"id": "frozen", "policies": {"range_meta": {"threshold": .39}}}
        patcher = patch.object(ai_review, "_filter", return_value=(report, predictions))
        patcher.start()
        self.addCleanup(patcher.stop)

    def quote(self, at, bid, ask):
        with closing(sqlite3.connect(ai_review.AUTOMATION_DB)) as conn, conn:
            conn.execute("INSERT INTO market_quotes(symbol,quote_ts,received_at,bid,ask,source) VALUES (?,?,?,?,?,?)",
                         ("XAUUSD", at, at + 100, bid, ask, "test"))

    def test_call_review_reply_and_score(self):
        ai_review.cycle(self.called + 10_000)
        waiting = ai_review.view(self.called + 20_000)["open"]
        self.assertEqual(len(waiting), 1)
        review = waiting[0]
        self.assertIn("BUY XAUUSD", review["prompt"])
        self.assertIn("economic calendar verified", review["prompt"])
        ai_review.answer(review["id"], "gemini", '{"symbol": "XAUUSD", "decision": "TAKE"}', now=self.called + 120_000)
        self.assertEqual(ai_review.view(self.called + 130_000)["open"][0]["received"], ["gemini"])
        with self.assertRaises(AnswerError):
            ai_review.answer(review["id"], "gemini", '{"decision":"WAIT"}', now=self.called + 140_000)
        ai_review.answer(review["id"], "sonnet", '{"decision": "TAKE"}', now=self.called + 150_000)
        with self.assertRaises(AnswerError):
            ai_review.answer(review["id"], "chatgpt", '{"decision": "WAIT"}',
                             now=self.called + ai_review.REVIEW_MINUTES * 60_000 + 1)
        self.quote(self.called + 5_000, 3500.0, 3500.3)    # the model alone enters at its call
        self.quote(self.called + 125_000, 3501.0, 3501.3)  # the AI-checked trade enters at the reply
        self.quote(self.called + 155_000, 3502.0, 3502.3)
        end = self.source + 2 * HOUR
        self.quote(end + 1_000, 3510.0, 3510.3)
        ai_review.cycle(end + ai_review.QUOTE_AGE + 1_000)
        done = next(r for r in ai_review.view(end + ai_review.QUOTE_AGE + 2_000)["recent"] if r["id"] == review["id"])
        self.assertEqual((done["state"], done["decision"], done["decided_by"]), ("scored", "TAKE", "Gemini + Claude Sonnet"))
        self.assertAlmostEqual(done["model_net_bps"], (3510.0 / 3500.3 - 1) * 10_000 - 1.0)
        self.assertAlmostEqual(done["net_bps"], (3510.0 / 3502.3 - 1) * 10_000 - 1.0)
        scores = {r["method"]: r["mean_bps"] for r in ai_review.view(end + ai_review.QUOTE_AGE + 2_000)["comparisons"]}
        self.assertAlmostEqual(scores["gemini"], (3510.0 / 3501.3 - 1) * 10_000 - 1.0)
        self.assertAlmostEqual(scores["both"], scores["sonnet"])

    def test_automatic_reviews_use_same_packet_and_conflicting_votes_wait(self):
        from app import review_workers
        clock = self.called + 10_000
        ai_review.cycle(clock)
        prompts = []
        def vote(source, prompt, timeout):
            prompts.append(prompt)
            return json.dumps({"decision": "TAKE" if source == "sonnet" else "WAIT"})
        with patch.object(ai_review, "_now", return_value=clock), patch.object(review_workers, "review", side_effect=vote), \
                patch.object(review_workers._pool, "submit", side_effect=lambda fn, *args: fn(*args)):
            review_workers.dispatch()
            review_workers.dispatch()
        self.assertEqual(len(prompts), 2)
        self.assertEqual(prompts[0], prompts[1])
        self.assertEqual(ai_review.view(clock)["recent"][0]["decision"], "WAIT")

    def test_switch_off_closes_inflight_review(self):
        ai_review.cycle(self.called + 10_000)
        rid = ai_review.view(self.called + 20_000)["open"][0]["id"]
        ai_review.set_enabled(False)
        with self.assertRaises(AnswerError):
            ai_review.answer(rid, "gemini", '{"decision":"TAKE"}', now=self.called + 30_000)
        self.assertEqual(ai_review.view(self.called + 40_000)["recent"][0]["decision"], "NONE")

    def test_closed_queued_jobs_never_call_providers_after_switch_is_reenabled(self):
        from app import review_workers
        clock = self.called + 10_000
        ai_review.cycle(clock)
        queued = []
        with patch.object(ai_review, "_now", return_value=clock), \
                patch.object(review_workers, "review") as provider, \
                patch.object(review_workers._pool, "submit", side_effect=lambda fn, *args: queued.append((fn, args))):
            review_workers.dispatch()
            self.assertEqual(len(queued), 2)
            ai_review.set_enabled(False)
            self.assertTrue(all(p["status"] == "expired" for p in ai_review.view(clock)["providers"]))
            ai_review.set_enabled(True)
            for fn, args in queued:
                fn(*args)
            provider.assert_not_called()

    def test_invalid_reply_and_provider_timeout_are_recorded_without_retrying(self):
        from app import review_workers
        clock = self.called + 10_000
        ai_review.cycle(clock)

        def respond(source, prompt, timeout):
            if source == "gemini":
                return '{"decision":"TAKE","reasons":3}'
            raise subprocess.TimeoutExpired("sonnet", timeout)

        with patch.object(ai_review, "_now", return_value=clock), \
                patch.object(review_workers, "review", side_effect=respond) as provider, \
                patch.object(review_workers._pool, "submit", side_effect=lambda fn, *args: fn(*args)):
            review_workers.dispatch()
            review_workers.dispatch()
            self.assertEqual(provider.call_count, 2)
        view = ai_review.view(clock)
        self.assertEqual(view["open"][0]["received"], [])
        self.assertTrue(all(p["status"] == "failed" for p in view["providers"]))
        self.assertEqual({p["key"]: p["detail"] for p in view["providers"]},
                         {"gemini": "No valid on-time review", "sonnet": "Review timed out"})

    def test_two_approvals_cannot_override_an_unverified_calendar(self):
        checks = {**MODEL, "reasons": ["calendar_unverified"], "calendar_current": False}
        with closing(sqlite3.connect(ai_review.AUTOMATION_DB)) as conn, conn:
            conn.execute("UPDATE trade_filter_calls SET context_json=?", (json.dumps(checks),))
        clock = self.called + 10_000
        ai_review.cycle(clock)
        rid = ai_review.view(clock)["open"][0]["id"]
        for source in ("gemini", "sonnet"):
            ai_review.answer(rid, source, '{"decision":"TAKE"}', now=clock)
        self.assertEqual(ai_review.view(clock)["recent"][0]["decision"], "WAIT")
        ai_review.cycle(self.source + 2 * HOUR + ai_review.QUOTE_AGE + 1)
        self.assertTrue(all(r["taken"] == 0 and r["mean_bps"] == 0
                            for r in ai_review.view(clock)["comparisons"]))

    def test_late_second_approval_leaves_only_the_first_provider_variant_taken(self):
        clock = self.called + 10_000
        ai_review.cycle(clock)
        rid = ai_review.view(clock)["open"][0]["id"]
        ai_review.answer(rid, "gemini", '{"decision":"TAKE"}', now=clock)
        deadline = self.called + ai_review.REVIEW_MINUTES * 60_000
        with self.assertRaises(AnswerError):
            ai_review.answer(rid, "sonnet", '{"decision":"TAKE"}', now=deadline + 1)
        self.quote(self.called + 1_000, 3500, 3500.3)
        self.quote(clock + 1_000, 3501, 3501.3)
        end = self.source + 2 * HOUR
        self.quote(end + 1_000, 3510, 3510.3)
        ai_review.cycle(end + ai_review.QUOTE_AGE + 1_000)
        scores = {r["method"]: r for r in ai_review.view(end + ai_review.QUOTE_AGE + 2_000)["comparisons"]}
        self.assertEqual({m: r["taken"] for m, r in scores.items()}, {"model": 1, "gemini": 1, "sonnet": 0, "both": 0})
        self.assertGreater(scores["gemini"]["mean_bps"], 0)
        self.assertEqual(scores["both"]["mean_bps"], 0)

    def test_no_reply_in_time_means_no_trade(self):
        ai_review.cycle(self.called + 10_000)
        rid = ai_review.view(self.called + 20_000)["open"][0]["id"]
        later = self.called + ai_review.REVIEW_MINUTES * 60_000 + 1
        ai_review.cycle(later)
        self.assertEqual(ai_review.view(later)["open"], [])
        mem = ai_review._memory()
        try:
            self.assertEqual(mem.execute("SELECT state, decision FROM ai_reviews WHERE id = ?", (rid,)).fetchone(),
                             ("expired", "NONE"))
        finally:
            mem.close()

    def test_switch_off_asks_for_no_review(self):
        ai_review.set_enabled(False)
        ai_review.cycle(self.called + 10_000)
        self.assertEqual(ai_review.view(self.called + 20_000)["open"], [])

    def tearDown(self):
        mem = ai_review._memory()
        try:
            with mem:
                mem.execute("DELETE FROM ai_review_replies")
                mem.execute("DELETE FROM ai_reviews")
        finally:
            mem.close()


if __name__ == "__main__":
    unittest.main()
