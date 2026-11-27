import { useEffect, useRef, useState } from 'react';
import { ChevronLeftIcon, ChevronRightIcon, DatabaseIcon, DownloadIcon, HardDriveIcon, RefreshCwIcon } from 'lucide-react';
import { Dialog } from '../components/Dialog';
import { usePoll } from '../hooks/usePoll';
import { getJson } from '../utils/api';
import './prediction-data.css';

type Dataset = { id: string; name: string; kind: string; interval: string | null; records: number; bson_bytes: number; first_ms: number | null; last_ms: number | null };
type Archive = { ready: boolean; path: string; records: number; historical_records: number; duplicate_file_rows: number;
  local_bytes: number; saved_files: number; datasets: Dataset[]; counts: { interval: string; status: string; records: number }[];
  last_sync: { at: number; complete: boolean; errors: string[] } | null;
  capacity: { average_document_bytes: number; bson_bytes: number; records_low: number; records_high: number;
    current_low_bytes: number; current_high_bytes: number; budget_bytes: number; reserve_pct: number;
    index_low_bytes: number; index_high_bytes: number; scope: string } };
type Row = { id: string; dataset: string; symbol: string; interval: string; decision_ms: number | null; target_ms: number | null;
  probability: number | null; outcome: number | null; status: string; hit: boolean | null; raw: Record<string, unknown> };
type Page = { total: number; rows: Row[] };
const count = (n: number) => n.toLocaleString('en-IN');
const mb = (n: number) => `${(n / 1_000_000).toFixed(1)} MB`;
const when = (n: number | null) => n == null ? 'Not recorded' : new Date(n).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short' });
const statusLabel = (s: string) => ({ historical: 'Historical test', scored: 'Scored', recorded_score: 'Legacy daily score', pending: 'Awaiting outcome', late: 'Late / not scored', unverified: 'Timing unverified', flat: 'Flat / no direction', missing_outcome: 'Missing outcome' }[s] || s.replace(/_/g, ' '));

export function PredictionData() {
  const [dataset, setDataset] = useState('');
  const [interval, setInterval] = useState('');
  const [symbol, setSymbol] = useState('');
  const [offset, setOffset] = useState(0);
  const [limit, setLimit] = useState(12);
  const [version, setVersion] = useState(0);
  const [page, setPage] = useState<Page | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [detail, setDetail] = useState<Row | null>(null);
  const [storage, setStorage] = useState(false);
  const [jump, setJump] = useState('1');
  const grid = useRef<HTMLDivElement>(null);
  const { data, error } = usePoll(signal => getJson<Archive>('/prediction-data', signal), 30_000);
  useEffect(() => {
    document.documentElement.classList.add('prediction-data-mode');
    const node = grid.current;
    const resize = () => { if (node) { const n = Math.max(1, Math.min(100, Math.floor((node.clientHeight - 31) / 28))); setLimit(n); setOffset(old => Math.floor(old / n) * n); } };
    const observer = new ResizeObserver(resize);
    if (node) observer.observe(node);
    resize();
    return () => { observer.disconnect(); document.documentElement.classList.remove('prediction-data-mode'); };
  }, []);
  const params = new URLSearchParams();
  if (dataset) params.set('dataset', dataset);
  if (interval) params.set('interval', interval);
  if (symbol) params.set('symbol', symbol);
  const filter = params.toString();
  // Keep the viewed page stable during background archival. Refresh rows explicitly.
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setPageError(null); setDetail(null);
    getJson<Page>(`/prediction-data/records?${filter}&offset=${offset}&limit=${limit}`, controller.signal)
      .then(value => { if (!controller.signal.aborted) setPage(value); })
      .catch(e => { if (!controller.signal.aborted) setPageError(e instanceof Error ? e.message : 'Unable to load records'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [filter, offset, limit, version]);
  useEffect(() => setJump(String(Math.floor(offset / limit) + 1)), [offset, limit]);
  const names = new Map(data?.datasets?.map(d => [d.id, d.name]));
  const select = (setter: (v: string) => void, value: string) => { setter(value); setOffset(0); };
  const totalPages = Math.max(1, Math.ceil((page?.total || 0) / limit));
  const live = data?.datasets?.find(d => d.kind === 'forward')?.records || 0;
  const message = pageError || error || (data?.last_sync?.errors.length ? 'Some sources could not be imported. See Storage.' : null);
  return <div className="prediction-browser">
    <header className="pb-heading"><div><DatabaseIcon size={17} /><h1>Prediction Data</h1><span className="pb-local">LOCAL</span></div><div className="pb-actions"><button onClick={() => { setVersion(v => v + 1); }} disabled={loading} title="Refresh results" aria-label="Refresh results"><RefreshCwIcon size={14} /><span>Refresh</span></button><button aria-label="Archive storage details" onClick={() => setStorage(true)}><HardDriveIcon size={14} /><span>Storage</span></button><a href={`/api/prediction-data/export?${filter}`} title="Download all matching records as JSON Lines gzip" aria-label="Export matching records"><DownloadIcon size={14} /><span>Export</span></a></div></header>
    <div className="pb-stats"><span><b>{data?.ready ? count(data.records) : '--'}</b> records</span><span><b>{data?.ready ? count(data.historical_records) : '--'}</b> historical</span><span><b>{count(live)}</b> live / shadow</span><span><b>{data?.ready ? mb(data.local_bytes) : '--'}</b> on disk</span><span className="pb-sync">Synced {when(data?.last_sync?.at || null)} IST</span></div>
    <div className="pb-filters">
      <label className="pb-source">Source<select aria-label="Source / experiment" value={dataset} onChange={e => select(setDataset, e.target.value)}><option value="">All sources</option>{data?.datasets?.map(d => <option key={d.id} value={d.id}>{d.name} ({count(d.records)})</option>)}</select></label>
      <label>Timeframe<select aria-label="Timeframe" value={interval} onChange={e => select(setInterval, e.target.value)}><option value="">All</option><option value="15m">15m</option><option value="1h">1h</option><option value="1d">1d</option></select></label>
      <label>Symbol<select aria-label="Instrument" value={symbol} onChange={e => select(setSymbol, e.target.value)}><option value="">All symbols</option>{['XAUUSD', 'EURUSD', 'GBPUSD'].map(s => <option key={s}>{s}</option>)}</select></label>
      <span className="pb-filter-count">{page ? count(page.total) : '--'} matching</span>
    </div>
    {message && <p className="pb-error" role="alert">{message}</p>}
    <div className="pb-grid" ref={grid} aria-busy={loading}>
      <table><colgroup><col className="pb-col-number"/><col className="pb-col-time"/><col className="pb-col-symbol"/><col className="pb-col-tf"/><col className="pb-col-number-value"/><col className="pb-col-number-value"/><col className="pb-col-status"/><col className="pb-col-result"/><col/><col className="pb-col-open"/></colgroup>
        <thead><tr>{['#', 'decision_at / IST', 'symbol', 'tf', 'prob_up', 'return_%', 'status', 'result', 'source / model', ''].map((h,i) => <th key={i}>{h}</th>)}</tr></thead>
        <tbody>{!loading && !pageError && page?.rows.map((row,i) => <tr key={row.id} className={detail?.id === row.id ? 'pb-selected' : ''} onDoubleClick={() => setDetail(row)}>
          <td className="pb-row-number">{count(offset+i+1)}</td><td title={when(row.decision_ms)}>{row.decision_ms == null ? 'NULL' : new Date(row.decision_ms).toLocaleString('sv-SE', { timeZone: 'Asia/Kolkata', hour12: false })}</td><td>{row.symbol}</td><td>{row.interval}</td><td className="pb-numeric">{row.probability == null ? 'NULL' : row.probability.toFixed(4)}</td><td className={`pb-numeric ${row.outcome == null || row.outcome === 0 ? '' : row.outcome > 0 ? 'text-up' : 'text-down'}`}>{row.outcome == null ? 'NULL' : `${row.outcome > 0 ? '+' : ''}${(row.outcome*100).toFixed(3)}`}</td><td title={statusLabel(row.status)}><span className="pb-status">{row.status}</span></td><td className={row.hit == null ? 'text-muted' : row.hit ? 'text-up' : 'text-down'}>{row.hit == null ? '--' : row.hit ? 'MATCH' : 'MISS'}</td><td title={names.get(row.dataset)}>{names.get(row.dataset) || row.dataset}</td><td><button className="pb-open" onClick={() => setDetail(row)} aria-label={`Details for ${row.symbol} record ${offset+i+1}`}>View</button></td>
        </tr>)}</tbody>
      </table>
      {(loading || !page?.rows.length || pageError) && <div className="pb-empty" role="status">{loading ? 'Loading records...' : pageError ? 'Could not load this page. Refresh to retry.' : 'No predictions match these filters.'}</div>}
    </div>
    <footer className="pb-pagination"><span>{loading ? 'Loading...' : `${page?.total ? count(offset+1) : 0} - ${count(Math.min(offset+limit,page?.total || 0))} of ${count(page?.total || 0)}`}<small>{limit} rows / screen</small></span><form onSubmit={e => { e.preventDefault(); const n = Number(jump); if(Number.isInteger(n) && n>=1 && n<=totalPages) setOffset((n-1)*limit); }}><button type="button" disabled={loading || offset===0} onClick={() => setOffset(0)} aria-label="First page">First</button><button type="button" disabled={loading || offset===0} onClick={() => setOffset(n=>Math.max(0,n-limit))} aria-label="Previous page"><ChevronLeftIcon size={14}/></button><label>Page <input aria-label="Page number" type="number" min={1} max={totalPages} value={jump} onChange={e=>setJump(e.target.value)}/></label><span>/ {count(totalPages)}</span><button type="submit" disabled={loading}>Go</button><button type="button" disabled={loading || !page || offset+limit>=page.total} onClick={() => setOffset(n=>n+limit)} aria-label="Next page"><ChevronRightIcon size={14}/></button><button type="button" disabled={loading || !page || offset+limit>=page.total} onClick={() => setOffset((totalPages-1)*limit)}>Last</button></form></footer>
    <div className="pb-footnote">Historical tests are not live evidence. Multiple models can predict the same candle. Double-click a row for original fields.</div>
    <Dialog open={!!detail} onClose={() => setDetail(null)} title={`Record / ${detail?.symbol || ''}`} description="Original saved fields and source evidence" drawer><div className="cc-drawer-body"><p className="mb-3 break-all text-xs text-muted">{detail?.id}</p><pre className="pb-json">{JSON.stringify(detail?.raw,null,2)}</pre></div></Dialog>
    <Dialog open={storage} onClose={() => setStorage(false)} title="Archive & storage" description="Local project archive / no MongoDB upload" drawer><div className="cc-drawer-body">{data?.ready ? <div className="pb-storage"><p className="break-all">{data.path}</p><dl><dt>Local archive</dt><dd>{mb(data.local_bytes)}</dd><dt>Retained source files</dt><dd>{count(data.saved_files)}</dd><dt>Duplicate baseline rows excluded</dt><dd>{count(data.duplicate_file_rows)}</dd><dt>Last sync (IST)</dt><dd>{when(data.last_sync?.at || null)}</dd></dl><p>New saved records and outcomes are copied every minute while the server runs. Original records stay in place.</p>{data.last_sync?.errors.map((e,i)=><p key={i} className="text-down">{e}</p>)}<h3>MongoDB / 500 MB estimate</h3><dl><dt>Estimated capacity</dt><dd>{count(data.capacity.records_low)} - {count(data.capacity.records_high)} records</dd><dt>Average BSON document</dt><dd>{Math.round(data.capacity.average_document_bytes)} bytes</dd><dt>Current predictions + indexes</dt><dd>{mb(data.capacity.current_low_bytes)} - {mb(data.capacity.current_high_bytes)}</dd></dl><p>Assumes 100-300 index bytes per document and 20% reserve. Actual MongoDB index usage is not measured. {data.capacity.scope}</p><a href="https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/" target="_blank" rel="noreferrer" className="text-accent underline">Atlas Free: 512 MB including indexes</a></div> : <p>Archive is being prepared.</p>}</div></Dialog>
  </div>;
}
