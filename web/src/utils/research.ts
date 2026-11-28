import { getJson, sendJson } from './api';

export type Interval = '15m' | '1h' | '1d';
export type Pair = 'XAUUSD' | 'EURUSD' | 'GBPUSD';
export interface ResearchConfig {
  interval: Interval;
  max_days: number;
  costs_bps: Record<Pair, number>;
}
export interface ResearchMetrics {
  n: number; days: number; accuracy: number; brier: number; baseline_brier: number; brier_skill: number;
  brier_gain_ci: [number, number] | null; calibration_error_pct: number | null;
  coverage: number; trades: number; net_mean_bps: number | null; net_daily_mean_ci_bps: [number, number] | null;
  net_return_pct: number; max_drawdown_pct: number; double_cost_mean_bps: number | null; win_rate: number | null;
  calibration: { from_pct: number; to_pct: number; n: number; predicted_up_pct: number; actual_up_pct: number; gap_pct: number }[];
}
/** Rolling DOWN/NEUTRAL/UP development screen (1h only). Development evidence, never promotion evidence. */
export interface JointSummary {
  n: number; days: number; class_counts: Record<'down' | 'neutral' | 'up', number>;
  accuracy: number; balanced_accuracy: number | null; lean_accuracy: number | null;
  brier: number; baseline_brier: number; brier_gain_ci: [number, number] | null;
  coverage: number; trades: number; win_rate: number | null; win_after_cost_pct: number | null;
  net_mean_bps: number | null; net_daily_mean_ci_bps: [number, number] | null; double_cost_mean_bps: number | null;
}
export interface RollingJoint {
  protocol: string; evidence_type: string; threshold: number; policy: string; state: string;
  folds: { fold: number; outer_from: string; outer_until: string; training_rows: number; outer_rows: number }[];
  overall: JointSummary; per_pair: Record<Pair, JointSummary>; per_session?: Record<string, JointSummary>;
  checks: Record<string, boolean>;
}
export interface ResearchReport {
  rolling_joint?: RollingJoint;
  fingerprint: string; selected: string; model_trained_until: string; calibration_until: string;
  split: Record<string, { from: string; until: string; rows: number; days: number; purged: number }>;
  candidates: { name: string; selection_brier: number; features: string[] }[];
  holdout: ResearchMetrics; per_symbol: Record<Pair, ResearchMetrics>;
  per_period: (ResearchMetrics & { from: string; until: string })[];
  screening: { state: 'paper_candidate' | 'edge_not_established'; checks: Record<string, boolean>; message: string };
  range_quality: { nominal_coverage: number; observed_coverage: number; median_absolute_error_bps: number };
  forecasts: { symbol: Pair; as_of: number; last_price: number; prob_up: number; return_quantiles_pct: number[]; price_quantiles: number[] }[];
  limitations: string[];
  audit: { raw_rows: number; forming_excluded: number; gap_targets_excluded: number };
}
export interface ResearchRun {
  id: string; status: string; created_at: string; finished_at?: string; stage: string;
  config: ResearchConfig; error?: string; report: ResearchReport;
}
export interface ResearchView {
  defaults: ResearchConfig; running: ResearchRun | null; latest: ResearchRun | null;
  history: Omit<ResearchRun, 'report'>[];
}
export const fetchResearch = (interval: Interval, signal?: AbortSignal) => getJson<ResearchView>(`/research?interval=${interval}`, signal);
export const startResearch = (config: ResearchConfig) => sendJson<{ id: string; status: string }>('POST', '/research', config);
