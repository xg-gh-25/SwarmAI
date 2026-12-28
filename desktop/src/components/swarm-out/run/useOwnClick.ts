/**
 * Whether what happens now comes from a click or a key inside a run's frame: a file opened by one
 * is the person's, one an agent opens at the same time is not. ``mark`` goes on the frame's
 * capture phase, for both. The mark lasts to the end of the task: a browser runs microtasks between the listeners
 * of one click, so a mark a microtask takes off is gone before the button hears of the click.
 *
 * @exports useOwnClick
 */
import { useCallback, useEffect, useRef } from 'react';

export function useOwnClick(): { mark: () => void; mine: (e: Event) => boolean } {
  const on = useRef(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const mark = useCallback(() => {
    on.current = true;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => { on.current = false; }, 0);
  }, []);
  const mine = useCallback((e: Event) => on.current && (e as CustomEvent<{ by?: string } | null>).detail?.by !== 'agent', []);
  return { mark, mine };
}
