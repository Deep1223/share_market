"""Cost-aware targets for the exact next close.

Legacy bundles use two calibrated binary heads. New 1h bundles use one joint DOWN/NEUTRAL/UP model so the three
probabilities are mutually exclusive and sum to one. Both generations keep the same frozen cost-band definition.
"""
import hashlib

import numpy as np

POLICY = "next-close-exceeds-assumed-roundtrip-cost-v1"
JOINT_KIND = "joint_multiclass_v1"
CLASS_ORDER = ("down", "neutral", "up")
CLASS_IDS = {name: i for i, name in enumerate(CLASS_ORDER)}
JOINT_GATE = 0.55


def labels(rows, costs, side):
    """Legacy binary event: the selected side's next-close move strictly exceeds its assumed round-trip cost."""
    result = rows.copy()
    result["label"] = (side * result.next_ret * 10000 > result.symbol.map(costs)).astype(float)
    return result


def joint_labels(rows, costs):
    """Joint target: DOWN below -cost, UP above +cost, otherwise NEUTRAL (boundaries included)."""
    result = rows.copy()
    cost = result.symbol.map(costs).to_numpy(dtype=float)
    move = result.next_ret.to_numpy(dtype=float) * 10000
    if not np.isfinite(cost).all() or not np.isfinite(move).all():
        raise ValueError("Joint cost labels require finite returns and a cost for every symbol")
    result["label"] = np.where(move < -cost, CLASS_IDS["down"],
                               np.where(move > cost, CLASS_IDS["up"], CLASS_IDS["neutral"])).astype(int)
    return result


def probabilities(up, down):
    """Legacy independent binary heads mapped to an up/neutral/down simplex."""
    scale = np.maximum(1., np.asarray(up) + np.asarray(down))
    return np.asarray(up) / scale, np.asarray(down) / scale


def _scores(raw_scores):
    scores = np.asarray(raw_scores, dtype=float)
    if scores.ndim == 1:
        if scores.size % len(CLASS_ORDER):
            raise ValueError("Invalid multiclass score shape")
        scores = scores.reshape(-1, len(CLASS_ORDER))
    if scores.ndim != 2 or scores.shape[1] != len(CLASS_ORDER) or not np.isfinite(scores).all():
        raise ValueError("Joint model must return finite DOWN/NEUTRAL/UP scores")
    return scores


def softmax(raw_scores, temperature=1.0):
    temperature = float(temperature)
    if not np.isfinite(temperature) or temperature <= 0:
        raise ValueError("Temperature must be positive and finite")
    scores = _scores(raw_scores) / temperature
    scores -= scores.max(axis=1, keepdims=True)
    exp = np.exp(np.clip(scores, -60, 60))
    result = exp / exp.sum(axis=1, keepdims=True)
    if not np.isfinite(result).all() or not np.allclose(result.sum(axis=1), 1., atol=1e-8):
        raise ValueError("Joint probabilities are not a valid simplex")
    return result


def _multiclass_log_loss(y, p):
    y = np.asarray(y, dtype=int)
    p = np.asarray(p, dtype=float)
    return float(-np.mean(np.log(np.clip(p[np.arange(len(y)), y], 1e-12, 1))))


def fit_temperature(y, raw_scores):
    """Fit one bounded temperature on the reserved chronological calibration block.

    One scalar preserves class ranking and avoids three independently calibrated probabilities that need ad-hoc
    normalization. The deterministic search keeps the artifact reproducible without another dependency.
    """
    y = np.asarray(y, dtype=int)
    scores = _scores(raw_scores)
    if len(y) < 60 or scores.shape[0] != len(y) or set(np.unique(y)) != set(range(len(CLASS_ORDER))):
        raise ValueError("Joint calibration needs at least 60 rows and all three classes")
    low, high = np.log(.25), np.log(4.)
    best_log, best_loss = 0., float("inf")
    for _ in range(4):
        grid = np.linspace(low, high, 81)
        losses = np.array([_multiclass_log_loss(y, softmax(scores, np.exp(value))) for value in grid])
        i = int(losses.argmin())
        best_log, best_loss = float(grid[i]), float(losses[i])
        step = float(grid[1] - grid[0])
        low, high = max(np.log(.25), best_log - step), min(np.log(4.), best_log + step)
    temperature = float(np.exp(best_log))
    raw_loss = _multiclass_log_loss(y, softmax(scores, 1.))
    return {"method": "temperature_softmax_v1", "temperature": temperature, "fitted": True,
            "rows": int(len(y)), "log_loss_raw": raw_loss, "log_loss_calibrated": best_loss}


def calibrated_joint(raw_scores, calibrator):
    if not calibrator or not calibrator.get("fitted") or calibrator.get("method") != "temperature_softmax_v1":
        raise ValueError("Joint model has no compatible fitted calibrator")
    return softmax(raw_scores, calibrator["temperature"])


def validate_joint(probability):
    p = np.asarray(probability, dtype=float)
    if p.ndim != 2 or p.shape[1] != len(CLASS_ORDER) or not np.isfinite(p).all():
        raise ValueError("Joint probabilities must have shape (n, 3) and be finite")
    if (p < 0).any() or (p > 1).any() or not np.allclose(p.sum(axis=1), 1., atol=1e-6):
        raise ValueError("Joint probabilities must be in [0,1] and sum to one")
    return p


def joint_metrics(rows, probability, costs, prior=None):
    """Proper multiclass diagnostics. Accuracy is descriptive; Brier/log loss are the primary scores."""
    p = validate_joint(probability)
    y = joint_labels(rows, costs).label.to_numpy(dtype=int)
    if len(y) != len(p):
        raise ValueError("Joint labels and probabilities are not aligned")
    one_hot = np.eye(len(CLASS_ORDER))[y]
    pred = p.argmax(axis=1)
    recalls = [float(np.mean(pred[y == i] == i)) for i in range(len(CLASS_ORDER)) if np.any(y == i)]
    brier = float(np.mean(np.sum((p - one_hot) ** 2, axis=1)))
    result = {
        "n": int(len(y)),
        "accuracy": float(100 * np.mean(pred == y)),
        "balanced_accuracy": float(100 * np.mean(recalls)) if len(recalls) == len(CLASS_ORDER) else None,
        "brier": brier,
        "log_loss": _multiclass_log_loss(y, p),
        "class_counts": {name: int(np.sum(y == i)) for i, name in enumerate(CLASS_ORDER)},
        "observed_rate": {name: float(np.mean(y == i)) for i, name in enumerate(CLASS_ORDER)},
        "predicted_rate": {name: float(p[:, i].mean()) for i, name in enumerate(CLASS_ORDER)},
        "per_class_calibration_error_pct": {},
    }
    from .train import calibration
    for i, name in enumerate(CLASS_ORDER):
        result["per_class_calibration_error_pct"][name] = calibration((y == i).astype(float), p[:, i])["calibration_error_pct"]
    if prior is not None:
        # One pooled simplex, or one train-only simplex per row (e.g. each row's own pair prior).
        prior = np.asarray(prior, dtype=float)
        baseline = np.tile(prior, (len(y), 1)) if prior.ndim == 1 else prior
        if baseline.shape != (len(y), len(CLASS_ORDER)) or (baseline < 0).any() \
                or not np.allclose(baseline.sum(axis=1), 1.):
            raise ValueError("Joint baseline prior must be a three-class simplex")
        baseline_brier = float(np.mean(np.sum((baseline - one_hot) ** 2, axis=1)))
        result["baseline_brier"] = baseline_brier
        result["brier_skill"] = float(1 - brier / baseline_brier) if baseline_brier else 0.
    return result


def _priors(rows, costs):
    labelled = joint_labels(rows, costs)
    result = {}
    for symbol, part in labelled.groupby("symbol", observed=True):
        counts = np.bincount(part.label.to_numpy(dtype=int), minlength=len(CLASS_ORDER)).astype(float)
        result[str(symbol)] = (counts / counts.sum()).tolist()
    counts = np.bincount(labelled.label.to_numpy(dtype=int), minlength=len(CLASS_ORDER)).astype(float)
    return result, (counts / counts.sum()).tolist()


def fit_joint(training, calibration, features, costs, directory, testing=None, sample_weight=None):
    """Fit the 1h joint cost model and temperature calibrator; return manifest fragment and checksum."""
    from . import research
    import lightgbm as lgb

    train = joint_labels(training, costs)
    cal = joint_labels(calibration, costs)
    if set(train.label.unique()) != set(range(len(CLASS_ORDER))):
        raise ValueError("Joint training block needs DOWN, NEUTRAL and UP examples")
    weight = None if sample_weight is None else np.asarray(sample_weight, dtype=float)
    if weight is not None and (weight.shape != (len(train),) or not np.isfinite(weight).all() or (weight < 0).any()):
        raise ValueError("Joint training weights must be finite, non-negative and aligned")
    params = {**research.PARAMS, "objective": "multiclass", "num_class": len(CLASS_ORDER),
              "metric": "multi_logloss"}
    model = lgb.train(params, lgb.Dataset(train[features], label=train.label, weight=weight),
                      num_boost_round=research.ROUNDS)
    calibrator = fit_temperature(cal.label, model.predict(cal[features], raw_score=True))
    path = directory / "cost_joint.txt"
    model.save_model(str(path))
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    pair_priors, global_prior = _priors(training, costs)
    result = {
        "kind": JOINT_KIND,
        "policy": POLICY,
        "interval": "1h",
        "artifact": "cost_joint",
        "objective": "multiclass",
        "num_class": len(CLASS_ORDER),
        "class_order": list(CLASS_ORDER),
        "class_ids": CLASS_IDS,
        "costs_bps": costs,
        "calibrator": calibrator,
        "class_priors": pair_priors,
        "global_prior": global_prior,
        "gate": {"direction_margin": .05, "matching_class_probability": JOINT_GATE},
        "cost_basis": "Fixed assumed round-trip bps; not reconstructed historical spreads",
        "small_moves": "NEUTRAL includes both cost boundaries and every move between them",
        "signal_rule": "Binary direction margin and matching joint UP/DOWN probability must both clear their gates",
    }
    if testing is not None:
        raw = model.predict(testing[features], raw_score=True)
        probability = calibrated_joint(raw, calibrator)
        # Baseline: each pair's own train-only class mix (a stronger reference than one pooled prior).
        pair_baseline = np.vstack([pair_priors.get(str(symbol), global_prior) for symbol in testing.symbol])
        result["holdout"] = joint_metrics(testing, probability, costs, pair_baseline)
        result["holdout"]["evidence_type"] = "development_only"
        result["holdout"]["per_symbol"] = {}
        for symbol in sorted(testing.symbol.unique()):
            mask = (testing.symbol == symbol).to_numpy()
            result["holdout"]["per_symbol"][str(symbol)] = joint_metrics(
                testing[mask], probability[mask], costs, pair_priors.get(str(symbol), global_prior))
    return result, {"cost_joint": checksum}


def fit(training, calibration, features, costs, directory, testing=None, sample_weight=None):
    """Legacy two-head fitter retained for 15m/1d and old bundle compatibility."""
    from . import research
    heads, calibrators, checksums = {}, {}, {}
    for name, side in (("cost_up", 1), ("cost_down", -1)):
        learn, cal = labels(training, costs, side), labels(calibration, costs, side)
        model = research._fit(learn, features, **({"sample_weight": sample_weight} if sample_weight is not None else {}))
        calibrators[name] = research.fit_calibrator(cal.label, model.predict(cal[features]))
        path = directory / (name + ".txt")
        model.save_model(str(path))
        checksums[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        heads[name] = model
    result = {"policy": POLICY, "costs_bps": costs, "calibrators": calibrators,
              "cost_basis": "Fixed assumed round-trip bps; not reconstructed historical spreads",
              "small_moves": "Retained as neither up-after-cost nor down-after-cost",
              "signal_rule": "Direction probability >=55% and matching cost-head probability >=55%"}
    if testing is not None:
        up, down = probabilities(*[research.calibrated(heads[n].predict(testing[features]), calibrators[n])
                                   for n in ("cost_up", "cost_down")])
        result["holdout"] = {"n": len(testing)}
        for name, side, p in (("up", 1, up), ("down", -1, down)):
            y = labels(testing, costs, side).label.to_numpy()
            prior = float(labels(training, costs, side).label.mean())
            result["holdout"][name] = {"brier": float(np.mean((p-y)**2)),
                                        "baseline_brier": float(np.mean((prior-y)**2)),
                                        "observed_event_rate": float(y.mean()),
                                        "predicted_event_rate": float(p.mean())}
    return result, checksums
