/**
 * boardPieces — the pieces of work every list of Swarm Out is made from (runGroups), and the
 * words of a run's title, outcome and plan (the Runs view that draws them:
 * home/__tests__/runsView.test.tsx; the shared list: list/__tests__).
 *
 * Questions:
 *  - does "running" hold only pieces with a live run: a plan whose packages all ended is done
 *    (finished or not), a plan with only unsent packages is on the folded line, 12 pieces with
 *    one live run count 1?
 *  - does each run and plan land in exactly one place: a plan on the folded line keeps its
 *    ended runs in the done list, a package sent with no run here keeps its plan out of it, a
 *    closed upstream or a finished plan never holds a plan on the folded line, a live attempt
 *    is never hidden behind a newer one, two live attempts are both there, a stopped run's
 *    package, still "sent" in its plan, does not outlive its run?
 *  - is a group only its runs' ``plan`` / ``parent_run``, never a title?
 *  - are done pieces on the local day they ended, the latest first across plans and loose
 *    runs, and a package sent again one row with its count?
 *  - does the title helper strip a leading ``taskei#<uuid> `` and nothing else?
 *  - does no run-outcome label in zh.json still read 已通过 or 已关闭?
 *  - does the sentence of a run name who has it?
 *  - is a package its agent discarded, and one behind it, drawn as discarded with its reason,
 *    never red and never "for the agent to handle", unless its row says otherwise?
 */
import { describe, it, expect, beforeAll } from 'vitest';
import type { DispatchPlanPackage, DispatchPlanView, SwarmOutRun } from '../../services/swarmOut';
import i18n from '../../i18n';
import zh from '../../i18n/locales/zh.json';
import en from '../../i18n/locales/en.json';
import { boardPieces, doneDays, groupKey } from './runGroups';
import { boardParts } from './runReview';
import { displayTitle } from './title';
import { nowSentence } from './runNow';

beforeAll(async () => { await i18n.changeLanguage('en'); });

// local noon, so "today" and "yesterday" are the machine's own calendar days
const NOW = new Date(2026, 11, 24, 12, 0, 0).getTime();
const at = (min: number) => new Date(NOW - min * 60_000).toISOString();
const UUID = '0f8fad5b-d9cb-469f-a165-70867728950e';

function run(id: string, stage: NonNullable<SwarmOutRun['stage']>, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  const ended = stage === 'accepted' || stage === 'closed';
  return {
    dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `hs-${id}`, title: `task ${id}`,
    origin: 'swarm-out', sent_at: at(60),
    state: stage === 'running' ? 'running' : stage === 'needs_answer' ? 'waiting' : 'stopped', state_reason: 'idle',
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r1', profile: 'full', acceptance: 'tests', returns: 'commits' },
    result: null, stage, actions: stage === 'running' ? [{ key: 'stop', primary: true }] : [], why: null,
    settle: { code: 'none', why_not: ended ? [] : ['verdict'], settled: ended ? { at: at(30), outcome: 'passed', released: true } : null },
    dispatched_from: 'S1', owner_session: 'S1', needs_person: ended ? null : false,
    live_stage: stage === 'running' ? { run_id: `run_${id}`, stage: 'build', stages: ['plan', 'build', 'review', 'test', 'deliver'], at: null } : null,
    live_now: stage === 'running' ? { text: null, tool: 'Edit', object: 'backend/x.py', checked_at: at(1) } : null,
    ...over,
  } as SwarmOutRun;
}
/** A run that ended *min* minutes ago. */
const ended = (id: string, stage: 'accepted' | 'closed', min: number, over: Partial<SwarmOutRun> = {}) => run(id, stage, {
  sent_at: at(min + 40), end: { reason: 'completed', at: at(min) },
  result: { ended_at: at(min), active_s: 25 * 60 } as never,
  settle: { code: 'none', why_not: [], settled: { at: at(min), outcome: stage === 'accepted' ? 'passed' : 'abandoned', released: true } },
  ...over,
});
function pkg(wp: string, over: Partial<DispatchPlanPackage> = {}): DispatchPlanPackage {
  return { wp, title: `${wp} work`, after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', seconds: 600, ...over };
}
function plan(id: string, packages: DispatchPlanPackage[], over: Partial<DispatchPlanView> = {}): DispatchPlanView {
  return { kind: 'plan', plan: id, title: `Plan ${id}`, owner: 'S1', packages, layers: [packages.map((p) => p.wp)], ready: [],
    done: false, longest: { chain: [], seconds: 600 }, notes: [], text: '', updated_at: at(3 * 24 * 60 - 120), ...over };
}
const unsentPkg = (wp: string) => pkg(wp, { sent: false, state: 'ready', dispatches: 0, seconds: null });
const pieces = (rows: SwarmOutRun[], plans: DispatchPlanView[] | null) =>
  boardPieces({ ...boardParts(rows, [], NOW), all: rows, plans, now: NOW });
/** One live run, eleven plans with nothing live. */
function twelve(): { rows: SwarmOutRun[]; plans: DispatchPlanView[] } {
  const rows: SwarmOutRun[] = [run('live', 'running', { sent_at: at(101) })];
  const plans: DispatchPlanView[] = [];
  for (let i = 0; i < 6; i += 1) {                       // every package ended, the plan never finished
    const id = `pl_ended0${i}`;
    rows.push(ended(`e${i}`, 'closed', 60 + i, { plan: id, wp: 'W1', why: 'discarded' }));
    plans.push(plan(id, [pkg('W1', { state: 'closed', dispatch_id: `e${i}` })]));
  }
  for (let i = 0; i < 5; i += 1) plans.push(plan(`pl_unsent0${i}`, [unsentPkg('W1'), unsentPkg('W2')]));
  return { rows, plans };
}

describe('what counts as running', () => {
  it('a plan whose packages all ended and was not finished is done, not running', () => {
    const rows = [ended('a', 'accepted', 20, { plan: 'pl_00000001', wp: 'W1' }),
      ended('b', 'closed', 10, { plan: 'pl_00000001', wp: 'W2', why: 'discarded' })];
    const p = pieces(rows, [plan('pl_00000001', [pkg('W1', { state: 'done', dispatch_id: 'a' }), pkg('W2', { state: 'closed', dispatch_id: 'b' })])]);
    expect(p.running).toHaveLength(0);
    expect(p.done.map((x) => [x.kind, x.key])).toEqual([['plan', 'plan:pl_00000001']]);
    expect(p.unsent).toHaveLength(0);
  });

  it('a plan with only unsent packages and no live run is on the folded line, not running', () => {
    const p = pieces([], [plan('pl_00000002', [unsentPkg('W1'), unsentPkg('W2')])]);
    expect(p.running).toHaveLength(0);
    expect(p.done).toHaveLength(0);
    expect(p.unsent.map((u) => [u.plan.plan, u.wps])).toEqual([['pl_00000002', ['W1', 'W2']]]);
  });

  it('12 pieces with one live run: running is 1, six are done, five are on the folded line', () => {
    const { rows, plans } = twelve();
    const p = pieces(rows, plans);
    expect([p.running.length, p.done.length, p.unsent.length]).toEqual([1, 6, 5]);
  });

  it('a one-package plan is its run, never a group; its place in the plan is still known', () => {
    const p = pieces([run('o1', 'running', { plan: 'pl_00000003', wp: 'W1', title: 'W1 · parser' })], null);
    expect(p.running.map((x) => x.kind)).toEqual(['loose']);
    expect(p.places.get('o1')).toEqual({ plan: 'pl_00000003', wp: 'W1' });
  });
});

describe('a group is the id written at dispatch, never the title', () => {
  it('two runs with one title and two plans are two groups; runs of neither stand alone', () => {
    const r = (id: string, over: Partial<SwarmOutRun>) => run(id, 'running', { title: 'Fix login', ...over });
    const p = pieces([r('p1', { plan: 'pl_a', wp: 'W1' }), r('q1', { plan: 'pl_a', wp: 'W2' }), r('p2', { plan: 'pl_b', wp: 'W1' }), r('q2', { plan: 'pl_b', wp: 'W2' }),
      r('l1', {}), r('l2', {}), r('c1', { parent_run: 'run_c', wp: 'W1' }), r('c2', { parent_run: 'run_c', wp: 'W2' })], null);
    expect(p.running.flatMap((x) => (x.kind === 'group' ? [x.group.key] : [])).sort()).toEqual(['plan:pl_a', 'plan:pl_b', 'run:run_c']);
    expect(p.running.flatMap((x) => (x.kind === 'loose' ? [x.run.dispatch_id] : [])).sort()).toEqual(['l1', 'l2']);
    expect([...p.walk].sort()).toEqual(['c1', 'c2', 'l1', 'l2', 'p1', 'p2', 'q1', 'q2']);       // each once, none lost
    expect([groupKey({ plan: null, parent_run: null }), groupKey({ plan: 'pl_x', parent_run: null }),
      groupKey({ plan: null, parent_run: 'run_y' })]).toEqual([null, 'plan:pl_x', 'run:run_y']);
  });
});

describe('the title helper', () => {
  it('strips a leading taskei#<uuid> token and the space after it, nothing else', () => {
    expect(displayTitle(`taskei#${UUID} Fix the login`)).toBe('Fix the login');
    expect(displayTitle('Fix the login')).toBe('Fix the login');
    expect(displayTitle(`Fix taskei#${UUID} later`)).toBe(`Fix taskei#${UUID} later`);
    expect(displayTitle('taskei#1234 Fix')).toBe('taskei#1234 Fix');
    expect(displayTitle(`taskei#${UUID}Fix`)).toBe(`taskei#${UUID}Fix`);
    expect(displayTitle(`taskei#${UUID}`)).toBe(`taskei#${UUID}`);
    expect(displayTitle(`taskei#${UUID}  two spaces`)).toBe(' two spaces');
  });
});

describe('Recently done, grouped by day', () => {
  const today = new Date(NOW); today.setHours(0, 0, 0, 0);
  const minsAgo = (d: Date) => Math.round((NOW - d.getTime()) / 60000);
  const local = (daysBack: number, h: number, m = 0) => { const d = new Date(today); d.setDate(d.getDate() - daysBack); d.setHours(h, m); return minsAgo(d); };
  const rows = [
    ended('a1', 'accepted', local(0, 10)), ended('a2', 'accepted', local(0, 9)),
    ended('d1', 'closed', local(0, 8), { why: 'reverted', title: 'Revert me' }),
    // no result: the big card these open reads only the row
    ended('r1', 'closed', local(0, 7), { why: 'discarded', title: 'Same task', result: null }),
    ended('r2', 'closed', local(0, 6), { why: 'discarded', title: 'Same task', result: null }),
    ended('y1', 'accepted', local(1, 23, 30)),
    ended('o1', 'closed', local(2, 1), { why: 'expired' }),
  ];

  it('lands each piece on its local day, counts it, merges a package sent again', () => {
    const days = doneDays(pieces(rows, null).done, NOW);
    expect(days.map((d) => d.day)).toEqual([0, 1, 2].map((b) => { const d = new Date(today); d.setDate(d.getDate() - b); return d.getTime(); }));
    const [t0, t1, t2] = days;
    expect([t0.n, t0.ok.length, t0.off.length]).toEqual([5, 2, 2]);
    expect(t0.off.map((x) => [x.title, x.count])).toEqual([['Revert me', 1], ['Same task', 2]]);
    expect(t0.off[1].run?.dispatch_id).toBe('r1');                   // the latest of the two
    expect(t0.ok.map((x) => x.title)).toEqual(['task a1', 'task a2']);
    expect([t1.ok.length, t1.off.length, t2.ok.length, t2.off.length]).toEqual([1, 0, 0, 1]);
    // two pipelines of this machine with one name are two rows: neither is listed anywhere else
    const mine = (key: string, min: number) => ({ kind: 'local' as const, key, title: 'Same task', ended: 'merged' as const, word: '', minutes: 1, hint: '', endAt: NOW - min * 60_000 });
    expect(doneDays([mine('p1', 5), mine('p2', 9)], NOW)[0].ok.map((x) => x.key)).toEqual(['p1', 'p2']);
  });
});

describe('what was done, the latest first', () => {
  it('mixes done plans and loose runs by end time, each piece once', () => {
    const done = (id: string, min: number, over: Partial<SwarmOutRun> = {}) => ended(id, 'accepted', min, over);
    const p = pieces([done('l1', 10), done('l2', 30), done('p1a', 20, { plan: 'pl_00000001', wp: 'W1' }),
      done('p2a', 50, { plan: 'pl_00000002', wp: 'W1' }), done('p2b', 5, { plan: 'pl_00000002', wp: 'W2' })],
    [plan('pl_00000001', [pkg('W1', { state: 'done', dispatch_id: 'p1a' })], { done: true }),
      plan('pl_00000002', [pkg('W1', { state: 'done', dispatch_id: 'p2a' }), pkg('W2', { state: 'done', dispatch_id: 'p2b' })], { done: true }),
      // done, none of its runs here: it ended when it was last written
      plan('pl_00000003', [pkg('W1', { state: 'done', dispatch_id: 'gone1' }), pkg('W2', { state: 'done', dispatch_id: 'gone2' })], { done: true, updated_at: at(25) })]);
    expect(p.done.map((x) => [x.kind, x.key])).toEqual([
      ['plan', 'plan:pl_00000002'], ['run', 'l1'], ['run', 'plan:pl_00000001'], ['plan', 'plan:pl_00000003'], ['run', 'l2']]);
    expect(p.done[0].endAt).toBe(Date.parse(at(5)));
  });
});

describe('two outcomes, named the same everywhere', () => {
  /** every string under the given paths of a locale file */
  const strings = (loc: Record<string, unknown>, paths: string[]): [string, string][] => {
    const out: [string, string][] = [];
    const walk = (v: unknown, p: string) => {
      if (typeof v === 'string') out.push([p, v]);
      else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) walk(x, `${p}.${k}`);
    };
    for (const p of paths) walk(p.split('.').reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], loc), p);
    return out;
  };
  const OUTCOME_PATHS = ['swarmOut.review.stage', 'swarmOut.review.closed', 'swarmOut.review.cmd.accept', 'swarmOut.review.manualConfirm',
    'swarmOut.funnel.decision', 'swarmOut.group', 'swarmOut.plan', 'swarmOut.hist', 'swarmOut.cost', 'swarmOut.board',
    'swarmOut.hiveTab.readOnly', 'chat.swarmOut.plan.node'];

  it('no run-outcome label in zh.json reads 已通过 or 已关闭 (nor 通过 / 关了 for an outcome)', () => {
    const zhs = strings(zh as Record<string, unknown>, OUTCOME_PATHS);
    expect(zhs.length).toBeGreaterThan(50);
    expect(zhs.filter(([, v]) => /已通过|已关闭|关了|通过/.test(v))).toEqual([]);
    expect(zh.swarmOut.review.stage.accepted).toBe('已接受');
    expect(zh.swarmOut.review.stage.closed).toBe('已丢弃');
  });

  it('English says Accepted / Discarded, never Closed or Passed, for an outcome', () => {
    const ens = strings(en as Record<string, unknown>, OUTCOME_PATHS);
    expect(ens.filter(([, v]) => /\b[Cc]losed\b|\bPassed\b/.test(v))).toEqual([]);
    expect(en.swarmOut.review.stage.closed).toBe('Discarded');
  });
});

describe('review round 1: every run and plan in exactly one place', () => {
  it('a plan on the folded line keeps its ended runs in Recently done', () => {
    const rows = [ended('w1', 'accepted', 20, { plan: 'pl_0000000c', wp: 'W1' })];
    const p = pieces(rows, [plan('pl_0000000c', [pkg('W1', { state: 'done', dispatch_id: 'w1' }), unsentPkg('W2')])]);
    expect(p.unsent.map((u) => [u.key, u.wps, u.out])).toEqual([['plan:pl_0000000c', ['W2'], []]]);
    expect(p.done.map((x) => [x.kind, x.key])).toEqual([['run', 'w1']]);
  });

  it('a package sent whose run is not here keeps its plan out of Recently done', () => {
    const p = pieces([], [plan('pl_0000000d', [pkg('W1', { state: 'sent', dispatch_id: 'gone', stage: 'running' })], { updated_at: at(30) })]);
    expect(p.done).toHaveLength(0);
    expect(p.unsent.map((u) => [u.wps, u.out])).toEqual([[[], ['W1']]]);
  });

  it('a package whose upstream closed, or a finished plan, never holds a plan on the folded line', () => {
    const rows = [ended('u1', 'closed', 15, { plan: 'pl_0000000e', wp: 'W1', why: 'discarded' }),
      ended('f1', 'accepted', 25, { plan: 'pl_0000000f', wp: 'W1' })];
    const p = pieces(rows, [
      plan('pl_0000000e', [pkg('W1', { state: 'closed', dispatch_id: 'u1' }),
        pkg('W2', { sent: false, state: 'upstream_closed', closed_upstream: ['W1'], dispatches: 0, seconds: null, after: ['W1'] })]),
      plan('pl_0000000f', [pkg('W1', { state: 'done', dispatch_id: 'f1' }), unsentPkg('W2')], { done: true })]);
    expect(p.unsent).toHaveLength(0);
    const byKey = Object.fromEntries(p.done.map((x) => [x.key, x]));
    const marks = (k: string) => { const x = byKey[k]; return x.kind === 'plan' ? x.lines.map((l) => `${l.wp}:${l.mark}`) : []; };
    expect(marks('plan:pl_0000000e')).toEqual(['W1:off', 'W2:off']);
    expect(marks('plan:pl_0000000f')).toEqual(['W1:ok', 'W2:off']);
    const days = doneDays(p.done, NOW);
    expect([days[0].ok.length, days[0].off.length]).toEqual([1, 1]);
  });

  it('a plan with none of its runs here counts only in its 72 hours, and one with no known end not at all', () => {
    const done1 = (id: string, doneAt: string | null) => plan(id, [pkg('W1', { state: 'done', dispatch_id: `x${id}`, done_at: doneAt })], { done: true, updated_at: null });
    const p = pieces([], [done1('pl_young001', at(60)), done1('pl_old00001', at(73 * 60)), done1('pl_noend001', null)]);
    expect(p.done.map((x) => x.key)).toEqual(['plan:pl_young001']);
  });

  it('a live attempt is shown over a newer one that ended', () => {
    const older = run('a1', 'running', { plan: 'pl_00000010', wp: 'W1', sent_at: at(90) });
    const newer = ended('a2', 'closed', 10, { plan: 'pl_00000010', wp: 'W1', sent_at: at(40), why: 'discarded' });
    const p = pieces([older, newer], null);
    expect(p.running.map((x) => (x.kind === 'loose' ? x.run.dispatch_id : x.key))).toEqual(['a1']);
    expect(p.done).toHaveLength(0);
  });
});

describe('review round 2: a package\'s own state never outlives its run', () => {
  it('a stopped run past the window keeps its plan done (here: dropped with it), never on the folded line', () => {
    const old = run('s9', 'stopped', { plan: 'pl_00000011', wp: 'W1', needs_person: null, sent_at: at(80 * 60), result: { ended_at: at(79 * 60) } as never });
    const doc = plan('pl_00000011', [pkg('W1', { state: 'sent', dispatch_id: 's9' })], { updated_at: at(79 * 60) });
    expect(boardParts([old], [], NOW).live).toHaveLength(0);            // ended, past the window
    const p = boardPieces({ ...boardParts([old], [], NOW), all: [old], plans: [doc], now: NOW });
    expect(p.running).toHaveLength(0);
    expect(p.unsent).toHaveLength(0);
    expect(p.done).toHaveLength(0);
    const young = plan('pl_00000011', [pkg('W1', { state: 'sent', dispatch_id: 's9' })], { updated_at: at(60) });
    const q = boardPieces({ ...boardParts([old], [], NOW), all: [old], plans: [young], now: NOW });
    expect(q.done.map((x) => [x.kind, x.kind === 'line' ? x.item.mark : null])).toEqual([['line', 'off']]);
  });

  it('two live attempts of one package are both on the board', () => {
    const a1 = run('l1', 'awaiting', { plan: 'pl_00000012', wp: 'W1', sent_at: at(90), needs_person: true, actions: [{ key: 'accept', primary: true, variant: 'verdict' }] });
    const a2 = run('l2', 'running', { plan: 'pl_00000012', wp: 'W1', sent_at: at(20) });
    const p = pieces([a1, a2], null);
    expect(p.walk.sort()).toEqual(['l1', 'l2']);
    expect(p.running).toHaveLength(1);
  });
});

describe('review round 1: the sentence names who has the run', () => {
  const t = (k: string, o?: Record<string, unknown>) => i18n.t(k, o) as string;
  it('the agent on a stopped run, nobody on an older one, the Hive not started for one never named', () => {
    const judged = run('s1', 'stopped', { needs_person: false, result: { ended_at: at(5), active_s: 600, turns: 1 } as never, end: { reason: 'crashed', at: at(5) } });
    expect(nowSentence(t, judged, NOW)).toBe('The Hive stopped · Ended: it crashed · Agent reviewing (5 min)');
    const older = run('o1', 'awaiting', { needs_person: null, actions: [{ key: 'open_session', primary: false }], result: { ended_at: at(30), active_s: 1200, turns: 1 } as never });
    expect(nowSentence(t, older, NOW)).toBe('The Hive worked 20 min and handed it back · no session follows it; act on its card (30 min)');
    const unnamed = run('n1', 'stopped', { stage: undefined, state: 'unknown', session_id: null, session_unknown: true, needs_person: null, sent_at: at(45) });
    expect(nowSentence(t, unnamed, NOW)).toBe('Sent; its session is not known · no session follows it; act on its card (45 min)');
    expect(nowSentence(t, run('n2', 'running', { session_id: null, state: 'unknown', stage: 'running' }), NOW)).toBe('Sent, waiting for the Hive to take it');
  });
});
