/**
 * RunWay — a run's way in five steps (Sent · On Hive · Back · Review · Merge;
 * without Merge for work that brings back an answer or a document), the bee on the step it
 * is at; *at* past the last step: all of it is behind. The list draws it for what moves, a
 * run's page (../run/RunPage) for every run that is not closed. Styles and motion: ./list.css (transform and opacity only, still under reduced
 * motion).
 *
 * Exports: RunWay
 */
import { useTranslation } from 'react-i18next';
import { BeeGlyph } from '../../../pages/chat/components/StreamingBee';
import type { RowState, WayStep } from './taskModel';

export function RunWay({ steps, at, state }: { steps: WayStep[]; at: number; state: RowState }) {
  const { t } = useTranslation();
  const word = (s: WayStep) => t(`swarmOut.list.way.${s}`);
  return (
    <span className="rl-way" style={{ ['--n' as string]: steps.length, ['--at' as string]: at }} data-state={state} data-testid="rl-way" data-at={steps[at] ?? 'end'}>
      <span className="sr-only">{steps[at] ? t('swarmOut.list.wayAt', { n: at + 1, total: steps.length, step: word(steps[at]) }) : t('swarmOut.list.wayEnd')}</span>
      {steps.map((s, i) => (
        <span key={s} className="rl-step" data-step={i < at ? 'past' : i === at ? 'here' : 'ahead'} aria-hidden><i />{word(s)}</span>
      ))}
      {at < steps.length && <span className="rl-bee" aria-hidden><span><span><BeeGlyph /></span></span></span>}
    </span>
  );
}
