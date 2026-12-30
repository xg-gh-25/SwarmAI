/**
 * words: the page's sentences for what the backend says in codes: why a platform is left out, why
 * nothing was made, what stops a post. A code nobody knows is said in one general sentence, never
 * shown as a code. What the publishing engine says already is taken from its own words.
 *
 * @exports inLanguage, isForm, whyText, problemOf, doingText, turnText, dayName, dayNames, sourceName, endedText, nameOf, named, refusal, outTime
 */
import type { TFunction } from 'i18next';
import { clockTime, webUrl } from '../../components/inbox/parts';
import { today } from '../publishing/model';
import type { Coded } from '../publishing/social';
import { dateTime, fieldOf, formText, problemText, reasonText, refusalOf, refusalText } from '../publishing/words';
import type { Turn } from './model';
import type { Channel, PostRow, Run, Texts } from './routes';

const str = (v: unknown) => (typeof v === 'string' || typeof v === 'number' ? String(v) : '');
const plain = (c: Coded | null | undefined) => Object.fromEntries(Object.entries(c?.params ?? {}).map(([k, v]) => [k, str(v)]));

export const inLanguage = (x: Texts | undefined, lang: string): string => x?.[lang.startsWith('zh') ? 'zh' : 'en'] || x?.en || Object.values(x ?? {})[0] || '';

/** A text with a platform's name in it. In Chinese a Latin name has a space on either side and a Chinese
 *  one has none: the texts are written with them. */
export const named = (t: TFunction, key: string, params: Record<string, unknown>): string =>
  t(key, params).replace(/(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])/g, '');

/** What it is: "10 pages", "a thread of 3", "one text". */
export const isForm = (p: Pick<PostRow, 'kind' | 'posts' | 'pages' | 'film_s'>, t: TFunction) =>
  (p.kind !== 'posts' ? formText(p as PostRow, t) : (p.posts?.length ?? 1) > 1 ? t('ui.Social.thread', { count: p.posts?.length }) : t('ui.Social.oneText'));

/** Why something was left out, or came to nothing: the reason a model gave stands as it wrote it. */
export function whyText(c: Coded | null | undefined, t: TFunction): string {
  if (!c) return '';
  const params = plain(c);
  const step = t(`ui.Social.step_${params.step}`, { defaultValue: '' });
  // the engine's own steps have their own names there
  const own = (c.code === 'bad_answer' || c.code === 'session_failed') && !step ? '' : t(`ui.Social.reason_${c.code}`, { ...params, step, defaultValue: '' });
  if (own) return own.trim();
  const known = reasonText(c, t);
  return known === t('ui.Publish.reason_other') && params.why ? params.why : known.trim();
}

export function problemOf(p: Coded, t: TFunction): string {
  return t(`ui.Social.problem_${p.code}`, { ...plain(p), defaultValue: '' }) || problemText(p, t);
}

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
/** What was refused: in this page's words where the Bot refuses something the publishing engine does not. */
export const refusal = (e: unknown, t: TFunction) => {
  const { code, params } = refusalOf(e);
  return t([`ui.Social.refusedAt_${fieldOf(e) || 'none'}`, `ui.Social.refused_${code || 'none'}`], { ...plain({ code, params }), defaultValue: '' }) || refusalText(e, t);
};
/** The hour it went out, with its day when that is not today. */
export const outTime = (iso: string | null, lang: string) => (today(iso) ? clockTime(iso) : dateTime(iso, lang));
