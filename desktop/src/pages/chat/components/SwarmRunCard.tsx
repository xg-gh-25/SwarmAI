/**
 * SwarmRunCard — a Swarm Run in its lead run's chat (design
 * docs/design/2026-10-31-swarm-run.md §5.9; mock Knowledge/Mockups/2026-10-31-swarm-run-card.html).
 *
 * It answers one question: is the run going, and is anything asked of me? Under one head
 * line, in a plain card (components/look), (the run's title, "Brain · lead run <profile> · N children", what the children cost on
 * Hives, the run's state, and "Stop all") it lists the run's children: how many are in each
 * state and the shared numbered list (components/swarm-out/list, as the Swarm Out page and a
 * plan card draw a task), from the run's plan (GET /swarm-out/plans?run=), so a child not
 * sent yet is there too, in its step. A run whose plan was not read has its children in the
 * run list (RunList) instead. A child opens in the pop-up, where its commands are.
 * Taking or correcting a child is its lead run's, so nothing here offers accept or rerun; a
 * child waiting for the lead run is not "waiting for you". The block is the backend's
 * (core/swarm_run_card); the rows come from the shared runs poll, the head from
 * /swarm-out/swarm-runs/<run>.
 *
 * @exports SwarmRunCard
 */
import './planCard.css';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmRunContent } from '../../../types';
import { swarmOutService, type SwarmRunView } from '../../../services/swarmOut';
import { RunList } from '../../../components/swarm-out/RunList';
import { RunOverlay } from '../../../components/swarm-out/RunOverlay';
import { Act } from '../../../components/look';
import { TaskFrame, TaskList, TaskTally } from '../../../components/swarm-out/list/TaskCard';
import { taskOfPlan } from '../../../components/swarm-out/list/taskModel';
import { placesOf, usePlans } from '../../../components/swarm-out/PlanView';
import { useNow } from '../../../hooks/useNow';
import { DISPATCH_POLL_MS, reloadRunsPoll, useRunsPoll } from './DispatchCard';

const LIVE = new Set(['active', 'paused']);

/** The card's head, polled while the lead run is going; once it has ended (delivered,
 *  abandoned, failed) it no longer changes, so polling stops. */
function useView(runId: string): { view: SwarmRunView | null; failed: boolean; reload: () => void } {
  const [view, setView] = useState<SwarmRunView | null>(null);
  const [failed, setFailed] = useState(false);
  const [tick, setTick] = useState(0);
  const ended = view != null && !LIVE.has(view.status);
  useEffect(() => {
    let gone = false;
    const load = () => swarmOutService.swarmRun(runId)
      .then((v) => { if (!gone) { setView(v); setFailed(false); } })
      .catch(() => { if (!gone) setFailed(true); });
    load();
    if (ended) return () => { gone = true; };
    const timer = window.setInterval(load, DISPATCH_POLL_MS);
    return () => { gone = true; window.clearInterval(timer); };
  }, [runId, tick, ended]);
  return { view, failed, reload: () => setTick((n) => n + 1) };
}

export function SwarmRunCard({ block }: { block: SwarmRunContent }) {
  const { t } = useTranslation();
  const all = useRunsPoll();
  const { view, failed, reload } = useView(block.runId);
  const [stopping, setStopping] = useState(false);
  const [stopFailed, setStopFailed] = useState(false);
  const now = useNow(true, 30_000);
  const runs = (all?.runs ?? []).filter((r) => r.parent_run === block.runId);
  // the run's plan, read again while the run goes (once it ended it no longer changes)
  const plans = usePlans({ run: block.runId }, view == null || LIVE.has(view.status));
  const plan = plans?.[0];
  const task = plan && plan.packages.length > 0 ? taskOfPlan(plan, all?.runs ?? [], all?.asks ?? [], now) : null;
  const [popUp, setPopUp] = useState<{ id: string; order: string[] } | null>(null);
  const sessions = new Set(runs.map((r) => r.session_id).filter(Boolean));
  const asks = (all?.asks ?? []).filter((a) => sessions.has(a.session_id));
  const answered = (all?.answered ?? []).filter((a) => sessions.has(a.session_id));
  const onReload = () => { reloadRunsPoll(); reload(); };
  // the person's stop needs the run: none shown while it cannot be read or has ended
  const live = view != null && LIVE.has(view.status);
  const project = view?.project ?? block.project ?? '';
  const count = view?.children ?? runs.length;
  return (
    <div className="lk-card pc-run" data-testid="swarm-run-card">
      <header>
        <div>
          <h3>{t('swarmOut.review.swarmRun.title', { title: view?.title ?? block.runId })}</h3>
          <p className="pc-note" data-testid="swarm-run-meta">
            {t('swarmOut.review.swarmRun.meta', { project, profile: view?.profile ?? '—', count })}
            {view?.children_cost_usd != null && <> · {t('swarmOut.review.swarmRun.cost', { cost: view.children_cost_usd.toFixed(2) })}</>}
            {view && <> · {t(`swarmOut.review.swarmRun.status.${view.status}`, { defaultValue: view.status })}</>}
          </p>
          {failed && !view && <p className="pc-note">{t('swarmOut.review.swarmRun.unreadable')}</p>}
          {stopFailed && <p className="pc-note" data-kind="failed" role="alert" data-testid="swarm-run-stop-failed">{t('swarmOut.review.swarmRun.stopAllFailed')}</p>}
        </div>
        {live && runs.some((r) => r.state === 'running' || r.state === 'waiting') && (
          <Act small icon="stop_circle" danger disabled={stopping} data-testid="swarm-run-stop-all" title={t('swarmOut.review.swarmRun.stopAllDoes')}
            onClick={() => {
              setStopping(true); setStopFailed(false);
              swarmOutService.stopSwarmRun(block.runId)
                .then((r) => { if (r.not_stopped.length) setStopFailed(true); onReload(); })
                .catch(() => setStopFailed(true)).finally(() => setStopping(false));
            }}>{t('swarmOut.review.swarmRun.stopAll')}</Act>
        )}
      </header>
      {task ? (
        <TaskFrame testid="swarm-run-plan">
          {plan?.error && <p className="rl-note">{t('swarmOut.plan.unreadable', { why: plan.error })}</p>}
          <TaskTally task={task} />
          <TaskList task={task} now={now} settling={!all} onReload={onReload}
            onOpen={(r) => setPopUp({ id: r.dispatch_id, order: task.rows.flatMap((x) => (x.run ? [x.run.dispatch_id] : [])) })} />
        </TaskFrame>
      ) : !plans ? <p className="pc-note" role="status">{t('swarmOut.loading')}</p>
        : <RunList runs={runs} asks={asks} answered={answered} now={now} onReload={onReload} compact />}
      {popUp && (
        <RunOverlay runs={all?.runs ?? []} asks={all?.asks ?? []} answered={all?.answered ?? []} order={popUp.order} walk="runs"
          id={popUp.id} now={now} {...(plan ? placesOf(plan) : {})} onSelect={(id) => setPopUp((o) => (o ? { ...o, id } : o))} onSettled={() => undefined}
          onClose={() => setPopUp(null)} onReload={onReload} />
      )}
    </div>
  );
}
