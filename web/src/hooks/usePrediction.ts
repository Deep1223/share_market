import { useEffect, useMemo, useRef, useState } from 'react';
import { useLiveFeed } from './useLiveFeed';
import { fetchLocalHistory, fetchRemotePrediction, LOCAL_API, type RemotePrediction } from '../utils/marketData';
import { predictNext, withRemote } from '../utils/prediction';
import type { HistoryEntry, Instrument, Market, MarketStatus, ModelSource, Prediction } from '../types/market';

interface UsePredictionArgs {
  instrument: Instrument;
  market: Market;
  minutes: number;
  status: MarketStatus;
}

/** Runs your model for ONE instrument only, re-running each time a candle closes. */
export function usePrediction({ instrument, market, minutes, status }: UsePredictionArgs) {
  const feed = useLiveFeed(instrument, minutes, status);
  const { candles, barMinutes } = feed;
  const ready = feed.status === 'live';
  const lastTime = candles[candles.length - 1].time;

  // Indicator readings for the "what the indicators say" panel and trade levels
  const indicators = useMemo(() => predictNext(instrument, barMinutes, candles), [instrument, barMinutes, candles]);

  // The model's answer is kept with the pair and bar size it was asked for: every pair shares candle times, so a
  // key of the candle time alone once showed the previous pair's call on the next one until the new answer came.
  const [remote, setRemote] = useState<(RemotePrediction & {symbol: string; minutes: number;}) | null>(null);
  const [modelError, setModelError] = useState<string | null>(null);
  const candlesRef = useRef(candles);
  candlesRef.current = candles;
  const [clock, setClock] = useState(() => Date.now());

  useEffect(() => {
    setRemote(null);  // a different pair or bar size: never show the previous one's call meanwhile
  }, [instrument.symbol, barMinutes]);

  useEffect(() => {
    if (!ready) return;
    const ctrl = new AbortController();
    let pending = false;
    const symbol = instrument.symbol;
    const refresh = () => {
      if (pending || ctrl.signal.aborted) return;
      pending = true;
      fetchRemotePrediction(`${LOCAL_API}/predict`, { symbol, market, minutes: barMinutes, candles: candlesRef.current }, ctrl.signal).
      then((r) => {
        setRemote({ ...r, symbol, minutes: barMinutes });
        setModelError(null);
        setClock(Date.now());
      }).
      catch((err: unknown) => {
        if (ctrl.signal.aborted) return;
        setRemote(null);
        setModelError(err instanceof Error ? err.message : 'Model request failed');
      }).finally(() => { pending = false; });
    };
    refresh();
    // The server makes the call once the closed candle is stored; ask again every 15 seconds until then.
    const timer = setInterval(() => { setClock(Date.now()); refresh(); }, 15_000);
    return () => { clearInterval(timer); ctrl.abort(); };
  }, [ready, instrument.symbol, market, barMinutes, lastTime]);

  // A call is shown only for the pair and bar size it was made for, and only until its target candle is final.
  const useRemote = remote !== null && remote.symbol === instrument.symbol && remote.minutes === barMinutes &&
  (remote.targetEnd === undefined || clock < remote.targetEnd);
  const prediction = useMemo<Prediction>(
    () => useRemote && remote ? withRemote(indicators, remote) : indicators,
    [useRemote, remote, indicators]
  );
  const modelSource: ModelSource = useRemote && prediction.state !== 'none' ? 'remote' : 'local';

  // Past calls are your model's saved predictions, scored by the DB — refetch whenever a new one lands
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  useEffect(() => {
    if (!ready) return;
    const ctrl = new AbortController();
    fetchLocalHistory(instrument.symbol, barMinutes, ctrl.signal).then(setHistory).catch(() => undefined);
    return () => ctrl.abort();
  }, [ready, instrument.symbol, barMinutes, lastTime, remote?.targetTs]);

  const [flash, setFlash] = useState(true);
  useEffect(() => {
    setFlash(true);
    const timer = setTimeout(() => setFlash(false), 250);
    return () => clearTimeout(timer);
  }, [instrument.symbol, minutes]);

  return {
    candles: feed.chartCandles, // the chart's: the stored candles with the live price laid over; the models use the stored ones
    forming: feed.forming,
    price: feed.price,
    closesAt: feed.closesAt,
    barMinutes,
    ready,
    feedStatus: feed.status,
    feedError: feed.error,
    retry: feed.retry,
    prediction,
    modelSource,
    modelError,
    history,
    loading: flash || !ready
  };
}
