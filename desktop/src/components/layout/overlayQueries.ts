/**
 * overlayQueries — the one place an overlay's opening data is defined (design
 * docs/design/left-nav-overlay-single-source.md S3).
 *
 * Each entry is a TanStack Query option set (queryKey + queryFn). The overlay reads
 * it with `useQuery(...)`; the nav prefetches the SAME options on hover/focus
 * (`prefetchNav`). One key, one fetcher, so a reopen inside `OVERLAY_STALE_MS` shows
 * the cached data at once and a hovered item is already loaded when clicked.
 *
 * Writes do not refetch by hand: they call `invalidateOverlay(qc, id)`.
 *
 * Each read is given up when the page that asked is left (`asks`: the query's signal reaches
 * the request, services/reads); what is read ahead waits until the page on screen has loaded.
 *
 * Key exports:
 * - `OVERLAY_STALE_MS`   the one freshness window (30 s)
 * - `overlayQuery`       the option builders, per overlay
 * - `NAV_PREFETCH`       what to prefetch for a nav item
 * - `prefetchNav(qc, id)` / `invalidateOverlay(qc, id)`
 * - `forgetChat(qc, id)`, `CHAT_DELETED_EVENT`  a chat was deleted
 * - `warmPlaces(qc, ctx)` read every place once after the app starts, and keep it
 */
import { hashKey, type QueryClient } from '@tanstack/react-query';
import { todosService } from '../../services/todos';
import { pollinateService } from '../../services/pollinate';
import { pipelinesService } from '../../services/pipelines';
import { jobsService } from '../../services/jobs';
import { skillsService } from '../../services/skills';
import { appsService } from '../../services/apps';
import { expertsService } from '../../services/experts';
import { mcpConfigService, type ConfigEntry } from '../../services/mcpConfig';
import type { Skill, SkillHealthMap, ExpertsByDomain } from '../../types';
import api from '../../services/api';
import { asked, asking, readAhead } from '../../services/reads';
import type { WakePage } from '../../services/bots';
import { chatService } from '../../services/chat';
import { askSummary } from '../../services/chatSummaries';
import { searchService } from '../../services/search';
import { agentsService } from '../../services/agents';
import { radarService } from '../../services/radar';
import { brainsWithPinnedQuery, getBrainRecent, getOneBrainRecent, searchBrains } from '../../services/ddd';
import { attentionService } from '../../services/attention';
import { workspaceLocationsService } from '../../services/workspace';
import { ingestionService, type HealthWindow, type IngestionWindow } from '../../services/ingestion';
import { inboxAutoService, type AutoOut } from '../../services/inboxAuto';
import { inboxService, type InboxBot, type LaneName, type SendsFilter } from '../../services/inbox';

/** The Bots service loads on demand (its own chunk), with the Bots page that uses it and
 *  the Bots nav badge's first read of the list (navBadges): the first bundle carries only
 *  this import. Loaded once and kept (a load that failed is tried again on the next read). */
type BotsService = typeof import('../../services/bots')['botsService'];
let botsLoad: Promise<BotsService> | null = null;
const bots = (): Promise<BotsService> => {
  botsLoad ??= import('../../services/bots').then((m) => m.botsService, (err: unknown) => {
    botsLoad = null;
    throw err;
  });
  return botsLoad;
};

type Ctx = { signal?: AbortSignal } | void;
/** A read that is given up with its query: every request `fn` starts at once has the query's
 *  signal, so leaving a page ends what it was still waiting for. `slow`: the page is there
 *  without it. */
const asks = <T,>(fn: () => Promise<T>, slow = false) => (ctx: Ctx): Promise<T> => asking({ signal: ctx?.signal, slow }, fn);
/** The same of a service that is loaded with its page. */
const ofLoaded = <S,>(load: () => Promise<S>) => <T,>(fn: (s: S) => Promise<T>) => async (ctx: Ctx): Promise<T> => {
  const how = asked();        // said of this read, not of what runs once the service is here
  const s = await load();
  return asking(how ?? {}, () => asks(() => fn(s))(ctx));
};
const ofBots = ofLoaded(bots);
const ofSocial = ofLoaded(() => import('../../services/social').then((m) => m.socialService));

/** A JSON GET whose body is the data (typed by the overlay that reads it). */
const getJson = <T,>(url: string) => asks(async (): Promise<T> => (await api.get<T>(url)).data);

/** The workspace Artifacts reads (one workspace today). Today's backend ignores it; the one
 *  a failed upgrade goes back to refuses the read without it. */
export const ARTIFACTS_WORKSPACE = 'default';

import type { OverlayId } from './overlayIds';
import { placeOf } from './navTable';
import { loadOverlayChunk } from './overlayChunks';

/** The Workspace location shown last (this app run): the overlay reopens on it and
 *  the nav prefetches only it. */
let lastWorkspaceLocation = 'swarmws';
export const getLastWorkspaceLocation = (): string => lastWorkspaceLocation;
export const setLastWorkspaceLocation = (key: string): void => { lastWorkspaceLocation = key; };

/** One freshness window for every overlay: older data is still shown at once, then
 *  refreshed in the background. */
export const OVERLAY_STALE_MS = 30_000;
/** How often what the nav counts is read again (a light read, off the chat path). */
export const NAV_BADGE_POLL_MS = 60_000;

/** ToDo: the default range and the per-leg fetch cap (a leg at the cap is truncated). */
export const TODO_DEFAULT_DAYS = 30;
export const TODO_FETCH_CAP = 1000;

/** `mcpsError`: the connections could not be read; `mcps` are then the ones read before. */
export interface CapabilitiesMain { skills: Skill[]; mcps: ConfigEntry[]; mcpsError?: unknown }

export const overlayQuery = {
  todo: (windowDays: number | null) => ({
    queryKey: ['overlay', 'todo', windowDays] as const,
    queryFn: asks(async () => {
      // active + windowed terminal, fetched together (the page merges them)
      const [list, hist] = await Promise.all([
        todosService.list('swarmws', TODO_FETCH_CAP),
        todosService.history(TODO_FETCH_CAP, windowDays ?? undefined),
      ]);
      return { list, history: hist.todos };
    }),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** The registered works. Under the 'pollinate' key, so invalidateOverlay(qc,
   *  'pollinate') refreshes them with the eval. */
  pollinateWorks: () => ({
    queryKey: ['overlay', 'pollinate', 'works'] as const,
    queryFn: asks(() => pollinateService.fetchWorks()),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** One work with its versions, checks, brief, pages and outputs; null: it is gone. */
  pollinateWork: (path: string) => ({
    queryKey: ['overlay', 'pollinate', 'work', path] as const,
    queryFn: asks(() => pollinateService.fetchWorkView(path)),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** The chat an outcome was made in: the one it is known to be from, else the first one
   *  found by its names (GET /artifacts/session); null when there is none, or it was deleted. */
  outputChat: (session: string | null, names: string[]) => ({
    queryKey: ['overlay', 'outputs', 'chat', session, ...names] as const,
    queryFn: async (): Promise<{ id: string; title: string } | null> => {
      let id = session;
      for (const name of names) {
        if (id) break;
        id = await radarService.fetchOutputSession(name).catch(() => null);
      }
      const chat = id ? await chatService.getSession(id).catch(() => null) : null;
      return id && chat ? { id, title: chat.title } : null;
    },
    staleTime: OVERLAY_STALE_MS,
  }),
  /** Pollinate's evaluation (Settings, Quality): 15 days against the 15 before. */
  pollinateEval: () => ({
    queryKey: ['overlay', 'pollinate', 'eval'] as const,
    queryFn: asks(() => pollinateService.fetchEval(15)),
    staleTime: OVERLAY_STALE_MS,
  }),
  pipelineAnalytics: () => ({
    queryKey: ['overlay', 'pipeline', 'analytics'] as const,
    queryFn: asks(() => pipelinesService.fetchAnalytics()),
    staleTime: OVERLAY_STALE_MS,
  }),
  jobsRoster: () => ({
    queryKey: ['overlay', 'jobs', 'roster'] as const,
    queryFn: asks(() => jobsService.fetchRoster()),
    staleTime: OVERLAY_STALE_MS,
  }),
  capabilitiesApps: () => ({
    queryKey: ['overlay', 'capabilities', 'apps'] as const,
    queryFn: asks(() => appsService.list()),
    staleTime: OVERLAY_STALE_MS,
  }),
  capabilities: () => ({
    queryKey: ['overlay', 'capabilities', 'main'] as const,
    // an MCP list failure is not a panel failure: skills still show, and the connections read
    // before stay beside `mcpsError`
    queryFn: ({ client, signal }: { client: QueryClient; signal?: AbortSignal }) => asking({ signal }, async (): Promise<CapabilitiesMain> => {
      const [skills, conn] = await Promise.all([
        skillsService.list(),
        mcpConfigService.listAll().then((mcps) => ({ mcps }), (mcpsError: unknown) => (
          { mcps: client.getQueryData<CapabilitiesMain>(['overlay', 'capabilities', 'main'])?.mcps ?? [], mcpsError })),
      ]);
      return { skills, ...conn };
    }),
    staleTime: OVERLAY_STALE_MS,
  }),
  // health / experts never fail the query: a rejection is an empty map (fail-safe)
  capabilitiesHealth: () => ({
    queryKey: ['overlay', 'capabilities', 'health'] as const,
    queryFn: asks((): Promise<SkillHealthMap> => skillsService.getHealth().catch(() => ({}))),
    staleTime: OVERLAY_STALE_MS,
  }),
  capabilitiesExperts: () => ({
    queryKey: ['overlay', 'capabilities', 'experts'] as const,
    queryFn: asks((): Promise<ExpertsByDomain> => expertsService.list().catch(() => ({}))),
    staleTime: OVERLAY_STALE_MS,
  }),
  // The five below keep the keys they already had (other code invalidates them).
  historySessions: (agentId: string | null) => ({
    queryKey: ['chatSessions', agentId] as const,
    queryFn: asks(() => chatService.listSessions(agentId || undefined)),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** The chats in which the words were said (All Chats' search). */
  chatSearch: (words: string) => ({
    queryKey: ['overlay', 'history', 'search', words] as const,
    queryFn: asks(() => searchService.searchSessions(words)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  /** Where a chat stopped and what it made. `stamp` is when the chat last changed, so one that
   *  did is asked again; one that is `settled` never is. Asked only for rows on screen, many in
   *  one request (services/chatSummaries). */
  chatSummary: (id: string, stamp: string, settled: boolean) => ({
    queryKey: ['chat-summary', id, stamp] as const,
    // one request for many rows: a row that scrolls away does not end it for the others
    queryFn: () => askSummary(id),
    staleTime: settled ? Infinity : OVERLAY_STALE_MS,
    gcTime: 60 * 60_000,
    retry: false,
  }),
  /** The last `turns` turns of a chat, to read. Always asked again (an unchanged chat answers
   *  304); not held long: a conversation is large. */
  chatTurns: (id: string, turns: number) => ({
    queryKey: ['overlay', 'history', 'turns', id, turns] as const,
    queryFn: asks(() => chatService.getSessionMessagesPage(id, turns)),
    staleTime: 0,
    gcTime: 60_000,
    retry: false,
  }),
  agents: () => ({ queryKey: ['agents'] as const, queryFn: asks(() => agentsService.list()), staleTime: OVERLAY_STALE_MS }),
  artifactsProducts: () => ({
    queryKey: ['workspace-products'] as const,
    queryFn: asks(() => radarService.fetchProducts(ARTIFACTS_WORKSPACE)),
    staleTime: OVERLAY_STALE_MS,
    // the backend is on this machine: a browser that reports no network must not hold the read
    networkMode: 'always' as const,
  }),
  contextLite: <T,>() => ({
    queryKey: ['cm-brain-context-health-lite'] as const,
    // the THIN endpoint (token_block + counts) so the overlay opens instantly
    queryFn: getJson<T>('/eval/context-health/lite'),
    staleTime: OVERLAY_STALE_MS,
  }),
  libraryNative: <T,>() => ({ queryKey: ['library-native'] as const, queryFn: getJson<T>('/library/native'), staleTime: OVERLAY_STALE_MS }),
  libraryRecent: <T,>() => ({ queryKey: ['library-recent'] as const, queryFn: getJson<T>('/library/recent'), staleTime: OVERLAY_STALE_MS }),
  libraryMounts: <T,>() => ({ queryKey: ['library-mounts'] as const, queryFn: getJson<T>('/library/mounts'), staleTime: OVERLAY_STALE_MS }),
  libraryHealth: <T,>() => ({ queryKey: ['library-health'] as const, queryFn: getJson<T>('/library/health'), staleTime: OVERLAY_STALE_MS }),
  /** What a search of the Library finds, the way recall does. */
  librarySearch: <T,>(words: string) => ({
    queryKey: ['library-search', words] as const, queryFn: getJson<T>(`/library/search?q=${encodeURIComponent(words)}`), staleTime: OVERLAY_STALE_MS,
  }),
  // What every reply carries (places/brain/MemoryView). `source`: memory | evolution | rules
  brainEntries: <T,>(source: string) => ({
    queryKey: ['brain-entries', source] as const, queryFn: getJson<T>(`/eval/brain-graph?source=${source}`), staleTime: OVERLAY_STALE_MS,
  }),
  brainArchives: <T,>(source: string) => ({
    queryKey: ['brain-archives', source] as const, queryFn: getJson<T>(`/eval/archive-list?source=${source}`), staleTime: OVERLAY_STALE_MS,
  }),
  brainArchiveSearch: <T,>(source: string, words: string) => ({
    queryKey: ['brain-archive-search', source, words] as const,
    queryFn: getJson<T>(`/eval/archive-search?source=${source}&q=${encodeURIComponent(words)}`), staleTime: OVERLAY_STALE_MS,
  }),
  recallKnowledge: <T,>() => ({ queryKey: ['recall-knowledge'] as const, queryFn: getJson<T>('/recall/knowledge'), staleTime: OVERLAY_STALE_MS }),
  // Is it getting better (places/brain/BetterView). Under 'ingestion': a withdrawal or a
  // verdict makes all of them stale at once
  cognitionLevel: () => ({ queryKey: ['ingestion', 'cognition-level'] as const, queryFn: asks(() => ingestionService.cognitionLevel()), staleTime: OVERLAY_STALE_MS }),
  cognitionHealth: (window: HealthWindow) => ({
    queryKey: ['ingestion', 'cognition-health', window] as const, queryFn: asks(() => ingestionService.cognitionHealth(window)), staleTime: OVERLAY_STALE_MS,
  }),
  learned: (window: IngestionWindow) => ({ queryKey: ['ingestion', 'landed', window] as const, queryFn: asks(() => ingestionService.landed(window)), staleTime: OVERLAY_STALE_MS }),
  learnedStore: () => ({ queryKey: ['ingestion', 'health'] as const, queryFn: asks(() => ingestionService.health()), staleTime: OVERLAY_STALE_MS }),
  learnedFlow: (window: IngestionWindow) => ({ queryKey: ['ingestion', 'flow', window] as const, queryFn: asks(() => ingestionService.flow(window)), staleTime: OVERLAY_STALE_MS }),
  learnedStats: (days: number) => ({ queryKey: ['ingestion', 'stats', days] as const, queryFn: asks(() => ingestionService.stats(days)), staleTime: OVERLAY_STALE_MS }),
  /** for useInfiniteQuery: a long record comes in parts */
  learnedDetail: (id: string) => ({
    queryKey: ['ingestion', 'detail', id] as const, queryFn: ({ pageParam }: { pageParam: number }) => ingestionService.detail(id, pageParam),
    initialPageParam: 0, getNextPageParam: (last: Awaited<ReturnType<typeof ingestionService.detail>>) => (last.hasMore ? last.nextOffset ?? undefined : undefined),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** Need You's queue (GET /attention). ONE cache for the overlay, the Welcome
   *  card and the AlertsPill (useAttentionQueue adds a 30s refetchInterval). */
  // Workspace: each location has its own keys (design workspace-working-location.md §4).
  // Each read is bounded by WORKSPACE_READ_TIMEOUT_MS and not retried by itself: a
  // failure shows the overlay's Retry at once, so the wait is that bound, not twice it.
  workspaceLocations: () => ({
    queryKey: ['overlay', 'swarmws', 'locations'] as const,
    queryFn: asks(() => workspaceLocationsService.list()),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  workspaceSummary: (key: string) => ({
    queryKey: ['overlay', 'swarmws', key, 'summary'] as const,
    queryFn: asks(() => workspaceLocationsService.summary(key)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  workspaceRepoTree: (key: string) => ({
    queryKey: ['overlay', 'swarmws', key, 'tree'] as const,
    queryFn: asks(() => workspaceLocationsService.tree(key, 1)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  // Inbox (design 2026-11-20-inbox.md §7). Every key starts ['overlay', 'inbox'] so one
  // invalidateOverlay(qc, 'inbox') after a write refreshes the counts (which the nav
  // badge shares), the lists and the sends together. A failed read is not retried on its
  // own: the overlay shows Retry, and a backend without the routes stays quiet.
  // `bot`: only what belongs to that Bot (each item belongs to exactly one)
  inboxCounts: (bot: InboxBot) => ({
    queryKey: ['overlay', 'inbox', 'counts', bot] as const,
    queryFn: asks(() => inboxService.counts(bot)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  /** The Inbox's quiet lists are read without what their rows do not show closed
   *  (`inboxItem` when one is opened). */
  inboxItems: (lane: LaneName, bot: InboxBot) => ({
    queryKey: ['overlay', 'inbox', 'items', bot, lane] as const,
    queryFn: asks(() => (bot === 'inbox' && lane !== 'reply' ? inboxService.quietItems(lane) : inboxService.items(lane, bot))),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  /** One item whole: what a row of a quiet list says once it is opened. */
  inboxItem: (id: string) => ({
    queryKey: ['overlay', 'inbox', 'item', id] as const,
    queryFn: asks(() => inboxService.item(id)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  /** Every entry of the feeds that holds the words (External Signals' search). */
  inboxSearch: (bot: InboxBot, lane: LaneName, words: string) => ({
    queryKey: ['overlay', 'inbox', 'search', bot, lane, words] as const,
    queryFn: asks(() => inboxService.items(lane, bot, words)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  inboxAnswered: (bot: InboxBot) => ({
    queryKey: ['overlay', 'inbox', 'answered', bot] as const,
    queryFn: asks(() => inboxService.answered(bot)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  inboxGroups: (bot: InboxBot) => ({
    queryKey: ['overlay', 'inbox', 'groups', bot] as const,
    queryFn: asks(() => inboxService.groups(bot)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  /** Automatic replies: the setting and every list. While they are on it is read again by itself:
   *  a reply starts its two minutes without a press here, and must be seen in time to stop it. */
  inboxAuto: () => ({
    queryKey: ['overlay', 'inbox', 'auto'] as const,
    queryFn: () => inboxAutoService.get(),
    staleTime: OVERLAY_STALE_MS,
    refetchInterval: (q: { state: { data?: AutoOut } }) => (q.state.data?.waiting?.length ? 3_000 : q.state.data?.mode_now === 'on' ? 10_000 : false),
    retry: false,
  }),
  /** Who the leader rule holds back: at most a day old in the backend, so a write leaves it. */
  inboxHeldBack: () => ({
    queryKey: ['overlay', 'inbox-held-back'] as const,
    queryFn: () => inboxAutoService.heldBack(),
    staleTime: 60 * 60_000,
    retry: false,
  }),
  inboxSends: (filter: SendsFilter, bot: InboxBot) => ({
    queryKey: ['overlay', 'inbox', 'sends', bot, filter] as const,
    queryFn: asks(() => inboxService.sends(filter, bot)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  inboxTrends: () => ({
    queryKey: ['overlay', 'inbox', 'trends'] as const,
    queryFn: asks(() => inboxService.trendSummary()),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  inboxSources: () => ({
    queryKey: ['overlay', 'inbox', 'sources'] as const,
    queryFn: asks(() => inboxService.sources()),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  inboxFeeds: () => ({
    queryKey: ['overlay', 'inbox', 'feeds'] as const,
    queryFn: asks(() => inboxService.listFeeds()),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  /** The reply target resolved fresh from the source: asked only once the person starts to
   *  write or presses Send (bots/reply), since the source can take seconds. Until then the page
   *  shows the recipient the draft was written for (`inboxDraft`). */
  inboxTarget: (id: string) => ({
    queryKey: ['overlay', 'inbox', 'target', id] as const,
    queryFn: asks(() => inboxService.target(id), true),
    staleTime: 0,
    retry: false,
  }),
  inboxDraft: (id: string) => ({
    queryKey: ['overlay', 'inbox', 'draft', id] as const,
    // the first read of an item writes its draft
    queryFn: asks(() => inboxService.draft(id), true),
    staleTime: 0,      // a chat may have saved a newer one meanwhile
    retry: false,
  }),
  /** Every Bot the Bots page lists: the person's, then GitHub Community and External
   *  Signals once their sources are connected (backend core/bots/roster.py). Under both
   *  'bots' and 'inbox' writes: an action on an item changes what a row counts (invalidateOverlay). */
  botsRoster: () => ({
    queryKey: ['overlay', 'bots', 'roster'] as const,
    queryFn: ofBots((s) => s.roster()),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** The Bots nav card's count (navBadges): under the list's key prefix, so whatever
   *  refreshes the Bots page refreshes it. */
  botsAttention: () => ({
    queryKey: ['overlay', 'bots', 'attention'] as const,
    queryFn: ofBots((s) => s.attentionCounts()),
    staleTime: OVERLAY_STALE_MS,
  }),
  botDetail: (id: string) => ({
    queryKey: ['overlay', 'bots', 'detail', id] as const,
    queryFn: ofBots((s) => s.detail(id)),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** A publishing Bot's page and one of its notes whole. Read anew at every opening: a chat may
   *  have changed a note or the topics. Under 'bots', so an action there refreshes the roster too. */
  socialPage: (platform: string) => ({
    queryKey: ['overlay', 'bots', 'social', platform] as const,
    queryFn: ofSocial((s) => s.page(platform)),
    staleTime: 0,
  }),
  socialNote: (platform: string, id: string) => ({
    queryKey: ['overlay', 'bots', 'social-note', platform, id] as const,
    queryFn: ofSocial((s) => s.note(platform, id)),
    staleTime: 0,
  }),
  /** A Bot's wakes, newest first, for useInfiniteQuery: a page asks after the last one's end. */
  botWakes: (id: string) => ({
    queryKey: ['overlay', 'bots', 'wakes', id] as const,
    queryFn: async ({ pageParam, signal }: { pageParam: string; signal?: AbortSignal }) => {
      const s = await bots();
      return asking({ signal }, () => s.wakes(id, pageParam || undefined));
    },
    initialPageParam: '',
    getNextPageParam: (last: WakePage) => (last.more ? last.wakes[last.wakes.length - 1]?.wake : undefined),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** Its weekly report and the line of each measure. */
  botReport: (id: string) => ({
    queryKey: ['overlay', 'bots', 'report', id] as const,
    queryFn: ofBots((s) => s.report(id)),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** The comments a review Bot published in the person's name (design 2026-12-08-bots-review
   *  §3.5, §8): under 'bots', so a pause reads them again; keyed by the
   *  Bot's last wake too, so a wake seen on its page (which may have published) reads them again. */
  botPublishedComments: (id: string, lastWake?: string | null) => ({
    queryKey: ['overlay', 'bots', 'published-comments', id, lastWake ?? null] as const,
    queryFn: ofBots((s) => s.publishedComments(id)),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** The templates a Bot can be added from, and a draft's enable form (design
   *  2026-12-01-bots-entry §4, §4A.3): read fresh on every open (a file of the draft may
   *  change while it waits). */
  botTemplates: () => ({
    queryKey: ['overlay', 'bots', 'templates'] as const,
    queryFn: ofBots((s) => s.templates()),
    staleTime: 0,
  }),
  /** A review Bot's reviewed changes of the last 7 days, with their state as the Bot
   *  runtime keeps it fresh in the background (no review-source read when the page opens):
   *  read again when the Bot woke since (a wake reviews more). */
  botReviews: (id: string, lastWake?: string | null) => ({
    queryKey: ['overlay', 'bots', 'reviews', id, lastWake ?? null] as const,
    queryFn: ofBots((s) => s.reviews(id)),
    staleTime: OVERLAY_STALE_MS,
  }),
  /** The comments a review Bot kept for the person (drafts for them to post). */
  botKeptComments: (id: string) => ({
    queryKey: ['overlay', 'bots', 'kept-comments', id] as const,
    queryFn: ofBots((s) => s.keptComments(id)),
    staleTime: OVERLAY_STALE_MS,
  }),
  botDraft: (id: string) => ({
    queryKey: ['overlay', 'bots', 'draft', id] as const,
    queryFn: ofBots((s) => s.draft(id)),
    staleTime: 0,
  }),
  /** The code-review sources (BotReviewSources): under 'bots', so a set-up there reads
   *  them again; read fresh on every open (a source's health changes with every poll). */
  botReviewSources: () => ({
    queryKey: ['overlay', 'bots', 'review-sources'] as const,
    queryFn: ofBots((s) => s.reviewSources()),
    staleTime: 0,
  }),
  /** The Brain page: what was decided and corrected this week, one Brain's last decisions,
   *  and the search (everything, or one Brain). Keys start ['overlay', 'brain'], so a
   *  withdrawal reads them again together (invalidateOverlay(qc, 'brain')). */
  brainRecent: () => ({
    queryKey: ['overlay', 'brain', 'recent'] as const,
    queryFn: getBrainRecent,
    staleTime: OVERLAY_STALE_MS,
  }),
  brainRecentOf: (brain: string) => ({
    queryKey: ['overlay', 'brain', 'recent', brain] as const,
    queryFn: asks(() => getOneBrainRecent(brain)),
    staleTime: OVERLAY_STALE_MS,
  }),
  brainSearch: (words: string, brain?: string) => ({
    queryKey: ['overlay', 'brain', 'search', brain ?? null, words] as const,
    queryFn: asks(() => searchBrains(words, brain)),
    staleTime: OVERLAY_STALE_MS,
    retry: false,
  }),
  needsYou: () => ({
    queryKey: ['overlay', 'needs-you'] as const,
    queryFn: asks(() => attentionService.fetchAttention()),
    staleTime: OVERLAY_STALE_MS,
  }),
};

type AnyOptions = { queryKey: readonly unknown[]; queryFn: (ctx: { signal?: AbortSignal }) => Promise<unknown>; staleTime: number };

/** What prefetching needs from the app: the current agent (All Chats is per agent). */
export interface PrefetchCtx { agentId?: string | null }

/** What a nav item prefetches: the overlay's default (first-render) queries. */
export const NAV_PREFETCH: Partial<Record<OverlayId, (ctx: PrefetchCtx) => AnyOptions[]>> = {
  history: ({ agentId }) => (agentId ? [overlayQuery.historySessions(agentId), overlayQuery.agents()] : []),
  artifacts: () => [overlayQuery.artifactsProducts(), overlayQuery.pollinateWorks()],
  context: () => [overlayQuery.brainEntries('evolution'), overlayQuery.brainEntries('memory'), overlayQuery.brainEntries('rules'), overlayQuery.contextLite()],
  library: () => [overlayQuery.libraryNative(), overlayQuery.libraryRecent(), overlayQuery.libraryMounts()],
  health: () => [overlayQuery.cognitionLevel(), overlayQuery.cognitionHealth('7d')],
  learning: () => [overlayQuery.cognitionLevel(), overlayQuery.cognitionHealth('7d')],
  'brain-hub': () => [brainsWithPinnedQuery(), overlayQuery.brainRecent()],
  todo: () => [overlayQuery.todo(TODO_DEFAULT_DAYS), overlayQuery.needsYou()],
  pollinate: () => [overlayQuery.artifactsProducts(), overlayQuery.pollinateWorks()],
  jobs: () => [overlayQuery.botsRoster(), overlayQuery.jobsRoster()],
  capabilities: () => [overlayQuery.capabilitiesApps()],
  // one page: what is to decide, and the person's own list beside it
  'needs-you': () => [overlayQuery.needsYou(), overlayQuery.todo(TODO_DEFAULT_DAYS)],
  // Bots opens on the overview: the roster, what waits in the Inbox, today's picks, the jobs
  bots: () => [overlayQuery.botsRoster(), overlayQuery.inboxItems('reply', 'inbox'), overlayQuery.inboxItems('aware', 'inbox'),
    overlayQuery.inboxTrends(), overlayQuery.jobsRoster()],
  // the list + the last-shown location's own summary (its tree loads on open)
  swarmws: () => [overlayQuery.workspaceLocations(), overlayQuery.workspaceSummary(lastWorkspaceLocation)],
};

/** The pages that read this query as they open, by any of their tabs: opened while it is read
 *  ahead, it is their own read. */
function pagesOf({ queryKey }: AnyOptions, ctx: PrefetchCtx): string[] {
  const key = hashKey(queryKey);
  const all = Object.entries(NAV_PREFETCH);
  const places = new Set(all.filter(([, of]) => of(ctx).some((o) => hashKey(o.queryKey) === key)).map(([id]) => placeOf(id)));
  return all.map(([id]) => id).filter((id) => places.has(placeOf(id)));
}

/** Prefetch a nav item's overlay code and data (no-op when loaded / fresh), after what the page
 *  on screen still reads, or at once when it is opened (services/reads `readAhead`). Never throws. */
export function prefetchNav(qc: QueryClient, id: OverlayId, ctx: PrefetchCtx = {}): void {
  loadOverlayChunk(id);   // the overlay's code (overlayChunks), then its data
  for (const opts of NAV_PREFETCH[id]?.(ctx) ?? []) {
    void readAhead(() => qc.prefetchQuery(opts), pagesOf(opts, ctx)).catch(() => { /* the overlay's own query reports it */ });
  }
}

/** The pages whose first read takes seconds on a busy machine, in the order they are read. */
const WARM: OverlayId[] = ['needs-you', 'history', 'artifacts', 'brain-hub', 'library', 'context', 'todo'];

/** Read the places' opening data once, one page after the other (never all at once: the
 *  person is starting to work), and keep it for as long as the app runs, so a page opens on
 *  what it last knew and refreshes behind it, never on "Loading". Only data: the code of a
 *  page still loads with its first hover. Returns when all is read; never throws. */
export async function warmPlaces(qc: QueryClient, ctx: PrefetchCtx = {}): Promise<void> {
  for (const id of WARM) {
    for (const opts of NAV_PREFETCH[id]?.(ctx) ?? []) {
      qc.setQueryDefaults(opts.queryKey, { gcTime: Infinity });
      await readAhead(() => qc.prefetchQuery({ ...opts, gcTime: Infinity }), pagesOf(opts, ctx)).catch(() => { /* the page's own read reports it */ });
    }
  }
}

/** `detail`: the id of the chat that was just deleted. */
export const CHAT_DELETED_EVENT = 'swarm:chat-deleted';

/** A chat was deleted: out of every list and search held here, and All Chats is told (the
 *  search is over every agent's chats, so no one list shows that a chat is gone). */
export function forgetChat(qc: QueryClient, id: string): void {
  const without = (rows: Array<{ id: string }> | undefined) => (Array.isArray(rows) ? rows.filter((r) => r.id !== id) : rows);
  qc.setQueriesData({ queryKey: ['chatSessions'] }, without);
  qc.setQueriesData({ queryKey: ['overlay', 'history', 'search'] }, without);
  qc.removeQueries({ queryKey: ['overlay', 'history', 'turns', id] });
  qc.removeQueries({ queryKey: ['chat-summary', id] });
  window.dispatchEvent(new CustomEvent(CHAT_DELETED_EVENT, { detail: id }));
}

/** Mark an overlay's data stale after a write; an open overlay refetches. An Inbox item is
 *  counted on its Bot's row and on the nav card: they are read again with it. */
export async function invalidateOverlay(qc: QueryClient, id: string): Promise<void> {
  await Promise.all([
    qc.invalidateQueries({ queryKey: ['overlay', id] }),
    ...(id === 'inbox' ? [qc.invalidateQueries({ queryKey: overlayQuery.botsRoster().queryKey }),
      qc.invalidateQueries({ queryKey: overlayQuery.botsAttention().queryKey })] : []),
  ]);
}
