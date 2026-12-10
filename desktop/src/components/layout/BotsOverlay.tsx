/**
 * BotsOverlay — one page per Bot (design docs/design/2026-11-27-bots.md §9): the agents
 * that answer for one outcome. Work-zone card, after ToDo.
 *
 * One level of navigation (design 2026-12-01-bots-entry §5A): the left list. The chosen
 * Bot unfolds its pages there, the others stay one row: 工作 (4, 6, 3: what waits for me
 * first; the default) · 周报 (2) · 设置 (1, 5 and the rarely changed setup). The Inbox
 * Bot's pages are its Inbox lanes (等你回复 · 需要知道 · 没闭环 · 已发 · 趋势, InboxContent's
 * `lane`), after 等你决定 while something waits, then 周报 · 设置; each with its count. The
 * page has no tabs; the overlay header shows where you are (`Bots › Bot › page`,
 * overlayCrumbs). Which page a Need You row's tab means: `resolvePage`.
 * 1. Is it working, or does it need me? — a status line only when it is not simply
 *    working, with an action leading to 设置 (to its goal box when it has no goal);
 *    Pause / Resume is in 设置 whenever it has a policy, a goal and an acceptance.
 * 2. Is it getting there? — its goal in the person's words, the weekly table (each
 *    measure's baseline, last week, this week and the change, green when better and red
 *    when worse, as core/bots/report.rows built it; its line beside the name), and the
 *    week in one sentence. The goal is written and changed in 设置.
 * 3. What did it do lately? — its last wakes that did something (quiet wakes counted).
 * 4. What waits for me? — the decisions it asked for, one row per SOP it proposed
 *    (Accept / Decline; the escalation asking for it is that row) and the reply classes it
 *    proposes to send itself (Approve / Not now, beside the proposal).
 * 5. What may it send itself? — the reply classes, their evidence, which are automatic,
 *    and its automatic replies, each demotable (BotReplyClasses).
 * 6. What is still open? — what you promised and what you wait for (BotOpenLoops).
 * Policy, the watch list, runtime and the SOP are in 设置: they change rarely. The SOP and
 * measure scripts are shown as they are now before Accept, which sends their hashes (a file
 * changed since is refused).
 * "＋ Add a Bot" lists the templates and "build one in chat" (BotTemplatesPane: a fixed request
 * into the chat's input, never sent); a draft's page is its enable form (BotDraftPage), not
 * unfolded (design 2026-12-01-bots-entry §4, §4A.3; closeout §5.5).
 * A collapsed Bot row says, under its name, how many things wait for the person and its
 * headline measure against the baseline or last week (the card's `attention_count` and
 * `headline`, computed by the backend, core/bots/cards; closeout §5.3).
 * 周报 has a week picker: this week, live, or one of the reports the Bot sent (at most 12,
 * `report.history`), shown as it was sent (closeout §5.4); switching reads nothing.
 * Opening a Bot from outside (a Need You row, a draft card, a swarmai:// link: `target`)
 * opens its page; an Inbox item on the Inbox Bot opens in the Inbox (or is said to be no
 * longer waiting, never another one), and an old link with only a thread opens the work
 * page and says it cannot point at one item (closeout §3.1, §5.1).
 * 设置 lists the accepted inputs, each removable after a confirmation (never the last, never
 * the Inbox Bot's Inbox), the inputs bot.yaml names that were never accepted, and the inputs
 * that can be added (again). Under the Bots, the Sources entry opens the channels shared by
 * every Bot (design 2026-12-01-bots-entry §3): the Inbox's channel page, each source with
 * what it feeds and who uses it, then the code-review sources (Code review: GitHub through
 * the gh login, the internal review system's alias and host set there; BotReviewSources).
 * Where the Bot runs is said in 设置, only when that is not simply this
 * machine; a wake shows where a step ran only when it ran elsewhere or fell back here
 * (core/bots/runtime, core/bots/delegate); a home that cannot run the Bot is the status
 * sentence itself (`cant_run` when only for now: the machine is off), and each unmet need
 * is listed under Runtime. Reasons are said from the backend's codes (botsText).
 *
 * The Inbox never waits on the Bots: it is mounted here, once, as soon as it is shown, and
 * renders from its own /inbox/* reads; the Inbox Bot's pages (等你决定, 没闭环, 周报, 设置)
 * are added when the Bots list and its page arrive, and a Bots read that fails is said in
 * the left list, not instead of the Inbox. It stays mounted (hidden) while another page,
 * another Bot or Sources is shown, so a half-written reply is kept.
 *
 * Changes go through the caller-checked Bot routes (services/bots): pause/resume, the
 * goal, the policy, the watch list, accepting the SOP and measure scripts (or a proposed
 * SOP), declining a proposed SOP, adding and removing an input, approving or demoting a
 * reply class. Nothing here writes the ledger: the Bot's executor is its only writer.
 *
 * A review Bot (design 2026-12-08-bots-review §3.9, §3.11, BotsReview): a Bot that reads the
 * code-review input has, as its 工作 page, the changes it reviewed in the last 7 days grouped by
 * what the person should do (BotReviewTable), then the comments kept for the person, and its
 * wakes under a 「Wakes」 disclosure (each wake that reviewed lists its changes under it,
 * ReviewRows); 设置 lists, beside Pause, the comments it published in the person's name
 * (PublishedComments). A reply Bot's page is unchanged.
 *
 * Data: overlayQuery.botsList / botDetail (TanStack Query, local state only), read again
 * every few seconds while a home check runs (`home_checking`).
 *
 * @exports BotsContent, placeLabel, resolvePage, INBOX_BOT
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { AxiosError } from 'axios';
import { overlayQuery, invalidateOverlay } from './overlayQueries';
import type { DispatchPrompt } from './overlayRegistry';
import type { BotsTarget } from '../../contexts/LayoutContext';
import { InboxContent, type InboxLane } from './InboxOverlay';
import { useOverlayCrumbs, type Crumb } from './overlayCrumbs';
import { ChannelSettings, type SourceUse } from '../inbox/ChannelSettings';
import { StatusLine } from '../inbox/parts';
import { BotDraftPage, BotTemplatesPane, SandboxNote } from './BotDrafts';
import { OverlayError, OverlayLoading } from './OverlayState';
import { fmtTs } from './overlayShell';
import { SectionLabel, StatusBadge, Hint, tableHeadClass, type Tone } from '../overlay';
import { parseApiError } from '../../services/api';
import { botsService, isReviewRow, type BotCard, type BotDetail, type BotHeadline, type WakeAction, type WakeRecord,
  type WeeklyRow } from '../../services/bots';
import { BotOpenLoops } from './BotOpenLoops';
import { BotKeptComments } from './BotKeptComments';
import { BotReplyClasses } from './BotReplyClasses';
import { botsLoadError, placeLabel, statusReason, unmetWords, REVIEW_INPUT, type T } from './botsText';
import { BotReviewTable } from './BotReviewTable';
import { PublishedComments, ReviewBarLine, ReviewRows, isReviewBot } from './BotsReview';
import { ReviewSourcesGroup } from './BotReviewSources';

export { placeLabel };

/** Where a wake's steps ran, when any ran elsewhere or fell back here; '' otherwise. */
function wakeWhere(w: WakeRecord, t: T): string {
  const parts: string[] = [];
  if (w.ran_at && w.ran_at !== 'local') parts.push(t('ui.BotsOverlay.wakeRanAt', { place: placeLabel(w.ran_at, t) }));
  for (const r of w.research_at ?? []) {
    if (r.fell_back) parts.push(t('ui.BotsOverlay.researchFellBack', { why: r.why ?? '' }));
    else if (r.ran_at && r.ran_at !== 'local' && r.ran_at !== w.ran_at) {
      parts.push(t('ui.BotsOverlay.researchAt', { place: placeLabel(r.ran_at, t) }));
    }
  }
  return [...new Set(parts)].join(' · ');
}

const muted = 'text-[var(--color-text-muted)]';
const pre = 'font-mono text-small whitespace-pre-wrap rounded-md border border-[var(--color-border)] p-2 max-h-64 overflow-y-auto';
const LAST_WAKES = 8;
/** How often the list and the page are read again while a home check runs. */
const CHECKING_POLL_MS = 3000;

const STATE_TONE: Record<BotCard['status'], Tone> = {
  idle: 'success', paused: 'neutral', failing: 'error', not_started: 'warning', changed: 'error',
  cant_run: 'warning',
};

/** A small line of a measure's values, oldest to newest (no axes: the number beside it
 *  is the reading, the line only its direction). */
function Sparkline({ values, testid }: { values: number[]; testid?: string }) {
  if (values.length < 2) return <span className="w-24" data-testid={testid} />;
  const min = Math.min(...values);
  const span = Math.max(...values) - min || 1;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * 96},${22 - ((v - min) / span) * 20}`).join(' ');
  return (
    <svg width="96" height="24" viewBox="0 0 96 24" aria-hidden="true" data-testid={testid}>
      <polyline points={pts} fill="none" stroke="var(--color-primary)" strokeWidth="1.5" />
    </svg>
  );
}

function fmtValue(v: number): string {
  return Number.isInteger(v) ? String(v) : v.toFixed(2);
}

/** The change cell's colour: better green, worse red, within the grey band muted, a
 *  measure of unknown direction plain. */
const TREND_CLASS: Record<NonNullable<WeeklyRow['trend']> | 'none', string> = {
  better: 'text-[var(--color-status-success)]', worse: 'text-[var(--color-status-error)]',
  same: muted, none: '',
};

/** A measure's value in its unit (the row's ``unit``, from core/bots/report.UNITS); a
 *  measure script's value has no known unit and is shown as it is. */
function fmtMeasure(unit: WeeklyRow['unit'], v: number | null, delta = false): string {
  if (v === null) return '—';
  const sign = delta && v >= 0 ? '+' : '';
  switch (unit) {
    case 'share': return `${sign}${Math.round(v * 100)}%`;
    case 'seconds': return Math.abs(v) < 120 ? `${sign}${Math.round(v)} s` : `${sign}${Math.round(v / 60)} min`;
    default: return `${sign}${fmtValue(v)}`;
  }
}

/** A headline's change in its unit: a share in points (current - compared), else as fmtMeasure. */
function headlineDelta(h: BotHeadline, t: T): string | null {
  if (h.delta === null) return null;
  const d = h.unit === 'share'
    ? t('ui.BotsOverlay.points', { delta: `${h.delta >= 0 ? '+' : ''}${Math.round(h.delta * 100)}` })
    : fmtMeasure(h.unit, h.delta, true);
  return h.compare === 'last_week' ? t('ui.BotsOverlay.headlineVsLastWeek', { delta: d })
    : t('ui.BotsOverlay.headlineVsBaseline', { delta: d });
}

/** A collapsed Bot row's second line: its status and, when it has one, its headline
 *  measure (the name may be cut, never the numbers), coloured by its trend. */
function RowSummary({ bot, t }: { bot: BotCard; t: T }) {
  const h = bot.headline;
  const change = h ? headlineDelta(h, t) : null;
  const label = h ? (h.unit ? t(`ui.BotsOverlay.measure_${h.measure}`, { defaultValue: h.measure }) : h.measure) : '';
  return (
    <span className="flex min-w-0 items-center gap-1.5 text-small" data-testid={`bots-row-summary-${bot.id}`}>
      <StatusBadge tone={STATE_TONE[bot.status] ?? 'neutral'}>{t(`ui.BotsOverlay.state_${bot.status}`)}</StatusBadge>
      {h && (
        <span className="flex min-w-0 items-baseline gap-1" data-testid={`bots-row-headline-${bot.id}`}>
          <span className={`min-w-0 truncate ${muted}`} title={label}>{label}</span>
          <span className="shrink-0 tabular-nums">{fmtMeasure(h.unit, h.current)}</span>
          {change && (
            <span className={`shrink-0 tabular-nums ${TREND_CLASS[h.trend ?? 'none']}`} data-testid={`bots-row-change-${bot.id}`}
              data-trend={h.trend ?? 'none'}>· {change}</span>
          )}
        </span>
      )}
    </span>
  );
}

/** What waits for the person on a collapsed row: a count, beside the name. */
function RowCount({ bot, t }: { bot: BotCard; t: T }) {
  const n = bot.attention_count;
  if (n == null || n <= 0) return null;
  return (
    <span className="shrink-0 rounded-full px-1.5 text-meta font-semibold leading-[18px] tabular-nums"
      data-testid={`bots-row-count-${bot.id}`} title={t('ui.BotsOverlay.rowWaiting', { count: n })}
      style={{ background: 'color-mix(in srgb, var(--color-status-error) 18%, transparent)', color: 'var(--color-status-error)' }}>
      {n}
    </span>
  );
}

/** What the Bot keeps track of that is not an open loop, each closable (closeTracked). */
function TrackedItems({ items, busy, onClose, t }: {
  items: Array<{ item: string; what: string; due: string }>; busy: boolean; onClose: (item: string) => void; t: T;
}) {
  if (!items.length) return null;
  return (
    <section className="flex flex-col gap-2" data-testid="bot-tracked">
      <SectionLabel>{t('ui.BotsOverlay.tracked')}</SectionLabel>
      <ul className="flex flex-col gap-1.5">
        {items.map((i) => (
          <li key={i.item} className="flex items-baseline gap-3 text-body" data-testid={`bot-tracked-${i.item}`}>
            <span className="min-w-0 flex-1 truncate">{i.what}</span>
            {i.due && <span className={`text-small tabular-nums ${muted}`}>{t('ui.BotsOverlay.trackedDue', { date: i.due })}</span>}
            <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-tracked-close-${i.item}`}
              onClick={() => onClose(i.item)}>{t('ui.BotsOverlay.trackedClose')}</button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The open items that are not open loops (what research asked to keep track of). */
const trackedOf = (bot: BotDetail) => bot.summary.open_items.filter((i) => !i.loop);

/** The Inbox Bot's id (backend core/bots/templates.INBOX_BOT): its Work tab is the Inbox. */
export const INBOX_BOT = 'inbox';

/** The left list's Inputs and Add entries: not Bot ids (a Bot id cannot start with ':'). */
const INPUTS = ':inputs';
const ADD = ':add';

/** The Inputs view (design 2026-12-01-bots-entry §3): the Inbox's channel page, each
 *  source with the inputs it feeds and the Bots that accepted them (/bots/inputs), and the
 *  code-review sources a review Bot reads (BotReviewSources, design 2026-12-08-bots-review §4). A
 *  source's own state is the Inbox's; only "used by" comes from the Bots, and when it
 *  cannot be read the channels stay usable and the page says which part is missing. */
function BotInputsPane({ names }: { names: Record<string, string> }) {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.botInputs());
  const [status, setStatus] = useState<string | null>(null);
  const usedBy = useMemo<Record<string, SourceUse>>(() => Object.fromEntries((q.data?.sources ?? []).map((s) => [s.id, {
    serves: s.serves.map((k) => t(`ui.BotsOverlay.input_${k}`, { defaultValue: k })),
    bots: s.bots.map((b) => names[b] ?? b),
  }])), [q.data, names, t]);
  return (
    <div className="relative flex min-h-0 flex-1 flex-col" data-testid="bots-inputs">
      {/* the channels stay usable when "used by" cannot be read; that it is missing is said */}
      {q.isError && (
        <div className="shrink-0 px-8 pt-4">
          <OverlayError testid="bots-inputs-error" message={t('ui.BotsOverlay.usedByUnreadable')}
            onRetry={() => { void q.refetch(); }} />
        </div>
      )}
      <ChannelSettings notify={setStatus} usedBy={usedBy} extra={<ReviewSourcesGroup />} />
      <StatusLine message={status} onDone={() => setStatus(null)} />
    </div>
  );
}

/** A scrolling page panel and its column (the Inbox Bot's lanes fill the pane instead). */
const SCROLL_PANEL = 'flex-1 min-h-0 overflow-y-auto px-6 pt-5 pb-6';
const PANEL_BODY = 'flex flex-col gap-7 max-w-3xl';

/** A Bot's pages, chosen in the left list (design 2026-12-01-bots-entry §5A): the Inbox
 *  Bot's are its lanes (and 等你决定 while something waits), every other Bot's is 工作;
 *  both have 周报 and 设置. */
export type BotPageKey = 'decide' | InboxLane | 'work' | 'report' | 'settings';
/** The Inbox's lanes in the order the left list shows them (趋势 last: not messages to
 *  handle). */
const INBOX_LANES: InboxLane[] = ['reply', 'aware', 'loops', 'sent', 'trend'];
const isLane = (p: BotPageKey): p is InboxLane => (INBOX_LANES as string[]).includes(p);

/** The page *page* means for this Bot: 'work' (a Need You row, or a Bot's default) is
 *  等你决定 on the Inbox Bot while something waits, else 等你回复; a lane on another Bot
 *  is its 工作; 等你决定 with nothing waiting is 等你回复. A changed Bot with no page
 *  chosen opens on 设置; a page the person chose is kept. */
export function resolvePage(page: BotPageKey | undefined, isInbox: boolean, waiting: number,
                            status?: BotCard['status']): BotPageKey {
  const p = page ?? (status === 'changed' ? 'settings' : 'work');
  if (!isInbox) return isLane(p) || p === 'decide' ? 'work' : p;
  if (p === 'work' || p === 'decide') return waiting > 0 ? 'decide' : 'reply';
  return p;
}

const splitNames = (text: string) => text.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);

/** A wake in one line: how many changes it reviewed (a review Bot's rows), then what its
 *  actions came to; a failed wake, or one that did nothing, says its reason. */
function wakeSummary(w: WakeRecord, t: T): string {
  const all = w.actions ?? [];
  const reviewed = all.filter(isReviewRow).length;
  const acts = all.filter((a): a is WakeAction => !isReviewRow(a));
  if (w.outcome === 'failed') return w.reason ?? '';
  if (!acts.length && !reviewed) return w.reason ?? '';
  const n = (v: string) => acts.filter((a) => a.verdict === v).length;
  return [reviewed && t('ui.BotsReview.reviewed', { count: reviewed }),
          n('allow') && t('ui.BotsOverlay.actionsDone', { count: n('allow') }),
          n('hold') && t('ui.BotsOverlay.actionsHeld', { count: n('hold') }),
          n('refuse') && t('ui.BotsOverlay.actionsRefused', { count: n('refuse') })]
    .filter(Boolean).join(' · ');
}

/** The open escalations that are not an SOP proposal's (a proposal's escalation is that
 *  proposal's one row). */
const asksOf = (bot: BotDetail) => {
  const proposals = new Set(bot.proposals.map((p) => p.id));
  return bot.summary.open_escalations.filter((e) => !e.proposal || !proposals.has(e.proposal));
};
/** What waits for the person on a Bot: its decisions and proposed SOPs, each once. */
const waitingOf = (bot: BotDetail) => asksOf(bot).length + bot.proposals.length;
const loopsOf = (bot: BotDetail) => (bot.open_loops?.promised.length ?? 0) + (bot.open_loops?.waiting.length ?? 0);

function errorText(e: unknown): string {
  const axiosLike = (e as { isAxiosError?: boolean })?.isAxiosError;
  return axiosLike ? parseApiError(e as AxiosError).message : String((e as Error)?.message ?? e);
}

function BotPage({ bot, page, onPage }: {
  bot: BotDetail;
  /** the page chosen in the left list, already resolved (resolvePage) */
  page: BotPageKey; onPage: (p: BotPageKey) => void;
}) {
  const isInbox = bot.id === INBOX_BOT;
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // the Inbox Bot's lanes are drawn below this page (BotsContent): here only its status
  const lanePage = isInbox && isLane(page);
  const tab = lanePage ? 'lane' : page;
  const [goal, setGoal] = useState('');
  const [policyText, setPolicyText] = useState('');
  const [people, setPeople] = useState('');
  const [projects, setProjects] = useState('');
  // the input whose Remove waits for the person's confirmation
  const [removing, setRemoving] = useState<string | null>(null);
  // the status line's "write the goal" lands on the goal box: focused once 设置 shows
  const goalRef = useRef<HTMLTextAreaElement | null>(null);
  const [goalFocus, setGoalFocus] = useState(0);
  useEffect(() => {
    if (!goalFocus || tab !== 'settings' || !goalRef.current) return;
    goalRef.current.focus();
    goalRef.current.scrollIntoView?.({ block: 'center' });
  }, [goalFocus, tab]);
  // reset the editors only when the stored values change (a refetch builds new objects
  // with the same content, which must not wipe what the person is typing)
  // the approved reply classes are not edited here (approve / demote, BotReplyClasses):
  // left out of the editor, and the backend keeps them when a saved policy has none
  const storedPolicy = bot.policy
    ? JSON.stringify(Object.fromEntries(Object.entries(bot.policy).filter(([k]) => k !== 'auto_classes')), null, 2)
    : '';
  const storedPeople = (bot.watch?.people ?? []).join(', ');
  const storedProjects = (bot.watch?.projects ?? []).join(', ');
  useEffect(() => {
    setGoal(bot.goal?.said ?? '');
    setPolicyText(storedPolicy);
    setPeople(storedPeople);
    setProjects(storedProjects);
    setError(null);
    setRemoving(null);
  }, [bot.id, bot.goal?.said, storedPolicy, storedPeople, storedProjects]);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await invalidateOverlay(qc, 'bots');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  // what the last policy save came to, said next to its button: the page's error line is
  // at the top, out of sight while the person edits the policy far below it
  const [policyNote, setPolicyNote] = useState<{ saved: true } | { error: string } | null>(null);
  const savePolicy = () => run(async () => {
    setPolicyNote(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(policyText);
    } catch {
      setPolicyNote({ error: t('ui.BotsOverlay.policyNotJson') });
      throw new Error(t('ui.BotsOverlay.policyNotJson'));
    }
    try {
      await botsService.setPolicy(bot.id, parsed);
    } catch (e) {
      setPolicyNote({ error: t('ui.BotsOverlay.policyNotSaved', { reason: errorText(e) }) });
      throw e;
    }
    setPolicyNote({ saved: true });
  });

  // a failing Bot waits for a resume, like a paused one
  const resumable = bot.paused || bot.status === 'failing';
  // Pause / Resume whenever the Bot could run: a policy, a goal and an acceptance (a
  // machine that is off, or a home that cannot run it, does not take it away)
  const canPause = !!bot.policy && !!bot.goal && !!bot.accepted.at && !bot.draft;
  const verdict = bot.status === 'idle'
    ? (bot.last_wake_at ? t('ui.BotsOverlay.workingSince', { time: fmtTs(bot.last_wake_at) }) : t('ui.BotsOverlay.workingNoWake'))
    : statusReason(bot, t);
  const noGoal = bot.status_code === 'no_goal' || (!bot.goal && bot.status === 'not_started' && !bot.status_code);
  // a Bot that reads the code-review input: its Work page is the reviewed-changes table
  const reviewsChanges = (bot.accepted.inputs ?? bot.definition.inputs).includes(REVIEW_INPUT);
  const wakes = bot.summary.last_wakes;
  const busyWakes = wakes.filter((w) => w.outcome !== 'quiet').slice(0, LAST_WAKES);
  const quiet = wakes.filter((w) => w.outcome === 'quiet').length;
  const asks = asksOf(bot);
  // what waits for the person: first on the work page (the Inbox Bot: its 等你决定 page)
  const waitingCount = waitingOf(bot);
  const report = bot.report;
  // the week shown: null for this week (live), else a sent report's week (report.history)
  const [week, setWeek] = useState<string | null>(null);
  const history = report?.history ?? [];
  const sent = week ? history.find((h) => h.week === week) ?? null : null;
  // the weekly table as the backend built it (the definition's measures first, then every
  // other measure the ledger records), or as it was sent; the page computes nothing
  const rows = sent ? sent.rows : report?.rows ?? [];
  const runsAt = bot.home?.accepted ? bot.home.runs_at : null;
  const showRunsAt = !!runsAt && (runsAt !== 'local' || bot.runtime !== 'local');
  const delegated = Object.entries(bot.delegate ?? {});
  const current = bot.current;
  const shownScripts = Object.fromEntries((current?.scripts ?? []).map((s) => [s.measure, s.sha ?? '']));
  // a script that cannot be read cannot be accepted (shown nor hashed): Accept waits
  const scriptsReadable = !!current && current.scripts.every((s) => !!s.sha);
  const escalationOf = (proposal: string) => bot.summary.open_escalations.find((e) => e.proposal === proposal);

  const wakesSection = (
    <section className="flex flex-col gap-2" data-testid="bot-wakes">
      <SectionLabel right={quiet ? t('ui.BotsOverlay.quietCount', { count: quiet }) : undefined}>{t('ui.BotsOverlay.lastWakes')}</SectionLabel>
      {busyWakes.length === 0 ? <Hint>{t('ui.BotsOverlay.noWakes')}</Hint> : (
        <ul className="flex flex-col gap-1.5">
          {busyWakes.map((w) => {
            const where = wakeWhere(w, t);
            const line = (
              <>
                <span className={`text-small tabular-nums w-32 shrink-0 ${muted}`}>{fmtTs(w.at)}</span>
                <StatusBadge tone={w.outcome === 'failed' ? 'error' : 'neutral'}>{t(`ui.BotsOverlay.outcome_${w.outcome}`)}</StatusBadge>
                <span className="min-w-0 truncate">{wakeSummary(w, t)}</span>
                {where && <span className={`text-small min-w-0 truncate ${muted}`} data-testid={`bot-wake-where-${w.wake}`}>{where}</span>}
              </>
            );
            const reviews = (w.actions ?? []).filter(isReviewRow);
            // a wake that reviewed: its line, then one row per change it reviewed
            if (reviews.length) {
              return (
                <li key={w.wake} className="flex flex-col gap-1" data-testid={`bot-wake-${w.wake}`}>
                  <div className="flex items-baseline gap-3 text-body">{line}</div>
                  <ReviewRows wake={w.wake} rows={reviews} t={t} />
                </li>
              );
            }
            return (
              <li key={w.wake} className="flex items-baseline gap-3 text-body" data-testid={`bot-wake-${w.wake}`}>{line}</li>
            );
          })}
        </ul>
      )}
    </section>
  );
  const openLoops = (
    <BotOpenLoops loops={bot.open_loops} busy={busy}
      onClose={(item) => { void run(() => botsService.closeLoop(bot.id, item)); }} />
  );
  const waitingSection = (
    <section className="flex flex-col gap-2" data-testid="bot-waiting">
      <SectionLabel>{t('ui.BotsOverlay.waiting')}</SectionLabel>
      {asks.map((e) => (
        <div key={e.escalation} className="flex items-baseline gap-3 text-body" data-testid={`bot-escalation-${e.escalation}`}>
          <span className="flex-1">{e.summary}<span className={`text-small ml-2 ${muted}`}>{fmtTs(e.at)}</span></span>
          {e.auto_class ? (
            <>
              <button type="button" className="btn-sm btn-primary" disabled={busy} data-testid={`bot-class-approve-${e.escalation}`}
                onClick={() => run(() => botsService.approveClass(bot.id, e.escalation))}>{t('ui.BotReplyClasses.approve')}</button>
              <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-class-dismiss-${e.escalation}`}
                onClick={() => run(() => botsService.closeEscalation(bot.id, e.escalation, 'dismissed'))}>{t('ui.BotReplyClasses.notNow')}</button>
            </>
          ) : (
            <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-escalation-done-${e.escalation}`}
              onClick={() => run(() => botsService.closeEscalation(bot.id, e.escalation))}>{t('ui.BotsOverlay.escalationDone')}</button>
          )}
        </div>
      ))}
      {bot.proposals.map((p) => {
        const asked = escalationOf(p.id);
        return (
          <div key={p.id} className="flex flex-col gap-2" data-testid={`bot-proposal-${p.id}`}>
            <span className="text-body">
              {t('ui.BotsOverlay.sopProposal', { time: fmtTs(p.at) })}
              {asked?.summary && <span className={`text-small ml-2 ${muted}`}>{asked.summary}</span>}
            </span>
            {/* the whole text the Bot proposes: what is accepted is what is shown */}
            <pre className={pre}>{p.text}</pre>
            <div className="flex items-center gap-2">
              <button type="button" className="btn-sm btn-primary" disabled={busy || !scriptsReadable}
                data-testid={`bot-accept-proposal-${p.id}`} title={scriptsReadable ? undefined : t('ui.BotsOverlay.sopUnreadable')}
                onClick={() => run(() => botsService.accept(bot.id, { proposal: { id: p.id, sha: p.sha }, scripts: shownScripts }))}>
                {t('ui.BotsOverlay.acceptProposal')}</button>
              <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-decline-proposal-${p.id}`}
                onClick={() => run(() => botsService.declineProposal(bot.id, p.id))}>{t('ui.BotsOverlay.declineProposal')}</button>
            </div>
          </div>
        );
      })}
    </section>
  );
  // what a wake reads: the accepted inputs (the page's answer), not what bot.yaml names
  const inputsHere = bot.accepted.inputs ?? bot.definition.inputs;
  // named in bot.yaml (a session can write it) but never accepted: a wake does not read them
  const notAccepted = bot.definition.inputs.filter((k) => !inputsHere.includes(k));
  const offers = bot.offers ?? [];
  const inputName = (k: string) => t(`ui.BotsOverlay.input_${k}`, { defaultValue: k });
  const changedKinds = bot.records_changed ?? [];
  const goalChanged = goal.trim() !== (bot.goal?.said ?? '').trim();
  const homeReasons = unmetWords(bot.home?.unmet, bot.home?.reasons, bot.home?.home ?? bot.runtime, t);

  return (
    <div className={lanePage ? 'shrink-0 flex flex-col' : 'flex-1 min-h-0 flex flex-col'}
      data-testid={`bot-page-${bot.id}`} data-page={page}>
      {/* the status, only when the Bot is not simply working (the left list says that) */}
      {bot.status !== 'idle' && (
        <div className="shrink-0 flex items-center gap-2 border-b border-[var(--color-border)] px-6 py-2 text-body" data-testid="bot-status"
          style={{ background: `color-mix(in srgb, var(${STATE_TONE[bot.status] === 'neutral' ? '--color-text' : `--color-status-${STATE_TONE[bot.status]}`}) 8%, transparent)` }}>
          <StatusBadge tone={STATE_TONE[bot.status]} testid="bot-status-badge">{t(`ui.BotsOverlay.state_${bot.status}`)}</StatusBadge>
          <span className="min-w-0 truncate">{verdict}</span>
          {(page !== 'settings' || noGoal) && (
            <button type="button" className="btn-sm btn-ghost ml-auto shrink-0" data-testid="bot-status-settings"
              onClick={() => { onPage('settings'); if (noGoal) setGoalFocus((n) => n + 1); }}>
              {noGoal ? t('ui.BotsOverlay.goWriteGoal') : t('ui.BotsOverlay.goSettings')}</button>
          )}
        </div>
      )}
      {error && <div className="shrink-0 px-6 pt-2 text-small text-[var(--color-status-error)]" role="alert" data-testid="bot-error">{error}</div>}

      {tab === 'report' && (
      <div className={SCROLL_PANEL} data-testid="bot-panel-report">
      <div className={PANEL_BODY}>
      <section className="flex flex-col gap-2" data-testid="bot-goal">
        <SectionLabel>{t('ui.BotsOverlay.goal')}</SectionLabel>
        {bot.goal ? (
          <p className="text-body border-l-2 border-[var(--color-primary)] pl-3">{bot.goal.said}</p>
        ) : <Hint>{t('ui.BotsOverlay.noGoal')}</Hint>}
        {/* written and changed in 设置 (the mockup's place for it) */}
        <button type="button" className="btn-sm btn-ghost self-start" data-testid="bot-goal-edit"
          onClick={() => { onPage('settings'); setGoalFocus((n) => n + 1); }}>
          {bot.goal ? t('ui.BotsOverlay.changeGoalInSettings') : t('ui.BotsOverlay.goWriteGoal')}</button>
        <p className={`text-small ${muted}`}>{t('ui.BotsOverlay.keeps', { keeps: bot.keeps })}</p>
      </section>

      <section className="flex flex-col gap-2" data-testid="bot-measures">
        <SectionLabel right={history.length > 0 ? (
          <select className="rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] px-2 py-0.5 text-small"
            aria-label={t('ui.BotsOverlay.reportWeekPicker')} data-testid="bot-report-week"
            value={week ?? ''} onChange={(e) => setWeek(e.target.value || null)}>
            <option value="">{t('ui.BotsOverlay.reportThisWeek')}</option>
            {history.map((h) => (
              <option key={h.week} value={h.week}>{t('ui.BotsOverlay.reportPastWeek', { week: h.week, time: fmtTs(h.until) })}</option>
            ))}
          </select>
        ) : undefined}>{t('ui.BotsOverlay.measures')}</SectionLabel>
        {sent && (
          <p className={`text-small ${muted}`} data-testid="bot-report-sent">
            {t('ui.BotsOverlay.reportSentAt', { time: fmtTs(sent.until), since: fmtTs(sent.since), until: fmtTs(sent.until) })}</p>
        )}
        {rows.length === 0 ? <Hint>{t('ui.BotsOverlay.noMeasures')}</Hint> : (
          <table className="w-full text-body" data-testid="bot-weekly-table">
            <thead>
              <tr>
                {(['measure', 'baseline', 'lastWeek', 'thisWeek', 'change'] as const).map((h) => (
                  <th key={h} className={`${tableHeadClass} py-1.5 pr-4`}>{t(`ui.BotsOverlay.col_${h}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const m = r.measure;
                const change = fmtMeasure(r.unit, r.delta, true);
                return (
                  <tr key={m} data-testid={`bot-measure-${m}`}>
                    <td className="py-1.5 pr-4">
                      <span className="flex items-center gap-3">
                        <span className={`${r.unit ? 'text-small' : 'font-mono text-small'} w-56 truncate`} title={m}>
                          {r.unit ? t(`ui.BotsOverlay.measure_${m}`) : m}
                        </span>
                        {!sent && <Sparkline values={(bot.summary.measures[m] ?? []).map((p) => p.value)} testid={`bot-measure-line-${m}`} />}
                      </span>
                    </td>
                    <td className={`py-1.5 pr-4 tabular-nums ${r.baseline === null ? muted : ''}`}>
                      {r.baseline === null ? t('ui.BotsOverlay.noBaseline') : fmtMeasure(r.unit, r.baseline)}
                    </td>
                    <td className="py-1.5 pr-4 tabular-nums">{fmtMeasure(r.unit, r.last_week)}</td>
                    <td className="py-1.5 pr-4 tabular-nums font-semibold">{fmtMeasure(r.unit, r.this_week)}</td>
                    <td className={`py-1.5 tabular-nums ${TREND_CLASS[r.trend ?? 'none']}`} data-testid={`bot-measure-change-${m}`}>
                      {r.delta !== null && r.compare === 'last_week' ? t('ui.BotsOverlay.vsLastWeek', { delta: change }) : change}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        {report && !sent && (
          <p className={`text-small ${muted}`} data-testid="bot-report">
            {t('ui.BotsOverlay.reportWeek', {
              wakes: report.wakes.quiet + report.wakes.done + report.wakes.failed,
              drafts: report.drafts, messages: report.messages, digests: report.digests,
            })}
            {report.wakes.failed > 0 && ` ${t('ui.BotsOverlay.reportFailed', { count: report.wakes.failed })}`}
          </p>
        )}
        {/* a review Bot's reviews, on their own line (backend report.reviews) */}
        {report && !sent && report.reviews && (isReviewBot(bot) || report.reviews.reviewed > 0) && (
          <p className={`text-small ${muted}`} data-testid="bot-report-reviews">
            {t('ui.BotsOverlay.reportReviews', report.reviews)}
          </p>
        )}
      </section>
      </div>
      </div>
      )}

      {tab === 'decide' && (
        <div className={SCROLL_PANEL} data-testid="bot-panel-decide">
          <div className={PANEL_BODY}>{waitingSection}</div>
        </div>
      )}

      {!isInbox && tab === 'work' && reviewsChanges && (
        // a review Bot: the changes it reviewed, by what the person should do (BotReviewTable);
        // its wakes stay one click away, for failures and diagnostics
        <div className={SCROLL_PANEL} data-testid="bot-panel-work">
          <div className={PANEL_BODY}>
            {waitingCount > 0 && waitingSection}
            <BotReviewTable botId={bot.id} lastWake={bot.last_wake_at} />
            <TrackedItems items={trackedOf(bot)} busy={busy} t={t}
              onClose={(item) => { void run(() => botsService.closeTracked(bot.id, item)); }} />
            {bot.review_scope !== undefined && <BotKeptComments botId={bot.id} />}
            <details data-testid="bot-wakes-disclosure">
              <summary className={`cursor-pointer text-small ${muted}`}>{t('ui.BotReviewTable.wakes')}</summary>
              <div className="flex flex-col gap-4 pt-3">
                {bot.review && <ReviewBarLine bar={bot.review} t={t} />}
                {wakesSection}
              </div>
            </details>
          </div>
        </div>
      )}
      {!isInbox && tab === 'work' && !reviewsChanges && (
        <div className={SCROLL_PANEL} data-testid="bot-panel-work">
          <div className={PANEL_BODY}>
            {waitingCount > 0 && waitingSection}
            {openLoops}
            <TrackedItems items={trackedOf(bot)} busy={busy} t={t}
              onClose={(item) => { void run(() => botsService.closeTracked(bot.id, item)); }} />
            {/* a review Bot's bar, as bot.yaml sets it (enforced by SwarmAI) */}
            {bot.review && <ReviewBarLine bar={bot.review} t={t} />}
            {/* a review Bot's comments its policy kept for the person (none: nothing shown) */}
            {bot.review_scope !== undefined && <BotKeptComments botId={bot.id} />}
            {wakesSection}
          </div>
        </div>
      )}

      {tab === 'settings' && (
        <div className={SCROLL_PANEL} data-testid="bot-panel-settings">
          <div className={PANEL_BODY}>
          {/* the goal first: a Bot without one never wakes (design §2.2, the mockup's 设置) */}
          <section className="flex flex-col gap-2" data-testid="bot-settings-goal">
            <SectionLabel>{t('ui.BotsOverlay.goal')}</SectionLabel>
            {bot.goal ? (
              <p className="text-body border-l-2 border-[var(--color-primary)] pl-3" data-testid="bot-goal-current">{bot.goal.said}</p>
            ) : <Hint testid="bot-goal-none">{t('ui.BotsOverlay.noGoal')}</Hint>}
            <textarea ref={goalRef} className="rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] p-2 text-body" rows={2}
              value={goal} onChange={(e) => setGoal(e.target.value)} aria-label={t('ui.BotsOverlay.goal')} data-testid="bot-goal-input" />
            <button type="button" className="btn-sm btn-primary self-start" disabled={busy || !goal.trim() || !goalChanged}
              data-testid="bot-goal-save" onClick={() => run(() => botsService.setGoal(bot.id, goal))}>
              {bot.goal ? t('ui.BotsOverlay.changeGoal') : t('ui.BotsOverlay.saveGoal')}</button>
          </section>
          {canPause && (
            // pause / resume: here since the status line shows only when something is off
            <div className="flex items-center gap-3" data-testid="bot-pause">
              <span className="text-body flex-1">{verdict}</span>
              <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid="bot-pause-toggle"
                onClick={() => run(() => botsService.setPaused(bot.id, !resumable))}>
                {resumable ? t('ui.BotsOverlay.resume') : t('ui.BotsOverlay.pause')}
              </button>
            </div>
          )}
          {/* what it published in the person's name, beside Pause: what stops it */}
          {isReviewBot(bot) && <PublishedComments bot={bot} t={t} />}
          {bot.status === 'changed' && (
            <section className="flex flex-col gap-2 rounded-lg p-3" data-testid="bot-records-changed"
              style={{ background: 'color-mix(in srgb, var(--color-status-error) 8%, transparent)' }}>
              <SectionLabel>{t('ui.BotsOverlay.recordsChanged')}</SectionLabel>
              <p className="text-body">{statusReason(bot, t)}</p>
              <p className={`text-small ${muted}`}>{t('ui.BotsOverlay.recordsChangedHint')}</p>
              {/* what a confirm would keep, shown whole where it is not elsewhere on the page */}
              {changedKinds.includes('goal') && (
                <div className="flex flex-col gap-2" data-testid="bot-changed-goal">
                  <span className="text-small font-semibold">{t('ui.BotsOverlay.goal')}</span>
                  <p className="text-body border-l-2 border-[var(--color-primary)] pl-3">{bot.goal?.said ?? '—'}</p>
                  <textarea className="rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] p-2 text-body" rows={2}
                    value={goal} onChange={(e) => setGoal(e.target.value)} aria-label={t('ui.BotsOverlay.goal')} data-testid="bot-changed-goal-input" />
                  <button type="button" className="btn-sm btn-ghost self-start" disabled={busy || !goal.trim()} data-testid="bot-changed-goal-save"
                    onClick={() => run(() => botsService.setGoal(bot.id, goal))}>{t('ui.BotsOverlay.saveGoal')}</button>
                </div>
              )}
              {changedKinds.includes('accepted') && (
                <div className="flex flex-col gap-1" data-testid="bot-changed-accepted">
                  <span className="text-small font-semibold">{t('ui.BotsOverlay.sop')}</span>
                  <pre className={pre}>{bot.accepted_sop ?? '—'}</pre>
                  <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.changedScripts', {
                    scripts: Object.keys(bot.accepted.scripts).join(', ') || '—',
                    inputs: (bot.accepted.inputs ?? []).map(inputName).join(', ') || '—',
                  })}</span>
                </div>
              )}
              {changedKinds.includes('definition') && (
                <div className="flex flex-col gap-1" data-testid="bot-changed-definition">
                  <span className="text-small font-semibold">{t('ui.BotsOverlay.changedDefinition')}</span>
                  <pre className={pre}>{bot.definition_text ?? '—'}</pre>
                </div>
              )}
              <button type="button" className="btn-sm btn-primary self-start" disabled={busy} data-testid="bot-records-confirm"
                onClick={() => run(() => botsService.confirmRecords(bot.id))}>{t('ui.BotsOverlay.confirmRecords')}</button>
            </section>
          )}
          <BotReplyClasses classes={bot.reply_classes} sends={bot.auto_sends} busy={busy}
            onDemote={(classId, why, send) => { void run(() => botsService.demoteClass(bot.id, classId, why, send)); }} />
          {/* a Bot with its own work area (the Inbox) shows what it did here, by its runtime */}
          {isInbox && wakesSection}
          <div className="flex flex-col gap-1" data-testid="bot-runtime">
            <SectionLabel>{t('ui.BotsOverlay.runtime')}</SectionLabel>
            <span className="font-mono text-small">{bot.runtime || '—'}</span>
            {showRunsAt && (
              <span className={`text-small ${muted}`} data-testid="bot-runs-at">{t('ui.BotsOverlay.runsAt', { place: placeLabel(runsAt, t) })}</span>
            )}
            {homeReasons.map((r) => (
              <span key={r} className="text-small text-[var(--color-status-error)]" data-testid="bot-unmet-need">{r}</span>
            ))}
            {delegated.map(([step, places]) => (
              <span key={step} className={`text-small ${muted}`} data-testid={`bot-delegate-${step}`}>
                {t(`ui.BotsOverlay.delegate_${step}`, { places: places.map((pl) => placeLabel(pl, t)).join(', ') })}
              </span>
            ))}
            {/* the inputs the person accepted, each one taken away here after a confirmation
                (never the last: that is Pause; never the Inbox Bot's Inbox: that Bot is the
                Inbox); their channels are on the Sources page */}
            <ul className="flex flex-col gap-1" data-testid="bot-inputs">
              {inputsHere.map((k) => (
                <li key={k} className="flex flex-wrap items-center gap-3 text-small" data-testid={`bot-input-${k}`}>
                  <span className="min-w-0 flex-1">{inputName(k)}</span>
                  {removing === k ? (
                    <span className="flex items-center gap-2" data-testid={`bot-input-remove-ask-${k}`}>
                      <span>{t('ui.BotsOverlay.removeInputAsk', { input: inputName(k) })}</span>
                      <button type="button" className="btn-sm btn-danger" disabled={busy} data-testid={`bot-input-remove-confirm-${k}`}
                        onClick={() => { setRemoving(null); void run(() => botsService.removeInput(bot.id, k)); }}>
                        {t('ui.BotsOverlay.removeInput')}</button>
                      <button type="button" className="btn-sm btn-ghost" data-testid={`bot-input-remove-cancel-${k}`}
                        onClick={() => setRemoving(null)}>{t('ui.BotsOverlay.cancel')}</button>
                    </span>
                  ) : !(isInbox && k === 'inbox') && (
                    <button type="button" className="btn-sm btn-ghost" disabled={busy || inputsHere.length < 2}
                      title={inputsHere.length < 2 ? t('ui.BotsOverlay.lastInput') : undefined}
                      data-testid={`bot-input-remove-${k}`}
                      onClick={() => setRemoving(k)}>{t('ui.BotsOverlay.removeInput')}</button>
                  )}
                </li>
              ))}
              {notAccepted.map((k) => (
                <li key={k} className="flex flex-wrap items-center gap-3 text-small" data-testid={`bot-input-unaccepted-${k}`}>
                  <span className={`min-w-0 flex-1 ${muted}`}>{t('ui.BotsOverlay.inputNotAccepted', { input: inputName(k) })}</span>
                  {offers.includes(k) && (
                    <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-add-${k}`}
                      onClick={() => run(() => botsService.addInput(bot.id, k))}>{t('ui.BotsOverlay.addInput', { input: inputName(k) })}</button>
                  )}
                </li>
              ))}
            </ul>
            {offers.filter((k) => !notAccepted.includes(k)).map((k) => (
              <div key={k} className="flex flex-col gap-1" data-testid={`bot-offer-${k}`}>
                <span className={`text-small ${muted}`}>{t(`ui.BotsOverlay.addHint_${k}`, { defaultValue: '' })}</span>
                <button type="button" className="btn-sm btn-ghost self-start" disabled={busy} data-testid={`bot-add-${k}`}
                  onClick={() => run(() => botsService.addInput(bot.id, k))}>{t('ui.BotsOverlay.addInput', { input: inputName(k) })}</button>
              </div>
            ))}
            <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.triggers', {
              triggers: bot.definition.triggers.map((x) => (x.kind === 'timer' ? x.value : `${x.value} ↯`)).join(', '),
            })}</span>
            {bot.definition.problems.map((p) => <span key={p} className="text-small text-[var(--color-status-error)]">{p}</span>)}
          </div>
          <div className="flex flex-col gap-1" data-testid="bot-policy">
            <SectionLabel>{t('ui.BotsOverlay.policy')}</SectionLabel>
            {bot.policy ? (
              <table className="text-small">
                <tbody>
                  {Object.entries(bot.policy.act).map(([a, mode]) => (
                    <tr key={a}><td className="font-mono pr-4">{a}</td><td>{t(`ui.BotsOverlay.mode_${mode}`)}</td></tr>
                  ))}
                </tbody>
              </table>
            ) : <Hint>{t('ui.BotsOverlay.noPolicy')}</Hint>}
            <textarea className="rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] p-2 font-mono text-small" rows={8}
              value={policyText} onChange={(e) => setPolicyText(e.target.value)} aria-label={t('ui.BotsOverlay.policy')} data-testid="bot-policy-input" />
            <button type="button" className="btn-sm btn-ghost self-start" disabled={busy || !policyText.trim()} data-testid="bot-policy-save"
              onClick={() => { void savePolicy(); }}>{t('ui.BotsOverlay.savePolicy')}</button>
            {policyNote && ('error' in policyNote
              ? <span className="text-small text-[var(--color-status-error)]" data-testid="bot-policy-note">{policyNote.error}</span>
              : <span className={`text-small ${muted}`} data-testid="bot-policy-note">{t('ui.BotsOverlay.policySaved')}</span>)}
          </div>
          <div className="flex flex-col gap-1" data-testid="bot-watch">
            <SectionLabel>{t('ui.BotsOverlay.watch')}</SectionLabel>
            <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.watchHint')}</span>
            <input className="rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] p-2 text-small"
              value={people} onChange={(e) => setPeople(e.target.value)} aria-label={t('ui.BotsOverlay.watchPeople')}
              placeholder={t('ui.BotsOverlay.watchPeople')} data-testid="bot-watch-people" />
            <input className="rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] p-2 text-small"
              value={projects} onChange={(e) => setProjects(e.target.value)} aria-label={t('ui.BotsOverlay.watchProjects')}
              placeholder={t('ui.BotsOverlay.watchProjects')} data-testid="bot-watch-projects" />
            <button type="button" className="btn-sm btn-ghost self-start" disabled={busy} data-testid="bot-watch-save"
              onClick={() => run(() => botsService.setWatch(bot.id, { people: splitNames(people), projects: splitNames(projects) }))}>
              {t('ui.BotsOverlay.saveWatch')}</button>
          </div>
          <div className="flex flex-col gap-2" data-testid="bot-accepted">
            <SectionLabel>{t('ui.BotsOverlay.sop')}</SectionLabel>
            <span className={`text-small ${muted}`}>{bot.accepted.at ? t('ui.BotsOverlay.acceptedAt', { time: fmtTs(bot.accepted.at) }) : t('ui.BotsOverlay.notAccepted')}</span>
            {/* what Accept accepts, as it is on disk now: the SOP and every measure script */}
            {current && current.sop.sha && current.sop.sha !== bot.accepted.sop_sha && bot.accepted.sop_sha && (
              <span className="text-small text-[var(--color-status-warning)]" data-testid="bot-sop-differs">{t('ui.BotsOverlay.sopDiffers')}</span>
            )}
            {current && (
              <pre className={pre} data-testid="bot-current-sop">{current.sop.text ?? t('ui.BotsOverlay.sopUnreadable')}</pre>
            )}
            {(current?.scripts ?? []).map((s) => (
              <div key={s.measure} className="flex flex-col gap-1">
                <span className="font-mono text-small">{s.measure}</span>
                <pre className={pre} data-testid={`bot-current-script-${s.measure}`}>{s.code ?? t('ui.BotsOverlay.sopUnreadable')}</pre>
              </div>
            ))}
            {(current?.scripts ?? []).length > 0 && <SandboxNote sandbox={bot.measure_sandbox} t={t} />}
            {current?.method && (
              <div className="flex flex-col gap-1">
                <span className="font-mono text-small">{t('ui.BotDrafts.method', { name: current.method.name })}</span>
                <pre className={pre} data-testid="bot-current-method">{current.method.text ?? current.method.why ?? t('ui.BotsOverlay.sopUnreadable')}</pre>
              </div>
            )}
            <button type="button" className="btn-sm btn-ghost self-start" data-testid="bot-accept"
              disabled={busy || !current?.sop.sha || !scriptsReadable}
              onClick={() => run(() => botsService.accept(bot.id, { sop_sha: current?.sop.sha ?? '', scripts: shownScripts,
                ...(current?.method?.sha ? { method_sha: current.method.sha } : {}) }))}>
              {t('ui.BotsOverlay.accept')}</button>
          </div>
          </div>
        </div>
      )}
    </div>
  );
}

interface BotsContentProps {
  close: () => void;
  /** Puts a prompt into the chat's input (an Inbox item's "拿到聊天里", the Add page's
   *  "build one in chat"); absent when no chat can take one. */
  onDispatch?: DispatchPrompt;
  /** Open on this Bot, page and item (a Need You row, a draft card, a swarmai:// link); a
   *  Bot not in the list is looked for again, then said not found. Each new target object
   *  is opened, also while Bots is open. */
  target?: BotsTarget;
}

/** One page of the open Bot in the left list, with its count (an alert count: something
 *  waits on the person). */
function NavPage({ label, count, alert, on, onClick, testid }: {
  label: string; count?: number; alert?: boolean; on: boolean; onClick: () => void; testid: string;
}) {
  return (
    <button type="button" onClick={onClick} aria-current={on ? 'page' : undefined} data-testid={testid}
      className={`w-full flex items-center justify-between gap-2 rounded-md px-2.5 py-1 text-body text-left transition-colors ${on
        ? 'font-semibold text-[var(--color-primary)]'
        : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[color-mix(in_srgb,var(--color-text)_6%,transparent)]'}`}
      style={on ? { background: 'color-mix(in srgb, var(--color-primary) 14%, transparent)' } : undefined}>
      <span className="truncate">{label}</span>
      {count != null && count > 0 && (
        <span className="rounded-full px-1.5 text-meta font-semibold leading-[18px] tabular-nums" data-testid={`${testid}-count`}
          style={alert
            ? { background: 'color-mix(in srgb, var(--color-status-error) 18%, transparent)', color: 'var(--color-status-error)' }
            : { background: 'color-mix(in srgb, var(--color-text) 10%, transparent)' }}>
          {count}
        </span>
      )}
    </button>
  );
}

const checkingPoll = (checking: boolean) => (checking ? CHECKING_POLL_MS : false);

const NO_DISPATCH: DispatchPrompt = () => false;

export function BotsContent({ close, onDispatch, target }: BotsContentProps) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  // read again while a machine home is checked: its answer arrives in the background
  const listQ = useQuery({ ...overlayQuery.botsList(),
    refetchInterval: (q) => checkingPoll((q.state.data ?? []).some((b) => b.home_checking)) });
  const listed = listQ.data !== undefined;
  const bots = useMemo(() => listQ.data ?? [], [listQ.data]);
  const [chosen, setChosen] = useState<string | null>(target?.bot ?? null);
  // the page each Bot was last on, kept when another Bot is chosen; a target's first (an
  // Inbox item opens in the Inbox, closeout §3.1)
  const pageOfTarget = (x: BotsTarget): BotPageKey | undefined =>
    (x.item && x.bot === INBOX_BOT ? 'reply' : x.tab);
  const [pages, setPages] = useState<Record<string, BotPageKey>>(() => {
    const p = target?.bot ? pageOfTarget(target) : undefined;
    return target?.bot && p ? { [target.bot]: p } : {};
  });
  // the Inbox item a target names (the Inbox Bot only), and the Bot whose old thread-only
  // link is said not to point at one item
  const [openItem, setOpenItem] = useState<{ id: string; seq: number } | undefined>(
    target?.item && target.bot === INBOX_BOT ? { id: target.item, seq: 1 } : undefined);
  const [linkNote, setLinkNote] = useState<string | null>(target?.thread && !target.item ? target.bot : null);
  const firstTarget = useRef(target);
  useEffect(() => {
    if (!target?.bot || target === firstTarget.current) return;
    firstTarget.current = target;
    setChosen(target.bot);
    const p = pageOfTarget(target);
    setPages((all) => {
      const n = { ...all };
      if (p) n[target.bot] = p; else delete n[target.bot];
      return n;
    });
    if (target.item && target.bot === INBOX_BOT) setOpenItem((o) => ({ id: target.item!, seq: (o?.seq ?? 0) + 1 }));
    setLinkNote(target.thread && !target.item ? target.bot : null);
    setNavSeq((n) => n + 1);
  }, [target]);
  const choose = (key: string) => { setChosen(key); setLinkNote(null); };
  // no Inbox Bot yet (it is made when the first conversation channel is connected,
  // core/bots/templates.seed_inbox_bot): the Inbox is still here, on its own, so its
  // channels can be connected
  const inboxBot = bots.some((b) => b.id === INBOX_BOT);
  const known = (x: string) => x === INPUTS || x === ADD || x === INBOX_BOT || bots.some((b) => b.id === x);
  // a Bot asked for (a Need You row, a draft card) that the cached list does not have:
  // the list is read again once; still missing, it is said not found (never another Bot)
  const missing = listed && chosen && !known(chosen) ? chosen : null;
  const [lookedAgain, setLookedAgain] = useState<string | null>(null);
  useEffect(() => {
    if (missing && lookedAgain !== missing) { setLookedAgain(missing); void listQ.refetch(); }
  }, [missing, lookedAgain, listQ]);
  const notFound = !!missing && lookedAgain === missing && !listQ.isFetching;
  // the Inbox Bot first: opening Bots shows what waits for a reply, as the Inbox did; it
  // shows before the list arrives; else the first Bot; with none, the Inbox on its own
  const id = chosen && (known(chosen) || !listed || missing) ? chosen
    : !listed || inboxBot ? INBOX_BOT : bots[0]?.id ?? INBOX_BOT;
  const isInbox = id === INBOX_BOT;
  const inputsPage = id === INPUTS;
  const addPage = id === ADD;
  const card = bots.find((b) => b.id === id);
  // a draft's page is its enable form (BotDraftPage): no Bot page is read for it
  const draftCard = card?.draft ? card : undefined;
  const detailQ = useQuery({ ...overlayQuery.botDetail(id), enabled: !!card && !draftCard,
    refetchInterval: (q) => checkingPoll(!!q.state.data?.home_checking) });
  const detail = detailQ.data?.id === id ? detailQ.data : undefined;
  // the Inbox Bot's page (its open loops, what waits) for the Inbox lanes, while it is mounted
  const [inboxMounted, setInboxMounted] = useState(isInbox);
  useEffect(() => { if (isInbox) setInboxMounted(true); }, [isInbox]);
  const inboxQ = useQuery({ ...overlayQuery.botDetail(INBOX_BOT),
    enabled: inboxBot && !bots.find((b) => b.id === INBOX_BOT)?.draft && (inboxMounted || isInbox) });
  const inboxDetail = inboxQ.data?.id === INBOX_BOT ? inboxQ.data : undefined;
  // the Inbox's counts beside its lanes: the query the nav badge reads, only while shown
  const countsQ = useQuery({ ...overlayQuery.inboxCounts(), enabled: isInbox });
  const names = useMemo(() => Object.fromEntries(bots.map((b) => [b.id, b.name])), [bots]);
  const page = resolvePage(pages[id], isInbox, detail ? waitingOf(detail) : 0, detail?.status);
  const setPageOf = (bot: string, p: BotPageKey) => setPages((all) => ({ ...all, [bot]: p }));
  const setPage = (p: BotPageKey) => setPageOf(id, p);
  // each choice the person makes in the left list or the header path, the page shown
  // again included: the Inbox then opens the lane itself (已发, not its 待你批准)
  const [navSeq, setNavSeq] = useState(0);
  const choosePage = (p: BotPageKey) => { setPage(p); setNavSeq((n) => n + 1); };
  const goDefault = (bot: string) => {
    setPages((all) => { const n = { ...all }; delete n[bot]; return n; });
    setNavSeq((n) => n + 1);
  };
  // the lane the Inbox shows while another page is on screen: the one it last showed
  const [lastLane, setLastLane] = useState<InboxLane>('reply');
  useEffect(() => { if (isInbox && isLane(page)) setLastLane(page); }, [isInbox, page]);
  // the Inbox's "fix the channel" links open Sources
  const openInputs = () => choose(INPUTS);
  // the Inbox Bot's open loops, closed from its 没闭环 lane
  const [loopBusy, setLoopBusy] = useState(false);
  const [loopError, setLoopError] = useState<string | null>(null);
  const closeOpen = async (fn: () => Promise<void>) => {
    setLoopBusy(true);
    setLoopError(null);
    try {
      await fn();
      await invalidateOverlay(qc, 'bots');
    } catch (e) {
      setLoopError(errorText(e));
    } finally {
      setLoopBusy(false);
    }
  };
  const closeLoop = (item: string) => closeOpen(() => botsService.closeLoop(INBOX_BOT, item));
  const closeTracked = (item: string) => closeOpen(() => botsService.closeTracked(INBOX_BOT, item));

  const pageLabel = (p: BotPageKey) => (isLane(p) ? t(`ui.InboxOverlay.tabs.${p}`)
    : t(`ui.BotsOverlay.${p === 'decide' ? 'page_decide' : `tab_${p}`}`));
  const inboxName = card && isInbox ? card.name : t('ui.navTable.inbox');
  const crumbs: Crumb[] | null = inputsPage ? [{ label: t('ui.BotsOverlay.inputsPage'), testid: 'bots-crumb-page' }]
    : addPage ? [{ label: t('ui.BotDrafts.addBotTitle'), testid: 'bots-crumb-page' }]
    : draftCard ? [{ label: draftCard.name, testid: 'bots-crumb-bot' }, { label: t('ui.BotDrafts.enable'), testid: 'bots-crumb-page' }]
    : notFound ? [{ label: id, testid: 'bots-crumb-bot' }]
    : !isInbox && !card ? null
    : [{ label: isInbox ? inboxName : card?.name ?? id, onClick: () => goDefault(id), testid: 'bots-crumb-bot' },
       { label: pageLabel(page), testid: 'bots-crumb-page' }];
  useOverlayCrumbs(crumbs);

  // the open Bot's pages (design 2026-12-01-bots-entry §5A)
  const c = countsQ.data;
  const laneCount = (lane: InboxLane): { count?: number; alert?: boolean } => {
    switch (lane) {
      case 'reply': return { count: c?.reply, alert: true };
      case 'aware': return { count: c?.aware };
      case 'loops': return { count: inboxDetail ? loopsOf(inboxDetail) + trackedOf(inboxDetail).length : undefined };
      case 'sent': return c && c.sends_need_you > 0 ? { count: c.sends_need_you, alert: true } : { count: c?.proposed };
      case 'trend': return { count: c?.trend };
    }
  };
  const pageRows = (): { key: BotPageKey; count?: number; alert?: boolean }[] | null => {
    // the Inbox on its own: before the Bots list arrives, or with no Inbox Bot
    if (isInbox && !card) return INBOX_LANES.filter((l) => l !== 'loops').map((l) => ({ key: l, ...laneCount(l) }));
    if (draftCard || !card) return null;
    const waiting = detail ? waitingOf(detail) : 0;
    if (isInbox) {
      return [...(waiting > 0 ? [{ key: 'decide' as const, count: waiting, alert: true }] : []),
        ...INBOX_LANES.map((l) => ({ key: l, ...laneCount(l) })), { key: 'report' }, { key: 'settings' }];
    }
    return [{ key: 'work', count: waiting, alert: true }, { key: 'report' }, { key: 'settings' }];
  };
  const pagesOf = (key: string) => {
    const rows = key === id ? pageRows() : null;
    if (!rows) return null;
    return (
      <div id={`bots-pages-${key}`} className="ml-4 mr-2 mb-1.5 mt-0.5 flex flex-col gap-0.5 border-l border-[var(--color-border)] pl-2" data-testid={`bots-pages-${key}`}>
        {rows.map((r) => (
          <div key={r.key}>
            {/* 周报 · 设置 come after a line: they are about the Bot, not its work */}
            {r.key === 'report' && isInbox && <div className="mx-2.5 my-1 h-px bg-[var(--color-border)]" aria-hidden />}
            <NavPage label={pageLabel(r.key)} count={r.count} alert={r.alert} on={page === r.key}
              onClick={() => choosePage(r.key)} testid={`bots-page-${r.key}`} />
          </div>
        ))}
      </div>
    );
  };

  const card_ = (key: string) => bots.find((b) => b.id === key);
  const item = (key: string, name: string, badge: ReactNode) => (
    <div key={key}>
      <button type="button" onClick={() => choose(key)} aria-pressed={key === id}
        aria-expanded={key === INPUTS || key === ADD || bots.find((b) => b.id === key)?.draft ? undefined : key === id}
        aria-controls={key === id && pageRows() ? `bots-pages-${key}` : undefined}
        data-testid={key === INPUTS ? 'bots-item-inputs' : key === ADD ? 'bots-item-add' : `bots-item-${key}`}
        className={`w-full text-left px-4 py-2 flex flex-col gap-0.5 ${key === id && (key === INPUTS || key === ADD || draftCard)
          ? 'bg-[color-mix(in_srgb,var(--color-text)_6%,transparent)]' : ''}`}>
        <span className="flex min-w-0 items-center gap-2">
          <span className="min-w-0 flex-1 text-body font-semibold truncate">{name}</span>
          {/* collapsed: how many things wait for the person (the open Bot shows its pages' counts) */}
          {key !== id && card_(key) && !card_(key)?.draft && <RowCount bot={card_(key)!} t={t} />}
        </span>
        {badge}
      </button>
      {pagesOf(key)}
    </div>
  );
  const ordered = [...bots.filter((b) => b.id === INBOX_BOT), ...bots.filter((b) => b.id !== INBOX_BOT)];
  const badgeOf = (b: BotCard) => (b.draft
    ? <StatusBadge tone="warning">{t('ui.BotDrafts.draftToEnable')}</StatusBadge>
    // collapsed: the status and the headline measure; open: the status (its pages say the rest)
    : b.id !== id ? <RowSummary bot={b} t={t} />
    : <StatusBadge tone={STATE_TONE[b.status] ?? 'neutral'}>{t(`ui.BotsOverlay.state_${b.status}`)}</StatusBadge>);

  // the Inbox, on screen for the Inbox's lanes; mounted once shown, kept (hidden) after
  const showInbox = isInbox && !draftCard && isLane(page);
  const inboxLane = isInbox && isLane(page) ? page : lastLane;
  const tracked = inboxDetail ? trackedOf(inboxDetail) : [];
  const loopsCount = inboxDetail ? loopsOf(inboxDetail) + tracked.length : 0;
  const loops = inboxDetail ? {
    count: loopsCount,
    node: (
      <>
        {loopError && <div className="pb-2 text-small text-[var(--color-status-error)]" role="alert">{loopError}</div>}
        {loopsOf(inboxDetail) ? <BotOpenLoops loops={inboxDetail.open_loops} busy={loopBusy} onClose={(x) => { void closeLoop(x); }} />
          : !tracked.length && <Hint>{t('ui.BotOpenLoops.none')}</Hint>}
        <TrackedItems items={tracked} busy={loopBusy} t={t} onClose={(x) => { void closeTracked(x); }} />
      </>
    ),
  } : undefined;

  // the right pane above (or instead of) the Inbox
  const detailError = detailQ.isError && !detail
    ? <div className="shrink-0 px-6 py-3"><OverlayError compact testid="bot-load-error" message={botsLoadError(detailQ.error, 'bot', t)}
        onRetry={() => { void detailQ.refetch(); }} /></div>
    : null;
  let pane: ReactNode = null;
  if (inputsPage) pane = <BotInputsPane names={names} />;
  else if (addPage) pane = <BotTemplatesPane onAdded={(made) => setChosen(made)} onDispatch={onDispatch} close={close} />;
  else if (draftCard) pane = <BotDraftPage bot={draftCard} />;
  else if (notFound) pane = <div className="px-6 py-5"><Hint testid="bot-not-found">{t('ui.BotsOverlay.notFound', { id })}</Hint></div>;
  else if (isInbox) {
    // the Inbox Bot's status above its lanes, or its other pages; nothing before it is known
    pane = detail ? <BotPage key={detail.id} bot={detail} page={page} onPage={setPage} />
      : detailError ?? (!isLane(page) && card ? <OverlayLoading /> : null);
  } else if (detail) pane = <BotPage key={detail.id} bot={detail} page={page} onPage={setPage} />;
  else pane = detailError ?? <OverlayLoading />;

  return (
    <div className="flex-1 min-h-0 flex relative" data-testid="bots-overlay">
      <nav className="w-56 shrink-0 border-r border-[var(--color-border)] overflow-y-auto py-2" aria-label={t('ui.navTable.bots')}>
        {!inboxBot && item(INBOX_BOT, t('ui.navTable.inbox'), null)}
        {ordered.map((b) => item(b.id, b.name, badgeOf(b)))}
        {/* the Bots list is not here yet, or could not be read: the Inbox works all the same */}
        {!listed && !listQ.isError && <div className="px-4 py-2"><Hint testid="bots-list-loading">{t('ui.BotsOverlay.listLoading')}</Hint></div>}
        {listQ.isError && !listed && (
          <div className="px-3 py-2">
            <OverlayError compact testid="bots-load-error" message={botsLoadError(listQ.error, 'list', t)}
              onRetry={() => { void listQ.refetch(); }} />
          </div>
        )}
        {listed && bots.length === 0 && <div className="px-4 py-2"><Hint testid="bots-empty">{t('ui.BotsOverlay.empty')}</Hint></div>}
        {item(ADD, t('ui.BotDrafts.addBot'), null)}
        <div className="mt-2 border-t border-[var(--color-border)] pt-2">
          {item(INPUTS, t('ui.BotsOverlay.inputsPage'), <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.inputsPageHint')}</span>)}
        </div>
      </nav>
      <div className="flex-1 min-h-0 flex flex-col">
        {linkNote === id && (
          <div className="shrink-0 px-6 pt-3"><Hint testid="bot-link-note">{t('ui.BotsOverlay.linkOldThread')}</Hint></div>
        )}
        {pane}
        {(inboxMounted || isInbox) && (
          // one Inbox for the whole overlay: hidden, never unmounted, while something else
          // is shown, so a draft being edited is kept and its lanes are not fetched again
          // (design 2026-12-01-bots-entry §5, §5A)
          <div hidden={!showInbox} data-testid="bot-panel-work"
            className={showInbox ? 'flex-1 min-h-0 flex flex-col' : 'hidden'}>
            <InboxContent close={close} onDispatch={onDispatch ?? NO_DISPATCH} onOpenChannels={openInputs}
              lane={inboxLane} onLane={(l) => setPageOf(INBOX_BOT, l)} navSeq={navSeq} loops={loops}
              openItem={openItem} />
          </div>
        )}
      </div>
    </div>
  );
}
