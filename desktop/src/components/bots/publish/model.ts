/**
 * model: the rules of the publishing Bot's page, without any drawing: which card comes first,
 * when the next note is written, what stops an upload while the person types, which comments
 * say the same, how a number is written (docs/design/2026-12-29-publishing-bot.md).
 *
 * @exports today, mainOf, nextWhen, isRunning, needsWatching, textOf, tagsOf, problemsNow, commentGroups, openComments,
 *   openTopics, numberText, rateText, readAtUpload, newestRead, readsOf, parseCount, parsePercent, newLineId,
 *   emptySettings, FIELDS
 */
import { dayKey } from '../../inbox/parts';
import { NUMBERS } from '../../../services/social';
import type { Coded, Limits, Note, NoteRead, NoteRow, SocialComment, SocialPage, SocialRun, SocialSettings, Topic } from '../../../services/social';

/** From this many finished notes on the timer writes no more (design, "How a note is made"). */
const ENOUGH_READY = 3;

export type Main =
  | { kind: 'window' | 'note' | 'published'; note: NoteRow }
  | { kind: 'writing'; run: SocialRun }
  | { kind: 'nothing'; run: SocialRun | null };

export const today = (iso: string | null | undefined, now = new Date()) => !!iso && dayKey(iso) === dayKey(now.toISOString());
const newest = (a: NoteRow, b: NoteRow) => Date.parse(b.made_at) - Date.parse(a.made_at);
export const isRunning = (run: SocialRun | null): boolean => !!run && !run.ended_at && !run.result;
/** It changes by itself: read again every few seconds. */
export const needsWatching = (page: SocialPage | undefined) => !!page && (isRunning(page.run) || !!page.learning || !!page.window?.open || page.notes.some((n) => n.state === 'uploading'));

/** The one card the page begins with: what the person has to do now, else what happened today.
 *  `picked`: a finished note they asked to see. */
export function mainOf(page: Pick<SocialPage, 'notes' | 'run'>, picked: string | null | undefined, now = new Date()): Main {
  const up = page.notes.find((n) => n.state === 'uploading');
  if (up) return { kind: 'window', note: up };
  const ready = page.notes.filter((n) => n.state === 'ready').sort(newest);
  const out = page.notes.find((n) => n.state === 'published' && today(n.published_at, now));
  // one a day: once today's is out, another one waits until it is asked for or newly written
  const note = ready.find((n) => n.id === picked) ?? ready.find((n) => !out || Date.parse(n.made_at) > Date.parse(out.published_at ?? ''));
  if (note) return { kind: 'note', note };
  if (page.run && isRunning(page.run)) return { kind: 'writing', run: page.run };
  if (out) return { kind: 'published', note: out };
  return { kind: 'nothing', run: today(page.run?.started_at, now) ? page.run : null };
}

/** Whether today's hour ("12:00", the person's own clock) is still to come. */
const isBefore = (at: string, now = new Date()) => {
  const [h, m] = at.split(':').map(Number);
  return now.getHours() * 60 + now.getMinutes() < h * 60 + m;
};

/** When the topic marked "next" is written. `later`: the timer is off, or enough notes wait;
 *  `soon`: today's run waits for the model. An hour that has passed had its turn: one set
 *  after it is not made up the same day. */
export function nextWhen(page: Pick<SocialPage, 'notes' | 'run' | 'settings'>, now = new Date()): 'today' | 'soon' | 'tomorrow' | 'later' {
  if (!page.settings?.enabled || page.notes.filter((n) => n.state === 'ready').length >= ENOUGH_READY) return 'later';
  if (page.run?.result === 'waiting' && today(page.run.started_at, now)) return 'soon';
  // a note that was sent back leaves the day without one
  const has = isRunning(page.run) || page.notes.some((n) => n.state !== 'rejected' && (today(n.made_at, now) || today(n.published_at, now)));
  return !has && isBefore(page.settings.at, now) ? 'today' : 'tomorrow';
}

// ── the words of a note ──

export const FIELDS = ['title', 'body', 'tags'] as const;
export type Field = typeof FIELDS[number];
export const tagsOf = (text: string) => [...new Set(text.split(/[\s,，、#]+/).filter(Boolean))];
export const textOf = (note: Pick<Note, 'title' | 'body' | 'tags'>, f: Field) =>
  (f === 'tags' ? note.tags.map((x) => `#${x}`).join(' ') : note[f]);
const count = (f: Field, text: string) => (f === 'tags' ? tagsOf(text).length : [...text.trim()].length);
const LENGTH_OF: Record<string, Field> = { title_length: 'title', body_length: 'body', tags_count: 'tags' };

export interface Measured { n: number; min?: number; max: number; ok: boolean }
export function measure(f: Field, text: string, l: Limits): Measured {
  const [min, max] = f === 'title' ? [l.title_min, l.title_max] : f === 'body' ? [l.body_min, l.body_max] : [0, l.tags_max];
  const n = count(f, text);
  return { n, max, ...(f !== 'tags' && { min }), ok: n >= min && n <= max };
}

/** What stops the upload now: what the backend found, with the lengths counted anew for a field
 *  that is being changed (`edited`), so it is said while typing and not after the save. */
export function problemsNow(stored: Coded[], edited: Partial<Record<Field, string>>, limits: Limits): Coded[] {
  const kept = stored.filter((p) => edited[LENGTH_OF[p.code]] === undefined);
  return [...FIELDS.flatMap((f): Coded[] => {
    const text = edited[f];
    if (text === undefined) return [];
    const { ok, ...params } = measure(f, text, limits);
    return ok ? [] : [{ code: f === 'tags' ? 'tags_count' : `${f}_length`, params }];
  }), ...kept];
}

// ── topics, comments ──

/** The order they are written in, the one marked "next" (or being written) before all. */
export const openTopics = (topics: Topic[]) => {
  const first = (x: Topic) => Number(x.state === 'writing') * 2 + Number(x.state === 'next');
  return topics.filter((x) => x.state === 'open' || first(x) > 0).sort((a, b) => first(b) - first(a));
};

export interface CommentGroup { first: SocialComment; all: SocialComment[] }
/** `null`: nobody read it yet. */
const KIND_ORDER: SocialComment['kind'][] = ['question', 'disagrees', null, 'other', 'agrees'];
/** An open question or objection: the ones a Bot's row counts too. */
const worthAnswering = (c: SocialComment) => c.state === 'open' && (c.kind === 'question' || c.kind === 'disagrees');
/** Comments that say the same are one: answered, put away or made a topic together. */
export function commentGroups(comments: SocialComment[]): CommentGroup[] {
  const ids = new Set(comments.map((c) => c.id));
  const groups = new Map<string, SocialComment[]>();
  for (const c of comments) {
    const root = c.same_as && ids.has(c.same_as) ? c.same_as : c.id;
    groups.set(root, [...(groups.get(root) ?? []), c]);
  }
  return [...groups].map(([id, all]) => ({ first: all.find((c) => c.id === id) ?? all[0], all }))
    .sort((a, b) => KIND_ORDER.indexOf(a.first.kind) - KIND_ORDER.indexOf(b.first.kind) || b.all.length - a.all.length);
}

/** The ones that still wait for an answer; all others are on their note's page. */
export const openComments = (comments: SocialComment[], gone: ReadonlySet<string>) => commentGroups(comments.filter((c) => worthAnswering(c) && !gone.has(c.id)));

// ── numbers ──

const nf = (lang: string, digits = 0) => new Intl.NumberFormat(lang.startsWith('zh') ? 'zh-CN' : 'en-US', { maximumFractionDigits: digits });
/** A number nobody knows is a dash, never 0. */
export const UNKNOWN = '–';
export const numberText = (v: number | null | undefined, lang: string) => (v == null ? UNKNOWN : nf(lang).format(v));
export const percentText = (v: number | null | undefined, lang: string) => (v == null ? UNKNOWN : `${nf(lang, 1).format(v * 100)}%`);
/** A finding's rate, which comes in the unit its sentence names; only the cover's is a fraction. */
export const rateText = (metric: string, v: unknown, lang: string) =>
  (typeof v !== 'number' ? UNKNOWN : nf(lang, 1).format(metric === 'cover_rate' ? v * 100 : v));
/** A read made as the window was open for an upload: it is handed over just before it is stored. */
export const readAtUpload = (r: NoteRead, w: SocialPage['window']) => {
  const after = Date.parse(r.at) - Date.parse(w?.last_read_at ?? '');
  return r.how === 'page' && w?.for === 'upload' && after >= 0 && after < 60_000;
};

/** When any number on the page was last read, by whatever way. */
export const newestRead = (page: Pick<SocialPage, 'notes' | 'window'>): string | null =>
  [page.window?.last_read_at, ...page.notes.map((n) => n.last_read?.at)].reduce<string | null>((a, b) => (b && (!a || Date.parse(b) > Date.parse(a)) ? b : a), null);

/** One read a day, in the order of the days: the last one, and what it does not know from an earlier
 *  one of that day (the numbers page gives some, a screenshot the others). */
export function readsOf(reads: NoteRead[]): NoteRead[] {
  const byDay = new Map<number, NoteRead>();
  for (const r of [...reads].sort((a, b) => Date.parse(a.at) - Date.parse(b.at))) {
    const was = byDay.get(r.day);
    byDay.set(r.day, was ? { ...r, ...Object.fromEntries(NUMBERS.filter((k) => r[k] == null).map((k) => [k, was[k]])) } : r);
  }
  return [...byDay.values()].sort((a, b) => a.day - b.day);
}

/** What the person typed: null for nothing ("not known"), NaN for what is no number. */
export function parseCount(text: string): number | null {
  const s = text.replace(/[,，\s]/g, '');
  return !s ? null : /^\d+$/.test(s) ? Number(s) : NaN;
}
/** "12.5" or "12.5%" as a fraction. */
export function parsePercent(text: string): number | null {
  const s = text.replace(/[%％\s]/g, '');
  if (!s) return null;
  const n = /^\d+(\.\d+)?$/.test(s) ? Number(s) / 100 : NaN;
  return n > 1 ? NaN : n;
}

/** Never one that was used before: old notes and topics name their line by it. */
export const newLineId = () => `line-${Array.from(crypto.getRandomValues(new Uint8Array(5)), (b) => b.toString(16).padStart(2, '0')).join('')}`;

/** A form nobody filled in: only the hour and the bar are proposed. */
export const emptySettings = (language: string): SocialSettings => ({
  lines: [{ id: newLineId(), name: '', about: '' }], voice: '', reader: '', sources: [], use_signals: true, banned: [],
  min_score: 8, at: '12:00', enabled: true, notify: true, language: language.startsWith('zh') ? 'zh' : 'en', account: '' });
