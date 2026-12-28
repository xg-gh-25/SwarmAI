/**
 * runLines — one ended run as the list of every run shows it, and its parts.
 *
 *  - ``WhereTag``      "EC2", "AgentCore" or "SSH" and the machine's name
 *  - ``RunMeta``       Brain · Project Agent, then where it ran
 *  - ``StartAndTime``  when it started and its minutes, each named for what it measures
 *  - ``DoneRow``       the row: how it ended, its title, those, its cost; it is the button that
 *                      opens the run
 */
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutAsk, SwarmOutFleet, SwarmOutRun } from '../../../services/swarmOut';
import { Chevron, Icon, Tag } from '../../look';
import { EndLine } from '../EndLine';
import { outcomeOf, personSteps } from '../historyStats';
import { agentFacts } from '../live';
import { shownTitle } from '../runGroups';
import { stageLabel, stageOf } from '../runReview';
import { carrierLabelKey, minutesText, runTime, runWhere, stamp, waitText } from '../where';

/** "EC2", "AgentCore" or "SSH" and the Hive's name. */
export function WhereTag({ r, fleet }: { r: SwarmOutRun; fleet: SwarmOutFleet | null }) {
  const { t } = useTranslation();
  const w = runWhere(r, fleet);
  return (
    <span className="inline-flex items-center gap-1.5 min-w-0" data-testid="so-where" data-carrier={w.carrier}>
      <Tag hue={w.carrier === 'agentcore' ? 3 : undefined}>{t(carrierLabelKey(w.carrier))}</Tag>
      <span className="truncate text-[var(--color-text-secondary)]" title={w.raw} data-testid="so-where-name">{w.name}</span>
    </span>
  );
}

/** Brain · Project Agent, then where it ran. */
function RunMeta({ r, fleet }: { r: SwarmOutRun; fleet: SwarmOutFleet | null }) {
  const f = agentFacts(r);
  return (
    <span className="sh-run-meta">
      <span className="lk-cut" title={f.title} data-testid="so-brain">{f.brain}{f.none ? '' : ` · ${f.agent}`}</span>
      <WhereTag r={r} fleet={fleet} />
    </span>
  );
}

/** "11/23 14:02 · Worked 18 min · waiting on agent 2 h": when it started and its minutes,
 *  each named for what it measures (where.runTime). */
export function StartAndTime({ r, now, asks = [] }: { r: SwarmOutRun; now: number; asks?: SwarmOutAsk[] }) {
  const { t } = useTranslation();
  const rt = runTime(r, now, asks);
  const worked = rt.phase === 'running' ? null : (
    <>
      <b>{t(rt.partial ? 'swarmOut.board.time.workedAtLeast' : 'swarmOut.board.time.worked', { min: minutesText(t, rt.worked) })}</b>
      {rt.rounds > 1 && <> · {t('swarmOut.board.time.rounds', { count: rt.rounds })}</>}
    </>
  );
  return (
    <span className="sh-when" data-testid="so-when">
      <span>{stamp(r.sent_at)}</span>
      <span data-testid="so-time" data-phase={rt.phase}>
        {rt.phase === 'running' ? <b>{t('swarmOut.board.time.running', { min: minutesText(t, rt.min) })}</b> : worked}
        {rt.phase === 'waiting' && (
          <> · <span className={rt.who === 'person' ? 'text-[var(--h)]' : undefined} data-hue="soon">
            {t(rt.who === 'person' ? 'swarmOut.board.time.waitYou' : 'swarmOut.board.time.waitAgent', { dur: waitText(t, rt.waited) })}
          </span></>
        )}
      </span>
    </span>
  );
}

const MARK = { ok: 'check', warn: 'priority_high', open: 'play_circle', off: 'remove' } as const;

/** One run that ended, as the history lists it (with its cost under the time). It opens the run. */
export function DoneRow({ r, fleet, now, onOpen, cost }: {
  r: SwarmOutRun; fleet: SwarmOutFleet | null; now: number; onOpen: () => void;
  cost?: string | null;
}) {
  const { t } = useTranslation();
  const id = useId();
  const o = outcomeOf(r);
  const steps = personSteps(r) ?? 0;
  const stage = stageOf(r), name = shownTitle(r.title, r.wp);
  return (
    <button type="button" onClick={onOpen} data-run-open data-title={r.title} className="lk-row sh-run text-left" aria-labelledby={`${id}o ${id}t`} aria-describedby={`${id}m ${id}w`}
      data-testid="so-done-row" data-outcome={o}>
      <span className="sh-run-mark"><Icon n={MARK[o]} /></span>
      <span className="sr-only" id={`${id}o`}>{o === 'ok' ? t('swarmOut.hist.ok') : o === 'open' ? t('swarmOut.hist.open') : stageLabel(stage, r.why)}</span>
      <span className="lk-say" id={`${id}m`}>
        <span className="sh-run-name"><span className="sh-name" id={`${id}t`} title={name}>{name}</span>
          {o !== 'ok' && <Tag hue={o === 'open' ? 'run' : o === 'warn' ? 'soon' : 'off'}>{stageLabel(stage, r.why)}</Tag>}
          {steps > 0 && <Tag hue="soon">{t('swarmOut.review.autonomy.steppedIn', { count: steps })}</Tag>}</span>
        <RunMeta r={r} fleet={fleet} />
        <EndLine r={r} testId="so-done" />
      </span>
      <span className="sh-run-time" id={`${id}w`}>
        <StartAndTime r={r} now={now} />
        {cost != null && <span className="sh-val" data-testid="so-cost">{cost}</span>}
      </span>
      <Chevron />
    </button>
  );
}
