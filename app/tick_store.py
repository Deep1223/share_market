"""Tick and market-depth files inside the project folder (never a database).

Layout: <root>/<exchange>/<SYMBOL>/<YYYY-MM-DD IST>/<HH>.jsonl while that hour is being written, then <HH>.jsonl.gz.
One JSON object per line: {"r": local receipt ms, "sym", "ex", "mode", "d": the feed's data exactly as received}.
Every line is flushed within about a second; a crash loses at most the unfinished last line, which readers skip.
"""
import gzip
import json
import os
import time
from datetime import datetime
from pathlib import Path

from .config import ROOT
from .days import IST

FLUSH_SECONDS = 1.0


def directory() -> Path:
    return Path(os.environ.get("CANDLECAST_TICK_DIR") or ROOT / "data" / "ticks")


def _safe(name: str) -> str:
    cleaned = "".join(ch for ch in str(name).upper() if ch.isalnum() or ch in "-_")
    if not cleaned:
        raise ValueError(f"Unusable symbol name {name!r}")
    return cleaned


def segment(exchange: str, symbol: str, received_ms: int) -> Path:
    at = datetime.fromtimestamp(received_ms / 1000, IST)
    return directory() / exchange.lower() / _safe(symbol) / at.strftime("%Y-%m-%d") / f"{at:%H}.jsonl"


class Writer:
    """Append-only writer; one open file per symbol. Finished hours are compressed as soon as a new hour starts."""

    def __init__(self, exchange: str = "mcx"):
        self.exchange = exchange.lower()
        self.handles: dict[str, tuple[Path, object]] = {}
        self.hours: dict[str, int] = {}
        self.last_flush = time.monotonic()
        self.written = 0

    def write(self, symbol: str, mode, data: dict, received_ms: int) -> None:
        hour = (int(received_ms) + 19_800_000) // 3_600_000  # IST hour number: the file changes only with it
        current = self.handles.get(symbol)
        path = current[0] if current is not None and self.hours.get(symbol) == hour else             segment(self.exchange, symbol, received_ms)
        self.hours[symbol] = hour
        if current is None or current[0] != path:
            if current is not None:
                current[1].close()
                compress(current[0])
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = path.open("ab")
            if handle.tell():
                with path.open("rb") as existing:  # a crash may have left half a line: start on a fresh one
                    existing.seek(-1, os.SEEK_END)
                    if existing.read(1) != b"\n":
                        handle.write(b"\n")
            current = self.handles[symbol] = (path, handle)
        line = json.dumps({"r": int(received_ms), "sym": symbol, "ex": self.exchange.upper(), "mode": mode, "d": data},
                          separators=(",", ":"), allow_nan=False)
        current[1].write(line.encode("utf-8") + b"\n")
        self.written += 1
        if time.monotonic() - self.last_flush >= FLUSH_SECONDS:
            self.flush()

    def flush(self) -> None:
        for _, handle in self.handles.values():
            handle.flush()
        self.last_flush = time.monotonic()

    def close(self) -> None:
        for path, handle in self.handles.values():
            handle.close()
            if path != segment(self.exchange, path.parent.parent.name, int(time.time() * 1000)):
                compress(path)
        self.handles.clear()


def _complete_lines(raw: bytes) -> bytes:
    end = raw.rfind(b"\n")
    return raw[:end + 1] if end >= 0 else b""


def compress(path: Path) -> Path | None:
    """Gzip one finished hour atomically, then remove the raw file. Returns the .gz path (None if nothing to keep)."""
    path = Path(path)
    if not path.is_file():
        return None
    body = _complete_lines(path.read_bytes())
    if not body:
        path.unlink()
        return None
    target = path.with_suffix(".jsonl.gz")
    number = 1
    while target.exists():  # never overwrite an earlier archive of the same hour
        number += 1
        target = path.with_name(f"{path.stem}.{number}.jsonl.gz")
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_bytes(gzip.compress(body, compresslevel=6))
    os.replace(temporary, target)
    path.unlink()
    return target


def compact(now_ms: int | None = None) -> int:
    """Compress every raw hour that is no longer being written (e.g. left behind by a crash)."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    count = 0
    for path in directory().glob("*/*/*/*.jsonl"):
        exchange, symbol = path.parent.parent.parent.name, path.parent.parent.name
        if path != segment(exchange, symbol, now_ms) and compress(path):
            count += 1
    return count


def _lines(path: Path):
    try:
        raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    except (OSError, EOFError):
        return
    for line in raw.splitlines():
        try:
            yield json.loads(line)
        except ValueError:
            continue  # an unfinished line from a crash


def read(exchange: str, symbol: str, days: list[str] | None = None):
    """All records of one symbol in time order, optionally only for the given IST dates."""
    base = directory() / exchange.lower() / _safe(symbol)
    if not base.is_dir():
        return
    for day in sorted(p for p in base.iterdir() if p.is_dir()):
        if days is not None and day.name not in days:
            continue
        files = sorted(list(day.glob("*.jsonl.gz")) + list(day.glob("*.jsonl")), key=lambda p: p.name)
        rows = [row for path in files for row in _lines(path)]
        rows.sort(key=lambda row: row.get("r", 0))
        yield from rows


def symbols(exchange: str = "mcx") -> list[str]:
    base = directory() / exchange.lower()
    return sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []


def stats(exchange: str = "mcx") -> dict:
    total, files, per_symbol = 0, 0, {}
    for symbol in symbols(exchange):
        days, size = set(), 0
        for path in (directory() / exchange.lower() / symbol).glob("*/*.jsonl*"):
            if path.name.endswith(".tmp"):
                continue
            size += path.stat().st_size
            files += 1
            days.add(path.parent.name)
        per_symbol[symbol] = {"bytes": size, "days": len(days), "first_day": min(days, default=None),
                              "last_day": max(days, default=None)}
        total += size
    return {"folder": str(directory()), "bytes": total, "files": files, "symbols": per_symbol}
