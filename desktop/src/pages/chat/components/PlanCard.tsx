/**
 * PlanCard — a task sent from this chat: what one call sent of it and, under that, its runs
 * as they are now, drawn with the list the Swarm Out page and the Canvas draw (contract
 * docs/design/2026-12-28-swarm-out-and-settings.md, "The plan card in a chat"). The block is
 * the backend's (core/swarm_out_plan_card), written from the plan and dispatch records and
 * never from model text: ids and what that call did. Everything else is read live, by every
 * card of a plan from the same two answers (runsPoll: the plan by its id, the runs).
 *
 * One shape at a time:
 *  - the newest card of its plan in this chat (../planCards) is whole: what the call did by
 *    name and when, the title, how many in each state, the list, what the call left to know
 *    (PlanCallNotes), the ways to the Canvas and Swarm Out;
 *  - an earlier one is one line, a button that opens what that call sent;
 *  - while this chat's Canvas shows its Hive Runs (utils/canvasRuns) the newest one is its
 *    title and counts, and says where the list is;
 *  - once everything is done it is title, counts and when that was; the list on demand, and
 *    left open when the person opened it.
 * An answer half given in the list keeps the list there until its question is settled; an
 * earlier line and a preview only say that a run asks, and lead to its pop-up.
 *
 * A run that went out opens in the pop-up, previous and next walking the plan's runs. A plan
 * that cannot be read says so with a way to try again. Memoised on the block's id: a streamed
 * token never draws it.
 *
 * Exports: PlanCard
 */
import './planCard.css';
import { memo, useContext, useEffect, useLayoutEffect, useRef, useState, type SyntheticEvent } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutPlanContent } from '../../../types';
import type { DispatchPlanPackage, DispatchPlanView, SwarmOutAsk, SwarmOutRun } from '../../../services/swarmOut';
import { getOverlayCtxBridge } from '../../../components/layout/overlayRegistry';
import { boardPieces, groupKey, shownTitle } from '../../../components/swarm-out/runGroups';
import { placesOf } from '../../../components/swarm-out/PlanView';
import { boardParts, clock } from '../../../components/swarm-out/runReview';
import { reloadPlan, reloadRuns, usePlanView, useSharedRuns } from '../../../components/swarm-out/runsPoll';
import { displayTitle } from '../../../components/swarm-out/title';
import { TaskFrame, TaskList, TaskTally } from '../../../components/swarm-out/list/TaskCard';
import { taskOfPlan, type TaskRow, type TaskView } from '../../../components/swarm-out/list/taskModel';
import { useNow } from '../../../hooks/useNow';
import { openCanvasRuns, useCanvasRunsShown } from '../../../utils/canvasRuns';
import { ChatTabContext } from '../chatTabContext';
import { PlanCardsContext } from '../planCards';
import { ReadOnlyContext } from '../readOnlyContext';
import type { NameOf } from './planCall';
import { PlanCallNotes } from './PlanCallNotes';
import { PlanCallSaid } from './PlanCallSaid';
import { TimedOverlay } from './TimedOverlay';

const wpOf = (x: TaskRow) => x.pkg?.wp ?? x.run?.wp ?? x.key;

const hasDispatch = (plan: DispatchPlanView, id: string) =>
  plan.packages.some((p) => p.dispatch_id === id || !!p.attempts?.some((a) => a.dispatch_id === id));

/** Whether a run went out after the call that is told of at *at* (a try before it says nothing). */
function wentSince(p: DispatchPlanPackage | undefined, at: string): boolean {
  if (!p?.sent) return false;
  return !p.attempts?.length || p.attempts.some((a) => !!a.sent_at && Date.parse(a.sent_at) > Date.parse(at));
}

/** When a finished plan ended (ms, 0 when unknown), as the board's days have it. */
function endedAt(plan: DispatchPlanView, task: TaskView, runs: SwarmOutRun[]): number {
  const mine = runs.filter((r) => groupKey(r) === task.key);
  const { done } = boardPieces({ live: [], recent: mine, you: new Set(), all: runs, plans: [plan] });
  return done.find((d) => d.key === task.key)?.endAt ?? 0;
}

/** Whether the Canvas's Hive Runs lists the plan's runs: by its own rule, the last days only. */
function canvasLists(plan: DispatchPlanView, task: TaskView, runs: SwarmOutRun[], asks: SwarmOutAsk[], now: number): boolean {
  const parts = boardParts(runs.filter((r) => groupKey(r) === task.key), asks, now);
  const { running, unsent, done } = boardPieces({ ...parts, all: runs, plans: [plan], asks, now });
  return running.length + unsent.length + done.length > 0;
}

function PlanCardView({ block, sessionId }: { block: SwarmOutPlanContent; sessionId?: string }) {
  const { t } = useTranslation();
  const readOnly = useContext(ReadOnlyContext);
  const place = useContext(PlanCardsContext)?.get(block.cardId) ?? (block.compact ? 'after' : 'open');
  const canvasShows = useCanvasRunsShown(useContext(ChatTabContext), sessionId);
  const bridge = getOverlayCtxBridge();
  const [callOpen, setCallOpen] = useState(false);
  const [runsOpen, setRunsOpen] = useState(false);
  /** the questions an answer was begun to */
  const [answering, setAnswering] = useState<string[] | null>(null);
  const [popUp, setPopUp] = useState<{ id: string; order: string[] } | null>(null);

  // every card subscribes: what a later call sent must reach the card with the list
  const { data: plan, failed } = usePlanView(block.planId);
  const drawn = place === 'open' || callOpen || !!answering;
  const wentOut = !!plan?.packages.some((p) => p.sent);
  const answer = useSharedRuns((drawn && wentOut) || (failed && !plan) || !!popUp);
  const runs = answer.data?.runs ?? [];
  const asks = answer.data?.asks ?? [];
  const now = useNow(drawn && !!plan?.packages.some((p) => p.state === 'sent'), 30_000);
  // an answer read before this call sent its runs (a card mounted within FRESH_MS of the last
  // read, a read in flight, a plan none of whose runs was out): read again, once
  const reread = useRef(false);
  useEffect(() => {
    if (!plan || reread.current) return;
    if (block.sent.some((s) => !hasDispatch(plan, s.dispatchId))) {
      reread.current = true;
      reloadPlan(block.planId);
    }
  }, [plan, block.sent, block.planId]);

  // the plan alone cannot say where a run that went out stands: the runs answer is waited for
  const known = !!plan && (!wentOut || !!answer.data || answer.failed);
  const task = drawn && plan && known ? taskOfPlan(plan, runs, asks, now) : null;
  const waiting = (task?.rows ?? []).flatMap((x) => x.asks).filter((a) => (a.phase ?? 'waiting') === 'waiting').map((a) => a.request_id);
  const held = !!answering?.some((id) => waiting.includes(id));
  const line = place !== 'open' && !held;
  const mine = !readOnly && !!sessionId && plan?.owner === sessionId;
  const inCanvas = mine && canvasShows && !!plan && !!task && canvasLists(plan, task, runs, asks, now);
  const finished = !!plan?.done;
  const listed = line ? callOpen : held || (!inCanvas && (!finished || runsOpen));

  const byWp = new Map((plan?.packages ?? []).map((p) => [p.wp, p]));
  const nameOf: NameOf = ({ wp, dispatchId }) => {
    const title = byWp.get(wp)?.title ?? (dispatchId ? runs.find((r) => r.dispatch_id === dispatchId)?.title : undefined);
    const name = title ? shownTitle(title, wp) : '';
    return name && name !== wp ? name : null;
  };

  // what had the focus went away with a fold: it goes to what stands for the list, and never
  // leaves another place for it
  const root = useRef<HTMLDivElement>(null);
  const focusIn = useRef(false);
  useLayoutEffect(() => {
    if (listed && !inCanvas) return;
    const lost = !document.activeElement || document.activeElement === document.body;
    if (focusIn.current && lost) (root.current?.querySelector<HTMLElement>('[aria-expanded]') ?? root.current)?.focus({ preventScroll: true });
    else if (!root.current?.contains(document.activeElement)) focusIn.current = false;
  }, [listed, inCanvas]);
  const answers = (e: SyntheticEvent) => {
    const at = (e.target as Element).closest('.rl-asks')?.closest<HTMLElement>('[data-id]')?.dataset.id;
    const begun = task?.rows.find((x) => x.run?.dispatch_id === at && !!at)?.asks.map((a) => a.request_id);
    if (!line && !readOnly && begun?.some((id) => !answering?.includes(id))) setAnswering([...new Set([...(answering ?? []), ...begun])]);
  };

  const notes = <PlanCallNotes block={block} nameOf={nameOf} live={!line}
    went={(wp) => wentSince(byWp.get(wp), block.at)} dropped={(wp) => !!byWp.get(wp)?.dropped} has={(id) => !!plan && hasDispatch(plan, id)} />;
  const unread = failed && !plan ? (
    <p className="pc-note" role="status" data-testid="plan-card-unread">{t('chat.swarmOut.plan.unreadable')}{' '}
      <button type="button" className="rl-link" onClick={() => reloadPlan(block.planId)}>{t('swarmOut.hiveTab.tryAgain')}</button></p>
  ) : !task ? <p className="pc-note" role="status" data-testid="plan-card-loading">{t('swarmOut.loading')}</p> : null;
  const stale = answer.failed && (
    <p className="pc-note" role="status" data-testid="plan-card-stale">{t('swarmOut.runsUnreadable')}{' '}
      <button type="button" className="rl-link" onClick={reloadRuns}>{t('swarmOut.hiveTab.tryAgain')}</button></p>
  );
  const list = (only?: (x: TaskRow) => boolean) => task && (
    <TaskList task={task} now={now} settling={!answer.data} only={only} asksElsewhere={readOnly || line} onReload={reloadRuns}
      onOpen={(r) => setPopUp({ id: r.dispatch_id, order: task.rows.flatMap((x) => (x.run ? [x.run.dispatch_id] : [])) })} />
  );

  let body;
  if (line) {
    const ofCall = new Set([...block.sent, ...block.notSent].map((x) => x.wp));
    const said = <PlanCallSaid block={block} nameOf={nameOf} now={now} brief hint={place === 'after' ? t('chat.swarmOut.plan.above') : undefined} />;
    body = ofCall.size + block.dirty.length === 0 && block.did !== 'unsure' ? <div className="pc-line" data-testid="plan-card-bar">{said}</div> : (
      <>
        <button type="button" className="pc-line" data-testid="plan-card-bar" aria-expanded={callOpen} onClick={() => setCallOpen(!callOpen)}>
          {said}<span className="material-symbols-outlined icon-sm pc-more" aria-hidden>{callOpen ? 'expand_less' : 'expand_more'}</span></button>
        {callOpen && <TaskFrame className="pc-under" testid="plan-card-call">{unread}{stale}{notes}{list((x) => ofCall.has(wpOf(x)))}</TaskFrame>}
      </>
    );
  } else {
    const count = plan?.packages.length ?? 0;
    const one = task?.rows.length === 1;
    const end = finished && task && plan ? endedAt(plan, task, runs) : 0;
    const took = task?.rows.some((x) => x.state === 'merged' || x.state === 'done');
    const title = plan?.title || (block.title === block.planId ? '' : block.title);
    body = (
      <>
        <div className="pc-bar" data-testid="plan-card-bar"><PlanCallSaid block={block} nameOf={nameOf} now={now} /></div>
        <TaskFrame className="pc-in">
          {/* a task of one run is its row, as everywhere; without the row it is its title */}
          {!(one && listed && !finished) && (
            <header>
              <h3 data-testid="plan-card-title">{title ? displayTitle(title) : t('swarmOut.list.untitled', { count: count || block.sent.length })}</h3>
              {task && <small data-testid="plan-card-side">{!finished ? t('swarmOut.list.total', { count: task.rows.length })
                : [t(took ? 'chat.swarmOut.plan.ended.done' : 'chat.swarmOut.plan.ended.off'), end > 0 ? clock(new Date(end).toISOString(), now) : ''].filter(Boolean).join(' · ')}</small>}
            </header>
          )}
          {task && !(one && listed && !finished) && <TaskTally task={task} />}
          {unread}{stale}
          {inCanvas && !held && <p className="pc-note" data-testid="plan-card-in-canvas">{t('chat.swarmOut.plan.inCanvas')}</p>}
          {notes}
          {listed && list()}
        </TaskFrame>
        {((mine && !inCanvas) || (finished && !!task && !inCanvas) || (!readOnly && !!bridge.showSwarmOut)) && (
          <footer>
            {finished && task && !inCanvas && (
              <button type="button" className="btn-sm btn-secondary" data-testid="plan-card-runs" aria-expanded={runsOpen} onClick={() => setRunsOpen(!runsOpen)}>
                {runsOpen ? t('chat.swarmOut.plan.hide') : t('chat.swarmOut.plan.show', { count: task.rows.length })}</button>
            )}
            {mine && !inCanvas && <button type="button" className="btn-sm btn-secondary" data-testid="plan-card-canvas"
              onClick={() => openCanvasRuns({ sessionId })}>{t('sessionRuns.viewInCanvas')}</button>}
            {!readOnly && bridge.showSwarmOut && <button type="button" className="btn-sm btn-secondary" data-testid="plan-card-swarm-out"
              onClick={() => bridge.showSwarmOut?.()}>{t('chat.swarmOut.dispatch.view')}</button>}
          </footer>
        )}
      </>
    );
  }
  return (
    <>
      <div ref={root} tabIndex={-1} className="pc" data-testid="plan-card" data-plan={block.planId} data-shape={line ? 'line' : 'card'}
        onFocus={() => { focusIn.current = true; }} onBlur={() => { focusIn.current = false; }} onInputCapture={answers} onClickCapture={answers}>
        {body}
      </div>
      {popUp && plan && (
        <TimedOverlay runs={runs} asks={asks} answered={answer.data?.answered ?? []} order={popUp.order} walk="runs" id={popUp.id}
          {...placesOf(plan)} onSelect={(id) => setPopUp((o) => (o ? { ...o, id } : o))} onSettled={() => undefined}
          onClose={() => setPopUp(null)} onReload={reloadRuns} />
      )}
    </>
  );
}

/** The card, drawn again only when its block (by its backend id) or the chat's session changes. */
export const PlanCard = memo(PlanCardView, (a, b) => a.block.cardId === b.block.cardId
  && a.block.compact === b.block.compact && a.sessionId === b.sessionId);
