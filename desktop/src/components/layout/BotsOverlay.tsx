/**
 * BotsOverlay — one page per Bot (design docs/design/2026-11-27-bots.md §9): the agents
 * that answer for one outcome. Work-zone card, after ToDo.
 *
 * The page answers, in order (design-judgment: a card answers a decision). Above three
 * tabs (design 2026-12-01-bots-entry §2), the status; then, one tab at a time:
 * Work = 4, 6, 3 (what waits for me first; the default), Weekly report = 2,
 * Settings = 5 and the rarely changed setup.
 * 1. Is it working, or does it need me? — the status sentence, the one thing that
 *    stands out, with Pause / Resume beside it.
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
 * Policy, the watch list, runtime and the SOP are in the Settings tab: they change rarely.
 * Where the Bot runs is said once under the status, only when that is not simply this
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
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { AxiosError } from 'axios';
import { overlayQuery, invalidateOverlay } from './overlayQueries';
import { OverlayEmpty, OverlayError, OverlayLoading } from './OverlayState';
import { fmtTs } from './overlayShell';
import { SectionLabel, StatusBadge, Hint, Tabs, tableHeadClass, type Tone } from '../overlay';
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
  idle: 'success', paused: 'neutral', failing: 'error', not_started: 'warning',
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

/** Every Bot's page has these three tabs (design 2026-12-01-bots-entry §2). */
const BOT_TABS = ['work', 'report', 'settings'] as const;
type BotTab = typeof BOT_TABS[number];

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

function BotPage({ bot }: { bot: BotDetail }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<BotTab>('work');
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
  // what waits for the person: counted on the work tab's label, shown first in it
  const waitingCount = waiting.length + bot.proposals.length;
  const report = bot.report;
  // the weekly table as the backend built it (the definition's measures first, then every
  // other measure the ledger records); the page computes nothing
  const rows = report?.rows ?? [];
  const runsAt = bot.home?.accepted ? bot.home.runs_at : null;
  const showRunsAt = !!runsAt && (runsAt !== 'local' || bot.runtime !== 'local');
  const delegated = Object.entries(bot.delegate ?? {});

  return (
    <div className="flex flex-col gap-7 max-w-3xl" data-testid={`bot-page-${bot.id}`}>
      <header className="flex items-start gap-4">
        <div className="flex-1 min-w-0 flex flex-col gap-1.5">
          <h3 className="text-title font-semibold truncate">{bot.name}</h3>
          <div className="flex items-center gap-2 text-body" data-testid="bot-status">
            <StatusBadge tone={STATE_TONE[bot.status]} testid="bot-status-badge">{t(`ui.BotsOverlay.state_${bot.status}`)}</StatusBadge>
            <span className="text-body">{verdict}</span>
          </div>
          {showRunsAt && (
            <span className={`text-small ${muted}`} data-testid="bot-runs-at">{t('ui.BotsOverlay.runsAt', { place: placeLabel(runsAt, t) })}</span>
          )}
        </div>
        {bot.status !== 'not_started' && (
          <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid="bot-pause-toggle"
            onClick={() => run(() => botsService.setPaused(bot.id, !resumable))}>
            {resumable ? t('ui.BotsOverlay.resume') : t('ui.BotsOverlay.pause')}
          </button>
        )}
      </header>
      {error && <div className="text-small text-[var(--color-status-error)]" role="alert" data-testid="bot-error">{error}</div>}

      <Tabs label={t('ui.BotsOverlay.tabsLabel')} value={tab} onChange={setTab} controls={`bot-panel-${bot.id}`}
        items={BOT_TABS.map((k) => ({ key: k, label: t(`ui.BotsOverlay.tab_${k}`), testid: `bot-tab-${k}`,
          count: k === 'work' && waitingCount > 0 ? waitingCount : undefined, tone: 'alert' as const }))} />

      {tab === 'report' && (
      <div role="tabpanel" id={`bot-panel-${bot.id}`} className="flex flex-col gap-7" data-testid="bot-panel-report">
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
      )}

      {tab === 'work' && (
      <div role="tabpanel" id={`bot-panel-${bot.id}`} className="flex flex-col gap-7" data-testid="bot-panel-work">
      {waitingCount > 0 && (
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
      )}

      <BotOpenLoops loops={bot.open_loops} busy={busy}
        onClose={(item) => { void run(() => botsService.closeLoop(bot.id, item)); }} />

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

      </div>
      )}

      {tab === 'settings' && (
        <div role="tabpanel" id={`bot-panel-${bot.id}`} className="flex flex-col gap-7" data-testid="bot-panel-settings">
          <BotReplyClasses classes={bot.reply_classes} sends={bot.auto_sends} busy={busy}
            onDemote={(classId, why, send) => { void run(() => botsService.demoteClass(bot.id, classId, why, send)); }} />
          <div className="flex flex-col gap-1" data-testid="bot-runtime">
            <SectionLabel>{t('ui.BotsOverlay.runtime')}</SectionLabel>
            <span className="font-mono text-small">{bot.runtime || '—'}</span>
            {(bot.home?.reasons ?? []).map((r) => (
              <span key={r} className="text-small text-[var(--color-status-error)]" data-testid="bot-unmet-need">{r}</span>
            ))}
            {delegated.map(([step, places]) => (
              <span key={step} className={`text-small ${muted}`} data-testid={`bot-delegate-${step}`}>
                {t(`ui.BotsOverlay.delegate_${step}`, { places: places.map((pl) => placeLabel(pl, t)).join(', ') })}
              </span>
            ))}
            <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.inputs', { inputs: bot.definition.inputs.join(', ') })}</span>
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
      )}
    </div>
  );
}

export function BotsContent(_: { close: () => void }) {
  const { t } = useTranslation();
  const listQ = useQuery(overlayQuery.botsList());
  const bots = useMemo(() => listQ.data ?? [], [listQ.data]);
  const [chosen, setChosen] = useState<string | null>(null);
  const id = chosen && bots.some((b) => b.id === chosen) ? chosen : bots[0]?.id ?? null;
  const detailQ = useQuery({ ...overlayQuery.botDetail(id ?? ''), enabled: !!id });

  if (listQ.isError && !listQ.data) {
    return <OverlayError testid="bots-load-error" message={classifyLoadError(listQ.error, 'bots')}
      onRetry={() => { void listQ.refetch(); }} className="mx-auto my-8 max-w-sm" />;
  }
  if (!listQ.data) return <OverlayLoading />;
  if (bots.length === 0) return <OverlayEmpty icon="smart_toy" testid="bots-empty">{t('ui.BotsOverlay.empty')}</OverlayEmpty>;

  return (
    <div className="flex-1 min-h-0 flex relative" data-testid="bots-overlay">
      {bots.length > 1 && (
        <nav className="w-56 shrink-0 border-r border-[var(--color-border)] overflow-y-auto py-2" aria-label={t('ui.navTable.bots')}>
          {bots.map((b) => (
            <button key={b.id} type="button" onClick={() => setChosen(b.id)} aria-pressed={b.id === id}
              data-testid={`bots-item-${b.id}`}
              className={`w-full text-left px-4 py-2 flex flex-col gap-0.5 ${b.id === id ? 'bg-[color-mix(in_srgb,var(--color-text)_6%,transparent)]' : ''}`}>
              <span className="text-body font-semibold truncate">{b.name}</span>
              <StatusBadge tone={STATE_TONE[b.status]}>{t(`ui.BotsOverlay.state_${b.status}`)}</StatusBadge>
            </button>
          ))}
        </nav>
      )}
      <div className="flex-1 min-h-0 overflow-y-auto px-6 py-5">
        {detailQ.isError && !detailQ.data
          ? <OverlayError testid="bot-load-error" message={classifyLoadError(detailQ.error, 'bot')} onRetry={() => { void detailQ.refetch(); }} />
          : detailQ.data ? <BotPage bot={detailQ.data} /> : <OverlayLoading />}
      </div>
    </div>
  );
}
