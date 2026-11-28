import io
import logging
import tempfile
import threading
import unittest
from logging.handlers import RotatingFileHandler
from pathlib import Path
from unittest.mock import MagicMock, patch

from app import autopilot, autopilot_service, autopilot_store as store, lease_guard, mcx_feed, operations, research


class DeadStream(io.StringIO):
    """A log stream whose file handle died with the drive."""

    def write(self, text):
        raise OSError(1006, "The volume for a file has been externally altered")

    def flush(self):
        raise OSError(1006, "The volume for a file has been externally altered")

    def close(self):
        raise OSError(1006, "The volume for a file has been externally altered")


class GuardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "service.lock"

    def test_ok_while_the_original_lock_is_held(self):
        with research.run_lock(self.path):
            guard = lease_guard.Guard(self.path)
            self.assertEqual(guard.check(), "ok")
            self.assertEqual(guard.owner(), guard.pid)
            guard.close()

    def test_takes_back_a_lock_lost_to_a_drive_reset(self):
        original = lease_guard._try_lock(self.path)
        guard = lease_guard.Guard(self.path)
        original.close()  # the drive reset: the handle and its lock are gone, the process lives on
        self.assertEqual(guard.check(), "reacquired")
        self.assertIsNone(lease_guard._try_lock(self.path), "the guard must hold the lock again")
        self.assertEqual(guard.check(), "ok")
        guard.close()
        probe = lease_guard._try_lock(self.path)
        self.assertIsNotNone(probe, "close() must release the re-acquired lock")
        probe.close()

    def test_steps_aside_when_another_process_took_the_lock(self):
        original = lease_guard._try_lock(self.path)
        guard = lease_guard.Guard(self.path)
        original.close()
        other = lease_guard._try_lock(self.path)  # a second supervisor starts after the reset
        guard.owner_path.write_text(str(guard.pid + 1), encoding="ascii")
        try:
            self.assertEqual(guard.check(), "lost")
        finally:
            other.close()

    def test_unreadable_owner_is_not_treated_as_lost(self):
        holder = lease_guard._try_lock(self.path)
        guard = lease_guard.Guard(self.path)
        guard.owner_path.unlink()
        try:
            self.assertEqual(guard.check(), "ok")
        finally:
            holder.close()

    def test_missing_drive_reads_ok_until_the_next_check(self):
        guard = lease_guard.Guard(self.path)
        with patch.object(lease_guard, "_try_lock", side_effect=OSError(21, "The device is not ready")):
            self.assertEqual(guard.check(), "ok")

    def test_reopen_recovers_a_dead_log_stream(self):
        handler = RotatingFileHandler(self.path.with_name("service.log"), maxBytes=2_000_000, encoding="utf-8")
        self.addCleanup(handler.close)
        logger = logging.getLogger("test_lease_guard")
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        logger.propagate = False
        handler.stream.close()
        handler.stream = DeadStream()
        lease_guard.reopen(handler)
        logger.warning("after reset")
        handler.flush()
        self.assertIn("after reset", self.path.with_name("service.log").read_text(encoding="utf-8"))


class FakeChild:
    pid = 4242
    returncode = -1

    def __init__(self):
        self.stdout = io.StringIO("")

    def poll(self):
        return None

    def wait(self, timeout=None):
        return self.returncode


class SupervisorTests(unittest.TestCase):
    def test_supervisor_stops_its_worker_when_another_supervisor_owns_the_lock(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        guard = MagicMock()
        guard.check.side_effect = ["ok", "lost"]
        stop = MagicMock()
        with patch.object(autopilot_service, "PREVIEW", False), \
                patch.object(store, "DIRECTORY", Path(folder.name)), \
                patch.object(autopilot_service.lease_guard, "Guard", return_value=guard), \
                patch.object(autopilot_service.subprocess, "Popen", return_value=FakeChild()) as popen, \
                patch.object(autopilot_service, "terminate_child", stop), \
                patch.object(autopilot_service.time, "sleep"):
            autopilot_service.run()
        self.assertEqual(popen.call_count, 1, "no new worker after the lock was lost")
        self.assertTrue(stop.called, "the worker of the losing supervisor must be stopped")
        guard.close.assert_called_once()
        log = (Path(folder.name) / "service.log").read_text(encoding="utf-8")
        self.assertIn("Another supervisor owns the service lock now", log)
        probe = lease_guard._try_lock(Path(folder.name) / "service.lock")
        self.assertIsNotNone(probe, "the supervisor must release its lock when it stops")
        probe.close()


class WorkerTests(unittest.TestCase):
    def test_worker_leaves_leadership_when_another_worker_owns_the_lock(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # run() leaves SQLite handles to GC
        self.addCleanup(folder.cleanup)
        stop_all = threading.Event()
        guard = MagicMock()

        def lost():
            stop_all.set()  # end run() after this lease, like a shutdown
            return "lost"

        guard.check.side_effect = lost
        idle = lambda lease_stop, *rest: lease_stop.wait(5)
        with patch.object(store, "DIRECTORY", Path(folder.name)), \
                patch.object(autopilot, "_stop", stop_all), \
                patch.object(lease_guard, "Guard", return_value=guard), \
                patch.object(autopilot, "reconcile_versions"), \
                patch.object(autopilot, "trainer", idle), \
                patch.object(autopilot, "feeder", idle), \
                patch.object(operations, "run", idle), \
                patch.object(mcx_feed, "run", idle), \
                patch.object(autopilot, "cycle") as cycle:
            autopilot.run()
        cycle.assert_not_called()
        guard.close.assert_called_once()
        with patch.object(store, "DIRECTORY", Path(folder.name)):
            with store.connect() as conn:
                kinds = [row["kind"] for row in conn.execute("SELECT kind FROM events")]
        self.assertIn("lease_lost", kinds)


if __name__ == "__main__":
    unittest.main()
