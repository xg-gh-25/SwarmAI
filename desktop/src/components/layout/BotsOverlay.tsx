/**
 * BotsOverlay — one page per Bot (design docs/design/2026-11-27-bots.md §9): the agents
 * that answer for one outcome. Work-zone card, after ToDo.
 *
 * One level of navigation (design 2026-12-01-bots-entry §5A): the left list. The chosen
 * Bot unfolds its pages there, the others stay one row: 工作 (4, 6, 3: what waits for me
 * first; the default) · 周报 (2) · 设置 (1, 5 and the rarely changed setup). The Inbox
 * Bot's pages are its Inbox lanes (等你回复 first, the page it opens on · 需要知道 · 没闭环 ·
 * 已发 · 趋势, InboxContent's `lane`), then 等你决定 while something waits, then 周报 · 设置;
 * each with its count. The
 * page has no tabs; the overlay header shows where you are (`Bots › Bot › page`,
 * overlayCrumbs). Which page a Need You row's tab means: `resolvePage`.
 * 1. Is it working, or does it need me? — a status line only when it is not simply
 *    working, with an action leading to 设置 (to its goal box when it has no goal);
 *    Pause / Resume is in 设置 whenever it has an acceptance.
 * 2. Is it getting there? — 周报 (BotReportPanel): its first measures as big numbers with
 *    their change, the others in a table, as core/bots/report.rows built them, and the week
 *    in one sentence. The goal is written and changed in 设置 (BotSettingsPanel: one row per
 *    decision — goal, running, what it reviews and watches, how it works); the status line
 *    is not repeated there.
 * 3. What did it do lately? — its last wakes that did something (quiet wakes counted).
 * 4. What waits for me? — the decisions it asked for, one row per SOP it proposed
 *    (Accept / Decline; the escalation asking for it is that row).
 * 5. What is still open? — what you promised and what you wait for (BotOpenLoops).
 * The watch list, runtime and the SOP are in 设置: they change rarely. The SOP and
 * measure scripts are shown as they are now (folded) before Accept, which sends their hashes
 * (a file changed since is refused).
 * "＋ Add a Bot" lists the templates and "build one in chat" (BotTemplatesPane: a fixed request
 * into the chat's input, never sent); a draft's page is its enable form (BotDraftPage), not
 * unfolded (design 2026-12-01-bots-entry §4, §4A.3; closeout §5.5).
 * Each Bot is one line in the left list: a status dot (its words on hover; grey when it is
 * simply not running, green when it works, amber when it cannot run here, red when
 * something needs a look), its name and how many things wait for the person (the card's
 * `attention_count`, computed by the backend, core/bots/cards). Why a Bot is not working is
 * said once, on its page; its headline measure is on 周报 (redesign 2026-12-14).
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
 * Under the Bots, "On a schedule": the jobs that run by the clock (JobsPane), the person's
 * and SwarmAI's own apart, each with its count and a red dot while one of them fails. The
 * `jobs` surface opens this page there (`startOn`).
 *
 * Changes go through the caller-checked Bot routes (services/bots): pause/resume, the
 * goal, the watch list, accepting the SOP and measure scripts (or a proposed SOP),
 * declining a proposed SOP, adding and removing an input. Nothing here writes the ledger: the Bot's executor is its only writer.
 *
 * A review Bot (design 2026-12-08-bots-review §3.9, BotsReview; its Work page: design
 * 2026-12-15-review-bot-work-page): a Bot that reads the code-review input has, as its 工作
 * page, what needs the person in the changes it reviewed in the last 7 days (BotReviewTable:
 * 可以批准, 合进去了没修, 只给你看, with the comments kept for the person in the last), and its
 * wakes collapsed last on that page (each wake that reviewed lists its changes under it,
 * ReviewRows); 设置 lists, beside Pause, the comments it published in the person's name
 * (PublishedComments). A reply Bot's page is unchanged.
 *
 * Data: overlayQuery.botsList / botDetail (TanStack Query, local state only), read again
 * every few seconds while a home check runs (`home_checking`).
 *
 * @exports BotsContent, placeLabel, resolvePage, INBOX_BOT
 */
import { PAGE_HOME_EVENT } from './pageBar';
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
import { BotDraftPage, BotTemplatesPane } from './BotDrafts';
import { JobsPane, jobHealth } from './JobsPane';
import { OverlayError, OverlayLoading } from './OverlayState';
import { fmtTs } from './overlayShell';
import { SectionLabel, StatusBadge, Hint, type Tone } from '../overlay';
import { parseApiError } from '../../services/api';
import { botsService, isReviewRow, type BotCard, type BotDetail, type WakeAction, type WakeRecord } from '../../services/bots';
import { BotOpenLoops } from './BotOpenLoops';
import { BotKeptComments } from './BotKeptComments';
import { botsLoadError, placeLabel, statusReason, REVIEW_INPUT, type T } from './botsText';
import { BotReviewTable } from './BotReviewTable';
import { BotReportPanel } from './BotReportPanel';
import { BotSettingsPanel } from './BotSettingsPanel';
import { ReviewBarLine, ReviewRows } from './BotsReview';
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
  online: 'success', working: 'success', connecting: 'neutral', offline: 'warning', paused: 'neutral',
  not_started: 'warning', changed: 'error', cant_run: 'warning',
};

/** The colour of a Bot's status dot: grey when nothing is wrong but it does not run
 *  (not started, paused) or its inputs are still coming online, green when it is online
 *  or working, amber when it cannot run here or an input it needs does not answer, red
 *  when something needs looking at: its records changed, or its last wakes failed
 *  (``status_params.failed``, under any state: ``dotVar``). */
const DOT_VAR: Record<BotCard['status'], string> = {
  online: '--color-status-success', working: '--color-status-success', connecting: '--color-text-dim',
  offline: '--color-status-warning', paused: '--color-text-dim', not_started: '--color-text-dim',
  cant_run: '--color-status-warning', changed: '--color-status-error',
};

/** Whether its last wakes failed (``status_params.failed``, backend runner.failure_params). */
const failedWakes = (bot: Pick<BotCard, 'status_params'>) => Number((bot.status_params ?? {}).failed ?? 0) > 0;
const dotVar = (bot: BotCard) => (failedWakes(bot) ? '--color-status-error' : DOT_VAR[bot.status]);
const toneOf = (bot: BotCard): Tone => (failedWakes(bot) ? 'error' : STATE_TONE[bot.status]);

/** Whether a Bot is simply online: the left list's dot says it, no status line is drawn. */
const simplyOnline = (bot: Pick<BotCard, 'status' | 'status_params'>) =>
  bot.status === 'online' && !Number((bot.status_params ?? {}).failed ?? 0);

/** A Bot's status in the left list: one dot before its name, its words on hover. */
function StatusDot({ bot, t }: { bot: BotCard; t: T }) {
  const words = bot.draft ? t('ui.BotDrafts.draftToEnable') : t(`ui.BotsOverlay.state_${bot.status}`);
  const v = bot.draft ? '--color-text-muted' : dotVar(bot) ?? '--color-text-dim';
  // a draft is a hollow ring: not a state of a running Bot, so not a colour of one
  return (
    <span className="h-[7px] w-[7px] shrink-0 rounded-full" role="img" aria-label={words}
      style={bot.draft ? { boxShadow: `inset 0 0 0 1.5px var(${v})` } : { background: `var(${v})` }}
      data-testid={`bots-row-dot-${bot.id}`} data-status={bot.draft ? 'draft' : bot.status} />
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
/** A review Bot's Work page: its rows use the whole width (up to a readable limit). */
const WIDE_BODY = 'flex flex-col gap-7 max-w-[1400px]';

/** A Bot's pages, chosen in the left list (design 2026-12-01-bots-entry §5A): the Inbox
 *  Bot's are its lanes (and 等你决定 after them while something waits: what the Bot asks
 *  about itself, never the Inbox's first page), every other Bot's is 工作; both have 周报
 *  and 设置. */
export type BotPageKey = 'decide' | InboxLane | 'work' | 'report' | 'settings';
/** The Inbox's lanes in the order the left list shows them (趋势 last: not messages to
 *  handle). */
const INBOX_LANES: InboxLane[] = ['reply', 'aware', 'loops', 'sent', 'trend'];
const isLane = (p: BotPageKey): p is InboxLane => (INBOX_LANES as string[]).includes(p);

/** The page *page* means for this Bot: 'work' (an opener's page, or a Bot's default) is
 *  等你回复 on the Inbox Bot, whatever waits (等你决定 is opened from the left list, its
 *  count beside it); a lane on another Bot is its 工作; 等你决定 with nothing waiting is
 *  等你回复. A changed Bot with no page chosen opens on 设置; a page the person chose is
 *  kept. */
export function resolvePage(page: BotPageKey | undefined, isInbox: boolean, waiting: number,
                            status?: BotCard['status']): BotPageKey {
  const p = page ?? (status === 'changed' ? 'settings' : 'work');
  if (!isInbox) return isLane(p) || p === 'decide' ? 'work' : p;
  if (p === 'work' || (p === 'decide' && waiting === 0)) return 'reply';
  return p;
}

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
  // the report page's "write your own goal" lands on the goal box: focused once 设置 shows
  const goalRef = useRef<HTMLTextAreaElement | null>(null);
  const [goalFocus, setGoalFocus] = useState(0);
  useEffect(() => {
    if (!goalFocus || tab !== 'settings' || !goalRef.current) return;
    goalRef.current.focus();
    goalRef.current.scrollIntoView?.({ block: 'center' });
  }, [goalFocus, tab]);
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

  // Pause / Resume whenever the Bot could run: an acceptance (it always has a goal: the
  // person's, else its default; a machine that is off, or a home that cannot run it, does
  // not take it away)
  const canPause = !!bot.accepted.at && !bot.draft;
  const verdict = simplyOnline(bot)
    ? (bot.last_wake_at ? t('ui.BotsOverlay.workingSince', { time: fmtTs(bot.last_wake_at) }) : t('ui.BotsOverlay.workingNoWake'))
    : statusReason(bot, t);
  // a Bot that reads the code-review input: its Work page is the reviewed-changes table
  const reviewsChanges = (bot.accepted.inputs ?? bot.definition.inputs).includes(REVIEW_INPUT);
  const wakes = bot.summary.last_wakes;
  const busyWakes = wakes.filter((w) => w.outcome !== 'quiet').slice(0, LAST_WAKES);
  const quiet = wakes.filter((w) => w.outcome === 'quiet').length;
  const asks = asksOf(bot);
  // what waits for the person: first on the work page (the Inbox Bot: its 等你决定 page)
  const waitingCount = waitingOf(bot);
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
          <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-escalation-done-${e.escalation}`}
            onClick={() => run(() => botsService.closeEscalation(bot.id, e.escalation))}>{t('ui.BotsOverlay.escalationDone')}</button>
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
  return (
    <div className={lanePage ? 'shrink-0 flex flex-col' : 'flex-1 min-h-0 flex flex-col'}
      data-testid={`bot-page-${bot.id}`} data-page={page}>
      {/* the status, only when the Bot is not simply online (the left list says that) */}
      {!simplyOnline(bot) && tab !== 'settings' && (
        <div className="shrink-0 flex items-center gap-2 border-b border-[var(--color-border)] px-6 py-2 text-body" data-testid="bot-status"
          style={{ background: `color-mix(in srgb, var(${toneOf(bot) === 'neutral' ? '--color-text' : `--color-status-${toneOf(bot)}`}) 8%, transparent)` }}>
          <StatusBadge tone={toneOf(bot)} testid="bot-status-badge">{t(`ui.BotsOverlay.state_${bot.status}`)}</StatusBadge>
          {/* wraps: the reason and when it tries again are the point of this line */}
          <span className="min-w-0 flex-1">{verdict}</span>
          <button type="button" className="btn-sm btn-ghost ml-auto shrink-0" data-testid="bot-status-settings"
            onClick={() => onPage('settings')}>{t('ui.BotsOverlay.goSettings')}</button>
        </div>
      )}
      {error && <div className="shrink-0 px-6 pt-2 text-small text-[var(--color-status-error)]" role="alert" data-testid="bot-error">{error}</div>}

      {tab === 'report' && (
        <div className={SCROLL_PANEL} data-testid="bot-panel-report">
          <BotReportPanel bot={bot} t={t} onWriteGoal={() => { onPage('settings'); setGoalFocus((n) => n + 1); }} />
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
          <div className={WIDE_BODY}>
            {waitingCount > 0 && waitingSection}
            {/* the comments kept for the person: this week's in its 只给你看 group, and every one
                of the last 30 days (all revisions) collapsed below (keptAll); its wakes last */}
            <BotReviewTable botId={bot.id} lastWake={bot.last_wake_at} keptAll={bot.review_scope !== undefined} wakes={(
              <div className="flex flex-col gap-4 pt-1">
                {bot.review && <ReviewBarLine bar={bot.review} t={t} />}
                {wakesSection}
              </div>
            )} />
            <TrackedItems items={trackedOf(bot)} busy={busy} t={t}
              onClose={(item) => { void run(() => botsService.closeTracked(bot.id, item)); }} />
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
            {/* a review Bot's comments kept for the person (none: nothing shown) */}
            {bot.review_scope !== undefined && <BotKeptComments botId={bot.id} />}
            {wakesSection}
          </div>
        </div>
      )}

      {tab === 'settings' && (
        <div className={SCROLL_PANEL} data-testid="bot-panel-settings">
          <BotSettingsPanel bot={bot} busy={busy} run={run} goalRef={goalRef} verdict={verdict}
            canPause={canPause} isInbox={isInbox} wakes={isInbox ? wakesSection : null} t={t} />
        </div>
      )}
    </div>
  );
}

/** The left list's scheduled jobs (JobsPane): the person's, and SwarmAI's own. */
const JOBS = { ':jobs-user': 'user', ':jobs-system': 'system' } as const;
type JobsKey = keyof typeof JOBS;
const isJobs = (k: string): k is JobsKey => Object.prototype.hasOwnProperty.call(JOBS, k);

interface BotsContentProps {
  /** Opened at the scheduled jobs (the `jobs` surface) instead of the first Bot. */
  startOn?: 'jobs';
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
function NavPage({ label, count, alert, mark, on, onClick, testid }: {
  label: string; count?: number; alert?: boolean; on: boolean; onClick: () => void; testid: string;
  /** a red dot before the count, and what it says on hover */
  mark?: string;
}) {
  return (
    <button type="button" onClick={onClick} aria-current={on ? 'page' : undefined} data-testid={testid}
      className={`w-full flex items-center justify-between gap-2 rounded-md px-2.5 py-1 text-body text-left transition-colors ${on
        ? 'font-semibold text-[var(--color-text)]'
        : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[color-mix(in_srgb,var(--color-text)_6%,transparent)]'}`}
      style={on ? { background: 'color-mix(in srgb, var(--color-text) 12%, transparent)' } : undefined}>
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {mark && <span role="img" aria-label={mark} title={mark} data-testid={`${testid}-mark`}
        className="h-[7px] w-[7px] shrink-0 rounded-full" style={{ background: 'var(--color-status-error)' }} />}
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
/** A status that changes by itself soon (inputs coming online after a start, a wake at
 *  work): the page reads it again until it settles, or it would show it forever. */
const SETTLING = new Set(['connecting', 'working']);
const settling = (b: { status?: string; home_checking?: boolean } | undefined) =>
  !!b && (!!b.home_checking || SETTLING.has(String(b.status)));

const NO_DISPATCH: DispatchPrompt = () => false;

export function BotsContent({ close, onDispatch, target, startOn }: BotsContentProps) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  // read again while a machine home is checked (its answer arrives in the background) or a
  // Bot's status is still settling (connecting, working)
  const listQ = useQuery({ ...overlayQuery.botsList(),
    refetchInterval: (q) => checkingPoll((q.state.data ?? []).some(settling)) });
  const listed = listQ.data !== undefined;
  const bots = useMemo(() => listQ.data ?? [], [listQ.data]);
  const [chosen, setChosen] = useState<string | null>(target?.bot ?? (startOn === 'jobs' ? ':jobs-user' : null));
  // the page's name: back to what Bots opens on (the Inbox stays mounted, so a reply being
  // edited is kept)
  useEffect(() => {
    const home = () => setChosen(null);
    window.addEventListener(PAGE_HOME_EVENT, home);
    return () => window.removeEventListener(PAGE_HOME_EVENT, home);
  }, []);
  // asked for the jobs again while they are what this page was opened on: back to them
  useEffect(() => {
    if (startOn !== 'jobs') return undefined;
    const toJobs = () => setChosen(':jobs-user');
    window.addEventListener('swarm:show-jobs', toJobs);
    return () => window.removeEventListener('swarm:show-jobs', toJobs);
  }, [startOn]);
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
  const known = (x: string) => x === INPUTS || x === ADD || isJobs(x) || x === INBOX_BOT || bots.some((b) => b.id === x);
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
  const jobsPage = isJobs(id) ? id : undefined;
  // the scheduled jobs beside the Bots: how many, and whether one fails
  const jobsQ = useQuery(overlayQuery.jobsRoster());
  const card = bots.find((b) => b.id === id);
  // a draft's page is its enable form (BotDraftPage): no Bot page is read for it
  const draftCard = card?.draft ? card : undefined;
  const detailQ = useQuery({ ...overlayQuery.botDetail(id), enabled: !!card && !draftCard,
    refetchInterval: (q) => checkingPoll(settling(q.state.data)) });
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
    : p === 'decide' ? t('ui.BotsOverlay.page_decide') : t(`ui.BotsOverlay.tab_${p}`));
  const inboxName = card && isInbox ? card.name : t('ui.navTable.inbox');
  const crumbs: Crumb[] | null = inputsPage ? [{ label: t('ui.BotsOverlay.inputsPage'), testid: 'bots-crumb-page' }]
    : jobsPage ? [{ label: t(`ui.JobsPane.source_${JOBS[jobsPage]}`), testid: 'bots-crumb-page' }]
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
      return [...INBOX_LANES.map((l) => ({ key: l, ...laneCount(l) })),
        ...(waiting > 0 ? [{ key: 'decide' as const, count: waiting, alert: true }] : []),
        { key: 'report' }, { key: 'settings' }];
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
  const item = (key: string, name: string, lead: ReactNode) => (
    <div key={key}>
      <button type="button" onClick={() => choose(key)} aria-pressed={key === id}
        title={card_(key) ? (card_(key)!.draft ? t('ui.BotDrafts.draftToEnable') : t(`ui.BotsOverlay.state_${card_(key)!.status}`)) : undefined}
        aria-expanded={key === INPUTS || key === ADD || bots.find((b) => b.id === key)?.draft ? undefined : key === id}
        aria-controls={key === id && pageRows() ? `bots-pages-${key}` : undefined}
        data-testid={key === INPUTS ? 'bots-item-inputs' : key === ADD ? 'bots-item-add' : `bots-item-${key}`}
        className={`w-full text-left px-4 py-2 flex items-center gap-2 ${key === id && (key === INPUTS || key === ADD || draftCard)
          ? 'bg-[color-mix(in_srgb,var(--color-text)_6%,transparent)]' : ''}`}>
        {/* one line per Bot: its status is the dot (named on hover), the page says why */}
        {lead}
        <span className="min-w-0 flex-1 text-body font-semibold truncate">{name}</span>
        {/* collapsed: how many things wait for the person (the open Bot shows its pages' counts) */}
        {key !== id && card_(key) && !card_(key)?.draft && <RowCount bot={card_(key)!} t={t} />}
      </button>
      {pagesOf(key)}
    </div>
  );
  const ordered = [...bots.filter((b) => b.id === INBOX_BOT), ...bots.filter((b) => b.id !== INBOX_BOT)];
  const badgeOf = (b: BotCard) => <StatusDot bot={b} t={t} />;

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
  else if (jobsPage) pane = <JobsPane key={jobsPage} source={JOBS[jobsPage]} onDispatch={onDispatch ?? NO_DISPATCH} close={close} />;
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
      <nav className="page-rail w-56 px-0" aria-label={t('ui.navTable.bots')}>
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
        <div className="mt-3" data-testid="bots-jobs">
          <div className="px-4 py-2 text-body font-semibold">{t('ui.navTable.jobsRuns')}</div>
          <div className="ml-4 mr-2 mb-1.5 flex flex-col gap-0.5 border-l border-[var(--color-border)] pl-2">
            {(Object.keys(JOBS) as JobsKey[]).map((k) => {
              const jobs = (jobsQ.data ?? []).filter((j) => j.source === JOBS[k]);
              const failing = jobs.filter((j) => jobHealth(j) === 'failing').length;
              return (
                <NavPage key={k} label={t(`ui.JobsPane.source_${JOBS[k]}`)} count={jobs.length} on={id === k} onClick={() => choose(k)}
                  testid={`bots-jobs-${JOBS[k]}`} mark={failing > 0 ? t('ui.JobsPane.count_failing', { count: failing }) : undefined} />
              );
            })}
          </div>
        </div>
        <div className="mt-2">
          {item(INPUTS, t('ui.BotsOverlay.inputsPage'), null)}
        </div>
      </nav>
      {/* min-w-0: a flex item's default min width is its content's, so one long line (a
          status sentence, a file path) widened this pane past the overlay and clipped it */}
      <div className="flex-1 min-w-0 min-h-0 flex flex-col">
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
