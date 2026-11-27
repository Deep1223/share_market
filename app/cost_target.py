"""Predeclared cost-aware auxiliary targets; flat/small outcomes stay in training as no-opportunity cases."""
import hashlib
import numpy as np

POLICY = 'next-close-exceeds-assumed-roundtrip-cost-v1'


def labels(rows, costs, side):
    result = rows.copy()
    result['label'] = (side * result.next_ret * 10000 > result.symbol.map(costs)).astype(float)
    return result


def probabilities(up, down):
    """Two binary heads mapped to a coherent up/neutral/down probability simplex."""
    scale = np.maximum(1., np.asarray(up) + np.asarray(down))
    return np.asarray(up)/scale, np.asarray(down)/scale


def fit(training, calibration, features, costs, directory, testing=None, sample_weight=None):
    from . import research
    heads, calibrators, checksums = {}, {}, {}
    for name, side in (('cost_up',1), ('cost_down',-1)):
        learn, cal = labels(training,costs,side), labels(calibration,costs,side)
        model = research._fit(learn,features,**({'sample_weight':sample_weight} if sample_weight is not None else {}))
        calibrators[name] = research.fit_calibrator(cal.label, model.predict(cal[features]))
        path = directory / (name+'.txt')
        model.save_model(str(path))
        checksums[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        heads[name] = model
    result = {'policy':POLICY,'costs_bps':costs,'calibrators':calibrators,
              'cost_basis':'Fixed assumed round-trip bps; not reconstructed historical spreads',
              'small_moves':'Retained as neither up-after-cost nor down-after-cost',
              'signal_rule':'Direction probability >=55% and matching cost-head probability >=55%'}
    if testing is not None:
        up, down = probabilities(*[research.calibrated(heads[n].predict(testing[features]),calibrators[n])
                                   for n in ('cost_up','cost_down')])
        result['holdout'] = {'n':len(testing)}
        for name, side, p in (('up',1,up),('down',-1,down)):
            y=labels(testing,costs,side).label.to_numpy()
            prior=float(labels(training,costs,side).label.mean())
            result['holdout'][name]={'brier':float(np.mean((p-y)**2)), 'baseline_brier':float(np.mean((prior-y)**2)),
                                     'observed_event_rate':float(y.mean()),'predicted_event_rate':float(p.mean())}
    return result, checksums
