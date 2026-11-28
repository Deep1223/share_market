import { useState } from 'react';
import { CalendarDaysIcon, CheckCircle2Icon, FlaskConicalIcon, HistoryIcon, LoaderCircleIcon, PlayIcon, ShieldCheckIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Dialog } from '../components/Dialog';
import { usePoll } from '../hooks/usePoll';
import { formatRupees } from '../utils/format';
import { autoTime, DEFAULT_STRATEGIES, fetchAutoTraining, startAutoTraining, startAutoEvaluation, stateLabel, STRATEGY_NAMES, type TrainingJob } from '../utils/autoTrader';
import { AutoMetric, AutoPage } from './AutoTrading';

function todayIst() {
  return new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
}
function percent(value: number | null | undefined, fraction = true) {
  return value === null || value === undefined || !Number.isFinite(value) ? 'Not measured' : `${(fraction ? value * 100 : value).toFixed(1)}%`;
}

export function AutoTraining() {
  const [version,setVersion]=useState(0);
  const {data,error}=usePoll(fetchAutoTraining,5_000,[version]);
  const [date,setDate]=useState(() => {const date = new Date(todayIst()+'T12:00:00+05:30'); do {date.setDate(date.getDate()-1);} while ([0,6].includes(date.getDay())); return new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(date);});
  const [strategy,setStrategy]=useState('intraday');
  const [capital,setCapital]=useState('10000');
  const [pending,setPending]=useState(false);
  const [batch,setBatch]=useState(false);
  const [endDate,setEndDate]=useState(date);
  const [selected,setSelected]=useState<string | number | null>(null);
  const [details,setDetails]=useState(false);
  const jobs=data?.jobs ?? [];
  const job=jobs.find(item=>item.id===selected) ?? jobs[0];
  const active=jobs.some(item=>['queued','running','training','replaying','collecting'].includes(item.state));
  const training=job?.result?.training;
  const replay=job?.result?.replay;
  const evaluation=job?.result?.evaluation;
  const start=async()=>{
    if(pending || active)return;
    setPending(true);
    try {const body={date,strategy,capital:Number(capital)};const result=await (batch?startAutoEvaluation({...body,end_date:endDate}):startAutoTraining(body));setSelected(result.jobs[0]?.id ?? null);setVersion(value=>value+1);toast.success('Historical test queued');}
    catch(err){toast.error(err instanceof Error?err.message:'The test could not start.');}finally{setPending(false);}
  };
  return <AutoPage title="Test the idea before trusting it." description="Choose a past date. Train on earlier prices, then replay that day in time order.">
    {error && <p className="at-error" role="alert">Historical results could not refresh. {error}</p>}
    <section className="at-card at-training-form" aria-labelledby="at-test-title"><div><h2 id="at-test-title">Run a historical practice test</h2><p className="at-muted">This creates a separate test. It does not change your active trading balance.</p><label className="at-checkbox"><input type="checkbox" checked={batch} disabled={pending||active} onChange={e=>setBatch(e.target.checked)}/><span>Compare multiple dates (2–20 weekdays)</span></label></div><div className="at-training-inputs">
      <label>Test date <input type="date" value={date} max={todayIst()} onChange={event=>setDate(event.target.value)} disabled={pending || active} /></label>
      {batch&&<label>Last test date<input type="date" value={endDate} min={date} max={todayIst()} onChange={e=>setEndDate(e.target.value)} disabled={pending||active}/></label>}
      <label>Trading style <select value={strategy} onChange={event=>setStrategy(event.target.value)} disabled={pending || active}>{DEFAULT_STRATEGIES.map(id=><option value={id} key={id}>{STRATEGY_NAMES[id]}</option>)}</select></label>
      <label>Play money (₹) <input type="number" min={1000} max={10000000} step={1000} value={capital} onChange={event=>setCapital(event.target.value)} disabled={pending || active} /></label>
      <button className="at-primary" type="button" onClick={start} disabled={pending || active || !date || date > todayIst() || !Number.isFinite(Number(capital)) || Number(capital)<1000 || Number(capital)>10000000}><PlayIcon size={17} />{pending || active ? 'Test in progress…' : 'Train & replay this date'}</button>
    </div></section>

    <section className="at-time-rule" aria-label="How the historical date is used">
      <div><span className="at-time-icon"><HistoryIcon size={20} /></span><div><b>Before your date</b><p>Earlier prices teach the model. Later information is excluded.</p></div></div>
      <div><span className="at-time-icon"><CalendarDaysIcon size={20} /></span><div><b>On your date</b><p>Prices are revealed in order. A decision cannot see its result first.</p></div></div>
      <div><span className="at-time-icon"><ShieldCheckIcon size={20} /></span><div><b>After your date</b><p>Future prices, today’s news and Claude’s historical knowledge stay out of training.</p></div></div>
    </section>

    <div className="at-training-grid"><section className="at-card" aria-labelledby="at-runs-title"><div className="at-card-heading"><h2 id="at-runs-title">Your tests</h2><span className="at-badge">{jobs.length}</span></div>
      {!jobs.length ? <div className="at-empty at-empty-compact"><FlaskConicalIcon size={25} /><h3>No tests yet.</h3><p>Choose a date to start. Missing data will be reported instead of creating made-up results.</p></div> : <div className="at-job-list">{jobs.map(item=><button type="button" key={item.id} className={job?.id===item.id?'selected':''} onClick={()=>setSelected(item.id)}><div><b>{item.date}</b><span>{stateLabel(item.state)}</span></div><p>{STRATEGY_NAMES[item.strategy] || item.strategy}</p><small>{formatRupees(item.capital)} · {autoTime(item.created_at,true)}</small></button>)}</div>}
    </section>
      <section className="at-card at-training-result" aria-labelledby="at-test-result-title"><div className="at-card-heading"><div><h2 id="at-test-result-title">{job ? `Test for ${job.date}` : 'What the test will show'}</h2>{job && <p className="at-small">{STRATEGY_NAMES[job.strategy] || job.strategy}</p>}</div>{job && <span className="at-badge">{stateLabel(job.state)}</span>}</div>
        {!job ? <div className="at-empty"><CheckCircle2Icon size={26} /><p>Profit after costs, losing trades, the largest fall in the balance and the exact training cutoff will appear here.</p></div> : <>
          <p className={`at-job-detail ${['error','failed','blocked'].includes(job.state)?'at-warning':''}`} role="status">{['queued','running','training','replaying','collecting'].includes(job.state) && <LoaderCircleIcon size={17} className="at-spin" />}{job.detail || stateLabel(job.state)}</p>
          {replay ? <><div className="at-metrics at-test-metrics"><AutoMetric label="Test profit or loss" value={replay.net === undefined ? 'Not measured' : formatRupees(replay.net,true)} tone={(replay.net ?? 0)<0?'text-down':(replay.net ?? 0)>0?'text-up':''} note="After estimated costs" /><AutoMetric label="Finished trades" value={replay.trades?.length ?? 0} note="Simulated in time order" /><AutoMetric label="Winning trades" value={percent(replay.win_rate, false)} note="A win rate is not a profit guarantee" /><AutoMetric label="Largest fall" value={replay.max_drawdown === undefined?'Not measured':formatRupees(replay.max_drawdown)} note="From an earlier peak in the test" /></div>
            <EquityCurve job={job} />
            <button type="button" className="at-outline" onClick={()=>setDetails(true)}>View trades & test assumptions</button>
          </> : <div className="at-note">No completed replay results are available for this test.</div>}
          <div className="at-training-proof"><ShieldCheckIcon size={19} /><div><b>Training record</b><p>{training?.cutoff_ms ? `Only information available before ${autoTime(training.cutoff_ms,true)} was allowed.` : 'The exact cutoff will be recorded when training starts.'}</p><small>{training?.train_rows !== undefined ? `${training.train_rows.toLocaleString('en-IN')} training examples` : 'Training examples not yet measured'}{training?.validation?.rows !== undefined ? ` · ${training.validation.rows.toLocaleString('en-IN')} validation examples` : ''}{training?.validation?.accuracy !== undefined ? ` · Validation outcome accuracy ${percent(training.validation.accuracy)}` : ''}</small></div></div>
          {training?.validation?.baseline_accuracy !== undefined && <p className="at-note">Simple majority baseline: {percent(training.validation.baseline_accuracy)}. Model accuracy must be compared with this baseline; accuracy alone does not show profitable trades. Qualifying validation examples: {training.validation.selected_samples ?? 0}.</p>}{training?.reason && <p className="at-note">{training.reason}</p>}
          {evaluation&&<><h3>Multiple-date comparison</h3><div className="at-metrics at-test-metrics"><AutoMetric label="Experiment total" value={formatRupees(evaluation.summary.net_after_estimated_exit_costs,true)} note="Separate starting balances; includes estimated exit charges"/><AutoMetric label="Completed dates" value={`${evaluation.summary.completed_dates} / ${evaluation.summary.requested_dates}`} note={`${evaluation.summary.blocked_dates} blocked or missing`}/><AutoMetric label="Losing dates" value={evaluation.summary.losing_dates}/><AutoMetric label="Worst date" value={evaluation.summary.worst_date_net===null?'Not measured':formatRupees(evaluation.summary.worst_date_net,true)}/></div>
            <p className="at-note">{evaluation.summary.finished_trades} finished trades · {evaluation.summary.unclosed_positions} holdings still open · Paid costs {formatRupees(evaluation.summary.paid_costs)}. Keeping cash has a zero trading-profit baseline.</p>
            {!!evaluation.previously_inspected_dates?.length&&<p className="at-warning">Previously tested dates: {evaluation.previously_inspected_dates.join(', ')}. These are not fresh, unseen tests.</p>}
            <div className="at-table-wrap"><table className="at-table"><thead><tr><th>Date</th><th>Status</th><th>Instruments with data</th><th>After-cost result</th><th>Finished trades</th></tr></thead><tbody>{evaluation.dates.map(d=><tr key={d.date}><td>{d.date}</td><td>{stateLabel(d.state)}</td><td>{d.replay.coverage?`${d.replay.coverage.symbols_on_day} / ${d.replay.coverage.symbols}`:'Not measured'}</td><td>{d.replay.net_if_liquidated===undefined?'Not measured':formatRupees(d.replay.net_if_liquidated,true)}</td><td>{d.replay.trade_count??0}</td></tr>)}</tbody></table></div>
            <details className="at-details"><summary>Experiment assumptions & missing data</summary><ul>{[...evaluation.notes,...evaluation.data_errors].map((n,i)=><li key={i}>{n}</li>)}</ul><small>Frozen configuration: {evaluation.fingerprint}</small></details></>}
        </>}
      </section>
    </div>
    <p className="at-footnote">A good result on one date is not proof that a strategy works. Compare many untouched dates, costs and losing periods. Historical news is excluded unless its actual availability at the time can be established.</p>
    <Dialog open={details} onClose={()=>setDetails(false)} title={job?`Historical test · ${job.date}`:'Historical test'} description="These are simulated results, not trades sent to your broker." wide><div className="at-modal-body">
      <div className="at-replay-totals"><span>Starting play money <b>{formatRupees(replay?.initial_capital ?? job?.capital ?? 0)}</b></span><span>Ending play money <b>{replay?.ending_equity===undefined?'Not measured':formatRupees(replay.ending_equity)}</b></span><span>Estimated fees <b>{replay?.fees===undefined?'Not measured':formatRupees(replay.fees)}</b></span></div>
      <h3>What this test assumes</h3><ul className="at-assumptions">{[...(training?.notes ?? []),...(replay?.notes ?? [])].map((note,index)=><li key={index}>{note}</li>)}</ul>
      {!training?.notes?.length && !replay?.notes?.length && <p className="at-small">Current instrument availability can differ from past listings. Simulated costs and next-price fills can differ from real trading.</p>}
      <div className="at-table-wrap"><table className="at-table"><thead><tr><th>Instrument</th><th>Finished</th><th className="at-number">Quantity</th><th className="at-number">Result</th><th>Reason</th></tr></thead><tbody>{replay?.trades?.map((trade,index)=><tr key={`${trade.id ?? "trade"}-${index}`}><td>{trade.name || trade.symbol || trade.instrument_id || 'Recorded instrument'}</td><td>{autoTime(trade.closed_at ?? trade.exit_ms,true)}</td><td className="at-number">{trade.quantity ?? '—'}</td><td className={`at-number ${(trade.net ?? trade.pnl ?? 0)<0?'text-down':'text-up'}`}>{formatRupees(trade.net ?? trade.pnl ?? 0,true)}</td><td>{trade.reason || 'Recorded exit'}</td></tr>)}</tbody></table>{!replay?.trades?.length && <p className="at-note">No virtual trade was completed in this replay.</p>}</div>
    </div></Dialog>
  </AutoPage>;
}

function EquityCurve({job}: {job: TrainingJob}) {
  const points=job.result?.replay?.equity_curve?.map(point=>point.equity).filter((value): value is number=>typeof value==='number' && Number.isFinite(value)) ?? [];
  if(points.length<2)return null;
  const min=Math.min(...points),max=Math.max(...points),span=max-min || 1;
  const path=points.map((value,index)=>`${index?'L':'M'}${(index/(points.length-1)*100).toFixed(2)},${(42-(value-min)/span*38).toFixed(2)}`).join(' ');
  return <figure className="at-equity-curve"><figcaption>Play money through the test <span>{formatRupees(points[points.length-1])}</span></figcaption><svg viewBox="0 0 100 46" preserveAspectRatio="none" role="img" aria-label={`Test balance starts at ${formatRupees(points[0])} and ends at ${formatRupees(points[points.length-1])}`}><path d={path} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" className={points[points.length-1]>=points[0]?'text-accent':'text-down'} /></svg><div><span>Start of test</span><span>End of test</span></div></figure>;
}
