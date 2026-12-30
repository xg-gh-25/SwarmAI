/**
 * words: the page's sentences for what the backend says in codes: why a platform is left out, why
 * nothing was made, what stops a post. A code nobody knows is said in one general sentence, never
 * shown as a code.
 *
 * @exports inLanguage, isForm, formText, whyText, problemOf, windowErrorText, findingHead, findingText, doingText, turnText, dayName, dayNames,
 *   sourceName, endedText, nameOf, named, refusal, refusalOf, fieldOf, outTime, dayText, dateTime
 */
import type { TFunction } from 'i18next';
import { reasonOf } from '../../components/bots/kit';
import { clockTime, dayKey, dayLabel, webUrl } from '../../components/inbox/parts';
import { isApiError } from '../../services/api';
import type { Turn } from './model';
import { today } from './note';
import type { Channel, Coded, Finding, NoteRow, PostRow, Run, Texts } from './routes';

const str = (v: unknown) => (typeof v === 'string' || typeof v === 'number' ? String(v) : '');
/** Only plain values: nothing of an answer is ever drawn as more than text. */
const plain = (params: Coded['params']) => Object.fromEntries(Object.entries(params ?? {}).map(([k, v]) => [k, str(v)]));

export const inLanguage = (x: Texts | undefined, lang: string): string => x?.[lang.startsWith('zh') ? 'zh' : 'en'] || x?.en || Object.values(x ?? {})[0] || '';

/** A text with a platform's name in it. In Chinese a Latin name has a space on either side and a Chinese
 *  one has none: the texts are written with them. */
export const named = (t: TFunction, key: string, params: Record<string, unknown>): string =>
  t(key, params).replace(/(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])/g, '');

/** "8 pages" or "76 seconds", as far as it is known. */
export const formText = (n: Pick<NoteRow, 'kind' | 'pages' | 'film_s'>, t: TFunction) => {
  const count = n.kind === 'film' ? n.film_s : n.pages;
  return count ? t(`ui.Social.form_${n.kind}`, { count }) : t(`ui.Social.kind_${n.kind}`);
};

/** What it is: "10 pages", "a thread of 3", "one text". */
export const isForm = (p: Pick<PostRow, 'kind' | 'posts' | 'pages' | 'film_s'>, t: TFunction) =>
  (p.kind !== 'posts' ? formText(p as PostRow, t) : (p.posts?.length ?? 1) > 1 ? t('ui.Social.thread', { count: p.posts?.length }) : t('ui.Social.oneText'));

/** Why something was left out, or came to nothing: the reason a model gave stands as it wrote it. */
export function whyText(c: Coded | null | undefined, t: TFunction): string {
  if (!c) return '';
  const params = plain(c.params);
  if (c.code === 'check_failed') {
    const all = Array.isArray(c.params?.problems) ? c.params.problems as Coded[] : [];
    params.problems = all.map((p) => problemOf(p, t)).join(t('ui.Social.semicolon'));
  }
  return t(`ui.Social.reason_${c.code}`, { ...params, step: t(`ui.Social.step_${params.step}`, { defaultValue: t('ui.Social.step_writing') }),
    defaultValue: params.why || t('ui.Social.reason_other') }).trim();
}

export function problemOf(p: Coded, t: TFunction): string {
  const { where, card, post, n } = plain(p.params) as Record<string, string | undefined>;
  // one text over its own limit is said with both counts; else the page as a whole is too full
  const code = p.code === 'card_too_long' && n ? 'card_too_long_by' : p.code;
  return t(`ui.Social.problem_${code}`, { ...plain(p.params), where: t(`ui.Social.where_${where}`, { card, post, defaultValue: t('ui.Social.where_body') }),
    defaultValue: t('ui.Social.problem_other') });
}

export const windowErrorText = (e: Coded, t: TFunction) =>
  t(`ui.Social.window_${e.code}`, { ...plain(e.params), defaultValue: t('ui.Social.window_start_failed', { detail: '' }) });

/** What Swarm suggests, in a few words, then in one sentence. */
export const findingHead = (f: Finding, t: TFunction) => t(f.about === 'note' ? 'ui.Social.head_next_note' : 'ui.Social.finds_asked', plain(f.params));
export const findingText = (f: Finding, t: TFunction) => (f.about === 'note' ? f.text : t('ui.Social.finding_asked', plain(f.params)));

/** Where the work on a platform is: "writing", "a second AI reviews it". */
export const doingText = (step: string | undefined, t: TFunction) => t(`ui.Social.doing_${step ?? 'writing'}`, { defaultValue: t('ui.Social.doing_writing') });

const locale = (lang: string) => (lang.startsWith('zh') ? 'zh-CN' : 'en-US');
/** 0 is Monday. */
export const dayName = (n: number, lang: string, form: 'short' | 'long' | 'narrow' = 'short') => new Intl.DateTimeFormat(locale(lang), { weekday: form }).format(new Date(2024, 0, 1 + n));
export const dayNames = (days: number[], t: TFunction, lang: string) =>
  (days.length === 7 ? t('ui.Social.everyDay') : !days.length ? t('ui.Social.noDay') : [...days].sort().map((d) => dayName(d, lang)).join(t('ui.Bots.listSep')));

/** When the next post is written, and for whom: a whole sentence. */
export function turnText(turn: Turn, at: string, t: TFunction, lang: string): string {
  if (!('date' in turn)) return t(`ui.Social.turn_${turn.is}`);
  const names = turn.channels.map((c) => inLanguage(c.names, lang)).join(t('ui.Bots.listSep'));
  return named(t, `ui.Social.turn_${turn.is}`, { at, names, day: dayName((turn.date.getDay() + 6) % 7, lang, 'long') });
}

/** Where a piece of evidence comes from, in words; `url` when it is on the web. */
export function sourceName(from: string, t: TFunction): { text: string; url?: string; path?: boolean } {
  if (from === 'person') return { text: t('ui.Social.from_person') };
  if (from.startsWith('answer:')) return { text: t('ui.Social.from_answer') };
  if (from.startsWith('signal:')) {
    const url = webUrl(from.slice(7));
    return url ? { text: new URL(url).host, url } : { text: from.slice(7) };
  }
  return { text: from.slice(from.indexOf(':') + 1), path: true };
}

/** What a run says it came to, when it made nothing. */
export const endedText = (run: Run, t: TFunction) => t(`ui.Social.ended_${run.result ?? 'nothing'}`, { defaultValue: t('ui.Social.ended_nothing') });
/** The platform's own name in the UI language. */
export const nameOf = (c: Pick<Channel, 'names' | 'id'> | undefined, lang: string) => inLanguage(c?.names, lang) || c?.id || '';
/** The code and field of a refusal (`{detail: {code, params, field}}`). */
export function refusalOf(e: unknown): { code: string; field: string; params?: Coded['params'] } {
  const detail = isApiError(e) ? (e.response.data as { detail?: unknown } | undefined)?.detail : undefined;
  const d = typeof detail === 'string' ? { code: detail } : detail && !Array.isArray(detail) ? detail as Record<string, unknown> : {};
  const { field, params } = d as Record<string, unknown>;
  // a body of another shape never came to the Bot: from this page only by its length
  const shape = isApiError(e) && e.code === 'VALIDATION_FAILED' ? 'too_long' : '';
  return { code: str(d.code) || shape, field: str(field), params: params as Coded['params'] };
}
/** The setting a refusal is about: of `lines[0].name` it is `lines`. */
export const fieldOf = (e: unknown) => refusalOf(e).field.split('[')[0];
/** Said by its field, its code, or as what stops a note or a drawing; else in the backend's words. */
export function refusal(e: unknown, t: TFunction): string {
  const { code, params } = refusalOf(e);
  if (code === 'card_too_long') return problemOf({ code, params }, t);
  return t([`ui.Social.refusedAt_${fieldOf(e)}`, `ui.Social.refused_${code}`, `ui.Social.problem_${code}`, `ui.Social.reason_${code}`],
    { ...plain(params), defaultValue: `${t('ui.Social.notDone')} ${reasonOf(e)}`.trim() });
}

/** A day inside a sentence: "Dec 25", but "yesterday". */
export function dayText(iso: string | null | undefined, t: TFunction, lang: string): string {
  const day = iso ? dayLabel(dayKey(iso), t, lang) : '';
  return [t('ui.InboxOverlay.time.today'), t('ui.InboxOverlay.time.yesterday')].includes(day) ? day.toLowerCase() : day;
}

/** The date itself and the time: "Dec 29 23:30". */
export function dateTime(iso: string | null | undefined, lang: string): string {
  const d = new Date(iso ?? '');
  if (Number.isNaN(d.getTime())) return '';
  const day = new Intl.DateTimeFormat(lang.startsWith('zh') ? 'zh-CN' : 'en-US', { month: 'short', day: 'numeric', ...(d.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }) }).format(d);
  return `${day} ${clockTime(iso)}`;
}
/** The hour it went out, with its day when that is not today. */
export const outTime = (iso: string | null, lang: string) => (today(iso) ? clockTime(iso) : dateTime(iso, lang));
