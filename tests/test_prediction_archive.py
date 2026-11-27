"""Archive retention, provenance and honest counts; all data is isolated and synthetic."""
import asyncio
import csv
import gzip
import json
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from bson import BSON

from app import prediction_archive as archive


class PredictionArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.models = self.root / "models"
        self.patches = ExitStack()
        for key, value in {"MODELS_DIR": self.models, "RESEARCH": self.models / "research",
                           "DIRECTORY": self.models / "prediction_archive", "DIAGNOSIS": self.root / "diagnosis",
                           "DB_PATH": self.root / "trading.db", "MEMORY_DB_PATH": self.root / "memory.db",
                           "AUTOMATION": self.root / "automation.db"}.items():
            self.patches.enter_context(patch.object(archive, key, value))

    def tearDown(self):
        self.patches.close()
        self.temp.cleanup()

    def history(self, relative, rows=None, baseline=None):
        path = archive.RESEARCH / relative / "predictions.csv.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        report_path = path.parent.parent / "report.json" if baseline else path.parent / "report.json"
        report = {"status": "completed", "plan": {"interval": "1h", "baseline_run": baseline}} if baseline else {
            "status": "completed", "frozen_model": {"config": {"interval": "1h"}}}
        report_path.write_text(json.dumps(report), encoding="utf-8")
        rows = rows or [{"symbol": "XAUUSD", "ts": "1735668000000", "available_ts": "1735671600000",
                         "target_ts": "1735671600000.0", "prob_up": "0.57", "next_ret": "0.002", "p_cal": ""},
                        {"symbol": "EURUSD", "ts": "1735668000000", "available_ts": "1735671600000",
                         "target_ts": "1735671600000.0", "prob_up": "0.49", "next_ret": "-0.001", "p_cal": ""}]
        with gzip.open(path, "wt", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader(); writer.writerows(rows)
        return path

    def import_file(self, path):
        with archive.connect(write=True) as conn:
            archive._historical(conn, path)

    def test_repeated_sync_and_baseline_copy_do_not_inflate_count(self):
        original = self.history("replays/base")
        copy = self.history("comparisons/experiment/baseline", baseline="base")
        self.import_file(original); self.import_file(original); self.import_file(copy)
        result = archive.summary()
        self.assertEqual(result["records"], 2)
        self.assertEqual(result["duplicate_file_rows"], 2)
        self.assertEqual(len(result["datasets"]), 1)
        self.assertTrue(archive.verify()["ok"])

    def test_identical_outputs_from_distinct_models_stay_separate(self):
        self.import_file(self.history("replays/base"))
        self.import_file(self.history("comparisons/experiment/challenger", baseline="base"))
        self.assertEqual(archive.summary()["records"], 4)

    def test_missing_original_file_does_not_remove_archived_predictions(self):
        path = self.history("replays/base")
        self.import_file(path)
        path.unlink()
        result = archive.sync()
        self.assertEqual(result["records"], 2)
        self.assertFalse(result["last_sync"]["complete"])
        self.assertTrue(archive.verify()["ok"])

    def test_bson_capacity_uses_complete_export_document_and_reserve(self):
        self.import_file(self.history("replays/base"))
        with archive.connect() as conn:
            rows = conn.execute("SELECT * FROM records").fetchall()
        expected = sum(len(BSON.encode({"_id": r["id"], "dataset": r["dataset"], "record": json.loads(r["payload"])})) for r in rows)
        result = archive.summary()["capacity"]
        self.assertEqual(result["bson_bytes"], expected)
        self.assertEqual(result["records_low"], int(400_000_000 / (expected / 2 + 300)))
        self.assertEqual(result["records_high"], int(400_000_000 / (expected / 2 + 100)))
        self.assertEqual(json.loads(rows[0]["payload"])["p_cal"], "")

    def test_paging_filters_and_source_provenance(self):
        self.import_file(self.history("replays/base"))
        page = archive.records(symbol="XAUUSD", interval="1h", limit=1)
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["rows"][0]["raw"]["prob_up"], "0.57")
        self.assertTrue(page["rows"][0]["hit"])
        self.assertEqual(archive.records(symbol="GBPUSD")["total"], 0)
        self.assertEqual(len(archive.records(offset=1, limit=1)["rows"]), 1)
        self.assertEqual(archive.records(dataset_id="' OR 1=1 --")["total"], 0)

    def test_corrupt_source_is_reported_without_partial_dataset(self):
        path = self.history("replays/base", rows=[{"symbol": "XAUUSD", "prob_up": "0.6"},
                                                  {"symbol": "EURUSD", "prob_up": "broken"}])
        result = archive.sync()
        self.assertEqual(result["records"], 0)
        self.assertTrue(any("probability" in e for e in result["last_sync"]["errors"]))
        self.assertTrue(path.exists())

    def test_pending_outcome_updates_one_record_and_late_calls_stay_unscored(self):
        with archive.connect(write=True) as conn:
            archive.dataset(conn, "test", "Test", "chart", "fixture")
            row = {"symbol": "XAUUSD", "prob_up": .6}
            archive.put_record(conn, "1", "test", row, "15m", .6, None, "pending", 1000)
            row["outcome"] = .01
            archive.put_record(conn, "1", "test", row, "15m", .6, .01, "late", 1000)
        page = archive.records()
        self.assertEqual(page["total"], 1)
        self.assertIsNone(page["rows"][0]["hit"])
        self.assertEqual(page["rows"][0]["outcome"], .01)

    def test_file_damage_is_detected(self):
        self.import_file(self.history("replays/base"))
        saved = next((archive.DIRECTORY / "files").glob("*.gz"))
        saved.write_bytes(b"damaged")
        self.assertFalse(archive.verify()["ok"])

    def test_filtered_download_contains_complete_original_fields(self):
        from app.prediction_archive_api import export
        self.import_file(self.history("replays/base"))
        async def collect():
            response = export(symbol="EURUSD")
            return b"".join([part async for part in response.body_iterator])
        docs = [json.loads(line) for line in gzip.decompress(asyncio.run(collect())).splitlines()]
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["record"]["symbol"], "EURUSD")
        self.assertEqual(docs[0]["record"]["p_cal"], "")
        self.assertEqual(docs[0]["record"]["target_ts"], "1735671600000.0")

    def test_complete_backup_restore_preserves_portable_archive(self):
        from app import local_backup, recovery
        self.import_file(self.history("replays/base"))
        with ExitStack() as patches:
            for module, key, value in ((local_backup, "BACKUP_DIR", self.root / "backups"),
                                       (local_backup, "STATUS", self.root / "backups/status.json"),
                                       (local_backup, "DATABASES", (archive.DIRECTORY / "predictions.db",)),
                                       (recovery, "MODELS_DIR", self.models), (recovery, "ROOT", self.root)):
                patches.enter_context(patch.object(module, key, value))
            packed = local_backup.once()
            restored = self.root / "restored"
            self.assertTrue(recovery.restore(packed, restored)["ok"])
            portable = restored / "models/prediction_archive"
            with patch.object(archive, "DIRECTORY", portable):
                self.assertEqual(archive.summary()["records"], 2)
                self.assertTrue(archive.verify()["ok"])


if __name__ == "__main__":
    unittest.main()
