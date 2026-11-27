import { useSyncExternalStore } from 'react';
import { useTheme } from '../contexts/ThemeContext';

const query = '(prefers-reduced-motion: reduce)';
function subscribe(listener: () => void) {
  const media = window.matchMedia(query);
  media.addEventListener('change', listener);
  return () => media.removeEventListener('change', listener);
}
const getSnapshot = () => window.matchMedia(query).matches;

/** Honor both Appearance and OS preferences, including changes while the page is open. */
export function useReducedMotionPreference() {
  const { appearance } = useTheme();
  const systemReduced = useSyncExternalStore(subscribe, getSnapshot, () => false);
  return appearance.reduceMotion || systemReduced;
}
