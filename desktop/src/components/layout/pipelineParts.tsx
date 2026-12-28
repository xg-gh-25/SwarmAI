/**
 * pipelineParts — what the pipeline evaluation (./PipelineEval) says of a run and of the stages.
 *
 *  - ``Meta``          Brain · profile, then where it runs (this machine, or the Hive's name)
 *  - ``When``          when it started and how long it ran
 *  - ``StageMinutes``  the median minutes per stage, working and waiting on the person, over
 *                      the runs that recorded them; nothing when none did
 */
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { WhereTag } from '../swarm-out/home/runLines';
import { stageWord } from '../swarm-out/list/stageWord';
import { TONE_VAR } from '../swarm-out/tone';
import { minutesText, stamp } from '../swarm-out/where';
import { PIPELINE_STATIONS, timeGoes, type PipelineRow } from './pipelineRows';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';

/** Where a run is: a neutral "this machine" tag, or EC2 / AgentCore and the Hive's name. */
function WherePill({ r }: { r: PipelineRow }) {
  const { t } = useTranslation();
  if (r.where === 'hive' && r.hive_run) return <span data-testid="pipeline-row-where"><WhereTag r={r.hive_run} fleet={null} /></span>;
  return (
    <span className="px-1.5 rounded text-small leading-[16px] font-semibold whitespace-nowrap text-[var(--color-text-secondary)] bg-[var(--color-bg-chrome)]"
      style={{ boxShadow: 'inset 0 0 0 1px var(--color-border)' }} data-testid="pipeline-row-where">
      {r.where === 'local' ? t('ui.PipelineOverlay.local') : r.hive ?? 'Hive'}
    </span>
  );
}

/** Brain · profile, then where it runs. */
export function Meta({ r }: { r: PipelineRow }) {
  return (
    <div className={`flex flex-wrap items-center gap-x-3 gap-y-1 text-small min-w-0 ${muted}`}>
      <span className="truncate"><b className="font-semibold text-[var(--color-text)]">{r.brain}</b>{r.profile ? ` · ${r.profile}` : ''}</span>
      <WherePill r={r} />
    </div>
  );
}

/** "11/24 08:41 · 38 min": when it started and how long it ran (so far). */
export function When({ r, now, stacked = false }: { r: PipelineRow; now: number; stacked?: boolean }) {
  const { t } = useTranslation();
  const start = Date.parse(r.createdAt);
  const min = r.durationMin != null ? Math.round(r.durationMin)
    : r.endedAt == null && !Number.isNaN(start) ? Math.max(0, Math.round((now - start) / 60000)) : null;
  return (
    <span className={`inline-flex ${stacked ? 'flex-col items-end' : 'items-baseline gap-1.5'} text-small whitespace-nowrap tabular-nums ${muted}`}
      data-testid="pipeline-when">
      <span>{stamp(r.createdAt)}</span>
      {!stacked && <span className={dim}>·</span>}
      <b className="font-semibold text-[var(--color-text-secondary)]">{minutesText(t, min)}</b>
    </span>
  );
}

/** Where a run's time goes, stage by stage. */
export function StageMinutes({ rows }: { rows: PipelineRow[] }) {
  const { t } = useTranslation();
  const time = useMemo(() => timeGoes(rows), [rows]);
  const totals = PIPELINE_STATIONS.map((st) => (time.stations[st].agentMin ?? 0) + (time.stations[st].waitMin ?? 0));
  const max = Math.max(...totals, 0);
  if (!time.covered || max <= 0) return null;
  return (
    <section className="mt-8 so-card rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] px-[18px] py-4" data-testid="pipeline-time">
      <div className="flex items-baseline gap-2 mb-1.5">
        <span className="text-body font-semibold">{t('ui.PipelineOverlay.ln_timeTitle')}</span>
        <span className={`ml-auto text-small ${muted}`}>{t('ui.PipelineOverlay.ln_timeRuns', { count: time.covered })}</span>
      </div>
      <div className="grid items-end gap-x-2.5 h-[150px]" style={{ gridTemplateColumns: `repeat(${PIPELINE_STATIONS.length}, minmax(0,1fr))` }}>
        {PIPELINE_STATIONS.map((st, i) => {
          const x = time.stations[st];
          const a = x.agentMin ?? 0, w = x.waitMin ?? 0, total = totals[i];
          const top = total === max;
          return (
            <div key={st} className="flex flex-col items-center justify-end h-full" data-testid={`pipeline-time-${st}`}
              title={t('ui.PipelineOverlay.ln_barTip', { work: Math.round(a), wait: Math.round(w) })}>
              <span className="sr-only">{stageWord(t, st)}</span>
              <span className="text-meta font-semibold tabular-nums min-h-[15px]" style={{ color: TONE_VAR.attention }}>{x.rounds > 0 ? `↺${x.rounds}` : ''}</span>
              <span className="text-small font-semibold tabular-nums text-[var(--color-text)]">{x.runs ? minutesText(t, total < 1 ? 0 : Math.round(total)) : '—'}</span>
              <span className="w-[26px] flex flex-col-reverse rounded-t-[5px] rounded-b-[2px] overflow-hidden mt-0.5" aria-hidden>
                <span style={{ height: Math.max(total && !w ? 3 : 0, (a / max) * 100), background: top ? TONE_VAR.busy : `color-mix(in srgb, ${TONE_VAR.busy} 55%, transparent)` }} />
                {w > 0 && <span style={{ height: (w / max) * 100, background: TONE_VAR.attention }} />}
              </span>
            </div>
          );
        })}
      </div>
      <div className="sh-stage-names grid gap-x-2.5 mt-1.5 pt-1.5 border-t border-[var(--color-border)]" style={{ gridTemplateColumns: `repeat(${PIPELINE_STATIONS.length}, minmax(0,1fr))` }}>
        {PIPELINE_STATIONS.map((st) => <span key={st} aria-hidden className={`text-meta font-semibold tracking-wide text-center truncate ${muted}`}>{stageWord(t, st)}</span>)}
      </div>
    </section>
  );
}
