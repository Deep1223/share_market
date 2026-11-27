import { useState } from 'react';
import { AlertTriangleIcon, CheckCircle2Icon, HeartPulseIcon, InfoIcon, ListChecksIcon, NetworkIcon, RefreshCwIcon, ShieldCheckIcon, WrenchIcon, XCircleIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Empty, ErrorNote, PageTitle, Panel } from '../components/Bits';
import { usePoll } from '../hooks/usePoll';
import { agoLabel } from '../utils/format';
import { fetchMonitor, monitorCheck, type Monitor as MonitorView, type MonitorFinding } from '../utils/site';

const LEVEL = {
  problem: { icon: XCircleIcon, tone: 'text-down', label: 'Problem' },
  warning: { icon: AlertTriangleIcon, tone: 'text-amber-400', label: 'Warning' },
  info: { icon: InfoIcon, tone: 'text-accent', label: 'Waiting for you' }
} as const;

const KIND: Record<string, {label: string;tone: string;}> = {
  fixed: { label: 'Fixed', tone: 'bg-up/10 text-up' },
  problem: { label: 'Problem', tone: 'bg-down/10 text-down' },
  warning: { label: 'Warning', tone: 'bg-amber-400/15 text-amber-400' },
  resolved: { label: 'Resolved', tone: 'bg-raised text-muted' }
};

/** The Health Monitor: what is wrong right now, what needs you, and what it fixed on its own. */
export function Monitor() {
  const [version, setVersion] = useState(0);
  // A rejected provider target should become visible while this page is open without waiting for the 10-minute check.
  const { data, error } = usePoll(fetchMonitor, 15_000, [version]);
  const [busy, setBusy] = useState(false);

  const check = async () => {
    setBusy(true);
    try {
      await monitorCheck();
      toast.success('Checked everything');
      setVersion((v) => v + 1);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'The check could not run right now');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-5">
      <PageTitle icon={HeartPulseIcon} title="Health Monitor">
        Every 10 minutes it checks every part: the disk, the background work, each model's schedule, today's AI prompt,
        Paper Trading's limits and the cloud's 10 GB. It restarts what stopped and tells you what needs you.
      </PageTitle>

      {error && <ErrorNote>{error}</ErrorNote>}
      {data &&
      <>
          <NowPanel data={data} busy={busy} onCheck={check} />
          <OutboundPanel data={data} />
          <LogPanel data={data} />
        </>
      }
    </div>);

}

const OUTCOME = {
  success: 'bg-up/10 text-up', error: 'bg-down/10 text-down', blocked: 'bg-amber-400/15 text-amber-400'
} as const;

function OutboundPanel({ data }: {data: MonitorView;}) {
  const audit = data.outbound;
  return (
    <Panel id="outbound-api" icon={NetworkIcon} title="Outbound API audit"
      aside={<span className={`rounded-full px-2.5 py-1 text-xs font-medium ${!audit.available || audit.blocked_24h ? 'bg-amber-400/15 text-amber-400' : 'bg-up/10 text-up'}`}>
        {!audit.available ? 'Audit unavailable' : audit.blocked_24h ? `${audit.blocked_24h} blocked / 24h` : 'Policy clear'}
      </span>}>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5 font-medium text-ink"><ShieldCheckIcon className="h-4 w-4 text-up" /> Allowed market feeds</span>
        {audit.policy.map((item) => <span key={item.symbol} className="rounded-full border border-line bg-raised/50 px-2 py-1">
          {item.symbol} <span className="text-muted">→ {item.ticker}</span>
        </span>)}
      </div>
      <p className="mt-2 text-xs leading-relaxed text-muted">
        Browser API calls stay on this CandleCast server. Credentials, request bodies, query strings and raw replies are never logged.
      </p>
      {audit.events.length === 0 ?
        <Empty>No outbound service call has been made since audit logging was enabled.</Empty> :
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-xs">
            <thead className="border-b border-line text-muted"><tr>
              <th className="px-2 py-2 font-medium">Result</th><th className="px-2 py-2 font-medium">Service</th>
              <th className="px-2 py-2 font-medium">Operation</th><th className="px-2 py-2 font-medium">Target</th>
              <th className="px-2 py-2 font-medium">Context</th><th className="px-2 py-2 text-right font-medium">When</th>
            </tr></thead>
            <tbody className="divide-y divide-line/60">{audit.events.map((event) => {
              const context = ['symbol', 'interval', 'period', 'rows'].filter((key) => event.meta[key] != null)
                .map((key) => `${key} ${event.meta[key]}`).join(' · ');
              return <tr key={event.id}>
                <td className="px-2 py-2.5"><span className={`rounded-full px-2 py-0.5 font-medium ${OUTCOME[event.outcome]}`}>{event.outcome}</span></td>
                <td className="px-2 py-2.5 font-medium text-ink">{event.service.replace(/_/g, ' ')}</td>
                <td className="px-2 py-2.5 text-ink/85">{event.operation}</td>
                <td className="px-2 py-2.5 font-mono text-ink/85">{event.target}</td>
                <td className="px-2 py-2.5 text-muted">{context || event.status || '—'}{event.duration_ms != null ? ` · ${event.duration_ms} ms` : ''}</td>
                <td className="px-2 py-2.5 text-right text-muted">{agoLabel(Date.parse(event.at))}</td>
              </tr>;
            })}</tbody>
          </table>
        </div>}
    </Panel>
  );
}

function NowPanel({ data, busy, onCheck }: {data: MonitorView;busy: boolean;onCheck: () => void;}) {
  const order = { problem: 0, warning: 1, info: 2 };
  const findings = [...data.findings].sort((a, b) => order[a.level] - order[b.level]);
  const problems = findings.filter((f) => f.level === 'problem').length;
  const warnings = findings.filter((f) => f.level === 'warning').length;

  return (
    <Panel
      id="monitor-now"
      icon={ListChecksIcon}
      title="Right now"
      aside={
      <button
        type="button"
        onClick={onCheck}
        disabled={busy}
        className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-xs font-medium text-ink hover:bg-raised disabled:opacity-50">

          <RefreshCwIcon className={`h-3.5 w-3.5 ${busy ? 'animate-spin' : ''}`} aria-hidden="true" />
          {busy ? 'Checking…' : 'Check now'}
        </button>
      }>

      <p className="mt-2 text-sm text-muted">
        {problems + warnings === 0 ?
        <span className="inline-flex items-center gap-1.5 font-medium text-up">
            <CheckCircle2Icon className="h-4 w-4" aria-hidden="true" /> Everything is running
          </span> :
        <>
            <span className={problems ? 'font-semibold text-down' : 'text-ink'}>{problems} {problems === 1 ? 'problem' : 'problems'}</span> ·{' '}
            <span className={warnings ? 'font-semibold text-amber-400' : 'text-ink'}>{warnings} {warnings === 1 ? 'warning' : 'warnings'}</span>
          </>
        }
        {data.checked_at && <> · checked {agoLabel(Date.parse(data.checked_at))}</>}
      </p>
      {findings.length > 0 &&
      <ul className="mt-3 flex flex-col divide-y divide-line/60">
          {findings.map((f, i) => <FindingRow key={`${f.area}-${i}`} finding={f} />)}
        </ul>
      }
    </Panel>);

}

function FindingRow({ finding: f }: {finding: MonitorFinding;}) {
  const level = LEVEL[f.level];
  const Icon = level.icon;
  return (
    <li className="flex gap-3 py-2.5">
      <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${level.tone}`} aria-label={level.label} />
      <div className="text-sm">
        <p className="text-ink">
          <span className="font-semibold">{f.area}</span> · {f.message}
        </p>
        {f.todo && <p className="mt-0.5 text-xs text-muted">{f.todo}</p>}
      </div>
    </li>);

}

function LogPanel({ data }: {data: MonitorView;}) {
  return (
    <Panel id="monitor-log" icon={WrenchIcon} title="What the Health Monitor found and fixed">
      {data.log.length === 0 ?
      <Empty>Nothing yet: it writes here when it fixes something, finds a new problem, or sees one go away.</Empty> :

      <ul className="mt-3 flex flex-col divide-y divide-line/60">
          {data.log.map((e, i) =>
        <li key={`${e.at}-${i}`} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2 text-sm">
              <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${KIND[e.kind]?.tone ?? 'bg-raised text-muted'}`}>
                {KIND[e.kind]?.label ?? e.kind}
              </span>
              <span className="font-medium text-ink">{e.area}</span>
              <span className="min-w-0 flex-1 text-ink/85">{e.message}</span>
              <span className="text-xs text-muted">{agoLabel(Date.parse(e.at))}</span>
            </li>
        )}
        </ul>
      }
    </Panel>);

}
