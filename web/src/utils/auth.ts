import { getJson, sendJson } from './api';

export interface AuthStatus {
  /** At least one account exists in the database. */
  setup: boolean;
  signed_in: boolean;
  /** The signed-in account has authenticator protection enabled. */
  totp: boolean;
  registration_open: boolean;
  user: {id: number; email: string; name: string; role: 'owner' | 'member';} | null;
}

type Ok = {ok: boolean;};

export const fetchAuth = () => getJson<AuthStatus>('/auth/status');
export const signup = (name: string, email: string, password: string) =>
sendJson<Ok>('POST', '/auth/signup', { name, email, password, remember: true });
export const login = (email: string, password: string, code: string, remember: boolean) =>
sendJson<Ok>('POST', '/auth/login', { email, password, code: code || null, remember });
export const logout = () => sendJson<Ok>('POST', '/auth/logout');
export const logoutEverywhere = () => sendJson<Ok>('POST', '/auth/logout-everywhere');
export const changePassword = (current: string, next: string) => sendJson<Ok>('POST', '/auth/password', { current, new: next });
export const totpStart = (password: string) => sendJson<{key: string;uri: string;}>('POST', '/auth/totp/start', { password });
export const totpConfirm = (code: string) => sendJson<Ok>('POST', '/auth/totp/confirm', { code });
export const totpDisable = (password: string, code: string) => sendJson<Ok>('POST', '/auth/totp/disable', { password, code });
