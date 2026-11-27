import { useEffect, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { PickerHero } from '../components/PickerHero';
import { PredictionView } from '../components/PredictionView';
import { ChartModelCalls } from '../components/ChartModelCalls';
import { useMarket } from '../contexts/MarketContext';
import { INSTRUMENTS } from '../data/instruments';
import { modelInfo } from '../data/models';
import { useLocalModelInfo } from '../hooks/useLocalModelInfo';
import { useLocalQuotes } from '../hooks/useLocalQuotes';

export function Predict() {
  const { market, selected, select, clear, minutes, setMinutes } = useMarket();
  const [params, setParams] = useSearchParams();
  const requested = params.get('symbol');
  useEffect(() => {
    if (requested && INSTRUMENTS.some(item => item.symbol === requested)) select(requested);
  }, [requested, select]);
  const choose = (symbol: string) => {
    if (!INSTRUMENTS.some(item => item.symbol === symbol)) return;
    select(symbol); setParams({ symbol }, { replace: true });
  };
  const clearSelection = () => { clear(); setParams({}, { replace: true }); };
  const localModel = useLocalModelInfo(minutes, market);
  const instruments = INSTRUMENTS;
  const instrument = instruments.find((i) => i.symbol === selected);
  const quotes = useLocalQuotes(!instrument);

  // Picker only: live prices from the DB. The prediction view keeps stable instrument
  // objects so the live feed doesn't reset on every quotes poll.
  const pickerInstruments = useMemo(
    () => quotes.data ?
    instruments.map((i) => quotes.data?.[i.symbol] ? { ...i, price: quotes.data[i.symbol].price, changePct: quotes.data[i.symbol].changePct } : i) :
    instruments,
    [instruments, quotes.data]
  );

  if (!instrument) {
    return (
      <>
        <PickerHero
          instruments={pickerInstruments}
          quotes={quotes.data}
          quotesError={quotes.error}
          onSelect={choose} />

        <ChartModelCalls market={market} onSelect={choose} />
      </>);

  }

  return (
    <PredictionView
      market={market}
      instrument={instrument}
      instruments={instruments}
      minutes={minutes}
      model={localModel ?? modelInfo}
      onMinutesChange={setMinutes}
      onSelect={choose}
      onClear={clearSelection} />);

}
