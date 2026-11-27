import { useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
import { motion, useInView } from 'framer-motion';
import { PauseIcon, PlayIcon } from 'lucide-react';
import { useReducedMotionPreference } from '../hooks/useReducedMotionPreference';
import { ProductPreview } from './ProductPreview';

export const LANDING_EASE = [.22, 1, .36, 1] as const;

export function LandingReveal({ children, className, delay = 0, as = 'div' }: {
  children: ReactNode; className?: string; delay?: number; as?: 'div' | 'article' | 'section';
}) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, amount: .15 });
  const reduced = useReducedMotionPreference();
  const [focused, setFocused] = useState(false);
  const Element = motion[as];
  return <Element ref={ref} className={className} data-reveal=""
    initial={reduced ? false : { opacity: 0, y: 28 }}
    animate={{ opacity: reduced || inView || focused ? 1 : 0, y: reduced || inView || focused ? 0 : 28 }}
    transition={{ duration: reduced ? 0 : .7, delay: reduced || focused ? 0 : delay, ease: LANDING_EASE }}
    onFocusCapture={() => setFocused(true)}>{children}</Element>;
}

function subscribeVisibility(listener: () => void) {
  document.addEventListener('visibilitychange', listener);
  return () => document.removeEventListener('visibilitychange', listener);
}
const isPageVisible = () => !document.hidden;

export function LandingPreview() {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { amount: .15 });
  const entered = useInView(ref, { once: true, amount: .15 });
  const reduced = useReducedMotionPreference();
  const pageVisible = useSyncExternalStore(subscribeVisibility, isPageVisible, () => true);
  const [paused, setPaused] = useState(false);
  const playing = inView && pageVisible && !paused && !reduced;

  return <div ref={ref} className="preview-scene" data-motion-enabled={!reduced} data-entered={entered} data-playing={playing}>
    <div className="preview-ambient" aria-hidden="true" />
    <div className="preview-float"><ProductPreview animated={entered && !reduced} /></div>
    <div className="preview-footer">
      <p className="preview-caption">From chart to review. A clearer perspective.</p>
      {!reduced && <button type="button" className="preview-motion-toggle" onClick={() => setPaused(value => !value)}
        aria-label={paused ? 'Play preview animation' : 'Pause preview animation'}>
        {paused ? <PlayIcon size={12} aria-hidden="true" /> : <PauseIcon size={12} aria-hidden="true" />}
        {paused ? 'Play preview' : 'Pause preview'}
      </button>}
    </div>
  </div>;
}
