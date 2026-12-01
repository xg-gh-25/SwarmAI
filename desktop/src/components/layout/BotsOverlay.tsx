/**
 * BotsOverlay — one page per Bot (design docs/design/2026-11-27-bots.md §9): the agents
 * that answer for one outcome. Work-zone card, after ToDo.
 *
 * One level of navigation (design 2026-12-01-bots-entry §5A): the left list. The chosen
 * Bot unfolds its pages there, the others stay one row: 工作 (4, 6, 3: what waits for me
 * first; the default) · 周报 (2) · 设置 (5 and the rarely changed setup). The Inbox Bot's
 * pages are its Inbox lanes (等你回复 · 需要知道 · 没闭环 · 已发 · 趋势, InboxContent's
 * `lane`), after 等你决定 while something waits, then 周报 · 设置; each with its count. The
 * page has no tabs; the overlay header shows where you are (`Bots › Bot › page`,
 * overlayCrumbs). Which page a Need You row's tab means: `resolvePage`.
 * 1. Is it working, or does it need me? — a status line only when it is not simply
 *    working, leading to 设置; Pause / Resume is in 设置.
 * 2. Is it getting there? — its goal in the person's words, the weekly table (each
 *    measure's baseline, last week, this week and the change, green when better and red
 *    when worse, as core/bots/report.rows built it; its line beside the name), and the
 *    week in one sentence.
 * 3. What did it do lately? — its last wakes that did something (quiet wakes counted).
 * 4. What waits for me? — the decisions it asked for, the SOPs it proposed and the reply
 *    classes it proposes to send itself (Approve / Not now, beside the proposal).
 * 5. What may it send itself? — the reply classes, their evidence, which are automatic,
 *    and its automatic replies, each demotable (BotReplyClasses).
 * 6. What is still open? — what you promised and what you wait for (BotOpenLoops).
 * Policy, the watch list, runtime and the SOP are in 设置: they change rarely.
 * "＋ Add a Bot" lists the templates (BotTemplatesPane); a draft's page is its enable form
 * (BotDraftPage), not unfolded (design 2026-12-01-bots-entry §4, §4A.3).
 * 设置 lists the accepted inputs, each removable (never the last). Under the Bots, the
 * Sources entry opens the channels shared by every Bot (design 2026-12-01-bots-entry §3):
 * the Inbox's channel page, each source with what it feeds and who uses it.
 * Where the Bot runs is said in 设置, only when that is not simply this
 * machine; a wake shows where a step ran only when it ran elsewhere or fell back here
 * (core/bots/runtime, core/bots/delegate); a home that cannot run the Bot is the status
 * sentence itself, and each unmet need is listed under Runtime.
 *
 * Changes go through the caller-checked Bot routes (services/bots): pause/resume, the
 * goal, the policy, the watch list, accepting the SOP and measure scripts (or a proposed
 * SOP), approving or demoting a reply class. Nothing
 * here writes the ledger: the Bot's executor is its only writer.
 *
 * Data: overlayQuery.botsList / botDetail (TanStack Query, local state only).
 *
 * @exports BotsContent
 */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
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
import { OverlayError, OverlayLoading } from './OverlayState';
import { fmtTs } from './overlayShell';
import { SectionLabel, StatusBadge, Hint, tableHeadClass, type Tone } from '../overlay';
import { classifyLoadError, parseApiError } from '../../services/api';
import { botsService, type BotCard, type BotDetail, type WakeRecord, type WeeklyRow } from '../../services/bots';
import { BotOpenLoops } from './BotOpenLoops';
import { BotReplyClasses } from './BotReplyClasses';

type T = (k: string, o?: Record<string, unknown>) => string;

/** A place as the person reads it ("this machine", "Cloud Desktop dev-dsk"). */
export function placeLabel(place: string | null | undefined, t: T): string {
  if (!place || place === 'local') return t('ui.BotsOverlay.place_local');
  if (place === 'elastic') return t('ui.BotsOverlay.place_elastic');
  if (place === 'auto') return t('ui.BotsOverlay.place_auto');
  if (place.startsWith('cloud-desktop:')) return t('ui.BotsOverlay.place_cloudDesktop', { name: place.slice(14) });
  if (place.startsWith('hive:')) return t('ui.BotsOverlay.place_hive', { name: place.slice(5) });
  return place;
}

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
const LAST_WAKES = 8;

const STATE_TONE: Record<BotCard['status'], Tone> = {
  idle: 'success', paused: 'neutral', failing: 'error', not_started: 'warning', changed: 'error',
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

/** A measure's value in its unit (the row's ``unit``, from core/bots/report.UNITS); a
 *  measure script's value has no known unit and is shown as it is. */
/** The change cell's colour: better green, worse red, within the grey band muted, a
 *  measure of unknown direction plain. */
const TREND_CLASS: Record<NonNullable<WeeklyRow['trend']> | 'none', string> = {
  better: 'text-[var(--color-status-success)]', worse: 'text-[var(--color-status-error)]',
  same: muted, none: '',
};

function fmtMeasure(unit: WeeklyRow['unit'], v: number | null, delta = false): string {
  if (v === null) return '—';
  const sign = delta && v >= 0 ? '+' : '';
  switch (unit) {
    case 'share': return `${sign}${Math.round(v * 100)}%`;
    case 'seconds': return Math.abs(v) < 120 ? `${sign}${Math.round(v)} s` : `${sign}${Math.round(v / 60)} min`;
    default: return `${sign}${fmtValue(v)}`;
  }
}

/** The Inbox Bot's id (backend core/bots/templates.INBOX_BOT): its Work tab is the Inbox. */
export const INBOX_BOT = 'inbox';

/** The left list's Inputs and Add entries: not Bot ids (a Bot id cannot start with ':'). */
const INPUTS = ':inputs';
const ADD = ':add';

/** The Inputs view (design 2026-12-01-bots-entry §3): the Inbox's channel page, each
 *  source with the inputs it feeds and the Bots that accepted them (/bots/inputs). A
 *  source's own state is the Inbox's; only "used by" comes from the Bots. */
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
          <OverlayError testid="bots-inputs-error" message={classifyLoadError(q.error, 'bots')}
            onRetry={() => { void q.refetch(); }} />
        </div>
      )}
      <ChannelSettings notify={setStatus} usedBy={usedBy} />
      <StatusLine message={status} onDone={() => setStatus(null)} />
    </div>
  );
}

/** A scrolling tab panel and its column (the Inbox Bot's Work tab fills the pane instead). */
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
 *  is its 工作; 等你决定 with nothing waiting is 等你回复. */
export function resolvePage(page: BotPageKey | undefined, isInbox: boolean, waiting: number,
                            status?: BotCard['status']): BotPageKey {
  const p = page ?? (status === 'changed' ? 'settings' : 'work');
  if (!isInbox) return isLane(p) || p === 'decide' ? 'work' : p;
  if (p === 'work' || p === 'decide') return waiting > 0 ? 'decide' : 'reply';
  return p;
}

const splitNames = (text: string) => text.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);

function wakeSummary(w: WakeRecord, t: T): string {
  const acts = w.actions ?? [];
  if (w.outcome === 'failed') return w.reason ?? '';
  if (!acts.length) return w.reason ?? '';
  const n = (v: string) => acts.filter((a) => a.verdict === v).length;
  return [n('allow') && t('ui.BotsOverlay.actionsDone', { count: n('allow') }),
          n('hold') && t('ui.BotsOverlay.actionsHeld', { count: n('hold') }),
          n('refuse') && t('ui.BotsOverlay.actionsRefused', { count: n('refuse') })]
    .filter(Boolean).join(' · ');
}

/** What waits for the person on a Bot: its decisions and proposed SOPs. */
const waitingOf = (bot: BotDetail) => bot.summary.open_escalations.length + bot.proposals.length;
const loopsOf = (bot: BotDetail) => (bot.open_loops?.promised.length ?? 0) + (bot.open_loops?.waiting.length ?? 0);

function BotPage({ bot, close, onDispatch, page, onPage, navSeq, onOpenInputs }: {
  bot: BotDetail; close: () => void; onDispatch: DispatchPrompt;
  /** the page chosen in the left list, already resolved (resolvePage) */
  page: BotPageKey; onPage: (p: BotPageKey) => void;
  /** bumped on each choice in the left list (InboxContent's navSeq) */
  navSeq: number;
  onOpenInputs: () => void;
}) {
  const isInbox = bot.id === INBOX_BOT;
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // the Inbox stays mounted on 周报 / 设置 / 等你决定, on the lane it last showed
  const [lastLane, setLastLane] = useState<InboxLane>('reply');
  useEffect(() => { if (isLane(page)) setLastLane(page); }, [page]);
  const tab = isLane(page) ? 'lane' : page;
  const [goal, setGoal] = useState('');
  const [policyText, setPolicyText] = useState('');
  const [people, setPeople] = useState('');
  const [projects, setProjects] = useState('');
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
  }, [bot.id, bot.goal?.said, storedPolicy, storedPeople, storedProjects]);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await invalidateOverlay(qc, 'bots');
    } catch (e) {
      const axiosLike = (e as { isAxiosError?: boolean })?.isAxiosError;
      setError(axiosLike ? parseApiError(e as AxiosError).message : String((e as Error)?.message ?? e));
    } finally {
      setBusy(false);
    }
  };

  const savePolicy = () => run(async () => {
    let parsed: unknown;
    try {
      parsed = JSON.parse(policyText);
    } catch {
      throw new Error(t('ui.BotsOverlay.policyNotJson'));
    }
    await botsService.setPolicy(bot.id, parsed);
  });

  // a failing Bot waits for a resume, like a paused one
  const resumable = bot.paused || bot.status === 'failing';
  const verdict = bot.status === 'idle'
    ? (bot.last_wake_at ? t('ui.BotsOverlay.workingSince', { time: fmtTs(bot.last_wake_at) }) : t('ui.BotsOverlay.workingNoWake'))
    : bot.status_reason;
  const wakes = bot.summary.last_wakes;
  const busyWakes = wakes.filter((w) => w.outcome !== 'quiet').slice(0, LAST_WAKES);
  const quiet = wakes.filter((w) => w.outcome === 'quiet').length;
  const waiting = bot.summary.open_escalations;
  // what waits for the person: first on the work page (the Inbox Bot: its 等你决定 page)
  const waitingCount = waitingOf(bot);
  const report = bot.report;
  // the weekly table as the backend built it (the definition's measures first, then every
  // other measure the ledger records); the page computes nothing
  const rows = report?.rows ?? [];
  const runsAt = bot.home?.accepted ? bot.home.runs_at : null;
  const showRunsAt = !!runsAt && (runsAt !== 'local' || bot.runtime !== 'local');
  const delegated = Object.entries(bot.delegate ?? {});

  const wakesSection = (
    <section className="flex flex-col gap-2" data-testid="bot-wakes">
      <SectionLabel right={quiet ? t('ui.BotsOverlay.quietCount', { count: quiet }) : undefined}>{t('ui.BotsOverlay.lastWakes')}</SectionLabel>
      {busyWakes.length === 0 ? <Hint>{t('ui.BotsOverlay.noWakes')}</Hint> : (
        <ul className="flex flex-col gap-1.5">
          {busyWakes.map((w) => {
            const where = wakeWhere(w, t);
            return (
              <li key={w.wake} className="flex items-baseline gap-3 text-body" data-testid={`bot-wake-${w.wake}`}>
                <span className={`text-small tabular-nums w-32 shrink-0 ${muted}`}>{fmtTs(w.at)}</span>
                <StatusBadge tone={w.outcome === 'failed' ? 'error' : 'neutral'}>{t(`ui.BotsOverlay.outcome_${w.outcome}`)}</StatusBadge>
                <span className="min-w-0 truncate">{wakeSummary(w, t)}</span>
                {where && <span className={`text-small min-w-0 truncate ${muted}`} data-testid={`bot-wake-where-${w.wake}`}>{where}</span>}
              </li>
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
      {waiting.map((e) => (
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
      {bot.proposals.map((p) => (
        <div key={p.id} className="flex flex-col gap-2" data-testid={`bot-proposal-${p.id}`}>
          <span className="text-body">{t('ui.BotsOverlay.sopProposal', { time: fmtTs(p.at) })}</span>
          {/* the whole text the Bot proposes: what is accepted is what is shown */}
          <pre className="font-mono text-small whitespace-pre-wrap rounded-md border border-[var(--color-border)] p-2 max-h-64 overflow-y-auto">{p.text}</pre>
          <button type="button" className="btn-sm btn-ghost self-start" disabled={busy} data-testid={`bot-accept-proposal-${p.id}`}
            onClick={() => run(() => botsService.accept(bot.id, { id: p.id, sha: p.sha }))}>{t('ui.BotsOverlay.acceptProposal')}</button>
        </div>
      ))}
    </section>
  );
  const loopsCount = loopsOf(bot);
  // what a wake reads: the accepted inputs (the page's answer), not what bot.yaml names
  const inputsHere = bot.accepted.inputs ?? bot.definition.inputs;
  const changedKinds = bot.records_changed ?? [];

  return (
    <div className="flex-1 min-h-0 flex flex-col" data-testid={`bot-page-${bot.id}`} data-page={page}>
      {/* the status, only when the Bot is not simply working (the left list says that) */}
      {bot.status !== 'idle' && (
        <div className="shrink-0 flex items-center gap-2 border-b border-[var(--color-border)] px-6 py-2 text-body" data-testid="bot-status"
          style={{ background: `color-mix(in srgb, var(${STATE_TONE[bot.status] === 'neutral' ? '--color-text' : `--color-status-${STATE_TONE[bot.status]}`}) 8%, transparent)` }}>
          <StatusBadge tone={STATE_TONE[bot.status]} testid="bot-status-badge">{t(`ui.BotsOverlay.state_${bot.status}`)}</StatusBadge>
          <span className="min-w-0 truncate">{verdict}</span>
          {page !== 'settings' && (
            <button type="button" className="btn-sm btn-ghost ml-auto shrink-0" data-testid="bot-status-settings"
              onClick={() => onPage('settings')}>{t('ui.BotsOverlay.goSettings')}</button>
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
        ) : (
          <div className="flex flex-col gap-2">
            <Hint>{t('ui.BotsOverlay.noGoal')}</Hint>
            <textarea className="rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] p-2 text-body" rows={2}
              value={goal} onChange={(e) => setGoal(e.target.value)} aria-label={t('ui.BotsOverlay.goal')} data-testid="bot-goal-input" />
            <button type="button" className="btn-sm btn-primary self-start" disabled={busy || !goal.trim()} data-testid="bot-goal-save"
              onClick={() => run(() => botsService.setGoal(bot.id, goal))}>{t('ui.BotsOverlay.saveGoal')}</button>
          </div>
        )}
        <p className={`text-small ${muted}`}>{t('ui.BotsOverlay.keeps', { keeps: bot.keeps })}</p>
      </section>

      <section className="flex flex-col gap-2" data-testid="bot-measures">
        <SectionLabel>{t('ui.BotsOverlay.measures')}</SectionLabel>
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
                        <Sparkline values={(bot.summary.measures[m] ?? []).map((p) => p.value)} testid={`bot-measure-line-${m}`} />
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
        {report && (
          <p className={`text-small ${muted}`} data-testid="bot-report">
            {t('ui.BotsOverlay.reportWeek', {
              wakes: report.wakes.quiet + report.wakes.done + report.wakes.failed,
              drafts: report.drafts, messages: report.messages, digests: report.digests,
            })}
            {report.wakes.failed > 0 && ` ${t('ui.BotsOverlay.reportFailed', { count: report.wakes.failed })}`}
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

      {isInbox ? (
        // the Inbox stays mounted on the other pages: a draft being edited is kept and its
        // lanes are not fetched again (design 2026-12-01-bots-entry §5, §5A)
        <div hidden={tab !== 'lane'} data-testid="bot-panel-work"
          className={tab === 'lane' ? 'flex-1 min-h-0 flex flex-col' : 'hidden'}>
          <InboxContent close={close} onDispatch={onDispatch} onOpenChannels={onOpenInputs}
            lane={isLane(page) ? page : lastLane} onLane={onPage} navSeq={navSeq}
            loops={{ count: loopsCount, node: loopsCount ? openLoops : <Hint>{t('ui.BotOpenLoops.none')}</Hint> }} />
        </div>
      ) : tab === 'work' && (
        <div className={SCROLL_PANEL} data-testid="bot-panel-work">
          <div className={PANEL_BODY}>
            {waitingCount > 0 && waitingSection}
            {openLoops}
            {wakesSection}
          </div>
        </div>
      )}

      {tab === 'settings' && (
        <div className={SCROLL_PANEL} data-testid="bot-panel-settings">
          <div className={PANEL_BODY}>
          {bot.status !== 'not_started' && (
            // pause / resume: here since the status line shows only when something is off
            <div className="flex items-center gap-3" data-testid="bot-pause">
              <span className="text-body flex-1">{verdict}</span>
              <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid="bot-pause-toggle"
                onClick={() => run(() => botsService.setPaused(bot.id, !resumable))}>
                {resumable ? t('ui.BotsOverlay.resume') : t('ui.BotsOverlay.pause')}
              </button>
            </div>
          )}
          {bot.status === 'changed' && (
            <section className="flex flex-col gap-2 rounded-lg p-3" data-testid="bot-records-changed"
              style={{ background: 'color-mix(in srgb, var(--color-status-error) 8%, transparent)' }}>
              <SectionLabel>{t('ui.BotsOverlay.recordsChanged')}</SectionLabel>
              <p className="text-body">{bot.status_reason}</p>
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
                  <pre className="font-mono text-small whitespace-pre-wrap rounded-md border border-[var(--color-border)] p-2 max-h-64 overflow-y-auto">{bot.accepted_sop ?? '—'}</pre>
                  <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.changedScripts', {
                    scripts: Object.keys(bot.accepted.scripts).join(', ') || '—',
                    inputs: (bot.accepted.inputs ?? []).map((k) => t(`ui.BotsOverlay.input_${k}`, { defaultValue: k })).join(', ') || '—',
                  })}</span>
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
            {(bot.home?.reasons ?? []).map((r) => (
              <span key={r} className="text-small text-[var(--color-status-error)]" data-testid="bot-unmet-need">{r}</span>
            ))}
            {delegated.map(([step, places]) => (
              <span key={step} className={`text-small ${muted}`} data-testid={`bot-delegate-${step}`}>
                {t(`ui.BotsOverlay.delegate_${step}`, { places: places.map((pl) => placeLabel(pl, t)).join(', ') })}
              </span>
            ))}
            {/* the inputs the person accepted, each one taken away here (never the last:
                that is Pause); their channels are on the Inputs page */}
            <ul className="flex flex-col gap-1" data-testid="bot-inputs">
              {inputsHere.map((k) => (
                <li key={k} className="flex items-center gap-3 text-small" data-testid={`bot-input-${k}`}>
                  <span className="min-w-0 flex-1">{t(`ui.BotsOverlay.input_${k}`, { defaultValue: k })}</span>
                  <button type="button" className="btn-sm btn-ghost" disabled={busy || inputsHere.length < 2}
                    title={inputsHere.length < 2 ? t('ui.BotsOverlay.lastInput') : undefined}
                    data-testid={`bot-input-remove-${k}`}
                    onClick={() => run(() => botsService.removeInput(bot.id, k))}>{t('ui.BotsOverlay.removeInput')}</button>
                </li>
              ))}
            </ul>
            {(bot.offers ?? []).includes('calendar') && (
              <div className="flex flex-col gap-1" data-testid="bot-offer-calendar">
                <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.addCalendarHint')}</span>
                <button type="button" className="btn-sm btn-ghost self-start" disabled={busy} data-testid="bot-add-calendar"
                  onClick={() => run(() => botsService.addInput(bot.id, 'calendar'))}>{t('ui.BotsOverlay.addCalendar')}</button>
              </div>
            )}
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
          <div className="flex flex-col gap-1" data-testid="bot-accepted">
            <SectionLabel>{t('ui.BotsOverlay.sop')}</SectionLabel>
            <span className={`text-small ${muted}`}>{bot.accepted.at ? t('ui.BotsOverlay.acceptedAt', { time: fmtTs(bot.accepted.at) }) : t('ui.BotsOverlay.notAccepted')}</span>
            <button type="button" className="btn-sm btn-ghost self-start" disabled={busy} data-testid="bot-accept"
              onClick={() => run(() => botsService.accept(bot.id))}>{t('ui.BotsOverlay.accept')}</button>
          </div>
          </div>
        </div>
      )}
    </div>
  );
}

interface BotsContentProps {
  close: () => void;
  /** Puts an Inbox item into chat (the Inbox Bot's lanes, "拿到聊天里"). */
  onDispatch?: DispatchPrompt;
  /** Open on this Bot and page (a Need You row about a Bot); an unknown Bot is ignored. */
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

export function BotsContent({ close, onDispatch = () => false, target }: BotsContentProps) {
  const { t } = useTranslation();
  const listQ = useQuery(overlayQuery.botsList());
  const bots = useMemo(() => listQ.data ?? [], [listQ.data]);
  const [chosen, setChosen] = useState<string | null>(target?.bot ?? null);
  // the page each Bot was last on, kept when another Bot is chosen; a Need You row's first
  const [pages, setPages] = useState<Record<string, BotPageKey>>(
    target?.bot && target.tab ? { [target.bot]: target.tab } : {});
  // no Inbox Bot yet (it is made when the first conversation channel is connected,
  // core/bots/templates.seed_inbox_bot): the Inbox is still here, on its own, so its
  // channels can be connected
  const inboxBot = bots.some((b) => b.id === INBOX_BOT);
  const known = (x: string | null) => !!x && (x === INPUTS || x === ADD || bots.some((b) => b.id === x)
    || (!inboxBot && x === INBOX_BOT));
  // the Inbox Bot first: opening Bots shows what waits for a reply, as the Inbox did;
  // else the first Bot; with none, the Inbox on its own
  const id = known(chosen) ? chosen! : inboxBot ? INBOX_BOT : bots[0]?.id ?? INBOX_BOT;
  const standaloneInbox = id === INBOX_BOT && !inboxBot;
  const inputsPage = id === INPUTS;
  const addPage = id === ADD;
  const card = bots.find((b) => b.id === id);
  // a draft's page is its enable form (BotDraftPage): no Bot page is read for it
  const draftCard = card?.draft ? card : undefined;
  const detailQ = useQuery({ ...overlayQuery.botDetail(id),
    enabled: !standaloneInbox && !inputsPage && !addPage && !draftCard && !!listQ.data });
  const detail = detailQ.data?.id === id ? detailQ.data : undefined;
  // the Inbox's counts beside its lanes: the query the nav badge reads, only while shown
  const countsQ = useQuery({ ...overlayQuery.inboxCounts(), enabled: id === INBOX_BOT });
  const names = useMemo(() => Object.fromEntries(bots.map((b) => [b.id, b.name])), [bots]);
  const page = resolvePage(pages[id], id === INBOX_BOT, detail ? waitingOf(detail) : 0, detail?.status);
  const setPage = (p: BotPageKey) => setPages((all) => ({ ...all, [id]: p }));
  // each choice the person makes in the left list or the header path, the page shown
  // again included: the Inbox then opens the lane itself (已发, not its 待你批准)
  const [navSeq, setNavSeq] = useState(0);
  const choosePage = (p: BotPageKey) => { setPage(p); setNavSeq((n) => n + 1); };
  const goDefault = (bot: string) => {
    setPages((all) => { const n = { ...all }; delete n[bot]; return n; });
    setNavSeq((n) => n + 1);
  };
  // a Bot whose records changed elsewhere opens where they are looked at and confirmed
  useEffect(() => {
    if (detail?.status === 'changed') setPages((all) => ({ ...all, [detail.id]: 'settings' }));
  }, [detail?.id, detail?.status]);
  // the Inbox's "fix the channel" links open Sources
  const openInputs = () => setChosen(INPUTS);

  const pageLabel = (p: BotPageKey) => (isLane(p) ? t(`ui.InboxOverlay.tabs.${p}`)
    : t(`ui.BotsOverlay.${p === 'decide' ? 'page_decide' : `tab_${p}`}`));
  const crumbs: Crumb[] | null = !listQ.data ? null
    : inputsPage ? [{ label: t('ui.BotsOverlay.inputsPage'), testid: 'bots-crumb-page' }]
    : addPage ? [{ label: t('ui.BotDrafts.addBotTitle'), testid: 'bots-crumb-page' }]
    : draftCard ? [{ label: draftCard.name, testid: 'bots-crumb-bot' }, { label: t('ui.BotDrafts.enable'), testid: 'bots-crumb-page' }]
    : [{ label: standaloneInbox ? t('ui.navTable.inbox') : card?.name ?? id, onClick: () => goDefault(id), testid: 'bots-crumb-bot' },
       { label: pageLabel(page), testid: 'bots-crumb-page' }];
  useOverlayCrumbs(crumbs);

  if (listQ.isError && !listQ.data) {
    return <OverlayError testid="bots-load-error" message={classifyLoadError(listQ.error, 'bots')}
      onRetry={() => { void listQ.refetch(); }} className="mx-auto my-8 max-w-sm" />;
  }
  if (!listQ.data) return <OverlayLoading />;

  // the open Bot's pages (design 2026-12-01-bots-entry §5A)
  const c = countsQ.data;
  const laneCount = (lane: InboxLane): { count?: number; alert?: boolean } => {
    switch (lane) {
      case 'reply': return { count: c?.reply, alert: true };
      case 'aware': return { count: c?.aware };
      case 'loops': return { count: detail ? loopsOf(detail) : undefined };
      case 'sent': return c && c.sends_need_you > 0 ? { count: c.sends_need_you, alert: true } : { count: c?.proposed };
      case 'trend': return { count: c?.trend };
    }
  };
  const pageRows = (): { key: BotPageKey; count?: number; alert?: boolean }[] | null => {
    if (standaloneInbox) return INBOX_LANES.filter((l) => l !== 'loops').map((l) => ({ key: l, ...laneCount(l) }));
    if (draftCard || !card) return null;
    const waiting = detail ? waitingOf(detail) : 0;
    if (id === INBOX_BOT) {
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
            {r.key === 'report' && id === INBOX_BOT && <div className="mx-2.5 my-1 h-px bg-[var(--color-border)]" aria-hidden />}
            <NavPage label={pageLabel(r.key)} count={r.count} alert={r.alert} on={page === r.key}
              onClick={() => choosePage(r.key)} testid={`bots-page-${r.key}`} />
          </div>
        ))}
      </div>
    );
  };

  const item = (key: string, name: string, badge: ReactNode) => (
    <div key={key}>
      <button type="button" onClick={() => setChosen(key)} aria-pressed={key === id}
        aria-expanded={key === INPUTS || key === ADD || bots.find((b) => b.id === key)?.draft ? undefined : key === id}
        aria-controls={key === id && pageRows() ? `bots-pages-${key}` : undefined}
        data-testid={key === INPUTS ? 'bots-item-inputs' : key === ADD ? 'bots-item-add' : `bots-item-${key}`}
        className={`w-full text-left px-4 py-2 flex flex-col gap-0.5 ${key === id && (key === INPUTS || key === ADD || draftCard)
          ? 'bg-[color-mix(in_srgb,var(--color-text)_6%,transparent)]' : ''}`}>
        <span className="text-body font-semibold truncate">{name}</span>
        {badge}
      </button>
      {pagesOf(key)}
    </div>
  );
  const ordered = [...bots.filter((b) => b.id === INBOX_BOT), ...bots.filter((b) => b.id !== INBOX_BOT)];

  return (
    <div className="flex-1 min-h-0 flex relative" data-testid="bots-overlay">
      <nav className="w-56 shrink-0 border-r border-[var(--color-border)] overflow-y-auto py-2" aria-label={t('ui.navTable.bots')}>
        {!inboxBot && item(INBOX_BOT, t('ui.navTable.inbox'), null)}
        {ordered.map((b) => item(b.id, b.name, b.draft
          ? <StatusBadge tone="warning">{t('ui.BotDrafts.draftToEnable')}</StatusBadge>
          : <StatusBadge tone={STATE_TONE[b.status]}>{t(`ui.BotsOverlay.state_${b.status}`)}</StatusBadge>))}
        {bots.length === 0 && <div className="px-4 py-2"><Hint testid="bots-empty">{t('ui.BotsOverlay.empty')}</Hint></div>}
        {item(ADD, t('ui.BotDrafts.addBot'), null)}
        <div className="mt-2 border-t border-[var(--color-border)] pt-2">
          {item(INPUTS, t('ui.BotsOverlay.inputsPage'), <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.inputsPageHint')}</span>)}
        </div>
      </nav>
      <div className="flex-1 min-h-0 flex flex-col">
        {inputsPage ? <BotInputsPane names={names} />
          : addPage ? <BotTemplatesPane onAdded={(made) => setChosen(made)} />
          : draftCard ? <BotDraftPage bot={draftCard} />
          : standaloneInbox ? <InboxContent close={close} onDispatch={onDispatch} onOpenChannels={openInputs}
              lane={isLane(page) ? page : 'reply'} onLane={setPage} navSeq={navSeq} />
          : detailQ.isError && !detail
            ? <div className="px-6 py-5"><OverlayError testid="bot-load-error" message={classifyLoadError(detailQ.error, 'bot')} onRetry={() => { void detailQ.refetch(); }} /></div>
            : detail ? <BotPage bot={detail} close={close} onDispatch={onDispatch} onOpenInputs={openInputs}
                page={page} onPage={setPage} navSeq={navSeq} /> : <OverlayLoading />}
      </div>
    </div>
  );
}
