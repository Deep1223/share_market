import { getJson } from './api';

/** The top bar's and the dashboard's view of the desk (app/overview.py desk). */
export interface Desk {
  now: string;
  weekday: boolean;
  paper: {equity: number;today: number;open: number;auto: boolean;kill: boolean;start: number;};
  trust_passed: boolean;
  broker: {configured: boolean;connected: boolean;mode: 'analyze' | 'live' | null;broker: string | null;};
  ai: {ready: boolean;as_of: string | null;answered: number;accepting: boolean;deadline: string | null;for_today: boolean;};
  markets: {NSE: boolean;MCX: boolean;};
  schedule: {at: string;label: string;done: boolean;due: boolean;}[];
}

export const fetchDesk = (signal?: AbortSignal) => getJson<Desk>('/desk', signal);
