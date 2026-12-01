/**
 * What a chat tab is still doing when the person clicks its close button, and what the
 * close may do about it. Pure: ChatPage reads the inputs (the tab's streaming flags, the
 * session's background agents, a fresh runs answer) and renders the verdict.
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
 * When the runs could not be read at all (no answer now and none cached), the close is
 * confirmed with that said, never silent and never refused outright: a daemon that does
 * not answer must not leave every tab unclosable.
 *
 * Everything is judged twice: when the close is clicked, and again when the person
 * confirms (the stream may have ended, a run may have been sent, the tab may have got its
 * session, a new Swarm Out session may have started meanwhile); what the dialog showed is
 * never acted on as it was. After a hand-over the runs are read again: the tab closes
 * only when its session answers for no open run any more.
 *
 * Key exports: ``tabWork``, ``closeVerdict`` (pure), ``readRunsForClose``,
 * ``evaluateClose`` (one judgment), ``confirmClose`` (what the confirmation does),
 * ``CloseWork``, ``CloseVerdict``, ``CloseEvaluation``.
 */
import type { BackgroundAgent } from '../../stores/backgroundAgentsStore';
import type { SwarmOutRun, SwarmOutRuns } from '../../services/swarmOut';
import { swarmOutService } from '../../services/swarmOut';
import { answersFor, cachedRuns } from '../../components/swarm-out/runsPoll';

/** Hang guard of the runs read a close waits for (it answers in well under a second):
 *  past it, the last cached answer decides. */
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

/** A fresh runs answer for a close (the 30 s shared poll can miss a run dispatched just
 *  now), else the shared poll's last answer, else null (not known). */
export async function readRunsForClose(
  fetch: () => Promise<SwarmOutRuns> = () => swarmOutService.runs(),
  cached: () => SwarmOutRuns | null = cachedRuns,
  hangMs: number = RUNS_READ_HANG_MS,
): Promise<SwarmOutRuns | null> {
  try {
    return await withHangGuard(fetch(), hangMs);
  } catch {
    return cached();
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
  | { kind: 'block'; reason: 'lead' | 'no_heir' };

function open(r: SwarmOutRun): boolean {
  return !r.settle?.settled;
}

function workRun(r: SwarmOutRun): WorkRun {
  return { dispatchId: r.dispatch_id, title: r.title || '' };   // '' : the dialog says "untitled"
}

export function tabWork(input: {
  sessionId: string | null | undefined;
  streaming: boolean;
  agents: BackgroundAgent[];
  /** a runs answer (fresh, else the last one cached); null: none could be read */
  runs: SwarmOutRuns | null;
}): CloseWork {
  const { sessionId, streaming, agents, runs } = input;
  const running = agents.filter((a) => a.status === 'running').map((a) => a.description);
  // a tab with no session yet has dispatched nothing
  if (!sessionId) return { streaming, agents: running, runs: [], leadRuns: [], runsUnknown: false };
  if (!runs) return { streaming, agents: running, runs: [], leadRuns: [], runsUnknown: true };
  const mine = runs.runs.filter((r) => answersFor(r, sessionId) && open(r));
  return {
    streaming,
    agents: running,
    runs: mine.filter((r) => !r.parent_run).map(workRun),
    leadRuns: mine.filter((r) => !!r.parent_run).map(workRun),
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
  readRuns: () => Promise<SwarmOutRuns | null> = readRunsForClose,
): Promise<CloseEvaluation> {
  const before = state().sessionId;
  let runs = before ? await readRuns() : null;
  let now = state();
  if (now.sessionId && now.sessionId !== before) {
    runs = await readRuns();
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
    close: (sessionId: string | undefined, force: boolean) => void;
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
  deps.close(ev.sessionId, deps.stillWorking(ev.sessionId));
  return { kind: 'closed' };
}
