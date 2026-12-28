/** swarmOutService.runs: after the first answer only what changed is fetched.
 *
 *  Questions: is the token of the held answer sent, and the difference put onto it so that
 *  the result is the whole new answer, unchanged rows staying the same objects; is
 *  "unchanged" the held answer itself; is the whole answer fetched when the difference does
 *  not fit what is held; does an older backend (no token, plain rows) keep being read whole;
 *  does a table become the rows the lists read, with nothing missing they would trip over? */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { SwarmOutRun } from '../swarmOut';

const get = vi.fn();
vi.mock('../api', () => ({ default: { get: (...a: unknown[]) => get(...a), post: vi.fn() } }));

const row = (id: string, state: string) => ({ dispatch_id: id, state });
/** The same, from a table: what it does not say is null. */
const came = (id: string, state: string) => ({ ...row(id, state), session_id: null, why: null, owner_session: null });
const whole = (token: string | undefined, ...runs: unknown[]) => ({ data: { runs, asks: [], errors: [], ...(token ? { token } : {}) } });
const MINE = { background: ['swarm-out'] };       // Swarm Out's own read, background on any other page
const WHOLE = ['/swarm-out/runs', { params: { table: true }, ...MINE }];
const KNOWN = (t: string) => ['/swarm-out/runs', { params: { table: true, known: t }, ...MINE }];
/** Rows as they travel: a column per field (backend core/swarm_out_answer pack). */
const table = (...rows: Array<Record<string, unknown>>) => ({ n: rows.length, same: {},
  cols: Object.fromEntries([...new Set(rows.flatMap((r) => Object.keys(r)))].map((k) => [k, rows.map((r) => r[k] ?? null)])) });

let runs: () => Promise<{ runs: unknown[]; asks: unknown[]; token?: string }>;
beforeEach(async () => {
  get.mockReset();
  vi.resetModules();                    // the held answer is the module's
  const { swarmOutService } = await import('../swarmOut');
  runs = () => swarmOutService.runs() as never;
});

describe('swarmOutService.runs', () => {
  it('puts what changed onto the answer it holds', async () => {
    get.mockResolvedValueOnce(whole('t1', row('a', 'running'), row('b', 'stopped')));
    const first = await runs();
    expect(get.mock.calls[0]).toEqual(WHOLE);
    get.mockResolvedValueOnce({ data: { token: 't2', since: 't1', ids: ['n', 'a', 'b'],
      changed: table(row('n', 'running'), row('a', 'stopped')), asks: ['q'], errors: [] } });
    const second = await runs();
    expect(get.mock.calls[1]).toEqual(KNOWN('t1'));
    expect(second).toEqual({ token: 't2', runs: [came('n', 'running'), came('a', 'stopped'), row('b', 'stopped')], asks: ['q'], errors: [] });
    expect(second.runs[2]).toBe(first.runs[1]);
    expect(first.runs).toEqual([row('a', 'running'), row('b', 'stopped')]);        // the old answer is not touched
    get.mockResolvedValueOnce({ data: { token: 't2', unchanged: true } });
    expect(await runs()).toBe(second);
    expect(get.mock.calls[2]).toEqual(KNOWN('t2'));
  });

  it('asks for the whole answer when the difference does not fit', async () => {
    get.mockResolvedValueOnce(whole('t1', row('a', 'x')));
    await runs();
    get.mockResolvedValueOnce({ data: { token: 't2', since: 't1', ids: ['a', 'lost'], changed: table(), asks: [], errors: [] } })
      .mockResolvedValueOnce(whole('t3', row('a', 'x'), row('lost', 'x')));
    expect((await runs()).runs).toHaveLength(2);
    expect(get.mock.calls[2]).toEqual(WHOLE);
  });

  it('a backend that restarted sends the whole answer; one without tokens is always read whole', async () => {
    get.mockResolvedValueOnce(whole('t1', row('a', 'x')));
    await runs();
    get.mockResolvedValueOnce(whole(undefined, row('z', 'x')));
    expect((await runs()).runs).toEqual([row('z', 'x')]);
    get.mockResolvedValueOnce(whole(undefined, row('z', 'y')));
    await runs();
    expect(get.mock.calls[2]).toEqual(WHOLE);
  });

  it('makes the rows of a table: repeated values, parts, and what a row does not say', async () => {
    get.mockResolvedValueOnce({ data: { token: 't1', asks: [], errors: [], table: { n: 2,
      cols: { dispatch_id: ['a', 'b'], hive: [0, 0], stage: [0, 1], needs_person: [false, null], 'result.ended_at': ['T', null],
        'result.work.human.said': [2, null], 'settle.settled.at': [null, 'S'], 'funnel.current': ['land', null], dispatched_from: [null, 's1'] },
      same: { hive: ['box'], stage: ['running', 'accepted'] } } } });
    const { runs: [a, b] } = await runs() as unknown as { runs: SwarmOutRun[] };
    expect(a).toMatchObject({ dispatch_id: 'a', hive: 'box', stage: 'running', needs_person: false, owner_session: null, why: null,
      funnel: { current: 'land', gates: [], ask: null, reruns: 0 } });
    expect(a.result).toEqual({ ended_at: 'T', active_s: null, tokens: null, cost_usd: null, pipeline: null,
      work: { repos: null, files: [], human: { answered_questions: 0, said: 2 } } });
    expect(b.settle).toEqual({ why_not: [], settled: { at: 'S' } });
    expect(b).not.toHaveProperty('result');
    // a row that does not know of owners: the session that sent it answers (runsPoll.answersFor)
    expect(b).toMatchObject({ dispatched_from: 's1' });
    expect(b.owner_session).toBeUndefined();
  });

  it('a backend from before the table sends rows, whole and changed', async () => {
    const { mergeRuns } = await import('../swarmOut');
    const base = { runs: [row('a', '1')], asks: [], errors: [], token: 't1' } as never;
    const got = mergeRuns(base, { since: 't1', token: 't2', ids: ['b', 'a'], changed: [row('b', '1')], asks: [], errors: [] } as never);
    expect(got?.runs.map((r) => r.dispatch_id)).toEqual(['b', 'a']);
  });
});
