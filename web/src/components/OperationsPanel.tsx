import { ClipboardListIcon } from 'lucide-react';
import { usePoll } from '../hooks/usePoll';
import { getJson } from '../utils/api';
import { ErrorNote, Panel } from './Bits';

interface Operations {
  heartbeat?: number; errors?: string[]; reports: string[]; claude_handoff?: string;
  claude_artifact_check?: { status: string; checked?: number; issue_count?: number; scope?: string };
  claude_oos_checks?: { interval: string; status: string }[];
  release_check?: { at: string; passed: boolean; source_changed_during_checks: boolean } | null;
  worker_failure?: { at: number; error: string };
  backup?: { ok?: boolean; last_success?: string; databases?: number; artifacts?: number; restore_drill?: { ok: boolean; at: string } };
  health?: { findings: string[]; feed_errors: string[]; coverage: {
    started_at: number | null; published: number; missed: number; waiting: number; excluded: number; coverage_pct: number | null;
    groups: { interval: string; status: string; reason: string; n: number }[];
  }; cycles: { interval: string; cycles: number; max_duration_ms: number; failures: number }[] };
}
const fetchOperations = (signal: AbortSignal) => getJson<Operations>('/operations', signal);
const when = (value: string | number) => new Date(value).toLocaleString();

export function OperationsPanel() {
  const { data, error } = usePoll(fetchOperations, 15_000);
  const coverage = data?.health?.coverage;
  return <Panel id="operations" title="Reliability & daily reports" icon={ClipboardListIcon}>
    {error && <ErrorNote>{error}</ErrorNote>}
    {data?.worker_failure && <ErrorNote>Operations worker failed at {when(data.worker_failure.at)}: {data.worker_failure.error}</ErrorNote>}
    {!data?.heartbeat && <p className="mt-3 text-sm text-muted">Waiting for the operations worker's first verified backup and report.</p>}
    {data?.heartbeat && <p className="mt-3 text-sm text-muted">Last operations check: {when(data.heartbeat)} · Reports use IST calendar days.</p>}
    {data?.health?.findings.map(f => <p className="mt-3 rounded-md border border-line p-3 text-sm" key={f}>{f}</p>)}
    {[...(data?.errors ?? []), ...(data?.health?.feed_errors ?? [])].map(e => <div className="mt-3" key={e}><ErrorNote>{e}</ErrorNote></div>)}
    {coverage && <>
      <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {Object.entries({ Published: coverage.published, Missed: coverage.missed, Waiting: coverage.waiting, Excluded: coverage.excluded }).map(([name, n]) => <div className="rounded-lg border border-line p-3" key={name}><p className="text-sm text-muted">{name} · last 24h</p><p className="mt-1 text-xl tabular-nums">{n}</p></div>)}
      </div>
      <p className="mt-3 text-sm text-muted">Coverage counts model/candle opportunities observed since {coverage.started_at ? when(coverage.started_at) : 'audit installation'}. Candles never received and earlier unknown causes are not presented as measured coverage.</p>
      {coverage.groups.length > 0 && <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b border-line"><th className="py-2">Horizon</th><th>Status</th><th>Reason</th><th>Count</th></tr></thead><tbody>{coverage.groups.map(r => <tr className="border-b border-line/50" key={`${r.interval}-${r.status}-${r.reason}`}><td className="py-2 pr-3">{r.interval}</td><td className="pr-3">{r.status}</td><td className="pr-3">{r.reason.replace(/_/g, ' ')}</td><td>{r.n}</td></tr>)}</tbody></table></div>}
    </>}
    <div className="mt-5 grid gap-4 md:grid-cols-2">
      <div className="rounded-lg border border-line p-4"><p className="font-medium">Backup & recovery</p><p className="mt-2 text-sm text-muted">{data?.backup?.last_success ? `Last verified backup: ${when(data.backup.last_success)}` : 'No verified backup recorded'}</p><p className="mt-2 text-sm text-muted">{data?.backup?.databases ?? 0} databases · {data?.backup?.artifacts ?? 0} model/report files</p><p className="mt-2 text-sm text-muted">Restore drill: {data?.backup?.restore_drill ? `${data.backup.restore_drill.ok ? 'Passed' : 'Failed'} · ${when(data.backup.restore_drill.at)}` : 'Pending'}</p></div>
      <div className="rounded-lg border border-line p-4"><p className="font-medium">Independent verification</p><p className="mt-2 text-sm text-muted">Claude handoff: {data?.claude_handoff?.replace(/_/g, ' ') ?? 'Not reviewed yet'}</p><p className="mt-2 text-sm text-muted">Reconciliation artifact: {data?.claude_artifact_check ? `${data.claude_artifact_check.status} · ${data.claude_artifact_check.checked ?? 0} rows checked · ${data.claude_artifact_check.issue_count ?? 0} discrepancies` : 'Pending'}</p><p className="mt-2 text-sm text-muted">Arithmetic and timestamps are checked independently. This does not establish a predictive edge.</p></div>
    </div>
    <div className="mt-5"><p className="font-medium">Daily reports</p><div className="mt-3 flex flex-wrap gap-3">{data?.reports.map(day => <div className="rounded-lg border border-line px-3 py-2 text-sm" key={day}><span>{day}</span> · <a className="text-accent hover:underline" href={`/api/operations/report/${day}`}>Read report</a> · <a className="text-accent hover:underline" href={`/api/operations/report/${day}?format=json`}>JSON</a></div>)}</div></div>
    {data?.claude_oos_checks && <p className="mt-4 text-sm text-muted">Historical metric reconstruction: {data.claude_oos_checks.map(c => `${c.interval}: ${c.status}`).join(' · ')}. Matching an export does not establish future accuracy.</p>}
    {data?.release_check && <p className="mt-4 text-sm text-muted">Release checks: {data.release_check.passed ? 'Passed' : data.release_check.source_changed_during_checks ? 'Source changed during checks; rerun needed' : 'Needs attention'} · {when(data.release_check.at)}</p>}
  </Panel>;
}
