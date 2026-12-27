/**
 * useToday — the moment the page counts its days from. It stays what it was when the page
 * opened, so a list does not move by itself, until another day begins: at midnight, or when
 * the window is looked at again after a night asleep.
 *
 * @exports useToday
 */
import { useEffect, useState } from 'react';
import { dayKey } from '../../layout/outcomes';

const dayOf = (ms: number) => dayKey(new Date(ms).toISOString());

export function useToday(): number {
  const [at, setAt] = useState(() => Date.now());
  useEffect(() => {
    const look = () => setAt((was) => (dayOf(was) === dayOf(Date.now()) ? was : Date.now()));
    const midnight = new Date(at);
    midnight.setHours(24, 0, 1, 0);
    const id = setTimeout(look, midnight.getTime() - Date.now());
    document.addEventListener('visibilitychange', look);
    window.addEventListener('focus', look);
    return () => { clearTimeout(id); document.removeEventListener('visibilitychange', look); window.removeEventListener('focus', look); };
  }, [at]);
  return at;
}
