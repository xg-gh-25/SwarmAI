/** What waits on a review Bot: a change for the person's review and approval. */
import { waitWords, type WaitKind } from '../../components/bots/waits';

export const APPROVE: WaitKind = { kind: 'approve', text: waitWords('approve'), look: { hue: 1, icon: 'verified' } };
