/**
 * BotReviewTable — a review Bot's Work page (design docs/design/2026-12-08-bots-review.md
 * §3.11): the changes it reviewed in the last 7 days (GET /api/bots/{id}/reviews, the
 * backend's core/bots/review_table), one row per change, grouped by what the person should
 * do. The advice is the backend's, computed by rule; nothing here judges a change.
 *
 * - One line on top: how many changes it reviewed, how many need the person, how many can be
 *   approved, how many are done.
 * - Three groups in this order: 需要你处理 (fix_after_merge, wait, dont_approve), 可以 approve
 *   (approve), 已合入 · 没有问题 (none; collapsed, with its count). An empty group is not shown.
 * - Columns with the same widths in every group (`table-layout: fixed`, one `colgroup`):
 *   created (MM/DD HH:mm, local) · the change (a link, its status and package under it) ·
 *   what it does and its key decisions · author · whether it fits the project's direction
 *   (coloured only for concern / conflict / duplicate) · the Bot's view and how many of its
 *   blocking comments are still open · the advice.
 * - One thing stands out: the advice tag of a row that needs the person (strong colour);
 *   every other advice and every other cell is muted (s_frontend-design design-judgment).
 * - A row with findings has a detail row under it: each finding's title, `file Lline`, its
 *   state now and its body (trimmed, the whole text one click away).
 * - A row whose state could not be read live says so (its recorded status is shown).
 *
 * @exports BotReviewTable, groupReviews, adviceTone, shortTime
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { overlayQuery } from './overlayQueries';
import { OverlayError } from './OverlayState';
import { SectionLabel, Hint, tableHeadClass, type Tone } from '../overlay';
import { openExternal } from '../../utils/openExternal';
import type { ReviewAdvice, ReviewedChange, ReviewFinding } from '../../services/bots';
import { reviewViewWords, type T } from './botsText';

const muted = 'text-[var(--color-text-muted)]';
/** How much of a finding's body shows before "show all". */
const BODY_SHOWN = 240;
/** The advices of rows that need the person: the first group, the only strong tags. */
const NEED_YOU: ReadonlySet<ReviewAdvice> = new Set(['fix_after_merge', 'wait', 'dont_approve']);

/** The rows by group, each in the backend's order (newest first). */
export function groupReviews(rows: ReviewedChange[]): { needYou: ReviewedChange[]; approve: ReviewedChange[]; done: ReviewedChange[] } {
  return {
    needYou: rows.filter((r) => NEED_YOU.has(r.advice)),
    approve: rows.filter((r) => r.advice === 'approve'),
    done: rows.filter((r) => !NEED_YOU.has(r.advice) && r.advice !== 'approve'),
  };
}

/** The tone of an advice tag: strong only for a row that needs the person. */
export function adviceTone(advice: ReviewAdvice): Tone {
  if (advice === 'fix_after_merge' || advice === 'dont_approve') return 'error';
  if (advice === 'wait') return 'warning';
  return 'neutral';
}

/** `MM/DD HH:mm` in local time; '—' without a time. */
export function shortTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '—';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

const TONE_VAR: Record<Tone, string> = {
  neutral: '--color-text-muted', success: '--color-status-success', warning: '--color-status-warning',
  error: '--color-status-error', primary: '--color-primary',
};

function AdviceTag({ row, t }: { row: ReviewedChange; t: T }) {
  const tone = adviceTone(row.advice);
  // an abandoned change needs nothing either; said as what it is
  const words = row.advice === 'none' && row.status === 'abandoned'
    ? t('ui.BotReviewTable.adviceAbandoned') : t(`ui.BotReviewTable.advice_${row.advice}`);
  if (tone === 'neutral') {
    return <span className={`text-small ${muted}`} data-testid={`bot-reviews-advice-${row.change}`} data-tone="neutral">{words}</span>;
  }
  const v = TONE_VAR[tone];
  return (
    <span className="inline-block rounded px-1.5 py-0.5 text-small font-semibold" data-testid={`bot-reviews-advice-${row.change}`}
      data-tone={tone} style={{ color: `var(${v})`, background: `color-mix(in srgb, var(${v}) 14%, transparent)` }}>{words}</span>
  );
}

function ChangeCell({ row, t }: { row: ReviewedChange; t: T }) {
  const [failed, setFailed] = useState(false);
  const status = t(`ui.BotReviewTable.status_${row.status}`) + (row.approved ? ` · ${t('ui.BotReviewTable.approved')}` : '');
  return (
    <div className="flex flex-col gap-0.5 min-w-0">
      {row.url ? (
        <button type="button" className="truncate text-left font-mono text-[var(--color-primary)] hover:underline focus-visible:underline"
          title={row.title || row.change} data-testid={`bot-reviews-link-${row.change}`}
          onClick={() => { setFailed(false); openExternal(row.url).catch(() => setFailed(true)); }}>{row.change}</button>
      ) : <span className="truncate font-mono" title={row.title || row.change}>{row.change}</span>}
      <span className={`text-meta truncate ${muted}`} data-testid={`bot-reviews-status-${row.change}`}>
        {status}{row.packages.length > 0 && ` · ${row.packages.join(', ')}`}</span>
      {!row.live && (
        <span className={`text-meta ${muted}`} title={row.live_error} data-testid={`bot-reviews-stale-${row.change}`}>
          {t('ui.BotReviewTable.notLive')}</span>
      )}
      {failed && (
        <span className="select-all text-meta text-[var(--color-status-warning)]" role="alert">
          {t('ui.BotsReview.openFailed', { url: row.url })}</span>
      )}
    </div>
  );
}

function DirectionCell({ row, t }: { row: ReviewedChange; t: T }) {
  const d = row.direction;
  if (!d) return <span className={muted}>—</span>;
  const tone = d.fit === 'concern' ? '--color-status-warning' : d.fit === 'aligned' ? null : '--color-status-error';
  return (
    <span className={tone ? '' : muted} style={tone ? { color: `var(${tone})` } : undefined}
      data-testid={`bot-reviews-direction-${row.change}`} data-fit={d.fit}>
      {d.why || t(`ui.BotReviewTable.fit_${d.fit}`)}
    </span>
  );
}

function where(f: { file: string; line: number | null; end_line: number | null }): string {
  if (!f.file) return '';
  if (!f.line) return f.file;
  return f.end_line && f.end_line !== f.line ? `${f.file} L${f.line}-${f.end_line}` : `${f.file} L${f.line}`;
}

function Body({ text, t }: { text: string; t: T }) {
  const [open, setOpen] = useState(false);
  if (!text) return null;
  const long = text.length > BODY_SHOWN;
  return (
    <div className="text-small whitespace-pre-wrap">
      {long && !open ? `${text.slice(0, BODY_SHOWN).trimEnd()}…` : text}
      {long && (
        <button type="button" className={`ml-2 text-meta hover:underline ${muted}`} onClick={() => setOpen(!open)}>
          {open ? t('ui.BotReviewTable.showLess') : t('ui.BotReviewTable.showAll')}</button>
      )}
    </div>
  );
}

function FindingLine({ f, revision, t }: { f: ReviewFinding; revision: number; t: T }) {
  const open = f.blocking && f.state !== 'fixed';
  return (
    <li className="flex flex-col gap-0.5" data-testid="bot-reviews-finding" data-state={f.state}>
      <span className="text-small">
        <span className={open ? 'font-semibold' : ''}>{f.title || (f.ref ?? '')}</span>
        {where(f) && <span className={`ml-2 font-mono text-meta ${muted}`}>{where(f)}</span>}
        {f.revision != null && f.revision !== revision && (
          <span className={`ml-2 text-meta ${muted}`}>{t('ui.BotReviewTable.fromRevision', { revision: f.revision })}</span>
        )}
        <span className={`ml-2 text-meta ${muted}`}>
          {[f.severity, t(`ui.BotReviewTable.state_${f.state}`)].filter(Boolean).join(' · ')}</span>
      </span>
      <Body text={f.body} t={t} />
    </li>
  );
}

const COLS = ['created', 'change', 'what', 'author', 'direction', 'view', 'advice'] as const;
/** The same widths in every group (`table-layout: fixed`). */
const WIDTHS = ['9%', '13%', '29%', '9%', '18%', '10%', '12%'];

function GroupTable({ rows, t, testid }: { rows: ReviewedChange[]; t: T; testid: string }) {
  return (
    <table className="w-full table-fixed border-collapse text-small" data-testid={testid}>
      <colgroup>{WIDTHS.map((w, i) => <col key={COLS[i]} style={{ width: w }} />)}</colgroup>
      <thead>
        <tr>{COLS.map((c) => <th key={c} className={`${tableHeadClass} pb-1.5 pr-3 align-bottom`}>{t(`ui.BotReviewTable.col_${c}`)}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((r) => {
          const findings = r.findings.filter((f) => f.title || f.body || f.ref);
          const details = findings.length > 0 || r.for_you.length > 0;
          return [
            <tr key={`${r.source}:${r.change}`} className={`align-top ${details ? '' : 'border-b border-[var(--color-border)]'}`}
              data-testid={`bot-reviews-row-${r.change}`} data-advice={r.advice}>
              <td className={`py-2 pr-3 tabular-nums ${muted}`}>{shortTime(r.created_at)}</td>
              <td className="py-2 pr-3"><ChangeCell row={r} t={t} /></td>
              <td className="py-2 pr-3">
                <div className="flex flex-col gap-1 min-w-0">
                  <span>{r.what || <span className={muted}>{r.title}</span>}</span>
                  {r.decisions.length > 0 && (
                    <ul className={`list-disc pl-4 text-meta ${muted}`}>{r.decisions.map((d, i) => <li key={i}>{d}</li>)}</ul>
                  )}
                </div>
              </td>
              <td className={`py-2 pr-3 truncate ${muted}`} title={r.author}>{r.author || '—'}</td>
              <td className="py-2 pr-3"><DirectionCell row={r} t={t} /></td>
              <td className={`py-2 pr-3 ${muted}`} data-testid={`bot-reviews-view-${r.change}`}>
                {r.view ? reviewViewWords(r.view, t) : '—'}
                {r.blocking_open > 0 && <div className="text-meta">{t('ui.BotReviewTable.blockingOpen', { count: r.blocking_open })}</div>}
              </td>
              <td className="py-2"><AdviceTag row={r} t={t} /></td>
            </tr>,
            details && (
              <tr key={`${r.source}:${r.change}:details`} className="border-b border-[var(--color-border)]"
                data-testid={`bot-reviews-details-${r.change}`}>
                <td />
                <td colSpan={6} className="pb-2 pr-3">
                  <ul className="flex flex-col gap-1.5 border-l-2 border-[var(--color-border)] pl-3">
                    {findings.map((f, i) => <FindingLine key={f.ref ?? `k${i}`} f={f} revision={r.revision} t={t} />)}
                    {r.for_you.map((f, i) => (
                      <FindingLine key={`y${i}`} t={t} revision={r.revision}
                        f={{ ...f, blocking: false, ref: null, revision: r.revision, state: 'kept',
                             severity: `${f.severity} · ${t('ui.BotReviewTable.forYou')}` }} />
                    ))}
                  </ul>
                </td>
              </tr>
            ),
          ];
        })}
      </tbody>
    </table>
  );
}

export function BotReviewTable({ botId, lastWake }: { botId: string; lastWake?: string | null }) {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.botReviews(botId, lastWake));
  const title = <SectionLabel>{t('ui.BotReviewTable.title')}</SectionLabel>;
  if (q.isError && !q.data) {
    return (
      <section className="flex flex-col gap-2" data-testid="bot-reviews">
        {title}
        <OverlayError compact testid="bot-reviews-error" message={t('ui.BotReviewTable.unreadable')}
          onRetry={() => { void q.refetch(); }} />
      </section>
    );
  }
  if (!q.data) {
    return <section className="flex flex-col gap-2" data-testid="bot-reviews">{title}<Hint testid="bot-reviews-loading">{t('ui.BotReviewTable.loading')}</Hint></section>;
  }
  const { rows, counts, days } = q.data;
  const g = groupReviews(rows);
  return (
    <section className="flex flex-col gap-4" data-testid="bot-reviews">
      {title}
      {rows.length === 0 ? <Hint testid="bot-reviews-none">{t('ui.BotReviewTable.none', { days })}</Hint> : (
        <>
          <p className="text-body" data-testid="bot-reviews-summary">
            {t('ui.BotReviewTable.summary', { days, reviewed: counts.reviewed })}
            {' · '}<span className={counts.need_you > 0 ? 'font-semibold' : muted}>{t('ui.BotReviewTable.summaryNeedYou', { count: counts.need_you })}</span>
            <span className={muted}>{' · '}{t('ui.BotReviewTable.summaryApprove', { count: counts.approve })}
              {' · '}{t('ui.BotReviewTable.summaryDone', { count: counts.done })}</span>
          </p>
          {g.needYou.length > 0 && (
            <div className="flex flex-col gap-1.5" data-testid="bot-reviews-group-need-you">
              <h3 className="text-body font-semibold">{t('ui.BotReviewTable.groupNeedYou', { count: g.needYou.length })}</h3>
              <GroupTable rows={g.needYou} t={t} testid="bot-reviews-table-need-you" />
            </div>
          )}
          {g.approve.length > 0 && (
            <div className="flex flex-col gap-1.5" data-testid="bot-reviews-group-approve">
              <h3 className="text-body font-semibold">{t('ui.BotReviewTable.groupApprove', { count: g.approve.length })}</h3>
              <GroupTable rows={g.approve} t={t} testid="bot-reviews-table-approve" />
            </div>
          )}
          {g.done.length > 0 && (
            <details className="flex flex-col gap-1.5" data-testid="bot-reviews-group-done">
              <summary className={`cursor-pointer text-body font-semibold ${muted}`}>{t('ui.BotReviewTable.groupDone', { count: g.done.length })}</summary>
              <GroupTable rows={g.done} t={t} testid="bot-reviews-table-done" />
            </details>
          )}
        </>
      )}
    </section>
  );
}
