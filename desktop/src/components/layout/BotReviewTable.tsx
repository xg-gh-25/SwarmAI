/**
 * BotReviewTable — a review Bot's Work page (design SwarmAI Brain
 * 2-understanding/knowledge/designs/2026-12-15-review-bot-work-page.md): what needs the
 * person, shown at once. GET /api/bots/{id}/reviews (backend core/bots/review_table)
 * answers from the Bot's records and the live state the Bot runtime keeps fresh in the
 * background (core/bots/review_live): opening the page never reads the review source.
 * Nothing here judges a change: the advice, the states and whether a row may be offered
 * for approval (`can_approve`) are the backend's.
 *
 * - Top line: "N 件要你处理" (N: the three groups below), one muted line of the week's
 *   counts, and on the right when the state was read and the refresh button (the runtime
 *   reads it now; the page reads again while that runs).
 * - 「可以批准」: open changes the Bot advises approving whose state is fresh. 去批准 only
 *   opens the change in the review system (the person approves there); 看 Bot 的总评 shows
 *   the Bot's summary inline.
 * - 「合进去了，没修」: blocking comments on merged changes the author did not fix. 建 ToDo
 *   跟进 makes a ToDo work packet (POST /api/todos) and records it; 不跟进 records the
 *   person's choice; either takes the row out of the group.
 * - 「只给你看」: findings kept for the person (below the bar, or kept as a draft).
 *   发到 CR copies the comment and opens the change, where the person posts it (no path
 *   writes on the change in their name from here), and records that; 忽略 records the
 *   choice; either takes the row out.
 * - Collapsed below, counts first: 已解决, 没问题, 还在审查中 (open changes not offered for
 *   approval, each with why: waiting for the author, a direction the Bot flags, a state
 *   not read lately), every comment kept for the person in the last 30 days (all
 *   revisions, older than the table's week too: BotKeptComments, the person's only copy of
 *   them), 每次醒来 (the Bot's wakes, passed in by the Work panel).
 * - 建 ToDo 跟进 makes the ToDo once: when recording the choice fails, a retry records it
 *   with the ToDo already made.
 * - Statuses and authors are plain text; only buttons look like buttons. A row whose state
 *   is stale says so in plain muted text ("状态未更新 · 上次 <time>").
 *
 * @exports BotReviewTable, groupsOf, isBlocking, isSummary, shortTime
 */
import { useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { overlayQuery } from './overlayQueries';
import { OverlayError } from './OverlayState';
import { Hint } from '../overlay';
import { openExternal } from '../../utils/openExternal';
import { copyToClipboard } from '../../utils/clipboard';
import { botsService, type ReviewChoice, type ReviewedChange, type ReviewFinding } from '../../services/bots';
import { todosService } from '../../services/todos';
import { reviewViewWords, type T } from './botsText';
import { BotKeptComments } from './BotKeptComments';

const muted = 'text-[var(--color-text-muted)]';
const mono = 'font-mono text-small';
/** How much of a comment's text shows before "show all". */
const BODY_SHOWN = 600;
/** How often the page reads again while a refresh runs (ms). */
const REFRESH_POLL_MS = 1500;
/** The most characters of the Bot's text a ToDo work packet carries. */
const TODO_TEXT_MAX = 4000;

/** A blocking comment: the backend's `kind`, or (an older backend) the `blocking` flag. */
export function isBlocking(f: ReviewFinding): boolean {
  return f.kind ? f.kind === 'blocking' : f.blocking;
}

/** The Bot's review-level comment: the backend's `kind`, or (an older backend) a written,
 *  non-blocking comment with no file. */
export function isSummary(f: ReviewFinding): boolean {
  return f.kind ? f.kind === 'summary' : !f.blocking && !f.file && !!f.ref;
}

/** `MM/DD HH:mm` in local time; '' without a time. */
export function shortTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

type Place = { file: string; line: number | null; end_line: number | null };

function where(f: Place): string {
  if (!f.file) return '';
  if (!f.line) return f.file;
  return f.end_line && f.end_line !== f.line ? `${f.file}:${f.line}-${f.end_line}` : `${f.file}:${f.line}`;
}

export type Item = { row: ReviewedChange; f: ReviewFinding };
/** An item kept for the person: a for-you finding, or a comment kept as a draft. */
export type Kept = Place & { row: ReviewedChange; item?: string; title: string; body: string; confidence?: number | null };
/** An open change not offered for approval, and why. */
export type Other = { row: ReviewedChange; why: 'wait' | 'dont_approve' | 'stale' | 'approved' };

const written = (f: ReviewFinding) => !!(f.ref || f.title || f.body);

/** Whether the backend offers the row for approval (an older backend without
 *  `can_approve`: never, as it cannot say whether the state is fresh). */
function canApprove(r: ReviewedChange): boolean {
  return r.can_approve === true;
}

/** The page's groups from the table's rows (module docstring); items the person already
 *  decided on (`choice`, or *done* this visit) are left out of the three groups. */
export function groupsOf(rows: ReviewedChange[], done: ReadonlySet<string> = new Set()) {
  const open = (x: { item?: string; choice?: ReviewChoice | null }) => !x.choice && !(x.item && done.has(x.item));
  const approve = rows.filter(canApprove);
  const merged: Item[] = rows.filter((r) => r.advice === 'fix_after_merge').flatMap((row) => row.findings
    .filter((f) => written(f) && isBlocking(f) && f.state !== 'fixed' && f.state !== 'kept' && open(f))
    .map((f) => ({ row, f })));
  const forYou: Kept[] = rows.flatMap((row) => [
    ...row.for_you.filter(open).map((f) => ({ row, item: f.item, title: f.title, body: f.body, file: f.file,
      line: f.line, end_line: f.end_line, confidence: f.confidence })),
    ...row.findings.filter((f) => f.state === 'kept' && !isSummary(f) && written(f) && open(f))
      .map((f) => ({ row, item: f.item, title: f.title, body: f.body, file: f.file, line: f.line,
        end_line: f.end_line, confidence: null })),
  ]);
  const fixed: Item[] = rows.flatMap((row) => row.findings
    .filter((f) => written(f) && !isSummary(f) && f.state === 'fixed').map((f) => ({ row, f })));
  const silent = rows.filter((r) => !r.findings.some(written) && r.for_you.length === 0);
  const others: Other[] = rows.filter((r) => r.status === 'open' && !canApprove(r)).map((row) => ({
    row,
    why: row.advice === 'wait' ? 'wait' : row.advice === 'dont_approve' ? 'dont_approve'
      : row.approved ? 'approved' : 'stale',
  }));
  return { approve, merged, forYou, fixed, silent, others, attention: approve.length + merged.length + forYou.length };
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

/** "author · 审查中", and when the state is stale "状态未更新 · 上次 <time>". */
function StateLine({ row, extra, t }: { row: ReviewedChange; extra?: string; t: T }) {
  const status = t(`ui.BotReviewTable.status_${row.status}`);
  return (
    <div className={`flex min-w-0 flex-col text-small ${muted} ${under}`}>
      <span className="truncate" title={row.author}>{[extra, row.author, status].filter(Boolean).join(' · ')}</span>
      {row.stale && (
        <span data-testid={`bot-reviews-stale-${row.change}`}>
          {row.live_at ? t('ui.BotReviewTable.staleSince', { time: shortTime(row.live_at) }) : t('ui.BotReviewTable.staleNever')}</span>
      )}
    </div>
  );
}

// wide: change | text | state | buttons; narrow: change | text, the state and the buttons under the text
const rowGrid = 'grid grid-cols-[118px_minmax(0,1fr)_200px_auto] items-start gap-x-4 gap-y-1.5 border-b border-[var(--color-border)] py-3 @max-[760px]:grid-cols-[110px_minmax(0,1fr)]';
const under = '@max-[760px]:col-start-2';
const actions = `flex flex-wrap justify-end gap-2 ${under} @max-[760px]:justify-start @max-[760px]:pt-1`;

function Section({ title, count, testid, children }: { title: string; count: number; testid: string; children: ReactNode }) {
  return (
    <section className="flex flex-col" data-testid={testid}>
      <h3 className="text-body font-semibold">{title} <span className={`font-normal ${muted}`}>{count}</span></h3>
      {children}
    </section>
  );
}

/** The Bot's summary of a change, inline under its row (看 Bot 的总评). */
function SummaryText({ row, t }: { row: ReviewedChange; t: T }) {
  const top = row.findings.find(isSummary);
  const text = row.summary || top?.body || top?.title || '';
  return (
    <div className="col-span-full ml-[134px] max-w-[980px] border-l-2 border-[var(--color-border)] pl-3.5 text-small text-[var(--color-text-secondary)] @max-[760px]:ml-0"
      data-testid={`bot-reviews-summary-${row.change}`}>
      {row.view && <div className={muted}>{t('ui.BotReviewTable.viewIs', { view: reviewViewWords(row.view, t) })}</div>}
      {row.what && <div>{row.what}</div>}
      {text ? <Text text={text} t={t} /> : <div className={muted}>{t('ui.BotReviewTable.noSummary')}</div>}
      {row.direction?.why && <div className="mt-1">{row.direction.why}</div>}
    </div>
  );
}

function ApproveRow({ row, t }: { row: ReviewedChange; t: T }) {
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <div className={rowGrid} data-testid={`bot-reviews-approve-${row.change}`}>
      <ChangeLink row={row} />
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="truncate font-medium" title={row.title}>{row.title || row.what || row.change}</span>
        {row.packages.length > 0 && <span className={`truncate font-mono text-meta ${muted}`}>{row.packages.join(', ')}</span>}
      </div>
      <StateLine row={row} t={t} />
      <div className={actions}>
        <button type="button" className="btn-sm btn-primary" data-testid={`bot-reviews-go-approve-${row.change}`}
          onClick={() => { setFailed(false); openExternal(row.url).catch(() => setFailed(true)); }}>{t('ui.BotReviewTable.goApprove')}</button>
        <button type="button" className="btn-sm btn-secondary" aria-expanded={open} data-testid={`bot-reviews-show-summary-${row.change}`}
          onClick={() => setOpen(!open)}>{open ? t('ui.BotReviewTable.hideSummary') : t('ui.BotReviewTable.showSummary')}</button>
      </div>
      {failed && <span className="col-span-full select-all text-meta text-[var(--color-status-warning)]" role="alert">{t('ui.BotsReview.openFailed', { url: row.url })}</span>}
      {open && <SummaryText row={row} t={t} />}
    </div>
  );
}

/** A comment's title, a toggle to its text when it has one (a text button, not a button look). */
function CommentTitle({ title, body, lead, t }: { title: string; body: string; lead?: string; t: T }) {
  const [open, setOpen] = useState(false);
  const head = <>{lead && <span className="mr-1.5 text-small text-[var(--color-status-error)]">{lead}</span>}{title}</>;
  return (
    <>
      {body ? (
        <button type="button" className="text-left font-medium hover:underline" aria-expanded={open} onClick={() => setOpen(!open)}>{head}</button>
      ) : <span className="font-medium">{head}</span>}
      {open && <div className="mt-1 text-small text-[var(--color-text-secondary)]"><Text text={body} t={t} /></div>}
    </>
  );
}

type Act = (item: string, run: () => Promise<void>) => Promise<void>;

function MergedRow({ botId, it, act, busy, made, t }: {
  botId: string; it: Item; act: Act; busy: boolean; made: Map<string, string>; t: T;
}) {
  const { row, f } = it;
  const place = where(f);
  const makeTodo = async () => {
    // a ToDo made on an earlier try whose choice was not recorded is not made again
    const before = made.get(f.item!);
    if (before) {
      await botsService.reviewChoice(botId, f.item!, 'todo', before);
      return;
    }
    const lines = [
      t('ui.BotReviewTable.todoChange', { change: row.change, url: row.url }),
      t('ui.BotReviewTable.todoComment', { title: f.title || f.ref || '' }),
      place && t('ui.BotReviewTable.todoWhere', { where: place }),
      row.author && t('ui.BotReviewTable.todoAuthor', { author: row.author }),
      f.body && `\n${f.body.slice(0, TODO_TEXT_MAX)}`,
    ].filter(Boolean);
    const todo = await todosService.create({
      workspaceId: 'swarmws',
      title: t('ui.BotReviewTable.todoTitle', { change: row.change, title: f.title || row.title || '' }).slice(0, 500),
      sourceType: 'integration',
      // a blocking comment the person chose to keep as their own ToDo
      priority: 'high',
      owner: 'person',
      description: lines.join('\n'),
      linkedContext: JSON.stringify({ next_step: t('ui.BotReviewTable.todoNext'), change: row.change, url: row.url,
        file: f.file || undefined, line: f.line ?? undefined }),
    });
    made.set(f.item!, todo.id);
    await botsService.reviewChoice(botId, f.item!, 'todo', todo.id);
  };
  return (
    <div className={rowGrid} data-testid={`bot-reviews-merged-${row.change}`}>
      <ChangeLink row={row} />
      <div className="flex min-w-0 flex-col gap-0.5">
        <CommentTitle title={f.title || f.ref || ''} body={f.body} lead={t('ui.BotReviewTable.blocking')} t={t} />
        {row.title && <span className={`truncate text-small ${muted}`} title={row.title}>{row.title}</span>}
        {place && <span className={`truncate font-mono text-meta ${muted}`} title={place}>{place}</span>}
      </div>
      <StateLine row={row} t={t} />
      {f.item && (
        <div className={actions}>
          <button type="button" className="btn-sm btn-primary" disabled={busy} data-testid={`bot-reviews-todo-${row.change}`}
            onClick={() => { void act(f.item!, makeTodo); }}>{t('ui.BotReviewTable.makeTodo')}</button>
          <button type="button" className="btn-sm btn-secondary" disabled={busy} data-testid={`bot-reviews-no-follow-${row.change}`}
            onClick={() => { void act(f.item!, () => botsService.reviewChoice(botId, f.item!, 'no_follow')); }}>
            {t('ui.BotReviewTable.noFollow')}</button>
        </div>
      )}
    </div>
  );
}

function KeptRow({ botId, k, act, busy, t }: { botId: string; k: Kept; act: Act; busy: boolean; t: T }) {
  const { row } = k;
  const place = where(k);
  const send = async () => {
    const text = [place, k.body || k.title].filter(Boolean).join('\n\n');
    if (!(await copyToClipboard(text))) throw new Error(t('ui.BotReviewTable.copyFailed'));
    await openExternal(row.url);
    await botsService.reviewChoice(botId, k.item!, 'sent');
  };
  const note = [k.confidence != null ? t('ui.BotReviewTable.confidence', { confidence: k.confidence }) : '',
    t(`ui.BotReviewTable.status_${row.status}`)].filter(Boolean).join(' · ');
  return (
    <div className={rowGrid} data-testid={`bot-reviews-for-you-${row.change}`}>
      <ChangeLink row={row} />
      <div className="flex min-w-0 flex-col gap-0.5">
        <CommentTitle title={k.title || row.title} body={k.body} t={t} />
        {place && <span className={`truncate font-mono text-meta ${muted}`} title={place}>{place}</span>}
      </div>
      <div className={`flex flex-col text-small ${muted} ${under}`}>
        <span>{note}</span>
        {row.stale && <span>{row.live_at ? t('ui.BotReviewTable.staleSince', { time: shortTime(row.live_at) }) : t('ui.BotReviewTable.staleNever')}</span>}
      </div>
      {k.item && (
        <div className={actions}>
          <button type="button" className="btn-sm btn-secondary" disabled={busy} title={t('ui.BotReviewTable.sendHint')}
            data-testid={`bot-reviews-send-${row.change}`} onClick={() => { void act(k.item!, send); }}>{t('ui.BotReviewTable.send')}</button>
          <button type="button" className="btn-sm btn-secondary" disabled={busy} data-testid={`bot-reviews-ignore-${row.change}`}
            onClick={() => { void act(k.item!, () => botsService.reviewChoice(botId, k.item!, 'ignore')); }}>
            {t('ui.BotReviewTable.ignore')}</button>
        </div>
      )}
    </div>
  );
}

const lineRow = `grid grid-cols-[118px_minmax(0,1fr)_200px] items-baseline gap-4 border-b border-[color-mix(in_srgb,var(--color-border)_60%,transparent)] py-[7px] text-small @max-[760px]:grid-cols-[110px_minmax(0,1fr)]`;

function Collapsed({ title, count, testid, children }: { title: string; count?: number; testid: string; children: ReactNode }) {
  return (
    <details data-testid={testid}>
      <summary className={`cursor-pointer text-small ${muted}`}>{count === undefined ? title : `${title} ${count}`}</summary>
      <div className="flex flex-col pt-2">{children}</div>
    </details>
  );
}

export function BotReviewTable({ botId, lastWake, wakes, wakeCount, keptAll }: {
  botId: string; lastWake?: string | null; wakes?: ReactNode; wakeCount?: number;
  /** the Bot has a review scope: every comment kept for the person in the last 30 days
   *  (all revisions, BotKeptComments) stays reachable, collapsed */
  keptAll?: boolean;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const keptQ = useQuery({ ...overlayQuery.botKeptComments(botId), enabled: keptAll === true });
  const made = useRef(new Map<string, string>()).current;
  const q = useQuery({
    ...overlayQuery.botReviews(botId, lastWake),
    refetchInterval: (query) => (query.state.data?.refreshing ? REFRESH_POLL_MS : false),
  });
  const [done, setDone] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [asked, setAsked] = useState(false);
  const reload = () => qc.invalidateQueries({ queryKey: ['overlay', 'bots', 'reviews', botId] });
  const act: Act = async (item, run) => {
    setBusy(true); setError(null);
    try {
      await run();
      setDone((d) => new Set([...d, item]));
      void reload();
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : t('ui.BotReviewTable.actionFailed'));
    } finally {
      setBusy(false);
    }
  };
  const refresh = async () => {
    setError(null); setAsked(true);
    try {
      await botsService.refreshReviews(botId);
      void reload();
    } catch {
      setError(t('ui.BotReviewTable.refreshAskFailed'));
    } finally {
      setAsked(false);
    }
  };

  // the wakes are there in every state: they are where a failure is diagnosed
  const wakesPart = (count?: number) => wakes && (
    <Collapsed title={t('ui.BotReviewTable.wakes')} count={count} testid="bot-wakes-disclosure">{wakes}</Collapsed>
  );
  // the person's only copy of what was kept for them: reachable whatever the table's state
  const keptPart = keptAll && (keptQ.data?.length ?? 0) > 0 && (
    <Collapsed title={t('ui.BotReviewTable.secKeptAll')} count={keptQ.data!.length} testid="bot-reviews-kept-all">
      <BotKeptComments botId={botId} />
    </Collapsed>
  );
  if (q.isError && !q.data) {
    return (
      <section className="flex flex-col gap-2" data-testid="bot-reviews">
        <OverlayError compact testid="bot-reviews-error" message={t('ui.BotReviewTable.unreadable')}
          onRetry={() => { void q.refetch(); }} />
        {keptPart}
        {wakesPart(wakeCount)}
      </section>
    );
  }
  if (!q.data) {
    return (
      <section className="flex flex-col gap-2" data-testid="bot-reviews">
        <Hint testid="bot-reviews-loading">{t('ui.BotReviewTable.loading')}</Hint>
        {keptPart}
        {wakesPart(wakeCount)}
      </section>
    );
  }
  const { rows, days, counts } = q.data;
  const refreshing = q.data.refreshing === true || asked;
  const g = groupsOf(rows, done);
  const blocking = counts.blocking ?? rows.flatMap((r) => r.findings).filter((f) => written(f) && isBlocking(f)).length;
  const blockingFixed = rows.flatMap((r) => r.findings).filter((f) => isBlocking(f) && f.state === 'fixed').length;
  const header = (
    <div className="flex flex-wrap items-start justify-between gap-3" data-testid="bot-reviews-summary">
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className={`text-[15px] font-semibold ${g.attention > 0 ? '' : muted}`} data-testid="bot-reviews-answer">
          {g.attention > 0 ? t('ui.BotReviewTable.attention', { count: g.attention }) : t('ui.BotReviewTable.attentionNone')}</span>
        <span className={`text-small ${muted}`} data-testid="bot-reviews-week">
          {t('ui.BotReviewTable.weekLine', { days, reviewed: rows.length, blocking, fixed: blockingFixed, silent: g.silent.length })}</span>
      </div>
      <div className={`flex items-center gap-3 text-small ${muted}`}>
        <span data-testid="bot-reviews-read-at">
          {refreshing ? t('ui.BotReviewTable.refreshing')
            : q.data.read_at ? t('ui.BotReviewTable.readAt', { time: shortTime(q.data.read_at) }) : t('ui.BotReviewTable.readNever')}</span>
        <button type="button" className="btn-sm btn-secondary" disabled={refreshing} data-testid="bot-reviews-refresh"
          onClick={() => { void refresh(); }}>{t('ui.BotReviewTable.refresh')}</button>
      </div>
    </div>
  );
  if (rows.length === 0) {
    return (
      <section className="@container flex flex-col gap-4" data-testid="bot-reviews">
        {header}
        <Hint testid="bot-reviews-none">{t('ui.BotReviewTable.none', { days })}</Hint>
        {keptPart}
        {wakesPart(wakeCount ?? counts.wakes ?? 0)}
      </section>
    );
  }
  const otherWhy = (o: Other) => o.why === 'wait'
    ? t('ui.BotReviewTable.whyWait', { count: o.row.blocking_open }) : t(`ui.BotReviewTable.why_${o.why}`);
  return (
    <section className="@container flex flex-col gap-7" data-testid="bot-reviews">
      {header}
      {q.isError && (
        <OverlayError compact testid="bot-reviews-refresh-error" message={t('ui.BotReviewTable.refreshFailed')}
          onRetry={() => { void q.refetch(); }} />
      )}
      {error && <p className="text-small text-[var(--color-status-error)]" role="alert" data-testid="bot-reviews-action-error">{error}</p>}

      {g.approve.length > 0 && (
        <Section title={t('ui.BotReviewTable.secApprove')} count={g.approve.length} testid="bot-reviews-group-approve">
          {g.approve.map((r) => <ApproveRow key={`${r.source}:${r.change}`} row={r} t={t} />)}
        </Section>
      )}
      {g.merged.length > 0 && (
        <Section title={t('ui.BotReviewTable.secMerged')} count={g.merged.length} testid="bot-reviews-group-merged">
          {g.merged.map((it) => <MergedRow key={it.f.item ?? `${it.row.change}:${it.f.ref}`} botId={botId} it={it} act={act} busy={busy} made={made} t={t} />)}
        </Section>
      )}
      {g.forYou.length > 0 && (
        <Section title={t('ui.BotReviewTable.secForYou')} count={g.forYou.length} testid="bot-reviews-group-for-you">
          {g.forYou.map((k, i) => <KeptRow key={k.item ?? `${k.row.change}:${i}`} botId={botId} k={k} act={act} busy={busy} t={t} />)}
        </Section>
      )}

      <div className="flex flex-col gap-2" data-testid="bot-reviews-collapsed">
        <Collapsed title={t('ui.BotReviewTable.secFixed')} count={g.fixed.length} testid="bot-reviews-group-fixed">
          {g.fixed.map(({ row, f }) => (
            <div key={f.item ?? `${row.change}:${f.ref}`} className={lineRow}>
              <ChangeLink row={row} />
              <span className="truncate text-[var(--color-text-secondary)]" title={f.title}>{f.title || f.ref}</span>
              <span className={`truncate ${muted} @max-[760px]:hidden`}>
                {(f.replies?.length ?? 0) > 0 ? t('ui.BotReviewTable.fixedReplied') : t('ui.BotReviewTable.fixedNote')}</span>
            </div>
          ))}
        </Collapsed>
        <Collapsed title={t('ui.BotReviewTable.secSilent')} count={g.silent.length} testid="bot-reviews-group-silent">
          {g.silent.map((row) => (
            <div key={`${row.source}:${row.change}`} className={lineRow} data-testid={`bot-reviews-silent-${row.change}`}>
              <ChangeLink row={row} />
              <span className="truncate text-[var(--color-text-secondary)]" title={row.title}>{row.title || row.what || row.change}</span>
              <span className={`truncate ${muted} @max-[760px]:hidden`}>{[row.author, t(`ui.BotReviewTable.status_${row.status}`)].filter(Boolean).join(' · ')}</span>
            </div>
          ))}
        </Collapsed>
        {g.others.length > 0 && (
          <Collapsed title={t('ui.BotReviewTable.secOthers')} count={g.others.length} testid="bot-reviews-group-others">
            {g.others.map((o) => (
              <div key={`${o.row.source}:${o.row.change}`} className={lineRow} data-testid={`bot-reviews-other-${o.row.change}`}>
                <ChangeLink row={o.row} />
                <span className="truncate text-[var(--color-text-secondary)]" title={o.row.title}>{o.row.title || o.row.change}</span>
                <span className={`truncate ${muted}`}>{o.why === 'stale' && o.row.live_at
                  ? t('ui.BotReviewTable.staleSince', { time: shortTime(o.row.live_at) }) : otherWhy(o)}</span>
              </div>
            ))}
          </Collapsed>
        )}
        {keptPart}
        {wakesPart(wakeCount ?? counts.wakes ?? 0)}
      </div>
    </section>
  );
}
