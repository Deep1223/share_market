"""Replay accounting and archive integrity with synthetic evidence and no provider calls."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from test_forex_focus import server  # noqa: F401 (scratch configuration before app imports)
from app import ai_review, dual_review_replay as replay, review_workers, trade_filter


class ReplayTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="candlecast-dual-replay-")
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.folder = root / "replays" / "2026-11-25"
        self.archive = root / "filter" / "frozen"
        (self.folder / "packs").mkdir(parents=True)
        (self.folder / "codex-replay-votes").mkdir()
        self.archive.mkdir(parents=True)
        for target, key, value in ((ai_review, "REPLAYS", root / "replays"),
                                   (trade_filter, "DIRECTORY", root / "filter")):
            patcher = patch.object(target, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        stamp = int(pd.Timestamp("2026-11-25T00:00Z").timestamp() * 1000)
        self.rows = pd.DataFrame([
            {"available_ts": stamp, "symbol": "EURUSD", "long_side": 1, "range_wait": True, "net": 100.0},
            {"available_ts": stamp, "symbol": "XAUUSD", "long_side": 0, "range_wait": True, "net": -50.0},
            {"available_ts": stamp, "symbol": "GBPUSD", "long_side": 1, "range_wait": False, "net": 10000.0},
            {"available_ts": stamp + ai_review.HOUR, "symbol": "GBPUSD", "long_side": 1,
             "range_wait": True, "net": 20.0},
        ])
        self.write_forecasts()
        self.manifest = {}
        replies = {}
        for index, row in enumerate(self.rows[self.rows.range_wait].itertuples()):
            name = f"{index}-{row.symbol}.txt"
            prompt = f"Frozen snapshot for {row.symbol} at {row.available_ts}"
            info = {"symbol": row.symbol, "decision_at": ai_review._ist(row.available_ts),
                    "sha256": ai_review.sha(prompt)}
            self.manifest[name] = info
            (self.folder / "packs" / name).write_text(prompt, encoding="utf-8")
            replies[name] = self.reply(info, "WAIT" if row.symbol == "XAUUSD" else "TAKE")
            if row.symbol != "GBPUSD":
                self.write(self.folder / "codex-replay-votes" / (name + ".json"),
                           {"source": "codex", "prompt_sha256": info["sha256"], "reply": self.reply(info, "TAKE")})
        self.write(self.folder / "packs.json", {"model_id": "frozen", "packs": self.manifest})
        self.write(self.folder / "replies.json", {"reviewer": "Claude Opus", "replies": replies})

    @staticmethod
    def write(path, value):
        path.write_text(json.dumps(value), encoding="utf-8")

    @staticmethod
    def reply(info, decision):
        return json.dumps({"symbol": info["symbol"], "decision_at": info["decision_at"], "decision": decision})

    def write_forecasts(self):
        path = self.archive / "predictions.csv.gz"
        self.rows.to_csv(path, index=False)
        self.write(self.archive / "report.json", {"checksums": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()}})

    def test_cached_comparison_shares_capital_and_missing_vote_skips_trade(self):
        with patch.object(review_workers, "review") as provider:
            result = replay.run("2026-11-25")
            provider.assert_not_called()
        self.assertEqual(result["selected"], 3)
        self.assertEqual((result["claude_votes"], result["codex_votes"]), (3, 2))
        self.assertEqual(result["trades"], {"model": 3, "claude": 2, "codex": 2, "both": 1})
        self.assertEqual(result["end_inr"], {"model": 1004.5, "claude": 1012.02, "codex": 1002.5, "both": 1010.0})
        hourly = pd.read_csv(self.folder / "dual-hourly.csv")
        self.assertEqual(len(hourly), 24)
        self.assertEqual(hourly.iloc[-1].both_balance_inr, 1010.0)

    def test_only_missing_votes_are_requested_then_reused(self):
        def respond(source, prompt, timeout):
            self.assertEqual(source, "codex")
            self.assertIn("GBPUSD", prompt)
            return self.reply(next(v for v in self.manifest.values() if v["symbol"] == "GBPUSD"), "WAIT")

        with patch.object(review_workers, "review", side_effect=respond) as provider:
            first = replay.run("2026-11-25", ask_codex=True)
            second = replay.run("2026-11-25", ask_codex=True)
            provider.assert_called_once()
        self.assertEqual(first, second)
        self.assertEqual(first["codex_votes"], 3)

    def test_changed_prompt_or_cached_hash_fails_before_any_request(self):
        name = next(iter(self.manifest))
        packet = self.folder / "packs" / name
        original = packet.read_text(encoding="utf-8")
        packet.write_text(original + " changed", encoding="utf-8")
        with patch.object(review_workers, "review") as provider:
            with self.assertRaisesRegex(ValueError, "packet checksum"):
                replay.run("2026-11-25", ask_codex=True)
            provider.assert_not_called()
        packet.write_text(original, encoding="utf-8")
        cache = self.folder / "codex-replay-votes" / (name + ".json")
        saved = json.loads(cache.read_text(encoding="utf-8"))
        saved["prompt_sha256"] = "another-packet"
        self.write(cache, saved)
        with patch.object(review_workers, "review") as provider:
            with self.assertRaisesRegex(ValueError, "different prompt"):
                replay.run("2026-11-25", ask_codex=True)
            provider.assert_not_called()

    def test_mismatched_packet_keys_and_duplicate_forecasts_fail_before_any_request(self):
        name = next(iter(self.manifest))
        self.manifest[name]["decision_at"] = "2026-11-25 07:30"
        self.write(self.folder / "packs.json", {"model_id": "frozen", "packs": self.manifest})
        with patch.object(review_workers, "review") as provider:
            with self.assertRaisesRegex(ValueError, "keys disagree"):
                replay.run("2026-11-25", ask_codex=True)
            self.manifest[name]["decision_at"] = "2026-11-25 05:30"
            self.write(self.folder / "packs.json", {"model_id": "frozen", "packs": self.manifest})
            self.rows = pd.concat([self.rows, self.rows.iloc[:1]], ignore_index=True)
            self.write_forecasts()
            with self.assertRaisesRegex(ValueError, "keys disagree"):
                replay.run("2026-11-25", ask_codex=True)
            provider.assert_not_called()

    def test_forecast_checksum_is_verified(self):
        with (self.archive / "predictions.csv.gz").open("ab") as handle:
            handle.write(b"changed")
        with self.assertRaisesRegex(ValueError, "Forecast archive checksum"):
            replay.run("2026-11-25")


if __name__ == "__main__":
    unittest.main()
