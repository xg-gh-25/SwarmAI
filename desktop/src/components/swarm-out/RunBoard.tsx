/**
 * RunBoard — the run view of the Swarm Out panel (design: Knowledge/Mockups/
 * 2026-11-23-swarm-out-dashboard-redesign-v6.html, the Run view).
 *
 * Two parts, nothing else, counted in pieces of work (design
 * docs/design/2026-11-30-runs-grouped-by-plan.md §4.3: a group or a loose run is one):
 *  - Running: every run not settled yet, as pieces (runGroups.boardPieces): the runs of
 *    one plan or one Swarm Run are one group (RunGroup: a quiet frame around today's
 *    cards, the plan document adding only dependencies and packages not sent), a run of
 *    neither is a piece of its own; what waits on the person first. There is no separate
 *    "needs you" list: a run that needs the person says so on its own card (an amber
 *    border and pill, the station it waits at, and the question itself to answer there,
 *    or "Open card" for what is decided on the run's big card; a run whose agent was woken
 *    three times about it and moved nothing, ``stuck``, says so there). A question whose session
 *    is none of the listed runs sits at the top.
 *  - Recently done: the pieces of work that ended in the last 72 hours, as one list, the
 *    latest to end first (runGroups ``done``): a loose run is its done row; a done plan is
 *    the piece of work across all its waves: of one package, that run's done row; of two
 *    or more, one row "✓ <plan> · N runs · <end>" that opens in place to its packages'
 *    lines (RunGroup.DonePlanRow; which ones are open is kept in memory). Older ones are
 *    in the history.
 * Every card and row names its Brain · Project Agent, where it ran (EC2 or AgentCore and
 * the Hive's name: where.runWhere), its start time and its minutes, each saying what it
 * measures (where.stamp, where.runTime: running, worked and waited on whom). A card
 * shows the run's place on the dispatch track (track.dispatchTrack: five stations, a
 * pipeline task's live stage under "on Hive") and what its agent is doing now (live_now).
 * A card and a row say how the run's session ended (its recorded ``end``) and, while it
 * is not settled, what still holds it (``settle.why_not``: runCard.EndLine).
 * A click opens the run's big card (RunOverlay), where every command is.
 *
 * Two scopes. ``all`` (the Swarm Out panel): every run, as above. ``session`` (a chat
 * tab's Canvas Runs tab; design "the runs this session dispatched, visible in the
 * dispatching tab" r2 §3): only the runs ``sessionId`` answers for now (runsPoll.answersFor)
 * and the asks of their Hive sessions (runsPoll.sessionScope), no questions of other
 * sessions, and a footer pointing to Swarm Out; the cards, rows and big card are the
 * same. Both scopes have the verdict line on top (how many pieces wait on the person, how
 * many Swarm follows); the plans read are the session's own (GET /swarm-out/plans by the
 * plan's owner) in a chat tab, every plan of this person (``scope=all``) in the panel. A
 * card waits on the person exactly when runReview.waitsOnPerson says so, in both scopes.
 * The answer comes from Swarm Out's one shared runs poll (live.useRuns), or from the
 * caller (``source``) that already reads it.
 *
 * Motion (index.css "Swarm Out board"): a running card's dot breathes slowly (nothing else
 * loops), a card that needs the person glows a few times, a card or row that arrives
 * after the first load slides in. Everything a Hive wrote is plain text.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type SwarmOutAsk, type SwarmOutFleet, type SwarmOutRun, type SwarmOutRuns } from '../../services/swarmOut';
import { openSwarmOutSettings } from '../common/settingsEvents';
import { agentFacts, errorLabel, useRuns, when } from './live';
import { sessionScope } from './runsPoll';
import { useOpenRun } from './openSession';
import { RunOverlay } from './RunOverlay';
import { actionOf, asksOf, boardParts, stageLabel, stageOf, taskTag } from './runReview';
import { SwarmOutWaitCard } from './SwarmOutWaitCard';
import { EndLine } from './runCard';
import { TONE_VAR } from './tone';
import { CHIP_COLOR, DISPATCH_STATIONS, dispatchTrack, type ChipKind } from './track';
import { waitingUnasked } from './useSwarmOutActivity';
import { carrierLabelKey, minutesText, namedInFleet, runTime, runWhere, stamp, waitText } from './where';
import { outcomeOf, personSteps } from './historyStats';
import { usePlans } from './PlanView';
import { boardPieces, stripWp, type BoardPieces } from './runGroups';
import { AfterAndMark, DonePlanRow, Line, RunGroupView, WpChip } from './RunGroup';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';
/** the agent's colour (the "agent holds it" pill, a chat tab's runs mark) */
export const AGENT_COLOR = 'var(--line-judge)';

/** The ids that appeared after the first answer, for ~1.6 s (the arrival animation). */
function useFresh(ids: string[], loaded: boolean): Set<string> {
  const seen = useRef<Set<string> | null>(null);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const key = ids.join(',');
  useEffect(() => {
    if (!loaded) return undefined;
    if (seen.current === null) { seen.current = new Set(ids); return undefined; }
    const now = ids.filter((id) => !seen.current!.has(id));
    ids.forEach((id) => seen.current!.add(id));
    if (now.length === 0) { setFresh((f) => (f.size ? new Set() : f)); return undefined; }
    setFresh(new Set(now));
    const timer = window.setTimeout(() => setFresh(new Set()), 1600);
    return () => window.clearTimeout(timer);
    // the ids, joined, are the dependency
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, loaded]);
  return fresh;
}

/** A number that pops when it changes. */
function Count({ n, testId }: { n: number; testId?: string }) {
  const [bump, setBump] = useState(0);
  const prev = useRef(n);
  useEffect(() => { if (prev.current !== n) { prev.current = n; setBump((b) => b + 1); } }, [n]);
  return (
    <span key={bump} data-testid={testId}
      className={`inline-block min-w-[18px] px-1.5 rounded-full bg-[var(--color-bg-chrome)] text-center tabular-nums text-[var(--color-text-secondary)] ${bump ? 'so-bump' : ''}`}>{n}</span>
  );
}

function SectionHead({ title, count, right }: { title: string; count: number; right?: React.ReactNode }) {
  return (
    <div className="flex items-baseline gap-2 mb-2.5 text-meta font-semibold tracking-[0.06em] text-[var(--color-text-muted)]">
      <span>{title}</span><Count n={count} />
      {right && <span className="ml-auto font-normal tracking-normal">{right}</span>}
    </div>
  );
}

/** "EC2", "AgentCore" or "SSH" and the Hive's name. */
export function WhereTag({ r, fleet }: { r: SwarmOutRun; fleet: SwarmOutFleet | null }) {
  const { t } = useTranslation();
  const w = runWhere(r, fleet);
  const ac = w.carrier === 'agentcore';
  return (
    <span className="inline-flex items-center gap-1.5 min-w-0" data-testid="so-where" data-carrier={w.carrier}>
      <span className="px-1.5 rounded text-[10.5px] leading-[15px] font-semibold whitespace-nowrap"
        style={ac
          ? { color: 'var(--color-zone-work)', background: 'color-mix(in srgb, var(--color-zone-work) 12%, transparent)', boxShadow: 'inset 0 0 0 1px color-mix(in srgb, var(--color-zone-work) 30%, transparent)' }
          : { color: 'var(--color-text-secondary)', background: 'var(--color-bg-chrome)', boxShadow: 'inset 0 0 0 1px var(--color-border)' }}>
        {t(carrierLabelKey(w.carrier))}
      </span>
      <span className="truncate text-[var(--color-text-secondary)]" title={w.raw} data-testid="so-where-name">{w.name}</span>
    </span>
  );
}

/** Brain · Project Agent, then where it ran. */
export function RunMeta({ r, fleet }: { r: SwarmOutRun; fleet: SwarmOutFleet | null }) {
  const f = agentFacts(r);
  return (
    <div className={`flex flex-wrap items-center gap-x-3.5 gap-y-1 text-small ${muted} min-w-0`}>
      <span className="min-w-0 truncate" title={f.title} data-testid="so-brain">
        <b className={`font-semibold ${f.none ? muted : 'text-[var(--color-text)]'}`}>{f.brain}</b>{f.none ? '' : ` · ${f.agent}`}
      </span>
      <WhereTag r={r} fleet={fleet} />
    </div>
  );
}

/** "11/23 14:02 · Worked 18 min · waiting on agent 2 h": when it started and its minutes,
 *  each named for what it measures (where.runTime). */
export function StartAndTime({ r, now, asks = [], stacked = false }: { r: SwarmOutRun; now: number; asks?: SwarmOutAsk[]; stacked?: boolean }) {
  const { t } = useTranslation();
  const rt = runTime(r, now, asks);
  const strong = 'font-semibold text-[var(--color-text-secondary)]';
  const sep = <span className={dim}> · </span>;
  const worked = rt.phase === 'running' ? null : (
    <>
      <b className={strong}>{t(rt.partial ? 'swarmOut.board.time.workedAtLeast' : 'swarmOut.board.time.worked', { min: minutesText(rt.worked) })}</b>
      {rt.rounds > 1 && <>{sep}{t('swarmOut.board.time.rounds', { count: rt.rounds })}</>}
    </>
  );
  return (
    <span className={`inline-flex ${stacked ? 'flex-col items-end' : 'items-baseline gap-1.5'} text-small whitespace-nowrap tabular-nums ${muted}`}
      data-testid="so-when">
      <span>{stamp(r.sent_at)}</span>
      {!stacked && <span className={dim}>·</span>}
      <span data-testid="so-time" data-phase={rt.phase}>
        {rt.phase === 'running'
          ? <b className={strong}>{t('swarmOut.board.time.running', { min: minutesText(rt.min) })}</b>
          : worked}
        {rt.phase === 'waiting' && (
          <>{sep}<span style={rt.who === 'person' ? { color: TONE_VAR.attention } : undefined}>
            {t(rt.who === 'person' ? 'swarmOut.board.time.waitYou' : 'swarmOut.board.time.waitAgent', { dur: waitText(rt.waited) })}
          </span></>
        )}
      </span>
    </span>
  );
}

/** The five stations, the passed ones filled, the current one ringed with a flowing
 *  segment after it; a pipeline task names its live stage under "on Hive". */
function Track({ r, kind, at, attempt }: { r: SwarmOutRun; kind: ChipKind; at: typeof DISPATCH_STATIONS[number]; attempt?: number }) {
  const { t } = useTranslation();
  const idx = DISPATCH_STATIONS.indexOf(at);
  const c = CHIP_COLOR[kind];
  const live = r.state === 'running' ? r.live_stage : null;
  const tag = taskTag(r);
  const subOf = (i: number): string | null => {
    if (i !== idx) return null;
    if (kind === 'you') return tag?.text ?? t('swarmOut.board.waitsYou');
    if (kind === 'judge') return t('swarmOut.board.agentAt');
    if (at === 'on_hive') {
      if (live?.stage) {
        const n = live.stages.indexOf(live.stage);
        return n >= 0 && live.stages.length ? `${live.stage.toUpperCase()} ${n + 1}/${live.stages.length}` : live.stage.toUpperCase();
      }
      return r.project_agent?.execution ?? null;
    }
    return null;
  };
  return (
    <ol className="grid grid-cols-5 mt-3.5 m-0 p-0 list-none" style={{ ['--so-c' as string]: c }} data-testid="so-track" data-at={at} data-kind={kind}>
      {DISPATCH_STATIONS.map((s, i) => {
        const passed = i < idx;
        const here = i === idx;
        const sub = subOf(i);
        // a package sent again: which attempt this is, after the live stage (never in the
        // title, which a narrow column cuts)
        const nth = here && attempt && attempt > 1 ? t('swarmOut.group.attempt', { n: attempt }) : null;
        return (
          <li key={s} className="relative pt-5 min-w-0" data-testid="so-station" data-state={here ? 'here' : passed ? 'passed' : 'ahead'}
            aria-current={here ? 'step' : undefined}>
            {i < DISPATCH_STATIONS.length - 1 && (
              <span aria-hidden className={`absolute top-[5px] left-[14px] right-[2px] h-[2px] rounded-sm ${here ? 'so-flow' : ''}`}
                style={{ background: passed ? `color-mix(in srgb, ${c} 45%, transparent)` : 'var(--color-border)' }} />
            )}
            <span aria-hidden className="absolute top-0 left-0 w-3 h-3 rounded-full"
              style={here ? { background: c, boxShadow: `0 0 0 4px color-mix(in srgb, ${c} 20%, transparent)` }
                : passed ? { background: `color-mix(in srgb, ${c} 55%, transparent)` }
                  : { background: 'var(--color-bg)', boxShadow: 'inset 0 0 0 2px var(--color-border)' }} />
            <div className={`text-meta truncate ${here ? 'font-semibold' : passed ? muted : dim}`} style={here ? { color: c } : undefined}>
              {t(`swarmOut.track.${s}`)}<span className="sr-only"> · {t(here ? 'swarmOut.board.stationHere' : passed ? 'swarmOut.board.stationPassed' : 'swarmOut.board.stationAhead')}</span>
            </div>
            {(sub || nth) && <div className="text-meta truncate tabular-nums text-[var(--color-text-secondary)]" data-testid="so-station-sub">
              {sub}{nth && <span className={muted} data-testid="so-attempt">{sub ? ' · ' : ''}{nth}</span>}</div>}
          </li>
        );
      })}
    </ol>
  );
}

function StopButton({ r, onDone }: { r: SwarmOutRun; onDone: () => void }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <button type="button" disabled={busy} data-testid="so-stop"
      className="btn-sm border border-transparent hover:border-[var(--color-border)] disabled:opacity-50"
      style={{ color: TONE_VAR.error }}
      title={failed ? t('swarmOut.review.stopFailed') : t('swarmOut.review.cmd.stop.does')}
      onClick={(e) => {
        e.stopPropagation();
        setBusy(true); setFailed(false);
        swarmOutService.stop(r.dispatch_id).then(onDone).catch(() => setFailed(true)).finally(() => setBusy(false));
      }}>■ {t('swarmOut.review.cmd.stop.name')}</button>
  );
}

function OpenSessionButton({ r }: { r: SwarmOutRun }) {
  const { t } = useTranslation();
  const open = useOpenRun(r);
  if (!open || !actionOf(r, 'open_session')) return null;
  return (
    <button type="button" data-testid="so-open-session"
      className="btn-sm border border-[var(--color-border)] text-[var(--color-text-secondary)] hover:bg-[var(--color-hover)]"
      title={t('swarmOut.hiveTab.open', { title: r.title })}
      onClick={(e) => { e.stopPropagation(); open(); }}>{t('swarmOut.board.openSession')} ↗</button>
  );
}

/** A package's card in its group: its id, what it waits for, the marks, which attempt. */
export interface CardHead { wp: string; after?: string[]; early?: string[]; closedLater?: string[]; attempt?: number }

/** One run that is not settled. In a group (``head``) the title starts with the package's
 *  id and ends with what it waits for, and the live stage says which attempt it is; the
 *  card is otherwise the same. */
function RunningCard({ r, asks, fleet, now, fresh, needsYou, follows, onOpen, onReload, head }: {
  r: SwarmOutRun; asks: SwarmOutAsk[]; fleet: SwarmOutFleet | null; now: number; fresh: boolean;
  /** the run waits on the person (runReview.waitsOnPerson, as sections() put it) */
  needsYou: boolean;
  /** say "Swarm follows it" on a run its dispatching agent answers for (session scope) */
  follows?: boolean;
  onOpen: () => void; onReload: () => void;
  head?: CardHead;
}) {
  const { t } = useTranslation();
  const { at, kind } = dispatchTrack(r);
  // one answer: the track's chip follows waitsOnPerson too (track.dispatchTrack)
  const you = needsYou;
  const tag = taskTag(r);
  const own = you ? asksOf(r, asks) : [];
  const nowLine = r.state === 'running' ? r.live_now : null;
  const dot = you ? TONE_VAR.attention : kind === 'judge' ? 'var(--line-judge)' : kind === 'stop' ? TONE_VAR.error : TONE_VAR.busy;
  return (
    // a click anywhere opens the big card; the title is the keyboard's way in (the card
    // holds buttons of its own, so it is not itself a button)
    <div onClick={onOpen}
      className={`so-card so-card--click relative overflow-hidden rounded-xl border bg-[var(--color-card)] px-4 py-3.5 cursor-pointer min-w-0 ${you ? 'so-card--you' : ''} ${fresh ? 'so-enter' : ''}`}
      style={{ borderColor: you ? 'color-mix(in srgb, var(--color-status-warning) 55%, var(--color-border))' : 'var(--color-border)' }}
      data-testid="so-run-card" data-id={r.dispatch_id} data-kind={kind}>
      {/* wraps: in a narrow dashboard the start time and minutes go under the title
          instead of squeezing it to nothing */}
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 min-w-0">
        <span aria-hidden className="so-live w-2 h-2 rounded-full flex-none" style={{ background: dot }} />
        {/* up to two lines: one line beside the start time cut most titles to a few
            characters in a narrow dashboard */}
        <button type="button" className="flex-1 basis-[12rem] min-w-0 line-clamp-2 break-words text-left text-heading font-semibold hover:underline" title={r.title}
          aria-haspopup="dialog" data-testid="so-run-title" onClick={(e) => { e.stopPropagation(); onOpen(); }}>
          {head ? <><WpChip wp={head.wp} /> {stripWp(r.title, head.wp)}<AfterAndMark after={head.after} early={head.early} closedLater={head.closedLater} /></> : r.title}</button>
        {you && <span className="so-pop text-meta font-semibold px-2 py-0.5 rounded-full text-white whitespace-nowrap"
          style={{ background: TONE_VAR.attention }} data-testid="so-you-pill">{tag?.text ?? t('swarmOut.board.waitsYou')}</span>}
        {!you && kind === 'judge' && <span className="text-meta font-semibold px-2 py-0.5 rounded-full whitespace-nowrap"
          style={{ color: AGENT_COLOR, background: `color-mix(in srgb, ${AGENT_COLOR} 13%, transparent)` }}>{t('swarmOut.board.agentHolds')}</span>}
        {!you && kind !== 'judge' && follows && r.needs_person === false && <span className="text-meta font-semibold px-2 py-0.5 rounded-full whitespace-nowrap"
          data-testid="so-follow-pill"
          style={{ color: AGENT_COLOR, background: `color-mix(in srgb, ${AGENT_COLOR} 13%, transparent)` }}>{t('sessionRuns.follows')}</span>}
        <span className="ml-auto min-w-0 max-w-full"><StartAndTime r={r} now={now} asks={asks} /></span>
      </div>
      <div className="mt-1.5 flex items-center gap-2 min-w-0">
        <div className="flex-1 min-w-0"><RunMeta r={r} fleet={fleet} /></div>
        {/* in the flow of this row, never over the answer below; a run that waits on the
            person is answered, not stopped, from here */}
        <div className="so-hover flex items-center gap-1.5 flex-none" data-testid="so-card-actions">
          {!you && r.state === 'running' && actionOf(r, 'stop') && <StopButton r={r} onDone={onReload} />}
          <OpenSessionButton r={r} />
        </div>
      </div>
      <Track r={r} kind={kind} at={at} attempt={head?.attempt} />
      <EndLine r={r} testId="so-card" className="mt-2.5" />
      {own.length > 0 ? (
        // the question itself, answered here (the chat's own card)
        <div className="mt-3 flex flex-col gap-2 cursor-default" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}
          role="presentation" data-testid="so-card-asks">
          {r.stuck && <p className="text-body" data-testid="so-card-stuck">{t('swarmOut.board.stuck')}</p>}
          {own.map((a) => <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={onReload} />)}
        </div>
      ) : you ? (
        <div className="mt-3 flex items-center gap-2 px-3 py-2.5 rounded-lg text-body"
          style={{ background: 'color-mix(in srgb, var(--color-status-warning) 8%, transparent)' }} data-testid="so-card-decide">
          {/* a run its agent was woken about three times and moved nothing: said once, plainly */}
          <span className="flex-1 min-w-0" data-testid={r.stuck ? 'so-card-stuck' : undefined}>{r.stuck ? t('swarmOut.board.stuck')
            : r.why ? stageLabel(stageOf(r), r.why) : (tag?.text ?? t('swarmOut.board.waitsYou'))}</span>
          <button type="button" className="btn-sm font-semibold text-white" style={{ background: TONE_VAR.attention }}
            onClick={(e) => { e.stopPropagation(); onOpen(); }}>{t('swarmOut.board.openCard')}</button>
        </div>
      ) : nowLine && (nowLine.tool || nowLine.text) ? (
        <div className="mt-3 pt-2.5 border-t border-dashed border-[var(--color-border)] flex gap-2 items-baseline font-mono text-meta min-w-0 text-[var(--color-text-muted)]"
          data-testid="so-now" title={nowLine.object ?? nowLine.text ?? undefined}>
          {nowLine.tool && <b className="font-semibold text-[var(--color-text-secondary)] min-w-[36px]">{nowLine.tool}</b>}
          <span className="truncate">{nowLine.tool ? nowLine.object ?? '' : nowLine.text}</span>
        </div>
      ) : null}
    </div>
  );
}

/** One run that ended: in the last 72 hours here, any of the range in the history
 *  (which adds its cost under the time). */
export function DoneRow({ r, fleet, now, fresh = false, compact, onOpen, cost }: {
  r: SwarmOutRun; fleet: SwarmOutFleet | null; now: number; fresh?: boolean; compact: boolean; onOpen: () => void;
  cost?: string | null;
}) {
  const { t } = useTranslation();
  const o = outcomeOf(r);
  const steps = personSteps(r) ?? 0;
  const mark = o === 'ok' ? { c: TONE_VAR.ok, s: '✓' } : o === 'warn' ? { c: TONE_VAR.attention, s: '!' }
    : o === 'open' ? { c: TONE_VAR.busy, s: '●' } : { c: 'var(--color-text-dim)', s: '–' };
  const stage = stageOf(r);
  return (
    <div role="button" tabIndex={0} aria-haspopup="dialog" onClick={onOpen} data-title={r.title}
      onKeyDown={(e) => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); onOpen(); } }}
      className={`relative grid grid-cols-[18px_minmax(0,1fr)_auto] gap-x-3 items-center px-2.5 py-2 -mx-2.5 rounded-lg cursor-pointer hover:bg-[var(--color-hover)] ${fresh ? 'so-fresh' : ''}`}
      data-testid="so-done-row" data-outcome={o}>
      <span aria-hidden className="w-[18px] h-[18px] rounded-full grid place-items-center text-meta font-semibold"
        style={{ color: mark.c, background: `color-mix(in srgb, ${mark.c} 12%, transparent)` }}>{mark.s}</span>
      <span className="sr-only">{o === 'ok' ? t('swarmOut.hist.ok') : o === 'open' ? t('swarmOut.hist.open') : stageLabel(stage, r.why)}</span>
      <div className="min-w-0">
        <div className={`text-body truncate ${o === 'off' ? muted : ''}`} title={r.title}>
          {r.title}
          {o !== 'ok' && <span className={`text-small ${dim}`}> · {stageLabel(stage, r.why)}</span>}
          {steps > 0 && <span className="text-small" style={{ color: TONE_VAR.attention }}> · {t('swarmOut.review.autonomy.steppedIn', { count: steps })}</span>}
        </div>
        <div className="mt-px"><RunMeta r={r} fleet={fleet} /></div>
        <EndLine r={r} testId="so-done" className="mt-px" />
      </div>
      <div className="flex flex-col items-end">
        <StartAndTime r={r} now={now} stacked={compact} />
        {cost != null && <span className={`text-meta tabular-nums ${dim}`} data-testid="so-cost">{cost}</span>}
      </div>
    </div>
  );
}

/** What the board reads: the runs answer, whether its last poll failed, and how to ask
 *  again (live.useRuns' shape). */
export interface RunsSource {
  data: SwarmOutRuns | null;
  failed: boolean;
  reload: () => void;
}

/** The board's one line on top, in pieces of work (a group or a loose run is one;
 *  runGroups.boardPieces): how many wait on the person (runReview.waitsOnPerson on one of
 *  their runs), how many Swarm follows (no wait on the person, every live run answered
 *  for by its session: ``needs_person`` false, the "Swarm follows it" pill's rule), and how
 *  many others run with no live session answering for them (said plainly, never
 *  "followed"). */
function Verdict({ counts, session }: { counts: BoardPieces['counts']; session: boolean }) {
  const { t } = useTranslation();
  const { you, follows, others } = counts;
  const main = you > 0
    ? (follows > 0 ? t('sessionRuns.verdictYouRest', { count: you, rest: follows }) : t('sessionRuns.verdictYou', { count: you }))
    : follows > 0 ? t('sessionRuns.verdictRunning', { count: follows }) : null;
  const rest = others > 0 ? t('sessionRuns.verdictOther', { count: others }) : null;
  const text = [main, rest].filter(Boolean).join(' · ') || t(session ? 'sessionRuns.verdictNone' : 'sessionRuns.verdictNoneAll');
  return (
    <div className="mb-4 text-body font-semibold" data-testid="so-session-verdict" data-you={you}
      data-follows={follows} data-others={others}
      style={{ color: you > 0 ? TONE_VAR.attention : follows > 0 ? AGENT_COLOR : 'var(--color-text-muted)' }}>{text}</div>
  );
}

export function RunBoard({ hidden = false, fleet = null, now, compact = false, source, scope = 'all', sessionId = null, onShowAll }: {
  hidden?: boolean; fleet?: SwarmOutFleet | null; now?: number; compact?: boolean;
  /** the runs answer from the caller (it reads the shared poll itself); absent: the board reads it */
  source?: RunsSource;
  /** ``session``: only the runs ``sessionId`` dispatched (see the header) */
  scope?: 'all' | 'session';
  sessionId?: string | null;
  /** session scope: the footer's way to everything in Swarm Out */
  onShowAll?: () => void;
}) {
  const { t } = useTranslation();
  const own = useRuns(hidden || !!source);
  const { data: all, failed, reload } = source ?? own;
  const session = scope === 'session';
  const data = useMemo(() => (session ? sessionScope(all, sessionId) : all), [session, all, sessionId]);
  const at = now ?? Date.now();
  const runs = useMemo(() => data?.runs ?? [], [data]);
  const asks = useMemo(() => data?.asks ?? [], [data]);
  const answered = data?.answered ?? [];
  // the cards and rows (runReview.boardParts: the same split a chat tab's runs mark counts)
  const { live, recent, you: youIds } = boardParts(runs, asks, at);
  // a question of no listed run, answered at the top; one the Hive refused, or that never
  // reached here, is handled on the Hive's own page (its sign-in is in the settings).
  // The session board has none of the first: sessionScope keeps only its own runs' asks.
  const listed = new Set(runs.filter((r) => r.session_id).map((r) => `${r.hive_id}/${r.session_id}`));
  const mine = (a: SwarmOutAsk) => listed.has(`${a.hive_id}/${a.session_id}`);
  const loose = [...asks.filter((a) => !a.refused && !mine(a)), ...answered.filter((a) => !mine(a))];
  const refused = asks.filter((a) => a.refused && !mine(a));
  const unasked = data ? waitingUnasked(data) : [];
  const loaded = !!data;
  const freshLive = useFresh(live.map((r) => r.dispatch_id), loaded);
  const freshDone = useFresh(recent.map((r) => r.dispatch_id), loaded);
  // the big card: which run, and the order it walks (frozen when it opened)
  const [open, setOpen] = useState<{ id: string; order: string[] } | null>(null);
  // the plan documents of this scope (the session's own in a chat tab, every plan of this
  // person in the Swarm Out panel): they only add what the rows do not have
  const plans = usePlans(session ? { session: sessionId } : { scope: 'all' }, !hidden);
  const every = all?.runs;
  // the pieces of work (runGroups.boardPieces), from the same split each render
  const pieces = boardPieces({ live, recent, you: youIds, all: every ?? [], plans, asks });
  const openRun = (id: string, order: string[]) => setOpen({ id, order });
  // the done plans opened in Recently done (in memory, per plan)
  const [openPlans, setOpenPlans] = useState<Set<string>>(() => new Set());
  const togglePlan = (id: string) => setOpenPlans((s) => {
    const n = new Set(s);
    if (n.has(id)) n.delete(id); else n.add(id);
    return n;
  });
  const doneOrder = pieces.recent.map((x) => x.dispatch_id);
  return (
    <div data-testid="so-run-board" data-scope={scope}>
      {failed && <div className={`text-small mb-2 ${muted}`}>{t('swarmOut.runsUnreadable')}</div>}
      {(data?.errors ?? []).map((e) => <div key={e} className="text-small mb-1" style={{ color: TONE_VAR.attention }}>{errorLabel(e)}</div>)}
      {/* the board's one verdict, in pieces of work (the section head does not repeat it) */}
      {loaded && <Verdict counts={pieces.counts} session={session} />}

      <section data-testid="so-running">
        <SectionHead title={t('swarmOut.board.running')} count={pieces.counts.running + loose.length} />
        {loose.length > 0 && (
          <div className="flex flex-col gap-2 mb-2.5" data-testid="so-loose">
            {loose.map((a) => (
              <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={reload}
                source={<><span title={namedInFleet(a.hive, fleet).raw}>{namedInFleet(a.hive, fleet).name}</span> · <span data-testid="swarm-out-ask-source">{a.dispatch_title
                  ?? (a.possible_dispatch_title ? t('swarmOut.ask.maybe', { title: a.possible_dispatch_title }) : t('swarmOut.ask.otherSession'))}</span>{a.asked_at ? ` · ${when(a.asked_at)}` : ''}</>} />
            ))}
          </div>
        )}
        {(refused.length > 0 || unasked.length > 0) && (
          <div className="mb-2.5" data-testid="so-on-hive-page">
            <div className={`text-small mb-1.5 ${muted}`}>
              {t(refused.length ? 'swarmOut.waiting.refused' : 'swarmOut.waiting.unasked')}{' '}
              <button type="button" className="text-[var(--color-primary)] hover:underline" onClick={openSwarmOutSettings}>{t('swarmOut.board.fleetSettings')}</button>
            </div>
            {refused.length > 0 && (
              <div className="flex flex-col gap-2">
                {refused.map((a) => <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={reload} />)}
              </div>
            )}
          </div>
        )}
        {!loaded ? (!failed && <div className={`text-small ${muted}`}>{t('swarmOut.loading')}</div>)
          : pieces.running.length === 0 && loose.length === 0 ? (
            <div className="flex items-center gap-3 px-4 py-4 rounded-xl border border-dashed border-[var(--color-border)] text-body text-[var(--color-text-muted)]"
              data-testid="so-running-empty">
              <span aria-hidden className="w-7 h-7 rounded-lg grid place-items-center bg-[var(--color-bg-chrome)] text-[var(--color-text-dim)]">◇</span>
              <span>{t('swarmOut.board.emptyRunning')}</span>
            </div>
          ) : (
            <div className="flex flex-col" data-testid="so-pieces">
              {pieces.running.map((p, i) => {
                const prev = pieces.running[i - 1];
                // 32px around a group, 10px between two loose cards (design §4.3)
                const gap = i === 0 ? '' : p.kind === 'group' || prev?.kind === 'group' ? 'mt-8' : 'mt-2.5';
                if (p.kind === 'loose') {
                  const r = p.run;
                  return (
                    <div key={p.key} className={gap}>
                      <RunningCard r={r} asks={asks} fleet={fleet} now={at} fresh={freshLive.has(r.dispatch_id)}
                        needsYou={p.you} follows={session}
                        onReload={reload} onOpen={() => openRun(r.dispatch_id, pieces.walk)} />
                    </div>
                  );
                }
                return (
                  <div key={p.key} className={gap}>
                    <RunGroupView group={p.group} runs={every ?? []} now={at}
                      from={session ? null : p.group.plan?.owner_title ?? null}
                      onOpenRun={(r) => openRun(r.dispatch_id, pieces.walk.includes(r.dispatch_id) ? pieces.walk : [r.dispatch_id])}
                      renderCard={(x) => (
                        <RunningCard r={x.run} asks={asks} fleet={fleet} now={at} fresh={freshLive.has(x.run.dispatch_id)}
                          needsYou={x.you} follows={session}
                          head={{ wp: x.wp, after: x.pkg?.after, early: x.pkg?.early, closedLater: x.pkg?.closed_later, attempt: x.attempt }}
                          onReload={reload} onOpen={() => openRun(x.run.dispatch_id, pieces.walk)} />
                      )} />
                  </div>
                );
              })}
            </div>
          )}
      </section>

      <section className="mt-8" data-testid="so-recent">
        <SectionHead title={t('swarmOut.board.recent')} count={pieces.counts.recent} right={<span className={dim}>{t('swarmOut.board.recentWindow')}</span>} />
        {/* one list of pieces of work, the latest to end first: a run's row, a one-package
            plan as its run's row, a plan of more as one row that opens to its packages */}
        {loaded && pieces.counts.recent === 0 ? <div className={`text-body ${muted}`}>{t('swarmOut.board.emptyRecent')}</div> : (
          <div className="flex flex-col divide-y divide-[var(--color-border)]" data-testid="so-recent-list">
            {pieces.done.map((p) => (p.kind === 'run' ? (
              <DoneRow key={p.key} r={p.run} fleet={fleet} now={at} compact={compact} fresh={freshDone.has(p.run.dispatch_id)}
                onOpen={() => openRun(p.run.dispatch_id, doneOrder)} />
            ) : p.kind === 'line' ? (
              <div key={p.key} className="py-0.5" data-testid="so-plan-done" data-plan={p.plan.plan}>
                <Line x={p.item} now={at} onOpen={(r) => openRun(r.dispatch_id, [r.dispatch_id])} />
              </div>
            ) : (
              <DonePlanRow key={p.key} plan={p.plan} lines={p.lines} endAt={p.endAt} now={at}
                open={openPlans.has(p.plan.plan)} onToggle={() => togglePlan(p.plan.plan)}
                onOpenRun={(r) => openRun(r.dispatch_id, p.lines.flatMap((x) => (x.run ? [x.run.dispatch_id] : [])))} />
            )))}
          </div>
        )}
      </section>

      {session && (
        <div className={`mt-6 text-small ${dim}`} data-testid="so-session-footer">
          {t('sessionRuns.footer')}
          {onShowAll && <> · <button type="button" className="text-[var(--color-primary)] hover:underline" onClick={onShowAll}
            data-testid="so-session-all">{t('sessionRuns.allInSwarmOut')}</button></>}
        </div>
      )}

      {/* the same big card from either scope: it reads the whole answer (a lead run's
          children, every wait), and walks the rows this board listed */}
      {open && (
        <RunOverlay runs={all?.runs ?? []} asks={all?.asks ?? []} answered={all?.answered ?? []} order={open.order} walk="runs" id={open.id} now={at}
          places={pieces.places} attempts={pieces.attempts}
          onSelect={(id) => setOpen((o) => (o ? { ...o, id } : o))}
          onSettled={(id) => setOpen((o) => (o ? { ...o, order: o.order.filter((x) => x !== id) } : o))}
          onClose={() => setOpen(null)} onReload={reload} />
      )}
    </div>
  );
}
