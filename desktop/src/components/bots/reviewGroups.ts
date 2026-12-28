/**
 * reviewGroups — a review Bot's changes by what the person should do about them. Nothing
 * here judges a change: which group a row, a comment or a kept item is in is the backend's
 * `group` (core/bots/review_table, What a row is), the one classification every number on the
 * page, the overview, the list and the nav is made of. Here they are only laid out, without
 * what the person just put away.
 *
 * What waits for the person is `approve` and `merged` (blocking comments on merged changes
 * nobody fixed). `forYou` (kept for the person: below the bar, or a draft) is theirs to look
 * at, and waits for no one.
 *
 * @exports groupsOf, changeId, unfixedId, titleOf, isSummary, shortTime, placeOf, newsText, latelyText, newsSince, lastSeen, readText, checkText, unfixedLine, fixedText, and their types
 */
import type { TFunction } from 'i18next';
import { relTime } from '../inbox/parts';
import type { ReviewNews, ReviewedChange, ReviewFinding } from '../../services/bots';

/** The Bot's review-level comment: `kind`, or (an older record) written, not blocking, no file. */
export const isSummary = (f: ReviewFinding): boolean => (f.kind ? f.kind === 'summary' : !f.blocking && !f.file && !!f.ref);

/** `MM/DD HH:mm` in local time; '' without a time. */
export function shortTime(iso: string | null | undefined): string {
  const d = new Date(iso ?? '');
  if (!iso || Number.isNaN(d.getTime())) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

type Place = { file: string; line: number | null; end_line: number | null };
export function placeOf(f: Place): string {
  if (!f.file || !f.line) return f.file;
  return f.end_line && f.end_line !== f.line ? `${f.file}:${f.line}-${f.end_line}` : `${f.file}:${f.line}`;
}

export type Unfixed = { row: ReviewedChange; f: ReviewFinding };
/** An item kept for the person: a for-you finding, or a comment kept as a draft. */
export type Kept = Place & { row: ReviewedChange; item?: string; title: string; body: string; confidence?: number | null };
/** A change still in review that is not offered for approval, and why. */
export type Other = { row: ReviewedChange; why: NonNullable<ReviewedChange['why']> };

/** What names a row on the page and from the overview. */
export const changeId = (r: ReviewedChange) => `${r.source}:${r.change}`;
/** A change's own words for itself. */
export const titleOf = (r: ReviewedChange) => r.title || r.what || r.change;
export const unfixedId = (u: Unfixed) => u.f.item ?? `${u.row.change}:${u.f.ref}`;

/** `gone`: comments the person just put away. */
export function groupsOf(rows: ReviewedChange[], gone: ReadonlySet<string> = new Set()) {
  const here = (x: { item?: string }) => !(x.item && gone.has(x.item));
  const of = (group: ReviewedChange['group']) => rows.filter((r) => r.group === group);
  const found = (group: ReviewFinding['group']): Unfixed[] =>
    rows.flatMap((row) => row.findings.filter((f) => f.group === group && here(f)).map((f) => ({ row, f })));
  const kept = (row: ReviewedChange, f: ReviewFinding | ReviewedChange['for_you'][number]): Kept => ({ row, item: f.item, title: f.title,
    body: f.body, file: f.file, line: f.line, end_line: f.end_line, confidence: 'confidence' in f ? f.confidence : null });
  const forYou = rows.flatMap((row) => [...row.for_you.filter((f) => f.group === 'for_you' && here(f)),
    ...row.findings.filter((f) => f.group === 'for_you' && here(f))].map((f) => kept(row, f)));
  return { approve: of('approve'), merged: found('unfixed'), forYou, fixed: found('fixed'), silent: rows.filter((r) => r.silent),
    others: of('reviewing').map((row): Other => ({ row, why: row.why ?? 'stale' })), cancelled: of('cancelled') };
}

const at = (iso: string | null | undefined) => Date.parse(iso ?? '') || 0;
/** When the newest change of any row was seen; 0 with none. */
export const lastSeen = (rows: ReviewedChange[]) => Math.max(0, ...rows.flatMap((r) => (r.changes ?? []).map((c) => at(c.seen))));
/** The rows with what the Bot saw change after `since` (`news`, the last first), the newest first. */
export const newsSince = (rows: ReviewedChange[], since: number) => rows
  .map((row) => ({ row, news: (row.changes ?? []).filter((c) => at(c.seen) > since).reverse() })).filter((x) => x.news.length > 0)
  .sort((a, b) => at(b.news[0].seen) - at(a.news[0].seen));

/** "Merged 2 hours ago", "Merged yesterday". */
export function newsText(c: ReviewNews, t: TFunction): string {
  const names = c.by.join(t('ui.Bots.listSep'));
  const nobody = (c.what === 'approved' || c.what === 'fixed') && !names ? 'Nobody' : '';
  return t(`ui.BotReviewTable.did_${c.what}${nobody}`, { who: names, n: c.revision, when: relTime(c.at, t).toLocaleLowerCase() });
}
/** What happened to it last; '' when nothing did since its review. */
export const latelyText = (r: ReviewedChange, t: TFunction) => (r.changes?.length ? newsText(r.changes[r.changes.length - 1], t) : '');
/** When its state was read, once that is long ago; else ''. */
export const readText = (r: ReviewedChange, t: TFunction) => (r.read_late && r.live_at ? t('ui.BotReviewTable.readAt', { time: shortTime(r.live_at) }) : '');
/** What the Bot found of a problem that is still listed; '' when the person said otherwise. */
export function checkText(f: ReviewFinding, t: TFunction): string {
  if (!f.check) return t('ui.BotReviewTable.check_none');
  return f.check.verdict === 'gone' ? '' : t(`ui.BotReviewTable.check_${f.check.verdict}`, { time: shortTime(f.check.looked_at) });
}
/** Under a problem merged unfixed: whose, which change, what the Bot found, what happened to the
 *  change. Not that another problem of it was fixed: that would read as this one. */
export function unfixedLine({ row, f }: Unfixed, t: TFunction): string {
  const own = (row.changes ?? []).filter((c) => c.what !== 'fixed');
  return [row.author, row.change, checkText(f, t), own.length ? newsText(own[own.length - 1], t) : '', readText(row, t)].filter(Boolean).join(' · ');
}
/** Who or what fixed a problem after the merge; '' when the review site says it is fixed. */
export function fixedText(f: ReviewFinding, t: TFunction): string {
  if (!f.fixed_since) return '';
  if (f.fixed_since === 'person') return t('ui.BotReviewTable.fixedYouSaid');
  const by = f.check?.by ?? [];
  if (!by.length) return t('ui.BotReviewTable.fixedSince');
  if (by[0].revision) return t('ui.BotReviewTable.fixedInVersion', { n: by[0].revision });
  return t(by.length > 1 ? 'ui.BotReviewTable.fixedByOneOf' : 'ui.BotReviewTable.fixedBy', { who: by.map((c) => c.change).join(t('ui.Bots.listSep')) });
}
