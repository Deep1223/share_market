import { getJson, sendJson } from './api';

/** One database (or the small files' zip) here and in the cloud. */
interface StorageRow {
  name: string;
  what: string;
  /** Bytes on this laptop (and in its write-ahead log). */
  local: number | null;
  local_wal: number | null;
  /** Bytes in the bucket (compressed), and when it went up. */
  cloud: number | null;
  cloud_at: string | null;
  rows: number | null;
  /** Changed here since it went up. */
  changed: boolean | null;
}

/** The Storage page (app/cloud.py storage_view). */
export interface StorageView {
  limit: number;
  /** Bytes the bucket holds now; null when R2 couldn't be asked. */
  used: number | null;
  pct: number | null;
  alert_pct: number;
  uploads_on: boolean;
  configured: boolean;
  bucket: string | null;
  bucket_exists: boolean | null;
  error: string | null;
  checked_at: string | null;
  last_upload: {at: string;done: Record<string, string>;} | null;
  upload_error: string | null;
  rows: StorageRow[];
  other: {key: string;size: number;}[];
  local_total: number;
  data_dir: string;
  disk: {path: string;free: number;total: number;} | null;
  settings_file: string;
}

export const fetchStorage = (refresh: boolean, signal?: AbortSignal) =>
getJson<StorageView>(`/storage${refresh ? '?refresh=true' : ''}`, signal);
export const saveAlert = (alert_pct: number) => sendJson<StorageView>('POST', '/storage/settings', { alert_pct });

/** 1.23 GB, 456 MB, 12 KB. */
export function fmtBytes(n: number | null | undefined): string {
  if (n === null || n === undefined) return '–';
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(n >= 1e8 ? 0 : 1)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} KB`;
  return `${n} B`;
}
