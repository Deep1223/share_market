import { BrainCircuitIcon } from 'lucide-react';
import { usePoll } from '../hooks/usePoll';
import { getJson } from '../utils/api';
import { ErrorNote, Panel } from './Bits';

interface WalkForward { n?: number; lean_accuracy?: number | null; trades?: number; hit_rate?: number; net_mean_bps?: number; passed?: boolean }
interface Forward { n: number; issued?: number; lean_accuracy?: number; trades?: number; trade_hit_rate?: number | null }
interface ModelEntry { stage: string; days: number; walk_forward?: WalkForward; forward?: Forward }
interface Forecast { base: string; interval: string; symbol: string; bar_end: number; p_up: number; lean: string; trade: string | null }
interface McxView {
  report: { at: number; stage: string; stage_best: string; edge_proven: boolean; models: Record<string, ModelEntry> } | null;
  latest: Record<string, Forecast>;
  plan: { minimum_days: number; final_days: number; bases: string[]; intervals: string[] };
}

const pct = (value?: number | null) => value == null ? '—' : `${value.toFixed(1)}%`;
const fetchModel = (signal: AbortSignal) => getJson<McxView>('/depth/model', signal);

export function McxModelPanel() {
  const { data, error } = usePoll(fetchModel, 30_000);
  const report = data?.report;
  return <Panel id="mcx-model" icon={BrainCircuitIcon} title="MCX gold model (shadow)" aside={<span className="text-sm text-muted">{report ? `Updated ${new Date(report.at).toLocaleString()}` : 'Waiting for the first MCX trading day'}</span>}>
    <p className="mt-3 text-sm text-muted">Its own model for MCX gold futures: real exchange volume, open interest, order book and the spot move. It trains each night on Kotak data; first result at {data?.plan.minimum_days ?? 20} trading days, decision at {data?.plan.final_days ?? 40}. Forecasts are recorded and scored, never traded.</p>
    {error && <ErrorNote>{error}</ErrorNote>}
    {data && <div className="mt-4 overflow-x-auto"><table className="w-full min-w-[720px] text-left text-sm">
      <thead className="border-b border-line text-muted"><tr><th className="py-2 font-medium">Contract</th><th className="px-3 font-medium">Stage</th><th className="px-3 font-medium">Lean accuracy</th><th className="px-3 font-medium">Trade calls · right</th><th className="px-3 font-medium">Live shadow</th><th className="px-3 font-medium">Latest forecast</th></tr></thead>
      <tbody>{data.plan.bases.flatMap(base => data.plan.intervals.map(interval => {
        const key = `${base}_${interval}`, m = report?.models[key], wf = m?.walk_forward, fw = m?.forward, last = data.latest[key];
        return <tr key={key} className="border-b border-line/60 last:border-0">
          <td className="py-2.5 font-medium">{base} · {interval}</td>
          <td className="px-3">{m ? `${m.stage} · ${m.days} of ${data.plan.final_days} days` : '—'}</td>
          <td className="px-3">{pct(wf?.lean_accuracy)}</td>
          <td className="px-3">{wf?.trades != null ? `${wf.trades.toLocaleString()} · ${pct(wf.hit_rate)}` : '—'}</td>
          <td className="px-3">{fw && fw.n > 0 ? `${fw.n} scored · ${pct(fw.lean_accuracy)}` : '—'}</td>
          <td className="px-3">{last ? `${last.trade ? `TRADE ${last.trade.toUpperCase()}` : `LEAN ${last.lean.toUpperCase()}`} ${(Math.max(last.p_up, 1 - last.p_up) * 100).toFixed(1)}% · ${new Date(last.bar_end).toLocaleTimeString()}` : '—'}</td>
        </tr>;
      }))}</tbody>
    </table></div>}
  </Panel>;
}
