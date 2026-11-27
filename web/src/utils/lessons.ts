import { getJson } from './api';

/** A lesson from the lessons database: the ones an AI answer cites open from the Final Prediction page. */
export interface Lesson {
  id: number;
  title: string;
  depth: number;
  learned_at: string;
  level: string | null;
  body: string;
  sources: {url: string;title: string;}[];
  qa: {question: string;answer: string;difficulty: string | null;}[];
  subtopics: {id: number;title: string;status: string;}[];
}

export const fetchLesson = (id: number, signal?: AbortSignal) => getJson<Lesson>(`/lessons/${id}`, signal);

/** A time from the backend: SQLite's datetime('now') (UTC, no zone) or ISO 8601 with its zone. */
export function formatWhen(when: string): string {
  const iso = when.replace(' ', 'T');
  const d = new Date(/(Z|[+-]\d\d:\d\d)$/.test(iso) ? iso : `${iso}Z`);
  return d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}
