import { useState } from 'react';
import { Panel, ErrorNote } from './Bits';
import { usePoll } from '../hooks/usePoll';
import { getJson } from '../utils/api';

type Score = { opportunities: number; trades: number; priced: number; unpriced: number;
  mean_net_bps: number | null; mean_stress_bps: number | null; end_inr: number | null; max_drawdown_pct: number };
type Method = { action: string; stop_bps: number; weight: number; reasons: string[];
  expected_net_bps?: number; stress_expected_net_bps?: number };
type View = {
  report: null | { id: string; test_from: string; test_until: string; results: Record<string, Score>;
    by_pair: Record<string, Record<string, Score>>;
    policies: Record<string, { allowed_pairs: string[] }> };
  calendar: { state: string; provider_observed_at?: number }; execution_basis: string;
  forward: (Score & { method: string })[]; pending?: number;
  qualification: Record<string, { status: string; matched: number; days: number }>;
  calls: { symbol: string; issued_at: number; methods: Record<string, Method> }[];
};
const names: Record<string, string> = { legacy: 'Original selection', profit: 'Profit-based entry',
  context: 'Profit + market context', cash: 'Stay in cash', claude: 'Original + Claude Opus',
  codex: 'Original + Codex', gemini: 'Original + Gemini', sonnet: 'Original + Claude Sonnet', both: 'Original + both AIs' };
const number = (v: number | null) => v === null ? '—' : v.toFixed(2);

function Results({ rows }: { rows: (Score & { method: string })[] }) {
  return <div className="overflow-x-auto"><table className="w-full text-left text-sm">
    <thead><tr>{['Method', 'Trades', 'Results / opportunities', 'Net bps / trade', 'Stress bps / trade', '₹1,000 becomes', 'Max drawdown'].map(h =>
      <th scope="col" className="whitespace-nowrap p-2 font-medium text-muted" key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map(r => <tr key={r.method} className="border-t border-line">
      <th scope="row" className="p-2 font-normal">{names[r.method] ?? r.method}</th>
      <td className="p-2 tabular-nums">{r.trades.toLocaleString()}</td>
      <td className="p-2 tabular-nums">{r.priced.toLocaleString()} / {r.opportunities.toLocaleString()}{r.unpriced > 0 && <span className="block text-xs text-muted">{r.unpriced} unavailable</span>}</td>
      <td className="p-2 tabular-nums">{number(r.mean_net_bps)}</td><td className="p-2 tabular-nums">{number(r.mean_stress_bps)}</td>
      <td className="p-2 tabular-nums">{number(r.end_inr)}</td><td className="p-2 tabular-nums">{number(r.max_drawdown_pct)}%</td>
    </tr>)}</tbody>
  </table></div>;
}

export function ProfitFilterPanel() {
  const { data, error } = usePoll(signal => getJson<View>('/profit-filter', signal), 30000);
  const [pair, setPair] = useState('all');
  const report = data?.report;
  const historical = report && (pair === 'all' ? report.results : report.by_pair[pair]);
  return <Panel id="profit-filter" title="1h profit-based BUY / SELL / WAIT">
    {error ? <ErrorNote>{error}</ErrorNote> : !data ? <p className="text-sm text-muted">Loading paper comparison…</p> : !report ?
      <p className="text-sm text-muted">The profit experiment has not finished training yet.</p> : <div className="space-y-5">
      <p className="text-sm text-muted">Paper experiment. Entries need expected profit above doubled costs and positive earlier selection evidence. The range forecast sets stop distance and position size. Live model adoption remains disabled.</p>
      <div className="grid gap-3 sm:grid-cols-2">{['profit', 'context'].map(v => <div className="rounded-md border border-line p-3" key={v}>
        <h3 className="text-sm font-medium">{names[v]}</h3>
        <p className="mt-1 text-xs text-muted">Selection-qualified pairs: {report.policies[v].allowed_pairs.join(', ') || 'None — WAIT'}</p>
        <p className="mt-1 text-xs text-muted">Forward review: {data.qualification[v]?.status.replace(/_/g, ' ') ?? 'collecting'} · {data.qualification[v]?.matched ?? 0} matched outcomes · {data.qualification[v]?.days ?? 0} days</p>
      </div>)}</div>
      <section aria-label="Historical profit comparison">
        <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-semibold">Historical development comparison</h3>
          <label className="text-xs text-muted">Pair <select className="ml-2 rounded-md border border-line bg-canvas p-2 text-ink" value={pair} onChange={e => setPair(e.target.value)}>
            <option value="all">All pairs</option>{Object.keys(report.by_pair).map(s => <option key={s}>{s}</option>)}
          </select></label></div>
        <p className="my-2 text-xs text-muted">{report.test_from} to {report.test_until}. Previously examined history; estimated candle-based stop fills and trading costs. All methods share the same range-based risk limits. Each pair can use at most one third of capital; unused capital stays in cash.</p>
        {historical && <Results rows={Object.entries(historical).map(([method, score]) => ({ method, ...score }))} />}
      </section>
      <section aria-label="Forward profit comparison"><h3 className="text-sm font-semibold">Fresh paper evidence</h3>
        <p className="my-2 text-xs text-muted">{data.execution_basis} Quote gaps remain unpriced. Missing AI infrastructure is unavailable; a recorded on-time WAIT keeps cash. AI fees are excluded. {data.pending ?? 0} decisions pending.</p>
        {data.forward.length ? <Results rows={data.forward} /> : <p className="text-sm text-muted">Waiting for new hourly decisions after this experiment was frozen.</p>}
        <p className="mt-2 text-xs text-muted">Review requires at least 30 days, 300 matched opportunities and 100 trades, positive cost-stressed evidence and drawdown below 5%. A passing screen still requires review; it does not authorize live orders.</p>
      </section>
      <p className="text-xs text-muted">Economic calendar: {data.calendar.state.replace(/_/g, ' ')}. A missing or stale calendar blocks entries.</p>
      {data.calls.length > 0 && <section aria-label="Latest profit decisions"><h3 className="text-sm font-semibold">Latest decisions</h3>
        {data.calls.map(call => <div key={call.symbol + call.issued_at} className="mt-2 border-t border-line pt-2 text-xs">
          <p>{call.symbol} · {new Date(call.issued_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })} IST</p>
          {['profit', 'context'].map(v => { const m = call.methods[v]; return <p className="mt-1 text-muted" key={v}>
            {names[v]}: {m.action} · expected net {number(m.expected_net_bps ?? null)} bps · stop {number(m.stop_bps)} bps · capital {(m.weight * 100).toFixed(1)}%
            {m.reasons.length > 0 && ` · ${m.reasons.join(', ').replace(/_/g, ' ')}`}
          </p>; })}
        </div>)}
      </section>}
    </div>}
  </Panel>;
}
