/**
 * navBadges — how many things wait on the person in a place, for its left nav key. Each
 * object is shown and decided only on its own surface (Needs You holds no pipeline run,
 * Bot or Swarm Out run), so each place counts its own: nothing that waits on the person
 * is out of sight.
 *
 * - Swarm Out (`useSwarmOutCounts`): the dispatched runs that wait on the person
 *   (useSwarmOutActivity, which holds the Hive pipeline runs too) plus the pipeline runs of
 *   THIS machine that do: a run's question, and a run the person stopped (to resume or
 *   drop; its reason `user_stop`), from GET /pipelines/analytics. A run stopped, idle or
 *   dropped otherwise is Swarm's (backend attention_authority._collect_run_work): on
 *   Swarm's list, never on this badge. `running` is how many dispatched runs run now.
 * - Bots (`useBotsWaitingCount`): the sum of each Bot's `attention_count` (GET
 *   /bots/attention-count: the same numbers the Bots page lists, read without probing a Bot's
 *   machine; backend core/bots/cards). The Inbox has no nav key of its own: its replies and
 *   what is due there are the Inbox's count, with or without an Inbox Bot. What GitHub and
 *   the feeds brought is in words on the Bots page, never in this number. A Bot whose count
 *   is unknown (null) adds nothing (never guessed).
 *
 * The queries are read again each minute (a light read, off the chat path) and through the
 * same query keys as their surfaces, so an action there updates the badge at once.
 * Undefined (no badge) while nothing could be read; the key shows no badge for 0.
 */
import { useQuery } from '@tanstack/react-query';
import type { BotCard } from '../../services/bots';
import type { PipelineAnalytics } from '../../services/pipelines';
import { overlayQuery } from './overlayQueries';
import { allRows } from './pipelineRows';
import { useSwarmOutActivity } from '../swarm-out/useSwarmOutActivity';
import { useMainPlace } from '../../stores/mainPlaceStore';

/** The stop reason of a run the person stopped (backend routers/pipelines ``user_stop``). */
const USER_STOP = 'user_stop';

/** The nav badges' one refetch interval. */
export const NAV_BADGE_POLL_MS = 60_000;

/** What waits on the person across Bots (module docstring). */
export function botsWaiting(bots: Pick<BotCard, 'attention_count'>[] | undefined): number | undefined {
  return bots?.reduce((n, b) => n + (typeof b.attention_count === 'number' ? b.attention_count : 0), 0);
}

/** The local pipeline runs that wait on the person (module docstring). */
export function pipelineWaiting(analytics: PipelineAnalytics | undefined): number | undefined {
  if (!analytics) return undefined;
  // the person's own: a run's question, and a run they stopped (resume or drop it). Any
  // other stopped, idle or dropped run is Swarm's to carry (backend
  // attention_authority._collect_run_work, Swarm's list), so it is not counted here
  return allRows(analytics.byProject, []).filter((r) => r.where === 'local' && (r.task === 'answer'
    || (r.stage === 'stopped' && r.local?.checkpointReason === USER_STOP))).length;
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
  const pipelines = useQuery({ ...overlayQuery.pipelineAnalytics(), refetchInterval: NAV_BADGE_POLL_MS, retry: false });
  const runs = useSwarmOutActivity();
  return runs !== null && pipelines.data !== undefined
    && bots.data !== undefined && bots.data.every((b) => typeof b.attention_count === 'number');
}

/** What waits on the person in Swarm Out, and what runs there (module docstring). */
export function useSwarmOutCounts(): { waiting: number; running: number } | undefined {
  const activity = useSwarmOutActivity();
  const { data } = useQuery({ ...overlayQuery.pipelineAnalytics(), refetchInterval: NAV_BADGE_POLL_MS, retry: false });
  const local = pipelineWaiting(data);
  const itsChat = useMainPlace().swarmOutWaits ? 1 : 0;
  if (activity === null && local === undefined && !itsChat) return undefined;
  return { waiting: (activity?.waiting ?? 0) + (local ?? 0) + itsChat, running: activity?.running ?? 0 };
}
