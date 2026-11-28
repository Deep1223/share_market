import { CheckIcon, MinusIcon, XIcon } from 'lucide-react';
import { formatCandleTime, formatPct, formatPrice, timeframeLabel } from '../utils/format';
import type { HistoryEntry, ModelInfo, ModelSource, Prediction } from '../types/market';

/** One plain line on how much to trust this call. */
function readout(probability: number, dir: string): string {
  if (probability < 55) return `Coin flip: barely leans ${dir}. Treat it as low confidence.`;
  if (probability < 65) return `Leans ${dir}, not strongly. A hint, not a signal.`;
  return `Clear lean ${dir}. Still use the stop loss.`;
}

interface CallDetailsProps {
  prediction: Prediction;
  price: number;
  decimals: number;
  model: ModelInfo;
  modelSource: ModelSource;
}

/** No forecast: data is unavailable/excluded, so only the separate indicator readings remain. */
function ForecastUnavailable({ prediction, model }: {prediction: Prediction;model: ModelInfo;}) {
  return (
    <div className="space-y-4">
      <section aria-label="No forecast">
        <span className="rounded-[6px] bg-raised px-3 py-1 text-2xl font-bold text-muted">NO FORECAST</span>
        <p className="mt-3 text-sm leading-relaxed text-ink/90">{prediction.reason}</p>
        <p className="mt-1 text-xs text-muted">The indicator drawer remains available, but those readings are not a probability.</p>
      </section>
      <p className="border-t border-line pt-3 text-xs leading-relaxed text-muted">
        <span className="font-medium text-ink">{model.name}</span>: right <span className="font-medium tabular-nums text-ink">{model.accuracy}%</span> of
        the time in walk-forward testing (a coin flip is 50%) · {model.lookback}
      </p>
    </div>);
}

/** A model forecast that did not clear the trade gate: show its direction, but no alerts or trade levels. */
function LeanDetails({ prediction, model }: {prediction: Prediction;model: ModelInfo;}) {
  const up = prediction.direction === 'up';
  const upChance = prediction.upPct ?? (up ? prediction.probability : 100 - prediction.probability);
  return (
    <div className="space-y-4">
      <section aria-label="Model lean, no trade">
        <div className="flex items-center justify-between gap-3">
          <span className="rounded-[6px] bg-raised px-3 py-1 text-2xl font-bold text-ink">
            LEAN {up ? 'UP' : 'DOWN'}
          </span>
          <span className="rounded-[6px] border border-line bg-canvas px-2 py-1 text-xs font-semibold text-muted">NO TRADE</span>
        </div>
        <div className="mt-3 flex items-end justify-between gap-3">
          <p className="text-sm leading-relaxed text-ink/90">The model produced a direction for this bar, but it did not clear the validated trade gate.</p>
          <span className="shrink-0 text-xl font-semibold tabular-nums text-ink">{prediction.probability}%</span>
        </div>
        <div className="mt-3 flex h-1.5 gap-0.5 overflow-hidden rounded-full" aria-hidden="true">
          <div className="bg-up/60" style={{ width: `${upChance}%` }} />
          <div className="flex-1 bg-down/60" />
        </div>
        <div className="mt-1 flex justify-between text-xs tabular-nums text-muted">
          <span>Up {upChance.toFixed(1)}%</span>
          <span>Down {(100 - upChance).toFixed(1)}%</span>
        </div>
        <p className="mt-3 text-sm leading-relaxed text-ink/90">{prediction.reason}</p>
        <p className="mt-1 text-xs text-muted">
          {prediction.calibrated ? 'Calibrated model estimate.' : 'Raw, uncalibrated model output.'} Alerts, target and stop-loss levels stay disabled.
        </p>
      </section>
      <p className="border-t border-line pt-3 text-xs leading-relaxed text-muted">
        <span className="font-medium text-ink">{model.name}</span>: right <span className="font-medium tabular-nums text-ink">{model.accuracy}%</span> of
        the time in walk-forward testing · {model.lookback}
      </p>
    </div>);
}

/** The forecast drawer: every model answer has a lean; only a qualified trade gets levels. */
export function CallDetails({ prediction, price, decimals, model, modelSource }: CallDetailsProps) {
  if (prediction.state === 'wait' && prediction.forecastAvailable) {
    return <LeanDetails prediction={prediction} model={model} />;
  }
  if (prediction.state !== 'call' || !prediction.tradeEligible) {
    return <ForecastUnavailable prediction={prediction} model={model} />;
  }
  const up = prediction.direction === 'up';
  const upChance = up ? prediction.probability : 100 - prediction.probability;
  const pctFrom = (v: number) => formatPct((v - price) / price * 100);
  const rr = prediction.riskReward;
  const levels = [
  { label: 'Now', hint: 'live price', value: price, tone: 'text-ink', pct: null },
  { label: 'Target', hint: 'a typical move this way', value: prediction.candle.close, tone: up ? 'text-up' : 'text-down', pct: pctFrom(prediction.candle.close) },
  { label: 'Stop loss', hint: 'exit if wrong', value: prediction.stopLoss, tone: 'text-down', pct: pctFrom(prediction.stopLoss) }];


  return (
    <div className="space-y-4">
      <section aria-label="How sure">
        <div className="flex items-center justify-between">
          <span className={`rounded-[6px] px-3 py-1 text-2xl font-bold ${up ? 'bg-up/10 text-up' : 'bg-down/10 text-down'}`}>{up ? '↗ UP' : '↘ DOWN'}</span>
          <span className="text-right">
            <span className="block text-2xl font-semibold tabular-nums text-ink">{prediction.probability}%</span>
            <span className="text-xs text-muted">chance</span>
          </span>
        </div>
        <div className="mt-3 flex h-2 gap-0.5 overflow-hidden rounded-full" aria-hidden="true">
          <div className="bg-up" style={{ width: `${upChance}%` }} />
          <div className="flex-1 bg-down" />
        </div>
        <div className="mt-1 flex justify-between text-xs font-medium tabular-nums">
          <span className="text-up">Up {upChance}%</span>
          <span className="text-down">Down {100 - upChance}%</span>
        </div>
        <p className="mt-2 text-sm leading-relaxed text-ink/90">{readout(prediction.probability, up ? 'up' : 'down')}</p>
        <p className="mt-1 text-xs text-muted">
          {prediction.source === 'autopilot' ? 'From a forward-qualified Research Autopilot model.' : modelSource === 'remote' ? 'From your model.' : 'Your model didn\'t answer: from the indicators only.'}
          {prediction.timing === 'late' && ' Made well into this candle: shown, not counted in the track record.'}
        </p>
      </section>

      <section aria-labelledby="levels-title" className="border-t border-line pt-3">
        <h3 id="levels-title" className="text-sm font-semibold text-ink">Trade levels</h3>
        <p className="mt-0.5 text-xs text-muted">These illustrative levels use this pair's recent moves.</p>
        <dl className="mt-2 divide-y divide-line">
          {levels.map((l) =>
          <div key={l.label} className="flex items-center justify-between gap-3 py-2">
              <dt>
                <span className="block text-sm text-ink">{l.label}</span>
                <span className="block text-xs text-muted">{l.hint}</span>
              </dt>
              <dd className="text-right tabular-nums">
                <span className={`block text-sm font-semibold ${l.tone}`}>{formatPrice(l.value, decimals)}</span>
                {l.pct && <span className="block text-xs text-muted">{l.pct}</span>}
              </dd>
            </div>
          )}
        </dl>
        <p className={`mt-2 rounded-[6px] px-3 py-2 text-sm ${rr >= 1 ? 'bg-up/10 text-up' : 'bg-down/10 text-down'}`}>
          <span className="font-semibold tabular-nums">Reward : risk {rr.toFixed(2)}</span>
          <span className="block text-xs text-ink/80">
            {rr >= 1 ? 'The possible gain is bigger than the possible loss.' : 'The possible gain is smaller than the possible loss: usually a skip.'}
          </span>
        </p>
      </section>

      <p className="border-t border-line pt-3 text-xs leading-relaxed text-muted">
        {prediction.source === 'autopilot' ? <>Research Autopilot · model {prediction.candidateId?.slice(0, 8)}. Forward results are available on the Research page. The chart's past-call history tracks the original Chart Model.</> : <>
        <span className="font-medium text-ink">{model.name}</span>: right <span className="font-medium tabular-nums text-ink">{model.accuracy}%</span> of
        the time in walk-forward testing · {model.lookback}
        </>}
      </p>
    </div>);

}

const STATUS_NOTE: Record<HistoryEntry['status'], string> = {
  scored: 'scored',
  flat: 'no move',
  late: 'made late: not scored',
  unverified: 'issue time not recorded: not scored'
};

/** Each scored call: when, what the model said, what the candle did, right or wrong. */
export function Calls({ history, minutes }: {history: HistoryEntry[];minutes: number;}) {
  if (history.length === 0) {
    return <p className="py-3 text-sm leading-relaxed text-muted">No scored calls yet. Each call shows here once its {timeframeLabel(minutes)} candle closes.</p>;
  }
  const row = 'grid grid-cols-[76px_minmax(0,1fr)_minmax(0,1fr)_16px] items-center gap-2';
  return (
    <div className="text-sm">
    <div className={`${row} border-b border-line pb-2 text-xs font-medium text-muted`} aria-hidden="true">
      <span>Candle</span><span>Call</span><span>Move</span><span />
    </div>
    <ul className="divide-y divide-line">
      {history.map((h) =>
      <li key={h.start} className={`${row} py-2`}>
          <span className="tabular-nums text-muted">{formatCandleTime(h.start, minutes)}</span>
          <span className={h.predicted === 'up' ? 'text-up' : 'text-down'}>
            {h.predicted.toUpperCase()} <span className="text-xs tabular-nums text-muted">{h.probability}%</span>
          </span>
          <span className={`tabular-nums ${h.movePct > 0 ? 'text-up' : h.movePct < 0 ? 'text-down' : 'text-muted'}`}>
            {formatPct(h.movePct)}
            {h.status !== 'scored' && h.status !== 'flat' && <span className="block text-[11px] text-muted">{STATUS_NOTE[h.status]}</span>}
          </span>
          {h.hit === null ?
        <MinusIcon className="h-4 w-4 text-muted" aria-label={h.status === 'flat' ? 'no move' : STATUS_NOTE[h.status]} /> :
        h.hit ?
        <CheckIcon className="h-4 w-4 text-up" aria-label="right" /> :
        <XIcon className="h-4 w-4 text-down" aria-label="wrong" />}
        </li>
      )}
    </ul>
    </div>);

}

/** Each indicator's pull, strongest first. */
export function Factors({ prediction }: {prediction: Prediction;}) {
  const factors = [...prediction.factors].sort((a, b) => Math.abs(b.impact * b.weight) - Math.abs(a.impact * a.weight));
  return (
    <ul className="divide-y divide-line text-sm">
      {factors.map((f) => {
        const width = `${Math.min(50, Math.abs(f.impact) * 50)}%`;
        const effect = f.impact > 0 ? 'Pushes up' : f.impact < 0 ? 'Pulls down' : 'Neutral';
        return (
          <li key={f.id} className="grid grid-cols-[minmax(0,1fr)_72px_76px] items-center gap-3 py-2">
            <span className="min-w-0">
              <span className="block font-medium text-ink">{f.label}</span>
              <span className="block truncate text-xs text-muted" title={f.reading}>{f.reading}</span>
            </span>
            <span className="relative h-1.5 rounded-full bg-raised" aria-hidden="true">
              <span className="absolute left-1/2 top-[-3px] h-3 w-px bg-muted/50" />
              <span
                className={`absolute top-0 h-full rounded-full ${f.impact >= 0 ? 'bg-up' : 'bg-down'}`}
                style={f.impact >= 0 ? { left: '50%', width } : { right: '50%', width }} />
            </span>
            <span className={`text-right text-xs font-medium ${f.impact > 0 ? 'text-up' : f.impact < 0 ? 'text-down' : 'text-muted'}`}>{effect}</span>
          </li>);

      })}
    </ul>);

}
