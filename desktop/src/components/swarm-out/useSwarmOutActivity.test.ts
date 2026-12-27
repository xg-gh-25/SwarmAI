/** The tab's "waiting" count is what the person can still answer here. */
import { describe, it, expect } from 'vitest';
import { activityOf } from './useSwarmOutActivity';
import type { SwarmOutRuns } from '../../services/swarmOut';

const runs = (asks: Partial<SwarmOutRuns['asks'][number]>[]): SwarmOutRuns =>
  ({ runs: [], asks: asks as SwarmOutRuns['asks'], errors: [] });

describe('activityOf', () => {
  it('does not count an ask whose answer the Hive refused', () => {
    expect(activityOf(runs([{ request_id: 'r1', refused: true }, { request_id: 'r2' }])).waiting).toBe(1);
  });
  it('counts every open ask', () => {
    expect(activityOf(runs([{ request_id: 'r1' }, { request_id: 'r2' }])).waiting).toBe(2);
  });
});

describe('an ask follows its run (design r2 T6)', () => {
  const run = (needs: boolean | null, over: Record<string, unknown> = {}) => ({
    dispatch_id: 'd1', hive_id: 'h1', session_id: 's1', stage: 'needs_answer', state: 'waiting',
    needs_person: needs, actions: [], ...over,
  }) as unknown as SwarmOutRuns['runs'][number];
  const withRun = (r: SwarmOutRuns['runs'][number], asks: Partial<SwarmOutRuns['asks'][number]>[]): SwarmOutRuns =>
    ({ runs: [r], asks: asks as SwarmOutRuns['asks'], errors: [] });

  it('does not count an ask of a run its dispatching agent answers for', () => {
    expect(activityOf(withRun(run(false), [{ request_id: 'q', hive_id: 'h1', session_id: 's1' }])).waiting).toBe(0);
  });
  it('counts an ask of a run that waits on the person, of a run no session answers for, of no listed run', () => {
    expect(activityOf(withRun(run(true), [{ request_id: 'q', hive_id: 'h1', session_id: 's1' }])).waiting).toBe(1);
    expect(activityOf(withRun(run(null), [{ request_id: 'q', hive_id: 'h1', session_id: 's1' }])).waiting).toBe(1);
    expect(activityOf(withRun(run(false), [{ request_id: 'q', hive_id: 'h1', session_id: 'other' }])).waiting).toBe(1);
  });
  it('counts a run whose answer its Hive refused once, by the run (its ask no longer counts)', () => {
    const refused = run(null, { state: 'waiting', state_reason: 'answer_refused' });
    expect(activityOf(withRun(refused, [{ request_id: 'q', hive_id: 'h1', session_id: 's1', refused: true }])).waiting).toBe(1);
  });
  it('does not count an ask of a closed run (discarded, reverted, expired): no one answers it', () => {
    expect(activityOf(withRun(run(null, { stage: 'closed', state: 'stopped' }),
      [{ request_id: 'q', hive_id: 'h1', session_id: 's1' }])).waiting).toBe(0);
  });
  it("does not count the agent's run that waits with no question mirrored", () => {
    expect(activityOf(withRun(run(false), [])).waiting).toBe(0);
    expect(activityOf(withRun(run(null), [])).waiting).toBe(1);
  });
});

describe('a stuck run (its agent was woken three times and moved nothing)', () => {
  const stuck = (over: Record<string, unknown> = {}) => ({
    dispatch_id: 'd1', hive_id: 'h1', session_id: 's1', stage: 'awaiting', state: 'stopped',
    needs_person: true, stuck: true, actions: [], project_agent: { mode: 'code-change' }, ...over,
  }) as unknown as SwarmOutRuns['runs'][number];
  const of = (r: SwarmOutRuns['runs'][number], asks: Partial<SwarmOutRuns['asks'][number]>[] = []): SwarmOutRuns =>
    ({ runs: [r], asks: asks as SwarmOutRuns['asks'], errors: [] });

  it('counts on the tab once: awaiting, still running, or waiting on a question with or without its ask here', () => {
    expect(activityOf(of(stuck())).waiting).toBe(1);
    expect(activityOf(of(stuck({ stage: 'running', state: 'running' }))).waiting).toBe(1);
    expect(activityOf(of(stuck({ stage: 'needs_answer', state: 'waiting' }))).waiting).toBe(1);
    expect(activityOf(of(stuck({ stage: 'needs_answer', state: 'waiting' }), [{ request_id: 'q', hive_id: 'h1', session_id: 's1' }])).waiting).toBe(1);
  });
});


describe('the nav count and the board', () => {
  it('a run that is back and being reviewed, landed or judged still counts as running', () => {
    const base = { hive_id: 'h', hive: 'h', session_id: 's', title: 't', origin: 'swarm-out', sent_at: new Date().toISOString() };
    const runs = [
      { ...base, dispatch_id: 'a', state: 'running', stage: 'running', needs_person: false, actions: [] },
      { ...base, dispatch_id: 'b', state: 'stopped', stage: 'awaiting', needs_person: false, actions: [] },
      { ...base, dispatch_id: 'c', state: 'stopped', stage: 'accepted', needs_person: false, actions: [] },
    ] as never[];
    expect(activityOf({ runs, asks: [], errors: [] })).toEqual({ running: 2, waiting: 0 });
    // the runs of one plan are one piece of work, as on the board
    const planned = runs.map((r) => ({ ...(r as object), plan: 'p1' })) as never[];
    expect(activityOf({ runs: planned, asks: [], errors: [] }).running).toBe(1);
    // and a plan one of whose runs waits on the person waits: it is not counted twice
    const waits = planned.map((r, i) => ({ ...(r as object), ...(i === 1 ? { stage: 'awaiting', needs_person: true } : {}) })) as never[];
    expect(activityOf({ runs: waits, asks: [], errors: [] })).toEqual({ running: 0, waiting: 1 });
  });
});
