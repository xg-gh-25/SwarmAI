/**
 * The one shared runs poll (./runsPoll).
 *
 * Questions: do two readers mounted together make one request, and one more per
 * interval; does a reader arriving later ask again only when the answer is old; does a
 * failed poll keep the last answer and say so; does reload's answer win over an older
 * one still in flight; does the poll stop when the last reader leaves, its answer kept for the next one; does
 * sessionScope keep exactly the session's runs and their asks.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { swarmOutService, type DispatchPlanView, type SwarmOutRun, type SwarmOutRuns } from '../../services/swarmOut';
import { FIRST_READ_TRIES, FRESH_MS, PLANS_POLL_MS, POLL_MS, _resetSharedPolls, reloadRuns, sessionScope, usePlanView, useSharedRuns } from './runsPoll';

vi.mock('../../services/swarmOut', () => ({ swarmOutService: { runs: vi.fn(), fleet: vi.fn(), plans: vi.fn() } }));
const runs = vi.mocked(swarmOutService.runs);
const answer = (title: string): SwarmOutRuns => ({ runs: [{ dispatch_id: title, title } as SwarmOutRun], asks: [], errors: [] });
const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] });
  vi.setSystemTime(Date.parse('2026-11-24T06:00:00Z'));
  runs.mockReset();
  vi.mocked(swarmOutService.plans).mockReset();
  _resetSharedPolls();
});
afterEach(() => { vi.useRealTimers(); });

describe('the shared runs poll', () => {
  it('two readers mounted together make one request, then one per interval', async () => {
    runs.mockResolvedValue(answer('a'));
    const one = renderHook(() => useSharedRuns());
    const two = renderHook(() => useSharedRuns());
    await flush();
    expect(runs).toHaveBeenCalledTimes(1);
    expect(one.result.current.data?.runs[0].title).toBe('a');
    expect(two.result.current.data?.runs[0].title).toBe('a');
    await act(async () => { vi.advanceTimersByTime(POLL_MS); });
    await flush();
    expect(runs).toHaveBeenCalledTimes(2);
  });

  it('a reader arriving later asks again only when the answer is old', async () => {
    runs.mockResolvedValue(answer('a'));
    renderHook(() => useSharedRuns());
    await flush();
    renderHook(() => useSharedRuns());
    await flush();
    expect(runs).toHaveBeenCalledTimes(1);
    vi.setSystemTime(Date.now() + FRESH_MS + 1);
    renderHook(() => useSharedRuns());
    await flush();
    expect(runs).toHaveBeenCalledTimes(2);
  });

  it('a request that never answers does not stop the poll', async () => {
    runs.mockImplementationOnce(() => new Promise(() => {})).mockResolvedValue(answer('later'));
    const h = renderHook(() => useSharedRuns());
    await flush();
    await act(async () => { vi.advanceTimersByTime(3 * POLL_MS); });
    await flush();
    expect(runs).toHaveBeenCalledTimes(2);
    expect(h.result.current.data?.runs[0].title).toBe('later');
  });

  it('an answer that takes longer than a tick is shown: it is not asked again meanwhile', async () => {
    let first: (d: SwarmOutRuns) => void = () => {};
    runs.mockImplementationOnce(() => new Promise((res) => { first = res; }));
    const h = renderHook(() => useSharedRuns());
    await act(async () => { vi.advanceTimersByTime(POLL_MS + 5_000); });
    expect(runs).toHaveBeenCalledTimes(1);
    await act(async () => { first(answer('slow')); });
    expect(h.result.current.data?.runs[0].title).toBe('slow');
  });

  it('keeps the last answer when a poll fails', async () => {
    runs.mockResolvedValueOnce(answer('a')).mockRejectedValueOnce(new Error('down'));
    const h = renderHook(() => useSharedRuns());
    await flush();
    await act(async () => { vi.advanceTimersByTime(POLL_MS); });
    await flush();
    expect(h.result.current.data?.runs[0].title).toBe('a');
    expect(h.result.current.failed).toBe(true);
  });

  it("reload's answer wins over an older one still in flight", async () => {
    let first: (d: SwarmOutRuns) => void = () => {};
    runs.mockImplementationOnce(() => new Promise((res) => { first = res; }))
      .mockResolvedValueOnce(answer('new'));
    const h = renderHook(() => useSharedRuns());
    reloadRuns();
    await flush();
    await act(async () => { first(answer('old')); });
    await flush();
    expect(h.result.current.data?.runs[0].title).toBe('new');
  });

  it('stops when the last reader leaves and keeps its answer for the next', async () => {
    runs.mockResolvedValue(answer('a'));
    const h = renderHook(() => useSharedRuns());
    await flush();
    h.unmount();
    await act(async () => { vi.advanceTimersByTime(POLL_MS * 3); });
    expect(runs).toHaveBeenCalledTimes(1);
    // a reader coming back sees the last answer at once, and asks again
    runs.mockResolvedValue(answer('b'));
    const again = renderHook(() => useSharedRuns());
    expect(again.result.current.data?.runs[0].title).toBe('a');
    expect(runs).toHaveBeenCalledTimes(2);
    await flush();
    expect(again.result.current.data?.runs[0].title).toBe('b');
  });
});

describe('sessionScope', () => {
  const r = (id: string, from: string | null, sid: string | null = `hs-${id}`) =>
    ({ dispatch_id: id, hive_id: 'h1', session_id: sid, dispatched_from: from } as SwarmOutRun);
  const a = (sid: string) => ({ hive_id: 'h1', session_id: sid, request_id: sid } as SwarmOutRuns['asks'][number]);
  const d: SwarmOutRuns = {
    runs: [r('m1', 'S1'), r('m2', 'S1', null), r('o1', 'S2'), r('p1', null)],
    asks: [a('hs-m1'), a('hs-o1'), a('elsewhere')], answered: [a('hs-m1'), a('hs-p1')], errors: ['x'],
  };
  it("keeps the session's runs and the asks of their Hive sessions", () => {
    const s = sessionScope(d, 'S1')!;
    expect(s.runs.map((x) => x.dispatch_id)).toEqual(['m1', 'm2']);
    expect(s.asks.map((x) => x.session_id)).toEqual(['hs-m1']);
    expect(s.answered!.map((x) => x.session_id)).toEqual(['hs-m1']);
    expect(s.errors).toEqual([]);
  });
  it('an empty session id has none; the person\'s own dispatches are no tab\'s', () => {
    expect(sessionScope(d, null)!.runs).toEqual([]);
    expect(sessionScope(d, '')!.runs).toEqual([]);
    expect(sessionScope(null, 'S1')).toBeNull();
  });
  it('follows the session that answers for each run now (owner_session), not who sent it', () => {
    const owned = (id: string, from: string | null, owner: string | null) =>
      ({ ...r(id, from), owner_session: owner } as SwarmOutRun);
    const h: SwarmOutRuns = {
      runs: [owned('ad', 'S1', 'S2'), owned('kept', 'S1', 'S1'), owned('none', 'S1', null), r('old', 'S1')],
      asks: [a('hs-ad'), a('hs-kept')], answered: [a('hs-ad')], errors: [],
    };
    const s1 = sessionScope(h, 'S1')!;
    const s2 = sessionScope(h, 'S2')!;
    // adopted by S2: in S2's runs with its asks, gone from S1's
    expect(s2.runs.map((x) => x.dispatch_id)).toEqual(['ad']);
    expect(s2.asks.map((x) => x.session_id)).toEqual(['hs-ad']);
    expect(s2.answered!.map((x) => x.session_id)).toEqual(['hs-ad']);
    // never handed over: as before; no owner: nobody's; no field (an older backend): who sent it
    expect(s1.runs.map((x) => x.dispatch_id)).toEqual(['kept', 'old']);
    expect(s1.asks.map((x) => x.session_id)).toEqual(['hs-kept']);
    expect(s1.answered).toEqual([]);
  });
});


/** A plan view whose packages are in *states* (design 2026-11-30-plan-dag-in-chat §4.2). */
function planOf(id: string, states: DispatchPlanView['packages'][number]['state'][]): DispatchPlanView {
  return {
    kind: 'plan', plan: id, title: 't', owner: 's', done: states.every((x) => x === 'done'), ready: [], notes: [], text: '',
    layers: [states.map((_x, i) => `W${i + 1}`)], longest: { chain: [], seconds: 0 },
    packages: states.map((state, i) => ({ wp: `W${i + 1}`, title: 'x', after: [], layer: 0, dispatches: 1,
      sent: ['sent', 'done', 'closed'].includes(state), state, seconds: null })),
  };
}

describe('a plan read by its id (V15)', () => {
  const plans = () => vi.mocked(swarmOutService.plans);

  it('polls every 15 s while a package is out, and two cards of one plan make one request', async () => {
    plans().mockResolvedValue([planOf('pl_00000001', ['sent', 'waiting'])]);
    const one = renderHook(() => usePlanView('pl_00000001'));
    renderHook(() => usePlanView('pl_00000001'));
    await flush();
    expect(plans()).toHaveBeenCalledTimes(1);
    expect(plans()).toHaveBeenCalledWith({ plan: 'pl_00000001' });
    expect(one.result.current.data?.plan).toBe('pl_00000001');
    await act(async () => { vi.advanceTimersByTime(PLANS_POLL_MS); });
    await flush();
    expect(plans()).toHaveBeenCalledTimes(2);
  });

  it('reads once when nothing is out, a closed package included, and again for a card mounted later', async () => {
    plans().mockResolvedValue([planOf('pl_00000002', ['closed', 'done', 'upstream_closed'])]);
    renderHook(() => usePlanView('pl_00000002'));
    await flush();
    await act(async () => { vi.advanceTimersByTime(PLANS_POLL_MS * 4); });
    await flush();
    expect(plans()).toHaveBeenCalledTimes(1);
    // the agent sent more: a new card mounts and reads it again, and the store polls on
    plans().mockResolvedValue([planOf('pl_00000002', ['closed', 'done', 'sent'])]);
    vi.setSystemTime(Date.now() + FRESH_MS + 1);
    const later = renderHook(() => usePlanView('pl_00000002'));
    await flush();
    expect(plans()).toHaveBeenCalledTimes(2);
    expect(later.result.current.data?.packages[2].state).toBe('sent');
    await act(async () => { vi.advanceTimersByTime(PLANS_POLL_MS); });
    await flush();
    expect(plans()).toHaveBeenCalledTimes(3);
  });

  it('tries a plan it could not read yet again, and stops once it reads one at rest', async () => {
    plans().mockRejectedValueOnce(new Error('503')).mockResolvedValue([planOf('pl_00000004', ['done'])]);
    const h = renderHook(() => usePlanView('pl_00000004'));
    await flush();
    expect(h.result.current.failed).toBe(true);
    await act(async () => { vi.advanceTimersByTime(PLANS_POLL_MS); });
    await flush();
    expect(h.result.current.data?.plan).toBe('pl_00000004');
    await act(async () => { vi.advanceTimersByTime(PLANS_POLL_MS * 3); });
    await flush();
    expect(plans()).toHaveBeenCalledTimes(2);
  });

  it('gives up on a plan that never reads after FIRST_READ_TRIES reads', async () => {
    plans().mockRejectedValue(new Error('400: name one session'));
    renderHook(() => usePlanView('pl_00000005'));
    await flush();
    for (let i = 0; i < 6; i++) {
      await act(async () => { vi.advanceTimersByTime(PLANS_POLL_MS); });
      await flush();
    }
    expect(plans()).toHaveBeenCalledTimes(FIRST_READ_TRIES);
  });

  it('counts a read that hangs like one that fails', async () => {
    plans().mockImplementation(() => new Promise(() => {}));
    renderHook(() => usePlanView('pl_00000006'));
    await flush();
    for (let i = 0; i < 6; i++) {
      await act(async () => { vi.advanceTimersByTime(PLANS_POLL_MS); });
      await flush();
    }
    expect(plans()).toHaveBeenCalledTimes(FIRST_READ_TRIES);
  });

  it('says a plan it cannot read failed, and has none for no id', async () => {
    plans().mockRejectedValue(new Error('400'));
    const h = renderHook(() => usePlanView('pl_00000003'));
    await flush();
    expect(h.result.current).toEqual({ data: null, failed: true });
    const none = renderHook(() => usePlanView(null));
    expect(none.result.current).toEqual({ data: null, failed: false });
  });
});
