/**
 * When a change of a chat's task state (./taskState) is told through a system notification,
 * and in which words. No state is computed here: it compares the states useTaskStates hands
 * out. No React and no Tauri: ./useStateNotifications wires it to the page.
 *
 * Told: a change into `waits_for_you` or `waits_network`; into `stopped_early` unless the
 * person stopped it; into `finished` or `left` when the work since the person's last message
 * took LONG_WORK_MS or more. Never `background` or `running`.
 *
 * Not a change:
 * - the first state seen of a tab, and the first after the backend was away (`liveSince`);
 *   nor a turn found to have ended before the backend was back;
 * - `none` in between: the state before it is still the one compared with.
 * A wait that shows again after a turn is told again, also one that may be the same (a Hive
 * run's): it may as well be a new one, and a wait not told is the worse mistake.
 *
 * A change waits SETTLE_MS. Left again by then: dropped. Several that wait together go out
 * as one. The window has to be in the background both when the state changes (else the person
 * saw it) and when the notification would go out.
 *
 * @exports SETTLE_MS, GROUP_MAX_MS, LONG_WORK_MS, WatchedTab, Notice, NotifierDeps,
 *   createStateNotifier, lastPersonMessage, noticeText
 */
import type { TFunction } from 'i18next';
import type { Message } from '../../types';
import { notSent, type TaskState } from './taskState';
import { taskStateLead, taskStateText } from './taskStateText';
import { tf } from './tf';
import { stateKey } from './useTaskStates';

export const SETTLE_MS = 3_000;
/** Changes that keep coming do not hold the first one back longer than this. */
export const GROUP_MAX_MS = 8_000;
export const LONG_WORK_MS = 120_000;

export interface WatchedTab {
  tabId: string;
  sessionId?: string;
  title: string;
  state: TaskState;
  /** the person's last message; `at` null: its time is not known in this machine's clock */
  asked: { key: string; at: number | null } | null;
  /** when the last turn was recorded to end */
  endedAt: number | null;
}

export type Notice = Pick<WatchedTab, 'title' | 'state'>;

export interface NotifierDeps {
  focused: () => Promise<boolean>;
  /** the setting, read when a notification would go out */
  on: () => boolean;
  send: (notices: Notice[]) => void;
}

interface Seen {
  sessionId?: string;
  /** the last state that was one (not `none`); '' before the first */
  key: string;
  tab: WatchedTab;
  asked: { key: string; at: number } | null;
  /** when the state changed, for a change that is still to be told */
  pendingAt: number | null;
  /** the last turn's end, as it was with the last state */
  endedAt: number | null;
}

const RUNNING = 'running';

function worthTelling(state: TaskState, asked: number | undefined, now: number): boolean {
  switch (state.kind) {
    case 'waits_for_you': case 'waits_network': return true;
    case 'stopped_early': return state.why !== 'you';
    case 'finished': case 'left': return asked !== undefined && now - asked >= LONG_WORK_MS;
    default: return false;
  }
}

export function createStateNotifier(deps: NotifierDeps) {
  const seen = new Map<string, Seen>();
  let timer: ReturnType<typeof setTimeout> | undefined;

  /** The changes that can go out: one whose state is not known right now waits for it. */
  const waiting = () => [...seen.values()].filter((s) => s.pendingAt !== null && s.tab.state.kind !== 'none');

  function schedule() {
    clearTimeout(timer);
    const times = waiting().map((s) => s.pendingAt!);
    if (times.length === 0) return;
    const due = Math.min(Math.max(...times) + SETTLE_MS, Math.min(...times) + GROUP_MAX_MS);
    timer = setTimeout(() => { void flush(); }, Math.max(0, due - Date.now()));
  }

  async function flush() {
    const ready = waiting().filter((s) => Date.now() - s.pendingAt! >= SETTLE_MS);
    const notices = ready.map(({ tab }): Notice => ({ title: tab.title, state: tab.state }));
    ready.forEach((s) => { s.pendingAt = null; });
    schedule();
    if (notices.length > 0 && deps.on() && !(await deps.focused())) deps.send(notices);
  }

  return {
    /** *liveSince*: since when what the tabs say is the backend's present; null: it is away,
     *  or nothing has been read from it since it came back. */
    update(tabs: readonly WatchedTab[], liveSince: number | null) {
      const now = Date.now();
      const open = new Set(tabs.map((t) => t.tabId));
      for (const id of [...seen.keys()]) if (!open.has(id)) seen.delete(id);
      for (const tab of tabs) {
        let s = seen.get(tab.tabId);
        // a tab that gets its first session goes on; another session in it starts anew
        if (!s || (s.sessionId !== undefined && s.sessionId !== tab.sessionId)) {
          s = { key: '', tab, asked: null, pendingAt: null, endedAt: null };
          seen.set(tab.tabId, s);
        }
        s.sessionId = tab.sessionId;
        s.tab = tab;
        // a message with no usable time was sent no later than when it was first seen here
        if (tab.asked && tab.asked.key !== s.asked?.key) s.asked = { key: tab.asked.key, at: tab.asked.at ?? now };
        if (liveSince === null) { s.key = ''; s.pendingAt = null; continue; }
        if (tab.state.kind === 'none') continue;
        const key = stateKey(tab.state);
        const before = s.key;
        const { endedAt } = tab;
        const sameTurn = endedAt === s.endedAt;
        s.endedAt = endedAt;
        if (key === before) continue;
        s.key = key;
        s.pendingAt = null;
        if (!before || !worthTelling(tab.state, s.asked?.at, now)) continue;
        // The turn ended while the backend was away: `running` was left over from before, or the
        // transcript only now caught up with it. (The same turn's end known before: it is the
        // work after it that ended now.)
        if (endedAt !== null && endedAt < liveSince && (before === RUNNING || !sameTurn)) continue;
        s.pendingAt = now;
        const held = s;
        void deps.focused().then((f) => {
          if (f && held.key === key && held.pendingAt === now) { held.pendingAt = null; schedule(); }
        });
      }
      schedule();
    },
    dispose() { clearTimeout(timer); seen.clear(); },
  };
}

/** Marks on a user row that a system turn or the Host's agent wrote (backend session_router
 *  `user_row_metadata`). */
const NOT_THE_PERSON = new Set<unknown>(['host', 'wake', 'restart']);

/** The newest message the person sent. Its key stays when the record's id replaces the
 *  bubble's own. */
export function lastPersonMessage(messages: readonly Message[]): { key: string; timestamp: string } | null {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const m = messages[i];
    if (m.role === 'user' && !notSent(m) && !NOT_THE_PERSON.has(m.metadata?.origin)) {
      return { key: m.metadata?.client_id ?? m.id, timestamp: m.timestamp };
    }
  }
  return null;
}

const TITLE_MAX = 80;
const BODY_MAX = 160;
const GROUPED_TITLE_MAX = 40;

/** One line of plain text: no control or text-direction characters and no half of a character
 *  (a title cut inside an emoji has one, and the shell refuses it), cut at whole characters. */
function plain(text: string, max: number): string {
  const line = text.replace(/[\p{Cc}\p{Cs}\p{Zl}\p{Zp}\u200e\u200f\u061c\u202a-\u202e\u2066-\u2069]+/gu, ' ').replace(/\s+/g, ' ').trim();
  const chars = [...line];
  return chars.length > max ? `${chars.slice(0, max - 1).join('')}…` : line;
}

/** The words of one notification. A lock screen shows them: a chat's title and what
 *  happened, and of the conversation only what a single chat's question asks. */
export function noticeText(t: TFunction, notices: readonly Notice[]): { title: string; body: string } {
  if (notices.length === 1) {
    const [{ title, state }] = notices;
    // what is left is the answer's own words: only how many
    const words = state.kind === 'left' ? taskStateLead(t, state) : taskStateText(t, state);
    return { title: plain(title, TITLE_MAX) || 'SwarmAI', body: plain(words, BODY_MAX) };
  }
  const waitsFirst = [...notices].sort((a, b) =>
    Number(b.state.kind === 'waits_for_you') - Number(a.state.kind === 'waits_for_you'));
  return {
    title: tf(t, 'chat.notify.group', '{{count}} chats have news', { count: notices.length }),
    body: waitsFirst.map((n) => `${plain(n.title, GROUPED_TITLE_MAX) || 'SwarmAI'} · ${taskStateLead(t, n.state)}`).join('\n'),
  };
}
