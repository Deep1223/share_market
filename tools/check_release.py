"""Run local release gates against isolated test state; no MT5, credentials or production database access."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fingerprint():
    digest = hashlib.sha256()
    paths = [*ROOT.glob("app/*.py"), *ROOT.glob("tests/*.py"), *ROOT.glob("web/src/**/*.ts"),
             *ROOT.glob("web/src/**/*.tsx"), *ROOT.glob("tools/*.ps1"), *ROOT.glob("tools/mt5/*.mq5"),
             ROOT / "start.bat", ROOT / "requirements.lock", ROOT / "web/package-lock.json"]
    for path in sorted(paths):
        if path.is_file():
            digest.update(path.relative_to(ROOT).as_posix().encode()); digest.update(path.read_bytes())
    return digest.hexdigest()


def main():
    initial = fingerprint()
    results = []
    with tempfile.TemporaryDirectory(prefix="candlecast-release-") as folder:
        env = {**os.environ, "CANDLECAST_PREVIEW": "1", "CANDLECAST_MARKET_DIR": folder,
               "CANDLECAST_MODELS_DIR": str(Path(folder) / "models"), "CANDLECAST_BACKUP_DIR": str(Path(folder) / "backups"),
               "CANDLECAST_BROKER_FILE": str(Path(folder) / "broker.json"), "CANDLECAST_MONGO_URI": ""}
        steps = [("backend_and_recovery", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"], ROOT),
                 ("frontend_types", ["node", "node_modules/typescript/bin/tsc", "--noEmit"], ROOT / "web"),
                 ("production_build", ["node", "node_modules/vite/bin/vite.js", "build"], ROOT / "web")]
        for name, command, cwd in steps:
            print(f"Running {name}", flush=True)
            try:
                result = subprocess.run(command, cwd=cwd, env=env, timeout=900)
                code = result.returncode
            except (OSError, subprocess.TimeoutExpired) as exc:
                print(f"{name}: {type(exc).__name__}", flush=True); code = 1
            results.append({"check": name, "exit_code": code})
            if code:
                break
    final = fingerprint()
    report = {"at": datetime.now(timezone.utc).isoformat(), "source_before": initial, "source_after": final,
              "source_changed_during_checks": initial != final, "checks": results,
              "passed": len(results) == 3 and all(r["exit_code"] == 0 for r in results) and initial == final}
    output = ROOT / "models/autopilot/operations/release-check.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
