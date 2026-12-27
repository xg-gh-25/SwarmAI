/**
 * RunBoard — the run view of the Swarm Out panel (design: Knowledge/Mockups/
 * 2026-11-23-swarm-out-dashboard-redesign-v6.html, the Run view; the calm redesign the
 * person approved: what runs is said once, amber only for what waits on them).
 *
 * Two parts, nothing else, counted in pieces of work (design
 * docs/design/2026-11-30-runs-grouped-by-plan.md §4.3: a group or a loose run is one):
 *  - Running: the pieces with a live run, and only those (runGroups.boardPieces): the
 *    runs of one plan of two packages or more, or of one Swarm Run, are one group
 *    (RunGroup: a quiet frame around the cards, the plan document adding only dependencies
 *    and packages not sent); a one-package plan, and a run of neither, is its run's card;
 *    what waits on the person first. A plan with no live run is never here: one whose
 *    packages all ended is in Recently done, finished or not, and the ones with packages
 *    never sent are one muted line at the end (RunGroup.UnsentPlans) that opens in place.
 *    There is no separate "needs you" list: a run that needs the person says so on its own
 *    card (an amber border and pill, and the question itself to answer there, or "Open
 *    card" for what is decided in the run's pop-up). A run Swarm tried again and again
 *    without anything moving (``stuck``) says so on its card, whoever has it. A question whose session
 *    is none of the listed runs sits at the top. Nothing else on the board is amber.
 *  - Recently done: the pieces of work that ended in the last 72 hours, grouped by the
 *    local day they ended, the newest day first (runGroups.doneDays). Each day has one
 *    head (the day, "N done · A accepted · D discarded" and a small ratio bar); under it
 *    every discarded piece is a row "– <title> · <reason>" (the stage word of its closed
 *    stage, or Stopped) with its end time, and the accepted ones are folded into one line
 *    "✓ A accepted ▸" that opens in place to their rows (which days are open is kept in
 *    memory). A package sent again the same day is one row "×N" that opens its latest
 *    run; a done plan of two packages or more is one row (RunGroup.DonePlanRow). Older
 *    pieces are in the history.
 *  - Nothing running (and no loose question): the Swarm Out panel shows the idle hero
 *    (./IdleHero) in place of the Running section; the folded "never sent" line stays
 *    under it. A chat tab's Canvas keeps its verdict and its empty line.
 * A running card says what the task is at a glance, one fact per row: its breathing dot
 * and its whole title (no clamp, no tracker id, no package chip outside a group of two
 * packages or more); the run's ``brief`` under it, muted, up to two lines (none when it
 * has none); one meta line, **Brain** · where it runs (the shown name, alias-aware, the
 * carrier word only when the name does not say it) · how long so far, its start on hover
 * (CardMeta; the mode and the profile are on the big card); the five-station track, thin,
 * labels only, the current station in the run's colour; and one sentence of what happens
 * now (./runNow: on the Hive and its stage with the live tool line, or what the agent does
 * with what came back and for how long). No end line, and no pill for the agent. The stop
 * and open-session buttons show on hover. A card that waits on the person ends with its question or its
 * decide strip instead. Every title is shown without a tracker id (./title); the full
 * title is its hover title. A click opens the run's big card (RunOverlay), where every
 * command is.
 *
 * Two scopes. ``all`` (the Swarm Out panel): every run, as above. ``session`` (a chat
 * tab's Canvas Runs tab; design "the runs this session dispatched, visible in the
 * dispatching tab" r2 §3): only the runs ``sessionId`` answers for now (runsPoll.answersFor)
 * and the asks of their Hive sessions (runsPoll.sessionScope), no questions of other
 * sessions, and a footer pointing to Swarm Out; the cards, rows and big card are the
 * same. Both scopes have the verdict line on top while something runs (how many pieces
 * wait on the person, how many Swarm follows): it counts the same pieces as the section
 * head. The plans read are the session's own (GET /swarm-out/plans by the plan's owner)
 * in a chat tab, every plan of this person (``scope=all``) in the panel. A card waits on
 * the person exactly when runReview.waitsOnPerson says so, in both scopes. The answer
 * comes from Swarm Out's one shared runs poll (live.useRuns), or from the caller
 * (``source``) that already reads it.
 *
 * Type: 16 px (the panel title), 14 px (card titles, the verdict), 13 px (rows), 12 px
 * (meta, labels, section heads), plus the idle hero's 20 px headline and 28 px numbers;
 * 36 px between zones, 12 px between a section head and its content.
 * Motion (index.css "Swarm Out board"): a running card's dot breathes slowly (nothing else
 * loops; while idle, only the hero's cells breathe), a card that needs the person glows a
 * few times, a card or row that arrives after the first load slides in. Everything a Hive
 * wrote is plain text.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type SwarmOutAsk, type SwarmOutFleet, type SwarmOutRun, type SwarmOutRuns } from '../../services/swarmOut';
import { openSwarmOutSettings } from '../common/settingsEvents';
import { agentFacts, errorLabel, useRuns, when } from './live';
import { sessionScope } from './runsPoll';
import { useOpenRun } from './openSession';
import { RunOverlay } from './RunOverlay';
import { actionOf, asksOf, boardParts, clock, stageLabel, stageOf, taskTag } from './runReview';
import { SwarmOutWaitCard } from './SwarmOutWaitCard';
import { EndLine } from './EndLine';
import { TONE_VAR } from './tone';
import { CHIP_COLOR, DISPATCH_STATIONS, dispatchTrack, type ChipKind } from './track';
import { waitingUnasked } from './useSwarmOutActivity';
import { carrierLabelKey, elapsedText, minutesText, namedInFleet, runTime, runWhere, stamp, waitText } from './where';
import { outcomeOf, personSteps } from './historyStats';
import { usePlans } from './PlanView';
import { boardPieces, doneDays, shownTitle, type BoardPieces, type DoneDay, type DoneRowItem } from './runGroups';
import { AfterAndMark, DonePlanRow, RunGroupView, UnsentPlans, WpChip } from './RunGroup';
import { IdleHero } from './IdleHero';
import { nowSentence } from './runNow';
import { displayTitle } from './title';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';
/** the agent's colour (a chat tab's runs mark, the "Swarm follows it" pill) */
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

function SectionHead({ title, count, right, countId }: { title: string; count: number; right?: React.ReactNode; countId?: string }) {
  return (
    <div className="flex items-baseline gap-2 mb-3 text-small font-semibold text-[var(--color-text-muted)]">
      <span>{title}</span><Count n={count} testId={countId} />
      {right && <span className="ml-auto font-normal">{right}</span>}
    </div>
  );
}

/** "EC2", "AgentCore" or "SSH" and the Hive's name. ``small``: the run view's 12 px. */
export function WhereTag({ r, fleet, small = false }: { r: SwarmOutRun; fleet: SwarmOutFleet | null; small?: boolean }) {
  const { t } = useTranslation();
  const w = runWhere(r, fleet);
  const ac = w.carrier === 'agentcore';
  return (
    <span className="inline-flex items-center gap-1.5 min-w-0" data-testid="so-where" data-carrier={w.carrier}>
      <span className={`px-1.5 rounded ${small ? 'text-small leading-[16px]' : 'text-[10.5px] leading-[15px]'} font-semibold whitespace-nowrap`}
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
      <WhereTag r={r} fleet={fleet} small />
    </div>
  );
}

/** A running card's one meta line: **Brain** · where it runs · how long it has gone.
 *  Where: the shown name only (alias-aware, the raw name on hover), with the carrier word
 *  muted after it unless the name already says it ("Elastic Workers", an alias "EC2");
 *  how long: "1 h 41 min so far" since it was sent, its start time on hover (none when the
 *  send time is unreadable). The mode, the profile, the start and the whole brief are on
 *  the big card. */
function CardMeta({ r, fleet, now }: { r: SwarmOutRun; fleet: SwarmOutFleet | null; now: number }) {
  const { t } = useTranslation();
  const f = agentFacts(r);
  const w = runWhere(r, fleet);
  const carrier = t(carrierLabelKey(w.carrier));
  // the name says it as a word of its own ("EC2", "CloudDesk SSH"), not inside one ("sec2-box")
  const says = w.carrier === 'agentcore'
    || new RegExp(`(^|[^\\p{L}\\p{N}])${carrier.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}($|[^\\p{L}\\p{N}])`, 'iu').test(w.name);
  const t0 = Date.parse(r.sent_at);
  const dur = Number.isNaN(t0) ? null : elapsedText(Math.max(0, Math.floor((now - t0) / 60000)));
  // a dot to the eye, a comma to a screen reader
  const sep = <span className={dim}><span aria-hidden>·</span><span className="sr-only">, </span></span>;
  return (
    <div className={`flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5 text-small ${muted} min-w-0`} data-testid="so-card-meta">
      <b className={`font-semibold min-w-0 truncate ${f.none ? muted : 'text-[var(--color-text)]'}`} title={f.title} data-testid="so-brain">{f.brain}</b>
      {sep}
      <span className="min-w-0 truncate" data-testid="so-where" data-carrier={w.carrier}>
        <span className="text-[var(--color-text-secondary)]" title={w.raw} data-testid="so-where-name">{w.name}</span>
        {!says && <span className={dim} data-testid="so-where-carrier"> {carrier}</span>}
      </span>
      {dur != null && (
        <>
          {sep}
          <span className="whitespace-nowrap tabular-nums" data-testid="so-when"
            title={t('swarmOut.board.time.since', { at: clock(r.sent_at, now) || '—', dur })}>
            {t('swarmOut.board.time.elapsed', { dur })}
          </span>
        </>
      )}
    </div>
  );
}

/** "11/23 14:02 · Worked 18 min · waiting on agent 2 h": when it started and its minutes,
 *  each named for what it measures (where.runTime). A running card says its time in its
 *  meta line instead (CardMeta). */
export function StartAndTime({ r, now, asks = [], stacked = false }: {
  r: SwarmOutRun; now: number; asks?: SwarmOutAsk[]; stacked?: boolean;
}) {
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

/** The five stations, thin: the passed ones filled, the current one in the run's colour
 *  with a still partial fill after it; labels only (what happens there is the card's
 *  sentence). */
function Track({ kind, at }: { kind: ChipKind; at: typeof DISPATCH_STATIONS[number] }) {
  const { t } = useTranslation();
  const idx = DISPATCH_STATIONS.indexOf(at);
  const c = CHIP_COLOR[kind];
  return (
    <ol className="grid grid-cols-5 mt-3 m-0 p-0 list-none" style={{ ['--so-c' as string]: c }} data-testid="so-track" data-at={at} data-kind={kind}>
      {DISPATCH_STATIONS.map((s, i) => {
        const passed = i < idx;
        const here = i === idx;
        return (
          <li key={s} className="relative pt-3.5 min-w-0" data-testid="so-station" data-state={here ? 'here' : passed ? 'passed' : 'ahead'}
            aria-current={here ? 'step' : undefined}>
            {i < DISPATCH_STATIONS.length - 1 && (
              <span aria-hidden className={`absolute top-[3px] left-[12px] right-[3px] h-px ${here ? 'so-flow' : ''}`}
                style={{ background: passed ? `color-mix(in srgb, ${c} 45%, transparent)` : 'var(--color-border)' }} />
            )}
            <span aria-hidden className="absolute top-0 left-0 w-[7px] h-[7px] rounded-full"
              style={here ? { background: c, boxShadow: `0 0 0 3px color-mix(in srgb, ${c} 20%, transparent)` }
                : passed ? { background: `color-mix(in srgb, ${c} 55%, transparent)` }
                  : { background: 'var(--color-bg)', boxShadow: 'inset 0 0 0 1.5px var(--color-border)' }} />
            <div className={`text-small truncate ${here ? 'font-semibold' : passed ? muted : dim}`} style={here ? { color: c } : undefined}
              title={t(`swarmOut.track.${s}`)}>
              {t(`swarmOut.track.${s}`)}<span className="sr-only"> · {t(here ? 'swarmOut.board.stationHere' : passed ? 'swarmOut.board.stationPassed' : 'swarmOut.board.stationAhead')}</span>
            </div>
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

/** A package's card in its group (``chip``): its id before the title, what it waits for,
 *  the marks, which attempt. A one-package plan's card (no group) shows no id (a plan of one
 *  needs none): its id is only stripped from the title, and its attempt said in its sentence. */
export interface CardHead { wp: string; after?: string[]; early?: string[]; closedLater?: string[]; attempt?: number; chip?: boolean }

/** What happens now, the card's last row (./runNow), with the live tool line while it
 *  runs on its Hive. */
function NowLine({ r, now, asks, attempt }: { r: SwarmOutRun; now: number; asks: SwarmOutAsk[]; attempt?: number }) {
  const { t } = useTranslation();
  const said = nowSentence(t, r, now, asks, attempt);
  if (!said) return null;
  const n = r.state === 'running' ? r.live_now : null;
  const tool = n && (n.tool || n.text) ? n : null;
  return (
    <div className="mt-2.5 text-body text-[var(--color-text-secondary)] line-clamp-2 break-words min-w-0" data-testid="so-now-line"
      title={tool ? [said, tool.tool ? `${tool.tool} ${tool.object ?? ''}`.trim() : tool.text].filter(Boolean).join(' · ') : said}>
      {said}
      {tool && <>{' · '}{tool.tool
        ? <span className="font-mono text-small"><b className="font-semibold">{tool.tool}</b>{tool.object ? ` ${tool.object}` : ''}</span>
        : <span>{tool.text}</span>}</>}
    </div>
  );
}

/** One run that is not settled. In a group (``head``) the title starts with the package's
 *  id and ends with what it waits for; the card is otherwise the same. */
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
  const dot = you ? TONE_VAR.attention : kind === 'judge' ? 'var(--line-judge)' : kind === 'stop' ? TONE_VAR.error : TONE_VAR.busy;
  const title = shownTitle(r.title, head?.wp);
  const brief = typeof r.brief === 'string' ? r.brief.trim() : '';
  return (
    // a click anywhere opens the big card; the title is the keyboard's way in (the card
    // holds buttons of its own, so it is not itself a button)
    <div onClick={onOpen}
      className={`so-card so-card--click relative overflow-hidden rounded-xl border bg-[var(--color-card)] px-4 py-3.5 cursor-pointer min-w-0 ${you ? 'so-card--you' : ''} ${fresh ? 'so-enter' : ''}`}
      style={{ borderColor: you ? 'color-mix(in srgb, var(--color-status-warning) 55%, var(--color-border))' : 'var(--color-border)' }}
      data-testid="so-run-card" data-id={r.dispatch_id} data-kind={kind}>
      <div className="flex items-start gap-x-2.5 min-w-0">
        {/* the dot sits on the first line of the title (20 px line, 8 px dot) */}
        <span aria-hidden className="so-live w-2 h-2 mt-1.5 rounded-full flex-none" style={{ background: dot }} />
        {/* the whole title, over as many lines as it needs: what the task is, at a glance */}
        <button type="button" className="flex-1 min-w-0 break-words text-left text-heading font-semibold hover:underline" title={r.title}
          aria-haspopup="dialog" data-testid="so-run-title" onClick={(e) => { e.stopPropagation(); onOpen(); }}>
          {head?.chip ? <><WpChip wp={head.wp} /> {title}<AfterAndMark after={head.after} early={head.early} closedLater={head.closedLater} /></> : title}</button>
        {you && <span className="so-pop text-small font-semibold px-2 py-0.5 rounded-full text-white whitespace-nowrap"
          style={{ background: TONE_VAR.attention }} data-testid="so-you-pill">{tag?.text ?? t('swarmOut.board.waitsYou')}</span>}
        {!you && kind !== 'judge' && follows && r.needs_person === false && <span className="text-small font-semibold px-2 py-0.5 rounded-full whitespace-nowrap"
          data-testid="so-follow-pill"
          style={{ color: AGENT_COLOR, background: `color-mix(in srgb, ${AGENT_COLOR} 13%, transparent)` }}>{t('sessionRuns.follows')}</span>}
      </div>
      {/* what the task is, in the dispatching agent's one or two sentences */}
      {brief && (
        <p className={`m-0 mt-1 pl-[18px] text-body ${muted} line-clamp-2 break-words`} title={brief} data-testid="so-card-brief">{brief}</p>
      )}
      <div className="mt-1.5 pl-[18px] flex items-center gap-2 min-w-0">
        <div className="flex-1 min-w-0"><CardMeta r={r} fleet={fleet} now={now} /></div>
        {/* in the flow of this row, never over the answer below; a run that waits on the
            person is answered, not stopped, from here */}
        <div className="so-hover flex items-center gap-1.5 flex-none" data-testid="so-card-actions">
          {!you && r.state === 'running' && actionOf(r, 'stop') && <StopButton r={r} onDone={onReload} />}
          <OpenSessionButton r={r} />
        </div>
      </div>
      <Track kind={kind} at={at} />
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
          {/* a run Swarm tried again and again and nothing moved: said once, plainly */}
          <span className="flex-1 min-w-0" data-testid={r.stuck ? 'so-card-stuck' : undefined}>{r.stuck ? t('swarmOut.board.stuck')
            : r.why ? stageLabel(stageOf(r), r.why) : (tag?.text ?? t('swarmOut.board.waitsYou'))}</span>
          <button type="button" className="btn-sm font-semibold text-white" style={{ background: TONE_VAR.attention }}
            onClick={(e) => { e.stopPropagation(); onOpen(); }}>{t('swarmOut.board.openCard')}</button>
        </div>
      ) : r.stuck ? (
        // woken again and again and nothing moved: it is not on the way to anything now
        <p className="m-0 mt-3 text-body" data-testid="so-card-stuck">{t('swarmOut.board.stuck')}</p>
      ) : <NowLine r={r} now={now} asks={asks} attempt={head?.attempt} />}
    </div>
  );
}

/** One run that ended, as the history lists it (with its cost under the time). */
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
          {displayTitle(r.title)}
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

const pad2 = (n: number) => String(n).padStart(2, '0');
const hm = (t: number) => { const d = new Date(t); return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`; };

/** One row of Recently done's day: "– <title> ×N · <reason>" (discarded) or "✓ <title>"
 *  (accepted, its minutes worked), its end time on the right; it opens the latest run's
 *  big card when that run is here. */
function DoneLine({ row, outcome, now, fresh, onOpen }: {
  row: DoneRowItem; outcome: 'ok' | 'off'; now: number; fresh: boolean; onOpen: (r: SwarmOutRun) => void;
}) {
  const { t } = useTranslation();
  const p = row.piece;
  const r = row.run;
  const full = p.kind === 'run' ? p.run.title : p.kind === 'line' ? p.item.title : p.plan.title;
  const reason = outcome === 'ok' ? null : r ? stageLabel(stageOf(r), r.why) : t('swarmOut.plan.state.closed');
  const worked = (() => {
    if (outcome !== 'ok') return null;
    if (r) { const rt = runTime(r, now); return rt.phase === 'running' ? null : rt.worked; }
    const sec = p.kind === 'line' ? p.item.pkg?.seconds : null;
    return sec != null ? Math.max(0, Math.round(sec / 60)) : null;
  })();
  const right = [worked != null ? minutesText(worked) : null, hm(row.endAt)].filter(Boolean).join(' · ');
  const open = r ? () => onOpen(r) : undefined;
  const ok = outcome === 'ok';
  return (
    <div role={open ? 'button' : undefined} tabIndex={open ? 0 : undefined} aria-haspopup={open ? 'dialog' : undefined}
      onClick={open} onKeyDown={open ? (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } } : undefined}
      className={`grid grid-cols-[12px_minmax(0,1fr)_auto] gap-x-2.5 items-baseline px-2.5 py-1.5 -mx-2.5 rounded-lg text-body ${open ? 'cursor-pointer hover:bg-[var(--color-hover)]' : ''} ${fresh ? 'so-fresh' : ''}`}
      data-testid="so-done-line" data-outcome={outcome} data-title={full} data-count={row.count}>
      <span aria-hidden className="font-bold" style={{ color: ok ? TONE_VAR.ok : 'var(--color-text-dim)' }}>{ok ? '✓' : '–'}</span>
      <span className={`truncate ${ok ? 'text-[var(--color-text-secondary)]' : muted}`} title={full}>
        {row.title}
        {row.count > 1 && <span className={`tabular-nums ${dim}`} data-testid="so-done-times">{' '}{t('swarmOut.board.day.times', { count: row.count })}</span>}
        {reason && <span className={dim}> · {reason}</span>}
      </span>
      <span className={`text-small whitespace-nowrap tabular-nums ${dim}`}>{right}</span>
    </div>
  );
}

/** "Today", "Yesterday" or "12/22": a local calendar day. */
function dayLabel(t: (k: string) => string, day: number, now: number): string {
  const today = new Date(now); today.setHours(0, 0, 0, 0);
  const yesterday = new Date(today); yesterday.setDate(yesterday.getDate() - 1);
  if (day === today.getTime()) return t('swarmOut.board.day.today');
  if (day === yesterday.getTime()) return t('swarmOut.board.day.yesterday');
  const d = new Date(day);
  return `${pad2(d.getMonth() + 1)}/${pad2(d.getDate())}`;
}

/** One day of Recently done (see the header). */
function DoneDayView({ d, now, open, onToggle, openPlans, onTogglePlan, fresh, onOpenRun }: {
  d: DoneDay; now: number; open: boolean; onToggle: () => void;
  openPlans: Set<string>; onTogglePlan: (id: string) => void; fresh: Set<string>;
  onOpenRun: (r: SwarmOutRun, order: string[]) => void;
}) {
  const { t } = useTranslation();
  const order = [...d.off, ...(open ? d.ok : [])].flatMap((x) => (x.run ? [x.run.dispatch_id] : []));
  const row = (x: DoneRowItem, outcome: 'ok' | 'off') => (x.piece.kind === 'plan' ? (
    <DonePlanRow key={x.key} plan={x.piece.plan} lines={x.piece.lines} endAt={x.piece.endAt} now={now}
      outcome={outcome === 'ok' ? 'accepted' : 'discarded'}
      open={openPlans.has(x.piece.plan.plan)} onToggle={() => onTogglePlan((x.piece as { plan: { plan: string } }).plan.plan)}
      onOpenRun={(r) => onOpenRun(r, (x.piece as { lines: { run: SwarmOutRun | null }[] }).lines.flatMap((y) => (y.run ? [y.run.dispatch_id] : [])))} />
  ) : (
    <DoneLine key={x.key} row={x} outcome={outcome} now={now} fresh={!!x.run && fresh.has(x.run.dispatch_id)}
      onOpen={(r) => onOpenRun(r, order.includes(r.dispatch_id) ? order : [r.dispatch_id])} />
  ));
  const okShare = d.n ? (d.accepted / d.n) * 100 : 0;
  return (
    <div className="mt-4 first:mt-0" data-testid="so-done-day" data-day={d.day}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mb-1 text-small min-w-0" data-testid="so-done-day-head">
        <span className="font-semibold text-[var(--color-text-secondary)] whitespace-nowrap">{dayLabel(t, d.day, now)}</span>
        <span className={`${muted} whitespace-nowrap tabular-nums`}>{t('swarmOut.board.day.counts', { n: d.n, a: d.accepted, d: d.discarded })}</span>
        <span aria-hidden className="flex-1 basis-[60px] max-w-[180px] min-w-[40px] h-1.5 rounded-full overflow-hidden flex bg-[var(--color-hover)]" data-testid="so-done-day-bar">
          <span className="block h-full" style={{ width: `${okShare}%`, background: TONE_VAR.ok }} />
          <span className="block h-full" style={{ width: `${100 - okShare}%`, background: 'color-mix(in srgb, var(--color-text-dim) 55%, transparent)' }} />
        </span>
      </div>
      {d.off.map((x) => row(x, 'off'))}
      {d.accepted > 0 && (
        <>
          <button type="button" aria-expanded={open} onClick={onToggle} data-testid="so-done-accepted"
            className={`w-full flex items-center gap-2.5 px-2.5 py-1.5 -mx-2.5 rounded-lg text-left text-body cursor-pointer hover:bg-[var(--color-hover)] ${muted}`}>
            <span aria-hidden className="w-3 font-bold flex-none" style={{ color: TONE_VAR.ok }}>✓</span>
            <span>{t('swarmOut.board.day.accepted', { count: d.accepted })}</span>
            <span aria-hidden className={dim}>{open ? '▾' : '▸'}</span>
          </button>
          {open && <div className="pl-5" data-testid="so-done-accepted-rows">{d.ok.map((x) => row(x, 'ok'))}</div>}
        </>
      )}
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
    <div className="mb-3 text-heading font-semibold" data-testid="so-session-verdict" data-you={you}
      data-follows={follows} data-others={others}
      style={{ color: you > 0 ? TONE_VAR.attention : follows > 0 ? AGENT_COLOR : 'var(--color-text-muted)' }}>{text}</div>
  );
}

export function RunBoard({ hidden = false, fleet = null, now, source, scope = 'all', sessionId = null, onShowAll }: {
  hidden?: boolean; fleet?: SwarmOutFleet | null; now?: number;
  /** the panel's compact layout (below 820 px): every row of the run view wraps or cuts
   *  in place, so nothing here changes with it */
  compact?: boolean;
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
  const pieces = boardPieces({ live, recent, you: youIds, all: every ?? [], plans, asks, now: at });
  const days = doneDays(pieces.done, at);
  const openRun = (id: string, order: string[]) => setOpen({ id, order });
  // the done plans opened in Recently done (in memory, per plan), and the days whose
  // accepted pieces are open
  const [openPlans, setOpenPlans] = useState<Set<string>>(() => new Set());
  const [openDays, setOpenDays] = useState<Set<number>>(() => new Set());
  const toggle = <T,>(set: (f: (s: Set<T>) => Set<T>) => void, id: T) => set((s) => {
    const n = new Set(s);
    if (n.has(id)) n.delete(id); else n.add(id);
    return n;
  });
  // nothing runs and nothing is asked: the Swarm Out panel shows the idle hero instead
  const idle = loaded && !session && pieces.running.length === 0 && loose.length === 0 && refused.length === 0 && unasked.length === 0;
  const onHivePage = (refused.length > 0 || unasked.length > 0) && (
    <div className="mb-3" data-testid="so-on-hive-page">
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
  );
  return (
    <div className="so-board" data-testid="so-run-board" data-scope={scope}>
      {failed && <div className={`text-small mb-2 ${muted}`}>{t('swarmOut.runsUnreadable')}</div>}
      {(data?.errors ?? []).map((e) => <div key={e} className={`text-small mb-1 ${muted}`}>{errorLabel(e)}</div>)}

      {idle ? (
        <section data-testid="so-idle">
          <IdleHero fleet={fleet} days={days} done={pieces.done} now={at} />
          <UnsentPlans plans={pieces.unsent} now={at} />
        </section>
      ) : (
        <>
          {/* the board's one verdict, in pieces of work (the section head does not repeat it) */}
          {loaded && <Verdict counts={pieces.counts} session={session} />}
          <section data-testid="so-running">
            <SectionHead title={t('swarmOut.board.running')} count={pieces.counts.running + loose.length} countId="so-running-count" />
            {loose.length > 0 && (
              <div className="flex flex-col gap-2 mb-3" data-testid="so-loose">
                {loose.map((a) => (
                  <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={reload}
                    source={<><span title={namedInFleet(a.hive, fleet).raw}>{namedInFleet(a.hive, fleet).name}</span> · <span data-testid="swarm-out-ask-source">{a.dispatch_title
                      ?? (a.possible_dispatch_title ? t('swarmOut.ask.maybe', { title: a.possible_dispatch_title }) : t('swarmOut.ask.otherSession'))}</span>{a.asked_at ? ` · ${when(a.asked_at)}` : ''}</>} />
                ))}
              </div>
            )}
            {onHivePage}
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
                            needsYou={p.you} follows={session} head={p.wp ? { wp: p.wp, attempt: p.attempt } : undefined}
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
                              head={{ wp: x.wp, chip: true, after: x.pkg?.after, early: x.pkg?.early, closedLater: x.pkg?.closed_later, attempt: x.attempt }}
                              onReload={reload} onOpen={() => openRun(x.run.dispatch_id, pieces.walk)} />
                          )} />
                      </div>
                    );
                  })}
                </div>
              )}
            <UnsentPlans plans={pieces.unsent} now={at} />
          </section>
        </>
      )}

      <section className="mt-9" data-testid="so-recent">
        <SectionHead title={t('swarmOut.board.recent')} count={pieces.counts.recent} countId="so-recent-count"
          right={<span className={dim}>{t('swarmOut.board.recentWindow')}</span>} />
        {/* by the day each piece ended, the newest first: the discarded ones a row each, the
            accepted ones folded into one line */}
        {loaded && pieces.counts.recent === 0 ? <div className={`text-body ${muted}`}>{t('swarmOut.board.emptyRecent')}</div> : (
          <div className="flex flex-col" data-testid="so-recent-list">
            {days.map((d) => (
              <DoneDayView key={d.day} d={d} now={at} open={openDays.has(d.day)} onToggle={() => toggle(setOpenDays, d.day)}
                openPlans={openPlans} onTogglePlan={(id) => toggle(setOpenPlans, id)} fresh={freshDone}
                onOpenRun={(r, order) => openRun(r.dispatch_id, order)} />
            ))}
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
