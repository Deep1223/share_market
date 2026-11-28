import { useEffect, useState } from 'react';
import { ActivityIcon, AlertTriangleIcon, ArrowDownRightIcon, ArrowLeftIcon, ArrowUpRightIcon, HistoryIcon, MinusIcon, RefreshCwIcon, StarIcon } from 'lucide-react';
import { AlertButton } from './AlertButton';
import { ChartPanel } from './ChartPanel';
import { Dialog } from './Dialog';
import { MinutesPicker } from './MinutesPicker';
import { PairTabs } from './PairTabs';
import { CallDetails, Calls, Factors } from './CallDetails';
import { StatusNotices } from './StatusNotices';
import { useMarket } from '../contexts/MarketContext';
import { usePreferences } from '../contexts/PreferencesContext';
import { useAlertWatcher } from '../hooks/useAlertWatcher';
import { usePrediction } from '../hooks/usePrediction';
import { BAR_SIZES, barSize } from '../utils/marketData';
import { timeframeLabel } from '../utils/format';
import type { HistoryEntry, Instrument, Market, ModelInfo } from '../types/market';

const card = 'rounded-[6px] border border-line bg-surface p-3';

/** Past calls scored so far: right ones and all of them (a candle whose close didn't move isn't scored). */
function callScore(history: HistoryEntry[]): { hits: number; scored: number } {
  const scored = history.filter((h) => h.hit !== null);
  return { hits: scored.filter((h) => h.hit).length, scored: scored.length };
}
const iconButton =
'flex h-10 w-10 shrink-0 items-center justify-center rounded-[6px] text-muted ring-1 ring-line transition-colors duration-150 hover:bg-raised hover:text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/60';

interface PredictionViewProps {
  market: Market;
  instrument: Instrument;
  instruments: Instrument[];
  minutes: number;
  model: ModelInfo;
  onMinutesChange: (minutes: number) => void;
  onSelect: (symbol: string) => void;
  onClear: () => void;
}

/**
 * Mounted only when a symbol is chosen — the model runs for this one instrument alone. On a desktop it is a
 * one-screen terminal (the `terminal-mode` class lets it fill the window): the pairs, the call and the timeframe on
 * one row and the chart across the rest. The call in full, the past calls and the indicators open in drawers.
 */
export function PredictionView({
  market,
  instrument,
  instruments,
  minutes,
  model,
  onMinutesChange,
  onSelect,
  onClear
}: PredictionViewProps) {
  const { status } = useMarket();
  const { watchlist, toggleWatch, pushRecent } = usePreferences();
  const data = usePrediction({ instrument, market, minutes, status });
  const watched = watchlist[market].includes(instrument.symbol);
  const [drawer, setDrawer] = useState<'call' | 'calls' | 'factors' | null>(null);
  const score = callScore(data.history);
  const up = data.prediction.direction === 'up';
  // Hybrid contract: a model answer is always shown as a directional lean. Trade styling, alerts and levels are
  // reserved for forecasts that clear the frozen validation/cost gate.
  const isTrade = data.prediction.state === 'call' && data.prediction.tradeEligible;
  const hasLean = data.prediction.state === 'wait' && data.prediction.forecastAvailable;
  const CallIcon = isTrade || hasLean ? up ? ArrowUpRightIcon : ArrowDownRightIcon : MinusIcon;
  const callLabel = isTrade ? `TRADE ${up ? 'UP' : 'DOWN'} ${data.prediction.probability}%` :
    hasLean ? `LEAN ${up ? 'UP' : 'DOWN'} ${data.prediction.probability}%` : 'NO FORECAST';
  const callHint = hasLean ? 'NO TRADE' : null;

  useEffect(() => pushRecent(market, instrument.symbol), [market, instrument.symbol, pushRecent]);
  // The backend serves 15m, 1h and daily bars — snap any other value so the picker matches what's shown.
  useEffect(() => {
    if (!BAR_SIZES.includes(minutes)) onMinutesChange(barSize(minutes));
  }, [minutes, onMinutesChange]);
  useAlertWatcher(market, instrument.symbol, data.prediction, data.barMinutes, status.open && !data.loading);
  useEffect(() => {
    document.documentElement.classList.add('terminal-mode');
    return () => document.documentElement.classList.remove('terminal-mode');
  }, []);

  return (
    <section className="flex flex-col gap-2 lg:min-h-0 lg:flex-1" aria-label={`${instrument.symbol} chart workspace`}>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={onClear} aria-label="Back to all symbols" title="All pairs" className={iconButton}>
          <ArrowLeftIcon className="h-4 w-4" aria-hidden="true" />
        </button>
        <PairTabs
          instruments={instruments}
          selected={instrument.symbol}
          selectedPrice={data.ready ? data.price : null}
          live={status.open}
          onSelect={onSelect} />

        <div className="ml-auto flex items-center gap-2">
          {data.ready &&
          <>
              <button
              type="button"
              onClick={() => setDrawer('call')}
              title={isTrade ? `Qualified trade call for the next ${timeframeLabel(data.barMinutes)}: details and levels` : data.prediction.reason}
              className={`flex h-10 items-center gap-1.5 rounded-[6px] px-3 text-[13px] font-semibold ring-1 transition-opacity duration-150 hover:opacity-80 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 ${
              !isTrade ? 'bg-raised text-muted ring-line' : up ? 'bg-up/10 text-up ring-up/30' : 'bg-down/10 text-down ring-down/30'} ${data.loading ? 'opacity-50' : ''}`}>

                <CallIcon className="h-4 w-4" strokeWidth={2.5} aria-hidden="true" />
                {callLabel}
                {callHint && <span className="text-[11px] font-normal tabular-nums">{callHint}</span>}
              </button>
              <button type="button" onClick={() => setDrawer('calls')} aria-label="Past calls" title="Past calls" className={`${iconButton} relative`}>
                <HistoryIcon className="h-4 w-4" aria-hidden="true" />
                {score.scored > 0 &&
              <span className="absolute -right-1 -top-1 rounded-full bg-accent px-1 text-[10px] font-semibold leading-4 text-canvas tabular-nums">{score.hits}/{score.scored}</span>
              }
              </button>
              <button type="button" onClick={() => setDrawer('factors')} aria-label="Indicators" title="What the indicators say" className={iconButton}>
                <ActivityIcon className="h-4 w-4" aria-hidden="true" />
              </button>
            </>
          }
          <MinutesPicker value={data.barMinutes} onChange={onMinutesChange} options={BAR_SIZES} />
          <button
            type="button"
            onClick={() => toggleWatch(market, instrument.symbol)}
            aria-pressed={watched}
            aria-label={watched ? `Remove ${instrument.symbol} from watchlist` : `Add ${instrument.symbol} to watchlist`}
            className={`${iconButton} ${watched ? 'text-accent' : ''}`}>

            <StarIcon className={`h-4 w-4 ${watched ? 'fill-accent' : ''}`} aria-hidden="true" />
          </button>
          <AlertButton market={market} symbol={instrument.symbol} />
        </div>
      </div>

      <h1 className="sr-only">{instrument.symbol} next-candle prediction</h1>

      {!data.ready ?
      data.feedStatus === 'error' ?
      <FeedError message={data.feedError} onRetry={data.retry} /> :
      <LoadingCards /> :

      <>
          <StatusNotices status={status} feedError={data.feedError} modelError={data.modelError} />

          <div className={`${card} flex h-[460px] min-w-0 flex-col lg:h-auto lg:min-h-0 lg:flex-1`}>
            <ChartPanel
            instrument={instrument}
            candles={data.candles}
            forming={data.forming}
            prediction={data.prediction}
            history={data.history}
            barMinutes={data.barMinutes}
            price={data.price}
            closesAt={data.closesAt}
            loading={data.loading} />

          </div>

          <Dialog drawer open={drawer === 'call'} onClose={() => setDrawer(null)} title={`${instrument.symbol} · next ${timeframeLabel(data.barMinutes)}`}>
            <div className="cc-drawer-body">
              <CallDetails
              prediction={data.prediction}
              price={data.price}
              decimals={instrument.decimals}
              model={model}
              modelSource={data.modelSource} />
            </div>
          </Dialog>
          <Dialog
          drawer
          open={drawer === 'calls'}
          onClose={() => setDrawer(null)}
          title="Past calls"
          description={score.scored ? `${score.hits} of ${score.scored} right on ${instrument.symbol} ${timeframeLabel(data.barMinutes)} candles` : undefined}>
            <div className="cc-drawer-body"><Calls history={data.history} minutes={data.barMinutes} /></div>
          </Dialog>
          <Dialog
          drawer
          open={drawer === 'factors'}
          onClose={() => setDrawer(null)}
          title="What the indicators say"
          description={data.modelSource === 'remote' ? 'Background only: the forecast comes from your model, which weighs these and more.' : 'Readings only: no model forecast, and these are not a probability.'}>
            <div className="cc-drawer-body"><Factors prediction={data.prediction} /></div>
          </Dialog>
        </>
      }
    </section>);

}

function LoadingCards() {
  return (
    <div className={`${card} h-[460px] lg:h-auto lg:min-h-0 lg:flex-1`} aria-busy="true" aria-label="Loading live data">
      <div className="h-7 w-48 animate-pulse rounded-[6px] bg-raised" />
      <div className="mt-3 h-[calc(100%-40px)] animate-pulse rounded-[6px] bg-raised/60" />
    </div>);

}

function FeedError({ message, onRetry }: {message: string | null;onRetry: () => void;}) {
  return (
    <div className={`${card} flex flex-col items-center px-6 py-14 text-center`} role="alert">
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-down/10 text-down">
        <AlertTriangleIcon className="h-6 w-6" aria-hidden="true" />
      </span>
      <h2 className="mt-4 text-lg font-semibold text-ink">Couldn't load live data</h2>
      <p className="mt-2 max-w-md text-sm leading-relaxed text-muted">
        {message ?? 'Unknown error'}. Make sure <span className="font-medium text-ink">start.bat</span> is running and the
        internet is on, then try again.
      </p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-6 flex items-center gap-2 rounded-[6px] bg-accent px-4 py-2 text-sm font-semibold text-canvas transition-opacity duration-150 hover:opacity-90 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/50">

        <RefreshCwIcon className="h-4 w-4" aria-hidden="true" />
        Retry
      </button>
    </div>);

}
