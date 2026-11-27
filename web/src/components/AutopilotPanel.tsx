import { useState } from 'react';
import { ActivityIcon, CheckIcon, PauseIcon, PlayIcon, RefreshCwIcon, XIcon } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { usePoll } from '../hooks/usePoll';
import { getJson, sendJson } from '../utils/api';
import { ErrorNote, Panel } from './Bits';

interface Evidence {
  n: number; days: number; trades: number; eligible: boolean; reason: string;
  accuracy?: number; net_mean_bps?: number | null; drawdown_pct?: number; checks: Record<string, boolean>;
}
interface AutopilotStatus {
  enabled: boolean; online: boolean; state: string; heartbeat: number | null; errors: string[];
  counts: Record<string, number>; startup: { installed: boolean; method: string } | null;
  schedule: { interval: string; next_due: number; stage: string; failures: number }[];
  candidates: { id: string; interval: string; status: string; selected: string; max_days: number; ready_at: number; evidence: Evidence | null }[];
  events: { id: number; at: number; kind: string; interval: string | null; detail: string }[];
  forecasts: { candidate_id: string; symbol: string; interval: string; issued_at: number; target_end: number; prob_up: number; status: string; resolution: string }[];
  policy: { minimum_forward_days: number; minimum_signals: number; review_every_new_days: number; execution: string };
}
const fetchAutopilot = (signal: AbortSignal) => getJson<AutopilotStatus>('/autopilot', signal);
const at = (time: number) => new Date(time).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
const gateNames: Record<string, string> = { forward_days: 'Forward days', sample_size: 'Sample size', quote_coverage: 'Fresh entry quotes', observed_execution: 'Observed bid/ask evidence', paired_reference: 'Matched reference comparison', probability_edge: 'Probability edge', net_edge: 'Edge after costs', cost_stress: 'Double-cost test', calibration: 'Calibration', drawdown: 'Drawdown', all_pairs: 'Every pair' };

export function AutopilotPanel() {
  const { status } = useAuth();
  const [revision, setRevision] = useState(0);
  const { data, error } = usePoll(fetchAutopilot, 5000, [revision]);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const change = async () => {
    if (!data) return;
    setBusy(true); setActionError(null);
    try { await sendJson('POST', '/autopilot', { enabled: !data.enabled }); setRevision(v => v + 1); }
    catch (e) { setActionError(e instanceof Error ? e.message : 'Could not update automation'); }
    finally { setBusy(false); }
  };
  const active = data?.candidates.filter(c => c.status === 'active') ?? [];
  const observing = data?.candidates.filter(c => ['shadow', 'active', 'standby', 'incumbent'].includes(c.status)) ?? [];
  return <Panel id="autopilot" title="Research Autopilot" icon={RefreshCwIcon} aside={data && <div className="flex items-center gap-3"><span className={`rounded-full px-3 py-1 text-sm capitalize ${data.online && data.enabled ? 'bg-up/10 text-up' : 'bg-raised text-muted'}`}>{data.state}</span>{status?.user?.role === 'owner' && <button className="secondary-button" disabled={busy} onClick={() => void change()}>{data.enabled ? <PauseIcon size={16} /> : <PlayIcon size={16} />}{data.enabled ? 'Pause automation' : 'Resume automation'}</button>}</div>}>
    <p className="mt-3 text-muted">Updates data, runs scheduled comparisons, records forecasts before their outcomes and selects models from forward evidence. Routine learning runs without pasted AI answers.</p>
    {(error || actionError) && <div className="mt-4"><ErrorNote>{actionError || error}</ErrorNote></div>}
    {!data && !error && <p className="mt-4 text-sm text-muted" role="status">Loading automation status…</p>}
    {data && <>
      <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[['Models under observation', String(observing.length)], ['Scored forward forecasts', (data.counts.scored ?? 0).toLocaleString()], ['Outcomes pending', (data.counts.pending ?? 0).toLocaleString()], ['Promoted models', String(active.length)]].map(([label, value]) => <div key={label} className="rounded-lg border border-line bg-raised/25 p-4"><p className="text-sm text-muted">{label}</p><p className="mt-2 text-2xl font-semibold tabular-nums text-ink">{value}</p></div>)}
      </div>
      <div className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-sm text-muted">
        <span>Last heartbeat: {data.heartbeat ? at(data.heartbeat) : 'Waiting for worker'}</span>
        <span>Windows sign-in: {data.startup?.installed ? 'Automatic start installed' : 'App must remain running'}</span>
      </div>
      {!data.online && data.enabled && <p className="mt-4 rounded-md bg-raised px-4 py-3 text-sm text-muted">The worker is offline or has not started yet. It resumes with the application or the installed Windows sign-in launcher.</p>}
      {!data.enabled && <p className="mt-4 rounded-md bg-raised px-4 py-3 text-sm text-muted">New forecasts, model promotion and automated serving are paused. An experiment already in progress can finish saving its research result.</p>}
      {data.errors.length > 0 && <div className="mt-4"><ErrorNote>{data.errors.join(' · ')}</ErrorNote><p className="mt-2 text-sm text-muted">Automatic retries are scheduled. Forecasts require current data; old candles are not backfilled as new predictions.</p></div>}
      <div className="mt-5 grid gap-3 lg:grid-cols-3">{data.schedule.map(job => <div key={job.interval} className="rounded-lg border border-line p-4"><div className="flex justify-between gap-3"><span className="font-medium text-ink">{job.interval}</span><span className="text-sm text-muted">{active.some(c => c.interval === job.interval) ? 'Forward-qualified model serving' : 'Collecting evidence'}</span></div><p className="mt-2 break-words text-sm text-muted">{job.stage}</p><p className="mt-2 text-sm text-muted">Next eligibility check: {job.next_due ? at(job.next_due) : 'On new data'}</p></div>)}</div>
      <p className="mt-4 text-sm leading-relaxed text-muted">Promotion needs at least {data.policy.minimum_forward_days} scored days, {data.policy.minimum_signals} qualifying signals and positive evidence after costs. Checks repeat after {data.policy.review_every_new_days} new scored days. Existing models serve until a candidate qualifies. The worker records virtual outcomes and does not send broker orders.</p>
      {observing.length > 0 && <div className="mt-5 overflow-x-auto"><table className="w-full min-w-[700px] text-left text-sm"><thead className="border-b border-line text-muted"><tr><th className="py-3 font-medium">Model</th><th className="px-3 font-medium">Status</th><th className="px-3 font-medium">Days / outcomes</th><th className="px-3 font-medium">Signals</th><th className="px-3 font-medium">Net mean</th><th className="px-3 font-medium">Forward checks</th></tr></thead><tbody>{observing.map(c => <tr key={c.id} className="border-b border-line/60 last:border-0"><td className="py-3"><span className="font-medium">{c.interval} · {c.max_days} days</span><span className="mt-1 block text-sm text-muted">{c.selected === 'chart_model' ? 'Chart model' : c.selected === 'higher_timeframe' ? 'Higher timeframe' : c.selected === 'chart_patterns' ? 'Chart patterns' : c.selected === 'pair_context' ? 'Pair context' : 'Candle features'}</span></td><td className="px-3 capitalize">{c.status}</td><td className="px-3 tabular-nums">{c.evidence?.days ?? 0} / {c.evidence?.n ?? 0}</td><td className="px-3">{c.evidence?.trades ?? 0}</td><td className="px-3 tabular-nums">{c.evidence?.net_mean_bps == null ? '—' : `${c.evidence.net_mean_bps.toFixed(2)} bps`}</td><td className="px-3">{c.evidence && Object.keys(c.evidence.checks).length > 0 ? <details><summary className="cursor-pointer">{Object.values(c.evidence.checks).filter(Boolean).length}/{Object.keys(c.evidence.checks).length} met</summary><div className="my-3 space-y-2">{Object.entries(c.evidence.checks).map(([name, good]) => <span key={name} className="flex items-center gap-2">{good ? <CheckIcon size={14} className="text-up" /> : <XIcon size={14} className="text-muted" />}{gateNames[name] ?? name}</span>)}</div></details> : <span className="text-muted">Waiting for outcomes</span>}</td></tr>)}</tbody></table></div>}
      {data.forecasts.length > 0 && <details className="mt-5 rounded-lg border border-line p-4"><summary className="cursor-pointer text-sm font-medium">Latest timestamped forecasts</summary><ul className="mt-3 space-y-2">{data.forecasts.map(f => <li key={`${f.candidate_id}-${f.symbol}-${f.issued_at}`} className="flex flex-wrap justify-between gap-2 border-b border-line/50 py-2 text-sm"><span>{f.symbol} · {f.interval} · {(f.prob_up * 100).toFixed(1)}% up</span><span className="text-muted">{at(f.issued_at)} · {f.resolution}</span></li>)}</ul></details>}
      <details className="mt-5 rounded-lg border border-line p-4"><summary className="cursor-pointer text-sm font-medium"><ActivityIcon size={15} className="mr-2 inline" />Automation journal</summary>{data.events.length ? <ul className="mt-4 space-y-4">{data.events.slice(0, 15).map(event => <li key={event.id}><p className="text-sm font-medium text-ink">{event.kind.replace(/_/g, ' ')}{event.interval ? ` · ${event.interval}` : ''}<span className="ml-3 font-normal text-muted">{at(event.at)}</span></p><p className="mt-1 break-words text-sm text-muted">{event.detail}</p></li>)}</ul> : <p className="mt-3 text-sm text-muted">Events will appear when the worker starts.</p>}</details>
    </>}
  </Panel>;
}
