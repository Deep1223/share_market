import { ShieldCheckIcon } from 'lucide-react';
import { usePoll } from '../hooks/usePoll';
import { getJson } from '../utils/api';
import { ErrorNote, Panel } from './Bits';

interface Comparison { passed: boolean; matched: number; days?: number; reason: string; checks?: Record<string, boolean> }
interface Gate {
  at: number; minimum_days: number; minimum_matched: number;
  horizons: { interval: string; reference_id: string | null; candidates: { id: string; family: string; status: string; cost_head: boolean; comparison: Comparison | null }[] }[];
  collection: { quotes: number; bidask_last_received: number | null; event_vintages: number;
    calendar: { state: string }; slippage_bps_assumed: number; commission_bps_assumed: number };
}
const fetchGate = (signal: AbortSignal) => getJson<Gate | null>('/operations/gate', signal);
export function ModelGatePanel() {
  const { data, error } = usePoll(fetchGate, 15_000);
  return <Panel id="model-gate" title="Model promotion & market evidence" icon={ShieldCheckIcon}>
    <p className="mt-3 text-sm text-muted">Chart and research challengers must earn their place on the same future candles. Historical accuracy alone cannot replace the serving model.</p>
    {error && <ErrorNote>{error}</ErrorNote>}
    {!data && !error && <p className="mt-3 text-sm text-muted">Waiting for the first shared comparison report.</p>}
    {data && <>
      <p className="mt-3 text-sm text-muted">At least {data.minimum_days} matched days and {data.minimum_matched} outcomes, plus probability and cost checks. Baselines: the frozen reference, 50%, and the pair's preceding 1,000 known outcomes. Last check: {new Date(data.at).toLocaleString()}.</p>
      <div className="mt-4 grid gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-line p-4"><p className="font-medium">Observed bid / ask</p><p className="mt-2 text-sm text-muted">{data.collection.quotes.toLocaleString()} samples · Last receipt: {data.collection.bidask_last_received ? new Date(data.collection.bidask_last_received).toLocaleString() : 'Waiting for MT5'}</p><p className="mt-2 text-sm text-muted">Virtual execution uses bid/ask samples and assumes {data.collection.slippage_bps_assumed} bps round-trip slippage, {data.collection.commission_bps_assumed} bps commission. These are estimates, not broker fills.</p></div>
        <div className="rounded-lg border border-line p-4"><p className="font-medium">Economic events</p><p className="mt-2 text-sm text-muted">{data.collection.calendar.state.replace(/_/g, ' ')} · {data.collection.event_vintages.toLocaleString()} recorded event versions</p><p className="mt-2 text-sm text-muted">{data.collection.calendar.state === 'awaiting_bridge' ? 'Attach CandleCastLiveCalendar to one MT5 chart once to start collection.' : 'Each revision keeps its receipt time. Newly received releases cannot become inputs to older forecasts.'}</p></div>
      </div>
      <div className="mt-4 overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b border-line"><th className="py-2">Horizon / family</th><th>Status</th><th>Matched evidence</th><th>Decision</th></tr></thead><tbody>{data.horizons.flatMap(h => h.candidates.map(c => <tr className="border-b border-line/50" key={c.id}><td className="py-3 pr-3">{h.interval} · {c.family === 'chart' ? 'Chart model' : 'Research model'}<span className="block text-muted">{c.cost_head ? 'Cost-aware probabilities recorded' : 'Directional probability'}</span></td><td className="pr-3">{c.status === 'incumbent' ? 'Frozen reference' : c.status}</td><td className="pr-3">{c.comparison ? `${c.comparison.matched} outcomes / ${c.comparison.days ?? 0} days` : 'Comparison reference'}</td><td>{c.comparison?.reason ?? 'Remains fixed during challenger evaluation'}</td></tr>))}</tbody></table></div>
    </>}
  </Panel>;
}
