"""One controlled change: exponential training weights, selected before 2025, paired against frozen artifacts.

python -m app.recency_experiment --baseline-run 9218cf3b588b4a41b9e1362b5d7effb1
Never changes live model pointers or counts reconstructed results as forward evidence.
"""
import argparse
import copy
import hashlib
import json
import re
import shutil
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

from . import cost_target, historical_replay as replay, research
from .config import DB_PATH

PROTOCOL = 'paired-recency-ablation-v1'
HALF_LIVES = (126, 252, 504)  # observed training dates; fixed before the later data is opened
KEYS = ['symbol','ts','available_ts','target_ts','label_end_ts']


def weights(rows, half_life):
    if not np.isfinite(half_life) or half_life <= 0 or rows.empty:
        raise ValueError('Positive half-life and nonempty training data required')
    dates=sorted(rows.date.unique())
    rank={d:i for i,d in enumerate(dates)}
    age=len(dates)-1-rows.date.map(rank).to_numpy()
    values=np.exp2(-age/float(half_life))
    return values/values.mean()  # preserve mean weight, to avoid simply rescaling regularization


def pre_cutoff_rows(raw, config, cutoff):
    past=raw[raw.ts<cutoff].copy()
    frame,_=research.prepare(past,config['interval'],cutoff-1)
    rows=frame.dropna(subset=['label','label_end_ts','ret_96','ret_12','volatility_12'])
    rows=rows[rows.label_end_ts<cutoff]
    dates=sorted(rows.date.unique())[-config['max_days']:]
    return rows[rows.date.isin(dates)]


def fit_challenger(raw, baseline, directory, progress=lambda _:None):
    """Keep baseline features/splits/parameters. Only the instance weights are changed."""
    if baseline['params'] != research.PARAMS or baseline['rounds'] != research.ROUNDS:
        raise ValueError('Baseline training parameters differ; a one-change comparison is not possible')
    if baseline['feature_version'] != research.VERSION:
        raise ValueError('Feature version differs from the baseline')
    rows=pre_cutoff_rows(raw,baseline['config'],baseline['cutoff_ms'])
    blocks,_=research._partition(rows)
    calibration=blocks['holdout']
    training=rows[(rows.date<calibration.date.min()) & (rows.label_end_ts<calibration.available_ts.min())]
    if replay.span(training)!=baseline['training'] or replay.span(calibration)!=baseline['calibration']:
        raise ValueError('Baseline training/calibration boundaries no longer match')
    features=baseline['features']
    selection=[]
    # Baseline used this selection block to fix its feature family. Both variants now retain that family.
    for half_life in HALF_LIVES:
        progress(f'Pre-cutoff selection: recency half-life {half_life} observed days')
        model=research._fit(blocks['fit'],features,sample_weight=weights(blocks['fit'],half_life))
        p=model.predict(blocks['selection'][features])
        selection.append({'half_life':half_life,'selection_brier':float(np.mean((p-blocks['selection'].label)**2))})
    chosen=min(selection,key=lambda v:(v['selection_brier'],-v['half_life']))
    original=next(c['selection_brier'] for c in baseline['candidates'] if c['features']==features)
    weighted=weights(training,chosen['half_life'])
    progress('Fit weighted direction/cost heads; calibrate on unchanged pre-cutoff block')
    directory.mkdir(parents=True,exist_ok=True)
    model=research._fit(training,features,sample_weight=weighted)
    calibrator=research.fit_calibrator(calibration.label,model.predict(calibration[features]))
    model.save_model(str(directory/'direction.txt'))
    spec,checksums=cost_target.fit(training,calibration,features,baseline['config']['costs_bps'],directory,
                                  sample_weight=weighted)
    checksums['direction']=hashlib.sha256((directory/'direction.txt').read_bytes()).hexdigest()
    result=copy.deepcopy(baseline)
    result.update(protocol=PROTOCOL,checksums=checksums,calibrator=calibrator,cost_target=spec,
                  frozen_at=research.utc_now(),live_qualified=False,
                  weighting={'kind':'exponential_observed_training_day','half_life':chosen['half_life'],
                             'choices':selection,'baseline_selection_brier':original,
                             'selection_improved':chosen['selection_brier']<original,
                             'normalization':'mean_one','effective_sample_size':float(weighted.sum()**2/(weighted**2).sum()),
                             'scope':'direction and two cost heads; calibration and probability baselines remain unweighted'})
    names=['recency_experiment.py','historical_replay.py','research.py','research_features.py','features.py',
           'chart_patterns.py','higher_timeframe.py','cost_target.py','days.py']
    result['baseline_code_sha256']=baseline['code_sha256']
    result['code_sha256']=hashlib.sha256(b''.join(Path(__file__).with_name(n).read_bytes() for n in names)).hexdigest()
    research._write(directory/'frozen-model.json',result)
    return result


def matched(old, new):
    """Reject missing/duplicate/different observations instead of silently comparing a favorable intersection."""
    if old.empty or new.empty:
        raise ValueError('A paired comparison requires outcomes')
    joined=old.merge(new,on=KEYS,how='outer',suffixes=('_old','_new'),indicator=True,validate='one_to_one')
    if not joined['_merge'].eq('both').all():
        raise ValueError('Forecast observations differ')
    for name in ('close','next_ret','label','prior_up'):
        if not np.allclose(joined[name+'_old'],joined[name+'_new'],atol=1e-12,rtol=0,equal_nan=False):
            raise ValueError('Shared outcome or baseline differs: '+name)
    for name in ('date','session_20_to_23','session_20_to_24'):
        if not joined[name+'_old'].eq(joined[name+'_new']).all():
            raise ValueError('Shared calendar/session differs: '+name)
    for suffix in ('old','new'):
        for column in ('prob_up','prob_up_after_cost','prob_down_after_cost'):
            values=joined[column+'_'+suffix]
            if not np.isfinite(values).all() or not values.between(0,1).all():
                raise ValueError('Invalid probabilities in comparison')
    return joined.sort_values(KEYS).reset_index(drop=True)


def block_ci(values, dates):
    return research.block_interval(pd.Series(np.asarray(values),index=dates.index).groupby(dates).mean())


def compare_view(rows, costs):
    if rows.empty:
        return {'n':0,'reason':'No eligible target completed within this session'}
    y=rows.label_old.to_numpy()
    before=rows.prob_up_old.to_numpy(); after=rows.prob_up_new.to_numpy()
    prior=rows.prior_up_old.to_numpy(); dates=rows.date_old
    gains=(before-y)**2-(after-y)**2
    accuracy_delta=100*(((after>=.5)==y).astype(float)-((before>=.5)==y).astype(float))
    cost=rows.symbol.map(costs).to_numpy()
    if not np.isfinite(cost).all():
        raise ValueError('Missing pair costs')
    trade={}; net={}; signal={}; stress={}
    for name,p in [('old',before),('new',after)]:
        head=np.where(p>=.5,rows['prob_up_after_cost_'+name],rows['prob_down_after_cost_'+name])
        mask=(np.abs(p-.5)>=.05)&(head>=.55)
        gross=np.where(p>=.5,1.,-1.)*rows.next_ret_old.to_numpy()*10000
        signal[name]=mask; net[name]=np.where(mask,gross-cost,0.); stress[name]=np.where(mask,gross-2*cost,0.)
        daily=pd.Series((gross-cost)[mask],index=dates.index[mask]).groupby(dates[mask]).mean()
        trade[name]={'signals':int(mask.sum()),'coverage_pct':float(mask.mean()*100),
                     'mean_net_bps':float((gross-cost)[mask].mean()) if mask.any() else None,
                     'net_daily_ci_bps':research.block_interval(daily),
                     'stress_mean_bps':float((gross-2*cost)[mask].mean()) if mask.any() else None}
    paired=block_ci(gains,dates)
    baseline_gain=block_ci((prior-y)**2-(after-y)**2,dates)
    constant_gain=block_ci((.5-y)**2-(after-y)**2,dates)
    paired_net=block_ci(net['new']-net['old'],dates)
    pair_results={}
    for symbol in sorted(rows.symbol.unique()):
        mask=(rows.symbol==symbol).to_numpy(); trades=mask&signal['new']
        pair_results[symbol]={'n':int(mask.sum()),'brier_gain':float(gains[mask].mean()),'new_signals':int(trades.sum()),
                              'new_net_mean_bps':float(net['new'][trades].mean()) if trades.any() else None}
    checks={'matched_sample':len(rows)>=300 and dates.nunique()>=30,
            'paired_brier':paired is not None and paired[0]>0,
            'pair_prior_brier':baseline_gain is not None and baseline_gain[0]>0,
            'constant_50_brier':constant_gain is not None and constant_gain[0]>0,
            'cost_signals':trade['new']['signals']>=100,
            'positive_net':trade['new']['net_daily_ci_bps'] is not None and trade['new']['net_daily_ci_bps'][0]>0,
            'stress_net':trade['new']['stress_mean_bps'] is not None and trade['new']['stress_mean_bps']>0,
            'paired_net':paired_net is not None and paired_net[0]>=0,
            'every_pair':len(pair_results)==3 and all(p['brier_gain']>0 and p['new_signals']>=10
                        and (p['new_net_mean_bps'] or 0)>0 for p in pair_results.values())}
    return {'n':len(rows),'days':int(dates.nunique()),
            'old_accuracy_pct':float(100*np.mean((before>=.5)==y)),
            'new_accuracy_pct':float(100*np.mean((after>=.5)==y)),
            'accuracy_delta_pp':float(accuracy_delta.mean()),'daily_accuracy_delta_ci_pp':block_ci(accuracy_delta,dates),
            'old_brier':float(np.mean((before-y)**2)),'new_brier':float(np.mean((after-y)**2)),
            'mean_brier_gain':float(gains.mean()),'daily_brier_gain_ci':paired,
            'pair_prior_gain_ci':baseline_gain,'constant_50_gain_ci':constant_gain,
            'paired_net_ci_bps':paired_net,'cost_policy':trade,'per_pair':pair_results,
            'checks':checks,'historical_screen_passed':bool(all(checks.values()))}


def compare(old,new,costs):
    rows=matched(old,new)
    masks={'all_hours':pd.Series(True,index=rows.index),
           '20_to_23_IST':rows.session_20_to_23_old,'20_to_24_IST':rows.session_20_to_24_old}
    views={}
    for name,mask in masks.items():
        part=rows[mask]
        views[name]=compare_view(part,costs)
        views[name]['per_month']={str(m):compare_view(p,costs) for m,p in part.groupby(part.date_old.str[:7])}
    return views


def execute(baseline_id,progress=print):
    if not re.fullmatch('[0-9a-f]{32}',baseline_id):
        raise ValueError('Expected the ID of a completed historical baseline run')
    base_dir=research.DIRECTORY/'replays'/baseline_id
    record=json.loads((base_dir/'report.json').read_text(encoding='utf-8'))
    if record.get('status')!='completed' or record.get('protocol')!=replay.PROTOCOL:
        raise ValueError('A completed frozen historical replay is required')
    baseline=record['frozen_model']; interval=baseline['config']['interval']
    original_csv=base_dir/'predictions.csv.gz'
    if hashlib.sha256(original_csv.read_bytes()).hexdigest()!=record['result']['predictions_sha256']:
        raise ValueError('Baseline forecast archive is corrupt')
    ident=uuid.uuid4().hex; directory=research.DIRECTORY/'comparisons'/ident
    plan={'protocol':PROTOCOL,'baseline_run':baseline_id,'interval':interval,'cutoff_ms':baseline['cutoff_ms'],
          'end_ms':record['end_ms'],'change':'Exponential recency weighting of training observations only',
          'choices_observed_days':list(HALF_LIVES),'selection':'Lowest pre-cutoff direction Brier; ties prefer longer half-life',
          'unchanged':['feature family','targets','model parameters','training/calibration boundaries','calibration method',
                       'probability baselines','55% direction and 55% cost-head signal thresholds','cost assumptions'],
          'primary_view':'all_hours','secondary_views':['20_to_23_IST','20_to_24_IST'],
          'primary_measure':'Paired daily-block Brier gain; accuracy and costs reported separately',
          'acceptance':'Pre-cutoff selection improvement plus all historical screen checks; never live auto-promotion',
          'limitations':replay.LIMITATIONS+['Intervals are per comparison, not a family-wise guarantee across horizons or repeated experiments.'],
          'declared_at':research.utc_now()}
    state={'id':ident,'status':'running','created_at':research.utc_now(),'plan':plan}
    with research.run_lock():
        research._write(directory/'plan.json',plan)  # saved before challenger selection or later-price query
        research._write(directory/'report.json',state)
        start=time.monotonic()
        try:
            old_dir=directory/'baseline'; old_dir.mkdir()
            for name,digest in baseline['checksums'].items():
                source=base_dir/(name+'.txt')
                if hashlib.sha256(source.read_bytes()).hexdigest()!=digest:
                    raise ValueError('Baseline model checksum mismatch')
                shutil.copyfile(source,old_dir/source.name)
            research._write(old_dir/'frozen-model.json',baseline)
            with closing(sqlite3.connect(DB_PATH.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as conn:
                conn.execute('BEGIN')
                past=replay.read_until(conn,interval,baseline['cutoff_ms'])
                if replay.fingerprint(past)!=baseline['pre_cutoff_data_sha256']:
                    raise ValueError('Pre-cutoff data changed since baseline: create a fresh baseline first')
                challenger=fit_challenger(past,baseline,directory/'challenger',progress)
                progress('Challenger frozen. Opening the original baseline test period')
                raw=replay.read_until(conn,interval,record['end_ms'])
            snapshot=directory/'market-snapshot.csv.gz'
            raw.to_csv(snapshot,index=False,compression={'method':'gzip','mtime':0})
            old_report=replay.replay(raw,baseline,old_dir,record['end_ms'])
            old=pd.read_csv(old_dir/'predictions.csv.gz')
            original=pd.read_csv(original_csv)
            continuity=matched(original,old)
            for name in ('prob_up','prob_up_after_cost','prob_down_after_cost'):
                if not np.allclose(continuity[name+'_old'],continuity[name+'_new'],atol=1e-12,rtol=0):
                    raise ValueError('Baseline reconstruction changed; cannot claim controlled improvement')
            progress('Baseline predictions reproduced. Evaluating the challenger on identical candles')
            new_report=replay.replay(raw,challenger,directory/'challenger',record['end_ms'])
            new=pd.read_csv(directory/'challenger'/'predictions.csv.gz')
            views=compare(old,new,baseline['config']['costs_bps'])
            supported=challenger['weighting']['selection_improved'] and views['all_hours']['historical_screen_passed']
            state.update(status='completed',finished_at=research.utc_now(),elapsed_seconds=time.monotonic()-start,
                         challenger=challenger,views=views,baseline_reproduced=True,baseline=old_report,new=new_report,
                         historical_candidate_supported=bool(supported),live_qualified=False,promotion_evidence=False,
                         snapshot_sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest(),
                         decision='Eligible for a separate forward experiment' if supported else 'Improvement criteria not met; keep as a research result')
            research._write(directory/'report.json',state)
            lines=['# Controlled recency experiment','',f'Baseline run: {baseline_id}. Horizon: {interval}.',
                   f'Chosen half-life: {challenger["weighting"]["half_life"]} observed training days.',
                   f'Pre-cutoff selection improved: {challenger["weighting"]["selection_improved"]}.',
                   f'Runtime: {state["elapsed_seconds"]:.1f} seconds.','',
                   '| Session | Matched outcomes | Old accuracy % | New accuracy % | Old Brier | New Brier | Old/new cost signals |',
                   '|---|---:|---:|---:|---:|---:|---:|']
            for name,v in views.items():
                if v['n']:
                    lines.append(f'| {name} | {v["n"]} | {v["old_accuracy_pct"]:.2f} | {v["new_accuracy_pct"]:.2f} | {v["old_brier"]:.6f} | {v["new_brier"]:.6f} | {v["cost_policy"]["old"]["signals"]}/{v["cost_policy"]["new"]["signals"]} |')
            lines+=['',state['decision']+'. No live model was replaced.','',*plan['limitations']]
            (directory/'summary.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
        except Exception as exc:
            state.update(status='failed',finished_at=research.utc_now(),error=f'{type(exc).__name__}: {exc}')
            research._write(directory/'report.json',state)
            raise
    return directory,state


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-run',required=True)
    args=parser.parse_args()
    folder,result=execute(args.baseline_run,progress=lambda message:print(message,flush=True))
    print(folder/'summary.md',flush=True)
    print((folder/'summary.md').read_text(encoding='utf-8'),flush=True)
