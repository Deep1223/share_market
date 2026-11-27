"""Failure/recovery and independent evidence checks, using isolated files and no terminal/network access."""
import asyncio
import csv
import hashlib
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

from test_forex_focus import request
from test_autopilot import NOW, FakeBundle, candidate, fresh_frame, confirmed_frame
from app import autopilot as auto, autopilot_models as models, autopilot_store as store
from app import forecast_audit as audit, independent_verification as verify, local_backup, recovery, operations, cloud


class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.models = self.root / "models"
        self.auto = self.models / "autopilot"
        self.market = self.root / "market.db"
        self.backups = self.root / "backups"
        self.patches = ExitStack()
        for module, name, value in [(store, "DIRECTORY", self.auto), (recovery, "MODELS_DIR", self.models),
                (recovery, "ROOT", self.root), (operations, "ROOT", self.root), (local_backup, "BACKUP_DIR", self.backups),
                (local_backup, "STATUS", self.backups / "backup-status.json"),
                (local_backup, "DATABASES", (self.market, self.auto / "automation.db"))]:
            self.patches.enter_context(patch.object(module, name, value))
        auto._bundles.clear()
        with closing(sqlite3.connect(self.market)) as conn:
            conn.execute("CREATE TABLE candles(symbol TEXT,interval TEXT,ts INTEGER,close REAL)")
            conn.commit()

    def tearDown(self):
        auto._bundles.clear(); self.patches.close(); self.temp.cleanup()

    def bundle(self):
        with store.connect() as conn:
            manifest = candidate(conn)
            folder = self.auto / "bundles/candidate"
            folder.mkdir(parents=True)
            payload = b"fixture artifact, not a trained model"
            (folder / "direction.txt").write_bytes(payload)
            manifest["checksums"] = {"direction": hashlib.sha256(payload).hexdigest()}
            (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            conn.execute("UPDATE candidates SET manifest=?,path=?", (json.dumps(manifest), str(folder)))

    def scored(self):
        self.bundle()
        frame = fresh_frame()
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            quotes = {s: (float(frame[frame.symbol == s].close.iloc[-1]), NOW - 1000) for s in ("EURUSD", "GBPUSD", "XAUUSD")}
            auto.publish(conn, confirmed_frame(conn, frame), "1h", quotes, NOW)
            forecasts = conn.execute("SELECT * FROM forecasts").fetchall()
            for r in forecasts:
                conn.execute("INSERT INTO price_receipts VALUES (?,?,?,?,?,?)", (r["symbol"], "1h", r["target_ts"],
                             r["source_price"] * 1.002, r["target_end"], r["target_end"]))
            with closing(sqlite3.connect(self.market)) as market:
                for r in forecasts:
                    market.execute("INSERT INTO candles VALUES (?,?,?,?)", (r["symbol"], "1h", r["target_ts"], r["source_price"] * 1.002))
                market.commit()
            import pandas as pd
            future = pd.DataFrame([{"symbol": r["symbol"], "ts": r["target_ts"], "close": r["source_price"] * 1.002} for r in forecasts])
            auto.settle(conn, future, "1h", NOW + 3_600_000)

    def test_late_inference_reason_and_success_are_durable(self):
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW, clock=lambda: NOW + 300_000)
            rows = conn.execute("SELECT status,reason FROM forecast_audit").fetchall()
            self.assertEqual(len(rows), 3)
            self.assertTrue(all(r["status"] == "missed" and r["reason"] == "inference_finished_after_deadline" for r in rows))

    def test_live_observation_marks_unexplained_misses_without_inventing_cause(self):
        frame = fresh_frame().groupby("symbol").tail(1)
        raw = frame[["symbol", "ts"]]
        with store.connect() as conn:
            candidate(conn)
            store.put(conn, "coverage_started_at", NOW - 60_000)
            audit.observe(conn, raw, frame, "1h", NOW + 300_000)
            self.assertEqual(audit.coverage(conn)["missed"], 3)
            self.assertEqual(conn.execute("SELECT reason FROM forecast_audit LIMIT 1").fetchone()[0],
                             "first_observed_after_deadline_cause_unknown")

    def test_missing_quote_is_preserved_as_published_without_trade_entry(self):
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW)
            self.assertEqual(audit.coverage(conn)["published"], 3)
            self.assertTrue(all(r[0] == "missing_or_stale_quote" for r in conn.execute("SELECT detail FROM forecast_audit")))

    def test_legacy_pending_forecasts_cannot_gain_provenance_when_they_settle(self):
        self.scored()
        with store.connect() as conn:
            self.assertEqual(len(auto.forward_rows(conn, "candidate")), 3)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "cannot be rewritten"):
                conn.execute("UPDATE forecast_sources SET close=999")
            # Simulate a legacy row whose source was never recorded, using isolated fixture state.
            conn.execute("DROP TRIGGER immutable_forecast_source_delete")
            conn.execute("DELETE FROM forecast_sources WHERE forecast_id=(SELECT MIN(id) FROM forecasts)")
            self.assertEqual(len(auto.forward_rows(conn, "candidate")), 2)
        report = verify.ledger_audit(self.market, until=NOW + 4_000_000)
        self.assertEqual(report["verified"], 2)
        self.assertIn("no_final_source_receipt_for_historical_forecast", report["issues"][0]["reasons"])

    def test_model_crash_quarantines_and_keeps_an_explainable_audit(self):
        frame = fresh_frame().groupby("symbol").tail(1)
        with store.connect() as conn, patch.object(models, "Bundle", side_effect=ValueError("bad checksum")):
            candidate(conn)
            store.put(conn, "coverage_started_at", NOW - 60_000)
            auto.publish(conn, confirmed_frame(conn, frame), "1h", {}, NOW)
            audit.observe(conn, frame[["symbol", "ts"]], frame, "1h", NOW + 300_000)
            self.assertEqual(conn.execute("SELECT status FROM candidates").fetchone()[0], "quarantined")
            self.assertTrue(all(r[0] == "model_inference_error" for r in conn.execute("SELECT reason FROM forecast_audit")))

    def test_independent_reconstruction_detects_price_revision_without_rewriting_score(self):
        self.scored()
        good = verify.ledger_audit(self.market)
        self.assertEqual(good["verified"], 3)
        self.assertEqual(good["issue_count"], 0)
        with closing(sqlite3.connect(self.market)) as conn:
            conn.execute("UPDATE candles SET close=close*1.1"); conn.commit()
        bad = verify.ledger_audit(self.market)
        self.assertEqual(bad["price_revisions"], 3)
        self.assertEqual(bad["verified"], 3)
        with store.connect() as conn:
            self.assertAlmostEqual(conn.execute("SELECT outcome FROM forecasts LIMIT 1").fetchone()[0], .002)

    def test_backup_restores_wal_ledger_models_and_reports_to_new_location(self):
        self.scored()
        report = self.auto / "operations/reports/2026-11-24.json"
        report.parent.mkdir(parents=True); report.write_text('{"sample":3}', encoding="utf-8")
        with store.connect() as live:
            archive = local_backup.once()
            self.assertEqual(local_backup.verify(archive), [])
        restored = self.root / "restored"
        result = recovery.restore(archive, restored)
        self.assertTrue(result["ok"])
        with closing(sqlite3.connect(restored / "models/autopilot/automation.db")) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM forecasts").fetchone()[0], 3)
            self.assertEqual(conn.execute("SELECT enabled FROM settings").fetchone()[0], 0)
            self.assertTrue(Path(conn.execute("SELECT path FROM candidates").fetchone()[0]).is_relative_to(restored))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE forecasts SET prob_up=.99")
        self.assertTrue((restored / "models/autopilot/operations/reports/2026-11-24.json").exists())
        with self.assertRaisesRegex(ValueError, "new directory"):
            recovery.restore(archive, restored)

    def test_restore_rejects_corruption_and_path_traversal(self):
        self.bundle()
        archive = local_backup.once()
        bad = self.root / "bad.zip"
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(bad, "w") as target:
            for name in source.namelist():
                target.writestr(name, b"corrupt" if name.endswith("direction.txt") else source.read(name))
        self.assertTrue(local_backup.verify(bad))
        with zipfile.ZipFile(self.root / "escape.zip", "w") as target:
            target.writestr("../escape.txt", "no")
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            recovery.extract_checked(self.root / "escape.zip", self.root / "extract")
        self.assertFalse((self.root / "escape.txt").exists())

    def test_backup_failure_keeps_last_verified_archive(self):
        self.bundle()
        archive = local_backup.once()
        with patch.object(recovery, "add_artifacts", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                local_backup.once()
        self.assertTrue(archive.exists())
        self.assertFalse(operations.read(local_backup.STATUS)["ok"])

    def test_terminal_failure_and_low_disk_are_visible_and_retryable(self):
        with store.connect() as conn:
            store.put(conn, "heartbeat", NOW)
            store.put(conn, "feed_started_at", NOW - 500_000)
        fake_disk = type("Disk", (), {"free": 1000})()
        with patch.object(operations.shutil, "disk_usage", return_value=fake_disk):
            health = operations.live_health(NOW)
        self.assertTrue(any("Terminal" in s for s in health["findings"]))
        self.assertTrue(any("2 GB" in s for s in health["findings"]))

    def test_daily_report_and_protected_api_are_connected(self):
        self.scored()
        real = verify.ledger_audit
        with patch.object(verify, "ledger_audit", side_effect=lambda **kw: real(self.market, **kw)):
            report = operations.daily("2026-11-24", NOW + 4_000_000)
        self.assertEqual(report["counts"]["scored"], 3)
        self.assertEqual(report["independent_verification"]["verified"], 3)
        async def exercise():
            status, _ = await request("GET", "/api/operations", signed_in=False)
            self.assertEqual(status, 401)
            status, body = await request("GET", "/api/operations")
            self.assertEqual(status, 200)
            self.assertIn("2026-11-24", body["reports"])
            status, _ = await request("GET", "/api/operations/report/invalid")
            self.assertEqual(status, 400)
        asyncio.run(exercise())

    def test_csv_audit_does_not_accept_a_backdated_forward_claim(self):
        with closing(sqlite3.connect(self.market)) as conn:
            conn.execute("INSERT INTO candles VALUES ('EURUSD','1h',1795514400000,101)"); conn.commit()
        import datetime
        target = datetime.datetime.fromtimestamp(1795514400, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        path = self.root / "claude.csv"
        row = dict(record_id="one", source="test", symbol="EURUSD", interval="1h", target_ts_utc=target,
                   reference_price="100", exact_target_close="101", actual="up", outcome_move_bps="100",
                   counts_as_forward_evidence="True", issued_utc="2020-01-01 00:00:00",
                   source_final_utc="2026-11-24 00:00:00", target_end_utc="2026-11-24 23:00:00")
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=row); writer.writeheader(); writer.writerow(row)
        checked = verify.csv_audit(path, self.market)
        self.assertEqual(checked["issue_count"], 1)
        self.assertIn("invalid_forward_claim", checked["issues"][0]["reasons"])

    def test_cloud_file_selection_excludes_live_wal_and_lock_files(self):
        self.bundle()
        (self.auto / "automation.db-wal").write_bytes(b"not a snapshot")
        (self.auto / "leader.lock").write_text("0")
        with patch.object(cloud, "MODELS_DIR", self.models), patch.object(cloud, "BACKUP_DIR", self.backups):
            names = [name for _, name in cloud._small_files(self.root)]
        self.assertNotIn("models/autopilot/automation.db-wal", names)
        self.assertNotIn("models/autopilot/leader.lock", names)
        self.assertIn("models/autopilot/automation.db", names)

    def test_wall_clock_alone_cannot_finalize_a_stale_forming_target(self):
        frame = fresh_frame()
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            auto.publish(conn, confirmed_frame(conn, frame), "1h", {}, NOW)
            import pandas as pd
            raw = pd.DataFrame([{"symbol": r["symbol"], "ts": r["target_ts"], "close": r["source_price"] * 2}
                                for r in conn.execute("SELECT * FROM forecasts")])
            self.assertEqual(auto.settle(conn, raw, "1h", NOW + 3_600_000), 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM forecasts WHERE resolution='pending'").fetchone()[0], 3)

    def test_receipt_excludes_candle_that_closed_during_a_slow_request(self):
        import pandas as pd
        from app.autopilot_feed import record
        end = NOW - 30_000
        frame = pd.DataFrame({"close": [1.1]}, index=pd.to_datetime([end - 3_600_000], unit="ms", utc=True))
        record("EURUSD", "1h", frame, end - 1000, end + 5000)
        with store.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM price_receipts").fetchone()[0], 0)
        record("EURUSD", "1h", frame, end + 1000, end + 5000)
        with store.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM price_receipts").fetchone()[0], 1)

    def test_source_requires_a_matching_final_price_before_inference(self):
        frame = fresh_frame()
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle):
            candidate(conn)
            self.assertEqual(auto.publish(conn, frame, "1h", {}, NOW), 0)
            self.assertTrue(all(r[0] == "source_final_price_unconfirmed" for r in conn.execute("SELECT reason FROM forecast_audit")))
            confirmed_frame(conn, frame)
            conn.execute("UPDATE price_receipts SET close=close*1.001")
            self.assertEqual(auto.publish(conn, frame, "1h", {}, NOW), 0)
            confirmed_frame(conn, frame)
            self.assertEqual(auto.publish(conn, frame, "1h", {}, NOW), 3)
            self.assertEqual(audit.coverage(conn)["published"], 3)

    def test_sqlite_failure_is_not_mislabeled_as_model_corruption(self):
        with store.connect() as conn, patch.object(models, "Bundle", FakeBundle), \
                patch.object(audit, "note", side_effect=sqlite3.OperationalError("disk full")):
            candidate(conn)
            with self.assertRaises(sqlite3.OperationalError):
                auto.publish(conn, confirmed_frame(conn, fresh_frame()), "1h", {}, NOW)
            self.assertEqual(conn.execute("SELECT status FROM candidates").fetchone()[0], "shadow")

    def test_oos_verification_recomputes_metrics_and_detects_an_altered_claim(self):
        import gzip
        folder = self.root / "diagnosis"; folder.mkdir()
        columns = ["label", "p", "p_cal", "p_inv", "half", "base_rate", "cond_rate"]
        with gzip.open(folder / "oos_1d.csv.gz", "wt", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream); writer.writerow(columns)
            writer.writerows([[1,.8,.8,.2,.5,.5,.5], [0,.2,.2,.8,.5,.5,.5]])
        declared = {"overall": {"n": 2, "model_raw": {"brier": .04, "accuracy_pct": 100}}, "calibrated_rows": None}
        (folder / "evaluate_1d.json").write_text(json.dumps(declared))
        self.assertEqual(verify.oos_audit(folder)[0]["status"], "verified")
        moved = self.models / "research" / "diagnosis"
        moved.mkdir(parents=True)
        (folder / "oos_1d.csv.gz").rename(moved / "oos_1d.csv.gz")
        self.assertEqual(verify.oos_audit(folder)[0]["status"], "awaiting_artifact")
        self.assertEqual(verify.oos_audit(folder, moved)[0]["status"], "verified")
        self.assertIn("models/research/diagnosis/oos_1d.csv.gz", [name for _, name in recovery.artifacts()])
        declared["overall"]["model_raw"]["brier"] = .001
        (folder / "evaluate_1d.json").write_text(json.dumps(declared))
        self.assertEqual(verify.oos_audit(folder, moved)[0]["status"], "problem")


if __name__ == "__main__":
    unittest.main()
