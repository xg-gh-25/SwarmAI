/**
 * words: the page's sentences for the codes the backend gives (backend core/social/codes.py):
 * what stops an upload, why there is no note, what went wrong with the window, what was
 * learned. A code nobody knows is said in one general sentence, never shown as a code.
 *
 * @exports problemText, reasonText, windowErrorText, findingHead, findingText, formText, lineName,
 *   refusalOf, fieldOf, refusalText, dayText, dateTime
 */
import type { TFunction } from 'i18next';
import { isApiError } from '../../services/api';
import type { Coded, Finding, NoteRow, SocialPage } from './social';
import { clockTime, dayKey, dayLabel } from '../../components/inbox/parts';
import { reasonOf } from '../../components/bots/kit';
import { rateText } from './model';

const str = (v: unknown) => (typeof v === 'string' || typeof v === 'number' ? String(v) : '');
/** Only plain values: nothing of an answer is ever drawn as more than text. */
const plain = (params: Coded['params']) => Object.fromEntries(Object.entries(params ?? {}).map(([k, v]) => [k, str(v)]));

export function problemText(p: Coded, t: TFunction): string {
  const { where, card, post, n } = plain(p.params) as Record<string, string | undefined>;
  // one text over its own limit is said with both counts; else the page as a whole is too full
  const code = p.code === 'card_too_long' && n ? 'card_too_long_by' : p.code;
  return t(`ui.Publish.problem_${code}`, { ...plain(p.params), where: t(`ui.Publish.where_${where}`, { card, post, defaultValue: t('ui.Publish.where_body') }),
    defaultValue: t('ui.Publish.problem_other') });
}

export function reasonText(r: Coded | null | undefined, t: TFunction): string {
  if (!r) return '';
  if (r.code === 'check_failed') {
    const all = Array.isArray(r.params?.problems) ? r.params.problems as Coded[] : [];
    return t('ui.Publish.reason_check_failed', { problems: all.map((p) => problemText(p, t)).join(t('ui.Publish.semicolon')) });
  }
  return t(`ui.Publish.reason_${r.code}`, { ...plain(r.params), step: t(`ui.Publish.run_${str(r.params?.step)}`, { defaultValue: t('ui.Publish.run_writing') }),
    defaultValue: t('ui.Publish.reason_other') });
}

export const windowErrorText = (e: Coded, t: TFunction) =>
  t(`ui.Publish.window_${e.code}`, { ...plain(e.params), defaultValue: t('ui.Publish.window_start_failed', { detail: '' }) });

export const lineName = (page: Pick<SocialPage, 'settings'>, id: string) => page.settings?.lines.find((l) => l.id === id)?.name ?? '';

/** "8 pages" or "76 seconds", as far as it is known. */
export const formText = (n: Pick<NoteRow, 'kind' | 'pages' | 'film_s'>, t: TFunction) => {
  const count = n.kind === 'film' ? n.film_s : n.pages;
  return count ? t(`ui.Publish.form_${n.kind}`, { count }) : t(`ui.Publish.kind_${n.kind}`);
};

/** What was compared, in the person's words: a line by its name, a form by what it looks like. */
function groupName(f: Finding, page: Pick<SocialPage, 'settings'>, t: TFunction): string {
  const g = str(f.params?.group);
  switch (f.about) {
    case 'line': { const name = lineName(page, g); return name ? t('ui.Publish.aboutLine', { name }) : t('ui.Publish.lineGone'); }
    case 'kind': return t(`ui.Publish.kind_${g}`, { defaultValue: g });
    case 'title': return t(`ui.Publish.titleForm_${g}`, { defaultValue: g });
    default: return t(`ui.Publish.cover_${g}`, { defaultValue: g });
  }
}

/** A finding in a few words. */
export function findingHead(f: Finding, page: Pick<SocialPage, 'settings'>, t: TFunction): string {
  if (f.about === 'note') return t('ui.Publish.head_next_note');
  return t(`ui.Publish.finds_${f.code}`, { ...plain(f.params), group: groupName(f, page, t),
    what: t(`ui.Publish.metric_${str(f.params?.metric)}`, { defaultValue: '' }), defaultValue: t('ui.Publish.head_next_note') });
}

/** It in one sentence: both numbers and how many notes they come from, or what is missing. */
export function findingText(f: Finding, t: TFunction, lang: string): string {
  const metric = str(f.params?.metric);
  if (f.code === 'better' || f.code === 'worse') {
    return t(`ui.Publish.compared_${metric}`, { ...plain(f.params), rate: rateText(metric, f.params?.rate, lang), rest: rateText(metric, f.params?.rest, lang), defaultValue: f.text });
  }
  return t(`ui.Publish.finding_${f.code}`, { ...plain(f.params), missing: Math.max(1, Number(f.params?.need) - Number(f.params?.have) || 1), defaultValue: f.text });
}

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
export function refusalText(e: unknown, t: TFunction): string {
  const { code, params } = refusalOf(e);
  if (code === 'card_too_long') return problemText({ code, params }, t);
  return t([`ui.Publish.refusedAt_${fieldOf(e)}`, `ui.Publish.refused_${code}`, `ui.Publish.problem_${code}`, `ui.Publish.reason_${code}`],
    { ...plain(params), defaultValue: `${t('ui.Publish.notDone')} ${reasonOf(e)}`.trim() });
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
