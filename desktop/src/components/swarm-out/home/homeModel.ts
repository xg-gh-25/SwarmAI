/**
 * homeModel — what the Runs view of Swarm Out says, as one pure function (contract
 * docs/design/2026-12-28-swarm-out-and-settings.md, "Swarm Out"). The nav's key, the first
 * line and the lists all read ``homeOf``: what is counted is what is listed, so no two of
 * them can disagree.
 *
 *  - ``waits``: what the person has to do, one entry each: a dispatched run that waits on
 *    them (runReview.waitsOnPerson, with its questions), a question of no listed run that is
 *    theirs (../waits), a pipeline run of this machine that asks or that they stopped, and
 *    Swarm Out's own conversation when it asks.
 *  - ``tasks``: the pieces of work with a live run (../runGroups boardPieces), the ones with
 *    something at work first; a run whose question is in ``waits`` does not repeat it.
 *  - ``chats``: the pipeline runs a chat on this machine drives now, and ``still`` those that
 *    stand still without waiting on the person (Swarm takes them on).
 *  - ``counts``: runs, never tasks. ``running`` is at work now (on a Hive or in a chat).
 *
 * ``rows`` are this machine's pipeline runs (layout/pipelineRows), null while not read.
 *
 * Exports: homeOf, localRows, waitsHere, Home, HomeInput, HomeCounts, Wait
 */
import type { DispatchPlanView, SwarmOutAsk, SwarmOutRun, SwarmOutRuns } from '../../../services/swarmOut';
import type { PipelineAnalytics } from '../../../services/pipelines';
import { allRows, type PipelineRow } from '../../layout/pipelineRows';
import { tasksOf, type RowState, type TaskView } from '../list/taskModel';
import { boardPieces, type BoardPieces } from '../runGroups';
import { boardParts, stageOf } from '../runReview';
import { askWaitsOnPerson, waitingUnasked } from '../waits';

/** The stop reason of a run the person stopped (backend routers/pipelines ``user_stop``). */
const USER_STOP = 'user_stop';

export type Wait =
  /** ``unasked``: its Hive says it waits, the question has not reached here */
  | { kind: 'run'; key: string; run: SwarmOutRun; asks: SwarmOutAsk[]; unasked: boolean }
  | { kind: 'ask'; key: string; ask: SwarmOutAsk }
  | { kind: 'local'; key: string; row: PipelineRow }
  | { kind: 'chat'; key: string };

export interface HomeCounts {
  waiting: number; running: number;
  /** of the running ones: on a Hive, in a chat on this machine */
  onHive: number; inChats: number;
  /** back and reviewed or merged by Swarm; what else Swarm sees to (a question it answers, a
   *  stop it looks into); stopped with nobody on it; not sent, waiting for others */
  review: number; swarm: number; stopped: number; others: number;
}

export interface HomeInput {
  data: SwarmOutRuns | null;
  /** the plan documents (they add what has not been sent); null: not read */
  plans: DispatchPlanView[] | null;
  rows: PipelineRow[] | null;
  /** Swarm Out's own conversation waits on the person */
  itsChat: boolean;
  now: number;
}

export interface Home {
  /** everything counted was read: only then may the page say "nothing" */
  known: boolean;
  waits: Wait[];
  tasks: TaskView[];
  chats: PipelineRow[];
  still: PipelineRow[];
  /** questions to handle on the Hive's own page: no more counted, still shown */
  refused: SwarmOutAsk[];
  /** answered from here, of no listed run: one line each until the Hive took it */
  answered: SwarmOutAsk[];
  pieces: BoardPieces;
  counts: HomeCounts;
}

/** This machine's pipeline runs; null while they were not read. */
export function localRows(a: PipelineAnalytics | null | undefined): PipelineRow[] | null {
  return a ? allRows(a.byProject, []) : null;
}

/** Does a pipeline run of this machine wait on the person: it asks, or they stopped it (to
 *  resume or drop). Any other stopped, idle or dropped run is Swarm's to carry (backend
 *  attention_authority._collect_run_work). */
export const waitsHere = (r: PipelineRow): boolean =>
  r.task === 'answer' || (r.stage === 'stopped' && r.local?.checkpointReason === USER_STOP);

const keyOf = (a: { hive_id: string; session_id: string | null }) => `${a.hive_id}/${a.session_id}`;

export function homeOf({ data, plans, rows, itsChat, now }: HomeInput): Home {
  const runs = data?.runs ?? [], asks = data?.asks ?? [];
  const pieces = boardPieces({ ...boardParts(runs, asks, now), all: runs, plans, asks, now });
  const unasked = new Set(data ? waitingUnasked(data).map((r) => r.dispatch_id) : []);
  const busy = (t: TaskView) => (t.rows.some((x) => x.state === 'run') ? 0 : 1);
  const tasks = tasksOf(pieces.running, asks)
    .map((t) => (t.rows.some((x) => x.state === 'you') ? lifted(t) : t))
    .map((t, i) => ({ t, i })).sort((a, b) => busy(a.t) - busy(b.t) || a.i - b.i).map((x) => x.t);
  const mine = tasks.flatMap((t) => t.rows).filter((x) => x.state === 'you' && x.run);
  // in the order they have waited (boardPieces puts them first), whatever task moved up since
  const order = new Map(pieces.walk.map((id, i) => [id, i]));
  mine.sort((a, b) => (order.get(a.run!.dispatch_id) ?? 0) - (order.get(b.run!.dispatch_id) ?? 0));
  const shown = new Set(mine.map((x) => keyOf(x.run!)));
  // runs that share a Hive session share its questions: the first one that asks has them, and
  // another that waits for nothing else is no second thing to do
  const asksFor = (x: (typeof mine)[number]) => stageOf(x.run!) === 'needs_answer';
  const told = new Set<string>();
  const asksOfRun = new Map([...mine.filter(asksFor), ...mine.filter((x) => !asksFor(x))].map((x) => [x,
    x.asks.filter((a) => { const k = `${a.hive_id}/${a.request_id}`; return !told.has(k) && !!told.add(k); })]));
  // no question of theirs has reached here: one session waits once
  const quiet = new Set<string>();
  const first = (r: SwarmOutRun) => { const k = r.session_id ? keyOf(r) : r.dispatch_id; return !quiet.has(k) && !!quiet.add(k); };
  const own = mine.map((x) => ({ x, asks: asksOfRun.get(x) ?? [] })).filter(({ x, asks: left }) => left.length > 0 || !asksFor(x) || (!x.asks.length && first(x.run!)));
  const listed = new Set(runs.filter((r) => r.session_id).map(keyOf));
  const local = rows ?? [];
  const waits: Wait[] = [
    ...own.map(({ x, asks: mineAsks }): Wait => ({ kind: 'run', key: x.run!.dispatch_id, run: x.run!, asks: mineAsks, unasked: unasked.has(x.run!.dispatch_id) })),
    ...asks.filter((a) => askWaitsOnPerson(a, runs) && !shown.has(keyOf(a))).map((ask): Wait => ({ kind: 'ask', key: `${ask.hive_id}/${ask.request_id}`, ask })),
    ...local.filter(waitsHere).map((row): Wait => ({ kind: 'local', key: row.key, row })),
    ...(itsChat ? [{ kind: 'chat', key: 'chat' } as Wait] : []),
  ];
  const chats = local.filter((r) => r.stage === 'running').sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt));
  const n = (...states: RowState[]) => tasks.reduce((sum, t) => sum + t.rows.filter((x) => states.includes(x.state)).length, 0);
  const onHive = n('run');
  return {
    known: data !== null && rows !== null,
    waits, tasks, chats,
    still: local.filter((r) => r.stage !== 'running' && r.stage !== 'done' && !waitsHere(r)),
    refused: asks.filter((a) => a.refused && !listed.has(keyOf(a))),
    answered: (data?.answered ?? []).filter((a) => !listed.has(keyOf(a))),
    pieces,
    counts: { waiting: waits.length, running: onHive + chats.length, onHive, inChats: chats.length,
      review: n('review'), swarm: n('asked', 'checking'), stopped: n('stopped'), others: n('waits', 'ready') },
  };
}

/** The task with what it asks of the person taken out from under its rows. */
function lifted(t: TaskView): TaskView {
  const up = <X extends { state: RowState }>(x: X): X => (x.state === 'you' ? { ...x, above: true } : x);
  return { ...t, rows: t.rows.map(up), steps: t.steps.map((s) => ({ ...s, rows: s.rows.map(up) })) };
}
