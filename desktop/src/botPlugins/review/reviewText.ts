/**
 * reviewText — a review Bot's rows in words, for its page and the overview. Nothing here
 * judges a change: what waits, where it is, what is advised and how far a problem is fixed
 * are the backend's (bot_plugins/review/review_table, What a row is), which every count is made of.
 * What waits is only what the Bot reviewed; the rest of the person's is `heldOf`.
 *
 * @exports waitingOf, heldOf, whyText, stopOf, changeId, titleOf, shortTime, placeOf, siteOf, crText, readText, versionText, adviceText, approvedText, lineOf
 */
import type { TFunction } from 'i18next';
import { relTime } from '../../components/inbox/parts';
import type { ReviewedChange, StopCode } from './api';

/** `MM/DD HH:mm` in local time; '' without a time. */
export function shortTime(iso: string | null | undefined): string {
  const d = new Date(iso ?? '');
  if (!iso || Number.isNaN(d.getTime())) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function placeOf(f: { file: string; line: number | null; end_line: number | null }): string {
  if (!f.file || !f.line) return f.file;
  return f.end_line && f.end_line !== f.line ? `${f.file}:${f.line}-${f.end_line}` : `${f.file}:${f.line}`;
}

/** What names a row on the page and from the overview. */
export const changeId = (r: ReviewedChange) => `${r.source}:${r.change}`;
/** A change's own words for itself. */
export const titleOf = (r: ReviewedChange) => r.title || r.what || r.change;

const at = (iso: string | null | undefined) => Date.parse(iso ?? '') || 0;
/** What waits for the person: what the Bot advises to approve first, then by last update. */
export const waitingOf = (rows: ReviewedChange[]) => rows.filter((r) => r.waits)
  .sort((a, b) => Number(b.advice === 'approve') - Number(a.advice === 'approve') || at(b.updated_at) - at(a.updated_at));

/** What would wait for the person too, had the Bot reviewed it: what it has still to review
 *  first, then what it never will. */
export const heldOf = (rows: ReviewedChange[]) => rows.filter((r) => r.held)
  .sort((a, b) => Number(a.held?.final) - Number(b.held?.final) || at(b.updated_at) - at(a.updated_at));
const STOPS: ReadonlySet<string> = new Set<StopCode>(['paused', 'confirm', 'sign_in', 'offline', 'no_model', 'failed_to_load', 'not_started']);
/** What stops the Bot itself from reviewing it, else null. */
export const stopOf = (r: ReviewedChange) => (r.held && STOPS.has(r.held.code) ? (r.held.code as StopCode) : null);
/** Why the Bot did not review it, in words. */
export const whyText = (r: ReviewedChange, t: TFunction) => {
  const why = r.held ?? r.unread;
  return why ? t(`ui.BotReviewTable.unread_${why.code}`, { site: siteOf(r) }) : '';
};

const SITES: Record<string, string> = { crux: 'CRUX', github: 'GitHub' };
/** The review site's own name. */
export const siteOf = (r: { source: string }) => SITES[r.source] ?? r.source;

const checkOf = ({ cr }: ReviewedChange, t: TFunction) => (cr.kind === 'build' ? t('ui.BotReviewTable.build') : `${cr.check} `);
/** Where the change is: merged, a check that failed, waiting for approval … */
export function crText(r: ReviewedChange, t: TFunction): string {
  return t(`ui.BotReviewTable.cr_${r.cr.code}`, { site: siteOf(r), check: checkOf(r, t) });
}
/** When its state was read, once that is long ago; else ''. */
export const readText = (r: ReviewedChange, t: TFunction) => (r.read_late && r.live_at ? t('ui.BotReviewTable.readAt', { time: shortTime(r.live_at) }) : '');
/** "Version 3 · updated 2 hours ago"; what is not known is left out. */
export const versionText = (r: ReviewedChange, t: TFunction) => [r.newest > 0 && t('ui.BotReviewTable.version', { n: r.newest }),
  r.updated_at && t('ui.BotReviewTable.updated', { when: relTime(r.updated_at, t).toLocaleLowerCase() }), readText(r, t)].filter(Boolean).join(' · ');

export const adviceText = (r: ReviewedChange, t: TFunction) => t(`ui.BotReviewTable.advice_${r.advice ?? 'look'}`, { check: checkOf(r, t) });

const bare = (s: string) => s.trim().replace(/[.。]$/, '').toLowerCase();
/** Under the title of what waits: what it does (not the title again), or why the Bot did not read it. */
export function lineOf(r: ReviewedChange, t: TFunction): string {
  if (r.unread) return whyText(r, t);
  return [r.what, r.summary].find((x) => x && bare(x) !== bare(titleOf(r))) ?? '';
}

/** Who approved the current version, or that the person has to do it again. */
export function approvedText(r: ReviewedChange, t: TFunction): string {
  if (r.approved_you?.older) return t('ui.BotReviewTable.approveAgain', { n: r.approved_you.revision });
  if (!r.approved_by) return '';
  return r.approved_by.length ? t('ui.BotReviewTable.approvedBy', { who: r.approved_by.join(t('ui.Bots.listSep')) }) : t('ui.BotReviewTable.approvedNone');
}
