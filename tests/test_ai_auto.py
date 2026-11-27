"""AI Analyst answers through agy: who is asked and when, retries, the 11:00 freeze, the AI switch, and the command
that is run. agy, the prompt and the answer are mocked; scratch databases only."""
import subprocess
import unittest
from contextlib import closing
from datetime import datetime
from unittest.mock import patch

from test_forex_focus import server  # noqa: F401  (isolated scratch configuration first)
from app import ai_analyst, ai_auto, ai_review
from app.days import IST
from app.memory_db import connect as connect_memory

AS_OF = "2030-01-07"                                # a Monday: its answers are taken until Tuesday 11:00 IST
BEFORE = datetime(2030, 1, 8, 10, 0, tzinfo=IST)
AFTER = datetime(2030, 1, 8, 11, 0, tzinfo=IST)
PROMPT = {"as_of": AS_OF, "text": "the prompt", "lessons": {}}


class CycleTests(unittest.TestCase):
    def setUp(self):
        ai_auto._state.clear()
        with closing(connect_memory()) as mem, mem:
            mem.execute("DELETE FROM ai_answers WHERE as_of = ?", (AS_OF,))

    def run_cycle(self, now=BEFORE, on=True, ask=None, answer=None):
        with patch.object(ai_review, "enabled", return_value=on), \
             patch.object(ai_analyst, "prompt", return_value=PROMPT), \
             patch.object(ai_auto, "ask", side_effect=ask or (lambda model, text: f"reply from {model}")) as asked, \
             patch.object(ai_analyst, "answer", side_effect=answer or (lambda s, t: {"XAUUSD": {"prob_up": .5}})) as saved:
            ai_auto.cycle(now)
        return asked, saved

    def test_every_runner_without_an_answer_is_asked_once(self):
        with closing(connect_memory()) as mem, mem:
            mem.execute("INSERT INTO ai_answers (as_of, source, answer) VALUES (?, 'sonnet', '{}')", (AS_OF,))
        asked, saved = self.run_cycle()
        asked.assert_called_once_with(ai_auto.RUNNERS["gemini"], "the prompt")
        saved.assert_called_once_with("gemini", f"reply from {ai_auto.RUNNERS['gemini']}")
        self.assertEqual(ai_auto._state["gemini"]["state"], "done")

    def test_no_ask_after_the_freeze_or_with_the_switch_off(self):
        asked, _ = self.run_cycle(now=AFTER)
        asked.assert_not_called()
        asked, _ = self.run_cycle(on=False)
        asked.assert_not_called()

    def test_a_failure_is_retried_later_and_given_up_after_three(self):
        def fail(model, text):
            raise RuntimeError("agy needs sign-in: run agy once in a terminal")

        clock = [1_000_000.0]
        with patch.object(ai_auto.time, "time", side_effect=lambda: clock[0]):
            asked, _ = self.run_cycle(ask=fail)
            self.assertEqual(asked.call_count, len(ai_auto.RUNNERS))
            asked, _ = self.run_cycle(ask=fail)     # too soon: not asked again
            asked.assert_not_called()
            for _ in range(ai_auto.TRIES + 2):
                clock[0] += ai_auto.RETRY
                self.run_cycle(ask=fail)
        self.assertEqual(ai_auto._state["gemini"]["tries"], ai_auto.TRIES)
        with patch.object(ai_review, "enabled", return_value=True), patch.object(ai_auto, "agy", return_value="agy.exe"):
            rows = {r["source"]: r for r in ai_auto.status(AS_OF, set())}
        self.assertEqual(rows["gemini"]["state"], "failed")
        self.assertIn("sign-in", rows["gemini"]["detail"])
        self.assertIn(f"gave up after {ai_auto.TRIES}", rows["gemini"]["detail"])

    def test_a_reply_that_cannot_be_taken_is_a_failure(self):
        def refuse(source, text):
            raise ai_analyst.AnswerError("No JSON in what was pasted")

        self.run_cycle(answer=refuse)
        self.assertEqual(ai_auto._state["gemini"]["state"], "failed")
        self.assertIn("No JSON", ai_auto._state["gemini"]["detail"])

    def test_status_says_why_a_runner_will_not_answer(self):
        with patch.object(ai_review, "enabled", return_value=True), patch.object(ai_auto, "agy", return_value=None):
            self.assertEqual({r["state"] for r in ai_auto.status(AS_OF, set())}, {"missing"})
        with patch.object(ai_review, "enabled", return_value=False):
            self.assertEqual({r["state"] for r in ai_auto.status(AS_OF, {"gemini"})}, {"done", "off"})


class AskTests(unittest.TestCase):
    def reply(self, code=0, out='{"calls": []}', err=""):
        return subprocess.CompletedProcess([], code, stdout=out, stderr=err)

    def test_the_command_is_agy_in_an_empty_folder_with_the_prompt(self):
        with patch.object(ai_auto, "agy", return_value="agy.exe"), \
             patch.object(ai_auto.subprocess, "run", return_value=self.reply()) as run:
            self.assertEqual(ai_auto.ask("gemini-4-hydrogen-medium", "line one\nline \"two\""), '{"calls": []}')
        args, kwargs = run.call_args
        command = args[0]
        self.assertEqual(command[0], "agy.exe")
        self.assertEqual(command[command.index("--model") + 1], "gemini-4-hydrogen-medium")
        self.assertIn("--sandbox", command)
        self.assertEqual(command[-1], "--print=line one\nline \"two\"")
        self.assertIn("candlecast-ai-", kwargs["cwd"])
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)

    def test_errors_are_named(self):
        cases = [(self.reply(1, err="RESOURCE_EXHAUSTED: quota"), "usage limit"),
                 (self.reply(1, err="Please sign in"), "sign-in"),
                 (self.reply(3), "code 3"), (self.reply(0, out="  "), "empty")]
        for result, words in cases:
            with patch.object(ai_auto, "agy", return_value="agy.exe"), \
                 patch.object(ai_auto.subprocess, "run", return_value=result):
                with self.assertRaisesRegex(RuntimeError, words):
                    ai_auto.ask("m", "p")
        with patch.object(ai_auto, "agy", return_value=None), self.assertRaisesRegex(RuntimeError, "not installed"):
            ai_auto.ask("m", "p")
        with patch.object(ai_auto, "agy", return_value="agy.exe"), self.assertRaisesRegex(RuntimeError, "too long"):
            ai_auto.ask("m", "x" * (ai_auto.MAX_PROMPT + 1))


class ReviewTests(unittest.TestCase):
    def test_live_1h_reviews_go_through_agy_not_the_claude_code_cli(self):
        from app import review_workers
        self.assertEqual(set(review_workers.REVIEWERS), set(review_workers.AGY_MODELS))
        self.assertEqual(review_workers.POLICIES[review_workers.POLICY], review_workers.REVIEWERS)
        with patch.object(ai_auto, "ask", return_value='{"decision": "WAIT"}') as asked, \
             patch.object(review_workers.subprocess, "run", side_effect=AssertionError("no other CLI")):
            for source, model in review_workers.AGY_MODELS.items():
                self.assertEqual(review_workers.review(source, "packet", 100), '{"decision": "WAIT"}')
                asked.assert_called_with(model, "packet", 100)
        with patch.object(ai_auto, "agy", return_value="agy.exe"):
            self.assertEqual(review_workers.executable("gemini"), "agy.exe")


if __name__ == "__main__":
    unittest.main()
