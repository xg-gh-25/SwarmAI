/**
 * Bots API client (backend routers/bots.py; design docs/design/2026-11-27-bots.md).
 *
 * Reads: the Bot list (each card's status with its reason code, what waits for the person and its headline measure), one Bot's page (definition,
 * goal, acceptance, the SOP as it is now with its hash, status, what is open in its ledger,
 * open loops and its watch list), its wakes by page, its weekly report, and a review Bot's published
 * comments and its reviewed changes (the person's own read, sent with the caller key).
 * Changes (goal, the watch list, accept with the hash shown, declining a proposed SOP,
 * adding or removing an input, closing what the Bot asked, an open loop or something it
 * keeps track of, pause/resume) are the person's: the backend checks
 * that the caller is this desktop app (its caller key), not a process SwarmAI started.
 *
 * Types mirror the backend's JSON in snake_case.
 */
import api from './api';

/** A Bot's state, computed when read (backend core/bots/runner.bot_status; design
 *  2026-12-14-bots-restart-reconcile O2). ``connecting``: its inputs are being brought
 *  online since the backend started; ``online``: every input it reads answers, nothing to
 *  do; ``working``: a wake runs (``status_params.left`` of ``total`` items left);
 *  ``offline``: an input it needs does not answer (``status_params.sources``, each with
 *  its fix) or none is set up here. Failed wakes are a fact under any of these
 *  (``status_params.failed`` and ``last_reason``), never a state of their own.
 *  ``changed``: its goal or acceptance holds what the Bots page did not write
 *  (backend core/bots/record_hashes); it does not wake until the person confirms. */
export type BotState = 'not_started' | 'paused' | 'connecting' | 'online' | 'working' | 'offline'
  | 'changed';

export interface BotCard {
  id: string;
  name: string;
  keeps: string;
  status: BotState;
  /** the backend's English words: shown when the page does not know ``status_code`` */
  status_reason: string;
  /** why, as a code with its parameters (backend core/bots/runner.STATUS_CODES): the
   *  page says it in the person's language (components/layout/botsText.statusReason) */
  status_code?: string;
  status_params?: Record<string, unknown>;
  last_wake_at: string | null;
  open_escalations: number;
  /** made from a template or in chat and not enabled yet (backend core/bots/drafts) */
  draft?: boolean;
  /** how many things wait for the person (backend core/bots/cards): null when a fact it
   *  needs could not be read (never a partial count) */
  attention_count?: number | null;
  /** the same by kind (RosterRow.waits) */
  waits?: Record<string, number>;
  /** its headline measure against the baseline or last week (backend core/bots/cards) */
  headline?: BotHeadline | null;
}

/** A Bot's headline measure (backend core/bots/cards.headline): its weekly-report row. A
 *  share's delta is in points (current - compared). */
export interface BotHeadline {
  measure: string;
  unit: 'share' | 'seconds' | 'count' | null;
  baseline: number | null;
  current: number;
  compare: 'baseline' | 'last_week' | null;
  delta: number | null;
  trend: 'better' | 'worse' | 'same' | null;
}

/** One row of the Bots page (GET /bots/roster, backend core/bots/roster.py): a Bot of the
 *  person's (``kind: bot``, with its card) or one that comes with its sources
 *  (``kind: channel``: GitHub Community, External Signals), which has no definition. */
export interface RosterRow extends Pick<BotCard, 'id' | 'status' | 'status_reason' | 'status_code' | 'status_params'
  | 'attention_count' | 'last_wake_at' | 'draft'> {
  kind: 'bot' | 'channel';
  group: 'work' | 'external';
  /** a channel Bot has none: the page names it */
  name?: string;
  keeps?: string;
  /** what waits, by kind: reply, due, approve, unfixed, escalation, proposal, records, draft
   *  (their sum is ``attention_count``); GitHub Community: post, unsure, answer */
  waits: Record<string, number>;
  /** new things only to know (External Signals: today's picks) */
  fresh: number;
}

export interface Roster {
  bots: RosterRow[];
  /** false: the channel Bots could not be read, so they are missing, not absent */
  channels_readable: boolean;
}

export interface WakeAction {
  action: string;
  thread: string | null;
  verdict: 'allow' | 'hold' | 'refuse';
  reason: string;
  result: string;
}

/** A review Bot's row for one change it reviewed in a wake (design
 *  docs/design/2026-12-08-bots-review.md §8): the change and its link, the revision, the
 *  Bot's view (the model's, said as such), how many findings, and whether its comments were
 *  published or only drafted (``reason``: why not published). */
export interface ReviewRow {
  kind: 'review';
  change: string;
  url: string;
  revision: number;
  view: string;
  findings: number;
  published: boolean;
  reason: string;
}

/** A wake's action row that is a review row, not an action verdict. */
export const isReviewRow = (a: WakeAction | ReviewRow): a is ReviewRow => (a as ReviewRow).kind === 'review';

/** A comment a review Bot published in the person's name (GET /bots/{id}/published-comments). */
export interface PublishedComment {
  change: string;
  url: string;
  revision: number;
  ref: string;
  at: string;
}

/** What the person should do about a reviewed change, computed by rule in the backend
 *  (core/bots/review_table.advice): never a model's opinion. */
export type ReviewAdvice = 'fix_after_merge' | 'wait' | 'dont_approve' | 'approve' | 'none';
/** A Bot comment's state now: fixed, open (the source says not fixed), kept (not written
 *  on the change) or unknown (no live state for it). */
export type FindingState = 'open' | 'fixed' | 'kept' | 'unknown';
/** What the person chose about a comment or kept item on the Work page (backend
 *  core/bots/review_table.CHOICES, recorded in the Bot's ledger): not followed up, a ToDo
 *  made or a chat started to follow it up, ignored, taken to the change by the person, or
 *  fixed / not fixed since it was merged, over what the Bot found. */
export type ReviewChoice = 'no_follow' | 'todo' | 'handed' | 'ignore' | 'sent' | 'fixed' | 'not_fixed';

/** The Bot's last look at the code for a problem merged unfixed (backend
 *  core/bots/review_after_merge): gone, still there, or it could not tell. */
export interface ReviewCheck {
  verdict: 'gone' | 'there' | 'unsure';
  /** when that was found, and when the code was last looked at */
  at: string;
  looked_at: string;
  why: string;
  /** the changes that may have fixed it; `revision`: the version of that change */
  by: Array<{ change: string; url: string | null; revision: number | null }>;
}

/** Something the Bot saw change on a change since its review; `seen`: when it saw it. */
export interface ReviewNews {
  what: 'merged' | 'cancelled' | 'approved' | 'revision' | 'fixed';
  at: string;
  seen: string;
  by: string[];
  revision: number | null;
  /** `fixed`: which problem */
  title?: string;
}

export interface ReviewFinding {
  severity: string | null;
  title: string;
  file: string;
  line: number | null;
  end_line: number | null;
  body: string;
  blocking: boolean;
  ref: string | null;
  /** the revision it was written on (a finding of an earlier revision may still be open) */
  revision: number | null;
  state: FindingState;
  /** what the Bot wrote: a blocking comment, its review-level summary, or another comment
   *  (absent from an older backend: the page falls back on `blocking`) */
  kind?: 'blocking' | 'summary' | 'comment';
  /** the replies under the comment, oldest first; null when they were not read */
  replies?: Array<{ author: string; text: string }> | null;
  /** its id for the person's choice (absent from an older backend: no choice offered) */
  item?: string;
  /** the newest choice recorded for it */
  choice?: ReviewChoice | null;
  /** where it is listed (core/bots/review_table, What a row is); null: nowhere */
  group: 'unfixed' | 'fixed' | 'for_you' | null;
  check?: ReviewCheck | null;
  /** who says it was fixed after the merge */
  fixed_since?: 'bot' | 'person' | null;
}

/** One change a review Bot reviewed lately (GET /bots/{id}/reviews), its latest review. */
export interface ReviewedChange {
  /** the change's ledger key (``<source>:<change>``) */
  key?: string;
  change: string;
  source: string;
  url: string;
  revision: number;
  created_at: string | null;
  reviewed_at: string;
  title: string;
  packages: string[];
  author: string;
  what: string;
  decisions: string[];
  direction: { fit: 'aligned' | 'concern' | 'conflict' | 'duplicate'; why: string } | null;
  summary: string;
  view: string | null;
  findings: ReviewFinding[];
  for_you: Array<{ severity: string; title: string; file: string; line: number; end_line: number; body: string;
    /** the Bot's confidence in it (0-10), when the backend sends it */
    confidence?: number | null; item?: string; choice?: ReviewChoice | null; group: 'for_you' | null }>;
  blocking_open: number;
  /** `unknown`: the review site says something the backend does not know, never `open` */
  status: 'open' | 'merged' | 'abandoned' | 'unknown';
  approved: boolean;
  approved_by?: string[];
  /** where the row is listed, and why one still in review is not offered for approval: the
   *  one classification every count is made of (core/bots/review_table, What a row is) */
  group: 'approve' | 'unfixed' | 'reviewing' | 'cancelled' | 'done';
  why: 'unknown' | 'newer' | 'wait' | 'dont_approve' | 'approved' | 'stale' | null;
  /** the review had nothing to say */
  silent: boolean;
  /** a version newer than the reviewed one is out */
  newer_revision?: number | null;
  /** its state was read long enough ago to say when */
  read_late?: boolean;
  /** oldest first */
  changes?: ReviewNews[];
  /** false: the state is what the records last saw (``live_error`` says why) */
  live: boolean;
  live_error: string;
  advice: ReviewAdvice;
  /** the stored state is older than a few polls, or was never read: never offered for approval */
  stale?: boolean;
  /** when the Bot runtime last read the change's state (null: never; absent: a final row) */
  live_at?: string | null;
  /** open, not approved, no newer version, advice approve and its state fresh: the only rows offered for approval */
  can_approve?: boolean;
}

export interface ReviewTable {
  days: number;
  rows: ReviewedChange[];
  counts: { reviewed: number; need_you: number; approve: number; done: number;
    reviewing?: number; cancelled?: number; unfixed?: number;
    blocking?: number; blocking_open?: number; for_you?: number; summaries?: number; silent?: number;
    fixed?: number; wakes?: number };
  /** the newest state read of a shown row (null: none was read yet) */
  read_at?: string | null;
  /** a refresh of the stored state runs now: the page reads again until it ends */
  refreshing?: boolean;
}

export interface WakeRecord {
  wake: string;
  at: string;
  trigger?: { kind: string; value: string };
  outcome: 'quiet' | 'done' | 'failed';
  reason?: string;
  /** a review Bot's wake also carries one review row per change it reviewed */
  actions?: Array<WakeAction | ReviewRow>;
  threads?: Array<{ thread: string; input: string; external: boolean }>;
  measures?: Record<string, number | null>;
}

/** One open loop (backend core/bots/loops.py): something the person promised, or a
 *  thread where they wait for an answer. ``since`` is when it opened (ISO). */
export interface OpenLoop {
  item: string;
  loop: 'promised' | 'waiting';
  thread: string;
  input: string;
  to: string;
  to_name: string;
  what: string;
  due: string;
  since: string;
  title: string;
}

/** The people (ids or names) and projects (Brain ids) the person wants to hear about. */
export interface WatchList {
  people: string[];
  projects: string[];
}

/** A shipped template a Bot can be added from (backend core/bots/drafts.list_templates). */
export interface BotTemplate {
  id: string;
  name: string;
  keeps: string;
  inputs: Array<{ kind: string; ready: boolean }>;
  measures: string[];
  added: boolean;
}

/** One comment a review kept for the person (a draft for them to publish; backend
 *  core/bots/review.kept_comments): where it goes and what it says. `file` '' is the
 *  review-level comment. */
export interface KeptComment {
  change: string; url: string | null; revision: number; at: string;
  file: string; line: number; end_line: number; blocking: boolean; body: string;
}

/** What a draft's enable form shows (backend core/bots/drafts.draft_view). */
export interface DraftView {
  draft: { made_by?: string; goal_said?: string; [k: string]: unknown } | null;
  problems: string[];
  definition: string;
  /** sha256 of the bot.yaml shown; Enable sends it back (a file changed since is refused) */
  definition_sha: string | null;
  inputs: string[];
  triggers: Array<{ kind: string; value: string }>;
  sop: { text: string; sha: string | null };
  /** a chat draft only: whether its goal_said is whole sentences of the message it names,
   *  one the person wrote in that chat (drafts.goal_check); null for a template's */
  goal_check?: { ok: boolean; reason: string | null } | null;
  /** a review Bot's method (bot.yaml `method`): its text as the skill holds it now and its
   *  sha, which Enable sends back (only the text shown is accepted); null for none */
  method?: { name: string; text: string; sha: string } | null;
  /** the packages or repositories a review Bot would review */
  review_scope?: string[];
  /** a review Bot's bar (bot.yaml `review`): enforced by SwarmAI, never looser than the default */
  review?: ReviewBar;
}

/** A code-review source, in a review Bot's settings and on the Add page (backend routers/bots.py
 *  ``GET /bots/review-sources``): whether it is set up on this machine and its last health
 *  report (``core.bots.inputs.health``; null when none was made yet). No secret, and no
 *  option but the crux row's ``own_changes`` (whether it also reads the person's own
 *  changes; absent on every other source). */
export interface ReviewSource {
  source: string;
  configured: boolean;
  health: { ok: boolean; fix: string; why: string; at: string } | null;
  own_changes?: boolean;
}

/** What ``PUT /bots/review-sources/crux`` saved (normalised by the backend). */
export interface CruxSetup { alias: string; host: string; own_changes: boolean; configured: true }

/** The last 7 days of the Bot's ledger (backend core/bots/report.py). */
export interface WeeklyReport {
  days: number;
  since: string;
  wakes: { quiet: number; done: number; failed: number };
  threads: number;
  actions: Record<string, { allow: number; hold: number; refuse: number }>;
  drafts: number;
  /** a review Bot's reviews (report.reviews): revisions reviewed to the end, comments
   *  published on them, drafts left on the change for the person to publish */
  reviews?: { reviewed: number; published: number; kept: number };
  messages: number;
  digests: number;
  measures: Record<string, { first: number; last: number; n: number }>;
  /** The weekly table, one row per measure (report.rows): the page shows it, never computes it. */
  rows: WeeklyRow[];
  /** The reports the Bot sent, newest first, at most 12 (report.history): each week's
   *  table as it was sent, never computed again. */
  history?: ReportSnapshot[];
}

/** One sent weekly report: its week, the window it covered and the rows it carried. */
export interface ReportSnapshot {
  week: string;
  since: string;
  until: string;
  rows: WeeklyRow[];
}

/** One measure's row: its baseline (the first wake's reading), the reading nearest a week
 *  before this one, this week's, and the change against the baseline (or last week when
 *  there is no baseline, ``compare``). ``trend`` is null when the direction is unknown. */
export interface WeeklyRow {
  measure: string;
  unit: 'share' | 'seconds' | 'count' | null;
  direction: 'up' | 'down' | null;
  baseline: number | null;
  last_week: number | null;
  this_week: number | null;
  compare: 'baseline' | 'last_week' | null;
  delta: number | null;
  trend: 'better' | 'worse' | 'same' | null;
}

/** A review Bot's bar (backend core/bots/definition.ReviewBar): a finding below
 *  `min_confidence` or outside `severities` is never a comment; `silent` writes nothing on a
 *  change where none passes; a new revision is reviewed `stable_after_s` after it stops changing. */
export interface ReviewBar {
  min_confidence: number;
  severities: string[];
  when_clean: 'summary' | 'silent';
  stable_after_s: number;
}

export interface BotDetail extends BotCard {
  /** a review Bot only (it names a method or reads code_review): the accepted method copy,
   *  whether its skill holds a newer one, and the packages or repositories it reviews */
  method?: { name: string; text: string | null; sha: string | null; newer: boolean;
    upstream_sha: string | null; why: string } | null;
  review_scope?: string[];
  /** a review Bot only: its review bar (bot.yaml `review`) */
  review?: ReviewBar;
  /** a wake of late reviewed a change (also once its review input was taken away) */
  reviewed?: boolean;
  definition: {
    inputs: string[];
    triggers: Array<{ kind: string; value: string }>;
    measures: string[];
    report: string;
    problems: string[];
  };
  /** the person's goal, or null: the Bot then works to ``goal_default`` (its keeps line) */
  goal: { said: string; source: string; at: string } | null;
  /** its default goal, the keeps line of its definition (design 2026-12-14 D1) */
  goal_default?: string;
  accepted: { sop_sha: string | null; at: string | null; inputs?: string[] };
  /** Inputs the page can add with one click: every kind whose source is connected and
   *  that a wake does not read (taken away earlier, or named in bot.yaml, never accepted). */
  offers?: string[];
  paused: boolean;
  /** The protected records changed outside the Bots page (backend core/bots/record_hashes.KINDS). */
  records_changed?: Array<'goal' | 'accepted' | 'state' | 'watch' | 'definition'>;
  /** The accepted SOP whole, only when the acceptance is one of those records. */
  accepted_sop?: string | null;
  /** bot.yaml whole, only when the definition is one of those records. */
  definition_text?: string | null;
  /** The SOP as it is on disk now, with the hash Accept sends back (a file changed since
   *  the page was read is refused). null: cannot be read. */
  current?: { sop: { text: string | null; sha: string | null };
    /** a review Bot's method as its skill holds it now; Accept sends its sha */
    method?: { name: string; text: string | null; sha: string | null; why?: string } | null };
  watch?: WatchList;
  summary: {
    failure_streak: number;
    /** what the Bot keeps track of; an open loop has ``loop`` (promised / waiting) */
    open_items: Array<{ item: string; thread: string; what: string; due: string; loop?: string }>;
    open_escalations: Array<{ escalation: string; asks: string; summary: string; at: string;
      /** the SOP proposal it asks about: shown as that proposal's one row */
      proposal?: string | null }>;
  };
  /** The SOP proposals still waiting (not accepted, not declined). */
  proposals: Array<{ id: string; kind: string; at: string; text: string; sha: string }>;
  /** What the person promised and what they wait for, oldest first. */
  open_loops: { promised: OpenLoop[]; waiting: OpenLoop[] };
}

/** A page of a Bot's wakes, newest first. */
export interface WakePage { wakes: WakeRecord[]; more: boolean }

/** A Bot's weekly report and, by measure, its readings as its line is drawn, oldest first. */
export interface BotReport { report: WeeklyReport | null; lines: Record<string, number[]> }

const enc = encodeURIComponent;

export const botsService = {
  async roster(): Promise<Roster> {
    const d = (await api.get<Partial<Roster>>('/bots/roster')).data;
    const rows = Array.isArray(d?.bots) ? d.bots : [];
    return { bots: rows.map((r) => ({ ...r, waits: r.waits ?? {}, fresh: r.fresh ?? 0 })),
      channels_readable: d?.channels_readable !== false };
  },
  /** What the Bots nav card counts: each Bot's attention_count and whether it is a draft
   *  (GET /bots/attention-count). */
  async attentionCounts(): Promise<Pick<BotCard, 'id' | 'attention_count' | 'draft'>[]> {
    const data = (await api.get('/bots/attention-count', { background: true })).data;
    return Array.isArray(data?.bots) ? data.bots : [];
  },
  async detail(id: string): Promise<BotDetail> {
    return (await api.get<BotDetail>(`/bots/${enc(id)}`)).data;
  },
  /** The wakes before the wake `before`; without one, the newest. */
  async wakes(id: string, before?: string): Promise<WakePage> {
    const d = (await api.get<Partial<WakePage>>(`/bots/${enc(id)}/wakes`, { params: before ? { before } : {} })).data;
    return { wakes: Array.isArray(d?.wakes) ? d.wakes : [], more: d?.more === true };
  },
  async report(id: string): Promise<BotReport> {
    const d = (await api.get<Partial<BotReport>>(`/bots/${enc(id)}/report`)).data;
    return { report: d?.report ?? null, lines: d?.lines ?? {} };
  },
  async setPaused(id: string, paused: boolean): Promise<BotCard> {
    return (await api.post<BotCard>(`/bots/${enc(id)}/${paused ? 'pause' : 'resume'}`, null)).data;
  },
  async setGoal(id: string, said: string): Promise<void> {
    await api.put(`/bots/${enc(id)}/goal`, { said });
  },
  async setWatch(id: string, watch: WatchList): Promise<void> {
    await api.put(`/bots/${enc(id)}/watch`, watch);
  },
  /** Accept what the page showed: the SOP by the hash of ``current`` (``sop_sha``), or a
   *  proposed SOP by the hash of its text. The backend refuses (409) when it is not what was
   *  shown. */
  async accept(id: string, shown: { sop_sha?: string;
    proposal?: { id: string; sha: string }; method_sha?: string }): Promise<void> {
    // a review Bot's method is accepted only as the text shown (its sha); without one the
    // copy accepted before stays
    const method = shown.method_sha ? { method_sha: shown.method_sha } : {};
    await api.post(`/bots/${enc(id)}/accept`, shown.proposal
      ? { proposal_id: shown.proposal.id, proposal_sha: shown.proposal.sha, ...method }
      : { sop_sha: shown.sop_sha, ...method });
  },
  /** The person declines an SOP the Bot proposed: SOP.md stays, its escalation closes. */
  async declineProposal(id: string, proposal: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/proposals/${enc(proposal)}/decline`, null);
  },
  /** Add an input the page offers (any kind whose source is connected, also one taken
   *  away before): the SOP stays as it was accepted. */
  async addInput(id: string, kind: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/inputs/${enc(kind)}`, null);
  },
  /** The templates a Bot can be added from. */
  async templates(): Promise<BotTemplate[]> {
    return (await api.get<BotTemplate[]>('/bots/templates')).data;
  },
  /** Add a Bot from a template: a draft, nothing runs until it is enabled. */
  async addFromTemplate(templateId: string): Promise<string> {
    return (await api.post<{ id: string }>(`/bots/templates/${enc(templateId)}`, null)).data.id;
  },
  /** Everything a draft's enable form shows. */
  async draft(id: string): Promise<DraftView> {
    return (await api.get<DraftView>(`/bots/${enc(id)}/draft`)).data;
  },
  /** Enable a draft with the goal and the hashes the form showed.
   *  goal_from 'chat': the goal is the chat draft's goal_said, checked again against its
   *  message; 'typed': the words the person typed in the form. */
  async enable(id: string, body: {
    goal: string; sop_sha: string; goal_from: 'chat' | 'typed';
    definition_sha: string;
    /** a review Bot: the sha of the method text the form showed (required by the backend) */
    method_sha?: string;
  }): Promise<void> {
    await api.post(`/bots/${enc(id)}/enable`, body);
  },
  /** The person keeps a changed Bot's records as they are: it wakes again. */
  async confirmRecords(id: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/records/confirm`, null);
  },
  /** Take an input away from a Bot (its triggers go with it; never its last input). */
  async removeInput(id: string, kind: string): Promise<void> {
    await api.delete(`/bots/${enc(id)}/inputs/${enc(kind)}`);
  },
  /** The code-review sources and their state (BotReviewSources). */
  async reviewSources(): Promise<ReviewSource[]> {
    return (await api.get<ReviewSource[]>('/bots/review-sources')).data;
  },
  /** The person sets the internal review system's alias and host, and whether their own
   *  changes are reviewed too: saved only after one read of their review queue with them
   *  works, their own queue too when *ownChanges* (422 with the reason otherwise). */
  async setCrux(alias: string, host: string, ownChanges: boolean): Promise<CruxSetup> {
    return (await api.put<CruxSetup>('/bots/review-sources/crux',
      { alias, host, own_changes: ownChanges })).data;
  },
  /** The person answered (or dismissed) what the Bot asked. */
  async closeEscalation(id: string, escalation: string, why: 'answered' | 'dismissed' = 'answered'): Promise<void> {
    await api.post(`/bots/${enc(id)}/escalations/${enc(escalation)}/close`, { why });
  },
  /** The person closed something the Bot keeps track of that is not an open loop. */
  /** The comments the Bot's reviews kept for the person, the last 30 days, newest first. */
  async keptComments(id: string): Promise<KeptComment[]> {
    return (await api.get<{ comments: KeptComment[] }>(`/bots/${enc(id)}/kept-comments`)).data.comments;
  },
  async closeTracked(id: string, item: string, why: 'done' | 'not needed' = 'done'): Promise<void> {
    await api.post(`/bots/${enc(id)}/tracked/${enc(item)}/close`, { why });
  },
  /** The person closed an open loop (done, or not needed any more). */
  async closeLoop(id: string, item: string, why: 'done' | 'not needed' = 'done'): Promise<void> {
    await api.post(`/bots/${enc(id)}/loops/${enc(item)}/close`, { why });
  },
  /** A review Bot's changes of the last *days* days with their state as the Bot runtime
   *  keeps it (never read from the review source on this call; the person's own read: it
   *  sends the caller key, services/callerKey.ts). */
  async reviews(id: string, days = 7): Promise<ReviewTable> {
    const data = (await api.get<ReviewTable>(`/bots/${enc(id)}/reviews`,
      { params: { days }, callerKeyOnRead: true })).data;
    return {
      days: data?.days ?? days,
      rows: Array.isArray(data?.rows) ? data.rows : [],
      counts: data?.counts ?? { reviewed: 0, need_you: 0, approve: 0, done: 0 },
      read_at: data?.read_at ?? null,
      refreshing: data?.refreshing === true,
    };
  },
  /** The person asks for the reviewed changes' state now: the runtime reads it in the
   *  background and this returns at once. */
  async refreshReviews(id: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/reviews/refresh`, null);
  },
  /** The person's choice about one comment or kept item of the Work page (recorded in the
   *  Bot's ledger); `todo`: the ToDo made to follow it up. */
  async reviewChoice(id: string, item: string, choice: ReviewChoice, todo?: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/reviews/choice`, todo ? { item, choice, todo } : { item, choice });
  },
  /** The comments a review Bot published in the person's name, newest first, last 30 days. */
  async publishedComments(id: string): Promise<PublishedComment[]> {
    const data = (await api.get<{ comments?: PublishedComment[] }>(`/bots/${enc(id)}/published-comments`)).data;
    return Array.isArray(data?.comments) ? data.comments : [];
  },
};
