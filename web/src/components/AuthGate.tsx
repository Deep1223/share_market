import { type ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { LoaderCircleIcon } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { Brand } from './Brand';

export function AuthGate({ children }: { children: ReactNode }) {
  const { status, error, reload } = useAuth();
  const location = useLocation();
  if (!status) return <Splash>{error ? <><p role="alert" className="text-down">{error}</p><button type="button" className="secondary-button mt-4" onClick={reload}>Try again</button></> : <p className="flex items-center justify-center gap-2 text-muted"><LoaderCircleIcon size={18} className="animate-spin" /> Opening your workspace</p>}</Splash>;
  if (!status.signed_in) return <Navigate to={'/login?next=' + encodeURIComponent(location.pathname + location.search)} replace />;
  return <>{children}</>;
}
export function Splash({ children }: { children: ReactNode }) {
  return <div className="flex min-h-screen items-center justify-center bg-canvas p-6 text-ink"><div className="flex max-w-sm flex-col items-center gap-8 text-center"><Brand /><div>{children}</div></div></div>;
}
