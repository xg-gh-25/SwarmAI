/**
 * routes: the Social Bot (`/api/social`; the shapes are those of docs/design/2026-12-31-social-bot.md,
 * "Shapes" and "Routes"). What is about one post stays the publishing engine's
 * (../publishing/social `socialService`, whose first argument is the channel).
 *
 * `null` in a shape is "not known": it is shown as a dash, never as 0. Nothing here publishes, and no
 * address is made here: one that is opened comes from the backend (`Post.address`).
 *
 * @exports social, type SocialBot and the shapes of its parts
 */
import api from '../../services/api';
import type { Coded, Finding, Note, NoteEdit, NoteRow, SocialComment, SocialLine, SocialPage, SocialSource, SocialWindow } from '../publishing/social';

export type { Coded };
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
  /** what to open now to publish it: the platform's page, or its own window with the next text in it */
  address?: string | null;
}
export type PostRow = NoteRow & OfPost;
export type Post = Note & Partial<OfPost>;

export const STEPS = ['material', 'core', 'plan', 'channels'] as const;
export interface ChannelRun { step: 'writing' | 'review' | 'pages' | 'done'; result: 'ready' | 'rejected' | 'skipped' | 'failed' | null; reason: Coded | null; note_id: string | null }
export interface Run {
  id: string; by: 'timer' | 'person'; topic_id: string | null; timer_day?: string | null;
  step: typeof STEPS[number] | 'done'; channels: Record<string, ChannelRun>;
  started_at: string; ended_at: string | null; result: 'made' | 'asked' | 'nothing' | 'failed' | 'waiting' | null; reason: Coded | null;
}

export interface SocialBot {
  set_up: boolean;
  /** false where the service does not run (a Hive, a second backend) */
  here: boolean;
  settings: Shared | null;
  /** what the publishing Bot kept, being brought over: `failed` makes nothing until it is tried again */
  moved: 'moving' | 'failed' | null;
  channels: Channel[]; run: Run | null; topics: Topic[];
  /** every ready one, and those published in the last 30 days */
  posts: PostRow[];
  questions_open: number; can_notify?: boolean; set_aside?: string[];
}
export interface Comment extends Omit<SocialComment, 'draft'> { points?: Array<{ text: string; source: string }> }
/** One channel in full. */
export interface ChannelPage {
  notes: PostRow[]; comments: Comment[]; findings: Finding[]; totals: SocialPage['totals'];
  window_state: SocialWindow | null; learning?: boolean;
}

export interface TopicChange { next?: boolean; before?: string | null; out?: boolean; not_before?: string | null; channels?: string[] | null; at?: Record<string, 'open' | 'dropped'> }
export interface Make { topic_id?: string; channels?: string[]; remark?: string }

const at = (...parts: Array<string | number>) => ['/social', ...parts].map((x, i) => (i ? encodeURIComponent(x) : x)).join('/');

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
  edit: async (channel: string, id: string, edit: NoteEdit) => { await api.put(at(channel, 'notes', id), edit); },
  /** Text `n` is out; after the last one the post is published. */
  sent: async (channel: string, id: string, n: number, url?: string) => { await api.post(at(channel, 'notes', id, 'sent'), { n, ...(url && { url }) }); },
  /** Opens the folder of its pictures. */
  reveal: async (channel: string, id: string) => { await api.post(at(channel, 'notes', id, 'reveal')); },
};
