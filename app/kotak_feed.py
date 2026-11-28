"""Kotak Neo credentials, TOTP and the market-feed worker process (standard library only).

The Kotak SDK (kotakneoapi) needs pandas < 3, so it lives in its own environment (.venv-kotak) and runs as a separate
process, app/kotak_worker.py, that writes depth snapshots through tick_store. This module is imported by both
environments: it must not import anything outside the standard library.

Credentials (consumer key, mobile, UCC, MPIN, TOTP secret) are encrypted with Windows DPAPI for this Windows user and
kept in %APPDATA%/candlecast/kotak.dat: never in the project, git, the cloud copy, logs, status files or API replies.
Only the market feed is used; no order API is ever called.
"""
import base64
import ctypes
import hashlib
import hmac
import json
import os
import re
import struct
import time
from ctypes import wintypes
from pathlib import Path

from .config import ROOT
from . import tick_store

FIELDS = ("consumer_key", "mobile_number", "ucc", "mpin", "totp_secret")
ENTROPY = b"CandleCast Kotak Neo market feed"


def secrets_file() -> Path:
    return Path(os.environ.get("CANDLECAST_KOTAK_FILE")
                or Path(os.environ.get("APPDATA", str(Path.home()))) / "candlecast" / "kotak.dat")


def python() -> Path:
    return Path(os.environ.get("CANDLECAST_KOTAK_PYTHON") or ROOT / ".venv-kotak" / "Scripts" / "python.exe")


def status_path() -> Path:
    return tick_store.directory() / "status-kotak.json"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    if os.name != "nt":
        raise OSError("Kotak credentials need Windows DPAPI")
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    source = ctypes.create_string_buffer(data, len(data))
    entropy = ctypes.create_string_buffer(ENTROPY, len(ENTROPY))
    blob_in = _Blob(len(data), ctypes.cast(source, ctypes.POINTER(ctypes.c_char)))
    blob_entropy = _Blob(len(ENTROPY), ctypes.cast(entropy, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(blob_in), ctypes.c_wchar_p("CandleCast Kotak"),
                                      ctypes.byref(blob_entropy), None, None, 0x1, ctypes.byref(blob_out))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, ctypes.byref(blob_entropy), None, None, 0x1,
                                        ctypes.byref(blob_out))
    if not ok:
        raise OSError("Windows could not " + ("encrypt" if protect else "decrypt") + " the Kotak credentials")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _clean(values: dict) -> dict:
    out = {key: str(values.get(key) or "").strip() for key in FIELDS}
    if not re.fullmatch(r"[A-Za-z0-9._-]{8,200}", out["consumer_key"]):
        raise ValueError("Consumer key: copy it from Kotak Neo app → More → Trade API")
    digits = re.sub(r"[\s-]", "", out["mobile_number"])
    if re.fullmatch(r"\d{10}", digits):
        digits = "+91" + digits
    if not re.fullmatch(r"\+\d{11,14}", digits):
        raise ValueError("Mobile number: the one registered with Kotak, e.g. +919876543210")
    out["mobile_number"] = digits
    if not re.fullmatch(r"[A-Za-z0-9]{3,20}", out["ucc"]):
        raise ValueError("UCC: your Kotak client code")
    if not re.fullmatch(r"\d{4,6}", out["mpin"]):
        raise ValueError("MPIN: 4 to 6 digits")
    secret = re.sub(r"\s", "", out["totp_secret"]).upper()
    try:
        if len(base64.b32decode(secret + "=" * (-len(secret) % 8))) < 10:
            raise ValueError
    except (ValueError, base64.binascii.Error):
        raise ValueError("TOTP secret: the text key shown with Kotak's authenticator QR code (letters A-Z, 2-7)")
    out["totp_secret"] = secret
    return out


def save(values: dict) -> dict:
    clean = _clean(values)
    path = secrets_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(_dpapi(json.dumps(clean).encode("utf-8"), True))
    os.replace(temporary, path)
    return view()


def credentials() -> dict | None:
    try:
        values = json.loads(_dpapi(secrets_file().read_bytes(), False))
    except (OSError, ValueError):
        return None
    return values if all(values.get(key) for key in FIELDS) else None


def configured() -> bool:
    return secrets_file().is_file()


def forget() -> dict:
    try:
        secrets_file().unlink()
    except FileNotFoundError:
        pass
    return view()


def totp(secret: str, at: float | None = None, digits: int = 6, step: int = 30) -> str:
    """RFC 6238 time-based one-time code (SHA-1), as authenticator apps make it."""
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    counter = int((time.time() if at is None else at) // step)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 10 ** digits
    return str(code).zfill(digits)


def write_status(**values) -> None:
    path = status_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps({**values, "updated_at": int(time.time() * 1000)}, indent=1, allow_nan=False,
                                    default=str), encoding="utf-8")
    os.replace(temporary, path)


def read_status() -> dict:
    try:
        return json.loads(status_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "not_started"}


def test(timeout: int = 90) -> dict:
    """One login + contract lookup in the Kotak environment (no streaming, no orders)."""
    import subprocess
    if not configured():
        return {"ok": False, "error": "Save the Kotak Neo details first"}
    if not python().is_file():
        return {"ok": False, "error": "Kotak environment missing: run setup_kotak.bat once"}
    try:
        done = subprocess.run([str(python()), "-u", "-m", "app.kotak_worker", "--test"], cwd=ROOT,
                              capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Kotak did not answer within {timeout} s"}
    lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
    try:
        return json.loads(lines[-1])
    except (IndexError, ValueError):
        return {"ok": False, "error": f"Kotak worker exited with code {done.returncode}"}


def view() -> dict:
    """What the Settings page may show: never a secret, only hints."""
    values = credentials() if configured() else None
    return {"configured": configured(), "readable": bool(values), "environment_ready": python().is_file(),
            "mobile_hint": values and "…" + values["mobile_number"][-4:], "ucc": values and values["ucc"],
            "feed": read_status()}
