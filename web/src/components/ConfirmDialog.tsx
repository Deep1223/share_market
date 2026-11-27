import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { TriangleAlertIcon } from 'lucide-react';
import { Dialog } from './Dialog';

/** What a confirmation asks. Replaces the browser's window.confirm / window.prompt boxes with the app's own dialog. */
export interface ConfirmOptions {
  title: string;
  message: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** A red confirm button, for actions that close positions, delete data or risk real money. */
  danger?: boolean;
  /** Keep the confirm button disabled until this exact text is typed (for example LIVE). */
  typeToConfirm?: string;
}

type Ask = (options: ConfirmOptions) => Promise<boolean>;
const ConfirmContext = createContext<Ask | null>(null);

/** Mount once near the root; then `const confirm = useConfirm(); if (await confirm({...})) ...` anywhere below. */
export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [current, setCurrent] = useState<ConfirmOptions | null>(null);
  const [typed, setTyped] = useState('');
  const resolver = useRef<((ok: boolean) => void) | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const ask = useCallback<Ask>(options => new Promise<boolean>(resolve => {
    resolver.current?.(false); // a newer question cancels one still open
    resolver.current = resolve;
    setTyped('');
    setCurrent(options);
  }), []);

  const finish = (ok: boolean) => {
    resolver.current?.(ok);
    resolver.current = null;
    setCurrent(null);
  };

  // showModal() focuses the dialog's close button; move focus to the text box when typing is required.
  useEffect(() => {
    if (!current?.typeToConfirm) return;
    const frame = requestAnimationFrame(() => input.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [current]);

  const blocked = !!current?.typeToConfirm && typed.trim() !== current.typeToConfirm;
  return <ConfirmContext.Provider value={ask}>
    {children}
    <Dialog open={current !== null} onClose={() => finish(false)} title={current?.title ?? ''}>
      {current && <form className="confirm-body" onSubmit={event => { event.preventDefault(); if (!blocked) finish(true); }}>
        <div className="confirm-message">
          {current.danger && <span className="confirm-icon" aria-hidden="true"><TriangleAlertIcon size={18} /></span>}
          <div>{current.message}</div>
        </div>
        {current.typeToConfirm && <label className="confirm-type">
          <span>Type <b>{current.typeToConfirm}</b> to confirm</span>
          <input ref={input} value={typed} onChange={event => setTyped(event.target.value)} autoComplete="off" spellCheck={false} />
        </label>}
        <div className="confirm-actions">
          <button type="button" className="secondary-button" onClick={() => finish(false)}>{current.cancelLabel ?? 'Cancel'}</button>
          <button type="submit" className={'primary-button' + (current.danger ? ' danger-button' : '')} disabled={blocked}>{current.confirmLabel ?? 'Confirm'}</button>
        </div>
      </form>}
    </Dialog>
  </ConfirmContext.Provider>;
}

export function useConfirm(): Ask {
  const ask = useContext(ConfirmContext);
  if (!ask) throw new Error('useConfirm() needs <ConfirmProvider> above it');
  return ask;
}
