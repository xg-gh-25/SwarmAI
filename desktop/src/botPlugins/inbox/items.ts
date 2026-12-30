/** items — the Inbox's lists: those of the page (./InboxPage) and of its part on the overview.
 *  The quiet ones are read without what their rows do not show closed. */
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../../components/layout/overlayQueries';
import type { ItemOut, LaneName } from '../../services/inbox';
import { dueWithin } from './agenda';
import { useBots } from '../../components/bots/kit';

export const inboxItems = (lane: LaneName) => overlayQuery.inboxItems(lane, 'inbox', lane !== 'reply');

/** The rows this page puts first, for the overview's card too. */
export function useInboxItems() {
  const { gone } = useBots();
  const reply = useQuery(inboxItems('reply'));
  const aware = useQuery(inboxItems('aware'));
  const kept = (rows: ItemOut[] | undefined) => (rows ?? []).filter((x) => !gone.has(x.id));
  const replies = kept(reply.data);
  const others = kept(aware.data);
  return { reply, aware, replies, others, week: dueWithin(others, 'week') };
}

/** The other rows the server moves with a muted sender: the same source and sender id
 *  (compared lowercased, as it does); none when the item names no sender. */
export const sameSender = (items: ItemOut[], item: ItemOut): string[] => {
  const who = (item.author_id || '').trim().toLowerCase();
  if (!who) return [];
  return items.filter((x) => x.id !== item.id && x.source_id === item.source_id
    && (x.author_id || '').trim().toLowerCase() === who).map((x) => x.id);
};
