import { getJson, sendJson } from './api';
import { assertFocusSymbol } from '../data/instruments';

export interface PaperSettings {
  start_balance: number;
  slippage_bps: number;
  usdinr: number;
  gold: string;
  auto: boolean;
  edge: number;
  lots: number;
  max_lots: number;
  day_loss_pct: number;
  stop_days: number;
  target_days: number;
  risk_pct: number;
  corr_limit: number;
  kill: boolean;
  paused: boolean;
}

interface Position {
  id: number;
  symbol: string;
  contract: string;
  side: 'buy' | 'sell';
  lots: number;
  mode: 'manual' | 'auto';
  call_day: string | null;
  prob_up: number | null;
  opened_at: string;
  open_price: number;
  open_charges: number;
  stop_price: number | null;
  target_price: number | null;
  /** The pair's price now, the result so far after the opening charges (₹), and the contract's value (₹). */
  price: number;
  pnl: number;
  net_if_closed: number;
  price_stale: boolean;
  value: number;
}

interface ClosedTrade {
  id: number;
  symbol: string;
  contract: string;
  side: 'buy' | 'sell';
  lots: number;
  mode: 'manual' | 'auto';
  call_day: string | null;
  prob_up: number | null;
  opened_at: string;
  open_price: number;
  closed_at: string;
  close_price: number;
  open_charges: number;
  close_charges: number;
  reason: string;
  pnl: number;
}

export interface PairRow {
  symbol: string;
  contract: string;
  contract_name: string;
  exchange: 'NSE' | 'MCX';
  open: boolean;
  hours: string;
  price: number | null;
  price_age_min: number | null;
  call: number | null;
  call_day: string | null;
  call_today: boolean;
  lot_value: number | null;
  lot_margin: number | null;
  typical_move_pct: number | null;
  lots_open: number;
  lot_risk: number | null;
  risk_lots: number | null;
  setup: {symbol: string; ready: boolean; side: 'buy' | 'sell' | null; lots: number; reason: string; round_trip_cost: number | null;};
}

interface TrustCheck {
  key: string;
  label: string;
  ok: boolean;
  value: string;
}

export interface PaperView {
  settings: PaperSettings;
  account: {balance: number;unrealized: number;equity: number;margin: number;free: number;realized: number;};
  today: {day: string;start_equity: number;acted: boolean;stopped: string | null;};
  pairs: PairRow[];
  positions: Position[];
  trades: ClosedTrade[];
  stats: {trades: number;wins: number;win_rate: number | null;net: number;charges: number;since: string | null;curve: {at: string;equity: number;}[];};
  trust: {
    checks: TrustCheck[];
    passed: boolean;
    pairs: Record<string, {contract: string;break_even: number;cost_pct: number;move_pct: number;right: number | null;calls: number;}>;
  };
  correlations: Record<string, number>;
  contracts: Record<string, string>;
  gold_contracts: string[];
  auto_at: string;
  simulation: {only: boolean; fee_model: string; price_model: string; slippage_bps: number;};
  performance: {
    days: {day: string; trades: number; net: number; charges: number;}[];
    strategies: {mode: string; trades: number; wins: number; net: number;}[];
    losing_days: number;
    worst_day: number;
    worst_trade: number;
    max_drawdown: number;
    max_drawdown_pct: number;
    execution_impact: number;
    impact_trades: number;
  };
}

export const fetchPaper = (signal?: AbortSignal) => getJson<PaperView>('/paper', signal);
export const placeOrder = (symbol: string, side: 'buy' | 'sell', lots: number) => {
  assertFocusSymbol(symbol);
  return sendJson<PaperView>('POST', '/paper/order', { symbol, side, lots });
};
export const closeTrade = (id: number) => sendJson<PaperView>('POST', '/paper/close', { id });
export const saveSettings = (change: Partial<PaperSettings>) => sendJson<PaperView>('POST', '/paper/settings', change);
export const setPaperPaused = (on: boolean) => sendJson<PaperView>('POST', '/paper/pause', { on });
export const setKill = (on: boolean) => sendJson<PaperView>('POST', '/paper/kill', { on });
export const resetAccount = () => sendJson<PaperView>('POST', '/paper/reset', { confirm: 'RESET' });
