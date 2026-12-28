/**
 * reviewGroups — a review Bot's changes by what the person should do about them. Nothing
 * here judges a change: the advice, the states and whether a row may be offered for approval
 * (`can_approve`) are the backend's (core/bots/review_table).
 *
 * What waits for the person is `approve` and `merged` (blocking comments on merged changes
 * the author did not fix), the same rows the backend counts (`review_table.waiting`). `forYou`
 * (kept for the person: below the bar, or a draft) is theirs to look at, and waits for no one.
 *
 * @exports groupsOf, changeId, unfixedId, titleOf, isBlocking, isSummary, shortTime, placeOf, and their types
 */
import type { ReviewedChange, ReviewFinding } from '../../services/bots';

/** A blocking comment: the backend's `kind`, or (an older record) the `blocking` flag. */
export const isBlocking = (f: ReviewFinding): boolean => (f.kind ? f.kind === 'blocking' : f.blocking);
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
/** An open change not offered for approval, and why. */
export type Other = { row: ReviewedChange; why: 'wait' | 'dont_approve' | 'stale' | 'approved' };

/** What names a row on the page and from the overview. */
export const changeId = (r: ReviewedChange) => `${r.source}:${r.change}`;
/** A change's own words for itself. */
export const titleOf = (r: ReviewedChange) => r.title || r.what || r.change;
export const unfixedId = (u: Unfixed) => u.f.item ?? `${u.row.change}:${u.f.ref}`;

const written = (f: ReviewFinding) => !!(f.ref || f.title || f.body);

/** `gone`: comments the person just put away. */
export function groupsOf(rows: ReviewedChange[], gone: ReadonlySet<string> = new Set()) {
  const open = (x: { choice?: unknown; item?: string }) => !x.choice && !(x.item && gone.has(x.item));
  const approve = rows.filter((r) => r.can_approve === true);
  const merged: Unfixed[] = rows.filter((r) => r.advice === 'fix_after_merge').flatMap((row) => row.findings
    .filter((f) => isBlocking(f) && f.state !== 'fixed' && f.state !== 'kept' && open(f)).map((f) => ({ row, f })));
  const forYou: Kept[] = rows.flatMap((row) => [
    ...row.for_you.filter(open).map((f) => ({ row, item: f.item, title: f.title, body: f.body, file: f.file,
      line: f.line, end_line: f.end_line, confidence: f.confidence })),
    ...row.findings.filter((f) => f.state === 'kept' && !isSummary(f) && written(f) && open(f))
      .map((f) => ({ row, item: f.item, title: f.title, body: f.body, file: f.file, line: f.line, end_line: f.end_line, confidence: null })),
  ]);
  const fixed: Unfixed[] = rows.flatMap((row) => row.findings.filter((f) => written(f) && !isSummary(f) && f.state === 'fixed').map((f) => ({ row, f })));
  const silent = rows.filter((r) => !r.findings.some(written) && r.for_you.length === 0);
  const others: Other[] = rows.filter((r) => r.status === 'open' && r.can_approve !== true).map((row) => ({
    row, why: row.advice === 'wait' ? 'wait' : row.advice === 'dont_approve' ? 'dont_approve' : row.approved ? 'approved' : 'stale' }));
  return { approve, merged, forYou, fixed, silent, others };
}
