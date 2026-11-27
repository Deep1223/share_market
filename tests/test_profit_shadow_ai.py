"""The profit experiment's AI methods follow each review's own reviewers: Gemini + Claude Sonnet for agy-v1 reviews,
Claude + Codex for dual-v1 ones. Scratch databases only."""
import json
import unittest
from contextlib import closing

from test_forex_focus import server  # noqa: F401  (isolated scratch configuration first)
from app import ai_review, profit_shadow, review_workers

ISSUED, DEADLINE = 1_000_000, 1_900_000
LEGACY = {"side": "buy", "stop_bps": 20.0, "weight": .3, "action": "BUY", "reasons": []}


def review(source_ts, policy, decision, votes):
    with closing(ai_review._memory()) as mem, mem:
        mem.execute("DELETE FROM ai_reviews WHERE model_id='base' AND source_ts=?", (source_ts,))
        rid = mem.execute("INSERT INTO ai_reviews (model_id,symbol,source_ts,called_at,deadline,target_end,side,close,"
                          "model,prompt,prompt_sha,state,decision) VALUES ('base','XAUUSD',?,?,?,?,1,3500,?,'p','s',"
                          "'answered',?)", (source_ts, ISSUED, DEADLINE, DEADLINE + 3_600_000,
                                            json.dumps({"review_policy": policy}), decision)).lastrowid
        mem.executemany("INSERT INTO ai_review_replies (review_id,source,received_at,reply,decision,detail) "
                        "VALUES (?,?,?,'{}',?,'{}')", [(rid, s, at, d) for s, (at, d) in votes.items()])


def methods(source_ts, enabled=True, expected=True):
    call = {"baseline_id": "base", "symbol": "XAUUSD", "source_ts": source_ts, "issued_at": ISSUED,
            "ai_enabled": enabled}
    return profit_shadow.ai_methods(call, {"legacy": LEGACY}, {"ai_review_expected": expected})


class AiMethodTests(unittest.TestCase):
    def test_agy_reviews_count_gemini_and_sonnet_votes(self):
        review(11, "agy-v1", "TAKE", {"gemini": (ISSUED + 20_000, "TAKE"), "sonnet": (ISSUED + 30_000, "TAKE")})
        out = methods(11)
        self.assertEqual(set(out), {"gemini", "sonnet", "both"})
        self.assertEqual({m: v["action"] for m, v in out.items()}, {"gemini": "BUY", "sonnet": "BUY", "both": "BUY"})
        self.assertEqual(out["both"]["start"], ISSUED + 30_000)

    def test_one_wait_keeps_both_in_cash(self):
        review(12, "agy-v1", "WAIT", {"gemini": (ISSUED + 20_000, "TAKE"), "sonnet": (ISSUED + 30_000, "WAIT")})
        out = methods(12)
        self.assertEqual({m: v["action"] for m, v in out.items()}, {"gemini": "BUY", "sonnet": "WAIT", "both": "WAIT"})

    def test_older_reviews_keep_claude_and_codex(self):
        review(13, "dual-v1", "TAKE", {"claude": (ISSUED + 20_000, "TAKE"), "codex": (ISSUED + 30_000, "TAKE")})
        self.assertEqual(set(methods(13)), {"claude", "codex", "both"})

    def test_no_review_or_switch_off_uses_the_current_reviewers(self):
        names = {*review_workers.REVIEWERS, "both"}
        self.assertEqual(set(methods(14)), names)
        self.assertTrue(all(v["unavailable"] == "ai_review_evidence_missing" for v in methods(14).values()))
        self.assertTrue(all(v["unavailable"] == "ai_review_disabled" for v in methods(14, enabled=False).values()))
        self.assertEqual(set(methods(14, expected=False)), names)

    def test_every_call_settles_with_the_same_number_of_results(self):
        self.assertEqual(profit_shadow.PER_CALL, 4 + len(review_workers.REVIEWERS) + 1)


if __name__ == "__main__":
    unittest.main()
