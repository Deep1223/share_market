"""Freeze a pre-cutoff model, then replay later candles. Research only; never creates live evidence.

python -m app.historical_replay --interval 1h --train-before 2025-01-01
"""
import argparse
import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import cost_target, research
from .config import DB_PATH
from .days import IST

PROTOCOL = 'frozen-pre-cutoff-replay-v1'
LIMITATIONS = [
    'Reconstructed historical research, not predictions issued live and not promotion evidence.',
    '2025-2026 was already used in project development. A fresh fit does not make this an untouched holdout.',
    'Stored candles reflect the currently available historical snapshot, not original point-in-time vendor vintages.',
    'Net results use candle closes and fixed assumed costs, not observed historical bid/ask, latency or broker fills.',
    'All feature selection, calibration and cost heads are frozen before opening the replay period; no replay retraining.',
    'Repeatedly changing the recipe after viewing these results makes this period development data.',
]


def boundary(day):
    return int(datetime.strptime(day, '%Y-%m-%d').replace(tzinfo=IST).timestamp() * 1000)


def fingerprint(frame):
    return hashlib.sha256(pd.util.hash_pandas_object(frame, index=False).values.tobytes()).hexdigest()


def span(rows):
    return {'rows':len(rows), 'days':int(rows.date.nunique()), 'from':str(rows.date.min()),
            'until':str(rows.date.max()), 'last_outcome_ms':int(rows.label_end_ts.max())}


def fit_frozen(raw, config, cutoff, directory, progress=lambda _: None):
    """Future raw rows and even labels crossing the cutoff are excluded before any fitting or selection."""
    past = raw[raw.ts < cutoff].copy()
    frame, audit = research.prepare(past, config['interval'], cutoff-1)
    rows = frame.dropna(subset=['label','label_end_ts','ret_96','ret_12','volatility_12'])
    rows = rows[rows.label_end_ts < cutoff]
    dates = sorted(rows.date.unique())[-config['max_days']:]
    rows = rows[rows.date.isin(dates)]
    blocks, splits = research._partition(rows)
    families = [('candle_baseline',research.FEATURES), ('pair_context',research.FEATURES+research.CONTEXT),
                ('chart_patterns',research.FEATURES+research.CONTEXT+research.PATTERNS)]
    if config['interval'] != '1d':
        families.append(('higher_timeframe',research.FEATURES+research.CONTEXT+research.HIGHER))
    comparisons=[]
    for name, features in families:
        progress('Pre-cutoff selection: '+name)
        model=research._fit(blocks['fit'],features)
        predicted=model.predict(blocks['selection'][features])
        comparisons.append({'name':name,'features':features,
                            'selection_brier':float(np.mean((predicted-blocks['selection'].label)**2))})
    selected=min(comparisons,key=lambda item:item['selection_brier'])
    # Final 15% of PRE-cutoff days is reserved for calibration. Selection used only the first 70%.
    calibration=blocks['holdout']
    training=rows[(rows.date < calibration.date.min()) & (rows.label_end_ts < calibration.available_ts.min())]
    features=selected['features']
    progress('Fitting the frozen direction and cost models on pre-cutoff history')
    directory.mkdir(parents=True,exist_ok=True)
    model=research._fit(training,features)
    calibrator=research.fit_calibrator(calibration.label,model.predict(calibration[features]))
    model.save_model(str(directory/'direction.txt'))
    costs,checksums=cost_target.fit(training,calibration,features,config['costs_bps'],directory)
    checksums['direction']=hashlib.sha256((directory/'direction.txt').read_bytes()).hexdigest()
    modules=['historical_replay.py','research.py','research_features.py','features.py',
             'chart_patterns.py','higher_timeframe.py','cost_target.py','days.py']
    code_hash=hashlib.sha256(b''.join(Path(__file__).with_name(n).read_bytes() for n in modules)).hexdigest()
    manifest={'protocol':PROTOCOL,'cutoff_ms':cutoff,'config':config,'feature_version':research.VERSION,
              'features':features,'selected':selected['name'],'candidates':comparisons,'calibrator':calibrator,
              'cost_target':costs,'checksums':checksums,'training':span(training),'calibration':span(calibration),
              'selection_split':{k:splits[k] for k in ('fit','selection')},'audit':audit,
              'prior_up':{s:float(training[training.symbol==s].label.mean()) for s in research.TICKERS},
              'pre_cutoff_data_sha256':fingerprint(past),'code_sha256':code_hash,
              'params':research.PARAMS,'rounds':research.ROUNDS,
              'environment':{'lightgbm':lgb.__version__,'pandas':pd.__version__,'numpy':np.__version__},
              'frozen_at':research.utc_now(),'live_qualified':False,'test_period_used_for_fit':False}
    research._write(directory/'frozen-model.json',manifest)
    return manifest


def session_mask(rows, stop_hour):
    """Predeclared 20:00 IST start, with 90 seconds to observe the final exit before shutdown."""
    decisions=pd.to_datetime(rows.available_ts,unit='ms',utc=True).dt.tz_convert(IST)
    midnight=decisions.dt.normalize()
    start=midnight+pd.Timedelta(hours=20)
    stop=midnight+pd.Timedelta(hours=stop_hour)
    finished=pd.to_datetime(rows.label_end_ts,unit='ms',utc=True).dt.tz_convert(IST)+pd.Timedelta(seconds=90)
    return (decisions>=start)&(decisions<stop)&(finished<=stop)


def summarize(rows, config):
    if rows.empty:
        return {'n':0,'days':0,'reason':'No eligible completed targets in this session'}
    prior=rows.prior_up.to_numpy()
    direction=research.metrics(rows,rows.prob_up.to_numpy(),prior,config['costs_bps'])
    y=rows.label.to_numpy()
    up,down=rows.prob_up_after_cost.to_numpy(),rows.prob_down_after_cost.to_numpy()
    signal=(np.abs(rows.prob_up.to_numpy()-.5)>=.05)&np.where(rows.prob_up>=.5,up>=.55,down>=.55)
    signed=np.where(rows.prob_up>=.5,1,-1)*rows.next_ret.to_numpy()*10000
    assumed=rows.symbol.map(config['costs_bps']).to_numpy()
    nets=pd.Series((signed-assumed)[signal],index=rows.index[signal])
    daily=nets.groupby(rows.loc[signal,'date']).mean()
    cost_results={}
    for name,side,p in [('up',1,up),('down',-1,down)]:
        truth=cost_target.labels(rows,config['costs_bps'],side).label.to_numpy()
        cost_results[name]={'brier':float(np.mean((p-truth)**2)), 'event_rate':float(truth.mean()),
                            'predicted_event_rate':float(p.mean())}
    return {'n':len(rows),'days':int(rows.date.nunique()),'direction':direction,
            'baseline':{'constant_50_brier':.25,'pair_prior_brier':float(np.mean((prior-y)**2)),
                        'pair_prior_accuracy_pct':float(100*np.mean((prior>=.5)==y))},
            'cost_policy':{'signals':int(signal.sum()),'coverage_pct':float(100*signal.mean()),
                           'mean_net_bps':float(nets.mean()) if len(nets) else None,
                           'daily_mean_net_ci_bps':research.block_interval(daily),
                           'double_cost_mean_bps':float(np.mean((signed-2*assumed)[signal])) if signal.any() else None},
            'cost_heads':cost_results}


def replay(raw, manifest, directory, end_ms):
    """Frozen artifact inference over causal features; vectorization does not fit on the replay's outcomes."""
    frame,audit=research.prepare(raw[raw.ts < end_ms],manifest['config']['interval'],end_ms)
    rows=frame[(frame.available_ts>=manifest['cutoff_ms']) & (frame.label_end_ts<=end_ms)]
    rows=rows.dropna(subset=['label','label_end_ts','ret_96','ret_12','volatility_12']).copy()
    if rows.empty:
        raise ValueError('No completed replay outcomes after the training cutoff')
    models={}
    for name,expected in manifest['checksums'].items():
        path=directory/(name+'.txt')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('Frozen model checksum mismatch: '+name)
        models[name]=lgb.Booster(model_file=str(path))
    x=rows[manifest['features']]
    rows['prob_up']=research.calibrated(models['direction'].predict(x),manifest['calibrator'])
    spec=manifest['cost_target']
    rows['prob_up_after_cost'],rows['prob_down_after_cost']=cost_target.probabilities(
        *[research.calibrated(models[n].predict(x),spec['calibrators'][n]) for n in ('cost_up','cost_down')])
    rows['prior_up']=rows.symbol.map(manifest['prior_up'])
    config=manifest['config']
    views={'all_hours':rows,'20_to_23_IST':rows[session_mask(rows,23)],'20_to_24_IST':rows[session_mask(rows,24)]}
    results={}
    for name,part in views.items():
        results[name]=summarize(part,config)
        results[name]['per_pair']={s:summarize(p,config) for s,p in part.groupby('symbol')}
        results[name]['per_month']={str(month):summarize(p,config) for month,p in part.groupby(part.date.str[:7])}
    columns=['symbol','ts','available_ts','target_ts','label_end_ts','date','close','next_ret','label',
             'prob_up','prob_up_after_cost','prob_down_after_cost','prior_up']
    exported=rows[columns].copy()
    exported['session_20_to_23']=session_mask(rows,23)
    exported['session_20_to_24']=session_mask(rows,24)
    exported['evidence_type']='historical_reconstruction'
    path=directory/'predictions.csv.gz'
    exported.to_csv(path,index=False,compression={'method':'gzip','mtime':0})
    return {'period':span(rows),'audit':audit,'views':results,'limitations':LIMITATIONS,
            'replay_data_sha256':fingerprint(raw[raw.ts < end_ms]),
            'predictions_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'live_qualified':False,'untouched_holdout':False,'promotion_evidence':False}


def read_until(conn, interval, end_ms):
    return pd.read_sql('SELECT symbol,ts,open,high,low,close,volume FROM candles WHERE interval=? '
                       'AND symbol IN (?,?,?) AND ts<? ORDER BY symbol,ts',conn,
                       params=(interval,*research.TICKERS,end_ms))


def execute(interval='1h',train_before='2025-01-01',max_days=1260,test_through=None,progress=print):
    config=research.validate_config(interval,max_days=max_days)
    cutoff=boundary(train_before)
    end=int(time.time()*1000)
    if test_through:
        next_day=datetime.strptime(test_through,'%Y-%m-%d')+timedelta(days=1)
        end=min(end,boundary(next_day.strftime('%Y-%m-%d')))
    if cutoff>=end:
        raise ValueError('Training cutoff must precede the completed test period')
    if not DB_PATH.is_file():
        raise ValueError('Stored market database is missing')
    ident=uuid.uuid4().hex
    directory=research.DIRECTORY/'replays'/ident
    state={'id':ident,'created_at':research.utc_now(),'status':'running','protocol':PROTOCOL,
           'train_before_IST':train_before,'test_through_IST':test_through,'end_ms':end,'config':config}
    with research.run_lock():
        research._write(directory/'report.json',state)
        started=time.monotonic()
        try:
            with closing(sqlite3.connect(DB_PATH.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as conn:
                conn.execute('BEGIN')  # one consistent snapshot, even while the live feed updates the database
                past=read_until(conn,interval,cutoff)
                manifest=fit_frozen(past,config,cutoff,directory,progress)
                progress('Model frozen. Opening later candles for historical replay')
                raw=read_until(conn,interval,end)
            result=replay(raw,manifest,directory,end)
            state.update(status='completed',finished_at=research.utc_now(),elapsed_seconds=time.monotonic()-started,
                         frozen_model=manifest,result=result)
        except Exception as exc:
            state.update(status='failed',finished_at=research.utc_now(),error=f'{type(exc).__name__}: {exc}')
            research._write(directory/'report.json',state)
            raise
        research._write(directory/'report.json',state)
        lines=['# Frozen historical replay','',f'Training boundary: {train_before} 00:00 IST.',
               f'Model: {manifest["selected"]}. All fitting and calibration precede this boundary.',
               f'Runtime: {state["elapsed_seconds"]:.1f} seconds.','',
               '| Session | Outcomes | Accuracy % | Pair-prior accuracy % | Brier | Cost signals | Mean net bps |',
               '|---|---:|---:|---:|---:|---:|---:|']
        for name,v in result['views'].items():
            if not v['n']:
                continue
            cost=v['cost_policy']; net='n/a' if cost['mean_net_bps'] is None else f'{cost["mean_net_bps"]:.3f}'
            lines.append(f'| {name} | {v["n"]} | {v["direction"]["accuracy"]:.2f} | {v["baseline"]["pair_prior_accuracy_pct"]:.2f} | {v["direction"]["brier"]:.6f} | {cost["signals"]} | {net} |')
        lines+=['','Cost columns use the frozen direction-plus-cost-head rule. Prices and costs are proxies.','',*LIMITATIONS]
        (directory/'summary.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return directory,state


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval',choices=('15m','1h','1d'),default='1h')
    parser.add_argument('--train-before',default='2025-01-01')
    parser.add_argument('--test-through')
    parser.add_argument('--max-days',type=int,default=1260)
    args=parser.parse_args()
    folder,result=execute(args.interval,args.train_before,args.max_days,args.test_through,
                          progress=lambda message:print(message,flush=True))
    print(folder/'summary.md',flush=True)
    print((folder/'summary.md').read_text(encoding='utf-8'),flush=True)
