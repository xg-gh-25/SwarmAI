/**
 * What stands in the place of a Hive session's conversation while there is none to show: why it
 * cannot be read, with a way to try again when that may help, or that nothing was said yet.
 * Never the app's welcome page.
 *
 * Whether a closed session was discarded or simply kept nothing is the run's to say (its row);
 * one not listed says both.
 *
 * @exports SessionEmpty, SessionGap
 */
import { useTranslation } from 'react-i18next';
import { stageOf } from '../runReview';
import { useSharedRuns } from '../runsPoll';
import { isDiscarded } from '../stage';

/** ``closed``: the Host opens it no more; ``ended``: its machine closed; ``continued``: the same,
 *  and the run went on in another session; ``unreachable``: it does
 *  not answer now; ``unread``: reading it failed; ``none``: it was read and holds nothing */
export type SessionGap = 'closed' | 'ended' | 'continued' | 'unreachable' | 'unread' | 'none';

export function SessionEmpty({ sid, gap, onRetry }: { sid: string | null; gap: SessionGap; onRetry: () => void }) {
  const { t } = useTranslation();
  const run = useSharedRuns(true).data?.runs.find((r) => sid !== null && r.session_id === sid);
  const why = gap !== 'closed' ? (gap === 'ended' ? 'nothingKept' : gap)
    : !run ? 'closed' : isDiscarded(run) ? 'discarded' : stageOf(run) === 'closed' ? 'closed' : 'nothingKept';
  const again = why === 'unreachable' || why === 'unread';
  return (
    <div className="rp-gap" data-testid="run-session-empty" data-why={why} role={why === 'none' ? undefined : 'alert'}>
      <span className="material-symbols-outlined icon-lg" aria-hidden>{why === 'none' ? 'forum' : again ? 'cloud_off' : 'inventory_2'}</span>
      <b>{t(`swarmOut.runPage.empty.${why}.title`)}</b>
      <p>{t(`swarmOut.runPage.empty.${why}.says`)}</p>
      {again && <button type="button" className="btn-md btn-secondary" onClick={onRetry} data-testid="hive-tab-retry">{t('swarmOut.hiveTab.tryAgain')}</button>}
    </div>
  );
}
