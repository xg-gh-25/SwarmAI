/**
 * A run's page over the list's row (useWholeRun).
 *
 * Questions: is the row there before the rest was read, and when that read fails; once read, is
 * the rest there; does a newer row win at once over what was read before it, without losing the
 * rest; is a result or an ask read before never shown for a newer one; is another run never
 * shown with this one's rest; is the read given up when the page closes?
 */
import { beforeEach, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { swarmOutService, type SwarmOutOpenRun, type SwarmOutRun } from '../../../services/swarmOut';
import { useWholeRun } from './useWholeRun';

vi.mock('../../../services/swarmOut', () => ({ swarmOutService: { run: vi.fn() } }));
const read = vi.mocked(swarmOutService.run);
let answers: { id: string; signal?: AbortSignal; ok: (r: unknown) => Promise<void>; fail: (statusCode?: number) => Promise<void> }[];
beforeEach(() => {
  answers = [];
  read.mockImplementation((id: string, signal?: AbortSignal) => new Promise((ok, no) => {
    answers.push({ id, signal, ok: (r) => act(async () => { ok(r as SwarmOutOpenRun); }), fail: (statusCode = 503) => act(async () => { no(Object.assign(new Error('no'), { statusCode })); }) });
  }));
});
const row = (id: string, over: object = {}) => ({ dispatch_id: id, title: id, state: 'running', project_agent: { brain: 'W' }, result: null, funnel: null, ...over }) as unknown as SwarmOutRun;
const whole = (r: SwarmOutRun, over: object = {}) => ({ ...r, brief: 'Do it.', project_agent: { brain: 'W', acceptance: 'tests pass' }, ...over });
const open = async (r: SwarmOutRun | null) => {
  const h = renderHook(({ at }: { at: SwarmOutRun | null }) => useWholeRun(at), { initialProps: { at: r } });
  await act(async () => { await Promise.resolve(); });
  return h;
};
const next = async (h: Awaited<ReturnType<typeof open>>, at: SwarmOutRun | null) => { h.rerender({ at }); await act(async () => { await Promise.resolve(); }); };

it('the row is there at once, the rest once it is read; a read that fails leaves the row', async () => {
  const one = row('a');
  const h = await open(one);
  expect(h.result.current).toBe(one);
  await answers[0].ok(whole(one));
  expect(h.result.current).toMatchObject({ brief: 'Do it.', project_agent: { acceptance: 'tests pass' } });
  const two = row('b');
  await next(h, two);
  expect(h.result.current).toBe(two);           // never the other run's words
  await answers[1].fail();
  expect(h.result.current).toBe(two);
});

it('a newer row wins at once and keeps the rest, but no older result or question', async () => {
  const one = row('a', { result: { ended_at: 't1' }, funnel: { current: 'land', ask: { state: 'open' } } });
  const h = await open(one);
  await answers[0].ok(whole(one, { result: { ended_at: 't1', report: 'first' }, funnel: { current: 'land', ask: { state: 'open', decide: 'keep?' } } }));
  await next(h, row('a', { state: 'stopped', result: { ended_at: 't1' }, funnel: { current: 'land', ask: { state: 'open' } } }));
  expect(h.result.current).toMatchObject({ state: 'stopped', brief: 'Do it.', result: { report: 'first' }, funnel: { ask: { decide: 'keep?' } } });
  await next(h, row('a', { state: 'stopped', result: { ended_at: 't2' }, funnel: { current: 'land', ask: { state: 'answered' } } }));
  expect(h.result.current).toMatchObject({ brief: 'Do it.', result: { ended_at: 't2' }, funnel: { ask: { state: 'answered' } } });
  expect(h.result.current?.result).not.toHaveProperty('report');
  expect(h.result.current?.funnel?.ask).not.toHaveProperty('decide');
});

it('a round that goes on: the row\'s newer cost over the older whole result', async () => {
  const one = row('a', { result: { ended_at: null, cost_usd: 1, work: { files: [] } } });
  const h = await open(one);
  await answers[0].ok(whole(one, { result: { ended_at: null, cost_usd: 1, work: { files: [{ path: 'x' }] } } }));
  await next(h, row('a', { result: { ended_at: null, cost_usd: 2, work: { files: [] } } }));
  expect(h.result.current?.result).toMatchObject({ cost_usd: 2, work: { files: [{ path: 'x' }] } });
});

it('what the newer row now says nothing of is gone: no old command, no old mark', async () => {
  const one = row('a', { stage: 'awaiting', actions: [{ key: 'accept' }], stuck: true, live_stage: { stage: 'build', stages: [] } });
  const h = await open(one);
  await answers[0].ok(whole(one));
  await next(h, row('a', { stage: 'closed', actions: [] }));
  expect(h.result.current).toMatchObject({ stage: 'closed', actions: [], brief: 'Do it.' });
  expect(h.result.current).not.toHaveProperty('stuck');
  expect(h.result.current).not.toHaveProperty('live_stage');
});

it('a read that failed is tried again while the page is open; no such run is not', async () => {
  vi.useFakeTimers();
  const h = await open(row('a'));
  await answers[0].fail();
  await act(async () => { await vi.advanceTimersByTimeAsync(5_100); });
  expect(answers).toHaveLength(2);
  await answers[1].ok(whole(row('a')));
  expect(h.result.current).toMatchObject({ brief: 'Do it.' });
  await next(h, row('b'));
  await answers[2].fail(404);
  await act(async () => { await vi.advanceTimersByTimeAsync(20_000); });
  expect(answers).toHaveLength(3);
  vi.useRealTimers();
});

it('closed: the read is given up', async () => {
  const h = await open(row('a'));
  h.unmount();
  expect(answers[0].signal?.aborted).toBe(true);
});
