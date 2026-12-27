/**
 * The run pop-up's right column (design docs/design/2026-12-27-hive-run-popup.md §4.5): the
 * run's way with its times, the automatic checks, and the way into its records. It never says
 * the state again: what the run waits for is the bar's (./RunStateBar).
 *
 * @exports RunSide
 */
import { lazy, Suspense } from 'react';
import { useTranslation } from 'react-i18next';
import type { DispatchPlanAttempt, SwarmOutAsk, SwarmOutDecision, SwarmOutOwner, SwarmOutResult, SwarmOutRun, SwarmOutStage } from '../../services/swarmOut';
import { muted, PopSection } from './popParts';
import { checkGroups, runProgress } from './runProgress';
import type { RecordKey } from './RunRecord';
import { clock, stageLabel, stageOf } from './runReview';
import { WARN_TEXT } from './runText';
import { runWhere } from './where';

// only a merged run shows it: kept out of the startup chunk
const ShipChip = lazy(() => import('../ship/ShipChip').then((m) => ({ default: m.ShipChip })));

export function RunSide({ r, res, runs, color, owner, decisions, attempts, records, open, onOpen, asks, now }: {
  r: SwarmOutRun; res: SwarmOutResult | null; runs: SwarmOutRun[];
  /** the state's colour: what marks the step the run stands at */
  color: string;
  owner: SwarmOutOwner | null | undefined; decisions: SwarmOutDecision[] | null;
  attempts: DispatchPlanAttempt[];
  records: { key: RecordKey; figure: string }[]; open: RecordKey | null; onOpen: (k: RecordKey) => void;
  asks: SwarmOutAsk[];
  now: number;
}) {
  const { t } = useTranslation();
  const steps = runProgress(t, r, now, { owner, decisions, asks });
  const checks = checkGroups(res);
  const inferred = res?.checks_inferred === true;
  const recorded = !inferred && res?.checks_from_record === true;
  return (
    <>
      <PopSection title={t('swarmOut.pop.progress')}>
        <ol className="m-0 list-none p-0" data-testid="swarm-out-card-track">
          {steps.map((s, i) => (
            <li key={s.key} className={`relative pb-3 pl-[22px] text-body leading-[1.4] ${s.state === 'on' ? 'font-semibold text-[var(--color-text)]' : s.state === 'done' ? 'text-[var(--color-text-secondary)]' : muted}`}
              aria-current={s.state === 'on' ? 'step' : undefined} data-testid="swarm-out-card-station" data-station={s.key} data-state={s.state}>
              <span aria-hidden className="absolute left-[2px] top-[5px] h-[9px] w-[9px] rounded-full"
                style={s.state === 'on' ? { background: color, boxShadow: `0 0 0 4px color-mix(in srgb, ${color} 20%, transparent)` }
                  : s.state === 'done' ? { background: 'var(--color-text-muted)' }
                    : { border: '1.5px solid var(--color-text-dim)' }} />
              {i < steps.length - 1 && <span aria-hidden className="absolute -bottom-px left-[6px] top-[18px] w-px bg-[var(--color-border)]" />}
              {s.label}
              {s.detail && <small className={`block break-words text-small font-normal tabular-nums ${muted}`}>{s.detail}</small>}
              {/* a merged run: where its change stands after that (pushed, CI, shipped) */}
              {s.key === 'land' && r.settle?.code === 'landed' && (
                <Suspense fallback={null}>
                  <span className="mt-1 block font-normal empty:hidden">
                    <ShipChip owner={{ kind: 'dispatch', id: r.dispatch_id }} landed landedAt={r.settle.settled?.at ?? null}
                      repoNames={(r.repos ?? []).map((x) => x.name || x.dir.split(/[\\/]/).filter(Boolean).pop() || x.dir)} testid="swarm-out-card-ship" />
                  </span>
                </Suspense>
              )}
            </li>
          ))}
        </ol>
        {attempts.length > 1 && <Attempts attempts={attempts} runs={runs} now={now} />}
      </PopSection>
      {checks.length > 0 && (
        <PopSection title={t('swarmOut.pop.checks.title')} testId="swarm-out-review-acceptance"
          note={inferred ? <span data-testid="swarm-out-review-checks-inferred">{t('swarmOut.review.check.inferred')}</span>
            : recorded ? <span data-testid="swarm-out-review-checks-recorded">{t('swarmOut.review.check.fromRecord')}</span> : undefined}>
          <div className="flex flex-col gap-1 text-body">
            {checks.map((c) => (
              <div key={c.status} data-testid="swarm-out-review-check" data-status={c.status} data-ok={!c.missed} title={c.missed ? undefined : c.ids.join(', ')}>
                <div className="flex justify-between gap-3" style={c.missed ? { color: WARN_TEXT } : undefined}>
                  <span className={c.missed ? '' : muted}>{t(`swarmOut.pop.checks.${c.status}`)}</span>
                  <span className="whitespace-nowrap tabular-nums">{t('swarmOut.pop.checks.n', { count: c.ids.length })}</span>
                </div>
                {c.missed && <div className={`break-words text-small ${muted}`}>{c.ids.join(', ')}</div>}
              </div>
            ))}
          </div>
        </PopSection>
      )}
      {records.length > 0 && (
        <PopSection title={t('swarmOut.pop.record.title')}>
          <div className="flex flex-col" data-testid="swarm-out-review-records">
            {records.map((x) => (
              <button key={x.key} type="button" onClick={() => onOpen(x.key)} aria-pressed={open === x.key} data-testid={`swarm-out-review-tab-${x.key}`}
                className={`flex w-full justify-between gap-3 py-1 text-left text-body hover:text-[var(--color-text)] hover:underline ${
                  open === x.key ? 'font-semibold text-[var(--color-text)]' : 'text-[var(--color-text-secondary)]'}`}>
                <span>{t(`swarmOut.pop.record.${x.key}`)}</span>
                <span className={`whitespace-nowrap font-normal tabular-nums ${muted}`}>{x.figure}</span>
              </button>
            ))}
          </div>
        </PopSection>
      )}
    </>
  );
}

/** Every dispatch of the same work package, the latest first: how it stands, on which
 *  machine, and when. Read only. */
function Attempts({ attempts, runs, now }: { attempts: DispatchPlanAttempt[]; runs: SwarmOutRun[]; now: number }) {
  const { t } = useTranslation();
  const rows = new Map(runs.map((r) => [r.dispatch_id, r]));
  return (
    <div className="border-t border-[var(--color-border)] pt-2.5" data-testid="swarm-out-review-attempts">
      <div className={`mb-1 text-small ${muted}`}>{t('swarmOut.review.attempts.title')}</div>
      {attempts.map((a, i) => ({ a, n: i + 1 })).reverse().map(({ a, n }) => {
        const r = rows.get(a.dispatch_id);
        const stage = (r ? stageOf(r) : a.stage) as SwarmOutStage | null;
        // the machine as the person calls it (its alias): the attempt's own run says it
        const what = [stage ? stageLabel(stage, r?.why) : null, r && r.hive === a.hive ? runWhere(r, null).name : a.hive].filter(Boolean).join(' · ');
        const when = a.ended ? t('swarmOut.review.attempts.span', { from: clock(a.sent_at, now), to: clock(a.ended, now) })
          : t('swarmOut.review.attempts.sent', { at: clock(a.sent_at, now) });
        return (
          <div key={a.dispatch_id} className="py-1 text-small text-[var(--color-text-secondary)]" data-testid="swarm-out-review-attempt" data-id={a.dispatch_id}>
            <div className="break-words">{t('swarmOut.review.attempts.n', { n })} · {what}</div>
            <div className={`tabular-nums ${muted}`}>{when}</div>
          </div>
        );
      })}
    </div>
  );
}
