import { useEffect, useRef, useId, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { XIcon } from 'lucide-react';

/** A modal dialog; `drawer` slides it in from the right edge instead, full height, and `wide` gives either more room.
 * A drawer's content scrolls inside `.cc-drawer-body`; `footer` stays pinned under it for the drawer's actions. */
export function Dialog({ open, onClose, title, description, children, footer, wide = false, drawer = false }: {
  open: boolean; onClose: () => void; title: string; description?: string; children: ReactNode; footer?: ReactNode;
  wide?: boolean; drawer?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const previousFocus = useRef<HTMLElement | null>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog || !open) return;
    previousFocus.current = document.activeElement as HTMLElement;
    dialog.showModal();
    const overflow = document.body.style.overflow; document.body.style.overflow = 'hidden';
    return () => {
      dialog.close(); document.body.style.overflow = overflow;
      if (previousFocus.current?.isConnected) previousFocus.current.focus();
    };
  }, [open]);
  if (!open) return null;
  return createPortal(<dialog ref={ref} className={'cc-dialog' + (wide ? ' cc-dialog-wide' : '') + (drawer ? ' cc-drawer' : '')}
    aria-labelledby={id + '-title'} aria-describedby={description ? id + '-description' : undefined}
    onCancel={e => { e.preventDefault(); onClose(); }}
    onClick={e => {
      if (e.target !== ref.current) return;
      const box = e.currentTarget.getBoundingClientRect();
      if (e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom) onClose();
    }}>
    <header className="dialog-header">
      <div className="min-w-0"><h2 id={id + '-title'}>{title}</h2>{description && <p id={id + '-description'}>{description}</p>}</div>
      <button type="button" className="icon-button dialog-close" onClick={onClose} aria-label="Close dialog"><XIcon size={drawer ? 18 : 20} /></button>
    </header>{children}
    {footer && <footer className="dialog-footer">{footer}</footer>}
  </dialog>, document.body);
}
