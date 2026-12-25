/**
 * The present, re-read every second while *active* (no timer otherwise): for a running
 * time drawn from its start.
 *
 * @exports useNow
 */
import { useEffect, useState } from 'react';

export function useNow(active: boolean): number {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!active) return undefined;
    const id = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, [active]);
  return Date.now();
}
