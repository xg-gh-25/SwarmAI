/**
 * What one call did to a plan, from its block alone (backend core/swarm_out_plan_card): the
 * outcomes a plan card's head says, and the runs each is about. Pure; a run is named by the
 * caller (``NameOf``: its plan's or its run's title, null while neither was read) and never
 * by its package id.
 *
 * Exports: Outcome, NameOf, outcomesOf, namesOf, saidOf
 */
import type { TFunction } from 'i18next';
import type { SwarmOutPlanContent } from '../../../types';

/** One run the call was about; ``attempt``: which try of it went out (1: the first). */
interface CallItem { wp: string; dispatchId?: string; attempt: number }

export interface Outcome {
  kind: 'unsure' | 'sent' | 'again' | 'failed' | 'wrote' | 'rewrote';
  items: CallItem[];
}

export type NameOf = (x: CallItem) => string | null;

/** The outcomes, what the person should know first: not sure, then sent, then not sent. A
 *  call with no answer (``did`` unsure) is not sure of everything it stands for. */
export function outcomesOf(b: SwarmOutPlanContent): Outcome[] {
  if (b.did === 'wrote' || b.did === 'rewrote') return [{ kind: b.did, items: [] }];
  const sent: CallItem[] = b.sent.map((s) => ({ wp: s.wp, dispatchId: s.dispatchId, attempt: s.attempt }));
  const left = (maybe: boolean): CallItem[] => b.notSent.filter((n) => n.maybeSent === maybe).map((n) => ({ wp: n.wp, attempt: 1 }));
  const unsure = [...(b.did === 'unsure' ? sent : []), ...left(true)];
  const out: Outcome[] = [];
  if (unsure.length || b.did === 'unsure') out.push({ kind: 'unsure', items: unsure });
  if (sent.length && b.did !== 'unsure') out.push({ kind: sent.every((s) => s.attempt > 1) ? 'again' : 'sent', items: sent });
  if (left(false).length) out.push({ kind: 'failed', items: left(false) });
  return out;
}

/** "name; name (try 2); 1 more": the ones nothing names yet are counted. '' when none is named. */
export function namesOf(t: TFunction, items: CallItem[], nameOf: NameOf): string {
  const named = items.flatMap((x) => {
    const name = nameOf(x);
    return name === null ? [] : [x.attempt > 1 ? t('chat.swarmOut.plan.nameTry', { name, n: x.attempt }) : name];
  });
  if (!named.length) return '';
  const rest = items.length - named.length;
  return [...named, ...(rest ? [t('chat.swarmOut.plan.more', { count: rest })] : [])].join(t('chat.swarmOut.plan.sep'));
}

/** An outcome in words, without the names. */
export function saidOf(t: TFunction, o: Outcome): string {
  if (o.kind === 'sent' || o.kind === 'again' || o.kind === 'failed') return t(`chat.swarmOut.plan.did.${o.kind}`, { count: o.items.length });
  return t(`chat.swarmOut.plan.did.${o.kind}`);
}
