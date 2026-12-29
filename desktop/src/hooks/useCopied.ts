/**
 * useCopied — say "Copied" for a moment after a copy; useLater — do something a little later.
 *
 * Both let go when the component does: a timer still waiting is cleared, and one asked for
 * after that (a clipboard that answers late) never starts. A new call replaces the one before,
 * so a second copy is said for its whole moment.
 *
 * @exports useCopied, useLater, COPIED_MS
 */
import { useCallback, useEffect, useRef, useState } from 'react';

/** How long "Copied" is said. */
export const COPIED_MS = 1500;

/** Runs *fn* after *ms*, unless the component is gone by then or something else was asked for. */
export function useLater(): (fn: () => void, ms: number) => void {
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const here = useRef(false);
  useEffect(() => {
    here.current = true;
    return () => { here.current = false; clearTimeout(timer.current); };
  }, []);
  return useCallback((fn, ms) => {
    clearTimeout(timer.current);
    if (here.current) timer.current = setTimeout(fn, ms);
  }, []);
}

/** `[copied, showCopied]`: what was just copied (the id given, for a list with a button per
 *  row), null once its moment is over. */
export function useCopied(ms: number = COPIED_MS): [string | null, (what?: string) => void] {
  const [copied, setCopied] = useState<string | null>(null);
  const later = useLater();
  const show = useCallback((what = 'copied') => {
    setCopied(what);
    later(() => setCopied(null), ms);
  }, [later, ms]);
  return [copied, show];
}
