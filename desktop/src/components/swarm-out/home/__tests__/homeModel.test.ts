/**
 * homeModel — what the Runs view says (../homeModel). Questions, one per rule:
 *  - is each thing that waits on the person counted and listed once: a run with two questions,
 *    a plan with two waiting runs, a question of no listed run, a pipeline of this machine that
 *    asks or that they stopped, Swarm Out's own conversation;
 *  - is nothing counted that is not theirs: a refused question, one Swarm answers, one of a
 *    closed run, a stopped run or pipeline Swarm takes on;
 *  - does "running" count runs (every run of a plan, and the pipelines in chats), not tasks,
 *    and is what is back or stopped counted under what it is;
 *  - is the count the same with and without the plan documents (the nav has none);
 *  - is it known only once both answers were read;
 *  - are the tasks with something at work first, and what waits in the order it has waited?
 */
import { describe, expect, it } from 'vitest';
import type { DispatchPlanView, SwarmOutRuns } from '../../../../services/swarmOut';
import { NOW, at, ghost, pkg, plan, run } from '../../list/__tests__/testRuns';
import { homeOf, localRows, waitsHere, type Wait } from '../homeModel';
import { analytics, answer, ask, asking, local, localAsks, localDone, localStopped, one } from './homeRuns';

const of = (data: SwarmOutRuns | null, over: { plans?: DispatchPlanView[] | null; rows?: ReturnType<typeof localRows>; itsChat?: boolean } = {}) =>
  homeOf({ data, plans: null, rows: [], itsChat: false, now: NOW, ...over });
const said = (w: Wait[]) => w.map((x) => `${x.kind}:${x.key}`);

describe('what waits on the person', () => {
  it('a run with two questions is one thing to do, with both questions', () => {
    const r = asking('a');
    const h = of(answer([r], [ask(r), ask(r, { request_id: 'q2' })]));
    expect(h.counts.waiting).toBe(1);
    expect(h.waits).toHaveLength(1);
    expect(h.waits[0].kind === 'run' && h.waits[0].asks.map((a) => a.request_id)).toEqual(['q-a', 'q2']);
  });

  it('two waiting runs of one plan are two, whatever the number of tasks', () => {
    const w = (wp: string, min: number) => run(wp, 'needs_answer', { state: 'waiting', needs_person: true, sent_at: at(min) });
    const h = of(answer([w('W1', 20), w('W2', 90), run('W3', 'running')]));
    expect(h.tasks).toHaveLength(1);
    expect([h.counts.waiting, h.counts.running]).toEqual([2, 1]);
  });

  it('a question of no listed run, a pipeline here that asks or that they stopped, and the chat beside', () => {
    const loose = ask(one('gone', 'running', { session_id: 'elsewhere' }));
    const rows = localRows(analytics({ P: [localAsks('ask'), localStopped('stop'), localStopped('lost', 'session_lost'), local('drop', { status: 'abandoned', needsYou: true }), local('go')] }));
    const h = of(answer([], [loose]), { rows, itsChat: true });
    expect(said(h.waits)).toEqual(['ask:h1/q-gone', 'local:ask', 'local:stop', 'chat:chat']);
    expect(h.counts.waiting).toBe(4);
    // the run whose chat closed and the dropped one are Swarm's to carry: shown, not counted
    expect(h.still.map((r) => r.key)).toEqual(['lost', 'drop']);
    expect(h.still.some(waitsHere)).toBe(false);
  });

  it('not a refused question, nor one Swarm answers, nor one of a closed run', () => {
    const mine = one('m', 'needs_answer', { state: 'waiting', needs_person: false });
    const shut = one('c', 'closed', { state: 'stopped' });
    const h = of(answer([mine, shut], [ask(mine), ask(shut), ask(one('x', 'running'), { refused: true })]));
    expect(h.counts.waiting).toBe(0);
    expect(h.refused.map((a) => a.request_id)).toEqual(['q-x']);              // still shown, to settle on its Hive's page
    expect(h.counts.swarm).toBe(1);
  });

  it('a run whose session no one answers for: its question is the person\'s; two runs of one session both the agent\'s are not', () => {
    const r = one('n', 'needs_answer', { state: 'waiting', needs_person: null });
    expect(of(answer([r], [ask(r)])).counts.waiting).toBe(1);
    const a = one('a', 'needs_answer', { needs_person: false, session_id: 'same' }), b = one('b', 'running', { needs_person: false, session_id: 'same' });
    expect(of(answer([a, b], [ask(a)])).counts.waiting).toBe(0);
  });

  it('two runs of one Hive session: their question is one thing to do, with the run that asks', () => {
    const a = asking('a', { session_id: 'same' }), b = asking('b', { session_id: 'same' });
    const both = of(answer([a, b], [ask(a)]));
    expect(both.waits.map((w) => w.kind === 'run' && w.asks.length)).toEqual([1]);
    expect(both.counts.waiting).toBe(1);
    // the other one waits for a decision of its own: that is a second thing, without the question
    const c = one('c', 'awaiting', { needs_person: true, session_id: 'same' });
    const two = of(answer([c, a], [ask(a)]));
    expect(Object.fromEntries(two.waits.map((w) => [w.key, w.kind === 'run' && w.asks.length]))).toEqual({ a: 1, c: 0 });
  });

  it('two runs of one session that wait with no question here are one thing to do; two sessions are two', () => {
    const a = asking('a', { session_id: 'same' }), b = asking('b', { session_id: 'same' });
    expect(of(answer([a, b])).counts.waiting).toBe(1);
    expect(of(answer([asking('a'), asking('b')])).counts.waiting).toBe(2);
    expect(of(answer([asking('a', { session_id: null }), asking('b', { session_id: null })])).counts.waiting).toBe(2);
  });

  it('a run its Hive says waits, with no question here, says so; a stuck one waits once', () => {
    const h = of(answer([asking('u'), one('s', 'running', { stuck: true, needs_person: true })]));
    expect(h.waits.map((w) => w.kind === 'run' && [w.key, w.unasked])).toEqual(expect.arrayContaining([['u', true], ['s', false]]));
    expect(h.counts.waiting).toBe(2);
  });

  it('an answer sent from here for a run that is not listed is kept in sight, not counted', () => {
    const h = of(answer([], [], { answered: [ask(one('z', 'running'), { phase: 'taken' })] }));
    expect(h.answered.map((a) => a.request_id)).toEqual(['q-z']);
    expect(h.counts.waiting).toBe(0);
  });

  it('is in the order it has waited, whichever task moved up', () => {
    // the plan has something at work, so its card is first; its question came later
    const h = of(answer([run('W1', 'needs_answer', { state: 'waiting', needs_person: true, sent_at: at(5) }), run('W2', 'running'), asking('old', { sent_at: at(400) })]));
    expect(h.tasks.map((t) => t.rows.length)).toEqual([2, 1]);
    expect(h.waits.map((w) => w.key)).toEqual(['so_W1', 'old'].sort((a, b) => h.pieces.walk.indexOf(a) - h.pieces.walk.indexOf(b)));
  });
});

describe('what runs', () => {
  it('counts every run at work, on a Hive or in a chat; what is back or stopped is not running', () => {
    const rows = localRows(analytics({ P: [local('l1'), local('l2'), localDone('l3', 30)] }));
    const h = of(answer([run('W1', 'running'), run('W2', 'running'), run('W3', 'awaiting'), one('b', 'stopped', { needs_person: false }), one('d', 'accepted')]), { rows });
    expect(h.counts).toEqual({ waiting: 0, running: 4, onHive: 2, inChats: 2, review: 1, swarm: 1, stopped: 0, others: 0 });
    expect(h.chats.map((r) => r.key).sort()).toEqual(['l1', 'l2']);
  });

  it('is the same with and without the plan documents; what was not sent is known only from them', () => {
    const runs = [run('W1', 'running'), run('W2', 'needs_answer', { state: 'waiting', needs_person: true })];
    const doc = plan([pkg('W1'), pkg('W2'), ghost('W3', ['W1'])]);
    const bare = of(answer(runs)).counts, full = of(answer(runs), { plans: [doc] }).counts;
    expect([full.waiting, full.running]).toEqual([bare.waiting, bare.running]);
    expect([bare.others, full.others]).toEqual([0, 1]);
  });

  it('a run from before stages is counted by its state; an unknown one neither runs nor waits', () => {
    const old = (state: string) => one('o', 'running', { stage: undefined, state, state_reason: 'x', needs_person: undefined } as never);
    expect(of(answer([old('running')])).counts.running).toBe(1);
    expect(of(answer([old('waiting')])).counts.waiting).toBe(1);
    expect(of(answer([old('unknown')])).counts).toMatchObject({ running: 0, waiting: 0 });
  });

  it('a task with something at work is first', () => {
    const h = of(answer([one('back', 'awaiting', { sent_at: at(1) }), one('go', 'running', { sent_at: at(500) })]));
    expect(h.tasks.map((t) => t.key)).toEqual(['go', 'back']);
  });

  it('a waiting run marks its row as asked above, so its question is on the page once', () => {
    const r = asking('a');
    const row = of(answer([r], [ask(r)])).tasks[0].rows[0];
    expect([row.state, row.above]).toEqual(['you', true]);
  });
});

describe('what is known', () => {
  it('only when the runs and this machine\'s pipelines were both read', () => {
    expect(of(null).known).toBe(false);
    expect(of(answer([]), { rows: localRows(undefined) }).known).toBe(false);
    expect(of(answer([])).known).toBe(true);
    // what is known so far is still counted
    expect(of(null, { rows: localRows(analytics({ P: [localAsks('ask')] })) }).counts.waiting).toBe(1);
  });
});
