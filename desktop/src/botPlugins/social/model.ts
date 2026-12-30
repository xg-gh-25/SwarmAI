/**
 * model: the rules of the Social Bot's page, without any drawing (docs/design/2026-12-31-social-bot.md,
 * "The page"): one card a topic with a row a channel, the one thing to do next on it, how long a text
 * is as its platform counts, when the next post is written and of what, how the pool of topics is
 * sorted. Nothing here asks which platform it is: a channel says its form, its way and its count.
 *
 * @exports onChannels, wants, openFor, parts, outOf, nextPart, rowsOf, cards, doneToday, putOff, mainRow, running,
 *   needsWatching, asking, asksNow, dateOf, nextTurn, nextTopic, pool, count, limit, noteLimits, problemsLive, canWindow, wasMoved, byTopic, type Row, type Card, type Turn
 */
import { problemsNow, today, type Field, type Limits } from './note';
import type { Coded, Channel, Post, PostRow, Question, Run, SocialBot, Topic } from './routes';

/** From this many ready posts on a channel gets no more (design, "The day"). */
const ENOUGH = 3;

export const running = (run: Run | null): run is Run => !!run && !run.ended_at && !run.result;
/** It changes by itself: read again every few seconds. */
export const needsWatching = (b: SocialBot | undefined) => !!b && (running(b.run) || b.moved === 'moving' || b.channels.some((c) => c.window_state?.open) || b.posts.some((p) => p.state === 'uploading'));

export const onChannels = (b: Pick<SocialBot, 'channels'>) => b.channels.filter((c) => c.settings?.on);
/** Whether the topic is meant for the channel; nothing said: for every one that is on. */
export const wants = (x: Topic, channel: string) => !x.channels || x.channels.includes(channel);
export const openFor = (x: Topic, channel: string) => wants(x, channel) && !x.at[channel];
export const canWindow = (c: Channel) => (c.ways ? c.ways.includes('window') : !!c.window_state || !!c.settings?.window);

// ── one post ──

/** How many texts go out one after another. */
export const parts = (p: Pick<PostRow, 'kind' | 'posts'>) => (p.kind === 'posts' ? Math.max(1, p.posts?.length ?? 1) : 1);
export const outOf = (p: Pick<PostRow, 'sent'>) => new Set((p.sent ?? []).map((s) => s.n));
/** The text that goes out next; null when all are. */
export const nextPart = (p: Pick<PostRow, 'kind' | 'posts' | 'sent'>): number | null => {
  const out = outOf(p);
  for (let n = 0; n < parts(p); n += 1) if (!out.has(n)) return n;
  return null;
};

// ── a topic's card ──

export type Row = { channel: Channel; /** it is being written (again) */ step?: string; why?: Coded | null } & (
  | { is: 'half' | 'window' | 'stopped' | 'ready' | 'published'; post: PostRow }
  | { is: 'sent_back'; /** to be read and taken all the same */ post: PostRow }
  | { is: 'writing' | 'left_out' | 'not_written' | 'said_no' | 'open' | 'written'; post?: undefined });
export interface Card { key: string; topic: Topic | null; title: string; line: string; rows: Row[] }

const waiting = (p: PostRow) => p.state === 'ready' || p.state === 'uploading';
const newest = (a: PostRow, b: PostRow) => Date.parse(b.made_at) - Date.parse(a.made_at);
const keyOf = (p: PostRow) => p.topic_id ?? p.id;

function rowOf(b: SocialBot, key: string, x: Topic | null, channel: Channel): Row | null {
  const mine = b.posts.filter((p) => p.channel === channel.id && keyOf(p) === key).sort(newest);
  const post = mine.find(waiting) ?? mine.find((p) => p.state === 'published');
  const run = b.run && x && b.run.topic_id === x.id ? b.run.channels[channel.id] : undefined;
  const step = running(b.run) && run && run.step !== 'done' ? run.step : undefined;
  if (post) {
    const is = post.state === 'published' ? 'published' : post.state === 'uploading' ? 'window' : outOf(post).size ? 'half' : post.problems.length ? 'stopped' : 'ready';
    return { channel, is, post, step };
  }
  if (step) return { channel, is: 'writing', step };
  // what the last run's review sent back is in the list until something was decided about it
  const back = run?.result === 'rejected' ? mine.find((p) => p.state === 'rejected') : undefined;
  if (back) return { channel, is: 'sent_back', post: back, why: run?.reason };
  if (run?.result === 'failed') return { channel, is: 'not_written', why: run.reason };
  const at = x?.at[channel.id];
  if (at?.state === 'skipped') return { channel, is: 'left_out', why: at.why };
  if (at?.state === 'dropped') return { channel, is: at.why ? 'not_written' : 'said_no', why: at.why };
  if (at?.state === 'writing') return { channel, is: 'writing' };
  // its post is older than the page's list, or was put away
  if (at?.state === 'written') return { channel, is: 'written' };
  return x && !at && channel.settings?.on && wants(x, channel.id) ? { channel, is: 'open' } : null;
}
/** A row for each channel that has something to say about the topic. */
export const rowsOf = (b: SocialBot, key: string, x: Topic | null) => b.channels.flatMap((c) => rowOf(b, key, x, c) ?? []);

const card = (b: SocialBot, p: PostRow): Card => {
  const key = keyOf(p);
  const x = b.topics.find((y) => y.id === p.topic_id) ?? null;
  return { key, topic: x, title: x?.title ?? p.title, line: x?.line ?? p.line, rows: rowsOf(b, key, x).filter((r) => r.is !== 'written') };
};
const once = (rows: PostRow[]) => rows.filter((p, i) => rows.findIndex((q) => keyOf(q) === keyOf(p)) === i);

/** A date as the backend writes a day: "2026-12-31", the person's own. */
export const dateOf = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const later = (x: Topic | null | undefined, now: Date) => !!x?.not_before && x.not_before > dateOf(now);
const isPutOff = (b: SocialBot, p: PostRow, now: Date) => !outOf(p).size && later(b.topics.find((x) => x.id === p.topic_id), now);

/** What can be published now, a card a topic: what is half out first, else the newest. */
export function cards(b: SocialBot, gone: ReadonlySet<string>, now = new Date()): Card[] {
  const rank = (p: PostRow) => (p.state === 'uploading' ? 0 : outOf(p).size ? 1 : 2);
  const ready = b.posts.filter((p) => waiting(p) && !gone.has(p.id) && !isPutOff(b, p, now)).sort((a, c) => rank(a) - rank(c) || newest(a, c));
  return once(ready).map((p) => card(b, p));
}
/** Topics of which all that was written went out today. */
export const doneToday = (b: SocialBot, shown: Card[], now = new Date()): Card[] =>
  once(b.posts.filter((p) => p.state === 'published' && today(p.published_at, now)).sort((a, c) => Date.parse(c.published_at ?? '') - Date.parse(a.published_at ?? '')))
    .filter((p) => !shown.some((c) => c.key === keyOf(p))).map((p) => card(b, p));
/** Written, and put off to another day. */
export const putOff = (b: SocialBot, now = new Date()): Card[] => once(b.posts.filter((p) => waiting(p) && isPutOff(b, p, now)).sort(newest)).map((p) => card(b, p));

const TO_DO: Row['is'][] = ['window', 'half', 'ready', 'stopped'];
/** The one thing to do next on a card. */
export const mainRow = (rows: Row[]): Row | undefined => {
  for (const is of TO_DO) { const r = rows.find((x) => x.is === is); if (r) return r; }
  return undefined;
};

/** Published, a topic each with its posts, newest first. */
export function byTopic(posts: PostRow[]): Array<{ key: string; posts: PostRow[] }> {
  const out = posts.filter((p) => p.state === 'published').sort((a, b) => Date.parse(b.published_at ?? '') - Date.parse(a.published_at ?? ''));
  return once(out).map((p) => ({ key: keyOf(p), posts: out.filter((q) => keyOf(q) === keyOf(p)) }));
}

// ── topics ──

export const asking = (x: Topic): Question[] => x.questions.filter((q) => !q.answer);
/** The topics that go on only once the person answered, unless they put them off. */
export const asksNow = (b: SocialBot, gone: ReadonlySet<string>, now = new Date()): Topic[] => {
  const on = onChannels(b);
  return b.topics.filter((x) => x.waits && !x.out && !later(x, now) && asking(x).length > 0 && !gone.has(`ask-${x.id}`) && (!on.length || on.some((c) => openFor(x, c.id))));
};
/** The pool, in the order it is written in. `done`: nothing is open for a channel that is on. */
export function pool(b: SocialBot, gone: ReadonlySet<string>, now = new Date()) {
  const on = onChannels(b);
  const all = b.topics.filter((x) => !gone.has(x.id));
  const live = all.filter((x) => !x.out);
  const open = live.filter((x) => !on.length || on.some((c) => openFor(x, c.id)));
  const next = nextTopic(b, now);
  return {
    next: open.filter((x) => x === next),
    waits: open.filter((x) => x !== next && x.waits),
    open: open.filter((x) => x !== next && !x.waits),
    done: live.filter((x) => !open.includes(x)),
    out: all.filter((x) => x.out),
  };
}

export type Turn = { is: 'off' | 'none' | 'full' | 'soon' } | { is: 'today' | 'tomorrow' | 'day'; date: Date; channels: Channel[] };
const weekday = (d: Date) => (d.getDay() + 6) % 7;
const isBefore = (at: string, now: Date) => { const [h, m] = at.split(':').map(Number); return now.getHours() * 60 + now.getMinutes() < h * 60 + m; };
/** The channels a run of *date* writes for: those that are on, have that weekday and fewer than three waiting;
 *  for the day it is the backend says it (`due`). */
export function due(b: SocialBot, date: Date, now = date): Channel[] {
  if (dateOf(date) === dateOf(now)) return onChannels(b).filter((c) => c.due);
  return onChannels(b).filter((c) => c.settings?.days.includes(weekday(date))
    && b.posts.filter((p) => p.channel === c.id && waiting(p)).length < ENOUGH);
}
/** When the timer writes next, and for which channels (`due`). `soon`: today's run waits for the model. */
export function nextTurn(b: SocialBot, now = new Date()): Turn {
  if (!b.settings?.enabled) return { is: 'off' };
  const on = onChannels(b).filter((c) => c.settings?.days.length);
  if (!on.length) return { is: 'none' };
  if (b.run?.result === 'waiting' && today(b.run.started_at, now)) return { is: 'soon' };
  if (on.every((c) => b.posts.filter((p) => p.channel === c.id && waiting(p)).length >= ENOUGH)) return { is: 'full' };
  for (let i = 0; i < 8; i += 1) {
    const date = new Date(now);
    date.setDate(now.getDate() + i);
    if (!i && (!isBefore(b.settings.at, now) || b.run?.timer_day === dateOf(now) || running(b.run))) continue;
    const channels = due(b, date, now);
    if (channels.length) return { is: i === 0 ? 'today' : i === 1 ? 'tomorrow' : 'day', date, channels };
  }
  return { is: 'none' };
}
/** What it takes then: the one the person marked, else the first that can be written. */
export function nextTopic(b: SocialBot, now = new Date()): Topic | undefined {
  const turn = nextTurn(b, now);
  const its = 'channels' in turn ? turn.channels : onChannels(b);
  const day = 'date' in turn ? turn.date : now;
  const can = (x: Topic) => !x.out && !x.waits && !later(x, day) && its.some((c) => openFor(x, c.id));
  return b.topics.find((x) => x.next && can(x)) ?? b.topics.find(can);
}

// ── how long a text is, and what stops it ──

/** The signs X counts as one; every other is two (CJK, most symbols). */
const LIGHT: Array<[number, number]> = [[0, 0x10ff], [0x2000, 0x200d], [0x2010, 0x201f], [0x2032, 0x2037]];
/** What X makes a link of, also without its https (the same as the backend's, bot_plugins/social/channels.py): it ends
 *  at a space, at any sign that is not plain ASCII, and before the punctuation of the sentence. */
const LINK = /https?:\/\/[!-~]*[a-z0-9/=&#_-]|(?<![a-z0-9@._-])(?:[a-z0-9-]{1,63}\.){1,4}(?:com|cn|org|net|io|dev|ai|app|co|me|ly|cc|gg|tv|to|xyz|top|info|edu|gov|link|site|page)(?![a-z0-9_-])(?:\/(?:[!-~]*[a-z0-9/=&#_-])?)?/gi;
const signs = (text: string): string[] => {
  const S = (Intl as unknown as { Segmenter?: new (l?: string, o?: object) => { segment: (s: string) => Iterable<{ segment: string }> } }).Segmenter;
  return S ? Array.from(new S(undefined, { granularity: 'grapheme' }).segment(text), (x) => x.segment) : [...text];
};
/** As the platform counts: each sign one, or X's way (a link 23, CJK and emoji 2). */
export function count(how: Channel['count'], text: string): number {
  const s = text.normalize('NFC').trim();
  if (how !== 'x') return [...s].length;
  const links = s.match(LINK)?.length ?? 0;
  return links * 23 + signs(s.replace(LINK, '')).reduce((n, g) => n + (/\p{Extended_Pictographic}|\p{Regional_Indicator}/u.test(g) && !/^[\d#*©®]$/.test(g) ? 2
    : [...g].reduce((m, ch) => m + (LIGHT.some(([a, z]) => ch.codePointAt(0)! >= a && ch.codePointAt(0)! <= z) ? 1 : 2), 0)), 0);
}
export const limit = (c: Channel, name: string): number | undefined => c.limits[name]?.value;
/** The limits of a post with a title and a text, for what the publishing engine counts. */
export const noteLimits = (c: Channel): Limits => ({
  title_min: limit(c, 'title_min') ?? 0, title_max: limit(c, 'title_max') ?? Infinity, body_min: limit(c, 'body_min') ?? 0,
  body_max: limit(c, 'body_max') ?? Infinity, tags_max: limit(c, 'tags_max') ?? Infinity, page_max: limit(c, 'page_max') ?? Infinity });

export const partField = (n: number) => `post-${n}`;
/** What stops the post now: what the backend found, with the lengths counted anew for what is being
 *  changed, so it is said while typing. */
export function problemsLive(p: Pick<Post, 'kind' | 'posts' | 'problems'>, edited: Partial<Record<string, string>>, c: Channel): Coded[] {
  if (p.kind !== 'posts') return problemsNow(p.problems, edited as Partial<Record<Field, string>>, noteLimits(c));
  const max = limit(c, 'text_max');
  const typed = (p.posts ?? []).flatMap((_, i): Coded[] => {
    const text = edited[partField(i)];
    if (text === undefined || (max === undefined && text.trim())) return [];
    const n = count(c.count, text);
    return n && (max === undefined || n <= max || c.limits.text_max?.stops === false) ? [] : [{ code: 'post_length', params: { post: i + 1, n, max } }];
  });
  const old = p.problems.filter((x) => x.code !== 'post_length' || edited[partField(Number(x.params?.post) - 1)] === undefined);
  return [...typed, ...old];
}

/** A channel that was filled in a window before the move and goes out by hand now: it still has a post
 *  from before, or its topic, and neither has evidence. A film of today has none either. */
export const wasMoved = (b: SocialBot) => b.channels.find((c) => canWindow(c) && c.settings && !c.settings.window
  && (b.posts.some((p) => p.channel === c.id && p.kind !== 'film' && p.core_version == null) || b.topics.some((x) => x.at[c.id]?.state === 'written' && !x.core)));
