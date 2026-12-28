/**
 * Every try of a run and why it was sent back, oldest first: the earlier runs of the same piece
 * of work (a plan sent it again), then this run's own rounds, each ended by a "send back" of the
 * decision record (backend core/swarm_out_record). Nothing for a run that needed one.
 *
 * @exports RunTries
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { DispatchPlanAttempt, SwarmOutDecision, SwarmOutRun, SwarmOutStage } from '../../../services/swarmOut';
import { Go } from '../../look';
import { PopSection } from '../popParts';
import { clock, stageLabel, stageOf } from '../runReview';
import { runWhere } from '../where';

interface Try { key: string; text: string; when: string; now: boolean }
/** A reason longer than this is cut, with the way to all of it. */
const LONG = 240;

export function RunTries({ r, attempts, decisions, runs, now }: {
  r: SwarmOutRun; attempts: DispatchPlanAttempt[]; decisions: SwarmOutDecision[] | null; runs: SwarmOutRun[]; now: number;
}) {
  const { t } = useTranslation();
  const own: Try[] = [];
  const back = (decisions ?? []).filter((d) => d.decision === 'rerun' && !d.failed);
  for (const d of back) {
    const by = t(`swarmOut.runPage.tries.by.${d.by}`);
    own.push({ key: d.at, now: false, when: clock(d.at, now), text: d.why?.trim() ? t('swarmOut.runPage.tries.back', { by, why: d.why.trim() }) : t('swarmOut.runPage.tries.backNoWhy', { by }) });
  }
  own.push({ key: 'now', now: true, when: '', text: stageLabel(stageOf(r), r.why) });
  const rows = new Map(runs.map((x) => [x.dispatch_id, x]));
  const all = (attempts.some((a) => a.dispatch_id === r.dispatch_id) ? attempts : []).flatMap((a): Try[] => {
    if (a.dispatch_id === r.dispatch_id) return own;
    const x = rows.get(a.dispatch_id);
    const stage = (x ? stageOf(x) : a.stage) as SwarmOutStage | null;
    return [{ key: a.dispatch_id, now: false, when: a.ended ? t('swarmOut.review.attempts.span', { from: clock(a.sent_at, now), to: clock(a.ended, now) }) : t('swarmOut.review.attempts.sent', { at: clock(a.sent_at, now) }),
      text: [stage ? stageLabel(stage, x?.why) : null, x && x.hive === a.hive ? runWhere(x, null).name : a.hive].filter(Boolean).join(' · ') }];
  });
  const tries = all.length ? all : own;
  if (tries.length < 2) return null;
  return (
    <PopSection icon="history" hue={5} title={t('swarmOut.runPage.tries.title', { count: tries.length })} testId="run-page-tries">
      <ol className="lk-card rp-pad">
        {tries.map((x, i) => (
          <li key={x.key} className="rp-try" data-now={x.now || undefined} data-testid="run-page-try">
            <b>{t('swarmOut.runPage.tries.nth', { n: i + 1 })}</b>
            <Reason text={x.text} />
            <small>{x.when}</small>
          </li>
        ))}
      </ol>
    </PopSection>
  );
}

function Reason({ text }: { text: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const long = text.length > LONG;
  return (
    <span className="min-w-0">
      <span className={`whitespace-pre-wrap break-words ${long && !open ? 'line-clamp-3' : ''}`}>{text}</span>
      {long && <span className="rp-more"><Go down aria-expanded={open} onClick={() => setOpen((v) => !v)}>{t(open ? 'swarmOut.pop.less' : 'swarmOut.runPage.tries.all')}</Go></span>}
    </span>
  );
}
