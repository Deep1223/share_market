import { LockIcon, RadioTowerIcon } from 'lucide-react';
import { usePoll } from '../hooks/usePoll';
import { getJson } from '../utils/api';
import { ErrorNote, Panel } from './Bits';

interface Feed {
  state: string; source?: 'kotak' | 'openalgo'; error?: string | null; contracts?: string[]; broker?: string; last_data_at?: number;
  messages?: Record<string, number>; records_written?: number; retry_at?: number; updated_at?: number;
}
interface Storage { folder: string; bytes: number; files: number; symbols: Record<string, { bytes: number; days: number; first_day: string | null; last_day: string | null }> }
interface Test { stage: string; days: number; minimum_days: number; final_days: number; at: number; passed?: string[] }
interface DepthView {
  feed: Feed; storage: Storage; test: Test | null; fast_orders: { allowed: boolean; reason: string };
  plan: { minimum_days: number; final_days: number; horizons_min: number[] };
}

const STATE: Record<string, string> = {
  not_configured: 'Not connected: add Kotak Neo or OpenAlgo in Settings → Broker',
  not_started: 'Starting with the research worker', waiting_market: 'MCX closed: waiting for 09:00 IST',
  logging_in: 'Logging in to Kotak Neo', connecting: 'Connecting', streaming: 'Recording', error: 'Reconnecting',
  stopped: 'Restarting the feed', starting: 'Starting the feed',
};
const size = (bytes: number) => bytes >= 1e9 ? `${(bytes / 1e9).toFixed(2)} GB` : `${(bytes / 1e6).toFixed(1)} MB`;
const fetchDepth = (signal: AbortSignal) => getJson<DepthView>('/depth', signal);

export function DepthFeedPanel() {
  const { data, error } = usePoll(fetchDepth, 10_000);
  const days = data ? Math.max(data.test?.days ?? 0, ...Object.values(data.storage.symbols).map(s => s.days), 0) : 0;
  const goal = data?.plan.final_days ?? 40;
  return <Panel id="depth-feed" icon={RadioTowerIcon} title="MCX gold order book" aside={data && <span className="text-sm text-muted">{STATE[data.feed.state] ?? data.feed.state}</span>}>
    {error && <ErrorNote>{error}</ErrorNote>}
    {data && <>
      {data.feed.error && data.feed.state !== 'not_configured' && <p className="mt-3 text-sm text-muted">{data.feed.error}</p>}
      <div className="mt-4 grid gap-3 md:grid-cols-3">
        <div className="rounded-lg border border-line p-4"><p className="font-medium">Live feed{data.feed.source ? ` · ${data.feed.source === 'kotak' ? 'Kotak Neo' : 'OpenAlgo'}` : ''}</p>
          <p className="mt-2 text-sm text-muted">{data.feed.contracts?.join(' · ') || 'GOLD · GOLDM · GOLDPETAL front month'}</p>
          <p className="mt-2 text-sm text-muted">{data.feed.last_data_at ? `Last snapshot ${new Date(data.feed.last_data_at).toLocaleTimeString()}` : 'No snapshot yet'} · {(data.feed.records_written ?? 0).toLocaleString()} this session</p></div>
        <div className="rounded-lg border border-line p-4"><p className="font-medium">Stored in the project</p>
          <p className="mt-2 text-sm text-muted">{size(data.storage.bytes)} · {data.storage.files.toLocaleString()} files</p>
          <p className="mt-2 break-all text-sm text-muted">{data.storage.folder}</p></div>
        <div className="rounded-lg border border-line p-4"><p className="font-medium">Test</p>
          <p className="mt-2 text-sm text-muted">{days} of {goal} trading days · first look at {data.plan.minimum_days}</p>
          <div className="mt-3 h-2 overflow-hidden rounded-full bg-raised" role="img" aria-label={`${days} of ${goal} trading days collected`}><div className="h-full bg-accent" style={{ width: `${Math.min(100, 100 * days / goal)}%` }} /></div>
          <p className="mt-3 flex items-center gap-2 text-sm text-muted"><LockIcon size={15} className={data.fast_orders.allowed ? 'text-up' : ''} />Fast orders: {data.fast_orders.reason}</p></div>
      </div>
    </>}
  </Panel>;
}
