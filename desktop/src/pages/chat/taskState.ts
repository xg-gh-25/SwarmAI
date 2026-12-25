/**
 * The task state of a chat session: whether the work the person asked for is finished, and
 * if not, what it is at. One pure function over facts; the line above the input
 * (components/TaskStateLine) and the tab header (components/SessionTab) both show its
 * answer, so they cannot disagree. Read for every open tab by useTaskStates.
 *
 * Facts only: the session's activity, its open prompt, its
 * background work, the Hive runs it answers for, and how its last turn was recorded to end
 * (`turn_outcome`, `turn_stop`: backend core/turn_outcome, core/turn_stop). The model's
 * words count for one thing: a completed answer that says something is left (its ```left
 * block) is not finished. They can only take `finished` away, never claim it.
 *
 * First match wins:
 *  1. running        a turn is in progress, or a message is queued behind nothing. A queue
 *                    that waits on an open prompt is not running: it moves only once the
 *                    person answers, so 2 says it.
 *  2. waits_for_you  an open question or approval, or a Hive run that waits on the person.
 *  3. waits_network  the last turn could not reach the model and goes on by itself when it
 *                    can (backend core/model_wait, stores/modelWaitStore).
 *  4. background     the turn ended, but agents, commands or Hive runs of the session go on.
 *  5. stopped_early  the last turn did not finish, or the person stopped it.
 *  6. left           the last turn completed, and its answer lists what is not done.
 *  7. finished       the last turn completed and nothing above holds.
 *  none              no turn yet, or a fact is not known. `left` and `finished` need every source to
 *                    have answered about now; a source that fails or lags gives none.
 *
 * What goes on in the background is a second fact, said in every state (``backgroundItems``):
 * a state that wins over it (a turn runs, a question waits) must not hide it.
 *
 * @exports TaskState, TaskFacts, LastTurn, StopWhy, TaskItem, SourceState, deriveTaskState,
 *   backgroundItems, readLastTurn, notSent
 */
import type { ContentBlock, Message, TextContent, TurnOutcomeContent } from '../../types';
import { isUnsentUser } from '../../hooks/streaming-guards';
import { STOP_MARKER_RE, deriveTurnView } from './turnView';

/** Something of the session that still runs, by its title ('' when it has none). */
export interface TaskItem {
  type: 'agent' | 'command' | 'run';
  id: string;
  title: string;
  /** when it began (epoch ms), where that is known */
  startedAt?: number;
}

/** Why the last turn did not finish. */
export type StopWhy = 'you' | 'error' | 'crashed' | 'turn_limit' | 'restarted' | 'interrupted';

export interface LastTurn {
  end: 'completed' | StopWhy;
  /** an error's code (the error card's codes) */
  code?: string;
  /** when it was recorded to end (ISO) */
  at?: string;
  /** the transcript shows the error card for it, which offers what can be done (Continue,
   *  sign in, retry): nothing else offers the same */
  card: boolean;
  /** a completed turn's answer: what the person asked for that is not done, one line each
   *  (absent: it lists nothing) */
  left?: string[];
}

/** `known`: the source answered about the present. `loading`: it has not answered yet, or
 *  only about an earlier moment. `failed`: it could not be read; what is held may be past. */
export type SourceState = 'known' | 'loading' | 'failed';

export interface TaskFacts {
  running: boolean;
  queued: boolean;
  prompt: { type: 'question' | 'permission'; id: string | null; title: string } | null;
  work: { source: SourceState; items: TaskItem[] };
  runs: { source: SourceState; live: TaskItem[]; waiting: TaskItem | null };
  /** the last turn waits for the model: for a working sign-in, or to be reachable */
  modelWait: 'credentials' | 'network' | null;
  /** null: no turn yet, or its end is not recorded */
  lastTurn: LastTurn | null;
}

export type TaskState =
  | { kind: 'none' }
  | { kind: 'running' }
  /** ``also``: this machine's agents and commands that go on meanwhile (a run waits: no turn holds them) */
  | { kind: 'waits_for_you'; what: { type: 'question' | 'permission' | 'run'; id: string | null; title: string }; also?: TaskItem[] }
  | { kind: 'waits_network'; why: 'credentials' | 'network' }
  | { kind: 'background'; items: TaskItem[] }
  | { kind: 'stopped_early'; why: StopWhy; code?: string; offerContinue: boolean }
  /** ``items``: every line, never empty */
  | { kind: 'left'; items: string[] }
  | { kind: 'finished' };

export function deriveTaskState(f: TaskFacts): TaskState {
  if (f.running) return { kind: 'running' };
  if (f.prompt) return { kind: 'waits_for_you', what: f.prompt };
  if (f.queued) return { kind: 'running' };
  if (f.runs.waiting) {
    const also = f.work.items;
    return { kind: 'waits_for_you', what: { ...f.runs.waiting, type: 'run' }, ...(also.length ? { also } : {}) };
  }
  if (f.modelWait) return { kind: 'waits_network', why: f.modelWait };
  const items = [...f.work.items, ...f.runs.live];
  if (items.length > 0) return { kind: 'background', items };
  const sources = [f.work.source, f.runs.source];
  // not known yet: the turn may still have work going on
  if (!f.lastTurn || sources.includes('loading')) return { kind: 'none' };
  if (f.lastTurn.end !== 'completed') {
    const { end, code, card } = f.lastTurn;
    return { kind: 'stopped_early', why: end, ...(code ? { code } : {}), offerContinue: !card };
  }
  if (!sources.every((s) => s === 'known')) return { kind: 'none' };
  return f.lastTurn.left?.length ? { kind: 'left', items: f.lastTurn.left } : { kind: 'finished' };
}

/** What goes on in the background, whatever the state is: agents, commands and Hive runs.
 *  A run the state itself waits on is not repeated. */
export function backgroundItems(f: TaskFacts, s: TaskState): TaskItem[] {
  const waited = s.kind === 'waits_for_you' && s.what.type === 'run' ? s.what.id : null;
  return [...f.work.items, ...f.runs.live.filter((r) => r.id !== waited)];
}

const WHY = new Map<string, LastTurn['end']>([
  ['completed', 'completed'], ['error', 'error'], ['crashed', 'crashed'], ['turn_limit', 'turn_limit'],
  ['daemon_stopped', 'restarted'], ['none', 'interrupted'],
]);
/** Blocks a turn writes itself: after the last recorded end they are a turn whose own end
 *  is not recorded (it was cut off, or it is older than the record). */
const TURN_WORK = new Set(['text', 'thinking', 'tool_use', 'tool_result']);

/** A user bubble that is no message of a turn yet: queued, waiting to be read, or never sent. */
export const notSent = (m: Message) => isUnsentUser(m) || m.sendState === 'failed';

/** How the last turn after the newest message sent ended, from its blocks; null when there
 *  is none, when its end is not recorded, or when it only paused for a prompt. */
export function readLastTurn(messages: readonly Message[]): LastTurn | null {
  let from = messages.length;
  while (from > 0 && (messages[from - 1].role !== 'user' || notSent(messages[from - 1]))) from -= 1;
  const replies = messages.slice(from).filter((m) => m.role === 'assistant');
  let end: LastTurn | null = null;
  let stop: { at?: string } | null = null;
  for (const m of replies) {
    for (const b of m.content) {
      if (b.type === 'turn_stop' || isStopMarker(b)) {
        // read before the outcome: the record of a stopped turn says `none`, and an older
        // one `error` (subtype sdk_error), but the person stopped it
        stop = { at: b.type === 'turn_stop' ? b.at : undefined };
      } else if (b.type === 'turn_outcome') {
        end = stop ? { end: 'you', at: b.at ?? stop.at, card: false } : fromOutcome(b);
        stop = null;
      } else if (TURN_WORK.has(b.type) && !(b as TextContent)._liveError) {
        end = null;
      }
    }
  }
  if (stop) return { end: 'you', at: stop.at, card: false };
  const last = replies[replies.length - 1];
  if (!last) return null;
  // the live error, until the turn's own record arrives (it never does for a send refused
  // before its turn started)
  if (last.isError) return { end: 'error', code: last.errorCode, at: end?.at, card: true };
  if (end?.end === 'error' || end?.end === 'restarted') return { ...end, card: !!deriveTurnView(last.content, false).failure };
  if (end?.end === 'completed') {
    const left = leftOf(replies);
    if (left.length) return { ...end, left };
  }
  return end;
}

/** What the answer on screen lists as not done: the one projection of the last reply that
 *  wrote anything (a turn's record can come in a message of its own). */
function leftOf(replies: readonly Message[]): string[] {
  for (let i = replies.length - 1; i >= 0; i -= 1) {
    if (replies[i].content.some((b) => TURN_WORK.has(b.type))) return deriveTurnView(replies[i].content, false).left;
  }
  return [];
}

const isStopMarker = (b: ContentBlock) => b.type === 'text' && STOP_MARKER_RE.test(b.text || '');

function fromOutcome(b: TurnOutcomeContent): LastTurn | null {
  const end = WHY.get(b.ended);
  return end ? { end, code: b.code ?? undefined, at: b.at, card: false } : null;
}
