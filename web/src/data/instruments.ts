import type { Instrument } from '../types/market';

export const FOCUS = ['XAUUSD', 'EURUSD', 'GBPUSD'] as const;
export type FocusSymbol = typeof FOCUS[number];
const FOCUS_SET = new Set<string>(FOCUS);

/** The three pairs CandleCast predicts (app/config.py FOREX). Prices are replaced by the live ones from the
 *  backend, which reads them from MetaTrader 5: XAUUSD is spot gold. */
export const INSTRUMENTS: Instrument[] = [
{ symbol: 'XAUUSD', name: 'Gold / US Dollar (per ounce)', price: 4000, changePct: 0, volatility: 0.0015, decimals: 2 },
{ symbol: 'EURUSD', name: 'Euro / US Dollar', price: 1.16, changePct: 0, volatility: 0.0005, decimals: 5 },
{ symbol: 'GBPUSD', name: 'British Pound / US Dollar', price: 1.33, changePct: 0, volatility: 0.0005, decimals: 5 }];

export const isFocusSymbol = (symbol: string): symbol is FocusSymbol => FOCUS_SET.has(symbol);
export function assertFocusSymbol(symbol: string): asserts symbol is FocusSymbol {
  if (!isFocusSymbol(symbol)) throw new Error(`${symbol} is blocked: CandleCast supports only ${FOCUS.join(', ')}`);
}
