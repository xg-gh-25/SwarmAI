/**
 * BotReviewTable — a review Bot's Work page (design docs/design/2026-12-08-bots-review.md
 * §3.11, redesigned 2026-12-14 from the mock Knowledge/Designs/2026-12-14-bots-work-page-mock.html):
 * what the Bot wrote on the changes it reviewed in the last 7 days, and whether it was
 * addressed (GET /api/bots/{id}/reviews, the backend's core/bots/review_table). The states
 * are the backend's, read from the review source; nothing here judges a change.
 *
 * - One answer on top: whether anything needs the person now (blocking comments not
 *   addressed), or that some comments' state could not be read (never "nothing needs you"
 *   then), then one muted sentence with the week's counts.
 * - 「Bot 提的意见」: every blocking comment, the ones that need the person first (merged
 *   without the fix, then waiting for the author, then unknown), addressed ones last. Each
 *   row: the change, the comment's first line, the change's title and the file:line, its
 *   author and status, and one state tag; a click opens the comment's text and the replies.
 * - 「只给你看」: the findings below the must-fix bar that were never written on the change.
 * - 「Bot 发的总评和其他评论」: every other comment the Bot wrote (review-level summaries, an
 *   earlier setting, and any non-blocking comment) on changes not already listed for a
 *   blocking comment; hidden when none. Every comment the Bot wrote is on the page.
 * - 「审过 · 没留言」: the changes it reviewed and said nothing on, collapsed to a count.
 * - One thing stands out (s_frontend-design design-judgment): the tag of a comment that
 *   needs the person; everything else is muted. Rows use the whole width; columns other
 *   than the change and its text fold away when the page is narrow (container queries).
 * - When some rows could not be read live, one line says so (not one per row).
 *
 * @exports BotReviewTable, sortBlocking, blockingTag, isBlocking, isSummary, isOther, shortTime
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { overlayQuery } from './overlayQueries';
import { OverlayError } from './OverlayState';
import { Hint } from '../overlay';
import { openExternal } from '../../utils/openExternal';
import type { ReviewedChange, ReviewFinding } from '../../services/bots';
import { reviewViewWords, type T } from './botsText';

const muted = 'text-[var(--color-text-muted)]';
const mono = 'font-mono text-small';
/** How much of a comment's text shows before "show all". */
const BODY_SHOWN = 600;
/** How many of the silent changes show once opened, before "show all". */
const SILENT_SHOWN = 40;

/** A blocking comment: the backend's `kind`, or (an older backend) the `blocking` flag. */
export function isBlocking(f: ReviewFinding): boolean {
  return f.kind ? f.kind === 'blocking' : f.blocking;
}

/** The Bot's review-level comment: the backend's `kind`, or (an older backend) a written,
 *  non-blocking comment with no file. */
export function isSummary(f: ReviewFinding): boolean {
  return f.kind ? f.kind === 'summary' : !f.blocking && !f.file && !!f.ref;
}

/** Any other comment the Bot wrote that is not blocking (a summary included): listed under
 *  the summaries, so every comment it wrote is on the page. */
export function isOther(f: ReviewFinding): boolean {
  return !isBlocking(f);
}

export type BlockingTag = 'merged_open' | 'waiting' | 'unknown' | 'fixed' | 'fixed_replied';

/** What a blocking comment's state means for the person. */
export function blockingTag(row: ReviewedChange, f: ReviewFinding): BlockingTag {
  if (f.state === 'fixed') return (f.replies?.length ?? 0) > 0 ? 'fixed_replied' : 'fixed';
  if (f.state === 'open') return row.status === 'merged' ? 'merged_open' : row.status === 'abandoned' ? 'fixed' : 'waiting';
  return 'unknown';
}

const TAG_ORDER: Record<BlockingTag, number> = { merged_open: 0, waiting: 1, unknown: 2, fixed_replied: 3, fixed: 3 };
const TAG_VAR: Record<BlockingTag, string | null> = {
  merged_open: '--color-status-error', waiting: '--color-status-warning', unknown: null,
  fixed: '--color-status-success', fixed_replied: '--color-status-success',
};

type Item = { row: ReviewedChange; f: ReviewFinding };

/** Blocking comments, the ones that need the person first, each group newest first. */
export function sortBlocking(items: Item[]): Item[] {
  return [...items].sort((a, b) => TAG_ORDER[blockingTag(a.row, a.f)] - TAG_ORDER[blockingTag(b.row, b.f)]
    || b.row.reviewed_at.localeCompare(a.row.reviewed_at));
}

/** `MM/DD HH:mm` in local time; '' without a time. */
export function shortTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function where(f: { file: string; line: number | null; end_line: number | null }): string {
  if (!f.file) return '';
  if (!f.line) return f.file;
  return f.end_line && f.end_line !== f.line ? `${f.file} L${f.line}-${f.end_line}` : `${f.file} L${f.line}`;
}

function ChangeLink({ row }: { row: ReviewedChange }) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  if (!row.url) return <span className={`${mono} whitespace-nowrap`}>{row.change}</span>;
  return (
    <span className="flex flex-col">
      <button type="button" className={`${mono} whitespace-nowrap text-left text-[var(--color-primary)] hover:underline focus-visible:underline focus-visible:outline focus-visible:outline-1 focus-visible:outline-[var(--color-primary)] rounded-sm`}
        title={row.title || row.change} data-testid={`bot-reviews-link-${row.change}`}
        onClick={() => { setFailed(false); openExternal(row.url).catch(() => setFailed(true)); }}>
        {row.change}</button>
      {failed && <span className="select-all text-meta text-[var(--color-status-warning)]" role="alert">{t('ui.BotsReview.openFailed', { url: row.url })}</span>}
    </span>
  );
}

function statusWords(row: ReviewedChange, t: T): string {
  return t(`ui.BotReviewTable.status_${row.status}`);
}

function Text({ text, t }: { text: string; t: T }) {
  const [open, setOpen] = useState(false);
  if (!text) return null;
  const long = text.length > BODY_SHOWN;
  return (
    <div className="whitespace-pre-wrap">
      {long && !open ? `${text.slice(0, BODY_SHOWN).trimEnd()}…` : text}
      {long && (
        <button type="button" className={`ml-2 text-meta hover:underline ${muted}`} onClick={() => setOpen(!open)}>
          {open ? t('ui.BotReviewTable.showLess') : t('ui.BotReviewTable.showAll')}</button>
      )}
    </div>
  );
}

/** The opened part of a row: the comment's text, then the replies under it. */
function Opened({ body, replies, t }: { body: string; replies?: ReviewFinding['replies']; t: T }) {
  if (!body && !(replies ?? []).length) return null;
  return (
    <div className="mb-3 ml-[134px] max-w-[980px] border-l-2 border-[var(--color-border)] pl-3.5 text-small text-[var(--color-text-secondary)] @max-[760px]:ml-0"
      data-testid="bot-reviews-opened">
      <Text text={body} t={t} />
      {(replies ?? []).map((r, i) => (
        <div key={i} className="mt-2.5 border-t border-dashed border-[var(--color-border)] pt-2" data-testid="bot-reviews-reply">
          <span className="mr-2 font-semibold text-[var(--color-text)]">{t('ui.BotReviewTable.replyBy', { author: r.author })}</span>
          <Text text={r.text} t={t} />
        </div>
      ))}
    </div>
  );
}

function Tag({ tag, t, testid }: { tag: BlockingTag; t: T; testid?: string }) {
  const v = TAG_VAR[tag];
  const strong = tag === 'merged_open' || tag === 'waiting';
  return (
    <span className={`inline-block rounded px-2 py-0.5 text-small ${strong ? 'font-semibold' : ''} ${v ? '' : muted}`}
      data-testid={testid} data-tag={tag}
      style={v ? { color: `var(${v})`, background: `color-mix(in srgb, var(${v}) ${strong ? 14 : 10}%, transparent)` } : undefined}>
      {t(`ui.BotReviewTable.tag_${tag}`)}</span>
  );
}

const summaryRow = 'list-none [&::-webkit-details-marker]:hidden';
/** Whether a row has anything to open (its comment's text, or a reply). */
const opens = (body: string, replies?: ReviewFinding['replies']) => !!body || (replies ?? []).length > 0;
/** The open/closed mark of a row that opens (the summary's own marker is hidden). */
const CHEVRON = 'before:absolute before:-left-4 before:top-0 before:text-[12px] before:text-[var(--color-text-muted)] before:content-["▸"] group-open:before:content-["▾"]';

/** A row: the change link sits beside the <summary>, never inside it (a button inside a
 *  summary is nested interactive content), over the summary's first column. */
function RowShell({ row, top, line, testid, tag, children }: {
  row: ReviewedChange; top: string; line: string; testid: string; tag?: string; children: React.ReactNode;
}) {
  return (
    <div className={`relative ${line}`} data-testid={testid} data-tag={tag}>
      {children}
      <div className={`absolute left-0 ${top}`}><ChangeLink row={row} /></div>
    </div>
  );
}

function BlockingRow({ item, t }: { item: Item; t: T }) {
  const { row, f } = item;
  const tag = blockingTag(row, f);
  const title = f.title || f.ref || '';
  const can = opens(f.body, f.replies);
  return (
    <RowShell row={row} top="top-3" line="border-b border-[var(--color-border)]" testid={`bot-reviews-blocking-${row.change}`} tag={tag}>
    <details className="group">
      <summary onClick={can ? undefined : (e) => e.preventDefault()}
        className={`${summaryRow} ${can ? 'cursor-pointer hover:bg-[color-mix(in_srgb,var(--color-text)_4%,transparent)]' : 'cursor-default'} grid grid-cols-[118px_minmax(0,1fr)_140px_140px] items-start gap-4 py-3 @max-[760px]:grid-cols-[110px_minmax(0,1fr)_130px]`}>
        <span aria-hidden />
        <div className={`relative flex min-w-0 flex-col gap-0.5 ${can ? CHEVRON : ''}`}>
          <span className="font-semibold"><span className="mr-1.5 text-small text-[var(--color-status-error)]">{t('ui.BotReviewTable.blocking')}</span>{title}</span>
          {row.title && <span className={`truncate text-small ${muted}`} title={row.title}>{row.title}</span>}
          {where(f) && <span className={`truncate font-mono text-meta ${muted}`} title={where(f)}>{where(f)}</span>}
        </div>
        <div className={`text-right text-small ${muted} @max-[760px]:hidden`}>
          <div className="truncate" title={row.author}>{row.author}</div><div>{statusWords(row, t)}</div>
        </div>
        <div className="text-right"><Tag tag={tag} t={t} testid={`bot-reviews-tag-${row.change}`} /></div>
      </summary>
      <Opened body={f.body} replies={f.replies} t={t} />
    </details>
    </RowShell>
  );
}

const lineRow = `${summaryRow} grid grid-cols-[118px_minmax(0,1fr)_120px_190px_70px] items-baseline gap-4 py-[7px] text-small @max-[760px]:grid-cols-[110px_minmax(0,1fr)_160px]`;
const cell = `truncate ${muted}`;

function LineRow({ row, text, note, body, replies, testid, t }: {
  row: ReviewedChange; text: string; note: string; body: string; replies?: ReviewFinding['replies']; testid: string; t: T;
}) {
  return (
    <RowShell row={row} top="top-[7px]" line="border-b border-[color-mix(in_srgb,var(--color-border)_60%,transparent)]" testid={testid}>
    <details className="group">
      <summary onClick={opens(body, replies) ? undefined : (e) => e.preventDefault()}
        className={`${lineRow} ${opens(body, replies) ? 'cursor-pointer hover:bg-[color-mix(in_srgb,var(--color-text)_4%,transparent)]' : 'cursor-default'}`}>
        <span aria-hidden />
        <span className={`relative truncate text-[var(--color-text-secondary)] ${opens(body, replies) ? CHEVRON : ''}`} title={text}>{text}</span>
        <span className={`${cell} @max-[760px]:hidden`} title={row.author}>{row.author}</span>
        <span className={cell} title={note}>{note}</span>
        <span className={`${cell} text-right @max-[760px]:hidden`}>{statusWords(row, t)}</span>
      </summary>
      <Opened body={body} replies={replies} t={t} />
    </details>
    </RowShell>
  );
}

function SilentRow({ row, t }: { row: ReviewedChange; t: T }) {
  const text = row.title || row.what || row.change;
  return (
    <div className="grid grid-cols-[118px_minmax(0,1fr)_120px_90px_70px] items-baseline gap-4 border-b border-[color-mix(in_srgb,var(--color-border)_60%,transparent)] py-[7px] text-small @max-[760px]:grid-cols-[110px_minmax(0,1fr)_90px]"
      data-testid={`bot-reviews-silent-${row.change}`}>
      <ChangeLink row={row} />
      <span className="truncate text-[var(--color-text-secondary)]" title={text}>{text}</span>
      <span className={`${cell} @max-[760px]:hidden`} title={row.author}>{row.author}</span>
      <span className={`${cell} tabular-nums`}>{shortTime(row.created_at ?? row.reviewed_at)}</span>
      <span className={`${cell} text-right @max-[760px]:hidden`}>{statusWords(row, t)}</span>
    </div>
  );
}

function Section({ title, count, hint, testid, children }: { title: string; count: number; hint?: string; testid: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col" data-testid={testid}>
      <h3 className="text-body font-semibold">{title} <span className={`font-normal ${muted}`}>{count}</span></h3>
      {hint && <p className={`mb-2 text-small ${muted}`}>{hint}</p>}
      {children}
    </section>
  );
}

export function BotReviewTable({ botId, lastWake }: { botId: string; lastWake?: string | null }) {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.botReviews(botId, lastWake));
  const [silentOpen, setSilentOpen] = useState(false);
  const [silentAll, setSilentAll] = useState(false);
  if (q.isError && !q.data) {
    return (
      <section className="flex flex-col gap-2" data-testid="bot-reviews">
        <OverlayError compact testid="bot-reviews-error" message={t('ui.BotReviewTable.unreadable')}
          onRetry={() => { void q.refetch(); }} />
      </section>
    );
  }
  if (!q.data) {
    return <section className="flex flex-col gap-2" data-testid="bot-reviews"><Hint testid="bot-reviews-loading">{t('ui.BotReviewTable.loading')}</Hint></section>;
  }
  const { rows, days } = q.data;
  if (rows.length === 0) {
    return <section data-testid="bot-reviews"><Hint testid="bot-reviews-none">{t('ui.BotReviewTable.none', { days })}</Hint></section>;
  }
  const written = (f: ReviewFinding) => !!(f.ref || f.title || f.body);
  const blocking = sortBlocking(rows.flatMap((row) => row.findings.filter((f) => written(f) && isBlocking(f)).map((f) => ({ row, f }))));
  // a change listed for its blocking comments is not listed again for its summary
  const withBlocking = new Set(blocking.map((b) => b.row));
  const summaries = rows.filter((row) => !withBlocking.has(row))
    .flatMap((row) => row.findings.filter((f) => written(f) && isOther(f)).map((f) => ({ row, f })));
  const forYou = rows.flatMap((row) => row.for_you.map((f) => ({ row, f })));
  const silent = rows.filter((r) => !r.findings.some(written) && r.for_you.length === 0);
  const open = blocking.filter((b) => { const tag = blockingTag(b.row, b.f); return tag === 'merged_open' || tag === 'waiting'; }).length;
  const fixed = blocking.filter((b) => blockingTag(b.row, b.f).startsWith('fixed')).length;
  const unknown = blocking.filter((b) => blockingTag(b.row, b.f) === 'unknown').length;
  const notLive = rows.some((r) => !r.live && r.live_error);
  const silentShown = silentAll ? silent : silent.slice(0, SILENT_SHOWN);
  return (
    <section className="@container flex flex-col gap-7" data-testid="bot-reviews">
      <p className="text-[14px] leading-[22px]" data-testid="bot-reviews-summary">
        <span className={`font-semibold ${open > 0 ? 'text-[var(--color-status-error)]' : ''}`} data-testid="bot-reviews-answer">
          {open > 0 ? t('ui.BotReviewTable.answerOpen', { count: open })
            : unknown > 0 ? t('ui.BotReviewTable.answerUnknown', { count: unknown }) : t('ui.BotReviewTable.answerNone')}</span>
        {' '}<span className={muted}>{t('ui.BotReviewTable.week', {
          days, reviewed: rows.length, blocking: blocking.length, fixed, summaries: summaries.length,
          forYou: forYou.length, silent: silent.length })}</span>
      </p>
      {q.isError && (
        <OverlayError compact testid="bot-reviews-refresh-error" message={t('ui.BotReviewTable.refreshFailed')}
          onRetry={() => { void q.refetch(); }} />
      )}
      {notLive && <Hint testid="bot-reviews-not-live">{t('ui.BotReviewTable.notLive')}</Hint>}

      {blocking.length > 0 && (
        <Section title={t('ui.BotReviewTable.secBlocking')} count={blocking.length} hint={t('ui.BotReviewTable.secBlockingHint')} testid="bot-reviews-group-blocking">
          {blocking.map((b) => <BlockingRow key={`${b.row.change}:${b.f.ref ?? b.f.title}`} item={b} t={t} />)}
        </Section>
      )}

      {forYou.length > 0 && (
        <Section title={t('ui.BotReviewTable.secForYou')} count={forYou.length} hint={t('ui.BotReviewTable.secForYouHint')} testid="bot-reviews-group-for-you">
          {forYou.map(({ row, f }, i) => (
            <LineRow key={`${row.change}:${i}`} row={row} text={f.title} t={t} testid={`bot-reviews-for-you-${row.change}`}
              note={f.confidence != null ? t('ui.BotReviewTable.forYouNoteConfidence', { confidence: f.confidence }) : t('ui.BotReviewTable.forYouNote')}
              body={[where(f), f.body].filter(Boolean).join('\n\n')} />
          ))}
        </Section>
      )}

      {summaries.length > 0 && (
        <Section title={t('ui.BotReviewTable.secSummaries')} count={summaries.length} hint={t('ui.BotReviewTable.secSummariesHint')} testid="bot-reviews-group-summaries">
          {summaries.map(({ row, f }) => (
            <LineRow key={`${row.change}:${f.ref}`} row={row} text={isSummary(f) ? row.title || f.title : f.title || row.title}
              t={t} testid={`bot-reviews-summary-${row.change}`}
              note={isSummary(f) ? t('ui.BotReviewTable.summaryNote', { view: row.view ? reviewViewWords(row.view, t) : '—' })
                : where(f) || t('ui.BotReviewTable.commentNote')}
              body={f.body} replies={f.replies} />
          ))}
        </Section>
      )}

      {silent.length > 0 && (
        <Section title={t('ui.BotReviewTable.secSilent')} count={silent.length} testid="bot-reviews-group-silent">
          {!silentOpen ? (
            <button type="button" className={`self-start text-small hover:underline ${muted}`} data-testid="bot-reviews-silent-show"
              onClick={() => setSilentOpen(true)}>{t('ui.BotReviewTable.showSilent', { count: silent.length })}</button>
          ) : (
            <>
              {silentShown.map((r) => <SilentRow key={`${r.source}:${r.change}`} row={r} t={t} />)}
              <div className="mt-2 flex gap-4">
                {silent.length > silentShown.length && (
                  <button type="button" className={`text-small hover:underline ${muted}`} onClick={() => setSilentAll(true)}>
                    {t('ui.BotReviewTable.showRest', { count: silent.length - silentShown.length })}</button>
                )}
                <button type="button" className={`text-small hover:underline ${muted}`} data-testid="bot-reviews-silent-hide"
                  onClick={() => { setSilentOpen(false); setSilentAll(false); }}>{t('ui.BotReviewTable.hideSilent')}</button>
              </div>
            </>
          )}
        </Section>
      )}
    </section>
  );
}
