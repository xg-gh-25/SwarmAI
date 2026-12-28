/**
 * PlanCallSaid — what one call did to a plan, by the runs' names, and when (./planCall): the
 * head line of a plan card, a line per outcome. ``brief``: the one line of an earlier card, the
 * first outcome with its names, the others by their count, and that files were not sent. Names are cut to the line and
 * whole on hover.
 *
 * Exports: PlanCallSaid
 */
import { useTranslation } from 'react-i18next';
import type { SwarmOutPlanContent } from '../../../types';
import { clock } from '../../../components/swarm-out/runReview';
import { namesOf, outcomesOf, saidOf, type NameOf, type Outcome } from './planCall';

const ICON: Record<Outcome['kind'], string> = {
  unsure: 'help', sent: 'send', again: 'replay', failed: 'error', wrote: 'edit_note', rewrote: 'edit_note',
};

export function PlanCallSaid({ block, nameOf, now, brief, hint }: {
  block: SwarmOutPlanContent; nameOf: NameOf; now: number; brief?: boolean;
  /** said after it (the brief line's: where the list is) */
  hint?: string;
}) {
  const { t } = useTranslation();
  const said = outcomesOf(block).map((o, i) => {
    const names = brief && i > 0 ? '' : namesOf(t, o.items, nameOf);
    return { kind: o.kind, label: saidOf(t, o), names };
  });
  const files = block.dirty.reduce((n, d) => n + d.count, 0);
  return (
    <>
      <span className="pc-said" data-brief={brief || undefined}>
        {said.map((o) => (
          <span key={o.kind} className="pc-out" data-kind={o.kind} data-testid="plan-card-did" title={o.names || undefined}>
            <span className="material-symbols-outlined icon-sm" aria-hidden>{ICON[o.kind]}</span>
            <b>{o.label}{o.names && t('chat.swarmOut.plan.colon')}</b>
            {o.names && <span className="pc-names">{o.names}</span>}
          </span>
        ))}
        {brief && files > 0 && (
          <span className="pc-out" data-kind="files" data-testid="plan-card-did">
            <span className="material-symbols-outlined icon-sm" aria-hidden>warning</span><b>{t('chat.swarmOut.plan.files', { count: files })}</b></span>
        )}
        {hint && <span className="pc-hint" data-testid="plan-card-above">{hint}</span>}
      </span>
      <small className="pc-when">{clock(block.at, now)}</small>
    </>
  );
}
