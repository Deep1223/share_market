import { getJson, sendJson } from './api';
import { assertFocusSymbol } from '../data/instruments';

export interface BrokerStatus {
  connected: boolean;
  configured: boolean;
  host: string | null;
  /** The API key's last four characters, for recognising it. */
  key_hint: string | null;
  broker: string | null;
  /** OpenAlgo's mode: analyze simulates every order with the broker's prices; live sends it to the exchange. */
  mode: 'analyze' | 'live' | null;
  error: string | null;
}

export interface BrokerSettings {
  auto: boolean;
  lots: number;
  live_ok: boolean;
  roll_days: number;
  capital: number;
}

export interface Contract {
  pair: string;
  base: string;
  symbol: string;
  exchange: 'CDS' | 'MCX';
  expiry: string;
  lotsize: number;
  open?: boolean;
  hours?: string;
}

interface BrokerOrder {
  id: number;
  at: string;
  mode: string;
  pair: string;
  symbol: string | null;
  exchange: string | null;
  side: string | null;
  quantity: number | null;
  reason: string;
  status: 'sent' | 'failed';
  orderid: string | null;
  message: string | null;
}

export interface BrokerView {
  settings: BrokerSettings;
  status: BrokerStatus;
  contracts: Contract[];
  funds: Record<string, string> | null;
  positions: {symbol: string;exchange: string;product: string;quantity: string;average_price: string;ltp: string;pnl: string;}[];
  errors: string[];
  trust_passed: boolean;
  today: {day: string;acted: boolean;stopped: string | null;} | null;
  orders: BrokerOrder[];
}

export interface BrokerTest {
  status: BrokerStatus;
  contracts: Contract[];
  errors: string[];
}

export const fetchBroker = (signal?: AbortSignal) => getJson<BrokerView>('/broker', signal);
export const connectBroker = (host: string, apikey: string) => sendJson<BrokerTest>('POST', '/broker/connect', { host, apikey });
export const testBroker = () => sendJson<BrokerTest>('POST', '/broker/test');
export const disconnectBroker = () => sendJson<BrokerView>('POST', '/broker/disconnect');
export const saveBrokerSettings = (change: Partial<BrokerSettings> & {confirm?: string;}) =>
sendJson<BrokerView>('POST', '/broker/settings', change);
export const brokerOrder = (pair: string, side: 'buy' | 'sell', lots: number) => {
  assertFocusSymbol(pair);
  return sendJson<BrokerView>('POST', '/broker/order', { pair, side, lots });
};
export const brokerClose = (pair: string) => {
  assertFocusSymbol(pair);
  return sendJson<BrokerView>('POST', '/broker/close', { pair });
};
