/**
 * A run's way in five steps, drawn wide on its page: Sent · On the Hive · Handed back · Review ·
 * Merge (without Merge for a task that returns an answer or a document). Where the run stands is
 * today's track (../track), read through ../runProgress so the times beside it say the same.
 *
 * A bee and a light are on the step something works on; a run nobody works on stands still.
 *
 * @exports RunWay
 */
import type { CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutRun } from '../../../services/swarmOut';
import { usePrefersReducedMotion } from '../../../hooks/usePrefersReducedMotion';
import { BeeGlyph } from '../../../pages/chat/components/StreamingBee';
import { deliversCode, runProgress } from '../runProgress';
import { DONE_STAGES, stageOf } from '../runReview';
import { CHIP_COLOR, dispatchTrack } from '../track';

const STEPS = ['sent', 'hive', 'return', 'review', 'land'] as const;

export function RunWay({ r, now }: { r: SwarmOutRun; now: number }) {
  const { t } = useTranslation();
  const still = usePrefersReducedMotion();
  const stage = stageOf(r);
  // a discarded run goes nowhere: what happened is in its tries and its times
  if (stage === 'closed') return null;
  const steps = deliversCode(r) ? STEPS : STEPS.slice(0, 4);
  const { kind } = dispatchTrack(r);
  const done = DONE_STAGES.includes(stage);
  const on = runProgress(t, r, now).find((s) => s.state === 'on')?.key;
  // judged after it is merged: the last step is where it is
  const at = done ? steps.length : Math.min(steps.length - 1, on === 'judge' ? steps.length - 1 : Math.max(0, STEPS.findIndex((s) => s === on)));
  const works = !done && (kind === 'run' || kind === 'judge') && r.state !== 'unknown';
  return (
    <div className="rp-way" style={{ '--c': CHIP_COLOR[kind], '--l': at, '--n': steps.length } as CSSProperties} data-testid="run-page-way" data-kind={kind}>
      <ol aria-label={t('swarmOut.runPage.way.label')}>
        {steps.map((s, i) => (
          <li key={s} data-state={i < at ? 'done' : i === at ? (works ? 'works' : 'on') : 'ahead'} aria-current={i === at ? 'step' : undefined} data-step={s}>
            <i aria-hidden />{t(`swarmOut.runPage.way.${s}`)}
            <span className="sr-only"> · {t(i < at ? 'swarmOut.board.stationPassed' : i === at ? 'swarmOut.board.stationHere' : 'swarmOut.board.stationAhead')}</span>
          </li>
        ))}
      </ol>
      {works && !still && <span className="rp-bee" aria-hidden><span><BeeGlyph /></span></span>}
    </div>
  );
}
