/**
 * social: the publishing Bot (`/api/social/{platform}`; the shapes are those of
 * docs/design/2026-12-29-publishing-bot.md, "Shapes" and "Routes").
 *
 * `null` in a shape is "not known": it is shown as no data yet, never as 0. Nothing here
 * publishes: `upload` fills the platform's page in a visible window, the person presses publish.
 * An address of a picture or a film is made from ids the backend issued. What the Bot holds is
 * the person's: each read carries their caller key, and a picture's address the note's own (`media`).
 *
 * @exports socialService, pictureUrl, filmUrl, PUBLISH_PLATFORMS, and the shapes
 */
import api from '../../services/api';
import { getApiBaseUrl } from '../../services/tauri';

/** The platforms this app has a page for: each id is also its Bot's id. */
export const PUBLISH_PLATFORMS = ['xiaohongshu'] as const;

export interface Coded { code: string; params?: Record<string, unknown> }

export interface SocialLine { id: string; name: string; about: string }
/** `id`: issued by the backend, absent on one just added. */
export interface SocialSource { id?: string; path: string; pattern: string }
export interface SocialSettings {
  lines: SocialLine[];
  voice: string;
  reader: string;
  sources: SocialSource[];
  use_signals: boolean;
  banned: string[];
  min_score: number;
  at: string;
  enabled: boolean;
  notify: boolean;
  language: string;
  account: string;
}

export interface Topic {
  id: string; line: string; title: string; claim: string; sources: string[];
  from: 'sources' | 'person' | 'comments'; comment_ids: string[];
  state: 'open' | 'next' | 'writing' | 'written' | 'dropped'; created_at: string;
  /** what the reader wrote, on one made from comments */
  question?: string | null;
  /** why it was put away, when a run did */
  reason?: Coded | null;
}

export const NUMBERS = ['shown', 'cover_rate', 'views', 'likes', 'collects', 'comments', 'shares', 'follows'] as const;
export type NumberName = typeof NUMBERS[number];
/** `cover_rate` is a fraction (0.12 is 12 %). */
export type Numbers = Record<NumberName, number | null>;
export interface NoteRead extends Numbers { at: string; day: number; how: 'page' | 'screenshot' | 'person' }

export type NoteState = 'ready' | 'uploading' | 'published' | 'rejected' | 'dropped';
/** A note as the page's list has it. */
export interface NoteRow {
  id: string; state: NoteState; kind: 'pages' | 'film' | 'posts'; line: string; topic_id: string | null;
  title: string; tags: string[]; pages: number | null; film_s: number | null;
  sources: Array<{ ref: string; title: string }>;
  score: number | null; review: { changes: Array<{ what: string; why: string }>; reason: string };
  form: { cover: string; title: string };
  problems: Coded[];
  made_at: string; published_at: string | null; published_by: 'seen' | 'person' | null;
  judgment: string | null; edited_at: string | null; last_read: NoteRead | null;
  /** opens its pictures and film, until the backend starts again */
  media: string;
}
export interface Note extends Omit<NoteRow, 'last_read'> { body: string; reads: NoteRead[]; comments: SocialComment[] }

export interface SocialComment {
  id: string; note_id: string; text: string; at: string | null; /** null: not read yet */ kind: 'question' | 'agrees' | 'disagrees' | 'other' | null;
  same_as: string | null; state: 'open' | 'answered' | 'ignored' | 'topic'; draft: string; how: NoteRead['how'];
}

export interface Finding extends Coded {
  id: string; about: 'line' | 'kind' | 'cover' | 'title' | 'note' | 'asked'; comment_ids: string[]; text: string;
  evidence: Array<{ note_id: string; value: number | null }>;
  state: 'applied' | 'suggested' | 'waiting' | 'withdrawn' | 'declined'; made_at: string; decided_at: string | null;
}

export const RUN_STEPS = ['material', 'writing', 'review', 'pages'] as const;
export interface SocialRun {
  id: string; by: 'timer' | 'person'; topic_id: string | null; step: typeof RUN_STEPS[number] | 'done';
  started_at: string; ended_at: string | null;
  result: 'ready' | 'rejected' | 'nothing' | 'failed' | 'waiting' | null; reason: Coded | null; note_ids: string[];
  /** what draws the pages is being installed: minutes, once */
  installing?: boolean;
}

/** `what`: what is left to the person, in the words of the platform's page, joined by "、". */
export interface WindowStep { id: 'sign_in' | 'choose' | 'upload' | 'fill' | 'publish'; state: 'todo' | 'now' | 'done' | 'person'; what?: string }
export interface SocialWindow {
  open: boolean; for: 'upload' | 'read' | 'home' | null; note_id: string | null; steps: WindowStep[];
  filled: boolean; last_read_at: string | null; error: Coded | null;
  /** a step of it runs */
  busy?: boolean;
}

export interface Limits { title_min: number; title_max: number; body_min: number; body_max: number; tags_max: number; page_max: number }
export interface SocialPage {
  set_up: boolean;
  /** false where the service does not run (a Hive, a second backend) */
  here: boolean;
  /** what just came in is still being read and judged: a comment's kind, a post's judgment */
  learning?: boolean;
  /** false: no message can reach the person (no Slack connected) */
  can_notify?: boolean;
  /** files that could not be read and were renamed */
  set_aside?: string[];
  platform: { id: string; limits: Limits };
  settings: SocialSettings | null;
  run: SocialRun | null;
  window: SocialWindow | null;
  notes: NoteRow[];
  topics: Topic[];
  comments: SocialComment[];
  findings: Finding[];
  totals: { days: number; notes: number; views: number | null; likes: number | null; collects: number | null; comments: number | null; follows: number | null };
}

/** What a picture of the numbers page says; nothing is saved by reading it. */
export interface Found { found: Partial<Numbers>; comments: string[] }
/** `posts`: the texts of a post that is made of them (docs/design/2026-12-31-social-bot.md). */
export interface NoteEdit { title?: string; body?: string; tags?: string[]; posts?: string[]; edited_at: string | null }

const at = (platform: string, ...parts: Array<string | number>) => ['/social', platform, ...parts].map((x, i) => (i ? encodeURIComponent(x) : x)).join('/');
type Row = Pick<NoteRow, 'id' | 'edited_at' | 'made_at' | 'media'>;
/** The stamp makes a picture drawn again a new address: the web view keeps what it loaded. */
const media = (platform: string, note: Row, ...what: Array<string | number>) =>
  `${getApiBaseUrl()}/api${at(platform, 'notes', note.id, ...what)}?k=${encodeURIComponent(note.media)}&v=${encodeURIComponent(note.edited_at ?? note.made_at)}`;
/** Page `n` from 1; of a film, page 1 is its cover. */
export const pictureUrl = (platform: string, note: Row, n: number) => media(platform, note, 'pages', n);
export const filmUrl = (platform: string, note: Row) => media(platform, note, 'film');

export const socialService = {
  page: async (p: string) => (await api.get<SocialPage>(at(p), { callerKeyOnRead: true })).data,
  note: async (p: string, id: string) => (await api.get<Note>(at(p, 'notes', id), { callerKeyOnRead: true })).data,
  setUp: async (p: string, settings: SocialSettings) => { await api.post(at(p, 'setup'), settings); },
  saveSettings: async (p: string, settings: SocialSettings) => { await api.put(at(p, 'settings'), settings); },
  /** Refused with 409 when the note was changed since `edited_at`. */
  edit: async (p: string, id: string, edit: NoteEdit) => { await api.put(at(p, 'notes', id), edit); },
  /** `seen`: the state the page showed, so that a click on an old page undoes nothing newer. */
  setState: async (p: string, id: string, to: 'ready' | 'dropped' | 'published', seen: NoteState) => { await api.post(at(p, 'notes', id, 'state'), { to, seen }); },
  upload: async (p: string, id: string) => { await api.post(at(p, 'notes', id, 'upload')); },
  window: async (p: string, what: 'open' | 'front' | 'read') => (await api.post<SocialWindow>(at(p, 'window', what))).data,
  readPictures: async (p: string, id: string, pictures: File[]) => {
    const form = new FormData();
    pictures.forEach((f) => form.append('pictures', f));
    return (await api.post<Found>(at(p, 'notes', id, 'reads', 'screenshot'), form)).data;
  },
  saveRead: async (p: string, id: string, read: Found & { how: 'screenshot' | 'person' }) => { await api.post(at(p, 'notes', id, 'reads'), read); },
  topic: async (p: string, id: string, change: { state?: Topic['state']; before?: string | null }) => { await api.patch(at(p, 'topics', id), change); },
  /** The run as it stands: one the model cannot be reached for is `waiting` at once. */
  make: async (p: string, topic?: string) => (await api.post<SocialRun>(at(p, 'make'), topic ? { topic_id: topic } : {})).data,
  comment: async (p: string, id: string, change: { state?: 'answered' | 'ignored'; draft?: string }) => { await api.patch(at(p, 'comments', id), change); },
  commentTopic: async (p: string, id: string) => (await api.post<Topic>(at(p, 'comments', id, 'topic'))).data,
  finding: async (p: string, id: string, state: 'applied' | 'withdrawn' | 'declined') => { await api.patch(at(p, 'findings', id), { state }); },
};
