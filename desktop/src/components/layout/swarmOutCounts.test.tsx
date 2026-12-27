/**
 * useSwarmOutCounts: what waits in Swarm Out is one number for every page that says it
 * (the nav's badge, Needs You's line), its own conversation's question included.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';

let activity: { waiting: number; running: number } | null = null;
vi.mock('../swarm-out/useSwarmOutActivity', () => ({ useSwarmOutActivity: () => activity }));
import { publishMainPlace } from '../../stores/mainPlaceStore';
import { overlayQuery } from './overlayQueries';
import { useSwarmOutCounts, useWaitingKnown } from './navBadges';

const place = (swarmOutWaits: boolean) => publishMainPlace({ at: 'chats', working: false, swarmOutWaits, strip: '' });
const read = () => {
  const qc = new QueryClient({ defaultOptions: { queries: { enabled: false } } });
  return renderHook(() => useSwarmOutCounts(), {
    wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>,
  });
};

afterEach(() => { activity = null; place(false); });

describe('useSwarmOutCounts', () => {
  it('counts the question of its own conversation with the runs that wait', () => {
    activity = { waiting: 1, running: 2 };
    const { result } = read();
    expect(result.current).toEqual({ waiting: 1, running: 2 });
    act(() => place(true));
    expect(result.current).toEqual({ waiting: 2, running: 2 });
  });

  it('is unknown while nothing was read, unless its conversation waits', () => {
    const { result } = read();
    expect(result.current).toBeUndefined();
    act(() => place(true));
    expect(result.current).toEqual({ waiting: 1, running: 0 });
  });
});

describe('useWaitingKnown', () => {
  it('is true only when the runs, the pipelines and every Bot were read', () => {
    const known = (runs: typeof activity, bots?: unknown[], pipelines?: unknown) => {
      activity = runs;
      const qc = new QueryClient({ defaultOptions: { queries: { enabled: false } } });
      if (bots) qc.setQueryData(overlayQuery.botsAttention().queryKey, bots as never);
      if (pipelines) qc.setQueryData(overlayQuery.pipelineAnalytics().queryKey, pipelines as never);
      return renderHook(() => useWaitingKnown(), {
        wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>,
      }).result.current;
    };
    const runs = { waiting: 0, running: 0 };
    const read = { byProject: [] };
    expect(known(runs, [{ attention_count: 0 }], read)).toBe(true);
    expect(known(null, [{ attention_count: 0 }], read)).toBe(false);
    expect(known(runs, [{ attention_count: null }], read)).toBe(false);
    expect(known(runs, undefined, read)).toBe(false);
    expect(known(runs, [])).toBe(false);
  });
});
