/**
 * inbox — client for the Inbox API (`/api/inbox`, design docs/design/2026-11-20-inbox.md
 * §7-§8). The shapes below mirror `backend/schemas/inbox.py`, which is the source of
 * truth: a field added there is added here under the same (snake_case) name, so the UI
 * reads exactly what the router returns.
 *
 * Two calls return a refusal as a VALUE instead of throwing, because the UI shows the
 * server's reason in place and must never retry by itself:
 *   - `send`: 403 (the caller is not the person; body `{detail: <sentence>, code}`) /
 *     409 (target_changed, redacted, not_open, ...), whose body is `{detail: SendRefusalOut}`;
 *   - `addSource`: 400 whoami_failed (with the source's `fix`), 409 already_added, 422,
 *     503 secret_store_unavailable, whose body is `{detail: SourceRefusalOut}`.
 * The shared axios interceptor would flatten FastAPI's `{detail: {...}}` body (the
 * reason code, the redacted spans, the fix), so these accept those statuses through
 * `validateStatus` and parse the body here. No method in this file retries (the api
 * instance sends a write again once only when the daemon refused it before any route
 * ran, for want of a caller key: services/callerKey.ts).
 *
 * Secrets (a Slack user token, a mail password) are sent once in a request body and
 * never come back: no type below has a field that could hold one.
 *
 * Feed configuration (`/api/inbox/feeds`, moved from the deleted Community page in the
 * same shape, `FeedsOut`); `listFeeds` maps it to the `FeedSource` shape the feed editor
 * reads.
 *
 * Key exports: `inboxService`, the schema types, `parseSendRefusal`,
 * `parseSourceRefusal`, `channelKey`.
 */
import api from './api';

/** One configured feed, a view of config.yaml `feeds:` (camelCase of `FeedOut`). */
export interface FeedSource {
  id: string;
  name: string;
  type: string;
  tier: string;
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
  tags: string[];
}

export type LaneName = 'reply' | 'proposed' | 'aware' | 'trend';
export type SendStatusName = 'reserved' | 'sent' | 'failed' | 'unknown';
export type SourceHealthName = 'ok' | 'auth_failed' | 'error' | 'read_only';
export type ItemStateName = 'open' | 'replied' | 'done' | 'dismissed' | 'snoozed';
export type SendsFilter = 'all' | 'mine' | 'auto';
/** `reopen`: a feed item asked less of is taken back; an item closed because the person answered
 *  outside the app is still open after all. */
export type ItemAction = 'later' | 'dismiss' | 'done' | 'to_aware' | 'mute_sender' | 'reopen';
/** The Bot a source, an item or a send belongs to (backend core/inbox/owners.py): each in exactly one. */
export type InboxBot = 'inbox' | 'github' | 'signals';
/** When a snoozed item comes back: in 3 hours, tomorrow 9:00 local, next Monday 9:00 local. */
export type SnoozeUntil = '3h' | 'tomorrow' | 'next_week';

export interface InboxCounts {
  reply: number;
  proposed: number;
  aware: number;
  trend: number;
  sends_need_you: number;
  skipped: number;
  unhealthy_sources: string[];
  updated_at: string | null;
}

export interface ItemOut {
  id: string;
  lane: LaneName;
  state: ItemStateName;
  source_id: string;
  source_kind: string;
  channel_label: string;
  author: string;
  /** The sender's id in the source (an address, a user id); '' for a notice without one. */
  author_id: string;
  author_role: string;
  where: string;
  received_at: string;
  late: boolean;
  ask: string;
  ask_sub: string;
  excerpt: string;
  url: string;
  priority: number;
  producer: string | null;
  /** 需要知道 items the person must act on (approve, renew, fill in) without replying. */
  needs_action: boolean;
  /** YYYY-MM-DD the action is due by, when the message names one. */
  due: string | null;
  /** The message named an hour, and it is behind us. */
  due_passed?: boolean;
  /** Open items of this thread in this lane, this row included (the list shows one row per thread). */
  thread_count: number;
  /** Why triage could not lower it: 'replied_recently' = the person replied to this author on
   *  this channel in the last 30 days, so a direct message or mention stays in 等你回复. */
  floor_reason?: string;
  /** Whose it is (`InboxBot`). */
  bot?: InboxBot;
  /** An item to act on, by its due date: past, within a week, later or no date; '' asks nothing. */
  when?: 'late' | 'week' | 'later' | '';
  /** Items with the same value are one thing to do (the same notice for several accounts). */
  batch?: string;
  /** How sure the producer of a proposed comment is, 0-10; null when it did not say. */
  confidence?: number | null;
  /** When its conversation was last read (its arrival until then). */
  checked_at?: string;
  /** Its source cannot be read now: it may have changed since `checked_at`. */
  source_down?: boolean;
  /** Others wrote on in the conversation then: a draft with an earlier `read_at` is out of date. */
  moved_at?: string | null;
  /** A `replied` item the person answered outside the app: how. */
  answered?: AnsweredOut | null;
  /** Why it was not answered by itself, or that it is about to be (./inboxAuto). */
  auto?: { id: string; state: string; line: string; reason: string; params: Record<string, string | number> } | null;
}

/** chat: in the 1:1 DM with the author; thread: in the same thread; group: at the top level of the
 *  same group; mail; reaction: they reacted to the message. */
export interface AnsweredOut {
  how: 'chat' | 'thread' | 'group' | 'mail' | 'reaction';
  at: string;
  url: string;
  /** the group's name (thread, group) */
  where: string;
  /** the reaction's name */
  emoji: string;
}

/** What one group said lately without naming the person; put away with `actMany`. */
export interface GroupOut {
  id: string;
  source_id: string;
  source_kind: string;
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

/** A row of a quiet list (`?brief=1`): what it shows closed. */
export type ItemBrief = Pick<ItemOut, 'id' | 'lane' | 'source_kind' | 'channel_label' | 'author' | 'received_at' | 'ask'
  | 'needs_action' | 'due' | 'due_passed' | 'thread_count' | 'when' | 'batch'>;
/** What such a row does not say. */
const UNSAID: Omit<ItemOut, keyof ItemBrief> = { state: 'open', source_id: '', author_id: '', author_role: '', where: '', late: false,
  ask_sub: '', excerpt: '', url: '', priority: 3, producer: null };

export interface TargetOut {
  label: string;
  recipients: string[];
  public: boolean;
  flags: string[];
  target_sha: string;
  can_send: boolean;
}

export interface DraftOut {
  id: string;
  item_id: string;
  text: string;
  lang: string;
  note: string;
  created_at: string;
  /** When the conversation was read for it (against `ItemOut.moved_at`). */
  read_at?: string;
  /** The research notes of a draft a Bot prepared ahead, each with its Brain unit. */
  evidence?: Array<{ text: string; brain: string; unit: string }>;
  /** who a reply would have reached when it was written; null: it kept none (an older draft) */
  target?: TargetOut | null;
}

/** `POST /items/{id}/draft/shown`: the first time the desktop UI displayed that draft. */
export interface DraftShownOut {
  draft_id: string;
  shown_at: string;
}

export interface SendRequest {
  draft_id: string | null;
  text: string;
  target_sha: string;
}

export interface SendOut {
  id: string;
  item_id: string;
  origin: 'click' | 'auto';
  producer: string | null;
  status: SendStatusName;
  to_label: string;
  source_kind: string;
  channel_label: string;
  text: string;
  url: string;
  created_at: string;
  sent_at: string | null;
  error: string;
  blocked_by_source: boolean;
  has_reply: boolean;
  reply_item_id: string | null;
}

export interface SendsOut {
  need_you: SendOut[];
  sent: SendOut[];
  total_7d: number;
  auto_7d: number;
}

/** One feed entry a pick cites. */
export interface TrendSource {
  title: string;
  source_label: string;
  item_id: string | null;
  url: string;
  less?: boolean;
}

/** One pick: what is moving. `source_label`, `item_id` and `url` are its first source's. */
export interface TrendPoint {
  title: string;
  why: string;
  source_label: string;
  item_id: string | null;
  url: string;
  sources: TrendSource[];
  /** The person asked for less like it: like each of its sources. */
  less?: boolean;
}

export type HeatUnit = 'points' | 'stars_per_day' | 'stars_today' | 'trending' | 'upvotes';

/** A repository or a model of the page's lists. */
export interface RisingItem {
  title: string;
  description: string;
  url: string;
  /** How hot it is where it was found; comparable inside one unit only. */
  heat: { value: number; unit: HeatUnit } | null;
}

export interface TrendSummaryOut {
  generated_at: string | null;
  points: TrendPoint[];
  feeds: number;
  watched_repos: number;
  /** YYYY-MM-DD, the local day of `points`; '' when there is none. */
  day: string;
  /** How many entries the feeds brought in the last 24 hours. */
  read_from: number;
  /** The days before, newest first. */
  earlier: Array<{ day: string; points: TrendPoint[] }>;
  /** The last 7 days, hottest first. */
  repositories: RisingItem[];
  models: RisingItem[];
}

export interface SourceOut {
  id: string;
  kind: string;
  channel_label: string;
  /** Whose source it is (`InboxBot`). */
  bot?: InboxBot;
  backend: string;
  identity: string;
  interval_s: number;
  health: SourceHealthName;
  fix: string;
  last_pull_at: string | null;
  last_error: string;
  /** A failing conversation source that has not pulled for long: when it last pulled. */
  stalled_since?: string | null;
  /** last_error in plain words. */
  problem?: string;
  can_send: boolean;
  detail: string;
  /** why sending is off (read_only): shown in the channel row */
  status_detail: string;
  enabled: boolean;
  /** watched_channels, extra_addresses, ... (never a secret) */
  options: Record<string, unknown>;
  /** How long its messages took over the last `days` days; null when none was stored. */
  latency?: SourceLatency | null;
}

/** Seconds from arrival to stored in the Inbox and to the first draft (p50 / p90), over the
 *  pulled items of one source stored in the last `days` days; null when no item has it. */
export interface SourceLatency {
  stored_p50_s: number | null;
  stored_p90_s: number | null;
  stored_n: number;
  draft_p50_s: number | null;
  draft_p90_s: number | null;
  draft_n: number;
  days: number;
}

/** A source this machine can connect with one click (`addSource` with its kind,
 *  backend and options). */
export interface AvailableSourceOut {
  kind: string;
  backend: string;
  channel_label: string;
  label: string;
  options: Record<string, unknown>;
  identity: string;
  detail: string;
  added: boolean;
  source_id: string | null;
}

export interface SourceCreateRequest {
  kind: string;
  backend: string;
  options?: Record<string, unknown>;
  /** slack-web: user_token; imap: password (and smtp_password) */
  secrets?: Record<string, string>;
}

export interface SourcePatchRequest {
  enabled?: boolean;
  interval_s?: number;
  watched_channels?: string[];
  extra_addresses?: string[];
  /** senders (ids / mail addresses) whose messages never wait on a reply; any conversation source */
  quiet_senders?: string[];
}

export interface SourceDeletedOut {
  id: string;
  items: number;
  drafts: number;
  sends: number;
}

/** `SourceRefusalOut` with the HTTP status: why a source was not added. */
export interface SourceRefusal {
  status: number;
  code: string;
  message: string;
  fix: string;
}

export type AddSourceResult = { ok: true; source: SourceOut } | { ok: false; refusal: SourceRefusal };

export interface FeedOut {
  id: string; name: string; type: string; tier: string; enabled: boolean; managed_by: string;
  member_kind: string | null; member_count: number; members: string[]; members_truncated: boolean; tags: string[];
}

export interface FeedsOut {
  count: number;
  sources: FeedOut[];
}

/** `SendRefusalOut` (backend/schemas/inbox.py) with the HTTP status. `code` is the
 *  reason (`target_changed`, `redacted`, `not_open`, `cannot_send`, `source_removed`,
 *  `forbidden` for a 403); `message` its text for the person; `spans` the [start, end)
 *  code-point ranges of the draft redaction would change (only for `redacted`);
 *  `target` the fresh target (only for `target_changed`); `reason` the code of the caller
 *  check that refused (403: `not_the_person`, `caller_refused`). */
export interface SendRefusal {
  status: number;
  code: string;
  message: string;
  spans: Array<{ start: number; end: number }>;
  target?: TargetOut | null;
  reason?: string;
}

export type SendResult = { ok: true; send: SendOut } | { ok: false; refusal: SendRefusal };

/** The channel colour family of a source kind (`--color-channel-<key>` in index.css).
 *  `feed:<type>` is one family; a kind with no token yet is `other`. */
export type ChannelKey = 'slack' | 'mail' | 'github' | 'feed' | 'other';
export function channelKey(sourceKind: string): ChannelKey {
  const k = (sourceKind || '').toLowerCase();
  if (k === 'slack' || k === 'mail' || k === 'github' || k === 'feed') return k;
  if (k.startsWith('feed:')) return 'feed';
  return 'other';
}

/** The Bot a source of this kind belongs to (the backend's rule, core/inbox/owners.py). */
export const botOfKind = (kind: string): InboxBot => {
  const k = channelKey(kind);
  return k === 'github' ? 'github' : k === 'feed' ? 'signals' : 'inbox';
};

const enc = encodeURIComponent;
const ofBot = (bot: InboxBot | undefined, lead: '?' | '&') => (bot ? `${lead}bot=${bot}` : '');

/** sha256 (hex) of the UTF-8 text: the backend's `hashlib.sha256(text.encode("utf-8"))`. */
export async function textSha(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

function spansOf(raw: unknown): Array<{ start: number; end: number }> {
  if (!Array.isArray(raw)) return [];
  const out: Array<{ start: number; end: number }> = [];
  for (const s of raw) {
    if (!s || typeof s !== 'object') continue;
    const { start, end } = s as { start?: unknown; end?: unknown };
    if (typeof start === 'number' && typeof end === 'number' && end > start && start >= 0) out.push({ start, end });
  }
  return out;
}

const str = (v: unknown) => (typeof v === 'string' ? v : '');

/** The `detail` object of a FastAPI error body, or `{message}` for a string detail (a
 *  framework 4xx that is not the contract's). */
function detailOf(body: unknown): Record<string, unknown> {
  const detail = body && typeof body === 'object' ? (body as Record<string, unknown>).detail : undefined;
  if (typeof detail === 'string') return { message: detail };
  return detail && typeof detail === 'object' && !Array.isArray(detail) ? (detail as Record<string, unknown>) : {};
}

/** Read a 409 body of a sending route (`{detail: SendRefusalOut}`), or the 403 of a caller
 *  the route refused (`{detail: <sentence>, code: 'not_the_person' | 'caller_refused'}`,
 *  backend middleware/error_handler.caller_refused_handler): its sentence is the message
 *  and its code the `reason`. Malformed spans are dropped, never trusted. */
export function parseSendRefusal(status: number, body: unknown): SendRefusal {
  const d = detailOf(body);
  const target = d.target && typeof d.target === 'object' ? (d.target as TargetOut) : null;
  const callerCode = status === 403 && body && typeof body === 'object'
    ? str((body as Record<string, unknown>).code) : '';
  return {
    status,
    code: str(d.code) || (status === 403 ? 'forbidden' : 'conflict'),
    message: str(d.message),
    spans: spansOf(d.spans),
    ...(target ? { target } : {}),
    ...(callerCode ? { reason: callerCode } : {}),
  };
}

/** Read a refused source write: `{detail: SourceRefusalOut}` (400/409/422/503). */
export function parseSourceRefusal(status: number, body: unknown): SourceRefusal {
  const d = detailOf(body);
  return { status, code: str(d.code) || 'refused', message: str(d.message), fix: str(d.fix) };
}

function toCounts(raw: unknown): InboxCounts {
  const d = (raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}) as Partial<InboxCounts>;
  const n = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : 0);
  return {
    reply: n(d.reply),
    proposed: n(d.proposed),
    aware: n(d.aware),
    trend: n(d.trend),
    sends_need_you: n(d.sends_need_you),
    skipped: n(d.skipped),
    unhealthy_sources: Array.isArray(d.unhealthy_sources) ? d.unhealthy_sources.filter((s): s is string => typeof s === 'string') : [],
    updated_at: typeof d.updated_at === 'string' ? d.updated_at : null,
  };
}

const list = <T,>(raw: unknown): T[] => (Array.isArray(raw) ? (raw as T[]) : []);
const picks = (raw: unknown): TrendPoint[] => list<TrendPoint>(raw).map((p) => ({ ...p, sources: list<TrendSource>(p.sources) }));


export const inboxService = {
  async counts(bot?: InboxBot): Promise<InboxCounts> {
    return toCounts((await api.get(`/inbox/counts${ofBot(bot, '?')}`)).data);
  },
  /** The open items of a lane, one row per thread, newest first (at most 200); `query`: only
   *  those whose title or text holds it. */
  async items(lane: LaneName, bot?: InboxBot, query?: string): Promise<ItemOut[]> {
    return list<ItemOut>((await api.get(
      `/inbox/items?lane=${enc(lane)}${ofBot(bot, '&')}${query ? `&q=${enc(query)}` : ''}`)).data);
  },
  /** What the person answered outside the app in the last week, newest first. */
  async answered(bot: InboxBot): Promise<ItemOut[]> {
    return list<ItemOut>((await api.get(`/inbox/answered${ofBot(bot, '?')}`)).data);
  },
  /** What groups said lately, one entry a group, newest first. */
  async groups(bot: InboxBot): Promise<GroupOut[]> {
    return list<GroupOut>((await api.get(`/inbox/groups${ofBot(bot, '?')}`)).data);
  },
  /** The Inbox Bot's own items to do later or only to know: what a row shows before it is
   *  opened. What it does not say is empty here; `item` has it. */
  async quietItems(lane: LaneName): Promise<ItemOut[]> {
    return list<ItemBrief>((await api.get(`/inbox/items?lane=${enc(lane)}&bot=inbox&brief=1`)).data).map((x) => ({ ...UNSAID, ...x }));
  },
  async item(id: string): Promise<ItemOut> {
    return (await api.get<ItemOut>(`/inbox/items/${enc(id)}`)).data;
  },
  async target(id: string): Promise<TargetOut> {
    return (await api.get<TargetOut>(`/inbox/items/${enc(id)}/target`)).data;
  },
  async draft(id: string): Promise<DraftOut> {
    return (await api.get<DraftOut>(`/inbox/items/${enc(id)}/draft`)).data;
  },
  async redraft(id: string): Promise<DraftOut> {
    return (await api.post<DraftOut>(`/inbox/items/${enc(id)}/redraft`)).data;
  },
  /** The person was shown this draft with this text (the reply view calls it when the draft
   *  is displayed); reading the draft never counts. */
  async markShown(id: string, draftId: string, text: string): Promise<DraftShownOut> {
    const body = { draft_id: draftId, text_sha: await textSha(text) };
    return (await api.post<DraftShownOut>(`/inbox/items/${enc(id)}/draft/shown`, body)).data;
  },
  /** The only call that sends. One POST, never retried; 403/409 come back as a refusal. */
  async send(id: string, body: SendRequest): Promise<SendResult> {
    const res = await api.post(`/inbox/items/${enc(id)}/send`, body, {
      validateStatus: (s) => (s >= 200 && s < 300) || s === 403 || s === 409,
    });
    if (res.status === 403 || res.status === 409) return { ok: false, refusal: parseSendRefusal(res.status, res.data) };
    return { ok: true, send: res.data as SendOut };
  },
  /** `asOf`: when the person pressed it; a message that came to the thread later stays open. */
  async action(id: string, action: ItemAction, until?: SnoozeUntil, asOf?: string): Promise<ItemOut> {
    const body = { action, ...(until && { until }), ...(asOf && { as_of: asOf }) };
    return (await api.post<ItemOut>(`/inbox/items/${enc(id)}/action`, body)).data;
  },
  /** `done` for many rows at once (each row's open thread included, as it was at `asOf`). */
  async actMany(ids: string[], action: 'done', asOf?: string): Promise<number> {
    const d = (await api.post(`/inbox/items/actions`, { ids, action, ...(asOf && { as_of: asOf }) })).data as { handled?: number };
    return typeof d?.handled === 'number' ? d.handled : 0;
  },
  async sends(filter: SendsFilter, bot?: InboxBot): Promise<SendsOut> {
    const d = (await api.get(`/inbox/sends?filter=${enc(filter)}${ofBot(bot, '&')}`)).data as Partial<SendsOut> | undefined;
    return {
      need_you: list<SendOut>(d?.need_you),
      sent: list<SendOut>(d?.sent),
      total_7d: typeof d?.total_7d === 'number' ? d.total_7d : 0,
      auto_7d: typeof d?.auto_7d === 'number' ? d.auto_7d : 0,
    };
  },
  async notSent(sendId: string): Promise<SendOut> {
    return (await api.post<SendOut>(`/inbox/sends/${enc(sendId)}/not-sent`)).data;
  },
  async resend(sendId: string): Promise<SendOut> {
    return (await api.post<SendOut>(`/inbox/sends/${enc(sendId)}/resend`)).data;
  },
  async trendSummary(): Promise<TrendSummaryOut> {
    const d = (await api.get('/inbox/trends/summary')).data as Partial<TrendSummaryOut> | undefined;
    return {
      generated_at: typeof d?.generated_at === 'string' ? d.generated_at : null,
      points: picks(d?.points),
      feeds: typeof d?.feeds === 'number' ? d.feeds : 0,
      watched_repos: typeof d?.watched_repos === 'number' ? d.watched_repos : 0,
      day: str(d?.day),
      read_from: typeof d?.read_from === 'number' ? d.read_from : 0,
      earlier: list<{ day: string; points: TrendPoint[] }>(d?.earlier).map((e) => ({ ...e, points: picks(e.points) })),
      repositories: list<RisingItem>(d?.repositories),
      models: list<RisingItem>(d?.models),
    };
  },
  async sources(): Promise<SourceOut[]> {
    return list<SourceOut>((await api.get('/inbox/sources')).data);
  },
  async retrySource(id: string): Promise<SourceOut> {
    return (await api.post<SourceOut>(`/inbox/sources/${enc(id)}/retry`)).data;
  },
  /** What this machine can connect without typing anything; `refresh` probes again. It
   *  starts the configured MCP servers to list their tools, so it carries the header too. */
  async availableSources(refresh = false): Promise<AvailableSourceOut[]> {
    // a POST: listing starts the configured MCP servers (a side effect a GET must not have)
    return list<AvailableSourceOut>((await api.post(`/inbox/sources/available${refresh ? '?refresh=true' : ''}`)).data);
  },
  /** One POST; the backend stores the source only after its whoami succeeded. A refusal
   *  (whoami failed with its fix, already added, invalid) comes back as a value. */
  async addSource(body: SourceCreateRequest): Promise<AddSourceResult> {
    const res = await api.post('/inbox/sources', body, {
      validateStatus: (s) => (s >= 200 && s < 300) || s === 400 || s === 409 || s === 422 || s === 503,
    });
    if (res.status >= 400) return { ok: false, refusal: parseSourceRefusal(res.status, res.data) };
    return { ok: true, source: res.data as SourceOut };
  },
  async updateSource(id: string, patch: SourcePatchRequest): Promise<SourceOut> {
    return (await api.patch<SourceOut>(`/inbox/sources/${enc(id)}`, patch)).data;
  },
  async removeSource(id: string): Promise<SourceDeletedOut> {
    return (await api.delete<SourceDeletedOut>(`/inbox/sources/${enc(id)}`)).data;
  },
  /** Store a token or password of a source; it is never returned. */
  async setSourceSecret(id: string, name: string, value: string): Promise<SourceOut> {
    return (await api.post<SourceOut>(`/inbox/sources/${enc(id)}/secret`, { name, value })).data;
  },
  async refresh(): Promise<InboxCounts> {
    return toCounts((await api.post('/inbox/refresh')).data);
  },

  // ── feed configuration (config.yaml `feeds:`) ──
  async listFeeds(): Promise<FeedSource[]> {
    const d = (await api.get('/inbox/feeds')).data as Partial<FeedsOut> | undefined;
    return list<Partial<FeedOut> & Pick<FeedOut, 'id' | 'name' | 'type' | 'tier' | 'enabled'>>(d?.sources).map((s) => ({
      id: s.id,
      name: s.name,
      type: s.type,
      tier: s.tier,
      enabled: s.enabled,
      managedBy: s.managed_by ?? 'manual',
      members: s.members ?? [],
      memberCount: s.member_count ?? 0,
      membersTruncated: s.members_truncated ?? false,
      memberKind: s.member_kind ?? null,
      tags: s.tags ?? [],
    }));
  },
  async addFeed(feed: { id: string; name: string; type: string; tier?: string }): Promise<void> {
    await api.post('/inbox/feeds', feed);
  },
  async updateFeed(id: string, patch: { enabled?: boolean; tier?: string }): Promise<void> {
    await api.put(`/inbox/feeds/${enc(id)}`, patch);
  },
  async deleteFeed(id: string): Promise<void> {
    await api.delete(`/inbox/feeds/${enc(id)}`);
  },
  // member values hold slashes (URLs): sent in the body, never the path
  async addFeedMember(id: string, value: string): Promise<void> {
    await api.post(`/inbox/feeds/${enc(id)}/members`, { value });
  },
  async deleteFeedMember(id: string, value: string): Promise<void> {
    await api.delete(`/inbox/feeds/${enc(id)}/members`, { data: { value } });
  },
};
