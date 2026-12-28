/**
 * SessionRuns — the Canvas's Hive Runs: the runs one chat answers for (../runsPoll
 * sessionScope), drawn with the shared list (contract docs/design/
 * 2026-12-28-swarm-out-and-settings.md, "Hive Runs in the Canvas"). A run opens in the
 * pop-up. It polls nothing itself: the caller gives the shared answer.
 *
 * Exports: SessionRuns, tasksOf (the board's pieces that run, as tasks)
 */
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutAsk, SwarmOutRun, SwarmOutRuns } from '../../../services/swarmOut';
import { openSwarmOutSettings } from '../../common/settingsEvents';
import { errorLabel } from '../live';
import { usePlans } from '../PlanView';
import { boardPieces, doneDays, type Piece } from '../runGroups';
import { boardParts } from '../runReview';
import { RunOverlay } from '../RunOverlay';
import { sessionScope } from '../runsPoll';
import { SwarmOutWaitCard } from '../SwarmOutWaitCard';
import { waitingUnasked } from '../useSwarmOutActivity';
import { DoneList, UnsentLine } from './DoneList';
import { TaskCard, TaskFrame } from './TaskCard';
import { taskOfGroup, taskOfRun, type TaskView } from './taskModel';

export function tasksOf(running: Piece[], asks: SwarmOutAsk[]): TaskView[] {
  return running.map((p) => (p.kind === 'group' ? taskOfGroup(p.group, asks)
    : taskOfRun(p.run, p.you, asks, { key: p.key, attempt: p.attempt, wp: p.wp })));
}

export function SessionRuns({ sessionId, data: all, failed, reload, now, onShowAll }: {
  sessionId: string | null; data: SwarmOutRuns | null; failed: boolean; reload: () => void; now?: number;
  /** everything, in Swarm Out */
  onShowAll?: () => void;
}) {
  const { t } = useTranslation();
  const at = now ?? Date.now();
  const data = useMemo(() => sessionScope(all, sessionId), [all, sessionId]);
  const plans = usePlans({ session: sessionId });
  const [open, setOpen] = useState<{ id: string; order: string[] } | null>(null);
  const runs = data?.runs ?? [], asks = data?.asks ?? [];
  const { live, recent, you } = boardParts(runs, asks, at);
  const pieces = boardPieces({ live, recent, you, all: all?.runs ?? [], plans, asks, now: at });
  const tasks = tasksOf(pieces.running, asks);
  const days = doneDays(pieces.done, at);
  const onHive = asks.filter((a) => a.refused && !runs.some((r) => r.hive_id === a.hive_id && r.session_id === a.session_id));
  const unasked = data ? waitingUnasked(data) : [];
  const openRun = (r: SwarmOutRun) => setOpen({ id: r.dispatch_id, order: pieces.walk.includes(r.dispatch_id) ? pieces.walk : [r.dispatch_id] });
  const list = { now: at, onOpen: openRun, onReload: reload };
  return (
    <TaskFrame testid="so-session-runs">
      {failed && <p className="rl-note">{t('swarmOut.runsUnreadable')} <button type="button" className="rl-link" onClick={reload}>{t('swarmOut.hiveTab.tryAgain')}</button></p>}
      {(data?.errors ?? []).map((e) => <p key={e} className="rl-note">{errorLabel(e)}</p>)}
      {!data && !failed && <p className="rl-note" role="status">{t('swarmOut.loading')}</p>}
      {(onHive.length > 0 || unasked.length > 0) && (
        <div data-testid="so-on-hive-page">
          <p className="rl-note">{t(onHive.length ? 'swarmOut.waiting.refused' : 'swarmOut.waiting.unasked')}{' '}
            <button type="button" className="rl-link" onClick={openSwarmOutSettings}>{t('swarmOut.board.fleetSettings')}</button></p>
          {onHive.map((a) => <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={reload} />)}
        </div>
      )}
      {tasks.map((x) => <TaskCard key={x.key} task={x} {...list} />)}
      {data && tasks.length === 0 && <p className="rl-none" data-testid="so-session-none">{t('sessionRuns.verdictNone')}</p>}
      <UnsentLine plans={pieces.unsent} runs={all?.runs ?? []} asks={asks} {...list} />
      <DoneList days={days} {...list} />
      <p className="rl-foot" data-testid="so-session-footer">{t('sessionRuns.footer')}
        {onShowAll && <> · <button type="button" className="rl-link" onClick={onShowAll} data-testid="so-session-all">{t('sessionRuns.allInSwarmOut')}</button></>}</p>
      {open && (
        <RunOverlay runs={all?.runs ?? []} asks={all?.asks ?? []} answered={all?.answered ?? []} order={open.order} walk="runs" id={open.id} now={at}
          places={pieces.places} attempts={pieces.attempts}
          onSelect={(id) => setOpen((o) => (o ? { ...o, id } : o))}
          onSettled={(id) => setOpen((o) => (o ? { ...o, order: o.order.filter((x) => x !== id) } : o))}
          onClose={() => setOpen(null)} onReload={reload} />
      )}
    </TaskFrame>
  );
}
