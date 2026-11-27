import { getJson, sendJson } from './api';
import type { FinalCall, ScoreRow } from './finalPrediction';

export type ModelState = 'ok' | 'waiting' | 'late' | 'off';

/** Whether one part did its job on schedule (see app/overview.py). */
export interface ModelHealth {
  key: string;
  name: string;
  role: string;
  state: ModelState;
  /** ISO time of its last activity. */
  last: string | null;
  detail: string;
}

export interface Overview {
  models: ModelHealth[];
  as_of: string | null;
  /** The day the calls are for. */
  day: string | null;
  made_at: string | null;
  strongest: FinalCall[];
  scorecard: ScoreRow[];
}

/** The Pair Moves Model's latest call and the moves it read. */
export interface PairMoves {
  as_of: string | null;
  made_at: string | null;
  /** The stored daily change of each pair (xauusd_ret, eurusd_ret, gbpusd_ret). */
  cues: Record<string, number>;
  trained_on: number | null;
  tickers: Record<string, string>;
  calls: {symbol: string;prob_up: number;}[];
}

interface ScoredCall {
  model: string;
  symbol: string;
  session: string;
  said: number;
  move: number;
  outcome: number;
  hit: number | null;
}

export interface QualityMetrics {
  n: number | null;
  accuracy: number | null;
  majority_accuracy: number | null;
  edge_vs_majority_pp: number | null;
  brier_score: number | null;
  confident_share: number | null;
  confident_accuracy: number | null;
  strategy_trades: number | null;
  win_rate: number | null;
  gross_return_pct: number | null;
  max_drawdown_pct: number | null;
  calibration_error_pct: number | null;
  max_calibration_gap_pct: number | null;
}

export interface QualityModel extends QualityMetrics {
  kind: 'chart' | 'pairs';
  interval: '15m' | '1h' | '1d';
  model_id: number | null;
  created_at: string | null;
  audited_at: string | null;
  state: 'needs_audit' | 'waiting' | 'weak' | 'uncalibrated' | 'positive';
}

interface QualityAudit {
  generated_at: string;
  models: QualityModel[];
  scored: ({model: string;} & QualityMetrics)[];
  outcomes: {
    total: number; verified: number; mismatched: number; missing_prices: number;
    status: 'waiting' | 'verified' | 'problem';
  };
  paper: {
    status: 'waiting' | 'verified' | 'problem'; closed_trades: number; manual_trades: number; auto_trades: number;
    wins: number; win_rate: number | null; net_pnl: number; max_drawdown_pct: number | null;
    pnl_verified: number; pnl_mismatches: number; auto_linked: number; auto_unlinked: number;
    side_mismatches: number; probability_mismatches: number; pnl_vs_daily_outcome_agreement_pct: number | null;
  };
}

export interface Scores {
  total: number;
  models: ScoreRow[];
  recent: ScoredCall[];
  quality: QualityAudit;
}

/** The Chart Model's daily call for every pair's next day, and its daily model's walk-forward test. */
interface ChartModelView {
  as_of: string | null;
  made_at: string | null;
  calls: {symbol: string;prob_up: number;}[];
  accuracy: number | null;
  confident_accuracy: number | null;
  confident_share: number | null;
}

export const fetchOverview = (signal?: AbortSignal) => getJson<Overview>('/overview', signal);
export const fetchChartModel = (market: string, signal?: AbortSignal) => getJson<ChartModelView>(`/chart-model?market=${market}`, signal);
export const fetchPairModel = (signal?: AbortSignal) => getJson<PairMoves>('/pair-model', signal);
export const fetchScores = (signal?: AbortSignal) => getJson<Scores>('/scores', signal);

/** One thing the Health Monitor found in its last check. */
export interface MonitorFinding {
  area: string;
  /** problem: something stopped; warning: working, but worse than it should; info: waiting for you. */
  level: 'problem' | 'warning' | 'info';
  message: string;
  /** What to do about it, when it isn't something the Health Monitor fixes itself. */
  todo: string | null;
}

export interface Monitor {
  checked_at: string | null;
  findings: MonitorFinding[];
  /** Newest first: problems found, fixes made, problems gone. */
  log: {kind: 'problem' | 'warning' | 'fixed' | 'resolved';area: string;message: string;at: string;}[];
  outbound: {
    available: boolean;
    blocked_24h: number;
    policy: {symbol: string;ticker: string;}[];
    events: {
      id: number; at: string; service: string; operation: string; target: string;
      outcome: 'success' | 'error' | 'blocked'; duration_ms: number | null; status: string | null;
      meta: Record<string, string | number | boolean>;
    }[];
  };
}

export const fetchMonitor = (signal?: AbortSignal) => getJson<Monitor>('/monitor', signal);
export const monitorCheck = () => sendJson<Monitor>('POST', '/monitor/check');
