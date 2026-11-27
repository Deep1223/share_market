import { LOCAL_API } from './marketData';

/** Fired when the backend says the session is over (401): the app shows the sign-in page. */
export const SIGNED_OUT = 'candlecast:signed-out';

async function handle<T>(res: Response): Promise<T> {
  const json = await res.json().catch(() => null);
  if (res.status === 401 && json?.detail === 'Sign in first') window.dispatchEvent(new Event(SIGNED_OUT));
  if (!res.ok) throw new Error(json?.detail ?? `backend returned ${res.status}`);
  return json as T;
}

/** GET a JSON endpoint of the candlecast backend; errors carry the backend's own message. */
export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`${LOCAL_API}${path}`, { signal, credentials: 'same-origin' }).catch(() => {
    throw new Error('backend not reachable — is start.bat running?');
  });
  return handle<T>(res);
}

/** POST (or DELETE) to the backend; errors carry the backend's own message. */
export async function sendJson<T>(method: 'POST' | 'DELETE', path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${LOCAL_API}${path}`, {
    method,
    credentials: 'same-origin',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body)
  }).catch(() => {
    throw new Error('backend not reachable — is start.bat running?');
  });
  return handle<T>(res);
}
