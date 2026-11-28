import { useEffect, useRef, useState } from 'react';
import { CandleChart } from './CandleChart';
import { CandleCountdown } from './CandleCountdown';
import { useElementSize } from '../hooks/useElementSize';
import { formatPrice, timeframeLabel } from '../utils/format';
import type { Candle, HistoryEntry, Instrument, Prediction } from '../types/market';

interface ChartPanelProps {
  instrument: Instrument;
  candles: Candle[];
  forming: Candle | null;
  prediction: Prediction;
  history: HistoryEntry[];
  barMinutes: number;
  price: number;
  closesAt: number | null;
  loading: boolean;
}

export function ChartPanel({
  instrument,
  candles,
  forming,
  prediction,
  history,
  barMinutes,
  price,
  closesAt,
  loading
}: ChartPanelProps) {
  const [ref, size] = useElementSize<HTMLDivElement>();
  const tick = usePriceTick(price, `${instrument.symbol}-${barMinutes}`, !!forming && !loading);
  const isTrade = prediction.state === 'call' && prediction.tradeEligible;

  return (
    <div aria-label={`${instrument.symbol} chart`} className="flex h-full min-h-0 min-w-0 flex-col">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span
          className={`text-2xl font-semibold tracking-tight tabular-nums transition-colors duration-500 ${tick === 'up' ? 'text-up' : tick === 'down' ? 'text-down' : 'text-ink'}`}>
          {formatPrice(price, instrument.decimals)}
        </span>
        <LiveBadge live={!!forming} />
        <span className="hidden min-w-0 truncate text-xs text-muted md:inline">
          {instrument.name} · {timeframeLabel(barMinutes)} candles
        </span>
        {closesAt && <span className="ml-auto"><CandleCountdown closesAt={closesAt} /></span>}
      </div>

      <div ref={ref} className={`relative mt-2 min-h-[200px] flex-1 transition-opacity duration-200 ${loading ? 'opacity-30' : 'opacity-100'}`}>
        {size.width > 0 && size.height > 0 &&
        <CandleChart
          width={size.width}
          height={size.height}
          candles={candles}
          forming={forming}
          prediction={prediction}
          history={history}
          decimals={instrument.decimals}
          minutes={barMinutes} />

        }
      </div>

      <ul className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted">
        {isTrade ? <>
        <li className="flex items-center gap-1.5">
          <span className="h-3 w-2 rounded-[2px] border border-dashed border-accent" aria-hidden="true" />
          Predicted candle
        </li>
        <li className="flex items-center gap-1.5">
          <span className="w-3.5 border-t border-dashed border-down" aria-hidden="true" />
          Stop loss (SL)
        </li>
        <li className="flex items-center gap-1.5">
          <span className={`w-3.5 border-t border-dashed ${prediction.direction === 'up' ? 'border-up' : 'border-down'}`} aria-hidden="true" />
          Target (TP)
        </li>
        </> : <li>{prediction.forecastAvailable ?
          `Model lean ${prediction.direction.toUpperCase()} ${prediction.probability}% · not trade-qualified, no levels drawn` :
          'No model forecast: no levels drawn'}</li>}
        <li className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-up" aria-hidden="true" />
          Past call right
        </li>
        <li className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full border-[1.5px] border-down" aria-hidden="true" />
          Past call wrong
        </li>
        <li className="ml-auto hidden xl:block">Hover a candle for details</li>
      </ul>
    </div>);

}

/** 'up' or 'down' for a moment after the live price moves, so a change every second is visible; null otherwise. */
function usePriceTick(price: number, key: string, live: boolean): 'up' | 'down' | null {
  const last = useRef({ key, price });
  const [tick, setTick] = useState<{ dir: 'up' | 'down'; at: number } | null>(null);
  useEffect(() => {
    const prev = last.current;
    last.current = { key, price };
    if (!live || prev.key !== key || prev.price === price) return;
    setTick({ dir: price > prev.price ? 'up' : 'down', at: Date.now() });
  }, [price, key, live]);
  useEffect(() => {
    if (!tick) return;
    const id = setTimeout(() => setTick(null), 600);
    return () => clearTimeout(id);
  }, [tick]);
  return tick?.dir ?? null;
}

function LiveBadge({ live }: {live: boolean;}) {
  return (
    <span className={`flex items-center gap-1.5 rounded-[6px] px-2 py-0.5 text-xs font-medium ${live ? 'bg-up/10 text-up' : 'bg-raised text-muted'}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${live ? 'animate-pulse bg-up' : 'bg-muted'}`} aria-hidden="true" />
      {live ? 'Live' : 'Last session'}
    </span>);

}
