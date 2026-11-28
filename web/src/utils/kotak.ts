import { getJson, sendJson } from './api';

export interface KotakContract { base: string; symbol: string; token: string; expiry: string; trading_symbol?: string; lot?: number }
export interface KotakView {
  configured: boolean;
  /** False when the saved file exists but this Windows user cannot decrypt it. */
  readable: boolean;
  environment_ready: boolean;
  mobile_hint: string | null;
  ucc: string | null;
  feed: { state: string; error?: string; mode?: string; contracts?: KotakContract[]; last_data_at?: number; updated_at?: number };
}
export interface KotakIn { consumer_key: string; mobile_number: string; ucc: string; mpin: string; totp_secret: string }
export interface KotakTest { ok: boolean; contracts?: KotakContract[]; error?: string }

export const fetchKotak = (signal?: AbortSignal) => getJson<KotakView>('/kotak', signal);
export const saveKotak = (body: KotakIn) => sendJson<KotakView>('POST', '/kotak', body);
export const testKotak = () => sendJson<KotakTest>('POST', '/kotak/test');
export const forgetKotak = () => sendJson<KotakView>('POST', '/kotak/forget');
