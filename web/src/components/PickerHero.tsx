import { CandlestickChartIcon } from 'lucide-react';
import { PageTitle } from './Bits';
import { MarketWatch } from './MarketWatch';
import type { Quote } from '../utils/marketData';
import type { Instrument } from '../types/market';

interface PickerHeroProps {
  instruments: Instrument[];
  /** Live prices from the local backend; null until the first load. */
  quotes: Record<string, Quote> | null;
  quotesError: string | null;
  onSelect: (symbol: string) => void;
}

/** The Chart page before a pair is picked: a short title and the three pairs straight away, no search needed. */
export function PickerHero({ instruments, quotes, quotesError, onSelect }: PickerHeroProps) {
  return (
    <div className="flex w-full flex-col gap-6">
      <PageTitle icon={CandlestickChartIcon} title="Chart workspace">
        Pick a pair to open its chart and see whether the next candle is more likely to close{' '}
        <span className="font-medium text-up">up</span> or <span className="font-medium text-down">down</span>.
      </PageTitle>
      <MarketWatch instruments={instruments} quotes={quotes} error={quotesError} onSelect={onSelect} />
    </div>);

}
