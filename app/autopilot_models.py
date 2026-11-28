"""Fresh immutable model bundles. Historical reports choose a recipe; every refit earns new forward evidence."""
import hashlib
import json
import uuid
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import autopilot_store as store, research
from .config import TICKERS
from .research_features import VERSION, prepare


def fit_bundle(record, raw, now_ms=None):
    """Train on current known outcomes, reserving the final 15% solely for probability calibration."""
    cutoff = now_ms if now_ms is not None else store.now_ms()
    interval, config = record["config"]["interval"], record["config"]
    frame, _ = prepare(raw, interval, cutoff)
    days = sorted(frame.date.unique())[-config["max_days"]:]
    rows = frame[frame.date.isin(days)].dropna(subset=["label", "label_end_ts", "ret_96", "ret_12"])
    days = sorted(rows.date.unique())
    if len(days) < 200:
        raise ValueError("Need 200 known-outcome days to create a forward candidate")
    split = days[int(len(days) * .85)]
    calibration = rows[rows.date >= split]
    training = rows[(rows.date < split) & (rows.label_end_ts < calibration.available_ts.min())]
    if training.symbol.nunique() != 3 or calibration.symbol.nunique() != 3:
        raise ValueError("Every pair needs training and calibration coverage")
    features = record["report"]["features"]
    candidate_id = uuid.uuid4().hex
    directory = store.DIRECTORY / "bundles" / candidate_id
    directory.mkdir(parents=True)
    with research.run_lock():
        model = research._fit(training, features)
        calibrator = research.fit_calibrator(calibration.label, model.predict(calibration[features]))
        models = {"direction": model}
        for name, alpha in (("q10", .1), ("q50", .5), ("q90", .9)):
            models[name] = research._fit(training, features, "quantile", alpha)
        checksums = {}
        for name, fitted in models.items():
            path = directory / f"{name}.txt"
            fitted.save_model(str(path))
            if lgb.Booster(model_file=str(path)).feature_name() != features:
                raise ValueError("Saved feature schema does not match the selected recipe")
            checksums[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        from . import cost_target
        lineage_cost = record["report"].get("cost_target", {})
        if interval == "1h" and lineage_cost.get("kind") == cost_target.JOINT_KIND:
            cost_manifest, cost_checksums = cost_target.fit_joint(
                training, calibration, features, config["costs_bps"], directory)
        else:
            cost_manifest, cost_checksums = cost_target.fit(
                training, calibration, features, config["costs_bps"], directory)
        checksums.update(cost_checksums)
    manifest = {
        "artifact_schema": 2 if cost_manifest.get("kind") else 1,
        "id": candidate_id, "interval": interval, "lineage_run": record["id"], "selected": record["report"]["selected"],
        "features": features, "feature_version": VERSION, "calibrator": calibrator,
        "costs_bps": config["costs_bps"], "prior_up": {s: float(training[training.symbol == s].label.mean()) for s in TICKERS},
        "data_cutoff": cutoff, "training_until": str(training.date.max()), "calibration_until": str(calibration.date.max()),
        "max_days": config["max_days"], "checksums": checksums,
        "historical_evidence_transferred": False,
        "cost_target": cost_manifest,
    }
    research._write(directory / "manifest.json", manifest)
    # Readiness is wall time after fitting, not the earlier data cutoff. It can never backdate predictions.
    ready = store.now_ms()
    with store.connect() as conn:
        conn.execute("INSERT INTO candidates(id,interval,run_id,created_at,ready_at,path,manifest) VALUES (?,?,?,?,?,?,?)",
                     (candidate_id, interval, record["id"], ready, ready, str(directory), json.dumps(manifest)))
        store.event(conn, "candidate_ready", f"{record['report']['selected']} refitted on {config['max_days']} days; forward score starts at zero", interval)
    return candidate_id


class Bundle:
    def __init__(self, candidate):
        self.id = candidate["id"]
        self.manifest = json.loads(candidate["manifest"])
        self.models = {}
        if self.manifest["feature_version"] != VERSION:
            raise ValueError("Feature version changed; a new candidate is required")
        for name, checksum in self.manifest["checksums"].items():
            path = Path(candidate["path"]) / f"{name}.txt"
            if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
                raise ValueError("Model artifact integrity check failed")
            booster = lgb.Booster(model_file=str(path))
            if booster.feature_name() != self.manifest["features"]:
                raise ValueError("Model feature schema mismatch")
            self.models[name] = booster

    def predict(self, frame):
        x = frame[self.manifest["features"]]
        probability = research.calibrated(self.models["direction"].predict(x), self.manifest["calibrator"])
        if self.manifest.get('kind') == 'chart':
            ranges = np.tile(self.manifest['unconditional_ranges'], (len(x),1))
        else:
            ranges = np.sort(np.column_stack([self.models[n].predict(x) for n in ("q10", "q50", "q90")]), axis=1)
        if not np.isfinite(probability).all() or not np.isfinite(ranges).all() or (ranges <= -1).any():
            raise ValueError("Model returned invalid forecasts")
        return probability, ranges

    def cost_predict(self, frame):
        from . import cost_target
        spec = self.manifest.get("cost_target")
        if not spec:
            return None
        x = frame[self.manifest["features"]]
        if spec.get("kind") == cost_target.JOINT_KIND:
            if self.manifest.get("interval") != "1h" or spec.get("class_order") != list(cost_target.CLASS_ORDER):
                raise ValueError("Joint cost artifact has an incompatible interval or class order")
            probability = cost_target.calibrated_joint(
                self.models[spec.get("artifact", "cost_joint")].predict(x, raw_score=True), spec.get("calibrator"))
            probability = cost_target.validate_joint(probability)
            return {name: probability[:, i] for i, name in enumerate(cost_target.CLASS_ORDER)}
        up, down = cost_target.probabilities(*[
            research.calibrated(self.models[name].predict(x), spec["calibrators"][name])
            for name in ("cost_up", "cost_down")])
        return {"up": up, "down": down, "neutral": 1 - up - down}
