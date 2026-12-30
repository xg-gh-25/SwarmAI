/** where: which row of GitHub Community's page an item stands in. */
import type { BotPlugin } from '../../components/bots/botPlugin';

/** A drafted comment its producer is less sure of than this is folded away (the backend counts
 *  with the same number). */
export const SURE = 7;

export const where: NonNullable<BotPlugin['items']>['where'] = (lane, x) => {
  if (lane !== 'proposed') return { zone: 'answer', id: x.id };
  return (x.confidence ?? 10) >= SURE ? { zone: 'post', id: x.id } : { zone: 'github-low', id: x.id, rest: ['github-rest', 'unsure'] };
};
