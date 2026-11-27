import { Link } from 'react-router-dom';

export function BrandMark({ className = '' }: { className?: string }) {
  return <svg viewBox="0 0 48 48" fill="none" className={className} aria-hidden="true">
    <rect width="48" height="48" rx="14" fill="currentColor" />
    <path d="M33 13.5a15 15 0 1 0 0 21" stroke="white" strokeWidth="2.8" strokeLinecap="round" />
    <path d="M19 20v11m7-17v15m7-9v11" stroke="white" strokeWidth="1.5" strokeLinecap="round" />
    <rect x="16.5" y="23" width="5" height="5" rx="1.1" fill="white" />
    <rect x="23.5" y="18" width="5" height="8" rx="1.1" fill="white" />
    <rect x="30.5" y="23" width="5" height="5" rx="1.1" fill="white" />
  </svg>;
}

export function Brand({ to = '/', compact = false }: { to?: string; compact?: boolean }) {
  return <Link to={to} aria-label="CandleCast home" className="brand">
    <BrandMark className="h-10 w-10 shrink-0 text-primary" />
    {!compact && <span>Candle<span className="font-normal">Cast</span><span className="brand-period">.</span></span>}
  </Link>;
}
