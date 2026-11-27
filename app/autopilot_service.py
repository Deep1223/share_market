"""Per-user Windows sign-in supervisor; only launches the virtual research worker."""
import logging
import os
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import autopilot_store as store, research
from .config import PREVIEW, ROOT


def terminate_child(child):
    if child.poll() is not None:
        return
    if os.name == "nt":
        # Windows venv launchers can create an interpreter child; terminating only the launcher leaves it alive.
        subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                       timeout=20, check=False)
    else:
        child.terminate()


def run():
    if PREVIEW:
        return
    store.DIRECTORY.mkdir(parents=True, exist_ok=True)
    try:
        lease = research.run_lock(store.DIRECTORY / "service.lock")
        lease.__enter__()
    except ValueError:
        return  # login launcher or another supervisor already owns this service
    logger = logging.getLogger("autopilot_service")
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(store.DIRECTORY / "service.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(handler)
    executable = Path(sys.executable).with_name("python.exe") if os.name == "nt" else Path(sys.executable)
    child = None
    delay = 30
    try:
        while True:
            started = time.time()
            try:
                child = subprocess.Popen(
                    [str(executable), "-u", "-m", "app.autopilot"], cwd=ROOT,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace",
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                logger.info("Research worker started, pid=%s", child.pid)

                def capture(process):
                    with process.stdout:
                        for line in process.stdout:
                            logger.info("%s", line.rstrip()[:4000])

                reader = threading.Thread(target=capture, args=(child,), daemon=True)
                reader.start()
                while child.poll() is None:
                    time.sleep(15)
                    try:
                        with store.connect() as conn:
                            heartbeat = store.get(conn, "heartbeat", int(started * 1000))
                        if store.now_ms() - max(heartbeat, int(started * 1000)) > 15 * 60_000:
                            logger.error("No worker heartbeat for 15 minutes; restarting child")
                            terminate_child(child)
                            break
                    except Exception:
                        logger.exception("Cannot read research heartbeat")
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    terminate_child(child)
                    child.wait()
                reader.join(timeout=5)
                logger.warning("Research worker exited, code=%s", child.returncode)
            except Exception:
                logger.exception("Research worker launch failed")
            if time.time() - started > 600:
                delay = 30
            logger.info("Retry in %s seconds", delay)
            time.sleep(delay)
            delay = min(300, delay * 2)
    finally:
        if child is not None and child.poll() is None:
            terminate_child(child)
        handler.close()
        logger.removeHandler(handler)
        lease.__exit__(None, None, None)


if __name__ == "__main__":
    run()
