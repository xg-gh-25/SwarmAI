/**
 * navBadges — how many things wait on the person on a surface, for its Left Nav card.
 * Each object is shown and decided only on its own surface (Needs You holds no pipeline
 * run, Bot or Swarm Out run), so each surface's entry counts its own: nothing that waits
 * on the person is out of sight.
 *
 * - Pipelines (`nav-pipeline`): the runs of THIS machine that wait on the person: a run's
 *   question, and a run the person stopped (to resume or drop; its reason `user_stop`),
 *   from GET /pipelines/analytics. A run stopped, idle or dropped otherwise is Swarm's
 *   (backend attention_authority._collect_run_work): on Swarm's list, never on this badge. The Hive pipeline runs are left out:
 *   the Swarm Out tab's badge already counts them (useSwarmOutActivity), never twice.
 * - Bots (`nav-bots`): the sum of each Bot's `attention_count` (GET /bots/attention-count:
 *   the same cards the Bots page lists, read without probing a Bot's machine; backend
 *   core/bots/cards). The Inbox Bot's count holds the Inbox's
 *   reply-waiting threads, its open escalations, SOP proposals and records changed outside
 *   the Bots page. The Inbox has no nav card of its own (it is the Inbox Bot's Work tab),
 *   so its replies are counted here, once: through the Inbox Bot's count when it is
 *   known; else (no Inbox Bot listed, its count unknown, or a draft, whose count is 1
 *   whatever waits) through GET /inbox/counts `.reply`. A Bot whose count is unknown
 *   (null) adds nothing (never guessed).
 *
 * Both are read again each minute (a light read, off the chat path) and through the same
 * query keys as their overlays, so an action there updates the badge at once. Undefined
 * (no badge) while nothing could be read; the card shows no badge for 0.
 */
import { useQuery } from '@tanstack/react-query';
import type { BotCard } from '../../services/bots';
import type { PipelineAnalytics } from '../../services/pipelines';
import { overlayQuery } from './overlayQueries';
import { allRows } from './pipelineRows';

/** The stop reason of a run the person stopped (backend routers/pipelines ``user_stop``). */
const USER_STOP = 'user_stop';

/** The nav badges' one refetch interval. */
export const NAV_BADGE_POLL_MS = 60_000;

/** The Inbox Bot's id (backend core/bots/templates.INBOX_BOT; BotsOverlay.INBOX_BOT). */
const INBOX_BOT = 'inbox';

/** What waits on the person across Bots (module docstring). */
export function botsWaiting(bots: Pick<BotCard, 'id' | 'attention_count' | 'draft'>[] | undefined,
  inboxReplies: number | undefined): number | undefined {
  if (bots === undefined && inboxReplies === undefined) return undefined;
  const list = bots ?? [];
  const known = list.reduce((n, b) => n + (typeof b.attention_count === 'number' ? b.attention_count : 0), 0);
  const inbox = list.find((b) => b.id === INBOX_BOT);
  const repliesCounted = !!inbox && !inbox.draft && typeof inbox.attention_count === 'number';
  return known + (repliesCounted ? 0 : inboxReplies ?? 0);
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
  const counts = useQuery({ ...overlayQuery.inboxCounts(), refetchInterval: NAV_BADGE_POLL_MS });
  return botsWaiting(bots.data, counts.data?.reply);
}

export function usePipelineWaitingCount(): number | undefined {
  const { data } = useQuery({ ...overlayQuery.pipelineAnalytics(), refetchInterval: NAV_BADGE_POLL_MS, retry: false });
  return pipelineWaiting(data);
}
