/**
 * One piece of work sent out and its runs, as the shared list draws them (contract
 * docs/design/2026-12-28-swarm-out-and-settings.md, "One task, many runs"). Pure: built from
 * the board's own groups (../runGroups), so the Swarm Out page, the Canvas and a chat's plan
 * card say the same about the same run; nothing about a run or its order is decided here
 * that the backend did not say.
 *
 *  - A run's number is its place in the plan as written: a plan that gets more runs keeps
 *    the numbers it had.
 *  - Steps exist only when some run waits for another: a step is a rank of the plan's
 *    ``layer``, and ``after`` are the numbers it waits for.
 *  - MOVES: the states whose way is drawn (every run that went out and has not ended); every
 *    other state is one line.
 *
 * Exports: TaskView, TaskRow, TaskStep, RowState, WayStep, MOVES, taskOfGroup,
 * taskOfPlan, taskOfDone, wayOfRun, tasksOf, tallyOf, numberRanges, minutesOf
 */
import type { DispatchPlanPackage, DispatchPlanView, SwarmOutAsk, SwarmOutRun } from '../../../services/swarmOut';
import { compareWp, groupKey, groupOf, isDroppedItem, shownTitle, type DonePiece, type GroupItem, type Piece, type RunGroup } from '../runGroups';
import { asksOf, boardParts, stageOf, waitsOnPerson } from '../runReview';
import { displayTitle } from '../title';
import { dispatchTrack } from '../track';
import { runTime } from '../where';

export type RowState =
  /** waits for the person; runs on its Hive; asked something Swarm answers; is back and
   *  reviewed or merged by Swarm; stopped and Swarm looks into it; stopped with nobody on it */
  | 'you' | 'run' | 'asked' | 'review' | 'checking' | 'stopped'
  /** ended: merged, done with nothing to merge, discarded on purpose, closed any other way */
  | 'merged' | 'done' | 'dropped' | 'closed'
  /** not sent: waits for others, can go, never will; sent with no row here */
  | 'waits' | 'ready' | 'never' | 'sent';

/** The states whose way is drawn. */
export const MOVES: readonly RowState[] = ['you', 'run', 'asked', 'review', 'checking', 'stopped'];

export type WayStep = 'sent' | 'hive' | 'back' | 'review' | 'merge';

export interface TaskRow {
  /** one per package from before it goes out until it ended (a second live try of the same
   *  package adds its dispatch) */
  key: string;
  n: number;
  title: string;
  state: RowState;
  run: SwarmOutRun | null;
  pkg: DispatchPlanPackage | null;
  /** which try this is (1: the first) */
  attempt: number;
  /** the numbers it waits for (not done yet when it is not sent) */
  after: number[];
  /** the runs it was sent ahead of, and those that closed after it was sent */
  early: number[]; closedLater: number[];
  /** where it stands on its way; null when it is one line */
  way: { steps: WayStep[]; at: number } | null;
  asks: SwarmOutAsk[];
  /** what it asks of the person is shown above the list, by the page: not again under the row */
  above?: boolean;
  /** of a row that is no Hive run (a pipeline of this machine): its own word and minutes */
  word?: string; minutes?: number | null;
}

export interface TaskStep { rows: TaskRow[]; after: number[]; met: boolean }

export interface TaskView {
  key: string;
  /** null: a plan or Swarm Run whose name was not read (never its id) */
  title: string | null;
  /** the plan or Swarm Run document; null for one run of neither, or while it is not read */
  plan: DispatchPlanView | null;
  /** a Swarm Run without its document: its name is read by this id */
  runId?: string;
  rows: TaskRow[];
  /** one step without a heading when nothing waits for anything */
  steps: TaskStep[];
  ordered: boolean;
}

const WAY: WayStep[] = ['sent', 'hive', 'back', 'review', 'merge'];

function wayOf(r: SwarmOutRun): { steps: WayStep[]; at: number } {
  const steps = r.project_agent && r.project_agent.returns !== 'commits' ? WAY.slice(0, 4) : WAY;
  const { at } = dispatchTrack(r);
  const step: WayStep = at === 'sent' ? 'sent' : at === 'on_hive' ? 'hive'
    : at === 'return' ? (r.funnel?.current === 'review' ? 'review' : 'back') : 'merge';
  return { steps, at: Math.min(WAY.indexOf(step), steps.length - 1) };
}

/** Where one run stands on its way, its last step passed once it is accepted; null for one
 *  that was closed: it goes nowhere. */
export function wayOfRun(r: SwarmOutRun): { steps: WayStep[]; at: number; state: RowState } | null {
  const stage = stageOf(r);
  if (stage === 'closed') return null;
  const way = wayOf(r);
  return stage === 'accepted' ? { steps: way.steps, at: way.steps.length, state: endedState(r) } : { ...way, state: liveState(r, waitsOnPerson(r)) };
}

function liveState(r: SwarmOutRun, you: boolean): RowState {
  if (you) return 'you';
  const stage = stageOf(r);
  if (stage === 'running') return 'run';
  if (stage === 'needs_answer') return 'asked';
  if (stage === 'awaiting' || r.funnel?.current) return 'review';
  return dispatchTrack(r).kind === 'stop' ? 'stopped' : 'checking';
}

const endedState = (r: SwarmOutRun): RowState => (stageOf(r) !== 'accepted' ? (r.why === 'discarded' ? 'dropped' : 'closed')
  : r.settle?.code === 'landed' ? 'merged' : 'done');

function rowState(x: GroupItem): RowState {
  if (x.kind === 'run') return liveState(x.run, x.you);
  if (x.kind === 'ghost') return isDroppedItem(x) || x.pkg.state === 'upstream_closed' ? 'never' : x.pkg.state === 'ready' ? 'ready' : 'waits';
  // listed among what ended without having gone out: its plan is finished without it
  if (!x.run && x.pkg && !x.pkg.sent) return 'never';
  if (x.mark === 'open') return 'sent';
  if (x.mark === 'ok') return x.run ? (x.run.settle?.code === 'landed' ? 'merged' : 'done') : x.pkg?.returns === 'commits' ? 'merged' : 'done';
  return isDroppedItem(x) ? 'dropped' : 'closed';
}

/** A group of the board as a task. */
export function taskOfGroup(g: RunGroup, asks: SwarmOutAsk[] = []): TaskView {
  const pkgs = g.plan?.packages ?? [];
  const num = new Map(pkgs.map((p, i) => [p.wp, i + 1]));
  // without the document: by package id, so who waits for the person moves no number
  for (const wp of g.items.map((x) => x.wp).sort(compareWp)) if (!num.has(wp)) num.set(wp, num.size + 1);
  const seen = new Set<string>();
  const nums = (wps: string[] | undefined) => (wps ?? []).map((w) => num.get(w)).filter((n): n is number => n != null).sort((a, b) => a - b);
  const rows = g.items.map((x): TaskRow => {
    const run = x.kind === 'ghost' ? null : x.run;
    const state = rowState(x);
    const waits = x.pkg && !x.pkg.sent ? x.pkg.waits_for ?? x.pkg.closed_upstream : x.pkg?.after;
    const key = seen.has(x.wp) && run ? `${x.wp}/${run.dispatch_id}` : x.wp;
    seen.add(x.wp);
    return {
      key,
      n: num.get(x.wp) as number, title: shownTitle(x.kind === 'run' ? x.run.title : x.title, x.wp), state, run, pkg: x.pkg,
      attempt: x.kind === 'run' ? x.attempt : Math.max(1, x.pkg?.attempts?.length ?? 1),
      after: nums(waits), early: nums(x.pkg?.early), closedLater: nums(x.pkg?.closed_later),
      way: run && MOVES.includes(state) ? wayOf(run) : null,
      asks: run && state === 'you' ? asksOf(run, asks) : [],
    };
  }).sort((a, b) => a.n - b.n || a.attempt - b.attempt);
  return {
    key: g.key, title: g.plan ? displayTitle(g.plan.title) : null, plan: g.plan, rows, ...stepsOf(rows),
    ...(g.kind === 'run' && !g.plan ? { runId: g.id } : {}),
  };
}

function stepsOf(rows: TaskRow[]): { steps: TaskStep[]; ordered: boolean } {
  const ordered = rows.some((r) => (r.pkg?.after.length ?? 0) > 0);
  if (!ordered) return { steps: [{ rows, after: [], met: true }], ordered };
  const layers = [...new Set(rows.map((r) => r.pkg?.layer ?? 0))].sort((a, b) => a - b);
  const wpNum = new Map(rows.map((r) => [r.pkg?.wp, r.n]));
  const ended = new Set(rows.filter((r) => r.state === 'merged' || r.state === 'done').map((r) => r.n));
  return {
    ordered,
    steps: layers.map((l) => {
      const mine = rows.filter((r) => (r.pkg?.layer ?? 0) === l);
      const after = [...new Set(mine.flatMap((r) => (r.pkg?.after ?? []).map((w) => wpNum.get(w)).filter((n): n is number => n != null)))].sort((a, b) => a - b);
      return { rows: mine, after, met: after.every((n) => ended.has(n)) };
    }),
  };
}

/** One live run of no plan (or the one run of a plan of one). */
function taskOfRun(r: SwarmOutRun, you: boolean, asks: SwarmOutAsk[] = [], over: { key?: string; attempt?: number; wp?: string } = {}): TaskView {
  const state = liveState(r, you);
  const title = shownTitle(r.title, over.wp ?? r.wp);
  const row: TaskRow = {
    key: over.wp ?? r.wp ?? r.dispatch_id, n: 1, title, state, run: r, pkg: null, attempt: over.attempt ?? 1, after: [], early: [], closedLater: [],
    way: wayOf(r), asks: you ? asksOf(r, asks) : [],
  };
  return { key: over.key ?? r.dispatch_id, title, plan: null, rows: [row], steps: [{ rows: [row], after: [], met: true }], ordered: false };
}

/** The board's pieces that run, as tasks. */
export function tasksOf(running: Piece[], asks: SwarmOutAsk[]): TaskView[] {
  return running.map((p) => (p.kind === 'group' ? taskOfGroup(p.group, asks)
    : taskOfRun(p.run, p.you, asks, { key: p.key, attempt: p.attempt, wp: p.wp })));
}

/** A plan read on its own (a chat's plan card) with the runs answer. */
export function taskOfPlan(plan: DispatchPlanView, runs: SwarmOutRun[], asks: SwarmOutAsk[], now: number): TaskView {
  return taskOfKey(`${plan.kind === 'run' ? 'run' : 'plan'}:${plan.plan}`, plan, runs, asks, now);
}

/** A Swarm Run whose plan could not be read: its children, in no order. */
export function taskOfSwarmRun(runId: string, runs: SwarmOutRun[], asks: SwarmOutAsk[], now: number): TaskView {
  return taskOfKey(`run:${runId}`, null, runs.map((r) => (r.parent_run === runId ? { ...r, plan: null } : r)), asks, now);
}

function taskOfKey(key: string, plan: DispatchPlanView | null, runs: SwarmOutRun[], asks: SwarmOutAsk[], now: number): TaskView {
  const rows = runs.filter((r) => groupKey(r) === key);
  const { live, you } = boardParts(rows, asks, now);
  return taskOfGroup(groupOf(key, rows, plan, new Set(live.map((r) => r.dispatch_id)), you, runs, asks), asks);
}

/** A piece of what was done (../runGroups DonePiece). */
export function taskOfDone(p: DonePiece): TaskView {
  if (p.kind === 'run') {
    const title = shownTitle(p.run.title, p.run.wp);
    const row: TaskRow = { key: p.run.dispatch_id, n: 1, title, state: endedState(p.run), run: p.run, pkg: null, attempt: 1,
      after: [], early: [], closedLater: [], way: null, asks: [] };
    return { key: p.key, title, plan: p.plan, rows: [row], steps: [{ rows: [row], after: [], met: true }], ordered: false };
  }
  if (p.kind === 'local') {
    const row: TaskRow = { key: p.key, n: 1, title: p.title, state: p.ended, run: null, pkg: null, attempt: 1, after: [], early: [], closedLater: [],
      way: null, asks: [], word: p.word, minutes: p.minutes };
    return { key: p.key, title: p.title, plan: null, rows: [row], steps: [{ rows: [row], after: [], met: true }], ordered: false };
  }
  const items: GroupItem[] = p.kind === 'line' ? [p.item] : p.lines;
  return taskOfGroup({ key: p.key, kind: 'plan', id: p.plan.plan, plan: p.plan, items, you: false, done: 0, total: 0, dropped: 0, changedAt: p.endAt });
}

const TALLY: RowState[] = ['you', 'stopped', 'run', 'asked', 'checking', 'review', 'merged', 'done', 'ready', 'waits', 'sent', 'dropped', 'closed', 'never'];

/** How many runs are in each state, the ones that need somebody first. */
export function tallyOf(t: Pick<TaskView, 'rows'>): { state: RowState; n: number }[] {
  return TALLY.map((state) => ({ state, n: t.rows.filter((r) => r.state === state).length })).filter((x) => x.n > 0);
}

/** "2–6" for a run of three or more, single numbers otherwise. */
export function numberRanges(ns: number[], sep: string): string {
  const out: string[] = [];
  for (let i = 0; i < ns.length; i++) {
    let j = i;
    while (ns[j + 1] === ns[j] + 1) j++;
    if (j - i > 1) out.push(`${ns[i]}–${ns[j]}`); else out.push(...ns.slice(i, j + 1).map(String));
    i = j;
  }
  return out.join(sep);
}

/** The minutes a row shows: so far while it runs, else how long the Hive worked (its plan's
 *  own time when that is not known); null: nothing to show. */
export function minutesOf(x: TaskRow, now: number): number | null {
  if (x.minutes !== undefined) return x.minutes;
  if (x.run) {
    const rt = runTime(x.run, now, x.asks);
    const min = rt.phase === 'running' ? rt.min : rt.worked;
    if (min != null) return min;
  }
  return x.pkg?.sent && x.pkg.seconds != null ? Math.round(x.pkg.seconds / 60) : null;
}
