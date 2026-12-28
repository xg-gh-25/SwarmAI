/**
 * A run's facts in one line, the same in the pop-up and on the page: its Brain, where it ran,
 * for how long and for how much; the plan and the Swarm Run it belongs to.
 *
 * @exports RunFacts
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type SwarmOutRun } from '../../../services/swarmOut';
import { brainLabel } from '../live';
import { muted } from '../popParts';
import { stageOf, waitsOnPerson } from '../runReview';
import { durText, WARN_TEXT } from '../runText';
import { runTime, runWhere } from '../where';

export function RunFacts({ r, plan = null, state = null, now }: {
  r: SwarmOutRun; plan?: string | null;
  /** its state in a word (the page's head) */
  state?: string | null;
  now: number;
}) {
  const { t } = useTranslation();
  const where = runWhere(r, null);
  const time = runTime(r, now);
  // a run that waits for an answer is still running, with nothing to count but when it was sent
  const going = time.phase === 'running' ? time.min
    : stageOf(r) === 'needs_answer' && r.result?.active_s == null ? Math.max(0, (now - Date.parse(r.sent_at)) / 60000) : null;
  const took = going != null ? t('swarmOut.pop.runningFor', { dur: durText(t, going * 60) })
    : r.result?.active_s ? t(r.result.active_partial ? 'swarmOut.pop.tookAtLeast' : 'swarmOut.pop.took', { dur: durText(t, r.result.active_s) }) : null;
  const cost = r.result?.cost_usd;
  const parts = [brainLabel(r), where.name, state, took, cost != null ? `${r.result?.cost_partial ? '≥ ' : ''}$${cost.toFixed(1)}` : null].filter(Boolean).join(' · ');
  return (
    <div className={`mt-0.5 break-words text-small ${muted}`} data-testid="swarm-out-review-meta">
      {plan && <><span data-testid="swarm-out-review-plan">{plan}</span> · </>}
      <span title={where.raw}>{parts}</span>
      {/* waiting on the person, the state itself says it */}
      {r.cleanup_soon && !waitsOnPerson(r) && <span style={{ color: WARN_TEXT }} data-testid="swarm-out-review-cleanup-soon"> · {t('swarmOut.review.cleanupSoon')}</span>}
      {r.parent_run && (
        <span className="block" data-testid="swarm-out-child-of"><ParentRun runId={r.parent_run} /> · {t('swarmOut.review.swarmRun.takenByLead')}</span>
      )}
    </div>
  );
}

/** "part of Swarm Run “<its title>”": the lead run's title once read, its id until then
 *  (or when it cannot be read). */
function ParentRun({ runId }: { runId: string }) {
  const { t } = useTranslation();
  const [title, setTitle] = useState<string | null>(null);
  useEffect(() => {
    let gone = false;
    swarmOutService.swarmRun(runId).then((v) => { if (!gone && v?.title) setTitle(v.title); }).catch(() => {});
    return () => { gone = true; };
  }, [runId]);
  return <span data-testid="swarm-out-child-of-run">{t('swarmOut.review.swarmRun.childOf', { run: title ?? runId })}</span>;
}
