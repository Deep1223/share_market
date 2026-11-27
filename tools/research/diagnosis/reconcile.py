"""Reconcile every recorded CandleCast forecast with the exact candle it was about.

Reads the live databases read-only and writes docs/diagnosis/forecast_reconciliation.csv:
one row per recorded forecast (legacy Chart Model predictions, Research Autopilot forecasts, daily signals),
with the issue time against the source/target candles, the exact target close, the close the legacy
/api/history panel used (next available candle), outcome and a scoring status.

Usage: .venv\\Scripts\\python tools/research/diagnosis/reconcile.py
"""
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from app.config import DB_PATH, MEMORY_DB_PATH, MODELS_DIR  # noqa: E402
from app.days import FINAL_AT, IST, next_weekday  # noqa: E402
from app.research_features import near_rollover  # noqa: E402

STEP = {"15m": 15 * 60_000, "1h": 60 * 60_000, "1d": 1440 * 60_000}
LAG = 180_000  # the Autopilot's own limit for a prospective forecast: issued within 3 minutes of the source close
OUT = ROOT / "docs" / "diagnosis" / "forecast_reconciliation.csv"


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def iso(ms) -> str | None:
    if ms is None or (isinstance(ms, float) and not np.isfinite(ms)):
        return None
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def daily_available(ts: int) -> int:
    """A daily candle (dated by its 09:30 IST start) is final at 09:45 IST on the next weekday."""
    day = datetime.fromtimestamp(ts / 1000, IST).date()
    return int(datetime.combine(next_weekday(day), FINAL_AT, IST).timestamp() * 1000)


def end_of(ts: int, interval: str) -> int:
    return daily_available(ts) if interval == "1d" else ts + STEP[interval]


def file_hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def main() -> pd.DataFrame:
    app = ro(DB_PATH)
    candles = pd.read_sql("SELECT symbol, interval, ts, open, high, low, close FROM candles "
                          "WHERE interval IN ('15m','1h','1d')", app)
    by_key = {(r.symbol, r.interval, int(r.ts)): r for r in candles.itertuples()}
    series = {k: g.sort_values("ts").reset_index(drop=True) for k, g in candles.groupby(["symbol", "interval"])}
    now = int(datetime.now(timezone.utc).timestamp() * 1000)

    rows = []
    preds = pd.read_sql("SELECT p.id, p.model_id, p.symbol, p.interval, p.ts AS target_ts, p.prob_up, p.created_at, "
                        "m.name, m.path, m.created_at AS model_created, m.metrics FROM predictions p "
                        "JOIN models m ON m.id = p.model_id ORDER BY p.id", app)
    # What the legacy history panel shows: per target, the highest-id prediction (ORDER BY ts DESC, id DESC).
    shown = set(preds.sort_values(["target_ts", "id"], ascending=False).drop_duplicates(
        ["symbol", "interval", "target_ts"]).id)
    first = set(preds.sort_values("id").drop_duplicates(["symbol", "interval", "target_ts"]).id)
    for p in preds.itertuples():
        step = STEP[p.interval]
        source_ts = int(p.target_ts) - step  # the server stored last_ts + minutes
        issued = int(pd.Timestamp(p.created_at, tz="UTC").value // 1_000_000)
        metrics = json.loads(p.metrics or "{}")
        rows.append(dict(
            source="chart_model_legacy", record_id=f"predictions:{p.id}", symbol=p.symbol, interval=p.interval,
            model_version=p.name, model_file_sha256=file_hash(ROOT / p.path),
            model_created_utc=p.model_created, model_data_until_utc=iso(metrics.get("data_until")),
            source_ts=source_ts, issued_ms=issued, target_ts=int(p.target_ts),
            raw_prob_up=float(p.prob_up), calibrated_prob_up=None, calibrator="none (raw LightGBM output served)",
            ui_shown_in_history=p.id in shown, first_issued_for_target=p.id in first))

    a = ro(MODELS_DIR / "autopilot" / "automation.db")
    a.row_factory = sqlite3.Row
    for f in a.execute("SELECT f.*, c.status, c.manifest FROM forecasts f JOIN candidates c ON c.id=f.candidate_id"):
        manifest = json.loads(f["manifest"])
        rows.append(dict(
            source="research_autopilot", record_id=f"forecasts:{f['id']}", symbol=f["symbol"], interval=f["interval"],
            model_version=f"{f['candidate_id'][:12]} ({manifest['selected']}, {f['status']})",
            model_file_sha256=manifest["checksums"]["direction"][:16], model_created_utc=None,
            model_data_until_utc=iso(manifest.get("data_cutoff")), source_ts=int(f["source_ts"]),
            issued_ms=int(f["issued_at"]), target_ts=int(f["target_ts"]), raw_prob_up=None,
            calibrated_prob_up=float(f["prob_up"]),
            calibrator=f"platt slope={manifest['calibrator']['slope']:.3f} intercept={manifest['calibrator']['intercept']:.3f}",
            ui_shown_in_history=False, first_issued_for_target=True, autopilot_resolution=f["resolution"],
            autopilot_outcome=f["outcome"]))

    mem = ro(MEMORY_DB_PATH)
    daily = series
    for model, symbol, as_of, prob_up, detail, created in mem.execute(
            "SELECT model, symbol, as_of, prob_up, detail, created_at FROM signals WHERE instr(model,'@')=0"):
        source_ts = int(datetime.combine(datetime.fromisoformat(as_of).date(), datetime.min.time(),
                                         timezone.utc).timestamp() * 1000) + 4 * 3_600_000
        target_day = next_weekday(datetime.fromisoformat(as_of).date())
        target_ts = int(datetime.combine(target_day, datetime.min.time(), timezone.utc).timestamp() * 1000) + 4 * 3_600_000
        rows.append(dict(
            source=f"daily_signal:{model}", record_id=f"signals:{model}:{symbol}:{as_of}", symbol=symbol, interval="1d",
            model_version=(json.loads(detail or "{}") or {}).get("name"), model_file_sha256=None, model_created_utc=None,
            model_data_until_utc=None, source_ts=source_ts,
            issued_ms=int(pd.Timestamp(created, tz="UTC").value // 1_000_000), target_ts=target_ts,
            raw_prob_up=float(prob_up), calibrated_prob_up=None, calibrator="none",
            ui_shown_in_history=False, first_issued_for_target=True))

    out = []
    for r in rows:
        interval, symbol = r["interval"], r["symbol"]
        source_end = end_of(r["source_ts"], interval)
        target_end = end_of(r["target_ts"], interval)
        src = by_key.get((symbol, interval, r["source_ts"]))
        tgt = by_key.get((symbol, interval, r["target_ts"]))
        s = series[(symbol, interval)]
        later = s[s.ts >= r["target_ts"]]
        nxt = later.iloc[0] if len(later) else None
        p_used = r["calibrated_prob_up"] if r["calibrated_prob_up"] is not None else r["raw_prob_up"]
        direction = "up" if p_used >= .5 else "down"
        issued = r["issued_ms"]
        if issued < source_end:
            timing = "source_candle_still_forming"
        elif issued >= target_end:
            timing = "issued_after_target_closed"
        elif issued - source_end > LAG:
            timing = "late_target_partly_elapsed"
        else:
            timing = "prospective"
        rollover = bool(near_rollover(pd.Series([source_end, target_end])).any()) if interval != "1d" else False
        status, actual, close, move = None, None, None, None
        if tgt is None:
            status = "pending" if target_end > now else "no_exact_target_candle"
        elif target_end > now:
            status = "pending"
        elif src is None:
            status = "missing_source_candle"
        else:
            close = float(tgt.close)
            move = close / float(src.close) - 1
            actual = "up" if move > 0 else "down" if move < 0 else "flat"
            status = "scored"
        hit = None if actual in (None, "flat") else int(actual == direction)
        evidence = status == "scored" and timing == "prospective" and not rollover
        against_intrabar = None
        if tgt is not None and src is not None:
            if direction == "up":
                against_intrabar = bool(float(tgt.low) < float(src.close))
            else:
                against_intrabar = bool(float(tgt.high) > float(src.close))
        ui_close = float(nxt.close) if nxt is not None else None
        out.append({
            **{k: r.get(k) for k in ("source", "record_id", "symbol", "interval", "model_version", "model_file_sha256",
                                     "model_created_utc", "model_data_until_utc")},
            "source_ts_utc": iso(r["source_ts"]), "source_final_utc": iso(source_end),
            "issued_utc": iso(issued), "issue_minus_source_final_min": round((issued - source_end) / 60_000, 2),
            "target_ts_utc": iso(r["target_ts"]), "target_end_utc": iso(target_end),
            "target_weekday": datetime.fromtimestamp(r["target_ts"] / 1000, timezone.utc).strftime("%a"),
            "reference_price": float(src.close) if src is not None else None,
            "raw_prob_up": r["raw_prob_up"], "calibrated_prob_up": r["calibrated_prob_up"], "calibrator": r["calibrator"],
            "displayed_direction": direction, "displayed_pct": round(100 * max(p_used, 1 - p_used), 1),
            "exact_target_close": close, "outcome_move_bps": None if move is None else round(move * 1e4, 2),
            "actual": actual, "hit": hit, "scoring_status": status, "timing": timing, "rollover_band": rollover,
            "counts_as_forward_evidence": evidence,
            "price_went_against_intrabar": against_intrabar,
            "legacy_history_candle_utc": iso(int(nxt.ts)) if nxt is not None else None,
            "legacy_history_close": ui_close,
            "legacy_history_uses_other_candle": nxt is not None and int(nxt.ts) != r["target_ts"],
            "ui_shown_in_history": r["ui_shown_in_history"], "first_issued_for_target": r["first_issued_for_target"],
            "autopilot_resolution": r.get("autopilot_resolution"), "autopilot_outcome": r.get("autopilot_outcome"),
        })
    df = pd.DataFrame(out)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)
    return df


if __name__ == "__main__":
    table = main()
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 50)
    print(f"{len(table)} recorded forecasts -> {OUT.relative_to(ROOT)}")
    print(pd.crosstab([table.source, table.interval], table.timing, margins=True))
    print(pd.crosstab([table.source, table.interval], table.scoring_status, margins=True))
    ev = table[table.counts_as_forward_evidence]
    print("forward evidence rows:", len(ev))
    print(ev.groupby(["source", "interval"]).agg(n=("hit", "size"), scored=("hit", "count"), hits=("hit", "sum")))
    sc = table[table.scoring_status == "scored"]
    print("all scored rows (any timing):")
    print(sc.groupby(["source", "interval", "timing"]).agg(n=("hit", "size"), hits=("hit", "sum"), flats=("actual", lambda a: (a == "flat").sum())))
    print("legacy history used other candle:", int(table.legacy_history_uses_other_candle.sum()))
