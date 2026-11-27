import { useState } from 'react';
import { CloudIcon, DatabaseIcon, HardDriveIcon, RefreshCwIcon } from 'lucide-react';
import { toast } from 'sonner';
import { ErrorNote, PageTitle, Panel } from '../components/Bits';
import { usePoll } from '../hooks/usePoll';
import { formatWhen } from '../utils/lessons';
import { fetchStorage, fmtBytes, saveAlert, type StorageView } from '../utils/storage';

/** Storage: every database here and in Cloudflare R2, and how full the free 10 GB is. Uploads never pass it. */
export function Storage() {
  const [version, setVersion] = useState(0);
  const [fresh, setFresh] = useState(false);
  const { data, error } = usePoll((signal) => fetchStorage(fresh, signal), 5 * 60_000, [version]);

  const refresh = () => {
    setFresh(true);
    setVersion((v) => v + 1);
  };

  return (
    <div className="flex flex-col gap-6">
      <PageTitle icon={DatabaseIcon} title="Storage">
        What CandleCast keeps, on this laptop and in Cloudflare R2. Stay inside the 10 GB free storage: an upload that
        would pass it is refused, so the cloud never fills past 10 GB.
      </PageTitle>
      {error && <ErrorNote>{error}</ErrorNote>}
      {data &&
      <>
          <UsagePanel view={data} onRefresh={refresh} onSaved={() => setVersion((v) => v + 1)} />
          <ListPanel view={data} />
        </>
      }
    </div>);

}

function UsagePanel({ view, onRefresh, onSaved }: {view: StorageView;onRefresh: () => void;onSaved: () => void;}) {
  const pct = view.pct ?? 0;
  const hot = view.pct !== null && pct >= view.alert_pct;
  const change = async (value: number) => {
    try {
      await saveAlert(value);
      toast.success(`You'll be warned past ${value}%`);
      onSaved();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Not saved');
    }
  };

  return (
    <Panel
      id="usage-title"
      icon={CloudIcon}
      title="Cloudflare R2"
      aside={
      <button
        type="button"
        onClick={onRefresh}
        className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-xs font-medium text-ink hover:bg-raised">

          <RefreshCwIcon className="h-3.5 w-3.5" aria-hidden="true" /> Check now
        </button>
      }>

      {!view.configured ?
      <p className="mt-3 text-sm text-muted">No R2 keys yet: they go in {view.settings_file}.</p> :

      <>
          <div className="mt-3 flex items-baseline justify-between gap-3">
            <p className="text-sm">
              <span className="text-[17px] font-semibold tabular-nums text-ink">{view.used === null ? '–' : fmtBytes(view.used)}</span>
              <span className="text-muted"> of 10 GB used</span>
            </p>
            <span className="text-sm tabular-nums text-muted">{view.pct === null ? '–' : `${pct.toFixed(pct < 1 ? 2 : 0)}%`}</span>
          </div>
          <div className="mt-2 h-3 overflow-hidden rounded-full bg-raised" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)} aria-label="Cloud storage used">
            <span
            className={`block h-full rounded-full ${pct >= 95 ? 'bg-down' : hot ? 'bg-amber-400' : 'bg-accent'}`}
            style={{ width: `${Math.min(100, Math.max(pct, view.used ? 0.6 : 0))}%` }} />

          </div>
          <dl className="mt-4 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
            <div className="flex justify-between gap-3">
              <dt className="text-muted">Uploads</dt>
              <dd className={view.uploads_on ? 'font-medium text-up' : 'font-medium text-amber-400'}>{view.uploads_on ? 'On, every hour' : 'Off: nothing is uploaded'}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-muted">Bucket</dt>
              <dd className="text-ink">{view.bucket ?? '–'}{view.bucket_exists === false && <span className="text-muted"> (not made yet)</span>}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-muted">Last upload</dt>
              <dd className="text-ink">{view.last_upload ? formatWhen(view.last_upload.at) : 'none yet'}</dd>
            </div>
            <div className="flex items-center justify-between gap-3">
              <dt className="text-muted"><label htmlFor="alert">Warn me when storage passes</label></dt>
              <dd>
                <select id="alert" value={view.alert_pct} onChange={(e) => change(Number(e.target.value))} className="rounded-md border border-line bg-canvas px-2 py-1 text-sm text-ink">
                  {[70, 80, 90].map((p) => <option key={p} value={p}>{p}%</option>)}
                </select>
              </dd>
            </div>
          </dl>
          {view.error && <p className="mt-3 rounded-lg bg-down/10 px-3 py-2 text-sm text-down">R2 couldn't be asked: {view.error}</p>}
          {view.upload_error && <p className="mt-3 rounded-lg bg-down/10 px-3 py-2 text-sm text-down">Last upload: {view.upload_error}</p>}
          {hot && <p className="mt-3 rounded-lg bg-amber-400/10 px-3 py-2 text-sm text-amber-400">Past {view.alert_pct}%: uploads stop before 10 GB, and the cloud keeps its last copy of anything that doesn't fit.</p>}
          <p className="mt-3 text-xs leading-relaxed text-muted">
            One copy of each database is kept (compressed), so the bucket stays near the data's packed size. Uploads are
            turned on with "upload": true in {view.settings_file}
            {view.checked_at && <>. Checked {formatWhen(view.checked_at)}; R2 is asked at most every 10 minutes, or now with Check now</>}.
          </p>
        </>
      }
    </Panel>);

}

function ListPanel({ view }: {view: StorageView;}) {
  return (
    <Panel id="list-title" icon={HardDriveIcon} title="What is stored" aside={<p className="text-xs text-muted">{view.data_dir}</p>}>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[620px] text-sm">
          <thead className="text-xs text-muted">
            <tr className="border-b border-line">
              <th scope="col" className="py-2 pr-3 text-left font-medium">Name</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">On this laptop</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">In the cloud</th>
              <th scope="col" className="py-2 pl-3 text-right font-medium">Uploaded</th>
            </tr>
          </thead>
          <tbody>
            {view.rows.map((r) =>
            <tr key={r.name} className="border-b border-line/60 last:border-0">
                <td className="py-2.5 pr-3">
                  <span className="font-medium text-ink">{r.name}</span>
                  <span className="block text-xs text-muted">{r.what}{r.rows !== null && <> · {r.rows.toLocaleString()} rows</>}</span>
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums text-ink">
                  {fmtBytes(r.local)}
                  {r.local_wal ? <span className="block text-xs text-muted">+ {fmtBytes(r.local_wal)} log</span> : null}
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums text-ink">{r.cloud === null ? <span className="text-muted">not uploaded</span> : fmtBytes(r.cloud)}</td>
                <td className="py-2.5 pl-3 text-right text-xs text-muted">
                  {r.cloud_at ? formatWhen(r.cloud_at) : '–'}
                  {r.changed && <span className="block text-amber-400">changed since</span>}
                </td>
              </tr>
            )}
            {view.other.map((o) =>
            <tr key={o.key} className="border-b border-line/60 last:border-0">
                <td className="py-2.5 pr-3 text-muted">{o.key}</td>
                <td className="px-3 py-2.5 text-right text-muted">–</td>
                <td className="px-3 py-2.5 text-right tabular-nums text-ink">{fmtBytes(o.size)}</td>
                <td className="py-2.5 pl-3" />
              </tr>
            )}
            <tr className="font-semibold">
              <td className="py-2.5 pr-3 text-ink">Total</td>
              <td className="px-3 py-2.5 text-right tabular-nums text-ink">{fmtBytes(view.local_total)}</td>
              <td className="px-3 py-2.5 text-right tabular-nums text-ink">{view.used === null ? '–' : fmtBytes(view.used)}</td>
              <td className="py-2.5 pl-3" />
            </tr>
          </tbody>
        </table>
      </div>
      {view.disk &&
      <p className="mt-3 text-xs text-muted">
          {view.disk.path} has {fmtBytes(view.disk.free)} free of {fmtBytes(view.disk.total)}.
        </p>
      }
    </Panel>);

}
