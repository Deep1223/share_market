import { getJson, sendJson } from './api';

export const STRATEGY_NAMES: Record<string, string> = {
  intraday: 'Same-day stocks', scalping: 'Quick trades', options: 'Options', futures: 'Futures',
  commodities: 'Gold & commodities', forex: 'Currency pairs', swing: 'Multi-day stocks',
};
export const DEFAULT_STRATEGIES = Object.keys(STRATEGY_NAMES);
export type Timestamp = string | number;
export interface AutoSession {
  id: string | number; capital: number; cash: number; state: string; started_at: Timestamp;
  strategies: string[]; use_claude: boolean;
}
export interface AutoPosition {
  id: string | number; instrument_id: string; name: string; symbol: string; strategy: string; quantity: number;
  entry_price: number; current_price: number; allocated: number; net: number; stop_price: number | null;
  target_price: number | null; opened_at: Timestamp; reason: string; stale: boolean;
}
export interface AutoTrade {
  id: string | number; name: string; strategy: string; quantity: number; entry_price: number; exit_price: number;
  net: number; fees: number; closed_at: Timestamp; reason: string;
}
export interface AutoNews {title: string; url: string; published_at: Timestamp; observed_at: Timestamp; source: string;}
export interface AutoCandidate {
  id: string; name: string; strategy: string; probability: number | null; price: number; action: string;
  allocated: number; quantity: number; reason: string; news: string[];
}
export interface AutoDecision {
  id: string | number; at: Timestamp; state: string; summary: string; candidates: AutoCandidate[]; news: AutoNews[];
  claude: {state: string; summary: string; risks: string[]}; skipped: {name: string; reason: string}[];
}
export interface AutoProvider {state: string; detail: string; count?: number;}
export interface AutoView {
  cost_profile?: CostProfile; calendar?: EventCalendar;
  scanner?: {state:string; processed:number; total:number; received?:number; fresh?:number; missing?:number; detail?:string; models?:Record<string,{considered:number;total:number;batch:number;at:number;detail:string}>};
  alerts?: {level:string;message:string}[];
  benchmarks?: {id: string | null; symbol: string; name: string; price: number | null; change_pct: number | null; market_ts: number | null; received_at: number | null; stale: boolean; market_open: boolean; note: string}[];
  mode: string; live_orders_enabled: boolean; session: AutoSession | null;
  account: {equity: number; net: number; realized: number; unrealized: number; invested: number; fees: number; required_reserve?: number; free_cash?: number};
  positions: AutoPosition[]; trades: AutoTrade[]; decisions: AutoDecision[];
  strategies: {id: string; name: string; description: string; state: string; reason: string}[];
  providers: {kotak: AutoProvider; news: AutoProvider; claude: AutoProvider; calendar?: AutoProvider}; busy: boolean; last_error: string | null;
}
export interface CostProfile {name:string;mode:'estimate'|'custom';confirmed:boolean;effective_from:string;estimated_round_trip_bps:number;slippage_bps:number;depth_participation:number;bar_participation:number;tariffs:Record<string,Record<string,number>>;version?:string;}
export interface CalendarEvent {id:string;title:string;at:number;all_day:boolean;source:string;url:string;symbols:string[];observed_at:number;provider_state:string;}
export interface EventCalendar {state:string;complete:boolean;detail:string;events:CalendarEvent[];sources:{source:string;state:string;at:number;detail:string}[];}
export interface TrainingResult {
  evaluation?: {fingerprint:string;previously_inspected_dates:string[];notes:string[];data_errors:string[];
    summary:{requested_dates:number;completed_dates:number;blocked_dates:number;net_after_estimated_exit_costs:number;realized:number;paid_costs:number;finished_trades:number;win_rate:number|null;losing_dates:number;worst_date_net:number|null;largest_single_test_drawdown:number;unclosed_positions:number};
    dates:{date:string;state:string;training:TrainingResult['training'];replay:{net_if_liquidated?:number;trade_count?:number;costs?:number;status?:string;reason?:string;coverage?:{symbols_on_day:number;symbols:number};positions?:unknown[]}}[];};
  training?: {
    status?: string; reason?: string; reasons?: string[]; train_rows?: number; cutoff_ms?: number; train_symbols?: number | string[];
    validation?: {accuracy?: number | null; baseline_accuracy?: number | null; selected_samples?: number; rows?: number; brier_score?: number | null}; notes?: string[];
  };
  replay?: {
    status?: string; reason?: string; net?: number; fees?: number; win_rate?: number | null;
    max_drawdown?: number; max_drawdown_pct?: number; initial_capital?: number; ending_equity?: number;
    trades?: {id?: string | number; name?: string; symbol?: string; instrument_id?: string; strategy?: string; quantity?: number; net?: number; pnl?: number; fees?: number; opened_at?: Timestamp; closed_at?: Timestamp; exit_ms?: number; reason?: string}[];
    equity_curve?: {at?: Timestamp; equity?: number; ts?: number}[]; notes?: string[];
  };
}
export interface TrainingJob {
  kind?:string;end_date?:string;
  id: string | number; state: string; created_at: Timestamp; date: string; strategy: string; capital: number;
  detail: string; result: TrainingResult | null;
}
export interface TrainingView {jobs: TrainingJob[];}
export interface StockItem {id: string; name: string; symbol: string; asset_class: string; lot_size: number;}
export interface StockSearch {items: StockItem[]; total: number;}

export const fetchAutoTrader = (signal?: AbortSignal) => getJson<AutoView>('/auto-trader', signal);
export const saveAutoCosts = (body:CostProfile) => sendJson<CostProfile>('POST','/auto-trader/costs',body);
export const refreshAutoCalendar = () => sendJson<{state:string}>('POST','/auto-trader/calendar/refresh',{});
export const importAutoCalendar = (format:string,content:string) => sendJson<EventCalendar>('POST','/auto-trader/calendar/import',{format,content});
export const startAutoEvaluation = (body:{date:string;end_date:string;strategy:string;capital:number}) => sendJson<TrainingView>('POST','/auto-trader/evaluation',body);
export const startAutoTrader = (body: {capital: number; strategies: string[]; use_claude: boolean}) => sendJson<AutoView>('POST', '/auto-trader/start', body);
export const stopAutoTrader = () => sendJson<AutoView>('POST', '/auto-trader/stop', {});
export const scanAutoTrader = () => sendJson<AutoView>('POST', '/auto-trader/scan', {});
export const syncAutoCatalog = () => sendJson<AutoView>('POST', '/auto-trader/catalog/sync', {});
export const fetchAutoTraining = (signal?: AbortSignal) => getJson<TrainingView>('/auto-trader/training', signal);
export const startAutoTraining = (body: {date: string; strategy: string; capital: number}) => sendJson<TrainingView>('POST', '/auto-trader/training', body);
export const searchAutoStocks = (q: string, kind: string, signal?: AbortSignal) => getJson<StockSearch>(`/auto-trader/stocks?${new URLSearchParams({q, kind})}`, signal);

export function autoTime(value: Timestamp | null | undefined, date = false): string {
  if (value === null || value === undefined || value === '') return 'Not recorded';
  const parsed = new Date(typeof value === 'number' && value < 10_000_000_000 ? value * 1000 : value);
  if (Number.isNaN(parsed.getTime())) return 'Not recorded';
  return parsed.toLocaleString('en-IN', {timeZone:'Asia/Kolkata', ...(date ? {day:'numeric', month:'short'} : {}), hour:'2-digit', minute:'2-digit', hour12:false}) + ' IST';
}
export function stateLabel(value: string | null | undefined): string {
  return (value || 'Not checked').replace(/[_-]/g, ' ').replace(/^./, char => char.toUpperCase());
}
export function safeNewsUrl(value: string): string | undefined {
  try {const url = new URL(value); return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : undefined;} catch {return undefined;}
}
