/**
 * auto — automatic replies of the Inbox Bot (`/api/inbox/auto`; the shapes mirror
 * `backend/bot_plugins/inbox/schemas.py`, design docs/design/2026-12-28-inbox-auto-reply.md).
 *
 * Nothing here sends a message: `now` only ends the wait, and the program checks everything
 * again. `takeBack` deletes on its second call (`confirm`), after the first said what.
 *
 * @exports inboxAutoService, AutoOut, AutoReplyOut, AutoSettings, HeldBackOut
 */
import api from '../../services/api';

export type AutoMode = 'off' | 'trial' | 'on';
export type AutoWriter = 'assistant' | 'colleague';
export type AutoMark = 'right' | 'wrong';

export interface AutoSettings {
  mode: AutoMode;
  since: string;
  /** user names the person is always asked about */
  ask_for: string[];
  /** ask about everybody but `only_for` */
  only_some: boolean;
  only_for: string[];
  /** an assistant that writes from a colleague's own account */
  assistants: Array<{ account: string; name: string }>;
  /** what colleagues may be answered from, beside the person's own messages they can see */
  brains: string[];
  files: string[];
  sign: boolean;
}

export interface AutoSource { kind: 'said' | 'brain' | 'file'; label: string; url: string; text: string }

export interface AutoReplyOut {
  id: string;
  item_id: string;
  state: 'waiting' | 'sending' | 'would_send' | 'sent' | 'unknown' | 'failed' | 'taken_back' | 'held' | 'stopped';
  line: string;
  reason: string;
  params: Record<string, string | number>;
  author: string;
  /** The colleague whose account an assistant wrote it from; '' otherwise. */
  account_name: string;
  where: string;
  message: string;
  message_url: string;
  text: string;
  /** why it could be answered */
  why: string;
  sources: AutoSource[];
  writer: { who: AutoWriter; name: string; why: string; corrected: AutoWriter | null } | null;
  mark: AutoMark | null;
  due_at: string | null;
  at: string;
  url: string;
  can_take_back: boolean;
}

export interface AutoOut {
  settings: AutoSettings;
  /** 'changed': written outside this page, so set aside; 'unchecked': cannot be read now */
  outside: '' | 'changed' | 'unchecked';
  /** what holds now: off while the Bot is paused */
  mode_now: AutoMode;
  has_directory: boolean;
  marks: { right: number; wrong: number };
  waiting: AutoReplyOut[];
  trial: AutoReplyOut[];
  answered: AutoReplyOut[];
}

export interface HeldBackOut {
  at: string | null;
  people: Array<{ name: string; rule: 'chain' | 'level' | 'directory_sender'; height: number }>;
  problem: '' | 'no_directory' | 'no_slack' | 'directory_you' | 'directory_silent' | 'slack_silent';
}

export interface TakeBackOut { done: boolean; text: string; to: string; preview: string }

const at = (id: string, what: string) => `/inbox/auto/${encodeURIComponent(id)}/${what}`;

export const inboxAutoService = {
  get: async () => (await api.get<AutoOut>('/inbox/auto')).data,
  save: async (changes: Partial<Omit<AutoSettings, 'since'>>) => (await api.put<AutoOut>('/inbox/auto/settings', changes)).data,
  /** Answers only the person, so this read carries their key (`callerKey.ts`). */
  heldBack: async (again = false) =>
    (await api.get<HeldBackOut>('/inbox/auto/held-back', { params: { again }, callerKeyOnRead: true })).data,
  stop: async (id: string) => (await api.post<AutoOut>(at(id, 'stop'))).data,
  now: async (id: string) => (await api.post<AutoOut>(at(id, 'now'))).data,
  mark: async (id: string, mark: AutoMark | null) => (await api.post<AutoOut>(at(id, 'mark'), { mark })).data,
  writer: async (id: string, who: AutoWriter) => (await api.post<AutoOut>(at(id, 'writer'), { who })).data,
  takeBack: async (id: string, confirm = false) => (await api.post<TakeBackOut>(at(id, 'take-back'), { confirm })).data,
};
