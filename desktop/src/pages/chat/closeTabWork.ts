/**
 * What a chat tab is still doing when the person clicks its close button, and what the
 * close may do about it. Pure: ChatPage reads the inputs (the tab's streaming flags, the
 * session's background agents, its open runs) and renders the verdict.
 *
 * A session's open runs are read from the backend, by the one rule the delete route
 * refuses on (GET /api/swarm-out/sessions/{id}/open-runs, core/swarm_out_actor
 * .open_runs_of): the desktop never decides on its own reading of the runs list.
 *
 * Three kinds of work, three consequences:
 * - a response still streaming: closing stops it (the person confirms);
 * - background agents running: closing ends them, their results never come (confirm);
 * - Hive runs the session answers for and that have not settled: whoever dispatched a
 *   run lands it, and a session whose tab is closed is seen by nobody. So the tab closes
 *   only once those runs answer to the Swarm Out tab's session (the pinned tab, which
 *   never closes): ``handover``. A Swarm Run's child answers to its lead run's owner and
 *   is never handed over (moving it means moving the whole pipeline run): ``block``.
 *   With no Swarm Out session to take them (nothing sent in that tab yet): ``block``.
 *
 * When the runs could not be read, the close is confirmed with that said, never silent
 * and never refused outright: a daemon that does not answer must not leave every tab
 * unclosable.
 *
 * Everything is judged twice: when the close is clicked, and again when the person
 * confirms (the stream may have ended, a run may have been sent, the tab may have got its
 * session, a new Swarm Out session may have started meanwhile); what the dialog showed is
 * never acted on as it was. After a hand-over the runs are read again: the tab closes
 * only when its session answers for no open run any more.
 *
 * Deleting a session from the history is judged the same way (its runs, never its
 * stream: the delete confirm covers that), with the delete as the final step; the
 * backend refuses a delete of a session with open runs (409 SESSION_HAS_OPEN_RUNS),
 * which brings the dialog back with the runs of now, or, when they cannot be read, a
 * refusal that says so (``block`` ``refused``), never the same delete offered again.
 *
 * Key exports: ``tabWork``, ``closeVerdict`` (pure), ``readRunsForClose``,
 * ``evaluateClose`` (one judgment), ``confirmClose`` (what the confirmation does),
 * ``confirmAsk`` (``confirmClose`` wired for a close or a delete), ``isOpenRunsRefusal``,
 * ``CloseWork``, ``CloseVerdict``, ``CloseEvaluation``.
 */
import type { BackgroundAgent } from '../../stores/backgroundAgentsStore';
import { swarmOutService, type OpenRun } from '../../services/swarmOut';
import { isApiError } from '../../services/api';

/** Hang guard of the runs read a close waits for (it answers in well under a second):
 *  past it, the runs are not known. */
export const RUNS_READ_HANG_MS = 5_000;
/** Hang guard of the hand-over (the api client has no timeout of its own): past it the
 *  hand-over counts as failed and the tab stays; a hand-over that still ends on the
 *  server is seen by the read that follows. */
export const HANDOVER_HANG_MS = 10_000;

/** *p*, or a rejection once *ms* passed with no answer. */
export async function withHangGuard<T>(p: Promise<T>, ms: number): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      p,
      new Promise<never>((_, reject) => { timer = setTimeout(() => reject(new Error('hung')), ms); }),
    ]);
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

/** The session's open runs, read now (null: not known: the read failed or hung). */
export async function readRunsForClose(
  sessionId: string,
  fetch: (sessionId: string) => Promise<{ runs: OpenRun[] }> = (sid) => swarmOutService.openRuns(sid),
  hangMs: number = RUNS_READ_HANG_MS,
): Promise<OpenRun[] | null> {
  try {
    return (await withHangGuard(fetch(sessionId), hangMs)).runs;
  } catch {
    return null;
  }
}

export interface WorkRun {
  dispatchId: string;
  title: string;
}

export interface CloseWork {
  streaming: boolean;
  /** what each running background agent does ('' when it says nothing) */
  agents: string[];
  /** open runs this session answers for that may be handed over */
  runs: WorkRun[];
  /** open children of a Swarm Run this session drives (never handed over) */
  leadRuns: WorkRun[];
  /** the runs could not be read: whether the session has open runs is not known */
  runsUnknown: boolean;
}

export type CloseVerdict =
  | { kind: 'close' }
  | { kind: 'confirm' }
  | { kind: 'handover'; to: string }
  /** refused: the backend refused a delete for open runs this read cannot see */
  | { kind: 'block'; reason: 'lead' | 'no_heir' | 'refused' };

function workRun(r: OpenRun): WorkRun {
  return { dispatchId: r.dispatch_id, title: r.title || '' };   // '' : the dialog says "untitled"
}

export function tabWork(input: {
  sessionId: string | null | undefined;
  streaming: boolean;
  agents: BackgroundAgent[];
  /** the session's open runs; null: they could not be read */
  runs: OpenRun[] | null;
}): CloseWork {
  const { sessionId, streaming, agents, runs } = input;
  const running = agents.filter((a) => a.status === 'running').map((a) => a.description);
  // a tab with no session yet has dispatched nothing
  if (!sessionId) return { streaming, agents: running, runs: [], leadRuns: [], runsUnknown: false };
  if (!runs) return { streaming, agents: running, runs: [], leadRuns: [], runsUnknown: true };
  return {
    streaming,
    agents: running,
    runs: runs.filter((r) => !r.part_of_pipeline).map(workRun),
    leadRuns: runs.filter((r) => r.part_of_pipeline).map(workRun),
    runsUnknown: false,
  };
}

/** *swarmOutSessionId*: the Swarm Out tab's session (undefined while nothing was sent
 *  there); *sessionId*: the closing tab's. */
export function closeVerdict(work: CloseWork, swarmOutSessionId: string | null | undefined,
  sessionId: string | null | undefined): CloseVerdict {
  if (work.leadRuns.length > 0) return { kind: 'block', reason: 'lead' };
  if (work.runs.length > 0) {
    if (swarmOutSessionId && swarmOutSessionId !== sessionId) return { kind: 'handover', to: swarmOutSessionId };
    return { kind: 'block', reason: 'no_heir' };
  }
  if (work.streaming || work.agents.length > 0 || work.runsUnknown) return { kind: 'confirm' };
  return { kind: 'close' };
}

/** The tab as it is now: its session, whether it streams, its background agents, and the
 *  Swarm Out tab's session (the heir of its runs). */
export interface CloseState {
  sessionId: string | undefined;
  streaming: boolean;
  agents: BackgroundAgent[];
  heir: string | undefined;
}

export interface CloseEvaluation {
  sessionId: string | undefined;
  work: CloseWork;
  verdict: CloseVerdict;
}

/** One judgment of the close: the runs are read for the session the tab has once the
 *  read answered (read again when the tab got or changed its session meanwhile). */
export async function evaluateClose(
  state: () => CloseState,
  readRuns: (sessionId: string) => Promise<OpenRun[] | null> = (sid) => readRunsForClose(sid),
): Promise<CloseEvaluation> {
  const before = state().sessionId;
  let runs = before ? await readRuns(before) : null;
  let now = state();
  if (now.sessionId && now.sessionId !== before) {
    runs = await readRuns(now.sessionId);
    now = state();
  }
  const work = tabWork({ sessionId: now.sessionId, streaming: now.streaming, agents: now.agents, runs });
  return { sessionId: now.sessionId, work, verdict: closeVerdict(work, now.heir, now.sessionId) };
}

export type ConfirmOutcome =
  | { kind: 'closed' }
  /** the tab was closed meanwhile */
  | { kind: 'gone' }
  /** not closed: the dialog shows this judgment instead (*failed*: why the hand-over did
   *  not end the matter) */
  | { kind: 'ask'; ev: CloseEvaluation; failed?: 'handover' | 'left' };

/** What the person's confirmation of *shown* does. The close is judged again first; a
 *  judgment that differs from what the dialog showed in a way that needs the person
 *  (runs to hand over that were not shown, a refusal) is shown instead. A ``handover``
 *  moves the runs FIRST, then the runs are read again: the tab closes only when its
 *  session answers for none, and it stops (force) what still runs at that moment. */
export async function confirmClose(
  /** never a refusal: a refused close's one action opens the Swarm Out tab */
  shown: Exclude<CloseVerdict, { kind: 'close' } | { kind: 'block' }>,
  deps: {
    evaluate: () => Promise<CloseEvaluation>;
    handOver: (from: string, to: string) => Promise<unknown>;
    tabOpen: () => boolean;
    /** whether the tab's stream or agents still run */
    stillWorking: (sessionId: string | undefined) => boolean;
    /** the final step (close the tab, or delete the session); a rejection that
     *  *refusedForRuns* names (the backend found open runs) brings the dialog back */
    close: (sessionId: string | undefined, force: boolean) => void | Promise<void>;
    refusedForRuns?: (err: unknown) => boolean;
    handOverHangMs?: number;
  },
): Promise<ConfirmOutcome> {
  if (!deps.tabOpen()) return { kind: 'gone' };
  let ev = await deps.evaluate();
  if (!deps.tabOpen()) return { kind: 'gone' };
  if (ev.verdict.kind === 'block') return { kind: 'ask', ev };
  if (ev.verdict.kind === 'handover') {
    if (shown.kind !== 'handover' || !ev.sessionId) return { kind: 'ask', ev };   // runs the person was not shown
    let failed: 'handover' | 'left' = 'left';
    try {
      await withHangGuard(deps.handOver(ev.sessionId, ev.verdict.to), deps.handOverHangMs ?? HANDOVER_HANG_MS);
    } catch {
      failed = 'handover';     // the read below still sees a hand-over the server finished
    }
    ev = await deps.evaluate();
    if (!deps.tabOpen()) return { kind: 'gone' };
    // runs still answer to this session (the hand-over failed, or some did not move:
    // another person's, taken over meanwhile, unreadable): closing would leave them
    if (ev.verdict.kind === 'handover' || ev.verdict.kind === 'block') return { kind: 'ask', ev, failed };
  }
  try {
    await deps.close(ev.sessionId, deps.stillWorking(ev.sessionId));
  } catch (err) {
    if (!deps.refusedForRuns?.(err)) throw err;
    return { kind: 'ask', ev: heldByRefusal(await deps.evaluate()), failed: 'left' };
  }
  return { kind: 'closed' };
}

/** A judgment made after the backend refused a delete for open runs: when this read
 *  sees none (or cannot read them), the refusal stands and says so; the same delete is
 *  never offered again. */
export function heldByRefusal(ev: CloseEvaluation): CloseEvaluation {
  if (ev.verdict.kind === 'handover' || ev.verdict.kind === 'block') return ev;
  return { ...ev, verdict: { kind: 'block', reason: 'refused' } };
}

/** The backend refused a session delete because the session still has runs out
 *  (routers/chat.delete_session). */
export function isOpenRunsRefusal(e: unknown): boolean {
  return isApiError(e) && e.statusCode === 409 && e.code === 'SESSION_HAS_OPEN_RUNS';
}

/** What ChatPage gives a confirmation: the tab and session state of now, and the final
 *  steps. */
export interface ConfirmEnv {
  closeState: (tabId: string) => CloseState;
  deleteState: (sessionId: string | undefined) => CloseState;
  tabOpen: (tabId: string) => boolean;
  stillWorking: (tabId: string, sessionId: string | undefined) => boolean;
  closeTab: (tabId: string, sessionId: string | undefined, force: boolean) => void;
  deleteSession: (sessionId: string) => Promise<void>;
}

/** ``confirmClose`` for the dialog's ask: closing tab *tabId*, or deleting session
 *  *sessionId* (its runs only; the backend's refusal brings the dialog back). */
export function confirmAsk(
  ask: { action: 'close' | 'delete'; tabId: string; sessionId?: string },
  shown: Exclude<CloseVerdict, { kind: 'close' } | { kind: 'block' }>,
  env: ConfirmEnv,
): Promise<ConfirmOutcome> {
  if (ask.action === 'delete') {
    return confirmClose(shown, {
      evaluate: () => evaluateClose(() => env.deleteState(ask.sessionId)),
      handOver: (from, to) => swarmOutService.handOver(from, to, 'session_deleted'),
      tabOpen: () => true,
      stillWorking: () => false,
      close: (sid) => env.deleteSession(sid ?? ask.sessionId ?? ''),
      refusedForRuns: isOpenRunsRefusal,
    });
  }
  return confirmClose(shown, {
    evaluate: () => evaluateClose(() => env.closeState(ask.tabId)),
    handOver: (from, to) => swarmOutService.handOver(from, to, 'tab_closed'),
    tabOpen: () => env.tabOpen(ask.tabId),
    stillWorking: (sid) => env.stillWorking(ask.tabId, sid),
    close: (sid, force) => env.closeTab(ask.tabId, sid, force),
  });
}
