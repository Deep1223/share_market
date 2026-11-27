"""Compare archived hourly decisions and independent retrospective AI reviews for an IST date."""
import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from . import ai_review, review_workers, trade_filter
from .config import TICKERS
from .research import _write, run_lock


def read_packet(folder, name, info):
    if Path(name).name != name:
        raise ValueError("Invalid review packet name")
    text = (folder / "packs" / name).read_text(encoding="utf-8")
    if ai_review.sha(text) != info["sha256"]:
        raise ValueError("Review packet checksum mismatch")
    return text


def read_vote(text, info):
    source = int(pd.Timestamp(info["decision_at"], tz=ai_review.IST).timestamp()*1000) - ai_review.HOUR
    return ai_review.parse(text, info["symbol"], source)["decision"]


def codex_votes(folder, manifest, ask):
    dest = folder / "codex-replay-votes"
    # Validate the whole archive before requesting any missing provider responses.
    prompts = {name: read_packet(folder, name, info) for name, info in manifest.items()}
    cached = {}
    for name, info in manifest.items():
        path = dest / (name + ".json")
        if path.is_file():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved["prompt_sha256"] != info["sha256"] or saved["source"] != "codex":
                raise ValueError("Cached Codex vote belongs to a different prompt")
            cached[name] = read_vote(saved["reply"], info)
    if ask:
        dest.mkdir(exist_ok=True)

    def vote(item):
        name, info = item
        path = dest / (name + ".json")
        if name in cached:
            return name, cached[name]
        if not ask:
            return name, None
        text = review_workers.review("codex", prompts[name], 120)
        decision = read_vote(text, info)
        payload = {"source": "codex", "prompt_sha256": info["sha256"], "reply": text}
        _write(path, payload)
        return name, decision

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(vote, manifest.items()))


def run(day, ask_codex=False):
    stamp = pd.Timestamp(day, tz=ai_review.IST)
    folder = ai_review.REPLAYS / stamp.strftime("%Y-%m-%d")
    packs = json.loads((folder / "packs.json").read_text(encoding="utf-8"))
    archive = trade_filter.DIRECTORY / packs["model_id"]
    report = json.loads((archive / "report.json").read_text(encoding="utf-8"))
    forecasts = archive / "predictions.csv.gz"
    if hashlib.sha256(forecasts.read_bytes()).hexdigest() != report["checksums"][forecasts.name]:
        raise ValueError("Forecast archive checksum mismatch")
    rows = pd.read_csv(forecasts)
    rows["ist"] = pd.to_datetime(rows.available_ts, unit="ms", utc=True).dt.tz_convert(ai_review.IST)
    rows = rows.loc[(rows.ist >= stamp) & (rows.ist < stamp + pd.Timedelta(days=1))].copy()
    rows["side"] = rows.long_side.map({1: "UP", 0: "DOWN"})
    manifest = packs["packs"]
    lookup = {(p["decision_at"], p["symbol"]): n for n,p in manifest.items()}
    selected = rows[rows.range_wait]
    if (len(lookup) != len(manifest) or rows.duplicated(["available_ts", "symbol"]).any()
            or set(lookup) != {(r.ist.strftime("%Y-%m-%d %H:%M"), r.symbol) for r in selected.itertuples()}):
        raise ValueError("Selected forecast and review packet keys disagree")
    claude_path = folder / "replies.json"
    saved = json.loads(claude_path.read_text(encoding="utf-8")) if claude_path.is_file() else {}
    if saved and "claude" not in str(saved.get("reviewer", "")).lower():
        raise ValueError("Expected an attributed Claude reply archive")
    claude = {name: read_vote(text, manifest[name]) for name, text in saved.get("replies", {}).items()}
    codex = codex_votes(folder, manifest, ask_codex)
    balances = {m: ai_review.CAPITAL for m in ("model", "claude", "codex", "both")}
    takes = dict.fromkeys(balances, 0)
    table = []
    for hour in pd.date_range(stamp+pd.Timedelta(minutes=30), periods=24, freq="h"):
        part = rows[rows.ist==hour].set_index("symbol")
        record = {"decision_ist": hour.strftime("%Y-%m-%d %H:%M")}
        gains = {m: [] for m in balances}
        for symbol in TICKERS:
            if symbol not in part.index:
                record[symbol] = "No eligible forecast"
                continue
            row = part.loc[symbol]
            record[symbol] = ("TRADE " if row.range_wait else "WAIT ") + row.side
            if not row.range_wait:
                continue
            name = lookup[(record["decision_ist"],symbol)]
            votes = {"claude": claude.get(name), "codex": codex[name]}
            for method, v in votes.items():
                record[symbol+"_"+method] = v or "No vote"
            decisions = {"model": True, "both": all(v=="TAKE" for v in votes.values()),
                         **{m:v=="TAKE" for m,v in votes.items()}}
            for m,take in decisions.items():
                if take:
                    gains[m].append(row.net)
        for m,returns in gains.items():
            if returns:
                balances[m] *= 1 + sum(returns)/len(returns)/10_000
                takes[m] += len(returns)
            record[m+"_balance_inr"] = round(balances[m],2)
        table.append(record)
    pd.DataFrame(table).to_csv(folder/"dual-hourly.csv", index=False, encoding="utf-8-sig")
    result = {"date": day, "model_id": packs["model_id"], "eligible":len(rows), "selected":len(selected),
              "claude_votes":len(claude), "codex_votes":sum(v is not None for v in codex.values()),
              "trades": takes, "end_inr":{m:round(b,2) for m,b in balances.items()},
              "evaluation":"Retrospective reviews. Missing votes skip the trade. Bid closes and estimated trading costs. AI fees excluded."}
    _write(folder/"dual-summary.json",result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day")
    parser.add_argument("--ask-codex", action="store_true", help="Request missing retrospective reviews from Codex")
    args = parser.parse_args()
    with run_lock(ai_review.REPLAYS / "dual-replay.lock"):
        print(json.dumps(run(args.day, args.ask_codex), indent=2))
