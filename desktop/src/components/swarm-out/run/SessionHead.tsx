/**
 * The head of a run's Hive session at the right of its page: back to the dispatch chat, the
 * run's name, its machine, and whether it runs, can be talked to, or is read only.
 *
 * @exports SessionHead, SessionState
 */
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useSharedRuns } from '../runsPoll';
import { usePlans } from '../PlanView';
import { shownTitle } from '../runGroups';
import { runWhere } from '../where';
import { runTask } from './planOf';

export type SessionState = 'running' | 'open' | 'readOnly' | 'away';

export function SessionHead({ sid, title, state, onBack, named }: {
  sid: string | null;
  /** the tab's own title, while the run is not listed */
  title: string; state: SessionState; onBack: () => void;
  /** what the run is called here, for who has to name it later */
  named: React.RefObject<string>;
}) {
  const { t } = useTranslation();
  const runs = useSharedRuns(true).data?.runs;
  const run = runs?.find((r) => sid !== null && r.session_id === sid);
  // read once: only for the name the page has too
  const plans = usePlans({ scope: 'all' }, false);
  const name = run && runs ? shownTitle(run.title, runTask(run, runs, plans)?.wp ?? run.wp) : title;
  useEffect(() => { named.current = name; }, [name, named]);
  return (
    <div className="rp-session-head" data-testid="run-session-head">
      <button type="button" className="rp-back" onClick={onBack} title={t('swarmOut.runPage.backToDispatch')} data-testid="run-session-back">
        <span className="material-symbols-outlined icon-sm" aria-hidden>arrow_back</span>{t('swarmOut.runPage.dispatch')}</button>
      <span className="material-symbols-outlined icon-sm" aria-hidden data-testid="hive-tab-icon">cloud</span>
      <b title={name}>{name}</b>
      {run && <small title={runWhere(run, null).raw}>{runWhere(run, null).name}</small>}
      <span className="rp-session-state" data-state={state} data-testid="run-session-state" role="status">
        <i aria-hidden />{t(`swarmOut.runPage.state.${state}`)}</span>
    </div>
  );
}
