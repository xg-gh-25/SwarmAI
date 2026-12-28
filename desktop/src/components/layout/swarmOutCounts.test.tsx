/**
 * useSwarmOutCounts / useWaitingKnown: what waits in Swarm Out is one number for every page that
 * says it (the nav's key, Needs You's line). Questions: does it count the runs, this machine's
 * pipelines and its own conversation; does a failed or missing read leave what is known, and say
 * that not everything is?
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';

const runs = vi.hoisted(() => ({ now: { data: null as unknown, failed: false } }));
vi.mock('../swarm-out/runsPoll', () => ({ useSharedRuns: () => runs.now, reloadRuns: () => {} }));
import { publishSwarmOutAsks } from '../../stores/mainPlaceStore';
import { analytics, answer, ask, asking, local, localAsks, one } from '../swarm-out/home/__tests__/homeRuns';
import { overlayQuery } from './overlayQueries';
import { useSwarmOutCounts, useWaitingKnown } from './navBadges';

const place = publishSwarmOutAsks;
const read = <T,>(hook: () => T, o: { bots?: unknown[]; pipelines?: unknown } = {}) => {
  const qc = new QueryClient({ defaultOptions: { queries: { enabled: false } } });
  if (o.bots) qc.setQueryData(overlayQuery.botsAttention().queryKey, o.bots as never);
  if (o.pipelines) qc.setQueryData(overlayQuery.pipelineAnalytics().queryKey, o.pipelines as never);
  return renderHook(hook, { wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider> });
};
const a = asking('a');

beforeEach(() => { runs.now = { data: null, failed: false }; });
afterEach(() => { place(false); });

describe('useSwarmOutCounts', () => {
  it('counts the runs, the pipelines of this machine and the question of its own conversation', () => {
    runs.now = { data: answer([a, one('b', 'running')], [ask(a)]), failed: false };
    const { result } = read(useSwarmOutCounts, { pipelines: analytics({ P: [localAsks('q'), local('go')] }) });
    expect(result.current).toEqual({ waiting: 2, running: 2, known: true });
    act(() => place(true));
    expect(result.current).toEqual({ waiting: 3, running: 2, known: true });
  });

  it('a read that failed after it once answered is not known any more, and keeps its numbers', () => {
    runs.now = { data: answer([one('b', 'running')]), failed: true };
    const { result } = read(useSwarmOutCounts, { pipelines: analytics({}) });
    expect(result.current).toEqual({ waiting: 0, running: 1, known: false });
  });

  it('while something is unread it is the part that is known', () => {
    const { result } = read(useSwarmOutCounts, { pipelines: analytics({ P: [localAsks('q')] }) });
    expect(result.current).toEqual({ waiting: 1, running: 0, known: false });
  });
});

describe('useWaitingKnown', () => {
  it('is true only when the runs, the pipelines and every Bot were read', () => {
    const known = (data: unknown, bots?: unknown[], pipelines?: unknown) => {
      runs.now = { data, failed: false };
      return read(useWaitingKnown, { bots, pipelines }).result.current;
    };
    const all = analytics({});
    expect(known(answer([]), [{ attention_count: 0 }], all)).toBe(true);
    expect(known(null, [{ attention_count: 0 }], all)).toBe(false);
    expect(known(answer([]), [{ attention_count: null }], all)).toBe(false);
    expect(known(answer([]), undefined, all)).toBe(false);
    expect(known(answer([]), [])).toBe(false);
  });
});
