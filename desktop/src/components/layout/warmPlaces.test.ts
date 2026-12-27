/**
 * warmPlaces — every place's opening data is read once after the start, one read at a time,
 * and outlives the cache's usual five minutes; a read that fails stops nothing.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { QueryClient } from '@tanstack/react-query';
import { NAV_PREFETCH, warmPlaces } from './overlayQueries';

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

describe('warmPlaces', () => {
  it('reads one after the other, keeps what it read, and goes on after a failure', async () => {
    vi.useFakeTimers();
    let open = 0; let most = 0; const read: string[] = [];
    const entry = (name: string, fail = false) => ({ queryKey: [name] as const, staleTime: 1, queryFn: async () => {
      most = Math.max(most, ++open);
      await new Promise((r) => setTimeout(r, 10));
      open -= 1; read.push(name);
      if (fail) throw new Error('down');
      return name;
    } });
    const was = { ...NAV_PREFETCH };
    for (const id of Object.keys(NAV_PREFETCH) as (keyof typeof NAV_PREFETCH)[]) NAV_PREFETCH[id] = () => [entry(id, id === 'needs-you')];
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const done = warmPlaces(qc);
    await vi.advanceTimersByTimeAsync(1_000);
    await done;
    expect(most).toBe(1);
    expect(read[0]).toBe('needs-you');
    expect(read).toEqual(expect.arrayContaining(['history', 'brain-hub', 'library']));
    await vi.advanceTimersByTimeAsync(60 * 60_000);
    expect(qc.getQueryData(['brain-hub'])).toBe('brain-hub');
    Object.assign(NAV_PREFETCH, was);
  });
});
