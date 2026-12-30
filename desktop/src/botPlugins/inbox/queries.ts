/**
 * queries: what only the Inbox's page and settings read. Every key but `heldBackQuery`'s is under
 * ['overlay', 'messages'], so a write to a message reads them again with the lists
 * (layout/overlayQueries `invalidateOverlay`).
 *
 * @exports autoQuery, heldBackQuery, groupsQuery, answeredQuery, groupsService, type GroupOut
 */
import { asks, OVERLAY_STALE_MS } from '../../components/layout/overlayQueries';
import api from '../../services/api';
import { inboxService } from '../../services/inbox';
import { inboxAutoService, type AutoOut } from './auto';

/** What one group said lately without naming the person; put away with
 *  `inboxService.actMany`. */
export interface GroupOut {
  id: string;
  channel_label: string;
  /** "#team", or the members of a group DM */
  name: string;
  /** who spoke, the latest first */
  people: string[];
  messages: number;
  /** 2 to 4 lines; '' until they are made */
  summary: string;
  /** the newest message the lines are about */
  summary_until: string | null;
  received_at: string;
  url: string;
  source_down: boolean;
}

export const groupsService = {
  /** One entry a group, newest first. */
  async list(bot: string): Promise<GroupOut[]> {
    const rows: unknown = (await api.get(`/inbox/groups?bot=${bot}`)).data;
    return Array.isArray(rows) ? (rows as GroupOut[]) : [];
  },
};

/** Automatic replies: the setting and every list. While they are on it is read again by itself:
 *  a reply starts its two minutes without a press here, and must be seen in time to stop it. */
export const autoQuery = () => ({
  queryKey: ['overlay', 'messages', 'auto'] as const,
  queryFn: () => inboxAutoService.get(),
  staleTime: OVERLAY_STALE_MS,
  refetchInterval: (q: { state: { data?: AutoOut } }) => (q.state.data?.waiting?.length ? 3_000 : q.state.data?.mode_now === 'on' ? 10_000 : false),
  retry: false,
});
/** Who the leader rule holds back: at most a day old in the backend, so a write leaves it. */
export const heldBackQuery = () => ({
  queryKey: ['overlay', 'inbox-held-back'] as const,
  queryFn: () => inboxAutoService.heldBack(),
  staleTime: 60 * 60_000,
  retry: false,
});
export const groupsQuery = (bot: string) => ({
  queryKey: ['overlay', 'messages', 'groups', bot] as const,
  queryFn: asks(() => groupsService.list(bot)),
  staleTime: OVERLAY_STALE_MS,
  retry: false,
});
/** What the person answered outside the app. */
export const answeredQuery = (bot: string) => ({
  queryKey: ['overlay', 'messages', 'answered', bot] as const,
  queryFn: asks(() => inboxService.answered(bot)),
  staleTime: OVERLAY_STALE_MS,
  retry: false,
});
