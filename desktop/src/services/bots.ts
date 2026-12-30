/**
 * Bots API client (backend routers/bots.py; design docs/design/2026-11-27-bots.md).
 *
 * Reads: the Bot list (each card's status with its reason code and what waits for the person), one Bot's page (definition,
 * goal, acceptance, the SOP as it is now with its hash, status, what is open in its ledger,
 * open loops and its watch list), its wakes by page, its weekly report, and a review Bot's
 * changes (the person's own read, sent with the caller key).
 * Changes (goal, the watch list, whether a review Bot publishes its comments, accept with the hash shown, declining a proposed SOP,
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
  /** the Bot plugin that draws it (backend bot_plugins); '' for the page every Bot has */
  plugin?: string;
}

/** One row of the Bots page (GET /bots/roster, backend core/bots/roster.py): a Bot of the
 *  person's (``kind: bot``, with its card) or one that comes with its sources
 *  (``kind: channel``: GitHub Community, External Signals), which has no definition. */
export interface RosterRow extends Pick<BotCard, 'id' | 'status' | 'status_reason' | 'status_code' | 'status_params'
  | 'attention_count' | 'last_wake_at' | 'draft' | 'plugin'> {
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

/** What the own work of a Bot plugin left in a wake: `kind` says whose it is
 *  (components/bots/botPlugin, `runs`). An action has none. */
export interface WorkRow { kind: string }

/** A review Bot's row for one change it reviewed in a wake (design
 *  docs/design/2026-12-08-bots-review.md §8): the change and its link, the revision, the
 *  Bot's view (the model's, said as such), how many findings, and whether its comments were
 *  published or only drafted (``reason``: why not published). */
export interface ReviewRow extends WorkRow {
  kind: 'review';
  change: string;
  url: string;
  revision: number;
  view: string;
  findings: number;
  published: boolean;
  /** a publish was tried and nobody can say whether the comments went out */
  unclear?: boolean;
  reason: string;
}

/** What the person chose about a problem merged unfixed (backend core/bots/review_table
 *  CHOICES, recorded in the Bot's ledger): not followed up, handed to a chat, or fixed / not
 *  fixed since, over what the Bot found. */
export type ReviewChoice = 'no_follow' | 'handed' | 'fixed' | 'not_fixed';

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

/** A comment in the person's name on a change (backend core/bots/review_table, A finding). */
export interface ReviewFinding {
  title: string;
  file: string;
  line: number | null;
  end_line: number | null;
  body: string;
  ref: string | null;
  /** the version it was written on */
  revision: number | null;
  /** written by the Bot, or by the person by hand */
  by: 'bot' | 'you';
  /** it has to be fixed (a blocking comment) */
  problem: boolean;
  /** fixed or not by the review site; kept: not on the change; unknown: not read */
  state: 'open' | 'fixed' | 'kept' | 'unknown';
  /** whether the author can see it */
  seen: 'sent' | 'draft' | 'unknown';
  /** how far a problem is fixed; null for a comment that is none */
  fix: 'open' | 'unsure' | 'left' | 'fixed' | null;
  /** the replies under it, oldest first; null when they were not read */
  replies: Array<{ author: string; text: string }> | null;
  /** its id for the person's choice; null: there is none to make */
  item: string | null;
  choice: ReviewChoice | string | null;
  check: ReviewCheck | null;
  /** who says it was fixed after the merge */
  fixed_since: 'bot' | 'person' | null;
}

/** One change of the last days on a review Bot's page (GET /bots/{id}/reviews): reviewed by
 *  the Bot, or in the person's review queue only (`unread`). What each value means is
 *  core/bots/review_table's "What a row is". */
export interface ReviewedChange {
  key: string;
  change: string;
  source: string;
  url: string;
  title: string;
  author: string;
  /** the person's own change */
  own: boolean;
  /** the person's name on the review site */
  you?: string;
  /** the version the Bot reviewed last, and the current one (0: not known) */
  revision: number | null;
  newest: number;
  reviewed_at: string | null;
  updated_at: string | null;
  what: string;
  summary: string;
  direction: { fit: 'aligned' | 'concern' | 'conflict' | 'duplicate'; why: string } | null;
  /** why the Bot never reviewed it; null when it did, any version */
  unread: { code: UnreviewedCode; why: string } | null;
  /** it would wait for the person had the Bot reviewed its current version: why it did not yet;
   *  `final`: and never will. In no number */
  held: { code: UnreviewedCode; why: string; final: boolean } | null;
  findings: ReviewFinding[];
  comments: { count: number; seen: ReviewFinding['seen'] | null; drafts: number; problems: number; open: number; fix: ReviewFinding['fix']; unread: boolean };
  status: 'open' | 'merged' | 'abandoned' | 'unknown';
  cr: { code: 'merged' | 'cancelled' | 'unknown' | 'unread' | 'unchecked' | 'failed' | 'fault' | 'approved' | 'running' | 'check_unknown' | 'waiting'; check: string; kind: string };
  /** who approved the current version; null: not known */
  approved_by: string[] | null;
  approved_you: { revision: number | null; older: boolean } | null;
  /** the Bot reviewed its current version and it is the person's to approve, and what is advised */
  waits: boolean;
  advice: 'wait_fix' | 'dont_approve' | 'check_failed' | 'look' | 'look_fault' | 'look_checks' | 'look_version' | 'look_comments' | 'approve' | null;
  live_at: string | null;
  /** its state was read long enough ago to say when */
  read_late: boolean;
}

/** Why the Bot did not review a change's current version (backend core/bots/review_table `_why`). */
export type UnreviewedCode = 'too_large' | 'failed' | 'retry' | 'before' | 'closed' | 'scope' | 'new' | 'next' | 'unknown' | StopCode;
/** What stops the Bot itself, which the person puts right. */
export type StopCode = 'paused' | 'confirm' | 'sign_in' | 'offline' | 'no_model' | 'failed_to_load' | 'not_started';

export interface ReviewTable {
  days: number;
  rows: ReviewedChange[];
  /** when the review site was last read (null: never) */
  read_at?: string | null;
  /** the review site whose list could not be read last time: changes may be missing */
  unread_queue?: string | null;
  /** a refresh of the stored state runs now: the page reads again until it ends */
  refreshing?: boolean;
}

export interface WakeRecord {
  wake: string;
  at: string;
  trigger?: { kind: string; value: string };
  outcome: 'quiet' | 'done' | 'failed';
  reason?: string;
  /** what it decided, and a row for each thing a plugin's own work did (a change reviewed) */
  actions?: Array<WakeAction | WorkRow>;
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
  wakes: { quiet: number; done: number; failed: number };
  drafts: number;
  /** a review Bot's reviews (report.reviews): revisions reviewed to the end, comments
   *  published on them, drafts left on the change for the person to publish */
  reviews?: { reviewed: number; published: number; kept: number };
  messages: number;
  digests: number;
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

/** A review Bot's bar (backend bot_plugins/review/definition.ReviewBar): a finding below
 *  `min_confidence` or outside `severities` is never a comment; `silent` writes nothing on a
 *  change where none passes; a new revision is reviewed `stable_after_s` after it was made. */
export interface ReviewBar {
  min_confidence: number;
  severities: string[];
  when_clean: 'summary' | 'silent';
  stable_after_s: number;
  /** the review sources (`crux`, `github`) of which it is to review every change in the
   *  person's queue, whatever its packages; none: only changes touching a package in its scope */
  every_change_from?: string[];
}

export interface BotDetail extends BotCard {
  /** a review Bot only (it names a method or reads code_review): the accepted method copy,
   *  whether its skill holds a newer one, and the packages or repositories it reviews */
  method?: { name: string; text: string | null; sha: string | null; newer: boolean; why: string } | null;
  review_scope?: string[];
  /** a review Bot only: its review bar (bot.yaml `review`) */
  review?: ReviewBar;
  /** of the sources `review.every_change_from` names, those that count, each with when the
   *  person confirmed it: only changes made after that moment are reviewed */
  every_change?: Record<string, string>;
  /** an enabled Bot that reads code reviews only: the person's choice, its comments published
   *  once a review is done (true) or left as drafts for them */
  publish?: boolean;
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
  /** the inputs it is there for: the person cannot take them away */
  kept_inputs?: string[];
  paused: boolean;
  /** The protected records changed outside the Bots page (backend core/bots/record_hashes.KINDS). */
  records_changed?: Array<'goal' | 'accepted' | 'state' | 'watch' | 'publish' | 'definition'>;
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
  async setPublish(id: string, publish: boolean): Promise<void> {
    await api.put(`/bots/${enc(id)}/publish`, { publish });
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
  /** The person answered what the Bot asked. */
  async closeEscalation(id: string, escalation: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/escalations/${enc(escalation)}/close`, { why: 'answered' });
  },
  /** The person closed something the Bot keeps track of that is not an open loop. */
  async closeTracked(id: string, item: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/tracked/${enc(item)}/close`, { why: 'done' });
  },
  /** The person closed an open loop. */
  async closeLoop(id: string, item: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/loops/${enc(item)}/close`, { why: 'done' });
  },
  /** A review Bot's changes of the last 7 days, reviewed or waiting, as the Bot runtime
   *  keeps it (never read from the review source on this call; the person's own read: it
   *  sends the caller key, services/callerKey.ts). */
  async reviews(id: string): Promise<ReviewTable> {
    const data = (await api.get<ReviewTable>(`/bots/${enc(id)}/reviews`,
      { params: { days: 7 }, callerKeyOnRead: true })).data;
    return {
      days: data?.days ?? 7,
      rows: Array.isArray(data?.rows) ? data.rows : [],
      read_at: data?.read_at ?? null,
      unread_queue: data?.unread_queue ?? null,
      refreshing: data?.refreshing === true,
    };
  },
  /** The person asks for the reviewed changes' state now: the runtime reads it in the
   *  background and this returns at once. */
  async refreshReviews(id: string): Promise<void> {
    await api.post(`/bots/${enc(id)}/reviews/refresh`, null);
  },
  /** The person opened the page or came back to it: read again when the last read is older than
   *  a minute. Whether a read runs now. */
  async lookAtReviews(id: string): Promise<boolean> {
    const { data } = await api.post<{ refreshing: boolean }>(`/bots/${enc(id)}/reviews/refresh`, null, { params: { look: true } });
    return data.refreshing;
  },
  /** The person's choice about one problem (recorded in the Bot's ledger). */
  async reviewChoice(id: string, item: string, choice: ReviewChoice): Promise<void> {
    await api.post(`/bots/${enc(id)}/reviews/choice`, { item, choice });
  },
};
