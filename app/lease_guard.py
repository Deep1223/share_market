"""Notice when a held file lock vanishes under a running process, then win it back or step aside.

The project drive (G:) is a USB drive that can reset when Windows wakes from standby. Every open handle on it dies,
and the OS lock dies with it, while the process keeps running. A second supervisor or worker can then take the
same lock. Each holder writes its PID next to the lock file, so a probe can tell "still mine" from "taken by another".
"""
import os
from pathlib import Path


def _try_lock(path):
    """Take byte 0 through a fresh handle without waiting. None when another handle holds it.

    Opening the file can raise OSError (drive missing). The caller treats that as "unknown", not as contention.
    """
    handle = Path(path).open("a+b")
    try:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    except BaseException:
        handle.close()
        raise
    return handle


class Guard:
    """Watches a lock this process already holds. The original lock stays with its caller."""

    def __init__(self, path):
        self.path = Path(path)
        self.owner_path = self.path.with_name(self.path.name + ".owner")
        self.pid = os.getpid()
        self.handle = None  # set only after a re-acquire
        self._write_owner()

    def _write_owner(self):
        try:
            self.owner_path.write_text(str(self.pid), encoding="ascii")
        except OSError:
            pass

    def owner(self):
        try:
            return int(self.owner_path.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            return None

    def check(self):
        """Return "ok", "reacquired" or "lost".

        "ok": the lock is still held and the owner file names this process (or can't be read).
        "reacquired": nobody held the lock any more, so this process took it again with a new handle.
        "lost": another process holds the lock now. The caller must stop acting as the owner.
        A drive that can't be opened reads as "ok"; the next check decides.
        """
        try:
            handle = _try_lock(self.path)
        except OSError:
            return "ok"
        if handle is None:
            owner = self.owner()
            return "lost" if owner is not None and owner != self.pid else "ok"
        self.close()
        self.handle = handle
        self._write_owner()
        return "reacquired"

    def close(self):
        if self.handle is not None:
            try:
                self.handle.close()
            except OSError:
                pass
            self.handle = None


def reopen(handler):
    """Drop a log stream whose file handle may have died with the drive. The next record opens the file again."""
    handler.acquire()
    try:
        stream, handler.stream = handler.stream, None
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
    finally:
        handler.release()
