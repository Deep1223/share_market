"""Chart recipes join the same immutable prospective registry as research recipes. No historical auto-promotion."""
import hashlib
import json
import shutil
from pathlib import Path

from . import autopilot_store as store, research
from .config import ROOT, TICKERS
from .features import FEATURES
from .research_features import VERSION

POLICY = 'paired-observed-bidask-post-issue-v1'


def register_chart(market, model_id, training=None, incumbent=False):
    with research.run_lock(store.DIRECTORY/'chart-registration.lock'):
        return _register_chart(market,model_id,training,incumbent)


def _register_chart(market, model_id, training=None, incumbent=False):
    row = market.execute('SELECT name,path,interval,metrics FROM models WHERE id=?',(model_id,)).fetchone()
    if row is None:
        raise ValueError('Chart artifact not registered')
    name, path, interval, raw_metrics = row
    metrics = json.loads(raw_metrics or '{}')
    path = Path(path) if Path(path).is_absolute() else ROOT / path
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    ident = f'chart-{model_id}-{checksum[:12]}'
    with store.connect() as conn:
        if conn.execute('SELECT 1 FROM candidates WHERE id=?',(ident,)).fetchone():
            return ident
    calibrator = metrics.get('calibrator', {'fitted':False,'slope':1.,'intercept':0.})
    if training is None:
        from .train import load_dataset
        training = load_dataset(market,interval,'forex')
    if training.empty:
        raise ValueError('Chart reference needs training context for its declared baseline and ranges')
    # These are explicitly unconditional historical ranges, not conditional quantile models.
    ranges = training.next_ret.dropna().quantile([.1,.5,.9]).tolist()
    folder = store.DIRECTORY/'bundles'/ident
    folder.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(path,folder/'direction.txt')
    ready=store.now_ms()
    manifest={'id':ident,'interval':interval,'selected':'chart_model','kind':'chart','chart_model_id':model_id,
              'chart_model_name':name,'features':FEATURES,'feature_version':VERSION,'calibrator':calibrator,
              'costs_bps':research.DEFAULT_COSTS,'prior_up':{s:float(training[training.symbol==s].label.mean()) for s in TICKERS},
              'training_until':str(training.date.max()),'max_days':int(training.date.nunique()),
              'checksums':{'direction':checksum},'unconditional_ranges':ranges,'ranges_method':'unconditional_training_quantiles',
              'gate_policy':POLICY,'historical_evidence_transferred':False,
              'training_label':'Legacy excludes flat closes; shared forward comparison evaluates up versus not-up'}
    research._write(folder/'manifest.json',manifest)
    with store.connect() as conn:
        conn.execute('INSERT OR IGNORE INTO candidates(id,interval,run_id,created_at,ready_at,path,status,manifest) '
                     'VALUES (?,?,?,?,?,?,?,?)',(ident,interval,'chart:'+str(model_id),ready,ready,str(folder),
                                               'incumbent' if incumbent else 'shadow',json.dumps(manifest)))
        if incumbent:
            store.put(conn,'chart_reference_'+interval,ident)
        store.event(conn,'chart_registered',f'{ident}: frozen {"reference" if incumbent else "challenger"}; no historical promotion',interval)
    return ident


def bootstrap(market):
    """Freeze one existing Chart reference per horizon. Readiness starts now; no old forecasts are imported."""
    for model_id, interval in market.execute('SELECT id,interval FROM models WHERE active=1').fetchall():
        with store.connect() as conn:
            old=store.get(conn,'chart_reference_'+interval)
        if not old:
            register_chart(market,model_id,incumbent=True)


def chart_pending(interval):
    with store.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM candidates WHERE interval=? AND status='shadow' AND id LIKE 'chart-%'",
                            (interval,)).fetchone()[0]


def ensure_references():
    from .db import connect
    conn=connect()
    try:
        bootstrap(conn)
    finally:
        conn.close()


def report():
    from .autopilot import forward_rows
    from .market_evidence import status
    output={'at':store.now_ms(),'policy':POLICY,'horizons':[],'minimum_days':30,'minimum_matched':300,
            'cost_target':'Auxiliary probabilities for a move exceeding fixed assumed costs; quote-based execution is evaluated separately'}
    with store.connect() as conn:
        output['collection']=status(conn)
        for interval in ('1h','15m','1d'):
            rows=conn.execute("SELECT id,status,manifest FROM candidates WHERE interval=? AND status IN ('active','incumbent','shadow','standby')",(interval,)).fetchall()
            ref=next((r for r in rows if r['status']=='active'),next((r for r in rows if r['status']=='incumbent'),None))
            reference=forward_rows(conn,ref['id']) if ref else None
            candidates=[]
            for row in rows:
                manifest=json.loads(row['manifest'])
                matched=comparison(forward_rows(conn,row['id']),reference) if ref and row['id']!=ref['id'] else None
                candidates.append({"id": row["id"], "family": manifest.get("kind", "research"), "status": row["status"],
                                   "cost_head": bool(manifest.get("cost_target")),
                                   "cost_model_kind": (manifest.get("cost_target") or {}).get("kind", "legacy_dual"
                                                       if manifest.get("cost_target") else None),
                                   "comparison": matched})
            output['horizons'].append({'interval':interval,'reference_id':ref['id'] if ref else None,'candidates':candidates})
    return output


def stage(market, model_id, training):
    market.commit()  # archive registration never depends on an uncommitted source row
    interval=market.execute('SELECT interval FROM models WHERE id=?',(model_id,)).fetchone()[0]
    have=market.execute('SELECT 1 FROM models WHERE interval=? AND active=1',(interval,)).fetchone()
    if not have:
        # Bootstrap display reference remains WAIT, never a forward-qualified directional call.
        market.execute('UPDATE models SET active=1 WHERE id=?',(model_id,)); market.commit()
        return register_chart(market,model_id,training,incumbent=True)
    return register_chart(market,model_id,training)


def comparison(challenger, reference):
    """Every comparison uses the same pair/source/target and the same observed entry context."""
    import numpy as np
    import pandas as pd
    keys=['symbol','source_ts','target_ts']
    required=keys+['outcome','prob_up','net_bps','stress_net_bps','context_at','prior_up','issued_at','execution_verified',
                   'execution_entry_ts','execution_exit_ts']
    if any(k not in challenger or k not in reference for k in required):
        return {'passed':False,'matched':0,'reason':'Waiting for shared observed bid/ask evidence'}
    joined=challenger.merge(reference,on=keys,suffixes=('_new','_old'),validate='one_to_one')
    # Coverage is judged inside the window both models were running. A reference that started earlier does not
    # count against a new challenger, but bars either side silently skipped inside that window do.
    shared_coverage = 0.
    if len(challenger) and len(reference):
        start = max(challenger.source_ts.min(), reference.source_ts.min())
        end = min(challenger.source_ts.max(), reference.source_ts.max())
        inside = lambda frame: frame.loc[frame.source_ts.between(start, end), keys]
        opportunities = len(pd.concat([inside(challenger), inside(reference)]).drop_duplicates())
        shared_coverage = len(joined) / opportunities if opportunities else 0.
    if joined.empty:
        return {'passed':False,'matched':0,'shared_coverage':shared_coverage,'reason':'No matched verified outcomes'}
    good=(joined.context_at_new==joined.context_at_old)&np.isclose(joined.outcome_new,joined.outcome_old,atol=1e-12,rtol=0)
    good &= joined.execution_verified_new & joined.execution_verified_old
    good &= (joined.execution_entry_ts_new==joined.execution_entry_ts_old) & (joined.execution_exit_ts_new==joined.execution_exit_ts_old)
    joined=joined[good]
    if joined.empty:
        return {'passed':False,'matched':0,'reason':'No matched verified outcomes'}
    days=pd.to_datetime(joined.issued_at_new,unit='ms',utc=True).dt.strftime('%Y-%m-%d')
    y=(joined.outcome_new>0).astype(float)
    new=(joined.prob_up_new-y)**2
    def ci(values):
        return research.block_interval(values.groupby(days).mean())
    gains={name:ci((p-y)**2-new) for name,p in [('reference',joined.prob_up_old),('pair_prior',joined.prior_up_new),('constant_50',.5)]}
    pnl=joined.net_bps_new.fillna(0)-joined.net_bps_old.fillna(0)
    paired_net=ci(pnl)
    checks={'matched_sample':len(joined)>=300 and days.nunique()>=30,
            'shared_coverage':shared_coverage>=.9,
            **{name+'_brier':v is not None and v[0]>0 for name,v in gains.items()},
            'paired_net':paired_net is not None and paired_net[0]>=0}
    joint_gain = None
    joint_columns = [f'{name}_{side}' for name in ('prob_down_after_cost','prob_neutral_after_cost','prob_up_after_cost')
                     for side in ('new','old')]
    if all(name in joined for name in joint_columns) and \
            joined.get('cost_model_kind_new', pd.Series(index=joined.index, dtype=object)).eq('joint_multiclass_v1').all() and \
            joined.get('cost_model_kind_old', pd.Series(index=joined.index, dtype=object)).eq('joint_multiclass_v1').all():
        same_cost = np.isclose(joined.cost_bps_new, joined.cost_bps_old, atol=0, rtol=0)
        if same_cost.all():
            move = joined.outcome_new.to_numpy(float) * 10000
            cost = joined.cost_bps_new.to_numpy(float)
            klass = np.where(move < -cost, 0, np.where(move > cost, 2, 1))
            truth = np.eye(3)[klass]
            new_class = joined[[f'{name}_new' for name in ('prob_down_after_cost','prob_neutral_after_cost','prob_up_after_cost')]].to_numpy(float)
            old_class = joined[[f'{name}_old' for name in ('prob_down_after_cost','prob_neutral_after_cost','prob_up_after_cost')]].to_numpy(float)
            daily_gain = pd.Series(np.sum((old_class-truth)**2,axis=1)-np.sum((new_class-truth)**2,axis=1),index=joined.index)
            joint_gain = ci(daily_gain)
            checks['joint_brier'] = joint_gain is not None and joint_gain[0] > 0
        else:
            checks['joint_brier'] = False
    return {'passed':all(checks.values()),'matched':len(joined),'days':int(days.nunique()),'checks':checks,
            'shared_coverage':shared_coverage,'brier_gain_ci':gains,'joint_brier_gain_ci':joint_gain,
            'net_difference_ci_bps':paired_net,
            'reason':'Matched forward gate passed' if all(checks.values()) else 'More or better matched forward evidence needed',
            'policy':POLICY,'scope':'Virtual bid/ask estimates with frozen slippage/commission assumptions; no execution guarantee'}
