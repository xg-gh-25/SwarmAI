/**
 * navBadges — how many things wait on the person in a place, for its left nav key. Each
 * object is shown and decided only on its own surface (Needs You holds no pipeline run,
 * Bot or Swarm Out run), so each place counts its own: nothing that waits on the person
 * is out of sight.
 *
 * - Swarm Out (`useSwarmOutCounts`): swarm-out/useSwarmOutActivity, the page's own counting:
 *   the dispatched runs, the pipeline runs of this machine and its own conversation. `running`
 *   is how many runs are at work now, on a Hive or in a chat.
 * - Bots (`useBotsWaitingCount`): the sum of each Bot's `attention_count` (GET
 *   /bots/attention-count: the same numbers the Bots page lists, read without probing a Bot's
 *   machine; backend core/bots/cards). The Inbox has no nav key of its own: its replies and
 *   what is due there are the Inbox's count, with or without an Inbox Bot. What GitHub and
 *   the feeds brought is in words on the Bots page, never in this number. A Bot whose count
 *   is unknown (null) adds nothing (never guessed).
 *
 * The queries are read again each minute (a light read, off the chat path) and through the
 * same query keys as their surfaces, so an action there updates the badge at once.
 * No badge while nothing could be read; the key shows none for 0.
 */
import { useQuery } from '@tanstack/react-query';
import type { BotCard } from '../../services/bots';
import { NAV_BADGE_POLL_MS, overlayQuery } from './overlayQueries';
import { useSwarmOutActivity } from '../swarm-out/useSwarmOutActivity';

/** What waits on the person across Bots (module docstring). */
export function botsWaiting(bots: Pick<BotCard, 'attention_count'>[] | undefined): number | undefined {
  return bots?.reduce((n, b) => n + (typeof b.attention_count === 'number' ? b.attention_count : 0), 0);
}

// a failed read is not tried again at once (the next minute's read is): no badge meanwhile
export function useBotsWaitingCount(): number | undefined {
  const bots = useQuery({ ...overlayQuery.botsAttention(), refetchInterval: NAV_BADGE_POLL_MS, retry: false });
  return botsWaiting(bots.data);
}

/** Is every count of what waits in Bots and Swarm Out read? A badge shows the part it knows;
 *  "nothing needs you" needs them all. */
export function useWaitingKnown(): boolean {
  const bots = useQuery({ ...overlayQuery.botsAttention(), refetchInterval: NAV_BADGE_POLL_MS, retry: false });
  const { known } = useSwarmOutActivity();
  return known && bots.data !== undefined && bots.data.every((b) => typeof b.attention_count === 'number');
}

/** What waits on the person in Swarm Out, and what runs there (module docstring). */
export function useSwarmOutCounts(): { waiting: number; running: number } {
  return useSwarmOutActivity();
}
