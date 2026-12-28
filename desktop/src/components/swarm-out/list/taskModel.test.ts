/**
 * The shared list's model (./taskModel). Questions: does a run keep its number when its plan
 * gets more runs; are there steps only when some run waits for another, and does a step say
 * whether what it waits for is finished; is each run's state and place on its way what the
 * backend's stage and funnel say; does work with nothing to merge never show Merge?
 */
import { describe, expect, it } from 'vitest';
import type { DispatchPlanPackage, DispatchPlanView, SwarmOutRun } from '../../../services/swarmOut';
import { numberRanges, tallyOf, taskOfPlan, type RowState } from './taskModel';

const NOW = Date.parse('2026-12-28T12:00:00Z');
const at = (min: number) => new Date(NOW - min * 60_000).toISOString();

export function run(wp: string, stage: NonNullable<SwarmOutRun['stage']>, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  const done = stage === 'accepted' || stage === 'closed';
  return {
    dispatch_id: `so_${wp}`, hive_id: 'h1', hive: 'elastic', session_id: `hs-${wp}`, title: `${wp} · job ${wp}`, origin: 'swarm-out', sent_at: at(60),
    state: stage === 'running' ? 'running' : 'stopped', state_reason: 'idle', plan: 'pl_1', wp,
    project_agent: { brain: 'B', mode: 'm', revision: 'r', profile: null, acceptance: 'x', returns: 'commits' },
    result: null, stage, actions: [], why: stage === 'closed' ? 'discarded' : null,
    settle: { code: stage === 'accepted' ? 'landed' : 'none', why_not: [], settled: done ? { at: at(5), outcome: 'passed', released: true } : null },
    owner_session: 'S1', needs_person: done ? null : false, ...over,
  } as SwarmOutRun;
}
export function pkg(wp: string, over: Partial<DispatchPlanPackage> = {}): DispatchPlanPackage {
  return { wp, title: `job ${wp}`, after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', seconds: 600, dispatch_id: `so_${wp}`, ...over };
}
export const ghost = (wp: string, after: string[], over: Partial<DispatchPlanPackage> = {}) =>
  pkg(wp, { sent: false, state: 'waiting', dispatches: 0, dispatch_id: null, after, waits_for: after, layer: 1, seconds: null, task: `do ${wp}`, acceptance: `ok ${wp}`, ...over });
export function plan(packages: DispatchPlanPackage[]): DispatchPlanView {
  return { kind: 'plan', plan: 'pl_1', title: 'The work', owner: 'S1', packages, layers: [], ready: [], done: false, longest: { chain: [], seconds: 0 }, notes: [], text: '' };
}
const view = (pk: DispatchPlanPackage[], rows: SwarmOutRun[]) => taskOfPlan(plan(pk), rows, [], NOW);
const states = (pk: DispatchPlanPackage[], rows: SwarmOutRun[]) => view(pk, rows).rows.map((r) => r.state);

describe('taskModel', () => {
  it('a run is numbered by its place in the plan, and keeps it when runs are added', () => {
    const three = [pkg('W1'), pkg('W2'), ghost('W3', ['W2'])];
    const before = view(three, [run('W1', 'running'), run('W2', 'running')]);
    const after = view([...three, pkg('W4')], [run('W1', 'running'), run('W2', 'running'), run('W4', 'running')]);
    const n = (t: typeof before) => Object.fromEntries(t.rows.map((r) => [r.title, r.n]));
    expect(n(before)).toEqual({ 'job W1': 1, 'job W2': 2, 'job W3': 3 });
    expect(n(after)).toMatchObject(n(before));
    expect(n(after)['job W4']).toBe(4);
  });

  it('has steps only when a run waits for another, and says when that is finished', () => {
    expect(view([pkg('W1'), pkg('W2')], [run('W1', 'running'), run('W2', 'running')])).toMatchObject({ ordered: false, steps: [{ after: [] }] });
    const pk = [pkg('W1'), pkg('W2'), ghost('W3', ['W2'])];
    const open = view(pk, [run('W1', 'accepted'), run('W2', 'running')]);
    expect(open.ordered).toBe(true);
    expect(open.steps.map((s) => [s.rows.map((r) => r.n), s.after, s.met])).toEqual([[[1, 2], [], true], [[3], [2], false]]);
    const met = view([pkg('W1'), pkg('W2', { state: 'done' }), pkg('W3', { after: ['W2'], layer: 1 })], [run('W2', 'accepted'), run('W3', 'running')]);
    expect(met.steps[1].met).toBe(true);
  });

  it('each state is the backend\'s', () => {
    const f = (current: 'review' | 'land' | 'judge') => ({ gates: [{ key: current, state: 'now', by: 'agent', at: null, ref: null }], current, ask: null, reruns: 0 }) as SwarmOutRun['funnel'];
    const cases: [Partial<SwarmOutRun> & { stage: NonNullable<SwarmOutRun['stage']> }, RowState, string | null][] = [
      [{ stage: 'running' }, 'run', 'hive'],
      [{ stage: 'awaiting', funnel: f('review') }, 'review', 'review'],
      [{ stage: 'awaiting' }, 'review', 'back'],
      [{ stage: 'awaiting', funnel: f('land') }, 'review', 'merge'],
      [{ stage: 'needs_answer', needs_person: true, state: 'waiting' }, 'you', 'hive'],
      [{ stage: 'accepted' }, 'merged', null],
      [{ stage: 'closed' }, 'dropped', null],
    ];
    for (const [over, state, step] of cases) {
      const [row] = view([pkg('W1', { dropped: over.stage === 'closed', state: over.stage === 'closed' ? 'closed' : 'sent' }), pkg('W2')],
        [run('W1', over.stage, over), run('W2', 'running')]).rows;
      expect([row.state, row.way ? row.way.steps[row.way.at] : null], over.stage).toEqual([state, step]);
    }
  });

  it('work that brings back an answer has no Merge, and is done, not merged', () => {
    const answer = { project_agent: { brain: 'B', mode: 'm', revision: 'r', profile: null, acceptance: 'x', returns: 'answer' } } as Partial<SwarmOutRun>;
    const t = view([pkg('W1'), pkg('W2')], [run('W1', 'running', answer), run('W2', 'accepted', { ...answer, settle: { code: 'none', why_not: [], settled: { at: at(5), outcome: 'passed', released: true } } })]);
    expect(t.rows[0].way?.steps).toEqual(['sent', 'hive', 'back', 'review']);
    expect(t.rows[1].state).toBe('done');
  });

  it('a run not sent waits, is ready, or will never run', () => {
    expect(states([pkg('W1'), ghost('W2', ['W1']), ghost('W3', [], { state: 'ready', layer: 0, waits_for: [] }),
      ghost('W4', ['W1'], { state: 'upstream_closed', waits_for: undefined, closed_upstream: ['W1'], dropped: true })], [run('W1', 'running')]))
      .toEqual(['run', 'waits', 'ready', 'never']);
  });

  it('the tally counts every run once, what needs somebody first', () => {
    const t = view([pkg('W1'), pkg('W2'), ghost('W3', ['W1'])], [run('W1', 'running'), run('W2', 'needs_answer', { needs_person: true, state: 'waiting' })]);
    expect(tallyOf(t)).toEqual([{ state: 'you', n: 1 }, { state: 'run', n: 1 }, { state: 'waits', n: 1 }]);
  });

  it('numbers in a row become a range from three on', () => {
    expect(numberRanges([2, 3, 4, 5, 7, 8], ', ')).toBe('2–5, 7, 8');
    expect(numberRanges([1], ', ')).toBe('1');
  });
});
