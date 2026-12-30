/**
 * api — what a Bot that reviews code changes reads and writes (backend/bot_plugins/review), beside
 * what every Bot does (services/bots): its fields of a Bot's page, of a draft and of the weekly report,
 * the reviewed changes, the review sources, and whether it publishes its comments.
 * Every change is the person's: the backend checks the caller key (services/callerKey), which the
 * read of the reviewed changes sends too, since it was read with the person's own logins.
 *
 * Types mirror the backend's JSON in snake_case.
 *
 * @exports reviewService, type ReviewBot, type ReviewDraft, type ReviewReport, type ReviewRow, type ReviewTable, type ReviewedChange, …
 */
import api from '../../services/api';
import type { BotDetail, DraftView, WeeklyReport, WorkRow } from '../../services/bots';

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

/** What the person chose about a problem merged unfixed (backend bot_plugins/review/review_table
 *  CHOICES, recorded in the Bot's ledger): not followed up, handed to a chat, or fixed / not
 *  fixed since, over what the Bot found. */
export type ReviewChoice = 'no_follow' | 'handed' | 'fixed' | 'not_fixed';

/** The Bot's last look at the code for a problem merged unfixed (backend
 *  bot_plugins/review/review_after_merge): gone, still there, or it could not tell. */
export interface ReviewCheck {
  verdict: 'gone' | 'there' | 'unsure';
  /** when that was found, and when the code was last looked at */
  at: string;
  looked_at: string;
  why: string;
  /** the changes that may have fixed it; `revision`: the version of that change */
  by: Array<{ change: string; url: string | null; revision: number | null }>;
}

/** A comment in the person's name on a change (backend bot_plugins/review/review_table, A finding). */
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
 *  bot_plugins/review/review_table's "What a row is". */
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

/** Why the Bot did not review a change's current version (backend bot_plugins/review/review_table `_why`). */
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

/** A method as its skill holds it now: what Accept would accept. */
type Method = { name: string; text: string | null; sha: string | null; why?: string } | null;
/** A Bot as its page is read: each field is left out for a Bot that reviews nothing. */
export type ReviewBot = BotDetail & {
  /** it names a method or reads code_review: the accepted method copy,
   *  whether its skill holds a newer one, and the packages or repositories it reviews */
  method?: { name: string; text: string | null; sha: string | null; newer: boolean; why: string } | null;
  review_scope?: string[];
  /** its review bar (bot.yaml `review`) */
  review?: ReviewBar;
  /** of the sources `review.every_change_from` names, those that count, each with when the
   *  person confirmed it: only changes made after that moment are reviewed */
  every_change?: Record<string, string>;
  /** an enabled Bot that reads code reviews only: the person's choice, its comments published
   *  once a review is done (true) or left as drafts for them */
  publish?: boolean;
  /** a wake of late reviewed a change (also once its review input was taken away) */
  reviewed?: boolean;
  /** Accept sends the sha of its method */
  current?: { method?: Method };
};
export type ReviewDraft = DraftView & {
  /** a review Bot's method (bot.yaml `method`): its text as the skill holds it now and its
   *  sha, which Enable sends back (only the text shown is accepted); null for none */
  method?: { name: string; text: string; sha: string } | null;
  /** the packages or repositories a review Bot would review */
  review_scope?: string[];
  /** a review Bot's bar (bot.yaml `review`): enforced by SwarmAI, never looser than the default */
  review?: ReviewBar;
};
export type ReviewReport = WeeklyReport & {
  /** its reviews (report.reviews): revisions reviewed to the end, comments
   *  published on them, drafts left on the change for the person to publish */
  reviews?: { reviewed: number; published: number; kept: number };
};

const enc = encodeURIComponent;

export const reviewService = {
  async setPublish(id: string, publish: boolean): Promise<void> {
    await api.put(`/bots/${enc(id)}/publish`, { publish });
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
