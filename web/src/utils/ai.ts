import { getJson, sendJson } from './api';

/** One AI chat's pasted answer for the day: a call per pair. */
interface PastedAnswer {
  source: string;
  label: string;
  at: string;
  calls: {symbol: string;prob_up: number;confidence?: string;reasons?: string[];risks?: string[];lessons?: {id: number;title: string;}[];}[];
}

/** The AI Analyst page (app/ai_analyst.py): the prompt to copy and the answers pasted back. */
export interface AIView {
  ready: boolean;
  /** Why there is no prompt yet. */
  why: string | null;
  as_of: string | null;
  /** The day the calls are for. */
  day: string | null;
  prompt: string | null;
  /** Whether answers are taken now (until `deadline`, 11:00 IST on the day). */
  accepting: boolean;
  deadline: string | null;
  opens_at: string;
  closes_at: string;
  answers: PastedAnswer[];
  /** The AI Analyst's call: the average of the answers. */
  combined: {symbol: string;prob_up: number;}[];
  sources: {key: string;label: string;}[];
  trusted: {first: boolean;why: string;};
  records: Record<string, {calls: number;right_pct: number | null;}>;
  /** The sources that answer by themselves through agy (app/ai_auto.py), and how far each got today. */
  auto: {source: string;label: string;state: 'done' | 'running' | 'failed' | 'waiting' | 'off' | 'missing';detail: string;}[];
}

export const fetchAI = (signal?: AbortSignal) => getJson<AIView>('/ai', signal);
export const sendAnswer = (source: string, text: string) => sendJson<AIView>('POST', '/ai/answer', { source, text });
