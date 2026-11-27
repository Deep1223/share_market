import { useId } from 'react';
import { ChartNoAxesCombinedIcon, ShieldCheckIcon } from 'lucide-react';

/** Illustration only: never presented as a live quote or an actual prediction. */
export function ProductPreview({ compact = false, animated = false }: { compact?: boolean; animated?: boolean }) {
  const scanId = useId();
  const candles = Array.from({ length: 38 }, (_, i) => {
    const close = 136 - i * 2.1 + Math.sin(i * .64) * 17;
    const open = close + Math.sin(i * 1.91 + 1) * 15;
    return { x: 12 + i * 11.5, close, open, up: close < open, wick: 5 + (i % 5) * 2 };
  });
  return <div className={'product-preview' + (animated ? ' product-preview-animated' : '')} aria-label="Illustrative preview of the CandleCast chart workspace">
    <div className="product-preview-top"><span className="preview-traffic" aria-hidden="true"><i /><i /><i /></span><ChartNoAxesCombinedIcon size={13} /><b>CandleCast workspace</b><span className="preview-badge">Illustrative preview</span></div>
    <div className="product-preview-body">
      <div className="preview-instrument"><div><h3>XAU / USD</h3><p>Gold · Chart Model</p></div><div className="preview-timeframes"><span>15m</span><span className="chosen">1h</span><span>1D</span></div></div>
      <svg className="preview-chart" viewBox="0 0 480 220" role="img" aria-label="Illustrative candlestick chart, not market data">
        {animated && <defs><linearGradient id={scanId}><stop stopColor="#aaa0fa" stopOpacity="0" /><stop offset="1" stopColor="#aaa0fa" stopOpacity=".15" /></linearGradient></defs>}
        {[28, 70, 112, 154, 196].map(y => <line key={y} x1="0" x2="480" y1={y} y2={y} stroke="#2d3650" strokeDasharray="2 5" />)}
        {[60, 180, 300, 420].map(x => <line key={x} x1={x} x2={x} y1="10" y2="198" stroke="#252f46" />)}
        {candles.map((c, i) => <g key={i} className="preview-candle" style={animated ? { animationDelay: `${.15 + i * .028}s` } : undefined} fill={c.up ? '#76ceb4' : '#c7849a'} stroke={c.up ? '#76ceb4' : '#c7849a'}>
          <line x1={c.x} x2={c.x} y1={Math.min(c.close, c.open) - c.wick} y2={Math.max(c.close, c.open) + c.wick} strokeWidth="1" />
          <rect x={c.x - 3} y={Math.min(c.close, c.open)} width="6" height={Math.max(3, Math.abs(c.close - c.open))} rx="1" stroke="none" />
          <rect x={c.x - 3} y={193 - 4 - (i * 7 % 15)} width="6" height={4 + (i * 7 % 15)} opacity=".2" stroke="none" />
        </g>)}
        <path className="preview-average" pathLength="1" d="M15 145C90 148 118 100 173 116S250 107 305 83S385 84 448 58" fill="none" stroke="#aaa0fa" strokeWidth="1.5" opacity=".6" />
        {animated && <g className="preview-scan" aria-hidden="true"><rect x="-80" y="10" width="80" height="188" fill={`url(#${scanId})`} /><line x1="0" x2="0" y1="10" y2="198" stroke="#bcb3ff" strokeOpacity=".55" /></g>}
        <text x="10" y="215" fill="#9ca9c2" fontSize="10">09:00</text><text x="147" y="215" fill="#9ca9c2" fontSize="10">12:00</text><text x="288" y="215" fill="#9ca9c2" fontSize="10">15:00</text><text x="421" y="215" fill="#9ca9c2" fontSize="10">18:00</text>
      </svg>
      {!compact && <div className="preview-models"><div><small>Chart Model</small><b>Candle analysis</b></div><div><small>Pair Moves</small><b>Shared context</b></div><div className="sample-final"><small>Final Prediction</small><b>One clear view</b></div></div>}
      <p className="preview-note"><ShieldCheckIcon size={12} /> Paper trading first. Review every outcome.</p>
    </div>
  </div>;
}
