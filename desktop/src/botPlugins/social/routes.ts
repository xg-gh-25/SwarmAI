/**
 * routes: the Social Bot (`/api/social`; the shapes are those of docs/design/2026-12-31-social-bot.md,
 * "Shapes" and "Routes").
 *
 * `null` in a shape is "not known": it is shown as a dash, never as 0. Nothing here publishes: `upload` fills
 * the platform's page in a visible window, the person presses publish. No address a browser opens is made here
 * but those of a post's own pictures: one of a platform comes from the backend (`Post.addresses`). What the Bot
 * holds is the person's: each read carries their caller key, and a picture's address the post's own (`media`).
 *
 * @exports social, pictureUrl, filmUrl, NUMBERS, STEPS, type SocialBot and the shapes of its parts
 */
import api from '../../services/api';
import { getApiBaseUrl } from '../../services/tauri';

export interface Coded { code: string; params?: Record<string, unknown> }

export interface SocialLine { id: string; name: string; about: string }
/** `id`: issued by the backend, absent on one just added. */
export interface SocialSource { id?: string; path: string; pattern: string }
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
  problems: Coded[];
  made_at: string; published_at: string | null; published_by: 'seen' | 'person' | null;
  judgment: string | null; edited_at: string | null; last_read: NoteRead | null;
  /** opens its pictures and film, until the backend starts again */
  media: string;
}
export interface Note extends Omit<NoteRow, 'last_read'> { body: string; reads: NoteRead[]; comments: Comment[] }

export interface Comment {
  id: string; note_id: string; text: string; at: string | null; /** null: not read yet */ kind: 'question' | 'agrees' | 'disagrees' | 'other' | null;
  same_as: string | null; state: 'open' | 'answered' | 'ignored' | 'topic'; how: NoteRead['how'];
  /** what could be said, and where it stands: null for the post itself */
  points?: Array<{ text: string; source: string | null }>;
}

export interface Finding extends Coded {
  id: string; about: 'note' | 'asked'; comment_ids: string[]; text: string;
  evidence: Array<{ note_id: string; value: number | null }>;
  state: 'applied' | 'suggested' | 'withdrawn' | 'declined'; made_at: string; decided_at: string | null;
}

/** `what`: what is left to the person, in the words of the platform's page, joined by "、". */
export interface WindowStep { id: 'sign_in' | 'choose' | 'upload' | 'fill' | 'publish'; state: 'todo' | 'now' | 'done' | 'person'; what?: string }
export interface SocialWindow {
  open: boolean; for: 'upload' | 'read' | 'home' | null; note_id: string | null; steps: WindowStep[];
  filled: boolean; last_read_at: string | null; error: Coded | null;
  /** a step of it runs */
  busy?: boolean;
}

/** What a picture of the numbers page says; nothing is saved by reading it. */
export interface Found { found: Partial<Numbers>; comments: string[] }
/** `posts`: the texts of a post that is made of them (docs/design/2026-12-31-social-bot.md). */
export interface NoteEdit { title?: string; body?: string; tags?: string[]; posts?: string[]; edited_at: string | null }

export type Texts = Record<string, string>;

/** What all channels share. `language`: the person's own, for topics, questions and messages. */
export interface Shared {
  lines: SocialLine[]; sources: SocialSource[]; use_signals: boolean; banned: string[];
  /** what holds in anything that is published */
  stance: string;
  /** the person's own addresses, the only ones a post may have */
  links: string[];
  at: string; enabled: boolean; notify: boolean; min_score: number; language: string;
}
/** `days`: the weekdays it gets a post, 0 is Monday. `window`: filled in a Chrome window. */
export interface ChannelSettings { on: boolean; days: number[]; reader: string; voice: string; language: string; account: string; window: boolean }

export interface Limit { value: number; stops: boolean; source: string; checked: string }
/** A rule of the platform, with where it says so and the day that was read. */
export interface RedLine { text: Texts; source: string; checked: string }
export type Way = 'by_hand' | 'intent' | 'window';
export interface Channel {
  id: string; names: Texts; kinds: Array<Post['kind']>;
  /** the language its handbook writes in: proposed for a new one */
  language?: string;
  /** how its posts go out now */
  way: Way;
  /** every way it has; absent: `way` alone */
  ways?: Way[];
  /** by name, as the handbook has them: title_max, body_max, page_max, and text_max for one text of a post made of texts */
  limits: Record<string, Limit>; count: 'each' | 'x'; links: 'none' | 'own';
  /** `say`: what to do there, a sentence with the platform's own words in it */
  ai_label: { must: boolean; say: Texts; source: string; checked: string } | null;
  red_lines: RedLine[];
  /** what is counted there */
  numbers: NumberName[];
  /** it gets a post today */
  due: boolean;
  /** the oldest day a rule of it was read */
  checked: string;
  set_up: boolean; settings: ChannelSettings | null; window_state: SocialWindow | null;
}

export type BlockKind = 'number' | 'story' | 'steps' | 'fact' | 'quote' | 'limit';
/** One piece of evidence. `own`: only this person could have it (the server says so). */
export interface Block { id: string; kind: BlockKind; text: string; holds_when: string; from: string; own: boolean }
export interface Core { version: number; made_at: string; blocks: Block[] }
export interface Question { id: string; text: string; why: string; answer: string | null }
/** How a topic stands with one channel; none: it is open there. */
export interface Stand { state: 'writing' | 'written' | 'skipped' | 'dropped'; why: Coded | null; note_id: string | null }
export interface Topic {
  id: string; line: string; title: string; claim: string; sources: string[];
  from: 'sources' | 'person' | 'comments'; comment_ids: string[]; created_at: string;
  /** what the reader wrote, on one made from comments */
  question?: string | null;
  next: boolean; out: boolean; not_before: string | null;
  /** null: every channel that is on */
  channels: string[] | null;
  core: Core | null; questions: Question[]; at: Record<string, Stand>;
  /** nothing of it is written before the person answered */
  waits?: boolean;
}

export interface Sent { n: number; url: string | null; at: string }
/** What a post has beside a note of the publishing engine. All may be absent on one made before. */
interface OfPost {
  channel: string;
  /** of a post made of texts, 1 to 6 */
  posts?: string[];
  core_version?: number | null; blocks?: Block[]; template?: string; angle?: string; remark?: string | null;
  /** the channel whose post it is too close to */
  alike?: string | null;
  sent?: Sent[];
  /** its evidence changed since it was written */
  stale?: boolean;
  /** what the person's browser opens for it. `intent`: the platform's own window, one address a text; null for one
   *  that is out, that something stops, or that answers a post whose link nobody pasted */
  addresses?: { publish: string; home: string; intent?: Array<string | null> };
}
export type PostRow = NoteRow & OfPost;
export type Post = Note & Partial<OfPost>;

export const STEPS = ['material', 'core', 'plan', 'channels'] as const;
export interface ChannelRun { step: 'writing' | 'review' | 'pages' | 'done'; result: 'ready' | 'rejected' | 'skipped' | 'failed' | null; reason: Coded | null; note_id: string | null }
export interface Run {
  id: string; by: 'timer' | 'person'; topic_id: string | null; timer_day?: string | null;
  step: typeof STEPS[number] | 'done'; channels: Record<string, ChannelRun>;
  /** what the person had asked for, of one that waits or failed */
  asked?: { channels: string[] | null; remark: string | null } | null;
  started_at: string; ended_at: string | null; result: 'made' | 'asked' | 'nothing' | 'failed' | 'waiting' | null; reason: Coded | null;
  /** what draws the pictures is being installed: minutes, once */
  installing?: boolean;
}

export interface SocialBot {
  set_up: boolean;
  /** false where the service does not run (a Hive, a second backend) */
  here: boolean;
  settings: Shared | null;
  /** what the publishing Bot kept, being brought over: `failed` makes nothing until it is tried again */
  moved: 'moving' | 'failed' | null;
  channels: Channel[]; run: Run | null; topics: Topic[];
  /** every ready one, those published in the last 30 days, and what the last run's review sent back */
  posts: PostRow[];
  questions_open: number; can_notify?: boolean; set_aside?: string[];
}
/** One channel in full. */
export interface ChannelPage {
  notes: PostRow[]; comments: Comment[]; findings: Finding[]; totals: { days: number; notes: number } & Partial<Record<NumberName, number | null>>;
  window_state: SocialWindow | null; learning?: boolean;
}

export interface TopicChange { next?: boolean; before?: string | null; out?: boolean; not_before?: string | null; channels?: string[] | null; at?: Record<string, 'open' | 'dropped'> }
export interface Make { topic_id?: string; channels?: string[]; remark?: string }

const at = (...parts: Array<string | number>) => ['/social', ...parts].map((x, i) => (i ? encodeURIComponent(x) : x)).join('/');

type Row = Pick<NoteRow, 'id' | 'edited_at' | 'made_at' | 'media'>;
/** The stamp makes a picture drawn again a new address: the web view keeps what it loaded. */
const media = (platform: string, note: Row, ...what: Array<string | number>) =>
  `${getApiBaseUrl()}/api${at(platform, 'notes', note.id, ...what)}?k=${encodeURIComponent(note.media)}&v=${encodeURIComponent(note.edited_at ?? note.made_at)}`;
/** Page `n` from 1; of a film, page 1 is its cover. */
export const pictureUrl = (platform: string, note: Row, n: number) => media(platform, note, 'pages', n);
export const filmUrl = (platform: string, note: Row) => media(platform, note, 'film');

export const social = {
  page: async () => (await api.get<SocialBot>(at(), { callerKeyOnRead: true })).data,
  channel: async (id: string) => (await api.get<ChannelPage>(at(id), { callerKeyOnRead: true })).data,
  move: async () => { await api.post(at('move')); },
  setUp: async (settings: Shared, channels: Record<string, ChannelSettings>) => { await api.post(at('setup'), { ...settings, channels }); },
  saveShared: async (settings: Shared) => { await api.put(at('settings'), settings); },
  /** Turning a new one on is this. */
  saveChannel: async (id: string, settings: ChannelSettings) => { await api.put(at(id, 'settings'), settings); },
  topic: async (id: string, change: TopicChange) => { await api.patch(at('topics', id), change); },
  /** `write`: with these, also when a question has no answer. */
  answers: async (id: string, answers: Record<string, string>, write?: boolean) => { await api.put(at('topics', id, 'answers'), { answers, ...(write && { write }) }); },
  /** Refused with 409 when `version` is not the stored one. */
  core: async (id: string, version: number, blocks: Array<Omit<Block, 'id' | 'own'> & { id?: string }>) => { await api.put(at('topics', id, 'core'), { version, blocks }); },
  /** The run as it stands: one the model cannot be reached for is `waiting` at once. */
  make: async (what: Make) => (await api.post<Run>(at('make'), what)).data,
  note: async (p: string, id: string) => (await api.get<Post>(at(p, 'notes', id), { callerKeyOnRead: true })).data,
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
  comment: async (p: string, id: string, change: { state: 'answered' | 'ignored' }) => { await api.patch(at(p, 'comments', id), change); },
  commentTopic: async (p: string, id: string) => (await api.post<Topic>(at(p, 'comments', id, 'topic'))).data,
  finding: async (p: string, id: string, state: 'applied' | 'withdrawn' | 'declined') => { await api.patch(at(p, 'findings', id), { state }); },
  /** Text `n` is out; after the last one the post is published. */
  sent: async (channel: string, id: string, n: number, url?: string) => { await api.post(at(channel, 'notes', id, 'sent'), { n, ...(url && { url }) }); },
  /** Opens the folder of its pictures. */
  reveal: async (channel: string, id: string) => { await api.post(at(channel, 'notes', id, 'reveal')); },
};
