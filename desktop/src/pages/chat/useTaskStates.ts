/**
 * The one reader of the task states (./taskState): every open tab's, computed from what the
 * page already polls or streams. ChatPage calls it once and hands the answer to the tab
 * header and to the line above the input.
 *
 * Sources, all existing: the tab map (its activity, its queue, its open prompt), the tab's
 * message store (how the last turn ended), stores/sessionWorkStore and
 * stores/backgroundAgentsStore (what still runs on this machine), stores/modelWaitStore (a
 * turn that waits for the model), Swarm Out's shared runs poll (the Hive runs the session
 * answers for).
 *
 * An answer counts only for the turn it is newer than: one from before a turn ended does not
 * know what that turn left running. So each tab remembers when (this window's clock) its
 * turn was seen to have ended, or a turn it had not seen turned up, and what was asked for
 * earlier is ``loading``. No poll of its own: when an answer is too old for that moment, it
 * is asked for once.
 *
 * ``enteredAt`` is when the tab's state began: the moment it changed here, or, for a state
 * found on load, when the last turn ended.
 *
 * @exports TabTaskState, useTaskStates, taskFactsOf, stateKey
 */
import { useCallback, useEffect, useRef, useSyncExternalStore } from 'react';
import type { UnifiedTab } from '../../hooks/useUnifiedTabState';
import type { Message } from '../../types';
import { chatService } from '../../services/chat';
import type { SwarmOutRuns } from '../../services/swarmOut';
import { backgroundAgentsStore, type BackgroundAgent } from '../../stores/backgroundAgentsStore';
import { messageStoreRegistry } from '../../stores/MessageStore';
import { modelWaitStore, type ModelWait } from '../../stores/modelWaitStore';
import { sessionWorkStore, type SessionWork, type WorkState } from '../../stores/sessionWorkStore';
import { boardParts } from '../../components/swarm-out/runReview';
import { readRuns, reloadRuns, sessionScope, subscribeRuns, type Shared } from '../../components/swarm-out/runsPoll';
import { minuteNow, runsMarkOf, type RunsMark } from '../../components/swarm-out/sessionRuns';
import { displayTitle } from '../../components/swarm-out/title';
import { publishSwarmOutAsks } from '../../stores/mainPlaceStore';
import { isHiveTab, SWARM_OUT_TAB_ID } from './swarmOut';
import {
  backgroundItems, deriveTaskState, readLastTurn, type LastTurn, type SourceState, type TaskFacts, type TaskItem, type TaskState,
} from './taskState';

export interface TabTaskState {
  tabId: string;
  sessionId?: string;
  title: string;
  state: TaskState;
  /** what goes on in the background, in every state (./taskState ``backgroundItems``) */
  background: TaskItem[];
  /** when the state began (ms); null while there is none */
  enteredAt: number | null;
  /** the session's Hive runs, for the tab's runs mark: counted from the same answer */
  runs: RunsMark | null;
}

/** The part of a tab the facts are read from (a UnifiedTab of the tab map). */
export type TaskTab = Pick<UnifiedTab, 'id' | 'title' | 'sessionId' | 'activity' | 'activitySeq' | 'localSending'
  | 'isWaitingForBusy' | '_postDisconnectUncertain' | '_postDisconnectAt' | '_serverQueue' | '_queuedLocal' | '_steerLocal' | 'pendingQuestion'
  | 'pendingPermissionRequestId' | 'messages'>;

export interface TaskSources {
  work: WorkState;
  agents: BackgroundAgent[];
  runs: Shared<SwarmOutRuns>;
  /** the session's wait for the model (none: it does not wait) */
  modelWait?: ModelWait | null;
  messages: readonly Message[];
  /** when the tab's last turn was seen to have ended (ms, this window's clock): an answer
   *  asked for before then does not know what that turn left running */
  turnEndedAt: number;
  /** when work that went on after a turn was seen to end with no turn of its own: it may
   *  have sent a run the last answer about the runs does not list */
  workEndedAt: number;
  /** the newest activity seq seen while that turn ran: a push with a larger one came after it */
  busySeq: number;
  now: number;
}

const oneLine = (s: string) => s.replace(/\s+/g, ' ').trim();

const at = (startedAt?: number) => (startedAt === undefined ? {} : { startedAt });

/** A call of the turn in progress that has not returned. Read from the end: it is recent. */
function isOpenCall(messages: readonly Message[], toolUseId: string | null): boolean {
  if (!toolUseId) return false;
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    for (const b of messages[i].content) {
      if (b.type === 'tool_result' && b.toolUseId === toolUseId) return false;
      if (b.type === 'tool_use' && b.id === toolUseId) {
        return !messages.slice(i).some((m) => m.content.some((x) => x.type === 'tool_result' && x.toolUseId === toolUseId));
      }
    }
  }
  // not on screen: an earlier turn's, unless the running turn's own reply is not there yet
  // (the window just loaded, and only the message it answers is)
  return messages[messages.length - 1]?.role !== 'assistant';
}

/** The facts of one tab. Pure. */
export function taskFactsOf(tab: TaskTab, src: TaskSources): TaskFacts {
  const sid = tab.sessionId;
  const held = sid ? src.work.bySession.get(sid) : undefined;
  // the newest news of the activity, whichever arrived first: the tab's or the store's
  const tabSeq = tab.activitySeq ?? 0;
  const storeIsNewer = held?.seq !== undefined && held.seq > tabSeq;
  const activity = (storeIsNewer ? held.activity : tab.activity) ?? 'idle';
  const current = !!held && (held.seq === undefined || held.seq >= tabSeq);

  // a prompt: the session says it waits (a card left in the tab says nothing: the process
  // that asked may be gone)
  const waits = activity === 'waiting_input' || (current && !!held.prompt?.waiting && activity === 'idle');
  let prompt: TaskFacts['prompt'] = null;
  if (waits) {
    const question = tab.pendingQuestion ?? (current ? held.prompt?.question : null);
    const permission = current ? held.prompt?.permission : null;
    const permissionId = tab.pendingPermissionRequestId ?? permission?.requestId ?? null;
    if (permissionId && !question) {
      const tool = permission?.toolName ?? toolOfPrompt(src.messages, permissionId);
      // a change that waits for the person (core/approved_change) is no tool: its card says what it is
      prompt = { type: 'permission', id: permissionId, title: tool === 'approved_change' ? '' : tool };
    } else {
      const first = question?.questions?.[0];
      prompt = { type: 'question', id: question?.toolUseId ?? null, title: oneLine(first?.question || first?.header || '') };
    }
  }

  const agents: TaskItem[] = src.agents.filter((a) => a.status === 'running')
    .map((a) => ({ type: 'agent', id: a.toolUseId, title: oneLine(a.description), ...at(a.startedAt) }));
  const known = new Set(src.agents.map((a) => a.toolUseId));   // an ended agent's task is not one still running
  // The CLI counts a turn's own running calls among its tasks: with a turn open, only a call
  // that already returned (it went on in the background) or an earlier turn's is background.
  const inTurn = activity !== 'idle' || !!tab.localSending;
  const commands: TaskItem[] = !current || !held.work ? [] : held.tasks
    .filter((x) => !x.toolUseId || !known.has(x.toolUseId))
    .filter((x) => !inTurn || (x.kind !== 'local_agent' && !isOpenCall(src.messages, x.toolUseId)))
    .map((x) => ({ type: 'command', id: x.id, title: x.title, ...at(x.startedAt) }));
  const items = [...agents, ...commands];
  // work with no task to name: a turn the AI process is about to start by itself
  if (items.length === 0 && current && held.work && !inTurn) items.push({ type: 'command', id: '', title: '' });

  const workSource = !sid ? 'known' : workSourceOf(tab, held, current, src);

  const mine = sessionScope(src.runs.data, sid);
  const parts = mine ? boardParts(mine.runs, mine.asks, src.now) : null;
  const run = (r: { dispatch_id: string; title: string }): TaskItem =>
    ({ type: 'run', id: r.dispatch_id, title: oneLine(displayTitle(r.title || '')) });
  const waiting = parts?.live.find((r) => parts.you.has(r.dispatch_id));
  return {
    running: tab.localSending || !!tab.isWaitingForBusy || (activity !== 'idle' && activity !== 'waiting_input'),
    queued: !!tab._serverQueue?.length || !!tab._queuedLocal?.size || !!tab._steerLocal?.size,
    prompt,
    work: { source: workSource, items },
    runs: {
      source: !sid ? 'known' : src.runs.failed ? 'failed'
        : !src.runs.data || (src.runs.askedAt ?? 0) < Math.max(src.turnEndedAt, src.workEndedAt) ? 'loading' : 'known',
      live: parts?.live.map(run) ?? [],
      waiting: waiting ? run(waiting) : null,
    },
    modelWait: src.modelWait ? (src.modelWait.kind === 'credentials' ? 'credentials' : 'network') : null,
    lastTurn: lastTurnOf(src.messages),
  };
}

/** Does what is held about the session's own work speak of now? */
function workSourceOf(tab: TaskTab, held: SessionWork | undefined, current: boolean, src: TaskSources): SourceState {
  const { work, turnEndedAt, busySeq } = src;
  // the connection was lost mid-turn: only a whole read since then tells
  if (tab._postDisconnectUncertain && work.readAt <= (tab._postDisconnectAt ?? Infinity)) return 'loading';
  if (!held) {
    // not listed: no process of it runs. A Hive session is listed only while relayed.
    if (!work.loaded || isHiveTab(tab.id) || work.readAt < turnEndedAt) return work.failedAt > 0 && work.loaded ? 'failed' : 'loading';
    return work.failedAt > 0 ? 'failed' : 'known';
  }
  if (held.unreachable || (work.failedAt > 0 && held.at <= work.failedAt)) return 'failed';
  const sinceTheTurn = held.at >= turnEndedAt || (held.seq !== undefined && held.seq > busySeq);
  return current && sinceTheTurn && held.work !== undefined ? 'known' : 'loading';
}

function toolOfPrompt(messages: readonly Message[], requestId: string): string {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    for (const b of messages[i].content) {
      if (b.type === 'cmd_permission_request' && b.requestId === requestId) return b.toolName;
    }
  }
  return '';
}

/** A store's snapshot keeps its identity while nothing changes: its last turn is read once. */
const turns = new WeakMap<readonly Message[], { turn: LastTurn | null }>();
function lastTurnOf(messages: readonly Message[]): LastTurn | null {
  let hit = turns.get(messages);
  if (!hit) { hit = { turn: readLastTurn(messages) }; turns.set(messages, hit); }
  return hit.turn;
}

/** What the hook remembers of a tab between two reads. */
interface Seen {
  sid?: string;
  running: boolean;
  turnEndedAt: number;
  busySeq: number;
  /** something went on here with no turn at the last read, and when that was seen to end */
  working: boolean;
  workEndedAt: number;
  /** the last turn's record: another one is a turn this tab did not watch */
  turnAt?: string;
  /** the last state that was one (not `none`), and when it began */
  key: string;
  since: number | null;
}

/** The same state or another one: a second question is a new wait, one more agent is not. */
export const stateKey = (s: TaskState) => (s.kind === 'waits_for_you' ? `${s.kind}:${s.what.type}:${s.what.id}` : s.kind);

export function useTaskStates(tabIds: string[], getTab: (tabId: string) => TaskTab | undefined): Record<string, TabTaskState> {
  const seenRef = useRef(new Map<string, Seen>());
  const heldRef = useRef<{ key: string; value: Record<string, TabTaskState> }>({ key: '', value: {} });
  const ids = tabIds.join('\n');

  const subscribe = useCallback((l: () => void) => {
    const offs = [sessionWorkStore.subscribe(l), backgroundAgentsStore.subscribe(l), modelWaitStore.subscribe(l), subscribeRuns(l),
      ...(ids ? ids.split('\n') : []).map((id) => messageStoreRegistry.getOrCreate(id).subscribe(l))];
    return () => offs.forEach((off) => off());
  }, [ids]);

  // Read on every render too (the tab map is a ref ChatPage re-renders for). The answer
  // keeps its identity while it says the same.
  const read = (): Record<string, TabTaskState> => {
    const now = Date.now();
    const runs = readRuns();
    const work = sessionWorkStore.get();
    const out: Record<string, TabTaskState> = {};
    for (const id of ids ? ids.split('\n') : []) {
      const tab = getTab(id);
      if (!tab) continue;
      const sid = tab.sessionId;
      let seen = seenRef.current.get(id);
      // a tab that gets its first session keeps what was seen: the turn it runs is that session's
      if (!seen || (seen.sid !== undefined && seen.sid !== sid)) {
        seen = { sid, running: false, turnEndedAt: 0, busySeq: Infinity, working: false, workEndedAt: 0, key: '', since: null };
        seenRef.current.set(id, seen);
      }
      seen.sid = sid;
      const messages = messageStoreRegistry.get(id)?.getSnapshot() ?? tab.messages;
      const turnAt = lastTurnOf(messages)?.at;
      // a turn found in the transcript (on load, a session opened in the tab, one it missed):
      // what was asked for before says nothing of it
      if (!seen.running && turnAt !== undefined && turnAt !== seen.turnAt) {
        seen.turnEndedAt = now;
        if (seen.turnAt !== undefined) seen.key = '';   // a newer turn: its state begins with it
      }
      seen.turnAt = turnAt ?? seen.turnAt;
      const factsNow = () => taskFactsOf(tab, {
        work, runs, agents: backgroundAgentsStore.get(sid), modelWait: modelWaitStore.get(sid), now: minuteNow(),
        messages, busySeq: seen.busySeq,
        turnEndedAt: seen.running ? now : seen.turnEndedAt, workEndedAt: seen.workEndedAt,
      });
      let facts = factsNow();
      const working = facts.work.items.length > 0;
      if (seen.working && !working && !facts.running) { seen.workEndedAt = now; facts = factsNow(); }
      seen.working = working;
      // where the turn began, then its own busy news: an idle with a larger seq came after it
      if (facts.running && !seen.running) seen.busySeq = tab.activitySeq ?? 0;
      else if (facts.running && tab.activity !== 'idle') seen.busySeq = Math.max(seen.busySeq, tab.activitySeq ?? 0);
      else if (!facts.running && seen.running) seen.turnEndedAt = now;
      seen.running = facts.running;
      const state = deriveTaskState(facts);
      const key = stateKey(state);
      // `none` in between (a source that failed or lagged) does not end a state: the same one
      // after it began when it began
      if (state.kind !== 'none' && key !== seen.key) {
        const found = seen.key === '' && (state.kind === 'finished' || state.kind === 'left' || state.kind === 'stopped_early' || state.kind === 'background');
        const ended = found ? Date.parse(facts.lastTurn?.at ?? '') : NaN;
        seen.since = Number.isNaN(ended) ? now : ended;
        seen.key = key;
      }
      out[id] = { tabId: id, sessionId: sid, title: tab.title, state, background: backgroundItems(facts, state), enteredAt: state.kind === 'none' ? null : seen.since,
        runs: runsMarkOf(runs.data, sid, minuteNow()) };
    }
    // a turn's end renders even when no state changed: the effect below asks for what it needs
    const ended = Math.max(0, ...Object.keys(out).map((id) => {
      const seen = seenRef.current.get(id)!;
      return Math.max(seen.turnEndedAt, seen.workEndedAt);
    }));
    const key = `${ended} ${JSON.stringify(out)}`;
    if (key !== heldRef.current.key) heldRef.current = { key, value: out };
    return heldRef.current.value;
  };
  const states = useSyncExternalStore(subscribe, read);

  // Swarm Out counts its own conversation when that asks; a run it sent that waits is counted as a run
  const hub = states[SWARM_OUT_TAB_ID]?.state;
  const hubAsks = hub?.kind === 'waits_for_you' && hub.what.type !== 'run';
  useEffect(() => { publishSwarmOutAsks(hubAsks); }, [hubAsks]);

  // Ask once for what is older than the newest turn's end.
  const askedForRef = useRef(0);
  useEffect(() => {
    let ended = 0;
    let workLags = false;
    const { bySession, readAt } = sessionWorkStore.get();
    for (const id of ids ? ids.split('\n') : []) {
      const seen = seenRef.current.get(id);
      if (!seen || seen.running) continue;
      if (seen.workEndedAt > askedForRef.current) ended = Math.max(ended, seen.workEndedAt);
      if (seen.turnEndedAt <= askedForRef.current) continue;
      ended = Math.max(ended, seen.turnEndedAt);
      const held = seen.sid ? bySession.get(seen.sid) : undefined;
      // the push that ended the turn usually says it already
      workLags ||= !!seen.sid && readAt < seen.turnEndedAt && !(held?.seq !== undefined && held.seq > seen.busySeq);
    }
    if (!ended) return;
    askedForRef.current = ended;
    if ((readRuns().askedAt ?? 0) < ended) reloadRuns();
    if (workLags) {
      sessionWorkStore.want(ended);
      // a failure is recorded by the service; the reconcile loop asks again
      chatService.getStreamingState().catch(() => {});
    }
  });

  return states;
}
