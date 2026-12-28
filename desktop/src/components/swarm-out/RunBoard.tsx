/**
 * RunBoard — the Runs view of Swarm Out (contract docs/design/
 * 2026-12-28-swarm-out-and-settings.md): one page that says first whether the person has to do
 * anything. Top to bottom:
 *
 *  1. the first line (home/FirstLine), and which machine cannot take work;
 *  2. what waits on the person, on its own card, first and large (home/Waits);
 *  3. a card per task with something going (list/TaskCard): the first one with something at
 *     work whole, the others only what moves; nothing runs: the machines and the task that
 *     finished last (IdleHero);
 *  4. the pipelines this machine's chats drive (home/InChats);
 *  5. the last 7 days in four numbers that open to the history and the pipeline evaluation
 *     (home/Week);
 *  6. what was done, by day, with a search and "pipelines only" (home/DoneSection).
 *
 * One card is tinted (docs/design/2026-12-28-page-look.md): what waits first; else the task shown
 * whole; else, with nothing at work, the machines. Without an AWS account it is the setup guide
 * above (``guided``).
 *
 * What is counted and what is listed come from one function (home/homeModel), which the nav's
 * key reads too. "Pipelines only" (the old Pipelines view's way in, a Brain's runs) keeps the
 * tasks and the done list to pipelines and says so above them; the first line always counts
 * everything, and what waits on the person is never hidden. A read that failed is said, with a
 * way to ask again, and the numbers then claim nothing.
 *
 * ``way``: how the page was reached (SwarmOutDashboard): the history opens the 7 days, the
 * pipelines view turns "pipelines only" on, and a link to one run or to a Brain's runs
 * (utils/overlayTarget) lands on it. A run opens as a page in this view's place (./run).
 */
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { isApiError } from '../../services/api';
import type { SwarmOutFleet, SwarmOutRun } from '../../services/swarmOut';
import type { SwarmOutView } from '../../stores/mainPlaceStore';
import { BRAIN_TARGET, takeOverlayTarget } from '../../utils/overlayTarget';
import { continueInSession } from '../layout/continueInSession';
import { getOverlayCtxBridge } from '../layout/overlayRegistry';
import { allRows, filterRows, inWindow } from '../layout/pipelineRows';
import { DoneSection } from './home/DoneSection';
import { ALL_PIPES, allDone, ofDone, ofRow, ofTasks, pipesOf, type Pipes } from './home/doneModel';
import { FirstLine, Machines } from './home/FirstLine';
import { reducedMotion } from './home/grow';
import { homeOf } from './home/homeModel';
import { InChats } from './home/InChats';
import { PipesBar } from './home/PipesBar';
import { ReadNote } from './home/ReadNote';
import { Waits } from './home/Waits';
import { Week } from './home/Week';
import { IdleHero } from './IdleHero';
import { UnsentLine } from './list/DoneList';
import { TaskCard, TaskFrame } from './list/TaskCard';
import { MOVES } from './list/taskModel';
import { errorLabel } from './live';
import { Act } from '../look';
import { usePlansRead } from './PlanView';
import { openRunPage } from './run/openRunPage';
import { useHomeReads } from './useSwarmOutActivity';

const PipelineRunCard = lazy(() => import('../layout/PipelineRunCard').then((m) => ({ default: m.PipelineRunCard })));

/** how often the clocks on the page move without an answer */
const TICK_MS = 30_000;

export function RunBoard({ hidden = false, fleet = null, fleetFailed = false, onFleetAgain = () => {}, now, compact = false, way, guided = false }: {
  hidden?: boolean; fleet?: SwarmOutFleet | null; fleetFailed?: boolean; onFleetAgain?: () => void; now?: number; compact?: boolean;
  /** the view a link asked for, and how many were followed (the same one again is news) */
  way?: { to: SwarmOutView; n: number };
  /** no AWS account: the setup guide is above, and only what needs no Hive is said here */
  guided?: boolean;
}) {
  const { t } = useTranslation();
  const { data, runsFailed, rows, rowsError, itsChat, stale, reload } = useHomeReads();
  const { plans, failed: plansFailed, reload: reloadPlans } = usePlansRead({ scope: 'all' }, !hidden);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (hidden || now !== undefined) return undefined;
    const id = window.setInterval(() => setTick((n) => n + 1), TICK_MS);
    return () => window.clearInterval(id);
  }, [hidden, now]);
  // the time everything on the page is said at: a new answer, or the clock
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const at = useMemo(() => now ?? Date.now(), [now, data, rows, tick]);
  const home = useMemo(() => homeOf({ data, plans, rows, itsChat, now: at }), [data, plans, rows, itsChat, at]);
  const done = useMemo(() => allDone(data, plans, rows, at, t), [data, plans, rows, at, t]);

  // which pipelines the page is kept to (null: everything is shown), and the evaluation's own choice then
  const [pipes, setPipes] = useState<Pipes | null>(null);
  const [judged, setJudged] = useState<Pipes>(ALL_PIPES);
  const [week, setWeek] = useState(false);
  const [card, setCard] = useState<{ id: string; order: string[] } | null>(null);
  const openLocal = useCallback((id: string) => setCard({ id, order: [...home.waits.flatMap((w) => (w.kind === 'local' ? [w.key] : [])), ...home.still.map((r) => r.key)] }), [home]);

  // how the page was reached
  const [target, setTarget] = useState<string | undefined>(undefined);
  const root = useRef<HTMLDivElement>(null);
  const weekLine = useRef<HTMLButtonElement>(null);
  const onlyLine = useRef<HTMLParagraphElement>(null);
  const [toWeek, setToWeek] = useState(0);
  const [toOnly, setToOnly] = useState(0);
  const [toChat, setToChat] = useState(0);
  useEffect(() => {
    if (way?.to === 'history') { setWeek(true); setToWeek((n) => n + 1); }
    if (way?.to !== 'pipelines') return;
    const at_ = takeOverlayTarget('pipeline');
    setPipes(at_?.startsWith(BRAIN_TARGET) ? { where: 'all', brain: at_.slice(BRAIN_TARGET.length) } : ALL_PIPES);
    if (at_ && !at_.startsWith(BRAIN_TARGET)) setTarget(at_); else setToOnly((n) => n + 1);
  }, [way]);
  useEffect(() => {
    if (!toOnly) return;
    onlyLine.current?.scrollIntoView?.({ block: 'start' });
    onlyLine.current?.focus({ preventScroll: true });
  }, [toOnly]);
  // once there is a line to scroll to
  const read = data !== null || rows !== null;
  useEffect(() => {
    if (!toWeek || !read) return;
    weekLine.current?.closest('section')?.scrollIntoView?.({ block: 'start' });
    weekLine.current?.focus({ preventScroll: true });
    setToWeek(0);
  }, [toWeek, read]);
  // a link to one run: a run of a Hive by its dispatch or its pipeline, else one of this machine
  useEffect(() => {
    if (!target) return;
    const hive = data?.runs.find((r) => r.dispatch_id === target || r.result?.pipeline?.run_id === target);
    if (hive) openRunPage(hive.dispatch_id);
    else if (rows?.some((r) => r.key === target) || (home.known && target.startsWith('run_'))) openLocal(target);
    else if (!home.known) return;
    setTarget(undefined);
  }, [target, data, rows, home.known, openLocal]);

  const tasks = pipes ? ofTasks(home.tasks, pipes) : home.tasks;
  const chats = pipes ? home.chats.filter((r) => ofRow(r, pipes)) : home.chats;
  const still = pipes ? home.still.filter((r) => ofRow(r, pipes)) : home.still;
  const ended = useMemo(() => (pipes ? ofDone(done, pipes, rows) : done), [done, pipes, rows]);
  const pipelines = useMemo(() => inWindow([...(rows ?? []), ...allRows(undefined, data?.runs, data?.asks)], at), [rows, data, at]);
  // previous and next walk what moves, in the order shown
  const walk = tasks.flatMap((x) => x.rows.flatMap((r) => (r.run && MOVES.includes(r.state) ? [r.run.dispatch_id] : [])));
  const onOpen = (r: SwarmOutRun, order?: string[]) => { openRunPage(r.dispatch_id, order ?? (walk.includes(r.dispatch_id) ? walk : undefined)); };
  const list = { now: at, onOpen, onReload: reload };
  // the first with something at work is whole (homeModel puts those first)
  const whole = tasks.find((x) => x.rows.some((r) => r.state === 'run')) ?? tasks[0];
  // what waits to be sent is known from the plans: no "nothing" before they answered
  const idle = home.known && (plans !== null || plansFailed) && !home.tasks.length && !home.chats.length;
  const hiddenByPipes = home.tasks.length - tasks.length + home.chats.length - chats.length + home.still.length - still.length;
  const chatsRef = useRef<HTMLElement>(null);
  // the card shows all of them: what was kept to other pipelines is shown again first
  const toChats = () => { if (chats.length < home.chats.length) setPipes(null); setToChat((n) => n + 1); };
  useEffect(() => {
    if (!toChat) return;
    chatsRef.current?.scrollIntoView?.({ block: 'start', behavior: reducedMotion() ? 'auto' : 'smooth' });
    chatsRef.current?.focus({ preventScroll: true });
  }, [toChat]);
  const showAll = () => { setPipes(null); root.current?.querySelector<HTMLElement>('[data-testid="place-title"]')?.focus({ preventScroll: true }); };
  // kept to pipelines, the page and the evaluation share the choice; else the evaluation's is
  // its own, and so are the runs its Brains are counted over
  const shown = pipes ?? judged;
  const bar = <PipesBar of={pipes ? pipesOf(rows, data?.runs ?? []) : pipelines} value={shown} onChange={pipes ? setPipes : setJudged} />;
  // no AWS account and nothing of this machine: the setup guide says it all
  if (guided && home.known && !stale && !rows?.length && !data?.runs.length && !home.waits.length && !home.refused.length && !home.answered.length && !card) return null;
  return (
    <TaskFrame className="sh-runs" testid="so-run-board" frameRef={root}>
      <FirstLine counts={home.counts} known={home.known && !stale} failed={stale} stale={home.known && stale} fleet={fleet} guided={guided} onChats={toChats} />
      <Machines fleet={fleet} failed={fleetFailed} onAgain={onFleetAgain} />
      {runsFailed && <ReadNote testid="sh-runs-failed" text={t('swarmOut.runsUnreadable')} onAgain={reload} />}
      {!!rowsError && <ReadNote testid="sh-rows-failed" onAgain={reload}
        text={!rows && isApiError(rowsError) && rowsError.statusCode < 500 ? t('swarmOut.home.rowsRefused', { code: rowsError.statusCode }) : t(rows ? 'swarmOut.home.rowsStale' : 'swarmOut.home.rowsUnread')} />}
      {plansFailed && <ReadNote testid="sh-plans-failed" text={t(plans ? 'swarmOut.home.plansStale' : 'swarmOut.home.plansUnread')} onAgain={reloadPlans} />}
      {(data?.errors ?? []).map((e) => <p key={e} className="sh-note">{errorLabel(e)}</p>)}

      <Waits home={home} fleet={fleet} now={at} tinted={!guided} onOpenRun={onOpen} onOpenLocal={openLocal} onReload={reload} />

      {pipes && (
        <p className="sh-note sh-only" data-testid="sh-only" ref={onlyLine} tabIndex={-1}>{t(pipes.brain ? 'swarmOut.home.onlyOf' : 'swarmOut.home.only', { brain: pipes.brain })}
          {hiddenByPipes > 0 && ` ${t('swarmOut.home.onlyHides', { count: hiddenByPipes })}`}{' '}
          <Act small icon="filter_alt_off" onClick={showAll}>{t('swarmOut.home.showAll')}</Act></p>
      )}
      {idle && !guided && <IdleHero fleet={fleet} last={done[0] ?? null} now={at} tinted={!home.waits.length} onOpenRun={onOpen} onOpenLocal={openLocal} onReload={reload} />}
      {tasks.map((x) => (
        <div key={x.key} className="sh-task">
          <TaskCard task={x} brief={x !== whole} focus={x === whole && !guided && !home.waits.length} from={x.plan?.owner_title} settling={plans === null} {...list} />
        </div>
      ))}
      <InChats runs={chats} still={still} now={at} onOpen={openLocal} cardRef={chatsRef}
        onGo={(r) => { void continueInSession(r.ownerSessionId as string, '', getOverlayCtxBridge().resumeSession).then((ok) => { if (!ok) openLocal(r.key); }); }} />
      <UnsentLine plans={home.pieces.unsent} runs={data?.runs ?? []} asks={data?.asks ?? []} {...list} />

      {(data || rows) && <Week data={data} now={at} compact={compact} fleet={fleet} open={week} onOpen={setWeek} lineRef={weekLine}
        pipelines={filterRows(pipelines, shown)} bar={bar}
        onOpenPipeline={(key) => { const r = data?.runs.find((x) => x.dispatch_id === key); if (r) onOpen(r, [key]); else openLocal(key); }} />}
      {(data || rows) && <DoneSection done={ended} known={home.known && !stale} now={at} pipes={!!pipes} onPipes={(on) => setPipes(on ? ALL_PIPES : null)}
        bar={pipes && bar} onOpenRun={onOpen} onOpenLocal={openLocal} onReload={reload} />}

      {card && (
        <Suspense fallback={null}>
          <PipelineRunCard id={card.id} order={card.order} onSelect={(id) => setCard((c) => (c ? { ...c, id } : c))} onClose={() => setCard(null)}
            onContinue={(sessionId, prompt) => continueInSession(sessionId, prompt, getOverlayCtxBridge().resumeSession)}
            onReload={reload} onLeave={() => setCard(null)}
            onSettled={(id) => setCard((c) => (c ? { ...c, order: c.order.filter((x) => x !== id) } : c))} />
        </Suspense>
      )}
    </TaskFrame>
  );
}
