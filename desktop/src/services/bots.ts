/**
 * Bots API client (backend routers/bots.py; design docs/design/2026-11-27-bots.md).
 *
 * Reads: the Bot list (each card's status with its reason code, whether its home is being
 * checked, what waits for the person and its headline measure), one Bot's page (definition, goal, policy, acceptance, the SOP and scripts
 * as they are now with their hashes, status, its ledger summary, open loops, its watch
 * list, its weekly report, and the reply classes it may send itself with their evidence
 * and its automatic replies), a review Bot's published comments and its reviewed changes
 * (the person's own read, sent with the caller key), and every Brain's
 * visibility mark. Changes (policy, goal,
 * the watch list, accept with the hashes shown, declining a proposed SOP, adding or
 * removing an input, closing what the Bot asked, an open loop or something it keeps track of,
 * approving or demoting a reply class, pause/resume, a Brain's visibility) are the person's:
 * the backend checks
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
 *  ``changed``: its policy, goal or acceptance holds what the Bots page did not write
 *  (backend core/bots/record_hashes); it does not wake until the person confirms.
 *  ``cant_run``: its home cannot run it only for now (the machine is off or does not
 *  answer: status code ``home_unavailable``); it does not wake until the machine can. */
export type BotState = 'not_started' | 'paused' | 'connecting' | 'online' | 'working' | 'offline'
  | 'changed' | 'cant_run';
export type Visibility = 'internal-ok' | 'owner-only';
/** Whether SwarmAI shows in the repositories a Brain binds (backend core/bots/store brain_harness). */
export type Harness = 'shown' | 'hidden';

/** Where a Bot runs (backend core/bots/runtime.HomeCheck.to_dict): its declared home, the
 *  place it runs when that home can run it, and every need it cannot meet, in words. */
export interface BotHome {
  home: string;
  accepted: boolean;
  runs_at: string | null;
  runs_at_label: string | null;
  unmet: string[];
  reasons: string[];
  checked_at: number | null;
}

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
  /** a check of its home is running: ``home`` is the last known one meanwhile */
  home_checking?: boolean;
  runtime: string;
  last_wake_at: string | null;
  open_escalations: number;
  /** null while a machine home has not been checked yet */
  home?: BotHome | null;
  /** step -> the places it may be sent to (runtime.delegate) */
  delegate?: Record<string, string[]>;
  /** made from a template or in chat and not enabled yet (backend core/bots/drafts) */
  draft?: boolean;
  /** how many things wait for the person (backend core/bots/cards): null when a fact it
   *  needs could not be read (never a partial count) */
  attention_count?: number | null;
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

/** Whether this machine runs measure scripts in the product's sandbox, or why not
 *  (backend core/bots/executor.measure_sandbox). */
export interface MeasureSandbox { sandboxed: boolean; why: string }

/** Where one group's research of a wake ran: here, a delegated place, or back here
 *  because no place took it (``fell_back``, with each place tried). */
export interface ResearchAt {
  group: number;
  ran_at: string | null;
  location?: string | null;
  dispatch_id?: string;
  fell_back?: boolean;
  why?: string;
  tried?: Array<{ place: string; why: string }>;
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
 *  made to follow it up, ignored, or taken to the change by the person. */
export type ReviewChoice = 'no_follow' | 'todo' | 'ignore' | 'sent';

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
    confidence?: number | null; item?: string; choice?: ReviewChoice | null }>;
  blocking_open: number;
  status: 'open' | 'merged' | 'abandoned';
  approved: boolean;
  /** false: the state is what the records last saw (``live_error`` says why) */
  live: boolean;
  live_error: string;
  advice: ReviewAdvice;
  /** the stored state is older than a few polls, or was never read: never offered for approval */
  stale?: boolean;
  /** when the Bot runtime last read the change's state (null: never; absent: a final row) */
  live_at?: string | null;
  /** open, not approved, advice approve and its state fresh: the only rows offered for approval */
  can_approve?: boolean;
}

export interface ReviewTable {
  days: number;
  rows: ReviewedChange[];
  counts: { reviewed: number; need_you: number; approve: number; done: number;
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
  /** where the wake ran: "local", or the machine its Host pulled it from */
  ran_at?: string;
  research_at?: ResearchAt[];
}

export interface BotPolicy {
  read: { brains: 'all' | string[]; personal: string[] };
  act: Record<string, 'auto' | 'person'>;
  escalate: string[];
  /** The reply classes the person approved (changed only by approve / demote). */
  auto_classes?: Array<{ source: string; counterpart: string; kind: 'dm' | 'thread'; public: boolean;
    external: boolean; audience: string; ask_kinds?: string[] }>;
  auto_evidence?: number;
}

/** One reply class (backend core/bots/ladder.py class_views): who a reply goes to, DM or
 *  thread, public or not, outside the organisation or not, which recipients; how many of its latest Bot drafts the person sent unedited (of
 *  ``needed``); whether the Bot sends it itself; its open proposal, if any. */
export interface ReplyClass {
  id: string;
  source: string;
  counterpart: string;
  kind: 'dm' | 'thread';
  public: boolean;
  /** the counterpart is outside the organisation */
  external: boolean;
  /** who a reply reaches: a fingerprint of the target's recipients */
  audience: string;
  who: string;
  automatic: boolean;
  ask_kinds: string[];
  unedited: number;
  needed: number;
  drafts: number;
  proposal: string | null;
  /** ``why_code``: the reason as a code the page translates (null: say ``why``) */
  last_change: { change: 'approved' | 'demoted'; why: string; why_code?: string | null; at: string; by: string } | null;
}

/** A reply the Bot sent itself (backend core/bots/ladder.py auto_sends), newest first. */
export interface AutoSend {
  at: string;
  thread: string;
  class: string;
  send: string;
  draft: string | null;
  who: string;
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
  /** Where its proposed policy allows more than the strictest. */
  loosened: string[];
}

/** One comment a review kept for the person (its policy keeps drafting theirs; backend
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
  scripts: Array<{ measure: string; code: string; sha: string | null }>;
  proposed_policy: BotPolicy | null;
  strictest: BotPolicy;
  loosened: string[];
  /** a chat draft only: whether its goal_said is whole sentences of the message it names,
   *  one the person wrote in that chat (drafts.goal_check); null for a template's */
  goal_check?: { ok: boolean; reason: string | null } | null;
  /** whether the measure scripts run sandboxed here (null: not known) */
  measure_sandbox?: MeasureSandbox | null;
  /** a review Bot's method (bot.yaml `method`): its text as the skill holds it now and its
   *  sha, which Enable sends back (only the text shown is accepted); null for none */
  method?: { name: string; text: string; sha: string } | null;
  /** the packages or repositories a review Bot would review (its policy's Brains bind them) */
  review_scope?: string[];
  /** a review Bot's bar (bot.yaml `review`): enforced by SwarmAI, never looser than the default */
  review?: ReviewBar;
  /** every Brain's mark (no mark: owner-only); the form lists the owner-only ones the
   *  policy being edited reads, to let the Bot use them for people inside the organisation */
  brain_visibility?: Record<string, Visibility>;
}

/** The Inputs view (backend core/bots/input_sources.input_map): per input kind the Bots
 *  that accepted it; per Inbox source the kinds it serves and the Bots using it. A
 *  source's own state comes from the Inbox's /inbox/sources, not from here. */
export interface BotInputs {
  kinds: Record<string, string[]>;
  sources: Array<{ id: string; serves: string[]; bots: string[] }>;
}

/** A code-review source on the Sources view (backend routers/bots.py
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
  policy: BotPolicy | null;
  accepted: { sop_sha: string | null; at: string | null; scripts: Record<string, string>; inputs?: string[] };
  /** Inputs the page can add with one click: every kind whose source is connected and
   *  that a wake does not read (taken away earlier, or named in bot.yaml, never accepted). */
  offers?: string[];
  paused: boolean;
  /** The protected records changed outside the Bots page (backend core/bots/record_hashes.KINDS). */
  records_changed?: Array<'policy' | 'goal' | 'accepted' | 'state' | 'watch' | 'definition' | 'visibility'>;
  /** The accepted SOP whole, only when the acceptance is one of those records. */
  accepted_sop?: string | null;
  /** bot.yaml whole, only when the definition is one of those records. */
  definition_text?: string | null;
  /** whether the measure scripts run sandboxed here (null: not known) */
  measure_sandbox?: MeasureSandbox | null;
  /** The SOP and measure scripts as they are on disk now, with the hashes Accept sends
   *  back (a file changed since the page was read is refused). null: cannot be read. */
  current?: { sop: { text: string | null; sha: string | null };
    scripts: Array<{ measure: string; code: string | null; sha: string | null }>;
    /** a review Bot's method as its skill holds it now; Accept sends its sha */
    method?: { name: string; text: string | null; sha: string | null; why?: string } | null };
  watch?: WatchList;
  report?: WeeklyReport | null;
  summary: {
    last_wakes: WakeRecord[];
    measures: Record<string, Array<{ at: string; value: number }>>;
    last_measures: Record<string, number | null>;
    failure_streak: number;
    /** what the Bot keeps track of; an open loop has ``loop`` (promised / waiting) */
    open_items: Array<{ item: string; thread: string; what: string; due: string; loop?: string }>;
    open_escalations: Array<{ escalation: string; asks: string; summary: string; at: string;
      /** set on a reply-class proposal: approve it on this page */
      auto_class?: { id: string; who: string };
      /** the SOP proposal it asks about: shown as that proposal's one row */
      proposal?: string | null }>;
  };
  /** The SOP proposals still waiting (not accepted, not declined). */
  proposals: Array<{ id: string; kind: string; at: string; text: string; sha: string }>;
  /** What the person promised and what they wait for, oldest first. */
  open_loops: { promised: OpenLoop[]; waiting: OpenLoop[] };
  /** The permission ladder: classes, the Bot's automatic replies, N. */
  reply_classes?: ReplyClass[];
  auto_sends?: AutoSend[];
  auto_evidence?: number | null;
}

export type DemoteWhy = 'recalled' | 'edited' | 'not wanted';

const enc = encodeURIComponent;

export const botsService = {
  async list(): Promise<BotCard[]> {
    const data = (await api.get('/bots')).data;
    return Array.isArray(data) ? (data as BotCard[]) : [];
  },
  async detail(id: string): Promise<BotDetail> {
    return (await api.get<BotDetail>(`/bots/${enc(id)}`)).data;
  },
  async setPaused(id: string, paused: boolean): Promise<BotCard> {
    return (await api.post<BotCard>(`/bots/${enc(id)}/${paused ? 'pause' : 'resume'}`, null)).data;
  },
  async setGoal(id: string, said: string): Promise<void> {
    await api.put(`/bots/${enc(id)}/goal`, { said });
  },
  async setPolicy(id: string, policy: unknown): Promise<void> {
    await api.put(`/bots/${enc(id)}/policy`, { policy });
  },
  async setWatch(id: string, watch: WatchList): Promise<void> {
    await api.put(`/bots/${enc(id)}/watch`, watch);
  },
  /** Accept what the page showed: the SOP and measure scripts by the hashes of
   *  ``current`` (``sop_sha``, ``scripts``), or a proposed SOP by the hash of its text (with
   *  the scripts' hashes). The backend refuses (409) when a file is not what was shown. */
  async accept(id: string, shown: { sop_sha?: string; scripts: Record<string, string>;
    proposal?: { id: string; sha: string }; method_sha?: string }): Promise<void> {
    // a review Bot's method is accepted only as the text shown (its sha); without one the
    // copy accepted before stays
    const method = shown.method_sha ? { method_sha: shown.method_sha } : {};
    await api.post(`/bots/${enc(id)}/accept`, shown.proposal
      ? { proposal_id: shown.proposal.id, proposal_sha: shown.proposal.sha, scripts: shown.scripts, ...method }
      : { sop_sha: shown.sop_sha, scripts: shown.scripts, ...method });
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
  /** Enable a draft with the policy, goal and the SOP / script hashes the form showed. */
  /** goal_from 'chat': the goal is the chat draft's goal_said, checked again against its
   *  message; 'typed': the words the person typed in the form. */
  async enable(id: string, body: {
    policy: unknown; goal: string; sop_sha: string; scripts: Record<string, string>; goal_from: 'chat' | 'typed';
    definition_sha: string;
    /** a review Bot: the sha of the method text the form showed (required by the backend) */
    method_sha?: string;
    /** Brains the policy reads that the person ticked: marked internal-ok before it enables */
    brain_visibility?: Record<string, 'internal-ok'>;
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
  /** Which Inbox source serves which input kind, and the Bots that accepted each. */
  async inputs(): Promise<BotInputs> {
    return (await api.get<BotInputs>('/bots/inputs')).data;
  },
  /** The code-review sources and their state (the Sources view's "Code review" group). */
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
  /** The person approves a reply-class proposal: the Bot sends that class itself from now on. */
  async approveClass(id: string, escalation: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/reply-classes/approve`, { escalation });
  },
  /** The class stops being sent automatically, at once (a recalled or edited reply, or not wanted). */
  async demoteClass(id: string, classId: string, why: DemoteWhy, send?: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/reply-classes/${enc(classId)}/demote`,
      send ? { why, send } : { why });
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
  async brainVisibility(): Promise<Record<string, Visibility>> {
    const data = (await api.get<{ brains?: Record<string, Visibility> }>('/bots/brain-visibility')).data;
    return data?.brains ?? {};
  },
  async setBrainVisibility(brain: string, visibility: Visibility): Promise<void> {
    await api.put(`/bots/brain-visibility/${enc(brain)}`, { visibility });
  },
  /** The person only: an agent's call is refused (403). */
  async setBrainHarness(brain: string, harness: Harness): Promise<void> {
    await api.put(`/bots/brain-harness/${enc(brain)}`, { harness });
  },
};
