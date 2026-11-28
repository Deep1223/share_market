/** CandleCast predicts one market: the three forex pairs (XAUUSD, EURUSD, GBPUSD). */
export type Market = 'forex';
export type Direction = 'up' | 'down';
export type Confidence = 'High' | 'Medium' | 'Low';
export type FeedStatus = 'loading' | 'live' | 'error';
export type ModelSource = 'local' | 'remote';

export interface Instrument {
  symbol: string;
  name: string;
  price: number;
  changePct: number;
  volatility: number;
  decimals: number;
}

export interface Candle {
  /** Candle start time, epoch ms. */
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

/** One input the model weighed. impact: -1 (pushes DOWN) … +1 (pushes UP). */
export interface Factor {
  id: string;
  label: string;
  reading: string;
  impact: number;
  weight: number;
}

/**
 * call: a trade-qualified model forecast. wait: an UP/DOWN model lean that did not clear the frozen trade gate.
 * none: no model forecast is available, so only the separate indicator readings remain.
 */
export type CallState = 'call' | 'wait' | 'none';

export interface Prediction {
  source?: 'autopilot';
  candidateId?: string;
  state: CallState;
  /** True for a model UP/DOWN lean; false for local indicator readings or unavailable data. */
  forecastAvailable: boolean;
  /** True only when the model forecast clears the frozen validation and cost rules. */
  tradeEligible: boolean;
  /** Why the forecast is lean-only or unavailable. */
  reason?: string;
  /** The model's probability of UP in %, when it answered (calibrated when `calibrated`). */
  upPct?: number;
  calibrated?: boolean;
  /** prospective: issued on time and scored; late: issued well into the candle, shown but never scored. */
  timing?: 'prospective' | 'late';
  /** For drawing only: the leaning side. A % is a model probability only when state is call or wait. */
  direction: Direction;
  probability: number;
  expectedMovePct: number;
  confidence: Confidence;
  candle: Candle;
  stopLoss: number;
  riskReward: number;
  factors: Factor[];
}

export interface ModelInfo {
  name: string;
  accuracy: number;
  lookback: string;
}

/** What the model called for a candle that has already closed, vs what actually happened. */
export interface HistoryEntry {
  start: number;
  end: number;
  predicted: Direction;
  probability: number;
  /** flat: the close didn't change, so the call is neither right nor wrong. */
  actual: Direction | 'flat';
  /** Close-to-close change, %. */
  movePct: number;
  /** null unless status is scored. */
  hit: boolean | null;
  /** scored: issued on time; late: issued well into the candle; unverified: recorded before issue times were kept. */
  status: 'scored' | 'flat' | 'late' | 'unverified';
  calibrated?: boolean;
  /** The close before this candle, this candle's close, and its high and low. */
  prevClose: number;
  close: number;
  high: number;
  low: number;
  /** How far it went up (high) and down (low) from the close before, %. */
  highPct: number;
  lowPct: number;
}

export interface PriceAlert {
  id: string;
  market: Market;
  symbol: string;
  threshold: number;
  direction: Direction | 'any';
  lastFiredKey: string | null;
}


export interface MarketStatus {
  open: boolean;
  label: string;
  detail: string;
  /** When open: now. When closed: the moment the last session ended. */
  lastActive: number;
}
