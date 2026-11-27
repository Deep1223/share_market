import { Panel, ErrorNote } from './Bits';
import { usePoll } from '../hooks/usePoll';
import { getJson } from '../utils/api';

type Score = { calls: number; eligible: number; direction_accuracy: number | null; mean_net_bps: number | null };
type Run = { test_from: string; test_until: string; results: Record<string, Score>;
  kronos: { shared_verified: number; range_plus_agreement: Score } | null };
type Journal = { report: Run | null; forward: { cases: number; scored: number; priced_calls: number } | null;
  calls: { issued_at: number; symbol: string; action: string; trade_probability: number;
    context: { reasons: string[]; range_bps: number } }[] };

export function TradeFilterPanel() {
  const {data, error} = usePoll(signal => getJson<Journal>('/trade-filter', signal), 30000);
  const r = data?.report;
  const names = [['chart_55', 'Chart · 55% threshold'], ['chart_meta', 'Chart filter'],
    ['range_meta', 'Chart + Range filter'], ['range_meta_matched_chart', 'Chart · equal call count']];
  return <Panel id="trade-filter" title="1h TRADE / WAIT experiment">
    {error ? <ErrorNote>{error}</ErrorNote> : !data ? <p>Loading results…</p> : !r ?
      <p>No completed experiment yet. Run <code>python -m app.trade_filter</code> with the project environment.</p> : <>
      <p className="my-3 text-sm text-muted">{r.test_from} to {r.test_until} · Historical replay · Assumed round-trip costs · Shadow only</p>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr>{['Method', 'Calls', 'Direction right', 'Net bps / call'].map(text => <th className="p-2" key={text}>{text}</th>)}</tr></thead>
        <tbody>{names.map(([id,label]) => {const score = r.results[id]; return <tr key={id} className="border-t border-line">
          <td className="p-2">{label}</td><td>{score.calls.toLocaleString()}</td>
          <td>{score.direction_accuracy == null ? '—' : (100 * score.direction_accuracy).toFixed(1) + '%'}</td>
          <td>{score.mean_net_bps?.toFixed(2) ?? '—'}</td></tr>;})}</tbody></table></div>
      {r.kronos && <p className="mt-2 text-sm text-muted">Kronos agreement on {r.kronos.shared_verified.toLocaleString()} matching candles · {r.kronos.range_plus_agreement.calls} calls · {r.kronos.range_plus_agreement.mean_net_bps?.toFixed(2) ?? '—'} net bps per call.</p>}
      <p className="mt-4 text-sm">Forward observation · {data.forward?.cases ?? 0} decisions · {data.forward?.scored ?? 0} outcomes · {data.forward?.priced_calls ?? 0} shadow trades with bid/ask evidence</p>
      {data.calls.map(row => <p key={row.symbol + row.issued_at} className="mt-1 text-xs text-muted">
        {new Date(row.issued_at).toLocaleString()} · {row.symbol} · {row.action} · expected range {row.context.range_bps.toFixed(1)} bps · {row.context.reasons.join(', ').replace(/_/g, ' ') || 'Context available'}
      </p>)}
    </>}
  </Panel>;
}
