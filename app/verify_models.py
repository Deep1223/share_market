"""Validate every active Chart Model and optionally record a real prediction matrix.

Usage: python -m app.verify_models [--record]
"""
import json
import math
import sys

import lightgbm as lgb

from .config import MARKETS, ROOT
from .db import connect
from .features import FEATURES

INTERVALS = {"15m": 15, "1h": 60, "1d": 1440}


def verify(record: bool = False) -> dict:
    conn = connect()
    checks = []
    data = {}
    try:
        expected_symbols = set(MARKETS["forex"])
        stored_symbols = {row[0] for row in conn.execute("SELECT DISTINCT symbol FROM candles")}
        unexpected = stored_symbols - expected_symbols
        if unexpected:
            raise RuntimeError(f"Unexpected candle symbols in the permanent database: {sorted(unexpected)}")
        for interval, minutes in INTERVALS.items():
            data[interval] = {
                symbol: conn.execute("SELECT COUNT(*) FROM candles WHERE symbol=? AND interval=?",
                                     (symbol, interval)).fetchone()[0]
                for symbol in MARKETS["forex"]
            }
            active = conn.execute(
                "SELECT id, name, path, metrics FROM models WHERE interval=? AND market='forex' AND active=1",
                (interval,),
            ).fetchall()
            if len(active) != 1:
                raise RuntimeError(f"{interval}: expected one active model, found {len(active)}")
            model_id, name, relative, raw_metrics = active[0]
            path = ROOT / relative
            if not path.is_file():
                raise RuntimeError(f"{interval}: model file is missing: {path}")
            booster = lgb.Booster(model_file=str(path))
            if booster.feature_name() != FEATURES:
                raise RuntimeError(f"{interval}: feature mismatch: {booster.feature_name()}")
            metrics = json.loads(raw_metrics or "{}")
            for symbol in MARKETS["forex"]:
                last = conn.execute(
                    "SELECT ts FROM candles WHERE symbol=? AND interval=? ORDER BY ts DESC LIMIT 1",
                    (symbol, interval),
                ).fetchone()
                if last is None:
                    raise RuntimeError(f"{symbol} {interval}: no candles")
                checks.append({"symbol": symbol, "interval": interval, "minutes": minutes,
                               "model_id": model_id, "model": name, "last_ts": int(last[0]),
                               "accuracy": metrics.get("accuracy")})
    finally:
        conn.close()

    if record:
        # The same call the chart page makes (server.chart_call): it picks the newest FINAL stored candle itself,
        # predicts the exact next bar and records the row with its timing, marked origin "verify". Until 2026-11-24
        # this passed the newest stored candle, which MT5 stores while it is still forming, and its rows were scored
        # in the chart's history like any other call.
        from . import server
        server._models.clear()
        conn = connect()
        try:
            for check in checks:
                check.pop("last_ts")
                result = server.chart_call(conn, check["symbol"], check["interval"], origin="verify")
                if result["state"] in ("call", "wait") and "probability" in result:
                    probability = float(result["probability"])
                    if result["direction"] not in {"up", "down"} or not math.isfinite(probability) \
                            or not 50 <= probability <= 100:
                        raise RuntimeError(f"Invalid prediction for {check['symbol']} {check['interval']}: {result}")
                elif result["state"] not in ("call", "wait", "waiting", "stale"):
                    raise RuntimeError(f"Unknown call state for {check['symbol']} {check['interval']}: {result}")
                check["prediction"] = result
        finally:
            conn.close()

    return {"ok": True, "symbols": list(MARKETS["forex"]), "data": data, "models": len(INTERVALS),
            "predictions": len(checks) if record else 0, "checks": checks}


if __name__ == "__main__":
    print(json.dumps(verify("--record" in sys.argv[1:]), indent=2))
