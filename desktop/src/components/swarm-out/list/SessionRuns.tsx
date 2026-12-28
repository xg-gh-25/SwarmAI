/**
 * SessionRuns — the Canvas's Hive Runs: the runs one chat answers for (../runsPoll
 * sessionScope), drawn with the shared list (contract docs/design/
 * 2026-12-28-swarm-out-and-settings.md, "Hive Runs in the Canvas"), on the Canvas's own ground:
 * no card around a task and no tint. A run opens in the pop-up. It polls nothing itself: the caller gives the shared answer.
 *
 * Exports: SessionRuns
 */
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutRun, SwarmOutRuns } from '../../../services/swarmOut';
import { Act, Go } from '../../look';
import { openSwarmOutSettings } from '../../common/settingsEvents';
import { usePlans } from '../PlanView';
import { boardPieces, doneDays } from '../runGroups';
import { boardParts } from '../runReview';
import { RunOverlay } from '../RunOverlay';
import { sessionScope } from '../runsPoll';
import { SwarmOutWaitCard } from '../SwarmOutWaitCard';
import { waitingUnasked } from '../waits';
import { DoneList, UnsentLine } from './DoneList';
import { TaskCard, TaskFrame } from './TaskCard';
import { tasksOf } from './taskModel';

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
  const openRun = (r: SwarmOutRun, order?: string[]) => setOpen({ id: r.dispatch_id,
    order: order ?? (pieces.walk.includes(r.dispatch_id) ? pieces.walk : [r.dispatch_id]) });
  const list = { now: at, onOpen: openRun, onReload: reload, settling: plans === null };
  return (
    <TaskFrame className="rl-bare" testid="so-session-runs">
      {failed && <p className="rl-note" role="status">{t('swarmOut.runsUnreadable')} <Act small icon="refresh" onClick={reload}>{t('swarmOut.hiveTab.tryAgain')}</Act></p>}
      {!data && !failed && <p className="rl-note" role="status">{t('swarmOut.loading')}</p>}
      {(onHive.length > 0 || unasked.length > 0) && (
        <div data-testid="so-on-hive-page">
          <p className="rl-note">{t(onHive.length ? 'swarmOut.waiting.refused' : 'swarmOut.waiting.unasked')}{' '}
            <Go onClick={openSwarmOutSettings}>{t('swarmOut.board.fleetSettings')}</Go></p>
          {onHive.map((a) => <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={reload} />)}
        </div>
      )}
      {tasks.map((x) => <TaskCard key={x.key} task={x} {...list} />)}
      {data && tasks.length === 0 && <p className="rl-none" data-testid="so-session-none">{t('sessionRuns.verdictNone')}</p>}
      {/* that nothing of a plan runs is known from the runs */}
      {data && <UnsentLine plans={pieces.unsent} runs={all?.runs ?? []} asks={asks} {...list} />}
      <DoneList days={days} {...list} />
      <p className="rl-foot" data-testid="so-session-footer">{t('sessionRuns.footer')}
        {onShowAll && <Go onClick={onShowAll} data-testid="so-session-all">{t('sessionRuns.allInSwarmOut')}</Go>}</p>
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
