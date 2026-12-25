/**
 * What each session of this daemon does, as the daemon last said it: its activity, whether
 * work goes on with no turn open (background agents and commands), and the prompt it waits
 * on. The task state (pages/chat/taskState) reads it to tell a finished turn from one whose
 * work still runs.
 *
 * Fed by what already arrives, never by a poll of its own:
 * - ``apply``: the pushed ``session_activity`` / ``session_state`` envelopes;
 * - ``applySnapshot``: every `streaming-state` read (chatService.getStreamingState), the
 *   daemon's whole view: a session it does not list has no process, so nothing of it runs;
 * - ``fail``: that read failed; the last answers stay, but they are no longer the present.
 *
 * Order: an activity's seq only grows, so an answer with a smaller seq than the one held is
 * older news and is dropped, whichever channel brought it; so is the same seq from a read
 * sent before the answer held. A read that does not list a session drops only what was held
 * before the read was sent, and a read sent before the last one applied changes nothing.
 *
 * @exports SessionWork, WorkTask, WorkState, createSessionWorkStore, sessionWorkStore
 */
import type { PendingPermission, StreamingStateEntry } from '../types';

/** One CLI background task still running, by the title the CLI gave it. */
export interface WorkTask {
  id: string;
  toolUseId: string | null;
  title: string;
  /** the CLI's task type (`local_agent`, `local_bash`, …) */
  kind?: string;
  /** when it began (epoch ms) */
  startedAt?: number;
}

export interface SessionWork {
  /** the activity this answer was read with, and its seq (absent: an older backend) */
  activity?: string;
  seq?: number;
  /** work goes on with no turn open; undefined: this answer does not say */
  work?: boolean;
  tasks: WorkTask[];
  /** the prompt the session waits on; undefined: this answer does not say (a
   *  `session_activity` push), null: none */
  prompt?: { question: StreamingStateEntry['pendingQuestion']; permission: PendingPermission | null; waiting: boolean };
  /** a Hive session whose Hive does not answer now: what is held may be past */
  unreachable?: boolean;
  /** local time it speaks for: a push's arrival, a read's sending */
  at: number;
}

export interface WorkState {
  bySession: ReadonlyMap<string, SessionWork>;
  /** a whole read arrived at least once */
  loaded: boolean;
  /** when the newest whole read applied was sent */
  readAt: number;
  /** local time the last whole read failed, 0 when it answered: what was applied before
   *  then may be past */
  failedAt: number;
}

/** The wire fields it reads (backend core/session_state ``session_state_entry``). */
export interface RawSessionWork {
  activity?: unknown;
  activity_seq?: unknown;
  background_work?: unknown;
  background_tasks?: unknown;
  relay_connected?: unknown;
}

function toTasks(raw: unknown): WorkTask[] {
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((r) => {
    const t = r as { id?: unknown; tool_use_id?: unknown; title?: unknown; kind?: unknown; started_at?: unknown } | null;
    return t && typeof t.id === 'string'
      ? [{ id: t.id, toolUseId: typeof t.tool_use_id === 'string' ? t.tool_use_id : null,
          title: typeof t.title === 'string' ? t.title.replace(/\s+/g, ' ').trim() : '',
          ...(typeof t.kind === 'string' ? { kind: t.kind } : {}),
          ...(typeof t.started_at === 'number' ? { startedAt: t.started_at } : {}) }]
      : [];
  });
}

/** An answer of the daemon about one session. *entry*: the mapped full entry, when the
 *  answer is one (a push of the activity alone has no prompt). */
export function toSessionWork(raw: RawSessionWork, entry?: StreamingStateEntry, at = Date.now()): SessionWork {
  return {
    ...(typeof raw.activity === 'string' && typeof raw.activity_seq === 'number'
      ? { activity: raw.activity, seq: raw.activity_seq } : {}),
    ...(typeof raw.background_work === 'boolean' ? { work: raw.background_work } : {}),
    tasks: toTasks(raw.background_tasks),
    ...(entry ? { prompt: { question: entry.pendingQuestion, permission: entry.pendingPermission ?? null,
      waiting: entry.waitingInput } } : {}),
    ...(raw.relay_connected === false ? { unreachable: true } : {}),
    at,
  };
}

const same = (a: SessionWork | undefined, b: SessionWork) =>
  !!a && JSON.stringify({ ...a, at: 0 }) === JSON.stringify({ ...b, at: 0 });

export function createSessionWorkStore() {
  let state: WorkState = { bySession: new Map(), loaded: false, readAt: 0, failedAt: 0 };
  let wantedSince = 0;
  const listeners = new Set<() => void>();
  const emit = () => listeners.forEach((l) => l());
  /** *next* over *held*: null when it is older news. The same activity said again without
   *  the prompt keeps the prompt held with it. */
  const newer = (held: SessionWork | undefined, next: SessionWork): SessionWork | null => {
    if (held?.seq !== undefined && next.seq !== undefined) {
      if (next.seq < held.seq || (next.seq === held.seq && next.at < held.at)) return null;
      if (next.seq === held.seq && next.prompt === undefined && held.prompt) return { ...next, prompt: held.prompt };
    }
    return next;
  };
  return {
    apply(sessionId: string, answer: SessionWork) {
      const held = state.bySession.get(sessionId);
      const next = newer(held, answer);
      if (!next) return;
      // an answer after a failed read is news even when it says the same: it is the present again
      const changed = !same(held, next) || (state.failedAt > 0 && (held?.at ?? 0) <= state.failedAt);
      const bySession = new Map(state.bySession);
      bySession.set(sessionId, next);
      state = { ...state, bySession };
      if (changed) emit();
    },
    applySnapshot(entries: Record<string, SessionWork>, sentAt: number) {
      if (sentAt < state.readAt) return;
      const bySession = new Map<string, SessionWork>();
      for (const [sid, held] of state.bySession) {
        if (!(sid in entries) && held.at >= sentAt) bySession.set(sid, held);   // began after the read was sent
      }
      for (const [sid, answer] of Object.entries(entries)) {
        const held = state.bySession.get(sid);
        bySession.set(sid, newer(held, answer) ?? held!);
      }
      // a reader waits for a read sent this late: tell it, whatever it says (one sent earlier
      // that lands first is not it)
      const asked = wantedSince > 0 && sentAt >= wantedSince;
      if (asked) wantedSince = 0;
      const unchanged = state.loaded && !state.failedAt && bySession.size === state.bySession.size
        && [...bySession].every(([sid, w]) => same(state.bySession.get(sid), w));
      state = { bySession, loaded: true, readAt: sentAt, failedAt: 0 };
      if (!unchanged || asked) emit();
    },
    fail(sentAt: number = Date.now()) {
      if (sentAt < state.readAt) return;   // a newer read answered meanwhile
      state = { ...state, failedAt: Date.now() };
      emit();
    },
    /** A reader needs a read sent at *since* or later: the first such one is announced even
     *  when it says the same. */
    want(since: number) { wantedSince = Math.max(wantedSince, since); },
    get: () => state,
    subscribe(l: () => void) { listeners.add(l); return () => { listeners.delete(l); }; },
    /** tests */
    reset() { state = { bySession: new Map(), loaded: false, readAt: 0, failedAt: 0 }; emit(); },
  };
}

export const sessionWorkStore = createSessionWorkStore();
