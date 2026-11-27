import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { SIGNED_OUT } from '../utils/api';
import { fetchAuth, type AuthStatus } from '../utils/auth';
const AuthContext = createContext<{ status: AuthStatus | null; error: string | null; reload: () => Promise<void> } | null>(null);
export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(async () => {
    try { setStatus(await fetchAuth()); setError(null); }
    catch (e) { setError(e instanceof Error ? e.message : 'Unable to reach your workspace'); }
  }, []);
  useEffect(() => {
    void reload();
    const out = () => setStatus(previous => previous && { ...previous, signed_in: false });
    window.addEventListener(SIGNED_OUT, out);
    return () => window.removeEventListener(SIGNED_OUT, out);
  }, [reload]);
  const value = useMemo(() => ({ status, error, reload }), [status, error, reload]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within AuthProvider');
  return context;
}
