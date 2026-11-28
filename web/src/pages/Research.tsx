import { useState, type FormEvent } from 'react';
import { CheckIcon, DownloadIcon, FlaskConicalIcon, LoaderCircleIcon, PlayIcon, ShieldCheckIcon, XIcon } from 'lucide-react';
import { Empty, ErrorNote, PageTitle, Panel } from '../components/Bits';
import { useAuth } from '../contexts/AuthContext';
import { AutopilotPanel } from '../components/AutopilotPanel';
import { TradeFilterPanel } from '../components/TradeFilterPanel';
import { ProfitFilterPanel } from '../components/ProfitFilterPanel';
import { OperationsPanel } from '../components/OperationsPanel';
import { ModelGatePanel } from '../components/ModelGatePanel';
import { DepthFeedPanel } from '../components/DepthFeedPanel';
import { McxModelPanel } from '../components/McxModelPanel';
import { usePoll } from '../hooks/usePoll';
import { LOCAL_API } from '../utils/marketData';
import { fetchResearch, startResearch, type Interval, type Pair, type ResearchRun, type RollingJoint } from '../utils/research';

const PAIRS: Pair[] = ['XAUUSD', 'EURUSD', 'GBPUSD'];
const LABELS: Record<string, string> = {
  fresh_holdout: 'Test period has not been used by another experiment', enough_days: 'At least 30 test days',
  enough_trades: 'At least 100 qualifying historical signals', probability_edge: 'Probability improvement survives uncertainty',
  cost_edge: 'Daily net edge survives uncertainty', cost_stress: 'Positive mean at twice the assumed cost',
  calibration: 'Calibration error within 5 percentage points', all_pairs: 'Positive probability and net edge on every pair',
};
const MODEL_NAMES: Record<string, string> = { candle_baseline: 'Original candle features', pair_context: 'Pair identity + market context', chart_patterns: 'Context + chart patterns', higher_timeframe: 'Context + last hour and day', market_context: 'Context + last hour/day + tick activity' };
const JOINT_CHECKS: Record<string, string> = {
  enough_outer_folds: 'At least 4 rolling test blocks', class_support: 'At least 200 outcomes in each of down, neutral and up',
  probability_edge: 'Three-way probability improvement survives uncertainty', coverage: 'Trades on 5–50% of bars, 500+ trades',
  net_edge: 'Daily net edge survives uncertainty', cost_stress: 'Positive mean at twice the assumed cost',
  all_pairs: 'Positive net mean on every pair',
};
const number = (value: number | null | undefined, digits = 2, suffix = '') => value == null ? '—' : `${value.toFixed(digits)}${suffix}`;
const signed = (value: number | null | undefined, suffix = '') => value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(2)}${suffix}`;
const when = (value: string | number) => new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });

export function Research() {
  const { status } = useAuth();
  const [interval, setInterval] = useState<Interval>('1h');
  const [days, setDays] = useState(1260);
  const [costs, setCosts] = useState<Record<Pair, number>>({ XAUUSD: 3, EURUSD: 2, GBPUSD: 2.5 });
  const [submitting, setSubmitting] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const { data, error } = usePoll(signal => fetchResearch(interval, signal), 3000, [interval]);
  const waiting = pending !== null && !data?.history.some(run => run.id === pending);
  const busy = submitting || waiting || Boolean(data?.running);
  const owner = status?.user?.role === 'owner';
  const latest = data?.latest?.config.interval === interval ? data.latest : null;
  const launch = async (event: FormEvent) => {
    event.preventDefault(); setSubmitting(true); setActionError(null);
    try { const run = await startResearch({ interval, max_days: days, costs_bps: costs }); setPending(run.id); }
    catch (err) { setActionError(err instanceof Error ? err.message : 'Unable to start experiment'); }
    finally { setSubmitting(false); }
  };
  return <div className="flex flex-col gap-6">
    <PageTitle icon={FlaskConicalIcon} title="Prediction Lab">
      Compare models on unseen periods. Measure probability quality, costs and the range of possible outcomes.
    </PageTitle>
    <ProfitFilterPanel />
    <TradeFilterPanel />
    <AutopilotPanel />
    <OperationsPanel />
    <ModelGatePanel />
    <DepthFeedPanel />
    <McxModelPanel />
    {(error || actionError) && <ErrorNote>{actionError || error}</ErrorNote>}
    <Panel id="research-config" title="Run an experiment" aside={<span className="rounded-full bg-accent/10 px-3 py-1 text-sm text-accent">Research · virtual evaluation</span>}>
      <form onSubmit={launch} className="mt-5 flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          <label className="flex flex-col gap-2 text-sm text-muted">Prediction horizon
            <select className="rounded-md border border-line bg-surface px-3 py-2 text-ink" value={interval} onChange={e => setInterval(e.target.value as Interval)}>
              <option value="15m">Next 15 minutes</option><option value="1h">Next hour</option><option value="1d">Next trading day</option>
            </select>
          </label>
          <label className="flex flex-col gap-2 text-sm text-muted">Maximum market days
            <input type="number" min={250} max={5000} step={1} required value={Number.isFinite(days) ? days : ''} onChange={e => setDays(e.target.valueAsNumber)} className="rounded-md border border-line bg-surface px-3 py-2 text-ink" />
          </label>
          {PAIRS.map(pair => <label key={pair} className="flex flex-col gap-2 text-sm text-muted">{pair} round trip (bps)
            <input type="number" min={0} max={100} step={.1} required value={Number.isFinite(costs[pair]) ? costs[pair] : ''} onChange={e => setCosts(old => ({ ...old, [pair]: e.target.valueAsNumber }))} className="rounded-md border border-line bg-surface px-3 py-2 text-ink" />
          </label>)}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="max-w-3xl text-sm leading-relaxed text-muted">Costs are assumptions covering spread, fees and slippage. One basis point is 0.01% of price. Adjust them to your venue; the test also checks twice this cost.</p>
          <button type="submit" className="primary-button" disabled={!owner || busy || !data}>
            {busy ? <LoaderCircleIcon size={17} className="animate-spin motion-reduce:animate-none" /> : <PlayIcon size={17} />}{busy ? 'Experiment running' : 'Run comparison'}
          </button>
        </div>
        {!owner && <p className="text-sm text-muted">Reports are shared with this workspace. The owner can start training experiments.</p>}
        {busy && <p role="status" aria-live="polite" className="rounded-md border border-accent/25 bg-accent/5 px-4 py-3 text-sm text-ink">{data?.running?.stage || 'Starting the experiment…'} · Results are saved automatically; you can leave this page.</p>}
      </form>
    </Panel>
    {!data && !error && <p role="status" className="text-sm text-muted">Loading experiment history…</p>}
    {latest ? <Report run={latest} /> : data && <Panel id="research-empty" title="Build evidence before relying on a model">
      <Empty>No completed {interval} experiment yet. Run a comparison using the stored history for all three pairs.</Empty>
      <div className="mt-5 grid gap-4 sm:grid-cols-4">{[['Fit', 'Learn from the oldest 55% of days.'], ['Compare', 'Choose the model on the next 15%.'], ['Calibrate', 'Adjust probability estimates on a separate 15%.'], ['Test', 'Open the final 15% only after selection.']].map(([title, detail]) => <div key={title} className="rounded-lg border border-line p-4"><p className="font-medium text-ink">{title}</p><p className="mt-2 text-sm text-muted">{detail}</p></div>)}</div>
    </Panel>}
    {data && data.history.length > 0 && <Panel id="research-history" title="Experiment journal" aside={<span className="text-sm text-muted">Latest {data.history.length} runs</span>}>
      <div className="mt-4 overflow-x-auto"><table className="w-full min-w-[640px] text-left text-sm"><thead className="border-b border-line text-muted"><tr><th className="py-3 font-medium">Started</th><th className="px-3 font-medium">Horizon</th><th className="px-3 font-medium">Status</th><th className="px-3 font-medium">Details</th><th className="font-medium">Report</th></tr></thead><tbody>
        {data.history.map(run => <tr key={run.id} className="border-b border-line/60 last:border-0"><td className="py-3">{when(run.created_at)}</td><td className="px-3">{run.config.interval}</td><td className="px-3 capitalize">{run.status}</td><td className="max-w-sm px-3 text-muted">{run.error || (run.status === 'reused' ? 'Same data and settings; existing result reused.' : run.stage)}</td><td><a className="inline-flex items-center gap-1 text-accent hover:underline" href={`${LOCAL_API}/research/${run.id}`}><DownloadIcon size={15} />JSON<span className="sr-only"> for {when(run.created_at)}</span></a></td></tr>)}
      </tbody></table></div>
    </Panel>}
  </div>;
}

function Stat({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <div className="rounded-lg border border-line bg-raised/30 p-4"><p className="text-sm text-muted">{label}</p><p className="mt-2 text-2xl font-semibold tabular-nums tracking-tight text-ink">{value}</p><p className="mt-2 text-sm leading-relaxed text-muted">{detail}</p></div>;
}

function RollingJointPanel({ joint }: { joint: RollingJoint }) {
  const o = joint.overall;
  const gain = o.brier_gain_ci;
  const first = joint.folds[0], last = joint.folds[joint.folds.length - 1];
  return <Panel id="research-joint" title="Up / flat / down test" aside={<span className="text-sm text-muted">Rolling · {joint.folds.length} blocks · development only</span>}>
    <p className="mt-3 text-sm text-muted">{first?.outer_from} to {last?.outer_until} · {o.n.toLocaleString()} bars · "Flat" means the move was smaller than the assumed cost. A trade needs ≥{number(joint.threshold * 100, 0, '%')} for up or down.</p>
    <div className="mt-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Stat label="Every-bar lean accuracy" value={number(o.lean_accuracy, 2, '%')} detail="UP or DOWN shown on every bar, scored on direction." />
      <Stat label="Trade call accuracy" value={number(o.win_rate, 2, '%')} detail={`${o.trades.toLocaleString()} calls · ${number(o.coverage, 1, '%')} of bars`} />
      <Stat label="Mean after assumed costs" value={signed(o.net_mean_bps, ' bps')} detail={`${number(o.win_after_cost_pct, 1, '%')} of calls won after costs`} />
      <Stat label="Probability vs each pair's mix" value={gain ? `${signed(gain[0] * 1000)} to ${signed(gain[1] * 1000)}` : 'Not enough evidence'} detail="Brier gain ×1000, 95% interval. A range spanning zero means no edge." />
    </div>
    <div className="mt-5 overflow-x-auto"><table className="w-full min-w-[640px] text-left text-sm"><thead className="border-b border-line text-muted"><tr><th className="py-3 font-medium">Pair</th><th className="px-3 font-medium">Lean accuracy</th><th className="px-3 font-medium">Trade calls</th><th className="px-3 font-medium">Call accuracy</th><th className="px-3 font-medium">Net mean</th></tr></thead><tbody>{PAIRS.map(pair => { const p = joint.per_pair[pair]; return p && <tr key={pair} className="border-b border-line/60 last:border-0"><td className="py-3 font-medium">{pair}</td><td className="px-3">{number(p.lean_accuracy, 2, '%')}</td><td className="px-3">{p.trades.toLocaleString()}</td><td className="px-3">{number(p.win_rate, 2, '%')}</td><td className="px-3">{signed(p.net_mean_bps, ' bps')}</td></tr>; })}</tbody></table></div>
    <details className="mt-5 rounded-lg border border-line p-4"><summary className="cursor-pointer text-sm font-medium text-ink">Screen · {Object.values(joint.checks).filter(Boolean).length}/{Object.keys(joint.checks).length} criteria met</summary>
      <ul className="mt-4 grid gap-3 sm:grid-cols-2">{Object.entries(joint.checks).map(([key, good]) => <li key={key} className="flex items-start gap-2 text-sm">{good ? <CheckIcon size={17} className="shrink-0 text-up" /> : <XIcon size={17} className="shrink-0 text-muted" />}<span>{JOINT_CHECKS[key] || key}</span></li>)}</ul>
    </details>
  </Panel>;
}

function Report({ run }: { run: ResearchRun }) {
  const r = run.report, m = r.holdout;
  const passed = r.screening.state === 'paper_candidate';
  return <>
    <Panel id="research-verdict" icon={ShieldCheckIcon} title={passed ? 'Ready for forward paper evaluation' : 'An edge is not established yet'} aside={<a className="secondary-button" href={`${LOCAL_API}/research/${run.id}`}><DownloadIcon size={16} />Download report</a>}>
      <p className="mt-3 text-muted">{r.screening.message}</p>
      <p className="mt-2 text-sm text-muted">{MODEL_NAMES[r.selected]} · Test: {r.split.holdout.from} to {r.split.holdout.until} · {m.n.toLocaleString()} outcomes over {m.days} days</p>
      <div className="mt-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Probability skill vs fixed baseline" value={signed(m.brier_skill * 100, '%')} detail="Positive means lower probability error than the up-rate learned from training." />
        <Stat label="Mean after assumed costs" value={signed(m.net_mean_bps, ' bps')} detail={`${m.trades.toLocaleString()} qualifying signals · ${number(m.coverage, 1, '%')} of test opportunities`} />
        <Stat label="Daily mean uncertainty" value={m.net_daily_mean_ci_bps ? `${signed(m.net_daily_mean_ci_bps[0])} to ${signed(m.net_daily_mean_ci_bps[1])}` : 'Not enough evidence'} detail="Approximate 95% interval, in bps, using blocks of days. A range spanning zero is inconclusive." />
        <Stat label="Simulated maximum drawdown" value={number(m.max_drawdown_pct, 2, '%')} detail="Equal allocation across available pairs, fixed costs, unleveraged close-to-close simulation." />
      </div>
      <details className="mt-5 rounded-lg border border-line p-4"><summary className="cursor-pointer text-sm font-medium text-ink">Historical screening · {Object.values(r.screening.checks).filter(Boolean).length}/{Object.keys(r.screening.checks).length} criteria met</summary>
        <ul className="mt-4 grid gap-3 sm:grid-cols-2">{Object.entries(r.screening.checks).map(([key, good]) => <li key={key} className="flex items-start gap-2 text-sm">{good ? <CheckIcon size={17} className="shrink-0 text-up" /> : <XIcon size={17} className="shrink-0 text-muted" />}<span>{LABELS[key] || key}</span></li>)}</ul>
      </details>
    </Panel>
    <Panel id="research-forecast" title="Estimated next-close ranges" aside={<span className="text-sm text-muted">Saved research snapshots</span>}>
      <p className="mt-3 text-sm text-muted">These use the exact model tested above, trained through {r.model_trained_until}. Values are tied to each snapshot time. Nominal 80% ranges covered {number(r.range_quality.observed_coverage, 1, '%')} of holdout outcomes.</p>
      <div className="mt-5 grid gap-4 lg:grid-cols-3">{r.forecasts.map(f => <div key={f.symbol} className="rounded-lg border border-line p-5">
        <div className="flex items-center justify-between"><span className="font-semibold text-ink">{f.symbol}</span><span className="rounded-full bg-raised px-2 py-1 text-sm text-muted">Research</span></div>
        <p className="mt-4 text-2xl font-semibold text-ink">{number(f.prob_up * 100, 1, '%')} <span className="text-sm font-normal text-muted">chance of an up close</span></p>
        <div className="mt-4 h-2 overflow-hidden rounded-full bg-raised" role="img" aria-label={`${number(f.prob_up * 100, 1)} percent probability of an up close`}><div className="h-full bg-accent" style={{ width: `${f.prob_up * 100}%` }} /></div>
        <dl className="mt-5 grid grid-cols-3 gap-2 text-sm">{['Downside · 10th', 'Median · 50th', 'Upside · 90th'].map((label, i) => <div key={label}><dt className="text-muted">{label}</dt><dd className="mt-2 font-medium tabular-nums text-ink">{number(f.price_quantiles[i], f.symbol === 'XAUUSD' ? 2 : 5)}</dd><dd className="mt-1 text-muted">{signed(f.return_quantiles_pct[i], '%')}</dd></div>)}</dl>
        <p className="mt-5 border-t border-line pt-3 text-sm text-muted">As of {when(f.as_of)}</p>
      </div>)}</div>
    </Panel>
    <Panel id="research-pairs" title="Results by pair">
      <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[720px] text-left text-sm"><thead className="border-b border-line text-muted"><tr><th className="py-3 font-medium">Pair</th><th className="px-3 font-medium">Direction accuracy</th><th className="px-3 font-medium">Probability skill</th><th className="px-3 font-medium">Signals</th><th className="px-3 font-medium">Net mean</th><th className="px-3 font-medium">Twice the cost</th></tr></thead><tbody>{PAIRS.map(pair => { const p = r.per_symbol[pair]; return <tr key={pair} className="border-b border-line/60 last:border-0"><td className="py-3 font-medium">{pair}</td><td className="px-3">{number(p.accuracy, 2, '%')}</td><td className="px-3">{signed(p.brier_skill * 100, '%')}</td><td className="px-3">{p.trades.toLocaleString()}</td><td className="px-3">{signed(p.net_mean_bps, ' bps')}</td><td className="px-3">{signed(p.double_cost_mean_bps, ' bps')}</td></tr>; })}</tbody></table></div>
    </Panel>
    {r.rolling_joint && <RollingJointPanel joint={r.rolling_joint} />}
    <div className="grid gap-6 xl:grid-cols-2">
      <Panel id="research-selection" title="How the model was selected">
        <p className="mt-3 text-sm text-muted">Lower Brier score means better probability estimates. Selection uses its own period; the final test does not choose the winner.</p>
        <div className="mt-4 space-y-3">{r.candidates.map(candidate => <div key={candidate.name} className={`flex flex-wrap justify-between gap-2 rounded-lg border p-4 ${candidate.name === r.selected ? 'border-accent/40 bg-accent/5' : 'border-line'}`}><span className="text-sm">{MODEL_NAMES[candidate.name]}{candidate.name === r.selected && <span className="ml-2 text-accent">Selected</span>}</span><span className="font-mono text-sm">{number(candidate.selection_brier, 5)}</span></div>)}</div>
        <div className="mt-5 flex h-3 overflow-hidden rounded-full" role="img" aria-label="Chronological blocks: 55 percent fit, 15 percent selection, 15 percent calibration, 15 percent holdout"><div className="w-[55%] bg-accent" /><div className="w-[15%] bg-accent/65" /><div className="w-[15%] bg-accent/35" /><div className="w-[15%] bg-up/60" /></div>
        <dl className="mt-4 space-y-3 text-sm">{Object.entries(r.split).map(([name, block]) => <div key={name} className="flex flex-wrap justify-between gap-2"><dt className="capitalize text-ink">{name}</dt><dd className="text-muted">{block.from} — {block.until} · {block.purged} overlapping labels removed</dd></div>)}</dl>
      </Panel>
      <Panel id="research-calibration" title="Does the confidence match reality?">
        <p className="mt-3 text-sm text-muted">Calibration error: {number(m.calibration_error_pct, 2)} percentage points. Each row compares predicted up probability with observed up closes in the final test.</p>
        <div className="mt-4 overflow-x-auto"><table className="w-full text-left text-sm"><thead className="border-b border-line text-muted"><tr><th className="py-2 font-medium">Predicted</th><th className="px-2 font-medium">Observed</th><th className="px-2 text-right font-medium">Outcomes</th></tr></thead><tbody>{m.calibration.map(bin => <tr key={bin.from_pct} className="border-b border-line/60 last:border-0"><td className="py-2.5">{number(bin.predicted_up_pct, 1, '%')}</td><td className="px-2">{number(bin.actual_up_pct, 1, '%')}</td><td className="px-2 text-right tabular-nums">{bin.n.toLocaleString()}</td></tr>)}</tbody></table></div>
      </Panel>
    </div>
    <Panel id="research-method" title="Data and interpretation">
      <p className="mt-3 text-sm text-muted">{r.audit.raw_rows.toLocaleString()} source candles · {r.audit.forming_excluded} forming candles excluded · {r.audit.gap_targets_excluded.toLocaleString()} targets excluded at data gaps.</p>
      <ul className="mt-4 list-disc space-y-2 pl-5 text-sm leading-relaxed text-muted">{r.limitations.map(note => <li key={note}>{note}</li>)}</ul>
      <p className="mt-4 break-all border-t border-line pt-3 text-xs text-muted">Experiment {run.id} · Data/config fingerprint {r.fingerprint}</p>
    </Panel>
  </>;
}
