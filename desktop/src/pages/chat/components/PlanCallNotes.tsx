/**
 * PlanCallNotes — what one call left to know, a line each, by the runs' names: why it could
 * not send one (the same reason is said once for all of them), that it is not sure one went
 * out and what to do first, and how many uncommitted files of this machine one went without.
 *
 * ``went``: the run went out after this call, so it is no longer unsure. A card that shows
 * the runs as they are now (``live``) does not say either why one was not sent that has gone
 * out, or will never go (``dropped``); an earlier card, which says what its call did, still does.
 *
 * Exports: PlanCallNotes
 */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutPlanContent } from '../../../types';
import { namesOf, type NameOf } from './planCall';

export function PlanCallNotes({ block, nameOf, went, dropped, has, live }: {
  block: SwarmOutPlanContent; nameOf: NameOf; went: (wp: string) => boolean; dropped: (wp: string) => boolean;
  /** whether the plan has this dispatch */
  has: (dispatchId: string) => boolean; live: boolean;
}) {
  const { t } = useTranslation();
  const names = (wps: string[]) => namesOf(t, wps.map((wp) => ({ wp, attempt: 1 })), nameOf) || t('chat.swarmOut.plan.runs', { count: wps.length });
  const why = new Map<string, string[]>();
  for (const n of block.notSent) {
    if (!n.maybeSent && n.detail && !(live && (went(n.wp) || dropped(n.wp)))) why.set(n.detail, [...(why.get(n.detail) ?? []), n.wp]);
  }
  // the same number of files: said once, of all of them
  const files = new Map<number, string[]>();
  for (const d of block.dirty) files.set(d.count, [...(files.get(d.count) ?? []), d.wp]);
  const unsure = block.notSent.filter((n) => n.maybeSent && !went(n.wp));
  // a call that got no answer: not sure of any run it stands for, until the plan has them all
  const noAnswer = block.did === 'unsure' && !(block.sent.length > 0 && block.sent.every((s) => has(s.dispatchId)));
  const lines: { key: string; kind: 'failed' | 'unsure' | 'files'; icon: string; said?: string; text: ReactNode }[] = [
    ...unsure.map((n) => ({ key: `u${n.wp}`, kind: 'unsure' as const, icon: 'help', said: t('chat.swarmOut.plan.did.unsure'),
      text: <><b>{names([n.wp])}</b>{t('chat.swarmOut.plan.colon')}{t('chat.swarmOut.plan.unsureDo')}{n.detail && ` ${n.detail}`}</> })),
    ...(noAnswer ? [{ key: 'u', kind: 'unsure' as const, icon: 'help', text: t('chat.swarmOut.plan.unsureDo') }] : []),
    ...[...why].map(([detail, wps]) => ({ key: `f${wps[0]}`, kind: 'failed' as const, icon: 'error', said: t('chat.swarmOut.plan.did.failed', { count: wps.length }),
      text: <><b>{names(wps)}</b>{t('chat.swarmOut.plan.colon')}{detail}</> })),
    ...[...files].map(([count, wps]) => ({ key: `d${wps[0]}`, kind: 'files' as const, icon: 'warning',
      text: t('chat.swarmOut.plan.dirty', { name: wps.length > 1 ? t('chat.swarmOut.plan.runs', { count: wps.length }) : names(wps), count }) })),
  ];
  if (!lines.length) return null;
  return (
    <ul className="pc-notes">
      {lines.map((l) => (
        <li key={l.key} data-kind={l.kind} data-testid={`plan-card-${l.kind}`}>
          <span className="material-symbols-outlined icon-sm" aria-hidden>{l.icon}</span>
          {l.said && <span className="sr-only">{l.said} </span>}<span>{l.text}</span>
        </li>
      ))}
    </ul>
  );
}
