/**
 * note: the rules about one post with a title and a text, without any drawing: how long each part may be,
 * what stops it while the person types, which comments say the same, how a number is written and read.
 *
 * @exports today, FIELDS, tagsOf, textOf, measure, problemsNow, commentGroups, openComments, numberText, percentText,
 *   readAtUpload, readsOf, parseCount, parsePercent, newLineId, UNKNOWN, type Field, type CommentGroup
 */
import { dayKey } from '../../components/inbox/parts';
import { NUMBERS, type Coded, type Comment, type Note, type NoteRead, type SocialWindow } from './routes';

export const today = (iso: string | null | undefined, now = new Date()) => !!iso && dayKey(iso) === dayKey(now.toISOString());

// ── the words of a note ──

export const FIELDS = ['title', 'body', 'tags'] as const;
export type Field = typeof FIELDS[number];
export const tagsOf = (text: string) => [...new Set(text.split(/[\s,，、#]+/).filter(Boolean))];
export const textOf = (note: Pick<Note, 'title' | 'body' | 'tags'>, f: Field) =>
  (f === 'tags' ? note.tags.map((x) => `#${x}`).join(' ') : note[f]);
const count = (f: Field, text: string) => (f === 'tags' ? tagsOf(text).length : [...text.trim()].length);
const LENGTH_OF: Record<string, Field> = { title_length: 'title', body_length: 'body', tags_count: 'tags' };

export interface Limits { title_min: number; title_max: number; body_min: number; body_max: number; tags_max: number; page_max: number }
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

// ── comments ──

export interface CommentGroup { first: Comment; all: Comment[] }
/** `null`: nobody read it yet. */
const KIND_ORDER: Comment['kind'][] = ['question', 'disagrees', null, 'other', 'agrees'];
/** An open question or objection: the ones a Bot's row counts too. */
const worthAnswering = (c: Comment) => c.state === 'open' && (c.kind === 'question' || c.kind === 'disagrees');
/** Comments that say the same are one: answered, put away or made a topic together. */
export function commentGroups(comments: Comment[]): CommentGroup[] {
  const ids = new Set(comments.map((c) => c.id));
  const groups = new Map<string, Comment[]>();
  for (const c of comments) {
    const root = c.same_as && ids.has(c.same_as) ? c.same_as : c.id;
    groups.set(root, [...(groups.get(root) ?? []), c]);
  }
  return [...groups].map(([id, all]) => ({ first: all.find((c) => c.id === id) ?? all[0], all }))
    .sort((a, b) => KIND_ORDER.indexOf(a.first.kind) - KIND_ORDER.indexOf(b.first.kind) || b.all.length - a.all.length);
}

/** The ones that still wait for an answer; all others are on their note's page. */
export const openComments = (comments: Comment[], gone: ReadonlySet<string>) => commentGroups(comments.filter((c) => worthAnswering(c) && !gone.has(c.id)));

// ── numbers ──

const nf = (lang: string, digits = 0) => new Intl.NumberFormat(lang.startsWith('zh') ? 'zh-CN' : 'en-US', { maximumFractionDigits: digits });
/** A number nobody knows is a dash, never 0. */
export const UNKNOWN = '–';
export const numberText = (v: number | null | undefined, lang: string, digits = 0) => (v == null ? UNKNOWN : nf(lang, digits).format(v));
export const percentText = (v: number | null | undefined, lang: string) => (v == null ? UNKNOWN : `${nf(lang, 1).format(v * 100)}%`);
/** A read made as the window was open for an upload: it is handed over just before it is stored. */
export const readAtUpload = (r: NoteRead, w: SocialWindow | null) => {
  const after = Date.parse(r.at) - Date.parse(w?.last_read_at ?? '');
  return r.how === 'page' && w?.for === 'upload' && after >= 0 && after < 60_000;
};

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
