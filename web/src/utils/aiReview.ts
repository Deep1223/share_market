import { getJson, sendJson } from './api';

/** One 1h trade the model picked, with its AI review (app/ai_review.py). Results are in bps and in rupees on ₹1,000. */
export interface Review {
  id: number;
  symbol: string;
  side: 'buy' | 'sell';
  close: number;
  decision_at: string;
  /** Replies are taken until then. */
  deadline: string;
  exit_at: string;
  state: 'open' | 'answered' | 'expired' | 'scored' | 'unpriced';
  /** NONE: no reply came in time, so no trade. */
  decision: 'TAKE' | 'WAIT' | 'NONE' | null;
  decided_by: string | null;
  model_net_bps: number | null;
  net_bps: number | null;
  model_inr: number | null;
  inr: number | null;
  chart: number;
  prompt?: string;
  received?: string[];
  /** Open reviews: each automatic reviewer's vote, and its attempt's state (running, received, failed, expired). */
  votes?: Record<string, 'TAKE' | 'WAIT'>;
  jobs?: Record<string, {state: string;detail: string;}>;
}

/** A past day replayed with the same method (python -m app.ai_review --replay DAY). */
export interface ReplaySummary {
  day: string;
  capital_inr: number;
  hours: number;
  model: {trades: number;right: number;end_inr: number;pnl_inr: number;};
  ai: {reviewed: number;take: number;right: number;end_inr: number;pnl_inr: number;} | null;
  recorded_at_the_time: {ai_reviews: number;ai_analyst_answers: number;};
  hindsight_best_inr: number;
  target_inr: number;
  dual?: {selected: number; claude_votes: number; codex_votes: number;
    trades: Record<'claude'|'codex'|'both',number>; end_inr: Record<'claude'|'codex'|'both',number>;};
}

export interface AiReviewView {
  /** The header's AI switch. */
  enabled: boolean;
  minutes: number;
  capital: number;
  sources: {key: string;label: string;}[];
  open: Review[];
  recent: Review[];
  summary: {reviews: number;taken: number;scored: number;model_net_bps: number | null;net_bps: number | null;};
  replay: ReplaySummary | null;
  providers?: {key: string;label: string;installed: boolean;status: string;detail: string;}[];
  comparisons?: {method: string;opportunities: number;priced: number;taken: number;mean_bps: number | null;}[];
}

export const fetchAiReview = (signal?: AbortSignal) => getJson<AiReviewView>('/ai-review', signal);
export const setAiSwitch = (on: boolean) => sendJson<AiReviewView>('POST', '/ai-review/switch', { on });
export const sendReview = (id: number, source: string, text: string) =>
sendJson<AiReviewView>('POST', '/ai-review/answer', { id, source, text });
