import { useCallback, useEffect, useMemo, useState } from 'react';
import { barSize, fetchLive, fetchLocalCandles, type LiveQuote } from '../utils/marketData';
import { generateCandles } from '../utils/prediction';
import type { Candle, FeedStatus, Instrument, MarketStatus } from '../types/market';

interface FeedState {
  candles: Candle[];
  forming: Candle | null;
  status: FeedStatus;
  error: string | null;
}

/** How often the chart asks for MetaTrader 5's live price, and how long it waits again while that is off. */
const LIVE_EVERY = 1_000;
const LIVE_RETRY = 15_000;

/**
 * Never displayed: keeps the candle arrays non-empty until the first real candles arrive.
 * The UI shows a loader (or an error) instead of anything built from these.
 */
function placeholder(instrument: Instrument, minutes: number): FeedState {
  const step = minutes * 60_000;
  return { candles: generateCandles(instrument, minutes, Math.floor(Date.now() / step) * step), forming: null, status: 'loading', error: null };
}

/**
 * The chart's bars: the stored ones, with MetaTrader 5's newest bars this second laid over them (the store refreshes
 * every 15 seconds, so the live bars may already be one ahead). The daily bar only follows the price: its day
 * starts 09:30 IST, not at the MT5 server's midnight.
 */
function withLive(state: FeedState, live: LiveQuote | null, step: number): { candles: Candle[]; forming: Candle | null } {
  const { candles, forming } = state;
  if (!live?.live || !forming || live.price === undefined || live.time === undefined) return { candles, forming };
  if (live.bars?.length) {
    const byTime = new Map([...candles, forming].map((c) => [c.time, c]));
    for (const bar of live.bars) if (bar.time >= candles[0].time) byTime.set(bar.time, bar);
    const merged = [...byTime.values()].sort((a, b) => a.time - b.time);
    return { candles: merged.slice(0, -1).slice(-candles.length), forming: merged[merged.length - 1] };
  }
  if (live.time < forming.time || live.time >= forming.time + step) return { candles, forming };
  const price = live.price;
  return { candles, forming: { ...forming, close: price, high: Math.max(forming.high, price), low: Math.min(forming.low, price) } };
}

/**
 * Live candles for ONE pair from the local backend: the stored ones every 15s while the market is open, and
 * MetaTrader 5's price every second (app/live.py). `candles` stays the stored ones alone, for the models (the
 * backend predicts only on a candle it has stored); `chartCandles` and `forming` carry the live price, for the chart.
 */
export function useLiveFeed(instrument: Instrument, minutes: number, status: MarketStatus) {
  const isOpen = status.open;
  const barMinutes = barSize(minutes);
  const step = barMinutes * 60_000;
  const [state, setState] = useState<FeedState>(() => placeholder(instrument, barMinutes));
  const [live, setLive] = useState<LiveQuote | null>(null);
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((a) => a + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    setState(placeholder(instrument, barMinutes));

    const load = async () => {
      try {
        const candles = await fetchLocalCandles(instrument.symbol, barMinutes, ctrl.signal);
        setState({
          // While open, the newest bar is still forming
          candles: isOpen ? candles.slice(0, -1) : candles.slice(-48),
          forming: isOpen ? candles[candles.length - 1] : null,
          status: 'live',
          error: null
        });
      } catch (err) {
        if (ctrl.signal.aborted) return;
        const message = err instanceof Error ? err.message : 'Could not load market data';
        // Keep showing the last real candles if a later refresh fails
        setState((prev) => prev.status === 'live' ? { ...prev, error: message } : { ...prev, status: 'error', error: message });
      }
    };

    load();
    const poll = isOpen ? setInterval(load, 15_000) : undefined;
    return () => {
      ctrl.abort();
      if (poll) clearInterval(poll);
    };
  }, [instrument, barMinutes, isOpen, attempt]);

  useEffect(() => {
    setLive(null);
    if (!isOpen) return;
    const ctrl = new AbortController();
    let busy = false;
    let nextAt = 0;
    const tick = () => {
      if (busy || Date.now() < nextAt) return;
      busy = true;
      fetchLive(instrument.symbol, barMinutes, ctrl.signal).
      then((q) => {
        setLive(q.live ? q : null);
        if (!q.live) nextAt = Date.now() + LIVE_RETRY;
      }).
      catch(() => {
        if (ctrl.signal.aborted) return;
        setLive(null);
        nextAt = Date.now() + LIVE_RETRY;
      }).
      finally(() => {busy = false;});
    };
    tick();
    const id = setInterval(tick, LIVE_EVERY);
    return () => {
      ctrl.abort();
      clearInterval(id);
    };
  }, [instrument, barMinutes, isOpen]);

  const shown = useMemo(() => withLive(state, live, step), [state, live, step]);
  const last = shown.candles[shown.candles.length - 1];
  return {
    ...state,
    chartCandles: shown.candles,
    forming: shown.forming,
    barMinutes,
    price: shown.forming?.close ?? last.close,
    closesAt: shown.forming ? shown.forming.time + step : null,
    retry
  };
}
