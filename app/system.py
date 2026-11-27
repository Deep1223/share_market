import ctypes
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from .config import MARKET_DIR

if os.name == "nt":
    import msvcrt
else:
    import fcntl

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

_locks = {}  # name -> open lock file, held until the process exits


def disk_problem() -> str | None:
    """Why the data folder's drive can't be used right now, or None."""
    try:
        if Path(MARKET_DIR.anchor).exists():
            return None
        return f"{MARKET_DIR.anchor} not found: the data folder {MARKET_DIR} is on a drive that isn't there."
    except OSError as e:  # a locked drive raises here instead of looking missing
        return f"{MARKET_DIR.anchor} can't be read ({e.strerror or e}): the data folder is {MARKET_DIR}."


def single_instance(name: str) -> bool:
    """True if this process now holds <market dir>/<name>.lock, so only one such worker runs at a time."""
    if name in _locks:
        return True
    MARKET_DIR.mkdir(parents=True, exist_ok=True)
    f = open(MARKET_DIR / f"{name}.lock", "a+")
    f.seek(0)
    try:
        if os.name == "nt":
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)  # every process locks the same byte
        else:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _locks[name] = f
    return True


def keep_awake() -> None:
    """Stop Windows from sleeping while this process runs (the screen may still turn off).

    Released automatically when the process exits.
    """
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


def nap(seconds: float) -> None:
    """time.sleep that ends on time across the laptop's sleep. Windows doesn't count its sleep against a
    waiting thread's timeout, so after waking a 1-hour time.sleep would still run out its hour; this checks the
    wall clock every 30 seconds instead, so every loop picks up within half a minute of the laptop waking."""
    end = time.time() + seconds
    while (left := end - time.time()) > 0:
        time.sleep(min(30.0, left))


def logger(name: str) -> Callable[[str], None]:
    """print() with a timestamp that also appends to <market dir>/logs/<name>.log."""
    path = MARKET_DIR / "logs" / f"{name}.log"

    def say(msg: str) -> None:
        line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
        try:
            print(line, flush=True)
        except UnicodeEncodeError:  # a console that can't show a character (cp1252 and ₹): print what it can
            encoding = getattr(sys.stdout, "encoding", None) or "ascii"
            print(line.encode(encoding, errors="replace").decode(encoding), flush=True)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:  # the data folder's disk is missing: the line was printed, just not logged
            pass

    return say
