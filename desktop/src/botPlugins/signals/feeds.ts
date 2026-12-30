/**
 * feeds: which feeds External Signals reads (`/api/inbox/feeds`, a view of config.yaml `feeds:`;
 * the shapes are those of backend/schemas/inbox.py), and the search over what they brought.
 *
 * @exports feedsService, feedsQuery, searchQuery, type FeedSource
 */
import { asks, OVERLAY_STALE_MS } from '../../components/layout/overlayQueries';
import api from '../../services/api';
import { inboxService } from '../../services/inbox';

/** One configured feed, a view of config.yaml `feeds:` (camelCase of the schema's `FeedOut`). */
export interface FeedSource {
  id: string;
  name: string;
  type: string;
  enabled: boolean;
  /** "manual" (default when absent) | "user" (edited in the Inbox) | an older config's value. */
  managedBy: string;
  /** The feed's editable string members (urls/keywords/repos/…), capped. */
  members: string[];
  /** The true total member count (even when `members` is capped). */
  memberCount: number;
  /** true when `members` is a capped view of a longer list. */
  membersTruncated: boolean;
  /** The config key the members live under (e.g. "urls"), or null = no editable members. */
  memberKind: string | null;
}

/** `FeedOut` of the schema. */
type FeedOut = Pick<FeedSource, 'id' | 'name' | 'type' | 'enabled'> & Partial<{
  managed_by: string; member_kind: string | null; member_count: number; members: string[]; members_truncated: boolean;
}>;

const enc = encodeURIComponent;

export const feedsService = {
  async list(): Promise<FeedSource[]> {
    const d = (await api.get('/inbox/feeds')).data as { sources?: FeedOut[] } | undefined;
    return (Array.isArray(d?.sources) ? d.sources : []).map((s) => ({
      id: s.id,
      name: s.name,
      type: s.type,
      enabled: s.enabled,
      managedBy: s.managed_by ?? 'manual',
      members: s.members ?? [],
      memberCount: s.member_count ?? 0,
      membersTruncated: s.members_truncated ?? false,
      memberKind: s.member_kind ?? null,
    }));
  },
  async add(feed: { id: string; name: string; type: string }): Promise<void> {
    await api.post('/inbox/feeds', feed);
  },
  async update(id: string, patch: { enabled: boolean }): Promise<void> {
    await api.put(`/inbox/feeds/${enc(id)}`, patch);
  },
  async remove(id: string): Promise<void> {
    await api.delete(`/inbox/feeds/${enc(id)}`);
  },
  // member values hold slashes (URLs): sent in the body, never the path
  async addMember(id: string, value: string): Promise<void> {
    await api.post(`/inbox/feeds/${enc(id)}/members`, { value });
  },
  async removeMember(id: string, value: string): Promise<void> {
    await api.delete(`/inbox/feeds/${enc(id)}/members`, { data: { value } });
  },
};

export const feedsQuery = () => ({
  queryKey: ['overlay', 'messages', 'feeds'] as const,
  queryFn: asks(() => feedsService.list()),
  staleTime: OVERLAY_STALE_MS,
  retry: false,
});
/** Every entry of the feeds that holds the words. */
export const searchQuery = (bot: string, words: string) => ({
  queryKey: ['overlay', 'messages', 'search', bot, 'trend', words] as const,
  queryFn: asks(() => inboxService.items('trend', bot, words)),
  staleTime: OVERLAY_STALE_MS,
  retry: false,
});
