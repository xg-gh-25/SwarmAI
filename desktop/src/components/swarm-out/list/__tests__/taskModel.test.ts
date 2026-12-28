/**
 * The shared list's model (../taskModel). Questions: does a run keep its number when its plan
 * gets more runs; are there steps only when some run waits for another, and does a step say
 * whether what it waits for is finished; is each run's state and place on its way what the
 * backend's stage and funnel say; does work with nothing to merge never show Merge?
 */
import { describe, expect, it } from 'vitest';
import type { DispatchPlanPackage, SwarmOutRun } from '../../../../services/swarmOut';
import { boardPieces } from '../../runGroups';
import { boardParts } from '../../runReview';
import { at, ghost, NOW, pkg, plan, run } from './testRuns';
import { numberRanges, tallyOf, taskOfDone, taskOfGroup, taskOfPlan, type RowState } from '../taskModel';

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
      [{ stage: 'needs_answer', state: 'waiting' }, 'asked', 'hive'],
      [{ stage: 'stopped', why: 'start_failed', session_id: null, session_unknown: true }, 'checking', 'sent'],
      [{ stage: 'stopped', why: 'crashed' }, 'checking', 'hive'],
      [{ stage: 'stopped', why: 'crashed', needs_person: null }, 'closed', null],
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

  it('a run keeps its row from before it goes out until it ended, and two live tries are two rows', () => {
    const pk = [pkg('W1'), pkg('W2')];
    const key = (rows: SwarmOutRun[]) => view(pk, rows).rows.filter((r) => r.n === 1).map((r) => r.key);
    expect(key([run('W1', 'running'), run('W2', 'running')])).toEqual(key([run('W1', 'accepted'), run('W2', 'running')]));
    const two = view(pk, [run('W1', 'running', { sent_at: at(5), dispatch_id: 'so_b' }), run('W1', 'running'), run('W2', 'running')]).rows;
    expect(new Set(two.map((r) => r.key)).size).toBe(3);
    expect(two.filter((r) => r.n === 1)).toHaveLength(2);
  });

  it('without the plan document the number does not follow who waits, and the title is never an id', () => {
    const rows = (you: string) => ['W1', 'W2', 'W3'].map((w) => (w === you ? run(w, 'needs_answer', { needs_person: true, state: 'waiting' }) : run(w, 'running')));
    const of = (you: string) => {
      const all = rows(you);
      const [p] = boardPieces({ ...boardParts(all, [], NOW), all, plans: null, now: NOW }).running;
      const t = taskOfGroup((p as Extract<typeof p, { kind: 'group' }>).group);
      expect(t.title).toBeNull();
      return Object.fromEntries(t.rows.map((r) => [r.title, r.n]));
    };
    expect(of('W3')).toEqual(of('none'));
  });

  it('a run a finished plan never sent did not end: it will not run', () => {
    const all = [run('W1', 'accepted')];
    const doc = { ...plan([pkg('W1', { state: 'done' }), ghost('W2', [], { state: 'ready', layer: 0 })]), done: true };
    const [p] = boardPieces({ ...boardParts(all, [], NOW), all, plans: [doc], now: NOW }).done;
    expect(taskOfDone(p).rows.map((r) => r.state)).toEqual(['merged', 'never']);
  });
});
