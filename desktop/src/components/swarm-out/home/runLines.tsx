/**
 * runLines — one ended run as the list of every run shows it, and its parts.
 *
 *  - ``WhereTag``      "EC2", "AgentCore" or "SSH" and the machine's name
 *  - ``RunMeta``       Brain · Project Agent, then where it ran
 *  - ``StartAndTime``  when it started and its minutes, each named for what it measures
 *  - ``DoneRow``       the row: how it ended, its title, those, its cost; it opens the run
 */
import { useTranslation } from 'react-i18next';
import type { SwarmOutAsk, SwarmOutFleet, SwarmOutRun } from '../../../services/swarmOut';
import { EndLine } from '../EndLine';
import { outcomeOf, personSteps } from '../historyStats';
import { agentFacts } from '../live';
import { shownTitle } from '../runGroups';
import { stageLabel, stageOf } from '../runReview';
import { TONE_VAR } from '../tone';
import { carrierLabelKey, minutesText, runTime, runWhere, stamp, waitText } from '../where';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';

/** "EC2", "AgentCore" or "SSH" and the Hive's name. */
export function WhereTag({ r, fleet }: { r: SwarmOutRun; fleet: SwarmOutFleet | null }) {
  const { t } = useTranslation();
  const w = runWhere(r, fleet);
  const ac = w.carrier === 'agentcore';
  return (
    <span className="inline-flex items-center gap-1.5 min-w-0" data-testid="so-where" data-carrier={w.carrier}>
      <span className="px-1.5 rounded text-small leading-[16px] font-semibold whitespace-nowrap"
        style={ac
          ? { color: 'var(--color-zone-work)', background: 'color-mix(in srgb, var(--color-zone-work) 12%, transparent)', boxShadow: 'inset 0 0 0 1px color-mix(in srgb, var(--color-zone-work) 30%, transparent)' }
          : { color: 'var(--color-text-secondary)', background: 'var(--color-bg-chrome)', boxShadow: 'inset 0 0 0 1px var(--color-border)' }}>
        {t(carrierLabelKey(w.carrier))}
      </span>
      <span className="truncate text-[var(--color-text-secondary)]" title={w.raw} data-testid="so-where-name">{w.name}</span>
    </span>
  );
}

/** Brain · Project Agent, then where it ran. */
function RunMeta({ r, fleet }: { r: SwarmOutRun; fleet: SwarmOutFleet | null }) {
  const f = agentFacts(r);
  return (
    <div className={`flex flex-wrap items-center gap-x-3.5 gap-y-1 text-small ${muted} min-w-0`}>
      <span className="min-w-0 truncate" title={f.title} data-testid="so-brain">
        <b className={`font-semibold ${f.none ? muted : 'text-[var(--color-text)]'}`}>{f.brain}</b>{f.none ? '' : ` · ${f.agent}`}
      </span>
      <WhereTag r={r} fleet={fleet} />
    </div>
  );
}

/** "11/23 14:02 · Worked 18 min · waiting on agent 2 h": when it started and its minutes,
 *  each named for what it measures (where.runTime). */
export function StartAndTime({ r, now, asks = [], stacked = false }: {
  r: SwarmOutRun; now: number; asks?: SwarmOutAsk[]; stacked?: boolean;
}) {
  const { t } = useTranslation();
  const rt = runTime(r, now, asks);
  const strong = 'font-semibold text-[var(--color-text-secondary)]';
  const sep = <span className={dim}> · </span>;
  const worked = rt.phase === 'running' ? null : (
    <>
      <b className={strong}>{t(rt.partial ? 'swarmOut.board.time.workedAtLeast' : 'swarmOut.board.time.worked', { min: minutesText(t, rt.worked) })}</b>
      {rt.rounds > 1 && <>{sep}{t('swarmOut.board.time.rounds', { count: rt.rounds })}</>}
    </>
  );
  return (
    <span className={`inline-flex ${stacked ? 'flex-col items-end' : 'items-baseline gap-1.5'} text-small whitespace-nowrap tabular-nums ${muted}`}
      data-testid="so-when">
      <span>{stamp(r.sent_at)}</span>
      {!stacked && <span className={dim}>·</span>}
      <span data-testid="so-time" data-phase={rt.phase}>
        {rt.phase === 'running'
          ? <b className={strong}>{t('swarmOut.board.time.running', { min: minutesText(t, rt.min) })}</b>
          : worked}
        {rt.phase === 'waiting' && (
          <>{sep}<span style={rt.who === 'person' ? { color: TONE_VAR.attention } : undefined}>
            {t(rt.who === 'person' ? 'swarmOut.board.time.waitYou' : 'swarmOut.board.time.waitAgent', { dur: waitText(t, rt.waited) })}
          </span></>
        )}
      </span>
    </span>
  );
}

/** One run that ended, as the history lists it (with its cost under the time). */
export function DoneRow({ r, fleet, now, compact, onOpen, cost }: {
  r: SwarmOutRun; fleet: SwarmOutFleet | null; now: number; compact: boolean; onOpen: () => void;
  cost?: string | null;
}) {
  const { t } = useTranslation();
  const o = outcomeOf(r);
  const steps = personSteps(r) ?? 0;
  const mark = o === 'ok' ? { c: TONE_VAR.ok, s: '✓' } : o === 'warn' ? { c: TONE_VAR.attention, s: '!' }
    : o === 'open' ? { c: TONE_VAR.busy, s: '●' } : { c: 'var(--color-text-dim)', s: '–' };
  const stage = stageOf(r), name = shownTitle(r.title, r.wp);
  return (
    <div onClick={onOpen} data-title={r.title}
      className="sh-run-row"
      data-testid="so-done-row" data-outcome={o}>
      <span aria-hidden className="w-[18px] h-[18px] rounded-full grid place-items-center text-meta font-semibold"
        style={{ color: mark.c, background: `color-mix(in srgb, ${mark.c} 12%, transparent)` }}>{mark.s}</span>
      <span className="sr-only">{o === 'ok' ? t('swarmOut.hist.ok') : o === 'open' ? t('swarmOut.hist.open') : stageLabel(stage, r.why)}</span>
      <div className="min-w-0">
        <div className={`sh-run-name text-body ${o === 'off' ? muted : ''}`} title={name}>
          <button type="button" data-run-open onClick={(e) => { e.stopPropagation(); onOpen(); }}>{name}</button>
          {o !== 'ok' && <span className={`text-small ${dim}`}> · {stageLabel(stage, r.why)}</span>}
          {steps > 0 && <span className="text-small" style={{ color: TONE_VAR.attention }}> · {t('swarmOut.review.autonomy.steppedIn', { count: steps })}</span>}
        </div>
        <div className="mt-px"><RunMeta r={r} fleet={fleet} /></div>
        <EndLine r={r} testId="so-done" className="mt-px" />
      </div>
      <div className="sh-run-time">
        <StartAndTime r={r} now={now} stacked={compact} />
        {cost != null && <span className={`text-meta tabular-nums ${dim}`} data-testid="so-cost">{cost}</span>}
      </div>
    </div>
  );
}
