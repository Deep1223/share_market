import { getJson } from './api';

/** One AI chat's answer on a pair, as pasted on the AI Analyst page. */
interface AISource {
  source: string;
  label: string;
  prob_up: number;
  at: string;
  confidence?: string;
  reasons?: string[];
  risks?: string[];
  lessons?: {id: number;title: string;}[];
}

/** The AI Analyst's call on a pair: the average of every pasted answer. */
interface AICall {
  prob_up: number;
  made_at: string;
  sources: AISource[];
}

/** The Final Prediction on one pair for its next day, with the inputs it was made from. */
export interface FinalCall {
  symbol: string;
  /** The day the call was made on (its close is last_close); the call is for the one after. */
  as_of: string;
  /** In price: the close the call was made on, the latest 15-minute price, and where a typical day's move
   *  (median of the last 60) would take it. The models call the direction only, never the size. */
  last_close?: number;
  price?: number | null;
  typical_move?: number;
  up_to?: number;
  down_to?: number;
  prob_up: number;
  chart: number | null;
  pairs: number | null;
  /** The AI Analyst's chance of closing up, and whether the Final Prediction is it (else the two models' average). */
  ai?: number | null;
  ai_first?: boolean;
  ai_call?: AICall | null;
  autopilot?: { candidate_id: string; prob_up: number; issued_at: number; target_end: number };
}

/** The Scorekeeper's scorecard row for one model. */
export interface ScoreRow {
  model: string;
  calls: number;
  right_pct: number | null;
  /** Average move in the direction called, in %. */
  gain_pct: number | null;
}

export interface PastCall {
  session: string;
  symbol: string;
  prob_up: number;
  move: number;
  hit: number | null;
}

export interface FinalView {
  /** Last final day the call used; the call is for `day`, the next weekday. */
  as_of: string | null;
  day: string | null;
  made_at: string | null;
  /** When the call is fixed (11:00 IST on its day), and whether that time has passed. */
  fixed_at: string | null;
  fixed: boolean;
  /** Whether the AI Analyst's call comes first right now, and why (its record against the models' average). */
  ai: {first: boolean;why: string;};
  calls: FinalCall[];
  scorecard: ScoreRow[];
  past: PastCall[];
}

export const fetchPrediction = (signal?: AbortSignal) => getJson<FinalView>('/prediction', signal);

/** "Wed, 28 Oct" for a YYYY-MM-DD date. */
export function formatSession(day: string): string {
  return new Date(`${day}T00:00:00`).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' });
}

/** "11:00" for an ISO time, in India's time. */
export function formatIstTime(iso: string): string {
  return new Date(iso).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata' });
}
