/**
 * The present, re-read every second (or every *everyMs*) while *active* (no timer
 * otherwise): for a running time drawn from its start.
 *
 * @exports useNow
 */
import { useEffect, useState } from 'react';

export function useNow(active: boolean, everyMs = 1000): number {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!active) return undefined;
    const id = setInterval(() => tick((n) => n + 1), everyMs);
    return () => clearInterval(id);
  }, [active, everyMs]);
  return Date.now();
}
