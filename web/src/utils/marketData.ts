import type { Candle, Direction, HistoryEntry, Market } from '../types/market';
import { assertFocusSymbol, isFocusSymbol } from '../data/instruments';

/** Bar sizes the local models were trained on (15m, 1h, 1 day). */
export const BAR_SIZES = [15, 60, 1440];

/** Base path of the candlecast Python backend (app/server.py); same origin as the UI. */
export const LOCAL_API = '/api';

/** Snap any minutes value to the nearest bar size the backend serves. */
export function barSize(minutes: number): number {
  return BAR_SIZES.reduce((best, m) => Math.abs(m - minutes) < Math.abs(best - minutes) ? m : best, BAR_SIZES[0]);
}

export async function fetchLocalCandles(symbol: string, minutes: number, signal: AbortSignal): Promise<Candle[]> {
  assertFocusSymbol(symbol);
  const params = new URLSearchParams({ symbol, minutes: String(minutes) });
  const res = await fetch(`${LOCAL_API}/candles?${params.toString()}`, { signal }).catch(() => {
    throw new Error('backend not reachable — is start.bat running?');
  });
  const json = await res.json().catch(() => null);
  if (!res.ok) throw new Error(json?.detail ?? `backend returned ${res.status}`);
  return json as Candle[];
}

/** MetaTrader 5's price this second and newest bars (app/live.py); live false when off. */
export interface LiveQuote {
  live: boolean;
  reason?: string | null;
  price?: number;
  time?: number;
  bars?: Candle[];
}

export async function fetchLive(symbol: string, minutes: number, signal: AbortSignal): Promise<LiveQuote> {
  assertFocusSymbol(symbol);
  const params = new URLSearchParams({ symbol, minutes: String(minutes) });
  const res = await fetch(`${LOCAL_API}/live?${params.toString()}`, { signal });
  if (!res.ok) return { live: false, reason: `backend returned ${res.status}` };
  return await res.json() as LiveQuote;
}

export type LivePrices = Record<string, { live: boolean; price: number | null; time: number | null }>;

export async function fetchLivePrices(signal: AbortSignal): Promise<LivePrices> {
  const res = await fetch(`${LOCAL_API}/live/prices`, { signal });
  if (!res.ok) throw new Error(`backend returned ${res.status}`);
  return await res.json() as LivePrices;
}

/** Your model's saved calls for this symbol, scored against what happened. Newest first. */
export async function fetchLocalHistory(symbol: string, minutes: number, signal: AbortSignal): Promise<HistoryEntry[]> {
  assertFocusSymbol(symbol);
  const params = new URLSearchParams({ symbol, minutes: String(minutes) });
  const res = await fetch(`${LOCAL_API}/history?${params.toString()}`, { signal });
  if (!res.ok) throw new Error(`backend returned ${res.status}`);
  return res.json();
}

export interface Quote {
  price: number;
  changePct: number;
  /** Today's 15m closes, oldest first. */
  closes: number[];
}

export async function fetchLocalQuotes(signal: AbortSignal): Promise<Record<string, Quote>> {
  const res = await fetch(`${LOCAL_API}/quotes`, { signal }).catch(() => {
    throw new Error('backend not reachable — is start.bat running?');
  });
  if (!res.ok) throw new Error(`backend returned ${res.status}`);
  const json = await res.json() as Record<string, Quote>;
  return Object.fromEntries(Object.entries(json).filter(([symbol]) => isFocusSymbol(symbol)));
}

export interface RemotePrediction {
  /** call: trade-qualified. wait: model lean only. stale/waiting: no current forecast. */
  state: 'call' | 'wait' | 'stale' | 'waiting';
  /** The model produced an UP/DOWN estimate for the target candle. */
  forecastAvailable: boolean;
  /** The estimate also clears the frozen validation and cost rules. */
  tradeEligible: boolean;
  reason?: string;
  direction?: Direction;
  /** % for `direction`. */
  probability?: number;
  /** 0–1, calibrated when `calibrated`. */
  probUp?: number;
  calibrated?: boolean;
  timing?: 'prospective' | 'late';
  /** The exact candle the call is about and when it is final (epoch ms). */
  targetTs?: number;
  targetEnd?: number;
  source?: 'autopilot';
  candidateId?: string;
}

const num = (v: unknown) => typeof v === 'number' && Number.isFinite(v) ? v : undefined;

/** POSTs { symbol, market, minutes, candles }; the server calls on the newest final candle it has stored. */
export async function fetchRemotePrediction(
endpoint: string,
payload: {symbol: string;market: Market;minutes: number;candles: Candle[];},
signal: AbortSignal)
: Promise<RemotePrediction> {
  assertFocusSymbol(payload.symbol);
  if (payload.market !== 'forex') throw new Error('Only the forex market is enabled');
  if (endpoint !== `${LOCAL_API}/predict`) throw new Error('External prediction endpoints are blocked');
  if (!BAR_SIZES.includes(payload.minutes)) throw new Error(`Supported bar sizes: ${BAR_SIZES.join(', ')}`);
  const res = await fetch(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal
  });
  if (!res.ok) throw new Error(`Model returned ${res.status}`);
  const json: Record<string, unknown> = await res.json();
  const state = json.state;
  if (state !== 'call' && state !== 'wait' && state !== 'stale' && state !== 'waiting') {
    throw new Error('Model response has no call state');
  }
  const direction = json.direction === 'up' || json.direction === 'down' ? json.direction : undefined;
  const probability = num(json.probability);
  // Infer the two flags for compatibility with a backend that has not restarted yet.
  const inferredForecast = (state === 'call' || state === 'wait') && direction !== undefined && probability !== undefined;
  const forecastAvailable = typeof json.forecast_available === 'boolean' ? json.forecast_available : inferredForecast;
  const tradeEligible = typeof json.trade_eligible === 'boolean' ? json.trade_eligible : state === 'call';
  if (tradeEligible && !forecastAvailable) throw new Error('Trade-eligible response has no model forecast');
  if ((forecastAvailable || tradeEligible) && (direction === undefined || probability === undefined)) {
    throw new Error('Model forecast must carry { direction, probability }');
  }
  return {
    state, forecastAvailable, tradeEligible, direction,
    reason: typeof json.reason === 'string' ? json.reason : undefined,
    probability, probUp: num(json.prob_up), calibrated: json.calibrated === true,
    timing: json.timing === 'prospective' || json.timing === 'late' ? json.timing : undefined,
    targetTs: num(json.target_ts), targetEnd: num(json.target_end),
    source: json.source === 'autopilot' ? 'autopilot' : undefined,
    candidateId: typeof json.candidate_id === 'string' ? json.candidate_id : undefined
  };
}
