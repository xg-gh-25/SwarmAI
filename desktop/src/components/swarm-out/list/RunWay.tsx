/**
 * RunWay — a run's way in steps (Sent · On Hive · Back · Review · Merge; without Merge for
 * work that brings back an answer or a document; a pipeline in a chat: its own stages, by
 * ``words``), the bee on the step it is at (none while that is not known: ``at`` below 0; none
 * past the last step: all of it is behind). The list draws it for what moves, a run's page
 * (../run/RunPage) for every run that is not closed. Styles and motion: ./list.css (transform and opacity only, still under reduced
 * motion).
 *
 * Exports: RunWay
 */
import { useTranslation } from 'react-i18next';
import { BeeGlyph } from '../../../pages/chat/components/StreamingBee';
import type { RowState, WayStep } from './taskModel';

export function RunWay({ steps, words, at, state }: {
  steps?: WayStep[];
  /** the steps by their own names, in place of a run's */
  words?: string[];
  at: number; state: RowState;
}) {
  const { t } = useTranslation();
  const all = words ?? (steps ?? []).map((s) => t(`swarmOut.list.way.${s}`));
  return (
    <span className="rl-way" style={{ ['--n' as string]: all.length, ['--at' as string]: at }} data-state={state} data-testid="rl-way" data-at={at >= all.length ? 'end' : steps?.[at] ?? all[at]}>
      {at >= 0 && <span className="sr-only">{at < all.length ? t('swarmOut.list.wayAt', { n: at + 1, total: all.length, step: all[at] }) : t('swarmOut.list.wayEnd')}</span>}
      {all.map((s, i) => (
        <span key={s} className="rl-step" data-step={i < at ? 'past' : i === at ? 'here' : 'ahead'} aria-hidden><i />{s}</span>
      ))}
      {at >= 0 && at < all.length && <span className="rl-bee" aria-hidden><span><span><BeeGlyph /></span></span></span>}
    </span>
  );
}
